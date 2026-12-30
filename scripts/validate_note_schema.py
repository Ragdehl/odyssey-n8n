#!/usr/bin/env python3
"""Deterministically validate Odyssey's canonical note schema."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

if __package__ in {None, ""}:  # run as a script: make the repository importable
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from odyssey_core import property_progress  # noqa: E402

ID_PATTERN = re.compile(r"^[a-z][a-z0-9_]*$")
TOP_LEVEL_KEYS = {"schema_version", "metadata_fields", "types"}
REQUIRED_TYPE_FIELDS = {"id", "name", "description", "examples", "properties"}
REQUIRED_FIELD_DEFINITION_FIELDS = {"id", "value_type", "required", "description"}


def _validate_optional_filterable(definition: dict[str, Any], location: str) -> None:
    """Validate the optional schema flag that exposes a field to deterministic retrieval."""
    if "filterable" in definition and not isinstance(definition["filterable"], bool):
        raise SchemaValidationError(f"{location} filterable must be boolean")


# Calendar projection roles: which property gives a note's place in the Calendar agenda. They are
# declarative schema metadata read by the deterministic Calendar projection, never by AI stages.
CALENDAR_DATE_ROLES = {"occurrence_start_date", "occurrence_end_date", "target"}
CALENDAR_INSTANT_ROLES = {
    "occurrence_start_time",
    "occurrence_end_time",
    "planned_start",
    "planned_end",
}
# Recurrence roles (decoded by odyssey_core.temporal_engine) and their stored value type.
CALENDAR_RECURRENCE_ROLES = {
    "recurrence_frequency": "string",
    "recurrence_interval": "integer",
    "recurrence_weekdays": "array[string]",
    "recurrence_ordinal": "integer",
    "recurrence_month_day": "integer",
    "recurrence_month": "integer",
    "recurrence_until": "date",
    "recurrence_count": "integer",
    "recurrence_exceptions": "array[string]",
    "completed_occurrences": "array[string]",
    "time_zone": "string",
}
CALENDAR_ROLES = (
    CALENDAR_DATE_ROLES
    | CALENDAR_INSTANT_ROLES
    | set(CALENDAR_RECURRENCE_ROLES)
    | {"deadline", "status"}
)


def _validate_calendar_role(definition: dict[str, Any], location: str, roles: set[str]) -> None:
    """Validate an optional Calendar role against the property's stored value format."""
    for key in ("calendar_hidden_values", "calendar_open_values"):
        if key in definition and definition.get("calendar_role") != "status":
            raise SchemaValidationError(f"{location} {key} needs calendar_role status")
    if "calendar_role" not in definition:
        return
    role = definition["calendar_role"]
    if role not in CALENDAR_ROLES:
        raise SchemaValidationError(f"{location} has unknown calendar_role {role!r}")
    if role in roles:
        raise SchemaValidationError(f"{location} repeats calendar_role {role!r} in its type")
    roles.add(role)
    value_type = definition.get("value_type")
    value_format = (definition.get("constraints") or {}).get("format")
    instant = value_type == "string" and value_format == "date-time"
    expected = CALENDAR_RECURRENCE_ROLES.get(role)
    if expected is not None and value_type != expected:
        raise SchemaValidationError(f"{location} calendar_role {role!r} requires {expected}")
    if role in CALENDAR_DATE_ROLES and value_type != "date":
        raise SchemaValidationError(f"{location} calendar_role {role!r} requires value_type date")
    if role in CALENDAR_INSTANT_ROLES and not instant:
        raise SchemaValidationError(f"{location} calendar_role {role!r} requires a date-time")
    if role == "deadline" and not (instant or value_type == "date"):
        raise SchemaValidationError(
            f"{location} calendar_role deadline requires a date or date-time"
        )
    if role == "status":
        if value_type != "string":
            raise SchemaValidationError(f"{location} calendar_role status requires a string")
        for key in ("calendar_hidden_values", "calendar_open_values"):
            values = definition.get(key, [])
            if not isinstance(values, list) or any(
                not isinstance(item, str) or not item for item in values
            ):
                raise SchemaValidationError(
                    f"{location} {key} must be an array of non-empty strings"
                )


def _validate_constraints(definition: dict[str, Any], location: str) -> None:
    """Validate the generic canonical string enum constraint when declared."""
    constraints = definition.get("constraints")
    if constraints is None:
        return
    if not isinstance(constraints, dict):
        raise SchemaValidationError(f"{location} constraints must be an object")
    if "enum" not in constraints:
        values = None
    else:
        values = constraints["enum"]
    value_type = definition["value_type"]
    if "enum" in constraints:
        if value_type != "string":
            raise SchemaValidationError(f"{location} enum requires value_type string")
        if (
            not isinstance(values, list)
            or not values
            or any(not isinstance(value, str) or not value.strip() for value in values)
            or len(values) != len(set(values))
        ):
            raise SchemaValidationError(f"{location} enum must contain unique non-empty strings")
    if "target_types" in constraints:
        targets = constraints["target_types"]
        if value_type not in {"note", "array[note]"}:
            raise SchemaValidationError(f"{location} target_types requires a note value type")
        if (
            not isinstance(targets, list)
            or not targets
            or any(
                not isinstance(target, str) or not ID_PATTERN.fullmatch(target)
                for target in targets
            )
            or len(targets) != len(set(targets))
        ):
            raise SchemaValidationError(f"{location} target_types must contain unique type IDs")
    if "minimum" in constraints or "maximum" in constraints:
        if value_type != "integer":
            raise SchemaValidationError(f"{location} numeric bounds require value_type integer")
        for bound in ("minimum", "maximum"):
            if bound in constraints and (
                not isinstance(constraints[bound], int) or isinstance(constraints[bound], bool)
            ):
                raise SchemaValidationError(f"{location} {bound} must be an integer")
        if (
            "minimum" in constraints
            and "maximum" in constraints
            and constraints["minimum"] > constraints["maximum"]
        ):
            raise SchemaValidationError(f"{location} numeric bounds are reversed")
    if "from_hierarchy" in constraints:
        derived = constraints["from_hierarchy"]
        if value_type != "string":
            raise SchemaValidationError(f"{location} from_hierarchy requires value_type string")
        if (
            not isinstance(derived, dict)
            or set(derived) != {"field", "ancestor_property", "ancestor_value"}
            or any(not isinstance(item, str) or not item.strip() for item in derived.values())
        ):
            raise SchemaValidationError(
                f"{location} from_hierarchy needs field, ancestor_property and ancestor_value"
            )
    if "progress" in constraints:
        try:
            property_progress.check_shape(value_type, constraints["progress"])
        except property_progress.ProgressDefinitionError as error:
            raise SchemaValidationError(f"{location} {error}") from error
    if "hierarchy" in constraints:
        if value_type not in {"note", "array[note]"} or not isinstance(
            constraints["hierarchy"], bool
        ):
            raise SchemaValidationError(f"{location} hierarchy requires a note field and boolean")


class SchemaValidationError(ValueError):
    """Raised when the canonical note schema violates its contract."""


def _require_non_empty_string(value: Any, location: str) -> None:
    """Require a meaningful text value in an Odyssey schema definition."""
    if not isinstance(value, str) or not value.strip():
        raise SchemaValidationError(f"{location} must be a non-empty string")


def _validate_subtypes(subtypes: Any, type_id: str) -> None:
    """Validate the controlled subtype definitions belonging to a note type."""
    if not isinstance(subtypes, list):
        raise SchemaValidationError(f"type {type_id!r} subtypes must be an array")
    seen: set[str] = set()
    for index, subtype in enumerate(subtypes):
        location = f"type {type_id!r} subtype at index {index}"
        if not isinstance(subtype, dict):
            raise SchemaValidationError(f"{location} must be an object")
        missing = {"id", "name", "description"} - subtype.keys()
        if missing:
            raise SchemaValidationError(f"{location} missing required fields: {sorted(missing)}")
        subtype_id = subtype["id"]
        if not isinstance(subtype_id, str) or not ID_PATTERN.fullmatch(subtype_id):
            raise SchemaValidationError(f"{location} has invalid id {subtype_id!r}")
        if subtype_id in seen:
            raise SchemaValidationError(f"duplicate subtype id {subtype_id!r} in type {type_id!r}")
        seen.add(subtype_id)
        _require_non_empty_string(subtype["name"], f"{location} name")
        _require_non_empty_string(subtype["description"], f"{location} description")


def _validate_properties(
    properties: Any, type_id: str, facet_ids: frozenset[str] = frozenset()
) -> None:
    """Validate deterministic domain properties declared for a note type."""
    if not isinstance(properties, list):
        raise SchemaValidationError(f"type {type_id!r} properties must be an array")
    seen: set[str] = set()
    calendar_roles: set[str] = set()
    for index, property_definition in enumerate(properties):
        location = f"type {type_id!r} property at index {index}"
        if not isinstance(property_definition, dict):
            raise SchemaValidationError(f"{location} must be an object")
        missing = REQUIRED_FIELD_DEFINITION_FIELDS - property_definition.keys()
        if missing:
            raise SchemaValidationError(f"{location} missing required fields: {sorted(missing)}")
        property_id = property_definition["id"]
        if not isinstance(property_id, str) or not ID_PATTERN.fullmatch(property_id):
            raise SchemaValidationError(f"{location} has invalid id {property_id!r}")
        if property_id in seen:
            raise SchemaValidationError(
                f"duplicate property id {property_id!r} in type {type_id!r}"
            )
        seen.add(property_id)
        _require_non_empty_string(
            property_definition["value_type"], f"property {property_id!r} value_type"
        )
        if not isinstance(property_definition["required"], bool):
            raise SchemaValidationError(f"property {property_id!r} required must be boolean")
        _require_non_empty_string(
            property_definition["description"], f"property {property_id!r} description"
        )
        _validate_optional_filterable(property_definition, location)
        _validate_constraints(property_definition, location)
        _validate_calendar_role(property_definition, location, calendar_roles)
        if "facet" in property_definition:
            facet = property_definition["facet"]
            if not isinstance(facet, str) or facet not in facet_ids:
                raise SchemaValidationError(
                    f"property {property_id!r} of type {type_id!r} names an undeclared facet {facet!r}"
                )
            if property_definition["required"] is not False:
                raise SchemaValidationError(f"facet property {property_id!r} must be optional")


def _validate_facets(facets: Any, type_id: str) -> frozenset[str]:
    """Validate the optional facets (roles) a type declares; their properties name them."""
    if not isinstance(facets, list):
        raise SchemaValidationError(f"type {type_id!r} facets must be an array")
    seen: set[str] = set()
    for index, facet in enumerate(facets):
        location = f"type {type_id!r} facet at index {index}"
        if not isinstance(facet, dict):
            raise SchemaValidationError(f"{location} must be an object")
        missing = {"id", "name", "description"} - facet.keys()
        if missing:
            raise SchemaValidationError(f"{location} missing required fields: {sorted(missing)}")
        facet_id = facet["id"]
        if not isinstance(facet_id, str) or not ID_PATTERN.fullmatch(facet_id):
            raise SchemaValidationError(f"{location} has invalid id {facet_id!r}")
        if facet_id in seen:
            raise SchemaValidationError(f"duplicate facet id {facet_id!r} in type {type_id!r}")
        seen.add(facet_id)
        _require_non_empty_string(facet["name"], f"facet {facet_id!r} name")
        _require_non_empty_string(facet["description"], f"facet {facet_id!r} description")
    return frozenset(seen)


def _validate_types(types: Any) -> None:
    """Validate the canonical registry of Odyssey note type definitions."""
    if not isinstance(types, list):
        raise SchemaValidationError("types must be an array")
    seen: set[str] = set()
    for index, note_type in enumerate(types):
        location = f"type at index {index}"
        if not isinstance(note_type, dict):
            raise SchemaValidationError(f"{location} must be an object")
        missing = REQUIRED_TYPE_FIELDS - note_type.keys()
        if missing:
            raise SchemaValidationError(f"{location} missing required fields: {sorted(missing)}")
        type_id = note_type["id"]
        if not isinstance(type_id, str) or not ID_PATTERN.fullmatch(type_id):
            raise SchemaValidationError(f"{location} has invalid id {type_id!r}")
        if type_id in seen:
            raise SchemaValidationError(f"duplicate type id {type_id!r}")
        seen.add(type_id)
        _require_non_empty_string(note_type["name"], f"type {type_id!r} name")
        _require_non_empty_string(note_type["description"], f"type {type_id!r} description")
        examples = note_type["examples"]
        if not isinstance(examples, list) or any(not isinstance(item, str) for item in examples):
            raise SchemaValidationError(f"type {type_id!r} examples must be an array of strings")
        if "managed_by" in note_type:
            managed_by = note_type["managed_by"]
            if not isinstance(managed_by, str) or ID_PATTERN.fullmatch(managed_by) is None:
                raise SchemaValidationError(
                    f"type {type_id!r} managed_by must be a canonical identifier"
                )
        facet_ids = _validate_facets(note_type.get("facets", []), type_id)
        if facet_ids and "managed_by" in note_type:
            raise SchemaValidationError(f"application-managed type {type_id!r} cannot have facets")
        _validate_properties(note_type["properties"], type_id, facet_ids)


def _validate_metadata_fields(metadata_fields: Any) -> None:
    """Validate Odyssey's canonical universal metadata definitions."""
    if not isinstance(metadata_fields, list):
        raise SchemaValidationError("metadata_fields must be an array")
    definitions: dict[str, dict[str, Any]] = {}
    for index, field in enumerate(metadata_fields):
        location = f"metadata field at index {index}"
        if not isinstance(field, dict):
            raise SchemaValidationError(f"{location} must be an object")
        missing = REQUIRED_FIELD_DEFINITION_FIELDS - field.keys()
        if missing:
            raise SchemaValidationError(f"{location} missing required fields: {sorted(missing)}")
        field_id = field["id"]
        if not isinstance(field_id, str) or not ID_PATTERN.fullmatch(field_id):
            raise SchemaValidationError(f"{location} has invalid id {field_id!r}")
        if field_id in definitions:
            raise SchemaValidationError(f"duplicate metadata field id {field_id!r}")
        _require_non_empty_string(field["value_type"], f"metadata field {field_id!r} value_type")
        if not isinstance(field["required"], bool):
            raise SchemaValidationError(f"metadata field {field_id!r} required must be boolean")
        _require_non_empty_string(field["description"], f"metadata field {field_id!r} description")
        _validate_optional_filterable(field, location)
        _validate_constraints(field, location)
        definitions[field_id] = field

    _validate_architectural_metadata_invariants(definitions)


def _validate_architectural_metadata_invariants(
    definitions: dict[str, dict[str, Any]],
) -> None:
    """Protect the minimum metadata invariants required by Odyssey's Core note model."""
    identity = definitions.get("id")
    if identity is None:
        raise SchemaValidationError("Odyssey metadata must define the id field")
    if identity["required"] is not True:
        raise SchemaValidationError("Odyssey metadata field 'id' must be required")

    note_type = definitions.get("type")
    if note_type is None:
        raise SchemaValidationError("Odyssey metadata must define the type field")
    if note_type["required"] is not True:
        raise SchemaValidationError("Odyssey metadata field 'type' must be required")
    type_constraints = note_type.get("constraints")
    if not isinstance(type_constraints, dict) or not (
        type_constraints.get("registry") == "types" and type_constraints.get("controlled") is True
    ):
        raise SchemaValidationError("type must be controlled by the canonical types registry")

    for field_id in ("created_by", "updated_by"):
        provenance = definitions.get(field_id)
        if provenance is None:
            raise SchemaValidationError(f"Odyssey metadata must define the {field_id} field")
        if provenance["required"] is not True or provenance["value_type"] != "object":
            raise SchemaValidationError(f"{field_id} must be a required object provenance field")
    tags = definitions.get("tags")
    if tags is None:
        raise SchemaValidationError("Odyssey metadata must define the optional tags field")
    if (
        tags["required"] is not False
        or tags["value_type"] != "array[string]"
        or tags.get("constraints", {}).get("unique_items") is not True
        or tags.get("filterable") is not True
        or tags.get("filter_operations") != ["contains"]
        or "controlled_values" in tags
        or "registry" in tags.get("constraints", {})
    ):
        raise SchemaValidationError("tags must be the generic free-form contains-filterable field")
    facets = definitions.get("facets")
    if facets is not None and (
        facets["required"] is not False
        or facets["value_type"] != "array[string]"
        or facets.get("constraints", {}).get("unique_items") is not True
    ):
        raise SchemaValidationError("facets must be an optional unique array[string] field")


def validate_schema(schema: Any) -> None:
    """Validate that data follows the canonical Odyssey schema-definition contract."""
    if not isinstance(schema, dict):
        raise SchemaValidationError("schema root must be an object")
    missing = TOP_LEVEL_KEYS - schema.keys()
    if missing:
        raise SchemaValidationError(f"missing required top-level keys: {sorted(missing)}")
    unexpected = schema.keys() - TOP_LEVEL_KEYS
    if unexpected:
        raise SchemaValidationError(f"unexpected top-level keys: {sorted(unexpected)}")
    version = schema["schema_version"]
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise SchemaValidationError("schema_version must be a positive integer")
    _validate_metadata_fields(schema["metadata_fields"])
    _validate_types(schema["types"])
    type_ids = {row["id"] for row in schema["types"]}
    metadata_ids = {row["id"] for row in schema["metadata_fields"]}
    for type_row in schema["types"]:
        collisions = sorted(metadata_ids & {field["id"] for field in type_row["properties"]})
        if collisions:
            raise SchemaValidationError(
                f"type {type_row['id']!r} properties reuse metadata field ids: {collisions}"
            )
    for type_row in schema["types"]:
        for field in type_row["properties"]:
            targets = field.get("constraints", {}).get("target_types", ())
            unknown_targets = set(targets) - type_ids
            if unknown_targets:
                raise SchemaValidationError(
                    f"property {field['id']!r} declares unknown target types: {sorted(unknown_targets)}"
                )
            derived = field.get("constraints", {}).get("from_hierarchy")
            if derived is None:
                continue
            source = next(
                (row for row in type_row["properties"] if row["id"] == derived["field"]), None
            )
            if source is None or source.get("constraints", {}).get("hierarchy") is not True:
                raise SchemaValidationError(
                    f"property {field['id']!r} from_hierarchy must name a hierarchy field of its type"
                )
            reachable = set(source.get("constraints", {}).get("target_types") or type_ids)
            if not any(
                row["id"] == derived["ancestor_property"]
                for type_row_2 in schema["types"]
                if type_row_2["id"] in reachable
                for row in type_row_2["properties"]
            ):
                raise SchemaValidationError(
                    f"property {field['id']!r} from_hierarchy names an unknown ancestor property"
                )
    try:
        property_progress.check_schema(schema)
    except property_progress.ProgressDefinitionError as error:
        raise SchemaValidationError(str(error)) from error


def load_schema(path: Path) -> Any:
    """Load an Odyssey note schema from a JSON file."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise SchemaValidationError(f"cannot read valid JSON from {path}: {error}") from error


def main() -> int:
    """Validate a requested schema file and report a command-line pass or failure."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "schema",
        nargs="?",
        type=Path,
        default=Path(__file__).resolve().parents[1] / "config" / "note-schema.json",
    )
    args = parser.parse_args()
    try:
        validate_schema(load_schema(args.schema))
    except SchemaValidationError as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1
    print(f"PASS: {args.schema}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
