"""Plan, apply and undo the move of operational reminders to Reminder notes (24/12).

- ``plan`` reads only. For each legacy row of ``reminders.sqlite3`` it says ``to_create`` (no note
  yet), ``already_migrated`` (the note exists with the same reminder) or ``conflict`` (a note with
  that id differs: never overwritten). Nothing is written.
- ``apply`` creates each ``to_create`` note through ``NoteReminderStore`` with the same id, so every
  delivered, dismissed or snoozed fire keeps its key and is never raised again. The original
  author and creation instant are kept; a cancelled reminder is created and then cancelled. The
  legacy rows are left untouched, so the switch ``ODYSSEY_REMINDER_NOTES`` alone decides which
  store the runtime reads. A journal lists what was created; a repeated run creates nothing new.
- ``undo`` exports the current state of every reminder note (migrated or created afterwards)
  back into the legacy table, then retires those notes with Core's soft delete (identity and
  Markdown kept). Run it before switching ``ODYSSEY_REMINDER_NOTES`` off.

Run only with the runtime stopped and with the user's authorization for DEV/PROD data.

Usage:
  python scripts/reminder_notes_migration.py plan SCHEMA.json VAULT STATE_DB > plan.json
  python scripts/reminder_notes_migration.py apply SCHEMA.json VAULT STATE_DB --journal J.json
  python scripts/reminder_notes_migration.py undo SCHEMA.json VAULT STATE_DB --journal J.json
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import tempfile
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from odyssey_core.persistence import soft_delete_entity  # noqa: E402
from odyssey_core.reminder_notes import (  # noqa: E402
    History,
    NoteReminderStore,
    author_provenance,
)
from odyssey_core.reminders import normalize_spec  # noqa: E402
from odyssey_core.storage import VaultRepository  # noqa: E402

_FIELDS = ("text", "timezone", "anchor", "offsets", "recurrence", "links")


def _legacy_rows(db_path: Path) -> list[dict[str, Any]]:
    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "reminders" not in tables:
            return []
        return [
            {
                "workspace": r["workspace"],
                "id": r["id"],
                "spec": json.loads(r["spec"]),
                "status": r["status"],
                "revision": r["revision"],
                "created_by": r["created_by"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in db.execute("SELECT * FROM reminders ORDER BY created_at, id")
        ]
    finally:
        db.close()


def _same(note: Mapping[str, Any], row: Mapping[str, Any]) -> bool:
    legacy = normalize_spec(row["spec"])
    return note["status"] == row["status"] and all(note[f] == legacy[f] for f in _FIELDS)


def build_plan(store: NoteReminderStore, db_path: Path) -> dict[str, Any]:
    items = []
    for row in _legacy_rows(db_path):
        try:
            note = store.get(row["workspace"], row["id"])
        except Exception:  # noqa: BLE001 - no note with this id yet
            state = "to_create"
        else:
            state = "already_migrated" if _same(note, row) else "conflict"
        items.append(
            {
                "id": row["id"],
                "workspace": row["workspace"],
                "status": row["status"],
                "state": state,
                "note_path": store.note_path(row["id"]),
            }
        )
    counts: dict[str, int] = {}
    for item in items:
        counts[item["state"]] = counts.get(item["state"], 0) + 1
    return {"version": 1, "items": items, "counts": counts}


def apply_plan(store: NoteReminderStore, db_path: Path, journal_path: Path) -> dict[str, int]:
    journal = json.loads(journal_path.read_text()) if journal_path.exists() else []
    done = {entry["id"] for entry in journal}
    created = skipped = 0
    for row in _legacy_rows(db_path):
        if row["id"] in done:
            skipped += 1
            continue
        try:
            store.get(row["workspace"], row["id"])
        except Exception:  # noqa: BLE001 - absent: create it
            pass
        else:
            skipped += 1  # already migrated or a conflict: never overwritten
            continue
        created_at = datetime.fromisoformat(row["created_at"])
        note = store.create(row["workspace"], row["spec"], row["created_by"], created_at, row["id"])
        if row["status"] != "active":
            updated_at = datetime.fromisoformat(row["updated_at"])
            note = store.update(
                row["workspace"],
                row["id"],
                note["revision"],
                {"status": row["status"]},
                updated_at,
                actor=row["created_by"],
            )
        journal.append(
            {
                "id": row["id"],
                "workspace": row["workspace"],
                "note_path": note["note_path"],
                "revision": note["revision"],
                "at": datetime.now(UTC).isoformat(),
            }
        )
        journal_path.write_text(json.dumps(journal, ensure_ascii=False, indent=1) + "\n")
        created += 1
    return {"created": created, "skipped": skipped}


def undo(
    store: NoteReminderStore,
    repository: VaultRepository,
    schema: Mapping[str, Any],
    db_path: Path,
    workspace: str,
) -> dict[str, int]:
    """Export every reminder note back to the legacy table, then soft-delete the notes."""
    db = sqlite3.connect(db_path)
    exported = retired = 0
    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    try:
        db.execute(
            "CREATE TABLE IF NOT EXISTS reminders (workspace TEXT NOT NULL, id TEXT NOT NULL,"
            " spec TEXT NOT NULL, status TEXT NOT NULL, revision INTEGER NOT NULL,"
            " created_by TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,"
            " PRIMARY KEY (workspace, id))"
        )
        for note in store.list(workspace, None):
            spec = json.dumps({f: note[f] for f in _FIELDS}, ensure_ascii=False)
            current = db.execute(
                "SELECT revision FROM reminders WHERE workspace=? AND id=?", (workspace, note["id"])
            ).fetchone()
            if current is None:
                db.execute(
                    "INSERT INTO reminders VALUES (?, ?, ?, ?, 1, ?, ?, ?)",
                    (
                        workspace,
                        note["id"],
                        spec,
                        note["status"],
                        note["created_by"],
                        note["created_at"],
                        now,
                    ),
                )
            else:
                db.execute(
                    "UPDATE reminders SET spec=?, status=?, revision=revision+1, updated_at=?"
                    " WHERE workspace=? AND id=?",
                    (spec, note["status"], now, workspace, note["id"]),
                )
            db.commit()
            exported += 1
            soft_delete_entity(
                repository,
                dict(schema),
                path=note["note_path"],
                expected_id=note["id"],
                expected_revision=note["revision"],
                actor=author_provenance(None),
                now=now,
            )
            retired += 1
    finally:
        db.close()
    return {"exported": exported, "retired": retired}


def _history(vault: Path, repository: VaultRepository, schema: Mapping[str, Any]) -> History | None:
    if not (vault / ".git").exists():
        return None
    from odyssey_core.git_history import GitHistoryRecorder

    recorder = GitHistoryRecorder(vault)

    def record(request_id: str, note_id: str, write: Callable[[], None]) -> None:
        snapshot = recorder.begin(request_id)
        try:
            write()
        finally:
            recorder.record(
                request_id=request_id,
                snapshot=snapshot,
                affected_stable_note_ids=(note_id,),
                repository=repository,
                schema=dict(schema),
            )

    return record


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("plan", "apply", "undo"))
    parser.add_argument("schema", type=Path)
    parser.add_argument("vault", type=Path)
    parser.add_argument("state_db", type=Path)
    parser.add_argument("--journal", type=Path)
    parser.add_argument("--workspace")
    args = parser.parse_args()
    schema = json.loads(args.schema.read_text())
    repository = VaultRepository(args.vault)
    if args.command == "plan":
        # Read-only: the store's fire table is opened in a throwaway file, never STATE_DB.
        with tempfile.TemporaryDirectory() as scratch:
            store = NoteReminderStore(repository, schema, Path(scratch) / "fires.sqlite3")
            print(json.dumps(build_plan(store, args.state_db), ensure_ascii=False, indent=1))
        return 0
    store = NoteReminderStore(
        repository, schema, args.state_db, history=_history(args.vault, repository, schema)
    )
    if args.journal is None:
        parser.error("--journal is required")
    if args.command == "apply":
        print(json.dumps(apply_plan(store, args.state_db, args.journal)))
        return 0
    workspaces = {row["workspace"] for row in _legacy_rows(args.state_db)}
    workspace = args.workspace or (workspaces.pop() if len(workspaces) == 1 else None)
    if workspace is None:
        parser.error("--workspace is required")
    print(json.dumps(undo(store, repository, schema, args.state_db, workspace)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
