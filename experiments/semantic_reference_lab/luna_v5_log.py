"""Isolated V5-log payload builder; does not alter frozen V4 variants."""
from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from . import first_luna_live

PROMPT_PATH = Path(__file__).with_name("first_luna_prompt_v5_log.txt")


def luna_schema() -> dict[str, Any]:
    schema = first_luna_live.response_schema("minimal")
    schema["properties"].pop("owner")
    schema["required"].remove("owner")
    schema["properties"]["explanation"] = {"type": "string"}
    schema["required"].append("explanation")
    return schema


def luna_payload(message: str) -> dict[str, Any]:
    return {
        "model": first_luna_live.MODEL,
        "reasoning": {"effort": "low"},
        "store": False,
        "max_output_tokens": 4096,
        "instructions": PROMPT_PATH.read_text(encoding="utf-8").replace(
            "Return the supplied JSON, preserving the user's meaning and the evidence needed to find referenced entities.",
            "Return the supplied JSON, preserving the user's meaning and the evidence needed to find referenced entities, with a concise evidence-based explanation at the top level. Do not provide hidden reasoning.",
            1,
        ),
        "input": (
            f"Fixed reference time: {first_luna_live.FIXED_TIME.isoformat()} (Europe/Paris).\n"
            f"User message:\n{message}"
        ),
        "text": {"format": {"type": "json_schema", "name": "semantic_interpretation",
                              "strict": True, "schema": luna_schema()}},
    }
