# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""The service reads its settings at import: point it at the app's configs and a scratch data
folder before any test imports it."""

import os
import tempfile
from pathlib import Path

_scratch = tempfile.mkdtemp(prefix="digitization-tests-")
# The app's own configs: ../../configs in a checkout, /configs in the `make test` container.
_configs = next(
    (p / "configs" for p in Path(__file__).resolve().parents if (p / "configs" / "model-config.yaml").is_file()), None
)
if _configs is not None:
    os.environ.setdefault("CONFIG_DIR", str(_configs))
os.environ["DATA_DIR"] = str(Path(_scratch) / "data")
os.environ["MODELS_DIR"] = str(Path(_scratch) / "models")
Path(os.environ["DATA_DIR"]).mkdir()

import pytest  # noqa: E402

from app import config  # noqa: E402


@pytest.fixture(autouse=True)
def software_signing(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never touch a TPM."""
    monkeypatch.setattr(config, "SIGNING_PROVIDER", "software")
