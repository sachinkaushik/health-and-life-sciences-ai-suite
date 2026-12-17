# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""What may be uploaded, checked by content and not only by name, and turning a photo or a scanned
PDF into page images for OCR, the vision-language model and the review screen."""

from __future__ import annotations

import io
import re
from dataclasses import dataclass

import pypdfium2
from PIL import Image, ImageOps, ImageSequence, UnidentifiedImageError

from . import config

# A photo beyond this is refused, not decoded (decompression bombs).
Image.MAX_IMAGE_PIXELS = 100_000_000

# Pillow format -> (extension, media type) of the photos and scans that are accepted.
_IMAGE_FORMATS = {
    "JPEG": (".jpg", "image/jpeg"),
    "PNG": (".png", "image/png"),
    "WEBP": (".webp", "image/webp"),
    "BMP": (".bmp", "image/bmp"),
    "TIFF": (".tif", "image/tiff"),
}
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff")
PDF_EXTENSIONS = (".pdf",)
AUDIO_EXTENSIONS = (".wav", ".mp3", ".m4a", ".mp4", ".webm", ".weba", ".ogg", ".oga", ".opus", ".flac")


class Rejected(ValueError):
    """The upload is not an accepted photo, scan or voice note; the message is safe to show."""


@dataclass(frozen=True)
class Source:
    kind: str  # image | pdf | audio
    name: str  # the uploaded file's name, for display only
    extension: str  # of the stored original, from its content
    media_type: str
    pages: int


def _display_name(filename: str) -> str:
    """The base name without control characters; never used as a path."""
    name = re.sub(r"[\x00-\x1f\x7f]", "", filename.replace("\\", "/").rsplit("/", 1)[-1]).strip()
    return name[:200] or "upload"


def _audio_container(data: bytes) -> tuple[str, str] | None:
    head = data[:16]
    if head[:4] == b"RIFF" and head[8:12] == b"WAVE":
        return ".wav", "audio/wav"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return ".webm", "audio/webm"
    if head[:4] == b"OggS":
        return ".ogg", "audio/ogg"
    if head[:4] == b"fLaC":
        return ".flac", "audio/flac"
    if head[4:8] == b"ftyp":
        return ".m4a", "audio/mp4"
    if head[:3] == b"ID3" or (len(head) > 1 and head[0] == 0xFF and head[1] & 0xE0 == 0xE0):
        return ".mp3", "audio/mpeg"
    return None


def inspect(filename: str, data: bytes) -> Source:
    """Classifies an upload by its extension and confirms it by its content."""
    name = _display_name(filename)
    extension = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""

    if extension in IMAGE_EXTENSIONS:
        try:
            with Image.open(io.BytesIO(data)) as image:
                image.verify()
            # verify() leaves the image unusable: open it again to read its properties.
            with Image.open(io.BytesIO(data)) as image:
                image_format, frames = image.format, getattr(image, "n_frames", 1)
        except (UnidentifiedImageError, Image.DecompressionBombError, OSError, SyntaxError, ValueError):
            raise Rejected("The file is not a readable image") from None
        if image_format not in _IMAGE_FORMATS:
            raise Rejected("This image format is not accepted")
        if frames > config.MAX_PAGES:
            raise Rejected(f"The scan has {frames} pages; the limit is {config.MAX_PAGES}")
        stored, media_type = _IMAGE_FORMATS[image_format]
        return Source("image", name, stored, media_type, frames)

    if extension in PDF_EXTENSIONS:
        if not data.startswith(b"%PDF-"):
            raise Rejected("The file is not a PDF")
        try:
            pdf = pypdfium2.PdfDocument(data)
            pages = len(pdf)
            pdf.close()
        except pypdfium2.PdfiumError:
            raise Rejected("The PDF cannot be opened (damaged or password-protected)") from None
        if pages == 0:
            raise Rejected("The PDF has no pages")
        if pages > config.MAX_PAGES:
            raise Rejected(f"The PDF has {pages} pages; the limit is {config.MAX_PAGES}")
        return Source("pdf", name, ".pdf", "application/pdf", pages)

    if extension in AUDIO_EXTENSIONS:
        container = _audio_container(data)
        if container is None:
            raise Rejected("The file is not a readable audio recording")
        return Source("audio", name, container[0], container[1], 0)

    raise Rejected("Upload a photo or scan (JPEG, PNG, WebP, BMP, TIFF, PDF) or a voice note (WAV, MP3, M4A, WebM, Ogg, FLAC)")


def render(kind: str, data: bytes) -> list[Image.Image]:
    """The pages of a photo or scan as upright RGB images, at most PAGE_MAX_SIDE pixels a side."""
    pages: list[Image.Image] = []
    if kind == "pdf":
        pdf = pypdfium2.PdfDocument(data)
        try:
            for index in range(len(pdf)):
                pages.append(pdf[index].render(scale=config.RENDER_DPI / 72).to_pil().convert("RGB"))
        finally:
            pdf.close()
    else:
        with Image.open(io.BytesIO(data)) as image:
            for frame in ImageSequence.Iterator(image):
                # Phone photos carry their rotation in EXIF.
                pages.append(ImageOps.exif_transpose(frame).convert("RGB"))
    return [fit(page, config.PAGE_MAX_SIDE) for page in pages]


def fit(image: Image.Image, max_side: int) -> Image.Image:
    if max(image.size) <= max_side:
        return image
    scale = max_side / max(image.size)
    return image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.LANCZOS)


def jpeg(image: Image.Image, quality: int = 90) -> bytes:
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=quality)
    return out.getvalue()
