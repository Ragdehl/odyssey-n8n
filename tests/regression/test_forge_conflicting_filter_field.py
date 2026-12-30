"""Hefesto proposes a property whose id is already a filter field of another type (live, 28/12/2026).

Quirón corrections live check on a synthetic B account: asked for «una propiedad de prioridad con
los valores alta, media y baja» on Objetivo, Hefesto proposed ``goal.priority`` as a filterable
string enum. ``priority`` is already a filterable ``integer`` of ``project`` and ``task``.
``compose_evolve_proposal`` accepted it, so the draft looked fine, but every simulation child and
the publication failed when the runtime built its capabilities («Schema declares conflicting
filter field: 'priority'»): the person read «falló por un problema técnico» and publication was
rolled back.

Fixed 28/12: publish compatibility also builds the planner capabilities, the same technical
NoteSchema contract the runtime applies on load, so Hefesto is told at once that the change is
not accepted (``apply_changes`` returns the error to it) and can choose another id or reuse the
existing field. No semantic rule: a compatible property with the same id is still accepted.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from odyssey_core.forge import ForgeError, compose_evolve_proposal

SCHEMA = json.loads(
    (Path(__file__).parents[2] / "config/note-schema.json").read_text(encoding="utf-8")
)


def _goal_change(priority: dict) -> list[dict]:
    """The live turn's ``create_property`` on Goal (a native type of the schema since 29/12)."""
    return [
        {
            "kind": "create_property",
            "type_id": "goal",
            "facet_proposal": None,
            "property_proposals": [priority],
        },
    ]


def _priority(value_type: str, constraints: dict) -> dict:
    full = {
        "enum": None,
        "format": None,
        "hierarchy": None,
        "maximum": None,
        "minimum": None,
        "target_types": None,
        "unique_items": None,
    }
    return {
        "id": "priority",
        "name": "Priority",
        "value_type": value_type,
        "definition": "Priority explicitly assigned by the person. Do not infer it.",
        "meaning": "User-assigned importance of the goal.",
        "facet": None,
        "format_label": "",
        "presentation": {"names": {"es": "Prioridad", "en": "Priority"}},
        "constraints": {**full, **constraints},
    }


def test_a_property_conflicting_with_another_types_filter_field_is_refused_at_proposal():
    with pytest.raises(ForgeError, match="conflicting filter field"):
        compose_evolve_proposal(
            copy.deepcopy(SCHEMA),
            _goal_change(_priority("string", {"enum": ["alta", "media", "baja"]})),
        )


def test_a_compatible_property_with_the_same_id_is_still_accepted():
    existing = next(
        p
        for t in SCHEMA["types"]
        if t["id"] == "task"
        for p in t["properties"]
        if p["id"] == "priority"
    )
    candidate = compose_evolve_proposal(
        copy.deepcopy(SCHEMA),
        _goal_change(_priority("integer", copy.deepcopy(existing.get("constraints", {})))),
    )
    goal = next(t for t in candidate["types"] if t["id"] == "goal")
    assert any(p["id"] == "priority" for p in goal["properties"])
