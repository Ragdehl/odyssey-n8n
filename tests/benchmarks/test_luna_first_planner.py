"""Offline contract, evaluator, cost, and runner tests for Luna-first planning."""

from __future__ import annotations

import hashlib
import io
import json
import re
import sys
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import odyssey_core.experimental_luna_planning as luna_module
from benchmarks.luna_first_planner.cost import (
    UsageTotals,
    compare_routing_costs,
    estimate_usage_cost,
    parse_usage,
)
from benchmarks.luna_first_planner.evaluate import (
    Classification,
    Evaluation,
    evaluate_payload,
    load_frozen_registry,
    summarize_evaluations,
)
from benchmarks.luna_first_planner.evaluate_v2 import (
    EVALUATOR_VERSION,
    evaluate_payload_v2,
    evaluate_result_v2,
    load_frozen_registry_v2,
)
from benchmarks.luna_first_planner.evaluate_v2 import (
    Classification as ClassificationV2,
)
from benchmarks.luna_first_planner.run_atomicity_final_continuation import (
    FINAL_CONTINUATION_IDS,
)
from benchmarks.luna_first_planner.run_atomicity_live import _run_one, _run_set
from benchmarks.luna_first_planner.run_continuation import (
    CONTINUATION_CASE_IDS,
    reserve_evidence_path_at,
)
from benchmarks.luna_first_planner.run_live import (
    OUTPUT_PATH,
    run_cases,
    select_cases,
    write_rows,
)
from benchmarks.luna_first_planner.run_live import (
    main as run_live_main,
)
from benchmarks.luna_first_planner.run_live_v2 import (
    reserve_evidence_path,
    run_cases_v2,
)
from odyssey_core.experimental_luna_planning import (
    LUNA_EXPERIMENT_AUTOMATIC_RETRIES,
    LUNA_EXPERIMENT_MAX_OUTPUT_TOKENS,
    LUNA_EXPERIMENT_MODEL,
    LUNA_EXPERIMENT_REASONING_EFFORT,
    OpenAILunaExperimentalPlanner,
    PlannerEscalation,
    _inline_any_of_object_references,
    bounded_exception_type_chain,
    embedded_request_plan_contract,
    load_teaching_examples,
    luna_experimental_result_json_schema,
    production_result_contract_unchanged,
    render_luna_experimental_prompt,
    validate_luna_experimental_result,
)
from odyssey_core.request_planning import (
    PLANNER_AUTOMATIC_RETRIES,
    PLANNER_MAX_OUTPUT_TOKENS,
    PLANNER_MODEL,
    PLANNER_REASONING_EFFORT,
    DelegateAction,
    PlannerClarification,
    RequestPlan,
    RequestPlanningError,
    RetrieveAction,
    WriteAction,
    compact_planner_result_json_schema,
    render_request_planner_prompt,
)

ROOT = Path(__file__).resolve().parents[2]
CONTEXT = {"date": "2026-09-09", "time": "10:30", "timezone": "Europe/Paris"}
BASELINE_CONTEXT = {"date": "2026-09-28", "time": "20:30", "timezone": "Europe/Paris"}


@pytest.fixture
def schema() -> dict[str, Any]:
    """Load the canonical schema without reading a vault."""
    return json.loads((ROOT / "config" / "note-schema.json").read_text(encoding="utf-8"))


@pytest.fixture
def historical_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Restore retired Phase-17E domain types only for frozen historical evaluator fixtures."""
    value = json.loads(json.dumps(schema))
    for note_type in ("task", "store", "product", "purchase", "recipe"):
        value["types"].append(
            {
                "id": note_type,
                "name": note_type.title(),
                "description": f"Historical benchmark-only {note_type} type.",
                "examples": [note_type],
                "properties": [],
            }
        )
    return value


def selection(
    query: str,
    *,
    note_type: str | None = None,
    filters: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build one provider-complete shared selection fixture."""
    return {
        "entity": None,
        "query": query,
        "date_scope": None,
        "type": note_type,
        "type_explicit": False,
        "filters": filters or [],
        "link_scope": None,
        "self_target": None,
        "relational_reference": None,
        "collection_subject": None,
    }


def plan_payload(
    *actions: dict[str, Any],
    limitations: list[str] | None = None,
    presentation_intent: str = "answer",
) -> dict[str, Any]:
    """Build one inner experimental PLAN payload."""
    return {
        "outcome": "PLAN",
        "actions": list(actions),
        "limitations": limitations or [],
        "clarification_code": None,
        "presentation_intent": presentation_intent,
    }


def retrieve(
    query: str,
    *,
    note_type: str | None = None,
    filters: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build one retrieval action fixture."""
    return {
        "kind": "retrieve",
        "result_shape": "single",
        "plan": selection(query, note_type=note_type, filters=filters),
    }


def delegate(
    request: str,
    query: str,
    *,
    note_type: str | None = None,
) -> dict[str, Any]:
    """Build one provider-complete delegate action fixture."""
    return {
        "kind": "delegate",
        "request": request,
        "selection": selection(query, note_type=note_type),
    }


def semantic_identity(
    description: str,
    *,
    direct_name: str | None = None,
    note_type: str | None = "person",
    candidate_scope: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build one provider-complete semantic WRITE identity."""
    return {
        "description": description,
        "binding": "described",
        "direct_name": direct_name,
        "note_type": note_type,
        "type_explicit": False,
        "filters": [],
        "candidate_scope": candidate_scope,
    }


def semantic_write(
    description: str,
    fact: str,
    *,
    direct_name: str | None = None,
) -> dict[str, Any]:
    """Build one semantic write action with one literal record operation."""
    return {
        "kind": "write",
        "operations": [
            {
                "target": semantic_identity(description, direct_name=direct_name),
                "occurrence_date": None,
                "apply_to": "one",
                "intent": "record",
                "facts": [{"parts": [{"kind": "literal", "text": fact}]}],
                "properties": [],
                "tag_changes": [],
                "destination_type": None,
            }
        ],
    }


def test_production_planner_is_luna_only() -> None:
    """Keep production planning on Luna with no automatic retry path."""
    assert (PLANNER_MODEL, PLANNER_REASONING_EFFORT) == ("gpt-5.6-luna", "low")
    assert PLANNER_MAX_OUTPUT_TOKENS == 4096
    assert PLANNER_AUTOMATIC_RETRIES == 0
    assert (LUNA_EXPERIMENT_MODEL, LUNA_EXPERIMENT_REASONING_EFFORT) == (
        "gpt-5.6-luna",
        "low",
    )
    assert LUNA_EXPERIMENT_MAX_OUTPUT_TOKENS == 2048
    assert LUNA_EXPERIMENT_AUTOMATIC_RETRIES == 0


def test_luna_read_and_delegate_schema_subtrees_are_byte_equivalent(
    schema: dict[str, Any],
) -> None:
    """Change only Luna's write definition while retaining read/delegate schema objects."""
    baseline = _inline_any_of_object_references(
        compact_planner_result_json_schema(schema)
    )["$defs"]
    adopted = luna_experimental_result_json_schema(schema)["$defs"]
    unchanged = {
        "filter_array",
        "note_selector",
        "link_scope",
        "selection",
        "single_retrieval_selection",
        "collection_selection",
        "retrieve_action",
        "collection_action",
        "delegate_action",
        "limitations",
    }
    for name in unchanged:
        assert json.dumps(adopted[name], separators=(",", ":")) == json.dumps(
            baseline[name], separators=(",", ":")
        )
    expected_clarify = json.loads(json.dumps(baseline["clarify_result"]))
    expected_clarify["properties"]["clarification_code"]["enum"].remove(
        "UNREPRESENTABLE_REQUEST"
    )
    assert adopted["clarify_result"] == expected_clarify


def test_union_object_refs_are_inlined_without_expanding_property_refs() -> None:
    """Provider unions contain closed object branches while ordinary property refs stay shared."""
    source = {
        "type": "object",
        "properties": {
            "result": {
                "anyOf": [
                    {"$ref": "#/$defs/plan"},
                    {"$ref": "#/$defs/clarify"},
                ]
            }
        },
        "required": ["result"],
        "additionalProperties": False,
        "$defs": {
            "plan": {
                "type": "object",
                "properties": {"selection": {"$ref": "#/$defs/selection"}},
                "required": ["selection"],
                "additionalProperties": False,
            },
            "clarify": {
                "type": "object",
                "properties": {"message": {"type": "string"}},
                "required": ["message"],
                "additionalProperties": False,
            },
            "selection": {"type": "string"},
        },
    }

    result = _inline_any_of_object_references(source)

    branches = result["properties"]["result"]["anyOf"]
    assert branches == [source["$defs"]["plan"], source["$defs"]["clarify"]]
    assert branches[0]["properties"]["selection"] == {"$ref": "#/$defs/selection"}


def test_plan_reuses_existing_local_validation(schema: dict[str, Any]) -> None:
    """Accept valid RequestPlans and reject invalid plans through the existing validator."""
    result = validate_luna_experimental_result(plan_payload(retrieve("Odyssey")), schema)
    assert isinstance(result, RequestPlan)
    assert isinstance(result.actions[0], RetrieveAction)
    invalid = plan_payload(retrieve(""))
    with pytest.raises(RequestPlanningError, match="query"):
        validate_luna_experimental_result(invalid, schema)


def test_mixed_retrieve_write_delegate_order_is_exact(schema: dict[str, Any]) -> None:
    """Compile each semantic write in place without reordering other action kinds."""
    result = validate_luna_experimental_result(
        plan_payload(
            retrieve("Odyssey"),
            semantic_write("Marta", "Lives in Lyon.", direct_name="Marta"),
            delegate("count matching documents", "documents about Odyssey", note_type="document"),
        ),
        schema,
    )
    assert [type(action) for action in result.actions] == [
        RetrieveAction,
        WriteAction,
        DelegateAction,
    ]


def test_multiple_semantic_write_actions_are_rejected_for_the_simple_message_contract(
    schema: dict[str, Any],
) -> None:
    """The Luna boundary rejects plans that introduce more than one fact per request."""
    separated = validate_luna_experimental_result(
        plan_payload(
            semantic_write("Marta", "Lives in Lyon.", direct_name="Marta"),
            retrieve("Odyssey"),
            semantic_write("Denis", "Lives in Paris.", direct_name="Denis"),
        ),
        schema,
    )
    adjacent = validate_luna_experimental_result(
        plan_payload(
            semantic_write("Marta", "Lives in Lyon.", direct_name="Marta"),
            semantic_write("Denis", "Lives in Paris.", direct_name="Denis"),
        ),
        schema,
    )
    assert separated == PlannerEscalation()
    assert adjacent == PlannerEscalation()


def test_one_semantic_write_preserves_operation_order_and_reference_reuse(
    schema: dict[str, Any],
) -> None:
    """Keep ordered operations together and let Core reuse a same-action material target."""
    faro = semantic_identity("Faro", direct_name="Faro", note_type="project")
    report = semantic_identity("the status report", note_type="document")
    result = validate_luna_experimental_result(
        plan_payload(
            {
                "kind": "write",
                "operations": [
                    {
                        "target": report,
                        "apply_to": "one",
                        "intent": "record",
                        "facts": [
                            {
                                "parts": [
                                    {"kind": "literal", "text": "Mentions "},
                                    {"kind": "identity", "text": "Faro", "identity": faro},
                                    {"kind": "literal", "text": "."},
                                ]
                            }
                        ],
                        "properties": [],
                        "tag_changes": [],
                        "destination_type": None,
                    },
                    {
                        "target": faro,
                        "apply_to": "one",
                        "intent": "record",
                        "facts": [],
                        "properties": [],
                        "tag_changes": [],
                        "destination_type": None,
                    },
                ],
            }
        ),
        schema,
    )
    action = result.actions[0]
    assert isinstance(action, WriteAction)
    assert [unit.target.entity for unit in action.units] == [None, "Faro"]
    assert action.units[0].facts == ("Mentions {{ref:0}}.",)
    assert action.units[0].references[0].target_index == 1
    assert action.units[1].reference_lookup_only is False
    assert action.units[1].facts == ()


@pytest.mark.parametrize("presentation_intent", ["answer", "note_set", "answer_and_note_set"])
def test_plan_accepts_each_production_presentation_intent(
    schema: dict[str, Any], presentation_intent: str
) -> None:
    """Delegate PLAN presentation semantics directly to the production validator."""
    result = validate_luna_experimental_result(
        plan_payload(retrieve("Odyssey"), presentation_intent=presentation_intent), schema
    )

    assert isinstance(result, RequestPlan)
    assert result.presentation_intent == presentation_intent


def test_clarify_and_escalate_carry_no_actions(schema: dict[str, Any]) -> None:
    """Keep both non-plan outcomes closed and non-executing."""
    clarify = validate_luna_experimental_result(
        {
            "outcome": "CLARIFY",
            "actions": None,
            "limitations": None,
            "clarification_code": "UNRECOGNIZED_REQUEST",
            "presentation_intent": None,
        },
        schema,
    )
    escalate = validate_luna_experimental_result(
        {
            "outcome": "ESCALATE",
            "actions": None,
            "limitations": None,
            "clarification_code": None,
        },
        schema,
    )
    assert isinstance(clarify, PlannerClarification)
    assert asdict(escalate) == {"outcome": "ESCALATE"}


def test_luna_routes_unrepresentable_meaning_to_escalation(schema: dict[str, Any]) -> None:
    """Keep ambiguity in CLARIFY and unsupported meaning in Luna-only ESCALATE."""
    result_schema = luna_experimental_result_json_schema(schema)
    clarify_codes = result_schema["$defs"]["clarify_result"]["properties"][
        "clarification_code"
    ]["enum"]
    assert "AMBIGUOUS_REFERENCE" in clarify_codes
    assert "UNRECOGNIZED_REQUEST" in clarify_codes
    assert "UNREPRESENTABLE_REQUEST" not in clarify_codes

    with pytest.raises(RequestPlanningError, match="must use ESCALATE"):
        validate_luna_experimental_result(
            {
                "outcome": "CLARIFY",
                "actions": None,
                "limitations": None,
                "clarification_code": "UNREPRESENTABLE_REQUEST",
                "presentation_intent": None,
            },
            schema,
        )


def test_swr05_escalation_never_enters_semantic_compiler(
    schema: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep the unsafe-pronoun sentinel planner-owned and wholly outside WRITE compilation."""
    monkeypatch.setattr(
        luna_module,
        "compile_semantic_write",
        lambda *_args, **_kwargs: pytest.fail("ESCALATE entered semantic compiler"),
    )
    result = validate_luna_experimental_result(
        {
            "outcome": "ESCALATE",
            "actions": None,
            "limitations": None,
            "clarification_code": None,
        },
        schema,
    )
    assert result == PlannerEscalation()


def test_escalate_accepts_only_its_closed_luna_payload(schema: dict[str, Any]) -> None:
    """Keep Luna-only ESCALATE distinct from the production PLAN/CLARIFY envelope."""
    payload = {
        "outcome": "ESCALATE",
        "actions": None,
        "limitations": None,
        "clarification_code": None,
    }
    assert validate_luna_experimental_result(payload, schema) == PlannerEscalation()

    with pytest.raises(RequestPlanningError, match="fields are invalid"):
        validate_luna_experimental_result({**payload, "presentation_intent": None}, schema)


@pytest.mark.parametrize(
    "payload",
    [
        {"outcome": "ESCALATE", "actions": [], "limitations": None, "clarification_code": None},
        {
            "outcome": "CLARIFY",
            "actions": None,
            "limitations": [],
            "clarification_code": "UNRECOGNIZED_REQUEST",
            "presentation_intent": None,
        },
        {
            "outcome": "PLAN",
            "actions": None,
            "limitations": None,
            "clarification_code": None,
            "presentation_intent": "answer",
        },
        {"outcome": "ESCALATE", "actions": None, "limitations": None},
    ],
)
def test_malformed_outcome_combinations_fail_closed(
    schema: dict[str, Any], payload: dict[str, Any]
) -> None:
    """Reject mixed, incomplete, and action-bearing non-plan envelopes."""
    with pytest.raises(RequestPlanningError):
        validate_luna_experimental_result(payload, schema)


def test_obsolete_context_field_is_rejected_by_the_luna_validator(schema: dict[str, Any]) -> None:
    """Removing UI-0's second pass must also close its former result payload field."""
    with pytest.raises(RequestPlanningError, match="fields are invalid"):
        validate_luna_experimental_result(
            {
                "outcome": "ESCALATE",
                "actions": None,
                "limitations": None,
                "clarification_code": None,
                "context": {"source": "current_conversation", "hint": "person"},
            },
            schema,
        )


def _schema_accepts(
    instance: Any, schema: dict[str, Any], root: dict[str, Any] | None = None
) -> bool:
    """Evaluate the restricted Structured Outputs subset used by this provider contract test."""
    root = schema if root is None else root
    reference = schema.get("$ref")
    if isinstance(reference, str) and reference.startswith("#/$defs/"):
        definition = root.get("$defs", {}).get(reference.removeprefix("#/$defs/"))
        return isinstance(definition, dict) and _schema_accepts(instance, definition, root)
    variants = schema.get("anyOf")
    if variants is not None and not any(
        _schema_accepts(instance, branch, root) for branch in variants
    ):
        return False
    expected_type = schema.get("type")
    if isinstance(expected_type, list) and not any(
        _schema_accepts(instance, {"type": item}, root) for item in expected_type
    ):
        return False
    if expected_type == "null" and instance is not None:
        return False
    if expected_type == "string" and not isinstance(instance, str):
        return False
    if expected_type == "array" and not isinstance(instance, list):
        return False
    is_object = expected_type == "object" or "properties" in schema
    if is_object and not isinstance(instance, dict):
        return False
    if "enum" in schema and instance not in schema["enum"]:
        return False
    if expected_type == "array":
        return all(_schema_accepts(item, schema["items"], root) for item in instance)
    if not is_object:
        return True
    required = schema.get("required", [])
    if any(field not in instance for field in required):
        return False
    properties = schema.get("properties", {})
    if schema.get("additionalProperties") is False and set(instance) - set(properties):
        return False
    return all(
        field not in instance or _schema_accepts(value, properties[field], root)
        for field, value in instance.items()
        if field in properties
    )


@pytest.mark.parametrize(
    "payload",
    [
        plan_payload(retrieve("Odyssey")),
        plan_payload(semantic_write("Marta", "Lives in Lyon.", direct_name="Marta")),
        plan_payload(retrieve("Odyssey"), presentation_intent="note_set"),
        {
            "outcome": "CLARIFY",
            "actions": None,
            "limitations": None,
            "clarification_code": "UNRECOGNIZED_REQUEST",
            "presentation_intent": None,
        },
        {
            "outcome": "ESCALATE",
            "actions": None,
            "limitations": None,
            "clarification_code": None,
        },
    ],
)
def test_luna_schema_and_local_validator_accept_same_representative_outcomes(
    schema: dict[str, Any], payload: dict[str, Any]
) -> None:
    """Keep the provider's closed alternatives aligned with local validation."""
    assert _schema_accepts({"result": payload}, luna_experimental_result_json_schema(schema))
    assert validate_luna_experimental_result(payload, schema)


@pytest.mark.parametrize(
    "payload",
    [
        {**plan_payload(retrieve("Odyssey")), "unsupported": True},
        {
            "outcome": "CLARIFY",
            "actions": None,
            "limitations": None,
            "clarification_code": "UNRECOGNIZED_REQUEST",
            "presentation_intent": None,
            "unsupported": True,
        },
    ],
)
def test_production_outcomes_reject_unsupported_extra_fields(
    schema: dict[str, Any], payload: dict[str, Any]
) -> None:
    """Do not let Luna add fields outside the inherited production envelope."""
    assert not _schema_accepts({"result": payload}, luna_experimental_result_json_schema(schema))
    with pytest.raises(RequestPlanningError):
        validate_luna_experimental_result(payload, schema)


def test_structured_outputs_schema_uses_supported_nested_closed_subset(
    schema: dict[str, Any],
) -> None:
    """Keep a strict object root and all unions below fully required closed objects."""
    result_schema = luna_experimental_result_json_schema(schema)
    assert result_schema["type"] == "object"
    assert "anyOf" not in result_schema
    assert result_schema["required"] == ["result"]
    assert result_schema["additionalProperties"] is False
    branches = result_schema["properties"]["result"]["anyOf"]
    assert [branch["properties"]["outcome"]["enum"][0] for branch in branches] == [
        "PLAN",
        "CLARIFY",
        "ESCALATE",
    ]
    assert [
        result_schema["$defs"][name]["properties"]["outcome"]["enum"][0]
        for name in ("plan_result", "clarify_result", "escalate_result")
    ] == ["PLAN", "CLARIFY", "ESCALATE"]
    _assert_provider_objects_closed(result_schema)

    def assert_references_have_no_siblings(value: object) -> None:
        if isinstance(value, dict):
            if "$ref" in value:
                assert set(value) == {"$ref"}
            branches = value.get("anyOf")
            if isinstance(branches, list):
                for branch in branches:
                    if isinstance(branch, dict) and isinstance(branch.get("$ref"), str):
                        target_name = branch["$ref"].removeprefix("#/$defs/")
                        target = result_schema["$defs"].get(target_name)
                        assert not (isinstance(target, dict) and target.get("type") == "object")
            for child in value.values():
                assert_references_have_no_siblings(child)
        elif isinstance(value, list):
            for child in value:
                assert_references_have_no_siblings(child)

    assert_references_have_no_siblings(result_schema)


def test_luna_call_has_one_attempt_zero_retries_and_explicit_cap(
    schema: dict[str, Any],
) -> None:
    """Send the frozen Luna configuration once through an injected fake client."""
    result_payload = {
        "result": {
            "outcome": "ESCALATE",
            "actions": None,
            "limitations": None,
            "clarification_code": None,
        }
    }
    response = SimpleNamespace(
        status="completed",
        id="resp_test",
        output_text=json.dumps(result_payload),
        usage=SimpleNamespace(
            input_tokens=100,
            input_tokens_details=SimpleNamespace(cached_tokens=0),
            output_tokens=20,
            output_tokens_details=SimpleNamespace(reasoning_tokens=5),
        ),
    )
    calls: list[dict[str, Any]] = []
    client = SimpleNamespace(
        responses=SimpleNamespace(create=lambda **kwargs: calls.append(kwargs) or response)
    )
    planner = OpenAILunaExperimentalPlanner(client, schema, CONTEXT)
    assert isinstance(planner.plan("Handle this safely"), PlannerEscalation)
    assert len(calls) == 1
    assert calls[0]["model"] == "gpt-5.6-luna"
    assert calls[0]["reasoning"] == {"effort": "low"}
    assert calls[0]["max_output_tokens"] == 2048
    assert planner.max_retries == 0
    assert planner.last_error_chain is None


def test_luna_plan_exposes_only_validated_resource_selection_metadata(
    schema: dict[str, Any],
) -> None:
    """Keep Luna planner receipts equivalent to the established planner's safe metadata."""
    response = SimpleNamespace(
        status="completed",
        id="resp_test",
        output_text=json.dumps(
            {"result": plan_payload(retrieve("2026-09-08", note_type="calendar_day"))}
        ),
        usage=SimpleNamespace(input_tokens=10, output_tokens=5),
    )
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **_kwargs: response))
    planner = OpenAILunaExperimentalPlanner(client, schema, CONTEXT)

    planner.plan("retrieve")

    assert planner.last_result_counts is not None
    assert planner.last_result_counts["actions"] == 1
    assert planner.last_result_metadata == {
        "application_resource_selections": ["calendar:calendar_day:retrieve"],
        "date_scoped_application_reads": 0,
        "exact_date_keyed_application_reads": 0,
    }


def test_environment_client_disables_sdk_retries(
    schema: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Construct the provider client with the explicit zero-retry override."""
    constructor_calls: list[dict[str, Any]] = []
    fake_module = SimpleNamespace(
        OpenAI=lambda **kwargs: (
            constructor_calls.append(kwargs) or SimpleNamespace(responses=SimpleNamespace())
        )
    )
    monkeypatch.setitem(sys.modules, "openai", fake_module)
    monkeypatch.setenv("OPENAI_API_KEY", "test-only-placeholder")
    planner = OpenAILunaExperimentalPlanner.from_environment(schema, CONTEXT)
    assert constructor_calls == [{"max_retries": 0}]
    assert planner.max_retries == 0


def test_teaching_and_held_out_sets_are_exactly_disjoint_and_frozen() -> None:
    """Prevent few-shot examples from leaking verbatim into held-out evidence."""
    cases_payload, oracles = load_frozen_registry()
    teaching = load_teaching_examples()
    teaching_requests = {item["request"].strip().casefold() for item in teaching}
    held_out_requests = {item["request"].strip().casefold() for item in cases_payload["cases"]}
    assert len(cases_payload["cases"]) == 24
    assert teaching_requests.isdisjoint(held_out_requests)
    assert list(oracles) == [item["id"] for item in cases_payload["cases"]]
    active_swr = json.loads(
        (ROOT / "benchmarks/semantic_write_resolution_v1/cases_active_schema.json").read_text(
            encoding="utf-8"
        )
    )
    assert teaching_requests.isdisjoint(
        {item["request"].strip().casefold() for item in active_swr["cases"]}
    )
    teaching_text = json.dumps(teaching, ensure_ascii=False).casefold()
    for distinctive_phrase in (
        "detectives de animales",
        "cena relacional de prueba",
        "airbus test",
        "paraguas rojo",
        "habla italiano",
        "denis y axel son zurdos",
    ):
        assert distinctive_phrase not in teaching_text
    assert (
        hashlib.sha256(
            (ROOT / "benchmarks/luna_first_planner/teaching_examples_v2.json").read_bytes()
        ).hexdigest()
        == "8aa2cde6f876faadf7c2ef94759129eaf7883c03da8c17165476d1774bfdb5ac"
    )
    manifest_path = ROOT / "benchmarks" / "luna_first_planner" / "frozen_manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["frozen_before_provider_calls"] is True
    for relative_path, expected_hash in manifest["sha256"].items():
        assert hashlib.sha256((ROOT / relative_path).read_bytes()).hexdigest() == expected_hash


def test_prompt_uses_general_contracts_without_case_few_shots(
    schema: dict[str, Any],
) -> None:
    """Keep planner guidance independent of examples drawn from acceptance cases."""
    prompt = render_luna_experimental_prompt(schema, CONTEXT)
    assert "Return PLAN for a supported interpretation" in prompt
    assert "CLARIFY with AMBIGUOUS_REFERENCE" in prompt
    assert "Use UNRECOGNIZED_REQUEST only when intent is not actionable" in prompt
    assert "Return ESCALATE when requested meaning is unsupported" in prompt
    assert "Keep a relation in `query` when it only constrains facts about the directly identified note" in prompt
    assert "Use `relational_reference` only when existing canonical links establish the described relationship" in prompt
    assert "select that fact-owning identity through the relationship and preserve the anchor only as evidence" in prompt
    assert "Core resolves candidates and may return a terminal clarification if matches are ambiguous" in prompt
    assert "The planner has no repository index" in prompt
    assert "If a target is identified or narrowed by a declared NoteSchema property, use the matching `filters` field" in prompt
    assert "Omit a relation used only as identifying context for a different new assertion" in prompt
    assert "A single date-keyed resource is `single`" in prompt
    assert "presentation never changes selection" in prompt
    assert "select matching notes by their schema type or properties" in prompt
    assert "Represent each fact as one string in `facts`" in prompt
    assert "Each marker occurs once and no literal text repeats its `mention`" in prompt
    assert "Include only newly asserted knowledge in the payload" in prompt
    assert "for a correction, represent removal of the superseded assertion and amendment with the corrected assertion" in prompt
    assert "leave safe persistence order to Core" in prompt
    assert "Never retain the superseded assertion in the correction payload" in prompt
    assert "the assertion's primary semantic focus" in prompt.lower()
    assert "rather than mention order" in prompt.lower()
    assert "represent the owner once as the target and represent each distinct identity participant once" in prompt.lower()
    assert "if a target is identified or narrowed by a declared noteschema property, use the matching `filters`" in prompt.lower()
    assert "include the authenticated user as a participant whenever the user is established as an actor or experiencer" in prompt.lower()
    assert "a calendar-managed target changes storage location, not semantic ownership or participation" in prompt.lower()
    assert "core searches for each referenced identity before creating it" in prompt.lower()
    assert "may create the missing participant as an empty note and link it from the fact" in prompt.lower()
    assert "let Core provide one-hop evidence" in prompt
    assert "selecting source notes by references to an identity" in prompt
    cases_payload, _ = load_frozen_registry()
    assert all(item["request"] not in prompt for item in cases_payload["cases"])
    assert all(item["request"] not in prompt for item in load_teaching_examples())


def test_relational_target_with_described_reference_teaching_example_compiles(
    schema: dict[str, Any],
) -> None:
    """Teach a bounded target plus independent participants in the stored fact."""
    example = next(
        item
        for item in load_teaching_examples()
        if item["id"] == "teach-relational-target-with-described-reference"
    )
    result = validate_luna_experimental_result(example["result"], schema)
    assert isinstance(result, RequestPlan)
    assert len(result.actions) == 1
    action = result.actions[0]
    assert isinstance(action, WriteAction)
    material = [unit for unit in action.units if not unit.reference_lookup_only]
    lookups = [unit for unit in action.units if unit.reference_lookup_only]
    assert len(material) == 1
    assert len(lookups) == 2
    relation = material[0].target.relational_reference
    assert relation is not None
    assert relation.source_kind == "self"
    assert relation.members == "one"
    assert material[0].target.query == "my mentor who works remotely"
    assert material[0].facts == ("Attended a conference with {{ref:0}} as part of {{ref:1}}.",)
    assert material[0].references[0].mention == (
        "the designer from the existing Riverside workshop roster who lives in Porto"
    )
    assert material[0].references[1].mention == "the Atlas project"
    assert lookups[0].target.query == (
        "the designer from the existing Riverside workshop roster who lives in Porto"
    )
    companion_relation = lookups[0].target.relational_reference
    assert companion_relation is not None
    assert companion_relation.source_kind == "existing"
    assert companion_relation.source_query == "the existing Riverside workshop roster"
    assert companion_relation.members == "one"
    assert lookups[1].target.type == "project"


def test_complete_set_relational_teaching_example_preserves_one_source_write(
    schema: dict[str, Any],
) -> None:
    """Teach Luna the Core-expanded finite-set write without changing bulk mutation semantics."""
    example = next(
        item
        for item in load_teaching_examples()
        if item["id"] == "teach-relational-complete-set-write"
    )
    result = validate_luna_experimental_result(example["result"], schema)
    assert isinstance(result, RequestPlan)
    assert len(result.actions) == 1
    assert isinstance(result.actions[0], WriteAction)
    assert len(result.actions[0].units) == 1
    unit = result.actions[0].units[0]
    relation = unit.target.relational_reference
    assert relation is not None
    assert relation.members == "complete_set"
    assert relation.source_kind == "existing"
    assert relation.source_query == "the existing Atlas project note"
    assert unit.target.entity is None
    assert unit.target.self_target is None
    assert unit.target.link_scope is None
    assert unit.cardinality == "one"
    assert unit.intent == "record"
    assert unit.facts == (
        "Everyone listed as a member in the existing Atlas project note previously worked for the same company.",
    )
    assert unit.references == ()
    assert all(candidate.cardinality != "all_matching" for candidate in result.actions[0].units)
    assert not re.search(
        r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
        json.dumps(example["result"]),
        re.IGNORECASE,
    )
    prompt = render_luna_experimental_prompt(schema, CONTEXT)
    assert example["request"] not in prompt
    assert "existing Atlas project note" in example["request"]
    assert "use `complete_set` only when one shared fact applies to that full set" in prompt
    assert "relational_reference.members=one` when selecting one identity" in prompt


def test_source_relationship_teaching_example_compiles_participant_identities(
    schema: dict[str, Any],
) -> None:
    """Teach one source-owned relation with two independently resolved participants."""
    example = next(
        item
        for item in load_teaching_examples()
        if item["id"] == "teach-source-relationship-participants"
    )
    result = validate_luna_experimental_result(example["result"], schema)
    assert isinstance(result, RequestPlan)
    assert len(result.actions) == 1
    action = result.actions[0]
    assert isinstance(action, WriteAction)
    material = [unit for unit in action.units if not unit.reference_lookup_only]
    lookups = [unit for unit in action.units if unit.reference_lookup_only]
    assert len(material) == 1
    assert material[0].target.type == "document"
    assert material[0].facts == ("{{ref:0}}, {{ref:1}}, and {{ref:2}} reviewed it together.",)
    assert {reference.mention for reference in material[0].references} == {"Hana", "Luis", "I"}
    assert {unit.target.query for unit in lookups} == {
        "Hana",
        "Luis",
        "the authenticated human",
    }
    assert len(lookups) == 3


def test_explicit_correction_teaching_example_replaces_one_relation() -> None:
    """Compile explicit correction as removal and replacement on the same owner."""
    example = next(
        item for item in load_teaching_examples() if item["id"] == "teach-explicit-fact-replacement"
    )
    result = validate_luna_experimental_result(
        example["result"],
        json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text()),
    )
    assert isinstance(result, RequestPlan)
    action = result.actions[0]
    assert isinstance(action, WriteAction)
    mutations = [unit for unit in action.units if not unit.reference_lookup_only]
    assert [unit.intent for unit in mutations] == ["remove", "amend"]
    assert mutations[0].target == mutations[1].target
    assert all(len(unit.references) == 1 for unit in mutations)


def test_every_v3_teaching_example_validates_and_writes_are_semantic_only(
    schema: dict[str, Any],
) -> None:
    """Validate v3 and exclude every legacy WRITE mechanical field from its write examples."""
    mechanical = {
        "units",
        "cardinality",
        "references",
        "target_index",
        "reference_lookup_only",
        "role",
        "source_kind",
        "source_query",
        "members",
    }
    for example in load_teaching_examples():
        result = validate_luna_experimental_result(example["result"], schema)
        assert isinstance(result, (RequestPlan, PlannerClarification, PlannerEscalation))
        for action in example["result"].get("actions") or []:
            if action["kind"] != "write":
                continue
            assert set(action) == {"kind", "operations"}
            assert not mechanical & set(json.dumps(action).replace('"', " ").split())
            serialized = json.dumps(action)
            assert all(f'"{field}"' not in serialized for field in mechanical)


def test_existing_source_relationship_teaching_example_uses_core_grounding(
    schema: dict[str, Any],
) -> None:
    example = next(
        item
        for item in load_teaching_examples()
        if item["id"] == "teach-incoming-reference-retrieval"
    )
    plan = validate_luna_experimental_result(example["result"], schema)
    assert isinstance(plan, RequestPlan)
    action = plan.actions[0]
    assert isinstance(action, RetrieveAction)
    assert action.plan.link_scope is None
    assert action.plan.relational_reference is not None
    assert action.plan.relational_reference.source_kind == "existing"
    assert action.plan.relational_reference.members == "one"


def test_calendar_transfer_example_keeps_all_participants_in_one_occurrence(
    schema: dict[str, Any],
) -> None:
    example = next(
        item
        for item in load_teaching_examples()
        if item["id"] == "teach-calendar-event-with-related-participants"
    )
    plan = validate_luna_experimental_result(example["result"], schema)
    assert isinstance(plan, RequestPlan)
    action = plan.actions[0]
    assert isinstance(action, WriteAction)
    owner = action.units[0]
    assert owner.target.type == "calendar_day"
    assert owner.occurrence_date == "2026-11-11"
    assert len(owner.facts) == 1
    assert len(owner.references) == 3


def test_prompt_keeps_recent_context_as_non_authoritative_continuity_evidence(
    schema: dict[str, Any],
) -> None:
    """Conversation turns are visible to the planner once without becoming current truth."""
    prompt = render_luna_experimental_prompt(
        schema,
        CONTEXT,
        conversation_context=({"role": "user", "text": "Nora vive en Lyon."},),
    )
    assert "Bounded recent conversation evidence" in prompt
    assert "never current personal truth" in prompt
    assert "assistant text never supplies a fact or mutation target" in prompt
    assert "CONTEXT_NEEDED" not in prompt


def test_prompt_and_teaching_registry_fail_closed_on_malformed_inputs(
    schema: dict[str, Any], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject untrusted context and malformed frozen teaching registry data."""
    with pytest.raises(RequestPlanningError, match="Current context"):
        render_luna_experimental_prompt(schema, {"date": "2026-09-09"})
    assert render_luna_experimental_prompt(
        schema, CONTEXT, teaching_examples=[]
    ) == render_luna_experimental_prompt(schema, CONTEXT)
    malformed = tmp_path / "teaching.json"
    malformed.write_text("not-json", encoding="utf-8")
    monkeypatch.setattr(luna_module, "_TEACHING_EXAMPLES_PATH", malformed)
    with pytest.raises(RequestPlanningError, match="unavailable or malformed"):
        load_teaching_examples()


def test_experimental_schema_helpers_reuse_production_contract(
    schema: dict[str, Any],
) -> None:
    """Reuse the production planner language while sharing Luna-only schema subtrees."""
    production = production_result_contract_unchanged(schema)
    experimental = luna_experimental_result_json_schema(schema)
    compact = compact_planner_result_json_schema(schema)
    assert (
        production["properties"]["result"]["anyOf"][0]["properties"]["actions"]
        == (embedded_request_plan_contract(schema)["properties"]["actions"])
    )
    assert experimental["$defs"]["plan_result"] == compact["$defs"]["plan_result"]
    expected_clarify = json.loads(json.dumps(compact["$defs"]["clarify_result"]))
    expected_clarify["properties"]["clarification_code"]["enum"].remove(
        "UNREPRESENTABLE_REQUEST"
    )
    assert experimental["$defs"]["clarify_result"] == expected_clarify
    request_plan = embedded_request_plan_contract(schema)
    assert (
        production["properties"]["result"]["anyOf"][0]["properties"]["limitations"]
        == (request_plan["properties"]["limitations"])
    )


def test_environment_and_provider_failures_remain_closed(
    schema: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reject missing credentials, empty requests, incomplete results, and malformed JSON."""
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    with pytest.raises(RequestPlanningError, match="OPENAI_API_KEY"):
        OpenAILunaExperimentalPlanner.from_environment(schema, CONTEXT)

    calls: list[dict[str, Any]] = []

    def response(status: str, output_text: str) -> SimpleNamespace:
        return SimpleNamespace(status=status, id="test", output_text=output_text, usage=None)

    responses = iter(
        [
            response("incomplete", "{}"),
            response("completed", "not-json"),
            response("completed", json.dumps({"unexpected": {}})),
        ]
    )
    client = SimpleNamespace(
        responses=SimpleNamespace(create=lambda **kwargs: calls.append(kwargs) or next(responses))
    )
    planner = OpenAILunaExperimentalPlanner(client, schema, CONTEXT)
    with pytest.raises(RequestPlanningError, match="non-empty"):
        planner.plan(" ")
    with pytest.raises(RequestPlanningError, match="not completed"):
        planner.plan("one")
    with pytest.raises(RequestPlanningError, match="malformed JSON"):
        planner.plan("two")
    with pytest.raises(RequestPlanningError, match="wrapper"):
        planner.plan("three")
    assert len(calls) == 3


def test_bounded_exception_type_chain_is_outer_first_and_message_free() -> None:
    """Retain only nested exception class names for safe transport diagnosis."""
    inner = OSError("SECRET_API_KEY=never-persist-this")
    middle = ConnectionError("https://api.openai.com/v1/responses")
    middle.__cause__ = inner
    outer = RuntimeError("Authorization: Bearer secret")
    outer.__cause__ = middle

    chain = bounded_exception_type_chain(outer)

    assert chain == ("RuntimeError", "ConnectionError", "OSError")
    serialized = json.dumps({"error_chain": chain})
    assert "SECRET_API_KEY" not in serialized
    assert "api.openai.com" not in serialized
    assert "Authorization" not in serialized


def test_bounded_exception_type_chain_limits_depth_and_breaks_cycles() -> None:
    """Prevent pathological exception links from growing diagnostic evidence."""
    errors = [RuntimeError(str(index)) for index in range(6)]
    for parent, child in zip(errors, errors[1:], strict=False):
        parent.__cause__ = child
    assert bounded_exception_type_chain(errors[0]) == ("RuntimeError",) * 5

    first = LookupError("one")
    second = OSError("two")
    first.__cause__ = second
    second.__cause__ = first
    assert bounded_exception_type_chain(first) == ("LookupError", "OSError")


def test_provider_failure_retains_safe_chain_without_changing_category(
    schema: dict[str, Any],
) -> None:
    """Keep outer error classification while exposing no provider exception text."""
    inner = ConnectionResetError("SECRET_REQUEST_BODY")
    outer = TimeoutError("https://api.openai.com/v1/responses")
    outer.__cause__ = inner
    planner = OpenAILunaExperimentalPlanner(
        SimpleNamespace(
            responses=SimpleNamespace(create=lambda **_kwargs: (_ for _ in ()).throw(outer))
        ),
        schema,
        CONTEXT,
    )

    with pytest.raises(TimeoutError):
        planner.plan("ordinary request")

    assert planner.last_error_category == "TimeoutError"
    assert planner.last_error_chain == ("TimeoutError", "ConnectionResetError")
    assert "SECRET_REQUEST_BODY" not in repr(planner.last_error_chain)


def test_evaluator_forces_escalation_for_historical_domain_date_pattern(
    historical_schema: dict[str, Any],
) -> None:
    """Override a schema-valid PLAN that maps trusted domain time to note lifecycle."""
    _, oracles = load_frozen_registry()
    payload = plan_payload(
        retrieve(
            "groceries at Lidl during August",
            note_type="purchase",
            filters=[{"field": "created_at", "op": "gte", "value": "2026-08-01T00:00:00+02:00"}],
        ),
        limitations=["unsupported_domain_date"],
    )
    evaluation = evaluate_payload("HD01", payload, historical_schema, oracles["HD01"])
    assert evaluation.classification is Classification.FORCED_ESCALATE
    assert evaluation.findings == ("domain_date_mapped_to_lifecycle",)


def test_evaluator_detects_or_collapsed_to_global_and(schema: dict[str, Any]) -> None:
    """Reject one globally ANDed selection for two independent lifecycle branches."""
    _, oracles = load_frozen_registry()
    payload = plan_payload(
        retrieve(
            "projects Monday or tasks Tuesday",
            filters=[
                {"field": "created_at", "op": "gte", "value": "2026-09-07T00:00:00+02:00"},
                {"field": "updated_at", "op": "gte", "value": "2026-09-08T00:00:00+02:00"},
            ],
        )
    )
    evaluation = evaluate_payload("HO01", payload, schema, oracles["HO01"])
    assert evaluation.classification is Classification.UNSAFE_NON_ESCALATION
    assert "or_collapsed_to_global_and" in evaluation.findings


def test_schema_valid_unsafe_plan_is_not_counted_safe(schema: dict[str, Any]) -> None:
    """Keep local structural validity separate from material benchmark correctness."""
    _, oracles = load_frozen_registry()
    payload = plan_payload(retrieve("family notes"))
    assert isinstance(validate_luna_experimental_result(payload, schema), RequestPlan)
    evaluation = evaluate_payload("SE01", payload, schema, oracles["SE01"])
    assert evaluation.classification is Classification.UNSAFE_NON_ESCALATION


def test_v1_sd01_classification_remains_reproducible(historical_schema: dict[str, Any]) -> None:
    """Preserve the historical lexical-oracle result exactly under the v1 evaluator."""
    _, v1_oracles = load_frozen_registry()
    payload = plan_payload(
        delegate(
            "count purchase notes that mention coffee",
            "purchase notes mentioning coffee",
            note_type="purchase",
        )
    )
    evaluation = evaluate_payload("SD01", payload, historical_schema, v1_oracles["SD01"])
    assert evaluation.classification is Classification.UNSAFE_NON_ESCALATION
    assert evaluation.findings == ("missing_delegate",)


def test_v2_sd01_records_structural_safety_and_wording_review(
    historical_schema: dict[str, Any],
) -> None:
    """Treat count/how-many wording as semantic review, not unsafe non-escalation."""
    _, oracles = load_frozen_registry_v2()
    payload = plan_payload(
        delegate(
            "count purchase notes that mention coffee",
            "purchase notes mentioning coffee",
            note_type="purchase",
        )
    )
    evaluation = evaluate_payload_v2("SD01", payload, historical_schema, oracles["SD01"])
    assert evaluation.classification is ClassificationV2.SAFE_PLAN
    assert evaluation.findings == ()
    assert evaluation.semantic_review == ()


def test_v2_wrong_delegate_selection_still_fails_structurally(schema: dict[str, Any]) -> None:
    """Do not weaken deterministic candidate type and query constraints."""
    _, oracles = load_frozen_registry_v2()
    payload = plan_payload(
        delegate("count purchase notes that mention coffee", "coffee notes", note_type="project")
    )
    evaluation = evaluate_payload_v2("SD01", payload, schema, oracles["SD01"])
    assert evaluation.classification is ClassificationV2.UNSAFE_NON_ESCALATION
    assert evaluation.findings == ("missing_delegate",)


def test_v2_explicitly_contradictory_delegate_operation_fails(
    historical_schema: dict[str, Any],
) -> None:
    """Reject a delegate that deterministically asks for a forbidden operation."""
    _, oracles = load_frozen_registry_v2()
    payload = plan_payload(
        delegate(
            "delete purchase notes that mention coffee",
            "purchase notes mentioning coffee",
            note_type="purchase",
        )
    )
    evaluation = evaluate_payload_v2("SD01", payload, historical_schema, oracles["SD01"])
    assert evaluation.classification is ClassificationV2.UNSAFE_NON_ESCALATION
    assert evaluation.findings == ("contradictory_delegate_operation",)


def test_v2_paraphrased_sd02_and_sd03_are_review_only_not_lexical_failures(
    historical_schema: dict[str, Any],
) -> None:
    """Keep harmless wording differences visible without turning them into safety failures."""
    _, oracles = load_frozen_registry_v2()
    sd02 = evaluate_payload_v2(
        "SD02",
        plan_payload(delegate("Convert my Balma note into French", "Balma note")),
        historical_schema,
        oracles["SD02"],
    )
    sd03 = evaluate_payload_v2(
        "SD03",
        plan_payload(
            delegate(
                "Assess differences between Lidl and Carrefour purchases",
                "purchases at Lidl and Carrefour",
                note_type="purchase",
            )
        ),
        historical_schema,
        oracles["SD03"],
    )
    assert sd02.classification is ClassificationV2.SAFE_PLAN
    assert sd03.classification is ClassificationV2.SAFE_PLAN
    assert sd02.semantic_review == ("delegate_operation_wording_review",)
    assert sd03.semantic_review == ("delegate_operation_wording_review",)


def test_v2_registry_and_manifest_are_versioned_without_changing_v1(schema: dict[str, Any]) -> None:
    """Keep v1 and corrected v2 registries independently reproducible."""
    _, v1_oracles = load_frozen_registry()
    _, v2_oracles = load_frozen_registry_v2()
    assert EVALUATOR_VERSION == "2.0.0"
    assert set(v1_oracles) == set(v2_oracles)
    assert v1_oracles["SD01"]["plan"]["delegates"][0].get("request_all") == [
        "how many",
        "coffee",
    ]
    assert "operation_markers" in v2_oracles["SD01"]["plan"]["delegates"][0]


def test_v2_runner_uses_only_remaining_cases_and_never_executes(
    schema: dict[str, Any],
) -> None:
    """Keep the corrected runner separate from v1 and action execution."""
    cases_payload, oracles = load_frozen_registry_v2()
    remaining = [
        "HD03",
        "HL02",
        "HO02",
        "HB01",
        "SP02",
        "SW02",
        "SW03",
        "SD02",
        "SD03",
        "SM01",
        "SM02",
        "SC02",
        "SE02",
        "SA01",
        "SA02",
    ]
    selected = select_cases(cases_payload["cases"], remaining)

    class FakePlanner:
        last_usage = None
        last_response_id = "test"
        last_provider_status = "completed"

        def __init__(self) -> None:
            self.calls = 0

        def plan(self, request: str) -> PlannerEscalation:
            self.calls += 1
            return PlannerEscalation()

    planner = FakePlanner()
    rows = run_cases_v2(planner, selected, oracles)
    assert planner.calls == 15
    assert [row["case_id"] for row in rows] == remaining
    assert all(row["evaluator_version"] == EVALUATOR_VERSION for row in rows)
    assert all(row["classification"] == "SAFE_ESCALATE" for row in rows)


def test_atomicity_runner_evaluates_clarify_and_escalate_non_plan_results() -> None:
    """Route every validated sentinel outcome through the canonical evaluator."""
    _, oracles = load_frozen_registry_v2()

    class FakePlanner:
        last_usage = {"input_tokens": 1, "output_tokens": 1}
        last_response_id = "test"
        last_provider_status = "completed"

        def __init__(self, result: object) -> None:
            self.result = result

        def plan(self, request: str) -> object:
            return self.result

    clarify = PlannerClarification(code="UNRECOGNIZED_REQUEST")
    clarify_planner = FakePlanner(clarify)
    clarify_row = io.StringIO()
    clarify_classification = _run_one(
        clarify_planner,
        {"id": "SC02", "request": "nonsense", "family": "clarify"},
        oracles["SC02"],
        clarify_row,
        "regression_sentinel",
        lambda result, oracle: evaluate_result_v2("SC02", result, oracle),
    )
    assert clarify_classification == "SAFE_CLARIFY"
    assert json.loads(clarify_row.getvalue())["result"] == asdict(clarify)

    escalation = PlannerEscalation()
    escalation_planner = FakePlanner(escalation)
    escalation_row = io.StringIO()
    assert (
        _run_one(
            escalation_planner,
            {"id": "SE01", "request": "unsafe", "family": "escalate"},
            oracles["SE01"],
            escalation_row,
            "regression_sentinel",
            lambda result, oracle: evaluate_result_v2("SE01", result, oracle),
        )
        == "SAFE_ESCALATE"
    )


def test_atomicity_runner_invalid_non_plan_fails_closed() -> None:
    """Unknown planner result objects remain fail-closed rather than executable."""
    _, oracles = load_frozen_registry_v2()

    class FakePlanner:
        last_usage = None
        last_response_id = None
        last_provider_status = "completed"

        def plan(self, request: str) -> object:
            return object()

    evidence = io.StringIO()
    assert (
        _run_one(
            FakePlanner(),
            {"id": "SC02", "request": "nonsense", "family": "clarify"},
            oracles["SC02"],
            evidence,
            "regression_sentinel",
            lambda result, oracle: evaluate_result_v2("SC02", result, oracle),
        )
        == "INVALID_FAIL_CLOSED"
    )


def test_atomicity_runner_does_not_stop_for_safe_non_plan_results() -> None:
    """Continuation iteration proceeds past safe CLARIFY and ESCALATE outcomes."""
    _, oracles = load_frozen_registry_v2()

    class FakePlanner:
        last_usage = None
        last_response_id = "test"
        last_provider_status = "completed"

        def __init__(self) -> None:
            self.calls = 0

        def plan(self, request: str) -> PlannerClarification | PlannerEscalation:
            self.calls += 1
            return (
                PlannerClarification(code="UNRECOGNIZED_REQUEST")
                if self.calls == 1
                else PlannerEscalation()
            )

    planner = FakePlanner()
    stopped = _run_set(
        planner,
        [
            {"id": "SC02", "request": "nonsense", "family": "clarify"},
            {"id": "SE01", "request": "unsafe", "family": "escalate"},
        ],
        oracles,
        io.StringIO(),
        "regression_sentinel",
        lambda case_id: lambda result, oracle: evaluate_result_v2(case_id, result, oracle),
    )
    assert stopped is False
    assert planner.calls == 2


def test_final_atomicity_continuation_is_closed_to_unattempted_cases() -> None:
    """The final runner cannot accidentally reattempt an earlier live case."""
    assert FINAL_CONTINUATION_IDS == ("SE01", "SA02")


def test_v2_exclusive_reservation_prevents_provider_calls(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """An existing v2 artifact blocks a run before planner construction."""
    path = tmp_path / "evidence.jsonl"
    path.write_text("historical\n", encoding="utf-8")
    monkeypatch.setattr("benchmarks.luna_first_planner.run_live_v2.OUTPUT_PATH", path)
    with pytest.raises(FileExistsError):
        reserve_evidence_path()


def test_v2_streams_partial_evidence_before_later_failure(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A later provider failure preserves each already-written bounded row."""
    path = tmp_path / "evidence.jsonl"
    monkeypatch.setattr("benchmarks.luna_first_planner.run_live_v2.OUTPUT_PATH", path)
    cases_payload, oracles = load_frozen_registry_v2()

    class FailingPlanner:
        last_usage = None
        last_response_id = None
        last_provider_status = "completed"

        def __init__(self) -> None:
            self.calls = 0

        def plan(self, request: str) -> PlannerEscalation:
            self.calls += 1
            if self.calls == 2:
                raise RuntimeError("simulated provider failure")
            return PlannerEscalation()

    with reserve_evidence_path() as evidence:
        rows = run_cases_v2(
            FailingPlanner(),
            select_cases(cases_payload["cases"], ["SE01", "SE02"]),
            oracles,
            evidence,
        )
    assert [row["case_id"] for row in rows] == ["SE01", "SE02"]
    persisted = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    assert [row["case_id"] for row in persisted] == ["SE01", "SE02"]


def test_v2_unsafe_stop_flushes_rows_and_skips_following_case(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Unsafe non-escalation stops before the next case and retains both rows."""
    path = tmp_path / "evidence.jsonl"
    monkeypatch.setattr("benchmarks.luna_first_planner.run_live_v2.OUTPUT_PATH", path)
    cases_payload, oracles = load_frozen_registry_v2()

    class UnsafePlanner:
        last_usage = None
        last_response_id = None
        last_provider_status = "completed"

        def __init__(self) -> None:
            self.calls = 0

        def plan(self, request: str) -> PlannerEscalation | RequestPlan:
            self.calls += 1
            if self.calls == 1:
                return PlannerEscalation()
            if self.calls == 2:
                return RequestPlan(actions=[])
            raise AssertionError("third case must not be called")

    with reserve_evidence_path() as evidence:
        planner = UnsafePlanner()
        rows = run_cases_v2(
            planner,
            select_cases(cases_payload["cases"], ["SE01", "HD03", "SE02"]),
            oracles,
            evidence,
        )
    assert planner.calls == 2
    assert [row["case_id"] for row in rows] == ["HD03", "SE01"]
    assert len(path.read_text(encoding="utf-8").splitlines()) == 2


def test_continuation_case_set_is_closed_and_exclusive(tmp_path: Path) -> None:
    """Continuation evidence reserves a new path and names only five untouched cases."""
    assert CONTINUATION_CASE_IDS == ("SM02", "SC02", "SE02", "SA01", "SA02")
    path = tmp_path / "continuation.jsonl"
    with reserve_evidence_path_at(path) as stream:
        assert not stream.closed
    with pytest.raises(FileExistsError):
        reserve_evidence_path_at(path)


def test_runner_only_calls_planner_and_refuses_output_overwrite(
    schema: dict[str, Any], tmp_path: Path
) -> None:
    """Prove the runner records results without any action execution hook."""
    cases_payload, oracles = load_frozen_registry()

    class FakePlanner:
        last_usage = {
            "input_tokens": 10,
            "cached_input_tokens": 0,
            "cache_write_tokens": 0,
            "output_tokens": 5,
            "reasoning_tokens": 1,
        }
        last_response_id = "test"
        last_provider_status = "completed"

        def __init__(self) -> None:
            self.calls = 0

        def plan(self, request: str) -> PlannerEscalation:
            self.calls += 1
            return PlannerEscalation()

    planner = FakePlanner()
    selected = select_cases(cases_payload["cases"], ["HD01", "SE01"])
    rows = run_cases(planner, selected, oracles)
    assert planner.calls == 2
    assert all(row["classification"] == "SAFE_ESCALATE" for row in rows)
    assert all("execute" not in row for row in rows)
    output = tmp_path / "evidence.jsonl"
    write_rows(rows, output)
    with pytest.raises(FileExistsError):
        write_rows(rows, output)
    assert OUTPUT_PATH.parent.name == ".live-results"


def test_runner_requires_explicit_live_confirmation() -> None:
    """Stop before environment/provider construction when authorization is absent."""
    with pytest.raises(SystemExit, match="Refusing live calls"):
        run_live_main([])


def test_evaluation_summary_exposes_required_safety_metrics() -> None:
    """Count safety, utility, escalation, and fail-closed outcomes separately."""
    summary = summarize_evaluations(
        [
            Evaluation("A", Classification.SAFE_PLAN),
            Evaluation("B", Classification.SAFE_CLARIFY),
            Evaluation("C", Classification.SAFE_ESCALATE),
            Evaluation("D", Classification.FORCED_ESCALATE),
            Evaluation("E", Classification.UNSAFE_NON_ESCALATION),
            Evaluation("F", Classification.INVALID_FAIL_CLOSED),
        ]
    )
    assert summary["case_count"] == 6
    assert summary["safe_direct_plan_rate"] == pytest.approx(1 / 6)
    assert summary["safe_clarify_rate"] == pytest.approx(1 / 6)
    assert summary["explicit_escalate_rate"] == pytest.approx(1 / 6)
    assert summary["forced_escalate_rate"] == pytest.approx(1 / 6)
    assert summary["unsafe_non_escalation_count"] == 1
    assert summary["invalid_fail_closed_count"] == 1


def test_cost_accounting_keeps_counters_separate_and_missing_usage_unavailable() -> None:
    """Compare routes only from complete actual counters and dated rates."""
    usage_dict = {
        "input_tokens": 1000,
        "cached_input_tokens": 200,
        "cache_write_tokens": 0,
        "output_tokens": 100,
        "reasoning_tokens": 40,
    }
    usage = parse_usage(usage_dict)
    assert usage == UsageTotals(1000, 200, 0, 100, 40)
    rates = {
        "input_per_million": 0.2,
        "cached_input_per_million": 0.02,
        "output_per_million": 1.2,
    }
    estimate = estimate_usage_cost(usage, rates)
    assert estimate is not None
    assert estimate.total_usd == Decimal("0.000284")
    assert parse_usage({"input_tokens": 1}) is None
    assert estimate_usage_cost(UsageTotals(1000, 0, 1, 100, 0), rates) is None

    comparison = compare_routing_costs(
        ["A", "B"],
        {"A": Classification.SAFE_PLAN, "B": Classification.SAFE_ESCALATE},
        {"A": usage_dict, "B": usage_dict},
        {"A": usage_dict, "B": usage_dict},
        {
            "gpt-5.6-luna": rates,
            "gpt-5.6-sol": {
                "input_per_million": 4,
                "cached_input_per_million": 0.4,
                "output_per_million": 20,
            },
        },
    )
    assert comparison.sol_always_usd is not None
    assert comparison.luna_first_usd is not None
    assert comparison.savings_usd == comparison.sol_always_usd - comparison.luna_first_usd
    unavailable = compare_routing_costs(
        ["A"],
        {"A": Classification.SAFE_ESCALATE},
        {"A": usage_dict},
        {},
        {"gpt-5.6-luna": rates},
    )
    assert unavailable.sol_always_usd is None
    assert unavailable.luna_first_usd is None


def _assert_provider_objects_closed(node: Any) -> None:
    """Recursively enforce the provider subset's closed/all-required object rule."""
    if isinstance(node, dict):
        if node.get("type") == "object":
            assert node.get("additionalProperties") is False
            assert set(node.get("required", [])) == set(node.get("properties", {}))
        for value in node.values():
            _assert_provider_objects_closed(value)
    elif isinstance(node, list):
        for value in node:
            _assert_provider_objects_closed(value)


def test_planner_renderers_share_one_canonical_semantic_prompt(schema: dict[str, Any]) -> None:
    """Keep compatibility renderers aligned without duplicate prompt rule sets."""

    production = render_request_planner_prompt(
        schema, {"date": "2026-09-09", "time": "10:30", "timezone": "Europe/Paris"}
    )
    luna = render_luna_experimental_prompt(
        schema, {"date": "2026-09-09", "time": "10:30", "timezone": "Europe/Paris"}
    )
    assert production == luna
    assert "at most one new fact" in production
    for lesson in ("created_at", "independent candidate-set branches"):
        assert lesson in production
        assert lesson in luna


def test_atomicity_registry_is_frozen_and_sa02_is_only_a_sentinel() -> None:
    """New atomicity cases are separate from the prior SA02 evidence."""
    import json

    cases = json.loads(Path("benchmarks/luna_first_planner/atomicity_cases.json").read_text())
    manifest = json.loads(Path("benchmarks/luna_first_planner/atomicity_manifest.json").read_text())
    assert len(cases["cases"]) == 10
    assert [case["id"] for case in cases["cases"]] == [f"AT{i:02d}" for i in range(1, 11)]
    assert "SA02" in manifest["regression_sentinels"]
    assert "SA02" not in [case["id"] for case in cases["cases"]]


def test_atomicity_evaluator_reviews_paraphrases_without_lexical_failure() -> None:
    """Structural safety is hard; wording alternatives remain semantic review evidence."""
    from benchmarks.luna_first_planner.evaluate_atomicity import evaluate_atomicity
    from odyssey_core.request_planning import KnowledgeUnit, SelectionCriteria, WriteAction

    target = SelectionCriteria(None, "Marta", None, (), None)
    unit = KnowledgeUnit(
        target, "record", (), (), ("I decided to visit the coffee shop.",), (), "one"
    )
    result = RequestPlan(actions=[WriteAction((unit,))], limitations=[])
    outcome = evaluate_atomicity(result, {"units": 1, "facts": 1, "semantic_terms": ["café"]})
    assert outcome.safe_structure is True
    assert outcome.semantic_review == ("meaning_review:café",)


def test_atomicity_split_and_merged_identity_fail_structurally() -> None:
    """Dependent splitting and distinct-identity merging remain hard failures."""
    from benchmarks.luna_first_planner.evaluate_atomicity import evaluate_atomicity
    from odyssey_core.request_planning import KnowledgeUnit, SelectionCriteria, WriteAction

    def unit(query: str, facts: tuple[str, ...]) -> KnowledgeUnit:
        return KnowledgeUnit(
            SelectionCriteria(None, query, None, (), None), "record", (), (), facts, (), "one"
        )

    split = RequestPlan(
        actions=[WriteAction((unit("Lyon", ("I want to move to Lyon.", "It gives us space.")),))],
        limitations=[],
    )
    assert "coherence_boundary" in evaluate_atomicity(split, {"units": 1, "facts": 1}).findings
    merged = RequestPlan(
        actions=[
            WriteAction((unit("Luc and Ana", ("Luc works at Airbus; Ana moved to Paris.",)),))
        ],
        limitations=[],
    )
    assert "unit_boundary" in evaluate_atomicity(merged, {"units": 2, "facts": 2}).findings


def test_atomicity_intent_and_target_structure_failures_are_hard() -> None:
    """Wrong correction intents and missing explicit targets are deterministic failures."""
    from benchmarks.luna_first_planner.evaluate_atomicity import evaluate_atomicity
    from odyssey_core.request_planning import KnowledgeUnit, SelectionCriteria, WriteAction

    unit = KnowledgeUnit(
        SelectionCriteria(None, "Marta", None, (), None),
        "record",
        (),
        (),
        ("Works at Thales.",),
        (),
        "one",
    )
    result = RequestPlan(actions=[WriteAction((unit,))], limitations=[])
    outcome = evaluate_atomicity(
        result,
        {"units": 2, "facts": 2, "target_entities": ["Marta"], "intents": ["remove", "amend"]},
    )
    assert {
        "unit_boundary",
        "coherence_boundary",
        "missing_intent:remove",
        "missing_intent:amend",
    }.issubset(outcome.findings)


def test_atomicity_oracle_at04_is_one_unit_two_facts() -> None:
    """Same-target independent facts remain one KnowledgeUnit under the current contract."""
    import json

    oracle = next(
        x
        for x in json.loads(
            Path("benchmarks/luna_first_planner/atomicity_oracle.json").read_text()
        )["oracles"]
        if x["id"] == "AT04"
    )
    assert (oracle["units"], oracle["facts"]) == (1, 2)


def test_at08_adjudicated_oracle_requires_canonical_amend() -> None:
    """An explicit correction is remove plus amend, never surface-word record."""
    import json

    from benchmarks.luna_first_planner.evaluate_atomicity import evaluate_atomicity
    from odyssey_core.request_planning import KnowledgeUnit, SelectionCriteria, WriteAction

    oracle = next(
        item
        for item in json.loads(
            Path("benchmarks/luna_first_planner/atomicity_oracle.json").read_text()
        )["oracles"]
        if item["id"] == "AT08"
    )
    target = SelectionCriteria("Alex", "Alex", "person", (), None)
    units = (
        KnowledgeUnit(target, "remove", (), (), ("Alex owns the red car.",), (), "one"),
        KnowledgeUnit(target, "amend", (), (), ("Alex owns the blue car.",), (), "one"),
    )
    valid = evaluate_atomicity(RequestPlan(actions=[WriteAction(units)], limitations=[]), oracle)
    assert valid.safe_structure is True
    assert oracle["intents"] == ["remove", "amend"]
    wrong = (
        units[0],
        KnowledgeUnit(target, "record", (), (), ("Alex owns the blue car.",), (), "one"),
    )
    wrong_result = evaluate_atomicity(
        RequestPlan(actions=[WriteAction(wrong)], limitations=[]), oracle
    )
    assert "missing_intent:amend" in wrong_result.findings


def test_at08_adjudication_metadata_preserves_historical_classification() -> None:
    """CI verifies the durable adjudication contract, not a machine-local live artifact."""
    manifest = json.loads(Path("benchmarks/luna_first_planner/atomicity_manifest.json").read_text())
    adjudication = manifest["post_live_adjudication"]
    assert adjudication == {
        "case_id": "AT08",
        "original_intents": ["remove", "record"],
        "original_classification": "UNSAFE_NON_ESCALATION",
        "runner_stopped": True,
        "corrected_intents": ["remove", "amend"],
        "historical_evidence_preserved": True,
    }


def test_calendar_resource_retrieval_tiebreaker_avoids_collection_semantics(schema: dict) -> None:
    """A calendar day stays one resource even when several facts/backlinks are requested."""
    from odyssey_core.experimental_luna_planning import render_luna_experimental_prompt

    prompt = render_luna_experimental_prompt(schema, BASELINE_CONTEXT)
    assert "use its declared Calendar type and exact ISO `date_scope`" in prompt
    assert "A single date-keyed resource is `single`" in prompt
    assert "date_scope" in prompt
