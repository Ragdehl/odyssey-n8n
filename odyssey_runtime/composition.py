"""Explicit production dependency composition for the Odyssey runtime bridge."""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import re
import shutil
import sqlite3
import tempfile
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import BoundedSemaphore, Condition, Event, Lock, RLock, Thread, active_count
from time import perf_counter
from typing import Any, cast
from zoneinfo import ZoneInfo

from odyssey_core import editorial, link_preview, note_assets
from odyssey_core.application import (
    ApplicationResult,
    ApplicationStatus,
    allocate_request_id,
    execute_request,
)
from odyssey_core.atomic_facts import parse_atomic_facts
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
from odyssey_core.cost_estimate import estimate_cost, load_pricing
from odyssey_core.direct_note_mutations import (
    DirectNoteMutationError,
    DirectNoteMutationService,
)
from odyssey_core.fact_selection import OpenAILunaFactSelector
from odyssey_core.filtering import supported_filter_operators
from odyssey_core.forge import (
    ForgeDraftRepository,
    ForgeError,
    compose_evolve_proposal,
    compose_hefesto_proposal,
    concrete_scope,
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
from odyssey_core.index_file import ensure_installable, install_index
from odyssey_core.local_conversations import (
    ConversationActiveError,
    ConversationError,
    ConversationRootResolver,
    LocalConversationStore,
)
from odyssey_core.materialization import OpenAILunaWriter
from odyssey_core.note_queries import (
    BacklinkPage,
    HierarchyPage,
    NoteCapabilities,
    NoteDetail,
    NotePage,
    NotesQueryError,
    NotesQueryService,
)
from odyssey_core.note_result_snapshots import (
    NoteResultSnapshot,
    affected_notes_snapshot,
    merge_note_effects,
    property_change_value,
)
from odyssey_core.notes import parse_note, validate_note
from odyssey_core.observability import (
    OperationalDecision,
    OperationalEvidence,
    OperationalOutcome,
    OperationalSpan,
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
from odyssey_core.refresh_phases import REFRESH_PHASES, REFRESH_RESOURCES, thread_resources
from odyssey_core.reminder_notes import NoteReminderStore, has_reminder_type, parse_pending
from odyssey_core.reminders import ReminderStore
from odyssey_core.request_planning import (
    PlannerClarification,
    ReminderAction,
    RequestPlan,
    RetrieveAction,
    SelectionCriteria,
    WriteAction,
    validate_request_plan,
)
from odyssey_core.schema_upgrade import upgrade_published_schema
from odyssey_core.semantic import FastEmbedTextEmbedder, SemanticEntityIndex, SemanticIndexError
from odyssey_core.semantic_sets import OpenAILunaSemanticSetSelector
from odyssey_core.storage import VaultRepository
from odyssey_core.temporal import CalendarDayRepository, calendar_day_id, calendar_day_path
from odyssey_core.thread_follow_up import (
    FactReferenceReader,
    FollowUpInputs,
    PendingReferences,
)
from odyssey_core.thread_follow_up import derive as derive_follow_up
from odyssey_core.write_pipeline import SequentialWritePlanner

from . import (
    agent_activation,
    agent_capabilities,
    agent_chat,
    agent_memory,
    agent_templates,
    conversation_agents,
    forge_threads,
    mnemosyne,
    note_origins,
    personal_agents,
    review_threads,
)
from .delivery_results import DeliveryResultError, LocalDeliveryResultStore
from .forge_cases import find_cases as find_forge_cases
from .forge_cases import load_case as load_forge_case
from .forge_simulation import PROVIDER_CALLS as SIMULATION_PROVIDER_CALLS
from .insights import InsightsProviderUnavailable, InsightsService
from .reminders import ReminderService
from .serialization import (
    application_result_to_response,
    diagnostic_trace_to_activity,
    operational_to_response,
)

_VAULT_REPOSITORY_TYPE = VaultRepository
# Said, without AI, when the existing routing hands a schema-design turn to Hefesto.
_HANDOFF_NOTICE = {
    "es": "Soy Hefesto: esto es diseño de tus notas y ya estoy trabajando en ello. "
    "Te propondré cambios y nada se publicará sin tu aprobación.",
    "ca": "Soc Hefest: això és disseny de les teves notes i ja hi estic treballant. "
    "Et proposaré canvis i no es publicarà res sense la teva aprovació.",
    "fr": "Je suis Héphaïstos : il s’agit de la conception de vos notes et j’y travaille déjà. "
    "Je vous proposerai des changements et rien ne sera publié sans votre accord.",
    "en": "I’m Hephaestus: this is about how your notes are designed, and I’m already working "
    "on it. I’ll propose changes and nothing is published without your approval.",
}

# Bounds of the conversation Hefesto reads when its draft is bound to one (generous: before,
# it read its whole draft history).
_BOUND_HISTORY_MAX_TURNS = 64
_BOUND_HISTORY_MAX_BYTES = 32768
_SPEAKER_NAMES = {
    conversation_agents.HEFESTO: "Hefesto",
    "athena_guide": "Atenea",
    conversation_agents.MNEMOSYNE: "Mnemósine",
}
# What an active agent is doing with the person, for the planner's context (one per agent).
_AGENT_WORK = {
    conversation_agents.HEFESTO: "the design of their note types and properties; a schema draft "
    "is open in this conversation",
}
# Said, without AI, when Hefesto continues the draft it already works on in this conversation.
_CONTINUE_NOTICE = {
    "es": "Sigo con ello.",
    "ca": "Hi continuo.",
    "fr": "Je continue.",
    "en": "Carrying on.",
}


def _relayed_message(response: Mapping[str, Any], message: str) -> str:
    """What Hefesto receives: the message as written, or only its own part of a split message.

    When the plan split the message and other units stay with Odyssey (a WRITE, a READ…), Hefesto
    gets the requests of its own units, so it neither redoes nor offers to save what Odyssey
    already handled. A message entirely for Hefesto goes as the person wrote it.
    """
    actions = [item for item in response.get("actions") or () if isinstance(item, Mapping)]

    def for_hefesto(action: Mapping[str, Any]) -> bool:
        apolo = action.get("apolo") if isinstance(action.get("apolo"), Mapping) else {}
        return action.get("kind") == "guide" and (
            action.get("delegated_agent") == conversation_agents.HEFESTO
            or isinstance(apolo.get("forge_proposal"), Mapping)
        )

    own = [
        str(action["delegated_request"]).strip()
        for action in actions
        if for_hefesto(action) and isinstance(action.get("delegated_request"), str)
    ]
    others = [action for action in actions if not for_hefesto(action)]
    own = [text for text in own if text]
    return "\n".join(own) if others and own else message


def _named_turns(
    turns: Sequence[Mapping[str, str]], personal: Mapping[str, str] | None = None
) -> list[dict[str, str]]:
    """Recent turns with who said each assistant turn, as the person sees it (a personal agent
    by its own name, #203)."""
    named = []
    for turn in turns:
        item = dict(turn)
        if item.get("role") == "assistant":
            speaker = item.get("speaker", "")
            item["speaker"] = (personal or {}).get(speaker) or _SPEAKER_NAMES.get(
                speaker, "Odyssey"
            )
        named.append(item)
    return named


def _planner_context(
    root: Path,
    conversation_id: str,
    store: LocalConversationStore,
    request_id: str | None,
    workspace: str,
    personal_line: Mapping[str, str] | None = None,
    personal_names: Mapping[str, str] | None = None,
) -> list[dict[str, str]]:
    """The one context every planner pass gets from a conversation.

    The recent turns with their speakers; in a review, the reviewed case first; in a thread opened
    from a note, that note before everything; and, when the
    person is talking with another agent, a last line saying so. Facts only: the planner decides.
    """
    turns = note_origins.with_origin(
        root,
        conversation_id,
        review_threads.with_case(
            root,
            conversation_id,
            _named_turns(
                store.recent_context(exclude_request_id=request_id, with_speakers=True),
                personal_names,
            ),
            workspace=workspace,
        ),
        workspace=workspace,
    )
    try:
        agent = conversation_agents.read_state(root, conversation_id, workspace)["agent"]
    except conversation_agents.ConversationAgentError:
        agent = conversation_agents.ODYSSEY
    if agent in _AGENT_WORK:
        turns.append(
            {
                "role": "assistant",
                "text": f"The person is currently talking with {_SPEAKER_NAMES[agent]} in this "
                f"conversation about {_AGENT_WORK[agent]}.",
            }
        )
    if personal_line is not None:
        turns.append(dict(personal_line))
    return turns


# Asked, without AI, when several of the person's agents have the origin note in scope (#203):
# the page shows one button per agent (name and objective) and sends the message to the chosen.
_PERSONAL_CHOICE = {
    "es": "Esta nota está en el ámbito de varios de tus agentes. ¿Cuál quieres que te responda?",
    "ca": "Aquesta nota és a l’àmbit de diversos dels teus agents. Quin vols que et respongui?",
    "fr": "Cette note est dans le périmètre de plusieurs de vos agents. Lequel doit vous répondre ?",
    "en": "This note is in the scope of several of your agents. Which one should answer you?",
}
# A note mention an agent writes in the editorial content, as the notebook editor writes it.
_AGENT_MENTION = re.compile(r"\[\[@([0-9A-Za-z][0-9A-Za-z_.:-]{0,127})\|([^\[\]|\r\n]{1,200})\]\]")
# The same mention with single brackets, as a model sometimes writes it (live 31/12/2026).
_AGENT_MENTION_SINGLE = re.compile(
    r"(?<!\[)\[@([0-9A-Za-z][0-9A-Za-z_.:-]{0,127})\|([^\[\]|\r\n]{1,200})\](?!\])"
)
# Said, without AI, when the planner chose Hefesto but the turn could not be handed over here:
# the Forge action under it still opens the same work.
_HEFESTO_OFFER = {
    "es": "Esto es diseño de tus notas: puedes trabajarlo con Hefesto en la Forja.",
    "ca": "Això és disseny de les teves notes: ho pots treballar amb Hefest a la Forja.",
    "fr": "Il s’agit de la conception de vos notes : vous pouvez y travailler avec Héphaïstos "
    "dans la Forge.",
    "en": "This is about how your notes are designed: you can work on it with Hephaestus in "
    "the Forge.",
}


def _start_web_push(
    reminder_service: Any, state_root: Path, engine: SharedEngine
) -> dict[str, Any] | None:
    """One account's Web Push: its own subscriptions, deliveries and emitter under its state root.

    The engine owns only the application server key and how pushes leave the process (the real
    push services, or a recorder that reaches no device); recipients, deduplication and state
    are the account's (27/12/2026, shared engine B).
    """
    backend = engine.push_backend()
    if backend is None:
        return None
    from .web_push import PushStore, WebPushEmitter

    public_key, sender = backend
    store = PushStore(state_root / "push.sqlite3")
    emitter = WebPushEmitter(
        reminder_service,
        store,
        sender,
        lambda: datetime.fromisoformat(_current_time()["timestamp"]),
        log=lambda line: print(f"odyssey-runtime: {line}", flush=True),
    )
    emitter.start(60.0)
    return {"store": store, "public_key": public_key, "emitter": emitter}


def _within_request(reminder_service: Any, run: Callable[[], Any]) -> Any:
    """Run a planned reminder effect inside the Core request that already records history."""
    within = getattr(getattr(reminder_service, "store", None), "within_request", None)
    if within is None:
        return run()
    with within():
        return run()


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
    upgraded = upgrade_published_schema(schema, template)
    if upgraded is not None:
        # Compatible additive change; the changed schema digest makes startup rebuild indexes.
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=active_path.parent, prefix=".note-schema.", delete=False
        ) as target:
            json.dump(upgraded, target, ensure_ascii=False, indent=2)
            target.write("\n")
            target.flush()
            os.fsync(target.fileno())
        os.replace(target.name, active_path)
        schema = upgraded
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


# Olimpo phase 2 operations: (required fields, optional fields), checked exactly.
OLIMPO_OPERATIONS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "olimpo_agents": (frozenset(), frozenset({"language"})),
    "gaia_begin": (frozenset({"draft_id"}), frozenset({"agent_id", "template_id", "language"})),
    "gaia_load": (frozenset({"draft_id"}), frozenset()),
    "gaia_update": (
        frozenset({"draft_id", "expected_revision"}),
        frozenset({"definition", "permissions"}),
    ),
    "gaia_turn": (
        frozenset({"draft_id", "expected_revision", "message", "request_id"}),
        frozenset({"language"}),
    ),
    "gaia_simulate": (frozenset({"draft_id", "expected_revision"}), frozenset()),
    # #177: a native template's activation may carry the instance's alias and scope.
    "gaia_save": (frozenset({"draft_id", "expected_revision", "consent"}), frozenset({"instance"})),
    "gaia_close": (frozenset({"draft_id", "expected_revision"}), frozenset()),
    "personal_agent_permissions": (
        frozenset({"agent_id", "expected_revision", "permissions"}),
        frozenset({"consent"}),
    ),
    "personal_agent_delete": (frozenset({"agent_id", "expected_revision"}), frozenset()),
    "agent_memory": (
        frozenset({"agent_id", "action"}),
        frozenset({"expected_revision", "entry_id", "kind", "text", "status"}),
    ),
    # Olimpo phase 3: the person talks with a saved personal agent in its own thread.
    # #177: an instance may have several threads (``conversation_id``, or ``new_thread``).
    "agent_chat_begin": (
        frozenset({"agent_id"}),
        frozenset({"language", "conversation_id", "new_thread"}),
    ),
    "agent_chat_turn": (
        frozenset({"agent_id", "message", "request_id"}),
        frozenset({"language", "conversation_id"}),
    ),
    "agent_chat_decide": (
        frozenset({"agent_id", "proposal_id", "decision"}),
        frozenset({"language"}),
    ),
    # Quirón v1 (28/12/2026): the agent's declarative space in its sheet, read only.
    "agent_space": (frozenset({"agent_id"}), frozenset()),
    # #177: an instance's alias and scope (root note and exclusions), and the notes that may be
    # its root (``candidates``); a scope is focus and never changes permissions.
    "agent_instance": (
        frozenset({"agent_id"}),
        frozenset({"expected_revision", "alias", "scope", "preferences", "candidates", "language"}),
    ),
    # 28/12: the note types the agent's space needs, how each is served, and (``prepare``, the
    # person's gesture) a Hefesto draft with the missing ones; ``bindings`` reuse existing types.
    "agent_types": (
        frozenset({"agent_id"}),
        frozenset({"expected_revision", "bindings", "prepare", "language"}),
    ),
    # Quirón v1: periodic follow-up preferences and their 14-day preview (agent-autonomy.md §5).
    "agent_activation": (frozenset({"agent_id"}), frozenset({"expected_revision", "activation"})),
}


# Mnemósine (26/12/2026): (required fields, optional fields), checked exactly.
MNEMOSYNE_OPERATIONS: dict[str, tuple[frozenset[str], frozenset[str]]] = {
    "mnemosyne_state": (frozenset(), frozenset()),
    "mnemosyne_settings": (frozenset({"changes"}), frozenset()),
    "mnemosyne_dismiss": (frozenset({"message_id", "how"}), frozenset({"days"})),
    "mnemosyne_answer": (frozenset({"message_id", "message", "request_id"}), frozenset()),
    "mnemosyne_read": (frozenset(), frozenset()),
}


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
    reminder_service: Any = None
    # Web Push (24/12): {"store": PushStore, "public_key": str} when ODYSSEY_WEB_PUSH=1.
    web_push: Any = None
    # The one account a dedicated (shared engine B) composition serves: Mnemósine works only for
    # it, so its vault, state, sessions and notices are never another account's (O2, 27/12/2026).
    # None for the environment-built personal runtime.
    account_actor: str | None = None
    insights_service: InsightsService | None = None
    notes_embedder: object | None = None
    pending_recorder: PendingWorkRepository | None = None
    vault_repository: VaultRepository | None = None
    canonical_schema: dict[str, object] | None = None
    forge_repository: ForgeDraftRepository | None = None
    hefesto_designer: object | None = None
    # Gaia, creator of personal agents (Olimpo phase 2): one structured turn per message.
    gaia_designer: object | None = None
    # A saved personal agent's own turn (Olimpo phase 3): one structured call per message.
    personal_agent_responder: object | None = None
    # Schema evolution (Forge scope «evolve»): Hefesto's tool loop and the sandboxed simulator
    # ``(schema, message, actor_id) -> result`` that never writes the operational state.
    hefesto_evolver: object | None = None
    forge_simulator: Callable[[Mapping[str, Any], str, str, bool], Mapping[str, Any]] | None = None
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
    # May return timed substeps (incremental refresh or fallback rebuild) for index_refresh.
    refresh_affected_indexes: Callable[[Sequence[str]], object] | None = None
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
    _forge_jobs: dict[str, dict[str, Any]] = field(default_factory=dict, init=False, repr=False)
    _forge_jobs_lock: Lock = field(default_factory=Lock, init=False, repr=False)
    _forge_simulation_lock: Lock = field(default_factory=Lock, init=False, repr=False)
    _follow_up_reader: Any = field(default=None, init=False, repr=False)
    _conversation_lock: RLock = field(default_factory=RLock, init=False, repr=False)
    # The periodic executor Mnemósine and personal agents share (agent_activation): one thread,
    # one stop, one provider halt; each pass keeps its own lock, registry and records.
    _mnemosyne_tick_lock: Lock = field(default_factory=Lock, init=False, repr=False)
    _activation_tick_lock: Any = field(default_factory=Lock, init=False, repr=False)
    _periodic_stop: Event = field(default_factory=Event, init=False, repr=False)
    _periodic_halted: str | None = field(default=None, init=False, repr=False)
    _periodic_executor_on: bool = field(default=False, init=False, repr=False)

    def execute_product(
        self,
        user_request: str,
        request_id: str | None = None,
        conversation_id: str | None = None,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
        addressed_agent: str | None = None,
        origin_note_id: str | None = None,
        confirmed_reference: Mapping[str, Any] | None = None,
        attachments: Sequence[str] = (),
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
        if addressed_agent is not None and (
            # An explicit @ selection is a permission check on data, never a semantic route:
            # the agent must be one this person may address (a native agent, or one of their
            # own saved agents, #203), in a queued conversation.
            (
                addressed_agent not in conversation_agents.addressable_agents(actor)
                and self._own_agent(actor, addressed_agent) is None
            )
            or self.operation_queue is None
            or conversation_id is None
        ):
            raise conversation_agents.AddressedAgentError("addressed agent is not available")
        origin_note = (
            self._origin_note(origin_note_id, conversation_id)
            if origin_note_id is not None
            else None
        )
        attachments = self._checked_attachments(attachments, conversation_id)
        store: LocalDeliveryResultStore | None = None
        fingerprint: str | None = None
        if request_id is not None:
            if self.conversation_root_resolver is None:
                raise ValueError("conversation root resolver is unavailable")
            store = LocalDeliveryResultStore(
                self.conversation_root_resolver.resolve(actor) / "delivery-results"
            )
            if conversation_id == mnemosyne.THREAD_ID:
                # Writing in Mnemósine's thread answers her waiting messages (27/12/2026).
                self._mnemosyne_thread_reply(
                    self.conversation_root_resolver.resolve(actor), request_id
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
        if confirmed_reference is not None:
            # A creation confirmed in the notes view is an ordinary queued WRITE with its own
            # evidence; it is not a conversation turn and never continues a clarification.
            if self.operation_queue is None or request_id is None:
                raise ValueError("confirmed reference creation requires the operation queue")
            return self._execute_queued_product(
                user_request,
                request_id,
                None,
                actor,
                authenticated_actor is not None or external_principal is not None,
                confirmed_reference=confirmed_reference,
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
                    addressed_agent=addressed_agent,
                    origin_note=origin_note,
                    attachments=attachments,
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
                addressed_agent=addressed_agent,
                origin_note=origin_note,
                attachments=attachments,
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
        *,
        addressed_agent: str | None = None,
        origin_note: Mapping[str, str] | None = None,
        confirmed_reference: Mapping[str, Any] | None = None,
        attachments: Sequence[str] = (),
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
        # The person's own agents for this conversation (#203), read before the conversation
        # lock (a scope reads the notes): data the single agent weighs, never a route.
        personal_line, personal_names = None, None
        if conversation_id is not None and self.conversation_root_resolver is not None:
            personal_root = self.conversation_root_resolver.resolve(actor)
            personal_names = self._personal_labels(personal_root)
            if not addressed_agent and personal_names:
                personal_line = conversation_agents.candidates_line(
                    self._personal_candidates(personal_root, conversation_id, origin=origin_note)
                )
        with condition:
            replay = store.load(request_id, fingerprint)
            if replay is not None:
                return {**replay, "delivery_replayed": True}
            if self._queue_failure is not None:
                raise OperationQueueError(self._queue_failure)
            # Capture only the conversation evidence available at receipt, not future turns.
            with self._conversation_lock:
                if origin_note is not None and conversation_id is not None:
                    # The thread remembers the note it was opened from before its context is
                    # captured, so this first request already has it.
                    note_origins.bind_origin(
                        self.conversation_root_resolver.resolve(actor),
                        conversation_id,
                        origin_note,
                        now=_current_time()["timestamp"],
                        workspace=self.queue_workspace,
                    )
                conversation = (
                    self._conversation_store(actor, conversation_id)
                    if conversation_id is not None
                    else None
                )
                context = (
                    _planner_context(
                        self.conversation_root_resolver.resolve(actor),
                        conversation_id,
                        conversation,
                        request_id,
                        self.queue_workspace,
                        personal_line,
                        personal_names,
                    )
                    if conversation
                    else list(confirmed_reference.get("context", ()))
                    if confirmed_reference is not None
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
                        **({"addressed_agent": addressed_agent} if addressed_agent else {}),
                        **({"origin_note_id": origin_note["note_id"]} if origin_note else {}),
                        **({"attachments": list(attachments)} if attachments else {}),
                        **(
                            {
                                "confirmed_reference": {
                                    k: v for k, v in confirmed_reference.items() if k != "context"
                                }
                            }
                            if confirmed_reference is not None
                            else {}
                        ),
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
                        addressed_agent=receipt.get("addressed_agent"),
                        attachments=receipt.get("attachments") or None,
                    )
                    if receipt.get("addressed_agent") == conversation_agents.ODYSSEY:
                        # «@Hermes» takes the conversation back from another agent, exactly as
                        # the existing «back to Hermes» control does (its bound draft stays).
                        self._address_odyssey(actor, conversation_id)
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
                    response = self._agent_handoff(
                        actor, conversation_id, request_id, message, response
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
                                    addressed_agent=receipt.get("addressed_agent"),
                                    attachments=receipt.get("attachments") or None,
                                )
                        prepared, evidence = self.prepare_queued(receipt)
                        if preparation_id in self._queue_timings:
                            self._queue_timings[preparation_id]["preparation_finished_at"] = (
                                self.monotonic()
                            )
                        if prepared is None:
                            # A technical provider rejection keeps its own reason so the
                            # thread can say why nothing was done; anything else stays generic.
                            reason = (
                                evidence.get("failure_reason")
                                if isinstance(evidence, Mapping)
                                else None
                            )
                            queue.fail_preparation(
                                workspace,
                                preparation_id,
                                reason
                                if reason in PROVIDER_FAILURE_REASONS
                                else "PLANNER_PREPARATION_FAILED",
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
                self._keep_reference_creations(receipt, response)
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
        # Live activity (started, then finished) advances the sequence too, so a client that
        # keeps only newer snapshots shows each observed step while the status stays the same.
        activity_count = sum(1 + (entry.get("outcome") != "started") for entry in observed_activity)
        sequence = (
            (list(status_progress).index(status) + 1) * 1000
            + completed_units * 100
            + call_count
            + activity_count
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
                delivery_result = self._agent_handoff(
                    actor,
                    receipt.get("conversation_id"),
                    request_id,
                    receipt["message"],
                    self._queued_response(request_id, state, queue_id=queue_id),
                )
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
            iris = {
                **_iris_presentation_fields(response),
                **_personal_presentation_fields(response),
            }
            if (proposal is not None or demos is not None or iris) and isinstance(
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
                        **iris,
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
                # Keep each unit's Core-confirmed note effects (facts, property changes) when
                # every unit recorded them; otherwise the membership-only snapshot as before.
                unit_snapshots = [result.get("note_result_snapshot") for _op, result in results]
                merged_effects = None
                if all(
                    isinstance(item, Mapping) and item.get("version") == 3
                    for item in unit_snapshots
                    if item is not None
                ):
                    merged_effects = merge_note_effects(
                        [note for item in unit_snapshots if item for note in item["notes"]]
                    )
                try:
                    response["note_result_snapshot"] = affected_notes_snapshot(
                        tuple(dict.fromkeys(affected)),
                        _current_time()["timestamp"],
                        merged_effects,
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
                    presentation.update(_iris_presentation_fields(result))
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

    def _forge_job_view(self, draft: Mapping[str, Any]) -> dict[str, Any]:
        """Expose a running or finished schema-evolution turn of this draft, if any."""
        with self._forge_jobs_lock:
            job = self._forge_jobs.get(str(draft.get("draft_id")))
            if job is None:
                return {}
            return {"job": {"state": job["state"], "events": list(job["events"][-20:])}}

    def _forge_loaded(self, workspace: str, actor: str, draft: dict[str, Any]) -> dict[str, Any]:
        """Pair a draft with its turn state; a finished turn always comes with its final draft.

        A schema-evolution draft also names its conversation thread and gives each entry the
        request ID of its turn. A last user entry with no turn running was interrupted (for
        example by a service restart): the page offers to retry that same turn.
        """
        view = self._forge_job_view(draft)
        if view and view["job"]["state"] != "running":
            draft = self.forge_repository.get(workspace, actor, str(draft["draft_id"]))
        if concrete_scope(draft["scope"]).get("kind") != "evolve":
            return draft | view | {"kind": "forge_load"}
        history = forge_threads.with_request_ids(draft["history"])
        if not view and history and history[-1].get("role") == "user":
            view = {"job": {"state": "interrupted", "events": []}}
        extra = {
            "history": history,
            "conversation_state": forge_threads.conversation_state(history),
        }
        root = self._hefesto_root(actor)
        if root is not None:
            extra["conversation_id"] = forge_threads.ensure_thread(
                root, draft | {"history": history}, now=_forge_now()
            )
        return draft | extra | view | {"kind": "forge_load"}

    def _hefesto_list_state(self, actor: str, item: dict[str, object]) -> None:
        """Name a Hefesto conversation's own state in the list (its turns keep theirs)."""
        draft_id = forge_threads.draft_id_of(str(item.get("conversation_id", "")))
        if draft_id is None or self.forge_repository is None:
            return
        try:
            draft = self.forge_repository.get(self.queue_workspace, str(actor), draft_id)
        except Exception:
            return
        item["conversation_state"] = forge_threads.conversation_state(
            list(draft.get("history", ()))
        )

    def _review_operation(
        self, actor: str, operation: str, payload: Mapping[str, object]
    ) -> dict[str, object]:
        """«Review result» threads: open one, load it with its case, close or reopen it.

        Everything is read from and written to this actor's own conversation root; the reviewed
        conversation and the vault are never changed, and no AI runs here.
        """
        shapes = {
            "review_open": {"request_id", "conversation_id"},
            "review_load": {"conversation_id"},
            "review_state": {"conversation_id", "state"},
        }
        if (
            operation not in shapes
            or set(payload) != shapes[operation]
            or not all(isinstance(value, str) and value for value in payload.values())
        ):
            raise ValueError("Review payload is invalid")
        if self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        workspace = self.queue_workspace
        now = _current_time()["timestamp"]
        with self._conversation_lock:
            root = self.conversation_root_resolver.resolve(actor)
            try:
                if operation == "review_open":
                    review_threads.open_review(
                        root,
                        request_id=str(payload["request_id"]),
                        source_conversation_id=str(payload["conversation_id"]),
                        now=now,
                        workspace=workspace,
                    )
                    conversation_id = review_threads.review_id(
                        str(payload["conversation_id"]), str(payload["request_id"])
                    )
                elif operation == "review_state":
                    conversation_id = str(payload["conversation_id"])
                    review_threads.set_state(
                        root, conversation_id, str(payload["state"]), now=now, workspace=workspace
                    )
                else:
                    conversation_id = str(payload["conversation_id"])
                view = review_threads.load_review(root, conversation_id, workspace=workspace)
            except (review_threads.ReviewError, ConversationError) as error:
                raise ValueError("Review is unavailable") from error
        return {"kind": operation, "review": view}

    def _record_forge_decision(
        self, actor: str, draft_id: str, expected_revision: int, decision: str
    ) -> dict[str, Any]:
        """Record one explicit decision in a schema-evolution conversation (never inferred)."""
        workspace = self.queue_workspace
        draft = self.forge_repository.get(workspace, actor, draft_id)
        if concrete_scope(draft["scope"]).get("kind") != "evolve":
            raise ForgeError("decisions apply only to a schema-evolution conversation")
        entry = {
            "role": "decision",
            "decision": decision,
            "request_id": f"hefesto-decision-{expected_revision}",
        }
        updated = self.forge_repository.update(
            workspace, actor, draft_id, expected_revision, draft["document"], entry
        )
        self._hefesto_say(actor, updated, entry)
        return updated

    def _follow_up_facts_reader(self) -> FactReferenceReader | None:
        repository = getattr(self.notes_service, "repository", None)
        index_path = getattr(getattr(self.notes_service, "context_index", None), "path", None)
        if repository is None or index_path is None:
            return None
        if self._follow_up_reader is None:
            self._follow_up_reader = FactReferenceReader(repository, index_path)
        return self._follow_up_reader

    def _agent_follow_up(
        self,
        actor: str,
        root: Path,
        conversation_id: str,
        *,
        review_state: object = None,
        offer_pending: bool = False,
    ) -> str | None:
        """What a conversational agent's own, recorded state says about the follow-up.

        A review stays pending until the person closes it. A Hefesto draft stays pending while
        it awaits validation or a decision about an example; its own conversation closes only
        by the person's decision. A guide answer offering a next step stays pending until the
        person takes it or writes again. Nothing here is inferred from text.
        """
        if review_state in {"open", "closed"}:
            return "closed" if review_state == "closed" else "pending"
        if conversation_id == mnemosyne.THREAD_ID:
            # Mnemósine's thread waits for the person while a message is unread or a question
            # of hers is open; the person may still close it (explicit close marker).
            view = self._mnemosyne_thread_view(root)
            if view is not None:
                return "pending" if view["unread"] or view["awaiting"] else "resolved"
        try:
            agent = conversation_agents.read_state(root, conversation_id, self.queue_workspace)
        except conversation_agents.ConversationAgentError:
            agent = {"agent": conversation_agents.ODYSSEY, "draft_id": None}
        draft_id = agent.get("draft_id")
        if isinstance(draft_id, str) and draft_id and self.forge_repository is not None:
            try:
                draft = self.forge_repository.get(self.queue_workspace, actor, draft_id)
            except Exception:
                draft = None
            if draft is not None and concrete_scope(draft["scope"]).get("kind") == "evolve":
                state = forge_threads.conversation_state(list(draft.get("history", ())))
                if state in {"pending_validation", "example_pending"}:
                    return "pending"
                if state == "closed" and forge_threads.draft_id_of(conversation_id):
                    return "closed"
                return None
        if offer_pending:
            return "pending"
        return None

    def _mnemosyne_thread_view(self, root: Path) -> dict[str, Any] | None:
        if not mnemosyne._state_path(root, self.queue_workspace).is_file():
            return None
        try:
            return mnemosyne.thread_view(mnemosyne.load_state(root, self.queue_workspace))
        except (OSError, ValueError, KeyError):
            return None

    def _attach_follow_up(
        self, actor: str, root: Path, items: Sequence[tuple[dict[str, Any], Mapping[str, Any]]]
    ) -> None:
        """Give each listed or loaded conversation its follow-up view (counts, no text)."""
        reader = self._follow_up_facts_reader()
        facts = {str(item["conversation_id"]): inputs["facts"] for item, inputs in items}
        written = any(item.occurrences for item in facts.values())
        try:
            # Without the notes the facts cannot be read again: never claim they are resolved.
            pending = reader.pending(facts) if reader is not None else (None if written else {})
        except (sqlite3.Error, OSError):
            pending = None
        for item, inputs in items:
            conversation_id = str(item["conversation_id"])
            agent_state = self._agent_follow_up(
                actor,
                root,
                conversation_id,
                review_state=(item.get("review") or {}).get("state"),
                offer_pending=bool(inputs.get("offer_pending")),
            )
            follow_inputs = FollowUpInputs(
                last_status=inputs.get("status"),
                user_turns=int(inputs["user_turns"]),
                agent_state=agent_state,
                closed_at_user_turns=inputs.get("closed_at_user_turns"),
            )
            view = derive_follow_up(
                follow_inputs,
                inputs["facts"],
                PendingReferences()
                if pending is None
                else pending.get(conversation_id, PendingReferences()),
            )
            if pending is None and view["state"] == "resolved":
                view["state"] = "unknown"  # the index could not be read: do not claim resolved
            item["follow_up"] = view

    def _olimpo_operation(
        self, actor: str, operation: str, payload: Mapping[str, object]
    ) -> dict[str, object]:
        """Personal agents, Gaia's drafts and each agent's memory (Olimpo phase 2).

        Everything is in the actor's own root and workspace; nothing runs an agent, calls a
        specialist or touches the vault. Payloads are checked exactly; errors change nothing.
        """
        shape = OLIMPO_OPERATIONS[operation]
        if not set(payload) <= shape[0] | shape[1] or not shape[0] <= set(payload):
            raise ValueError("Olimpo payload is invalid")
        if self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        now = _current_time()["timestamp"]
        workspace = self.queue_workspace
        with self._conversation_lock:
            root = self.conversation_root_resolver.resolve(actor)
            try:
                if operation.startswith("agent_chat_"):
                    return self._agent_chat(actor, root, workspace, operation, dict(payload), now)
                if operation == "agent_space":
                    return self._agent_space(actor, root, workspace, str(payload["agent_id"]))
                if operation == "agent_instance":
                    return self._agent_instance(root, workspace, dict(payload), now)
                if operation == "agent_types":
                    return self._agent_types(actor, root, workspace, payload, now)
                if operation == "agent_activation":
                    return self._activation_settings(actor, root, workspace, payload, now)
                return self._olimpo_apply(root, workspace, operation, dict(payload), now)
            except (
                personal_agents.PersonalAgentError,
                agent_memory.AgentMemoryError,
                agent_chat.AgentChatError,
            ) as error:
                raise ValueError(str(error)) from error

    def _agent_reminder_executor(
        self, actor_id: str, agent_id: str
    ) -> Callable[..., Mapping[str, Any]]:
        """The existing idempotent reminder executor, authored by this person's agent."""
        if self.reminder_service is None:
            raise ValueError("reminders are unavailable")
        service = self.reminder_service

        def execute(
            fields: Mapping[str, Any],
            key: str,
            operation: str = "create",
            reminder_id: str | None = None,
        ) -> Mapping[str, Any]:
            return service.execute_action(
                ReminderAction(operation, dict(fields), reminder_id=reminder_id),
                key,
                f"{actor_id}/agent:{agent_id}",
            )

        return execute

    def _agent_space(
        self, actor_id: str, root: Path, workspace: str, agent_id: str
    ) -> dict[str, object]:
        """Compose an agent's declarative space from existing read services (Quirón v1).

        Each section reuses a view the person already has (Hades, Cronos, reminders, the agent's
        memory, Iris widgets) for the person's own account. Showing a section grants the agent
        nothing: its permissions stay as consented. A section that cannot be read says so.
        """
        agent = personal_agents.get_agent(root, workspace, agent_id)
        schema_types = (
            {item["id"]: item for item in self.notes_service.schema.get("types", [])}
            if self.notes_service
            else {}
        )
        # A role the person chose to serve with an existing type (``type_bindings``) reads that
        # type; a role neither present nor chosen is named missing (prepared with Hefesto).
        served = _role_server(agent, schema_types)
        # #177: an instance with a scope shows only its root and the notes linked to it.
        scope = self._instance_scope(agent)
        in_scope = (
            None
            if scope is None
            else [*([scope["root"]] if scope.get("root") is not None else []), *scope["members"]]
        )
        scope_unreadable = scope is not None and scope["state"] in {
            "unavailable",
            "root_unavailable",
        }

        sections: list[dict[str, object]] = []
        for section in agent.get("space") or []:
            out: dict[str, object] = {key: section[key] for key in ("kind", "id", "title")}
            try:
                if section["kind"] == "notes":
                    if self.notes_service is None:
                        raise ValueError("Notes service is unavailable")
                    if scope_unreadable:
                        raise ValueError("the scope cannot be read now")
                    items: list[dict[str, object]] = []
                    present = list(
                        dict.fromkeys(t for t in map(served, section["types"]) if t is not None)
                    )
                    out["reused"] = any(
                        served(role) not in (None, role) for role in section["types"]
                    )
                    for type_id in present:
                        if in_scope is not None:
                            items.extend(
                                _summary_to_response(item)
                                for item in in_scope
                                if item.type == type_id
                            )
                            continue
                        page = self.notes_service.query(
                            mode="feed",
                            filters=[ContextFilter("type", "eq", type_id)],
                            sort="updated_desc",
                            page_size=40,
                        )
                        items.extend(_summary_to_response(item) for item in page.items)
                    group_by = section.get("group_by")
                    options: list[str] = []
                    for type_id in present:
                        for prop in schema_types[type_id].get("properties", []):
                            if prop.get("id") == group_by:
                                options = list(prop.get("constraints", {}).get("enum", []))
                    out.update(
                        types=present,
                        missing_types=[n for n in section["types"] if served(n) is None],
                        group_by=group_by if options else None,
                        group_options=options,
                        items=items,
                    )
                elif section["kind"] == "schedule":
                    if self.calendar_service is None:
                        raise ValueError("Calendar service is unavailable")
                    if scope_unreadable:
                        raise ValueError("the scope cannot be read now")
                    clock = _current_time()
                    listing = self.calendar_service.actionable(
                        datetime.fromisoformat(clock["timestamp"]), clock["timezone"]
                    )
                    out["items"] = [
                        {
                            "id": item.note_id,
                            "note_id": item.note_id,
                            "note_type": item.note_type,
                            "name": item.name,
                            "status": item.status,
                            "deadline": item.deadline,
                            "target_date": item.target_date,
                            "overdue": item.overdue,
                        }
                        for item in [*listing.overdue, *listing.open]
                        if in_scope is None or item.note_id in {note.id for note in in_scope}
                    ][:30]  # fmt: skip
                elif section["kind"] == "reminders":
                    out["items"] = [
                        {key: row.get(key) for key in ("id", "text", "next_fire_at", "status")}
                        for row in self._agent_own_reminders(actor_id, agent_id)
                        if row.get("status") == "active"
                    ][:20]
                elif section["kind"] == "memory":
                    kinds = set(section.get("kinds") or [])
                    entries = agent_memory.load(root, workspace, agent_id)["entries"]
                    out["items"] = [
                        {key: item.get(key) for key in ("id", "kind", "text", "updated_at")}
                        for item in entries
                        if item.get("status") == "active"
                        and (not kinds or item.get("kind") in kinds)
                    ][:20]
                elif section["kind"] == "insights":
                    if self.insights_service is None:
                        raise ValueError("Insights are unavailable")
                    wanted = set(section.get("widget_ids") or [])
                    board = self.insights_service.execute("dashboard", {}, resolved_actor=actor_id)
                    out["widgets"] = [
                        widget for widget in board.get("widgets", []) if widget.get("id") in wanted
                    ]
            except (ValueError, OSError, KeyError) as error:
                out["unavailable"] = True
                out["reason"] = str(error)[:120]
            sections.append(out)
        self._relate_space_sections(agent.get("space") or [], sections, schema_types)
        result: dict[str, object] = {
            "kind": "agent_space",
            "agent_id": agent_id,
            "sections": sections,
        }
        if scope is not None:
            result["scope"] = _scope_view(scope)
        return result

    # Instances and their scope (#177) -------------------------------------------------------

    def _attach_agent_threads(self, root: Path, conversations: Sequence[dict[str, Any]]) -> None:
        """Name each personal agent's thread by its instance (#177): archetype and scope."""
        refs = {
            id(item): ref
            for item in conversations
            if (ref := agent_chat.thread_ref(item.get("conversation_id"))) is not None
        }
        if not refs:
            return
        try:
            agents = {
                a["agent_id"]: a for a in personal_agents.list_agents(root, self.queue_workspace)
            }
        except personal_agents.PersonalAgentError:
            return
        labels = self._instance_names(list(agents.values()), _display_language(root, None))
        for item in conversations:
            ref = refs.get(id(item))
            if ref is None or ref[0] not in agents:
                continue
            item["agent_thread"] = {
                "agent_id": ref[0],
                "number": ref[1],
                "template_id": agents[ref[0]].get("template_id"),
                **labels.get(ref[0], {"label": "", "scope_label": ""}),
            }

    def _scope_also(self, agent: Mapping[str, Any]) -> list[dict[str, str]]:
        """The template's extra relations, its roles read through the person's bindings."""
        declared = _template_scope(agent)
        if declared is None:
            return []
        served = _role_server(agent, self._schema_types())
        rows = []
        for row in declared["also"]:
            on, kind = served(row["on"]), served(row["type"])
            if on is not None and kind is not None:
                rows.append({**row, "on": on, "type": kind})
        return rows

    def _instance_scope(self, agent: Mapping[str, Any]) -> dict[str, Any] | None:
        """None without a scope (the whole account, as before #177); else root and members.

        Core reads it on every use from the NoteSchema's declared relations (nothing stored).
        """
        scope = agent.get("scope")
        if scope is None:
            return None
        if scope.get("root") is None or self.notes_service is None:
            state = "pending" if scope.get("root") is None else "unavailable"
            return {"state": state, "root": None, "members": [], "excluded": [], "omitted": 0}
        try:
            return self.notes_service.reference_scope(
                scope["root"],
                also=self._scope_also(agent),
                exclude=scope.get("exclude") or [],
                limit=SCOPE_LIMIT,
            )
        except (NotesQueryError, OSError):
            # Only the notes index itself failed (reference_scope reads just what the scope
            # reaches): nothing is known of the root, so it is kept and never offered for
            # replacement (#191).
            return {"state": "unavailable", "root": None, "members": [], "excluded": [],
                    "omitted": 0}  # fmt: skip

    def _root_types(self, agent: Mapping[str, Any]) -> list[str]:
        declared = _template_scope(agent)
        if declared is None:
            return []
        served = _role_server(agent, self._schema_types())
        return list(dict.fromkeys(t for t in map(served, declared["root_types"]) if t))

    def _check_scope_root(self, agent: Mapping[str, Any], scope: Mapping[str, Any] | None) -> None:
        """A chosen root exists and is a note of a type the template accepts as root."""
        if scope is None or scope.get("root") is None:
            if scope is not None and not self._root_types(agent):
                raise ValueError("this agent has no scope")
            return
        if self.notes_service is None:
            raise ValueError("Notes service is unavailable")
        found = self.notes_service.scope_notes([scope["root"]])[scope["root"]]
        if found is None:
            raise ValueError("the scope root is not an available note")
        if found.type not in self._root_types(agent):
            raise ValueError("the scope root is not of a type this agent follows")

    def _instance_names(
        self, agents: Sequence[Mapping[str, Any]], language: str
    ) -> dict[str, dict[str, str]]:
        """Each instance's label and scope part; only the roots' own notes are read for it, as
        the scope reads them (``scope_notes``): a root that cannot be read never hides another
        instance's name, and nothing else in the vault is read (#191)."""
        roots = [a["scope"]["root"] for a in agents if (a.get("scope") or {}).get("root")]
        names: dict[str, str] = {}
        if roots and self.notes_service is not None:
            try:
                found = self.notes_service.scope_notes(roots)
            except (NotesQueryError, OSError):  # the index itself: no label names its root
                found = {}
            names = {note_id: item.name for note_id, item in found.items() if item is not None}
        return personal_agents.instance_names(agents, names, language)

    def _agent_names(
        self, root: Path, workspace: str, agent_id: str, language: str | None = None
    ) -> dict[str, str]:
        agents = personal_agents.list_agents(root, workspace)
        found = self._instance_names(agents, _display_language(root, language))
        return found.get(agent_id, {"label": "", "scope_label": ""})

    def _agent_instance(
        self, root: Path, workspace: str, payload: Mapping[str, Any], now: str
    ) -> dict[str, object]:
        """Read or set one instance's alias, scope and preferences; ``candidates`` lists
        possible roots."""
        agent_id = str(payload["agent_id"])
        agent = personal_agents.get_agent(root, workspace, agent_id)
        language = _display_language(root, payload.get("language"))
        changes = {key: payload[key] for key in ("alias", "scope", "preferences") if key in payload}
        if "preferences" in changes:
            offered = agent_templates.preferences(agent, language)
            if offered is None:
                raise ValueError("this agent offers no preferences")
            # Saving the default unchanged keeps the instance on the template's default.
            if isinstance(changes["preferences"], str) and (
                changes["preferences"].strip() == offered["default"]
            ):
                changes["preferences"] = None
        if changes:
            checked = personal_agents.check_instance(**changes)
            if "scope" in checked:
                self._check_scope_root(agent, checked["scope"])
            agent = personal_agents.set_instance(
                root, workspace, agent_id, payload.get("expected_revision"), now=now, **changes
            )
        result: dict[str, object] = {
            "kind": "agent_instance",
            "agent": personal_agents.public_agent(personal_agents.presented(agent, language)),
            **self._agent_names(root, workspace, agent_id, language),
            "root_types": self._root_types(agent),
            "preferences": agent_templates.preferences(agent, language),
        }
        scope = self._instance_scope(agent)
        result["scope"] = _scope_view(scope) if scope is not None else None
        if payload.get("candidates") is True:
            result["candidates"], result["candidates_unreadable"] = self._scope_candidates(agent)
            # #190: a root still to choose is offered the goal this instance's confirmed request
            # had Hermes create (a recorded effect, never inferred); the person decides.
            listed = result["candidates"]
            stored = agent.get("scope")
            if listed and stored is not None and stored.get("root") is None:
                created = self._delegated_created_notes(root, workspace, agent_id)
                result["suggested_root"] = next(
                    (row for note_id in created for row in listed if row["id"] == note_id), None
                )
        return result

    @staticmethod
    def _delegated_created_notes(root: Path, workspace: str, agent_id: str) -> list[str]:
        """Notes created in the conversations this instance's accepted requests opened, newest
        first: read from each turn's recorded effects (``note_result_snapshot``), no AI."""
        journal = agent_chat.load_journal(root, workspace, agent_id)
        created: list[str] = []
        for row in reversed(journal["proposals"]):
            conversation_id = row.get("conversation_id")
            if row.get("kind") != "delegation" or row.get("status") != "accepted":
                continue
            if not isinstance(conversation_id, str):
                continue
            try:
                turns = LocalConversationStore(root, conversation_id).load_main_page(limit=20)
            except ConversationError:
                continue
            for turn in reversed(turns["turns"]):
                snapshot = turn.get("note_result_snapshot")
                if turn.get("role") != "assistant" or not isinstance(snapshot, dict):
                    continue
                for note in snapshot.get("notes") or ():
                    if note.get("change") == "created" and note.get("note_id") not in created:
                        created.append(note["note_id"])
        return created

    def _scope_candidates(
        self, agent: Mapping[str, Any]
    ) -> tuple[list[dict[str, object]] | None, int]:
        """The person's notes that may be this instance's root, newest first, and how many could
        not be read now (left out: an invalid note never blocks activating or changing a root).
        ``None`` when they cannot be listed at all (no index): the page says so, rather than
        that the person has none (#191 final review)."""
        if self.notes_service is None:
            return None, 0
        rows: list[dict[str, object]] = []
        unreadable = 0
        for type_id in self._root_types(agent):
            try:
                items, skipped = self.notes_service.readable_of_type(type_id, 40)
            except (NotesQueryError, OSError):
                return None, 0
            unreadable += skipped
            rows.extend({"id": i.id, "name": i.name, "type": i.type} for i in items)
        return rows, unreadable

    def _scope_context(self, agent: Mapping[str, Any]) -> dict[str, Any] | None:
        """What the agent receives of its scope (only with ``notes.read``; see turn_context)."""
        if agent["permissions"].get("notes.read", {}).get("mode", "off") == "off":
            return None
        scope = self._instance_scope(agent)
        if scope is None:
            return None
        view = _scope_view(scope, SCOPE_CONTEXT_NOTES)
        return {
            key: view[key]
            for key in ("state", "root", "notes", "excluded", "omitted", "unreadable", "reason")
            if key in view
        }

    def _agent_threads(self, root: Path, agent_id: str) -> list[dict[str, object]]:
        """The instance's existing threads, by number (#177)."""
        rows = []
        for index in range(1, agent_chat.MAX_THREADS + 1):
            conversation_id = agent_chat.thread_id(agent_id, index)
            if LocalConversationStore(root, conversation_id)._main_directory().exists():
                rows.append({"conversation_id": conversation_id, "number": index})
        return rows

    def _relate_space_sections(
        self,
        space: Sequence[Mapping[str, Any]],
        sections: list[dict[str, object]],
        schema_types: Mapping[str, Mapping[str, Any]],
    ) -> None:
        """Keep, in a section with ``related_to``, only the notes linked to those sections' notes.

        Linked: a note-valued property of either note names the other (structural, no AI).
        ``when: reused`` applies only when the section reads a type the person already had.
        The rest are counted (``unrelated``), never hidden silently. Sections are filtered in
        their order, each against what the sections it names show at that point.
        """
        if self.notes_service is None:
            return
        note_props = {
            type_id: [
                prop["id"]
                for prop in note_type.get("properties", [])
                if prop.get("value_type") in {"note", "array[note]"}
            ]
            for type_id, note_type in schema_types.items()
        }

        def targets(item: Mapping[str, Any]) -> set[str]:
            values = item.get("properties") or {}
            found: set[str] = set()
            for prop in note_props.get(str(item.get("type")), []):
                value = values.get(prop)
                for one in value if isinstance(value, list) else [value]:
                    if isinstance(one, str):
                        found.add(one)
            return found

        by_id = {str(out["id"]): out for out in sections}
        for config in space:
            relation = config.get("related_to")
            out = by_id.get(str(config["id"]))
            if not relation or out is None or out.get("unavailable"):
                continue
            if relation.get("when") == "reused" and not out.get("reused"):
                continue
            shown = list(out.get("items") or [])
            items = shown
            if config["kind"] == "schedule" and items:
                # Calendar rows carry no properties: read those notes' current summaries (one
                # grounded read; a 64-row page exceeded the query limit of 40 and failed the
                # whole space whenever the plan had a row, found 30/12 while testing #177).
                try:
                    found = self.notes_service.summaries([str(item["note_id"]) for item in items])
                except (NotesQueryError, OSError) as error:
                    # A row's note cannot be read now: this section says so, as a section that
                    # fails to load does, instead of failing the whole space (#191 review, P3).
                    out.pop("items", None)
                    out["unavailable"] = True
                    out["reason"] = str(error)[:120]
                    continue
                properties = {key: _summary_to_response(item) for key, item in found.items()}
                items = [{**item, **properties.get(str(item["note_id"]), {})} for item in items]
            others = [
                item
                for name in relation.get("sections", [])
                for item in (by_id.get(name) or {}).get("items") or []
            ]
            other_ids = {str(item.get("id")) for item in others}
            pointed = set().union(*(targets(item) for item in others)) if others else set()
            kept = [
                item
                for item in items
                if str(item.get("id")) in pointed or targets(item) & other_ids
            ]
            kept_ids = {str(item.get("id")) for item in kept}
            out["items"] = [item for item in shown if str(item.get("id")) in kept_ids]
            out["related_to"] = list(relation.get("sections", []))
            out["unrelated"] = len(items) - len(kept)

    def _schema_types(self) -> dict[str, dict[str, Any]]:
        schema = self.notes_service.schema if self.notes_service else self.canonical_schema
        return {item["id"]: item for item in (schema or {}).get("types", [])}

    def _agent_types(
        self, actor: str, root: Path, workspace: str, payload: Mapping[str, Any], now: str
    ) -> dict[str, object]:
        """The note types an agent's space needs and, on the person's gesture, their preparation.

        Read: each role ``present``, ``reused`` (an existing type the person chose) or
        ``missing``. ``bindings`` stores the person's choice of an existing type for a role.
        ``prepare``: a Hefesto schema-evolution draft with the template's definitions of the
        missing roles, opened in Hefesto's thread for review; nothing is published until the
        person approves and publishes it there (the ordinary Hefesto consent).
        """
        agent_id = str(payload["agent_id"])
        agent = personal_agents.get_agent(root, workspace, agent_id)
        schema_types = self._schema_types()
        language = str(
            payload.get("language") or LocalConversationStore.load_interface_language(root) or "es"
        )[:2]
        if "bindings" in payload:
            bindings = payload["bindings"]
            if not isinstance(bindings, Mapping) or any(
                value is not None
                and (value not in schema_types or schema_types[value].get("managed_by"))
                for value in bindings.values()
            ):
                raise ValueError("a role is served by an existing ordinary note type")
            agent = personal_agents.set_type_bindings(
                root, workspace, agent_id, payload.get("expected_revision"), now=now,
                bindings=dict(bindings),
            )  # fmt: skip
        bindings = dict(agent.get("type_bindings") or {})
        plan = agent_templates.type_plan(
            agent.get("space") or [], agent.get("template_id"), schema_types, bindings, language
        )
        result: dict[str, object] = {
            "kind": "agent_types",
            "agent_id": agent_id,
            "revision": agent["revision"],
            "types": plan,
        }
        missing = [row["id"] for row in plan if row["state"] == "missing" and row["preparable"]]
        if payload.get("prepare") is True and missing:
            result["draft"] = self._agent_types_draft(actor, agent, missing, bindings, language)
        return result

    def _agent_types_draft(
        self,
        actor: str,
        agent: Mapping[str, Any],
        missing: Sequence[str],
        bindings: Mapping[str, str],
        language: str,
    ) -> dict[str, str]:
        """One schema-evolution draft per agent, missing roles, choices and schema (idempotent)."""
        if self.forge_repository is None or self.canonical_schema is None:
            raise ValueError("Hefesto is unavailable")
        workspace = self.queue_workspace
        published = self.canonical_schema
        changes = agent_templates.evolve_changes(
            str(agent["template_id"]),
            missing,
            bindings,
            {row["id"]: row for row in published.get("types", ())},
        )
        try:
            candidate = compose_evolve_proposal(published, changes)
            validate_publish_compatibility(published, candidate)
        except ForgeError as error:
            raise ValueError(f"the template's types cannot be prepared: {error}") from error
        digest = hashlib.sha256(
            json.dumps(
                [agent["agent_id"], list(missing), dict(bindings), published],
                sort_keys=True,
                ensure_ascii=False,
            ).encode()
        ).hexdigest()
        draft_id = f"agent-types-{digest[:24]}"
        try:
            draft = self.forge_repository.get(workspace, actor, draft_id)
        except ForgeError:
            draft = self.forge_repository.create(
                workspace, actor, draft_id, published, {"kind": "evolve"}
            )
            names = ", ".join(
                agent_templates.type_name(str(agent["template_id"]), role, language)
                for role in missing
            )
            entry = {
                "role": "assistant",
                "text": _AGENT_TYPES_PROPOSAL.get(language, _AGENT_TYPES_PROPOSAL["en"]).format(
                    agent=agent.get("name", ""), types=names
                ),
                "explanation": "The agent's template defines these note types; nothing is "
                "published until the person approves and publishes this draft.",
                "outcome": "change",
                "assessment": "not_simulated",
                "changes": changes,
                "change_summary": _forge_change_summary(published, candidate),
                "simulations": [],
                "source": {"kind": "agent_template", "agent_id": agent["agent_id"]},
            }
            draft = self.forge_repository.update(
                workspace, actor, draft_id, int(draft["revision"]), candidate, entry
            )
        loaded = self._forge_loaded(workspace, actor, draft)
        return {
            "draft_id": draft_id,
            "conversation_id": str(
                loaded.get("conversation_id") or forge_threads.thread_id(draft_id)
            ),
            "state": "published" if draft.get("published_revision") else "draft",
        }

    def _agent_own_reminders(self, actor_id: str, agent_id: str) -> list[dict[str, Any]]:
        """The reminders this agent created for this person (created_by names both)."""
        if self.reminder_service is None:
            raise ValueError("reminders are unavailable")
        author = f"{actor_id}/agent:{agent_id}"
        listed = self.reminder_service.execute("list", {"status": "all"}, actor_id)["reminders"]
        return [row for row in listed if row.get("created_by") == author]

    # Mnemósine (native companion agent, 26/12/2026). Nothing runs for an account until its
    # person opts in; the periodic executor starts only with ODYSSEY_AGENT_ACTIVATIONS=1.
    def _mnemosyne_registry(self) -> Path:
        """The accounts that opted in (stable actor ids only); the executor visits no other."""
        if self.conversation_root_resolver is None:
            raise mnemosyne.MnemosyneError("Mnemósine is unavailable")
        return self.conversation_root_resolver.base / "mnemosyne-accounts.json"

    def _mnemosyne_accounts(self) -> list[str]:
        return agent_activation.read_accounts(self._mnemosyne_registry(), self.account_actor)

    def _register_mnemosyne(self, actor: str, enabled: bool) -> None:
        agent_activation.list_account(
            self._mnemosyne_registry(), actor, enabled, self.account_actor
        )

    def mnemosyne_tick(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """One pass over the opted-in accounts, one at a time; overlapping passes are skipped.

        A provider's quota rejection halts every periodic activation until restart (no retry,
        no other account): the person's quota is the provider's, not ours to work around.
        """
        return agent_activation.run_pass(
            self._mnemosyne_tick_lock,
            lambda: self._periodic_halted,
            self._halt_periodic,
            (
                (actor, lambda actor=actor: self.mnemosyne_activate(actor, now=now))
                for actor in self._mnemosyne_accounts()
            ),
        )

    def _halt_periodic(self, reason: str) -> None:
        self._periodic_halted = reason

    def start_periodic_executor(
        self, interval_seconds: float = 60.0, log: Callable[[str], None] | None = None
    ) -> Thread | None:
        """Mnemósine's and personal agents' passes on one thread, only behind
        ODYSSEY_AGENT_ACTIVATIONS=1 (off by default); only opted-in accounts are visited."""
        if os.environ.get("ODYSSEY_AGENT_ACTIVATIONS") != "1":
            return None
        self._periodic_executor_on = True
        return agent_activation.start_executor(
            self._periodic_stop,
            (
                ("mnemosyne", self.mnemosyne_tick),
                ("agent activation", self.personal_activation_tick),
            ),
            interval_seconds,
            log,
        )

    # Periodic follow-up of personal agents (Quirón v1, 28/12/2026; agent-autonomy.md §4–5).
    # The same executor as Mnemósine (agent_activation: opt-in registry, one pass at a time, claim
    # once, quota halts); its own registry and records.
    def _activation_registry(self) -> Path:
        if self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        return self.conversation_root_resolver.base / "agent-activation-accounts.json"

    def _activation_accounts(self) -> list[str]:
        return agent_activation.read_accounts(self._activation_registry(), self.account_actor)

    def _register_activation(self, actor: str, root: Path, workspace: str) -> None:
        """Keep the account listed while any of its agents has follow-up on, and only then."""
        active = any(
            (agent.get("activation") or {}).get("enabled")
            and agent["permissions"].get("agent.scheduled_activation", {}).get("mode")
            == "autonomous"
            for agent in personal_agents.list_agents(root, workspace)
        )
        agent_activation.list_account(
            self._activation_registry(), actor, active, self.account_actor
        )

    def _activation_settings(
        self, actor: str, root: Path, workspace: str, payload: Mapping[str, Any], now: str
    ) -> dict[str, object]:
        """The person's follow-up preferences for one agent and the next 14 days it implies."""
        agent_id = str(payload["agent_id"])
        if "activation" in payload:
            agent = personal_agents.set_activation(
                root,
                workspace,
                agent_id,
                payload.get("expected_revision"),
                now=now,
                activation=payload["activation"],
            )
            self._register_activation(actor, root, workspace)
        else:
            agent = personal_agents.get_agent(root, workspace, agent_id)
        activation = agent.get("activation") or {"enabled": False}
        granted = (
            agent["permissions"].get("agent.scheduled_activation", {}).get("mode") == "autonomous"
        )
        runs = agent_chat.load_journal(root, workspace, agent_id).get("activations", [])
        rows = (
            agent_activation.plan(
                agent_id, activation, runs, _now_for_mnemosyne(), horizon=timedelta(days=14)
            )
            if granted
            else []
        )
        offer = None
        if not granted:
            # The exact permission set the person would consent to (Core's digest, not the page's).
            offered = agent_capabilities.normalize_permissions(
                {
                    **agent["permissions"],
                    "agent.scheduled_activation": {
                        "mode": "autonomous",
                        "limits": {"max_per_week": 3},
                    },
                }
            )
            offer = {
                "permissions": offered,
                "permissions_digest": agent_capabilities.permissions_digest(offered),
                "autonomous": agent_capabilities.autonomous_capabilities(offered),
            }
        return {
            "kind": "agent_activation",
            "agent": personal_agents.public_agent(agent),
            "granted": granted,
            "consent_offer": offer,
            "steps": list(agent_activation.FREQUENCY_STEPS),
            "preview": [{"at": row.at, "status": row.status, "reason": row.reason} for row in rows],
            "runs": [
                {key: row.get(key) for key in ("at", "state", "outcome", "cost_usd")}
                for row in runs[-20:]
            ],
        }

    def personal_activate(
        self,
        actor: str,
        agent_id: str,
        *,
        now: datetime | None = None,
        responder: Any = None,
        force: bool = False,
    ) -> dict[str, Any]:
        """One scheduled turn of one personal agent, if one is due (or forced by a pilot).

        Only with the consented grant and the person's enabled preferences. The occurrence is
        claimed once before the model is called; inside the turn, every capability that changes
        the person's data is a proposal (D3); an agent with nothing to say stays silent.
        """
        from odyssey_core.cost_estimate import call_cost, load_pricing

        if self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        root = self.conversation_root_resolver.resolve(actor)
        workspace = self.queue_workspace
        moment = now or _now_for_mnemosyne()
        language = (LocalConversationStore.load_interface_language(root) or "es")[:2]
        with self._conversation_lock:
            agent = personal_agents.get_agent(root, workspace, agent_id)
            grant = agent["permissions"].get("agent.scheduled_activation", {"mode": "off"})
            activation = agent.get("activation") or {"enabled": False}
            if grant.get("mode") != "autonomous" or not activation.get("enabled"):
                return {"outcome": "disabled"}
            local = moment.astimezone(ZoneInfo(activation["timezone"]))
            clock = {
                "timestamp": local.isoformat(),
                "date": local.date().isoformat(),
                "time": local.strftime("%H:%M"),
                "timezone": activation["timezone"],
            }
            journal = agent_chat.load_journal(root, workspace, agent_id)
            runs = list(journal.get("activations", []))
            due = next(
                (row for row in agent_activation.plan(agent_id, activation, runs, moment,
                                                      horizon=timedelta(0)) if row.status == "due"),
                None,
            )  # fmt: skip
            if due is None and not force:
                return {"outcome": "not_due"}
            key = due.key if due is not None else agent_activation.activation_key(agent_id, moment)
            at = due.at if due is not None else moment.isoformat()
            if any(row["key"] == key for row in runs):
                return {"outcome": "not_due", "key": key}
            previous = next(
                (row["at"] for row in reversed(runs) if row.get("state") == "done"), None
            )
            runs.append(
                {"key": key, "at": at, "state": "claimed", "started_at": moment.isoformat()}
            )
            journal["activations"] = runs[-200:]
            agent_chat._save_journal(root, workspace, journal)
            limited = {**agent, "permissions": _proposals_only(agent["permissions"])}
            agent_chat.ensure_thread(root, agent, now=moment.isoformat(), language=language)
            context, reader, own_reminders = self._personal_turn_context(
                actor, root, workspace, limited, journal, message="", language=language,
                clock=clock, trigger={"kind": "schedule", "at": at, "previous_run": previous},
            )  # fmt: skip
        model = responder or self.personal_agent_responder
        outcome: dict[str, Any] = {"key": key}
        try:
            if model is None:
                raise ValueError("personal agents are unavailable")
            response = (
                model.respond(context, reader) if reader is not None else model.respond(context)
            )
            usage = getattr(model, "last_usage", None) or {}
            cost = call_cost(getattr(model, "model", None), usage, load_pricing() or {}) or 0.0
        except Exception as error:  # noqa: BLE001 - recorded by type; quota halts the executor
            reason = provider_failure_reason(error)
            outcome.update(outcome="error", error=reason or type(error).__name__)
            response, cost = None, 0.0
        request_id = "agent-act-" + hashlib.sha256(key.encode()).hexdigest()[:24]
        with self._conversation_lock:
            result = None
            if response is not None:
                result = agent_chat.apply_turn(
                    root,
                    workspace,
                    limited,
                    request_id=request_id,
                    message=None,
                    response=response,
                    language=language,
                    now=moment.isoformat(),
                    timezone=clock["timezone"],
                    local_date=clock["date"],
                    execute_reminder=self._agent_reminder_executor(actor, agent_id),
                    reads=reader.calls if reader is not None else (),
                    own_reminders=own_reminders or (),
                    consult_iris=self._agent_iris_consultant(actor),
                    silent_ok=True,
                )
                proposed = any(row.get("outcome") == "proposed" for row in result["outcomes"])
                outcome["outcome"] = (
                    "silent" if result.get("silent") else "proposal" if proposed else "message"
                )
            journal = agent_chat.load_journal(root, workspace, agent_id)
            for row in journal.get("activations", []):
                if row["key"] == key:
                    row.update(
                        state="done",
                        outcome=outcome["outcome"],
                        cost_usd=round(float(cost), 6),
                        finished_at=_now_for_mnemosyne().isoformat(),
                        **({"error": outcome["error"]} if "error" in outcome else {}),
                    )
            agent_chat._save_journal(root, workspace, journal)
        if result is not None and not result.get("silent"):
            emitter = (
                (self.web_push or {}).get("emitter") if isinstance(self.web_push, dict) else None
            )
            if emitter is not None and (self.account_actor is None or actor == self.account_actor):
                try:
                    emitter.send_agent_message(
                        actor, agent_chat.speaker_id(agent_id), request_id, result["answer"],
                        title=self._agent_names(root, workspace, agent_id)["label"] or None,
                        conversation_id=agent_chat.thread_id(agent_id),
                    )  # fmt: skip
                except Exception:  # noqa: BLE001 - a push failure never undoes the message
                    outcome["push"] = "failed"
        return outcome

    def personal_activation_tick(self, now: datetime | None = None) -> list[dict[str, Any]]:
        """One pass over the listed accounts and their agents, one turn at a time."""

        def visits() -> Iterator[tuple[str, Callable[[], Mapping[str, Any]]]]:
            for actor in self._activation_accounts():
                root = self.conversation_root_resolver.resolve(actor)
                for agent in personal_agents.list_agents(root, self.queue_workspace):
                    yield (
                        actor,
                        lambda actor=actor, agent_id=agent["agent_id"]: self.personal_activate(
                            actor, agent_id, now=now
                        ),
                    )

        return agent_activation.run_pass(
            self._activation_tick_lock,
            lambda: self._periodic_halted,
            self._halt_periodic,
            visits(),
        )

    def _mnemosyne_notify(self, actor: str) -> Callable[[str, str], None] | None:
        emitter = (self.web_push or {}).get("emitter") if isinstance(self.web_push, dict) else None
        if emitter is None or (self.account_actor is not None and actor != self.account_actor):
            return None
        return lambda message_id, text: emitter.send_agent_message(
            actor, mnemosyne.AGENT_ID, message_id, text, conversation_id=mnemosyne.THREAD_ID
        )

    def _mnemosyne_operation(
        self,
        actor: str,
        operation: str,
        payload: Mapping[str, Any],
        authenticated_actor: AuthenticatedActorContext | None,
    ) -> dict[str, Any]:
        """The person's own Mnemósine: state, settings, dismissals and replies (exact payloads)."""
        shape = MNEMOSYNE_OPERATIONS[operation]
        if not set(payload) <= shape[0] | shape[1] or not shape[0] <= set(payload):
            raise ValueError("Mnemósine payload is invalid")
        try:
            if operation == "mnemosyne_state":
                return {"kind": operation, **self.mnemosyne_state(actor)}
            if operation == "mnemosyne_settings":
                changes = payload["changes"]
                if not isinstance(changes, Mapping):
                    raise ValueError("Mnemósine payload is invalid")
                settings = self.mnemosyne_settings(actor, changes)
                return {"kind": operation, "settings": settings}
            if operation == "mnemosyne_read":
                return {"kind": operation, "read": self.mnemosyne_read(actor)}
            if operation == "mnemosyne_dismiss":
                days = payload.get("days", 0)
                if type(days) is not int:
                    raise ValueError("Mnemósine payload is invalid")
                return {
                    "kind": operation,
                    **self.mnemosyne_dismiss(
                        actor, str(payload["message_id"]), str(payload["how"]), days
                    ),
                }
            response = self.mnemosyne_answer(
                actor,
                str(payload["message_id"]),
                payload["message"],
                str(payload["request_id"]),
                authenticated_actor,
            )
            state = self.mnemosyne_state(actor)
            stored = mnemosyne.find_message(state, str(payload["message_id"]))
            return {
                "kind": operation,
                "conversation_id": stored.get("conversation_id"),
                "response": response,
            }
        except mnemosyne.MnemosyneError as error:
            raise ValueError(str(error)) from error

    def _mnemosyne_root(self, actor: str) -> Path:
        if self.conversation_root_resolver is None or self.notes_service is None:
            raise mnemosyne.MnemosyneError("Mnemósine is unavailable")
        if self.account_actor is not None and actor != self.account_actor:
            # Fail closed: a dedicated composition's notes and state belong to one account.
            raise mnemosyne.MnemosyneError("Mnemósine is unavailable")
        return self.conversation_root_resolver.resolve(actor)

    def mnemosyne_state(self, actor: str) -> dict[str, Any]:
        state = mnemosyne.load_state(self._mnemosyne_root(actor), self.queue_workspace)
        return {
            **{
                key: state[key]
                for key in ("settings", "messages", "follow_ups", "omitted", "instructions")
            },
            "steps": list(agent_activation.FREQUENCY_STEPS),
            "schedule": mnemosyne.schedule_summary(state, _now_for_mnemosyne()),
            # Whether this server runs activations at all (off until reviewed).
            "executor": self._periodic_executor_on and self._periodic_halted is None,
            "push_available": bool(self.web_push),
        }

    def mnemosyne_settings(self, actor: str, changes: Mapping[str, Any]) -> dict[str, Any]:
        root = self._mnemosyne_root(actor)
        with self._conversation_lock:
            state = mnemosyne.load_state(root, self.queue_workspace)
            mnemosyne.update_settings(state, changes, _now_for_mnemosyne().date())
            mnemosyne.save_state(root, self.queue_workspace, state)
            self._register_mnemosyne(actor, state["settings"]["enabled"])
        return state["settings"]

    def mnemosyne_activate(
        self, actor: str, *, now: datetime | None = None, force: bool = False, responder: Any = None
    ) -> dict[str, Any]:
        """One activation for this account (due by its schedule, or forced by a pilot)."""
        from odyssey_core.cost_estimate import call_cost, load_pricing

        root = self._mnemosyne_root(actor)
        moment = now or _now_for_mnemosyne()
        language = LocalConversationStore.load_interface_language(root) or "es"
        model = responder or agent_chat.PersonalAgentResponder(
            prompt="mnemosyne.txt", schema=mnemosyne.response_schema, output_name="mnemosyne_turn"
        )
        clock = {
            "date": moment.date().isoformat(),
            "time": moment.strftime("%H:%M"),
            "timezone": str(moment.tzinfo or "UTC"),
        }

        def respond(context: Mapping[str, Any]) -> tuple[Mapping[str, Any], float]:
            try:
                output = model.respond(context, self._agent_note_reader(clock))
            except Exception as error:
                reason = provider_failure_reason(error)
                if reason is not None:
                    raise mnemosyne.ProviderRejected(reason) from error
                raise
            usage = getattr(model, "last_usage", None) or {}
            cost = call_cost(getattr(model, "model", None), usage, load_pricing() or {})
            return output, cost or 0.0

        notes = mnemosyne.read_notes(self.notes_service.repository, self.notes_service.schema)
        # The lock guards the claim and the outcome, never the model call: chat goes on meanwhile.
        return mnemosyne.activate(
            root=root,
            workspace=self.queue_workspace,
            notes=notes,
            schema=self.notes_service.schema,
            now=moment,
            language=language,
            respond=respond,
            notify=self._mnemosyne_notify(actor),
            force=force,
            # The account's own activation: its SELF binding says who «the person» is.
            self_note_id=self._bound_self_note_id(actor, True),
            lock=self._conversation_lock,
        )

    def iris_converse(
        self,
        actor: str,
        message: str,
        conversation: Sequence[Mapping[str, Any]],
        *,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        """Iris's turn when the person addresses her with «@Iris» (read only; nothing saved).

        Her visual mode answers: an illustration (``visual``), words (a question or a limit), or,
        when she says the request needs the person's recorded data, her existing chart recipe,
        shown as a thread chart of the current notes.
        """
        service = self.insights_service
        if service is None:
            raise RuntimeError("Iris is unavailable")
        interpreter = service.iris_visual_interpreter
        previous = self._last_iris_visual(actor, conversation_id)
        result = service.illustrate(
            message, actor_id=actor, conversation=conversation, previous_visual=previous
        )
        request = getattr(interpreter, "last_request", None)
        output: dict[str, Any] = {
            "explanation": result.get("explanation") or result.get("visual_explanation") or "",
            "model": request.get("model") if isinstance(request, Mapping) else None,
            "usage": getattr(interpreter, "last_usage", None),
            # Every call of this answer (visual; Atlas and chart when she needed the notes).
            "provider_calls": tuple(result.get("provider_calls") or ()),
        }
        if result["kind"] == "visual":
            output["message"] = result["message"]
            output["visual"] = result["spec"]
            if result.get("dropped"):
                # Diagnostic only: what Core left out as undrawable (kept with the unit's trace).
                output["visual_dropped"] = list(result["dropped"])[:20]
        elif result["kind"] == "chart":
            rendered = result["chart"]
            clock, _params = service._clock_values()
            output["message"] = str(
                result.get("explanation") or (rendered.get("chart") or {}).get("title") or ""
            ) or str(rendered.get("question") or message)
            output["thread_visualization"] = {
                "state": "ready",
                "chart": rendered["chart"],
                "columns": rendered["columns"],
                "rows": rendered["rows"],
                "origin": "Iris recipe over current notes",
                "scope": "rows of Iris's recipe, computed now",
                "workspace": service.workspace_id,
                "observed_at": clock.get("timestamp") or f"{clock['date']}T{clock['time']}",
                "explanation": str(result.get("explanation") or ""),
            }
        else:
            output["message"] = result.get("message") or ""
        return output

    def _last_iris_visual(self, actor: str, conversation_id: str | None) -> dict[str, Any] | None:
        """The illustration Iris drew last in this conversation (the text context omits it)."""
        if conversation_id is None:
            return None
        try:
            store = self._conversation_store(actor, conversation_id)
            turns = store.load_main_page(limit=20)["turns"] if store else []
        except Exception:  # noqa: BLE001 - without history Iris starts a new visual
            return None
        for turn in reversed(turns):
            for item in reversed(turn.get("presentations") or ()):
                if isinstance(item, Mapping) and isinstance(item.get("visual"), Mapping):
                    return dict(item["visual"])
        return None

    def mnemosyne_converse(
        self,
        actor: str,
        message: str,
        conversation: Sequence[Mapping[str, Any]],
        *,
        responder: Any = None,
    ) -> dict[str, Any]:
        """Her answer when the person addresses her (read-only: no notes, settings or runs)."""
        root = self._mnemosyne_root(actor)
        moment = _now_for_mnemosyne()
        state = mnemosyne.load_state(root, self.queue_workspace)
        language = LocalConversationStore.load_interface_language(root) or "es"
        model = responder or agent_chat.PersonalAgentResponder(
            prompt="mnemosyne-chat.txt", schema=mnemosyne.chat_schema, output_name="mnemosyne_reply"
        )
        clock = {
            "date": moment.date().isoformat(),
            "time": moment.strftime("%H:%M"),
            "timezone": str(moment.tzinfo or "UTC"),
        }
        notes = mnemosyne.read_notes(self.notes_service.repository, self.notes_service.schema)
        self_id = self._bound_self_note_id(actor, True)
        # As in an activation: who the person is, by note id and name (she reads the rest).
        person = next(
            ({"note_id": n["id"], "name": n["name"]} for n in notes if n["id"] == self_id), None
        )
        context = mnemosyne.chat_context(message, conversation, state, moment, language, person)
        output = model.respond(context, self._agent_note_reader(clock))
        return {
            "message": output.get("message"),
            "explanation": output.get("explanation", ""),
            "model": getattr(model, "model", None),
            "usage": getattr(model, "last_usage", None),
        }

    # The person's own agents in an ordinary conversation (#203, 31/12/2026) ------------------

    def _personal_candidates(
        self,
        root: Path,
        conversation_id: str | None,
        *,
        origin: Mapping[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """The person's agents for this conversation (data, no AI): those whose scope holds its
        origin note, and the one that answered last in it. Empty when it has neither.

        ``origin``: the note the first request opens the conversation from, before it is bound.
        """
        if conversation_id is None:
            return []
        workspace = self.queue_workspace
        try:
            agents = personal_agents.list_agents(root, workspace)
        except personal_agents.PersonalAgentError:
            return []
        if not agents:
            return []
        known = {agent["agent_id"] for agent in agents}
        if origin is None:
            try:
                origin = note_origins.read_origin(root, conversation_id, workspace)
            except note_origins.NoteOriginError:
                origin = None
        last = None
        store = LocalConversationStore(root, conversation_id)
        try:
            if store._main_directory().exists():
                for turn in reversed(store.load_main_page(limit=20)["turns"]):
                    if turn.get("role") == "assistant" and turn.get("speaker_id") in known:
                        last = turn["speaker_id"]
                        break
        except ConversationError:
            last = None
        if origin is None and last is None:
            return []
        labels = self._instance_names(agents, _display_language(root, None))
        rows = []
        for agent in agents:
            agent_id = agent["agent_id"]
            in_scope, objective = False, ""
            if origin is not None and agent.get("scope") is not None:
                scope = self._instance_scope(agent) or {}
                root_note = scope.get("root")
                members = [item.id for item in scope.get("members") or ()]
                if root_note is not None:
                    objective = root_note.name
                    in_scope = origin["note_id"] in {root_note.id, *members}
            if not in_scope and agent_id != last:
                continue
            label = labels.get(agent_id, {}).get("label") or agent.get("name") or agent_id
            rows.append(
                {
                    "agent_id": agent_id,
                    "label": label,
                    "objective": objective,
                    "mission": agent.get("mission") or agent.get("description") or "",
                    "in_scope": in_scope,
                    "answered_last": agent_id == last,
                }
            )
        return rows

    def _personal_labels(self, root: Path) -> dict[str, str]:
        """Each of the person's own agents by id, with the distinct label it speaks with."""
        try:
            agents = personal_agents.list_agents(root, self.queue_workspace)
        except personal_agents.PersonalAgentError:
            return {}
        if not agents:
            return {}
        labels = self._instance_names(agents, _display_language(root, None))
        return {agent_id: row["label"] for agent_id, row in labels.items() if row.get("label")}

    def _own_agent(self, actor: str, agent_id: str) -> dict[str, Any] | None:
        """One of this person's saved agents by id, or None (a permission check on data)."""
        if self.conversation_root_resolver is None or not conversation_agents.is_personal_id(
            agent_id
        ):
            return None
        try:
            return personal_agents.get_agent(
                self.conversation_root_resolver.resolve(actor), self.queue_workspace, agent_id
            )
        except personal_agents.PersonalAgentError:
            return None

    def personal_converse(
        self,
        actor: str,
        message: str,
        conversation: Sequence[Mapping[str, Any]],
        *,
        conversation_id: str | None,
        request_id: str,
        agent_id: str | None = None,
        mutation_actor: Any = None,
    ) -> dict[str, Any] | None:
        """A personal agent's turn in an ordinary conversation, or the question of which one.

        ``agent_id``: the person chose it (``@`` or the choice buttons). Without it, Core picks
        from the candidates by data (``choose_personal``); with several it asks the person.
        None when no agent of the person belongs to this conversation (the guide answers).
        """
        if self.conversation_root_resolver is None or self.personal_agent_responder is None:
            return None
        root = self.conversation_root_resolver.resolve(actor)
        workspace = self.queue_workspace
        language = _display_language(root, None)
        if agent_id is None:
            candidates = self._personal_candidates(root, conversation_id)
            kind, ids = conversation_agents.choose_personal(candidates)
            if kind == "none":
                return None
            if kind == "choice":
                rows = [row for row in candidates if row["agent_id"] in ids]
                return {
                    "message": _PERSONAL_CHOICE.get(language, _PERSONAL_CHOICE["en"]),
                    "explanation": "Several of the person's agents have the origin note in their "
                    "scope; Core asks which one answers and chooses none.",
                    # Each button sends the same message to the agent the person picks.
                    "agent_choice": [
                        {
                            **{key: row[key] for key in ("agent_id", "label", "objective")},
                            "request": message,
                        }
                        for row in rows
                    ],  # fmt: skip
                }
            agent_id = ids[0]
        agent = personal_agents.get_agent(root, workspace, agent_id)
        clock = _current_time()
        now = clock["timestamp"]
        with self._conversation_lock:
            journal = agent_chat.load_journal(root, workspace, agent_id)
        result = journal["turns"].get(request_id)
        if result is None:
            origin_note = self._origin_for_agent(root, conversation_id, agent)
            history = [
                {
                    "role": turn.get("role", "assistant"),
                    "text": (
                        f"{turn['speaker']}: {turn.get('text', '')}"
                        if turn.get("role") == "assistant" and turn.get("speaker")
                        else str(turn.get("text", ""))
                    ),
                }
                for turn in conversation
                # The turns said in it; Core's context lines (origin, agents) carry no speaker.
                if str(turn.get("text", "")).strip()
                and (turn.get("role") == "user" or turn.get("speaker"))
            ][-12:]
            context, reader, own_reminders = self._personal_turn_context(
                actor, root, workspace, agent, journal, message=message, language=language,
                clock=clock, history=history, origin_note=origin_note,
            )  # fmt: skip
            response = (
                self.personal_agent_responder.respond(context, reader)
                if reader is not None
                else self.personal_agent_responder.respond(context)
            )
            edit = (
                self._editorial_executor(actor, origin_note, mutation_actor)
                if origin_note is not None
                else None
            )
            with self._conversation_lock:
                result = agent_chat.apply_turn(
                    root,
                    workspace,
                    agent,
                    request_id=request_id,
                    message=message,
                    response=response,
                    language=language,
                    now=now,
                    timezone=clock["timezone"],
                    local_date=clock["date"],
                    execute_reminder=self._agent_reminder_executor(actor, agent_id),
                    reads=reader.calls if reader is not None else (),
                    own_reminders=own_reminders or (),
                    consult_iris=self._agent_iris_consultant(actor),
                    conversation_id=conversation_id,
                    edit_content=edit,
                    ordinary_thread=True,
                )
        with self._conversation_lock:
            journal = agent_chat.load_journal(root, workspace, agent_id)
        edited = next(
            (
                row
                for row in result.get("outcomes") or ()
                if row.get("outcome") == "edited" and row.get("undo_id")
            ),
            None,
        )
        pending = [
            row
            for row in agent_chat.public_journal(journal, conversation_id).get("proposals") or ()
            if row.get("status", "pending") == "pending"
        ]
        return {
            "message": result["answer"],
            "explanation": result.get("explanation", ""),
            "speaker_id": agent_id,
            "agent_turn": {
                "agent_id": agent_id,
                "proposals": pending,
                **(
                    {
                        "editorial_edit": {
                            "note_id": edited["note_id"],
                            "undo_id": edited["undo_id"],
                            "applied": edited.get("applied", 0),
                        }
                    }
                    if edited is not None
                    else {}
                ),
            },
            "model": getattr(self.personal_agent_responder, "model", None),
            "usage": getattr(self.personal_agent_responder, "last_usage", None),
        }

    def _origin_for_agent(
        self, root: Path, conversation_id: str | None, agent: Mapping[str, Any]
    ) -> dict[str, Any] | None:
        """The conversation's origin note for an agent turn: its editorial blocks only when the
        agent may read notes (the history of facts is never part of it)."""
        if conversation_id is None or self.notes_service is None:
            return None
        try:
            origin = note_origins.read_origin(root, conversation_id, self.queue_workspace)
        except note_origins.NoteOriginError:
            return None
        if origin is None:
            return None
        note = dict(origin)
        if agent["permissions"].get("notes.read", {}).get("mode", "off") != "off":
            try:
                detail = self.notes_service.detail(origin["note_id"])
            except (NotesQueryError, ValueError, KeyError):
                return None  # the note is gone: nothing to edit or show
            note["blocks"] = [
                {"key": block.key, "kind": block.kind, "markdown": block.markdown[:6000]}
                for block in detail.editorial_blocks
            ]
        return note

    def _editorial_executor(
        self, actor: str, origin_note: Mapping[str, Any], mutation_actor: Any
    ) -> agent_chat.EditorialExecutor | None:
        """Apply an agent's editorial changes to the origin note in one checked edit, with undo.

        Called inside the queued execution, which already holds the physical mutation lock.
        """
        mutations = self.direct_notes_mutations
        if mutations is None or self.notes_service is None or mutation_actor is None:
            return None
        note_id = origin_note["note_id"]
        iris = self._agent_iris_consultant(actor)

        def visual(request: str) -> Mapping[str, Any] | None:
            if iris is None:
                return None
            try:
                drawn = iris(request)
            except Exception:  # noqa: BLE001 - an undrawable visual is a skipped change
                return None
            return drawn.get("spec") if drawn.get("kind") == "visual" else None

        def execute(changes: Sequence[Mapping[str, Any]], request_id: str) -> dict[str, Any]:
            detail = self.notes_service.detail(note_id)
            blocks = [{"key": block.key} for block in detail.editorial_blocks]
            items, applied, skipped, reasons = agent_chat.editorial_items(blocks, changes, visual)
            if not applied:
                return {"note_id": note_id, "name": detail.note.name, "applied": 0,
                        "skipped": skipped, "skipped_reasons": reasons}  # fmt: skip
            items = [
                {"text": self._grounded_mentions(item["text"], note_id)} if "text" in item else item
                for item in items
            ]
            previous, revision, source_hash = mutations.current_editorial(note_id)
            stamp = _current_time()["timestamp"]
            mutations.edit_note_content(
                note_id=note_id,
                blocks=items,
                expected_revision=revision,
                expected_source_hash=source_hash,
                request_id=f"{request_id}-editorial",
                actor=mutation_actor,
                now=stamp,
            )
            self._refresh_after_direct_edit(note_id)
            after, after_revision, after_hash = mutations.current_editorial(note_id)
            undo_id = hashlib.sha256(f"{note_id}:{request_id}".encode()).hexdigest()[:24]
            self._save_editorial_undo(
                actor,
                undo_id,
                {
                    "note_id": note_id,
                    "previous": previous,
                    "after": after,
                    "revision": after_revision,
                    "source_hash": after_hash,
                    "created_at": stamp,
                    "status": "available",
                },
            )
            return {"note_id": note_id, "name": detail.note.name, "applied": applied,
                    "skipped": skipped, "skipped_reasons": reasons, "undo_id": undo_id}  # fmt: skip

        return execute

    def _grounded_mentions(self, text: str, note_id: str) -> str:
        """Keep a mention ``[[@id|name]]`` only when it names another active note; else its name
        stays as plain text (no false link). ``[@id|name]`` with single brackets is read as the
        same mention, so it is never left as raw syntax in the note."""

        def ground(match: re.Match[str]) -> str:
            target, label = match.group(1), match.group(2)
            if target == note_id or self.notes_service is None:
                return label
            try:
                self.notes_service.detail(target)
            except (NotesQueryError, ValueError, KeyError):
                return label
            return f"[[@{target}|{label}]]"

        return _AGENT_MENTION.sub(ground, _AGENT_MENTION_SINGLE.sub(ground, text))

    def _refresh_after_direct_edit(self, note_id: str) -> None:
        try:
            if self.refresh_affected_indexes is None:
                self.refresh_indexes()
            else:
                self.refresh_affected_indexes((note_id,))
        except Exception:
            self._queue_index_dirty = True
            raise

    def _editorial_undo_path(self, actor: str, undo_id: str) -> Path:
        if self.conversation_root_resolver is None or not re.fullmatch(r"[0-9a-f]{24}", undo_id):
            raise ValueError("editorial undo is unavailable")
        root = self.conversation_root_resolver.resolve(actor)
        digest = hashlib.sha256(self.queue_workspace.encode("utf-8")).hexdigest()
        return root / "editorial-undo" / digest / f"{undo_id}.json"

    def _save_editorial_undo(self, actor: str, undo_id: str, record: Mapping[str, Any]) -> None:
        path = self._editorial_undo_path(actor, undo_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(dict(record), ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)

    def undo_editorial_edit(
        self,
        undo_id: str,
        request_id: str,
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
    ) -> dict[str, Any]:
        """Undo one agent edit of a note's content, only while that content is as it left it.

        The guard is the editorial region the edit left, byte for byte: a later edit of the
        content blocks the undo, while a new fact in the history (outside the region) or the
        undo of a later edit that put the content back does not (live run 31/12/2026: undoing
        two edits in turn was refused). The write itself is checked against the current
        revision and hash under the lock, so nothing changed meanwhile is overwritten."""
        actor = self._resolve_actor(authenticated_actor, external_principal)
        if self.direct_notes_mutations is None or self.notes_mutation_actor is None:
            raise ValueError("Notes mutation service is unavailable")
        path = self._editorial_undo_path(actor, undo_id)
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise DirectNoteMutationError("EDITORIAL_UNDO_UNAVAILABLE") from error
        if record.get("status") == "undone":
            return {"kind": "mutation", "operation": "note_content_restored",
                    "note_id": record["note_id"], "history": {"status": "unchanged"}}  # fmt: skip
        with self._execute_lock:
            revision, source_hash = int(record["revision"]), str(record["source_hash"])
            if isinstance(record.get("after"), str):
                current, revision, source_hash = self.direct_notes_mutations.current_editorial(
                    record["note_id"]
                )
                if current != record["after"]:
                    raise DirectNoteMutationError("STALE_NOTE")
            result = self.direct_notes_mutations.restore_editorial(
                note_id=record["note_id"],
                markdown=record["previous"],
                expected_revision=revision,
                expected_source_hash=source_hash,
                request_id=request_id,
                actor=self.notes_mutation_actor(authenticated_actor, external_principal),
                now=_current_time()["timestamp"],
            )
            self._refresh_after_direct_edit(result.note_id)
        self._save_editorial_undo(actor, undo_id, {**record, "status": "undone"})
        return {
            "kind": "mutation",
            "operation": result.operation,
            "note_id": result.note_id,
            "history": {"status": result.history.status.value},
        }

    def mnemosyne_dismiss(
        self, actor: str, message_id: str, how: str, days: int = 0
    ) -> dict[str, Any]:
        root = self._mnemosyne_root(actor)
        with self._conversation_lock:
            state = mnemosyne.load_state(root, self.queue_workspace)
            mnemosyne.dismiss(state, message_id, how, _now_for_mnemosyne(), days)
            mnemosyne.save_state(root, self.queue_workspace, state)
        return {"status": mnemosyne.find_message(state, message_id)["status"]}

    def mnemosyne_read(self, actor: str) -> int:
        """The person opened her thread or her sheet: her messages are read (not answered)."""
        root = self._mnemosyne_root(actor)
        with self._conversation_lock:
            state = mnemosyne.load_state(root, self.queue_workspace)
            count = mnemosyne.mark_read(state, _now_for_mnemosyne())
            if count:
                mnemosyne.save_state(root, self.queue_workspace, state)
        return count

    def _mnemosyne_thread_reply(self, root: Path, request_id: str) -> None:
        """A message written in her thread answers the messages waiting there (an ordinary
        request to Hermes in that conversation: no second write, nothing inferred)."""
        state_path = mnemosyne._state_path(root, self.queue_workspace)
        if not state_path.is_file():
            return
        with self._conversation_lock:
            state = mnemosyne.load_state(root, self.queue_workspace)
            if mnemosyne.mark_answered_in_thread(state, request_id, _now_for_mnemosyne()):
                mnemosyne.save_state(root, self.queue_workspace, state)

    def mnemosyne_answer(
        self,
        actor: str,
        message_id: str,
        text: str,
        request_id: str,
        authenticated_actor: AuthenticatedActorContext | None = None,
    ) -> dict[str, Any]:
        """The person's reply: their own message to Hermes, with Mnemósine's message before it."""
        if not isinstance(text, str) or not text.strip() or len(text) > 4000:
            raise mnemosyne.MnemosyneError("answer is invalid")
        root = self._mnemosyne_root(actor)
        with self._conversation_lock:
            state = mnemosyne.load_state(root, self.queue_workspace)
            message = mnemosyne.find_message(state, message_id)
            conversation_id = mnemosyne.answer_conversation(root, message, _now_for_mnemosyne())
        response = self.execute_product(text, request_id, conversation_id, authenticated_actor)
        with self._conversation_lock:
            state = mnemosyne.load_state(root, self.queue_workspace)
            stored = mnemosyne.find_message(state, message_id)
            stored.update(
                status="answered", answered_request_id=request_id, conversation_id=conversation_id
            )
            mnemosyne.save_state(root, self.queue_workspace, state)
        return response

    def _agent_note_reader(self, clock: Mapping[str, str]) -> agent_chat.NoteReader:
        """The single agent's read handlers over this workspace's own index (no SQL, no writes)."""
        if self.notes_service is None:
            raise ValueError("notes are unavailable")
        from .single_agent.agent import SingleAgent

        reader = SingleAgent(
            None,
            schema=self.notes_service.schema,
            repository=self.notes_service.repository,
            context_index=self.notes_service.context_index,
            embedder=self.notes_embedder,
            self_id=None,
            clock=dict(clock),
        )
        return agent_chat.NoteReader(reader)

    def _personal_turn_context(
        self,
        actor_id: str,
        root: Path,
        workspace: str,
        agent: Mapping[str, Any],
        journal: Mapping[str, Any],
        *,
        message: str,
        language: str,
        clock: Mapping[str, str],
        trigger: Mapping[str, Any] | None = None,
        conversation_id: str | None = None,
        history: Sequence[Mapping[str, str]] | None = None,
        origin_note: Mapping[str, Any] | None = None,
    ) -> tuple[dict[str, Any], Any, list[dict[str, Any]] | None]:
        """One personal-agent turn's context, reader and own reminders (chat or scheduled).

        ``history`` and ``origin_note`` (#203): a turn in an ordinary conversation, whose recent
        turns and origin note Core passes; the agent's own threads read their own history."""
        agent_id = agent["agent_id"]
        grants = agent["permissions"]
        reminders = None
        if grants.get("reminders.read", {}).get("mode", "off") != "off":
            if self.reminder_service is None:
                raise ValueError("reminders are unavailable")
            reminders = [
                {
                    key: row.get(key)
                    for key in (
                        "text",
                        "anchor",
                        "offsets",
                        "recurrence",
                        "next_fire_at",
                        "status",
                    )
                }
                for row in self.reminder_service.execute("list", {"status": "active"}, actor_id)[
                    "reminders"
                ]
            ]
        own_reminders = (
            self._agent_own_reminders(actor_id, agent_id)
            if grants.get("reminders.change_own", {}).get("mode", "off") != "off"
            else None
        )
        context = agent_chat.turn_context(
            agent,
            memory=agent_memory.context_for_agent(root, workspace, agent_id)
            if grants.get("memory.own", {}).get("mode", "off") != "off"
            else {"entries": []},
            journal=journal,
            history=(
                list(history)
                if history is not None
                else agent_chat.history(root, agent_id, journal, conversation_id)
            ),
            reminders=reminders,
            message=message,
            language=language,
            clock=clock,
            local_date=clock["date"],
            own_reminders=own_reminders,
            delegation_status=self._delegation_status(root, journal),
            scope=self._scope_context(agent),
            origin_note=origin_note,
        )
        reader = None
        if grants.get("notes.read", {}).get("mode", "off") != "off":
            reader = self._agent_note_reader(clock)
        if trigger is not None:
            context["trigger"] = dict(trigger)
        return context, reader, own_reminders

    def _agent_chat(
        self,
        actor_id: str,
        root: Path,
        workspace: str,
        operation: str,
        payload: dict[str, Any],
        now: str,
    ) -> dict[str, object]:
        """Talk with a saved personal agent; Core decides and applies what it asks for."""
        agent = personal_agents.get_agent(root, workspace, str(payload["agent_id"]))
        agent_id = agent["agent_id"]
        # The page's language, else the person's saved one, else Spanish (#190: never English
        # by default, which the person did not choose).
        language = _display_language(root, payload.get("language"))
        clock = _current_time()
        if operation == "agent_chat_begin":
            requested = payload.get("conversation_id")
            if payload.get("new_thread") is True:
                if requested is not None:
                    raise ValueError("agent chat payload is invalid")
                numbers = [row["number"] for row in self._agent_threads(root, agent_id)]
                requested = agent_chat.thread_id(agent_id, max(numbers, default=0) + 1)
            elif payload.get("new_thread") not in (None, False):
                raise ValueError("agent chat payload is invalid")
            conversation_id = agent_chat.ensure_thread(
                root, agent, now=now, language=language, conversation_id=requested
            )
            journal = agent_chat.load_journal(root, workspace, agent_id)
            page = LocalConversationStore(root, conversation_id).load_main_page(limit=50)
            return {
                "kind": operation,
                "conversation_id": conversation_id,
                "agent": personal_agents.public_agent(
                    personal_agents.presented(
                        agent, _display_language(root, payload.get("language"))
                    )
                ),
                **self._agent_names(root, workspace, agent_id, payload.get("language")),
                "threads": self._agent_threads(root, agent_id),
                "turns": [
                    {key: turn.get(key) for key in ("role", "text", "speaker_id", "request_id")}
                    for turn in page["turns"]
                    if turn.get("role") in {"user", "assistant"}
                ],
                "journal": agent_chat.public_journal(journal, conversation_id),
            }
        if operation == "agent_chat_decide":
            decided = agent_chat.decide_proposal(
                root,
                workspace,
                agent,
                proposal_id=str(payload["proposal_id"]),
                decision=str(payload["decision"]),
                language=language,
                now=now,
                local_date=clock["date"],
                execute_reminder=self._agent_reminder_executor(actor_id, agent_id),
            )
            thread = decided["proposal"].get("thread_id") or agent_chat.thread_id(agent_id)
            decided["journal"] = agent_chat.public_journal(
                agent_chat.load_journal(root, workspace, agent_id), thread
            )
            return {"kind": operation, "conversation_id": thread, **decided}
        message, request_id = payload["message"], payload["request_id"]
        if not agent_chat.valid_turn_payload(message, request_id):
            raise ValueError("agent turn payload is invalid")
        if self.personal_agent_responder is None:
            raise ValueError("personal agents are unavailable")
        conversation_id = agent_chat.ensure_thread(
            root, agent, now=now, language=language, conversation_id=payload.get("conversation_id")
        )
        journal = agent_chat.load_journal(root, workspace, agent_id)
        result = journal["turns"].get(request_id)
        if result is None:
            context, reader, own_reminders = self._personal_turn_context(
                actor_id, root, workspace, agent, journal, message=message,
                language=language, clock=clock, conversation_id=conversation_id,
            )  # fmt: skip
            response = (
                self.personal_agent_responder.respond(context, reader)
                if reader is not None
                else self.personal_agent_responder.respond(context)
            )
            result = agent_chat.apply_turn(
                root,
                workspace,
                agent,
                request_id=request_id,
                message=message,
                response=response,
                language=language,
                now=now,
                timezone=clock["timezone"],
                local_date=clock["date"],
                execute_reminder=self._agent_reminder_executor(actor_id, agent_id),
                reads=reader.calls if reader is not None else (),
                own_reminders=own_reminders or (),
                consult_iris=self._agent_iris_consultant(actor_id),
                conversation_id=conversation_id,
            )
        return {
            "kind": operation,
            "conversation_id": conversation_id,
            "turn": result,
            "journal": agent_chat.public_journal(
                agent_chat.load_journal(root, workspace, agent_id), conversation_id
            ),
        }

    def _agent_iris_consultant(self, actor_id: str) -> agent_chat.IrisConsultant | None:
        """Iris for this person, read only (never saved): an illustration in her visual mode, or
        her existing chart recipe when she says the request needs the person's recorded data."""
        service = self.insights_service
        if service is None:
            return None
        return lambda question: service.illustrate(question, actor_id=actor_id)

    @staticmethod
    def _delegation_status(root: Path, journal: Mapping[str, Any]) -> dict[str, str]:
        """The recorded state of each conversation a delegation opened (no text, no AI)."""
        status: dict[str, str] = {}
        for row in journal["proposals"]:
            conversation_id = row.get("conversation_id")
            if row.get("kind") != "delegation" or not isinstance(conversation_id, str):
                continue
            try:
                store = LocalConversationStore(root, conversation_id)
                if not store._main_directory().exists():
                    status[conversation_id] = "not_started"
                    continue
                turns = store.load_main_page(limit=5)["turns"]
            except ConversationError:
                status[conversation_id] = "not_started"
                continue
            last = next(
                (turn for turn in reversed(turns) if turn.get("role") in {"user", "assistant"}),
                None,
            )
            if last is None:
                status[conversation_id] = "not_started"
            elif last["role"] == "user":
                status[conversation_id] = "in_progress"
            else:
                recorded = last.get("status") or "completed"
                status[conversation_id] = (
                    recorded if recorded in {"completed", "failed", "partial"} else "needs_user"
                )
        return status

    def _olimpo_apply(
        self, root: Path, workspace: str, operation: str, payload: dict[str, Any], now: str
    ) -> dict[str, object]:
        pa = personal_agents
        if operation == "olimpo_agents":
            agents = pa.list_agents(root, workspace)
            language = _display_language(root, payload.get("language"))
            labels = self._instance_names(agents, language)
            return {
                "kind": operation,
                # #177: each instance with its label («Quirón · its scope»), distinct, and its
                # template's texts in the page's language (display only).
                # #190: and its threads, which open in the ordinary chat.
                "agents": [
                    {
                        **pa.public_agent(pa.presented(item, language)),
                        **labels[item["agent_id"]],
                        "threads": self._agent_threads(root, item["agent_id"]),
                    }
                    for item in agents
                ],
                "capabilities": agent_capabilities.catalogue(),
                # Native templates the person can activate (Quirón v1); showing creates nothing.
                "templates": [
                    agent_templates.public_template(template_id, language)
                    for template_id in agent_templates.template_ids()
                ],
            }
        if operation == "personal_agent_permissions":
            agent = pa.set_permissions(
                root,
                workspace,
                str(payload["agent_id"]),
                payload["expected_revision"],
                now=now,
                permissions=payload["permissions"],
                consent=payload.get("consent"),
            )
            return {"kind": operation, "agent": pa.public_agent(agent)}
        if operation == "personal_agent_delete":
            deleted = pa.delete_agent(
                root, workspace, str(payload["agent_id"]), payload["expected_revision"]
            )
            return {"kind": operation, **deleted}
        if operation == "agent_memory":
            agent_id = str(payload["agent_id"])
            pa.get_agent(root, workspace, agent_id)  # memory only for a saved agent of this person
            action = payload["action"]
            revision = payload.get("expected_revision")
            if action == "list":
                memory = agent_memory.load(root, workspace, agent_id)
            elif action == "add":
                memory = agent_memory.add_entry(
                    root,
                    workspace,
                    agent_id,
                    revision,
                    kind=payload.get("kind"),
                    text=payload.get("text"),
                    source="user",
                    now=now,
                )
            elif action == "edit":
                memory = agent_memory.edit_entry(
                    root,
                    workspace,
                    agent_id,
                    revision,
                    payload.get("entry_id"),
                    now=now,
                    text=payload.get("text"),
                    kind=payload.get("kind"),
                    status=payload.get("status"),
                )
            elif action == "delete":
                memory = agent_memory.delete_entry(
                    root, workspace, agent_id, revision, payload.get("entry_id")
                )
            else:
                raise ValueError("agent memory action is invalid")
            return {"kind": operation, "memory": memory}
        draft_id = str(payload["draft_id"])
        if operation == "gaia_begin":
            # The page's language, else the saved preference, else Spanish (#177 review: an
            # unset preference made a template's draft, and so its instance, English).
            language = _display_language(root, payload.get("language"))
            draft = pa.begin_draft(
                root,
                workspace,
                draft_id,
                now=now,
                agent_id=payload.get("agent_id"),
                template_id=payload.get("template_id"),
                language=language,
            )
            # Native templates already have a fixed definition. Their onboarding is a direct
            # permission review, so it must not create a Gaia conversation or thread.
            conversation_id = (
                None
                if payload.get("template_id")
                else pa.ensure_thread(root, draft_id, now=now, language=language)
            )
            result: dict[str, object] = {
                "kind": operation,
                "draft": _gaia_view(draft),
                "conversation_id": conversation_id,
            }
            if payload.get("template_id") and _template_scope(draft) is not None:
                # #177: what may be the new instance's root, read before anything is saved.
                (
                    result["scope_candidates"],
                    result["scope_candidates_unreadable"],
                ) = self._scope_candidates(draft)
            return result
        if operation == "gaia_load":
            draft = pa.load_draft(root, workspace, draft_id)
        elif operation == "gaia_update":
            draft = pa.update_draft(
                root,
                workspace,
                draft_id,
                payload["expected_revision"],
                now=now,
                definition=payload.get("definition"),
                permissions=payload.get("permissions"),
            )
        elif operation == "gaia_simulate":
            draft = pa.simulate(root, workspace, draft_id, payload["expected_revision"], now=now)
        elif operation == "gaia_close":
            draft = pa.close_draft(root, workspace, draft_id, payload["expected_revision"], now=now)
        elif operation == "gaia_save":
            instance = payload.get("instance")
            if instance is not None:
                # #177: a native template's activation with its alias and scope, checked before
                # anything is saved; the consent covers the permissions only.
                draft = pa.load_draft(root, workspace, draft_id)
                if not isinstance(instance, dict) or not draft.get("template_id"):
                    raise ValueError("instance settings apply to a native template's activation")
                checked = pa.check_instance(
                    **{k: instance[k] for k in ("alias", "scope") if k in instance}
                )
                if set(instance) - {"alias", "scope"}:
                    raise ValueError("instance settings are alias and scope")
                if "scope" in checked:
                    self._check_scope_root({"template_id": draft["template_id"]}, checked["scope"])
            agent = pa.save_draft(
                root,
                workspace,
                draft_id,
                payload["expected_revision"],
                now=now,
                consent=payload["consent"],
            )
            if instance:
                agent = pa.set_instance(
                    root, workspace, agent["agent_id"], agent["revision"], now=now,
                    **{k: instance[k] for k in ("alias", "scope") if k in instance},
                )  # fmt: skip
            return {
                "kind": operation,
                "agent": pa.public_agent(agent),
                "draft": _gaia_view(pa.load_draft(root, workspace, draft_id)),
            }
        elif operation == "gaia_turn":
            if self.gaia_designer is None:
                raise ValueError("Gaia is unavailable")
            message, request_id = payload["message"], payload["request_id"]
            if (
                not isinstance(message, str)
                or not message.strip()
                or len(message) > 4000
                or not isinstance(request_id, str)
                or re.fullmatch(r"gaia-[A-Za-z0-9_-]{6,64}", request_id) is None
            ):
                raise ValueError("Gaia turn payload is invalid")
            current = pa.load_draft(root, workspace, draft_id)
            if any(row.get("request_id") == request_id for row in current["history"]):
                draft = current  # a turn sent twice is answered once
            else:
                language = str(payload.get("language") or "en")[:2]
                from .gaia import turn_context

                names = pa.names_in_use(root, workspace, editing_agent_id=current.get("agent_id"))
                response = self.gaia_designer.respond(
                    turn_context(current, message, language, names)
                )
                draft = pa.apply_gaia_turn(
                    root,
                    workspace,
                    draft_id,
                    payload["expected_revision"],
                    now=now,
                    request_id=request_id,
                    message=message,
                    response=response,
                )
                pa.append_turns(
                    root,
                    draft_id,
                    request_id=request_id,
                    message=message,
                    answer=draft["history"][-1]["text"],
                    now=now,
                )
                draft = {
                    **draft,
                    "name_suggestions": list(response.get("name_suggestions") or ())[:3],
                    "ready_for_review": bool(response.get("ready_for_review")),
                    "unresolved_decision": response.get("unresolved_decision"),
                }
        else:  # pragma: no cover - OLIMPO_OPERATIONS and this dispatch list the same names
            raise ValueError("Olimpo operation is invalid")
        return {"kind": operation, "draft": _gaia_view(draft)}

    def _follow_up_operation(self, actor: str, payload: Mapping[str, object]) -> dict[str, object]:
        """Close or reopen a conversation's follow-up by the person's explicit decision.

        Reviews and Hefesto's own conversations keep their existing decisions; any other
        conversation records the close beside its archive mark. Closing resolves nothing.
        """
        if (
            set(payload) != {"conversation_id", "state"}
            or not isinstance(payload.get("conversation_id"), str)
            or not payload["conversation_id"]
            or payload.get("state") not in {"closed", "open"}
        ):
            raise ValueError("Follow-up payload is invalid")
        if self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        conversation_id = str(payload["conversation_id"])
        state = str(payload["state"])
        now = _current_time()["timestamp"]
        workspace = self.queue_workspace
        with self._conversation_lock:
            root = self.conversation_root_resolver.resolve(actor)
            try:
                store = LocalConversationStore(root, conversation_id)
                store._manifest()
                review = review_threads.read_record(root, conversation_id, workspace)
                own_draft = forge_threads.draft_id_of(conversation_id)
                if review is not None:
                    if review["state"] != state:
                        review_threads.set_state(
                            root, conversation_id, state, now=now, workspace=workspace
                        )
                elif own_draft is not None and self.forge_repository is not None:
                    draft = self.forge_repository.get(workspace, actor, own_draft)
                    current = forge_threads.conversation_state(list(draft.get("history", ())))
                    if (state == "closed") != (current == "closed"):
                        self._record_forge_decision(
                            actor,
                            own_draft,
                            int(draft["revision"]),
                            "closed" if state == "closed" else "reopened",
                        )
                else:
                    LocalConversationStore.set_follow_up(
                        root, conversation_id, state, now=now, workspace=workspace
                    )
                inputs = store.follow_up_inputs(workspace=workspace)
                item: dict[str, Any] = {"conversation_id": conversation_id}
                record = review_threads.read_record(root, conversation_id, workspace)
                if record is not None:
                    item["review"] = {"state": record["state"]}
                self._attach_follow_up(actor, root, [(item, inputs)])
            except (
                review_threads.ReviewError,
                ConversationError,
                ForgeError,
            ) as error:
                raise ValueError("Follow-up is unavailable") from error
        return {"kind": "follow_up", "conversation_id": conversation_id, **item}

    def _conversation_agent_operation(
        self, actor: str, payload: Mapping[str, object]
    ) -> dict[str, object]:
        """Read a conversation's agent, or go back to Odyssey / on with its bound Hefesto draft."""
        if (
            set(payload) - {"conversation_id", "agent"}
            or not isinstance(payload.get("conversation_id"), str)
            or not payload["conversation_id"]
            or ("agent" in payload and payload["agent"] not in conversation_agents.AGENTS)
        ):
            raise ValueError("Conversation agent payload is invalid")
        if self.conversation_root_resolver is None:
            raise ValueError("conversation root resolver is unavailable")
        conversation_id = str(payload["conversation_id"])
        with self._conversation_lock:
            root = self.conversation_root_resolver.resolve(actor)
            try:
                LocalConversationStore(root, conversation_id)._manifest()
                state = conversation_agents.read_state(root, conversation_id, self.queue_workspace)
                if "agent" in payload and payload["agent"] != state["agent"]:
                    state = conversation_agents.write_state(
                        root,
                        conversation_id,
                        str(payload["agent"]),
                        draft_id=state["draft_id"],
                        now=_current_time()["timestamp"],
                        workspace=self.queue_workspace,
                    )
            except (conversation_agents.ConversationAgentError, ConversationError) as error:
                raise ValueError("Conversation agent is unavailable") from error
        return {"kind": "conversation_agent", **state}

    def _confirmed_reference(self, actor: str, payload: Mapping[str, Any]) -> dict[str, Any]:
        """What a «Crear nueva nota» WRITE needs, checked only technically (Edgar, 26/12/2026).

        The person's choice (name and type), the fact and its reference as they are now, and the
        evidence Hermes reads: the message that produced the fact and the conversation before it,
        searched only in this person's own conversations. Meaning is the planner's decision.
        """
        if self.notes_service is None or self.conversation_root_resolver is None:
            raise DirectNoteMutationError("NOTE_UNAVAILABLE")
        new_note = payload.get("new_note")
        name = new_note.get("name", "").strip() if isinstance(new_note, Mapping) else ""
        type_id = new_note.get("type") if isinstance(new_note, Mapping) else None
        definition = next(
            (
                item
                for item in (self.canonical_schema or {}).get("types", ())
                if isinstance(item, Mapping) and item.get("id") == type_id
            ),
            None,
        )
        if not name or len(name) > 200 or definition is None or definition.get("managed_by"):
            raise DirectNoteMutationError("NEW_NOTE_INVALID")
        try:
            matches = self.notes_service._grounded_notes_by_id((str(payload.get("note_id")),))
        except NotesQueryError as error:
            raise DirectNoteMutationError("NOTE_UNAVAILABLE") from error
        if len(matches) != 1:
            raise DirectNoteMutationError("NOTE_UNAVAILABLE")
        path, note, source_hash = matches[0]
        if (
            note.metadata.get("deleted") is True
            or note.metadata.get("revision") != payload.get("expected_revision")
            or source_hash != payload.get("expected_source_hash")
        ):
            raise DirectNoteMutationError("STALE_NOTE")
        index = payload.get("reference_index")
        source_type = next(
            (
                item
                for item in (self.canonical_schema or {}).get("types", ())
                if isinstance(item, Mapping) and item.get("id") == note.metadata.get("type")
            ),
            {},
        )
        if source_type.get("managed_by") == "reminders":
            # A reminder's pending reference (26/12/2026): same flow, its own link location.
            pending = parse_pending(note.content)
            if (
                payload.get("fact_locator") is not None
                or isinstance(index, bool)
                or not isinstance(index, int)
                or not 0 <= index < len(pending)
            ):
                raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE")
            origin_id = pending[index].get("request_id")
            origin = self._fact_request_context(actor, origin_id) if origin_id else None
            return {
                "form": "reminder_pending",
                "note_id": note.metadata["id"],
                "note_name": note.metadata.get("name"),
                "note_path": path,
                "fact_locator": "",
                "fact_text": note.metadata.get("name"),
                "reference_index": index,
                "mention": pending[index]["mention"],
                "expected_revision": payload["expected_revision"],
                "expected_source_hash": source_hash,
                "new_name": name,
                "new_type": type_id,
                "original_message": origin[0] if origin else None,
                "context": origin[1] if origin else [],
            }
        fact = next(
            (
                f
                for f in parse_atomic_facts(note.content)
                if f.locator == payload.get("fact_locator")
            ),
            None,
        )
        if (
            fact is None
            or isinstance(index, bool)
            or not isinstance(index, int)
            or not 0 <= index < len(fact.references)
            or fact.references[index].target_id is not None
            or fact.references[index].group_id
            or not fact.references[index].mention
        ):
            raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE")
        origin = self._fact_request_context(actor, fact.request_id)
        return {
            "note_id": note.metadata["id"],
            "note_name": note.metadata.get("name"),
            "note_path": path,
            "fact_locator": fact.locator,
            "fact_text": fact.text,
            "reference_index": index,
            "mention": fact.references[index].mention,
            "expected_revision": payload["expected_revision"],
            "expected_source_hash": source_hash,
            "new_name": name,
            "new_type": type_id,
            "original_message": origin[0] if origin else None,
            "context": origin[1] if origin else [],
        }

    def _create_note_with_hermes(
        self,
        actor: str,
        payload: Mapping[str, Any],
        authenticated_actor: AuthenticatedActorContext | None,
        external_principal: ExternalPrincipal | None,
    ) -> dict[str, object]:
        """«Crear nueva nota»: an ordinary WRITE of the confirmed note, its evidence and its link."""
        message = payload.get("message")
        request_id = payload.get("request_id")
        if (
            set(payload)
            != {
                "note_id",
                "fact_locator",
                "reference_index",
                "new_note",
                "message",
                "expected_revision",
                "expected_source_hash",
                "request_id",
            }
            or not isinstance(message, str)
            or not 0 < len(message.strip()) <= 500
            or not isinstance(request_id, str)
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", request_id) is None
            or not isinstance(payload.get("new_note"), dict)
            or set(payload["new_note"]) != {"type", "name"}
        ):
            raise ValueError("Notes create-for-reference payload is invalid")
        try:
            # Same request again (a lost answer): the recorded creation, never a second one.
            done = self._reference_creation_record(actor, request_id)
        except DirectNoteMutationError:
            done = None
        if done is not None:
            return self._reference_creation_response(done, request_id, done.get("message"))
        confirmed = self._confirmed_reference(actor, payload)
        response = self.execute_product(
            message.strip(),
            request_id,
            authenticated_actor=authenticated_actor,
            external_principal=external_principal,
            confirmed_reference=confirmed,
        )
        creation = next(
            (
                action["reference_creation"]
                for action in response.get("actions") or ()
                if isinstance(action, dict) and isinstance(action.get("reference_creation"), dict)
            ),
            None,
        )
        if creation is None:
            raise DirectNoteMutationError(
                str(response.get("product_reason") or "REFERENCE_CREATION_FAILED")
            )
        return self._reference_creation_response(creation, request_id, response.get("message"))

    @staticmethod
    def _reference_creation_response(
        creation: Mapping[str, Any], request_id: str, message: Any
    ) -> dict[str, object]:
        return {
            "kind": "mutation",
            "operation": "note_created_for_reference",
            "note_id": creation["created_note_id"],
            "history": {"status": "recorded"},
            "message": message if isinstance(message, str) else None,
            "details": {
                "source_note_id": creation["source_note_id"],
                "created": {
                    "id": creation["created_note_id"],
                    "name": creation["created_name"],
                    "type": creation["created_type"],
                },
                "request_id": request_id,
                "undo": "reference_creation",
            },
        }

    def _undo_reference_creation(
        self,
        actor: str,
        payload: Mapping[str, Any],
        authenticated_actor: AuthenticatedActorContext | None,
        external_principal: ExternalPrincipal | None,
    ) -> dict[str, object]:
        if (
            set(payload) != {"creation_request_id", "request_id"}
            or not isinstance(payload.get("request_id"), str)
            or self.direct_notes_mutations is None
            or self.notes_mutation_actor is None
        ):
            raise ValueError("Notes undo-creation payload is invalid")
        record = self._reference_creation_record(actor, payload.get("creation_request_id"))
        with self._execute_lock:
            result = self.direct_notes_mutations.undo_reference_creation(
                record=record,
                request_id=payload["request_id"],
                actor=self.notes_mutation_actor(authenticated_actor, external_principal),
                now=_current_time()["timestamp"],
            )
            affected = {record["created_note_id"], record.get("source_note_id")}
            try:
                if self.refresh_affected_indexes is None:
                    self.refresh_indexes()
                else:
                    self.refresh_affected_indexes(
                        tuple(sorted(item for item in affected if isinstance(item, str)))
                    )
            except Exception:
                self._queue_index_dirty = True
                raise
        return {
            "kind": "mutation",
            "operation": result.operation,
            "note_id": result.note_id,
            "history": {"status": result.history.status.value},
            "details": dict(result.details or {}),
        }

    def _fact_request_context(
        self, actor: str, fact_request_id: str
    ) -> tuple[str, list[dict[str, str]]] | None:
        """The person's message whose queued unit wrote a fact, and the turns before it.

        A queued unit writes with ``unit-sha256([request_id, unit_id])``; a direct request with
        its own ID. Only this person's conversations are read.
        """
        root = self.conversation_root_resolver.resolve(actor)

        def wrote(request_id: str) -> bool:
            if request_id == fact_request_id:
                return True
            # The queue runs a request as ``sha256([actor, request_id])`` and each unit as
            # ``unit-sha256([queue id, unit])`` (fixed 26/12/2026: only the second form was tried).
            queue_id = hashlib.sha256(
                json.dumps([actor, request_id], ensure_ascii=False).encode()
            ).hexdigest()
            return any(
                "unit-" + hashlib.sha256(json.dumps([base, str(unit)]).encode()).hexdigest()
                == fact_request_id
                for base in (queue_id, request_id)
                for unit in range(32)
            )

        try:
            conversations = LocalConversationStore.list_conversations(
                root, workspace=self.queue_workspace, include_archived=True
            )
        except ConversationError:
            return None
        for item in conversations:
            try:
                found = LocalConversationStore(root, item["conversation_id"]).request_context(wrote)
            except (ConversationError, KeyError):
                continue
            if found is not None:
                return found
        return None

    def _keep_reference_creations(self, receipt: Mapping[str, Any], response: dict) -> None:
        """Keep what a confirmed-reference WRITE changed for its exact undo, server-side only."""
        for action in response.get("actions") or ():
            creation = action.get("reference_creation") if isinstance(action, dict) else None
            if not isinstance(creation, dict) or "changes" not in creation:
                continue
            if self.conversation_root_resolver is not None:
                path = (
                    self.conversation_root_resolver.resolve(receipt["actor"])
                    / "reference-creations"
                    / f"{receipt['request_id']}.json"
                )
                path.parent.mkdir(parents=True, exist_ok=True)
                LocalConversationStore._write(
                    path,
                    {
                        **creation,
                        "request_id": receipt["request_id"],
                        "message": response.get("message"),
                    },
                )
            action["reference_creation"] = {k: v for k, v in creation.items() if k != "changes"}

    def _reference_creation_record(self, actor: str, request_id: str) -> dict[str, Any]:
        if (
            self.conversation_root_resolver is None
            or not isinstance(request_id, str)
            or re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", request_id) is None
        ):
            raise DirectNoteMutationError("UNDO_UNAVAILABLE")
        path = (
            self.conversation_root_resolver.resolve(actor)
            / "reference-creations"
            / f"{request_id}.json"
        )
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise DirectNoteMutationError("UNDO_UNAVAILABLE") from error

    def _checked_attachments(
        self, attachments: Sequence[str], conversation_id: str | None
    ) -> tuple[str, ...]:
        """Photos sent with a message (#188): stored photos of this account, at most
        ``MAX_ATTACHMENTS``, in a queued conversation. Only their names travel."""
        names = tuple(dict.fromkeys(attachments))
        if not names:
            return ()
        root = (
            self.direct_notes_mutations.repository.root
            if self.direct_notes_mutations is not None
            else None
        )
        if (
            len(names) > note_assets.MAX_ATTACHMENTS
            or self.operation_queue is None
            or conversation_id is None
            or root is None
            or any(
                not note_assets.is_asset_name(name)
                or not name.endswith(".webp")
                or note_assets.asset_store(root).get(name) is None
                for name in names
            )
        ):
            raise ValueError("attachments must be photos stored for this account")
        return names

    def _origin_note(self, note_id: str, conversation_id: str | None) -> dict[str, str]:
        """The note a thread is opened from: an active note this person can open, or refused.

        A permission check on data, as for an addressed agent; what the message means is still
        the planner's decision.
        """
        if self.operation_queue is None or conversation_id is None or self.notes_service is None:
            raise note_origins.NoteOriginError("origin note is not available")
        try:
            note = self.notes_service.detail(note_id).note
        except (NotesQueryError, ValueError, KeyError) as error:
            raise note_origins.NoteOriginError("origin note is not available") from error
        return {"note_id": note.id, "name": note.name, "type": note.type}

    def _address_odyssey(self, actor: str, conversation_id: str) -> None:
        """Record that the conversation is with Odyssey again (caller holds the lock)."""
        if self.conversation_root_resolver is None:
            return
        root = self.conversation_root_resolver.resolve(actor)
        try:
            state = conversation_agents.read_state(root, conversation_id, self.queue_workspace)
            if state["agent"] != conversation_agents.ODYSSEY:
                conversation_agents.write_state(
                    root,
                    conversation_id,
                    conversation_agents.ODYSSEY,
                    draft_id=state["draft_id"],
                    now=_current_time()["timestamp"],
                    workspace=self.queue_workspace,
                )
        except conversation_agents.ConversationAgentError:
            pass  # without a readable record the conversation is already Odyssey's

    def _agent_handoff(
        self,
        actor: str,
        conversation_id: str | None,
        request_id: str,
        message: str,
        response: dict[str, Any],
    ) -> dict[str, Any]:
        """Let Hefesto take a turn the existing routing gave to schema design.

        The single agent chose SUPPORT and the guide named a schema change (``forge_proposal``):
        that semantic decision, not a rule here, hands the person's message to Hefesto in the same
        conversation, on the draft bound to it. The answer says so instead of offering a button.
        Idempotent by request: a turn already handed over is never started again.
        """
        presentations = response.get("presentations")
        proposed = isinstance(presentations, list) and any(
            isinstance(item, Mapping) and isinstance(item.get("forge_proposal"), Mapping)
            for item in presentations
        )
        if not proposed:
            # Every message reaches Odyssey first: one the plan gave to no other agent brings
            # the conversation back to Odyssey (its bound draft stays for a later handoff).
            self._return_to_odyssey(actor, conversation_id, response)
            return response
        if (
            conversation_id is None
            or self.forge_repository is None
            or self.canonical_schema is None
            or self.hefesto_evolver is None
            or self.forge_simulator is None
            or self.conversation_root_resolver is None
        ):
            return response
        workspace = self.queue_workspace
        root = self.conversation_root_resolver.resolve(actor)
        turn_id = conversation_agents.relayed_turn_id(request_id)
        try:
            with self._conversation_lock:
                state = conversation_agents.read_state(root, conversation_id, workspace)
                draft_id = state["draft_id"] or conversation_agents.bound_draft_id(
                    actor, conversation_id
                )
                # Hefesto already talking on this draft: a continuation, not a new handoff. The
                # first decision is kept on the draft entry, so a recovered delivery says the same.
                recorded = next(
                    (
                        row
                        for row in forge_threads.with_request_ids(
                            self._existing_draft_history(workspace, actor, draft_id)
                        )
                        if row.get("role") == "user" and row.get("request_id") == turn_id
                    ),
                    None,
                )
                continuing = (
                    recorded.get("continued") is True
                    if recorded is not None
                    else state["agent"] == conversation_agents.HEFESTO
                    and state["draft_id"] == draft_id
                )
                try:
                    draft = self.forge_repository.get(workspace, actor, draft_id)
                except ForgeError:
                    draft = self.forge_repository.create(
                        workspace,
                        actor,
                        draft_id,
                        self.canonical_schema,
                        {"kind": "evolve", "conversation_id": conversation_id},
                    )
                draft = self._attach_review_case(workspace, actor, root, conversation_id, draft)
                conversation_agents.write_state(
                    root,
                    conversation_id,
                    conversation_agents.HEFESTO,
                    draft_id=draft_id,
                    now=_current_time()["timestamp"],
                    workspace=workspace,
                )
            history = forge_threads.with_request_ids(draft["history"])
            if not any(row.get("request_id") == turn_id for row in history):
                self._start_forge_evolve_turn(
                    workspace,
                    actor,
                    draft,
                    {
                        "draft_id": draft_id,
                        "expected_revision": draft["revision"],
                        "message": _relayed_message(response, message),
                        "language": LocalConversationStore.load_interface_language(root) or "en",
                        "request_id": turn_id,
                        "use_vault": False,
                        "relayed_from": request_id,
                        "continued": continuing,
                    },
                )
        except (
            ForgeError,
            ConversationError,
            conversation_agents.ConversationAgentError,
            ValueError,
        ):
            # Without a working handoff the guide's own answer and its Forge action remain.
            return response
        notices = _CONTINUE_NOTICE if continuing else _HANDOFF_NOTICE
        notice = notices.get(
            LocalConversationStore.load_interface_language(root) or "en", notices["en"]
        )
        handed = dict(response)
        handed["presentations"] = []
        for item in presentations:
            if isinstance(item, Mapping) and isinstance(item.get("forge_proposal"), Mapping):
                before = item.get("text")
                item = {
                    key: value
                    for key, value in item.items()
                    if key not in {"forge_proposal", "feedback_report", "feedback_report_original"}
                }
                item |= {"text": notice, "speaker_id": conversation_agents.HEFESTO}
                if isinstance(handed.get("message"), str) and isinstance(before, str):
                    handed["message"] = handed["message"].replace(before, notice)
            handed["presentations"].append(item)
        if not any(
            isinstance(item, Mapping) and isinstance(item.get("feedback_report"), str)
            for item in handed["presentations"]
        ):
            # The guide's report belonged to the turn Hefesto took: no «send report» stays on it.
            handed.pop("feedback_report", None)
            handed.pop("feedback_report_original", None)
        if len(handed["presentations"]) == 1:
            handed["speaker_id"] = conversation_agents.HEFESTO
        handed["agent_handoff"] = {"agent": conversation_agents.HEFESTO}
        return handed

    def _existing_draft_history(
        self, workspace: str, actor: str, draft_id: str
    ) -> list[Mapping[str, Any]]:
        try:
            return list(self.forge_repository.get(workspace, actor, draft_id)["history"])
        except ForgeError:
            return []

    def _return_to_odyssey(
        self, actor: str, conversation_id: str | None, response: Mapping[str, Any]
    ) -> None:
        """Odyssey answered this turn: the conversation is Odyssey's again, draft still bound."""
        if (
            conversation_id is None
            or self.conversation_root_resolver is None
            or response.get("status") in {"failed", "cancelled"}
            or forge_threads.draft_id_of(conversation_id) is not None
        ):
            return
        root = self.conversation_root_resolver.resolve(actor)
        try:
            with self._conversation_lock:
                state = conversation_agents.read_state(root, conversation_id, self.queue_workspace)
                if state["agent"] == conversation_agents.ODYSSEY:
                    return
                conversation_agents.write_state(
                    root,
                    conversation_id,
                    conversation_agents.ODYSSEY,
                    draft_id=state["draft_id"],
                    now=_current_time()["timestamp"],
                    workspace=self.queue_workspace,
                )
        except conversation_agents.ConversationAgentError:
            return

    def _bound_conversation_history(
        self, actor: str, draft: Mapping[str, Any], turn: Mapping[str, Any]
    ) -> list[dict[str, str]] | None:
        """For a draft bound to a conversation, that conversation's recent turns, with speakers.

        Hefesto then sees what the person and Odyssey said before the handoff and between its
        own turns, not only its draft. The current message is excluded (it is the user message).
        ``None`` keeps the draft's own history (unbound drafts, or the thread cannot be read).
        """
        conversation_id = draft["scope"].get("conversation_id")
        root = self._hefesto_root(actor)
        if not isinstance(conversation_id, str) or root is None:
            return None
        current = turn.get("relayed_from") or turn.get("request_id")
        try:
            with self._conversation_lock:
                turns = LocalConversationStore(root, conversation_id).recent_context(
                    exclude_request_id=current if isinstance(current, str) else None,
                    max_turns=_BOUND_HISTORY_MAX_TURNS,
                    max_bytes=_BOUND_HISTORY_MAX_BYTES,
                    with_speakers=True,
                )
        except (ConversationError, ValueError, OSError):
            return None
        return _named_turns(turns)

    def _attach_review_case(
        self,
        workspace: str,
        actor: str,
        root: Path,
        conversation_id: str,
        draft: dict[str, Any],
    ) -> dict[str, Any]:
        """A review's case goes to Hefesto's draft once, silently: the card already shows it."""
        if any(row.get("role") == "case" for row in draft["history"]):
            return draft
        try:
            record = review_threads.read_record(root, conversation_id, workspace)
        except review_threads.ReviewError:
            return draft
        if record is None:
            return draft
        case = load_forge_case(
            root, record["request_id"], record["source_conversation_id"], workspace=workspace
        )
        if case is None:
            return draft
        return self.forge_repository.update(
            workspace,
            actor,
            str(draft["draft_id"]),
            int(draft["revision"]),
            draft["document"],
            {"role": "case", "case": case, "request_id": f"hefesto-case-{draft['revision']}"},
        )

    def _review_list_state(self, root: Path, item: dict[str, object]) -> None:
        """Give a review conversation its title, its own state and the request it reviews.

        A conversation opened from a note also carries that note, for its header.
        """
        try:
            origin = note_origins.read_origin(
                root, str(item.get("conversation_id", "")), self.queue_workspace
            )
        except note_origins.NoteOriginError:
            origin = None
        if origin is not None:
            item["origin_note"] = origin
        try:
            record = review_threads.read_record(
                root, str(item.get("conversation_id", "")), self.queue_workspace
            )
        except review_threads.ReviewError:
            return
        if record is not None:
            item["review"] = {
                "title": record["title"],
                "state": record["state"],
                "request_id": record["request_id"],
                "source_conversation_id": record["source_conversation_id"],
            }

    def _hefesto_root(self, actor: str) -> Path | None:
        """This actor's own conversation store, where Hefesto threads live."""
        if self.conversation_root_resolver is None:
            return None
        return self.conversation_root_resolver.resolve(actor)

    def _hefesto_say(self, actor: str, draft: Mapping[str, Any], entry: Mapping[str, Any]) -> None:
        """Add one draft entry to the draft's thread (idempotent by request ID and role)."""
        root = self._hefesto_root(actor)
        if root is None:
            return
        # The same lock as Odyssey's turns: a bound conversation has two writers.
        with self._conversation_lock:
            conversation_id = forge_threads.ensure_thread(root, draft, now=_forge_now())
            forge_threads.append_entry(root, conversation_id, entry, now=_forge_now())

    def _start_forge_evolve_turn(
        self,
        workspace: str,
        actor: str,
        draft: Mapping[str, Any],
        payload: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Record the user's message and run Hefesto's evolve turn in the background.

        Simulations take minutes, longer than one HTTP request may stay open, so the turn
        runs on its own thread and the page follows it through ``forge_load``. The draft
        changes only at the end, in one revision with the assistant's entry.
        """
        if self.hefesto_evolver is None or self.forge_simulator is None:
            raise ValueError("Hefesto schema evolution is unavailable")
        draft_id = str(draft["draft_id"])
        request_id = payload.get("request_id")
        history = forge_threads.with_request_ids(draft["history"])
        sent = (
            next(
                (
                    row
                    for row in history
                    if row.get("role") == "user" and row["request_id"] == request_id
                ),
                None,
            )
            if isinstance(request_id, str)
            else None
        )
        answered = sent is not None and any(
            row.get("role") == "assistant" and row["request_id"] == request_id for row in history
        )
        with self._forge_jobs_lock:
            running = self._forge_jobs.get(draft_id)
            busy = running is not None and running["state"] == "running"
            # The same turn sent again (lost response, reopened page) is followed, not rerun.
            repeated = sent is not None and (busy or answered)
            if not repeated:
                if busy:
                    raise ForgeError("a Hefesto turn is already running for this draft")
                if sent is None and draft["revision"] != payload["expected_revision"]:
                    raise ForgeError("stale draft revision")
                job: dict[str, Any] = {"state": "running", "events": []}
                self._forge_jobs[draft_id] = job
        if repeated:
            return {
                "kind": "forge_turn",
                "state": "running" if busy else "done",
                "assistant_text": "",
                "draft": self._forge_loaded(workspace, actor, draft),
            }
        try:
            if sent is not None:
                # Retry of an interrupted turn: the message is already recorded once.
                updated = draft
                entry = sent
            else:
                entry = {
                    "role": "user",
                    "text": payload["message"],
                    "request_id": request_id
                    if isinstance(request_id, str)
                    else f"hefesto-turn-{draft['revision']}",
                    "use_vault": payload.get("use_vault") is True,
                    **(
                        {"relayed_from": payload["relayed_from"]}
                        if isinstance(payload.get("relayed_from"), str)
                        else {}
                    ),
                    **({"continued": True} if payload.get("continued") is True else {}),
                }
                updated = self.forge_repository.update(
                    workspace,
                    actor,
                    draft_id,
                    int(payload["expected_revision"]),
                    draft["document"],
                    entry,
                )
            self._hefesto_say(actor, updated, entry)
        except Exception:
            with self._forge_jobs_lock:
                self._forge_jobs.pop(draft_id, None)
            raise
        language = str(payload.get("language", "en"))[:2]
        Thread(
            target=self._run_forge_evolve_turn,
            args=(workspace, actor, updated, str(entry["text"]), language, job, entry),
            name=f"hefesto-evolve-{draft_id[:12]}",
            daemon=True,
        ).start()
        return {
            "kind": "forge_turn",
            "state": "running",
            "assistant_text": "",
            "draft": self._forge_loaded(workspace, actor, updated),
        }

    def _run_forge_evolve_turn(
        self,
        workspace: str,
        actor: str,
        draft: Mapping[str, Any],
        message: str,
        language: str,
        job: dict[str, Any],
        turn: Mapping[str, Any] | None = None,
    ) -> None:
        from odyssey_core.planner_capabilities import build_write_capabilities

        published = self.canonical_schema
        turn = turn or {}
        # The user's own notes reach the simulation only if they chose it for this turn (or,
        # in drafts made before that choice was per turn, for the whole draft).
        use_vault = turn.get("use_vault") is True or draft["scope"].get("_use_vault") is True
        previous = next(
            (
                row
                for row in reversed(draft["history"])
                if row.get("role") == "assistant" and isinstance(row.get("changes"), list)
            ),
            {},
        )
        state: dict[str, Any] = {
            "changes": list(previous.get("changes", [])),
            "candidate": draft["document"],
        }

        def progress(event: Mapping[str, Any]) -> None:
            with self._forge_jobs_lock:
                job["events"].append(dict(event))

        def apply_changes(changes: list[Mapping[str, Any]]) -> Mapping[str, Any]:
            try:
                candidate = compose_evolve_proposal(published, changes)
            except ForgeError as error:
                return {"accepted": False, "error": str(error)}
            state["changes"], state["candidate"] = changes, candidate
            progress({"stage": "proposed", "changes": len(changes)})
            return {"accepted": True, "summary": _forge_change_summary(published, candidate)}

        hefesto_usage: list[dict[str, Any] | None] = []
        simulation_calls: list[Mapping[str, Any]] = []

        def simulate(messages: list[str], which: str) -> list[Mapping[str, Any]]:
            schema = state["candidate"] if which == "proposed" else published
            results = []
            for index, text in enumerate(messages):
                progress(
                    {
                        "stage": "simulating",
                        "schema": which,
                        "index": index + 1,
                        "total": len(messages),
                        "message": text[:200],
                    }
                )
                with self._forge_simulation_lock:
                    result = dict(self.forge_simulator(schema, text, actor, use_vault))
                simulation_calls.extend(result.pop(SIMULATION_PROVIDER_CALLS, None) or ())
                if result.get("state") == "failed":
                    # A technical failure says nothing about the schema: one more attempt,
                    # then it is reported as such (never as a result, never retried in a loop).
                    progress({"stage": "retrying", "schema": which, "index": index + 1})
                    with self._forge_simulation_lock:
                        result = dict(self.forge_simulator(schema, text, actor, use_vault))
                    simulation_calls.extend(result.pop(SIMULATION_PROVIDER_CALLS, None) or ())
                    result["attempts"] = 2
                results.append(result | {"schema": which})
                progress({"stage": "simulated", "schema": which, "state": result.get("state")})
            return results

        history_root = (
            self.conversation_root_resolver.resolve(actor)
            if self.conversation_root_resolver is not None
            else None
        )
        # Read-only access to this actor's own history; another account's root is unreachable.
        cases = (
            {
                "find": lambda query, request_id: find_forge_cases(
                    history_root,
                    query=query,
                    request_id=request_id,
                    workspace=self.queue_workspace,
                ),
                "read": lambda request_id, conversation_id: load_forge_case(
                    history_root, request_id, conversation_id, workspace=self.queue_workspace
                ),
                "notes": self._forge_read_notes,
            }
            if history_root is not None
            else None
        )
        attached = [
            row["case"]
            for row in draft["history"]
            if row.get("role") == "case" and isinstance(row.get("case"), Mapping)
        ]
        try:
            result = self.hefesto_evolver.run(
                {
                    "attached_cases": attached,
                    "previously_read_cases": previous.get("cases", []),
                    "published_schema": _forge_model_catalog(published),
                    "current_changes": state["changes"],
                    "presentation_metadata": _forge_presentation_metadata(
                        state["candidate"], language
                    ),
                    "capabilities": _forge_capability_summary(
                        published, build_write_capabilities(published)
                    ),
                    "previous_simulations": previous.get("simulations", []),
                    "conversation_history": self._bound_conversation_history(actor, draft, turn)
                    or _forge_conversation_history(
                        [
                            row
                            for row in draft["history"]
                            if row is not turn and row.get("request_id") != turn.get("request_id")
                        ]
                        if turn
                        else draft["history"][:-1]
                    ),
                    "user_message": message,
                    "active_language": language,
                    "simulation_context": "user_notes" if use_vault else "empty_vault",
                },
                apply_changes,
                simulate,
                progress,
                cases,
                usage=hefesto_usage,
            )
            entry = {
                "role": "assistant",
                "text": result.get("assistant_text")
                or _FORGE_EVOLVE_INCOMPLETE.get(language, _FORGE_EVOLVE_INCOMPLETE["en"]),
                "explanation": result.get("explanation", ""),
                "goal": result.get("goal", ""),
                "assessment": result.get("assessment", "not_simulated"),
                "outcome": result.get("outcome", "no_change"),
                "example_messages": list(result.get("example_messages", [])),
                "simulation_reviews": list(result.get("simulation_reviews", [])),
                "untested": result.get("untested", ""),
                "changes": state["changes"],
                "change_summary": _forge_change_summary(published, state["candidate"]),
                "simulations": list(result.get("simulations", [])),
                "cases": list(result.get("cases", [])),
                **({"incomplete": True} if result.get("incomplete") else {}),
            }
            final_state = "done"
        except Exception as error:  # surfaced to the user; the draft keeps its last proposal
            entry = {
                "role": "assistant",
                "text": _FORGE_EVOLVE_FAILED.get(language, _FORGE_EVOLVE_FAILED["en"]),
                "explanation": type(error).__name__,
                "outcome": "no_change",
                "assessment": "not_simulated",
                "changes": state["changes"],
                "failed": True,
            }
            final_state = "failed"
        cost = estimate_cost(
            [
                *(
                    (
                        "hefesto",
                        {"model": getattr(self.hefesto_evolver, "model", None), "usage": usage},
                    )
                    for usage in hefesto_usage
                ),
                *(("simulation", call) for call in simulation_calls),
            ],
            load_pricing(),
        )
        if cost is not None:
            entry["estimated_cost"] = cost
        if turn.get("request_id"):
            entry["request_id"] = turn["request_id"]
        try:
            saved = self.forge_repository.update(
                workspace,
                actor,
                str(draft["draft_id"]),
                int(draft["revision"]),
                state["candidate"],
                entry,
            )
            if turn.get("request_id"):
                self._hefesto_say(actor, saved, entry)
        except Exception:
            final_state = "failed"
        with self._forge_jobs_lock:
            job["state"] = final_state

    def _forge_read_notes(self, note_ids: list[str]) -> list[dict[str, Any]]:
        """Hefesto's read-only view of up to five current notes, through the Notes service."""
        if self.notes_service is None:
            return []
        notes: list[dict[str, Any]] = []
        for note_id in [str(item) for item in note_ids][:5]:
            try:
                detail = self.notes_service.detail(note_id)
            except Exception:
                notes.append({"id": note_id, "error": "unavailable"})
                continue
            notes.append(
                {
                    "id": detail.note.id,
                    "name": detail.note.name,
                    "type": detail.note.type,
                    "properties": dict(detail.note.properties),
                    "text": detail.body[:2000],
                    "links": [
                        {"id": link.target_id, "name": link.target_name, "type": link.target_type}
                        for link in detail.links[:20]
                    ],
                }
            )
        return notes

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
        if operation.startswith("review_"):
            return self._review_operation(str(actor), operation, payload)
        if operation == "conversation_agent":
            return self._conversation_agent_operation(str(actor), payload)
        if operation == "follow_up":
            return self._follow_up_operation(str(actor), payload)
        if operation in OLIMPO_OPERATIONS:
            return self._olimpo_operation(str(actor), operation, payload)
        if operation in MNEMOSYNE_OPERATIONS:
            return self._mnemosyne_operation(str(actor), operation, payload, authenticated_actor)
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
                created = self.forge_repository.create(
                    workspace,
                    resolved_actor,
                    str(payload["draft_id"]),
                    self.canonical_schema,
                    payload["scope"],
                )
                if concrete_scope(created["scope"]).get("kind") == "evolve":
                    return self._forge_loaded(workspace, resolved_actor, created) | {
                        "kind": "forge_begin"
                    }
                return created | {"kind": "forge_begin"}
            if operation == "forge_load":
                if set(payload) == {"scope"} and isinstance(payload.get("scope"), dict):
                    draft = self.forge_repository.latest(
                        workspace, resolved_actor, payload["scope"]
                    )
                    if draft is None:
                        raise ForgeError("draft unavailable")
                    return self._forge_loaded(workspace, resolved_actor, draft)
                if set(payload) != {"draft_id"}:
                    raise ValueError("Forge load payload is invalid")
                draft = self.forge_repository.get(
                    workspace, resolved_actor, str(payload["draft_id"])
                )
                return self._forge_loaded(workspace, resolved_actor, draft)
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
                scope = concrete_scope(draft["scope"])
                scope_kind = scope.get("kind")
                scoped_type_id = scope.get("type_id") or scope.get("_created_type_id")
                scoped_property_id = scope.get("property_id") or scope.get("_created_property_id")
                facet_property_ids = {
                    item["id"]
                    for row in draft["document"]["types"]
                    if row["id"] == scoped_type_id
                    for item in row["properties"]
                    if scope.get("_created_facet_id") is not None
                    and item.get("facet") == scope["_created_facet_id"]
                }
                target_in_scope = (
                    target_kind == "type" and type_id == scoped_type_id
                    if scope_kind in {"edit_type", "create_type"}
                    else target_kind == "property"
                    and type_id == scoped_type_id
                    and property_id in facet_property_ids
                    if scope_kind == "add_facet"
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
                published_draft = self.forge_repository.get(
                    workspace, resolved_actor, str(payload["draft_id"])
                )
                if concrete_scope(published_draft["scope"]).get("kind") == "evolve":
                    self._hefesto_say(
                        resolved_actor,
                        published_draft,
                        {
                            "role": "published",
                            "request_id": f"hefesto-published-{payload['expected_revision']}",
                        },
                    )
                    return self._forge_loaded(workspace, resolved_actor, published_draft) | {
                        "kind": "forge_publish"
                    }
                return published_draft | {"kind": "forge_publish"}
            if operation == "forge_decide":
                # The person's explicit decisions about the conversation itself: close or
                # reopen it, and save or skip the offered example. Recorded, never inferred.
                if (
                    set(payload) != {"draft_id", "expected_revision", "decision"}
                    or payload.get("decision") not in forge_threads.DECISIONS
                    or not isinstance(payload.get("expected_revision"), int)
                ):
                    raise ValueError("Forge decision payload is invalid")
                updated = self._record_forge_decision(
                    resolved_actor,
                    str(payload["draft_id"]),
                    int(payload["expected_revision"]),
                    str(payload["decision"]),
                )
                return self._forge_loaded(workspace, resolved_actor, updated) | {
                    "kind": "forge_decide"
                }
            if operation == "forge_case":
                # Attach one of this actor's own past requests to an evolve draft (read-only).
                required = {"draft_id", "expected_revision", "request_id", "conversation_id"}
                if set(payload) != required or not all(
                    isinstance(payload[key], str) and payload[key]
                    for key in ("draft_id", "request_id", "conversation_id")
                ):
                    raise ValueError("Forge case payload is invalid")
                draft = self.forge_repository.get(
                    workspace, resolved_actor, str(payload["draft_id"])
                )
                if draft["scope"].get("kind") != "evolve":
                    raise ForgeError("cases attach only to a schema-evolution draft")
                if self.conversation_root_resolver is None:
                    raise ForgeError("case unavailable")
                case = load_forge_case(
                    self.conversation_root_resolver.resolve(resolved_actor),
                    str(payload["request_id"]),
                    str(payload["conversation_id"]),
                    workspace=self.queue_workspace,
                )
                if case is None:
                    raise ForgeError("case unavailable")
                entry = {
                    "role": "case",
                    "case": case,
                    "request_id": f"hefesto-case-{draft['revision']}",
                }
                updated = self.forge_repository.update(
                    workspace,
                    resolved_actor,
                    str(payload["draft_id"]),
                    int(payload["expected_revision"]),
                    draft["document"],
                    entry,
                )
                self._hefesto_say(resolved_actor, updated, entry)
                return self._forge_loaded(workspace, resolved_actor, updated) | {
                    "kind": "forge_case"
                }
            if operation == "forge_turn":
                required = {"draft_id", "expected_revision", "message"}
                allowed = required | {"language", "request_id", "use_vault"}
                if (
                    not required.issubset(payload)
                    or set(payload) - allowed
                    or not isinstance(payload.get("message"), str)
                    or ("request_id" in payload and not _forge_turn_id(payload["request_id"]))
                    or ("use_vault" in payload and not isinstance(payload["use_vault"], bool))
                ):
                    raise ValueError("Forge turn payload is invalid")
                draft = self.forge_repository.get(
                    workspace, resolved_actor, str(payload["draft_id"])
                )
                if concrete_scope(draft["scope"]).get("kind") == "evolve":
                    # Revision is checked there, after recognising a turn sent twice.
                    return self._start_forge_evolve_turn(workspace, resolved_actor, draft, payload)
                if draft["revision"] != payload["expected_revision"]:
                    raise ForgeError("stale draft revision")
                if self.hefesto_designer is None:
                    raise ValueError("Hefesto is unavailable")
                from odyssey_core.planner_capabilities import build_write_capabilities

                language = str(payload.get("language", "en"))[:2]
                history = _forge_conversation_history(draft["history"])
                working_scope = concrete_scope(draft["scope"])
                scope = {
                    key: value for key, value in working_scope.items() if not key.startswith("_")
                }
                for field in ("type_id", "property_id", "facet_id"):
                    created_id = working_scope.get(f"_created_{field}")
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
                        type_id = concrete_scope(draft["scope"]).get(
                            "_created_type_id"
                        ) or concrete_scope(draft["scope"]).get("type_id")
                        if type_id is None and isinstance(response.get("target"), Mapping):
                            type_id = response["target"].get("type_id")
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
        if operation in {"query", "query_batch"}:
            if operation == "query":
                queries: object = [payload]
            else:
                # Hades P3: the Notes list asks for the first page of every note type in one
                # request; each query is answered exactly as the "query" operation answers it.
                queries = payload.get("queries")
                if (
                    set(payload) != {"queries"}
                    or not isinstance(queries, list)
                    or not 1 <= len(queries) <= 32
                    or any(not isinstance(item, Mapping) for item in queries)
                ):
                    raise ValueError("Notes query batch payload is invalid")
            pages = [
                _project_identity_presentation(
                    _notes_to_response(
                        self.notes_service.query(
                            mode=str(item.get("mode", "feed")),
                            query=str(item.get("query", "")),
                            filters=item.get("filters", ()),
                            sort=str(item.get("sort", "relevance")),
                            page_size=item.get("page_size", 20),
                            cursor=item.get("cursor"),
                            snapshot_ids=item.get("snapshot_ids", ()),
                            as_of=item.get("as_of"),
                            embedder=self.notes_embedder
                            if item.get("mode") == "intelligent"
                            else None,
                        )
                    ),
                    self_note_id,
                )
                for item in queries
            ]
            return pages[0] if operation == "query" else {"kind": "page_batch", "pages": pages}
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
            response = _project_identity_presentation(
                _notes_to_response(self.notes_service.detail(payload["note_id"])), self_note_id
            )
            repository = getattr(self.notes_service, "repository", None)
            if repository is not None:
                _attach_asset_sources(response, repository.root)
            # The app that owns the note's type (NoteSchema managed_by), so the browser can show
            # an application-managed note through that app instead of the generic editor.
            note_type = (response.get("note") or {}).get("type")
            managed_by = next(
                (
                    item.get("managed_by")
                    for item in (getattr(self.notes_service, "schema", None) or {}).get("types", [])
                    if isinstance(item, Mapping) and item.get("id") == note_type
                ),
                None,
            )
            if isinstance(managed_by, str):
                response["managed_by"] = managed_by
            return response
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
        if operation == "hierarchy":
            allowed = {"note_id", "direction", "field", "page_size", "cursor"}
            if set(payload) - allowed or not isinstance(payload.get("note_id"), str):
                raise ValueError("Notes hierarchy payload is invalid")
            return _project_identity_presentation(
                _notes_to_response(
                    self.notes_service.hierarchy(
                        payload["note_id"],
                        direction=str(payload.get("direction", "ancestors")),
                        field=payload.get("field"),
                        page_size=payload.get("page_size", 20),
                        cursor=payload.get("cursor"),
                    )
                ),
                self_note_id,
            )
        if operation == "create_note_for_reference" and "message" in payload:
            return self._create_note_with_hermes(
                str(actor), payload, authenticated_actor, external_principal
            )
        if operation == "undo_reference_creation":
            return self._undo_reference_creation(
                str(actor), payload, authenticated_actor, external_principal
            )
        if operation == "undo_editorial_edit":
            if set(payload) != {"undo_id", "request_id"} or not all(
                isinstance(payload[key], str) for key in payload
            ):
                raise ValueError("Notes undo payload is invalid")
            return self.undo_editorial_edit(
                payload["undo_id"], payload["request_id"], authenticated_actor, external_principal
            )
        if operation in {
            "delete_fact",
            "delete_note",
            "edit_metadata",
            "update_fact_reference",
            "anchor_fact_span",
            "create_note_for_reference",
            "undo_create_note_for_reference",
            "insert_rich_block",
            "remove_rich_block",
            "edit_note_content",
        }:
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
                    elif operation == "anchor_fact_span":
                        modes = {"target_id", "target_ids", "pending", "clear"}
                        if (
                            set(payload) - modes
                            != {
                                "note_id",
                                "fact_locator",
                                "mention",
                                "expected_revision",
                                "expected_source_hash",
                                "request_id",
                            }
                            or len(set(payload) & modes) != 1
                            or not isinstance(payload.get("fact_locator"), str)
                            or not isinstance(payload.get("mention"), str)
                        ):
                            raise ValueError("Notes fact span payload is invalid")
                        result = self.direct_notes_mutations.anchor_fact_span(
                            **common,
                            fact_locator=payload["fact_locator"],
                            mention=payload["mention"],
                            target_id=payload.get("target_id"),
                            target_ids=payload.get("target_ids"),
                            pending=payload.get("pending", False),
                            clear=payload.get("clear", False),
                        )
                    elif operation == "create_note_for_reference":
                        if set(payload) != {
                            "note_id",
                            "fact_locator",
                            "reference_index",
                            "new_note",
                            "expected_revision",
                            "expected_source_hash",
                            "request_id",
                        } or not (
                            isinstance(payload.get("fact_locator"), str)
                            and isinstance(payload.get("new_note"), dict)
                            and set(payload["new_note"]) == {"type", "name"}
                            and isinstance(payload["new_note"].get("type"), str)
                            and isinstance(payload["new_note"].get("name"), str)
                        ):
                            raise ValueError("Notes create-for-reference payload is invalid")
                        result = self.direct_notes_mutations.create_note_for_reference(
                            **common,
                            fact_locator=payload["fact_locator"],
                            reference_index=payload["reference_index"],
                            new_type=payload["new_note"]["type"],
                            new_name=payload["new_note"]["name"],
                        )
                    elif operation == "undo_create_note_for_reference":
                        if set(payload) != {
                            "note_id",
                            "fact_locator",
                            "reference_index",
                            "created_note_id",
                            "previous_reference",
                            "expected_revision",
                            "expected_source_hash",
                            "request_id",
                        } or not (
                            isinstance(payload.get("fact_locator"), str)
                            and isinstance(payload.get("created_note_id"), str)
                            and isinstance(payload.get("previous_reference"), dict)
                        ):
                            raise ValueError("Notes undo-create payload is invalid")
                        result = self.direct_notes_mutations.undo_create_note_for_reference(
                            **common,
                            fact_locator=payload["fact_locator"],
                            reference_index=payload["reference_index"],
                            created_note_id=payload["created_note_id"],
                            previous_reference=payload["previous_reference"],
                        )
                    elif operation == "insert_rich_block":
                        if set(payload) != {
                            "note_id",
                            "block",
                            "expected_revision",
                            "expected_source_hash",
                            "request_id",
                        } or not isinstance(payload.get("block"), dict):
                            raise ValueError("Notes rich block payload is invalid")
                        result = self.direct_notes_mutations.insert_rich_block(
                            **common, block=payload["block"]
                        )
                    elif operation == "edit_note_content":
                        # #187: order and edit the editorial content; the history never changes.
                        if set(payload) != {
                            "note_id",
                            "blocks",
                            "expected_revision",
                            "expected_source_hash",
                            "request_id",
                        } or not isinstance(payload.get("blocks"), list):
                            raise ValueError("Notes content payload is invalid")
                        result = self.direct_notes_mutations.edit_note_content(
                            **common, blocks=payload["blocks"]
                        )
                    elif operation == "remove_rich_block":
                        if set(payload) != {
                            "note_id",
                            "block_id",
                            "expected_revision",
                            "expected_source_hash",
                            "request_id",
                        } or not isinstance(payload.get("block_id"), str):
                            raise ValueError("Notes rich block payload is invalid")
                        result = self.direct_notes_mutations.remove_rich_block(
                            **common, block_id=payload["block_id"]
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
                        details = getattr(result, "details", None) or {}
                        affected = {
                            result.note_id,
                            *([details["source_note_id"]] if details.get("source_note_id") else []),
                        }
                        if operation == "undo_create_note_for_reference":
                            affected.add(payload["created_note_id"])
                        self.refresh_affected_indexes(tuple(sorted(affected)))
                except Exception:
                    self._queue_index_dirty = True
                    raise
            return {
                "kind": "mutation",
                "operation": result.operation,
                "note_id": result.note_id,
                "history": {"status": result.history.status.value},
                **({"details": dict(result.details)} if getattr(result, "details", None) else {}),
            }
        if operation == "link_preview":
            # Optional and off by default (ODYSSEY_LINK_PREVIEWS=1): YouTube title and thumbnail
            # from YouTube's fixed hosts for a link the person pasted; never other hosts.
            if (
                self.direct_notes_mutations is None
                or set(payload) != {"url"}
                or not isinstance(payload.get("url"), str)
            ):
                raise ValueError("Link preview payload is invalid")
            if not link_preview.enabled():
                return {"kind": "link_preview", "available": False, "reason": "disabled"}
            with self._execute_lock:
                return {
                    "kind": "link_preview",
                    **link_preview.preview(
                        payload["url"], self.direct_notes_mutations.repository.root
                    ),
                }
        if operation == "asset_sources":
            # #188: the stored photos a chat turn or a fact names, as sources for the page. Only
            # this account's stored asset names are resolved; nothing else is read.
            names = payload.get("assets")
            if (
                self.direct_notes_mutations is None
                or set(payload) != {"assets"}
                or not isinstance(names, list)
                or not 1 <= len(names) <= 16
                or any(not note_assets.is_asset_name(name) for name in names)
            ):
                raise ValueError("Notes asset sources payload is invalid")
            root = self.direct_notes_mutations.repository.root
            return {
                "kind": "asset_sources",
                "sources": {
                    name: source
                    for name in dict.fromkeys(names)
                    if (source := note_assets.data_url(root, name)) is not None
                },
            }
        if operation == "upload_note_asset":
            # Quirón v1 (28/12/2026): an image or SVG the person adds to their own notes. It is
            # stored by content hash in the account's vault; inserting it is a separate, exact
            # insert_rich_block, so an upload alone changes no note.
            if (
                self.direct_notes_mutations is None
                or set(payload) != {"media_type", "data_base64"}
                or not isinstance(payload.get("media_type"), str)
                or not isinstance(payload.get("data_base64"), str)
            ):
                raise ValueError("Notes asset payload is invalid")
            with self._execute_lock:
                try:
                    stored = note_assets.store(
                        self.direct_notes_mutations.repository.root,
                        payload["media_type"],
                        payload["data_base64"],
                    )
                except note_assets.NoteAssetError as error:
                    raise ValueError(str(error)) from error
            return {
                "kind": "note_asset",
                "asset": stored.name,
                "media_type": stored.media_type,
                "size": stored.size,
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
        if operation == "schedule":
            if (
                set(payload) != {"start_date", "day_count"}
                or not isinstance(payload.get("start_date"), str)
                or type(payload.get("day_count")) is not int
            ):
                raise ValueError("Calendar schedule payload is invalid")
            schedule = self.calendar_service.schedule(
                payload["start_date"], payload["day_count"], _current_time()["timezone"]
            )
            return {
                "kind": "calendar_schedule",
                "start_date": schedule.start_date,
                "day_count": schedule.day_count,
                "timezone": schedule.timezone,
                "days": [
                    {
                        "date": day.date,
                        "all_day": [_schedule_item(item, self_note_id) for item in day.all_day],
                        "timed": [_schedule_item(item, self_note_id) for item in day.timed],
                    }
                    for day in schedule.days
                ],
            }
        if operation == "actionable":
            if payload:
                raise ValueError("Calendar actionable payload is invalid")
            clock = _current_time()
            listing = self.calendar_service.actionable(
                datetime.fromisoformat(clock["timestamp"]), clock["timezone"]
            )

            def entry(item: Any) -> dict[str, object]:
                value: dict[str, object] = {
                    "note_id": item.note_id,
                    "note_type": item.note_type,
                    "name": item.name,
                    "status": item.status,
                    "deadline": item.deadline,
                    "target_date": item.target_date,
                    "planned_start": item.planned_start,
                    "overdue": item.overdue,
                    "recurring": item.recurring,
                    "occurrence_date": item.occurrence_date,
                    "completion_property": item.completion_property,
                }
                if self_note_id is not None and item.note_id == self_note_id:
                    value["identity_role"] = "self"
                return value

            return {
                "kind": "calendar_actionable",
                "now": listing.now,
                "timezone": listing.timezone,
                "overdue": [entry(item) for item in listing.overdue],
                "open": [entry(item) for item in listing.open],
            }
        raise ValueError("Calendar operation is unsupported")

    def reminders(
        self,
        operation: str,
        payload: dict[str, object],
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
    ) -> dict[str, object]:
        """Execute one operational reminder operation for the authenticated actor boundary."""
        actor = self._resolve_actor(authenticated_actor, external_principal)
        if self.reminder_service is None:
            raise ValueError("Reminder service is unavailable")
        if operation.startswith("push_"):
            return self._push_operation(operation, payload, actor)
        return self.reminder_service.execute(operation, payload, actor)

    def _push_operation(
        self, operation: str, payload: dict[str, object], actor: str
    ) -> dict[str, object]:
        """Device subscriptions for Web Push: only after the person's explicit consent."""
        from odyssey_core.reminders import ReminderError

        from .reminders import PUSH_OPERATIONS
        from .web_push import PushError

        if self.web_push is None:
            raise ReminderError("web push is not enabled")
        if self.account_actor is not None and actor != self.account_actor:
            # Fail closed: a dedicated composition's devices belong to its one account.
            raise ReminderError("web push is not enabled")
        if not set(payload) <= PUSH_OPERATIONS[operation]:
            raise ReminderError("push payload is invalid")
        store, workspace = self.web_push["store"], self.reminder_service.workspace
        now = datetime.fromisoformat(_current_time()["timestamp"])
        try:
            if operation == "push_key":
                return {"kind": "push_key", "application_server_key": self.web_push["public_key"]}
            if operation == "push_subscribe":
                label = payload.get("label")
                device = store.subscribe(
                    workspace,
                    actor,
                    payload.get("subscription"),
                    label if isinstance(label, str) else None,
                    now,
                )
                return {"kind": "push_device", "device": device}
            if operation == "push_unsubscribe":
                identifier = payload.get("id")
                if not isinstance(identifier, str):
                    raise PushError("device id is invalid")
                removed = store.unsubscribe(workspace, actor, identifier, now)
                return {"kind": "push_unsubscribed", "id": identifier, "removed": removed}
            return {"kind": "push_devices", "devices": store.devices(workspace, actor)}
        except PushError as error:
            raise ReminderError(str(error)) from error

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
            refresh_substeps: tuple[OperationalSpan, ...] = ()
            refresh_decisions: tuple[OperationalDecision, ...] = ()
            try:
                if self.refresh_affected_indexes is None:
                    self.refresh_indexes()
                else:
                    refreshed = self.refresh_affected_indexes(result.affected_stable_note_ids)
                    if isinstance(refreshed, tuple) and all(
                        isinstance(item, OperationalSpan | OperationalDecision)
                        for item in refreshed
                    ):
                        refresh_substeps = tuple(
                            item for item in refreshed if isinstance(item, OperationalSpan)
                        )
                        # Metrics only: thread CPU, page faults, threads and process memory.
                        refresh_decisions = tuple(
                            item for item in refreshed if isinstance(item, OperationalDecision)
                        )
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
                    substeps=refresh_substeps,
                )
            )
            if refresh_decisions:
                result = replace(
                    result,
                    operational=replace(
                        result.operational,
                        decisions=(*result.operational.decisions, *refresh_decisions),
                    ),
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

    def _property_change_refs(self, note_type: str | None, change: Any) -> dict[str, object]:
        """Name the targets of a note-valued property change, as the schema declares it.

        Stored values stay stable IDs; the names are presentation captured when the effect is
        confirmed, so the thread shows a reference instead of an identifier.
        """
        schema = getattr(self.notes_service, "schema", None) or {}
        declared = next(
            (
                item
                for note_type_def in schema.get("types", ())
                if note_type_def.get("id") == note_type
                for item in note_type_def.get("properties", ())
                if item.get("id") == change.property
            ),
            None,
        )
        if declared is None or declared.get("value_type") not in {"note", "array[note]"}:
            return {}
        values = {
            key: [item for item in (value if isinstance(value, list) else [value]) if item]
            for key, value in (("previous", change.previous), ("current", change.current))
        }
        try:
            names = self.notes_service.reference_summaries(
                [str(item) for items in values.values() for item in items]
            )
        except (NotesQueryError, ValueError, AttributeError):
            return {}
        return {
            f"{key}_refs": [
                {"id": str(item), "name": names[str(item)][0], "type": names[str(item)][1]}
                for item in items
                if str(item) in names
            ]
            for key, items in values.items()
            if any(str(item) in names for item in items)
        }

    def _attach_note_result_snapshot(self, result: ApplicationResult) -> ApplicationResult:
        """Build bounded durable membership from Core-authorized search or mutation evidence.

        Mutation membership comes directly from the Core application result and must never be
        re-searched. A note-set plan remains delegated to the Notes service so this adapter does
        not recreate filtering or ranking at the request, workflow, or browser boundary.
        """
        if result.affected_stable_note_ids:
            try:
                affected = set(result.affected_stable_note_ids)
                unit_effects: list[dict[str, object]] = []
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
                        unit_effects.append(
                            {
                                "note_id": cast(str, unit.stable_note_id),
                                "name": unit.persisted_note_name,
                                "type": unit.persisted_note_type,
                                # Core-confirmed: created by this request or an existing note it
                                # updated; unknown operations carry no claim.
                                **(
                                    {"change": _NOTE_CHANGE[unit.operation]}
                                    if unit.operation in _NOTE_CHANGE
                                    else {}
                                ),
                                "facts": list(unit.persisted_facts),
                                "fact_occurrences": [
                                    {"locator": locator, "text": text}
                                    for locator, text in zip(
                                        unit.persisted_fact_locators,
                                        unit.persisted_facts,
                                        strict=True,
                                    )
                                ],
                                # Core-confirmed: read before the effect and after persistence.
                                "property_changes": [
                                    {
                                        "property": change.property,
                                        "previous": property_change_value(change.previous),
                                        "current": property_change_value(change.current),
                                        **self._property_change_refs(
                                            unit.persisted_note_type, change
                                        ),
                                    }
                                    for change in unit.persisted_property_changes
                                ],
                            }
                        )
                for action in result.action_results:
                    # A note-backed reminder (24/12) is a note card like any other effect.
                    reminder = (action.apolo or {}).get("reminder")
                    if (
                        action.status.value == "completed"
                        and isinstance(reminder, Mapping)
                        and reminder.get("note_path")
                        and reminder.get("id") in affected
                    ):
                        unit_effects.append(
                            {
                                "note_id": reminder["id"],
                                "name": str(reminder.get("text") or reminder["id"]),
                                "type": "reminder",
                                "change": "created" if reminder.get("revision") == 1 else "updated",
                                "facts": [],
                                "fact_occurrences": [],
                                "property_changes": [],
                            }
                        )
                effects_by_id = {
                    effect["note_id"]: effect for effect in merge_note_effects(unit_effects)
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
            follow_ups = []
            for item in conversations:
                self._hefesto_list_state(actor, item)
                self._review_list_state(state_root, item)
                if item.get("conversation_id") == mnemosyne.THREAD_ID:
                    item["agent_messages"] = self._mnemosyne_thread_view(state_root)
                inputs = item.pop("_follow_up", None)
                if isinstance(inputs, Mapping) and not item.get("archived"):
                    follow_ups.append((item, {**inputs, "status": item.get("status")}))
            self._attach_follow_up(actor, state_root, follow_ups)
            self._attach_agent_threads(state_root, conversations)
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
            if before is None and self.conversation_root_resolver is not None:
                root = self.conversation_root_resolver.resolve(actor)
                item: dict[str, Any] = {"conversation_id": conversation_id}
                try:
                    record = review_threads.read_record(root, conversation_id, self.queue_workspace)
                    if record is not None:
                        item["review"] = {"state": record["state"]}
                    self._attach_follow_up(
                        actor,
                        root,
                        [(item, store.follow_up_inputs(workspace=self.queue_workspace))],
                    )
                    page["follow_up"] = item["follow_up"]
                except (review_threads.ReviewError, ConversationError):
                    pass  # the transcript loads; the follow-up is simply not offered
                try:
                    origin = note_origins.read_origin(root, conversation_id, self.queue_workspace)
                except note_origins.NoteOriginError:
                    origin = None
                if origin is not None:
                    page["origin_note"] = origin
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
            return _planner_context(
                self.conversation_root_resolver.resolve(actor),
                conversation_id,
                self._conversation_store(actor, conversation_id),
                request_id,
                self.queue_workspace,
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


def _runtime_version(runtime_root: Path) -> dict[str, str]:
    """The deployed commit the deploy records beside the runtime, when it records one."""
    try:
        value = (runtime_root / "deployed-commit").read_text(encoding="utf-8").strip()
    except OSError:
        return {}
    return {"runtime_version": value} if re.fullmatch(r"[0-9a-f]{7,64}", value) else {}


@dataclass(frozen=True, slots=True)
class PushSettings:
    """How Web Push leaves the process: ``http`` (real push services, VAPID key file and contact)
    or ``record`` (a recorder that reaches no device, for synthetic accounts and pilots)."""

    mode: str
    key_file: Path | None = None
    subject: str | None = None
    record_path: Path | None = None

    def __post_init__(self) -> None:
        if self.mode == "http":
            if self.key_file is None or not (self.subject or "").startswith(
                ("mailto:", "https://")
            ):
                raise ValueError("ODYSSEY_VAPID_SUBJECT must be a mailto: or https: contact")
        elif self.mode != "record":
            raise ValueError("push mode must be http or record")

    @classmethod
    def from_environment(cls) -> PushSettings | None:
        """ODYSSEY_WEB_PUSH=1 with ODYSSEY_VAPID_PRIVATE_KEY_FILE (PEM, 0600) and
        ODYSSEY_VAPID_SUBJECT; off (None) otherwise, and then nothing is sent."""
        if os.environ.get("ODYSSEY_WEB_PUSH") != "1":
            return None
        return cls(
            "http",
            Path(os.environ["ODYSSEY_VAPID_PRIVATE_KEY_FILE"]),
            os.environ["ODYSSEY_VAPID_SUBJECT"],
        )


class RecordingPushSender:
    """Accepts every push (201) and records only its metadata; it never opens a connection."""

    def __init__(self, path: Path | None = None) -> None:
        self.path, self.sent = path, []
        self._lock = Lock()

    def send(self, subscription: Mapping[str, Any], payload: bytes, *, ttl: int, topic: str) -> int:
        row = {
            "subscription_id": subscription.get("id"),
            "actor": subscription.get("actor"),
            "workspace": subscription.get("workspace"),
            "topic": topic,
            "payload": json.loads(payload),
        }
        with self._lock:
            self.sent.append(row)
            if self.path is not None:
                with self.path.open("a", encoding="utf-8") as handle:
                    handle.write(json.dumps(row, ensure_ascii=False) + "\n")
        return 201


@dataclass(frozen=True, slots=True)
class EngineSettings:
    """What one Odyssey process runs with, the same for every account it serves.

    Read once from the environment (``from_environment``) or given explicitly; building a
    composition never reads or changes the process environment beyond this (27/12/2026, B).
    The clock (``TZ``, synthetic ``ODYSSEY_TEST_CLOCK_NOW``) and provider credentials stay
    process-wide by design.
    """

    synthetic_write: bool = False
    write_pipeline: str = "legacy"
    write_planner: str = "chain"
    write_model: str | None = None
    embedding_cache: Path = Path("/data/odyssey/runtime/phase11a-benchmark/embedding-cache")
    context_limit: int = 10
    preparation_parallelism: int = 2
    push: PushSettings | None = None

    @classmethod
    def from_environment(cls) -> EngineSettings:
        return cls(
            synthetic_write=os.environ.get("ODYSSEY_SYNTHETIC_WRITE_PIPELINE") == "1",
            write_pipeline=os.environ.get("ODYSSEY_WRITE_PIPELINE", "legacy").strip().lower(),
            write_planner=os.environ.get("ODYSSEY_WRITE_PLANNER", "chain").strip().lower(),
            write_model=os.environ.get("ODYSSEY_WRITE_MODEL"),
            embedding_cache=_path_env(
                "ODYSSEY_EMBEDDING_CACHE",
                "/data/odyssey/runtime/phase11a-benchmark/embedding-cache",
            ),
            context_limit=_positive_int_env("ODYSSEY_CONTEXT_LIMIT", 10),
            preparation_parallelism=_positive_int_env("ODYSSEY_PREPARATION_PARALLELISM", 2),
            push=PushSettings.from_environment(),
        )


@dataclass(frozen=True, slots=True)
class AccountSettings:
    """One account's own roots and options: its vault, indexes, state and pending work."""

    vault_root: Path
    runtime_root: Path
    state_root: Path
    pending_root: Path
    schema_template_path: Path
    actor: str = "odyssey-runtime"
    reminder_notes: bool = False
    web_push: bool = False  # only the environment-built (personal) runtime starts Web Push
    dedicated: bool = False  # one account per composition (shared engine B); see account_actor

    @classmethod
    def from_environment(cls) -> AccountSettings:
        project_root = Path(__file__).resolve().parents[1]
        pending_root = _path_env("ODYSSEY_PENDING_ROOT", "/data/odyssey/state/pending")
        return cls(
            vault_root=_path_env("ODYSSEY_VAULT_ROOT", "/data/odyssey/vault"),
            runtime_root=_path_env("ODYSSEY_RUNTIME_ROOT", "/data/odyssey/runtime"),
            state_root=_path_env("ODYSSEY_STATE_ROOT", str(pending_root.parent)),
            pending_root=pending_root,
            schema_template_path=_path_env(
                "ODYSSEY_SCHEMA_PATH", str(project_root / "config/note-schema.json")
            ),
            actor=os.environ.get("ODYSSEY_ACTOR", "odyssey-runtime"),
            reminder_notes=os.environ.get("ODYSSEY_REMINDER_NOTES") == "1",
            web_push=os.environ.get("ODYSSEY_WEB_PUSH") == "1",
        )


class _BoundedEmbedder:
    """One embedding model for every composition of the process, used by at most N at a time.

    Measured 26/12 (B-M2): concurrent ONNX calls give identical vectors and no speedup, so the
    default bound is 1; it caps RAM and CPU without changing any result.
    """

    def __init__(self, embedder: Any, slots: int = 1) -> None:
        self._embedder = embedder
        self._slots = BoundedSemaphore(max(1, slots))

    @property
    def model_name(self) -> str:
        return self._embedder.model_name

    @property
    def model_version(self) -> str:
        return self._embedder.model_version

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        with self._slots:
            return self._embedder.embed_documents(texts)

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        with self._slots:
            return self._embedder.embed_queries(texts)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._embedder, name)


class SharedEngine:
    """What compositions of one process share: the settings and one bounded embedding model."""

    def __init__(
        self, settings: EngineSettings, *, embedder: Any = None, embedding_slots: int = 1
    ) -> None:
        self.settings = settings
        self._embedder = embedder
        self._embedding_slots = embedding_slots
        self._lock = Lock()
        self._push: tuple[str, Any] | None = None
        self.push_sender: Any = None  # set for record mode; tests may inject a sender

    def push_backend(self) -> tuple[str, Any] | None:
        """(application server key, sender) shared by every account, or None when push is off."""
        push = self.settings.push
        if push is None:
            return None
        with self._lock:
            if self._push is None:
                from .web_push import HttpPushSender
                from .web_push_crypto import VapidKey

                if push.mode == "http":
                    assert push.key_file is not None and push.subject is not None
                    vapid = VapidKey.load(push.key_file)
                    sender = self.push_sender or HttpPushSender(vapid, push.subject)
                else:
                    # A key that lives only in this process: subscriptions made with it can
                    # never be reached by the real push services through this server.
                    from cryptography.hazmat.primitives import serialization

                    vapid = VapidKey(
                        serialization.load_pem_private_key(VapidKey.generate_pem(), None)
                    )
                    sender = self.push_sender or RecordingPushSender(push.record_path)
                self.push_sender = sender
                self._push = (vapid.application_server_key(), sender)
            return self._push

    @property
    def embedder(self) -> Any:
        with self._lock:
            if self._embedder is None:
                self._embedder = FastEmbedTextEmbedder(
                    cache_dir=self.settings.embedding_cache, local_files_only=True
                )
            if not isinstance(self._embedder, _BoundedEmbedder):
                self._embedder = _BoundedEmbedder(self._embedder, self._embedding_slots)
            return self._embedder


def build_runtime_from_environment() -> RuntimeComposition:
    """Build the production Core composition from environment-owned configuration.

    Returns:
        A persistent-process composition that reuses the local embedder and derived indexes for
        every request while refreshing time-sensitive planner context per call.

    Raises:
        ValueError: If required runtime configuration is invalid.
        OSError: If configured directories or files are unavailable.
    """
    composition = build_runtime(
        AccountSettings.from_environment(), SharedEngine(EngineSettings.from_environment())
    )
    # Off unless ODYSSEY_AGENT_ACTIVATIONS=1; even then only opted-in accounts are visited.
    composition.start_periodic_executor(
        log=lambda line: print(f"odyssey-runtime: {line}", flush=True)
    )
    return composition


def build_runtime(account: AccountSettings, engine: SharedEngine) -> RuntimeComposition:
    """Build one account's composition from explicit settings, sharing the engine's resources.

    Nothing here reads or changes the process environment: two compositions built in one
    process never see each other's roots, planner sessions or reminder reader.
    """
    project_root = Path(__file__).resolve().parents[1]
    settings = engine.settings
    synthetic_write = settings.synthetic_write
    write_pipeline = settings.write_pipeline
    if write_pipeline not in {"legacy", "sequential"}:
        raise ValueError("ODYSSEY_WRITE_PIPELINE must be 'legacy' or 'sequential'")
    if synthetic_write and write_pipeline != "legacy":
        raise ValueError("synthetic and product write pipeline modes are mutually exclusive")
    sequential_write = synthetic_write or write_pipeline == "sequential"
    # Planner of the sequential WRITE pipeline: the specialist chain (default) or the single
    # interpretation agent (V3.3, without Apolo WRITE review). Unsetting it is the rollback.
    write_planner = settings.write_planner
    if write_planner not in {"chain", "single_agent"}:
        raise ValueError("ODYSSEY_WRITE_PLANNER must be 'chain' or 'single_agent'")
    if write_planner == "single_agent" and not sequential_write:
        raise ValueError("ODYSSEY_WRITE_PLANNER=single_agent requires the sequential pipeline")
    planner_class: type[SequentialWritePlanner] = SequentialWritePlanner
    if write_planner == "single_agent":
        from odyssey_runtime.single_agent.planner import AgentWritePlanner

        # This composition's own class: its sessions and reminder reader are never another's.
        planner_class = AgentWritePlanner.for_composition()
    if write_pipeline == "sequential" and settings.write_model != "gpt-6-luna":
        raise ValueError("sequential DEV write pipeline requires the frozen gpt-6-luna model")
    vault_root = account.vault_root
    runtime_root = account.runtime_root
    pending_root = account.pending_root
    state_root = account.state_root
    pending_root.mkdir(parents=True, exist_ok=True)
    schema_template_path = account.schema_template_path
    # ODYSSEY_SCHEMA_PATH is a bootstrap template, never the active publication target.
    schema, schema_path, queue_workspace = _load_workspace_schema(
        schema_template_path, state_root, vault_root, source_root=project_root
    )
    forge_repository = ForgeDraftRepository(state_root / "forge-drafts.sqlite3")
    from .forge import HefestoDesigner

    hefesto_designer = HefestoDesigner()
    from .agent_chat import PersonalAgentResponder
    from .gaia import GaiaDesigner

    gaia_designer = GaiaDesigner()
    personal_agent_responder = PersonalAgentResponder()
    from .forge import HefestoEvolver
    from .forge_simulation import simulate as simulate_schema_change

    hefesto_evolver = HefestoEvolver()

    def forge_simulator(
        schema: Mapping[str, Any], message: str, actor_id: str, use_vault: bool
    ) -> Mapping[str, Any]:
        return simulate_schema_change(
            vault_root, state_root, actor_id, schema, message, use_vault=use_vault
        )

    repository = VaultRepository(vault_root)
    embedder = engine.embedder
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
        calls: list[dict[str, Any]] | None = None,
    ) -> Mapping[str, Any]:
        nonlocal athena_guide_stage
        if athena_guide_stage is None:
            from .write_stages import PublicAthenaGuide

            athena_guide_stage = PublicAthenaGuide(schema)
        arguments = (request, conversation_context, authorized_read_context, interface_language)
        if calls is None:
            return athena_guide_stage.respond(*arguments)
        if "calls" in inspect.signature(athena_guide_stage.respond).parameters:
            return athena_guide_stage.respond(*arguments, calls=calls)
        # A stage that does not report its requests counts as one request of unknown usage.
        call: dict[str, Any] = {"usage": None, "responded": False}
        calls.append(call)
        output = athena_guide_stage.respond(*arguments)
        call.update(
            usage=normalize_provider_usage(getattr(athena_guide_stage, "last_usage", None)),
            responded=True,
        )
        return output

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
    actor = account.actor
    context_limit = settings.context_limit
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
                        {"adapter": dict(trace), **_runtime_version(runtime_root)},
                    )
                    if request_id is not None and deep_write_trace_enabled()
                    else None
                )
            ),
        )
        planner = _planner_for_preparation(planner_class, prepared_execution)(
            adapters,
            schema=schema,
            reference_time={**clock, "timestamp": clock["timestamp"]},
            prepared_execution=prepared_execution,
        )
        if write_pipeline == "sequential":
            planner.model = settings.write_model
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
        failure_reason = None
        addressed = receipt.get("addressed_agent")
        try:
            if addressed in {
                conversation_agents.ATHENA_GUIDE,
                conversation_agents.HEFESTO,
                conversation_agents.MNEMOSYNE,
                conversation_agents.IRIS,
            } or conversation_agents.is_personal_id(addressed):
                # «@Atenea» / «@Hefesto»: the person chose the agent; no planner call decides it.
                prepared = planner.prepare_addressed(
                    receipt["message"], receipt["conversation_context"], addressed
                )
            elif receipt.get("confirmed_reference") is not None:
                prepared = planner.prepare_request(
                    receipt["message"],
                    receipt["conversation_context"],
                    confirmed_reference=receipt["confirmed_reference"],
                )
            else:
                # Photos sent with the message (#188): the planner knows they are there and
                # chooses the facts they belong to; no model sees their content.
                prepared = planner.prepare_request(
                    receipt["message"],
                    receipt["conversation_context"],
                    attachments=tuple(receipt.get("attachments") or ()),
                )
        except Exception as error:
            prepared = None
            error_category = type(error).__name__
            failure_reason = provider_failure_reason(error)
        if prepared is not None and receipt.get("conversation_id"):
            # The thread the turn belongs to: Iris refines the illustration she drew last in it,
            # and a person's own agent answers in it (#203), whichever way it was chosen.
            prepared = {**prepared, "conversation_id": receipt["conversation_id"]}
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
                    {**planner.last_diagnostic_trace, **_runtime_version(runtime_root)},
                )
            except Exception:
                pass  # the existing diagnostic store is best-effort
        if failure_reason is not None:
            evidence = {**evidence, "failure_reason": failure_reason}
        return prepared, evidence

    # The composition, once built: closures below reach its methods (Mnemósine's chat).
    composition_box: list[RuntimeComposition] = []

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
        conversation_context: Sequence[Mapping[str, str]] = ()
        if conversation_id is not None and request_id is not None:
            context_root = conversation_root_resolver.resolve(
                authenticated_actor.stable_user_id if authenticated_actor is not None else actor
            )
            conversation_context = _planner_context(
                context_root,
                conversation_id,
                LocalConversationStore(context_root, conversation_id),
                request_id,
                queue_workspace,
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
            reminder_executor=(
                (
                    lambda action, key: _within_request(
                        reminder_service,
                        lambda: reminder_service.execute_action(
                            action,
                            key,
                            authenticated_actor.stable_user_id
                            if authenticated_actor is not None
                            else "odyssey-runtime",
                        ),
                    )
                )
                if reminder_service is not None
                else None
            ),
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
            athena_calls: list[dict[str, Any]] = []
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
                # The planner may name the agent of a support unit itself. Atenea is then not
                # asked to decide it again: the unit carries a Forge proposal that
                # ``_agent_handoff`` turns into Hefesto's turn in the conversation (where there is
                # none, the fixed offer and its Forge action remain).
                hefesto_selected = guide_action.delegated_agent == conversation_agents.HEFESTO
                mnemosyne_selected = guide_action.delegated_agent == conversation_agents.MNEMOSYNE
                iris_selected = guide_action.delegated_agent == conversation_agents.IRIS
                # #203: one of the person's own agents. Chosen by the person («@» or the choice
                # buttons: its id), or by the planner's meaning (``personal_agent``), and then
                # Core picks which one from data or asks the person; none answers for them.
                personal_output = None
                if guide_action.delegated_agent == conversation_agents.PERSONAL_AGENT or (
                    conversation_agents.is_personal_id(guide_action.delegated_agent)
                ):
                    owner = authenticated_actor.stable_user_id if authenticated_actor else actor
                    delivery_conversation = conversation_id or (
                        prepared_execution[0].get("conversation_id")
                        if prepared_execution is not None
                        else None
                    )
                    personal_output = composition_box[0].personal_converse(
                        owner,
                        # The person's own words: the agent answers them, not a planner summary.
                        user_request,
                        guide_context,
                        conversation_id=delivery_conversation,
                        request_id=request_id or f"local-{uuid.uuid4().hex}",
                        agent_id=(
                            guide_action.delegated_agent
                            if conversation_agents.is_personal_id(guide_action.delegated_agent)
                            else None
                        ),
                        mutation_actor=(
                            composition_box[0].notes_mutation_actor(authenticated_actor, None)
                            if composition_box[0].notes_mutation_actor is not None
                            else None
                        ),
                    )
                personal_selected = personal_output is not None
                if personal_selected:
                    guide_output = personal_output
                elif iris_selected:
                    # «@Iris»: an illustration, words, or a chart of the notes; nothing saved.
                    guide_output = composition_box[0].iris_converse(
                        authenticated_actor.stable_user_id if authenticated_actor else actor,
                        guide_action.delegated_request or user_request,
                        guide_context,
                        conversation_id=conversation_id
                        or (
                            prepared_execution[0].get("conversation_id")
                            if prepared_execution is not None
                            else None
                        ),
                    )
                elif mnemosyne_selected:
                    # «@Mnemósine»: she answers in her role, read-only; nothing is saved.
                    guide_output = composition_box[0].mnemosyne_converse(
                        authenticated_actor.stable_user_id if authenticated_actor else actor,
                        guide_action.delegated_request or user_request,
                        guide_context,
                    )
                elif hefesto_selected:
                    language = selected_interface_language(authenticated_actor) or "en"
                    guide_output = {
                        "message": _HEFESTO_OFFER.get(language, _HEFESTO_OFFER["en"]),
                        "explanation": "The planner chose Hefesto for this NoteSchema design "
                        "unit; Atenea was not called.",
                        "forge_proposal": {"scope": None},
                    }
                else:
                    guide_output = public_athena_guide(
                        guide_action.delegated_request or user_request,
                        guide_context,
                        authorized_read_context,
                        selected_interface_language(authenticated_actor),
                        athena_calls,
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
                                "source": (
                                    str(guide_output.get("speaker_id") or "personal_agent")
                                    if personal_selected
                                    else conversation_agents.HEFESTO
                                    if hefesto_selected
                                    else conversation_agents.MNEMOSYNE
                                    if mnemosyne_selected
                                    else conversation_agents.IRIS
                                    if iris_selected
                                    else "athena_guide"
                                ),
                                **{
                                    key: guide_output[key]
                                    for key in ("visual", "thread_visualization", "visual_dropped")
                                    if iris_selected and guide_output.get(key)
                                },
                                **(
                                    {"visualization_demos": guide_output["visualization_demos"]}
                                    if guide_output.get("visualization_demos")
                                    else {}
                                ),
                                **{
                                    key: guide_output[key]
                                    for key in ("agent_choice", "agent_turn")
                                    if personal_selected and guide_output.get(key)
                                },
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
                if personal_selected:
                    guide_stage = OperationalStage(
                        "personal_agent",
                        OperationalOutcome.COMPLETED,
                        duration_ms=guide_duration,
                        model=guide_output.get("model"),
                        usage=normalize_provider_usage(guide_output.get("usage")),
                    )
                elif iris_selected:
                    guide_stage = OperationalStage(
                        "iris_visual",
                        OperationalOutcome.COMPLETED,
                        duration_ms=guide_duration,
                        model=guide_output.get("model"),
                        usage=normalize_provider_usage(guide_output.get("usage")),
                        provider_calls=tuple(guide_output.get("provider_calls") or ()),
                    )
                elif mnemosyne_selected:
                    guide_stage = OperationalStage(
                        "mnemosyne_chat",
                        OperationalOutcome.COMPLETED,
                        duration_ms=guide_duration,
                        model=guide_output.get("model"),
                        usage=normalize_provider_usage(guide_output.get("usage")),
                    )
                elif hefesto_selected:
                    # No provider call: the turn goes to Hefesto, whose own stage records it.
                    guide_stage = OperationalStage(
                        "agent_selection",
                        OperationalOutcome.COMPLETED,
                        duration_ms=guide_duration,
                    )
                else:
                    guide_call = ProviderCallEvidence(
                        "athena_guide",
                        OperationalOutcome.COMPLETED,
                        duration_ms=guide_duration,
                        model=getattr(athena_guide_stage, "MODEL", "gpt-6-luna"),
                        reasoning_effort="low",
                        usage=(
                            athena_calls[-1]["usage"]
                            if athena_calls
                            else normalize_provider_usage(athena_guide_stage.last_usage)
                        ),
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
                    speaker_id=(
                        guide_output.get("speaker_id")
                        if personal_selected
                        else conversation_agents.MNEMOSYNE
                        if mnemosyne_selected
                        else conversation_agents.IRIS
                        if iris_selected
                        else "athena_guide"
                        if len(updated_actions) == 1 and not hefesto_selected
                        else None
                    ),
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
                                # Only requests actually sent: with their usage when the
                                # provider responded (billed even if unusable), unknown if not.
                                provider_calls=tuple(
                                    ProviderCallEvidence(
                                        "athena_guide",
                                        (
                                            OperationalOutcome.COMPLETED
                                            if call["responded"]
                                            else OperationalOutcome.FAILED
                                        ),
                                        model=getattr(athena_guide_stage, "MODEL", None),
                                        reasoning_effort="low",
                                        usage=call["usage"],
                                        error_category=(
                                            None if call["responded"] else type(error).__name__
                                        ),
                                        attempt_count=1,
                                    )
                                    for call in athena_calls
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
            # Neither index changes unless both can take the new pages in place.
            ensure_installable(context_index.path)
            ensure_installable(semantic_index.path)
            install_index(staged_context, context_index.path)
            install_index(staged_semantic, semantic_index.path)
        finally:
            shutil.rmtree(staging_root, ignore_errors=True)

    def refresh_affected_indexes(
        note_ids: Sequence[str],
    ) -> tuple[OperationalSpan | OperationalDecision, ...]:
        """Refresh both derived indexes before the next request can search.

        Returns timed substeps so index_refresh shows which path ran (incremental or the
        full-rebuild fallback) and a fixed reason code; never paths or note content. A final
        metrics-only decision adds, per index and phase, the refreshing thread's CPU time and
        page faults, the live thread count and the process memory, so waiting can be told
        apart from computing.
        """
        origin = perf_counter()
        spans: list[OperationalSpan] = []
        counts: dict[str, int] = {}
        memory_before = _process_memory_kb()

        def timed(name: str, run: Callable[[], object]) -> None:
            begun = perf_counter()
            phases: list[tuple[str, float, float]] = []
            resources: list[tuple[str, float, int, int]] = []
            token = REFRESH_PHASES.set(phases)
            resources_token = REFRESH_RESOURCES.set(resources)
            threads_before = _thread_count()
            cpu, major, minor = thread_resources()
            try:
                run()
            except Exception as error:
                spans.append(
                    OperationalSpan(
                        name,
                        OperationalOutcome.FAILED,
                        (begun - origin) * 1000,
                        (perf_counter() - begun) * 1000,
                        _index_refresh_error_code(error),
                    )
                )
                raise
            finally:
                REFRESH_PHASES.reset(token)
                REFRESH_RESOURCES.reset(resources_token)
                cpu_after, major_after, minor_after = thread_resources()
                counts[f"{name}.cpu_ms"] = round((cpu_after - cpu) * 1000)
                counts[f"{name}.major_faults"] = major_after - major
                counts[f"{name}.minor_faults"] = minor_after - minor
                counts[f"{name}.threads"] = max(threads_before, _thread_count())
                for phase, phase_cpu, phase_major, _phase_minor in resources[:24]:
                    key = f"{name.split('.', 1)[0]}.{phase}"
                    # A phase that repeats (integrity runs twice) adds up.
                    counts[f"{key}.cpu_ms"] = counts.get(f"{key}.cpu_ms", 0) + round(
                        phase_cpu * 1000
                    )
                    counts[f"{key}.major_faults"] = (
                        counts.get(f"{key}.major_faults", 0) + phase_major
                    )
            spans.append(
                OperationalSpan(
                    name,
                    OperationalOutcome.COMPLETED,
                    (begun - origin) * 1000,
                    (perf_counter() - begun) * 1000,
                )
            )
            # Metrics only: where the refresh spent its time (phase names carry counts).
            index_name = name.split(".", 1)[0]
            spans.extend(
                OperationalSpan(
                    f"{index_name}.{phase}",
                    OperationalOutcome.COMPLETED,
                    (started - origin) * 1000,
                    duration * 1000,
                )
                for phase, started, duration in phases[:24]
            )

        try:
            timed(
                "context.incremental",
                lambda: context_index.refresh_notes(
                    repository, schema, embedder, note_ids=note_ids
                ),
            )
            timed(
                "semantic.incremental",
                lambda: semantic_index.refresh_notes(
                    repository, schema, embedder, note_ids=note_ids
                ),
            )
        except (ContextIndexError, SemanticIndexError):
            # Same fallback as before: rebuild both derived indexes from Markdown.
            runtime_root.mkdir(parents=True, exist_ok=True)
            timed("context.rebuild", lambda: context_index.rebuild(repository, schema, embedder))
            timed("semantic.rebuild", lambda: semantic_index.rebuild(repository, schema, embedder))
        memory_after = _process_memory_kb()
        for key, value in memory_before.items():
            counts[f"process.{key}_before"] = value
        for key, value in memory_after.items():
            counts[f"process.{key}_after"] = value
        return (
            *spans,
            OperationalDecision(
                stage="index_refresh",
                decision="resources",
                outcome="measured",
                counts=tuple(counts.items()),
            ),
        )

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
    # Resolved when read-only SQL asks for progress, from the Notes service of this runtime.
    context_index.attach_progress(
        lambda: notes_service.progress_reader(), lambda: notes_service.progress_declared()
    )
    calendar_service = CalendarQueryService(repository, schema, notes_service)

    def reminder_history(request_id: str, note_id: str, write: Callable[[], None]) -> None:
        """One Git history record for a reminder note written outside a Core request."""
        try:
            snapshot = history_recorder.begin(request_id)
        except Exception:  # noqa: BLE001 - no history available: the write still happens
            write()
            return
        try:
            write()
        finally:
            try:
                history_recorder.record(
                    request_id=request_id,
                    snapshot=snapshot,
                    affected_stable_note_ids=(note_id,),
                    repository=repository,
                    schema=schema,
                )
            except Exception:  # noqa: BLE001 - history is evidence, never the write's authority
                pass

    # Reminders as notes (24/12): opt-in until the existing reminders are migrated; without the
    # switch, or without the managed type in the active schema, the operational store stays.
    if account.reminder_notes and has_reminder_type(schema):
        reminder_store: Any = NoteReminderStore(
            repository,
            schema,
            state_root / "reminders.sqlite3",
            history=reminder_history,
            refresh=lambda note_ids: refresh_affected_indexes(tuple(note_ids)),
        )
    else:
        reminder_store = ReminderStore(state_root / "reminders.sqlite3")
    reminder_service = ReminderService(
        reminder_store,
        queue_workspace,
        calendar_service,
        _current_time,
    )
    if write_planner == "single_agent":
        # The agent reads reminders (read-only) to update or cancel the exact one meant.
        planner_class.reminder_reader = staticmethod(  # type: ignore[attr-defined]
            lambda: reminder_service.execute("list", {"status": "all"}, "odyssey-runtime")[
                "reminders"
            ]
        )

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
        try:
            result = stage.atlas_sql(
                context_index,
                question,
                preparation={"operation": "READ", "reference_time": dict(reference_time)},
            )
        finally:
            # Atlas's calls for this question, read by Iris for the request's cost (the reader
            # runs under the insights lock, one question at a time).
            atlas_insights_reader.last_provider_calls = tuple(stage.provider_calls)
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

    atlas_insights_reader.last_provider_calls = ()
    insights_service = InsightsService(
        context_index=context_index,
        root_resolver=conversation_root_resolver,
        atlas_reader=atlas_insights_reader,
        clock=_current_time,
    )
    web_push = _start_web_push(reminder_service, state_root, engine) if account.web_push else None
    built = RuntimeComposition(
        core_execute=core_execute,
        operation_queue=queue,
        prepare_queued=prepare_queued if sequential_write else None,
        preparation_parallelism=settings.preparation_parallelism,
        queue_workspace=queue_workspace,
        refresh_indexes=refresh_indexes,
        refresh_affected_indexes=refresh_affected_indexes,
        identity_mapping_repository=identity_mapping_repository,
        self_binding_repository=self_binding_repository,
        conversation_root_resolver=conversation_root_resolver,
        notes_service=notes_service,
        calendar_service=calendar_service,
        reminder_service=reminder_service,
        web_push=web_push,
        account_actor=account.actor if account.dedicated else None,
        insights_service=insights_service,
        notes_embedder=embedder,
        pending_recorder=pending_recorder,
        vault_repository=repository,
        canonical_schema=schema,
        forge_repository=forge_repository,
        hefesto_designer=hefesto_designer,
        gaia_designer=gaia_designer,
        personal_agent_responder=personal_agent_responder,
        hefesto_evolver=hefesto_evolver,
        forge_simulator=forge_simulator,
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
    composition_box.append(built)
    return built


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


def _forge_now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


SCOPE_LIMIT = 200
SCOPE_CONTEXT_NOTES = 80
_DISPLAY_LANGUAGES = ("es", "ca", "fr", "en")


def _display_language(root: Path, requested: object) -> str:
    """The page's language when it sends one, else the person's saved choice, else Spanish."""
    if isinstance(requested, str) and requested[:2] in _DISPLAY_LANGUAGES:
        return requested[:2]
    return (LocalConversationStore.load_interface_language(root) or "es")[:2]


def _role_server(
    agent: Mapping[str, Any], schema_types: Mapping[str, Any]
) -> Callable[[str], str | None]:
    """The type that serves a role of the agent's template: the person's binding, else the
    native type of that id, else none (28/12; shared by the space and the scope since #177)."""
    bindings = dict(agent.get("type_bindings") or {})

    def served(role: str) -> str | None:
        # The person's choice wins over a native type with the role's id added later.
        bound = bindings.get(role)
        if bound in schema_types:
            return bound
        return role if role in schema_types else None

    return served


def _template_scope(agent: Mapping[str, Any]) -> dict[str, Any] | None:
    template_id = agent.get("template_id")
    if not template_id:
        return None
    try:
        return agent_templates.get(template_id).get("scope")
    except agent_templates.AgentTemplateError:
        return None


def _scope_view(scope: Mapping[str, Any], limit: int | None = None) -> dict[str, Any]:
    """An instance scope as the sheet and the agent see it: names and types, not contents."""

    def row(item: Any) -> dict[str, Any]:
        return {"id": item.id, "name": item.name, "type": item.type}

    members = list(scope.get("members") or [])
    shown = members if limit is None else members[:limit]
    return {
        "state": scope["state"],
        "root": row(scope["root"]) if scope.get("root") is not None else None,
        "notes": [row(item) for item in shown],
        "count": len(members),
        "excluded": [row(item) for item in scope.get("excluded") or []],
        "omitted": int(scope.get("omitted") or 0) + len(members) - len(shown),
        # Linked notes that cannot be read now: what the index last recorded of them (#177).
        "unreadable": [dict(item) for item in scope.get("unreadable") or []],
        "stale": int(scope.get("stale") or 0),
        # root_unavailable: why, and what the index last recorded of the stored root.
        **(
            {"reason": scope["reason"], "root_ref": scope.get("root_ref")}
            if "reason" in scope
            else {}
        ),  # fmt: skip
    }


def _gaia_view(draft: Mapping[str, Any]) -> dict[str, Any]:
    """Gaia's draft for the page, with the digest a consent must name (computed by Core)."""
    permissions = draft["permissions"]
    return {
        **draft,
        "permissions_digest": agent_capabilities.permissions_digest(permissions),
        "autonomous": agent_capabilities.autonomous_capabilities(permissions),
        "capabilities": agent_capabilities.catalogue(),
    }


def _forge_turn_id(value: object) -> bool:
    """A page-chosen turn ID: short, safe, and usable as a conversation request ID."""
    return (
        isinstance(value, str) and re.fullmatch(r"hefesto-[A-Za-z0-9_-]{6,64}", value) is not None
    )


_FORGE_EVOLVE_INCOMPLETE = {
    "es": "No he podido terminar el análisis en este turno. El borrador y las simulaciones hechas siguen aquí; nada se ha publicado ni guardado.",
    "ca": "No he pogut acabar l’anàlisi en aquest torn. L’esborrany i les simulacions fetes continuen aquí; no s’ha publicat ni desat res.",
    "fr": "Je n’ai pas pu terminer l’analyse dans ce tour. Le brouillon et les simulations restent ici ; rien n’a été publié ni enregistré.",
    "en": "I could not finish the analysis in this turn. The draft and the simulations done are kept; nothing was published or saved.",
}
_FORGE_EVOLVE_FAILED = {
    "es": "Hefesto no ha podido completar este turno. El borrador anterior se conserva; nada se ha publicado ni guardado.",
    "ca": "Hefest no ha pogut completar aquest torn. L’esborrany anterior es conserva; no s’ha publicat ni desat res.",
    "fr": "Héphaïstos n’a pas pu terminer ce tour. Le brouillon précédent est conservé ; rien n’a été publié ni enregistré.",
    "en": "Hefesto could not complete this turn. The previous draft is kept; nothing was published or saved.",
}


_AGENT_TYPES_PROPOSAL = {
    "es": "{agent} necesita estos tipos de nota: {types}. Te propongo sus definiciones; "
    "puedes revisarlas, pedirme cambios o publicarlas cuando te parezcan bien.",
    "ca": "{agent} necessita aquests tipus de nota: {types}. Et proposo les seves definicions; "
    "pots revisar-les, demanar-me canvis o publicar-les quan et semblin bé.",
    "fr": "{agent} a besoin de ces types de note : {types}. Je te propose leurs définitions ; "
    "tu peux les relire, me demander des changements ou les publier quand elles te conviennent.",
    "en": "{agent} needs these note types: {types}. Here are their definitions; you can review "
    "them, ask me for changes, or publish them when they look right.",
}


def _forge_change_summary(
    published: Mapping[str, Any], candidate: Mapping[str, Any]
) -> list[dict[str, Any]]:
    """List each type or property a schema-evolution draft adds or redefines (before/after)."""
    before = {row["id"]: row for row in published.get("types", ())}
    summary: list[dict[str, Any]] = []
    for note_type in candidate.get("types", ()):
        old = before.get(note_type["id"])
        if old is None:
            summary.append(
                {
                    "kind": "create_type",
                    "type_id": note_type["id"],
                    "after": note_type.get("description"),
                }
            )
            old = {"properties": []}
        elif old.get("description") != note_type.get("description"):
            summary.append(
                {
                    "kind": "edit_type",
                    "type_id": note_type["id"],
                    "before": old.get("description"),
                    "after": note_type.get("description"),
                }
            )
        old_fields = {row["id"]: row for row in old.get("properties", ())}
        for field_row in note_type.get("properties", ()):
            previous = old_fields.get(field_row["id"])
            if previous is None or previous.get("description") != field_row.get("description"):
                summary.append(
                    {
                        "kind": "create_property" if previous is None else "edit_property",
                        "type_id": note_type["id"],
                        "property_id": field_row["id"],
                        "value_type": field_row.get("value_type"),
                        "target_types": (field_row.get("constraints") or {}).get("target_types"),
                        **({"before": previous.get("description")} if previous else {}),
                        "after": field_row.get("description"),
                    }
                )
    return summary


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


_NOTE_CHANGE = {"CREATED": "created", "UPDATED": "updated", "MIGRATED": "updated"}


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


def _attach_asset_sources(response: dict[str, Any], vault_root: Path) -> None:
    """Give images and card thumbnails the stored asset as a ``data:`` source (Quirón v1).

    Only names of stored assets are resolved; the browser never builds a vault path.
    """
    for block in response.get("body_blocks") or ():
        data = block.get("data") if isinstance(block, dict) else None
        if not isinstance(data, dict):
            continue
        if block.get("kind") == "image":
            source = note_assets.data_url(vault_root, data.get("asset"))
            if source:
                data["src"] = source
        elif block.get("kind") == "link_card":
            source = note_assets.data_url(vault_root, data.get("thumbnail"))
            if source:
                data["thumbnail_src"] = source


def _rich_block_data(data: Mapping[str, Any]) -> dict[str, Any]:
    """A rich body block's data for the page: JSON-safe copy (Quirón v1, 28/12/2026)."""
    return json.loads(json.dumps(data, ensure_ascii=False, default=str))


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


def _schedule_item(item: Any, self_note_id: str | None) -> dict[str, object]:
    """Serialize one agenda item; the user's own note is marked like other Calendar views."""
    value: dict[str, object] = {
        "note_id": item.note_id,
        "note_type": item.note_type,
        "name": item.name,
        "role": item.role,
        "start_time": item.start_time,
        "end_time": item.end_time,
        "recurring": item.recurring,
        "occurrence_date": item.occurrence_date,
        "completed": item.completed,
    }
    if self_note_id is not None and item.note_id == self_note_id:
        value["identity_role"] = "self"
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
    value: NoteCapabilities | NotePage | NoteDetail | BacklinkPage | HierarchyPage,
) -> dict[str, object]:
    """Serialize typed Notes evidence without exposing vault paths or derived index internals."""
    if isinstance(value, HierarchyPage):
        return {
            "kind": "hierarchy",
            "note_id": value.note_id,
            "direction": value.direction,
            "fields": list(value.fields),
            "items": [
                {
                    "note": _summary_to_response(item.note),
                    "depth": item.depth,
                    "field": item.field,
                    "via": list(item.via),
                }
                for item in value.items
            ],
            "total": value.total,
            "depth_counts": {str(depth): count for depth, count in value.depth_counts.items()},
            "next_cursor": value.next_cursor,
            "cycle_detected": value.cycle_detected,
        }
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
            **(
                {"contains_progress": dict(value.contains_progress)}
                if value.contains_progress
                else {}
            ),
            "body": value.body,
            # #187: the editorial content in order, for ordering and editing it; text blocks
            # carry their Markdown, the other blocks only their kind (shown from body_blocks).
            # A note with more blocks than one edit may order gets no editor (nothing dropped).
            **(
                {
                    "editorial": [
                        {
                            "key": block.key,
                            "kind": block.kind,
                            **({"text": block.markdown} if block.kind == "text" else {}),
                        }
                        for block in value.editorial_blocks
                    ]
                }
                if len(value.editorial_blocks) <= editorial.MAX_BLOCKS
                else {}
            ),
            "body_blocks": [
                {
                    "kind": block.kind,
                    **({"data": _rich_block_data(block.data)} if block.data else {}),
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
                                        "candidate_types": chip.get("candidate_types"),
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
                            # #187: a mention in the source's editorial content, not a fact.
                            **({"content": True} if occurrence.in_content else {}),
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
        # Declared progress computed on read (constraints.progress); absent when none.
        **({"progress": dict(value.progress)} if getattr(value, "progress", None) else {}),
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


_INDEX_REFRESH_REASONS = (
    ("unrelated source drift", "source_drift"),
    ("content integrity mismatch", "content_integrity"),
    ("metadata is incompatible", "metadata"),
    ("index is missing", "missing"),
    ("stable note ids", "note_ids"),
    ("embedding", "embedding"),
    ("invalid note", "invalid_note"),
    ("duplicate note", "duplicate_note"),
    ("unable to refresh", "storage"),
)


def _thread_count() -> int:
    """Count the process's live threads, native ones included where Linux exposes them."""
    try:
        return len(os.listdir("/proc/self/task"))
    except OSError:
        return active_count()


def _process_memory_kb() -> dict[str, int]:
    """Read resident and swapped process memory in KiB (Linux); empty elsewhere."""
    wanted = {"VmRSS:": "rss_kb", "VmSwap:": "swap_kb"}
    values: dict[str, int] = {}
    try:
        with open("/proc/self/status", encoding="ascii") as status:
            for line in status:
                parts = line.split()
                if len(parts) >= 2 and parts[0] in wanted:
                    values[wanted[parts[0]]] = int(parts[1])
    except (OSError, ValueError, IndexError):
        return {}
    return values


def _index_refresh_error_code(error: BaseException) -> str:
    """Name a refresh failure by class and fixed reason; messages may carry vault paths."""
    message = str(error).casefold()
    reason = next((code for text, code in _INDEX_REFRESH_REASONS if text in message), "other")
    return f"{type(error).__name__}:{reason}"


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


def _iris_presentation_fields(result: Mapping[str, Any]) -> dict[str, Any]:
    """What «@Iris» drew for a guide unit: her illustration or her chart, for the bubble."""
    for action in result.get("actions", ()):
        apolo = action.get("apolo") if isinstance(action, Mapping) else None
        if not isinstance(apolo, Mapping) or apolo.get("source") != conversation_agents.IRIS:
            continue
        if isinstance(apolo.get("visual"), Mapping):
            return {"visual": dict(apolo["visual"])}
        if isinstance(apolo.get("thread_visualization"), Mapping):
            return {"visualization": dict(apolo["thread_visualization"])}
    return {}


def _personal_presentation_fields(result: Mapping[str, Any]) -> dict[str, Any]:
    """What a personal agent's unit adds to its bubble (#203): the question of which agent
    answers (one button per agent), or its waiting proposals and the content edit it made."""
    for action in result.get("actions", ()):
        apolo = action.get("apolo") if isinstance(action, Mapping) else None
        if not isinstance(apolo, Mapping):
            continue
        fields = {
            key: apolo[key]
            for key in ("agent_choice", "agent_turn")
            if isinstance(apolo.get(key), (list, Mapping))
        }
        if fields:
            return fields
    return {}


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
                    "visual",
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


def _planner_for_preparation(
    configured: type[SequentialWritePlanner], prepared_execution: Any
) -> type[SequentialWritePlanner]:
    """Execute a durable queued preparation with the planner that prepared it.

    Queued work therefore survives a change of ODYSSEY_WRITE_PLANNER (deploy or rollback);
    a new request is prepared by the configured planner.
    """
    if prepared_execution is None or not isinstance(prepared_execution[0], Mapping):
        return configured
    if "agent_session" in prepared_execution[0]:
        from odyssey_runtime.single_agent.planner import AgentWritePlanner

        return configured if issubclass(configured, AgentWritePlanner) else AgentWritePlanner
    return SequentialWritePlanner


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


def _proposals_only(permissions: Mapping[str, Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """The grants of a scheduled turn: what changes the person's data is proposed, not done.

    Reads and the agent's own operational memory keep their mode; nothing is ever raised.
    """
    lowered: dict[str, dict[str, Any]] = {}
    for capability_id, grant in permissions.items():
        spec = agent_capabilities.CAPABILITIES.get(capability_id, {})
        if grant.get("mode") == "autonomous" and spec.get("effect") == "bounded_write":
            lowered[capability_id] = {"mode": "propose"}
        else:
            lowered[capability_id] = dict(grant)
    return lowered


def _now_for_mnemosyne() -> datetime:
    """The same clock as the planners (simulated only in explicit synthetic mode)."""
    return datetime.fromisoformat(_current_time()["timestamp"])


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


PROVIDER_FAILURE_REASONS = frozenset(
    {"PROVIDER_QUOTA_EXHAUSTED", "PROVIDER_RATE_LIMITED", "PROVIDER_UNAVAILABLE"}
)
_QUOTA_CODES = ("insufficient_quota", "credit_balance_exhausted", "billing_hard_limit")


def provider_failure_reason(error: BaseException) -> str | None:
    """Classify a technical model-provider rejection from the exception chain.

    Only transport facts are read (HTTP status, provider error code, exception class); this
    never interprets the user's request. Returns ``None`` for anything that is not clearly a
    provider rejection, which keeps the generic preparation failure.
    """
    seen: set[int] = set()
    current: BaseException | None = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        status = getattr(current, "status_code", None)
        body = getattr(current, "body", None)
        code = getattr(current, "code", None)
        text = " ".join(
            str(item)
            for item in (
                code,
                body.get("code") if isinstance(body, Mapping) else None,
                body.get("type") if isinstance(body, Mapping) else None,
                (body.get("error") or {}).get("code")
                if isinstance(body, Mapping) and isinstance(body.get("error"), Mapping)
                else None,
                current,
            )
            if item
        )
        if any(marker in text for marker in _QUOTA_CODES):
            return "PROVIDER_QUOTA_EXHAUSTED"
        name = type(current).__name__
        if status == 429 or name == "RateLimitError":
            return "PROVIDER_RATE_LIMITED"
        if name in {"APIConnectionError", "APITimeoutError", "InternalServerError"} or (
            isinstance(status, int) and status >= 500
        ):
            return "PROVIDER_UNAVAILABLE"
        current = current.__cause__ or current.__context__
    return None
