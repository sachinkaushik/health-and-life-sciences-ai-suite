# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""The sample registry: the sample IDs an observation may be linked to, with their batch.

A stand-in for the Data Context Layer, which is meant to supply the valid sample IDs. Until it
exists the list is configs/samples.csv (sample_id, batch_id, description), re-read when the file
changes. Digitization never creates a sample ID: it links a note to one in this list."""

from __future__ import annotations

import csv
import difflib
import re
import threading
from dataclasses import asdict, dataclass
from typing import Any

from . import config

# How alike a misread ID must be to a registry ID to be offered as a suggestion (0-1).
SUGGESTION_CUTOFF = 0.6
_PUNCTUATION = ".,;:!?()[]{}\"'"

_lock = threading.Lock()
_cache: tuple[float, list["Sample"]] | None = None


@dataclass(frozen=True)
class Sample:
    sample_id: str
    batch_id: str
    description: str


def key(value: str) -> str:
    """S-12, s12 and "S 12" are the same ID: letters and digits only, upper case."""
    return re.sub(r"[^A-Z0-9]", "", value.upper())


def registry() -> list[Sample]:
    global _cache
    modified = config.SAMPLES_FILE.stat().st_mtime
    with _lock:
        if _cache is None or _cache[0] != modified:
            with config.SAMPLES_FILE.open(encoding="utf-8", newline="") as f:
                rows = [
                    Sample(
                        sample_id=(row.get("sample_id") or "").strip(),
                        batch_id=(row.get("batch_id") or "").strip(),
                        description=(row.get("description") or "").strip(),
                    )
                    for row in csv.DictReader(f)
                ]
            _cache = (modified, [s for s in rows if key(s.sample_id)])
        return _cache[1]


def find(sample_id: str | None) -> Sample | None:
    wanted = key(sample_id or "")
    if not wanted:
        return None
    return next((s for s in registry() if key(s.sample_id) == wanted), None)


def _closest(candidate: str) -> list[str]:
    by_key = {key(s.sample_id): s.sample_id for s in registry()}
    matches = difflib.get_close_matches(key(candidate), list(by_key), n=3, cutoff=SUGGESTION_CUTOFF)
    return [by_key[m] for m in matches]


def resolve(text: str, hint: str | None = None) -> dict[str, Any]:
    """Proposes the sample a note belongs to: {"sample_id", "suggestions"}.

    The ID the person picked wins; else the first registry ID written in the note; else a token of
    the note that looks like a misread registry ID (kept as written, so the reviewer sees that it is
    not valid, with the nearest valid IDs as suggestions)."""
    tokens = [t.strip(_PUNCTUATION) for t in text.split()]
    tokens = [t for t in tokens if t]
    by_key = {key(s.sample_id): s.sample_id for s in registry()}

    mentioned: list[str] = []
    for i, token in enumerate(tokens):
        # "S-12" is one token; "S 12" is two.
        for candidate in (token, token + (tokens[i + 1] if i + 1 < len(tokens) else "")):
            found = by_key.get(key(candidate))
            if found and found not in mentioned:
                mentioned.append(found)

    hint = (hint or "").strip()
    if hint:
        picked = find(hint)
        if picked:
            return {"sample_id": picked.sample_id, "suggestions": [m for m in mentioned if m != picked.sample_id]}
        return {"sample_id": hint, "suggestions": mentioned or _closest(hint)}
    if mentioned:
        return {"sample_id": mentioned[0], "suggestions": mentioned[1:]}

    for token in tokens:
        # Only a token with a letter and a digit can be a misread ID ("S-1Z"), not "12" or "looks".
        if re.search(r"[A-Za-z]", token) and re.search(r"\d", token):
            suggestions = _closest(token)
            if suggestions:
                return {"sample_id": token, "suggestions": suggestions}
    return {"sample_id": None, "suggestions": []}


def as_dict(sample: Sample) -> dict[str, str]:
    return asdict(sample)
