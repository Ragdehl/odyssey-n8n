"""Deterministic UI-2 Core Notes query contract coverage."""

from __future__ import annotations

import json
import os
import sqlite3
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from odyssey_core.context import ContextFilter, ContextIndex, _normalize_filters
from odyssey_core.note_queries import NotesQueryError, NotesQueryService, StaleCursorError
from odyssey_core.notes import Note, parse_note, serialize_note
from odyssey_core.persistence import soft_delete_entity, update_entity
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]


class Embedder:
    """Provide a no-network deterministic embedding seam for Notes fixtures."""

    model_name = "tests/notes"
    model_version = "1"

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Return fixed normalized-compatible fixture vectors."""
        return [[float("airbus" in text.casefold()), 1.0] for text in texts]

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        """Return fixed query vectors without any provider call."""
        return self.embed_documents(texts)


@pytest.fixture
def schema() -> dict:
    """Load the canonical schema used by the real Core validators."""
    return json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def write(
    vault: Path,
    path: str,
    note_id: str,
    name: str,
    body: str,
    *,
    updated: str,
    created: str = "2026-01-01T00:00:00Z",
    aliases: list[str] | None = None,
    tags: list[str] | None = None,
    note_type: str = "project",
    properties: dict[str, object] | None = None,
) -> None:
    """Write a schema-valid disposable canonical note fixture."""
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        serialize_note(
            Note(
                {
                    "id": note_id,
                    "name": name,
                    "type": note_type,
                    "created_at": created,
                    "updated_at": updated,
                    "created_by": {"human": None, "app": "test"},
                    "updated_by": {"human": None, "app": "test"},
                    "revision": 1,
                    "schema_version": 3,
                    "aliases": aliases or [],
                    "tags": tags or [],
                    **(properties or {}),
                },
                body,
            )
        ),
        encoding="utf-8",
    )


def service(tmp_path: Path, schema: dict) -> NotesQueryService:
    """Build one fully disposable authoritative vault and rebuilt Notes index."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write(
        vault,
        "people/ada.md",
        "ada",
        "Ada",
        "Works with [[projects/odyssey|Odyssey]].",
        updated="2026-09-18T00:00:00Z",
        aliases=["Ada Lovelace"],
        tags=["people"],
        note_type="person",
    )
    write(
        vault,
        "projects/odyssey.md",
        "odyssey",
        "Odyssey",
        "Built for [[Ada]].",
        updated="2026-09-10T00:00:00Z",
        tags=["project"],
    )
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(VaultRepository(vault), schema, Embedder())
    return NotesQueryService(VaultRepository(vault), schema, index)


def test_capabilities_and_local_search_are_schema_grounded_and_zero_provider(
    tmp_path: Path, schema: dict
) -> None:
    """Expose shared capability operators and lexical title/alias ranking without providers."""
    notes = service(tmp_path, schema)
    capabilities = notes.capabilities()
    assert {item["id"] for item in capabilities.types} >= {"project", "person"}
    assert next(item for item in capabilities.fields if item["id"] == "tags")["operators"] == (
        "contains",
    )
    assert next(item for item in capabilities.fields if item["id"] == "created_at")["format"] == (
        "date-time"
    )
    person = next(item for item in capabilities.types if item["id"] == "person")
    canonical = next(item for item in schema["types"] if item["id"] == "person")
    assert person["description"] == canonical["description"]
    assert "semantic_definition" not in person
    assert person["presentation"] == canonical["presentation"]
    assert [field["id"] for field in person["properties"]] == [
        field["id"] for field in canonical["properties"]
    ]
    assert [field["description"] for field in person["properties"]] == [
        field["description"] for field in canonical["properties"]
    ]
    project = next(item for item in capabilities.types if item["id"] == "project")
    status = next(field for field in project["properties"] if field["id"] == "status")
    assert status["constraints"] == {
        "enum": ["planned", "in_progress", "on_hold", "completed", "cancelled"]
    }
    page = notes.query(mode="local", query="Ada Lovelace")
    assert [item.id for item in page.items] == ["ada"]


def test_synthetic_reference_reproduction_local_misses_contextual_mention_but_embeddings_find_candidate(
    tmp_path: Path, schema: dict
) -> None:
    """Reproduce the picker's lexical-only limitation while grounding semantic retrieval in an injected vector seam."""

    class ContextFixtureEmbedder:
        model_name = "tests/reference-context"
        model_version = "1"

        def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
            return [
                [1.0, 0.0] if "worked together on the proof" in text else [0.0, 1.0]
                for text in texts
            ]

        def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
            return [[1.0, 0.0] if "colleague in the fact" in text else [0.0, 1.0] for text in texts]

    vault = tmp_path / "vault"
    vault.mkdir()
    write(
        vault,
        "people/ada.md",
        "ada",
        "Ada Lovelace",
        "We worked together on the proof.",
        updated="2026-09-18T00:00:00Z",
        note_type="person",
    )
    write(
        vault,
        "people/other.md",
        "other",
        "Other person",
        "Lives nearby.",
        updated="2026-09-18T00:00:00Z",
        note_type="person",
    )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    embedder = ContextFixtureEmbedder()
    index.rebuild(repository, schema, embedder)
    notes = NotesQueryService(repository, schema, index)

    assert notes.query(mode="local", query="the colleague in the fact").items == ()
    assert [
        item.id
        for item in notes.query(
            mode="intelligent", query="the colleague in the fact", embedder=embedder
        ).items
    ][0] == "ada"
    assert [item.id for item in notes.query(mode="local", query="Ada Lovelace").items] == ["ada"]


def test_enum_property_persists_reloads_filters_and_reaches_editor(
    tmp_path: Path, schema: dict
) -> None:
    """Exercise the shared enum contract across Markdown reload, Hades, and Notes UI data."""
    schema["types"][0]["properties"].append(
        {
            "id": "experiment_category",
            "value_type": "string",
            "required": False,
            "description": "Canonical category.",
            "constraints": {"enum": ["research", "personal"]},
            "filterable": True,
        }
    )
    notes = service(tmp_path, schema)
    write(
        tmp_path / "vault",
        "projects/research.md",
        "research",
        "Research",
        "Synthetic note.",
        updated="2026-09-20T00:00:00Z",
        properties={"experiment_category": "research"},
    )
    repository = VaultRepository(tmp_path / "vault")
    notes.context_index.rebuild(repository, schema, Embedder())
    reloaded = NotesQueryService(repository, schema, notes.context_index)

    capabilities = {item["id"]: item for item in reloaded.capabilities().fields}
    assert capabilities["experiment_category"]["enum"] == ["research", "personal"]
    assert [
        item.id
        for item in reloaded.query(
            mode="feed", filters=[ContextFilter("experiment_category", "eq", "research")]
        ).items
    ] == ["research"]
    assert next(
        item
        for item in reloaded.detail("research").editable_properties
        if item["id"] == "experiment_category"
    )["enum"] == ["research", "personal"]


def test_note_relation_filters_and_per_type_enum_domains_are_schema_grounded(
    tmp_path: Path, schema: dict
) -> None:
    project = next(row for row in schema["types"] if row["id"] == "project")
    task = next(row for row in schema["types"] if row["id"] == "task")
    project_status = next(prop for prop in project["properties"] if prop["id"] == "status")
    task_status = next(prop for prop in task["properties"] if prop["id"] == "status")
    assert project_status["constraints"]["enum"] != task_status["constraints"]["enum"]
    notes = service(tmp_path, schema)
    write(
        tmp_path / "vault",
        "tasks/source.md",
        "source",
        "Source",
        "",
        updated="2026-09-20T00:00:00Z",
        note_type="task",
        properties={
            "status": "pending",
            "parent_task": "task-a",
            "depends_on": ["task-a", "task-b"],
        },
    )
    write(
        tmp_path / "vault",
        "tasks/a.md",
        "task-a",
        "Task A",
        "",
        updated="2026-09-20T00:00:00Z",
        note_type="task",
        properties={"status": "in_progress"},
    )
    write(
        tmp_path / "vault",
        "tasks/b.md",
        "task-b",
        "Task B",
        "",
        updated="2026-09-20T00:00:00Z",
        note_type="task",
        properties={"status": "completed"},
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    reloaded = NotesQueryService(notes.repository, schema, notes.context_index)

    capabilities = {item["id"]: item for item in reloaded.capabilities().fields}
    assert capabilities["status"]["enum_by_type"] == {
        "project": project_status["constraints"]["enum"],
        "task": task_status["constraints"]["enum"],
    }
    # Candidates are no longer embedded in capabilities: the browser pages them on demand
    # through the ordinary query filtered by the declared target types.
    assert "reference_options" not in capabilities["parent_task"]
    editable = {item["id"]: item for item in reloaded.detail("source").editable_properties}
    assert [item["id"] for item in editable["parent_task"]["reference_options"]] == ["task-a"]
    assert [item["id"] for item in editable["depends_on"]["reference_options"]] == [
        "task-a",
        "task-b",
    ]
    assert editable["project"]["reference_options"] == []
    assert capabilities["parent_task"]["target_types"] == ["task"]
    assert {
        item.id
        for item in reloaded.query(
            mode="feed", filters=[ContextFilter("type", "in", ["task"])], page_size=40
        ).items
    } == {"source", "task-a", "task-b"}
    assert [
        item.id
        for item in reloaded.query(
            mode="feed",
            filters=[
                ContextFilter("type", "eq", "task"),
                ContextFilter("parent_task", "eq", "task-a"),
            ],
        ).items
    ] == ["source"]
    assert [
        item.id
        for item in reloaded.query(
            mode="feed",
            filters=[
                ContextFilter("type", "eq", "task"),
                ContextFilter("depends_on", "contains", "task-b"),
            ],
        ).items
    ] == ["source"]
    with pytest.raises(ValueError, match="enum"):
        _normalize_filters(
            schema,
            [ContextFilter("type", "eq", "task"), ContextFilter("status", "eq", "planned")],
            None,
            (),
        )


def test_note_property_index_filters_and_backlinks_keep_relation_provenance(
    tmp_path: Path, schema: dict
) -> None:
    schema["types"][0]["properties"].append(
        {
            "id": "related",
            "value_type": "array[note]",
            "required": False,
            "description": "Related project notes",
            "constraints": {"target_types": ["project"], "unique_items": True},
            "filterable": True,
        }
    )
    notes = service(tmp_path, schema)
    write(
        tmp_path / "vault",
        "projects/source.md",
        "source",
        "Source",
        "See [[projects/odyssey|Odyssey]].",
        updated="2026-09-20T00:00:00Z",
        properties={"related": ["odyssey"]},
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    refreshed = NotesQueryService(notes.repository, schema, notes.context_index)

    assert [
        item.id
        for item in refreshed.query(
            mode="feed", filters=[ContextFilter("related", "contains", "odyssey")]
        ).items
    ] == ["source"]
    backlink = next(
        item for item in refreshed.backlinks("odyssey").items if item.source.id == "source"
    )
    assert backlink.snippets and backlink.property_links == ("related",)
    options = next(
        item for item in refreshed.detail("source").editable_properties if item["id"] == "related"
    )["reference_options"]
    assert next(item for item in options if item["id"] == "odyssey")["name"] == "Odyssey"
    target_raw = notes.repository.read_text("projects/odyssey.md")
    target_note = parse_note(target_raw)
    update_entity(
        notes.repository,
        schema,
        path="projects/odyssey.md",
        expected_id="odyssey",
        expected_revision=target_note.metadata["revision"],
        set_metadata={"name": "Odyssey Renamed"},
        actor="test",
        now="2026-09-21T00:00:00Z",
    )
    refreshed.context_index.refresh_notes(
        notes.repository, schema, Embedder(), note_ids=("odyssey",)
    )
    renamed = NotesQueryService(notes.repository, schema, refreshed.context_index)
    options = next(
        item for item in renamed.detail("source").editable_properties if item["id"] == "related"
    )["reference_options"]
    assert next(item for item in options if item["id"] == "odyssey")["name"] == "Odyssey Renamed"
    soft_delete_entity(
        notes.repository,
        schema,
        path="projects/odyssey.md",
        expected_id="odyssey",
        expected_revision=2,
        actor="test",
        now="2026-09-22T00:00:00Z",
    )
    renamed.context_index.refresh_notes(notes.repository, schema, Embedder(), note_ids=("odyssey",))
    unavailable = NotesQueryService(notes.repository, schema, renamed.context_index)
    options = next(
        item for item in unavailable.detail("source").editable_properties if item["id"] == "related"
    )["reference_options"]
    assert next(item for item in options if item["id"] == "odyssey")["unavailable"] is True
    deleted_raw = notes.repository.read_text("projects/odyssey.md")
    # The disposable fixture restores its original bytes; product exposes no restore mutation.
    notes.repository.replace_text_if_unchanged("projects/odyssey.md", deleted_raw, target_raw)
    unavailable.context_index.refresh_notes(
        notes.repository, schema, Embedder(), note_ids=("odyssey",)
    )
    restored = NotesQueryService(notes.repository, schema, unavailable.context_index)
    options = next(
        item for item in restored.detail("source").editable_properties if item["id"] == "related"
    )["reference_options"]
    assert next(item for item in options if item["id"] == "odyssey")["name"] == "Odyssey"
    with sqlite3.connect(notes.context_index.path) as connection:
        connection.execute("DELETE FROM properties WHERE note_id = 'source'")
        connection.execute("DELETE FROM note_links WHERE source_id = 'source'")
    grounded_backlink = next(
        item for item in restored.backlinks("odyssey").items if item.source.id == "source"
    )
    assert grounded_backlink.snippets and grounded_backlink.property_links == ("related",)


def test_active_schema_status_filters_keep_type_scoped_enum_domains() -> None:
    active_schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    assert _normalize_filters(
        active_schema, [ContextFilter("status", "eq", "planned")], "project", ()
    )
    with pytest.raises(ValueError, match="enum"):
        _normalize_filters(active_schema, [ContextFilter("status", "eq", "planned")], "task", ())


def test_local_notes_search_uses_shared_incoming_fact_projection(
    tmp_path: Path, schema: dict
) -> None:
    """Make a target searchable by a source-owned fact without copying it to target Markdown."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write(
        vault,
        "people/target.md",
        "target",
        "Target",
        "",
        updated="2026-09-18T00:00:00Z",
        note_type="person",
    )
    write(
        vault,
        "projects/source.md",
        "source",
        "Source",
        "Uses a violet monocle with [[people/target|Target]].",
        updated="2026-09-18T00:00:00Z",
    )
    context_index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    repository = VaultRepository(vault)
    context_index.rebuild(repository, schema, Embedder())
    notes = NotesQueryService(repository, schema, context_index)

    page = notes.query(mode="local", query="violet monocle")
    assert "target" in {item.id for item in page.items}
    assert "violet monocle" not in repository.read_text("people/target.md")

    write(
        vault,
        "projects/source.md",
        "source",
        "Source",
        "Uses a copper compass with [[people/target|Target]].",
        updated="2026-09-19T00:00:00Z",
    )
    context_index.rebuild(repository, schema, Embedder())
    refreshed = notes.query(mode="local", query="violet monocle")
    assert "target" not in {item.id for item in refreshed.items}


def test_calendar_managed_type_is_hidden_from_default_notes_feed(
    tmp_path: Path, schema: dict
) -> None:
    """Keep Calendar Days canonical and searchable without mixing them into the default feed."""
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    write(
        vault,
        "calendar/days/2026-10-01.md",
        "calendar-day-2026-10-01",
        "2026-10-01",
        "- Vino el fontanero.",
        updated="2026-10-01T08:00:00Z",
        note_type="calendar_day",
        properties={"date": "2026-10-01"},
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())

    capabilities = notes.capabilities()
    assert "calendar_day" not in {item["id"] for item in capabilities.types}
    assert "date" not in {item["id"] for item in capabilities.fields}
    assert "calendar-day-2026-10-01" not in {item.id for item in notes.query(mode="feed").items}
    assert [item.id for item in notes.query(mode="local", query="2026-10-01").items] == [
        "calendar-day-2026-10-01"
    ]


def test_feed_ties_links_and_chronological_sorts_are_deterministic(
    tmp_path: Path, schema: dict
) -> None:
    """Use the fixed activity/link formula and stable canonical identity tie breaks."""
    notes = service(tmp_path, schema)
    feed = notes.query(mode="feed", as_of="2026-09-19T00:00:00Z")
    assert [item.id for item in feed.items] == ["ada", "odyssey"]
    assert [item.id for item in notes.query(mode="feed", sort="created_asc").items] == [
        "ada",
        "odyssey",
    ]
    assert [item.id for item in notes.query(mode="feed", sort="updated_desc").items] == [
        "ada",
        "odyssey",
    ]


def test_cursor_generation_and_fingerprint_fail_closed(tmp_path: Path, schema: dict) -> None:
    """Reject cursors reused for another query or after the derived generation changes."""
    notes = service(tmp_path, schema)
    first = notes.query(mode="feed", page_size=1, as_of="2026-09-19T00:00:00Z")
    assert first.next_cursor
    assert notes.query(mode="feed", page_size=1, cursor=first.next_cursor).items[0].id == "odyssey"
    with pytest.raises(StaleCursorError):
        notes.query(mode="local", query="Ada", cursor=first.next_cursor)


def test_property_backlinks_count_only_declared_note_reference_fields(
    tmp_path: Path, schema: dict
) -> None:
    schema["types"][0]["properties"].extend(
        [
            {
                "id": "related",
                "value_type": "array[note]",
                "required": False,
                "description": "Related project notes",
                "filterable": True,
            },
            {
                "id": "code",
                "value_type": "string",
                "required": False,
                "description": "Free text code",
                "filterable": True,
            },
        ]
    )
    notes = service(tmp_path, schema)
    write(
        tmp_path / "vault",
        "projects/by-property.md",
        "by-property",
        "By property",
        "No body link.",
        updated="2026-09-20T00:00:00Z",
        properties={"related": ["odyssey"]},
    )
    write(
        tmp_path / "vault",
        "projects/by-text.md",
        "by-text",
        "By text",
        "No body link either.",
        updated="2026-09-21T00:00:00Z",
        properties={"code": "odyssey"},
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    refreshed = NotesQueryService(notes.repository, schema, notes.context_index)

    items = {item.source.id: item for item in refreshed.backlinks("odyssey").items}
    assert items["by-property"].property_links == ("related",)
    assert items["by-property"].snippets == ()
    assert "by-text" not in items


def test_detail_links_backlinks_and_stale_projection_fail_closed(
    tmp_path: Path, schema: dict
) -> None:
    """Resolve only literal safe links and never read stale index rows as knowledge."""
    notes = service(tmp_path, schema)
    detail = notes.detail("ada")
    assert [(item.target_id, item.label) for item in detail.links] == [("odyssey", "Odyssey")]
    backlinks = notes.backlinks("ada")
    assert [item.source.id for item in backlinks.items] == ["odyssey"]
    vault_note = tmp_path / "vault" / "people" / "ada.md"
    vault_note.write_text(vault_note.read_text(encoding="utf-8") + "\nChanged", encoding="utf-8")
    with pytest.raises(NotesQueryError, match="stale"):
        notes.query()


def test_backlinks_page_through_three_sources_without_repeats(tmp_path: Path, schema: dict) -> None:
    """Generate valid cursors and return each exact current source once."""
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    write(vault, "people/target.md", "target", "Target", "", updated="2026-09-19T00:00:00Z")
    for index in range(3):
        write(
            vault,
            f"projects/source-{index}.md",
            f"source-{index}",
            f"Source {index}",
            "References [[people/target|Target]].",
            updated=f"2026-09-{20 + index:02d}T00:00:00Z",
        )
    notes.context_index.rebuild(notes.repository, schema, Embedder())

    observed: list[str] = []
    cursor = None
    while True:
        page = notes.backlinks("target", page_size=1, cursor=cursor)
        observed.extend(item.source.id for item in page.items)
        cursor = page.next_cursor
        if cursor is None:
            break

    assert observed == ["source-2", "source-1", "source-0"]


def test_empty_alias_implicit_participant_projects_canonical_backlink(
    tmp_path: Path, schema: dict
) -> None:
    """Resolve a structural no-span link for navigation and backlink retrieval."""
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    write(
        vault,
        "calendar/days/2026-09-19.md",
        "calendar-day-2026-09-19",
        "2026-09-19",
        "- Completed the repair.[[people/ada|]]\n<!-- odyssey:fact request=implicit-participant ordinal=0 -->",
        updated="2026-09-19T00:00:00Z",
        note_type="calendar_day",
        properties={"date": "2026-09-19"},
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())

    detail = notes.detail("calendar-day-2026-09-19")
    backlink = next(
        item for item in notes.backlinks("ada").items if item.source.id == "calendar-day-2026-09-19"
    )

    assert detail.body == "Completed the repair. Ada"
    assert [(item.target_id, item.label) for item in detail.links] == [("ada", "Ada")]
    assert backlink.occurrences == 1
    assert backlink.snippets[0].block.segments[-1].target_id == "ada"


def test_detail_projects_empty_and_markdown_bodies_without_exposing_storage_syntax(
    tmp_path: Path, schema: dict
) -> None:
    """Render current canonical bodies as safe blocks while keeping resolved IDs in Core."""
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    write(
        vault,
        "projects/visit.md",
        "visit",
        "Visit",
        "# Added 21-09-2026\n\n- Visité a [[people/ada|Ada]].\n<!-- odyssey:fact request=x ordinal=0 -->",
        updated="2026-09-19T00:00:00Z",
    )
    write(vault, "people/empty.md", "empty", "Empty", "", updated="2026-09-19T00:00:00Z")
    notes.context_index.rebuild(notes.repository, schema, Embedder())

    detail = notes.detail("visit")
    assert detail.body == "Added 21-09-2026 Visité a Ada."
    assert [block.kind for block in detail.body_blocks] == ["heading", "list_item"]
    link = detail.body_blocks[1].segments[1]
    assert (link.text, link.target_id, link.target_type) == ("Ada", "ada", "person")
    assert "[[" not in detail.body and "<!--" not in detail.body and "# " not in detail.body
    assert notes.detail("empty").body_blocks == ()

    backlink = next(item for item in notes.backlinks("ada").items if item.source.id == "visit")
    assert backlink.occurrences == 1
    assert (
        backlink.snippets[0].heading
        and "".join(segment.text for segment in backlink.snippets[0].heading) == "Added 21-09-2026"
    )
    context = backlink.snippets[0].block.segments
    assert "".join(segment.text for segment in context) == "Visité a Ada."
    assert context[1].target_id == "ada"


def test_detail_marks_only_a_root_heading_known_as_current_or_historical_note_title(
    tmp_path: Path, schema: dict
) -> None:
    """Hide a structural title after rename while preserving semantic headings and facts."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write(
        vault,
        "people/self.md",
        "self",
        "Usuario",
        "# Odyssey DEV Synthetic User\n\n## Familia\n\n- Vive en Lyon.",
        updated="2026-12-09T10:00:00Z",
        note_type="person",
    )
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    repository = VaultRepository(vault)
    index.rebuild(repository, schema, Embedder())
    notes = NotesQueryService(repository, schema, index)

    # Without metadata history, a mismatching H1 remains visible; it could be semantic content.
    unproven = notes.detail("self")
    assert unproven.body_blocks[0].structural_title is False
    assert unproven.body.startswith("Odyssey DEV Synthetic User")

    subprocess.run(["git", "init", "-q", str(vault)], check=True)
    subprocess.run(["git", "-C", str(vault), "config", "user.name", "Fixture"], check=True)
    subprocess.run(
        ["git", "-C", str(vault), "config", "user.email", "fixture@example.invalid"], check=True
    )
    write(
        vault,
        "people/self.md",
        "self",
        "Odyssey DEV Synthetic User",
        "# Odyssey DEV Synthetic User\n\n## Familia\n\n- Vive en Lyon.",
        updated="2026-12-08T10:00:00Z",
        note_type="person",
    )
    subprocess.run(["git", "-C", str(vault), "add", "people/self.md"], check=True)
    subprocess.run(
        ["git", "-C", str(vault), "commit", "-qm", "Initial synthetic title"], check=True
    )
    write(
        vault,
        "people/self.md",
        "self",
        "Usuario",
        "# Odyssey DEV Synthetic User\n\n## Familia\n\n- Vive en Lyon.",
        updated="2026-12-09T10:00:00Z",
        note_type="person",
    )
    index.rebuild(repository, schema, Embedder())

    detail = NotesQueryService(repository, schema, index).detail("self")
    assert detail.body_blocks[0].structural_title is True
    assert "Odyssey DEV Synthetic User" not in detail.body
    assert "Familia" in detail.body
    assert "Vive en Lyon." in detail.body


def test_detail_projects_historical_canonical_link_labels_to_current_identity_name(
    tmp_path: Path, schema: dict
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    source_body = "- [[people/axel|Axel Maxime Bonis]] vino conmigo; mi padre vive aquí y lo llamo [[people/axel|mi padre]]."
    write(
        vault,
        "people/axel.md",
        "axel-id",
        "Axel Maxime Bonis",
        "",
        updated="2026-12-10T00:00:00Z",
        note_type="person",
    )
    write(
        vault, "projects/source.md", "source", "Source", source_body, updated="2026-12-10T00:00:00Z"
    )
    subprocess.run(["git", "init", "-q", str(vault)], check=True)
    subprocess.run(["git", "-C", str(vault), "config", "user.name", "Fixture"], check=True)
    subprocess.run(
        ["git", "-C", str(vault), "config", "user.email", "fixture@example.invalid"], check=True
    )
    subprocess.run(["git", "-C", str(vault), "add", "."], check=True)
    subprocess.run(["git", "-C", str(vault), "commit", "-qm", "Initial identity"], check=True)
    write(
        vault,
        "people/axel.md",
        "axel-id",
        "Axel",
        "",
        updated="2026-12-11T00:00:00Z",
        note_type="person",
    )
    subprocess.run(["git", "-C", str(vault), "add", "people/axel.md"], check=True)
    subprocess.run(["git", "-C", str(vault), "commit", "-qm", "Rename identity"], check=True)
    write(
        vault,
        "people/axel.md",
        "axel-id",
        "Axel Bonis",
        "",
        updated="2026-12-12T00:00:00Z",
        note_type="person",
    )
    subprocess.run(["git", "-C", str(vault), "add", "people/axel.md"], check=True)
    subprocess.run(["git", "-C", str(vault), "commit", "-qm", "Rename identity again"], check=True)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    repository = VaultRepository(vault)
    index.rebuild(repository, schema, Embedder())
    detail = NotesQueryService(repository, schema, index).detail("source")
    segments = detail.body_blocks[0].segments
    linked = next(segment for segment in segments if segment.target_id == "axel-id")
    assert linked.text == "Axel Bonis"
    assert linked.source_text == "Axel Maxime Bonis"
    assert detail.body == "Axel Bonis vino conmigo; mi padre vive aquí y lo llamo mi padre."
    assert (vault / "people/axel.md").exists()
    from odyssey_runtime.composition import _notes_to_response

    serialized = _notes_to_response(detail)
    projected_link = next(
        segment
        for segment in serialized["body_blocks"][0]["segments"]
        if segment.get("target_id") == "axel-id"
    )
    assert projected_link == {
        "text": "Axel Bonis",
        "source_text": "Axel Maxime Bonis",
        "target_id": "axel-id",
        "target_type": "person",
    }


def test_detail_associates_only_rendered_atomic_facts_with_stable_locators(
    tmp_path: Path, schema: dict
) -> None:
    """Keep the direct-delete locator on its resolved visible list item only."""
    notes = service(tmp_path, schema)
    write(
        tmp_path / "vault",
        "journal/linked-fact.md",
        "linked-fact",
        "Linked fact",
        "# Added 21-09-2026\n\n"
        "- Con [[people/ada|Ada]] y [[projects/odyssey|Odyssey]].\n"
        "  <!-- odyssey:fact request=request-7 ordinal=2 -->\n\n"
        "- Contenido heredado visible.",
        updated="2026-09-21T00:00:00Z",
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())

    detail = notes.detail("linked-fact")
    atomic, legacy = detail.body_blocks[1:]

    assert atomic.kind == "list_item"
    assert atomic.deletable is True
    assert atomic.fact_locator == "request-7:2"
    assert [(segment.text, segment.target_id) for segment in atomic.segments] == [
        ("Con ", None),
        ("Ada", "ada"),
        (" y ", None),
        ("Odyssey", "odyssey"),
        (".", None),
    ]
    assert legacy.deletable is False
    assert legacy.fact_locator is None


def test_unresolved_or_unsafe_wikilinks_degrade_to_visible_plain_text(
    tmp_path: Path, schema: dict
) -> None:
    """Never let the browser resolve an ambiguous or unsafe canonical link target."""
    notes = service(tmp_path, schema)
    write(
        tmp_path / "vault",
        "concepts/plain.md",
        "plain",
        "Plain",
        "[[../unsafe|Visible]] y [[missing|Sin resolver]].",
        updated="2026-09-19T00:00:00Z",
    )

    detail = notes.detail("plain")
    segments = detail.body_blocks[0].segments
    assert "".join(item.text for item in segments) == "Visible y Sin resolver."
    assert all(item.target_id is None for item in segments)


def test_detail_and_backlinks_do_not_reassign_basename_after_soft_delete(
    tmp_path: Path, schema: dict
) -> None:
    """Keep a retired route reserved in both inline presentation and backlink projection."""
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    write(
        vault,
        "archive/ada.md",
        "archive-ada",
        "Archived Ada",
        "",
        updated="2026-09-19T00:00:00Z",
        note_type="person",
    )
    write(
        vault,
        "projects/source.md",
        "source",
        "Source",
        "[[ada|Ada]] [[archive/ada|Exact]] [[people/ada|Retired]].",
        updated="2026-09-19T00:00:00Z",
    )
    # Turn the pre-existing people/ada note into a tombstone without removing its route.
    write(
        vault,
        "people/ada.md",
        "ada",
        "Ada",
        "",
        updated="2026-09-19T00:00:00Z",
        note_type="person",
        properties={"deleted": True},
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())

    detail = notes.detail("source")
    linked_ids = [
        segment.target_id
        for block in detail.body_blocks
        for segment in block.segments
        if segment.target_id is not None
    ]
    visible_text = "".join(
        segment.text for block in detail.body_blocks for segment in block.segments
    )
    assert linked_ids == ["archive-ada"]
    assert visible_text == "Ada Exact Retired."
    backlinks = notes.backlinks("archive-ada")
    source_backlink = next(item for item in backlinks.items if item.source.id == "source")
    assert source_backlink.occurrences == 1


def test_backlinks_project_only_current_occurrence_blocks_with_resolved_inline_links(
    tmp_path: Path, schema: dict
) -> None:
    """Keep unrelated source facts out while retaining every Core-resolved link in a fact."""
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    write(vault, "people/juan.md", "juan", "Juan Hidalgo", "", updated="2026-09-19T00:00:00Z")
    write(vault, "people/ana.md", "ana", "Ana López", "", updated="2026-09-19T00:00:00Z")
    write(
        vault,
        "people/source.md",
        "source",
        "Odyssey DEV Synthetic User",
        "# Added 21-09-2026\n\n- Mis padres se llaman [[people/juan|Juan Hidalgo]] y [[people/ana|Ana López]].\n\n# Added 22-09-2026\n\n- Comí con [[people/juan|Juan Hidalgo]].\n\n- Trabajo y té sin enlaces.",
        updated="2026-09-20T00:00:00Z",
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())

    backlink = next(item for item in notes.backlinks("juan").items if item.source.id == "source")

    assert backlink.occurrences == 2
    assert backlink.snippets_truncated is False
    assert [
        "".join(segment.text for segment in item.heading or ()) for item in backlink.snippets
    ] == ["Added 21-09-2026", "Added 22-09-2026"]
    first = backlink.snippets[0].block.segments
    assert (
        "".join(segment.text for segment in first)
        == "Mis padres se llaman Juan Hidalgo y Ana López."
    )
    assert [(item.text, item.target_id) for item in first if item.target_id] == [
        ("Juan Hidalgo", "juan"),
        ("Ana López", "ana"),
    ]
    flattened = " ".join(
        "".join(segment.text for segment in item.block.segments) for item in backlink.snippets
    )
    assert "Trabajo y té" not in flattened


def test_backlink_occurrences_are_bounded_without_changing_source_order(
    tmp_path: Path, schema: dict
) -> None:
    """Keep a dense source readable while disclosing that its occurrence snippets are bounded."""
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    write(vault, "people/target.md", "target", "Target", "", updated="2026-09-19T00:00:00Z")
    body = "\n\n".join(f"- Mención {index} de [[people/target|Target]]." for index in range(7))
    write(vault, "concepts/dense.md", "dense", "Dense", body, updated="2026-09-20T00:00:00Z")
    notes.context_index.rebuild(notes.repository, schema, Embedder())

    backlink = next(item for item in notes.backlinks("target").items if item.source.id == "dense")

    assert backlink.occurrences == 7
    assert len(backlink.snippets) == 6
    assert backlink.snippets_truncated is True


def test_backlink_capture_dates_are_per_fact_and_never_note_lifecycle_dates(
    tmp_path: Path, schema: dict
) -> None:
    """Use explicit Added sections per fact and leave unproven occurrences undated."""
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    write(
        vault,
        "people/target.md",
        "target",
        "Target",
        "",
        updated="2026-12-09T00:00:00Z",
        note_type="person",
    )
    write(
        vault,
        "calendar/days/1956-08-23.md",
        "day",
        "1956-08-23",
        "# Added 01-12-2026\n\n- One [[people/target|Target]].\n  <!-- odyssey:fact request=unit-one ordinal=0 -->\n\n# Added 04-12-2026\n\n- Two [[people/target|Target]].\n  <!-- odyssey:fact request=unit-two ordinal=0 -->\n\n# Context\n\n- Legacy [[people/target|Target]].",
        updated="2026-12-09T00:00:00Z",
        note_type="calendar_day",
        properties={"date": "1956-08-23"},
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())

    backlink = next(item for item in notes.backlinks("target").items if item.source.id == "day")

    assert [item.recorded_date for item in backlink.snippets] == [
        "2026-12-01",
        "2026-12-04",
        None,
    ]
    from odyssey_runtime.composition import _notes_to_response

    source = notes.details(("day",))["day"]
    assert backlink.source_revision == source.revision
    assert backlink.source_hash == source.source_hash
    projected = next(
        item
        for item in _notes_to_response(notes.backlinks("target"))["items"]
        if item["source"]["id"] == "day"
    )
    assert projected["mutation"] == {"revision": source.revision, "source_hash": source.source_hash}
    assert [snippet["block"].get("fact_locator") for snippet in projected["snippets"]] == [
        "unit-one:0",
        "unit-two:0",
        None,
    ]


def test_marker_only_backlink_uses_exact_git_fact_addition_date(
    tmp_path: Path, schema: dict
) -> None:
    """Recover a marker-only fact's registration day from the commit that added its marker."""
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    write(
        vault,
        "people/target.md",
        "target",
        "Target",
        "",
        updated="2026-12-09T00:00:00Z",
        note_type="person",
    )
    write(
        vault,
        "calendar/days/1956-08-23.md",
        "day",
        "1956-08-23",
        "Legacy [[people/target|Target]].",
        created="2026-01-01T00:00:00Z",
        updated="2026-12-09T00:00:00Z",
        note_type="calendar_day",
        properties={"date": "1956-08-23"},
    )
    subprocess.run(["git", "init", "-q", str(vault)], check=True)
    subprocess.run(["git", "-C", str(vault), "add", "--", "."], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(vault),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "fixture baseline",
        ],
        check=True,
    )
    write(
        vault,
        "calendar/days/1956-08-23.md",
        "day",
        "1956-08-23",
        "Legacy [[people/target|Target]].\n\n- Fact recorded later [[people/target|Target]].\n  <!-- odyssey:fact request=unit-capture ordinal=0 -->",
        created="2026-01-01T00:00:00Z",
        updated="2026-12-09T00:00:00Z",
        note_type="calendar_day",
        properties={"date": "1956-08-23"},
    )
    env = os.environ | {
        "GIT_AUTHOR_DATE": "2026-12-07T22:15:00+01:00",
        "GIT_COMMITTER_DATE": "2026-12-07T22:15:00+01:00",
    }
    subprocess.run(
        ["git", "-C", str(vault), "add", "--", "calendar/days/1956-08-23.md"], check=True
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(vault),
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.invalid",
            "commit",
            "-qm",
            "odyssey: apply request",
        ],
        check=True,
        env=env,
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())

    backlink = next(item for item in notes.backlinks("target").items if item.source.id == "day")

    assert [item.recorded_date for item in backlink.snippets] == [None, "2026-12-07"]


def test_shared_filters_apply_to_current_markdown(tmp_path: Path, schema: dict) -> None:
    """Reuse ContextFilter validation and current canonical tags rather than UI fields."""
    notes = service(tmp_path, schema)
    page = notes.query(filters=[ContextFilter("tags", "contains", "project")])
    assert [item.id for item in page.items] == ["odyssey"]


def test_current_creation_date_filter_reaches_the_shared_core_contract(
    tmp_path: Path, schema: dict
) -> None:
    """Apply a schema-defined lifecycle date filter to the current canonical note type."""
    notes = service(tmp_path, schema)
    write(
        tmp_path / "vault",
        "projects/entry.md",
        "entry",
        "Entrada",
        "Texto.",
        updated="2026-09-19T00:00:00Z",
        created="2026-09-20T12:00:00Z",
        note_type="project",
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    page = notes.query(
        filters=[
            ContextFilter("type", "eq", "project"),
            ContextFilter("created_at", "gte", "2026-09-20T00:00:00Z"),
            ContextFilter("created_at", "lt", "2026-09-21T00:00:00Z"),
        ]
    )
    assert [item.id for item in page.items] == ["entry"]


def test_historical_snapshot_keeps_deleted_member_position_without_recomputing(
    tmp_path: Path, schema: dict
) -> None:
    """Replay saved IDs from Markdown and expose a missing member instead of dropping it."""
    notes = service(tmp_path, schema)
    (tmp_path / "vault" / "people" / "ada.md").unlink()

    page = notes.query(
        mode="snapshot",
        query="Ada",
        snapshot_ids=["ada", "odyssey"],
        page_size=2,
    )

    assert [item.id for item in page.items] == ["odyssey"]
    assert page.unavailable_ids == ("ada",)
    assert page.total == 2
    assert page.snapshot_offset == 0
