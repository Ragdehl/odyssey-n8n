"""Generic facets: optional roles a type declares, active per note, never a second identity."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from odyssey_core.forge import ForgeError, validate_publish_compatibility
from odyssey_core.materialization import _stage_structured_mutations
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.notes import Note, parse_note
from odyssey_core.notes.validation import NoteValidationError, validate_note
from odyssey_core.request_planning import PropertyChange
from odyssey_core.schema_types import activate_written_facets, effective_properties
from odyssey_core.schema_upgrade import upgrade_published_schema
from scripts.validate_note_schema import SchemaValidationError, validate_schema
from tests.core.test_direct_note_mutations import build, mutation_tokens

ROOT = Path(__file__).resolve().parents[2]
NOW = "2026-09-26T10:00:00Z"


def _schema() -> dict:
    return json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def _with_client_facet(schema: dict) -> dict:
    """Give the ordinary person type one synthetic facet with one optional property."""
    person = next(item for item in schema["types"] if item["id"] == "person")
    person["facets"] = [
        {"id": "client", "name": "Client", "description": "The person buys from the user."}
    ]
    person["properties"].append(
        {
            "id": "client_since",
            "value_type": "string",
            "required": False,
            "filterable": True,
            "description": "Year the person became a client.",
            "facet": "client",
        }
    )
    return schema


def _person(**extra) -> Note:
    metadata = {
        "id": "ada",
        "name": "Ada",
        "type": "person",
        "created_at": NOW,
        "updated_at": NOW,
        "created_by": {"human": None, "app": "test"},
        "updated_by": {"human": None, "app": "test"},
        "revision": 1,
        "schema_version": 3,
        "aliases": [],
        "tags": [],
    }
    metadata.update(extra)
    return Note(metadata, "")


def test_schema_validator_accepts_facets_and_rejects_technical_collisions() -> None:
    schema = _with_client_facet(_schema())
    validate_schema(schema)

    undeclared = copy.deepcopy(schema)
    next(t for t in undeclared["types"] if t["id"] == "person")["properties"][-1]["facet"] = "x"
    with pytest.raises(SchemaValidationError, match="undeclared facet"):
        validate_schema(undeclared)

    required = copy.deepcopy(schema)
    next(t for t in required["types"] if t["id"] == "person")["properties"][-1]["required"] = True
    with pytest.raises(SchemaValidationError, match="must be optional"):
        validate_schema(required)

    duplicate = copy.deepcopy(schema)
    person = next(t for t in duplicate["types"] if t["id"] == "person")
    person["facets"].append(dict(person["facets"][0]))
    with pytest.raises(SchemaValidationError, match="duplicate facet id"):
        validate_schema(duplicate)

    shadowing = copy.deepcopy(schema)
    next(t for t in shadowing["types"] if t["id"] == "person")["properties"].append(
        {"id": "facets", "value_type": "string", "required": False, "description": "x"}
    )
    with pytest.raises(SchemaValidationError, match="reuse metadata field ids"):
        validate_schema(shadowing)


def test_note_lists_only_declared_facets_and_keeps_inactive_values() -> None:
    schema = _with_client_facet(_schema())
    validate_note(_person(facets=["client"], client_since="2024"), schema)
    # Deactivated: the stored value stays valid and is kept.
    validate_note(_person(facets=[], client_since="2024"), schema)
    with pytest.raises(NoteValidationError, match="Facets not declared"):
        validate_note(_person(facets=["supplier"]), schema)


def test_effective_properties_and_activation_are_generic() -> None:
    person = next(t for t in _with_client_facet(_schema())["types"] if t["id"] == "person")
    base = {item["id"] for item in effective_properties(person, [])}
    assert "client_since" not in base
    assert "client_since" in {item["id"] for item in effective_properties(person, ["client"])}
    assert activate_written_facets(person, [], {"client_since"}) == ["client"]
    assert activate_written_facets(person, ["client"], {"client_since"}) is None
    assert activate_written_facets(person, None, {"relationship_to_user"}) is None


def test_update_staging_activates_the_facet_of_a_written_property() -> None:
    schema = _with_client_facet(_schema())
    staged, removed = _stage_structured_mutations(
        _person(), (PropertyChange("client_since", "set", "2024"),), (), schema
    )
    assert staged == {"client_since": "2024", "facets": ["client"]}
    assert removed == ()


def test_forge_keeps_facets_and_property_membership_stable() -> None:
    current = _with_client_facet(_schema())
    added = copy.deepcopy(current)
    person = next(t for t in added["types"] if t["id"] == "person")
    person["facets"].append({"id": "supplier", "name": "Supplier", "description": "Sells to us."})
    person["properties"].append(
        {
            "id": "supplier_terms",
            "value_type": "string",
            "required": False,
            "filterable": True,
            "description": "Payment terms.",
            "facet": "supplier",
        }
    )
    validate_publish_compatibility(current, added)

    removed = copy.deepcopy(current)
    next(t for t in removed["types"] if t["id"] == "person")["facets"] = []
    next(t for t in removed["types"] if t["id"] == "person")["properties"].pop()
    with pytest.raises(ForgeError):
        validate_publish_compatibility(current, removed)

    moved = copy.deepcopy(current)
    next(t for t in moved["types"] if t["id"] == "person")["properties"][-1].pop("facet")
    with pytest.raises(ForgeError, match="cannot change facet"):
        validate_publish_compatibility(current, moved)


def test_published_schema_receives_the_optional_facets_field_once() -> None:
    template = _schema()
    published = copy.deepcopy(template)
    published["metadata_fields"] = [f for f in published["metadata_fields"] if f["id"] != "facets"]
    upgraded = upgrade_published_schema(published, template)
    assert upgraded is not None
    assert [f["id"] for f in upgraded["metadata_fields"]][-1] == "facets"
    assert upgrade_published_schema(upgraded, template) is None


def test_direct_edit_activates_deactivates_and_keeps_facet_values(tmp_path: Path) -> None:
    repository, notes, service, schema = build(tmp_path)
    _with_client_facet(schema)
    path = "people/ada.md"

    revision, source_hash = mutation_tokens(repository, path)
    service.edit_metadata(
        note_id="ada",
        changes={"client_since": "2024"},
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="facet-on",
        actor="test",
        now=NOW,
    )
    metadata = parse_note(repository.read_text(path)).metadata
    assert metadata["facets"] == ["client"] and metadata["client_since"] == "2024"

    revision, source_hash = mutation_tokens(repository, path)
    service.edit_metadata(
        note_id="ada",
        changes={"facets": []},
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="facet-off",
        actor="test",
        now=NOW,
    )
    metadata = parse_note(repository.read_text(path)).metadata
    assert metadata["facets"] == [] and metadata["client_since"] == "2024"
    assert len(list(repository.list_markdown_paths())) == 1  # one identity, never a second note

    capabilities = NotesQueryService(repository, schema, notes.context_index).capabilities()
    person = next(item for item in capabilities.types if item["id"] == "person")
    assert [facet["id"] for facet in person["facets"]] == ["client"]
    assert next(p for p in person["properties"] if p["id"] == "client_since")["facet"] == "client"
