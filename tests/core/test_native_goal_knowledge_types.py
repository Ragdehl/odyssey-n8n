"""Goal and Knowledge are native types of the canonical NoteSchema (Edgar, 29/12/2026).

Any account has them, whether or not it activates Quirón; Quirón reads their definitions from the
canonical schema instead of carrying its own copy. Existing workspaces receive them through the
additive schema upgrade: never over a type the person already has under that id, never when the
addition would make the published schema invalid, and nothing else in the schema changes.
All schemas and notes here are synthetic.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from odyssey_core.forge import validate_publish_compatibility
from odyssey_core.schema_upgrade import upgrade_published_schema
from odyssey_runtime import agent_templates
from odyssey_runtime.composition import _load_workspace_schema

ROOT = Path(__file__).resolve().parents[2]
TEMPLATE = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
NATIVE = ("goal", "knowledge")


def _types(schema: dict) -> dict[str, dict]:
    return {item["id"]: item for item in schema["types"]}


def _before_native() -> dict:
    """A workspace schema published before Goal and Knowledge were native."""
    published = copy.deepcopy(TEMPLATE)
    published["types"] = [t for t in published["types"] if t["id"] not in NATIVE]
    return published


def test_the_canonical_schema_declares_goal_and_knowledge_with_their_relations() -> None:
    types = _types(TEMPLATE)
    goal, knowledge = types["goal"], types["knowledge"]
    assert goal["presentation"]["names"]["es"] == "Objetivo"
    assert knowledge["presentation"]["names"]["es"] == "Conocimiento"
    goal_props = {p["id"]: p for p in goal["properties"]}
    knowledge_props = {p["id"]: p for p in knowledge["properties"]}
    assert set(goal_props) == {
        "goal_state", "target_date", "knowledge_progress", "parent_goal", "tasks", "goal_progress"
    }  # fmt: skip
    assert set(knowledge_props) == {"knowledge_state", "prerequisites", "goals"}
    assert goal_props["parent_goal"]["constraints"]["target_types"] == ["goal"]
    assert goal_props["tasks"]["constraints"]["target_types"] == ["task"]
    assert knowledge_props["goals"]["constraints"]["target_types"] == ["goal"]
    assert knowledge_props["prerequisites"]["constraints"]["target_types"] == ["knowledge"]
    # target_date has the same storage contract as Project's (one filter field per id).
    project_date = next(p for p in types["project"]["properties"] if p["id"] == "target_date")
    assert goal_props["target_date"]["value_type"] == project_date["value_type"]
    assert not any(p.get("required") for p in [*goal["properties"], *knowledge["properties"]])
    assert not goal.get("managed_by") and not knowledge.get("managed_by")
    validate_publish_compatibility(TEMPLATE, TEMPLATE)


def test_quiron_reads_the_native_definitions_instead_of_copying_them() -> None:
    raw = json.loads((ROOT / "config/agent-templates/quiron.json").read_text(encoding="utf-8"))
    assert all(set(item) <= {"id", "alternatives"} for item in raw["suggested_types"])
    suggested = {item["id"]: item for item in agent_templates.get("quiron")["suggested_types"]}
    for type_id in NATIVE:
        native = _types(TEMPLATE)[type_id]
        assert suggested[type_id]["properties"] == native["properties"]
        assert suggested[type_id]["presentation"] == native["presentation"]
    assert suggested["goal"]["alternatives"] == ["project"]


def test_a_new_account_has_them_and_quiron_needs_nothing_prepared() -> None:
    plan = agent_templates.type_plan(
        agent_templates.get("quiron")["space"], "quiron", _types(TEMPLATE), {}, "es"
    )
    assert {row["id"]: row["state"] for row in plan} == {"goal": "present", "knowledge": "present"}
    assert upgrade_published_schema(copy.deepcopy(TEMPLATE), TEMPLATE) is None


def test_an_existing_account_receives_both_and_nothing_else_changes() -> None:
    published = _before_native()
    upgraded = upgrade_published_schema(copy.deepcopy(published), TEMPLATE)
    assert upgraded is not None
    assert _types(upgraded)["goal"] == _types(TEMPLATE)["goal"]
    assert _types(upgraded)["knowledge"] == _types(TEMPLATE)["knowledge"]
    assert [t for t in upgraded["types"] if t["id"] not in NATIVE] == published["types"]
    assert upgraded["metadata_fields"] == published["metadata_fields"]
    validate_publish_compatibility(published, upgraded)
    assert upgrade_published_schema(upgraded, TEMPLATE) is None  # idempotent


def test_customizations_of_existing_types_are_kept() -> None:
    published = _before_native()
    person = _types(published)["person"]
    person["properties"].append(
        {"id": "nickname", "value_type": "string", "required": False, "filterable": True,
         "description": "Synthetic custom property."}
    )  # fmt: skip
    published["types"].append(
        {"id": "recipe", "name": "Recipe", "description": "Synthetic custom type.",
         "examples": [], "properties": []}
    )  # fmt: skip
    upgraded = upgrade_published_schema(copy.deepcopy(published), TEMPLATE)
    assert upgraded is not None
    assert _types(upgraded)["person"] == person
    assert _types(upgraded)["recipe"] == _types(published)["recipe"]
    assert {"goal", "knowledge"} <= set(_types(upgraded))


def test_a_type_the_person_already_created_under_that_id_is_never_touched() -> None:
    published = _before_native()
    own_goal = {
        "id": "goal",
        "name": "Meta",
        "description": "Synthetic goal type the person designed with Hefesto.",
        "examples": [],
        "properties": [
            {"id": "horizon", "value_type": "string", "required": False, "filterable": True,
             "description": "Synthetic.", "constraints": {"enum": ["short", "long"]}}
        ],
    }  # fmt: skip
    published["types"].append(copy.deepcopy(own_goal))
    upgraded = upgrade_published_schema(copy.deepcopy(published), TEMPLATE)
    assert upgraded is not None
    assert _types(upgraded)["goal"] == own_goal  # theirs, unchanged
    assert _types(upgraded)["knowledge"] == _types(TEMPLATE)["knowledge"]  # links to their goal


def test_a_type_already_created_for_quiron_with_hefesto_stays_as_published() -> None:
    published = _before_native()
    published["types"].extend(copy.deepcopy([_types(TEMPLATE)[t] for t in NATIVE]))
    assert upgrade_published_schema(copy.deepcopy(published), TEMPLATE) is None


def test_a_conflicting_filter_field_leaves_the_schema_as_published() -> None:
    published = _before_native()
    # The person already uses ``goals`` as a filterable text field: Knowledge's ``goals`` (notes)
    # would conflict. Goal's knowledge progress counts Knowledge, so neither is forced in.
    _types(published)["project"]["properties"].append(
        {"id": "goals", "value_type": "string", "required": False, "filterable": True,
         "description": "Synthetic free-text goals."}
    )  # fmt: skip
    assert upgrade_published_schema(copy.deepcopy(published), TEMPLATE) is None


def test_a_task_type_without_completion_keeps_goal_out_instead_of_forcing_it() -> None:
    published = _before_native()
    task = _types(published)["task"]
    for prop in task["properties"]:
        for key in ("calendar_role", "calendar_hidden_values", "calendar_open_values"):
            prop.pop(key, None)
    # A Forge edit changed the status values, so the Calendar upgrade gives it no role either.
    next(p for p in task["properties"] if p["id"] == "status")["constraints"]["enum"].append("x")
    upgraded = upgrade_published_schema(copy.deepcopy(published), TEMPLATE)
    types = _types(upgraded) if upgraded is not None else _types(published)
    # Goal's progress counts tasks by their declared completion; Knowledge links to goals.
    assert "goal" not in types and "knowledge" not in types


def test_rollback_to_a_template_without_them_keeps_the_published_types() -> None:
    upgraded = upgrade_published_schema(_before_native(), TEMPLATE)
    old_template = _before_native()
    assert upgrade_published_schema(copy.deepcopy(upgraded), old_template) is None
    validate_publish_compatibility(upgraded, upgraded)


def test_a_previous_choice_of_an_existing_type_still_serves_the_role() -> None:
    plan = agent_templates.type_plan(
        agent_templates.get("quiron")["space"],
        "quiron",
        _types(TEMPLATE),
        {"goal": "project"},
        "es",
    )
    rows = {row["id"]: row for row in plan}
    assert rows["goal"]["state"] == "reused" and rows["goal"]["bound_to"] == "project"
    assert rows["knowledge"]["state"] == "present"


def test_the_workspace_schema_file_is_upgraded_in_place(tmp_path: Path) -> None:
    template_path = tmp_path / "template.json"
    template_path.write_text(json.dumps(TEMPLATE, ensure_ascii=False))
    state, vault = tmp_path / "state", tmp_path / "vault"
    vault.mkdir()
    note = vault / "people" / "ana.md"
    note.parent.mkdir()
    note.write_text("---\nid: p1\ntype: person\nname: Ana\n---\n", encoding="utf-8")
    # First load copies the template; replace it with a pre-native published schema.
    _schema, active_path, _workspace = _load_workspace_schema(template_path, state, vault)
    published = _before_native()
    active_path.write_text(json.dumps(published, ensure_ascii=False))
    schema, again, _ = _load_workspace_schema(template_path, state, vault)
    assert again == active_path
    assert {"goal", "knowledge"} <= set(_types(schema))
    assert (
        json.loads(active_path.read_text())["types"][: len(published["types"])]
        == published["types"]
    )
    assert note.read_text(encoding="utf-8").startswith("---\nid: p1\n")  # notes untouched
