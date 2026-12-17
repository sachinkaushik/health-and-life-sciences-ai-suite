# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""Text reading (OCR) of a page: PP-OCR text detection and recognition models run on OpenVINO.

Adapted from the Education AI Suite Smart Classroom (components/ocr/openvino, Apache-2.0), whose
pre- and post-processing follow PaddleOCR (Apache-2.0). The models are the PaddleOCR ONNX exports
on Hugging Face named in configs/model-config.yaml; OpenVINO reads them directly, so no Paddle
runtime is needed. `python -m app.ocr` downloads them (`make download-models`)."""

from __future__ import annotations

import logging
import math
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import httpx
import numpy as np
import openvino as ov
import pyclipper
import yaml
from shapely.geometry import Polygon

from . import config

log = logging.getLogger("digitization.ocr")

MODEL_FILES = ("inference.onnx", "inference.yml")
DET_MAX_SIDE = 2000
DET_THRESHOLD = 0.2
DET_BOX_THRESHOLD = 0.45
DET_UNCLIP_RATIO = 1.4
REC_HEIGHT = 48
REC_MIN_WIDTH = 320


class OcrUnavailable(RuntimeError):
    """The OCR models could not be downloaded or loaded; the message is safe to show."""


@dataclass(frozen=True)
class Line:
    text: str
    confidence: float
    box: np.ndarray  # 4 corner points, clockwise from top-left


# ------------------------------------------------------------------- models --
def _model_dir(repository: str) -> Path:
    return config.MODELS_DIR / "ocr" / repository.replace("/", "_")


def download_models() -> None:
    """Fetches the detection and recognition models that are not on disk yet."""
    endpoint = os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")
    for repository in (config.OCR_DETECTION_MODEL, config.OCR_RECOGNITION_MODEL):
        directory = _model_dir(repository)
        missing = [name for name in MODEL_FILES if not (directory / name).is_file()]
        if not missing:
            continue
        directory.mkdir(parents=True, exist_ok=True)
        log.info("downloading %s", repository)
        # The one call that leaves the machine: it uses the proxy settings of the environment.
        with httpx.Client(follow_redirects=True, timeout=httpx.Timeout(300, connect=20)) as client:
            for name in missing:
                partial = directory / f"{name}.part"
                with client.stream("GET", f"{endpoint}/{repository}/resolve/main/{name}") as response:
                    response.raise_for_status()
                    with partial.open("wb") as out:
                        for chunk in response.iter_bytes():
                            out.write(chunk)
                partial.replace(directory / name)


class _Engine:
    def __init__(self) -> None:
        detection, recognition = _model_dir(config.OCR_DETECTION_MODEL), _model_dir(config.OCR_RECOGNITION_MODEL)
        core = ov.Core()
        self.detection = core.compile_model(str(detection / "inference.onnx"), config.OCR_DEVICE)
        model = core.read_model(str(recognition / "inference.onnx"))
        for model_input in model.inputs:
            shape = model_input.partial_shape
            # Text lines differ in length: the recognition model must take any width.
            if shape.rank.is_static and len(shape) == 4 and shape[3].is_static:
                shape[3] = ov.Dimension(-1)
                model.reshape({model_input: shape})
        self.recognition = core.compile_model(model, config.OCR_DEVICE)
        settings = yaml.safe_load((recognition / "inference.yml").read_text(encoding="utf-8")) or {}
        characters = (settings.get("PostProcess") or {}).get("character_dict") or []
        if not characters:
            raise OcrUnavailable(f"No character dictionary in {recognition / 'inference.yml'}")
        self.characters = ["blank", *characters, " "]


_engine: _Engine | None = None
_error: str | None = None
_load_lock = threading.Lock()
# One inference at a time: a compiled model's default request is not safe to share.
_infer_lock = threading.Lock()


def _get_engine() -> _Engine:
    global _engine, _error
    with _load_lock:
        if _engine is None:
            try:
                download_models()
                _engine = _Engine()
                _error = None
                log.info("OCR ready: %s + %s on %s", config.OCR_DETECTION_MODEL, config.OCR_RECOGNITION_MODEL, config.OCR_DEVICE)
            except OcrUnavailable as exc:
                _error = str(exc)
                raise
            except (httpx.HTTPError, OSError, RuntimeError) as exc:
                log.exception("OCR models could not be loaded")
                _error = "The text reading (OCR) models could not be downloaded or loaded"
                raise OcrUnavailable(_error) from exc
        return _engine


def warm_up() -> None:
    """Loads the models ahead of the first page; a failure shows in status() and is retried later."""
    try:
        _get_engine()
    except OcrUnavailable:
        pass


def status() -> dict[str, Any]:
    return {"ready": _engine is not None, "error": _error}


# ---------------------------------------------------------------- detection --
def _detection_input(image: np.ndarray) -> np.ndarray:
    height, width = image.shape[:2]
    ratio = min(1.0, DET_MAX_SIDE / max(height, width))
    # The detection network needs sides that are multiples of 32.
    resized = cv2.resize(
        image,
        (max(32, round(width * ratio / 32) * 32), max(32, round(height * ratio / 32) * 32)),
    )
    normal = (resized.astype(np.float32) / 255.0 - np.array([0.485, 0.456, 0.406], dtype=np.float32)) / np.array(
        [0.229, 0.224, 0.225], dtype=np.float32
    )
    return np.expand_dims(np.transpose(normal, [2, 0, 1]), 0).astype(np.float32)


def _region_score(probability: np.ndarray, contour: np.ndarray) -> float:
    height, width = probability.shape
    points = contour.reshape(-1, 2).copy()
    x0 = int(np.clip(np.floor(points[:, 0].min()), 0, width - 1))
    x1 = int(np.clip(np.ceil(points[:, 0].max()), 0, width - 1))
    y0 = int(np.clip(np.floor(points[:, 1].min()), 0, height - 1))
    y1 = int(np.clip(np.ceil(points[:, 1].max()), 0, height - 1))
    mask = np.zeros((y1 - y0 + 1, x1 - x0 + 1), dtype=np.uint8)
    points[:, 0] -= x0
    points[:, 1] -= y0
    cv2.fillPoly(mask, points.reshape(1, -1, 2).astype(np.int32), 1)
    return float(cv2.mean(probability[y0 : y1 + 1, x0 : x1 + 1], mask)[0])


def _corners(points: np.ndarray) -> np.ndarray:
    """The 4 points ordered top-left, top-right, bottom-right, bottom-left."""
    ordered = np.zeros((4, 2), dtype=np.float32)
    total, difference = points.sum(axis=1), np.diff(points, axis=1)
    ordered[0], ordered[2] = points[np.argmin(total)], points[np.argmax(total)]
    ordered[1], ordered[3] = points[np.argmin(difference)], points[np.argmax(difference)]
    return ordered


def _text_boxes(probability: np.ndarray, width: int, height: int) -> list[np.ndarray]:
    """Boxes around the text regions of the detection network's probability map, in page pixels."""
    map_height, map_width = probability.shape
    contours, _ = cv2.findContours(
        ((probability > DET_THRESHOLD) * 255).astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE
    )
    boxes: list[np.ndarray] = []
    for contour in contours:
        points = cv2.approxPolyDP(contour, 0.002 * cv2.arcLength(contour, True), True).reshape(-1, 2)
        if len(points) < 4 or _region_score(probability, contour) < DET_BOX_THRESHOLD:
            continue
        if len(points) > 4:
            points = cv2.boxPoints(cv2.minAreaRect(points))
        polygon = Polygon(points)
        if not polygon.is_valid or polygon.area < 1:
            continue
        # The network marks the core of a text line: grow the region back to the full line.
        offset = pyclipper.PyclipperOffset()
        offset.AddPath(np.asarray(points).astype(int).tolist(), pyclipper.JT_ROUND, pyclipper.ET_CLOSEDPOLYGON)
        grown = offset.Execute(polygon.area * DET_UNCLIP_RATIO / polygon.length)
        if not grown:
            continue
        box = cv2.boxPoints(cv2.minAreaRect(np.array(grown[0]))).astype(np.float32)
        box[:, 0] = np.clip(box[:, 0] / map_width * width, 0, width - 1)
        box[:, 1] = np.clip(box[:, 1] / map_height * height, 0, height - 1)
        box = _corners(box)
        if np.linalg.norm(box[0] - box[1]) > 3 and np.linalg.norm(box[0] - box[3]) > 3:
            boxes.append(box)
    return boxes


# -------------------------------------------------------------- recognition --
def _crop(image: np.ndarray, box: np.ndarray) -> np.ndarray | None:
    """The text line inside the box, straightened."""
    width = int(max(np.linalg.norm(box[0] - box[1]), np.linalg.norm(box[2] - box[3])))
    height = int(max(np.linalg.norm(box[0] - box[3]), np.linalg.norm(box[1] - box[2])))
    if width < 5 or height < 5:
        return None
    target = np.array([[0, 0], [width, 0], [width, height], [0, height]], dtype=np.float32)
    crop = cv2.warpPerspective(
        image,
        cv2.getPerspectiveTransform(box, target),
        (width, height),
        borderMode=cv2.BORDER_REPLICATE,
        flags=cv2.INTER_CUBIC,
    )
    # A tall, narrow region is text written sideways.
    return np.rot90(crop) if height / width >= 1.5 else crop


def _recognition_input(crop: np.ndarray) -> np.ndarray:
    height, width = crop.shape[:2]
    resized_width = max(1, math.ceil(REC_HEIGHT * width / height))
    resized = cv2.resize(crop, (resized_width, REC_HEIGHT)).astype(np.float32)
    resized = (resized.transpose((2, 0, 1)) / 255 - 0.5) / 0.5
    padded = np.zeros((3, REC_HEIGHT, max(resized_width, REC_MIN_WIDTH)), dtype=np.float32)
    padded[:, :, :resized_width] = resized
    return padded[np.newaxis, :]


def _decode(output: np.ndarray, characters: list[str]) -> tuple[str, float]:
    """CTC decoding: repeated characters and blanks (index 0) collapse."""
    indices, probabilities = np.argmax(output, axis=1), np.max(output, axis=1)
    text: list[str] = []
    confidences: list[float] = []
    previous = 0
    for index, probability in zip(indices, probabilities):
        if index != 0 and index != previous and index < len(characters):
            text.append(characters[index])
            confidences.append(float(probability))
        previous = index
    return "".join(text), float(np.mean(confidences)) if confidences else 0.0


# ------------------------------------------------------------------ reading --
def read(image: np.ndarray) -> list[Line]:
    """The text lines of a page (a BGR image), top to bottom."""
    engine = _get_engine()
    height, width = image.shape[:2]
    lines: list[Line] = []
    with _infer_lock:
        probability = engine.detection([_detection_input(image)])[0][0, 0]
        for box in _text_boxes(probability, width, height):
            crop = _crop(image, box)
            if crop is None:
                continue
            text, confidence = _decode(engine.recognition([_recognition_input(crop)])[0][0], engine.characters)
            if text.strip() and confidence >= config.OCR_MIN_CONFIDENCE:
                lines.append(Line(text.strip(), confidence, box))
    return sorted(lines, key=lambda line: (float(line.box[:, 1].mean()), float(line.box[:, 0].min())))


def as_text(lines: list[Line]) -> str:
    """Lines joined in reading order; regions at the same height are one line, left to right."""
    rows: list[list[Line]] = []
    for line in lines:
        centre, line_height = float(line.box[:, 1].mean()), float(np.linalg.norm(line.box[0] - line.box[3]))
        if rows and abs(centre - float(rows[-1][-1].box[:, 1].mean())) < 0.5 * line_height:
            rows[-1].append(line)
        else:
            rows.append([line])
    return "\n".join(
        " ".join(l.text for l in sorted(row, key=lambda l: float(l.box[:, 0].min()))) for row in rows
    )


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    download_models()
    print(f"ocr: {config.OCR_DETECTION_MODEL} and {config.OCR_RECOGNITION_MODEL} are in {config.MODELS_DIR / 'ocr'}")
