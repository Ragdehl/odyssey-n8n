"""Non-persisting Phase 16.5B target identity preflight."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from .context import find_filtered_note_ids
from .clarification import ClarificationChoice, evidence_digest
from .clarification_presentation import ClarificationPresentation
from .identity_boundary import (
    AuthenticatedActorContext,
    SelfBindingError,
    SelfBindingRepository,
)
from .identity import ExactResolutionOutcome, resolve_exact_entity
from .notes import NoteFormatError, NoteValidationError, parse_note, validate_note
from .observability import SpanRecorder
from .relational_resolution import (
    RelationalResolutionError,
    ResolvedRelationalReference,
    current_singular_relational_evidence_guard,
    resolve_relational_reference,
)
from .relationship_evidence import (
    EvidenceDirection,
    RelationshipEvidenceProjector,
    TargetProjectionStatus,
)
from .request_planning import KnowledgeReference, KnowledgeUnit, SelectionCriteria, WriteAction
from .storage import VaultRepository
from .temporal import (
    CalendarDayCollisionError,
    CalendarDayRepository,
    calendar_day_id,
    calendar_day_path,
    normalize_iso_date,
)
from .write_target import WriteTargetDecision, WriteTargetOutcome, decide_write_target


class ReferencePreflightError(RuntimeError):
    """Indicate that a target identity or creation path cannot be safely preallocated."""


class RelationshipWritePreflightError(ReferencePreflightError):
    """Indicate that current relationship evidence cannot safely authorize a shared-fact write."""


@dataclass(frozen=True, slots=True)
class UnitTargetPreflight:
    """Describe the immutable target identity decision for one ordered knowledge unit."""

    unit_index: int
    outcome: WriteTargetOutcome
    stable_id: str | None = None
    canonical_name: str | None = None
    path: str | None = None
    candidate_note_ids: tuple[str, ...] = ()
    reason: str | None = None
    reference_only: bool = False
    clarification: ClarificationPresentation | None = None


@dataclass(frozen=True, slots=True)
class ResolvedRelationshipMember:
    """Bind one no-write member unit to a stable ID from deterministic relationship evidence."""

    unit_index: int
    stable_id: str


@dataclass(frozen=True, slots=True)
class RelationshipWriteBinding:
    """Describe current source facts and their exact reference-only member bindings.

    This is Core-internal write preparation data. The source ID and locator are re-grounded against
    current Markdown before any target ID is admitted to the ordinary preflight table. Member stable
    IDs must exactly match the re-grounded complete target set; their unit order is independent of
    literal-link order in the source fact.
    """

    source_unit_index: int
    evidence_source_id: str
    fact_locator: str
    members: tuple[ResolvedRelationshipMember, ...]
    additional_fact_locators: tuple[str, ...] = ()


def _preflight_atlas_bound_target(
    unit_index: int,
    unit: KnowledgeUnit,
    stable_id: str,
    *,
    repository: VaultRepository,
    schema: dict[str, Any],
    authenticated_actor: AuthenticatedActorContext | None,
    self_binding_repository: SelfBindingRepository | None,
) -> UnitTargetPreflight:
    """Recheck an Atlas decision against current canonical state without resolving it again."""
    target = unit.target
    if target.link_scope is not None or target.relational_reference is not None:
        raise ReferencePreflightError("Atlas binding cannot replace graph selection")
    if target.self_target is not None:
        if target.self_target != "self" or authenticated_actor is None or self_binding_repository is None:
            raise ReferencePreflightError("Atlas SELF binding is not authenticated")
        try:
            self_id = self_binding_repository.resolve(
                authenticated_actor.stable_user_id
            ).person_note_id
        except SelfBindingError as error:
            raise ReferencePreflightError("Atlas SELF binding is unavailable") from error
        if stable_id != self_id:
            raise ReferencePreflightError("Atlas SELF binding changed")

    definition = next(
        (row for row in schema.get("types", ())
         if isinstance(row, dict) and row.get("id") == target.type),
        None,
    )
    if isinstance(definition, dict) and definition.get("managed_by") == "calendar":
        try:
            day = CalendarDayRepository(repository, schema).resolve(target.query)
        except (CalendarDayCollisionError, TypeError, ValueError) as error:
            raise ReferencePreflightError("Atlas Calendar binding changed") from error
        if not day.materialized or day.id != stable_id:
            raise ReferencePreflightError("Atlas Calendar binding changed")

    path, name = _find_existing_identity(repository, schema, stable_id)
    try:
        note = parse_note(repository.read_text(path))
        validate_note(note, schema)
    except (NoteFormatError, NoteValidationError) as error:
        raise ReferencePreflightError("Atlas binding no longer identifies a valid note") from error
    note_type = note.metadata.get("type")
    if note.metadata.get("deleted") is True:
        raise ReferencePreflightError("Atlas binding identifies an inactive note")
    if authenticated_actor is not None and self_binding_repository is not None and note_type == "person":
        try:
            authenticated_self_id = self_binding_repository.resolve(
                authenticated_actor.stable_user_id
            ).person_note_id
        except SelfBindingError as error:
            if target.self_target == "self":
                raise ReferencePreflightError("Atlas SELF binding is unavailable") from error
        else:
            if stable_id == authenticated_self_id and target.self_target != "self":
                raise ReferencePreflightError("Atlas binding cannot target SELF as a described identity")
    if target.type is not None and note_type != target.type:
        raise ReferencePreflightError("Atlas binding type changed")
    if target.filters:
        allowed = find_filtered_note_ids(
            repository,
            schema,
            target.filters,
            note_type=target.type,
        )
        if stable_id not in allowed:
            raise ReferencePreflightError("Atlas binding no longer satisfies its filters")
    return UnitTargetPreflight(
        unit_index,
        WriteTargetOutcome.UPDATE,
        stable_id,
        name,
        path,
        reference_only=unit.reference_lookup_only,
    )


def allocate_stable_id() -> str:
    """Return a full random UUID for a newly authorized canonical note."""
    return str(uuid4())


def preflight_write_action(
    action: WriteAction,
    *,
    repository: VaultRepository,
    schema: dict[str, Any],
    semantic_index: Any,
    embedder: Any,
    contextual_reasoner: Any,
    semantic_limit: int,
    id_allocator: Callable[[], str] = allocate_stable_id,
    authenticated_actor: AuthenticatedActorContext | None = None,
    self_binding_repository: SelfBindingRepository | None = None,
    span_recorder: SpanRecorder | None = None,
    clarification_choice: ClarificationChoice | None = None,
    semantic_set_selector: Any | None = None,
    atlas_bindings: Mapping[int, str] | None = None,
    authorized_new_targets: Mapping[int, tuple[str, str]] | None = None,
) -> tuple[UnitTargetPreflight, ...]:
    """Decide every ordered unit once and preallocate safe CREATE identities without writing.

    Existing targets reuse the authoritative note ID, path, and metadata name. Authorized record
    targets receive an injectable full UUID and a creation-time ``<name> - <uuid>.md`` path.
    References must consume this returned table by ``target_index``; this function never resolves
    a unit per occurrence and never invokes a writer or persistence primitive.

    Args:
        action: Validated ordered write action to preflight.
        repository: Authoritative Markdown repository used for resolution and collision checks.
        schema: Canonical note schema.
        semantic_index: Existing local semantic candidate index.
        embedder: Existing local query embedder.
        contextual_reasoner: Injected contextual resolver boundary.
        semantic_limit: Explicit semantic candidate budget.
        id_allocator: Zero-argument full-ID allocator, injectable for deterministic tests.

    Returns:
        One immutable target result per action unit, in unit order.

    Raises:
        ValueError: If the action or allocator contract is malformed.
        ReferencePreflightError: If an allocated ID/path is unsafe or collides.
    """
    if atlas_bindings is None:
        atlas_bindings = dict(action.atlas_bindings)
    if authorized_new_targets is None:
        authorized_new_targets = {
            index: (name, note_type)
            for index, name, note_type in action.authorized_new_targets
        }
    return _preflight_write_action(
        action,
        repository=repository,
        schema=schema,
        semantic_index=semantic_index,
        embedder=embedder,
        contextual_reasoner=contextual_reasoner,
        semantic_limit=semantic_limit,
        id_allocator=id_allocator,
        authenticated_actor=authenticated_actor,
        self_binding_repository=self_binding_repository,
        span_recorder=span_recorder,
        clarification_choice=clarification_choice,
        semantic_set_selector=semantic_set_selector,
        _validated_atlas_bindings=atlas_bindings,
        _authorized_new_targets=authorized_new_targets,
    )


def _preflight_write_action(
    action: WriteAction,
    *,
    repository: VaultRepository,
    schema: dict[str, Any],
    semantic_index: Any,
    embedder: Any,
    contextual_reasoner: Any,
    semantic_limit: int,
    id_allocator: Callable[[], str],
    authenticated_actor: AuthenticatedActorContext | None,
    self_binding_repository: SelfBindingRepository | None,
    span_recorder: SpanRecorder | None,
    clarification_choice: ClarificationChoice | None = None,
    semantic_set_selector: Any | None = None,
    _validated_reference_targets: Mapping[int, str] | None = None,
    _validated_relationship_targets: Mapping[int, str] | None = None,
    _validated_atlas_bindings: Mapping[int, str] | None = None,
    _authorized_new_targets: Mapping[int, tuple[str, str]] | None = None,
) -> tuple[UnitTargetPreflight, ...]:
    """Implement preflight with private, relationship-validated target bindings."""
    if not isinstance(action, WriteAction):
        raise ValueError("Reference preflight requires a WriteAction")
    choice_index = (
        clarification_choice.unit_index if clarification_choice is not None else None
    )
    if clarification_choice is not None:
        choice_index = 0 if choice_index is None else choice_index
        if (
            not isinstance(choice_index, int)
            or isinstance(choice_index, bool)
            or not 0 <= choice_index < len(action.units)
        ):
            raise ReferencePreflightError("Clarified write unit is invalid")
    results: list[UnitTargetPreflight] = []
    allocated_paths: set[str] = set()
    existing_paths = set(repository.list_markdown_paths())
    resolved_targets = dict(_validated_reference_targets or {})
    relationship_targets = dict(_validated_relationship_targets or {})
    atlas_targets = dict(_validated_atlas_bindings or {})
    new_targets = dict(_authorized_new_targets or {})
    if any(
        not isinstance(index, int)
        or isinstance(index, bool)
        or index < 0
        or not isinstance(stable_id, str)
        or not stable_id
        for index, stable_id in resolved_targets.items()
    ) or any(index >= len(action.units) for index in resolved_targets):
        raise ReferencePreflightError("Validated relationship reference targets are invalid")
    if any(
        not isinstance(index, int)
        or isinstance(index, bool)
        or not 0 <= index < len(action.units)
        or not isinstance(stable_id, str)
        or not stable_id
        for index, stable_id in relationship_targets.items()
    ) or set(relationship_targets).intersection(resolved_targets):
        raise ReferencePreflightError("Validated relationship write targets are invalid")
    if any(
        not isinstance(index, int)
        or isinstance(index, bool)
        or not 0 <= index < len(action.units)
        or not isinstance(stable_id, str)
        or not stable_id.strip()
        for index, stable_id in atlas_targets.items()
    ) or set(atlas_targets).intersection(resolved_targets) or set(atlas_targets).intersection(relationship_targets):
        raise ReferencePreflightError("Atlas bindings are invalid")
    if (any(not isinstance(index, int) or isinstance(index, bool)
            or not 0 <= index < len(action.units)
            or not isinstance(value, tuple) or len(value) != 2
            or not all(isinstance(part, str) and part.strip() for part in value)
            for index, value in new_targets.items())
            or set(new_targets).intersection(atlas_targets)
            or set(new_targets).intersection(resolved_targets)
            or set(new_targets).intersection(relationship_targets)):
        raise ReferencePreflightError("Authorized CREATE bindings are invalid")
    for unit_index, unit in enumerate(action.units):
        if unit.cardinality == "all_matching":
            raise ReferencePreflightError(
                "all_matching units cannot use single-identity reference preflight"
            )
        if unit_index in atlas_targets:
            results.append(
                _preflight_atlas_bound_target(
                    unit_index,
                    unit,
                    atlas_targets[unit_index],
                    repository=repository,
                    schema=schema,
                    authenticated_actor=authenticated_actor,
                    self_binding_repository=self_binding_repository,
                )
            )
            continue
        if unit_index in new_targets:
            name, note_type = new_targets[unit_index]
            if (unit.target.type != note_type or unit.target.entity != name
                    or unit.target.self_target is not None
                    or unit.intent not in {"record", "amend"}
                    or unit.reference_lookup_only):
                raise ReferencePreflightError("Gaia CREATE binding does not match its write unit")
            definition = next((row for row in schema.get("types", ())
                               if isinstance(row, dict) and row.get("id") == note_type), None)
            if not isinstance(definition, dict) or definition.get("managed_by") is not None:
                raise ReferencePreflightError("Gaia CREATE requires a declared ordinary type")
            # Collision detection must include a same-name identity of any type: Gaia's
            # CREATE authorization cannot override an identity that appeared after Atlas.
            exact = resolve_exact_entity(repository, schema, name)
            if exact.outcome is not ExactResolutionOutcome.NO_EXACT_MATCH:
                raise ReferencePreflightError("Identity state changed after Gaia CREATE authorization")
            decision = WriteTargetDecision(WriteTargetOutcome.CREATE)
            results.append(_materialize_decision(
                unit_index, unit, decision, repository=repository, schema=schema,
                existing_paths=existing_paths, allocated_paths=allocated_paths,
                id_allocator=id_allocator,
            ))
            continue
        if unit_index in resolved_targets:
            if not is_reference_only_unit(unit):
                raise ReferencePreflightError(
                    "Validated relationship target must be a structurally reference-only unit"
                )
            path, name = _find_existing_identity(repository, schema, resolved_targets[unit_index])
            if unit.target.type is not None:
                try:
                    bound_note = parse_note(repository.read_text(path))
                except (NoteFormatError, NoteValidationError) as error:
                    raise ReferencePreflightError("Validated reference target changed") from error
                if bound_note.metadata.get("type") != unit.target.type:
                    raise ReferencePreflightError("Validated reference type changed")
            results.append(
                UnitTargetPreflight(
                    unit_index,
                    WriteTargetOutcome.UPDATE,
                    resolved_targets[unit_index],
                    name,
                    path,
                    reference_only=True,
                )
            )
            continue
        if unit_index in relationship_targets:
            if unit.target.relational_reference is None or is_reference_only_unit(unit):
                raise ReferencePreflightError("Relationship write target is invalid")
            path, name = _find_existing_identity(
                repository, schema, relationship_targets[unit_index]
            )
            results.append(
                UnitTargetPreflight(
                    unit_index,
                    WriteTargetOutcome.UPDATE,
                    relationship_targets[unit_index],
                    name,
                    path,
                )
            )
            continue
        target_kwargs = {
            "repository": repository,
            "schema": schema,
            "semantic_index": semantic_index,
            "embedder": embedder,
            "contextual_reasoner": contextual_reasoner,
            "semantic_limit": semantic_limit,
            "authenticated_actor": authenticated_actor,
            "self_binding_repository": self_binding_repository,
        }
        decision_function = (
            _decide_reference_only_target if unit.reference_lookup_only else decide_write_target
        )
        if unit.reference_lookup_only:
            target_kwargs["semantic_set_selector"] = semantic_set_selector
        decision = (
            span_recorder.invoke(
                f"preflight.unit[{unit_index}].target", decision_function, unit, **target_kwargs
            )
            if span_recorder is not None
            else decision_function(unit, **target_kwargs)
        )
        if clarification_choice is not None and unit_index == choice_index:
            still_offered = (
                decision.existing_note_id == clarification_choice.stable_id
                if decision.outcome is WriteTargetOutcome.UPDATE
                else decision.outcome is WriteTargetOutcome.NEEDS_CLARIFICATION
                and decision.reason
                in {"ambiguous_existing_target", "ambiguous_existing_reference"}
                and clarification_choice.stable_id in decision.candidate_note_ids
            )
            if not still_offered:
                raise ReferencePreflightError("Clarified identity is no longer valid")
            path, _name = _find_existing_identity(
                repository, schema, clarification_choice.stable_id
            )
            if evidence_digest(repository.read_text(path)) != clarification_choice.evidence_guard:
                raise ReferencePreflightError("Clarified evidence changed")
            decision = WriteTargetDecision(
                WriteTargetOutcome.UPDATE, existing_note_id=clarification_choice.stable_id
            )
        results.append(
            _materialize_decision(
                unit_index,
                unit,
                decision,
                repository=repository,
                schema=schema,
                existing_paths=existing_paths,
                allocated_paths=allocated_paths,
                id_allocator=id_allocator,
            )
        )
    # Independently preallocated creates do not see each other in the vault.
    # Equal names may be separate identities only when each has explicit, different
    # NoteSchema type evidence. Otherwise they may be the same identity or homonyms.
    created_names: dict[str, list[int]] = {}
    for result in results:
        if result.outcome is WriteTargetOutcome.CREATE and result.canonical_name:
            created_names.setdefault(result.canonical_name.strip().casefold(), []).append(
                result.unit_index
            )
    for indexes in created_names.values():
        if len(indexes) > 1:
            ambiguous_indexes: set[int] = set()
            for offset, left_index in enumerate(indexes):
                left = action.units[left_index].target
                for right_index in indexes[offset + 1 :]:
                    right = action.units[right_index].target
                    distinct_explicit_types = (
                        left.type_explicit is True
                        and right.type_explicit is True
                        and left.type is not None
                        and right.type is not None
                        and left.type != right.type
                    )
                    if not distinct_explicit_types:
                        ambiguous_indexes.update((left_index, right_index))
            for index in ambiguous_indexes:
                results[index] = UnitTargetPreflight(
                    index,
                    WriteTargetOutcome.NEEDS_CLARIFICATION,
                    reason="ambiguous_existing_target",
                    reference_only=action.units[index].reference_lookup_only,
                )
    return tuple(results)


def preflight_relational_target_write_action(
    action: WriteAction,
    resolved: ResolvedRelationalReference,
    *,
    target_unit_index: int,
    relationship_projector: RelationshipEvidenceProjector,
    repository: VaultRepository,
    schema: dict[str, Any],
    semantic_index: Any,
    embedder: Any,
    contextual_reasoner: Any,
    semantic_limit: int,
    id_allocator: Callable[[], str] = allocate_stable_id,
    authenticated_actor: AuthenticatedActorContext | None = None,
    self_binding_repository: SelfBindingRepository | None = None,
    span_recorder: SpanRecorder | None = None,
    semantic_set_selector: Any | None = None,
) -> tuple[UnitTargetPreflight, ...]:
    """Re-ground one fact-bearing relational target before admitting its existing ID.

    This relationship-specific entry point is the sole authorization for the private preflight
    target binding. Ordinary target preflight never accepts a raw stable-ID override.
    """
    if (
        not isinstance(resolved, ResolvedRelationalReference)
        or not isinstance(target_unit_index, int)
        or isinstance(target_unit_index, bool)
        or not 0 <= target_unit_index < len(action.units)
        or sum(
            unit.target.relational_reference is not None and not unit.reference_lookup_only
            for unit in action.units
        )
        != 1
    ):
        raise RelationshipWritePreflightError("Singular relationship write shape is invalid")
    unit = action.units[target_unit_index]
    relation = unit.target.relational_reference
    if relation is None or relation.members != "one" or len(resolved.targets) != 1:
        raise RelationshipWritePreflightError("Singular relationship write target is invalid")
    current_guard = current_singular_relational_evidence_guard(
        relationship_projector, resolved.source.id
    )
    if current_guard != resolved.evidence_guard:
        raise RelationshipWritePreflightError("Relationship evidence changed before write")
    projection = relationship_projector.project_targets(
        resolved.evidence_source.id, resolved.fact_locator
    )
    if (
        projection.status is not TargetProjectionStatus.COMPLETE
        or projection.source is None
        or projection.source.source_hash != resolved.evidence_source.source_hash
    ):
        raise RelationshipWritePreflightError("Relationship evidence changed before write")
    if resolved.direction is EvidenceDirection.OUTGOING:
        current_target_ids = tuple(target.id for target in projection.targets)
        valid = resolved.targets[0].id in current_target_ids
    elif resolved.direction is EvidenceDirection.INCOMING:
        valid = projection.source.id == resolved.targets[0].id and any(
            target.id == resolved.source.id for target in projection.targets
        )
    else:
        valid = False
    if not valid:
        raise RelationshipWritePreflightError("Relationship evidence changed before write")
    return _preflight_write_action(
        action,
        repository=repository,
        schema=schema,
        semantic_index=semantic_index,
        embedder=embedder,
        contextual_reasoner=contextual_reasoner,
        semantic_limit=semantic_limit,
        id_allocator=id_allocator,
        authenticated_actor=authenticated_actor,
        self_binding_repository=self_binding_repository,
        span_recorder=span_recorder,
        semantic_set_selector=semantic_set_selector,
        _validated_relationship_targets={target_unit_index: resolved.targets[0].id},
    )


def prepare_relationship_shared_fact_action(
    unit: KnowledgeUnit, resolved: ResolvedRelationalReference
) -> tuple[WriteAction, RelationshipWriteBinding]:
    """Expand one complete-set assertion into Slice 2's source and no-write member units.

    The planner supplies neither member identities nor a physical write target. Core derives both
    from the re-groundable source fact and retains the user's fact as one canonical occurrence.
    """
    relation = unit.target.relational_reference
    if (
        relation is None
        or relation.members != "complete_set"
        or unit.intent != "record"
        or unit.cardinality != "one"
        or unit.properties
        or unit.tag_changes
        or unit.references
        or unit.destination_type is not None
        or len(unit.facts) != 1
        or not resolved.targets
        or resolved.direction is not EvidenceDirection.OUTGOING
    ):
        raise RelationshipWritePreflightError("Shared relationship fact shape is unsupported")
    references = tuple(
        KnowledgeReference(index + 1, "member", target.name)
        for index, target in enumerate(resolved.targets)
    )
    markers = ", ".join(f"{{{{ref:{index}}}}}" for index in range(len(references)))
    source = KnowledgeUnit(
        SelectionCriteria(
            resolved.source.name, resolved.source.name, resolved.source.type, (), None
        ),
        "record",
        (),
        (),
        (f"{unit.facts[0]} ({markers})",),
        references,
    )
    members = tuple(
        KnowledgeUnit(
            SelectionCriteria(target.name, target.name, target.type, (), None),
            "record",
            (),
            (),
            (),
            (),
        )
        for target in resolved.targets
    )
    binding = RelationshipWriteBinding(
        0,
        resolved.source.id,
        resolved.fact_locator,
        tuple(
            ResolvedRelationshipMember(index, target.id)
            for index, target in enumerate(resolved.targets, start=1)
        ),
        resolved.additional_fact_locators,
    )
    return WriteAction((source, *members)), binding


def preflight_relationship_write_action(
    action: WriteAction,
    binding: RelationshipWriteBinding,
    *,
    relationship_projector: RelationshipEvidenceProjector,
    repository: VaultRepository,
    schema: dict[str, Any],
    semantic_index: Any,
    embedder: Any,
    contextual_reasoner: Any,
    semantic_limit: int,
    id_allocator: Callable[[], str] = allocate_stable_id,
    authenticated_actor: AuthenticatedActorContext | None = None,
    self_binding_repository: SelfBindingRepository | None = None,
    span_recorder: SpanRecorder | None = None,
    semantic_set_selector: Any | None = None,
) -> tuple[UnitTargetPreflight, ...]:
    """Re-ground a relationship fact and produce one ordinary preflight table for its write.

    The fact-bearing source still uses normal write-target preflight, then must resolve to the exact
    current evidence source as an UPDATE. Member units receive only current, complete direct targets
    and may never CREATE or carry a mutation payload.
    """
    if not isinstance(action, WriteAction) or not isinstance(binding, RelationshipWriteBinding):
        raise ValueError("Relationship write preflight requires validated action and binding")
    if (
        not isinstance(binding.source_unit_index, int)
        or isinstance(binding.source_unit_index, bool)
        or not 0 <= binding.source_unit_index < len(action.units)
        or not isinstance(binding.evidence_source_id, str)
        or not binding.evidence_source_id
        or not isinstance(binding.fact_locator, str)
        or not binding.fact_locator
    ):
        raise RelationshipWritePreflightError("Relationship write has no natural source unit")
    if not binding.members or not all(
        isinstance(member, ResolvedRelationshipMember) for member in binding.members
    ):
        raise RelationshipWritePreflightError("Relationship member bindings are invalid")
    member_indices = tuple(member.unit_index for member in binding.members)
    member_ids = tuple(member.stable_id for member in binding.members)
    if (
        len(set(member_indices)) != len(member_indices)
        or len(set(member_ids)) != len(member_ids)
        or binding.source_unit_index in member_indices
        or any(
            not isinstance(index, int)
            or isinstance(index, bool)
            or not 0 <= index < len(action.units)
            or not isinstance(stable_id, str)
            or not stable_id
            for index, stable_id in zip(member_indices, member_ids, strict=True)
        )
    ):
        raise RelationshipWritePreflightError("Relationship member bindings are invalid")
    if not isinstance(binding.additional_fact_locators, tuple) or any(
        not isinstance(locator, str) or not locator
        for locator in binding.additional_fact_locators
    ):
        raise RelationshipWritePreflightError("Relationship evidence locators are invalid")
    locators = (binding.fact_locator, *binding.additional_fact_locators)
    if len(set(locators)) != len(locators):
        raise RelationshipWritePreflightError("Relationship evidence locators are invalid")
    projected_ids: list[str] = []
    for locator in locators:
        projection = relationship_projector.project_targets(binding.evidence_source_id, locator)
        if projection.status is not TargetProjectionStatus.COMPLETE or projection.source is None:
            raise RelationshipWritePreflightError(
                "Relationship evidence is stale, unavailable, or incomplete"
            )
        projected_ids.extend(target.id for target in projection.targets)
    projected_ids = list(dict.fromkeys(projected_ids))
    if (
        len(projected_ids) != len(member_ids)
        or len(set(projected_ids)) != len(projected_ids)
        or frozenset(projected_ids) != frozenset(member_ids)
    ):
        raise RelationshipWritePreflightError(
            "Relationship member set does not match current evidence"
        )
    source_unit = action.units[binding.source_unit_index]
    if is_reference_only_unit(source_unit):
        raise RelationshipWritePreflightError("Relationship write source has no mutation payload")
    referenced_member_indexes = tuple(
        reference.target_index for reference in source_unit.references
    )
    if len(referenced_member_indexes) != len(set(referenced_member_indexes)) or set(
        referenced_member_indexes
    ) != set(member_indices):
        raise RelationshipWritePreflightError(
            "Relationship source references do not match member units"
        )
    preflight = _preflight_write_action(
        action,
        repository=repository,
        schema=schema,
        semantic_index=semantic_index,
        embedder=embedder,
        contextual_reasoner=contextual_reasoner,
        semantic_limit=semantic_limit,
        id_allocator=id_allocator,
        authenticated_actor=authenticated_actor,
        self_binding_repository=self_binding_repository,
        span_recorder=span_recorder,
        semantic_set_selector=semantic_set_selector,
        _validated_reference_targets=dict(zip(member_indices, member_ids, strict=True)),
    )
    source = preflight[binding.source_unit_index]
    if source.outcome is not WriteTargetOutcome.UPDATE or source.stable_id != projection.source.id:
        raise RelationshipWritePreflightError(
            "Natural relationship source is not the current evidence note"
        )
    return preflight


def _decide_reference_only_target(
    unit: KnowledgeUnit,
    *,
    repository: VaultRepository,
    schema: dict[str, Any],
    semantic_index: Any,
    embedder: Any,
    contextual_reasoner: Any,
    semantic_limit: int,
    authenticated_actor: AuthenticatedActorContext | None = None,
    self_binding_repository: SelfBindingRepository | None = None,
    semantic_set_selector: Any | None = None,
) -> WriteTargetDecision:
    """Resolve a reference and authorize a typed identity create when safely absent.

    A bounded relationship reference resolves only inside its current canonical member set and never
    falls back to global semantic search. Ordinary references use the same layered target resolver as
    writes: an unambiguous, schema-typed missing identity may be created as an empty note, while
    unknown types, unresolved identities, and ambiguity remain fail-closed.
    """
    if unit.target.relational_reference is not None:
        try:
            resolved = resolve_relational_reference(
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
                refine_singular_with_query=True,
            )
        except RelationalResolutionError as error:
            return WriteTargetDecision(
                WriteTargetOutcome.NEEDS_CLARIFICATION,
                reason=(
                    "ambiguous_existing_reference"
                    if error.candidate_ids
                    else "unresolved_existing_reference"
                ),
                candidate_note_ids=error.candidate_ids,
                clarification=error.clarification,
            )
        if len(resolved.targets) == 1:
            return WriteTargetDecision(
                WriteTargetOutcome.UPDATE, existing_note_id=resolved.targets[0].id
            )
        return WriteTargetDecision(
            WriteTargetOutcome.NEEDS_CLARIFICATION,
            reason="ambiguous_existing_reference",
            candidate_note_ids=tuple(target.id for target in resolved.targets),
        )

    decision = decide_write_target(
        unit,
        repository=repository,
        schema=schema,
        semantic_index=semantic_index,
        embedder=embedder,
        contextual_reasoner=contextual_reasoner,
        semantic_limit=semantic_limit,
        authenticated_actor=authenticated_actor,
        self_binding_repository=self_binding_repository,
    )
    if decision.outcome is WriteTargetOutcome.CREATE and unit.target.entity is None:
        # A semantic description can resolve an existing identity, but it is not a
        # canonical name that authorizes materializing a new auxiliary identity.
        # Keep the distinction in the structured selector rather than guessing from
        # wording or canonical note type.
        return WriteTargetDecision(
            WriteTargetOutcome.NEEDS_CLARIFICATION,
            reason="unresolved_existing_reference",
        )
    if (
        decision.outcome is WriteTargetOutcome.NEEDS_CLARIFICATION
        and decision.reason == "unresolved_existing_target"
    ):
        return WriteTargetDecision(
            WriteTargetOutcome.NEEDS_CLARIFICATION,
            reason="unresolved_existing_reference",
            candidate_note_ids=decision.candidate_note_ids,
            clarification=decision.clarification,
        )
    if (
        decision.outcome is WriteTargetOutcome.NEEDS_CLARIFICATION
        and decision.reason == "ambiguous_existing_target"
    ):
        return WriteTargetDecision(
            WriteTargetOutcome.NEEDS_CLARIFICATION,
            reason="ambiguous_existing_reference",
            candidate_note_ids=decision.candidate_note_ids,
            clarification=decision.clarification,
        )
    return decision


def is_reference_only_unit(unit: KnowledgeUnit) -> bool:
    """Return whether a unit is a factless internal semantic-reference helper."""
    return (
        unit.intent == "record"
        and unit.cardinality == "one"
        and not unit.properties
        and not unit.tag_changes
        and not unit.facts
        and not unit.references
        and unit.destination_type is None
        and unit.target.link_scope is None
        and unit.target.self_target is None
    )


def _materialize_decision(
    unit_index: int,
    unit: KnowledgeUnit,
    decision: WriteTargetDecision,
    *,
    repository: VaultRepository,
    schema: dict[str, Any],
    existing_paths: set[str],
    allocated_paths: set[str],
    id_allocator: Callable[[], str],
) -> UnitTargetPreflight:
    """Enrich one target decision with authoritative existing or preallocated identity data."""
    if decision.outcome is WriteTargetOutcome.NEEDS_CLARIFICATION:
        return UnitTargetPreflight(
            unit_index,
            decision.outcome,
            candidate_note_ids=decision.candidate_note_ids,
            reason=decision.reason,
            reference_only=unit.reference_lookup_only,
            clarification=decision.clarification,
        )
    if decision.outcome is WriteTargetOutcome.UPDATE:
        assert decision.existing_note_id is not None
        path, name = _find_existing_identity(repository, schema, decision.existing_note_id)
        return UnitTargetPreflight(
            unit_index,
            decision.outcome,
            decision.existing_note_id,
            name,
            path,
            reference_only=unit.reference_lookup_only,
        )
    name = unit.target.entity or unit.target.query
    if not isinstance(name, str) or not name.strip():
        raise ReferencePreflightError("CREATE target has no canonical human-readable name")
    managed_definition = next(
        (
            item
            for item in schema.get("types", ())
            if isinstance(item, dict) and item.get("id") == unit.target.type
        ),
        None,
    )
    if managed_definition is not None and managed_definition.get("managed_by") == "calendar":
        try:
            day_date = normalize_iso_date(unit.target.query)
            day = CalendarDayRepository(repository, schema).resolve(day_date)
        except (CalendarDayCollisionError, TypeError, ValueError) as error:
            raise ReferencePreflightError("Calendar Day target is invalid") from error
        if day.materialized:
            raise ReferencePreflightError("Calendar Day appeared after target resolution")
        stable_id = calendar_day_id(day_date)
        path = calendar_day_path(day_date)
        if path in existing_paths or path in allocated_paths:
            raise ReferencePreflightError("Calendar Day path is already occupied")
        allocated_paths.add(path)
        return UnitTargetPreflight(unit_index, decision.outcome, stable_id, day_date, path)
    stable_id = id_allocator()
    if (
        not isinstance(stable_id, str)
        or not stable_id.strip()
        or "/" in stable_id
        or "\\" in stable_id
    ):
        raise ReferencePreflightError("CREATE allocator returned an unsafe stable ID")
    path = f"{_safe_creation_name(name)} - {stable_id}.md"
    if path in existing_paths or path in allocated_paths:
        raise ReferencePreflightError(f"CREATE path already exists: {path}")
    allocated_paths.add(path)
    return UnitTargetPreflight(
        unit_index,
        decision.outcome,
        stable_id,
        name,
        path,
        reference_only=unit.reference_lookup_only,
    )


def _find_existing_identity(
    repository: VaultRepository, schema: dict[str, Any], stable_id: str
) -> tuple[str, str]:
    """Find and validate the authoritative path and canonical name for an existing ID."""
    matches: list[tuple[str, str]] = []
    for path in repository.list_markdown_paths():
        try:
            note = parse_note(repository.read_text(path))
            validate_note(note, schema)
        except (NoteFormatError, NoteValidationError) as error:
            raise ReferencePreflightError(f"Cannot inspect existing note: {path}") from error
        if note.metadata.get("id") == stable_id:
            name = note.metadata.get("name")
            if not isinstance(name, str) or not name.strip():
                raise ReferencePreflightError(f"Existing note has no canonical name: {path}")
            matches.append((path, name))
    if not matches:
        raise ReferencePreflightError(f"Resolved note ID is no longer present: {stable_id}")
    if len(matches) > 1:
        raise ReferencePreflightError(f"Stable note ID is duplicated: {stable_id}")
    return matches[0]


def current_identity_guard(
    repository: VaultRepository, schema: dict[str, Any], stable_id: str
) -> str:
    """Hash one uniquely grounded canonical Note for a bounded clarification choice."""
    path, _name = _find_existing_identity(repository, schema, stable_id)
    return evidence_digest(repository.read_text(path))


def _safe_creation_name(name: str) -> str:
    """Return a portable creation-time filename label without changing canonical metadata name."""
    value = name.strip()
    if not value:
        raise ReferencePreflightError("Canonical name cannot safely form a Markdown filename")
    # These characters are invalid on Windows and/or parsed as structural Obsidian wikilink syntax.
    value = re.sub(r'[<>:"/\\|?*#^\[\]%]', "_", value)
    value = value.rstrip(" .")
    if not value or any(ord(character) < 32 or ord(character) == 127 for character in value):
        raise ReferencePreflightError("Canonical name contains unsafe control characters")
    reserved = {
        "CON",
        "PRN",
        "AUX",
        "NUL",
        *(f"COM{index}" for index in range(0, 10)),
        *(f"LPT{index}" for index in range(0, 10)),
    }
    device_stem, separator, extension = value.partition(".")
    if device_stem.upper() in reserved:
        value = f"{device_stem}_{separator}{extension}" if separator else f"{device_stem}_"
    return value
