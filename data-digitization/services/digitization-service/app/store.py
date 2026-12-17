# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""The evidence store: observations and their review history in SQLite, and next to it, per
observation, the original file exactly as uploaded and the page images made from it.

    <DATA_DIR>/observations.db
    <DATA_DIR>/evidence/<observation id>/original.<ext>
    <DATA_DIR>/evidence/<observation id>/pages/page-001.jpg ...

File names come from the service, never from the upload."""

from __future__ import annotations

import hashlib
import json
import shutil
import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from . import config

DB_PATH = config.DATA_DIR / "observations.db"
EVIDENCE_DIR = config.DATA_DIR / "evidence"

STATUSES = ("processing", "review", "approved", "rejected", "error")

SCHEMA = """
CREATE TABLE IF NOT EXISTS observations (
    id TEXT PRIMARY KEY,
    status TEXT NOT NULL,
    error TEXT,
    warnings TEXT NOT NULL DEFAULT '[]',
    source_kind TEXT NOT NULL,
    source_name TEXT NOT NULL,
    source_file TEXT NOT NULL,
    source_media_type TEXT NOT NULL,
    source_sha256 TEXT NOT NULL,
    source_size INTEGER NOT NULL,
    language TEXT NOT NULL DEFAULT 'auto',
    pages INTEGER NOT NULL DEFAULT 0,
    readings TEXT NOT NULL DEFAULT '{}',
    comparison TEXT,
    text TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '{}',
    sample_id TEXT,
    sample_hint TEXT,
    sample_source TEXT,
    sample_suggestions TEXT NOT NULL DEFAULT '[]',
    batch_id TEXT,
    timings TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    reviewed_by TEXT,
    approved_at TEXT,
    signed_payload TEXT,
    signature TEXT,
    signature_algorithm TEXT,
    signature_provider TEXT,
    public_key TEXT
);
CREATE TABLE IF NOT EXISTS review_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    observation_id TEXT NOT NULL REFERENCES observations(id) ON DELETE CASCADE,
    at TEXT NOT NULL,
    actor TEXT NOT NULL,
    action TEXT NOT NULL,
    details TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS review_events_observation ON review_events(observation_id, seq);
"""

_JSON_COLUMNS = ("warnings", "readings", "comparison", "tags", "sample_suggestions", "timings")
_UPDATABLE = {
    "status", "error", "warnings", "pages", "readings", "comparison", "text", "tags", "sample_id",
    "sample_source", "sample_suggestions", "batch_id", "timings", "reviewed_by", "approved_at", "signed_payload",
    "signature", "signature_algorithm", "signature_provider", "public_key",
}  # fmt: skip

_lock = threading.Lock()


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    with _lock:
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()


def init_db() -> None:
    EVIDENCE_DIR.mkdir(parents=True, exist_ok=True)
    with _db() as conn:
        conn.executescript(SCHEMA)
        # A store made before sample_source existed: its sample IDs all came from the note.
        if "sample_source" not in {row["name"] for row in conn.execute("PRAGMA table_info(observations)")}:
            conn.execute("ALTER TABLE observations ADD COLUMN sample_source TEXT")
            conn.execute("UPDATE observations SET sample_source = 'note' WHERE sample_id IS NOT NULL")


def _out(row: sqlite3.Row) -> dict[str, Any]:
    out = dict(row)
    for column in _JSON_COLUMNS:
        out[column] = json.loads(row[column]) if row[column] is not None else None
    return out


# ------------------------------------------------------------- observations --
def create(
    source: dict[str, Any], data: bytes, language: str, sample_hint: str | None, sample_source: str, actor: str
) -> dict[str, Any]:
    """Stores the original file and a new observation in `processing`. `sample_source` says how the
    person gave `sample_hint`: scanned | typed."""
    observation_id = uuid.uuid4().hex
    folder = EVIDENCE_DIR / observation_id
    folder.mkdir(parents=True)
    file_name = f"original{source['extension']}"
    (folder / file_name).write_bytes(data)
    digest = hashlib.sha256(data).hexdigest()
    stamp = now()
    with _db() as conn:
        conn.execute(
            "INSERT INTO observations (id, status, source_kind, source_name, source_file, source_media_type, "
            "source_sha256, source_size, language, pages, sample_hint, sample_source, created_at, updated_at) "
            "VALUES (?, 'processing', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                observation_id, source["kind"], source["name"], file_name, source["media_type"],
                digest, len(data), language, source["pages"], sample_hint,
                sample_source if sample_hint else None, stamp, stamp,
            ),  # fmt: skip
        )
        _add_event(conn, observation_id, actor, "captured", {"file": source["name"], "sha256": digest})
    return get(observation_id)


def get(observation_id: str) -> dict[str, Any]:
    with _db() as conn:
        row = conn.execute("SELECT * FROM observations WHERE id = ?", (observation_id,)).fetchone()
    if row is None:
        raise LookupError(observation_id)
    return _out(row)


def find(status: str | None = None, sample_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    clauses, values = [], []
    if status:
        clauses.append("status = ?")
        values.append(status)
    if sample_id:
        clauses.append("sample_id = ? COLLATE NOCASE")
        values.append(sample_id)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    with _db() as conn:
        rows = conn.execute(
            f"SELECT * FROM observations {where} ORDER BY created_at DESC LIMIT ?",  # noqa: S608 - fixed clauses
            (*values, limit),
        ).fetchall()
    return [_out(r) for r in rows]


def update(observation_id: str, event: tuple[str, str, dict[str, Any]] | None = None, **fields: Any) -> dict[str, Any]:
    """Sets the fields and, in the same transaction, appends `event` (actor, action, details)."""
    unknown = set(fields) - _UPDATABLE
    if unknown:
        raise ValueError(f"not updatable: {sorted(unknown)}")
    for column in _JSON_COLUMNS:
        if column in fields and fields[column] is not None:
            fields[column] = json.dumps(fields[column], ensure_ascii=False)
    fields["updated_at"] = now()
    assignments = ", ".join(f"{column} = ?" for column in fields)
    with _db() as conn:
        cursor = conn.execute(
            f"UPDATE observations SET {assignments} WHERE id = ?",  # noqa: S608 - columns checked above
            (*fields.values(), observation_id),
        )
        if cursor.rowcount == 0:
            raise LookupError(observation_id)
        if event:
            _add_event(conn, observation_id, *event)
    return get(observation_id)


def delete(observation_id: str) -> None:
    with _db() as conn:
        conn.execute("DELETE FROM observations WHERE id = ?", (observation_id,))
    shutil.rmtree(EVIDENCE_DIR / observation_id, ignore_errors=True)


def fail_interrupted() -> None:
    """At start: nothing is processing any more, so what a restart cut short is marked failed."""
    with _db() as conn:
        conn.execute(
            "UPDATE observations SET status = 'error', error = ?, updated_at = ? WHERE status = 'processing'",
            ("Processing was interrupted by a restart. Process it again.", now()),
        )


# ----------------------------------------------------------- review history --
def _add_event(conn: sqlite3.Connection, observation_id: str, actor: str, action: str, details: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO review_events (observation_id, at, actor, action, details) VALUES (?, ?, ?, ?, ?)",
        (observation_id, now(), actor, action, json.dumps(details, ensure_ascii=False)),
    )


def events(observation_id: str) -> list[dict[str, Any]]:
    with _db() as conn:
        rows = conn.execute(
            "SELECT at, actor, action, details FROM review_events WHERE observation_id = ? ORDER BY seq",
            (observation_id,),
        ).fetchall()
    return [{**dict(r), "details": json.loads(r["details"])} for r in rows]


# -------------------------------------------------------------------- files --
def original_path(observation: dict[str, Any]) -> Path:
    return EVIDENCE_DIR / observation["id"] / observation["source_file"]


def page_path(observation_id: str, number: int) -> Path:
    return EVIDENCE_DIR / observation_id / "pages" / f"page-{number:03d}.jpg"


def save_page(observation_id: str, number: int, jpeg: bytes) -> None:
    path = page_path(observation_id, number)
    path.parent.mkdir(exist_ok=True)
    path.write_bytes(jpeg)


def sha256_file(path: Path) -> str | None:
    """None when the file is gone."""
    try:
        digest = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None
