"""Agent handoff in ordinary and review conversations (user request 21/12/2026), synthetic only.

Every conversation starts with Odyssey. When the existing routing gives a turn to schema design
(SUPPORT whose guide answer names a ``forge_proposal``), Hefesto takes it in the same
conversation, on a draft bound to it, with an explicit agent state: no button, no repeated text,
nothing published or saved. Other outcomes are untouched. The handoff is idempotent, survives a
reload, stays inside the account, and the person can go back to Odyssey.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from odyssey_core.forge import ForgeDraftRepository
from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore
from odyssey_runtime import conversation_agents, review_threads
from odyssey_runtime.composition import RuntimeComposition
from odyssey_runtime.forge import HefestoEvolver
from odyssey_runtime.public_edge import validate_notes
from tests.core.test_context import KeywordEmbedder

ALEX = "0f3c6a1e-2b7d-4c8e-9a41-5d6e7f809a1b"
BEA = "7b2e9c4d-1a3f-4e5b-8c6d-9e0f1a2b3c4d"
NOW = "2026-12-21T23:30:00+01:00"
SCHEMA = json.loads(
    (Path(__file__).parents[2] / "config/note-schema.json").read_text(encoding="utf-8")
)
MESSAGE = "Quiero que los viajes tengan una propiedad de acompañantes"
PROPOSAL = {"kind": "create_property", "type_id": "event"}


def _state(tmp_path: Path) -> ConversationRootResolver:
    resolver = ConversationRootResolver(tmp_path / "state")
    root = resolver.resolve(ALEX)
    LocalConversationStore.save_interface_language(root, "es")
    for conversation_id, request_id, text in (
        ("thread-design", "web-design", MESSAGE),
        ("thread-trip", "web-trip", "Viaje a Madrid con mi familia el viernes"),
    ):
        LocalConversationStore.create_conversation(root, now=NOW, conversation_id=conversation_id)
        LocalConversationStore(root, conversation_id).append_turn(
            request_id=request_id, role="user", text=text, created_at=NOW
        )
    LocalConversationStore(root, "thread-trip").append_turn(
        request_id="web-trip",
        role="assistant",
        text="He anotado el viaje.",
        created_at=NOW,
        status="completed",
    )
    return resolver


def _runtime(tmp_path: Path, resolver, seen: list) -> RuntimeComposition:
    def synthetic(context, apply_changes, simulate, progress, cases):
        seen.append(
            {
                "message": context["user_message"],
                "cases": list(context["attached_cases"]),
                "history": list(context["conversation_history"]),
            }
        )
        return {
            "assistant_text": "Propongo una propiedad «acompañantes».",
            "explanation": "synthetic",
            "goal": "Record who goes on a trip.",
            "assessment": "not_simulated",
            "outcome": "no_change",
            "example_messages": [],
            "simulations": [],
        }

    schema_path = tmp_path / "note-schema.json"
    schema_path.write_text(json.dumps(SCHEMA), encoding="utf-8")
    return RuntimeComposition(
        core_execute=lambda *args: pytest.fail("no Odyssey request runs here"),
        refresh_indexes=lambda: None,
        notes_service=object(),
        canonical_schema=SCHEMA,
        forge_repository=ForgeDraftRepository(tmp_path / "forge.sqlite3"),
        hefesto_evolver=HefestoEvolver(synthetic=synthetic),
        forge_simulator=lambda schema, message, actor, use_vault: {
            "message": message,
            "state": "simulated",
            "effects": [],
        },
        canonical_schema_path=schema_path,
        publish_schema_indexes=lambda candidate: pytest.fail("nothing is published"),
        conversation_root_resolver=resolver,
    )


def _guide_response(text: str = "Puedo proponerte ese cambio en la Forja.", proposal=PROPOSAL):
    presentation = {"text": text, "unit_id": "u1", "speaker_id": "athena_guide"}
    if proposal is not None:
        presentation["forge_proposal"] = proposal
    return {
        "status": "completed",
        "message": text,
        "speaker_id": "athena_guide",
        "presentations": [presentation],
    }


def _wait(runtime, actor, draft_id):
    for _ in range(300):
        loaded = runtime.notes("forge_load", {"draft_id": draft_id}, authenticated_actor=actor)
        if loaded["job"]["state"] != "running":
            return loaded
        time.sleep(0.01)
    raise AssertionError("Hefesto's turn did not finish")


def _turns(resolver, conversation_id):
    store = LocalConversationStore(resolver.resolve(ALEX), conversation_id)
    return store.load_main_page(limit=40)["turns"]


def test_a_schema_turn_goes_to_hefesto_in_the_same_conversation_once(tmp_path):
    resolver = _state(tmp_path)
    seen: list = []
    runtime = _runtime(tmp_path, resolver, seen)
    alex = AuthenticatedActorContext(ALEX)
    guided = _guide_response()
    guided["feedback_report"] = guided["presentations"][0]["feedback_report"] = "Añadir…"
    guided["presentations"][0]["feedback_report_original"] = "Añadir…"
    handed = runtime._agent_handoff(ALEX, "thread-design", "web-design", MESSAGE, guided)
    # The answer says Hefesto took over; no Forge button, Atenea text or report remain (live
    # case REG-ROUTE-A03 kept the report at the top of the answer: «send report» under Hefesto).
    assert "feedback_report" not in handed
    (presentation,) = handed["presentations"]
    assert "feedback_report" not in presentation
    assert presentation["speaker_id"] == "hefesto"
    assert "forge_proposal" not in presentation
    assert presentation["text"].startswith("Soy Hefesto: esto es diseño de tus notas")
    assert handed["message"] == presentation["text"]
    state = runtime.notes(
        "conversation_agent", {"conversation_id": "thread-design"}, authenticated_actor=alex
    )
    assert state["agent"] == "hefesto"
    draft = _wait(runtime, alex, state["draft_id"])
    assert draft["scope"] == {"kind": "evolve", "conversation_id": "thread-design"}
    assert draft["conversation_id"] == "thread-design"
    assert [(row["message"], row["cases"]) for row in seen] == [(MESSAGE, [])], (
        "Hefesto got the message as written"
    )
    assert draft["published_revision"] is None
    # Hefesto speaks in the same conversation; the person's message is not repeated.
    turns = _turns(resolver, "thread-design")
    assert [(turn["role"], turn.get("speaker_id")) for turn in turns] == [
        ("user", None),
        ("assistant", "hefesto"),
    ]
    assert turns[1]["text"] == "Propongo una propiedad «acompañantes»."
    # The same request again (a recovered delivery) starts nothing new.
    again = runtime._agent_handoff(ALEX, "thread-design", "web-design", MESSAGE, _guide_response())
    assert again["presentations"] == handed["presentations"]
    _wait(runtime, alex, state["draft_id"])
    assert len(seen) == 1
    assert len(_turns(resolver, "thread-design")) == 2


def test_other_outcomes_stay_with_their_agent(tmp_path):
    resolver = _state(tmp_path)
    seen: list = []
    runtime = _runtime(tmp_path, resolver, seen)
    plain_support = _guide_response(proposal=None)
    assert (
        runtime._agent_handoff(ALEX, "thread-design", "web-design", MESSAGE, plain_support)
        is plain_support
    )
    write = {"status": "completed", "message": "Anotado.", "presentations": None}
    assert runtime._agent_handoff(ALEX, "thread-trip", "web-trip", "x", write) is write
    assert (
        runtime._agent_handoff(ALEX, None, "web-x", MESSAGE, _guide_response())["presentations"][0][
            "forge_proposal"
        ]
        == PROPOSAL
    ), "without a conversation the Forge action remains"
    assert seen == []
    root = resolver.resolve(ALEX)
    assert conversation_agents.read_state(root, "thread-design", "vault")["agent"] == "odyssey"
    # A mixed answer: only the schema part changes hands.
    mixed = {
        "status": "completed",
        "message": "Anotado.\n\nPuedo proponerte ese cambio en la Forja.",
        "presentations": [
            {"text": "Anotado.", "unit_id": "u0"},
            {
                "text": "Puedo proponerte ese cambio en la Forja.",
                "unit_id": "u1",
                "speaker_id": "athena_guide",
                "forge_proposal": PROPOSAL,
            },
        ],
    }
    handed = runtime._agent_handoff(ALEX, "thread-design", "web-design", MESSAGE, mixed)
    assert handed["presentations"][0] == {"text": "Anotado.", "unit_id": "u0"}
    assert handed["presentations"][1]["speaker_id"] == "hefesto"
    assert handed["message"].startswith("Anotado.\n\nSoy Hefesto: esto es diseño de tus notas")
    _wait(
        runtime,
        AuthenticatedActorContext(ALEX),
        conversation_agents.read_state(root, "thread-design", "vault")["draft_id"],
    )


def test_a_review_hands_its_case_to_hefesto_without_saying_it_again(tmp_path):
    resolver = _state(tmp_path)
    seen: list = []
    runtime = _runtime(tmp_path, resolver, seen)
    alex = AuthenticatedActorContext(ALEX)
    root = resolver.resolve(ALEX)
    review = review_threads.open_review(
        root,
        request_id="web-trip",
        source_conversation_id="thread-trip",
        now=NOW,
        workspace="vault",
    )
    review_id = review["conversation_id"]
    LocalConversationStore(root, review_id).append_turn(
        request_id="web-explain", role="user", text=MESSAGE, created_at=NOW
    )
    runtime._agent_handoff(ALEX, review_id, "web-explain", MESSAGE, _guide_response())
    state = conversation_agents.read_state(root, review_id, "vault")
    draft = _wait(runtime, alex, state["draft_id"])
    assert seen[0]["message"] == MESSAGE
    assert seen[0]["cases"][0]["message"] == "Viaje a Madrid con mi familia el viernes"
    turns = _turns(resolver, review_id)
    assert [turn["text"] for turn in turns][:2] == ["¿Qué ha pasado? ¿Qué esperabas?", MESSAGE]
    assert [turn.get("speaker_id") for turn in turns[2:]] == ["hefesto"], "no case bubble"
    assert draft["scope"]["conversation_id"] == review_id
    # The reviewed conversation is untouched.
    assert len(_turns(resolver, "thread-trip")) == 2


def test_agent_state_survives_reload_switches_back_and_stays_in_the_account(tmp_path):
    resolver = _state(tmp_path)
    seen: list = []
    runtime = _runtime(tmp_path, resolver, seen)
    alex, bea = AuthenticatedActorContext(ALEX), AuthenticatedActorContext(BEA)
    runtime._agent_handoff(ALEX, "thread-design", "web-design", MESSAGE, _guide_response())
    draft_id = conversation_agents.read_state(resolver.resolve(ALEX), "thread-design", "vault")[
        "draft_id"
    ]
    _wait(runtime, alex, draft_id)
    reloaded = _runtime(tmp_path, resolver, seen)
    assert reloaded.notes(
        "conversation_agent", {"conversation_id": "thread-design"}, authenticated_actor=alex
    ) == {
        "kind": "conversation_agent",
        "conversation_id": "thread-design",
        "agent": "hefesto",
        "draft_id": draft_id,
    }
    back = reloaded.notes(
        "conversation_agent",
        {"conversation_id": "thread-design", "agent": "odyssey"},
        authenticated_actor=alex,
    )
    assert back["agent"] == "odyssey" and back["draft_id"] == draft_id, "the draft stays bound"
    on = reloaded.notes(
        "conversation_agent",
        {"conversation_id": "thread-design", "agent": "hefesto"},
        authenticated_actor=alex,
    )
    assert on["agent"] == "hefesto"
    # A new handoff in the same conversation continues the same draft.
    reloaded.notes(
        "conversation_agent",
        {"conversation_id": "thread-design", "agent": "odyssey"},
        authenticated_actor=alex,
    )
    reloaded._agent_handoff(
        ALEX, "thread-design", "web-design-2", "Y fecha de vuelta", _guide_response()
    )
    assert (
        conversation_agents.read_state(resolver.resolve(ALEX), "thread-design", "vault")["draft_id"]
        == draft_id
    )
    _wait(reloaded, alex, draft_id)
    # Hefesto cannot be chosen where nothing is bound, and nothing crosses accounts.
    with pytest.raises(ValueError, match="Conversation agent is unavailable"):
        reloaded.notes(
            "conversation_agent",
            {"conversation_id": "thread-trip", "agent": "hefesto"},
            authenticated_actor=alex,
        )
    with pytest.raises(ValueError, match="Conversation agent is unavailable"):
        reloaded.notes(
            "conversation_agent", {"conversation_id": "thread-design"}, authenticated_actor=bea
        )
    with pytest.raises(ValueError, match="Conversation agent payload is invalid"):
        reloaded.notes(
            "conversation_agent",
            {"conversation_id": "thread-design", "agent": "socrates"},
            authenticated_actor=alex,
        )
    # Legacy Hefesto threads keep their agent without a record.
    assert conversation_agents.read_state(resolver.resolve(ALEX), "hefesto-forge-1") == {
        "conversation_id": "hefesto-forge-1",
        "agent": "hefesto",
        "draft_id": "forge-1",
    }


def test_edge_forwards_the_agent_operation():
    assert validate_notes({"operation": "conversation_agent", "conversation_id": "c"}) == {
        "operation": "conversation_agent",
        "conversation_id": "c",
    }
    assert (
        validate_notes(
            {"operation": "conversation_agent", "conversation_id": "c", "agent": "odyssey"}
        )
        is not None
    )
    assert (
        validate_notes({"operation": "conversation_agent", "conversation_id": "c", "x": 1}) is None
    )


def test_hefesto_reads_the_conversation_it_joins_and_its_own_turns_after(tmp_path):
    """Context continuity: what the person and Odyssey said before, with who said it."""
    resolver = _state(tmp_path)
    seen: list = []
    runtime = _runtime(tmp_path, resolver, seen)
    alex = AuthenticatedActorContext(ALEX)
    root = resolver.resolve(ALEX)
    store = LocalConversationStore(root, "thread-trip")
    store.append_turn(request_id="web-schema", role="user", text=MESSAGE, created_at=NOW)
    runtime._agent_handoff(ALEX, "thread-trip", "web-schema", MESSAGE, _guide_response())
    draft_id = conversation_agents.read_state(root, "thread-trip", "vault")["draft_id"]
    _wait(runtime, alex, draft_id)
    assert seen[0]["history"] == [
        {"role": "user", "text": "Viaje a Madrid con mi familia el viernes"},
        {"role": "assistant", "text": "He anotado el viaje.", "speaker": "Odyssey"},
    ], "the earlier turns, not the current message"
    follow = "Y que se pueda elegir a varias personas"
    store.append_turn(request_id="web-more", role="user", text=follow, created_at=NOW)
    runtime._agent_handoff(ALEX, "thread-trip", "web-more", follow, _guide_response())
    _wait(runtime, alex, draft_id)
    assert seen[1]["message"] == follow
    assert seen[1]["history"][2:] == [
        {"role": "user", "text": MESSAGE},
        {
            "role": "assistant",
            "text": "Propongo una propiedad «acompañantes».",
            "speaker": "Hefesto",
        },
    ]
    assert all(row["text"] != follow for row in seen[1]["history"])


def _factory(tmp_path, monkeypatch, observed, *, chosen_agent=None):
    """The environment runtime with synthetic stages; ``chosen_agent`` is the planner's choice."""
    from dataclasses import dataclass

    from odyssey_core import write_pipeline
    from odyssey_core.request_planning import GuideAction
    from odyssey_runtime import composition, forge, write_stages

    schema_path = tmp_path / "schema.json"
    schema_path.write_bytes(
        (
            Path(__file__).resolve().parents[2] / "tests/fixtures/odyssey-test-note-schema.json"
        ).read_bytes()
    )
    vault = tmp_path / "vault"
    vault.mkdir()
    for name, value in {
        "ODYSSEY_VAULT_ROOT": vault,
        "ODYSSEY_RUNTIME_ROOT": tmp_path / "runtime",
        "ODYSSEY_STATE_ROOT": tmp_path / "state",
        "ODYSSEY_PENDING_ROOT": tmp_path / "state/pending",
        "ODYSSEY_SCHEMA_PATH": schema_path,
        "ODYSSEY_EMBEDDING_CACHE": tmp_path / "unused",
    }.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "metadata")

    class Adapters:
        def __init__(self, *, context_index, **kwargs):
            self.context_index = context_index
            self.provider_calls = ()

        def orfeo_unified(self, message, context):
            observed.append(("orfeo", message, list(context)))
            return {
                "units": [{"fact": None, "instructions": [message]}],
                "operations": [
                    {
                        "operation": "SUPPORT",
                        "unit_index": 0,
                        "depends_on": [],
                        "requires_prior_result": False,
                    }
                ],
                "explanation": "Support.",
            }

    class Guide:
        MODEL = "gpt-6-luna"
        last_usage = None

        def __init__(self, schema):
            pass

        def respond(self, request, context, authorized_read_context=(), interface_language="en"):
            observed.append(("athena", request, list(context)))
            return {"message": "Te explico.", "feedback_report": None, "explanation": "Help."}

    def synthetic(context, apply_changes, simulate, progress, cases):
        observed.append(("hefesto", context["user_message"], context["conversation_history"]))
        return {
            "assistant_text": "Propongo un cambio.",
            "explanation": "synthetic",
            "goal": "g",
            "assessment": "not_simulated",
            "outcome": "no_change",
            "example_messages": [],
            "simulations": [],
        }

    if chosen_agent is not None:
        # The planner named the agent of its support unit (single agent ``units[].agent``).
        @dataclass(frozen=True, slots=True)
        class Chosen(GuideAction):
            agent: str | None = chosen_agent

        monkeypatch.setattr(write_pipeline, "GuideAction", Chosen)
    monkeypatch.setattr(write_stages, "GuardedWriteStageAdapters", Adapters)
    monkeypatch.setattr(write_stages, "PublicAthenaGuide", Guide)
    evolver = HefestoEvolver(synthetic=synthetic)
    monkeypatch.setattr(forge, "HefestoEvolver", lambda: evolver)
    monkeypatch.setattr(composition, "FastEmbedTextEmbedder", lambda **kw: KeywordEmbedder())
    monkeypatch.setattr(composition, "_build_contextual_reasoner", object)
    monkeypatch.setattr(composition, "OpenAILunaWriter", object)
    monkeypatch.setattr(composition, "OpenAILunaFactSelector", object)
    monkeypatch.setattr(composition, "OpenAILunaSemanticSetSelector", object)
    monkeypatch.setattr(composition, "GitHistoryRecorder", lambda root: None)
    return composition.build_runtime_from_environment(), vault


def test_the_planner_names_hefesto_and_atenea_is_not_asked(tmp_path, monkeypatch):
    """Direct selection: a support unit the planner gave to Hefesto skips the guide's call."""
    observed: list = []
    runtime, vault = _factory(tmp_path, monkeypatch, observed, chosen_agent="hefesto")
    alex = AuthenticatedActorContext(ALEX)
    runtime.create_conversation(alex, conversation_id="thread-new")
    response = runtime.execute_product(MESSAGE, "web-direct", "thread-new", alex)
    assert response["status"] == "completed", response
    assert response["agent_handoff"] == {"agent": "hefesto"}
    assert response["speaker_id"] == "hefesto"
    assert "feedback_report" not in response
    (presentation,) = response["presentations"]
    assert "forge_proposal" not in presentation
    state = runtime.notes(
        "conversation_agent", {"conversation_id": "thread-new"}, authenticated_actor=alex
    )
    assert state["agent"] == "hefesto"
    _wait(runtime, alex, state["draft_id"])
    assert [row[0] for row in observed] == ["orfeo", "hefesto"], "no Atenea call"
    assert observed[1][1] == MESSAGE
    stages = [stage["name"] for stage in response["operational"]["stages"]]
    assert "agent_selection" in stages and "athena_guide" not in stages
    assert not list(vault.rglob("*.md")), "nothing written"
    # The same delivery again replays; Hefesto does not start twice.
    again = runtime.execute_product(MESSAGE, "web-direct", "thread-new", alex)
    assert again["presentations"] == response["presentations"]
    _wait(runtime, alex, state["draft_id"])
    assert [row[0] for row in observed].count("hefesto") == 1


def test_a_guide_choice_and_no_choice_keep_atenea(tmp_path, monkeypatch):
    observed: list = []
    runtime, _vault = _factory(tmp_path, monkeypatch, observed)
    alex = AuthenticatedActorContext(ALEX)
    runtime.create_conversation(alex, conversation_id="thread-help")
    response = runtime.execute_product("¿Cómo funciona Hades?", "web-help", "thread-help", alex)
    assert response["speaker_id"] == "athena_guide"
    assert [row[0] for row in observed] == ["orfeo", "athena"]
    assert "agent_handoff" not in response


def test_the_queued_path_gives_a_review_its_case(tmp_path, monkeypatch):
    """The queued receipt path (DEV's) puts the reviewed case first in the planner context."""
    observed: list = []
    runtime, _vault = _factory(tmp_path, monkeypatch, observed)
    alex = AuthenticatedActorContext(ALEX)
    runtime.create_conversation(alex, conversation_id="thread-source")
    runtime.execute_product("¿Cómo funciona Hades?", "web-source", "thread-source", alex)
    opened = runtime.notes(
        "review_open",
        {"conversation_id": "thread-source", "request_id": "web-source"},
        authenticated_actor=alex,
    )
    review_id = opened["review"]["conversation_id"]
    observed.clear()
    runtime.execute_product("Esperaba otra respuesta", "web-review", review_id, alex)
    (orfeo,) = [row for row in observed if row[0] == "orfeo"]
    first = orfeo[2][0]
    assert first["role"] == "assistant"
    assert first["text"].startswith("This conversation reviews an earlier request")
    assert "«¿Cómo funciona Hades?»" in first["text"]
    assert orfeo[2][1]["text"] == "What happened? What did you expect?", "then the opening"


def test_continuation_keeps_the_draft_says_less_and_a_plain_answer_brings_odyssey_back(tmp_path):
    """Single entry (21/12/2026): every message reaches Odyssey; its plan decides who answers."""
    resolver = _state(tmp_path)
    seen: list = []
    runtime = _runtime(tmp_path, resolver, seen)
    alex = AuthenticatedActorContext(ALEX)
    root = resolver.resolve(ALEX)
    first = runtime._agent_handoff(ALEX, "thread-design", "web-design", MESSAGE, _guide_response())
    draft_id = conversation_agents.read_state(root, "thread-design", "vault")["draft_id"]
    _wait(runtime, alex, draft_id)
    # A continuation on the same draft: Hefesto takes it with a short line, no new introduction.
    store = LocalConversationStore(root, "thread-design")
    store.append_turn(request_id="web-more", role="user", text="Sí, hazlo", created_at=NOW)
    more = runtime._agent_handoff(ALEX, "thread-design", "web-more", "Sí, hazlo", _guide_response())
    assert more["presentations"][0]["text"] == "Sigo con ello."
    assert first["presentations"][0]["text"].startswith("Soy Hefesto")
    _wait(runtime, alex, draft_id)
    assert [row["message"] for row in seen] == [MESSAGE, "Sí, hazlo"]
    # The same continuation recovered again says the same and starts nothing.
    again = runtime._agent_handoff(
        ALEX, "thread-design", "web-more", "Sí, hazlo", _guide_response()
    )
    assert again["presentations"] == more["presentations"]
    _wait(runtime, alex, draft_id)
    assert len(seen) == 2
    # A failed request changes nothing; an answer of Odyssey's brings the conversation back.
    failed = {"status": "failed", "message": "No se pudo.", "presentations": None}
    runtime._agent_handoff(ALEX, "thread-design", "web-fail", "Apunta algo", failed)
    assert conversation_agents.read_state(root, "thread-design", "vault")["agent"] == "hefesto"
    note = {"status": "completed", "message": "Anotado.", "presentations": None}
    assert runtime._agent_handoff(ALEX, "thread-design", "web-note", "Apunta algo", note) is note
    state = conversation_agents.read_state(root, "thread-design", "vault")
    assert state == {"conversation_id": "thread-design", "agent": "odyssey", "draft_id": draft_id}
    # Schema design again later: the same draft, introduced again since Odyssey was talking.
    later = runtime._agent_handoff(ALEX, "thread-design", "web-later", MESSAGE, _guide_response())
    assert later["presentations"][0]["text"].startswith("Soy Hefesto")
    assert conversation_agents.read_state(root, "thread-design", "vault")["draft_id"] == draft_id
    _wait(runtime, alex, draft_id)
    # A Forge thread keeps its agent whatever happens elsewhere.
    runtime._agent_handoff(ALEX, "hefesto-forge-x", "web-x", "x", note)
    assert conversation_agents.read_state(root, "hefesto-forge-x", "vault")["agent"] == "hefesto"


def test_the_planner_context_names_speakers_and_the_active_agent(tmp_path):
    from odyssey_runtime.composition import _planner_context

    resolver = _state(tmp_path)
    root = resolver.resolve(ALEX)
    store = LocalConversationStore(root, "thread-trip")
    store.append_turn(
        request_id="hefesto-1",
        role="assistant",
        text="¿Una persona o varias?",
        created_at=NOW,
        status="completed",
        speaker_id="hefesto",
    )
    plain = _planner_context(root, "thread-trip", store, "web-next", "vault")
    assert plain == [
        {"role": "user", "text": "Viaje a Madrid con mi familia el viernes"},
        {"role": "assistant", "text": "He anotado el viaje.", "speaker": "Odyssey"},
        {"role": "assistant", "text": "¿Una persona o varias?", "speaker": "Hefesto"},
    ]
    conversation_agents.write_state(
        root, "thread-trip", "hefesto", draft_id="forge-x", now=NOW, workspace="vault"
    )
    active = _planner_context(root, "thread-trip", store, "web-next", "vault")
    assert active[:3] == plain
    assert active[3]["text"].startswith("The person is currently talking with Hefesto")
    # Another workspace's state does not leak into this one.
    assert _planner_context(root, "thread-trip", store, "web-next", "other") == plain


def test_single_entry_continuation_through_the_queue(tmp_path, monkeypatch):
    """Two messages in one conversation, both through Odyssey's queue: handoff, then continuation."""
    observed: list = []
    runtime, vault = _factory(tmp_path, monkeypatch, observed, chosen_agent="hefesto")
    alex = AuthenticatedActorContext(ALEX)
    runtime.create_conversation(alex, conversation_id="thread-one")
    first = runtime.execute_product(MESSAGE, "web-1", "thread-one", alex)
    state = runtime.notes(
        "conversation_agent", {"conversation_id": "thread-one"}, authenticated_actor=alex
    )
    _wait(runtime, alex, state["draft_id"])
    second = runtime.execute_product("Sí, para varias personas", "web-2", "thread-one", alex)
    _wait(runtime, alex, state["draft_id"])
    assert first["presentations"][0]["text"] != second["presentations"][0]["text"]
    assert second["speaker_id"] == "hefesto"
    orfeo = [row for row in observed if row[0] == "orfeo"]
    assert orfeo[1][2][-1]["text"].startswith("The person is currently talking with Hefesto")
    assert {"role": "assistant", "text": "Propongo un cambio.", "speaker": "Hefesto"} in orfeo[1][2]
    hefesto = [row for row in observed if row[0] == "hefesto"]
    assert [row[1] for row in hefesto] == [MESSAGE, "Sí, para varias personas"]
    assert {"role": "user", "text": MESSAGE} in hefesto[1][2]
    assert all(row["text"] != "Sí, para varias personas" for row in hefesto[1][2])
    assert (
        runtime.notes(
            "conversation_agent", {"conversation_id": "thread-one"}, authenticated_actor=alex
        )["draft_id"]
        == state["draft_id"]
    ), "the same draft"
    assert not list(vault.rglob("*.md"))


def test_a_split_message_gives_hefesto_only_its_own_part(tmp_path):
    """Live CONV-S2: with the whole mixed message, Hefesto simulated and offered to save the part
    Odyssey had already written. Only its own unit's request goes to Hefesto now."""
    resolver = _state(tmp_path)
    seen: list = []
    runtime = _runtime(tmp_path, resolver, seen)
    root = resolver.resolve(ALEX)
    message = "Sí, adelante con eso, y apunta que el domingo 15 comí con Lluc."
    mixed = {
        "status": "completed",
        "message": "Sigo.\n\nHe registrado la comida.",
        "actions": [
            {
                "kind": "guide",
                "delegated_agent": "hefesto",
                "delegated_request": "Keep the proposed difficulty property.",
                "apolo": {"forge_proposal": {"scope": None}},
            },
            {"kind": "write", "status": "completed"},
        ],
        "presentations": [
            {"text": "Oferta", "unit_id": "0", "forge_proposal": {"scope": None}},
            {"text": "He registrado la comida.", "unit_id": "1"},
        ],
    }
    runtime._agent_handoff(ALEX, "thread-design", "web-mixed", message, mixed)
    draft_id = conversation_agents.read_state(root, "thread-design", "vault")["draft_id"]
    _wait(runtime, AuthenticatedActorContext(ALEX), draft_id)
    assert seen[0]["message"] == "Keep the proposed difficulty property."
    # A message entirely for Hefesto still goes as written.
    alone = {**mixed, "actions": mixed["actions"][:1], "presentations": mixed["presentations"][:1]}
    runtime._agent_handoff(ALEX, "thread-design", "web-alone", "Sí, adelante", alone)
    _wait(runtime, AuthenticatedActorContext(ALEX), draft_id)
    assert seen[1]["message"] == "Sí, adelante"
