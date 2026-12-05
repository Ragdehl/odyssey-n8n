"""Deterministic Gaia dispatch and contract checks; no provider or writes."""
from __future__ import annotations

import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from experiments.semantic_reference_lab import gaia, gaia_live

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())
LUNA = {"intent": "WRITE", "proposition": "A stated proposition", "owner": "entity", "occurred_at": None}


def test_frozen_45_dispatches_ten_and_skips_thirty_five():
    cases = gaia_live.frozen_cases()
    eligible = [row for row in cases if row["eligible"]]
    skipped = [row for row in cases if not row["eligible"]]
    assert len(cases) == 45
    assert len(eligible) == 10
    assert len(skipped) == 35
    assert {row["case_id"] for row in eligible} == {
        "N01", "N02", "N03", "N04", "N05", "N20", "N21", "N27", "H05", "H10"
    }


def test_live_runner_loads_the_frozen_fixture_schema():
    assert gaia_live.load_frozen_schema() == SCHEMA


def test_v1_default_is_byte_for_byte_legacy_payload():
    refs = [{"mention": "a", "description": "a described identity", "outcome": "UNRESOLVED"}]
    legacy = gaia.build_request(LUNA, refs, SCHEMA, prompt_path=gaia.PROMPT_PATH)
    default = gaia.build_request(LUNA, refs, SCHEMA)
    assert default == legacy
    assert gaia.prompt_sha256() == "88442b1faaf1a2e7508ae5a1185282035ef0e14b8e1355532c077abd83c2fa44"


def test_v1_runner_receipt_shape_stays_legacy():
    source = next(row for row in gaia_live.frozen_cases() if row["case_id"] == "N01")
    response = SimpleNamespace(
        output_text=json.dumps({"decisions": [{
            "reference_index": 1, "decision": "create", "name": "Vehicle", "note_type": "vehicle"
        }]}), id="offline", usage={"input_tokens": 1, "output_tokens": 2},
    )
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: response))
    row = gaia_live.run_one(source, gaia_live.load_frozen_schema(), client=client)
    old_receipt = json.loads((ROOT / "docs/experiments/results/gaia-v1-20261128/batch-00-05.jsonl").read_text().splitlines()[0])
    assert set(row) == set(old_receipt)
    assert "variant" not in row


def test_alternative_schema_types_and_descriptions_are_dynamic():
    schema = copy.deepcopy(SCHEMA)
    schema["types"].append({"id": "recipe", "name": "Recipe", "description": "A prepared-food formula."})
    refs = [{"mention": "something", "description": "described", "outcome": "UNRESOLVED"}]
    request = gaia.build_request(LUNA, refs, schema)
    payload = json.loads(request["input"])
    assert payload["ordinary_note_types"][-1] == {
        "id": "recipe", "name": "Recipe", "description": "A prepared-food formula."
    }
    types = request["text"]["format"]["schema"]["properties"]["decisions"]["items"]["properties"]["note_type"]["enum"]
    assert "recipe" in types
    assert "calendar_day" not in types
    assert "concept" not in types


@pytest.mark.parametrize("variant", ["v2", "v2-log"])
def test_v2_variants_add_only_the_approved_prompt_instruction(variant):
    refs = [{"mention": "a", "description": "a described identity", "outcome": "UNRESOLVED"}]
    v1 = gaia.build_request(LUNA, refs, SCHEMA)
    v2 = gaia.build_request(LUNA, refs, SCHEMA, variant="v2")
    request = gaia.build_request(LUNA, refs, SCHEMA, variant=variant)
    assert "A meaningful description can identify an entity even when it has no proper name; the absence of a proper name alone does not require clarification." in v2["instructions"]
    assert v2["instructions"].startswith(v1["instructions"].removesuffix("Return one decision for each unresolved reference and no other fields.\n"))
    assert request["model"] == v1["model"]
    assert request["reasoning"] == v1["reasoning"]
    assert request["max_output_tokens"] == v1["max_output_tokens"] == 768
    assert json.loads(request["input"]) == json.loads(v1["input"])
    if variant == "v2":
        assert request["text"]["format"]["schema"] == v1["text"]["format"]["schema"]
    else:
        item = request["text"]["format"]["schema"]["properties"]["decisions"]["items"]
        assert item["properties"]["explanation"] == {"type": "string"}
        assert set(item["required"]) == {"reference_index", "decision", "name", "note_type", "explanation"}
        assert "no other fields" in request["instructions"]
        assert "hidden chain-of-thought" in request["instructions"]


def test_v2_log_validates_explanation_as_free_text_and_keeps_types_dynamic():
    schema = copy.deepcopy(SCHEMA)
    schema["types"].append({"id": "recipe", "name": "Recipe", "description": "A prepared-food formula."})
    refs = [{"mention": "it", "description": "a food recipe", "outcome": "UNRESOLVED"}]
    request = gaia.build_request(LUNA, refs, schema, variant="v2-log")
    item = request["text"]["format"]["schema"]["properties"]["decisions"]["items"]
    assert "recipe" in item["properties"]["note_type"]["enum"]
    result = {"decisions": [{
        "reference_index": 0, "decision": "create", "name": "Recipe", "note_type": "recipe",
        "explanation": "The description supports an independent recipe identity.",
    }]}
    assert gaia.validate_decisions(result, refs, schema, variant="v2-log") == tuple(result["decisions"])
    with pytest.raises(ValueError, match="explanation"):
        gaia.validate_decisions({"decisions": [{
            "reference_index": 0, "decision": "clarify", "name": None, "note_type": None,
            "explanation": None,
        }]}, refs, schema, variant="v2-log")


def test_gaia_e_uses_frozen_prompt_full_catalog_and_diagnostic_explanation():
    refs = [
        {"mention": "known", "description": "existing person", "outcome": "RESOLVED"},
        {"mention": "a described entity", "description": "independent entity", "outcome": "UNRESOLVED"},
    ]
    payload = gaia.build_request_e(LUNA, refs, SCHEMA, "Record a described entity.")
    parsed = json.loads(payload["input"])
    assert payload["instructions"] == gaia.GAIA_E_PROMPT_PATH.read_text()
    assert gaia.prompt_sha256(gaia.GAIA_E_PROMPT_PATH) == (
        "44fe96559adc4b2cc58e78cc77fca8322960678398fea2ddf33e5841660a26d2"
    )
    assert payload["model"] == "gpt-5.6-luna"
    assert payload["reasoning"] == {"effort": "low"}
    assert payload["max_output_tokens"] == 768 and payload["store"] is False
    assert parsed["original_user_message"] == "Record a described entity."
    assert "references" not in parsed["luna"]
    assert [item["reference_index"] for item in parsed["references"]] == [1]
    assert parsed["references"][0]["outcome"] == "UNRESOLVED"
    assert parsed["references"][0]["available_note_types"] == gaia._ordinary_types(SCHEMA)
    item_schema = payload["text"]["format"]["schema"]["properties"]["decisions"]["items"]
    assert "explanation" in item_schema["properties"]
    result = {"decisions": [{
        "reference_index": 1, "decision": "create", "name": "A described entity",
        "note_type": "person", "explanation": "The message supports an independent person.",
    }], "explanation": "The unresolved reference describes an independent entity."}
    assert gaia.validate_decisions(result, refs, SCHEMA, variant="e") == tuple(result["decisions"])


def test_multiple_unresolved_refs_preserve_reference_indices_and_ambiguity():
    refs = [
        {"mention": "resolved", "description": "known", "outcome": "RESOLVED"},
        {"mention": "uncertain", "description": "ambiguous", "outcome": "AMBIGUOUS"},
        {"mention": "first missing", "description": "one", "outcome": "UNRESOLVED"},
        {"mention": "second missing", "description": "two", "outcome": "UNRESOLVED"},
    ]
    payload = gaia.build_request(LUNA, refs, SCHEMA)
    mapped = json.loads(payload["input"])["references"]
    assert [item["reference_index"] for item in mapped] == [0, 1, 2, 3]
    assert mapped[1]["outcome"] == "AMBIGUOUS"
    assert [item["reference_index"] for item in mapped if item["outcome"] == "UNRESOLVED"] == [2, 3]
    decisions = gaia.validate_decisions({"decisions": [
        {"reference_index": 2, "decision": "create", "name": "A name", "note_type": "person"},
        {"reference_index": 3, "decision": "no_independent_note", "name": None, "note_type": None},
    ]}, refs, SCHEMA)
    assert [item["reference_index"] for item in decisions] == [2, 3]
    assert refs[1]["outcome"] == "AMBIGUOUS"


@pytest.mark.parametrize("intent,refs", [
    ("READ", [{"outcome": "UNRESOLVED"}]),
    ("CLARIFY", [{"outcome": "UNRESOLVED"}]),
    ("WRITE", [{"outcome": "RESOLVED"}]),
    ("WRITE", [{"outcome": "AMBIGUOUS"}]),
    ("WRITE", [{"outcome": "RESOLVED"}, {"outcome": "AMBIGUOUS"}]),
])
def test_read_resolved_and_ambiguous_only_gate_out(intent, refs):
    assert not gaia.should_invoke(intent, refs)
    with pytest.raises(ValueError, match="gate is closed"):
        gaia.build_request({**LUNA, "intent": intent}, refs, SCHEMA)


def test_variant_selection_does_not_change_the_gate():
    refs = [{"mention": "known", "description": "known", "outcome": "RESOLVED"}]
    for variant in gaia.VARIANTS:
        with pytest.raises(ValueError, match="gate is closed"):
            gaia.build_request(LUNA, refs, SCHEMA, variant=variant)


def test_create_requires_schema_type_but_other_decisions_cannot_smuggle_write_data():
    refs = [{"mention": "a", "description": "an identity", "outcome": "UNRESOLVED"}]
    assert gaia.validate_decisions({"decisions": [
        {"reference_index": 0, "decision": "create", "name": "A", "note_type": "person"}
    ]}, refs, SCHEMA)
    with pytest.raises(ValueError, match="declared ordinary type"):
        gaia.validate_decisions({"decisions": [
            {"reference_index": 0, "decision": "create", "name": "A", "note_type": "recipe"}
        ]}, refs, SCHEMA)
    with pytest.raises(ValueError, match="cannot propose"):
        gaia.validate_decisions({"decisions": [
            {"reference_index": 0, "decision": "clarify", "name": "A", "note_type": None}
        ]}, refs, SCHEMA)


def test_validated_decisions_require_coverage_but_not_serialization_order():
    refs = [
        {"mention": "a", "description": "a", "outcome": "UNRESOLVED"},
        {"mention": "b", "description": "b", "outcome": "UNRESOLVED"},
    ]
    one = {"reference_index": 0, "decision": "clarify", "name": None, "note_type": None}
    with pytest.raises(ValueError, match="every unresolved"):
        gaia.validate_decisions({"decisions": [one]}, refs, SCHEMA)
    second = {"reference_index": 1, "decision": "clarify", "name": None, "note_type": None}
    reordered = gaia.validate_decisions({"decisions": [second, one]}, refs, SCHEMA)
    assert [item["reference_index"] for item in reordered] == [0, 1]


def test_gaia_e_canonicalizes_the_same_decisions_after_array_permutation():
    refs = [
        {"mention": "a", "description": "a", "outcome": "UNRESOLVED"},
        {"mention": "b", "description": "b", "outcome": "UNRESOLVED"},
    ]
    first = {
        "reference_index": 0, "decision": "clarify", "name": None, "note_type": None,
        "explanation": "Evidence is incomplete.",
    }
    second = {
        "reference_index": 1, "decision": "no_independent_note", "name": None,
        "note_type": None, "explanation": "This is a value, not a separate identity.",
    }
    ordered = gaia.validate_decisions({"decisions": [first, second]}, refs, SCHEMA, variant="e")
    permuted = gaia.validate_decisions({"decisions": [second, first]}, refs, SCHEMA, variant="e")
    assert permuted == ordered
