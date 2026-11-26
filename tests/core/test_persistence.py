"""Tests for deterministic Phase 12 entity persistence."""

from __future__ import annotations

import json
import multiprocessing
import os
import queue
from pathlib import Path

import fcntl

import pytest

from odyssey_core import (
    EntityAlreadyExistsError,
    EntityIdentityMismatchError,
    PersistenceOperation,
    ProtectedMetadataError,
    create_entity,
    update_entity,
)
from odyssey_core.notes import NoteFormatError, NoteValidationError
from odyssey_core.persistence import normalize_actor_provenance
from odyssey_core.storage import (
    ConcurrentNoteUpdateError,
    InvalidNotePath,
    NoteUnavailableError,
    VaultRepository,
)

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
NOW = "2026-08-18T10:00:00+02:00"


@pytest.fixture
def repository(tmp_path: Path) -> VaultRepository:
    """Provide a disposable vault with an existing directory for nested notes."""
    (tmp_path / "people").mkdir()
    return VaultRepository(tmp_path)


def create_person(repository: VaultRepository, path: str = "people/bea.md", **kwargs: object):
    """Create the common valid person fixture used by persistence cases."""
    arguments = {
        "path": path,
        "entity_id": "person-bea",
        "metadata": {"name": "Bea", "type": "person"},
        "content": "# Bea\n\nOriginal body.",
        "actor": "phase12-test",
        "now": NOW,
    }
    arguments.update(kwargs)
    arguments["metadata"] = {"name": "Bea", **arguments["metadata"]}
    return create_entity(repository, SCHEMA, **arguments)


def _conditional_replace_in_child(root: str, started: object, results: object) -> None:
    repository = VaultRepository(root)
    started.set()
    try:
        repository.replace_text_if_unchanged("people/bea.md", "original", "stale update")
    except ConcurrentNoteUpdateError:
        results.put("concurrent")
    else:
        results.put("replaced")


def _create_note_in_child(root: str, started: object, results: object) -> None:
    repository = VaultRepository(root)
    started.set()
    repository.create_text("people/created.md", "created")
    results.put("created")


def _replace_note_in_child(root: str, started: object, results: object) -> None:
    repository = VaultRepository(root)
    started.set()
    repository.replace_text("people/bea.md", "replacement")
    results.put("replaced")


def test_legacy_actor_string_normalizes_to_named_app_provenance() -> None:
    """Keep scalar actor input compatibility at the persistence boundary only."""
    assert normalize_actor_provenance("legacy-app") == {"human": None, "app": "legacy-app"}


def test_create_serializes_domain_data_and_core_lifecycle(repository: VaultRepository) -> None:
    """Create writes exact caller content and canonical lifecycle metadata."""
    result = create_person(repository, metadata={"type": "person", "aliases": ["Bea"]})

    assert result.operation is PersistenceOperation.CREATED
    assert result.revision == 1
    raw = repository.read_text("people/bea.md")
    assert 'aliases: ["Bea"]' in raw
    assert raw.endswith("# Bea\n\nOriginal body.")
    assert 'created_at: "2026-08-18T10:00:00+02:00"' in raw
    assert 'created_by: {"app": "phase12-test", "human": null}' in raw
    assert "revision: 1" in raw


def test_create_persists_valid_controlled_tags(repository: VaultRepository) -> None:
    """Persist canonical tags through the existing generic metadata path."""
    create_person(repository, metadata={"type": "person", "tags": ["idea", "explore"]})
    assert 'tags: ["idea", "explore"]' in repository.read_text("people/bea.md")


def test_create_accepts_arbitrary_tags(repository: VaultRepository) -> None:
    """Persist free-form tags without a Core registry."""
    create_person(repository, metadata={"type": "person", "tags": ["invented"]})
    assert 'tags: ["invented"]' in repository.read_text("people/bea.md")


def test_create_rejects_duplicate_path_without_overwrite(repository: VaultRepository) -> None:
    """Create-only storage preserves an existing note."""
    create_person(repository, metadata={"type": "person", "aliases": ["Bea"]})
    with pytest.raises(OSError):
        create_person(repository, content="replacement")
    assert repository.read_text("people/bea.md").endswith("# Bea\n\nOriginal body.")


def test_create_rejects_duplicate_stable_id_elsewhere(repository: VaultRepository) -> None:
    """Stable IDs remain unique even when physical paths differ."""
    create_person(repository)
    with pytest.raises(EntityAlreadyExistsError):
        create_person(repository, path="people/other.md")


def test_create_validates_before_write_and_rejects_protected_metadata(
    repository: VaultRepository,
) -> None:
    """Invalid domain data and caller lifecycle injection leave no target."""
    with pytest.raises(NoteValidationError):
        create_person(repository, metadata={"type": "person", "retired_field": "x"})
    assert "people/bea.md" not in repository.list_markdown_paths()
    with pytest.raises(ProtectedMetadataError):
        create_person(repository, metadata={"type": "person", "revision": 99})


def test_update_sets_properties_and_preserves_creation_lifecycle(
    repository: VaultRepository,
) -> None:
    """Explicit property patches update only managed update lifecycle fields."""
    create_person(repository)
    result = update_entity(
        repository,
        SCHEMA,
        path="people/bea.md",
        expected_id="person-bea",
        set_metadata={"aliases": ["Bea", "B"]},
        actor="updater",
        now="2026-08-18T11:00:00+02:00",
    )

    assert result.operation is PersistenceOperation.UPDATED
    assert result.revision == 2
    raw = repository.read_text("people/bea.md")
    assert 'aliases: ["Bea", "B"]' in raw
    assert 'created_at: "2026-08-18T10:00:00+02:00"' in raw
    assert 'created_by: {"app": "phase12-test", "human": null}' in raw
    assert 'updated_by: {"app": "updater", "human": null}' in raw
    assert "revision: 2" in raw


def test_update_replaces_and_removes_tags(repository: VaultRepository) -> None:
    """Allow explicit tag replacement and removal with normal revisioning."""
    create_person(repository, metadata={"type": "person", "tags": ["idea"]})
    result = update_entity(
        repository,
        SCHEMA,
        path="people/bea.md",
        expected_id="person-bea",
        set_metadata={"tags": ["decision", "review"]},
        actor="updater",
        now=NOW,
    )
    assert result.operation is PersistenceOperation.UPDATED
    assert result.revision == 2
    assert 'tags: ["decision", "review"]' in repository.read_text("people/bea.md")
    removed = update_entity(
        repository,
        SCHEMA,
        path="people/bea.md",
        expected_id="person-bea",
        set_metadata={},
        remove_metadata=("tags",),
        actor="updater",
        now=NOW,
    )
    assert removed.operation is PersistenceOperation.UPDATED
    assert "tags:" not in repository.read_text("people/bea.md")


def test_update_invalid_tags_fails_closed_and_identical_tags_are_no_change(
    repository: VaultRepository, monkeypatch
) -> None:
    """Reject invalid tag patches before writing and preserve no-op semantics."""
    create_person(repository, metadata={"type": "person", "tags": ["idea"]})
    before = repository.read_text("people/bea.md")
    with pytest.raises(NoteValidationError):
        update_entity(
            repository,
            SCHEMA,
            path="people/bea.md",
            expected_id="person-bea",
            set_metadata={"tags": [" bad"]},
            actor="updater",
            now=NOW,
        )
    assert repository.read_text("people/bea.md") == before
    monkeypatch.setattr(
        repository,
        "replace_text_if_unchanged",
        lambda *args: pytest.fail("must not write"),
    )
    result = update_entity(
        repository,
        SCHEMA,
        path="people/bea.md",
        expected_id="person-bea",
        set_metadata={"tags": ["idea"]},
        actor="updater",
        now=NOW,
    )
    assert result.operation is PersistenceOperation.NO_CHANGE


def test_update_removes_property_and_replaces_body_exactly(repository: VaultRepository) -> None:
    """Explicit removal and body replacement never invoke a text merge."""
    create_person(repository, metadata={"type": "person", "aliases": ["Bea"]})
    update_entity(
        repository,
        SCHEMA,
        path="people/bea.md",
        expected_id="person-bea",
        set_metadata={},
        remove_metadata=("aliases",),
        content="A caller-decided replacement.\n",
        actor="updater",
        now="2026-08-18T11:00:00+02:00",
    )
    raw = repository.read_text("people/bea.md")
    assert "aliases:" not in raw
    assert raw.endswith("A caller-decided replacement.\n")


def test_update_rejects_scalar_remove_metadata_before_write(repository: VaultRepository) -> None:
    """A scalar removal name cannot be interpreted as a character sequence."""
    create_person(repository, metadata={"type": "person", "aliases": ["Bea"]})
    before = repository.read_text("people/bea.md")
    with pytest.raises(TypeError, match="sequence of strings"):
        update_entity(
            repository,
            SCHEMA,
            path="people/bea.md",
            expected_id="person-bea",
            set_metadata={},
            remove_metadata="aliases",
            actor="updater",
            now=NOW,
        )
    assert repository.read_text("people/bea.md") == before


def test_update_rejects_non_string_remove_metadata_element(repository: VaultRepository) -> None:
    """Removal fields must all be explicit property names."""
    create_person(repository)
    with pytest.raises(TypeError, match="only strings"):
        update_entity(
            repository,
            SCHEMA,
            path="people/bea.md",
            expected_id="person-bea",
            set_metadata={},
            remove_metadata=("aliases", 7),
            actor="updater",
            now=NOW,
        )


def test_update_accepts_valid_remove_metadata_sequence(repository: VaultRepository) -> None:
    """A sequence of string property names removes the requested property."""
    create_person(repository, metadata={"type": "person", "aliases": ["Bea"]})
    update_entity(
        repository,
        SCHEMA,
        path="people/bea.md",
        expected_id="person-bea",
        set_metadata={},
        remove_metadata=("aliases",),
        actor="updater",
        now=NOW,
    )
    assert "aliases:" not in repository.read_text("people/bea.md")


def test_update_content_none_preserves_body(repository: VaultRepository) -> None:
    """A metadata-only update keeps the exact existing body."""
    create_person(repository, content="Body with *Markdown*.\r\n")
    update_entity(
        repository,
        SCHEMA,
        path="people/bea.md",
        expected_id="person-bea",
        set_metadata={"aliases": ["Bea"]},
        actor="updater",
        now="2026-08-18T11:00:00+02:00",
    )
    assert repository.read_text("people/bea.md").endswith("Body with *Markdown*.\r\n")


def test_update_no_change_does_not_write_or_bump_revision(
    repository: VaultRepository, monkeypatch
) -> None:
    """Identical explicit mutations return NO_CHANGE and avoid replacement."""
    create_person(repository, metadata={"type": "person", "aliases": ["Bea"]})

    def fail_replace(*args: object, **kwargs: object) -> None:
        raise AssertionError("no-op update must not write")

    monkeypatch.setattr(repository, "replace_text_if_unchanged", fail_replace)
    result = update_entity(
        repository,
        SCHEMA,
        path="people/bea.md",
        expected_id="person-bea",
        set_metadata={"aliases": ["Bea"]},
        actor="different-actor",
        now="2026-08-18T12:00:00+02:00",
    )
    assert result.operation is PersistenceOperation.NO_CHANGE
    assert result.revision == 1


def test_update_preserves_intervening_note_edit(repository: VaultRepository, monkeypatch) -> None:
    """A note edited after its read is not replaced by a stale mutation."""
    create_person(repository)
    original_compare_and_replace = repository.replace_text_if_unchanged
    concurrent_text = repository.read_text("people/bea.md") + "\nConcurrent edit.\n"

    def insert_concurrent_edit(path: str, expected: str, replacement: str) -> None:
        repository.replace_text(path, concurrent_text)
        original_compare_and_replace(path, expected, replacement)

    monkeypatch.setattr(repository, "replace_text_if_unchanged", insert_concurrent_edit)
    with pytest.raises(ConcurrentNoteUpdateError):
        update_entity(
            repository,
            SCHEMA,
            path="people/bea.md",
            expected_id="person-bea",
            set_metadata={"aliases": ["Bea"]},
            actor="updater",
            now="2026-08-18T11:00:00+02:00",
        )

    assert repository.read_text("people/bea.md") == concurrent_text


def test_conditional_replace_serializes_updates_across_processes(tmp_path: Path) -> None:
    """A process waits for another writer and rejects its stale note snapshot."""
    people = tmp_path / "people"
    people.mkdir()
    repository = VaultRepository(tmp_path)
    repository.create_text("people/bea.md", "original")

    context = multiprocessing.get_context("spawn")
    started = context.Event()
    results = context.Queue()
    process = context.Process(
        target=_conditional_replace_in_child,
        args=(str(tmp_path), started, results),
    )
    directory_fd = os.open(people, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory_fd, fcntl.LOCK_EX)
        process.start()
        assert started.wait(timeout=5)
        with pytest.raises(queue.Empty):
            results.get(timeout=0.2)
        (people / "bea.md").write_text("concurrent edit", encoding="utf-8")
    finally:
        fcntl.flock(directory_fd, fcntl.LOCK_UN)
        os.close(directory_fd)

    assert results.get(timeout=5) == "concurrent"
    process.join(timeout=5)
    assert process.exitcode == 0
    assert repository.read_text("people/bea.md") == "concurrent edit"


def test_create_waits_for_parent_directory_lock_across_processes(tmp_path: Path) -> None:
    """Create-only persistence uses the shared parent directory lock."""
    people = tmp_path / "people"
    people.mkdir()
    context = multiprocessing.get_context("spawn")
    started = context.Event()
    results = context.Queue()
    process = context.Process(target=_create_note_in_child, args=(str(tmp_path), started, results))
    directory_fd = os.open(people, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory_fd, fcntl.LOCK_EX)
        process.start()
        assert started.wait(timeout=5)
        with pytest.raises(queue.Empty):
            results.get(timeout=0.2)
    finally:
        fcntl.flock(directory_fd, fcntl.LOCK_UN)
        os.close(directory_fd)

    assert results.get(timeout=5) == "created"
    process.join(timeout=5)
    assert process.exitcode == 0
    repository = VaultRepository(tmp_path)
    assert repository.read_text("people/created.md") == "created"


def test_replace_waits_for_parent_directory_lock_across_processes(tmp_path: Path) -> None:
    """Ordinary atomic replacement uses the same parent directory lock."""
    people = tmp_path / "people"
    people.mkdir()
    repository = VaultRepository(tmp_path)
    repository.create_text("people/bea.md", "original")
    context = multiprocessing.get_context("spawn")
    started = context.Event()
    results = context.Queue()
    process = context.Process(target=_replace_note_in_child, args=(str(tmp_path), started, results))
    directory_fd = os.open(people, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(directory_fd, fcntl.LOCK_EX)
        process.start()
        assert started.wait(timeout=5)
        with pytest.raises(queue.Empty):
            results.get(timeout=0.2)
        (people / "bea.md").write_text("concurrent edit", encoding="utf-8")
    finally:
        fcntl.flock(directory_fd, fcntl.LOCK_UN)
        os.close(directory_fd)

    assert results.get(timeout=5) == "replaced"
    process.join(timeout=5)
    assert process.exitcode == 0
    assert repository.read_text("people/bea.md") == "replacement"


def test_invalid_content_type_is_rejected_before_parent_access(tmp_path: Path) -> None:
    """Input type errors retain precedence over a missing parent directory."""
    repository = VaultRepository(tmp_path)
    with pytest.raises(TypeError, match="Note content must be text"):
        repository.create_text("missing/note.md", 1)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="Note content must be text"):
        repository.replace_text("missing/note.md", 1)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="Note content must be text"):
        repository.replace_text_if_unchanged("missing/note.md", "expected", 1)  # type: ignore[arg-type]
    with pytest.raises(TypeError, match="Expected note content must be text"):
        repository.replace_text_if_unchanged("missing/note.md", 1, "replacement")  # type: ignore[arg-type]
    with pytest.raises(NoteUnavailableError):
        repository.replace_text("missing/note.md", "replacement")
    with pytest.raises(NoteUnavailableError):
        repository.replace_text_if_unchanged("missing/note.md", "expected", "replacement")


def test_invalid_note_path_precedes_invalid_content_type(tmp_path: Path) -> None:
    """The path contract is checked before a content type error."""
    repository = VaultRepository(tmp_path)
    with pytest.raises(InvalidNotePath):
        repository.create_text("../note.md", 1)  # type: ignore[arg-type]
    with pytest.raises(InvalidNotePath):
        repository.replace_text("../note.md", 1)  # type: ignore[arg-type]
    with pytest.raises(InvalidNotePath):
        repository.replace_text_if_unchanged("../note.md", "expected", 1)  # type: ignore[arg-type]
    with pytest.raises(InvalidNotePath):
        repository.replace_text_if_unchanged("../note.md", 1, "replacement")  # type: ignore[arg-type]


def test_update_fails_closed_for_wrong_id_and_invalid_mutations(
    repository: VaultRepository,
) -> None:
    """Identity mismatch and invalid patches leave the existing note unchanged."""
    create_person(repository)
    before = repository.read_text("people/bea.md")
    with pytest.raises(EntityIdentityMismatchError):
        update_entity(
            repository,
            SCHEMA,
            path="people/bea.md",
            expected_id="wrong-id",
            set_metadata={"relationship_to_user": "partner"},
            actor="updater",
            now=NOW,
        )
    assert repository.read_text("people/bea.md") == before
    with pytest.raises(NoteValidationError):
        update_entity(
            repository,
            SCHEMA,
            path="people/bea.md",
            expected_id="person-bea",
            set_metadata={"birth_date": "not-a-date"},
            actor="updater",
            now=NOW,
        )
    assert repository.read_text("people/bea.md") == before
    with pytest.raises(ProtectedMetadataError):
        update_entity(
            repository,
            SCHEMA,
            path="people/bea.md",
            expected_id="person-bea",
            set_metadata={"id": "other"},
            actor="updater",
            now=NOW,
        )


def test_update_rejects_required_property_removal_and_bad_existing_note(
    repository: VaultRepository,
) -> None:
    """Required fields and malformed existing Markdown fail before replacement."""
    (repository.root / "calendar" / "days").mkdir(parents=True, exist_ok=True)
    create_entity(
        repository,
        SCHEMA,
        path="calendar/days/2026-08-18.md",
        entity_id="date:2026-08-18",
        metadata={"name": "2026-08-18", "type": "calendar_day", "date": "2026-08-18"},
        content="- Entry",
        actor="test",
        now=NOW,
    )
    before = repository.read_text("calendar/days/2026-08-18.md")
    with pytest.raises(NoteValidationError):
        update_entity(
            repository,
            SCHEMA,
            path="calendar/days/2026-08-18.md",
            expected_id="date:2026-08-18",
            set_metadata={},
            remove_metadata=("date",),
            actor="updater",
            now=NOW,
        )
    assert repository.read_text("calendar/days/2026-08-18.md") == before

    repository.replace_text("calendar/days/2026-08-18.md", "not markdown")
    with pytest.raises(NoteFormatError):
        update_entity(
            repository,
            SCHEMA,
            path="calendar/days/2026-08-18.md",
            expected_id="date:2026-08-18",
            set_metadata={},
            actor="updater",
            now=NOW,
        )


def test_update_rejects_schema_invalid_existing_note_without_modification(
    repository: VaultRepository,
) -> None:
    """A syntactically valid but non-canonical existing note is not updateable."""
    create_person(repository)
    repository.replace_text(
        "people/bea.md",
        repository.read_text("people/bea.md").replace('type: "person"', 'type: "unknown"'),
    )
    before = repository.read_text("people/bea.md")

    with pytest.raises(NoteValidationError):
        update_entity(
            repository,
            SCHEMA,
            path="people/bea.md",
            expected_id="person-bea",
            set_metadata={"relationship_to_user": "partner"},
            actor="updater",
            now=NOW,
        )

    assert repository.read_text("people/bea.md") == before


def test_update_invalid_path_is_rejected(repository: VaultRepository) -> None:
    """Persistence delegates unsafe path handling to the repository boundary."""
    with pytest.raises(InvalidNotePath):
        update_entity(
            repository,
            SCHEMA,
            path="../outside.md",
            expected_id="person-bea",
            set_metadata={},
            actor="updater",
            now=NOW,
        )
