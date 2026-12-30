"""Validate generic Odyssey notes against an explicitly supplied canonical schema."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime
from typing import Any

from .model import Note


class NoteValidationError(ValueError):
    """Indicate that one note violates the supplied canonical schema contract."""


def validate_field_value(field_id: str, value: Any, definition: dict[str, Any]) -> None:
    """Validate one schema-declared value against its canonical field definition.

    This is shared by persisted-note validation and pre-persistence planner validation so Odyssey
    keeps one value-semantics implementation for supported metadata/property types.

    Args:
        field_id: Stable metadata/property field identifier used in errors.
        value: Candidate value to check.
        definition: Canonical field or type-property definition.

    Raises:
        NoteValidationError: If the value violates its declared type or constraints.
    """
    value_type = definition.get("value_type")
    if value_type == "string":
        valid_type = isinstance(value, str)
    elif value_type == "integer":
        valid_type = isinstance(value, int) and not isinstance(value, bool)
    elif value_type == "boolean":
        valid_type = isinstance(value, bool)
    elif value_type == "array[string]":
        valid_type = isinstance(value, list) and all(isinstance(item, str) for item in value)
    elif value_type == "note":
        valid_type = isinstance(value, str) and bool(value.strip())
    elif value_type == "array[note]":
        valid_type = isinstance(value, list) and all(
            isinstance(item, str) and bool(item.strip()) for item in value
        )
    elif value_type == "date":
        valid_type = isinstance(value, str) and _is_date(value)
    elif value_type == "object":
        valid_type = isinstance(value, dict)
    else:
        raise NoteValidationError(f"Schema declares unsupported value type for {field_id!r}")
    if not valid_type:
        raise NoteValidationError(f"Metadata field {field_id!r} must be {value_type}")

    if value_type == "array[note]" and len(value) != len(set(value)):
        raise NoteValidationError(f"Metadata field {field_id!r} must contain unique note IDs")
    if value_type in {"note", "array[note]"}:
        targets = definition.get("constraints", {}).get("target_types")
        if targets is not None and (
            not isinstance(targets, list)
            or not targets
            or any(not isinstance(item, str) or not item.strip() for item in targets)
            or len(targets) != len(set(targets))
        ):
            raise NoteValidationError(f"Schema declares invalid target types for {field_id!r}")

    constraints = definition.get("constraints", {})
    for bound in ("minimum", "maximum"):
        if bound in constraints and (
            not isinstance(constraints[bound], int) or isinstance(constraints[bound], bool)
        ):
            raise NoteValidationError(f"Schema declares an invalid {bound} for {field_id!r}")
    allowed = constraints.get("enum")
    if allowed is not None and (
        value_type != "string"
        or not isinstance(allowed, list)
        or not allowed
        or any(not isinstance(item, str) or not item.strip() for item in allowed)
        or len(allowed) != len(set(allowed))
    ):
        raise NoteValidationError(f"Schema declares an invalid string enum for {field_id!r}")
    if allowed is not None and value not in allowed:
        raise NoteValidationError(f"Metadata field {field_id!r} is outside its allowed values")
    if constraints.get("non_empty") is True and isinstance(value, str) and not value.strip():
        raise NoteValidationError(f"Metadata field {field_id!r} must not be empty")
    minimum = constraints.get("minimum")
    if minimum is not None and value < minimum:
        raise NoteValidationError(f"Metadata field {field_id!r} must be at least {minimum}")
    maximum = constraints.get("maximum")
    if maximum is not None and value > maximum:
        raise NoteValidationError(f"Metadata field {field_id!r} must be at most {maximum}")
    if constraints.get("unique_items") is True and len(value) != len(set(value)):
        raise NoteValidationError(f"Metadata field {field_id!r} must contain unique items")
    if value_type == "array[string]" and field_id == "tags":
        if any(
            not item.strip() or "\n" in item or "\r" in item or item != item.strip()
            for item in value
        ):
            raise NoteValidationError(
                "Tags must be non-empty single-line strings without surrounding whitespace"
            )
    if constraints.get("format") == "date-time" and not _is_date_time(value):
        raise NoteValidationError(f"Metadata field {field_id!r} must be a date-time")


def _is_date(value: str) -> bool:
    """Return whether text is a strict ISO calendar date without a time component."""
    if len(value) != 10 or value[4:5] != "-" or value[7:8] != "-":
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _is_date_time(value: Any) -> bool:
    """Return whether text is an ISO date-time with an explicit UTC offset."""
    if not isinstance(value, str) or "T" not in value:
        return False
    try:
        return datetime.fromisoformat(value).tzinfo is not None
    except ValueError:
        return False


def validate_note(note: Note, schema: dict[str, Any]) -> None:
    """Validate one isolated note against an already parsed canonical schema.

    This checks only invariants visible in the current note. Historical guarantees,
    such as identity stability and revision progression, require lifecycle context and
    are deliberately outside this validator.
    """
    if not isinstance(note, Note):
        raise NoteValidationError("Expected an Odyssey Note")
    if not isinstance(note.metadata, dict):
        raise NoteValidationError("Note metadata must be a mapping")
    if not isinstance(note.content, str):
        raise NoteValidationError("Note content must be text")
    try:
        universal = {definition["id"]: definition for definition in schema["metadata_fields"]}
        types = {definition["id"]: definition for definition in schema["types"]}
        canonical_version = schema["schema_version"]
    except (KeyError, TypeError):
        raise NoteValidationError("Supplied schema is not a usable canonical schema") from None

    missing_universal = sorted(
        field_id
        for field_id, definition in universal.items()
        if definition.get("required") is True and field_id not in note.metadata
    )
    if missing_universal:
        raise NoteValidationError(f"Missing required metadata: {missing_universal}")

    if any(not isinstance(field_id, str) for field_id in note.metadata):
        raise NoteValidationError("Metadata field IDs must be strings")
    note_type_id = note.metadata.get("type")
    if not isinstance(note_type_id, str):
        raise NoteValidationError("Metadata field 'type' must be string")
    if note_type_id not in types:
        raise NoteValidationError(f"Unknown note type: {note_type_id!r}")
    note_type = types[note_type_id]
    properties = {definition["id"]: definition for definition in note_type["properties"]}
    allowed = universal | properties
    unknown = sorted(set(note.metadata) - set(allowed))
    if unknown:
        raise NoteValidationError(f"Unknown metadata fields for type {note_type_id!r}: {unknown}")
    missing_properties = sorted(
        field_id
        for field_id, definition in properties.items()
        if definition.get("required") is True and field_id not in note.metadata
    )
    if missing_properties:
        raise NoteValidationError(f"Missing required type properties: {missing_properties}")

    for field_id, value in note.metadata.items():
        validate_field_value(field_id, value, allowed[field_id])
        if field_id in {"created_by", "updated_by"}:
            _validate_provenance_value(field_id, value)

    if "facets" in note.metadata:
        declared = {
            item.get("id") for item in note_type.get("facets", ()) if isinstance(item, dict)
        }
        undeclared = sorted(
            str(value) for value in note.metadata["facets"] if value not in declared
        )
        if undeclared:
            raise NoteValidationError(f"Facets not declared by type {note_type_id!r}: {undeclared}")

    if note.metadata.get("schema_version") != canonical_version:
        raise NoteValidationError(
            "Note schema_version is incompatible with the supplied canonical schema"
        )


def validate_note_references(
    note: Note, schema: dict[str, Any], targets: Iterable[Note], *, previous: Note | None = None
) -> None:
    """Validate stable-ID reference integrity and explicitly declared hierarchy constraints."""
    target_by_id: dict[str, Note] = {}
    for candidate in targets:
        candidate_id = candidate.metadata.get("id")
        if isinstance(candidate_id, str):
            if candidate_id in target_by_id:
                raise NoteValidationError(f"Duplicate note ID: {candidate_id!r}")
            target_by_id[candidate_id] = candidate
    note_id = note.metadata.get("id")
    target_by_id[note_id] = note
    definitions = {
        row["id"]: row
        for row in next(item for item in schema["types"] if item["id"] == note.metadata["type"])[
            "properties"
        ]
    }
    for field_id, definition in definitions.items():
        if field_id not in note.metadata or definition.get("value_type") not in {
            "note",
            "array[note]",
        }:
            continue
        values = (
            [note.metadata[field_id]]
            if definition["value_type"] == "note"
            else note.metadata[field_id]
        )
        allowed_types = definition.get("constraints", {}).get("target_types")
        prior_value = previous.metadata.get(field_id) if previous is not None else None
        prior_ids = (
            set(prior_value if isinstance(prior_value, list) else [prior_value])
            if prior_value is not None
            else set()
        )
        for target_id in values:
            target = target_by_id.get(target_id)
            if target is None or target.metadata.get("deleted") is True:
                if target_id in prior_ids:
                    continue
                raise NoteValidationError(
                    f"Reference {field_id!r} does not identify an active note"
                )
            if allowed_types is not None and target.metadata.get("type") not in allowed_types:
                if target_id in prior_ids:
                    continue
                raise NoteValidationError(f"Reference {field_id!r} targets a disallowed note type")
        if definition.get("constraints", {}).get("hierarchy") is True:
            adjacency: dict[str, set[str]] = {}
            for source_id, source in target_by_id.items():
                source_definition = next(
                    item for item in schema["types"] if item["id"] == source.metadata.get("type")
                )
                property_definition = next(
                    (item for item in source_definition["properties"] if item["id"] == field_id),
                    None,
                )
                if (
                    property_definition is None
                    or property_definition.get("constraints", {}).get("hierarchy") is not True
                ):
                    continue
                stored = source.metadata.get(field_id)
                if stored is not None:
                    adjacency[source_id] = set(stored if isinstance(stored, list) else [stored])
            visiting: set[str] = set()
            visited: set[str] = set()

            def visit(
                source_id: str,
                *,
                _field_id: str = field_id,
                _visiting: set[str] = visiting,
                _visited: set[str] = visited,
                _adjacency: dict[str, set[str]] = adjacency,
            ) -> None:
                if source_id in _visiting:
                    raise NoteValidationError(
                        f"Hierarchy property {_field_id!r} would create a cycle"
                    )
                if source_id in _visited:
                    return
                _visiting.add(source_id)
                for child_id in _adjacency.get(source_id, ()):
                    visit(child_id)
                _visiting.remove(source_id)
                _visited.add(source_id)

            for source_id in adjacency:
                visit(source_id)


def _validate_provenance_value(field_id: str, value: Any) -> None:
    """Require canonical named human/app provenance for schema-v3 lifecycle metadata."""
    if (
        not isinstance(value, dict)
        or set(value) != {"human", "app"}
        or any(
            item is not None and (not isinstance(item, str) or not item.strip())
            for item in value.values()
        )
        or value["human"] is None
        and value["app"] is None
    ):
        raise NoteValidationError(f"Metadata field {field_id!r} must be a valid provenance object")
