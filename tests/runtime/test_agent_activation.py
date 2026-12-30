"""Phase 5 design prototype: periodic activation planning is pure, opt-in and bounded (synthetic)."""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from odyssey_runtime.agent_activation import (
    ActivationError,
    activation_key,
    normalize_activation,
    plan,
)

MADRID = ZoneInfo("Europe/Madrid")
AGENT = "agent-mentor"


def _mentor(**changes):
    raw = {
        "enabled": True,
        "timezone": "Europe/Madrid",
        "schedule": {
            "recurrence": {"frequency": "weekly", "weekdays": ["mo", "th"]},
            "time": "19:00",
            "start": "2026-12-28",
        },
        "max_runs_per_week": 2,
    }
    raw.update(changes)
    return normalize_activation(raw)


def _at(text):
    return datetime.fromisoformat(text).replace(tzinfo=MADRID)


def _status(rows):
    return [(row.at[:16], row.status, row.reason) for row in rows]


def test_activation_is_off_by_default_and_plans_nothing():
    assert normalize_activation(None) == {"enabled": False}
    assert plan(AGENT, normalize_activation(None), [], _at("2026-12-28T19:00")) == []
    assert plan(AGENT, _mentor(enabled=False), [], _at("2026-12-28T19:00")) == []


def test_weekly_mentor_is_due_once_at_its_local_time_and_then_done():
    activation = _mentor()
    rows = plan(AGENT, activation, [], _at("2026-12-28T19:05"))
    assert _status(rows)[:3] == [
        ("2026-12-28T19:00", "due", None),
        ("2026-12-31T19:00", "scheduled", None),
        ("2027-01-04T19:00", "scheduled", None),
    ]
    run = {"key": rows[0].key, "at": rows[0].at, "cost_usd": 0.0004}
    again = plan(AGENT, activation, [run], _at("2026-12-28T19:06"))
    assert again[0].status == "done"  # the same occurrence is never due twice
    assert not any(row.status == "due" for row in again)


def test_the_persons_timezone_and_daylight_saving_keep_the_local_wall_time():
    activation = _mentor(
        timezone="America/Mexico_City",
        schedule={"recurrence": {"frequency": "daily"}, "time": "07:30", "start": "2027-03-26"},
        max_runs_per_week=14,
    )
    rows = plan(AGENT, activation, [], datetime(2027, 3, 26, 12, 0, tzinfo=ZoneInfo("UTC")))
    assert {row.at[11:16] for row in rows} == {"07:30"}
    madrid = _mentor(
        schedule={"recurrence": {"frequency": "daily"}, "time": "09:00", "start": "2027-03-27"},
        max_runs_per_week=14,
    )
    rows = plan(AGENT, madrid, [], _at("2027-03-27T08:00"))
    assert [row.at for row in rows[:2]] == [
        "2027-03-27T09:00:00+01:00",
        "2027-03-28T09:00:00+02:00",
    ]


def test_quiet_hours_pause_and_weekly_limit_are_reasons_not_runs():
    late = _mentor(
        schedule={"recurrence": {"frequency": "daily"}, "time": "23:00", "start": "2026-12-28"}
    )
    assert {row.reason for row in plan(AGENT, late, [], _at("2026-12-28T10:00"))} == {"quiet_hours"}
    paused = _mentor(paused_until="2027-01-02T00:00:00+01:00")
    assert _status(plan(AGENT, paused, [], _at("2026-12-28T10:00"), horizon=timedelta(days=10)))[
        :3
    ] == [
        ("2026-12-28T19:00", "skipped", "paused"),
        ("2026-12-31T19:00", "skipped", "paused"),
        ("2027-01-04T19:00", "scheduled", None),
    ]
    daily = _mentor(
        schedule={"recurrence": {"frequency": "daily"}, "time": "19:00", "start": "2026-12-28"}
    )
    week = plan(AGENT, daily, [], _at("2026-12-28T10:00"))
    assert [row.status for row in week[:4]] == ["scheduled", "scheduled", "skipped", "skipped"]
    assert week[2].reason == "limit_week"


def test_the_grant_limit_bounds_the_preference_and_budget_stops_before_spending():
    assert (
        normalize_activation(_mentor(max_runs_per_week=5), grant_max_per_week=1)[
            "max_runs_per_week"
        ]
        == 1
    )
    capped = _mentor(monthly_budget_usd=0.001)
    spent = [
        {
            "key": "activation:agent-mentor:old",
            "at": "2026-12-10T19:00:00+01:00",
            "cost_usd": 0.0008,
        }
    ]
    rows = plan(
        AGENT,
        capped,
        spent,
        _at("2026-12-28T10:00"),
        horizon=timedelta(days=10),
        expected_cost_usd=0.0004,
    )
    assert rows[0].status == "skipped" and rows[0].reason == "budget"
    assert rows[2].status == "scheduled"  # a new month starts with an empty budget


def test_downtime_catches_up_at_most_once_within_grace_and_never_in_quiet_hours():
    activation = _mentor()
    assert plan(AGENT, activation, [], _at("2026-12-28T20:30"))[0].status == "due"
    late = plan(AGENT, activation, [], _at("2026-12-28T21:30"))
    assert all(row.at[:10] != "2026-12-28" for row in late)  # beyond grace: simply not run
    evening = _mentor(quiet_hours={"start": "20:00", "end": "08:00"})
    rows = plan(AGENT, evening, [], _at("2026-12-28T20:15"))
    assert (rows[0].status, rows[0].reason) == ("skipped", "missed_quiet")


def test_keys_are_stable_per_agent_and_instant_and_unusable_preferences_are_rejected():
    at = _at("2026-12-28T19:00")
    assert activation_key(AGENT, at) == activation_key(AGENT, at)
    assert activation_key(AGENT, at) != activation_key("agent-other", at)
    for broken in (
        {"timezone": "Mars/Base"},
        {"max_runs_per_week": 99},
        {
            "schedule": {
                "recurrence": {"frequency": "hourly"},
                "time": "19:00",
                "start": "2026-12-28",
            }
        },
        {"paused_until": "tomorrow"},
    ):
        with pytest.raises(ActivationError):
            _mentor(**broken)
