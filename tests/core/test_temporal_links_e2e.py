from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path

import pytest

from odyssey_core import (
    KnowledgeUnit,
    SelectionCriteria,
    WriteTargetDecision,
    WriteTargetOutcome,
    create_entity,
    materialize_update,
)
from odyssey_core.context import ContextIndex
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.notes import parse_note
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]


class ConstantEmbedder:
    """Keep the end-to-end derived index deterministic without a model/provider dependency."""

    model_name = "tests/temporal-e2e"
    model_version = "1"

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [[1.0, 0.5] for _ in texts]

    def embed_queries(self, texts: Sequence[str]) -> list[list[float]]:
        return [[1.0, 0.5] for _ in texts]


@pytest.mark.xfail(
    strict=True,
    reason="Known MVP limit accepted by user: a failed mult-file write can leave an empty auxiliary Calendar Day.",
)
def test_failed_owner_update_does_not_leave_new_calendar_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An owner write failure must leave neither its fact nor an auxiliary Day."""
    from odyssey_core import materialization

    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    (tmp_path / "people").mkdir()
    repository = VaultRepository(tmp_path)
    create_entity(
        repository, schema, path="people/ada.md", entity_id="ada",
        metadata={"name": "Ada", "type": "person"}, content="Existing context.",
        actor="fixture", now="2026-09-30T10:00:00+02:00",
    )
    before = repository.read_text("people/ada.md")

    def fail_update(*args: object, **kwargs: object) -> None:
        raise OSError("synthetic owner persistence failure")

    monkeypatch.setattr(materialization, "update_entity", fail_update)
    unit = KnowledgeUnit(
        SelectionCriteria("Ada", "Ada", "person", (), None), "record", (), (),
        ("A date [[calendar/days/2026-10-05|05-10-2026]].",), (),
    )
    with pytest.raises(OSError, match="synthetic owner persistence failure"):
        materialize_update(
            unit, WriteTargetDecision(WriteTargetOutcome.UPDATE, existing_note_id="ada"),
            repository=repository, schema=schema, actor="test", now="2026-10-01T09:00:00+02:00",
            request_id="atomic-day-failure", fact_ordinals=(0,),
        )

    assert repository.read_text("people/ada.md") == before
    assert repository.list_markdown_paths() == ["people/ada.md"]


def test_failed_owner_update_preserves_existing_calendar_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rollback must not remove a Day that predates the failed operation."""
    from odyssey_core import materialization
    from odyssey_core.temporal import CalendarDayRepository

    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    (tmp_path / "people").mkdir()
    repository = VaultRepository(tmp_path)
    create_entity(repository, schema, path="people/ada.md", entity_id="ada",
                  metadata={"name": "Ada", "type": "person"}, content="Existing.",
                  actor="fixture", now="2026-09-30T10:00:00+02:00")
    CalendarDayRepository(repository, schema).materialize(
        "2026-10-05", actor="fixture", now="2026-09-30T10:00:00+02:00"
    )
    before = repository.read_text("calendar/days/2026-10-05.md")

    def fail_update(*args: object, **kwargs: object) -> None:
        raise OSError("synthetic owner persistence failure")

    monkeypatch.setattr(materialization, "update_entity", fail_update)
    unit = KnowledgeUnit(SelectionCriteria("Ada", "Ada", "person", (), None), "record", (), (),
                         ("A date [[calendar/days/2026-10-05|05-10-2026]].",), ())
    with pytest.raises(OSError, match="synthetic owner persistence failure"):
        materialize_update(unit, WriteTargetDecision(WriteTargetOutcome.UPDATE, existing_note_id="ada"),
                           repository=repository, schema=schema, actor="test",
                           now="2026-10-01T09:00:00+02:00", request_id="existing-day", fact_ordinals=(0,))
    assert repository.read_text("calendar/days/2026-10-05.md") == before


@pytest.mark.xfail(
    strict=True,
    reason="Known MVP limit accepted by user: a failed mult-file write can leave an empty auxiliary Calendar Day.",
)
def test_later_calendar_link_failure_rolls_back_earlier_new_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure partway through preparation cannot leave an earlier new Day."""
    from odyssey_core.temporal import CalendarDayRepository, materialize_calendar_day_links

    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    repository = VaultRepository(tmp_path)
    original = CalendarDayRepository.materialize
    calls = 0

    def fail_second(self: CalendarDayRepository, value: str, **kwargs: object):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError("synthetic second day failure")
        return original(self, value, **kwargs)

    monkeypatch.setattr(CalendarDayRepository, "materialize", fail_second)
    with pytest.raises(OSError, match="synthetic second day failure"):
        materialize_calendar_day_links(
            "[[calendar/days/2026-10-05]] [[calendar/days/2026-10-06]]",
            repository=repository, schema=schema, actor="test", now="2026-10-01T09:00:00+02:00",
        )
    assert repository.list_markdown_paths() == []


def test_write_to_markdown_day_materialization_and_backlinks_end_to_end(tmp_path: Path) -> None:
    """Exercise the real deterministic write→Day→index→detail/backlink path without a provider."""
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "people").mkdir()
    repository = VaultRepository(vault)
    create_entity(
        repository,
        schema,
        path="people/marta.md",
        entity_id="marta",
        metadata={"name": "Marta", "type": "person"},
        content="Legacy context.",
        actor="fixture",
        now="2026-09-30T10:00:00+02:00",
    )
    decision = WriteTargetDecision(WriteTargetOutcome.UPDATE, existing_note_id="marta")

    first = KnowledgeUnit(
        SelectionCriteria("Marta", "Marta", "person", (), None),
        "amend",
        (),
        (),
        ("Marta empieza el [[calendar/days/2026-10-05|05-10-2026]].",),
        (),
    )
    materialize_update(
        first,
        decision,
        repository=repository,
        schema=schema,
        actor="odyssey-test",
        now="2026-10-01T09:00:00+02:00",
        request_id="req-1",
        fact_ordinals=(0,),
    )

    second = KnowledgeUnit(
        SelectionCriteria("Marta", "Marta", "person", (), None),
        "amend",
        (),
        (),
        ("Marta confirmó el horario.",),
        (),
    )
    materialize_update(
        second,
        decision,
        repository=repository,
        schema=schema,
        actor="odyssey-test",
        now="2026-10-01T18:00:00+02:00",
        request_id="req-2",
        fact_ordinals=(0,),
    )

    source = parse_note(repository.read_text("people/marta.md"))
    assert source.content.count("# Added 01-10-2026") == 1
    assert "request=req-1 ordinal=0" in source.content
    assert "request=req-2 ordinal=0" in source.content
    assert repository.list_markdown_paths() == [
        "calendar/days/2026-10-05.md",
        "people/marta.md",
    ]

    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    assert index.rebuild(repository, schema, ConstantEmbedder()) == 2
    notes = NotesQueryService(repository, schema, index)

    # Calendar-managed Days remain outside the ordinary Notes feed.
    assert [item.id for item in notes.query(mode="feed").items] == ["marta"]

    detail = notes.detail("marta")
    linked = [
        (segment.text, segment.target_id, segment.target_type)
        for block in detail.body_blocks
        for segment in block.segments
        if segment.target_id is not None
    ]
    assert ("05-10-2026", "date:2026-10-05", "calendar_day") in linked

    semantic_day = notes.backlinks("date:2026-10-05")
    assert semantic_day.total == 1
    assert semantic_day.items[0].source.id == "marta"
    assert semantic_day.items[0].occurrences == 1
    snippet = semantic_day.items[0].snippets[0]
    assert snippet.heading is not None
    assert "".join(segment.text for segment in snippet.heading) == "Added 01-10-2026"
    assert (
        "".join(segment.text for segment in snippet.block.segments)
        == "Marta empieza el 05-10-2026."
    )


def test_explicit_fact_date_creates_day_but_capture_date_does_not(tmp_path: Path) -> None:
    """Only a fact's explicit event date materializes a Calendar Day."""
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "projects").mkdir()
    repository = VaultRepository(vault)
    create_entity(
        repository,
        schema,
        path="projects/gardening.md",
        entity_id="gardening",
        metadata={"name": "Gardening", "type": "project"},
        content="Existing context.",
        actor="fixture",
        now="2026-10-01T08:00:00+02:00",
    )
    decision = WriteTargetDecision(WriteTargetOutcome.UPDATE, existing_note_id="gardening")

    for request_id, fact in (
        ("explicit-date", "Planting starts [[calendar/days/2026-10-05|05-10-2026]]."),
        ("same-date-again", "The planting date is confirmed."),
    ):
        materialize_update(
            KnowledgeUnit(
                SelectionCriteria("Gardening", "Gardening", "project", (), None),
                "amend",
                (),
                (),
                (fact,),
                (),
            ),
            decision,
            repository=repository,
            schema=schema,
            actor="synthetic-actor",
            now="2026-10-01T09:00:00+02:00",
            request_id=request_id,
            fact_ordinals=(0,),
        )

    paths = repository.list_markdown_paths()
    assert paths.count("calendar/days/2026-10-01.md") == 0
    assert paths.count("calendar/days/2026-10-05.md") == 1
    explicit_day = parse_note(repository.read_text("calendar/days/2026-10-05.md"))
    for note, date_value in ((explicit_day, "2026-10-05"),):
        assert note.metadata["id"] == f"date:{date_value}"
        assert note.metadata["type"] == "calendar_day"
        assert note.metadata["date"] == date_value
        assert note.metadata["created_by"] == {"human": None, "app": "synthetic-actor"}
        assert note.metadata["updated_by"] == note.metadata["created_by"]
        assert note.metadata["revision"] == 1
    source = parse_note(repository.read_text("projects/gardening.md"))
    assert source.metadata["revision"] == 3
    assert source.content.count("# Added 01-10-2026") == 1
    assert source.content.count("[[calendar/days/2026-10-05|05-10-2026]]") == 1
