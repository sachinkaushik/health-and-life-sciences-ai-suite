# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""Clients for the model services behind digitization-service. All internal: no proxy from the
environment."""

from __future__ import annotations

import asyncio
import base64
from typing import Any

import httpx

from . import config, ocr, signing, tags


class ServiceError(RuntimeError):
    """A model service failed; the message is safe to show."""


_http: httpx.AsyncClient | None = None


def http() -> httpx.AsyncClient:
    global _http
    if _http is None:
        _http = httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(config.JOB_TIMEOUT_SECONDS, connect=10))
    return _http


async def close() -> None:
    if _http is not None:
        await _http.aclose()


def _check(resp: httpx.Response, what: str) -> None:
    if resp.status_code >= 400:
        raise ServiceError(f"{what} failed ({resp.status_code}): {resp.text[:300]}")


async def _post(url: str, what: str, **kwargs: Any) -> httpx.Response:
    try:
        return await http().post(url, **kwargs)
    except httpx.HTTPError as exc:
        raise ServiceError(f"{what} is not reachable") from exc


# ------------------------------------------------------------ audio-analyzer --
async def transcribe(audio: bytes, filename: str, language: str) -> dict[str, Any]:
    """Whisper through the OEP audio-analyzer: {"text", "language", "duration", "segments"}."""
    resp = await _post(
        f"{config.STT_URL}/v1/audio/transcriptions",
        "Speech to text",
        data={
            "model": "whisper-1",
            "response_format": "verbose_json",
            "language": language or "auto",
            "diarization": "false",
        },
        files={"file": (filename, audio)},
    )
    _check(resp, "Speech to text")
    return resp.json()


# --------------------------------------------------------------------- ovms --
async def _chat(messages: list[dict[str, Any]], what: str, **options: Any) -> str:
    """OVMS OpenAI chat completions: the reply text."""
    body = {
        "model": config.VLM_MODEL,
        "messages": messages,
        "temperature": config.VLM_TEMPERATURE,
        "max_tokens": config.VLM_MAX_TOKENS,
        **options,
    }
    resp = await _post(f"{config.VLM_URL}/v3/chat/completions", what, json=body)
    _check(resp, what)
    return str(resp.json()["choices"][0]["message"]["content"] or "").strip()


async def read_page(jpeg: bytes) -> str:
    """The vision-language model's reading of one page image."""
    image = f"data:image/jpeg;base64,{base64.b64encode(jpeg).decode('ascii')}"
    return await _chat(
        [
            {"role": "system", "content": config.prompt("read-page")},
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": image}},
                    {"type": "text", "text": "Transcribe this page."},
                ],
            },
        ],
        "Reading the page",
    )


async def map_tags(text: str) -> dict[str, str]:
    """The note's wording mapped to the lab tag vocabulary by the same model, constrained to it."""
    messages = [{"role": "system", "content": tags.system_prompt()}, {"role": "user", "content": text}]
    structured = {"type": "json_schema", "json_schema": {"name": "lab_tags", "schema": tags.schema()}}
    try:
        reply = await _chat(messages, "Mapping to lab tags", response_format=structured)
    except ServiceError:
        # A model server without structured output: tags.parse() still keeps only the vocabulary.
        reply = await _chat(messages, "Mapping to lab tags")
    return tags.parse(reply)


# ------------------------------------------------------------------- health --
async def service_status() -> list[dict[str, Any]]:
    async def probe(service_id: str, label: str, url: str) -> dict[str, Any]:
        try:
            resp = await http().get(url, timeout=5)
            ready = resp.status_code == 200
        except httpx.HTTPError:
            ready = False
        return {"id": service_id, "label": label, "ready": ready}

    services = list(
        await asyncio.gather(
            probe("audio-analyzer", "Speech to text", f"{config.STT_URL}/health"),
            probe("ovms", "Vision-language model", f"{config.VLM_URL}/v2/health/ready"),
        )
    )
    reader = ocr.status()
    services.append({"id": "ocr", "label": "Text reading (OCR)", "ready": reader["ready"], "error": reader["error"]})
    signer = await asyncio.to_thread(signing.describe)
    services.append(
        {
            "id": "signing",
            "label": f"Signing ({signer['provider'] or 'unavailable'})",
            "ready": signer["ready"],
            "error": signer.get("error"),
        }
    )
    return services
