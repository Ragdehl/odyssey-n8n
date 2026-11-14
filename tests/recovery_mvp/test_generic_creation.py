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
from odyssey_core.notes import parse_note, validate_note
from odyssey_core.request_planning import render_semantic_write_planner_prompt
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads(
    (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
)
CONTEXT = {"date": "2026-11-14", "time": "12:00", "timezone": "Europe/Paris"}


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


def test_write_prompt_represents_explicit_creation_as_generic_record() -> None:
    """Creation intent is representable without existence assumptions or subject-specific rules."""
    prompt = render_semantic_write_planner_prompt(SCHEMA, CONTEXT)
    assert "An explicit request to create a new note is an ordinary `record` write" in prompt
    assert "do not require evidence that the note already exists" in prompt
    assert "regardless of subject wording, language, or schema type" in prompt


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
