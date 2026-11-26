"""Provider-free contract coverage for complete Calendar Day reads and backlinks."""

from __future__ import annotations

import json
from pathlib import Path
from collections.abc import Sequence

from odyssey_core.context import ContextIndex
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.notes import Note, serialize_note
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads(
    (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
)
DAY = "2026-11-13"
DAY_ID = f"date:{DAY}"
NOW = "2026-11-14T12:00:00+01:00"


class FixtureEmbedder:
    """Deterministic local embeddings for an isolated synthetic vault."""

    model_name = "tests/r03-read"
    model_version = "1"

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [[float(bool(text)), 1.0] for text in texts]

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return self.embed_documents(texts)


def _write_note(
    vault: Path,
    *,
    path: str,
    note_id: str,
    name: str,
    note_type: str,
    body: str,
    properties: dict[str, object] | None = None,
) -> None:
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    metadata: dict[str, object] = {
        "id": note_id,
        "name": name,
        "type": note_type,
        "created_at": NOW,
        "updated_at": NOW,
        "created_by": {"human": None, "app": "synthetic-r03-test"},
        "updated_by": {"human": None, "app": "synthetic-r03-test"},
        "revision": 1,
        "schema_version": SCHEMA["schema_version"],
        "aliases": [],
        "tags": [],
    }
    metadata.update(properties or {})
    target.write_text(serialize_note(Note(metadata, body)), encoding="utf-8")


def test_calendar_day_detail_and_incoming_links_cover_schema_note_types(tmp_path: Path) -> None:
    """Return the full Day body and every current explicit backlink without synthesis."""
    vault = tmp_path / "vault"
    _write_note(
        vault,
        path=f"calendar/days/{DAY}.md",
        note_id=DAY_ID,
        name=DAY,
        note_type="calendar_day",
        properties={"date": DAY},
        body="- Ayer anoté el encuentro con Guille.\n- También guardé un detalle adicional.",
    )

    backlink_types = ("person", "project", "document", "book", "place", "vehicle")
    for index, note_type in enumerate(backlink_types):
        note_id = f"source-{note_type}"
        _write_note(
            vault,
            path=f"{note_type}/{note_id}.md",
            note_id=note_id,
            name=f"Source {note_type}",
            note_type=note_type,
            body=f"Referenced [[calendar/days/{DAY}|13-11-2026]] from {note_type} {index}.",
        )

    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(repository, SCHEMA, FixtureEmbedder())
    notes = NotesQueryService(repository, SCHEMA, index)

    detail = notes.detail(DAY_ID)
    backlinks = notes.backlinks(DAY_ID)
    all_backlinks = notes.backlinks_all(DAY_ID)

    assert "Ayer anoté el encuentro con Guille." in detail.body
    assert "También guardé un detalle adicional." in detail.body
    assert {item.source.type for item in backlinks.items} == set(backlink_types)
    assert {item.source.id for item in backlinks.items} == {
        f"source-{note_type}" for note_type in backlink_types
    }
    assert {item.source_path for item in all_backlinks.items} == {
        f"{note_type}/source-{note_type}.md" for note_type in backlink_types
    }
    assert all("Referenced [[calendar/days/" in item.source_body for item in all_backlinks.items)
