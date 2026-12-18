# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""Settings: service URLs and folders from the environment, models / devices from
configs/model-config.yaml (the file the model services start from), behaviour from
configs/app-config.yaml."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import yaml


def _env(name: str, default: str) -> str:
    return os.environ.get(name, default).strip() or default


def _load(path: Path) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


STT_URL = _env("STT_URL", "http://audio-analyzer:8002")
VLM_URL = _env("VLM_URL", "http://ovms:8004")
METRICS_URL = _env("METRICS_URL", "http://host.docker.internal:9000")

DATA_DIR = Path(_env("DATA_DIR", "/data"))
MODELS_DIR = Path(_env("MODELS_DIR", "/models"))
CONFIG_DIR = Path(_env("CONFIG_DIR", "/configs"))
MODEL_CONFIG_FILE = CONFIG_DIR / "model-config.yaml"
APP_CONFIG_FILE = CONFIG_DIR / "app-config.yaml"
LAB_TAGS_FILE = CONFIG_DIR / "lab-tags.yaml"
SAMPLES_FILE = CONFIG_DIR / "samples.csv"
TPM_DEVICE = _env("TPM_DEVICE", "/dev/tpmrm0")

_models = _load(MODEL_CONFIG_FILE)
_stt = _models.get("speech-to-text") or {}
_ocr = _models.get("ocr") or {}
_vlm = _models.get("vision-language") or {}
_generation = _vlm.get("generation") or {}

STT_MODEL = str(_stt.get("model", ""))
STT_DEVICE = str(_stt.get("device", ""))
STT_LANGUAGE = str(_stt.get("language", "auto"))
OCR_DETECTION_MODEL = str(_ocr.get("detection_model", ""))
OCR_RECOGNITION_MODEL = str(_ocr.get("recognition_model", ""))
OCR_DEVICE = str(_ocr.get("device", "CPU"))
OCR_MIN_CONFIDENCE = float(_ocr.get("min_confidence", 0.5))
# Must equal the model name the ovms service serves (it uses the repository id).
VLM_MODEL = str(_vlm.get("model", ""))
VLM_DEVICE = str(_vlm.get("device", ""))
VLM_TEMPERATURE = float(_generation.get("temperature", 0.0))
VLM_MAX_TOKENS = int(_generation.get("max_tokens", 1024))

_app = _load(APP_CONFIG_FILE)
_documents = _app.get("documents") or {}
_upload = _app.get("upload") or {}

MAX_UPLOAD_BYTES = int(float(_upload.get("max_mb", 100)) * 1024 * 1024)
MAX_FILES = int(_upload.get("max_files", 10))
MAX_PAGES = int(_documents.get("max_pages", 10))
RENDER_DPI = int(_documents.get("render_dpi", 200))
PAGE_MAX_SIDE = int(_documents.get("page_max_side", 2000))
VISION_MAX_SIDE = int(_documents.get("vision_max_side", 1280))
PRIMARY_READING = str((_app.get("review") or {}).get("primary_reading", "vision-language"))
SIGNING_PROVIDER = str((_app.get("signing") or {}).get("provider", "auto")).lower()

JOB_TIMEOUT_SECONDS = float(_env("JOB_TIMEOUT_SECONDS", "900"))


def prompt(name: str) -> str:
    """Re-read for every observation, so an edit to prompts.<name> applies without a restart."""
    text = str((_load(MODEL_CONFIG_FILE).get("prompts") or {}).get(name) or "").strip()
    if not text:
        raise RuntimeError(f"prompts.{name} is empty in {MODEL_CONFIG_FILE}")
    return text
