"""Additive upgrade of a workspace's published NoteSchema from the product template.

A workspace keeps its own published schema (Forge edits included); the product template is only
copied once. Declarative Calendar metadata, optional Calendar properties and native types added
later reach existing workspaces here, under the same compatibility contract as a Forge publication: roles
only where the published property is still exactly the template's (same id, value type,
requirement and constraints), and only optional properties that the workspace lacks.
"""

from __future__ import annotations

import copy
from collections.abc import Mapping
from typing import Any

from odyssey_core.forge import ForgeError, validate_publish_compatibility

# Declarative Calendar projection metadata (see scripts/validate_note_schema.py).
CALENDAR_KEYS = ("calendar_role", "calendar_hidden_values", "calendar_open_values")
_STABLE_KEYS = ("id", "value_type", "required", "constraints")


def upgrade_published_schema(
    active: Mapping[str, Any], template: Mapping[str, Any]
) -> dict[str, Any] | None:
    """Return the upgraded schema, or None when nothing applies or it would not be compatible."""
    candidate = copy.deepcopy(dict(active))
    template_types = {item.get("id"): item for item in template.get("types", ())}
    changed = False
    # Optional metadata fields new in the template (e.g. facets) are appended: no stored note
    # holds them yet, so no note changes meaning. Required ones would need a real migration.
    published_metadata = {item.get("id") for item in candidate.get("metadata_fields", ())}
    for origin in template.get("metadata_fields", ()):
        if origin.get("id") not in published_metadata and origin.get("required") is False:
            candidate.setdefault("metadata_fields", []).append(copy.deepcopy(origin))
            changed = True
    for note_type in candidate.get("types", ()):
        source = template_types.get(note_type.get("id"))
        # Application-managed types are never changed outside their application.
        if source is None or note_type.get("managed_by") or source.get("managed_by"):
            continue
        source_properties = {item.get("id"): item for item in source.get("properties", ())}
        published_ids = {item.get("id") for item in note_type.get("properties", ())}
        # Optional Calendar properties new in the template (e.g. recurrence) are appended. Forge
        # never removes a property, so an absent one was never chosen away by the user.
        for origin in source.get("properties", ()):
            if (
                "calendar_role" in origin
                and origin.get("id") not in published_ids
                and origin.get("required") is False
            ):
                note_type.setdefault("properties", []).append(copy.deepcopy(origin))
                changed = True
        for prop in note_type.get("properties", ()):
            origin = source_properties.get(prop.get("id"))
            if origin is None or "calendar_role" not in origin:
                continue
            missing = [key for key in CALENDAR_KEYS if key in origin and key not in prop]
            if not missing:
                continue
            if any(prop.get(key) != origin.get(key) for key in _STABLE_KEYS):
                continue
            if "calendar_role" in prop and prop["calendar_role"] != origin["calendar_role"]:
                continue
            for key in missing:
                prop[key] = copy.deepcopy(origin[key])
            changed = True
    if changed:
        baseline = copy.deepcopy(dict(active))
        baseline["metadata_fields"] = candidate.get("metadata_fields", [])
        try:
            validate_publish_compatibility(baseline, candidate)
        except ForgeError:
            return None
    # An application-managed type that ships with the template and is absent from the published
    # schema (e.g. Reminders, 24/12) is added whole: no stored note can have it yet, Forge never
    # adds or edits managed types, and only its application writes such notes.
    published_types = {item.get("id") for item in candidate.get("types", ())}
    for type_id, source in template_types.items():
        if source.get("managed_by") and type_id not in published_types:
            candidate.setdefault("types", []).append(copy.deepcopy(source))
            changed = True
    # A native ordinary type new in the template (e.g. Goal and Knowledge, 29/12) is added whole
    # when the workspace lacks a type with that id: Forge never removes a type, so an absent one
    # was never chosen away, and no stored note can have it yet. A type the person already has
    # under that id (created with Hefesto or for an agent) is theirs and is never touched. Each
    # addition must keep the published schema valid (e.g. a filter field id the person already
    # uses differently); a native type that would not is left out, never forced.
    native = [
        copy.deepcopy(source)
        for type_id, source in template_types.items()
        if not source.get("managed_by") and type_id not in published_types
    ]
    added = _compatible_additions(candidate, native)
    if added:
        candidate.setdefault("types", []).extend(added)
        changed = True
    return candidate if changed else None


def _compatible_additions(
    published: Mapping[str, Any], additions: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """The new types that keep ``published`` a valid schema: all together, else each alone."""
    if not additions:
        return []

    def fits(types: list[dict[str, Any]]) -> bool:
        trial = copy.deepcopy(dict(published))
        trial.setdefault("types", []).extend(copy.deepcopy(types))
        try:
            validate_publish_compatibility(published, trial)
        except ForgeError:
            return False
        return True

    if fits(additions):
        return additions
    kept: list[dict[str, Any]] = []
    for item in additions:
        if fits([*kept, item]):
            kept.append(item)
    return kept
