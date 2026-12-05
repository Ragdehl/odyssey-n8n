from __future__ import annotations

import json
from pathlib import Path

from experiments.semantic_reference_lab import nova_v34_ambiguity
from experiments.semantic_reference_lab import nova_v34_sequential_properties as sequential


def test_facts_stage_reuses_frozen_v34_inputs_and_only_reduces_write_output() -> None:
    frozen = nova_v34_ambiguity.prepared_cases()
    prepared = sequential.prepared_cases()
    assert list(prepared) == sequential.CASE_IDS
    assert len(prepared) == 41
    for case_id, item in prepared.items():
        baseline = frozen[case_id]["payload_v33"]
        payload = item["payload_facts"]
        assert payload["input"] == baseline["input"]
        assert payload["model"] == baseline["model"]
        assert payload["reasoning"] == baseline["reasoning"]
        assert payload["max_output_tokens"] == 1400
        assert payload["store"] is False
        schema = payload["text"]["format"]["schema"]
        assert set(schema["properties"]) == {"fact", "clarification", "explanation"}
        assert schema["properties"]["fact"] == baseline["text"]["format"]["schema"]["properties"]["fact"]


def test_specialist_gets_actual_facts_and_full_frozen_semantic_context() -> None:
    item = sequential.prepared_cases()["N01"]
    facts = {"case_id": "N01", "outcome": "parsed_json", "response_id": "resp-facts",
             "parsed_json": {"fact": {"destination": "r0", "text": "La bicicleta es azul."},
                             "clarification": None, "explanation": "diagnóstico"}}
    payload = sequential.properties_payload(item, facts)
    assert payload is not None
    actual = json.loads(payload["input"])
    frozen = json.loads(item["payload_properties_base"]["input"])
    assert actual["message"] == frozen["message"]
    assert actual["interpretation"] == frozen["interpretation"]
    assert actual["resolved_bindings"] == frozen["usable_bindings"]
    assert actual["unbound_mentions"] == frozen["unbound_mentions"]
    assert actual["schema_definitions"] == frozen["schema_definitions"]
    assert actual["current_properties"] == frozen["read_only_note_properties"]
    assert actual["existing_factual_context"] == frozen["read_catalog"]
    assert actual["nova_facts"] == {
        "fact": facts["parsed_json"]["fact"],
        "clarification": None,
    }
    assert "explanation" not in actual["nova_facts"]
    schema = payload["text"]["format"]["schema"]
    assert set(schema["properties"]) == {"properties", "explanation"}
    assert schema["properties"]["properties"] == item["payload_properties_base"]["text"]["format"]["schema"]["properties"]["properties"]


def test_specialist_is_skipped_for_clarification_or_unparseable_facts() -> None:
    item = sequential.prepared_cases()["N15"]
    for row in (
        {"case_id": "N15", "outcome": "parsed_json", "parsed_json": {"fact": None, "clarification": "¿Cuál?"}},
        {"case_id": "N15", "outcome": "shape_or_parser_error"},
    ):
        assert sequential.properties_payload(item, row) is None


def test_empty_creation_fact_is_preserved_for_properties() -> None:
    item = sequential.prepared_cases()["H10"]
    row = {"case_id": "H10", "outcome": "parsed_json", "response_id": "resp-empty",
           "parsed_json": {"fact": None, "clarification": None,
                           "explanation": "Solicitud de creación vacía."}}
    payload = sequential.properties_payload(item, row)
    assert payload is not None
    actual = json.loads(payload["input"])
    assert actual["nova_facts"] == {"fact": None, "clarification": None}


def test_all_saved_facts_responses_project_only_fact_for_eligible_cases() -> None:
    root = Path(sequential.OUT)
    rows = [json.loads(line) for path in sorted(root.glob("facts-[0-9][0-9]-[0-9][0-9].jsonl"))
            for line in path.read_text(encoding="utf-8").splitlines()]
    by_case = {row["case_id"]: row for row in rows}
    assert len(rows) == 41
    assert set(by_case) == set(sequential.CASE_IDS)
    eligible = 0
    for case_id in sequential.CASE_IDS:
        item = sequential.prepared_cases()[case_id]
        row = by_case[case_id]
        payload = sequential.properties_payload(item, row)
        output = row["parsed_json"]
        if output["clarification"] is not None:
            assert payload is None
            continue
        assert payload is not None
        actual = json.loads(payload["input"])
        assert actual["nova_facts"] == {"fact": output["fact"], "clarification": None}
        assert "explanation" not in actual["nova_facts"]
        eligible += 1
    assert eligible == 37


def test_dynamic_property_constraints_are_carried_without_named_type_rules() -> None:
    schema = {"properties": {"properties": {"items": {"anyOf": [{"properties": {
        "target_ref": {"enum": ["r7"]}, "field": {"enum": ["status"]},
        "value": {"type": "string"}}}]}}}}
    actual = sequential._apply_dynamic_constraints(
        schema,
        [{"ref": "r7", "type": "future_type"}],
        {"types": [{"id": "future_type", "properties": [{"id": "status",
                  "constraints": {"allowed_values": ["open", "closed"]}}]}]},
    )
    assert actual["properties"]["properties"]["items"]["anyOf"][0]["properties"]["value"]["enum"] == ["open", "closed"]


def test_schema_and_runner_have_no_case_specific_semantic_dispatch() -> None:
    source = sequential.__file__
    text = open(source, encoding="utf-8").read()
    assert "case_id ==" not in text
    assert "if case_id in" not in text
    assert "responses.create" in text
    assert ".with_options(max_retries=0)" in text
