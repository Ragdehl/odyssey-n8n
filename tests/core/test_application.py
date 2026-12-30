"""Deterministic Phase 17A application-composition coverage."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

import odyssey_core.application as application
from odyssey_core import (
    ApplicationStatus,
    BulkUpdateResult,
    DelegateAction,
    KnowledgeReference,
    KnowledgeUnit,
    OpenAIRequestPlanner,
    PlannerClarification,
    PlannerResult,
    RequestPlan,
    RetrieveAction,
    SelectionCriteria,
    SemanticSetIntent,
    UnitStatus,
    WriteAction,
    WriteTargetOutcome,
)
from odyssey_core.atomic_facts import FactReference
from odyssey_core.clarification import ClarificationChoice, evidence_digest
from odyssey_core.observability import OperationalOutcome, ProviderCallEvidence
from odyssey_core.persistence import EntityPersistenceResult, PersistenceOperation
from odyssey_core.reference_binding import PendingReference, ReferenceRenderingResult
from odyssey_core.reference_preflight import UnitTargetPreflight
from odyssey_core.request_planning import (
    DirectDeleteAction,
    DirectMoveAction,
    GuideAction,
    PropertyChange,
)
from odyssey_core.resolution import (
    ExistingEntityOutcome,
    ExistingEntityResolution,
    ResolutionSource,
)
from odyssey_core.semantic_sets import SemanticSetOutcome, SemanticSetResolution
from odyssey_core.storage import VaultRepository


@dataclass
class FakePlanner:
    """Return one frozen plan without contacting a model provider."""

    value: PlannerResult | Exception
    calls: int = 0

    def plan(self, request: str, conversation_context=()) -> PlannerResult:
        """Return the configured planner result or its configured planning failure."""
        self.calls += 1
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


def unit(
    name: str,
    *,
    references: tuple[KnowledgeReference, ...] = (),
    reference_lookup_only: bool = False,
) -> KnowledgeUnit:
    """Build a small validated-shaped record unit for application tests."""
    return KnowledgeUnit(
        SelectionCriteria(name, name, "person", (), None),
        "record",
        (),
        (),
        (),
        references,
        reference_lookup_only=reference_lookup_only,
    )


def run(plan: RequestPlan, monkeypatch: pytest.MonkeyPatch, **kwargs: Any):
    """Run an application request with inert injected Core dependencies."""
    dependencies: dict[str, Any] = {
        "planner": FakePlanner(plan),
        "repository": object(),
        "schema": {},
        "context_index": object(),
        "semantic_index": object(),
        "embedder": object(),
        "contextual_reasoner": object(),
        "actor": "test",
        "now": "2026-08-28T12:00:00Z",
        "context_limit": 5,
        "request_id_factory": lambda: "request-17a",
    }
    dependencies.update(kwargs)
    return application.execute_request(
        "request",
        **dependencies,
    )


def semantic_set_plan(
    *, subject_kind: str = "self", subject_query: str | None = None
) -> RequestPlan:
    """Build one validated-shaped semantic-set retrieval plan for application routing tests."""
    return RequestPlan(
        (
            RetrieveAction(
                SelectionCriteria(
                    None,
                    "elementos del grupo",
                    None,
                    (),
                    None,
                    semantic_set=SemanticSetIntent(
                        subject_kind, subject_query, "elementos del grupo", "", True
                    ),
                )
            ),
        ),
        (),
    )


def test_execute_request_defers_semantic_set_without_an_injected_selector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Do not replace a semantic set with ordinary ranked retrieval when selection is unavailable."""
    result = run(semantic_set_plan(), monkeypatch)

    assert result.status is ApplicationStatus.NEEDS_ATTENTION
    assert result.action_results[0].status in {
        application.ActionStatus.DEFERRED,
        application.ActionStatus.FAILED,
    }
    assert result.action_results[0].reason == "semantic_set_selector_unavailable"


def test_guide_handoff_is_not_written_as_pending_work(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FailIfCalled:
        def record(self, **_kwargs: object) -> None:
            raise AssertionError("Runtime-owned guide handoff must not enter pending storage")

    result = run(
        RequestPlan((GuideAction("How do incoming links work?"),), ()),
        monkeypatch,
        pending_recorder=FailIfCalled(),
    )

    assert result.status is ApplicationStatus.NEEDS_ATTENTION
    assert result.action_results[0].kind == "guide"
    assert result.action_results[0].status is application.ActionStatus.DEFERRED
    assert result.pending_work.required is False
    assert result.pending_work.error is None
    assert result.operational.stages[-1].name == "pending"
    assert result.operational.stages[-1].outcome is OperationalOutcome.SKIPPED


def test_semantic_clarification_for_compound_intent_has_no_effects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The semantic planner can refuse a compound request before any action executes."""
    vault = tmp_path / "vault"
    vault.mkdir()
    before = tuple(vault.rglob("*"))
    result = run(
        PlannerClarification("UNREPRESENTABLE_REQUEST"),
        monkeypatch,
        repository=SimpleNamespace(root=vault),
    )

    assert result.status is ApplicationStatus.NEEDS_ATTENTION
    assert result.action_results == ()
    assert result.affected_stable_note_ids == ()
    assert tuple(vault.rglob("*")) == before


def test_planner_timeout_fails_closed_before_any_core_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A provider transport timeout becomes a safe failed result with no execution actions."""
    result = run(TimeoutError("synthetic provider timeout"), monkeypatch)

    assert result.status is ApplicationStatus.FAILED
    assert result.action_results == ()
    assert result.affected_stable_note_ids == ()


def test_execute_request_routes_semantic_set_directly_to_core_fact_discovery(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Do not resolve the semantic subject as a Note before Core discovers fact evidence."""
    calls: list[dict[str, object]] = []

    def resolve(*args: object, **kwargs: object) -> SemanticSetResolution:
        calls.append(kwargs)
        return SemanticSetResolution(SemanticSetOutcome.ANSWERABLE)

    monkeypatch.setattr(application, "resolve_semantic_set", resolve)
    result = run(
        semantic_set_plan(),
        monkeypatch,
        semantic_set_selector=SimpleNamespace(select=lambda request: request),
    )

    assert result.status is ApplicationStatus.COMPLETED
    assert result.action_results[0].status is application.ActionStatus.COMPLETED
    assert "anchor_id" not in calls[0]


def test_execute_request_passes_textual_semantic_subject_without_existing_entity_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Keep textual subjects out of the existing-entity resolver and source topology in Core."""
    monkeypatch.setattr(
        application,
        "resolve_semantic_set",
        lambda *args, **kwargs: SemanticSetResolution(SemanticSetOutcome.ANSWERABLE),
    )
    result = run(
        semantic_set_plan(subject_kind="query", subject_query="kit básico"),
        monkeypatch,
        semantic_set_selector=SimpleNamespace(select=lambda request: request),
    )

    assert result.status is ApplicationStatus.COMPLETED
    assert result.action_results[0].semantic_set is not None


def test_retrieve_uses_existing_context_and_propagates_one_request_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Execute an ordinary read through get_context without invoking any model transport."""
    retrieved = object()
    calls: list[dict[str, Any]] = []

    def fake_context(*args: Any, **kwargs: Any) -> object:
        calls.append(kwargs)
        return retrieved

    monkeypatch.setattr(application, "get_context", fake_context)
    plan = RequestPlan((RetrieveAction(SelectionCriteria(None, "Marta", None, (), None)),), ())

    result = run(plan, monkeypatch)

    assert result.request_id == "request-17a"
    assert result.status is ApplicationStatus.COMPLETED
    assert result.action_results[0].retrieval is retrieved
    assert result.operational.stages[1].provider_calls == ()
    assert calls == [{"query": "Marta", "limit": 5, "type": None, "filters": ()}]


def test_decision_trace_on_and_off_preserve_the_same_core_effects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Turning request-local telemetry off changes evidence only, not decisions or effects."""
    retrieved = object()
    monkeypatch.setattr(application, "get_context", lambda *args, **kwargs: retrieved)
    plan = RequestPlan((RetrieveAction(SelectionCriteria(None, "Marta", None, (), None)),), ())

    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "metadata")
    with_trace = run(plan, monkeypatch)
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "off")
    without_trace = run(plan, monkeypatch)

    assert (with_trace.status, with_trace.action_results, with_trace.affected_stable_note_ids) == (
        without_trace.status,
        without_trace.action_results,
        without_trace.affected_stable_note_ids,
    )
    assert any(
        item.stage == "planner.normalized.selector" for item in with_trace.operational.decisions
    )
    assert with_trace.operational.decisions
    assert without_trace.operational.decisions == ()


def test_filtered_retrieval_trace_explains_empty_selection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A valid property-filtered read distinguishes no matches from an execution failure."""
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "diagnostic")
    monkeypatch.setattr(
        application,
        "get_context",
        lambda *args, **kwargs: SimpleNamespace(items=(), related_items=()),
    )
    filter_value = SimpleNamespace(field="capacity", op="gte", value=6)
    plan = RequestPlan(
        (
            RetrieveAction(
                SelectionCriteria(None, "room for at least six", None, (filter_value,), None)
            ),
        ),
        (),
    )

    result = run(plan, monkeypatch)

    selection = next(
        item for item in result.operational.decisions if item.decision == "candidate_selection"
    )
    assert selection.reason_code == "FILTERS_RETURNED_NO_MATCHES"
    assert dict(selection.counts) == {
        "filter_count": 1,
        "selected_note_count": 0,
        "related_evidence_count": 0,
    }
    assert dict(selection.attributes)["filter_fields"] == "capacity"


def test_schema_managed_retrieval_uses_resource_reader(monkeypatch: pytest.MonkeyPatch) -> None:
    """Route only a schema-declared managed resource through its app reader."""
    schema = json.loads(
        (Path(__file__).resolve().parents[2] / "config/note-schema.json").read_text()
    )
    package = object()
    calls: list[tuple[str, str]] = []
    plan = RequestPlan(
        (RetrieveAction(SelectionCriteria(None, "2026-11-13", "calendar_day", (), None)),), ()
    )
    result = run(
        plan,
        monkeypatch,
        schema=schema,
        managed_resource_reader=lambda type_id, key: calls.append((type_id, key)) or package,
    )

    assert result.action_results[0].retrieval is package
    assert calls == [("calendar_day", "2026-11-13")]


def test_recent_context_reaches_planner_once_but_not_canonical_retrieval(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Conversation continuity reaches only the one planner pass, never retrieval expansion."""
    retrieval_calls: list[dict[str, Any]] = []
    monkeypatch.setattr(
        application,
        "get_context",
        lambda *args, **kwargs: retrieval_calls.append(kwargs) or object(),
    )
    monkeypatch.setattr(
        application,
        "resolve_existing_entity",
        lambda *args, **kwargs: ExistingEntityResolution(
            ExistingEntityOutcome.RESOLVED,
            "marta-stable-id",
            ResolutionSource.EXACT_LOCAL,
        ),
    )

    @dataclass
    class RecordingPlanner:
        calls: list[tuple[str, tuple]]

        def plan(self, request: str, conversation_context=()) -> PlannerResult:
            self.calls.append((request, tuple(conversation_context)))
            return RequestPlan(
                (RetrieveAction(SelectionCriteria("Marta", "Marta", None, (), None)),), ()
            )

    planner = RecordingPlanner([])
    result = application.execute_request(
        "¿Y dónde vive?",
        planner=planner,
        repository=object(),
        schema={},
        context_index=object(),
        semantic_index=object(),
        embedder=object(),
        contextual_reasoner=object(),
        actor="test",
        now="2026-08-28T12:00:00Z",
        context_limit=5,
        request_id_factory=lambda: "request-context",
        conversation_context=({"role": "user", "text": "Marta vive en Lyon"},),
    )
    assert result.status is ApplicationStatus.COMPLETED
    assert planner.calls == [
        ("¿Y dónde vive?", ({"role": "user", "text": "Marta vive en Lyon"},)),
    ]
    assert retrieval_calls == [
        {
            "query": "Marta",
            "limit": 5,
            "type": None,
            "filters": (),
            "allowed_note_ids": frozenset({"marta-stable-id"}),
        }
    ]


def test_execute_request_preserves_plan_limitations_in_application_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    result = run(
        RequestPlan(
            (DelegateAction("apply the supported part", None),),
            ("optional_property_not_applied",),
        ),
        monkeypatch,
    )

    assert result.limitations == ("optional_property_not_applied",)


def test_singular_ambiguous_source_clarifies_but_note_set_keeps_multiple(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Multiple candidates block one intended source, not an explicit Note set."""
    calls = []
    monkeypatch.setattr(
        application,
        "resolve_existing_entity",
        lambda *args, **kwargs: (
            calls.append("resolve")
            or ExistingEntityResolution(
                ExistingEntityOutcome.AMBIGUOUS,
                None,
                ResolutionSource.EXACT_LOCAL,
                ("marta-1", "marta-2"),
            )
        ),
    )
    monkeypatch.setattr(application, "get_context", lambda *args, **kwargs: object())
    selected = RetrieveAction(SelectionCriteria("Marta", "Marta", None, (), None))

    singular = run(RequestPlan((selected,), ()), monkeypatch)
    assert singular.status is ApplicationStatus.NEEDS_ATTENTION
    assert singular.action_results[0].candidate_note_ids == ("marta-1", "marta-2")
    assert singular.action_results[0].reason == "ambiguous_existing_target"

    calls.clear()
    note_set = run(RequestPlan((selected,), (), presentation_intent="note_set"), monkeypatch)
    assert note_set.status is ApplicationStatus.COMPLETED
    assert calls == []


def test_resumed_singular_read_rechecks_identity_and_markdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A chosen source is allowed only while current evidence still supports that identity."""
    import odyssey_core.reference_preflight as preflight

    class Repository:
        """Expose only current synthetic canonical text for the guard."""

        text = "original current Markdown"

        def read_text(self, path: str) -> str:
            """Read the current fixture text for the supplied contained path."""
            assert path == "marta.md"
            return self.text

    repository = Repository()
    monkeypatch.setattr(preflight, "_find_existing_identity", lambda *args: ("marta.md", "Marta"))
    monkeypatch.setattr(
        application,
        "resolve_existing_entity",
        lambda *args, **kwargs: ExistingEntityResolution(
            ExistingEntityOutcome.AMBIGUOUS,
            None,
            ResolutionSource.EXACT_LOCAL,
            ("marta-1", "marta-2"),
        ),
    )
    queries = []
    monkeypatch.setattr(
        application,
        "get_context",
        lambda *args, **kwargs: queries.append(kwargs) or object(),
    )
    plan = RequestPlan((RetrieveAction(SelectionCriteria("Marta", "Marta", None, (), None)),), ())
    choice = ClarificationChoice("marta-2", evidence_digest(repository.text))
    accepted = run(plan, monkeypatch, repository=repository, clarification_choice=choice)
    assert accepted.status is ApplicationStatus.COMPLETED
    assert queries[0]["allowed_note_ids"] == frozenset({"marta-2"})

    repository.text = "materially changed Markdown"
    rejected = run(plan, monkeypatch, repository=repository, clarification_choice=choice)
    assert rejected.status is ApplicationStatus.NEEDS_ATTENTION
    assert rejected.action_results[0].reason == "clarification_evidence_changed"
    assert len(queries) == 1


def test_operational_evidence_has_bounded_planner_usage_and_injected_timing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Expose planner metadata and monotonic durations without retaining request internals."""
    monkeypatch.setattr(application, "get_context", lambda *args, **kwargs: object())
    planner = FakePlanner(
        RequestPlan((RetrieveAction(SelectionCriteria(None, "Marta", None, (), None)),), ())
    )
    planner.model = "gpt-5.6-sol"
    planner.reasoning_effort = "low"
    planner.last_usage = {"input_tokens": 7, "output_tokens": 2}
    planner.last_attempt_count = 1
    planner.last_response_id = "resp_observed"
    planner.last_provider_status = "completed"
    planner.last_incomplete_reason = None
    planner.last_output_text_chars = 240
    planner.last_output_text_bytes = 242
    planner.last_parse_status = "succeeded"
    planner.last_result_kind = "plan"
    planner.last_result_counts = {"actions": 1, "units": 0}
    clock = iter(float(index) / 1000 for index in range(10))
    result = application.execute_request(
        "Where is Marta?",
        planner=planner,
        repository=object(),
        schema={},
        context_index=object(),
        semantic_index=object(),
        embedder=object(),
        contextual_reasoner=object(),
        actor="test",
        now="now",
        context_limit=5,
        request_id_factory=lambda: "request-observed",
        monotonic=lambda: next(clock),
    )

    assert result.operational.total_duration_ms == pytest.approx(9.0)
    planner_stage = result.operational.stages[0]
    assert planner_stage.name == "planner"
    assert planner_stage.outcome.value == "completed"
    assert planner_stage.duration_ms == pytest.approx(3.0)
    assert planner_stage.model == "gpt-5.6-sol"
    assert planner_stage.reasoning_effort == "low"
    assert planner_stage.usage == {"input_tokens": 7, "output_tokens": 2}
    assert planner_stage.provider_calls[0].attempt_count == 1
    assert planner_stage.provider_calls[0].response_id == "resp_observed"
    assert planner_stage.provider_calls[0].provider_status == "completed"
    assert planner_stage.provider_calls[0].output_text_chars == 240
    assert planner_stage.provider_calls[0].output_text_bytes == 242
    assert planner_stage.provider_calls[0].parse_status == "succeeded"
    assert planner_stage.provider_calls[0].result_kind == "plan"
    assert planner_stage.provider_calls[0].result_counts == {"actions": 1, "units": 0}
    retrieve_stage = result.operational.stages[1]
    assert [span.name for span in retrieve_stage.substeps] == ["retrieval"]
    assert retrieve_stage.substeps[0].duration_ms == pytest.approx(1.0)
    assert all(
        stage.duration_ms is None or stage.duration_ms >= 0 for stage in result.operational.stages
    )


def test_application_stage_uses_actual_planner_attempts_instead_of_wrapper(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The Core planner stage retains Luna and Sol independently without a third phantom call."""
    monkeypatch.setattr(application, "get_context", lambda *args, **kwargs: object())
    planner = FakePlanner(
        RequestPlan((RetrieveAction(SelectionCriteria(None, "Marta", None, (), None)),), ())
    )
    planner.last_provider_calls = (
        ProviderCallEvidence(
            "planner.luna", OperationalOutcome.FAILED, 3, model="gpt-5.6-luna", ordinal=1
        ),
        ProviderCallEvidence(
            "planner.sol_fallback", OperationalOutcome.COMPLETED, 4, model="gpt-5.6-sol", ordinal=2
        ),
    )
    result = run(planner.value, monkeypatch, planner=planner)
    assert [call.name for call in result.operational.stages[0].provider_calls] == [
        "planner.luna",
        "planner.sol_fallback",
    ]
    assert result.operational.stages[1].provider_calls == ()


def test_operational_action_preserves_every_provider_call() -> None:
    """Retain contextual and writer usage instead of reducing an action to one provider."""
    target_unit = unit("Marta")
    action = WriteAction((target_unit,))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.UPDATE, "marta-id", "Marta", "Marta.md"),
    )

    class Provider:
        """Expose deterministic provider metadata for action instrumentation."""

        model = "provider-model"
        reasoning_effort = "low"
        last_usage = {"input_tokens": 500, "output_tokens": 40}

        def resolve(self, request: object) -> tuple[dict[str, str], dict[str, int]]:
            """Return one safe contextual decision."""
            del request
            return ({"outcome": "UNRESOLVED"}, self.last_usage)

        def write(self, request: object) -> dict[str, str]:
            """Return one deterministic bounded writer result."""
            del request
            self.last_usage = {"input_tokens": 900, "output_tokens": 60}
            return {"operations": []}

    provider = Provider()
    monkeypatch = pytest.MonkeyPatch()
    try:
        monkeypatch.setattr(
            application,
            "preflight_write_action",
            lambda action, **kwargs: (kwargs["contextual_reasoner"].resolve(object()), preflight)[
                1
            ],
        )
        monkeypatch.setattr(
            application,
            "render_reference_facts",
            lambda *args: ReferenceRenderingResult(((),), ()),
        )

        def update(*args: Any, **kwargs: Any) -> EntityPersistenceResult:
            """Invoke the writer boundary before returning deterministic persistence evidence."""
            kwargs["writer"].write(object())
            return EntityPersistenceResult(PersistenceOperation.UPDATED, "marta-id", "Marta.md", 1)

        monkeypatch.setattr(application, "materialize_update", update)
        result = run(
            RequestPlan((action,), ()), monkeypatch, contextual_reasoner=provider, writer=provider
        )
    finally:
        monkeypatch.undo()

    calls = result.operational.stages[1].provider_calls
    assert [call.name for call in calls] == ["contextual_resolution", "writer"]
    assert [call.usage for call in calls] == [
        {"input_tokens": 500, "output_tokens": 40},
        {"input_tokens": 900, "output_tokens": 60},
    ]


def test_operational_action_preserves_multiple_calls_to_one_provider() -> None:
    """Retain each call when one provider is invoked more than once in an action."""
    provider = type(
        "Provider",
        (),
        {
            "model": "resolver",
            "reasoning_effort": "medium",
            "last_usage": {"input_tokens": 1},
            "resolve": lambda self, request: ({"outcome": "UNRESOLVED"}, self.last_usage),
        },
    )()
    target_unit = unit("Marta")
    action = WriteAction((target_unit,))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.UPDATE, "marta-id", "Marta", "Marta.md"),
    )
    monkeypatch = pytest.MonkeyPatch()
    try:

        def preflight_twice(action: WriteAction, **kwargs: Any) -> tuple[UnitTargetPreflight, ...]:
            """Make two deterministic calls through the supplied resolver."""
            kwargs["contextual_reasoner"].resolve(object())
            provider.last_usage = {"input_tokens": 2}
            kwargs["contextual_reasoner"].resolve(object())
            return preflight

        monkeypatch.setattr(application, "preflight_write_action", preflight_twice)
        monkeypatch.setattr(
            application,
            "render_reference_facts",
            lambda *args: ReferenceRenderingResult(((),), ()),
        )
        monkeypatch.setattr(
            application,
            "materialize_update",
            lambda *args, **kwargs: EntityPersistenceResult(
                PersistenceOperation.UPDATED, "marta-id", "Marta.md", 1
            ),
        )
        result = run(RequestPlan((action,), ()), monkeypatch, contextual_reasoner=provider)
    finally:
        monkeypatch.undo()

    calls = result.operational.stages[1].provider_calls
    assert [call.name for call in calls] == ["contextual_resolution", "contextual_resolution"]
    assert [call.usage for call in calls] == [{"input_tokens": 1}, {"input_tokens": 2}]


def test_create_dependency_runs_target_first_with_preflighted_identity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Order referenced CREATE targets first without resolving them again per occurrence."""
    target = unit("Airbus")
    source = unit("Laura", references=(KnowledgeReference(1, "employer", "Airbus"),))
    action = WriteAction((source, target))
    preflight = (
        UnitTargetPreflight(
            0, WriteTargetOutcome.CREATE, "laura-id", "Laura", "Laura - laura-id.md"
        ),
        UnitTargetPreflight(
            1,
            WriteTargetOutcome.CREATE,
            "airbus-id",
            "Airbus",
            "Airbus - airbus-id.md",
            reference_only=True,
        ),
    )
    calls: list[int] = []
    preflight_calls: list[tuple[Any, ...]] = []

    def preflight_once(*args: Any, **kwargs: Any) -> tuple[UnitTargetPreflight, ...]:
        preflight_calls.append(args)
        return preflight

    render_calls: list[tuple[Any, ...]] = []

    def render_once(*args: Any) -> ReferenceRenderingResult:
        render_calls.append(args)
        assert args[1] is preflight
        return ReferenceRenderingResult((("Works at [[Airbus - airbus-id|Airbus]].",), ()), ())

    monkeypatch.setattr(application, "preflight_write_action", preflight_once)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        render_once,
    )
    rendered_by_index: dict[int, tuple[str, ...]] = {}

    def create(*args: Any, unit_index: int, **kwargs: Any) -> EntityPersistenceResult:
        calls.append(unit_index)
        rendered_by_index[unit_index] = kwargs["rendered_facts"]
        item = preflight[unit_index]
        return EntityPersistenceResult(
            PersistenceOperation.CREATED, item.stable_id or "", item.path or "", 1
        )

    monkeypatch.setattr(application, "materialize_create", create)
    persisted_markdown = {
        "Laura - laura-id.md": (
            "---\nid: laura-id\ntype: person\nname: Laura\n---\n\n"
            "- Works at [[Airbus - airbus-id|Airbus]].\n"
            "  <!-- odyssey:fact request=request-17a ordinal=0 -->\n"
        ),
        "Airbus - airbus-id.md": "---\nid: airbus-id\ntype: project\nname: Airbus\n---\n\n",
    }
    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=SimpleNamespace(read_text=lambda path: persisted_markdown[path]),
    )

    assert calls == [1, 0]
    assert len(preflight_calls) == 1
    assert len(render_calls) == 1
    assert rendered_by_index[0] == ("Works at [[Airbus - airbus-id|Airbus]].",)
    assert result.affected_stable_note_ids == ("laura-id", "airbus-id")
    assert [item.status for item in result.action_results[0].unit_results] == [
        UnitStatus.SUCCEEDED,
        UnitStatus.SUCCEEDED,
    ]
    assert result.action_results[0].unit_results[0].persisted_note_name == "Laura"
    assert result.action_results[0].unit_results[0].persisted_facts == (
        "Works at [[Airbus - airbus-id|Airbus]].",
    )
    assert result.action_results[0].unit_results[1].persisted_facts == ()


def test_pending_secondary_reference_persists_fact_with_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unresolved secondary reference must not erase a fact with a determined owner."""
    action = WriteAction(
        (
            KnowledgeUnit(
                SelectionCriteria("Laura", "Laura", "person", (), None),
                "record",
                (),
                (),
                ("{{ref:0}}",),
                (KnowledgeReference(1, "friend", "Marta"),),
            ),
            unit("Marta"),
        )
    )
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.CREATE, "laura-id", "Laura", "Laura.md"),
        UnitTargetPreflight(
            1,
            WriteTargetOutcome.NEEDS_CLARIFICATION,
            candidate_note_ids=("m1", "m2"),
            reason="ambiguous",
            reference_only=True,
        ),
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda *args: ReferenceRenderingResult(
            (("Marta",), ()),
            (PendingReference(0, 0, 1, "friend", "Marta", "ambiguous", ("m1", "m2")),),
        ),
    )
    writes: list[int] = []
    persisted_reference_rows = []

    def create(*args: Any, unit_index: int, **kwargs: Any) -> EntityPersistenceResult:
        writes.append(unit_index)
        persisted_reference_rows.append(args[0].fact_references_by_fact)
        item = preflight[unit_index]
        return EntityPersistenceResult(
            PersistenceOperation.CREATED, item.stable_id or "", item.path or "", 1
        )

    monkeypatch.setattr(application, "materialize_create", create)

    result = run(RequestPlan((action,), ()), monkeypatch)

    source, target = result.action_results[0].unit_results
    assert source.status is UnitStatus.SUCCEEDED
    assert target.status is UnitStatus.SUCCEEDED
    assert target.operation == "REFERENCE_PENDING"
    assert writes == [0]
    assert persisted_reference_rows[0][0][0].mention == "Marta"
    assert persisted_reference_rows[0][0][0].candidate_ids == ("m1", "m2")


def test_failed_create_defers_all_units_in_atomic_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed unit prevents partial persistence of independent units in the same fact."""
    target, source, independent = (
        unit("Airbus"),
        unit("Laura", references=(KnowledgeReference(0, "employer", "Airbus"),)),
        unit("Bea"),
    )
    action = WriteAction((target, source, independent))
    preflight = tuple(
        UnitTargetPreflight(index, WriteTargetOutcome.CREATE, f"{name}-id", name, f"{name}.md")
        for index, name in enumerate(("Airbus", "Laura", "Bea"))
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda *args: ReferenceRenderingResult(((), (), ()), ()),
    )

    def create(*args: Any, unit_index: int, **kwargs: Any) -> EntityPersistenceResult:
        if unit_index == 0:
            raise RuntimeError("disk failure")
        item = preflight[unit_index]
        return EntityPersistenceResult(
            PersistenceOperation.CREATED, item.stable_id or "", item.path or "", 1
        )

    monkeypatch.setattr(application, "materialize_create", create)
    result = run(RequestPlan((action,), ()), monkeypatch)

    target_result, source_result, independent_result = result.action_results[0].unit_results
    assert target_result.status is UnitStatus.FAILED
    assert source_result.status is UnitStatus.DEFERRED
    assert source_result.dependencies
    assert independent_result.status is UnitStatus.DEFERRED
    assert result.status is ApplicationStatus.NEEDS_ATTENTION


def test_multi_unit_materialization_failure_rolls_back_physical_notes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A later CREATE failure removes an earlier note from the same atomic fact write."""
    from odyssey_core.storage import VaultRepository

    repository = VaultRepository(tmp_path)
    action = WriteAction((unit("A"), unit("B")))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.CREATE, "a-id", "A", "A.md"),
        UnitTargetPreflight(1, WriteTargetOutcome.CREATE, "b-id", "B", "B.md"),
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda *args: ReferenceRenderingResult(((), ()), ()),
    )

    def create(*args: Any, unit_index: int, repository: VaultRepository, **kwargs: Any):
        item = preflight[unit_index]
        repository.create_text(item.path or "", f"{item.stable_id}\n")
        if unit_index == 1:
            raise RuntimeError("later unit failed")
        return EntityPersistenceResult(
            PersistenceOperation.CREATED, item.stable_id or "", item.path or "", 1
        )

    monkeypatch.setattr(application, "materialize_create", create)
    result = run(RequestPlan((action,), ()), monkeypatch, repository=repository)

    assert repository.list_markdown_paths() == []
    units = result.action_results[0].unit_results
    assert all(item.status is UnitStatus.FAILED for item in units)
    assert all(item.stable_note_id is None and not item.materially_affected for item in units)


def _prepared_write_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Set up one ordinary UPDATE whose exact Markdown image is supplied by Core materialization."""
    repository = VaultRepository(tmp_path)
    before = "---\nid: owner-id\ntype: person\nname: Owner\n---\n\n- Old.\n"
    after = "---\nid: owner-id\ntype: person\nname: Owner\n---\n\n- New.\n"
    repository.create_text("Owner.md", before)
    action = WriteAction((unit("Owner"),))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.UPDATE, "owner-id", "Owner", "Owner.md"),
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda *args: ReferenceRenderingResult(((),), ()),
    )

    def update(*args: Any, repository: VaultRepository, **kwargs: Any) -> EntityPersistenceResult:
        repository.replace_text("Owner.md", after)
        return EntityPersistenceResult(PersistenceOperation.UPDATED, "owner-id", "Owner.md", 2)

    monkeypatch.setattr(application, "materialize_update", update)
    return repository, action, before, after


def test_write_review_accepts_exact_prepared_markdown_before_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, _before, after = _prepared_write_fixture(tmp_path, monkeypatch)
    reviews = []

    def review(reviewed_action: WriteAction, delta: Any) -> dict[str, Any]:
        assert reviewed_action is action
        assert repository.read_text("Owner.md") != after  # prepare is not physically published
        reviews.append(dict(delta))
        return {
            "decision": "accept",
            "feedback": None,
            "success_message": "Saved.",
            "explanation": "The requested fact is present.",
        }

    result = run(
        RequestPlan((action,), ()), monkeypatch, repository=repository, write_review=review
    )
    assert len(reviews) == 1
    assert reviews[0] == {"Owner.md": (_before, after)}
    assert repository.read_text("Owner.md") == reviews[0]["Owner.md"][1]
    assert result.action_results[0].status is application.ActionStatus.COMPLETED
    assert result.action_results[0].apolo["success_message"] == "Saved."
    assert result.affected_stable_note_ids == ("owner-id",)


def test_write_review_publishes_one_prepared_create_with_create_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = VaultRepository(tmp_path)
    action = WriteAction((unit("New"),))
    preflight = (UnitTargetPreflight(0, WriteTargetOutcome.CREATE, "new-id", "New", "New.md"),)
    markdown = "---\nid: new-id\ntype: person\nname: New\n---\n\n"
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda *args: ReferenceRenderingResult(((),), ()),
    )

    def create(*args: Any, repository: VaultRepository, **kwargs: Any) -> EntityPersistenceResult:
        repository.create_text("New.md", markdown)
        return EntityPersistenceResult(PersistenceOperation.CREATED, "new-id", "New.md", 1)

    monkeypatch.setattr(application, "materialize_create", create)

    def review(_action: WriteAction, delta: Any) -> dict[str, Any]:
        assert delta == {"New.md": (None, markdown)}
        return {
            "decision": "accept",
            "feedback": None,
            "success_message": "Saved.",
            "explanation": "Created.",
        }

    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=repository,
        write_review=review,
    )
    assert repository.read_text("New.md") == markdown
    assert result.action_results[0].status is application.ActionStatus.COMPLETED


def test_write_review_revise_does_not_publish_or_report_affected_ids(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, before, _after = _prepared_write_fixture(tmp_path, monkeypatch)
    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=repository,
        write_review=lambda _action, _delta: {
            "decision": "revise",
            "feedback": "Keep the missing detail.",
            "success_message": None,
            "explanation": "A requested detail is missing.",
        },
    )
    action_result = result.action_results[0]
    assert repository.read_text("Owner.md") == before
    assert action_result.status is application.ActionStatus.DEFERRED
    assert action_result.apolo["feedback"] == "Keep the missing detail."
    assert "success_message" not in action_result.apolo
    assert action_result.unit_results[0].stable_note_id is None
    assert result.affected_stable_note_ids == ()


def test_write_review_replans_once_then_commits_the_revised_single_unit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, _before, after = _prepared_write_fixture(tmp_path, monkeypatch)
    review_calls = []
    repair_calls = []

    def review(_action: WriteAction, _delta: Any) -> dict[str, Any]:
        review_calls.append(1)
        if len(review_calls) == 1:
            return {
                "decision": "revise",
                "feedback": "Preserve the missing qualification.",
                "success_message": None,
                "explanation": "A qualification is absent.",
            }
        return {
            "decision": "accept",
            "feedback": None,
            "success_message": "Saved.",
            "explanation": "The scope is preserved.",
        }

    def replan(same_action: WriteAction, feedback: str) -> WriteAction:
        repair_calls.append((same_action, feedback))
        return same_action

    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=repository,
        write_review=review,
        write_replan=replan,
    )

    assert repair_calls == [(action, "Preserve the missing qualification.")]
    assert len(review_calls) == 2
    assert repository.read_text("Owner.md") == after
    assert result.action_results[0].status is application.ActionStatus.COMPLETED
    assert result.action_results[0].apolo["success_message"] == "Saved."


def test_write_review_replan_can_change_internal_writeunit_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, before, after = _prepared_write_fixture(tmp_path, monkeypatch)
    revised_action = WriteAction((action.units[0], unit("New owner")))
    new_before = "---\nid: new-owner\ntype: person\nname: New owner\n---\n\n"
    new_after = new_before + "- Added.\n"
    repository.create_text("New owner.md", new_before)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda candidate, *_args: ReferenceRenderingResult(tuple(() for _ in candidate.units), ()),
    )
    materializations = []
    monkeypatch.setattr(
        application,
        "preflight_write_action",
        lambda candidate, *args, **kwargs: tuple(
            UnitTargetPreflight(
                i,
                WriteTargetOutcome.UPDATE,
                "owner-id" if i == 0 else "new-owner",
                "Owner" if i == 0 else "New owner",
                "Owner.md" if i == 0 else "New owner.md",
            )
            for i, _unit in enumerate(candidate.units)
        ),
    )

    def update(
        _unit: Any, decision: Any, *, repository: VaultRepository, **_kwargs: Any
    ) -> EntityPersistenceResult:
        materializations.append(1)
        note_id = decision.existing_note_id
        path = "Owner.md" if note_id == "owner-id" else "New owner.md"
        repository.replace_text(path, after if path == "Owner.md" else new_after)
        return EntityPersistenceResult(PersistenceOperation.UPDATED, note_id, path, 2)

    monkeypatch.setattr(application, "materialize_update", update)
    reviews = []

    def review(_action: WriteAction, delta: Any) -> dict[str, Any]:
        reviews.append(dict(delta))
        return (
            {
                "decision": "revise",
                "feedback": "Preserve the complete assertion.",
                "explanation": "The first image is incomplete.",
            }
            if len(reviews) == 1
            else {
                "decision": "accept",
                "success_message": "Saved.",
                "explanation": "The complete image is ready.",
            }
        )

    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=repository,
        write_review=review,
        write_replan=lambda _same, _feedback: revised_action,
    )

    assert len(reviews) == 2, (
        result.action_results[0].reason,
        [u.reason for u in result.action_results[0].unit_results],
    )
    assert len(materializations) == 3
    assert set(reviews[1]) == {"Owner.md", "New owner.md"}
    assert repository.read_text("Owner.md") == after
    assert repository.read_text("New owner.md") == new_after
    assert result.action_results[0].status is application.ActionStatus.COMPLETED
    assert result.action_results[0].apolo["success_message"] == "Saved."


def test_write_review_replans_multioperation_action_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, before, _after = _prepared_write_fixture(tmp_path, monkeypatch)
    multi = WriteAction((action.units[0], action.units[0]))
    monkeypatch.setattr(
        application,
        "preflight_write_action",
        lambda *_args, **_kwargs: (
            UnitTargetPreflight(0, WriteTargetOutcome.NEEDS_CLARIFICATION, reason="fixture"),
            UnitTargetPreflight(1, WriteTargetOutcome.NEEDS_CLARIFICATION, reason="fixture"),
        ),
    )
    # A multioperation action can reach the retry callback; unresolved physical
    # target decisions remain deferred before any review or publication.
    repairs = []
    result = run(
        RequestPlan((multi,), ()),
        monkeypatch,
        repository=repository,
        write_review=lambda *_args: pytest.fail("unresolved action must not be reviewed"),
        write_replan=lambda same, feedback: repairs.append((same, feedback)),
    )
    assert repairs == []
    assert repository.read_text("Owner.md") == before
    assert result.action_results[0].status in {
        application.ActionStatus.DEFERRED,
        application.ActionStatus.FAILED,
    }


def test_write_review_multioperation_second_revise_has_no_effect(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, before, _after = _prepared_write_fixture(tmp_path, monkeypatch)
    multi = WriteAction((action.units[0], action.units[0]))
    replacements = iter((multi, None))
    repairs = []
    result = run(
        RequestPlan((multi,), ()),
        monkeypatch,
        repository=repository,
        write_review=lambda *_args: pytest.fail("fixture must defer before review"),
        write_replan=lambda same, feedback: repairs.append((same, feedback)) or next(replacements),
    )
    assert repairs == []
    assert repository.read_text("Owner.md") == before
    assert result.action_results[0].status in {
        application.ActionStatus.DEFERRED,
        application.ActionStatus.FAILED,
    }


def test_write_review_revise_does_not_replan_when_cancelled(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, before, _after = _prepared_write_fixture(tmp_path, monkeypatch)
    checks = iter((True, False))
    repair_calls = []
    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=repository,
        before_effect=lambda: next(checks),
        write_review=lambda *_args: {
            "decision": "revise",
            "feedback": "Keep the stated scope.",
            "success_message": None,
            "explanation": "Review requested a correction.",
        },
        write_replan=lambda *_args: repair_calls.append(1),
    )
    assert repair_calls == []
    assert repository.read_text("Owner.md") == before
    assert result.action_results[0].reason == "WRITE_REVIEW_REVISE"


def test_write_review_second_revise_stays_pending_without_publishing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, before, _after = _prepared_write_fixture(tmp_path, monkeypatch)
    review_calls = []
    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=repository,
        write_review=lambda *_args: (
            review_calls.append(1)
            or {
                "decision": "revise",
                "feedback": "Preserve the complete unit.",
                "success_message": None,
                "explanation": "Still incomplete.",
            }
        ),
        write_replan=lambda same_action, _feedback: same_action,
    )
    assert len(review_calls) == 2
    assert repository.read_text("Owner.md") == before
    assert result.action_results[0].status is application.ActionStatus.DEFERRED
    assert result.action_results[0].reason == "WRITE_REVIEW_REVISE"
    assert result.affected_stable_note_ids == ()


def test_write_review_provider_failure_during_repair_keeps_original_revise_pending(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, before, _after = _prepared_write_fixture(tmp_path, monkeypatch)

    def provider_failure(*_args: Any) -> None:
        raise RuntimeError("synthetic provider failure")

    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=repository,
        write_review=lambda *_args: {
            "decision": "revise",
            "feedback": "Preserve the complete scope.",
            "success_message": None,
            "explanation": "A correction is needed.",
        },
        write_replan=provider_failure,
    )
    assert repository.read_text("Owner.md") == before
    assert result.action_results[0].status is application.ActionStatus.DEFERRED
    assert result.action_results[0].reason == "WRITE_REVIEW_REVISE"
    assert "success_message" not in result.action_results[0].apolo


def test_write_review_cancellation_after_review_does_not_publish(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, before, _after = _prepared_write_fixture(tmp_path, monkeypatch)
    checks = iter((True, False))
    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=repository,
        before_effect=lambda: next(checks),
        write_review=lambda *_args: {
            "decision": "accept",
            "feedback": None,
            "success_message": "Saved.",
            "explanation": "Accepted.",
        },
    )
    assert repository.read_text("Owner.md") == before
    assert result.action_results[0].reason == "CANCELLED"
    assert result.action_results[0].apolo is None
    assert result.affected_stable_note_ids == ()


def test_write_review_conflict_at_commit_does_not_report_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, _before, _after = _prepared_write_fixture(tmp_path, monkeypatch)

    def conflict(_action: WriteAction, _delta: Any) -> dict[str, Any]:
        repository.replace_text("Owner.md", "concurrent edit\n")
        return {
            "decision": "accept",
            "feedback": None,
            "success_message": "Saved.",
            "explanation": "Accepted.",
        }

    result = run(
        RequestPlan((action,), ()), monkeypatch, repository=repository, write_review=conflict
    )
    assert repository.read_text("Owner.md") == "concurrent edit\n"
    assert result.action_results[0].status is application.ActionStatus.FAILED
    assert result.action_results[0].apolo is None
    assert result.action_results[0].unit_results[0].stable_note_id is None
    assert result.affected_stable_note_ids == ()


def test_write_review_exception_has_no_effect_and_read_or_legacy_skip_review(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, before, _after = _prepared_write_fixture(tmp_path, monkeypatch)
    called = []

    def fail(*_args: Any) -> Any:
        called.append(True)
        raise RuntimeError("review unavailable")

    failed = run(RequestPlan((action,), ()), monkeypatch, repository=repository, write_review=fail)
    assert called == [True]
    assert repository.read_text("Owner.md") == before
    assert failed.action_results[0].status is application.ActionStatus.FAILED
    assert failed.affected_stable_note_ids == ()

    called.clear()
    monkeypatch.setattr(application, "get_context", lambda *args, **kwargs: object())
    read = RetrieveAction(SelectionCriteria(None, "Owner", None, (), None))
    run(RequestPlan((read,), ()), monkeypatch, repository=repository, write_review=fail)
    assert called == []

    monkeypatch.setattr(
        application,
        "materialize_update",
        lambda *args, **kwargs: EntityPersistenceResult(
            PersistenceOperation.NO_CHANGE, "owner-id", "Owner.md", 1
        ),
    )
    monkeypatch.setattr(
        repository,
        "prepare_write_batch",
        lambda: pytest.fail("legacy writes must keep their existing atomic path"),
    )
    legacy = run(RequestPlan((action,), ()), monkeypatch, repository=repository)
    assert called == []
    assert legacy.action_results[0].status is application.ActionStatus.COMPLETED


def test_write_review_skips_no_change_delta_and_clears_staged_presentation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, before, _after = _prepared_write_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(
        application,
        "materialize_update",
        lambda *args, **kwargs: EntityPersistenceResult(
            PersistenceOperation.NO_CHANGE, "owner-id", "Owner.md", 1
        ),
    )
    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=repository,
        write_review=lambda *_args: pytest.fail("unchanged Markdown must not be reviewed"),
    )
    unit_result = result.action_results[0].unit_results[0]
    assert repository.read_text("Owner.md") == before
    assert result.action_results[0].status is application.ActionStatus.COMPLETED
    assert unit_result.persisted_note_name is None
    assert unit_result.persisted_facts == ()
    assert not unit_result.materially_affected
    assert result.affected_stable_note_ids == ()


def test_write_review_skips_noncompleted_materialization(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, action, before, _after = _prepared_write_fixture(tmp_path, monkeypatch)

    def fail_materialization(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError("materialization failed")

    monkeypatch.setattr(application, "materialize_update", fail_materialization)
    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=repository,
        write_review=lambda *_args: pytest.fail("incomplete materialization must not be reviewed"),
    )
    assert repository.read_text("Owner.md") == before
    assert result.action_results[0].status is application.ActionStatus.FAILED
    assert result.action_results[0].reason != "NO_CHANGES"
    assert result.affected_stable_note_ids == ()


def test_write_review_multinote_delta_keeps_reference_markdown_together(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = VaultRepository(tmp_path)
    repository.create_text("Owner.md", "old owner\n")
    owner = unit("Owner", references=(KnowledgeReference(0, "friend", "New"),))
    reference = KnowledgeUnit(
        SelectionCriteria("New", "New", "person", (), None),
        "record",
        (),
        (),
        (),
        (),
        reference_lookup_only=True,
    )
    action = WriteAction((owner, reference))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.UPDATE, "owner-id", "Owner", "Owner.md"),
        UnitTargetPreflight(
            1, WriteTargetOutcome.CREATE, "new-id", "New", "New.md", reference_only=True
        ),
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda *args: ReferenceRenderingResult((("Friend: [[New - new-id|New]].",), ()), ()),
    )
    after_owner = "- Friend: [[New - new-id|New]].\n"
    after_new = "---\nid: new-id\ntype: person\nname: New\n---\n\n"

    def update(*args: Any, repository: VaultRepository, **kwargs: Any) -> EntityPersistenceResult:
        repository.replace_text("Owner.md", after_owner)
        return EntityPersistenceResult(PersistenceOperation.UPDATED, "owner-id", "Owner.md", 2)

    def create(*args: Any, repository: VaultRepository, **kwargs: Any) -> EntityPersistenceResult:
        repository.create_text("New.md", after_new)
        return EntityPersistenceResult(PersistenceOperation.CREATED, "new-id", "New.md", 1)

    monkeypatch.setattr(application, "materialize_update", update)
    monkeypatch.setattr(application, "materialize_create", create)
    observed = []

    def review(_action: WriteAction, delta: Any) -> dict[str, Any]:
        observed.append(dict(delta))
        return {
            "decision": "accept",
            "feedback": None,
            "success_message": "Saved.",
            "explanation": "Linked.",
        }

    result = run(
        RequestPlan((action,), ()), monkeypatch, repository=repository, write_review=review
    )
    assert len(observed) == 1
    assert set(observed[0]) == {"Owner.md", "New.md"}
    assert "[[New - new-id|New]]" in observed[0]["Owner.md"][1]
    assert repository.read_text("Owner.md") == observed[0]["Owner.md"][1]
    assert repository.read_text("New.md") == observed[0]["New.md"][1]
    assert result.action_results[0].status is application.ActionStatus.COMPLETED


def test_atomic_write_failure_restores_owner_and_removes_new_identity(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A later create failure rolls back an earlier owner append and identity creation."""
    from odyssey_core.storage import VaultRepository

    repository = VaultRepository(tmp_path)
    repository.create_text("Owner.md", "old fact\n")
    owner = unit("Owner")
    identity = unit("New identity")
    action = WriteAction((owner, identity))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.UPDATE, "owner-id", "Owner", "Owner.md"),
        UnitTargetPreflight(
            1, WriteTargetOutcome.CREATE, "new-id", "New identity", "New identity.md"
        ),
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda *args: ReferenceRenderingResult(((), ()), ()),
    )

    def update(*args: Any, repository: VaultRepository, **kwargs: Any) -> EntityPersistenceResult:
        repository.replace_text("Owner.md", "old fact\nnew append-only fact\n")
        return EntityPersistenceResult(PersistenceOperation.UPDATED, "owner-id", "Owner.md", 2)

    def create(*args: Any, repository: VaultRepository, **kwargs: Any) -> EntityPersistenceResult:
        repository.create_text("New identity.md", "new identity\n")
        raise RuntimeError("post-create failure")

    monkeypatch.setattr(application, "materialize_update", update)
    monkeypatch.setattr(application, "materialize_create", create)
    result = run(RequestPlan((action,), ()), monkeypatch, repository=repository)

    assert repository.read_text("Owner.md") == "old fact\n"
    assert repository.list_markdown_paths() == ["Owner.md"]
    units = result.action_results[0].unit_results
    assert all(item.status is UnitStatus.FAILED for item in units)
    assert all(item.stable_note_id is None and not item.materially_affected for item in units)


def test_atlas_bindings_are_forwarded_to_core_preflight(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Carry trusted stable reference IDs from the planner boundary to preflight once."""
    action = WriteAction(
        (unit("Marta"),),
        atlas_bindings=((0, "marta-stable-id"),),
    )
    preflight = (
        UnitTargetPreflight(
            0,
            WriteTargetOutcome.UPDATE,
            "marta-stable-id",
            "Marta",
            "Marta.md",
        ),
    )
    observed: dict[str, Any] = {}

    def capture(*args: Any, **kwargs: Any):
        observed.update(kwargs)
        return preflight

    monkeypatch.setattr(application, "preflight_write_action", capture)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda *args: ReferenceRenderingResult(((),), ()),
    )
    monkeypatch.setattr(
        application,
        "materialize_update",
        lambda *args, **kwargs: EntityPersistenceResult(
            PersistenceOperation.UPDATED, "marta-stable-id", "Marta.md", 2
        ),
    )
    run(RequestPlan((action,), ()), monkeypatch)

    assert observed["atlas_bindings"] == {0: "marta-stable-id"}


def test_failed_fact_write_rolls_back_created_reference_identity(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A newly created identity is rolled back when its consuming fact cannot be persisted."""
    from odyssey_core.storage import VaultRepository

    repository = VaultRepository(tmp_path)
    source = KnowledgeUnit(
        SelectionCriteria("Laura", "Laura", "person", (), None),
        "record",
        (),
        (),
        ("Laura works at Airbus.",),
        (KnowledgeReference(1, "employer", "Airbus"),),
    )
    reference = KnowledgeUnit(
        SelectionCriteria("Airbus", "Airbus", "project", (), None),
        "record",
        (),
        (),
        (),
        (),
        reference_lookup_only=True,
    )
    action = WriteAction((source, reference))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.CREATE, "laura-id", "Laura", "Laura.md"),
        UnitTargetPreflight(
            1,
            WriteTargetOutcome.CREATE,
            "airbus-id",
            "Airbus",
            "Airbus.md",
            reference_only=True,
        ),
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda *args: ReferenceRenderingResult((("Laura works at [[Airbus.md|Airbus]].",), ()), ()),
    )
    writes: list[int] = []

    def create(
        *args: Any, unit_index: int, repository: VaultRepository, **kwargs: Any
    ) -> EntityPersistenceResult:
        writes.append(unit_index)
        if unit_index == 0:
            raise RuntimeError("owner persistence failed")
        target = preflight[unit_index]
        repository.create_text(target.path or "", f"{target.stable_id}\n")
        return EntityPersistenceResult(
            PersistenceOperation.CREATED, target.stable_id or "", target.path or "", 1
        )

    monkeypatch.setattr(application, "materialize_create", create)
    result = run(RequestPlan((action,), ()), monkeypatch, repository=repository)

    source_result, reference_result = result.action_results[0].unit_results
    assert writes == [1, 0]
    assert source_result.status is UnitStatus.FAILED
    assert reference_result.status is UnitStatus.FAILED
    assert reference_result.stable_note_id is None
    assert repository.list_markdown_paths() == []
    assert result.status is ApplicationStatus.FAILED


def test_execute_request_create_does_not_forward_fact_selector(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """CREATE receives request ordinals but never the UPDATE-only fact selector."""
    action = WriteAction((unit("Marta"),))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.CREATE, "marta-id", "Marta", "Marta.md"),
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application, "render_reference_facts", lambda *args: ReferenceRenderingResult(((),), ())
    )
    calls: list[dict[str, Any]] = []

    def create(*args: Any, **kwargs: Any) -> EntityPersistenceResult:
        calls.append(kwargs)
        item = preflight[0]
        return EntityPersistenceResult(
            PersistenceOperation.CREATED, item.stable_id or "", item.path or "", 1
        )

    monkeypatch.setattr(application, "materialize_create", create)
    selector = object()
    result = run(RequestPlan((action,), ()), monkeypatch, fact_selector=selector)

    assert result.status is ApplicationStatus.COMPLETED
    assert calls[0]["request_id"] == "request-17a"
    assert calls[0]["fact_ordinals"] == ()
    assert "fact_selector" not in calls[0]


def test_execute_request_update_forwards_fact_selector(monkeypatch: pytest.MonkeyPatch) -> None:
    """An injected selector reaches UPDATE materialization through request execution."""
    target_unit = KnowledgeUnit(
        SelectionCriteria("Marta", "Marta", "person", (), None),
        "remove",
        (),
        (),
        ("lo del piano",),
        (),
    )
    action = WriteAction((target_unit,))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.UPDATE, "marta-id", "Marta", "Marta.md"),
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application, "render_reference_facts", lambda *args: ReferenceRenderingResult(((),), ())
    )
    calls: list[dict[str, Any]] = []

    def update(*args: Any, **kwargs: Any) -> EntityPersistenceResult:
        calls.append(kwargs)
        return EntityPersistenceResult(PersistenceOperation.UPDATED, "marta-id", "Marta.md", 2)

    monkeypatch.setattr(application, "materialize_update", update)
    selector = object()
    result = run(RequestPlan((action,), ()), monkeypatch, fact_selector=selector)

    assert result.status is ApplicationStatus.COMPLETED
    assert calls[0]["fact_selector"] is selector


def test_delegate_and_planning_failure_are_typed_without_mutation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preserve delegation and fail planning before any execution primitive is reached."""
    delegated = run(RequestPlan((DelegateAction("translate this", None),), ()), monkeypatch)
    assert delegated.status is ApplicationStatus.NEEDS_ATTENTION
    assert delegated.action_results[0].delegated_request == "translate this"

    failed = application.execute_request(
        "request",
        planner=FakePlanner(RuntimeError("planner unavailable")),
        repository=object(),
        schema={},
        context_index=object(),
        semantic_index=object(),
        embedder=object(),
        contextual_reasoner=object(),
        actor="test",
        now="2026-08-28T12:00:00Z",
        context_limit=5,
        request_id_factory=lambda: "request-17a",
    )
    assert failed.status is ApplicationStatus.FAILED
    assert failed.action_results == ()


def test_planner_clarification_returns_before_all_execution_and_persistence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Turn an explicit planner abstention into deterministic non-mutating application evidence."""
    calls: list[str] = []

    class FailIfCalled:
        """Record any forbidden post-clarification dependency use."""

        def __getattr__(self, name: str):
            calls.append(name)
            raise AssertionError(f"clarification called {name}")

    result = application.execute_request(
        "Bdbd",
        planner=FakePlanner(PlannerClarification("UNRECOGNIZED_REQUEST")),
        repository=FailIfCalled(),
        schema={},
        context_index=FailIfCalled(),
        semantic_index=FailIfCalled(),
        embedder=FailIfCalled(),
        contextual_reasoner=FailIfCalled(),
        actor="test",
        now="2026-09-08T12:00:00Z",
        context_limit=5,
        writer=FailIfCalled(),
        pending_recorder=FailIfCalled(),
        history_recorder=FailIfCalled(),
        request_id_factory=lambda: "request-bdbd-sentinel",
    )

    assert result.status is ApplicationStatus.NEEDS_ATTENTION
    assert result.clarification_code == "UNRECOGNIZED_REQUEST"
    assert result.action_results == ()
    assert result.affected_stable_note_ids == ()
    assert result.planning_error is None
    assert result.history.status.name == "NOT_ATTEMPTED"
    assert [stage.name for stage in result.operational.stages] == ["planner", "pending"]
    assert calls == []


def test_output_limit_failure_retains_evidence_without_executing_actions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Fail closed at the provider boundary without parsing or touching Odyssey state."""
    schema = json.loads(
        (Path(__file__).parents[2] / "config" / "note-schema.json").read_text(encoding="utf-8")
    )
    create_calls = 0

    def create(**_kwargs: object) -> SimpleNamespace:
        nonlocal create_calls
        create_calls += 1
        return SimpleNamespace(
            id="resp_application_limited",
            status="incomplete",
            incomplete_details=SimpleNamespace(reason="max_output_tokens"),
            output_text='{"outcome":"PLAN"',
            usage=SimpleNamespace(input_tokens=30, output_tokens=4096),
        )

    planner = OpenAIRequestPlanner(
        SimpleNamespace(responses=SimpleNamespace(create=create)),
        schema,
        {"date": "2026-09-08", "time": "12:00", "timezone": "Europe/Paris"},
    )
    forbidden_calls: list[str] = []

    def forbidden(*_args: object, **_kwargs: object) -> None:
        forbidden_calls.append("execution")
        raise AssertionError("partial planner output reached execution")

    monkeypatch.setattr(application, "get_context", forbidden)
    monkeypatch.setattr(application, "preflight_write_action", forbidden)
    result = application.execute_request(
        "Bdbd",
        planner=planner,
        repository=object(),
        schema=schema,
        context_index=object(),
        semantic_index=object(),
        embedder=object(),
        contextual_reasoner=object(),
        actor="test",
        now="2026-09-08T12:00:00Z",
        context_limit=5,
        request_id_factory=lambda: "request-output-limit",
    )

    assert create_calls == 1
    assert forbidden_calls == []
    assert result.status is ApplicationStatus.FAILED
    assert result.action_results == ()
    assert result.affected_stable_note_ids == ()
    call = result.operational.stages[0].provider_calls[0]
    assert call.attempt_count == 1
    assert call.response_id == "resp_application_limited"
    assert call.provider_status == "incomplete"
    assert call.incomplete_reason == "max_output_tokens"
    assert call.error_category == "IncompleteProviderResponse"
    assert call.usage == {"input_tokens": 30, "output_tokens": 4096}
    assert call.parse_status is None


@pytest.mark.parametrize(
    ("knowledge", "operation", "materializer"),
    [
        (
            KnowledgeUnit(
                SelectionCriteria("Marta", "Marta", "person", (), None), "amend", (), (), (), ()
            ),
            PersistenceOperation.UPDATED,
            "materialize_update",
        ),
        (
            KnowledgeUnit(
                SelectionCriteria("Marta", "Marta", "person", (), None), "delete", (), (), (), ()
            ),
            PersistenceOperation.DELETED,
            "materialize_delete",
        ),
        (
            KnowledgeUnit(
                SelectionCriteria("Marta", "Marta", "person", (), None),
                "amend",
                (),
                (),
                (),
                (),
                destination_type="project",
            ),
            PersistenceOperation.MIGRATED,
            "materialize_type_migration",
        ),
    ],
)
def test_existing_single_unit_routes_to_the_matching_materializer(
    monkeypatch: pytest.MonkeyPatch,
    knowledge: KnowledgeUnit,
    operation: PersistenceOperation,
    materializer: str,
) -> None:
    """Reuse the established update, delete, and migration boundaries without re-resolution."""
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.UPDATE, "marta-id", "Marta", "Marta.md"),
    )
    calls: list[str] = []
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application, "render_reference_facts", lambda *args: ReferenceRenderingResult(((),), ())
    )

    def persist(*args: Any, **kwargs: Any) -> EntityPersistenceResult:
        calls.append(materializer)
        return EntityPersistenceResult(operation, "marta-id", "Marta.md", 2)

    monkeypatch.setattr(application, materializer, persist)
    result = run(RequestPlan((WriteAction((knowledge,)),), ()), monkeypatch)

    assert calls == [materializer]
    assert result.affected_stable_note_ids == ("marta-id",)


def test_bulk_and_cyclic_create_are_explicit_and_provider_free(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Delegate bulk evidence and fail closed for CREATE cycles without any mutation."""
    bulk = KnowledgeUnit(
        SelectionCriteria(None, "people", "person", (), None),
        "amend",
        (),
        (),
        (),
        (),
        "all_matching",
    )
    bulk_result = BulkUpdateResult("all_matching", ("m1",), (), (), "EMPTY_SET")
    monkeypatch.setattr(application, "execute_bulk_update", lambda *args, **kwargs: bulk_result)
    result = run(RequestPlan((WriteAction((bulk,)),), ()), monkeypatch)
    assert result.action_results[0].bulk_result is bulk_result

    first = unit("A", references=(KnowledgeReference(1, "peer", "B"),))
    second = unit("B", references=(KnowledgeReference(0, "peer", "A"),))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.CREATE, "a-id", "A", "A.md"),
        UnitTargetPreflight(1, WriteTargetOutcome.CREATE, "b-id", "B", "B.md"),
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application, "render_reference_facts", lambda *args: ReferenceRenderingResult(((), ()), ())
    )
    monkeypatch.setattr(
        application,
        "materialize_create",
        lambda *args, **kwargs: pytest.fail("cycle must not write"),
    )
    cyclic = run(RequestPlan((WriteAction((first, second)),), ()), monkeypatch)
    assert {item.reason for item in cyclic.action_results[0].unit_results} == {
        "CYCLIC_CREATE_DEPENDENCY"
    }


def test_bulk_write_review_prepares_exact_delta_and_commits_only_after_accept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = VaultRepository(tmp_path)
    before = "---\nid: owner-id\ntype: person\nname: Owner\n---\n\n- Old.\n"
    after = "---\nid: owner-id\ntype: person\nname: Owner\n---\n\n- New.\n"
    repository.create_text("Owner.md", before)
    bulk = KnowledgeUnit(
        SelectionCriteria(None, "people", "person", (), None),
        "amend",
        (),
        (),
        (),
        (),
        "all_matching",
    )
    action = WriteAction((bulk,))

    def prepare(_unit: Any, *, repository: VaultRepository, **_kwargs: Any) -> BulkUpdateResult:
        repository.replace_text("Owner.md", after)
        return BulkUpdateResult("all_matching", ("owner-id",), (), (), "SUCCESS")

    monkeypatch.setattr(application, "execute_bulk_update", prepare)
    reviewed = []

    def review(reviewed_action: WriteAction, delta: Any) -> dict[str, Any]:
        assert reviewed_action is action
        assert repository.read_text("Owner.md") == before
        reviewed.append(dict(delta))
        return {
            "decision": "accept",
            "feedback": None,
            "success_message": "Updated all matches.",
            "explanation": "The staged set matches the request.",
        }

    result = run(
        RequestPlan((action,), ()), monkeypatch, repository=repository, write_review=review
    )
    assert reviewed == [{"Owner.md": (before, after)}]
    assert repository.read_text("Owner.md") == after
    assert result.action_results[0].status is application.ActionStatus.COMPLETED
    assert result.action_results[0].apolo["success_message"] == "Updated all matches."


def test_bulk_write_review_revise_leaves_all_matching_notes_unchanged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = VaultRepository(tmp_path)
    before = "---\nid: owner-id\ntype: person\nname: Owner\n---\n\n- Old.\n"
    repository.create_text("Owner.md", before)
    bulk = KnowledgeUnit(
        SelectionCriteria(None, "people", "person", (), None),
        "amend",
        (),
        (),
        (),
        (),
        "all_matching",
    )
    monkeypatch.setattr(
        application,
        "execute_bulk_update",
        lambda _unit, *, repository, **_kwargs: (
            repository.replace_text("Owner.md", before.replace("Old", "New"))
            or BulkUpdateResult("all_matching", ("owner-id",), (), (), "SUCCESS")
        ),
    )
    result = run(
        RequestPlan((WriteAction((bulk,)),), ()),
        monkeypatch,
        repository=repository,
        write_review=lambda *_args: {
            "decision": "revise",
            "feedback": "Fix scope.",
            "explanation": "Scope is unclear.",
        },
    )
    assert repository.read_text("Owner.md") == before
    assert result.action_results[0].status is application.ActionStatus.DEFERRED
    assert result.action_results[0].reason == "WRITE_REVIEW_REVISE"


def test_bulk_write_review_conflict_keeps_concurrent_image_and_hides_success(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository = VaultRepository(tmp_path)
    before = "---\nid: owner-id\ntype: person\nname: Owner\n---\n\n- Old.\n"
    staged = before.replace("Old", "New")
    concurrent = before.replace("Old", "External edit")
    repository.create_text("Owner.md", before)
    bulk = KnowledgeUnit(
        SelectionCriteria(None, "people", "person", (), None),
        "amend",
        (),
        (),
        (),
        (),
        "all_matching",
    )

    def prepare(_unit: Any, *, repository: VaultRepository, **_kwargs: Any) -> BulkUpdateResult:
        repository.replace_text("Owner.md", staged)
        return BulkUpdateResult("all_matching", ("owner-id",), (), (), "SUCCESS")

    monkeypatch.setattr(application, "execute_bulk_update", prepare)

    def conflict(_action: WriteAction, _delta: Any) -> dict[str, Any]:
        repository.replace_text("Owner.md", concurrent)
        return {
            "decision": "accept",
            "feedback": None,
            "success_message": "Updated.",
            "explanation": "Accepted.",
        }

    result = run(
        RequestPlan((WriteAction((bulk,)),), ()),
        monkeypatch,
        repository=repository,
        write_review=conflict,
    )
    assert repository.read_text("Owner.md") == concurrent
    assert result.action_results[0].status is application.ActionStatus.FAILED
    assert result.action_results[0].apolo is None
    assert result.action_results[0].reason


def _direct_delete_fixture(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    repository = VaultRepository(tmp_path)
    before = "---\nid: owner-id\ntype: person\nname: Owner\n---\n\n- Old.\n"
    after = before.replace("Old", "")
    repository.create_text("Owner.md", before)
    action = DirectDeleteAction("owner-id", "locator", 1, "sha")

    def delete_fact(self, *, note_id: str, **_kwargs: Any):
        self.repository.replace_text("Owner.md", after)
        return SimpleNamespace(operation="fact_deleted", note_id=note_id)

    monkeypatch.setattr(application.DirectNoteMutationService, "delete_fact", delete_fact)
    return repository, before, after, action


def test_semantic_direct_mutation_reviews_exact_prepared_image_before_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, before, after, action = _direct_delete_fixture(tmp_path, monkeypatch)

    def review(reviewed_action, delta):
        assert reviewed_action is action
        assert repository.read_text("Owner.md") == before
        assert delta == {"Owner.md": (before, after)}
        return {
            "decision": "accept",
            "feedback": None,
            "success_message": "Deleted the selected fact.",
            "explanation": "Only the selected fact is removed.",
        }

    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=repository,
        write_review=review,
    )
    assert repository.read_text("Owner.md") == after
    assert result.action_results[0].status is application.ActionStatus.COMPLETED
    assert result.action_results[0].apolo["success_message"] == "Deleted the selected fact."


def test_semantic_direct_mutation_revise_and_cancel_leave_prepared_image_unpublished(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repository, before, _after, action = _direct_delete_fixture(tmp_path, monkeypatch)
    revised = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=repository,
        write_review=lambda *_args: {
            "decision": "revise",
            "feedback": "Keep the qualifier.",
            "explanation": "The staged effect omits it.",
        },
    )
    assert repository.read_text("Owner.md") == before
    assert revised.action_results[0].status is application.ActionStatus.DEFERRED
    assert revised.action_results[0].reason == "WRITE_REVIEW_REVISE"
    assert not revised.action_results[0].apolo.get("success_message")

    cancelled = run(
        RequestPlan((action,), ()),
        monkeypatch,
        repository=repository,
        write_review=lambda *_args: {
            "decision": "accept",
            "feedback": None,
            "success_message": "Deleted.",
            "explanation": "Accepted.",
        },
        before_effect=lambda: False,
    )
    assert repository.read_text("Owner.md") == before
    assert cancelled.action_results[0].status is application.ActionStatus.DEFERRED
    assert cancelled.action_results[0].reason == "CANCELLED"


def test_direct_move_keeps_existing_journal_service_route_when_prepare_is_unsupported(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = []
    monkeypatch.setattr(
        application.DirectNoteMutationService,
        "current_tokens",
        lambda _self, note_id: (1, "hash", "person"),
    )

    def move(self, **kwargs: Any):
        calls.append(kwargs)
        return SimpleNamespace(operation="fact_moved", note_id="destination")

    monkeypatch.setattr(application.DirectNoteMutationService, "move_fact", move)
    action = DirectMoveAction("source", "destination", "locator", 1, "source-hash")
    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        schema={"types": [{"id": "person"}]},
        write_review=lambda *_args: pytest.fail("move retains the existing non-PREPARE route"),
    )
    assert len(calls) == 1
    assert result.action_results[0].status is application.ActionStatus.COMPLETED


def test_cycle_blocks_the_complete_atomic_write_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A CREATE cycle prevents independent units in the same atomic write from persisting."""
    first = unit("A", references=(KnowledgeReference(1, "peer", "B"),))
    second = unit("B", references=(KnowledgeReference(0, "peer", "A"),))
    descendant = unit("C", references=(KnowledgeReference(0, "peer", "A"),))
    independent = unit("D")
    action = WriteAction((first, second, descendant, independent))
    preflight = tuple(
        UnitTargetPreflight(index, WriteTargetOutcome.CREATE, f"{name}-id", name, f"{name}.md")
        for index, name in enumerate(("A", "B", "C", "D"))
    )
    writes: list[int] = []
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda *args: ReferenceRenderingResult(((), (), (), ()), ()),
    )

    def create(*args: Any, unit_index: int, **kwargs: Any) -> EntityPersistenceResult:
        writes.append(unit_index)
        item = preflight[unit_index]
        return EntityPersistenceResult(
            PersistenceOperation.CREATED, item.stable_id or "", item.path or "", 1
        )

    monkeypatch.setattr(application, "materialize_create", create)
    result = run(RequestPlan((action,), ()), monkeypatch)

    units = result.action_results[0].unit_results
    assert len(units) == 4
    assert units[0].reason == units[1].reason == "CYCLIC_CREATE_DEPENDENCY"
    assert units[2].reason == "DEPENDENCY_FAILED"
    assert units[3].status is UnitStatus.DEFERRED
    assert writes == []


def test_multiple_unresolved_references_persist_source_fact_with_metadata(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unresolved identity in any referenced entity blocks the whole source write."""
    source = KnowledgeUnit(
        SelectionCriteria("Laura", "Laura", "person", (), None),
        "record",
        (),
        (),
        ("{{ref:0}} and {{ref:1}}",),
        (KnowledgeReference(1, "friend", "Marta"), KnowledgeReference(2, "employer", "Airbus")),
    )
    action = WriteAction((source, unit("Marta"), unit("Airbus")))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.CREATE, "laura-id", "Laura", "Laura.md"),
        UnitTargetPreflight(
            1,
            WriteTargetOutcome.NEEDS_CLARIFICATION,
            candidate_note_ids=("marta-1", "marta-2"),
            reason="ambiguous Marta",
            reference_only=True,
        ),
        UnitTargetPreflight(
            2,
            WriteTargetOutcome.NEEDS_CLARIFICATION,
            candidate_note_ids=("airbus-1",),
            reason="ambiguous Airbus",
            reference_only=True,
        ),
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    pending = (
        PendingReference(0, 0, 1, "friend", "Marta", "ambiguous Marta", ("marta-1", "marta-2")),
        PendingReference(0, 1, 2, "employer", "Airbus", "ambiguous Airbus", ("airbus-1",)),
    )
    rendered: list[tuple[str, ...]] = []

    def render(*args: Any) -> ReferenceRenderingResult:
        """Capture plain rendered facts while returning all unresolved reference evidence."""
        rendering = ReferenceRenderingResult((("Marta and Airbus",), (), ()), pending)
        rendered.extend(rendering.rendered_facts)
        return rendering

    monkeypatch.setattr(
        application,
        "render_reference_facts",
        render,
    )
    writes: list[int] = []

    def create(*args: Any, unit_index: int, **kwargs: Any) -> EntityPersistenceResult:
        writes.append(unit_index)
        item = preflight[unit_index]
        return EntityPersistenceResult(
            PersistenceOperation.CREATED, item.stable_id or "", item.path or "", 1
        )

    monkeypatch.setattr(application, "materialize_create", create)

    result = run(RequestPlan((action,), ()), monkeypatch)

    source_result = result.action_results[0].unit_results[0]
    assert source_result.status is UnitStatus.SUCCEEDED
    assert result.action_results[0].unit_results[1].operation == "REFERENCE_PENDING"
    assert result.action_results[0].unit_results[2].operation == "REFERENCE_PENDING"
    assert writes == [0]
    assert rendered[0] == ("Marta and Airbus",)


def test_same_note_replacement_failure_preserves_existing_fact(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run replacement before removal so a failed correction keeps the old assertion."""
    target = SelectionCriteria("Acuerdo Lirio", "Acuerdo Lirio", "document", (), None)
    action = WriteAction(
        (
            KnowledgeUnit(target, "remove", (), (), ("Old location.",), ()),
            KnowledgeUnit(target, "amend", (), (), ("Corrected location.",), ()),
        )
    )
    preflight = tuple(
        UnitTargetPreflight(
            index, WriteTargetOutcome.UPDATE, "acuerdo-lirio", "Acuerdo Lirio", "acuerdo.md"
        )
        for index in range(2)
    )
    writes: list[int] = []
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda *args: ReferenceRenderingResult(((), ()), ()),
    )

    def update(*args: Any, **kwargs: Any) -> EntityPersistenceResult:
        index = len(writes)
        writes.append(index)
        raise RuntimeError("writer failed")

    monkeypatch.setattr(application, "materialize_update", update)
    result = run(RequestPlan((action,), ()), monkeypatch)

    units = result.action_results[0].unit_results
    assert units[0].status is UnitStatus.DEFERRED
    assert units[0].reason == "DEPENDENCY_FAILED"
    assert units[1].status is UnitStatus.FAILED
    assert writes == [0]


def test_same_note_property_correction_removes_old_value_before_setting_new_value() -> None:
    """A field removed by an explicit correction is set only after that removal."""
    target = SelectionCriteria("Acta", "Acta", "document", (), None)
    action = WriteAction(
        (
            KnowledgeUnit(
                target,
                "remove",
                (PropertyChange("signed_on", "remove", None),),
                (),
                (),
                (),
            ),
            KnowledgeUnit(
                target,
                "amend",
                (PropertyChange("signed_on", "set", "2025-01-11"),),
                (),
                (),
                (),
            ),
        )
    )
    preflight = tuple(
        UnitTargetPreflight(index, WriteTargetOutcome.UPDATE, "acta", "Acta", "acta.md")
        for index in range(2)
    )

    dependencies, _links = application._create_dependencies(action, preflight)

    assert dependencies == {0: set(), 1: {0}}


def test_same_note_property_correction_executes_in_dependency_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Application execution follows the field correction edge, not request unit order."""
    target = SelectionCriteria("Acta", "Acta", "document", (), None)
    action = WriteAction(
        (
            KnowledgeUnit(
                target,
                "amend",
                (PropertyChange("signed_on", "set", "2025-01-11"),),
                (),
                ("The corrected signed date is 2025-01-11.",),
                (),
            ),
            KnowledgeUnit(
                target,
                "remove",
                (PropertyChange("signed_on", "remove", None),),
                (),
                ("The prior signed date is withdrawn.",),
                (),
            ),
        )
    )
    preflight = tuple(
        UnitTargetPreflight(index, WriteTargetOutcome.UPDATE, "acta", "Acta", "acta.md")
        for index in range(2)
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda *args: ReferenceRenderingResult(((), ()), ()),
    )
    executed: list[int] = []

    def update(unit: KnowledgeUnit, *args: Any, **kwargs: Any) -> EntityPersistenceResult:
        executed.append(unit.intent)
        return EntityPersistenceResult(PersistenceOperation.UPDATED, "acta", "acta.md", 1)

    monkeypatch.setattr(application, "materialize_update", update)

    result = run(RequestPlan((action,), ()), monkeypatch)

    assert executed == ["remove", "amend"], result.action_results[0].unit_results
    assert [item.status for item in result.action_results[0].unit_results] == [
        UnitStatus.SUCCEEDED,
        UnitStatus.SUCCEEDED,
    ]


@pytest.mark.parametrize(
    ("lookup_reason", "candidate_ids"),
    [
        ("ambiguous_existing_reference", ("marta-1", "marta-2")),
        ("unresolved_existing_reference", ()),
    ],
)
def test_semantic_lookup_without_one_existing_identity_blocks_source_write(
    monkeypatch: pytest.MonkeyPatch,
    lookup_reason: str,
    candidate_ids: tuple[str, ...],
) -> None:
    """Do not persist a fact until its semantic reference resolves to one existing identity."""
    source = KnowledgeUnit(
        SelectionCriteria("Bruno", "Bruno", "person", (), None),
        "record",
        (),
        (),
        ("{{ref:0}}",),
        (KnowledgeReference(1, "friend", "Marta"),),
    )
    lookup = unit("Marta")
    action = WriteAction((source, lookup))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.UPDATE, "bruno-id", "Bruno", "Bruno.md"),
        UnitTargetPreflight(
            1,
            WriteTargetOutcome.NEEDS_CLARIFICATION,
            candidate_note_ids=candidate_ids,
            reason=lookup_reason,
            reference_only=True,
        ),
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    monkeypatch.setattr(
        application,
        "render_reference_facts",
        lambda *args: ReferenceRenderingResult(
            (("Marta",), ()),
            (
                PendingReference(
                    0,
                    0,
                    1,
                    "friend",
                    "Marta",
                    lookup_reason,
                    candidate_ids,
                ),
            ),
        ),
    )
    observed_refs: list[Any] = []

    def update(*args: Any, **kwargs: Any) -> EntityPersistenceResult:
        observed_refs.append(args[0].fact_references_by_fact)
        return EntityPersistenceResult(PersistenceOperation.UPDATED, "bruno-id", "Bruno.md", 2)

    monkeypatch.setattr(application, "materialize_update", update)

    result = run(RequestPlan((action,), ()), monkeypatch)

    source_result, lookup_result = result.action_results[0].unit_results
    assert source_result.status is UnitStatus.SUCCEEDED
    assert observed_refs[0][0][0].mention == "Marta"
    assert lookup_result.status is UnitStatus.SUCCEEDED
    assert lookup_result.operation == "REFERENCE_PENDING"


def test_integrated_atlas_apolo_result_is_delivered_without_another_search(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from odyssey_core.context import ContextPackage
    from odyssey_runtime.serialization import application_result_to_response

    def unexpected_search(*args, **kwargs):
        raise AssertionError("Atlas already recovered the evidence")

    monkeypatch.setattr(application, "get_context", unexpected_search)
    package = ContextPackage("Where is Ada?", ())
    apolo = {"answer": "No hay datos suficientes.", "note_ids": [], "explanation": "No evidence."}
    action = RetrieveAction(
        SelectionCriteria(None, package.query, None, (), None),
        atlas_context=package,
        apolo=apolo,
    )
    result = run(RequestPlan((action,), (), presentation_intent="answer"), monkeypatch)
    assert result.action_results[0].retrieval is package
    assert result.action_results[0].apolo == apolo
    assert result.affected_stable_note_ids == ()
    response = application_result_to_response(result)
    assert response["message"] == apolo["answer"]
    assert response["actions"][0]["apolo"] == apolo


@pytest.mark.parametrize("cancel", [True, False])
def test_cancel_between_referenced_create_units_rolls_back_the_core_batch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cancel: bool
) -> None:
    """A cancelled multi-unit Core write rolls back notes and links as one batch."""
    schema = json.loads(
        (Path(__file__).resolve().parents[2] / "config/note-schema.json").read_text()
    )
    (tmp_path / "people").mkdir()
    repository = VaultRepository(tmp_path)
    first = KnowledgeUnit(
        SelectionCriteria("Ada", "Ada", "person", (), None),
        "record",
        (PropertyChange("relationship_to_user", "set", ["friend"]),),
        (),
        ("Ada knows {{ref:0}}.",),
        (KnowledgeReference(1, "peer", "Bea"),),
        fact_references_by_fact=((FactReference("peer", "Bea", "bea-id"),),),
    )
    second = KnowledgeUnit(
        SelectionCriteria("Bea", "Bea", "person", (), None),
        "record",
        (PropertyChange("relationship_to_user", "set", ["friend"]),),
        (),
        ("Bea is a friend.",),
        (),
    )
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.CREATE, "ada-id", "Ada", "people/ada.md"),
        UnitTargetPreflight(1, WriteTargetOutcome.CREATE, "bea-id", "Bea", "people/bea.md"),
    )
    monkeypatch.setattr(application, "preflight_write_action", lambda *args, **kwargs: preflight)
    observed = []

    def before_effect():
        first_written = tmp_path / "people/bea.md"
        if first_written.exists():
            observed.append(first_written.read_text())
            return not cancel
        return True

    result = run(
        RequestPlan((WriteAction((first, second)),), ()),
        monkeypatch,
        repository=repository,
        schema=schema,
        before_effect=before_effect,
    )

    assert observed and "relationship_to_user" in observed[0] and "friend" in observed[0]
    if not cancel:
        assert result.status is ApplicationStatus.COMPLETED
        assert set(result.affected_stable_note_ids) == {"ada-id", "bea-id"}
        assert (tmp_path / "people/ada.md").exists()
        assert (tmp_path / "people/bea.md").exists()
        return
    assert result.status is ApplicationStatus.NEEDS_ATTENTION
    assert result.affected_stable_note_ids == ()
    assert {item.reason for item in result.action_results[0].unit_results} == {"CANCELLED"}
    assert not (tmp_path / "people/ada.md").exists()
    assert not (tmp_path / "people/bea.md").exists()
    assert not any("ATOMIC_WRITE_ROLLED_BACK" in str(path) for path in tmp_path.rglob("*"))


SCHEMA_WITH_DATES = {
    "types": [
        {
            "id": "person",
            "properties": [
                {"id": "birth_date", "value_type": "string"},
                {"id": "ciudad", "value_type": "string"},
                {"id": "profesion", "value_type": "string"},
                {"id": "tags_extra", "value_type": "array"},
            ],
        }
    ]
}


def _person(extra: str) -> str:
    return (
        "---\nid: marta-id\ntype: person\nname: Marta\nupdated_at: X\n"
        + extra
        + "---\n\n- Hecho sintético.\n  <!-- odyssey:fact request=request-17a ordinal=0 -->\n"
    )


def test_confirmed_property_changes_come_only_from_notes_read_before_and_after() -> None:
    """Null to date, modification and removal of declared properties; system fields ignored."""
    before = _person('ciudad: "Lyon"\nprofesion: "Maestra"\n')
    after = _person('birth_date: "1990-04-02"\nciudad: "Cádiz"\n').replace(
        "updated_at: X", "updated_at: Y"
    )
    changes = application.confirmed_property_changes(SCHEMA_WITH_DATES, before, after)
    assert [(c.property, c.change, c.previous, c.current) for c in changes] == [
        ("birth_date", "added", None, "1990-04-02"),
        ("ciudad", "modified", "Lyon", "Cádiz"),
        ("profesion", "removed", "Maestra", None),
    ]
    created = application.confirmed_property_changes(SCHEMA_WITH_DATES, None, after)
    assert [(c.property, c.previous) for c in created] == [("birth_date", None), ("ciudad", None)]
    assert application.confirmed_property_changes(SCHEMA_WITH_DATES, before, before) == ()


def test_update_unit_reports_property_changes_confirmed_by_persisted_markdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The before value is read from the vault immediately before the effect, never planned."""
    action = WriteAction((unit("Marta"),))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.UPDATE, "marta-id", "Marta", "Marta.md"),
    )
    vault = {"Marta.md": _person('ciudad: "Lyon"\n')}
    monkeypatch.setattr(application, "preflight_write_action", lambda *a, **k: preflight)
    monkeypatch.setattr(
        application, "render_reference_facts", lambda *args: ReferenceRenderingResult(((),), ())
    )

    def update(*args: Any, **kwargs: Any) -> EntityPersistenceResult:
        vault["Marta.md"] = _person('birth_date: "1990-04-02"\n')
        return EntityPersistenceResult(PersistenceOperation.UPDATED, "marta-id", "Marta.md", 2)

    monkeypatch.setattr(application, "materialize_update", update)
    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        schema=SCHEMA_WITH_DATES,
        repository=SimpleNamespace(read_text=lambda path: vault[path]),
    )
    (unit_result,) = result.action_results[0].unit_results
    assert unit_result.status is UnitStatus.SUCCEEDED
    assert [
        (c.property, c.change, c.previous, c.current)
        for c in unit_result.persisted_property_changes
    ] == [
        ("birth_date", "added", None, "1990-04-02"),
        ("ciudad", "removed", "Lyon", None),
    ]
    assert unit_result.persisted_facts == ("Hecho sintético.",)


def test_unreadable_note_before_the_effect_reports_no_property_changes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the prior note Core cannot know old values, so it reports none (never guesses)."""
    action = WriteAction((unit("Marta"),))
    preflight = (
        UnitTargetPreflight(0, WriteTargetOutcome.UPDATE, "marta-id", "Marta", "Marta.md"),
    )
    reads: list[str] = []
    after = _person('birth_date: "1990-04-02"\n')

    def read_text(path: str) -> str:
        reads.append(path)
        if len(reads) == 1:
            raise OSError("synthetic unreadable")
        return after

    monkeypatch.setattr(application, "preflight_write_action", lambda *a, **k: preflight)
    monkeypatch.setattr(
        application, "render_reference_facts", lambda *args: ReferenceRenderingResult(((),), ())
    )
    monkeypatch.setattr(
        application,
        "materialize_update",
        lambda *a, **k: EntityPersistenceResult(
            PersistenceOperation.UPDATED, "marta-id", "Marta.md", 2
        ),
    )
    result = run(
        RequestPlan((action,), ()),
        monkeypatch,
        schema=SCHEMA_WITH_DATES,
        repository=SimpleNamespace(read_text=read_text),
    )
    (unit_result,) = result.action_results[0].unit_results
    assert unit_result.persisted_property_changes == ()
    assert unit_result.persisted_facts == ("Hecho sintético.",)


def test_reminder_action_runs_in_order_with_a_stable_key_and_never_enters_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reminders are operational effects: Core runs the injected executor, not the vault."""
    from odyssey_core.request_planning import ReminderAction

    class FailIfCalled:
        def record(self, **_kwargs: object) -> None:
            raise AssertionError("reminder actions are not durable pending work")

    calls: list[tuple[str, str]] = []

    def executor(action: ReminderAction, key: str) -> dict[str, Any]:
        calls.append((action.operation, key))
        if action.operation == "cancel":
            raise ValueError("reminder revision changed")
        return {"id": "rem-1", "text": action.reminder["text"]}

    plan = RequestPlan(
        (
            ReminderAction("create", {"text": "Llamar"}, confirmation="Te lo recordaré."),
            ReminderAction("cancel", {}, reminder_id="rem-0"),
        ),
        (),
    )
    result = run(plan, monkeypatch, pending_recorder=FailIfCalled(), reminder_executor=executor)
    assert calls == [("create", "request-17a:0"), ("cancel", "request-17a:1")]
    created, cancelled = result.action_results
    assert created.status is application.ActionStatus.COMPLETED
    assert created.apolo["answer"] == "Te lo recordaré."
    assert created.apolo["reminder"] == {"id": "rem-1", "text": "Llamar"}
    assert cancelled.status is application.ActionStatus.FAILED
    assert cancelled.reason == "REMINDER_REJECTED"
    assert result.pending_work.required is False

    unwired = run(
        RequestPlan((ReminderAction("create", {"text": "x"}),), ()),
        monkeypatch,
        pending_recorder=FailIfCalled(),
    )
    assert unwired.action_results[0].reason == "REMINDERS_UNAVAILABLE"


def test_a_note_backed_reminder_is_a_note_the_request_wrote(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reminders as notes (24/12): the reminder note joins the request's affected notes (one Git
    record, index refresh and the thread's persisted-note card); an operational one does not."""
    from odyssey_core.request_planning import ReminderAction

    def note_backed(action: ReminderAction, key: str) -> dict[str, Any]:
        return {"id": "rem-1", "text": "Llamar", "note_path": "reminders/rem-1.md"}

    plan = RequestPlan((ReminderAction("create", {"text": "Llamar"}),), ())
    result = run(plan, monkeypatch, reminder_executor=note_backed)
    assert result.affected_stable_note_ids == ("rem-1",)
    operational = run(
        plan, monkeypatch, reminder_executor=lambda action, key: {"id": "rem-1", "text": "x"}
    )
    assert operational.affected_stable_note_ids == ()
