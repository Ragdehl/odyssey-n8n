"""Explicit agent selection with «@Name» (Edgar, 22/12/2026; docs/architecture/agent-mentions.md).

The browser removes the mention and sends the chosen agent's stable ID. The runtime only checks
that the ID is one this person may address (a permission on data, no semantic route), keeps it on
the durable receipt and on the user turn, and routes «@Atenea» / «@Hefesto» through the existing
guide and Hefesto handoff paths without a planner call. «@Hermes» follows the normal flow and takes
the conversation back from another agent.
"""

from __future__ import annotations

import pytest

from odyssey_core.application import ApplicationResult, ApplicationStatus
from odyssey_core.conversations import ConversationError
from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore
from odyssey_core.operation_queue import OperationQueue
from odyssey_core.request_planning import GuideAction, RequestPlan
from odyssey_runtime import conversation_agents
from odyssey_runtime.composition import RuntimeComposition
from odyssey_runtime.single_agent import planner as single_agent
from tests.runtime.test_queued_runtime import _decision
from tests.runtime.test_runtime_process_safety import USER_A


def _runtime(tmp_path, receipts):
    def prepare(receipt):
        receipts.append(dict(receipt))
        return _decision(receipt["message"], "READ"), {}

    def execute(message, request_id, actor, conversation_id, **kwargs):
        return ApplicationResult(request_id, ApplicationStatus.COMPLETED, (), ())

    return RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        operation_queue=OperationQueue(tmp_path / "queue.sqlite3"),
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        prepare_queued=prepare,
    )


def test_the_chosen_agent_travels_on_the_receipt_and_the_user_turn(tmp_path) -> None:
    receipts: list[dict] = []
    runtime = _runtime(tmp_path, receipts)
    actor = AuthenticatedActorContext(USER_A)
    result = runtime.execute_product(
        "¿cómo creo un tipo de nota?", "r1", "thread-a", actor, None, addressed_agent="athena_guide"
    )
    assert result["status"] == "completed"
    assert receipts[0]["addressed_agent"] == "athena_guide"
    # The message is the person's text without the mention; nothing else is added to it.
    assert receipts[0]["message"] == "¿cómo creo un tipo de nota?"
    root = runtime.conversation_root_resolver.resolve(USER_A)
    turns = LocalConversationStore(root, "thread-a").load_main_page()["turns"]
    assert [(t["role"], t.get("addressed_agent")) for t in turns][0] == ("user", "athena_guide")


def test_without_a_mention_the_receipt_and_turn_are_unchanged(tmp_path) -> None:
    receipts: list[dict] = []
    runtime = _runtime(tmp_path, receipts)
    runtime.execute_product("hola", "r1", "thread-a", AuthenticatedActorContext(USER_A), None)
    assert "addressed_agent" not in receipts[0]
    root = runtime.conversation_root_resolver.resolve(USER_A)
    turn = LocalConversationStore(root, "thread-a").load_main_page()["turns"][0]
    assert "addressed_agent" not in turn


@pytest.mark.parametrize("agent", ["gaia", "quiron", "hades", "zeus"])
def test_an_agent_the_person_cannot_address_is_refused_before_receipt(tmp_path, agent) -> None:
    receipts: list[dict] = []
    runtime = _runtime(tmp_path, receipts)
    with pytest.raises(conversation_agents.AddressedAgentError):
        runtime.execute_product(
            "hola", "r1", "thread-a", AuthenticatedActorContext(USER_A), None, addressed_agent=agent
        )
    assert receipts == []
    root = runtime.conversation_root_resolver.resolve(USER_A)
    assert not (root / "conversations").exists() or not list((root).rglob("*.json"))


def test_at_hermes_takes_the_conversation_back_from_hefesto(tmp_path) -> None:
    receipts: list[dict] = []
    runtime = _runtime(tmp_path, receipts)
    actor = AuthenticatedActorContext(USER_A)
    runtime.execute_product("primero", "r0", "thread-a", actor, None)
    root = runtime.conversation_root_resolver.resolve(USER_A)
    workspace = runtime.queue_workspace
    conversation_agents.write_state(
        root,
        "thread-a",
        conversation_agents.HEFESTO,
        draft_id="draft-1",
        now="2026-12-22T21:00:00+00:00",
        workspace=workspace,
    )
    runtime.execute_product("apunta algo", "r1", "thread-a", actor, None, addressed_agent="odyssey")
    state = conversation_agents.read_state(root, "thread-a", workspace)
    # Back with Hermes; Hefesto's bound draft stays for a later handoff.
    assert (state["agent"], state["draft_id"]) == ("odyssey", "draft-1")


def test_only_user_turns_carry_an_addressed_agent(tmp_path) -> None:
    store = LocalConversationStore(tmp_path, "thread-a")
    store.append_turn(
        request_id="r1",
        role="user",
        text="hola",
        created_at="2026-12-22T21:00:00+00:00",
        addressed_agent="hefesto",
    )
    # The same delivery replays idempotently; another agent for the same request conflicts.
    store.append_turn(
        request_id="r1",
        role="user",
        text="hola",
        created_at="2026-12-22T21:00:00+00:00",
        addressed_agent="hefesto",
    )
    with pytest.raises(ConversationError):
        store.append_turn(
            request_id="r1",
            role="user",
            text="hola",
            created_at="2026-12-22T21:00:00+00:00",
            addressed_agent="athena_guide",
        )
    with pytest.raises(ConversationError):
        store.append_turn(
            request_id="r2",
            role="assistant",
            text="ok",
            created_at="2026-12-22T21:00:01+00:00",
            addressed_agent="hefesto",
        )


@pytest.mark.parametrize(
    ("addressed", "expected"), [("athena_guide", None), ("hefesto", "hefesto")]
)
def test_addressed_preparation_is_the_existing_support_unit_without_a_model_call(
    monkeypatch: pytest.MonkeyPatch, addressed: str, expected: str | None
) -> None:
    planner = object.__new__(single_agent.AgentWritePlanner)
    planner.prepared_execution = None
    planner.review_feedback = None
    planner.reference_time = {"timestamp": "2026-12-22T21:00:00+00:00"}
    monkeypatch.setattr(planner, "_begin_plan", lambda *args: None, raising=False)
    monkeypatch.setattr(single_agent, "SESSIONS", single_agent.OrderedDict())
    monkeypatch.setattr(
        planner, "_new_agent", lambda: pytest.fail("no model for an @ selection"), raising=False
    )
    message = "Quiero que los eventos tengan acompañantes"
    preparation = planner.prepare_addressed(message, [], addressed)
    assert preparation["decision"]["operations"][0]["operation"] == "SUPPORT"
    assert preparation["agent_plan"]["units"][0]["instructions"] == [message]
    result = planner.plan(message, _preparation=preparation, _unit_index=0)
    assert isinstance(result, RequestPlan)
    # Atenea answers a guide unit with no named agent; Hefesto's unit names him (existing paths).
    assert result.actions == (GuideAction(message, agent=expected),)
