"""Deterministic coverage for bounded direct Notes mutation authority."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from uuid import uuid4

import pytest

from odyssey_core import direct_note_mutations as mutation_module
from odyssey_core.atomic_facts import FactReference, append_atomic_facts, parse_atomic_facts
from odyssey_core.context import ContextIndex
from odyssey_core.direct_note_mutations import (
    DirectNoteMutationError,
    DirectNoteMutationService,
    _ExactLocatorSelector,
)
from odyssey_core.fact_selection import FactCandidate
from odyssey_core.git_history import GitHistoryResult, HistoryStatus
from odyssey_core.identity_boundary import SelfBindingRepository
from odyssey_core.note_queries import NotesQueryError, NotesQueryService
from odyssey_core.notes import Note, parse_note, serialize_note
from odyssey_core.persistence import EntityPersistenceResult, PersistenceOperation
from odyssey_core.semantic import SemanticEntityIndex
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]
NOW = "2026-09-26T10:00:00Z"


class Embedder:
    """Provide fixed no-network vectors for the disposable Notes index."""

    model_name = "tests/direct-notes"
    model_version = "1"

    def embed_documents(self, texts):
        """Return one fixed vector per supplied text."""
        return [[1.0] for _ in texts]

    embed_queries = embed_documents


def write(vault: Path, path: str, note_id: str, name: str, body: str) -> None:
    """Write one schema-valid disposable canonical note."""
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        serialize_note(
            Note(
                {
                    "id": note_id,
                    "name": name,
                    "type": "person",
                    "created_at": NOW,
                    "updated_at": NOW,
                    "created_by": {"human": None, "app": "test"},
                    "updated_by": {"human": None, "app": "test"},
                    "revision": 1,
                    "schema_version": 3,
                    "aliases": [],
                    "tags": [],
                },
                body,
            )
        ),
        encoding="utf-8",
    )


def build(
    tmp_path: Path,
) -> tuple[VaultRepository, NotesQueryService, DirectNoteMutationService, dict]:
    """Build a disposable Markdown vault with its current derived Notes index."""
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    vault = tmp_path / "vault"
    vault.mkdir()
    write(
        vault,
        "people/ada.md",
        "ada",
        "Ada",
        append_atomic_facts(
            "Legacy prose.", ("Ada works at Airbus.", "Ada plays piano."), "first", (0, 1), NOW
        ),
    )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(repository, schema, Embedder())
    notes = NotesQueryService(repository, schema, index)
    return repository, notes, DirectNoteMutationService(repository, schema, notes, None), schema


def mutation_tokens(repository: VaultRepository, path: str) -> tuple[int, str]:
    """Return exact stale-write tokens from one disposable current note."""
    raw = repository.read_text(path)
    return parse_note(raw).metadata["revision"], hashlib.sha256(raw.encode()).hexdigest()


def test_optional_enum_property_can_be_explicitly_unset(tmp_path: Path) -> None:
    repository, _notes, service, schema = build(tmp_path)
    definition = {
        "id": "category",
        "value_type": "string",
        "required": False,
        "description": "Synthetic category",
        "constraints": {"enum": ["research", "personal"]},
    }
    next(item for item in schema["types"] if item["id"] == "person")["properties"].append(
        definition
    )
    path = "people/ada.md"
    original = repository.read_text(path)
    note = parse_note(original)
    note.metadata["category"] = "research"
    repository.replace_text_if_unchanged(path, original, serialize_note(note))
    revision, source_hash = mutation_tokens(repository, path)

    result = service.edit_metadata(
        note_id="ada",
        changes={"category": None},
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="unset-enum",
        actor="test",
        now=NOW,
    )

    assert result.operation == "metadata_updated"
    assert "category" not in parse_note(repository.read_text(path)).metadata


def test_task_completion_and_reopening_use_status_and_completed_at(tmp_path: Path) -> None:
    """Checkbox route (21/12): done sets status and completed_at; reopening clears the instant."""
    repository, _notes, service, _schema = build(tmp_path)
    task = Note(
        {
            "id": "plan-trip",
            "name": "Plan trip",
            "type": "task",
            "created_at": NOW,
            "updated_at": NOW,
            "created_by": {"human": None, "app": "test"},
            "updated_by": {"human": None, "app": "test"},
            "revision": 1,
            "schema_version": 3,
            "aliases": [],
            "tags": [],
            "status": "pending",
        },
        "",
    )
    path = "people/plan-trip.md"  # any existing folder: the type lives in the metadata
    repository.create_text(path, serialize_note(task))

    def edit(changes, request_id):
        revision, source_hash = mutation_tokens(repository, path)
        return service.edit_metadata(
            note_id="plan-trip",
            changes=changes,
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id=request_id,
            actor="test",
            now=NOW,
        )

    edit({"status": "completed", "completed_at": "2026-12-21T10:00:00+01:00"}, "done")
    done = parse_note(repository.read_text(path)).metadata
    assert (done["status"], done["completed_at"]) == ("completed", "2026-12-21T10:00:00+01:00")
    edit({"status": "pending", "completed_at": None}, "reopen")
    reopened = parse_note(repository.read_text(path)).metadata
    assert reopened["status"] == "pending" and "completed_at" not in reopened
    # Free text keeps its rule: an explicit null is still refused.
    with pytest.raises(DirectNoteMutationError, match="INVALID_METADATA_VALUE"):
        edit({"name": None}, "unset-name")


def test_optional_note_property_can_be_explicitly_unset(tmp_path: Path) -> None:
    repository, notes, service, schema = build(tmp_path)
    definition = {
        "id": "related_to",
        "value_type": "note",
        "required": False,
        "description": "Related person",
        "constraints": {"target_types": ["person"]},
    }
    next(item for item in schema["types"] if item["id"] == "person")["properties"].append(
        definition
    )
    write(repository.root, "people/grace.md", "grace", "Grace", "")
    path = "people/ada.md"
    original = repository.read_text(path)
    note = parse_note(original)
    note.metadata["related_to"] = "grace"
    repository.replace_text_if_unchanged(path, original, serialize_note(note))
    notes.context_index.rebuild(repository, schema, Embedder())
    revision, source_hash = mutation_tokens(repository, path)

    result = service.edit_metadata(
        note_id="ada",
        changes={"related_to": None},
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="unset-note",
        actor="test",
        now=NOW,
    )

    assert result.operation == "metadata_updated"
    assert "related_to" not in parse_note(repository.read_text(path)).metadata


def test_direct_notes_editor_accumulates_note_array_member_changes_in_order(tmp_path: Path) -> None:
    repository, _notes, service, schema = build(tmp_path)
    next(item for item in schema["types"] if item["id"] == "person")["properties"].append(
        {
            "id": "related",
            "value_type": "array[note]",
            "required": False,
            "description": "Related notes",
            "constraints": {"target_types": ["person"], "unique_items": True},
        }
    )
    write(repository.root, "people/grace.md", "grace", "Grace", "")
    write(repository.root, "people/rita.md", "rita", "Rita", "")
    write(repository.root, "people/noa.md", "noa", "Noa", "")
    write(repository.root, "people/cora.md", "cora", "Cora", "")
    path = "people/ada.md"
    original = repository.read_text(path)
    note = parse_note(original)
    note.metadata["related"] = ["grace"]
    repository.replace_text_if_unchanged(path, original, serialize_note(note))
    _notes.context_index.rebuild(repository, schema, Embedder())
    revision, source_hash = mutation_tokens(repository, path)

    result = service.edit_metadata(
        note_id="ada",
        changes={},
        member_changes=[
            {"field": "related", "op": "add_member", "value": "rita"},
            {"field": "related", "op": "add_member", "value": "noa"},
        ],
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="add-related",
        actor="test",
        now=NOW,
    )

    assert result.operation == "metadata_updated"
    assert parse_note(repository.read_text(path)).metadata["related"] == ["grace", "rita", "noa"]

    _notes.context_index.rebuild(repository, schema, Embedder())
    revision, source_hash = mutation_tokens(repository, path)
    result = service.edit_metadata(
        note_id="ada",
        changes={},
        member_changes=[
            {"field": "related", "op": "add_member", "value": "cora"},
            {"field": "related", "op": "remove_member", "value": "grace"},
        ],
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="add-remove-related",
        actor="test",
        now=NOW,
    )
    assert result.operation == "metadata_updated"
    assert parse_note(repository.read_text(path)).metadata["related"] == ["rita", "noa", "cora"]


def test_direct_notes_editor_rejects_mixed_replacement_and_rolls_back_invalid_destination(
    tmp_path: Path,
) -> None:
    repository, notes, service, schema = build(tmp_path)
    next(item for item in schema["types"] if item["id"] == "person")["properties"].append(
        {
            "id": "related",
            "value_type": "array[note]",
            "required": False,
            "description": "Related notes",
            "constraints": {"target_types": ["person"], "unique_items": True},
        }
    )
    write(repository.root, "people/rita.md", "rita", "Rita", "")
    path = "people/ada.md"
    original = repository.read_text(path)
    note = parse_note(original)
    note.metadata["related"] = ["ada"]
    repository.replace_text_if_unchanged(path, original, serialize_note(note))
    notes.context_index.rebuild(repository, schema, Embedder())
    revision, source_hash = mutation_tokens(repository, path)

    with pytest.raises(DirectNoteMutationError, match="INVALID_METADATA_CHANGES"):
        service.edit_metadata(
            note_id="ada",
            changes={"related": ["rita"]},
            member_changes=[
                {"field": "related", "op": "add_member", "value": "rita"},
            ],
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="mixed-related",
            actor="test",
            now=NOW,
        )
    with pytest.raises(DirectNoteMutationError):
        service.edit_metadata(
            note_id="ada",
            changes={},
            member_changes=[
                {"field": "related", "op": "add_member", "value": "missing-id"},
            ],
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="invalid-related-target",
            actor="test",
            now=NOW,
        )
    assert parse_note(repository.read_text(path)).metadata["related"] == ["ada"]
    assert parse_note(repository.read_text(path)).metadata["revision"] == revision


def test_nonrelational_metadata_edit_does_not_scan_unrelated_corrupt_note(tmp_path: Path) -> None:
    repository, _notes, service, _schema = build(tmp_path)
    (repository.root / "unrelated.md").write_text("not a canonical note", encoding="utf-8")
    revision, source_hash = mutation_tokens(repository, "people/ada.md")

    result = service.edit_metadata(
        note_id="ada",
        changes={"name": "Ada Lovelace"},
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="name-with-unrelated-corruption",
        actor="test",
        now=NOW,
    )

    assert result.operation == "metadata_updated"
    assert parse_note(repository.read_text("people/ada.md")).metadata["name"] == "Ada Lovelace"


def test_direct_fact_move_preserves_exact_fact_and_both_unrelated_bodies(tmp_path: Path) -> None:
    repository, _notes, service, _schema = build(tmp_path)
    destination_body = append_atomic_facts(
        "Destination prose.", ("Grace's prior fact.",), "grace-prior", (0,), NOW
    )
    write(repository.root, "people/grace.md", "grace", "Grace", destination_body)
    source_before = repository.read_text("people/ada.md")
    source_tokens = mutation_tokens(repository, "people/ada.md")
    destination_tokens = mutation_tokens(repository, "people/grace.md")
    source_note = parse_note(source_before)
    first = parse_atomic_facts(source_note.content)[0]
    moved_block = source_note.content[first.start : first.end]
    result = service.move_fact(
        source_note_id="ada",
        destination_note_id="grace",
        fact_locator=first.locator,
        expected_source_revision=source_tokens[0],
        expected_source_hash=source_tokens[1],
        expected_destination_revision=destination_tokens[0],
        expected_destination_hash=destination_tokens[1],
        request_id="move-test",
        actor="test",
        now=NOW,
    )
    source_after = parse_note(repository.read_text("people/ada.md")).content
    destination_after = parse_note(repository.read_text("people/grace.md")).content
    assert result.operation == "fact_moved"
    assert "Ada works at Airbus." not in source_after
    assert "Ada plays piano." in source_after
    assert "Destination prose." in destination_after
    assert "Grace's prior fact." in destination_after
    assert destination_after.count("Ada works at Airbus.") == 1
    assert moved_block in destination_after
    assert "# Added 26-09-2026" in destination_after
    assert destination_after.count("# Added 26-09-2026") == 1
    with pytest.raises(DirectNoteMutationError, match="FACT_UNAVAILABLE"):
        service.move_fact(
            source_note_id="ada",
            destination_note_id="grace",
            fact_locator=first.locator,
            expected_source_revision=source_tokens[0] + 1,
            expected_source_hash=hashlib.sha256(
                repository.read_text("people/ada.md").encode()
            ).hexdigest(),
            expected_destination_revision=destination_tokens[0] + 1,
            expected_destination_hash=hashlib.sha256(
                repository.read_text("people/grace.md").encode()
            ).hexdigest(),
            request_id="move-replay",
            actor="test",
            now=NOW,
        )
    assert parse_note(repository.read_text("people/ada.md")).content == source_after
    assert parse_note(repository.read_text("people/grace.md")).content == destination_after


def test_metadata_edit_preserves_identity_links_and_keeps_incremental_indexes_equal_to_rebuild(
    tmp_path: Path,
) -> None:
    """Edit a linked note in place and verify SQL/search/embedding projections stay coherent."""
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    vault = tmp_path / "vault"
    vault.mkdir()
    write(
        vault,
        "people/ada.md",
        "ada",
        "Ada",
        append_atomic_facts(
            "", ("Ada lives in Paris and knows [[people/source|Source]].",), "ada-fact", (0,), NOW
        ),
    )
    source_body = append_atomic_facts(
        "", ("[[people/ada|Ada]] is my colleague.",), "source", (0,), NOW
    )
    write(vault, "people/source.md", "source", "Source", source_body)
    repository = VaultRepository(vault)
    ada_raw = repository.read_text("people/ada.md")
    ada = parse_note(ada_raw)
    metadata = dict(ada.metadata)
    metadata.update(
        {"aliases": ["A. Lovelace"], "birth_date": "1815-12-10", "description": "Mathematician"}
    )
    repository.replace_text("people/ada.md", serialize_note(Note(metadata, ada.content)))
    calendar_note = Note(
        {
            "id": "date:2026-09-26",
            "name": "26 September 2026",
            "type": "calendar_day",
            "created_at": NOW,
            "updated_at": NOW,
            "created_by": {"human": None, "app": "test"},
            "updated_by": {"human": None, "app": "test"},
            "revision": 1,
            "schema_version": 3,
            "date": "2026-09-26",
        },
        "",
    )
    (vault / "calendar").mkdir()
    repository.create_text("calendar/2026-09-26.md", serialize_note(calendar_note))

    class StableEmbedder:
        model_name = "tests/metadata-edit"
        model_version = "1"

        def embed_documents(self, texts):
            return [
                [float((sum(text.encode("utf-8")) % 997) + 1), float(len(text) + 1)]
                for text in texts
            ]

        embed_queries = embed_documents

    embedder = StableEmbedder()
    context = ContextIndex(tmp_path / "runtime/context.sqlite3")
    semantic = SemanticEntityIndex(tmp_path / "runtime/semantic.sqlite3")
    context.rebuild(repository, schema, embedder)
    semantic.rebuild(repository, schema, embedder)
    notes = NotesQueryService(repository, schema, context)
    state_root = tmp_path / "state"
    state_root.mkdir()
    binding_repository = SelfBindingRepository(state_root, repository, schema)
    binding_repository.bind(str(uuid4()), "ada")
    service = DirectNoteMutationService(
        repository, schema, notes, None, self_binding_repository=binding_repository
    )
    before_revision, before_hash = mutation_tokens(repository, "people/ada.md")
    import sqlite3

    with sqlite3.connect(semantic.path) as db:
        before_embedding = db.execute("SELECT embedding FROM notes WHERE id='ada'").fetchone()[0]

    result = service.edit_metadata(
        note_id="ada",
        changes={"name": "Ada Byron", "birth_date": "1815-12-11", "description": "Writer"},
        expected_revision=before_revision,
        expected_source_hash=before_hash,
        request_id="edit-ada",
        actor="test",
        now=NOW,
    )
    assert result.operation == "metadata_updated"
    assert repository.read_text("people/ada.md").startswith("---")
    updated = parse_note(repository.read_text("people/ada.md"))
    assert updated.metadata["id"] == "ada"
    assert updated.metadata["name"] == "Ada Byron"
    assert updated.metadata["aliases"] == ["A. Lovelace"]
    assert updated.content == ada.content
    assert (vault / "people/ada.md").exists()
    assert binding_repository.is_bound_person("ada") is True
    with pytest.raises(DirectNoteMutationError, match="STALE_NOTE"):
        service.edit_metadata(
            note_id="ada",
            changes={"name": "Stale edit"},
            expected_revision=before_revision,
            expected_source_hash=before_hash,
            request_id="stale-edit",
            actor="test",
            now=NOW,
        )
    current_revision, current_hash = mutation_tokens(repository, "people/ada.md")
    with pytest.raises(DirectNoteMutationError, match="FIELD_NOT_EDITABLE"):
        service.edit_metadata(
            note_id="ada",
            changes={"aliases": ["A. Lovelace", "Ada Byron"]},
            expected_revision=current_revision,
            expected_source_hash=current_hash,
            request_id="implicit-alias",
            actor="test",
            now=NOW,
        )

    calendar_revision, calendar_hash = mutation_tokens(repository, "calendar/2026-09-26.md")
    with pytest.raises(DirectNoteMutationError, match="APP_MANAGED_PROPERTY"):
        service.edit_metadata(
            note_id="date:2026-09-26",
            changes={"date": "2026-09-27"},
            expected_revision=calendar_revision,
            expected_source_hash=calendar_hash,
            request_id="calendar-date-edit",
            actor="test",
            now=NOW,
        )

    context.refresh_notes(repository, schema, embedder, note_ids=("ada",))
    semantic.refresh_notes(repository, schema, embedder, note_ids=("ada",))
    assert context.query_sql(
        "SELECT value, value_type FROM properties WHERE note_id='ada' AND field='birth_date'"
    )["rows"] == [["1815-12-11", "date"]]
    assert context.query_sql("SELECT primary_name FROM notes WHERE id='ada'")["rows"] == [
        ["Ada Byron"]
    ]
    assert context.query_sql("SELECT aliases FROM note_projection WHERE note_id='ada'")["rows"] == [
        ['["A. Lovelace"]']
    ]
    assert context.query_sql("SELECT source_id, target_id FROM note_links WHERE target_id='ada'")[
        "rows"
    ] == [["source", "ada"]]
    assert context.query_sql("SELECT source_id, target_id FROM note_links WHERE source_id='ada'")[
        "rows"
    ] == [["ada", "source"]]
    assert notes.backlinks("ada").items[0].source.id == "source"
    page_result = notes.query(mode="local", query="Ada Byron", page_size=10)
    assert "ada" in [item.id for item in page_result.items]
    assert (
        notes.query(
            mode="local",
            query="",
            filters=[{"field": "birth_date", "op": "eq", "value": "1815-12-11"}],
            page_size=10,
        )
        .items[0]
        .id
        == "ada"
    )
    assert "ada" in [
        candidate.id for candidate in semantic.find_candidates(embedder, "Ada Byron", limit=3)
    ]
    with sqlite3.connect(semantic.path) as db:
        after_embedding = db.execute("SELECT embedding FROM notes WHERE id='ada'").fetchone()[0]
    assert before_embedding != after_embedding

    rebuilt_context = ContextIndex(tmp_path / "runtime/context-rebuilt.sqlite3")
    rebuilt_semantic = SemanticEntityIndex(tmp_path / "runtime/semantic-rebuilt.sqlite3")
    rebuilt_context.rebuild(repository, schema, embedder)
    rebuilt_semantic.rebuild(repository, schema, embedder)
    from odyssey_core.source_inventory import INDEX_CONTENT_DIGEST

    for incremental_path, rebuilt_path in (
        (context.path, rebuilt_context.path),
        (semantic.path, rebuilt_semantic.path),
    ):
        with sqlite3.connect(incremental_path) as first, sqlite3.connect(rebuilt_path) as second:
            assert (
                first.execute(
                    "SELECT value FROM metadata WHERE key=?", (INDEX_CONTENT_DIGEST,)
                ).fetchone()
                == second.execute(
                    "SELECT value FROM metadata WHERE key=?", (INDEX_CONTENT_DIGEST,)
                ).fetchone()
            )

    reopened = NotesQueryService(repository, schema, ContextIndex(context.path))
    assert reopened.detail("ada").note.name == "Ada Byron"
    assert reopened.backlinks("ada").total == 1


def test_direct_fact_move_rejects_edit_between_validation_and_intent(
    tmp_path: Path, monkeypatch
) -> None:
    repository, _notes, service, _schema = build(tmp_path)
    write(repository.root, "people/grace.md", "grace", "Grace", "Destination prose.")
    source_tokens = mutation_tokens(repository, "people/ada.md")
    destination_tokens = mutation_tokens(repository, "people/grace.md")
    source_before = repository.read_text("people/ada.md")
    destination_before = repository.read_text("people/grace.md")
    locator = parse_atomic_facts(parse_note(source_before).content)[0].locator
    original_read = repository.read_text
    reads = 0

    def edit_between_reads(path):
        nonlocal reads
        if path == "people/ada.md":
            reads += 1
            if reads == 2:
                (repository.root / path).write_text(
                    source_before + "\nExternal edit.\n", encoding="utf-8"
                )
        return original_read(path)

    monkeypatch.setattr(repository, "read_text", edit_between_reads)
    with pytest.raises(DirectNoteMutationError, match="STALE_NOTE"):
        service.move_fact(
            source_note_id="ada",
            destination_note_id="grace",
            fact_locator=locator,
            expected_source_revision=source_tokens[0],
            expected_source_hash=source_tokens[1],
            expected_destination_revision=destination_tokens[0],
            expected_destination_hash=destination_tokens[1],
            request_id="stale-move",
            actor="test",
            now=NOW,
        )
    assert (repository.root / "people/ada.md").read_text(encoding="utf-8") != source_before
    assert original_read("people/grace.md") == destination_before


def test_direct_fact_delete_uses_exact_locator_and_preserves_other_facts(tmp_path: Path) -> None:
    """Delete exactly the selected atomic fact without a writer/provider or collateral removal."""
    repository, notes, mutations, _ = build(tmp_path)
    detail = notes.detail("ada")
    revision, source_hash = mutation_tokens(repository, "people/ada.md")

    result = mutations.delete_fact(
        note_id="ada",
        fact_locator=detail.atomic_facts[0][0],
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="notes-delete-fact",
        actor="test",
        now=NOW,
    )

    body = parse_note(repository.read_text("people/ada.md")).content
    assert result.operation == "fact_deleted"
    assert "Ada works at Airbus." not in body
    assert "Ada plays piano." in body and "Legacy prose." in body


def test_direct_fact_delete_rejects_stale_state_before_mutation(tmp_path: Path) -> None:
    """Fail closed when the browser's detail projection no longer matches canonical Markdown."""
    repository, notes, mutations, _ = build(tmp_path)
    detail = notes.detail("ada")
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    repository.replace_text("people/ada.md", repository.read_text("people/ada.md") + "\n")

    with pytest.raises(DirectNoteMutationError, match="STALE_NOTE"):
        mutations.delete_fact(
            note_id="ada",
            fact_locator=detail.atomic_facts[0][0],
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="notes-stale-fact",
            actor="test",
            now=NOW,
        )


def test_mutation_tokens_fail_closed_for_invalid_identity_revision_and_hash(tmp_path: Path) -> None:
    """Reject malformed selected identity and stale-state tokens before reading or mutating."""
    repository, notes, mutations, _ = build(tmp_path)
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    cases = (
        {"note_id": "", "expected_revision": revision, "expected_source_hash": source_hash},
        {"note_id": "ada", "expected_revision": True, "expected_source_hash": source_hash},
        {"note_id": "ada", "expected_revision": 0, "expected_source_hash": source_hash},
        {"note_id": "ada", "expected_revision": revision, "expected_source_hash": "z" * 64},
        {"note_id": "ada", "expected_revision": revision + 1, "expected_source_hash": source_hash},
        {"note_id": "ada", "expected_revision": revision, "expected_source_hash": "b" * 64},
    )

    for index, case in enumerate(cases):
        with pytest.raises(DirectNoteMutationError, match="STALE_NOTE"):
            mutations.delete_note(
                **case,
                request_id=f"invalid-token-{index}",
                actor="test",
                now=NOW,
            )


def test_mutation_rejects_unavailable_duplicate_and_deleted_note_identity(tmp_path: Path) -> None:
    """Require exactly one active canonical note for the selected stable identity."""
    repository, notes, mutations, schema = build(tmp_path)
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    with pytest.raises(DirectNoteMutationError, match="NOTE_UNAVAILABLE"):
        mutations.delete_note(
            note_id="missing",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="missing-note",
            actor="test",
            now=NOW,
        )
    write(repository.root, "archive/duplicate.md", "ada", "Ada duplicate", "Duplicate identity.")
    with pytest.raises(DirectNoteMutationError, match="NOTE_UNAVAILABLE"):
        mutations.delete_note(
            note_id="ada",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="duplicate-note",
            actor="test",
            now=NOW,
        )

    duplicate = parse_note(repository.read_text("archive/duplicate.md"))
    duplicate.metadata["id"] = "retired"
    repository.replace_text("archive/duplicate.md", serialize_note(duplicate))
    current = parse_note(repository.read_text("people/ada.md"))
    current.metadata["deleted"] = True
    repository.replace_text("people/ada.md", serialize_note(current))
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    with pytest.raises(DirectNoteMutationError, match="NOTE_UNAVAILABLE"):
        mutations.delete_note(
            note_id="ada",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="deleted-note",
            actor="test",
            now=NOW,
        )


def test_mutation_rejects_unreadable_or_invalid_canonical_note(tmp_path: Path, monkeypatch) -> None:
    """Fail closed if any vault note cannot be parsed and validated during identity grounding."""
    repository, notes, mutations, _ = build(tmp_path)
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    original_read = repository.read_text

    def unreadable(path: str) -> str:
        if path == "people/ada.md":
            return "not a canonical note"
        return original_read(path)

    monkeypatch.setattr(repository, "read_text", unreadable)
    with pytest.raises(DirectNoteMutationError, match="NOTE_UNAVAILABLE"):
        mutations.delete_note(
            note_id="ada",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="invalid-canonical-note",
            actor="test",
            now=NOW,
        )


def test_exact_locator_selector_only_returns_a_current_candidate() -> None:
    """Keep the selector result constrained to the exact fresh candidate identity."""
    selector = _ExactLocatorSelector("request-1:0")

    assert selector.select("ada", "ignored", (FactCandidate("request-1:0", "Fact"),)) == {
        "outcome": "MATCH",
        "locator": "request-1:0",
    }
    assert selector.select("ada", "ignored", (FactCandidate("request-1:1", "Fact"),)) == {
        "outcome": "NO_MATCH",
        "locator": None,
    }


def test_fact_delete_fails_closed_for_malformed_facts_and_missing_locator(tmp_path: Path) -> None:
    """Reject malformed markers and locators that no longer identify a current atomic fact."""
    repository, notes, mutations, _ = build(tmp_path)
    raw = repository.read_text("people/ada.md")
    malformed = raw.replace("ordinal=0", "broken=0")
    repository.replace_text("people/ada.md", malformed)
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    with pytest.raises(DirectNoteMutationError, match="FACT_UNAVAILABLE"):
        mutations.delete_fact(
            note_id="ada",
            fact_locator="first:0",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="malformed-facts",
            actor="test",
            now=NOW,
        )

    repository.replace_text("people/ada.md", raw)
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    with pytest.raises(DirectNoteMutationError, match="FACT_UNAVAILABLE"):
        mutations.delete_fact(
            note_id="ada",
            fact_locator="missing:99",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="missing-fact",
            actor="test",
            now=NOW,
        )


@pytest.mark.parametrize("failure", [mutation_module.MaterializationError, ValueError])
def test_fact_delete_maps_materialization_failures_to_bounded_error(
    monkeypatch, tmp_path: Path, failure: type[Exception]
) -> None:
    """Translate Core materialization failures to the existing bounded fact error."""
    repository, notes, mutations, _ = build(tmp_path)
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    monkeypatch.setattr(
        mutation_module,
        "materialize_update",
        lambda *args, **kwargs: (_ for _ in ()).throw(failure("fixture")),
    )

    with pytest.raises(DirectNoteMutationError, match="FACT_UNAVAILABLE"):
        mutations.delete_fact(
            note_id="ada",
            fact_locator="first:0",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="failed-materialize",
            actor="test",
            now=NOW,
        )


def test_fact_delete_maps_non_update_materialization_to_bounded_error(
    monkeypatch, tmp_path: Path
) -> None:
    """Treat a no-change materialization result as a failed exact deletion."""
    repository, notes, mutations, _ = build(tmp_path)
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    monkeypatch.setattr(
        mutation_module,
        "materialize_update",
        lambda *args, **kwargs: EntityPersistenceResult(
            PersistenceOperation.NO_CHANGE, "ada", "people/ada.md", revision
        ),
    )

    with pytest.raises(DirectNoteMutationError, match="FACT_UNAVAILABLE"):
        mutations.delete_fact(
            note_id="ada",
            fact_locator="first:0",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="no-change-fact",
            actor="test",
            now=NOW,
        )


def test_note_delete_does_not_consult_backlinks(monkeypatch, tmp_path: Path) -> None:
    """Soft-delete authority does not depend on querying incoming references."""
    repository, notes, mutations, _ = build(tmp_path)
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    monkeypatch.setattr(
        notes,
        "backlinks",
        lambda *args, **kwargs: (_ for _ in ()).throw(NotesQueryError("fixture")),
    )

    result = mutations.delete_note(
        note_id="ada",
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="backlink-query-unused",
        actor="test",
        now=NOW,
    )
    assert result.operation == "note_deleted"
    assert parse_note(repository.read_text("people/ada.md")).metadata["deleted"] is True


@pytest.mark.parametrize("failure", [mutation_module.MaterializationError, ValueError])
def test_note_delete_maps_materialization_failures_to_bounded_error(
    monkeypatch, tmp_path: Path, failure: type[Exception]
) -> None:
    """Translate soft-delete materialization errors without exposing storage details."""
    repository, notes, mutations, _ = build(tmp_path)
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    monkeypatch.setattr(
        mutation_module,
        "materialize_delete",
        lambda *args, **kwargs: (_ for _ in ()).throw(failure("fixture")),
    )

    with pytest.raises(DirectNoteMutationError, match="NOTE_UNAVAILABLE"):
        mutations.delete_note(
            note_id="ada",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="failed-soft-delete",
            actor="test",
            now=NOW,
        )


def test_note_delete_maps_non_delete_materialization_to_bounded_error(
    monkeypatch, tmp_path: Path
) -> None:
    """Do not report success when materialization did not soft-delete the selected note."""
    repository, notes, mutations, _ = build(tmp_path)
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    monkeypatch.setattr(
        mutation_module,
        "materialize_delete",
        lambda *args, **kwargs: EntityPersistenceResult(
            PersistenceOperation.NO_CHANGE, "ada", "people/ada.md", revision
        ),
    )

    with pytest.raises(DirectNoteMutationError, match="NOTE_UNAVAILABLE"):
        mutations.delete_note(
            note_id="ada",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="no-op-soft-delete",
            actor="test",
            now=NOW,
        )


def test_history_failures_are_reported_without_reversing_a_completed_mutation(
    tmp_path: Path,
) -> None:
    """Keep history best-effort while exposing its disabled, begin-failed, and record-failed states."""
    repository, notes, _, schema = build(tmp_path)
    revision, source_hash = mutation_tokens(repository, "people/ada.md")

    disabled = DirectNoteMutationService(repository, schema, notes, None).delete_fact(
        note_id="ada",
        fact_locator="first:0",
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="history-disabled",
        actor="test",
        now=NOW,
    )
    assert disabled.history.status is HistoryStatus.DISABLED

    class FailedHistory:
        def begin(self, request_id: str) -> object:
            raise RuntimeError("begin failed")

        def record(self, **kwargs: object) -> GitHistoryResult:
            raise RuntimeError("record failed")

    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    begin_failed = DirectNoteMutationService(
        repository, schema, notes, FailedHistory()
    ).delete_fact(
        note_id="ada",
        fact_locator="first:1",
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="history-begin-failed",
        actor="test",
        now=NOW,
    )
    assert begin_failed.history.status is HistoryStatus.FAILED
    assert begin_failed.history.reason == "history snapshot failed"

    class RecordFailedHistory:
        def begin(self, request_id: str) -> object:
            return object()

        def record(self, **kwargs: object) -> GitHistoryResult:
            raise RuntimeError("record failed")

    record_tmp = tmp_path / "record-failure"
    record_tmp.mkdir()
    record_repository, record_notes, _, record_schema = build(record_tmp)
    revision, source_hash = mutation_tokens(record_repository, "people/ada.md")
    record_failed = DirectNoteMutationService(
        record_repository, record_schema, record_notes, RecordFailedHistory()
    ).delete_fact(
        note_id="ada",
        fact_locator="first:1",
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="history-record-failed",
        actor="test",
        now=NOW,
    )
    assert record_failed.history.status is HistoryStatus.FAILED
    assert record_failed.history.reason == "history record failed"


def test_direct_fact_delete_records_the_existing_request_history_boundary(tmp_path: Path) -> None:
    """Pass the selected stable note through the ordinary request-correlated history recorder."""
    repository, notes, _, schema = build(tmp_path)
    detail = notes.detail("ada")
    revision, source_hash = mutation_tokens(repository, "people/ada.md")

    class History:
        """Record the Core history call without adding a second persistence mechanism."""

        def __init__(self) -> None:
            self.recorded: dict | None = None

        def begin(self, request_id: str) -> object:
            """Return one opaque existing-history snapshot."""
            assert request_id == "notes-history"
            return object()

        def record(self, **kwargs: object) -> GitHistoryResult:
            """Capture the exact existing history arguments and report a commit."""
            self.recorded = kwargs
            return GitHistoryResult(HistoryStatus.COMMITTED, commit_sha="a" * 40)

    history = History()
    mutations = DirectNoteMutationService(repository, schema, notes, history)
    result = mutations.delete_fact(
        note_id="ada",
        fact_locator=detail.atomic_facts[0][0],
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="notes-history",
        actor="test",
        now=NOW,
    )

    assert result.history.status is HistoryStatus.COMMITTED
    assert history.recorded is not None
    assert history.recorded["affected_stable_note_ids"] == ("ada",)


def test_direct_note_delete_soft_deletes_referenced_note_and_preserves_links(
    tmp_path: Path,
) -> None:
    """Retire a referenced note without rewriting its source or losing link text."""
    repository, notes, mutations, schema = build(tmp_path)
    write(tmp_path / "vault", "people/source.md", "source", "Source", "See [[people/ada|Ada]].")
    notes.context_index.rebuild(repository, schema, Embedder())
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    source_before = (tmp_path / "vault" / "people/source.md").read_bytes()
    target_before = parse_note(repository.read_text("people/ada.md"))

    result = mutations.delete_note(
        note_id="ada",
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="notes-delete-referenced-note",
        actor="test",
        now=NOW,
    )
    assert result.operation == "note_deleted"
    target_after = parse_note(repository.read_text("people/ada.md"))
    assert target_after.metadata["deleted"] is True
    assert target_after.metadata["id"] == target_before.metadata["id"]
    assert target_after.content == target_before.content
    assert (tmp_path / "vault" / "people/source.md").read_bytes() == source_before

    notes.context_index.refresh_notes(repository, schema, Embedder(), note_ids=("ada",))
    with pytest.raises(NotesQueryError, match="unavailable"):
        notes.detail("ada")
    source_detail = notes.detail("source")
    assert source_detail.body == "See Ada."
    assert source_detail.body_blocks[0].segments[1].text == "Ada"
    assert source_detail.body_blocks[0].segments[1].target_id is None
    assert source_detail.links == ()


def test_self_note_protection_covers_all_bindings_but_not_facts(tmp_path):
    from odyssey_core.identity_boundary import SelfBindingRepository

    repository, notes, _, schema = build(tmp_path)
    write(repository.root, "people/other.md", "other", "Other", "Unrelated note.")
    state = tmp_path / "state"
    state.mkdir()
    bindings = SelfBindingRepository(state, repository, schema)
    user_a = "00000000-0000-4000-8000-000000000001"
    user_b = "00000000-0000-4000-8000-000000000002"
    bindings.bind(user_a, "ada")
    bindings.bind(user_b, "ada")
    svc = DirectNoteMutationService(
        repository, schema, notes, None, self_binding_repository=bindings
    )
    original = repository.read_text("people/ada.md")
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    args = dict(
        note_id="ada",
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="self-protection",
        actor={"human": user_a, "app": "test"},
        now=NOW,
    )
    with pytest.raises(DirectNoteMutationError, match="SELF_NOTE_PROTECTED"):
        svc.delete_note(**args)
    assert repository.read_text("people/ada.md") == original
    bindings.rebind(user_a, "ada", "other")
    # The other account's binding protects the note, too.
    with pytest.raises(DirectNoteMutationError, match="SELF_NOTE_PROTECTED"):
        svc.delete_note(**args)
    assert svc.delete_fact(fact_locator="first:0", **args).operation == "fact_deleted"
    assert bindings.resolve(user_b).person_note_id == "ada"
    assert "Ada plays piano." in repository.read_text("people/ada.md")
    bindings.rebind(user_b, "ada", "other")
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    assert (
        svc.delete_note(
            **{**args, "expected_revision": revision, "expected_source_hash": source_hash}
        ).operation
        == "note_deleted"
    )
    assert (
        bindings.resolve(user_a).person_note_id
        == bindings.resolve(user_b).person_note_id
        == "other"
    )


def test_unreadable_self_binding_state_does_not_authorize_note_retirement(tmp_path):
    from odyssey_core.identity_boundary import SelfBindingRepository

    repository, notes, _, schema = build(tmp_path)
    state = tmp_path / "state"
    state.mkdir()
    (state / "self-bindings.json").write_text("invalid json")
    svc = DirectNoteMutationService(
        repository,
        schema,
        notes,
        None,
        self_binding_repository=SelfBindingRepository(state, repository, schema),
    )
    original = repository.read_text("people/ada.md")
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    with pytest.raises(DirectNoteMutationError, match="SELF_BINDING_UNAVAILABLE"):
        svc.delete_note(
            note_id="ada",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="invalid-state",
            actor="test",
            now=NOW,
        )
    assert repository.read_text("people/ada.md") == original


def test_exact_fact_replacement_preserves_locator_capture_and_other_content(tmp_path):
    repository, notes, svc, schema = build(tmp_path)
    path = "people/ada.md"
    old = parse_note(repository.read_text(path))
    revision, source_hash = mutation_tokens(repository, path)
    args = dict(
        note_id="ada",
        fact_locator="first:0",
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="replace-test",
        actor="test",
        now="2026-12-04T22:00:00Z",
    )
    assert svc.replace_fact(replacement="Ada works at Thales.", **args).operation == "fact_replaced"
    new = parse_note(repository.read_text(path))
    assert new.content == old.content.replace("Ada works at Airbus.", "Ada works at Thales.")
    assert new.metadata["revision"] == old.metadata["revision"] + 1
    assert {
        k: v for k, v in new.metadata.items() if k not in ("revision", "updated_by", "updated_at")
    } == {
        k: v for k, v in old.metadata.items() if k not in ("revision", "updated_by", "updated_at")
    }
    notes.context_index.refresh_notes(repository, schema, Embedder(), note_ids=("ada",))
    assert notes.detail("ada").atomic_facts == (
        ("first:0", "Ada works at Thales."),
        ("first:1", "Ada plays piano."),
    )
    with pytest.raises(DirectNoteMutationError, match="STALE_NOTE"):
        svc.replace_fact(replacement="Ada works at Airbus.", **args)
    current = repository.read_text(path)
    revision, source_hash = mutation_tokens(repository, path)
    assert (
        svc.replace_fact(
            replacement="Ada works at Thales.",
            **{**args, "expected_revision": revision, "expected_source_hash": source_hash},
        ).operation
        == "no_change"
    )
    assert repository.read_text(path) == current


@pytest.mark.parametrize(
    "replacement",
    ["", "first line\nsecond line", "Text <!-- odyssey:fact request=another ordinal=0 -->"],
)
def test_fact_replacement_rejects_noncanonical_text(tmp_path, replacement):
    repository, _, svc, _ = build(tmp_path)
    original = repository.read_text("people/ada.md")
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    with pytest.raises(DirectNoteMutationError, match="FACT_UNAVAILABLE"):
        svc.replace_fact(
            note_id="ada",
            fact_locator="first:0",
            replacement=replacement,
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="invalid-replace",
            actor="test",
            now=NOW,
        )
    assert repository.read_text("people/ada.md") == original


def test_fact_replacement_rejects_intervening_edit_at_same_revision(tmp_path, monkeypatch):
    repository, _, svc, _ = build(tmp_path)
    path = "people/ada.md"
    original = repository.read_text(path)
    revision, source_hash = mutation_tokens(repository, path)
    modified = original + "\nIntervening manual edit."
    update = mutation_module.update_entity

    def edit_before_update(*args, **kwargs):
        repository.replace_text(path, modified)
        return update(*args, **kwargs)

    monkeypatch.setattr(mutation_module, "update_entity", edit_before_update)
    with pytest.raises(DirectNoteMutationError, match="STALE_NOTE"):
        svc.replace_fact(
            note_id="ada",
            fact_locator="first:0",
            replacement="Ada works at Thales.",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="race-replace",
            actor="test",
            now=NOW,
        )
    assert repository.read_text(path) == modified


def test_fact_replacement_rejects_duplicate_locator(tmp_path):
    repository, _, svc, _ = build(tmp_path)
    path = "people/ada.md"
    body = (
        repository.read_text(path)
        + "\n- Another fact.\n  <!-- odyssey:fact request=first ordinal=0 -->\n"
    )
    repository.replace_text(path, body)
    revision, source_hash = mutation_tokens(repository, path)
    with pytest.raises(DirectNoteMutationError, match="FACT_UNAVAILABLE"):
        svc.replace_fact(
            note_id="ada",
            fact_locator="first:0",
            replacement="Ada works at Thales.",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="duplicate-locator",
            actor="test",
            now=NOW,
        )
    assert repository.read_text(path) == body


def test_add_and_unlink_fact_references_preserve_text(tmp_path: Path) -> None:
    repository, _notes, service, _schema = build(tmp_path)
    write(repository.root, "people/grace.md", "grace", "Grace", "")
    write(
        repository.root,
        "people/ada.md",
        "ada",
        "Ada",
        append_atomic_facts(
            "",
            ("Ada met [[people/grace|Grace]].", "Ada plays piano."),
            "ref-test",
            (0, 1),
            NOW,
        ),
    )

    def update(locator, index, target, request_id, **kwargs):
        revision, source_hash = mutation_tokens(repository, "people/ada.md")
        return service.update_fact_reference(
            note_id="ada",
            fact_locator=locator,
            reference_index=index,
            target_id=target,
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id=request_id,
            actor="test",
            now=NOW,
            **kwargs,
        )

    first, second = parse_atomic_facts(parse_note(repository.read_text("people/ada.md")).content)
    assert (
        update(first.locator, None, None, "unlink-inline", inline_target_id="grace").operation
        == "reference_updated"
    )
    assert update(second.locator, None, "grace", "add-reference").operation == "reference_updated"
    facts = parse_atomic_facts(parse_note(repository.read_text("people/ada.md")).content)
    assert facts[0].text == "Ada met Grace."
    assert facts[1].text == "Ada plays piano."
    assert facts[1].references[0].target_id == "grace"
    assert update(second.locator, 0, None, "remove-reference").operation == "reference_updated"
    assert not parse_atomic_facts(parse_note(repository.read_text("people/ada.md")).content)[
        1
    ].references


def test_ambiguous_secondary_reference_keeps_candidates_unlinked_until_existing_resolution(
    tmp_path: Path,
) -> None:
    repository, notes, service, schema = build(tmp_path)
    write(repository.root, "people/grace.md", "grace", "Grace", "")
    write(repository.root, "people/bob.md", "bob", "Bob", "")
    original_text = "Ada visited the café with Marta."
    write(
        repository.root,
        "people/ada.md",
        "ada",
        "Ada",
        append_atomic_facts(
            "",
            (original_text,),
            "ambiguous-reference",
            (0,),
            NOW,
            references_by_fact=(
                (
                    FactReference(
                        "reference", "Marta", None, "friend", "ambiguous", ("grace", "bob")
                    ),
                ),
            ),
        ),
    )
    notes.context_index.rebuild(repository, schema, Embedder())
    fact = parse_atomic_facts(parse_note(repository.read_text("people/ada.md")).content)[0]
    assert fact.references[0].target_id is None
    assert fact.references[0].candidate_ids == ("grace", "bob")
    assert notes.backlinks("grace").total == 0
    assert notes.backlinks("bob").total == 0

    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    result = service.update_fact_reference(
        note_id="ada",
        fact_locator=fact.locator,
        reference_index=0,
        target_id="grace",
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="resolve-ambiguous-reference",
        actor="test",
        now=NOW,
    )
    assert result.operation == "reference_updated"
    updated = parse_atomic_facts(parse_note(repository.read_text("people/ada.md")).content)[0]
    assert updated.text == original_text
    assert updated.references[0].target_id == "grace"
    assert updated.references[0].candidate_ids == ()
    notes.context_index.rebuild(repository, schema, Embedder())
    assert notes.backlinks("grace").total == 1
    assert notes.backlinks("bob").total == 0

    reloaded = VaultRepository(repository.root)
    reloaded_fact = parse_atomic_facts(parse_note(reloaded.read_text("people/ada.md")).content)[0]
    assert reloaded_fact.references[0] == updated.references[0]


def test_group_membership_mutation_is_bounded_and_preserves_independent_links(
    tmp_path: Path,
) -> None:
    repository, notes, service, schema = build(tmp_path)
    for name in ("grace", "bob", "mara", "owner"):
        write(repository.root, f"people/{name}.md", name, name.title(), "")
    text = "Ada habló con [[people/owner|Owner]] y sus amigos."
    write(
        repository.root,
        "people/ada.md",
        "ada",
        "Ada",
        append_atomic_facts(
            "",
            (text,),
            "group-test",
            (0,),
            NOW,
            references_by_fact=(
                (
                    FactReference("collection_member", "sus amigos", "grace", group_id="r1:1"),
                    FactReference("collection_member", "sus amigos", "bob", group_id="r1:1"),
                    FactReference("reference", "otro vínculo", "owner"),
                ),
            ),
        ),
    )
    path = "people/ada.md"

    def change(members, request_id, **kwargs):
        revision, source_hash = mutation_tokens(repository, path)
        return service.update_fact_reference(
            note_id="ada",
            fact_locator="group-test:0",
            reference_index=0,
            target_id=None,
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id=request_id,
            actor="test",
            now=NOW,
            group_only=True,
            target_ids=members,
            **kwargs,
        )

    assert change(["bob", "mara"], "group-edit").operation == "reference_updated"
    fact = parse_atomic_facts(parse_note(repository.read_text(path)).content)[0]
    assert fact.text == text
    assert [(ref.group_id, ref.target_id) for ref in fact.references] == [
        ("r1:1", "bob"),
        ("r1:1", "mara"),
        (None, "owner"),
    ]
    notes.context_index.rebuild(repository, schema, Embedder())
    assert notes.backlinks("grace").total == 0
    assert notes.backlinks("mara").total == 1
    assert notes.backlinks("owner").total == 1
    before = repository.read_text(path)
    with pytest.raises(DirectNoteMutationError):
        change(["not-a-note"], "invalid-group")
    assert repository.read_text(path) == before
    revision, source_hash = mutation_tokens(repository, path)
    with pytest.raises(DirectNoteMutationError):
        service.update_fact_reference(
            note_id="ada",
            fact_locator="group-test:0",
            reference_index=None,
            target_id=None,
            inline_target_id="owner",
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id="forbidden-individual",
            actor="test",
            now=NOW,
            group_only=True,
        )
    assert repository.read_text(path) == before
    assert change([], "empty-group").operation == "reference_updated"
    fact = parse_atomic_facts(parse_note(repository.read_text(path)).content)[0]
    assert fact.text == text
    assert fact.references[0].group_id == "r1:1" and fact.references[0].target_id is None
    assert change(["grace"], "resolve-again").operation == "reference_updated"


def test_completion_capability_is_derived_from_declared_status_values_only() -> None:
    from odyssey_core.note_queries import completion_of

    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    derived = {item["id"]: completion_of(item) for item in schema["types"]}
    assert derived["task"] == {
        "completion": {
            "status": "status",
            "done": "completed",
            "reopen": "pending",
            "open": ["pending", "in_progress", "in_review", "blocked"],
            "completed_at": "completed_at",
        }
    }
    # Types without declared open values get no checkbox; nothing is assumed per type.
    assert {key for key, value in derived.items() if value} == {"task"}
    ambiguous = {
        "id": "x",
        "properties": [
            {
                "id": "state",
                "calendar_role": "status",
                "calendar_open_values": ["open"],
                "constraints": {"enum": ["open", "done", "dropped"]},
            }
        ],
    }
    assert completion_of(ambiguous) == {}, "two non-open values: no single done value"


def test_anchor_fact_span_links_groups_pends_and_undoes_without_changing_wording(
    tmp_path: Path,
) -> None:
    """Regression 21/12 (DEV, «mi familia» left as plain text): explicit span anchoring."""
    repository, notes, service, schema = build(tmp_path)
    for name in ("grace", "bob", "mara"):
        write(repository.root, f"people/{name}.md", name, name.title(), "")
    path = "people/ada.md"
    original = "Ada fue al cine con su familia y con [[people/bob|Bob]]."
    write(
        repository.root,
        path,
        "ada",
        "Ada",
        append_atomic_facts(
            "",
            (original, "Ada vio a su vecina y luego a su vecina otra vez."),
            "span",
            (0, 1),
            NOW,
            references_by_fact=((FactReference("reference", "lejano", "owner-x"),), ()),
        ),
    )
    shown = "Ada fue al cine con su familia y con Bob."

    def anchor(locator, mention, request_id, **mode):
        revision, source_hash = mutation_tokens(repository, path)
        return service.anchor_fact_span(
            note_id="ada",
            fact_locator=locator,
            mention=mention,
            expected_revision=revision,
            expected_source_hash=source_hash,
            request_id=request_id,
            actor="test",
            now=NOW,
            **mode,
        )

    def fact(index=0):
        return parse_atomic_facts(parse_note(repository.read_text(path)).content)[index]

    def visible(text):
        return re.sub(r"\[\[[^\]|]+\|([^\]]*)\]\]", r"\1", text)

    # Group of several notes: manual group rows, wording intact, backlinks for every member.
    assert anchor("span:0", "su familia", "g1", target_ids=["grace", "mara"]).operation == (
        "reference_updated"
    )
    rows = [ref for ref in fact().references if ref.group_id == "manual:g1"]
    assert [(r.role, r.mention, r.target_id) for r in rows] == [
        ("collection_member", "su familia", "grace"),
        ("collection_member", "su familia", "mara"),
    ]
    assert visible(fact().text) == shown
    notes.context_index.rebuild(repository, schema, Embedder())
    assert notes.backlinks("grace").total == 1 and notes.backlinks("mara").total == 1
    # The anchored fragment now overlaps a reference: editing goes through its chip.
    with pytest.raises(DirectNoteMutationError, match="FACT_SPAN_OVERLAP"):
        anchor("span:0", "familia", "g2", pending=True)
    # Undo is the explicit inverse for the same fragment; other references stay.
    assert anchor("span:0", "su familia", "g1-undo", clear=True).operation == "reference_updated"
    assert all(ref.mention != "su familia" for ref in fact().references)
    assert [ref.target_id for ref in fact().references] == ["owner-x"]

    # One existing note: inline link at the exact place, same visible text, backlink.
    assert anchor("span:0", "su familia", "l1", target_id="grace").operation == (
        "reference_updated"
    )
    assert (
        fact().text == "Ada fue al cine con [[people/grace|su familia]] y con [[people/bob|Bob]]."
    )
    notes.context_index.rebuild(repository, schema, Embedder())
    assert notes.backlinks("grace").total == 1
    with pytest.raises(DirectNoteMutationError, match="FACT_SPAN_OVERLAP"):
        anchor("span:0", "Bob", "l2", target_id="mara")
    with pytest.raises(DirectNoteMutationError, match="FACT_SPAN_TARGET_PRESENT"):
        anchor("span:0", "cine", "l3", target_id="bob")
    assert anchor("span:0", "su familia", "l1-undo", clear=True).operation == "reference_updated"
    assert fact().text == original

    # Grey pending reference without candidates; undo removes only it.
    assert anchor("span:0", "su familia", "p1", pending=True).operation == "reference_updated"
    pending = [ref for ref in fact().references if ref.mention == "su familia"]
    assert [(r.role, r.target_id, r.candidate_ids) for r in pending] == [
        ("pending_reference", None, ())
    ]
    anchor("span:0", "su familia", "p1-undo", clear=True)

    # Technical refusals only: repeated, absent, owner, unsafe, several modes, stale tokens.
    with pytest.raises(DirectNoteMutationError, match="FACT_SPAN_NOT_UNIQUE"):
        anchor("span:1", "su vecina", "r1", pending=True)
    assert anchor("span:1", "luego a su vecina", "r2", pending=True).operation == (
        "reference_updated"
    )
    for mention, mode, code in (
        ("su prima", {"pending": True}, "FACT_SPAN_ABSENT"),
        ("cine", {"target_id": "ada"}, "FACT_REFERENCE_OWNER_LINK"),
        ("cine", {"target_ids": ["grace", "ada"]}, "FACT_REFERENCE_OWNER_LINK"),
        (" cine", {"pending": True}, "FACT_SPAN_UNAVAILABLE"),
        ("cine|x", {"pending": True}, "FACT_SPAN_UNAVAILABLE"),
        ("cine", {"pending": True, "clear": True}, "FACT_SPAN_UNAVAILABLE"),
        ("cine", {"target_ids": []}, "FACT_SPAN_UNAVAILABLE"),
        ("cine", {"target_id": "nobody"}, "NOTE_UNAVAILABLE"),
        ("cine", {"clear": True}, "FACT_SPAN_ABSENT"),
    ):
        with pytest.raises(DirectNoteMutationError, match=code):
            anchor("span:0", mention, "bad", **mode)
    before = repository.read_text(path)
    with pytest.raises(DirectNoteMutationError, match="STALE_NOTE"):
        service.anchor_fact_span(
            note_id="ada",
            fact_locator="span:0",
            mention="cine",
            expected_revision=1,
            expected_source_hash="0" * 64,
            request_id="stale",
            actor="test",
            now=NOW,
            pending=True,
        )
    assert repository.read_text(path) == before


def test_create_note_for_pending_reference_is_atomic_allows_homonyms_and_undoes(
    tmp_path: Path,
) -> None:
    """Edgar 25/12/2026: «Crear nueva nota» from a grey reference, confirmed by the person."""
    repository, notes, service, schema = build(tmp_path)
    write(repository.root, "people/tomeu.md", "tomeu-casals", "Tomeu", "")
    write(
        repository.root,
        "people/ada.md",
        "ada",
        "Ada",
        append_atomic_facts(
            "",
            ("Ada dined with Edurne and her partner Tomeu.",),
            "pending-tomeu",
            (0,),
            NOW,
            references_by_fact=(
                (
                    FactReference(
                        "participant",
                        "Tomeu",
                        None,
                        "partner of Edurne",
                        "ambiguous",
                        ("tomeu-casals",),
                    ),
                ),
            ),
        ),
    )
    notes.context_index.rebuild(repository, schema, Embedder())
    fact = parse_atomic_facts(parse_note(repository.read_text("people/ada.md")).content)[0]
    before_paths = set(repository.list_markdown_paths())
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    arguments = {
        "note_id": "ada",
        "fact_locator": fact.locator,
        "reference_index": 0,
        "new_type": "person",
        "new_name": "Tomeu",
        "expected_revision": revision,
        "expected_source_hash": source_hash,
        "request_id": "create-tomeu",
        "actor": "test",
        "now": NOW,
    }
    result = service.create_note_for_reference(**arguments)
    assert result.operation == "note_created_for_reference"
    created_id = result.note_id
    assert created_id != "tomeu-casals"
    assert result.details["previous_reference"] == {
        "role": "participant",
        "reason": "ambiguous",
        "candidate_ids": ["tomeu-casals"],
    }
    new_paths = set(repository.list_markdown_paths()) - before_paths
    assert len(new_paths) == 1
    created = parse_note(repository.read_text(next(iter(new_paths))))
    assert (created.metadata["id"], created.metadata["name"], created.metadata["type"]) == (
        created_id,
        "Tomeu",
        "person",
    )
    assert created.content.strip() == ""
    updated = parse_atomic_facts(parse_note(repository.read_text("people/ada.md")).content)[0]
    assert updated.text == fact.text
    assert updated.references[0].target_id == created_id
    assert updated.references[0].role == "participant"
    assert updated.references[0].candidate_ids == ()
    assert updated.references[0].mention == "Tomeu"
    notes.context_index.rebuild(repository, schema, Embedder())
    assert notes.backlinks(created_id).total == 1
    assert notes.backlinks("tomeu-casals").total == 0

    # A retried request with the old tokens cannot create a second note.
    with pytest.raises(DirectNoteMutationError) as stale:
        service.create_note_for_reference(**arguments)
    assert stale.value.code == "STALE_NOTE"
    assert set(repository.list_markdown_paths()) - before_paths == new_paths

    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    undone = service.undo_create_note_for_reference(
        note_id="ada",
        fact_locator=fact.locator,
        reference_index=0,
        created_note_id=created_id,
        previous_reference=result.details["previous_reference"],
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="undo-create-tomeu",
        actor="test",
        now=NOW,
    )
    assert undone.operation == "note_creation_undone"
    restored = parse_atomic_facts(parse_note(repository.read_text("people/ada.md")).content)[0]
    assert restored.references[0] == fact.references[0]
    assert parse_note(repository.read_text(next(iter(new_paths)))).metadata["deleted"] is True
    notes.context_index.rebuild(repository, schema, Embedder())
    assert notes.backlinks("tomeu-casals").total == 0


def test_create_note_for_reference_refuses_resolved_managed_or_empty_input(tmp_path: Path) -> None:
    repository, notes, service, schema = build(tmp_path)
    fact = parse_atomic_facts(parse_note(repository.read_text("people/ada.md")).content)[0]
    managed = next(item["id"] for item in schema["types"] if item.get("managed_by"))
    before = set(repository.list_markdown_paths())
    for new_type, new_name, index in (
        ("person", "Tomeu", 0),  # the fact has no reference
        (managed, "Tomeu", 0),
        ("person", "   ", 0),
        ("no-such-type", "Tomeu", 0),
        ("person", "Tomeu", -1),
    ):
        revision, source_hash = mutation_tokens(repository, "people/ada.md")
        with pytest.raises(DirectNoteMutationError):
            service.create_note_for_reference(
                note_id="ada",
                fact_locator=fact.locator,
                reference_index=index,
                new_type=new_type,
                new_name=new_name,
                expected_revision=revision,
                expected_source_hash=source_hash,
                request_id="refused",
                actor="test",
                now=NOW,
            )
    assert set(repository.list_markdown_paths()) == before
