"""Follow-up state through the runtime: list, load, close and reopen (synthetic, offline).

Every conversation belongs to one synthetic actor's root; nothing here runs an AI or writes a
fact. Reviews and Hefesto conversations keep their own explicit decisions as the source.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from odyssey_core.forge import ForgeDraftRepository
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore
from odyssey_core.note_queries import NotesQueryService
from odyssey_runtime import forge_threads
from odyssey_runtime.composition import AuthenticatedActorContext, RuntimeComposition
from odyssey_runtime.forge import HefestoEvolver
from tests.core.test_thread_follow_up import NOW, REQUEST, SCHEMA, _snapshot, _vault

ALEX = "0f3c6a1e-2b7d-4c8e-9a41-5d6e7f809a1b"
BEA = "7b2e9c4d-1a3f-4e5b-8c6d-9e0f1a2b3c4d"


def _runtime(tmp_path: Path):
    repository, index = _vault(tmp_path)
    schema_path = tmp_path / "note-schema.json"
    schema_path.write_text(__import__("json").dumps(SCHEMA), encoding="utf-8")
    runtime = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=NotesQueryService(repository, SCHEMA, index),
        canonical_schema=SCHEMA,
        forge_repository=ForgeDraftRepository(tmp_path / "forge.sqlite3"),
        hefesto_evolver=HefestoEvolver(
            synthetic=lambda *args: {
                "assistant_text": "Propuesta lista.",
                "explanation": "synthetic",
                "goal": "g",
                "assessment": "not_simulated",
                "outcome": "no_change",
                "example_messages": [],
                "simulations": [],
            }
        ),
        forge_simulator=lambda *args: {"state": "simulated", "effects": []},
        canonical_schema_path=schema_path,
        publish_schema_indexes=lambda candidate: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )
    return runtime, repository


def _write_thread(runtime, actor, conversation_id="thread-family", *, status="completed"):
    runtime.create_conversation(actor, conversation_id=conversation_id)
    runtime.append_conversation_turn(
        conversation_id, REQUEST, "user", "Fui a la playa con mi familia", authenticated_actor=actor
    )
    runtime.append_conversation_turn(
        conversation_id,
        REQUEST,
        "assistant",
        "Guardado.",
        status=status,
        note_result_snapshot=_snapshot(),
        authenticated_actor=actor,
    )


def _listed(runtime, actor, conversation_id="thread-family"):
    items = runtime.list_conversations(actor)
    return next(item for item in items if item["conversation_id"] == conversation_id)


def _loaded(runtime, actor, conversation_id="thread-family"):
    return runtime.load_conversation(conversation_id, actor)["follow_up"]


def test_a_completed_write_with_a_grey_reference_is_pending_in_list_and_load(tmp_path):
    runtime, _repository = _runtime(tmp_path)
    alex = AuthenticatedActorContext(ALEX)
    _write_thread(runtime, alex)
    item = _listed(runtime, alex)
    assert item["status"] == "completed", "the technical state is unchanged"
    assert item["follow_up"] == {
        "state": "pending",
        "pending_references": 2,
        "pending_groups": 1,
        "reasons": ["references"],
        "derivable": True,
    }
    assert "_follow_up" not in item and "_pending_request" not in item
    assert _loaded(runtime, alex) == item["follow_up"]
    # The view carries counts only: no mention, name or fact text.
    assert "family" not in str(item["follow_up"]) and "familia" not in str(item["follow_up"])


def test_an_external_edit_resolves_it_and_reload_shows_it(tmp_path):
    runtime, repository = _runtime(tmp_path)
    alex = AuthenticatedActorContext(ALEX)
    _write_thread(runtime, alex)
    raw = repository.read_text("people/ana.md")
    (repository.root / "people/ana.md").write_text(
        raw.replace('"target_id":null', '"target_id":"mia"'), encoding="utf-8"
    )
    assert _listed(runtime, alex)["follow_up"]["state"] == "resolved"
    assert _loaded(runtime, alex)["state"] == "resolved"


def test_close_keeps_references_grey_survives_restart_and_a_new_message_reopens(tmp_path):
    runtime, repository = _runtime(tmp_path)
    alex = AuthenticatedActorContext(ALEX)
    _write_thread(runtime, alex)
    before = repository.read_text("people/ana.md")
    closed = runtime.notes(
        "follow_up",
        {"conversation_id": "thread-family", "state": "closed"},
        authenticated_actor=alex,
    )
    assert closed["kind"] == "follow_up"
    assert (closed["follow_up"]["state"], closed["follow_up"]["pending_references"]) == (
        "closed",
        2,
    )
    assert repository.read_text("people/ana.md") == before, "closing never changes a fact"
    assert _listed(runtime, alex)["follow_up"]["state"] == "closed"
    assert _loaded(runtime, alex)["state"] == "closed"
    # A restarted runtime over the same files keeps the person's decision.
    restarted = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=runtime.notes_service,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )
    assert _loaded(restarted, alex)["state"] == "closed"
    # The same decision again is a no-op; reopening and closing are both explicit.
    runtime.notes(
        "follow_up",
        {"conversation_id": "thread-family", "state": "closed"},
        authenticated_actor=alex,
    )
    runtime.append_conversation_turn(
        "thread-family", "web-next", "user", "Y otra cosa", authenticated_actor=alex
    )
    assert _listed(runtime, alex)["follow_up"]["state"] == "pending"
    reopened = runtime.notes(
        "follow_up", {"conversation_id": "thread-family", "state": "open"}, authenticated_actor=alex
    )
    assert reopened["follow_up"]["state"] == "pending"


def test_another_actor_can_neither_read_nor_close_it_and_payloads_are_exact(tmp_path):
    runtime, _ = _runtime(tmp_path)
    alex, bea = AuthenticatedActorContext(ALEX), AuthenticatedActorContext(BEA)
    _write_thread(runtime, alex)
    with pytest.raises(ValueError):
        runtime.notes(
            "follow_up",
            {"conversation_id": "thread-family", "state": "closed"},
            authenticated_actor=bea,
        )
    assert all(
        item["conversation_id"] != "thread-family" for item in runtime.list_conversations(bea)
    )
    for payload in (
        {"conversation_id": "thread-family"},
        {"conversation_id": "thread-family", "state": "resolved"},
        {"conversation_id": "thread-family", "state": "closed", "note_id": "ana"},
    ):
        with pytest.raises(ValueError):
            runtime.notes("follow_up", payload, authenticated_actor=alex)


def test_unfinished_turn_is_pending_and_archived_threads_are_not_computed(tmp_path):
    runtime, _ = _runtime(tmp_path)
    alex = AuthenticatedActorContext(ALEX)
    _write_thread(runtime, alex, "thread-ask", status="needs_attention")
    assert _listed(runtime, alex, "thread-ask")["follow_up"]["reasons"] == ["references", "turn"]
    root = ConversationRootResolver(tmp_path / "state").resolve(ALEX)
    LocalConversationStore.archive_conversation(root, "thread-ask", now=NOW, workspace="vault")
    archived = next(
        item
        for item in runtime.list_conversations(alex, include_archived=True)
        if item["conversation_id"] == "thread-ask"
    )
    assert "follow_up" not in archived


def test_a_review_stays_pending_until_closed_and_closes_through_its_own_state(tmp_path):
    runtime, _ = _runtime(tmp_path)
    alex = AuthenticatedActorContext(ALEX)
    runtime.create_conversation(alex, conversation_id="thread-source")
    runtime.append_conversation_turn(
        "thread-source", "web-src", "user", "Apunta la cena", authenticated_actor=alex
    )
    runtime.append_conversation_turn(
        "thread-source",
        "web-src",
        "assistant",
        "Hecho.",
        status="completed",
        authenticated_actor=alex,
    )
    review = runtime.notes(
        "review_open",
        {"request_id": "web-src", "conversation_id": "thread-source"},
        authenticated_actor=alex,
    )["review"]
    review_id = review["conversation_id"]
    assert _listed(runtime, alex, review_id)["follow_up"]["state"] == "pending"
    runtime.notes(
        "follow_up", {"conversation_id": review_id, "state": "closed"}, authenticated_actor=alex
    )
    loaded = runtime.notes("review_load", {"conversation_id": review_id}, authenticated_actor=alex)
    assert loaded["review"]["state"] == "closed", "the review's own state is the source"
    assert _listed(runtime, alex, review_id)["follow_up"]["state"] == "closed"
    runtime.notes(
        "follow_up", {"conversation_id": review_id, "state": "open"}, authenticated_actor=alex
    )
    assert _listed(runtime, alex, review_id)["follow_up"]["state"] == "pending"


def _wait_done(runtime, actor, draft_id):
    for _ in range(400):
        loaded = runtime.notes("forge_load", {"draft_id": draft_id}, authenticated_actor=actor)
        if loaded.get("job", {}).get("state") != "running":
            return loaded
        time.sleep(0.01)
    raise AssertionError("Hefesto turn did not finish")


def test_hefesto_stays_pending_until_the_person_decides_and_closes_through_its_decision(tmp_path):
    runtime, _ = _runtime(tmp_path)
    alex = AuthenticatedActorContext(ALEX)
    draft = runtime.notes(
        "forge_begin",
        {"draft_id": "forge-f1", "scope": {"kind": "evolve"}},
        authenticated_actor=alex,
    )
    runtime.notes(
        "forge_turn",
        {
            "draft_id": "forge-f1",
            "expected_revision": draft["revision"],
            "message": "Quiero eventos con participantes",
            "language": "es",
            "request_id": "hefesto-aaaaaa",
        },
        authenticated_actor=alex,
    )
    done = _wait_done(runtime, alex, "forge-f1")
    assert done["conversation_state"] == "pending_validation"
    thread = "hefesto-forge-f1"
    item = _listed(runtime, alex, thread)
    assert item["status"] == "completed" and item["follow_up"]["state"] == "pending"
    assert item["follow_up"]["reasons"] == ["agent"], "a finished turn is not a resolved draft"
    runtime.notes(
        "follow_up", {"conversation_id": thread, "state": "closed"}, authenticated_actor=alex
    )
    loaded = runtime.notes("forge_load", {"draft_id": "forge-f1"}, authenticated_actor=alex)
    assert loaded["conversation_state"] == "closed", "Hefesto's own decision is the source"
    assert loaded["history"][-1]["decision"] == "closed"
    assert _listed(runtime, alex, thread)["follow_up"]["state"] == "closed"
    runtime.notes(
        "follow_up", {"conversation_id": thread, "state": "closed"}, authenticated_actor=alex
    )
    decisions = [
        row
        for row in runtime.notes("forge_load", {"draft_id": "forge-f1"}, authenticated_actor=alex)[
            "history"
        ]
        if row.get("role") == "decision"
    ]
    assert len(decisions) == 1, "closing twice records one decision"
    runtime.notes(
        "follow_up", {"conversation_id": thread, "state": "open"}, authenticated_actor=alex
    )
    assert _listed(runtime, alex, thread)["follow_up"]["state"] == "pending"
    assert forge_threads.draft_id_of(thread) == "forge-f1"


def test_listing_many_threads_reads_each_touched_note_once(tmp_path):
    runtime, repository = _runtime(tmp_path)
    alex = AuthenticatedActorContext(ALEX)
    for index in range(30):
        _write_thread(runtime, alex, f"thread-{index}")
    reads: list[str] = []
    original = repository.read_text

    def counting(path):
        reads.append(path)
        return original(path)

    repository.read_text = counting  # type: ignore[method-assign]
    started = time.perf_counter()
    items = runtime.list_conversations(alex)
    elapsed = time.perf_counter() - started
    assert sum(item["follow_up"]["state"] == "pending" for item in items) == 30
    assert reads.count("people/ana.md") == 1
    assert elapsed < 5


def _guide_thread(runtime, actor, conversation_id, *, offer: bool):
    runtime.create_conversation(actor, conversation_id=conversation_id)
    runtime.append_conversation_turn(
        conversation_id, "web-help", "user", "¿Cómo añado una propiedad?", authenticated_actor=actor
    )
    presentation = {"text": "Te explico.", "speaker_id": "athena_guide"}
    if offer:
        presentation["forge_proposal"] = {"scope": {"kind": "create_type"}}
    runtime.append_conversation_turn(
        conversation_id,
        "web-help",
        "assistant",
        "Te explico.",
        status="completed",
        speaker_id="athena_guide",
        presentations=[presentation],
        authenticated_actor=actor,
    )


def test_a_guide_offer_waits_for_the_person_and_a_plain_answer_does_not(tmp_path):
    from odyssey_runtime import conversation_agents

    runtime, _ = _runtime(tmp_path)
    alex = AuthenticatedActorContext(ALEX)
    _guide_thread(runtime, alex, "thread-offer", offer=True)
    _guide_thread(runtime, alex, "thread-plain", offer=False)
    offer = _listed(runtime, alex, "thread-offer")["follow_up"]
    assert (offer["state"], offer["reasons"]) == ("pending", ["agent"])
    assert _listed(runtime, alex, "thread-plain")["follow_up"]["state"] == "resolved"
    # The person continues with Hefesto: the draft's own state now decides, not the offer.
    draft = runtime.notes(
        "forge_begin",
        {"draft_id": "forge-b1", "scope": {"kind": "evolve"}},
        authenticated_actor=alex,
    )
    root = ConversationRootResolver(tmp_path / "state").resolve(ALEX)
    conversation_agents.write_state(
        root, "thread-offer", "hefesto", draft_id=draft["draft_id"], now=NOW, workspace="vault"
    )
    assert _listed(runtime, alex, "thread-offer")["follow_up"]["state"] == "pending"
    runtime.notes(
        "forge_decide",
        {"draft_id": "forge-b1", "expected_revision": draft["revision"], "decision": "closed"},
        authenticated_actor=alex,
    )
    # Hefesto's close is about its draft; the shared conversation is no longer waiting on it.
    assert _listed(runtime, alex, "thread-offer")["follow_up"]["state"] == "resolved"
