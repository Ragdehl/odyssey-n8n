"""Regression spec (Edgar, 28/12/2026): progress is a generic property capability.

Not exclusive to goals or Quirón: any ``integer`` property of any type may declare
``constraints.progress`` (docs/architecture/property-progress.md). Core computes it on read from
the current notes, deterministically, without model calls and without storing it:

- manual (the stored value within the declared bounds), current/total ratio, and aggregation over
  explicitly declared relations only (done criterion or the related notes' own progress);
- a note reached by two declared relations counts once; a progress that depends on itself is
  reported as a cycle; no base means «not computable», never an invented percentage;
- the value follows the data (re-read after a related note changes);
- lists, details and backlinks carry the same computed value; the vault is never written;
- malformed declarations are refused by the schema validator and the planner capabilities; a
  computed progress is not a write capability and cannot be edited directly.

Continuation (Edgar, 29/12/2026): a source may count the related type's own declared completion
(no fixed status values); the «Contains» subtask counter is the same count, computed by Core;
read-only SQL (Iris, Atlas) reaches computed progress through ``odyssey_progress`` without any
stored value.

Synthetic schema extension of the canonical NoteSchema; synthetic notes only.
"""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

from odyssey_core.direct_note_mutations import DirectNoteMutationError, DirectNoteMutationService
from odyssey_core.planner_capabilities import build_planner_capabilities, build_write_capabilities
from tests.core.test_direct_note_mutations import mutation_tokens
from tests.core.test_note_queries import ROOT, Embedder, service, write

DAY = "2026-12-28T00:00:00Z"
_spec = importlib.util.spec_from_file_location(
    "validate_note_schema", ROOT / "scripts/validate_note_schema.py"
)
validator = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validator)


def _prop(field_id: str, value_type: str = "integer", **constraints) -> dict:
    return {
        "id": field_id,
        "value_type": value_type,
        "required": False,
        "filterable": True,
        "description": f"Synthetic {field_id}.",
        "presentation": {"names": {"es": field_id, "en": field_id}},
        "constraints": constraints,
    }


DONE = {"property": "status", "values": ["completed"]}
CANCELLED = {"property": "status", "values": ["cancelled"]}


@pytest.fixture(name="schema")
def _schema() -> dict:
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    types = {row["id"]: row for row in schema["types"]}
    types["task"]["properties"] += [
        _prop("effort_done", minimum=0),
        _prop("effort_total", minimum=0),
        _prop(
            "effort_progress",
            progress={"mode": "ratio", "current": "effort_done", "total": "effort_total"},
        ),
        _prop("self_assessed", progress={"mode": "manual"}),
        _prop("scale_ten", minimum=0, maximum=10, progress={"mode": "manual"}),
    ]
    types["project"]["properties"] += [
        _prop("key_tasks", "array[note]", target_types=["task"], unique_items=True),
        _prop("sub_projects", "array[note]", target_types=["project"], unique_items=True),
        _prop(
            "task_progress",
            progress={
                "mode": "relations",
                "sources": [
                    {
                        "type": "task",
                        "property": "project",
                        "direction": "incoming",
                        "done": DONE,
                        "exclude": CANCELLED,
                    },
                    {
                        "type": "task",
                        "property": "key_tasks",
                        "direction": "outgoing",
                        "done": DONE,
                        "exclude": CANCELLED,
                    },
                ],
            },
        ),
        _prop(
            "effort_rollup",
            progress={
                "mode": "relations",
                "sources": [
                    {
                        "type": "task",
                        "property": "project",
                        "direction": "incoming",
                        "progress": "effort_progress",
                    }
                ],
            },
        ),
        _prop(
            "overall",
            progress={
                "mode": "relations",
                "sources": [
                    {
                        "type": "project",
                        "property": "sub_projects",
                        "direction": "outgoing",
                        "progress": "overall",
                    }
                ],
            },
        ),
    ]
    validator.validate_schema(schema)
    return schema


def _vault(tmp_path: Path, schema: dict):
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    rows = [
        ("p-main", "project", "Proyecto principal", {"key_tasks": ["t-done"]}),
        ("p-empty", "project", "Proyecto vacío", {}),
        ("p-a", "project", "Ciclo A", {"sub_projects": ["p-b"]}),
        ("p-b", "project", "Ciclo B", {"sub_projects": ["p-a"]}),
        (
            "t-done",
            "task",
            "Hecha",
            {"status": "completed", "project": "p-main", "effort_done": 3, "effort_total": 4},
        ),
        (
            "t-open",
            "task",
            "Abierta",
            {"status": "pending", "project": "p-main", "effort_done": 1, "effort_total": 4},
        ),
        ("t-cancel", "task", "Cancelada", {"status": "cancelled", "project": "p-main"}),
        (
            "t-nobase",
            "task",
            "Sin base",
            {
                "status": "pending",
                "project": "p-main",
                "effort_done": 2,
                "effort_total": 0,
                "self_assessed": 140,
            },
        ),
        ("t-manual", "task", "Manual", {"status": "pending", "self_assessed": 40, "scale_ten": 7}),
    ]
    for note_id, note_type, name, properties in rows:
        write(
            vault,
            f"{note_type}s/{note_id}.md",
            note_id,
            name,
            "",
            updated=DAY,
            note_type=note_type,
            properties=properties,
        )
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    return notes, vault


def _progress(notes, note_id: str) -> dict:
    return dict(notes.details((note_id,))[note_id].note.progress)


def test_three_modes_on_read_without_writing(tmp_path, schema) -> None:
    notes, vault = _vault(tmp_path, schema)
    before = {path: path.read_bytes() for path in vault.rglob("*.md")}

    main = _progress(notes, "p-main")
    # t-done is reached through `project` and `key_tasks`: it counts once. Cancelled is left out.
    assert main["task_progress"] == {
        "mode": "relations",
        "state": "ok",
        "value": 33,
        "basis": {"counted": 3, "done": 1},
    }
    # Average of the tasks' own computable progress (75 and 25); t-nobase (total 0) does not count.
    assert main["effort_rollup"]["value"] == 50 and main["effort_rollup"]["basis"]["counted"] == 2
    assert _progress(notes, "t-done")["effort_progress"] == {
        "mode": "ratio",
        "state": "ok",
        "value": 75,
        "basis": {"current": 3, "total": 4},
    }
    assert _progress(notes, "t-manual")["self_assessed"]["value"] == 40
    nobase = _progress(notes, "t-nobase")
    assert nobase["effort_progress"] == {
        "mode": "ratio",
        "state": "not_computable",
        "value": None,
        "basis": {},
    }
    assert nobase["self_assessed"]["state"] == "not_computable"  # 140 is outside the default 0–100
    assert _progress(notes, "t-manual")["scale_ten"] == {
        "mode": "manual",
        "state": "ok",
        "value": 70,
        "basis": {"value": 7, "minimum": 0, "maximum": 10},
    }
    assert _progress(notes, "p-empty")["task_progress"]["state"] == "not_computable"
    assert _progress(notes, "p-a")["overall"] == {
        "mode": "relations",
        "state": "cycle",
        "value": None,
        "basis": {},
    }
    assert {path: path.read_bytes() for path in vault.rglob("*.md")} == before


def test_value_follows_the_data_and_lists_and_backlinks_carry_it(tmp_path, schema) -> None:
    notes, vault = _vault(tmp_path, schema)
    listed = {item.id: item for item in notes.query(mode="feed", page_size=20).items}
    assert listed["p-main"].progress["task_progress"]["value"] == 33
    assert listed["t-done"].progress["effort_progress"]["value"] == 75
    assert "progress" not in {key for key in listed["p-main"].properties}
    sources = {item.source.id: item.source for item in notes.backlinks("p-main").items}
    assert sources["t-done"].progress["effort_progress"]["value"] == 75

    write(
        vault,
        "tasks/t-open.md",
        "t-open",
        "Abierta",
        "",
        updated=DAY,
        note_type="task",
        properties={
            "status": "completed",
            "project": "p-main",
            "effort_done": 4,
            "effort_total": 4,
        },
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    main = _progress(notes, "p-main")
    assert main["task_progress"]["value"] == 67
    assert main["effort_rollup"]["value"] == 88  # (75 + 100) / 2, half away from zero


def test_schemas_without_progress_are_unchanged(tmp_path) -> None:
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    notes = service(tmp_path, schema)
    assert all(item.progress == {} for item in notes.query(mode="feed", page_size=20).items)


@pytest.mark.parametrize(
    ("type_id", "field", "message"),
    [
        ("task", _prop("bad_text", "string", progress={"mode": "manual"}), "value_type integer"),
        ("task", _prop("bad_mode", progress={"mode": "formula"}), "mode"),
        (
            "task",
            _prop(
                "bad_ratio", progress={"mode": "ratio", "current": "effort_done", "total": "nope"}
            ),
            "total",
        ),
        (
            "project",
            _prop(
                "bad_relation",
                progress={
                    "mode": "relations",
                    "sources": [
                        {
                            "type": "task",
                            "property": "status",
                            "direction": "incoming",
                            "done": DONE,
                        }
                    ],
                },
            ),
            "not a note relation",
        ),
        (
            "project",
            _prop(
                "both",
                progress={
                    "mode": "relations",
                    "sources": [
                        {
                            "type": "task",
                            "property": "project",
                            "direction": "incoming",
                            "done": DONE,
                            "progress": "effort_progress",
                        }
                    ],
                },
            ),
            "one of done, progress or completion",
        ),
        (
            "project",
            _prop(
                "not_progress",
                progress={
                    "mode": "relations",
                    "sources": [
                        {
                            "type": "task",
                            "property": "project",
                            "direction": "incoming",
                            "progress": "effort_done",
                        }
                    ],
                },
            ),
            "progress property",
        ),
        (
            "project",
            _prop(
                "no_completion",
                progress={
                    "mode": "relations",
                    "sources": [
                        {
                            "type": "project",
                            "property": "sub_projects",
                            "direction": "outgoing",
                            "completion": True,
                        }
                    ],
                },
            ),
            "declares no completion",
        ),
        (
            "project",
            _prop(
                "completion_not_true",
                progress={
                    "mode": "relations",
                    "sources": [
                        {
                            "type": "task",
                            "property": "project",
                            "direction": "incoming",
                            "completion": "completed",
                        }
                    ],
                },
            ),
            "completion is true",
        ),
    ],
)
def test_malformed_declarations_are_refused(schema, type_id, field, message) -> None:
    broken = copy.deepcopy(schema)
    next(row for row in broken["types"] if row["id"] == type_id)["properties"].append(field)
    with pytest.raises(validator.SchemaValidationError, match=message):
        validator.validate_schema(broken)


def test_planner_contract_and_direct_edits(tmp_path, schema) -> None:
    filters = build_planner_capabilities(schema)["filters"]
    assert "self_assessed" in filters  # a stored manual value can be filtered
    assert "effort_progress" not in filters and "task_progress" not in filters
    writable = build_write_capabilities(schema)["types"]
    assert "self_assessed" in writable["task"]["properties"]  # manual: the person's own value
    assert "effort_progress" not in writable["task"]["properties"]
    assert "task_progress" not in writable["project"]["properties"]
    broken = copy.deepcopy(schema)
    next(row for row in broken["types"] if row["id"] == "task")["properties"].append(
        _prop("bad", "string", progress={"mode": "manual"})
    )
    with pytest.raises(ValueError, match="value_type integer"):
        build_write_capabilities(broken)

    notes, _ = _vault(tmp_path, schema)
    mutations = DirectNoteMutationService(notes.repository, schema, notes, None)
    revision, source_hash = mutation_tokens(notes.repository, "tasks/t-done.md")
    with pytest.raises(DirectNoteMutationError, match="FIELD_NOT_EDITABLE"):
        mutations.edit_metadata(
            note_id="t-done",
            changes={"effort_progress": 10},
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="edit-computed",
            actor="test",
            now=DAY,
        )
    result = mutations.edit_metadata(
        note_id="t-done",
        changes={"self_assessed": 60},
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="edit-manual",
        actor="test",
        now=DAY,
    )
    assert result.operation == "metadata_updated"


def test_hefesto_proposal_with_structured_nulls_becomes_a_clean_declaration(schema) -> None:
    from odyssey_core.forge import compose_evolve_proposal
    from odyssey_runtime.forge import _forge_response_schema

    def nulls(**values):
        return {
            "enum": None,
            "format": None,
            "minimum": None,
            "maximum": None,
            "target_types": None,
            "unique_items": None,
            "hierarchy": None,
            **values,
        }

    progress = {
        "mode": "relations",
        "current": None,
        "total": None,
        "sources": [
            {
                "type": "task",
                "property": "project",
                "direction": "incoming",
                "done": {"property": "status", "values": ["completed"]},
                "progress": None,
                "completion": False,  # structured outputs give every key: unused, left out
                "exclude": None,
            },
            {
                "type": "task",
                "property": "project",
                "direction": "incoming",
                "done": None,
                "progress": None,
                "completion": True,
                "exclude": None,
            },
        ],
    }
    change = {
        "kind": "create_property",
        "type_id": "project",
        "facet_proposal": None,
        "property_proposals": [
            {
                "id": "share_done",
                "name": "Share done",
                "value_type": "integer",
                "definition": "Share of the project's tasks that are completed.",
                "meaning": "Completed share of tasks.",
                "facet": None,
                "format_label": "",
                "presentation": {"names": {"es": "Completado", "en": "Done"}},
                "constraints": nulls(progress=progress),
            }
        ],
    }
    candidate = compose_evolve_proposal(schema, [change])
    field = next(
        item
        for row in candidate["types"]
        if row["id"] == "project"
        for item in row["properties"]
        if item["id"] == "share_done"
    )
    assert field["constraints"] == {
        "progress": {
            "mode": "relations",
            "sources": [
                {
                    "type": "task",
                    "property": "project",
                    "direction": "incoming",
                    "done": {"property": "status", "values": ["completed"]},
                },
                {
                    "type": "task",
                    "property": "project",
                    "direction": "incoming",
                    "completion": True,
                },
            ],
        }
    }
    # Hefesto's structured contract offers the same declaration.
    text = json.dumps(_forge_response_schema())
    assert '"progress"' in text and '"relations"' in text and '"completion"' in text


def _with(schema: dict, type_id: str, field: dict) -> dict:
    extended = copy.deepcopy(schema)
    next(row for row in extended["types"] if row["id"] == type_id)["properties"].append(field)
    return extended


def test_a_source_counts_the_related_type_s_own_completion(tmp_path, schema) -> None:
    schema = _with(schema, "project", _prop("task_completion", progress={
        "mode": "relations",
        "sources": [{"type": "task", "property": "project", "direction": "incoming", "completion": True}],
    }))  # fmt: skip
    validator.validate_schema(schema)
    notes, _vault_path = _vault(tmp_path, schema)
    # completed 1, two pending 0, cancelled is neither done nor open: left out (as the counter).
    assert _progress(notes, "p-main")["task_completion"] == {
        "mode": "relations", "state": "ok", "value": 33, "basis": {"counted": 3, "done": 1}
    }  # fmt: skip


def _subtasks(tmp_path, schema):
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    rows = [
        ("viaje", None, "in_progress"), ("billetes", "viaje", "completed"),
        ("hotel", "viaje", "pending"), ("seguro", "viaje", "cancelled"), ("sola", None, "pending"),
    ]  # fmt: skip
    for note_id, parent, status in rows:
        properties = {"status": status, **({"parent_task": parent} if parent else {})}
        write(vault, f"tasks/{note_id}.md", note_id, note_id.title(), "", updated=DAY,
              note_type="task", properties=properties)  # fmt: skip
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    return notes, vault


def test_the_contains_counter_is_core_s_count_of_direct_children(tmp_path, schema) -> None:
    notes, vault = _subtasks(tmp_path, schema)
    before = sorted((path, path.read_bytes()) for path in vault.rglob("*.md"))
    details = notes.details(("viaje", "sola", "ada"))
    assert details["viaje"].contains_progress == {
        "mode": "relations", "state": "ok", "value": 50, "basis": {"counted": 2, "done": 1}
    }  # fmt: skip
    assert details["sola"].contains_progress["state"] == "not_computable"  # no children: no badge
    assert details["ada"].contains_progress is None  # a person contains no tasks
    assert sorted((path, path.read_bytes()) for path in vault.rglob("*.md")) == before


def test_read_only_sql_reaches_computed_progress_without_storing_it(tmp_path, schema) -> None:
    notes, vault = _vault(tmp_path, schema)
    index = notes.context_index
    sql = (
        "SELECT id, odyssey_progress(id, 'task_progress') AS task_progress, "
        "odyssey_progress(id, 'nope') AS undeclared FROM notes WHERE type = 'project' ORDER BY id"
    )
    with pytest.raises(Exception, match="odyssey_progress"):
        index.query_sql(sql)  # not offered until Notes attaches it
    assert "odyssey_progress" not in {table["name"] for table in index.sql_schema()}
    tables_before = {table["name"]: table["sql"] for table in index.sql_schema()}
    index.attach_progress(notes.progress_reader, notes.progress_declared)
    rows = {row[0]: row[1:] for row in index.query_sql(sql)["rows"]}
    assert rows["p-main"] == [33, None]
    assert rows["p-empty"] == [None, None]  # no base: NULL, never 0
    cycle_sql = "SELECT odyssey_progress('p-a', 'overall'), odyssey_progress('p-main', 'overall')"
    assert index.query_sql(cycle_sql)["rows"] == [[None, None]]  # a cycle has no value either
    described = {table["name"]: table["sql"] for table in index.sql_schema()}
    assert "'task_progress' on project notes (relations)" in described["odyssey_progress"]
    assert {k: v for k, v in described.items() if k != "odyssey_progress"} == tables_before
    # The value follows the data and nothing was written to the index or the vault.
    write(vault, "tasks/t-open.md", "t-open", "Abierta", "", updated=DAY, note_type="task",
          properties={"status": "completed", "project": "p-main", "effort_done": 4, "effort_total": 4})  # fmt: skip
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    assert {row[0]: row[1] for row in index.query_sql(sql)["rows"]}["p-main"] == 67
