"""Deterministic Calendar v0 projections over canonical Odyssey Markdown."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from functools import partial
from typing import Any
from zoneinfo import ZoneInfo

from odyssey_core.atomic_facts import AtomicFactError, capture_heading_date, parse_atomic_facts
from odyssey_core.note_queries import NoteBodyBlock, NotesQueryError, NotesQueryService, NoteSummary
from odyssey_core.note_series import NoteSeries, note_series
from odyssey_core.notes import NoteFormatError, NoteValidationError, parse_note, validate_note
from odyssey_core.storage import NoteUnavailableError, VaultRepository
from odyssey_core.temporal import (
    CALENDAR_DAY_TYPE,
    CalendarDayRepository,
    TemporalValueError,
    calendar_day_id,
    calendar_day_link_dates,
    normalize_iso_date,
)
from odyssey_core.temporal_engine import (
    Recurrence,
    RecurrenceError,
    parse_recurrence,
)

_MONTH = re.compile(r"^(\d{4})-(\d{2})$")
_LEVEL_ONE_HEADING = re.compile(r"^#\s+")


OVERDUE_LOOKBACK = timedelta(days=31)  # missed occurrences older than this are not listed
SERIES_HORIZON = timedelta(days=400)  # next occurrence search (covers yearly series)


class CalendarQueryError(RuntimeError):
    """Indicate that a Calendar projection cannot be grounded safely."""


@dataclass(frozen=True, slots=True)
class CalendarMonthDay:
    date: str
    materialized: bool
    has_content: bool
    captured_fact_count: int
    reference_count: int
    previews: tuple[NoteBodyBlock, ...] = ()
    preview_total: int = 0


@dataclass(frozen=True, slots=True)
class CalendarMonth:
    month: str
    days: tuple[CalendarMonthDay, ...]


@dataclass(frozen=True, slots=True)
class CalendarCapture:
    source: NoteSummary
    facts: tuple[NoteBodyBlock, ...]
    mutation: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class CalendarReference:
    source: NoteSummary
    blocks: tuple[NoteBodyBlock, ...]
    mutation: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class CalendarDayView:
    date: str
    materialized: bool
    content: tuple[NoteBodyBlock, ...]
    captures: tuple[CalendarCapture, ...]
    references: tuple[CalendarReference, ...]
    mutation: dict[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class _ScannedNote:
    id: str
    type: str
    calendar_date: str | None
    body: str
    capture_counts: dict[str, int]
    explicit_dates: tuple[str, ...]
    metadata: Mapping[str, Any]


@dataclass(frozen=True, slots=True)
class CalendarScheduleItem:
    """One note placed in the agenda by a schema-declared Calendar role."""

    note_id: str
    note_type: str
    name: str
    role: str  # occurrence, planned, deadline or target
    start_time: str | None = None
    end_time: str | None = None
    recurring: bool = False
    occurrence_date: str | None = None  # base date of a series occurrence
    completed: bool = False  # this occurrence is in the note's completed_occurrences


@dataclass(frozen=True, slots=True)
class CalendarActionableItem:
    """An open actionable note (status role with declared open values) and its timing."""

    note_id: str
    note_type: str
    name: str
    status: str
    deadline: str | None  # local "YYYY-MM-DD" or "YYYY-MM-DD HH:MM"
    target_date: str | None
    planned_start: str | None
    overdue: bool
    recurring: bool = False
    occurrence_date: str | None = None  # base date of a series occurrence
    completion_property: str | None = None  # property recording completed occurrences


@dataclass(frozen=True, slots=True)
class CalendarActionable:
    """Open actionable notes split into overdue and the rest, at one instant and timezone."""

    now: str
    timezone: str
    overdue: tuple[CalendarActionableItem, ...]
    open: tuple[CalendarActionableItem, ...]


@dataclass(frozen=True, slots=True)
class CalendarScheduleDay:
    """Agenda items of one local date: all-day first, then timed by start."""

    date: str
    all_day: tuple[CalendarScheduleItem, ...]
    timed: tuple[CalendarScheduleItem, ...]


@dataclass(frozen=True, slots=True)
class CalendarSchedule:
    """A consecutive 1/3/7-day agenda window in the user's timezone."""

    start_date: str
    day_count: int
    timezone: str
    days: tuple[CalendarScheduleDay, ...]


def _recurrence(meta: Mapping[str, Any], mapping: Mapping[str, str]) -> Recurrence | None:
    """Decode a note's series from its recurrence-role properties; unreadable means none."""
    if meta.get(mapping.get("recurrence_frequency", "")) is None:
        return None
    fields = {
        role.removeprefix("recurrence_"): meta.get(property_id)
        for role, property_id in mapping.items()
        if role.startswith("recurrence_")
    }
    try:
        return parse_recurrence(fields)
    except RecurrenceError:
        return None


def normalize_month(value: str) -> str:
    """Return one exact YYYY-MM calendar month."""
    if not isinstance(value, str) or _MONTH.fullmatch(value) is None:
        raise CalendarQueryError("Calendar month must use YYYY-MM")
    try:
        parsed = date.fromisoformat(f"{value}-01")
    except ValueError as error:
        raise CalendarQueryError("Calendar month is invalid") from error
    if parsed.strftime("%Y-%m") != value:
        raise CalendarQueryError("Calendar month must be canonical")
    return value


def _month_dates(value: str) -> tuple[str, ...]:
    month = normalize_month(value)
    current = date.fromisoformat(f"{month}-01")
    result: list[str] = []
    while current.strftime("%Y-%m") == month:
        result.append(current.isoformat())
        current += timedelta(days=1)
    return tuple(result)


def _capture_counts(body: str) -> dict[str, int]:
    """Count visible list-item facts under supported Added headings."""
    counts: dict[str, int] = {}
    current: str | None = None
    for raw in body.splitlines():
        line = raw.strip()
        detected = capture_heading_date(line)
        if detected is not None:
            current = detected
            counts.setdefault(current, 0)
            continue
        if _LEVEL_ONE_HEADING.match(line):
            current = None
            continue
        if current is not None and line.startswith("- ") and line[2:].strip():
            counts[current] = counts.get(current, 0) + 1
    return counts


def _without_capture_headings(body: str) -> str:
    """Remove only Added heading lines so their chronology links are not semantic references."""
    return "\n".join(raw for raw in body.splitlines() if capture_heading_date(raw.strip()) is None)


def _visible_heading_date(block: NoteBodyBlock) -> str | None:
    if block.kind != "heading":
        return None
    text = "".join(segment.text for segment in block.segments).strip()
    match = re.fullmatch(r"Added (\d{2})-(\d{2})-(\d{4})", text)
    if match is None:
        return None
    day, month, year = (int(part) for part in match.groups())
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _capture_blocks(
    blocks: tuple[NoteBodyBlock, ...], target_date: str
) -> tuple[NoteBodyBlock, ...]:
    result: list[NoteBodyBlock] = []
    current: str | None = None
    for block in blocks:
        heading_date = _visible_heading_date(block)
        if block.kind == "heading":
            current = heading_date
            continue
        if current == target_date and block.kind == "list_item":
            result.append(block)
    return tuple(result)


def _reference_blocks(
    blocks: tuple[NoteBodyBlock, ...], target_id: str
) -> tuple[NoteBodyBlock, ...]:
    return tuple(
        block
        for block in blocks
        if block.kind != "heading"
        and (
            any(segment.target_id == target_id for segment in block.segments)
            or any(chip.get("target_id") == target_id for chip in block.reference_chips)
        )
    )


class CalendarQueryService:
    """Project virtual/materialized Calendar Days without giving the browser Markdown authority."""

    def __init__(
        self,
        repository: VaultRepository,
        schema: dict[str, Any],
        notes_service: NotesQueryService,
    ) -> None:
        self.repository = repository
        self.schema = schema
        self.notes_service = notes_service

    def _scan(self) -> tuple[_ScannedNote, ...]:
        scanned: list[_ScannedNote] = []
        for path in self.repository.list_markdown_paths():
            try:
                note = parse_note(self.repository.read_text(path))
                validate_note(note, self.schema)
            except (NoteUnavailableError, NoteFormatError, NoteValidationError, OSError) as error:
                raise CalendarQueryError(
                    "Calendar cannot inspect invalid canonical state"
                ) from error
            if note.metadata.get("deleted") is True:
                continue
            body = note.content
            try:
                explicit_dates = calendar_day_link_dates(_without_capture_headings(body))
                try:
                    facts = parse_atomic_facts(body)
                except AtomicFactError:
                    facts = ()
                metadata_dates = (
                    normalize_iso_date(ref.target_id[5:])
                    for fact in facts
                    for ref in fact.references
                    if ref.target_id is not None and ref.target_id.startswith("date:")
                )
                explicit_dates = tuple(dict.fromkeys((*explicit_dates, *metadata_dates)))
            except TemporalValueError as error:
                raise CalendarQueryError("Calendar encountered an invalid temporal link") from error
            note_type = str(note.metadata["type"])
            scanned.append(
                _ScannedNote(
                    id=str(note.metadata["id"]),
                    type=note_type,
                    calendar_date=(
                        str(note.metadata["date"])
                        if note_type == CALENDAR_DAY_TYPE and note.metadata.get("date") is not None
                        else None
                    ),
                    body=body,
                    capture_counts=_capture_counts(body),
                    explicit_dates=explicit_dates,
                    metadata=note.metadata,
                )
            )
        return tuple(scanned)

    def calendar_roles(self) -> dict[str, dict[str, str]]:
        """Return ``{type: {calendar_role: property_id}}`` declared by the active schema."""
        roles: dict[str, dict[str, str]] = {}
        for note_type in self.schema.get("types", ()):
            for prop in note_type.get("properties", ()):
                role = prop.get("calendar_role")
                if isinstance(role, str):
                    roles.setdefault(note_type["id"], {})[role] = prop["id"]
        return roles

    def note_metadata(self) -> dict[str, Mapping[str, Any]]:
        """Return active notes' canonical metadata by stable id (one vault scan)."""
        return {note.id: note.metadata for note in self._scan()}

    def schedule(self, start_date: str, day_count: int, timezone: str) -> CalendarSchedule:
        """Return the agenda window from schema-declared Calendar roles (deterministic).

        Timed values carry an explicit offset (Core requires it on write) and are shown in the
        user's timezone. A value that cannot be read is left out of the agenda instead of
        failing the whole view; nothing is inferred from note text.
        """
        try:
            start = date.fromisoformat(normalize_iso_date(start_date))
        except (TemporalValueError, ValueError) as error:
            raise CalendarQueryError("Calendar schedule start date is invalid") from error
        if day_count not in {1, 3, 7}:
            raise CalendarQueryError("Calendar schedule day count is unsupported")
        try:
            zone = ZoneInfo(timezone)
        except (KeyError, ValueError) as error:
            raise CalendarQueryError("Calendar schedule timezone is invalid") from error
        dates = tuple(start + timedelta(days=offset) for offset in range(day_count))
        window = {day: {"all_day": [], "timed": []} for day in dates}
        roles: dict[str, dict[str, str]] = {}
        hidden: dict[str, tuple[str, frozenset[str]]] = {}
        for note_type in self.schema.get("types", ()):
            for prop in note_type.get("properties", ()):
                role = prop.get("calendar_role")
                if not isinstance(role, str):
                    continue
                roles.setdefault(note_type["id"], {})[role] = prop["id"]
                if role == "status":
                    hidden[note_type["id"]] = (
                        prop["id"],
                        frozenset(prop.get("calendar_hidden_values", ())),
                    )

        def local(value: Any) -> datetime | None:
            if not isinstance(value, str) or "T" not in value:
                return None
            try:
                instant = datetime.fromisoformat(value)
            except ValueError:
                return None
            if instant.tzinfo is None or instant.utcoffset() is None:
                return None
            return instant.astimezone(zone)

        def day_of(value: Any) -> date | None:
            if not isinstance(value, str) or "T" in value:
                return None
            try:
                return date.fromisoformat(normalize_iso_date(value))
            except (TemporalValueError, ValueError):
                return None

        def add(day: date, bucket: str, item: CalendarScheduleItem) -> None:
            if day in window:
                window[day][bucket].append(item)

        for note in self._scan():
            mapping = roles.get(note.type)
            if not mapping:
                continue
            meta = note.metadata
            status = hidden.get(note.type)
            if status is not None and meta.get(status[0]) in status[1]:
                continue
            name = str(meta.get("name") or note.id)
            series = note_series(meta, mapping, zone)
            for occurrence in series.occurrences(dates[0], dates[-1]):
                self._place_occurrence(
                    add,
                    partial(
                        CalendarScheduleItem,
                        note.id,
                        note.type,
                        name,
                        recurring=series.recurring,
                        occurrence_date=occurrence.isoformat() if series.recurring else None,
                        completed=series.recurring and occurrence in series.completed,
                    ),
                    meta,
                    mapping,
                    series,
                    occurrence,
                    zone,
                    dates,
                )

        role_order = {"occurrence": 0, "deadline": 1, "target": 2, "planned": 3}
        return CalendarSchedule(
            start.isoformat(),
            day_count,
            timezone,
            tuple(
                CalendarScheduleDay(
                    day.isoformat(),
                    tuple(
                        sorted(
                            window[day]["all_day"],
                            key=lambda x: (role_order[x.role], x.name.casefold(), x.note_id),
                        )
                    ),
                    tuple(
                        sorted(
                            window[day]["timed"],
                            key=lambda x: (x.start_time or "", x.name.casefold(), x.note_id),
                        )
                    ),
                )
                for day in dates
            ),
        )

    @staticmethod
    def _place_occurrence(
        add: Any,
        item: Any,
        meta: Mapping[str, Any],
        mapping: Mapping[str, str],
        series: NoteSeries,
        occurrence: date,
        zone: ZoneInfo,
        dates: tuple[date, ...],
    ) -> None:
        """Place one occurrence's occurrence, planned, deadline and target values."""

        def at(role: str) -> datetime | None:
            value = series.shift(meta.get(mapping.get(role, "")), occurrence)
            return value.astimezone(zone) if isinstance(value, datetime) else None

        def day(role: str) -> date | None:
            value = series.shift(meta.get(mapping.get(role, "")), occurrence)
            return value if isinstance(value, date) and not isinstance(value, datetime) else None

        # The note's own occurrence (start/end date or instant).
        first_at, last_at = at("occurrence_start_time"), at("occurrence_end_time")
        if first_at is not None and last_at is not None and last_at <= first_at:
            last_at = None
        first_day = first_at.date() if first_at else day("occurrence_start_date")
        if first_day is not None:
            end_day = day("occurrence_end_date")
            last_day = last_at.date() if last_at else max(end_day or first_day, first_day)
            for current in dates:
                if not first_day <= current <= last_day:
                    continue
                if first_at is None:
                    add(current, "all_day", item("occurrence"))
                    continue
                begin = first_at.strftime("%H:%M") if current == first_day else "00:00"
                finish = last_at.strftime("%H:%M") if last_at and current == last_day else None
                add(current, "timed", item("occurrence", begin, finish))
        # Planned work, deadline and target of an actionable note.
        planned, planned_end = at("planned_start"), at("planned_end")
        if planned is not None:
            finish = (
                planned_end.strftime("%H:%M")
                if planned_end and planned_end.date() == planned.date() and planned_end > planned
                else None
            )
            add(planned.date(), "timed", item("planned", planned.strftime("%H:%M"), finish))
        deadline_at = at("deadline")
        deadline_day = deadline_at.date() if deadline_at else day("deadline")
        if deadline_at is not None and deadline_at != planned:
            add(deadline_at.date(), "timed", item("deadline", deadline_at.strftime("%H:%M")))
        elif deadline_at is None and deadline_day is not None:
            add(deadline_day, "all_day", item("deadline"))
        target_day = day("target")
        if target_day is not None and target_day not in {
            planned.date() if planned else None,
            deadline_day,
        }:
            add(target_day, "all_day", item("target"))

    def actionable(self, now: datetime, timezone: str) -> CalendarActionable:
        """Return open actionable notes; overdue means an open deadline before ``now``.

        Open status values are declared by the schema (``calendar_open_values``), not by code.
        A deadline that cannot be read is shown as absent instead of failing the list.
        """
        try:
            zone = ZoneInfo(timezone)
        except (KeyError, ValueError) as error:
            raise CalendarQueryError("Calendar timezone is invalid") from error
        if now.utcoffset() is None:
            raise CalendarQueryError("Calendar current time must be offset-aware")
        current = now.astimezone(zone)
        roles: dict[str, dict[str, str]] = {}
        open_values: dict[str, frozenset[str]] = {}
        for note_type in self.schema.get("types", ()):
            for prop in note_type.get("properties", ()):
                role = prop.get("calendar_role")
                if isinstance(role, str):
                    roles.setdefault(note_type["id"], {})[role] = prop["id"]
                if role == "status" and prop.get("calendar_open_values"):
                    open_values[note_type["id"]] = frozenset(prop["calendar_open_values"])
        overdue: list[tuple[tuple[Any, ...], CalendarActionableItem]] = []
        pending: list[tuple[tuple[Any, ...], CalendarActionableItem]] = []
        for note in self._scan():
            values = open_values.get(note.type)
            if values is None:
                continue
            meta, mapping = note.metadata, roles[note.type]
            status = meta.get(mapping["status"])
            if status not in values:
                continue
            name = str(meta.get("name") or note.id)
            series = note_series(meta, mapping, zone)
            if series.recurring:
                # One series: each missed occurrence of the last month is overdue on its own;
                # the next one not completed is open. Completing one does not close the series.
                today = current.date()
                occurrences = series.occurrences(today - OVERDUE_LOOKBACK, today + SERIES_HORIZON)
                for occurrence in occurrences:
                    if occurrence in series.completed:
                        continue
                    entry = self._actionable_item(
                        note, name, status, meta, mapping, series, occurrence, zone, current
                    )
                    late_since = entry[1].deadline and entry[1].overdue
                    if late_since:
                        if occurrence >= today - OVERDUE_LOOKBACK:
                            overdue.append(entry)
                        continue
                    if occurrence >= today or entry[1].deadline is not None:
                        pending.append(entry)
                        break
                continue
            key, item = self._actionable_item(
                note, name, status, meta, mapping, series, series.base_day, zone, current
            )
            (overdue if item.overdue else pending).append((key, item))
        return CalendarActionable(
            current.isoformat(),
            timezone,
            tuple(item for _key, item in sorted(overdue, key=lambda pair: pair[0])),
            tuple(item for _key, item in sorted(pending, key=lambda pair: pair[0])),
        )

    @staticmethod
    def _actionable_item(
        note: Any,
        name: str,
        status: Any,
        meta: Mapping[str, Any],
        mapping: Mapping[str, str],
        series: NoteSeries,
        occurrence: date | None,
        zone: ZoneInfo,
        current: datetime,
    ) -> tuple[tuple[Any, ...], CalendarActionableItem]:
        """Timing of one actionable note or series occurrence, with its sort key."""

        def value(role: str) -> Any:
            raw = meta.get(mapping.get(role, ""))
            return series.shift(raw, occurrence) if occurrence is not None else None

        deadline = value("deadline")
        planned = value("planned_start")
        target = value("target")
        if isinstance(deadline, datetime):
            deadline_text = deadline.astimezone(zone).strftime("%Y-%m-%d %H:%M")
            late = deadline < current
        elif isinstance(deadline, date):
            deadline_text, late = deadline.isoformat(), deadline < current.date()
        else:
            deadline_text, late = None, False
        planned_text = (
            planned.astimezone(zone).strftime("%Y-%m-%d %H:%M")
            if isinstance(planned, datetime)
            else None
        )
        target_text = (
            target.isoformat()
            if isinstance(target, date) and not isinstance(target, datetime)
            else None
        )
        item = CalendarActionableItem(
            note.id,
            note.type,
            name,
            str(status),
            deadline_text,
            target_text,
            planned_text,
            late,
            recurring=series.recurring,
            occurrence_date=occurrence.isoformat() if series.recurring and occurrence else None,
            completion_property=mapping.get("completed_occurrences") if series.recurring else None,
        )
        when = deadline_text or target_text or planned_text
        return (when is None, when or "", name.casefold(), note.id), item

    def month(self, value: str) -> CalendarMonth:
        """Return month indicators and bounded previews from one grouped note-detail read."""
        month = normalize_month(value)
        dates = _month_dates(month)
        state = {
            value: {
                "materialized": False,
                "has_content": False,
                "captured_fact_count": 0,
                "reference_count": 0,
            }
            for value in dates
        }
        scanned = self._scan()
        relevant: dict[str, list[_ScannedNote]] = {item: [] for item in dates}
        materialized: dict[str, _ScannedNote] = {}
        for note in scanned:
            if note.calendar_date in state:
                state[note.calendar_date]["materialized"] = True
                state[note.calendar_date]["has_content"] = bool(note.body.strip())
                materialized[note.calendar_date] = note
            for captured_date, count in note.capture_counts.items():
                if captured_date in state:
                    state[captured_date]["captured_fact_count"] += count
                    if count:
                        relevant[captured_date].append(note)
            for referenced_date in note.explicit_dates:
                if referenced_date in state:
                    state[referenced_date]["reference_count"] += 1
                    relevant[referenced_date].append(note)
        relevant = {
            day: list({note.id: note for note in notes}.values()) for day, notes in relevant.items()
        }

        detail_ids = tuple(
            dict.fromkeys(
                [note.id for note in materialized.values()]
                + [note.id for notes in relevant.values() for note in notes]
            )
        )
        try:
            details = self.notes_service.details(detail_ids) if detail_ids else {}
        except NotesQueryError as error:
            raise CalendarQueryError("Calendar month detail is unavailable") from error

        projected: list[CalendarMonthDay] = []
        for day_date in dates:
            day = self._project_day(
                day_date,
                state[day_date]["materialized"],
                details,
                relevant.get(day_date, ()),
            )
            groups = (
                tuple(block for block in day.content if block.kind != "heading"),
                tuple(
                    block
                    for capture in day.captures
                    for block in capture.facts
                    if block.kind != "heading"
                ),
                tuple(
                    block
                    for reference in day.references
                    for block in reference.blocks
                    if block.kind != "heading"
                ),
            )
            blocks = tuple(block for group in groups for block in group)
            representatives = tuple(group[0] for group in groups if group)
            remainder = list(blocks)
            for block in representatives:
                remainder.remove(block)
            previews = (*representatives, *remainder)[:3]
            projected.append(
                CalendarMonthDay(
                    date=day_date,
                    **state[day_date],
                    previews=previews,
                    preview_total=len(blocks),
                )
            )
        return CalendarMonth(
            month,
            tuple(projected),
        )

    def day(self, value: str) -> CalendarDayView:
        """Return one virtual or materialized Day split into the approved semantic categories."""
        try:
            normalized = normalize_iso_date(value)
            resolved = CalendarDayRepository(self.repository, self.schema).resolve(normalized)
        except (TemporalValueError, RuntimeError, ValueError) as error:
            raise CalendarQueryError("Calendar day is unavailable") from error
        target_id = calendar_day_id(normalized)
        scanned = self._scan()
        related = tuple(
            note
            for note in scanned
            if note.capture_counts.get(normalized, 0) > 0 or normalized in note.explicit_dates
        )
        detail_ids = tuple(
            dict.fromkeys(
                ([target_id] if resolved.materialized else []) + [note.id for note in related]
            )
        )
        try:
            details = self.notes_service.details(detail_ids) if detail_ids else {}
        except NotesQueryError as error:
            if resolved.materialized:
                raise CalendarQueryError("Calendar day detail is unavailable") from error
            raise CalendarQueryError("Calendar related note is unavailable") from error
        return self._project_day(normalized, resolved.materialized, details, related)

    def _project_day(
        self,
        normalized: str,
        materialized: bool,
        details: dict[str, Any],
        related: tuple[_ScannedNote, ...] | list[_ScannedNote],
    ) -> CalendarDayView:
        """Project one day from already scanned notes and one grouped details result."""
        target_id = calendar_day_id(normalized)
        content: tuple[NoteBodyBlock, ...] = ()
        if materialized:
            content = details[target_id].body_blocks

        captures: list[CalendarCapture] = []
        references: list[CalendarReference] = []
        for note in related:
            relevant_capture = note.capture_counts.get(normalized, 0) > 0
            relevant_reference = normalized in note.explicit_dates
            detail = details[note.id]
            if relevant_capture:
                facts = _capture_blocks(detail.body_blocks, normalized)
                if facts:
                    captures.append(
                        CalendarCapture(
                            detail.note,
                            facts,
                            {"revision": detail.revision, "source_hash": detail.source_hash},
                        )
                    )
            if relevant_reference:
                blocks = _reference_blocks(detail.body_blocks, target_id)
                if blocks:
                    references.append(
                        CalendarReference(
                            detail.note,
                            blocks,
                            {"revision": detail.revision, "source_hash": detail.source_hash},
                        )
                    )

        def summary_key(summary: NoteSummary) -> tuple[str, str]:
            return (summary.name.casefold(), summary.id)

        captures.sort(key=lambda item: summary_key(item.source))
        references.sort(key=lambda item: summary_key(item.source))
        return CalendarDayView(
            normalized,
            materialized,
            content,
            tuple(captures),
            tuple(references),
            {"revision": details[target_id].revision, "source_hash": details[target_id].source_hash}
            if materialized
            else None,
        )
