"""Deterministic recurrence and instant engine shared by Calendar, Tasks and Reminders.

Pure standard-library code (also runs inside the Android build). Semantics follow the
RFC 5545 subset Odyssey exposes:

- ``frequency``: ``daily``, ``weekly``, ``monthly`` or ``yearly``; ``interval`` defaults to 1.
- ``weekdays`` (``mo``..``su``): the days of a weekly period, or with ``ordinal`` (1..5 or
  -1..-5) the n-th such weekday of a month (``ordinal=-1, weekdays=["fr"]`` is the last Friday).
  Without ``ordinal`` a monthly/yearly rule with weekdays means every such weekday of the month.
- ``month_day``: a literal day of the month; a month without that day is skipped (day 31 in a
  30-day month, 29 February outside leap years). ``-1`` is the distinct "last day of the
  month" rule.
- ``month`` (1..12): the month of a yearly rule; defaults to the start's month.
- ``until`` (inclusive date) and ``count`` bound the series; ``exceptions`` remove dates after
  counting.

Occurrences keep the start's local wall time in their timezone, so a weekly 09:30 stays at
09:30 across daylight-saving changes (``zoneinfo`` resolves gaps/folds with ``fold=0``).
Technical decoding only: an unreadable rule raises ``RecurrenceError`` and callers skip it.
"""

from __future__ import annotations

import calendar
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any

WEEKDAYS = ("mo", "tu", "we", "th", "fr", "sa", "su")
FREQUENCIES = ("daily", "weekly", "monthly", "yearly")
_MAX_PERIODS = 100_000


class RecurrenceError(ValueError):
    """Raised when a recurrence cannot be decoded technically."""


@dataclass(frozen=True, slots=True)
class Recurrence:
    frequency: str
    interval: int = 1
    weekdays: tuple[int, ...] = ()
    ordinal: int | None = None
    month_day: int | None = None
    month: int | None = None
    until: date | None = None
    count: int | None = None
    exceptions: frozenset[date] = frozenset()


def _int(value: Any, name: str, low: int, high: int) -> int:
    if type(value) is not int or not low <= value <= high:
        raise RecurrenceError(f"recurrence {name} is out of range")
    return value


def _date(value: Any, name: str) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        raise RecurrenceError(f"recurrence {name} is not an ISO date")
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise RecurrenceError(f"recurrence {name} is not an ISO date") from error


def parse_recurrence(value: Mapping[str, Any]) -> Recurrence:
    """Decode a recurrence mapping; absent optional fields keep their RFC 5545 meaning."""
    frequency = value.get("frequency")
    if frequency not in FREQUENCIES:
        raise RecurrenceError("recurrence frequency is unsupported")
    interval = 1 if value.get("interval") is None else _int(value["interval"], "interval", 1, 1000)
    raw_days = value.get("weekdays") or ()
    if isinstance(raw_days, str) or not isinstance(raw_days, Sequence):
        raise RecurrenceError("recurrence weekdays must be a list")
    if any(day not in WEEKDAYS for day in raw_days):
        raise RecurrenceError("recurrence weekday is unknown")
    weekdays = tuple(sorted({WEEKDAYS.index(day) for day in raw_days}))
    ordinal = None if value.get("ordinal") is None else _int(value["ordinal"], "ordinal", -5, 5)
    if ordinal == 0:
        raise RecurrenceError("recurrence ordinal cannot be zero")
    month_day = (
        None if value.get("month_day") is None else _int(value["month_day"], "month_day", -1, 31)
    )
    if month_day == 0:
        raise RecurrenceError("recurrence month_day cannot be zero")
    month = None if value.get("month") is None else _int(value["month"], "month", 1, 12)
    until = None if value.get("until") is None else _date(value["until"], "until")
    count = None if value.get("count") is None else _int(value["count"], "count", 1, 10_000)
    raw_exceptions = value.get("exceptions") or ()
    if isinstance(raw_exceptions, str) or not isinstance(raw_exceptions, Sequence):
        raise RecurrenceError("recurrence exceptions must be a list")
    exceptions = set()
    for item in raw_exceptions:
        try:
            exceptions.add(_date(item, "exception"))
        except RecurrenceError:
            continue  # one unreadable exception does not hide the whole series
    if ordinal is not None and not weekdays:
        raise RecurrenceError("recurrence ordinal needs weekdays")
    if ordinal is not None and month_day is not None:
        raise RecurrenceError("recurrence ordinal and month_day are exclusive")
    return Recurrence(
        frequency,
        interval,
        weekdays,
        ordinal,
        month_day,
        month,
        until,
        count,
        frozenset(exceptions),
    )


def _month_candidates(year: int, month: int, rule: Recurrence, start: date) -> list[date]:
    last = calendar.monthrange(year, month)[1]
    if rule.weekdays and rule.frequency in {"monthly", "yearly"}:
        days = [
            date(year, month, day)
            for day in range(1, last + 1)
            if date(year, month, day).weekday() in rule.weekdays
        ]
        if rule.ordinal is None:
            return days
        chosen = []
        for weekday in rule.weekdays:
            same = [day for day in days if day.weekday() == weekday]
            index = rule.ordinal - 1 if rule.ordinal > 0 else rule.ordinal
            if -len(same) <= index < len(same):
                chosen.append(same[index])
        return sorted(chosen)
    day = rule.month_day if rule.month_day is not None else start.day
    if day == -1:
        return [date(year, month, last)]
    return [date(year, month, day)] if day <= last else []


def _period(rule: Recurrence, start: date, index: int) -> list[date]:
    step = index * rule.interval
    if rule.frequency == "daily":
        return [start + timedelta(days=step)]
    if rule.frequency == "weekly":
        monday = start - timedelta(days=start.weekday()) + timedelta(weeks=step)
        days = rule.weekdays or (start.weekday(),)
        return [monday + timedelta(days=day) for day in days]
    if rule.frequency == "monthly":
        months = start.year * 12 + start.month - 1 + step
        if months // 12 > 9999:
            return []
        return _month_candidates(months // 12, months % 12 + 1, rule, start)
    year = start.year + step
    if year > 9999:
        return []
    return _month_candidates(year, rule.month or start.month, rule, start)


def _period_start(rule: Recurrence, start: date, index: int) -> date:
    """First calendar day of a period (its candidates are never earlier)."""
    step = index * rule.interval
    if rule.frequency == "daily":
        return start + timedelta(days=step)
    if rule.frequency == "weekly":
        return start - timedelta(days=start.weekday()) + timedelta(weeks=step)
    if rule.frequency == "monthly":
        months = start.year * 12 + start.month - 1 + step
        return date(months // 12, months % 12 + 1, 1) if months // 12 <= 9999 else date.max
    year = start.year + step
    return date(year, 1, 1) if year <= 9999 else date.max


def _first_index(rule: Recurrence, start: date, window_start: date) -> int:
    """Skip whole periods before the window when no count needs the earlier ones."""
    if rule.count is not None or window_start <= start:
        return 0
    if rule.frequency == "daily":
        span = (window_start - start).days
    elif rule.frequency == "weekly":
        span = (window_start - start).days // 7
    elif rule.frequency == "monthly":
        span = (window_start.year - start.year) * 12 + window_start.month - start.month
    else:
        span = window_start.year - start.year
    return max(0, span // rule.interval - 1)


def occurrence_dates(
    rule: Recurrence, start: date, window_start: date, window_end: date
) -> Iterator[date]:
    """Yield the series' dates inside ``[window_start, window_end]`` in order."""
    seen = 0
    index = _first_index(rule, start, window_start)
    for _ in range(_MAX_PERIODS):
        if _period_start(rule, start, index) > window_end:
            return
        candidates = sorted(day for day in _period(rule, start, index) if day >= start)
        index += 1
        for day in candidates:
            if rule.until is not None and day > rule.until:
                return
            if day > window_end:
                return
            seen += 1
            if rule.count is not None and seen > rule.count:
                return
            if day >= window_start and day not in rule.exceptions:
                yield day


def localize(day: date, wall: time, zone: tzinfo) -> datetime:
    """Return the aware instant of a local wall time on ``day`` (gap/fold resolved by zoneinfo)."""
    return datetime.combine(day, wall.replace(tzinfo=None), tzinfo=zone)


def parse_instant(value: Any) -> datetime | None:
    """Return an offset-aware instant from ISO text, or None when it is not one."""
    if not isinstance(value, str) or "T" not in value:
        return None
    try:
        instant = datetime.fromisoformat(value)
    except ValueError:
        return None
    return instant if instant.utcoffset() is not None else None


def parse_day(value: Any) -> date | None:
    """Return a calendar date from ISO date text, or None."""
    if not isinstance(value, str) or "T" in value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class Offset:
    """A signed ISO 8601 duration split as RFC 5545 does.

    Years, months, weeks and days are nominal: they move the local calendar date and keep the
    wall time (one day before 09:00 stays at 09:00 across a DST change; one month before
    31 March is the last day of February). Hours, minutes and seconds are exact.
    """

    sign: int
    months: int = 0
    days: int = 0
    seconds: int = 0

    def is_negative(self) -> bool:
        return self.sign < 0 and bool(self.months or self.days or self.seconds)

    def bound(self) -> timedelta:
        """Largest absolute span this offset can cover (window sizing only)."""
        return timedelta(days=self.months * 31 + self.days + 1, seconds=self.seconds)


_NOMINAL = {"Y": (12, 0), "M": (1, 0), "W": (0, 7), "D": (0, 1)}
_EXACT = {"H": 3600, "M": 60, "S": 1}


def parse_offset(value: Any) -> Offset:
    """Decode a signed ISO 8601 duration (``-PT15M``, ``-P1D``, ``-P1M``, ``P1Y``, ``PT0S``)."""
    if not isinstance(value, str) or len(value) < 3:
        raise RecurrenceError("offset is not an ISO 8601 duration")
    sign = -1 if value.startswith("-") else 1
    text = value[1:] if value[:1] in "+-" else value
    if not text.startswith("P"):
        raise RecurrenceError("offset is not an ISO 8601 duration")
    months = days = seconds = 0
    number, in_time, used, time_used = "", False, False, False
    for char in text[1:]:
        if char == "T" and not in_time:
            in_time = True
        elif char.isdigit():
            number += char
        elif number and not in_time and char in _NOMINAL:
            months += int(number) * _NOMINAL[char][0]
            days += int(number) * _NOMINAL[char][1]
            number, used = "", True
        elif number and in_time and char in _EXACT:
            seconds += int(number) * _EXACT[char]
            number, used, time_used = "", True, True
        else:
            raise RecurrenceError("offset is not an ISO 8601 duration")
    if number or not used or (in_time and not time_used):
        raise RecurrenceError("offset is not an ISO 8601 duration")
    return Offset(sign, months, days, seconds)


def apply_offset(instant: datetime, offset: Offset, zone: tzinfo) -> datetime:
    """Move ``instant`` by ``offset``: nominal part on the local date in ``zone``, then exact."""
    local = instant.astimezone(zone)
    day = local.date()
    if offset.months:
        index = day.year * 12 + day.month - 1 + offset.sign * offset.months
        year, month = divmod(index, 12)
        month += 1
        day = date(year, month, min(day.day, calendar.monthrange(year, month)[1]))
    if offset.days:
        day += timedelta(days=offset.sign * offset.days)
    moved = localize(day, local.time(), zone) if (offset.months or offset.days) else local
    return moved + timedelta(seconds=offset.sign * offset.seconds)
