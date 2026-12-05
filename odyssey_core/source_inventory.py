"""Versioned, derived source inventory; authoritative notes remain Markdown."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from odyssey_core.notes import Note, NoteFormatError, NoteValidationError, parse_note, validate_note
from odyssey_core.storage import VaultRepository

INVENTORY_TABLE = "vault_inventory"
INVENTORY_DDL = """CREATE TABLE vault_inventory (
    path TEXT PRIMARY KEY, note_id TEXT NOT NULL UNIQUE,
    version_json TEXT NOT NULL, source_hash TEXT NOT NULL,
    metadata_json TEXT NOT NULL, body TEXT NOT NULL,
    projection_digest TEXT NOT NULL
);"""


class SourceInventoryError(ValueError):
    """A source snapshot cannot safely be reused or constructed."""


def schema_digest(schema: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(schema, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _projection_digest(row: tuple[str, ...]) -> str:
    """Detect inconsistent derived payloads; not authentication against a hostile database writer."""
    return hashlib.sha256(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8")).hexdigest()


INDEX_CONTENT_DIGEST = "content_digest"


def index_content_digest(db: sqlite3.Connection) -> str:
    """Checksum the logical derived rows, including vectors, independent of insertion order.

    This detects accidental corruption, not hostile rewriting of both data and digest.
    Table names originate in SQLite schema and are quoted as identifiers.
    """
    digest = hashlib.sha256()
    for name, ddl in db.execute(
        "SELECT name, sql FROM sqlite_schema WHERE type='table' ORDER BY name"
    ).fetchall():
        digest.update(repr((name, ddl)).encode("utf-8"))
        table = '"' + name.replace('"', '""') + '"'
        columns = db.execute(f"SELECT * FROM {table} LIMIT 0").description
        order = ", ".join(str(i + 1) for i in range(len(columns)))
        condition = " WHERE key != 'content_digest'" if name == "metadata" else ""
        for row in db.execute(f"SELECT * FROM {table}{condition} ORDER BY {order}"):
            digest.update(len(row).to_bytes(4, "big"))
            for value in row:
                if isinstance(value, bytes):
                    marker, payload = b"b", value
                else:
                    marker, payload = b"v", repr(value).encode("utf-8")
                digest.update(marker)
                digest.update(len(payload).to_bytes(8, "big"))
                digest.update(payload)
    return digest.hexdigest()


def seal_index_content(db: sqlite3.Connection) -> None:
    """Record integrity of both the inventory and the knowledge projections."""
    db.execute("INSERT OR REPLACE INTO metadata VALUES (?, ?)",
               (INDEX_CONTENT_DIGEST, index_content_digest(db)))


@dataclass(frozen=True)
class SourceSnapshot:
    notes: tuple[tuple[str, Note, str], ...]
    rows: list[tuple[str, ...]]
    versions: dict[str, tuple[int, ...]]

    def verify_current(self, repository: VaultRepository) -> None:
        if repository.note_version_snapshot() != self.versions:
            raise SourceInventoryError("Canonical source changed during indexing")


def source_snapshot(repository: VaultRepository, schema: dict[str, Any], index_path: Path,
                    note_ids: Sequence[str] | None = None) -> SourceSnapshot:
    """Read and validate changed files; reuse only version-matched private derived rows."""
    previous = {}
    affected = set(note_ids or ())
    if note_ids is not None:
        try:
            with closing(sqlite3.connect(index_path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                metadata = dict(db.execute("SELECT key,value FROM metadata"))
                if metadata.get("schema_digest") != schema_digest(schema):
                    raise SourceInventoryError("Inventory schema is incompatible")
                previous = {row[0]: row for row in db.execute("SELECT * FROM vault_inventory")}
        except sqlite3.Error as error:
            raise SourceInventoryError("Inventory is missing or incompatible") from error
    versions = repository.note_version_snapshot()
    rows = []
    notes = []
    seen_ids = set()
    for path, version in versions.items():
        previous_row = previous.get(path)
        version_json = json.dumps(version)
        try:
            if previous_row is not None and previous_row[2] == version_json and previous_row[1] not in affected:
                if len(previous_row) != 7 or _projection_digest(previous_row[:-1]) != previous_row[-1]:
                    raise SourceInventoryError("Inventory projection integrity mismatch")
                _, note_id, _, source_hash, metadata_json, body, _ = previous_row
                note = Note(metadata=json.loads(metadata_json), content=body)
                if note.metadata.get("id") != note_id:
                    raise SourceInventoryError("Inventory identity is inconsistent")
                row = previous_row
            else:
                raw = repository.read_text(path)
                note = parse_note(raw)
                validate_note(note, schema)
                note_id = note.metadata["id"]
                source_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
                # Inactive notes reserve their identity/path but their deleted knowledge
                # need not be duplicated into the private derived index.
                deleted = note.metadata.get("deleted") is True
                metadata = {"id": note_id, "deleted": True} if deleted else note.metadata
                row = (path, note_id, version_json, source_hash,
                       json.dumps(metadata, ensure_ascii=False, sort_keys=True),
                       "" if deleted else note.content)
                row = (*row, _projection_digest(row))
                if note_ids is not None and (note_id not in affected or
                        (previous_row is not None and previous_row[1] not in affected)):
                    raise SourceInventoryError("Incremental refresh detected unrelated source drift")
        except (NoteFormatError, NoteValidationError, OSError, json.JSONDecodeError) as error:
            raise SourceInventoryError(f"Cannot safely index invalid note: {path}") from error
        if note_id in seen_ids:
            raise SourceInventoryError(f"Cannot safely index duplicate note ID: {note_id}")
        seen_ids.add(note_id)
        rows.append(row)
        notes.append((path, note, source_hash))
    if note_ids is not None and any(row[1] not in affected for path, row in previous.items() if path not in versions):
        raise SourceInventoryError("Incremental refresh detected unrelated source drift")
    result = SourceSnapshot(tuple(notes), rows, versions)
    result.verify_current(repository)
    return result
