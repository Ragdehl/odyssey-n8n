"""Short request-scoped handles for UUID identifiers between Core and the single agent.

Synthetic provider responses only. The handles are mechanical and bijective: the model sees
``nN`` instead of each standalone UUID; Core, the trace and the plan keep the real UUIDs.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

from odyssey_runtime.single_agent import agent as agent_module
from odyssey_runtime.single_agent.agent import IdHandles

A = "16857301-1b87-439d-b302-e1c500587004"
B = "76096b13-9a49-4002-a113-9b92d400536e"


def test_handles_are_deterministic_bijective_and_leave_other_ids_alone() -> None:
    handles = IdHandles()
    shown = handles.to_model(json.dumps({"rows": [[A, "Ana"], [B, "Bea"], [A, "Ana"]]}))
    assert A not in shown and B not in shown
    assert json.loads(shown) == {"rows": [["n1", "Ana"], ["n2", "Bea"], ["n1", "Ana"]]}
    # Embedded identifiers (request ids, locators) and slugs are not standalone UUIDs.
    embedded = f"web-{A}:0 alex-test"
    assert handles.to_model(embedded) == embedded
    sent = handles.from_model(
        {
            "references": [{"note_id": "n2", "candidate_ids": ["n1", "n9"], "mention": "n1"}],
            "sql": "SELECT name FROM notes WHERE id IN ('n1', 'n9') AND alias = n1",
        }
    )
    assert sent["references"][0]["note_id"] == B
    # A handle never issued is passed through, so Core reports it as before.
    assert sent["references"][0]["candidate_ids"] == [A, "n9"]
    # Only exact values and quoted SQL literals are translated, never free text or SQL aliases.
    assert sent["sql"] == f"SELECT name FROM notes WHERE id IN ('{A}', 'n9') AND alias = n1"
    assert IdHandles().to_model(shown) == shown


class _Call(SimpleNamespace):
    type = "function_call"

    def model_dump(self, **_kwargs: Any) -> dict[str, Any]:
        return {"type": "function_call", "name": self.name, "call_id": self.call_id}


class _Usage:
    def model_dump(self) -> dict[str, Any]:
        return {"input_tokens": 1, "output_tokens": 1}


def _response(index: int, name: str, arguments: dict[str, Any]) -> SimpleNamespace:
    call = _Call(name=name, call_id=f"c{index}", arguments=json.dumps(arguments))
    return SimpleNamespace(id=f"r{index}", usage=_Usage(), output=[call])


class _Client:
    def __init__(self, responses: list[SimpleNamespace]) -> None:
        self.responses = self
        self._queue = list(responses)

    def create(self, **kwargs: Any) -> SimpleNamespace:
        return self._queue.pop(0)


def test_the_model_sees_handles_while_core_and_the_plan_keep_real_uuids() -> None:
    plan = {"status": "completed", "references": [{"note_id": "n2"}], "units": []}
    client = _Client(
        [
            _response(0, "execute_sql", {"sql": "SELECT id FROM notes"}),
            _response(1, "read_notes", {"note_ids": ["n2"], "query": "", "related_limit": 0}),
            _response(2, "submit_plan", plan),
        ]
    )
    agent = agent_module.SingleAgent(
        client,
        schema={},
        repository=None,
        context_index=None,
        embedder=None,
        self_id=None,
        clock={},
    )
    agent.history = [{"role": "user", "content": [{"type": "input_text", "text": "m"}]}]
    received: dict[str, Any] = {}
    agent._execute_sql = lambda args: {"columns": ["id"], "rows": [[A], [B]]}  # type: ignore[method-assign]

    def read_notes(args: dict[str, Any]) -> dict[str, Any]:
        received["read"] = args["note_ids"]
        return {"notes": [{"id": args["note_ids"][0], "name": "Bea"}]}

    def check_plan(args: dict[str, Any]) -> list[str]:
        received["plan"] = args
        return []

    agent._read_notes = read_notes  # type: ignore[method-assign]
    agent.check_plan = check_plan  # type: ignore[method-assign]
    result = agent._loop()

    assert received["read"] == [B]
    assert received["plan"]["references"][0]["note_id"] == B
    assert result["outcome"] == "accepted"
    assert result["plan"]["references"][0]["note_id"] == B
    assert result["id_handles"] == {"n1": A, "n2": B}
    outputs = [
        item["output"] for item in agent.history if item.get("type") == "function_call_output"
    ]
    assert all(A not in text and B not in text for text in outputs)
    assert '"n2"' in outputs[1]
    # The trace keeps the real identifiers Core used.
    assert result["trace"][1]["arguments"]["note_ids"] == [B]
    assert result["trace"][0]["output"]["rows"] == [[A], [B]]
