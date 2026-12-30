"""Reminders → Reminder notes (24/12): migration is idempotent, keeps fire state and is reversible."""

from __future__ import annotations

import importlib.util
import json
import sqlite3
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

from odyssey_core.reminder_notes import NoteReminderStore
from odyssey_core.reminders import ReminderStore, project_fires
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "config/note-schema.json").read_text())
spec = importlib.util.spec_from_file_location(
    "reminder_notes_migration", ROOT / "scripts/reminder_notes_migration.py"
)
migration = importlib.util.module_from_spec(spec)
spec.loader.exec_module(migration)
WS = "ws"
CREATED = datetime.fromisoformat("2026-12-24T13:23:06+01:00")


def _legacy(tmp_path: Path) -> Path:
    db = tmp_path / "state" / "reminders.sqlite3"
    legacy = ReminderStore(db)
    active = legacy.create(
        WS,
        {
            "text": "Recoger el regalo para mi madre",
            "timezone": "Europe/Paris",
            "anchor": {"kind": "absolute", "at": "2026-12-24T16:00:00+01:00"},
            "offsets": ["-PT15M", "PT0S"],
            "links": ["person-mother"],
        },
        "user-1",
        CREATED,
        "rem-62ac7d95fe71f455",
    )
    legacy.mark_fire(WS, active["id"], "2026-12-24T15:00:00+00:00|-PT15M", "delivered", CREATED)
    gone = legacy.create(
        WS,
        {
            "text": "Llamar al taller",
            "timezone": "Europe/Paris",
            "anchor": {"kind": "absolute", "at": "2026-12-26T10:00:00+01:00"},
            "offsets": ["PT0S"],
            "recurrence": {"frequency": "weekly", "weekdays": ["sa"]},
        },
        "user-1/agent:agent-7",
        CREATED,
        "rem-0000000000000002",
    )
    legacy.update(WS, gone["id"], 1, {"status": "cancelled"}, CREATED + timedelta(hours=1))
    return db


def _store(tmp_path: Path, db: Path) -> NoteReminderStore:
    (tmp_path / "vault").mkdir(exist_ok=True)
    return NoteReminderStore(VaultRepository(tmp_path / "vault"), SCHEMA, db)


def test_plan_reads_only_then_apply_is_idempotent_and_keeps_author_dates_and_fires(tmp_path):
    db = _legacy(tmp_path)
    before = db.read_bytes()
    (tmp_path / "vault").mkdir()
    with tempfile.TemporaryDirectory() as scratch:
        planner = NoteReminderStore(
            VaultRepository(tmp_path / "vault"), SCHEMA, Path(scratch) / "f.sqlite3"
        )
        plan = migration.build_plan(planner, db)
    assert plan["counts"] == {"to_create": 2}
    assert db.read_bytes() == before  # plan never writes the state database
    store = _store(tmp_path, db)
    journal = tmp_path / "journal.json"
    assert migration.apply_plan(store, db, journal) == {"created": 2, "skipped": 0}
    assert migration.apply_plan(store, db, journal) == {"created": 0, "skipped": 2}
    assert migration.build_plan(store, db)["counts"] == {"already_migrated": 2}
    mother = store.get(WS, "rem-62ac7d95fe71f455")
    assert mother["created_by"] == "user-1" and mother["links"] == ["person-mother"]
    assert datetime.fromisoformat(mother["created_at"]) == CREATED
    cancelled = store.get(WS, "rem-0000000000000002")
    assert cancelled["status"] == "cancelled"
    assert cancelled["created_by"] == "user-1/agent:agent-7"  # the agent still owns it
    assert cancelled["recurrence"] == {"frequency": "weekly", "weekdays": ["sa"]}
    # The fire delivered before the migration is not raised again; the next one still is.
    now = datetime.fromisoformat("2026-12-24T15:50:00+01:00")
    fires = project_fires(
        store.list(WS), store.fire_states(WS), {}.get, {}, now, now + timedelta(hours=1)
    )
    assert [(f.reminder_id, f.fire_at.isoformat()) for f in fires] == [
        ("rem-62ac7d95fe71f455", "2026-12-24T16:00:00+01:00")
    ]


def test_a_note_that_differs_is_a_conflict_and_never_overwritten(tmp_path):
    db = _legacy(tmp_path)
    store = _store(tmp_path, db)
    migration.apply_plan(store, db, tmp_path / "j.json")
    edited = store.update(
        WS, "rem-62ac7d95fe71f455", 1, {"text": "Recoger el regalo de mamá"}, CREATED
    )
    plan = migration.build_plan(store, db)
    assert {i["id"]: i["state"] for i in plan["items"]}["rem-62ac7d95fe71f455"] == "conflict"
    assert migration.apply_plan(store, db, tmp_path / "other.json")["created"] == 0
    assert store.get(WS, "rem-62ac7d95fe71f455")["text"] == edited["text"]


def test_undo_exports_every_note_back_and_retires_the_notes(tmp_path):
    db = _legacy(tmp_path)
    store = _store(tmp_path, db)
    migration.apply_plan(store, db, tmp_path / "j.json")
    store.update(WS, "rem-62ac7d95fe71f455", 1, {"offsets": ["PT0S"]}, CREATED)
    store.create(
        WS,
        {
            "text": "Nuevo tras migrar",
            "timezone": "Europe/Paris",
            "anchor": {"kind": "absolute", "at": "2026-12-27T09:00:00+01:00"},
            "offsets": ["PT0S"],
        },
        "user-1",
        CREATED,
        "rem-0000000000000003",
    )
    repository = VaultRepository(tmp_path / "vault")
    assert migration.undo(store, repository, SCHEMA, db, WS) == {"exported": 3, "retired": 3}
    assert store.list(WS, None) == []  # notes retired (soft delete keeps their Markdown)
    assert (tmp_path / "vault/reminders/rem-62ac7d95fe71f455.md").exists()
    legacy = ReminderStore(db)
    rows = {r["id"]: r for r in legacy.list(WS, None)}
    assert rows["rem-62ac7d95fe71f455"]["offsets"] == ["PT0S"]  # edit after migration kept
    assert rows["rem-0000000000000003"]["text"] == "Nuevo tras migrar"
    assert rows["rem-0000000000000002"]["status"] == "cancelled"
    with sqlite3.connect(db) as raw:
        assert raw.execute("SELECT count(*) FROM reminder_fires").fetchone()[0] == 1
