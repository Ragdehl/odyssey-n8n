"""Offline IA2 adapter contract tests; injected client only, no provider or persistence."""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from experiments.semantic_reference_lab import ia2
from odyssey_core.planner_capabilities import build_write_capabilities
from odyssey_core.request_planning import RequestPlan, RetrieveAction, WriteAction

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())
CONTEXT = {"date": "2031-04-05", "time": "12:00", "timezone": "Europe/Paris"}
IA1 = {
    "intent": "WRITE",
    "proposition": "Original semantic proposition.",
    "references": [{"mention": "identity", "description": "a described identity"}],
    "owner": None,
    "occurred_at": None,
}


class FakeResponses:
    def __init__(self, output: str):
        self.output = output
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return SimpleNamespace(output_text=self.output)


class FakeClient:
    def __init__(self, output: str):
        self.responses = FakeResponses(output)


def envelope(result):
    return json.dumps({"result": result})


def plan(*actions):
    return {
        "outcome": "PLAN",
        "actions": list(actions),
        "limitations": [],
        "clarification_code": None,
        "presentation_intent": "answer",
    }


def selection(query, *, collection_subject=None):
    return {
        "entity": None,
        "query": query,
        "type": None,
        "type_explicit": False,
        "filters": [],
        "link_scope": None,
        "self_target": None,
        "relational_reference": None,
        "semantic_set": None,
        "collection_subject": collection_subject,
        "date_scope": None,
    }


def test_request_payload_preserves_original_v4_and_injects_dynamic_schema_and_capabilities(tmp_path):
    prompt = tmp_path / "ia2.txt"
    prompt.write_text("isolated instructions", encoding="utf-8")
    request = ia2.build_ia2_request(
        "Literal original.", IA1, SCHEMA, CONTEXT, prompt_path=prompt
    )
    call_input = json.loads(request["input"])
    writes = build_write_capabilities(SCHEMA)
    dynamic_type = next(iter(writes["types"]))

    assert call_input["original_request"] == "Literal original."
    assert call_input["ia1_interpretation"] == IA1
    assert call_input["note_schema"] == SCHEMA
    assert call_input["capabilities"]["retrieval"]["current_context"] == CONTEXT
    assert dynamic_type in call_input["capabilities"]["write"]["types"]
    assert request["instructions"] == "isolated instructions"
    assert request["store"] is False
    result_schema = request["text"]["format"]["schema"]
    assert result_schema["$defs"]["semantic_identity"]["properties"]["note_type"][
        "anyOf"
    ][1]["enum"] == list(writes["types"])


def test_alternative_note_schema_changes_capabilities_and_structured_contract():
    product_schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    test_request = ia2.build_ia2_request("request", IA1, SCHEMA, CONTEXT)
    product_request = ia2.build_ia2_request("request", IA1, product_schema, CONTEXT)
    test_call = json.loads(test_request["input"])
    product_call = json.loads(product_request["input"])
    test_types = test_request["text"]["format"]["schema"]["$defs"]["semantic_identity"]["properties"]["note_type"]["anyOf"][1]["enum"]
    product_types = product_request["text"]["format"]["schema"]["$defs"]["semantic_identity"]["properties"]["note_type"]["anyOf"][1]["enum"]

    fixture_only_types = set(test_call["capabilities"]["write"]["types"]) - set(
        product_call["capabilities"]["write"]["types"]
    )
    assert fixture_only_types
    assert fixture_only_types.isdisjoint(product_call["capabilities"]["write"]["types"])
    assert test_types == list(test_call["capabilities"]["write"]["types"])
    assert product_types == list(product_call["capabilities"]["write"]["types"])


def test_injected_client_returns_read_through_existing_request_plan_contract():
    result = plan({
        "kind": "retrieve",
        "result_shape": "collection",
        "plan": selection("query", collection_subject="query"),
    })
    client = FakeClient(envelope(result))
    decoded = ia2.interpret_ia2(
        "original read", IA1, SCHEMA, CONTEXT, client=client
    )

    assert isinstance(decoded, RequestPlan)
    assert isinstance(decoded.actions[0], RetrieveAction)
    assert decoded.actions[0].result_shape == "collection"
    assert len(client.responses.calls) == 1


def test_injected_client_write_is_compiled_by_existing_semantic_write_contract():
    note_type = next(iter(build_write_capabilities(SCHEMA)["types"]))
    semantic_action = {
        "kind": "write",
        "operations": [{
            "target": {
                "description": "synthetic described identity",
                "binding": "described",
                "direct_name": "Synthetic identity",
                "note_type": note_type,
                "type_explicit": False,
                "filters": [],
                "candidate_scope": None,
            },
            "apply_to": "one",
            "intent": "record",
            "facts": [{"parts": [{"kind": "literal", "text": "synthetic fact"}]}],
            "properties": [],
            "tag_changes": [],
            "destination_type": None,
            "occurrence_date": None,
        }],
    }
    client = FakeClient(envelope(plan(semantic_action)))
    decoded = ia2.interpret_ia2("synthetic original", IA1, SCHEMA, CONTEXT, client=client)

    assert isinstance(decoded, RequestPlan)
    assert isinstance(decoded.actions[0], WriteAction)
    assert decoded.actions[0].units[0].facts == ("synthetic fact",)


def test_raw_response_receipt_can_be_retained_for_traceable_offline_evaluation():
    raw = envelope(plan({"kind": "retrieve", "result_shape": "single", "plan": selection("query")}))
    receipt = ia2.interpret_ia2_with_receipt(
        "synthetic original", IA1, SCHEMA, CONTEXT, client=FakeClient(raw)
    )
    assert receipt.raw_json == raw
    assert receipt.parsed_json["result"]["outcome"] == "PLAN"
    assert isinstance(receipt.compiled, RequestPlan)


def test_invalid_raw_response_is_retained_without_compiling():
    receipt = ia2.interpret_ia2_with_receipt(
        "synthetic original", IA1, SCHEMA, CONTEXT, client=FakeClient("not JSON")
    )
    assert receipt.raw_json == "not JSON"
    assert receipt.parsed_json is None
    assert receipt.compiled is None
    assert receipt.error_type == "JSONDecodeError"


