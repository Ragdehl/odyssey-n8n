"""Threads opened from a note (Hades «+», design validated by Edgar, 22/12/2026).

Adding information from a note's header opens an ordinary conversation. A small record beside it
keeps which note the person opened it from: its stable ID, and its name and type as they were
then. The record is data, not a route. The planner gets one factual context line about it, and
decides as always what the message is about: the origin note, another note, or nothing to write.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from odyssey_core.conversations import ConversationError
from odyssey_core.local_conversations import LocalConversationStore

_KEYS = {"conversation_id", "workspace_digest", "note_id", "name", "type", "created_at"}


class NoteOriginError(ValueError):
    """The origin note is unavailable to this actor, or the thread has another origin."""


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _path(root: Path, conversation_id: str, workspace: str) -> Path:
    return root / "note-origins" / _digest(workspace) / f"{_digest(conversation_id)}.json"


def read_origin(
    root: Path, conversation_id: str | None, workspace: str = "default"
) -> dict[str, str] | None:
    """The note this conversation was opened from, ``None`` for an ordinary conversation."""
    if not isinstance(conversation_id, str):
        return None
    path = _path(root, conversation_id, workspace)
    if not path.exists():
        return None
    if path.is_symlink() or path.parent.resolve() != path.parent.absolute():
        raise NoteOriginError("note origin path is unsafe")
    try:
        record = LocalConversationStore._read_json(path)
    except ConversationError as error:
        raise NoteOriginError("note origin is invalid") from error
    if (
        set(record) != _KEYS
        or record.get("conversation_id") != conversation_id
        or record.get("workspace_digest") != _digest(workspace)
        or not all(isinstance(record.get(key), str) for key in ("note_id", "name", "type"))
    ):
        raise NoteOriginError("note origin is invalid")
    return {key: record[key] for key in ("note_id", "name", "type")}


def bind_origin(
    root: Path,
    conversation_id: str,
    note: Mapping[str, str],
    *,
    now: str,
    workspace: str = "default",
) -> dict[str, str]:
    """Record the origin once; the same note again is a no-op, another note is refused."""
    current = read_origin(root, conversation_id, workspace)
    if current is not None:
        if current["note_id"] != note["note_id"]:
            raise NoteOriginError("this conversation was opened from another note")
        return current
    record = {
        "conversation_id": conversation_id,
        "workspace_digest": _digest(workspace),
        "note_id": note["note_id"],
        "name": note["name"],
        "type": note["type"],
        "created_at": now,
    }
    try:
        LocalConversationStore._write(_path(root, conversation_id, workspace), record)
    except ConversationError as error:
        raise NoteOriginError("note origin could not be written") from error
    return {key: record[key] for key in ("note_id", "name", "type")}


def context_turn(origin: Mapping[str, str]) -> dict[str, str]:
    """One factual line for the planner: which note the person opened this conversation from."""
    return {
        "role": "assistant",
        # A stated purpose pulled unrelated messages into the note (REG-ORIGIN-X01, 22/12/2026);
        # facts alone left knowledge about the note on SELF (REG-ORIGIN-J01, verified 23/12). The
        # note is a possible referent, decided like any other; other knowledge keeps its route.
        "text": f"The person opened this conversation from the note «{origin['name']}» "
        f"(type {origin['type']}, stable id {origin['note_id']}). Knowledge in the message that "
        "does not name or clearly concern another note may be about this note: decide it as you "
        "would any reference to that note; knowledge about another note, a dated occurrence, a "
        "reminder or a question keeps its usual destination and operation.",
    }


def with_origin(
    root: Path,
    conversation_id: str | None,
    context: Sequence[Mapping[str, str]],
    *,
    workspace: str = "default",
) -> list[dict[str, Any]]:
    """Context of a request: the origin line first when there is one, then the turns."""
    turns = [dict(turn) for turn in context]
    try:
        origin = read_origin(root, conversation_id, workspace)
    except NoteOriginError:
        return turns
    return [context_turn(origin), *turns] if origin is not None else turns
