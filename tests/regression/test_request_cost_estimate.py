"""Estimated cost per message and per agent, from recorded usage only (synthetic, offline).

Regression for the cost audit of 22/12/2026: the request detail carried no cost since the n8n
workflow was retired, Hefesto's usage went to a shared list nobody read, simulations dropped
their calls, and the single-agent ``planner`` record (no API call) looked like a call with
missing usage. Oracles are consequences: the amount a person sees, its status and what is
never counted twice; no provider is called.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from odyssey_core.conversations import (
    ConversationError,
    _validate_estimated_cost,
    _validate_request_detail,
)
from odyssey_core.cost_estimate import (
    NO_PROVIDER_CALL,
    call_cost,
    estimate_cost,
    estimate_request_cost,
    load_pricing,
)
from odyssey_runtime import forge_simulation, forge_threads
from odyssey_runtime.public_edge import EdgeConfig, handle_api
from odyssey_runtime.single_agent.planner import AgentWritePlanner

PRICING = {
    "as_of": "2026-12-22",
    "models": {
        "model-a": {
            "input_per_million": 0.1,
            "cached_input_per_million": 0.01,
            "cache_write_per_million": 0.125,
            "output_per_million": 0.5,
            "long_context_input_tokens": 272000,
            "long_context_input_multiplier": 2.0,
            "long_context_output_multiplier": 1.5,
        }
    },
}


def _usage(input_tokens: int, cached: int = 0, output: int = 0, reasoning: int = 0, **extra: int):
    return {
        "input_tokens": input_tokens,
        "cached_input_tokens": cached,
        "output_tokens": output,
        "reasoning_tokens": reasoning,
        **extra,
    }


def test_cached_and_reasoning_tokens_are_parts_never_priced_twice() -> None:
    # 2000 uncached input, 8000 cached input, 2000 output of which 1500 reasoning.
    cost = call_cost("model-a", _usage(10000, cached=8000, output=2000, reasoning=1500), PRICING)
    assert cost == pytest.approx((2000 * 0.1 + 8000 * 0.01 + 2000 * 0.5) / 1e6)
    written = call_cost("model-a", _usage(1000, cache_write_tokens=400), PRICING)
    assert written == pytest.approx((600 * 0.1 + 400 * 0.125) / 1e6)


def test_long_context_tier_applies_above_the_threshold_only() -> None:
    at = call_cost("model-a", _usage(272000, output=100), PRICING)
    above = call_cost("model-a", _usage(272001, output=100), PRICING)
    assert at == pytest.approx((272000 * 0.1 + 100 * 0.5) / 1e6)
    assert above == pytest.approx((2 * 272001 * 0.1 + 1.5 * 100 * 0.5) / 1e6)


@pytest.mark.parametrize(
    ("model", "usage"),
    [
        ("unknown-model", _usage(100, output=10)),
        ("model-a", None),
        ("model-a", {"output_tokens": 10}),
        ("model-a", _usage(100, cached=200)),
        ("model-a", _usage(100, output=-1)),
    ],
)
def test_unknown_price_or_usage_is_unknown_not_zero(model: str, usage: Any) -> None:
    assert call_cost(model, usage, PRICING) is None


def test_partial_and_unavailable_keep_the_known_part_and_never_show_zero() -> None:
    known = ("single_agent.prepare", {"model": "model-a", "usage": _usage(1000, output=100)})
    failed = ("single_agent.prepare", {"model": "model-a", "usage": None})
    partial = estimate_cost([known, failed], PRICING)
    assert partial["status"] == "partial"
    assert partial["amount_usd"] == pytest.approx((1000 * 0.1 + 100 * 0.5) / 1e6)
    assert partial["by_agent"][0]["unknown_calls"] == 1
    unavailable = estimate_cost([failed], PRICING)
    assert unavailable["status"] == "unavailable" and unavailable["amount_usd"] is None
    no_table = estimate_cost([known], None)
    assert no_table["status"] == "unavailable" and no_table["amount_usd"] is None
    assert estimate_cost([], PRICING) is None


def test_prepared_plan_record_is_not_a_provider_call() -> None:
    assert AgentWritePlanner.last_result_kind == NO_PROVIDER_CALL
    operational = {
        "stages": [
            {
                "name": "single_agent.prepare",
                "provider_calls": [
                    {
                        "name": "single_agent.prepare",
                        "model": "model-a",
                        "usage": _usage(4000, cached=3000, output=500),
                    },
                    {
                        "name": "single_agent.prepare",
                        "model": "model-a",
                        "usage": _usage(5000, cached=4000, output=3000, reasoning=2000),
                    },
                ],
            },
            {
                "name": "planner",
                "provider_calls": [
                    {"name": "planner", "model": "model-a", "result_kind": NO_PROVIDER_CALL}
                ],
            },
        ]
    }
    cost = estimate_request_cost(operational, PRICING)
    assert cost["status"] == "estimated"
    assert [row["agent"] for row in cost["by_agent"]] == ["odyssey"]
    assert cost["by_agent"][0]["calls"] == 2
    assert cost["tokens"] == {"input": 9000, "cached_input": 7000, "output": 3500}


def test_stage_usage_counts_only_when_the_stage_has_no_calls() -> None:
    usage = _usage(1000, output=100)
    with_calls = {
        "stages": [
            {
                "name": "athena_guide",
                "usage": usage,
                "provider_calls": [{"name": "athena_guide", "model": "model-a", "usage": usage}],
            }
        ]
    }
    without_calls = {"stages": [{"name": "athena_guide", "model": "model-a", "usage": usage}]}
    once = (1000 * 0.1 + 100 * 0.5) / 1e6
    assert estimate_request_cost(with_calls, PRICING)["amount_usd"] == pytest.approx(once)
    assert estimate_request_cost(without_calls, PRICING)["amount_usd"] == pytest.approx(once)
    row = estimate_request_cost(with_calls, PRICING)["by_agent"][0]
    assert (row["agent"], row["status"], row["calls"]) == ("atenea", "estimated", 1)


def test_mixed_agents_keep_separate_rows_and_sum_the_total() -> None:
    cost = estimate_cost(
        [
            ("hefesto", {"model": "model-a", "usage": _usage(2000, output=300)}),
            ("simulation", {"model": "model-a", "usage": _usage(1000, output=100)}),
            ("simulation", {"model": "model-a", "usage": None}),
        ],
        PRICING,
    )
    rows = {row["agent"]: row for row in cost["by_agent"]}
    assert rows["hefesto"]["status"] == "estimated"
    assert rows["simulation"]["status"] == "partial"
    assert cost["status"] == "partial"
    assert cost["amount_usd"] == pytest.approx(
        rows["hefesto"]["amount_usd"] + rows["simulation"]["amount_usd"]
    )


def test_estimates_pass_both_detail_validators_and_invented_zero_does_not() -> None:
    cost = estimate_cost(
        [
            ("single_agent.prepare", {"model": "model-a", "usage": _usage(10, output=1)}),
            ("single_agent.prepare", {"model": "model-a", "usage": None}),
        ],
        PRICING,
        replayed=True,
    )
    _validate_estimated_cost(cost)
    _validate_estimated_cost(
        {"status": "estimated", "amount_usd": 0.1, "pricing_basis": "2026-09-07"}
    )
    for invalid in (
        {**cost, "status": "unavailable"},
        {**cost, "replayed": False},
        {**cost, "by_agent": [{**cost["by_agent"][0], "amount_usd": None}]},
        {**cost, "extra": 1},
    ):
        with pytest.raises(ConversationError):
            _validate_estimated_cost(invalid)


def test_shipped_pricing_table_is_dated_and_prices_only_verified_models() -> None:
    pricing = load_pricing()
    assert pricing is not None and pricing["as_of"] == "2026-12-22"
    assert set(pricing["models"]) == {"gpt-6-luna"}
    assert "developers.openai.com" in pricing["source"]


def _edge_request(result: dict[str, Any], tmp_path: Path) -> dict[str, Any]:
    persisted: list[dict[str, Any]] = []

    def post(path: str, payload: Any, timeout: int) -> tuple[int, Any]:
        if path == "/execute":
            return 200, result
        persisted.append(payload)
        return 200, {}

    (tmp_path / "index.html").write_text("<!doctype html>", encoding="utf-8")
    config = EdgeConfig(
        web_root=tmp_path,
        internal_base_url="http://127.0.0.1:9",
        environment="DEV",
        dev_stable_user_id="synthetic-actor",
    )
    body = {
        "request": "Una nota sintética",
        "request_id": "web-cost-1",
        "conversation_id": "thread-cost",
    }
    answer = handle_api(config, "request", body, {"authenticated_actor": {}}, post)
    assert persisted and persisted[0]["request_detail"] == answer["request_detail"]
    return answer


def _execution(**extra: Any) -> dict[str, Any]:
    return {
        "request_id": "web-cost-1",
        "status": "completed",
        "kind": "write",
        "message": "Hecho.",
        "operational": {
            "total_duration_ms": 1200,
            "stages": [
                {
                    "name": "single_agent.prepare",
                    "outcome": "completed",
                    "provider_calls": [
                        {
                            "name": "single_agent.prepare",
                            "model": "gpt-6-luna",
                            "usage": _usage(20000, cached=16000, output=3000, reasoning=2000),
                        }
                    ],
                },
                {
                    "name": "planner",
                    "outcome": "completed",
                    "provider_calls": [
                        {"name": "planner", "model": "gpt-6-luna", "result_kind": NO_PROVIDER_CALL}
                    ],
                },
            ],
        },
        **extra,
    }


def test_edge_adds_the_estimate_to_the_message_detail_and_flags_replays(tmp_path: Path) -> None:
    answer = _edge_request(_execution(), tmp_path)
    cost = answer["request_detail"]["estimated_cost"]
    assert cost["status"] == "estimated" and cost["pricing_basis"] == "2026-12-22"
    assert cost["amount_usd"] == pytest.approx((4000 * 0.1 + 16000 * 0.01 + 3000 * 0.5) / 1e6)
    assert "replayed" not in cost
    _validate_request_detail(answer["request_detail"], "web-cost-1", "assistant")
    replay = _edge_request(_execution(delivery_replayed=True), tmp_path)
    assert replay["request_detail"]["estimated_cost"]["replayed"] is True


def test_simulation_keeps_the_child_calls_and_a_failed_child_is_unknown(tmp_path: Path) -> None:
    child = _execution()
    calls = forge_simulation._provider_calls(child)
    assert [call["name"] for call in calls] == ["simulation", "simulation"]
    cost = estimate_cost(
        [("simulation", call) for call in calls],
        PRICING | {"models": {"gpt-6-luna": PRICING["models"]["model-a"]}},
    )
    assert cost["status"] == "estimated" and cost["by_agent"][0]["calls"] == 1
    failed = estimate_cost([("simulation", forge_simulation.UNKNOWN_CALL)], PRICING)
    assert failed["status"] == "unavailable"


def test_hefesto_turn_carries_its_cost_into_the_conversation(tmp_path: Path) -> None:
    cost = estimate_cost(
        [("hefesto", {"model": "model-a", "usage": _usage(3000, cached=1000, output=400)})],
        PRICING,
    )
    from odyssey_core.local_conversations import LocalConversationStore

    LocalConversationStore.create_conversation(
        tmp_path, now="2026-12-22T12:00:00+00:00", conversation_id="hefesto-thread"
    )
    forge_threads.append_entry(
        tmp_path,
        "hefesto-thread",
        {
            "role": "assistant",
            "text": "Propuesta lista.",
            "request_id": "hefesto-turn-1",
            "estimated_cost": cost,
        },
        now="2026-12-22T12:00:00+00:00",
        language="es",
    )
    turns = LocalConversationStore(tmp_path, "hefesto-thread").load_main_page()["turns"]
    detail = next(turn for turn in turns if turn["role"] == "assistant")["request_detail"]
    assert detail["estimated_cost"] == cost


# --- Atenea: every request actually sent is counted once, with its usage when known ---------

_GUIDE_OUTPUT = {
    "message": "Te explico.",
    "feedback_report": None,
    "explanation": "Help.",
    "forge_proposal": None,
    "visualization_demos": None,
}
_GUIDE_USAGE = {
    "input_tokens": 9000,
    "input_tokens_details": {"cached_tokens": 6000},
    "output_tokens": 300,
    "output_tokens_details": {"reasoning_tokens": 120},
}


class _GuideClient:
    """Synthetic provider: each script step answers, answers unusable text, or raises."""

    def __init__(self, script: list[str]) -> None:
        import types

        self.script = list(script)
        self.payloads: list[dict[str, Any]] = []
        self.responses = types.SimpleNamespace(create=self.create)

    def create(self, **payload: Any) -> Any:
        import json
        import types

        self.payloads.append(payload)
        step = self.script.pop(0)
        if step == "raise":
            raise TimeoutError("synthetic network failure")
        text = json.dumps(_GUIDE_OUTPUT) if step == "ok" else "not json"
        return types.SimpleNamespace(output_text=text, usage=dict(_GUIDE_USAGE))


def test_guide_reports_each_sent_request_before_reading_it_and_keeps_its_input() -> None:
    from odyssey_runtime.write_stages import PublicAthenaGuide

    client = _GuideClient(["ok", "ok", "invalid", "raise"])
    guide = PublicAthenaGuide({"types": []}, client=client)
    plain = guide.respond("¿Qué es Hades?", [])
    calls: list[dict[str, Any]] = []
    sinked = guide.respond("¿Qué es Hades?", [], calls=calls)
    assert plain == sinked == _GUIDE_OUTPUT
    assert client.payloads[0] == client.payloads[1], "the evidence never changes the input"
    assert calls == [
        {
            "usage": {
                "input_tokens": 9000,
                "cached_input_tokens": 6000,
                "output_tokens": 300,
                "reasoning_tokens": 120,
            },
            "responded": True,
        }
    ]
    after: list[dict[str, Any]] = []
    with pytest.raises(ValueError):
        guide.respond("¿Qué es Hades?", [], calls=after)
    assert after[0]["responded"] and after[0]["usage"]["input_tokens"] == 9000
    before: list[dict[str, Any]] = []
    with pytest.raises(TimeoutError):
        guide.respond("¿Qué es Hades?", [], calls=before)
    assert before == [{"usage": None, "responded": False}]
    assert guide.last_usage is None, "a failed request never keeps the previous usage"


def test_guide_failing_before_any_request_reports_none(monkeypatch, tmp_path: Path) -> None:
    from odyssey_runtime import write_stages

    monkeypatch.setattr(write_stages, "_ROOT", tmp_path)
    calls: list[dict[str, Any]] = []
    client = _GuideClient(["ok"])
    with pytest.raises(OSError):
        write_stages.PublicAthenaGuide({}, client=client).respond("x", [], calls=calls)
    assert calls == [] and client.payloads == []


def _guide_runtime(tmp_path: Path, monkeypatch, client: _GuideClient):
    from odyssey_runtime import write_stages
    from tests.runtime.test_conversation_agents import _factory

    real_guide = write_stages.PublicAthenaGuide
    runtime, _vault = _factory(tmp_path, monkeypatch, [])
    monkeypatch.setattr(
        write_stages, "PublicAthenaGuide", lambda schema: real_guide(schema, client=client)
    )
    return runtime


def _athena_stage(response: dict[str, Any]) -> dict[str, Any]:
    (stage,) = [s for s in response["operational"]["stages"] if s["name"] == "athena_guide"]
    return stage


@pytest.mark.parametrize(
    ("step", "outcome", "call_outcomes", "status"),
    [
        ("ok", "completed", ["completed"], "estimated"),
        ("invalid", "failed", ["completed"], "estimated"),
        ("raise", "failed", ["failed"], "unavailable"),
    ],
)
def test_runtime_counts_atenea_success_and_failures_once(
    tmp_path: Path, monkeypatch, step: str, outcome: str, call_outcomes: list[str], status: str
) -> None:
    from odyssey_core.identity_boundary import AuthenticatedActorContext

    client = _GuideClient([step])
    runtime = _guide_runtime(tmp_path, monkeypatch, client)
    from tests.runtime.test_conversation_agents import ALEX

    actor = AuthenticatedActorContext(ALEX)
    runtime.create_conversation(actor, conversation_id="thread-guide")
    response = runtime.execute_product("¿Cómo funciona Hades?", "web-guide", "thread-guide", actor)
    stage = _athena_stage(response)
    assert stage["outcome"] == outcome
    assert [call["outcome"] for call in stage["provider_calls"]] == call_outcomes
    assert len(client.payloads) == 1, "no extra request to measure"
    cost = estimate_request_cost(response["operational"])
    rows = {row["agent"]: row for row in cost["by_agent"]}
    assert rows["atenea"]["calls"] == 1 and rows["atenea"]["status"] == status
    if status == "estimated":
        price = PRICING["models"]["model-a"]
        expected = (
            3000 * price["input_per_million"]
            + 6000 * price["cached_input_per_million"]
            + 300 * price["output_per_million"]
        ) / 1e6
        assert rows["atenea"]["amount_usd"] == pytest.approx(expected)
    # A replay returns the stored answer: no new request, flagged as no new cost.
    again = runtime.execute_product("¿Cómo funciona Hades?", "web-guide", "thread-guide", actor)
    assert len(client.payloads) == 1
    assert again["delivery_replayed"] is True
    replayed = estimate_request_cost(again["operational"], replayed=True)
    assert replayed["replayed"] is True
    assert replayed["by_agent"] == cost["by_agent"], "the stored evidence, not a second count"


def test_a_new_attempt_after_a_failure_counts_only_its_own_request(
    tmp_path: Path, monkeypatch
) -> None:
    from odyssey_core.identity_boundary import AuthenticatedActorContext

    client = _GuideClient(["invalid", "raise", "ok"])
    runtime = _guide_runtime(tmp_path, monkeypatch, client)
    from tests.runtime.test_conversation_agents import ALEX

    actor = AuthenticatedActorContext(ALEX)
    runtime.create_conversation(actor, conversation_id="thread-retry")
    stages = []
    for index in range(3):
        response = runtime.execute_product(
            "¿Cómo funciona Hades?", f"web-retry-{index}", "thread-retry", actor
        )
        stages.append(_athena_stage(response))
    usages = [[call.get("usage") for call in stage["provider_calls"]] for stage in stages]
    assert usages[0][0]["input_tokens"] == 9000
    assert usages[1] == [None], "the failed attempt never inherits the earlier usage"
    assert usages[2][0]["cached_input_tokens"] == 6000
    assert len(client.payloads) == 3


def test_atenea_cost_sits_beside_other_agents_without_double_counting() -> None:
    usage = _usage(9000, cached=6000, output=300)
    operational = {
        "stages": [
            {
                "name": "planner.preparation",
                "provider_calls": [
                    {"name": "single_agent.prepare", "model": "model-a", "usage": usage}
                ],
            },
            {
                "name": "planner",
                "provider_calls": [
                    {"name": "planner", "model": "model-a", "result_kind": NO_PROVIDER_CALL}
                ],
            },
            {
                "name": "athena_guide",
                "usage": usage,
                "provider_calls": [{"name": "athena_guide", "model": "model-a", "usage": usage}],
            },
            {
                "name": "athena_guide",
                "outcome": "failed",
                "provider_calls": [{"name": "athena_guide", "model": "model-a", "usage": None}],
            },
        ]
    }
    cost = estimate_request_cost(operational, PRICING)
    rows = {row["agent"]: row for row in cost["by_agent"]}
    one = call_cost("model-a", usage, PRICING)
    assert rows["odyssey"]["amount_usd"] == pytest.approx(one)
    assert rows["atenea"]["amount_usd"] == pytest.approx(one)
    assert (rows["atenea"]["calls"], rows["atenea"]["unknown_calls"]) == (2, 1)
    assert cost["status"] == "partial" and cost["amount_usd"] == pytest.approx(2 * one)
