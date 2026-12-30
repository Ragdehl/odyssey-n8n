"""Deterministic CREATE and bounded-writer UPDATE materialization."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from odyssey_core.atomic_facts import (
    append_atomic_facts,
    find_unique_atomic_fact,
    normalize_atomic_fact,
    parse_atomic_facts,
    remove_atomic_fact,
    render_atomic_facts,
)
from odyssey_core.fact_selection import AtomicFactSelector, FactCandidate, validate_fact_selection
from odyssey_core.notes import Note, parse_note, validate_note, validate_note_references
from odyssey_core.observability import normalize_provider_usage
from odyssey_core.persistence import (
    ActorInput,
    EntityPersistenceResult,
    PersistenceOperation,
    create_entity,
    migrate_entity,
    normalize_actor_provenance,
    soft_delete_entity,
    update_entity,
)
from odyssey_core.reference_binding import (
    ReferenceBindingError,
    required_bound_wikilinks,
    validate_rendered_facts,
)
from odyssey_core.reference_preflight import UnitTargetPreflight
from odyssey_core.request_planning import KnowledgeUnit, PropertyChange, TagChange
from odyssey_core.schema_types import activate_written_facets
from odyssey_core.storage import VaultRepository
from odyssey_core.temporal import (
    CalendarDayCollisionError,
    CalendarDayRepository,
    TemporalValueError,
    calendar_day_id,
    calendar_day_path,
    materialize_calendar_day_links,
    normalize_iso_date,
)
from odyssey_core.write_target import WriteTargetDecision, WriteTargetOutcome

WRITER_MODEL = "gpt-5.6-luna"
WRITER_REASONING_EFFORT = "medium"
WRITER_CONTEXT_MODE = "FULL_NOTE"
WRITER_MAX_OUTPUT_TOKENS = 1024
_WRITER_INSTRUCTIONS = (
    "You are Odyssey's bounded Markdown writer. You receive already-interpreted facts and a fixed "
    "UPDATE intent. Do not resolve identity, choose a note ID or path, add metadata, properties, "
    "tags, dates, URLs, or facts not supplied. Supplied facts may contain Core-bound wikilinks: "
    "preserve their exact targets and display text, do not invent additional wikilinks, and do not "
    "resolve or alter link identity. Return the smallest faithful bounded "
    "operations against the supplied current Markdown body. Every old span must be exact. Do not "
    "rewrite the whole body. Use NO_CHANGE only when the requested state already holds: for "
    "record/amend, every supplied assertion is already represented; for remove, the supplied "
    "content is absent. When remove intent supplies content that is present, REMOVE its exact "
    "span. NO_CHANGE must be the only operation. For record intent, use only NO_CHANGE or APPEND; "
    "never replace or remove existing content. For amend intent, use APPEND for a new assertion, "
    "REPLACE to substitute an exact old assertion with the supplied correction, or REMOVE only "
    "when the supplied correction explicitly negates or removes that assertion. For remove "
    "intent, use only NO_CHANGE or REMOVE of exact supplied content. A note body may omit its "
    "canonical subject because the note itself supplies that subject. When matching a supplied "
    "assertion to existing body text, account for that implicit note subject while preserving the "
    "assertion's meaning; remove only the exact matching span. Preserve unrelated information. "
    "For record/amend, do not drop a supplied bound wikilink while "
    "representing its fact; an explicit remove may remove that fact. Return only the requested "
    "Structured Outputs object."
)


class MaterializationError(RuntimeError):
    """Indicate that a resolved UPDATE cannot be safely materialized or persisted."""


class WriterProviderError(MaterializationError):
    """Indicate that the bounded writer could not provide a usable response."""


class WriterOutputError(MaterializationError):
    """Indicate malformed, unsafe, or conflicting bounded writer operations."""


def _materialize_new_calendar_links(
    content: str,
    *,
    previous_content: str = "",
    repository: VaultRepository,
    schema: dict[str, Any],
    actor: ActorInput,
    now: str,
) -> None:
    """Materialize newly introduced deterministic Day targets before committing their source link."""
    try:
        materialize_calendar_day_links(
            content,
            previous_markdown=previous_content,
            repository=repository,
            schema=schema,
            actor=actor,
            now=now,
        )
    except (CalendarDayCollisionError, TemporalValueError, ValueError, OSError) as error:
        raise MaterializationError("Calendar Day link materialization failed") from error


def _is_calendar_managed_type(schema: dict[str, Any], type_id: str) -> bool:
    """Return whether the active schema delegates this canonical type to Calendar."""
    return any(
        isinstance(item, dict)
        and item.get("id") == type_id
        and item.get("managed_by") == "calendar"
        for item in schema.get("types", ())
    )


def _validate_request_atomic_facts_preserved(before: str, after: str, request_id: str) -> None:
    """Reject bounded edits that alter facts already materialized by this request."""
    try:
        before_facts = tuple(
            sorted(
                (fact.ordinal, fact.text)
                for fact in parse_atomic_facts(before)
                if fact.request_id == request_id
            )
        )
        after_facts = tuple(
            sorted(
                (fact.ordinal, fact.text)
                for fact in parse_atomic_facts(after)
                if fact.request_id == request_id
            )
        )
    except ValueError as error:
        raise MaterializationError("Current request atomic facts are malformed") from error
    if after_facts != before_facts:
        raise MaterializationError("Bounded edit changed a fact from the current request")


def materialize_create(
    unit: KnowledgeUnit,
    preflight: UnitTargetPreflight,
    *,
    unit_index: int,
    repository: VaultRepository,
    schema: dict[str, Any],
    actor: ActorInput,
    now: str,
    rendered_facts: tuple[str, ...] | None = None,
    request_id: str | None = None,
    fact_ordinals: tuple[int, ...] | None = None,
    before_effect: Callable[[], bool] | None = None,
) -> EntityPersistenceResult:
    """Materialize one preflight-authorized CREATE without semantic rendering.

    Args:
        unit: Validated record unit containing canonical mutations and prepared facts.
        preflight: Matching Phase 16.5B CREATE identity and path allocation.
        unit_index: Ordered WriteAction index of ``unit``; must match ``preflight.unit_index``.
        repository: Authoritative Markdown repository.
        schema: Active canonical note schema.
        actor: Application identity recorded by Phase 12 persistence.
        now: Explicit canonical lifecycle timestamp.
        rendered_facts: Phase 16.5C facts, required when the unit has references.

    Returns:
        The one Phase 12 CREATE persistence result at revision 1.

    Raises:
        MaterializationError: If the unit, preflight, references, metadata, or body is unsafe.
        NoteValidationError: If the staged note cannot satisfy the canonical schema.
        EntityAlreadyExistsError: If the preallocated ID already exists.
        NoteAlreadyExistsError: If the preallocated path is occupied.
    """
    _validate_create_preconditions(unit, preflight, unit_index)
    if unit.references and rendered_facts is None:
        raise MaterializationError("References require safe pre-writer rendered_facts")
    if rendered_facts is not None:
        try:
            validate_rendered_facts(unit, rendered_facts)
        except ReferenceBindingError as error:
            raise MaterializationError("Rendered facts do not match the KnowledgeUnit") from error

    prepared_facts = rendered_facts if rendered_facts is not None else unit.facts
    references_by_fact = unit.fact_references_by_fact or None
    if references_by_fact and request_id is None:
        raise MaterializationError("Fact reference metadata requires atomic request identity")
    if any("{{ref:" in fact for fact in prepared_facts):
        raise MaterializationError("Raw reference markers cannot reach CREATE persistence")
    metadata = _stage_create_metadata(unit, preflight)
    facets = activate_written_facets(
        _type_definition(schema, unit.target.type), metadata.get("facets"), metadata
    )
    if facets is not None:
        metadata["facets"] = facets
    managed_definition = next(
        (
            item
            for item in schema.get("types", ())
            if isinstance(item, dict) and item.get("id") == unit.target.type
        ),
        None,
    )
    calendar_managed_target = (
        managed_definition is not None and managed_definition.get("managed_by") == "calendar"
    )
    if calendar_managed_target:
        try:
            day_date = normalize_iso_date(unit.target.query)
            day = CalendarDayRepository(repository, schema).resolve(day_date)
        except (CalendarDayCollisionError, TypeError, ValueError) as error:
            raise MaterializationError("Calendar Day target cannot be revalidated") from error
        if (
            day.materialized
            or preflight.stable_id != calendar_day_id(day_date)
            or preflight.path != calendar_day_path(day_date)
            or preflight.canonical_name != day_date
        ):
            raise MaterializationError("Calendar Day CREATE identity changed after preflight")
        metadata["name"] = day_date
        metadata["date"] = day_date
    content = (
        render_atomic_facts(
            prepared_facts,
            request_id,
            fact_ordinals or (),
            now,
            capture_heading=not calendar_managed_target,
            references_by_fact=references_by_fact,
        )
        if request_id is not None and prepared_facts
        else "\n".join(prepared_facts)
    )
    _validate_create_candidate(
        metadata, content, preflight.stable_id or "", actor, now, schema, repository
    )
    if before_effect is not None and not before_effect():
        raise MaterializationCancelled("cancelled before canonical mutation")
    _materialize_new_calendar_links(
        content, repository=repository, schema=schema, actor=actor, now=now
    )
    if calendar_managed_target:
        try:
            CalendarDayRepository(repository, schema).ensure_directory()
        except (CalendarDayCollisionError, OSError, ValueError) as error:
            raise MaterializationError(
                "Calendar Day directory cannot be prepared safely"
            ) from error
    return create_entity(
        repository,
        schema,
        path=preflight.path or "",
        entity_id=preflight.stable_id or "",
        metadata=metadata,
        content=content,
        actor=actor,
        now=now,
    )


def _validate_create_preconditions(
    unit: KnowledgeUnit, preflight: UnitTargetPreflight, unit_index: int
) -> None:
    """Validate the immutable CREATE hand-off without resolving or allocating anything."""
    if not isinstance(unit, KnowledgeUnit):
        raise MaterializationError("CREATE materialization requires a KnowledgeUnit")
    if unit.intent != "record":
        raise MaterializationError("CREATE materialization requires record intent")
    if not isinstance(preflight, UnitTargetPreflight):
        raise MaterializationError("CREATE materialization requires target preflight")
    if not isinstance(unit_index, int) or isinstance(unit_index, bool) or unit_index < 0:
        raise MaterializationError("CREATE materialization requires a non-negative unit index")
    if preflight.unit_index != unit_index:
        raise MaterializationError("CREATE preflight unit_index does not match the KnowledgeUnit")
    if preflight.outcome is not WriteTargetOutcome.CREATE:
        raise MaterializationError("CREATE materialization requires CREATE preflight")
    if not isinstance(unit.target.type, str) or not unit.target.type.strip():
        raise MaterializationError("CREATE target requires a canonical type")
    if not isinstance(preflight.stable_id, str) or not preflight.stable_id.strip():
        raise MaterializationError("CREATE preflight requires a preallocated stable ID")
    if not isinstance(preflight.canonical_name, str) or not preflight.canonical_name.strip():
        raise MaterializationError("CREATE preflight requires a canonical name")
    if (
        not isinstance(preflight.path, str)
        or not preflight.path
        or preflight.path.startswith(("/", "\\"))
        or "\\" in preflight.path
        or any(part in {"", ".", ".."} for part in preflight.path.split("/"))
        or not preflight.path.endswith(".md")
    ):
        raise MaterializationError("CREATE preflight requires a safe Markdown path")


def _stage_create_metadata(unit: KnowledgeUnit, preflight: UnitTargetPreflight) -> dict[str, Any]:
    """Stage canonical CREATE metadata from empty domain state and explicit mutations."""
    metadata: dict[str, Any] = {
        "name": preflight.canonical_name,
        "type": unit.target.type,
    }
    member_fields: set[str] = set()
    scalar_fields: set[str] = set()
    for change in unit.properties:
        if not isinstance(change, PropertyChange) or change.field in {"name", "type", "tags"}:
            raise MaterializationError("CREATE property mutation is not canonical")
        is_member_change = change.op in {"add_member", "remove_member"}
        if (is_member_change and change.field in scalar_fields) or (
            not is_member_change and change.field in member_fields
        ):
            raise MaterializationError("Conflicting CREATE property mutations")
        (member_fields if is_member_change else scalar_fields).add(change.field)
        if change.op == "set":
            metadata[change.field] = change.value
        elif change.op == "add_member":
            current = list(metadata.get(change.field, []))
            if change.value not in current:
                current.append(change.value)
            metadata[change.field] = current
        elif change.op == "remove_member":
            was_present = change.field in metadata
            current = [item for item in metadata.get(change.field, []) if item != change.value]
            if current or was_present:
                metadata[change.field] = current
        elif change.op == "remove":
            metadata.pop(change.field, None)
        else:
            raise MaterializationError("KnowledgeUnit property mutation is invalid")
    tags: list[str] = []
    for change in unit.tag_changes:
        if not isinstance(change, TagChange):
            raise MaterializationError("CREATE tag mutation is invalid")
        if change.op == "add":
            if change.value not in tags:
                tags.append(change.value)
        elif change.op == "remove":
            tags = [tag for tag in tags if tag != change.value]
        else:
            raise MaterializationError("CREATE tag mutation is invalid")
    if tags:
        metadata["tags"] = tags

    return metadata


def _validate_create_candidate(
    metadata: dict[str, Any],
    content: str,
    entity_id: str,
    actor: ActorInput,
    now: str,
    schema: dict[str, Any],
    repository: VaultRepository,
) -> None:
    """Validate the complete staged CREATE note before invoking persistence."""
    lifecycle = {
        "id": entity_id,
        "created_at": now,
        "updated_at": now,
        "created_by": normalize_actor_provenance(actor),
        "updated_by": normalize_actor_provenance(actor),
        "revision": 1,
        "schema_version": schema.get("schema_version"),
    }
    candidate = Note(metadata={**metadata, **lifecycle}, content=content)
    validate_note(candidate, schema)
    _validate_repository_references(candidate, schema, repository)


@dataclass(frozen=True, slots=True)
class WriterRequest:
    """Describe full authoritative context for one bounded writer call."""

    note_id: str
    note_type: str
    intent: str
    facts: tuple[str, ...]
    current_body: str
    note_name: str = ""


@dataclass(frozen=True, slots=True)
class WriterOperation:
    """Represent one validated bounded mutation of an authoritative Markdown body."""

    op: str
    text: str | None = None
    old: str | None = None
    new: str | None = None


class BoundedNoteWriter(Protocol):
    """Define the injected provider boundary for one full-note bounded UPDATE decision."""

    def write(self, request: WriterRequest) -> object:
        """Return untrusted structured writer output for one supplied full-note request."""


class OpenAILunaWriter:
    """Call the selected Luna-medium Responses API writer policy once per request."""

    def __init__(self, *, timeout_seconds: float = 120.0) -> None:
        """Configure the bounded writer transport timeout.

        Args:
            timeout_seconds: Maximum time to wait for one Responses API call.
        """
        self.timeout_seconds = timeout_seconds
        self.model = WRITER_MODEL
        self.reasoning_effort = WRITER_REASONING_EFFORT
        self.last_usage: dict[str, int] | None = None
        self.last_call = False

    def write(self, request: WriterRequest) -> object:
        """Call Luna with full authoritative context and return unvalidated JSON.

        Args:
            request: Already-resolved target and remaining free-text facts.

        Raises:
            WriterProviderError: If credentials, transport, response state, or JSON are unusable.
        """
        api_key = os.environ.get("OPENAI_API_KEY")
        if not api_key:
            raise WriterProviderError("OPENAI_API_KEY is required for the bounded writer")
        self.last_call = True
        self.last_usage = None
        http_request = urllib.request.Request(
            "https://api.openai.com/v1/responses",
            data=json.dumps(build_openai_writer_payload(request), ensure_ascii=False).encode(
                "utf-8"
            ),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(http_request, timeout=self.timeout_seconds) as response:
                response_body = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as error:
            raise WriterProviderError("OpenAI bounded writer request failed") from error
        if not isinstance(response_body, dict):
            raise WriterProviderError("OpenAI bounded writer response was not an object")
        if response_body.get("status") != "completed":
            raise WriterProviderError("OpenAI bounded writer response did not complete")
        self.last_usage = normalize_provider_usage(response_body)
        try:
            output = json.loads(_response_output_text(response_body))
        except (TypeError, json.JSONDecodeError) as error:
            raise WriterProviderError("OpenAI bounded writer output was not valid JSON") from error
        if not isinstance(output, dict):
            raise WriterProviderError("OpenAI bounded writer output was not a JSON object")
        return output


def build_openai_writer_payload(request: WriterRequest) -> dict[str, Any]:
    """Build the strict no-storage Responses payload for the selected writer policy.

    Args:
        request: Full authoritative note context and remaining facts to reconcile.

    Returns:
        JSON-compatible Luna/medium Structured Outputs payload.
    """
    return {
        "model": WRITER_MODEL,
        "max_output_tokens": WRITER_MAX_OUTPUT_TOKENS,
        "store": False,
        "reasoning": {"effort": WRITER_REASONING_EFFORT},
        "input": [
            {"role": "system", "content": _WRITER_INSTRUCTIONS},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "mode": "UPDATE",
                        "canonical_note_id": request.note_id,
                        "canonical_note_name": request.note_name,
                        "canonical_note_type": request.note_type,
                        "write_intent": request.intent,
                        "facts": list(request.facts),
                        "current_authoritative_markdown_body": request.current_body,
                    },
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            },
        ],
        "text": {
            "format": {
                "type": "json_schema",
                "name": "odyssey_bounded_update",
                "strict": True,
                "schema": writer_output_json_schema(),
            }
        },
    }


def writer_output_json_schema() -> dict[str, Any]:
    """Return the provider-compatible closed schema for UPDATE-only bounded operations."""
    operation = {
        "type": "object",
        "properties": {
            "op": {"type": "string", "enum": ["NO_CHANGE", "APPEND", "REPLACE", "REMOVE"]},
            "text": {"type": ["string", "null"]},
            "old": {"type": ["string", "null"]},
            "new": {"type": ["string", "null"]},
        },
        "required": ["op", "text", "old", "new"],
        "additionalProperties": False,
    }
    return {
        "type": "object",
        "properties": {"operations": {"type": "array", "minItems": 1, "items": operation}},
        "required": ["operations"],
        "additionalProperties": False,
    }


def materialize_update(
    unit: KnowledgeUnit,
    decision: WriteTargetDecision,
    *,
    repository: VaultRepository,
    schema: dict[str, Any],
    actor: ActorInput,
    now: str,
    writer: BoundedNoteWriter | None = None,
    rendered_facts: tuple[str, ...] | None = None,
    request_id: str | None = None,
    fact_ordinals: tuple[int, ...] | None = None,
    fact_selector: AtomicFactSelector | None = None,
    writer_output_observer: Callable[[str], None] | None = None,
    before_effect: Callable[[], bool] | None = None,
) -> EntityPersistenceResult:
    """Materialize one resolved existing-note UPDATE with one guarded persistence operation.

    Args:
        unit: Validated Phase 15 properties, tags, and free-text facts.
        decision: Phase 16.1 decision identifying the existing target.
        repository: Authoritative Markdown repository.
        schema: Active canonical note schema.
        actor: Application identity recorded by Phase 12 persistence.
        now: Explicit canonical lifecycle timestamp.
        writer: Injected writer required only for remaining non-duplicate facts.
        rendered_facts: Core-rendered facts from Phase 16.5C. Required when references exist.

    Returns:
        The one Phase 12 persistence result.

    Raises:
        MaterializationError: If target or staged mutation is unsafe.
        WriterProviderError: If the injected writer fails.
        WriterOutputError: If bounded operations cannot safely apply.
    """
    if unit.references and rendered_facts is None:
        raise MaterializationError("References require safe pre-writer rendered_facts")
    if rendered_facts is not None:
        try:
            validate_rendered_facts(unit, rendered_facts)
        except ReferenceBindingError as error:
            raise MaterializationError("Rendered facts do not match the KnowledgeUnit") from error
    if unit.intent == "delete":
        raise MaterializationError("Whole-note delete materialization is not implemented")
    path, existing = _load_existing_target(repository, schema, decision)
    set_metadata, remove_metadata = _stage_structured_mutations(
        existing, unit.properties, unit.tag_changes, schema
    )
    prepared_facts = rendered_facts if rendered_facts is not None else unit.facts
    references_by_fact = unit.fact_references_by_fact or None
    if references_by_fact and request_id is None:
        raise MaterializationError("Fact reference metadata requires atomic request identity")
    remaining_facts = (
        prepared_facts
        if unit.intent == "remove"
        else tuple(
            fact
            for fact in prepared_facts
            if not is_exact_normalized_duplicate(existing.content, fact)
        )
    )
    content = existing.content
    existing_atomic: tuple = ()
    if request_id is not None and unit.intent == "remove":
        try:
            existing_atomic = parse_atomic_facts(existing.content)
            targets = tuple(
                target
                for description in prepared_facts
                if (target := find_unique_atomic_fact(existing.content, description)) is not None
                and target.request_id != request_id
            )
        except ValueError as error:
            raise MaterializationError("Existing atomic facts are malformed") from error
        if len(targets) == len(prepared_facts) and len({target.start for target in targets}) == len(
            targets
        ):
            for target in sorted(targets, key=lambda item: item.start, reverse=True):
                content = remove_atomic_fact(content, target)
            remaining_facts = ()
        elif existing_atomic:
            prior_atomic = tuple(fact for fact in existing_atomic if fact.request_id != request_id)
            if not prior_atomic:
                # Earlier units in this request may already have appended facts to this
                # note. They are not historical candidates for a later correction/removal.
                # Leave legacy content to the bounded writer, which receives the current
                # body and can preserve those newly materialized facts.
                pass
            elif fact_selector is None or len(prepared_facts) != 1:
                raise MaterializationError("Atomic fact removal is ambiguous or lacks a selector")
            else:
                candidates = tuple(FactCandidate(fact.locator, fact.text) for fact in prior_atomic)
                selected = validate_fact_selection(
                    fact_selector.select(
                        decision.existing_note_id or "", prepared_facts[0], candidates
                    ),
                    candidates,
                )
                if selected.outcome != "MATCH":
                    raise MaterializationError(f"Atomic fact selector returned {selected.outcome}")
                target = next(fact for fact in prior_atomic if fact.locator == selected.locator)
                content = remove_atomic_fact(content, target)
                remaining_facts = ()
    if request_id is not None and unit.intent != "remove":
        if fact_ordinals is None or len(fact_ordinals) != len(prepared_facts):
            raise MaterializationError("Atomic UPDATE requires one deterministic ordinal per fact")
        try:
            existing_atomic = parse_atomic_facts(existing.content)
            replayed_ordinals = {
                item.ordinal for item in existing_atomic if item.request_id == request_id
            }
        except ValueError as error:
            raise MaterializationError("Existing atomic facts are malformed") from error
        addition_indexes = tuple(
            index for index, ordinal in enumerate(fact_ordinals) if ordinal not in replayed_ordinals
        )
        additions = tuple(prepared_facts[index] for index in addition_indexes)
        addition_ordinals = tuple(fact_ordinals[index] for index in addition_indexes)
        remaining_facts = ()
        if additions:
            addition_references = (
                tuple(references_by_fact[index] for index in addition_indexes)
                if references_by_fact is not None
                else None
            )
            content = append_atomic_facts(
                existing.content,
                additions,
                request_id,
                addition_ordinals,
                now,
                capture_heading=not _is_calendar_managed_type(schema, existing.metadata["type"]),
                references_by_fact=addition_references,
            )
    if remaining_facts and unit.intent == "remove" and not existing_atomic:
        matching_lines = _matching_visible_markdown_lines(existing.content, remaining_facts)
        if len(matching_lines) > 1:
            raise MaterializationError("Legacy fact removal is ambiguous")
        exact_line = matching_lines[0] if matching_lines else None
        if exact_line is not None:
            operations = validate_writer_output(
                {"operations": [{"op": "REMOVE", "text": None, "old": exact_line, "new": None}]},
                existing.content,
                intent="remove",
            )
            content = apply_writer_operations(existing.content, operations)
            remaining_facts = ()
    if remaining_facts:
        if writer is None:
            raise MaterializationError("A bounded writer is required for non-duplicate facts")
        try:
            output = writer.write(
                WriterRequest(
                    decision.existing_note_id or "",
                    existing.metadata["type"],
                    unit.intent,
                    remaining_facts,
                    existing.content,
                    existing.metadata["name"],
                )
            )
        except MaterializationError:
            raise
        except Exception as error:
            raise WriterProviderError("Bounded writer failed") from error
        operations = validate_writer_output(output, existing.content, intent=unit.intent)
        if unit.intent == "remove" and any(operation.op == "NO_CHANGE" for operation in operations):
            if _contains_requested_visible_text(existing.content, remaining_facts):
                raise WriterOutputError("Writer declared no change while requested removal remains")
        content = apply_writer_operations(existing.content, operations)
        if writer_output_observer is not None:
            try:
                writer_output_observer(content)
            except Exception:
                # Diagnostic collection is advisory and cannot change materialization.
                pass
        if request_id is not None:
            _validate_request_atomic_facts_preserved(existing.content, content, request_id)
        _validate_bound_wikilinks(existing.content, content, remaining_facts, unit.intent)
    _validate_staged_note(existing, schema, set_metadata, remove_metadata, content, repository)
    # All selectors and writer calls are complete. This is the last safe boundary
    # before the canonical mutation (including any managed linked-note batch).
    if before_effect is not None and not before_effect():
        raise MaterializationCancelled("cancelled before canonical mutation")
    if not set_metadata and not remove_metadata and content == existing.content:
        return EntityPersistenceResult(
            PersistenceOperation.NO_CHANGE,
            decision.existing_note_id or "",
            path,
            existing.metadata["revision"],
        )
    if content != existing.content:
        _materialize_new_calendar_links(
            content,
            previous_content=existing.content,
            repository=repository,
            schema=schema,
            actor=actor,
            now=now,
        )
    return update_entity(
        repository,
        schema,
        path=path,
        expected_id=decision.existing_note_id or "",
        expected_revision=existing.metadata["revision"],
        set_metadata=set_metadata,
        remove_metadata=remove_metadata,
        content=content,
        actor=actor,
        now=now,
    )


class MaterializationCancelled(MaterializationError):
    """Cooperative cancellation observed before a canonical mutation starts."""


def materialize_delete(
    unit: KnowledgeUnit,
    decision: WriteTargetDecision,
    *,
    repository: VaultRepository,
    schema: dict[str, Any],
    actor: ActorInput,
    now: str,
) -> EntityPersistenceResult:
    """Materialize one resolved single-note DELETE through Core lifecycle persistence.

    Args:
        unit: Validated factless ``delete`` unit with ``cardinality=one``.
        decision: Existing active target selected before this materialization boundary.
        repository: Authoritative Markdown repository.
        schema: Active canonical note schema.
        actor: Application identity recorded by Core lifecycle metadata.
        now: Explicit canonical lifecycle timestamp.

    Returns:
        The dedicated revision-guarded soft-delete persistence result.

    Raises:
        MaterializationError: If the planned delete or resolved target is unsafe.
    """
    if unit.intent != "delete" or unit.cardinality != "one":
        raise MaterializationError(
            "Delete materialization requires intent=delete and cardinality=one"
        )
    if unit.properties or unit.tag_changes or unit.facts or unit.references:
        raise MaterializationError("Delete materialization requires an empty mutation payload")
    path, existing = _load_existing_target(repository, schema, decision)
    return soft_delete_entity(
        repository,
        schema,
        path=path,
        expected_id=decision.existing_note_id or "",
        expected_revision=existing.metadata["revision"],
        actor=actor,
        now=now,
    )


def materialize_type_migration(
    unit: KnowledgeUnit,
    decision: WriteTargetDecision,
    *,
    repository: VaultRepository,
    schema: dict[str, Any],
    actor: ActorInput,
    now: str,
) -> EntityPersistenceResult:
    """Migrate one resolved active note in place without a writer or link rewrite.

    Args:
        unit: Validated ``amend`` unit with one destination type.
        decision: Already-resolved existing source identity.
        repository: Authoritative Markdown repository.
        schema: Active canonical schema.
        actor: Lifecycle updater identity.
        now: Canonical update timestamp.

    Returns:
        The single revision-guarded migration persistence result.

    Raises:
        MaterializationError: If the migration is lossy, incomplete, or otherwise unsupported.
    """
    if unit.destination_type is None:
        raise MaterializationError("Type migration requires destination_type")
    if unit.intent != "amend" or unit.cardinality != "one":
        raise MaterializationError("Type migration requires intent=amend and cardinality=one")
    if unit.facts or unit.references:
        raise MaterializationError("Initial type migration supports metadata-only mutations")
    path, existing = _load_existing_target(repository, schema, decision)
    if existing.metadata.get("deleted") is True:
        raise MaterializationError("Type migration requires an active source note")
    metadata = dict(existing.metadata)
    metadata["type"] = unit.destination_type
    set_metadata, remove_metadata = _stage_structured_mutations(
        existing, unit.properties, unit.tag_changes, schema
    )
    metadata.update(set_metadata)
    for field in remove_metadata:
        metadata.pop(field, None)
    destination = Note(metadata=metadata, content=existing.content)
    try:
        validate_note(destination, schema)
    except Exception as error:
        raise MaterializationError("Type migration destination note is invalid") from error
    return migrate_entity(
        repository,
        schema,
        path=path,
        expected_id=decision.existing_note_id or "",
        expected_revision=existing.metadata["revision"],
        destination=destination,
        actor=actor,
        now=now,
    )


def _validate_bound_wikilinks(
    original_body: str, rendered_body: str, facts: tuple[str, ...], intent: str
) -> None:
    """Ensure bounded writer operations preserve prepared links and never invent new links."""
    required = required_bound_wikilinks(facts)
    original = required_bound_wikilinks((original_body,))
    actual = required_bound_wikilinks((rendered_body,))
    if intent == "remove":
        if any(count > original[link] for link, count in actual.items()):
            raise WriterOutputError("Writer output invented an unbound wikilink")
        return
    for link, count in required.items():
        if actual[link] < count:
            raise WriterOutputError("Writer output dropped a required bound wikilink")
    allowed = original + required
    if any(count > allowed[link] for link, count in actual.items()):
        raise WriterOutputError("Writer output invented an unbound wikilink")


def validate_writer_output(
    output: object, body: str, *, intent: str
) -> tuple[WriterOperation, ...]:
    """Validate untrusted writer output against the exact supplied authoritative body."""
    allowed_operations = {
        "record": frozenset({"NO_CHANGE", "APPEND"}),
        "amend": frozenset({"NO_CHANGE", "APPEND", "REPLACE", "REMOVE"}),
        "remove": frozenset({"NO_CHANGE", "REMOVE"}),
    }.get(intent)
    if allowed_operations is None:
        raise WriterOutputError("Writer intent is unsupported")
    if not isinstance(output, Mapping) or set(output) != {"operations"}:
        raise WriterOutputError("Writer output has an invalid schema")
    raw_operations = output["operations"]
    if not isinstance(raw_operations, list) or not raw_operations:
        raise WriterOutputError("Writer output requires non-empty operations")
    operations = tuple(_validate_operation(item) for item in raw_operations)
    if any(operation.op not in allowed_operations for operation in operations):
        raise WriterOutputError("Writer operation is not allowed for this intent")
    if any(operation.op == "NO_CHANGE" for operation in operations) and len(operations) != 1:
        raise WriterOutputError("NO_CHANGE cannot be combined with mutations")
    ranges: list[tuple[int, int]] = []
    for operation in operations:
        if operation.old is None:
            continue
        start = body.find(operation.old)
        if start < 0:
            raise WriterOutputError("Writer operation references a missing exact span")
        if body.find(operation.old, start + 1) >= 0:
            raise WriterOutputError("Writer operation exact span is ambiguous")
        ranges.append((start, start + len(operation.old)))
    ranges.sort()
    if any(later[0] < earlier[1] for earlier, later in zip(ranges, ranges[1:], strict=False)):
        raise WriterOutputError("Writer operations have overlapping exact spans")
    return operations


def apply_writer_operations(body: str, operations: tuple[WriterOperation, ...]) -> str:
    """Apply validated operations without shifting later exact positions.

    Args:
        body: Exact body used for validation.
        operations: Validated operations grounded in that body.

    Returns:
        New body with unrelated Markdown preserved exactly.
    """
    replacements: list[tuple[int, int, str]] = []
    appends: list[str] = []
    for operation in operations:
        if operation.op == "APPEND":
            assert operation.text is not None
            appends.append(operation.text)
        elif operation.op == "REPLACE":
            assert operation.old is not None and operation.new is not None
            start = body.find(operation.old)
            replacements.append((start, start + len(operation.old), operation.new))
        elif operation.op == "REMOVE":
            assert operation.old is not None
            start = body.find(operation.old)
            replacements.append((start, start + len(operation.old), ""))
    result = body
    for start, end, replacement in sorted(replacements, reverse=True):
        result = result[:start] + replacement + result[end:]
    for text in appends:
        result += ("\n" if result and not result.endswith("\n") else "") + text
    return result


def is_exact_normalized_duplicate(body: str, fact: str) -> bool:
    """Return whether a fact matches a body line under the narrow exact duplicate rule."""
    normalized_fact = _normalize_exact_text(fact)
    return bool(normalized_fact) and any(
        normalized_fact == _normalize_exact_text(line) for line in body.splitlines()
    )


def _matching_visible_markdown_lines(body: str, descriptions: tuple[str, ...]) -> tuple[str, ...]:
    """Find whole legacy Markdown lines matching an explicit removal fact exactly.

    Link destinations are ignored for comparison, while the original line remains the removal
    span. Partial-line matches are left to the bounded writer.
    """
    if len(descriptions) != 1:
        return ()

    requested = normalize_atomic_fact(_visible_markdown_text(descriptions[0]))
    if not requested or "\n" in requested or "\r" in requested:
        return ()
    matches: list[str] = []
    for line in body.splitlines(keepends=True):
        original = line.rstrip("\r\n")
        candidate = original.strip()
        if candidate.startswith(("- ", "* ", "+ ")):
            candidate = candidate[2:].strip()
        if normalize_atomic_fact(_visible_markdown_text(candidate)) == requested:
            matches.append(original)
    return tuple(matches)


def _contains_requested_visible_text(body: str, descriptions: tuple[str, ...]) -> bool:
    """Check whether an explicit removal description remains visibly present in the body."""
    visible_body = normalize_atomic_fact(_visible_markdown_text(body))
    return any(
        (candidate := normalize_atomic_fact(_visible_markdown_text(description)))
        and candidate in visible_body
        for description in descriptions
    )


def _visible_markdown_text(text: str) -> str:
    """Project wikilinks to their displayed labels for exact visible-text checks."""
    return re.sub(r"\[\[[^\]|]+\|([^\]]+)\]\]", r"\1", text)


def _load_existing_target(
    repository: VaultRepository, schema: dict[str, Any], decision: WriteTargetDecision
) -> tuple[str, Note]:
    """Load the one schema-valid authoritative note selected by an UPDATE decision."""
    if decision.outcome is not WriteTargetOutcome.UPDATE or not decision.existing_note_id:
        raise MaterializationError("Materialization requires one resolved UPDATE target")
    found: list[tuple[str, Note]] = []
    for path in repository.list_markdown_paths():
        note = parse_note(repository.read_text(path))
        validate_note(note, schema)
        if note.metadata.get("id") == decision.existing_note_id:
            found.append((path, note))
    if len(found) != 1:
        raise MaterializationError("Resolved UPDATE target is unavailable or non-unique")
    return found[0]


def _stage_structured_mutations(
    existing: Note,
    properties: tuple[PropertyChange, ...],
    tag_changes: tuple[TagChange, ...],
    schema: dict[str, Any],
) -> tuple[dict[str, Any], tuple[str, ...]]:
    """Stage canonical property and explicit free-form tag mutations without persistence."""
    set_metadata: dict[str, Any] = {}
    remove_metadata: list[str] = []
    member_fields: set[str] = set()
    scalar_fields: set[str] = set()
    for change in properties:
        is_member_change = change.op in {"add_member", "remove_member"}
        if (is_member_change and change.field in scalar_fields) or (
            not is_member_change and change.field in member_fields
        ):
            raise MaterializationError("Conflicting UPDATE property mutations")
        (member_fields if is_member_change else scalar_fields).add(change.field)
        if change.op == "set":
            set_metadata[change.field] = change.value
        elif change.op in {"add_member", "remove_member"}:
            property_definition = next(
                item
                for item in next(
                    row for row in schema["types"] if row["id"] == existing.metadata["type"]
                )["properties"]
                if item["id"] == change.field
            )
            if property_definition.get("value_type") != "array[note]" or not isinstance(
                change.value, str
            ):
                raise MaterializationError("Note array member mutation is invalid")
            was_present = change.field in set_metadata or change.field in existing.metadata
            current = list(set_metadata.get(change.field, existing.metadata.get(change.field, [])))
            if change.op == "add_member" and change.value not in current:
                current.append(change.value)
                was_present = True
            elif change.op == "remove_member":
                current = [item for item in current if item != change.value]
            if was_present:
                set_metadata[change.field] = current
        elif change.op == "remove":
            remove_metadata.append(change.field)
        else:
            raise MaterializationError("KnowledgeUnit property mutation is invalid")
    tags = list(existing.metadata.get("tags", []))
    for change in tag_changes:
        if not isinstance(change, TagChange):
            raise MaterializationError("KnowledgeUnit tag mutation is invalid")
        if change.op == "add":
            if change.value not in tags:
                tags.append(change.value)
        elif change.op == "remove":
            tags = [tag for tag in tags if tag != change.value]
        else:
            raise MaterializationError("KnowledgeUnit tag mutation is invalid")
    if tag_changes:
        if tags:
            set_metadata["tags"] = tags
        else:
            remove_metadata.append("tags")
    note_type = _type_definition(schema, existing.metadata["type"])
    facets = activate_written_facets(
        note_type,
        set_metadata.get(
            "facets", [] if "facets" in remove_metadata else existing.metadata.get("facets")
        ),
        set_metadata,
    )
    if facets is not None:
        set_metadata["facets"] = facets
        remove_metadata = [field for field in remove_metadata if field != "facets"]
    if set(set_metadata) & set(remove_metadata):
        raise MaterializationError("Structured mutations both set and remove one field")
    return set_metadata, tuple(remove_metadata)


def _type_definition(schema: Mapping[str, Any], type_id: Any) -> Mapping[str, Any]:
    """Return one canonical type definition, or an empty one when the type is unknown."""
    return next((row for row in schema.get("types", ()) if row.get("id") == type_id), {})


def _validate_staged_note(
    existing: Note,
    schema: dict[str, Any],
    set_metadata: Mapping[str, Any],
    remove_metadata: tuple[str, ...],
    content: str,
    repository: VaultRepository,
) -> None:
    """Validate complete in-memory structured and body changes before persistence."""
    metadata = dict(existing.metadata)
    metadata.update(set_metadata)
    for field in remove_metadata:
        metadata.pop(field, None)
    candidate = Note(metadata=metadata, content=content)
    validate_note(candidate, schema)
    _validate_repository_references(candidate, schema, repository, existing)


def _validate_repository_references(
    candidate: Note,
    schema: dict[str, Any],
    repository: VaultRepository,
    previous: Note | None = None,
) -> None:
    """Check stable relation IDs against the same authoritative workspace snapshot source."""
    candidate_id = candidate.metadata.get("id")
    property_definitions = next(
        row for row in schema["types"] if row["id"] == candidate.metadata.get("type")
    )["properties"]
    relation_fields = {
        row["id"]
        for row in property_definitions
        if row.get("value_type") in {"note", "array[note]"}
    }
    if not any(
        candidate.metadata.get(field)
        != (previous.metadata.get(field) if previous is not None else None)
        for field in relation_fields
    ):
        return
    targets = []
    for path in repository.list_markdown_paths():
        try:
            current = parse_note(repository.read_text(path))
            validate_note(current, schema)
        except (OSError, ValueError) as error:
            raise MaterializationError("Reference targets cannot be validated safely") from error
        if current.metadata.get("id") != candidate_id:
            targets.append(current)
    try:
        validate_note_references(candidate, schema, targets, previous=previous)
    except ValueError as error:
        raise MaterializationError("Note reference integrity check failed") from error


def _validate_operation(item: object) -> WriterOperation:
    """Validate one operation after dropping provider-required null fields."""
    if not isinstance(item, Mapping):
        raise WriterOutputError("Writer operation is not an object")
    provider_fields = {"op", "text", "old", "new"}
    if not set(item).issubset(provider_fields):
        raise WriterOutputError("Writer operation has an invalid schema")
    compact = {key: value for key, value in item.items() if value is not None}
    op = compact.get("op")
    required = {
        "NO_CHANGE": {"op"},
        "APPEND": {"op", "text"},
        "REPLACE": {"op", "old", "new"},
        "REMOVE": {"op", "old"},
    }
    if not isinstance(op, str) or op not in required or set(compact) != required[op]:
        raise WriterOutputError("Writer operation has an invalid schema")
    if any(
        not isinstance(value, str) or not value.strip()
        for key, value in compact.items()
        if key != "op"
    ):
        raise WriterOutputError("Writer operation text must be non-empty")
    if op == "REPLACE" and compact["old"] == compact["new"]:
        raise WriterOutputError("Writer replacement cannot be an identity operation")
    return WriterOperation(op, compact.get("text"), compact.get("old"), compact.get("new"))


def _normalize_exact_text(value: str) -> str:
    """Normalize only whitespace and one leading unordered-list marker."""
    collapsed = " ".join(value.strip().split())
    for marker in ("- ", "* ", "+ "):
        if collapsed.startswith(marker):
            return collapsed[len(marker) :]
    return collapsed


def _response_output_text(response: Mapping[str, Any]) -> str:
    """Extract exactly one Responses output-text item from a completed response."""
    texts = [
        content.get("text")
        for item in response.get("output", [])
        if isinstance(item, Mapping) and item.get("type") == "message"
        for content in item.get("content", [])
        if isinstance(content, Mapping) and content.get("type") == "output_text"
    ]
    if len(texts) != 1 or not isinstance(texts[0], str):
        raise WriterProviderError("OpenAI bounded writer response lacked one output-text item")
    return texts[0]
