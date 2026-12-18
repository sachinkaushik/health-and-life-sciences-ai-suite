# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""The confirmed observation: the record that is signed when a reviewer approves, and the check
that a stored observation still matches what was signed.

The signed bytes are the record as canonical JSON (sorted keys, no spaces, UTF-8). The record holds
the reviewed text, tags and sample link, and SHA-256 digests of every original file, of the machine
readings and of the review history, so a change to any of them shows at verification."""

from __future__ import annotations

import hashlib
import json
from typing import Any, Iterable

from . import config, signing, store

SCHEMA = "hl-ai-data-digitization/confirmed-observation/v2"
# Records signed when an observation held one file: `source` where v2 has the list `sources`.
SCHEMA_V1 = "hl-ai-data-digitization/confirmed-observation/v1"


def canonical(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def models_used(kinds: Iterable[str]) -> dict[str, str]:
    """The models that produced the draft the reviewer started from, for files of these kinds."""
    kinds = set(kinds)
    models: dict[str, str] = {}
    if kinds - {"audio"}:
        models["ocr"] = f"{config.OCR_DETECTION_MODEL} + {config.OCR_RECOGNITION_MODEL}"
        models["vision_language"] = config.VLM_MODEL
    if "audio" in kinds:
        models["speech_to_text"] = config.STT_MODEL
    models["tags"] = config.VLM_MODEL
    return models


def source_digests(observation: dict[str, Any]) -> list[str | None]:
    """SHA-256 of each original file as it is on disk now; None for one that is gone."""
    return [
        store.sha256_file(store.original_path(observation, number))
        for number in range(1, len(observation["sources"]) + 1)
    ]


def build(
    observation: dict[str, Any], history: list[dict[str, Any]], digests: list[str | None], schema: str = SCHEMA
) -> dict[str, Any]:
    """The record of an observation as it is now. `history` is the review history before approval,
    `digests` the current SHA-256 of each original file."""
    sources = [
        {
            "kind": source["kind"],
            "name": source["name"],
            "media_type": source["media_type"],
            "size_bytes": source["size"],
            "sha256": digest,
        }
        for source, digest in zip(observation["sources"], digests)
    ]
    return {
        "schema": schema,
        "observation_id": observation["id"],
        "sample_id": observation["sample_id"],
        # How the sample ID was entered: scanned (tube label) | typed | note (found in the text).
        "sample_source": observation["sample_source"],
        "batch_id": observation["batch_id"],
        "text": observation["text"],
        "tags": observation["tags"],
        **({"source": sources[0]} if schema == SCHEMA_V1 else {"sources": sources}),
        "extraction": {
            "models": models_used(source["kind"] for source in observation["sources"]),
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
    # A record is checked in the form it was signed in.
    schema = SCHEMA_V1 if signed.get("schema") == SCHEMA_V1 else SCHEMA
    history = [e for e in store.events(observation["id"]) if e["action"] != "approved"]
    current = build(observation, history, source_digests(observation), schema)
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
            "ok": same("source" if schema == SCHEMA_V1 else "sources"),
            "detail": "Every original file is unchanged",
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
