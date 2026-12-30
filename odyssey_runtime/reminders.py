"""Runtime boundary of operational reminders (API operations over the Core store)."""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Mapping
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from odyssey_core.calendar_queries import CalendarQueryService
from odyssey_core.reminders import ReminderError, ReminderStore, normalize_spec, project_fires
from odyssey_core.request_planning import ReminderAction

_OPERATIONS = {
    "list": {"status"},
    "create": {"reminder"},
    "update": {"id", "revision", "changes"},
    "cancel": {"id", "revision"},
    "fires": {"hours"},
    "mark": {"id", "key", "state", "snooze_minutes"},
}
# Web Push device subscriptions (24/12): handled by the composition's push service, not here.
PUSH_OPERATIONS = {
    "push_key": set(),
    "push_subscribe": {"subscription", "label"},
    "push_unsubscribe": {"id"},
    "push_devices": set(),
}
OPERATIONS = frozenset(_OPERATIONS) | frozenset(PUSH_OPERATIONS)


class ReminderService:
    """Execute reminder operations for one workspace with the runtime clock."""

    def __init__(
        self,
        store: ReminderStore,
        workspace: str,
        calendar: CalendarQueryService,
        clock: Callable[[], dict[str, str]],
    ) -> None:
        self.store = store
        self.workspace = workspace
        self.calendar = calendar
        self.clock = clock

    def _now(self) -> tuple[datetime, str]:
        current = self.clock()
        return datetime.fromisoformat(current["timestamp"]), current["timezone"]

    def _present(
        self,
        reminder: Mapping[str, Any],
        notes: Mapping[str, Mapping[str, Any]],
        now: datetime,
        states: Mapping[tuple[str, str], tuple[str, str | None]] | None = None,
    ) -> dict[str, Any]:
        """Add display names and the next fire (or null when it cannot fire yet)."""
        value = dict(reminder)
        anchor = reminder["anchor"]
        if anchor["kind"] == "note":
            note = notes.get(anchor["note_id"])
            value["anchor_note_name"] = (
                str(note.get("name") or anchor["note_id"]) if note is not None else None
            )
        value["link_names"] = {
            link: str(notes[link].get("name") or link)
            for link in reminder["links"]
            if link in notes
        }
        value["pending_links"] = list(reminder.get("pending_links") or ())
        value["candidate_names"] = {
            candidate: str(notes[candidate].get("name") or candidate)
            for item in value["pending_links"]
            for candidate in item["candidate_ids"]
            if candidate in notes
        }
        # Delivered and dismissed fires are not next; a snoozed one is due when snoozed to.
        upcoming = project_fires(
            [reminder],
            self.store.fire_states(self.workspace) if states is None else states,
            notes.get,
            self.calendar.calendar_roles(),
            now,
            now + timedelta(days=400),
        )
        value["next_fire_at"] = (
            upcoming[0].fire_at.astimezone(ZoneInfo(reminder["timezone"])).isoformat()
            if upcoming
            else None
        )
        return value

    def execute(self, operation: str, payload: Mapping[str, Any], actor: str) -> dict[str, Any]:
        allowed = _OPERATIONS.get(operation)
        if allowed is None or not set(payload) <= allowed:
            raise ReminderError("reminder operation or payload is invalid")
        now, zone_name = self._now()
        if operation == "create":
            spec = payload.get("reminder")
            if not isinstance(spec, Mapping):
                raise ReminderError("reminder payload is invalid")
            spec = {"timezone": zone_name, **spec}
            created = self.store.create(self.workspace, spec, actor, now)
            return {"kind": "reminder", "reminder": self._present(created, self._notes(), now)}
        if operation in {"update", "cancel"}:
            reminder_id, revision = payload.get("id"), payload.get("revision")
            if not isinstance(reminder_id, str) or type(revision) is not int:
                raise ReminderError("reminder id and revision are required")
            changes = payload.get("changes") if operation == "update" else {"status": "cancelled"}
            if not isinstance(changes, Mapping):
                raise ReminderError("reminder changes are invalid")
            updated = self.store.update(
                self.workspace, reminder_id, revision, changes, now, actor=actor
            )
            return {"kind": "reminder", "reminder": self._present(updated, self._notes(), now)}
        if operation == "list":
            status = payload.get("status", "active")
            if status not in {"active", "cancelled", "all"}:
                raise ReminderError("reminder status filter is invalid")
            notes = self._notes()
            items = self.store.list(self.workspace, None if status == "all" else status)
            states = self.store.fire_states(self.workspace)
            presented = [self._present(item, notes, now, states) for item in items]
            # Soonest next fire first; reminders that cannot fire yet go last.
            presented.sort(
                key=lambda item: (
                    item["next_fire_at"] is None,
                    datetime.fromisoformat(item["next_fire_at"]) if item["next_fire_at"] else now,
                    item["text"].casefold(),
                    item["id"],
                )
            )
            return {"kind": "reminder_list", "timezone": zone_name, "reminders": presented}
        if operation == "fires":
            hours = payload.get("hours", 24)
            if type(hours) is not int or not 0 <= hours <= 24 * 31:
                raise ReminderError("reminder horizon is invalid")
            notes = self._notes()
            fires = project_fires(
                self.store.list(self.workspace),
                self.store.fire_states(self.workspace),
                notes.get,
                self.calendar.calendar_roles(),
                now,
                now + timedelta(hours=hours),
            )
            return {
                "kind": "reminder_fires",
                "now": now.isoformat(),
                "timezone": zone_name,
                "fires": [
                    {
                        "reminder_id": fire.reminder_id,
                        "key": fire.key,
                        "fire_at": fire.fire_at.isoformat(),
                        "anchor_at": fire.anchor_at.isoformat(),
                        "text": fire.text,
                        "links": list(fire.links),
                        "link_names": {
                            link: str(notes[link].get("name") or link)
                            for link in fire.links
                            if link in notes
                        },
                        "snoozed": fire.snoozed,
                        "due": fire.fire_at <= now,
                    }
                    for fire in fires
                ],
            }
        # mark
        reminder_id, key, state = payload.get("id"), payload.get("key"), payload.get("state")
        if not isinstance(reminder_id, str) or not isinstance(key, str):
            raise ReminderError("reminder fire is invalid")
        minutes = payload.get("snooze_minutes")
        until = None
        if state == "snoozed":
            if type(minutes) is not int or not 1 <= minutes <= 7 * 24 * 60:
                raise ReminderError("snooze minutes are invalid")
            until = now + timedelta(minutes=minutes)
        elif minutes is not None:
            raise ReminderError("only snoozing takes minutes")
        self.store.mark_fire(self.workspace, reminder_id, key, str(state), now, until)
        return {"kind": "reminder_fire_marked", "id": reminder_id, "key": key, "state": state}

    def execute_action(self, action: ReminderAction, key: str, actor: str) -> dict[str, Any]:
        """Apply one planned reminder effect; repeating the same key has no further effect."""
        now, zone_name = self._now()
        origin = key.rsplit(":", 1)[0]
        fields = dict(action.reminder)
        if fields.get("pending_links"):
            fields["pending_links"] = [
                {**item, "request_id": item.get("request_id") or origin}
                if isinstance(item, Mapping)
                else item
                for item in fields["pending_links"]
            ]
        action = replace(action, reminder=fields)
        if action.operation == "create":
            spec = {"timezone": zone_name, **action.reminder}
            digest = hashlib.sha256(f"{self.workspace}:{key}".encode()).hexdigest()[:16]
            created = self.store.create(self.workspace, spec, actor, now, f"rem-{digest}")
            return self._present(created, self._notes(), now)
        if action.operation not in {"update", "cancel"} or not action.reminder_id:
            raise ReminderError("reminder action is invalid")
        current = self.store.get(self.workspace, action.reminder_id)
        changes = {"status": "cancelled"} if action.operation == "cancel" else dict(action.reminder)
        desired = {**current, **changes}
        fields = ("text", "timezone", "anchor", "offsets", "recurrence", "links", "pending_links")
        if desired["status"] == current["status"] and all(
            normalize_spec(desired).get(field, []) == current.get(field, []) for field in fields
        ):
            return self._present(current, self._notes(), now)  # already applied (retry)
        revision = current["revision"] if action.revision is None else action.revision
        updated = self.store.update(
            self.workspace, action.reminder_id, revision, changes, now, actor=actor
        )
        return self._present(updated, self._notes(), now)

    def _notes(self) -> dict[str, Mapping[str, Any]]:
        return self.calendar.note_metadata()
