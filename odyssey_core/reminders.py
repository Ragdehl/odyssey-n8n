"""Persistent operational reminders: not notes, not Tasks.

A reminder is anchored either to an absolute instant (optionally repeating with the shared
recurrence engine) or to a temporal property of a note (its date, instant or series), and
fires once per anchor occurrence and offset (``-PT15M``, ``-P1D``, ``PT0S``). A note anchor is
resolved at projection time, so changing the note's date reschedules the reminder without
editing it. Delivery state (delivered, dismissed, snoozed) is kept per fire, apart from
knowledge, so restarts and retries never fire the same occurrence twice.

Checks here are technical (shapes, ISO values, timezone names); meaning is decided upstream.
"""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from odyssey_core.note_series import TEMPORAL_ROLES, note_series
from odyssey_core.temporal_engine import (
    RecurrenceError,
    apply_offset,
    localize,
    occurrence_dates,
    parse_day,
    parse_instant,
    parse_offset,
    parse_recurrence,
)

STATUSES = ("active", "cancelled")
FIRE_STATES = ("delivered", "dismissed", "snoozed")
_LOOKBACK = timedelta(days=7)


class ReminderError(ValueError):
    """Raised for technically invalid reminder input or a stale revision."""


@dataclass(frozen=True, slots=True)
class ReminderFire:
    """One due or upcoming notification of a reminder occurrence."""

    reminder_id: str
    key: str
    fire_at: datetime
    anchor_at: datetime
    text: str
    links: tuple[str, ...]
    snoozed: bool


def _now_text(now: datetime) -> str:
    return now.astimezone(UTC).isoformat()


def _zone(name: Any) -> ZoneInfo:
    if not isinstance(name, str):
        raise ReminderError("reminder timezone is invalid")
    try:
        return ZoneInfo(name)
    except (KeyError, ValueError) as error:
        raise ReminderError("reminder timezone is invalid") from error


def _wall(value: Any) -> time | None:
    if value is None:
        return None
    if not isinstance(value, str) or len(value) != 5:
        raise ReminderError("reminder time must be HH:MM")
    try:
        return time.fromisoformat(value)
    except ValueError as error:
        raise ReminderError("reminder time must be HH:MM") from error


def normalize_spec(spec: Mapping[str, Any]) -> dict[str, Any]:
    """Return the stored shape of a reminder, rejecting only technically unusable input."""
    text = spec.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ReminderError("reminder text is required")
    _zone(spec.get("timezone"))
    anchor = spec.get("anchor")
    if not isinstance(anchor, Mapping):
        raise ReminderError("reminder anchor is required")
    kind = anchor.get("kind")
    if kind == "absolute":
        if parse_instant(anchor.get("at")) is None:
            raise ReminderError("absolute anchor needs an offset-aware instant")
        stored_anchor: dict[str, Any] = {"kind": "absolute", "at": anchor["at"]}
    elif kind == "note":
        note_id, prop = anchor.get("note_id"), anchor.get("property")
        if not isinstance(note_id, str) or not note_id or not isinstance(prop, str) or not prop:
            raise ReminderError("note anchor needs note_id and property")
        _wall(anchor.get("time"))
        stored_anchor = {
            "kind": "note",
            "note_id": note_id,
            "property": prop,
            "time": anchor.get("time"),
        }
    else:
        raise ReminderError("reminder anchor kind is unsupported")
    offsets = spec.get("offsets")
    if isinstance(offsets, str) or not isinstance(offsets, Sequence) or not offsets:
        raise ReminderError("reminder needs at least one offset")
    try:
        for offset in offsets:
            parse_offset(offset)
    except RecurrenceError as error:
        raise ReminderError(str(error)) from error
    recurrence = spec.get("recurrence")
    if recurrence is not None:
        if not isinstance(recurrence, Mapping):
            raise ReminderError("reminder recurrence must be an object")
        try:
            parse_recurrence(recurrence)
        except RecurrenceError as error:
            raise ReminderError(str(error)) from error
        recurrence = dict(recurrence)
    links = spec.get("links") or []
    if isinstance(links, str) or not isinstance(links, Sequence):
        raise ReminderError("reminder links must be a list of note ids")
    if any(not isinstance(link, str) or not link for link in links):
        raise ReminderError("reminder links must be a list of note ids")
    stored = {
        "text": text.strip(),
        "timezone": spec["timezone"],
        "anchor": stored_anchor,
        "offsets": list(dict.fromkeys(offsets)),
        "recurrence": recurrence,
        "links": list(dict.fromkeys(links)),
    }
    pending = normalize_pending_links(spec.get("pending_links"))
    if pending:
        stored["pending_links"] = pending
    return stored


def normalize_pending_links(value: Any) -> list[dict[str, Any]]:
    """Pending references a reminder is about: the mention and its candidates, never a link.

    Kept until the user confirms a candidate (which becomes a link) or dismisses it; Core never
    chooses one. Only the shape is checked.
    """
    if value in (None, []):
        return []
    if isinstance(value, (str, Mapping)) or not isinstance(value, Sequence):
        raise ReminderError("reminder pending_links must be a list")
    result = []
    for item in value:
        mention = item.get("mention") if isinstance(item, Mapping) else None
        candidates = item.get("candidate_ids", []) if isinstance(item, Mapping) else None
        if (
            not isinstance(mention, str)
            or not mention.strip()
            or isinstance(candidates, str)
            or not isinstance(candidates, Sequence)
            or any(not isinstance(c, str) or not c for c in candidates)
        ):
            raise ReminderError("reminder pending_links need a mention and candidate note ids")
        row = {"mention": mention.strip(), "candidate_ids": list(dict.fromkeys(candidates))}
        # The request whose message produced the mention (operational, 26/12/2026): the
        # evidence Hermes reads when the person creates the note from it later.
        origin = item.get("request_id")
        if isinstance(origin, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", origin):
            row["request_id"] = origin
        result.append(row)
    return result


class ReminderStore:
    """SQLite persistence of reminders and their per-fire delivery state."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        setup = sqlite3.connect(self.path, timeout=30)
        try:
            setup.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS reminders (
                    workspace TEXT NOT NULL,
                    id TEXT NOT NULL,
                    spec TEXT NOT NULL,
                    status TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    created_by TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (workspace, id)
                );
                CREATE TABLE IF NOT EXISTS reminder_fires (
                    workspace TEXT NOT NULL,
                    reminder_id TEXT NOT NULL,
                    fire_key TEXT NOT NULL,
                    state TEXT NOT NULL,
                    snoozed_until TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY (workspace, reminder_id, fire_key)
                );
                """
            )
        finally:
            setup.close()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")
        except BaseException:
            if db.in_transaction:
                db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "pending_links": [],
            **json.loads(row["spec"]),
            "status": row["status"],
            "revision": row["revision"],
            "created_by": row["created_by"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create(
        self,
        workspace: str,
        spec: Mapping[str, Any],
        actor: str | None,
        now: datetime,
        reminder_id: str | None = None,
    ) -> dict[str, Any]:
        """Create a reminder; an explicit existing id returns the stored one (idempotent)."""
        stored = normalize_spec(spec)
        reminder_id = reminder_id or f"rem-{uuid.uuid4().hex[:16]}"
        stamp = _now_text(now)
        with self._connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO reminders VALUES (?, ?, ?, 'active', 1, ?, ?, ?)",
                (
                    workspace,
                    reminder_id,
                    json.dumps(stored, ensure_ascii=False),
                    actor,
                    stamp,
                    stamp,
                ),
            )
            row = db.execute(
                "SELECT * FROM reminders WHERE workspace=? AND id=?", (workspace, reminder_id)
            ).fetchone()
        return self._row(row)

    def get(self, workspace: str, reminder_id: str) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM reminders WHERE workspace=? AND id=?", (workspace, reminder_id)
            ).fetchone()
        if row is None:
            raise ReminderError("reminder not found")
        return self._row(row)

    def list(self, workspace: str, status: str | None = "active") -> list[dict[str, Any]]:
        query = "SELECT * FROM reminders WHERE workspace=?"
        params: tuple[Any, ...] = (workspace,)
        if status is not None:
            query += " AND status=?"
            params += (status,)
        with self._connect() as db:
            rows = db.execute(query + " ORDER BY created_at, id", params).fetchall()
        return [self._row(row) for row in rows]

    def update(
        self,
        workspace: str,
        reminder_id: str,
        expected_revision: int,
        changes: Mapping[str, Any],
        now: datetime,
        actor: str | None = None,
    ) -> dict[str, Any]:
        """Replace editable fields (text, timezone, anchor, offsets, recurrence, links).

        ``actor`` is accepted for interface parity with ``NoteReminderStore`` (unused here).
        """
        allowed = {"text", "timezone", "anchor", "offsets", "recurrence", "links", "status"}
        allowed.add("pending_links")
        if not changes or set(changes) - allowed:
            raise ReminderError("reminder changes are invalid")
        if "status" in changes and changes["status"] not in STATUSES:
            raise ReminderError("reminder status is invalid")
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM reminders WHERE workspace=? AND id=?", (workspace, reminder_id)
            ).fetchone()
            if row is None:
                raise ReminderError("reminder not found")
            if row["revision"] != expected_revision:
                raise ReminderError("reminder changed since it was read")
            current = json.loads(row["spec"])
            merged = {**current, **{k: v for k, v in changes.items() if k != "status"}}
            stored = normalize_spec(merged)
            db.execute(
                "UPDATE reminders SET spec=?, status=?, revision=revision+1, updated_at=?"
                " WHERE workspace=? AND id=?",
                (
                    json.dumps(stored, ensure_ascii=False),
                    changes.get("status", row["status"]),
                    _now_text(now),
                    workspace,
                    reminder_id,
                ),
            )
            row = db.execute(
                "SELECT * FROM reminders WHERE workspace=? AND id=?", (workspace, reminder_id)
            ).fetchone()
        return self._row(row)

    def mark_fire(
        self,
        workspace: str,
        reminder_id: str,
        key: str,
        state: str,
        now: datetime,
        snoozed_until: datetime | None = None,
    ) -> None:
        """Record delivery state of one fire; repeating the same mark is idempotent."""
        if state not in FIRE_STATES:
            raise ReminderError("reminder fire state is invalid")
        if (state == "snoozed") != (snoozed_until is not None):
            raise ReminderError("snoozing needs an instant and only snoozing takes one")
        if snoozed_until is not None and snoozed_until.utcoffset() is None:
            raise ReminderError("snooze instant must be offset-aware")
        self.get(workspace, reminder_id)
        with self._connect() as db:
            db.execute(
                "INSERT INTO reminder_fires VALUES (?, ?, ?, ?, ?, ?)"
                " ON CONFLICT(workspace, reminder_id, fire_key) DO UPDATE SET"
                " state=excluded.state, snoozed_until=excluded.snoozed_until,"
                " updated_at=excluded.updated_at",
                (
                    workspace,
                    reminder_id,
                    key,
                    state,
                    _now_text(snoozed_until) if snoozed_until else None,
                    _now_text(now),
                ),
            )

    def fire_states(self, workspace: str) -> dict[tuple[str, str], tuple[str, str | None]]:
        with self._connect() as db:
            rows = db.execute(
                "SELECT reminder_id, fire_key, state, snoozed_until FROM reminder_fires"
                " WHERE workspace=?",
                (workspace,),
            ).fetchall()
        return {(r["reminder_id"], r["fire_key"]): (r["state"], r["snoozed_until"]) for r in rows}


NoteLookup = Callable[[str], Mapping[str, Any] | None]


def _note_anchor_instants(
    reminder: Mapping[str, Any],
    note: Mapping[str, Any],
    roles: Mapping[str, Mapping[str, str]],
    zone: ZoneInfo,
    first: date,
    last: date,
) -> list[datetime]:
    """Instants of a note anchor inside the window (empty when it cannot be resolved).

    The reminder's own recurrence repeats the anchor value (a yearly reminder on a birth
    date). Without one, an anchor on a temporal role of a note series follows that series and
    skips occurrences already completed.
    """
    anchor = reminder["anchor"]
    mapping = roles.get(str(note.get("type")), {})
    series = note_series(note, mapping, zone)
    wall = _wall(anchor.get("time"))

    def instant_of(value: Any) -> datetime | None:
        instant = parse_instant(value)
        if instant is not None:
            return instant
        day = parse_day(value)
        if day is not None and wall is not None:
            return localize(day, wall, zone)
        return None  # a date anchor without an explicit time cannot fire (no invented time)

    base = instant_of(note.get(anchor["property"]))
    if base is None:
        return []
    if reminder.get("recurrence"):
        local = base.astimezone(zone)
        rule = parse_recurrence(reminder["recurrence"])
        return [
            localize(d, local.time(), zone)
            for d in occurrence_dates(rule, local.date(), first, last)
        ]
    property_role = next((r for r, p in mapping.items() if p == anchor["property"]), None)
    if not series.recurring or property_role not in TEMPORAL_ROLES:
        return [base] if first <= base.astimezone(zone).date() <= last else []
    instants = []
    for occurrence in series.occurrences(first, last):
        if occurrence in series.completed:
            continue
        shifted = series.shift(note.get(anchor["property"]), occurrence)
        if isinstance(shifted, datetime):
            instants.append(shifted)
        elif isinstance(shifted, date) and wall is not None:
            instants.append(localize(shifted, wall, zone))
    return [i for i in instants if first <= i.astimezone(zone).date() <= last]


def project_fires(
    reminders: Sequence[Mapping[str, Any]],
    states: Mapping[tuple[str, str], tuple[str, str | None]],
    lookup: NoteLookup,
    roles: Mapping[str, Mapping[str, str]],
    now: datetime,
    until: datetime,
) -> list[ReminderFire]:
    """Return undelivered fires up to ``until`` (overdue first), honoring snoozes.

    Fires before the reminder existed, or more than a week overdue, are not raised again.
    """
    fires: list[ReminderFire] = []
    for reminder in reminders:
        if reminder.get("status") != "active":
            continue
        zone = _zone(reminder["timezone"])
        created = datetime.fromisoformat(reminder["created_at"])
        offsets = [parse_offset(item) for item in reminder["offsets"]]
        earliest = max(created, now - _LOOKBACK)
        # Anchors may sit after their fire (negative offsets): widen the anchor window.
        span_after = max((o.bound() for o in offsets if o.is_negative()), default=timedelta(0))
        span_before = max((o.bound() for o in offsets if not o.is_negative()), default=timedelta(0))
        first = (earliest - span_before).astimezone(zone).date() - timedelta(days=1)
        last = (until + span_after).astimezone(zone).date() + timedelta(days=1)
        anchor = reminder["anchor"]
        if anchor["kind"] == "absolute":
            base = parse_instant(anchor["at"])
            assert base is not None
            local = base.astimezone(zone)
            if reminder.get("recurrence"):
                rule = parse_recurrence(reminder["recurrence"])
                days = occurrence_dates(rule, local.date(), first, last)
                anchors = [localize(day, local.time(), zone) for day in days]
            else:
                anchors = [base]
        else:
            note = lookup(anchor["note_id"])
            if note is None or note.get("deleted") is True:
                continue
            anchors = _note_anchor_instants(reminder, note, roles, zone, first, last)
        for anchor_at in anchors:
            for raw, offset in zip(reminder["offsets"], offsets, strict=True):
                fire_at = apply_offset(anchor_at, offset, zone)
                key = f"{anchor_at.astimezone(UTC).isoformat()}|{raw}"
                state, snoozed_until = states.get((reminder["id"], key), (None, None))
                if state in {"delivered", "dismissed"}:
                    continue
                snoozed = state == "snoozed" and snoozed_until is not None
                due_at = datetime.fromisoformat(snoozed_until) if snoozed else fire_at
                if not snoozed and fire_at < earliest:
                    continue
                if due_at > until:
                    continue
                fires.append(
                    ReminderFire(
                        reminder["id"],
                        key,
                        due_at,
                        anchor_at,
                        reminder["text"],
                        tuple(reminder.get("links", ())),
                        snoozed,
                    )
                )
    fires.sort(key=lambda fire: (fire.fire_at, fire.reminder_id, fire.key))
    return fires
