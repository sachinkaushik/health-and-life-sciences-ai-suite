# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""Lab tags: the vocabulary in configs/lab-tags.yaml, and mapping a note's casual wording to it.

A tag set is {category: value}, one value per category. Whatever the model replies, only categories
and values of the vocabulary are kept, so a note cannot introduce a tag of its own."""

from __future__ import annotations

import json
from typing import Any, Mapping

import yaml

from . import config

# What the model answers for a category the note does not mention. Without this choice a model
# held to the vocabulary has to invent a value; the answer is then dropped, never stored as a tag.
NOT_STATED = "not stated"


class InvalidTags(ValueError):
    """A tag set names a category or value that is not in the vocabulary."""


def vocabulary() -> dict[str, dict[str, Any]]:
    """{category: {"description": str, "values": [str]}}; re-read so edits apply without a restart."""
    raw = (yaml.safe_load(config.LAB_TAGS_FILE.read_text(encoding="utf-8")) or {}).get("categories") or {}
    return {
        str(category): {
            "description": str((entry or {}).get("description") or ""),
            "values": [str(v) for v in (entry or {}).get("values") or []],
        }
        for category, entry in raw.items()
    }


def validate(tags: Mapping[str, Any], strict: bool = False) -> dict[str, str]:
    """The tags spelled as in the vocabulary. Unknown ones are dropped, or refused when strict."""
    vocab = vocabulary()
    categories = {c.lower(): c for c in vocab}
    out: dict[str, str] = {}
    for category, value in tags.items():
        canonical = categories.get(str(category).strip().lower())
        values = {v.lower(): v for v in vocab[canonical]["values"]} if canonical else {}
        chosen = values.get(str(value).strip().lower()) if isinstance(value, str) else None
        if chosen:
            out[canonical] = chosen  # type: ignore[index]
        elif strict:
            raise InvalidTags(f"'{category}: {value}' is not in the lab tag vocabulary")
    return out


def system_prompt() -> str:
    lines = [config.prompt("lab-tags"), "", "CATEGORIES AND VALUES:"]
    for category, entry in vocabulary().items():
        description = f" ({entry['description']})" if entry["description"] else ""
        lines.append(f"- {category}{description}: {' | '.join([*entry['values'], NOT_STATED])}")
    return "\n".join(lines)


def schema() -> dict[str, Any]:
    """JSON schema of the model's answer: every category, each with one of its values or NOT_STATED."""
    vocab = vocabulary()
    return {
        "type": "object",
        "properties": {c: {"type": "string", "enum": [*entry["values"], NOT_STATED]} for c, entry in vocab.items()},
        "required": list(vocab),
        "additionalProperties": False,
    }


def parse(reply: str) -> dict[str, str]:
    """The tag set in a model reply: the first JSON object in it, validated. {} when there is none."""
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end <= start:
        return {}
    try:
        data = json.loads(reply[start : end + 1])
    except json.JSONDecodeError:
        return {}
    return validate(data) if isinstance(data, dict) else {}
