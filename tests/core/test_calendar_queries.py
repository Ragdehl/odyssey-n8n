"""Calendar v0 deterministic month/day projection coverage."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from odyssey_core.calendar_queries import CalendarQueryError, CalendarQueryService, normalize_month
from odyssey_core.context import ContextIndex
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.notes import Note, serialize_note
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]


class Embedder:
    model_name = "tests/calendar"
    model_version = "1"

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [[1.0, 0.5] for _ in texts]

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return self.embed_documents(texts)


@pytest.fixture
def schema() -> dict:
    return json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def write(
    vault: Path,
    path: str,
    note_id: str,
    name: str,
    note_type: str,
    body: str,
    *,
    properties: dict[str, object] | None = None,
) -> None:
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        serialize_note(
            Note(
                {
                    "id": note_id,
                    "name": name,
                    "type": note_type,
                    "created_at": "2026-10-01T08:00:00+02:00",
                    "updated_at": "2026-10-01T08:00:00+02:00",
                    "created_by": {"human": None, "app": "test"},
                    "updated_by": {"human": None, "app": "test"},
                    "revision": 1,
                    "schema_version": 3,
                    **(properties or {}),
                },
                body,
            )
        ),
        encoding="utf-8",
    )


def service(tmp_path: Path, schema: dict) -> CalendarQueryService:
    vault = tmp_path / "vault"
    vault.mkdir()
    write(
        vault,
        "calendar/days/2026-10-01.md",
        "date:2026-10-01",
        "2026-10-01",
        "calendar_day",
        "- Compré una bici. [[people/self|yo]].",
        properties={"date": "2026-10-01"},
    )
    write(vault, "people/self.md", "self", "Usuario", "person", "")
    write(
        vault,
        "people/marta.md",
        "marta",
        "Marta",
        "person",
        "# Added 01-10-2026\n"
        "- Empezó en Airbus.\n  <!-- odyssey:fact request=r1 ordinal=0 -->\n"
        "- Confirmó el horario.\n  <!-- odyssey:fact request=r2 ordinal=0 -->",
    )
    write(
        vault,
        "projects/captured.md",
        "journal-one",
        "Captura de proyecto",
        "project",
        "# Added 01-10-2026\n- Hoy fue un buen día.\n- Hablé con [[people/marta|Marta]].",
    )
    write(
        vault,
        "projects/trip.md",
        "trip",
        "Viaje",
        "project",
        "La reserva corresponde al [[calendar/days/2026-10-01|1 de octubre]].",
    )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(repository, schema, Embedder())
    notes = NotesQueryService(repository, schema, index)
    return CalendarQueryService(repository, schema, notes)


def test_month_projects_materialization_content_and_distinct_temporal_categories(
    tmp_path: Path, schema: dict
) -> None:
    calendar = service(tmp_path, schema)
    month = calendar.month("2026-10")

    assert month.month == "2026-10"
    assert len(month.days) == 31
    first = month.days[0]
    assert first.date == "2026-10-01"
    assert first.materialized is True
    assert first.has_content is True
    assert first.captured_fact_count == 4
    assert first.reference_count == 1
    second = month.days[1]
    assert second.materialized is False
    assert second.captured_fact_count == 0
    assert second.reference_count == 0


def test_day_keeps_own_content_capture_and_explicit_reference_separate(
    tmp_path: Path, schema: dict
) -> None:
    calendar = service(tmp_path, schema)
    day = calendar.day("2026-10-01")

    assert day.materialized is True
    assert "Compré una bici." in " ".join(
        "".join(segment.text for segment in block.segments) for block in day.content
    )
    assert [item.source.id for item in day.captures] == ["journal-one", "marta"]
    assert [
        "".join(segment.text for segment in block.segments) for block in day.captures[0].facts
    ] == [
        "Hoy fue un buen día.",
        "Hablé con Marta.",
    ]
    assert [item.source.id for item in day.references] == ["trip"]
    assert "1 de octubre" in "".join(
        segment.text for segment in day.references[0].blocks[0].segments
    )


def test_day_projects_all_relevant_notes_in_one_detail_batch(
    tmp_path: Path, schema: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    calendar = service(tmp_path, schema)
    original_details = calendar.notes_service.details
    batches: list[tuple[str, ...]] = []

    def record_details(note_ids: Sequence[str]):
        batch = tuple(note_ids)
        batches.append(batch)
        return original_details(batch)

    def reject_single_detail(note_id: str):
        raise AssertionError(f"Calendar requested a per-note detail: {note_id}")

    monkeypatch.setattr(calendar.notes_service, "details", record_details)
    monkeypatch.setattr(calendar.notes_service, "detail", reject_single_detail)

    day = calendar.day("2026-10-01")

    assert day.captures and day.references
    assert len(batches) == 1
    assert set(batches[0]) == {"date:2026-10-01", "marta", "journal-one", "trip"}


def test_month_projects_bounded_previews_with_all_categories_in_one_detail_batch(
    tmp_path: Path, schema: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    calendar = service(tmp_path, schema)
    original_details = calendar.notes_service.details
    batches: list[tuple[str, ...]] = []

    def record_details(note_ids: Sequence[str]):
        batches.append(tuple(note_ids))
        return original_details(note_ids)

    monkeypatch.setattr(calendar.notes_service, "details", record_details)
    month = calendar.month("2026-10")
    day = month.days[0]
    assert len(batches) == 1
    assert set(batches[0]) == {"date:2026-10-01", "marta", "journal-one", "trip"}
    assert day.preview_total == 6
    assert len(day.previews) == 3
    assert ["".join(segment.text for segment in block.segments) for block in day.previews] == [
        "Compré una bici. yo.",
        "Hoy fue un buen día.",
        "La reserva corresponde al 1 de octubre.",
    ]
    self_links = [
        segment
        for block in day.previews
        for segment in block.segments
        if segment.target_id == "self"
    ]
    temporal_links = [
        segment
        for block in day.previews
        for segment in block.segments
        if segment.target_type == "calendar_day"
    ]
    assert self_links and temporal_links


def test_month_preview_updates_after_note_mutation(tmp_path: Path, schema: dict) -> None:
    calendar = service(tmp_path, schema)
    write(
        tmp_path / "vault",
        "calendar/days/2026-10-01.md",
        "date:2026-10-01",
        "2026-10-01",
        "calendar_day",
        "- Cambié el dato del día.",
        properties={"date": "2026-10-01"},
    )
    day = calendar.month("2026-10").days[0]
    assert "Cambié el dato del día." in " ".join(
        segment.text for block in day.previews for segment in block.segments
    )


def test_virtual_day_remains_openable_when_only_property_relationship_exists(
    tmp_path: Path, schema: dict
) -> None:
    calendar = service(tmp_path, schema)
    day = calendar.day("2026-10-02")

    assert day.materialized is False
    assert day.content == ()
    assert day.captures == ()
    assert day.references == ()
    assert not (tmp_path / "vault" / "calendar" / "days" / "2026-10-02.md").exists()


def test_capture_chronology_belongs_to_added_heading_date_not_link_target(
    tmp_path: Path, schema: dict
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    write(
        vault,
        "projects/one.md",
        "journal-one",
        "Project A",
        "project",
        "# Added 02-10-2026\n- Escribí esto un día después.",
    )
    write(
        vault,
        "projects/two.md",
        "journal-two",
        "Project B",
        "project",
        "# Added 01-10-2026\n- Otra entrada del mismo día.",
    )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(repository, schema, Embedder())
    calendar = CalendarQueryService(
        repository, schema, NotesQueryService(repository, schema, index)
    )

    first = calendar.day("2026-10-01")
    assert [item.source.id for item in first.captures] == ["journal-two"]

    second = calendar.day("2026-10-02")
    assert [item.source.id for item in second.captures] == ["journal-one"]

    month = calendar.month("2026-10")
    assert month.days[0].captured_fact_count == 1
    assert month.days[1].captured_fact_count == 1


@pytest.mark.parametrize("value", ["", "2026-1", "2026-13", " 2026-10"])
def test_invalid_months_fail_closed(value: str) -> None:
    with pytest.raises(CalendarQueryError):
        normalize_month(value)
