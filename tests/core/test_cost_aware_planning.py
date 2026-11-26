"""Single Luna provider contract: there is no model fallback or extra provider charge."""

from __future__ import annotations

from dataclasses import dataclass

import pytest

from odyssey_core import cost_aware_planning
from odyssey_core.cost_aware_planning import LunaFirstRequestPlanner
from odyssey_core.experimental_luna_planning import PlannerEscalation
from odyssey_core.request_planning import (
    PlannerClarification,
    RequestPlan,
    RequestPlanningError,
)


@dataclass
class FakeLuna:
    result: object | None = None
    error: Exception | None = None
    calls: int = 0
    model: str = "gpt-5.6-luna"
    reasoning_effort: str = "low"
    last_usage: dict[str, int] | None = None
    last_attempt_count: int = 1
    last_response_id: str | None = "resp-test"
    last_provider_status: str | None = "completed"

    def plan(self, _request: str):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.result


def test_valid_luna_plan_calls_only_luna() -> None:
    luna = FakeLuna(RequestPlan(actions=(), limitations=()))
    planner = LunaFirstRequestPlanner(luna)
    assert isinstance(planner.plan("Record one fact."), RequestPlan)
    assert luna.calls == 1
    assert planner.last_attempt_count == 1
    assert [call.name for call in planner.last_provider_calls] == ["planner.luna"]


def test_luna_clarification_returns_without_another_model() -> None:
    luna = FakeLuna(PlannerClarification("UNRECOGNIZED_REQUEST"))
    planner = LunaFirstRequestPlanner(luna)
    assert planner.plan("???") == PlannerClarification("UNRECOGNIZED_REQUEST")
    assert luna.calls == 1
    assert planner.last_attempt_count == 1


def test_luna_escalation_yields_safe_clarification_without_another_model() -> None:
    luna = FakeLuna(PlannerEscalation())
    planner = LunaFirstRequestPlanner(luna)
    assert planner.plan("Unrepresentable request") == PlannerClarification("UNREPRESENTABLE_REQUEST")
    assert luna.calls == 1
    assert planner.last_attempt_count == 1


def test_luna_invalid_output_fails_closed_with_one_failed_call() -> None:
    luna = FakeLuna(
        error=RequestPlanningError("malformed structured result"),
        last_usage={"input_tokens": 11, "output_tokens": 2},
    )
    planner = LunaFirstRequestPlanner(luna)
    with pytest.raises(RequestPlanningError, match="malformed structured result"):
        planner.plan("Record a fact")
    assert luna.calls == 1
    assert planner.last_attempt_count == 1
    assert [call.name for call in planner.last_provider_calls] == ["planner.luna"]
    assert planner.last_provider_calls[0].error_category == "RequestPlanningError"
    assert planner.last_provider_calls[0].usage == {"input_tokens": 11, "output_tokens": 2}


def test_luna_provider_error_propagates_without_any_retry() -> None:
    luna = FakeLuna(error=RuntimeError("provider unavailable"))
    planner = LunaFirstRequestPlanner(luna)
    with pytest.raises(RuntimeError, match="provider unavailable"):
        planner.plan("What is recorded?")
    assert luna.calls == 1
    assert len(planner.last_provider_calls) == 1


def test_invalid_request_does_not_call_provider() -> None:
    luna = FakeLuna(RequestPlan(actions=(), limitations=()))
    planner = LunaFirstRequestPlanner(luna)
    with pytest.raises(RequestPlanningError, match="non-empty"):
        planner.plan("    ")
    assert luna.calls == 0


def test_unsupported_luna_result_fails_without_retry() -> None:
    luna = FakeLuna(object())
    planner = LunaFirstRequestPlanner(luna)
    with pytest.raises(TypeError, match="unsupported planner result"):
        planner.plan("What is recorded?")
    assert luna.calls == 1
    assert [call.name for call in planner.last_provider_calls] == ["planner.luna"]


def test_from_environment_constructs_only_luna(monkeypatch: pytest.MonkeyPatch) -> None:
    luna = object()
    made = []

    def make(cls, schema, context):
        made.append((schema, context))
        return luna

    monkeypatch.setattr(
        cost_aware_planning.OpenAILunaExperimentalPlanner,
        "from_environment",
        classmethod(make),
    )
    planner = LunaFirstRequestPlanner.from_environment(
        {"schema_version": 3}, {"timezone": "Europe/Paris"}
    )
    assert planner._luna is luna
    assert not hasattr(planner, "_sol")
    assert made == [({"schema_version": 3}, {"timezone": "Europe/Paris"})]


def test_no_sol_fallback_code_path_remains() -> None:
    from pathlib import Path

    source = Path(cost_aware_planning.__file__).read_text(encoding="utf-8")
    assert "sol_fallback" not in source
    assert "_plan_with_sol" not in source
    assert "OpenAIRequestPlanner" not in source
