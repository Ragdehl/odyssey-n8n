"""Non-production Luna-first request-planning experiment.

This module prepares a provider boundary and validates its results.  It deliberately has no
retrieval, mutation, delegation, fallback, or action-execution capability.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from time import perf_counter
from typing import Any, Protocol

from odyssey_core.observability import (
    OperationalOutcome,
    OperationalSpan,
    SpanRecorder,
    normalize_provider_usage,
    observability_mode,
)
from odyssey_core.request_context import provider_idempotency_headers
from odyssey_core.request_planning import (
    PlannerClarification,
    PlannerValidationCode,
    PlannerValidationStage,
    RequestPlan,
    RequestPlanningError,
    WriteAction,
    _planner_result_counts,
    _planner_result_metadata,
    compact_planner_result_json_schema,
    finalize_request_plan,
    planner_result_json_schema,
    render_semantic_write_planner_prompt,
    request_plan_json_schema,
    validate_planner_result,
    validate_request_action,
)
from odyssey_core.semantic_write import (
    SemanticWriteCompileError,
    compile_semantic_write,
    decode_semantic_write_action,
    semantic_write_action_json_schema,
    semantic_write_schema_definitions,
)

LUNA_EXPERIMENT_MODEL = "gpt-5.6-luna"
LUNA_EXPERIMENT_REASONING_EFFORT = "low"
LUNA_EXPERIMENT_MAX_OUTPUT_TOKENS = 2048
LUNA_EXPERIMENT_AUTOMATIC_RETRIES = 0

_CURRENT_CONTEXT_KEYS = frozenset({"date", "time", "timezone"})
_MAX_ERROR_CHAIN_DEPTH = 5
_MAX_ERROR_TYPE_NAME_LENGTH = 120
_TEACHING_EXAMPLES_PATH = (
    Path(__file__).resolve().parents[1]
    / "benchmarks"
    / "luna_first_planner"
    / "teaching_examples_v3.json"
)


class ResponsesClient(Protocol):
    """Describe the injected subset of the OpenAI Responses client used by the planner."""

    responses: Any


@dataclass(frozen=True, slots=True)
class PlannerEscalation:
    """Represent a safe request for the established planner, with no executable content."""

    outcome: str = "ESCALATE"


ExperimentalPlannerResult = RequestPlan | PlannerClarification | PlannerEscalation


def luna_experimental_result_json_schema(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Build the strict nested PLAN/CLARIFY/ESCALATE provider schema.

    The production planner result contract is inherited unchanged and the Luna-only ESCALATE branch
    is appended. The root remains a closed object and the union stays beneath ``result`` for the
    supported Structured Outputs subset.
    """
    production_schema = compact_planner_result_json_schema(schema)
    existing_branches = production_schema["properties"]["result"]["anyOf"]
    escalate_branch = {
        "type": "object",
        "properties": {
            "outcome": {"type": "string", "enum": ["ESCALATE"]},
            "actions": {"type": "null"},
            "limitations": {"type": "null"},
            "clarification_code": {"type": "null"},
        },
        "required": ["outcome", "actions", "limitations", "clarification_code"],
        "additionalProperties": False,
    }
    definitions = deepcopy(production_schema["$defs"])
    definitions["clarify_result"]["properties"]["clarification_code"]["enum"] = [
        code
        for code in definitions["clarify_result"]["properties"]["clarification_code"]["enum"]
        if code != "UNREPRESENTABLE_REQUEST"
    ]
    semantic_definitions = semantic_write_schema_definitions(schema)
    existing_filter_array = definitions["filter_array"]
    if semantic_definitions["filter_array"] != existing_filter_array:
        raise RequestPlanningError("Semantic WRITE filter schema diverged from shared selection")
    definitions.update(semantic_definitions)
    definitions["write_action"] = semantic_write_action_json_schema()
    definitions["escalate_result"] = escalate_branch
    provider_schema = {
        "type": "object",
        "properties": {
            "result": {"anyOf": [*existing_branches, {"$ref": "#/$defs/escalate_result"}]}
        },
        "required": ["result"],
        "additionalProperties": False,
        "$defs": definitions,
    }
    return _inline_any_of_object_references(provider_schema)


def _inline_any_of_object_references(schema: dict[str, Any]) -> dict[str, Any]:
    """Inline referenced object branches in unions for strict provider schema validation.

    The Responses Structured Outputs endpoint validates every ``anyOf`` member as a closed
    object schema. Some accepted JSON Schema reference shapes are rejected when an object branch
    consists only of ``$ref`` even if its definition is closed. Keep reusable references in
    properties and arrays, and expand only references that are direct members of ``anyOf``.
    """
    definitions = schema.get("$defs")

    def visit(value: Any, active_refs: frozenset[str] = frozenset()) -> Any:
        if isinstance(value, list):
            return [visit(item, active_refs) for item in value]
        if not isinstance(value, dict):
            return value

        result: dict[str, Any] = {}
        for key, child in value.items():
            if key != "anyOf" or not isinstance(child, list):
                result[key] = visit(child, active_refs)
                continue
            branches: list[Any] = []
            for branch in child:
                if not isinstance(branch, dict) or not isinstance(branch.get("$ref"), str):
                    branches.append(visit(branch, active_refs))
                    continue
                reference = branch["$ref"]
                prefix = "#/$defs/"
                if not reference.startswith(prefix) or not isinstance(definitions, dict):
                    raise RequestPlanningError("Luna schema contains an unsupported union reference")
                target_name = reference[len(prefix):]
                target = definitions.get(target_name)
                if not isinstance(target, dict):
                    raise RequestPlanningError("Luna schema union reference is unavailable")
                if target.get("type") != "object":
                    branches.append(visit(branch, active_refs))
                    continue
                if target.get("additionalProperties") is not False:
                    raise RequestPlanningError("Luna schema union object is not closed")
                if reference in active_refs:
                    raise RequestPlanningError("Luna schema union reference is recursive")
                expanded = deepcopy(target)
                expanded.update({key: item for key, item in branch.items() if key != "$ref"})
                branches.append(visit(expanded, active_refs | {reference}))
            result[key] = branches
        return result

    return visit(schema)


def validate_luna_experimental_result(
    payload: Any, schema: Mapping[str, Any]
) -> ExperimentalPlannerResult:
    """Validate a Luna result without weakening production planner validation.

    PLAN and CLARIFY pass directly through ``validate_planner_result``. ESCALATE accepts only the
    same closed field set with three null payload fields, so it carries no action or invented user
    knowledge.
    """
    if not isinstance(payload, dict):
        raise RequestPlanningError(
            "Experimental planner result fields are invalid",
            stage=PlannerValidationStage.PLANNER_RESULT_ENVELOPE,
            code=PlannerValidationCode.INVALID_FIELDS,
        )
    if payload.get("outcome") == "CLARIFY":
        if payload.get("clarification_code") == "UNREPRESENTABLE_REQUEST":
            raise RequestPlanningError(
                "Luna must use ESCALATE for unrepresentable requests",
                stage=PlannerValidationStage.PLANNER_RESULT_ENVELOPE,
                code=PlannerValidationCode.INVALID_FIELDS,
            )
        return validate_planner_result(payload, schema)
    if payload.get("outcome") == "PLAN":
        return _validate_luna_plan(payload, schema)
    if payload.get("outcome") != "ESCALATE":
        return validate_planner_result(payload, schema)
    if set(payload) != {"outcome", "actions", "limitations", "clarification_code"}:
        raise RequestPlanningError(
            "Experimental planner result fields are invalid",
            stage=PlannerValidationStage.PLANNER_RESULT_ENVELOPE,
            code=PlannerValidationCode.INVALID_FIELDS,
        )
    if any(
        payload[field] is not None for field in ("actions", "limitations", "clarification_code")
    ):
        raise RequestPlanningError(
            "ESCALATE must carry no actions or other semantic payload",
            stage=PlannerValidationStage.PLANNER_RESULT_ENVELOPE,
            code=PlannerValidationCode.INVALID_FIELDS,
        )
    return PlannerEscalation()


def _validate_luna_plan(
    payload: Mapping[str, Any], schema: Mapping[str, Any]
) -> RequestPlan | PlannerEscalation:
    """Compile semantic writes in provider order and reuse established action/final invariants."""
    required = {"outcome", "actions", "limitations", "clarification_code"}
    if (
        not required <= set(payload)
        or set(payload) - (required | {"presentation_intent"})
        or payload["clarification_code"] is not None
        or not isinstance(payload["actions"], list)
        or not isinstance(payload["limitations"], list)
    ):
        raise RequestPlanningError(
            "Luna PLAN fields are invalid",
            stage=PlannerValidationStage.PLANNER_RESULT_ENVELOPE,
            code=PlannerValidationCode.INVALID_FIELDS,
        )
    actions = []
    for raw_action in payload["actions"]:
        try:
            if isinstance(raw_action, dict) and raw_action.get("kind") == "write":
                intent = decode_semantic_write_action(raw_action)
                actions.append(compile_semantic_write(intent, schema))
            else:
                actions.append(validate_request_action(raw_action, schema))
        except SemanticWriteCompileError as error:
            raise RequestPlanningError(
                "Luna semantic WRITE failed local compilation",
                stage=PlannerValidationStage.WRITE_ACTION,
                code=PlannerValidationCode.INVALID_MUTATION,
            ) from error
    new_fact_count = sum(
        len(unit.facts)
        for action in actions
        if isinstance(action, WriteAction)
        for unit in action.units
        if unit.intent in {"record", "amend"}
    )
    if new_fact_count > 1:
        return PlannerEscalation()
    return finalize_request_plan(
        actions,
        payload["limitations"],
        payload.get("presentation_intent", "answer"),
    )


def render_luna_experimental_prompt(
    schema: Mapping[str, Any],
    current_context: Mapping[str, str],
    *,
    teaching_examples: Sequence[Mapping[str, Any]] | None = None,
    conversation_context: Sequence[Mapping[str, str]] = (),
    size_components: dict[str, int] | None = None,
) -> str:
    """Render the Luna-specific first-pass prompt against current Core capabilities.

    Args:
        schema: Parsed canonical Odyssey note schema.
        current_context: Explicit date, time, and timezone for relative date interpretation.
        teaching_examples: Frozen examples, injectable only for deterministic tests.
        conversation_context: Bounded recent conversation continuity evidence for this pass.

    Returns:
        General safety contracts and current capability projections.

    Raises:
        RequestPlanningError: If current context is malformed.
    """
    if set(current_context) != _CURRENT_CONTEXT_KEYS or not all(
        isinstance(value, str) and value.strip() for value in current_context.values()
    ):
        raise RequestPlanningError(
            "Current context must contain non-empty date, time, and timezone"
        )
    semantic_prompt = render_semantic_write_planner_prompt(
        schema, current_context, conversation_context, size_components=size_components
    )
    if size_components is not None:
        size_components["luna_rules_examples_bytes"] = 0
    return semantic_prompt


def _complete_example_selections(result: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize frozen benchmark examples without adding them to the active planner prompt."""
    completed = deepcopy(dict(result))
    for action in completed.get("actions") or []:
        if action["kind"] == "retrieve":
            selections = [action["plan"]]
            action.setdefault(
                "result_shape",
                "collection" if action["plan"].get("semantic_set") is not None else "single",
            )
        elif action["kind"] == "write":
            selections = []
        else:
            selections = [action.get("selection")]
        for selection in selections:
            if isinstance(selection, dict):
                selection.setdefault("relational_reference", None)
                if action.get("result_shape") == "collection":
                    legacy_intent = selection.get("semantic_set")
                    selection.setdefault(
                        "collection_subject",
                        "self"
                        if isinstance(legacy_intent, dict)
                        and legacy_intent.get("subject_kind") == "self"
                        else "query",
                    )
                else:
                    selection.setdefault("collection_subject", None)
                selection.pop("semantic_set", None)
    return completed


def load_teaching_examples() -> list[dict[str, Any]]:
    """Load the frozen prompt-teaching registry from the repository."""
    try:
        payload = json.loads(_TEACHING_EXAMPLES_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise RequestPlanningError("Luna teaching examples are unavailable or malformed") from error
    if not isinstance(payload, dict) or set(payload) != {"version", "examples"}:
        raise RequestPlanningError("Luna teaching example registry is invalid")
    examples = payload["examples"]
    if not isinstance(examples, list):
        raise RequestPlanningError("Luna teaching examples must be a list")
    _validate_teaching_examples(examples)
    return examples


def _validate_teaching_examples(examples: Sequence[Mapping[str, Any]]) -> None:
    """Fail closed when prompt teaching material does not have the frozen closed shape."""
    if not examples:
        raise RequestPlanningError("Luna teaching examples must not be empty")
    seen: set[str] = set()
    for item in examples:
        if not isinstance(item, Mapping) or set(item) != {"id", "request", "result", "lesson"}:
            raise RequestPlanningError("Luna teaching example fields are invalid")
        if not all(
            isinstance(item[field], str) and item[field].strip()
            for field in ("id", "request", "lesson")
        ):
            raise RequestPlanningError("Luna teaching example text is invalid")
        if item["id"] in seen or not isinstance(item["result"], Mapping):
            raise RequestPlanningError(
                "Luna teaching examples contain a duplicate or invalid result"
            )
        seen.add(item["id"])


class OpenAILunaExperimentalPlanner:
    """Call Luna once and return only a locally validated, non-executing experiment result."""

    def __init__(
        self,
        client: ResponsesClient,
        schema: Mapping[str, Any],
        current_context: Mapping[str, str],
        monotonic: Any = perf_counter,
        *,
        teaching_examples: Sequence[Mapping[str, Any]] | None = None,
    ) -> None:
        self._client = client
        self._schema = schema
        self._current_context = current_context
        self._teaching_examples = (
            tuple(teaching_examples) if teaching_examples is not None else None
        )
        self._monotonic = monotonic
        self.model = LUNA_EXPERIMENT_MODEL
        self.reasoning_effort = LUNA_EXPERIMENT_REASONING_EFFORT
        self.max_output_tokens = LUNA_EXPERIMENT_MAX_OUTPUT_TOKENS
        self.max_retries = LUNA_EXPERIMENT_AUTOMATIC_RETRIES
        self.last_usage: dict[str, int] | None = None
        self.last_response_id: str | None = None
        self.last_provider_status: str | None = None
        self.last_spans: tuple[OperationalSpan, ...] = ()
        self.last_input_sizes: dict[str, int] | None = None
        self.last_error_category: str | None = None
        self.last_error_chain: tuple[str, ...] | None = None
        self.last_parse_status: str | None = None
        self.last_validation_stage: str | None = None
        self.last_validation_code: str | None = None
        self.last_result_kind: str | None = None
        self.last_result_counts: dict[str, int] | None = None
        self.last_result_metadata: dict[str, object] | None = None

    @classmethod
    def from_environment(
        cls,
        schema: Mapping[str, Any],
        current_context: Mapping[str, str],
        *,
        teaching_examples: Sequence[Mapping[str, Any]] | None = None,
    ) -> OpenAILunaExperimentalPlanner:
        """Construct the experimental client with automatic SDK retries disabled."""
        if not os.environ.get("OPENAI_API_KEY"):
            raise RequestPlanningError("OPENAI_API_KEY is required for Luna experiment planning")
        try:
            from openai import OpenAI
        except ImportError as error:
            raise RequestPlanningError(
                "Install the OpenAI SDK for Luna experiment planning"
            ) from error
        return cls(
            OpenAI(max_retries=LUNA_EXPERIMENT_AUTOMATIC_RETRIES),
            schema,
            current_context,
            teaching_examples=teaching_examples,
        )

    def plan(
        self, request: str, conversation_context: Sequence[Mapping[str, str]] = ()
    ) -> ExperimentalPlannerResult:
        """Make exactly one bounded Luna attempt and validate without executing its result."""
        if not isinstance(request, str) or not request.strip():
            raise RequestPlanningError("Request text must be non-empty")
        self.last_usage = None
        self.last_response_id = None
        self.last_provider_status = None
        self.last_spans = ()
        self.last_input_sizes = None
        self.last_error_category = None
        self.last_error_chain = None
        self.last_parse_status = None
        self.last_validation_stage = None
        self.last_validation_code = None
        self.last_result_kind = None
        self.last_result_counts = None
        self.last_result_metadata = None
        recorder = SpanRecorder(self._monotonic(), self._monotonic)
        input_started = self._monotonic()
        sizes: dict[str, int] = {}
        try:
            prompt = render_luna_experimental_prompt(
                self._schema,
                self._current_context,
                teaching_examples=self._teaching_examples,
                conversation_context=conversation_context,
                size_components=sizes,
            )
            output_schema = luna_experimental_result_json_schema(self._schema)
            sizes["user_request_bytes"] = len(request.encode("utf-8"))
            sizes["structured_output_schema_bytes"] = len(
                json.dumps(output_schema, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            )
        except Exception as error:
            recorder.add("input_build", input_started, OperationalOutcome.FAILED, error)
            self.last_spans = recorder.spans
            raise
        recorder.add("input_build", input_started)
        self.last_input_sizes = sizes
        provider_started = self._monotonic()
        try:
            response = self._client.responses.create(
                extra_headers=provider_idempotency_headers("planner-luna"),
                model=LUNA_EXPERIMENT_MODEL,
                reasoning={"effort": LUNA_EXPERIMENT_REASONING_EFFORT},
                store=False,
                max_output_tokens=LUNA_EXPERIMENT_MAX_OUTPUT_TOKENS,
                input=[
                    {
                        "role": "system",
                        "content": prompt,
                    },
                    {"role": "user", "content": request},
                ],
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "odyssey_luna_first_planner_result",
                        "strict": True,
                        "schema": output_schema,
                    }
                },
            )
        except Exception as error:
            recorder.add("provider", provider_started, OperationalOutcome.FAILED, error)
            self.last_spans = recorder.spans
            self.last_error_category = type(error).__name__[:120]
            self.last_error_chain = bounded_exception_type_chain(error)
            raise
        recorder.add("provider", provider_started)
        self.last_spans = recorder.spans
        self.last_usage = normalize_provider_usage(response)
        self.last_response_id = _bounded_metadata(getattr(response, "id", None))
        self.last_provider_status = _bounded_metadata(getattr(response, "status", None))
        if self.last_provider_status != "completed":
            self.last_error_category = "IncompleteProviderResponse"
            raise RequestPlanningError("Luna experiment provider response was not completed")
        parse_started = self._monotonic()
        try:
            payload = json.loads(response.output_text)
        except (AttributeError, TypeError, json.JSONDecodeError) as error:
            recorder.add("parse", parse_started, OperationalOutcome.FAILED, error)
            self.last_spans = recorder.spans
            self.last_parse_status = "failed"
            raw_output = getattr(response, "output_text", None)
            self.last_error_category = (
                "EmptyPlannerOutput"
                if not isinstance(raw_output, str) or not raw_output.strip()
                else "MalformedPlannerJSON"
            )
            raise RequestPlanningError("Luna experiment returned malformed JSON") from error
        recorder.add("parse", parse_started)
        self.last_parse_status = "succeeded"
        validation_started = self._monotonic()
        if not isinstance(payload, dict) or set(payload) != {"result"}:
            recorder.add("validate", validation_started, OperationalOutcome.FAILED)
            self.last_spans = recorder.spans
            self.last_error_category = "LocalPlannerValidationError"
            self.last_validation_stage = "PLANNER_RESULT_ENVELOPE"
            self.last_validation_code = "INVALID_FIELDS"
            raise RequestPlanningError("Luna experiment result wrapper is invalid")
        try:
            result = validate_luna_experimental_result(payload["result"], self._schema)
        except RequestPlanningError as error:
            recorder.add("validate", validation_started, OperationalOutcome.FAILED, error)
            self.last_spans = recorder.spans
            self.last_error_category = "LocalPlannerValidationError"
            self.last_validation_stage = (
                error.validation_stage.value if error.validation_stage is not None else None
            )
            self.last_validation_code = (
                error.validation_code.value if error.validation_code is not None else None
            )
            # Preserve the precise *static* Core compiler reason in bounded,
            # content-free metadata. The generic INVALID_MUTATION code alone
            # cannot distinguish an unsupported operation from a malformed
            # semantic shape. Never log the model payload or user request.
            semantic_cause = error.__cause__
            reasons: list[str] = []
            inner_metadata: dict[str, object] = {}
            for _ in range(5):
                if type(semantic_cause) is SemanticWriteCompileError:
                    # These messages are static literals defined by the
                    # compiler, never the model's untrusted text.
                    reasons.append(str(semantic_cause)[:160])
                elif isinstance(semantic_cause, RequestPlanningError):
                    inner_metadata = {
                        "inner_validation_stage": (
                            semantic_cause.validation_stage.value
                            if semantic_cause.validation_stage is not None
                            else None
                        ),
                        "inner_validation_code": (
                            semantic_cause.validation_code.value
                            if semantic_cause.validation_code is not None
                            else None
                        ),
                        "inner_validation_reason_sha256": (
                            sha256(str(semantic_cause).encode("utf-8")).hexdigest()[:16]
                        ),
                    }
                    break
                else:
                    break
                semantic_cause = semantic_cause.__cause__
            if reasons:
                self.last_result_metadata = {
                    "local_semantic_compile_reasons": reasons,
                    **inner_metadata,
                }
            raise
        recorder.add("validate", validation_started)
        self.last_spans = recorder.spans
        self.last_result_kind = (
            "escalate"
            if isinstance(result, PlannerEscalation)
            else "clarify"
            if isinstance(result, PlannerClarification)
            else "plan"
        )
        if isinstance(result, PlannerEscalation):
            self.last_result_counts = {
                "actions": 0,
                "units": 0,
                "properties": 0,
                "tag_changes": 0,
                "facts": 0,
                "references": 0,
                "filters": 0,
                "limitations": 0,
            }
            self.last_result_metadata = {
                "application_resource_selections": [],
                "date_scoped_application_reads": 0,
                "exact_date_keyed_application_reads": 0,
            }
        else:
            self.last_result_counts = _planner_result_counts(result)
            self.last_result_metadata = _planner_result_metadata(result, self._schema)
            if observability_mode() == "deep":
                self.last_result_metadata["deep_write_shape"] = _deep_provider_write_shape(
                    payload["result"]
                )
        return result


def _deep_provider_write_shape(result: Any) -> list[dict[str, int]]:
    """Count provider-declared identity parts before lowering, only for guarded synthetic traces.

    The projection deliberately excludes prompts, fact wording, identity names, and selectors. It
    lets a CLEANROOM trace distinguish an omitted SELF participant in Luna's validated semantic
    result from a loss introduced later while compiling that result into the shared Core plan.
    """
    if observability_mode() != "deep" or not isinstance(result, dict):
        return []
    actions = result.get("actions")
    if not isinstance(actions, list):
        return []
    shape: list[dict[str, int]] = []
    for action in actions:
        if not isinstance(action, dict) or action.get("kind") != "write":
            continue
        operations = action.get("operations")
        if not isinstance(operations, list):
            continue
        for operation in operations:
            if not isinstance(operation, dict):
                continue
            facts = operation.get("facts")
            if not isinstance(facts, list):
                continue
            identity_parts = 0
            self_parts = 0
            for fact in facts:
                if not isinstance(fact, dict):
                    continue
                parts = fact.get("parts")
                if not isinstance(parts, list):
                    continue
                for part in parts:
                    identity = part.get("identity") if isinstance(part, dict) else None
                    if not isinstance(identity, dict) or part.get("kind") != "identity":
                        continue
                    identity_parts += 1
                    if identity.get("binding") == "self":
                        self_parts += 1
            shape.append(
                {
                    "fact_count": len(facts),
                    "identity_part_count": identity_parts,
                    "self_identity_part_count": self_parts,
                }
            )
            if len(shape) >= 32:
                return shape
    return shape


def _bounded_metadata(value: Any, *, maximum: int = 160) -> str | None:
    """Retain a small provider identifier/status without arbitrary response content."""
    if not isinstance(value, str) or not value:
        return None
    return value[:maximum]


def bounded_exception_type_chain(error: BaseException) -> tuple[str, ...]:
    """Return a bounded, cycle-safe exception type chain without exception content.

    Prefer explicit causes, falling back to implicit contexts only when there is no cause.
    This diagnostic deliberately retains class names only: provider messages, requests, headers,
    payloads, and arbitrary exception representations never enter benchmark evidence.
    """
    chain: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and len(chain) < _MAX_ERROR_CHAIN_DEPTH:
        identity = id(current)
        if identity in seen:
            break
        seen.add(identity)
        chain.append(type(current).__name__[:_MAX_ERROR_TYPE_NAME_LENGTH])
        cause = current.__cause__
        current = cause if cause is not None else current.__context__
    return tuple(chain)


def production_result_contract_unchanged(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Expose the imported production schema only for deterministic comparison tests."""
    return planner_result_json_schema(schema)


def embedded_request_plan_contract(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Expose the exact reused RequestPlan provider contract for deterministic tests."""
    return request_plan_json_schema(schema)
