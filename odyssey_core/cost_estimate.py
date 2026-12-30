"""Estimated provider cost of one request from the usage counters it already recorded.

Only recorded usage and a dated pricing table are used; nothing is measured again. A call
that reached the provider but has no usage, or whose model is not in the table, makes the
estimate ``partial`` (the known part) or ``unavailable`` (nothing known), never zero.
Cached input and cache writes are parts of ``input_tokens``; reasoning tokens are part of
``output_tokens``; neither is priced twice. A call marked ``prepared_plan`` reuses a plan
already prepared by recorded calls and reaches no provider.
"""

from __future__ import annotations

import json
import math
from collections.abc import Iterable, Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

PRICING_PATH = Path(__file__).resolve().parents[1] / "config" / "provider-pricing.json"
NO_PROVIDER_CALL = "prepared_plan"
MAX_AGENTS = 8
# Recorded call names to the agent the person sees in the message's journey.
_AGENT_BY_CALL = {
    "single_agent.prepare": "odyssey",
    "athena_guide": "atenea",
    "hefesto": "hefesto",
    "simulation": "simulation",
    "iris_visual": "iris",
    "iris_chart": "iris",
}


@lru_cache(maxsize=4)
def load_pricing(path: str = str(PRICING_PATH)) -> dict[str, Any] | None:
    """Read the dated pricing table, or ``None`` when it is missing or malformed."""
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(value, dict) or not isinstance(value.get("models"), dict):
        return None
    if not isinstance(value.get("as_of"), str) or len(value["as_of"]) != 10:
        return None
    return value


def _count(usage: Mapping[str, Any], key: str) -> int | None:
    value = usage.get(key, 0)
    return value if isinstance(value, int) and value >= 0 else None


def call_cost(model: Any, usage: Any, pricing: Mapping[str, Any]) -> float | None:
    """USD for one call's usage, or ``None`` when usage or the model's prices are unknown."""
    if not isinstance(usage, Mapping) or not isinstance(model, str):
        return None
    prices = pricing.get("models", {}).get(model)
    if not isinstance(prices, Mapping):
        return None
    counts = {
        key: _count(usage, key)
        for key in ("input_tokens", "cached_input_tokens", "cache_write_tokens", "output_tokens")
    }
    if any(value is None for value in counts.values()) or "input_tokens" not in usage:
        return None
    total_input = counts["input_tokens"]
    cached, written = counts["cached_input_tokens"], counts["cache_write_tokens"]
    if cached + written > total_input:
        return None  # inconsistent counters: do not guess which part is wrong
    try:
        rates = {
            key: float(prices[key])
            for key in ("input_per_million", "cached_input_per_million", "output_per_million")
        }
        write_rate = float(prices["cache_write_per_million"]) if written else 0.0
    except (KeyError, TypeError, ValueError):
        return None
    input_factor = output_factor = 1.0
    threshold = prices.get("long_context_input_tokens")
    if isinstance(threshold, int) and total_input > threshold:
        input_factor = float(prices.get("long_context_input_multiplier", math.nan))
        output_factor = float(prices.get("long_context_output_multiplier", math.nan))
    amount = (
        input_factor
        * (
            (total_input - cached - written) * rates["input_per_million"]
            + cached * rates["cached_input_per_million"]
            + written * write_rate
        )
        + output_factor * counts["output_tokens"] * rates["output_per_million"]
    ) / 1_000_000
    return amount if math.isfinite(amount) and amount >= 0 else None


def _calls(stages: Iterable[Any]) -> Iterable[tuple[str, Mapping[str, Any]]]:
    """Recorded provider calls; a stage without calls stands for itself if it has usage."""
    for stage in stages:
        if not isinstance(stage, Mapping):
            continue
        calls = [call for call in stage.get("provider_calls") or () if isinstance(call, Mapping)]
        if calls:
            for call in calls:
                yield str(call.get("name") or stage.get("name") or "provider"), call
        elif isinstance(stage.get("usage"), Mapping):
            yield str(stage.get("name") or "provider"), stage


def estimate_cost(
    calls: Iterable[tuple[str, Mapping[str, Any]]],
    pricing: Mapping[str, Any] | None,
    *,
    replayed: bool = False,
) -> dict[str, Any] | None:
    """Total and per-agent estimate for ``(call name, call record)`` pairs.

    Returns ``None`` when the request recorded no provider call at all.
    """
    agents: dict[str, dict[str, Any]] = {}
    for name, call in calls:
        if call.get("result_kind") == NO_PROVIDER_CALL and not call.get("usage"):
            continue
        agent = _AGENT_BY_CALL.get(name, name)[:40]
        row = agents.setdefault(
            agent,
            {
                "agent": agent,
                "amount_usd": 0.0,
                "calls": 0,
                "unknown_calls": 0,
                "tokens": {"input": 0, "cached_input": 0, "output": 0},
            },
        )
        row["calls"] += 1
        usage = call.get("usage")
        cost = None if pricing is None else call_cost(call.get("model"), usage, pricing)
        if isinstance(usage, Mapping):
            for key, target in (
                ("input_tokens", "input"),
                ("cached_input_tokens", "cached_input"),
                ("output_tokens", "output"),
            ):
                value = usage.get(key)
                if isinstance(value, int) and value >= 0:
                    row["tokens"][target] += value
        if cost is None:
            row["unknown_calls"] += 1
        else:
            row["amount_usd"] += cost
    if not agents:
        return None
    rows = list(agents.values())[:MAX_AGENTS]
    for row in rows:
        known = row["calls"] - row["unknown_calls"]
        row["status"] = (
            "estimated" if not row["unknown_calls"] else "partial" if known else "unavailable"
        )
        row["amount_usd"] = round(row["amount_usd"], 8) if known else None
    known_rows = [row for row in rows if row["amount_usd"] is not None]
    unknown = any(row["unknown_calls"] for row in rows)
    status = "estimated" if not unknown else "partial" if known_rows else "unavailable"
    result: dict[str, Any] = {
        "status": status,
        "amount_usd": round(sum(row["amount_usd"] for row in known_rows), 8)
        if known_rows
        else None,
        "pricing_basis": pricing["as_of"] if pricing else "0000-00-00",
        "tokens": {
            key: sum(row["tokens"][key] for row in rows)
            for key in ("input", "cached_input", "output")
        },
        "by_agent": rows,
    }
    if replayed:
        result["replayed"] = True
    return result


def estimate_request_cost(
    operational: Any, pricing: Mapping[str, Any] | None = None, *, replayed: bool = False
) -> dict[str, Any] | None:
    """Estimate from a serialized ``operational`` evidence mapping (its stages' calls)."""
    if not isinstance(operational, Mapping):
        return None
    stages = operational.get("stages")
    if not isinstance(stages, list):
        return None
    return estimate_cost(
        _calls(stages), load_pricing() if pricing is None else pricing, replayed=replayed
    )
