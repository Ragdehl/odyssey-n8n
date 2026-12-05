"""Provider-free P1A oracles for planner attempts and interval reconciliation."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from odyssey_core.application import _MeasuredEmbedder, _record_plan_decisions
from odyssey_core.cost_aware_planning import LunaFirstRequestPlanner
from odyssey_core.experimental_luna_planning import OpenAILunaExperimentalPlanner
from odyssey_core.observability import (
    OperationalEvidence,
    OperationalOutcome,
    OperationalSpan,
    OperationalStage,
    reconcile_duration,
)
from odyssey_core.request_planning import (
    KnowledgeReference,
    KnowledgeUnit,
    PlannerClarification,
    RequestPlan,
    RequestPlanningError,
    SELF_TARGET,
    SelectionCriteria,
    WriteAction,
)
from odyssey_runtime.serialization import operational_to_response

ROOT = Path(__file__).resolve().parents[2]
CONTEXT = {"date": "2026-09-22", "time": "20:00", "timezone": "Europe/Paris"}


class ManualClock:
    """Advance only when a fake provider performs a frozen operation."""

    def __init__(self) -> None:
        self.seconds = 0.0

    def __call__(self) -> float:
        """Return the current deterministic monotonic instant."""
        return self.seconds

    def advance_ms(self, duration_ms: float) -> None:
        """Advance one fake external call by an exact interval."""
        self.seconds += duration_ms / 1000


class FakeResponses:
    """Return one frozen Responses envelope per call without network access."""

    def __init__(self, clock: ManualClock, payload: dict, duration_ms: float, usage: dict) -> None:
        self.clock = clock
        self.payload = payload
        self.duration_ms = duration_ms
        self.usage = usage
        self.calls = 0

    def create(self, **kwargs: object) -> SimpleNamespace:
        """Advance fake provider time and expose bounded usage metadata."""
        self.calls += 1
        self.clock.advance_ms(self.duration_ms)
        return SimpleNamespace(
            id=f"resp_{self.calls}",
            status="completed",
            output_text=json.dumps({"result": self.payload}),
            usage=self.usage,
        )


def _selection(query: str) -> dict:
    """Build the frozen supported direct READ planner oracle."""
    return {
        "outcome": "PLAN",
        "actions": [
            {
                "kind": "retrieve",
                "plan": {
                    "entity": None,
                    "query": query,
                    "type": None,
                    "filters": [],
                    "link_scope": None,
                    "self_target": None,
                },
            }
        ],
        "limitations": [],
        "clarification_code": None,
        "presentation_intent": "answer",
    }


def _clarification() -> dict:
    """Build the provider-complete inherited CLARIFY payload."""
    return {
        "outcome": "CLARIFY",
        "actions": None,
        "limitations": None,
        "clarification_code": "UNRECOGNIZED_REQUEST",
        "presentation_intent": None,
    }


def _planner_pair(
    clock: ManualClock, luna_query: str
) -> tuple[LunaFirstRequestPlanner, FakeResponses, FakeResponses]:
    """Assemble production planner classes with fake clocks and frozen provider envelopes."""
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    luna_api = FakeResponses(
        clock,
        _selection(luna_query),
        3104,
        {"input_tokens": 11842, "cached_input_tokens": 8200, "output_tokens": 284},
    )
    sol_api = FakeResponses(
        clock,
        _selection("Marta"),
        4191,
        {"input_tokens": 11403, "cached_input_tokens": 0, "output_tokens": 391},
    )
    planner = LunaFirstRequestPlanner(
        OpenAILunaExperimentalPlanner(SimpleNamespace(responses=luna_api), schema, CONTEXT, clock),
        clock,
    )
    return planner, luna_api, sol_api


def test_first_attempt_planner_success_keeps_provider_and_validation_phases() -> None:
    """A valid direct READ uses Luna once and preserves the actual timed call."""
    clock = ManualClock()
    planner, luna_api, sol_api = _planner_pair(clock, "Marta")

    result = planner.plan("¿Dónde trabaja Marta?")

    assert isinstance(result, RequestPlan)
    assert luna_api.calls == 1 and sol_api.calls == 0
    assert len(planner.last_provider_calls) == 1
    attempt = planner.last_provider_calls[0]
    assert (attempt.name, attempt.ordinal, attempt.model, attempt.reasoning_effort) == (
        "planner.luna",
        1,
        "gpt-5.6-luna",
        "low",
    )
    assert attempt.duration_ms == pytest.approx(3104)
    assert attempt.usage == {
        "input_tokens": 11842,
        "cached_input_tokens": 8200,
        "output_tokens": 284,
    }
    assert [span.name for span in attempt.substeps] == [
        "input_build",
        "provider",
        "parse",
        "validate",
    ]
    assert attempt.substeps[1].duration_ms == pytest.approx(3104)
    assert attempt.parse_status == "succeeded"
    assert attempt.result_kind == "plan"
    assert attempt.input_sizes and attempt.input_sizes["user_request_bytes"] > 0
    assert not any("Marta" in str(value) for value in attempt.input_sizes.values())


def test_first_attempt_clarification_skips_sol_with_provider_complete_payload() -> None:
    """A valid Luna CLARIFY retains its own attempt evidence without fallback."""
    clock = ManualClock()
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    luna_api = FakeResponses(
        clock,
        _clarification(),
        1200,
        {"input_tokens": 11800, "cached_input_tokens": 0, "output_tokens": 48},
    )
    sol_api = FakeResponses(
        clock,
        _selection("Marta"),
        4200,
        {"input_tokens": 10800, "cached_input_tokens": 0, "output_tokens": 100},
    )
    planner = LunaFirstRequestPlanner(
        OpenAILunaExperimentalPlanner(SimpleNamespace(responses=luna_api), schema, CONTEXT, clock),
        clock,
    )

    result = planner.plan("...???...")

    assert result == PlannerClarification("UNRECOGNIZED_REQUEST")
    assert luna_api.calls == 1 and sol_api.calls == 0
    assert len(planner.last_provider_calls) == 1
    assert planner.last_provider_calls[0].result_kind == "clarify"


def test_luna_validation_failure_is_fail_closed_and_keeps_metadata() -> None:
    """A rejected Luna output records one failed attempt and never calls Sol."""
    clock = ManualClock()
    planner, luna_api, sol_api = _planner_pair(clock, "")

    with pytest.raises(RequestPlanningError):
        planner.plan("¿Dónde trabaja Marta?")

    assert luna_api.calls == 1
    assert sol_api.calls == 0
    assert len(planner.last_provider_calls) == 1
    attempt = planner.last_provider_calls[0]
    assert (attempt.name, attempt.ordinal, attempt.model) == (
        "planner.luna", 1, "gpt-5.6-luna"
    )
    assert attempt.duration_ms == pytest.approx(3104)
    assert attempt.outcome is OperationalOutcome.FAILED
    assert (attempt.validation_stage, attempt.validation_code) == ("SELECTION", "EMPTY_QUERY")
    assert attempt.error_category == "LocalPlannerValidationError"
    assert attempt.usage and attempt.usage["input_tokens"] == 11842
    assert planner.last_attempt_count == 1


def test_interval_union_reports_residual_and_overlap_without_false_precision() -> None:
    """Sequential and overlapping child work reconcile against one measured parent wall."""
    sequential = reconcile_duration(9000, ((0, 3100), (3200, 5530)))
    assert sequential is not None
    assert sequential.attributed_ms == pytest.approx(8630)
    assert sequential.unattributed_ms == pytest.approx(370)
    assert sequential.coverage_pct == pytest.approx(95.8888888889)
    overlap = reconcile_duration(1000, ((0, 600), (400, 500)))
    assert overlap is not None
    assert (overlap.attributed_ms, overlap.unattributed_ms, overlap.overlapping_ms) == (
        900,
        100,
        200,
    )
    assert reconcile_duration(1000, ((900, 200),)) is None
    assert reconcile_duration(1000, ((-1, 2),)) is None
    assert reconcile_duration(float("nan"), ()) is None


def test_serialized_coverage_exposes_unattributed_time() -> None:
    """One bounded JSON hierarchy carries coverage without relying on a UI formatter."""
    evidence = OperationalEvidence(
        total_duration_ms=1000,
        stages=(
            OperationalStage(
                "planner",
                OperationalOutcome.COMPLETED,
                900,
                start_offset_ms=20,
                substeps=(
                    OperationalSpan("input_build", OperationalOutcome.COMPLETED, 0, 50),
                    OperationalSpan("provider", OperationalOutcome.COMPLETED, 60, 800),
                ),
            ),
        ),
    )
    operational = operational_to_response(evidence)
    assert operational["coverage"] == {
        "attributed_ms": 900,
        "unattributed_ms": 100,
        "coverage_pct": 90,
        "overlapping_ms": 0,
    }
    assert operational["stages"][0]["coverage"]["unattributed_ms"] == 50


def test_repeated_embedding_invocations_keep_independent_ordinals() -> None:
    """Three scaling I/O operations are visible separately within one action."""
    from odyssey_core.observability import SpanRecorder

    clock = ManualClock()

    class FakeEmbedder:
        """Charge one deterministic duration for each local embedding operation."""

        def embed_queries(self, texts: list[str]) -> list[list[float]]:
            """Return one fake vector after advancing the injected clock."""
            clock.advance_ms(7)
            return [[1.0] for _ in texts]

    recorder = SpanRecorder(clock(), clock)
    measured = _MeasuredEmbedder(FakeEmbedder(), recorder)
    for _ in range(3):
        measured.embed_queries(["synthetic"])
    assert [span.name for span in recorder.spans] == [
        "embedding.query[0]",
        "embedding.query[1]",
        "embedding.query[2]",
    ]
    assert [span.duration_ms for span in recorder.spans] == pytest.approx([7, 7, 7])


def test_luna_semantic_invalid_mutation_exposes_static_cause_without_payload() -> None:
    """A rejected Structured Output reports why Core refused it, not private text."""
    clock = ManualClock()
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    raw_operation = {
        "target": {
            "description": "a synthetic identity",
            "binding": "described",
            "direct_name": "Example person",
            "note_type": "person",
            "filters": [],
            "candidate_scope": None,
        },
        "occurrence_date": None,
        "apply_to": "one",
        "intent": "amend",
        "facts": [],
        "properties": [],
        "tag_changes": [],
        "destination_type": None,
    }
    provider_payload = {
        "outcome": "PLAN",
        "actions": [{"kind": "write", "operations": [raw_operation]}],
        "limitations": [],
        "clarification_code": None,
        "presentation_intent": "answer",
    }
    provider = FakeResponses(
        clock, provider_payload, 19, {"input_tokens": 150, "output_tokens": 50}
    )
    planner = LunaFirstRequestPlanner(
        OpenAILunaExperimentalPlanner(
            SimpleNamespace(responses=provider), schema, CONTEXT, clock
        ),
        clock,
    )
    with pytest.raises(RequestPlanningError, match="semantic WRITE"):
        planner.plan("Synthetic test mutation")
    assert provider.calls == 1
    assert len(planner.last_provider_calls) == 1
    call = planner.last_provider_calls[0]
    assert (call.validation_stage, call.validation_code) == ("WRITE_ACTION", "INVALID_MUTATION")
    assert call.result_metadata == {
        "local_semantic_compile_reasons": [
            "Semantic WRITE intent violates the Core contract",
            "Amend and remove require a mutation payload",
        ],
    }
    assert "Synthetic test mutation" not in json.dumps(call.result_metadata)


def test_luna_inner_core_failure_keeps_bounded_cause_code() -> None:
    """An inner Core rejection retains its stage/code, without serializing raw plans."""
    from odyssey_core.experimental_luna_planning import _validate_luna_plan
    from odyssey_core.semantic_write import SemanticWriteCompileError

    # Contract proof: the wrapping exception exposes a static SemanticWrite
    # reason. No provider output or user string is placed into operational logs.
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    raw = {
        "outcome": "PLAN",
        "actions": [{"kind": "write", "operations": [{
            "target": {
                "description": "synthetic", "binding": "described",
                "direct_name": "Example person", "note_type": "person",
                "filters": [], "candidate_scope": None,
            },
            "occurrence_date": None, "apply_to": "one", "intent": "amend",
            "facts": [], "properties": [], "tag_changes": [],
            "destination_type": None,
        }]}],
        "limitations": [], "clarification_code": None, "presentation_intent": "answer",
    }
    with pytest.raises(RequestPlanningError) as caught:
        _validate_luna_plan(raw, schema)
    assert isinstance(caught.value.__cause__, SemanticWriteCompileError)


def test_decision_details_require_cleanroom_deep_mode_and_redact_secret_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Deep writer comparison stays synthetic-only and strips credential-shaped text."""
    from odyssey_core.observability import make_decision

    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.delenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", raising=False)
    blocked = make_decision(
        "materialization", "writer", "completed", details={"planned_fact": "sk-abcdefghijklmnop"}
    )
    assert blocked is not None and blocked.details == ()

    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    captured = make_decision(
        "materialization",
        "writer",
        "completed",
        details={"planned_fact": "remember sk-abcdefghijklmnop", "prompt": "never copied"},
    )
    assert captured is not None
    assert dict(captured.details) == {"planned_fact": "remember [REDACTED]"}
    assert len(captured.details[0][1]) <= 768


def test_decision_metadata_is_bounded_and_has_low_local_overhead(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Repeated metadata events stay small and avoid I/O or provider work."""
    from time import perf_counter

    from odyssey_core.observability import make_decision

    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "metadata")
    started = perf_counter()
    events = [
        make_decision(
            "planner.normalized.selector",
            "selector",
            "accepted",
            counts={"filter_count": 1},
            attributes={"selector": "property_filtered", "type": "document"},
        )
        for _ in range(256)
    ]
    elapsed = perf_counter() - started
    assert len(events) == 256 and all(event is not None for event in events)
    assert elapsed < 0.5
    assert all(event.details == () for event in events if event is not None)
    assert all(event.attributes == () for event in events if event is not None)
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "diagnostic")
    diagnostic = make_decision(
        "planner.normalized.selector",
        "selector",
        "accepted",
        attributes={"selector": "property_filtered", "filter_fields": "capacity"},
    )
    assert diagnostic is not None
    assert dict(diagnostic.attributes) == {
        "selector": "property_filtered",
        "filter_fields": "capacity",
    }


def test_per_request_decision_trace_has_a_fixed_serialized_size_ceiling(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Core request collector caps event count and every synthetic detail field."""
    from odyssey_core.application import _append_decision
    from odyssey_core.observability import MAX_OPERATIONAL_DECISIONS, make_decision

    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    decisions = []
    for _ in range(MAX_OPERATIONAL_DECISIONS * 2):
        _append_decision(
            decisions,
            make_decision(
                "core.materialization",
                "markdown_persist",
                "completed",
                details={key: "x" * 2048 for key in (
                    "planned_fact", "rendered_fact", "writer_output", "persisted_fact",
                    "persisted_markdown",
                )},
            ),
        )
    encoded = json.dumps(operational_to_response(OperationalEvidence(decisions=tuple(decisions))))
    assert len(decisions) == MAX_OPERATIONAL_DECISIONS
    assert len(encoded.encode("utf-8")) < 600_000


def test_serialized_decisions_keep_request_correlation() -> None:
    """Every semantic stage decision is correlated alongside planner/provider evidence."""
    from odyssey_core.observability import make_decision

    decision = make_decision(
        "core.relational_resolution",
        "source_binding",
        "unresolved",
        reason_code="relational_source_unresolved",
        counts={"candidate_count": 0},
    )
    assert decision is not None
    response = operational_to_response(OperationalEvidence(decisions=(decision,)), "req-42")
    assert response["decisions"][0]["request_id"] == "req-42"
    assert response["decisions"][0]["reason_code"] == "relational_source_unresolved"


def test_normalized_write_trace_counts_self_references() -> None:
    """Count SELF references whether selected directly or through a lowered target unit."""
    target = SelectionCriteria(None, "2026-11-13", "calendar_day", (), None)
    self_selection = SelectionCriteria(
        None, "authenticated person", "person", (), None, self_target=SELF_TARGET
    )
    unit = KnowledgeUnit(
        target=target,
        intent="record",
        properties=(),
        tag_changes=(),
        facts=("Ayer entregué algo.",),
        references=(KnowledgeReference(0, "identity", "yo", self_selection),),
    )
    self_unit = KnowledgeUnit(
        target=self_selection,
        intent="record",
        properties=(),
        tag_changes=(),
        facts=(),
        references=(),
    )
    linked_unit = KnowledgeUnit(
        target=target,
        intent="record",
        properties=(),
        tag_changes=(),
        facts=("An assertion.",),
        references=(KnowledgeReference(2, "identity", "speaker"),),
    )
    plan = RequestPlan((WriteAction((unit, linked_unit, self_unit)),), ())
    decisions = []

    _record_plan_decisions(decisions, plan)

    write_decision = next(item for item in decisions if item.stage == "planner.normalized.unit")
    assert dict(write_decision.counts)["reference_count"] == 1
    assert dict(write_decision.counts)["self_reference_count"] == 1
    lowered_decision = next(
        item
        for item in decisions
        if item.stage == "planner.normalized.unit" and item.unit_index == 1
    )
    assert dict(lowered_decision.counts)["self_reference_count"] == 1
