"""Regression (DEV 20/12 18:10): the provider rejects the first preparation call for exhausted credit.

Offline: the provider error is built locally (HTTP 429, insufficient_quota /
credit_balance_exhausted); no API call, no vault. Expected technical outcome: the failure propagates
(it is not a semantic answer), the round is recorded as failed with its category, no tool runs, and
the stage trace keeps the provider's reason so an operator can tell exhausted credit from a bug.
"""

from __future__ import annotations

from threading import Lock
from time import perf_counter
from typing import Any

import httpx2
import openai
import pytest

from odyssey_core.observability import OperationalOutcome
from odyssey_runtime.single_agent import planner as single_agent
from tests.runtime.test_single_agent_observability import _Adapters, _agent, _Client, _planner

BODY = {
    "error": {
        "code": "credit_balance_exhausted",
        "message": "You have no credits remaining.",
        "param": None,
        "type": "insufficient_quota",
    }
}


def _quota_error() -> openai.RateLimitError:
    request = httpx2.Request("POST", "https://api.openai.com/v1/responses")
    return openai.RateLimitError(
        f"Error code: 429 - {BODY}", response=httpx2.Response(429, request=request), body=BODY
    )


class _Exhausted(_Client):
    def create(self, **kwargs: Any) -> Any:
        raise _quota_error()


def test_exhausted_credit_fails_round_one_without_tools() -> None:
    adapters = _Adapters(deep=True)
    planner = _planner(adapters)
    agent = _agent(_Exhausted([]))
    executed: list[str] = []
    agent._execute_sql = lambda args: executed.append("execute_sql")  # type: ignore[method-assign]
    agent.observer = lambda event, data: planner._observe_agent("prepare", event, data)

    with pytest.raises(openai.RateLimitError):
        agent._loop()

    (call,) = adapters.provider_calls
    assert call.outcome is OperationalOutcome.FAILED
    assert call.error_category == "RateLimitError"
    assert executed == []
    assert adapters.persisted[-1]["provider_calls"][0]["outcome"] == "failed"


def test_preparation_trace_keeps_the_provider_reason() -> None:
    planner = object.__new__(single_agent.AgentWritePlanner)
    planner.last_spans = ()
    planner._plan_origin = perf_counter()
    planner._plan_evidence_lock = Lock()
    recorded: list[tuple[str, str, Any]] = []
    planner._capture_adapter_evidence = lambda: None  # type: ignore[method-assign]
    planner._record_trace = lambda *row: recorded.append(row)  # type: ignore[method-assign]
    planner._record_skipped_after = lambda *_args: None  # type: ignore[method-assign]

    def prepare(*_args: Any) -> Any:
        raise _quota_error()

    with pytest.raises(openai.RateLimitError):
        planner._invoke("single_agent.prepare", prepare, "synthetic request", [])

    (stage, outcome, value) = recorded[-1]
    assert (stage, outcome, value["error_type"]) == (
        "single_agent.prepare",
        "failed",
        "RateLimitError",
    )
    assert "insufficient_quota" in value["error"] and "credit_balance_exhausted" in value["error"]
    (span,) = planner.last_spans
    assert span.outcome is OperationalOutcome.FAILED


def test_preparation_failure_reason_names_the_provider_rejection() -> None:
    from odyssey_runtime.composition import provider_failure_reason

    assert provider_failure_reason(_quota_error()) == "PROVIDER_QUOTA_EXHAUSTED"
    wrapped = RuntimeError("planner failed")
    wrapped.__cause__ = _quota_error()
    assert provider_failure_reason(wrapped) == "PROVIDER_QUOTA_EXHAUSTED"
    request = httpx2.Request("POST", "https://api.openai.com/v1/responses")
    limited = openai.RateLimitError(
        "Error code: 429 - rate", response=httpx2.Response(429, request=request), body=None
    )
    assert provider_failure_reason(limited) == "PROVIDER_RATE_LIMITED"
    assert provider_failure_reason(openai.APIConnectionError(request=request)) == (
        "PROVIDER_UNAVAILABLE"
    )
    assert provider_failure_reason(ValueError("plan invalid")) is None
