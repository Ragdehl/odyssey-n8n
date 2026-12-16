"""Explicit production dependency composition for the Odyssey runtime bridge."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from collections.abc import Callable, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field, replace
from datetime import datetime
from pathlib import Path
from threading import Condition, Lock, RLock
from time import perf_counter
from typing import Any, cast
from zoneinfo import ZoneInfo

from odyssey_core.application import (
    ApplicationResult,
    ApplicationStatus,
    allocate_request_id,
    execute_request,
)
from odyssey_core.calendar_queries import (
    CalendarDayView,
    CalendarMonth,
    CalendarQueryService,
)
from odyssey_core.clarification import (
    ClarificationChoice,
    ClarificationClassifier,
    ClarificationOption,
    LocalClarificationStore,
    OpenAILunaClarificationClassifier,
    PendingClarification,
)
from odyssey_core.context import (
    ContextFilter,
    ContextIndex,
    ContextIndexError,
    ContextItem,
    ContextPackage,
    RelatedContextItem,
)
from odyssey_core.contextual import OpenAIContextualReasoner
from odyssey_core.conversations import MAIN_CONVERSATION_ID
from odyssey_core.cost_aware_planning import LunaFirstRequestPlanner
from odyssey_core.direct_note_mutations import (
    DirectNoteMutationError,
    DirectNoteMutationService,
)
from odyssey_core.fact_selection import OpenAILunaFactSelector
from odyssey_core.filtering import supported_filter_operators
from odyssey_core.forge import (
    ForgeDraftRepository,
    ForgeError,
    compose_hefesto_proposal,
    validate_publish_compatibility,
)
from odyssey_core.git_history import GitHistoryRecorder
from odyssey_core.identity_boundary import (
    AuthenticatedActorContext,
    ExternalPrincipal,
    IdentityMappingRepository,
    SelfBindingError,
    SelfBindingRepository,
)
from odyssey_core.local_conversations import (
    ConversationActiveError,
    ConversationRootResolver,
    LocalConversationStore,
)
from odyssey_core.materialization import OpenAILunaWriter
from odyssey_core.note_queries import (
    BacklinkPage,
    NoteCapabilities,
    NoteDetail,
    NotePage,
    NotesQueryError,
    NotesQueryService,
)
from odyssey_core.note_result_snapshots import NoteResultSnapshot, affected_notes_snapshot
from odyssey_core.notes import parse_note, validate_note
from odyssey_core.observability import (
    OperationalEvidence,
    OperationalOutcome,
    OperationalStage,
    ProviderCallEvidence,
    deep_write_trace_enabled,
    normalize_provider_usage,
)
from odyssey_core.operation_queue import (
    OperationQueue,
    OperationQueueError,
    QueuedOperation,
    QueueStatus,
)
from odyssey_core.pending_work import PendingWorkError, PendingWorkRepository
from odyssey_core.persistence import ActorInput
from odyssey_core.reference_preflight import ReferencePreflightError, current_identity_guard
from odyssey_core.request_planning import (
    PlannerClarification,
    RequestPlan,
    RetrieveAction,
    SelectionCriteria,
    WriteAction,
    validate_request_plan,
)
from odyssey_core.semantic import FastEmbedTextEmbedder, SemanticEntityIndex, SemanticIndexError
from odyssey_core.semantic_sets import OpenAILunaSemanticSetSelector
from odyssey_core.storage import VaultRepository
from odyssey_core.temporal import CalendarDayRepository, calendar_day_id, calendar_day_path
from odyssey_core.write_pipeline import SequentialWritePlanner

from .delivery_results import DeliveryResultError, LocalDeliveryResultStore
from .insights import InsightsProviderUnavailable, InsightsService
from .serialization import (
    application_result_to_response,
    diagnostic_trace_to_activity,
    operational_to_response,
)

_VAULT_REPOSITORY_TYPE = VaultRepository


def _load_workspace_schema(
    template_path: Path, state_root: Path, vault_root: Path, *, source_root: Path | None = None
) -> tuple[dict[str, Any], Path, str]:
    """Initialize an isolated persistent active schema once from the source template."""
    workspace = hashlib.sha256(str(vault_root.resolve()).encode()).hexdigest()
    active_path = state_root / "schemas" / workspace / "note-schema.json"
    if source_root is not None:
        try:
            active_path.resolve().relative_to(source_root.resolve())
        except ValueError:
            pass
        else:
            raise ValueError(
                "ODYSSEY_STATE_ROOT must keep active schemas outside the source checkout"
            )
    active_path.parent.mkdir(parents=True, exist_ok=True)
    with template_path.open("r", encoding="utf-8") as source:
        template = json.load(source)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=active_path.parent, prefix=".note-schema.", delete=False
        ) as target:
            json.dump(template, target, ensure_ascii=False, indent=2)
            target.write("\n")
            target.flush()
            os.fsync(target.fileno())
            temporary_path = Path(target.name)
        try:
            os.link(temporary_path, active_path)
        except FileExistsError:
            pass
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
    with active_path.open("r", encoding="utf-8") as active:
        schema = json.load(active)
    return schema, active_path, workspace


# Preserve the existing runtime composition injection seam while changing its production target.
# Runtime tests and downstream composition overrides can keep patching this symbol; it now points to
# the validated Luna-first planner rather than the former Sol-only planner.
OpenAIRequestPlanner = LunaFirstRequestPlanner


def _ambiguous_write_candidates(
    action: object, execution: object
) -> tuple[int, tuple[str, ...]] | None:
    """Return one unresolved target only when every other unit is a completed reference lookup."""
    if not isinstance(action, dict) or not isinstance(execution, dict):
        return None
    units = action.get("units")
    results = execution.get("unit_results")
    if not isinstance(units, list) or not isinstance(results, list) or len(units) != len(results):
        return None
    ambiguous: list[tuple[int, tuple[str, ...]]] = []
    for index, (unit, result) in enumerate(zip(units, results, strict=True)):
        if not isinstance(unit, dict) or not isinstance(result, dict):
            return None
        if result.get("reason") == "ambiguous_existing_target":
            candidates = result.get("candidates")
            if result.get("status") != "deferred" or not isinstance(candidates, list):
                return None
            candidate_ids = tuple(item for item in candidates if isinstance(item, str))
            if len(candidate_ids) != len(candidates):
                return None
            ambiguous.append((index, candidate_ids))
            continue
        # A reference lookup may ground an auxiliary identity, but it must have no mutation
        # payload and must already be complete. Any other completed unit could be a partial write.
        if (
            result.get("status") != "succeeded"
            or result.get("operation") != "REFERENCE_BOUND"
            or unit.get("intent") != "record"
            or unit.get("facts") != []
            or unit.get("properties") != []
            or unit.get("tag_changes") != []
            or unit.get("references") != []
        ):
            return None
    if len(ambiguous) != 1 or len(ambiguous[0][1]) < 2:
        return None
    if len(set(ambiguous[0][1])) != len(ambiguous[0][1]):
        return None
    return ambiguous[0]


def _ambiguous_reference_candidates(
    action: object, execution: object
) -> tuple[int, tuple[str, ...]] | None:
    """Return one ambiguous reference only when the action has no executed mutation."""
    if not isinstance(action, dict) or not isinstance(execution, dict):
        return None
    units = action.get("units")
    results = execution.get("unit_results")
    if not isinstance(units, list) or not isinstance(results, list) or len(units) != len(results):
        return None
    ambiguous: list[tuple[int, tuple[str, ...]]] = []
    for index, (unit, result) in enumerate(zip(units, results, strict=True)):
        if not isinstance(unit, dict) or not isinstance(result, dict):
            return None
        if result.get("reason") == "ambiguous_existing_reference":
            candidates = result.get("candidates")
            if result.get("status") != "deferred" or not isinstance(candidates, list):
                return None
            candidate_ids = tuple(item for item in candidates if isinstance(item, str))
            if (
                len(candidate_ids) != len(candidates)
                or len(candidate_ids) < 2
                or len(set(candidate_ids)) != len(candidate_ids)
            ):
                return None
            ambiguous.append((index, candidate_ids))
            continue
        if result.get("status") == "deferred" and result.get("reason") == "DEPENDENCY_FAILED":
            continue
        if (
            result.get("status") == "succeeded"
            and result.get("operation") == "REFERENCE_BOUND"
            and unit.get("intent") == "record"
            and unit.get("facts") == []
            and unit.get("properties") == []
            and unit.get("tag_changes") == []
            and unit.get("references") == []
        ):
            continue
        return None
    return ambiguous[0] if len(ambiguous) == 1 else None


class _FixedRequestPlanner:
    """Replay one locally validated incomplete action without another planner decision."""

    is_local_replay = True

    def __init__(self, plan: RequestPlan) -> None:
        """Retain the revalidated plan for a single continuation execution."""
        self._plan = plan

    def plan(self, request: str, conversation_context: object = ()) -> RequestPlan:
        """Return only the saved validated action; never inspect a new model response."""
        del request, conversation_context
        return self._plan


class NotesTelemetryError(RuntimeError):
    """Carry content-free failed Notes timing while preserving its HTTP failure class."""

    def __init__(self, operational: OperationalEvidence, *, bad_request: bool) -> None:
        super().__init__("intelligent Notes execution failed")
        self.operational = operational
        self.bad_request = bad_request


@dataclass(slots=True)
class RuntimeComposition:
    """Own one long-lived assembly of providers, repositories, indexes, and Core execution."""

    core_execute: Callable[..., ApplicationResult]
    refresh_indexes: Callable[[], None]
    identity_mapping_repository: IdentityMappingRepository | None = None
    self_binding_repository: SelfBindingRepository | None = None
    conversation_root_resolver: ConversationRootResolver | None = None
    notes_service: NotesQueryService | None = None
    calendar_service: CalendarQueryService | None = None
    insights_service: InsightsService | None = None
    notes_embedder: object | None = None
    pending_recorder: PendingWorkRepository | None = None
    vault_repository: VaultRepository | None = None
    canonical_schema: dict[str, object] | None = None
    forge_repository: ForgeDraftRepository | None = None
    hefesto_designer: object | None = None
    canonical_schema_path: Path | None = None
    publish_schema_indexes: Callable[[Mapping[str, Any]], None] | None = None
    clarification_classifier: ClarificationClassifier | None = None
    clarification_continuation_enabled: bool = False
    intelligent_notes_execute: (
        Callable[[str, Sequence[object]], NotePage | tuple[NotePage, OperationalEvidence]] | None
    ) = None
    atlas_reference_candidates: Callable[[str, str, str, str], Sequence[str]] | None = None
    direct_notes_mutations: DirectNoteMutationService | None = None
    notes_mutation_actor: (
        Callable[[AuthenticatedActorContext | None, ExternalPrincipal | None], object] | None
    ) = None
    monotonic: Callable[[], float] = perf_counter
    refresh_affected_indexes: Callable[[Sequence[str]], None] | None = None
    operation_queue: OperationQueue | None = None
    prepare_queued: (
        Callable[[Mapping[str, Any]], tuple[Mapping[str, Any] | None, Mapping[str, Any]]] | None
    ) = None
    preparation_parallelism: int = 2
    queue_workspace: str = "vault"
    _queue_failure: str | None = field(default=None, init=False, repr=False)
    _queue_condition: Condition = field(default_factory=Condition, init=False, repr=False)
    _queue_index_dirty: bool = field(default=False, init=False, repr=False)
    _queue_timings: dict[str, dict[str, float]] = field(
        default_factory=dict, init=False, repr=False
    )
    _execute_lock: Lock = field(default_factory=Lock, init=False, repr=False)
    _conversation_lock: RLock = field(default_factory=RLock, init=False, repr=False)

    def execute_product(
        self,
        user_request: str,
        request_id: str | None = None,
        conversation_id: str | None = None,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
    ) -> dict[str, object]:
        """Execute one delivery once and replay a durable completed mutation result.

        Product deliveries are serialized because Git and multi-note mutation are not concurrent
        write authorities. The HTTP adapter remains concurrent, so Notes, conversation, and health
        reads do not wait behind planning. A completed mutation result is persisted before the
        response is written, allowing a same-ID retry after a lost connection to recover without
        another planner or mutation pass.
        """
        actor = self._resolve_actor(authenticated_actor, external_principal)
        if self.operation_queue is not None and self.prepare_queued is None:
            raise ValueError("queued runtime configuration is incomplete")
        store: LocalDeliveryResultStore | None = None
        fingerprint: str | None = None
        if request_id is not None:
            if self.conversation_root_resolver is None:
                raise ValueError("conversation root resolver is unavailable")
            store = LocalDeliveryResultStore(
                self.conversation_root_resolver.resolve(actor) / "delivery-results"
            )
            # The product HTTP boundary permits clients that do not send a conversation ID
            # (the CLEANROOM n8n transport is one such client). Bind those deliveries to the
            # canonical main conversation so request-ID replay still short-circuits planning.
            delivery_conversation_id = conversation_id or MAIN_CONVERSATION_ID
            fingerprint = store.fingerprint(user_request, delivery_conversation_id)
        clarification_store = (
            LocalClarificationStore(self.conversation_root_resolver.resolve(actor), conversation_id)
            if self.clarification_continuation_enabled
            and conversation_id is not None
            and self.conversation_root_resolver is not None
            else None
        )
        if self.operation_queue is not None:
            queued_request_id = request_id or allocate_request_id()
            if not self.clarification_continuation_enabled or clarification_store is None:
                return self._execute_queued_product(
                    user_request,
                    queued_request_id,
                    conversation_id,
                    actor,
                    authenticated_actor is not None or external_principal is not None,
                )
            with self._execute_lock, clarification_store.locked():
                if store is not None and fingerprint is not None:
                    replay = store.load(queued_request_id, fingerprint)
                    if replay is not None:
                        replay["delivery_replayed"] = True
                        return replay
                response = self._handle_pending_delivery(
                    user_request,
                    queued_request_id,
                    conversation_id,
                    actor,
                    store,
                    fingerprint,
                    clarification_store,
                )
                if response is not None:
                    return response
            return self._execute_queued_product(
                user_request,
                queued_request_id,
                conversation_id,
                actor,
                authenticated_actor is not None or external_principal is not None,
            )
        with (
            self._execute_lock,
            clarification_store.locked() if clarification_store is not None else nullcontext(),
        ):
            if store is not None and fingerprint is not None:
                replay = store.load(request_id, fingerprint)
                if replay is not None:
                    replay["delivery_replayed"] = True
                    return replay
            response = self._handle_pending_delivery(
                user_request,
                request_id,
                conversation_id,
                actor,
                store,
                fingerprint,
                clarification_store,
            )
            if response is not None:
                return response
            result = self.execute(
                user_request,
                request_id,
                conversation_id,
                AuthenticatedActorContext(actor)
                if authenticated_actor is not None or external_principal is not None
                else None,
                None,
            )
            return self._finish_product_result(
                result, store, fingerprint, clarification_store, original_request=user_request
            )

    def _execute_queued_product(
        self,
        message: str,
        request_id: str,
        conversation_id: str | None,
        actor: str,
        authenticated: bool,
    ) -> dict[str, Any]:
        """Use request threads to prepare and consume durable FIFO work; no separate broker."""
        queue = self.operation_queue
        assert queue is not None and self.prepare_queued is not None
        if self.conversation_root_resolver is None:
            raise ValueError("queued delivery requires a valid conversation root")
        workspace = (
            self.queue_workspace
        )  # one physical notes space, including different authenticated actors
        store = LocalDeliveryResultStore(
            self.conversation_root_resolver.resolve(actor) / "delivery-results"
        )
        fingerprint = store.fingerprint(message, conversation_id or MAIN_CONVERSATION_ID)
        queue_id = hashlib.sha256(
            json.dumps([actor, request_id], ensure_ascii=False).encode()
        ).hexdigest()
        condition = self._queue_condition
        with condition:
            replay = store.load(request_id, fingerprint)
            if replay is not None:
                return {**replay, "delivery_replayed": True}
            if self._queue_failure is not None:
                raise OperationQueueError(self._queue_failure)
            # Capture only the conversation evidence available at receipt, not future turns.
            with self._conversation_lock:
                conversation = (
                    self._conversation_store(actor, conversation_id)
                    if conversation_id is not None
                    else None
                )
                context = (
                    conversation.recent_context(exclude_request_id=request_id)
                    if conversation
                    else []
                )
                clock = _current_time()
                queue.receive(
                    workspace,
                    queue_id,
                    message,
                    fingerprint,
                    receipt={
                        "request_id": request_id,
                        "actor": actor,
                        "authenticated": authenticated,
                        "conversation_id": conversation_id,
                        "conversation_context": context,
                        "clock": clock,
                    },
                )
                self._queue_timings[queue_id] = {"received_at": self.monotonic()}
                receipt = queue.receipt(workspace, queue_id)
                if receipt["conversation_id"] is not None:
                    self._conversation_store(actor, conversation_id).append_turn(
                        request_id=request_id,
                        role="user",
                        text=message,
                        created_at=receipt["clock"]["timestamp"],
                    )
            condition.notify_all()
        terminal = {
            QueueStatus.COMPLETED,
            QueueStatus.ERROR,
            QueueStatus.CLARIFICATION,
            QueueStatus.CANCELLED,
        }
        while True:
            with condition:
                replay = store.load(request_id, fingerprint)
                if replay is not None:
                    return {**replay, "delivery_replayed": True}
                if self._queue_failure is not None:
                    raise OperationQueueError(self._queue_failure)
                state = queue.status(workspace, queue_id)
                if state["status"] in terminal:
                    timing = self._queue_timings.pop(queue_id, {})
                    queue_wait = None
                    if all(
                        key in timing
                        for key in (
                            "received_at",
                            "preparation_started_at",
                            "preparation_finished_at",
                            "execution_started_at",
                        )
                    ):
                        queue_wait = 1000 * max(
                            0.0, timing["preparation_started_at"] - timing["received_at"]
                        )
                        queue_wait += 1000 * max(
                            0.0, timing["execution_started_at"] - timing["preparation_finished_at"]
                        )
                    response = self._queued_response(
                        request_id, state, queue_id=queue_id, queue_wait_duration_ms=queue_wait
                    )
                    store.save(request_id, fingerprint, response, _current_time()["timestamp"])
                    condition.notify_all()
                    return response
                # Prefer runnable effects; while one is executing, other threads can prepare.
                try:
                    operation = queue.claim_next(workspace)
                    preparation_id = (
                        queue.claim_preparation(workspace, parallelism=self.preparation_parallelism)
                        if operation is None
                        else None
                    )
                    if preparation_id is not None:
                        self._queue_timings.setdefault(preparation_id, {})[
                            "preparation_started_at"
                        ] = self.monotonic()
                except Exception:
                    self._queue_failure = "Durable queue state is unavailable; restart required"
                    condition.notify_all()
                    raise
                if operation is None:
                    if preparation_id is None:
                        if queue.status(workspace, queue_id)["status"] in terminal:
                            continue
                        condition.wait()
                        continue
                else:
                    preparation_id = None
            try:
                if preparation_id is not None:
                    try:
                        receipt = queue.receipt(workspace, preparation_id)
                        # Recovered receipts may have been committed immediately before a crash
                        # in the conversation append. The existing append is idempotent.
                        if receipt["conversation_id"] is not None:
                            with self._conversation_lock:
                                self._conversation_store(
                                    receipt["actor"], receipt["conversation_id"]
                                ).append_turn(
                                    request_id=receipt["request_id"],
                                    role="user",
                                    text=receipt["message"],
                                    created_at=receipt["clock"]["timestamp"],
                                )
                        prepared, evidence = self.prepare_queued(receipt)
                        if preparation_id in self._queue_timings:
                            self._queue_timings[preparation_id]["preparation_finished_at"] = (
                                self.monotonic()
                            )
                        if prepared is None:
                            queue.fail_preparation(
                                workspace,
                                preparation_id,
                                "PLANNER_PREPARATION_FAILED",
                                evidence=evidence,
                            )
                            continue
                        decision = prepared["decision"]
                        operations = [
                            QueuedOperation(
                                preparation_id,
                                str(row["unit_index"]),
                                row["operation"],
                                prepared,
                                tuple(str(dep) for dep in row.get("depends_on", ())),
                                row.get("requires_prior_result") is True,
                            )
                            for row in decision.get("operations", ())
                        ]
                        queue.prepare(
                            workspace,
                            preparation_id,
                            operations,
                            explanation=decision.get("explanation") or "",
                            evidence=evidence,
                        )
                    except Exception as error:
                        queue.fail_preparation(workspace, preparation_id, type(error).__name__)
                elif operation is not None:
                    self._execute_queued_operation(queue, workspace, operation)
            except Exception:
                with condition:
                    self._queue_failure = "Durable queue state is unavailable; restart required"
                raise
            finally:
                with condition:
                    condition.notify_all()

    def _execute_queued_operation(
        self, queue: OperationQueue, workspace: str, operation: QueuedOperation
    ) -> None:
        """Hold the existing physical mutation lock from Atlas through index visibility."""
        with self._execute_lock:
            response = None
            cancellation_seen = False
            cancellation_finalized = False
            try:
                if self._queue_index_dirty or queue.index_reconciliation_required(workspace):
                    self.refresh_indexes()
                    queue.mark_indexes_reconciled(workspace)
                    self._queue_index_dirty = False
                receipt = queue.receipt(workspace, operation.request_id)
                if operation.request_id in self._queue_timings:
                    self._queue_timings[operation.request_id].setdefault(
                        "execution_started_at", self.monotonic()
                    )
                actor = (
                    AuthenticatedActorContext(receipt["actor"])
                    if receipt["authenticated"]
                    else None
                )
                # Stable unique per-unit provenance; never reuse an action ordinal across units.
                unit_request_id = (
                    "unit-"
                    + hashlib.sha256(
                        json.dumps([operation.request_id, operation.unit_id]).encode()
                    ).hexdigest()
                )
                queue_state = queue.status(workspace, operation.request_id)
                prior_confirmed_effects: list[dict[str, Any]] = []
                prior_shared_identity_ids: dict[int, set[str]] = {}
                for queued in queue_state["operations"]:
                    if queued["unit_id"] == operation.unit_id:
                        break
                    prior_result = queued.get("result") or {}
                    if queued.get("status") != "completed" or not isinstance(prior_result, Mapping):
                        continue
                    for pair in prior_result.get("_shared_identity_ids", ()):
                        if (
                            isinstance(pair, (list, tuple))
                            and len(pair) == 2
                            and type(pair[0]) is int
                            and isinstance(pair[1], str)
                            and pair[1]
                        ):
                            prior_shared_identity_ids.setdefault(pair[0], set()).add(pair[1])
                    prior_confirmed_effects.append(
                        {
                            "unit_id": str(queued["unit_id"]),
                            "status": queued["status"],
                            "product_outcome": prior_result.get("product_outcome"),
                            "reason": prior_result.get("product_reason"),
                            "affected_note_ids": list(
                                prior_result.get("affected_stable_note_ids", ())
                            ),
                            "message": prior_result.get("message"),
                        }
                    )
                started = self.monotonic()

                def before_effect() -> bool:
                    nonlocal cancellation_seen
                    allowed = queue.cancellation_boundary(workspace, operation.request_id)
                    cancellation_seen = not allowed
                    return allowed

                core_kwargs: dict[str, Any] = {
                    "prepared_execution": (
                        operation.payload,
                        int(operation.unit_id),
                        dict(operation.dependency_results or {}),
                        tuple(prior_confirmed_effects),
                        {
                            group: next(iter(ids))
                            for group, ids in prior_shared_identity_ids.items()
                            if len(ids) == 1
                        },
                    ),
                }
                core_kwargs["before_effect"] = before_effect
                result = self.core_execute(
                    receipt["message"], unit_request_id, actor, None, **core_kwargs
                )
                result = self._complete_execution(result, started, started)
                result = _present_read_visualizations(
                    result,
                    self.insights_service,
                    actor_id=str(receipt["actor"]),
                )
                response = application_result_to_response(result)
                dirty = any(
                    stage.name == "index_refresh" and stage.outcome is OperationalOutcome.FAILED
                    for stage in result.operational.stages
                )
                if dirty:
                    self._queue_index_dirty = True
                    response.update(
                        status="failed",
                        product_outcome="CANNOT_ANSWER",
                        product_reason="INDEX_REFRESH_FAILED",
                    )
                elif (
                    cancellation_seen
                    and result.status
                    in {
                        ApplicationStatus.COMPLETED,
                        ApplicationStatus.PARTIAL,
                        ApplicationStatus.NEEDS_ATTENTION,
                    }
                    and not any(
                        action.status.value == "failed"
                        or any(unit.status.value == "failed" for unit in action.unit_results)
                        or bool(action.bulk_result and action.bulk_result.failed)
                        for action in result.action_results
                    )
                    and not any(
                        stage.outcome is OperationalOutcome.FAILED
                        for stage in result.operational.stages
                    )
                ):
                    affected = bool(response.get("affected_stable_note_ids"))
                    response.update(
                        status="partial" if affected else "cancelled",
                        product_outcome="CANCELLED",
                        product_reason="CANCELLED_WITH_EFFECTS"
                        if affected
                        else "CANCELLED_NO_EFFECTS",
                        message="Request cancelled after preserving any confirmed effects.",
                    )
                    queue.finish(
                        workspace,
                        operation.request_id,
                        operation.unit_id,
                        response,
                        cancelled_at_boundary=True,
                    )
                    cancellation_finalized = True
                elif response["product_outcome"] == "CLARIFY":
                    response["clarification"] = self._clarification_view(result)
                    if (
                        self.clarification_continuation_enabled
                        and receipt.get("conversation_id") is not None
                        and self.conversation_root_resolver is not None
                    ):
                        clarification_store = LocalClarificationStore(
                            self.conversation_root_resolver.resolve(receipt["actor"]),
                            receipt["conversation_id"],
                        )
                        pending = self._planner_pending_decision(result, receipt["message"])
                        if pending is not None:
                            with clarification_store.locked():
                                clarification_store.replace(pending)
                if self.conversation_root_resolver is not None:
                    trace_store = LocalDeliveryResultStore(
                        self.conversation_root_resolver.resolve(receipt["actor"])
                        / "delivery-results"
                    )
                    self._persist_product_diagnostic(
                        result,
                        response,
                        trace_store,
                        trace_store.fingerprint(
                            receipt["message"], receipt["conversation_id"] or MAIN_CONVERSATION_ID
                        ),
                    )
                if cancellation_finalized:
                    pass
                elif dirty:
                    queue.fail_operation(
                        workspace,
                        operation.request_id,
                        operation.unit_id,
                        "INDEX_REFRESH_FAILED",
                        result=response,
                        index_uncertain=True,
                    )
                elif response["product_outcome"] == "CLARIFY":
                    queue.clarify_operation(
                        workspace,
                        operation.request_id,
                        operation.unit_id,
                        response.get("product_reason") or "clarification",
                        result=response,
                    )
                elif result.status is not ApplicationStatus.COMPLETED:
                    queue.fail_operation(
                        workspace,
                        operation.request_id,
                        operation.unit_id,
                        response.get("product_reason") or "operation_failed",
                        result=response,
                    )
                else:
                    if result._shared_identity_ids:
                        response["_shared_identity_ids"] = [
                            list(row) for row in result._shared_identity_ids
                        ]
                    queue.finish(workspace, operation.request_id, operation.unit_id, response)
            except Exception as error:
                # A Core/refresh exception can leave a physical effect uncertain. Reconcile
                # indexes before subsequent Atlas work; never automatically repeat the unit.
                self._queue_index_dirty = True
                try:
                    queue.fail_operation(
                        workspace,
                        operation.request_id,
                        operation.unit_id,
                        type(error).__name__,
                        result=response,
                        index_uncertain=True,
                    )
                except Exception:
                    # A concurrent durable cancellation may already have terminalized this row.
                    if queue.status(workspace, operation.request_id)["status"] != "cancelled":
                        raise

    def product_progress(
        self,
        request_id: str,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
    ) -> dict[str, Any]:
        """Project only the current authenticated request's observed durable queue milestones."""
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("request_id must be non-empty")
        actor = self._resolve_actor(authenticated_actor, external_principal)
        empty = {
            "version": 1,
            "request_id": request_id,
            "stage": "starting",
            "progress": 0,
            "details": [],
            "sequence": 0,
            "complete": False,
            "successful": False,
            "terminal_status": None,
            "available": False,
            "observed_stages": [],
            "observed_activity": [],
        }
        queue = self.operation_queue
        if queue is None:
            return empty
        queue_id = hashlib.sha256(
            json.dumps([actor, request_id], ensure_ascii=False).encode()
        ).hexdigest()
        try:
            state = queue.status(self.queue_workspace, queue_id)
            receipt = queue.receipt(self.queue_workspace, queue_id)
        except OperationQueueError:
            return empty

        observed: list[dict[str, Any]] = []
        observed_activity: list[dict[str, Any]] = []
        sources = [(state.get("preparation_evidence"), None)]
        sources.extend(
            (item.get("result", {}).get("operational"), item.get("unit_id"))
            for item in state.get("operations", ())
            if item.get("result")
        )
        for evidence, unit_id in sources:
            if not isinstance(evidence, Mapping):
                continue
            for stage in evidence.get("stages", ()):
                if not isinstance(stage, Mapping):
                    continue
                calls = stage.get("provider_calls", ())
                observed.append(
                    {
                        "name": stage.get("name"),
                        "outcome": stage.get("outcome"),
                        "duration_ms": stage.get("duration_ms"),
                        "unit_id": unit_id,
                        "provider_calls": [
                            {
                                key: call[key]
                                for key in ("name", "outcome", "model", "duration_ms")
                                if key in call
                            }
                            for call in calls
                            if isinstance(call, Mapping)
                        ],
                    }
                )
            for entry in evidence.get("activity", ()):
                if isinstance(entry, Mapping) and isinstance(entry.get("name"), str):
                    observed_activity.append({**dict(entry), "unit_id": unit_id})

        # Provider outputs are persisted incrementally in an actor-scoped private receipt.
        # Project only the existing safe summary; never return the diagnostic trace itself.
        if deep_write_trace_enabled() and self.conversation_root_resolver is not None:
            try:
                conversation_id = receipt.get("conversation_id") or MAIN_CONVERSATION_ID
                trace_store = LocalDeliveryResultStore(
                    self.conversation_root_resolver.resolve(actor) / "delivery-results"
                )
                fingerprint = trace_store.fingerprint(receipt["message"], conversation_id)
                trace = trace_store.load_incremental_diagnostic_trace(request_id, fingerprint)
                trace_activity = diagnostic_trace_to_activity(trace)
                if trace_activity:
                    observed_activity = trace_activity + [
                        entry for entry in observed_activity if entry not in trace_activity
                    ]
            except (DeliveryResultError, KeyError, TypeError, ValueError, OSError):
                # Private diagnostics are optional; queue progress remains available.
                pass

        status = str(state.get("status", "received"))
        status_progress = {
            QueueStatus.RECEIVED: ("received", 0),
            QueueStatus.PREPARING: ("planner.started", 50),
            QueueStatus.PREPARED: ("planner.ready", 68),
            QueueStatus.EXECUTING: ("action.write.started", 84),
            QueueStatus.COMPLETED: ("finalizing", 94),
            QueueStatus.CLARIFICATION: ("finalizing", 94),
            QueueStatus.ERROR: ("finalizing", 94),
            QueueStatus.CANCELLED: ("cancelled", 100),
        }
        stage, progress = status_progress.get(status, ("starting", 0))
        if status == QueueStatus.EXECUTING:
            active_operation = next(
                (item for item in state.get("operations", ()) if item.get("status") == "executing"),
                None,
            )
            if active_operation is not None:
                operation = str(active_operation.get("operation") or "operation")
                stage = f"action.{operation}.started"
                progress = {"write": 84, "retrieve": 76, "delegate": 78}.get(operation, 68)
        completed_units = sum(
            item.get("status") == "completed" for item in state.get("operations", ())
        )
        call_count = sum(len(item["provider_calls"]) for item in observed)
        sequence = (
            (list(status_progress).index(status) + 1) * 1000 + completed_units * 100 + call_count
        )
        complete = False
        successful = False
        terminal_status = None
        delivery_result = None
        if (
            status
            in {
                QueueStatus.COMPLETED,
                QueueStatus.CLARIFICATION,
                QueueStatus.ERROR,
                QueueStatus.CANCELLED,
            }
            and self.conversation_root_resolver
        ):
            conversation_id = receipt.get("conversation_id") or MAIN_CONVERSATION_ID
            store = LocalDeliveryResultStore(
                self.conversation_root_resolver.resolve(actor) / "delivery-results"
            )
            fingerprint = store.fingerprint(receipt["message"], conversation_id)
            delivery_result = store.load(request_id, fingerprint)
            persisted_delivery = delivery_result is not None
            if delivery_result is None:
                # The SQLite queue is the durable execution record. Reconstruct the bounded
                # terminal projection after restart even when the original HTTP waiter vanished.
                delivery_result = self._queued_response(request_id, state, queue_id=queue_id)
            # A cancellation during preparation has no operation result row, but its terminal
            # queue state is sufficient to recover a truthful no-effect delivery. Other
            # terminal projections remain incomplete until their delivery record was persisted.
            complete = persisted_delivery or status == QueueStatus.CANCELLED
            if complete:
                terminal_status = (
                    "completed"
                    if status == QueueStatus.COMPLETED
                    else "clarification"
                    if status == QueueStatus.CLARIFICATION
                    else "error"
                    if status == QueueStatus.ERROR
                    else "cancelled"
                )
                successful = (
                    terminal_status == "completed" and delivery_result.get("status") == "completed"
                )
                stage = "complete" if successful else terminal_status
                progress = 100 if successful else 94
                sequence += 1_000_000
        details = [
            call.get("name", "")
            for item in observed
            for call in item["provider_calls"]
            if call.get("name")
        ]
        return {
            "version": 1,
            "request_id": request_id,
            "stage": stage,
            "progress": progress,
            "details": details[-6:],
            "sequence": sequence,
            "complete": complete,
            "successful": successful,
            "terminal_status": terminal_status,
            "available": True,
            "queue_status": status.value if isinstance(status, QueueStatus) else str(status),
            "cancel_requested": bool(state.get("cancel_requested")),
            "thread_mode": state.get("thread_mode", "unknown"),
            "product_reason": (
                delivery_result.get("product_reason") if complete and delivery_result else None
            ),
            "observed_stages": observed,
            "observed_activity": observed_activity,
        }

    def cancel_product_request(
        self,
        conversation_id: str,
        request_id: str,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
    ) -> dict[str, Any]:
        """Cancel an actor-owned durable delivery, preserving whether the effect already began."""
        if not isinstance(conversation_id, str) or not conversation_id:
            raise ValueError("conversation_id must be non-empty")
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("request_id must be non-empty")
        if self.operation_queue is None:
            return {
                "request_id": request_id,
                "conversation_id": conversation_id,
                "outcome": "unsupported",
            }
        actor = self._resolve_actor(authenticated_actor, external_principal)
        queue_id = hashlib.sha256(
            json.dumps([actor, request_id], ensure_ascii=False).encode()
        ).hexdigest()
        outcome = self.operation_queue.request_cancel(
            self.queue_workspace, queue_id, conversation_id
        )
        # Wake the durable waiter so it re-reads terminal state even if the original
        # browser request disappeared. SQLite remains the source of truth after restart.
        with self._queue_condition:
            self._queue_condition.notify_all()
        return {"request_id": request_id, "conversation_id": conversation_id, "outcome": outcome}

    def _queued_response(
        self,
        request_id: str,
        state: Mapping[str, Any],
        *,
        queue_id: str | None = None,
        queue_wait_duration_ms: float | None = None,
    ) -> dict[str, Any]:
        """Project durable per-unit results onto the existing product response envelope."""
        operations = state["operations"]
        results = [(op, op["result"]) for op in operations if op["result"] is not None]
        if len(operations) == 1 and len(results) == 1:
            response = dict(results[0][1])
            response.pop("_shared_identity_ids", None)
            proposal = next(
                (
                    action.get("apolo", {}).get("forge_proposal")
                    for action in response.get("actions", ())
                    if isinstance(action, Mapping)
                    and isinstance(action.get("apolo"), Mapping)
                    and isinstance(action["apolo"].get("forge_proposal"), Mapping)
                ),
                None,
            )
            demos = next(
                (
                    action.get("apolo", {}).get("visualization_demos")
                    for action in response.get("actions", ())
                    if isinstance(action, Mapping)
                    and isinstance(action.get("apolo"), Mapping)
                    and isinstance(action["apolo"].get("visualization_demos"), list)
                ),
                None,
            )
            if (proposal is not None or demos is not None) and isinstance(
                response.get("message"), str
            ):
                response["presentations"] = [
                    {
                        "text": response["message"],
                        "unit_id": operations[0]["unit_id"],
                        **(
                            {"speaker_id": response["speaker_id"]}
                            if isinstance(response.get("speaker_id"), str)
                            else {}
                        ),
                        **(
                            {
                                "feedback_report": response["feedback_report"],
                                "feedback_report_original": response["feedback_report"],
                            }
                            if isinstance(response.get("feedback_report"), str)
                            else {}
                        ),
                        **({"forge_proposal": proposal} if proposal is not None else {}),
                        **({"visualization_demos": demos} if demos is not None else {}),
                    }
                ]
            if not isinstance(response.get("presentations"), list):
                visualizations = _thread_visualization_presentations(
                    response, operations[0]["unit_id"]
                )
                if visualizations:
                    base = {
                        "text": response["message"],
                        "unit_id": operations[0]["unit_id"],
                        **(
                            {"speaker_id": response["speaker_id"]}
                            if isinstance(response.get("speaker_id"), str)
                            else {}
                        ),
                    }
                    response["presentations"] = [base, *visualizations]
            response["actions"] = [dict(action) for action in response.get("actions", ())]
            _strip_thread_visualizations(response["actions"])
        else:
            response = application_result_to_response(
                ApplicationResult(request_id, ApplicationStatus.COMPLETED, (), ())
            )
            actions = []
            affected = []
            for _op, result in results:
                for action in result["actions"]:
                    actions.append({**action, "action_index": len(actions)})
                affected.extend(result["affected_stable_note_ids"])
            response["actions"] = actions
            _strip_thread_visualizations(response["actions"])
            response["affected_stable_note_ids"] = list(dict.fromkeys(affected))
            if affected:
                try:
                    response["note_result_snapshot"] = affected_notes_snapshot(
                        tuple(dict.fromkeys(affected)), _current_time()["timestamp"]
                    ).to_payload()
                except ValueError:
                    pass
            messages = [result["message"] for _, result in results if result.get("message")]
            if messages:
                response["message"] = "\n\n".join(messages)
                presentations = []
                for op, result in results:
                    message = result.get("message")
                    if not isinstance(message, str) or not message.strip():
                        continue
                    presentation = {"text": message, "unit_id": op["unit_id"]}
                    if isinstance(result.get("speaker_id"), str):
                        presentation["speaker_id"] = result["speaker_id"]
                    if isinstance(result.get("feedback_report"), str):
                        presentation["feedback_report"] = result["feedback_report"]
                        presentation["feedback_report_original"] = result["feedback_report"]
                    proposal = next(
                        (
                            action.get("apolo", {}).get("forge_proposal")
                            for action in result.get("actions", ())
                            if isinstance(action, Mapping)
                            and isinstance(action.get("apolo"), Mapping)
                            and isinstance(action["apolo"].get("forge_proposal"), Mapping)
                        ),
                        None,
                    )
                    if proposal is not None:
                        presentation["forge_proposal"] = proposal
                    demos = next(
                        (
                            action.get("apolo", {}).get("visualization_demos")
                            for action in result.get("actions", ())
                            if isinstance(action, Mapping)
                            and isinstance(action.get("apolo"), Mapping)
                            and isinstance(action["apolo"].get("visualization_demos"), list)
                        ),
                        None,
                    )
                    if demos is not None:
                        presentation["visualization_demos"] = demos
                    presentations.append(presentation)
                    presentations.extend(_thread_visualization_presentations(result, op["unit_id"]))
                if len(presentations) > 1 or len(operations) > 1:
                    response["presentations"] = presentations
                authors = {r.get("speaker_id") for _, r in results}
                if len(authors) == 1 and None not in authors and len(results) == len(operations):
                    response["speaker_id"] = next(iter(authors))
            reports = [r["feedback_report"] for _, r in results if r.get("feedback_report")]
            if reports:
                report = "\n\n".join(reports)
                if len(presentations if messages else []) > 1 and len(reports) > 1:
                    response.pop("feedback_report", None)
                elif len(report.encode("utf-8")) <= 8192:
                    response["feedback_report"] = report
                else:
                    response["message"] = "\n\n".join([*messages, *reports])
                    response.pop("speaker_id", None)
            if any(result.get("product_outcome") == "CANNOT_ANSWER" for _, result in results):
                response.update(
                    product_outcome="CANNOT_ANSWER", product_reason="INCOMPLETE_EVIDENCE"
                )
            if results:
                response["pending_work"] = next(
                    (r["pending_work"] for _, r in results if r["pending_work"]["required"]),
                    results[-1][1]["pending_work"],
                )
                clarification = next(
                    (r["clarification"] for _, r in results if "clarification" in r), None
                )
                if clarification is not None:
                    response["clarification"] = clarification
        response["request_id"] = request_id
        response["thread_mode"] = state.get("thread_mode", "unknown")
        if state.get("status") == QueueStatus.CANCELLED:
            affected = bool(response.get("affected_stable_note_ids"))
            response.update(
                status="partial" if affected else "cancelled",
                kind="cancelled",
                product_outcome="CANCELLED",
                product_reason="CANCELLED_WITH_EFFECTS" if affected else "CANCELLED_NO_EFFECTS",
                message="Request cancelled after preserving any confirmed effects."
                if affected
                else "Request cancelled before any effects were made.",
            )
        if state.get("status") == QueueStatus.CLARIFICATION:
            blocked = any(
                item.get("error") == "READ_THREAD_WRITE_REQUIRES_NEW_THREAD"
                for item in state.get("operations", ())
            )
            if blocked:
                response.update(
                    status="needs_attention",
                    kind="clarification",
                    product_outcome="CLARIFY",
                    product_reason="READ_THREAD_WRITE_REQUIRES_NEW_THREAD",
                    message=state.get("explanation")
                    or "Start this write as a new request from the feed.",
                    clarification={
                        "request_id": request_id,
                        "options": [],
                        "continuation": "new_request",
                    },
                )
        if isinstance(response.get("clarification"), dict):
            response["clarification"] = {**response["clarification"], "request_id": request_id}
        # Preserve provider calls in the standard response envelope. Offsets are unit-local;
        # no fabricated parent elapsed time or global coverage is reported across restart.
        operational: dict[str, Any] = {
            "request_id": request_id,
            "total_duration_ms": None,
            "stages": [],
        }
        if queue_wait_duration_ms is not None:
            operational["queue_wait_duration_ms"] = queue_wait_duration_ms
        observed_activity: list[dict[str, Any]] = []
        sources = [(None, state.get("preparation_evidence"))] + [
            (op["unit_id"], r["operational"]) for op, r in results
        ]
        for unit_id, evidence in sources:
            if not evidence:
                continue
            for stage in evidence.get("stages", ()):
                entry = {
                    **stage,
                    "request_id": request_id,
                    "execution_request_id": evidence.get("request_id"),
                    "unit_id": unit_id,
                }
                entry.pop("start_offset_ms", None)
                entry["provider_calls"] = [
                    {**call, "request_id": request_id} for call in stage.get("provider_calls", ())
                ]
                operational["stages"].append(entry)
            for decision in evidence.get("decisions", ()):
                operational.setdefault("decisions", []).append(
                    {**decision, "request_id": request_id, "unit_id": unit_id}
                )
            for entry in evidence.get("activity", ()):
                if isinstance(entry, Mapping) and isinstance(entry.get("name"), str):
                    observed_activity.append({**dict(entry), "unit_id": unit_id})
        if observed_activity:
            operational["activity"] = observed_activity
        if (
            deep_write_trace_enabled()
            and self.operation_queue is not None
            and self.conversation_root_resolver is not None
        ):
            try:
                receipt = self.operation_queue.receipt(self.queue_workspace, queue_id or request_id)
                actor = receipt.get("actor")
                if isinstance(actor, str) and isinstance(receipt.get("message"), str):
                    conversation_id = receipt.get("conversation_id") or MAIN_CONVERSATION_ID
                    trace_store = LocalDeliveryResultStore(
                        self.conversation_root_resolver.resolve(actor) / "delivery-results"
                    )
                    trace = trace_store.load_incremental_diagnostic_trace(
                        request_id,
                        trace_store.fingerprint(receipt["message"], conversation_id),
                    )
                    preparation_activity = diagnostic_trace_to_activity(
                        trace, include_adapter=False
                    )
                    if preparation_activity:
                        operational["activity"] = preparation_activity + operational.get(
                            "activity", []
                        )
            except (
                DeliveryResultError,
                OperationQueueError,
                KeyError,
                TypeError,
                ValueError,
                OSError,
            ):
                pass
        response["operational"] = operational
        if state["status"] == QueueStatus.CANCELLED:
            affected = bool(response.get("affected_stable_note_ids")) or any(
                op["status"] == "completed"
                and bool((op.get("result") or {}).get("affected_stable_note_ids"))
                for op in operations
            )
            response.update(
                status="partial" if affected else "cancelled",
                kind="cancelled",
                product_outcome="CANCELLED",
                product_reason="CANCELLED_WITH_EFFECTS" if affected else "CANCELLED_NO_EFFECTS",
                message="Request cancelled after preserving any confirmed effects."
                if affected
                else "Request cancelled before any effects were made.",
            )
        elif state["status"] == QueueStatus.ERROR:
            response.update(
                status="partial"
                if any(op["status"] == "completed" for op in operations)
                or response["affected_stable_note_ids"]
                else "failed",
                product_outcome="CANNOT_ANSWER",
                product_reason=state.get("error") or "OPERATIONAL_FAILURE",
            )
        elif state["status"] == QueueStatus.CLARIFICATION:
            response.update(
                status="partial"
                if any(op["status"] == "completed" for op in operations)
                else "needs_attention",
                product_outcome="CLARIFY",
                product_reason=next(
                    (op["error"] for op in operations if op["status"] == "clarification"), None
                )
                or "WRITE_STAGE_NOT_WRITE",
            )
        if state["status"] == QueueStatus.CANCELLED or (
            state["status"] == QueueStatus.CLARIFICATION
            and response.get("product_reason") == "READ_THREAD_WRITE_REQUIRES_NEW_THREAD"
        ):
            response.pop("speaker_id", None)
        response["queue_operations"] = [
            {
                "unit_id": op["unit_id"],
                "operation": op["operation"],
                "status": op["status"],
                "error": op["error"],
                **(
                    {
                        "request_id": op["result"]["request_id"],
                        "history": op["result"].get("history"),
                        "pending_work": op["result"].get("pending_work"),
                        "product_outcome": op["result"].get("product_outcome"),
                    }
                    if op["result"]
                    else {}
                ),
            }
            for op in operations
        ]
        response["queue_preparation"] = {"explanation": state.get("explanation")}
        if not LocalDeliveryResultStore.response_fits_record(request_id, response):
            operational.pop("decisions", None)
        return response

    def _finish_product_result(
        self,
        result: ApplicationResult,
        store: LocalDeliveryResultStore | None,
        fingerprint: str | None,
        clarification_store: LocalClarificationStore | None,
        *,
        original_request: str | None = None,
        force_replay: bool = False,
    ) -> dict[str, object]:
        """Persist only one safely resumable decision and replay all product outcomes."""
        response = application_result_to_response(result)
        if response["product_outcome"] == "CLARIFY":
            view = self._clarification_view(result)
            response["clarification"] = view
            if clarification_store is not None:
                pending = self._pending_decision(result, view)
                if pending is None and original_request is not None:
                    pending = self._planner_pending_decision(result, original_request)
                if pending is not None:
                    clarification_store.replace(pending)
                elif result.clarification_code is None:
                    # A choice with no bounded safe options cannot be resumed in this v1.
                    response["product_outcome"] = "CANNOT_ANSWER"
                    response["product_reason"] = "INCOMPLETE_EVIDENCE"
        if (
            store is not None
            and fingerprint is not None
            and (
                force_replay
                or result.affected_stable_note_ids
                or response["product_outcome"] == "CLARIFY"
                or _has_provider_attempts(result)
            )
        ):
            store.save(result.request_id, fingerprint, response, _current_time()["timestamp"])
        self._persist_product_diagnostic(result, response, store, fingerprint)
        return response

    def _handle_pending_delivery(
        self,
        user_request: str,
        request_id: str,
        conversation_id: str | None,
        actor: str,
        store: LocalDeliveryResultStore | None,
        fingerprint: str | None,
        clarification_store: LocalClarificationStore | None,
    ) -> dict[str, object] | None:
        """Return same-thread replies to the regular Orfeo planning path."""
        pending = clarification_store.read() if clarification_store is not None else None
        if pending is None:
            return None
        # The prior user turn and Odyssey's clarification are already in this
        # conversation's history. Clear only the pending marker; the caller will
        # enqueue/execute this reply as a fresh Orfeo request with that history.
        # Replaying a saved plan here would bypass Orfeo and could repeat effects.
        clarification_store.clear()
        return None

    def _planner_pending_decision(
        self, result: ApplicationResult, original_request: str
    ) -> PendingClarification | None:
        """Store a lowerer clarification and its no-write plan for guarded continuation."""
        if (
            self.conversation_root_resolver is None
            or self.vault_repository is None
            or self.canonical_schema is None
            or result.clarification_resume_plan is None
            or len(result.clarification_options) < 2
            or not isinstance(result.clarification_reference, str)
            or not result.clarification_reference.strip()
        ):
            return None
        try:
            options = tuple(
                ClarificationOption(
                    id=str(row["id"]),
                    label=str(row["label"]),
                    note_type=str(row["note_type"]),
                    evidence=str(row["evidence"]),
                )
                for row in result.clarification_options
            )
            guards = tuple(
                current_identity_guard(self.vault_repository, self.canonical_schema, option.id)
                for option in options
            )
            raw_plan = asdict(result.clarification_resume_plan)
            raw_actions = raw_plan["actions"]
            if len(raw_actions) != 1 or raw_actions[0].get("kind") != "write":
                return None
            resumable_units = [
                {key: value for key, value in unit.items() if key != "reference_lookup_only"}
                for unit in raw_actions[0]["units"]
            ]
            return PendingClarification(
                original_request,
                result.request_id,
                result.request_id,
                options,
                guards,
                requested_reference=result.clarification_reference,
                resume_plan=json.loads(
                    json.dumps(
                        {
                            "actions": [{"kind": "write", "units": resumable_units}],
                            "limitations": raw_plan["limitations"],
                            "presentation_intent": raw_plan["presentation_intent"],
                        },
                        ensure_ascii=False,
                    )
                ),
            )
        except (KeyError, TypeError, ValueError, ReferencePreflightError):
            return None

    def _persist_product_diagnostic(
        self,
        result: ApplicationResult,
        response: Mapping[str, Any],
        store: LocalDeliveryResultStore | None,
        fingerprint: str | None,
    ) -> None:
        trace = result.operational.diagnostic_trace
        if store is not None and fingerprint is not None and isinstance(trace, Mapping):
            diagnostic_record = {
                **dict(trace),
                "core_result": {
                    "status": response.get("status"),
                    "product_outcome": response.get("product_outcome"),
                    "product_reason": response.get("product_reason"),
                    "affected_stable_note_ids": response.get("affected_stable_note_ids"),
                    "actions": response.get("actions"),
                    "history": response.get("history"),
                    "persisted_notes": self._diagnostic_persisted_notes(
                        response.get("affected_stable_note_ids", ())
                    ),
                },
            }
            try:
                store.save_diagnostic_trace(
                    result.request_id,
                    fingerprint,
                    diagnostic_record,
                    _current_time()["timestamp"],
                )
            except Exception:
                # Deep telemetry is best-effort and must never alter the product response.
                pass

    def _diagnostic_persisted_notes(self, stable_note_ids: object) -> dict[str, object]:
        """Read back only notes affected by an explicitly enabled synthetic deep trace."""
        if self.vault_repository is None or not isinstance(stable_note_ids, (list, tuple)):
            return {"status": "unavailable", "reason": "repository_or_ids_unavailable"}
        wanted = {value for value in stable_note_ids if isinstance(value, str)}
        rows = []
        try:
            for path in self.vault_repository.list_markdown_paths():
                markdown = self.vault_repository.read_text(path)
                note = parse_note(markdown)
                stable_id = note.metadata.get("id")
                if stable_id not in wanted:
                    continue
                rows.append(
                    {
                        "path": path,
                        "stable_id": stable_id,
                        "type": note.metadata.get("type"),
                        "name": note.metadata.get("name"),
                        "markdown": markdown,
                        "sha256": hashlib.sha256(markdown.encode("utf-8")).hexdigest(),
                    }
                )
        except Exception as error:
            return {"status": "unavailable", "error_type": type(error).__name__}
        return {"status": "captured", "notes": rows}

    def _pending_decision(
        self, result: ApplicationResult, view: dict[str, object]
    ) -> PendingClarification | None:
        """Accept only one previously grounded ambiguous write unit for safe continuation."""
        if (
            self.pending_recorder is None
            or self.vault_repository is None
            or self.canonical_schema is None
            or not result.pending_work.persisted
            or result.pending_work.record_id is None
            or result.affected_stable_note_ids
            or len(result.action_results) != 1
            or not isinstance(view["options"], list)
            or len(view["options"]) < 2
        ):
            return None
        try:
            record = self.pending_recorder.read(result.pending_work.record_id)
            incomplete = record["incomplete_actions"]
            if len(incomplete) != 1:
                return None
            action = incomplete[0]["planned_action"]
            execution = incomplete[0]["execution_result"]
            source_guard: str | None = None
            relational = False
            if action["kind"] == "write":
                units = action.get("units")
                if not isinstance(units, list):
                    return None
                relational_indices = [
                    index
                    for index, unit in enumerate(units)
                    if isinstance(unit, dict)
                    and isinstance(unit.get("target"), dict)
                    and unit["target"].get("relational_reference") is not None
                ]
                relational = len(relational_indices) == 1
                action_level = relational and execution["reason"] in {
                    "relational_evidence_ambiguous",
                    "relational_singular_ambiguous",
                }
                if action_level:
                    candidates = execution["candidate_note_ids"]
                    source_guard = execution.get("relational_evidence_guard")
                    target_unit_index = relational_indices[0]
                else:
                    candidates = _ambiguous_write_candidates(action, execution)
                    if candidates is None:
                        candidates = _ambiguous_reference_candidates(action, execution)
                    if candidates is None:
                        return None
                    target_unit_index, candidates = candidates
            elif action["kind"] == "retrieve":
                relational = action["plan"].get("relational_reference") is not None
                ordinary = (
                    action["plan"].get("entity") is not None
                    and execution["reason"] == "ambiguous_existing_target"
                )
                if action["result_shape"] != "single" or not (
                    ordinary
                    or relational
                    and execution["reason"]
                    in {"relational_evidence_ambiguous", "relational_singular_ambiguous"}
                ):
                    return None
                candidates = execution["candidate_note_ids"]
                source_guard = execution.get("relational_evidence_guard") if relational else None
            else:
                return None
            options = tuple(ClarificationOption(**item) for item in view["options"])
            if tuple(option.id for option in options) != tuple(candidates):
                return None
            guards = []
            for option in options:
                guards.append(
                    current_identity_guard(self.vault_repository, self.canonical_schema, option.id)
                )
            if relational and (
                not isinstance(source_guard, str)
                or re.fullmatch(r"[0-9a-f]{64}", source_guard) is None
            ):
                return None
            return PendingClarification(
                record["user_request"],
                result.request_id,
                result.pending_work.record_id,
                options,
                tuple(guards),
                source_guard,
                view.get("requested_reference"),
                target_unit_index if action["kind"] == "write" else None,
            )
        except (
            KeyError,
            IndexError,
            TypeError,
            ValueError,
            OSError,
            PendingWorkError,
            ReferencePreflightError,
        ):
            return None

    def _validated_resume_plan(self, pending: PendingClarification) -> RequestPlan:
        """Revalidate the one incomplete action; completed work is never replayed."""
        if self.pending_recorder is None or self.canonical_schema is None:
            raise ValueError("pending continuation is unavailable")
        if pending.resume_plan is not None:
            plan = validate_request_plan(pending.resume_plan, self.canonical_schema)
            if len(plan.actions) != 1 or not isinstance(plan.actions[0], WriteAction):
                raise ValueError("clarification resume plan is unsupported")
            return plan
        record = self.pending_recorder.read(pending.pending_record_id)
        if (
            record["request_id"] != pending.original_request_id
            or record["user_request"] != pending.original_request
            or record["affected_stable_note_ids"]
            or len(record["incomplete_actions"]) != 1
        ):
            raise ValueError("pending continuation is not singular")
        action = record["incomplete_actions"][0]["planned_action"]
        evidence = record["incomplete_actions"][0]["execution_result"]
        candidate_ids = tuple(option.id for option in pending.options)
        if action.get("kind") == "write":
            units = action.get("units")
            selected_index = pending.target_unit_index
            relational = (
                isinstance(units, list)
                and isinstance(selected_index, int)
                and 0 <= selected_index < len(units)
                and isinstance(units[selected_index], dict)
                and isinstance(units[selected_index].get("target"), dict)
                and units[selected_index]["target"].get("relational_reference") is not None
            )
            safe = (
                (
                    relational
                    and evidence.get("reason")
                    in {"relational_evidence_ambiguous", "relational_singular_ambiguous"}
                    and tuple(evidence.get("candidate_note_ids", ())) == candidate_ids
                    and evidence.get("relational_evidence_guard") == pending.source_evidence_guard
                )
                or (
                    (candidate := _ambiguous_write_candidates(action, evidence)) is not None
                    and candidate[1] == candidate_ids
                    and (
                        pending.target_unit_index is None
                        or candidate[0] == pending.target_unit_index
                    )
                )
                or (
                    (candidate := _ambiguous_reference_candidates(action, evidence)) is not None
                    and candidate[1] == candidate_ids
                    and (
                        pending.target_unit_index is None
                        or candidate[0] == pending.target_unit_index
                    )
                )
            )
        elif action.get("kind") == "retrieve":
            relational = action.get("plan", {}).get("relational_reference") is not None
            safe = (
                action.get("result_shape") == "single"
                and (
                    (
                        action.get("plan", {}).get("entity") is not None
                        and evidence.get("reason") == "ambiguous_existing_target"
                    )
                    or (
                        relational
                        and evidence.get("reason")
                        in {"relational_evidence_ambiguous", "relational_singular_ambiguous"}
                    )
                )
                and tuple(evidence.get("candidate_note_ids", ())) == candidate_ids
            )
            if relational and (
                not isinstance(pending.source_evidence_guard, str)
                or evidence.get("relational_evidence_guard") != pending.source_evidence_guard
            ):
                safe = False
        else:
            safe = False
        if evidence.get("status") != "deferred" or not safe:
            raise ValueError("pending continuation is not one supported decision")
        plan = validate_request_plan(
            {"actions": [action], "limitations": record["planner_limitations"]},
            self.canonical_schema,
        )
        if len(plan.actions) != 1 or not isinstance(plan.actions[0], WriteAction | RetrieveAction):
            raise ValueError("pending continuation is unsupported")
        return plan

    def _append_clarification_reply(
        self, actor: str, conversation_id: str | None, request_id: str | None, text: str
    ) -> None:
        """Retain the visible reply even when no Core execution is needed."""
        if conversation_id is not None:
            with self._conversation_lock:
                self._conversation_store(actor, conversation_id).append_turn(
                    request_id=request_id or allocate_request_id(),
                    role="user",
                    text=text,
                    created_at=_current_time()["timestamp"],
                )

    @staticmethod
    def _control_response(request_id: str | None, control: str) -> dict[str, object]:
        """Return a bounded non-executing product response for cancellation or stale state."""
        return {
            "request_id": request_id,
            "status": "completed" if control == "CANCEL" else "needs_attention",
            "product_outcome": "ANSWER" if control == "CANCEL" else "CANNOT_ANSWER",
            "product_reason": None if control == "CANCEL" else "STALE_EVIDENCE",
            "product_control": control,
            "actions": [],
            "affected_stable_note_ids": [],
            "operational": {"total_duration_ms": 0.0, "stages": []},
        }

    @staticmethod
    def _pending_clarification_response(
        request_id: str | None, pending: PendingClarification
    ) -> dict[str, object]:
        """Ask again with exactly the same bounded options and original request intact."""
        return {
            "request_id": request_id,
            "status": "needs_attention",
            "product_outcome": "CLARIFY",
            "product_reason": "AMBIGUOUS_REFERENCE",
            "clarification": {
                "request_id": pending.original_request_id,
                "reason": "AMBIGUOUS_REFERENCE",
                "requested_reference": pending.requested_reference,
                "options": [
                    {
                        "id": item.id,
                        "label": item.label,
                        **(
                            {"note_type": item.note_type, "evidence": item.evidence}
                            if item.note_type and item.evidence
                            else {}
                        ),
                    }
                    for item in pending.options
                ],
            },
            "actions": [],
            "affected_stable_note_ids": [],
            "operational": {"total_duration_ms": 0.0, "stages": []},
        }

    def _clarification_view(self, result: ApplicationResult) -> dict[str, object]:
        """Project only current, bounded, actor-local option labels for one unresolved decision."""
        presentation = next(
            (
                action.clarification or (unit.clarification if unit is not None else None)
                for action in result.action_results
                for unit in action.unit_results or (None,)
                if action.clarification is not None
                or unit is not None
                and unit.clarification is not None
            ),
            None,
        )
        candidates = next(
            (
                action.candidate_note_ids or (unit.candidates if unit is not None else ())
                for action in result.action_results
                for unit in action.unit_results or (None,)
                if action.reason
                in {
                    "ambiguous_existing_target",
                    "relational_evidence_ambiguous",
                    "relational_singular_ambiguous",
                }
                or unit is not None
                and unit.reason
                in {
                    "ambiguous_existing_target",
                    "ambiguous_existing_reference",
                }
            ),
            (),
        )
        options: list[dict[str, str]] = []
        if presentation is not None and tuple(
            candidate.id for candidate in presentation.candidates
        ) == tuple(candidates):
            options = [
                {
                    "id": candidate.id,
                    "label": candidate.label,
                    "note_type": candidate.note_type,
                    "evidence": candidate.evidence,
                }
                for candidate in presentation.candidates
            ]
        elif self.notes_service is not None and len(candidates) > 1:
            try:
                for note_id in candidates:
                    note = self.notes_service.detail(note_id).note
                    options.append({"id": note.id, "label": note.name})
            except (NotesQueryError, ValueError):
                options = []
        if not options and result.clarification_options:
            options = [
                {
                    key: str(item[key])
                    for key in ("id", "label", "note_type", "evidence")
                    if isinstance(item.get(key), str)
                }
                for item in result.clarification_options
                if isinstance(item, Mapping)
            ]
        return {
            "request_id": result.request_id,
            "reason": "AMBIGUOUS_REFERENCE"
            if options
            else "AMBIGUOUS_SET_SCOPE"
            if any(
                action.semantic_set is not None
                and action.semantic_set.outcome.value == "AMBIGUOUS_SET_SCOPE"
                for action in result.action_results
            )
            else result.clarification_code or "AMBIGUOUS_REFERENCE",
            "options": options,
            "requested_reference": presentation.requested_reference
            if presentation is not None
            else result.clarification_reference,
            "pending_record_id": result.pending_work.record_id
            if result.pending_work.persisted
            else None,
        }

    def notes(
        self,
        operation: str,
        payload: dict[str, object],
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
    ) -> dict[str, object]:
        """Execute one typed read-only Notes operation for the authenticated actor boundary.

        Actor resolution occurs even though current local-first Notes storage is root-bound. This
        preserves the existing outer isolation contract and prevents a route from bypassing it.
        """
        actor = self._resolve_actor(authenticated_actor, external_principal)
        self_note_id = self._bound_self_note_id(
            actor, authenticated_actor is not None or external_principal is not None
        )
        if self.notes_service is None:
            raise ValueError("Notes service is unavailable")
        if operation == "capabilities":
            if payload:
                raise ValueError("Notes capabilities payload is invalid")
            return _project_identity_presentation(
                _notes_to_response(self.notes_service.capabilities()), self_note_id
            )
        if operation.startswith("forge_"):
            if self.forge_repository is None or self.canonical_schema is None:
                raise ValueError("Forge is unavailable")
            workspace = self.queue_workspace
            resolved_actor = str(actor)
            if operation == "forge_begin":
                allowed = {"draft_id", "scope"}
                if set(payload) != allowed or not isinstance(payload.get("scope"), dict):
                    raise ValueError("Forge draft payload is invalid")
                return self.forge_repository.create(
                    workspace,
                    resolved_actor,
                    str(payload["draft_id"]),
                    self.canonical_schema,
                    payload["scope"],
                ) | {"kind": "forge_begin"}
            if operation == "forge_load":
                if set(payload) == {"scope"} and isinstance(payload.get("scope"), dict):
                    draft = self.forge_repository.latest(
                        workspace, resolved_actor, payload["scope"]
                    )
                    if draft is None:
                        raise ForgeError("draft unavailable")
                    return draft | {"kind": "forge_load"}
                if set(payload) != {"draft_id"}:
                    raise ValueError("Forge load payload is invalid")
                return self.forge_repository.get(
                    workspace, resolved_actor, str(payload["draft_id"])
                ) | {"kind": "forge_load"}
            if operation == "forge_update":
                required = {"draft_id", "expected_revision", "document"}
                if not required.issubset(payload) or set(payload) - (required | {"entry"}):
                    raise ValueError("Forge update payload is invalid")
                return self.forge_repository.update(
                    workspace,
                    resolved_actor,
                    str(payload["draft_id"]),
                    int(payload["expected_revision"]),
                    payload["document"],
                    payload.get("entry"),
                ) | {"kind": "forge_update"}
            if operation == "forge_translate":
                if set(payload) != {"draft_id", "expected_revision", "language", "target"}:
                    raise ValueError("Forge translation payload is invalid")
                draft = self.forge_repository.get(
                    workspace, resolved_actor, str(payload["draft_id"])
                )
                if draft["revision"] != payload["expected_revision"]:
                    raise ForgeError("stale draft revision")
                requested_target = payload["target"]
                if not isinstance(requested_target, Mapping):
                    raise ValueError("Forge translation target is invalid")
                target_kind = requested_target.get("kind")
                type_id = requested_target.get("type_id")
                property_id = requested_target.get("property_id")
                if (
                    target_kind == "type"
                    and set(requested_target) != {"kind", "type_id"}
                    or target_kind == "property"
                    and set(requested_target) != {"kind", "type_id", "property_id"}
                    or target_kind not in {"type", "property"}
                ):
                    raise ValueError("Forge translation target is invalid")
                scope = draft["scope"]
                scope_kind = scope.get("kind")
                scoped_type_id = scope.get("type_id") or scope.get("_created_type_id")
                scoped_property_id = scope.get("property_id") or scope.get("_created_property_id")
                target_in_scope = (
                    target_kind == "type" and type_id == scoped_type_id
                    if scope_kind in {"edit_type", "create_type"}
                    else target_kind == "property"
                    and type_id == scoped_type_id
                    and property_id == scoped_property_id
                )
                if scope_kind == "create_type" and target_kind == "property":
                    target_type = next(
                        (
                            item
                            for item in draft["document"]["types"]
                            if item["id"] == scoped_type_id
                        ),
                        None,
                    )
                    target_in_scope = target_in_scope or (
                        target_type is not None
                        and type_id == scoped_type_id
                        and any(item["id"] == property_id for item in target_type["properties"])
                    )
                if not target_in_scope:
                    raise ForgeError("translation target exceeds the selected Forge scope")
                document = json.loads(json.dumps(draft["document"]))
                target_type = next(
                    (item for item in document["types"] if item["id"] == type_id), None
                )
                target = (
                    next(
                        (item for item in target_type["properties"] if item["id"] == property_id),
                        None,
                    )
                    if target_type is not None and target_kind == "property" and property_id
                    else target_type
                )
                if target is None or self.hefesto_designer is None:
                    raise ForgeError("selected Forge presentation is unavailable")
                language = str(payload["language"])
                presentation = target.get("presentation", {})
                translations = self.hefesto_designer.translate_presentations(
                    {
                        "language": language,
                        "name": presentation.get("names", {}).get(language, target.get("name", "")),
                        "short_meaning": presentation.get("short_descriptions", {}).get(
                            language, presentation.get("short_description", "")
                        ),
                        "semantic_definition": target.get("description", ""),
                        "requested_locales": ["es", "ca", "fr", "en"],
                    }
                )
                presentation.setdefault("names", {})
                presentation.setdefault("short_descriptions", {})
                for locale in ("es", "ca", "fr", "en"):
                    if locale == language:
                        continue
                    localized = translations.get(locale, {})
                    if localized.get("name"):
                        presentation["names"][locale] = localized["name"]
                    if localized.get("short_meaning"):
                        presentation["short_descriptions"][locale] = localized["short_meaning"]
                target["presentation"] = presentation
                updated = self.forge_repository.update(
                    workspace,
                    resolved_actor,
                    str(payload["draft_id"]),
                    draft["revision"],
                    document,
                    {
                        "role": "user",
                        "text": "Localized visible labels in one grouped save.",
                        **(
                            {"property_snapshot": {"type_id": type_id, "property": target}}
                            if target_kind == "property"
                            else {}
                        ),
                    },
                )
                return {"kind": "forge_translate", "draft": updated}
            if operation == "forge_approve":
                if set(payload) != {"draft_id", "expected_revision"}:
                    raise ValueError("Forge approval payload is invalid")
                draft = self.forge_repository.get(
                    workspace, resolved_actor, str(payload["draft_id"])
                )
                if draft["revision"] != payload["expected_revision"]:
                    raise ForgeError("stale draft revision")
                validate_publish_compatibility(self.canonical_schema, draft["document"])
                return self.forge_repository.approve(
                    workspace,
                    resolved_actor,
                    str(payload["draft_id"]),
                    int(payload["expected_revision"]),
                ) | {"kind": "forge_approve"}
            if operation == "forge_publish":
                if set(payload) != {"draft_id", "expected_revision"}:
                    raise ValueError("Forge publication payload is invalid")
                self._publish_forge_schema(
                    workspace,
                    resolved_actor,
                    str(payload["draft_id"]),
                    int(payload["expected_revision"]),
                )
                return self.forge_repository.get(
                    workspace, resolved_actor, str(payload["draft_id"])
                ) | {"kind": "forge_publish"}
            if operation == "forge_turn":
                required = {"draft_id", "expected_revision", "message"}
                allowed = required | {"language"}
                if (
                    not required.issubset(payload)
                    or set(payload) - allowed
                    or not isinstance(payload.get("message"), str)
                ):
                    raise ValueError("Forge turn payload is invalid")
                draft = self.forge_repository.get(
                    workspace, resolved_actor, str(payload["draft_id"])
                )
                if draft["revision"] != payload["expected_revision"]:
                    raise ForgeError("stale draft revision")
                if self.hefesto_designer is None:
                    raise ValueError("Hefesto is unavailable")
                from odyssey_core.planner_capabilities import build_write_capabilities

                language = str(payload.get("language", "en"))[:2]
                history = _forge_conversation_history(draft["history"])
                scope = {
                    key: value for key, value in draft["scope"].items() if not key.startswith("_")
                }
                for field in ("type_id", "property_id"):
                    created_id = draft["scope"].get(f"_created_{field}")
                    if created_id is not None:
                        scope[field] = created_id
                pending = _forge_pending_property_proposals(
                    draft["history"], draft["document"], scope, language
                )
                capabilities = build_write_capabilities(self.canonical_schema)
                response = self.hefesto_designer.respond(
                    {
                        "note_schema": _forge_model_catalog(draft["document"]),
                        "presentation_metadata": _forge_presentation_metadata(
                            draft["document"], language
                        ),
                        "capabilities": _forge_capability_summary(
                            self.canonical_schema, capabilities
                        ),
                        "scope": scope,
                        "pending_property_proposals": pending,
                        "conversation_history": history,
                        "user_message": payload["message"],
                        "active_language": language,
                    }
                )
                candidate = compose_hefesto_proposal(draft["document"], draft["scope"], response)
                assistant_entry = {"role": "assistant", "text": response["assistant_text"]}
                property_suggestions = (
                    response["property_proposals"] if response["outcome"] == "change" else []
                )
                assistant_entry["property_suggestions"] = [
                    {
                        **suggestion,
                        "constraints": {
                            key: value
                            for key, value in suggestion["constraints"].items()
                            if value is not None and value != []
                        },
                        "proposal_id": f"{draft['revision']}:{index}",
                    }
                    for index, suggestion in enumerate(property_suggestions)
                ]
                assistant_entry["filter_examples"] = response["filter_examples"]
                assistant_entry["analytics_questions"] = response["analytics_questions"]
                assistant_entry["outcome"] = response["outcome"]
                if response["unresolved_decision"]:
                    assistant_entry["unresolved_decision"] = response["unresolved_decision"]
                explanation = response.get("explanation", "")
                if explanation:
                    assistant_entry["explanation"] = explanation

                visual_example = response["visual_example"]
                if response["outcome"] == "change" and isinstance(visual_example, Mapping):
                    preview = {
                        "state": "unavailable",
                        "synthetic": True,
                        "label": "Synthetic example — not workspace data",
                        "message": {
                            "es": "La demostración gráfica no está disponible ahora; el borrador sigue guardado.",
                            "ca": "La demostració gràfica no està disponible ara; l’esborrany continua desat.",
                            "fr": "La démonstration graphique est indisponible pour le moment ; le brouillon reste enregistré.",
                            "en": "The chart example is unavailable right now; the draft remains saved.",
                        }.get(
                            str(payload.get("language", "en"))[:2],
                            "The chart example is unavailable right now; the draft remains saved.",
                        ),
                    }
                    try:
                        columns = visual_example["columns"]
                        rows = [
                            dict(
                                zip(
                                    (item["property_id"] for item in columns),
                                    row["values"],
                                    strict=True,
                                )
                            )
                            for row in visual_example["rows"]
                        ]
                        note_names = [
                            row.get("note_name")
                            for row in visual_example["rows"]
                            if isinstance(row, Mapping)
                        ]
                        table = {"columns": columns, "rows": rows}
                        dependencies = visual_example["depends_on"]
                        preview["depends_on"] = dependencies
                        type_id = draft["scope"].get("_created_type_id") or draft["scope"].get(
                            "type_id"
                        )
                        if type_id is None and isinstance(response["type_proposal"], Mapping):
                            type_id = response["type_proposal"]["id"]
                        preview_type = next(
                            (item for item in candidate["types"] if item.get("id") == type_id),
                            None,
                        )
                        selected_ids = (
                            {item.get("id") for item in preview_type.get("properties", [])}
                            if preview_type
                            else set()
                        )
                        if set(dependencies).issubset(selected_ids):
                            if self.insights_service is None:
                                raise ValueError("Iris chart adapter is unavailable")
                            column_semantics = _forge_chart_column_semantics(
                                candidate,
                                {**visual_example, "table": table},
                                assistant_entry["property_suggestions"],
                                str(payload.get("language", "en"))[:2],
                                type_id=type_id,
                                canonical_type_ids={
                                    row.get("id") for row in self.canonical_schema.get("types", ())
                                },
                            )
                            identity_semantics = _forge_note_identity_semantics(candidate)
                            if len(note_names) != len(rows) or not all(
                                isinstance(name, str) for name in note_names
                            ):
                                # Archived Hefesto outputs predate intrinsic row names.
                                # Preserve their historical SQL schema when replaying them.
                                note_names = []
                            preview.update(
                                self.insights_service.preview_synthetic(
                                    str(visual_example["question"]),
                                    table,
                                    chart_question=str(visual_example["question"]),
                                    column_semantics=column_semantics,
                                    interface_language=(
                                        str(payload.get("language", ""))[:2]
                                        if str(payload.get("language", ""))[:2]
                                        in {"es", "ca", "fr", "en"}
                                        else None
                                    ),
                                    **(
                                        {
                                            "note_names": note_names,
                                            "identity_semantics": identity_semantics,
                                        }
                                        if note_names
                                        else {}
                                    ),
                                )
                            )
                            if preview.get("state") != "ready":
                                raise ValueError(
                                    "Iris produced no chart rows for the synthetic sample"
                                )
                        assistant_entry["visual_example"] = {**visual_example, "table": table}
                    except Exception:
                        # Sample preparation and rendering are optional; malformed sample rows
                        # must not discard Hefesto's valid conversational draft.
                        preview["state"] = "unavailable"
                    assistant_entry["chart_preview"] = preview

                updated = self.forge_repository.update(
                    workspace,
                    resolved_actor,
                    str(payload["draft_id"]),
                    int(payload["expected_revision"]),
                    candidate,
                    [
                        {"role": "user", "text": payload["message"]},
                        assistant_entry,
                    ],
                )
                return {
                    "kind": "forge_turn",
                    "assistant_text": response["assistant_text"],
                    "property_suggestions": assistant_entry["property_suggestions"],
                    "filter_examples": assistant_entry["filter_examples"],
                    "analytics_questions": assistant_entry["analytics_questions"],
                    **(
                        {"chart_preview": assistant_entry["chart_preview"]}
                        if "chart_preview" in assistant_entry
                        else {}
                    ),
                    **({"explanation": explanation} if explanation else {}),
                    "draft": updated,
                }
            raise ValueError("Forge operation is unsupported")
        if operation == "query":
            return _project_identity_presentation(
                _notes_to_response(
                    self.notes_service.query(
                        mode=str(payload.get("mode", "feed")),
                        query=str(payload.get("query", "")),
                        filters=payload.get("filters", ()),
                        sort=str(payload.get("sort", "relevance")),
                        page_size=payload.get("page_size", 20),
                        cursor=payload.get("cursor"),
                        snapshot_ids=payload.get("snapshot_ids", ()),
                        as_of=payload.get("as_of"),
                        embedder=self.notes_embedder
                        if payload.get("mode") == "intelligent"
                        else None,
                    )
                ),
                self_note_id,
            )
        if operation == "reference_atlas_search":
            if (
                set(payload) != {"note_id", "mention", "query", "fact"}
                or any(
                    not isinstance(payload.get(key), str)
                    for key in ("note_id", "mention", "query", "fact")
                )
                or not payload["note_id"].strip()
                or len(payload["mention"]) > 1024
                or len(payload["query"]) > 2048
                or len(payload["fact"]) > 4096
            ):
                raise ValueError("Atlas reference search payload is invalid")
            if self.atlas_reference_candidates is None:
                raise ValueError("Atlas reference search is unavailable")
            ids = self.atlas_reference_candidates(
                str(payload["query"]), str(payload["mention"]), str(payload["fact"]), actor
            )
            items = []
            for note_id in dict.fromkeys(item for item in ids if isinstance(item, str)):
                if note_id == payload["note_id"]:
                    continue
                try:
                    items.append(_summary_to_response(self.notes_service.detail(note_id).note))
                except (NotesQueryError, ValueError, KeyError):
                    continue
                if len(items) >= 20:
                    break
            return _project_identity_presentation(
                {"kind": "reference_candidates", "items": items}, self_note_id
            )
        if operation == "detail":
            if set(payload) != {"note_id"} or not isinstance(payload["note_id"], str):
                raise ValueError("Notes detail payload is invalid")
            return _project_identity_presentation(
                _notes_to_response(self.notes_service.detail(payload["note_id"])), self_note_id
            )
        if operation == "backlinks":
            allowed = {"note_id", "page_size", "cursor"}
            if set(payload) - allowed or not isinstance(payload.get("note_id"), str):
                raise ValueError("Notes backlinks payload is invalid")
            return _project_identity_presentation(
                _notes_to_response(
                    self.notes_service.backlinks(
                        payload["note_id"],
                        page_size=payload.get("page_size", 20),
                        cursor=payload.get("cursor"),
                    )
                ),
                self_note_id,
            )
        if operation in {"delete_fact", "delete_note", "edit_metadata", "update_fact_reference"}:
            if self.direct_notes_mutations is None or self.notes_mutation_actor is None:
                raise ValueError("Notes mutation service is unavailable")
            request_id = payload.get("request_id")
            if not isinstance(request_id, str) or not request_id:
                raise ValueError("Notes mutation request ID is invalid")
            common = {
                "note_id": payload.get("note_id"),
                "expected_revision": payload.get("expected_revision"),
                "expected_source_hash": payload.get("expected_source_hash"),
                "request_id": request_id,
                "actor": self.notes_mutation_actor(authenticated_actor, external_principal),
                "now": _current_time()["timestamp"],
            }
            with self._execute_lock:
                try:
                    if operation == "edit_metadata":
                        if (
                            set(payload)
                            not in (
                                {
                                    "note_id",
                                    "changes",
                                    "expected_revision",
                                    "expected_source_hash",
                                    "request_id",
                                },
                                {
                                    "note_id",
                                    "changes",
                                    "member_changes",
                                    "expected_revision",
                                    "expected_source_hash",
                                    "request_id",
                                },
                            )
                            or not isinstance(payload.get("changes"), dict)
                            or "member_changes" in payload
                            and not isinstance(payload.get("member_changes"), list)
                        ):
                            raise ValueError("Notes metadata edit payload is invalid")
                        result = self.direct_notes_mutations.edit_metadata(
                            **common,
                            changes=payload["changes"],
                            member_changes=payload.get("member_changes", ()),
                        )
                    elif operation == "delete_fact":
                        if set(payload) != {
                            "note_id",
                            "fact_locator",
                            "expected_revision",
                            "expected_source_hash",
                            "request_id",
                        } or not isinstance(payload.get("fact_locator"), str):
                            raise ValueError("Notes fact deletion payload is invalid")
                        result = self.direct_notes_mutations.delete_fact(
                            **common, fact_locator=payload["fact_locator"]
                        )
                    elif operation == "update_fact_reference":
                        if (
                            set(payload) - {"inline_target_id", "target_ids"}
                            != {
                                "note_id",
                                "fact_locator",
                                "reference_index",
                                "target_id",
                                "expected_revision",
                                "expected_source_hash",
                                "request_id",
                            }
                            or (
                                payload.get("target_id") is not None
                                and not isinstance(payload.get("target_id"), str)
                            )
                            or (
                                payload.get("inline_target_id") is not None
                                and not isinstance(payload.get("inline_target_id"), str)
                            )
                        ):
                            raise ValueError("Notes fact reference payload is invalid")
                        result = self.direct_notes_mutations.update_fact_reference(
                            **common,
                            fact_locator=payload["fact_locator"],
                            reference_index=payload["reference_index"],
                            target_id=payload["target_id"],
                            inline_target_id=payload.get("inline_target_id"),
                            target_ids=payload.get("target_ids"),
                            group_only=True,
                        )
                    elif operation == "delete_note":
                        if set(payload) != {
                            "note_id",
                            "expected_revision",
                            "expected_source_hash",
                            "request_id",
                        }:
                            raise ValueError("Notes deletion payload is invalid")
                        result = self.direct_notes_mutations.delete_note(**common)
                except DirectNoteMutationError:
                    raise
                try:
                    if self.refresh_affected_indexes is None:
                        self.refresh_indexes()
                    else:
                        self.refresh_affected_indexes((result.note_id,))
                except Exception:
                    self._queue_index_dirty = True
                    raise
            return {
                "kind": "mutation",
                "operation": result.operation,
                "note_id": result.note_id,
                "history": {"status": result.history.status.value},
            }
        if operation == "intelligent":
            if (
                self.intelligent_notes_execute is None
                or set(payload) - {"query", "filters", "page_size", "cursor", "sort"}
                or not isinstance(payload.get("query"), str)
                or not isinstance(payload.get("filters", ()), list)
            ):
                raise NotesQueryError("Intelligent Notes planning is unavailable")
            if payload.get("cursor") is not None:
                raise NotesQueryError("Intelligent Notes pages do not re-plan")
            execution = self.intelligent_notes_execute(payload["query"], payload.get("filters", ()))
            if isinstance(execution, tuple):
                page, operational = execution
                return _project_identity_presentation(
                    {
                        **_notes_to_response(page),
                        "operational": operational_to_response(operational),
                    },
                    self_note_id,
                )
            return _project_identity_presentation(_notes_to_response(execution), self_note_id)
        raise ValueError("Notes operation is unsupported")

    def calendar(
        self,
        operation: str,
        payload: dict[str, object],
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
    ) -> dict[str, object]:
        """Execute one deterministic Calendar projection for the authenticated actor boundary."""
        actor = self._resolve_actor(authenticated_actor, external_principal)
        self_note_id = self._bound_self_note_id(
            actor, authenticated_actor is not None or external_principal is not None
        )
        if self.calendar_service is None:
            raise ValueError("Calendar service is unavailable")
        if operation == "month":
            if set(payload) != {"month"} or not isinstance(payload.get("month"), str):
                raise ValueError("Calendar month payload is invalid")
            return _project_identity_presentation(
                _calendar_to_response(self.calendar_service.month(payload["month"])), self_note_id
            )
        if operation == "day":
            if set(payload) != {"date"} or not isinstance(payload.get("date"), str):
                raise ValueError("Calendar day payload is invalid")
            return _project_identity_presentation(
                _calendar_to_response(self.calendar_service.day(payload["date"])), self_note_id
            )
        raise ValueError("Calendar operation is unsupported")

    def insights(
        self,
        operation: str,
        payload: dict[str, Any],
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
    ) -> dict[str, Any]:
        """Run actor-owned Insights recipes over the current workspace index."""
        actor_id = self._resolve_actor(authenticated_actor, external_principal)
        if self.insights_service is None:
            raise InsightsProviderUnavailable("Insights service is unavailable")
        return self.insights_service.handle(operation, payload, resolved_actor=actor_id)

    def execute(
        self,
        user_request: str,
        request_id: str | None = None,
        conversation_id: str | None = None,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
        *,
        resume_plan: RequestPlan | None = None,
        clarification_choice: ClarificationChoice | None = None,
        original_request: str | None = None,
    ) -> ApplicationResult:
        """Execute one request and refresh derived indexes after affected mutations.

        Args:
            user_request: Raw request accepted by the Core application boundary.
            request_id: Optional identity supplied by the delivery boundary and reused by retries.

        Returns:
            The typed Core ApplicationResult after any required derived-index refresh.
        """
        if authenticated_actor is not None and external_principal is not None:
            raise ValueError("authenticated actor and external principal are mutually exclusive")
        if external_principal is not None:
            if self.identity_mapping_repository is None:
                raise ValueError("external principal mapping is unavailable")
            authenticated_actor = self.identity_mapping_repository.resolve_existing(
                external_principal
            )
            authenticated_actor = AuthenticatedActorContext(authenticated_actor.stable_user_id)
        if conversation_id is not None and self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        if conversation_id is not None:
            resolved_actor = (
                authenticated_actor.stable_user_id
                if authenticated_actor is not None
                else "odyssey-runtime"
            )
            request_id = request_id or allocate_request_id()
            with self._conversation_lock:
                self._conversation_store(resolved_actor, conversation_id).append_turn(
                    request_id=request_id,
                    role="user",
                    text=user_request,
                    created_at=_current_time()["timestamp"],
                )
        started = self.monotonic()
        core_started = self.monotonic()
        if resume_plan is not None:
            if original_request is None or clarification_choice is None:
                raise ValueError("clarification continuation is incomplete")
            result = self.core_execute(
                original_request,
                request_id,
                authenticated_actor,
                conversation_id,
                resume_plan,
                clarification_choice,
            )
        elif conversation_id is None:
            if authenticated_actor is None:
                result = self.core_execute(user_request, request_id)
            else:
                result = self.core_execute(user_request, request_id, authenticated_actor)
        elif authenticated_actor is None:
            result = self.core_execute(user_request, request_id, None, conversation_id)
        else:
            result = self.core_execute(
                user_request, request_id, authenticated_actor, conversation_id
            )
        return self._complete_execution(result, started, core_started)

    def _complete_execution(
        self, result: ApplicationResult, started: float, core_started: float
    ) -> ApplicationResult:
        """Finish Core effect and index refresh before publishing its result."""
        core_offset_ms = max(0.0, (core_started - started) * 1000)
        stages = [
            replace(
                stage,
                start_offset_ms=(
                    stage.start_offset_ms + core_offset_ms
                    if stage.start_offset_ms is not None
                    else None
                ),
            )
            for stage in result.operational.stages
        ]
        if result.affected_stable_note_ids:
            refresh_started = self.monotonic()
            try:
                if self.refresh_affected_indexes is None:
                    self.refresh_indexes()
                else:
                    self.refresh_affected_indexes(result.affected_stable_note_ids)
            except Exception as error:
                stages.append(
                    OperationalStage(
                        "index_refresh",
                        OperationalOutcome.FAILED,
                        max(0.0, (self.monotonic() - refresh_started) * 1000),
                        error_category=type(error).__name__,
                        start_offset_ms=max(0.0, (refresh_started - started) * 1000),
                    )
                )
                failed = cast(
                    ApplicationResult,
                    replace(
                        result,
                        operational=replace(
                            result.operational,
                            total_duration_ms=max(0.0, (self.monotonic() - started) * 1000),
                            stages=tuple(stages),
                        ),
                    ),
                )
                return self._attach_note_result_snapshot(failed)
            stages.append(
                OperationalStage(
                    "index_refresh",
                    OperationalOutcome.COMPLETED,
                    max(0.0, (self.monotonic() - refresh_started) * 1000),
                    start_offset_ms=max(0.0, (refresh_started - started) * 1000),
                )
            )
        result = self._attach_note_result_snapshot(result)
        return cast(
            ApplicationResult,
            replace(
                result,
                operational=replace(
                    result.operational,
                    total_duration_ms=max(0.0, (self.monotonic() - started) * 1000),
                    stages=tuple(stages),
                ),
            ),
        )

    def _attach_note_result_snapshot(self, result: ApplicationResult) -> ApplicationResult:
        """Build bounded durable membership from Core-authorized search or mutation evidence.

        Mutation membership comes directly from the Core application result and must never be
        re-searched. A note-set plan remains delegated to the Notes service so this adapter does
        not recreate filtering or ranking at the request, workflow, or browser boundary.
        """
        if result.affected_stable_note_ids:
            try:
                affected = set(result.affected_stable_note_ids)
                effects_by_id: dict[str, dict[str, object]] = {}
                for action in result.action_results:
                    for unit in action.unit_results:
                        if (
                            unit.status.value != "succeeded"
                            or not unit.materially_affected
                            or unit.stable_note_id not in affected
                            or not unit.persisted_note_name
                            or not unit.persisted_note_type
                        ):
                            continue
                        note_id = cast(str, unit.stable_note_id)
                        prior = effects_by_id.get(note_id)
                        facts = list(
                            dict.fromkeys(
                                [
                                    *(prior.get("facts", []) if prior else []),
                                    *unit.persisted_facts,
                                ]
                            )
                        )
                        fact_occurrences = list(prior.get("fact_occurrences", []) if prior else [])
                        known_locators = {row.get("locator") for row in fact_occurrences}
                        fact_occurrences.extend(
                            {"locator": locator, "text": text}
                            for locator, text in zip(
                                unit.persisted_fact_locators, unit.persisted_facts, strict=True
                            )
                            if locator not in known_locators
                        )
                        effects_by_id[note_id] = {
                            "note_id": note_id,
                            "name": unit.persisted_note_name,
                            "type": unit.persisted_note_type,
                            "facts": facts,
                            "fact_occurrences": fact_occurrences,
                        }
                note_effects = tuple(
                    effects_by_id[note_id]
                    for note_id in result.affected_stable_note_ids
                    if note_id in effects_by_id
                )
                effect_ids = {effect["note_id"] for effect in note_effects}
                snapshot = affected_notes_snapshot(
                    result.affected_stable_note_ids,
                    _current_time()["timestamp"],
                    note_effects if effect_ids == affected else None,
                )
            except ValueError:
                return result
            return replace(result, note_result_snapshot=snapshot.to_payload())
        if (
            result.presentation_intent == "answer"
            or result.note_set_selection is None
            or self.notes_service is None
            or self.notes_embedder is None
        ):
            return result
        selection = result.note_set_selection
        try:
            page = self._note_set_page(selection)
            snapshot = NoteResultSnapshot(
                query=selection.query,
                filters=tuple(
                    {"field": item.field, "op": item.op, "value": item.value}
                    for item in [*selection.filters, *self._type_filter(selection)]
                ),
                sort=page.sort,
                ranking_version=page.ranking_version,
                executed_at=page.as_of,
                note_ids=tuple(item.id for item in page.items),
                total=page.total,
                truncated=page.total > len(page.items),
            )
        except (NotesQueryError, ValueError):
            # A malformed or stale derived projection must never become result-set authority.
            # The normal Core action evidence remains available, but no affordance is emitted.
            return result
        return replace(result, note_result_snapshot=snapshot.to_payload())

    def _note_set_page(self, selection: SelectionCriteria) -> NotePage:
        """Return up to the snapshot bound using the single canonical Notes query service."""
        assert self.notes_service is not None
        filters = [*selection.filters, *self._type_filter(selection)]
        first = self.notes_service.query(
            mode="intelligent",
            query=selection.query,
            filters=filters,
            sort="relevance",
            page_size=40,
            embedder=cast(object, self.notes_embedder),
        )
        if first.total <= len(first.items) or first.next_cursor is None:
            return first
        second = self.notes_service.query(
            mode="intelligent",
            query=selection.query,
            filters=filters,
            sort="relevance",
            page_size=24,
            cursor=first.next_cursor,
            embedder=cast(object, self.notes_embedder),
        )
        return replace(first, items=first.items + second.items, next_cursor=second.next_cursor)

    @staticmethod
    def _type_filter(selection: SelectionCriteria) -> tuple[ContextFilter, ...]:
        """Project the planner's canonical type criterion into the shared filter contract."""
        if selection.type is None:
            return ()
        return (ContextFilter("type", "eq", selection.type),)

    def create_conversation(
        self,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
        conversation_id: str | None = None,
    ) -> dict[str, object]:
        """Create one durable conversation for the trusted actor at this boundary."""
        actor = self._resolve_actor(authenticated_actor, external_principal)
        if self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        with self._conversation_lock:
            return LocalConversationStore.create_conversation(
                self.conversation_root_resolver.resolve(actor),
                now=_current_time()["timestamp"],
                conversation_id=conversation_id,
            )

    def main_conversation(
        self,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
        *,
        conversation_id: str = MAIN_CONVERSATION_ID,
        limit: int | None = None,
        before: str | None = None,
    ) -> dict[str, object]:
        """Return one durable actor-owned conversation page."""
        actor = self._resolve_actor(authenticated_actor, external_principal)
        with self._conversation_lock:
            store = self._conversation_store(actor, conversation_id)
            store.load_or_create_main(now=_current_time()["timestamp"])
            page = store.load_main_page(limit=40 if limit is None else limit, before=before)
            self._attach_missing_delivery_results(actor, conversation_id, store, page)
        return _project_identity_presentation(
            page,
            self._bound_self_note_id(
                actor, authenticated_actor is not None or external_principal is not None
            ),
        )

    def list_conversations_with_welcome(
        self,
        language: str,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
        *,
        allow_existing_account: bool = False,
    ) -> dict[str, object]:
        """Initialize an empty actor's welcome or resume an interrupted one."""
        from .athena_welcome import (
            ATHENA_WELCOME_ID,
            ATHENA_WELCOME_LEGACY_MESSAGES,
            ATHENA_WELCOME_MESSAGES,
        )

        if not isinstance(language, str) or language not in ATHENA_WELCOME_MESSAGES:
            raise ValueError("welcome language is invalid")
        if allow_existing_account and authenticated_actor is None:
            raise ValueError("existing-account welcome requires a trusted DEV actor")
        actor = self._resolve_actor(authenticated_actor, external_principal)
        if self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        with self._conversation_lock:
            state_root = self.conversation_root_resolver.resolve(actor)
            had_existing_history = any(
                item["conversation_id"] != MAIN_CONVERSATION_ID
                or item["turn_count"] != 0
                or item["archived"]
                for item in LocalConversationStore.list_conversations(
                    state_root, workspace=self.queue_workspace, include_archived=True
                )
            )
            opened = LocalConversationStore.ensure_welcome(
                state_root,
                conversation_id=ATHENA_WELCOME_ID,
                language=language,
                messages=ATHENA_WELCOME_MESSAGES,
                now=_current_time()["timestamp"],
                workspace=self.queue_workspace,
                allow_existing_history=allow_existing_account,
                previous_messages=ATHENA_WELCOME_LEGACY_MESSAGES,
            )
            return {
                "conversations": self.list_conversations(authenticated_actor, external_principal),
                "open_welcome": opened and not (allow_existing_account and had_existing_history),
            }

    def list_conversations(
        self,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
        *,
        include_archived: bool = False,
    ) -> list[dict[str, object]]:
        """List bounded durable conversations owned by the trusted actor."""
        actor = self._resolve_actor(authenticated_actor, external_principal)
        if self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        with self._conversation_lock:
            state_root = self.conversation_root_resolver.resolve(actor)
            conversations = LocalConversationStore.list_conversations(
                state_root, workspace=self.queue_workspace, include_archived=include_archived
            )
            for item in conversations:
                pending = item.pop("_pending_request", None)
                if not isinstance(pending, Mapping) or self.operation_queue is None:
                    continue
                request_id = pending.get("request_id")
                message = pending.get("message")
                if not isinstance(request_id, str) or not isinstance(message, str):
                    continue
                queue_id = hashlib.sha256(
                    json.dumps([actor, request_id], ensure_ascii=False).encode()
                ).hexdigest()
                try:
                    queued = self.operation_queue.status(self.queue_workspace, queue_id)
                except OperationQueueError:
                    continue
                status = {
                    "received": "queued",
                    "preparing": "preparing",
                    "prepared": "prepared",
                    "executing": "executing",
                    "completed": "completed",
                    "clarification": "needs_attention",
                    "error": "failed",
                }.get(str(queued.get("status")))
                if status is None:
                    continue
                item["status"] = status
                if status in {"completed", "needs_attention", "failed"}:
                    delivery_store = LocalDeliveryResultStore(state_root / "delivery-results")
                    try:
                        result = delivery_store.load(
                            request_id,
                            delivery_store.fingerprint(message, str(item["conversation_id"])),
                        )
                    except (DeliveryResultError, OSError):
                        result = None
                    if result is not None:
                        item["summary"] = str(result.get("message") or "")[:240]
                        item["note_result_snapshot"] = result.get("note_result_snapshot")
            return _project_identity_presentation(
                conversations,
                self._bound_self_note_id(
                    actor, authenticated_actor is not None or external_principal is not None
                ),
            )

    def interface_language(
        self,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
        *,
        language: str | None = None,
    ) -> dict[str, str | None]:
        """Read or set the actor-scoped presentation language in conversation state."""
        actor = self._resolve_actor(authenticated_actor, external_principal)
        if self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        with self._conversation_lock:
            state_root = self.conversation_root_resolver.resolve(actor)
            if language is None:
                return {"language": LocalConversationStore.load_interface_language(state_root)}
            return LocalConversationStore.save_interface_language(state_root, language)

    def archive_conversation(
        self,
        conversation_id: str,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
    ) -> dict[str, object]:
        """Hide a settled actor-owned thread from the feed without touching its transcript."""
        actor = self._resolve_actor(authenticated_actor, external_principal)
        if self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        with self._conversation_lock:
            state_root = self.conversation_root_resolver.resolve(actor)
            summaries = LocalConversationStore.list_conversations(
                state_root, workspace=self.queue_workspace
            )
            selected = next(
                (item for item in summaries if item["conversation_id"] == conversation_id), None
            )
            if selected is None:
                # Preserve idempotency for an already archived thread.
                return LocalConversationStore.archive_conversation(
                    state_root,
                    conversation_id,
                    now=_current_time()["timestamp"],
                    workspace=self.queue_workspace,
                )
            pending = selected.get("_pending_request")
            if isinstance(pending, Mapping):
                if self.operation_queue is None:
                    raise ConversationActiveError("conversation request status is unavailable")
                request_id = pending.get("request_id")
                if not isinstance(request_id, str):
                    raise ConversationActiveError("conversation request status is unavailable")
                queue_id = hashlib.sha256(
                    json.dumps([actor, request_id], ensure_ascii=False).encode()
                ).hexdigest()
                try:
                    queued = self.operation_queue.status(self.queue_workspace, queue_id)
                except OperationQueueError as error:
                    raise ConversationActiveError(
                        "conversation request status is unavailable"
                    ) from error
                if str(queued.get("status")) in {"received", "preparing", "prepared", "executing"}:
                    raise ConversationActiveError("conversation request is still active")
            return LocalConversationStore.archive_conversation(
                state_root,
                conversation_id,
                now=_current_time()["timestamp"],
                workspace=self.queue_workspace,
            )

    def restore_conversation(
        self,
        conversation_id: str,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
    ) -> dict[str, object]:
        """Restore an actor-owned archived thread while preserving its transcript."""
        actor = self._resolve_actor(authenticated_actor, external_principal)
        if self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        with self._conversation_lock:
            state_root = self.conversation_root_resolver.resolve(actor)
            return LocalConversationStore.restore_conversation(
                state_root, conversation_id, workspace=self.queue_workspace
            )

    def load_conversation(
        self,
        conversation_id: str,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
        *,
        limit: int = 40,
        before: str | None = None,
        request_id: str | None = None,
    ) -> dict[str, object]:
        """Load one actor-owned durable conversation for browser resume."""
        actor = self._resolve_actor(authenticated_actor, external_principal)
        with self._conversation_lock:
            store = self._conversation_store(actor, conversation_id)
            page = store.load_main_page(limit=limit, before=before)
            if request_id is not None and (
                not isinstance(request_id, str)
                or not request_id
                or not any(
                    turn["role"] == "user" and turn["request_id"] == request_id
                    for turn in page["turns"]
                )
            ):
                raise ValueError("conversation request ID is unavailable")
            self._attach_missing_delivery_results(
                actor,
                conversation_id,
                store,
                page,
                requested_ids={request_id} if request_id is not None else None,
            )
        return _project_identity_presentation(
            page,
            self._bound_self_note_id(
                actor, authenticated_actor is not None or external_principal is not None
            ),
        )

    def _attach_missing_delivery_results(
        self,
        actor: str,
        conversation_id: str,
        store: LocalConversationStore,
        page: dict[str, Any],
        *,
        requested_ids: set[str] | None = None,
    ) -> None:
        """Recover undelivered results from actor-scoped receipts without executing a request."""
        if self.conversation_root_resolver is None:
            return
        requested = requested_ids or set()
        delivery_store = LocalDeliveryResultStore(
            self.conversation_root_resolver.resolve(actor) / "delivery-results"
        )
        answered = {turn["request_id"] for turn in page["turns"] if turn["role"] == "assistant"}
        for turn in page["turns"]:
            request_id = turn["request_id"]
            if turn["role"] != "user" or (request_id in answered and request_id not in requested):
                continue
            if store.has_committed_assistant_turn(request_id) and request_id not in requested:
                continue
            try:
                result = delivery_store.load(
                    request_id, delivery_store.fingerprint(turn["text"], conversation_id)
                )
            except (DeliveryResultError, OSError):
                continue
            if result is not None:
                # The authenticated workflow uses the same bounded product projection as live delivery.
                turn["delivery_result"] = result

    def append_conversation_turn(
        self,
        conversation_id: str,
        request_id: str,
        role: str,
        text: str,
        status: str | None = None,
        request_detail: dict[str, object] | None = None,
        note_result_snapshot: dict[str, object] | None = None,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
        speaker_id: str | None = None,
        feedback_report: str | None = None,
        presentations: list[dict[str, Any]] | None = None,
    ) -> dict[str, object]:
        """Persist one visible turn idempotently for the trusted actor."""
        actor = self._resolve_actor(authenticated_actor, external_principal)
        with self._conversation_lock:
            return self._conversation_store(actor, conversation_id).append_turn(
                request_id=request_id,
                role=role,
                text=text,
                created_at=_current_time()["timestamp"],
                status=status,
                request_detail=request_detail,
                note_result_snapshot=note_result_snapshot,
                speaker_id=speaker_id,
                feedback_report=feedback_report,
                presentations=presentations,
            )

    def update_conversation_feedback(
        self,
        conversation_id: str,
        request_id: str,
        report: str,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
        unit_id: str | None = None,
    ) -> dict[str, object]:
        """Persist a user's edit to an existing actor-owned feedback draft."""
        actor = self._resolve_actor(authenticated_actor, external_principal)
        with self._conversation_lock:
            return self._conversation_store(actor, conversation_id).update_feedback_report(
                request_id, report, updated_at=_current_time()["timestamp"], unit_id=unit_id
            )

    def recent_conversation_context(
        self,
        conversation_id: str,
        request_id: str | None = None,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
    ) -> list[dict[str, str]]:
        """Return the bounded recent main-conversation window for one planner pass."""
        actor = self._resolve_actor(authenticated_actor, external_principal)
        with self._conversation_lock:
            return self._conversation_store(actor, conversation_id).recent_context(
                exclude_request_id=request_id
            )

    def _conversation_store(
        self, actor: str, conversation_id: str = MAIN_CONVERSATION_ID
    ) -> LocalConversationStore:
        """Resolve a trusted actor before constructing its root-bound local store."""
        if self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        return LocalConversationStore(
            self.conversation_root_resolver.resolve(actor), conversation_id
        )

    def _resolve_actor(
        self,
        authenticated_actor: AuthenticatedActorContext | None,
        external_principal: ExternalPrincipal | None,
    ) -> str:
        if authenticated_actor is not None and external_principal is not None:
            raise ValueError("authenticated actor and external principal are mutually exclusive")
        if external_principal is not None:
            if self.identity_mapping_repository is None:
                raise ValueError("external principal mapping is unavailable")
            authenticated_actor = self.identity_mapping_repository.resolve_existing(
                external_principal
            )
        return (
            authenticated_actor.stable_user_id
            if authenticated_actor is not None
            else "odyssey-runtime"
        )

    def _bound_self_note_id(self, actor_id: str, authenticated: bool) -> str | None:
        """Return the active workspace's SELF target only for a trusted authenticated actor."""
        if not authenticated or self.self_binding_repository is None:
            return None
        try:
            return self.self_binding_repository.resolve(actor_id).person_note_id
        except (SelfBindingError, OSError, ValueError):
            return None

    def project_identity_presentation(
        self,
        payload: dict[str, Any],
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
    ) -> dict[str, Any]:
        """Add transient SELF presentation from the authenticated binding, never from text."""
        actor_id = self._resolve_actor(authenticated_actor, external_principal)
        self_note_id = self._bound_self_note_id(
            actor_id, authenticated_actor is not None or external_principal is not None
        )
        return _project_identity_presentation(payload, self_note_id)

    def _publish_forge_schema(
        self, workspace: str, actor: str, draft_id: str, expected_revision: int
    ) -> None:
        """Publish an approved compatible schema under the existing physical-writer lock."""
        if (
            self.forge_repository is None
            or self.canonical_schema is None
            or self.canonical_schema_path is None
            or self.publish_schema_indexes is None
        ):
            raise ForgeError("schema publication is unavailable")
        draft = self.forge_repository.get(workspace, actor, draft_id)
        if (
            draft["revision"] != expected_revision
            or draft["approved_revision"] != expected_revision
            or draft["approved_by"] != actor
        ):
            raise ForgeError("exact approved revision is required for publication")
        candidate = draft["document"]
        validate_publish_compatibility(self.canonical_schema, candidate)

        def fingerprint(schema: Mapping[str, Any]) -> str:
            encoded = json.dumps(
                schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")
            ).encode("utf-8")
            return hashlib.sha256(encoded).hexdigest()

        current_hash = fingerprint(self.canonical_schema)
        candidate_hash = fingerprint(candidate)
        schema_path = self.canonical_schema_path
        try:
            disk_schema = json.loads(schema_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ForgeError("active schema cannot be read safely") from error
        disk_hash = fingerprint(disk_schema)
        if disk_hash == candidate_hash:
            self.forge_repository.mark_published(workspace, actor, draft_id, expected_revision)
            return
        if draft["base_revision"] != current_hash or disk_hash != current_hash:
            raise ForgeError("active schema changed since this draft began")

        temporary_path: Path | None = None
        file_replaced = False
        old_types = self.canonical_schema["types"]
        with self._execute_lock, self._queue_condition:
            if self.operation_queue is not None and (
                self.operation_queue.has_unsettled_work(workspace)
                or self.operation_queue.index_reconciliation_required(workspace)
            ):
                raise ForgeError(
                    "the existing operation queue must settle before schema publication"
                )
            if fingerprint(json.loads(schema_path.read_text(encoding="utf-8"))) != current_hash:
                raise ForgeError("active schema changed before publication")
            try:
                with tempfile.NamedTemporaryFile(
                    mode="w",
                    encoding="utf-8",
                    dir=schema_path.parent,
                    prefix=f".{schema_path.name}.",
                    suffix=".tmp",
                    delete=False,
                ) as staged:
                    json.dump(candidate, staged, ensure_ascii=False, indent=2)
                    staged.write("\n")
                    staged.flush()
                    os.fsync(staged.fileno())
                    temporary_path = Path(staged.name)
                # The candidate index definitions are installed before exposing new filters.
                self.publish_schema_indexes(candidate)
                os.replace(temporary_path, schema_path)
                temporary_path = None
                file_replaced = True
                # Preserve the shared dict object held by Notes, Calendar and Core services.
                self.canonical_schema["types"] = candidate["types"]
                self.forge_repository.mark_published(workspace, actor, draft_id, expected_revision)
            except Exception as error:
                if temporary_path is not None:
                    temporary_path.unlink(missing_ok=True)
                try:
                    self.canonical_schema["types"] = old_types
                    if file_replaced:
                        with tempfile.NamedTemporaryFile(
                            mode="w",
                            encoding="utf-8",
                            dir=schema_path.parent,
                            prefix=f".{schema_path.name}.",
                            suffix=".rollback.tmp",
                            delete=False,
                        ) as rollback_file:
                            json.dump(disk_schema, rollback_file, ensure_ascii=False, indent=2)
                            rollback_file.write("\n")
                            rollback_file.flush()
                            os.fsync(rollback_file.fileno())
                            rollback_path = Path(rollback_file.name)
                        os.replace(rollback_path, schema_path)
                    self.publish_schema_indexes(self.canonical_schema)
                except Exception as rollback_error:
                    self._queue_failure = "Schema/index rollback failed; runtime restart required"
                    raise ForgeError("schema publication rollback failed") from rollback_error
                if isinstance(error, ForgeError):
                    raise
                raise ForgeError("schema publication failed; active schema was restored") from error


def build_runtime_from_environment() -> RuntimeComposition:
    """Build the production Core composition from environment-owned configuration.

    Returns:
        A persistent-process composition that reuses the local embedder and derived indexes for
        every request while refreshing time-sensitive planner context per call.

    Raises:
        ValueError: If required runtime configuration is invalid.
        OSError: If configured directories or files are unavailable.
    """
    project_root = Path(__file__).resolve().parents[1]
    synthetic_write = os.environ.get("ODYSSEY_SYNTHETIC_WRITE_PIPELINE") == "1"
    write_pipeline = os.environ.get("ODYSSEY_WRITE_PIPELINE", "legacy").strip().lower()
    if write_pipeline not in {"legacy", "sequential"}:
        raise ValueError("ODYSSEY_WRITE_PIPELINE must be 'legacy' or 'sequential'")
    if synthetic_write and write_pipeline != "legacy":
        raise ValueError("synthetic and product write pipeline modes are mutually exclusive")
    sequential_write = synthetic_write or write_pipeline == "sequential"
    if write_pipeline == "sequential" and os.environ.get("ODYSSEY_WRITE_MODEL") != "gpt-6-luna":
        raise ValueError("sequential DEV write pipeline requires the frozen gpt-6-luna model")
    vault_root = _path_env("ODYSSEY_VAULT_ROOT", "/data/odyssey/vault")
    runtime_root = _path_env("ODYSSEY_RUNTIME_ROOT", "/data/odyssey/runtime")
    pending_root = _path_env("ODYSSEY_PENDING_ROOT", "/data/odyssey/state/pending")
    state_root = _path_env("ODYSSEY_STATE_ROOT", str(pending_root.parent))
    pending_root.mkdir(parents=True, exist_ok=True)
    schema_template_path = _path_env(
        "ODYSSEY_SCHEMA_PATH", str(project_root / "config/note-schema.json")
    )
    embedding_cache = _path_env(
        "ODYSSEY_EMBEDDING_CACHE",
        "/data/odyssey/runtime/phase11a-benchmark/embedding-cache",
    )
    # ODYSSEY_SCHEMA_PATH is a bootstrap template, never the active publication target.
    schema, schema_path, queue_workspace = _load_workspace_schema(
        schema_template_path, state_root, vault_root, source_root=project_root
    )
    forge_repository = ForgeDraftRepository(state_root / "forge-drafts.sqlite3")
    from .forge import HefestoDesigner

    hefesto_designer = HefestoDesigner()

    repository = VaultRepository(vault_root)
    embedder = FastEmbedTextEmbedder(cache_dir=embedding_cache, local_files_only=True)
    context_index = ContextIndex(runtime_root / "context.sqlite3")
    semantic_index = SemanticEntityIndex(runtime_root / "semantic.sqlite3")
    contextual_reasoner = _build_contextual_reasoner()
    writer = OpenAILunaWriter()
    fact_selector = OpenAILunaFactSelector()
    semantic_set_selector = OpenAILunaSemanticSetSelector()
    pending_recorder = PendingWorkRepository(pending_root)
    conversation_root_resolver = ConversationRootResolver(state_root)
    self_binding_repository = (
        SelfBindingRepository(state_root, repository, schema)
        if isinstance(repository, _VAULT_REPOSITORY_TYPE)
        else None
    )
    athena_guide_stage: Any | None = None

    def public_athena_guide(
        request: str,
        conversation_context: Sequence[Mapping[str, str]],
        authorized_read_context: Sequence[Mapping[str, Any]] = (),
        interface_language: str = "en",
    ) -> Mapping[str, Any]:
        nonlocal athena_guide_stage
        if athena_guide_stage is None:
            from .write_stages import PublicAthenaGuide

            athena_guide_stage = PublicAthenaGuide(schema)
        return athena_guide_stage.respond(
            request, conversation_context, authorized_read_context, interface_language
        )

    def selected_interface_language(
        authenticated_actor: AuthenticatedActorContext | None,
    ) -> str | None:
        """Use the authenticated actor's persisted UI preference for user-facing AI text."""
        if authenticated_actor is None:
            return None
        return LocalConversationStore.load_interface_language(
            conversation_root_resolver.resolve(authenticated_actor.stable_user_id)
        )

    identity_mapping_repository = IdentityMappingRepository(state_root)
    history_recorder = GitHistoryRecorder(vault_root)
    actor = os.environ.get("ODYSSEY_ACTOR", "odyssey-runtime")
    context_limit = _positive_int_env("ODYSSEY_CONTEXT_LIMIT", 10)
    managed_resource_reader: Callable[[str, str], ContextPackage] | None = None

    def sequential_planner(
        user_request,
        request_id,
        authenticated_actor,
        conversation_id,
        clock,
        prepared_execution=None,
    ):
        from .write_stages import GuardedWriteStageAdapters

        adapters = GuardedWriteStageAdapters(
            schema=schema,
            repository=repository,
            semantic_index=semantic_index,
            embedder=embedder,
            actor=authenticated_actor,
            self_binding_repository=self_binding_repository,
            context_limit=context_limit,
            context_index=context_index,
            interface_language=selected_interface_language(authenticated_actor),
            persist_diagnostic_trace=(
                lambda trace: (
                    LocalDeliveryResultStore(
                        conversation_root_resolver.resolve(
                            authenticated_actor.stable_user_id
                            if authenticated_actor is not None
                            else actor
                        )
                        / "delivery-results"
                    ).save_incremental_diagnostic_trace(
                        request_id,
                        LocalDeliveryResultStore.fingerprint(
                            user_request, conversation_id or MAIN_CONVERSATION_ID
                        ),
                        {"adapter": dict(trace)},
                    )
                    if request_id is not None and deep_write_trace_enabled()
                    else None
                )
            ),
        )
        planner = SequentialWritePlanner(
            adapters,
            schema=schema,
            reference_time={**clock, "timestamp": clock["timestamp"]},
            prepared_execution=prepared_execution,
        )
        if write_pipeline == "sequential":
            planner.model = os.environ["ODYSSEY_WRITE_MODEL"]
        return planner

    def prepare_queued(
        receipt: Mapping[str, Any],
    ) -> tuple[Mapping[str, Any] | None, Mapping[str, Any]]:
        authenticated_actor = (
            AuthenticatedActorContext(receipt["actor"]) if receipt["authenticated"] else None
        )
        started = perf_counter()
        planner = sequential_planner(
            receipt["message"],
            receipt["request_id"],
            authenticated_actor,
            receipt["conversation_id"],
            receipt["clock"],
        )
        error_category = None
        try:
            prepared = planner.prepare_request(receipt["message"], receipt["conversation_context"])
        except Exception as error:
            prepared = None
            error_category = type(error).__name__
        elapsed = (perf_counter() - started) * 1000
        evidence = operational_to_response(
            OperationalEvidence(
                elapsed,
                (
                    OperationalStage(
                        "planner.preparation",
                        OperationalOutcome.COMPLETED
                        if prepared is not None
                        else OperationalOutcome.FAILED,
                        elapsed,
                        error_category=error_category,
                        provider_calls=planner.last_provider_calls,
                        substeps=planner.last_spans,
                        start_offset_ms=0.0,
                    ),
                ),
            ),
            receipt["request_id"],
        )
        if planner.last_diagnostic_trace is not None:
            try:
                trace_store = LocalDeliveryResultStore(
                    conversation_root_resolver.resolve(receipt["actor"]) / "delivery-results"
                )
                trace_store.save_incremental_diagnostic_trace(
                    receipt["request_id"],
                    trace_store.fingerprint(
                        receipt["message"], receipt["conversation_id"] or MAIN_CONVERSATION_ID
                    ),
                    planner.last_diagnostic_trace,
                )
            except Exception:
                pass  # the existing diagnostic store is best-effort
        return prepared, evidence

    def core_execute(
        user_request: str,
        request_id: str | None = None,
        authenticated_actor: AuthenticatedActorContext | None = None,
        conversation_id: str | None = None,
        resume_plan: RequestPlan | None = None,
        clarification_choice: ClarificationChoice | None = None,
        *,
        prepared_execution: tuple[Mapping[str, Any], int]
        | tuple[Mapping[str, Any], int, Mapping[str, Any]]
        | tuple[Mapping[str, Any], int, Mapping[str, Any], Sequence[Mapping[str, Any]]]
        | tuple[
            Mapping[str, Any],
            int,
            Mapping[str, Any],
            Sequence[Mapping[str, Any]],
            Mapping[int, str],
        ]
        | None = None,
        before_effect: Callable[[], bool] | None = None,
    ) -> ApplicationResult:
        """Execute one request with fresh Luna-first planning and persistence clock context."""
        clock = _current_time()
        planner_context = {key: clock[key] for key in ("date", "time", "timezone")}
        if resume_plan is not None:
            planner = _FixedRequestPlanner(resume_plan)
        elif sequential_write:
            planner = sequential_planner(
                user_request,
                request_id,
                authenticated_actor,
                conversation_id,
                clock,
                prepared_execution,
            )
        else:
            planner = OpenAIRequestPlanner.from_environment(schema, planner_context)
        request_id_factory = (lambda: request_id) if request_id is not None else allocate_request_id
        if authenticated_actor is not None and not isinstance(
            authenticated_actor, AuthenticatedActorContext
        ):
            raise ValueError("authenticated actor context is invalid")
        persistence_actor = _persistence_actor(actor, authenticated_actor)
        conversation_context = (
            LocalConversationStore(
                conversation_root_resolver.resolve(
                    authenticated_actor.stable_user_id if authenticated_actor is not None else actor
                ),
                conversation_id or MAIN_CONVERSATION_ID,
            ).recent_context(exclude_request_id=request_id)
            if conversation_id is not None and request_id is not None
            else ()
        )
        review_adapter = getattr(getattr(planner, "adapters", None), "apolo_review_write", None)

        def review_write(action, proposed_changes):
            if not callable(review_adapter):
                raise RuntimeError("Apolo WRITE review adapter is unavailable")
            scope = planner.write_review_scope(action)
            return planner._invoke(
                "apolo_write_review",
                lambda: review_adapter(
                    message=user_request,
                    proposed_changes=proposed_changes,
                    review_scope=scope,
                ),
            )

        def replan_reviewed_write(action, feedback):
            if (
                not sequential_write
                or prepared_execution is None
                or len(prepared_execution) < 2
                or not isinstance(prepared_execution[0], Mapping)
                or type(prepared_execution[1]) is not int
            ):
                return None
            original_scope = planner.write_review_scope(action)
            if not isinstance(original_scope, Mapping):
                return None
            planner.review_feedback = feedback
            repaired_plan = planner.plan_prepared_unit(prepared_execution[0], prepared_execution[1])
            if not isinstance(repaired_plan, RequestPlan) or len(repaired_plan.actions) != 1:
                return None
            repaired_action = repaired_plan.actions[0]
            repaired_scope = (
                planner.write_review_scope(repaired_action)
                if isinstance(repaired_action, WriteAction)
                else None
            )
            if (
                not isinstance(repaired_action, WriteAction)
                or not isinstance(repaired_scope, Mapping)
                or repaired_scope.get("unit_index") != original_scope.get("unit_index")
                or repaired_scope.get("unit") != original_scope.get("unit")
            ):
                return None
            return repaired_action

        result = execute_request(
            user_request,
            planner=planner,
            repository=repository,
            schema=schema,
            context_index=context_index,
            semantic_index=semantic_index,
            embedder=embedder,
            contextual_reasoner=contextual_reasoner,
            actor=persistence_actor,
            now=clock["timestamp"],
            context_limit=context_limit,
            writer=writer,
            fact_selector=fact_selector,
            semantic_set_selector=semantic_set_selector,
            pending_recorder=pending_recorder,
            history_recorder=history_recorder,
            request_id_factory=request_id_factory,
            authenticated_actor=authenticated_actor,
            self_binding_repository=self_binding_repository,
            conversation_context=conversation_context,
            clarification_choice=clarification_choice,
            managed_resource_reader=managed_resource_reader,
            before_effect=before_effect,
            write_review=review_write if callable(review_adapter) and resume_plan is None else None,
            write_replan=(
                replan_reviewed_write
                if callable(review_adapter)
                and resume_plan is None
                and prepared_execution is not None
                else None
            ),
        )
        guide_action = next(
            (action for action in result.action_results if action.kind == "guide"), None
        )
        if guide_action is not None:
            guide_started = perf_counter()
            try:
                guide_context = (
                    prepared_execution[0].get("conversation_context", conversation_context)
                    if prepared_execution is not None
                    else conversation_context
                )
                # Atenea may use only knowledge already returned by a successful ordinary READ
                # in this same request. This does not perform retrieval or expose WRITE effects.
                authorized_read_context = []
                if prepared_execution is not None and len(prepared_execution) >= 3:
                    # Durable dependency results are scoped by OperationQueue to this request
                    # and workspace; the queue consumer derives actor from the authenticated
                    # receipt. Only serialized, completed READ retrievals are eligible here.
                    for dependency in prepared_execution[2].values():
                        authorized_read_context.extend(
                            _authorized_read_context_from_result(dependency)
                        )
                for action in result.action_results:
                    if (
                        action.kind != "retrieve"
                        or action.status.value != "completed"
                        or action.retrieval is None
                    ):
                        continue
                    authorized_read_context.extend(
                        _authorized_read_context_from_retrieval(action.retrieval)
                    )
                guide_output = public_athena_guide(
                    guide_action.delegated_request or user_request,
                    guide_context,
                    authorized_read_context,
                    selected_interface_language(authenticated_actor),
                )
                guide_message = guide_output.get("message")
                if not isinstance(guide_message, str) or not guide_message.strip():
                    raise ValueError("guide response has no user-facing message")
                forge_proposal = (
                    _validated_forge_proposal(guide_output.get("forge_proposal"), schema)
                    if isinstance(guide_output.get("forge_proposal"), Mapping)
                    else None
                )
                updated_actions = tuple(
                    replace(
                        action,
                        status=(
                            type(action.status).COMPLETED
                            if action is guide_action
                            else action.status
                        ),
                        reason=None if action is guide_action else action.reason,
                        apolo=(
                            {
                                "answer": guide_message.strip(),
                                "explanation": guide_output.get("explanation", ""),
                                "source": "athena_guide",
                                **(
                                    {"visualization_demos": guide_output["visualization_demos"]}
                                    if guide_output.get("visualization_demos")
                                    else {}
                                ),
                                **(
                                    {"forge_proposal": forge_proposal}
                                    if forge_proposal is not None
                                    else {}
                                ),
                            }
                            if action is guide_action
                            else action.apolo
                        ),
                    )
                    for action in result.action_results
                )
                completed = all(action.status.value == "completed" for action in updated_actions)
                response_message = guide_message.strip()
                # Preserve an independently requested READ result alongside the guidance.
                read_content = []
                for action in updated_actions:
                    if action.kind == "guide":
                        continue
                    if action.apolo and action.apolo.get("answer"):
                        read_content.append(action.apolo["answer"])
                        continue
                    if action.retrieval is None:
                        continue
                    read_content.extend(
                        "\n".join(value for value in (item.primary_name, item.content) if value)
                        for item in action.retrieval.items
                    )
                    read_content.extend(item.content for item in action.retrieval.related_items)
                if read_content:
                    response_message += "\n\n" + "\n\n".join(read_content)
                guide_duration = max(0.0, (perf_counter() - guide_started) * 1000)
                guide_call = ProviderCallEvidence(
                    "athena_guide",
                    OperationalOutcome.COMPLETED,
                    duration_ms=guide_duration,
                    model=getattr(athena_guide_stage, "MODEL", "gpt-6-luna"),
                    reasoning_effort="low",
                    usage=normalize_provider_usage(athena_guide_stage.last_usage),
                    attempt_count=1,
                )
                guide_stage = OperationalStage(
                    "athena_guide",
                    OperationalOutcome.COMPLETED,
                    duration_ms=guide_duration,
                    model=getattr(athena_guide_stage, "MODEL", "gpt-6-luna"),
                    reasoning_effort="low",
                    usage=guide_call.usage,
                    provider_calls=(guide_call,),
                )
                result = replace(
                    result,
                    status=(ApplicationStatus.COMPLETED if completed else result.status),
                    action_results=updated_actions,
                    message=response_message,
                    speaker_id="athena_guide" if len(updated_actions) == 1 else None,
                    feedback_report=(
                        guide_output.get("feedback_report")
                        if isinstance(guide_output.get("feedback_report"), str)
                        and guide_output.get("feedback_report").strip()
                        else None
                    ),
                    operational=replace(
                        result.operational,
                        total_duration_ms=(result.operational.total_duration_ms or 0)
                        + guide_duration,
                        stages=(*result.operational.stages, guide_stage),
                    ),
                )
            except Exception as error:
                failed_action = replace(
                    guide_action,
                    reason="GUIDE_UNAVAILABLE",
                )
                result = replace(
                    result,
                    action_results=tuple(
                        failed_action if action is guide_action else action
                        for action in result.action_results
                    ),
                    operational=replace(
                        result.operational,
                        stages=(
                            *result.operational.stages,
                            OperationalStage(
                                "athena_guide",
                                OperationalOutcome.FAILED,
                                duration_ms=max(0.0, (perf_counter() - guide_started) * 1000),
                                model=getattr(athena_guide_stage, "MODEL", None),
                                reasoning_effort="low",
                                error_category=type(error).__name__,
                                provider_calls=(
                                    ProviderCallEvidence(
                                        "athena_guide",
                                        OperationalOutcome.FAILED,
                                        model=getattr(athena_guide_stage, "MODEL", None),
                                        reasoning_effort="low",
                                        error_category=type(error).__name__,
                                        attempt_count=1,
                                    ),
                                ),
                            ),
                        ),
                    ),
                )
        if (
            result.status is ApplicationStatus.COMPLETED
            and isinstance(planner, SequentialWritePlanner)
            and planner.last_shared_targets
        ):
            confirmed_shared_ids = []
            for group_index, (
                action_index,
                lowered_unit_index,
            ) in planner.last_shared_targets.items():
                action_result = next(
                    (row for row in result.action_results if row.action_index == action_index), None
                )
                unit_result = (
                    next(
                        (
                            row
                            for row in action_result.unit_results
                            if row.unit_index == lowered_unit_index
                            and row.status.value == "succeeded"
                        ),
                        None,
                    )
                    if action_result is not None
                    else None
                )
                if unit_result is not None and isinstance(unit_result.stable_note_id, str):
                    confirmed_shared_ids.append((group_index, unit_result.stable_note_id))
            if confirmed_shared_ids:
                result = replace(result, _shared_identity_ids=tuple(confirmed_shared_ids))
        if isinstance(planner, SequentialWritePlanner) and guide_action is None:
            result = planner.communicate_result(user_request, result)
        calls = getattr(planner, "last_provider_calls", ())
        return _replace_planner_provider_calls(
            result, calls, getattr(planner, "last_diagnostic_trace", None)
        )

    def refresh_indexes() -> None:
        """Rebuild both derived indexes from authoritative Markdown after a mutation."""
        runtime_root.mkdir(parents=True, exist_ok=True)
        context_index.rebuild(repository, schema, embedder)
        semantic_index.rebuild(repository, schema, embedder)

    def publish_schema_indexes(candidate: Mapping[str, Any]) -> None:
        """Rebuild both derived indexes from a candidate schema, then replace their files."""
        runtime_root.mkdir(parents=True, exist_ok=True)
        staging_root = Path(tempfile.mkdtemp(prefix="forge-index-", dir=runtime_root))
        staged_context = staging_root / "context.sqlite3"
        staged_semantic = staging_root / "semantic.sqlite3"
        try:
            ContextIndex(staged_context).rebuild(repository, dict(candidate), embedder)
            SemanticEntityIndex(staged_semantic).rebuild(repository, dict(candidate), embedder)
            os.replace(staged_context, context_index.path)
            os.replace(staged_semantic, semantic_index.path)
        finally:
            shutil.rmtree(staging_root, ignore_errors=True)

    def refresh_affected_indexes(note_ids: Sequence[str]) -> None:
        """Refresh both derived indexes before the next request can search."""
        try:
            context_index.refresh_notes(repository, schema, embedder, note_ids=note_ids)
            semantic_index.refresh_notes(repository, schema, embedder, note_ids=note_ids)
        except (ContextIndexError, SemanticIndexError):
            refresh_indexes()

    def intelligent_notes(
        query: str, explicit_filters: Sequence[object]
    ) -> tuple[NotePage, OperationalEvidence]:
        """Plan one explicit Notes request and accept only a single direct RetrieveAction.

        This keeps planner interpretation singular. Clarifications, writes, delegation,
        multi-branch plans, and unimplemented graph traversal do not degrade into a lossy search.
        """
        clock = _current_time()
        planner = OpenAIRequestPlanner.from_environment(
            schema, {key: clock[key] for key in ("date", "time", "timezone")}
        )
        started = perf_counter()
        planner_started = perf_counter()
        try:
            result = planner.plan(query)
        except Exception as error:
            planner_duration_ms = max(0.0, (perf_counter() - planner_started) * 1000)
            failed_stage = OperationalStage(
                "planner",
                OperationalOutcome.FAILED,
                planner_duration_ms,
                provider_calls=getattr(planner, "last_provider_calls", ()),
                start_offset_ms=max(0.0, (planner_started - started) * 1000),
                substeps=getattr(planner, "last_spans", ()),
                error_category=type(error).__name__,
            )
            raise NotesTelemetryError(
                OperationalEvidence(
                    total_duration_ms=max(0.0, (perf_counter() - started) * 1000),
                    stages=(failed_stage,),
                ),
                bad_request=isinstance(error, NotesQueryError),
            ) from error
        planner_duration_ms = max(0.0, (perf_counter() - planner_started) * 1000)
        planner_stage = OperationalStage(
            "planner",
            OperationalOutcome.COMPLETED,
            planner_duration_ms,
            provider_calls=getattr(planner, "last_provider_calls", ()),
            start_offset_ms=max(0.0, (planner_started - started) * 1000),
            substeps=getattr(planner, "last_spans", ()),
        )
        if (
            isinstance(result, PlannerClarification)
            or not isinstance(result, RequestPlan)
            or len(result.actions) != 1
            or not isinstance(result.actions[0], RetrieveAction)
            or result.actions[0].plan.link_scope is not None
        ):
            raise NotesTelemetryError(
                OperationalEvidence(
                    total_duration_ms=max(0.0, (perf_counter() - started) * 1000),
                    stages=(planner_stage,),
                ),
                bad_request=True,
            )
        action = result.actions[0]
        filters: list[object] = [*explicit_filters, *action.plan.filters]
        if action.plan.type is not None:
            filters.append(ContextFilter("type", "eq", action.plan.type))
        query_started = perf_counter()
        try:
            page = NotesQueryService(repository, schema, context_index).query(
                mode="intelligent",
                query=action.plan.query,
                filters=_unique_note_filters(filters),
                embedder=embedder,
            )
        except Exception as error:
            failed_query = OperationalStage(
                "notes.query",
                OperationalOutcome.FAILED,
                max(0.0, (perf_counter() - query_started) * 1000),
                start_offset_ms=max(0.0, (query_started - started) * 1000),
                error_category=type(error).__name__,
            )
            raise NotesTelemetryError(
                OperationalEvidence(
                    total_duration_ms=max(0.0, (perf_counter() - started) * 1000),
                    stages=(planner_stage, failed_query),
                ),
                bad_request=isinstance(error, NotesQueryError),
            ) from error
        query_stage = OperationalStage(
            "notes.query",
            OperationalOutcome.COMPLETED,
            max(0.0, (perf_counter() - query_started) * 1000),
            start_offset_ms=max(0.0, (query_started - started) * 1000),
        )
        return page, OperationalEvidence(
            total_duration_ms=max(0.0, (perf_counter() - started) * 1000),
            stages=(planner_stage, query_stage),
        )

    from .index_startup import indexes_reusable

    # queue_workspace was resolved before schema loading so state is scoped to the same vault.
    queue = OperationQueue(state_root / "operation-queue.sqlite3") if sequential_write else None
    interrupted_effect = queue is not None and queue.index_reconciliation_required(queue_workspace)
    if interrupted_effect or not indexes_reusable(
        repository, schema, embedder, context_index, semantic_index
    ):
        refresh_indexes()
        if queue is not None:
            queue.mark_indexes_reconciled(queue_workspace)

    def notes_mutation_actor(
        authenticated_actor: AuthenticatedActorContext | None,
        external_principal: ExternalPrincipal | None,
    ) -> object:
        """Apply the same trusted provenance mapping as ordinary runtime writes."""
        if external_principal is not None:
            authenticated_actor = identity_mapping_repository.resolve_existing(external_principal)
            authenticated_actor = AuthenticatedActorContext(authenticated_actor.stable_user_id)
        return _persistence_actor(actor, authenticated_actor)

    notes_service = NotesQueryService(repository, schema, context_index)
    calendar_service = CalendarQueryService(repository, schema, notes_service)

    def read_managed_resource(type_id: str, key: str) -> ContextPackage:
        """Read a schema-declared managed resource and its current explicit backlinks."""
        declared = next(
            (item for item in schema.get("types", []) if item.get("id") == type_id), None
        )
        if declared is None or declared.get("managed_by") != "calendar":
            raise ValueError("Managed retrieval resource is unavailable")
        identifier = calendar_day_id(key)
        direct: list[ContextItem] = []
        day_path = calendar_day_path(key)
        day = CalendarDayRepository(repository, schema).resolve(key)
        if day.materialized:
            note = parse_note(repository.read_text(day_path))
            validate_note(note, schema)
            if (
                note.metadata.get("id") != identifier
                or note.metadata.get("type") != type_id
                or note.metadata.get("date") != key
            ):
                raise ValueError("Managed Calendar resource identity changed")
            definition = next(item for item in schema["types"] if item.get("id") == type_id)
            property_ids = {
                field["id"] for field in definition.get("properties", []) if isinstance(field, dict)
            }
            direct.append(
                ContextItem(
                    identifier,
                    day_path,
                    str(note.metadata["name"]),
                    type_id,
                    tuple(note.metadata.get("tags", [])),
                    {
                        field_id: note.metadata[field_id]
                        for field_id in property_ids
                        if field_id in note.metadata
                    },
                    note.content,
                    1.0,
                )
            )
        backlinks = notes_service.backlinks_all(identifier).items
        related = [
            RelatedContextItem(
                f"{identifier}:{backlink.source.id}",
                identifier,
                day.date,
                "incoming",
                backlink.source.id,
                backlink.source_path,
                backlink.source.name,
                backlink.source.type,
                backlink.source_body,
                1.0,
            )
            for backlink in backlinks
        ]
        return ContextPackage(key, tuple(direct), tuple(related))

    managed_resource_reader = read_managed_resource

    def atlas_insights_reader(
        question: str, actor_id: str, reference_time: Mapping[str, str]
    ) -> tuple[Mapping[str, Any], Sequence[Mapping[str, Any]]]:
        """Invoke the existing read-only Atlas SQL path without changing its prompt or tools."""
        from .write_stages import GuardedWriteStageAdapters

        stage = GuardedWriteStageAdapters(
            schema=schema,
            repository=repository,
            semantic_index=semantic_index,
            embedder=embedder,
            actor=AuthenticatedActorContext(actor_id),
            self_binding_repository=self_binding_repository,
            context_index=context_index,
        )
        result = stage.atlas_sql(
            context_index,
            question,
            preparation={"operation": "READ", "reference_time": dict(reference_time)},
        )
        return result, tuple(stage.last_atlas_evidence)

    def atlas_reference_candidates(
        query: str, mention: str, fact: str, actor_id: str
    ) -> Sequence[str]:
        """Use the existing local Atlas READ selector for a manual picker search."""
        from .write_stages import GuardedWriteStageAdapters

        stage = GuardedWriteStageAdapters(
            schema=schema,
            repository=repository,
            semantic_index=semantic_index,
            embedder=embedder,
            actor=AuthenticatedActorContext(actor_id),
            self_binding_repository=self_binding_repository,
            context_index=context_index,
        )
        question = "\n".join(value for value in (query, mention, fact) if value.strip())
        knowledge = stage.atlas_read((), question)
        return tuple(item.id for item in knowledge.items)

    insights_service = InsightsService(
        context_index=context_index,
        root_resolver=conversation_root_resolver,
        atlas_reader=atlas_insights_reader,
        clock=_current_time,
    )
    return RuntimeComposition(
        core_execute=core_execute,
        operation_queue=queue,
        prepare_queued=prepare_queued if sequential_write else None,
        preparation_parallelism=_positive_int_env("ODYSSEY_PREPARATION_PARALLELISM", 2),
        queue_workspace=queue_workspace,
        refresh_indexes=refresh_indexes,
        refresh_affected_indexes=refresh_affected_indexes,
        identity_mapping_repository=identity_mapping_repository,
        self_binding_repository=self_binding_repository,
        conversation_root_resolver=conversation_root_resolver,
        notes_service=notes_service,
        calendar_service=calendar_service,
        insights_service=insights_service,
        notes_embedder=embedder,
        pending_recorder=pending_recorder,
        vault_repository=repository,
        canonical_schema=schema,
        forge_repository=forge_repository,
        hefesto_designer=hefesto_designer,
        canonical_schema_path=schema_path,
        publish_schema_indexes=publish_schema_indexes,
        clarification_classifier=OpenAILunaClarificationClassifier(),
        clarification_continuation_enabled=True,
        intelligent_notes_execute=intelligent_notes,
        atlas_reference_candidates=atlas_reference_candidates,
        direct_notes_mutations=DirectNoteMutationService(
            repository,
            schema,
            notes_service,
            history_recorder,
            self_binding_repository=self_binding_repository,
        ),
        notes_mutation_actor=notes_mutation_actor,
    )


def _unique_note_filters(filters: Sequence[object]) -> tuple[object, ...]:
    """Preserve one canonical filter occurrence when explicit and planner criteria agree."""
    result: list[object] = []
    seen: set[tuple[object, object, str]] = set()
    for item in filters:
        if isinstance(item, ContextFilter):
            field, op, value = item.field, item.op, item.value
        elif isinstance(item, Mapping):
            field, op, value = item.get("field"), item.get("op"), item.get("value")
        else:
            result.append(item)
            continue
        try:
            key = (field, op, json.dumps(value, sort_keys=True, separators=(",", ":")))
        except (TypeError, ValueError):
            result.append(item)
            continue
        if key not in seen:
            seen.add(key)
            result.append(item)
    return tuple(result)


def _forge_model_catalog(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Project one current draft schema without UI labels or duplicate object names."""
    return {key: value for key, value in schema.items() if key != "types"} | {
        "types": [
            {key: value for key, value in note_type.items() if key not in {"presentation", "name"}}
            | {
                "properties": [
                    {
                        key: value
                        for key, value in field.items()
                        if key not in {"presentation", "name", "required", "filterable"}
                    }
                    for field in note_type.get("properties", ())
                ]
            }
            for note_type in schema.get("types", ())
        ]
    }


def _forge_conversation_history(history: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
    """Keep earlier dialogue while leaving structured state in the current schema only."""
    return [
        {"role": row["role"], "text": row["text"]}
        for row in history
        if row.get("role") in {"user", "assistant"} and isinstance(row.get("text"), str)
    ]


def _forge_pending_property_proposals(
    history: Sequence[Mapping[str, Any]],
    document: Mapping[str, Any],
    scope: Mapping[str, Any],
    language: str,
) -> list[dict[str, Any]]:
    """Keep the latest unselected suggestions, not copies of selected draft properties."""
    if scope.get("kind") != "create_type":
        return []
    target_id = scope.get("type_id")
    target = next((item for item in document.get("types", ()) if item["id"] == target_id), None)
    if target is None:
        return []
    selected = {item["id"] for item in target.get("properties", ())}
    proposals: dict[str, Mapping[str, Any]] = {}
    for entry in history:
        if entry.get("role") == "assistant":
            for item in entry.get("property_suggestions", ()):
                proposals[item["id"]] = item
        snapshot = entry.get("property_snapshot")
        if isinstance(snapshot, Mapping) and snapshot.get("type_id") == target_id:
            item = snapshot["property"]
            proposals[item["id"]] = item
    pending = []
    for property_id, item in proposals.items():
        if property_id in selected:
            continue
        presentation = item.get("presentation", {})
        name = presentation.get("names", {}).get(language) or item.get("name") or property_id
        meaning = (
            presentation.get("short_descriptions", {}).get(language)
            or presentation.get("short_description")
            or item.get("meaning")
            or ""
        )
        definition = item.get("description") or item.get("definition") or ""
        value = {
            "id": property_id,
            "name": name,
            "definition": definition,
            "value_type": item["value_type"],
        }
        if meaning and meaning != definition:
            value["meaning"] = meaning
        constraints = item.get("constraints")
        if constraints:
            value["constraints"] = constraints
        pending.append(value)
    return pending


def _forge_presentation_metadata(schema: Mapping[str, Any], language: str) -> dict[str, Any]:
    """Project active-locale names separately; meanings stay in the semantic schema once."""

    def active_name(value: Mapping[str, Any], fallback: str) -> str:
        presentation = value.get("presentation", {})
        names = presentation.get("names", {}) if isinstance(presentation, Mapping) else {}
        return names.get(language, fallback) if isinstance(names, Mapping) else fallback

    return {
        "types": {
            note_type["id"]: {
                "name": active_name(note_type, str(note_type.get("name", note_type["id"]))),
                "properties": {
                    field["id"]: active_name(field, str(field["id"]))
                    for field in note_type.get("properties", ())
                },
            }
            for note_type in schema.get("types", ())
        }
    }


def _forge_capability_summary(
    schema: Mapping[str, Any], capabilities: Mapping[str, Any]
) -> dict[str, Any]:
    """Keep technical limits not already described by the current NoteSchema."""
    value_types: set[str] = set()
    constraint_fields: set[str] = set()
    for note_type in capabilities.get("types", {}).values():
        for capability_property in note_type.get("properties", {}).values():
            if isinstance(capability_property.get("value_type"), str):
                value_types.add(capability_property["value_type"])
            constraints = capability_property.get("constraints", {})
            if isinstance(constraints, Mapping):
                constraint_fields.update(str(key) for key in constraints)

    filter_rules: dict[tuple[str, str], tuple[str, ...]] = {}
    for note_type in schema.get("types", ()):
        if note_type.get("managed_by"):
            continue
        for property_schema in note_type.get("properties", ()):
            if property_schema.get("filterable") is not True:
                continue
            constraints = property_schema.get("constraints", {})
            format_name = (
                str(constraints.get("format", "")) if isinstance(constraints, Mapping) else ""
            )
            key = (str(property_schema.get("value_type", "")), format_name)
            filter_rules[key] = supported_filter_operators(property_schema)

    return {
        "writable_property_value_types": sorted(value_types),
        "supported_property_constraint_fields": sorted(constraint_fields),
        "filter_operator_rules": [
            {
                "value_type": value_type,
                **({"format": format_name} if format_name else {}),
                "operators": list(operators),
            }
            for (value_type, format_name), operators in sorted(filter_rules.items())
        ],
    }


def _forge_chart_column_semantics(
    schema: Mapping[str, Any],
    visual_example: Mapping[str, Any],
    suggestions: Sequence[Mapping[str, Any]],
    language: str,
    *,
    type_id: str | None,
    canonical_type_ids: set[Any],
) -> list[dict[str, Any]]:
    """Map Hefesto's stable property references to their visible and semantic schema fields."""
    types = schema.get("types", ())
    note_type = next(
        (row for row in types if isinstance(row, Mapping) and row.get("id") == type_id), None
    )
    if note_type is None:
        note_type = next(
            (
                row
                for row in reversed(types)
                if isinstance(row, Mapping)
                and not row.get("managed_by")
                and row.get("id") not in canonical_type_ids
            ),
            None,
        )
    if note_type is None:
        return []
    properties = {
        field.get("id"): field
        for field in note_type.get("properties", ())
        if isinstance(field, Mapping)
    }
    suggested = {
        item.get("id"): item
        for item in suggestions
        if isinstance(item, Mapping) and isinstance(item.get("id"), str)
    }
    table = visual_example.get("table", {})
    columns = table.get("columns", ()) if isinstance(table, Mapping) else ()
    projected: list[dict[str, Any]] = []
    for index, column in enumerate(columns):
        if not isinstance(column, Mapping) or not isinstance(column.get("property_id"), str):
            continue
        property_id = column["property_id"]
        field = properties.get(property_id, {})
        suggestion = suggested.get(property_id, {})
        presentation = field.get("presentation", {})
        names = presentation.get("names", {}) if isinstance(presentation, Mapping) else {}
        short_descriptions = (
            presentation.get("short_descriptions", {}) if isinstance(presentation, Mapping) else {}
        )
        suggestion_presentation = suggestion.get("presentation", {})
        suggestion_names = (
            suggestion_presentation.get("names", {})
            if isinstance(suggestion_presentation, Mapping)
            else {}
        )
        suggestion_shorts = (
            suggestion_presentation.get("short_descriptions", {})
            if isinstance(suggestion_presentation, Mapping)
            else {}
        )
        metadata: dict[str, Any] = {
            "sql_alias": f"c_{index}",
            "property_id": property_id,
            "visible_name": names.get(language)
            or suggestion_names.get(language)
            or field.get("name")
            or suggestion.get("name")
            or property_id,
            "meaning": short_descriptions.get(language)
            or suggestion_shorts.get(language)
            or suggestion.get("meaning", ""),
            "definition": field.get("description") or suggestion.get("definition", ""),
            "value_type": field.get("value_type") or column.get("value_type", "string"),
            "constraints": field.get("constraints") or suggestion.get("constraints") or {},
        }
        unit = suggestion.get("unit") or column.get("unit")
        if isinstance(unit, str) and unit:
            metadata["unit"] = unit
        projected.append(metadata)
    return projected


def _forge_note_identity_semantics(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Use NoteSchema's intrinsic note-name metadata for synthetic row identities."""
    identity = next(
        (
            field
            for field in schema.get("metadata_fields", ())
            if isinstance(field, Mapping) and field.get("id") == "name"
        ),
        None,
    )
    if identity is None:
        return {}
    return {
        "metadata_field_id": "name",
        "value_type": identity.get("value_type", "string"),
        "meaning": identity.get("description", ""),
        "constraints": identity.get("constraints", {}),
        "provenance": "NoteSchema.metadata_fields[name]",
    }


def _calendar_block_to_response(block: object) -> dict[str, object]:
    """Serialize one presentation-safe Calendar block using Core-resolved stable targets."""
    return {
        "kind": block.kind,
        "segments": _segments_to_response(block.segments),
        **(
            {"fact_locator": block.fact_locator, "deletable": True}
            if block.deletable and block.fact_locator
            else {}
        ),
        **(
            {
                "reference_chips": [
                    {key: value for key, value in chip.items() if value is not None}
                    for chip in block.reference_chips
                ]
            }
            if block.reference_chips
            else {}
        ),
    }


def _project_identity_presentation(value: object, self_note_id: str | None) -> Any:
    """Decorate only typed public note summaries/segments with the current authenticated SELF."""
    if isinstance(value, Mapping):
        projected = {
            key: _project_identity_presentation(item, self_note_id) for key, item in value.items()
        }
        is_summary = (
            isinstance(projected.get("id"), str)
            and isinstance(projected.get("name"), str)
            and isinstance(projected.get("type"), str)
        )
        is_snapshot_note = (
            isinstance(projected.get("note_id"), str)
            and isinstance(projected.get("name"), str)
            and isinstance(projected.get("type"), str)
        )
        is_segment = (
            isinstance(projected.get("text"), str)
            and isinstance(projected.get("target_id"), str)
            and isinstance(projected.get("target_type"), str)
        )
        is_reference_chip = (
            projected.get("status") == "confirmed"
            and isinstance(projected.get("target_id"), str)
            and isinstance(projected.get("target_type"), str)
        )
        candidate_id = (
            projected.get("id")
            if is_summary
            else projected.get("note_id")
            if is_snapshot_note
            else projected.get("target_id")
            if is_segment
            else projected.get("target_id")
            if is_reference_chip
            else None
        )
        if is_summary or is_snapshot_note or is_segment or is_reference_chip:
            projected.pop("identity_role", None)
            if self_note_id is not None and candidate_id == self_note_id:
                projected["identity_role"] = "self"
        return projected
    if isinstance(value, list):
        return [_project_identity_presentation(item, self_note_id) for item in value]
    if isinstance(value, tuple):
        return tuple(_project_identity_presentation(item, self_note_id) for item in value)
    return value


def _calendar_to_response(value: CalendarMonth | CalendarDayView) -> dict[str, object]:
    """Serialize the narrow Calendar v0 response union."""
    if isinstance(value, CalendarMonth):
        return {
            "kind": "calendar_month",
            "month": value.month,
            "days": [
                {
                    "date": item.date,
                    "materialized": item.materialized,
                    "has_content": item.has_content,
                    "captured_fact_count": item.captured_fact_count,
                    "reference_count": item.reference_count,
                    "previews": [_calendar_block_to_response(block) for block in item.previews],
                    "preview_total": item.preview_total,
                }
                for item in value.days
            ],
        }
    if isinstance(value, CalendarDayView):
        return {
            "kind": "calendar_day",
            "date": value.date,
            "materialized": value.materialized,
            "content": [_calendar_block_to_response(block) for block in value.content],
            **({"mutation": value.mutation} if value.mutation else {}),
            "captures": [
                {
                    "source": _summary_to_response(item.source),
                    "facts": [_calendar_block_to_response(block) for block in item.facts],
                    **({"mutation": item.mutation} if item.mutation else {}),
                }
                for item in value.captures
            ],
            "references": [
                {
                    "source": _summary_to_response(item.source),
                    "blocks": [_calendar_block_to_response(block) for block in item.blocks],
                    **({"mutation": item.mutation} if item.mutation else {}),
                }
                for item in value.references
            ],
        }
    raise TypeError("Calendar response is invalid")


def _notes_to_response(
    value: NoteCapabilities | NotePage | NoteDetail | BacklinkPage,
) -> dict[str, object]:
    """Serialize typed Notes evidence without exposing vault paths or derived index internals."""
    if isinstance(value, NoteCapabilities):
        return {"kind": "capabilities", "types": list(value.types), "fields": list(value.fields)}
    if isinstance(value, NotePage):
        return {
            "kind": "page",
            "mode": value.mode,
            "sort": value.sort,
            "ranking_version": value.ranking_version,
            "as_of": value.as_of,
            "applied_filters": [
                {"field": item.field, "op": item.op, "value": item.value}
                for item in value.applied_filters
            ],
            "items": [_summary_to_response(item) for item in value.items],
            "total": value.total,
            "next_cursor": value.next_cursor,
            "unavailable_ids": list(value.unavailable_ids),
            "snapshot_offset": value.snapshot_offset,
        }
    if isinstance(value, NoteDetail):
        return {
            "kind": "detail",
            "note": _summary_to_response(value.note),
            "body": value.body,
            "body_blocks": [
                {
                    "kind": block.kind,
                    **({"structural_title": True} if block.structural_title else {}),
                    **(
                        {
                            "fact_locator": block.fact_locator,
                            "deletable": True,
                        }
                        if block.deletable
                        else {}
                    ),
                    **(
                        {
                            "reference_chips": [
                                {
                                    key: value
                                    for key, value in {
                                        "reference_index": chip.get("reference_index"),
                                        "role": chip.get("role"),
                                        "group_id": chip.get("group_id"),
                                        "status": chip.get("status"),
                                        "mention": chip.get("mention"),
                                        "target_id": chip.get("target_id"),
                                        "target_name": chip.get("target_name"),
                                        "target_type": chip.get("target_type"),
                                        "description": chip.get("description"),
                                        "reason": chip.get("reason"),
                                    }.items()
                                    if value is not None
                                }
                                for chip in block.reference_chips
                            ]
                        }
                        if block.reference_chips
                        else {}
                    ),
                    "segments": [
                        {
                            "text": segment.text,
                            **(
                                {"source_text": segment.source_text}
                                if segment.source_text is not None
                                else {}
                            ),
                            **(
                                {
                                    "target_id": segment.target_id,
                                    "target_type": segment.target_type,
                                }
                                if segment.target_id is not None
                                else {}
                            ),
                        }
                        for segment in block.segments
                    ],
                }
                for block in value.body_blocks
            ],
            "links": [
                {
                    "target_id": item.target_id,
                    "target_name": item.target_name,
                    "target_type": item.target_type,
                    "label": item.label,
                    "occurrences": item.occurrences,
                }
                for item in value.links
            ],
            "mutation": {
                "revision": value.revision,
                "source_hash": value.source_hash,
            },
            "editable_properties": [dict(item) for item in value.editable_properties],
        }
    if isinstance(value, BacklinkPage):
        return {
            "kind": "backlinks",
            "target_id": value.target_id,
            "items": [
                {
                    "source": _summary_to_response(item.source),
                    "occurrences": item.occurrences,
                    **(
                        {
                            "mutation": {
                                "revision": item.source_revision,
                                "source_hash": item.source_hash,
                            }
                        }
                        if item.source_revision is not None and item.source_hash is not None
                        else {}
                    ),
                    "snippets": [
                        {
                            **(
                                {"recorded_date": occurrence.recorded_date}
                                if occurrence.recorded_date is not None
                                else {}
                            ),
                            **(
                                {"heading": _segments_to_response(occurrence.heading)}
                                if occurrence.heading is not None
                                else {}
                            ),
                            "block": {
                                "kind": occurrence.block.kind,
                                "segments": _segments_to_response(occurrence.block.segments),
                                **(
                                    {
                                        "fact_locator": occurrence.block.fact_locator,
                                        "deletable": True,
                                    }
                                    if occurrence.block.deletable and occurrence.block.fact_locator
                                    else {}
                                ),
                                **(
                                    {
                                        "reference_chips": [
                                            {
                                                key: item
                                                for key, item in {
                                                    "reference_index": chip.get("reference_index"),
                                                    "role": chip.get("role"),
                                                    "group_id": chip.get("group_id"),
                                                    "status": chip.get("status"),
                                                    "mention": chip.get("mention"),
                                                    "target_id": chip.get("target_id"),
                                                    "target_name": chip.get("target_name"),
                                                    "target_type": chip.get("target_type"),
                                                    "description": chip.get("description"),
                                                    "reason": chip.get("reason"),
                                                }.items()
                                                if item is not None
                                            }
                                            for chip in occurrence.block.reference_chips
                                        ]
                                    }
                                    if occurrence.block.reference_chips
                                    else {}
                                ),
                            },
                        }
                        for occurrence in item.snippets
                    ],
                    "snippets_truncated": item.snippets_truncated,
                    "property_links": list(item.property_links),
                }
                for item in value.items
            ],
            "total": value.total,
            "next_cursor": value.next_cursor,
        }
    raise TypeError("Notes response is invalid")


def _segments_to_response(segments: Sequence[object]) -> list[dict[str, object]]:
    """Serialize Core-resolved visible text segments without exposing canonical paths."""
    return [
        {
            "text": segment.text,
            **({"source_text": segment.source_text} if segment.source_text is not None else {}),
            **(
                {"target_id": segment.target_id, "target_type": segment.target_type}
                if segment.target_id is not None
                else {}
            ),
        }
        for segment in segments
    ]


def _summary_to_response(value: object) -> dict[str, object]:
    """Serialize one typed Notes summary at the runtime response boundary."""
    return {
        "id": value.id,
        "name": value.name,
        "type": value.type,
        "tags": list(value.tags),
        "created_at": value.created_at,
        "updated_at": value.updated_at,
        "properties": dict(value.properties),
    }


def _persistence_actor(
    application_actor: str, authenticated_actor: AuthenticatedActorContext | None
) -> ActorInput:
    """Combine the stable application actor with optional normalized human provenance."""
    if not isinstance(application_actor, str) or not application_actor.strip():
        raise ValueError("application actor must be a non-empty string")
    return {
        "human": authenticated_actor.stable_user_id if authenticated_actor is not None else None,
        "app": application_actor,
    }


def _replace_planner_provider_calls(
    result: ApplicationResult,
    calls: tuple[ProviderCallEvidence, ...],
    diagnostic_trace: Mapping[str, object] | None = None,
) -> ApplicationResult:
    """Attach actual planner-call evidence and optional synthetic diagnostic trace."""
    if not calls and diagnostic_trace is None:
        return result
    stages = (
        tuple(
            replace(stage, provider_calls=calls) if stage.name == "planner" else stage
            for stage in result.operational.stages
        )
        if calls
        else result.operational.stages
    )
    return cast(
        ApplicationResult,
        replace(
            result,
            operational=replace(
                result.operational,
                stages=stages,
                diagnostic_trace=(dict(diagnostic_trace) if diagnostic_trace is not None else None),
            ),
        ),
    )


def _authorized_read_context_from_retrieval(retrieval: Any) -> list[dict[str, Any]]:
    """Project already materialized READ evidence into Atenea's bounded context."""
    result = [
        {
            "id": item.id,
            "name": item.primary_name,
            "type": item.type,
            "tags": list(item.tags),
            "properties": dict(item.metadata),
            "content": item.content,
        }
        for item in retrieval.items
    ]
    result.extend(
        {
            "id": item.id,
            "source_id": item.source_id,
            "target_id": item.target_id,
            "direction": item.direction,
            "name": item.source_name,
            "type": item.source_type,
            "content": item.content,
            "related_to": item.target_name,
        }
        for item in retrieval.related_items
    )
    return result


def _authorized_read_context_from_result(value: Any) -> list[dict[str, Any]]:
    """Read only completed retrieve actions from one durable queue dependency result."""
    if not isinstance(value, Mapping) or value.get("status") != "completed":
        return []
    actions = value.get("actions")
    if not isinstance(actions, list):
        return []
    evidence: list[dict[str, Any]] = []
    for action in actions:
        if (
            not isinstance(action, Mapping)
            or action.get("kind") != "retrieve"
            or action.get("status") != "completed"
        ):
            continue
        retrieval = action.get("retrieval")
        if not isinstance(retrieval, Mapping):
            continue
        items = retrieval.get("items")
        if isinstance(items, list):
            for item in items:
                if (
                    isinstance(item, Mapping)
                    and isinstance(item.get("primary_name"), str)
                    and isinstance(item.get("content"), str)
                ):
                    evidence.append(
                        {
                            "id": item.get("id"),
                            "name": item["primary_name"],
                            "type": item.get("type"),
                            "tags": list(item.get("tags", ()))
                            if isinstance(item.get("tags", ()), (list, tuple))
                            else [],
                            "properties": dict(item.get("metadata", {}))
                            if isinstance(item.get("metadata"), Mapping)
                            else {},
                            "content": item["content"],
                        }
                    )
        related = retrieval.get("related_items")
        if isinstance(related, list):
            for item in related:
                if (
                    isinstance(item, Mapping)
                    and isinstance(item.get("source_name"), str)
                    and isinstance(item.get("content"), str)
                ):
                    evidence.append(
                        {
                            "id": item.get("id"),
                            "source_id": item.get("source_id"),
                            "target_id": item.get("target_id"),
                            "direction": item.get("direction"),
                            "name": item["source_name"],
                            "type": item.get("source_type"),
                            "content": item["content"],
                            "related_to": item.get("target_name"),
                        }
                    )
    return evidence


def _thread_visualization_presentations(
    result: Mapping[str, Any], unit_id: str
) -> list[dict[str, Any]]:
    """Project a completed READ's optional Iris result into its own authored bubble."""
    output: list[dict[str, Any]] = []
    for action in result.get("actions", ()):
        if not isinstance(action, Mapping) or action.get("kind") != "retrieve":
            continue
        apolo = action.get("apolo")
        visualization = apolo.get("thread_visualization") if isinstance(apolo, Mapping) else None
        if not isinstance(visualization, Mapping):
            continue
        if visualization.get("state") == "ready":
            chart = visualization.get("chart")
            text = visualization.get("explanation")
            if not isinstance(text, str) or not text.strip():
                text = chart.get("title") if isinstance(chart, Mapping) else None
            if not isinstance(text, str) or not text.strip():
                text = "Visualización de la evidencia recuperada."
            output.append(
                {
                    "text": text,
                    "unit_id": unit_id,
                    "speaker_id": "iris",
                    "visualization": dict(visualization),
                }
            )
        elif visualization.get("state") == "unavailable":
            output.append(
                {
                    "text": "Visualization unavailable.",
                    "unit_id": unit_id,
                    "visualization": {"state": "unavailable"},
                }
            )
    return output


def _present_read_visualizations(
    result: ApplicationResult, insights_service: Any, *, actor_id: str
) -> ApplicationResult:
    """Attach optional Iris work and its real provider evidence before result serialization."""
    overall_started = perf_counter()
    updated = []
    stages = list(result.operational.stages)
    for action in result.action_results:
        apolo = dict(action.apolo) if isinstance(action.apolo, Mapping) else None
        question = apolo.pop("visualization_question", None) if apolo is not None else None
        evidence = apolo.pop("visualization_sql_evidence", None) if apolo is not None else None
        atlas_result = apolo.pop("visualization_atlas_result", None) if apolo is not None else None
        if apolo is None:
            updated.append(action)
            continue
        if action.kind != "retrieve" or not isinstance(question, str) or not question.strip():
            updated.append(replace(action, apolo=apolo))
            continue
        if action.status.value != "completed":
            stages.append(OperationalStage("iris", OperationalOutcome.NOT_CALLED))
            updated.append(replace(action, apolo=apolo))
            continue

        # The existing Insights lock also covers its dashboard/Forge interpreter calls.
        # Keep mutable adapter diagnostics together with the call that produced them.
        with insights_service._lock if insights_service is not None else nullcontext():
            interpreter = getattr(insights_service, "iris_interpreter", None)
            if hasattr(interpreter, "last_usage"):
                interpreter.last_usage = None
            if hasattr(interpreter, "last_latency_ms"):
                interpreter.last_latency_ms = None
            if hasattr(interpreter, "last_request"):
                interpreter.last_request = None
            if hasattr(interpreter, "last_response"):
                interpreter.last_response = None
            if hasattr(interpreter, "last_error"):
                interpreter.last_error = None
            if insights_service is not None:
                insights_service.last_thread_iris_attempted = False
                insights_service.last_thread_iris_completed = False
            failure: Exception | None = None
            try:
                if insights_service is None:
                    raise RuntimeError("Insights service is unavailable")
                apolo["thread_visualization"] = {
                    "state": "ready",
                    **insights_service.present_existing_read(
                        question,
                        atlas_result if isinstance(atlas_result, Mapping) else {},
                        evidence if isinstance(evidence, list) else (),
                        actor_id=actor_id,
                        interface_language=insights_service._interface_language(actor_id),
                    ),
                }
            except Exception as error:
                failure = error
                apolo["thread_visualization"] = {"state": "unavailable"}

            provider_called = getattr(interpreter, "last_request", None) is not None
            stage_attempted = bool(
                insights_service is not None
                and getattr(insights_service, "last_thread_iris_attempted", False)
            )
            if stage_attempted:
                duration = getattr(interpreter, "last_latency_ms", None)
                duration = duration if isinstance(duration, (int, float)) else None
                model = None
                effort = None
                request = getattr(interpreter, "last_request", None)
                if isinstance(request, Mapping):
                    model = request.get("model") if isinstance(request.get("model"), str) else None
                    reasoning = request.get("reasoning")
                    effort = reasoning.get("effort") if isinstance(reasoning, Mapping) else None
                provider_outcome = (
                    OperationalOutcome.COMPLETED
                    if getattr(insights_service, "last_thread_iris_completed", False)
                    else OperationalOutcome.FAILED
                )
                stage_outcome = (
                    OperationalOutcome.FAILED
                    if failure is not None
                    else OperationalOutcome.COMPLETED
                )
                usage = normalize_provider_usage(getattr(interpreter, "last_usage", None))
                provider_error = getattr(interpreter, "last_error", None)
                provider_error_category = (
                    provider_error.get("type")
                    if isinstance(provider_error, Mapping)
                    and isinstance(provider_error.get("type"), str)
                    else type(failure).__name__
                    if provider_outcome is OperationalOutcome.FAILED and failure is not None
                    else None
                )
                call = ProviderCallEvidence(
                    "iris",
                    provider_outcome,
                    duration_ms=duration,
                    model=model,
                    reasoning_effort=effort,
                    usage=usage,
                    error_category=provider_error_category,
                    attempt_count=1,
                )
                stages.append(
                    OperationalStage(
                        "iris",
                        stage_outcome,
                        duration_ms=duration,
                        model=model,
                        reasoning_effort=effort,
                        usage=usage,
                        error_category=type(failure).__name__ if failure is not None else None,
                        provider_calls=(call,) if provider_called else (),
                    )
                )
            else:
                stages.append(
                    OperationalStage(
                        "iris",
                        OperationalOutcome.NOT_CALLED,
                        error_category=type(failure).__name__ if failure is not None else None,
                    )
                )
        updated.append(replace(action, apolo=apolo))
    if len(updated) == len(result.action_results) and stages != list(result.operational.stages):
        return replace(
            result,
            action_results=tuple(updated),
            operational=replace(
                result.operational,
                total_duration_ms=(result.operational.total_duration_ms or 0)
                + max(0.0, (perf_counter() - overall_started) * 1000),
                stages=tuple(stages),
            ),
        )
    return result


def _strip_thread_visualizations(actions: Any) -> None:
    """Keep chart payloads only in the durable presentation channel."""
    if not isinstance(actions, list):
        return
    for action in actions:
        apolo = action.get("apolo") if isinstance(action, dict) else None
        if isinstance(apolo, dict):
            # Response actions are shallow copies; never erase the durable unit's evidence.
            action["apolo"] = {
                key: value
                for key, value in apolo.items()
                if key
                not in {
                    "thread_visualization",
                    "visualization_question",
                    "visualization_sql_evidence",
                    "visualization_atlas_result",
                }
            }


def _validated_forge_proposal(value: Any, schema: Mapping[str, Any]) -> dict[str, Any]:
    """Keep a bounded Forge scope only when its IDs exist in the active schema."""
    scope = value.get("scope") if isinstance(value, Mapping) else None
    invalid = {"scope": None}
    if not isinstance(scope, Mapping):
        return invalid
    types = schema.get("types", ())
    if not isinstance(types, list):
        return invalid
    type_id = scope.get("type_id")
    kind = scope.get("kind")
    if (
        kind == "create_type"
        and set(scope) == {"kind", "type_id", "property_id"}
        and type_id is None
        and scope.get("property_id") is None
    ):
        return {"scope": {"kind": kind}}
    if not isinstance(type_id, str) or not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", type_id
    ):
        return invalid
    note_type = next(
        (
            row
            for row in types
            if isinstance(row, Mapping) and row.get("id") == type_id and not row.get("managed_by")
        ),
        None,
    )
    if note_type is None:
        return invalid
    if (
        kind == "edit_type"
        and set(scope) == {"kind", "type_id", "property_id"}
        and scope.get("property_id") is None
    ):
        return {"scope": {"kind": kind, "type_id": type_id}}
    if (
        kind == "create_property"
        and set(scope) == {"kind", "type_id", "property_id"}
        and scope.get("property_id") is None
    ):
        return {"scope": {"kind": kind, "type_id": type_id}}
    property_id = scope.get("property_id")
    if (
        kind == "edit_property"
        and set(scope) == {"kind", "type_id", "property_id"}
        and isinstance(property_id, str)
        and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", property_id)
    ):
        properties = note_type.get("properties", ())
        if isinstance(properties, list) and any(
            isinstance(row, Mapping) and row.get("id") == property_id for row in properties
        ):
            return {"scope": {"kind": kind, "type_id": type_id, "property_id": property_id}}
    return invalid


def _has_provider_attempts(result: ApplicationResult) -> bool:
    """Persist terminal outcomes that already incurred provider work, including safe failures."""
    return any(stage.provider_calls for stage in result.operational.stages)


def _path_env(name: str, default: str) -> Path:
    """Read one non-empty filesystem path from environment configuration."""
    value = os.environ.get(name, default).strip()
    if not value:
        raise ValueError(f"{name} must not be empty")
    return Path(value).expanduser()


def _build_contextual_reasoner() -> OpenAIContextualReasoner:
    """Build the production contextual reasoner without historical calibration examples."""
    return OpenAIContextualReasoner(
        "gpt-5.6-luna",
        reasoning_effort="medium",
        max_output_tokens=512,
    )


def _positive_int_env(name: str, default: int) -> int:
    """Read one positive integer runtime setting without exposing configuration values."""
    try:
        value = int(os.environ.get(name, str(default)))
    except ValueError as error:
        raise ValueError(f"{name} must be a positive integer") from error
    if value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _current_time() -> dict[str, str]:
    """Return the explicit planner and persistence clock values for the configured timezone."""
    timezone_name = os.environ.get("TZ", "Europe/Paris")
    try:
        zone = ZoneInfo(timezone_name)
    except (KeyError, ValueError) as error:
        raise ValueError("TZ must name a valid IANA timezone") from error
    simulated_now = os.environ.get("ODYSSEY_TEST_CLOCK_NOW")
    if simulated_now is not None:
        if os.environ.get("ODYSSEY_SYNTHETIC_WRITE_PIPELINE") != "1":
            raise ValueError("ODYSSEY_TEST_CLOCK_NOW requires explicit synthetic mode")
        try:
            supplied = datetime.fromisoformat(simulated_now)
        except ValueError as error:
            raise ValueError(
                "ODYSSEY_TEST_CLOCK_NOW must be a timezone-aware ISO timestamp"
            ) from error
        if supplied.tzinfo is None or supplied.utcoffset() is None:
            raise ValueError("ODYSSEY_TEST_CLOCK_NOW must be a timezone-aware ISO timestamp")
        current = supplied.astimezone(zone)
    else:
        current = datetime.now(zone)
    return {
        "date": current.date().isoformat(),
        "time": current.time().replace(microsecond=0).isoformat(),
        "timezone": timezone_name,
        "timestamp": current.isoformat(timespec="seconds"),
    }
