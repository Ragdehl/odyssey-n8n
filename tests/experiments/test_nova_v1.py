from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

from experiments.semantic_reference_lab import nova

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def schema():
    value = json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())
    value["types"].append({"id": "specimen", "name": "Specimen", "description": "A synthetic research specimen", "examples": ["fixture specimen"], "properties": [
        {"id": "mass_g", "value_type": "integer", "description": "Mass in grams", "required": False, "filterable": True},
        {"id": "habitat", "value_type": "string", "description": "Observed habitat", "required": False, "filterable": True},
    ]})
    return value


@pytest.fixture
def bindings():
    return [
        {"ref": "r0", "stable_id": "person-7", "kind": "resolved", "type": "person", "mention": "Ada"},
        {"ref": "r1", "stable_id": "person-8", "kind": "self", "type": "person", "mention": "me"},
        {"ref": "r2", "stable_id": None, "kind": "proposed", "proposed_type": "specimen", "mention": "sample"},
    ]


def test_request_is_compact_dynamic_and_strips_unrequested_note_content(schema, bindings, tmp_path):
    prompt = tmp_path / "prompt.txt"
    prompt.write_text("small prompt")
    payload = nova.build_request(
        "In another order, record this.", luna={"intent": "WRITE", "proposition": "Ada observed it", "occurred_at": None,
        "references": [{"mention": "Ada", "description": "researcher"}], "owner": "must be omitted", "explanation": "omit"},
        bindings=[{**bindings[0], "facts": ["private note text"], "backlinks": ["other"]}],
        note_properties=[{"ref": "r0", "field": "mass_g", "value": 12, "content": "not sent"}],
        schema=schema, app_capabilities=[{"id": "calendar", "managed_by": "calendar", "private": True}],
        read_catalog=[{"id": "day", "description": "day read", "notes": "not sent"}], prompt_path=prompt,
    )
    context = json.loads(payload["input"])
    assert "facts" not in context["references"][0] and "backlinks" not in context["references"][0]
    assert "content" not in context["note_properties"][0]
    assert "owner" not in context["interpretation"] and "explanation" not in context["interpretation"]
    assert context["app_capabilities"] == [{"id": "calendar", "managed_by": "calendar"}]
    assert {row["id"] for row in context["schema_definitions"]["types"]} >= {"specimen"}
    output_schema = payload["text"]["format"]["schema"]
    assert "mass_g" in json.dumps(output_schema)
    assert "answer" in json.dumps(output_schema) and "collection" in json.dumps(output_schema)
    assert payload["instructions"] == "small prompt"


def test_injected_client_and_response_lowering(schema, bindings):
    result = {"actions": [{"kind": "retrieve", "target_ref": "r0", "query": "observations", "scope": "collection",
              "presentation": "notes", "filters": [], "managed_destination": None, "fact": None, "properties": []}],
              "clarification": None, "explanation": "read request"}
    seen = {}
    class Client:
        class responses:
            @staticmethod
            def create(**kwargs):
                seen.update(kwargs)
                return SimpleNamespace(output_text=json.dumps(result))
    lowered = nova.interpret("show observations", client=Client(), luna={"intent": "READ", "proposition": "observations", "occurred_at": None},
                             bindings=bindings, note_properties=[], schema=schema)
    assert lowered.actions[0].core_action is None  # anchored READ awaits the stable-ID Core seam
    unanchored = dict(result["actions"][0], target_ref=None)
    plan = nova.lower({"actions": [unanchored], "clarification": None, "explanation": "read"}, bindings, schema, {"intent": "READ"}).actions[0]
    assert plan.core_action.result_shape == "collection"
    assert plan.core_action.plan.query == "observations"
    assert seen["store"] is False


def test_reference_grammar_supports_duplicate_surface_different_ids_self_and_escapes(bindings):
    fact, refs = nova._parse_fact(r"{r0|Ada} met {r1|Ada}; literal \{x\|y\} and {{braces}}", bindings)
    assert fact == r"{{ref:0}} met {{ref:1}}; literal {x|y} and {braces}"
    assert [(ref.local_id, ref.stable_id) for ref in refs] == [("r0", "person-7"), ("r1", "person-8")]
    with pytest.raises(ValueError, match="unknown local"):
        nova._parse_fact("{r9|nobody}", bindings)


def test_record_facts_are_additive_and_calendar_uses_interpreted_date(schema, bindings):
    value = {"actions": [{"kind": "record", "target_ref": None, "managed_destination": "calendar",
              "fact": "Correction: {r0|Ada} arrived", "properties": [], "filters": []}],
             "clarification": None, "explanation": "append the correction"}
    lowered = nova.lower(value, bindings, schema, {"intent": "WRITE", "occurred_at": "2026-11-02"})
    action = lowered.actions[0]
    assert action.fact_template == "Correction: {{ref:0}} arrived"
    assert action.occurrence_date == "2026-11-02"
    assert action.executable is False and action.core_action is None
    # Fact action has no operation selector; property removal remains separately schema-owned.
    record_schema = nova.response_schema(schema, bindings)["properties"]["actions"]["items"]["anyOf"][0]
    assert "intent" not in record_schema["properties"]
    assert record_schema["properties"]["fact"]["type"] == ["string", "null"]


def test_property_update_is_distinct_from_retrieval_predicate(schema, bindings):
    record = {"actions": [{"kind": "record", "target_ref": "r2", "managed_destination": None,
              "fact": None, "properties": [{"field": "mass_g", "op": "set", "value": 17}], "filters": []}],
              "clarification": None, "explanation": "update property"}
    lowered = nova.lower(record, bindings, schema, {"intent": "WRITE"})
    assert lowered.actions[0].properties[0].field == "mass_g"
    retrieval = {"actions": [{"kind": "retrieve", "target_ref": None, "query": "specimens heavier than 12g", "scope": "collection",
                  "presentation": "notes", "filters": [{"field": "mass_g", "op": "gt", "value": 12}],
                  "managed_destination": None, "fact": None, "properties": []}], "clarification": None, "explanation": "find"}
    read = nova.lower(retrieval, bindings, schema, {"intent": "READ"}).actions[0]
    assert read.filters[0].op == "gt" and read.core_action.plan.filters[0].field == "mass_g"
    equality = deepcopy(retrieval)
    equality["actions"][0]["filters"][0]["op"] = "eq"
    assert nova.lower(equality, bindings, schema, {"intent": "READ"}).actions[0].filters[0].op == "eq"


@pytest.mark.parametrize("message", ["The archive was read first.", "Primero se leyó el archivo."])
def test_message_order_or_language_does_not_change_contract_schema(message, schema, bindings):
    luna = {"intent": "READ", "proposition": "archive", "occurred_at": None}
    current = nova.build_request(message, luna=luna, bindings=bindings, note_properties=[], schema=schema)
    baseline = nova.build_request("Read archive.", luna=luna, bindings=bindings, note_properties=[], schema=schema)
    assert current["text"] == baseline["text"]
    assert isinstance(message, str)


def test_unbindable_and_ambiguous_refs_never_claim_executable_writes(schema, bindings):
    value = {"actions": [{"kind": "record", "target_ref": "r2", "managed_destination": None,
              "fact": "The sample arrived", "properties": [], "filters": []}], "clarification": None, "explanation": "record"}
    lowered = nova.lower(value, bindings, schema, {"intent": "WRITE"})
    assert lowered.actions[0].executable is False
    ambiguous = [{**bindings[0], "kind": "ambiguous", "stable_id": None}]
    ambiguous_write = deepcopy(value)
    ambiguous_write["actions"][0]["target_ref"] = "r0"
    with pytest.raises(ValueError, match="usable binding"):
        nova.lower(ambiguous_write, ambiguous, schema, {"intent": "WRITE"})
    clarification = nova.lower({"actions": [], "clarification": "Which Ada?", "explanation": "ambiguous"}, ambiguous, schema, {"intent": "CLARIFY"})
    assert clarification.clarification == "Which Ada?" and clarification.actions == ()


def test_at_most_one_fact_and_record_requires_owner_but_property_only_can_repeat(schema, bindings):
    base = {"kind": "record", "target_ref": "r0", "managed_destination": None,
            "fact": "A fact", "properties": [], "filters": []}
    proposal = {"actions": [base, {**base, "target_ref": "r1", "fact": "Another fact"}],
                "clarification": None, "explanation": "two assertions"}
    with pytest.raises(ValueError, match="at most one"):
        nova.lower(proposal, bindings, schema, {"intent": "WRITE"})
    no_owner = {"actions": [{**base, "target_ref": None}], "clarification": None, "explanation": "owner omitted"}
    with pytest.raises(ValueError, match="requires a target"):
        nova.lower(no_owner, bindings, schema, {"intent": "WRITE"})
    property_only = {"actions": [{**base, "target_ref": "r2", "fact": None, "properties": [{"field": "mass_g", "op": "set", "value": 2}]},
                                 {**base, "target_ref": "r2", "fact": None, "properties": [{"field": "habitat", "op": "set", "value": "wetland"}]}],
                     "clarification": None, "explanation": "two property updates"}
    assert len(nova.lower(property_only, bindings, schema, {"intent": "WRITE"}).actions) == 2
    bad_property = {"actions": [{**base, "target_ref": "r2", "fact": None, "properties": [{"field": "not_in_schema", "op": "set", "value": 2}]}],
                    "clarification": None, "explanation": "invalid field"}
    with pytest.raises(ValueError, match="property field"):
        nova.lower(bad_property, bindings, schema, {"intent": "WRITE"})


def test_gaia_proposal_is_not_recreated_and_read_cannot_write(schema, bindings):
    read = {"actions": [{"kind": "retrieve", "target_ref": "r2", "query": "sample notes", "scope": "one",
             "presentation": "notes", "filters": [], "managed_destination": None, "fact": None, "properties": []}],
            "clarification": None, "explanation": "read"}
    lowered = nova.lower(read, bindings, schema, {"intent": "READ"})
    assert all(item.kind != "record" for item in lowered.actions)
    assert lowered.actions[0].target_ref == "r2"
    valid_record = {"actions": [{"kind": "record", "target_ref": "r2", "managed_destination": None,
                     "fact": "A new fact", "properties": [], "filters": []}],
                    "clarification": None, "explanation": "attempted write"}
    with pytest.raises(ValueError, match="WRITE intent"):
        nova.lower(valid_record, bindings, schema, {"intent": "READ"})


@pytest.mark.parametrize("intent, error", [("READ", "WRITE intent"), (None, "supported Luna intent"),
                                             ("DELEGATE", "supported Luna intent"),
                                             ("CLARIFY", "CLARIFY intent"),
                                             ("UNRECOGNIZED_REQUEST", "supported Luna intent")])
def test_record_requires_explicit_write_intent(intent, error, schema, bindings):
    record = {"actions": [{"kind": "record", "target_ref": "r0", "managed_destination": None,
              "fact": "An additive observation", "properties": [], "filters": []}],
              "clarification": None, "explanation": "record"}
    with pytest.raises(ValueError, match=error):
        nova.lower(record, bindings, schema, {"intent": intent})


def test_missing_or_out_of_scope_intent_rejects_before_action_lowering(schema, bindings):
    empty = {"actions": [], "clarification": None, "explanation": "no operation"}
    for intent in (None, "DELEGATE", "UNRECOGNIZED_REQUEST"):
        with pytest.raises(ValueError, match="supported Luna intent"):
            nova.lower(empty, bindings, schema, {"intent": intent})
    with pytest.raises(ValueError, match="CLARIFY intent"):
        nova.lower({**empty, "actions": [{"kind": "retrieve"}]}, bindings, schema, {"intent": "CLARIFY"})


def test_schema_rejects_unknown_reference_and_prompt_has_no_test_examples(schema, bindings):
    output = nova.response_schema(schema, bindings)
    assert '"enum": ["r0", "r1", "r2"]' in json.dumps(output)
    prompt = nova.PROMPT_PATH.read_text()
    assert "N01" not in prompt and "Ada" not in prompt and "{r0|" not in prompt
