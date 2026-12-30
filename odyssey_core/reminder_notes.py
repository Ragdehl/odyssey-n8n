"""Reminders as application-managed Markdown notes (type ``reminder``, ``managed_by: reminders``).

The note is the source of truth for what a reminder is: its text (the note name), status,
timezone, moment or followed note date, alerts, recurrence and the notes it is about. Delivery
state stays operational: each fire's delivered/dismissed/snoozed state lives in SQLite
(``reminder_fires``), keyed by the reminder id exactly as before, so a migrated reminder keeps
its handled fires and is never raised twice.

``NoteReminderStore`` offers the same interface as ``ReminderStore`` (create, get, list, update,
mark_fire, fire_states), so ``ReminderService``, the planners' actions, the personal agents'
bounded permissions and the web keep their contracts. Writes go through Core persistence
(validated canonical Markdown, optimistic revision), one Git history record per change and a
refresh of the affected index rows. Nothing here decides meaning.
"""

from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from odyssey_core.notes import parse_note
from odyssey_core.persistence import (
    EntityAlreadyExistsError,
    EntityRevisionMismatchError,
    create_entity,
    update_entity,
)
from odyssey_core.reminders import (
    FIRE_STATES,
    STATUSES,
    ReminderError,
    normalize_pending_links,
    normalize_spec,
)
from odyssey_core.storage import VaultRepository

REMINDER_TYPE = "reminder"
FOLDER = "reminders"
APP = "reminders"
_RECURRENCE_FIELDS = (
    ("frequency", "recurrence_frequency"),
    ("interval", "recurrence_interval"),
    ("weekdays", "recurrence_weekdays"),
    ("ordinal", "recurrence_ordinal"),
    ("month_day", "recurrence_month_day"),
    ("month", "recurrence_month"),
    ("until", "recurrence_until"),
    ("count", "recurrence_count"),
    ("exceptions", "recurrence_exceptions"),
)
_SPEC_FIELDS = (
    "reminder_status",
    "reminder_timezone",
    "remind_at",
    "anchor_note",
    "anchor_property",
    "anchor_time",
    "reminder_offsets",
    "about",
    *(field for _, field in _RECURRENCE_FIELDS),
)

# history(request_id, note_id, write) runs ``write`` inside one Git history record.
History = Callable[[str, str, Callable[[], None]], None]


def has_reminder_type(schema: Mapping[str, Any]) -> bool:
    """True when the active NoteSchema declares the Reminders-managed type."""
    return any(
        item.get("id") == REMINDER_TYPE and item.get("managed_by") == APP
        for item in schema.get("types", ())
    )


def author_provenance(actor: str | None) -> dict[str, str | None]:
    """Map the reminder author string to note provenance, losslessly.

    ``<person>/agent:<id>`` (a personal agent acting for a person) keeps both parts; a bare
    person id is that person through Reminders; anything else is an application name.
    """
    if not actor:
        return {"human": None, "app": APP}
    if "/agent:" in actor:
        human, agent = actor.split("/agent:", 1)
        return {"human": human or None, "app": f"agent:{agent}"}
    if actor == "odyssey-runtime":
        return {"human": None, "app": actor}
    return {"human": actor, "app": APP}


def author_of(provenance: Mapping[str, Any] | None) -> str | None:
    """Inverse of ``author_provenance`` (the ``created_by`` the service presents)."""
    if not isinstance(provenance, Mapping):
        return None
    human, app = provenance.get("human"), provenance.get("app")
    if isinstance(app, str) and app.startswith("agent:"):
        return f"{human}/{app}"
    if app == APP:
        return human
    return app if human is None else human


def spec_to_metadata(spec: Mapping[str, Any], status: str) -> dict[str, Any]:
    """The note metadata of a normalized reminder spec (absent optional fields are omitted)."""
    anchor = spec["anchor"]
    metadata: dict[str, Any] = {
        "name": spec["text"],
        "type": REMINDER_TYPE,
        "reminder_status": status,
        "reminder_timezone": spec["timezone"],
        "reminder_offsets": list(spec["offsets"]),
    }
    if anchor["kind"] == "absolute":
        metadata["remind_at"] = anchor["at"]
    else:
        metadata["anchor_note"] = anchor["note_id"]
        metadata["anchor_property"] = anchor["property"]
        if anchor.get("time"):
            metadata["anchor_time"] = anchor["time"]
    for key, field in _RECURRENCE_FIELDS:
        value = (spec.get("recurrence") or {}).get(key)
        if value not in (None, [], ()):
            metadata[field] = list(value) if isinstance(value, (list, tuple)) else value
    if spec.get("links"):
        metadata["about"] = list(spec["links"])
    return metadata


def metadata_to_row(metadata: Mapping[str, Any], path: str) -> dict[str, Any]:
    """The ``ReminderStore`` row of one reminder note."""
    if metadata.get("remind_at"):
        anchor: dict[str, Any] = {"kind": "absolute", "at": metadata["remind_at"]}
    else:
        anchor = {
            "kind": "note",
            "note_id": metadata.get("anchor_note"),
            "property": metadata.get("anchor_property"),
            "time": metadata.get("anchor_time"),
        }
    recurrence = {
        key: metadata[field] for key, field in _RECURRENCE_FIELDS if metadata.get(field) is not None
    }
    return {
        "id": metadata["id"],
        "text": metadata["name"],
        "timezone": metadata["reminder_timezone"],
        "anchor": anchor,
        "offsets": list(metadata.get("reminder_offsets") or ()),
        "recurrence": recurrence or None,
        "links": list(metadata.get("about") or ()),
        "pending_links": list(metadata.get(PENDING_KEY) or ()),
        "status": metadata["reminder_status"],
        "revision": metadata["revision"],
        "created_by": author_of(metadata.get("created_by")),
        "created_at": metadata["created_at"],
        "updated_at": metadata["updated_at"],
        "note_path": path,
    }


# Pending references live in the reminder note's own body, as one Odyssey marker line (the
# note stays the only source of truth; no NoteSchema field, no link or backlink to candidates).
PENDING_KEY = "_pending_links"
BODY_KEY = "_body"
_PENDING_LINE = re.compile(r"^[ \t]*<!-- odyssey:reminder-refs (.+) -->[ \t]*$", re.MULTILINE)


def parse_pending(content: str) -> list[dict[str, Any]]:
    for match in _PENDING_LINE.finditer(content or ""):
        try:
            payload = json.loads(match.group(1))
            return normalize_pending_links(payload.get("references"))
        except (ValueError, AttributeError, ReminderError):
            return []
    return []


def bind_reminder_pending(
    metadata: Mapping[str, Any], content: str, index: int, target_id: str
) -> tuple[dict[str, Any], str, dict[str, Any]]:
    """Point one pending reference of a reminder note at ``target_id`` (26/12/2026).

    The pending item leaves the body marker and the note joins ``about``; nothing else changes,
    so the reminder keeps its ID, anchor and fire state. Returns metadata, body and the pending
    item as it was (what an undo restores: the exact earlier note).
    """
    pending = parse_pending(content)
    if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(pending):
        raise ReminderError("reminder pending reference is unavailable")
    previous = pending.pop(index)
    about = list(metadata.get("about") or ())
    if target_id not in about:
        about.append(target_id)
    updated = dict(metadata)
    updated["about"] = about
    return updated, with_pending(content, pending), previous


def with_pending(content: str, pending: Sequence[Mapping[str, Any]]) -> str:
    """The body with its pending-reference marker replaced; other body text is preserved."""
    body = _PENDING_LINE.sub("", content or "").strip("\n")
    if not pending:
        return body + ("\n" if body else "")
    encoded = json.dumps({"v": 1, "references": list(pending)}, ensure_ascii=False)
    encoded = re.sub(
        r'"(?:\\.|[^"\\])*"',
        lambda m: m.group(0).replace("<", "\\u003c").replace("-", "\\u002d"),
        encoded,
    )
    marker = f"<!-- odyssey:reminder-refs {encoded} -->"
    return (body + "\n\n" if body else "") + marker + "\n"


def _ensure_folder(repository: VaultRepository) -> None:
    """Create only the fixed Reminders-owned folder, after the same containment checks as Days."""
    root = repository.root
    candidate = root / FOLDER
    try:
        resolved = candidate.resolve(strict=False)
    except (OSError, RuntimeError) as error:
        raise ReminderError("reminders folder cannot be resolved safely") from error
    if not resolved.is_relative_to(root.resolve()):
        raise ReminderError("reminders folder escapes the vault")
    if candidate.exists():
        if not candidate.is_dir():
            raise ReminderError("reminders folder path is occupied")
        return
    try:
        candidate.mkdir()
    except OSError as error:
        raise ReminderError("reminders folder cannot be created") from error


def _stamp(now: datetime) -> str:
    return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


class NoteReminderStore:
    """Reminder notes in the vault plus the operational fire store (same API as ReminderStore)."""

    def __init__(
        self,
        repository: VaultRepository,
        schema: Mapping[str, Any],
        fires_path: Path | str,
        *,
        history: History | None = None,
        refresh: Callable[[Sequence[str]], None] | None = None,
    ) -> None:
        if not has_reminder_type(schema):
            raise ReminderError("the active NoteSchema has no Reminders-managed type")
        self.repository = repository
        self.schema = dict(schema)
        self.history = history
        self.refresh = refresh
        self._lock = threading.RLock()
        self._local = threading.local()
        self.path = Path(fires_path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        setup = sqlite3.connect(self.path, timeout=30)
        try:
            setup.executescript(
                """
                PRAGMA journal_mode=WAL;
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

    # ----- notes -----
    @staticmethod
    def note_path(reminder_id: str) -> str:
        if not reminder_id or "/" in reminder_id or reminder_id.startswith("."):
            raise ReminderError("reminder id is invalid")
        return f"{FOLDER}/{reminder_id}.md"

    def _read(self, path: str) -> dict[str, Any] | None:
        try:
            note = parse_note(self.repository.read_text(path))
        except (FileNotFoundError, OSError, ValueError):
            return None
        metadata = dict(note.metadata)
        if metadata.get("type") != REMINDER_TYPE or metadata.get("deleted") is True:
            return None
        metadata[PENDING_KEY] = parse_pending(note.content)
        metadata[BODY_KEY] = note.content
        return metadata

    @contextmanager
    def within_request(self) -> Iterator[None]:
        """Writes in this thread join the caller's request (its Git record and index refresh).

        Core already holds the request's history lock and commits every affected note at the
        end, so a reminder written by a planned action must not open a second record.
        """
        previous = getattr(self._local, "deferred", False)
        self._local.deferred = True
        try:
            yield
        finally:
            self._local.deferred = previous

    def _write(self, request_id: str, note_id: str, write: Callable[[], None]) -> None:
        if getattr(self._local, "deferred", False):
            write()
            return
        if self.history is not None:
            self.history(request_id, note_id, write)
        else:
            write()
        if self.refresh is not None:
            self.refresh([note_id])

    def create(
        self,
        workspace: str,
        spec: Mapping[str, Any],
        actor: str | None,
        now: datetime,
        reminder_id: str | None = None,
    ) -> dict[str, Any]:
        """Create the reminder note; an explicit existing id returns the stored one."""
        stored = normalize_spec(spec)
        reminder_id = reminder_id or f"rem-{uuid.uuid4().hex[:16]}"
        path = self.note_path(reminder_id)
        with self._lock:
            existing = self._read(path)
            if existing is not None:
                return metadata_to_row(existing, path)
            metadata = spec_to_metadata(stored, "active")

            def write() -> None:
                _ensure_folder(self.repository)
                create_entity(
                    self.repository,
                    self.schema,
                    path=path,
                    entity_id=reminder_id,
                    metadata=metadata,
                    content=with_pending("", stored.get("pending_links", [])),
                    actor=author_provenance(actor),
                    now=_stamp(now),
                )

            try:
                self._write(f"reminder-create-{reminder_id}", reminder_id, write)
            except EntityAlreadyExistsError as error:
                raise ReminderError("reminder id already belongs to another note") from error
            return metadata_to_row(self._read(path) or {}, path)

    def get(self, workspace: str, reminder_id: str) -> dict[str, Any]:
        path = self.note_path(reminder_id)
        metadata = self._read(path)
        if metadata is None:
            raise ReminderError("reminder not found")
        return metadata_to_row(metadata, path)

    def list(self, workspace: str, status: str | None = "active") -> list[dict[str, Any]]:
        rows = []
        for path in self.repository.list_markdown_paths():
            if not path.startswith(f"{FOLDER}/"):
                continue
            metadata = self._read(path)
            if metadata is None:
                continue
            row = metadata_to_row(metadata, path)
            if status is None or row["status"] == status:
                rows.append(row)
        return sorted(rows, key=lambda row: (row["created_at"], row["id"]))

    def update(
        self,
        workspace: str,
        reminder_id: str,
        expected_revision: int,
        changes: Mapping[str, Any],
        now: datetime,
        actor: str | None = None,
    ) -> dict[str, Any]:
        """Replace editable fields (text, timezone, anchor, offsets, recurrence, links, status)."""
        allowed = {"text", "timezone", "anchor", "offsets", "recurrence", "links", "status"}
        allowed.add("pending_links")
        if not changes or set(changes) - allowed:
            raise ReminderError("reminder changes are invalid")
        if "status" in changes and changes["status"] not in STATUSES:
            raise ReminderError("reminder status is invalid")
        path = self.note_path(reminder_id)
        with self._lock:
            current_metadata = self._read(path)
            if current_metadata is None:
                raise ReminderError("reminder not found")
            current = metadata_to_row(current_metadata, path)
            if current["revision"] != expected_revision:
                raise ReminderError("reminder changed since it was read")
            merged = {**current, **{k: v for k, v in changes.items() if k != "status"}}
            stored = normalize_spec(merged)
            desired = spec_to_metadata(stored, changes.get("status", current["status"]))
            desired.pop("type")
            remove = [
                field
                for field in _SPEC_FIELDS
                if field in current_metadata and field not in desired
            ]

            def write() -> None:
                update_entity(
                    self.repository,
                    self.schema,
                    path=path,
                    expected_id=reminder_id,
                    expected_revision=expected_revision,
                    set_metadata=desired,
                    remove_metadata=remove,
                    content=with_pending(
                        str(current_metadata.get(BODY_KEY) or ""), stored.get("pending_links", [])
                    ),
                    actor=author_provenance(actor),
                    now=_stamp(now),
                )

            try:
                self._write(
                    f"reminder-update-{reminder_id}-r{expected_revision}", reminder_id, write
                )
            except EntityRevisionMismatchError as error:
                raise ReminderError("reminder changed since it was read") from error
            return self.get(workspace, reminder_id)

    # ----- operational fire state (unchanged schema and keys) -----
    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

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
                    snoozed_until.astimezone(UTC).isoformat() if snoozed_until else None,
                    now.astimezone(UTC).isoformat(),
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
