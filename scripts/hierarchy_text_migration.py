"""Plan, apply and undo the removal of text levels that a hierarchy chain already gives.

Generic: it acts only on string properties that the NoteSchema declares with
``constraints.from_hierarchy``; it has no type, place or language logic.

- ``plan`` reads Markdown only and never writes. For every such property with a stored text it
  classifies the text as ``redundant`` (the chain names the same level: case, accents, spacing
  and aliases ignored), ``differs`` (the chain names another note: kept for the user to review)
  or ``no_chain_level`` (the chain does not reach that level: the text is the only knowledge and
  is kept) or ``own_level`` (the note is itself that level: kept). Notes without the hierarchy property are left to the ordinary linking batches.
- ``apply`` removes only ``redundant`` texts, one note at a time, through the existing Core
  ``edit_metadata`` operation of the runtime (revision and source-hash guarded, one Git commit per
  note, indexes refreshed). Before each note it re-reads the detail and acts only if the stored
  text is still the planned one and the chain still agrees; otherwise it skips. A journal records
  every removed value, so a repeated run skips what is done.
- ``undo`` writes the journaled texts back through the same operation, again only when the field
  is still absent.

Nothing here runs against a vault without an explicit command; DEV/PROD data need the user's
authorization.

Usage:
  python scripts/hierarchy_text_migration.py plan SCHEMA.json VAULT_DIR > plan.json
  python scripts/hierarchy_text_migration.py apply plan.json --url URL --actor ID --journal J.json
  python scripts/hierarchy_text_migration.py undo J.json --url URL --actor ID
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from odyssey_core.note_queries import (  # noqa: E402
    NoteSummary,
    _GroundedNote,
    _hierarchy_derived_value,
    _same_text,
)
from odyssey_core.notes import parse_note  # noqa: E402

NotesCall = Callable[[str, Mapping[str, Any]], Mapping[str, Any]]


def _derived_fields(schema: Mapping[str, Any]) -> dict[str, list[tuple[str, Mapping[str, Any]]]]:
    return {
        note_type["id"]: [
            (prop["id"], prop["constraints"]["from_hierarchy"])
            for prop in note_type.get("properties", ())
            if prop.get("value_type") == "string"
            and isinstance((prop.get("constraints") or {}).get("from_hierarchy"), Mapping)
        ]
        for note_type in schema.get("types", ())
    }


def build_plan(schema: Mapping[str, Any], vault: Path) -> dict[str, Any]:
    """Classify every stored derivable text of the vault; read-only."""
    fields = _derived_fields(schema)
    notes: dict[str, _GroundedNote] = {}
    for path in sorted(vault.rglob("*.md")):
        if ".git" in path.parts:
            continue
        note = parse_note(path.read_text(encoding="utf-8"))
        meta = note.metadata
        if meta.get("deleted") is True or not isinstance(meta.get("id"), str):
            continue
        notes[meta["id"]] = _GroundedNote(
            NoteSummary(
                meta["id"],
                str(meta.get("name", "")),
                str(meta.get("type", "")),
                tuple(meta.get("tags", ())),
                str(meta.get("created_at", "")),
                str(meta.get("updated_at", "")),
                {k: v for k, v in meta.items() if k not in {"id", "name", "type", "tags"}},
            ),
            str(path.relative_to(vault)),
            "",
            "",
            tuple(meta.get("aliases", ())),
        )
    rows = []
    for note_id, grounded in sorted(notes.items()):
        for field_id, derived in fields.get(grounded.summary.type, ()):
            stored = grounded.summary.properties.get(field_id)
            if not isinstance(stored, str) or not stored.strip():
                continue
            if not grounded.summary.properties.get(derived["field"]):
                continue
            level = _hierarchy_derived_value(derived, note_id, notes)
            if level is None:
                status = "no_chain_level"
            elif level["id"] == note_id:
                # The note is itself that level (a country note naming its country): its own
                # text is kept, so the migration never touches a note's own level.
                status = "own_level"
            elif any(
                _same_text(stored, name) for name in (level["name"], *notes[level["id"]].aliases)
            ):
                status = "redundant"
            else:
                status = "differs"
            rows.append(
                {
                    "note_id": note_id,
                    "field": field_id,
                    "stored": stored,
                    "status": status,
                    "chain_note_id": level["id"] if level else None,
                }
            )
    summary: dict[str, int] = {}
    for row in rows:
        summary[row["status"]] = summary.get(row["status"], 0) + 1
    return {"version": 1, "summary": summary, "rows": rows}


def _current(notes_call: NotesCall, note_id: str) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
    value = notes_call("detail", {"note_id": note_id})
    fields = {item["id"]: item for item in value.get("editable_properties", ())}
    return value, fields


def apply_plan(
    plan: Mapping[str, Any],
    notes_call: NotesCall,
    journal: list[dict[str, Any]],
    limit: int | None = None,
    save: Callable[[], None] = lambda: None,
) -> dict[str, int]:
    """Remove still-redundant texts note by note; append each removal to the journal."""
    done = {(row["note_id"], row["field"]) for row in journal}
    by_note: dict[str, list[Mapping[str, Any]]] = {}
    for row in plan["rows"]:
        if row["status"] == "redundant" and (row["note_id"], row["field"]) not in done:
            by_note.setdefault(row["note_id"], []).append(row)
    counts = {"notes_changed": 0, "fields_removed": 0, "skipped": 0}
    for note_id, rows in by_note.items():
        if limit is not None and counts["notes_changed"] >= limit:
            break
        value, fields = _current(notes_call, note_id)
        properties = value["note"]["properties"]
        removable = [
            row
            for row in rows
            if properties.get(row["field"]) == row["stored"]
            and (fields.get(row["field"], {}).get("derived") or {}).get("matches_stored") is True
            and (fields.get(row["field"], {}).get("derived") or {}).get("id") != note_id
        ]
        counts["skipped"] += len(rows) - len(removable)
        if not removable:
            continue
        notes_call(
            "edit_metadata",
            {
                "note_id": note_id,
                "changes": {row["field"]: None for row in removable},
                "expected_revision": value["mutation"]["revision"],
                "expected_source_hash": value["mutation"]["source_hash"],
                "request_id": f"hierarchy-text-{uuid.uuid4()}",
            },
        )
        journal.extend(
            {"note_id": note_id, "field": row["field"], "stored": row["stored"]}
            for row in removable
        )
        save()
        counts["notes_changed"] += 1
        counts["fields_removed"] += len(removable)
    return counts


def undo(journal: list[Mapping[str, Any]], notes_call: NotesCall) -> dict[str, int]:
    """Restore journaled texts that are still absent."""
    by_note: dict[str, list[Mapping[str, Any]]] = {}
    for row in journal:
        by_note.setdefault(row["note_id"], []).append(row)
    counts = {"notes_changed": 0, "fields_restored": 0, "skipped": 0}
    for note_id, rows in by_note.items():
        value, _ = _current(notes_call, note_id)
        properties = value["note"]["properties"]
        missing = [row for row in rows if row["field"] not in properties]
        counts["skipped"] += len(rows) - len(missing)
        if not missing:
            continue
        notes_call(
            "edit_metadata",
            {
                "note_id": note_id,
                "changes": {row["field"]: row["stored"] for row in missing},
                "expected_revision": value["mutation"]["revision"],
                "expected_source_hash": value["mutation"]["source_hash"],
                "request_id": f"hierarchy-text-undo-{uuid.uuid4()}",
            },
        )
        counts["notes_changed"] += 1
        counts["fields_restored"] += len(missing)
    return counts


def _http(url: str, actor: str) -> NotesCall:
    def call(operation: str, payload: Mapping[str, Any]) -> Mapping[str, Any]:
        body = json.dumps(
            {"operation": operation, **payload, "authenticated_actor": {"stable_user_id": actor}}
        ).encode()
        request = urllib.request.Request(url, body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=300) as response:
            return json.loads(response.read())

    return call


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    plan = sub.add_parser("plan")
    plan.add_argument("schema", type=Path)
    plan.add_argument("vault", type=Path)
    for name in ("apply", "undo"):
        command = sub.add_parser(name)
        command.add_argument("input", type=Path)
        command.add_argument("--url", required=True)
        command.add_argument("--actor", required=True)
        if name == "apply":
            command.add_argument("--journal", type=Path, required=True)
            command.add_argument("--limit", type=int)
    args = parser.parse_args()
    if args.command == "plan":
        schema = json.loads(args.schema.read_text(encoding="utf-8"))
        print(json.dumps(build_plan(schema, args.vault), ensure_ascii=False, indent=2))
        return 0
    notes_call = _http(args.url, args.actor)
    if args.command == "apply":
        journal = (
            json.loads(args.journal.read_text(encoding="utf-8")) if args.journal.exists() else []
        )
        counts = apply_plan(
            json.loads(args.input.read_text()),
            notes_call,
            journal,
            args.limit,
            lambda: args.journal.write_text(json.dumps(journal, ensure_ascii=False, indent=2)),
        )
        print(json.dumps(counts))
        return 0
    print(json.dumps(undo(json.loads(args.input.read_text()), notes_call)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
