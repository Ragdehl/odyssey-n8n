"""Shared canonical note-type classification helpers."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# Metadata a semantic write may change like a declared property. Every other metadata field is
# owned by Core (identity, type, lifecycle, provenance) or by its own capability (tags).
WRITABLE_METADATA_FIELDS = frozenset({"aliases", "facets"})


def declared_facet_ids(note_type: Mapping[str, Any]) -> tuple[str, ...]:
    """Return the IDs of the optional facets (roles) a type declares, in schema order."""
    return tuple(
        item["id"]
        for item in note_type.get("facets", ())
        if isinstance(item, Mapping) and isinstance(item.get("id"), str)
    )


def effective_properties(
    note_type: Mapping[str, Any], active_facets: Any
) -> tuple[Mapping[str, Any], ...]:
    """Return the properties that apply to a note: its type's own plus its active facets'.

    Stored values of an inactive facet's properties are kept in the note; they only stop being
    presented and edited as current properties until the facet is active again.
    """
    active = set(active_facets) if isinstance(active_facets, (list, tuple)) else set()
    return tuple(
        item
        for item in note_type.get("properties", ())
        if isinstance(item, Mapping) and (item.get("facet") is None or item.get("facet") in active)
    )


def activate_written_facets(
    note_type: Mapping[str, Any], current_facets: Any, written_fields: Any
) -> list[str] | None:
    """Return the facet list after writing ``written_fields``, or None when it is unchanged.

    A value written to a facet property means that facet applies to the note, so its facet is
    activated; facets already active keep their order.
    """
    facets = list(current_facets) if isinstance(current_facets, (list, tuple)) else []
    added = False
    for item in note_type.get("properties", ()):
        facet = item.get("facet") if isinstance(item, Mapping) else None
        if facet is not None and item.get("id") in written_fields and facet not in facets:
            facets.append(facet)
            added = True
    return facets if added else None


def writable_field_definition(
    schema: Mapping[str, Any], note_type: Mapping[str, Any], field: str
) -> Mapping[str, Any] | None:
    """Return the definition a write uses for ``field`` on a note of ``note_type``.

    A property declared by the type wins; otherwise a writable metadata field declared in the
    schema's ``metadata_fields`` applies to every type alike.
    """
    for item in note_type.get("properties", ()):
        if isinstance(item, Mapping) and item.get("id") == field:
            return item
    if field in WRITABLE_METADATA_FIELDS:
        for item in schema.get("metadata_fields", ()):
            if isinstance(item, Mapping) and item.get("id") == field:
                return item
    return None


def canonical_type_definitions(schema: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
    """Return the canonical type registry or fail when the schema shape is unusable."""
    try:
        types = tuple(schema["types"])
    except (KeyError, TypeError) as error:
        raise ValueError("Canonical schema has unusable type data") from error
    if not types or any(not isinstance(item, Mapping) for item in types):
        raise ValueError("Canonical schema has unusable type data")
    return types


def ordinary_type_definitions(schema: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
    """Return canonical types owned by ordinary semantic Note behavior."""
    return tuple(item for item in canonical_type_definitions(schema) if "managed_by" not in item)


# Apps whose notes are the person's own content and are browsed in Hades like any note (Edgar,
# 24/12: a Reminder is a note). Their types are listed, counted and filtered there, but stay
# managed: only the owning app writes them. Calendar day anchors are structural and stay hidden.
LISTED_MANAGED_APPS = frozenset({"reminders"})


def listed_type_definitions(schema: Mapping[str, Any]) -> tuple[Mapping[str, Any], ...]:
    """Ordinary types plus the managed types whose app lists its notes in the notes browser."""
    return tuple(
        item
        for item in canonical_type_definitions(schema)
        if "managed_by" not in item or item.get("managed_by") in LISTED_MANAGED_APPS
    )


def ordinary_type_ids(schema: Mapping[str, Any]) -> frozenset[str]:
    """Return validated IDs for ordinary semantic types only."""
    values = tuple(item.get("id") for item in ordinary_type_definitions(schema))
    if not values or not all(isinstance(value, str) and value for value in values):
        raise ValueError("Canonical schema has unusable type data")
    return frozenset(values)


def approved_application_type_definitions(
    schema: Mapping[str, Any],
) -> tuple[Mapping[str, Any], ...]:
    """Return only app-managed note resources whose owning app is in the current MVP scope.

    Calendar is the sole app-managed write surface approved in the active MVP. Other managers
    remain unavailable even if a future test schema declares them; their product scope needs its
    own approval and capability contract.
    """
    return tuple(
        item for item in canonical_type_definitions(schema) if item.get("managed_by") == "calendar"
    )


def is_application_managed_type(schema: Mapping[str, Any], type_id: str) -> bool:
    """Return whether one canonical type has an application-owned deterministic lifecycle."""
    return any(
        item.get("id") == type_id and "managed_by" in item
        for item in canonical_type_definitions(schema)
    )
