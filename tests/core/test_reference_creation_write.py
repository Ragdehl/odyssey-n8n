"""«Crear nueva nota» with Hermes (Edgar, 26/12/2026): the confirmed note through an ordinary WRITE.

The person confirmed name and type for a grey reference of an existing fact. The WRITE creates
the note with what the evidence supports, and Core points that reference at it in the same
batch: both persist or neither. Undo restores every image the write changed, only while nothing
changed since. Consequences checked through the real Core application boundary.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

import odyssey_core.application as application
from odyssey_core.atomic_facts import FactReference, append_atomic_facts, parse_atomic_facts
from odyssey_core.direct_note_mutations import DirectNoteMutationError, DirectNoteMutationService
from odyssey_core.notes import parse_note
from odyssey_core.request_planning import ReferenceBinding, RequestPlan, WriteAction
from odyssey_core.storage import VaultRepository
from odyssey_core.write_proposals import lower_write_proposal
from tests.core.test_relational_application import domain_markdown_paths, run, write_note

ROOT = Path(__file__).parents[2]
NOW = "2026-12-26T10:00:00Z"
SOURCE = "people/ada.md"


@pytest.fixture
def schema() -> dict[str, Any]:
    return json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )


def _vault(tmp_path: Path) -> Path:
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/tomeu.md", "tomeu-casals", "Tomeu Casals", "")
    body = append_atomic_facts(
        "",
        ("Ada dined with her uncle Tomeu, a carpenter.",),
        "unit-original",
        (0,),
        NOW,
        references_by_fact=(
            (
                FactReference(
                    "participant", "Tomeu", None, "uncle of Ada", "ambiguous", ("tomeu-casals",)
                ),
            ),
        ),
    )
    write_note(vault, SOURCE, "ada", "Ada", body)
    return vault


def _binding(vault: Path, **changes: Any) -> ReferenceBinding:
    raw = (vault / SOURCE).read_text(encoding="utf-8")
    note = parse_note(raw)
    fact = parse_atomic_facts(note.content)[0]
    values = {
        "note_id": "ada",
        "note_path": SOURCE,
        "fact_locator": fact.locator,
        "reference_index": 0,
        "expected_revision": note.metadata["revision"],
        "expected_source_hash": hashlib.sha256(raw.encode()).hexdigest(),
        "new_name": "Tomeu",
        "new_type": "person",
    }
    values.update(changes)
    return ReferenceBinding(**values)


def _plan(schema: dict, binding: ReferenceBinding, profesion: str = "carpintero") -> RequestPlan:
    plan = lower_write_proposal(
        bindings=(
            {"ref": "r0", "state": "new", "type": "person", "mention": "Tomeu", "name": "Tomeu"},
        ),
        fact_result={"fact": None},
        property_result={
            "properties": [
                {"target_ref": "r0", "field": "profesion", "op": "set", "value": profesion}
            ]
        },
        schema=schema,
        occurrence_date=None,
    )
    actions = tuple(
        replace(action, reference_binding=binding) if isinstance(action, WriteAction) else action
        for action in plan.actions
    )
    return replace(plan, actions=actions)


def _notes(vault: Path) -> dict[str, list[Any]]:
    found: dict[str, list[Any]] = {}
    for path in domain_markdown_paths(vault):
        note = parse_note(path.read_text(encoding="utf-8"))
        found.setdefault(note.metadata["name"], []).append(note)
    return found


def test_the_note_its_properties_and_the_link_persist_together(tmp_path, schema) -> None:
    vault = _vault(tmp_path)
    result = run(vault, schema, _plan(schema, _binding(vault)))
    assert result.status is application.ApplicationStatus.COMPLETED, result.action_results
    notes = _notes(vault)
    created = notes["Tomeu"]
    assert len(created) == 1  # one new note; the homonym-like «Tomeu Casals» is untouched
    assert created[0].metadata["profesion"] == "carpintero"
    reference = parse_atomic_facts(notes["Ada"][0].content)[0].references[0]
    assert reference.target_id == created[0].metadata["id"]
    assert reference.candidate_ids == () and reference.reason is None
    assert parse_atomic_facts(notes["Ada"][0].content)[0].text == (
        "Ada dined with her uncle Tomeu, a carpenter."
    )
    assert notes["Ada"][0].metadata["revision"] == 2
    creation = result.action_results[0].reference_creation
    assert creation["created_note_id"] == created[0].metadata["id"]
    assert creation["previous_reference"] == {
        "role": "participant",
        "reason": "ambiguous",
        "candidate_ids": ["tomeu-casals"],
    }
    assert SOURCE in creation["changes"] and len(creation["changes"]) == 2


def test_a_stale_source_or_a_taken_reference_writes_nothing(tmp_path, schema) -> None:
    vault = _vault(tmp_path)
    before = {path: path.read_text() for path in domain_markdown_paths(vault)}
    stale = _binding(vault, expected_source_hash="0" * 64)
    result = run(vault, schema, _plan(schema, stale))
    assert result.status is not application.ApplicationStatus.COMPLETED
    assert result.action_results[0].reason == "REFERENCE_BINDING_STALE"
    assert {path: path.read_text() for path in domain_markdown_paths(vault)} == before
    # The reference index points at nothing pending: the created note is rolled back too.
    missing = _binding(vault, reference_index=3)
    result = run(vault, schema, _plan(schema, missing))
    assert result.status is not application.ApplicationStatus.COMPLETED
    assert result.action_results[0].reason == "REFERENCE_BINDING_UNAVAILABLE"
    assert {path: path.read_text() for path in domain_markdown_paths(vault)} == before


def test_a_retry_after_success_cannot_create_a_second_note(tmp_path, schema) -> None:
    vault = _vault(tmp_path)
    binding = _binding(vault)
    assert run(vault, schema, _plan(schema, binding)).status is (
        application.ApplicationStatus.COMPLETED
    )
    again = run(vault, schema, _plan(schema, binding))
    assert again.status is not application.ApplicationStatus.COMPLETED
    assert len(_notes(vault)["Tomeu"]) == 1


def _service(vault: Path, schema: dict) -> DirectNoteMutationService:
    return DirectNoteMutationService(VaultRepository(vault), schema, object(), None)


def test_undo_restores_every_image_and_soft_deletes_the_created_note(tmp_path, schema) -> None:
    vault = _vault(tmp_path)
    original = (vault / SOURCE).read_text()
    result = run(vault, schema, _plan(schema, _binding(vault)))
    record = dict(result.action_results[0].reference_creation)
    undone = _service(vault, schema).undo_reference_creation(
        record=record, request_id="undo-1", actor="test", now=NOW
    )
    assert undone.operation == "reference_creation_undone"
    source = parse_note((vault / SOURCE).read_text())
    assert source.content == parse_note(original).content  # pending again, with its candidate
    assert source.metadata["revision"] == 3  # revisions only move forward
    created = next(
        parse_note(path.read_text())
        for path in vault.rglob("*.md")
        if parse_note(path.read_text()).metadata.get("id") == record["created_note_id"]
    )
    assert created.metadata["deleted"] is True
    with pytest.raises(DirectNoteMutationError, match="UNDO_UNAVAILABLE"):
        _service(vault, schema).undo_reference_creation(
            record=record, request_id="undo-2", actor="test", now=NOW
        )


def test_undo_refuses_after_a_later_change(tmp_path, schema) -> None:
    vault = _vault(tmp_path)
    result = run(vault, schema, _plan(schema, _binding(vault)))
    record = dict(result.action_results[0].reference_creation)
    path = next(p for p in record["changes"] if p != SOURCE)
    (vault / path).write_text((vault / path).read_text().replace("carpintero", "ebanista"))
    before = {p: (vault / p).read_text() for p in record["changes"]}
    with pytest.raises(DirectNoteMutationError, match="UNDO_UNAVAILABLE"):
        _service(vault, schema).undo_reference_creation(
            record=record, request_id="undo-1", actor="test", now=NOW
        )
    assert {p: (vault / p).read_text() for p in record["changes"]} == before
