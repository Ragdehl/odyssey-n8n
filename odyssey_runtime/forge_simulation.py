"""Schema-evolution simulation: run the ordinary request pipeline with a provisional NoteSchema.

Hefesto (La Forja) uses it to show what a proposed schema would change for one example message
before anything is published. The run is the normal product path (``execute_product``: same
planner, Core, Calendar, reminders and index refresh) inside a disposable sandbox:

- a copy of the actor's own vault (working files plus a shared-object Git clone);
- fresh runtime, state and pending roots, with only the actor's identity bindings copied, so the
  operational indexes, queue, conversations, reminders and schema are never opened for writing;
- the provisional schema as the sandbox's schema template.

The sandbox runs in a child process (its own environment roots, so nothing in the serving
process changes) and is deleted afterwards. The parent compares the sandbox vault before and
after and reports the effects; it never copies them back. Saving an example for real is a
separate, explicit request through the ordinary conversation.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from odyssey_core.notes import NoteFormatError, parse_note

SIMULATION_DIRECTORY = "forge-simulations"
IDENTITY_FILES = ("self-bindings.json", "dev-actor.json", "identity-mappings.json")
CHILD_TIMEOUT_S = 900
MAX_LINE_CHARS = 600

ChildRunner = Callable[[Path, str, str, str], Mapping[str, Any]]


def _private_dir(path: Path) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def prepare_sandbox(
    vault_root: Path | None, state_root: Path, schema: Mapping[str, Any], sandbox: Path
) -> None:
    """Copy the vault (or start an empty one when ``vault_root`` is None) and the identity
    bindings into ``sandbox``; never write to the sources."""
    _private_dir(sandbox)
    vault = sandbox / "vault"
    if vault_root is None:
        _private_dir(vault)
    else:
        shutil.copytree(vault_root, vault, ignore=shutil.ignore_patterns(".git"), symlinks=True)
    if vault_root is not None and (vault_root / ".git").exists():
        # Objects are shared read-only; new commits of the simulation stay in the sandbox.
        clone = sandbox / "git-clone"
        subprocess.run(
            ["git", "clone", "--quiet", "--shared", "--no-checkout", str(vault_root), str(clone)],
            check=True,
            capture_output=True,
        )
        shutil.move(str(clone / ".git"), str(vault / ".git"))
        shutil.rmtree(clone)
        subprocess.run(
            ["git", "-C", str(vault), "reset", "--quiet"], check=True, capture_output=True
        )
    state = _private_dir(sandbox / "state")
    _private_dir(state / "pending")
    _private_dir(sandbox / "runtime")
    for name in IDENTITY_FILES:
        source = state_root / name
        if source.is_file():
            shutil.copy2(source, state / name)
    (sandbox / "note-schema.json").write_text(
        json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def snapshot_notes(vault: Path) -> dict[str, dict[str, Any]]:
    """Parse every note of a vault by stable ID (metadata and body lines)."""
    notes: dict[str, dict[str, Any]] = {}
    for path in sorted(vault.rglob("*.md")):
        if ".git" in path.parts:
            continue
        try:
            note = parse_note(path.read_text(encoding="utf-8"))
        except (NoteFormatError, OSError, UnicodeDecodeError):
            continue
        note_id = note.metadata.get("id")
        if isinstance(note_id, str):
            notes[note_id] = {
                "metadata": dict(note.metadata),
                "lines": [
                    _readable(line)
                    for line in note.content.splitlines()
                    if line.strip() and not _MARKER.fullmatch(line.strip())
                ],
            }
    return notes


_BOOKKEEPING = {
    "id",
    "created_at",
    "updated_at",
    "created_by",
    "updated_by",
    "revision",
    "schema_version",
}
_SHOWN_ON_CREATE = {"name", "type"}
# Internal fact/reference markers are HTML comments; the preview shows what a reader of the note sees.
_MARKER = re.compile(r"<!--.*-->")
_WIKILINK = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")


def _readable(line: str) -> str:
    return _WIKILINK.sub(lambda match: match.group(2) or match.group(1).rsplit("/", 1)[-1], line)


def _clip(text: str) -> str:
    return text if len(text) <= MAX_LINE_CHARS else text[: MAX_LINE_CHARS - 1] + "…"


def _linked_names(value: Any, notes: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """Names of the notes a property value links by stable ID, for a readable preview."""
    values = value if isinstance(value, list) else [value]
    names = [
        str(notes[item]["metadata"].get("name") or item)
        for item in values
        if isinstance(item, str) and item in notes
    ]
    return names if names and len(names) == len(values) else []


def note_effects(
    before: Mapping[str, Mapping[str, Any]],
    after: Mapping[str, Mapping[str, Any]],
    schema: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Describe created and changed notes: type, property changes and added or removed lines."""
    managed = {
        row.get("id"): row.get("managed_by")
        for row in schema.get("types", ())
        if isinstance(row, Mapping) and row.get("managed_by")
    }
    effects = []
    for note_id in sorted(set(before) | set(after)):
        old, new = before.get(note_id), after.get(note_id)
        if old == new:
            continue
        meta = (new or old or {}).get("metadata", {})
        old_meta = (old or {}).get("metadata", {})
        new_meta = (new or {}).get("metadata", {})
        changes = []
        for key in sorted(set(old_meta) | set(new_meta)):
            if key in _BOOKKEEPING or old_meta.get(key) == new_meta.get(key):
                continue
            if old is None and key in _SHOWN_ON_CREATE:
                continue
            change = {"property": key, "before": old_meta.get(key), "after": new_meta.get(key)}
            linked = _linked_names(new_meta.get(key), after)
            if linked:
                change["after_names"] = linked
            changes.append(change)
        old_lines = list((old or {}).get("lines", ()))
        added = []
        remaining = list(old_lines)
        for line in (new or {}).get("lines", ()):
            if line in remaining:
                remaining.remove(line)
            else:
                added.append(_clip(line))
        new_remaining = list((new or {}).get("lines", ()))
        removed = []
        for line in old_lines:
            if line in new_remaining:
                new_remaining.remove(line)
            else:
                removed.append(_clip(line))
        note_type = meta.get("type")
        effects.append(
            {
                "note_id": note_id,
                "name": meta.get("name"),
                "type": note_type,
                "change": "created" if old is None else ("deleted" if new is None else "updated"),
                **({"managed_by": managed[note_type]} if note_type in managed else {}),
                "property_changes": changes,
                "added_lines": added,
                "removed_lines": removed,
                **({"after": _preview(new, after)} if new is not None else {}),
            }
        )
    return effects


MAX_PREVIEW_LINES = 30


def _preview(note: Mapping[str, Any], notes: Mapping[str, Mapping[str, Any]]) -> dict[str, Any]:
    """The simulated note as a reader would see it: properties, tags and body lines.

    Shown in Hefesto as a temporary preview; it exists only in the discarded sandbox.
    """
    meta = note.get("metadata", {})
    properties = {}
    names = {}
    for key, value in meta.items():
        if key in _BOOKKEEPING or key in {"name", "type", "tags"} or value in (None, "", []):
            continue
        properties[key] = value
        linked = _linked_names(value, notes)
        if linked:
            names[key] = linked
    lines = list(note.get("lines", ()))
    return {
        "properties": properties,
        **({"property_names": names} if names else {}),
        "tags": [str(tag) for tag in meta.get("tags") or () if tag],
        "lines": [_clip(line) for line in lines[:MAX_PREVIEW_LINES]],
        **(
            {"more_lines": len(lines) - MAX_PREVIEW_LINES} if len(lines) > MAX_PREVIEW_LINES else {}
        ),
    }


def _reminders(state: Path) -> list[dict[str, Any]]:
    path = state / "reminders.sqlite3"
    if not path.is_file():
        return []
    try:
        with sqlite3.connect(f"file:{path}?mode=ro", uri=True) as db:
            db.row_factory = sqlite3.Row
            tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master")}
            if "reminders" not in tables:
                return []
            rows = db.execute("SELECT * FROM reminders").fetchall()
    except sqlite3.Error:
        return []
    reminders = []
    for row in rows:
        try:
            spec = json.loads(row["spec"])
        except (TypeError, ValueError):
            spec = {}
        reminders.append({"status": row["status"], "spec": spec})
    return reminders


# Cost evidence of the child run, for the runtime only: the caller removes this key before
# a simulation result reaches Hefesto, so the model's input does not change.
PROVIDER_CALLS = "_provider_calls"
UNKNOWN_CALL: dict[str, Any] = {"name": "simulation", "usage": None}


def _provider_calls(response: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The child's recorded provider calls: model, usage and result kind only."""
    calls: list[dict[str, Any]] = []
    operational = response.get("operational")
    stages = operational.get("stages") if isinstance(operational, Mapping) else None
    for stage in stages if isinstance(stages, list) else ():
        if not isinstance(stage, Mapping):
            continue
        for call in stage.get("provider_calls") or ():
            if isinstance(call, Mapping):
                calls.append(
                    {
                        "name": "simulation",
                        "model": call.get("model"),
                        "usage": call.get("usage"),
                        "result_kind": call.get("result_kind"),
                    }
                )
    return calls


def _compact_response(response: Mapping[str, Any]) -> dict[str, Any]:
    actions = []
    for action in response.get("actions") or ():
        if isinstance(action, Mapping):
            actions.append(
                {
                    key: action.get(key)
                    for key in ("kind", "status", "note_id", "note_type", "reason")
                    if action.get(key) is not None
                }
            )
    return {
        "status": response.get("status"),
        "product_outcome": response.get("product_outcome"),
        "message": response.get("message"),
        "clarification_code": response.get("clarification_code"),
        "actions": actions,
    }


def run_child(sandbox: Path, message: str, actor_id: str, request_id: str) -> Mapping[str, Any]:
    """Run one example message through ``execute_product`` in a child process."""
    env = dict(os.environ)
    env.update(
        {
            "ODYSSEY_VAULT_ROOT": str(sandbox / "vault"),
            "ODYSSEY_RUNTIME_ROOT": str(sandbox / "runtime"),
            "ODYSSEY_STATE_ROOT": str(sandbox / "state"),
            "ODYSSEY_PENDING_ROOT": str(sandbox / "state/pending"),
            "ODYSSEY_SCHEMA_PATH": str(sandbox / "note-schema.json"),
        }
    )
    completed = subprocess.run(
        [sys.executable, "-m", "odyssey_runtime.forge_simulation", str(sandbox), request_id],
        input=json.dumps({"message": message, "actor_id": actor_id}),
        capture_output=True,
        text=True,
        env=env,
        cwd=str(Path(__file__).resolve().parents[1]),
        timeout=CHILD_TIMEOUT_S,
        check=False,
    )
    lines = [line for line in completed.stdout.splitlines() if line.startswith("{")]
    if completed.returncode != 0 or not lines:
        return {"error": f"simulation process failed ({completed.returncode})"}
    return json.loads(lines[-1])


def simulate(
    vault_root: Path,
    state_root: Path,
    actor_id: str,
    schema: Mapping[str, Any],
    message: str,
    *,
    use_vault: bool = False,
    runner: ChildRunner = run_child,
) -> dict[str, Any]:
    """Simulate one message with ``schema``; the sandbox is always removed afterwards.

    The user's own notes are copied only when ``use_vault`` (their explicit choice in the
    draft); otherwise the engine runs on an empty vault with just their identity bindings.
    """
    owner = hashlib.sha256(actor_id.encode("utf-8")).hexdigest()[:16]
    sandbox = state_root / SIMULATION_DIRECTORY / owner / uuid.uuid4().hex
    try:
        prepare_sandbox(vault_root if use_vault else None, state_root, schema, sandbox)
        before = snapshot_notes(sandbox / "vault")
        result = runner(sandbox, message, actor_id, f"forge-sim-{uuid.uuid4()}")
        after = snapshot_notes(sandbox / "vault")
        if "error" in result:
            return {
                "message": message,
                "state": "failed",
                "error": str(result["error"]),
                PROVIDER_CALLS: [UNKNOWN_CALL],
            }
        return {
            PROVIDER_CALLS: _provider_calls(result),
            "message": message,
            "state": "simulated",
            "context": "user_notes" if use_vault else "empty_vault",
            "response": _compact_response(result),
            "effects": note_effects(before, after, schema),
            "reminders": _reminders(sandbox / "state"),
        }
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        return {
            "message": message,
            "state": "failed",
            "error": type(error).__name__,
            PROVIDER_CALLS: [UNKNOWN_CALL],
        }
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)


def _child_main(sandbox: Path, request_id: str) -> int:
    """Child entry: build the ordinary runtime from the sandbox roots and run one message."""
    from odyssey_core.identity_boundary import AuthenticatedActorContext
    from odyssey_runtime.composition import build_runtime_from_environment

    request = json.loads(sys.stdin.read())
    if os.environ.get("ODYSSEY_VAULT_ROOT") != str(sandbox / "vault"):
        print(json.dumps({"error": "sandbox roots are not set"}))
        return 2
    runtime = build_runtime_from_environment()
    response = runtime.execute_product(
        request["message"],
        request_id,
        None,
        AuthenticatedActorContext(request["actor_id"]),
    )
    print(json.dumps(response, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(_child_main(Path(sys.argv[1]), sys.argv[2]))
