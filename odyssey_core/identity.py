"""Deterministic exact entity lookup over validated Odyssey notes."""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from enum import Enum
from typing import Any, cast

from odyssey_core.notes import NoteFormatError, NoteValidationError, parse_note, validate_note
from odyssey_core.schema_types import canonical_type_definitions, ordinary_type_ids
from odyssey_core.storage import VaultRepository


class ExactEntityLookupError(RuntimeError):
    """Indicate that a vault note could not safely participate in entity lookup."""


class MatchKind(Enum):
    """Describe the deterministic identity signal that matched a candidate."""

    PRIMARY_NAME = "primary_name"
    ALIAS = "alias"


class ExactResolutionOutcome(Enum):
    """Describe the outcome of exact deterministic identity resolution."""

    EXACT_MATCH = "exact_match"
    NO_EXACT_MATCH = "no_exact_match"
    AMBIGUOUS_EXACT_MATCH = "ambiguous_exact_match"


@dataclass(frozen=True, slots=True)
class ExactEntityCandidate:
    """Expose the useful identity evidence for one matching validated note.

    Attributes:
        path: Vault-relative POSIX path of the note.
        id: Stable logical note identifier from canonical metadata.
        type: Canonical note type from validated metadata.
        primary_name: Canonical human-readable name from note metadata. The historical field name is
            retained in this evidence type for API compatibility.
        match_kind: Whether the query matched the primary name or an alias.
        matched_value: Exact stored primary name or alias that matched after normalization.
    """

    path: str
    id: str
    type: str
    primary_name: str
    match_kind: MatchKind
    matched_value: str


@dataclass(frozen=True, slots=True)
class ExactEntityResolution:
    """Represent an exact deterministic resolution outcome and its evidence.

    Attributes:
        outcome: Unique, absent, or ambiguous exact-match outcome.
        query: Trimmed entity reference evaluated by the resolver.
        type: Optional canonical type constraint applied to the lookup.
        candidates: Deterministically ordered exact identity candidates.
    """

    outcome: ExactResolutionOutcome
    query: str
    type: str | None
    candidates: tuple[ExactEntityCandidate, ...]

    @property
    def candidate(self) -> ExactEntityCandidate | None:
        """Return the unique exact candidate, or ``None`` for other outcomes."""
        if self.outcome is ExactResolutionOutcome.EXACT_MATCH:
            return self.candidates[0]
        return None


def _normalize_reference(value: str) -> str:
    """Normalize one identity value for exact Unicode-aware comparison.

    Args:
        value: Query, canonical name, or alias to normalize.

    Returns:
        Surrounding-whitespace-trimmed and case-folded text.

    Raises:
        ValueError: If the value is not text.
    """
    if not isinstance(value, str):
        raise ValueError("Entity reference must be text")
    # NFC joins canonically equivalent Unicode sequences without erasing accents,
    # punctuation, or other identity-bearing text.
    return " ".join(unicodedata.normalize("NFC", value).casefold().split())


def _canonical_types(schema: dict[str, Any], *, include_managed: bool = False) -> set[str]:
    """Return note types available to the requested lookup scope."""
    try:
        type_ids = ({row["id"] for row in canonical_type_definitions(schema)}
                    if include_managed else set(ordinary_type_ids(schema)))
    except ValueError:
        raise ValueError("Supplied schema is not a usable canonical schema") from None
    if not type_ids:
        raise ValueError("Supplied schema is not a usable canonical schema")
    return type_ids


def find_exact_entity_candidates(
    repository: VaultRepository,
    schema: dict[str, Any],
    query: str,
    *,
    type: str | None = None,
    include_deleted: bool = False,
    include_managed: bool = False,
) -> tuple[ExactEntityCandidate, ...]:
    """Find deterministic exact-name and exact-alias candidates in a Markdown vault.

    Every listed note is read, parsed, and validated before a result is returned. This
    fail-closed policy prevents a malformed existing note from being silently ignored and
    producing an unsafe ``NO_EXACT_MATCH`` decision in duplicate-prevention workflows.

    Args:
        repository: Raw filesystem boundary used to list and read Markdown text.
        schema: Parsed canonical schema used to validate every parsed note.
        query: Already-extracted entity name, such as ``"Carrefour"``.
        type: Optional canonical note type, such as ``"store"``.
        include_deleted: Whether retired notes participate. Ordinary resolution keeps this false.

    Returns:
        Deterministically ordered exact identity candidates. The tuple is empty when no
        primary name or alias matches. Partial and semantic matches are deliberately absent.

    Raises:
        ValueError: If the query is empty or the type/schema is not canonical.
        ExactEntityLookupError: If a Markdown note cannot be parsed or validated safely.
        VaultRepository exceptions: If listing or raw note access fails.

    Example:
        ``find_exact_entity_candidates(repository, schema, " carrefour ", type="store")`` can
        return a filename match for ``stores/Carrefour.md`` or an alias match on another store.
    """
    normalized_query = _normalize_reference(query)
    if not normalized_query:
        raise ValueError("Entity reference must not be empty")
    canonical_types = _canonical_types(schema, include_managed=include_managed)
    if type is not None and (not isinstance(type, str) or type not in canonical_types):
        raise ValueError(f"Unknown canonical note type: {type!r}")

    candidates: list[ExactEntityCandidate] = []
    for path in repository.list_markdown_paths():
        try:
            note = parse_note(repository.read_text(path))
            validate_note(note, schema)
        except (NoteFormatError, NoteValidationError) as error:
            raise ExactEntityLookupError(f"Cannot safely inspect invalid note: {path}") from error

        note_type = cast(str, note.metadata["type"])
        if note_type not in canonical_types:
            continue
        if note.metadata.get("deleted") is True and not include_deleted:
            continue
        if type is not None and note_type != type:
            continue

        primary_name = cast(str, note.metadata["name"])
        match_kind: MatchKind | None = None
        matched_value = primary_name
        if _normalize_reference(primary_name) == normalized_query:
            match_kind = MatchKind.PRIMARY_NAME
        else:
            aliases = cast(list[str], note.metadata.get("aliases", []))
            for alias in aliases:
                # Canonical validation guarantees that aliases are strings.
                if _normalize_reference(alias) == normalized_query:
                    match_kind = MatchKind.ALIAS
                    matched_value = alias
                    break

        if match_kind is not None:
            candidates.append(
                ExactEntityCandidate(
                    path=path,
                    id=cast(str, note.metadata["id"]),
                    type=note_type,
                    primary_name=primary_name,
                    match_kind=match_kind,
                    matched_value=matched_value,
                )
            )

    candidates.sort(
        key=lambda candidate: (
            0 if candidate.match_kind is MatchKind.PRIMARY_NAME else 1,
            candidate.primary_name.casefold(),
            candidate.path,
            candidate.id,
        )
    )
    return tuple(candidates)


def resolve_exact_entity(
    repository: VaultRepository,
    schema: dict[str, Any],
    query: str,
    *,
    type: str | None = None,
    include_managed: bool = False,
) -> ExactEntityResolution:
    """Resolve an already-extracted entity reference using exact identity evidence.

    Args:
        repository: Raw filesystem boundary for the Markdown vault.
        schema: Parsed canonical schema used by deterministic candidate discovery.
        query: Entity name extracted by a higher-level caller, not a full user request.
        type: Optional canonical type constraint used to avoid cross-type collisions.

    Returns:
        ``EXACT_MATCH`` for one exact candidate, ``NO_EXACT_MATCH`` for none, or
        ``AMBIGUOUS_EXACT_MATCH`` for several. All exact candidates remain available as evidence.
        ``NO_EXACT_MATCH`` does not establish that the entity is absent from Odyssey.

    Raises:
        ValueError: If the query, type, or schema is invalid.
        ExactEntityLookupError: If an existing note cannot safely participate in lookup.
        VaultRepository exceptions: If listing or raw note access fails.
    """
    normalized_query = query.strip() if isinstance(query, str) else query
    candidates = find_exact_entity_candidates(
        repository, schema, query, type=type, include_managed=include_managed
    )
    if not candidates:
        outcome = ExactResolutionOutcome.NO_EXACT_MATCH
    elif len(candidates) == 1:
        outcome = ExactResolutionOutcome.EXACT_MATCH
    else:
        outcome = ExactResolutionOutcome.AMBIGUOUS_EXACT_MATCH
    return ExactEntityResolution(
        outcome=outcome,
        query=normalized_query,
        type=type,
        candidates=candidates,
    )


def find_deleted_exact_entity_candidates(
    repository: VaultRepository, schema: dict[str, Any], query: str, *, type: str | None = None
) -> tuple[ExactEntityCandidate, ...]:
    """Find only deleted notes with exact canonical-name or alias evidence.

    This narrow safety lookup shares ordinary exact normalization but never consults embeddings or
    a contextual provider.
    """
    candidates = find_exact_entity_candidates(
        repository, schema, query, type=type, include_deleted=True
    )
    deleted: list[ExactEntityCandidate] = []
    for candidate in candidates:
        note = parse_note(repository.read_text(candidate.path))
        validate_note(note, schema)
        if note.metadata.get("deleted") is True:
            deleted.append(candidate)
    return tuple(deleted)
