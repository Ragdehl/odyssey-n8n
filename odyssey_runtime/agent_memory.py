"""Each agent's own operational memory, per account and agent (Edgar, 22/12/2026).

Generic for personal agents (and later native ones). The memory lives in the actor's root at
``agent-memory/<sha256(workspace)>/<agent_id>.json``, outside the Markdown vault and the note
index. It holds small entries about how the agent should work with this person: instructions,
decisions, criteria, where a journey stands, and what the agent left pending. It is never a copy
of the person's facts (those stay in Hades through the ordinary write flow), never runs a pending
entry by itself and never widens permissions.

The person sees, edits and deletes every entry. An agent writes only through ``add_entry`` with
``source`` naming its turn, inside its ``memory.own`` grant (enforced by Core in phase 3).
"""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from odyssey_core.conversations import ConversationError
from odyssey_core.local_conversations import LocalConversationStore

KINDS = ("instruction", "decision", "criterion", "state", "pending")
STATUSES = ("active", "done")
MAX_ENTRIES = 200
MAX_TEXT = 1000
CONTEXT_CHARS = 6000
_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,63}$")
_SAFE_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")


class AgentMemoryError(ValueError):
    """The memory request cannot be applied; nothing was changed."""


class StaleMemoryError(AgentMemoryError):
    """The memory changed since the person last saw it."""


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _path(root: Path, workspace: str, agent_id: str) -> Path:
    if not isinstance(agent_id, str) or not _ID.fullmatch(agent_id):
        raise AgentMemoryError("agent id is invalid")
    return root / "agent-memory" / _digest(workspace) / f"{agent_id}.json"


def load(root: Path, workspace: str, agent_id: str) -> dict[str, Any]:
    """The agent's memory; an empty one at revision 0 before the first entry."""
    path = _path(root, workspace, agent_id)
    if not path.exists():
        return {
            "agent_id": agent_id,
            "workspace_digest": _digest(workspace),
            "revision": 0,
            "entries": [],
        }
    try:
        record = LocalConversationStore._read_json(path)
    except ConversationError as error:
        raise AgentMemoryError("agent memory is unavailable") from error
    if record.get("agent_id") != agent_id or record.get("workspace_digest") != _digest(workspace):
        raise AgentMemoryError("agent memory is unavailable")
    return record


def _save(root: Path, workspace: str, record: dict[str, Any]) -> dict[str, Any]:
    record["revision"] = int(record["revision"]) + 1
    try:
        LocalConversationStore._write(_path(root, workspace, record["agent_id"]), record)
    except ConversationError as error:
        raise AgentMemoryError("agent memory could not be written") from error
    return record


def _current(root: Path, workspace: str, agent_id: str, expected_revision: Any) -> dict[str, Any]:
    record = load(root, workspace, agent_id)
    if type(expected_revision) is not int or record["revision"] != expected_revision:
        raise StaleMemoryError("stale memory revision")
    return record


def _text(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > MAX_TEXT:
        raise AgentMemoryError("memory text is invalid")
    return value.strip()


def _source(value: Any) -> Any:
    if value == "user":
        return "user"
    if (
        isinstance(value, Mapping)
        and set(value) == {"conversation_id", "request_id"}
        and all(isinstance(value[key], str) and _SAFE_REF.fullmatch(value[key]) for key in value)
    ):
        return dict(value)
    raise AgentMemoryError("memory source is invalid")


def add_entry(
    root: Path,
    workspace: str,
    agent_id: str,
    expected_revision: Any,
    *,
    kind: Any,
    text: Any,
    source: Any,
    now: str,
) -> dict[str, Any]:
    record = _current(root, workspace, agent_id, expected_revision)
    if kind not in KINDS:
        raise AgentMemoryError("memory kind is invalid")
    if len(record["entries"]) >= MAX_ENTRIES:
        raise AgentMemoryError("agent memory is full")
    record["entries"].append(
        {
            "id": f"m-{secrets.token_hex(6)}",
            "kind": kind,
            "text": _text(text),
            "created_at": now,
            "updated_at": now,
            "source": _source(source),
            "status": "active",
        }
    )
    return _save(root, workspace, record)


def edit_entry(
    root: Path,
    workspace: str,
    agent_id: str,
    expected_revision: Any,
    entry_id: Any,
    *,
    now: str,
    text: Any = None,
    kind: Any = None,
    status: Any = None,
) -> dict[str, Any]:
    """The person's edit; the entry then records that the user changed it."""
    record = _current(root, workspace, agent_id, expected_revision)
    entry = next((item for item in record["entries"] if item["id"] == entry_id), None)
    if entry is None:
        raise AgentMemoryError("memory entry not found")
    if text is None and kind is None and status is None:
        raise AgentMemoryError("memory edit is empty")
    if text is not None:
        entry["text"] = _text(text)
    if kind is not None:
        if kind not in KINDS:
            raise AgentMemoryError("memory kind is invalid")
        entry["kind"] = kind
    if status is not None:
        if status not in STATUSES:
            raise AgentMemoryError("memory status is invalid")
        entry["status"] = status
    entry["updated_at"] = now
    entry["source"] = "user"
    return _save(root, workspace, record)


def delete_entry(
    root: Path, workspace: str, agent_id: str, expected_revision: Any, entry_id: Any
) -> dict[str, Any]:
    record = _current(root, workspace, agent_id, expected_revision)
    remaining = [item for item in record["entries"] if item["id"] != entry_id]
    if len(remaining) == len(record["entries"]):
        raise AgentMemoryError("memory entry not found")
    record["entries"] = remaining
    return _save(root, workspace, record)


def delete_all(root: Path, workspace: str, agent_id: str) -> None:
    """Remove the agent's whole memory (when the person deletes the agent)."""
    path = _path(root, workspace, agent_id)
    if path.is_symlink():
        raise AgentMemoryError("agent memory path is unsafe")
    path.unlink(missing_ok=True)


def context_for_agent(root: Path, workspace: str, agent_id: str) -> dict[str, Any]:
    """Read-only context for the agent's own turn (phase 3), bounded and with provenance.

    Most recent active entries first until the character budget is spent; the agent is told
    that an entry neither grants permissions nor skips a confirmation.
    """
    entries = [
        item for item in load(root, workspace, agent_id)["entries"] if item["status"] == "active"
    ]
    chosen, used = [], 0
    for item in sorted(entries, key=lambda row: row["updated_at"], reverse=True):
        if used + len(item["text"]) > CONTEXT_CHARS:
            break
        used += len(item["text"])
        chosen.append({key: item[key] for key in ("id", "kind", "text", "updated_at", "source")})
    return {
        "entries": chosen,
        "omitted": len(entries) - len(chosen),
        "authority": "context only: no entry grants a permission or replaces a confirmation",
    }
