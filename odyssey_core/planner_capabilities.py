"""Schema-derived capabilities supplied to an Odyssey request planner."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from odyssey_core import property_progress
from odyssey_core.filtering import supported_filter_operators
from odyssey_core.schema_types import (
    approved_application_type_definitions,
    ordinary_type_definitions,
)

LIMITATIONS = {
    "not_supported": "An exact exclusion / NOT condition cannot currently be represented deterministically.",
    "unsupported_domain_date": (
        "No deterministic schema field supports this non-lifecycle/domain-event date as a selector. "
        "Preserve temporal knowledge at its stated precision in a fact on its semantic owner, "
        "and update an applicable supported property; never infer missing date components."
    ),
    "direct_link_not_filterable": "An exact direct wikilink relation cannot currently be filtered deterministically.",
    "optional_property_not_applied": "An optional note property could not be applied; other valid requested changes were processed.",
}
_EXCLUDED_FIELDS: set[str] = set()
_SUPPORTED_WRITE_VALUE_TYPES = {"string", "integer", "array[string]", "date", "note", "array[note]"}
_SUPPORTED_WRITE_CONSTRAINTS = {
    "non_empty",
    "minimum",
    "maximum",
    "unique_items",
    "format",
    "enum",
    "target_types",
    "hierarchy",
    "from_hierarchy",
    "progress",
}
_SUPPORTED_WRITE_FORMATS = {"date-time"}


def build_planner_capabilities(
    schema: Mapping[str, Any], *, current_context: Mapping[str, str] | None = None
) -> dict[str, Any]:
    """Project canonical note-schema data into planner-safe retrieval capabilities.

    Args:
        schema: Parsed canonical Odyssey note schema.
        current_context: Optional runtime date, time, and timezone visible to the planner.

    Returns:
        Canonical types, filter capabilities, limitation meanings, and optional current context.

    Raises:
        ValueError: If required schema retrieval data is missing or malformed.

    Example:
        ``build_planner_capabilities(schema)["filters"]["created_at"]["value_type"]``
        returns ``"date-time"``.
    """
    try:
        types = list(ordinary_type_definitions(schema))
        metadata_fields = list(schema["metadata_fields"])
        type_field = next(field for field in metadata_fields if field["id"] == "type")
    except (KeyError, StopIteration, TypeError, ValueError) as error:
        raise ValueError("Canonical schema has unusable planner capability data") from error

    application_types = list(approved_application_type_definitions(schema))
    type_ids = [item["id"] for item in types]
    capabilities: dict[str, Any] = {
        "types": {
            item["id"]: {
                "description": item["description"],
                "examples": item["examples"],
                "retrieval_guidance": type_field.get("retrieval_guidance", ""),
                "retrieval_examples": type_field.get("retrieval_examples", []),
            }
            for item in types
        },
        "filters": {
            "type": {
                "value_type": "string",
                "operators": ["eq", "in"],
                "controlled_values": type_ids,
                "applies_to": type_ids,
                "description": type_field["description"],
                "retrieval_guidance": type_field.get("retrieval_guidance", ""),
                "retrieval_examples": type_field.get("retrieval_examples", []),
            }
        },
        "limitations": LIMITATIONS,
        "application_resources": {
            item["id"]: {
                "managed_by": item["managed_by"],
                "description": item["description"],
                "properties": {
                    field["id"]: {
                        "value_type": field["value_type"],
                        "required": field.get("required", False),
                        "description": field.get("description", ""),
                    }
                    for field in item.get("properties", [])
                },
            }
            for item in approved_application_type_definitions(schema)
        },
    }
    capabilities["types"].update(
        {
            item["id"]: {
                "description": item["description"],
                "examples": item["examples"],
                "retrieval_guidance": "Select by the exact canonical resource key when an application-managed resource owns the requested data.",
                "retrieval_examples": [],
            }
            for item in application_types
            if item.get("managed_by") == "calendar"
        }
    )
    filters = capabilities["filters"]
    for field in metadata_fields:
        if field.get("filterable") and field["id"] not in {"type", *_EXCLUDED_FIELDS}:
            capability = _filter_capability(field, type_ids)
            filters[field["id"]] = capability
    for note_type in types:
        for field in note_type["properties"]:
            if field.get("filterable") and not property_progress.is_computed(field):
                _merge_filter_capability(filters, field, note_type["id"])
    if current_context is not None:
        if set(current_context) != {"date", "time", "timezone"}:
            raise ValueError("Planner current context must contain date, time, and timezone")
        capabilities["current_context"] = dict(current_context)
    return capabilities


def build_write_capabilities(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Project canonical note types and writable properties into a planner-safe contract.

    The projection is intentionally generic: production code must not name concrete note types or
    property IDs. New types/properties flow through automatically when their value-type and constraint
    semantics are already supported by Core.

    Args:
        schema: Parsed canonical Odyssey note schema.

    Returns:
        Canonical type descriptions/examples and their schema-declared writable properties.

    Raises:
        ValueError: If the schema is malformed or declares unsupported property semantics.
    """
    try:
        ordinary_types = list(ordinary_type_definitions(schema))
        application_types = list(approved_application_type_definitions(schema))
        types = [*ordinary_types, *application_types]
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError("Canonical schema has unusable write capability data") from error

    projected: dict[str, Any] = {
        "types": {},
        "ordinary_types": sorted(item["id"] for item in ordinary_types),
        "application_resources": {},
    }
    for note_type in application_types:
        projected["application_resources"][note_type["id"]] = {
            "managed_by": note_type["managed_by"],
            "description": note_type["description"],
            "properties": {
                field["id"]: {
                    "value_type": field["value_type"],
                    "required": field.get("required", False),
                    "description": field.get("description", ""),
                }
                for field in note_type["properties"]
            },
        }
    for note_type in types:
        try:
            type_id = note_type["id"]
            description = note_type["description"]
            examples = list(note_type["examples"])
            properties = list(note_type["properties"])
        except (KeyError, TypeError) as error:
            raise ValueError("Canonical schema has unusable write capability data") from error
        write_properties: dict[str, Any] = {}
        # Properties owned by a managing application are not generic Core write
        # capabilities. The application contract remains visible separately so
        # planning can express its supported operation without treating its
        # internal metadata as an ordinary note mutation.
        generic_properties = [] if note_type.get("managed_by") else properties
        for field in generic_properties:
            capability = _write_property_capability(field)
            if property_progress.is_computed(field):
                continue  # Core derives it on read; nothing to write.
            field_id = field["id"]
            if field_id in write_properties:
                raise ValueError(f"Canonical type {type_id!r} duplicates property {field_id!r}")
            write_properties[field_id] = capability
        projected["types"][type_id] = {
            "description": description,
            "examples": examples,
            "properties": write_properties,
        }
    if not projected["types"]:
        raise ValueError("Canonical schema exposes no writable note types")
    return projected


def _merge_filter_capability(
    filters: dict[str, Any], field: Mapping[str, Any], note_type: str
) -> None:
    """Merge one type-specific filter field without silently overwriting another type."""
    field_id = field["id"]
    candidate = _filter_capability(field, [note_type])
    existing = filters.get(field_id)
    if existing is None:
        filters[field_id] = candidate
        return
    existing_semantics = {key: value for key, value in existing.items() if key != "applies_to"}
    candidate_semantics = {key: value for key, value in candidate.items() if key != "applies_to"}
    if existing_semantics != candidate_semantics:
        compatible_enum_domains = (
            existing.get("value_type") == candidate.get("value_type") == "string"
            and existing.get("operators") == candidate.get("operators")
            and bool(existing.get("controlled_values"))
            and bool(candidate.get("controlled_values"))
        )
        compatible_uncontrolled_fields = (
            existing.get("value_type") == candidate.get("value_type")
            and existing.get("operators") == candidate.get("operators")
            and not existing.get("controlled_values")
            and not candidate.get("controlled_values")
        )
        if not compatible_enum_domains and not compatible_uncontrolled_fields:
            raise ValueError(f"Schema declares conflicting filter field: {field_id!r}")
        descriptions = dict(existing.get("descriptions_by_type", {}))
        for type_id in existing["applies_to"]:
            descriptions.setdefault(type_id, existing.get("description", ""))
        descriptions[note_type] = candidate.get("description", "")
        if len(set(descriptions.values())) > 1:
            existing["descriptions_by_type"] = descriptions
        if compatible_enum_domains:
            by_type = dict(existing.get("controlled_values_by_type", {}))
            for type_id in existing["applies_to"]:
                by_type.setdefault(type_id, list(existing["controlled_values"]))
            by_type[note_type] = list(candidate["controlled_values"])
            existing["controlled_values_by_type"] = by_type
            existing["controlled_values"] = list(
                dict.fromkeys([*existing["controlled_values"], *candidate["controlled_values"]])
            )
    existing["applies_to"] = list(dict.fromkeys([*existing["applies_to"], note_type]))


def _filter_capability(field: Mapping[str, Any], applies_to: list[str]) -> dict[str, Any]:
    """Convert one filterable schema field into its deterministic planner contract."""
    value_type = field.get("constraints", {}).get("format", field["value_type"])
    return {
        "value_type": value_type,
        "operators": list(supported_filter_operators(field)),
        "controlled_values": list(field.get("constraints", {}).get("enum", [])),
        "applies_to": applies_to,
        "description": field["description"],
        "retrieval_guidance": field.get("retrieval_guidance", ""),
        "retrieval_examples": field.get("retrieval_examples", []),
    }


def _write_property_capability(field: Mapping[str, Any]) -> dict[str, Any]:
    """Convert one type-specific property into the generic write-planning contract."""
    try:
        field_id = field["id"]
        value_type = field["value_type"]
        required = field["required"]
        description = field["description"]
    except (KeyError, TypeError) as error:
        raise ValueError("Canonical schema has malformed writable property data") from error
    if value_type not in _SUPPORTED_WRITE_VALUE_TYPES:
        raise ValueError(f"Unsupported writable property value type: {value_type!r}")
    constraints = field.get("constraints", {})
    if not isinstance(constraints, Mapping):
        raise ValueError(f"Writable property {field_id!r} constraints must be an object")
    unsupported = set(constraints) - _SUPPORTED_WRITE_CONSTRAINTS
    if unsupported:
        raise ValueError(
            f"Writable property {field_id!r} declares unsupported constraints: {sorted(unsupported)}"
        )
    _validate_write_constraint_compatibility(field_id, value_type, constraints)
    return {
        "value_type": value_type,
        "required": required,
        "description": description,
        "constraints": dict(constraints),
    }


def _validate_write_constraint_compatibility(
    field_id: str, value_type: str, constraints: Mapping[str, Any]
) -> None:
    """Fail closed when a known constraint is attached to an unsupported value-type shape."""
    value_format = constraints.get("format")
    if value_format is not None:
        if value_format not in _SUPPORTED_WRITE_FORMATS or value_type != "string":
            raise ValueError(
                f"Writable property {field_id!r} declares unsupported format {value_format!r}"
            )
    if ("minimum" in constraints or "maximum" in constraints) and value_type != "integer":
        raise ValueError(f"Writable property {field_id!r} uses numeric bounds on non-integer data")
    for bound in ("minimum", "maximum"):
        if bound in constraints and (
            not isinstance(constraints[bound], int) or isinstance(constraints[bound], bool)
        ):
            raise ValueError(f"Writable property {field_id!r} has an invalid {bound}")
    if (
        "minimum" in constraints
        and "maximum" in constraints
        and constraints["minimum"] > constraints["maximum"]
    ):
        raise ValueError(f"Writable property {field_id!r} has reversed numeric bounds")
    if constraints.get("unique_items") is True and value_type != "array[string]":
        if value_type != "array[note]":
            raise ValueError(f"Writable property {field_id!r} uses unique_items on non-array data")
    if constraints.get("non_empty") is True and value_type != "string":
        raise ValueError(f"Writable property {field_id!r} uses non_empty on non-string data")
    if "enum" in constraints:
        values = constraints["enum"]
        if (
            value_type != "string"
            or not isinstance(values, list)
            or not values
            or any(not isinstance(value, str) or not value.strip() for value in values)
            or len(values) != len(set(values))
        ):
            raise ValueError(f"Writable property {field_id!r} has an invalid string enum")
    if "target_types" in constraints and value_type not in {"note", "array[note]"}:
        raise ValueError(f"Writable property {field_id!r} uses target_types on a non-note field")
    if "hierarchy" in constraints and (
        value_type not in {"note", "array[note]"} or not isinstance(constraints["hierarchy"], bool)
    ):
        raise ValueError(f"Writable property {field_id!r} has an invalid hierarchy declaration")
    if "from_hierarchy" in constraints:
        derived = constraints["from_hierarchy"]
        if (
            value_type != "string"
            or not isinstance(derived, Mapping)
            or set(derived) != {"field", "ancestor_property", "ancestor_value"}
            or any(not isinstance(item, str) or not item.strip() for item in derived.values())
        ):
            raise ValueError(f"Writable property {field_id!r} has an invalid from_hierarchy")
    if "progress" in constraints:
        try:
            property_progress.check_shape(value_type, constraints["progress"])
        except property_progress.ProgressDefinitionError as error:
            raise ValueError(f"Writable property {field_id!r}: {error}") from error
