"""Runtime reminder operations over the Core store with the runtime clock."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from odyssey_core.reminder_notes import NoteReminderStore
from odyssey_core.reminders import ReminderError, ReminderStore
from odyssey_core.storage import VaultRepository
from odyssey_runtime.reminders import ReminderService


class Calendar:
    def __init__(self) -> None:
        self.notes = {
            "p-ana": {"type": "person", "name": "Ana"},
            "t1": {"type": "task", "name": "Informe", "deadline_at": "2026-12-21T18:00:00+01:00"},
        }

    def calendar_roles(self) -> dict:
        return {"task": {"deadline": "deadline_at"}}

    def note_metadata(self) -> dict:
        return self.notes


PRODUCT_SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "config/note-schema.json").read_text()
)
STORE_KIND = {"kind": "sqlite"}


@pytest.fixture(params=["sqlite", "notes"], autouse=True)
def _store_kind(request):
    """Every service test runs on the legacy SQLite store and on reminder notes (24/12)."""
    STORE_KIND["kind"] = request.param
    yield request.param


def make_store(tmp_path: Path):
    if STORE_KIND["kind"] == "sqlite":
        return ReminderStore(tmp_path / "r.sqlite3")
    (tmp_path / "vault").mkdir(exist_ok=True)
    return NoteReminderStore(
        VaultRepository(tmp_path / "vault"), PRODUCT_SCHEMA, tmp_path / "r.sqlite3"
    )


def service(tmp_path: Path, now: str = "2026-12-19T10:00:00+01:00") -> ReminderService:
    clock = {"timestamp": now, "timezone": "Europe/Paris"}
    return ReminderService(make_store(tmp_path), "ws", Calendar(), lambda: clock)


def test_create_list_fire_and_mark(tmp_path: Path) -> None:
    svc = service(tmp_path)
    created = svc.execute(
        "create",
        {
            "reminder": {
                "text": "Preguntar a Ana por su viaje",
                "anchor": {"kind": "absolute", "at": "2026-12-19T10:30:00+01:00"},
                "offsets": ["PT0S"],
                "links": ["p-ana"],
            }
        },
        "u1",
    )["reminder"]
    assert created["timezone"] == "Europe/Paris"  # the runtime zone when none is given
    assert created["link_names"] == {"p-ana": "Ana"}
    assert created["next_fire_at"] == "2026-12-19T10:30:00+01:00"
    linked = svc.execute(
        "create",
        {
            "reminder": {
                "text": "Revisar informe",
                "anchor": {"kind": "note", "note_id": "t1", "property": "deadline_at"},
                "offsets": ["-P1D", "-PT2H"],
            }
        },
        "u1",
    )["reminder"]
    assert linked["anchor_note_name"] == "Informe"
    assert [r["text"] for r in svc.execute("list", {}, "u1")["reminders"]] == [
        "Preguntar a Ana por su viaje",
        "Revisar informe",
    ]
    later = service(tmp_path, "2026-12-19T11:00:00+01:00")
    fires = later.execute("fires", {"hours": 72}, "u1")["fires"]
    assert [(f["text"], f["due"]) for f in fires] == [
        ("Preguntar a Ana por su viaje", True),
        ("Revisar informe", False),
        ("Revisar informe", False),
    ]
    later.execute(
        "mark",
        {"id": created["id"], "key": fires[0]["key"], "state": "snoozed", "snooze_minutes": 15},
        "u1",
    )
    assert later.execute("fires", {"hours": 0}, "u1")["fires"] == []
    later.execute("mark", {"id": created["id"], "key": fires[0]["key"], "state": "delivered"}, "u1")
    assert len(later.execute("fires", {"hours": 72}, "u1")["fires"]) == 2
    cancelled = later.execute("cancel", {"id": linked["id"], "revision": 1}, "u1")["reminder"]
    assert cancelled["status"] == "cancelled"
    assert later.execute("fires", {"hours": 72}, "u1")["fires"] == []


@pytest.mark.parametrize(
    ("operation", "payload"),
    [
        ("delete", {}),
        ("list", {"status": "done"}),
        ("fires", {"hours": -1}),
        ("mark", {"id": "x", "key": "k", "state": "delivered", "snooze_minutes": 5}),
        ("create", {"reminder": "texto"}),
        ("update", {"id": "x", "revision": "1", "changes": {}}),
    ],
)
def test_invalid_operations_are_rejected(tmp_path: Path, operation: str, payload: dict) -> None:
    with pytest.raises(ReminderError):
        service(tmp_path).execute(operation, payload, "u1")


def test_edge_forwards_only_known_reminder_operations() -> None:
    from odyssey_runtime.public_edge import validate_reminders

    assert validate_reminders({"operation": "fires", "hours": 24}) == {
        "operation": "fires",
        "hours": 24,
    }
    assert validate_reminders({"operation": "fires", "now": "x"}) is None
    assert validate_reminders({"operation": "drop"}) is None


def test_planned_actions_are_idempotent_per_key(tmp_path: Path) -> None:
    """A retried request never duplicates a reminder nor re-applies a change."""
    from odyssey_core.request_planning import ReminderAction

    svc = service(tmp_path)
    create = ReminderAction(
        "create",
        {
            "text": "Revisar el informe",
            "anchor": {"kind": "note", "note_id": "t1", "property": "deadline_at", "time": None},
            "offsets": ["-P1D", "-PT1H"],
            "recurrence": None,
            "links": ["t1"],
        },
    )
    first = svc.execute_action(create, "req-1:0", "u1")
    again = svc.execute_action(create, "req-1:0", "u1")
    assert first["id"] == again["id"]
    assert first["timezone"] == "Europe/Paris"
    assert first["next_fire_at"] == "2026-12-20T18:00:00+01:00"
    assert len(svc.execute("list", {}, "u1")["reminders"]) == 1
    other = svc.execute_action(create, "req-2:0", "u1")
    assert other["id"] != first["id"]

    change = ReminderAction("update", {"offsets": ["-PT1H"]}, reminder_id=first["id"])
    updated = svc.execute_action(change, "req-3:0", "u1")
    assert updated["revision"] == 2
    assert svc.execute_action(change, "req-3:0", "u1")["revision"] == 2
    cancel = ReminderAction("cancel", {}, reminder_id=first["id"])
    assert svc.execute_action(cancel, "req-4:0", "u1")["status"] == "cancelled"
    assert svc.execute_action(cancel, "req-4:0", "u1")["revision"] == 3
    with pytest.raises(ReminderError):
        svc.execute_action(ReminderAction("update", {}, reminder_id="rem-x"), "k", "u1")


def test_next_fire_skips_handled_fires_and_follows_snooze(tmp_path: Path) -> None:
    svc = service(tmp_path)
    created = svc.execute(
        "create",
        {
            "reminder": {
                "text": "Regar plantas",
                "anchor": {"kind": "absolute", "at": "2026-12-19T10:05:00+01:00"},
                "offsets": ["PT0S", "PT1H"],
            }
        },
        "u1",
    )["reminder"]
    assert created["next_fire_at"] == "2026-12-19T10:05:00+01:00"
    first = "2026-12-19T09:05:00+00:00|PT0S"
    svc.execute("mark", {"id": created["id"], "key": first, "state": "delivered"}, "u1")
    listed = svc.execute("list", {}, "u1")["reminders"][0]
    assert listed["next_fire_at"] == "2026-12-19T11:05:00+01:00"
    second = "2026-12-19T09:05:00+00:00|PT1H"
    svc.execute(
        "mark", {"id": created["id"], "key": second, "state": "snoozed", "snooze_minutes": 90}, "u1"
    )
    listed = svc.execute("list", {}, "u1")["reminders"][0]
    assert listed["next_fire_at"] == "2026-12-19T11:30:00+01:00"


def test_an_applied_reminder_is_presented_as_done_not_as_unanswered() -> None:
    """The browser shows a reminder applied by Core as a completed effect."""
    from odyssey_runtime.product_presentation import route_product_result

    def result(status: str) -> dict:
        return {
            "request_id": f"r-{status}",
            "status": "completed",
            "product_outcome": "ANSWER",
            "presentation_intent": "answer",
            "message": "Te lo recordaré mañana a las 9.",
            "actions": [{"kind": "reminder", "status": status, "units": []}],
        }

    assert route_product_result(result("completed"), "Recuérdame…", "r-completed")["kind"] == (
        "acknowledgement"
    )
    assert (
        route_product_result(result("failed"), "Recuérdame…", "r-failed")["kind"] == "cannot_answer"
    )


def test_an_agent_keeps_owning_its_reminder_after_a_person_edits_it(tmp_path: Path) -> None:
    """Personal agents find their reminders by the creator; an edit by the person keeps it."""
    svc = service(tmp_path)
    spec = {
        "text": "Regar",
        "anchor": {"kind": "absolute", "at": "2026-12-20T09:00:00+01:00"},
        "offsets": ["PT0S"],
    }
    created = svc.execute("create", {"reminder": spec}, "user-1/agent:a7")["reminder"]
    svc.execute(
        "update",
        {"id": created["id"], "revision": created["revision"], "changes": {"text": "Regar ya"}},
        "user-1",
    )
    (item,) = svc.store.list("ws", "active")
    assert item["created_by"] == "user-1/agent:a7" and item["text"] == "Regar ya"


def test_the_reminder_type_is_application_managed_never_an_ordinary_write_type() -> None:
    """The planner and Hades cannot create or edit Reminder notes as ordinary notes."""
    from odyssey_core.schema_types import ordinary_type_ids

    (reminder,) = [t for t in PRODUCT_SCHEMA["types"] if t["id"] == "reminder"]
    assert reminder["managed_by"] == "reminders"
    assert "reminder" not in ordinary_type_ids(PRODUCT_SCHEMA)


def test_hades_lists_a_linked_reminder_note_among_the_person_backlinks(tmp_path: Path) -> None:
    """A reminder about a person is a backlink of that person's note (24/12 reform)."""
    from datetime import datetime

    from odyssey_core.context import ContextIndex
    from odyssey_core.note_queries import NotesQueryService
    from tests.core.test_note_queries import Embedder

    vault = tmp_path / "vault"
    (vault / "people").mkdir(parents=True)
    (vault / "people/gemma-codina.md").write_text(
        "---\n"
        'created_at: "2026-12-01T00:00:00.000000Z"\n'
        'created_by: {"app": "test", "human": "user-1"}\n'
        'id: "gemma-codina"\n'
        'name: "Gemma Codina"\n'
        'relationship_to_user: ["madre"]\n'
        "revision: 1\n"
        "schema_version: 3\n"
        'type: "person"\n'
        'updated_at: "2026-12-01T00:00:00.000000Z"\n'
        'updated_by: {"app": "test", "human": "user-1"}\n'
        "---\n\n"
    )
    repository = VaultRepository(vault)
    store = NoteReminderStore(repository, PRODUCT_SCHEMA, tmp_path / "r.sqlite3")
    store.create(
        "ws",
        {
            "text": "Recoger el regalo para mi madre",
            "timezone": "Europe/Paris",
            "anchor": {"kind": "absolute", "at": "2026-12-24T16:00:00+01:00"},
            "offsets": ["PT0S"],
            "links": ["gemma-codina"],
        },
        "user-1",
        datetime.fromisoformat("2026-12-24T13:23:06+01:00"),
        "rem-1",
    )
    index = ContextIndex(tmp_path / "context.sqlite3")
    index.rebuild(repository, PRODUCT_SCHEMA, Embedder())
    page = NotesQueryService(repository, PRODUCT_SCHEMA, index).backlinks("gemma-codina")
    (item,) = page.items
    assert item.source.id == "rem-1"
    assert item.source.type == "reminder"
    # The note detail names the app that owns its type, so Hades shows it through Reminders.
    from odyssey_runtime.composition import RuntimeComposition

    runtime = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=NotesQueryService(repository, PRODUCT_SCHEMA, index),
    )
    assert runtime.notes("detail", {"note_id": "rem-1"})["managed_by"] == "reminders"
    assert "managed_by" not in runtime.notes("detail", {"note_id": "gemma-codina"})
    # Hades lists Reminder notes like any type (Edgar, 24/12): group, count and filters come from
    # capabilities; calendar day anchors stay hidden; the detail sends display-only definitions.
    service = NotesQueryService(repository, PRODUCT_SCHEMA, index)
    types = {item["id"]: item for item in service.capabilities().types}
    assert types["reminder"]["managed_by"] == "reminders" and "calendar_day" not in types
    fields = {item["id"]: item for item in service.capabilities().fields}
    assert (
        "reminder" in fields["reminder_status"]["applies_to"]
        and "reminder" in fields["about"]["applies_to"]
    )
    listed = service.query(filters=[{"field": "type", "op": "eq", "value": "reminder"}])
    assert [item.id for item in listed.items] == ["rem-1"]
    detail = runtime.notes("detail", {"note_id": "rem-1"})
    shown = {item["id"]: item for item in detail["editable_properties"]}
    assert shown["remind_at"]["format"] == "date-time"
    assert [option["id"] for option in shown["about"]["reference_options"]] == ["gemma-codina"]


def test_a_pending_reference_is_kept_with_candidates_until_the_user_confirms(
    tmp_path: Path,
) -> None:
    """24/12 (Rita): an ambiguous mention stays pending with candidates, never a link or alias."""
    svc = service(tmp_path)
    spec = {
        "text": "Hablar con Rita",
        "anchor": {"kind": "absolute", "at": "2026-12-24T17:40:00+01:00"},
        "offsets": ["PT0S"],
        "links": [],
        "pending_links": [{"mention": "Rita", "candidate_ids": ["margarita-bonet"]}],
    }
    created = svc.execute("create", {"reminder": spec}, "user-1")["reminder"]
    assert created["links"] == []
    assert created["pending_links"] == [{"mention": "Rita", "candidate_ids": ["margarita-bonet"]}]
    if STORE_KIND["kind"] == "notes":
        text = (tmp_path / "vault" / created["note_path"]).read_text()
        assert "odyssey:reminder-refs" in text and "[[" not in text
        assert "about:" not in text
    confirmed = svc.execute(
        "update",
        {
            "id": created["id"],
            "revision": created["revision"],
            "changes": {"links": ["margarita-bonet"], "pending_links": []},
        },
        "user-1",
    )["reminder"]
    assert confirmed["links"] == ["margarita-bonet"]
    assert confirmed["pending_links"] == []
    if STORE_KIND["kind"] == "notes":
        assert (
            "odyssey:reminder-refs" not in (tmp_path / "vault" / created["note_path"]).read_text()
        )
    with pytest.raises(ReminderError):
        svc.execute("create", {"reminder": {**spec, "pending_links": [{"mention": ""}]}}, "u")
