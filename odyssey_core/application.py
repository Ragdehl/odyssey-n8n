"""Executable composition of validated Odyssey request plans.

This module owns request-level coordination only. Identity selection, reference binding,
materialization, and bulk membership remain in their existing Phase 13--16 boundaries.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import partial
from time import perf_counter
from typing import Any, Protocol, cast
from uuid import uuid4

from .atomic_facts import FactReference, parse_atomic_facts
from .bulk_update import BulkUpdateResult, execute_bulk_update
from .clarification import ClarificationChoice
from .clarification_presentation import ClarificationPresentation
from .context import ContextPackage, get_context
from .direct_note_mutations import (
    DirectNoteMutationError,
    DirectNoteMutationService,
    bind_pending_reference,
)
from .fact_selection import AtomicFactSelector
from .git_history import GitHistoryResult, GitHistorySnapshot, HistoryRecorder, HistoryStatus
from .identity_boundary import AuthenticatedActorContext, SelfBindingError, SelfBindingRepository
from .materialization import (
    BoundedNoteWriter,
    MaterializationCancelled,
    materialize_create,
    materialize_delete,
    materialize_type_migration,
    materialize_update,
)
from .note_queries import NotesQueryService
from .notes import Note, serialize_note, validate_note
from .notes.codec import parse_note
from .observability import (
    MAX_OPERATIONAL_DECISIONS,
    OperationalDecision,
    OperationalEvidence,
    OperationalOutcome,
    OperationalStage,
    ProviderCallEvidence,
    SpanRecorder,
    make_decision,
    normalize_provider_usage,
    observability_mode,
)
from .persistence import ActorInput, normalize_actor_provenance
from .reference_binding import (
    PendingReference,
    ReferenceBindingError,
    render_reference_facts,
)
from .reference_preflight import (
    ReferencePreflightError,
    RelationshipWritePreflightError,
    UnitTargetPreflight,
    current_identity_guard,
    preflight_relational_target_write_action,
    preflight_relationship_write_action,
    preflight_write_action,
    prepare_relationship_shared_fact_action,
)
from .relational_resolution import RelationalResolutionError, resolve_relational_reference
from .relationship_evidence import RelationshipEvidenceProjector
from .request_context import request_context
from .request_planning import (
    SELF_TARGET,
    DelegateAction,
    DirectDeleteAction,
    DirectMoveAction,
    DirectReplaceAction,
    GuideAction,
    KnowledgeUnit,
    PlannerClarification,
    PlannerResult,
    PropertyTarget,
    ReminderAction,
    RequestPlan,
    RetrieveAction,
    SelectionCriteria,
    WriteAction,
)
from .request_planning import PropertyChange as PlannedPropertyChange
from .resolution import ExistingEntityOutcome, resolve_existing_entity
from .schema_types import (
    approved_application_type_definitions,
    is_application_managed_type,
    writable_field_definition,
)
from .semantic_sets import (
    SemanticSetOutcome,
    SemanticSetResolution,
    resolve_semantic_set,
)
from .storage import VaultRepository
from .write_proposals import WriteProposalError, lower_write_proposal
from .write_target import WriteTargetDecision, WriteTargetOutcome


class RequestPlanner(Protocol):
    """Describe the validated planning boundary used by an application request."""

    def plan(
        self, request: str, conversation_context: Sequence[Mapping[str, str]] = ()
    ) -> PlannerResult:
        """Return one validated plan or closed clarification for a raw request."""


class ApplicationStatus(StrEnum):
    """Describe the aggregate completion state of one logical request."""

    COMPLETED = "completed"
    PARTIAL = "partial"
    NEEDS_ATTENTION = "needs_attention"
    FAILED = "failed"


class ActionStatus(StrEnum):
    """Describe the outcome of one ordered RequestPlan action."""

    COMPLETED = "completed"
    DEFERRED = "deferred"
    FAILED = "failed"


class UnitStatus(StrEnum):
    """Describe the outcome of one ordered write unit."""

    SUCCEEDED = "succeeded"
    DEFERRED = "deferred"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class PendingWorkStatus:
    """Describe whether incomplete post-plan work was made durable.

    A completed request needs no record. An incomplete request always reports whether its record was
    persisted, allowing callers to distinguish execution evidence from a later storage failure.
    """

    required: bool = False
    persisted: bool = False
    record_id: str | None = None
    error: str | None = None


class PendingWorkRecorder(Protocol):
    """Describe the small create-only pending-work boundary used after execution."""

    def record(
        self, *, user_request: str, plan: RequestPlan, result: ApplicationResult, created_at: str
    ) -> str:
        """Persist one incomplete validated request and return its durable record ID."""


@dataclass(frozen=True, slots=True)
class DependencyEvidence:
    """Explain why one source unit could not safely execute.

    Attributes:
        source_unit_index: Ordered unit that was withheld.
        target_unit_index: Referenced prerequisite unit, when applicable.
        reason: Stable bounded explanation for deferral.
        candidate_stable_ids: Safe candidate identities retained for later attention.
    """

    source_unit_index: int
    target_unit_index: int | None
    reason: str
    candidate_stable_ids: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PropertyChange:
    """One NoteSchema property changed by a persisted unit: values read before and after.

    ``previous`` is the value read from the note immediately before the effect (``None`` when the
    property was absent or the note was created); ``current`` is read back from the persisted
    note. Both come from Markdown, never from the plan.
    """

    property: str
    change: str  # "added" | "modified" | "removed"
    previous: Any = None
    current: Any = None


def confirmed_property_changes(
    schema: Mapping[str, Any], before_markdown: str | None, after_markdown: str
) -> tuple[PropertyChange, ...]:
    """Diff the declared type properties of one note before and after a persisted effect."""
    after = parse_note(after_markdown).metadata
    before = parse_note(before_markdown).metadata if before_markdown is not None else {}
    declared: list[str] = []
    for note_type in schema.get("types", ()):
        if note_type.get("id") in {before.get("type"), after.get("type")}:
            for definition in note_type.get("properties", ()):
                if definition.get("id") not in declared:
                    declared.append(definition["id"])
    changes: list[PropertyChange] = []
    for field in declared:
        previous, current = before.get(field), after.get(field)
        if previous == current:
            continue
        if previous is None:
            change = "added"
        elif current is None:
            change = "removed"
        else:
            change = "modified"
        changes.append(PropertyChange(field, change, previous, current))
    return tuple(changes)


@dataclass(frozen=True, slots=True)
class UnitResult:
    """Preserve one single-cardinality write outcome without exposing raw exceptions."""

    unit_index: int
    status: UnitStatus
    operation: str | None = None
    stable_note_id: str | None = None
    reason: str | None = None
    candidates: tuple[str, ...] = ()
    dependencies: tuple[DependencyEvidence, ...] = ()
    materially_affected: bool = True
    clarification: ClarificationPresentation | None = None
    persisted_note_name: str | None = None
    persisted_note_type: str | None = None
    persisted_facts: tuple[str, ...] = ()
    persisted_fact_locators: tuple[str, ...] = ()
    pending_references: tuple[FactReference, ...] = ()
    persisted_property_changes: tuple[PropertyChange, ...] = ()


@dataclass(frozen=True, slots=True)
class ActionResult:
    """Preserve typed evidence for one action in original planner order."""

    action_index: int
    kind: str
    status: ActionStatus
    retrieval: ContextPackage | None = None
    unit_results: tuple[UnitResult, ...] = ()
    bulk_result: BulkUpdateResult | None = None
    delegated_request: str | None = None
    delegated_selection: Any | None = None
    reason: str | None = None
    # The agent the planner chose for a support unit (GuideAction.agent), or None.
    delegated_agent: str | None = None
    semantic_set: SemanticSetResolution | None = None
    candidate_note_ids: tuple[str, ...] = ()
    relational_evidence_guard: str | None = None
    clarification: ClarificationPresentation | None = None
    apolo: Mapping[str, Any] | None = None
    affected_note_ids: tuple[str, ...] = ()
    # A confirmed reference this write created its note for: what an exact undo needs.
    reference_creation: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ApplicationResult:
    """Return stable, serializable evidence for execution of one user request."""

    request_id: str
    status: ApplicationStatus
    action_results: tuple[ActionResult, ...]
    affected_stable_note_ids: tuple[str, ...]
    planning_error: str | None = None
    clarification_code: str | None = None
    pending_work: PendingWorkStatus = PendingWorkStatus()
    history: GitHistoryResult = GitHistoryResult.disabled()
    operational: OperationalEvidence = OperationalEvidence()
    presentation_intent: str = "answer"
    note_set_selection: SelectionCriteria | None = None
    note_result_snapshot: Mapping[str, Any] | None = None
    no_op_message: str | None = None
    clarification_message: str | None = None
    clarification_options: tuple[Mapping[str, Any], ...] = ()
    clarification_resume_plan: RequestPlan | None = None
    clarification_reference: str | None = None
    message: str | None = None
    limitations: tuple[str, ...] = ()
    speaker_id: str | None = None
    feedback_report: str | None = None
    _shared_identity_ids: tuple[tuple[int, str], ...] = ()


def allocate_request_id() -> str:
    """Return one strong request correlation identifier for a logical application call."""
    return str(uuid4())


def execute_request(
    user_request: str,
    *,
    planner: RequestPlanner,
    repository: VaultRepository,
    schema: dict[str, Any],
    context_index: Any,
    semantic_index: Any,
    embedder: Any,
    contextual_reasoner: Any,
    actor: ActorInput,
    now: str,
    context_limit: int,
    writer: BoundedNoteWriter | None = None,
    fact_selector: AtomicFactSelector | None = None,
    request_id_factory: Callable[[], str] = allocate_request_id,
    authenticated_actor: AuthenticatedActorContext | None = None,
    self_binding_repository: SelfBindingRepository | None = None,
    preflight_id_allocator: Callable[[], str] | None = None,
    semantic_limit: int = 10,
    semantic_set_selector: Any = None,
    pending_recorder: PendingWorkRecorder | None = None,
    history_recorder: HistoryRecorder | None = None,
    monotonic: Callable[[], float] = perf_counter,
    conversation_context: Sequence[Mapping[str, str]] = (),
    clarification_choice: ClarificationChoice | None = None,
    managed_resource_reader: Callable[[str, str], ContextPackage] | None = None,
    before_effect: Callable[[], bool] | None = None,
    write_review: Callable[[WriteAction, Mapping[str, tuple[str | None, str]]], Mapping[str, Any]]
    | None = None,
    write_replan: Callable[[WriteAction, str], WriteAction | None] | None = None,
    reminder_executor: Callable[[ReminderAction, str], Mapping[str, Any]] | None = None,
) -> ApplicationResult:
    """Plan and execute one raw request through existing Odyssey Core primitives.

    Args:
        user_request: Raw non-empty request passed unchanged to the injected planner.
        planner: Validated PlannerResult producer; it is the only planning boundary called here.
        repository: Authoritative Markdown vault.
        schema: Active canonical schema.
        context_index: Existing rebuildable retrieval index.
        semantic_index: Existing write-target candidate index.
        embedder: Existing retrieval and resolution embedding boundary.
        contextual_reasoner: Existing bounded contextual resolver.
        actor: Persistence lifecycle actor.
        now: Explicit persistence lifecycle timestamp.
        context_limit: Explicit positive retrieval result budget.
        writer: Optional bounded UPDATE writer.
        request_id_factory: Injected one-per-request ID generator.
        authenticated_actor: Optional normalized actor context from the trusted integration
            boundary; raw headers, JWTs, and provider credentials are not accepted.
        preflight_id_allocator: Optional deterministic CREATE ID allocator.
        semantic_limit: Existing bounded semantic-resolution candidate budget.
        semantic_set_selector: Optional bounded candidate-only semantic-set selector. When absent,
            semantic-set plans defer rather than falling through to ordinary ranked retrieval.
        pending_recorder: Optional create-only durable pending-work recorder.
        history_recorder: Optional request-level local Git history recorder.
        conversation_context: Bounded visible recent turns used only by the planner to resolve
            continuity; Core never passes this text to canonical retrieval or mutation boundaries.
        write_review: Optional injected WRITE review. It applies only to cardinality-one
            WriteActions; all-matching/bulk and direct mutations stay on their existing paths.
            RuntimeComposition wires this to the existing Apolo WRITE review adapter.
        write_replan: Optional one-shot repair callback for a queued single-unit WRITE rejected
            by review before publication. It must return a replacement action from the same
            prepared unit; Core reruns the ordinary preflight/prepare/review/commit path once.

    Returns:
        One stable request result. Clarifications and planning failures perform no actions or writes.

    Raises:
        ValueError: If boundary inputs are structurally invalid.
        TypeError: If the planner returns a value other than PlannerResult.
    """
    started = monotonic()
    stages: list[OperationalStage] = []
    if not isinstance(user_request, str) or not user_request.strip():
        raise ValueError("user_request must be a non-empty string")
    request_id = request_id_factory()
    if not isinstance(request_id, str) or not request_id.strip():
        raise ValueError("request_id_factory must return a non-empty string")
    decisions: list[OperationalDecision] = []
    if authenticated_actor is not None and not isinstance(
        authenticated_actor, AuthenticatedActorContext
    ):
        raise ValueError("authenticated actor context is invalid")
    planner_started = monotonic()
    provider_recorder = _ProviderCallRecorder(monotonic, planner_started)
    try:
        with request_context(request_id):
            if getattr(planner, "is_local_replay", False):
                plan = planner.plan(user_request)
            else:
                plan = (
                    provider_recorder.invoke(
                        "planner", planner, planner.plan, user_request, conversation_context
                    )
                    if conversation_context
                    else provider_recorder.invoke("planner", planner, planner.plan, user_request)
                )
    except Exception as error:
        validation_code = getattr(error, "validation_code", None)
        validation_code = getattr(validation_code, "value", validation_code)
        _append_decision(
            decisions,
            make_decision(
                "planner.validation",
                "plan_validation",
                "failed",
                reason_code=validation_code
                if isinstance(validation_code, str)
                else "PLANNER_FAILURE",
                attributes={
                    "validation_stage": str(getattr(error, "validation_stage", "unknown"))[:64]
                },
            ),
        )
        stages.append(
            OperationalStage(
                "planner",
                OperationalOutcome.FAILED,
                _elapsed_ms(planner_started, monotonic()),
                model=getattr(planner, "model", None),
                reasoning_effort=getattr(planner, "reasoning_effort", None),
                usage=normalize_provider_usage(getattr(planner, "last_usage", None)),
                error_category=type(error).__name__,
                provider_calls=_planner_attempts(planner, provider_recorder.calls),
                start_offset_ms=_elapsed_ms(started, planner_started),
                substeps=getattr(planner, "last_spans", ()),
            )
        )
        return _with_operational(
            ApplicationResult(
                request_id,
                ApplicationStatus.FAILED,
                (),
                (),
                _safe_reason(error),
                history=(
                    GitHistoryResult(HistoryStatus.NOT_ATTEMPTED, reason="planning failed")
                    if history_recorder is not None
                    else GitHistoryResult.disabled()
                ),
            ),
            stages,
            started,
            monotonic,
            decisions,
        )
    planner_duration_ms = _elapsed_ms(planner_started, monotonic())
    if isinstance(plan, PlannerClarification):
        _append_decision(
            decisions,
            make_decision("planner", "request_plan", "clarification", reason_code=plan.code),
        )
        stages.append(
            OperationalStage(
                "planner",
                OperationalOutcome.COMPLETED,
                planner_duration_ms,
                model=getattr(planner, "model", None),
                reasoning_effort=getattr(planner, "reasoning_effort", None),
                usage=normalize_provider_usage(getattr(planner, "last_usage", None)),
                provider_calls=_planner_attempts(planner, provider_recorder.calls),
                start_offset_ms=_elapsed_ms(started, planner_started),
                substeps=getattr(planner, "last_spans", ()),
            )
        )
        stages.append(OperationalStage("pending", OperationalOutcome.SKIPPED))
        return _with_operational(
            ApplicationResult(
                request_id,
                ApplicationStatus.NEEDS_ATTENTION,
                (),
                (),
                clarification_code=plan.code,
                clarification_message=plan.message,
                clarification_options=plan.candidates,
                clarification_resume_plan=plan.resume_plan,
                clarification_reference=plan.requested_reference,
                speaker_id=plan.speaker_id,
                history=(
                    GitHistoryResult(HistoryStatus.NOT_ATTEMPTED, reason="clarification requested")
                    if history_recorder is not None
                    else GitHistoryResult.disabled()
                ),
            ),
            stages,
            started,
            monotonic,
            decisions,
        )
    if not isinstance(plan, RequestPlan):
        raise TypeError("planner must return a PlannerResult")
    if plan.no_op:
        _record_plan_decisions(decisions, plan)
        stages.append(
            OperationalStage(
                "planner",
                OperationalOutcome.COMPLETED,
                planner_duration_ms,
                model=getattr(planner, "model", None),
                reasoning_effort=getattr(planner, "reasoning_effort", None),
                usage=normalize_provider_usage(getattr(planner, "last_usage", None)),
                provider_calls=_planner_attempts(planner, provider_recorder.calls),
                start_offset_ms=_elapsed_ms(started, planner_started),
                substeps=getattr(planner, "last_spans", ()),
            )
        )
        return _with_operational(
            ApplicationResult(
                request_id,
                ApplicationStatus.COMPLETED,
                (),
                (),
                history=(
                    GitHistoryResult(HistoryStatus.NOT_ATTEMPTED, reason="no-op")
                    if history_recorder is not None
                    else GitHistoryResult.disabled()
                ),
                no_op_message=plan.no_op_message or "No changes were made.",
            ),
            stages,
            started,
            monotonic,
            decisions,
        )
    _record_plan_decisions(decisions, plan)
    planner_calls = _planner_attempts(planner, provider_recorder.calls)

    history_snapshot: GitHistorySnapshot | None = None
    history_error: str | None = None
    if history_recorder is not None:
        history_started = monotonic()
        try:
            history_snapshot = history_recorder.begin(request_id)
        except Exception as error:
            history_error = _safe_reason(error)
            stages.append(
                _stage("git", OperationalOutcome.FAILED, history_started, monotonic, error, started)
            )

    actions: list[ActionResult] = []
    affected: list[str] = []
    next_fact_ordinal = 0
    for action_index, action in enumerate(plan.actions):
        action_for_results = action
        # A request cancelled after one safe unit must not start a later unit/action.
        if action_index and before_effect is not None and not before_effect():
            break
        provider_start = len(provider_recorder.calls)
        action_started = monotonic()
        provider_recorder.origin = action_started
        action_spans = SpanRecorder(action_started, monotonic)
        measured_embedder = _MeasuredEmbedder(embedder, action_spans)
        measured_contextual_reasoner = (
            _MeasuredContextualReasoner(contextual_reasoner, provider_recorder)
            if callable(getattr(contextual_reasoner, "resolve", None))
            else contextual_reasoner
        )
        measured_writer = (
            _MeasuredWriter(writer, provider_recorder)
            if callable(getattr(writer, "write", None))
            else writer
        )
        measured_fact_selector = (
            _MeasuredFactSelector(fact_selector, provider_recorder)
            if callable(getattr(fact_selector, "select", None))
            else fact_selector
        )
        measured_semantic_set_selector = (
            _MeasuredSemanticSetSelector(semantic_set_selector, provider_recorder)
            if callable(getattr(semantic_set_selector, "select", None))
            else semantic_set_selector
        )
        if isinstance(action, RetrieveAction):
            result = _execute_retrieve(
                action_index,
                action,
                repository,
                schema,
                context_index,
                measured_embedder,
                context_limit,
                authenticated_actor,
                self_binding_repository,
                action_spans,
                semantic_index=semantic_index,
                contextual_reasoner=measured_contextual_reasoner,
                semantic_limit=semantic_limit,
                semantic_set_selector=measured_semantic_set_selector,
                clarification_choice=clarification_choice,
                allow_multiple_notes=plan.presentation_intent != "answer",
                managed_resource_reader=managed_resource_reader,
                decisions=decisions,
                before_effect=before_effect,
            )
        elif isinstance(action, WriteAction):
            if (
                action.reference_binding is not None
                and action.reference_binding.from_action is not None
            ):
                action = _binding_from_action(action, actions, repository)
            action_fact_ordinal_start = next_fact_ordinal
            unit_ordinals: tuple[tuple[int, ...], ...] = tuple(
                tuple(range(start, start + len(unit.facts)))
                for start, unit in _fact_ordinal_starts(action, next_fact_ordinal)
            )
            next_fact_ordinal += sum(len(unit.facts) for unit in action.units)
            result = _execute_write(
                action_index,
                action,
                repository,
                schema,
                semantic_index,
                measured_embedder,
                measured_contextual_reasoner,
                actor,
                now,
                measured_writer,
                semantic_limit,
                preflight_id_allocator,
                request_id,
                unit_ordinals,
                measured_fact_selector,
                measured_semantic_set_selector,
                authenticated_actor,
                self_binding_repository,
                action_spans,
                clarification_choice,
                decisions,
                before_effect,
                write_review,
                action_fact_ordinal_start,
            )
        elif isinstance(action, DirectReplaceAction):
            mutations = DirectNoteMutationService(
                repository,
                schema,
                NotesQueryService(repository, schema, context_index),
                None,
                self_binding_repository=self_binding_repository,
            )
            try:
                _, owner, _ = mutations._load_current(
                    action.note_id, action.expected_revision, action.expected_source_hash
                )
                original = next(
                    (
                        fact
                        for fact in parse_atomic_facts(owner.content)
                        if fact.locator == action.fact_locator
                    ),
                    None,
                )
                if original is None:
                    raise DirectNoteMutationError("FACT_UNAVAILABLE")
                # New links are rendered from confirmed local bindings. Only literal links
                # already present in the selected occurrence may survive unchanged.
                link_pattern = r"\[\[[^\[\]\r\n]+\]\]"
                literal_links = re.findall(link_pattern, action.replacement_fact)
                residue = re.sub(link_pattern, "", action.replacement_fact)
                if (
                    "[[" in residue
                    or "]]" in residue
                    or any(link not in original.text for link in literal_links)
                ):
                    raise DirectNoteMutationError("UNBOUND_REPLACEMENT_REFERENCE")
                used_refs = set(re.findall(r"\{(r\d+)[|}]", action.replacement_fact))
                bindings = [
                    row
                    for row in action.bindings
                    if row["ref"] in used_refs and row["state"] in {"existing", "self"}
                ]
                plain = {
                    row["ref"]: row["mention"]
                    for row in action.bindings
                    if row["state"] == "plain" and row["ref"] in used_refs
                }
                owner_ref = next(
                    (row["ref"] for row in bindings if row["stable_id"] == action.note_id), None
                )
                if owner_ref is None:
                    # The occurrence's owner need not be a participant mentioned in the replacement.
                    owner_ref = "r" + str(1 + max((int(ref[1:]) for ref in used_refs), default=-1))
                    is_self = False
                    if authenticated_actor is not None and self_binding_repository is not None:
                        is_self = (
                            self_binding_repository.resolve(
                                authenticated_actor.stable_user_id
                            ).person_note_id
                            == action.note_id
                        )
                    bindings.append(
                        {
                            "ref": owner_ref,
                            "state": "self" if is_self else "existing",
                            "stable_id": action.note_id,
                            "name": owner.metadata["name"],
                            "mention": owner.metadata["name"],
                            "type": owner.metadata["type"],
                        }
                    )
                prepared = lower_write_proposal(
                    bindings=bindings,
                    plain_refs=frozenset(plain),
                    plain_mentions=plain,
                    fact_result={
                        "fact": {"destination": owner_ref, "text": action.replacement_fact}
                    },
                    property_result={"properties": []},
                    schema=schema,
                    occurrence_date=None,
                )
                if not isinstance(prepared, RequestPlan):
                    raise DirectNoteMutationError("UNBOUND_REPLACEMENT_REFERENCE")
                write = prepared.actions[0]
                # This WRITE-shaped value is used solely for existing reference preflight and rendering;
                # it is never passed to ordinary recording or to the Writer.
                preflight = action_spans.invoke(
                    "preflight",
                    preflight_write_action,
                    write,
                    repository=repository,
                    schema=schema,
                    semantic_index=semantic_index,
                    embedder=measured_embedder,
                    contextual_reasoner=measured_contextual_reasoner,
                    semantic_limit=semantic_limit,
                    authenticated_actor=authenticated_actor,
                    self_binding_repository=self_binding_repository,
                    span_recorder=action_spans,
                )
                rendering = action_spans.invoke(
                    "reference_render", render_reference_facts, write, preflight
                )
                if rendering.pending_references or any(
                    row.outcome != WriteTargetOutcome.UPDATE for row in preflight
                ):
                    raise DirectNoteMutationError("UNBOUND_REPLACEMENT_REFERENCE")
                replacements = [
                    (
                        text,
                        write.units[index].fact_references_by_fact[0]
                        if write.units[index].fact_references_by_fact
                        else (),
                    )
                    for index, texts in enumerate(rendering.rendered_facts)
                    for text in texts
                    if preflight[index].stable_id == action.note_id
                ]
                if len(replacements) != 1:
                    raise DirectNoteMutationError("FACT_UNAVAILABLE")
                replacement, replacement_references = replacements[0]
                apply_replace = partial(
                    mutations.replace_fact,
                    note_id=action.note_id,
                    fact_locator=action.fact_locator,
                    replacement=replacement,
                    expected_revision=action.expected_revision,
                    expected_source_hash=action.expected_source_hash,
                    request_id=request_id,
                    actor=actor,
                    now=now,
                    references=replacement_references,
                )

                if write_review is not None and callable(
                    getattr(repository, "prepare_write_batch", None)
                ):
                    replaced, review, review_status = _run_reviewed_direct_mutation(
                        repository, action, write_review, before_effect, apply_replace
                    )
                else:
                    replaced, review, review_status = None, None, None
                if review_status is None and replaced is None:
                    if before_effect is not None and not before_effect():
                        review_status = "CANCELLED"
                    else:
                        replaced = apply_replace()
                if review_status is not None:
                    result = _direct_review_outcome(action_index, action, review_status, review)
            except DirectNoteMutationError as error:
                result = ActionResult(
                    action_index,
                    action.kind,
                    ActionStatus.FAILED,
                    unit_results=(
                        UnitResult(
                            0, UnitStatus.FAILED, reason=error.code, materially_affected=False
                        ),
                    ),
                    reason=error.code,
                )
            except (
                WriteProposalError,
                ReferencePreflightError,
                ReferenceBindingError,
                SelfBindingError,
                ValueError,
            ):
                result = ActionResult(
                    action_index,
                    action.kind,
                    ActionStatus.FAILED,
                    unit_results=(
                        UnitResult(
                            0,
                            UnitStatus.FAILED,
                            reason="UNBOUND_REPLACEMENT_REFERENCE",
                            materially_affected=False,
                        ),
                    ),
                    reason="UNBOUND_REPLACEMENT_REFERENCE",
                )
            else:
                if review_status is None:
                    result = ActionResult(
                        action_index,
                        action.kind,
                        ActionStatus.COMPLETED,
                        unit_results=(
                            UnitResult(
                                0,
                                UnitStatus.SUCCEEDED,
                                replaced.operation,
                                replaced.note_id,
                                materially_affected=replaced.operation != "no_change",
                            ),
                        ),
                        apolo=_review_public(review) if review is not None else None,
                    )
        elif isinstance(action, DirectMoveAction):
            # The existing move service publishes a two-note journal transaction directly and
            # cannot run inside repository PREPARE. Preserve that route; do not disable the move.
            mutations = DirectNoteMutationService(
                repository,
                schema,
                NotesQueryService(repository, schema, context_index),
                None,
                self_binding_repository=self_binding_repository,
            )
            try:
                destination_revision, destination_hash, destination_type = mutations.current_tokens(
                    action.destination_note_id
                )
                _, _, source_type = mutations.current_tokens(action.source_note_id)
                if is_application_managed_type(
                    schema, destination_type
                ) or is_application_managed_type(schema, source_type):
                    raise DirectNoteMutationError("MANAGED_RESOURCE")
                if before_effect is not None and not before_effect():
                    result = ActionResult(
                        action_index,
                        action.kind,
                        ActionStatus.DEFERRED,
                        unit_results=(UnitResult(0, UnitStatus.DEFERRED, reason="CANCELLED"),),
                    )
                    actions.append(result)
                    break
                moved = mutations.move_fact(
                    source_note_id=action.source_note_id,
                    destination_note_id=action.destination_note_id,
                    fact_locator=action.fact_locator,
                    expected_source_revision=action.expected_source_revision,
                    expected_source_hash=action.expected_source_hash,
                    expected_destination_revision=destination_revision,
                    expected_destination_hash=destination_hash,
                    request_id=request_id,
                    actor=actor,
                    now=now,
                )
            except DirectNoteMutationError as error:
                result = ActionResult(
                    action_index,
                    action.kind,
                    ActionStatus.FAILED,
                    unit_results=(
                        UnitResult(
                            0, UnitStatus.FAILED, reason=error.code, materially_affected=False
                        ),
                    ),
                    reason=error.code,
                )
            else:
                result = ActionResult(
                    action_index,
                    action.kind,
                    ActionStatus.COMPLETED,
                    unit_results=(
                        UnitResult(0, UnitStatus.SUCCEEDED, moved.operation, moved.note_id),
                    ),
                    affected_note_ids=(action.source_note_id, action.destination_note_id),
                )
        elif isinstance(action, DirectDeleteAction):
            # The enclosing request already owns history and index refresh. No separate writer or history.
            mutations = DirectNoteMutationService(
                repository,
                schema,
                NotesQueryService(repository, schema, context_index),
                None,
                self_binding_repository=self_binding_repository,
            )
            try:
                if action.fact_locator is None:
                    revision, source_hash, note_type = mutations.current_tokens(action.note_id)
                    if is_application_managed_type(schema, note_type):
                        raise DirectNoteMutationError("MANAGED_RESOURCE")
                    apply_delete = partial(
                        mutations.delete_note,
                        note_id=action.note_id,
                        expected_revision=revision,
                        expected_source_hash=source_hash,
                        request_id=request_id,
                        actor=actor,
                        now=now,
                    )
                else:
                    apply_delete = partial(
                        mutations.delete_fact,
                        note_id=action.note_id,
                        fact_locator=action.fact_locator,
                        expected_revision=action.expected_revision,
                        expected_source_hash=action.expected_source_hash,
                        request_id=request_id,
                        actor=actor,
                        now=now,
                    )
                if write_review is not None and callable(
                    getattr(repository, "prepare_write_batch", None)
                ):
                    deleted, review, review_status = _run_reviewed_direct_mutation(
                        repository, action, write_review, before_effect, apply_delete
                    )
                else:
                    review, review_status = None, None
                    if before_effect is not None and not before_effect():
                        review_status = "CANCELLED"
                        deleted = None
                    else:
                        deleted = apply_delete()
                if review_status is not None:
                    result = _direct_review_outcome(action_index, action, review_status, review)
            except DirectNoteMutationError as error:
                result = ActionResult(
                    action_index,
                    action.kind,
                    ActionStatus.FAILED,
                    unit_results=(
                        UnitResult(
                            0, UnitStatus.FAILED, reason=error.code, materially_affected=False
                        ),
                    ),
                    reason=error.code,
                )
            else:
                if review_status is None:
                    result = ActionResult(
                        action_index,
                        action.kind,
                        ActionStatus.COMPLETED,
                        unit_results=(
                            UnitResult(0, UnitStatus.SUCCEEDED, deleted.operation, deleted.note_id),
                        ),
                        apolo=_review_public(review) if review is not None else None,
                    )
        elif isinstance(action, DelegateAction):
            result = ActionResult(
                action_index,
                action.kind,
                ActionStatus.DEFERRED,
                delegated_request=action.request,
                delegated_selection=action.selection,
                reason="DELEGATED_CAPABILITY",
            )
        elif isinstance(action, GuideAction):
            result = ActionResult(
                action_index,
                action.kind,
                ActionStatus.DEFERRED,
                delegated_request=action.request,
                reason="GUIDE_RESPONSE_PENDING",
                delegated_agent=action.agent,
            )
        elif isinstance(action, ReminderAction):
            # Operational reminder effect, executed in plan order like other effects. The key
            # is stable for this request and action so a queue retry never duplicates it.
            if reminder_executor is None:
                result = ActionResult(
                    action_index, action.kind, ActionStatus.FAILED, reason="REMINDERS_UNAVAILABLE"
                )
            else:
                try:
                    outcome = reminder_executor(action, f"{request_id}:{action_index}")
                except ValueError as error:
                    result = ActionResult(
                        action_index,
                        action.kind,
                        ActionStatus.FAILED,
                        reason="REMINDER_REJECTED",
                        apolo={"source": "reminders", "error": _safe_reason(error)},
                    )
                else:
                    result = ActionResult(
                        action_index,
                        action.kind,
                        ActionStatus.COMPLETED,
                        apolo={
                            "answer": action.confirmation,
                            "source": "reminders",
                            "reminder": dict(outcome),
                        },
                    )
                    # A note-backed reminder (24/12) is a note this request wrote: it joins the
                    # request's Git record, index refresh and persisted-note cards.
                    note_id = outcome.get("id") if outcome.get("note_path") else None
                    if isinstance(note_id, str) and note_id not in affected:
                        affected.append(note_id)
        else:  # RequestPlan validation should make this unreachable.
            raise TypeError("RequestPlan contains an unsupported action type")
        if (
            isinstance(action, WriteAction)
            and write_replan is not None
            and result.reason == "WRITE_REVIEW_REVISE"
            and result.status is ActionStatus.DEFERRED
            and result.apolo is not None
            and isinstance(result.apolo.get("feedback"), str)
            and result.apolo["feedback"].strip()
            and (before_effect is None or before_effect())
        ):
            feedback = result.apolo["feedback"].strip()
            try:
                replacement_action = write_replan(action, feedback)
            except Exception:
                replacement_action = None
            if isinstance(replacement_action, WriteAction):
                replacement_ordinals: tuple[tuple[int, ...], ...] = tuple(
                    tuple(range(start, start + len(unit.facts)))
                    for start, unit in _fact_ordinal_starts(
                        replacement_action, action_fact_ordinal_start
                    )
                )
                result = _execute_write(
                    action_index,
                    replacement_action,
                    repository,
                    schema,
                    semantic_index,
                    measured_embedder,
                    measured_contextual_reasoner,
                    actor,
                    now,
                    measured_writer,
                    semantic_limit,
                    preflight_id_allocator,
                    request_id,
                    replacement_ordinals,
                    measured_fact_selector,
                    measured_semantic_set_selector,
                    authenticated_actor,
                    self_binding_repository,
                    action_spans,
                    clarification_choice,
                    decisions,
                    before_effect,
                    write_review,
                    action_fact_ordinal_start,
                )
                action_for_results = replacement_action
                if result.status is ActionStatus.COMPLETED:
                    next_fact_ordinal = action_fact_ordinal_start + sum(
                        len(unit.persisted_facts) for unit in result.unit_results
                    )
        actions.append(result)
        _append_decision(
            decisions,
            make_decision(
                f"core.action[{action_index}]",
                action.kind,
                result.status.value,
                reason_code=result.reason,
                action_index=action_index,
                counts={
                    "candidate_count": len(result.candidate_note_ids),
                    "unit_count": len(result.unit_results),
                    "affected_count": len(_affected_ids(result)),
                    "selected_note_count": (
                        len(getattr(result.retrieval, "items", ())) if result.retrieval else 0
                    ),
                    "related_evidence_count": (
                        len(getattr(result.retrieval, "related_items", ()))
                        if result.retrieval
                        else 0
                    ),
                },
                attributes={
                    "presentation_intent": plan.presentation_intent,
                },
            ),
        )
        if isinstance(action, RetrieveAction):
            selected_count = len(getattr(result.retrieval, "items", ())) if result.retrieval else 0
            related_count = (
                len(getattr(result.retrieval, "related_items", ())) if result.retrieval else 0
            )
            _append_decision(
                decisions,
                make_decision(
                    f"core.action[{action_index}].selection",
                    "candidate_selection",
                    "selected" if selected_count or related_count else "no_matches",
                    reason_code=(
                        "FILTERS_RETURNED_NO_MATCHES"
                        if action.plan.filters and not selected_count and not related_count
                        else None
                    ),
                    action_index=action_index,
                    counts={
                        "filter_count": len(action.plan.filters),
                        "selected_note_count": selected_count,
                        "related_evidence_count": related_count,
                    },
                    attributes={
                        "type": action.plan.type or "unspecified",
                        "selector": _selector_kind(action.plan),
                        "filter_fields": ",".join(
                            sorted({item.field for item in action.plan.filters})
                        )[:96],
                    },
                ),
            )
        for unit_result in result.unit_results:
            unit = (
                action_for_results.units[unit_result.unit_index]
                if isinstance(action_for_results, WriteAction)
                else None
            )
            _append_decision(
                decisions,
                make_decision(
                    f"core.action[{action_index}].unit[{unit_result.unit_index}]",
                    unit.intent if unit is not None else "write_unit",
                    unit_result.status.value,
                    reason_code=unit_result.reason,
                    action_index=action_index,
                    unit_index=unit_result.unit_index,
                    counts={"candidate_count": len(unit_result.candidates)},
                    attributes={
                        "operation": unit_result.operation or "none",
                        "target_type": unit.target.type or "unspecified" if unit else "unspecified",
                        "reference_roles": ",".join(sorted({ref.role for ref in unit.references}))[
                            :96
                        ]
                        if unit
                        else "",
                        "property_count": len(unit.properties) if unit else 0,
                        "fact_count": len(unit.facts) if unit else 0,
                    },
                    details={
                        "planned_fact": "\n".join(unit.facts) if unit else "",
                    },
                ),
            )
        affected.extend(_affected_ids(result))
        stages.append(
            OperationalStage(
                f"action.{action.kind}",
                _action_operational_outcome(result.status),
                _elapsed_ms(action_started, monotonic()),
                provider_calls=tuple(provider_recorder.calls[provider_start:]),
                start_offset_ms=_elapsed_ms(started, action_started),
                substeps=action_spans.spans,
            )
        )
    planner_stage = OperationalStage(
        "planner",
        OperationalOutcome.COMPLETED,
        planner_duration_ms,
        model=getattr(planner, "model", None),
        reasoning_effort=getattr(planner, "reasoning_effort", None),
        usage=normalize_provider_usage(getattr(planner, "last_usage", None)),
        provider_calls=planner_calls,
        start_offset_ms=_elapsed_ms(started, planner_started),
        substeps=getattr(planner, "last_spans", ()),
    )
    stages.insert(0, planner_stage)
    result = ApplicationResult(
        request_id,
        _overall_status(actions),
        tuple(actions),
        tuple(affected),
        history=(
            GitHistoryResult(HistoryStatus.FAILED, reason=history_error)
            if history_error is not None
            else GitHistoryResult.disabled()
        ),
        presentation_intent=plan.presentation_intent,
        limitations=plan.limitations,
        note_set_selection=(
            plan.actions[0].plan
            if plan.presentation_intent != "answer" and isinstance(plan.actions[0], RetrieveAction)
            else None
        ),
    )
    if history_recorder is not None and history_error is None and history_snapshot is not None:
        history_started = monotonic()
        try:
            history = history_recorder.record(
                request_id=request_id,
                snapshot=history_snapshot,
                affected_stable_note_ids=result.affected_stable_note_ids,
                repository=repository,
                schema=schema,
            )
        except Exception as error:
            history = GitHistoryResult(HistoryStatus.FAILED, reason=_safe_reason(error))
            history_outcome = OperationalOutcome.FAILED
            history_error_category = type(error).__name__
        else:
            history_outcome = (
                OperationalOutcome.COMPLETED
                if history.status in {HistoryStatus.COMMITTED, HistoryStatus.NO_CHANGES}
                else OperationalOutcome.SKIPPED
            )
            history_error_category = None
        stages.append(
            OperationalStage(
                "git",
                history_outcome,
                _elapsed_ms(history_started, monotonic()),
                error_category=history_error_category,
                start_offset_ms=_elapsed_ms(started, history_started),
            )
        )
        result = replace(result, history=history)
    unresolved_for_pending = tuple(
        action
        for action in actions
        if action.status is not ActionStatus.COMPLETED and action.kind not in {"guide", "reminder"}
    )
    if not unresolved_for_pending:
        # GuideAction is a Runtime-owned handoff completed immediately after Core returns;
        # it is not durable pending work and the pending repository does not execute guides.
        stages.append(OperationalStage("pending", OperationalOutcome.SKIPPED))
        return _with_operational(result, stages, started, monotonic, decisions)
    if pending_recorder is None:
        stages.append(OperationalStage("pending", OperationalOutcome.UNAVAILABLE))
        return _with_operational(
            replace(
                result,
                pending_work=PendingWorkStatus(
                    required=True, error="pending recorder is not configured"
                ),
            ),
            stages,
            started,
            monotonic,
            decisions,
        )
    pending_started = monotonic()
    try:
        record_id = pending_recorder.record(
            user_request=user_request, plan=plan, result=result, created_at=now
        )
    except Exception as error:
        stages.append(
            _stage("pending", OperationalOutcome.FAILED, pending_started, monotonic, error, started)
        )
        return _with_operational(
            replace(
                result,
                pending_work=PendingWorkStatus(required=True, error=_safe_reason(error)),
            ),
            stages,
            started,
            monotonic,
            decisions,
        )
    stages.append(
        OperationalStage(
            "pending",
            OperationalOutcome.COMPLETED,
            _elapsed_ms(pending_started, monotonic()),
            start_offset_ms=_elapsed_ms(started, pending_started),
        )
    )
    return _with_operational(
        replace(
            result,
            pending_work=PendingWorkStatus(required=True, persisted=True, record_id=record_id),
        ),
        stages,
        started,
        monotonic,
        decisions,
    )


def _execute_retrieve(
    action_index: int,
    action: RetrieveAction,
    repository: VaultRepository,
    schema: dict[str, Any],
    context_index: Any,
    embedder: Any,
    context_limit: int,
    authenticated_actor: AuthenticatedActorContext | None,
    self_binding_repository: SelfBindingRepository | None,
    spans: SpanRecorder,
    semantic_index: Any = None,
    contextual_reasoner: Any = None,
    semantic_limit: int = 10,
    semantic_set_selector: Any = None,
    clarification_choice: ClarificationChoice | None = None,
    allow_multiple_notes: bool = False,
    managed_resource_reader: Callable[[str, str], ContextPackage] | None = None,
    decisions: list[OperationalDecision] | None = None,
    before_effect: Callable[[], bool] | None = None,
) -> ActionResult:
    """Execute retrieval, restricting relational intent to its exact current member identities."""
    if action.atlas_context is not None:
        if before_effect is not None and not before_effect():
            return ActionResult(
                action_index, action.kind, ActionStatus.DEFERRED, reason="CANCELLED"
            )
        # The integrated READ chain already produced its authoritative evidence
        # and answer. Do not reopen identity selection or run a second search.
        return ActionResult(
            action_index,
            action.kind,
            ActionStatus.COMPLETED,
            retrieval=action.atlas_context,
            apolo=action.apolo,
        )
    if action.plan.link_scope is not None:
        return ActionResult(
            action_index,
            action.kind,
            ActionStatus.DEFERRED,
            reason="UNSUPPORTED_RETRIEVAL_LINK_SCOPE",
        )
    resource = (
        next(
            (
                item
                for item in approved_application_type_definitions(schema)
                if item["id"] == action.plan.type and item.get("managed_by") == "calendar"
            ),
            None,
        )
        if action.plan.type is not None
        else None
    )
    if resource is not None:
        if managed_resource_reader is None:
            return ActionResult(
                action_index,
                action.kind,
                ActionStatus.DEFERRED,
                reason="managed_reader_unavailable",
            )
        try:
            package = spans.invoke(
                "managed_resource_read",
                managed_resource_reader,
                action.plan.type,
                action.plan.query,
            )
        except Exception as error:
            return ActionResult(
                action_index, action.kind, ActionStatus.FAILED, reason=_safe_reason(error)
            )
        return ActionResult(action_index, action.kind, ActionStatus.COMPLETED, retrieval=package)
    if action.result_shape == "collection" or action.plan.semantic_set is not None:
        if not callable(getattr(semantic_set_selector, "select", None)):
            return ActionResult(
                action_index,
                action.kind,
                ActionStatus.DEFERRED,
                reason="semantic_set_selector_unavailable",
            )
        try:
            semantic_set = spans.invoke(
                "semantic_set_resolution",
                resolve_semantic_set,
                action.plan.semantic_set,
                query=action.plan.query,
                repository=repository,
                schema=schema,
                selector=semantic_set_selector,
                collection_subject=action.plan.collection_subject,
                authenticated_actor=authenticated_actor,
                self_binding_repository=self_binding_repository,
            )
        except Exception as error:
            return ActionResult(
                action_index, action.kind, ActionStatus.FAILED, reason=_safe_reason(error)
            )
        if semantic_set.outcome is not SemanticSetOutcome.ANSWERABLE:
            return ActionResult(
                action_index,
                action.kind,
                ActionStatus.DEFERRED,
                semantic_set=semantic_set,
                reason=semantic_set.outcome.value,
            )
        return ActionResult(
            action_index,
            action.kind,
            ActionStatus.COMPLETED,
            semantic_set=semantic_set,
        )
    allowed_note_ids: frozenset[str] | None = None
    if action.plan.entity is not None and not allow_multiple_notes:
        try:
            resolution = spans.invoke(
                "singular_identity_resolution",
                resolve_existing_entity,
                action.plan.entity,
                action.plan.query,
                type=action.plan.type,
                repository=repository,
                schema=schema,
                semantic_index=semantic_index,
                embedder=embedder,
                contextual_reasoner=contextual_reasoner,
                semantic_limit=semantic_limit,
            )
        except Exception as error:
            return ActionResult(
                action_index, action.kind, ActionStatus.FAILED, reason=_safe_reason(error)
            )
        _append_decision(
            decisions if decisions is not None else [],
            make_decision(
                "core.identity_resolution",
                "singular_selector",
                resolution.outcome.value.lower(),
                action_index=action_index,
                counts={
                    "candidate_count": len(resolution.candidate_ids),
                    "selected_count": 1 if resolution.id is not None else 0,
                },
                attributes={"type": action.plan.type or "unspecified"},
            ),
        )
        if resolution.offers_clarification:
            if clarification_choice is None:
                return ActionResult(
                    action_index,
                    action.kind,
                    ActionStatus.DEFERRED,
                    reason="ambiguous_existing_target",
                    candidate_note_ids=resolution.candidate_ids,
                    clarification=resolution.clarification,
                )
            still_offered = clarification_choice.stable_id in resolution.candidate_ids
        elif resolution.outcome is ExistingEntityOutcome.RESOLVED:
            still_offered = (
                resolution.id == clarification_choice.stable_id if clarification_choice else True
            )
        else:
            return ActionResult(
                action_index,
                action.kind,
                ActionStatus.DEFERRED,
                reason="unresolved_existing_target",
            )
        if not still_offered:
            return ActionResult(
                action_index,
                action.kind,
                ActionStatus.DEFERRED,
                reason="clarification_scope_changed",
            )
        allowed_note_ids = frozenset(
            {clarification_choice.stable_id if clarification_choice else resolution.id}
        )
    if clarification_choice is not None and action.plan.relational_reference is None:
        if (
            action.result_shape != "single"
            or action.plan.entity is None
            or action.plan.relational_reference is not None
            or action.plan.self_target is not None
            or action.plan.link_scope is not None
        ):
            return ActionResult(
                action_index,
                action.kind,
                ActionStatus.DEFERRED,
                reason="clarification_scope_changed",
            )
        try:
            if (
                current_identity_guard(repository, schema, clarification_choice.stable_id)
                != clarification_choice.evidence_guard
            ):
                raise ValueError("clarification evidence changed")
        except Exception:
            return ActionResult(
                action_index,
                action.kind,
                ActionStatus.DEFERRED,
                reason="clarification_evidence_changed",
            )
        allowed_note_ids = frozenset({clarification_choice.stable_id})
    if action.plan.relational_reference is not None:
        try:
            resolved = spans.invoke(
                "relational_resolution",
                resolve_relational_reference,
                action.plan,
                repository=repository,
                schema=schema,
                semantic_index=semantic_index,
                embedder=embedder,
                contextual_reasoner=contextual_reasoner,
                semantic_limit=semantic_limit,
                authenticated_actor=authenticated_actor,
                self_binding_repository=self_binding_repository,
                semantic_set_selector=semantic_set_selector,
                allow_identity_clarification=True,
                chosen_identity_id=(
                    clarification_choice.stable_id if clarification_choice is not None else None
                ),
            )
        except RelationalResolutionError as error:
            _append_decision(
                decisions if decisions is not None else [],
                make_decision(
                    "core.relational_resolution",
                    "source_binding",
                    "unresolved",
                    reason_code=error.args[0] if error.args else "relational_source_unresolved",
                    action_index=action_index,
                    counts={"candidate_count": len(error.candidate_ids)},
                    attributes={
                        "relation_members": action.plan.relational_reference.members,
                        "direction": "source_to_target",
                    },
                ),
            )
            return ActionResult(
                action_index,
                action.kind,
                ActionStatus.DEFERRED,
                reason=str(error),
                candidate_note_ids=error.candidate_ids,
                relational_evidence_guard=error.evidence_guard,
                clarification=error.clarification,
            )
        except Exception as error:
            return ActionResult(
                action_index, action.kind, ActionStatus.FAILED, reason=_safe_reason(error)
            )
        allowed_note_ids = frozenset(target.id for target in resolved.targets)
        _append_decision(
            decisions if decisions is not None else [],
            make_decision(
                "core.relational_resolution",
                "source_binding",
                "resolved" if allowed_note_ids else "incomplete",
                reason_code=None if allowed_note_ids else "relational_evidence_incomplete",
                action_index=action_index,
                counts={"selected_target_count": len(allowed_note_ids), "grounded_fact_count": 1},
                attributes={
                    "relation_members": action.plan.relational_reference.members,
                    "direction": resolved.direction.value,
                },
            ),
        )
        if not allowed_note_ids:
            return ActionResult(
                action_index,
                action.kind,
                ActionStatus.DEFERRED,
                reason="relational_evidence_incomplete",
            )
        if clarification_choice is not None:
            if clarification_choice.stable_id not in allowed_note_ids:
                return ActionResult(
                    action_index,
                    action.kind,
                    ActionStatus.DEFERRED,
                    reason="clarification_scope_changed",
                )
            try:
                if (
                    clarification_choice.source_evidence_guard is not None
                    and resolved.evidence_guard != clarification_choice.source_evidence_guard
                ):
                    raise ValueError("relational source evidence changed")
                if (
                    current_identity_guard(repository, schema, clarification_choice.stable_id)
                    != clarification_choice.evidence_guard
                ):
                    raise ValueError("clarification evidence changed")
            except Exception:
                return ActionResult(
                    action_index,
                    action.kind,
                    ActionStatus.DEFERRED,
                    reason="clarification_evidence_changed",
                )
            allowed_note_ids = frozenset({clarification_choice.stable_id})
    if action.plan.self_target is not None:
        if action.plan.self_target != "self":
            _record_self_resolution(
                decisions, action_index, "unavailable", "self_identity_unavailable"
            )
            return ActionResult(
                action_index, action.kind, ActionStatus.DEFERRED, reason="self_identity_unavailable"
            )
        if authenticated_actor is None or self_binding_repository is None:
            _record_self_resolution(
                decisions, action_index, "unavailable", "self_identity_unavailable"
            )
            return ActionResult(
                action_index, action.kind, ActionStatus.DEFERRED, reason="self_identity_unavailable"
            )
        try:
            binding = self_binding_repository.resolve(authenticated_actor.stable_user_id)
        except SelfBindingError:
            _record_self_resolution(
                decisions, action_index, "unavailable", "self_identity_unavailable"
            )
            return ActionResult(
                action_index, action.kind, ActionStatus.DEFERRED, reason="self_identity_unavailable"
            )
        allowed_note_ids = frozenset({binding.person_note_id})
        _record_self_resolution(decisions, action_index, "resolved", None)
    try:
        context_kwargs: dict[str, Any] = {}
        if allowed_note_ids is not None:
            context_kwargs["allowed_note_ids"] = allowed_note_ids
        context = spans.invoke(
            "retrieval",
            get_context,
            repository,
            schema,
            context_index,
            embedder,
            query=action.plan.query,
            limit=context_limit,
            type=action.plan.type,
            filters=action.plan.filters,
            **context_kwargs,
        )
    except Exception as error:
        return ActionResult(
            action_index, action.kind, ActionStatus.FAILED, reason=_safe_reason(error)
        )
    if before_effect is not None and not before_effect():
        return ActionResult(action_index, action.kind, ActionStatus.DEFERRED, reason="CANCELLED")
    return ActionResult(action_index, action.kind, ActionStatus.COMPLETED, retrieval=context)


def _execute_write(
    action_index: int,
    action: WriteAction,
    repository: VaultRepository,
    schema: dict[str, Any],
    semantic_index: Any,
    embedder: Any,
    contextual_reasoner: Any,
    actor: ActorInput,
    now: str,
    writer: BoundedNoteWriter | None,
    semantic_limit: int,
    id_allocator: Callable[[], str] | None,
    request_id: str,
    unit_ordinals: tuple[tuple[int, ...], ...],
    fact_selector: AtomicFactSelector | None,
    semantic_set_selector: Any | None,
    authenticated_actor: AuthenticatedActorContext | None,
    self_binding_repository: SelfBindingRepository | None,
    spans: SpanRecorder,
    clarification_choice: ClarificationChoice | None = None,
    decisions: list[OperationalDecision] | None = None,
    before_effect: Callable[[], bool] | None = None,
    write_review: Callable[[WriteAction, Mapping[str, tuple[str | None, str]]], Mapping[str, Any]]
    | None = None,
    fact_ordinal_start: int = 0,
) -> ActionResult:
    """Execute one write action without reopening target decisions or reference binding."""
    if any(
        unit.target.relational_reference is not None and not unit.reference_lookup_only
        for unit in action.units
    ):
        return _execute_relational_write(
            action_index,
            action,
            repository,
            schema,
            semantic_index,
            embedder,
            contextual_reasoner,
            actor,
            now,
            writer,
            semantic_limit,
            id_allocator,
            request_id,
            unit_ordinals,
            fact_selector,
            semantic_set_selector,
            authenticated_actor,
            self_binding_repository,
            spans,
            clarification_choice,
            decisions,
            before_effect=before_effect,
            write_review=write_review,
        )
    cardinalities = {unit.cardinality for unit in action.units}
    if len(cardinalities) != 1:
        return ActionResult(
            action_index,
            action.kind,
            ActionStatus.DEFERRED,
            unit_results=tuple(
                UnitResult(index, UnitStatus.DEFERRED, reason="UNSUPPORTED_MIXED_CARDINALITY")
                for index, _ in enumerate(action.units)
            ),
            reason="UNSUPPORTED_MIXED_CARDINALITY",
        )
    if cardinalities == {"all_matching"}:
        review_outcome: dict[str, Any] | None = {} if write_review is not None else None
        return _execute_bulk(
            action_index,
            action,
            repository,
            schema,
            actor,
            now,
            writer,
            request_id,
            unit_ordinals[0],
            before_effect=before_effect,
            write_review=write_review,
            review_outcome=review_outcome,
        )
    try:
        kwargs: dict[str, Any] = {}
        if id_allocator is not None:
            kwargs["id_allocator"] = id_allocator
        if clarification_choice is not None:
            kwargs["clarification_choice"] = clarification_choice
        if action.atlas_bindings:
            kwargs["atlas_bindings"] = dict(action.atlas_bindings)
        if action.authorized_new_targets:
            kwargs["authorized_new_targets"] = {
                index: (name, note_type) for index, name, note_type in action.authorized_new_targets
            }
        preflight = spans.invoke(
            "preflight",
            preflight_write_action,
            action,
            repository=repository,
            schema=schema,
            semantic_index=semantic_index,
            embedder=embedder,
            contextual_reasoner=contextual_reasoner,
            semantic_limit=semantic_limit,
            authenticated_actor=authenticated_actor,
            self_binding_repository=self_binding_repository,
            span_recorder=spans,
            semantic_set_selector=semantic_set_selector,
            **kwargs,
        )
        executable = action
        rendering = spans.invoke("reference_render", render_reference_facts, executable, preflight)
    except Exception as error:
        return ActionResult(
            action_index, action.kind, ActionStatus.FAILED, reason=_safe_reason(error)
        )
    results = _execute_single_units(
        executable,
        preflight,
        rendering.pending_references,
        rendering.rendered_facts,
        repository,
        schema,
        actor,
        now,
        writer,
        request_id,
        unit_ordinals,
        fact_selector,
        spans,
        decisions,
        action_index=action_index,
        before_effect=before_effect,
        write_review=write_review,
        review_outcome=(review_outcome := {}) if write_review is not None else None,
        binding_outcome=(binding_outcome := {}),
    )
    if write_review is not None:
        return _reviewed_write_result(action_index, action, results, review_outcome)
    return ActionResult(
        action_index,
        action.kind,
        _action_status(results),
        unit_results=tuple(results),
        reason=binding_outcome.get("failure"),
        reference_creation=binding_outcome if "created_note_id" in binding_outcome else None,
    )


def _relational_clarification_still_valid(
    resolved: Any,
    choice: ClarificationChoice,
    repository: VaultRepository,
    schema: dict[str, Any],
) -> bool:
    """Revalidate the chosen identity and relationship guard before mutation."""
    return (
        len(resolved.targets) == 1
        and resolved.targets[0].id == choice.stable_id
        and resolved.evidence_guard == choice.source_evidence_guard
        and current_identity_guard(repository, schema, choice.stable_id) == choice.evidence_guard
    )


def _prepare_relational_write_preflight(
    action: WriteAction,
    unit: KnowledgeUnit,
    resolved: Any,
    relational_index: int,
    unit_ordinals: tuple[tuple[int, ...], ...],
    *,
    repository: VaultRepository,
    schema: dict[str, Any],
    semantic_index: Any,
    embedder: Any,
    contextual_reasoner: Any,
    semantic_limit: int,
    id_allocator: Callable[[], str] | None,
    semantic_set_selector: Any | None,
    authenticated_actor: AuthenticatedActorContext | None,
    self_binding_repository: SelfBindingRepository | None,
    spans: SpanRecorder,
) -> tuple[WriteAction, tuple[UnitTargetPreflight, ...], tuple[tuple[int, ...], ...]]:
    """Prepare either shared-fact or singular-target relational preflight outside execution flow."""
    relation = unit.target.relational_reference
    if relation is None:
        raise RelationshipWritePreflightError("Relationship target is unavailable")
    projector = RelationshipEvidenceProjector(repository, schema)
    kwargs: dict[str, Any] = {}
    if id_allocator is not None:
        kwargs["id_allocator"] = id_allocator
    common = {
        "relationship_projector": projector,
        "repository": repository,
        "schema": schema,
        "semantic_index": semantic_index,
        "embedder": embedder,
        "contextual_reasoner": contextual_reasoner,
        "semantic_limit": semantic_limit,
        "authenticated_actor": authenticated_actor,
        "self_binding_repository": self_binding_repository,
        "span_recorder": spans,
        "semantic_set_selector": semantic_set_selector,
        **kwargs,
    }
    if relation.members == "complete_set":
        if len(action.units) != 1:
            raise RelationshipWritePreflightError("Shared relationship fact must be one unit")
        executable, binding = prepare_relationship_shared_fact_action(unit, resolved)
        preflight = spans.invoke(
            "preflight", preflight_relationship_write_action, executable, binding, **common
        )
        ordinals = (unit_ordinals[0], *(((),) * len(resolved.targets)))
        return executable, preflight, ordinals
    preflight = spans.invoke(
        "preflight",
        preflight_relational_target_write_action,
        action,
        resolved,
        target_unit_index=relational_index,
        **common,
    )
    return action, preflight, unit_ordinals


def _execute_relational_write(
    action_index: int,
    action: WriteAction,
    repository: VaultRepository,
    schema: dict[str, Any],
    semantic_index: Any,
    embedder: Any,
    contextual_reasoner: Any,
    actor: ActorInput,
    now: str,
    writer: BoundedNoteWriter | None,
    semantic_limit: int,
    id_allocator: Callable[[], str] | None,
    request_id: str,
    unit_ordinals: tuple[tuple[int, ...], ...],
    fact_selector: AtomicFactSelector | None,
    semantic_set_selector: Any | None,
    authenticated_actor: AuthenticatedActorContext | None,
    self_binding_repository: SelfBindingRepository | None,
    spans: SpanRecorder,
    clarification_choice: ClarificationChoice | None = None,
    decisions: list[OperationalDecision] | None = None,
    before_effect: Callable[[], bool] | None = None,
    write_review: Callable[[WriteAction, Mapping[str, tuple[str | None, str]]], Mapping[str, Any]]
    | None = None,
) -> ActionResult:
    """Route one relational write through current evidence and relationship-only preflight."""
    relational_indexes = tuple(
        index
        for index, candidate in enumerate(action.units)
        if candidate.target.relational_reference is not None and not candidate.reference_lookup_only
    )
    if len(relational_indexes) != 1 or any(
        candidate.cardinality != "one" for candidate in action.units
    ):
        return ActionResult(
            action_index,
            action.kind,
            ActionStatus.DEFERRED,
            reason="UNSUPPORTED_RELATIONAL_WRITE_SHAPE",
        )
    relational_index = relational_indexes[0]
    unit = action.units[relational_index]
    relation = unit.target.relational_reference
    if relation is None:
        return ActionResult(
            action_index,
            action.kind,
            ActionStatus.DEFERRED,
            reason="UNSUPPORTED_RELATIONAL_WRITE_SHAPE",
        )
    try:
        resolved = spans.invoke(
            "relational_resolution",
            resolve_relational_reference,
            unit.target,
            repository=repository,
            schema=schema,
            semantic_index=semantic_index,
            embedder=embedder,
            contextual_reasoner=contextual_reasoner,
            semantic_limit=semantic_limit,
            authenticated_actor=authenticated_actor,
            self_binding_repository=self_binding_repository,
            semantic_set_selector=semantic_set_selector,
            fallback_identity_clarification=relation.members == "one",
            refine_singular_with_query=True,
            chosen_identity_id=(
                clarification_choice.stable_id if clarification_choice is not None else None
            ),
        )
        _append_decision(
            decisions if decisions is not None else [],
            make_decision(
                "core.relational_resolution",
                "source_binding",
                "resolved",
                action_index=action_index,
                unit_index=relational_index,
                counts={"selected_target_count": len(resolved.targets), "grounded_fact_count": 1},
                attributes={
                    "relation_members": relation.members,
                    "direction": resolved.direction.value,
                },
            ),
        )
        if clarification_choice is not None and not _relational_clarification_still_valid(
            resolved, clarification_choice, repository, schema
        ):
            return ActionResult(
                action_index,
                action.kind,
                ActionStatus.DEFERRED,
                reason="clarification_evidence_changed",
            )
        executable, preflight, ordinals = _prepare_relational_write_preflight(
            action,
            unit,
            resolved,
            relational_index,
            unit_ordinals,
            repository=repository,
            schema=schema,
            semantic_index=semantic_index,
            embedder=embedder,
            contextual_reasoner=contextual_reasoner,
            semantic_limit=semantic_limit,
            id_allocator=id_allocator,
            semantic_set_selector=semantic_set_selector,
            authenticated_actor=authenticated_actor,
            self_binding_repository=self_binding_repository,
            spans=spans,
        )
        rendering = spans.invoke("reference_render", render_reference_facts, executable, preflight)
        if rendering.pending_references:
            raise RelationshipWritePreflightError("Relationship member binding is incomplete")
    except RelationalResolutionError as error:
        _append_decision(
            decisions if decisions is not None else [],
            make_decision(
                "core.relational_resolution",
                "source_binding",
                "unresolved",
                reason_code=error.args[0] if error.args else "relational_source_unresolved",
                action_index=action_index,
                unit_index=relational_index,
                counts={"candidate_count": len(error.candidate_ids)},
                attributes={"relation_members": relation.members},
            ),
        )
        return ActionResult(
            action_index,
            action.kind,
            ActionStatus.DEFERRED,
            reason=str(error),
            candidate_note_ids=error.candidate_ids,
            relational_evidence_guard=error.evidence_guard,
            clarification=error.clarification,
        )
    except RelationshipWritePreflightError as error:
        return ActionResult(action_index, action.kind, ActionStatus.DEFERRED, reason=str(error))
    except Exception as error:
        return ActionResult(
            action_index, action.kind, ActionStatus.FAILED, reason=_safe_reason(error)
        )
    results = _execute_single_units(
        executable,
        preflight,
        rendering.pending_references,
        rendering.rendered_facts,
        repository,
        schema,
        actor,
        now,
        writer,
        request_id,
        ordinals,
        fact_selector,
        spans,
        decisions,
        action_index=action_index,
        before_effect=before_effect,
        write_review=write_review,
        review_outcome=(review_outcome := {}) if write_review is not None else None,
    )
    if write_review is not None:
        if relation.members == "complete_set":
            results = results[:1]
        return _reviewed_write_result(action_index, executable, results, review_outcome)
    if relation.members == "complete_set":
        results = results[:1]
    return ActionResult(
        action_index,
        action.kind,
        _action_status(results),
        unit_results=tuple(results),
    )


def _execute_bulk(
    action_index: int,
    action: WriteAction,
    repository: VaultRepository,
    schema: dict[str, Any],
    actor: ActorInput,
    now: str,
    writer: BoundedNoteWriter | None,
    request_id: str,
    fact_ordinals: tuple[int, ...],
    *,
    before_effect: Callable[[], bool] | None = None,
    write_review: Callable[[WriteAction, Mapping[str, tuple[str | None, str]]], Mapping[str, Any]]
    | None = None,
    review_outcome: dict[str, Any] | None = None,
) -> ActionResult:
    """Execute one or more independent all-matching updates through the existing bulk primitive."""
    if len(action.units) != 1:
        return ActionResult(
            action_index, action.kind, ActionStatus.DEFERRED, reason="UNSUPPORTED_MULTI_UNIT_BULK"
        )
    try:
        if write_review is None:
            result = execute_bulk_update(
                action.units[0],
                repository=repository,
                schema=schema,
                actor=actor,
                now=now,
                writer=writer,
                request_id=request_id,
                fact_ordinals=fact_ordinals,
                before_effect=before_effect,
            )
        else:
            prepare_factory = getattr(repository, "prepare_write_batch", None)
            if not callable(prepare_factory):
                raise ValueError("prepare_write_batch_unavailable")
            with prepare_factory() as delta:
                result = execute_bulk_update(
                    action.units[0],
                    repository=repository,
                    schema=schema,
                    actor=actor,
                    now=now,
                    writer=writer,
                    request_id=request_id,
                    fact_ordinals=fact_ordinals,
                )
            if result.status not in {"SUCCESS", "EMPTY_SET"} or result.failed:
                if review_outcome is not None:
                    review_outcome["status"] = "not_completed"
                return ActionResult(
                    action_index,
                    action.kind,
                    ActionStatus.DEFERRED
                    if result.status.startswith("CANCELLED")
                    else ActionStatus.FAILED,
                    reason=f"BULK_PREPARE_{result.status}",
                )
            if delta:
                review = write_review(action, dict(delta))
                if not isinstance(review, Mapping) or review.get("decision") not in {
                    "accept",
                    "revise",
                }:
                    raise ValueError("write review must return decision accept or revise")
                if review_outcome is not None:
                    review_outcome.update(
                        status="revise" if review["decision"] == "revise" else "accepted",
                        review=dict(review),
                    )
                if review["decision"] == "revise":
                    return ActionResult(
                        action_index,
                        action.kind,
                        ActionStatus.DEFERRED,
                        reason="WRITE_REVIEW_REVISE",
                        apolo=_review_public(review),
                    )
                if before_effect is not None and not before_effect():
                    if review_outcome is not None:
                        review_outcome["status"] = "cancelled"
                    return ActionResult(
                        action_index, action.kind, ActionStatus.DEFERRED, reason="CANCELLED"
                    )
                _publish_prepared_delta(repository, delta)
            elif review_outcome is not None:
                review_outcome["status"] = "no_changes"
    except Exception as error:
        return ActionResult(
            action_index, action.kind, ActionStatus.FAILED, reason=_safe_reason(error)
        )
    status = (
        ActionStatus.COMPLETED
        if result.status in {"SUCCESS", "EMPTY_SET"}
        else (ActionStatus.FAILED if result.status == "FAILURE" else ActionStatus.DEFERRED)
    )
    return ActionResult(
        action_index,
        action.kind,
        status,
        bulk_result=result,
        apolo=(
            _review_public(review_outcome.get("review"))
            if write_review is not None
            and review_outcome
            and review_outcome.get("status") == "accepted"
            else None
        ),
    )


def _review_public(review: Mapping[str, Any]) -> Mapping[str, Any]:
    """Keep only public review fields and expose success text after commit."""
    return {
        key: review.get(key)
        for key in ("decision", "feedback", "explanation", "success_message")
        if key in review
    }


def _run_reviewed_direct_mutation(
    repository: VaultRepository,
    action: Any,
    write_review: Callable[[Any, Mapping[str, tuple[str | None, str]]], Mapping[str, Any]],
    before_effect: Callable[[], bool] | None,
    execute: Callable[[], Any],
) -> tuple[Any | None, Mapping[str, Any] | None, str | None]:
    """Prepare an existing direct-mutation service result, review its exact delta, then publish."""
    with repository.prepare_write_batch() as delta:
        mutation = execute()
    if not delta:
        return mutation, None, None
    try:
        review = write_review(action, dict(delta))
    except Exception:
        return None, None, "WRITE_REVIEW_FAILED"
    if not isinstance(review, Mapping) or review.get("decision") not in {"accept", "revise"}:
        return None, None, "WRITE_REVIEW_FAILED"
    if review["decision"] == "revise":
        return None, review, "WRITE_REVIEW_REVISE"
    if before_effect is not None and not before_effect():
        return None, None, "CANCELLED"
    try:
        _publish_prepared_delta(repository, delta)
    except Exception:
        return None, None, "WRITE_REVIEW_COMMIT_FAILED"
    return mutation, review, None


def _direct_review_outcome(
    action_index: int,
    action: Any,
    reason: str,
    review: Mapping[str, Any] | None,
) -> ActionResult:
    """Map uncommitted direct review outcomes without exposing staged effects as success."""
    deferred = reason in {"WRITE_REVIEW_REVISE", "CANCELLED"}
    status = ActionStatus.DEFERRED if deferred else ActionStatus.FAILED
    unit_status = UnitStatus.DEFERRED if deferred else UnitStatus.FAILED
    return ActionResult(
        action_index,
        action.kind,
        status,
        unit_results=(UnitResult(0, unit_status, reason=reason, materially_affected=False),),
        reason=reason,
        apolo=_review_public(review)
        if reason == "WRITE_REVIEW_REVISE" and review is not None
        else None,
    )


def _publish_prepared_delta(
    repository: VaultRepository, delta: Mapping[str, tuple[str | None, str]]
) -> None:
    """Publish the reviewed image once through the repository's existing transaction boundary."""
    if len(delta) >= 2:
        repository.replace_text_batch(dict(delta))
        return
    if not delta:
        return
    path, (before, after) = next(iter(delta.items()))
    with repository.atomic_write_batch():
        if before is None:
            repository.create_text(path, after)
        else:
            repository.replace_text_if_unchanged(path, before, after)


class _ReferenceBindingError(Exception):
    """The confirmed reference could not be linked: the whole write rolls back."""


def _binding_from_action(
    action: WriteAction, done: Sequence[ActionResult], repository: VaultRepository
) -> WriteAction:
    """Bind to the reminder an earlier action of this plan created, as it is now on disk.

    Technical only: that action's result names the reminder note. Without it (the reminder
    failed or was not created) the binding cannot match, so the write creates nothing.
    """
    binding = action.reference_binding
    source = next((r for r in done if r.action_index == binding.from_action), None)
    reminder = (source.apolo or {}).get("reminder") if source is not None else None
    path = reminder.get("note_path") if isinstance(reminder, Mapping) else None
    try:
        raw = repository.read_text(path) if isinstance(path, str) and path else None
        note = parse_note(raw) if raw is not None else None
    except Exception:  # noqa: BLE001 - an unreadable source fails the binding check below
        raw = note = None
    if raw is None or note is None or source.status is not ActionStatus.COMPLETED:
        resolved = replace(binding, note_path="", from_action=None)
    else:
        resolved = replace(
            binding,
            note_id=str(note.metadata.get("id")),
            note_path=path,
            expected_revision=note.metadata.get("revision"),
            expected_source_hash=hashlib.sha256(raw.encode("utf-8")).hexdigest(),
            from_action=None,
        )
    return replace(action, reference_binding=resolved)


def _check_reference_binding(binding: Any, repository: VaultRepository) -> None:
    """Before any effect: the source note is the one the person saw (same revision and bytes)."""
    try:
        raw = repository.read_text(binding.note_path)
        note = parse_note(raw)
    except Exception as error:
        raise _ReferenceBindingError("REFERENCE_BINDING_STALE") from error
    if (
        note.metadata.get("id") != binding.note_id
        or note.metadata.get("deleted") is True
        or note.metadata.get("revision") != binding.expected_revision
        or hashlib.sha256(raw.encode("utf-8")).hexdigest() != binding.expected_source_hash
    ):
        raise _ReferenceBindingError("REFERENCE_BINDING_STALE")


def _bind_confirmed_reference(
    action: WriteAction,
    results: Sequence[UnitResult],
    repository: VaultRepository,
    schema: dict[str, Any],
    actor: ActorInput,
    now: str,
) -> dict[str, Any]:
    """Inside the write's batch: point the confirmed reference at the note this write created.

    The created note is the authorized CREATE with the confirmed name and type. The source note is
    read as this batch left it (the write may have changed it too) and only that reference
    changes. Any failure raises, so the batch rolls the creation back as well.
    """
    binding = action.reference_binding
    index = next(
        (
            unit_index
            for unit_index, name, note_type in action.authorized_new_targets
            if name == binding.new_name and note_type == binding.new_type
        ),
        None,
    )
    created = results[index] if index is not None and index < len(results) else None
    if (
        created is None
        or created.status is not UnitStatus.SUCCEEDED
        or not created.stable_note_id
        or created.persisted_note_type not in (None, binding.new_type)
    ):
        raise _ReferenceBindingError("REFERENCE_BINDING_TARGET_MISSING")
    try:
        raw = repository.read_text(binding.note_path)
        note = parse_note(raw)
        if binding.form == "reminder_pending":
            from .reminder_notes import bind_reminder_pending

            metadata, body, previous = bind_reminder_pending(
                note.metadata, note.content, binding.reference_index, created.stable_note_id
            )
        else:
            body, previous = bind_pending_reference(
                note.content, binding.fact_locator, binding.reference_index, created.stable_note_id
            )
            metadata = dict(note.metadata)
    except Exception as error:
        raise _ReferenceBindingError("REFERENCE_BINDING_UNAVAILABLE") from error
    provenance = normalize_actor_provenance(actor)
    if binding.note_path not in repository.active_write_batch_delta():
        metadata["revision"] = int(metadata["revision"]) + 1
    metadata.update({"updated_at": now, "updated_by": provenance})
    after = Note(metadata, body)
    try:
        validate_note(after, schema)
        repository.replace_text_if_unchanged(binding.note_path, raw, serialize_note(after))
    except Exception as error:
        raise _ReferenceBindingError("REFERENCE_BINDING_UNAVAILABLE") from error
    return {
        "source_note_id": binding.note_id,
        "form": binding.form,
        "fact_locator": binding.fact_locator,
        "reference_index": binding.reference_index,
        "created_note_id": created.stable_note_id,
        "created_name": binding.new_name,
        "created_type": binding.new_type,
        "previous_reference": previous,
        # Exact images of everything this request changed, for an undo that refuses if any
        # changed since. Runtime keeps them server-side; they are never sent to the client.
        "changes": {
            path: [before, after_text]
            for path, (before, after_text) in repository.active_write_batch_delta().items()
        },
    }


def _execute_single_units(
    action: WriteAction,
    preflight: tuple[UnitTargetPreflight, ...],
    pending: tuple[PendingReference, ...],
    rendered_facts: tuple[tuple[str, ...], ...],
    repository: VaultRepository,
    schema: dict[str, Any],
    actor: ActorInput,
    now: str,
    writer: BoundedNoteWriter | None,
    request_id: str,
    unit_ordinals: tuple[tuple[int, ...], ...],
    fact_selector: AtomicFactSelector | None,
    spans: SpanRecorder,
    decisions: list[OperationalDecision] | None = None,
    *,
    action_index: int = 0,
    before_effect: Callable[[], bool] | None = None,
    write_review: Callable[[WriteAction, Mapping[str, tuple[str | None, str]]], Mapping[str, Any]]
    | None = None,
    review_outcome: dict[str, Any] | None = None,
    binding_outcome: dict[str, Any] | None = None,
) -> list[UnitResult]:
    """Execute a multi-unit write as one failure-atomic repository batch."""
    if action.reference_binding is not None:
        try:
            if write_review is not None or not callable(
                getattr(repository, "atomic_write_batch", None)
            ):
                raise _ReferenceBindingError("REFERENCE_BINDING_UNSUPPORTED")
            _check_reference_binding(action.reference_binding, repository)
        except _ReferenceBindingError as error:
            if binding_outcome is not None:
                binding_outcome["failure"] = str(error)
            return [
                UnitResult(i, UnitStatus.FAILED, reason=str(error), materially_affected=False)
                for i in range(len(action.units))
            ]
    if pending:
        units = list(action.units)
        references_by_unit: dict[int, dict[int, list[FactReference]]] = {}
        for item in pending:
            if not (0 <= item.source_unit_index < len(units)):
                continue
            unit = units[item.source_unit_index]
            fact_index = next(
                (
                    index
                    for index, fact in enumerate(unit.facts)
                    if f"{{{{ref:{item.local_reference_index}}}}}" in fact
                ),
                None,
            )
            if fact_index is None:
                continue
            rows = references_by_unit.setdefault(item.source_unit_index, {})
            if not rows:
                rows.update(
                    {
                        index: list(values)
                        for index, values in enumerate(unit.fact_references_by_fact)
                    }
                )
            rows.setdefault(fact_index, []).append(
                FactReference(
                    role="pending_reference",
                    mention=item.mention,
                    target_id=None,
                    reason=item.reason,
                    candidate_ids=item.candidate_stable_ids,
                )
            )
        for unit_index, by_fact in references_by_unit.items():
            units[unit_index] = replace(
                units[unit_index],
                fact_references_by_fact=tuple(
                    tuple(by_fact.get(index, ())) for index in range(len(units[unit_index].facts))
                ),
            )
        action = replace(action, units=tuple(units))
    if write_review is not None:
        return _execute_prepared_single_units(
            action,
            preflight,
            pending,
            rendered_facts,
            repository,
            schema,
            actor,
            now,
            writer,
            request_id,
            unit_ordinals,
            fact_selector,
            spans,
            decisions,
            action_index=action_index,
            before_effect=before_effect,
            write_review=write_review,
            review_outcome=review_outcome,
        )
    batch_factory = getattr(repository, "atomic_write_batch", None)
    if not callable(batch_factory):
        return _execute_single_units_inner(
            action,
            preflight,
            pending,
            rendered_facts,
            repository,
            schema,
            actor,
            now,
            writer,
            request_id,
            unit_ordinals,
            fact_selector,
            spans,
            decisions,
            action_index=action_index,
            before_effect=before_effect,
        )
    try:
        with batch_factory():
            results = _execute_single_units_inner(
                action,
                preflight,
                pending,
                rendered_facts,
                repository,
                schema,
                actor,
                now,
                writer,
                request_id,
                unit_ordinals,
                fact_selector,
                spans,
                decisions,
                action_index=action_index,
                before_effect=before_effect,
                atomic=True,
            )
            failed = any(result.status is UnitStatus.FAILED for result in results)
            cancelled = any(
                result.status is UnitStatus.DEFERRED and result.reason == "CANCELLED"
                for result in results
            )
            if failed or cancelled:
                raise _AtomicWriteAbort(results, cancelled=cancelled and not failed)
            if action.reference_binding is not None:
                try:
                    outcome = _bind_confirmed_reference(
                        action, results, repository, schema, actor, now
                    )
                except _ReferenceBindingError as error:
                    if binding_outcome is not None:
                        binding_outcome["failure"] = str(error)
                    raise _AtomicWriteAbort(
                        [replace(result, status=UnitStatus.FAILED) for result in results],
                        cancelled=False,
                    ) from error
                if binding_outcome is not None:
                    binding_outcome.update(outcome)
            return results
    except _AtomicWriteAbort as abort:
        return [
            replace(
                result,
                status=UnitStatus.DEFERRED if abort.cancelled else UnitStatus.FAILED,
                stable_note_id=None,
                reason="CANCELLED" if abort.cancelled else "ATOMIC_WRITE_ROLLED_BACK",
                materially_affected=False,
                persisted_note_name=None,
                persisted_note_type=None,
                persisted_facts=(),
            )
            if result.status is UnitStatus.SUCCEEDED and result.materially_affected
            else replace(
                result,
                stable_note_id=None,
                reason="ATOMIC_WRITE_ROLLED_BACK",
                materially_affected=False,
                persisted_note_name=None,
                persisted_note_type=None,
                persisted_facts=(),
            )
            if result.status is UnitStatus.FAILED
            else replace(result, reason="CANCELLED", dependencies=())
            if abort.cancelled
            and result.status is UnitStatus.DEFERRED
            and result.reason == "DEPENDENCY_FAILED"
            else result
            for result in abort.results
        ]


def _execute_prepared_single_units(
    action: WriteAction,
    preflight: tuple[UnitTargetPreflight, ...],
    pending: tuple[PendingReference, ...],
    rendered_facts: tuple[tuple[str, ...], ...],
    repository: VaultRepository,
    schema: dict[str, Any],
    actor: ActorInput,
    now: str,
    writer: BoundedNoteWriter | None,
    request_id: str,
    unit_ordinals: tuple[tuple[int, ...], ...],
    fact_selector: AtomicFactSelector | None,
    spans: SpanRecorder,
    decisions: list[OperationalDecision] | None,
    *,
    action_index: int,
    before_effect: Callable[[], bool] | None,
    write_review: Callable[[WriteAction, Mapping[str, tuple[str | None, str]]], Mapping[str, Any]],
    review_outcome: dict[str, Any] | None,
) -> list[UnitResult]:
    """Materialize through existing Core logic in memory, review its final images, then publish."""
    prepare_factory = getattr(repository, "prepare_write_batch", None)
    if not callable(prepare_factory):
        if review_outcome is not None:
            review_outcome.update(status="failed", reason="prepare_write_batch_unavailable")
        return [
            UnitResult(i, UnitStatus.FAILED, reason="prepare_write_batch_unavailable")
            for i in range(len(action.units))
        ]

    try:
        with prepare_factory() as delta:
            results = _execute_single_units_inner(
                action,
                preflight,
                pending,
                rendered_facts,
                repository,
                schema,
                actor,
                now,
                writer,
                request_id,
                unit_ordinals,
                fact_selector,
                spans,
                decisions,
                action_index=action_index,
                before_effect=before_effect,
                atomic=True,
            )
        if _action_status(results) is not ActionStatus.COMPLETED:
            if review_outcome is not None:
                review_outcome["status"] = "not_completed"
            return _clear_prepared_effects(results, reason="PREPARED_NOT_PUBLISHED")
        if not delta:
            if review_outcome is not None:
                review_outcome["status"] = "no_changes"
            return _clear_prepared_effects(results, reason="NO_CHANGES")

        review = write_review(action, dict(delta))
        if not isinstance(review, Mapping) or review.get("decision") not in {"accept", "revise"}:
            raise ValueError("write review must return decision accept or revise")
        if review_outcome is not None:
            review_outcome["review"] = dict(review)
        if review["decision"] == "revise":
            if review_outcome is not None:
                review_outcome["status"] = "revise"
            return _clear_prepared_effects(results, reason="WRITE_REVIEW_REVISE")
        if before_effect is not None and not before_effect():
            if review_outcome is not None:
                review_outcome["status"] = "cancelled"
            return _clear_prepared_effects(results, reason="CANCELLED")

        _publish_prepared_delta(repository, delta)
        if review_outcome is not None:
            review_outcome["status"] = "accepted"
        return results
    except Exception as error:
        if review_outcome is not None:
            review_outcome.update(status="failed", reason=_safe_reason(error))
        return [
            UnitResult(i, UnitStatus.FAILED, reason=_safe_reason(error), materially_affected=False)
            for i in range(len(action.units))
        ]


def _clear_prepared_effects(results: list[UnitResult], *, reason: str) -> list[UnitResult]:
    """Remove evidence that describes only staged Markdown rather than published effects."""
    return [
        replace(
            result,
            status=(
                UnitStatus.DEFERRED
                if result.status is UnitStatus.SUCCEEDED and reason != "NO_CHANGES"
                else result.status
            ),
            stable_note_id=None,
            reason=reason if result.status is UnitStatus.SUCCEEDED else result.reason or reason,
            materially_affected=False,
            persisted_note_name=None,
            persisted_note_type=None,
            persisted_facts=(),
            persisted_fact_locators=(),
        )
        for result in results
    ]


def _reviewed_write_result(
    action_index: int,
    action: WriteAction,
    results: list[UnitResult],
    review_outcome: Mapping[str, Any],
) -> ActionResult:
    """Attach the review's Circe feedback, exposing a success draft only after publication."""
    status = review_outcome.get("status")
    review = review_outcome.get("review")
    apolo: Mapping[str, Any] | None = None
    if isinstance(review, Mapping):
        apolo_values = {
            key: review.get(key) for key in ("decision", "feedback", "explanation") if key in review
        }
        if status == "accepted":
            apolo_values["success_message"] = review.get("success_message")
        apolo = apolo_values
    if status == "revise":
        return ActionResult(
            action_index,
            action.kind,
            ActionStatus.DEFERRED,
            unit_results=tuple(results),
            reason="WRITE_REVIEW_REVISE",
            apolo=apolo,
        )
    if status == "failed":
        return ActionResult(
            action_index,
            action.kind,
            ActionStatus.FAILED,
            unit_results=tuple(results),
            reason=str(review_outcome.get("reason") or "WRITE_REVIEW_FAILED"),
        )
    if status == "cancelled":
        return ActionResult(
            action_index,
            action.kind,
            ActionStatus.DEFERRED,
            unit_results=tuple(results),
            reason="CANCELLED",
        )
    return ActionResult(
        action_index,
        action.kind,
        _action_status(results),
        unit_results=tuple(results),
        apolo=apolo,
        reason=("NO_CHANGES" if status == "no_changes" else None),
    )


class _AtomicWriteAbort(Exception):
    """Carry unit outcomes out of a repository batch to request rollback."""

    def __init__(self, results: list[UnitResult], *, cancelled: bool = False) -> None:
        self.results = results
        self.cancelled = cancelled


def _execute_single_units_inner(
    action: WriteAction,
    preflight: tuple[UnitTargetPreflight, ...],
    pending: tuple[PendingReference, ...],
    rendered_facts: tuple[tuple[str, ...], ...],
    repository: VaultRepository,
    schema: dict[str, Any],
    actor: ActorInput,
    now: str,
    writer: BoundedNoteWriter | None,
    request_id: str,
    unit_ordinals: tuple[tuple[int, ...], ...],
    fact_selector: AtomicFactSelector | None,
    spans: SpanRecorder,
    decisions: list[OperationalDecision] | None = None,
    *,
    action_index: int = 0,
    before_effect: Callable[[], bool] | None = None,
    atomic: bool = False,
) -> list[UnitResult]:
    """Run safe units in deterministic dependency order while preserving independent outcomes.

    ``atomic`` says the caller publishes all units or none. Only then may notes this write
    creates that link to each other in a cycle be created together: a fact link already names
    its target's preallocated path, and a property naming a note not created yet is applied to
    the created note once that target exists, in the same transaction.
    """

    def pending_secondary_reference(index: int, target: UnitTargetPreflight) -> bool:
        relational_member = (
            any(
                reference.selection is not None
                and reference.selection.relational_reference is not None
                for source in action.units
                for reference in source.references
            )
            or action.units[index].target.relational_reference is not None
        )
        return target.reference_only and not relational_member

    dependencies, links = _create_dependencies(action, preflight)
    # Link edges between notes of one create cycle no longer order them (atomic writes only).
    relaxed_targets: dict[int, set[int]] = {}
    if atomic:
        cyclic = set(_cyclic_nodes(dependencies))
        for source, target_index in sorted(links):
            if source in cyclic and target_index in cyclic:
                dependencies[source].discard(target_index)
                relaxed_targets.setdefault(source, set()).add(target_index)
    relaxed_nodes = set(relaxed_targets) | {
        target_index for targets in relaxed_targets.values() for target_index in targets
    }
    postponed_links: dict[int, list[PropertyTarget]] = {}
    results: dict[int, UnitResult] = {}
    for index, target in enumerate(preflight):
        unit = action.units[index]
        _append_decision(
            decisions if decisions is not None else [],
            make_decision(
                "core.write_target",
                "target_resolution",
                target.outcome.value.lower(),
                reason_code=target.reason,
                action_index=action_index,
                unit_index=index,
                counts={
                    "candidate_count": len(target.candidate_note_ids),
                    "selected_count": 1 if target.outcome is WriteTargetOutcome.UPDATE else 0,
                },
                attributes={
                    "target_type": unit.target.type or "unspecified",
                    "intent": unit.intent,
                    "reference_only": target.reference_only,
                    "reference_roles": ",".join(sorted({ref.role for ref in unit.references}))[:96],
                },
            ),
        )
        if target.outcome is WriteTargetOutcome.NEEDS_CLARIFICATION:
            if pending_secondary_reference(index, target):
                results[index] = UnitResult(
                    index,
                    UnitStatus.SUCCEEDED,
                    operation="REFERENCE_PENDING",
                    reason=target.reason,
                    candidates=target.candidate_note_ids,
                    materially_affected=False,
                )
            else:
                results[index] = UnitResult(
                    index,
                    UnitStatus.DEFERRED,
                    reason=target.reason,
                    candidates=target.candidate_note_ids,
                    clarification=target.clarification,
                )
    # A simple request represents one fact, even if the planner lowers it to
    # several units. Do not persist any of them when a target is unresolved.
    blocking_results = {
        i: value for i, value in results.items() if value.operation != "REFERENCE_PENDING"
    }
    if blocking_results:
        blocker = min(blocking_results)
        for index in range(len(action.units)):
            if index not in results:
                results[index] = UnitResult(
                    index,
                    UnitStatus.DEFERRED,
                    reason="DEPENDENCY_FAILED",
                    dependencies=(DependencyEvidence(index, blocker, "DEPENDENCY_FAILED"),),
                )
        return [results[index] for index in range(len(action.units))]
    for cycle_index in _cyclic_nodes(dependencies):
        if cycle_index not in results:
            results[cycle_index] = UnitResult(
                cycle_index,
                UnitStatus.DEFERRED,
                reason="CYCLIC_CREATE_DEPENDENCY",
                dependencies=(DependencyEvidence(cycle_index, None, "CYCLIC_CREATE_DEPENDENCY"),),
            )
    blocking_results = {
        i: value for i, value in results.items() if value.operation != "REFERENCE_PENDING"
    }
    if blocking_results:
        blocker = min(blocking_results)
        for index in range(len(action.units)):
            if index not in results:
                results[index] = UnitResult(
                    index,
                    UnitStatus.DEFERRED,
                    reason="DEPENDENCY_FAILED",
                    dependencies=(DependencyEvidence(index, blocker, "DEPENDENCY_FAILED"),),
                )
        return [results[index] for index in range(len(action.units))]
    for index in _topological_order(dependencies):
        if index in results:
            continue
        failed_dependency = next(
            (
                dep
                for dep in dependencies[index]
                if dep in results and results[dep].status is not UnitStatus.SUCCEEDED
            ),
            None,
        )
        if failed_dependency is not None:
            results[index] = UnitResult(
                index,
                UnitStatus.DEFERRED,
                reason="DEPENDENCY_FAILED",
                dependencies=(DependencyEvidence(index, failed_dependency, "DEPENDENCY_FAILED"),),
            )
            continue
        waiting = {
            target_index
            for target_index in relaxed_targets.get(index, ())
            if target_index not in results
        }
        unit, postponed = _bind_property_targets(
            action.units[index], index, preflight, waiting=waiting
        )
        if postponed:
            postponed_links[index] = postponed
        target = preflight[index]
        if before_effect is not None and not before_effect():
            results[index] = UnitResult(index, UnitStatus.DEFERRED, reason="CANCELLED")
            break
        if target.reference_only and target.outcome is not WriteTargetOutcome.CREATE:
            results[index] = UnitResult(
                index,
                UnitStatus.SUCCEEDED,
                operation="REFERENCE_BOUND",
                stable_note_id=target.stable_id,
                materially_affected=False,
            )
            continue
        decision = WriteTargetDecision(target.outcome, existing_note_id=target.stable_id)
        writer_output_markdown: str | None = None
        # The note as it is immediately before this effect, to report confirmed property
        # changes. Presentation evidence only: an unreadable note omits them.
        before_markdown: str | None = None
        before_readable = target.outcome is WriteTargetOutcome.CREATE
        if not before_readable and unit.intent != "delete" and target.path:
            try:
                before_markdown = repository.read_text(target.path)
                before_readable = True
            except Exception:
                before_markdown = None

        def observe_writer_output(body: str) -> None:
            nonlocal writer_output_markdown
            writer_output_markdown = body

        try:
            if target.outcome is WriteTargetOutcome.CREATE:
                persisted = spans.invoke(
                    f"unit[{index}].materialize",
                    materialize_create,
                    unit,
                    target,
                    unit_index=index,
                    repository=repository,
                    schema=schema,
                    actor=actor,
                    now=now,
                    rendered_facts=rendered_facts[index],
                    request_id=request_id,
                    fact_ordinals=unit_ordinals[index],
                    before_effect=before_effect,
                )
            elif unit.intent == "delete":
                persisted = spans.invoke(
                    f"unit[{index}].materialize",
                    materialize_delete,
                    unit,
                    decision,
                    repository=repository,
                    schema=schema,
                    actor=actor,
                    now=now,
                )
            elif unit.destination_type is not None:
                persisted = spans.invoke(
                    f"unit[{index}].materialize",
                    materialize_type_migration,
                    unit,
                    decision,
                    repository=repository,
                    schema=schema,
                    actor=actor,
                    now=now,
                )
            else:
                update_kwargs: dict[str, Any] = {
                    "repository": repository,
                    "schema": schema,
                    "writer": writer,
                    "rendered_facts": rendered_facts[index],
                    "request_id": request_id,
                    "fact_ordinals": unit_ordinals[index],
                    "fact_selector": fact_selector,
                    "before_effect": before_effect,
                }
                if observability_mode() == "deep":
                    update_kwargs["writer_output_observer"] = observe_writer_output
                persisted = spans.invoke(
                    f"unit[{index}].materialize",
                    materialize_update,
                    unit,
                    decision,
                    actor=actor,
                    now=now,
                    **update_kwargs,
                )
        except MaterializationCancelled:
            results[index] = UnitResult(
                index, UnitStatus.DEFERRED, operation=target.outcome.value, reason="CANCELLED"
            )
            break
        except Exception as error:
            results[index] = UnitResult(
                index,
                UnitStatus.FAILED,
                operation=target.outcome.value,
                stable_note_id=target.stable_id,
                reason=_safe_reason(error),
            )
            _append_decision(
                decisions if decisions is not None else [],
                make_decision(
                    "core.materialization",
                    "markdown_persist",
                    "failed",
                    reason_code=type(error).__name__,
                    action_index=action_index,
                    unit_index=index,
                    attributes={
                        "intent": unit.intent,
                        "target_type": unit.target.type or "unspecified",
                    },
                ),
            )
            break
        else:
            results[index] = UnitResult(
                index,
                UnitStatus.SUCCEEDED,
                operation=persisted.operation.value,
                stable_note_id=persisted.id,
            )
            persisted_facts: tuple[str, ...] = ()
            persisted_fact_locators: tuple[str, ...] = ()
            persisted_note_name: str | None = None
            persisted_note_type: str | None = None
            persisted_markdown: str | None = None
            persisted_property_changes: tuple[PropertyChange, ...] = ()
            try:
                persisted_markdown = repository.read_text(persisted.path)
                persisted_note = parse_note(persisted_markdown)
                persisted_note_name = str(persisted_note.metadata.get("name") or "") or None
                persisted_note_type = str(persisted_note.metadata.get("type") or "") or None
                persisted_request_facts = tuple(
                    fact
                    for fact in parse_atomic_facts(persisted_markdown)
                    if fact.request_id == request_id
                )
                persisted_facts = tuple(fact.text for fact in persisted_request_facts)
                persisted_fact_locators = tuple(fact.locator for fact in persisted_request_facts)
                if before_readable and unit.intent != "delete":
                    try:
                        persisted_property_changes = confirmed_property_changes(
                            schema, before_markdown, persisted_markdown
                        )
                    except Exception:
                        persisted_property_changes = ()
                pending_references = tuple(
                    reference
                    for fact in persisted_request_facts
                    for reference in fact.pending_references
                )
            except Exception:
                # The durable effect remains successful; omit presentation evidence if it cannot
                # be read back rather than substituting planned or generated text.
                persisted_facts = ()
                pending_references = ()
            results[index] = replace(
                results[index],
                persisted_note_name=persisted_note_name,
                persisted_note_type=persisted_note_type,
                persisted_facts=persisted_facts,
                persisted_fact_locators=persisted_fact_locators,
                pending_references=pending_references,
                persisted_property_changes=persisted_property_changes,
            )
            _append_decision(
                decisions if decisions is not None else [],
                make_decision(
                    "core.materialization",
                    "markdown_persist",
                    persisted.operation.value.lower(),
                    action_index=action_index,
                    unit_index=index,
                    counts={
                        "planned_fact_count": len(unit.facts),
                        "rendered_fact_count": len(rendered_facts[index]),
                        "persisted_fact_count": len(persisted_facts),
                    },
                    attributes={
                        "intent": unit.intent,
                        "target_type": unit.target.type or "unspecified",
                    },
                    details={
                        "planned_fact": "\n".join(unit.facts),
                        "rendered_fact": "\n".join(rendered_facts[index]),
                        "writer_output": writer_output_markdown or "",
                        "persisted_fact": "\n".join(persisted_facts)
                        if observability_mode() == "deep"
                        else "",
                        "persisted_markdown": (persisted_markdown or "")
                        if observability_mode() == "deep"
                        else "",
                    },
                ),
            )
    if postponed_links:
        _apply_postponed_links(
            action,
            preflight,
            results,
            postponed_links,
            relaxed_nodes,
            repository=repository,
            schema=schema,
            actor=actor,
            now=now,
            spans=spans,
        )
    if len(results) < len(action.units):
        blocker = next(
            (index for index, result in results.items() if result.status is UnitStatus.FAILED),
            None,
        )
        for index in range(len(action.units)):
            if index not in results:
                results[index] = UnitResult(
                    index,
                    UnitStatus.DEFERRED,
                    reason="DEPENDENCY_FAILED",
                    dependencies=(DependencyEvidence(index, blocker, "DEPENDENCY_FAILED"),),
                )
    return [results[index] for index in range(len(action.units))]


def _fact_ordinal_starts(action: WriteAction, start: int) -> tuple[tuple[int, KnowledgeUnit], ...]:
    """Return each unit paired with its request-plan fact-ordinal start."""
    pairs: list[tuple[int, KnowledgeUnit]] = []
    current = start
    for unit in action.units:
        pairs.append((current, unit))
        current += len(unit.facts)
    return tuple(pairs)


def _create_dependencies(
    action: WriteAction, preflight: tuple[UnitTargetPreflight, ...]
) -> tuple[dict[int, set[int]], set[tuple[int, int]]]:
    """Order reference creates and same-note mutations while preserving corrected properties.

    Also returns the (source, target) edges that only exist because a fact or a property of the
    source links a note the write creates.
    """
    dependencies = {index: set() for index, _ in enumerate(action.units)}
    links: set[tuple[int, int]] = set()
    mutations_by_note: dict[str, list[int]] = {}
    for index, target in enumerate(preflight):
        if target.stable_id is not None and not target.reference_only:
            mutations_by_note.setdefault(target.stable_id, []).append(index)
    for indices in mutations_by_note.values():
        previous_by_class: dict[bool, int] = {}
        destructive = {
            index for index in indices if action.units[index].intent in {"remove", "delete"}
        }
        additive = set(indices) - destructive
        removed_property_fields = {
            change.field
            for index in destructive
            for change in action.units[index].properties
            if change.op == "remove"
        }
        replacement_units = {
            index
            for index in additive
            if any(
                change.op == "set" and change.field in removed_property_fields
                for change in action.units[index].properties
            )
        }
        for index in indices:
            is_destructive = index in destructive
            previous = previous_by_class.get(is_destructive)
            if previous is not None:
                dependencies[index].add(previous)
            previous_by_class[is_destructive] = index
            if is_destructive:
                dependencies[index].update(additive - replacement_units)
            elif index in replacement_units:
                dependencies[index].update(destructive)
    for source, unit in enumerate(action.units):
        for reference in unit.references:
            if reference.target_index == source:
                continue
            target = preflight[reference.target_index]
            if target.outcome is WriteTargetOutcome.CREATE or (
                target.outcome is WriteTargetOutcome.NEEDS_CLARIFICATION and target.reference_only
            ):
                dependencies[source].add(reference.target_index)
                if target.outcome is WriteTargetOutcome.CREATE:
                    links.add((source, reference.target_index))
        # A property pointing to a note this write creates waits for that creation, so the
        # ordinary validation sees an existing target.
        for property_target in unit.property_targets:
            if (
                property_target.target_index != source
                and 0 <= property_target.target_index < len(preflight)
                and preflight[property_target.target_index].outcome is WriteTargetOutcome.CREATE
            ):
                dependencies[source].add(property_target.target_index)
                links.add((source, property_target.target_index))
    return dependencies, links


def _bind_property_targets(
    unit: KnowledgeUnit,
    index: int,
    preflight: tuple[UnitTargetPreflight, ...],
    *,
    waiting: set[int] | frozenset[int] = frozenset(),
) -> tuple[KnowledgeUnit, list[PropertyTarget]]:
    """Turn properties that point to notes of this write into ordinary stable-ID changes.

    A target that resolved to a note (created or existing) contributes its preflight stable ID;
    one that still needs clarification, or that is the unit's own note, contributes nothing.
    A member of a list the unit already sets as a whole joins that value, so the field keeps one
    whole-value change instead of a whole value plus member changes. A target in ``waiting`` is
    not created yet: it is returned to be applied once it exists (as a member, or as the value).
    """
    if not unit.property_targets:
        return unit, []
    own_id = preflight[index].stable_id
    properties = list(unit.properties)
    bound: list[PlannedPropertyChange] = []
    postponed: list[PropertyTarget] = []
    for item in unit.property_targets:
        if not 0 <= item.target_index < len(preflight):
            continue
        if item.target_index in waiting:
            postponed.append(item)
            continue
        target = preflight[item.target_index]
        if (
            target.outcome not in {WriteTargetOutcome.CREATE, WriteTargetOutcome.UPDATE}
            or not isinstance(target.stable_id, str)
            or target.stable_id == own_id
        ):
            continue
        whole = next(
            (
                position
                for position, change in enumerate(properties)
                if change.field == item.field
                and change.op == "set"
                and isinstance(change.value, (list, tuple))
            ),
            None,
        )
        if item.op == "add_member" and whole is not None:
            members = list(properties[whole].value)
            if target.stable_id not in members:
                members.append(target.stable_id)
            properties[whole] = PlannedPropertyChange(item.field, "set", members)
            continue
        change = PlannedPropertyChange(item.field, item.op, target.stable_id)
        if change not in bound and change not in properties:
            bound.append(change)
    return replace(unit, properties=(*properties, *bound), property_targets=()), postponed


def _apply_postponed_links(
    action: WriteAction,
    preflight: tuple[UnitTargetPreflight, ...],
    results: dict[int, UnitResult],
    postponed_links: dict[int, list[PropertyTarget]],
    relaxed_nodes: set[int],
    *,
    repository: VaultRepository,
    schema: dict[str, Any],
    actor: ActorInput,
    now: str,
    spans: SpanRecorder,
) -> None:
    """Give created notes the properties that named notes created after them, in this write.

    Runs inside the caller's atomic transaction. When a note of the cycle was not written, the
    first written one is marked failed so the transaction publishes nothing (no dangling link).
    """
    if any(
        index not in results or results[index].status is not UnitStatus.SUCCEEDED
        for index in relaxed_nodes
    ):
        if not any(
            result.status is UnitStatus.FAILED or result.reason == "CANCELLED"
            for result in results.values()
        ):
            written = min(
                index
                for index in relaxed_nodes
                if index in results and results[index].status is UnitStatus.SUCCEEDED
            )
            results[written] = replace(
                results[written], status=UnitStatus.FAILED, reason="CYCLIC_LINK_INCOMPLETE"
            )
        return
    for source in sorted(postponed_links):
        target = preflight[source]
        changes: list[PlannedPropertyChange] = []
        for item in postponed_links[source]:
            stable_id = preflight[item.target_index].stable_id
            if not isinstance(stable_id, str) or stable_id == target.stable_id:
                continue
            definition = writable_field_definition(
                schema,
                next(
                    row for row in schema["types"] if row["id"] == action.units[source].target.type
                ),
                item.field,
            )
            # A list joins the member; a single note value is set.
            op = (
                "add_member"
                if definition is not None and definition.get("value_type") == "array[note]"
                else item.op
            )
            change = PlannedPropertyChange(item.field, op, stable_id)
            if change not in changes:
                changes.append(change)
        if not changes:
            continue
        link_unit = KnowledgeUnit(
            target=action.units[source].target,
            intent="amend",
            properties=tuple(changes),
            tag_changes=(),
            facts=(),
            references=(),
        )
        try:
            persisted = spans.invoke(
                f"unit[{source}].link",
                materialize_update,
                link_unit,
                WriteTargetDecision(WriteTargetOutcome.UPDATE, existing_note_id=target.stable_id),
                repository=repository,
                schema=schema,
                actor=actor,
                now=now,
            )
        except Exception as error:
            results[source] = replace(
                results[source], status=UnitStatus.FAILED, reason=_safe_reason(error)
            )
            return
        try:
            markdown = repository.read_text(persisted.path)
            results[source] = replace(
                results[source],
                persisted_property_changes=confirmed_property_changes(schema, None, markdown),
            )
        except Exception:
            pass


def _topological_order(dependencies: dict[int, set[int]]) -> tuple[int, ...]:
    """Return a stable dependency-first order, leaving cyclic nodes for explicit deferral."""
    cyclic = set(_cyclic_nodes(dependencies))
    remaining = {node: set(edges) for node, edges in dependencies.items()}
    for node in cyclic:
        remaining.pop(node, None)
    for edges in remaining.values():
        edges.difference_update(cyclic)
    ordered: list[int] = []
    while ready := sorted(node for node, edges in remaining.items() if not edges):
        for node in ready:
            ordered.append(node)
            remaining.pop(node)
        for edges in remaining.values():
            edges.difference_update(ready)
    return tuple(ordered)


def _cyclic_nodes(dependencies: dict[int, set[int]]) -> tuple[int, ...]:
    """Return only CREATE-cycle members, leaving downstream nodes as failed dependents."""
    visiting: list[int] = []
    visited: set[int] = set()
    cyclic: set[int] = set()

    def visit(node: int) -> None:
        """Mark the precise back-edge segment reached while walking one dependency chain."""
        if node in visiting:
            cyclic.update(visiting[visiting.index(node) :])
            return
        if node in visited:
            return
        visiting.append(node)
        for dependency in dependencies[node]:
            visit(dependency)
        visiting.pop()
        visited.add(node)

    for node in sorted(dependencies):
        visit(node)
    return tuple(sorted(cyclic))


def _action_status(results: list[UnitResult]) -> ActionStatus:
    """Summarize ordered unit outcomes without hiding partial success."""
    statuses = {result.status for result in results}
    if statuses == {UnitStatus.SUCCEEDED}:
        return ActionStatus.COMPLETED
    if UnitStatus.SUCCEEDED in statuses:
        return ActionStatus.DEFERRED
    if UnitStatus.DEFERRED in statuses:
        return ActionStatus.DEFERRED
    return ActionStatus.FAILED


def _overall_status(actions: list[ActionResult]) -> ApplicationStatus:
    """Summarize request outcomes with a distinct attention state for purely deferred work."""
    statuses = {action.status for action in actions}
    if statuses == {ActionStatus.COMPLETED}:
        return ApplicationStatus.COMPLETED
    if ActionStatus.COMPLETED in statuses or any(_affected_ids(action) for action in actions):
        return ApplicationStatus.PARTIAL
    if ActionStatus.DEFERRED in statuses:
        return ApplicationStatus.NEEDS_ATTENTION
    return ApplicationStatus.FAILED


def _affected_ids(result: ActionResult) -> tuple[str, ...]:
    """Extract successful note identities from one action result in deterministic order."""
    ids = list(result.affected_note_ids) + [
        item.stable_note_id
        for item in result.unit_results
        if item.status is UnitStatus.SUCCEEDED and item.materially_affected and item.stable_note_id
    ]
    if result.bulk_result is not None:
        ids.extend(item.stable_id for item in result.bulk_result.succeeded)
    return tuple(dict.fromkeys(ids))


def _safe_reason(error: Exception) -> str:
    """Return a bounded exception summary suitable for a future adapter result."""
    reason = str(error).strip()
    return (reason or type(error).__name__)[:300]


def _elapsed_ms(started: float, finished: float) -> float:
    """Convert one monotonic interval into a non-negative millisecond duration."""
    return max(0.0, (finished - started) * 1000)


def _stage(
    name: str,
    outcome: OperationalOutcome,
    started: float,
    monotonic: Callable[[], float],
    error: Exception | None = None,
    origin: float | None = None,
) -> OperationalStage:
    """Build one bounded failure-aware stage measurement without exception details."""
    return OperationalStage(
        name,
        outcome,
        _elapsed_ms(started, monotonic()),
        error_category=type(error).__name__ if error is not None else None,
        start_offset_ms=_elapsed_ms(origin, started) if origin is not None else None,
    )


def _action_operational_outcome(status: ActionStatus) -> OperationalOutcome:
    """Map typed action status into the public operational outcome vocabulary."""
    return {
        ActionStatus.COMPLETED: OperationalOutcome.COMPLETED,
        ActionStatus.DEFERRED: OperationalOutcome.SKIPPED,
        ActionStatus.FAILED: OperationalOutcome.FAILED,
    }[status]


def _with_operational(
    result: ApplicationResult,
    stages: list[OperationalStage],
    started: float,
    monotonic: Callable[[], float],
    decisions: list[OperationalDecision] | None = None,
) -> ApplicationResult:
    """Attach bounded stage and total timing evidence without changing request semantics."""
    return cast(
        ApplicationResult,
        replace(
            result,
            operational=OperationalEvidence(
                total_duration_ms=_elapsed_ms(started, monotonic()),
                stages=tuple(stages),
                decisions=tuple((decisions or ())[:MAX_OPERATIONAL_DECISIONS]),
            ),
        ),
    )


def _append_decision(
    decisions: list[OperationalDecision], decision: OperationalDecision | None
) -> None:
    """Keep request-local trace collection bounded and non-blocking."""
    if decision is not None and len(decisions) < MAX_OPERATIONAL_DECISIONS:
        decisions.append(decision)


def _record_plan_decisions(decisions: list[OperationalDecision], plan: RequestPlan) -> None:
    """Record normalized plan shape, selector constraints and semantic roles without text."""
    _append_decision(
        decisions,
        make_decision(
            "planner.normalized",
            "request_plan",
            "accepted",
            counts={"action_count": len(plan.actions)},
            attributes={"presentation_intent": plan.presentation_intent},
        ),
    )
    for action_index, action in enumerate(plan.actions):
        selections: tuple[SelectionCriteria, ...] = ()
        if isinstance(action, RetrieveAction):
            selections = (action.plan,)
        elif isinstance(action, WriteAction):
            selections = tuple(unit.target for unit in action.units)
            self_target_units = {
                unit_index
                for unit_index, candidate in enumerate(action.units)
                if candidate.target.self_target == SELF_TARGET
            }
            for unit_index, unit in enumerate(action.units):
                _append_decision(
                    decisions,
                    make_decision(
                        "planner.normalized.unit",
                        "write_unit",
                        "accepted",
                        action_index=action_index,
                        unit_index=unit_index,
                        counts={
                            "fact_count": len(unit.facts),
                            "property_count": len(unit.properties),
                            "reference_count": len(unit.references),
                            "self_reference_count": sum(
                                (
                                    reference.selection is not None
                                    and reference.selection.self_target == SELF_TARGET
                                )
                                or reference.target_index in self_target_units
                                for reference in unit.references
                            ),
                            "filter_count": len(unit.target.filters),
                        },
                        attributes={
                            "intent": unit.intent,
                            "target_type": unit.target.type or "unspecified",
                            "target_type_explicit": bool(unit.target.type_explicit),
                            "selector": _selector_kind(unit.target),
                            "reference_roles": ",".join(
                                sorted({ref.role for ref in unit.references})
                            )[:96],
                        },
                        details={"planned_fact": "\n".join(unit.facts)},
                    ),
                )
        for selection_index, selection in enumerate(selections):
            _append_decision(
                decisions,
                make_decision(
                    "planner.normalized.selector",
                    "selector",
                    "accepted",
                    action_index=action_index,
                    unit_index=selection_index if isinstance(action, WriteAction) else None,
                    counts={"filter_count": len(selection.filters)},
                    attributes={
                        "selector": _selector_kind(selection),
                        "type": selection.type or "unspecified",
                        "type_explicit": bool(selection.type_explicit),
                        "relational": selection.relational_reference is not None,
                        "self_target": selection.self_target or "none",
                        "semantic_set": selection.semantic_set is not None,
                        "filter_fields": ",".join(
                            sorted({item.field for item in selection.filters})
                        )[:96],
                    },
                ),
            )


def _selector_kind(selection: SelectionCriteria) -> str:
    """Summarize the normalized selector's evidence shape without selector values."""
    if selection.relational_reference is not None:
        return "relational"
    if selection.self_target is not None:
        return "self"
    if selection.entity is not None:
        return "entity"
    if selection.filters:
        return "property_filtered"
    return "query"


def _record_self_resolution(
    decisions: list[OperationalDecision] | None,
    action_index: int,
    outcome: str,
    reason_code: str | None,
) -> None:
    """Trace SELF binding without retaining actor identifiers or authentication material."""
    _append_decision(
        decisions if decisions is not None else [],
        make_decision(
            "core.self_resolution",
            "authenticated_self_binding",
            outcome,
            reason_code=reason_code,
            action_index=action_index,
            counts={"selected_count": 1 if outcome == "resolved" else 0},
            attributes={"binding": "self"},
        ),
    )


@dataclass
class _ProviderCallRecorder:
    """Collect bounded evidence for provider calls made during one Core request."""

    monotonic: Callable[[], float]
    origin: float
    calls: tuple[ProviderCallEvidence, ...] = ()

    def invoke(self, name: str, provider: Any, operation: Callable[..., Any], *args: Any) -> Any:
        """Invoke one provider operation and retain only safe boundary metadata."""
        started = self.monotonic()
        try:
            result = operation(*args)
        except Exception as error:
            self.calls += (
                self._evidence(provider, name, OperationalOutcome.FAILED, started, error),
            )
            raise
        self.calls += (self._evidence(provider, name, OperationalOutcome.COMPLETED, started),)
        return result

    def _evidence(
        self,
        provider: Any,
        name: str,
        outcome: OperationalOutcome,
        started: float,
        error: Exception | None = None,
    ) -> ProviderCallEvidence:
        """Build one provider record without retaining request, prompt, or response data."""
        return ProviderCallEvidence(
            name=name,
            outcome=outcome,
            duration_ms=_elapsed_ms(started, self.monotonic()),
            model=getattr(provider, "model", None),
            reasoning_effort=getattr(provider, "reasoning_effort", None),
            usage=normalize_provider_usage(getattr(provider, "last_usage", None)),
            error_category=(
                _bounded_evidence_string(getattr(provider, "last_error_category", None))
                or (type(error).__name__ if error is not None else None)
            ),
            validation_stage=_bounded_evidence_string(
                getattr(provider, "last_validation_stage", None)
            ),
            validation_code=_bounded_evidence_string(
                getattr(provider, "last_validation_code", None)
            ),
            attempt_count=_bounded_non_negative_int(getattr(provider, "last_attempt_count", None)),
            response_id=_bounded_evidence_string(getattr(provider, "last_response_id", None)),
            provider_status=_bounded_evidence_string(
                getattr(provider, "last_provider_status", None)
            ),
            incomplete_reason=_bounded_evidence_string(
                getattr(provider, "last_incomplete_reason", None)
            ),
            output_text_chars=_bounded_non_negative_int(
                getattr(provider, "last_output_text_chars", None)
            ),
            output_text_bytes=_bounded_non_negative_int(
                getattr(provider, "last_output_text_bytes", None)
            ),
            parse_status=_bounded_evidence_string(getattr(provider, "last_parse_status", None)),
            result_kind=_bounded_evidence_string(getattr(provider, "last_result_kind", None)),
            result_counts=_bounded_result_counts(getattr(provider, "last_result_counts", None)),
            result_metadata=_bounded_result_metadata(
                getattr(provider, "last_result_metadata", None)
            ),
            start_offset_ms=_elapsed_ms(self.origin, started),
            ordinal=len(self.calls) + 1,
            substeps=getattr(provider, "last_spans", ()),
            input_sizes=getattr(provider, "last_input_sizes", None),
        )


def _planner_attempts(
    planner: Any, recorded: tuple[ProviderCallEvidence, ...]
) -> tuple[ProviderCallEvidence, ...]:
    """Prefer the planner's individual provider attempts over its outer invocation wrapper."""
    attempts = getattr(planner, "last_provider_calls", None)
    if (
        isinstance(attempts, tuple)
        and attempts
        and all(isinstance(call, ProviderCallEvidence) for call in attempts)
    ):
        return attempts
    return recorded


def _bounded_non_negative_int(value: Any) -> int | None:
    """Retain one bounded non-negative operational counter."""
    return value if isinstance(value, int) and 0 <= value <= 1_000_000_000 else None


def _bounded_evidence_string(value: Any) -> str | None:
    """Retain one short metadata value without arbitrary provider prose."""
    if not isinstance(value, str) or not value or len(value) > 128:
        return None
    return value


def _bounded_result_counts(value: Any) -> dict[str, int] | None:
    """Retain only a small mapping of structural planner-result counters."""
    if not isinstance(value, dict) or len(value) > 16:
        return None
    counts: dict[str, int] = {}
    for key, count in value.items():
        if not isinstance(key, str) or not key or len(key) > 32:
            return None
        bounded = _bounded_non_negative_int(count)
        if bounded is None:
            return None
        counts[key] = bounded
    return counts


def _bounded_result_metadata(value: Any) -> dict[str, object] | None:
    """Keep only closed operational metadata, including static planner compile causes."""
    if not isinstance(value, dict):
        return None
    resource_keys = {
        "application_resource_selections",
        "date_scoped_application_reads",
        "exact_date_keyed_application_reads",
    }
    if set(value) == resource_keys:
        selections = value["application_resource_selections"]
        if (
            not isinstance(selections, list)
            or len(selections) > 16
            or any(
                not isinstance(item, str) or re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", item) is None
                for item in selections
            )
        ):
            return None
        date_scoped = _bounded_non_negative_int(value["date_scoped_application_reads"])
        exact_keyed = _bounded_non_negative_int(value["exact_date_keyed_application_reads"])
        if date_scoped is None or exact_keyed is None or exact_keyed > date_scoped:
            return None
        return {
            "application_resource_selections": sorted(set(selections)),
            "date_scoped_application_reads": date_scoped,
            "exact_date_keyed_application_reads": exact_keyed,
        }

    compile_keys = {
        "local_semantic_compile_reasons",
        "inner_validation_stage",
        "inner_validation_code",
        "inner_validation_reason_sha256",
    }
    if "local_semantic_compile_reasons" not in value or set(value) - compile_keys:
        return None
    reasons = value["local_semantic_compile_reasons"]
    if (
        not isinstance(reasons, list)
        or not 1 <= len(reasons) <= 5
        or any(
            not isinstance(reason, str)
            or re.fullmatch(r"[A-Za-z][A-Za-z0-9 ,'-]{0,159}", reason) is None
            for reason in reasons
        )
    ):
        return None
    result: dict[str, object] = {"local_semantic_compile_reasons": reasons}
    stage = value.get("inner_validation_stage")
    code = value.get("inner_validation_code")
    reason_hash = value.get("inner_validation_reason_sha256")
    if stage is not None:
        if not isinstance(stage, str) or re.fullmatch(r"[A-Z_]{1,64}", stage) is None:
            return None
        result["inner_validation_stage"] = stage
    if code is not None:
        if not isinstance(code, str) or re.fullmatch(r"[A-Z_]{1,64}", code) is None:
            return None
        result["inner_validation_code"] = code
    if reason_hash is not None:
        if not isinstance(reason_hash, str) or re.fullmatch(r"[0-9a-f]{16}", reason_hash) is None:
            return None
        result["inner_validation_reason_sha256"] = reason_hash
    return result


class _MeasuredEmbedder:
    """Measure repeated local embedding calls without changing their inputs or results."""

    def __init__(self, embedder: Any, spans: SpanRecorder) -> None:
        self._embedder = embedder
        self._spans = spans
        self._query_count = 0
        self._document_count = 0

    def __getattr__(self, name: str) -> Any:
        """Forward model metadata and other read-only embedder attributes."""
        return getattr(self._embedder, name)

    def embed_queries(self, texts: Any) -> Any:
        """Retain one span per query embedding invocation."""
        ordinal = self._query_count
        self._query_count += 1
        return self._spans.invoke(
            f"embedding.query[{ordinal}]", self._embedder.embed_queries, texts
        )

    def embed_documents(self, texts: Any) -> Any:
        """Retain one span per document embedding invocation."""
        ordinal = self._document_count
        self._document_count += 1
        return self._spans.invoke(
            f"embedding.documents[{ordinal}]", self._embedder.embed_documents, texts
        )


class _MeasuredContextualReasoner:
    """Measure calls through an injected contextual-resolution provider."""

    def __init__(self, provider: Any, recorder: _ProviderCallRecorder) -> None:
        self._provider = provider
        self._recorder = recorder

    def resolve(self, request: Any) -> Any:
        """Resolve one target through the provider and record its bounded evidence."""
        return self._recorder.invoke(
            "contextual_resolution", self._provider, self._provider.resolve, request
        )


class _MeasuredWriter:
    """Measure calls through an injected bounded note writer."""

    def __init__(self, provider: Any, recorder: _ProviderCallRecorder) -> None:
        self._provider = provider
        self._recorder = recorder

    def write(self, request: Any) -> Any:
        """Write one bounded note operation and record its provider evidence."""
        return self._recorder.invoke("writer", self._provider, self._provider.write, request)


class _MeasuredFactSelector:
    """Measure calls through an injected atomic-fact selector."""

    def __init__(self, provider: Any, recorder: _ProviderCallRecorder) -> None:
        self._provider = provider
        self._recorder = recorder

    def select(self, *args: Any, **kwargs: Any) -> Any:
        """Select one bounded fact locator and record its provider evidence."""
        return self._recorder.invoke(
            "fact_selector", self._provider, self._provider.select, *args, **kwargs
        )


class _MeasuredSemanticSetSelector:
    """Record one bounded collection-selection call without exposing its candidate text."""

    def __init__(self, provider: Any, recorder: _ProviderCallRecorder) -> None:
        self._provider = provider
        self._recorder = recorder

    def select(self, request: Any) -> Any:
        """Select supplied fact occurrences and retain usage-only operational evidence."""
        return self._recorder.invoke(
            "semantic_set_selector", self._provider, self._provider.select, request
        )
