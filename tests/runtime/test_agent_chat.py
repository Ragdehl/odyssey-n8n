"""Olimpo phase 3: talking with a saved personal agent and its first bounded action.

Synthetic and offline: the agent's turn is a synthetic function, reminders use the real
ReminderService over a temporary store, and the vault is a synthetic fixture that must stay
byte-identical. Core decides every request with the person's grant; nothing runs periodically.
"""

from __future__ import annotations

import pytest

from odyssey_core.local_conversations import ConversationRootResolver
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.reminders import ReminderStore
from odyssey_runtime import agent_capabilities as caps
from odyssey_runtime import agent_chat
from odyssey_runtime.agent_chat import PersonalAgentResponder, response_schema
from odyssey_runtime.composition import AuthenticatedActorContext, RuntimeComposition
from odyssey_runtime.gaia import GaiaDesigner
from odyssey_runtime.reminders import ReminderService
from tests.core.test_thread_follow_up import SCHEMA, Embedder, _vault
from tests.runtime.test_personal_agents import ALEX, BEA, _gaia_answer, _op, _vault_digest

NOW = "2026-12-24T10:00:00+01:00"


class _Calendar:
    def calendar_roles(self) -> dict:
        return {}

    def note_metadata(self) -> dict:
        return {}


def _agent_turn(context):
    """A synthetic agent: one reminder per «recuérdame», a memory entry per «prefiero»."""
    message = context["user_message"]
    reminders = []
    for index, part in enumerate(message.split("recuérdame")[1:]):
        reminders.append(
            {
                "text": part.strip(" ,.") or "practicar",
                "at": f"2026-12-2{5 + index}T18:00:00+01:00",
                "offsets": ["PT0S"],
                "recurrence_json": None,
                "confirmation": f"Te lo recordaré: {part.strip(' ,.')}.",
            }
        )
    if "sin hora" in message:
        reminders = [dict(reminders[0], at="mañana")]
    memory = (
        [{"kind": "instruction", "text": "Prefiere practicar por la tarde."}]
        if "prefiero" in message
        else []
    )
    return {
        "answer": "Claro.",
        "reminders": reminders,
        "memory_entries": memory,
        "explanation": "synthetic",
    }


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Madrid")
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    monkeypatch.setenv("ODYSSEY_TEST_CLOCK_NOW", NOW)
    repository, index = _vault(tmp_path)
    store = ReminderStore(tmp_path / "state" / "reminders.sqlite3")
    executed, contexts, readers = [], [], []

    def agent(context, reader=None):
        contexts.append(context)
        readers.append(reader)
        if context["user_message"].startswith(("cambia", "cancela")):
            targets = context.get("own_reminders") or [{"id": "rem-ajeno"}]
            action = "cancel" if context["user_message"].startswith("cancela") else "update"
            target = context["user_message"].split()[-1]
            return {
                "answer": "",
                "reminders": [],
                "reminder_changes": [
                    {
                        "reminder_id": target if target.startswith("rem-") else targets[0]["id"],
                        "action": action,
                        "text": None,
                        "at": "2026-12-25T19:30:00+01:00" if action == "update" else None,
                        "offsets": [],
                        "recurrence_json": None,
                        "confirmation": "",
                    }
                ],
                "memory_entries": [],
                "explanation": "synthetic change",
            }
        if context["user_message"].startswith(("tarea:", "nota:", "iris:", "atenea:", "hefesto:")):
            prefix, text = context["user_message"].split(":", 1)
            capability = {
                "tarea": "tasks.create",
                "nota": "delegate.hermes.memory",
                "iris": "delegate.iris.visualize",
                "atenea": "delegate.atenea.support",
                "hefesto": "delegate.hefesto.schema",
            }[prefix]
            return {
                "answer": "",
                "reminders": [],
                "reminder_changes": [],
                "delegations": [{"capability_id": capability, "request": text.strip()}] * 2,
                "memory_entries": [],
                "explanation": "synthetic delegation",
            }
        if reader is not None and "ana" in context["user_message"].lower():
            found = reader("search_semantic", {"query": "Ana", "limit": 3})
            notes = reader("read_notes", {"note_ids": ["ana"], "query": "Ana", "related_limit": 3})
            with pytest.raises(agent_chat.AgentChatError):
                reader("execute_sql", {"sql": "select 1"})
            names = sorted({row["name"] for row in notes["notes"]})
            return {
                "answer": f"Según tus notas: {', '.join(names)} ({len(found['candidates'])} candidatas).",
                "reminders": [],
                "memory_entries": [],
                "explanation": "synthetic read",
            }
        return _agent_turn(context)

    runtime = RuntimeComposition(
        core_execute=lambda *args: executed.append(args),
        refresh_indexes=lambda: None,
        notes_service=NotesQueryService(repository, SCHEMA, index),
        canonical_schema=SCHEMA,
        gaia_designer=GaiaDesigner(synthetic=_gaia_answer),
        personal_agent_responder=PersonalAgentResponder(synthetic=agent),
        reminder_service=ReminderService(
            store,
            "vault",
            _Calendar(),
            lambda: {"timestamp": NOW, "timezone": "Europe/Madrid"},
        ),
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        notes_embedder=Embedder(),
    )
    return {
        "runtime": runtime,
        "store": store,
        "executed": executed,
        "contexts": contexts,
        "readers": readers,
        "vault_before": _vault_digest(tmp_path),
        "tmp_path": tmp_path,
    }


def _saved_agent(runtime, permissions, actor=ALEX, draft_id="gaia-piano"):
    begun = _op(runtime, actor, "gaia_begin", draft_id=draft_id)
    turn = _op(
        runtime,
        actor,
        "gaia_turn",
        draft_id=draft_id,
        expected_revision=begun["draft"]["revision"],
        message="Quiero un agente para practicar piano",
        request_id="gaia-turn-0001",
        language="es",
    )
    updated = _op(
        runtime,
        actor,
        "gaia_update",
        draft_id=draft_id,
        expected_revision=turn["draft"]["revision"],
        permissions=permissions,
    )["draft"]
    return _op(
        runtime,
        actor,
        "gaia_save",
        draft_id=draft_id,
        expected_revision=updated["revision"],
        consent={
            "accepted": True,
            "permissions_digest": caps.permissions_digest(updated["permissions"]),
            "autonomous": caps.autonomous_capabilities(updated["permissions"]),
        },
    )["agent"]


def _say(runtime, agent, message, request_id, actor=ALEX):
    return _op(
        runtime,
        actor,
        "agent_chat_turn",
        agent_id=agent["agent_id"],
        message=message,
        request_id=request_id,
        language="es",
    )


def test_autonomous_reminders_are_created_once_traced_and_bounded_by_the_daily_limit(world):
    runtime, store = world["runtime"], world["store"]
    agent = _saved_agent(
        runtime,
        {
            "reminders.create": {"mode": "autonomous", "limits": {"max_per_day": 2}},
            "memory.own": {"mode": "autonomous"},
        },
    )
    begun = _op(runtime, ALEX, "agent_chat_begin", agent_id=agent["agent_id"], language="es")
    conversation_id = begun["conversation_id"]
    assert conversation_id == f"agent-{agent['agent_id']}"
    assert begun["journal"]["proposals"] == [] and world["contexts"] == []  # welcome: no AI

    first = _say(runtime, agent, "recuérdame la escala, prefiero la tarde", "agent-turn-0001")
    reminders = store.list("vault")
    assert len(reminders) == 1 and reminders[0]["created_by"] == f"{ALEX}/agent:{agent['agent_id']}"
    assert "Te lo recordaré: la escala" in first["turn"]["answer"]
    assert "Lo guardo en mi memoria" in first["turn"]["answer"]
    trace = first["journal"]["actions"]
    assert [(row["capability_id"], row["decision"], row["outcome"]) for row in trace] == [
        ("reminders.create", "autonomous", "created"),
        ("memory.own", "autonomous", "remembered"),
    ]
    assert trace[0]["reminder_id"] == reminders[0]["id"]
    assert trace[0]["request_id"] == "agent-turn-0001"

    # The same turn sent again is answered once: no second call, no second reminder.
    again = _say(runtime, agent, "recuérdame la escala, prefiero la tarde", "agent-turn-0001")
    assert again["turn"] == first["turn"] and len(world["contexts"]) == 1
    assert len(store.list("vault")) == 1

    # Two more in one turn: the limit (2 a day) lets one through; the other becomes a proposal.
    second = _say(
        runtime, agent, "recuérdame el arpegio, recuérdame el preludio", "agent-turn-0002"
    )
    decisions = [row["decision"] for row in second["turn"]["outcomes"]]
    assert decisions == ["autonomous", "limit_reached"]
    assert len(store.list("vault")) == 2
    assert [row["spec"]["text"] for row in second["journal"]["proposals"]] == ["el preludio"]
    assert "límite de recordatorios automáticos (2)" in second["turn"]["answer"]
    # The agent saw its grants, used_today and its memory; it never saw reminders (no read grant).
    context = world["contexts"][-1]
    grant = next(row for row in context["grants"] if row["id"] == "reminders.create")
    assert grant["used_today"] == 1 and grant["available_now"] is True
    assert "reminders" not in context
    assert context["own_memory"]["entries"][0]["text"] == "Prefiere practicar por la tarde."

    # The agent speaks in its own thread with its own speaker id; the memory keeps provenance.
    reopened = _op(runtime, ALEX, "agent_chat_begin", agent_id=agent["agent_id"])
    assert [row["role"] for row in reopened["turns"]] == ["assistant"] + ["user", "assistant"] * 2
    turns = runtime.load_conversation(conversation_id, AuthenticatedActorContext(ALEX))["turns"]
    assert turns[0]["request_id"] == "agent-welcome"
    assert {row.get("speaker_id") for row in turns if row["role"] == "assistant"} == {
        agent["agent_id"]
    }
    memory = _op(runtime, ALEX, "agent_memory", agent_id=agent["agent_id"], action="list")
    assert memory["memory"]["entries"][0]["source"] == {
        "conversation_id": conversation_id,
        "request_id": "agent-turn-0001",
    }
    assert world["executed"] == [] and _vault_digest(world["tmp_path"]) == world["vault_before"]


def test_proposals_wait_for_the_person_and_a_withdrawn_grant_is_not_widened(world):
    runtime, store = world["runtime"], world["store"]
    agent = _saved_agent(runtime, {"reminders.create": {"mode": "propose"}})
    turn = _say(runtime, agent, "recuérdame la escala, prefiero la tarde", "agent-turn-0001")
    assert store.list("vault") == []
    proposal = turn["journal"]["proposals"][0]
    assert "pendiente de tu confirmación" in turn["turn"]["answer"]
    assert "Te lo recordaré" not in turn["turn"]["answer"]
    # memory.own is off: the entry is refused and said so.
    assert "No tengo permiso para guardar memoria propia" in turn["turn"]["answer"]
    assert (
        _op(runtime, ALEX, "agent_memory", agent_id=agent["agent_id"], action="list")["memory"][
            "entries"
        ]
        == []
    )

    accepted = _op(
        runtime,
        ALEX,
        "agent_chat_decide",
        agent_id=agent["agent_id"],
        proposal_id=proposal["proposal_id"],
        decision="accept",
    )
    assert accepted["proposal"]["status"] == "accepted"
    assert [row["id"] for row in store.list("vault")] == [accepted["proposal"]["reminder_id"]]
    repeated = _op(
        runtime,
        ALEX,
        "agent_chat_decide",
        agent_id=agent["agent_id"],
        proposal_id=proposal["proposal_id"],
        decision="accept",
    )
    assert repeated["proposal"]["status"] == "accepted" and len(store.list("vault")) == 1
    assert accepted["journal"]["actions"][-1]["decision"] == "confirmed_by_user"

    # A second proposal, then the person withdraws the grant from the sheet: accepting fails safe.
    later = _say(runtime, agent, "recuérdame el arpegio", "agent-turn-0002")
    pending = later["journal"]["proposals"][0]
    current = _op(runtime, ALEX, "olimpo_agents")["agents"][0]
    _op(
        runtime,
        ALEX,
        "personal_agent_permissions",
        agent_id=agent["agent_id"],
        expected_revision=current["revision"],
        permissions={},
    )
    refused = _op(
        runtime,
        ALEX,
        "agent_chat_decide",
        agent_id=agent["agent_id"],
        proposal_id=pending["proposal_id"],
        decision="accept",
    )
    assert refused["proposal"]["status"] == "revoked" and len(store.list("vault")) == 1


def test_without_a_grant_nothing_happens_and_unusable_moments_are_not_guessed(world):
    runtime, store = world["runtime"], world["store"]
    agent = _saved_agent(runtime, {"notes.read": {"mode": "consult"}})
    turn = _say(runtime, agent, "recuérdame la escala", "agent-turn-0001")
    assert store.list("vault") == [] and turn["journal"]["proposals"] == []
    assert "No tengo permiso para crear recordatorios" in turn["turn"]["answer"]
    assert turn["turn"]["outcomes"][0]["decision"] == "not_granted"
    # notes.read is granted: the agent can read (its context says so), nothing else.
    grant = world["contexts"][-1]["grants"][0]
    assert grant == {"id": "notes.read", "mode": "consult", "available_now": True}
    assert world["contexts"][-1]["can_read_notes"] is True

    allowed = _saved_agent(
        runtime,
        {"reminders.create": {"mode": "autonomous"}, "reminders.read": {"mode": "consult"}},
        draft_id="gaia-other",
    )
    unusable = _say(runtime, allowed, "recuérdame la escala sin hora", "agent-turn-0002")
    assert store.list("vault") == []
    assert unusable["turn"]["outcomes"][0]["decision"] == "unusable"
    assert world["contexts"][-1]["reminders"] == []  # reminders.read: the agent sees the list


def test_another_account_cannot_talk_to_or_decide_for_someone_elses_agent(world):
    runtime, store = world["runtime"], world["store"]
    agent = _saved_agent(runtime, {"reminders.create": {"mode": "propose"}})
    proposal = _say(runtime, agent, "recuérdame la escala", "agent-turn-0001")["journal"][
        "proposals"
    ][0]
    for operation, payload in (
        ("agent_chat_begin", {}),
        ("agent_chat_turn", {"message": "recuérdame algo", "request_id": "agent-turn-0009"}),
        (
            "agent_chat_decide",
            {"proposal_id": proposal["proposal_id"], "decision": "accept"},
        ),
    ):
        with pytest.raises(ValueError, match="agent not found"):
            _op(runtime, BEA, operation, agent_id=agent["agent_id"], **payload)
    assert store.list("vault") == [] and len(world["contexts"]) == 1

    # Invalid turn payloads change nothing; deleting the agent removes its journal.
    with pytest.raises(ValueError):
        _say(runtime, agent, "x", "bad id")
    current = _op(runtime, ALEX, "olimpo_agents")["agents"][0]
    _op(
        runtime,
        ALEX,
        "personal_agent_delete",
        agent_id=agent["agent_id"],
        expected_revision=current["revision"],
    )
    root = ConversationRootResolver(world["tmp_path"] / "state").resolve(ALEX)
    assert agent_chat.load_journal(root, "vault", agent["agent_id"])["revision"] == 0


def test_agent_turn_contract_is_strict_and_the_prompt_never_claims_effects():
    schema = response_schema()
    assert set(schema["required"]) == {
        "answer",
        "reminders",
        "reminder_changes",
        "delegations",
        "memory_entries",
        "editorial_changes",
        "explanation",
    }
    delegation = schema["properties"]["delegations"]["items"]
    assert set(delegation["required"]) == {"capability_id", "request"}
    assert set(delegation["properties"]["capability_id"]["enum"]) == set(caps.DELEGATION_IDS)
    reminder = schema["properties"]["reminders"]["items"]
    assert reminder["additionalProperties"] is False
    assert set(reminder["required"]) == {"text", "at", "offsets", "recurrence_json", "confirmation"}
    prompt = (agent_chat.Path(agent_chat.__file__).parent / "prompts/personal-agent.txt").read_text(
        encoding="utf-8"
    )
    for section in ("OBJECTIVE", "INPUT", "OUTPUT FIELDS", "CONSTRAINTS"):
        assert section in prompt


def test_an_empty_agent_answer_with_nothing_asked_is_answered_with_a_fixed_sentence(tmp_path):
    """Live pilot 24/12 (REG-PA-EMPTY): the model returned an empty answer and no request."""
    from odyssey_runtime.agent_capabilities import default_permissions

    agent = {
        "agent_id": "pa-0123456789abcdef",
        "name": "Euterpe",
        "permissions": default_permissions(),
    }
    root = tmp_path / "root"
    agent_chat.ensure_thread(root, agent, now=NOW, language="ca")
    result = agent_chat.apply_turn(
        root,
        "vault",
        agent,
        request_id="agent-turn-0001",
        message="Recorda'm demà a les 9 trucar a la professora",
        response={"answer": " ", "reminders": [], "memory_entries": [], "explanation": "x"},
        language="ca",
        now=NOW,
        timezone="Europe/Madrid",
        local_date="2026-12-24",
        execute_reminder=lambda spec, key: pytest.fail("nothing may be created"),
    )
    assert result["answer"] == "No he sabut què respondre. M’ho pots dir d’una altra manera?"
    assert result["outcomes"] == []


def test_a_repeating_proposal_says_it_repeats():
    spec = {
        "anchor": {"kind": "absolute", "at": "2026-12-28T19:00:00+01:00"},
        "recurrence": {"frequency": "weekly", "weekdays": ["mo"]},
    }
    assert agent_chat._when(spec, "es") == "28/12/2026 19:00, cada semana"
    assert agent_chat._when({**spec, "recurrence": None}, "en") == "2026-12-28 19:00"


def test_reading_notes_needs_the_grant_uses_only_read_tools_and_is_traced(world):
    runtime = world["runtime"]
    reader_agent = _saved_agent(runtime, {"notes.read": {"mode": "consult"}})
    answer = _say(runtime, reader_agent, "¿Qué sabes de Ana?", "agent-turn-0001")
    assert answer["turn"]["answer"].startswith("Según tus notas: Ana")
    reads = [row for row in answer["journal"]["actions"] if row["capability_id"] == "notes.read"]
    assert [row["tool"] for row in reads] == ["search_semantic", "read_notes"]
    assert "ana" in reads[1]["note_ids"] and all(row["decision"] == "consult" for row in reads)
    # Without the grant no reader is given: the agent cannot read anything.
    blind = _saved_agent(runtime, {"reminders.create": {"mode": "propose"}}, draft_id="gaia-other")
    _say(runtime, blind, "¿Qué sabes de Ana?", "agent-turn-0002")
    assert world["readers"][-1] is None and world["contexts"][-1]["can_read_notes"] is False
    assert world["executed"] == [] and _vault_digest(world["tmp_path"]) == world["vault_before"]


def test_the_read_loop_is_bounded_and_offers_no_sql():
    names = [tool["name"] for tool in agent_chat.read_tools()]
    assert names == ["search_semantic", "read_notes", "explore_relations", "read_atomic_facts"]
    search = agent_chat.read_tools()[0]["parameters"]
    assert set(search["properties"]) == {"query", "limit"}

    class Call:
        type = "function_call"
        name = "read_notes"
        arguments = '{"note_ids": ["x"], "query": "x", "related_limit": 2}'
        call_id = "c1"

        def model_dump(self, exclude_none=True):
            return {"type": "function_call", "name": self.name, "call_id": self.call_id}

    class Reading:
        status = "completed"
        output = [Call()]
        output_text = ""
        usage = None

    class Done:
        status = "completed"
        output = []
        output_text = '{"answer": "ok", "reminders": [], "memory_entries": [], "explanation": "e"}'
        usage = None

    class Client:
        def __init__(self):
            self.requests = []

        def create(self, **payload):
            self.requests.append(payload)
            return Done() if payload.get("tool_choice") == "none" else Reading()

    class Reader:
        calls: list = []

        def __call__(self, name, args):
            return {"notes": []}

    client = Client()
    result = PersonalAgentResponder(client).respond({"user_message": "x"}, Reader())
    assert result["answer"] == "ok"
    assert len(client.requests) == agent_chat.MAX_READ_ROUNDS + 1
    assert client.requests[-1]["tool_choice"] == "none" and client.requests[0]["store"] is False


def test_an_agent_changes_or_cancels_only_its_own_active_reminders_within_its_grant(world):
    runtime, store = world["runtime"], world["store"]
    agent = _saved_agent(
        runtime,
        {"reminders.create": {"mode": "autonomous"}, "reminders.change_own": {"mode": "propose"}},
    )
    _say(runtime, agent, "recuérdame la escala", "agent-turn-0001")
    mine = store.list("vault")[0]
    # The person's own reminder (made through Hermes) is never the agent's to change.
    foreign = store.create(
        "vault",
        {
            "text": "dentista",
            "timezone": "Europe/Madrid",
            "anchor": {"kind": "absolute", "at": "2026-12-27T09:00:00+01:00"},
            "offsets": ["PT0S"],
        },
        ALEX,
        agent_chat.datetime.fromisoformat(NOW),
    )
    refused = _say(runtime, agent, f"cambia {foreign['id']}", "agent-turn-0002")
    assert refused["turn"]["outcomes"][0]["decision"] == "not_own"
    assert "Solo puedo cambiar o cancelar" in refused["turn"]["answer"]
    assert [row["id"] for row in world["contexts"][-1]["own_reminders"]] == [mine["id"]]
    # Its own reminder: a proposal (propose mode) that only the person's confirmation applies.
    proposed = _say(runtime, agent, "cambia la hora", "agent-turn-0003")
    proposal = proposed["journal"]["proposals"][0]
    assert proposal["operation"] == "update" and store.get("vault", mine["id"])["revision"] == 1
    assert "Propuesta de cambio" in proposed["turn"]["answer"]
    _op(
        runtime,
        ALEX,
        "agent_chat_decide",
        agent_id=agent["agent_id"],
        proposal_id=proposal["proposal_id"],
        decision="accept",
    )
    assert store.get("vault", mine["id"])["anchor"]["at"] == "2026-12-25T19:30:00+01:00"
    assert store.get("vault", foreign["id"])["revision"] == 1
    cancel = _say(runtime, agent, "cancela la escala", "agent-turn-0004")
    pending = cancel["journal"]["proposals"][0]
    assert "Propuesta de cancelar" in cancel["turn"]["answer"]
    decided = _op(
        runtime,
        ALEX,
        "agent_chat_decide",
        agent_id=agent["agent_id"],
        proposal_id=pending["proposal_id"],
        decision="accept",
    )
    assert decided["journal"]["actions"][-1]["outcome"] == "cancelled"
    assert store.get("vault", mine["id"])["status"] == "cancelled"
    # Without the grant the agent is not even shown its reminders.
    other = _saved_agent(
        runtime, {"reminders.create": {"mode": "autonomous"}}, draft_id="gaia-other"
    )
    _say(runtime, other, "hola", "agent-turn-0005")
    assert "own_reminders" not in world["contexts"][-1]


def _decide(runtime, agent, proposal_id, decision="accept"):
    return _op(
        runtime,
        ALEX,
        "agent_chat_decide",
        agent_id=agent["agent_id"],
        proposal_id=proposal_id,
        decision=decision,
        language="es",
    )


def test_a_task_goes_to_hermes_only_after_the_person_confirms_the_exact_request(world):
    """Edgar 24/12 (option B): a task is written by Hermes in the ordinary write flow."""
    import re

    runtime = world["runtime"]
    agent = _saved_agent(runtime, {"tasks.create": {"mode": "propose"}})
    request = "Crea una tarea: repasar el preludio antes del viernes"
    turn = _say(runtime, agent, f"tarea: {request}", "agent-turn-0001")
    # One delegation per turn, kept as a proposal; nothing is written and Hermes is not called.
    assert [row["outcome"] for row in turn["turn"]["outcomes"]] == ["proposed"]
    (proposal,) = turn["journal"]["proposals"]
    assert proposal["kind"] == "delegation" and proposal["request"] == request
    assert proposal["specialist"] == "Hermes"
    assert "Propuesta para Hermes, pendiente de tu confirmación" in turn["turn"]["answer"]
    assert world["executed"] == [] and _vault_digest(world["tmp_path"]) == world["vault_before"]

    accepted = _decide(runtime, agent, proposal["proposal_id"])
    handoff = accepted["delegation"]
    assert handoff["message"] == request and handoff["specialist"] == "Hermes"
    safe = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")  # the server's delivery IDs
    assert handoff["conversation_id"].startswith("thread-") and safe.match(
        handoff["conversation_id"]
    )
    assert handoff["request_id"].startswith("delegation-") and safe.match(handoff["request_id"])
    action = accepted["journal"]["actions"][-1]
    assert (action["decision"], action["outcome"]) == ("confirmed_by_user", "delegated")
    assert action["conversation_id"] == handoff["conversation_id"]
    # Confirming again returns the same handoff (delivered once by its request ID).
    assert _decide(runtime, agent, proposal["proposal_id"])["delegation"] == handoff
    assert world["executed"] == [] and _vault_digest(world["tmp_path"]) == world["vault_before"]

    # The agent later sees what became of it from Core's records only.
    _say(runtime, agent, "hola", "agent-turn-0002")
    assert world["contexts"][-1]["delegations"] == [
        {
            "capability_id": "tasks.create",
            "request": request,
            "status": "sent",
            "conversation_status": "not_started",
        }
    ]
    actor = AuthenticatedActorContext(ALEX)
    runtime.create_conversation(actor, conversation_id=handoff["conversation_id"])
    runtime.append_conversation_turn(
        handoff["conversation_id"],
        handoff["request_id"],
        "user",
        request,
        authenticated_actor=actor,
    )
    _say(runtime, agent, "¿y la tarea?", "agent-turn-0003")
    assert world["contexts"][-1]["delegations"][0]["conversation_status"] == "in_progress"
    runtime.append_conversation_turn(
        handoff["conversation_id"],
        handoff["request_id"],
        "assistant",
        "Hecho.",
        status="completed",
        authenticated_actor=actor,
    )
    _say(runtime, agent, "¿ya está?", "agent-turn-0004")
    assert world["contexts"][-1]["delegations"][0]["conversation_status"] == "completed"


def test_delegation_is_never_autonomous_and_unbuilt_specialists_are_refused(world):
    runtime = world["runtime"]
    # The new contract: tasks are never autonomous; a grant saved before 24/12 is only lowered.
    with pytest.raises(caps.AgentPermissionError):
        caps.normalize_permissions({"tasks.create": {"mode": "autonomous"}})
    legacy = {"tasks.create": {"mode": "autonomous", "limits": {"max_per_day": 3}}}
    assert caps.effective_permissions(legacy) == {"tasks.create": {"mode": "propose"}}
    assert caps.decide(legacy, "tasks.create")["decision"] == "proposal"

    agent = _saved_agent(
        runtime,
        {
            "delegate.hermes.memory": {"mode": "consult"},
            "delegate.iris.visualize": {"mode": "consult"},
        },
    )
    none = _say(runtime, agent, "tarea: comprar cuerdas", "agent-turn-0001")
    assert none["turn"]["outcomes"][0]["decision"] == "not_granted"
    assert "No tengo permiso para pedírselo a Hermes" in none["turn"]["answer"]
    consult = _say(runtime, agent, "nota: Ana toca el violín", "agent-turn-0002")
    assert consult["turn"]["outcomes"][0]["decision"] == "unavailable"
    iris = _say(runtime, agent, "iris: un gráfico de mis prácticas", "agent-turn-0003")
    assert iris["turn"]["outcomes"][0]["decision"] == "unavailable"
    assert "Todavía no puedo pedirle nada a Iris" in iris["turn"]["answer"]
    assert iris["journal"]["proposals"] == []
    assert world["executed"] == [] and _vault_digest(world["tmp_path"]) == world["vault_before"]


def test_a_rejected_or_revoked_delegation_is_never_sent(world):
    runtime = world["runtime"]
    agent = _saved_agent(runtime, {"delegate.hermes.memory": {"mode": "propose"}})
    first = _say(runtime, agent, "nota: Ana toca el violín", "agent-turn-0001")
    rejected = _decide(runtime, agent, first["journal"]["proposals"][0]["proposal_id"], "reject")
    assert rejected["proposal"]["status"] == "rejected" and rejected["delegation"] is None
    second = _say(runtime, agent, "nota: Ana toca la viola", "agent-turn-0002")
    pending = second["journal"]["proposals"][0]
    current = _op(runtime, ALEX, "olimpo_agents")["agents"][0]
    _op(
        runtime,
        ALEX,
        "personal_agent_permissions",
        agent_id=agent["agent_id"],
        expected_revision=current["revision"],
        permissions={},
    )
    revoked = _decide(runtime, agent, pending["proposal_id"])
    assert revoked["proposal"]["status"] == "revoked" and revoked["delegation"] is None
    thread = _op(runtime, ALEX, "agent_chat_begin", agent_id=agent["agent_id"])["turns"]
    assert thread[-1]["text"].startswith("Ya no tengo permiso para pedírselo a Hermes")
    assert world["executed"] == [] and _vault_digest(world["tmp_path"]) == world["vault_before"]


def test_the_model_history_holds_the_agents_own_words_not_cores_fixed_lines(world):
    """Pilot 24/12: a past «Propuesta para Hermes…» line read as the agent's own speech led it
    to deny a grant it had. The thread still shows every line; the model gets Core's facts as
    data (pending proposals, delegations) and its history only as it spoke."""
    runtime = world["runtime"]
    agent = _saved_agent(
        runtime, {"tasks.create": {"mode": "propose"}, "reminders.create": {"mode": "propose"}}
    )
    first = _say(runtime, agent, "tarea: repasar el preludio", "agent-turn-0001")
    _decide(runtime, agent, first["journal"]["proposals"][0]["proposal_id"], "reject")
    _say(runtime, agent, "recuérdame la escala", "agent-turn-0002")
    _say(runtime, agent, "hola", "agent-turn-0003")
    seen = world["contexts"][-1]["conversation_history"]
    texts = [row["text"] for row in seen]
    assert "tarea: repasar el preludio" in texts and "recuérdame la escala" in texts
    assert "Claro." in texts  # the agent's own words stay
    assert not any("Propuesta" in text or "De acuerdo, no" in text for text in texts)
    visible = _op(runtime, ALEX, "agent_chat_begin", agent_id=agent["agent_id"])["turns"]
    assert any("Propuesta para Hermes" in row["text"] for row in visible)
    assert any(row["text"].startswith("De acuerdo, no se lo paso") for row in visible)


class _Iris:
    """Iris's existing recipe, faked: records each consultation; never touches a dashboard."""

    def __init__(self, fail=False):
        self.questions, self.fail = [], fail

    def consult(self, question, *, actor_id):
        self.questions.append((question, actor_id))
        if self.fail:
            raise RuntimeError("Iris could not form a reproducible chart")
        chart = {
            "type": "bar",
            "title": "Prácticas por semana",
            "x_column": "w",
            "value_column": "n",
        }
        return {
            "chart": {"chart": chart, "columns": ["w", "n"], "rows": [["s1", 2]], "state": "ready"},
            "explanation": "synthetic",
        }

    def illustrate(self, question, *, actor_id, **_context):
        # Iris's visual mode says this request needs the person's data: her chart recipe answers.
        return {"kind": "chart", **self.consult(question, actor_id=actor_id)}


def test_consulting_iris_draws_a_real_chart_at_once_and_saves_nothing(world):
    runtime = world["runtime"]
    iris = _Iris()
    runtime.insights_service = iris
    agent = _saved_agent(runtime, {"delegate.iris.visualize": {"mode": "consult"}})
    turn = _say(runtime, agent, "iris: cuántas veces practiqué cada semana", "agent-turn-0001")
    assert iris.questions == [("cuántas veces practiqué cada semana", ALEX)]  # one call, depth 1
    assert [(row["decision"], row["outcome"]) for row in turn["turn"]["outcomes"]] == [
        ("consult", "consulted")
    ]
    assert "Iris: he dibujado «Prácticas por semana»" in turn["turn"]["answer"]
    (visual,) = turn["journal"]["visuals"]
    assert visual["state"] == "ready" and visual["chart"]["rows"] == [["s1", 2]]
    assert turn["journal"]["proposals"] == []  # read only: nothing to confirm
    _say(runtime, agent, "gracias", "agent-turn-0002")
    assert world["contexts"][-1]["delegations"][-1] == {
        "capability_id": "delegate.iris.visualize",
        "request": "cuántas veces practiqué cada semana",
        "status": "done",
        "title": "Prácticas por semana",
    }
    # Iris unavailable is said with a fixed line, never simulated.
    runtime.insights_service = _Iris(fail=True)
    failed = _say(runtime, agent, "iris: un mapa de mis conciertos", "agent-turn-0003")
    assert "Iris: no he podido preparar esa visualización" in failed["turn"]["answer"]
    assert failed["turn"]["outcomes"][0]["outcome"] == "not_applied"
    assert world["executed"] == [] and _vault_digest(world["tmp_path"]) == world["vault_before"]


def test_atenea_and_hefesto_receive_only_the_confirmed_request_by_explicit_selection(world):
    runtime = world["runtime"]
    agent = _saved_agent(
        runtime,
        {
            "delegate.atenea.support": {"mode": "consult"},
            "delegate.hefesto.schema": {"mode": "propose"},
        },
    )
    help_turn = _say(runtime, agent, "atenea: ¿cómo comparto una nota?", "agent-turn-0001")
    (help_proposal,) = help_turn["journal"]["proposals"]
    assert help_proposal["addressed_agent"] == "athena_guide"
    assert "Propuesta para Atenea" in help_turn["turn"]["answer"]
    handoff = _decide(runtime, agent, help_proposal["proposal_id"])["delegation"]
    assert handoff["addressed_agent"] == "athena_guide"
    assert handoff["message"] == "¿cómo comparto una nota?"

    schema_turn = _say(
        runtime, agent, "hefesto: añade la propiedad dificultad a piezas", "agent-turn-0002"
    )
    (schema_proposal,) = [
        row for row in schema_turn["journal"]["proposals"] if row["status"] == "pending"
    ]
    assert schema_proposal["separate_approval"] == "schema_publication"
    # The grant is withdrawn before the person confirms: nothing is handed to Hefesto.
    current = _op(runtime, ALEX, "olimpo_agents")["agents"][0]
    _op(
        runtime,
        ALEX,
        "personal_agent_permissions",
        agent_id=agent["agent_id"],
        expected_revision=current["revision"],
        permissions={"delegate.atenea.support": {"mode": "consult"}},
    )
    revoked = _decide(runtime, agent, schema_proposal["proposal_id"])
    assert revoked["proposal"]["status"] == "revoked" and revoked["delegation"] is None
    assert world["executed"] == [] and _vault_digest(world["tmp_path"]) == world["vault_before"]
