"""Regression spec (user, 20/12): text properties repeat what the hierarchy chain already says.

A Location linked through contained_in also stored country/region/municipality as free text, so
Hades showed the same level twice and a stale text could contradict the chain. Expected generic
capability, driven only by NoteSchema data (``constraints.from_hierarchy`` names the hierarchy
field and the property value of the wanted level; no type or geographic logic in code):

- the detail names the note of that level on read (the note itself included) and never stores it;
- it says whether a stored text agrees (case, accents, spacing and aliases ignored) or differs;
- without a matching level there is no derived value;
- malformed declarations are refused by the schema validator and the planner capabilities.
"""

from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path

import pytest

from odyssey_core.planner_capabilities import build_write_capabilities
from tests.core.test_note_queries import ROOT, Embedder, service, write

DAY = "2026-12-20T00:00:00Z"
_spec = importlib.util.spec_from_file_location(
    "validate_note_schema", ROOT / "scripts/validate_note_schema.py"
)
validator = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(validator)


@pytest.fixture(name="schema")
def _schema() -> dict:
    return json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def _vault(tmp_path: Path, schema: dict):
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    rows = [
        ("europa", "Europa", None, "continent", {}, []),
        ("espana", "España", "europa", "country", {}, ["Spain"]),
        ("region-x", "Región X", "espana", "region", {}, []),
        ("pueblo-x", "Pueblo X", "region-x", "municipality", {}, []),
        (
            "barrio-x",
            "Barrio X",
            "pueblo-x",
            "neighborhood",
            {"country": "  españa ", "region": "Otra Región"},
            [],
        ),
        ("barrio-y", "Barrio Y", "pueblo-x", "neighborhood", {"country": "Spain"}, []),
        ("suelto", "Lugar suelto", None, "other", {"country": "España"}, []),
    ]
    for note_id, name, parent, kind, texts, aliases in rows:
        write(
            vault,
            f"locations/{note_id}.md",
            note_id,
            name,
            "",
            updated=DAY,
            note_type="location",
            aliases=aliases,
            properties={
                "location_type": kind,
                **({"contained_in": parent} if parent else {}),
                **texts,
            },
        )
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    return notes, vault


def _fields(notes, note_id: str) -> dict:
    detail = notes.details((note_id,))[note_id]
    return {field["id"]: field for field in detail.editable_properties}


def test_text_levels_are_named_from_the_chain_on_read(tmp_path, schema) -> None:
    notes, vault = _vault(tmp_path, schema)
    before = {path: path.read_bytes() for path in vault.rglob("*.md")}

    fields = _fields(notes, "barrio-x")

    assert fields["country"]["derived"] == {
        "id": "espana",
        "name": "España",
        "type": "location",
        "matches_stored": True,
    }
    assert fields["region"]["derived"]["id"] == "region-x"
    assert fields["region"]["derived"]["matches_stored"] is False
    assert fields["municipality"]["derived"] == {
        "id": "pueblo-x",
        "name": "Pueblo X",
        "type": "location",
        "matches_stored": None,
    }
    assert fields["neighborhood"]["derived"]["id"] == "barrio-x"
    assert fields["continent"]["derived"]["id"] == "europa"
    assert "derived" not in fields["street"]
    assert "derived" not in fields["contained_in"]
    assert {path: path.read_bytes() for path in vault.rglob("*.md")} == before


def test_alias_agrees_and_a_place_without_chain_has_no_derived_value(tmp_path, schema) -> None:
    notes, _ = _vault(tmp_path, schema)
    assert _fields(notes, "barrio-y")["country"]["derived"]["matches_stored"] is True
    assert "derived" not in _fields(notes, "suelto")["country"]


def _with(schema: dict, constraint: object, *, field: str = "country") -> dict:
    changed = copy.deepcopy(schema)
    location = next(item for item in changed["types"] if item["id"] == "location")
    prop = next(item for item in location["properties"] if item["id"] == field)
    prop.setdefault("constraints", {})["from_hierarchy"] = constraint
    return changed


@pytest.mark.parametrize(
    ("constraint", "field"),
    [
        ({"field": "contained_in", "ancestor_property": "location_type"}, "country"),
        (
            {"field": "street", "ancestor_property": "location_type", "ancestor_value": "x"},
            "country",
        ),
        ({"field": "contained_in", "ancestor_property": "nope", "ancestor_value": "x"}, "country"),
        (
            {"field": "contained_in", "ancestor_property": "location_type", "ancestor_value": "x"},
            "postal_codes",
        ),
    ],
)
def test_malformed_declarations_are_refused(schema, constraint, field) -> None:
    with pytest.raises(validator.SchemaValidationError):
        validator.validate_schema(_with(schema, constraint, field=field))


def test_planner_capabilities_accept_the_declaration_and_refuse_bad_shapes(schema) -> None:
    build_write_capabilities(schema)
    with pytest.raises(ValueError, match="from_hierarchy"):
        build_write_capabilities(_with(schema, ["contained_in"]))


def test_forge_may_add_or_remove_from_hierarchy_on_an_existing_property(schema) -> None:
    """DEV publication 20/12: Forja refused the declaration as a constraint change. It restricts
    no stored value, so it is compatible; any other constraint change is still refused."""
    from odyssey_core.forge import ForgeError, validate_publish_compatibility

    before = copy.deepcopy(schema)
    for prop in next(t for t in before["types"] if t["id"] == "location")["properties"]:
        (prop.get("constraints") or {}).pop("from_hierarchy", None)
        if prop.get("constraints") == {}:
            prop.pop("constraints")
    validate_publish_compatibility(before, schema)
    validate_publish_compatibility(schema, before)
    stricter = copy.deepcopy(schema)
    country = next(
        p
        for p in next(t for t in stricter["types"] if t["id"] == "location")["properties"]
        if p["id"] == "country"
    )
    country["constraints"]["enum"] = ["España"]
    with pytest.raises(ForgeError, match="constraints cannot change"):
        validate_publish_compatibility(schema, stricter)


def test_forge_property_edit_keeps_keys_the_proposal_does_not_produce(schema) -> None:
    """Found 21/12 while extending Forja: editing a property rebuilt it from Hefesto's proposal
    and dropped ``calendar_role``, which publication compatibility does not compare."""
    from odyssey_core.forge import compose_hefesto_proposal

    event = next(t for t in schema["types"] if t["id"] == "event")
    field = next(p for p in event["properties"] if "calendar_role" in p)
    proposal = {
        "id": field["id"],
        "name": "Estado",
        "meaning": "Estado actual.",
        "definition": "Estado actual del evento.",
        "value_type": field["value_type"],
        "constraints": {},
        "format_label": "",
        "presentation": {"names": {}, "short_descriptions": {}},
        "facet": None,
    }
    candidate = compose_hefesto_proposal(
        schema,
        {"kind": "edit_property", "type_id": "event", "property_id": field["id"]},
        {
            "outcome": "change",
            "type_proposal": None,
            "facet_proposal": None,
            "property_proposals": [proposal],
            "selected_property_ids": [field["id"]],
        },
    )
    edited = next(
        p
        for p in next(t for t in candidate["types"] if t["id"] == "event")["properties"]
        if p["id"] == field["id"]
    )
    assert edited["calendar_role"] == field["calendar_role"]
    assert edited["description"] == "Estado actual del evento."
