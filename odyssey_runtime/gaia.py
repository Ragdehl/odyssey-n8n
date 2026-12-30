"""Gaia, the creator of personal agents: one structured turn per message (Olimpo phase 2).

Same pattern as Hefesto's designer: a scoped Responses call with Structured Outputs, the
configured model, an ``explanation`` kept as diagnosis only, and a synthetic mode for tests.
Gaia proposes; Core stores her proposals in the draft and the person decides. No live call is
made by the tests; a live pilot needs its own authorization.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any

from odyssey_core.observability import normalize_provider_usage

from . import agent_capabilities as caps
from .forge import DEFAULT_MODEL, DEFAULT_REASONING_EFFORT, ForgeResponseClient


def _nullable_string() -> dict[str, Any]:
    return {"type": ["string", "null"]}


def response_schema() -> dict[str, Any]:
    capability_ids = list(caps.CAPABILITIES)

    def strict(properties: Mapping[str, Any]) -> dict[str, Any]:
        return {
            "type": "object",
            "additionalProperties": False,
            "properties": dict(properties),
            "required": list(properties),
        }

    return strict(
        {
            "assistant_text": {"type": "string"},
            "definition_update": strict(
                {
                    "name": _nullable_string(),
                    "description": _nullable_string(),
                    "mission": _nullable_string(),
                    "instructions": _nullable_string(),
                }
            ),
            "name_suggestions": {"type": "array", "items": {"type": "string"}},
            "capability_proposals": {
                "type": "array",
                "items": strict(
                    {
                        "capability_id": {"type": "string", "enum": capability_ids},
                        "mode": {"type": "string", "enum": list(caps.MODES)},
                        "reason": {"type": "string"},
                    }
                ),
            },
            "simulation_scenarios": {
                "type": "array",
                "items": strict(
                    {
                        "request": {"type": "string"},
                        "capability_id": {"type": "string", "enum": capability_ids},
                    }
                ),
            },
            "ready_for_review": {"type": "boolean"},
            "unresolved_decision": _nullable_string(),
            "explanation": {"type": "string"},
        }
    )


def turn_context(
    draft: Mapping[str, Any],
    message: str,
    language: str,
    names_in_use: Mapping[str, Sequence[str]] | None = None,
) -> dict[str, Any]:
    """What Gaia receives: the draft as the source of truth, the catalogue and this thread."""
    return {
        "definition": {
            key: draft["definition"][key]
            for key in ("name", "description", "mission", "instructions")
        },
        "permissions": {key: grant["mode"] for key, grant in draft["permissions"].items()},
        "proposed_permissions": draft.get("proposed_permissions", []),
        "capabilities": [
            {
                key: row[key]
                for key in ("id", "kind", "effect", "modes", "limits", "available_now")
                if key in row
            }
            | ({"specialist": row["specialist"]} if "specialist" in row else {})
            | (
                {"separate_approval": row["separate_approval"]}
                if "separate_approval" in row
                else {}
            )
            for row in caps.catalogue()
        ],
        "conversation_history": [
            {"role": row["role"], "text": row["text"]}
            for row in draft.get("history", ())[-20:]
            if row.get("role") in {"user", "assistant"}
        ],
        "names_in_use": {key: list(value) for key, value in (names_in_use or {}).items()},
        "user_message": message,
        "active_language": language,
    }


class GaiaDesigner:
    """Pass one Gaia turn to the configured Responses model (or a synthetic function)."""

    def __init__(
        self,
        client: ForgeResponseClient | None = None,
        *,
        model: str | None = None,
        synthetic: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None = None,
        max_output_tokens: int | None = None,
        store: bool | None = None,
    ) -> None:
        self.client = client
        self.model = model or os.environ.get("ODYSSEY_GAIA_MODEL") or DEFAULT_MODEL
        self.synthetic = synthetic
        self.max_output_tokens = max_output_tokens
        self.store = store
        self.last_request: dict[str, Any] | None = None
        self.last_response: str | None = None
        self.last_usage: dict[str, int] | None = None
        self.last_latency_ms: float | None = None

    def respond(self, context: Mapping[str, Any]) -> dict[str, Any]:
        if self.synthetic is not None:
            return dict(self.synthetic(context))
        if self.client is None:
            from openai import OpenAI

            self.client = OpenAI(max_retries=0).responses
        prompt = (Path(__file__).parent / "prompts/gaia-agent-designer.txt").read_text(
            encoding="utf-8"
        )
        payload: dict[str, Any] = {
            "model": self.model,
            "reasoning": {"effort": DEFAULT_REASONING_EFFORT},
            "input": [
                {"role": "developer", "content": prompt},
                {
                    "role": "user",
                    "content": json.dumps(context, ensure_ascii=False, separators=(",", ":")),
                },
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "gaia_agent_turn",
                    "strict": True,
                    "schema": response_schema(),
                }
            },
        }
        if self.max_output_tokens is not None:
            payload["max_output_tokens"] = self.max_output_tokens
        if self.store is not None:
            payload["store"] = self.store
        self.last_request = payload
        self.last_response = None
        started = time.perf_counter()
        try:
            response = self.client.create(**payload)
        finally:
            self.last_latency_ms = (time.perf_counter() - started) * 1000
        self.last_usage = normalize_provider_usage(response)
        raw = getattr(response, "output_text", None)
        self.last_response = raw if isinstance(raw, str) else None
        if getattr(response, "status", None) != "completed" or not isinstance(raw, str) or not raw:
            raise RuntimeError("Gaia response did not complete")
        return json.loads(raw)
