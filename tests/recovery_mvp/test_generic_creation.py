"""Offline regressions for schema-driven record creation and trusted self binding."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from odyssey_core import (
    KnowledgeUnit,
    PersistenceOperation,
    SelectionCriteria,
    UnitTargetPreflight,
    WriteTargetOutcome,
    materialize_create,
)
from odyssey_core.notes import Note, parse_note, serialize_note, validate_note
from odyssey_core.request_planning import render_semantic_write_planner_prompt
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads(
    (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
)
CONTEXT = {"date": "2026-11-14", "time": "12:00", "timezone": "Europe/Paris"}


def _valid_note_metadata(
    *, note_id: str, name: str, note_type: str, created_at: str
) -> dict[str, object]:
    return {
        "id": note_id,
        "name": name,
        "type": note_type,
        "created_at": created_at,
        "updated_at": created_at,
        "created_by": {"human": None, "app": "synthetic-mvp-user"},
        "updated_by": {"human": None, "app": "synthetic-mvp-user"},
        "revision": 1,
        "schema_version": 3,
        "aliases": [],
        "tags": [],
    }


@pytest.mark.parametrize(
    ("name", "note_type", "content", "stable_id"),
    [
        ("Bicicleta roja", "vehicle", "Tiene dos ruedas y un timbre.", "bicycle-vehicle"),
        ("Libro de cocina", "book", "Incluye recetas de arroz.", "cooking-book"),
        ("Proyecto Faro", "project", "Preparar una guía de senderos.", "lighthouse-project"),
    ],
)
def test_explicit_record_creates_one_schema_valid_note_in_empty_vault(
    tmp_path: Path, name: str, note_type: str, content: str, stable_id: str
) -> None:
    """A generic record materializes exactly one requested subject in a previously empty vault."""
    vault_root = tmp_path / "vault"
    vault_root.mkdir()
    repository = VaultRepository(vault_root)
    assert repository.list_markdown_paths() == []
    unit = KnowledgeUnit(
        SelectionCriteria(name, name, note_type, (), None), "record", (), (), (content,), ()
    )
    target = UnitTargetPreflight(
        0,
        WriteTargetOutcome.CREATE,
        stable_id,
        name,
        f"{name} - {stable_id}.md",
    )

    result = materialize_create(
        unit,
        target,
        unit_index=0,
        repository=repository,
        schema=SCHEMA,
        actor="synthetic-mvp-user",
        now="2026-11-14T12:00:00+01:00",
    )

    assert result.operation is PersistenceOperation.CREATED
    assert repository.list_markdown_paths() == [target.path]
    note = parse_note(repository.read_text(target.path))
    validate_note(note, SCHEMA)
    assert note.metadata["id"] == stable_id
    assert note.metadata["name"] == name
    assert note.metadata["type"] == note_type
    assert note.content == content


def test_c09_creates_empty_schema_typed_vehicle_and_preserves_existing_vehicle(
    tmp_path: Path,
) -> None:
    """C09 materializes only the absent schema-selected identity beside an existing note."""
    vault_root = tmp_path / "vault"
    vehicles = vault_root / "vehicles"
    vehicles.mkdir(parents=True)
    red_path = "vehicles/bicicleta-roja.md"
    red_markdown = serialize_note(
        Note(
            _valid_note_metadata(
                note_id="bicycle-red",
                name="Bicicleta roja",
                note_type="vehicle",
                created_at="2026-11-14T11:00:00+01:00",
            ),
            "Tiene dos ruedas.\n",
        )
    )
    (vault_root / red_path).write_text(red_markdown, encoding="utf-8")
    repository = VaultRepository(vault_root)
    before_paths = repository.list_markdown_paths()
    before_red = repository.read_text(red_path)
    validate_note(parse_note(before_red), SCHEMA)
    assert before_paths == [red_path]

    name = "Bicicleta azul"
    note_type = "vehicle"
    unit = KnowledgeUnit(
        SelectionCriteria(name, name, note_type, (), None), "record", (), (), (), ()
    )
    target = UnitTargetPreflight(
        0,
        WriteTargetOutcome.CREATE,
        "bicycle-blue",
        name,
        "vehicles/bicicleta-azul.md",
    )

    result = materialize_create(
        unit,
        target,
        unit_index=0,
        repository=repository,
        schema=SCHEMA,
        actor="synthetic-mvp-user",
        now="2026-11-14T12:00:00+01:00",
    )

    assert result.operation is PersistenceOperation.CREATED
    assert result.id == "bicycle-blue"
    assert result.path == target.path
    assert result.revision == 1
    after_paths = repository.list_markdown_paths()
    assert after_paths == sorted([red_path, target.path])
    assert set(after_paths) - set(before_paths) == {target.path}
    assert set(before_paths) - set(after_paths) == set()
    assert repository.read_text(red_path) == before_red

    blue = parse_note(repository.read_text(target.path))
    validate_note(blue, SCHEMA)
    expected_metadata = _valid_note_metadata(
        note_id="bicycle-blue",
        name=name,
        note_type=note_type,
        created_at="2026-11-14T12:00:00+01:00",
    )
    assert blue.metadata == {
        key: value for key, value in expected_metadata.items() if key not in {"aliases", "tags"}
    }
    assert blue.content == ""


def test_write_prompt_represents_explicit_creation_as_generic_record() -> None:
    """Creation intent is representable without existence assumptions or subject-specific rules."""
    from odyssey_core.semantic_write import semantic_write_schema_definitions

    prompt = render_semantic_write_planner_prompt(SCHEMA, CONTEXT)
    identity_description = semantic_write_schema_definitions(SCHEMA)["semantic_identity"][
        "properties"
    ]["note_type"]["description"]
    assert "including a missing identity that Core may create" in identity_description
    assert "Core searches for each referenced identity before creating it" in prompt
    assert "Empty typed-note requests use one `record` with empty payload" in prompt
    assert "Use only `record`, `amend`, `remove`, or `delete`" in prompt


def test_invalid_schema_type_still_fails_closed_without_writing(tmp_path: Path) -> None:
    """The generic creation rule does not bypass canonical type validation."""
    vault_root = tmp_path / "vault"
    vault_root.mkdir()
    repository = VaultRepository(vault_root)
    unit = KnowledgeUnit(
        SelectionCriteria("Garden", "Garden", "unsupported-type", (), None),
        "record",
        (),
        (),
        ("A fact.",),
        (),
    )
    target = UnitTargetPreflight(0, WriteTargetOutcome.CREATE, "garden-id", "Garden", "Garden.md")

    with pytest.raises(ValueError):
        materialize_create(
            unit,
            target,
            unit_index=0,
            repository=repository,
            schema=SCHEMA,
            actor="synthetic-mvp-user",
            now="2026-11-14T12:00:00+01:00",
        )
    assert repository.list_markdown_paths() == []
