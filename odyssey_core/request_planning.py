"""Fail-closed interpretation of user requests into safe Odyssey RequestPlans."""

from __future__ import annotations

import json
import os
import re
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import dataclass, replace
from enum import StrEnum
from functools import wraps
from time import perf_counter
from typing import Any, Protocol

from odyssey_core.atomic_facts import FactReference
from odyssey_core.context import ContextFilter, ContextPackage, validate_context_filters
from odyssey_core.notes.validation import NoteValidationError, validate_field_value
from odyssey_core.observability import (
    OperationalOutcome,
    OperationalSpan,
    SpanRecorder,
    normalize_provider_usage,
)
from odyssey_core.planner_capabilities import (
    LIMITATIONS,
    build_planner_capabilities,
    build_write_capabilities,
)
from odyssey_core.request_context import provider_idempotency_headers
from odyssey_core.schema_types import approved_application_type_definitions
from odyssey_core.temporal import TemporalValueError, normalize_iso_date

PLANNER_MODEL = "gpt-5.6-luna"
PLANNER_REASONING_EFFORT = "low"
PLANNER_MAX_OUTPUT_TOKENS = 4096
PLANNER_AUTOMATIC_RETRIES = 0
PLANNER_CLARIFICATION_CODES = (
    "UNRECOGNIZED_REQUEST",
    "AMBIGUOUS_REFERENCE",
    "UNREPRESENTABLE_REQUEST",
)
WRITE_INTENTS = ("record", "amend", "remove", "delete")
_PROPERTY_OPS = ("set", "remove", "add_member", "remove_member")
_TAG_CHANGE_OPS = ("add", "remove")
_LINK_DIRECTIONS = ("incoming", "outgoing", "both")
PRESENTATION_INTENTS = ("answer", "note_set", "answer_and_note_set")
SELF_TARGET = "self"
_CURRENT_CONTEXT_KEYS = frozenset({"date", "time", "timezone"})
_RETRIEVAL_CAPABILITY_PLACEHOLDER = "{{RETRIEVAL_CAPABILITIES}}"
_WRITE_CAPABILITY_PLACEHOLDER = "{{WRITE_CAPABILITIES}}"
_REFERENCE_MARKER_PATTERN = re.compile(r"\{\{ref:(\d+)\}\}")
_RELATIONAL_REFERENCE_DESCRIPTION = (
    "Description of the identity or member to select from current canonical relationship evidence "
    "around the anchor; this may be the linked target or a note linking to the anchor."
)
_RELATIONAL_SOURCE_QUERY_DESCRIPTION = (
    "Query identifying the existing canonical note whose relationship evidence is used. "
    "Current links may originate at this note or point to it. Describe this independently "
    "identified anchor, not the identity being discovered through its links; that identity "
    "belongs in reference. It is null only for SELF."
)
_STABLE_ID_PATTERN = re.compile(
    r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I
)
_PROMPT_TEMPLATE = """You convert one user request into one strict JSON PlannerResult. Use the supplied current date, time, and timezone.

Bounded recent conversation evidence may resolve a referent or conversational continuity, but it records only what was said and is never current personal truth. Use it only to identify the subject or interaction the user means. Do not turn a prior user statement or assistant response into a current-fact filter, retrieval constraint, or asserted fact. Canonical notes remain the authority for current facts. A follow-up write may reuse an explicit fact from earlier user text only when the ordinary write contract can represent it; assistant text never supplies a fact or mutation target. If the recent evidence still leaves the referent or requested mutation ambiguous, return CLARIFY rather than guessing.

Return PLAN for an interpretation representable by the actions and selectors below. CLARIFY only when the request's meaning is underdetermined or no selector can preserve a material constraint; Core may clarify after candidate resolution. Use UNRECOGNIZED_REQUEST only when intent is not actionable and ESCALATE only when no supported action can represent the request. Neither carries actions, and CLARIFY is terminal in this MVP.

Every PLAN has presentation_intent. Use `answer` by default. Use `note_set` only for one direct RetrieveAction with result_shape=single when the user explicitly asks to see matching notes as objects; it never adds retrieval authority or turns a write/delegation into retrieval. Use `answer_and_note_set` only for one direct RetrieveAction with result_shape=single when the user explicitly asks both for an answer/synthesis and the matching notes. For semantic writes, delegation, multiple independent actions, clarification, any retrieval or write `relational_reference`, or result_shape=collection, use `answer`; do not discard or weaken meaning merely to produce a note set.

Interpret actions in request order and distinguish reads, writes, and delegated work. Preserve the complete request in `query`. A relation that only constrains a fact about a directly identified note stays in `query`; when an existing canonical link establishes the selected identity through an independently identified anchor, use `relational_reference` with the anchor in `source_query` and the sought member in `reference`. Preserve anchor/member roles even when canonical links point toward the anchor rather than away from it, and preserve `one`/`complete_set` meaning. Use `entity` for a directly named identity and NoteSchema `filters` for declared property constraints. When a note is described by a declared property value, represent that candidate constraint with its type and filters even if the wording is relational; do not use relationship evidence unless current canonical links establish the relation. These selectors express constraints, not resolved candidates: preserve them while Core checks property values or canonical links and resolves matches. Clarify when the request remains underdetermined or its constraints cannot be represented, not merely because repository evidence must be checked. If both a property constraint and link relation are independently material but cannot be represented together, clarify rather than dropping either. Never invent members, types, IDs, paths, or traversal. For a direct target, `self_target="self"` selects only the authenticated human’s canonical person note; possession does not select SELF, and this target selector does not govern SELF participation in a write.

Preserve any separately asserted proposition as the write fact.

Use `collection` for members or values selected from the visible facts of notes, including source notes identified by their links; it does not search structured properties. Use `single` to select matching notes by their schema type or properties, even when several notes can match. `collection_subject=self` only when SELF defines membership; otherwise use `query`. Collection selectors have no direct entity, type, filters, link scope, SELF target, or relational reference. A single date-keyed resource is `single`; use its declared Calendar type and exact ISO `date_scope` for content on that date. Use `created_at` or `updated_at` only for note lifecycle time. A list of notes requested as objects is `single` with `note_set` presentation; presentation never changes selection.

Each semantic write action maps to one Core write action. Determine fact ownership from the primary topic of the proposition: the identity the assertion is about. Resolve it from syntax, voice, and discourse structure, including topicalized participants; neither grammatical role nor mention order alone determines ownership. Never select an owner because it already exists in the vault. Equivalent wording with the same topic keeps the same owner. Represent that owner once as `target`; represent each other established identity participant once as a reference. A Calendar-managed target changes storage location, not semantic ownership.

Interpret participants from the proposition, not from the fact that the authenticated user authored the request. When grammatical person identifies the authenticated user as a participant, include authenticated SELF exactly once; this includes omitted subjects identified by verb inflection. The fact must contain a visible mention marked with `binding=self`, even when that mention needs to be rendered naturally from an implicit subject. Never leave a first-person proposition without its SELF reference. A third-person proposition about another identity does not include SELF solely because the user stated it. In first-person plural, link only the authenticated user; do not invent unnamed companions. Preserve the assertion's person and truth conditions.

Represent every other NoteSchema identity whose role is established by the proposition, including acted-on objects and destinations; do not leave such participants as plain text. Keep ordinary scalar values and descriptions as text. If a named typed identity is also the value of a writable property and is a participant in the proposition, preserve both representations: the property value and one canonical identity reference. Use one fact string, with one matching `{{ref:n}}` marker and reference entry for each identity participant. Each reference entry identifies its participant with `selection`, `role`, and `mention`; the marker's visible mention must occur once. Participant links do not create extra facts. If a participant is not explicitly named, minimally reformulate the fact with a concise, natural mention at the right grammatical position. Resolve person and deixis inside attributed wording relative to its attributed speaker. For a new identity, compare its meaning with the dynamically supplied NoteSchema type descriptions and choose the most specific supported type. A requested subtype need not have an exact type label when a declared type semantically includes it; ESCALATE only if no declared type can represent it. Preserve unresolved selectors for Core; Core may return terminal CLARIFY when candidates are ambiguous. Use `relational_reference` only when existing canonical links establish the described relationship and bound candidates; preserve the member's full description, and use `members=one` unless one shared fact applies to the complete set. Relationship evidence does not authorize creating an identity. Core searches for each referenced identity before creating it; a singular, named participant may be created as an empty typed note when supported by NoteSchema. Never create identities from vague, ambiguous, or purely relational descriptions. Clarify without writing when the owner or a required identity cannot be resolved. A simple request may assert at most one new fact; ESCALATE without writing if it asserts multiple independent new facts. Preserve every newly asserted relation that is part of the new claim; omit a relation used only as identifying context for a different new assertion.

For each operation, keep `destination_type=null` except for an explicit type reclassification of one existing note. A reclassification is one `amend` with `cardinality=one`, no facts, and the new type in `destination_type`. For a new identity, put its supported type in the empty `record` unit's `target.type`; never use `destination_type` for creation or to type a participant.

For each semantic identity, set `type_explicit` true only when the request directly classifies that identity as a specific canonical NoteSchema type. A type inferred from context, broader category, title, property role, or relation to another entity is not explicit. If the request does not clearly classify the identity, set `type_explicit=false` and use its best supported inferred type; clarify only when the inferred type remains genuinely ambiguous. Preserve that evidence consistently when the same identity is repeated.

Preserve each newly asserted value as a fact. Before finalizing a write, compare asserted values with the selected target type's declared writable properties; when a property represents a newly asserted value, include its `set` in the same operation and retain the fact. Use only active NoteSchema fields exposed in dynamic write capabilities; application-managed properties follow their declared app contract. Keep target-identifying constraints separate from new values: put a filter in `target.filters` only when it expresses existing context that identifies or narrows the target. Do not use a value being newly asserted or set as a target filter merely because that value is also a declared property. Preserve the identifying context in `target.query`. Use tags only when explicitly requested. Payload semantics follow intent: `record` and `amend` carry newly asserted knowledge; `remove` identifies the existing assertion being retracted or superseded; `delete` carries no fact. Identity evidence is not a fact unless asserted as new. Keep `facts` and `references` aligned: each marker points to one reference item, whose `mention` appears once at that marker and is not repeated in adjacent literal text. Preserve the assertion's grammatical person and truth-conditional meaning when expressing the fact. For dated everyday occurrences, use `occurrence_date` with the exact ISO date and declared Calendar type; the app supplies its canonical metadata and identity participants remain linked. Do not write when identity or date is unresolved. A fact does not require a matching writable property: when the identity and one new fact are clear, write the fact alone rather than clarifying only because no property applies. Empty typed-note requests use one `record` with empty payload. When the user supplies no body assertion, create the selected note with an empty body. Never invent a type. Use only `record`, `amend`, `remove`, or `delete`. A conflict with prior knowledge alone does not request its removal: preserve the earlier assertion and record a distinct new assertion, including a negated or otherwise conflicting assertion when that is what the user states; represent the negation itself as the new fact. Use `remove` or `amend` only when the user explicitly requests a retraction or correction; for a correction with an old and a new value, put the superseded assertion in `remove.facts` and the corrected assertion in `amend.facts`. Keep those payloads distinct; never copy the corrected value into both operations. Core controls safe persistence order. Never resolve identities, invent storage details, or execute operations.

Hard filters can permanently remove valid notes. Use a lifecycle filter only when the request concerns when a note object was created or modified; dates describing knowledge remain part of its content. Apply any other hard filter only when its meaning matches the request, and preserve the full meaning in `query`. Use multiple RetrieveActions only for independent candidate-set branches; ordinary semantic OR stays one query.

Choose numeric comparison operators by the requested truth conditions: equality is exact, inclusive lower and upper bounds use `gte` and `lte`, and strict bounds use `gt` and `lt`. Set `entity=null` only when the requested selection itself is a candidate set, generic class, or genuinely ambiguous referent. The selector schema does not combine `filters` with `relational_reference`. A direct read resolving one concrete note selects only that note; a property-filtered candidate query preserves its whole matching set. For a particular fact or participant, preserve the relation in `query` and let Core provide one-hop evidence. When selecting source notes by references to an identity, use collection selection grounded in visible links; neither broad similarity search nor `link_scope` represents this selection. Do not encode asserted values as schema filters or request unsupported traversal.


Use DelegateAction only when the requested operation needs a specialized capability that RetrieveAction or WriteAction cannot express, such as aggregate computation (count, sum, average, grouping or comparison), analysis of an external artifact, or translation. DelegateAction.request preserves that specialized operation and its material constraints. DelegateAction.selection preserves the already interpreted Odyssey candidate set, including any representable link_scope, filters, type, or entity; it may be null only when the request has no safely representable Odyssey knowledge candidate set, as may occur for an external artifact. Do not keyword-route: recording an intention to compare is WriteAction, while asking for the comparison now is DelegateAction. DelegateAction never chooses an application, app_id, router, SQL, execution instruction, or result. Preserve independent action order. Do not create cross-action result bindings or placeholders.

Use GuideAction when the user asks how Odyssey works, reports an Odyssey problem, or proposes an Odyssey improvement. Preserve that support request in GuideAction.request; do not convert it to a stored fact. For a mixed request, retain GuideAction alongside every independently requested retrieval or write action, in original order. Do not drop facts or instructions.

A `RetrieveAction` is only for requested reads; write-target evidence does not create one. Keep a shared predicate as one fact on its semantic owner; do not distribute it across participants or infer pairwise relations. Use separate operations only for an admitted correction or required auxiliary identities. Core resolves identity and handles persistence.

Tags are free-form metadata. Emit tag filters or changes only when the user explicitly requests a tag operation; never infer them from note content or subject matter, and never require a registry or controlled vocabulary.

Do not generate IDs, paths, Markdown, SQL, or persistence instructions, or execute retrieval or persistence. Use limitation codes only with their defined meanings. Return strict structured JSON.

Planner retrieval/selection capabilities (derived dynamically from the canonical schema):

{{RETRIEVAL_CAPABILITIES}}

Planner writable type/property capabilities (derived dynamically from the same canonical schema):

{{WRITE_CAPABILITIES}}"""


class PlannerValidationStage(StrEnum):
    """Allowlisted local boundary that rejected decoded planner output."""

    PLANNER_RESULT_ENVELOPE = "PLANNER_RESULT_ENVELOPE"
    REQUEST_PLAN = "REQUEST_PLAN"
    RETRIEVE_ACTION = "RETRIEVE_ACTION"
    WRITE_ACTION = "WRITE_ACTION"
    KNOWLEDGE_UNIT = "KNOWLEDGE_UNIT"
    DELEGATE_ACTION = "DELEGATE_ACTION"
    SELECTION = "SELECTION"
    LINK_SCOPE = "LINK_SCOPE"
    NOTE_SELECTOR = "NOTE_SELECTOR"
    FILTER = "FILTER"
    PROPERTY_CHANGE = "PROPERTY_CHANGE"
    TAG_CHANGE = "TAG_CHANGE"
    REFERENCE = "REFERENCE"


class PlannerValidationCode(StrEnum):
    """Small stable vocabulary for bounded local validation diagnostics."""

    INVALID_FIELDS = "INVALID_FIELDS"
    EMPTY_QUERY = "EMPTY_QUERY"
    INVALID_TYPE = "INVALID_TYPE"
    INVALID_FILTER = "INVALID_FILTER"
    INVALID_REFERENCE = "INVALID_REFERENCE"
    INVALID_CARDINALITY = "INVALID_CARDINALITY"
    INVALID_MUTATION = "INVALID_MUTATION"
    INVALID_LIMITATIONS = "INVALID_LIMITATIONS"
    EMPTY_REQUEST = "EMPTY_REQUEST"
    INVALID_SELECTION_FIELDS = "INVALID_SELECTION_FIELDS"
    INVALID_ENTITY = "INVALID_ENTITY"
    INVALID_SELF_TARGET = "INVALID_SELF_TARGET"
    SELECTION_MODE_CONFLICT = "SELECTION_MODE_CONFLICT"
    RELATIONAL_REFERENCE_CONFLICT = "RELATIONAL_REFERENCE_CONFLICT"
    INVALID_SEMANTIC_SET_FIELDS = "INVALID_SEMANTIC_SET_FIELDS"
    INVALID_SEMANTIC_SET_INVARIANT = "INVALID_SEMANTIC_SET_INVARIANT"
    UNSAFE_SEMANTIC_SET_WORDING = "UNSAFE_SEMANTIC_SET_WORDING"


class RequestPlanningError(ValueError):
    """Indicate malformed, unsupported, or unsafe RequestPlan model output.

    ``validation_stage`` and ``validation_code`` are bounded, optional metadata.  The
    exception message remains compatible with existing callers and is never used as telemetry.
    """

    def __init__(
        self,
        message: str,
        *,
        stage: PlannerValidationStage | None = None,
        code: PlannerValidationCode | None = None,
    ) -> None:
        super().__init__(message)
        self.validation_stage = stage
        self.validation_code = code


def _validation_boundary(
    stage: PlannerValidationStage,
    code: PlannerValidationCode = PlannerValidationCode.INVALID_FIELDS,
):
    """Attach stable boundary metadata without inspecting exception text or payloads."""

    def decorate(function):
        @wraps(function)
        def wrapped(*args, **kwargs):
            try:
                return function(*args, **kwargs)
            except RequestPlanningError as error:
                if error.validation_stage is not None:
                    raise
                raise RequestPlanningError(
                    str(error), stage=stage, code=error.validation_code or code
                ) from error

        return wrapped

    return decorate


class ResponsesClient(Protocol):
    """Describe the injected subset of the OpenAI Responses client used by the planner."""

    responses: Any


@dataclass(frozen=True, slots=True)
class SelectionCriteria:
    """Represent shared query/type/filter criteria without prescribing execution semantics."""

    entity: str | None
    query: str
    type: str | None
    filters: tuple[ContextFilter, ...]
    link_scope: LinkScope | None
    self_target: str | None = None
    relational_reference: RelationalReference | None = None
    semantic_set: SemanticSetIntent | None = None
    collection_subject: str | None = None
    date_scope: str | None = None
    type_explicit: bool | None = None


@dataclass(frozen=True, slots=True)
class RelationalReference:
    """Preserve one source-relative candidate relationship without asserting canonical members."""

    reference: str
    source_kind: str
    source_query: str | None
    members: str


@dataclass(frozen=True, slots=True)
class SemanticSetIntent:
    """Preserve a bounded semantic subject and requested members without storage assertions."""

    subject_kind: str
    subject_query: str | None
    member_query: str
    explicit_qualifiers: str
    asks_exhaustive: bool
    member_type: str | None = None


@dataclass(frozen=True, slots=True)
class NoteSelector:
    """Represent a non-recursive graph-anchor note selector."""

    entity: str | None
    query: str
    type: str | None
    filters: tuple[ContextFilter, ...]


@dataclass(frozen=True, slots=True)
class LinkScope:
    """Represent requested wikilink traversal intent without executing it."""

    anchor: NoteSelector
    direction: str
    max_depth: int


# Keep the established public name while sharing the same selection value with write targets.
RetrievalPlan = SelectionCriteria


@dataclass(frozen=True, slots=True)
class RetrieveAction:
    """Represent one ordered, non-executing retrieval action."""

    plan: SelectionCriteria
    kind: str = "retrieve"
    result_shape: str = "single"
    atlas_context: ContextPackage | None = None
    apolo: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class KnowledgeReference:
    """Represent one semantic reference with a written span or an empty implicit span."""

    target_index: int | None
    role: str
    mention: str
    selection: SelectionCriteria | None = None


@dataclass(frozen=True, slots=True)
class PropertyChange:
    """Represent one validated canonical property mutation requested by the user."""

    field: str
    op: str
    value: Any


@dataclass(frozen=True, slots=True)
class PropertyTarget:
    """A note-valued property change whose value is a note created by this same write.

    ``target_index`` names the write unit that creates the note. Core binds it to that unit's
    preflight stable ID just before materialization and orders the creation first, so the
    ordinary note validation (existence, target types, hierarchy cycles) still applies.
    ``op`` is ``set`` for a ``note`` field and ``add_member`` for an ``array[note]`` field.
    """

    field: str
    op: str
    target_index: int


@dataclass(frozen=True, slots=True)
class TagChange:
    """Explicit generic free-form tag mutation requested by the user."""

    op: str
    value: str


@dataclass(frozen=True, slots=True)
class KnowledgeUnit:
    """Represent one semantic write target and the requested knowledge mutation."""

    target: SelectionCriteria
    intent: str
    properties: tuple[PropertyChange, ...]
    tag_changes: tuple[TagChange, ...]
    facts: tuple[str, ...]
    references: tuple[KnowledgeReference, ...]
    cardinality: str = "one"
    destination_type: str | None = None
    reference_lookup_only: bool = False
    occurrence_date: str | None = None
    # Storage-only metadata aligned by fact ordinal; this never participates in target resolution.
    fact_references_by_fact: tuple[tuple[FactReference, ...], ...] = ()
    # Note-valued property changes that point to notes created by this same write.
    property_targets: tuple[PropertyTarget, ...] = ()


@dataclass(frozen=True, slots=True)
class ReferenceBinding:
    """A pending fact reference the person confirmed as a new note (Edgar, 26/12/2026).

    Core creates the note through this write and points that one reference at it in the same
    batch: a creation without its link, or a link to a note that was not created, never persists.
    The name and type are the person's decision, not a model output.
    """

    note_id: str
    # Where the runtime's index found the note; Core rechecks identity and tokens on that file.
    note_path: str
    fact_locator: str
    reference_index: int
    expected_revision: int
    expected_source_hash: str
    new_name: str
    new_type: str
    # ``fact``: a pending reference of an atomic fact (``fact_locator`` + ``reference_index``).
    # ``reminder_pending``: the pending reference at ``reference_index`` of a reminder note
    # (Edgar, 26/12/2026: reminders follow the same creation policy as ordinary notes).
    form: str = "fact"
    # The reminder this same plan creates first: Core takes its note from that action's result.
    from_action: int | None = None


@dataclass(frozen=True, slots=True)
class WriteAction:
    """Represent semantic write preparation without physical persistence decisions."""

    units: tuple[KnowledgeUnit, ...]
    kind: str = "write"
    # Runtime-only Atlas bindings. Model decoding always leaves this empty; the WRITE
    # coordinator may attach stable identities already resolved by the shared resolver.
    atlas_bindings: tuple[tuple[int, str], ...] = ()
    # Gaia-authorized CREATE identities. Core rechecks exact collision state but does not
    # run Atlas semantic resolution a second time.
    authorized_new_targets: tuple[tuple[int, str, str], ...] = ()
    # The confirmed reference this write creates the note for; it names one authorized CREATE.
    reference_binding: ReferenceBinding | None = None

    def __post_init__(self) -> None:
        """Keep runtime bindings closed, unique, and aligned to action units."""
        seen: set[int] = set()
        for row in self.atlas_bindings:
            if not isinstance(row, tuple) or len(row) != 2:
                raise ValueError("Validated reference target binding is malformed")
            index, stable_id = row
            if (
                isinstance(index, bool)
                or not isinstance(index, int)
                or not 0 <= index < len(self.units)
                or index in seen
                or not isinstance(stable_id, str)
                or not stable_id.strip()
            ):
                raise ValueError("Atlas binding is invalid")
            seen.add(index)
        new_seen: set[int] = set()
        for row in self.authorized_new_targets:
            if not isinstance(row, tuple) or len(row) != 3:
                raise ValueError("Authorized CREATE binding is malformed")
            index, name, note_type = row
            if (
                isinstance(index, bool)
                or not isinstance(index, int)
                or not 0 <= index < len(self.units)
                or index in new_seen
                or index in seen
                or not isinstance(name, str)
                or not name.strip()
                or not isinstance(note_type, str)
                or not note_type.strip()
            ):
                raise ValueError("Authorized CREATE binding is invalid")
            new_seen.add(index)


@dataclass(frozen=True, slots=True)
class DelegateAction:
    """Represent non-executing work that requires a later specialized capability."""

    request: str
    selection: SelectionCriteria | None
    kind: str = "delegate"


@dataclass(frozen=True, slots=True)
class GuideAction:
    """Ask the public Atenea guide to respond to product support intent.

    ``agent`` is the agent the planner chose for this support unit when it named one (today
    ``hefesto`` for NoteSchema design); ``None`` keeps Atenea, as before.
    """

    request: str
    kind: str = "guide"
    agent: str | None = None


@dataclass(frozen=True, slots=True)
class ReminderAction:
    """Create, update or cancel an operational reminder (not a note); Runtime executes it.

    ``reminder`` is the reminder fields for create, or the changed fields for update. Never
    decoded from an ordinary planner response.
    """

    operation: str  # create, update or cancel
    reminder: Mapping[str, Any]
    reminder_id: str | None = None
    revision: int | None = None
    confirmation: str | None = None
    kind: str = "reminder"


@dataclass(frozen=True, slots=True)
class DirectDeleteAction:
    """Runtime-only exact deletion; never decoded from an ordinary planner response."""

    note_id: str
    fact_locator: str | None = None
    expected_revision: int | None = None
    expected_source_hash: str | None = None
    kind: str = "direct_delete"


@dataclass(frozen=True, slots=True)
class DirectReplaceAction:
    """One exact fact mutation, with the prepared sentence and confirmed reference table."""

    note_id: str
    fact_locator: str
    expected_revision: int
    expected_source_hash: str
    replacement_fact: str
    bindings: tuple[Mapping[str, Any], ...]
    kind: str = "direct_replace"


@dataclass(frozen=True, slots=True)
class DirectMoveAction:
    """One exact fact relocation between two confirmed ordinary note identities."""

    source_note_id: str
    destination_note_id: str
    fact_locator: str
    expected_source_revision: int
    expected_source_hash: str
    kind: str = "direct_move"


RequestAction = (
    RetrieveAction
    | WriteAction
    | DelegateAction
    | GuideAction
    | ReminderAction
    | DirectDeleteAction
    | DirectReplaceAction
    | DirectMoveAction
)


@dataclass(frozen=True, slots=True)
class RequestPlan:
    """Contain an ordered, validated interpretation of one user request."""

    actions: tuple[RequestAction, ...]
    limitations: tuple[str, ...]
    presentation_intent: str = "answer"
    no_op: bool = False
    no_op_message: str | None = None


@dataclass(frozen=True, slots=True)
class PlannerClarification:
    """Represent a closed non-executing request for user clarification."""

    code: str
    message: str | None = None
    resume_plan: RequestPlan | None = None
    candidates: tuple[Mapping[str, Any], ...] = ()
    requested_reference: str | None = None
    speaker_id: str | None = None


PlannerResult = RequestPlan | PlannerClarification


def plan_fact_ordinals(plan: RequestPlan) -> tuple[tuple[int, ...], ...]:
    """Return write-unit fact ordinals flattened in validated request-plan order.

    Retrieval and delegated actions contribute no ordinals. The result is ordered by write action
    and then unit, and remains unchanged by later execution success or failure.
    """
    if not isinstance(plan, RequestPlan):
        raise TypeError("plan must be a RequestPlan")
    next_ordinal = 0
    result: list[tuple[int, ...]] = []
    for action in plan.actions:
        if not isinstance(action, WriteAction):
            continue
        for unit in action.units:
            result.append(tuple(range(next_ordinal, next_ordinal + len(unit.facts))))
            next_ordinal += len(unit.facts)
    return tuple(result)


def render_request_planner_prompt(
    schema: Mapping[str, Any],
    current_context: Mapping[str, str],
    conversation_context: Sequence[Mapping[str, str]] = (),
    *,
    size_components: dict[str, int] | None = None,
) -> str:
    """Render the single canonical planner prompt with dynamic schema capabilities."""
    return _render_request_planner_prompt_template(
        _PROMPT_TEMPLATE,
        schema,
        current_context,
        conversation_context,
        size_components=size_components,
    )


def render_semantic_write_planner_prompt(
    schema: Mapping[str, Any],
    current_context: Mapping[str, str],
    conversation_context: Sequence[Mapping[str, str]] = (),
    *,
    size_components: dict[str, int] | None = None,
) -> str:
    """Compatibility renderer for callers of the former Luna-specific template."""
    return render_request_planner_prompt(
        schema,
        current_context,
        conversation_context,
        size_components=size_components,
    )


def _render_request_planner_prompt_template(
    template: str,
    schema: Mapping[str, Any],
    current_context: Mapping[str, str],
    conversation_context: Sequence[Mapping[str, str]],
    *,
    size_components: dict[str, int] | None,
) -> str:
    """Fill one reviewed planner template from current schema capabilities and context."""
    _validate_current_context(current_context)
    if template.count(_RETRIEVAL_CAPABILITY_PLACEHOLDER) != 1:
        raise RuntimeError("Request planner retrieval capability placeholder is invalid")
    if template.count(_WRITE_CAPABILITY_PLACEHOLDER) != 1:
        raise RuntimeError("Request planner write capability placeholder is invalid")
    retrieval = build_planner_capabilities(schema, current_context=current_context)
    writable = build_write_capabilities(schema)
    retrieval_json = json.dumps(retrieval, ensure_ascii=False, separators=(",", ":"))
    writable_json = json.dumps(writable, ensure_ascii=False, separators=(",", ":"))
    rendered = template.replace(
        _RETRIEVAL_CAPABILITY_PLACEHOLDER,
        retrieval_json,
    )
    prompt = rendered.replace(
        _WRITE_CAPABILITY_PLACEHOLDER,
        writable_json,
    )
    context_bytes = 0
    if conversation_context:
        bounded = [
            {"role": item.get("role"), "text": item.get("text")} for item in conversation_context
        ]
        context_section = (
            "\n\nBounded active-conversation evidence (what was said, not current truth):\n"
            + json.dumps(bounded, ensure_ascii=False, separators=(",", ":"))
        )
        prompt += context_section
        context_bytes = len(context_section.encode("utf-8"))
    if size_components is not None:
        retrieval_bytes = len(retrieval_json.encode("utf-8"))
        writable_bytes = len(writable_json.encode("utf-8"))
        size_components.update(
            fixed_instructions_bytes=(
                len(prompt.encode("utf-8")) - retrieval_bytes - writable_bytes - context_bytes
            ),
            retrieval_capabilities_bytes=retrieval_bytes,
            write_capabilities_bytes=writable_bytes,
            recent_context_bytes=context_bytes,
        )
    return prompt


def request_plan_json_schema(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Build the strict Structured Outputs schema for the active canonical schema.

    Args:
        schema: Parsed canonical Odyssey schema that defines types, filters, and writable properties.

    Returns:
        Closed JSON Schema accepted by the Responses API for one Phase 15.1 RequestPlan.

    Raises:
        RequestPlanningError: If the active capabilities cannot form a usable structured contract.
        ValueError: If the canonical schema declares malformed or unsupported planner semantics.
    """
    retrieval_capabilities = build_planner_capabilities(schema)
    write_capabilities = build_write_capabilities(schema)
    direct_selection_schema = _selection_json_schema(retrieval_capabilities)
    write_target_capabilities = _write_target_selection_capabilities(
        retrieval_capabilities, write_capabilities
    )
    write_target_selection_schema = _selection_json_schema(write_target_capabilities)
    single_retrieval_selection_schema = _single_retrieval_selection_json_schema(
        direct_selection_schema
    )
    collection_selection_schema = _collection_selection_json_schema(direct_selection_schema)
    reference_selection_schema = _reference_selection_json_schema(retrieval_capabilities)
    property_changes_schema = _property_changes_json_schema(write_capabilities)
    return {
        "type": "object",
        "properties": {
            "actions": {
                "type": "array",
                "minItems": 1,
                "items": {
                    "anyOf": [
                        {
                            "type": "object",
                            "properties": {
                                "kind": {"type": "string", "enum": ["retrieve"]},
                                "result_shape": {
                                    "type": "string",
                                    "enum": ["single"],
                                    "description": "Select notes directly by identity or structured type and property filters.",
                                },
                                "plan": single_retrieval_selection_schema,
                            },
                            "required": ["kind", "result_shape", "plan"],
                            "additionalProperties": False,
                        },
                        {
                            "type": "object",
                            "properties": {
                                "kind": {"type": "string", "enum": ["retrieve"]},
                                "result_shape": {
                                    "type": "string",
                                    "enum": ["collection"],
                                    "description": "Select members from visible facts and links, including source notes whose references satisfy the requested relationship.",
                                },
                                "plan": collection_selection_schema,
                            },
                            "required": ["kind", "result_shape", "plan"],
                            "additionalProperties": False,
                        },
                        {
                            "type": "object",
                            "properties": {
                                "kind": {"type": "string", "enum": ["write"]},
                                "units": {
                                    "type": "array",
                                    "minItems": 1,
                                    "items": {
                                        "type": "object",
                                        "properties": {
                                            "target": write_target_selection_schema,
                                            "occurrence_date": {
                                                "anyOf": [
                                                    {"type": "null"},
                                                    {"type": "string"},
                                                ]
                                            },
                                            "cardinality": {
                                                "type": "string",
                                                "enum": ["one", "all_matching"],
                                                "description": (
                                                    "Use one when the request denotes a single intended "
                                                    "target, even if its selector may match several notes. "
                                                    "Use all_matching only when the user intends the complete "
                                                    "set of matching targets to receive the operation."
                                                ),
                                            },
                                            "destination_type": {
                                                "anyOf": [
                                                    {"type": "null"},
                                                    {
                                                        "type": "string",
                                                        "enum": write_capabilities[
                                                            "ordinary_types"
                                                        ],
                                                    },
                                                ]
                                            },
                                            "intent": {
                                                "type": "string",
                                                "enum": list(WRITE_INTENTS),
                                            },
                                            "properties": property_changes_schema,
                                            "tag_changes": {
                                                "type": "array",
                                                "items": {
                                                    "type": "object",
                                                    "properties": {
                                                        "op": {
                                                            "type": "string",
                                                            "enum": ["add", "remove"],
                                                        },
                                                        "value": {"type": "string"},
                                                    },
                                                    "required": ["op", "value"],
                                                    "additionalProperties": False,
                                                },
                                            },
                                            "facts": {
                                                "type": "array",
                                                "items": {"type": "string"},
                                                "minItems": 0,
                                            },
                                            "references": {
                                                "type": "array",
                                                "items": {
                                                    "type": "object",
                                                    "properties": {
                                                        "selection": reference_selection_schema,
                                                        "role": {"type": "string"},
                                                        "mention": {
                                                            "type": "string",
                                                            "minLength": 1,
                                                            "description": "Visible output mention used as the identity link label.",
                                                        },
                                                    },
                                                    "required": ["selection", "role", "mention"],
                                                    "additionalProperties": False,
                                                },
                                            },
                                        },
                                        "required": [
                                            "target",
                                            "occurrence_date",
                                            "cardinality",
                                            "destination_type",
                                            "intent",
                                            "properties",
                                            "tag_changes",
                                            "facts",
                                            "references",
                                        ],
                                        "additionalProperties": False,
                                    },
                                },
                            },
                            "required": ["kind", "units"],
                            "additionalProperties": False,
                        },
                        {
                            "type": "object",
                            "properties": {
                                "kind": {"type": "string", "enum": ["delegate"]},
                                "request": {"type": "string"},
                                "selection": {"anyOf": [{"type": "null"}, direct_selection_schema]},
                            },
                            "required": ["kind", "request", "selection"],
                            "additionalProperties": False,
                        },
                        {
                            "type": "object",
                            "properties": {
                                "kind": {"type": "string", "enum": ["guide"]},
                                "request": {"type": "string", "minLength": 1},
                            },
                            "required": ["kind", "request"],
                            "additionalProperties": False,
                        },
                    ]
                },
            },
            "limitations": {
                "type": "array",
                "items": {"type": "string", "enum": list(LIMITATIONS)},
            },
            "presentation_intent": {"type": "string", "enum": list(PRESENTATION_INTENTS)},
        },
        "required": ["actions", "limitations", "presentation_intent"],
        "additionalProperties": False,
    }


def _write_target_selection_capabilities(
    retrieval_capabilities: Mapping[str, Any], write_capabilities: Mapping[str, Any]
) -> dict[str, Any]:
    """Add currently approved app-managed write resources to the target selector only."""
    result = dict(retrieval_capabilities)
    resources = write_capabilities["application_resources"]
    result["types"] = {
        **retrieval_capabilities["types"],
        **{
            type_id: {
                "description": resource["description"],
                "examples": [],
                "retrieval_guidance": "",
                "retrieval_examples": [],
            }
            for type_id, resource in resources.items()
        },
    }
    result["application_resources"] = resources
    return result


def planner_result_json_schema(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Build the closed production result envelope around a plan or clarification.

    Args:
        schema: Parsed canonical Odyssey schema used by the nested RequestPlan contract.

    Returns:
        A strict object schema whose PLAN/CLARIFY alternatives mirror local envelope invariants.
    """
    plan_schema = request_plan_json_schema(schema)
    required = ["outcome", "actions", "limitations", "clarification_code", "presentation_intent"]
    plan_branch = {
        "type": "object",
        "properties": {
            "outcome": {"type": "string", "enum": ["PLAN"]},
            "actions": plan_schema["properties"]["actions"],
            "limitations": plan_schema["properties"]["limitations"],
            "clarification_code": {"type": "null"},
            "presentation_intent": plan_schema["properties"]["presentation_intent"],
        },
        "required": required,
        "additionalProperties": False,
    }
    clarify_branch = {
        "type": "object",
        "properties": {
            "outcome": {"type": "string", "enum": ["CLARIFY"]},
            "actions": {"type": "null"},
            "limitations": {"type": "null"},
            "clarification_code": {
                "type": "string",
                "enum": list(PLANNER_CLARIFICATION_CODES),
            },
            "presentation_intent": {"type": "null"},
        },
        "required": required,
        "additionalProperties": False,
    }
    # Structured Outputs rejects a root-level anyOf; keep the root closed and
    # place the discriminated union beneath the required result property.
    return {
        "type": "object",
        "properties": {"result": {"anyOf": [plan_branch, clarify_branch]}},
        "required": ["result"],
        "additionalProperties": False,
    }


def compact_planner_result_json_schema(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Build the exact PlannerResult language with shared Structured Outputs definitions.

    The established inline schema remains the production Sol contract. This representation is for
    callers that need the same accepted payload language without repeatedly serializing the
    selection/filter subtree. Local validation remains the semantic authority for either form.

    Args:
        schema: Parsed canonical Odyssey schema used by the existing planner schema generator.

    Returns:
        A closed PlannerResult envelope whose local ``$defs`` share the otherwise identical PLAN
        and CLARIFY substructures.
    """
    inline = planner_result_json_schema(schema)
    plan_branch, clarify_branch = deepcopy(inline["properties"]["result"]["anyOf"])
    actions = plan_branch["properties"]["actions"]
    retrieve_action, collection_action, write_action, delegate_action, guide_action = actions[
        "items"
    ]["anyOf"]
    collection_selection = collection_action["properties"]["plan"]
    single_retrieval_selection = retrieve_action["properties"]["plan"]
    selection = write_action["properties"]["units"]["items"]["properties"]["target"]
    filter_array = selection["properties"]["filters"]
    link_scope = selection["properties"]["link_scope"]["anyOf"][1]
    note_selector = link_scope["properties"]["anchor"]

    note_selector["properties"]["filters"] = {"$ref": "#/$defs/filter_array"}
    link_scope["properties"]["anchor"] = {"$ref": "#/$defs/note_selector"}
    selection["properties"]["filters"] = {"$ref": "#/$defs/filter_array"}
    selection["properties"]["link_scope"] = {
        "anyOf": [{"type": "null"}, {"$ref": "#/$defs/link_scope"}]
    }
    single_retrieval_selection["properties"]["filters"] = {"$ref": "#/$defs/filter_array"}
    write_action["properties"]["units"]["items"]["properties"]["target"] = {
        "$ref": "#/$defs/selection"
    }
    delegate_action["properties"]["selection"] = {
        "anyOf": [{"type": "null"}, {"$ref": "#/$defs/selection"}]
    }
    retrieve_action["properties"]["plan"] = {"$ref": "#/$defs/single_retrieval_selection"}
    collection_action["properties"]["plan"] = {"$ref": "#/$defs/collection_selection"}
    actions["items"]["anyOf"] = [
        {"$ref": "#/$defs/retrieve_action"},
        {"$ref": "#/$defs/collection_action"},
        {"$ref": "#/$defs/write_action"},
        {"$ref": "#/$defs/delegate_action"},
        {"$ref": "#/$defs/guide_action"},
    ]
    plan_branch["properties"]["actions"] = {"$ref": "#/$defs/actions"}
    plan_branch["properties"]["limitations"] = {"$ref": "#/$defs/limitations"}

    definitions = {
        "filter_array": filter_array,
        "note_selector": note_selector,
        "link_scope": link_scope,
        "selection": selection,
        "single_retrieval_selection": single_retrieval_selection,
        "collection_selection": collection_selection,
        "retrieve_action": retrieve_action,
        "collection_action": collection_action,
        "write_action": write_action,
        "delegate_action": delegate_action,
        "guide_action": guide_action,
        "actions": actions,
        "limitations": inline["properties"]["result"]["anyOf"][0]["properties"]["limitations"],
        "plan_result": plan_branch,
        "clarify_result": clarify_branch,
    }
    return {
        "type": "object",
        "properties": {
            "result": {
                "anyOf": [
                    {"$ref": "#/$defs/plan_result"},
                    {"$ref": "#/$defs/clarify_result"},
                ]
            }
        },
        "required": ["result"],
        "additionalProperties": False,
        "$defs": definitions,
    }


@_validation_boundary(PlannerValidationStage.PLANNER_RESULT_ENVELOPE)
def validate_planner_result(payload: Any, schema: Mapping[str, Any]) -> PlannerResult:
    """Validate the production planner envelope without executing either outcome.

    Args:
        payload: Untrusted decoded provider output.
        schema: Active canonical schema used to validate a nested RequestPlan.

    Returns:
        A validated RequestPlan or a closed non-executing clarification.

    Raises:
        RequestPlanningError: If the discriminator, payload combination, or nested plan is invalid.
    """
    required_fields = {"outcome", "actions", "limitations", "clarification_code"}
    if (
        not isinstance(payload, dict)
        or not required_fields <= set(payload)
        or set(payload) - (required_fields | {"presentation_intent"})
    ):
        raise RequestPlanningError("PlannerResult must contain only its required fields")
    outcome = payload["outcome"]
    if outcome == "PLAN":
        if (
            set(payload) - (required_fields | {"presentation_intent"})
            or payload["clarification_code"] is not None
            or not isinstance(payload["actions"], list)
            or not isinstance(payload["limitations"], list)
        ):
            raise RequestPlanningError("PLAN must contain actions and limitations only")
        return validate_request_plan(
            {
                "actions": payload["actions"],
                "limitations": payload["limitations"],
                "presentation_intent": payload.get("presentation_intent", "answer"),
            },
            schema,
        )
    if outcome == "CLARIFY":
        code = payload["clarification_code"]
        if (
            set(payload) - (required_fields | {"presentation_intent"})
            or payload["actions"] is not None
            or payload["limitations"] is not None
            or code not in PLANNER_CLARIFICATION_CODES
            or payload.get("presentation_intent") is not None
        ):
            raise RequestPlanningError("CLARIFY must contain one supported code and no actions")
        return PlannerClarification(code)
    raise RequestPlanningError("PlannerResult outcome is unsupported")


@_validation_boundary(PlannerValidationStage.REQUEST_PLAN)
def validate_request_plan(payload: Any, schema: Mapping[str, Any]) -> RequestPlan:
    """Validate untrusted model output and return an immutable non-executing plan.

    Args:
        payload: JSON-decoded planner output to validate locally.
        schema: Parsed canonical Odyssey schema used for dynamic type, filter, and property checks.

    Returns:
        A validated RequestPlan that has not performed retrieval, resolution, or persistence.

    Raises:
        RequestPlanningError: If output is malformed, empty, unsafe, or violates the active contract.
        ValueError: If the canonical schema cannot be projected into safe planner capabilities.
    """
    retrieval_capabilities = build_planner_capabilities(schema)
    write_capabilities = build_write_capabilities(schema)
    if not isinstance(payload, dict) or set(payload) - {
        "actions",
        "limitations",
        "presentation_intent",
    }:
        raise RequestPlanningError("RequestPlan contains unsupported fields")
    raw_actions, limitations = payload.get("actions"), payload.get("limitations")
    presentation_intent = payload.get("presentation_intent", "answer")
    if not isinstance(raw_actions, list) or not raw_actions:
        raise RequestPlanningError("RequestPlan actions must be a non-empty list")
    actions = tuple(
        _validate_action(action, schema, retrieval_capabilities, write_capabilities)
        for action in raw_actions
    )
    return finalize_request_plan(actions, limitations, presentation_intent)


def validate_request_action(action: Any, schema: Mapping[str, Any]) -> RequestAction:
    """Validate one raw action for adapters that preserve a heterogeneous provider sequence."""
    return _validate_action(
        action,
        schema,
        build_planner_capabilities(schema),
        build_write_capabilities(schema),
    )


def finalize_request_plan(
    actions: Sequence[RequestAction], limitations: Any, presentation_intent: Any
) -> RequestPlan:
    """Apply shared plan-level limitations and presentation invariants to validated actions."""
    if not actions or not all(
        isinstance(
            action, (RetrieveAction, WriteAction, DelegateAction, GuideAction, ReminderAction)
        )
        for action in actions
    ):
        raise RequestPlanningError("RequestPlan actions must be a non-empty validated sequence")
    if (
        not isinstance(limitations, list)
        or len(limitations) != len(set(limitations))
        or not all(isinstance(item, str) and item in LIMITATIONS for item in limitations)
    ):
        raise RequestPlanningError(
            "RequestPlan limitations are invalid",
            stage=PlannerValidationStage.REQUEST_PLAN,
            code=PlannerValidationCode.INVALID_LIMITATIONS,
        )
    if presentation_intent not in PRESENTATION_INTENTS:
        raise RequestPlanningError("RequestPlan presentation intent is invalid")
    if presentation_intent != "answer" and (
        len(actions) != 1
        or not isinstance(actions[0], RetrieveAction)
        or actions[0].result_shape != "single"
        or actions[0].plan.link_scope is not None
        or actions[0].plan.relational_reference is not None
    ):
        raise RequestPlanningError("Note-set presentation requires one direct retrieval")
    return RequestPlan(
        actions=tuple(actions),
        limitations=tuple(limitations),
        presentation_intent=presentation_intent,
    )


class OpenAIRequestPlanner:
    """Plan requests with Luna/low while leaving all execution outside this boundary."""

    def __init__(
        self,
        client: ResponsesClient,
        schema: Mapping[str, Any],
        current_context: Mapping[str, str],
        monotonic: Any = perf_counter,
    ) -> None:
        """Initialize a planner with an injected client and runtime schema/context.

        Args:
            client: OpenAI-compatible Responses client supplied by composition code.
            schema: Current canonical Odyssey schema.
            current_context: Current date, time, and timezone used during interpretation.

        Raises:
            RequestPlanningError: If current context is malformed.
        """
        _validate_current_context(current_context)
        self._client = client
        self._schema = schema
        self._current_context = dict(current_context)
        self._monotonic = monotonic
        self.model = PLANNER_MODEL
        self.reasoning_effort = PLANNER_REASONING_EFFORT
        self.last_usage: dict[str, int] | None = None
        self.last_call = False
        self.last_attempt_count = 0
        self.last_response_id: str | None = None
        self.last_provider_status: str | None = None
        self.last_incomplete_reason: str | None = None
        self.last_output_text_chars: int | None = None
        self.last_output_text_bytes: int | None = None
        self.last_parse_status: str | None = None
        self.last_result_kind: str | None = None
        self.last_result_counts: dict[str, int] | None = None
        self.last_result_metadata: dict[str, object] | None = None
        self.last_error_category: str | None = None
        self.last_validation_stage: str | None = None
        self.last_validation_code: str | None = None
        self.last_spans: tuple[OperationalSpan, ...] = ()
        self.last_input_sizes: dict[str, int] | None = None

    @classmethod
    def from_environment(
        cls, schema: Mapping[str, Any], current_context: Mapping[str, str]
    ) -> OpenAIRequestPlanner:
        """Create a production planner using the environment-provided OpenAI API key.

        Args:
            schema: Current canonical Odyssey schema.
            current_context: Current date, time, and timezone used during interpretation.

        Returns:
            A planner backed by the OpenAI Responses API.

        Raises:
            RequestPlanningError: If the API key, OpenAI SDK, or runtime context is unavailable.
        """
        if not os.environ.get("OPENAI_API_KEY"):
            raise RequestPlanningError("OPENAI_API_KEY is required for request planning")
        try:
            from openai import OpenAI
        except ImportError as error:
            raise RequestPlanningError("Install the OpenAI SDK for request planning") from error
        return cls(OpenAI(max_retries=PLANNER_AUTOMATIC_RETRIES), schema, current_context)

    def plan(
        self, request: str, conversation_context: Sequence[Mapping[str, str]] = ()
    ) -> PlannerResult:
        """Interpret one non-empty user request and fail closed on invalid model output.

        Args:
            request: User request to interpret as one ordered RequestPlan.

        Returns:
            A locally validated RequestPlan or non-executing clarification outcome.

        Raises:
            RequestPlanningError: If the request, provider call, JSON response, or plan is invalid.
            ValueError: If the active schema cannot be projected into safe planner capabilities.
        """
        if not isinstance(request, str) or not request.strip():
            raise RequestPlanningError("Request text must be non-empty")
        self.last_call = False
        self.last_usage = None
        self.last_attempt_count = 0
        self.last_response_id = None
        self.last_provider_status = None
        self.last_incomplete_reason = None
        self.last_output_text_chars = None
        self.last_output_text_bytes = None
        self.last_parse_status = None
        self.last_result_kind = None
        self.last_result_counts = None
        self.last_result_metadata = None
        self.last_error_category = None
        self.last_validation_stage = None
        self.last_validation_code = None
        self.last_spans = ()
        self.last_input_sizes = None
        self.last_call = True
        self.last_attempt_count = 1
        recorder = SpanRecorder(self._monotonic(), self._monotonic)
        input_started = self._monotonic()
        sizes: dict[str, int] = {}
        try:
            prompt = render_request_planner_prompt(
                self._schema,
                self._current_context,
                conversation_context,
                size_components=sizes,
            )
            output_schema = planner_result_json_schema(self._schema)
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
                extra_headers=provider_idempotency_headers("planner"),
                model=PLANNER_MODEL,
                reasoning={"effort": PLANNER_REASONING_EFFORT},
                store=False,
                max_output_tokens=PLANNER_MAX_OUTPUT_TOKENS,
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
                        "name": "odyssey_planner_result",
                        "strict": True,
                        "schema": output_schema,
                    }
                },
            )
        except Exception as error:
            recorder.add("provider", provider_started, OperationalOutcome.FAILED, error)
            self.last_spans = recorder.spans
            self.last_error_category = _bounded_provider_metadata(type(error).__name__)
            raise RequestPlanningError("Request planner provider call failed") from error
        recorder.add("provider", provider_started)
        self.last_spans = recorder.spans
        self.last_usage = normalize_provider_usage(response)
        self.last_response_id = _bounded_provider_metadata(getattr(response, "id", None))
        self.last_provider_status = _bounded_provider_metadata(getattr(response, "status", None))
        incomplete_details = getattr(response, "incomplete_details", None)
        incomplete_reason = (
            incomplete_details.get("reason")
            if isinstance(incomplete_details, Mapping)
            else getattr(incomplete_details, "reason", None)
        )
        self.last_incomplete_reason = _bounded_provider_metadata(incomplete_reason)
        output_text = getattr(response, "output_text", None)
        if isinstance(output_text, str):
            self.last_output_text_chars = len(output_text)
            self.last_output_text_bytes = len(output_text.encode("utf-8"))
        if self.last_provider_status != "completed":
            self.last_error_category = "IncompleteProviderResponse"
            raise RequestPlanningError("Request planner provider response was not completed")
        parse_started = self._monotonic()
        try:
            payload = json.loads(output_text)
        except (AttributeError, TypeError, json.JSONDecodeError) as error:
            recorder.add("parse", parse_started, OperationalOutcome.FAILED, error)
            self.last_spans = recorder.spans
            self.last_parse_status = "failed"
            self.last_error_category = (
                "EmptyPlannerOutput"
                if not isinstance(output_text, str) or not output_text.strip()
                else "MalformedPlannerJSON"
            )
            raise RequestPlanningError("Request planner returned malformed JSON") from error
        recorder.add("parse", parse_started)
        self.last_parse_status = "succeeded"
        validation_started = self._monotonic()
        if (
            not isinstance(payload, dict)
            or set(payload) != {"result"}
            or not isinstance(payload["result"], dict)
        ):
            self.last_error_category = "LocalPlannerValidationError"
            self.last_validation_stage = PlannerValidationStage.PLANNER_RESULT_ENVELOPE.value
            self.last_validation_code = PlannerValidationCode.INVALID_FIELDS.value
            recorder.add("validate", validation_started, OperationalOutcome.FAILED)
            self.last_spans = recorder.spans
            raise RequestPlanningError(
                "Request planner result wrapper is invalid",
                stage=PlannerValidationStage.PLANNER_RESULT_ENVELOPE,
                code=PlannerValidationCode.INVALID_FIELDS,
            )
        try:
            result = validate_planner_result(payload["result"], self._schema)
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
            raise
        recorder.add("validate", validation_started)
        self.last_spans = recorder.spans
        self.last_result_kind = "clarify" if isinstance(result, PlannerClarification) else "plan"
        self.last_result_counts = _planner_result_counts(result)
        self.last_result_metadata = _planner_result_metadata(result, self._schema)
        return result


def _bounded_provider_metadata(value: Any) -> str | None:
    """Keep one short provider identifier/status value without response content."""
    if not isinstance(value, str) or not value or len(value) > 128:
        return None
    if re.fullmatch(r"[A-Za-z0-9_.:-]+", value) is None:
        return None
    return value


def _planner_result_counts(result: PlannerResult) -> dict[str, int]:
    """Count only bounded structural categories from one validated planner result."""
    counts = {
        "actions": 0,
        "units": 0,
        "properties": 0,
        "tag_changes": 0,
        "facts": 0,
        "references": 0,
        "filters": 0,
        "limitations": 0,
    }
    if isinstance(result, PlannerClarification):
        return counts
    counts["actions"] = len(result.actions)
    counts["limitations"] = len(result.limitations)
    for action in result.actions:
        selection = None
        if isinstance(action, RetrieveAction):
            selection = action.plan
        elif isinstance(action, WriteAction):
            _count_write_action_structure(counts, action)
        elif isinstance(action, DelegateAction):
            selection = action.selection
        if selection is not None:
            counts["filters"] += _selection_filter_count(selection)
    return counts


def _planner_result_metadata(result: PlannerResult, schema: Mapping[str, Any]) -> dict[str, object]:
    """Expose only schema-owned resource selection metadata, never request content."""
    resources = {
        item["id"]: item
        for item in approved_application_type_definitions(schema)
        if isinstance(item.get("managed_by"), str)
    }
    selections: set[str] = set()
    date_scoped_reads = 0
    exact_date_keyed_reads = 0
    if isinstance(result, RequestPlan):
        for action in result.actions:
            candidates: tuple[tuple[str, SelectionCriteria], ...] = ()
            if isinstance(action, RetrieveAction):
                candidates = (("retrieve", action.plan),)
            elif isinstance(action, DelegateAction) and action.selection is not None:
                candidates = (("delegate", action.selection),)
            elif isinstance(action, WriteAction):
                candidates = tuple(("write", unit.target) for unit in action.units)
            for kind, selection in candidates:
                resource = resources.get(selection.type or "")
                if resource is None:
                    continue
                selections.add(f"{resource['managed_by']}:{selection.type}:{kind}")
                if kind == "retrieve" and selection.date_scope is not None:
                    date_scoped_reads += 1
                if (
                    kind == "retrieve"
                    and selection.query == selection.date_scope
                    and selection.date_scope is not None
                ):
                    exact_date_keyed_reads += 1
    return {
        "application_resource_selections": sorted(selections),
        "date_scoped_application_reads": date_scoped_reads,
        "exact_date_keyed_application_reads": exact_date_keyed_reads,
    }


def _count_write_action_structure(counts: dict[str, int], action: WriteAction) -> None:
    """Add bounded structural counts for one validated write action."""
    counts["units"] += len(action.units)
    for unit in action.units:
        counts["properties"] += len(unit.properties)
        counts["tag_changes"] += len(unit.tag_changes)
        counts["facts"] += len(unit.facts)
        counts["references"] += len(unit.references)
        counts["filters"] += _selection_filter_count(unit.target)


def _selection_filter_count(selection: SelectionCriteria) -> int:
    """Count direct and link-anchor filters without retaining their values."""
    anchor_count = (
        len(selection.link_scope.anchor.filters) if selection.link_scope is not None else 0
    )
    return len(selection.filters) + anchor_count


def _selection_json_schema(capabilities: Mapping[str, Any]) -> dict[str, Any]:
    """Build the shared query/type/filter Structured Outputs shape.

    Args:
        capabilities: Dynamic retrieval/selection capability projection from the canonical schema.

    Returns:
        Closed JSON Schema for either a RetrieveAction plan or KnowledgeUnit target.

    Raises:
        RequestPlanningError: If no deterministic planner filters are available.
    """
    alternatives = _filter_json_schema_alternatives(capabilities)
    if not alternatives:
        raise RequestPlanningError("Canonical schema exposes no planner filters")
    selector_schema = _note_selector_json_schema(capabilities)
    return {
        "type": "object",
        "properties": {
            "entity": {"type": ["string", "null"]},
            "query": {"type": "string"},
            "type": {
                "anyOf": [
                    {"type": "null"},
                    {"type": "string", "enum": list(capabilities["types"])},
                ]
            },
            "type_explicit": {
                "type": "boolean",
                "description": (
                    "True only when the request directly classifies this identity as this canonical type. "
                    "Titles, property roles, relationships, and contextual inference do not count; "
                    "when uncertain, use false."
                ),
            },
            "filters": {"type": "array", "items": {"anyOf": alternatives}},
            "link_scope": {
                "anyOf": [
                    {"type": "null"},
                    {
                        "type": "object",
                        "properties": {
                            "anchor": selector_schema,
                            "direction": {"type": "string", "enum": list(_LINK_DIRECTIONS)},
                            "max_depth": {"type": "integer", "minimum": 1},
                        },
                        "required": ["anchor", "direction", "max_depth"],
                        "additionalProperties": False,
                    },
                ]
            },
            "self_target": {"type": ["string", "null"], "enum": [SELF_TARGET, None]},
            "relational_reference": _relational_reference_json_schema(),
            "collection_subject": {
                "type": ["string", "null"],
                "enum": ["self", "query", None],
            },
            "date_scope": {"type": ["string", "null"]},
        },
        "required": [
            "entity",
            "query",
            "type",
            "type_explicit",
            "filters",
            "link_scope",
            "self_target",
            "relational_reference",
            "collection_subject",
            "date_scope",
        ],
        "additionalProperties": False,
    }


def _relational_reference_json_schema() -> dict[str, Any]:
    """Build the shared bounded relationship-anchor shape for direct and reference selection."""
    shared_properties = {
        "reference": {
            "type": "string",
            "description": _RELATIONAL_REFERENCE_DESCRIPTION,
        },
        "members": {"type": "string", "enum": ["one", "complete_set"]},
    }
    self_reference = {
        "type": "object",
        "properties": {
            **shared_properties,
            "source_kind": {"type": "string", "enum": ["self"]},
            "source_query": {
                "type": "null",
                "description": _RELATIONAL_SOURCE_QUERY_DESCRIPTION,
            },
        },
        "required": ["reference", "source_kind", "source_query", "members"],
        "additionalProperties": False,
    }
    existing_reference = {
        "type": "object",
        "properties": {
            **shared_properties,
            "source_kind": {"type": "string", "enum": ["existing"]},
            "source_query": {
                "type": "string",
                "description": _RELATIONAL_SOURCE_QUERY_DESCRIPTION,
            },
        },
        "required": ["reference", "source_kind", "source_query", "members"],
        "additionalProperties": False,
    }
    return {
        "anyOf": [
            {"type": "null"},
            self_reference,
            existing_reference,
        ]
    }


def _reference_selection_json_schema(capabilities: Mapping[str, Any]) -> dict[str, Any]:
    """Build the compact fact-reference selector with only singular grounded anchors."""
    selector = deepcopy(_note_selector_json_schema(capabilities))
    shared_properties = {
        "reference": {
            "type": "string",
            "description": _RELATIONAL_REFERENCE_DESCRIPTION,
        },
        "members": {"type": "string", "enum": ["one"]},
    }
    self_reference = {
        "type": "object",
        "properties": {
            **shared_properties,
            "source_kind": {"type": "string", "enum": ["self"]},
            "source_query": {
                "type": "null",
                "description": _RELATIONAL_SOURCE_QUERY_DESCRIPTION,
            },
        },
        "required": ["reference", "source_kind", "source_query", "members"],
        "additionalProperties": False,
    }
    existing_reference = {
        "type": "object",
        "properties": {
            **shared_properties,
            "source_kind": {"type": "string", "enum": ["existing"]},
            "source_query": {
                "type": "string",
                "description": _RELATIONAL_SOURCE_QUERY_DESCRIPTION,
            },
        },
        "required": ["reference", "source_kind", "source_query", "members"],
        "additionalProperties": False,
    }
    selector["properties"]["relational_reference"] = {
        "anyOf": [{"type": "null"}, self_reference, existing_reference]
    }
    selector["properties"]["self_target"] = {
        "anyOf": [{"type": "null"}, {"type": "string", "enum": [SELF_TARGET]}]
    }
    selector["required"] = [
        *selector["required"],
        "relational_reference",
        "self_target",
    ]
    return selector


def _collection_selection_json_schema(direct_selection_schema: Mapping[str, Any]) -> dict[str, Any]:
    """Restrict collection planning to a lossless query without direct selection authority."""
    collection_selection = deepcopy(direct_selection_schema)
    properties = collection_selection["properties"]
    properties["entity"] = {"type": "null"}
    empty_filters_schema = deepcopy(direct_selection_schema["properties"]["filters"])
    empty_filters_schema["maxItems"] = 0
    properties["filters"] = empty_filters_schema
    properties["link_scope"] = {"type": "null"}
    properties["self_target"] = {"type": "null"}
    properties["relational_reference"] = {"type": "null"}
    properties["type"] = {"type": "null"}
    # Collections have no direct type selection, so explicit-vs-inferred type metadata does not
    # apply to this selector. Preserve the established collection provider contract.
    properties.pop("type_explicit", None)
    collection_selection["required"].remove("type_explicit")
    properties["collection_subject"] = {"type": "string", "enum": ["self", "query"]}
    properties["date_scope"] = {"type": "null"}
    return collection_selection


def _single_retrieval_selection_json_schema(
    direct_selection_schema: Mapping[str, Any],
) -> dict[str, Any]:
    """Restrict single retrievals so collection scope cannot compete with direct selection.

    Args:
        direct_selection_schema: Shared direct selection shape used by writes and delegation.

    Returns:
        Closed single-retrieval selection schema with no semantic-member collection scope.
    """
    single_retrieval_selection = deepcopy(direct_selection_schema)
    single_retrieval_selection["properties"]["collection_subject"] = {"type": "null"}
    single_retrieval_selection["properties"]["link_scope"] = {"type": "null"}
    return single_retrieval_selection


def _note_selector_json_schema(capabilities: Mapping[str, Any]) -> dict[str, Any]:
    """Build the non-recursive graph-anchor selector Structured Outputs shape."""
    alternatives = _filter_json_schema_alternatives(capabilities)
    return {
        "type": "object",
        "properties": {
            "entity": {"type": ["string", "null"]},
            "query": {"type": "string"},
            "type": {
                "anyOf": [
                    {"type": "null"},
                    {"type": "string", "enum": list(capabilities["types"])},
                ]
            },
            "type_explicit": {
                "type": "boolean",
                "description": (
                    "True only when the request directly classifies this identity as this canonical type. "
                    "Titles, property roles, relationships, and contextual inference do not count; "
                    "when uncertain, use false."
                ),
            },
            "filters": {"type": "array", "items": {"anyOf": alternatives}},
        },
        "required": ["entity", "query", "type", "type_explicit", "filters"],
        "additionalProperties": False,
    }


def _filter_json_schema_alternatives(capabilities: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Build strict dynamic filter alternatives shared by retrieval and write selection.

    Args:
        capabilities: Dynamic selection capabilities keyed by canonical filter field.

    Returns:
        JSON Schema alternatives for every supported field/operator combination.
    """
    alternatives: list[dict[str, Any]] = []
    for field, definition in capabilities["filters"].items():
        scalar: dict[str, Any] = {
            "type": "integer" if definition["value_type"] == "integer" else "string"
        }
        if definition["controlled_values"]:
            scalar["enum"] = definition["controlled_values"]
        operator_descriptions = {
            "eq": "Exact equality.",
            "in": "Value is one of the listed values.",
            "gt": "Strict lower bound; value must be greater than the threshold.",
            "gte": "Inclusive lower bound; value may equal or exceed the threshold.",
            "lt": "Strict upper bound; value must be less than the threshold.",
            "lte": "Inclusive upper bound; value may equal or be below the threshold.",
            "contains": "The declared array contains this value.",
        }
        for operator in definition["operators"]:
            alternatives.append(
                {
                    "type": "object",
                    "properties": {
                        "field": {
                            "type": "string",
                            "enum": [field],
                            "description": definition["description"],
                        },
                        "op": {
                            "type": "string",
                            "enum": [operator],
                            "description": operator_descriptions[operator],
                        },
                        "value": {"type": "array", "items": scalar} if operator == "in" else scalar,
                    },
                    "required": ["field", "op", "value"],
                    "additionalProperties": False,
                }
            )
    return alternatives


def planner_filter_array_json_schema(capabilities: Mapping[str, Any]) -> dict[str, Any]:
    """Expose the shared dynamic closed filter array for alternate provider action branches."""
    return {
        "type": "array",
        "items": {"anyOf": _filter_json_schema_alternatives(capabilities)},
    }


def _property_changes_json_schema(write_capabilities: Mapping[str, Any]) -> dict[str, Any]:
    """Build dynamic strict property-change alternatives from type-specific properties.

    Args:
        write_capabilities: Writable type/property projection from the canonical schema.

    Returns:
        Closed array schema supporting generic set/remove changes for known properties.

    Raises:
        RequestPlanningError: If a projected property uses an unsupported value type.
    """
    alternatives: list[dict[str, Any]] = []
    grouped: dict[tuple[str, str], tuple[Mapping[str, Any], list[str]]] = {}
    for type_id, type_definition in write_capabilities["types"].items():
        for field, definition in type_definition["properties"].items():
            definition_key = json.dumps(definition, sort_keys=True, separators=(",", ":"))
            key = (field, definition_key)
            if key not in grouped:
                grouped[key] = (definition, [])
            grouped[key][1].append(type_id)
    for (field, _definition_key), (definition, applies_to) in grouped.items():
        scalar = _property_value_json_schema(definition)
        field_schema = {
            "type": "string",
            "enum": [field],
            "description": "Writable for target type(s): " + ", ".join(applies_to) + ".",
        }
        field_operations = [("set", scalar), ("remove", {"type": "null"})]
        if definition.get("value_type") == "array[note]":
            member_schema = {"type": "string"}
            target_types = definition.get("constraints", {}).get("target_types")
            if target_types:
                member_schema["description"] = (
                    "Stable note reference of target type(s): " + ", ".join(target_types)
                )
            field_operations.extend(
                (("add_member", member_schema), ("remove_member", member_schema))
            )
        alternatives.extend(
            [
                {
                    "type": "object",
                    "properties": {
                        "field": field_schema,
                        "op": {"type": "string", "enum": [op]},
                        "value": value_schema,
                    },
                    "required": ["field", "op", "value"],
                    "additionalProperties": False,
                }
                for op, value_schema in field_operations
            ]
        )
    if alternatives:
        return {"type": "array", "items": {"anyOf": alternatives}}
    return {
        "type": "array",
        "items": {"type": "object", "properties": {}, "additionalProperties": False},
        "maxItems": 0,
    }


def planner_property_changes_json_schema(
    write_capabilities: Mapping[str, Any],
) -> dict[str, Any]:
    """Expose schema-derived property mutations without duplicating their value-type mapping."""
    return _property_changes_json_schema(write_capabilities)


def _property_value_json_schema(definition: Mapping[str, Any]) -> dict[str, Any]:
    """Map one supported property definition to its basic strict JSON value shape.

    Args:
        definition: Schema-derived writable property capability.

    Returns:
        JSON Schema fragment for the property's value type.

    Raises:
        RequestPlanningError: If the property value type has no Structured Outputs mapping.
    """
    value_type = definition["value_type"]
    if value_type == "integer":
        schema = {"type": "integer"}
        constraints = definition.get("constraints", {})
        for bound in ("minimum", "maximum"):
            if bound in constraints:
                schema[bound] = constraints[bound]
        return schema
    if value_type == "array[string]":
        return {"type": "array", "items": {"type": "string"}}
    if value_type == "array[note]":
        return {"type": "array", "items": {"type": "string"}}
    if value_type == "note":
        return {"type": "string"}
    if value_type not in {"string", "date"}:
        raise RequestPlanningError(f"Unsupported writable property value type: {value_type!r}")
    value_schema = {"type": "string"}
    constraints = definition.get("constraints", {})
    if value_type == "string" and constraints.get("enum"):
        value_schema["enum"] = list(constraints["enum"])
    return value_schema


def _validate_current_context(current_context: Mapping[str, str]) -> None:
    """Reject incomplete dynamic date/time context before it reaches a planner prompt."""
    if set(current_context) != _CURRENT_CONTEXT_KEYS or not all(
        isinstance(value, str) and value.strip() for value in current_context.values()
    ):
        raise RequestPlanningError(
            "Current context must contain non-empty date, time, and timezone"
        )


def _validate_action(
    action: Any,
    schema: Mapping[str, Any],
    retrieval_capabilities: Mapping[str, Any],
    write_capabilities: Mapping[str, Any],
) -> RequestAction:
    """Validate one discriminated action without executing retrieval or persistence."""
    if not isinstance(action, dict):
        raise RequestPlanningError("RequestPlan action must be an object")
    if action.get("kind") == "write":
        return _validate_write_action(action, schema, retrieval_capabilities, write_capabilities)
    if action.get("kind") == "delegate":
        return _validate_delegate_action(action, schema, retrieval_capabilities)
    if action.get("kind") == "guide":
        if (
            set(action) != {"kind", "request"}
            or not isinstance(action.get("request"), str)
            or not action["request"].strip()
        ):
            raise RequestPlanningError("GuideAction request is invalid")
        return GuideAction(action["request"].strip())
    if action.get("kind") != "retrieve" or set(action) not in (
        {"kind", "plan"},
        {"kind", "plan", "result_shape"},
    ):
        raise RequestPlanningError("RequestPlan action kind is invalid")
    return _validate_retrieve_action(action, schema, retrieval_capabilities)


@_validation_boundary(PlannerValidationStage.RETRIEVE_ACTION)
def _validate_retrieve_action(
    action: Mapping[str, Any], schema: Mapping[str, Any], capabilities: Mapping[str, Any]
) -> RetrieveAction:
    """Validate one retrieval action and its shared selection criteria."""
    plan = _validate_selection(action["plan"], schema, capabilities, label="RetrievalPlan")
    shape = action.get("result_shape", "single")
    if shape not in {"single", "collection"}:
        raise RequestPlanningError("RetrieveAction result shape is invalid")
    if plan.semantic_set is not None:
        # Historical validated plans remain readable, but new provider output has no such field.
        return RetrieveAction(plan=plan, result_shape="collection")
    if (
        shape == "collection"
        and plan.collection_subject is None
        and "collection_subject" not in action["plan"]
    ):
        # Historical plans did not encode collection scope.  Keep them readable under the
        # generic query scope; new Structured Output always emits the explicit required bit.
        plan = replace(plan, collection_subject="query")
    if shape == "collection" and (
        plan.entity is not None
        or plan.type is not None
        or plan.filters
        or plan.link_scope is not None
        or plan.self_target is not None
        or plan.relational_reference is not None
        or plan.semantic_set is not None
        or plan.collection_subject not in {"self", "query"}
    ):
        raise RequestPlanningError(
            "Collection retrieval conflicts with direct selection",
            code=PlannerValidationCode.SELECTION_MODE_CONFLICT,
        )
    if shape == "single" and plan.collection_subject is not None:
        raise RequestPlanningError(
            "Collection subject requires collection retrieval",
            code=PlannerValidationCode.SELECTION_MODE_CONFLICT,
        )
    return RetrieveAction(plan=plan, result_shape=shape)


@_validation_boundary(PlannerValidationStage.DELEGATE_ACTION)
def _validate_delegate_action(
    action: Mapping[str, Any], schema: Mapping[str, Any], capabilities: Mapping[str, Any]
) -> DelegateAction:
    """Validate generic delegated work without selecting or executing an application.

    Args:
        action: Untrusted delegated-action object returned by the planner.
        schema: Parsed canonical schema used by optional shared selection validation.
        capabilities: Dynamic shared selection capabilities derived from that schema.

    Returns:
        Immutable delegated work containing only a subrequest and optional generic selection.

    Raises:
        RequestPlanningError: If the action is not closed, has an empty request, or has invalid
            shared selection criteria.
    """
    if set(action) != {"kind", "request", "selection"}:
        raise RequestPlanningError("DelegateAction fields are invalid")
    request, raw_selection = action["request"], action["selection"]
    if not isinstance(request, str) or not request.strip():
        raise RequestPlanningError(
            "DelegateAction request must be non-empty",
            stage=PlannerValidationStage.DELEGATE_ACTION,
            code=PlannerValidationCode.EMPTY_REQUEST,
        )
    selection = (
        None
        if raw_selection is None
        else _validate_selection(
            raw_selection, schema, capabilities, label="DelegateAction selection"
        )
    )
    if selection is not None and selection.semantic_set is not None:
        raise RequestPlanningError("semantic set requires RetrieveAction")
    return DelegateAction(request=request.strip(), selection=selection)


@_validation_boundary(PlannerValidationStage.SELECTION)
def _validate_selection(
    raw: Any,
    schema: Mapping[str, Any],
    capabilities: Mapping[str, Any],
    *,
    label: str,
) -> SelectionCriteria:
    """Validate the shared query/type/filters selection contract.

    Args:
        raw: Untrusted selection object emitted by the planner.
        schema: Parsed canonical schema used by the shared deterministic filter validator.
        capabilities: Dynamic selection capabilities derived from that schema.
        label: Human-readable contract name used in validation errors.

    Returns:
        Immutable validated selection criteria reusable by retrieval or write targeting.

    Raises:
        RequestPlanningError: If query, type, filter shape, or filter semantics are invalid.
    """
    required = {
        "entity",
        "query",
        "type",
        "filters",
        "link_scope",
        "self_target",
        "relational_reference",
        "semantic_set",
        "collection_subject",
        "date_scope",
    }
    # Plans produced before the collection-subject correction remain readable.
    # Provider output for the current contract is still closed and includes it.
    previous_required = required - {"date_scope"}
    semantic_optional_date_required = required - {"semantic_set"}
    current_provider_required = required - {"semantic_set", "date_scope"}
    older_required = required - {"semantic_set", "collection_subject", "date_scope"}
    pre_relational_required = required - {
        "semantic_set",
        "relational_reference",
        "collection_subject",
        "date_scope",
    }
    legacy_required = {"entity", "query", "type", "filters", "link_scope"}
    legacy_date_required = legacy_required | {"date_scope"}
    legacy_minimum = {"query", "type", "filters"}
    if not isinstance(raw, dict) or (
        set(raw) - {"type_explicit"} != required
        and set(raw) - {"type_explicit"} != previous_required
        and set(raw) - {"type_explicit"} != semantic_optional_date_required
        and set(raw) - {"type_explicit"} != current_provider_required
        and set(raw) - {"type_explicit"} != older_required
        and set(raw) - {"type_explicit"} != pre_relational_required
        and set(raw) - {"type_explicit"} != legacy_required
        and set(raw) - {"type_explicit"} != legacy_date_required
        and set(raw) - {"type_explicit"} != legacy_minimum
    ):
        raise RequestPlanningError(
            f"{label} fields are invalid", code=PlannerValidationCode.INVALID_SELECTION_FIELDS
        )
    entity, query, note_type, raw_filters = (
        raw.get("entity"),
        raw["query"],
        raw["type"],
        raw["filters"],
    )
    type_explicit = raw.get("type_explicit")
    if (type_explicit is not None and not isinstance(type_explicit, bool)) or (
        type_explicit is True and note_type is None
    ):
        raise RequestPlanningError(f"{label} type evidence is invalid")
    if entity is not None and (not isinstance(entity, str) or not entity.strip()):
        raise RequestPlanningError(
            f"{label} entity must be null or non-empty", code=PlannerValidationCode.INVALID_ENTITY
        )
    if not isinstance(query, str) or not query.strip():
        raise RequestPlanningError(
            f"{label} query must be non-empty",
            stage=PlannerValidationStage.SELECTION,
            code=PlannerValidationCode.EMPTY_QUERY,
        )
    if note_type is not None and note_type not in capabilities["types"]:
        raise RequestPlanningError(
            f"{label} type is invalid",
            stage=PlannerValidationStage.SELECTION,
            code=PlannerValidationCode.INVALID_TYPE,
        )
    raw_date_scope = raw.get("date_scope")
    date_scope: str | None = None
    if raw_date_scope is not None:
        if label != "RetrievalPlan":
            raise RequestPlanningError(
                f"{label} date scope is available only for retrieval",
                code=PlannerValidationCode.INVALID_SELECTION_FIELDS,
            )
        try:
            date_scope = (
                normalize_iso_date(raw_date_scope.strip())
                if isinstance(raw_date_scope, str)
                else None
            )
        except (TypeError, TemporalValueError) as error:
            raise RequestPlanningError(
                f"{label} date scope must be an exact ISO date",
                stage=PlannerValidationStage.SELECTION,
                code=PlannerValidationCode.INVALID_ENTITY,
            ) from error
        if date_scope is None:
            raise RequestPlanningError(
                f"{label} date scope must be an exact ISO date",
                stage=PlannerValidationStage.SELECTION,
                code=PlannerValidationCode.INVALID_ENTITY,
            )
        resources = [
            resource_id
            for resource_id, resource in capabilities.get("application_resources", {}).items()
            if resource.get("managed_by") == "calendar"
        ]
        if len(resources) != 1 or note_type not in (None, resources[0]):
            raise RequestPlanningError(
                f"{label} date scope has no unique compatible Calendar resource",
                stage=PlannerValidationStage.SELECTION,
                code=PlannerValidationCode.INVALID_TYPE,
            )
        if entity is not None or raw.get("filters") or raw.get("link_scope") is not None:
            raise RequestPlanningError(
                f"{label} date scope conflicts with direct identity or filters",
                code=PlannerValidationCode.INVALID_SELECTION_FIELDS,
            )
        if any(
            raw.get(field) is not None
            for field in ("self_target", "relational_reference", "semantic_set")
        ):
            raise RequestPlanningError(
                f"{label} date scope conflicts with identity or semantic collection scope",
                code=PlannerValidationCode.INVALID_SELECTION_FIELDS,
            )
        query = date_scope
        note_type = resources[0]
    application_resource = capabilities.get("application_resources", {}).get(note_type)
    if application_resource is not None and (label in {"KnowledgeUnit target", "RetrievalPlan"}):
        if application_resource.get("managed_by") != "calendar":
            raise RequestPlanningError(
                f"{label} application owner is not enabled",
                stage=PlannerValidationStage.SELECTION,
                code=PlannerValidationCode.INVALID_TYPE,
            )
        try:
            normalized_date = normalize_iso_date(query.strip())
        except (TypeError, TemporalValueError) as error:
            raise RequestPlanningError(
                f"{label} must identify one exact ISO date",
                stage=PlannerValidationStage.SELECTION,
                code=PlannerValidationCode.INVALID_ENTITY,
            ) from error
        if entity is not None or raw_filters or raw.get("link_scope") is not None:
            raise RequestPlanningError(
                f"{label} managed date targets cannot include entity aliases, filters, or graph scope",
                stage=PlannerValidationStage.SELECTION,
                code=PlannerValidationCode.INVALID_SELECTION_FIELDS,
            )
        query = normalized_date
    if not isinstance(raw_filters, list):
        raise RequestPlanningError(
            f"{label} filters must be a list", code=PlannerValidationCode.INVALID_SELECTION_FIELDS
        )
    _validate_planner_filters(raw_filters, note_type, capabilities)
    if application_resource is None:
        try:
            validate_context_filters(dict(schema), raw_filters, note_type=note_type)
        except ValueError as error:
            raise RequestPlanningError(
                f"{label} filters are invalid",
                stage=PlannerValidationStage.FILTER,
                code=PlannerValidationCode.INVALID_FILTER,
            ) from error
    link_scope = _validate_link_scope(raw.get("link_scope"), schema, capabilities, label=label)
    self_target = raw.get("self_target")
    if self_target not in (None, SELF_TARGET):
        raise RequestPlanningError(
            f"{label} self_target is invalid", code=PlannerValidationCode.INVALID_SELF_TARGET
        )
    if self_target == SELF_TARGET and (entity is not None or note_type not in (None, "person")):
        raise RequestPlanningError(
            f"{label} self_target must select the direct person target",
            code=PlannerValidationCode.INVALID_SELF_TARGET,
        )
    relational = _validate_relational_reference(raw.get("relational_reference"), label=label)
    semantic_set = _validate_semantic_set_intent(
        raw.get("semantic_set"), label=label, allowed_member_types=capabilities["types"]
    )
    collection_subject = raw.get("collection_subject")
    if collection_subject not in {None, "self", "query"}:
        raise RequestPlanningError(
            f"{label} collection subject is invalid",
            code=PlannerValidationCode.INVALID_SELECTION_FIELDS,
        )
    if collection_subject is not None and label != "RetrievalPlan":
        raise RequestPlanningError(
            f"{label} collection subject requires retrieval",
            code=PlannerValidationCode.SELECTION_MODE_CONFLICT,
        )
    if relational is not None and (
        entity is not None or self_target is not None or link_scope is not None or raw_filters
    ):
        raise RequestPlanningError(
            f"{label} relational reference conflicts with direct selection",
            code=PlannerValidationCode.RELATIONAL_REFERENCE_CONFLICT,
        )
    if relational is not None and semantic_set is not None:
        raise RequestPlanningError(
            f"{label} semantic set conflicts with relational reference",
            code=PlannerValidationCode.RELATIONAL_REFERENCE_CONFLICT,
        )
    if semantic_set is not None and (
        entity is not None or self_target is not None or link_scope is not None or raw_filters
    ):
        raise RequestPlanningError(
            f"{label} semantic set conflicts with direct selection",
            code=PlannerValidationCode.SELECTION_MODE_CONFLICT,
        )
    return SelectionCriteria(
        entity=entity.strip() if isinstance(entity, str) else None,
        query=query.strip(),
        type=note_type,
        filters=tuple(
            ContextFilter(item["field"], item["op"], item["value"]) for item in raw_filters
        ),
        link_scope=link_scope,
        self_target=self_target,
        relational_reference=relational,
        semantic_set=semantic_set,
        collection_subject=collection_subject,
        date_scope=date_scope,
        type_explicit=type_explicit,
    )


def _validate_semantic_set_intent(
    raw: Any, *, label: str, allowed_member_types: Sequence[str]
) -> SemanticSetIntent | None:
    """Accept bounded set wording while rejecting planner-supplied canonical authority."""
    if raw is None:
        return None
    required = {
        "subject_kind",
        "subject_query",
        "member_query",
        "explicit_qualifiers",
        "asks_exhaustive",
    }
    if not isinstance(raw, dict) or set(raw) not in (required, required | {"member_type"}):
        raise RequestPlanningError(
            f"{label} semantic set fields are invalid",
            code=PlannerValidationCode.INVALID_SEMANTIC_SET_FIELDS,
        )
    subject_kind = raw["subject_kind"]
    subject_query = raw["subject_query"]
    member_query = raw["member_query"]
    qualifiers = raw["explicit_qualifiers"]
    exhaustive = raw["asks_exhaustive"]
    member_type = raw.get("member_type")
    if (
        subject_kind not in {"self", "query"}
        or not isinstance(member_query, str)
        or not member_query.strip()
        or not isinstance(qualifiers, str)
        or not isinstance(exhaustive, bool)
        or (member_type is not None and member_type not in allowed_member_types)
        or (subject_kind == "self" and subject_query is not None)
        or (
            subject_kind == "query"
            and (not isinstance(subject_query, str) or not subject_query.strip())
        )
    ):
        raise RequestPlanningError(
            f"{label} semantic set is invalid",
            code=PlannerValidationCode.INVALID_SEMANTIC_SET_INVARIANT,
        )
    for value in (subject_query, member_query, qualifiers):
        if value is None:
            continue
        if (
            len(value) > 256
            or any(ord(character) < 32 or ord(character) == 127 for character in value)
            or _STABLE_ID_PATTERN.search(value)
            or "[[" in value
            or ".md" in value.casefold()
            or any(character in value for character in ("/", "\\"))
        ):
            raise RequestPlanningError(
                f"{label} semantic set wording is unsafe",
                code=PlannerValidationCode.UNSAFE_SEMANTIC_SET_WORDING,
            )
    return SemanticSetIntent(
        subject_kind=subject_kind,
        subject_query=subject_query.strip() if isinstance(subject_query, str) else None,
        member_query=member_query.strip(),
        explicit_qualifiers=qualifiers.strip(),
        asks_exhaustive=exhaustive,
        member_type=member_type,
    )


def _validate_reference_selection(
    raw: Any,
    schema: Mapping[str, Any],
    capabilities: Mapping[str, Any],
) -> SelectionCriteria:
    """Validate the compact semantic lookup contract used by fact references.

    References may use either the trusted SELF binding or the same bounded
    relationship anchor as a singular write target when their identity is
    defined by current canonical membership. They still cannot request graph
    traversal, collection semantics, or a complete member set.
    """
    base_keys = {"entity", "query", "type", "filters"}
    if not isinstance(raw, dict) or set(raw) - {"type_explicit"} not in (
        base_keys,
        {*base_keys, "relational_reference"},
        {*base_keys, "self_target"},
        {*base_keys, "relational_reference", "self_target"},
    ):
        raise RequestPlanningError("KnowledgeReference selection fields are invalid")
    selector = _validate_note_selector(
        {key: raw[key] for key in base_keys},
        schema,
        capabilities,
        label="KnowledgeReference selection",
    )
    type_explicit = raw.get("type_explicit")
    if (type_explicit is not None and not isinstance(type_explicit, bool)) or (
        type_explicit is True and selector.type is None
    ):
        raise RequestPlanningError("KnowledgeReference type evidence is invalid")
    relational = _validate_relational_reference(
        raw.get("relational_reference"), label="KnowledgeReference selection"
    )
    self_target = raw.get("self_target")
    if self_target not in (None, SELF_TARGET):
        raise RequestPlanningError(
            "KnowledgeReference self_target is invalid",
            code=PlannerValidationCode.INVALID_SELF_TARGET,
        )
    if self_target is not None and (
        selector.entity is not None
        or selector.type not in (None, "person")
        or selector.filters
        or relational is not None
    ):
        raise RequestPlanningError(
            "KnowledgeReference SELF selector conflicts with ordinary identity",
            code=PlannerValidationCode.INVALID_SELF_TARGET,
        )
    if relational is not None and relational.members != "one":
        raise RequestPlanningError(
            "KnowledgeReference relational reference must select one identity"
        )
    if relational is not None and (selector.entity is not None or selector.filters):
        raise RequestPlanningError(
            "KnowledgeReference relational reference conflicts with direct selection",
            code=PlannerValidationCode.RELATIONAL_REFERENCE_CONFLICT,
        )
    return SelectionCriteria(
        entity=selector.entity,
        query=selector.query,
        type=selector.type,
        filters=selector.filters,
        link_scope=None,
        self_target=self_target,
        relational_reference=relational,
        semantic_set=None,
        collection_subject=None,
        type_explicit=type_explicit,
    )


def _validate_relational_reference(raw: Any, *, label: str) -> RelationalReference | None:
    """Accept only bounded source-relative wording, never a model-supplied identity."""
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != {
        "reference",
        "source_kind",
        "source_query",
        "members",
    }:
        raise RequestPlanningError(f"{label} relational reference fields are invalid")
    if (
        not isinstance(raw["reference"], str)
        or not raw["reference"].strip()
        or raw["source_kind"] not in {"self", "existing"}
        or raw["members"] not in {"one", "complete_set"}
        or (raw["source_kind"] == "self" and raw["source_query"] is not None)
        or (
            raw["source_kind"] == "existing"
            and (not isinstance(raw["source_query"], str) or not raw["source_query"].strip())
        )
    ):
        raise RequestPlanningError(f"{label} relational reference is invalid")
    for value in (raw["reference"], raw["source_query"]):
        if value is None:
            continue
        if (
            len(value) > 256
            or any(ord(char) < 32 or ord(char) == 127 for char in value)
            or _STABLE_ID_PATTERN.search(value)
            or "[[" in value
        ):
            raise RequestPlanningError(f"{label} relational wording is unsafe")
    if raw["source_query"] is not None and (
        ".md" in raw["source_query"].casefold()
        or any(character in raw["source_query"] for character in ("/", "\\"))
    ):
        raise RequestPlanningError(f"{label} relational source cannot be a path")
    return RelationalReference(
        raw["reference"].strip(),
        raw["source_kind"],
        raw["source_query"].strip() if raw["source_query"] is not None else None,
        raw["members"],
    )


@_validation_boundary(PlannerValidationStage.NOTE_SELECTOR)
def _validate_note_selector(
    raw: Any, schema: Mapping[str, Any], capabilities: Mapping[str, Any], *, label: str
) -> NoteSelector:
    """Validate a graph anchor without permitting recursive link scopes."""
    required = {"entity", "query", "type", "filters"}
    if not isinstance(raw, dict) or set(raw) != required:
        raise RequestPlanningError(f"{label} fields are invalid")
    entity, query, note_type, raw_filters = (
        raw["entity"],
        raw["query"],
        raw["type"],
        raw["filters"],
    )
    if entity is not None and (not isinstance(entity, str) or not entity.strip()):
        raise RequestPlanningError(f"{label} entity must be null or non-empty")
    if not isinstance(query, str) or not query.strip():
        raise RequestPlanningError(
            f"{label} query must be non-empty",
            stage=PlannerValidationStage.NOTE_SELECTOR,
            code=PlannerValidationCode.EMPTY_QUERY,
        )
    if note_type is not None and note_type not in capabilities["types"]:
        raise RequestPlanningError(
            f"{label} type is invalid",
            stage=PlannerValidationStage.NOTE_SELECTOR,
            code=PlannerValidationCode.INVALID_TYPE,
        )
    if not isinstance(raw_filters, list):
        raise RequestPlanningError(f"{label} filters must be a list")
    _validate_planner_filters(raw_filters, note_type, capabilities)
    try:
        validate_context_filters(dict(schema), raw_filters, note_type=note_type)
    except ValueError as error:
        raise RequestPlanningError(
            f"{label} filters are invalid",
            stage=PlannerValidationStage.FILTER,
            code=PlannerValidationCode.INVALID_FILTER,
        ) from error
    return NoteSelector(
        entity=entity.strip() if isinstance(entity, str) else None,
        query=query.strip(),
        type=note_type,
        filters=tuple(
            ContextFilter(item["field"], item["op"], item["value"]) for item in raw_filters
        ),
    )


@_validation_boundary(PlannerValidationStage.LINK_SCOPE)
def _validate_link_scope(
    raw: Any, schema: Mapping[str, Any], capabilities: Mapping[str, Any], *, label: str
) -> LinkScope | None:
    """Validate optional non-executing wikilink traversal intent."""
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != {"anchor", "direction", "max_depth"}:
        raise RequestPlanningError(f"{label} link_scope is invalid")
    direction, max_depth = raw["direction"], raw["max_depth"]
    if direction not in _LINK_DIRECTIONS:
        raise RequestPlanningError(f"{label} link_scope direction is invalid")
    if not isinstance(max_depth, int) or isinstance(max_depth, bool) or max_depth < 1:
        raise RequestPlanningError(f"{label} link_scope max_depth is invalid")
    return LinkScope(
        anchor=_validate_note_selector(
            raw["anchor"], schema, capabilities, label=f"{label} anchor"
        ),
        direction=direction,
        max_depth=max_depth,
    )


@_validation_boundary(PlannerValidationStage.WRITE_ACTION)
def _validate_write_action(
    action: Mapping[str, Any],
    schema: Mapping[str, Any],
    retrieval_capabilities: Mapping[str, Any],
    write_capabilities: Mapping[str, Any],
) -> WriteAction:
    """Validate one semantic write action without resolving identity or persisting data.

    Args:
        action: Untrusted write-action object returned by the planner.
        schema: Parsed canonical schema used by shared target-filter validation.
        retrieval_capabilities: Dynamic query/type/filter contract for write targets.
        write_capabilities: Dynamic canonical property contract for write mutations.

    Returns:
        Immutable semantic write preparation with safe targets, payloads, and references.

    Raises:
        RequestPlanningError: If units are malformed, violate intent payload rules, or reference an
            unknown or self target.
    """
    raw_units = action.get("units")
    if set(action) != {"kind", "units"} or not isinstance(raw_units, list) or not raw_units:
        raise RequestPlanningError("WriteAction must contain non-empty units")
    units = tuple(
        _validate_knowledge_unit(raw, schema, retrieval_capabilities, write_capabilities)
        for raw in raw_units
    )
    units = _lower_reference_selections(units)
    for index, unit in enumerate(units):
        for reference in unit.references:
            if (
                reference.target_index is None
                or reference.target_index >= len(units)
                or reference.target_index == index
            ):
                raise RequestPlanningError(
                    "KnowledgeUnit reference target is invalid",
                    code=PlannerValidationCode.INVALID_REFERENCE,
                )
    bulk_indexes = {index for index, unit in enumerate(units) if unit.cardinality == "all_matching"}
    for _index, unit in enumerate(units):
        if unit.cardinality == "all_matching" and unit.references:
            raise RequestPlanningError(
                "all_matching KnowledgeUnit cannot contain references",
                code=PlannerValidationCode.INVALID_REFERENCE,
            )
        if any(reference.target_index in bulk_indexes for reference in unit.references):
            raise RequestPlanningError(
                "KnowledgeReference cannot target an all_matching unit",
                code=PlannerValidationCode.INVALID_REFERENCE,
            )
    referenced_targets = {
        reference.target_index
        for unit in units
        for reference in unit.references
        if reference.target_index is not None
    }
    for index, unit in enumerate(units):
        has_payload = bool(
            unit.properties or unit.tag_changes or unit.facts or unit.destination_type
        )
        if unit.intent in {"amend", "remove"} and not has_payload:
            raise RequestPlanningError(
                "KnowledgeUnit amend and remove intents require mutation payload",
                code=PlannerValidationCode.INVALID_MUTATION,
            )
        if unit.intent == "record" and not has_payload and index not in referenced_targets:
            if (
                unit.cardinality != "one"
                or unit.target.type not in write_capabilities["ordinary_types"]
            ):
                raise RequestPlanningError(
                    "Payload-free record requires one schema-declared ordinary identity",
                    code=PlannerValidationCode.INVALID_MUTATION,
                )
    return WriteAction(units=units)


def _lower_reference_selections(units: tuple[KnowledgeUnit, ...]) -> tuple[KnowledgeUnit, ...]:
    """Lower provider semantic reference selections into existing internal unit indexes.

    Provider output describes what a reference means. Core keeps the established execution contract
    by turning each unmatched selection into one internal existing-identity lookup unit. An exact
    same-request target is reused when it is unique, so dependency semantics remain deterministic
    without asking the model to count unit indexes.
    """
    lowered_units: list[KnowledgeUnit] = []
    synthetic_units: list[KnowledgeUnit] = []
    synthetic_selections: list[SelectionCriteria] = []

    for source_index, unit in enumerate(units):
        lowered_references: list[KnowledgeReference] = []
        for reference in unit.references:
            if reference.selection is None:
                lowered_references.append(reference)
                continue
            matching_indexes = [
                index
                for index, candidate in enumerate(units)
                if index != source_index
                and candidate.cardinality == "one"
                and candidate.target == reference.selection
            ]
            if len(matching_indexes) > 1:
                raise RequestPlanningError(
                    "KnowledgeReference selection matches multiple write units",
                    code=PlannerValidationCode.INVALID_REFERENCE,
                )
            if matching_indexes:
                target_index = matching_indexes[0]
            else:
                synthetic_offset = next(
                    (
                        index
                        for index, selection in enumerate(synthetic_selections)
                        if selection == reference.selection
                    ),
                    None,
                )
                if synthetic_offset is None:
                    synthetic_offset = len(synthetic_units)
                    synthetic_selections.append(reference.selection)
                    synthetic_units.append(
                        KnowledgeUnit(
                            target=reference.selection,
                            intent="record",
                            properties=(),
                            tag_changes=(),
                            facts=(),
                            references=(),
                            cardinality="one",
                            destination_type=None,
                            reference_lookup_only=True,
                        )
                    )
                target_index = len(units) + synthetic_offset
            lowered_references.append(
                KnowledgeReference(target_index, reference.role, reference.mention)
            )
        lowered_units.append(replace(unit, references=tuple(lowered_references)))

    return (*lowered_units, *synthetic_units)


@_validation_boundary(PlannerValidationStage.KNOWLEDGE_UNIT)
def _validate_knowledge_unit(
    unit: Any,
    schema: Mapping[str, Any],
    retrieval_capabilities: Mapping[str, Any],
    write_capabilities: Mapping[str, Any],
) -> KnowledgeUnit:
    """Validate one write target, mutation payload, and local reference set.

    Args:
        unit: Untrusted model object for one semantic write target.
        schema: Parsed canonical schema used for deterministic target-filter validation.
        retrieval_capabilities: Shared query/type/filter capability projection.
        write_capabilities: Type-scoped writable property capability projection.

    Returns:
        One immutable KnowledgeUnit with no physical persistence authority.

    Raises:
        RequestPlanningError: If target, intent, properties, facts, or references violate the
            Phase 15.1 contract.
    """
    required = {
        "target",
        "occurrence_date",
        "cardinality",
        "intent",
        "properties",
        "tag_changes",
        "facts",
        "references",
        "destination_type",
    }
    # Luna's Structured Output includes occurrence_date explicitly (possibly
    # null), but the Core contract also receives older, date-free callers.
    # Absence means no occurrence-date override; non-null dates are validated
    # strictly below. This is backward compatibility, not a special case.
    minimum = required - {
        "cardinality",
        "destination_type",
        "tag_changes",
        "occurrence_date",
    }
    if not isinstance(unit, dict) or not minimum.issubset(unit) or set(unit) - required:
        raise RequestPlanningError("KnowledgeUnit fields are invalid")
    occurrence_date = unit.get("occurrence_date")
    target_payload = unit["target"]
    if occurrence_date is not None:
        if not isinstance(occurrence_date, str):
            raise RequestPlanningError("Occurrence date must be an exact ISO date")
        try:
            occurrence_date = normalize_iso_date(occurrence_date)
        except (TemporalValueError, ValueError) as error:
            raise RequestPlanningError("Occurrence date must be an exact ISO date") from error
        calendar_resources = [
            note_type
            for note_type, resource in write_capabilities.get("application_resources", {}).items()
            if resource.get("managed_by") == "calendar"
        ]
        if len(calendar_resources) != 1:
            raise RequestPlanningError(
                "Occurrence date has no unique schema-managed Calendar owner",
                stage=PlannerValidationStage.KNOWLEDGE_UNIT,
                code=PlannerValidationCode.INVALID_TYPE,
            )
        # A resolved occurrence date is the Core-owned resource key. The model's
        # target selection is redundant here and may still contain a natural-language
        # date description; normalize it before strict selection validation so that
        # this duplicate field cannot prevent the authoritative date from binding.
        if isinstance(target_payload, dict):
            target_payload = dict(target_payload)
            target_payload.update(
                {
                    "entity": None,
                    "query": occurrence_date,
                    "type": calendar_resources[0],
                    "filters": [],
                    "link_scope": None,
                    "self_target": None,
                    "relational_reference": None,
                    "semantic_set": None,
                    "collection_subject": None,
                    "date_scope": None,
                }
            )
    target_capabilities = _write_target_selection_capabilities(
        retrieval_capabilities, write_capabilities
    )
    target = _validate_selection(
        target_payload, schema, target_capabilities, label="KnowledgeUnit target"
    )
    if target.semantic_set is not None:
        raise RequestPlanningError("semantic set requires RetrieveAction")
    cardinality = unit.get("cardinality", "one")
    if cardinality not in {"one", "all_matching"}:
        raise RequestPlanningError(
            "KnowledgeUnit cardinality is invalid",
            stage=PlannerValidationStage.KNOWLEDGE_UNIT,
            code=PlannerValidationCode.INVALID_CARDINALITY,
        )
    if cardinality == "all_matching" and target.entity is not None:
        raise RequestPlanningError(
            "all_matching KnowledgeUnit target.entity must be null",
            code=PlannerValidationCode.INVALID_CARDINALITY,
        )
    if cardinality == "all_matching" and target.self_target is not None:
        raise RequestPlanningError(
            "self_target requires one direct target",
            code=PlannerValidationCode.INVALID_CARDINALITY,
        )
    if cardinality == "all_matching" and target.relational_reference is not None:
        raise RequestPlanningError(
            "relational member sets use one source unit",
            code=PlannerValidationCode.INVALID_CARDINALITY,
        )
    intent = unit["intent"]
    if intent not in WRITE_INTENTS:
        raise RequestPlanningError("KnowledgeUnit intent is invalid")

    destination_type = unit.get("destination_type")
    if (
        destination_type is not None
        and destination_type not in write_capabilities["ordinary_types"]
    ):
        raise RequestPlanningError("KnowledgeUnit destination_type is invalid")
    if destination_type is not None and (cardinality != "one" or intent != "amend"):
        raise RequestPlanningError(
            "Type migration requires intent=amend and cardinality=one",
            code=PlannerValidationCode.INVALID_MUTATION,
        )

    raw_properties = unit["properties"]
    if not isinstance(raw_properties, list):
        raise RequestPlanningError("KnowledgeUnit properties must be a list")
    properties = _validate_property_changes(
        raw_properties, destination_type or target.type, intent, write_capabilities
    )
    tag_changes = _validate_tag_changes(unit.get("tag_changes", []), intent)
    application_resource = write_capabilities.get("application_resources", {}).get(target.type)
    if application_resource is not None and application_resource.get("managed_by") == "calendar":
        if (
            cardinality != "one"
            or intent == "delete"
            or properties
            or tag_changes
            or destination_type is not None
        ):
            raise RequestPlanningError(
                "Calendar-managed Day writes accept one fact mutation without metadata changes",
                code=PlannerValidationCode.INVALID_MUTATION,
            )

    raw_facts = unit["facts"]
    if (
        not isinstance(raw_facts, list)
        or len(raw_facts) != len(set(raw_facts))
        or not all(isinstance(fact, str) and fact.strip() for fact in raw_facts)
    ):
        raise RequestPlanningError(
            "KnowledgeUnit facts must be unique non-empty strings",
            code=PlannerValidationCode.INVALID_MUTATION,
        )
    if any("\n" in fact or "\r" in fact or "<!-- odyssey:fact" in fact for fact in raw_facts):
        raise RequestPlanningError(
            "KnowledgeUnit facts must be single-line and must not contain Odyssey fact markers",
            code=PlannerValidationCode.INVALID_MUTATION,
        )
    if intent == "delete" and (raw_properties or tag_changes or raw_facts):
        raise RequestPlanningError(
            "KnowledgeUnit delete intent requires empty properties, tag_changes, and facts",
            code=PlannerValidationCode.INVALID_MUTATION,
        )

    raw_references = unit["references"]
    if not isinstance(raw_references, list):
        raise RequestPlanningError("KnowledgeUnit references must be a list")
    references: list[KnowledgeReference] = []
    for reference in raw_references:
        if not isinstance(reference, dict):
            raise RequestPlanningError(
                "KnowledgeUnit reference is invalid",
                code=PlannerValidationCode.INVALID_REFERENCE,
            )
        keys = set(reference)
        if keys not in (
            {"target_index", "role", "mention"},
            {"selection", "role", "mention"},
        ):
            raise RequestPlanningError(
                "KnowledgeUnit reference is invalid",
                code=PlannerValidationCode.INVALID_REFERENCE,
            )
        if (
            not isinstance(reference["role"], str)
            or not reference["role"].strip()
            or not isinstance(reference["mention"], str)
            or not reference["mention"].strip()
            or "[[" in reference["mention"]
            or "]]" in reference["mention"]
        ):
            raise RequestPlanningError(
                "KnowledgeUnit reference is invalid",
                code=PlannerValidationCode.INVALID_REFERENCE,
            )
        target_index: int | None = None
        selection: SelectionCriteria | None = None
        if "target_index" in reference:
            raw_target_index = reference["target_index"]
            if (
                not isinstance(raw_target_index, int)
                or isinstance(raw_target_index, bool)
                or raw_target_index < 0
            ):
                raise RequestPlanningError(
                    "KnowledgeUnit reference is invalid",
                    code=PlannerValidationCode.INVALID_REFERENCE,
                )
            target_index = raw_target_index
        else:
            selection = _validate_reference_selection(
                reference["selection"], schema, retrieval_capabilities
            )
        references.append(
            KnowledgeReference(
                target_index=target_index,
                role=reference["role"].strip(),
                mention=reference["mention"].strip(),
                selection=selection,
            )
        )
    if any(
        reference.selection is not None and reference.selection == target
        for reference in references
    ):
        raise RequestPlanningError(
            "KnowledgeReference cannot select its own KnowledgeUnit target",
            code=PlannerValidationCode.INVALID_REFERENCE,
        )
    marker_indexes = _validate_fact_reference_markers(raw_facts, len(references))
    for reference_index in range(len(references)):
        if reference_index not in marker_indexes:
            raise RequestPlanningError(
                "KnowledgeReference has no fact occurrence marker",
                code=PlannerValidationCode.INVALID_REFERENCE,
            )
    return KnowledgeUnit(
        target=target,
        intent=intent,
        properties=properties,
        tag_changes=tag_changes,
        facts=tuple(fact.strip() for fact in raw_facts),
        references=tuple(references),
        cardinality=cardinality,
        destination_type=destination_type,
        occurrence_date=occurrence_date,
    )


@_validation_boundary(PlannerValidationStage.REFERENCE, PlannerValidationCode.INVALID_REFERENCE)
def _validate_fact_reference_markers(facts: Sequence[Any], reference_count: int) -> set[int]:
    """Validate internal reference markers and return their local reference indexes.

    Args:
        facts: Untrusted planner fact strings for one KnowledgeUnit.
        reference_count: Number of references in that same unit's references array.

    Returns:
        Set of local reference indexes represented by at least one marker.

    Raises:
        RequestPlanningError: If markers are malformed, out of range, or raw wikilinks appear.
    """
    indexes: set[int] = set()
    for fact in facts:
        if "[[" in fact or "]]" in fact:
            raise RequestPlanningError("Planner facts must not contain Markdown wikilinks")
        cursor = 0
        while True:
            start = fact.find("{{ref", cursor)
            if start < 0:
                break
            match = _REFERENCE_MARKER_PATTERN.match(fact, start)
            if match is None:
                raise RequestPlanningError("KnowledgeUnit fact reference marker is malformed")
            reference_index = int(match.group(1))
            if reference_index >= reference_count:
                raise RequestPlanningError("KnowledgeUnit fact reference marker is out of range")
            indexes.add(reference_index)
            cursor = match.end()
    return indexes


@_validation_boundary(PlannerValidationStage.PROPERTY_CHANGE)
def _validate_property_changes(
    raw_properties: Sequence[Any],
    note_type: str | None,
    intent: str,
    write_capabilities: Mapping[str, Any],
) -> tuple[PropertyChange, ...]:
    """Validate property changes against the selected type and shared Core value rules.

    Args:
        raw_properties: Untrusted ordered property-change objects from one KnowledgeUnit.
        note_type: Canonical target type used to scope allowed property IDs.
        intent: Semantic write intent controlling the allowed property operation.
        write_capabilities: Active schema-derived type/property capability projection.

    Returns:
        Immutable validated property changes in planner order.

    Raises:
        RequestPlanningError: If field scope, operation, uniqueness, nullability, or value semantics
            violate the active write contract.
    """
    if raw_properties and note_type is None:
        raise RequestPlanningError("KnowledgeUnit properties require a canonical target type")
    if intent == "delete" and raw_properties:
        raise RequestPlanningError("KnowledgeUnit delete intent cannot mutate properties")
    allowed_ops = {
        "record": {"set", "add_member", "remove_member"},
        "amend": {"set", "add_member", "remove_member"},
        "remove": {"remove"},
        "delete": set(),
    }[intent]
    type_properties = (
        write_capabilities["types"][note_type]["properties"] if note_type is not None else {}
    )
    changes: list[PropertyChange] = []
    seen: set[str] = set()
    for raw in raw_properties:
        if not isinstance(raw, dict) or set(raw) != {"field", "op", "value"}:
            raise RequestPlanningError("Each property change must contain field, op, and value")
        field, op, value = raw["field"], raw["op"], raw["value"]
        if not isinstance(field, str) or field not in type_properties:
            raise RequestPlanningError(
                "KnowledgeUnit property field is invalid for its target type"
            )
        member_op = op in {"add_member", "remove_member"}
        if field in seen and not member_op:
            raise RequestPlanningError("KnowledgeUnit property fields must be unique")
        if not member_op:
            seen.add(field)
        property_ops = (
            _PROPERTY_OPS
            if type_properties[field]["value_type"] == "array[note]"
            else _PROPERTY_OPS[:2]
        )
        if op not in property_ops or op not in allowed_ops:
            raise RequestPlanningError(
                "KnowledgeUnit property operation is incompatible with intent"
            )
        if op == "remove":
            if value is not None:
                raise RequestPlanningError("Property remove operation requires null value")
        elif op in {"add_member", "remove_member"}:
            if not isinstance(value, str) or not value.strip():
                raise RequestPlanningError("Note array member operation requires one reference ID")
        else:
            if value is None:
                raise RequestPlanningError("Property set operation requires a non-null value")
            try:
                validate_field_value(field, value, type_properties[field])
            except NoteValidationError as error:
                raise RequestPlanningError("KnowledgeUnit property value is invalid") from error
        changes.append(PropertyChange(field=field, op=op, value=value))
    return tuple(changes)


@_validation_boundary(PlannerValidationStage.TAG_CHANGE)
def _validate_tag_changes(raw_tag_changes: Any, intent: str) -> tuple[TagChange, ...]:
    """Validate explicit free-form tag mutations for one knowledge unit.

    Args:
        raw_tag_changes: Untrusted ordered tag operations from the planner.
        intent: Write intent that restricts allowed tag operations.
    Returns:
        Immutable item-level tag changes in planner order.

    Raises:
        RequestPlanningError: If operations are malformed, unknown, conflicting, or incompatible.
    """
    if not isinstance(raw_tag_changes, list):
        raise RequestPlanningError("KnowledgeUnit tag_changes must be a list")
    if intent == "delete" and raw_tag_changes:
        raise RequestPlanningError("Delete intent cannot mutate tags")
    if intent == "remove" and any(
        item.get("op") == "add" for item in raw_tag_changes if isinstance(item, dict)
    ):
        raise RequestPlanningError("Remove intent cannot add tags")
    result = []
    seen = set()
    for item in raw_tag_changes:
        if not isinstance(item, dict) or set(item) != {"op", "value"}:
            raise RequestPlanningError("Tag change is invalid")
        op, value = item["op"], item["value"]
        if (
            op not in _TAG_CHANGE_OPS
            or not isinstance(value, str)
            or not value.strip()
            or value != value.strip()
            or "\n" in value
            or "\r" in value
        ):
            raise RequestPlanningError("Tag change is invalid")
        key = value
        if key in seen:
            raise RequestPlanningError("Duplicate or conflicting tag change")
        seen.add(key)
        result.append(TagChange(op, value))
    return tuple(result)


@_validation_boundary(PlannerValidationStage.FILTER, PlannerValidationCode.INVALID_FILTER)
def _validate_planner_filters(
    filters: Sequence[Any], note_type: str | None, capabilities: Mapping[str, Any]
) -> None:
    """Restrict selection filters to dynamic capabilities and compatible type scopes."""
    known = capabilities["filters"]
    ordinary_types = set(capabilities["filters"]["type"]["controlled_values"])
    managed_types = set(capabilities.get("application_resources", {}))
    candidates = ordinary_types
    if note_type is not None:
        candidates = {note_type} if note_type in managed_types else candidates & {note_type}
    for item in filters:
        if not isinstance(item, dict) or set(item) != {"field", "op", "value"}:
            raise RequestPlanningError("Each selection filter must contain field, op, and value")
        definition = known.get(item["field"])
        if definition is None or item["op"] not in definition["operators"]:
            raise RequestPlanningError("Selection filter field or operator is invalid")
        if item["op"] == "in":
            if not isinstance(item["value"], list) or not item["value"]:
                raise RequestPlanningError("The in operator requires a non-empty value list")
        elif isinstance(item["value"], list):
            raise RequestPlanningError("Only the in operator accepts a value list")
        if item["field"] == "type":
            values = item["value"] if isinstance(item["value"], list) else [item["value"]]
            candidates &= set(values)
    if not candidates:
        raise RequestPlanningError("Selection type restrictions are contradictory")
    for item in filters:
        if item["field"] != "type" and not candidates <= set(known[item["field"]]["applies_to"]):
            raise RequestPlanningError("Selection filter is incompatible with its candidate types")
