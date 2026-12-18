# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""The digitization pipeline: turns the photos, scans and voice notes of one observation into one
draft for review.

    photo / scan  pages -> OCR and vision-language reading of each page -> word-by-word comparison
    voice note    speech to text
    together      one text in the order captured, its lab tags, and the sample it belongs to

Runs as a server-side task, so it finishes even when the browser that started it is closed. One
failed reading does not lose the others: the draft is made from what worked, with a warning."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from pathlib import Path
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


async def _read(observation: dict[str, Any], warnings: list[str]) -> dict[str, Any]:
    """Reads every file of the observation, in the order captured. OCR and the vision-language
    model each read every page, neither seeing the other's reading; voice notes are transcribed."""
    parts: list[dict[str, str]] = []  # per file that was read: {"ocr", "vision"} or {"speech"}
    confidences: list[float] = []
    seconds: defaultdict[str, float] = defaultdict(float)
    failed = {"ocr": False, "vision": False, "speech": False}
    speech_error: clients.ServiceError | None = None
    spoken_language = observation["language"]
    originals = {
        number: await asyncio.to_thread(store.original_path(observation, number).read_bytes)
        for number in range(1, len(observation["sources"]) + 1)
    }

    # Every page is stored before the first is read, so the reviewer sees them all while waiting.
    rendered: dict[int, list[Image.Image]] = {}
    page_number = 0
    for number, source in enumerate(observation["sources"], start=1):
        if source["kind"] == "audio":
            continue
        rendered[number], elapsed = await _timed(asyncio.to_thread(documents.render, source["kind"], originals[number]))
        seconds["render"] += elapsed
        for page in rendered[number]:
            page_number += 1
            store.save_page(observation["id"], page_number, documents.jpeg(page))

    for number, source in enumerate(observation["sources"], start=1):
        if source["kind"] == "audio":
            try:
                result, elapsed = await _timed(
                    clients.transcribe(originals[number], f"voice-note{Path(source['file']).suffix}", observation["language"])
                )
            except clients.ServiceError as exc:
                failed["speech"] = True
                speech_error = speech_error or exc
                continue
            segments = list(result.get("segments") or [])
            text = str(result.get("text") or "").strip()
            parts.append({"speech": text or " ".join(str(s.get("text") or "").strip() for s in segments).strip()})
            seconds["stt"] += elapsed
            seconds["audio"] += float(result.get("duration") or (segments[-1].get("end", 0) if segments else 0.0))
            spoken_language = result.get("language") or spoken_language
            continue

        ocr_texts: list[str] = []
        vision_texts: list[str] = []
        for page in rendered.pop(number):
            vision_jpeg = documents.jpeg(documents.fit(page, config.VISION_MAX_SIDE))
            ocr_result, vision_result = await asyncio.gather(
                _timed(asyncio.to_thread(_ocr_page, page)),
                _timed(clients.read_page(vision_jpeg)),
                return_exceptions=True,
            )
            if isinstance(ocr_result, BaseException):
                if not isinstance(ocr_result, ocr.OcrUnavailable):
                    log.error("OCR failed", exc_info=ocr_result)
                failed["ocr"] = True
            else:
                (text, scores), elapsed = ocr_result
                ocr_texts.append(text)
                confidences.extend(scores)
                seconds["ocr"] += elapsed
            if isinstance(vision_result, BaseException):
                if not isinstance(vision_result, clients.ServiceError):
                    log.error("vision-language reading failed", exc_info=vision_result)
                failed["vision"] = True
            else:
                text, elapsed = vision_result
                vision_texts.append(text)
                seconds["vision"] += elapsed
        parts.append({"ocr": "\n\n".join(t for t in ocr_texts if t), "vision": "\n\n".join(t for t in vision_texts if t)})

    written = [part for part in parts if "speech" not in part]
    spoken = [part["speech"] for part in parts if "speech" in part]
    pages_read = bool(written) and not (failed["ocr"] and failed["vision"])
    if not pages_read and not spoken:
        if not written and speech_error:
            raise speech_error
        if not failed["speech"]:
            raise clients.ServiceError("Neither text reading (OCR) nor the vision-language model could read the file")
        raise clients.ServiceError("None of the files could be read or transcribed")

    readings: dict[str, Any] = {}
    timings: dict[str, float] = {}
    if written:
        timings["render_seconds"] = round(seconds["render"], 2)
        if not pages_read:
            warnings.append("The photos or scans could not be read: the draft is made from the voice note only.")
        elif failed["ocr"]:
            warnings.append("Text reading (OCR) failed: only the vision-language reading is available, with nothing to compare it to.")
        elif failed["vision"]:
            warnings.append("The vision-language model failed: only the OCR reading is available, with nothing to compare it to.")
        if not failed["ocr"]:
            readings["ocr"] = {
                "text": "\n\n".join(p["ocr"] for p in written if p["ocr"]),
                "confidence": round(float(np.mean(confidences)), 3) if confidences else None,
            }
            timings["ocr_seconds"] = round(seconds["ocr"], 2)
        if not failed["vision"]:
            readings["vision_language"] = {"text": "\n\n".join(p["vision"] for p in written if p["vision"])}
            timings["vision_seconds"] = round(seconds["vision"], 2)
    if failed["speech"]:
        warnings.append("A voice note could not be transcribed: it is not in the draft. Listen to it and type what it says.")
    if spoken:
        readings["speech_to_text"] = {"text": "\n\n".join(t for t in spoken if t), "language": spoken_language}
        timings["stt_seconds"] = round(seconds["stt"], 2)
        timings["audio_seconds"] = round(seconds["audio"], 2)
        if seconds["audio"] > 0:
            timings["stt_rtf"] = round(seconds["stt"] / seconds["audio"], 3)

    comparison = None
    if "ocr" in readings and "vision_language" in readings:
        comparison = compare.compare(readings["ocr"]["text"], readings["vision_language"]["text"])
    # The reading that becomes the draft of what was written; what was said is added as transcribed.
    if failed["vision"] or (config.PRIMARY_READING == "ocr" and not failed["ocr"]):
        primary = "ocr"
    else:
        primary = "vision"
    drafts = [part["speech"] if "speech" in part else part[primary] if pages_read else "" for part in parts]
    return {
        "pages": page_number,
        "readings": readings,
        "comparison": comparison,
        "text": "\n\n".join(t for t in drafts if t),
        "timings": timings,
    }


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
        warnings: list[str] = []
        async with asyncio.timeout(config.JOB_TIMEOUT_SECONDS):
            draft = await _read(observation, warnings)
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
        models = records.models_used(source["kind"] for source in observation["sources"])
        store.update(
            observation_id,
            event=("system", "extracted", {"models": models, "sample_id": sample["sample_id"], "tags": tags}),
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
