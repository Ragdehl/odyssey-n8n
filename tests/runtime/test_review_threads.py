"""«Review result» threads (design approved 21/12/2026), synthetic histories only.

Opening a review creates an independent thread with a fixed question (no AI), keeps the case,
title and the review's own state across reloads, never changes the reviewed conversation or the
vault, and stays inside the account. The case reaches the planner as the oldest context turn.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore
from odyssey_runtime import review_threads
from odyssey_runtime.composition import RuntimeComposition
from odyssey_runtime.public_edge import validate_notes

ALEX = "0f3c6a1e-2b7d-4c8e-9a41-5d6e7f809a1b"
BEA = "7b2e9c4d-1a3f-4e5b-8c6d-9e0f1a2b3c4d"
NOW = "2026-12-21T22:30:00+01:00"


def _history(state: Path) -> ConversationRootResolver:
    resolver = ConversationRootResolver(state)
    root = resolver.resolve(ALEX)
    LocalConversationStore.save_interface_language(root, "es")
    LocalConversationStore.create_conversation(root, now=NOW, conversation_id="thread-trip")
    store = LocalConversationStore(root, "thread-trip")
    store.append_turn(
        request_id="req-trip",
        role="user",
        text="Viaje a Madrid con mi familia el viernes",
        created_at="2026-12-21T21:57:00+01:00",
    )
    store.append_turn(
        request_id="req-trip",
        role="assistant",
        text="He anotado el viaje del viernes.",
        created_at="2026-12-21T21:57:40+01:00",
        status="completed",
        note_result_snapshot={
            "version": 3,
            "kind": "affected_notes",
            "executed_at": "2026-12-21T21:57:39+01:00",
            "note_ids": ["note-trip"],
            "total": 1,
            "truncated": False,
            "notes": [
                {
                    "note_id": "note-trip",
                    "name": "Viaje a Madrid",
                    "type": "event",
                    "change": "created",
                    "facts": ["Viaje a Madrid con mi familia el viernes."],
                }
            ],
        },
    )
    return resolver


def _files(path: Path) -> dict[str, str]:
    return {
        str(item.relative_to(path)): hashlib.sha256(item.read_bytes()).hexdigest()
        for item in sorted(path.rglob("*"))
        if item.is_file()
    }


def test_opening_a_review_creates_its_own_thread_and_leaves_the_original_untouched(tmp_path):
    resolver = _history(tmp_path / "state")
    root = resolver.resolve(ALEX)
    before = _files(root)
    record = review_threads.open_review(
        root, request_id="req-trip", source_conversation_id="thread-trip", now=NOW
    )
    assert record["conversation_id"].startswith("review-")
    assert record["title"] == "Viaje a Madrid con mi familia el viernes"
    assert record["state"] == "open"
    turns = LocalConversationStore(root, record["conversation_id"]).load_main_page(limit=10)[
        "turns"
    ]
    assert [(turn["role"], turn["text"]) for turn in turns] == [
        ("assistant", "¿Qué ha pasado? ¿Qué esperabas?")
    ]
    source = LocalConversationStore(root, "thread-trip").load_main_page(limit=10)["turns"]
    assert len(source) == 2, "the reviewed conversation gains nothing"
    # Opening it again is the same review, with one opening question.
    again = review_threads.open_review(
        root, request_id="req-trip", source_conversation_id="thread-trip", now=NOW
    )
    assert again == record
    assert (
        len(
            LocalConversationStore(root, record["conversation_id"]).load_main_page(limit=10)[
                "turns"
            ]
        )
        == 1
    )
    after = _files(root)
    changed = [key for key, value in before.items() if after.get(key) != value]
    assert changed == [], "no existing file changes"
    added = [key for key in after if key not in before]
    # New files are only the review's own thread and its record.
    thread = LocalConversationStore(root, record["conversation_id"])._main_directory().parent
    own = str(thread.relative_to(root))
    assert added and all(key.startswith((own + "/", "reviews/")) for key in added), added


def test_case_title_and_state_persist_and_close_never_touches_the_case(tmp_path):
    resolver = _history(tmp_path / "state")
    root = resolver.resolve(ALEX)
    record = review_threads.open_review(
        root, request_id="req-trip", source_conversation_id="thread-trip", now=NOW
    )
    view = review_threads.load_review(root, record["conversation_id"])
    case = view["case"]
    assert case["message"] == "Viaje a Madrid con mi familia el viernes"
    assert case["answer"] == "He anotado el viaje del viernes."
    assert case["affected"] == {
        "total": 1,
        "notes": [
            {"note_id": "note-trip", "name": "Viaje a Madrid", "type": "event", "change": "created"}
        ],
    }
    closed = review_threads.set_state(root, record["conversation_id"], "closed", now=NOW)
    assert closed["state"] == "closed"
    # A reload reads the durable record again.
    assert review_threads.load_review(root, record["conversation_id"])["state"] == "closed"
    assert review_threads.load_review(root, record["conversation_id"])["case"] == case
    reopened = review_threads.set_state(root, record["conversation_id"], "open", now=NOW)
    assert reopened["state"] == "open"
    with pytest.raises(review_threads.ReviewError):
        review_threads.set_state(root, record["conversation_id"], "resolved", now=NOW)


def test_reviews_stay_inside_the_account_and_reject_tampering(tmp_path):
    resolver = _history(tmp_path / "state")
    alex, bea = resolver.resolve(ALEX), resolver.resolve(BEA)
    record = review_threads.open_review(
        alex, request_id="req-trip", source_conversation_id="thread-trip", now=NOW
    )
    with pytest.raises(review_threads.ReviewError):
        review_threads.load_review(bea, record["conversation_id"])
    with pytest.raises(review_threads.ReviewError):
        review_threads.open_review(
            bea, request_id="req-trip", source_conversation_id="thread-trip", now=NOW
        )
    with pytest.raises(review_threads.ReviewError):
        review_threads.open_review(
            alex,
            request_id="review-opening",
            source_conversation_id=record["conversation_id"],
            now=NOW,
        )
    with pytest.raises(review_threads.ReviewError):
        review_threads.open_review(
            alex, request_id="req-missing", source_conversation_id="thread-trip", now=NOW
        )
    path = next((alex / "reviews").rglob("*.json"))
    path.write_text(path.read_text().replace('"open"', '"resolved"'), encoding="utf-8")
    with pytest.raises(review_threads.ReviewError):
        review_threads.load_review(alex, record["conversation_id"])


def test_the_case_is_the_oldest_context_turn_of_a_review_only(tmp_path):
    resolver = _history(tmp_path / "state")
    root = resolver.resolve(ALEX)
    record = review_threads.open_review(
        root, request_id="req-trip", source_conversation_id="thread-trip", now=NOW
    )
    context = review_threads.with_case(
        root, record["conversation_id"], [{"role": "user", "text": "Solo eran mis hijos"}]
    )
    assert context[0]["role"] == "assistant"
    assert "«Viaje a Madrid con mi familia el viernes»" in context[0]["text"]
    assert "«He anotado el viaje del viernes.»" in context[0]["text"]
    assert "Viaje a Madrid" in context[0]["text"]
    assert context[1:] == [{"role": "user", "text": "Solo eran mis hijos"}]
    ordinary = [{"role": "user", "text": "hola"}]
    assert review_threads.with_case(root, "thread-trip", ordinary) == ordinary


def _runtime(resolver: ConversationRootResolver) -> RuntimeComposition:
    # No Notes service and no executor: a review neither reads nor writes the vault.
    return RuntimeComposition(
        core_execute=lambda *args: pytest.fail("no request runs when a review opens"),
        refresh_indexes=lambda: pytest.fail("no index refresh"),
        notes_service=None,
        conversation_root_resolver=resolver,
    )


def test_runtime_operations_list_and_context(tmp_path):
    resolver = _history(tmp_path / "state")
    runtime = _runtime(resolver)
    alex, bea = AuthenticatedActorContext(ALEX), AuthenticatedActorContext(BEA)
    opened = runtime.notes(
        "review_open",
        {"request_id": "req-trip", "conversation_id": "thread-trip"},
        authenticated_actor=alex,
    )
    review_id = opened["review"]["conversation_id"]
    assert opened["kind"] == "review_open"
    assert opened["review"]["case"]["affected"]["notes"][0]["name"] == "Viaje a Madrid"
    assert "workspace_digest" not in opened["review"]
    listed = {item["conversation_id"]: item for item in runtime.list_conversations(alex)}
    assert listed[review_id]["review"] == {
        "title": "Viaje a Madrid con mi familia el viernes",
        "state": "open",
        "request_id": "req-trip",
        "source_conversation_id": "thread-trip",
    }
    assert "review" not in listed["thread-trip"]
    closed = runtime.notes(
        "review_state", {"conversation_id": review_id, "state": "closed"}, authenticated_actor=alex
    )
    assert closed["review"]["state"] == "closed"
    with pytest.raises(ValueError, match="Review is unavailable"):
        runtime.notes("review_load", {"conversation_id": review_id}, authenticated_actor=bea)
    with pytest.raises(ValueError, match="Review payload is invalid"):
        runtime.notes(
            "review_open",
            {"request_id": "req-trip", "conversation_id": "thread-trip", "x": "1"},
            authenticated_actor=alex,
        )
    context = runtime.recent_conversation_context(review_id, authenticated_actor=alex)
    assert "Viaje a Madrid con mi familia el viernes" in context[0]["text"]
    assert context[1]["text"] == "¿Qué ha pasado? ¿Qué esperabas?"


def test_edge_forwards_review_operations_and_rejects_extra_fields():
    assert validate_notes(
        {"operation": "review_open", "request_id": "r", "conversation_id": "c"}
    ) == {"operation": "review_open", "request_id": "r", "conversation_id": "c"}
    assert validate_notes({"operation": "review_load", "conversation_id": "c"}) is not None
    assert (
        validate_notes({"operation": "review_state", "conversation_id": "c", "state": "closed"})
        is not None
    )
    assert validate_notes({"operation": "review_load", "conversation_id": "c", "x": 1}) is None
