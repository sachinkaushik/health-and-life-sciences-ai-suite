# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""Compares two readings of the same page (OCR and the vision-language model), word by word, so
the reviewer sees where they disagree. Two independent readings that agree are likely right; where
they differ, a person has to look at the original."""

from __future__ import annotations

import difflib
import re
from typing import Any


def _normal(word: str) -> str:
    """Case and surrounding punctuation are not a disagreement about what was written."""
    return re.sub(r"^\W+|\W+$", "", word).lower()


def compare(ocr_text: str, vision_text: str) -> dict[str, Any]:
    """{"agreement": 0-1, "segments": [{"same": bool, "ocr": str, "vision": str}]}.

    The segments, in order, rebuild both readings: a segment with same=True holds the words both
    read (as the vision-language model wrote them), one with same=False what each read instead."""
    ocr_words, vision_words = ocr_text.split(), vision_text.split()
    matcher = difflib.SequenceMatcher(
        a=[_normal(w) for w in ocr_words], b=[_normal(w) for w in vision_words], autojunk=False
    )
    segments: list[dict[str, Any]] = []
    matched = 0
    for op, a0, a1, b0, b1 in matcher.get_opcodes():
        same = op == "equal"
        if same:
            matched += a1 - a0
        segments.append({"same": same, "ocr": " ".join(ocr_words[a0:a1]), "vision": " ".join(vision_words[b0:b1])})
    total = len(ocr_words) + len(vision_words)
    return {"agreement": round(2 * matched / total, 3) if total else 1.0, "segments": segments}
