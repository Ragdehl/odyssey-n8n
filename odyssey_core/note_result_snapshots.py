"""Bounded durable historical Notes result-set snapshots for conversation turns."""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

MAX_QUERY_BYTES = 512
MAX_FILTERS = 16
MAX_NOTE_IDS = 64
MAX_ENCODED_BYTES = 16 * 1024


class NoteResultSnapshotError(ValueError):
    """Indicate an unsafe or malformed durable result-set snapshot."""


@dataclass(frozen=True, slots=True)
class NoteResultSnapshot:
    """Represent bounded body-free Notes membership retained on one assistant turn.

    Version 1 records a historical search. Version 2 records affected stable identities. Version 3
    also retains bounded titles, types, and exact request-linked persisted facts for inline Feed
    presentation; it never stores full note bodies.
    """

    query: str | None
    filters: tuple[Mapping[str, Any], ...]
    sort: str | None
    ranking_version: str | None
    executed_at: str
    note_ids: tuple[str, ...]
    total: int
    truncated: bool
    version: int = 1
    kind: str = "search"
    notes: tuple[Mapping[str, Any], ...] = ()

    def to_payload(self) -> dict[str, Any]:
        """Serialize the closed, browser-safe snapshot representation."""
        if self.version in {2, 3}:
            payload = {
                "version": self.version,
                "kind": "affected_notes",
                "executed_at": self.executed_at,
                "note_ids": list(self.note_ids),
                "total": self.total,
                "truncated": self.truncated,
            }
            if self.version == 3:
                payload["notes"] = [dict(note) for note in self.notes]
            return payload
        return {
            "version": self.version,
            "query": self.query,
            "filters": [dict(item) for item in self.filters],
            "sort": self.sort,
            "ranking_version": self.ranking_version,
            "executed_at": self.executed_at,
            "note_ids": list(self.note_ids),
            "total": self.total,
            "truncated": self.truncated,
        }


def validate_note_result_snapshot(value: object) -> NoteResultSnapshot | None:
    """Validate one optional snapshot before durable persistence or public projection."""
    if value is None:
        return None
    if not isinstance(value, Mapping):
        raise NoteResultSnapshotError("Note result snapshot is invalid")
    if value.get("version") in {2, 3}:
        return _validate_affected_notes_snapshot(value)
    if set(value) != {
        "version",
        "query",
        "filters",
        "sort",
        "ranking_version",
        "executed_at",
        "note_ids",
        "total",
        "truncated",
    }:
        raise NoteResultSnapshotError("Note result snapshot is invalid")
    query, filters, ids = value["query"], value["filters"], value["note_ids"]
    if (
        value["version"] != 1
        or not isinstance(query, str)
        or not query.strip()
        or len(query.encode()) > MAX_QUERY_BYTES
        or not isinstance(filters, list)
        or len(filters) > MAX_FILTERS
        or not all(
            isinstance(item, Mapping)
            and set(item) == {"field", "op", "value"}
            and isinstance(item["field"], str)
            and isinstance(item["op"], str)
            for item in filters
        )
        or not isinstance(ids, list)
        or len(ids) > MAX_NOTE_IDS
        or len(ids) != len(set(ids))
        or not all(isinstance(item, str) and item and len(item) <= 128 for item in ids)
        or not isinstance(value["sort"], str)
        or not isinstance(value["ranking_version"], str)
        or not isinstance(value["executed_at"], str)
        or not isinstance(value["total"], int)
        or value["total"] < len(ids)
        or not isinstance(value["truncated"], bool)
        or value["truncated"] != (value["total"] > len(ids))
    ):
        raise NoteResultSnapshotError("Note result snapshot is invalid")
    snapshot = NoteResultSnapshot(
        query,
        tuple(dict(item) for item in filters),
        value["sort"],
        value["ranking_version"],
        value["executed_at"],
        tuple(ids),
        value["total"],
        value["truncated"],
    )
    _validate_encoded_size(snapshot)
    return snapshot


def affected_notes_snapshot(
    note_ids: object,
    executed_at: str,
    note_effects: tuple[Mapping[str, Any], ...] | None = None,
) -> NoteResultSnapshot:
    """Create a bounded affected-note snapshot from Core mutation evidence.

    First-occurrence order is preserved while duplicates are collapsed before the fixed durable
    membership bound is applied. Invalid Core evidence fails closed rather than producing a
    browser affordance with guessed identities.
    """
    if not isinstance(note_ids, tuple) or not isinstance(executed_at, str):
        raise NoteResultSnapshotError("Note result snapshot is invalid")
    unique = tuple(dict.fromkeys(note_ids))
    if not unique or not all(
        isinstance(item, str) and item and len(item) <= 128 for item in unique
    ):
        raise NoteResultSnapshotError("Note result snapshot is invalid")
    unique_ids = unique[:MAX_NOTE_IDS]
    version = 2
    notes: tuple[Mapping[str, Any], ...] = ()
    if note_effects is not None:
        by_id = {
            effect.get("note_id"): dict(effect)
            for effect in note_effects
            if isinstance(effect, Mapping)
        }
        if all(note_id in by_id for note_id in unique_ids):
            version = 3
            notes = tuple(by_id[note_id] for note_id in unique_ids)
    snapshot = NoteResultSnapshot(
        None,
        (),
        None,
        None,
        executed_at,
        unique_ids,
        len(unique),
        len(unique) > MAX_NOTE_IDS,
        version=version,
        kind="affected_notes",
        notes=notes,
    )
    try:
        validate_note_result_snapshot(snapshot.to_payload())
    except NoteResultSnapshotError:
        if version != 3:
            raise
        return affected_notes_snapshot(note_ids, executed_at)
    return snapshot


def _validate_affected_notes_snapshot(value: Mapping[str, Any]) -> NoteResultSnapshot:
    """Validate the closed v2 mutation-membership representation."""
    version = value.get("version")
    required = {"version", "kind", "executed_at", "note_ids", "total", "truncated"}
    if version == 3:
        required.add("notes")
    if version not in {2, 3} or set(value) != required:
        raise NoteResultSnapshotError("Note result snapshot is invalid")
    ids = value["note_ids"]
    if (
        value["kind"] != "affected_notes"
        or not isinstance(value["executed_at"], str)
        or not isinstance(ids, list)
        or len(ids) > MAX_NOTE_IDS
        or len(ids) != len(set(ids))
        or not all(isinstance(item, str) and item and len(item) <= 128 for item in ids)
        or not isinstance(value["total"], int)
        or value["total"] < 1
        or value["total"] < len(ids)
        or not isinstance(value["truncated"], bool)
        or value["truncated"] != (value["total"] > len(ids))
    ):
        raise NoteResultSnapshotError("Note result snapshot is invalid")
    notes: tuple[Mapping[str, Any], ...] = ()
    if version == 3:
        raw_notes = value["notes"]
        if not isinstance(raw_notes, list) or len(raw_notes) != len(ids):
            raise NoteResultSnapshotError("Note result snapshot is invalid")
        normalized: list[Mapping[str, Any]] = []
        for note_id, note in zip(ids, raw_notes, strict=True):
            if (
                not isinstance(note, Mapping)
                or set(note) - {"note_id", "name", "type", "facts", "fact_occurrences"}
                or not {"note_id", "name", "type", "facts"} <= set(note)
                or note.get("note_id") != note_id
                or not isinstance(note.get("name"), str)
                or not note["name"].strip()
                or len(note["name"]) > 240
                or not isinstance(note.get("type"), str)
                or not note["type"].strip()
                or len(note["type"]) > 80
                or not isinstance(note.get("facts"), list)
                or len(note["facts"]) > 64
                or any(
                    not isinstance(fact, str) or not fact.strip() or len(fact.encode()) > 4096
                    for fact in note["facts"]
                )
            ):
                raise NoteResultSnapshotError("Note result snapshot is invalid")
            normalized_note = {
                "note_id": note_id,
                "name": note["name"],
                "type": note["type"],
                "facts": list(note["facts"]),
            }
            if "fact_occurrences" in note:
                occurrences = note["fact_occurrences"]
                if (
                    not isinstance(occurrences, list)
                    or len(occurrences) > 64
                    or any(
                        not isinstance(item, Mapping)
                        or set(item) != {"locator", "text"}
                        or not isinstance(item.get("locator"), str)
                        or not item["locator"]
                        or len(item["locator"]) > 256
                        or not isinstance(item.get("text"), str)
                        or not item["text"].strip()
                        or len(item["text"].encode()) > 4096
                        for item in occurrences
                    )
                ):
                    raise NoteResultSnapshotError("Note result snapshot is invalid")
                normalized_note["fact_occurrences"] = [dict(item) for item in occurrences]
            normalized.append(normalized_note)
        notes = tuple(normalized)
    snapshot = NoteResultSnapshot(
        None,
        (),
        None,
        None,
        value["executed_at"],
        tuple(ids),
        value["total"],
        value["truncated"],
        version=version,
        kind="affected_notes",
        notes=notes,
    )
    _validate_encoded_size(snapshot)
    return snapshot


def _validate_encoded_size(snapshot: NoteResultSnapshot) -> None:
    """Reject an otherwise-shaped snapshot that exceeds the durable size bound."""
    if (
        len(json.dumps(snapshot.to_payload(), ensure_ascii=False, separators=(",", ":")).encode())
        > MAX_ENCODED_BYTES
    ):
        raise NoteResultSnapshotError("Note result snapshot is too large")
