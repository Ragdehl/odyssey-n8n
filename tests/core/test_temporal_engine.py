"""Deterministic recurrence engine shared by Calendar, Tasks and Reminders."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from odyssey_core.temporal_engine import (
    Offset,
    RecurrenceError,
    apply_offset,
    localize,
    occurrence_dates,
    parse_offset,
    parse_recurrence,
)


def dates(rule: dict, start: str, first: str, last: str) -> list[str]:
    return [
        day.isoformat()
        for day in occurrence_dates(
            parse_recurrence(rule),
            date.fromisoformat(start),
            date.fromisoformat(first),
            date.fromisoformat(last),
        )
    ]


def test_daily_and_interval() -> None:
    assert dates(
        {"frequency": "daily", "interval": 3}, "2026-12-01", "2026-12-05", "2026-12-14"
    ) == [
        "2026-12-07",
        "2026-12-10",
        "2026-12-13",
    ]


def test_weekly_days_every_two_weeks() -> None:
    rule = {"frequency": "weekly", "interval": 2, "weekdays": ["mo", "th"]}
    assert dates(rule, "2026-12-03", "2026-12-01", "2026-12-31") == [
        "2026-12-03",
        "2026-12-14",
        "2026-12-17",
        "2026-12-28",
        "2026-12-31",
    ]


def test_literal_day_31_skips_short_months_and_last_day_is_distinct() -> None:
    assert dates({"frequency": "monthly"}, "2026-01-31", "2026-01-01", "2026-06-30") == [
        "2026-01-31",
        "2026-03-31",
        "2026-05-31",
    ]
    assert dates(
        {"frequency": "monthly", "month_day": -1}, "2026-01-31", "2026-01-01", "2026-04-30"
    ) == [
        "2026-01-31",
        "2026-02-28",
        "2026-03-31",
        "2026-04-30",
    ]


def test_yearly_29_february_only_in_leap_years() -> None:
    assert dates({"frequency": "yearly"}, "2024-02-29", "2024-01-01", "2032-12-31") == [
        "2024-02-29",
        "2028-02-29",
        "2032-02-29",
    ]


def test_ordinal_weekday_last_friday_and_second_tuesday() -> None:
    last_friday = {"frequency": "monthly", "ordinal": -1, "weekdays": ["fr"]}
    assert dates(last_friday, "2026-01-01", "2026-01-01", "2026-04-30") == [
        "2026-01-30",
        "2026-02-27",
        "2026-03-27",
        "2026-04-24",
    ]
    fifth_friday = {"frequency": "monthly", "ordinal": 5, "weekdays": ["fr"]}
    assert dates(fifth_friday, "2026-01-01", "2026-01-01", "2026-06-30") == [
        "2026-01-30",
        "2026-05-29",
    ]
    yearly = {"frequency": "yearly", "month": 11, "ordinal": 4, "weekdays": ["th"]}
    assert dates(yearly, "2026-01-01", "2026-01-01", "2027-12-31") == ["2026-11-26", "2027-11-25"]


def test_count_until_and_exceptions() -> None:
    rule = {"frequency": "weekly", "count": 3, "exceptions": ["2026-12-14", "no-date"]}
    assert dates(rule, "2026-12-07", "2026-12-01", "2027-01-31") == ["2026-12-07", "2026-12-21"]
    until = {"frequency": "daily", "until": "2026-12-03"}
    assert dates(until, "2026-12-01", "2026-11-01", "2026-12-31") == [
        "2026-12-01",
        "2026-12-02",
        "2026-12-03",
    ]


def test_far_window_is_reached_without_walking_every_period() -> None:
    assert dates({"frequency": "daily"}, "1990-01-01", "2026-12-20", "2026-12-21") == [
        "2026-12-20",
        "2026-12-21",
    ]
    assert (
        dates({"frequency": "monthly", "month_day": 31}, "2026-02-01", "2026-02-01", "2026-02-28")
        == []
    )


def test_local_wall_time_survives_daylight_saving() -> None:
    paris = ZoneInfo("Europe/Paris")
    rule = parse_recurrence({"frequency": "weekly"})
    days = list(occurrence_dates(rule, date(2026, 3, 23), date(2026, 3, 23), date(2026, 4, 1)))
    instants = [localize(day, time(9, 30), paris) for day in days]
    assert [i.strftime("%H:%M%z") for i in instants] == ["09:30+0100", "09:30+0200"]


@pytest.mark.parametrize(
    "rule",
    [
        {"frequency": "hourly"},
        {"frequency": "weekly", "interval": 0},
        {"frequency": "weekly", "weekdays": ["xx"]},
        {"frequency": "monthly", "ordinal": -1},
        {"frequency": "monthly", "ordinal": 1, "weekdays": ["mo"], "month_day": 3},
        {"frequency": "monthly", "month_day": 0},
        {"frequency": "daily", "until": "mañana"},
    ],
)
def test_unreadable_rules_raise_for_callers_to_skip(rule: dict) -> None:
    with pytest.raises(RecurrenceError):
        parse_recurrence(rule)


def test_iso_offsets() -> None:
    assert parse_offset("-PT15M") == Offset(-1, seconds=900)
    assert parse_offset("-P1DT2H") == Offset(-1, days=1, seconds=7200)
    assert parse_offset("PT0S") == Offset(1)
    assert parse_offset("P1W") == Offset(1, days=7)
    assert parse_offset("-P1M") == Offset(-1, months=1)
    assert parse_offset("P1Y2M") == Offset(1, months=14)
    for bad in ("15m", "-P", "PT", "P1H", "-PT1D", "PT1Y", "P1MT"):
        with pytest.raises(RecurrenceError):
            parse_offset(bad)


def test_nominal_offsets_move_the_local_calendar_and_keep_the_wall_time() -> None:
    """Months clamp to the month end; days keep 09:00 across DST; hours are exact."""
    paris = ZoneInfo("Europe/Paris")
    at = datetime(2027, 3, 31, 9, 0, tzinfo=paris)
    assert apply_offset(at, parse_offset("-P1M"), paris) == datetime(
        2027, 2, 28, 9, 0, tzinfo=paris
    )
    leap = datetime(2028, 3, 31, 9, 0, tzinfo=paris)
    assert apply_offset(leap, parse_offset("-P1M"), paris).date() == date(2028, 2, 29)
    assert apply_offset(at, parse_offset("-P1Y"), paris) == datetime(
        2026, 3, 31, 9, 0, tzinfo=paris
    )
    # 28 March 2027 is the DST change in Paris: one day before 29 March 09:00 is 28 March 09:00.
    after = datetime(2027, 3, 29, 9, 0, tzinfo=paris)
    day_before = apply_offset(after, parse_offset("-P1D"), paris)
    assert day_before.astimezone(paris).hour == 9
    assert after - apply_offset(after, parse_offset("-PT24H"), paris) == timedelta(hours=24)
    assert apply_offset(at, parse_offset("-P1MT1H"), paris) == datetime(
        2027, 2, 28, 8, 0, tzinfo=paris
    )
