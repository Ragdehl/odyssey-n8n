"""«Review result» threads (design approved by the user, 21/12/2026).

Reviewing an answer opens a new, independent conversation ``review-<digest>`` in the same
actor-owned conversation store. A small record beside it keeps which request is reviewed, a
title and the review's own state (``open`` or ``closed``); the original conversation is only
read. Opening a review runs no AI: the thread starts with a fixed question in the interface
language. The person's explanation then goes through the ordinary request circuit in that
thread, and the case is given to it as the oldest context turn so nothing has to be repeated.
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from odyssey_core.conversations import ConversationError
from odyssey_core.local_conversations import LocalConversationStore

from . import forge_cases

PREFIX = "review-"
SPEAKER = "odyssey"
OPENING_REQUEST_ID = "review-opening"
STATES = frozenset({"open", "closed"})
_TITLE_CHARS = 80
_RECORD_KEYS = {
    "conversation_id",
    "workspace_digest",
    "source_conversation_id",
    "request_id",
    "title",
    "state",
    "created_at",
    "updated_at",
}
_OPENING = {
    "es": "¿Qué ha pasado? ¿Qué esperabas?",
    "ca": "Què ha passat? Què esperaves?",
    "fr": "Que s’est-il passé ? À quoi vous attendiez-vous ?",
    "en": "What happened? What did you expect?",
}


class ReviewError(ValueError):
    """The review or the reviewed request is unavailable to this actor."""


def is_review(conversation_id: object) -> bool:
    return isinstance(conversation_id, str) and conversation_id.startswith(PREFIX)


def review_id(source_conversation_id: str, request_id: str) -> str:
    """One review per reviewed request: opening it again returns the same thread."""
    digest = hashlib.sha256(f"{source_conversation_id}\n{request_id}".encode()).hexdigest()
    return f"{PREFIX}{digest[:32]}"


def _digest(workspace: str) -> str:
    return hashlib.sha256(workspace.encode("utf-8")).hexdigest()


def _path(root: Path, conversation_id: str, workspace: str) -> Path:
    return root / "reviews" / _digest(workspace) / f"{conversation_id}.json"


def _language(root: Path) -> str:
    language = LocalConversationStore.load_interface_language(root) or "en"
    return language if language in _OPENING else "en"


def _title(message: str) -> str:
    line = " ".join(message.split())
    return line if len(line) <= _TITLE_CHARS else line[: _TITLE_CHARS - 1] + "…"


def read_record(root: Path, conversation_id: str, workspace: str) -> dict[str, Any] | None:
    """The review's record, ``None`` when this conversation is not a review of this actor."""
    if not is_review(conversation_id):
        return None
    path = _path(root, conversation_id, workspace)
    if not path.exists():
        return None
    if path.is_symlink() or path.parent.resolve() != path.parent.absolute():
        raise ReviewError("review path is unsafe")
    try:
        record = LocalConversationStore._read_json(path)
    except ConversationError as error:
        raise ReviewError("review record is invalid") from error
    if (
        set(record) != _RECORD_KEYS
        or record.get("conversation_id") != conversation_id
        or record.get("workspace_digest") != _digest(workspace)
        or record.get("state") not in STATES
        or not all(isinstance(record.get(key), str) for key in _RECORD_KEYS)
    ):
        raise ReviewError("review record is invalid")
    return record


def _write_record(root: Path, record: Mapping[str, Any], workspace: str) -> None:
    try:
        LocalConversationStore._write(
            _path(root, str(record["conversation_id"]), workspace), dict(record)
        )
    except ConversationError as error:
        raise ReviewError("review record could not be written") from error


def open_review(
    root: Path,
    *,
    request_id: str,
    source_conversation_id: str,
    now: str,
    workspace: str = "default",
) -> dict[str, Any]:
    """Create the review thread of one past request, or return the existing one.

    Only the actor's own history is read; the reviewed conversation and the vault are untouched.
    """
    if is_review(source_conversation_id):
        raise ReviewError("a review is not itself reviewed")
    case = forge_cases.load_case(root, request_id, source_conversation_id, workspace=workspace)
    if case is None:
        raise ReviewError("case unavailable")
    conversation_id = review_id(source_conversation_id, request_id)
    existing = read_record(root, conversation_id, workspace)
    if existing is not None:
        return existing
    store = LocalConversationStore(root, conversation_id)
    if not store._main_directory().exists():
        LocalConversationStore.create_conversation(root, now=now, conversation_id=conversation_id)
    if not store.has_committed_assistant_turn(OPENING_REQUEST_ID):
        store.append_turn(
            request_id=OPENING_REQUEST_ID,
            role="assistant",
            text=_OPENING[_language(root)],
            created_at=now,
            status="completed",
            speaker_id=SPEAKER,
        )
    record = {
        "conversation_id": conversation_id,
        "workspace_digest": _digest(workspace),
        "source_conversation_id": source_conversation_id,
        "request_id": request_id,
        "title": _title(str(case["message"])),
        "state": "open",
        "created_at": now,
        "updated_at": now,
    }
    _write_record(root, record, workspace)
    return record


def set_state(
    root: Path, conversation_id: str, state: str, *, now: str, workspace: str = "default"
) -> dict[str, Any]:
    """Close or reopen a review; only its own record changes."""
    if state not in STATES:
        raise ReviewError("review state is invalid")
    record = read_record(root, conversation_id, workspace)
    if record is None:
        raise ReviewError("review unavailable")
    if record["state"] != state:
        record = {**record, "state": state, "updated_at": now}
        _write_record(root, record, workspace)
    return record


def _notes(effects: Any) -> dict[str, Any]:
    """Affected notes of a write receipt: names for the card, IDs only to open them."""
    if not isinstance(effects, Mapping) or effects.get("kind") != "affected_notes":
        return {"total": 0, "notes": []}
    notes = [
        {
            "note_id": note["note_id"],
            "name": note["name"],
            "type": note.get("type"),
            "change": note.get("change"),
        }
        for note in effects.get("notes") or ()
        if isinstance(note, Mapping) and isinstance(note.get("name"), str)
    ]
    total = effects.get("total")
    return {"total": total if isinstance(total, int) else len(notes), "notes": notes}


def load_review(root: Path, conversation_id: str, *, workspace: str = "default") -> dict[str, Any]:
    """The review's record with its case, as the page shows it."""
    record = read_record(root, conversation_id, workspace)
    if record is None:
        raise ReviewError("review unavailable")
    case = forge_cases.load_case(
        root, record["request_id"], record["source_conversation_id"], workspace=workspace
    )
    view = {key: record[key] for key in _RECORD_KEYS - {"workspace_digest"}}
    if case is None:
        return view | {"case": None}
    return view | {
        "case": {
            "message": case["message"],
            "created_at": case["created_at"],
            "answer": case["answer"],
            "status": case["status"],
            "saved": case["saved"],
            "affected": _notes(case["effects"]),
            "diagnostics": case["diagnostics"],
            "runtime_version": case["runtime_version"],
        }
    }


def context_turn(root: Path, conversation_id: str, *, workspace: str = "default") -> dict | None:
    """The reviewed case as the oldest turn of the planner's context, or ``None``."""
    try:
        view = load_review(root, conversation_id, workspace=workspace)
    except ReviewError:
        return None
    case = view["case"]
    if case is None:
        return None
    names = ", ".join(note["name"] for note in case["affected"]["notes"])
    lines = [
        "This conversation reviews an earlier request of the person.",
        f"Original request ({case['created_at']}): «{case['message']}»",
        f"Odyssey's answer: «{case['answer']}»",
    ]
    if names:
        lines.append(f"Notes it affected: {names}")
    return {"role": "assistant", "text": "\n".join(lines)}


def with_case(
    root: Path,
    conversation_id: str | None,
    context: Sequence[Mapping[str, str]],
    *,
    workspace: str = "default",
) -> list[dict[str, str]]:
    """Context of a request: in a review, the case first, then the thread's own turns."""
    turns = [dict(turn) for turn in context]
    if not is_review(conversation_id):
        return turns
    case = context_turn(root, str(conversation_id), workspace=workspace)
    return [case, *turns] if case is not None else turns
