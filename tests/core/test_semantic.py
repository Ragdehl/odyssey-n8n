"""Focused deterministic tests for Phase 10 semantic candidate retrieval."""

from __future__ import annotations

import json
import sqlite3
import sys
import types
from collections.abc import Sequence
from copy import deepcopy
from pathlib import Path

import pytest

from odyssey_core.notes import Note, serialize_note, validate_note
from odyssey_core.semantic import (
    FastEmbedTextEmbedder,
    SemanticEntityIndex,
    SemanticIndexError,
    build_semantic_retrieval_text,
    find_semantic_entity_candidates,
)
from odyssey_core.storage import VaultRepository

REPOSITORY_ROOT = Path(__file__).resolve().parents[2]


class KeywordEmbedder:
    """Provide stable semantic-like vectors without a downloaded model in CI."""

    model_name = "tests/keyword-embedder"
    model_version = "1"

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Embed fixture notes using deterministic domain keywords."""
        return [self._embed(text) for text in texts]

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Embed fixture queries using the same deterministic keyword space."""
        return [self._embed(text) for text in texts]

    @staticmethod
    def _embed(text: str) -> list[float]:
        lowered = text.casefold()
        return [
            float(any(word in lowered for word in ("wife", "spouse", "femme", "mujer"))),
            float(any(word in lowered for word in ("xavi", "partner"))),
            float(any(word in lowered for word in ("carrefour", "store", "balma"))),
            float(any(word in lowered for word in ("project", "odyssey"))),
            0.25,
        ]


class BacklinkEmbedder:
    """Make one synthetic backlink phrase independently searchable."""

    model_name = "tests/backlink-embedder"
    model_version = "1"

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [self._embed(text) for text in texts]

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [self._embed(text) for text in texts]

    @staticmethod
    def _embed(text: str) -> list[float]:
        return [float("violet monocle" in text.casefold()), 1.0]


def test_fastembed_defaults_to_local_files_only(monkeypatch: pytest.MonkeyPatch) -> None:
    """Pass the offline-only default through to FastEmbed without loading a real model."""
    captured: dict[str, object] = {}

    class FakeTextEmbedding:
        """Capture constructor arguments for the optional FastEmbed boundary test."""

        def __init__(self, **kwargs: object) -> None:
            captured.update(kwargs)

    fake_fastembed = types.ModuleType("fastembed")
    fake_fastembed.TextEmbedding = FakeTextEmbedding  # type: ignore[attr-defined]
    fake_fastembed.__version__ = "test"
    monkeypatch.setitem(sys.modules, "fastembed", fake_fastembed)

    embedder = FastEmbedTextEmbedder(cache_dir=Path("/tmp/phase16-test-cache"))

    assert captured["local_files_only"] is True
    assert captured["cache_dir"] == "/tmp/phase16-test-cache"
    assert embedder.model_version == "fastembed-test"


@pytest.fixture
def schema() -> dict:
    """Load the canonical schema used by production validation."""
    return json.loads((REPOSITORY_ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def valid_note(note_id: str, note_type: str, content: str, **metadata: object) -> Note:
    """Create one schema-valid note fixture with optional domain metadata."""
    values = {
        "id": note_id,
        "name": str(metadata.pop("name", note_id.replace("person-", "").replace("-", " ").title())),
        "type": note_type,
        "created_at": "2026-08-16T12:00:00Z",
        "updated_at": "2026-08-16T12:00:00Z",
        "created_by": {"human": None, "app": "pytest"},
        "updated_by": {"human": None, "app": "pytest"},
        "revision": 1,
        "schema_version": 3,
        **metadata,
    }
    return Note(metadata=values, content=content)  # type: ignore[arg-type]


def write_note(vault: Path, path: str, note: Note) -> None:
    """Write a controlled canonical Markdown fixture beneath a temporary vault."""
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(serialize_note(note), encoding="utf-8")


def test_projection_includes_useful_fields_and_human_wikilink_text() -> None:
    """Project names, aliases, type, domain metadata, and readable link labels."""
    note = valid_note(
        "person-beatriz",
        "person",
        "Partner of [[people/Xavi|Xavi]]. Related to [[Atomic notes]].",
        aliases=["Bea"],
        name="Beatriz Alonso",
        origin="spouse",
    )
    schema = json.loads((REPOSITORY_ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    schema = deepcopy(schema)
    next(item for item in schema["types"] if item["id"] == "person")["properties"] = [
        {"id": "origin", "value_type": "string", "required": False, "description": "Origin."}
    ]
    validate_note(note, schema)

    projection = build_semantic_retrieval_text(note, "people/Beatriz Alonso.md")

    assert "Name: Beatriz Alonso" in projection
    assert "Aliases: Bea" in projection
    assert "Type: person" in projection
    assert "Origin: spouse" in projection
    assert "Partner of Xavi. Related to Atomic notes." in projection
    assert "created_at" not in projection
    assert "[[" not in projection


def test_projection_excludes_controlled_tags_from_identity_text() -> None:
    """Changing classification facets must not change semantic identity input."""
    base = valid_note("person-beatriz", "person", "Partner of [[Xavi]].")
    tagged = valid_note("person-beatriz", "person", "Partner of [[Xavi]].", tags=["idea"])
    assert build_semantic_retrieval_text(
        tagged, "people/Beatriz.md"
    ) == build_semantic_retrieval_text(base, "people/Beatriz.md")


def test_rebuild_replaces_and_delete_removes_only_derived_index(
    tmp_path: Path, schema: dict
) -> None:
    """Fully rebuild a disposable index and delete it without changing source notes."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/Beatriz.md", valid_note("beatriz", "person", "My wife."))
    source = vault / "people/Beatriz.md"
    original = source.read_bytes()
    source_mode = source.stat().st_mode
    source.chmod(0o444)
    index = SemanticEntityIndex(tmp_path / "derived" / "semantic.sqlite3")

    try:
        assert index.rebuild(VaultRepository(vault), schema, KeywordEmbedder()) == 1
        first_size = index.path.stat().st_size
        write_note(
            vault,
            "stores/Carrefour Balma.md",
            valid_note("carrefour-balma", "project", "My normal Carrefour store."),
        )
        assert index.rebuild(VaultRepository(vault), schema, KeywordEmbedder()) == 2
        assert index.path.stat().st_size == first_size
        assert source.read_bytes() == original
        index.delete()
        assert not index.path.exists()
        assert source.read_bytes() == original
    finally:
        source.chmod(source_mode)


def test_semantic_index_includes_application_managed_knowledge(
    tmp_path: Path, schema: dict
) -> None:
    """Calendar is indexed directly, while legacy write lookup retains its ordinary scope."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/Ada.md", valid_note("ada", "person", "Researcher."))
    write_note(
        vault,
        "calendar/days/2026-10-01.md",
        valid_note(
            "calendar-day-2026-10-01",
            "calendar_day",
            "Vino el fontanero.",
            name="2026-10-01",
            date="2026-10-01",
        ),
    )
    index = SemanticEntityIndex(tmp_path / "semantic.sqlite3")

    assert index.rebuild(VaultRepository(vault), schema, KeywordEmbedder()) == 2
    assert {item.id for item in index.find_candidates(KeywordEmbedder(), "2026-10-01")} == {
        "ada", "calendar-day-2026-10-01"
    }
    assert [item.id for item in index.find_candidates(
        KeywordEmbedder(), "2026-10-01", type="calendar_day"
    )] == ["calendar-day-2026-10-01"]
    assert [item.id for item in index.find_candidates(
        KeywordEmbedder(), "2026-10-01", eligible_types=frozenset({"person"}), limit=1
    )] == ["ada"]


def test_delete_refuses_arbitrary_existing_file(tmp_path: Path) -> None:
    """Leave an arbitrary configured file untouched when index identity cannot be verified."""
    target = tmp_path / "important.txt"
    target.write_text("canonical data", encoding="utf-8")

    with pytest.raises(SemanticIndexError, match="unverified semantic index"):
        SemanticEntityIndex(target).delete()

    assert target.read_text(encoding="utf-8") == "canonical data"


@pytest.mark.parametrize("malformed", [True, False])
def test_delete_refuses_non_odyssey_sqlite(tmp_path: Path, *, malformed: bool) -> None:
    """Leave malformed and structurally valid non-Odyssey SQLite files untouched."""
    target = tmp_path / "other.sqlite3"
    if malformed:
        target.write_bytes(b"not sqlite")
    else:
        with sqlite3.connect(target) as connection:
            connection.execute("CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
            connection.execute("INSERT INTO metadata VALUES ('application', 'someone-else')")
    before = target.read_bytes()

    with pytest.raises(SemanticIndexError, match="unverified semantic index"):
        SemanticEntityIndex(target).delete()

    assert target.read_bytes() == before


def test_delete_missing_index_is_a_no_op(tmp_path: Path) -> None:
    """Allow cleanup callers to delete an already-absent index harmlessly."""
    SemanticEntityIndex(tmp_path / "missing.sqlite3").delete()


def test_type_filter_top_n_context_and_candidate_only_contract(
    tmp_path: Path, schema: dict
) -> None:
    """Filter before top-N and return ranking evidence without final resolution claims."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/Beatriz A.md", valid_note("a", "person", "The user's wife."))
    write_note(vault, "people/Beatriz B.md", valid_note("b", "person", "Xavi's wife."))
    write_note(vault, "people/Xavi.md", valid_note("xavi", "person", "Partner of Beatriz B."))
    write_note(vault, "stores/Carrefour.md", valid_note("store", "project", "Carrefour store."))
    index = SemanticEntityIndex(tmp_path / "semantic.sqlite3")
    index.rebuild(VaultRepository(vault), schema, KeywordEmbedder())

    candidates = find_semantic_entity_candidates(
        index,
        KeywordEmbedder(),
        "the other Beatriz",
        context="Dinner with Xavi and his partner",
        type="person",
        limit=2,
    )

    assert {candidate.id for candidate in candidates} == {"b", "xavi"}
    assert len(candidates) == 2
    assert all(candidate.type == "person" for candidate in candidates)
    assert all(
        not hasattr(candidate, field)
        for candidate in candidates
        for field in ("resolved", "confidence", "outcome")
    )


def test_equal_scores_use_stable_name_path_id_order(tmp_path: Path, schema: dict) -> None:
    """Break cosine ties deterministically instead of depending on SQLite row order."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/Zed.md", valid_note("1", "person", "Colleague.", name="Zed"))
    write_note(vault, "archive/amy.md", valid_note("3", "person", "Colleague.", name="amy"))
    write_note(vault, "people/Amy.md", valid_note("2", "person", "Colleague.", name="Amy"))
    index = SemanticEntityIndex(tmp_path / "semantic.sqlite3")
    index.rebuild(VaultRepository(vault), schema, KeywordEmbedder())

    candidates = index.find_candidates(KeywordEmbedder(), "unknown person", limit=3)

    assert [candidate.path for candidate in candidates] == [
        "archive/amy.md",
        "people/Amy.md",
        "people/Zed.md",
    ]


@pytest.mark.parametrize(
    "source",
    [
        "# missing frontmatter",
        "---\nid: bad\ntype: definitely-unknown\n---\n\nInvalid schema type",
    ],
)
def test_invalid_source_fails_without_replacing_existing_index(
    tmp_path: Path, schema: dict, source: str
) -> None:
    """Fail closed on malformed/schema-invalid Markdown and preserve the last good index."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/Good.md", valid_note("good", "person", "A person."))
    index = SemanticEntityIndex(tmp_path / "semantic.sqlite3")
    index.rebuild(VaultRepository(vault), schema, KeywordEmbedder())
    before = index.path.read_bytes()
    (vault / "bad.md").write_text(source, encoding="utf-8")

    with pytest.raises(SemanticIndexError, match="invalid note: bad.md"):
        index.rebuild(VaultRepository(vault), schema, KeywordEmbedder())

    assert index.path.read_bytes() == before
    assert [candidate.id for candidate in index.find_candidates(KeywordEmbedder(), "person")] == [
        "good"
    ]


def test_invalid_query_constraints_fail_clearly(tmp_path: Path, schema: dict) -> None:
    """Reject empty references, unknown types, and non-positive limits."""
    vault = tmp_path / "vault"
    vault.mkdir()
    index = SemanticEntityIndex(tmp_path / "semantic.sqlite3")
    index.rebuild(VaultRepository(vault), schema, KeywordEmbedder())

    with pytest.raises(ValueError, match="must not be empty"):
        index.find_candidates(KeywordEmbedder(), " ")
    with pytest.raises(ValueError, match="Unknown canonical"):
        index.find_candidates(KeywordEmbedder(), "person", type="unknown")
    with pytest.raises(ValueError, match="positive integer"):
        index.find_candidates(KeywordEmbedder(), "person", limit=0)


def test_missing_index_fails_safely(tmp_path: Path) -> None:
    """Require an explicitly rebuilt derived index rather than scanning during lookup."""
    index = SemanticEntityIndex(tmp_path / "missing.sqlite3")

    with pytest.raises(SemanticIndexError, match="compatible semantic index"):
        index.find_candidates(KeywordEmbedder(), "my wife")


def test_semantic_index_translates_corrupt_json_metadata(tmp_path: Path, schema: dict) -> None:
    """Translate corrupt stored canonical-type JSON into the documented index error."""
    vault = tmp_path / "vault"
    vault.mkdir()
    index = SemanticEntityIndex(tmp_path / "semantic.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(VaultRepository(vault), schema, embedder)
    with sqlite3.connect(index.path) as connection:
        connection.execute(
            "UPDATE metadata SET value = ? WHERE key = ?", ("{broken", "canonical_types")
        )
        connection.commit()

    with pytest.raises(SemanticIndexError, match="compatible semantic index"):
        index.find_candidates(embedder, "my wife")


def test_semantic_index_translates_non_integer_dimension_metadata(
    tmp_path: Path, schema: dict
) -> None:
    """Translate corrupt stored dimension metadata into the documented index error."""
    vault = tmp_path / "vault"
    vault.mkdir()
    index = SemanticEntityIndex(tmp_path / "semantic.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(VaultRepository(vault), schema, embedder)
    with sqlite3.connect(index.path) as connection:
        connection.execute(
            "UPDATE metadata SET value = ? WHERE key = ?", ("not-an-integer", "dimension")
        )
        connection.commit()

    with pytest.raises(SemanticIndexError, match="invalid embedding dimension"):
        index.find_candidates(embedder, "my wife")


def test_index_cannot_be_stored_inside_authoritative_vault(tmp_path: Path, schema: dict) -> None:
    """Enforce that disposable semantic state stays outside canonical Markdown knowledge."""
    vault = tmp_path / "vault"
    vault.mkdir()
    index = SemanticEntityIndex(vault / ".derived" / "semantic.sqlite3")

    with pytest.raises(SemanticIndexError, match="outside the Markdown vault"):
        index.rebuild(VaultRepository(vault), schema, KeywordEmbedder())

    assert not index.path.exists()


def test_backlink_evidence_enters_semantic_candidates_before_limit_and_refreshes(
    tmp_path: Path, schema: dict
) -> None:
    """Find an empty identity through one canonical incoming fact before Top-K truncation."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/target.md", valid_note("target", "person", "", name="Target"))
    write_note(
        vault,
        "people/distractor.md",
        valid_note("distractor", "person", "", name="Distractor"),
    )
    source_path = vault / "projects/source.md"
    write_note(
        vault,
        "projects/source.md",
        valid_note("source", "project", "Uses a violet monocle with [[people/target|Target]]."),
    )
    repository = VaultRepository(vault)
    index = SemanticEntityIndex(tmp_path / "semantic.sqlite3")
    embedder = BacklinkEmbedder()
    index.rebuild(repository, schema, embedder)

    candidates = index.find_candidates(
        embedder, "Target", context="violet monocle", type="person", limit=1
    )
    assert [candidate.id for candidate in candidates] == ["target"]

    write_note(
        vault,
        "projects/source.md",
        valid_note("source", "project", "Uses a copper compass with [[people/target|Target]]."),
    )
    index.rebuild(repository, schema, embedder)
    stale_phrase = index.find_candidates(
        embedder, "Target", context="violet monocle", type="person", limit=1
    )
    assert "target" not in [candidate.id for candidate in stale_phrase]

    write_note(
        vault,
        "projects/source.md",
        valid_note("source", "project", "Uses a violet monocle."),
    )
    index.rebuild(repository, schema, embedder)
    unlinked_phrase = index.find_candidates(
        embedder, "Target", context="violet monocle", type="person", limit=1
    )
    assert "target" not in [candidate.id for candidate in unlinked_phrase]

    source_path.unlink()
    index.rebuild(repository, schema, embedder)
    deleted_source_phrase = index.find_candidates(
        embedder, "Target", context="violet monocle", type="person", limit=1
    )
    assert "target" not in [candidate.id for candidate in deleted_source_phrase]


def test_empty_vault_returns_no_candidates(tmp_path: Path, schema: dict) -> None:
    """Treat a valid empty derived index as an empty candidate set."""
    vault = tmp_path / "vault"
    vault.mkdir()
    index = SemanticEntityIndex(tmp_path / "semantic.sqlite3")
    index.rebuild(VaultRepository(vault), schema, KeywordEmbedder())

    assert index.find_candidates(KeywordEmbedder(), "my wife") == ()


def test_rebuild_accepts_a_read_only_vault(tmp_path: Path, schema: dict) -> None:
    """Require only canonical source reads while writing derived state elsewhere."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "Beatriz.md", valid_note("beatriz", "person", "My wife."))
    original_mode = vault.stat().st_mode
    vault.chmod(0o555)
    index = SemanticEntityIndex(tmp_path / "runtime" / "semantic.sqlite3")

    try:
        assert index.rebuild(VaultRepository(vault), schema, KeywordEmbedder()) == 1
    finally:
        vault.chmod(original_mode)
