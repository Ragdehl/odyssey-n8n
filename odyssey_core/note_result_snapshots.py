"""Bounded durable historical Notes result-set snapshots for conversation turns."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

MAX_QUERY_BYTES = 512
MAX_FILTERS = 16
MAX_NOTE_IDS = 64
MAX_ENCODED_BYTES = 16 * 1024
MAX_PROPERTY_CHANGES = 64
MAX_PROPERTY_VALUE_BYTES = 1024
PROPERTY_CHANGE_KINDS = frozenset({"added", "modified", "removed"})
REF_KEYS = ("previous_refs", "current_refs")
# Whether a note was created by the request or an existing note was updated by it.
NOTE_CHANGE_KINDS = frozenset({"created", "updated"})


def property_change_value(value: Any) -> Any:
    """Keep JSON values as read from the note; render other scalars (dates) as text."""
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, (list, tuple)):
        return [property_change_value(item) for item in value]
    return str(value)


def merge_property_changes(
    rows: Sequence[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Combine one note's ordered changes: first value before, last value after."""
    merged: dict[str, dict[str, Any]] = {}
    for row in rows:
        key = row["property"]
        if key in merged:
            merged[key]["current"] = row["current"]
            merged[key].pop("current_refs", None)
            if "current_refs" in row:
                merged[key]["current_refs"] = row["current_refs"]
        else:
            merged[key] = {
                "property": key,
                "previous": row["previous"],
                "current": row["current"],
                **{ref: row[ref] for ref in REF_KEYS if ref in row},
            }
    result = []
    for row in merged.values():
        if row["previous"] == row["current"]:
            continue
        change = (
            "added"
            if row["previous"] is None
            else "removed"
            if row["current"] is None
            else "modified"
        )
        result.append(
            {
                "property": row["property"],
                "change": change,
                "previous": row["previous"],
                "current": row["current"],
                **{
                    ref: row[ref]
                    for ref in REF_KEYS
                    if row.get(ref) and row[ref.removesuffix("_refs")] is not None
                },
            }
        )
    return result


def merge_note_effects(
    effects: Sequence[Mapping[str, Any]],
) -> tuple[dict[str, Any], ...]:
    """Merge per-unit note effects by stable ID without duplicating facts."""
    by_id: dict[str, dict[str, Any]] = {}
    for effect in effects:
        note_id = effect["note_id"]
        prior = by_id.get(note_id)
        if prior is None:
            prior = by_id[note_id] = {
                "note_id": note_id,
                "name": effect["name"],
                "type": effect["type"],
                "facts": [],
                "fact_occurrences": [],
                "property_changes": [],
            }
        else:
            prior["name"], prior["type"] = effect["name"], effect["type"]
        if effect.get("change") in NOTE_CHANGE_KINDS and prior.get("change") != "created":
            prior["change"] = effect["change"]
        prior["facts"] = list(dict.fromkeys([*prior["facts"], *effect.get("facts", ())]))
        known = {row["locator"] for row in prior["fact_occurrences"]}
        prior["fact_occurrences"].extend(
            dict(row) for row in effect.get("fact_occurrences", ()) if row["locator"] not in known
        )
        prior["property_changes"] = merge_property_changes(
            [*prior["property_changes"], *effect.get("property_changes", ())]
        )
    for effect in by_id.values():
        if not effect["property_changes"]:
            effect.pop("property_changes")
    return tuple(by_id.values())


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


def _refs_ok(value: Any) -> bool:
    """Named targets of a note-valued property change: stable ID, name and type at that time."""
    return (
        isinstance(value, list)
        and len(value) <= MAX_NOTE_IDS
        and all(
            isinstance(ref, Mapping)
            and set(ref) == {"id", "name", "type"}
            and isinstance(ref["id"], str)
            and 0 < len(ref["id"]) <= 128
            and isinstance(ref["name"], str)
            and 0 < len(ref["name"]) <= 240
            and isinstance(ref["type"], str)
            and 0 < len(ref["type"]) <= 80
            for ref in value
        )
    )


def _property_change_ok(item: Any) -> bool:
    if (
        not isinstance(item, Mapping)
        or not {"property", "change", "previous", "current"} <= set(item)
        or set(item) - {"property", "change", "previous", "current", *REF_KEYS}
        or any(not _refs_ok(item[key]) for key in REF_KEYS if key in item)
        or not isinstance(item["property"], str)
        or not item["property"]
        or len(item["property"]) > 128
        or item["change"] not in PROPERTY_CHANGE_KINDS
        or item["previous"] == item["current"]
        or (item["change"] == "added") != (item["previous"] is None)
        or (item["change"] == "removed") != (item["current"] is None)
    ):
        return False
    try:
        return all(
            len(json.dumps(item[key], ensure_ascii=False).encode()) <= MAX_PROPERTY_VALUE_BYTES
            for key in ("previous", "current")
        )
    except (TypeError, ValueError):
        return False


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
                or set(note)
                - {
                    "note_id",
                    "name",
                    "type",
                    "change",
                    "facts",
                    "fact_occurrences",
                    "property_changes",
                }
                or ("change" in note and note["change"] not in NOTE_CHANGE_KINDS)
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
            if "change" in note:
                normalized_note["change"] = note["change"]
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
            if "property_changes" in note:
                changes = note["property_changes"]
                if (
                    not isinstance(changes, list)
                    or len(changes) > MAX_PROPERTY_CHANGES
                    or any(not _property_change_ok(item) for item in changes)
                ):
                    raise NoteResultSnapshotError("Note result snapshot is invalid")
                normalized_note["property_changes"] = [dict(item) for item in changes]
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
