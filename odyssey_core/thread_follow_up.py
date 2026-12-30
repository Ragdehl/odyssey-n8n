"""Follow-up state of a conversation: is anything left to do in it, apart from its turns' state.

The technical state of a turn says whether a request ran. The follow-up state says whether the
conversation still needs the person: a fact it wrote whose reference is still unresolved now, a
turn that asked for clarification or did not finish, or a conversational agent whose own state
awaits the person. It is derived from the facts as they are now, never copied from a snapshot,
and no AI runs to compute it. An explicit close is the person's decision: it never resolves an
identity and never changes a fact.

Which facts belong to a conversation is what its own turns recorded: the ``fact_occurrences``
(note ID and locator) of their version-3 ``affected_notes`` snapshots. A reference is pending
when it has no target, or its target note is no longer available, exactly as the Notes view
shows a grey chip. A fact that no longer exists (deleted or moved) and a note that no longer
exists are not pending. A conversation whose writes predate those snapshots cannot be derived.
"""

from __future__ import annotations

import hashlib
import sqlite3
from collections import OrderedDict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from odyssey_core.atomic_facts import AtomicFactError, parse_atomic_facts
from odyssey_core.notes import NoteFormatError, parse_note

STATES = ("pending", "resolved", "closed", "unknown")
# Technical turn outcomes that leave the conversation waiting for the person.
_UNFINISHED_TURN = frozenset({"needs_attention", "clarification", "partial", "failed", "error"})
_SQL_CHUNK = 400


@dataclass(slots=True)
class ConversationFacts:
    """The facts a conversation's own turns recorded, and whether that record is complete."""

    occurrences: dict[str, set[str]] = field(default_factory=dict)
    derivable: bool = True

    def add_snapshot(self, snapshot: Any) -> None:
        """Take the facts of one turn's result snapshot; older write snapshots are opaque."""
        if not isinstance(snapshot, Mapping) or snapshot.get("kind") != "affected_notes":
            return
        notes = snapshot.get("notes")
        if snapshot.get("version") != 3 or not isinstance(notes, list) or snapshot.get("truncated"):
            self.derivable = False
            return
        for note in notes:
            if not isinstance(note, Mapping) or not isinstance(note.get("note_id"), str):
                self.derivable = False
                continue
            occurrences = note.get("fact_occurrences")
            if occurrences is None:
                if note.get("facts"):
                    self.derivable = False
                continue
            for item in occurrences:
                locator = item.get("locator") if isinstance(item, Mapping) else None
                if isinstance(locator, str) and locator:
                    self.occurrences.setdefault(note["note_id"], set()).add(locator)


@dataclass(frozen=True, slots=True)
class PendingReferences:
    """Counts only: no mention, name or fact text leaves this boundary."""

    references: int = 0
    groups: int = 0


class FactReferenceReader:
    """Read the current references of a conversation's facts from the Markdown that holds them.

    Note IDs map to paths through the derived Notes index (deleted notes are not in it). Each
    note is read as it is now; its parsed references are cached by ``(path, source hash)``, so
    an edit made anywhere (Odyssey, Hades, Cronos or another editor) is seen at the next read.
    """

    def __init__(self, repository: Any, index_path: Path | None, *, max_entries: int = 4096):
        self.repository = repository
        self.index_path = index_path
        self.max_entries = max_entries
        self._cache: OrderedDict[tuple[str, str], dict[str, tuple[tuple[Any, Any], ...]]] = (
            OrderedDict()
        )

    def _index_rows(self, sql: str, ids: Sequence[str]) -> list[tuple[Any, ...]]:
        if self.index_path is None or not ids:
            return []
        rows: list[tuple[Any, ...]] = []
        with sqlite3.connect(f"file:{self.index_path}?mode=ro", uri=True) as connection:
            for start in range(0, len(ids), _SQL_CHUNK):
                chunk = list(ids[start : start + _SQL_CHUNK])
                placeholders = ",".join("?" for _ in chunk)
                rows.extend(connection.execute(sql.format(placeholders), chunk))
        return rows

    def _facts(self, note_id: str, path: str) -> dict[str, tuple[tuple[Any, Any], ...]] | None:
        try:
            raw = self.repository.read_text(path)
        except Exception:  # unavailable now: its facts are ignored, as for a removed note
            return None
        key = (path, hashlib.sha256(raw.encode("utf-8")).hexdigest())
        cached = self._cache.get(key)
        if cached is not None:
            self._cache.move_to_end(key)
            return cached
        try:
            note = parse_note(raw)
            if note.metadata.get("id") != note_id or note.metadata.get("deleted") is True:
                return None
            facts = parse_atomic_facts(note.content)
        except (NoteFormatError, AtomicFactError, ValueError):
            return None
        parsed = {
            fact.locator: tuple((ref.target_id, ref.group_id) for ref in fact.references)
            for fact in facts
        }
        self._cache[key] = parsed
        while len(self._cache) > self.max_entries:
            self._cache.popitem(last=False)
        return parsed

    def pending(
        self, conversations: Mapping[str, ConversationFacts]
    ) -> dict[str, PendingReferences]:
        """Pending references per conversation, reading each touched note once."""
        note_ids = sorted({note for facts in conversations.values() for note in facts.occurrences})
        paths = dict(self._index_rows("SELECT id, path FROM notes WHERE id IN ({})", note_ids))
        current = {
            note_id: facts
            for note_id in note_ids
            if note_id in paths and (facts := self._facts(note_id, str(paths[note_id]))) is not None
        }
        targets = sorted(
            {
                target
                for facts in current.values()
                for refs in facts.values()
                for target, _group in refs
                if target is not None
            }
        )
        available = {
            row[0] for row in self._index_rows("SELECT id FROM notes WHERE id IN ({})", targets)
        }
        result: dict[str, PendingReferences] = {}
        for conversation_id, facts in conversations.items():
            references = 0
            groups: set[tuple[str, str, str]] = set()
            for note_id, locators in facts.occurrences.items():
                for locator in locators:
                    for target, group in current.get(note_id, {}).get(locator, ()):
                        if target is None or target not in available:
                            references += 1
                            if group is not None:
                                groups.add((note_id, locator, group))
            result[conversation_id] = PendingReferences(references, len(groups))
        return result


@dataclass(frozen=True, slots=True)
class FollowUpInputs:
    """What one conversation contributes besides its facts (all already recorded)."""

    last_status: str | None = None
    last_speaker_id: str | None = None
    user_turns: int = 0
    agent_state: str | None = None  # "pending" | "resolved" | "closed" from an agent's own state
    closed_at_user_turns: int | None = None  # explicit close, with the user turns it saw


def derive(
    inputs: FollowUpInputs, facts: ConversationFacts, pending: PendingReferences
) -> dict[str, Any]:
    """The follow-up view: state, counts and why it is pending (reasons are codes, not text)."""
    reasons: list[str] = []
    if pending.references:
        reasons.append("references")
    if inputs.last_status in _UNFINISHED_TURN:
        reasons.append("turn")
    if inputs.agent_state == "pending":
        reasons.append("agent")
    closed = inputs.agent_state == "closed" or (
        inputs.closed_at_user_turns is not None and inputs.closed_at_user_turns >= inputs.user_turns
    )
    if closed:
        state = "closed"
    elif reasons:
        state = "pending"
    elif not facts.derivable:
        state = "unknown"
    else:
        state = "resolved"
    return {
        "state": state,
        "pending_references": pending.references,
        "pending_groups": pending.groups,
        "reasons": reasons,
        "derivable": facts.derivable,
    }


def facts_of_turns(turns: Iterable[Mapping[str, Any]]) -> ConversationFacts:
    """Collect the facts recorded by a conversation's assistant turns."""
    facts = ConversationFacts()
    for turn in turns:
        if turn.get("role") == "assistant":
            facts.add_snapshot(turn.get("note_result_snapshot"))
    return facts
