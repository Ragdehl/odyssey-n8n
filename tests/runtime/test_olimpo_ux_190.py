"""Olimpo UX after the mobile validation of #177 (#190, 30/12/2026). REG-OLIMPO-UX-190.

Synthetic and offline, on the world of ``test_agent_instances`` (product NoteSchema, synthetic
vault that must stay byte-identical, synthetic agent turns). What the page needs from Core:

- each instance's threads in Olimpo's list, so its conversations open in the ordinary chat;
- a root still to choose is offered the goal the instance's confirmed request had Hermes create
  (a recorded effect of that conversation, never inferred), and only the person saves it;
- the agent's chat speaks the page's language, else the saved one, else Spanish (never English
  by default);
- a thread number is ASCII digits only;
- an agent's push names the thread its message is in.
"""

from __future__ import annotations

from odyssey_core.local_conversations import LocalConversationStore
from odyssey_core.note_result_snapshots import affected_notes_snapshot
from odyssey_runtime import agent_chat
from tests.runtime import test_agent_instances
from tests.runtime.test_agent_instances import NOW, _activate
from tests.runtime.test_personal_agents import ALEX, _op, _vault_digest

# The same synthetic world as #177 (product NoteSchema, synthetic vault and agent turns).
world = test_agent_instances.world


def _root(runtime):
    return runtime.conversation_root_resolver.resolve(ALEX)


def _accepted_delegation(runtime, agent_id, conversation_id, created):
    """An accepted request to Hermes whose conversation recorded ``created`` notes."""
    root, workspace = _root(runtime), runtime.queue_workspace
    journal = agent_chat.load_journal(root, workspace, agent_id)
    journal["proposals"].append(
        {"proposal_id": f"p-{conversation_id}", "kind": "delegation", "status": "accepted",
         "capability_id": "delegate.hermes.memory", "conversation_id": conversation_id,
         "request": "Crea el objetivo"}
    )  # fmt: skip
    agent_chat._save_journal(root, workspace, journal)
    LocalConversationStore.create_conversation(root, now=NOW, conversation_id=conversation_id)
    store = LocalConversationStore(root, conversation_id)
    store.append_turn(request_id="r-1", role="user", text="Crea el objetivo", created_at=NOW)
    snapshot = affected_notes_snapshot(
        tuple(note_id for note_id, _change in created),
        NOW,
        tuple(
            {"note_id": note_id, "name": note_id, "type": "goal", "change": change, "facts": []}
            for note_id, change in created
        ),
    ).to_payload()
    store.append_turn(
        request_id="r-1", role="assistant", text="Hecho.", created_at=NOW, status="completed",
        note_result_snapshot=snapshot,
    )  # fmt: skip


def test_a_root_to_choose_is_offered_the_goal_its_confirmed_request_created(world) -> None:
    runtime = world["runtime"]
    agent = _activate(runtime, "gaia-q1", {"scope": {"root": None}})
    # An updated note, or one created elsewhere, is not offered; the created goal is.
    _accepted_delegation(runtime, agent["agent_id"], "thread-goal-1", [("ga", "updated")])
    _accepted_delegation(runtime, agent["agent_id"], "thread-goal-2", [("gb", "created")])
    view = _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"], candidates=True)
    assert view["scope"]["state"] == "pending"
    assert view["suggested_root"] == {"id": "gb", "name": "Correr un maratón", "type": "goal"}
    # Offering it chose nothing: the instance keeps its root to choose until the person saves.
    again = _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"])
    assert again["agent"]["scope"] == {"root": None, "exclude": []}
    saved = _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"],
                expected_revision=again["agent"]["revision"],
                scope={"root": "gb", "exclude": []}, candidates=True)  # fmt: skip
    assert saved["scope"]["root"]["id"] == "gb"
    assert "suggested_root" not in saved
    assert _vault_digest(world["tmp_path"]) == world["before"]


def test_no_root_is_suggested_without_a_created_goal_of_the_admitted_types(world) -> None:
    runtime = world["runtime"]
    agent = _activate(runtime, "gaia-q1", {"scope": {"root": None}})
    # «t1» is a task: not a root this template admits, so it is never offered.
    _accepted_delegation(runtime, agent["agent_id"], "thread-task-1", [("t1", "created")])
    view = _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"], candidates=True)
    assert view["suggested_root"] is None
    # A rejected or pending request opened no conversation of the person's: nothing to read.
    plain = _activate(runtime, "gaia-q2", {"scope": {"root": None}})
    assert _op(runtime, ALEX, "agent_instance", agent_id=plain["agent_id"],
               candidates=True)["suggested_root"] is None  # fmt: skip


def test_olimpo_lists_each_instance_threads_for_the_ordinary_chat(world) -> None:
    runtime = world["runtime"]
    agent = _activate(runtime, "gaia-q1", {"scope": {"root": "ga"}})
    listed = {row["agent_id"]: row for row in _op(runtime, ALEX, "olimpo_agents")["agents"]}
    assert listed[agent["agent_id"]]["threads"] == []
    first = _op(runtime, ALEX, "agent_chat_begin", agent_id=agent["agent_id"], language="es")
    second = _op(runtime, ALEX, "agent_chat_begin", agent_id=agent["agent_id"], language="es",
                 new_thread=True)  # fmt: skip
    listed = {row["agent_id"]: row for row in _op(runtime, ALEX, "olimpo_agents")["agents"]}
    assert listed[agent["agent_id"]]["threads"] == [
        {"conversation_id": first["conversation_id"], "number": 1},
        {"conversation_id": second["conversation_id"], "number": 2},
    ]
    # The thread is an ordinary conversation: the page loads it as any other.
    page = LocalConversationStore(_root(runtime), second["conversation_id"]).load_main_page(limit=5)
    assert page["turns"][0]["speaker_id"] == agent["agent_id"]


def test_the_agent_chat_never_falls_back_to_english(world) -> None:
    runtime = world["runtime"]
    agent = _activate(runtime, "gaia-q1", {"scope": {"root": "ga"}})
    begun = _op(runtime, ALEX, "agent_chat_begin", agent_id=agent["agent_id"])
    assert begun["turns"][0]["text"].startswith("Soy ")
    assert agent_chat._language(None) == "es"
    assert agent_chat._language("de") == "es"
    assert agent_chat._language("ca") == "ca"


def test_a_thread_number_is_ascii_digits_only() -> None:
    assert agent_chat.thread_ref("agent-pa-00000000000000a1_2") == ("pa-00000000000000a1", 2)
    # Arabic-Indic and full-width digits pass str.isdigit(); they never name a thread.
    assert agent_chat.thread_ref("agent-pa-00000000000000a1_\u0662") is None
    assert agent_chat.thread_ref("agent-pa-00000000000000a1_\uff12") is None
    assert agent_chat.thread_ref("agent-pa-00000000000000a1_02") is None
