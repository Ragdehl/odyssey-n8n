"""Series of one note from its schema-declared Calendar roles (deterministic, no AI).

A note with ``recurrence_*`` role properties is one series: each occurrence moves every
temporal role value of the note by the same number of days. The base is the first present
value among the occurrence start, planned start, deadline and target. Wall times are kept in
the series zone: the ``time_zone`` role value when it names an IANA zone, otherwise the zone
the caller views in. Per-occurrence completion is the ``completed_occurrences`` role (dates
of the base). Unreadable values are ignored rather than failing a view.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from odyssey_core.temporal_engine import (
    Recurrence,
    RecurrenceError,
    localize,
    occurrence_dates,
    parse_day,
    parse_instant,
    parse_recurrence,
)

BASE_ROLES = (
    "occurrence_start_time",
    "occurrence_start_date",
    "planned_start",
    "deadline",
    "target",
)
TEMPORAL_ROLES = (*BASE_ROLES, "occurrence_end_time", "occurrence_end_date", "planned_end")


def zone_or_none(value: Any) -> ZoneInfo | None:
    """Return the IANA zone named by ``value``, or None when it names none."""
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return ZoneInfo(value.strip())
    except (ZoneInfoNotFoundError, ValueError):
        return None


@dataclass(frozen=True, slots=True)
class NoteSeries:
    """The occurrences of one note; a note without a readable rule has one occurrence."""

    zone: ZoneInfo
    rule: Recurrence | None
    base_day: date | None
    completed: frozenset[date]
    spread: tuple[int, int]  # day distance of the note's other temporal values from the base

    @property
    def recurring(self) -> bool:
        return self.rule is not None and self.base_day is not None

    def occurrences(self, first: date, last: date) -> list[date]:
        """Occurrence base dates whose values may fall between ``first`` and ``last``."""
        if self.base_day is None:
            return []
        low, high = self.spread
        if self.rule is None:
            return [self.base_day]
        return occurrence_dates(
            self.rule,
            self.base_day,
            first - timedelta(days=high + 1),
            last - timedelta(days=low - 1),
        )

    def shift(self, value: Any, occurrence: date) -> datetime | date | None:
        """The value of one occurrence: same wall time in the series zone, moved by days."""
        instant = parse_instant(value)
        delta = (occurrence - self.base_day) if self.base_day is not None else timedelta(0)
        if instant is not None:
            if not delta:
                return instant
            local = instant.astimezone(self.zone)
            return localize(local.date() + delta, local.time(), self.zone)
        day = parse_day(value)
        return day + delta if day is not None else None


def note_series(
    meta: Mapping[str, Any], mapping: Mapping[str, str], default_zone: ZoneInfo
) -> NoteSeries:
    """Build the series of one note from its role mapping (role -> property id)."""
    zone = zone_or_none(meta.get(mapping.get("time_zone", ""))) or default_zone

    def day_of(role: str) -> date | None:
        value = meta.get(mapping.get(role, ""))
        instant = parse_instant(value)
        return instant.astimezone(zone).date() if instant is not None else parse_day(value)

    base_day = next((d for d in map(day_of, BASE_ROLES) if d is not None), None)
    rule: Recurrence | None = None
    if base_day is not None and meta.get(mapping.get("recurrence_frequency", "")) is not None:
        fields = {
            role.removeprefix("recurrence_"): meta.get(prop)
            for role, prop in mapping.items()
            if role.startswith("recurrence_")
        }
        try:
            rule = parse_recurrence(fields)
        except RecurrenceError:
            rule = None
    offsets = [(d - base_day).days for d in map(day_of, TEMPORAL_ROLES) if d and base_day]
    completed_value = meta.get(mapping.get("completed_occurrences", ""))
    completed = frozenset(
        day
        for day in (
            parse_day(item)
            for item in (completed_value if isinstance(completed_value, list) else ())
        )
        if day is not None
    )
    return NoteSeries(
        zone, rule, base_day, completed, (min(offsets, default=0), max(offsets, default=0))
    )
