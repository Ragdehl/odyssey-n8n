"""Single-agent rounds reach the existing evidence channels (receipt, live progress, journey).

Synthetic provider responses only; no provider call, no vault. The agent's decisions, prompt and
messages to the model are unchanged: these checks cover telemetry alone.
"""

from __future__ import annotations

import hashlib
import json
from threading import Lock
from types import SimpleNamespace
from typing import Any

from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.local_conversations import ConversationRootResolver
from odyssey_core.observability import OperationalOutcome, ProviderCallEvidence
from odyssey_core.operation_queue import OperationQueue
from odyssey_runtime.composition import RuntimeComposition
from odyssey_runtime.delivery_results import LocalDeliveryResultStore
from odyssey_runtime.serialization import diagnostic_trace_to_activity
from odyssey_runtime.single_agent import agent as agent_module
from odyssey_runtime.single_agent import planner as single_agent

PLAN = {"status": "completed", "units": [], "explanation": "Synthetic plan explanation."}


class _Usage:
    def __init__(self, tokens: int) -> None:
        self.tokens = tokens

    def model_dump(self) -> dict[str, Any]:
        return {
            "input_tokens": self.tokens,
            "output_tokens": 10,
            "input_tokens_details": {"cached_tokens": self.tokens - 5},
        }

    def __getattr__(self, name: str) -> Any:
        dumped = self.model_dump()
        if name in dumped:
            return dumped[name]
        raise AttributeError(name)


class _Call(SimpleNamespace):
    type = "function_call"

    def model_dump(self, **_kwargs: Any) -> dict[str, Any]:
        return {"type": "function_call", "name": self.name, "call_id": self.call_id}


def _response(index: int, name: str, arguments: dict[str, Any]) -> SimpleNamespace:
    call = _Call(name=name, call_id=f"c{index}", arguments=json.dumps(arguments))
    return SimpleNamespace(id=f"resp-{index}", usage=_Usage(100 + index), output=[call])


class _Client:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self.responses = self
        self._queue = list(responses)
        self.inputs: list[int] = []

    def create(self, **kwargs: Any) -> SimpleNamespace:
        self.inputs.append(len(kwargs["input"]))
        return self._queue.pop(0)


def _agent(client: _Client) -> agent_module.SingleAgent:
    agent = agent_module.SingleAgent(
        client,
        schema={},
        repository=None,
        context_index=None,
        embedder=None,
        self_id=None,
        clock={},
    )
    agent.history = []
    agent._execute_sql = lambda args: {"columns": ["id"], "rows": []}  # type: ignore[method-assign]
    agent.check_plan = lambda plan: []  # type: ignore[method-assign]
    return agent


def test_each_round_is_observed_with_tools_and_the_plan_explanation() -> None:
    client = _Client(
        [_response(0, "execute_sql", {"sql": "SELECT 1"}), _response(1, "submit_plan", PLAN)]
    )
    agent = _agent(client)
    events: list[tuple[str, dict[str, Any]]] = []
    agent.observer = lambda event, data: events.append((event, data))

    result = agent._loop()

    assert result["outcome"] == "accepted" and result["rounds"] == 2
    assert [(event, data["round"]) for event, data in events] == [
        ("started", 0),
        ("completed", 0),
        ("started", 1),
        ("completed", 1),
    ]
    first, second = events[1][1], events[3][1]
    assert [tool["name"] for tool in first["tools"]] == ["execute_sql"]
    assert first["explanation"] is None
    assert second["explanation"] == "Synthetic plan explanation."
    assert second["duration_ms"] >= second["model_ms"] >= 0
    assert all("duration_ms" in row for row in result["trace"])


def test_a_failing_observer_never_changes_the_agent_loop() -> None:
    responses = [
        _response(0, "execute_sql", {"sql": "SELECT 1"}),
        _response(1, "submit_plan", PLAN),
    ]
    observed = _agent(_Client(list(responses)))

    def broken(_event: str, _data: dict[str, Any]) -> None:
        raise RuntimeError("telemetry down")

    observed.observer = broken
    plain_client = _Client(list(responses))
    plain = _agent(plain_client)
    assert observed._loop()["plan"] == plain._loop()["plan"] == PLAN
    assert observed.history == plain.history


class _Adapters:
    def __init__(self, deep: bool) -> None:
        self._evidence_lock = Lock()
        self.provider_calls: list[ProviderCallEvidence] = []
        self.diagnostic_trace: dict[str, Any] | None = {"provider_calls": []} if deep else None
        self.persisted: list[dict[str, Any]] = []

    def _persist_diagnostic_trace(self) -> None:
        self.persisted.append(json.loads(json.dumps(self.diagnostic_trace)))


def _planner(adapters: _Adapters) -> single_agent.AgentWritePlanner:
    planner = object.__new__(single_agent.AgentWritePlanner)
    planner.adapters = adapters
    return planner


def test_rounds_become_provider_calls_and_live_trace_records(monkeypatch) -> None:
    adapters = _Adapters(deep=True)
    planner = _planner(adapters)
    agent = _agent(
        _Client(
            [_response(0, "execute_sql", {"sql": "SELECT 1"}), _response(1, "submit_plan", PLAN)]
        )
    )
    agent.observer = lambda event, data: planner._observe_agent("prepare", event, data)
    agent._loop()

    calls = adapters.provider_calls
    assert [call.name for call in calls] == ["single_agent.prepare"] * 2
    assert [call.ordinal for call in calls] == [1, 2]
    assert all(call.outcome is OperationalOutcome.COMPLETED for call in calls)
    assert calls[0].usage == {"input_tokens": 100, "cached_input_tokens": 95, "output_tokens": 10}
    assert calls[0].model == agent_module.MODEL
    assert calls[0].result_metadata == {"round": 1, "tools": ["execute_sql"]}
    assert [span.name for span in calls[1].substeps] == ["provider.response", "tool.submit_plan"]
    # Live progress sees each round start before it finishes.
    assert adapters.persisted[0]["provider_calls"][0]["outcome"] == "started"
    final = adapters.persisted[-1]["provider_calls"]
    assert [row["outcome"] for row in final] == ["completed", "completed"]
    assert "arguments" not in json.dumps(final) and "SELECT" not in json.dumps(final)

    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_ACTOR", "odyssey-dev")
    activity = diagnostic_trace_to_activity({"adapter": adapters.persisted[-1]})
    assert activity == [
        {
            "name": "single_agent.prepare",
            "outcome": "completed",
            "summary": {"round": 1, "tools": ["execute_sql"]},
        },
        {
            "name": "single_agent.prepare",
            "outcome": "completed",
            "summary": {
                "round": 2,
                "tools": ["submit_plan"],
                "explanation": "Synthetic plan explanation.",
            },
        },
    ]


def test_without_deep_observability_only_the_receipt_is_recorded() -> None:
    adapters = _Adapters(deep=False)
    planner = _planner(adapters)
    agent = _agent(_Client([_response(0, "submit_plan", PLAN)]))
    agent.observer = lambda event, data: planner._observe_agent("prepare", event, data)
    agent._loop()
    assert len(adapters.provider_calls) == 1 and adapters.persisted == []


def test_a_failed_provider_round_is_recorded_as_failed() -> None:
    adapters = _Adapters(deep=True)
    planner = _planner(adapters)

    class _Failing(_Client):
        def create(self, **kwargs: Any) -> SimpleNamespace:
            raise TimeoutError("synthetic timeout")

    agent = _agent(_Failing([]))
    agent.observer = lambda event, data: planner._observe_agent("prepare", event, data)
    try:
        agent._loop()
    except TimeoutError:
        pass
    else:  # pragma: no cover - the provider error must propagate unchanged
        raise AssertionError("provider error was swallowed")
    (call,) = adapters.provider_calls
    assert call.outcome is OperationalOutcome.FAILED and call.error_category == "TimeoutError"
    assert adapters.persisted[-1]["provider_calls"][0]["outcome"] == "failed"


def test_live_progress_sequence_advances_with_each_observed_round(monkeypatch, tmp_path) -> None:
    actor = "44444444-5555-4666-8777-888888888888"
    request_id = "web-agent-rounds"
    conversation_id = "thread-agent-rounds"
    message = "synthetic request"
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        lambda *_args, **_kwargs: None,
        lambda: None,
        operation_queue=queue,
        conversation_root_resolver=resolver,
    )
    queue_id = hashlib.sha256(json.dumps([actor, request_id]).encode()).hexdigest()
    queue.receive(
        "vault",
        queue_id,
        message,
        "fingerprint",
        receipt={
            "request_id": request_id,
            "actor": actor,
            "authenticated": True,
            "conversation_id": conversation_id,
        },
    )
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_WRITE_PIPELINE", "sequential")
    monkeypatch.setenv("ODYSSEY_ACTOR", "odyssey-dev")
    store = LocalDeliveryResultStore(resolver.resolve(actor) / "delivery-results")
    fingerprint = store.fingerprint(message, conversation_id)
    sequences = []
    rows: list[dict[str, Any]] = []
    for row in (
        {"name": "single_agent.prepare", "outcome": "started", "round": 1},
        {"name": "single_agent.prepare", "outcome": "completed", "round": 1, "tools": []},
        {"name": "single_agent.prepare", "outcome": "started", "round": 2},
    ):
        if row["outcome"] == "completed":
            rows[-1] = row
        else:
            rows.append(row)
        store.save_incremental_diagnostic_trace(
            request_id, fingerprint, {"adapter": {"provider_calls": list(rows)}}
        )
        progress = runtime.product_progress(request_id, AuthenticatedActorContext(actor))
        sequences.append(progress["sequence"])
    assert sequences == sorted(sequences) and len(set(sequences)) == 3
    assert [entry["outcome"] for entry in progress["observed_activity"]] == [
        "completed",
        "started",
    ]
