"""Safe Phase 16.1 write-target selection over validated planning and resolution contracts."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any

from odyssey_core.clarification_presentation import ClarificationPresentation
from odyssey_core.context import find_filtered_note_ids
from odyssey_core.contextual import ContextualReasoner
from odyssey_core.identity import (
    ExactResolutionOutcome,
    find_deleted_exact_entity_candidates,
    resolve_exact_entity,
)
from odyssey_core.identity_boundary import (
    AuthenticatedActorContext,
    SelfBindingError,
    SelfBindingRepository,
)
from odyssey_core.request_planning import KnowledgeUnit
from odyssey_core.resolution import ExistingEntityOutcome, resolve_existing_entity
from odyssey_core.schema_types import ordinary_type_ids
from odyssey_core.semantic import SemanticEntityIndex, TextEmbedder
from odyssey_core.storage import VaultRepository
from odyssey_core.temporal import CalendarDayCollisionError, CalendarDayRepository


class WriteTargetOutcome(Enum):
    """Represent the only safe Phase 16.1 target decisions."""

    UPDATE = "UPDATE"
    CREATE = "CREATE"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"


@dataclass(frozen=True, slots=True)
class WriteTargetDecision:
    """Describe one non-persisting target decision for a validated knowledge unit.

    Attributes:
        outcome: Whether later work may update, create, or must clarify.
        existing_note_id: Selected stable note ID only for ``UPDATE``.
        target_type: Canonical type only for ``CREATE``.
        reason: Small stable explanation for a non-update decision.
        candidate_note_ids: Existing stable IDs retained when clarification is required.
    """

    outcome: WriteTargetOutcome
    existing_note_id: str | None = None
    target_type: str | None = None
    reason: str | None = None
    candidate_note_ids: tuple[str, ...] = ()
    clarification: ClarificationPresentation | None = None


def decide_write_target(
    unit: KnowledgeUnit,
    *,
    repository: VaultRepository,
    schema: dict[str, Any],
    semantic_index: SemanticEntityIndex,
    embedder: TextEmbedder,
    contextual_reasoner: ContextualReasoner,
    semantic_limit: int,
    explicit_new_entity: bool = False,
    authenticated_actor: AuthenticatedActorContext | None = None,
    self_binding_repository: SelfBindingRepository | None = None,
) -> WriteTargetDecision:
    """Resolve one validated write target and authorize only safe later work.

    ``target.entity`` is privileged exact identity wording; otherwise the planner's target query
    is passed through the existing layered resolver, allowing contextual identities to accumulate.
    Target filters are evaluated against current validated notes before resolution, so they can only
    narrow candidates. This function never allocates an ID/path, invokes persistence, or executes
    a delegated action.

    Args:
        unit: One Phase 15 validated semantic write unit.
        repository: Authoritative Markdown vault used by existing resolution.
        schema: Canonical schema defining current types and filters.
        semantic_index: Existing Phase 10 semantic candidate index.
        embedder: Existing local query embedder.
        contextual_reasoner: Existing injected Phase 11 reasoner boundary.
        semantic_limit: Explicit Phase 11 semantic candidate budget.
        explicit_new_entity: Explicit application-level NEW authorization. This is not inferred from
            ordinary record wording and permits a fresh ID despite a deleted identity collision.

    Returns:
        Immutable UPDATE, CREATE, or NEEDS_CLARIFICATION authorization only.

    Raises:
        ValueError: If the supposedly validated unit or resolver inputs are malformed.
        ExistingEntityResolutionError: If existing identity evidence cannot be safely inspected.
    """
    if not isinstance(unit, KnowledgeUnit):
        raise ValueError("Write target requires a validated KnowledgeUnit")
    target = unit.target
    if target.relational_reference is not None:
        return _clarification("relational_resolution_required")
    if target.link_scope is not None:
        return _clarification("unsupported_link_scope")
    managed_definition = next(
        (
            item
            for item in schema.get("types", ())
            if isinstance(item, dict) and item.get("id") == target.type
        ),
        None,
    )
    if managed_definition is not None and managed_definition.get("managed_by") == "calendar":
        if unit.reference_lookup_only or unit.target.entity is not None or unit.target.filters:
            return _clarification("invalid_calendar_day_target")
        try:
            day = CalendarDayRepository(repository, schema).resolve(target.query)
        except (CalendarDayCollisionError, TypeError, ValueError):
            return _clarification("invalid_calendar_day_target")
        if day.materialized:
            return WriteTargetDecision(WriteTargetOutcome.UPDATE, existing_note_id=day.id)
        if unit.intent == "record":
            return WriteTargetDecision(WriteTargetOutcome.CREATE, target_type=target.type)
        return _clarification("calendar_day_not_materialized")
    if target.self_target is not None:
        if target.self_target != "self" or target.type not in (None, "person"):
            return _clarification("invalid_self_target")
        if authenticated_actor is None or self_binding_repository is None:
            return _clarification("self_identity_unavailable")
        try:
            binding = self_binding_repository.resolve(authenticated_actor.stable_user_id)
        except SelfBindingError:
            return _clarification("self_identity_unavailable")
        if target.filters:
            allowed_ids = find_filtered_note_ids(
                repository, schema, target.filters, note_type="person"
            )
            if binding.person_note_id not in allowed_ids:
                return _clarification("self_identity_unavailable")
        return WriteTargetDecision(
            WriteTargetOutcome.UPDATE, existing_note_id=binding.person_note_id
        )
    canonical_types = _canonical_types(schema)
    if target.type is not None and target.type not in canonical_types:
        return _clarification("invalid_target_type")
    reference = target.entity or target.query
    if not isinstance(reference, str) or not reference.strip() or not isinstance(target.query, str):
        return _clarification("invalid_target")
    # Only a type explicitly established by the request may narrow identity resolution.
    # Inferred types remain available below as the type for a genuinely new identity.
    resolution_type = target.type if target.type_explicit is True else None
    if (target.entity is not None and not target.filters
            and (unit.reference_lookup_only or target.type_explicit is not True)):
        # A guessed type cannot disambiguate the same exact name or alias across types.
        exact = resolve_exact_entity(repository, schema, target.entity)
        if unit.reference_lookup_only and exact.outcome is ExactResolutionOutcome.EXACT_MATCH:
            assert exact.candidate is not None
            if (target.type is not None and target.type_explicit is not False
                    and exact.candidate.type != target.type):
                return _clarification("ambiguous_existing_target", (exact.candidate.id,))
            return WriteTargetDecision(
                WriteTargetOutcome.UPDATE, existing_note_id=exact.candidate.id
            )
        if exact.outcome is ExactResolutionOutcome.AMBIGUOUS_EXACT_MATCH:
            return _clarification(
                "ambiguous_existing_target", tuple(candidate.id for candidate in exact.candidates)
            )
    allowed_ids = None
    if target.filters:
        allowed_ids = find_filtered_note_ids(
            repository, schema, target.filters, note_type=resolution_type
        )
    self_note_id = None
    if authenticated_actor is not None and self_binding_repository is not None:
        try:
            self_note_id = self_binding_repository.resolve(
                authenticated_actor.stable_user_id
            ).person_note_id
        except SelfBindingError:
            self_note_id = None
    resolution = resolve_existing_entity(
        reference,
        target.query,
        type=resolution_type,
        repository=repository,
        schema=schema,
        semantic_index=semantic_index,
        embedder=embedder,
        contextual_reasoner=contextual_reasoner,
        semantic_limit=semantic_limit,
        allowed_candidate_ids=allowed_ids,
        expand_relationship_context=True,
        # A type-inferred target must not become SELF merely because broadening removed its type.
        self_note_id=self_note_id if resolution_type == "person" else None,
    )
    if resolution.outcome is ExistingEntityOutcome.RESOLVED:
        assert resolution.id is not None
        return WriteTargetDecision(WriteTargetOutcome.UPDATE, existing_note_id=resolution.id)
    if resolution.offers_clarification:
        return _clarification(
            "ambiguous_existing_target", resolution.candidate_ids, resolution.clarification
        )
    if resolution.has_ambiguous_exact_evidence:
        return _clarification(
            "ambiguous_existing_target", resolution.candidate_ids, resolution.clarification
        )
    if (
        resolution.outcome is ExistingEntityOutcome.UNRESOLVED
        and not unit.reference_lookup_only
        and target.type_explicit is True
        and target.type is not None
        and not target.filters
        and not explicit_new_entity
    ):
        # A planner's inferred ordinary type must not hide an existing canonical identity or
        # alias of another schema type. Broaden only after the typed lookup found no identity;
        # the shared resolver can then select the existing note or preserve ambiguity.
        untyped_resolution = resolve_existing_entity(
            reference,
            target.query,
            type=None,
            repository=repository,
            schema=schema,
            semantic_index=semantic_index,
            embedder=embedder,
            contextual_reasoner=contextual_reasoner,
            semantic_limit=semantic_limit,
            allowed_candidate_ids=allowed_ids,
            expand_relationship_context=True,
            self_note_id=self_note_id if target.type == "person" else None,
        )
        if untyped_resolution.outcome is ExistingEntityOutcome.RESOLVED:
            assert untyped_resolution.id is not None
            if target.type_explicit is not False:
                return _clarification("ambiguous_existing_target", (untyped_resolution.id,))
            return WriteTargetDecision(
                WriteTargetOutcome.UPDATE, existing_note_id=untyped_resolution.id
            )
        if (
            untyped_resolution.offers_clarification
            or untyped_resolution.has_ambiguous_exact_evidence
        ):
            return _clarification(
                "ambiguous_existing_target",
                untyped_resolution.candidate_ids,
                untyped_resolution.clarification,
            )
    if unit.intent == "record" and target.type is not None:
        if not explicit_new_entity:
            deleted = find_deleted_exact_entity_candidates(
                repository, schema, reference, type=target.type
            )
            if deleted:
                return _clarification(
                    "deleted_identity_collision", tuple(item.id for item in deleted)
                )
        return WriteTargetDecision(WriteTargetOutcome.CREATE, target_type=target.type)
    return _clarification("unresolved_existing_target")


def _canonical_types(schema: dict[str, Any]) -> frozenset[str]:
    """Return ordinary semantic type IDs or reject an unusable schema."""
    try:
        types = ordinary_type_ids(schema)
    except ValueError:
        raise ValueError("Supplied schema is not usable") from None
    if not types:
        raise ValueError("Supplied schema is not usable")
    return types


def _clarification(
    reason: str,
    candidate_note_ids: tuple[str, ...] = (),
    presentation: ClarificationPresentation | None = None,
) -> WriteTargetDecision:
    """Build a fail-closed clarification decision without asserting an identity."""
    return WriteTargetDecision(
        WriteTargetOutcome.NEEDS_CLARIFICATION,
        reason=reason,
        candidate_note_ids=candidate_note_ids,
        clarification=presentation,
    )
