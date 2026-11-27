"""Isolated Luna semantic-only harness; never resolves or writes notes."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[2]
PROMPT_PATH = Path(__file__).with_name("first_luna_prompt.txt")
MODEL = "gpt-5.6-luna"
EFFORT = "low"
MAX_OUTPUT_TOKENS = 4096
FIXED_TIME = datetime(2026, 11, 14, 12, 0, tzinfo=ZoneInfo("Europe/Paris"))


def response_schema() -> dict[str, Any]:
    nullable_string = {"type": ["string", "null"]}
    reference = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "mention": {"type": "string"},
            "description": {"type": "string"},
            "type_hint": nullable_string,
            "type_hint_source": nullable_string,
            "selection_context": nullable_string,
            "self_claim": nullable_string,
            "self_subject": nullable_string,
        },
        "required": ["mention", "description", "type_hint", "type_hint_source", "selection_context", "self_claim", "self_subject"],
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "intent": {"type": "string"},
            "proposition": {"type": "string"},
            "references": {"type": "array", "items": reference},
            "owner": nullable_string,
            "occurred_at": nullable_string,
        },
        "required": ["intent", "proposition", "references", "owner", "occurred_at"],
    }


def _json_hash(value: Any) -> str:
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(data).hexdigest()


def _guarded_client() -> Any:
    required = (
        "OPENAI_API_KEY",
        "ODYSSEY_SYNTHETIC_PROVIDER_GUARD",
        "ODYSSEY_SYNTHETIC_BUDGET_AUTHORIZATION",
        "ODYSSEY_SYNTHETIC_BUDGET_RECEIPTS",
    )
    if any(not os.environ.get(key) for key in required) or os.environ.get("ODYSSEY_SYNTHETIC_PROVIDER_GUARD") != "1":
        raise RuntimeError("synthetic_provider_guard_not_configured")
    from tests.recovery_provider_guard import guard

    guard.install()
    from openai import OpenAI

    return OpenAI()


def _response_text(response: Any) -> str:
    value = getattr(response, "output_text", None)
    if isinstance(value, str):
        return value
    # Small fallback for SDK-compatible fakes or SDK versions without output_text.
    output = getattr(response, "output", None) or []
    for item in output:
        for content in getattr(item, "content", []) or []:
            if getattr(content, "type", None) == "output_text":
                return content.text
    return ""


def interpret(message: str, *, client: Any, request_id: str | None = None) -> dict[str, Any]:
    prompt = PROMPT_PATH.read_text(encoding="utf-8")
    schema = response_schema()
    context = f"Fixed reference time: {FIXED_TIME.isoformat()} (Europe/Paris).\nUser message:\n{message}"
    started = time.monotonic()
    row: dict[str, Any] = {
        "request_id": request_id,
        "request": message,
        "model": MODEL,
        "reasoning_effort": EFFORT,
        "prompt_sha256": hashlib.sha256(prompt.encode()).hexdigest(),
        "schema_sha256": _json_hash(schema),
        "context_time": FIXED_TIME.isoformat(),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "outcome": "error",
        "raw_json": None,
        "usage": None,
        "response_id": None,
        "error_type": None,
        "error": None,
    }
    try:
        response = client.responses.create(
            model=MODEL,
            reasoning={"effort": EFFORT},
            store=False,
            max_output_tokens=MAX_OUTPUT_TOKENS,
            instructions=prompt,
            input=context,
            text={"format": {"type": "json_schema", "name": "semantic_interpretation", "strict": True, "schema": schema}},
        )
        raw = _response_text(response)
        row.update({
            "raw_json": raw,
            "response_id": getattr(response, "id", None),
            "usage": _plain(getattr(response, "usage", None)),
            "outcome": "provider_response",
        })
        try:
            row["parsed_json"] = json.loads(raw)
            row["outcome"] = "json_response"
        except (TypeError, ValueError):
            row["outcome"] = "invalid_json"
    except Exception as exc:  # Preserve a useful error without credential-bearing reprs.
        row["error_type"] = type(exc).__name__
        row["error"] = "provider_or_client_error"
    row["duration_seconds"] = round(time.monotonic() - started, 3)
    return row


def _plain(value: Any) -> Any:
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    if isinstance(value, (dict, list, str, int, float, bool)):
        return value
    return str(value)


def load_cases(path: Path) -> list[dict[str, str]]:
    if path.suffix.lower() == ".json":
        rows = json.loads(path.read_text(encoding="utf-8"))
    elif path.suffix.lower() == ".csv":
        with path.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.DictReader(handle))
    else:
        raise ValueError("cases_file_must_be_csv_or_json")
    if not isinstance(rows, list) or any(not isinstance(r, dict) or not isinstance(r.get("text"), str) or not r["text"] for r in rows):
        raise ValueError("cases_require_nonempty_text_field")
    return [{"case_id": str(r.get("case_id", f"case-{i + 1}")), "text": r["text"]} for i, r in enumerate(rows)]


def append_jsonl(path: Path, row: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", required=True, type=Path, help="Synthetic CSV/JSON array with case_id and text")
    parser.add_argument("--output", type=Path, default=ROOT / "docs/experiments/results/first_luna_live.jsonl")
    parser.add_argument("--max-calls", type=int, default=5)
    args = parser.parse_args(argv)
    if not 1 <= args.max_calls <= 5:
        parser.error("--max-calls must be between 1 and 5 (provider guard ceiling)")
    cases = load_cases(args.cases)
    if len(cases) > args.max_calls:
        parser.error("case count exceeds this invocation's call limit")
    client = _guarded_client()
    for case in cases:
        append_jsonl(args.output, interpret(case["text"], client=client, request_id=case["case_id"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
