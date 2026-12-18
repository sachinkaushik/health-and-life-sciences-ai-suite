# SPDX-FileCopyrightText: (C) 2026 Intel Corporation
# SPDX-License-Identifier: Apache-2.0
"""The evidence store: observations and their review history in SQLite, and next to it, per
observation, its original files exactly as uploaded and the page images made from them.

    <DATA_DIR>/observations.db
    <DATA_DIR>/evidence/<observation id>/original-01.<ext>, original-02.<ext> ...
    <DATA_DIR>/evidence/<observation id>/pages/page-001.jpg ...

An observation holds one or more files (photos, scans, voice notes) captured together. File names
come from the service, never from the upload."""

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
    sources TEXT NOT NULL DEFAULT '[]',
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

_JSON_COLUMNS = ("warnings", "sources", "readings", "comparison", "tags", "sample_suggestions", "timings")
# The columns of a store from when an observation held exactly one file.
_SINGLE_FILE_COLUMNS = ("source_kind", "source_name", "source_file", "source_media_type", "source_sha256", "source_size")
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
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(observations)")}
        # A store made before sample_source existed: its sample IDs all came from the note.
        if "sample_source" not in columns:
            conn.execute("ALTER TABLE observations ADD COLUMN sample_source TEXT")
            conn.execute("UPDATE observations SET sample_source = 'note' WHERE sample_id IS NOT NULL")
        # A store from when an observation held one file: that file becomes its only source.
        if "source_file" in columns:
            if "sources" not in columns:
                conn.execute("ALTER TABLE observations ADD COLUMN sources TEXT NOT NULL DEFAULT '[]'")
            for row in conn.execute(f"SELECT id, pages, {', '.join(_SINGLE_FILE_COLUMNS)} FROM observations").fetchall():
                source = {
                    "kind": row["source_kind"],
                    "name": row["source_name"],
                    "file": row["source_file"],
                    "media_type": row["source_media_type"],
                    "sha256": row["source_sha256"],
                    "size": row["source_size"],
                    "pages": row["pages"],
                }
                conn.execute("UPDATE observations SET sources = ? WHERE id = ?", (json.dumps([source], ensure_ascii=False), row["id"]))
            for column in _SINGLE_FILE_COLUMNS:
                conn.execute(f"ALTER TABLE observations DROP COLUMN {column}")


def _out(row: sqlite3.Row) -> dict[str, Any]:
    out = dict(row)
    for column in _JSON_COLUMNS:
        out[column] = json.loads(row[column]) if row[column] is not None else None
    return out


# ------------------------------------------------------------- observations --
def create(
    files: list[tuple[dict[str, Any], bytes]], language: str, sample_hint: str | None, sample_source: str, actor: str
) -> dict[str, Any]:
    """Stores the original files, in the order captured, and a new observation in `processing`.
    `files` pairs each file's description (documents.Source) with its bytes; `sample_source` says
    how the person gave `sample_hint`: scanned | typed."""
    observation_id = uuid.uuid4().hex
    folder = EVIDENCE_DIR / observation_id
    folder.mkdir(parents=True)
    sources = []
    for number, (source, data) in enumerate(files, start=1):
        file_name = f"original-{number:02d}{source['extension']}"
        (folder / file_name).write_bytes(data)
        sources.append(
            {
                "kind": source["kind"],
                "name": source["name"],
                "file": file_name,
                "media_type": source["media_type"],
                "sha256": hashlib.sha256(data).hexdigest(),
                "size": len(data),
                "pages": source["pages"],
            }
        )
    stamp = now()
    with _db() as conn:
        conn.execute(
            "INSERT INTO observations (id, status, sources, language, pages, sample_hint, sample_source, created_at, updated_at) "
            "VALUES (?, 'processing', ?, ?, ?, ?, ?, ?, ?)",
            (
                observation_id, json.dumps(sources, ensure_ascii=False), language, sum(s["pages"] for s in sources),
                sample_hint, sample_source if sample_hint else None, stamp, stamp,
            ),  # fmt: skip
        )
        captured = {"files": [{"name": s["name"], "sha256": s["sha256"]} for s in sources]}
        _add_event(conn, observation_id, actor, "captured", captured)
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
def original_path(observation: dict[str, Any], number: int) -> Path:
    """The observation's `number`-th original file, counted from 1 in the order captured."""
    return EVIDENCE_DIR / observation["id"] / observation["sources"][number - 1]["file"]


def page_path(observation_id: str, number: int) -> Path:
    """Pages are numbered through all of the observation's photos and scans, in the order captured."""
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
