# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""Signs approved observations, so a later change to a record can be detected.

tpm       ECDSA P-256 key created inside the TPM (tpm2-tools). The private key never leaves the
          chip; only its TPM-wrapped blob is stored, and nothing is persisted in the TPM itself.
          The signature shows that the record was approved on this machine.
software  the same algorithm with a key file in the data folder, for machines without a usable TPM.
          It detects changes, but whoever can read the key file can sign.

Both produce a DER ECDSA signature over SHA-256, checked with the public key alone (verify())."""

from __future__ import annotations

import base64
import hashlib
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from . import config

log = logging.getLogger("digitization.signing")

ALGORITHM = "ECDSA-P256-SHA256"
_TPM_KEY_ATTRIBUTES = "sign|fixedtpm|fixedparent|sensitivedataorigin|userwithauth"
_TPM_TIMEOUT_SECONDS = 30
# After a failure the TPM is tried again only this much later, not on every status poll.
_TPM_RETRY_SECONDS = 60

_lock = threading.Lock()
# The TPM key's public half, once the key has loaded.
_tpm_public_key: str | None = None
_tpm_failed_at: float | None = None


class SigningUnavailable(RuntimeError):
    """No signature can be made with the configured provider; the message is safe to show."""


@dataclass(frozen=True)
class Signature:
    provider: str  # tpm | software
    algorithm: str
    signature: str  # base64 of the DER signature
    public_key: str  # PEM


def _keys_dir(provider: str) -> Path:
    directory = config.DATA_DIR / "keys" / provider
    directory.mkdir(parents=True, exist_ok=True)
    directory.chmod(0o700)
    return directory


# ---------------------------------------------------------------------- tpm --
def _tpm(arguments: list[str], cwd: Path) -> None:
    try:
        result = subprocess.run(  # noqa: S603 - fixed tpm2-tools commands, no shell, no user input
            arguments,
            cwd=cwd,
            env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "TPM2TOOLS_TCTI": f"device:{config.TPM_DEVICE}"},
            capture_output=True,
            timeout=_TPM_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise SigningUnavailable(f"The TPM did not answer ({arguments[0]})") from exc
    if result.returncode != 0:
        log.warning("%s failed: %s", arguments[0], result.stderr.decode(errors="replace").strip()[:500])
        raise SigningUnavailable(f"The TPM refused the request ({arguments[0]})")


def _tpm_load_key(work: Path) -> None:
    """Loads the signing key into the TPM as key.ctx, creating it on first use.

    The parent is the owner hierarchy's primary key, which the TPM re-derives identically each
    time, so the stored blobs keep loading without anything being persisted in the TPM."""
    keys = _keys_dir("tpm")
    _tpm(["tpm2_createprimary", "-Q", "-C", "o", "-G", "ecc256", "-c", "primary.ctx"], work)
    if not ((keys / "key.pub").is_file() and (keys / "key.priv").is_file()):
        _tpm(
            ["tpm2_create", "-Q", "-C", "primary.ctx", "-G", "ecc256:ecdsa-sha256",
             "-u", "key.pub", "-r", "key.priv", "-a", _TPM_KEY_ATTRIBUTES],
            work,
        )
        for name in ("key.priv", "key.pub"):
            shutil.copyfile(work / name, keys / f"{name}.new")
            (keys / f"{name}.new").replace(keys / name)
        log.info("created the TPM signing key (blobs in %s)", keys)
    _tpm(
        ["tpm2_load", "-Q", "-C", "primary.ctx", "-u", str(keys / "key.pub"), "-r", str(keys / "key.priv"), "-c", "key.ctx"],
        work,
    )


def _tpm_key() -> str:
    """The TPM key's public half (PEM); raises SigningUnavailable when the TPM cannot be used."""
    global _tpm_public_key, _tpm_failed_at
    if _tpm_public_key is None:
        if _tpm_failed_at is not None and time.monotonic() - _tpm_failed_at < _TPM_RETRY_SECONDS:
            raise SigningUnavailable("The TPM cannot be used")
        try:
            if shutil.which("tpm2_sign") is None or not os.path.exists(config.TPM_DEVICE):
                raise SigningUnavailable("No TPM device or tpm2-tools")
            with tempfile.TemporaryDirectory() as tmp:
                _tpm_load_key(Path(tmp))
                _tpm(["tpm2_readpublic", "-Q", "-c", "key.ctx", "-f", "pem", "-o", "key.pem"], Path(tmp))
                _tpm_public_key = (Path(tmp) / "key.pem").read_text(encoding="ascii")
        except SigningUnavailable:
            _tpm_failed_at = time.monotonic()
            raise
    return _tpm_public_key


def _tpm_sign(payload: bytes) -> Signature:
    public_key = _tpm_key()
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "payload.bin").write_bytes(payload)
        _tpm_load_key(work)
        _tpm(["tpm2_sign", "-Q", "-c", "key.ctx", "-g", "sha256", "-f", "plain", "-o", "signature.der", "payload.bin"], work)
        signature = (work / "signature.der").read_bytes()
    return Signature("tpm", ALGORITHM, base64.b64encode(signature).decode("ascii"), public_key)


# ----------------------------------------------------------------- software --
def _software_key() -> ec.EllipticCurvePrivateKey:
    path = _keys_dir("software") / "private_key.pem"
    if path.is_file():
        key = serialization.load_pem_private_key(path.read_bytes(), password=None)
        if not isinstance(key, ec.EllipticCurvePrivateKey):
            raise SigningUnavailable(f"{path} is not an elliptic-curve key")
        return key
    key = ec.generate_private_key(ec.SECP256R1())
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as out:
        out.write(
            key.private_bytes(
                serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
            )
        )
    log.warning("created a software signing key in %s: it is not protected by hardware", path)
    return key


def _public_pem(key: ec.EllipticCurvePrivateKey) -> str:
    return key.public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode("ascii")


def _software_sign(payload: bytes) -> Signature:
    key = _software_key()
    signature = key.sign(payload, ec.ECDSA(hashes.SHA256()))
    return Signature("software", ALGORITHM, base64.b64encode(signature).decode("ascii"), _public_pem(key))


# ------------------------------------------------------------------- public --
def _provider() -> str:
    """The provider that signs now: the configured one, or for `auto` the TPM when it works."""
    configured = config.SIGNING_PROVIDER
    if configured == "software":
        return "software"
    if configured not in ("tpm", "auto"):
        raise SigningUnavailable(f"signing.provider '{configured}' is not tpm, software or auto")
    try:
        _tpm_key()
        return "tpm"
    except SigningUnavailable:
        if configured == "tpm":
            raise SigningUnavailable(
                "signing.provider is tpm, but the TPM cannot be used on this machine"
            ) from None
        return "software"


def sign(payload: bytes) -> Signature:
    with _lock:
        return _tpm_sign(payload) if _provider() == "tpm" else _software_sign(payload)


def verify(payload: bytes, signature: str, public_key: str) -> bool:
    try:
        key = serialization.load_pem_public_key(public_key.encode("ascii"))
        if not isinstance(key, ec.EllipticCurvePublicKey):
            return False
        key.verify(base64.b64decode(signature, validate=True), payload, ec.ECDSA(hashes.SHA256()))
        return True
    except (InvalidSignature, ValueError, TypeError, UnicodeError):
        return False


def fingerprint(public_key: str) -> str:
    """SHA-256 of the public key (DER), to tell which key signed a record."""
    key = serialization.load_pem_public_key(public_key.encode("ascii"))
    der = key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    return hashlib.sha256(der).hexdigest()


def device_public_keys() -> dict[str, str]:
    """The public keys (PEM) this machine signs or has signed with, by provider. A record signed
    with any other key was not approved here, whatever its signature says."""
    keys: dict[str, str] = {}
    with _lock:
        try:
            keys["tpm"] = _tpm_key()
        except SigningUnavailable:
            pass
        if (config.DATA_DIR / "keys" / "software" / "private_key.pem").is_file():
            try:
                keys["software"] = _public_pem(_software_key())
            except (SigningUnavailable, ValueError):
                pass
    return keys


def describe() -> dict[str, Any]:
    """What signs on this machine, for the status and system pages."""
    out: dict[str, Any] = {"configured": config.SIGNING_PROVIDER, "algorithm": ALGORITHM}
    with _lock:
        try:
            provider = _provider()
            public_key = _tpm_key() if provider == "tpm" else _public_pem(_software_key())
            out.update(provider=provider, ready=True, public_key=public_key, fingerprint=fingerprint(public_key))
        except SigningUnavailable as exc:
            out.update(provider=None, ready=False, error=str(exc))
    return out
