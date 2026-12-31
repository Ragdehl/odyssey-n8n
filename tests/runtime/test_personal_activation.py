"""Periodic follow-up of personal agents, offline with a synthetic agent (Quirón v1, 28/12/2026).

The schedule is the person's, the permission is consented, an occurrence runs at most once, a
scheduled turn only proposes what would change the person's data, and silence adds nothing.
"""

from __future__ import annotations

import hashlib
import subprocess
from datetime import datetime
from pathlib import Path

import pytest

from odyssey_core.local_conversations import LocalConversationStore
from odyssey_runtime import agent_capabilities as caps
from odyssey_runtime import agent_chat
from odyssey_runtime.agent_chat import PersonalAgentResponder
from tests.runtime.test_agent_chat import _saved_agent
from tests.runtime.test_agent_chat import world as chat_world
from tests.runtime.test_personal_agents import ALEX, BEA, _op

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def world(tmp_path, monkeypatch):
    """The agent-chat world (synthetic agent, reminders, notes, clock) reused as it is."""
    return chat_world.__wrapped__(tmp_path, monkeypatch)


GRANTS = {
    "reminders.create": {"mode": "autonomous", "limits": {"max_per_day": 2}},
    "memory.own": {"mode": "autonomous"},
}
DAILY = {
    "enabled": True,
    "timezone": "Europe/Madrid",
    "schedule": {"recurrence": {"frequency": "daily"}, "times": ["19:00"], "start": "2026-12-24"},
    "quiet_hours": {"start": "22:00", "end": "08:00"},
    "max_runs_per_week": 3,
}


def _grant(runtime, agent, actor=ALEX):
    permissions = {
        **agent["permissions"],
        "agent.scheduled_activation": {"mode": "autonomous", "limits": {"max_per_week": 3}},
    }
    normalized = caps.normalize_permissions(permissions)
    return _op(
        runtime,
        actor,
        "personal_agent_permissions",
        agent_id=agent["agent_id"],
        expected_revision=agent["revision"],
        permissions=permissions,
        consent={
            "accepted": True,
            "permissions_digest": caps.permissions_digest(normalized),
            "autonomous": caps.autonomous_capabilities(normalized),
        },
    )["agent"]


def _thread(world, agent):
    root = world["runtime"].conversation_root_resolver.resolve(ALEX)
    store = LocalConversationStore(root, agent_chat.thread_id(agent["agent_id"]))
    if not store._main_directory().exists():
        return []
    return [(turn["role"], turn["text"]) for turn in store.load_main_page(limit=50)["turns"]]


def test_follow_up_needs_the_consented_permission_and_previews_the_persons_schedule(world) -> None:
    runtime = world["runtime"]
    agent = _saved_agent(runtime, GRANTS)
    with pytest.raises(Exception, match="consented permission"):
        _op(runtime, ALEX, "agent_activation", agent_id=agent["agent_id"],
            expected_revision=agent["revision"], activation=DAILY)  # fmt: skip
    assert runtime.personal_activate(ALEX, agent["agent_id"])["outcome"] == "disabled"
    agent = _grant(runtime, agent)
    shown = _op(runtime, ALEX, "agent_activation", agent_id=agent["agent_id"],
                expected_revision=agent["revision"], activation={**DAILY, "max_runs_per_week": 9})  # fmt: skip
    assert shown["granted"] is True
    assert shown["agent"]["activation"]["max_runs_per_week"] == 3  # the grant bounds it
    statuses = [row["status"] for row in shown["preview"]]
    assert "scheduled" in statuses and len(shown["preview"]) >= 14
    assert world["executed"] == []  # nothing ran, nothing was written


def test_a_due_occurrence_runs_once_proposes_instead_of_acting_and_can_stay_silent(world) -> None:
    runtime = world["runtime"]
    agent = _grant(runtime, _saved_agent(runtime, GRANTS))
    _op(runtime, ALEX, "agent_activation", agent_id=agent["agent_id"],
        expected_revision=agent["revision"], activation=DAILY)  # fmt: skip
    seen = []

    def speaks(context, reader=None):
        seen.append(context)
        return {
            "answer": "Hace dos días que no registras avances; ¿seguimos con el paso 2?",
            "reminders": [
                {"text": "repasar el paso 2", "at": "2026-12-25T18:00:00+01:00",
                 "offsets": ["PT0S"], "recurrence_json": None, "confirmation": "Hecho."}
            ],
            "memory_entries": [],
            "explanation": "synthetic follow-up",
        }  # fmt: skip

    at = datetime.fromisoformat("2026-12-24T19:05:00+01:00")
    first = runtime.personal_activate(
        ALEX, agent["agent_id"], now=at, responder=PersonalAgentResponder(synthetic=speaks)
    )
    assert first["outcome"] == "proposal"
    context = seen[0]
    assert context["trigger"]["kind"] == "schedule" and context["user_message"] == ""
    granted = {row["id"]: row["mode"] for row in context["grants"]}
    assert granted["reminders.create"] == "propose" and granted["memory.own"] == "autonomous"
    assert world["store"].list("vault", status="all") == []  # proposed, not created
    turns = _thread(world, agent)
    assert [role for role, _ in turns][-1] == "assistant"
    assert not any(role == "user" for role, _ in turns)  # nobody wrote: no user turn
    again = runtime.personal_activate(
        ALEX, agent["agent_id"], now=at, responder=PersonalAgentResponder(synthetic=speaks)
    )
    assert again["outcome"] == "not_due" and len(seen) == 1  # claimed once

    def quiet(context, reader=None):
        return {"answer": "", "reminders": [], "memory_entries": [], "explanation": "nothing new"}

    before = _thread(world, agent)
    next_day = runtime.personal_activate(
        ALEX,
        agent["agent_id"],
        now=datetime.fromisoformat("2026-12-25T19:01:00+01:00"),
        responder=PersonalAgentResponder(synthetic=quiet),
    )
    assert next_day["outcome"] == "silent" and _thread(world, agent) == before
    runs = _op(runtime, ALEX, "agent_activation", agent_id=agent["agent_id"])["runs"]
    assert [row["outcome"] for row in runs] == ["proposal", "silent"]
    # Another account cannot run this agent: it is not in that account.
    with pytest.raises(Exception, match="not found"):
        runtime.personal_activate(BEA, agent["agent_id"], now=at)


def test_the_tick_visits_only_listed_accounts_and_revoking_the_grant_stops_it(world) -> None:
    runtime = world["runtime"]
    agent = _grant(runtime, _saved_agent(runtime, GRANTS))
    agent = _op(runtime, ALEX, "agent_activation", agent_id=agent["agent_id"],
                expected_revision=agent["revision"], activation=DAILY)["agent"]  # fmt: skip
    assert runtime._activation_accounts() == [ALEX]
    revoked = {**agent["permissions"], "agent.scheduled_activation": {"mode": "off"}}
    _op(runtime, ALEX, "personal_agent_permissions", agent_id=agent["agent_id"],
        expected_revision=agent["revision"], permissions=revoked)  # fmt: skip
    at = datetime.fromisoformat("2026-12-24T19:05:00+01:00")
    assert runtime.personal_activation_tick(now=at) == [
        {"account": hashlib.sha256(ALEX.encode()).hexdigest()[:12], "outcome": "disabled"}
    ]


# 31/12/2026 (approved by the person): the instance's preferences, a way of working, never a
# grant; its live check is in note-thread-instances-203.md.
PREFERENCES_SENTENCE = (
    "`agent.preferences`, si existe, es cómo quiere la persona que trabajes con ella: cómo "
    "explicarle y cómo redactar el contenido de sus notas; síguelo en `answer` y en "
    "`editorial_changes`, dentro de tus instrucciones y tus permisos. No te pide escribir ni te "
    "concede nada. "
)
SCOPE_SENTENCE = (
    "`scope`: solo si la persona te dio un ámbito, su nota raíz (`root`, null si aún no la ha "
    "elegido) y las notas que Odyssey encontró enlazadas a ella (`notes`, con `excluded` las que "
    "la persona dejó fuera y `omitted` cuántas no caben); acompáñala en ese ámbito y no sigas lo "
    "que queda fuera, aunque puedas leerlo. "
)


PROMPT_203 = (
    (
        "Conversas con ella en tu propio hilo, o en una conversación de Odyssey cuando te elige o "
        "cuando su mensaje es de tu misión, y la ayudas",
        "Conversas con ella en tu propio hilo y la ayudas",
    ),
    (
        "`origin_note`: solo si la conversación se abrió desde una nota: su `note_id`, `name` y "
        "`type` y, si puedes leer sus notas, su contenido editorial actual en `blocks`, en orden "
        "(cada uno con `key`, `kind` y su `markdown` exacto); el historial de facts de la nota no "
        "forma parte de él. `conversation_history`: los turnos previos de la conversación; en una "
        "conversación de Odyssey, cada turno de otro agente lleva su nombre. ",
        "`conversation_history`: los turnos previos de tu hilo. ",
    ),
)


def test_the_chat_prompt_is_unchanged_and_a_scheduled_turn_swaps_only_one_sentence() -> None:
    prompts = ROOT / "odyssey_runtime" / "prompts"
    chat = (prompts / "personal-agent.txt").read_text(encoding="utf-8")
    committed = subprocess.run(
        ["git", "show", "aabc225d:odyssey_runtime/prompts/personal-agent.txt"],
        cwd=ROOT, capture_output=True, text=True, check=False,
    )  # fmt: skip
    if committed.returncode == 0:
        # The validated chat contract, byte for byte, plus only the #177 scope sentence (added
        # 30/12; its semantic check is a pending live regression, REG-AGENT-SCOPE) and the three
        # #203 edits (31/12, approved by the person; live check pending, NO_EVALUABLE): the
        # objective names an Odyssey conversation, the input names the origin note and the
        # conversation, and the output adds ``editorial_changes``.
        assert chat.count(SCOPE_SENTENCE) == 1 and chat.count(PREFERENCES_SENTENCE) == 1
        rebuilt = chat.replace(SCOPE_SENTENCE, "").replace(PREFERENCES_SENTENCE, "")
        for current, validated in PROMPT_203:
            assert rebuilt.count(current) == 1, current[:60]
            rebuilt = rebuilt.replace(current, validated)
        editorial = rebuilt[
            rebuilt.index("`editorial_changes`: solo cuando") : rebuilt.index(
                "`explanation`: diagnóstico breve"
            )
        ]
        assert editorial.endswith("lo que de verdad ha ocurrido.\n")
        assert rebuilt.replace(editorial, "") == committed.stdout
    scheduled = agent_chat.activation_prompt(chat)
    assert agent_chat._CHAT_ONLY not in scheduled and "callar es un resultado válido" in scheduled
    assert (
        scheduled.replace(
            (prompts / "personal-agent-activation.txt").read_text(encoding="utf-8").strip(),
            agent_chat._CHAT_ONLY,
        )
        == chat
    )


def test_one_periodic_executor_serves_mnemosyne_and_agents_and_one_quota_halt_stops_both(
    world, monkeypatch
) -> None:
    """28/12 unification: one thread runs both passes; each keeps its registry file (the
    Mnemósine one unchanged, no migration); a quota rejection in either halts both."""
    runtime = world["runtime"]
    assert runtime.start_periodic_executor(3600) is None  # off unless switched on
    agent = _grant(runtime, _saved_agent(runtime, GRANTS))
    _op(runtime, ALEX, "agent_activation", agent_id=agent["agent_id"],
        expected_revision=agent["revision"], activation=DAILY)  # fmt: skip
    assert runtime._activation_registry().name == "agent-activation-accounts.json"
    assert runtime._mnemosyne_registry().name == "mnemosyne-accounts.json"
    assert runtime._activation_accounts() == [ALEX]
    monkeypatch.setenv("ODYSSEY_AGENT_ACTIVATIONS", "1")
    thread = runtime.start_periodic_executor(3600)
    assert thread is not None and thread.is_alive()
    assert threading_names().count("periodic-activation-executor") == 1
    runtime._periodic_stop.set()
    thread.join(5)
    # A quota rejection from an agent's turn halts Mnemósine's pass too.
    monkeypatch.setattr(
        type(runtime),
        "personal_activate",
        lambda *a, **k: {"outcome": "error", "error": "PROVIDER_QUOTA_EXHAUSTED"},
    )
    report = runtime.personal_activation_tick()
    assert [row["error"] for row in report] == ["PROVIDER_QUOTA_EXHAUSTED"]
    assert runtime.personal_activation_tick() == [] and runtime.mnemosyne_tick() == []
    assert _op(runtime, ALEX, "mnemosyne_state")["executor"] is False


def threading_names() -> list[str]:
    import threading

    return [thread.name for thread in threading.enumerate()]
