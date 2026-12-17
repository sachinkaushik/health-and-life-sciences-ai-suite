# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""The confirmed observation: the record that is signed when a reviewer approves, and the check
that a stored observation still matches what was signed.

The signed bytes are the record as canonical JSON (sorted keys, no spaces, UTF-8). The record holds
the reviewed text, tags and sample link, and SHA-256 digests of the original file, of the machine
readings and of the review history, so a change to any of them shows at verification."""

from __future__ import annotations

import hashlib
import json
from typing import Any

from . import config, signing, store

SCHEMA = "hl-ai-data-digitization/confirmed-observation/v1"


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def models_used(kind: str) -> dict[str, str]:
    """The models that produced the draft the reviewer started from."""
    if kind == "audio":
        return {"speech_to_text": config.STT_MODEL, "tags": config.VLM_MODEL}
    return {
        "ocr": f"{config.OCR_DETECTION_MODEL} + {config.OCR_RECOGNITION_MODEL}",
        "vision_language": config.VLM_MODEL,
        "tags": config.VLM_MODEL,
    }


def build(observation: dict[str, Any], history: list[dict[str, Any]], source_sha256: str | None) -> dict[str, Any]:
    """The record of an observation as it is now. `history` is the review history before approval."""
    return {
        "schema": SCHEMA,
        "observation_id": observation["id"],
        "sample_id": observation["sample_id"],
        # How the sample ID was entered: scanned (tube label) | typed | note (found in the text).
        "sample_source": observation["sample_source"],
        "batch_id": observation["batch_id"],
        "text": observation["text"],
        "tags": observation["tags"],
        "source": {
            "kind": observation["source_kind"],
            "name": observation["source_name"],
            "media_type": observation["source_media_type"],
            "size_bytes": observation["source_size"],
            "sha256": source_sha256,
        },
        "extraction": {
            "models": models_used(observation["source_kind"]),
            "readings_sha256": _digest({"readings": observation["readings"], "comparison": observation["comparison"]}),
        },
        "review_history_sha256": _digest(history),
        "captured_at": observation["created_at"],
        "reviewed_by": observation["reviewed_by"],
        "approved_at": observation["approved_at"],
    }


def verify(observation: dict[str, Any]) -> dict[str, Any]:
    """Checks an approved observation: {"ok", "checks": [{"name", "ok", "detail"}]}."""
    payload = (observation.get("signed_payload") or "").encode("utf-8")
    try:
        signed = json.loads(payload)
    except json.JSONDecodeError:
        signed = {}
    history = [e for e in store.events(observation["id"]) if e["action"] != "approved"]
    current = build(observation, history, store.sha256_file(store.original_path(observation)))
    # The models are named as they were at approval; a later change of configuration is not tampering.
    current["extraction"]["models"] = (signed.get("extraction") or {}).get("models")
    public_key = observation.get("public_key") or ""

    def same(*path: str) -> bool:
        a, b = signed, current
        for part in path:
            a, b = (a or {}).get(part), (b or {}).get(part)
        return a == b and a is not None

    checks = [
        {
            "name": "signature",
            "ok": signing.verify(payload, observation.get("signature") or "", public_key),
            "detail": "The signature matches the signed record and the public key stored with it",
        },
        {
            "name": "key",
            "ok": public_key in signing.device_public_keys().values(),
            "detail": "The record was signed with this machine's signing key",
        },
        {
            "name": "record",
            "ok": all(
                same(k)
                for k in ("observation_id", "sample_id", "sample_source", "batch_id", "text", "tags", "reviewed_by", "approved_at")
            ),
            "detail": "Text, tags, sample link, reviewer and approval time are as signed",
        },
        {
            "name": "original",
            "ok": same("source", "sha256"),
            "detail": "The original file is unchanged",
        },
        {
            "name": "readings",
            "ok": same("extraction", "readings_sha256"),
            "detail": "The machine readings are unchanged",
        },
        {
            "name": "history",
            "ok": same("review_history_sha256"),
            "detail": "The review history is unchanged",
        },
    ]
    return {"ok": all(c["ok"] for c in checks), "checks": checks}
