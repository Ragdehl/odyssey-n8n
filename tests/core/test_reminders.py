"""Operational reminders: anchors, offsets, recurrence, rescheduling and delivery state."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from odyssey_core.reminders import ReminderError, ReminderStore, project_fires

WS = "workspace-a"
NOW = datetime.fromisoformat("2026-12-19T10:00:00+01:00")
ROLES = {
    "event": {
        "occurrence_start_date": "start_date",
        "occurrence_start_time": "start_at",
        "recurrence_frequency": "recurrence_frequency",
        "recurrence_weekdays": "recurrence_weekdays",
    },
    "task": {"deadline": "deadline_at"},
}


def fires(store: ReminderStore, notes: dict, now: datetime = NOW, days: int = 7):
    return project_fires(
        store.list(WS), store.fire_states(WS), notes.get, ROLES, now, now + timedelta(days=days)
    )


def spec(**changes):
    base = {
        "text": "Llamar al taller",
        "timezone": "Europe/Paris",
        "anchor": {"kind": "absolute", "at": "2026-12-20T09:00:00+01:00"},
        "offsets": ["PT0S"],
    }
    return {**base, **changes}


def test_independent_absolute_reminder_with_several_offsets(tmp_path: Path) -> None:
    store = ReminderStore(tmp_path / "reminders.sqlite3")
    store.create(WS, spec(offsets=["-P1D", "-PT15M", "PT0S"], links=["p-ana"]), "u1", NOW)
    got = fires(store, {})
    # -P1D falls before creation (2026-12-19T09:00 < 10:00): never raised retroactively.
    assert [f.fire_at.isoformat() for f in got] == [
        "2026-12-20T08:45:00+01:00",
        "2026-12-20T09:00:00+01:00",
    ]
    assert got[0].links == ("p-ana",)


def test_note_anchor_reschedules_when_the_note_date_changes(tmp_path: Path) -> None:
    store = ReminderStore(tmp_path / "reminders.sqlite3")
    anchor = {"kind": "note", "note_id": "t1", "property": "deadline_at"}
    store.create(WS, spec(anchor=anchor, offsets=["-PT1H"]), "u1", NOW)
    notes = {"t1": {"type": "task", "deadline_at": "2026-12-21T18:00:00+01:00"}}
    assert [f.fire_at.isoformat() for f in fires(store, notes)] == ["2026-12-21T17:00:00+01:00"]
    notes["t1"]["deadline_at"] = "2026-12-23T12:00:00+01:00"
    assert [f.fire_at.isoformat() for f in fires(store, notes)] == ["2026-12-23T11:00:00+01:00"]
    notes["t1"]["deleted"] = True
    assert fires(store, notes) == []


def test_date_anchor_needs_an_explicit_time(tmp_path: Path) -> None:
    store = ReminderStore(tmp_path / "reminders.sqlite3")
    date_anchor = {"kind": "note", "note_id": "e1", "property": "start_date"}
    store.create(WS, spec(anchor=date_anchor), "u1", NOW)
    notes = {"e1": {"type": "event", "start_date": "2026-12-22"}}
    assert fires(store, notes) == []  # no invented hour
    store.create(WS, spec(anchor={**date_anchor, "time": "08:00"}, offsets=["-P1D"]), "u1", NOW)
    assert [f.fire_at.isoformat() for f in fires(store, notes)] == ["2026-12-21T08:00:00+01:00"]


def test_series_anchor_and_own_recurrence_fire_per_occurrence(tmp_path: Path) -> None:
    store = ReminderStore(tmp_path / "reminders.sqlite3")
    store.create(
        WS,
        spec(
            anchor={"kind": "note", "note_id": "e1", "property": "start_at"},
            offsets=["-PT30M"],
        ),
        "u1",
        NOW,
    )
    notes = {
        "e1": {
            "type": "event",
            "start_date": "2026-12-01",
            "start_at": "2026-12-01T19:00:00+01:00",
            "recurrence_frequency": "weekly",
            "recurrence_weekdays": ["tu", "th"],
        }
    }
    assert [f.fire_at.isoformat() for f in fires(store, notes)] == [
        "2026-12-22T18:30:00+01:00",
        "2026-12-24T18:30:00+01:00",
    ]
    monthly = spec(
        text="Pagar alquiler",
        anchor={"kind": "absolute", "at": "2026-11-30T09:00:00+01:00"},
        recurrence={"frequency": "monthly", "month_day": -1},
    )
    store.create(WS, monthly, "u1", NOW)
    got = [f for f in fires(store, notes, days=45) if f.text == "Pagar alquiler"]
    assert [f.fire_at.isoformat() for f in got] == [
        "2026-12-31T09:00:00+01:00",
        "2027-01-31T09:00:00+01:00",
    ]


def test_delivery_snooze_and_dismiss_are_idempotent_and_separate(tmp_path: Path) -> None:
    store = ReminderStore(tmp_path / "reminders.sqlite3")
    reminder = store.create(
        WS, spec(anchor={"kind": "absolute", "at": "2026-12-19T10:30:00+01:00"}), "u1", NOW
    )
    later = NOW + timedelta(hours=1)
    due = fires(store, {}, now=later)
    assert len(due) == 1
    store.mark_fire(WS, reminder["id"], due[0].key, "snoozed", later, later + timedelta(minutes=10))
    snoozed = fires(store, {}, now=later)
    assert snoozed[0].snoozed and snoozed[0].fire_at == later + timedelta(minutes=10)
    store.mark_fire(WS, reminder["id"], due[0].key, "delivered", later)
    store.mark_fire(WS, reminder["id"], due[0].key, "delivered", later)
    assert fires(store, {}, now=later) == []
    assert store.get(WS, reminder["id"])["revision"] == 1  # delivery never edits the reminder


def test_update_needs_the_current_revision_and_cancel_stops_fires(tmp_path: Path) -> None:
    store = ReminderStore(tmp_path / "reminders.sqlite3")
    reminder = store.create(WS, spec(), "u1", NOW)
    updated = store.update(WS, reminder["id"], 1, {"offsets": ["-PT10M"]}, NOW)
    assert updated["revision"] == 2 and updated["offsets"] == ["-PT10M"]
    with pytest.raises(ReminderError):
        store.update(WS, reminder["id"], 1, {"text": "x"}, NOW)
    store.update(WS, reminder["id"], 2, {"status": "cancelled"}, NOW)
    assert fires(store, {}) == []
    assert store.list(WS, None)[0]["status"] == "cancelled"


@pytest.mark.parametrize(
    "bad",
    [
        {"text": " "},
        {"timezone": "Mars/Base"},
        {"anchor": {"kind": "absolute", "at": "2026-12-20T09:00:00"}},
        {"anchor": {"kind": "note", "note_id": "t1"}},
        {"anchor": {"kind": "note", "note_id": "t1", "property": "deadline_at", "time": "8h"}},
        {"offsets": []},
        {"offsets": ["15 minutes"]},
        {"recurrence": {"frequency": "hourly"}},
        {"links": "p-ana"},
    ],
)
def test_technically_unusable_input_is_rejected(tmp_path: Path, bad: dict) -> None:
    with pytest.raises(ReminderError):
        ReminderStore(tmp_path / "reminders.sqlite3").create(WS, spec(**bad), "u1", NOW)


def test_yearly_birthday_on_a_birth_date_with_calendar_month_offsets(tmp_path: Path) -> None:
    """One reminder on the person's birth_date repeats every year; no note is created."""
    store = ReminderStore(tmp_path / "reminders.sqlite3")
    anchor = {"kind": "note", "note_id": "p-ana", "property": "birth_date", "time": "09:00"}
    store.create(
        WS,
        spec(
            text="Cumpleaños de Ana",
            anchor=anchor,
            offsets=["-P1M", "PT0S"],
            recurrence={"frequency": "yearly"},
            links=["p-ana"],
        ),
        "u1",
        NOW,
    )
    notes = {"p-ana": {"type": "person", "birth_date": "1990-03-31"}}
    got = fires(store, notes, days=500)
    # 31 March minus one calendar month is the last day of February.
    assert [f.fire_at.isoformat() for f in got] == [
        "2027-02-28T09:00:00+01:00",
        "2027-03-31T09:00:00+02:00",
        "2028-02-29T09:00:00+01:00",
        "2028-03-31T09:00:00+02:00",
    ]
    assert {f.anchor_at.year for f in got} == {2027, 2028}


def test_a_29_february_birthday_follows_the_approved_skip_rule(tmp_path: Path) -> None:
    store = ReminderStore(tmp_path / "reminders.sqlite3")
    anchor = {"kind": "note", "note_id": "p-leo", "property": "birth_date", "time": "08:00"}
    store.create(WS, spec(anchor=anchor, recurrence={"frequency": "yearly"}), "u1", NOW)
    notes = {"p-leo": {"type": "person", "birth_date": "2000-02-29"}}
    got = fires(store, notes, days=365 * 4)
    assert [f.fire_at.date().isoformat() for f in got] == ["2028-02-29"]


def test_a_reminder_on_a_recurring_task_skips_completed_occurrences(tmp_path: Path) -> None:
    roles = {
        "task": {
            "deadline": "deadline_at",
            "recurrence_frequency": "recurrence_frequency",
            "completed_occurrences": "completed_occurrences",
        }
    }
    store = ReminderStore(tmp_path / "reminders.sqlite3")
    anchor = {"kind": "note", "note_id": "t1", "property": "deadline_at"}
    store.create(WS, spec(anchor=anchor, offsets=["-PT1H"]), "u1", NOW)
    notes = {
        "t1": {
            "type": "task",
            "deadline_at": "2026-12-14T20:00:00+01:00",
            "recurrence_frequency": "weekly",
            "completed_occurrences": ["2026-12-21"],
        }
    }
    got = project_fires(store.list(WS), {}, notes.get, roles, NOW, NOW + timedelta(days=17))
    assert [f.fire_at.isoformat() for f in got] == [
        "2026-12-28T19:00:00+01:00",
        "2027-01-04T19:00:00+01:00",
    ]
