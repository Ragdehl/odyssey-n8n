"""Hefesto conversations as real threads (user feedback and DEV failure of 21/12/2026).

Synthetic accounts and histories only. A schema-evolution draft has one ordinary conversation
thread: it is listed like any other, keeps every message, and Hefesto's answer lands in it even
when nobody is watching. A turn sent twice runs once; a turn cut by a restart is reported and can
be retried once; another account reaches neither the draft nor the thread.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from odyssey_core.forge import ForgeDraftRepository, ForgeError
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore
from odyssey_runtime import forge_cases, forge_threads
from odyssey_runtime.composition import AuthenticatedActorContext, RuntimeComposition
from odyssey_runtime.forge import HefestoEvolver

ALEX = "0f3c6a1e-2b7d-4c8e-9a41-5d6e7f809a1b"
BEA = "7b2e9c4d-1a3f-4e5b-8c6d-9e0f1a2b3c4d"
SCHEMA = json.loads(
    (Path(__file__).parents[2] / "config/note-schema.json").read_text(encoding="utf-8")
)


class _Notes:
    """Read-only stand-in for the Notes service: one synthetic note."""

    def detail(self, note_id):
        if note_id != "cena-sint":
            raise KeyError(note_id)
        link = SimpleNamespace(target_id="bea-sint", target_name="Bea", target_type="person")
        return SimpleNamespace(
            note=SimpleNamespace(
                id="cena-sint", name="Cena sintética", type="event", properties={"start": "x"}
            ),
            body="- Cena de prueba con [[bea-sint|Bea]].",
            links=(link,),
        )


def _runtime(tmp_path: Path, synthetic, simulated: list | None = None) -> RuntimeComposition:
    schema_path = tmp_path / "note-schema.json"
    if not schema_path.exists():
        schema_path.write_text(json.dumps(SCHEMA), encoding="utf-8")

    def simulator(schema, message, actor, use_vault):
        if simulated is not None:
            simulated.append((message, use_vault))
        return {"message": message, "state": "simulated", "effects": []}

    return RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=_Notes(),
        canonical_schema=SCHEMA,
        forge_repository=ForgeDraftRepository(tmp_path / "forge.sqlite3"),
        hefesto_evolver=HefestoEvolver(synthetic=synthetic),
        forge_simulator=simulator,
        canonical_schema_path=schema_path,
        publish_schema_indexes=lambda candidate: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )


def _answer(text="Propuesta lista."):
    return {
        "assistant_text": text,
        "explanation": "synthetic",
        "goal": "g",
        "assessment": "not_simulated",
        "outcome": "no_change",
        "example_messages": [],
        "simulations": [],
    }


def _wait(runtime, actor, draft_id, state="running"):
    for _ in range(400):
        loaded = runtime.notes("forge_load", {"draft_id": draft_id}, authenticated_actor=actor)
        if loaded.get("job", {}).get("state") != state:
            return loaded
        time.sleep(0.01)
    raise AssertionError("turn did not change state")


def _turns(tmp_path: Path, actor: str, conversation_id: str) -> list[dict]:
    root = ConversationRootResolver(tmp_path / "state").resolve(actor)
    return LocalConversationStore(root, conversation_id).load_main_page(limit=50)["turns"]


def _turn(runtime, actor, draft, message, request_id, **extra):
    return runtime.notes(
        "forge_turn",
        {
            "draft_id": draft["draft_id"],
            "expected_revision": draft["revision"],
            "message": message,
            "language": "es",
            "request_id": request_id,
            **extra,
        },
        authenticated_actor=actor,
    )


def test_an_evolve_draft_is_a_listed_thread_and_its_turns_land_there(tmp_path):
    seen = {}
    simulated: list = []

    def synthetic(context, apply_changes, simulate, progress, cases):
        seen["notes"] = cases["notes"](["cena-sint", "missing"])
        simulate(["Cena el sábado"], "published")
        return _answer()

    runtime = _runtime(tmp_path, synthetic, simulated)
    alex = AuthenticatedActorContext(ALEX)
    draft = runtime.notes(
        "forge_begin",
        {"draft_id": "forge-t1", "scope": {"kind": "evolve"}},
        authenticated_actor=alex,
    )
    assert draft["conversation_id"] == "hefesto-forge-t1"
    root = ConversationRootResolver(tmp_path / "state").resolve(ALEX)
    listed = LocalConversationStore.list_conversations(root, workspace="vault")
    assert [item["conversation_id"] for item in listed] == ["hefesto-forge-t1"]
    assert listed[0]["last_speaker_id"] is None and listed[0]["has_conversational_support"]

    _turn(
        runtime, alex, draft, "Quiero eventos con participantes", "hefesto-aaaaaa", use_vault=True
    )
    done = _wait(runtime, alex, "forge-t1")
    assert done["job"]["state"] == "done"
    turns = _turns(tmp_path, ALEX, "hefesto-forge-t1")
    assert [(t["role"], t.get("speaker_id"), t["request_id"]) for t in turns] == [
        ("assistant", "hefesto", "hefesto-welcome"),
        ("user", None, "hefesto-aaaaaa"),
        ("assistant", "hefesto", "hefesto-aaaaaa"),
    ]
    assert turns[-1]["text"] == "Propuesta lista." and turns[-1]["status"] == "completed"
    assert [row["request_id"] for row in done["history"]] == ["hefesto-aaaaaa"] * 2
    # The copy of the user's notes is chosen per turn.
    assert simulated == [("Cena el sábado", True)]
    # Hefesto reads the user's own notes, bounded and read-only.
    assert seen["notes"][0]["links"] == [{"id": "bea-sint", "name": "Bea", "type": "person"}]
    assert seen["notes"][1] == {"id": "missing", "error": "unavailable"}

    # The same turn sent again (lost response, page reopened) does not run again.
    again = _turn(runtime, alex, done, "Quiero eventos con participantes", "hefesto-aaaaaa")
    assert again["state"] == "done"
    assert len(_turns(tmp_path, ALEX, "hefesto-forge-t1")) == 3
    assert (
        len(
            runtime.notes("forge_load", {"draft_id": "forge-t1"}, authenticated_actor=alex)[
                "history"
            ]
        )
        == 2
    )


def test_leaving_and_reopening_while_running_follows_the_same_turn(tmp_path):
    release = threading.Event()
    calls = []

    def synthetic(context, apply_changes, simulate, progress, cases):
        calls.append(context["user_message"])
        progress({"stage": "simulating", "index": 1, "total": 2, "message": "m"})
        assert release.wait(5)
        return _answer("Hecho tras simular.")

    runtime = _runtime(tmp_path, synthetic)
    alex = AuthenticatedActorContext(ALEX)
    draft = runtime.notes(
        "forge_begin",
        {"draft_id": "forge-t2", "scope": {"kind": "evolve"}},
        authenticated_actor=alex,
    )
    _turn(runtime, alex, draft, "Mejora los eventos", "hefesto-bbbbbb")
    # Another page (or the same one reopened) sees the running turn and its progress.
    for _ in range(200):
        reopened = runtime.notes("forge_load", {"draft_id": "forge-t2"}, authenticated_actor=alex)
        if reopened["job"]["events"]:
            break
        time.sleep(0.01)
    assert reopened["job"]["state"] == "running"
    assert reopened["job"]["events"][-1]["stage"] == "simulating"
    resent = _turn(runtime, alex, draft, "Mejora los eventos", "hefesto-bbbbbb")
    assert resent["state"] == "running"
    with pytest.raises(ForgeError, match="already running"):
        _turn(runtime, alex, reopened, "Otro mensaje", "hefesto-cccccc")
    release.set()
    done = _wait(runtime, alex, "forge-t2")
    assert calls == ["Mejora los eventos"]
    roles = [(t["role"], t["request_id"]) for t in _turns(tmp_path, ALEX, "hefesto-forge-t2")]
    assert roles.count(("user", "hefesto-bbbbbb")) == 1
    assert roles.count(("assistant", "hefesto-bbbbbb")) == 1
    assert done["history"][-1]["text"] == "Hecho tras simular."


def test_a_turn_cut_by_a_restart_is_reported_and_retried_once(tmp_path):
    stuck = threading.Event()

    def never(context, apply_changes, simulate, progress, cases):
        stuck.wait(5)
        raise RuntimeError("process gone")

    first = _runtime(tmp_path, never)
    alex = AuthenticatedActorContext(ALEX)
    draft = first.notes(
        "forge_begin",
        {"draft_id": "forge-t3", "scope": {"kind": "evolve"}},
        authenticated_actor=alex,
    )
    _turn(first, alex, draft, "Mejora los eventos", "hefesto-dddddd")

    calls = []

    def synthetic(context, apply_changes, simulate, progress, cases):
        calls.append(context["user_message"])
        return _answer("Reintento completado.")

    restarted = _runtime(tmp_path, synthetic)  # a new process: no turn in memory
    loaded = restarted.notes("forge_load", {"draft_id": "forge-t3"}, authenticated_actor=alex)
    assert loaded["job"]["state"] == "interrupted"
    _turn(restarted, alex, loaded, "Mejora los eventos", "hefesto-dddddd")
    done = _wait(restarted, alex, "forge-t3")
    stuck.set()
    assert done["job"]["state"] == "done" and calls == ["Mejora los eventos"]
    assert [row["role"] for row in done["history"]] == ["user", "assistant"]
    turns = _turns(tmp_path, ALEX, "hefesto-forge-t3")
    assert [(t["role"], t["request_id"]) for t in turns][1:] == [
        ("user", "hefesto-dddddd"),
        ("assistant", "hefesto-dddddd"),
    ]


def test_a_failed_turn_is_said_in_the_thread_and_the_next_one_still_works(tmp_path):
    outcomes = [RuntimeError("provider rejected"), None]

    def synthetic(context, apply_changes, simulate, progress, cases):
        outcome = outcomes.pop(0)
        if outcome:
            raise outcome
        return _answer("Ahora sí.")

    runtime = _runtime(tmp_path, synthetic)
    alex = AuthenticatedActorContext(ALEX)
    draft = runtime.notes(
        "forge_begin",
        {"draft_id": "forge-t4", "scope": {"kind": "evolve"}},
        authenticated_actor=alex,
    )
    _turn(runtime, alex, draft, "Mejora los eventos", "hefesto-eeeeee")
    failed = _wait(runtime, alex, "forge-t4")
    assert failed["job"]["state"] == "failed"
    _turn(runtime, alex, failed, "Mejora los eventos", "hefesto-ffffff")
    _wait(runtime, alex, "forge-t4")
    turns = _turns(tmp_path, ALEX, "hefesto-forge-t4")
    assert [(t["role"], t.get("status")) for t in turns][1:] == [
        ("user", None),
        ("assistant", "failed"),
        ("user", None),
        ("assistant", "completed"),
    ]


def test_an_older_draft_gets_its_thread_rebuilt_from_what_it_kept(tmp_path):
    # Like a draft made before threads existed: messages without request IDs, no thread.
    runtime = _runtime(tmp_path, lambda *args: _answer())
    alex = AuthenticatedActorContext(ALEX)
    repository = runtime.forge_repository
    created = repository.create(
        "vault", ALEX, "forge-old", SCHEMA, {"kind": "evolve", "_use_vault": True}
    )
    user = repository.update(
        "vault",
        ALEX,
        "forge-old",
        created["revision"],
        SCHEMA,
        {"role": "user", "text": "Quiero participantes en eventos"},
    )
    repository.update(
        "vault",
        ALEX,
        "forge-old",
        user["revision"],
        SCHEMA,
        {
            "role": "assistant",
            "text": "Propongo `participants`.",
            "outcome": "change",
            "assessment": "partial",
            "changes": [],
            "simulations": [],
        },
    )
    loaded = runtime.notes("forge_load", {"scope": {"kind": "evolve"}}, authenticated_actor=alex)
    assert loaded["draft_id"] == "forge-old" and loaded["conversation_id"] == "hefesto-forge-old"
    assert "job" not in loaded, "a finished draft is not interrupted"
    turns = _turns(tmp_path, ALEX, "hefesto-forge-old")
    assert [(t["role"], t["text"]) for t in turns] == [
        ("user", "Quiero participantes en eventos"),
        ("assistant", "Propongo `participants`."),
    ]
    assert [row["request_id"] for row in loaded["history"]] == [turns[0]["request_id"]] * 2
    # Loading again changes nothing.
    runtime.notes("forge_load", {"draft_id": "forge-old"}, authenticated_actor=alex)
    assert len(_turns(tmp_path, ALEX, "hefesto-forge-old")) == 2


def test_cases_come_from_any_own_thread_but_never_from_hefesto_or_another_account(tmp_path):
    root = ConversationRootResolver(tmp_path / "state").resolve(ALEX)
    LocalConversationStore.create_conversation(
        root, now="2026-12-20T19:00:00+01:00", conversation_id="thread-cena"
    )
    thread = LocalConversationStore(root, "thread-cena")
    thread.append_turn(
        request_id="req-cena",
        role="user",
        text="Cena de Navidad con Bea",
        created_at="2026-12-20T20:00:00+01:00",
    )
    thread.append_turn(
        request_id="req-cena",
        role="assistant",
        text="Anotado en el día.",
        created_at="2026-12-20T20:00:30+01:00",
        status="completed",
    )
    runtime = _runtime(tmp_path, lambda *args: _answer())
    alex = AuthenticatedActorContext(ALEX)
    draft = runtime.notes(
        "forge_begin",
        {"draft_id": "forge-t5", "scope": {"kind": "evolve"}},
        authenticated_actor=alex,
    )
    _turn(runtime, alex, draft, "Cena de Navidad", "hefesto-gggggg")
    _wait(runtime, alex, "forge-t5")
    found = forge_cases.find_cases(root, query="cena navidad")
    assert [(c["conversation_id"], c["request_id"]) for c in found] == [("thread-cena", "req-cena")]
    assert forge_cases.load_case(root, "hefesto-gggggg", "hefesto-forge-t5") is None
    attached = runtime.notes(
        "forge_case",
        {
            "draft_id": "forge-t5",
            "expected_revision": runtime.notes(
                "forge_load", {"draft_id": "forge-t5"}, authenticated_actor=alex
            )["revision"],
            "request_id": "req-cena",
            "conversation_id": "thread-cena",
        },
        authenticated_actor=alex,
    )
    assert attached["history"][-1]["case"]["message"] == "Cena de Navidad con Bea"
    said = _turns(tmp_path, ALEX, "hefesto-forge-t5")[-1]
    assert said["speaker_id"] == "hefesto" and "Cena de Navidad con Bea" in said["text"]

    bea = AuthenticatedActorContext(BEA)
    with pytest.raises(ForgeError):
        runtime.notes("forge_load", {"draft_id": "forge-t5"}, authenticated_actor=bea)
    bea_root = ConversationRootResolver(tmp_path / "state").resolve(BEA)
    assert LocalConversationStore.list_conversations(bea_root) == []
    assert forge_threads.draft_id_of("hefesto-forge-t5") == "forge-t5"


def test_publishing_is_confirmed_in_the_thread(tmp_path):
    from tests.runtime.test_forge_evolve import _event_definition_change

    def synthetic(context, apply_changes, simulate, progress, cases):
        assert apply_changes([_event_definition_change("A planned gathering.")])["accepted"]
        return _answer("Propongo una definición mejor.") | {"outcome": "change"}

    runtime = _runtime(tmp_path, synthetic)
    alex = AuthenticatedActorContext(ALEX)
    draft = runtime.notes(
        "forge_begin",
        {"draft_id": "forge-t6", "scope": {"kind": "evolve"}},
        authenticated_actor=alex,
    )
    _turn(runtime, alex, draft, "Mejora los eventos", "hefesto-hhhhhh")
    done = _wait(runtime, alex, "forge-t6")
    approved = runtime.notes(
        "forge_approve",
        {"draft_id": "forge-t6", "expected_revision": done["revision"]},
        authenticated_actor=alex,
    )
    published = runtime.notes(
        "forge_publish",
        {"draft_id": "forge-t6", "expected_revision": approved["revision"]},
        authenticated_actor=alex,
    )
    assert published["published_revision"] is not None
    last = _turns(tmp_path, ALEX, "hefesto-forge-t6")[-1]
    assert last["speaker_id"] == "hefesto" and last["request_id"].startswith("hefesto-published-")


# --- Conversation state apart from turn state (user feedback, 21/12/2026) -------------------


def test_conversation_state_waits_for_publication_and_for_the_example_decision():
    state = forge_threads.conversation_state
    assert state([]) == "pending_validation"
    answered = [
        {"role": "user", "text": "x"},
        {"role": "assistant", "text": "y", "example_messages": ["Cena el sábado"]},
    ]
    # A finished turn does not finish the conversation.
    assert state(answered) == "pending_validation"
    published = [*answered, {"role": "published"}]
    assert state(published) == "example_pending"
    assert state([*published, {"role": "decision", "decision": "example_declined"}]) == "validated"
    assert state([*published, {"role": "decision", "decision": "example_saved"}]) == "validated"
    # An example already saved as a real case is not offered again.
    saved_case = {"role": "case", "case": {"message": "Cena el sábado", "saved": True}}
    assert state([saved_case, *answered, {"role": "published"}]) == "validated"
    closed = [*answered, {"role": "decision", "decision": "closed"}]
    assert state(closed) == "closed"
    assert state([*closed, {"role": "decision", "decision": "reopened"}]) == "pending_validation"
    # A new message reopens the conversation.
    assert state([*closed, {"role": "user", "text": "otra cosa"}]) == "pending_validation"


def test_decisions_are_explicit_recorded_in_the_thread_and_shown_in_the_list(tmp_path):
    def synthetic(context, apply_changes, simulate, progress, cases):
        return _answer("Hecho.")

    runtime = _runtime(tmp_path, synthetic)
    alex = AuthenticatedActorContext(ALEX)
    draft = runtime.notes(
        "forge_begin",
        {"draft_id": "forge-d1", "scope": {"kind": "evolve"}},
        authenticated_actor=alex,
    )
    _turn(runtime, alex, draft, "Mejora los eventos", "hefesto-dddddd")
    done = _wait(runtime, alex, "forge-d1")
    assert done["job"]["state"] == "done"
    assert done["conversation_state"] == "pending_validation"
    listed = {
        item["conversation_id"]: item
        for item in runtime.list_conversations(authenticated_actor=alex)
    }
    assert listed["hefesto-forge-d1"]["conversation_state"] == "pending_validation"

    with pytest.raises(ValueError):
        runtime.notes(
            "forge_decide",
            {"draft_id": "forge-d1", "expected_revision": done["revision"], "decision": "done"},
            authenticated_actor=alex,
        )
    closed = runtime.notes(
        "forge_decide",
        {"draft_id": "forge-d1", "expected_revision": done["revision"], "decision": "closed"},
        authenticated_actor=alex,
    )
    assert closed["conversation_state"] == "closed"
    # Sent twice (a retry after a lost answer): recorded once.
    again = runtime.notes(
        "forge_decide",
        {"draft_id": "forge-d1", "expected_revision": done["revision"], "decision": "closed"},
        authenticated_actor=alex,
    )
    assert again["revision"] == closed["revision"]
    turns = _turns(tmp_path, ALEX, "hefesto-forge-d1")
    assert [t["text"] for t in turns].count(turns[-1]["text"]) == 1
    assert (
        turns[-1]["speaker_id"] == "hefesto" and "closed" in turns[-1]["text"]
    )  # no UI language saved: English
    listed = {
        item["conversation_id"]: item
        for item in runtime.list_conversations(authenticated_actor=alex)
    }
    assert listed["hefesto-forge-d1"]["conversation_state"] == "closed"

    # Another account reaches neither the draft nor its decisions.
    with pytest.raises(ForgeError):
        runtime.notes(
            "forge_decide",
            {
                "draft_id": "forge-d1",
                "expected_revision": closed["revision"],
                "decision": "reopened",
            },
            authenticated_actor=AuthenticatedActorContext(BEA),
        )
    assert "hefesto-forge-d1" not in {
        item["conversation_id"]
        for item in runtime.list_conversations(authenticated_actor=AuthenticatedActorContext(BEA))
    }


def test_a_technical_simulation_failure_is_retried_once_and_reported_as_such(tmp_path):
    seen = {}
    calls: list = []

    def synthetic(context, apply_changes, simulate, progress, cases):
        seen["context"] = context["simulation_context"]
        seen["results"] = simulate(["Cena el sábado"], "published")
        return _answer("No he podido probarlo por un fallo técnico.") | {
            "simulation_reviews": [
                {
                    "message": "Cena el sábado",
                    "schema": "published",
                    "verdict": "technical_failure",
                    "comment": "La simulación falló dos veces.",
                }
            ],
            "untested": "El cambio propuesto sigue sin probar.",
        }

    runtime = _runtime(tmp_path, synthetic)

    def failing(schema, message, actor, use_vault):
        calls.append(message)
        return {"message": message, "state": "failed", "error": "TimeoutExpired"}

    runtime.forge_simulator = failing
    alex = AuthenticatedActorContext(ALEX)
    draft = runtime.notes(
        "forge_begin",
        {"draft_id": "forge-r1", "scope": {"kind": "evolve"}},
        authenticated_actor=alex,
    )
    _turn(runtime, alex, draft, "Prueba", "hefesto-rrrrrr", use_vault=True)
    done = _wait(runtime, alex, "forge-r1")
    assert seen["context"] == "user_notes"
    assert calls == ["Cena el sábado", "Cena el sábado"]  # one retry, never a loop
    assert seen["results"][0]["state"] == "failed" and seen["results"][0]["attempts"] == 2
    entry = done["history"][-1]
    assert entry["simulation_reviews"][0]["verdict"] == "technical_failure"
    assert entry["untested"] == "El cambio propuesto sigue sin probar."
