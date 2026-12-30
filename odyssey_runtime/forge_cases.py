"""Read-only retrieval of the user's own past requests for Hefesto (21/12/2026).

A case is what the account already keeps for one request: the exact message, the answer, the
receipt of effects, and the observable diagnostics (stage explanations, tool names, outcomes),
never private reasoning. Everything is read from the actor's own conversation root, so another
account's history cannot be reached; nothing here writes.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from odyssey_core.conversations import MAIN_CONVERSATION_ID, ConversationError
from odyssey_core.local_conversations import LocalConversationStore

from .delivery_results import DeliveryResultError, LocalDeliveryResultStore

MAX_CANDIDATES = 5
MAX_SCANNED_TURNS = 600
MAX_TEXT_CHARS = 2000
MAX_EXPLANATIONS = 12
_PAGE = 50


def _clip(value: Any, limit: int = MAX_TEXT_CHARS) -> str:
    text = value if isinstance(value, str) else ""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _conversations(root: Path, workspace: str) -> list[str]:
    try:
        rows = LocalConversationStore.list_conversations(
            root, workspace=workspace, include_archived=True
        )
    except ConversationError:
        return []
    return [str(row["conversation_id"]) for row in rows if row.get("conversation_id")]


def _turns(root: Path, conversation_id: str, budget: int) -> list[dict[str, Any]]:
    """Newest-first turns of one conversation, reading at most ``budget`` turns."""
    store = LocalConversationStore(root, conversation_id)
    turns: list[dict[str, Any]] = []
    before = None
    try:
        while len(turns) < budget:
            page = store.load_main_page(limit=min(_PAGE, budget - len(turns)), before=before)
            turns.extend(reversed(page["turns"]))
            if not page["has_older"]:
                break
            before = page["before"]
    except ConversationError:
        pass
    return turns


def _pairs(root: Path, workspace: str) -> list[tuple[str, dict[str, Any], dict[str, Any] | None]]:
    """(conversation, user turn, assistant turn) of the account, newest first, bounded."""
    found: list[tuple[str, dict[str, Any], dict[str, Any] | None]] = []
    budget = MAX_SCANNED_TURNS
    for conversation_id in _conversations(root, workspace):
        if budget <= 0:
            break
        if conversation_id.startswith("hefesto-"):
            continue  # conversations with Hefesto are not cases of Odyssey's behaviour
        turns = _turns(root, conversation_id, budget)
        budget -= len(turns)
        answers = {turn["request_id"]: turn for turn in turns if turn.get("role") == "assistant"}
        for turn in turns:
            if turn.get("role") == "user":
                found.append((conversation_id, turn, answers.get(turn["request_id"])))
    found.sort(key=lambda row: str(row[1].get("created_at") or ""), reverse=True)
    return found


def _summary(conversation_id: str, user: Mapping[str, Any], answer: Mapping[str, Any] | None):
    return {
        "request_id": user["request_id"],
        "conversation_id": conversation_id,
        "created_at": user.get("created_at"),
        "message": _clip(user.get("text"), 300),
        "answer": _clip((answer or {}).get("text"), 300),
    }


def find_cases(
    root: Path,
    *,
    query: str | None = None,
    request_id: str | None = None,
    workspace: str = "default",
) -> list[dict[str, Any]]:
    """Candidates whose request ID matches, or whose message or answer contains every word."""
    words = [word for word in (query or "").casefold().split() if word]
    if not words and not request_id:
        return []
    candidates = []
    for conversation_id, user, answer in _pairs(root, workspace):
        if request_id is not None:
            if user["request_id"] != request_id:
                continue
        else:
            haystack = f"{user.get('text', '')}\n{(answer or {}).get('text', '')}".casefold()
            if not all(word in haystack for word in words):
                continue
        candidates.append(_summary(conversation_id, user, answer))
        if len(candidates) >= MAX_CANDIDATES:
            break
    return candidates


def _observable(trace: Any) -> dict[str, Any]:
    """Explanations, outcomes and tool names an AI stage recorded; arguments stay out."""
    explanations: list[dict[str, str]] = []
    stages: list[dict[str, Any]] = []

    def walk(value: Any, stage: str | None) -> None:
        if isinstance(value, Mapping):
            name = value.get("name") if isinstance(value.get("name"), str) else stage
            if isinstance(value.get("name"), str) and "outcome" in value:
                row = {"name": value["name"], "outcome": value.get("outcome")}
                tools = value.get("tools")
                if isinstance(tools, list):
                    row["tools"] = [tool.get("name") for tool in tools if isinstance(tool, Mapping)]
                stages.append(row)
            explanation = value.get("explanation")
            if isinstance(explanation, str) and explanation.strip():
                if len(explanations) < MAX_EXPLANATIONS:
                    entry = {"stage": name or "", "explanation": _clip(explanation, 800)}
                    if entry not in explanations:
                        explanations.append(entry)
            for key, child in value.items():
                if key not in {"input", "raw_output", "request", "arguments", "reasoning"}:
                    walk(child, name)
        elif isinstance(value, list):
            for child in value:
                walk(child, stage)

    walk(trace, None)
    return {"explanations": explanations, "stages": stages[:40]}


def load_case(
    root: Path,
    request_id: str,
    conversation_id: str = MAIN_CONVERSATION_ID,
    *,
    workspace: str = "default",
) -> dict[str, Any] | None:
    """One request of this account as a case, or ``None`` when it is not in its history."""
    if conversation_id.startswith("hefesto-"):
        return None  # a conversation with Hefesto is not a case of Odyssey's behaviour
    turns = _turns(root, conversation_id, MAX_SCANNED_TURNS)
    user = next(
        (t for t in turns if t.get("role") == "user" and t["request_id"] == request_id), None
    )
    if user is None:
        return None
    answer = next(
        (t for t in turns if t.get("role") == "assistant" and t["request_id"] == request_id),
        None,
    )
    diagnostics: dict[str, Any] = {"available": False, "explanations": [], "stages": []}
    version = None
    store = LocalDeliveryResultStore(root / "delivery-results")
    try:
        fingerprint = store.fingerprint(user["text"], conversation_id)
        traces = []
        partial = store.load_incremental_diagnostic_trace(request_id, fingerprint)
        if partial is not None:
            traces.append(partial)
        delivered = store.load(request_id, fingerprint)
        if delivered is not None:
            traces.append({"delivery": delivered})
        if traces:
            observed = _observable(traces)
            diagnostics = {"available": bool(observed["explanations"] or observed["stages"])}
            diagnostics |= observed
        for trace in traces:
            stamped = trace.get("runtime_version") if isinstance(trace, Mapping) else None
            version = version or (stamped if isinstance(stamped, str) else None)
    except (DeliveryResultError, ValueError, OSError):
        pass
    answer = answer or {}
    return {
        "request_id": request_id,
        "conversation_id": conversation_id,
        "created_at": user.get("created_at"),
        "message": user["text"],
        "answer": _clip(answer.get("text")),
        "status": answer.get("status"),
        "effects": answer.get("note_result_snapshot") or answer.get("request_detail"),
        # Only a write receipt («affected_notes») means the request already changed notes;
        # a READ answer keeps a result list under the same key.
        "saved": (answer.get("note_result_snapshot") or {}).get("kind") == "affected_notes",
        "diagnostics": diagnostics,
        "runtime_version": version,
    }
