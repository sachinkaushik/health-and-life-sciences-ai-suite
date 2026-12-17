# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""The observation life cycle through the API, with the model services replaced by fixed readings:
capture -> review -> approve (signed) -> verification, and what must be refused on the way."""

import io
import sqlite3
import time
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import clients, labels, ocr, pipeline, signing, store
from app.main import app

REVIEWER = {"reviewer": "Scientist A"}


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


def _capture(client: TestClient, name: str = "note.jpg", data: bytes | None = None, **form: str) -> dict[str, Any]:
    response = client.post("/api/observations", files={"file": (name, data or _photo())}, data=form)
    assert response.status_code == 202, response.text
    observation_id = response.json()["id"]
    for _ in range(100):
        observation = client.get(f"/api/observations/{observation_id}").json()
        if observation["status"] != "processing":
            return observation
        time.sleep(0.05)
    raise AssertionError("the observation is still processing")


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
    assert client.get(f"/api/observations/{observation['id']}/original").content == _photo()


def test_a_voice_note_becomes_a_draft(client: TestClient) -> None:
    observation = _capture(client, "voice.webm", b"\x1a\x45\xdf\xa3" + b"\0" * 64)
    assert observation["status"] == "review"
    assert observation["text"] == "Sample S 13 looks clear."
    assert observation["sample_id"] == "S-13" and observation["comparison"] is None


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
    store.original_path(store.get(approved["id"])).write_bytes(b"another file")
    verification = client.get(f"/api/observations/{approved['id']}/verification").json()
    assert [c["name"] for c in verification["checks"] if not c["ok"]] == ["original"]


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
        assert client.post("/api/samples/scan", files={"file": ("voice.webm", b"\x1a\x45\xdf\xa3" + b"\0" * 64)}).status_code == 415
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
