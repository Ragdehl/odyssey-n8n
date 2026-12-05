"""Offline adapter from semantic references to Odyssey's existing identity resolver.

The caller identifies references that actually denote canonical identities. Queries,
scalar values, and other non-identity mentions remain untouched without a forced lookup.
This module never creates identities, chooses note types, writes, or persists data.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from odyssey_core.identity_boundary import AuthenticatedActorContext, SelfBindingRepository
from odyssey_core.resolution import (
    ExistingEntityResolution,
    resolve_existing_entity,
)


@dataclass(frozen=True, slots=True)
class ReferenceBinding:
    """One traceable outcome; raw V4 and semantic text remain unchanged."""

    index: int
    mention: str
    description: str
    mode: str
    outcome: str
    canonical_id: str | None = None
    canonical_type: str | None = None
    canonical_evidence: str | None = None
    candidate_ids: tuple[str, ...] = ()
    resolution_source: str | None = None
    raw_reference: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class ResolutionPreparation:
    """Immutable resolution trace alongside the untouched V4 proposal."""

    original: str
    raw_v4: Mapping[str, Any]
    proposition: str
    bindings: tuple[ReferenceBinding, ...]
    self_note_id: str | None
    write_authorized: bool = False


def prepare_reference_resolution(
    original: str,
    raw_v4: Mapping[str, Any],
    *,
    identity_reference_indexes: frozenset[int],
    query_reference_indexes: frozenset[int] = frozenset(),
    value_reference_indexes: frozenset[int] = frozenset(),
    repository: Any,
    schema: dict[str, Any],
    semantic_index: Any,
    embedder: Any,
    contextual_reasoner: Any,
    semantic_limit: int,
    shortlist_limit: int | None = None,
    reference_contexts: Mapping[int, str] | None = None,
    actor: AuthenticatedActorContext | None = None,
    self_binding_repository: SelfBindingRepository | None = None,
    include_managed: bool = False,
) -> ResolutionPreparation:
    """Resolve only caller-designated identities through the shared resolver.

    ``mention`` feeds exact/semantic retrieval. The natural V4 description is the contextual
    evidence for the approved C variant; it is not a mandatory filter. SELF is available
    only when V4 explicitly declares a claim and trusted actor/binding dependencies are injected.
    An absent result never implies CREATE.
    """
    proposition = raw_v4.get("proposition")
    references = raw_v4.get("references")
    modes = (identity_reference_indexes, query_reference_indexes, value_reference_indexes)
    flattened = [index for group in modes for index in group]
    if any(
        not isinstance(index, int) or index < 0 or index >= len(references) for index in flattened
    ):
        raise ValueError("reference mode index is outside V4 references")
    if len(flattened) != len(set(flattened)):
        raise ValueError("each reference can have only one caller-supplied mode")

    self_note_id: str | None = None
    if any(isinstance(item, Mapping) and item.get("self_claim") is not None for item in references):
        if actor is None or self_binding_repository is None:
            raise ValueError("declared SELF requires authenticated actor and existing binding")
        self_note_id = self_binding_repository.resolve(actor.stable_user_id).person_note_id

    bindings: list[ReferenceBinding] = []
    for index, item in enumerate(references):
        mention = item.get("mention")
        description = item.get("description")
        mode = (
            "identity"
            if index in identity_reference_indexes
            else "query"
            if index in query_reference_indexes
            else "value"
            if index in value_reference_indexes
            else "preserved"
        )
        if item.get("self_claim") is not None:
            assert self_note_id is not None
            bindings.append(
                ReferenceBinding(
                    index,
                    mention,
                    description,
                    "self",
                    "RESOLVED",
                    self_note_id,
                    "person",
                    None,
                    (self_note_id,),
                    "authenticated_self_binding",
                    dict(item),
                )
            )
            continue
        if mode != "identity":
            outcome = (
                "QUERY_PRESERVED"
                if mode == "query"
                else "VALUE_PRESERVED"
                if mode == "value"
                else "REFERENCE_PRESERVED"
            )
            bindings.append(
                ReferenceBinding(
                    index, mention, description, mode, outcome, raw_reference=dict(item)
                )
            )
            continue

        context = (reference_contexts or {}).get(index, description)
        result: ExistingEntityResolution = resolve_existing_entity(
            mention,
            context,
            repository=repository,
            schema=schema,
            semantic_index=semantic_index,
            embedder=embedder,
            contextual_reasoner=contextual_reasoner,
            semantic_limit=semantic_limit,
            shortlist_limit=shortlist_limit,
            expand_relationship_context=True,
            # SELF is bound only for the reference that explicitly carries a claim above;
            # do not add authenticated SELF as a candidate for unrelated mentions.
            self_note_id=None,
            include_managed=include_managed,
        )
        bindings.append(
            ReferenceBinding(
                index,
                mention,
                description,
                mode,
                result.outcome.value,
                result.id,
                None,
                None,
                result.candidate_ids,
                result.source.value,
                dict(item),
            )
        )

    return ResolutionPreparation(original, raw_v4, proposition, tuple(bindings), self_note_id)
