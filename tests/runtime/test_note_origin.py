"""Threads opened from a note's «+» (Edgar, 22/12/2026; docs/architecture/hades-note-origin-fact.md).

The browser sends the origin note's stable ID with the thread's first request. The runtime only
checks that it is an active note this person can open, records it beside the conversation, keeps
it on the durable receipt and gives the planner one factual context line. The message is the
person's text, unchanged; what it is about is still the planner's decision.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.note_queries import NotesQueryError
from odyssey_runtime import note_origins
from tests.runtime.test_addressed_agent import _runtime
from tests.runtime.test_runtime_process_safety import USER_A


class _Notes:
    """Active notes this person can open; anything else is unavailable, as in NotesQueryService."""

    notes = {"viladrau": ("Viladrau", "location"), "raquel-sint": ("Raquel Sint", "person")}

    def detail(self, note_id):
        if note_id not in self.notes:
            raise NotesQueryError("Note is unavailable")
        name, kind = self.notes[note_id]
        return SimpleNamespace(note=SimpleNamespace(id=note_id, name=name, type=kind))


def _with_notes(tmp_path, receipts):
    runtime = _runtime(tmp_path, receipts)
    runtime.notes_service = _Notes()
    return runtime


def test_the_origin_note_reaches_the_receipt_and_the_planner_context(tmp_path) -> None:
    receipts: list[dict] = []
    runtime = _with_notes(tmp_path, receipts)
    actor = AuthenticatedActorContext(USER_A)
    result = runtime.execute_product(
        "Es un pueblo que está en Cataluña.", "r1", "t1", actor, None, origin_note_id="viladrau"
    )
    assert result["status"] == "completed"
    receipt = receipts[0]
    assert receipt["origin_note_id"] == "viladrau"
    # The person's text is kept as written; the origin is a separate, factual context line.
    assert receipt["message"] == "Es un pueblo que está en Cataluña."
    first = receipt["conversation_context"][0]
    assert first["role"] == "assistant"
    assert "«Viladrau»" in first["text"] and "viladrau" in first["text"]
    assert "location" in first["text"]
    # Later requests in the same thread keep the origin without sending it again.
    runtime.execute_product("Tiene unos 200 habitantes.", "r2", "t1", actor, None)
    assert receipts[1]["conversation_context"][0] == first
    assert "origin_note_id" not in receipts[1]


def test_the_thread_page_and_list_name_the_origin_note(tmp_path) -> None:
    runtime = _with_notes(tmp_path, [])
    actor = AuthenticatedActorContext(USER_A)
    runtime.execute_product(
        "Trabaja en Vic.", "r1", "t1", actor, None, origin_note_id="raquel-sint"
    )
    root = runtime.conversation_root_resolver.resolve(USER_A)
    assert note_origins.read_origin(root, "t1", runtime.queue_workspace) == {
        "note_id": "raquel-sint",
        "name": "Raquel Sint",
        "type": "person",
    }
    item: dict = {"conversation_id": "t1"}
    runtime._review_list_state(root, item)
    assert item["origin_note"]["note_id"] == "raquel-sint"
    plain: dict = {"conversation_id": "other"}
    runtime._review_list_state(root, plain)
    assert "origin_note" not in plain


@pytest.mark.parametrize("note_id", ["missing-note", "deleted-note"])
def test_an_unavailable_note_is_refused_before_receipt(tmp_path, note_id) -> None:
    receipts: list[dict] = []
    runtime = _with_notes(tmp_path, receipts)
    with pytest.raises(note_origins.NoteOriginError):
        runtime.execute_product(
            "hola", "r1", "t1", AuthenticatedActorContext(USER_A), None, origin_note_id=note_id
        )
    assert receipts == []
    root = runtime.conversation_root_resolver.resolve(USER_A)
    assert not root.exists() or not list(root.rglob("*.json"))


def test_an_origin_needs_a_conversation(tmp_path) -> None:
    runtime = _with_notes(tmp_path, [])
    with pytest.raises(note_origins.NoteOriginError):
        runtime.execute_product(
            "hola", "r1", None, AuthenticatedActorContext(USER_A), None, origin_note_id="viladrau"
        )


def test_a_thread_keeps_the_note_it_was_opened_from(tmp_path) -> None:
    runtime = _with_notes(tmp_path, [])
    actor = AuthenticatedActorContext(USER_A)
    runtime.execute_product("uno", "r1", "t1", actor, None, origin_note_id="viladrau")
    runtime.execute_product("dos", "r2", "t1", actor, None, origin_note_id="viladrau")
    with pytest.raises(note_origins.NoteOriginError):
        runtime.execute_product("tres", "r3", "t1", actor, None, origin_note_id="raquel-sint")


def test_an_ordinary_thread_has_no_origin_line(tmp_path) -> None:
    receipts: list[dict] = []
    runtime = _with_notes(tmp_path, receipts)
    runtime.execute_product("hola", "r1", "t1", AuthenticatedActorContext(USER_A), None)
    assert "origin_note_id" not in receipts[0]
    assert all(
        "opened this conversation" not in t["text"] for t in receipts[0]["conversation_context"]
    )
