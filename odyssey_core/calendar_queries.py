"""Deterministic Calendar v0 projections over canonical Odyssey Markdown."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from odyssey_core.atomic_facts import AtomicFactError, capture_heading_date, parse_atomic_facts
from odyssey_core.note_queries import NoteBodyBlock, NotesQueryError, NotesQueryService, NoteSummary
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

_MONTH = re.compile(r"^(\d{4})-(\d{2})$")
_LEVEL_ONE_HEADING = re.compile(r"^#\s+")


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
                )
            )
        return tuple(scanned)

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
