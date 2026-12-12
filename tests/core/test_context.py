"""Focused deterministic tests for Phase 13 general knowledge retrieval."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Sequence
from copy import deepcopy
from pathlib import Path

import pytest

from odyssey_core.atomic_facts import render_atomic_facts
from odyssey_core.context import (
    ContextFilter,
    ContextIndex,
    ContextIndexError,
    ContextRetrievalError,
    build_context_retrieval_text,
    extract_wikilink_targets,
    find_filtered_note_ids,
    get_context,
    validate_context_filters,
)
from odyssey_core.notes import Note, serialize_note
from odyssey_core.semantic import (
    SemanticEntityIndex,
    SemanticIndexError,
    build_semantic_retrieval_text,
)
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]


def test_context_query_indexes_rebuild_migrate_and_survive_incremental_refresh(
    tmp_path: Path, schema: dict
) -> None:
    schema = json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/ada.md", note("ada", "person", "Engineer.", ciudad="Albi"))
    repository = VaultRepository(vault)
    path = tmp_path / "context.sqlite3"
    index = ContextIndex(path)
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    expected_names = {
        "context_properties_note_field_type_value",
        "context_properties_note_field_type_integer",
        "context_note_links_target_source",
        "context_notes_type_name",
        "context_projection_created_note",
    }
    with sqlite3.connect(path) as connection:
        original_names = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_schema WHERE type='index'")
        }
        for name in expected_names:
            connection.execute(f'DROP INDEX "{name}"')
    assert expected_names <= original_names

    migrated = ContextIndex(path)
    with sqlite3.connect(path) as connection:
        migrated_names = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_schema WHERE type='index'")
        }
        assert expected_names <= migrated_names
    assert migrated.query_sql(
        "SELECT value FROM properties WHERE note_id='ada' AND field='ciudad'"
    )["rows"] == [["Albi"]]
    assert (
        migrated.find_candidates(schema, embedder, "engineer", type="person", limit=1)[0].id
        == "ada"
    )
    write_note(vault, "people/ada.md", note("ada", "person", "Engineer.", ciudad="Lugo"))
    migrated.refresh_notes(repository, schema, embedder, note_ids=("ada",))
    assert migrated.query_sql(
        "SELECT value FROM properties WHERE note_id='ada' AND field='ciudad'"
    )["rows"] == [["Lugo"]]
    with sqlite3.connect(path) as connection:
        assert expected_names <= {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_schema WHERE type='index'")
        }


def test_context_filter_enforces_schema_enum_values(schema: dict) -> None:
    """Reject non-canonical query operands and retain canonical matching behavior."""
    changed = deepcopy(schema)
    changed["types"][0]["properties"].append(
        {
            "id": "category",
            "value_type": "string",
            "required": False,
            "description": "Canonical category.",
            "constraints": {"enum": ["research", "personal"]},
            "filterable": True,
        }
    )
    assert validate_context_filters(changed, [ContextFilter("category", "eq", "research")])
    with pytest.raises(ValueError, match="outside the declared enum"):
        validate_context_filters(changed, [ContextFilter("category", "eq", "Investigación")])


def test_empty_wikilink_alias_projects_no_visible_source_words() -> None:
    """Index a structural backlink even when its source has no visible identity span."""
    markdown = "The action happened [[people/alex-test|]] during the repair."

    assert extract_wikilink_targets(markdown) == (("people/alex-test", ""),)
    assert build_semantic_retrieval_text(
        calendar_day("2026-11-13", markdown), "calendar/days/2026-11-13.md"
    ).endswith("The action happened  during the repair.")


def test_empty_wikilink_alias_keeps_its_target_without_visible_text() -> None:
    """Index a structural backlink even when its source has no visible identity span."""
    markdown = "The action happened [[people/alex-test|]] during the repair."

    assert extract_wikilink_targets(markdown) == (("people/alex-test", ""),)
    projected = build_context_retrieval_text(
        calendar_day("2026-11-13", markdown), "calendar/days/2026-11-13.md"
    )
    assert projected.endswith("The action happened  during the repair.")


def test_empty_alias_backlink_is_indexed_from_fact_owner_to_identity(
    tmp_path: Path, schema: dict
) -> None:
    """Keep the physical identity edge when an implicit participant has no display span."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/alex-test.md", note("alex-test", "person", "", name="Alex Test"))
    write_note(
        vault,
        "calendar/days/2026-11-13.md",
        calendar_day("2026-11-13", atomic_fact("Reparé [[people/alex-test|]] la bicicleta.")),
    )
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(VaultRepository(vault), schema, RelationshipEmbedder())

    with sqlite3.connect(index.path) as connection:
        edges = connection.execute("SELECT source_id, target_id, label FROM note_links").fetchall()

    assert edges == [("calendar-day-2026-11-13", "alex-test", "")]


def test_full_and_incremental_indexes_keep_retired_basename_collisions(
    tmp_path: Path, schema: dict
) -> None:
    """Resolve exact active paths while keeping basename homonyms ambiguous after retirement."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/ada.md", note("people-ada", "person", "", name="Ada"))
    write_note(vault, "archive/ada.md", note("archive-ada", "person", "", name="Archived Ada"))
    write_note(vault, "projects/bare.md", note("bare", "project", "[[ada]]"))
    write_note(vault, "projects/exact.md", note("exact", "project", "[[archive/ada]]"))
    repository = VaultRepository(vault)
    context = ContextIndex(tmp_path / "context.sqlite3")
    semantic = SemanticEntityIndex(tmp_path / "semantic.sqlite3")
    embedder = RelationshipEmbedder()
    for index in (context, semantic):
        index.rebuild(repository, schema, embedder)

    def projected_links() -> list[tuple[str, str]]:
        with sqlite3.connect(context.path) as connection:
            return connection.execute(
                "SELECT source_id, target_id FROM note_links ORDER BY source_id"
            ).fetchall()

    assert projected_links() == [("exact", "archive-ada")]
    with sqlite3.connect(semantic.path) as connection:
        assert connection.execute(
            "SELECT source_id FROM incoming_evidence WHERE target_id='archive-ada'"
        ).fetchall() == [("exact",)]

    write_note(vault, "people/ada.md", note("people-ada", "person", "", name="Ada", deleted=True))
    for index in (context, semantic):
        index.refresh_notes(repository, schema, embedder, note_ids=("people-ada",))

    assert projected_links() == [("exact", "archive-ada")]
    with sqlite3.connect(semantic.path) as connection:
        assert connection.execute(
            "SELECT source_id FROM incoming_evidence WHERE target_id='archive-ada'"
        ).fetchall() == [("exact",)]


class KeywordEmbedder:
    """Provide a deterministic small vector space without model downloads."""

    model_name = "tests/context-embedder"
    model_version = "1"

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Embed note projections in input order."""
        return [self._embed(text) for text in texts]

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Embed query projections in input order."""
        return [self._embed(text) for text in texts]

    @staticmethod
    def _embed(text: str) -> list[float]:
        """Map fixture text to stable keyword dimensions."""
        lowered = text.casefold()
        return [
            float("odyssey" in lowered),
            float("interface" in lowered or "gui" in lowered),
            float("mobile" in lowered),
            float("idea" in lowered),
            0.25,
        ]


class RelationshipEmbedder:
    """Rank synthetic linked facts by their visible query vocabulary without a provider."""

    model_name = "tests/relationship-embedder"
    model_version = "1"

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Embed fact snippets in the same deterministic keyword space as queries."""
        return [self._embed(text) for text in texts]

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Embed interpreted retrieval questions without contacting a provider."""
        return [self._embed(text) for text in texts]

    @staticmethod
    def _embed(text: str) -> list[float]:
        """Keep school, work, and entity wording independently rankable in fixtures."""
        lowered = text.casefold()
        return [
            float("bruno" in lowered),
            float("colegio" in lowered or "school" in lowered),
            float("trabaja" in lowered or "works" in lowered),
            0.25,
        ]


class BacklinkOnlyEmbedder:
    """Rank a target only when its incoming fact is part of the stored projection."""

    model_name = "tests/backlink-only"
    model_version = "1"

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [self._embed(text) for text in texts]

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [self._embed(text) for text in texts]

    @staticmethod
    def _embed(text: str) -> list[float]:
        return [float("violet monocle" in text.casefold()), 1.0]


@pytest.fixture
def schema() -> dict:
    """Load the canonical schema."""
    return json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def note(note_id: str, note_type: str, content: str, **metadata: object) -> Note:
    """Build a schema-valid test note."""
    return Note(
        metadata={
            "id": note_id,
            "name": str(metadata.pop("name", note_id.replace("-", " ").title())),
            "type": note_type,
            "created_at": "2026-08-16T12:00:00Z",
            "updated_at": "2026-08-16T12:00:00Z",
            "created_by": {"human": None, "app": "pytest"},
            "updated_by": {"human": None, "app": "pytest"},
            "revision": 1,
            "schema_version": 3,
            **metadata,
        },
        content=content,
    )  # type: ignore[arg-type]


def calendar_day(date: str, content: str, **metadata: object) -> Note:
    """Build the current app-managed owner for facts captured on one calendar date."""
    return note(
        f"calendar-day-{date}",
        "calendar_day",
        content,
        name=date,
        date=date,
        **metadata,
    )


def write_note(vault: Path, path: str, value: Note) -> None:
    """Write one fixture note."""
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(serialize_note(value), encoding="utf-8")


def atomic_fact(text: str, ordinal: int = 0) -> str:
    """Render one current canonical fact block for relationship-context fixtures."""
    return render_atomic_facts((text,), "relationship-context", (ordinal,), "2026-09-24")


def copy_schema(schema: dict) -> dict:
    """Return an isolated in-memory schema variant for compatibility tests."""
    return deepcopy(schema)


def test_context_projection_includes_tags_and_excludes_lifecycle() -> None:
    """Project general knowledge fields and readable wikilinks, not lifecycle clutter."""
    value = note(
        "gui",
        "project",
        "Build [[Odyssey|the project]] interface.",
        tags=["idea", "explore"],
        aliases=["GUI"],
        subtype="system",
        name="Odyssey GUI",
    )
    projection = build_context_retrieval_text(value, "ideas/Odyssey GUI.md")
    assert "Name: Odyssey GUI" in projection
    assert "Aliases: GUI" in projection
    assert "Tags: idea, explore" in projection
    assert "Subtype: system" in projection
    assert "Build the project interface." in projection
    assert "created_at" not in projection
    assert "schema_version" not in projection
    assert "[[" not in projection
    assert "Tags:" not in build_semantic_retrieval_text(value, "ideas/Odyssey GUI.md")


def test_context_retrieval_includes_application_managed_notes(tmp_path: Path, schema: dict) -> None:
    """All active notes are knowledge sources; legacy write selection stays ordinary."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "concepts/other.md", note("other", "project", "Other knowledge."))
    write_note(
        vault,
        "calendar/days/2026-10-01.md",
        note(
            "calendar-day-2026-10-01",
            "calendar_day",
            "Odyssey happened today.",
            name="2026-10-01",
            date="2026-10-01",
        ),
    )
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(VaultRepository(vault), schema, KeywordEmbedder())

    candidates = index.find_candidates(schema, KeywordEmbedder(), "odyssey", limit=5)

    assert {item.id for item in candidates} == {"other", "calendar-day-2026-10-01"}
    assert [
        item.id
        for item in index.find_candidates(
            schema, KeywordEmbedder(), "2026-10-01", type="calendar_day", limit=5
        )
    ] == ["calendar-day-2026-10-01"]
    repository = VaultRepository(vault)
    filters = (
        ContextFilter("created_at", "gte", "2026-08-16T00:00:00Z"),
        ContextFilter("created_at", "lt", "2026-08-17T00:00:00Z"),
    )
    assert find_filtered_note_ids(repository, schema, filters, include_managed=True) == {
        "other",
        "calendar-day-2026-10-01",
    }
    assert find_filtered_note_ids(
        repository, schema, filters, include_managed=True, note_type="calendar_day"
    ) == {"calendar-day-2026-10-01"}
    assert find_filtered_note_ids(repository, schema, filters) == {"other"}
    package = get_context(
        repository,
        schema,
        index,
        KeywordEmbedder(),
        query="Odyssey happened today.",
        limit=5,
        type="calendar_day",
    )
    assert [item.id for item in package.items] == ["calendar-day-2026-10-01"]
    assert "Odyssey happened today." in package.items[0].content


def test_read_only_sql_calendar_interval_across_utc_midnight(tmp_path: Path, schema: dict) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    for identity, created in (
        ("before", "2026-11-12T22:59:59Z"),
        ("first", "2026-11-12T23:00:00Z"),
        ("last", "2026-11-13T22:59:59Z"),
        ("after", "2026-11-13T23:00:00Z"),
    ):
        write_note(
            vault,
            f"people/{identity}.md",
            note(identity, "person", "", created_at=created, updated_at=created),
        )
    index = ContextIndex(tmp_path / "context.sqlite3")
    index.rebuild(VaultRepository(vault), schema, KeywordEmbedder())
    assert index.query_sql("""
        SELECT note_id FROM note_projection
        WHERE julianday(created_at) >= julianday('2026-11-13T00:00:00+01:00')
          AND julianday(created_at) < julianday('2026-11-14T00:00:00+01:00')
        ORDER BY note_id
    """)["rows"] == [["first"], ["last"]]


def test_read_only_sql_uses_actual_knowledge_tables_without_member_cap(
    tmp_path: Path, schema: dict
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    for i in range(125):
        write_note(vault, f"people/person-{i}.md", note(f"person-{i}", "person", ""))
    write_note(
        vault,
        "calendar/days/2026-10-01.md",
        calendar_day("2026-10-01", "[[people/person-0|Person 0]] visited."),
    )
    index = ContextIndex(tmp_path / "context.sqlite3")
    index.rebuild(VaultRepository(vault), schema, KeywordEmbedder())
    assert {"notes", "properties", "note_projection", "note_links", "incoming_evidence"}.issubset(
        {row["name"] for row in index.sql_schema()}
    )
    before = index.path.read_bytes()
    result = index.query_sql("SELECT id FROM notes ORDER BY id")
    assert result["columns"] == ["id"]
    assert len(result["rows"]) == 126
    assert index.query_sql("SELECT type, COUNT(*) FROM notes GROUP BY type ORDER BY type")[
        "rows"
    ] == [["calendar_day", 1], ["person", 125]]
    assert index.query_sql("""WITH linked AS (SELECT source_id, target_id FROM note_links)
        SELECT n.type, linked.target_id FROM linked JOIN notes n ON n.id=linked.source_id""")[
        "rows"
    ] == [["calendar_day", "person-0"]]
    for sql in (
        "DELETE FROM notes",
        "UPDATE notes SET primary_name='x'",
        "DROP TABLE notes",
        "ATTACH DATABASE ':memory:' AS other",
        "PRAGMA query_only=OFF",
        "SELECT load_extension('untrusted')",
        "CREATE TEMP TABLE t(x)",
        "SELECT * FROM nonexistent",
        "SELECT 1; SELECT 2",
    ):
        with pytest.raises(sqlite3.Error):
            index.query_sql(sql)
    assert index.path.read_bytes() == before


def test_related_context_exposes_one_linked_shared_fact_with_source_provenance(
    tmp_path: Path, schema: dict
) -> None:
    """Expose a shared school fact from its event source, not by copying it to Bruno."""
    vault = tmp_path / "vault"
    vault.mkdir()
    bruno = note("bruno", "person", "Bruno Test vive en París.", name="Bruno Test")
    source = calendar_day(
        "2026-09-24",
        atomic_fact(
            "Todos fuimos al colegio Laia con [[people/clara-test|Clara Test]], "
            "[[people/bruno-test|Bruno Test]] y [[people/marta-test|Marta Test]]."
        ),
    )
    write_note(vault, "people/bruno-test.md", bruno)
    write_note(vault, "calendar/days/2026-09-24.md", source)
    write_note(vault, "people/clara-test.md", note("clara", "person", "", name="Clara Test"))
    write_note(vault, "people/marta-test.md", note("marta", "person", "", name="Marta Test"))
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    embedder = RelationshipEmbedder()
    index.rebuild(repository, schema, embedder)

    package = get_context(
        repository,
        schema,
        index,
        embedder,
        query="¿A qué colegio fue Bruno Test?",
        limit=1,
        allowed_note_ids=frozenset({"bruno"}),
    )

    assert [item.id for item in package.items] == ["bruno"]
    assert len(package.related_items) == 1
    related = package.related_items[0]
    assert related.target_id == "bruno"
    assert related.direction == "incoming"
    assert related.source_id == "calendar-day-2026-09-24"
    assert related.source_name == "2026-09-24"
    assert related.source_path == "calendar/days/2026-09-24.md"
    assert related.content == (
        "Todos fuimos al colegio Laia con [[people/clara-test|Clara Test]], "
        "[[people/bruno-test|Bruno Test]] y [[people/marta-test|Marta Test]]."
    )
    assert "colegio Laia" in related.content
    assert "colegio Laia" not in repository.read_text("people/bruno-test.md")


def test_backlink_context_competes_before_limit_and_retains_provenance_and_freshness(
    tmp_path: Path, schema: dict
) -> None:
    """Rank an empty target by its source fact and refresh after edit, unlink, and deletion."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/target.md", note("target", "person", "", name="Target"))
    write_note(
        vault,
        "people/distractor.md",
        note("distractor", "person", "", name="Distractor"),
    )
    source_path = vault / "projects/source.md"
    write_note(
        vault,
        "projects/source.md",
        note("source", "project", "Uses a violet monocle with [[people/target|Target]]."),
    )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    embedder = BacklinkOnlyEmbedder()
    index.rebuild(repository, schema, embedder)

    package = get_context(
        repository, schema, index, embedder, query="violet monocle", type="person", limit=1
    )
    assert [item.id for item in package.items] == ["target"]
    evidence = package.related_items[0]
    assert evidence.direction == "incoming"
    assert evidence.source_id == "source"
    assert evidence.source_path == "projects/source.md"
    assert "violet monocle" in evidence.content
    assert "violet monocle" not in repository.read_text("people/target.md")

    for body in (
        "Uses a copper compass with [[people/target|Target]].",
        "Uses a violet monocle without a linked identity.",
    ):
        write_note(vault, "projects/source.md", note("source", "project", body))
        index.rebuild(repository, schema, embedder)
        candidates = index.find_candidates(
            schema, embedder, "violet monocle", limit=1, type="person"
        )
        assert "target" not in [item.id for item in candidates]

    source_path.unlink()
    index.rebuild(repository, schema, embedder)
    candidates = index.find_candidates(schema, embedder, "violet monocle", limit=1, type="person")
    assert "target" not in [item.id for item in candidates]


def test_related_context_rejects_stale_or_deleted_backlink_sources(
    tmp_path: Path, schema: dict
) -> None:
    """Re-ground candidates from Markdown instead of trusting a previously built link index."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/bruno.md", note("bruno", "person", "", name="Bruno"))
    source_path = "calendar/days/2026-09-24.md"
    write_note(
        vault,
        source_path,
        calendar_day("2026-09-24", atomic_fact("Bruno fue al colegio Laia con [[Bruno]].")),
    )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    embedder = RelationshipEmbedder()
    index.rebuild(repository, schema, embedder)

    write_note(
        vault,
        source_path,
        calendar_day("2026-09-24", atomic_fact("La cena ya no enlaza a nadie.")),
    )
    stale = get_context(
        repository,
        schema,
        index,
        embedder,
        query="¿A qué colegio fue Bruno?",
        limit=1,
        allowed_note_ids=frozenset({"bruno"}),
    )
    assert stale.related_items == ()

    write_note(
        vault,
        source_path,
        calendar_day(
            "2026-09-24", atomic_fact("Bruno fue al colegio Laia con [[Bruno]]."), deleted=True
        ),
    )
    deleted = get_context(
        repository,
        schema,
        index,
        embedder,
        query="¿A qué colegio fue Bruno?",
        limit=1,
        allowed_note_ids=frozenset({"bruno"}),
    )
    assert deleted.related_items == ()


def test_related_context_keeps_direct_items_primary_and_ranks_relevant_backlinks(
    tmp_path: Path, schema: dict
) -> None:
    """Keep an unrelated linked fact from using the one related-evidence context slot."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/bruno.md", note("bruno", "person", "Bruno es músico.", name="Bruno"))
    write_note(
        vault,
        "calendar/days/2026-09-24.md",
        calendar_day("2026-09-24", atomic_fact("Bruno fue al colegio Laia con [[Bruno]].")),
    )
    write_note(
        vault,
        "calendar/days/2026-09-25.md",
        calendar_day("2026-09-25", atomic_fact("[[Bruno]] asistió a una reunión de música.")),
    )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    embedder = RelationshipEmbedder()
    index.rebuild(repository, schema, embedder)

    package = get_context(
        repository,
        schema,
        index,
        embedder,
        query="¿A qué colegio fue Bruno?",
        limit=1,
        allowed_note_ids=frozenset({"bruno"}),
    )

    assert [item.content for item in package.items] == ["Bruno es músico."]
    assert [item.source_id for item in package.related_items] == ["calendar-day-2026-09-24"]


def test_related_context_projects_relevant_outgoing_fact_without_traversing(
    tmp_path: Path, schema: dict
) -> None:
    """Keep a current outgoing literal fact available as one-hop entity evidence."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(
        vault,
        "people/bruno.md",
        note(
            "bruno",
            "person",
            atomic_fact("[[Bruno]] trabaja con [[Airbus]]."),
            name="Bruno",
        ),
    )
    write_note(vault, "concepts/airbus.md", note("airbus", "project", "", name="Airbus"))
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    embedder = RelationshipEmbedder()
    index.rebuild(repository, schema, embedder)

    package = get_context(
        repository,
        schema,
        index,
        embedder,
        query="¿Con quién trabaja Bruno?",
        limit=1,
        allowed_note_ids=frozenset({"bruno"}),
    )

    assert [(item.direction, item.source_id, item.content) for item in package.related_items] == [
        ("outgoing", "bruno", "[[Bruno]] trabaja con [[Airbus]].")
    ]


def test_context_filters_tags_before_limit_and_returns_authoritative_content(
    tmp_path: Path, schema: dict
) -> None:
    """Apply all-tag filtering before top-N and return current Markdown content."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(
        vault,
        "ideas/Odyssey GUI.md",
        note("gui", "project", "Original GUI idea.", tags=["idea", "explore"]),
    )
    write_note(
        vault, "ideas/Mobile.md", note("mobile", "project", "Mobile capture.", tags=["idea"])
    )
    write_note(
        vault,
        "reference/Odyssey.md",
        note("reference", "document", "Reference only.", tags=["idea", "explore"]),
    )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "derived" / "context.sqlite3")
    embedder = KeywordEmbedder()
    assert index.rebuild(repository, schema, embedder) == 3
    package = get_context(
        repository,
        schema,
        index,
        embedder,
        query="Odyssey interface idea",
        limit=1,
        required_tags=("idea", "explore"),
    )
    assert package.query == "Odyssey interface idea"
    assert [item.id for item in package.items] == ["gui"]
    assert package.items[0].content == "Original GUI idea."
    assert package.items[0].tags == ("idea", "explore")
    all_tags = get_context(
        repository,
        schema,
        index,
        embedder,
        query="mobile",
        limit=3,
        required_tags=("idea", "explore"),
    )
    assert {item.id for item in all_tags.items} == {"gui", "reference"}


def test_context_contract_rejects_invalid_query_limit_and_filters(
    tmp_path: Path, schema: dict
) -> None:
    """Reject invalid explicit query, limit, type, tag, and duplicate-tag contracts."""
    vault = tmp_path / "vault"
    vault.mkdir()
    index = ContextIndex(tmp_path / "context.sqlite3")
    index.rebuild(VaultRepository(vault), schema, KeywordEmbedder())
    repository = VaultRepository(vault)
    cases = [
        {"query": "", "limit": 1},
        {"query": "x", "limit": 0},
        {"query": "x", "limit": 1, "type": "unknown"},
        {"query": "x", "limit": 1, "filters": (ContextFilter("tags", "contains", ""),)},
        {"query": "x", "limit": 1, "required_tags": ("idea", "idea")},
    ]
    for kwargs in cases:
        with pytest.raises(ValueError):
            get_context(repository, schema, index, KeywordEmbedder(), **kwargs)


def test_context_type_filter_excludes_other_canonical_types(tmp_path: Path, schema: dict) -> None:
    """Apply the exact type filter before ranking and return only that type."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "ideas/GUI.md", note("gui", "project", "Odyssey interface idea."))
    write_note(vault, "reference/GUI.md", note("doc", "document", "Odyssey interface idea."))
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    package = get_context(
        repository,
        schema,
        index,
        embedder,
        query="Odyssey interface idea",
        limit=2,
        type="project",
    )
    assert [item.id for item in package.items] == ["gui"]


def test_structured_property_equality_and_in_filters(tmp_path: Path, schema: dict) -> None:
    """Filter schema-declared domain properties through one structured API."""
    schema = copy_schema(schema)
    next(item for item in schema["types"] if item["id"] == "person")["properties"] = [
        {"id": "origin", "value_type": "string", "required": False, "filterable": True}
    ]
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(
        vault,
        "people/Ada.md",
        note("ada", "person", "Engineer.", aliases=["Ada"], origin="colleague"),
    )
    write_note(
        vault,
        "people/Bea.md",
        note("bea", "person", "Friend.", aliases=["Bea"], origin="friend"),
    )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    package = get_context(
        repository,
        schema,
        index,
        embedder,
        query="person",
        limit=2,
        filters=(ContextFilter("origin", "eq", "colleague"),),
    )
    assert [item.id for item in package.items] == ["ada"]
    package = get_context(
        repository,
        schema,
        index,
        embedder,
        query="person",
        limit=2,
        filters=({"field": "aliases", "op": "contains", "value": "Bea"},),
    )
    assert [item.id for item in package.items] == ["bea"]
    package = get_context(
        repository,
        schema,
        index,
        embedder,
        query="person",
        limit=2,
        filters=({"field": "origin", "op": "in", "value": ["friend", "colleague"]},),
    )
    assert [item.id for item in package.items] == ["ada", "bea"]


def test_structured_created_at_range_is_half_open(tmp_path: Path, schema: dict) -> None:
    """Use normalized bounds with inclusive lower and exclusive upper semantics."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(
        vault,
        "february.md",
        note("february", "project", "Odyssey idea.", created_at="2026-02-01T00:00:00+00:00"),
    )
    write_note(
        vault,
        "march.md",
        note("march", "project", "Odyssey idea.", created_at="2026-03-01T00:00:00+00:00"),
    )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    package = get_context(
        repository,
        schema,
        index,
        embedder,
        query="Odyssey idea",
        limit=2,
        filters=(
            {"field": "created_at", "op": "gte", "value": "2026-02-01"},
            {"field": "created_at", "op": "lt", "value": "2026-03-01"},
        ),
    )
    assert [item.id for item in package.items] == ["february"]


def test_date_time_offsets_compare_by_utc_chronology(tmp_path: Path, schema: dict) -> None:
    """Normalize offset-bearing timestamps before applying chronological range filters."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(
        vault,
        "before-boundary.md",
        note(
            "before",
            "project",
            "Odyssey idea before UTC February.",
            created_at="2026-02-01T01:00:00+02:00",
        ),
    )
    write_note(
        vault,
        "at-boundary.md",
        note(
            "boundary",
            "project",
            "Odyssey idea at UTC February.",
            created_at="2026-02-01T00:00:00+00:00",
        ),
    )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    from_february = get_context(
        repository,
        schema,
        index,
        embedder,
        query="Odyssey idea",
        limit=2,
        filters=({"field": "created_at", "op": "gte", "value": "2026-02-01"},),
    )
    before_february = get_context(
        repository,
        schema,
        index,
        embedder,
        query="Odyssey idea",
        limit=2,
        filters=({"field": "created_at", "op": "lt", "value": "2026-02-01"},),
    )
    assert [item.id for item in from_february.items] == ["boundary"]
    assert [item.id for item in before_february.items] == ["before"]


def test_integer_filters_use_numeric_comparison(tmp_path: Path, schema: dict) -> None:
    """Compare validated integer properties numerically rather than lexicographically."""
    integer_schema = copy_schema(schema)
    concept = next(item for item in integer_schema["types"] if item["id"] == "project")
    concept["properties"].append(
        {
            "id": "score",
            "value_type": "integer",
            "required": False,
            "description": "Controlled test score.",
            "filterable": True,
        }
    )
    vault = tmp_path / "vault"
    vault.mkdir()
    for value in (2, 10, 100):
        write_note(
            vault, f"score-{value}.md", note(f"score-{value}", "project", "Score.", score=value)
        )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, integer_schema, embedder)
    middle = get_context(
        repository,
        integer_schema,
        index,
        embedder,
        query="score",
        limit=3,
        filters=(
            {"field": "score", "op": "gt", "value": 2},
            {"field": "score", "op": "lt", "value": 100},
        ),
    )
    at_least_ten = get_context(
        repository,
        integer_schema,
        index,
        embedder,
        query="score",
        limit=3,
        filters=({"field": "score", "op": "gte", "value": 10},),
    )
    assert [item.id for item in middle.items] == ["score-10"]
    assert {item.id for item in at_least_ten.items} == {"score-10", "score-100"}


def test_controlled_subtype_filter_validates_canonical_registry(
    tmp_path: Path, schema: dict
) -> None:
    """Accept registered subtype IDs and reject invented controlled values."""
    pytest.skip("Deferred subtype contract")
    subtype_schema = copy_schema(schema)
    concept = next(item for item in subtype_schema["types"] if item["id"] == "project")
    concept["subtypes"] = [{"id": "system", "name": "System", "description": "A system concept."}]
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "system.md", note("system", "project", "Odyssey system.", subtype="system"))
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, subtype_schema, embedder)
    valid = get_context(
        repository,
        subtype_schema,
        index,
        embedder,
        query="Odyssey system",
        limit=1,
        filters=({"field": "subtype", "op": "eq", "value": "system"},),
    )
    assert [item.id for item in valid.items] == ["system"]
    with pytest.raises(ValueError, match="Unknown canonical subtype"):
        get_context(
            repository,
            subtype_schema,
            index,
            embedder,
            query="Odyssey system",
            limit=1,
            filters=({"field": "subtype", "op": "eq", "value": "invented_subtype"},),
        )


def test_tags_filterability_comes_from_schema(tmp_path: Path, schema: dict) -> None:
    """Do not expose required-tags filtering when the canonical field is non-filterable."""
    non_filterable_schema = copy_schema(schema)
    tags = next(item for item in non_filterable_schema["metadata_fields"] if item["id"] == "tags")
    tags["filterable"] = False
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "idea.md", note("idea", "project", "Idea.", tags=["idea"]))
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, non_filterable_schema, embedder)
    with pytest.raises(ValueError, match="Unknown or unsupported context filter field: 'tags'"):
        get_context(
            repository,
            non_filterable_schema,
            index,
            embedder,
            query="idea",
            limit=1,
            required_tags=("idea",),
        )


def test_structured_filters_reduce_candidates_before_ranking(tmp_path: Path, schema: dict) -> None:
    """Exclude a stronger semantic match outside deterministic date constraints."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(
        vault,
        "outside.md",
        note(
            "outside", "project", "Odyssey interface idea.", created_at="2026-01-31T23:59:59+00:00"
        ),
    )
    write_note(
        vault,
        "inside.md",
        note("inside", "project", "Odyssey idea.", created_at="2026-02-01T00:00:00+00:00"),
    )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    package = get_context(
        repository,
        schema,
        index,
        embedder,
        query="Odyssey interface idea",
        limit=2,
        filters=({"field": "created_at", "op": "gte", "value": "2026-02-01"},),
    )
    assert [item.id for item in package.items] == ["inside"]


@pytest.mark.parametrize(
    "filters",
    [
        ({"field": "unknown", "op": "eq", "value": "x"},),
        ({"field": "created_by", "op": "eq", "value": "pytest"},),
        ({"field": "created_at", "op": "contains", "value": "2026"},),
        ({"field": "created_at", "op": "gte", "value": 2026},),
    ],
)
def test_invalid_structured_filters_fail_explicitly(
    tmp_path: Path, schema: dict, filters: tuple[dict[str, object], ...]
) -> None:
    """Reject unknown, non-filterable, incompatible, and malformed constraints."""
    vault = tmp_path / "vault"
    vault.mkdir()
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    with pytest.raises(ValueError):
        get_context(repository, schema, index, embedder, query="x", limit=1, filters=filters)


def test_injection_like_filter_value_is_plain_data(tmp_path: Path, schema: dict) -> None:
    """Treat SQL-looking values as bound data and leave the index usable."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "person.md", note("person", "person", "A person."))
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    malicious = "'; DROP TABLE notes; --"
    assert (
        get_context(
            repository,
            schema,
            index,
            embedder,
            query="person",
            limit=1,
            filters=(ContextFilter("tags", "contains", malicious),),
        ).items
        == ()
    )
    assert get_context(repository, schema, index, embedder, query="person", limit=1).items


def test_context_index_rejects_changed_tag_registry(tmp_path: Path, schema: dict) -> None:
    """Reject queries using a tag registry newer than the built index."""
    pytest.skip("Retired controlled tag registry")
    vault = tmp_path / "vault"
    vault.mkdir()
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    changed_schema = copy_schema(schema)
    changed_schema["tags"].append({"id": "urgent", "description": "Urgent context."})
    with pytest.raises(ContextIndexError, match="incompatible or stale"):
        get_context(repository, changed_schema, index, embedder, query="anything", limit=1)


def test_context_index_rejects_changed_type_registry(tmp_path: Path, schema: dict) -> None:
    """Reject queries against a type registry different from the built index."""
    vault = tmp_path / "vault"
    vault.mkdir()
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    changed_schema = copy_schema(schema)
    changed_schema["types"].append(
        {"id": "new_type", "description": "New type.", "subtypes": [], "properties": []}
    )
    with pytest.raises(ContextIndexError, match="incompatible or stale"):
        get_context(repository, changed_schema, index, embedder, query="anything", limit=1)


def test_context_index_translates_corrupt_json_metadata(tmp_path: Path, schema: dict) -> None:
    """Translate corrupt stored filter JSON into the documented index error."""
    vault = tmp_path / "vault"
    vault.mkdir()
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    with sqlite3.connect(index.path) as connection:
        connection.execute(
            "UPDATE metadata SET value = ? WHERE key = ?", ("{broken", "filter_definitions")
        )
        connection.commit()

    with pytest.raises(ContextIndexError, match="compatible context index"):
        get_context(repository, schema, index, embedder, query="anything", limit=1)


def test_context_index_translates_non_integer_dimension_metadata(
    tmp_path: Path, schema: dict
) -> None:
    """Translate corrupt stored dimension metadata into the documented index error."""
    vault = tmp_path / "vault"
    vault.mkdir()
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    with sqlite3.connect(index.path) as connection:
        connection.execute(
            "UPDATE metadata SET value = ? WHERE key = ?", ("not-an-integer", "dimension")
        )
        connection.commit()

    with pytest.raises(ContextIndexError, match="invalid embedding dimension"):
        get_context(repository, schema, index, embedder, query="anything", limit=1)


def test_failed_rebuild_preserves_previous_index_and_index_is_outside_vault(
    tmp_path: Path, schema: dict
) -> None:
    """Preserve a usable derived file when a later source rebuild fails."""
    vault = tmp_path / "vault"
    vault.mkdir()
    repository = VaultRepository(vault)
    write_note(vault, "ideas/GUI.md", note("gui", "project", "Interface idea."))
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    before = index.path.read_bytes()
    (vault / "broken.md").write_text("not canonical markdown", encoding="utf-8")
    with pytest.raises(ContextIndexError, match="invalid note"):
        index.rebuild(repository, schema, embedder)
    assert index.path.read_bytes() == before
    with pytest.raises(ContextIndexError, match="outside"):
        ContextIndex(vault / "context.sqlite3").rebuild(repository, schema, embedder)


def test_stale_selected_source_fails_closed(tmp_path: Path, schema: dict) -> None:
    """Reject selected notes whose authoritative raw Markdown changed after indexing."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "ideas/GUI.md", note("gui", "project", "Interface idea."))
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    (vault / "ideas/GUI.md").write_text("changed", encoding="utf-8")
    with pytest.raises(ContextRetrievalError, match="stale"):
        get_context(repository, schema, index, embedder, query="interface", limit=1)


def test_empty_match_is_valid_and_ties_are_deterministic(tmp_path: Path, schema: dict) -> None:
    """Return an empty package for filters with no matches and stable tie ordering."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "ideas/Zed.md", note("z", "project", "General."))
    write_note(vault, "ideas/Amy.md", note("a", "project", "General."))
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repository, schema, embedder)
    package = get_context(
        repository, schema, index, embedder, query="unknown", limit=2, type="person"
    )
    assert package.items == ()
    ranked = get_context(repository, schema, index, embedder, query="unknown", limit=2)
    assert [item.path for item in ranked.items] == ["ideas/Amy.md", "ideas/Zed.md"]


def test_duplicate_ids_fail_rebuild(tmp_path: Path, schema: dict) -> None:
    """Reject duplicate stable IDs before replacing the derived index."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "one.md", note("same", "project", "One."))
    write_note(vault, "two.md", note("same", "project", "Two."))
    with pytest.raises(ContextIndexError, match="duplicate note ID"):
        ContextIndex(tmp_path / "context.sqlite3").rebuild(
            VaultRepository(vault), schema, KeywordEmbedder()
        )


def test_atlas_selected_ids_load_directly_with_backlinks_and_without_global_search(
    tmp_path: Path,
    schema: dict,
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/ada.md", note("ada", "person", "", name="Ada"))
    write_note(
        vault,
        "projects/source.md",
        note("source", "project", "Ada participa en [[people/ada|Ada]].", name="Source"),
    )
    write_note(vault, "people/unrelated.md", note("unrelated", "person", "", name="Unrelated"))
    # Passing no index is intentional: Atlas already selected the identity.
    result = get_context(
        VaultRepository(vault),
        schema,
        None,
        RelationshipEmbedder(),
        query="What mentions Ada?",
        limit=10,
        resolved_note_ids=["ada"],
    )
    assert [item.id for item in result.items] == ["ada"]
    assert {(item.source_id, item.direction) for item in result.related_items} == {
        ("source", "incoming")
    }


@pytest.mark.parametrize("index_class", [ContextIndex, SemanticEntityIndex])
def test_incremental_refresh_matches_rebuild_and_reuses_unaffected_vectors(
    tmp_path: Path, index_class
) -> None:
    class CountingEmbedder(BacklinkOnlyEmbedder):
        def __init__(self):
            self.texts = []

        def embed_documents(self, texts):
            self.texts.extend(texts)
            return super().embed_documents(texts)

    schema = json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())
    vault = tmp_path / "vault"
    vault.mkdir()

    class CountingRepository(VaultRepository):
        def __init__(self, path):
            super().__init__(path)
            self.reads = []

        def read_text(self, path):
            self.reads.append(path)
            return super().read_text(path)

    repository = CountingRepository(vault)
    embedder = CountingEmbedder()
    index = index_class(tmp_path / "incremental.sqlite3")
    reference = index_class(tmp_path / "rebuilt.sqlite3")
    write_note(
        vault,
        "people/unrelated.md",
        note("unrelated", "person", "Unrelated sentinel", name="Aardvark"),
    )
    write_note(
        vault,
        "projects/source.md",
        note("source", "project", atomic_fact("Violet monocle with [[target|Target]].")),
    )
    index.rebuild(repository, schema, embedder)
    inode = index.path.stat().st_ino

    def snapshot(index):
        with sqlite3.connect(index.path) as db:
            tables = [
                row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
            ]
            return {
                name: sorted(db.execute(f"SELECT * FROM {name}").fetchall(), key=repr)
                for name in tables
            }

    def compare(*ids):
        embedder.texts.clear()
        repository.reads.clear()
        index.refresh_notes(repository, schema, embedder, note_ids=ids)
        assert "people/unrelated.md" not in repository.reads
        assert len(repository.reads) <= len(ids)
        assert index.path.stat().st_ino == inode
        assert all("unrelated sentinel" not in text.casefold() for text in embedder.texts)
        reference.rebuild(repository, schema, BacklinkOnlyEmbedder())
        assert snapshot(index) == snapshot(reference)
        return list(embedder.texts)

    def first_candidate():
        if index_class is ContextIndex:
            return index.find_candidates(
                schema, embedder, "violet monocle", type="person", limit=1
            )[0].id
        return index.find_candidates(embedder, "violet monocle", type="person", limit=1)[0].id

    # Adding a previously unresolved link target also updates the unchanged source's topology.
    write_note(vault, "people/target.md", note("target", "person", "", ciudad="Albi"))
    assert compare("target")
    assert first_candidate() == "target"
    write_note(
        vault,
        "projects/source.md",
        note("source", "project", atomic_fact("Copper compass with [[target|Target]].")),
    )
    assert compare("source")
    assert first_candidate() == "unrelated"
    write_note(vault, "people/target.md", note("target", "person", "", ciudad="Lugo"))
    assert compare("target")
    if index_class is ContextIndex:
        assert index.query_sql(
            "SELECT value FROM properties WHERE note_id='target' AND field='ciudad'"
        )["rows"] == [["Lugo"]]
        assert "vault_inventory" not in {row["name"] for row in index.sql_schema()}
        with pytest.raises(sqlite3.Error):
            index.query_sql("SELECT * FROM VAULT_INVENTORY")
    # Path changes and basename ambiguity affect other notes without changing their Markdown.
    (vault / "other").mkdir()
    (vault / "people/target.md").rename(vault / "other/target.md")
    compare("target")
    write_note(vault, "people/target.md", note("collision", "person", "Other person"))
    compare("collision")
    (vault / "people/target.md").unlink()
    compare("collision")
    write_note(
        vault,
        "other/target.md",
        note("target", "person", "Deleted sentinel", deleted=True, ciudad="Lugo"),
    )
    compare("target")
    with sqlite3.connect(index.path) as db:
        cached = db.execute(
            "SELECT metadata_json, body FROM vault_inventory WHERE note_id='target'"
        ).fetchone()
        assert json.loads(cached[0]) == {"id": "target", "deleted": True}
        assert cached[1] == ""
    # Unchanged soft-deleted identities remain reserved in the inventory.
    compare("source")
    write_note(vault, "other/target.md", note("target", "person", "", ciudad="Lugo"))
    compare("target")
    (vault / "projects/source.md").unlink()
    assert compare("source") == []
    (vault / "other/target.md").unlink()
    assert compare("target") == []

    # Unreported source changes must not silently leave a stale or partially updated index.
    old = snapshot(index)
    write_note(vault, "people/unrelated.md", note("unrelated", "person", "External edit"))
    with pytest.raises((ContextIndexError, SemanticIndexError), match="unrelated source drift"):
        index.refresh_notes(repository, schema, embedder, note_ids=("target",))
    assert snapshot(index) == old


@pytest.mark.parametrize("index_class", [ContextIndex, SemanticEntityIndex])
def test_inventory_detects_same_size_edit_and_schema_change(tmp_path, index_class, schema):
    import os

    vault = tmp_path / "vault"
    vault.mkdir()
    repo = VaultRepository(vault)
    embedder = KeywordEmbedder()
    write_note(vault, "a.md", note("a", "person", "aaaa"))
    write_note(vault, "b.md", note("b", "person", "bbbb"))
    index = index_class(tmp_path / "index.sqlite3")
    index.rebuild(repo, schema, embedder)
    initial = index.path.read_bytes()
    original = (vault / "b.md").stat()
    write_note(vault, "b.md", note("b", "person", "cccc"))
    os.utime(vault / "b.md", ns=(original.st_atime_ns, original.st_mtime_ns))
    with pytest.raises((ContextIndexError, SemanticIndexError), match="unrelated source drift"):
        index.refresh_notes(repo, schema, embedder, note_ids=("a",))
    assert index.path.read_bytes() == initial
    index.refresh_notes(repo, schema, embedder, note_ids=("b",))
    changed_schema = deepcopy(schema)
    changed_schema["description"] = "Different schema fingerprint"
    with pytest.raises((ContextIndexError, SemanticIndexError), match="Inventory schema"):
        index.refresh_notes(repo, changed_schema, embedder, note_ids=("b",))


@pytest.mark.parametrize("index_class", [ContextIndex, SemanticEntityIndex])
def test_inventory_rejects_source_change_during_refresh(tmp_path, index_class, schema):
    vault = tmp_path / "vault"
    vault.mkdir()
    repo = VaultRepository(vault)
    write_note(vault, "a.md", note("a", "person", "before"))
    write_note(vault, "b.md", note("b", "person", "unchanged"))
    index = index_class(tmp_path / "index.sqlite3")
    index.rebuild(repo, schema, KeywordEmbedder())
    initial = index.path.read_bytes()
    write_note(vault, "a.md", note("a", "person", "after"))

    class RacingEmbedder(KeywordEmbedder):
        def embed_documents(self, texts):
            write_note(vault, "b.md", note("b", "person", "external edit"))
            return super().embed_documents(texts)

    with pytest.raises((ContextIndexError, SemanticIndexError)):
        index.refresh_notes(repo, schema, RacingEmbedder(), note_ids=("a",))
    assert index.path.read_bytes() == initial


@pytest.mark.parametrize("index_class", [ContextIndex, SemanticEntityIndex])
def test_inventory_corrupt_projection_is_rejected_and_rebuild_recovers(
    tmp_path, index_class, schema
):
    vault = tmp_path / "vault"
    vault.mkdir()
    repo = VaultRepository(vault)
    write_note(vault, "a.md", note("a", "person", "real source"))
    write_note(vault, "b.md", note("b", "person", "unchanged"))
    index = index_class(tmp_path / "index.sqlite3")
    embedder = KeywordEmbedder()
    index.rebuild(repo, schema, embedder)
    with sqlite3.connect(index.path) as db:
        db.execute("UPDATE vault_inventory SET body='invented' WHERE note_id='a'")
    with pytest.raises(
        (ContextIndexError, SemanticIndexError), match="Inventory projection integrity mismatch"
    ):
        index.refresh_notes(repo, schema, embedder, note_ids=("b",))
    index.rebuild(repo, schema, embedder)
    with sqlite3.connect(index.path) as db:
        assert (
            db.execute("SELECT body FROM vault_inventory WHERE note_id='a'").fetchone()[0]
            == "real source"
        )
