"""Isolated V4-log and C-log requests over frozen semantic inputs."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from . import contextual_ablation, first_luna_live

def _hash(value: Any) -> str:
    data = value if isinstance(value, bytes) else json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(data).hexdigest()


def luna_schema() -> dict[str, Any]:
    schema = first_luna_live.response_schema("minimal")
    schema["properties"]["explanation"] = {"type": "string"}
    schema["required"].append("explanation")
    return schema


def luna_payload(message: str) -> dict[str, Any]:
    v4_prompt = Path(__file__).with_name("first_luna_prompt_v4.txt")
    prompt = v4_prompt.read_text(encoding="utf-8")
    # Replace the output-only sentence so the added top-level diagnostic is permitted.
    prompt = prompt.replace(
        "Return the supplied JSON, preserving the user's meaning and the evidence needed to find referenced entities.",
        "Return the supplied JSON, preserving the user's meaning and the evidence needed to find referenced entities, with a concise evidence-based explanation at the top level. Do not provide hidden reasoning.",
        1,
    )
    context = f"Fixed reference time: {first_luna_live.FIXED_TIME.isoformat()} (Europe/Paris).\nUser message:\n{message}"
    return {
        "model": first_luna_live.MODEL,
        "reasoning": {"effort": "low"},
        "store": False,
        "max_output_tokens": first_luna_live.MAX_OUTPUT_TOKENS,
        "instructions": prompt,
        "input": context,
        "text": {"format": {"type": "json_schema", "name": "semantic_interpretation", "strict": True, "schema": luna_schema()}},
    }


def strip_luna_explanation(raw: str) -> tuple[str, str]:
    """Separate diagnostic text before callers perform semantic validation."""
    parsed = json.loads(raw)
    if not isinstance(parsed, dict) or not isinstance(parsed.get("explanation"), str):
        raise ValueError("missing_diagnostic_explanation")
    explanation = parsed.pop("explanation")
    return json.dumps(parsed, ensure_ascii=False, separators=(",", ":")), explanation


def atlas_payload(call: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    request, payload = contextual_ablation.effective_payload(call, "C")
    system = payload["input"][0]["content"]
    # Replace the conflicting output-only instruction; all C evidence remains byte-identical.
    payload["input"][0]["content"] = system.replace(
        "Return only the requested decision.",
        "Return the requested decision with a concise evidence-based explanation. Do not provide hidden reasoning.",
        1,
    )
    payload["max_output_tokens"] = 512
    output_schema = payload["text"]["format"]["schema"]
    output_schema["properties"]["explanation"] = {"type": "string"}
    output_schema["required"].append("explanation")
    return request, payload


def strip_atlas_explanation(raw: dict[str, Any], candidate_ids: frozenset[str]) -> tuple[dict[str, Any], str, Any]:
    """Remove the diagnostic field before functional decision validation."""
    if not isinstance(raw, dict) or not isinstance(raw.get("explanation"), str):
        raise ValueError("missing_diagnostic_explanation")
    decision = dict(raw)
    explanation = decision.pop("explanation")
    from odyssey_core.contextual import validate_contextual_decision

    validated = validate_contextual_decision(decision, candidate_ids)
    return decision, explanation, validated

