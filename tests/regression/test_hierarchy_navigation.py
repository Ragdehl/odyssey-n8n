"""Regression spec (DEV 20/12, user captures): navigate every ancestor and every descendant.

Hades listed only the direct parent and direct backlinks of a location whose contained_in chain
exists (barrio -> municipio -> comarca -> provincia -> region -> pais -> continente). The expected
capability is generic for any property declared with constraints.hierarchy (contained_in,
parent_task): ancestors derived from the stored chain, descendants derived from property
backlinks of that field, direct and indirect kept apart, deduplicated, cycle-safe and paginated.
No stored duplicate references, no geographic heuristics, facts never count as hierarchy.

Implemented by NotesQueryService.hierarchy and the derived ``within`` filter (approved 20/12).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tests.core.test_note_queries import ROOT, Embedder, service, write

DAY = "2026-12-20T00:00:00Z"


@pytest.fixture(name="schema")
def _schema() -> dict:
    return json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def _chain(tmp_path: Path, schema: dict):
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    rows = [
        ("europa", "Europa", None, "continent"),
        ("espana", "España", "europa", "country"),
        ("region-x", "Región X", "espana", "region"),
        ("comarca-x", "Comarca X", "region-x", "county"),
        ("pueblo-x", "Pueblo X", "comarca-x", "municipality"),
        ("barrio-x", "Barrio X", "pueblo-x", "neighborhood"),
        ("barrio-y", "Barrio Y", "pueblo-x", "neighborhood"),
    ]
    for note_id, name, parent, kind in rows:
        properties = {"location_type": kind, **({"contained_in": parent} if parent else {})}
        write(
            vault,
            f"locations/{note_id}.md",
            note_id,
            name,
            "",
            updated=DAY,
            note_type="location",
            properties=properties,
        )
    # A fact that mentions the region is evidence, never hierarchy.
    write(
        vault,
        "people/ana.md",
        "ana",
        "Ana",
        "- Ana viajó a [[locations/region-x|Región X]].\n",
        updated=DAY,
        note_type="person",
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    return notes


def test_ancestors_and_descendants_are_derived_from_hierarchy_properties(tmp_path, schema) -> None:
    notes = _chain(tmp_path, schema)
    up = notes.hierarchy("barrio-x", direction="ancestors")
    assert [row.note.id for row in up.items] == [
        "pueblo-x",
        "comarca-x",
        "region-x",
        "espana",
        "europa",
    ]
    down = notes.hierarchy("region-x", direction="descendants", page_size=2)
    assert {row.note.id: row.depth for row in down.items} == {"comarca-x": 1, "pueblo-x": 2}
    assert down.total == 4 and down.next_cursor is not None
    assert dict(down.depth_counts) == {1: 1, 2: 1, 3: 2}
    rest = notes.hierarchy(
        "region-x", direction="descendants", page_size=10, cursor=down.next_cursor
    )
    assert {row.note.id for row in rest.items} == {"barrio-x", "barrio-y"}
    assert "ana" not in {row.note.id for row in [*down.items, *rest.items]}


def test_within_filter_selects_every_level_below_and_capabilities_offer_it(
    tmp_path, schema
) -> None:
    notes = _chain(tmp_path, schema)
    page = notes.query(filters=[{"field": "contained_in", "op": "within", "value": "comarca-x"}])
    assert {item.id for item in page.items} == {"pueblo-x", "barrio-x", "barrio-y"}
    direct = notes.query(filters=[{"field": "contained_in", "op": "eq", "value": "comarca-x"}])
    assert [item.id for item in direct.items] == ["pueblo-x"]
    field = next(item for item in notes.capabilities().fields if item["id"] == "contained_in")
    assert "within" in field["operators"]
    with pytest.raises(ValueError):
        notes.query(filters=[{"field": "location_type", "op": "within", "value": "x"}])


def test_hierarchy_is_generic_cycle_safe_and_never_persisted(tmp_path, schema) -> None:
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    for note_id, parent in [("t-root", None), ("t-mid", "t-root"), ("t-leaf", "t-mid")]:
        write(
            vault,
            f"tasks/{note_id}.md",
            note_id,
            note_id,
            "",
            updated=DAY,
            note_type="task",
            properties={"status": "pending", **({"parent_task": parent} if parent else {})},
        )
    # A legacy cycle written outside Core validation must not loop.
    for note_id, parent in [("loop-a", "loop-b"), ("loop-b", "loop-a")]:
        write(
            vault,
            f"locations/{note_id}.md",
            note_id,
            note_id,
            "",
            updated=DAY,
            note_type="location",
            properties={"contained_in": parent},
        )
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    before = {path: path.read_bytes() for path in vault.rglob("*.md")}
    up = notes.hierarchy("t-leaf")
    assert [(row.note.id, row.depth, row.field) for row in up.items] == [
        ("t-mid", 1, "parent_task"),
        ("t-root", 2, "parent_task"),
    ]
    loop = notes.hierarchy("loop-a", direction="descendants")
    assert [row.note.id for row in loop.items] == ["loop-b"] and loop.cycle_detected
    assert {path: path.read_bytes() for path in vault.rglob("*.md")} == before


def test_runtime_serves_hierarchy_and_names_reference_changes(tmp_path, schema) -> None:
    from odyssey_core.application import PropertyChange
    from odyssey_core.identity_boundary import AuthenticatedActorContext
    from odyssey_core.note_result_snapshots import merge_property_changes
    from odyssey_runtime.composition import RuntimeComposition

    notes = _chain(tmp_path, schema)
    runtime = RuntimeComposition(
        core_execute=lambda *_args: None,
        refresh_indexes=lambda: None,
        notes_service=notes,
        canonical_schema=schema,
    )
    actor = AuthenticatedActorContext("11111111-1111-4111-8111-111111111111")
    up = runtime.notes("hierarchy", {"note_id": "barrio-x", "direction": "ancestors"}, actor)
    assert up["kind"] == "hierarchy"
    assert [item["note"]["id"] for item in up["items"]][:2] == ["pueblo-x", "comarca-x"]
    down = runtime.notes(
        "hierarchy", {"note_id": "comarca-x", "direction": "descendants", "page_size": 1}, actor
    )
    assert down["total"] == 3 and down["next_cursor"] and down["depth_counts"] == {"1": 1, "2": 2}
    within = runtime.notes(
        "query",
        {"filters": [{"field": "contained_in", "op": "within", "value": "pueblo-x"}]},
        actor,
    )
    assert {item["id"] for item in within["items"]} == {"barrio-x", "barrio-y"}

    change = PropertyChange("contained_in", "modified", "comarca-x", "pueblo-x")
    refs = runtime._property_change_refs("location", change)
    assert refs == {
        "previous_refs": [{"id": "comarca-x", "name": "Comarca X", "type": "location"}],
        "current_refs": [{"id": "pueblo-x", "name": "Pueblo X", "type": "location"}],
    }
    assert (
        runtime._property_change_refs("location", PropertyChange("region", "added", None, "x"))
        == {}
    )
    merged = merge_property_changes(
        [
            {"property": "contained_in", "previous": None, "current": "comarca-x", **refs},
            {"property": "contained_in", "previous": "comarca-x", "current": "pueblo-x"},
        ]
    )
    assert merged == [
        {
            "property": "contained_in",
            "change": "added",
            "previous": None,
            "current": "pueblo-x",
        }
    ], "a later change without names drops the stale current name; no previous name for added"


def test_snapshot_keeps_named_references_and_rejects_malformed_ones() -> None:
    from odyssey_core.note_result_snapshots import (
        NoteResultSnapshotError,
        validate_note_result_snapshot,
    )

    def snapshot(change: dict) -> dict:
        return {
            "version": 3,
            "kind": "affected_notes",
            "executed_at": DAY,
            "note_ids": ["n1"],
            "total": 1,
            "truncated": False,
            "notes": [
                {
                    "note_id": "n1",
                    "name": "Els Pinars Blaus",
                    "type": "location",
                    "facts": [],
                    "property_changes": [change],
                }
            ],
        }

    named = {
        "property": "contained_in",
        "change": "added",
        "previous": None,
        "current": "t1",
        "current_refs": [{"id": "t1", "name": "Mataró", "type": "location"}],
    }
    kept = validate_note_result_snapshot(snapshot(named)).to_payload()
    assert kept["notes"][0]["property_changes"][0]["current_refs"][0]["name"] == "Mataró"
    with pytest.raises(NoteResultSnapshotError):
        validate_note_result_snapshot(snapshot({**named, "current_refs": [{"id": "t1"}]}))
