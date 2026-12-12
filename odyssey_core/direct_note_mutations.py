"""Bounded direct Notes mutations that reuse canonical Core materialization."""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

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
from odyssey_core.note_queries import NotesQueryError, NotesQueryService
from odyssey_core.notes import (
    Note,
    NoteFormatError,
    serialize_note,
    validate_note,
    validate_note_references,
)
from odyssey_core.notes.validation import NoteValidationError, validate_field_value
from odyssey_core.persistence import (
    ActorInput,
    EntityRevisionMismatchError,
    PersistenceOperation,
    normalize_actor_provenance,
    update_entity,
)
from odyssey_core.request_planning import KnowledgeUnit, SelectionCriteria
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
            allowed.update(
                {field_id: definition for field_id, definition in property_definitions.items()}
            )
            if any(
                not isinstance(field_id, str) or field_id not in allowed for field_id in changes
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
