"""Production RequestPlan contract and model-boundary tests without provider calls."""

from __future__ import annotations

import json
import sys
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from odyssey_core.experimental_luna_planning import (
    _deep_provider_write_shape,
    luna_experimental_result_json_schema,
)
from odyssey_core.request_planning import (
    PLANNER_AUTOMATIC_RETRIES,
    PLANNER_CLARIFICATION_CODES,
    PLANNER_MAX_OUTPUT_TOKENS,
    PLANNER_MODEL,
    PLANNER_REASONING_EFFORT,
    WRITE_INTENTS,
    KnowledgeUnit,
    OpenAIRequestPlanner,
    PlannerClarification,
    PlannerValidationCode,
    PlannerValidationStage,
    PropertyChange,
    RequestPlan,
    RequestPlanningError,
    RetrieveAction,
    WriteAction,
    compact_planner_result_json_schema,
    planner_result_json_schema,
    render_request_planner_prompt,
    render_semantic_write_planner_prompt,
    request_plan_json_schema,
    validate_planner_result,
    validate_request_plan,
)

ROOT = Path(__file__).resolve().parents[2]
CONTEXT = {"date": "2026-08-22", "time": "09:30", "timezone": "Europe/Paris"}


@pytest.fixture
def schema() -> dict:
    """Load the canonical schema used by production planning."""
    return json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def selection(
    query: str,
    *,
    entity: str | None = None,
    note_type: str | None = None,
    filters: list[dict] | None = None,
    link_scope: dict | None = None,
    date_scope: str | None = None,
    type_explicit: bool = False,
) -> dict:
    """Build one raw Phase 15.2 shared selection fixture."""
    return {
        "entity": entity,
        "query": query,
        "type": note_type,
        "type_explicit": type_explicit,
        "filters": filters or [],
        "link_scope": link_scope,
        "self_target": None,
        "relational_reference": None,
        "semantic_set": None,
        "collection_subject": None,
        "date_scope": date_scope,
    }


def reference_selection(
    query: str,
    *,
    entity: str | None = None,
    note_type: str | None = None,
    filters: list[dict] | None = None,
    relational_reference: dict | None = None,
    type_explicit: bool = False,
) -> dict:
    """Build the compact semantic lookup shape exposed inside KnowledgeReference."""
    return {
        "entity": entity,
        "query": query,
        "type": note_type,
        "type_explicit": type_explicit,
        "filters": filters or [],
        "self_target": None,
        "relational_reference": relational_reference,
    }


def semantic_set_selection(query: str) -> dict:
    """Build the only planner-visible Slice 1 semantic-set retrieval intent."""
    result = selection(query)
    result["semantic_set"] = {
        "subject_kind": "self",
        "subject_query": None,
        "member_query": "personas de mi familia",
        "explicit_qualifiers": "",
        "asks_exhaustive": True,
    }
    return result


def retrieve(
    query: str,
    *,
    note_type: str | None = None,
    filters: list[dict] | None = None,
    date_scope: str | None = None,
) -> dict:
    """Build one raw retrieval action fixture."""
    return {
        "kind": "retrieve",
        "plan": selection(query, note_type=note_type, filters=filters, date_scope=date_scope),
    }


def output(*actions: dict, limitations: list[str] | None = None) -> dict:
    """Build one complete raw RequestPlan fixture."""
    return {"actions": list(actions), "limitations": limitations or []}


def planner_output(*actions: dict, limitations: list[str] | None = None) -> dict:
    """Wrap one existing RequestPlan fixture in the production PlannerResult envelope."""
    return {
        "outcome": "PLAN",
        "actions": list(actions),
        "limitations": limitations or [],
        "clarification_code": None,
        "presentation_intent": "answer",
    }


def provider_output(payload: dict) -> dict:
    """Project legacy local fixtures into the current closed provider shape."""
    projected = deepcopy(payload)
    for action in projected.get("actions") or []:
        if action.get("kind") == "retrieve":
            action.setdefault("result_shape", "single")
            action["plan"].setdefault("collection_subject", None)
            action["plan"].setdefault("date_scope", None)
            if action["plan"].get("semantic_set") is None:
                action["plan"].pop("semantic_set", None)
        elif action.get("kind") == "write":
            for unit in action.get("units", []):
                unit["target"].setdefault("collection_subject", None)
                unit["target"].setdefault("date_scope", None)
                if unit["target"].get("semantic_set") is None:
                    unit["target"].pop("semantic_set", None)
        elif action.get("kind") == "delegate" and isinstance(action.get("selection"), dict):
            action["selection"].setdefault("collection_subject", None)
            action["selection"].setdefault("date_scope", None)
            if action["selection"].get("semantic_set") is None:
                action["selection"].pop("semantic_set", None)
    return {"result": projected}


def unit(
    query: str,
    *,
    entity: str | None = None,
    note_type: str | None = None,
    filters: list[dict] | None = None,
    cardinality: str = "one",
    intent: str = "record",
    properties: list[dict] | None = None,
    tag_changes: list[dict] | None = None,
    facts: list[str] | None = None,
    references: list[dict] | None = None,
) -> dict:
    """Build one raw Phase 15.2 semantic knowledge-unit fixture."""
    return {
        "target": selection(query, entity=entity, note_type=note_type, filters=filters),
        "occurrence_date": None,
        "cardinality": cardinality,
        "intent": intent,
        "properties": [] if properties is None else properties,
        "tag_changes": [] if tag_changes is None else tag_changes,
        "facts": ["Remember this fact."] if facts is None else facts,
        "references": [] if references is None else references,
    }


def write(*units: dict) -> dict:
    """Build one raw non-executing write-action fixture."""
    return {"kind": "write", "units": list(units)}


def schema_unit(*args: Any, **kwargs: Any) -> dict:
    """Build a write unit containing every provider-required field for schema tests."""
    result = unit(*args, **kwargs)
    result["destination_type"] = None
    return result


def schema_accepts(
    instance: Any, schema: dict[str, Any], root: dict[str, Any] | None = None
) -> bool:
    """Evaluate the conservative Structured Outputs subset used by PlannerResult tests."""
    root = schema if root is None else root
    reference = schema.get("$ref")
    if isinstance(reference, str) and reference.startswith("#/$defs/"):
        definition = root.get("$defs", {}).get(reference.removeprefix("#/$defs/"))
        return isinstance(definition, dict) and schema_accepts(instance, definition, root)
    variants = schema.get("anyOf")
    if variants is not None and not any(
        schema_accepts(instance, variant, root) for variant in variants
    ):
        return False
    expected_type = schema.get("type")
    if isinstance(expected_type, list) and not any(
        schema_accepts(instance, {"type": item}, root) for item in expected_type
    ):
        return False
    if expected_type == "null" and instance is not None:
        return False
    if expected_type == "string" and not isinstance(instance, str):
        return False
    if expected_type == "array" and not isinstance(instance, list):
        return False
    if expected_type == "array" and (
        ("minItems" in schema and len(instance) < schema["minItems"])
        or ("maxItems" in schema and len(instance) > schema["maxItems"])
    ):
        return False
    is_object = expected_type == "object" or "properties" in schema
    if is_object and not isinstance(instance, dict):
        return False
    if "enum" in schema and instance not in schema["enum"]:
        return False
    if expected_type == "array":
        return all(schema_accepts(item, schema["items"], root) for item in instance)
    if not is_object:
        return True
    required = schema.get("required", [])
    if any(field not in instance for field in required):
        return False
    properties = schema.get("properties", {})
    if schema.get("additionalProperties") is False and set(instance) - set(properties):
        return False
    return all(
        field not in instance or schema_accepts(value, properties[field], root)
        for field, value in instance.items()
        if field in properties
    )


def assert_all_array_schemas_define_items(value: Any) -> None:
    """Reject provider schemas that contain a strict array without an item contract."""
    if isinstance(value, dict):
        if value.get("type") == "array":
            assert isinstance(value.get("items"), dict)
        for child in value.values():
            assert_all_array_schemas_define_items(child)
    elif isinstance(value, list):
        for child in value:
            assert_all_array_schemas_define_items(child)


def prop(field: str, value: object, *, op: str = "set") -> dict:
    """Build one raw generic property-change fixture."""
    return {"field": field, "op": op, "value": value}


def test_simple_semantic_retrieval_and_semantic_idea_review_remain_unrestricted(
    schema: dict,
) -> None:
    """Keep ordinary semantic terms in the query without invented type or tag filters."""
    plan = validate_request_plan(
        output(retrieve("Qué tengo apuntado sobre Odyssey, ideas para revisar")), schema
    )
    action = plan.actions[0]
    assert isinstance(action, RetrieveAction)
    assert action.plan.type is None and action.plan.filters == ()


@pytest.mark.parametrize(
    "query",
    [
        "¿Qué he anotado sobre jardinería?",
        "Qu'ai-je noté sur le jardinage ?",
        "What have I noted about gardening?",
    ],
)
def test_translated_simple_retrievals_share_the_same_generic_contract(
    schema: dict, query: str
) -> None:
    """Keep language-specific wording as query data under one language-neutral action shape."""
    plan = validate_request_plan(output(retrieve(query)), schema)

    assert len(plan.actions) == 1
    action = plan.actions[0]
    assert isinstance(action, RetrieveAction)
    assert action.plan.query == query
    assert action.plan.entity is None
    assert action.plan.type is None
    assert action.plan.filters == ()


def test_collection_contract_is_lossless_query_plus_retrieval_shape(schema: dict) -> None:
    """Provider output cannot depend on a model-authored semantic member ontology."""
    prompt = render_request_planner_prompt(schema, CONTEXT)
    collection = deepcopy(selection("What countries have I travelled to?"))
    collection.pop("semantic_set")
    collection.pop("type_explicit")
    collection["collection_subject"] = "query"
    payload = planner_output({"kind": "retrieve", "result_shape": "collection", "plan": collection})
    provider_schema = planner_result_json_schema(schema)
    compact_schema = compact_planner_result_json_schema(schema)

    assert "result_shape=collection" in prompt
    assert "collection_subject=self" in prompt
    assert "subject_kind" not in prompt
    assert "member_query" not in prompt
    assert "asks_exhaustive" not in prompt
    assert all(
        schema_accepts({"result": payload}, candidate)
        for candidate in (provider_schema, compact_schema)
    )
    plan = validate_planner_result(payload, schema)
    assert isinstance(plan, RequestPlan)
    assert isinstance(plan.actions[0], RetrieveAction)
    assert plan.actions[0].result_shape == "collection"
    assert plan.actions[0].plan.query == "What countries have I travelled to?"


def test_explicit_create_requires_schema_derived_target_type(schema: dict) -> None:
    """Keep explicit CREATE plans executable without inferring type in deterministic Core."""
    prompt = render_semantic_write_planner_prompt(schema, CONTEXT)

    assert "Empty typed-note requests use one `record` with empty payload" in prompt
    assert "Planner writable type/property capabilities (derived dynamically" in prompt
    assert (
        "Set `entity=null` only when the requested selection itself is a candidate set, generic class, or genuinely ambiguous referent"
        in prompt
    )
    assert (
        "A property-filtered query for a generic class returns all matches unless the user explicitly asks for one"
        not in prompt
    )


def test_semantic_write_preserves_asserted_fact_and_declared_property(schema: dict) -> None:
    """Represent asserted knowledge in both its source expression and structured state."""
    prompt = render_semantic_write_planner_prompt(schema, CONTEXT)

    assert "Preserve each newly asserted value as a fact" in prompt
    assert (
        "compare asserted values with the selected target type's declared writable properties"
        in prompt
    )
    assert "include its `set` in the same operation and retain the fact" in prompt
    assert "Use only active NoteSchema fields exposed in dynamic write capabilities" in prompt
    assert "represent the negation itself as the new fact" in prompt
    assert "put a filter in `target.filters` only when it expresses existing context" in prompt
    assert "Do not use a value being newly asserted or set as a target filter" in prompt
    assert "Do not encode predicates as schema filters" not in prompt
    assert (
        "Represent every other NoteSchema identity whose role is established by the proposition"
        in prompt
    )
    assert "including acted-on objects and destinations" in prompt
    assert "NoteSchema `filters` for declared property constraints" in prompt
    assert (
        "Return PLAN for an interpretation representable by the actions and selectors below"
        in prompt
    )
    assert (
        "put the superseded assertion in `remove.facts` and the corrected assertion in `amend.facts`"
        in prompt
    )
    assert "never copy the corrected value into both operations" in prompt
    assert "`remove` identifies the existing assertion being retracted or superseded" in prompt
    assert "Preserve the identifying context in `target.query`" in prompt
    assert "Preserve every newly asserted relation that is part of the new claim" in prompt
    assert (
        "omit a relation used only as identifying context for a different new assertion"
        in prompt.lower()
    )
    assert "retain the human knowledge fact as well" not in prompt


def test_collection_membership_anchor_instruction_is_generic_and_collection_schema_is_unchanged(
    schema: dict,
) -> None:
    """Keep collection scope/schema fixed while other planner action contracts may evolve."""
    prompt = render_request_planner_prompt(schema, CONTEXT)
    collection_action_schema = request_plan_json_schema(schema)["properties"]["actions"]["items"][
        "anyOf"
    ][1]
    shape_description = collection_action_schema["properties"]["result_shape"].pop("description")
    assert "source notes" in shape_description
    encoded_schema = json.dumps(
        collection_action_schema,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    assert encoded_schema

    assert "`collection_subject=self` only when SELF defines membership" in prompt
    assert "otherwise use `query`" in prompt
    assert (
        "Collection selectors have no direct entity, type, filters, link scope, SELF target"
        in prompt
    )
    assert "A list of notes requested as objects is `single` with `note_set` presentation" in prompt
    assert (
        collection_action_schema["properties"]["plan"]["properties"]["collection_subject"]["type"]
        == "string"
    )
    fixed_instructions = prompt.split("Planner retrieval/selection capabilities", 1)[0].casefold()
    assert all(
        term not in fixed_instructions
        for term in ("kit", "bicycle", "tortilla", "recipe", "family", "children")
    )


def test_legacy_collection_without_subject_remains_generic_query_scope(schema: dict) -> None:
    """Continue reading a validated pre-subject collection plan without changing its semantics."""
    legacy = selection("all relevant values")
    legacy.pop("self_target")
    legacy.pop("relational_reference")
    legacy.pop("semantic_set")
    legacy.pop("collection_subject")
    legacy["entity"] = None
    legacy["type"] = None
    legacy["filters"] = []
    legacy["link_scope"] = None

    plan = validate_request_plan(
        output({"kind": "retrieve", "result_shape": "collection", "plan": legacy}), schema
    )

    action = plan.actions[0]
    assert isinstance(action, RetrieveAction)
    assert action.plan.collection_subject == "query"


def test_prompt_defines_generic_collection_shape_without_conflating_note_sets(schema: dict) -> None:
    """Protect the abstract collection-vs-single rule and keep Note sets separate."""
    prompt = render_request_planner_prompt(schema, CONTEXT)
    assert "collection selectors have no direct entity, type, filters" in prompt.lower()
    assert "select matching notes by their schema type or properties" in prompt
    assert "A single date-keyed resource is `single`" in prompt
    assert "A list of notes requested as objects is `single` with `note_set` presentation" in prompt
    assert all(word not in prompt for word in ("ingredients", "emergency bag", "bike kit"))

    schema_shapes: set[str] = set()
    presentation_intents: set[str] = set()

    def collect_contract_enums(node: Any) -> None:
        if isinstance(node, dict):
            properties = node.get("properties", {})
            if isinstance(properties, dict):
                shape = properties.get("result_shape")
                if isinstance(shape, dict):
                    schema_shapes.update(shape.get("enum", []))
                intent = properties.get("presentation_intent")
                if isinstance(intent, dict):
                    presentation_intents.update(intent.get("enum", []))
            for value in node.values():
                collect_contract_enums(value)
        elif isinstance(node, list):
            for value in node:
                collect_contract_enums(value)

    collect_contract_enums(planner_result_json_schema(schema))
    assert schema_shapes == {"single", "collection"}
    assert presentation_intents == {"answer", "note_set", "answer_and_note_set"}


@pytest.mark.parametrize(
    "provider_schema_factory", [planner_result_json_schema, compact_planner_result_json_schema]
)
def test_provider_schema_partitions_single_and_collection_subject_scope(
    schema: dict, provider_schema_factory
) -> None:
    """Expose only the collection scope allowed by each retrieval result shape."""
    provider_schema = provider_schema_factory(schema)
    single = provider_output(planner_output(retrieve("one fact")))
    collection_selection = selection("all semantic members")
    collection_selection.pop("type_explicit")
    collection = provider_output(
        planner_output(
            {
                "kind": "retrieve",
                "result_shape": "collection",
                "plan": {**collection_selection, "collection_subject": "query"},
            }
        )
    )
    collection["result"]["actions"][0]["plan"].pop("semantic_set", None)

    assert schema_accepts(single, provider_schema)
    assert schema_accepts(collection, provider_schema)

    single["result"]["actions"][0]["plan"]["collection_subject"] = "self"
    assert not schema_accepts(single, provider_schema)

    collection["result"]["actions"][0]["plan"]["collection_subject"] = None
    assert not schema_accepts(collection, provider_schema)
    collection["result"]["actions"][0]["plan"].pop("collection_subject")
    assert not schema_accepts(collection, provider_schema)


@pytest.mark.parametrize("presentation_intent", ["note_set", "answer_and_note_set"])
def test_matching_note_presentations_require_single_null_collection_subject(
    schema: dict, presentation_intent: str
) -> None:
    """Keep matching-Note presentation distinct from semantic-member collection scope."""
    payload = planner_output(retrieve("matching Notes"))
    payload["presentation_intent"] = presentation_intent

    plan = validate_planner_result(payload, schema)
    action = plan.actions[0]
    assert isinstance(action, RetrieveAction)
    assert action.result_shape == "single"
    assert action.plan.collection_subject is None

    payload["actions"][0]["plan"]["collection_subject"] = "query"
    with pytest.raises(RequestPlanningError) as raised:
        validate_planner_result(payload, schema)
    assert raised.value.validation_stage is PlannerValidationStage.RETRIEVE_ACTION
    assert raised.value.validation_code is PlannerValidationCode.SELECTION_MODE_CONFLICT


def test_collection_cannot_request_matching_note_presentation(schema: dict) -> None:
    """Keep semantic-member collections out of the matching-Note presentation path."""
    collection = selection("all semantic members")
    collection["semantic_set"] = None
    collection["collection_subject"] = "self"
    payload = planner_output({"kind": "retrieve", "result_shape": "collection", "plan": collection})
    payload["presentation_intent"] = "note_set"

    with pytest.raises(
        RequestPlanningError, match="Note-set presentation requires one direct retrieval"
    ):
        validate_planner_result(payload, schema)


@pytest.mark.parametrize("presentation_intent", ["note_set", "answer_and_note_set"])
def test_write_cannot_request_direct_retrieval_presentation(
    schema: dict, presentation_intent: str
) -> None:
    """The current note-set presentation contract is limited to direct reads."""
    payload = planner_output(
        write(unit("Synthetic note", entity="Synthetic note", note_type="document"))
    )
    payload["presentation_intent"] = presentation_intent
    with pytest.raises(
        RequestPlanningError, match="Note-set presentation requires one direct retrieval"
    ):
        validate_planner_result(payload, schema)


def test_write_action_schema_requires_non_empty_units(schema: dict) -> None:
    """Keep Structured Outputs aligned with the local non-empty WriteAction invariant."""
    payload = planner_output(write())

    assert not schema_accepts(
        {"result": payload},
        planner_result_json_schema(schema),
    )
    assert not schema_accepts(
        {"result": payload},
        compact_planner_result_json_schema(schema),
    )

    with pytest.raises(RequestPlanningError, match="non-empty units"):
        validate_planner_result(payload, schema)


def test_payload_free_record_is_limited_to_one_schema_declared_ordinary_identity(
    schema: dict,
) -> None:
    """A typed identity request can create an empty note without asserting a new fact."""
    test_schema = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    empty_vehicle = schema_unit("Bicicleta azul", note_type="vehicle", facts=[])
    payload = planner_output(write(empty_vehicle))

    plan = validate_planner_result(payload, test_schema)
    assert isinstance(plan.actions[0], WriteAction)
    assert plan.actions[0].units[0].facts == ()
    prompt = render_request_planner_prompt(test_schema, CONTEXT)
    assert "Empty typed-note requests use one `record` with empty payload" in prompt
    assert "Core searches for each referenced identity before creating it" in prompt

    invalid_cardinality = schema_unit(
        "Bicicletas", note_type="vehicle", cardinality="all_matching", facts=[]
    )
    with pytest.raises(RequestPlanningError, match="Payload-free record"):
        validate_request_plan(output(write(invalid_cardinality)), test_schema)

    managed = schema_unit("2026-11-14", note_type="calendar_day", facts=[])
    with pytest.raises(RequestPlanningError, match="Payload-free record"):
        validate_request_plan(output(write(managed)), test_schema)


def test_knowledge_unit_cardinality_is_required_and_validated(schema: dict) -> None:
    """Keep one and all-matching explicit while rejecting unknown cardinality values."""
    one = validate_request_plan(output(write(unit("Marta", cardinality="one"))), schema)
    bulk = validate_request_plan(
        output(write(unit("all people", note_type="person", cardinality="all_matching"))), schema
    )
    assert one.actions[0].units[0].cardinality == "one"  # type: ignore[union-attr]
    assert bulk.actions[0].units[0].cardinality == "all_matching"  # type: ignore[union-attr]


def test_cardinality_provider_schema_defines_intended_scope_not_match_count(schema: dict) -> None:
    """Structured output contract distinguishes one target from an explicit complete set."""
    provider_schema = planner_result_json_schema(schema)

    def find_cardinality(value: object) -> list[dict[str, Any]]:
        if isinstance(value, dict):
            found = []
            if value.get("enum") == ["one", "all_matching"]:
                found.append(value)
            for child in value.values():
                found.extend(find_cardinality(child))
            return found
        if isinstance(value, list):
            return [item for child in value for item in find_cardinality(child)]
        return []

    definitions = find_cardinality(provider_schema)
    assert definitions
    assert all("intended target" in item["description"] for item in definitions)
    assert all("complete set of matching targets" in item["description"] for item in definitions)
    plan_schema = request_plan_json_schema(schema)
    unit_schema = plan_schema["properties"]["actions"]["items"]["anyOf"][2]["properties"]["units"][
        "items"
    ]
    assert "cardinality" in unit_schema["required"]
    with pytest.raises(RequestPlanningError, match="cardinality"):
        validate_request_plan(output(write(unit("Marta", cardinality="many"))), schema)


def test_swr01_style_self_source_and_two_references_remains_valid(schema: dict) -> None:
    """Keep the source-owned relationship shape valid while diagnostics become finer."""
    raw = schema_unit(
        "yo",
        facts=["{{ref:0}} y {{ref:1}} son mis compañeros de trabajo."],
        references=[
            {
                "selection": reference_selection("Axel", note_type="person"),
                "role": "coworker",
                "mention": "Axel",
            },
            {
                "selection": reference_selection("Denis", note_type="person"),
                "role": "coworker",
                "mention": "Denis",
            },
        ],
    )
    raw["target"]["self_target"] = "self"
    payload = planner_output(write(raw))

    assert schema_accepts(provider_output(payload), planner_result_json_schema(schema))
    plan = validate_planner_result(payload, schema)
    assert len(plan.actions[0].units[0].references) == 2  # type: ignore[union-attr]


@pytest.mark.parametrize(
    ("raw_unit", "code"),
    [
        (
            schema_unit("personas", entity="Marta", cardinality="all_matching"),
            PlannerValidationCode.INVALID_CARDINALITY,
        ),
        (
            schema_unit("Marta", facts=["Duplicado.", "Duplicado."]),
            PlannerValidationCode.INVALID_MUTATION,
        ),
        (
            schema_unit(
                "Marta",
                facts=["Marta conoce a Axel."],
                references=[
                    {
                        "selection": reference_selection("Axel", note_type="person"),
                        "role": "friend",
                        "mention": "Axel",
                    }
                ],
            ),
            PlannerValidationCode.INVALID_REFERENCE,
        ),
    ],
)
def test_schema_valid_knowledge_unit_failures_keep_bounded_codes(
    schema: dict, raw_unit: dict, code: PlannerValidationCode
) -> None:
    """Attribute semantic failures without retaining model payload details."""
    payload = planner_output(write(raw_unit))
    assert schema_accepts(provider_output(payload), planner_result_json_schema(schema))

    with pytest.raises(RequestPlanningError) as raised:
        validate_planner_result(payload, schema)
    assert raised.value.validation_stage is PlannerValidationStage.KNOWLEDGE_UNIT
    assert raised.value.validation_code is code


def test_bulk_cardinality_cannot_mix_singular_entity_or_references(schema: dict) -> None:
    """Keep all-matching set membership distinct from identity and Phase 16.5 references."""
    with pytest.raises(RequestPlanningError, match="entity"):
        validate_request_plan(
            output(write(unit("Marta", entity="Marta", cardinality="all_matching"))), schema
        )
    with pytest.raises(RequestPlanningError, match="cannot contain references"):
        validate_request_plan(
            output(
                write(
                    unit(
                        "all people",
                        note_type="person",
                        cardinality="all_matching",
                        facts=["See {{ref:0}}."],
                        references=[{"target_index": 1, "role": "related", "mention": "Odyssey"}],
                    ),
                    unit("Odyssey", note_type="project"),
                )
            ),
            schema,
        )


def test_lifecycle_and_alias_filters_use_dynamic_context_and_non_empty_query(schema: dict) -> None:
    """Accept safe lifecycle ranges and exact aliases only with meaningful retrieval text."""
    prompt = render_request_planner_prompt(schema, CONTEXT)
    assert '"date":"2026-08-22"' in prompt and '"timezone":"Europe/Paris"' in prompt
    plan = validate_request_plan(
        output(
            retrieve(
                'notas con exactamente el alias "Ody"',
                filters=[{"field": "aliases", "op": "contains", "value": "Ody"}],
            ),
            retrieve(
                "qué escribí ayer sobre Odyssey",
                filters=[
                    {"field": "created_at", "op": "gte", "value": "2026-08-21T00:00:00+02:00"},
                    {"field": "created_at", "op": "lt", "value": "2026-08-22T00:00:00+02:00"},
                ],
            ),
        ),
        schema,
    )
    assert len(plan.actions) == 2


def test_prompt_distinguishes_event_dates_from_note_lifecycle_metadata(schema: dict) -> None:
    """Protect real-world dates from becoming created/updated filters without lifecycle wording."""
    prompt = render_request_planner_prompt(schema, CONTEXT)

    assert "dates describing knowledge remain part of its content" in prompt
    assert "when a note object was created or modified" in prompt
    assert "preserve the full meaning in `query`" in prompt


def test_multi_type_retrieval_and_controlled_limitations(schema: dict) -> None:
    """Accept canonical multi-type filters and reject unsupported limitation vocabulary."""
    plan = validate_request_plan(
        output(
            retrieve(
                "personas y proyectos relacionados con Toulouse",
                filters=[{"field": "type", "op": "in", "value": ["person", "project"]}],
            ),
            limitations=["not_supported"],
        ),
        schema,
    )
    assert plan.limitations == ("not_supported",)
    with pytest.raises(RequestPlanningError, match="limitations"):
        validate_request_plan(output(retrieve("Odyssey"), limitations=["unsupported_not"]), schema)


def test_mixed_retrieval_and_write_actions_preserve_request_order(schema: dict) -> None:
    """Preserve ordered mixed requests without executing either action type."""
    plan = validate_request_plan(
        output(
            write(
                unit(
                    "Phase 15",
                    note_type="project",
                    facts=["Use Sol.", "Review costs in September."],
                )
            ),
            retrieve("qué había pensado antes sobre esto"),
        ),
        schema,
    )
    assert isinstance(plan.actions[0], WriteAction)
    assert plan.actions[0].units[0].facts == ("Use Sol.", "Review costs in September.")
    assert plan.actions[0].units[0].target.query == "Phase 15"
    assert isinstance(plan.actions[1], RetrieveAction)


def test_structured_property_only_record_amend_and_remove_are_valid(schema: dict) -> None:
    """Treat canonical properties as first-class semantic payload rather than requiring prose facts."""
    schema = deepcopy(schema)
    next(item for item in schema["types"] if item["id"] == "project")["properties"] = [
        {"id": "source", "value_type": "string", "required": False, "description": "Source."}
    ]
    plan = validate_request_plan(
        output(
            write(
                unit(
                    "Proyecto Faro",
                    note_type="project",
                    properties=[prop("source", "a")],
                    facts=[],
                ),
                unit(
                    "Proyecto Faro",
                    note_type="project",
                    intent="amend",
                    properties=[prop("source", "b")],
                    facts=[],
                ),
                unit(
                    "Proyecto Faro",
                    note_type="project",
                    intent="remove",
                    properties=[prop("source", None, op="remove")],
                    facts=[],
                ),
            )
        ),
        schema,
    )
    action = plan.actions[0]
    assert isinstance(action, WriteAction)
    assert action.units[0].properties == (PropertyChange(field="source", op="set", value="a"),)
    assert action.units[1].properties[0].value == "b"
    assert action.units[2].properties[0].op == "remove"


def test_write_target_reuses_filters_without_turning_identity_evidence_into_mutation(
    schema: dict,
) -> None:
    """Keep target selection and requested mutation separate even when both use properties."""
    schema = deepcopy(schema)
    person = next(item for item in schema["types"] if item["id"] == "person")
    person["properties"] = [
        {
            "id": "origin",
            "value_type": "string",
            "required": False,
            "description": "Origin.",
            "filterable": True,
        }
    ]
    plan = validate_request_plan(
        output(
            write(
                unit(
                    "la persona",
                    note_type="person",
                    filters=[{"field": "origin", "op": "eq", "value": "legacy"}],
                    intent="amend",
                    properties=[prop("origin", "updated")],
                    facts=[],
                )
            )
        ),
        schema,
    )
    item = plan.actions[0].units[0]  # type: ignore[union-attr]
    assert item.target.filters[0].field == "origin"
    assert [change.field for change in item.properties] == ["origin"]


def test_same_property_can_identify_old_value_and_set_corrected_value(schema: dict) -> None:
    """Do not deduplicate a field across target selection and mutation payload."""
    schema = deepcopy(schema)
    person = next(item for item in schema["types"] if item["id"] == "person")
    person["properties"] = [
        {
            "id": "origin",
            "value_type": "string",
            "required": False,
            "description": "Origin.",
            "filterable": True,
        }
    ]
    plan = validate_request_plan(
        output(
            write(
                unit(
                    "la persona",
                    note_type="person",
                    filters=[{"field": "origin", "op": "eq", "value": "old"}],
                    intent="amend",
                    properties=[prop("origin", "new")],
                    facts=[],
                )
            )
        ),
        schema,
    )
    item = plan.actions[0].units[0]  # type: ignore[union-attr]
    assert item.target.filters[0].value == "old"
    assert item.properties[0].value == "new"


def test_write_intents_multiple_targets_and_references(schema: dict) -> None:
    """Accept all controlled intents, factless deletes, and reference-only targets."""
    plan = validate_request_plan(
        output(
            write(
                unit(
                    "Faro",
                    note_type="project",
                    intent="amend",
                    facts=["Closes at 20:30.", "Has underground parking."],
                ),
                unit(
                    "Marta",
                    note_type="person",
                    facts=[],
                ),
                unit(
                    "Project brief",
                    note_type="document",
                    facts=["Mentions {{ref:0}} and {{ref:1}}."],
                    references=[
                        {"target_index": 0, "role": "project", "mention": "Faro"},
                        {
                            "target_index": 1,
                            "role": "person",
                            "mention": "Marta",
                        },
                    ],
                ),
                unit("Old project brief", intent="delete", facts=[]),
                unit(
                    "Project brief",
                    note_type="document",
                    intent="remove",
                    facts=["Remove the obsolete project reference {{ref:0}}."],
                    references=[{"target_index": 0, "role": "project", "mention": "Faro"}],
                ),
            )
        ),
        schema,
    )
    action = plan.actions[0]
    assert isinstance(action, WriteAction)
    assert set(item.intent for item in action.units) == set(WRITE_INTENTS)
    assert isinstance(action.units[0], KnowledgeUnit)
    assert action.units[1].facts == () and action.units[3].facts == ()
    assert action.units[2].references[0].target_index == 0


def test_property_validation_is_type_scoped_schema_driven_and_fail_closed(schema: dict) -> None:
    """Reject cross-type fields, malformed values, duplicate fields, and intent/op mismatches."""
    invalid = [
        unit("Marta", properties=[prop("birth_date", "1990-05-03")], facts=[]),
        unit(
            "Odyssey",
            note_type="project",
            properties=[prop("birth_date", "1990-05-03")],
            facts=[],
        ),
        unit("Marta", note_type="person", properties=[prop("birth_date", "03/05/1990")], facts=[]),
        unit(
            "Marta",
            note_type="person",
            properties=[
                prop("birth_date", "1990-05-03"),
                prop("birth_date", "1991-01-01"),
            ],
            facts=[],
        ),
        unit(
            "Marta",
            note_type="person",
            intent="amend",
            properties=[prop("birth_date", None, op="remove")],
            facts=[],
        ),
        unit(
            "Marta",
            note_type="person",
            intent="remove",
            properties=[prop("birth_date", "1990-05-03")],
            facts=[],
        ),
    ]
    for raw in invalid:
        with pytest.raises(RequestPlanningError):
            validate_request_plan(output(write(raw)), schema)


def test_write_contract_rejects_physical_decisions_and_invalid_semantic_fields(
    schema: dict,
) -> None:
    """Fail closed on persistence fields, bad types/intents, empty payloads, and unsafe references."""
    invalid = [
        output(write(unit("Carrefour", note_type="unknown"))),
        output(write(unit("Carrefour", intent="create"))),
        output(write(unit("Carrefour", intent="amend", facts=[]))),
        output(write(unit("Carrefour", intent="remove", facts=[]))),
        output(write(unit("Carrefour", intent="record", facts=[]))),
        output(write(unit("Carrefour", intent="delete", facts=["Delete this object."]))),
        output(
            write(
                unit(
                    "Carrefour",
                    intent="delete",
                    properties=[prop("birth_date", None, op="remove")],
                    facts=[],
                )
            )
        ),
        output(write(unit("Carrefour", references=[{"target_index": 0, "role": "self"}]))),
        output(write(unit("Carrefour", references=[{"target_index": 1, "role": "store"}]))),
        output(write(unit("Carrefour") | {"operation": "UPDATE"})),
        output(write(unit("Carrefour", references=[{"target_index": 0, "role": " "}]))),
    ]
    for payload in invalid:
        with pytest.raises(RequestPlanningError):
            validate_request_plan(payload, schema)


def test_application_managed_type_supports_exact_owned_resource_retrieval(schema: dict) -> None:
    """Expose managed resources for exact app-owned reads and writes."""
    ordinary_only = deepcopy(schema)
    ordinary_only["types"] = [item for item in ordinary_only["types"] if "managed_by" not in item]

    assert render_request_planner_prompt(schema, CONTEXT) != render_request_planner_prompt(
        ordinary_only, CONTEXT
    )
    assert planner_result_json_schema(schema) != planner_result_json_schema(ordinary_only)
    assert luna_experimental_result_json_schema(schema) != luna_experimental_result_json_schema(
        ordinary_only
    )
    assert '"calendar_day"' in render_request_planner_prompt(schema, CONTEXT)
    assert "A single date-keyed resource is `single`" in render_request_planner_prompt(
        schema, CONTEXT
    )
    rendered_prompt = render_request_planner_prompt(schema, CONTEXT)
    assert "exact ISO `date_scope` for content on that date" in rendered_prompt
    assert "only for note lifecycle time" in rendered_prompt
    plan = validate_request_plan(output(retrieve("2026-10-01", note_type="calendar_day")), schema)
    assert plan.actions[0].plan.type == "calendar_day"
    assert plan.actions[0].plan.query == "2026-10-01"
    with pytest.raises(RequestPlanningError):
        validate_request_plan(output(retrieve("1 October 2026", note_type="calendar_day")), schema)
    date_plan = validate_request_plan(
        output(retrieve("¿Qué anoté?", date_scope="2026-10-01")), schema
    )
    assert date_plan.actions[0].plan.type == "calendar_day"
    assert date_plan.actions[0].plan.query == "2026-10-01"
    with pytest.raises(RequestPlanningError):
        validate_request_plan(output(retrieve("Marta", date_scope="not-a-date")), schema)


def test_occurrence_date_overrides_redundant_natural_language_calendar_target() -> None:
    """Core binds the authoritative date before validating a redundant write selector."""
    test_schema = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    dated = unit(
        "Ayer entregué un documento a una persona en un lugar.",
        note_type="calendar_day",
        facts=["Ayer entregué un documento a una persona en un lugar."],
    )
    dated["occurrence_date"] = "2026-11-13"

    plan = validate_request_plan(output(write(dated)), test_schema)

    target = plan.actions[0].units[0].target  # type: ignore[union-attr]
    assert target.type == "calendar_day"
    assert target.query == "2026-11-13"
    assert target.entity is None


def test_invalid_model_output_fails_closed(schema: dict) -> None:
    """Reject empty queries, unknown types, bad filters, old write shapes, and invalid actions."""
    invalid = [
        output(retrieve("")),
        output(retrieve("Odyssey", note_type="invented")),
        output(retrieve("Odyssey", filters=[{"field": "not_a_field", "op": "eq", "value": "x"}])),
        output({"kind": "retrieve", "plan": {"query": "Odyssey"}}),
        output({"kind": "write", "units": []}),
        output(
            {
                "kind": "write",
                "units": [
                    {
                        "subject": "Marta",
                        "type": "person",
                        "intent": "record",
                        "facts": ["Old shape"],
                        "references": [],
                    }
                ],
            }
        ),
    ]
    for payload in invalid:
        with pytest.raises(RequestPlanningError):
            validate_request_plan(payload, schema)


def test_relationship_capability_uses_core_supported_string_operators(schema: dict) -> None:
    """Advertise only the equality operators Core accepts for relationship values."""
    schema = deepcopy(schema)
    next(item for item in schema["types"] if item["id"] == "person")["properties"] = [
        {
            "id": "origin",
            "value_type": "string",
            "required": False,
            "description": "Origin.",
            "filterable": True,
        }
    ]
    prompt = render_request_planner_prompt(schema, CONTEXT)
    retrieval_json = prompt.split(
        "Planner retrieval/selection capabilities (derived dynamically from the canonical schema):\n\n",
        1,
    )[1].split("\n\nPlanner writable", 1)[0]
    capabilities = json.loads(retrieval_json)
    assert capabilities["filters"]["origin"]["operators"] == ["eq", "in"]


def test_prompt_includes_dynamic_write_capabilities(schema: dict) -> None:
    """Give Sol the canonical property registry in the same interpretation call."""
    schema = deepcopy(schema)
    next(item for item in schema["types"] if item["id"] == "person")["properties"] = [
        {"id": "origin", "value_type": "string", "required": False, "description": "Origin."}
    ]
    prompt = render_request_planner_prompt(schema, CONTEXT)
    write_json = prompt.split(
        "Planner writable type/property capabilities (derived dynamically from the same canonical schema):\n\n",
        1,
    )[1]
    capabilities = json.loads(write_json)
    assert capabilities["types"]["person"]["properties"]["origin"]["value_type"] == "string"
    assert (
        capabilities["application_resources"]["calendar_day"]["properties"]["date"]["required"]
        is True
    )
    assert "journal_entry" not in capabilities["types"]


def test_prompt_and_schema_use_semantic_reference_selections(schema: dict) -> None:
    """Use one prompt renderer and keep identity participants in the structured contract."""
    prompt = render_request_planner_prompt(schema, CONTEXT)
    semantic_write_prompt = render_semantic_write_planner_prompt(schema, CONTEXT)
    assert prompt == semantic_write_prompt
    assert "Preserve the complete request in `query`" in semantic_write_prompt
    assert (
        "one matching `{{ref:n}}` marker and reference entry for each identity participant"
        in semantic_write_prompt
    )
    assert (
        "minimally reformulate the fact with a concise, natural mention"
        in semantic_write_prompt.lower()
    )
    assert (
        "A Calendar-managed target changes storage location, not semantic ownership"
        in semantic_write_prompt
    )
    assert (
        "compare its meaning with the dynamically supplied NoteSchema type descriptions"
        in semantic_write_prompt
    )
    assert "ESCALATE without writing" in semantic_write_prompt
    assert "Core may clarify after candidate resolution" in semantic_write_prompt
    assert "Represent that owner once as `target`" in semantic_write_prompt
    assert (
        "Represent that owner once as `target`; represent each other established identity participant once as a reference"
        in semantic_write_prompt
    )
    assert (
        "Preserve the assertion's grammatical person and truth-conditional meaning"
        in semantic_write_prompt
    )
    assert (
        "this target selector does not govern SELF participation in a write"
        in semantic_write_prompt
    )
    assert (
        "When grammatical person identifies the authenticated user as a participant, include authenticated SELF exactly once"
        in semantic_write_prompt
    )
    assert "this includes omitted subjects identified by verb inflection" in semantic_write_prompt
    assert (
        "The fact must contain a visible mention marked with `binding=self`"
        in semantic_write_prompt
    )
    assert (
        "Never leave a first-person proposition without its SELF reference" in semantic_write_prompt
    )
    assert "do not invent unnamed companions" in semantic_write_prompt
    assert (
        "Interpret participants from the proposition, not from the fact that the authenticated user authored the request"
        in semantic_write_prompt
    )
    assert (
        "A third-person proposition about another identity does not include SELF solely because the user stated it"
        in semantic_write_prompt
    )
    assert (
        "Do not use a value being newly asserted or set as a target filter merely because that value is also a declared property"
        in semantic_write_prompt
    )

    assert "For dated everyday occurrences, use `occurrence_date`" in semantic_write_prompt
    assert "primary topic of the proposition" in semantic_write_prompt.lower()
    assert (
        "neither grammatical role nor mention order alone determines ownership"
        in semantic_write_prompt.lower()
    )
    assert (
        "Represent every other NoteSchema identity whose role is established by the proposition"
        in semantic_write_prompt
    )
    assert (
        "a named typed identity is also the value of a writable property and is a participant"
        in semantic_write_prompt.lower()
    )
    assert "create the selected note with an empty body" in semantic_write_prompt.lower()
    assert (
        "equivalent wording with the same topic keeps the same owner"
        in semantic_write_prompt.lower()
    )
    assert (
        "core searches for each referenced identity before creating it"
        in semantic_write_prompt.lower()
    )
    assert "may be created as an empty typed note" in semantic_write_prompt.lower()
    assert (
        "Never create identities from vague, ambiguous, or purely relational descriptions"
        in semantic_write_prompt
    )
    assert (
        "core searches for each referenced identity before creating it"
        in semantic_write_prompt.lower()
    )
    assert (
        "directly classifies that identity as a specific canonical noteschema type"
        in semantic_write_prompt.lower()
    )
    assert (
        "a type inferred from context, broader category, title, property role"
        in semantic_write_prompt.lower()
    )
    assert "a fact does not require a matching writable property" in semantic_write_prompt.lower()
    assert "the app supplies its canonical metadata" in semantic_write_prompt.lower()
    assert (
        "a requested subtype need not have an exact type label when a declared type semantically includes it"
        in semantic_write_prompt.lower()
    )
    assert "escalate only if no declared type can represent it" in semantic_write_prompt.lower()
    assert (
        "clarify without writing when the owner or a required identity cannot be resolved"
        in semantic_write_prompt.lower()
    )
    assert "candidate_scope" not in semantic_write_prompt
    assert "direct_name" not in semantic_write_prompt
    assert "target.note_type" not in semantic_write_prompt
    assert "apply_to=one" not in semantic_write_prompt
    assert 'selection.self_target="self"' not in semantic_write_prompt
    assert "If SELF participates but is not the owner" not in semantic_write_prompt
    assert "primary topic of the proposition" in prompt.lower()
    assert "rather than mention order, grammatical role alone" not in prompt.lower()
    assert "neither grammatical role nor mention order alone determines ownership" in prompt.lower()
    assert "possession does not select SELF" in prompt
    assert "Use `entity` for a directly named identity" in semantic_write_prompt
    assert (
        "Set `entity=null` only when the requested selection itself is a candidate set, generic class, or genuinely ambiguous referent"
        in semantic_write_prompt
    )
    assert "NoteSchema `filters` for declared property constraints" in semantic_write_prompt
    assert (
        "when an existing canonical link establishes the selected identity" in semantic_write_prompt
    )
    assert (
        "Preserve every newly asserted relation that is part of the new claim"
        in semantic_write_prompt
    )
    assert (
        "omit a relation used only as identifying context for a different new assertion"
        in semantic_write_prompt.lower()
    )
    assert (
        "Core checks property values or canonical links and resolves matches"
        in semantic_write_prompt
    )
    assert "These selectors express constraints, not resolved candidates" in semantic_write_prompt
    assert (
        "If both a property constraint and link relation are independently material"
        in semantic_write_prompt
    )
    assert (
        "A clearly typed missing identity may be created empty only after Core searches"
        not in semantic_write_prompt
    )
    reference_schema = request_plan_json_schema(schema)["properties"]["actions"]["items"]["anyOf"][
        2
    ]["properties"]["units"]["items"]["properties"]["references"]["items"]
    assert reference_schema["required"] == ["selection", "role", "mention"]
    assert reference_schema["properties"]["mention"]["minLength"] == 1
    assert "target_index" not in reference_schema["properties"]
    selection_schema = reference_schema["properties"]["selection"]
    assert selection_schema["required"] == [
        "entity",
        "query",
        "type",
        "type_explicit",
        "filters",
        "relational_reference",
        "self_target",
    ]
    assert selection_schema["properties"]["type_explicit"]["type"] == "boolean"
    assert "link_scope" not in selection_schema["properties"]
    assert selection_schema["properties"]["self_target"] == {
        "anyOf": [
            {"type": "null"},
            {"type": "string", "enum": ["self"]},
        ]
    }
    direct_branches = request_plan_json_schema(schema)["properties"]["actions"]["items"]["anyOf"][
        0
    ]["properties"]["plan"]["properties"]["relational_reference"]["anyOf"]
    assert direct_branches[0] == {"type": "null"}
    assert direct_branches[1]["properties"]["source_kind"]["enum"] == ["self"]
    assert direct_branches[1]["properties"]["source_query"]["type"] == "null"
    assert direct_branches[2]["properties"]["source_kind"]["enum"] == ["existing"]
    assert direct_branches[2]["properties"]["source_query"]["type"] == "string"

    relational_branches = selection_schema["properties"]["relational_reference"]["anyOf"]
    assert relational_branches[0] == {"type": "null"}
    assert {
        branch["properties"]["source_kind"]["enum"][0] for branch in relational_branches[1:]
    } == {
        "self",
        "existing",
    }
    assert all(
        branch["properties"]["members"]["enum"] == ["one"] for branch in relational_branches[1:]
    )
    self_branch = next(
        branch
        for branch in relational_branches[1:]
        if branch["properties"]["source_kind"]["enum"] == ["self"]
    )
    existing_branch = next(
        branch
        for branch in relational_branches[1:]
        if branch["properties"]["source_kind"]["enum"] == ["existing"]
    )
    assert self_branch["properties"]["source_query"]["type"] == "null"
    assert "null only for SELF" in self_branch["properties"]["source_query"]["description"]
    assert existing_branch["properties"]["source_query"]["type"] == "string"
    assert (
        "whose relationship evidence is used"
        in existing_branch["properties"]["source_query"]["description"]
    )
    assert "members=one" in prompt
    assert "represent that owner once as `target`" in prompt.lower()
    assert (
        "a calendar-managed target changes storage location, not semantic ownership"
        in prompt.lower()
    )


def test_relational_reference_distinguishes_source_from_selected_identity(schema: dict) -> None:
    """Expose the source/target distinction in every active schema path and planner prompt."""
    prompt = render_request_planner_prompt(schema, CONTEXT)
    plan_schema = request_plan_json_schema(schema)
    actions = plan_schema["properties"]["actions"]["items"]["anyOf"]
    direct_branches = actions[0]["properties"]["plan"]["properties"]["relational_reference"][
        "anyOf"
    ]
    direct_relation = direct_branches[2]["properties"]
    nested_relation = actions[2]["properties"]["units"]["items"]["properties"]["references"][
        "items"
    ]["properties"]["selection"]["properties"]["relational_reference"]["anyOf"][2]["properties"]

    for relation in (direct_relation, nested_relation):
        assert "relationship evidence is used" in relation["source_query"]["description"]
        assert (
            "linked target or a note linking to the anchor" in relation["reference"]["description"]
        )
    assert direct_branches[1]["properties"]["source_kind"]["enum"] == ["self"]
    assert direct_branches[1]["properties"]["source_query"]["type"] == "null"
    assert direct_branches[2]["properties"]["source_kind"]["enum"] == ["existing"]
    assert direct_branches[2]["properties"]["source_query"]["type"] == "string"
    assert "anchor in `source_query` and the sought member in `reference`" in prompt
    assert (
        "Preserve anchor/member roles even when canonical links point toward the anchor rather than away from it"
        in prompt
    )

    direct_schema = actions[0]["properties"]["plan"]["properties"]["relational_reference"]
    base = {"reference": "member", "members": "one"}
    assert schema_accepts({**base, "source_kind": "self", "source_query": None}, direct_schema)
    assert schema_accepts(
        {**base, "source_kind": "existing", "source_query": "source note"}, direct_schema
    )
    assert not schema_accepts(
        {**base, "source_kind": "self", "source_query": "source note"}, direct_schema
    )
    assert not schema_accepts(
        {**base, "source_kind": "existing", "source_query": None}, direct_schema
    )


def test_fact_reference_cannot_select_its_own_unit_target(schema: dict) -> None:
    """Fail closed when a model redundantly turns the write subject into a fact reference."""
    target_query = "mi hijo mayor"
    relation = {
        "reference": target_query,
        "source_kind": "self",
        "source_query": None,
        "members": "one",
    }
    raw_unit = schema_unit(
        target_query,
        note_type="person",
        facts=["{{ref:0}} fue al cine."],
        references=[
            {
                "selection": reference_selection(
                    target_query,
                    note_type="person",
                    relational_reference=relation,
                ),
                "role": "subject",
                "mention": target_query,
            }
        ],
    )
    raw_unit["target"]["relational_reference"] = relation
    payload = provider_output(planner_output(write(raw_unit)))

    assert schema_accepts(payload, planner_result_json_schema(schema))
    assert schema_accepts(payload, compact_planner_result_json_schema(schema))
    with pytest.raises(RequestPlanningError, match="cannot select its own") as raised:
        validate_planner_result(payload["result"], schema)
    assert raised.value.validation_stage is PlannerValidationStage.KNOWLEDGE_UNIT
    assert raised.value.validation_code is PlannerValidationCode.INVALID_REFERENCE


def test_semantic_reference_selection_lowers_to_internal_lookup_unit(schema: dict) -> None:
    """Let the provider describe what to search while Core owns mechanical target indexes."""
    plan = validate_request_plan(
        output(
            write(
                unit(
                    "mi hijo mayor",
                    note_type="person",
                    facts=["Fue al cine con {{ref:0}}."],
                    references=[
                        {
                            "selection": reference_selection(
                                "la amiga que vive en Lyon", note_type="person"
                            ),
                            "role": "companion",
                            "mention": "la amiga que vive en Lyon",
                        }
                    ],
                )
            )
        ),
        schema,
    )
    action = plan.actions[0]
    assert isinstance(action, WriteAction)
    assert len(action.units) == 2
    assert action.units[0].references[0].target_index == 1
    assert action.units[0].references[0].selection is None
    lookup = action.units[1]
    assert lookup.reference_lookup_only is True
    assert lookup.target.query == "la amiga que vive en Lyon"
    assert lookup.target.type == "person"
    assert lookup.facts == ()


def test_relational_reference_selection_lowers_to_bounded_lookup_unit(schema: dict) -> None:
    """Preserve one bounded relation anchor when a fact reference needs member disambiguation."""
    query = "la persona de la cena que trabaja en Airbus Test"
    plan = validate_request_plan(
        output(
            write(
                unit(
                    "mi hija mayor",
                    note_type="person",
                    facts=["Va al parque con {{ref:0}}."],
                    references=[
                        {
                            "selection": reference_selection(
                                query,
                                note_type="person",
                                relational_reference={
                                    "reference": "las personas de la cena",
                                    "source_kind": "existing",
                                    "source_query": "la cena",
                                    "members": "one",
                                },
                            ),
                            "role": "companion",
                            "mention": query,
                        }
                    ],
                )
            )
        ),
        schema,
    )

    action = plan.actions[0]
    assert isinstance(action, WriteAction)
    assert len(action.units) == 2
    lookup = action.units[1]
    assert lookup.reference_lookup_only is True
    assert lookup.target.query == query
    assert lookup.target.relational_reference is not None
    assert lookup.target.relational_reference.source_query == "la cena"
    assert lookup.target.relational_reference.members == "one"


def test_fact_reference_rejects_complete_relational_member_set(schema: dict) -> None:
    """Require every fact marker to bind one canonical note rather than an implicit member set."""
    raw = output(
        write(
            unit(
                "Cloe",
                note_type="person",
                facts=["Fue con {{ref:0}}."],
                references=[
                    {
                        "selection": reference_selection(
                            "todos los de la cena",
                            relational_reference={
                                "reference": "todos los de la cena",
                                "source_kind": "existing",
                                "source_query": "la cena",
                                "members": "complete_set",
                            },
                        ),
                        "role": "companions",
                        "mention": "todos los de la cena",
                    }
                ],
            )
        )
    )

    with pytest.raises(RequestPlanningError, match="must select one identity"):
        validate_request_plan(raw, schema)

    provider_payload = provider_output(
        planner_output(
            write(
                schema_unit(
                    "Cloe",
                    note_type="person",
                    facts=["Fue con {{ref:0}}."],
                    references=raw["actions"][0]["units"][0]["references"],
                )
            )
        )
    )
    assert not schema_accepts(provider_payload, planner_result_json_schema(schema))
    assert not schema_accepts(provider_payload, compact_planner_result_json_schema(schema))


def test_semantic_reference_reuses_matching_same_request_target(schema: dict) -> None:
    """Preserve same-request dependency semantics without exposing unit indexes to the model."""
    plan = validate_request_plan(
        output(
            write(
                unit(
                    "Project brief",
                    note_type="document",
                    facts=["Bought {{ref:0}}."],
                    references=[
                        {
                            "selection": reference_selection(
                                "Faro", entity="Faro", note_type="project"
                            ),
                            "role": "project",
                            "mention": "Faro",
                        }
                    ],
                ),
                unit(
                    "Faro",
                    entity="Faro",
                    note_type="project",
                    facts=[],
                ),
            )
        ),
        schema,
    )
    action = plan.actions[0]
    assert isinstance(action, WriteAction)
    assert len(action.units) == 2
    assert action.units[0].references[0].target_index == 1
    assert action.units[1].reference_lookup_only is False


def test_prompt_explains_semantic_atomicity_not_punctuation_segmentation(schema: dict) -> None:
    """Keep coherent explanations together while separating independent same-sentence facts."""
    prompt = render_request_planner_prompt(schema, CONTEXT)
    assert "at most one new fact" in prompt


def test_dynamic_capabilities_reflect_schema_changes_and_controlled_tags(schema: dict) -> None:
    """Render caller schema fields and the controlled tag registry without static values."""
    pytest.skip("Retired controlled tag registry")
    changed = deepcopy(schema)
    changed["types"][0]["properties"].append(
        {
            "id": "source_year",
            "value_type": "integer",
            "required": False,
            "description": "Year supplied by the source.",
            "filterable": True,
        }
    )
    prompt = render_request_planner_prompt(changed, CONTEXT)
    retrieval_json = prompt.split(
        "Planner retrieval/selection capabilities (derived dynamically from the canonical schema):\n\n",
        1,
    )[1].split("\n\nPlanner writable", 1)[0]
    capabilities = json.loads(retrieval_json)
    assert capabilities["filters"]["source_year"]["operators"] == [
        "eq",
        "in",
        "gt",
        "gte",
        "lt",
        "lte",
    ]
    assert capabilities["filters"]["tags"]["controlled_values"] == sorted(
        tag["id"] for tag in schema["tags"]
    )


def test_synthetic_new_type_property_flows_through_schema_and_validation(schema: dict) -> None:
    """Prove a novel type/property needs no production branch when semantics are already supported."""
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
                    "filterable": True,
                }
            ],
        }
    )
    plan = validate_request_plan(
        output(
            write(
                unit(
                    "our car",
                    note_type="car",
                    properties=[prop("registration_number", "1234-ABC")],
                    facts=[],
                )
            )
        ),
        changed,
    )
    item = plan.actions[0].units[0]  # type: ignore[union-attr]
    assert item.properties[0].field == "registration_number"
    request_schema = request_plan_json_schema(changed)
    serialized = json.dumps(request_schema)
    assert "registration_number" in serialized and '"car"' in serialized


def test_openai_boundary_uses_sol_low_structured_output_and_store_false(schema: dict) -> None:
    """Send the approved production configuration through an injected no-network fake client."""
    calls: list[dict] = []

    def create(**kwargs: object) -> SimpleNamespace:
        calls.append(kwargs)
        return SimpleNamespace(
            id="resp_test",
            status="completed",
            incomplete_details=None,
            output_text=json.dumps(provider_output(planner_output(retrieve("Odyssey")))),
            usage=SimpleNamespace(input_tokens=11, output_tokens=3),
        )

    planner = OpenAIRequestPlanner(
        SimpleNamespace(responses=SimpleNamespace(create=create)), schema, CONTEXT
    )
    assert planner.plan("¿Qué tengo apuntado sobre Odyssey?").actions
    assert planner.last_usage == {"input_tokens": 11, "output_tokens": 3}
    assert calls[0]["model"] == PLANNER_MODEL
    assert calls[0]["reasoning"] == {"effort": PLANNER_REASONING_EFFORT}
    assert calls[0]["store"] is False
    assert calls[0]["max_output_tokens"] == PLANNER_MAX_OUTPUT_TOKENS == 4096
    assert calls[0]["text"]["format"]["strict"] is True  # type: ignore[index]
    result_schema = calls[0]["text"]["format"]["schema"]  # type: ignore[index]
    result_union = result_schema["properties"]["result"]["anyOf"]
    actions_schema = result_union[0]["properties"]["actions"]
    write_schema = actions_schema["items"]["anyOf"][2]
    unit_schema = write_schema["properties"]["units"]["items"]
    assert write_schema["properties"]["kind"] == {"type": "string", "enum": ["write"]}
    assert set(unit_schema["required"]) == {
        "target",
        "occurrence_date",
        "cardinality",
        "destination_type",
        "intent",
        "properties",
        "tag_changes",
        "facts",
        "references",
    }
    assert "subject" not in unit_schema["properties"]
    assert planner.last_attempt_count == 1
    assert planner.last_response_id == "resp_test"
    assert planner.last_provider_status == "completed"
    assert planner.last_parse_status == "succeeded"
    assert planner.last_result_kind == "plan"
    assert planner.last_result_counts["actions"] == 1  # type: ignore[index]


def test_openai_boundary_reports_bounded_write_structure(schema: dict) -> None:
    """Count validated write structure without retaining its knowledge content."""

    def create(**_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(
            id="resp_write_counts",
            status="completed",
            incomplete_details=None,
            output_text=json.dumps(
                provider_output(
                    planner_output(
                        write(unit("Marta", facts=["Marta works at Thales."])),
                        {"kind": "delegate", "request": "Translate this fact.", "selection": None},
                    )
                )
            ),
            usage=None,
        )

    planner = OpenAIRequestPlanner(
        SimpleNamespace(responses=SimpleNamespace(create=create)), schema, CONTEXT
    )

    assert planner.plan("Remember that Marta works at Thales and translate it.").actions
    assert planner.last_result_counts == {
        "actions": 2,
        "units": 1,
        "properties": 0,
        "tag_changes": 0,
        "facts": 1,
        "references": 0,
        "filters": 0,
        "limitations": 0,
    }


def test_openai_boundary_reports_only_managed_resource_selection_metadata(schema: dict) -> None:
    """Expose validated Calendar selection shape without query, prompt, or note content."""

    def create(**_kwargs: object) -> SimpleNamespace:
        return SimpleNamespace(
            id="resp_calendar_metadata",
            status="completed",
            incomplete_details=None,
            output_text=json.dumps(
                provider_output(planner_output(retrieve("2026-08-21", date_scope="2026-08-21")))
            ),
            usage=None,
        )

    planner = OpenAIRequestPlanner(
        SimpleNamespace(responses=SimpleNamespace(create=create)), schema, CONTEXT
    )

    assert planner.plan("¿Qué anoté ayer?").actions
    assert planner.last_result_metadata == {
        "application_resource_selections": ["calendar:calendar_day:retrieve"],
        "date_scoped_application_reads": 1,
        "exact_date_keyed_application_reads": 1,
    }
    assert "2026-08-21" not in json.dumps(planner.last_result_metadata)


def test_deep_provider_write_shape_locates_self_loss_without_retaining_content(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Expose pre-lowering SELF counts only in guarded deep mode, without provider text."""
    result = {
        "actions": [
            {
                "kind": "write",
                "operations": [
                    {
                        "facts": [
                            {
                                "parts": [
                                    {"kind": "literal", "text": "Ayer entregué "},
                                    {
                                        "kind": "identity",
                                        "text": "yo",
                                        "identity": {"binding": "self"},
                                    },
                                    {
                                        "kind": "identity",
                                        "text": "Inés",
                                        "identity": {"binding": "described"},
                                    },
                                ]
                            }
                        ]
                    }
                ],
            }
        ]
    }

    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    assert _deep_provider_write_shape(result) == [
        {"fact_count": 1, "identity_part_count": 2, "self_identity_part_count": 1}
    ]
    rendered = json.dumps(_deep_provider_write_shape(result))
    assert "Inés" not in rendered and "Ayer" not in rendered

    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "diagnostic")
    assert _deep_provider_write_shape(result) == []
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.delenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE")
    assert _deep_provider_write_shape(result) == []


@pytest.mark.parametrize("input_text", ["Bdbd", "asdfgh", "???"])
def test_planner_result_supports_closed_nonsense_clarification(
    input_text: str, schema: dict
) -> None:
    """Keep incident-correlated and ordinary nonsense inputs on a non-executing outcome."""
    payload = {
        "outcome": "CLARIFY",
        "actions": None,
        "limitations": None,
        "clarification_code": "UNRECOGNIZED_REQUEST",
        "presentation_intent": None,
    }

    result = validate_planner_result(payload, schema)

    assert isinstance(result, PlannerClarification)
    assert result.code == "UNRECOGNIZED_REQUEST"
    assert PLANNER_CLARIFICATION_CODES == (
        "UNRECOGNIZED_REQUEST",
        "AMBIGUOUS_REFERENCE",
        "UNREPRESENTABLE_REQUEST",
    )
    assert input_text  # The model-choice behavior remains a future live-evidence gate.


def test_ambiguous_planner_result_is_terminal_clarification(schema: dict) -> None:
    """Represent understood but ambiguous selection separately from unavailable meaning."""
    payload = {
        "outcome": "CLARIFY",
        "actions": None,
        "limitations": None,
        "clarification_code": "AMBIGUOUS_REFERENCE",
        "presentation_intent": None,
    }

    result = validate_planner_result(payload, schema)

    assert result == PlannerClarification("AMBIGUOUS_REFERENCE")
    assert "AMBIGUOUS_REFERENCE" in json.dumps(planner_result_json_schema(schema))


def test_planner_result_schema_is_closed_and_discriminated(schema: dict) -> None:
    """Expose PLAN and CLARIFY without allowing an ambiguous empty RequestPlan convention."""
    result_schema = planner_result_json_schema(schema)

    assert result_schema["type"] == "object"
    assert "anyOf" not in result_schema  # OpenAI Structured Outputs forbids root-level anyOf.
    assert result_schema["additionalProperties"] is False
    assert result_schema["required"] == ["result"]
    result_union = result_schema["properties"]["result"]
    assert len(result_union["anyOf"]) == 2
    for branch in result_union["anyOf"]:
        assert branch["type"] == "object"
        assert branch["additionalProperties"] is False
        assert "outcome" in branch["required"]
    invalid_plan = {
        "outcome": "PLAN",
        "actions": None,
        "limitations": [],
        "clarification_code": "UNRECOGNIZED_REQUEST",
    }
    with pytest.raises(RequestPlanningError, match="PLAN must"):
        validate_planner_result(invalid_plan, schema)

    invalid_clarification = {
        "outcome": "CLARIFY",
        "actions": [retrieve("Odyssey")],
        "limitations": [],
        "clarification_code": "UNRECOGNIZED_REQUEST",
    }
    with pytest.raises(RequestPlanningError, match="CLARIFY must"):
        validate_planner_result(invalid_clarification, schema)


def test_compact_planner_schema_preserves_all_current_result_shapes(schema: dict) -> None:
    """Share Structured Outputs subtrees without broadening the validated planner language."""
    compact = compact_planner_result_json_schema(schema)
    read = provider_output(planner_output(retrieve("Odyssey")))
    write_plan = provider_output(planner_output(write(schema_unit("Marta"))))
    mixed = provider_output(planner_output(retrieve("Odyssey"), write(schema_unit("Marta"))))
    clarify = provider_output(
        {
            "outcome": "CLARIFY",
            "actions": None,
            "limitations": None,
            "clarification_code": "UNRECOGNIZED_REQUEST",
            "presentation_intent": None,
        }
    )
    assert all(schema_accepts(payload, compact) for payload in (read, write_plan, mixed, clarify))
    assert not schema_accepts(
        provider_output(
            {
                "outcome": "CLARIFY",
                "actions": [],
                "limitations": None,
                "clarification_code": "UNRECOGNIZED_REQUEST",
                "presentation_intent": None,
            }
        ),
        compact,
    )
    assert "filter_array" in compact["$defs"]
    assert compact["$defs"]["retrieve_action"]["properties"]["plan"] == {
        "$ref": "#/$defs/single_retrieval_selection"
    }
    assert compact["$defs"]["single_retrieval_selection"]["properties"]["collection_subject"] == {
        "type": "null"
    }
    assert compact["$defs"]["single_retrieval_selection"]["properties"]["link_scope"] == {
        "type": "null"
    }


def test_provider_schema_matches_local_semantic_set_selection_modes(schema: dict) -> None:
    """Admit a collection query and reject direct authority in either provider schema."""
    inline = planner_result_json_schema(schema)
    compact = compact_planner_result_json_schema(schema)
    semantic = selection("¿Quiénes son las personas de mi familia?")
    semantic.pop("semantic_set")
    semantic.pop("type_explicit")
    semantic["collection_subject"] = "query"
    valid_semantic = provider_output(
        planner_output({"kind": "retrieve", "result_shape": "collection", "plan": semantic})
    )
    ordinary = provider_output(planner_output(retrieve("Marta")))

    assert all(schema_accepts(payload, inline) for payload in (ordinary, valid_semantic))
    assert all(schema_accepts(payload, compact) for payload in (ordinary, valid_semantic))
    validated = validate_request_plan(
        output({"kind": "retrieve", "result_shape": "collection", "plan": semantic}), schema
    )
    assert validated.actions[0].result_shape == "collection"

    semantic_filters = inline["properties"]["result"]["anyOf"][0]["properties"]["actions"]["items"][
        "anyOf"
    ][1]["properties"]["plan"]["properties"]["filters"]
    assert semantic_filters["type"] == "array"
    assert isinstance(semantic_filters["items"], dict)
    assert semantic_filters["maxItems"] == 0

    conflicts = []
    for field, value in (
        ("entity", "Marta"),
        ("self_target", "self"),
        ("link_scope", {"anchor": selection("Marta"), "direction": "outgoing", "max_depth": 1}),
        ("filters", [{"field": "type", "op": "eq", "value": "person"}]),
        (
            "relational_reference",
            {
                "reference": "mi familia",
                "source_kind": "self",
                "source_query": None,
                "members": "one",
            },
        ),
    ):
        invalid = deepcopy(semantic)
        invalid[field] = value
        payload = provider_output(
            planner_output({"kind": "retrieve", "result_shape": "collection", "plan": invalid})
        )
        conflicts.append((payload, invalid))

    for payload, invalid in conflicts:
        assert not schema_accepts(payload, inline)
        assert not schema_accepts(payload, compact)
        with pytest.raises(RequestPlanningError):
            validate_request_plan(
                output({"kind": "retrieve", "result_shape": "collection", "plan": invalid}),
                schema,
            )

    write_target = schema_unit("Marta")
    write_target["target"] = semantic_set_selection("¿Quién es mi familia?")
    write_payload = provider_output(planner_output({"kind": "write", "units": [write_target]}))
    delegate_payload = provider_output(
        planner_output(
            {"kind": "delegate", "request": "compare", "selection": write_target["target"]}
        )
    )
    for payload in (write_payload, delegate_payload):
        assert not schema_accepts(payload, inline)
        assert not schema_accepts(payload, compact)


def test_provider_array_schemas_always_define_items(schema: dict) -> None:
    """Keep strict provider schemas compatible with Structured Outputs array requirements."""
    for provider_schema in (
        planner_result_json_schema(schema),
        compact_planner_result_json_schema(schema),
        luna_experimental_result_json_schema(schema),
    ):
        assert_all_array_schemas_define_items(provider_schema)


def test_luna_structured_output_unions_inline_closed_object_branches(schema: dict) -> None:
    """Keep every strict union branch directly acceptable to the provider schema subset."""
    provider_schema = luna_experimental_result_json_schema(schema)

    def inspect(value: Any) -> None:
        if isinstance(value, dict):
            if "$ref" in value:
                assert set(value) == {"$ref"}
            if value.get("type") == "object" or ("properties" in value and "required" in value):
                assert value.get("type") == "object"
                assert value.get("additionalProperties") is False
                assert set(value.get("required", [])) == set(value.get("properties", {}))
            if "anyOf" in value:
                assert isinstance(value["anyOf"], list)
                for branch in value["anyOf"]:
                    assert not (isinstance(branch, dict) and "$ref" in branch)
                    if isinstance(branch, dict) and "properties" in branch:
                        assert branch.get("type") == "object"
                        assert branch.get("additionalProperties") is False
                        assert set(branch.get("required", [])) == set(branch["properties"])
            reference = value.get("$ref")
            if reference is not None:
                assert isinstance(reference, str) and reference.startswith("#/$defs/")
                assert reference.removeprefix("#/$defs/") in provider_schema["$defs"]
            for child in value.values():
                inspect(child)
        elif isinstance(value, list):
            for child in value:
                inspect(child)

    inspect(provider_schema)
    assert len(provider_schema["properties"]["result"]["anyOf"]) == 3
    assert schema_accepts(provider_output(planner_output(retrieve("Odyssey"))), provider_schema)
    assert schema_accepts(
        {
            "result": {
                "outcome": "ESCALATE",
                "actions": None,
                "limitations": None,
                "clarification_code": None,
            }
        },
        provider_schema,
    )


def test_context_payload_is_not_a_planner_result(schema: dict) -> None:
    """Recent conversation is planner input, never a third executable result outcome."""
    with pytest.raises(RequestPlanningError):
        validate_planner_result(
            {
                "outcome": "CONTEXT_NEEDED",
                "actions": None,
                "limitations": None,
                "clarification_code": None,
                "context": {"source": "personal_knowledge", "hint": "x"},
            },
            schema,
        )


@pytest.mark.parametrize(
    "payload",
    [
        {
            "outcome": "PLAN",
            "actions": [retrieve("Marta")],
            "limitations": [],
            "clarification_code": "UNRECOGNIZED_REQUEST",
        },
        {"outcome": "PLAN", "actions": None, "limitations": [], "clarification_code": None},
        {
            "outcome": "PLAN",
            "actions": [retrieve("Marta")],
            "limitations": None,
            "clarification_code": None,
        },
        {
            "outcome": "CLARIFY",
            "actions": [retrieve("Marta")],
            "limitations": None,
            "clarification_code": "UNRECOGNIZED_REQUEST",
            "presentation_intent": None,
        },
        {
            "outcome": "CLARIFY",
            "actions": None,
            "limitations": [],
            "clarification_code": "UNRECOGNIZED_REQUEST",
        },
        {
            "outcome": "CLARIFY",
            "actions": None,
            "limitations": None,
            "clarification_code": None,
        },
        {
            "outcome": "CLARIFY",
            "actions": None,
            "limitations": None,
            "clarification_code": "UNSUPPORTED_CODE",
        },
    ],
)
def test_planner_result_schema_rejects_local_invalid_envelope_states(
    schema: dict, payload: dict
) -> None:
    """Make every locally invalid PLAN/CLARIFY field combination provider-schema invalid too."""
    result_schema = planner_result_json_schema(schema)
    assert not schema_accepts(provider_output(payload), result_schema)
    with pytest.raises(RequestPlanningError):
        validate_planner_result(payload, schema)


@pytest.mark.parametrize(
    "payload",
    [
        planner_output(retrieve("Marta")),
        {
            "outcome": "CLARIFY",
            "actions": None,
            "limitations": None,
            "clarification_code": "UNRECOGNIZED_REQUEST",
            "presentation_intent": None,
        },
    ],
)
def test_planner_result_schema_and_local_validator_accept_closed_outcomes(
    schema: dict, payload: dict
) -> None:
    """Keep representative PLAN and CLARIFY envelopes aligned across both boundaries."""
    assert schema_accepts(provider_output(payload), planner_result_json_schema(schema))
    assert validate_planner_result(payload, schema)


@pytest.mark.parametrize(
    "payload",
    [
        planner_output(retrieve("Marta")),
        planner_output(write(schema_unit("Marta", facts=["Marta works at Thales."]))),
        planner_output(
            {"kind": "delegate", "request": "Translate my Marta note.", "selection": None}
        ),
        planner_output(
            retrieve("Marta"),
            write(schema_unit("Marta", facts=["Marta works at Thales."])),
        ),
    ],
)
def test_planner_result_schema_preserves_valid_nested_action_contracts(
    schema: dict, payload: dict
) -> None:
    """Leave retrieval, write, delegation, and mixed action schemas beneath PLAN unchanged."""
    assert schema_accepts(provider_output(payload), planner_result_json_schema(schema))
    assert isinstance(validate_planner_result(payload, schema), RequestPlan)


@pytest.mark.parametrize("intent", ["answer", "note_set", "answer_and_note_set"])
def test_presentation_intent_is_closed_and_note_sets_require_one_direct_retrieval(
    schema: dict, intent: str
) -> None:
    """Keep presentation separate from existing retrieval/write planning authority."""
    plan = validate_request_plan(
        {"actions": [retrieve("Marta")], "limitations": [], "presentation_intent": intent}, schema
    )
    assert plan.presentation_intent == intent
    with pytest.raises(RequestPlanningError, match="Note-set presentation"):
        validate_request_plan(
            {
                "actions": [write(schema_unit("Marta", facts=["x"]))],
                "limitations": [],
                "presentation_intent": "note_set",
            },
            schema,
        )


@pytest.mark.parametrize(
    ("action", "kind"),
    [
        (retrieve("Marta"), "retrieve"),
        (write(unit("Marta", facts=["Marta works at Thales."])), "write"),
        (
            {"kind": "delegate", "request": "Translate my Marta note.", "selection": None},
            "delegate",
        ),
    ],
)
def test_planner_result_preserves_existing_action_kinds(
    action: dict, kind: str, schema: dict
) -> None:
    """Keep normal retrieval, write, and delegation distinct from clarification."""
    result = validate_planner_result(planner_output(action), schema)

    assert result.actions[0].kind == kind  # type: ignore[union-attr]


def test_incomplete_output_limit_fails_before_partial_json_parsing(schema: dict) -> None:
    """Retain bounded limit evidence while rejecting every incomplete provider response."""
    calls: list[dict] = []
    partial_output = '{"outcome":"PLAN","actions":'

    def create(**kwargs: object) -> SimpleNamespace:
        calls.append(kwargs)
        return SimpleNamespace(
            id="resp_limited",
            status="incomplete",
            incomplete_details=SimpleNamespace(reason="max_output_tokens"),
            output_text=partial_output,
            usage=SimpleNamespace(
                input_tokens=100,
                output_tokens=PLANNER_MAX_OUTPUT_TOKENS,
                output_tokens_details=SimpleNamespace(reasoning_tokens=4000),
            ),
        )

    planner = OpenAIRequestPlanner(
        SimpleNamespace(responses=SimpleNamespace(create=create)), schema, CONTEXT
    )

    with pytest.raises(RequestPlanningError, match="was not completed"):
        planner.plan("Bdbd")

    assert len(calls) == planner.last_attempt_count == 1
    assert planner.last_response_id == "resp_limited"
    assert planner.last_provider_status == "incomplete"
    assert planner.last_incomplete_reason == "max_output_tokens"
    assert planner.last_error_category == "IncompleteProviderResponse"
    assert planner.last_usage == {
        "input_tokens": 100,
        "output_tokens": 4096,
        "reasoning_tokens": 4000,
    }
    assert planner.last_output_text_chars == len(partial_output)
    assert planner.last_parse_status is None


def test_malformed_planner_json_fails_closed_with_bounded_parse_evidence(schema: dict) -> None:
    """Reject malformed completed output without retaining or executing its content."""
    raw = '{"outcome":"PLAN","actions":'
    planner = OpenAIRequestPlanner(
        SimpleNamespace(
            responses=SimpleNamespace(
                create=lambda **kwargs: SimpleNamespace(
                    id="resp_malformed",
                    status="completed",
                    incomplete_details=None,
                    output_text=raw,
                    usage=SimpleNamespace(input_tokens=12, output_tokens=7),
                )
            )
        ),
        schema,
        CONTEXT,
    )

    with pytest.raises(RequestPlanningError, match="malformed JSON"):
        planner.plan("Where does Marta work?")

    assert planner.last_attempt_count == 1
    assert planner.last_parse_status == "failed"
    assert planner.last_error_category == "MalformedPlannerJSON"
    assert planner.last_output_text_chars == len(raw)
    assert not hasattr(planner, "last_output_text")
    assert planner.last_validation_stage is None
    assert planner.last_validation_code is None


@pytest.mark.parametrize(
    ("payload", "stage", "code"),
    [
        (
            {"outcome": "PLAN", "actions": None, "limitations": [], "clarification_code": "x"},
            PlannerValidationStage.PLANNER_RESULT_ENVELOPE,
            PlannerValidationCode.INVALID_FIELDS,
        ),
        (
            planner_output(retrieve("")),
            PlannerValidationStage.SELECTION,
            PlannerValidationCode.EMPTY_QUERY,
        ),
        (
            planner_output(
                {
                    "kind": "delegate",
                    "request": "Translate this note",
                    "selection": selection(""),
                }
            ),
            PlannerValidationStage.SELECTION,
            PlannerValidationCode.EMPTY_QUERY,
        ),
        (
            {
                "outcome": "PLAN",
                "actions": [{"kind": "write", "units": []}],
                "limitations": [],
                "clarification_code": None,
            },
            PlannerValidationStage.WRITE_ACTION,
            PlannerValidationCode.INVALID_FIELDS,
        ),
        (
            planner_output(write(unit("Marta", cardinality="many"))),
            PlannerValidationStage.KNOWLEDGE_UNIT,
            PlannerValidationCode.INVALID_CARDINALITY,
        ),
        (
            planner_output(
                write(
                    unit(
                        "Marta",
                        references=[
                            {
                                "target_index": 0,
                                "role": "self",
                                "mention": "Marta",
                            }
                        ],
                        facts=["Marta {{ref:0}} has a note."],
                    )
                )
            ),
            PlannerValidationStage.WRITE_ACTION,
            PlannerValidationCode.INVALID_REFERENCE,
        ),
        (
            planner_output(write(unit("Marta", intent="record", facts=[]))),
            PlannerValidationStage.WRITE_ACTION,
            PlannerValidationCode.INVALID_MUTATION,
        ),
        (
            planner_output(
                retrieve("Where does Marta work?"),
                write(unit("", facts=["Marta works at Thales."])),
            ),
            PlannerValidationStage.SELECTION,
            PlannerValidationCode.EMPTY_QUERY,
        ),
        (
            {
                "outcome": "PLAN",
                "actions": [{"kind": "delegate", "request": "", "selection": None}],
                "limitations": [],
                "clarification_code": None,
            },
            PlannerValidationStage.DELEGATE_ACTION,
            PlannerValidationCode.EMPTY_REQUEST,
        ),
        (
            planner_output(
                write(
                    unit(
                        "Marta",
                        facts=["Marta {{ref:x}} works with Airbus."],
                        references=[{"target_index": 1, "role": "employer", "mention": "Airbus"}],
                    )
                )
            ),
            PlannerValidationStage.REFERENCE,
            PlannerValidationCode.INVALID_REFERENCE,
        ),
    ],
)
def test_local_validation_failure_retains_only_bounded_stage_and_code(
    schema: dict,
    payload: dict,
    stage: PlannerValidationStage,
    code: PlannerValidationCode,
) -> None:
    """Attribute decoded invalid output without retaining payload or request content."""
    raw = json.dumps(provider_output(payload))
    planner = OpenAIRequestPlanner(
        SimpleNamespace(
            responses=SimpleNamespace(
                create=lambda **kwargs: SimpleNamespace(
                    id="resp_invalid",
                    status="completed",
                    incomplete_details=None,
                    output_text=raw,
                    usage=SimpleNamespace(input_tokens=20, output_tokens=10),
                )
            )
        ),
        schema,
        CONTEXT,
    )

    with pytest.raises(RequestPlanningError):
        planner.plan("secret Marta request")

    assert planner.last_parse_status == "succeeded"
    assert planner.last_error_category == "LocalPlannerValidationError"
    assert planner.last_validation_stage == stage.value
    assert planner.last_validation_code == code.value
    assert planner.last_response_id == "resp_invalid"
    assert "Marta" not in repr((planner.last_validation_stage, planner.last_validation_code))
    assert not hasattr(planner, "last_output_text")


def test_local_validation_diagnostics_never_retain_payload_or_request_sentinels(
    schema: dict,
) -> None:
    """Keep rejected planner content out of every bounded planner diagnostic field."""
    sentinels = (
        "SECRET_ENTITY_SENTINEL",
        "SECRET_QUERY_SENTINEL",
        "SECRET_FACT_SENTINEL",
        "SECRET_FILTER_VALUE_SENTINEL",
    )
    payload = planner_output(
        write(
            unit(
                sentinels[1],
                entity=sentinels[0],
                note_type="person",
                filters=[{"field": "tags", "op": "contains", "value": sentinels[3]}],
                facts=[sentinels[2], sentinels[2]],
            )
        )
    )
    planner = OpenAIRequestPlanner(
        SimpleNamespace(
            responses=SimpleNamespace(
                create=lambda **kwargs: SimpleNamespace(
                    id="resp_invalid",
                    status="completed",
                    incomplete_details=None,
                    output_text=json.dumps(provider_output(payload)),
                    usage=SimpleNamespace(input_tokens=20, output_tokens=10),
                )
            )
        ),
        schema,
        CONTEXT,
    )

    with pytest.raises(RequestPlanningError):
        planner.plan("SECRET_REQUEST_SENTINEL")

    assert planner.last_validation_stage == PlannerValidationStage.KNOWLEDGE_UNIT.value
    assert planner.last_validation_code == PlannerValidationCode.INVALID_MUTATION.value
    diagnostics = repr(
        (
            planner.last_error_category,
            planner.last_validation_stage,
            planner.last_validation_code,
            planner.last_response_id,
            planner.last_provider_status,
            planner.last_parse_status,
            planner.last_result_kind,
            planner.last_result_counts,
        )
    )
    assert all(sentinel not in diagnostics for sentinel in (*sentinels, "SECRET_REQUEST_SENTINEL"))


def test_openai_boundary_returns_clarification_without_raw_text_retention(schema: dict) -> None:
    """Parse the closed clarification envelope and retain only safe result metadata."""
    raw = json.dumps(
        {
            "outcome": "CLARIFY",
            "actions": None,
            "limitations": None,
            "clarification_code": "UNRECOGNIZED_REQUEST",
        }
    )
    planner = OpenAIRequestPlanner(
        SimpleNamespace(
            responses=SimpleNamespace(
                create=lambda **kwargs: SimpleNamespace(
                    id="resp_clarify",
                    status="completed",
                    incomplete_details=None,
                    output_text=json.dumps(
                        provider_output(
                            {
                                "outcome": "CLARIFY",
                                "actions": None,
                                "limitations": None,
                                "clarification_code": "UNRECOGNIZED_REQUEST",
                            }
                        )
                    ),
                    usage=SimpleNamespace(input_tokens=20, output_tokens=10),
                )
            )
        ),
        schema,
        CONTEXT,
    )

    result = planner.plan("Bdbd")

    assert result == PlannerClarification("UNRECOGNIZED_REQUEST")
    assert planner.last_error_category is None
    assert planner.last_validation_stage is None
    assert planner.last_validation_code is None
    assert planner.last_result_kind == "clarify"
    assert planner.last_result_counts == {
        "actions": 0,
        "units": 0,
        "properties": 0,
        "tag_changes": 0,
        "facts": 0,
        "references": 0,
        "filters": 0,
        "limitations": 0,
    }
    assert planner.last_output_text_chars == len(json.dumps(provider_output(json.loads(raw))))
    assert not hasattr(planner, "last_output_text")


def test_production_planner_client_disables_sdk_automatic_retries(
    schema: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Construct the production planner with one explicit no-automatic-retry policy."""
    client = SimpleNamespace(responses=SimpleNamespace(create=lambda **kwargs: None))
    constructor_calls: list[dict] = []

    def openai(**kwargs: object) -> SimpleNamespace:
        constructor_calls.append(kwargs)
        return client

    monkeypatch.setenv("OPENAI_API_KEY", "test-only-not-a-provider-call")
    monkeypatch.setitem(sys.modules, "openai", SimpleNamespace(OpenAI=openai))

    planner = OpenAIRequestPlanner.from_environment(schema, CONTEXT)

    assert planner._client is client
    assert constructor_calls == [{"max_retries": PLANNER_AUTOMATIC_RETRIES}]
    assert PLANNER_AUTOMATIC_RETRIES == 0


def test_transport_failure_is_one_bounded_planner_attempt(schema: dict) -> None:
    """Expose one failed attempt without an application retry loop or response payload."""
    calls = 0

    def create(**_kwargs: object) -> None:
        nonlocal calls
        calls += 1
        raise TimeoutError("synthetic transport failure")

    planner = OpenAIRequestPlanner(
        SimpleNamespace(responses=SimpleNamespace(create=create)), schema, CONTEXT
    )

    with pytest.raises(RequestPlanningError, match="provider call failed"):
        planner.plan("Where does Marta work?")

    assert calls == planner.last_attempt_count == 1
    assert planner.last_response_id is None
    assert planner.last_usage is None
    assert planner.last_error_category == "TimeoutError"


def test_request_plan_schema_uses_supported_enum_discriminators(schema: dict) -> None:
    """Keep Structured Outputs action discriminators in the established compatible subset."""
    request_schema = request_plan_json_schema(schema)

    def contains_key(value: object, key: str) -> bool:
        """Find one unsupported schema keyword recursively without a schema library."""
        if isinstance(value, dict):
            return key in value or any(contains_key(item, key) for item in value.values())
        if isinstance(value, list):
            return any(contains_key(item, key) for item in value)
        return False

    action_variants = request_schema["properties"]["actions"]["items"]["anyOf"]
    assert request_schema["properties"]["actions"]["minItems"] == 1
    assert [variant["properties"]["kind"] for variant in action_variants] == [
        {"type": "string", "enum": ["retrieve"]},
        {"type": "string", "enum": ["retrieve"]},
        {"type": "string", "enum": ["write"]},
        {"type": "string", "enum": ["delegate"]},
        {"type": "string", "enum": ["guide"]},
    ]
    assert not contains_key(request_schema, "const")


def test_guide_action_keeps_support_and_independent_retrieval_in_order(schema: dict) -> None:
    """The planner contract carries help intent beside a separate ordinary READ."""
    plan = validate_request_plan(
        output(
            {"kind": "guide", "request": "Explain how Notes works."},
            retrieve("Show my saved notes"),
        ),
        schema,
    )
    assert [action.kind for action in plan.actions] == ["guide", "retrieve"]
    assert plan.actions[0].request == "Explain how Notes works."


def test_prompt_keeps_topic_ownership_and_reference_rules_generic(schema: dict) -> None:
    """Keep semantic ownership distinct from target selection and candidate scope."""
    prompt = render_request_planner_prompt(schema, CONTEXT)
    assert "primary topic of the proposition" in prompt.lower()
    assert "neither grammatical role nor mention order alone determines ownership" in prompt.lower()
    assert "minimally reformulate the fact with a concise, natural mention" in prompt.lower()
    assert "Represent that owner once as `target`" in prompt
    assert "A Calendar-managed target changes storage location, not semantic ownership" in prompt
    assert "may be created as an empty typed note" in prompt.lower()
    assert "core searches for each referenced identity before creating it" in prompt.lower()
    assert "direct_name" not in prompt
    assert "core searches for each referenced identity before creating it" in prompt.lower()
    assert (
        "one matching `{{ref:n}}` marker and reference entry for each identity participant"
        in prompt
    )
    assert (
        "Each reference entry identifies its participant with `selection`, `role`, and `mention`"
        in prompt
    )
    assert "target_index" not in prompt
    assert "use `members=one` unless one shared fact applies to the complete set" in prompt
    assert "Represent that owner once as `target`" in prompt
    assert "Keep a shared predicate as one fact on its semantic owner" in prompt
    assert "identity evidence is not a fact unless asserted as new" in prompt.lower()
    assert "Preserve every newly asserted relation that is part of the new claim" in prompt
    assert (
        "omit a relation used only as identifying context for a different new assertion" in prompt
    )
    assert "inclusive lower and upper bounds use `gte` and `lte`" in prompt
    assert "returns all matches unless the user explicitly asks for one" not in prompt
    assert (
        "Use separate operations only for an admitted correction or required auxiliary identities"
        in prompt
    )
    assert "keep `destination_type=null` except for an explicit type reclassification" in prompt
    assert (
        "For a new identity, put its supported type in the empty `record` unit's `target.type`"
        in prompt
    )
    assert "never use `destination_type` for creation or to type a participant" in prompt


def test_request_prompt_encodes_constraints_before_core_candidate_resolution(schema: dict) -> None:
    """Keep descriptive and relational selectors representable before repository lookup."""
    prompt = render_request_planner_prompt(schema, CONTEXT)

    assert (
        "Return PLAN for an interpretation representable by the actions and selectors below"
        in prompt
    )
    assert "NoteSchema `filters` for declared property constraints" in prompt
    assert "when an existing canonical link establishes the selected identity" in prompt
    assert "Core checks property values or canonical links and resolves matches" in prompt
    assert (
        "Clarify when the request remains underdetermined or its constraints cannot be represented"
        in prompt
    )
    assert "do not choose a matching note" not in prompt
    assert "direct_name" not in prompt
    assert "candidate_scope" not in prompt
    assert "target.note_type" not in prompt
    assert "apply_to=one" not in prompt


def test_write_prompt_keeps_property_selection_separate_from_relationship_anchors(
    schema: dict,
) -> None:
    """Declared property constraints select an entity; only facts bound relationship members."""
    prompt = render_semantic_write_planner_prompt(schema, CONTEXT)
    assert (
        "compare asserted values with the selected target type's declared writable properties"
        in prompt
    )
    assert "include its `set` in the same operation and retain the fact" in prompt
    assert "NoteSchema `filters` for declared property constraints" in prompt
    assert "when an existing canonical link establishes the selected identity" in prompt
    assert "Core may clarify after candidate resolution" in prompt
    assert "Relationship evidence does not authorize creating an identity" in prompt


def test_write_prompt_does_not_embed_live_gate_fixture_examples(schema: dict) -> None:
    """Keep concrete regression phrases in tests, not as production prompt patches."""
    prompt = render_request_planner_prompt(schema, CONTEXT)
    for fixture_text in ("Axel", "Denis", "Cloe", "Cena relacional de prueba", "Airbus Test"):
        assert fixture_text not in prompt


def test_production_planner_does_not_depend_on_frozen_benchmark_assets() -> None:
    """Keep production planning independent from historical benchmark files."""
    source = (ROOT / "odyssey_core" / "request_planning.py").read_text(encoding="utf-8")
    assert "benchmarks.phase14" not in source and "planner_capabilities.json" not in source


def test_tag_changes_reject_duplicate_or_conflicting_values(schema: dict) -> None:
    """Reject repeated tag values regardless of operation and preserve remove safety."""
    for changes in (
        [{"op": "add", "value": "muebles"}, {"op": "add", "value": "muebles"}],
        [{"op": "add", "value": "muebles"}, {"op": "remove", "value": "muebles"}],
    ):
        with pytest.raises(RequestPlanningError, match="Duplicate or conflicting"):
            validate_request_plan(output(write(unit("sofa", tag_changes=changes))), schema)
    with pytest.raises(RequestPlanningError, match="cannot add tags"):
        validate_request_plan(
            output(
                write(
                    unit("sofa", intent="remove", tag_changes=[{"op": "add", "value": "muebles"}])
                )
            ),
            schema,
        )


def test_singular_write_relational_reference_can_anchor_a_richer_target(schema: dict) -> None:
    """Preserve rich singular qualifiers while using a relationship only as candidate authority."""
    rich = unit(
        "mi hija a la que le gusta ver detectives de animales",
        note_type="person",
        facts=["Adora el chocolate."],
    )
    rich["target"]["relational_reference"] = {
        "reference": "mi hija",
        "source_kind": "self",
        "source_query": None,
        "members": "one",
    }
    parsed = validate_request_plan(output(write(rich)), schema)
    target = parsed.actions[0].units[0].target
    assert target.query == "mi hija a la que le gusta ver detectives de animales"
    assert target.relational_reference is not None
    assert target.relational_reference.reference == "mi hija"

    complete_set = unit("mis hijos", note_type="person", facts=["Fueron al colegio."])
    complete_set["target"]["relational_reference"] = {
        "reference": "mis hijos",
        "source_kind": "self",
        "source_query": None,
        "members": "complete_set",
    }
    parsed_complete_set = validate_request_plan(output(write(complete_set)), schema)
    parsed_target = parsed_complete_set.actions[0].units[0].target  # type: ignore[union-attr]
    assert parsed_target.query == "mis hijos"
    assert parsed_target.relational_reference is not None
    assert parsed_target.relational_reference.reference == "mis hijos"
    assert parsed_target.relational_reference.members == "complete_set"

    event_member = unit(
        "la persona de la cena relacional de prueba que trabaja en Airbus Test",
        note_type="person",
        facts=["Se ha comprado un paraguas rojo."],
    )
    event_member["target"]["relational_reference"] = {
        "reference": "las personas que estuvieron en la cena relacional de prueba",
        "source_kind": "existing",
        "source_query": "cena relacional de prueba",
        "members": "one",
    }
    parsed_event = validate_request_plan(output(write(event_member)), schema)
    event_target = parsed_event.actions[0].units[0].target
    assert event_target.entity is None
    assert event_target.relational_reference is not None
    assert event_target.relational_reference.members == "one"
    assert event_target.relational_reference.source_query == "cena relacional de prueba"


def test_semantic_set_intent_is_retrieval_only_and_legacy_plan_still_parses(schema: dict) -> None:
    """Accept the bounded intent without granting a planner canonical evidence authority."""
    semantic = {"kind": "retrieve", "plan": semantic_set_selection("¿Quién es mi familia?")}
    plan = validate_request_plan(output(semantic), schema)
    intent = plan.actions[0].plan.semantic_set
    assert intent and intent.subject_kind == "self" and intent.subject_query is None
    assert plan.actions[0].plan.relational_reference is None

    textual = semantic_set_selection("¿Qué piezas incluye mi kit?")
    textual["semantic_set"].update(
        {
            "subject_kind": "query",
            "subject_query": "mi kit de reparación",
            "member_query": "piezas",
        }
    )
    textual_intent = (
        validate_request_plan(output({"kind": "retrieve", "plan": textual}), schema)
        .actions[0]
        .plan.semantic_set
    )
    assert textual_intent and textual_intent.subject_query == "mi kit de reparación"

    textual["semantic_set"]["subject_query"] = None
    with pytest.raises(RequestPlanningError, match="semantic set is invalid"):
        validate_request_plan(output({"kind": "retrieve", "plan": textual}), schema)

    legacy = selection("Marta")
    legacy.pop("semantic_set")
    assert (
        validate_request_plan(output({"kind": "retrieve", "plan": legacy}), schema)
        .actions[0]
        .plan.semantic_set
        is None
    )

    forbidden = unit("Marta")
    forbidden["target"] = semantic_set_selection("¿Quién es mi familia?")
    with pytest.raises(RequestPlanningError, match="requires RetrieveAction"):
        validate_request_plan(output(write(forbidden)), schema)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("entity", "Marta"),
        ("self_target", "self"),
        (
            "relational_reference",
            {
                "reference": "mi familia",
                "source_kind": "self",
                "source_query": None,
                "members": "complete_set",
            },
        ),
    ],
)
def test_semantic_set_rejects_conflicting_selection_authority(
    schema: dict, field: str, value: object
) -> None:
    """Keep a multi-fact set intent separate from direct and relational retrieval contracts."""
    selected = semantic_set_selection("¿Quién es mi familia?")
    selected[field] = value

    with pytest.raises(RequestPlanningError, match="semantic set conflicts"):
        validate_request_plan(output({"kind": "retrieve", "plan": selected}), schema)


@pytest.mark.parametrize("unsafe", ["people/marta.md", "[[Marta]]", "x" * 257])
def test_semantic_set_rejects_unsafe_or_unbounded_planner_wording(
    schema: dict, unsafe: str
) -> None:
    """Never let planner wording carry a path, link, or unbounded payload into Core selection."""
    selected = semantic_set_selection("¿Quién es mi familia?")
    selected["semantic_set"]["member_query"] = unsafe

    with pytest.raises(RequestPlanningError, match="semantic set wording is unsafe"):
        validate_request_plan(output({"kind": "retrieve", "plan": selected}), schema)


@pytest.mark.parametrize(
    ("mutate", "expected_code"),
    [
        (
            lambda selected: selected["semantic_set"].pop("member_query"),
            PlannerValidationCode.INVALID_SEMANTIC_SET_FIELDS,
        ),
        (
            lambda selected: selected["semantic_set"].update(
                {"subject_kind": "self", "subject_query": "mi familia"}
            ),
            PlannerValidationCode.INVALID_SEMANTIC_SET_INVARIANT,
        ),
        (
            lambda selected: selected.update({"self_target": "self"}),
            PlannerValidationCode.SELECTION_MODE_CONFLICT,
        ),
        (
            lambda selected: selected["semantic_set"].update({"member_query": "people/marta.md"}),
            PlannerValidationCode.UNSAFE_SEMANTIC_SET_WORDING,
        ),
    ],
)
def test_semantic_set_validation_emits_safe_bounded_reason_codes(
    schema: dict, mutate, expected_code: PlannerValidationCode
) -> None:
    """Retain selection-safe reasons without retaining planner wording or exception text."""
    selected = semantic_set_selection("¿Quién es mi familia?")
    mutate(selected)

    with pytest.raises(RequestPlanningError) as raised:
        validate_request_plan(output({"kind": "retrieve", "plan": selected}), schema)

    assert raised.value.validation_stage is PlannerValidationStage.SELECTION
    assert raised.value.validation_code is expected_code


def test_selection_shape_failure_emits_safe_bounded_reason_code(schema: dict) -> None:
    """Keep generic selection-shape failures distinguishable from semantic-set failures."""
    selected = semantic_set_selection("¿Quién es mi familia?")
    selected["unexpected"] = True

    with pytest.raises(RequestPlanningError) as raised:
        validate_request_plan(output({"kind": "retrieve", "plan": selected}), schema)

    assert raised.value.validation_stage is PlannerValidationStage.SELECTION
    assert raised.value.validation_code is PlannerValidationCode.INVALID_SELECTION_FIELDS


def test_semantic_set_is_rejected_from_delegate_selection(schema: dict) -> None:
    """Do not grant a semantic-set intent to a non-retrieval specialized capability."""
    with pytest.raises(RequestPlanningError, match="semantic set requires RetrieveAction"):
        validate_request_plan(
            output(
                {
                    "kind": "delegate",
                    "request": "analiza el grupo",
                    "selection": semantic_set_selection("¿Quién es mi familia?"),
                }
            ),
            schema,
        )
