"""A small, provider-free adapter around an injected interpretation and resolver.

This module deliberately does not resolve identities, infer SELF, validate note types,
or write notes. Its only safety decisions are structural reference integrity and whether
the injected resolver returned an unambiguous existing identity for every reference.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any


class ContractError(ValueError):
    """The injected semantic proposal is incomplete or internally inconsistent."""


@dataclass(frozen=True, slots=True)
class ReferenceDecision:
    reference_index: int
    description: str
    outcome: str
    canonical_id: str | None
    candidate_ids: tuple[str, ...]
    resolver_context: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class Evaluation:
    status: str
    intent: str
    proposition: str
    occurred_at: Any
    owner: Any
    references: tuple[ReferenceDecision, ...]
    self_claims: tuple[tuple[int, str | None], ...]
    write_authorized: bool
    blocks_write: bool
    reason: str | None = None


Resolver = Callable[[str, Mapping[str, Any]], Mapping[str, Any]]
SelfVerifier = Callable[[str, Any], str | None]


def evaluate_interpretation(
    proposal: Mapping[str, Any],
    *,
    resolver: Resolver,
    actor: Any,
    verify_self: SelfVerifier,
) -> Evaluation:
    """Resolve declared references through an injected existing resolver boundary.

    ``proposition`` is retained verbatim. Canonical IDs are recorded alongside it; this
    harness never performs lossy string substitution or derives a relationship from text.
    A reference may carry an optional ``self_claim``. Only that declared claim is handed
    to ``verify_self`` with the authenticated actor supplied by the caller.
    """
    if not isinstance(proposal, Mapping):
        raise ContractError("proposal must be an object")
    intent = proposal.get("intent")
    proposition = proposal.get("proposition")
    refs = proposal.get("references")
    if not isinstance(intent, str) or not intent.strip():
        raise ContractError("intent must be a non-empty string")
    if not isinstance(proposition, str) or not proposition.strip():
        raise ContractError("proposition must be a non-empty string")
    if not isinstance(refs, list):
        raise ContractError("references must be an array")

    # A marker may be any non-empty string/object key, so the harness places no
    # linguistic or type-specific constraints on its meaning.
    decisions: list[ReferenceDecision] = []
    self_claims: list[tuple[int, str | None]] = []
    seen_markers: set[str] = set()
    for index, reference in enumerate(refs):
        if not isinstance(reference, Mapping):
            raise ContractError("each reference must be an object")
        marker = reference.get("mention")
        description = reference.get("description")
        if not isinstance(marker, str) or not marker:
            raise ContractError("each reference needs a non-empty mention marker")
        if marker in seen_markers:
            raise ContractError("reference mention markers must be unique")
        seen_markers.add(marker)
        if not isinstance(description, str) or not description.strip():
            raise ContractError("each reference needs a semantic description")

        # Forward optional metadata without interpreting it. Unknown schema types remain
        # evidence for the real schema-aware resolver; they never authorize a write here.
        resolver_context = {
            "intent": intent,
            "proposition": proposition,
            "occurred_at": proposal.get("occurred_at"),
            "owner": proposal.get("owner"),
            "reference": dict(reference),
            "other_references": tuple(dict(item) for j, item in enumerate(refs) if j != index),
        }
        result = resolver(description, resolver_context)
        if not isinstance(result, Mapping):
            raise ContractError("resolver must return an object")
        outcome = result.get("outcome")
        canonical_id = result.get("id")
        candidate_ids = result.get("candidate_ids", ())
        if not isinstance(candidate_ids, (list, tuple)) or not all(
            isinstance(item, str) and item for item in candidate_ids
        ):
            raise ContractError("resolver candidate_ids must be string identifiers")
        if outcome == "RESOLVED":
            if not isinstance(canonical_id, str) or not canonical_id:
                # In particular, an absent identity cannot be reported as resolved.
                outcome = "UNRESOLVED"
                canonical_id = None
            elif candidate_ids and canonical_id not in candidate_ids:
                raise ContractError("resolved ID must belong to resolver candidate set")
        elif outcome == "AMBIGUOUS":
            canonical_id = None
        elif outcome in {"UNRESOLVED", "ERROR"}:
            canonical_id = None
        else:
            raise ContractError("resolver returned an unknown outcome")
        decision = ReferenceDecision(
            index, description, outcome, canonical_id, tuple(candidate_ids), resolver_context
        )
        decisions.append(decision)

        if reference.get("self_claim") is not None:
            verified_id = verify_self(reference["self_claim"], actor)
            self_claims.append((index, verified_id))

    if any(item.outcome == "AMBIGUOUS" for item in decisions):
        status, reason = "CLARIFY", "ambiguous reference"
    elif any(item.outcome != "RESOLVED" for item in decisions):
        status, reason = "ABSTAIN", "one or more references are unresolved"
    elif any(
        claim_id is None or claim_id != decisions[index].canonical_id
        for index, claim_id in self_claims
    ):
        status, reason = "ABSTAIN", "declared SELF claim was not verified for actor"
    else:
        status, reason = "RESOLVER_REPORTED_MATCHES", "semantic consistency and Core checks remain pending"

    return Evaluation(
        status=status,
        intent=intent,
        proposition=proposal["proposition"],
        occurred_at=proposal.get("occurred_at"),
        owner=proposal.get("owner"),
        references=tuple(decisions),
        self_claims=tuple(self_claims),
        # This harness has no authority to authorize or perform a product write.
        write_authorized=False,
        blocks_write=True,
        reason=reason,
    )
