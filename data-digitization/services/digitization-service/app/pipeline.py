# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""The digitization pipeline: turns an uploaded photo, scan or voice note into a draft for review.

    photo / scan  pages -> OCR and vision-language reading of each page -> word-by-word comparison
    voice note    speech to text
    both          lab tags from the text, and the sample the note belongs to

Runs as a server-side task, so it finishes even when the browser that started it is closed. One
failed reading does not lose the other: the draft is made from what worked, with a warning."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any

import cv2
import numpy as np
from PIL import Image

from . import clients, compare, config, documents, ocr, records, samples, store

log = logging.getLogger("digitization.pipeline")

_tasks: dict[str, asyncio.Task[None]] = {}


def is_running(observation_id: str) -> bool:
    task = _tasks.get(observation_id)
    return task is not None and not task.done()


def cancel(observation_id: str) -> None:
    task = _tasks.pop(observation_id, None)
    if task is not None:
        task.cancel()


def start(observation_id: str) -> None:
    cancel(observation_id)
    task = asyncio.create_task(_run(observation_id), name=f"pipeline-{observation_id}")
    _tasks[observation_id] = task
    task.add_done_callback(lambda t: _tasks.pop(observation_id, None) if _tasks.get(observation_id) is t else None)


async def _timed(coro: Any) -> tuple[Any, float]:
    started = time.perf_counter()
    result = await coro
    return result, round(time.perf_counter() - started, 2)


def _ocr_page(page: Image.Image) -> tuple[str, list[float]]:
    lines = ocr.read(cv2.cvtColor(np.asarray(page), cv2.COLOR_RGB2BGR))
    return ocr.as_text(lines), [line.confidence for line in lines]


async def _read_pages(observation: dict[str, Any], data: bytes, warnings: list[str]) -> dict[str, Any]:
    """OCR and the vision-language model each read every page; neither sees the other's reading."""
    pages, render_s = await _timed(asyncio.to_thread(documents.render, observation["source_kind"], data))
    for number, page in enumerate(pages, start=1):
        store.save_page(observation["id"], number, documents.jpeg(page))

    ocr_texts: list[str] = []
    confidences: list[float] = []
    vision_texts: list[str] = []
    ocr_s = vision_s = 0.0
    ocr_failed = vision_failed = False
    for page in pages:
        vision_jpeg = documents.jpeg(documents.fit(page, config.VISION_MAX_SIDE))
        ocr_result, vision_result = await asyncio.gather(
            _timed(asyncio.to_thread(_ocr_page, page)),
            _timed(clients.read_page(vision_jpeg)),
            return_exceptions=True,
        )
        if isinstance(ocr_result, BaseException):
            if not isinstance(ocr_result, ocr.OcrUnavailable):
                log.error("OCR failed", exc_info=ocr_result)
            ocr_failed = True
        else:
            (text, scores), seconds = ocr_result
            ocr_texts.append(text)
            confidences.extend(scores)
            ocr_s += seconds
        if isinstance(vision_result, BaseException):
            if not isinstance(vision_result, clients.ServiceError):
                log.error("vision-language reading failed", exc_info=vision_result)
            vision_failed = True
        else:
            text, seconds = vision_result
            vision_texts.append(text)
            vision_s += seconds

    if ocr_failed and vision_failed:
        raise clients.ServiceError("Neither text reading (OCR) nor the vision-language model could read the file")
    readings: dict[str, Any] = {}
    timings: dict[str, float] = {"render_seconds": render_s}
    if ocr_failed:
        warnings.append("Text reading (OCR) failed: only the vision-language reading is available, with nothing to compare it to.")
    else:
        readings["ocr"] = {
            "text": "\n\n".join(t for t in ocr_texts if t),
            "confidence": round(float(np.mean(confidences)), 3) if confidences else None,
        }
        timings["ocr_seconds"] = round(ocr_s, 2)
    if vision_failed:
        warnings.append("The vision-language model failed: only the OCR reading is available, with nothing to compare it to.")
    else:
        readings["vision_language"] = {"text": "\n\n".join(t for t in vision_texts if t)}
        timings["vision_seconds"] = round(vision_s, 2)

    comparison = None
    if not ocr_failed and not vision_failed:
        comparison = compare.compare(readings["ocr"]["text"], readings["vision_language"]["text"])
    order = ("vision_language", "ocr") if config.PRIMARY_READING != "ocr" else ("ocr", "vision_language")
    text = next((readings[name]["text"] for name in order if name in readings), "")
    return {"pages": len(pages), "readings": readings, "comparison": comparison, "text": text, "timings": timings}


async def _transcribe(observation: dict[str, Any], data: bytes) -> dict[str, Any]:
    name = f"voice-note{observation['source_file'].removeprefix('original')}"
    result, seconds = await _timed(clients.transcribe(data, name, observation["language"]))
    segments = list(result.get("segments") or [])
    text = str(result.get("text") or "").strip() or " ".join(str(s.get("text") or "").strip() for s in segments).strip()
    duration = float(result.get("duration") or (segments[-1].get("end", 0) if segments else 0.0))
    timings = {"stt_seconds": seconds, "audio_seconds": round(duration, 2)}
    if duration > 0:
        timings["stt_rtf"] = round(seconds / duration, 3)
    reading = {"text": text, "language": result.get("language") or observation["language"]}
    return {"pages": 0, "readings": {"speech_to_text": reading}, "comparison": None, "text": text, "timings": timings}


async def suggest_tags(text: str, warnings: list[str]) -> tuple[dict[str, str], float]:
    """Tags are a suggestion: when the model fails the draft still goes to review, without them."""
    if not text.strip():
        return {}, 0.0
    try:
        return await _timed(clients.map_tags(text))
    except clients.ServiceError:
        warnings.append("Lab tags could not be suggested: choose them by hand.")
        return {}, 0.0


async def _run(observation_id: str) -> None:
    started = time.perf_counter()
    try:
        observation = store.update(observation_id, status="processing", error=None, warnings=[])
        data = await asyncio.to_thread(store.original_path(observation).read_bytes)
        warnings: list[str] = []
        async with asyncio.timeout(config.JOB_TIMEOUT_SECONDS):
            if observation["source_kind"] == "audio":
                draft = await _transcribe(observation, data)
            else:
                draft = await _read_pages(observation, data, warnings)
            if not draft["text"].strip():
                warnings.append("No text was found: type the observation by hand, or capture it again.")
            tags, tags_s = await suggest_tags(draft["text"], warnings)
        if tags_s:
            draft["timings"]["tags_seconds"] = tags_s
        draft["timings"]["total_seconds"] = round(time.perf_counter() - started, 2)

        sample = samples.resolve(draft["text"], observation["sample_hint"])
        if observation["sample_hint"]:
            sample_source = observation["sample_source"]
        else:
            sample_source = "note" if sample["sample_id"] else None
        store.update(
            observation_id,
            event=("system", "extracted", {"models": records.models_used(observation["source_kind"]), "sample_id": sample["sample_id"], "tags": tags}),
            status="review",
            warnings=warnings,
            tags=tags,
            sample_id=sample["sample_id"],
            sample_source=sample_source,
            sample_suggestions=sample["suggestions"],
            **draft,
        )
        log.info("observation %s ready for review: %s", observation_id, draft["timings"])
    except asyncio.CancelledError:
        raise
    except LookupError:
        log.info("observation %s was deleted while processing", observation_id)
    except Exception as exc:  # noqa: BLE001 - any failure is shown on the observation
        log.exception("observation %s failed", observation_id)
        if isinstance(exc, clients.ServiceError):
            message = str(exc)
        elif isinstance(exc, TimeoutError):
            message = "Processing took too long and was stopped"
        else:
            message = "Processing failed"
        try:
            store.update(observation_id, status="error", error=message)
        except Exception:  # noqa: BLE001
            log.exception("could not record the failure of %s", observation_id)
