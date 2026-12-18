# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""The observation life cycle through the API, with the model services replaced by fixed readings:
capture -> review -> approve (signed) -> verification, and what must be refused on the way."""

import hashlib
import io
import json
import sqlite3
import time
from pathlib import Path
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import clients, config, labels, ocr, pipeline, records, signing, store
from app.main import app

REVIEWER = {"reviewer": "Scientist A"}
VOICE = b"\x1a\x45\xdf\xa3" + b"\0" * 64


def _photo() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (320, 200), "white").save(out, format="JPEG")
    return out.getvalue()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    async def read_page(_: bytes) -> str:
        return "S-12 looks cloudy, slight yellow tint"

    async def map_tags(_: str) -> dict[str, str]:
        return {"appearance": "turbid", "colour": "yellow"}

    async def transcribe(*_: Any) -> dict[str, Any]:
        return {"text": "Sample S 13 looks clear.", "language": "en", "duration": 4.0}

    monkeypatch.setattr(clients, "read_page", read_page)
    monkeypatch.setattr(clients, "map_tags", map_tags)
    monkeypatch.setattr(clients, "transcribe", transcribe)
    monkeypatch.setattr(pipeline, "_ocr_page", lambda _: ("S-1Z looks cloudy, slight yellow tint", [0.9]))
    monkeypatch.setattr(ocr, "warm_up", lambda: None)
    monkeypatch.setattr(labels, "_printed_text", lambda _: "")
    with TestClient(app) as test_client:
        yield test_client


def _wait(client: TestClient, response: Any) -> dict[str, Any]:
    assert response.status_code == 202, response.text
    observation_id = response.json()["id"]
    for _ in range(100):
        observation = client.get(f"/api/observations/{observation_id}").json()
        if observation["status"] != "processing":
            return observation
        time.sleep(0.05)
    raise AssertionError("the observation is still processing")


def _capture(client: TestClient, name: str = "note.jpg", data: bytes | None = None, **form: str) -> dict[str, Any]:
    return _wait(client, client.post("/api/observations", files={"file": (name, data or _photo())}, data=form))


def _capture_together(client: TestClient, *files: tuple[str, bytes], **form: str) -> dict[str, Any]:
    """Several files sent as one observation, in this order."""
    return _wait(client, client.post("/api/observations", files=[("file", f) for f in files], data=form))


def _approved(client: TestClient) -> dict[str, Any]:
    observation = _capture(client)
    response = client.post(f"/api/observations/{observation['id']}/approve", json=REVIEWER)
    assert response.status_code == 200, response.text
    return response.json()


def test_a_photo_becomes_a_draft_with_both_readings_tags_and_its_sample(client: TestClient) -> None:
    observation = _capture(client)
    assert observation["status"] == "review"
    assert observation["text"] == "S-12 looks cloudy, slight yellow tint"
    assert observation["readings"]["ocr"]["text"].startswith("S-1Z")
    assert observation["comparison"]["segments"][0] == {"same": False, "ocr": "S-1Z", "vision": "S-12"}
    assert observation["tags"] == {"appearance": "turbid", "colour": "yellow"}
    assert (observation["sample_id"], observation["batch_id"], observation["sample_valid"]) == ("S-12", "B-7", True)
    assert client.get(f"/api/observations/{observation['id']}/pages/1").headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/observations/{observation['id']}/originals/1").content == _photo()
    assert client.get(f"/api/observations/{observation['id']}/originals/2").status_code == 404
    assert [(s["kind"], s["name"]) for s in observation["sources"]] == [("image", "note.jpg")]
    assert "file" not in observation["sources"][0]


def test_a_voice_note_becomes_a_draft(client: TestClient) -> None:
    observation = _capture(client, "voice.webm", VOICE)
    assert observation["status"] == "review"
    assert observation["text"] == "Sample S 13 looks clear."
    assert observation["sample_id"] == "S-13" and observation["comparison"] is None


def test_a_photo_and_a_voice_note_captured_together_are_one_observation(client: TestClient) -> None:
    before = len(client.get("/api/observations").json())
    observation = _capture_together(client, ("note.jpg", _photo()), ("voice.webm", VOICE))
    assert len(client.get("/api/observations").json()) == before + 1
    assert observation["status"] == "review" and observation["warnings"] == []
    assert [(s["kind"], s["pages"]) for s in observation["sources"]] == [("image", 1), ("audio", 0)]

    # One text in the order captured; each reading is kept; only what was written is compared.
    assert observation["text"] == "S-12 looks cloudy, slight yellow tint\n\nSample S 13 looks clear."
    assert set(observation["readings"]) == {"ocr", "vision_language", "speech_to_text"}
    assert observation["readings"]["speech_to_text"]["text"] == "Sample S 13 looks clear."
    assert observation["comparison"]["segments"][0] == {"same": False, "ocr": "S-1Z", "vision": "S-12"}
    assert {"ocr_seconds", "vision_seconds", "stt_seconds"} <= set(observation["timings"])
    # Both name a sample: the first is proposed, the other offered.
    assert (observation["sample_id"], observation["sample_suggestions"]) == ("S-12", ["S-13"])

    url = f"/api/observations/{observation['id']}"
    assert client.get(f"{url}/originals/1").content == _photo()
    assert client.get(f"{url}/originals/2").content == VOICE
    assert client.get(f"{url}/originals/2").headers["content-type"] == "audio/webm"
    assert client.get(f"{url}/pages/1").status_code == 200 and client.get(f"{url}/pages/2").status_code == 404

    # One approval signs one record that covers both files.
    approved = client.post(f"{url}/approve", json=REVIEWER).json()
    assert approved["status"] == "approved" and approved["verified"] is True
    signed = json.loads(client.get(f"{url}/record").json()["signed_record"])
    assert [s["sha256"] for s in signed["sources"]] == [hashlib.sha256(_photo()).hexdigest(), hashlib.sha256(VOICE).hexdigest()]
    assert set(signed["extraction"]["models"]) == {"ocr", "vision_language", "speech_to_text", "tags"}

    store.original_path(store.get(observation["id"]), 2).write_bytes(b"another recording")
    failed = [c["name"] for c in client.get(f"{url}/verification").json()["checks"] if not c["ok"]]
    assert failed == ["original"]


def test_several_photos_are_read_as_the_pages_of_one_observation(client: TestClient) -> None:
    observation = _capture_together(client, ("page-1.jpg", _photo()), ("page-2.jpg", _photo()))
    assert observation["pages"] == 2
    assert observation["text"] == "S-12 looks cloudy, slight yellow tint\n\nS-12 looks cloudy, slight yellow tint"
    assert client.get(f"/api/observations/{observation['id']}/pages/2").status_code == 200


def test_a_voice_note_that_cannot_be_transcribed_leaves_the_photo_in_the_draft(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(*_: Any) -> dict[str, Any]:
        raise clients.ServiceError("Speech to text is not reachable")

    monkeypatch.setattr(clients, "transcribe", down)
    observation = _capture_together(client, ("note.jpg", _photo()), ("voice.webm", VOICE))
    assert observation["status"] == "review"
    assert observation["text"] == "S-12 looks cloudy, slight yellow tint"
    assert "speech_to_text" not in observation["readings"]
    assert any("voice note" in warning for warning in observation["warnings"])


def test_one_bad_file_refuses_the_whole_capture(client: TestClient) -> None:
    before = len(client.get("/api/observations").json())
    files = [("file", ("note.jpg", _photo())), ("file", ("note.png", b"not an image"))]
    assert client.post("/api/observations", files=files).status_code == 415
    assert len(client.get("/api/observations").json()) == before


def test_an_observation_is_limited_in_files_pages_and_size(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    two_photos = [("file", ("a.jpg", _photo())), ("file", ("b.jpg", _photo()))]
    with monkeypatch.context() as limit:
        limit.setattr(config, "MAX_FILES", 1)
        assert client.post("/api/observations", files=two_photos).status_code == 413
    with monkeypatch.context() as limit:
        limit.setattr(config, "MAX_PAGES", 1)
        assert client.post("/api/observations", files=two_photos).status_code == 413
    with monkeypatch.context() as limit:
        limit.setattr(config, "MAX_UPLOAD_BYTES", len(_photo()) + 10)
        assert client.post("/api/observations", files=two_photos).status_code == 413


def test_an_upload_that_is_not_a_photo_scan_or_voice_note_is_refused(client: TestClient) -> None:
    assert client.post("/api/observations", files={"file": ("note.png", b"not an image")}).status_code == 415
    assert client.post("/api/observations", files={"file": ("run.exe", b"MZ")}).status_code == 415
    assert client.post("/api/observations", files={"file": ("note.png", b"")}).status_code == 400


def test_corrections_go_into_the_review_history(client: TestClient) -> None:
    observation = _capture(client)
    url = f"/api/observations/{observation['id']}"
    edited = client.patch(url, json={**REVIEWER, "text": "S-12 looks cloudy", "tags": {"appearance": "slightly turbid"}}).json()
    assert edited["text"] == "S-12 looks cloudy" and edited["tags"] == {"appearance": "slightly turbid"}
    last = edited["history"][-1]
    assert (last["actor"], last["action"]) == ("Scientist A", "edited")
    assert last["details"]["text"] == {"from": "S-12 looks cloudy, slight yellow tint", "to": "S-12 looks cloudy"}
    assert client.patch(url, json={**REVIEWER, "tags": {"appearance": "sparkly"}}).status_code == 422
    assert client.patch(url, json={"reviewer": "  ", "text": "x"}).status_code == 422


def test_an_observation_cannot_be_approved_without_a_sample_from_the_registry(client: TestClient) -> None:
    observation = _capture(client, sample_id="S-99")
    assert (observation["sample_id"], observation["sample_valid"]) == ("S-99", False)
    url = f"/api/observations/{observation['id']}"
    assert client.post(f"{url}/approve", json=REVIEWER).status_code == 422
    assert client.patch(url, json={**REVIEWER, "sample_id": "s-12"}).json()["sample_id"] == "S-12"
    assert client.post(f"{url}/approve", json=REVIEWER).status_code == 200


def test_approval_signs_the_record_and_makes_it_read_only(client: TestClient) -> None:
    approved = _approved(client)
    url = f"/api/observations/{approved['id']}"
    assert (approved["status"], approved["reviewed_by"], approved["signature_provider"]) == ("approved", "Scientist A", "software")
    assert approved["verified"] is True
    record = client.get(f"{url}/record").json()
    assert signing.verify(record["signed_record"].encode(), record["signature"], record["public_key"])
    assert '"sample_id":"S-12"' in record["signed_record"] and '"batch_id":"B-7"' in record["signed_record"]

    assert client.patch(url, json={**REVIEWER, "text": "changed"}).status_code == 409
    assert client.post(f"{url}/approve", json=REVIEWER).status_code == 409
    assert client.delete(url).status_code == 409


@pytest.mark.parametrize(
    ("tamper", "failed_check"),
    [
        ("UPDATE observations SET text = 'S-12 looks clear' WHERE id = ?", "record"),
        ("UPDATE observations SET sample_id = 'S-13' WHERE id = ?", "record"),
        ("UPDATE observations SET readings = '{}' WHERE id = ?", "readings"),
        ("DELETE FROM review_events WHERE observation_id = ? AND action = 'extracted'", "history"),
        ("UPDATE observations SET signed_payload = replace(signed_payload, 'cloudy', 'clear') WHERE id = ?", "signature"),
    ],
)
def test_a_change_after_approval_is_detected(client: TestClient, tamper: str, failed_check: str) -> None:
    approved = _approved(client)
    url = f"/api/observations/{approved['id']}/verification"
    assert client.get(url).json()["ok"] is True

    with sqlite3.connect(store.DB_PATH) as conn:
        conn.execute(tamper, (approved["id"],))
    verification = client.get(url).json()
    assert verification["ok"] is False
    assert failed_check in [c["name"] for c in verification["checks"] if not c["ok"]]


def test_a_changed_original_file_is_detected(client: TestClient) -> None:
    approved = _approved(client)
    store.original_path(store.get(approved["id"]), 1).write_bytes(b"another file")
    verification = client.get(f"/api/observations/{approved['id']}/verification").json()
    assert [c["name"] for c in verification["checks"] if not c["ok"]] == ["original"]


# The observations table of a store from when an observation held exactly one file.
_SINGLE_FILE_SCHEMA = """
CREATE TABLE observations (
    id TEXT PRIMARY KEY, status TEXT NOT NULL, error TEXT, warnings TEXT NOT NULL DEFAULT '[]',
    source_kind TEXT NOT NULL, source_name TEXT NOT NULL, source_file TEXT NOT NULL,
    source_media_type TEXT NOT NULL, source_sha256 TEXT NOT NULL, source_size INTEGER NOT NULL,
    language TEXT NOT NULL DEFAULT 'auto', pages INTEGER NOT NULL DEFAULT 0,
    readings TEXT NOT NULL DEFAULT '{}', comparison TEXT, text TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '{}', sample_id TEXT, sample_hint TEXT, sample_source TEXT,
    sample_suggestions TEXT NOT NULL DEFAULT '[]', batch_id TEXT, timings TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, reviewed_by TEXT, approved_at TEXT,
    signed_payload TEXT, signature TEXT, signature_algorithm TEXT, signature_provider TEXT, public_key TEXT
);
"""


def test_a_store_from_before_several_files_is_upgraded_and_its_signed_records_still_verify(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "observations.db")
    monkeypatch.setattr(store, "EVIDENCE_DIR", tmp_path / "evidence")
    observation_id, photo = "0" * 32, _photo()
    (tmp_path / "evidence" / observation_id).mkdir(parents=True)
    (tmp_path / "evidence" / observation_id / "original.jpg").write_bytes(photo)

    def digest(value: Any) -> str:
        return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    # A record exactly as the single-file version signed it.
    signed = {
        "schema": "hl-ai-data-digitization/confirmed-observation/v1",
        "observation_id": observation_id,
        "sample_id": "S-12",
        "sample_source": "note",
        "batch_id": "B-7",
        "text": "S-12 looks cloudy",
        "tags": {"appearance": "turbid"},
        "source": {
            "kind": "image", "name": "note.jpg", "media_type": "image/jpeg",
            "size_bytes": len(photo), "sha256": hashlib.sha256(photo).hexdigest(),
        },  # fmt: skip
        "extraction": {"models": {"ocr": "x"}, "readings_sha256": digest({"readings": {}, "comparison": None})},
        "review_history_sha256": digest([]),
        "captured_at": "2026-12-17T10:00:00+00:00",
        "reviewed_by": "Scientist A",
        "approved_at": "2026-12-17T10:05:00+00:00",
    }
    payload = json.dumps(signed, sort_keys=True, separators=(",", ":")).encode()
    signature = signing.sign(payload)
    with sqlite3.connect(store.DB_PATH) as conn:
        conn.executescript(_SINGLE_FILE_SCHEMA)
        conn.execute(
            "INSERT INTO observations (id, status, source_kind, source_name, source_file, source_media_type, source_sha256, "
            "source_size, pages, text, tags, sample_id, sample_source, batch_id, created_at, updated_at, reviewed_by, "
            "approved_at, signed_payload, signature, signature_algorithm, signature_provider, public_key) "
            "VALUES (?, 'approved', 'image', 'note.jpg', 'original.jpg', 'image/jpeg', ?, ?, 1, ?, ?, 'S-12', 'note', 'B-7', "
            "?, ?, 'Scientist A', ?, ?, ?, ?, ?, ?)",
            (
                observation_id, signed["source"]["sha256"], len(photo), signed["text"], json.dumps(signed["tags"]),
                signed["captured_at"], signed["approved_at"], signed["approved_at"], payload.decode(),
                signature.signature, signature.algorithm, signature.provider, signature.public_key,
            ),  # fmt: skip
        )

    store.init_db()
    store.init_db()  # starting again changes nothing
    upgraded = store.get(observation_id)
    assert "source_file" not in upgraded
    assert upgraded["sources"] == [
        {"kind": "image", "name": "note.jpg", "file": "original.jpg", "media_type": "image/jpeg",
         "sha256": signed["source"]["sha256"], "size": len(photo), "pages": 1}
    ]  # fmt: skip
    assert upgraded["signed_payload"] == payload.decode()
    assert store.original_path(upgraded, 1).read_bytes() == photo
    assert records.verify(upgraded)["ok"] is True

    store.original_path(upgraded, 1).write_bytes(b"another file")
    assert [c["name"] for c in records.verify(upgraded)["checks"] if not c["ok"]] == ["original"]


def test_a_record_signed_with_a_foreign_key_is_detected(client: TestClient) -> None:
    """Re-signing a changed record with another key gives a valid signature, but not this machine's."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    approved = _approved(client)
    foreign = ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
    ).decode()
    with sqlite3.connect(store.DB_PATH) as conn:
        conn.execute("UPDATE observations SET public_key = ? WHERE id = ?", (foreign, approved["id"]))
    failed = [c["name"] for c in client.get(f"/api/observations/{approved['id']}/verification").json()["checks"] if not c["ok"]]
    assert "key" in failed and "signature" in failed


def _label(text: str, barcode_format: str = "QRCode") -> bytes:
    """A photo of a tube label carrying `text` as a barcode."""
    import numpy as np
    import zxingcpp

    code = np.array(zxingcpp.write_barcode(getattr(zxingcpp.BarcodeFormat, barcode_format), text, width=300, height=120))
    photo = Image.new("L", (800, 500), 255)
    photo.paste(Image.fromarray(code), (200, 150))
    out = io.BytesIO()
    photo.save(out, format="PNG")
    return out.getvalue()


def _scan(client: TestClient, data: bytes, name: str = "label.png") -> dict[str, Any]:
    response = client.post("/api/samples/scan", files={"file": (name, data)})
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.filterwarnings("ignore:write_barcode:DeprecationWarning")
class TestLabelScan:
    @pytest.mark.parametrize("barcode_format", ["QRCode", "Code128", "DataMatrix"])
    def test_a_barcode_gives_the_sample_and_its_batch(self, client: TestClient, barcode_format: str) -> None:
        result = _scan(client, _label("S-12", barcode_format))
        assert (result["sample_id"], result["valid"], result["batch_id"], result["method"]) == ("S-12", True, "B-7", "barcode")

    def test_a_barcode_that_is_not_in_the_registry_is_reported_as_read(self, client: TestClient) -> None:
        result = _scan(client, _label("S-99"))
        assert (result["sample_id"], result["valid"], result["batch_id"], result["method"]) == ("S-99", False, None, "barcode")

    def test_a_printed_label_is_read_as_text(self, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(labels, "_printed_text", lambda _: "Sample S 13\nRun 7")
        result = _scan(client, _photo(), "label.jpg")
        assert (result["sample_id"], result["valid"], result["method"]) == ("S-13", True, "text")

    def test_a_misread_printed_id_is_reported_rather_than_a_barcode_that_is_no_id(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(labels, "_printed_text", lambda _: "1S-10")
        result = _scan(client, _label("https://example.com/x"))
        assert (result["sample_id"], result["valid"], result["method"], result["suggestions"]) == ("1S-10", False, "text", ["S-10"])

    def test_a_photo_with_no_label_gives_no_sample(self, client: TestClient) -> None:
        result = _scan(client, _photo(), "label.jpg")
        assert (result["sample_id"], result["valid"], result["method"]) == (None, False, None)

    def test_only_a_photo_can_be_scanned(self, client: TestClient) -> None:
        assert client.post("/api/samples/scan", files={"file": ("voice.webm", VOICE)}).status_code == 415
        assert client.post("/api/samples/scan", files={"file": ("label.png", b"not an image")}).status_code == 415


def test_how_the_sample_id_was_entered_is_recorded_and_signed(client: TestClient) -> None:
    from_note = _capture(client)
    assert from_note["sample_source"] == "note"
    url = f"/api/observations/{from_note['id']}"

    typed = client.patch(url, json={**REVIEWER, "sample_id": "S-13"}).json()
    assert (typed["sample_id"], typed["sample_source"]) == ("S-13", "typed")
    text_only = client.patch(url, json={**REVIEWER, "text": "S-13 looks cloudy", "sample_id": "S-13"}).json()
    assert text_only["sample_source"] == "typed"
    confirmed = client.patch(url, json={**REVIEWER, "sample_id": "S-13", "sample_source": "scanned"}).json()
    assert confirmed["sample_source"] == "scanned"
    assert confirmed["history"][-1]["details"] == {"sample_source": {"from": "typed", "to": "scanned"}}

    assert client.post(f"{url}/approve", json=REVIEWER).status_code == 200
    assert '"sample_source":"scanned"' in client.get(f"{url}/record").json()["signed_record"]

    scanned_at_capture = _capture(client, sample_id="S-10", sample_source="scanned")
    assert (scanned_at_capture["sample_id"], scanned_at_capture["sample_source"]) == ("S-10", "scanned")
    with sqlite3.connect(store.DB_PATH) as conn:
        conn.execute("UPDATE observations SET sample_source = 'typed' WHERE id = ?", (from_note["id"],))
    failed = [c["name"] for c in client.get(f"{url}/verification").json()["checks"] if not c["ok"]]
    assert failed == ["record"]


def test_a_rejected_draft_is_kept_unsigned_and_can_be_deleted(client: TestClient) -> None:
    observation = _capture(client)
    url = f"/api/observations/{observation['id']}"
    rejected = client.post(f"{url}/reject", json={**REVIEWER, "reason": "Wrong page"}).json()
    assert rejected["status"] == "rejected" and rejected["signature"] is None
    assert client.get("/api/observations", params={"status": "rejected"}).json()[0]["id"] == observation["id"]
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404


def test_one_failed_reading_still_gives_a_draft_with_a_warning(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def no_ocr(_: Any) -> None:
        raise ocr.OcrUnavailable("no models")

    monkeypatch.setattr(pipeline, "_ocr_page", no_ocr)
    observation = _capture(client)
    assert observation["status"] == "review" and observation["comparison"] is None
    assert "ocr" not in observation["readings"] and observation["warnings"]


def test_a_failed_observation_can_be_processed_again(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def down(_: bytes) -> str:
        raise clients.ServiceError("Reading the page is not reachable")

    def no_ocr(_: Any) -> None:
        raise ocr.OcrUnavailable("no models")

    with monkeypatch.context() as broken:
        broken.setattr(clients, "read_page", down)
        broken.setattr(pipeline, "_ocr_page", no_ocr)
        observation = _capture(client)
    assert observation["status"] == "error"
    assert client.post(f"/api/observations/{observation['id']}/process").status_code == 202
    for _ in range(100):
        if client.get(f"/api/observations/{observation['id']}").json()["status"] == "review":
            return
        time.sleep(0.05)
    raise AssertionError("the observation was not processed again")
