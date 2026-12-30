"""Agenda (1/3/7 days) projected from schema-declared Calendar roles (synthetic notes)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from odyssey_core.calendar_queries import CalendarQueryError, CalendarQueryService
from odyssey_core.context import ContextIndex
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.schema_upgrade import upgrade_published_schema
from odyssey_core.storage import VaultRepository
from tests.core.test_calendar_queries import write

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def agenda(tmp_path: Path, notes: list[tuple], schema: dict = SCHEMA) -> CalendarQueryService:
    vault = tmp_path / "vault"
    vault.mkdir()
    for path, note_id, name, note_type, properties in notes:
        write(vault, path, note_id, name, note_type, "", properties=properties)
    repository = VaultRepository(vault)
    notes_service = NotesQueryService(repository, schema, ContextIndex(tmp_path / "ctx.sqlite3"))
    return CalendarQueryService(repository, schema, notes_service)


def by_day(result) -> dict[str, tuple[list, list]]:
    return {
        day.date: (
            [(i.name, i.role) for i in day.all_day],
            [(i.name, i.role, i.start_time, i.end_time) for i in day.timed],
        )
        for day in result.days
    }


def test_events_and_tasks_are_placed_by_role_in_the_user_timezone(tmp_path: Path) -> None:
    service = agenda(
        tmp_path,
        [
            (
                "events/dentista.md",
                "e1",
                "Dentista",
                "event",
                {
                    "start_date": "2026-12-21",
                    "start_at": "2026-12-21T09:30:00+01:00",
                    "end_at": "2026-12-21T10:15:00+01:00",
                },
            ),
            (
                "events/congreso.md",
                "e2",
                "Congreso",
                "event",
                {"start_date": "2026-12-21", "end_date": "2026-12-23"},
            ),
            (
                "events/cancelado.md",
                "e3",
                "Cancelado",
                "event",
                {"start_date": "2026-12-21", "event_status": "cancelled"},
            ),
            # Stored in UTC: shown at its local hour, on its local date.
            (
                "events/llamada.md",
                "e4",
                "Llamada",
                "event",
                {"start_date": "2026-12-22", "start_at": "2026-12-22T23:30:00+00:00"},
            ),
            (
                "tasks/informe.md",
                "t1",
                "Informe",
                "task",
                {
                    "status": "pending",
                    "planned_start_at": "2026-12-21T16:00:00+01:00",
                    "planned_end_at": "2026-12-21T17:00:00+01:00",
                    "deadline_at": "2026-12-22T12:00:00+01:00",
                    "target_date": "2026-12-23",
                },
            ),
            (
                "tasks/anulada.md",
                "t2",
                "Anulada",
                "task",
                {"status": "cancelled", "target_date": "2026-12-21"},
            ),
            ("people/ana.md", "p1", "Ana", "person", {}),
        ],
    )
    result = service.schedule("2026-12-21", 3, "Europe/Paris")
    assert result.timezone == "Europe/Paris" and result.day_count == 3
    assert by_day(result) == {
        "2026-12-21": (
            [("Congreso", "occurrence")],
            [
                ("Dentista", "occurrence", "09:30", "10:15"),
                ("Informe", "planned", "16:00", "17:00"),
            ],
        ),
        "2026-12-22": ([("Congreso", "occurrence")], [("Informe", "deadline", "12:00", None)]),
        "2026-12-23": (
            [("Congreso", "occurrence"), ("Informe", "target")],
            [("Llamada", "occurrence", "00:30", None)],
        ),
    }
    # The same stored instant in another timezone stays on its own local date.
    assert by_day(service.schedule("2026-12-22", 1, "UTC"))["2026-12-22"][1][-1] == (
        "Llamada",
        "occurrence",
        "23:30",
        None,
    )


def test_unreadable_values_are_left_out_without_failing_the_view(tmp_path: Path) -> None:
    service = agenda(
        tmp_path,
        [
            ("events/raro.md", "e1", "Raro", "event", {"start_date": "2026-12-21"}),
            ("tasks/rara.md", "t1", "Rara", "task", {"status": "pending"}),
        ],
    )
    assert by_day(service.schedule("2026-12-21", 1, "Europe/Paris")) == {
        "2026-12-21": ([("Raro", "occurrence")], [])
    }
    for start, count, zone in (
        ("2026-13-01", 1, "UTC"),
        ("2026-12-21", 2, "UTC"),
        ("2026-12-21", 1, "Mars/Base"),
    ):
        with pytest.raises(CalendarQueryError):
            service.schedule(start, count, zone)


def test_without_calendar_roles_nothing_is_projected(tmp_path: Path) -> None:
    bare = copy.deepcopy(SCHEMA)
    for note_type in bare["types"]:
        for prop in note_type["properties"]:
            prop.pop("calendar_role", None)
            prop.pop("calendar_hidden_values", None)
            prop.pop("calendar_open_values", None)
    service = agenda(
        tmp_path,
        [("events/x.md", "e1", "X", "event", {"start_date": "2026-12-21"})],
        bare,
    )
    assert by_day(service.schedule("2026-12-21", 1, "UTC")) == {"2026-12-21": ([], [])}


def test_published_schemas_receive_roles_only_where_properties_are_unchanged() -> None:
    published = copy.deepcopy(SCHEMA)
    # A schema published before the native Goal and Knowledge types (29/12) lacks them.
    published["types"] = [t for t in published["types"] if t["id"] not in {"goal", "knowledge"}]
    for note_type in published["types"]:
        for prop in note_type["properties"]:
            prop.pop("calendar_role", None)
            prop.pop("calendar_hidden_values", None)
            prop.pop("calendar_open_values", None)
    task = next(t for t in published["types"] if t["id"] == "task")
    # A Forge edit changed this property's constraints: it keeps the user's definition.
    next(p for p in task["properties"] if p["id"] == "status")["constraints"]["enum"].append("x")
    upgraded = upgrade_published_schema(published, SCHEMA)
    assert upgraded is not None
    roles = {
        (t["id"], p["id"]): p.get("calendar_role")
        for t in upgraded["types"]
        for p in t["properties"]
    }
    assert roles[("event", "start_at")] == "occurrence_start_time"
    assert roles[("task", "deadline_at")] == "deadline"
    assert roles[("task", "status")] is None
    assert published != upgraded  # the input is never modified in place
    assert upgrade_published_schema(upgraded, SCHEMA) is None  # idempotent
    assert upgrade_published_schema(SCHEMA, SCHEMA) is None


def test_edge_forwards_only_bounded_schedule_requests() -> None:
    from odyssey_runtime.public_edge import validate_calendar

    good = {"operation": "schedule", "start_date": "2026-12-21", "day_count": 7}
    assert validate_calendar(good) == good
    for bad in (
        {**good, "day_count": 5},
        {**good, "day_count": "7"},
        {**good, "start_date": "21/12/2026"},
        {**good, "extra": 1},
        {"operation": "schedule", "start_date": "2026-12-21"},
    ):
        assert validate_calendar(bad) is None


def test_recurring_series_repeat_in_the_window_with_stable_local_hours(tmp_path: Path) -> None:
    service = agenda(
        tmp_path,
        [
            # Weekly 09:30 Paris, stored in winter (+01:00); summer occurrences stay at 09:30.
            (
                "events/yoga.md",
                "e1",
                "Yoga",
                "event",
                {
                    "start_date": "2026-03-16",
                    "start_at": "2026-03-16T09:30:00+01:00",
                    "end_at": "2026-03-16T10:30:00+01:00",
                    "recurrence_frequency": "weekly",
                    "recurrence_exceptions": ["2026-03-30"],
                },
            ),
            (
                "events/comite.md",
                "e2",
                "Comité",
                "event",
                {
                    "start_date": "2026-01-30",
                    "recurrence_frequency": "monthly",
                    "recurrence_ordinal": -1,
                    "recurrence_weekdays": ["fr"],
                },
            ),
            (
                "events/roto.md",
                "e3",
                "Serie ilegible",
                "event",
                {
                    "start_date": "2026-03-23",
                    "recurrence_frequency": "weekly",
                    "recurrence_weekdays": ["xx"],
                },
            ),
        ],
    )
    result = by_day(service.schedule("2026-03-23", 7, "Europe/Paris"))
    assert result["2026-03-23"][1] == [("Yoga", "occurrence", "09:30", "10:30")]
    assert result["2026-03-27"][0] == [("Comité", "occurrence")]
    # An unreadable series still shows its own first occurrence (non-recurring reading).
    assert result["2026-03-23"][0] == [("Serie ilegible", "occurrence")]
    after_dst = by_day(service.schedule("2026-03-30", 7, "Europe/Paris"))
    assert after_dst["2026-03-30"][1] == []  # exception date
    assert by_day(service.schedule("2026-04-06", 1, "Europe/Paris"))["2026-04-06"][1] == [
        ("Yoga", "occurrence", "09:30", "10:30")
    ]
    item = service.schedule("2026-04-06", 1, "UTC").days[0].timed[0]
    # Without an event timezone the series is anchored in the viewing zone (documented limit).
    assert (item.start_time, item.recurring) == ("08:30", True)


def test_upgrade_appends_missing_optional_calendar_properties() -> None:
    published = copy.deepcopy(SCHEMA)
    event = next(t for t in published["types"] if t["id"] == "event")
    event["properties"] = [p for p in event["properties"] if not p["id"].startswith("recurrence_")]
    upgraded = upgrade_published_schema(published, SCHEMA)
    assert upgraded is not None
    upgraded_event = next(t for t in upgraded["types"] if t["id"] == "event")
    added = [p["id"] for p in upgraded_event["properties"] if p["id"].startswith("recurrence_")]
    assert added[0] == "recurrence_frequency" and len(added) == 9
    assert upgrade_published_schema(upgraded, SCHEMA) is None


def test_open_and_overdue_actionable_notes_follow_schema_declared_open_values(
    tmp_path: Path,
) -> None:
    from datetime import datetime

    service = agenda(
        tmp_path,
        [
            (
                "tasks/a.md",
                "t1",
                "Pagar seguro",
                "task",
                {"status": "pending", "deadline_at": "2026-12-19T09:00:00+01:00"},
            ),
            (
                "tasks/b.md",
                "t2",
                "Renovar DNI",
                "task",
                {"status": "blocked", "deadline_at": "2026-12-18T18:00:00+01:00"},
            ),
            (
                "tasks/c.md",
                "t3",
                "Preparar viaje",
                "task",
                {
                    "status": "in_progress",
                    "deadline_at": "2026-12-19T20:00:00+01:00",
                    "target_date": "2026-12-30",
                },
            ),
            (
                "tasks/d.md",
                "t4",
                "Leer informe",
                "task",
                {"status": "pending", "target_date": "2026-12-22"},
            ),
            ("tasks/e.md", "t5", "Sin fecha", "task", {"status": "pending"}),
            (
                "tasks/f.md",
                "t6",
                "Hecha",
                "task",
                {"status": "completed", "deadline_at": "2026-12-01T10:00:00+01:00"},
            ),
            (
                "tasks/g.md",
                "t7",
                "Cancelada",
                "task",
                {"status": "cancelled", "deadline_at": "2026-12-01T10:00:00+01:00"},
            ),
            ("events/x.md", "e1", "Evento", "event", {"start_date": "2026-12-01"}),
        ],
    )
    listing = service.actionable(
        datetime.fromisoformat("2026-12-19T10:00:00+01:00"), "Europe/Paris"
    )
    assert [(i.name, i.deadline) for i in listing.overdue] == [
        ("Renovar DNI", "2026-12-18 18:00"),
        ("Pagar seguro", "2026-12-19 09:00"),
    ]
    # A deadline later today is not overdue yet; items without dates come last.
    assert [i.name for i in listing.open] == ["Preparar viaje", "Leer informe", "Sin fecha"]
    with pytest.raises(CalendarQueryError):
        service.actionable(datetime(2026, 12, 19, 10), "Europe/Paris")


def test_edge_forwards_only_the_bare_actionable_operation() -> None:
    from odyssey_runtime.public_edge import validate_calendar

    assert validate_calendar({"operation": "actionable"}) == {"operation": "actionable"}
    assert validate_calendar({"operation": "actionable", "now": "2026-12-19"}) is None


def test_a_series_in_its_own_zone_keeps_its_local_hour_when_viewed_elsewhere(
    tmp_path: Path,
) -> None:
    """A weekly 09:00 Madrid class stays 09:00 in Madrid; seen from New York it is 03:00."""
    service = agenda(
        tmp_path,
        [
            (
                "events/clase.md",
                "e1",
                "Clase",
                "event",
                {
                    "start_date": "2027-03-22",
                    "start_at": "2027-03-22T09:00:00+01:00",
                    "recurrence_frequency": "weekly",
                    "time_zone": "Europe/Madrid",
                },
            ),
            (
                "events/sin-zona.md",
                "e2",
                "Sin zona",
                "event",
                {
                    "start_date": "2027-03-22",
                    "start_at": "2027-03-22T09:00:00+01:00",
                    "recurrence_frequency": "weekly",
                },
            ),
        ],
    )
    # Europe changes to summer time on 28 March 2027, New York on 14 March.
    madrid = by_day(service.schedule("2027-03-29", 1, "Europe/Madrid"))
    assert madrid["2027-03-29"][1] == [
        ("Clase", "occurrence", "09:00", None),
        ("Sin zona", "occurrence", "09:00", None),
    ]
    new_york = by_day(service.schedule("2027-03-29", 1, "America/New_York"))
    timed = new_york["2027-03-29"][1]
    assert ("Clase", "occurrence", "03:00", None) in timed
    # Without its own zone the series keeps the viewer's wall time (documented default).
    assert ("Sin zona", "occurrence", "03:00", None) not in timed


def test_a_recurring_task_is_one_note_with_independent_occurrences(tmp_path: Path) -> None:
    """Completing one occurrence neither closes the series nor duplicates the note."""
    from datetime import datetime

    task = {
        "status": "pending",
        "planned_start_at": "2026-12-07T18:00:00+01:00",
        "deadline_at": "2026-12-07T20:00:00+01:00",
        "recurrence_frequency": "weekly",
        "completed_occurrences": ["2026-12-07", "2026-12-21"],
    }
    service = agenda(tmp_path, [("tasks/basura.md", "t1", "Sacar la basura", "task", task)])
    schedule = service.schedule("2026-12-21", 7, "Europe/Paris")
    items = [
        (d.date, i.role, i.occurrence_date, i.completed) for d in schedule.days for i in d.timed
    ]
    # Planned 18:00-20:00 with its deadline at the end: one timed row per occurrence.
    assert items == [
        ("2026-12-21", "planned", "2026-12-21", True),
        ("2026-12-21", "deadline", "2026-12-21", True),
    ]
    later = service.schedule("2026-12-28", 1, "Europe/Paris").days[0].timed
    assert [(i.role, i.occurrence_date, i.completed) for i in later] == [
        ("planned", "2026-12-28", False),
        ("deadline", "2026-12-28", False),
    ]
    now = datetime.fromisoformat("2026-12-23T10:00:00+01:00")
    tasks = service.actionable(now, "Europe/Paris")
    # 14 December was missed; 21 December is done; 28 December is the next open one.
    assert [(i.name, i.occurrence_date, i.overdue) for i in tasks.overdue] == [
        ("Sacar la basura", "2026-12-14", True)
    ]
    assert [(i.name, i.occurrence_date, i.deadline) for i in tasks.open] == [
        ("Sacar la basura", "2026-12-28", "2026-12-28 20:00")
    ]
    (tmp_path / "done").mkdir()
    done = agenda(
        tmp_path / "done",
        [("tasks/basura.md", "t1", "Sacar la basura", "task", {**task, "status": "completed"})],
    )
    assert done.actionable(now, "Europe/Paris").open == ()


def test_an_application_managed_type_new_in_the_template_is_added_whole_once():
    """Reminders (24/12): the managed type is appended to a published schema that lacks it."""
    import json as _json
    from pathlib import Path as _Path

    template = _json.loads(
        (_Path(__file__).resolve().parents[2] / "config/note-schema.json").read_text()
    )
    published = {**template, "types": [t for t in template["types"] if t["id"] != "reminder"]}
    upgraded = upgrade_published_schema(published, template)
    assert upgraded is not None
    added = [t for t in upgraded["types"] if t["id"] == "reminder"]
    assert added == [t for t in template["types"] if t["id"] == "reminder"]
    assert [t for t in upgraded["types"] if t["id"] != "reminder"] == published["types"]
    assert upgrade_published_schema(upgraded, template) is None  # idempotent
