"""Isolated, injectable IA2 adapter to the existing Odyssey planner contract.

This module prepares and validates one model request. It does not resolve identities, execute
actions, access a vault, or persist data. Provider clients are supplied by the caller.
"""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from odyssey_core.experimental_luna_planning import (
    PlannerEscalation,
    luna_experimental_result_json_schema,
    validate_luna_experimental_result,
)
from odyssey_core.planner_capabilities import build_planner_capabilities, build_write_capabilities
from odyssey_core.request_planning import (
    PlannerClarification,
    RequestPlan,
    RequestPlanningError,
)

PROMPT_PATH = Path(__file__).with_name("ia2_prompt.txt")
MODEL = "gpt-5.6-luna"
EFFORT = "low"
MAX_OUTPUT_TOKENS = 2048


@dataclass(frozen=True, slots=True)
class IA2Receipt:
    """Raw provider evidence and its compiled Core-contract interpretation."""

    raw_json: str
    parsed_json: Mapping[str, Any] | None
    compiled: RequestPlan | PlannerClarification | PlannerEscalation | None
    response_id: str | None
    usage: Any
    error_type: str | None = None


def build_ia2_request(
    original: str,
    ia1_json: Mapping[str, Any],
    schema: Mapping[str, Any],
    current_context: Mapping[str, str],
    conversation_context: Sequence[Mapping[str, str]] = (),
    *,
    prompt_path: Path = PROMPT_PATH,
) -> dict[str, Any]:
    """Build the exact Responses API payload, without a client or provider access."""
    if not isinstance(original, str) or not original.strip():
        raise ValueError("original request must be non-empty")
    if not isinstance(ia1_json, Mapping):
        raise ValueError("IA1 result must be an object")
    if set(current_context) != {"date", "time", "timezone"} or not all(
        isinstance(value, str) and value.strip() for value in current_context.values()
    ):
        raise ValueError("current context must contain date, time, and timezone")

    provider_schema = luna_experimental_result_json_schema(schema)
    input_data = {
        "original_request": original,
        "ia1_interpretation": dict(ia1_json),
        "note_schema": schema,
        "capabilities": {
            "retrieval": build_planner_capabilities(schema, current_context=current_context),
            "write": build_write_capabilities(schema),
        },
        "conversation_context": [dict(turn) for turn in conversation_context],
    }
    return {
        "model": MODEL,
        "reasoning": {"effort": EFFORT},
        "store": False,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "instructions": prompt_path.read_text(encoding="utf-8"),
        "input": json.dumps(input_data, ensure_ascii=False, separators=(",", ":")),
        "text": {
            "format": {
                "type": "json_schema",
                "name": "odyssey_ia2_request_plan",
                "strict": True,
                "schema": provider_schema,
            }
        },
    }


def interpret_ia2(
    original: str,
    ia1_json: Mapping[str, Any],
    schema: Mapping[str, Any],
    current_context: Mapping[str, str],
    *,
    client: Any,
    conversation_context: Sequence[Mapping[str, str]] = (),
    prompt_path: Path = PROMPT_PATH,
) -> RequestPlan | PlannerClarification | PlannerEscalation:
    """Call the injected client and return only the compiled existing Core result."""
    receipt = interpret_ia2_with_receipt(
        original,
        ia1_json,
        schema,
        current_context,
        client=client,
        conversation_context=conversation_context,
        prompt_path=prompt_path,
    )
    if receipt.compiled is None:
        raise RequestPlanningError("IA2 response did not compile to the Core contract")
    return receipt.compiled


def interpret_ia2_with_receipt(
    original: str,
    ia1_json: Mapping[str, Any],
    schema: Mapping[str, Any],
    current_context: Mapping[str, str],
    *,
    client: Any,
    conversation_context: Sequence[Mapping[str, str]] = (),
    prompt_path: Path = PROMPT_PATH,
) -> IA2Receipt:
    """Retain the raw response alongside its validated Core result for offline evaluation."""
    payload = build_ia2_request(
        original,
        ia1_json,
        schema,
        current_context,
        conversation_context,
        prompt_path=prompt_path,
    )
    response = client.responses.create(**payload)
    raw = getattr(response, "output_text", None)
    if not isinstance(raw, str):
        raise RequestPlanningError("IA2 provider response has no output text")
    decoded = None
    compiled = None
    error_type = None
    try:
        decoded = json.loads(raw)
        if not isinstance(decoded, Mapping) or not isinstance(decoded.get("result"), Mapping):
            raise RequestPlanningError("IA2 provider response envelope is invalid")
        compiled = validate_luna_experimental_result(decoded["result"], schema)
    except (TypeError, ValueError, RequestPlanningError) as error:
        error_type = type(error).__name__
    return IA2Receipt(
        raw_json=raw,
        parsed_json=decoded if isinstance(decoded, Mapping) else None,
        compiled=compiled,
        response_id=getattr(response, "id", None),
        usage=_plain(getattr(response, "usage", None)),
        error_type=error_type,
    )


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, (dict, list, str, int, float, bool)):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return str(value)


def ia2_prompt_bytes(prompt_path: Path = PROMPT_PATH) -> int:
    """Return the effective static instruction size for experiment reporting."""
    return len(prompt_path.read_bytes())
