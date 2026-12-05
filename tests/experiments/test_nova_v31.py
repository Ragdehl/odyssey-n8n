import json

import pytest

from experiments.semantic_reference_lab import nova_v31


def test_v31_projects_only_linkable_bindings_and_preserves_upstream_date():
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
    projected, usable = nova_v31._project_input(source)
    assert projected["interpretation"]["resolved_occurrence_date"] == "2026-04-08"
    assert "occurred_at" not in projected["interpretation"]
    assert [row["ref"] for row in usable] == ["r0", "r1"]
    assert [row["mention"] for row in projected["unbound_mentions"]] == ["its cover", "the editor"]
    assert projected["unbound_mentions"][1]["state"] == "ambiguous"
    assert {row["id"] for row in projected["schema_definitions"]["types"]} == {"person", "place"}
    assert projected["read_only_properties"] == source["note_properties"]


def test_v31_property_targets_and_fields_are_scoped_to_binding_type():
    bindings = [
        {"ref": "r0", "state": "existing", "type": "specimen"},
        {"ref": "r1", "state": "new", "type": "landmark"},
    ]
    definitions = {"types": [
        {"id": "specimen", "properties": [{"id": "mass", "value_type": "integer"}]},
        {"id": "landmark", "properties": [{"id": "district", "value_type": "string"}]},
    ]}
    schema = nova_v31._property_schema(bindings, definitions)
    branches = schema["items"]["anyOf"]
    assert len(branches) == 2
    assert [(row["properties"]["target_ref"]["enum"], row["properties"]["field"]["enum"]) for row in branches] == [(["r0"], ["mass"]), (["r1"], ["district"])]


def test_v31_fails_explicitly_for_property_types_outside_shared_writer_contract():
    with pytest.raises(ValueError, match="unsupported writable property value type"):
        nova_v31._property_schema(
            [{"ref": "r0", "state": "existing", "type": "future_type"}],
            {"types": [{"id": "future_type", "properties": [{"id": "opaque", "value_type": "boolean"}]}]},
        )


def test_v31_prepares_all_frozen_cases_with_fixed_settings_and_invariants():
    cases = nova_v31.prepared_cases()
    assert list(cases) == nova_v31.CASE_IDS
    assert len(cases) == 45
    for item in cases.values():
        payload = item["payload_v31"]
        assert payload["model"] == "gpt-5.6-luna"
        assert payload["reasoning"] == {"effort": "low"}
        assert payload["max_output_tokens"] == 1400
        assert payload["store"] is False
        projected = json.loads(payload["input"])
        assert "usable_bindings" in projected and "unbound_mentions" in projected
        assert "occurred_at" not in projected["interpretation"]
        assert payload["text"]["format"]["name"] == "nova_v31"
