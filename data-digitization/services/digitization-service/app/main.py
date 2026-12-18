# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""digitization-service: the Data Digitization API. The UI and any other client use only this; the
model services stay internal, and the evidence store runs in-process.

An observation moves: processing -> review -> approved (signed, then read-only) or rejected."""

from __future__ import annotations

import asyncio
import dataclasses
import logging
import re
from contextlib import asynccontextmanager
from typing import Annotated, Any, Literal

import httpx
from fastapi import FastAPI, File, Form, HTTPException, Path, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import AfterValidator, BaseModel, Field

from . import clients, config, documents, labels, ocr, pipeline, records, samples, signing, store, tags

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# httpx logs every request URL at INFO: status polls, and download links that carry access tokens.
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("digitization")

ObservationId = Annotated[str, Path(pattern="^[0-9a-f]{32}$")]


def _announce_signing() -> None:
    signer = signing.describe()
    if signer["provider"] == "tpm":
        log.info("approved observations are signed with the TPM key %s", signer["fingerprint"])
    elif signer["provider"] == "software":
        log.warning("no usable TPM: approved observations are signed with a software key file, not hardware")
    else:
        log.error("observations cannot be approved: %s", signer.get("error"))


@asynccontextmanager
async def lifespan(_: FastAPI):
    store.init_db()
    store.fail_interrupted()
    await asyncio.to_thread(_announce_signing)
    warm_up = asyncio.create_task(asyncio.to_thread(ocr.warm_up))
    yield
    warm_up.cancel()
    await clients.close()


app = FastAPI(
    title="Data Digitization API",
    version="1.0.0",
    lifespan=lifespan,
    docs_url="/api/docs",
    redoc_url=None,
    openapi_url="/api/openapi.json",
)


@app.exception_handler(LookupError)
async def not_found(_: Request, exc: LookupError) -> JSONResponse:
    return JSONResponse({"detail": "Not found"}, status_code=404)


@app.exception_handler(clients.ServiceError)
async def service_error(_: Request, exc: clients.ServiceError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=502)


def _person(value: str) -> str:
    """A name typed by a person: no control characters, never empty."""
    name = re.sub(r"[\x00-\x1f\x7f]", "", value).strip()
    if not name:
        raise ValueError("A name is required")
    return name


# There is no login: the reviewer is the name the person gives (see README, Security).
PersonName = Annotated[str, Field(min_length=1, max_length=100), AfterValidator(_person)]


def _public(observation: dict[str, Any], verification: bool = False) -> dict[str, Any]:
    """An observation as the API returns it: with the registry's view of its sample."""
    out = {k: v for k, v in observation.items() if k != "sample_hint"}
    # The stored file names are the service's own.
    out["sources"] = [{k: v for k, v in source.items() if k != "file"} for source in observation["sources"]]
    sample = samples.find(observation["sample_id"])
    out["sample_valid"] = sample is not None
    if observation["status"] != "approved":
        # Until approval the batch follows the registry; the signed record then fixes it.
        out["batch_id"] = sample.batch_id if sample else None
    if verification and observation["status"] == "approved":
        out["verified"] = records.verify(observation)["ok"]
    return out


async def _read_upload(file: UploadFile, limit: int = config.MAX_UPLOAD_BYTES) -> tuple[bytes, documents.Source]:
    data = await file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, f"The upload is larger than {config.MAX_UPLOAD_BYTES // (1024 * 1024)} MB")
    if not data:
        raise HTTPException(400, "The file is empty")
    try:
        return data, await asyncio.to_thread(documents.inspect, file.filename or "upload", data)
    except documents.Rejected as exc:
        raise HTTPException(415, str(exc)) from None


def _in_review(observation_id: str) -> dict[str, Any]:
    observation = store.get(observation_id)
    if observation["status"] != "review":
        raise HTTPException(409, f"The observation is {observation['status']}, not in review")
    return observation


# ------------------------------------------------------------------- status --
@app.get("/api/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/status")
async def status() -> dict[str, Any]:
    services = await clients.service_status()
    return {"ready": all(s["ready"] for s in services), "services": services}


@app.get("/api/config")
async def app_config() -> dict[str, Any]:
    return {
        "speech_to_text": {"model": config.STT_MODEL, "device": config.STT_DEVICE},
        "ocr": {
            "model": f"{config.OCR_DETECTION_MODEL} + {config.OCR_RECOGNITION_MODEL}",
            "device": config.OCR_DEVICE,
        },
        "vision_language": {"model": config.VLM_MODEL, "device": config.VLM_DEVICE},
        "signing": await asyncio.to_thread(signing.describe),
        "tags": tags.vocabulary(),
        "upload": {
            "max_mb": config.MAX_UPLOAD_BYTES // (1024 * 1024),
            "max_files": config.MAX_FILES,
            "max_pages": config.MAX_PAGES,
            "accept": [*documents.IMAGE_EXTENSIONS, *documents.PDF_EXTENSIONS, *documents.AUDIO_EXTENSIONS],
        },
    }


@app.get("/api/samples")
async def list_samples() -> list[dict[str, str]]:
    """The sample IDs an observation may be linked to (configs/samples.csv)."""
    return [samples.as_dict(s) for s in samples.registry()]


@app.post("/api/samples/scan")
async def scan_sample(file: Annotated[UploadFile, File()]) -> dict[str, Any]:
    """Reads the sample ID from a photo of a tube label: a barcode, else the printed text."""
    data, source = await _read_upload(file)
    if source.kind != "image":
        raise HTTPException(415, "Scan a photo of the label")
    return await asyncio.to_thread(labels.read, data)


# ------------------------------------------------------------- observations --
@app.get("/api/observations")
async def list_observations(
    status: Annotated[str | None, Query(pattern=f"^({'|'.join(store.STATUSES)})$")] = None,
    sample_id: Annotated[str | None, Query(max_length=64)] = None,
) -> list[dict[str, Any]]:
    found = await asyncio.to_thread(store.find, status, sample_id)
    return [await asyncio.to_thread(_public, o, True) for o in found]


@app.post("/api/observations", status_code=202)
async def capture(
    file: Annotated[list[UploadFile], File()],
    language: Annotated[str, Form(pattern="^[a-z]{2,8}$")] = config.STT_LANGUAGE,
    sample_id: Annotated[str | None, Form(max_length=64)] = None,
    sample_source: Annotated[Literal["scanned", "typed"], Form()] = "typed",
    captured_by: Annotated[str, Form(max_length=100)] = "",
) -> dict[str, Any]:
    """Stores the photos, scans and voice notes sent together (repeat `file`) as the evidence of one
    observation and starts reading them; poll the observation."""
    if len(file) > config.MAX_FILES:
        raise HTTPException(413, f"An observation holds at most {config.MAX_FILES} files")
    files: list[tuple[dict[str, Any], bytes]] = []
    remaining = config.MAX_UPLOAD_BYTES
    for upload in file:
        data, source = await _read_upload(upload, remaining)
        remaining -= len(data)
        files.append((dataclasses.asdict(source), data))
    pages = sum(source["pages"] for source, _ in files)
    if pages > config.MAX_PAGES:
        raise HTTPException(413, f"The observation has {pages} pages; the limit is {config.MAX_PAGES}")
    try:
        actor = _person(captured_by)
    except ValueError:
        actor = "unknown"
    observation = await asyncio.to_thread(
        store.create, files, language, (sample_id or "").strip() or None, sample_source, actor
    )
    pipeline.start(observation["id"])
    return _public(observation)


@app.get("/api/observations/{observation_id}")
async def get_observation(observation_id: ObservationId) -> dict[str, Any]:
    observation = store.get(observation_id)
    return {**_public(observation), "history": store.events(observation_id)}


class Edit(BaseModel):
    reviewer: PersonName
    text: str | None = Field(default=None, max_length=20000)
    tags: dict[str, str] | None = None
    sample_id: str | None = Field(default=None, max_length=64)
    # How the reviewer entered sample_id.
    sample_source: Literal["scanned", "typed"] = "typed"


@app.patch("/api/observations/{observation_id}")
async def edit_observation(observation_id: ObservationId, body: Edit) -> dict[str, Any]:
    """A reviewer's corrections; each changed field goes into the review history, old and new."""
    observation = _in_review(observation_id)
    fields = body.model_dump(exclude_unset=True, exclude={"reviewer", "sample_source"})
    if "tags" in fields:
        try:
            fields["tags"] = tags.validate(fields["tags"] or {}, strict=True)
        except tags.InvalidTags as exc:
            raise HTTPException(422, str(exc)) from None
    if "sample_id" in fields:
        typed = (fields["sample_id"] or "").strip()
        known = samples.find(typed)
        fields["sample_id"] = known.sample_id if known else typed or None
        # Scanning the label of the ID already there confirms it: that is recorded too.
        if fields["sample_id"] != observation["sample_id"] or body.sample_source == "scanned":
            fields["sample_source"] = body.sample_source if fields["sample_id"] else None
    if fields.get("text") is None:
        fields.pop("text", None)
    changes = {k: {"from": observation[k], "to": v} for k, v in fields.items() if observation[k] != v}
    if not changes:
        return {**_public(observation), "history": store.events(observation_id)}
    updated = store.update(observation_id, event=(body.reviewer, "edited", changes), **{k: fields[k] for k in changes})
    return {**_public(updated), "history": store.events(observation_id)}


class Reviewer(BaseModel):
    reviewer: PersonName


@app.post("/api/observations/{observation_id}/tags")
async def suggest_tags(observation_id: ObservationId, body: Reviewer) -> dict[str, Any]:
    """Maps the text as it is now to lab tags again, after the reviewer corrected it."""
    observation = _in_review(observation_id)
    warnings: list[str] = []
    suggested, _ = await pipeline.suggest_tags(observation["text"], warnings)
    if warnings:
        raise clients.ServiceError(warnings[0])
    updated = store.update(
        observation_id,
        event=(body.reviewer, "tags suggested", {"from": observation["tags"], "to": suggested}),
        tags=suggested,
    )
    return {**_public(updated), "history": store.events(observation_id)}


@app.post("/api/observations/{observation_id}/approve")
async def approve(observation_id: ObservationId, body: Reviewer) -> dict[str, Any]:
    """Signs the reviewed observation. From here it is a confirmed observation and read-only."""
    observation = _in_review(observation_id)
    if not observation["text"].strip():
        raise HTTPException(422, "The observation has no text")
    sample = samples.find(observation["sample_id"])
    if sample is None:
        raise HTTPException(422, "Link the observation to a sample ID from the registry before approving")
    reviewed = {
        **observation,
        "sample_id": sample.sample_id,
        "batch_id": sample.batch_id,
        "reviewed_by": body.reviewer,
        "approved_at": store.now(),
    }
    digests = await asyncio.to_thread(records.source_digests, observation)
    if digests != [source["sha256"] for source in observation["sources"]]:
        raise HTTPException(409, "An original file is missing or has changed since it was captured")
    payload = records.canonical(records.build(reviewed, store.events(observation_id), digests))
    try:
        signature = await asyncio.to_thread(signing.sign, payload)
    except signing.SigningUnavailable as exc:
        raise HTTPException(503, str(exc)) from None
    updated = store.update(
        observation_id,
        event=(body.reviewer, "approved", {"signed_with": signature.provider, "key": signing.fingerprint(signature.public_key)}),
        status="approved",
        sample_id=sample.sample_id,
        batch_id=sample.batch_id,
        reviewed_by=body.reviewer,
        approved_at=reviewed["approved_at"],
        signed_payload=payload.decode("utf-8"),
        signature=signature.signature,
        signature_algorithm=signature.algorithm,
        signature_provider=signature.provider,
        public_key=signature.public_key,
    )
    return {**_public(updated, verification=True), "history": store.events(observation_id)}


class Rejection(Reviewer):
    reason: str = Field(min_length=1, max_length=500)


@app.post("/api/observations/{observation_id}/reject")
async def reject(observation_id: ObservationId, body: Rejection) -> dict[str, Any]:
    """Sets a draft aside (unreadable, wrong file). The evidence stays; nothing is signed."""
    _in_review(observation_id)
    updated = store.update(
        observation_id, event=(body.reviewer, "rejected", {"reason": body.reason.strip()}), status="rejected"
    )
    return {**_public(updated), "history": store.events(observation_id)}


@app.post("/api/observations/{observation_id}/process", status_code=202)
async def process_again(observation_id: ObservationId) -> dict[str, Any]:
    """Reads the stored originals again, after a failure."""
    observation = store.get(observation_id)
    if observation["status"] != "error" or pipeline.is_running(observation_id):
        raise HTTPException(409, "Only an observation that failed can be processed again")
    updated = store.update(observation_id, event=("system", "processed again", {}), status="processing", error=None)
    pipeline.start(observation_id)
    return _public(updated)


@app.delete("/api/observations/{observation_id}", status_code=204)
async def delete_observation(observation_id: ObservationId) -> None:
    """Removes a draft and its files. A confirmed observation is a record: it cannot be deleted."""
    if store.get(observation_id)["status"] == "approved":
        raise HTTPException(409, "A confirmed observation cannot be deleted")
    pipeline.cancel(observation_id)
    await asyncio.to_thread(store.delete, observation_id)


# ----------------------------------------------------------------- evidence --
@app.get("/api/observations/{observation_id}/originals/{number}")
async def original(observation_id: ObservationId, number: Annotated[int, Path(ge=1, le=999)]) -> FileResponse:
    """One of the observation's files exactly as it was uploaded, counted from 1 in the order captured."""
    observation = store.get(observation_id)
    if number > len(observation["sources"]):
        raise LookupError(observation_id)
    path = store.original_path(observation, number)
    if not path.is_file():
        raise LookupError(observation_id)
    return FileResponse(
        path,
        media_type=observation["sources"][number - 1]["media_type"],
        filename=f"observation-{observation_id[:8]}-{number}{path.suffix}",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"},
    )


@app.get("/api/observations/{observation_id}/pages/{number}")
async def page(observation_id: ObservationId, number: Annotated[int, Path(ge=1, le=999)]) -> FileResponse:
    """A page of the observation's photos and scans, as OCR and the vision-language model saw it.
    Pages are numbered through all of them, in the order captured."""
    store.get(observation_id)
    path = store.page_path(observation_id, number)
    if not path.is_file():
        raise LookupError(observation_id)
    return FileResponse(
        path, media_type="image/jpeg", headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "private, no-store"}
    )


@app.get("/api/observations/{observation_id}/verification")
async def verification(observation_id: ObservationId) -> dict[str, Any]:
    """Whether a confirmed observation still matches what was signed."""
    observation = store.get(observation_id)
    if observation["status"] != "approved":
        raise HTTPException(409, "Only a confirmed observation has a signature to verify")
    return await asyncio.to_thread(records.verify, observation)


@app.get("/api/observations/{observation_id}/record")
async def record(observation_id: ObservationId) -> dict[str, Any]:
    """The confirmed observation as it is handed on: the signed record, exactly as signed, with its
    signature and public key."""
    observation = store.get(observation_id)
    if observation["status"] != "approved":
        raise HTTPException(409, "The observation is not confirmed yet")
    return {
        "signed_record": observation["signed_payload"],
        "signature": observation["signature"],
        "algorithm": observation["signature_algorithm"],
        "signed_with": observation["signature_provider"],
        "public_key": observation["public_key"],
    }


# ------------------------------------------------------------------ metrics --
@app.get("/api/metrics")
async def metrics() -> dict[str, Any]:
    """Hardware metrics from the performance-tools metrics-collector, when it runs."""
    out: dict[str, Any] = {"available": False}
    try:
        for key, path in (("metrics", "/metrics"), ("platform", "/platform-info")):
            resp = await clients.http().get(f"{config.METRICS_URL}{path}", timeout=5)
            if resp.status_code == 200:
                out[key] = resp.json()
                out["available"] = True
    except httpx.HTTPError:
        pass
    return out
