"""Which agent a conversation is talking with (user request 21/12/2026).

Every conversation starts with Odyssey. When the existing semantic routing hands a turn to
another agent (today only Hefesto, after the single agent chose SUPPORT and the guide named a
schema change), the conversation records that agent explicitly, with the isolated work it is
bound to (Hefesto's schema draft). The page sends the next messages to that agent until the
person goes back to Odyssey or the routing hands the turn over again. The state lives in a
small record per conversation in the actor's own root, apart from the transcript; legacy
``hefesto-<draft>`` conversations are read as Hefesto's without a record.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from odyssey_core.conversations import ConversationError
from odyssey_core.local_conversations import LocalConversationStore

from . import forge_threads

ODYSSEY = "odyssey"
HEFESTO = "hefesto"
AGENTS = frozenset({ODYSSEY, HEFESTO})
ATHENA_GUIDE = "athena_guide"
# Mnemósine answers in her own role when addressed (Edgar 27/12): turn mode, read-only, no notes.
MNEMOSYNE = "mnemosyne"
# Agents a person may address explicitly with «@Name» (Edgar, 22/12/2026). Data, not routing by
# name: the browser lists these IDs with their visible names; the runtime only checks that the
# chosen ID belongs to the person's authorized agents. Personal agents (Olimpo phase 2) will add
# each person's own agents here.
# Iris answers «@Iris» in her visual mode (Quirón v1, 28/12): illustrations, or charts of notes.
IRIS = "iris"
_NATIVE_ADDRESSABLE = (ODYSSEY, ATHENA_GUIDE, HEFESTO, MNEMOSYNE, IRIS)


class AddressedAgentError(ValueError):
    """The @ selection names no agent this person may address; nothing was received."""


def addressable_agents(actor: str) -> tuple[str, ...]:
    """The agents ``actor`` may address with @: today the conversational native agents."""
    del actor  # every person has the native agents; personal agents arrive in phase 2
    return _NATIVE_ADDRESSABLE


_KEYS = {"conversation_id", "workspace_digest", "agent", "draft_id", "updated_at"}


class ConversationAgentError(ValueError):
    """The conversation's agent state is invalid or cannot change as asked."""


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _path(root: Path, conversation_id: str, workspace: str) -> Path:
    return root / "conversation-agents" / _digest(workspace) / f"{_digest(conversation_id)}.json"


def read_state(root: Path, conversation_id: str, workspace: str = "default") -> dict[str, Any]:
    """The conversation's agent and bound work; Odyssey with nothing bound by default."""
    legacy = forge_threads.draft_id_of(conversation_id)
    if legacy is not None:
        return {"conversation_id": conversation_id, "agent": HEFESTO, "draft_id": legacy}
    path = _path(root, conversation_id, workspace)
    if not path.exists():
        return {"conversation_id": conversation_id, "agent": ODYSSEY, "draft_id": None}
    if path.is_symlink() or path.parent.resolve() != path.parent.absolute():
        raise ConversationAgentError("conversation agent path is unsafe")
    try:
        record = LocalConversationStore._read_json(path)
    except ConversationError as error:
        raise ConversationAgentError("conversation agent state is invalid") from error
    if (
        set(record) != _KEYS
        or record.get("conversation_id") != conversation_id
        or record.get("workspace_digest") != _digest(workspace)
        or record.get("agent") not in AGENTS
        or not (record.get("draft_id") is None or isinstance(record.get("draft_id"), str))
    ):
        raise ConversationAgentError("conversation agent state is invalid")
    return {key: record[key] for key in ("conversation_id", "agent", "draft_id")}


def write_state(
    root: Path,
    conversation_id: str,
    agent: str,
    *,
    draft_id: str | None,
    now: str,
    workspace: str = "default",
) -> dict[str, Any]:
    """Record the conversation's agent; Hefesto needs the draft it works on."""
    if agent not in AGENTS or (agent == HEFESTO and not draft_id):
        raise ConversationAgentError("conversation agent is invalid")
    if forge_threads.draft_id_of(conversation_id) is not None:
        raise ConversationAgentError("a Hefesto conversation keeps its agent")
    record = {
        "conversation_id": conversation_id,
        "workspace_digest": _digest(workspace),
        "agent": agent,
        "draft_id": draft_id,
        "updated_at": now,
    }
    try:
        LocalConversationStore._write(_path(root, conversation_id, workspace), record)
    except ConversationError as error:
        raise ConversationAgentError("conversation agent state could not be written") from error
    return {key: record[key] for key in ("conversation_id", "agent", "draft_id")}


def bound_draft_id(actor: str, conversation_id: str) -> str:
    """The one schema draft a conversation works on, stable across handoffs and reloads."""
    digest = _digest(actor + "\n" + conversation_id)
    return f"forge-{digest[:32]}"


def relayed_turn_id(request_id: str) -> str:
    """Hefesto's turn for a handed-over request: its own ID, derived from the request's."""
    return f"hefesto-{_digest(request_id)[:32]}"


# The person's own agents in an ordinary conversation (#203, 31/12/2026) -----------------------
#
# The single agent decides from the message's meaning that a SUPPORT unit belongs to the mission
# of one of the person's own agents (``personal_agent``); which one is data, decided here without
# AI. Candidates are the person's agents whose scope contains the conversation's origin note and
# the agent that answered last in it. The one that answered last continues (the person chose it,
# or it was the only one); else the only one whose scope holds the note; with several, the
# person is asked and nothing is chosen for them.

PERSONAL_AGENT = "personal_agent"
_PERSONAL_ID = re.compile(r"^pa-[a-z0-9-]{1,60}$")


def is_personal_id(value: Any) -> bool:
    """A personal agent's id (``pa-…``), never a native agent's name."""
    return isinstance(value, str) and _PERSONAL_ID.fullmatch(value) is not None


def choose_personal(candidates: Sequence[Mapping[str, Any]]) -> tuple[str, list[str]]:
    """``("agent", [id])``, ``("choice", [ids…])`` or ``("none", [])``; never a guess."""
    last = [row["agent_id"] for row in candidates if row.get("answered_last")]
    if last:
        return "agent", last[:1]
    in_scope = [row["agent_id"] for row in candidates if row.get("in_scope")]
    if len(in_scope) == 1:
        return "agent", in_scope
    if in_scope:
        return "choice", in_scope
    return "none", []


def candidates_line(candidates: Sequence[Mapping[str, Any]]) -> dict[str, str] | None:
    """One factual context line for the single agent: the person's agents for this conversation."""
    if not candidates:
        return None
    parts = []
    for row in candidates:
        notes = []
        if row.get("in_scope"):
            notes.append("its scope contains the note this conversation was opened from")
        if row.get("answered_last"):
            notes.append("it answered last in this conversation")
        mission = str(row.get("mission") or "").strip()[:300]
        parts.append(
            f"«{row['label']}» (mission: {mission}; " + "; ".join(notes) + ")"
            if mission
            else f"«{row['label']}» (" + "; ".join(notes) + ")"
        )
    return {
        "role": "assistant",
        "text": "The person's own agents for this conversation: " + "; ".join(parts) + ".",
    }
