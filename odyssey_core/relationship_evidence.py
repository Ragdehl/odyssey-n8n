"""Project bounded relationship evidence from current canonical Markdown."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
from types import MappingProxyType
from typing import Any

from odyssey_core.atomic_facts import AtomicFactError, parse_atomic_facts
from odyssey_core.notes import Note, NoteFormatError, NoteValidationError, parse_note, validate_note
from odyssey_core.storage import NoteUnavailableError, VaultRepository

_TECHNICAL_METADATA = frozenset(
    {
        "id",
        "name",
        "type",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
        "revision",
        "schema_version",
        "deleted",
        "aliases",
        "tags",
    }
)


class RelationshipEvidenceError(RuntimeError):
    """Indicate canonical evidence that cannot safely participate in resolution."""

    def __init__(
        self, message: str, *, source_path: str | None = None, duplicate_id: str | None = None
    ) -> None:
        super().__init__(message)
        self.source_path = source_path
        self.duplicate_id = duplicate_id


class EvidenceDirection(Enum):
    """Describe the entity-relative direction of one canonical fact snippet."""

    DIRECT = "direct"
    INCOMING = "incoming"
    OUTGOING = "outgoing"


class TargetProjectionStatus(Enum):
    """Describe whether one selected fact establishes a complete active target set."""

    COMPLETE = "complete"
    INACTIVE_TARGETS = "inactive_targets"
    INCOMPLETE = "incomplete"
    SOURCE_UNAVAILABLE = "source_unavailable"
    FACT_UNAVAILABLE = "fact_unavailable"


@dataclass(frozen=True, slots=True)
class CanonicalIdentity:
    """Expose one current validated stable identity and canonical source provenance."""

    id: str
    path: str
    name: str
    type: str
    source_hash: str


@dataclass(frozen=True, slots=True)
class CanonicalFact:
    """Represent one bounded visible canonical fact block and its re-grounding data."""

    source: CanonicalIdentity
    locator: str
    text: str


@dataclass(frozen=True, slots=True)
class RelationshipEvidence:
    """Bind one current fact occurrence to its entity-relative evidence direction.

    Incoming and outgoing evidence carries the resolved literal linked target. Direct evidence is
    source-local, so its target is absent rather than invented as a self-link.
    """

    fact: CanonicalFact
    direction: EvidenceDirection
    target: CanonicalIdentity | None


@dataclass(frozen=True, slots=True)
class TargetProjection:
    """Return either every grounded direct target of one source fact or no target set."""

    status: TargetProjectionStatus
    source: CanonicalIdentity | None
    fact: CanonicalFact | None
    targets: tuple[CanonicalIdentity, ...]
    evidence: tuple[RelationshipEvidence, ...]

    @property
    def complete(self) -> bool:
        """Report whether the selected canonical fact established its entire target set."""
        return self.status is TargetProjectionStatus.COMPLETE

    @property
    def unique_target(self) -> CanonicalIdentity | None:
        """Return the sole grounded target only when the selected fact is complete and singular."""
        return self.targets[0] if self.complete and len(self.targets) == 1 else None


@dataclass(frozen=True, slots=True)
class EntityEvidenceCandidateProjection:
    """Expose all valid one-hop candidates in the supplied current canonical scope."""

    entity: CanonicalIdentity
    properties: Mapping[str, Any]
    direct: tuple[RelationshipEvidence, ...]
    incoming: tuple[RelationshipEvidence, ...]
    outgoing: tuple[RelationshipEvidence, ...]


@dataclass(frozen=True, slots=True)
class RelationshipRetrievalSnippet:
    """Bind ranking text and bounded provenance text to canonical source evidence."""

    evidence: RelationshipEvidence
    retrieval_text: str
    text: str


def project_relationship_retrieval_evidence(
    projection: EntityEvidenceCandidateProjection,
    *,
    directions: Sequence[EvidenceDirection] = (EvidenceDirection.INCOMING,),
    max_facts: int = 32,
    max_characters: int = 12_000,
    authenticated_self_id: str | None = None,
) -> tuple[RelationshipRetrievalSnippet, ...]:
    """Project bounded one-hop canonical relationship facts with source provenance.

    The rendered snippets are disposable ranking evidence. They do not move ownership of a fact
    from its source note, and the source, locator, and direction remain explicit for consumers.
    """
    if (
        not isinstance(max_facts, int)
        or isinstance(max_facts, bool)
        or max_facts < 1
        or not isinstance(max_characters, int)
        or isinstance(max_characters, bool)
        or max_characters < 1
    ):
        raise ValueError("Relationship retrieval evidence bounds must be positive integers")
    if not all(isinstance(direction, EvidenceDirection) for direction in directions):
        raise ValueError("Relationship evidence directions must be canonical")
    evidence = tuple(
        item
        for direction in dict.fromkeys(directions)
        for item in (
            projection.incoming
            if direction is EvidenceDirection.INCOMING
            else projection.outgoing
            if direction is EvidenceDirection.OUTGOING
            else projection.direct
        )
    )
    rendered: list[RelationshipRetrievalSnippet] = []
    total_characters = 0
    for item in evidence:
        source = item.fact.source
        source_label = (
            "authenticated self"
            if authenticated_self_id is not None and source.id == authenticated_self_id
            else f"{source.name} ({source.type})"
        )
        retrieval_text = f"[{item.direction.value}; source={source_label}] {item.fact.text}"
        snippet = (
            f"[{item.direction.value}; source={source_label}; path={source.path}; "
            f"locator={item.fact.locator}] {item.fact.text}"
        )
        serialized_size = len(snippet) + (1 if rendered else 0)
        if len(rendered) >= max_facts or total_characters + serialized_size > max_characters:
            break
        rendered.append(RelationshipRetrievalSnippet(item, retrieval_text, snippet))
        total_characters += serialized_size
    return tuple(rendered)


def project_incoming_retrieval_evidence(
    projection: EntityEvidenceCandidateProjection,
    *,
    max_facts: int = 32,
    max_characters: int = 12_000,
) -> tuple[RelationshipRetrievalSnippet, ...]:
    """Project bounded incoming facts for candidate ranking before the Top-K cutoff."""
    return project_relationship_retrieval_evidence(
        projection,
        directions=(EvidenceDirection.INCOMING,),
        max_facts=max_facts,
        max_characters=max_characters,
    )


@dataclass(frozen=True, slots=True)
class _GroundedFact:
    """Keep one source fact plus active targets and known inactive-link state."""

    fact: CanonicalFact
    targets: tuple[CanonicalIdentity, ...] | None
    has_inactive_targets: bool = False


@dataclass(frozen=True, slots=True)
class _GroundedNote:
    """Keep one active validated note used only while producing an evidence projection."""

    identity: CanonicalIdentity
    properties: Mapping[str, Any]
    facts: tuple[_GroundedFact, ...]


def _safe_link_target(value: str) -> str | None:
    """Return a normalized literal wikilink target or reject unsafe path syntax."""
    target = value.strip()
    if (
        not target
        or "\\" in target
        or "\x00" in target
        or target.startswith("/")
        or ".." in target.split("/")
    ):
        return None
    return target.removesuffix(".md").casefold()


def _literal_link_targets(text: str) -> tuple[str, ...] | None:
    """Parse every literal wikilink target or reject malformed link syntax in a fact."""
    targets: list[str] = []
    offset = 0
    while (start := text.find("[[", offset)) >= 0:
        end = text.find("]]", start + 2)
        if end < 0:
            return None
        target, _separator, _label = text[start + 2 : end].partition("|")
        safe_target = _safe_link_target(target)
        if safe_target is None:
            return None
        targets.append(safe_target)
        offset = end + 2
    return tuple(targets)


def _visible_fact_texts(body: str) -> tuple[str, ...]:
    """Return bounded visible fact blocks without making hidden markup evidence."""
    try:
        parse_atomic_facts(body)
    except AtomicFactError as error:
        raise RelationshipEvidenceError("Canonical atomic fact markup is invalid") from error

    facts: list[str] = []
    paragraph: list[str] = []

    def flush_paragraph() -> None:
        if paragraph:
            facts.append(" ".join(paragraph))
            paragraph.clear()

    for raw_line in body.splitlines():
        line = raw_line.strip()
        if not line:
            flush_paragraph()
            continue
        if line.startswith("<!--") and line.endswith("-->"):
            continue
        if line.startswith("#") and len(line) > 1 and line[1].isspace():
            flush_paragraph()
            continue
        if len(line) > 2 and line[0] in "-*+" and line[1].isspace():
            flush_paragraph()
            facts.append(line[2:].strip())
            continue
        digits = len(line) - len(line.lstrip("0123456789"))
        if (
            digits
            and len(line) > digits + 2
            and line[digits] in ".)"
            and line[digits + 1].isspace()
        ):
            flush_paragraph()
            facts.append(line[digits + 2 :].strip())
            continue
        if raw_line[:1].isspace():
            # Indented continuation/markup is deliberately not a separate fact block.
            continue
        paragraph.append(line)
    flush_paragraph()
    return tuple(item for item in facts if item)


def _build_link_resolver(
    paths: Mapping[str, _GroundedNote],
    basenames: Mapping[str, tuple[_GroundedNote, ...]],
    all_paths: Sequence[str] = (),
) -> Callable[[str], tuple[CanonicalIdentity | None, bool]]:
    """Build the one-hop literal resolver over one validated canonical snapshot."""

    inactive_paths = {
        path.removesuffix(".md").casefold()
        for path in all_paths
        if path.removesuffix(".md").casefold() not in paths
    }
    all_basenames: dict[str, int] = {}
    for path in all_paths:
        basename = path.removesuffix(".md").rsplit("/", 1)[-1].casefold()
        all_basenames[basename] = all_basenames.get(basename, 0) + 1

    def resolve(target: str) -> tuple[CanonicalIdentity | None, bool]:
        direct = paths.get(target)
        if direct is not None:
            return direct.identity, False
        if target in inactive_paths:
            return None, True
        if "/" not in target:
            candidates = basenames.get(target, ())
            if all_basenames.get(target, 0) == 1 and len(candidates) == 1:
                return candidates[0].identity, False
            if all_basenames.get(target, 0) == 1 and not candidates:
                return None, True
        return None, False

    return resolve


class RelationshipEvidenceProjector:
    """Project one-hop relationship and bounded entity context evidence from Markdown.

    By default, each projection reads and validates the authoritative vault. Request-local
    operations that need several mutually consistent projections may bind one current Markdown
    snapshot explicitly. It does not consume a link index as knowledge evidence and never follows
    links beyond the selected literal targets.
    """

    def __init__(self, repository: VaultRepository, schema: dict[str, Any]) -> None:
        """Bind the authoritative vault and canonical schema used to re-ground all evidence."""
        self.repository = repository
        self.schema = schema
        self._snapshot: dict[str, _GroundedNote] | None = None
        self._snapshot_paths: tuple[str, ...] = ()
        self._literal_resolver: Callable[[str], tuple[CanonicalIdentity | None, bool]] | None = None
        self._incoming_by_entity: dict[str, tuple[RelationshipEvidence, ...]] | None = None

    @classmethod
    def from_current_markdown(
        cls, repository: VaultRepository, schema: dict[str, Any]
    ) -> RelationshipEvidenceProjector:
        """Bind one fully read and validated Markdown snapshot for a bounded operation.

        This is intended for request-local batches that project multiple candidates from the same
        canonical state. Callers that need a later refresh construct a new projector instead.
        """
        projector = cls(repository, schema)
        projector._snapshot_paths = tuple(repository.list_markdown_paths())
        projector._snapshot = projector._read_notes()
        return projector

    @classmethod
    def from_source_snapshot(
        cls,
        repository: VaultRepository,
        schema: dict[str, Any],
        notes: Sequence[tuple[str, Note, str]],
    ) -> RelationshipEvidenceProjector:
        """Use the same validated, version-checked source snapshot as the derived index."""
        projector = cls(repository, schema)
        projector._snapshot_paths = tuple(path for path, _note, _hash in notes)
        projector._snapshot = projector._read_notes(notes)
        return projector

    def facts_for_source(self, source_id: str) -> tuple[CanonicalFact, ...]:
        """List visible current canonical fact blocks for one stable source identity.

        The returned locator is source-hash-bound. A later call must reselect it from the current
        source rather than treating a previous projection as durable knowledge.
        """
        source = self._load_notes().get(source_id)
        if source is None:
            return ()
        return tuple(item.fact for item in source.facts)

    def re_ground_facts(
        self, locators: Iterable[tuple[str, str]]
    ) -> Mapping[tuple[str, str], CanonicalFact]:
        """Re-read requested fact locators together from one current canonical snapshot.

        Missing locators are omitted.  Consumers compare the returned fact source hash with the
        snapshot that supplied the locator before treating it as current evidence.
        """
        requested = frozenset(locators)
        if not requested:
            return MappingProxyType({})
        notes = self._load_notes()
        grounded: dict[tuple[str, str], CanonicalFact] = {}
        for source_id, locator in requested:
            source = notes.get(source_id)
            if source is None:
                continue
            selected = next((item for item in source.facts if item.fact.locator == locator), None)
            if selected is not None:
                grounded[(source_id, locator)] = selected.fact
        return MappingProxyType(grounded)

    def resolve_link_occurrences(
        self, occurrences: Iterable[tuple[str, str, int, int]]
    ) -> tuple[CanonicalIdentity | None, ...]:
        """Resolve exact supplied wikilink spans together from one current Markdown snapshot."""
        requested = tuple(occurrences)
        if not requested:
            return ()
        notes = self._load_notes()
        resolve = self._literal_resolver
        assert resolve is not None
        resolved: list[CanonicalIdentity | None] = []
        for source_id, fact_locator, start, end in requested:
            source = notes.get(source_id)
            selected = (
                next((item for item in source.facts if item.fact.locator == fact_locator), None)
                if source is not None
                else None
            )
            if (
                selected is None
                or not isinstance(start, int)
                or not isinstance(end, int)
                or start < 0
                or end <= start
                or end > len(selected.fact.text)
            ):
                resolved.append(None)
                continue
            link_text = selected.fact.text[start:end]
            if not (link_text.startswith("[[") and link_text.endswith("]]")):
                resolved.append(None)
                continue
            target = _safe_link_target(link_text[2:-2].partition("|")[0].partition("#")[0])
            if target is None:
                resolved.append(None)
                continue
            resolved.append(resolve(target)[0])
        return tuple(resolved)

    def resolve_literal_target(self, target: str) -> CanonicalIdentity | None:
        """Resolve one safe literal against the bound validated path snapshot."""
        return self._resolve_literal_target(target)[0]

    def _resolve_literal_target(self, target: str) -> tuple[CanonicalIdentity | None, bool]:
        if not isinstance(target, str):
            return None, False
        target = target.strip().removesuffix(".md").casefold()
        if (
            not target
            or "\\" in target
            or "\x00" in target
            or target.startswith("/")
            or ".." in target.split("/")
        ):
            return None, False
        notes = self._load_notes()
        if self._literal_resolver is None:
            paths = {
                item.identity.path.removesuffix(".md").casefold(): item for item in notes.values()
            }
            basenames: dict[str, list[_GroundedNote]] = {}
            for key, item in paths.items():
                basenames.setdefault(key.rsplit("/", 1)[-1], []).append(item)
            self._literal_resolver = _build_link_resolver(
                paths, {key: tuple(value) for key, value in basenames.items()}, self._snapshot_paths
            )
        return self._literal_resolver(target)

    def all_visible_facts(self) -> tuple[CanonicalFact, ...]:
        """Return every active current visible fact block in canonical path/locator order.

        This is a discovery primitive only. Callers still impose their own explicit fact, source,
        and serialized-byte bounds before passing any candidate to a semantic selector.
        """
        notes = self._load_notes()
        return tuple(
            item.fact
            for _note_id, note in sorted(notes.items(), key=lambda item: item[1].identity.path)
            for item in note.facts
        )

    def note_ids_of_type(self, note_type: str) -> tuple[str, ...]:
        """Enumerate every active canonical identity of one schema-defined Note type.

        This is a complete current-Markdown candidate universe for typed semantic-set members;
        callers still use direct facts and one-hop incoming evidence for admission.
        """
        return tuple(
            note_id
            for note_id, note in sorted(self._load_notes().items())
            if note.identity.type == note_type
        )

    def all_identities(self) -> tuple[CanonicalIdentity, ...]:
        """Return active identities, including notes with no visible facts or backlinks."""
        return tuple(note.identity for note in self._load_notes().values())

    def project_targets(self, source_id: str, fact_locator: str) -> TargetProjection:
        """Resolve every literal direct target in one selected canonical fact or fail closed.

        A complete result contains all unique targets in their first literal-link order. A malformed,
        ambiguous, stale, or unavailable target makes the complete set unavailable, preventing a
        caller from treating a partial subset as a valid universal reference.
        """
        notes = self._load_notes()
        source = notes.get(source_id)
        if source is None:
            return TargetProjection(TargetProjectionStatus.SOURCE_UNAVAILABLE, None, None, (), ())
        selected = next((item for item in source.facts if item.fact.locator == fact_locator), None)
        if selected is None:
            return TargetProjection(
                TargetProjectionStatus.FACT_UNAVAILABLE, source.identity, None, (), ()
            )
        if selected.targets is None:
            return TargetProjection(
                TargetProjectionStatus.INCOMPLETE, source.identity, selected.fact, (), ()
            )
        if selected.has_inactive_targets:
            evidence = tuple(
                RelationshipEvidence(selected.fact, EvidenceDirection.OUTGOING, target)
                for target in selected.targets
            )
            return TargetProjection(
                TargetProjectionStatus.INACTIVE_TARGETS,
                source.identity,
                selected.fact,
                selected.targets,
                evidence,
            )
        if not selected.targets:
            return TargetProjection(
                TargetProjectionStatus.INCOMPLETE, source.identity, selected.fact, (), ()
            )
        evidence = tuple(
            RelationshipEvidence(selected.fact, EvidenceDirection.OUTGOING, target)
            for target in selected.targets
        )
        return TargetProjection(
            TargetProjectionStatus.COMPLETE,
            source.identity,
            selected.fact,
            selected.targets,
            evidence,
        )

    def resolve_link_occurrence(
        self, source_id: str, fact_locator: str, start: int, end: int
    ) -> CanonicalIdentity | None:
        """Resolve one exact current wikilink span to its stable target identity.

        The caller supplies only a current Core candidate locator and exact fact span.  This method
        rereads the full canonical snapshot and returns ``None`` for stale, malformed, ambiguous,
        dangling, or non-link occurrences so callers cannot treat display text as identity proof.
        """
        return self.resolve_link_occurrences(((source_id, fact_locator, start, end),))[0]

    def project_entity_evidence_candidates(
        self,
        entity_id: str,
        *,
        discovered_backlink_source_ids: Iterable[str] | None = None,
    ) -> EntityEvidenceCandidateProjection | None:
        """Return all valid one-hop candidates for later request-aware context selection.

        ``discovered_backlink_source_ids`` is an optional derived-index candidate set. Each source
        is still loaded from current Markdown and must still contain a literal link to the requested
        entity before it enters the returned evidence. Omitting it scans the current vault snapshot.
        This method deliberately does not rank candidates against a request, reduce their count, or
        construct a final ``ContextPackage``. The supplied discovery scope and one-hop rule bound
        candidate topology; later retrieval owns request-aware reduction and final context limits.
        """
        notes = self._load_notes()
        entity = notes.get(entity_id)
        if entity is None:
            return None
        direct = tuple(
            RelationshipEvidence(item.fact, EvidenceDirection.DIRECT, None)
            for item in entity.facts
            if item.targets == () and not item.has_inactive_targets
        )
        outgoing = tuple(
            RelationshipEvidence(item.fact, EvidenceDirection.OUTGOING, target)
            for item in entity.facts
            if item.targets
            for target in item.targets
        )
        incoming = self._project_all_incoming().get(entity_id, ())
        if discovered_backlink_source_ids is not None:
            requested = tuple(discovered_backlink_source_ids)
            if not all(isinstance(item, str) and item for item in requested):
                raise ValueError("Backlink discovery source IDs must be non-empty strings")
            source_ids = frozenset(requested)
            incoming = tuple(item for item in incoming if item.fact.source.id in source_ids)
        direct = tuple(sorted(direct, key=lambda item: item.fact.locator))
        outgoing = tuple(
            sorted(outgoing, key=lambda item: (item.fact.locator, item.target.path, item.target.id))
        )
        return EntityEvidenceCandidateProjection(
            entity.identity,
            entity.properties,
            direct,
            incoming,
            outgoing,
        )

    def _project_all_incoming(self) -> dict[str, tuple[RelationshipEvidence, ...]]:
        """Build incoming evidence once per Markdown snapshot for linear index rebuilds."""
        if self._incoming_by_entity is None:
            values: dict[str, list[RelationshipEvidence]] = {}
            seen: set[tuple[str, str, str]] = set()
            for source in self._load_notes().values():
                for item in source.facts:
                    for target in item.targets or ():
                        if target.id == source.identity.id:
                            continue
                        key = (target.id, item.fact.source.id, item.fact.locator)
                        if key in seen:
                            continue
                        seen.add(key)
                        values.setdefault(target.id, []).append(
                            RelationshipEvidence(item.fact, EvidenceDirection.INCOMING, target)
                        )
            self._incoming_by_entity = {
                entity_id: tuple(
                    sorted(
                        evidence,
                        key=lambda item: (
                            item.fact.source.path,
                            item.fact.locator,
                            item.target.id if item.target is not None else "",
                        ),
                    )
                )
                for entity_id, evidence in values.items()
            }
        return self._incoming_by_entity

    def _load_notes(self) -> dict[str, _GroundedNote]:
        """Read active Markdown once, validate it, then resolve literal links within that snapshot."""
        return self._snapshot if self._snapshot is not None else self._read_notes()

    def _read_notes(
        self, source_notes: Sequence[tuple[str, Note, str]] | None = None
    ) -> dict[str, _GroundedNote]:
        """Read and validate current Markdown, then resolve literal links within that snapshot."""
        unlinked: dict[
            str,
            tuple[
                CanonicalIdentity, Mapping[str, Any], tuple[str, ...], tuple[tuple[str, ...], ...]
            ],
        ] = {}
        paths: dict[
            str,
            tuple[
                CanonicalIdentity, Mapping[str, Any], tuple[str, ...], tuple[tuple[str, ...], ...]
            ],
        ] = {}
        basenames: dict[
            str,
            list[
                tuple[
                    CanonicalIdentity,
                    Mapping[str, Any],
                    tuple[str, ...],
                    tuple[tuple[str, ...], ...],
                ]
            ],
        ] = {}
        all_paths: list[str] = []
        if source_notes is None:
            loaded = []
            if not self._snapshot_paths:
                self._snapshot_paths = tuple(self.repository.list_markdown_paths())
            for path in self._snapshot_paths:
                try:
                    raw = self.repository.read_text(path)
                    note = parse_note(raw)
                    validate_note(note, self.schema)
                except (NoteUnavailableError, NoteFormatError, NoteValidationError) as error:
                    raise RelationshipEvidenceError(
                        "Canonical note is unavailable or invalid", source_path=path
                    ) from error
                loaded.append((path, note, hashlib.sha256(raw.encode("utf-8")).hexdigest()))
            source_notes = loaded
        for path, note, source_hash in source_notes:
            all_paths.append(path)
            if note.metadata.get("deleted") is True:
                continue
            note_id = str(note.metadata["id"])
            if note_id in unlinked:
                raise RelationshipEvidenceError(
                    "Duplicate canonical note identity", duplicate_id=note_id
                )
            identity = CanonicalIdentity(
                note_id,
                path,
                str(note.metadata["name"]),
                str(note.metadata["type"]),
                source_hash,
            )
            properties = MappingProxyType(
                {
                    key: value
                    for key, value in note.metadata.items()
                    if key not in _TECHNICAL_METADATA
                }
            )
            texts = _visible_fact_texts(note.content)
            try:
                marked_facts = iter(parse_atomic_facts(note.content))
            except AtomicFactError as error:
                raise RelationshipEvidenceError(
                    "Canonical atomic fact markup is invalid"
                ) from error
            reference_rows: list[tuple[str, ...]] = []
            next_marked = next(marked_facts, None)
            for text in texts:
                if next_marked is not None and next_marked.text == text:
                    reference_rows.append(
                        tuple(
                            reference.target_id
                            for reference in next_marked.references
                            if reference.target_id is not None
                        )
                    )
                    next_marked = next(marked_facts, None)
                else:
                    reference_rows.append(())
            record = (identity, properties, texts, tuple(reference_rows))
            unlinked[note_id] = record
            path_key = path.removesuffix(".md").casefold()
            if path_key in paths:
                raise RelationshipEvidenceError("Duplicate canonical note path", source_path=path)
            paths[path_key] = record
            basenames.setdefault(path_key.rsplit("/", 1)[-1], []).append(record)

        provisional = {
            note_id: _GroundedNote(identity, properties, ())
            for note_id, (identity, properties, _facts, _refs) in unlinked.items()
        }
        path_notes = {path: provisional[record[0].id] for path, record in paths.items()}
        basename_notes = {
            name: tuple(provisional[record[0].id] for record in records)
            for name, records in basenames.items()
        }
        self._snapshot_paths = tuple(all_paths)
        resolve = _build_link_resolver(path_notes, basename_notes, all_paths)
        self._literal_resolver = resolve
        grounded: dict[str, _GroundedNote] = {}
        for note_id, (identity, properties, texts, reference_rows) in unlinked.items():
            facts: list[_GroundedFact] = []
            for index, text in enumerate(texts):
                locator = (
                    f"s:{identity.source_hash}:b:{index}:"
                    f"{hashlib.sha256(text.encode('utf-8')).hexdigest()}"
                )
                fact = CanonicalFact(identity, locator, text)
                literal_targets = _literal_link_targets(text)
                has_inactive_targets = False
                if literal_targets is None:
                    targets = None
                else:
                    resolved: list[CanonicalIdentity] = []
                    seen: set[str] = set()
                    for target in literal_targets:
                        target_identity, inactive = resolve(target)
                        if target_identity is None:
                            if inactive:
                                has_inactive_targets = True
                                continue
                            resolved = []
                            targets = None
                            break
                        if target_identity.id not in seen:
                            seen.add(target_identity.id)
                            resolved.append(target_identity)
                    else:
                        targets = tuple(resolved)
                if targets is not None:
                    seen = (
                        {target.id for target in resolved} if literal_targets is not None else set()
                    )
                    for target_id in reference_rows[index]:
                        target = provisional.get(target_id)
                        if (
                            target is not None
                            and target.identity.id != identity.id
                            and target_id not in seen
                        ):
                            resolved.append(target.identity)
                            seen.add(target_id)
                    targets = tuple(resolved)
                facts.append(_GroundedFact(fact, targets, has_inactive_targets))
            grounded[note_id] = _GroundedNote(identity, properties, tuple(facts))
        return grounded
