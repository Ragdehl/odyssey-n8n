"""Schema-derived retrieval and write capability tests."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from odyssey_core.planner_capabilities import build_planner_capabilities, build_write_capabilities
from odyssey_core.request_planning import planner_property_changes_json_schema

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def schema() -> dict:
    """Load the canonical schema used by planner capability projections."""
    return json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def test_write_capabilities_are_schema_driven(schema: dict) -> None:
    """Expose canonical writable properties without hard-coded type/property branches."""
    changed = deepcopy(schema)
    changed["types"].append(
        {
            "id": "car",
            "name": "Car",
            "description": "Reusable vehicle identity.",
            "examples": ["Family car"],
            "subtypes": [],
            "properties": [
                {
                    "id": "registration_number",
                    "value_type": "string",
                    "required": False,
                    "description": "Vehicle registration number.",
                }
            ],
        }
    )

    capabilities = build_write_capabilities(changed)

    assert capabilities["types"]["car"]["properties"]["registration_number"] == {
        "value_type": "string",
        "required": False,
        "description": "Vehicle registration number.",
        "constraints": {},
    }
    assert (
        capabilities["types"]["car"]["properties"]["registration_number"]["value_type"] == "string"
    )


def test_write_capabilities_fail_closed_on_unsupported_property_semantics(schema: dict) -> None:
    """Reject new technical value/constraint semantics until generic Core support exists."""
    unsupported_type = deepcopy(schema)
    unsupported_type["types"][0]["properties"].append(
        {
            "id": "confidence",
            "value_type": "number",
            "required": False,
            "description": "Confidence score.",
        }
    )
    with pytest.raises(ValueError, match="Unsupported writable property value type"):
        build_write_capabilities(unsupported_type)

    unsupported_constraint = deepcopy(schema)
    unsupported_constraint["types"][0]["properties"].append(
        {
            "id": "code",
            "value_type": "string",
            "required": False,
            "description": "External code.",
            "constraints": {"pattern": "^[A-Z]+$"},
        }
    )
    with pytest.raises(ValueError, match="unsupported constraints"):
        build_write_capabilities(unsupported_constraint)


def test_string_enum_flows_to_vesta_write_and_atlas_filter_capabilities(schema: dict) -> None:
    """Carry declared canonical choices through shared write and retrieval projections."""
    changed = deepcopy(schema)
    property_definition = {
        "id": "experiment_category",
        "value_type": "string",
        "required": False,
        "description": "Canonical category.",
        "constraints": {"enum": ["research", "personal"]},
        "filterable": True,
    }
    changed["types"][0]["properties"].append(property_definition)
    writes = build_write_capabilities(changed)
    retrieval = build_planner_capabilities(changed)
    assert writes["types"]["project"]["properties"]["experiment_category"]["constraints"] == {
        "enum": ["research", "personal"]
    }
    assert retrieval["filters"]["experiment_category"]["controlled_values"] == [
        "research",
        "personal",
    ]
    property_schema = planner_property_changes_json_schema(writes)
    category_value = next(
        alternative["properties"]["value"]
        for alternative in property_schema["items"]["anyOf"]
        if alternative["properties"]["field"]["enum"] == ["experiment_category"]
    )
    assert category_value == {"type": "string", "enum": ["research", "personal"]}


def test_active_project_task_schema_scopes_status_enums_and_note_array_ops() -> None:
    active_schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    writes = build_write_capabilities(active_schema)
    retrieval = build_planner_capabilities(active_schema)
    assert retrieval["filters"]["status"]["controlled_values_by_type"] == {
        "project": ["planned", "in_progress", "on_hold", "completed", "cancelled"],
        "task": ["pending", "in_progress", "in_review", "blocked", "completed", "cancelled"],
    }
    operations = [
        item["properties"]["op"]["enum"]
        for item in planner_property_changes_json_schema(writes)["items"]["anyOf"]
        if item["properties"]["field"]["enum"] == ["depends_on"]
    ]
    assert operations == [["set"], ["remove"], ["add_member"], ["remove_member"]]
    dependency = writes["types"]["task"]["properties"]["depends_on"]
    assert dependency["constraints"]["unique_items"] is True
    set_schema = next(
        item["properties"]["value"]
        for item in planner_property_changes_json_schema(writes)["items"]["anyOf"]
        if item["properties"]["field"]["enum"] == ["depends_on"]
        and item["properties"]["op"]["enum"] == ["set"]
    )
    assert set_schema == {"type": "array", "items": {"type": "string"}}
    assert "uniqueItems" not in json.dumps(set_schema)


def test_compatible_same_id_filter_fields_merge_type_scope(schema: dict) -> None:
    """Accumulate applies_to for compatible type properties instead of last-write-wins."""
    changed = deepcopy(schema)
    shared = {
        "id": "domain_status",
        "value_type": "string",
        "required": False,
        "description": "Domain status.",
        "filterable": True,
    }
    changed["types"][0]["properties"].append(deepcopy(shared))
    changed["types"][1]["properties"].append(deepcopy(shared))

    capabilities = build_planner_capabilities(changed)

    assert capabilities["filters"]["domain_status"]["applies_to"] == ["project", "document"]


def test_domain_date_limitation_does_not_discard_temporal_facts(schema: dict) -> None:
    """Clarify that a missing selector does not block storing supported temporal knowledge."""
    limitations = build_planner_capabilities(schema)["limitations"]
    description = limitations["unsupported_domain_date"]

    assert "as a selector" in description
    assert "stated precision" in description
    assert "fact on its semantic owner" in description
    assert "update an applicable supported property" in description
    assert "never infer missing date components" in description


def test_incompatible_same_id_filter_fields_fail_closed(schema: dict) -> None:
    """Reject ambiguous same-ID filter definitions rather than silently overwriting one."""
    changed = deepcopy(schema)
    changed["types"][0]["properties"].append(
        {
            "id": "domain_status",
            "value_type": "string",
            "required": False,
            "description": "Domain status.",
            "filterable": True,
        }
    )
    changed["types"][1]["properties"].append(
        {
            "id": "domain_status",
            "value_type": "integer",
            "required": False,
            "description": "Domain status.",
            "filterable": True,
        }
    )

    with pytest.raises(ValueError, match="conflicting filter field"):
        build_planner_capabilities(changed)


def test_application_managed_resources_are_exactly_exposed_for_retrieval(schema: dict) -> None:
    """Expose managed ownership for exact reads without ordinary type filters."""
    without_managed = deepcopy(schema)
    without_managed["types"] = [
        item for item in without_managed["types"] if "managed_by" not in item
    ]

    retrieval = build_planner_capabilities(schema)
    writes = build_write_capabilities(schema)

    assert "calendar_day" in retrieval["types"]
    assert retrieval["application_resources"]["calendar_day"]["managed_by"] == "calendar"
    assert "calendar_day" not in retrieval["filters"]["type"]["controlled_values"]
    assert "calendar_day" in writes["types"]
    assert writes["types"]["calendar_day"]["properties"] == {}
    assert writes["application_resources"]["calendar_day"]["properties"]["date"]["required"] is True
    assert "calendar_day" not in build_planner_capabilities(without_managed)["types"]
    assert (
        "calendar_day" not in build_planner_capabilities(without_managed)["application_resources"]
    )
    ordinary_writes = build_write_capabilities(without_managed)
    assert "calendar_day" not in ordinary_writes["types"]
    assert ordinary_writes["application_resources"] == {}


def test_person_task_and_event_properties_use_existing_generic_capabilities(schema: dict) -> None:
    """Project approved ordinary note fields without adding type-specific Core branches."""
    writes = build_write_capabilities(schema)
    retrieval = build_planner_capabilities(schema)

    assert writes["types"]["person"]["properties"].keys() >= {
        "birth_date",
        "description",
        "relationship_to_user",
    }
    assert writes["types"]["person"]["properties"]["birth_date"]["value_type"] == "date"
    assert (
        writes["types"]["person"]["properties"]["relationship_to_user"]["value_type"]
        == "array[string]"
    )
    assert writes["types"]["task"]["properties"].keys() >= {
        "status",
        "target_date",
        "deadline_at",
        "planned_start_at",
        "planned_end_at",
        "completed_at",
    }
    assert writes["types"]["event"]["properties"].keys() >= {
        "event_status",
        "start_date",
        "end_date",
        "start_at",
        "end_at",
        "location",
    }
    assert writes["types"]["task"]["properties"]["deadline_at"]["constraints"] == {
        "format": "date-time"
    }
    assert "target_date" in retrieval["filters"]
    assert "start_at" in retrieval["filters"]
    assert "status" in retrieval["filters"]


def test_managed_type_filter_properties_do_not_leak_to_planner(schema: dict) -> None:
    """Exclude application-owned properties even if they later become internally filterable."""
    changed = deepcopy(schema)
    calendar_day = next(item for item in changed["types"] if item["id"] == "calendar_day")
    calendar_day["properties"][0]["filterable"] = True

    capabilities = build_planner_capabilities(changed)

    assert "date" not in capabilities["filters"]


def test_retired_generic_types_are_absent_from_product_schema(schema: dict) -> None:
    """Keep retired note types out of production planner capabilities."""
    type_ids = {item["id"] for item in schema["types"]}
    assert "concept" not in type_ids
    assert "journal_entry" not in type_ids
