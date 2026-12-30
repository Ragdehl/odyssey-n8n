"""Regression «mi familia» (DEV 21/12): a collective mention stayed as plain text in a fact.

Origin: user, DEV 21/12 17:03 (`web-…`). After a manual group correction, a later fact
kept «mi familia» as plain text and there was no way to link that exact fragment. Phase 1 of the
fact-span design lets the person anchor it explicitly. Synthetic, offline, no AI.

Oracle by consequences, through the runtime operation the web uses:
- the wording of the fact never changes; only its references do;
- a fragment left pending makes the thread that wrote the fact pending again; linking it to a
  group of existing notes resolves the thread; undo (``clear``) is the exact inverse;
- counterexample: an ambiguous fragment (twice in the fact) is refused and changes nothing,
  neither the note nor the thread's follow-up.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from odyssey_core.atomic_facts import append_atomic_facts, parse_atomic_facts
from odyssey_core.context import ContextIndex
from odyssey_core.direct_note_mutations import DirectNoteMutationError, DirectNoteMutationService
from odyssey_core.local_conversations import ConversationRootResolver
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.notes import parse_note
from odyssey_core.storage import VaultRepository
from odyssey_runtime.composition import AuthenticatedActorContext, RuntimeComposition
from tests.core.test_thread_follow_up import NOW, SCHEMA, Embedder, _snapshot, _write

ACTOR = "0f3c6a1e-2b7d-4c8e-9a41-5d6e7f809a1b"
REQUEST = "web-span-family"
PATH = "people/ana.md"
LOCATOR = f"{REQUEST}:0"
WORDING = "Ana fue a la playa con mi familia y luego con mi familia cenó."
SIMPLE = "Ana fue a la playa con mi familia."


def _runtime(tmp_path: Path, wording: str):
    vault = tmp_path / "vault"
    _write(vault, "people/leo.md", "leo", "Leo", "")
    _write(vault, "people/mia.md", "mia", "Mia", "")
    _write(vault, PATH, "ana", "Ana", append_atomic_facts("", (wording,), REQUEST, (0,), NOW))
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(repository, SCHEMA, Embedder())
    notes = NotesQueryService(repository, SCHEMA, index)
    runtime = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        refresh_affected_indexes=lambda ids: index.refresh_notes(
            repository, SCHEMA, Embedder(), note_ids=ids
        ),
        notes_service=notes,
        canonical_schema=SCHEMA,
        direct_notes_mutations=DirectNoteMutationService(repository, SCHEMA, notes, None),
        notes_mutation_actor=lambda actor, principal: "test",
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )
    actor = AuthenticatedActorContext(ACTOR)
    runtime.create_conversation(actor, conversation_id="thread-span")
    runtime.append_conversation_turn(
        "thread-span", REQUEST, "user", wording, authenticated_actor=actor
    )
    runtime.append_conversation_turn(
        "thread-span",
        REQUEST,
        "assistant",
        "Guardado.",
        status="completed",
        note_result_snapshot=_snapshot(locators=(LOCATOR,)),
        authenticated_actor=actor,
    )
    return runtime, repository, actor


def _anchor(runtime, repository, actor, request_id, mention, **mode):
    raw = repository.read_text(PATH)
    return runtime.notes(
        "anchor_fact_span",
        {
            "note_id": "ana",
            "fact_locator": LOCATOR,
            "mention": mention,
            "expected_revision": parse_note(raw).metadata["revision"],
            "expected_source_hash": hashlib.sha256(raw.encode()).hexdigest(),
            "request_id": request_id,
            **mode,
        },
        authenticated_actor=actor,
    )


def _fact(repository):
    return parse_atomic_facts(parse_note(repository.read_text(PATH)).content)[0]


def _follow_up(runtime, actor):
    listed = next(
        item
        for item in runtime.list_conversations(actor)
        if item["conversation_id"] == "thread-span"
    )["follow_up"]
    assert runtime.load_conversation("thread-span", actor)["follow_up"] == listed
    return listed


def test_pending_then_group_then_undo_keeps_wording_and_moves_the_thread(tmp_path):
    runtime, repository, actor = _runtime(tmp_path, SIMPLE)
    assert _follow_up(runtime, actor)["state"] == "resolved", "plain text is not a reference"

    _anchor(runtime, repository, actor, "span-1", "mi familia", pending=True)
    fact = _fact(repository)
    assert fact.text == SIMPLE
    assert [(ref.mention, ref.target_id) for ref in fact.references] == [("mi familia", None)]
    view = _follow_up(runtime, actor)
    assert (view["state"], view["pending_references"]) == ("pending", 1)

    _anchor(runtime, repository, actor, "span-2", "mi familia", clear=True)
    _anchor(runtime, repository, actor, "span-3", "mi familia", target_ids=["leo", "mia"])
    fact = _fact(repository)
    assert fact.text == SIMPLE
    assert {ref.target_id for ref in fact.references if ref.group_id} == {"leo", "mia"}
    assert _follow_up(runtime, actor)["state"] == "resolved"
    assert {item.source.id for item in runtime.notes_service.backlinks("leo").items} >= {"ana"}

    _anchor(runtime, repository, actor, "span-4", "mi familia", clear=True)
    assert _fact(repository).text == SIMPLE and _fact(repository).references == ()
    assert _follow_up(runtime, actor)["state"] == "resolved"


def test_an_ambiguous_fragment_is_refused_and_changes_nothing(tmp_path):
    runtime, repository, actor = _runtime(tmp_path, WORDING)
    before, view = repository.read_text(PATH), _follow_up(runtime, actor)
    with pytest.raises(DirectNoteMutationError, match="FACT_SPAN_NOT_UNIQUE"):
        _anchor(runtime, repository, actor, "span-x", "mi familia", pending=True)
    assert repository.read_text(PATH) == before
    assert _follow_up(runtime, actor) == view
    # A longer, unique selection works and leaves the rest of the wording untouched.
    _anchor(runtime, repository, actor, "span-y", "luego con mi familia", pending=True)
    assert _fact(repository).text == WORDING
    assert json.dumps(_follow_up(runtime, actor)["state"]) == '"pending"'
