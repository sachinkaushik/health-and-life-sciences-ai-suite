# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""Reads the sample ID from a photo of a tube label: a barcode (1D, QR, DataMatrix) when there is
one, else the printed text. The photo is only read, not kept."""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
import zxingcpp
from PIL import Image

from . import documents, ocr, samples

_READ_MAX_CHARS = 200


def _printed_text(page: Image.Image) -> str:
    try:
        return ocr.as_text(ocr.read(cv2.cvtColor(np.asarray(page), cv2.COLOR_RGB2BGR)))
    except ocr.OcrUnavailable:
        return ""


def _result(method: str, read_text: str, resolved: dict[str, Any]) -> dict[str, Any]:
    sample = samples.find(resolved["sample_id"])
    return {
        "sample_id": sample.sample_id if sample else resolved["sample_id"],
        "valid": sample is not None,
        "batch_id": sample.batch_id if sample else None,
        "method": method if resolved["sample_id"] else None,
        "read": read_text[:_READ_MAX_CHARS],
        "suggestions": resolved["suggestions"],
    }


def read(data: bytes) -> dict[str, Any]:
    """{"sample_id", "valid", "batch_id", "method": barcode | text | None, "read", "suggestions"}.

    A registry ID in a barcode wins over one in the printed text. An ID that is not in the registry
    is still returned (valid: false), so the person sees what the label says."""
    page = documents.render("image", data)[0]
    codes = [code.text.strip() for code in zxingcpp.read_barcodes(np.asarray(page.convert("L")))]
    codes = [code for code in codes if code]
    for code in codes:
        result = _result("barcode", code, samples.resolve(code))
        if result["valid"]:
            return result
    text = _printed_text(page)
    printed = _result("text", text, samples.resolve(text))
    if printed["valid"] or not codes:
        return printed
    barcode = _result("barcode", codes[0], samples.resolve(codes[0], hint=codes[0]))
    # Neither is a registry ID: the reading that resembles one is the one a person can correct.
    return printed if printed["suggestions"] and not barcode["suggestions"] else barcode
