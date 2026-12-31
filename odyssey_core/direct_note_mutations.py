"""Bounded direct Notes mutations that reuse canonical Core materialization."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any
from uuid import uuid4

from odyssey_core import editorial, property_progress, rich_blocks, visual_spec
from odyssey_core.atomic_facts import (
    AtomicFactError,
    FactReference,
    append_atomic_block,
    capture_heading_for_fact,
    parse_atomic_facts,
    remove_atomic_fact,
    replace_atomic_fact,
)
from odyssey_core.fact_selection import FactCandidate
from odyssey_core.git_history import GitHistoryResult, HistoryRecorder, HistoryStatus
from odyssey_core.identity_boundary import SelfBindingError, SelfBindingRepository
from odyssey_core.materialization import (
    MaterializationError,
    materialize_delete,
    materialize_update,
)
from odyssey_core.note_queries import (
    NotesQueryError,
    NotesQueryService,
    iris_snapshot_data,
    link_card_data,
)
from odyssey_core.notes import (
    Note,
    NoteFormatError,
    serialize_note,
    validate_note,
    validate_note_references,
)
from odyssey_core.notes.codec import parse_note
from odyssey_core.notes.validation import NoteValidationError, validate_field_value
from odyssey_core.persistence import (
    ActorInput,
    EntityRevisionMismatchError,
    PersistenceOperation,
    normalize_actor_provenance,
    update_entity,
)
from odyssey_core.reference_binding import ReferenceBindingError, _wikilink_target
from odyssey_core.reference_preflight import ReferencePreflightError, _safe_creation_name
from odyssey_core.request_planning import KnowledgeUnit, SelectionCriteria
from odyssey_core.schema_types import activate_written_facets
from odyssey_core.storage import ConcurrentNoteUpdateError, NoteUnavailableError, VaultRepository
from odyssey_core.write_target import WriteTargetDecision, WriteTargetOutcome


class DirectNoteMutationError(ValueError):
    """Indicate a bounded direct Notes mutation that cannot safely proceed."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class DirectNoteMutationResult:
    """Return bounded evidence for one direct canonical Notes mutation."""

    operation: str
    note_id: str
    history: GitHistoryResult
    details: Mapping[str, Any] | None = None


_SPAN_LINK = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]*))?\]\]")


def _valid_span_mention(mention: object) -> str:
    """Accept only a non-empty, trimmed fragment that can sit inside a wikilink label."""
    if (
        not isinstance(mention, str)
        or not mention
        or mention != mention.strip()
        or len(mention) > 256
        or any(character in mention for character in "|[]")
        or any(ord(character) < 32 or ord(character) == 127 for character in mention)
    ):
        raise DirectNoteMutationError("FACT_SPAN_UNAVAILABLE")
    return mention


def _occurrences(shown: str, fragment: str) -> list[int]:
    """Return every start offset of one fragment, overlapping occurrences included."""
    return [index for index in range(len(shown)) if shown.startswith(fragment, index)]


def _locate_fact_span(
    text: str, references: tuple[FactReference, ...], mention: object
) -> tuple[int, int]:
    """Map the one visible occurrence of a fragment to raw offsets in plain fact text.

    The fragment must appear once in the text the user sees (links shown by their label), lie
    in plain text and not overlap an existing link or reference mention; otherwise the user
    extends or changes the selection. Positions are never stored, so ``refs`` v1 is unchanged.
    """
    fragment = _valid_span_mention(mention)
    plain: list[tuple[int, int, int]] = []
    taken: list[tuple[int, int]] = []
    parts: list[str] = []
    cursor = shown_length = 0
    for match in _SPAN_LINK.finditer(text):
        segment = text[cursor : match.start()]
        plain.append((shown_length, shown_length + len(segment), cursor))
        parts.append(segment)
        shown_length += len(segment)
        label = match.group(2) if match.group(2) is not None else match.group(1)
        taken.append((shown_length, shown_length + len(label)))
        parts.append(label)
        shown_length += len(label)
        cursor = match.end()
    plain.append((shown_length, shown_length + len(text) - cursor, cursor))
    parts.append(text[cursor:])
    shown = "".join(parts)
    starts = _occurrences(shown, fragment)
    if not starts:
        raise DirectNoteMutationError("FACT_SPAN_ABSENT")
    if len(starts) != 1:
        raise DirectNoteMutationError("FACT_SPAN_NOT_UNIQUE")
    start, end = starts[0], starts[0] + len(fragment)
    for reference in references:
        if reference.mention:
            taken.extend(
                (index, index + len(reference.mention))
                for index in _occurrences(shown, reference.mention)
            )
    if any(left < end and start < right for left, right in taken):
        raise DirectNoteMutationError("FACT_SPAN_OVERLAP")
    for left, right, raw in plain:
        if left <= start and end <= right:
            return raw + start - left, raw + end - left
    raise DirectNoteMutationError("FACT_SPAN_OVERLAP")


def _detach_fact_span(
    text: str, references: tuple[FactReference, ...], mention: object
) -> tuple[str, tuple[FactReference, ...]]:
    """Undo an anchor: unlink labels equal to the fragment and drop its mention references."""
    fragment = _valid_span_mention(mention)
    unlinked = _SPAN_LINK.sub(
        lambda match: fragment if match.group(2) == fragment else match.group(0), text
    )
    kept = tuple(reference for reference in references if reference.mention != fragment)
    if unlinked == text and len(kept) == len(references):
        raise DirectNoteMutationError("FACT_SPAN_ABSENT")
    return unlinked, kept


_BLOCK_ID = re.compile(r"[A-Za-z0-9_-]{6,80}")
# A mention chosen in the editorial editor: the selected note's id and the visible label.
_EDITORIAL_MENTION = re.compile(
    r"\[\[@([0-9A-Za-z][0-9A-Za-z_.:-]{0,127})\|([^\[\]|\r\n]{1,200})\]\]"
)
_RICH_KINDS = {
    "link_card": rich_blocks.LINK_CARD,
    "visual": rich_blocks.VISUAL,
    "iris_snapshot": rich_blocks.IRIS_SNAPSHOT,
}


def rich_block_markdown(block: Mapping[str, Any], request_id: str) -> tuple[str, str]:
    """The Markdown of one composed block and its ``block_id`` (technical shape checks only)."""
    if not isinstance(block, Mapping) or set(block) - {"kind", "data"} or "kind" not in block:
        raise DirectNoteMutationError("RICH_BLOCK_INVALID")
    kind, data = block["kind"], block.get("data")
    if not isinstance(data, Mapping):
        raise DirectNoteMutationError("RICH_BLOCK_INVALID")
    block_id = "b" + hashlib.sha256(request_id.encode("utf-8")).hexdigest()[:15]
    if kind in _RICH_KINDS:
        if kind == "link_card":
            clean = link_card_data(data)
            if clean is not None and "thumbnail" in data and "thumbnail" not in clean:
                clean = None  # a thumbnail must be a stored asset of this account
            if clean is not None and "thumbnail" in clean:
                clean["thumbnail"] = f"assets/{clean['thumbnail']}"  # the form the reader expects
        elif kind == "iris_snapshot":
            clean = iris_snapshot_data(data)
        else:
            checked = visual_spec.check(data)
            clean = dict(checked.spec) if checked.ok else None
        if clean is None:
            raise DirectNoteMutationError("RICH_BLOCK_INVALID")
        payload = json.dumps({**clean, "block_id": block_id}, ensure_ascii=False, indent=1)
        if len(payload) > 200_000 or "```" in payload:
            raise DirectNoteMutationError("RICH_BLOCK_INVALID")
        return f"```{_RICH_KINDS[kind]}\n{payload}\n```", block_id
    if kind == "text":
        # Text the person chose to keep in the note's editorial content (#187), for example an
        # answer Hermes gave: Markdown text only, never facts, fences or level-one headings.
        if set(data) != {"text"}:
            raise DirectNoteMutationError("RICH_BLOCK_INVALID")
        try:
            text = editorial.checked_text(data["text"])
        except editorial.EditorialError as error:
            raise DirectNoteMutationError("RICH_BLOCK_INVALID") from error
        return text, "t" + hashlib.sha256(request_id.encode("utf-8")).hexdigest()[:15]
    if kind == "image":
        asset, alt = data.get("asset"), data.get("alt", "")
        if (
            not isinstance(asset, str)
            or not re.fullmatch(r"[0-9a-f]{24}\.(?:webp|svg)", asset)
            or not isinstance(alt, str)
            or len(alt) > 300
            or re.search(r"[\]\n]", alt)
        ):
            raise DirectNoteMutationError("RICH_BLOCK_INVALID")
        return f"![{alt.strip()}](assets/{asset})", f"img-{asset.split('.', 1)[0]}"
    if kind == "code":
        language, code = data.get("language", ""), data.get("text")
        if (
            not isinstance(code, str)
            or not code.strip()
            or len(code) > rich_blocks.MAX_CODE
            or not isinstance(language, str)
            or not re.fullmatch(r"[A-Za-z0-9_+-]{0,30}", language)
            or language.startswith("odyssey-")
        ):
            raise DirectNoteMutationError("RICH_BLOCK_INVALID")
        longest = max((len(run) for run in re.findall(r"`{3,}", code)), default=2)
        fence = "`" * (longest + 1)
        return f"{fence}{language} {block_id}\n{code.rstrip()}\n{fence}", block_id
    raise DirectNoteMutationError("RICH_BLOCK_INVALID")


def _rich_block_span(content: str, block_id: object) -> tuple[int, int] | None:
    """Character span ``[start, end)`` of the one block with this id, or None."""
    if not isinstance(block_id, str) or not _BLOCK_ID.fullmatch(block_id):
        return None
    if block_id.startswith("img-"):
        target = f"(assets/{block_id[4:]}."
        offset, found = 0, []
        for line in content.splitlines(keepends=True):
            stripped = line.strip()
            if rich_blocks.image_line(stripped) and target in stripped:
                found.append((offset, offset + len(line)))
            offset += len(line)
        masked = rich_blocks.fenced_line_flags(content)
        lines = content.splitlines(keepends=True)
        starts = [sum(len(item) for item in lines[:index]) for index in range(len(lines))]
        found = [span for span in found if not masked[starts.index(span[0])]]
        return found[-1] if found else None
    matches = []
    for fence in rich_blocks.fences(content):
        info = content[fence.start : fence.content_start].strip().lstrip("`~").split()
        if fence.end == len(content) and not content[fence.content_end : fence.end].strip():
            continue  # an unclosed fence is not a block this operation inserted
        value = rich_blocks.json_block(fence)
        if isinstance(value, dict) and value.get("block_id") == block_id:
            matches.append(fence)
        elif value is None and len(info) == 2 and info[1] == block_id:
            matches.append(fence)
    if len(matches) != 1:
        return None
    return matches[0].start, matches[0].end


class _ExactLocatorSelector:
    """Select only the browser-supplied locator after Core has re-grounded it."""

    def __init__(self, locator: str) -> None:
        self.locator = locator

    def select(
        self, note_id: str, description: str, candidates: tuple[FactCandidate, ...]
    ) -> object:
        """Return MATCH only when the fresh candidate set contains the exact locator."""
        del note_id, description
        if any(candidate.locator == self.locator for candidate in candidates):
            return {"outcome": "MATCH", "locator": self.locator}
        return {"outcome": "NO_MATCH", "locator": None}


def bind_pending_reference(
    content: str, fact_locator: str, reference_index: int, target_id: str
) -> tuple[str, dict[str, Any]]:
    """Point one pending, single reference of one fact at ``target_id``; nothing else changes.

    Returns the new body and the reference as it was, which is what an undo restores. Shared by
    the direct creation (phase A) and a WRITE that creates the confirmed note (26/12/2026).
    """
    if isinstance(reference_index, bool) or not isinstance(reference_index, int):
        raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE")
    try:
        matches = [fact for fact in parse_atomic_facts(content) if fact.locator == fact_locator]
        if len(matches) != 1 or not 0 <= reference_index < len(matches[0].references):
            raise AtomicFactError("Reference locator is absent or ambiguous")
        selected = matches[0]
        reference = selected.references[reference_index]
        if reference.target_id is not None or reference.group_id or not reference.mention:
            raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE")
        role = "reference" if reference.role == "pending_reference" else reference.role
        references = tuple(
            replace(item, role=role, target_id=target_id, reason=None, candidate_ids=())
            if index == reference_index
            else item
            for index, item in enumerate(selected.references)
        )
        body = replace_atomic_fact(content, selected, selected.text, references=references)
    except DirectNoteMutationError:
        raise
    except (AtomicFactError, ReferencePreflightError, ValueError) as error:
        raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE") from error
    return body, {
        "role": reference.role,
        "reason": reference.reason,
        "candidate_ids": list(reference.candidate_ids),
    }


class DirectNoteMutationService:
    """Apply direct selected-note mutations through canonical persistence and Git history."""

    def __init__(
        self,
        repository: VaultRepository,
        schema: dict[str, Any],
        notes: NotesQueryService,
        history: HistoryRecorder | None,
        *,
        self_binding_repository: SelfBindingRepository | None = None,
    ) -> None:
        """Configure the authoritative dependencies used by each guarded mutation."""
        self.repository = repository
        self.schema = schema
        self.notes = notes
        self.history = history
        self.self_binding_repository = self_binding_repository

    def edit_metadata(
        self,
        *,
        note_id: str,
        changes: dict[str, Any],
        member_changes: Sequence[Mapping[str, Any]] = (),
        expected_revision: int,
        expected_source_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
    ) -> DirectNoteMutationResult:
        """Edit an active note's name or populated typed properties in place.

        The stable identity, file path, SELF binding, aliases, facts and links remain unchanged.
        The caller holds RuntimeComposition's execute lock and refreshes both derived indexes after
        this revision/hash guarded Markdown update commits.
        """
        path, note, source_hash = self._load_current(
            note_id, expected_revision, expected_source_hash
        )
        if (
            not isinstance(changes, dict)
            or not isinstance(member_changes, Sequence)
            or isinstance(member_changes, (str, bytes))
            or not changes
            and not member_changes
        ):
            raise DirectNoteMutationError("INVALID_METADATA_CHANGES")
        try:
            metadata_definitions = {item["id"]: item for item in self.schema["metadata_fields"]}
            type_definitions = {item["id"]: item for item in self.schema["types"]}
            type_definition = type_definitions[note.metadata["type"]]
            property_definitions = {item["id"]: item for item in type_definition["properties"]}
            if (
                type_definition.get("managed_by")
                and any(field_id != "name" for field_id in changes)
                or type_definition.get("managed_by")
                and member_changes
            ):
                raise DirectNoteMutationError("APP_MANAGED_PROPERTY")
            effective_changes = dict(changes)
            seen_member_changes: set[tuple[str, str, str]] = set()
            proposed_metadata = dict(note.metadata)
            for operation in member_changes:
                if not isinstance(operation, Mapping) or set(operation) != {"field", "op", "value"}:
                    raise DirectNoteMutationError("INVALID_METADATA_CHANGES")
                field_id, op, value = operation["field"], operation["op"], operation["value"]
                definition = (
                    property_definitions.get(field_id) if isinstance(field_id, str) else None
                )
                if (
                    definition is None
                    or definition.get("value_type") != "array[note]"
                    or op not in {"add_member", "remove_member"}
                    or not isinstance(value, str)
                    or not value.strip()
                ):
                    raise DirectNoteMutationError("INVALID_METADATA_VALUE")
                # Only a caller-supplied replacement conflicts with member edits. The
                # accumulated list is expected to be updated more than once here.
                if field_id in changes:
                    raise DirectNoteMutationError("INVALID_METADATA_CHANGES")
                key = (field_id, op, value)
                if key in seen_member_changes:
                    raise DirectNoteMutationError("INVALID_METADATA_CHANGES")
                seen_member_changes.add(key)
                was_present = field_id in proposed_metadata
                current = list(proposed_metadata.get(field_id, []))
                if op == "add_member" and value not in current:
                    current.append(value)
                    was_present = True
                elif op == "remove_member":
                    current = [item for item in current if item != value]
                if was_present:
                    proposed_metadata[field_id] = current
                    effective_changes[field_id] = current
            if not effective_changes:
                return DirectNoteMutationResult(
                    "metadata_unchanged", note_id, GitHistoryResult.disabled()
                )
            allowed = {"name": metadata_definitions["name"]}
            if type_definition.get("facets") and "facets" in metadata_definitions:
                allowed["facets"] = metadata_definitions["facets"]
            allowed.update(
                {field_id: definition for field_id, definition in property_definitions.items()}
            )
            if any(
                not isinstance(field_id, str)
                or field_id not in allowed
                # A progress Core computes from other data on read has no editable value.
                or property_progress.is_computed(allowed[field_id])
                for field_id in changes
            ):
                raise DirectNoteMutationError("FIELD_NOT_EDITABLE")
            remove_fields = tuple(
                field_id
                for field_id, value in changes.items()
                if value is None
                and field_id != "name"
                and allowed[field_id].get("required") is not True
                and (
                    allowed[field_id].get("constraints", {}).get("enum") is not None
                    or allowed[field_id].get("value_type") == "note"
                    # An optional date or instant can be cleared (e.g. reopening a done task
                    # clears when it was completed); free text keeps its existing rule.
                    or allowed[field_id].get("value_type") == "date"
                    or allowed[field_id].get("constraints", {}).get("format")
                    in {"date", "date-time"}
                    # A text the schema derives from a hierarchy chain stays readable from it.
                    or allowed[field_id].get("constraints", {}).get("from_hierarchy") is not None
                )
            )
            if any(
                value is None and field_id not in remove_fields
                for field_id, value in changes.items()
            ):
                raise DirectNoteMutationError("INVALID_METADATA_VALUE")
            for field_id, value in changes.items():
                if field_id not in remove_fields:
                    validate_field_value(field_id, value, allowed[field_id])
            facets = activate_written_facets(
                type_definition,
                effective_changes.get("facets", note.metadata.get("facets")),
                {field_id for field_id in effective_changes if field_id not in remove_fields},
            )
            if facets is not None:
                effective_changes["facets"] = facets
            proposed_metadata.update(
                {
                    field_id: value
                    for field_id, value in effective_changes.items()
                    if field_id not in remove_fields
                }
            )
            for field_id in remove_fields:
                proposed_metadata.pop(field_id, None)
            proposed = Note(proposed_metadata, note.content)
            validate_note(proposed, self.schema)
            changed_reference_ids = {
                target_id
                for field_id in property_definitions
                if property_definitions[field_id].get("value_type") in {"note", "array[note]"}
                and proposed_metadata.get(field_id) != note.metadata.get(field_id)
                for target_id in (
                    proposed_metadata.get(field_id)
                    if isinstance(proposed_metadata.get(field_id), list)
                    else [proposed_metadata[field_id]]
                    if field_id in proposed_metadata
                    else []
                )
            }
            if changed_reference_ids:
                targets = [
                    target
                    for _, target, _ in self.notes._grounded_notes_by_id(
                        changed_reference_ids - {note_id}
                    )
                ]
                validate_note_references(proposed, self.schema, targets, previous=note)
            if all(
                (
                    field_id not in note.metadata
                    if field_id in remove_fields
                    else note.metadata.get(field_id) == value
                )
                for field_id, value in effective_changes.items()
            ):
                return DirectNoteMutationResult(
                    "metadata_unchanged", note_id, GitHistoryResult.disabled()
                )
        except DirectNoteMutationError:
            raise
        except (KeyError, TypeError, NoteValidationError) as error:
            raise DirectNoteMutationError("INVALID_METADATA_VALUE") from error

        history = self._begin_history(request_id)
        try:
            result = update_entity(
                self.repository,
                self.schema,
                path=path,
                expected_id=note_id,
                expected_revision=expected_revision,
                expected_source_hash=source_hash,
                set_metadata={
                    field_id: value
                    for field_id, value in effective_changes.items()
                    if field_id not in remove_fields
                },
                remove_metadata=remove_fields,
                actor=actor,
                now=now,
            )
        except EntityRevisionMismatchError as error:
            raise DirectNoteMutationError("STALE_NOTE") from error
        except ConcurrentNoteUpdateError as error:
            raise DirectNoteMutationError("STALE_NOTE") from error
        except (ValueError, NoteFormatError, NoteValidationError, NoteUnavailableError) as error:
            raise DirectNoteMutationError("INVALID_METADATA_VALUE") from error
        if result.operation is PersistenceOperation.NO_CHANGE:
            return DirectNoteMutationResult(
                "metadata_unchanged", note_id, GitHistoryResult.disabled()
            )
        return DirectNoteMutationResult(
            "metadata_updated", note_id, self._record_history(request_id, history, note_id)
        )

    def delete_fact(
        self,
        *,
        note_id: str,
        fact_locator: str,
        expected_revision: int,
        expected_source_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
        references: tuple[FactReference, ...] | None = None,
    ) -> DirectNoteMutationResult:
        """Remove one current marked fact while preserving every other Markdown occurrence."""
        path, note, source_hash = self._load_current(
            note_id, expected_revision, expected_source_hash
        )
        try:
            facts = parse_atomic_facts(note.content)
        except AtomicFactError as error:
            raise DirectNoteMutationError("FACT_UNAVAILABLE") from error
        selected = next((fact for fact in facts if fact.locator == fact_locator), None)
        if selected is None:
            raise DirectNoteMutationError("FACT_UNAVAILABLE")
        unit = KnowledgeUnit(
            SelectionCriteria(
                note.metadata["name"], note.metadata["name"], note.metadata["type"], (), None
            ),
            "remove",
            (),
            (),
            (selected.text,),
            (),
            "one",
        )
        history = self._begin_history(request_id)
        try:
            result = materialize_update(
                unit,
                WriteTargetDecision(WriteTargetOutcome.UPDATE, existing_note_id=note_id),
                repository=self.repository,
                schema=self.schema,
                actor=actor,
                now=now,
                request_id=request_id,
                fact_selector=_ExactLocatorSelector(fact_locator),
            )
        except (MaterializationError, ValueError) as error:
            raise DirectNoteMutationError("FACT_UNAVAILABLE") from error
        if result.operation is not PersistenceOperation.UPDATED:
            raise DirectNoteMutationError("FACT_UNAVAILABLE")
        return DirectNoteMutationResult(
            "fact_deleted", note_id, self._record_history(request_id, history, note_id)
        )

    def replace_fact(
        self,
        *,
        note_id: str,
        fact_locator: str,
        replacement: str,
        expected_revision: int,
        expected_source_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
        references: tuple[FactReference, ...] | None = None,
    ) -> DirectNoteMutationResult:
        """Apply an explicit, already prepared canonical fact replacement in place."""
        path, note, source_hash = self._load_current(
            note_id, expected_revision, expected_source_hash
        )
        try:
            matches = [
                fact for fact in parse_atomic_facts(note.content) if fact.locator == fact_locator
            ]
            if len(matches) != 1:
                raise AtomicFactError("Replacement locator is absent or ambiguous")
            body = replace_atomic_fact(note.content, matches[0], replacement, references=references)
        except AtomicFactError as error:
            raise DirectNoteMutationError("FACT_UNAVAILABLE") from error
        history = self._begin_history(request_id) if body != note.content else None
        try:
            result = update_entity(
                self.repository,
                self.schema,
                path=path,
                expected_id=note_id,
                expected_revision=expected_revision,
                expected_source_hash=source_hash,
                set_metadata={},
                content=body,
                actor=actor,
                now=now,
            )
        except (EntityRevisionMismatchError, ConcurrentNoteUpdateError) as error:
            raise DirectNoteMutationError("STALE_NOTE") from error
        except (ValueError, NoteUnavailableError) as error:
            raise DirectNoteMutationError("FACT_UNAVAILABLE") from error
        if result.operation is PersistenceOperation.NO_CHANGE:
            return DirectNoteMutationResult("no_change", note_id, GitHistoryResult.disabled())
        return DirectNoteMutationResult(
            "fact_replaced", note_id, self._record_history(request_id, history, note_id)
        )

    def update_fact_reference(
        self,
        *,
        note_id: str,
        fact_locator: str,
        reference_index: int | None,
        target_id: str | None,
        expected_revision: int,
        expected_source_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
        inline_target_id: str | None = None,
        target_ids: list[str] | None = None,
        group_only: bool = False,
    ) -> DirectNoteMutationResult:
        """Resolve or unlink one fact-scoped reference through current guarded Markdown."""
        path, note, source_hash = self._load_current(
            note_id, expected_revision, expected_source_hash
        )
        if reference_index is not None and (
            isinstance(reference_index, bool)
            or not isinstance(reference_index, int)
            or reference_index < 0
        ):
            raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE")
        if inline_target_id is not None and (reference_index is not None or target_id is not None):
            raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE")
        try:
            matches = [
                fact for fact in parse_atomic_facts(note.content) if fact.locator == fact_locator
            ]
            if len(matches) != 1:
                raise AtomicFactError("Reference locator is absent or ambiguous")
            selected = matches[0]
            text = selected.text
            if target_ids is not None:
                if (
                    reference_index is None
                    or reference_index >= len(selected.references)
                    or target_id is not None
                    or inline_target_id is not None
                    or not isinstance(target_ids, list)
                    or len(target_ids) > 64
                    or any(not isinstance(member, str) or not member for member in target_ids)
                    or len(set(target_ids)) != len(target_ids)
                ):
                    raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE")
                anchor = selected.references[reference_index]
                if not anchor.group_id and (
                    anchor.target_id is not None or anchor.role != "pending_reference"
                ):
                    raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE")
                if anchor.group_id and anchor.role != "collection_member":
                    raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE")
                if not anchor.mention:
                    raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE")
                if target_ids:
                    self.notes.details(tuple(target_ids))
                group_id = anchor.group_id or f"manual:{request_id}"
                group_indexes = {
                    index
                    for index, ref in enumerate(selected.references)
                    if anchor.group_id and ref.group_id == anchor.group_id
                } or {reference_index}
                members = tuple(
                    replace(
                        anchor,
                        role="collection_member",
                        group_id=group_id,
                        target_id=member,
                        reason=None,
                        candidate_ids=(),
                    )
                    for member in target_ids
                ) or (
                    replace(
                        anchor,
                        role="collection_member",
                        group_id=group_id,
                        target_id=None,
                        candidate_ids=(),
                    ),
                )
                rows = []
                first = min(group_indexes)
                for index, ref in enumerate(selected.references):
                    if index == first:
                        rows.extend(members)
                    if index not in group_indexes:
                        rows.append(ref)
                references = tuple(rows)
            elif group_only and (
                inline_target_id is not None
                or reference_index is None
                or reference_index >= len(selected.references)
                or target_id is None
                or selected.references[reference_index].target_id is not None
                or selected.references[reference_index].group_id is not None
                or selected.references[reference_index].role not in {"pending_reference", "member"}
            ):
                raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE")
            elif inline_target_id is not None:
                text = self.notes.unlink_fact_target(text, inline_target_id)
                if text == selected.text:
                    raise AtomicFactError("Inline reference is absent")
                references = tuple(
                    ref for ref in selected.references if ref.target_id != inline_target_id
                )
            elif reference_index is None:
                if target_id is None or target_id == note_id:
                    raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE")
                self.notes.details((target_id,))[target_id]
                if any(ref.target_id == target_id for ref in selected.references):
                    references = selected.references
                elif self.notes.unlink_fact_target(text, target_id) != text:
                    references = selected.references
                else:
                    references = (
                        *selected.references,
                        FactReference(role="reference", mention=None, target_id=target_id),
                    )
            else:
                if reference_index >= len(selected.references):
                    raise AtomicFactError("Reference locator is absent or ambiguous")
                reference = selected.references[reference_index]
                if target_id is None:
                    references = tuple(
                        item
                        for index, item in enumerate(selected.references)
                        if index != reference_index
                    )
                else:
                    self.notes.details((target_id,))[target_id]
                    if target_id == note_id:
                        raise DirectNoteMutationError("FACT_REFERENCE_OWNER_LINK")
                    updated = replace(
                        reference,
                        role="reference"
                        if reference.role == "pending_reference"
                        else reference.role,
                        target_id=target_id,
                        reason=None,
                        candidate_ids=(),
                    )
                    references = tuple(
                        updated if index == reference_index else item
                        for index, item in enumerate(selected.references)
                    )
            body = replace_atomic_fact(note.content, selected, text, references=references)
        except DirectNoteMutationError:
            raise
        except (AtomicFactError, KeyError, ValueError) as error:
            raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE") from error
        return self._persist_fact_body(
            path=path,
            note_id=note_id,
            content=note.content,
            body=body,
            expected_revision=expected_revision,
            source_hash=source_hash,
            request_id=request_id,
            actor=actor,
            now=now,
        )

    def anchor_fact_span(
        self,
        *,
        note_id: str,
        fact_locator: str,
        mention: str,
        expected_revision: int,
        expected_source_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
        target_id: str | None = None,
        target_ids: list[str] | None = None,
        pending: bool = False,
        clear: bool = False,
    ) -> DirectNoteMutationResult:
        """Anchor or detach one exact fragment the user selected in a marked fact.

        Explicit user edit, no AI and no global alias: the visible wording never changes.
        One existing note becomes an inline link around the fragment; several notes become one
        manual group; ``pending`` keeps a grey reference without candidates; ``clear`` is the
        inverse of all three for that exact fragment. Only technical checks run here.
        """
        path, note, source_hash = self._load_current(
            note_id, expected_revision, expected_source_hash
        )
        modes = (target_id is not None, target_ids is not None, pending is True, clear is True)
        if sum(modes) != 1 or not isinstance(pending, bool) or not isinstance(clear, bool):
            raise DirectNoteMutationError("FACT_SPAN_UNAVAILABLE")
        try:
            matches = [
                fact for fact in parse_atomic_facts(note.content) if fact.locator == fact_locator
            ]
            if len(matches) != 1:
                raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE")
            selected = matches[0]
            text, references = selected.text, selected.references
            if clear:
                text, references = _detach_fact_span(text, references, mention)
            else:
                start, end = _locate_fact_span(text, references, mention)
                if target_id is not None:
                    if not isinstance(target_id, str) or not target_id:
                        raise DirectNoteMutationError("FACT_SPAN_UNAVAILABLE")
                    if target_id == note_id:
                        raise DirectNoteMutationError("FACT_REFERENCE_OWNER_LINK")
                    target_path, _, _ = self._read_current(target_id)
                    if (
                        any(ref.target_id == target_id for ref in references)
                        or self.notes.unlink_fact_target(text, target_id) != text
                    ):
                        raise DirectNoteMutationError("FACT_SPAN_TARGET_PRESENT")
                    link = f"[[{_wikilink_target(target_path)}|{mention}]]"
                    text = text[:start] + link + text[end:]
                elif target_ids is not None:
                    if (
                        not isinstance(target_ids, list)
                        or not 1 <= len(target_ids) <= 64
                        or any(not isinstance(member, str) or not member for member in target_ids)
                        or len(set(target_ids)) != len(target_ids)
                    ):
                        raise DirectNoteMutationError("FACT_SPAN_UNAVAILABLE")
                    if note_id in target_ids:
                        raise DirectNoteMutationError("FACT_REFERENCE_OWNER_LINK")
                    for member in target_ids:
                        self._read_current(member)
                    group_id = f"manual:{request_id}"
                    references = (
                        *references,
                        *(
                            FactReference(
                                role="collection_member",
                                mention=mention,
                                target_id=member,
                                group_id=group_id,
                            )
                            for member in target_ids
                        ),
                    )
                else:
                    references = (
                        *references,
                        FactReference(role="pending_reference", mention=mention, target_id=None),
                    )
            body = replace_atomic_fact(note.content, selected, text, references=references)
        except DirectNoteMutationError:
            raise
        except (AtomicFactError, KeyError, ValueError, ReferenceBindingError) as error:
            raise DirectNoteMutationError("FACT_SPAN_UNAVAILABLE") from error
        return self._persist_fact_body(
            path=path,
            note_id=note_id,
            content=note.content,
            body=body,
            expected_revision=expected_revision,
            source_hash=source_hash,
            request_id=request_id,
            actor=actor,
            now=now,
        )

    def insert_rich_block(
        self,
        *,
        note_id: str,
        block: Mapping[str, Any],
        expected_revision: int,
        expected_source_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
    ) -> DirectNoteMutationResult:
        """Add one block the person composed (text, card, visual, Iris snapshot, image, code).

        The block is written exactly as given after checking its technical shape; nothing is
        fetched, completed or rephrased. It goes at the end of the note's editorial content,
        before the history of facts (#187). Facts, links and properties stay as they are. The
        returned ``block_id`` lets the same person remove exactly this block (undo).
        """
        path, note, source_hash = self._load_current(
            note_id, expected_revision, expected_source_hash
        )
        text, block_id = rich_block_markdown(block, request_id)
        if _rich_block_span(note.content, block_id) is not None:
            raise DirectNoteMutationError("RICH_BLOCK_EXISTS")
        body = editorial.append_block(note.content, text)
        result = self._persist_fact_body(
            path=path,
            note_id=note_id,
            content=note.content,
            body=body,
            expected_revision=expected_revision,
            source_hash=source_hash,
            request_id=request_id,
            actor=actor,
            now=now,
        )
        return replace(result, operation="rich_block_added", details={"block_id": block_id})

    def remove_rich_block(
        self,
        *,
        note_id: str,
        block_id: str,
        expected_revision: int,
        expected_source_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
    ) -> DirectNoteMutationResult:
        """Remove exactly one previously inserted block by its ``block_id``; nothing else."""
        path, note, source_hash = self._load_current(
            note_id, expected_revision, expected_source_hash
        )
        span = _rich_block_span(note.content, block_id)
        if span is None:
            raise DirectNoteMutationError("RICH_BLOCK_UNAVAILABLE")
        # Removing the last block gives back the body as it was before that insert.
        before = note.content[: span[0]].rstrip("\n")
        after = note.content[span[1] :]
        if after.strip():
            body = f"{before}\n\n{after.lstrip(chr(10))}" if before else after.lstrip("\n")
        else:
            body = before + note.content[len(note.content.rstrip("\n")) :]
        result = self._persist_fact_body(
            path=path,
            note_id=note_id,
            content=note.content,
            body=body,
            expected_revision=expected_revision,
            source_hash=source_hash,
            request_id=request_id,
            actor=actor,
            now=now,
        )
        return replace(result, operation="rich_block_removed", details={"block_id": block_id})

    def edit_note_content(
        self,
        *,
        note_id: str,
        blocks: Sequence[Mapping[str, Any]],
        expected_revision: int,
        expected_source_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
    ) -> DirectNoteMutationResult:
        """Order and edit the note's editorial content; its history of facts never changes.

        ``blocks`` is the new content in order: ``{"keep": key}`` for an existing block (kept
        byte for byte) or ``{"text": markdown}`` for new or edited text (#187). One exact,
        revision-checked change, in the vault history like every other edit.
        """
        path, note, source_hash = self._load_current(
            note_id, expected_revision, expected_source_hash
        )

        def render_block(block: Mapping[str, Any], position: int) -> str:
            # A new block at its position (#187 notebook): the insert checks, a per-block id.
            markdown, _ = rich_block_markdown(block, f"{request_id}:{position}")
            return (
                self._bind_mentions(note_id, markdown) if block.get("kind") == "text" else markdown
            )

        try:
            body = editorial.rewrite(
                note.content,
                blocks,
                render_block=render_block,
                bind_text=lambda text: self._bind_mentions(note_id, text),
            )
        except editorial.EditorialError as error:
            raise DirectNoteMutationError(error.code) from error
        if body == note.content:
            raise DirectNoteMutationError("EDITORIAL_UNCHANGED")
        result = self._persist_fact_body(
            path=path,
            note_id=note_id,
            content=note.content,
            body=body,
            expected_revision=expected_revision,
            source_hash=source_hash,
            request_id=request_id,
            actor=actor,
            now=now,
        )
        return replace(result, operation="note_content_edited")

    def current_editorial(self, note_id: str) -> tuple[str, int, str]:
        """The note's editorial region exactly as stored, with its revision and source hash."""
        _path, note, source_hash = self._read_current(note_id)
        start, end = editorial.region(note.content)
        return note.content[start:end], int(note.metadata.get("revision", 1)), source_hash

    def restore_editorial(
        self,
        *,
        note_id: str,
        markdown: str,
        expected_revision: int,
        expected_source_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
    ) -> DirectNoteMutationResult:
        """Put back an earlier editorial region byte for byte (the undo of an agent's edit, #203).

        Only while the note is exactly as that edit left it (revision and hash): a later change
        is never overwritten. The history of facts is outside the region and never changes.
        """
        path, note, source_hash = self._load_current(
            note_id, expected_revision, expected_source_hash
        )
        if not isinstance(markdown, str) or "<!--" in markdown:
            raise DirectNoteMutationError("EDITORIAL_BLOCKS_INVALID")
        body = editorial.replace_region(note.content, markdown)
        if body == note.content:
            raise DirectNoteMutationError("EDITORIAL_UNCHANGED")
        result = self._persist_fact_body(
            path=path,
            note_id=note_id,
            content=note.content,
            body=body,
            expected_revision=expected_revision,
            source_hash=source_hash,
            request_id=request_id,
            actor=actor,
            now=now,
        )
        return replace(result, operation="note_content_restored")

    def _persist_fact_body(
        self,
        *,
        path: str,
        note_id: str,
        content: str,
        body: str,
        expected_revision: int,
        source_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
    ) -> DirectNoteMutationResult:
        """Write one edited fact body through the guarded update and its Git history."""
        history = self._begin_history(request_id) if body != content else None
        try:
            result = update_entity(
                self.repository,
                self.schema,
                path=path,
                expected_id=note_id,
                expected_revision=expected_revision,
                expected_source_hash=source_hash,
                set_metadata={},
                content=body,
                actor=actor,
                now=now,
            )
        except (EntityRevisionMismatchError, ConcurrentNoteUpdateError) as error:
            raise DirectNoteMutationError("STALE_NOTE") from error
        except (ValueError, NoteUnavailableError) as error:
            raise DirectNoteMutationError("FACT_REFERENCE_UNAVAILABLE") from error
        if result.operation is PersistenceOperation.NO_CHANGE:
            return DirectNoteMutationResult(
                "reference_unchanged", note_id, GitHistoryResult.disabled()
            )
        return DirectNoteMutationResult(
            "reference_updated", note_id, self._record_history(request_id, history, note_id)
        )

    def move_fact(
        self,
        *,
        source_note_id: str,
        destination_note_id: str,
        fact_locator: str,
        expected_source_revision: int,
        expected_source_hash: str,
        expected_destination_revision: int,
        expected_destination_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
    ) -> DirectNoteMutationResult:
        """Move one exact marked occurrence using the repository's durable transaction intent."""
        if source_note_id == destination_note_id:
            raise DirectNoteMutationError("MOVE_DESTINATION_MUST_DIFFER")
        source_path, source, _ = self._load_current(
            source_note_id, expected_source_revision, expected_source_hash
        )
        destination_path, destination, _ = self._load_current(
            destination_note_id, expected_destination_revision, expected_destination_hash
        )
        try:
            matches = [
                fact for fact in parse_atomic_facts(source.content) if fact.locator == fact_locator
            ]
            if len(matches) != 1:
                raise AtomicFactError("Move locator is absent or ambiguous")
            selected = matches[0]
            block = source.content[selected.start : selected.end]
            capture_heading = capture_heading_for_fact(source.content, selected)
            source_body = remove_atomic_fact(source.content, selected)
            if any(
                fact.request_id == selected.request_id and fact.ordinal == selected.ordinal
                for fact in parse_atomic_facts(destination.content)
            ):
                raise AtomicFactError("Destination already contains this fact provenance")
            destination_body = append_atomic_block(destination.content, block, capture_heading)
        except AtomicFactError as error:
            raise DirectNoteMutationError("FACT_UNAVAILABLE") from error
        provenance = normalize_actor_provenance(actor)
        source_metadata, destination_metadata = dict(source.metadata), dict(destination.metadata)
        for metadata in (source_metadata, destination_metadata):
            metadata.update(
                {
                    "updated_at": now,
                    "updated_by": provenance.copy(),
                    "revision": metadata["revision"] + 1,
                }
            )
        source_after, destination_after = (
            Note(source_metadata, source_body),
            Note(destination_metadata, destination_body),
        )
        validate_note(source_after, self.schema)
        validate_note(destination_after, self.schema)
        source_raw, destination_raw = (
            self.repository.read_text(source_path),
            self.repository.read_text(destination_path),
        )
        if not hmac.compare_digest(
            hashlib.sha256(source_raw.encode()).hexdigest(), expected_source_hash
        ) or not hmac.compare_digest(
            hashlib.sha256(destination_raw.encode()).hexdigest(), expected_destination_hash
        ):
            raise DirectNoteMutationError("STALE_NOTE")
        history = self._begin_history(request_id)
        self.repository.replace_text_batch(
            {
                source_path: (source_raw, serialize_note(source_after)),
                destination_path: (destination_raw, serialize_note(destination_after)),
            }
        )
        return DirectNoteMutationResult(
            "fact_moved",
            destination_note_id,
            self._record_history(request_id, history, source_note_id, destination_note_id),
        )

    def create_note_for_reference(
        self,
        *,
        note_id: str,
        fact_locator: str,
        reference_index: int,
        new_type: str,
        new_name: str,
        expected_revision: int,
        expected_source_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
    ) -> DirectNoteMutationResult:
        """Create a new note for one pending fact reference and point the reference at it.

        The person confirmed the name and type (Edgar, 25/12/2026). Both files change in one
        durable transaction: the new note (name and type only, empty body) and the source fact's
        reference. Homonyms are allowed: nothing is deduplicated by name. The fact is not copied.
        """
        path, note, source_hash = self._load_current(
            note_id, expected_revision, expected_source_hash
        )
        name = new_name.strip() if isinstance(new_name, str) else ""
        type_definition = next(
            (
                item
                for item in self.schema.get("types", ())
                if isinstance(item, Mapping) and item.get("id") == new_type
            ),
            None,
        )
        if (
            not name
            or len(name) > 200
            or type_definition is None
            or type_definition.get("managed_by")
            or isinstance(reference_index, bool)
            or not isinstance(reference_index, int)
            or reference_index < 0
        ):
            raise DirectNoteMutationError("NEW_NOTE_INVALID")
        stable_id = str(uuid4())
        new_path = f"{_safe_creation_name(name)} - {stable_id}.md"
        body, previous_reference = bind_pending_reference(
            note.content, fact_locator, reference_index, stable_id
        )
        provenance = normalize_actor_provenance(actor)
        created = Note(
            {
                "id": stable_id,
                "name": name,
                "type": new_type,
                "created_at": now,
                "updated_at": now,
                "created_by": provenance,
                "updated_by": provenance.copy(),
                "revision": 1,
                "schema_version": self.schema["schema_version"],
            },
            "",
        )
        source_metadata = dict(note.metadata)
        source_metadata.update(
            {"updated_at": now, "updated_by": provenance.copy(), "revision": expected_revision + 1}
        )
        source_after = Note(source_metadata, body)
        try:
            validate_note(created, self.schema)
            validate_note(source_after, self.schema)
        except (NoteValidationError, ValueError) as error:
            raise DirectNoteMutationError("NEW_NOTE_INVALID") from error
        source_raw = self.repository.read_text(path)
        if not hmac.compare_digest(hashlib.sha256(source_raw.encode()).hexdigest(), source_hash):
            raise DirectNoteMutationError("STALE_NOTE")
        history = self._begin_history(request_id)
        self.repository.replace_text_batch(
            {
                path: (source_raw, serialize_note(source_after)),
                new_path: (None, serialize_note(created)),
            }
        )
        return DirectNoteMutationResult(
            "note_created_for_reference",
            stable_id,
            self._record_history(request_id, history, note_id, stable_id),
            {
                "source_note_id": note_id,
                "created": {"id": stable_id, "name": name, "type": new_type},
                # What «undo» restores: the pending reference exactly as it was.
                "previous_reference": previous_reference,
            },
        )

    def undo_create_note_for_reference(
        self,
        *,
        note_id: str,
        fact_locator: str,
        reference_index: int,
        created_note_id: str,
        previous_reference: Mapping[str, Any],
        expected_revision: int,
        expected_source_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
    ) -> DirectNoteMutationResult:
        """Undo a creation while nothing changed since: the reference is pending again, with its
        earlier candidates, and the new note is soft-deleted, in one transaction. Otherwise refuse."""
        path, note, source_hash = self._load_current(
            note_id, expected_revision, expected_source_hash
        )
        created_path, created, created_hash = self._read_current(created_note_id)
        candidates = (
            previous_reference.get("candidate_ids")
            if isinstance(previous_reference, Mapping)
            else None
        )
        reason = (
            previous_reference.get("reason") if isinstance(previous_reference, Mapping) else None
        )
        role = previous_reference.get("role") if isinstance(previous_reference, Mapping) else None
        if (
            created.metadata.get("revision") != 1
            or created.content.strip()
            or not isinstance(candidates, list)
            or len(candidates) > 16
            or any(
                not isinstance(item, str) or not item or item == created_note_id
                for item in candidates
            )
            or (reason is not None and (not isinstance(reason, str) or len(reason) > 200))
            or not isinstance(role, str)
            or not role
            or len(role) > 64
            or isinstance(reference_index, bool)
            or not isinstance(reference_index, int)
        ):
            raise DirectNoteMutationError("UNDO_UNAVAILABLE")
        try:
            matches = [
                fact for fact in parse_atomic_facts(note.content) if fact.locator == fact_locator
            ]
            if len(matches) != 1 or not 0 <= reference_index < len(matches[0].references):
                raise AtomicFactError("Reference locator is absent or ambiguous")
            selected = matches[0]
            reference = selected.references[reference_index]
            if reference.target_id != created_note_id or reference.role != (
                "reference" if role == "pending_reference" else role
            ):
                raise DirectNoteMutationError("UNDO_UNAVAILABLE")
            restored = replace(
                reference,
                role=role,
                target_id=None,
                reason=reason,
                candidate_ids=tuple(candidates),
            )
            references = tuple(
                restored if index == reference_index else item
                for index, item in enumerate(selected.references)
            )
            body = replace_atomic_fact(note.content, selected, selected.text, references=references)
        except DirectNoteMutationError:
            raise
        except (AtomicFactError, ValueError) as error:
            raise DirectNoteMutationError("UNDO_UNAVAILABLE") from error
        provenance = normalize_actor_provenance(actor)
        source_metadata = dict(note.metadata)
        source_metadata.update(
            {"updated_at": now, "updated_by": provenance.copy(), "revision": expected_revision + 1}
        )
        created_metadata = dict(created.metadata)
        created_metadata.update(
            {"deleted": True, "updated_at": now, "updated_by": provenance.copy(), "revision": 2}
        )
        source_after = Note(source_metadata, body)
        created_after = Note(created_metadata, created.content)
        validate_note(source_after, self.schema)
        validate_note(created_after, self.schema)
        source_raw = self.repository.read_text(path)
        created_raw = self.repository.read_text(created_path)
        if not hmac.compare_digest(
            hashlib.sha256(source_raw.encode()).hexdigest(), source_hash
        ) or not hmac.compare_digest(
            hashlib.sha256(created_raw.encode()).hexdigest(), created_hash
        ):
            raise DirectNoteMutationError("STALE_NOTE")
        history = self._begin_history(request_id)
        self.repository.replace_text_batch(
            {
                path: (source_raw, serialize_note(source_after)),
                created_path: (created_raw, serialize_note(created_after)),
            }
        )
        return DirectNoteMutationResult(
            "note_creation_undone",
            note_id,
            self._record_history(request_id, history, note_id, created_note_id),
        )

    def undo_reference_creation(
        self,
        *,
        record: Mapping[str, Any],
        request_id: str,
        actor: ActorInput,
        now: str,
    ) -> DirectNoteMutationResult:
        """Undo a WRITE that created the note for a confirmed reference (26/12/2026), exactly.

        ``record`` is what that write changed, kept by the runtime: every note must still be as
        the write left it, or nothing changes. Earlier notes get their earlier content back with
        a new revision; the created note is soft-deleted (its ID and text stay). One transaction.
        """
        changes = record.get("changes") if isinstance(record, Mapping) else None
        created_id = record.get("created_note_id") if isinstance(record, Mapping) else None
        if (
            not isinstance(changes, Mapping)
            or not 2 <= len(changes) <= 64
            or not isinstance(created_id, str)
            or not created_id
        ):
            raise DirectNoteMutationError("UNDO_UNAVAILABLE")
        provenance = normalize_actor_provenance(actor)
        transaction: dict[str, tuple[str | None, str]] = {}
        created_seen = False
        for path, images in changes.items():
            if (
                not isinstance(path, str)
                or not isinstance(images, (list, tuple))
                or len(images) != 2
                or not (images[0] is None or isinstance(images[0], str))
                or not isinstance(images[1], str)
            ):
                raise DirectNoteMutationError("UNDO_UNAVAILABLE")
            before, after = images
            try:
                current = self.repository.read_text(path)
            except Exception as error:
                raise DirectNoteMutationError("UNDO_UNAVAILABLE") from error
            if not hmac.compare_digest(current.encode(), after.encode()):
                raise DirectNoteMutationError("UNDO_UNAVAILABLE")
            now_note = parse_note(current)
            revision = int(now_note.metadata.get("revision", 1)) + 1
            if before is None:
                if now_note.metadata.get("id") != created_id:
                    raise DirectNoteMutationError("UNDO_UNAVAILABLE")
                created_seen = True
                metadata = dict(now_note.metadata)
                metadata["deleted"] = True
                restored = Note(metadata, now_note.content)
            else:
                earlier = parse_note(before)
                metadata = dict(earlier.metadata)
                restored = Note(metadata, earlier.content)
            restored.metadata.update(
                {"revision": revision, "updated_at": now, "updated_by": provenance.copy()}
            )
            try:
                validate_note(restored, self.schema)
            except (NoteValidationError, ValueError) as error:
                raise DirectNoteMutationError("UNDO_UNAVAILABLE") from error
            transaction[path] = (current, serialize_note(restored))
        if not created_seen:
            raise DirectNoteMutationError("UNDO_UNAVAILABLE")
        history = self._begin_history(request_id)
        self.repository.replace_text_batch(transaction)
        source_id = record.get("source_note_id")
        return DirectNoteMutationResult(
            "reference_creation_undone",
            source_id if isinstance(source_id, str) else created_id,
            self._record_history(
                request_id,
                history,
                *([source_id, created_id] if isinstance(source_id, str) else [created_id]),
            ),
            {"created_note_id": created_id},
        )

    def delete_note(
        self,
        *,
        note_id: str,
        expected_revision: int,
        expected_source_hash: str,
        request_id: str,
        actor: ActorInput,
        now: str,
    ) -> DirectNoteMutationResult:
        """Soft-delete one current note while preserving its canonical references."""
        path, note, source_hash = self._load_current(
            note_id, expected_revision, expected_source_hash
        )
        if self.self_binding_repository is not None:
            try:
                bound = self.self_binding_repository.is_bound_person(note_id)
            except SelfBindingError as error:
                raise DirectNoteMutationError("SELF_BINDING_UNAVAILABLE") from error
            if bound:
                raise DirectNoteMutationError("SELF_NOTE_PROTECTED")
        unit = KnowledgeUnit(
            SelectionCriteria(
                note.metadata["name"], note.metadata["name"], note.metadata["type"], (), None
            ),
            "delete",
            (),
            (),
            (),
            (),
            "one",
        )
        history = self._begin_history(request_id)
        try:
            result = materialize_delete(
                unit,
                WriteTargetDecision(WriteTargetOutcome.UPDATE, existing_note_id=note_id),
                repository=self.repository,
                schema=self.schema,
                actor=actor,
                now=now,
            )
        except (MaterializationError, ValueError) as error:
            raise DirectNoteMutationError("NOTE_UNAVAILABLE") from error
        if result.operation is not PersistenceOperation.DELETED:
            raise DirectNoteMutationError("NOTE_UNAVAILABLE")
        return DirectNoteMutationResult(
            "note_deleted", note_id, self._record_history(request_id, history, note_id)
        )

    def _load_current(
        self, note_id: str, expected_revision: int, expected_source_hash: str
    ) -> tuple[str, Any, str]:
        """Re-read and validate the selected active note and all stale-write tokens."""
        if (
            not isinstance(note_id, str)
            or not note_id
            or not isinstance(expected_revision, int)
            or isinstance(expected_revision, bool)
            or expected_revision < 1
        ):
            raise DirectNoteMutationError("STALE_NOTE")
        if (
            not isinstance(expected_source_hash, str)
            or len(expected_source_hash) != 64
            or any(character not in "0123456789abcdef" for character in expected_source_hash)
        ):
            raise DirectNoteMutationError("STALE_NOTE")
        path, note, source_hash = self._read_current(note_id)
        if note.metadata.get("revision") != expected_revision or not hmac.compare_digest(
            source_hash, expected_source_hash
        ):
            raise DirectNoteMutationError("STALE_NOTE")
        return path, note, source_hash

    def current_tokens(self, note_id: str) -> tuple[int, str, str]:
        """Read revision, hash and canonical type of an already selected active note."""
        _, note, source_hash = self._read_current(note_id)
        return note.metadata["revision"], source_hash, note.metadata["type"]

    def _bind_mentions(self, note_id: str, text: str) -> str:
        """Turn each chosen mention ``[[@<note id>|label]]`` into the stable wikilink Core writes
        for fact references, ``[[path|label]]`` (#187 «@» mentions). Only a note the person picked
        from the notes selector: the id must ground in one active note other than this one.
        """

        def bind(match: re.Match[str]) -> str:
            target_id, label = match.group(1), match.group(2).strip()
            if target_id == note_id or not label:
                raise DirectNoteMutationError("EDITORIAL_MENTION_UNAVAILABLE")
            try:
                target_path, _, _ = self._read_current(target_id)
            except DirectNoteMutationError as error:
                raise DirectNoteMutationError("EDITORIAL_MENTION_UNAVAILABLE") from error
            return f"[[{_wikilink_target(target_path)}|{label}]]"

        return _EDITORIAL_MENTION.sub(bind, text)

    def _read_current(self, note_id: str) -> tuple[str, Any, str]:
        """Ground a selected identity in one unique active canonical note."""
        try:
            matches = self.notes._grounded_notes_by_id((note_id,))
        except NotesQueryError as error:
            raise DirectNoteMutationError("NOTE_UNAVAILABLE") from error
        if len(matches) != 1:
            raise DirectNoteMutationError("NOTE_UNAVAILABLE")
        path, note, source_hash = matches[0]
        if note.metadata.get("deleted") is True:
            raise DirectNoteMutationError("NOTE_UNAVAILABLE")
        return path, note, source_hash

    def _begin_history(self, request_id: str) -> object | None:
        """Begin existing request-correlated history without making history a mutation authority."""
        if self.history is None:
            return None
        try:
            return self.history.begin(request_id)
        except Exception:
            return None

    def _record_history(
        self, request_id: str, snapshot: object | None, *note_ids: str
    ) -> GitHistoryResult:
        """Record the same affected-note Git evidence used by normal Core writes."""
        if self.history is None:
            return GitHistoryResult.disabled()
        if snapshot is None:
            return GitHistoryResult(HistoryStatus.FAILED, reason="history snapshot failed")
        try:
            return self.history.record(
                request_id=request_id,
                snapshot=snapshot,
                affected_stable_note_ids=note_ids,
                repository=self.repository,
                schema=self.schema,
            )
        except Exception:
            return GitHistoryResult(HistoryStatus.FAILED, reason="history record failed")
