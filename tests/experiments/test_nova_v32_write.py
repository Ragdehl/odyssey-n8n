import json

import pytest

from experiments.semantic_reference_lab import nova_v32_write


def test_v32_projects_only_linkable_bindings_and_preserves_upstream_date():
    source = {
        "interpretation": {"intent": "WRITE", "occurred_at": "2026-04-08", "proposition": "A dated assertion."},
        "references": [
            {"ref": "r0", "state": "existing", "type": "person", "mention": "Mira"},
            {"ref": "r1", "state": "new", "type": "place", "mention": "Lugo"},
            {"ref": "r2", "state": "plain", "mention": "its cover"},
            {"ref": "r3", "state": "ambiguous", "mention": "the editor"},
        ],
        "schema_definitions": {"types": [{"id": "person"}, {"id": "place"}, {"id": "book"}], "metadata_fields": [{"id": "type"}]},
        "note_properties": [{"ref": "r0", "field": "city", "value": "Paris"}],
    }
    projected, usable = nova_v32_write._project_input(source)
    assert projected["interpretation"]["resolved_occurrence_date"] == "2026-04-08"
    assert "occurred_at" not in projected["interpretation"]
    assert [row["ref"] for row in usable] == ["r0", "r1"]
    assert [row["mention"] for row in projected["unbound_mentions"]] == ["its cover", "the editor"]
    assert projected["unbound_mentions"][1]["state"] == "ambiguous"
    assert {row["id"] for row in projected["schema_definitions"]["types"]} == {"person", "place"}
    assert projected["read_only_properties"] == source["note_properties"]


def test_v32_property_targets_and_fields_are_scoped_to_binding_type():
    bindings = [
        {"ref": "r0", "state": "existing", "type": "specimen"},
        {"ref": "r1", "state": "new", "type": "landmark"},
    ]
    definitions = {"types": [
        {"id": "specimen", "properties": [{"id": "mass", "value_type": "integer"}]},
        {"id": "landmark", "properties": [{"id": "district", "value_type": "string"}]},
    ]}
    schema = nova_v32_write._property_schema(bindings, definitions)
    branches = schema["items"]["anyOf"]
    assert len(branches) == 2
    assert [(row["properties"]["target_ref"]["enum"], row["properties"]["field"]["enum"]) for row in branches] == [(["r0"], ["mass"]), (["r1"], ["district"])]


def test_v32_preserves_schema_declared_property_value_constraints():
    schema = nova_v32_write._property_schema(
        [{"ref": "r0", "state": "existing", "type": "record"}],
        {"types": [{"id": "record", "properties": [{"id": "state", "value_type": "string", "constraints": {"allowed_values": ["draft", "signed"]}}]}]},
    )
    assert schema["items"]["anyOf"][0]["properties"]["value"]["enum"] == ["draft", "signed"]


def test_v32_fails_explicitly_for_property_types_outside_shared_writer_contract():
    with pytest.raises(ValueError, match="unsupported writable property value type"):
        nova_v32_write._property_schema(
            [{"ref": "r0", "state": "existing", "type": "future_type"}],
            {"types": [{"id": "future_type", "properties": [{"id": "opaque", "value_type": "boolean"}]}]},
        )


def test_v32_prepares_only_frozen_write_cases_with_fixed_settings_and_invariants():
    cases = nova_v32_write.prepared_cases()
    assert list(cases) == nova_v32_write.CASE_IDS
    assert len(cases) == 41
    assert not (set(cases) & nova_v32_write.READ_ONLY_CASES)
    for item in cases.values():
        payload = item["payload_v32_write"]
        assert payload["model"] == "gpt-5.6-luna"
        assert payload["reasoning"] == {"effort": "low"}
        assert payload["max_output_tokens"] == 1400
        assert payload["store"] is False
        projected = json.loads(payload["input"])
        assert "usable_bindings" in projected and "unbound_mentions" in projected
        assert "occurred_at" not in projected["interpretation"]
        assert payload["text"]["format"]["name"] == "nova_v32_write"
        assert payload["text"]["format"]["schema"]["properties"]["read"] == {"type": "null"}


def test_v32_projection_preserves_full_resolved_note_knowledge_without_copying_it_into_prompt_scope():
    source = {
        "references": [{"ref": "r0", "state": "existing", "type": "project", "mention": "P"}],
        "relationship_context": [{"note_id": "p", "own_facts": ["own"], "incoming_facts": ["backlink"]}],
        "schema_definitions": {"types": [{"id": "project", "properties": []}, {"id": "vehicle"}]},
    }
    projected, _ = nova_v32_write._project_input(source)
    assert projected["relationship_context"] == source["relationship_context"]
    assert "incoming_facts" in projected["relationship_context"][0]
    assert [row["id"] for row in projected["schema_definitions"]["types"]] == ["project"]
