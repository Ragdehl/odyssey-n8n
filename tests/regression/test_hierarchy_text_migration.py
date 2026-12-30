"""Migration spec (user, 20/12): remove text levels the chain already gives, safely and reversibly.

Synthetic vault only. The plan reads Markdown and writes nothing. Apply removes only texts that
the chain names identically, through Core's guarded edit_metadata (one note at a time); a text
that differs, a level the chain does not reach and a note edited after planning are kept. A
repeated apply changes nothing. Undo restores the journaled texts, and a repeated undo changes
nothing.
"""

from __future__ import annotations

import importlib.util
import json

from odyssey_core.direct_note_mutations import DirectNoteMutationService
from odyssey_core.notes import parse_note, serialize_note
from tests.core.test_note_queries import ROOT, Embedder
from tests.regression.test_hierarchy_derived_text import _vault

NOW = "2026-12-20T23:00:00Z"
_spec = importlib.util.spec_from_file_location(
    "hierarchy_text_migration", ROOT / "scripts/hierarchy_text_migration.py"
)
migration = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(migration)


def _runtime(notes, schema):
    service = DirectNoteMutationService(notes.repository, schema, notes, None)
    calls = []

    def call(operation, payload):
        calls.append(operation)
        if operation == "detail":
            detail = notes.details((payload["note_id"],))[payload["note_id"]]
            return {
                "note": {"properties": dict(detail.note.properties)},
                "editable_properties": [dict(item) for item in detail.editable_properties],
                "mutation": {"revision": detail.revision, "source_hash": detail.source_hash},
            }
        assert operation == "edit_metadata"
        service.edit_metadata(**payload, actor="migration-test", now=NOW)
        notes.context_index.rebuild(notes.repository, schema, Embedder())
        return {"kind": "mutation"}

    return call, calls


def _properties(vault, note_id):
    return parse_note((vault / f"locations/{note_id}.md").read_text()).metadata


def test_plan_apply_and_undo_are_guarded_idempotent_and_reversible(tmp_path) -> None:
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    notes, vault = _vault(tmp_path, schema)
    before = {path: path.read_bytes() for path in vault.rglob("*.md")}

    plan = migration.build_plan(schema, vault)

    assert {path: path.read_bytes() for path in vault.rglob("*.md")} == before, "plan is read-only"
    status = {(row["note_id"], row["field"]): row["status"] for row in plan["rows"]}
    assert status == {
        ("barrio-x", "country"): "redundant",
        ("barrio-x", "region"): "differs",
        ("barrio-y", "country"): "redundant",
    }, "a place without chain is left to the linking batches"

    # A note edited after planning is skipped, never overwritten.
    path = vault / "locations/barrio-y.md"
    note = parse_note(path.read_text())
    note.metadata["country"] = "Portugal"
    path.write_text(serialize_note(note))
    notes.context_index.rebuild(notes.repository, schema, Embedder())

    call, calls = _runtime(notes, schema)
    journal: list = []
    counts = migration.apply_plan(plan, call, journal)

    assert counts == {"notes_changed": 1, "fields_removed": 1, "skipped": 1}
    assert "country" not in _properties(vault, "barrio-x")
    assert _properties(vault, "barrio-x")["region"] == "Otra Región", "a differing text is kept"
    assert _properties(vault, "barrio-y")["country"] == "Portugal"
    assert journal == [{"note_id": "barrio-x", "field": "country", "stored": "  españa "}]
    fields = {
        item["id"]: item for item in notes.details(("barrio-x",))["barrio-x"].editable_properties
    }
    assert fields["country"]["derived"]["matches_stored"] is None, "the chain still names it"

    calls.clear()
    assert migration.apply_plan(plan, call, journal)["notes_changed"] == 0
    assert "edit_metadata" not in calls, "a repeated apply writes nothing"

    assert migration.undo(journal, call) == {"notes_changed": 1, "fields_restored": 1, "skipped": 0}
    assert _properties(vault, "barrio-x")["country"] == "  españa "
    calls.clear()
    assert migration.undo(journal, call)["notes_changed"] == 0
    assert "edit_metadata" not in calls, "a repeated undo writes nothing"


def test_only_declared_derivable_texts_can_be_unset(tmp_path) -> None:
    import pytest

    from odyssey_core.direct_note_mutations import DirectNoteMutationError

    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    notes, vault = _vault(tmp_path, schema)
    path = vault / "locations/barrio-y.md"
    note = parse_note(path.read_text())
    note.metadata["street_number"] = "7"
    path.write_text(serialize_note(note))
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    detail = notes.details(("barrio-y",))["barrio-y"]
    service = DirectNoteMutationService(notes.repository, schema, notes, None)
    with pytest.raises(DirectNoteMutationError, match="INVALID_METADATA_VALUE"):
        service.edit_metadata(
            note_id="barrio-y",
            changes={"street_number": None},
            expected_revision=detail.revision,
            expected_source_hash=detail.source_hash,
            request_id="unset-plain-text",
            actor="migration-test",
            now=NOW,
        )


def test_a_note_own_level_is_never_planned_or_removed(tmp_path) -> None:
    """DEV plan 20/12: 5 of 20 «redundant» rows were a note's own level (a country note with a
    chain naming its own country). The user decided to keep own levels; they are «own_level»."""
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    notes, vault = _vault(tmp_path, schema)
    path = vault / "locations/espana.md"
    note = parse_note(path.read_text())
    note.metadata["country"] = "España"
    path.write_text(serialize_note(note))
    notes.context_index.rebuild(notes.repository, schema, Embedder())

    plan = migration.build_plan(schema, vault)

    status = {(row["note_id"], row["field"]): row["status"] for row in plan["rows"]}
    assert status[("espana", "country")] == "own_level"
    forced = {"rows": [{**row, "status": "redundant"} for row in plan["rows"]]}
    call, _ = _runtime(notes, schema)
    migration.apply_plan(forced, call, [])
    assert _properties(vault, "espana")["country"] == "España", "apply re-checks the own level"
