"""Isolated V5-log Luna experiment over the frozen 45-case manifest."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import diagnostic_variants, first_luna_live, luna_v5_log

ROOT = Path(__file__).resolve().parents[2]
INPUT_PATH = ROOT / "docs/experiments/results/first-luna-original45-input-20261127.json"
INPUT_FILE_SHA256 = "9134f80322f3f7b600c559ecf4b23a6e8e0db22c1387e85de9c3555070a914c4"
FOCUSED_CASES = ("N14", "H15")
FULL_CASE_COUNT = 45
REPETITIONS = 5
TOTAL_CALLS = FULL_CASE_COUNT + len(FOCUSED_CASES) * REPETITIONS
PROMPT_TEXT = luna_v5_log.PROMPT_PATH.read_text(encoding="utf-8")
PROMPT_SHA256 = hashlib.sha256(PROMPT_TEXT.encode()).hexdigest()
EFFECTIVE_PROMPT = PROMPT_TEXT.replace(
    "Return the supplied JSON, preserving the user's meaning and the evidence needed to find referenced entities.",
    "Return the supplied JSON, preserving the user's meaning and the evidence needed to find referenced entities, with a concise evidence-based explanation at the top level. Do not provide hidden reasoning.",
    1,
)
EFFECTIVE_PROMPT_SHA256 = hashlib.sha256(EFFECTIVE_PROMPT.encode()).hexdigest()
EXPECTED_PROMPT_SHA256 = "7ee77c6606093ad43ffd9a8c3c946ada72722b7e8dd4217843bb9f0af2e58963"
EXPECTED_EFFECTIVE_PROMPT_SHA256 = "470da7f9c17e359a1de9c1097c5f758aeb3643b65e8ea691ae3f79a19e552cc0"
EXPECTED_SCHEMA_SHA256 = "6809d5ac6930c6e86ab672e339e804575fd247724ebce330c502c221a9170066"


def _hash(value: Any) -> str:
    data = value if isinstance(value, bytes) else json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(data).hexdigest()


def load_manifest() -> dict[str, str]:
    if hashlib.sha256(INPUT_PATH.read_bytes()).hexdigest() != INPUT_FILE_SHA256:
        raise RuntimeError("frozen_case_file_fingerprint_drift")
    rows = first_luna_live.load_cases(INPUT_PATH)
    result = {row["case_id"]: row["text"] for row in rows}
    if len(rows) != FULL_CASE_COUNT or len(result) != FULL_CASE_COUNT:
        raise RuntimeError("full_manifest_case_count_or_id_drift")
    if not set(FOCUSED_CASES) <= result.keys():
        raise RuntimeError("focused_case_missing_from_manifest")
    return result


def verify_frozen_inputs() -> None:
    current_prompt = luna_v5_log.PROMPT_PATH.read_bytes()
    current_effective = current_prompt.decode("utf-8").replace(
        "Return the supplied JSON, preserving the user's meaning and the evidence needed to find referenced entities.",
        "Return the supplied JSON, preserving the user's meaning and the evidence needed to find referenced entities, with a concise evidence-based explanation at the top level. Do not provide hidden reasoning.",
        1,
    ).encode("utf-8")
    if hashlib.sha256(current_prompt).hexdigest() != EXPECTED_PROMPT_SHA256:
        raise RuntimeError("v5_log_prompt_file_fingerprint_drift")
    if hashlib.sha256(current_effective).hexdigest() != EXPECTED_EFFECTIVE_PROMPT_SHA256:
        raise RuntimeError("v5_log_effective_prompt_fingerprint_drift")
    if _hash(luna_v5_log.luna_schema()) != EXPECTED_SCHEMA_SHA256:
        raise RuntimeError("v5_log_schema_fingerprint_drift")
    if first_luna_live.MODEL != "gpt-5.6-luna" or first_luna_live.EFFORT != "low":
        raise RuntimeError("frozen_model_or_effort_drift")
    if first_luna_live.MAX_OUTPUT_TOKENS != 4096:
        raise RuntimeError("frozen_token_limit_drift")
    load_manifest()


def schedule() -> list[dict[str, Any]]:
    messages = load_manifest()
    return (
        [{"case_id": case_id, "phase": "full", "repetition": 1}
         for case_id in messages]
        + [{"case_id": case_id, "phase": "focused", "repetition": repetition}
           for repetition in range(1, REPETITIONS + 1)
           for case_id in FOCUSED_CASES]
    )


def payload(message: str) -> dict[str, Any]:
    base = luna_v5_log.luna_payload(message)
    base["instructions"] = EFFECTIVE_PROMPT
    return base


def _call(client: Any, spec: dict[str, Any], request_id: str, message: str) -> dict[str, Any]:
    request_payload = payload(message)
    tick = time.monotonic()
    row: dict[str, Any] = {
        **spec,
        "request_id": request_id,
        "request": message,
        "model": request_payload["model"],
        "reasoning_effort": request_payload["reasoning"]["effort"],
        "max_output_tokens": request_payload["max_output_tokens"],
        "prompt_file_sha256": PROMPT_SHA256,
        "prompt_sha256": hashlib.sha256(request_payload["instructions"].encode()).hexdigest(),
        "schema_sha256": _hash(request_payload["text"]["format"]["schema"]),
        "input_sha256": hashlib.sha256(request_payload["input"].encode()).hexdigest(),
        "payload_sha256": _hash(request_payload),
        "started_at": datetime.now(timezone.utc).isoformat(),
        "outcome": "error",
        "raw_json": None,
        "semantic_output": None,
        "explanation": None,
        "usage": None,
        "response_id": None,
        "error_type": None,
        "error": None,
    }
    try:
        response = client.responses.create(**request_payload)
        raw = first_luna_live._response_text(response)
        row.update({
            "raw_json": raw,
            "response_id": getattr(response, "id", None),
            "usage": first_luna_live._plain(getattr(response, "usage", None)),
            "outcome": "provider_response",
        })
        try:
            semantic, explanation = diagnostic_variants.strip_luna_explanation(raw)
            row.update({"semantic_output": semantic, "explanation": explanation, "outcome": "json_response"})
        except (TypeError, ValueError, json.JSONDecodeError):
            row["outcome"] = "invalid_json_or_explanation"
    except Exception as exc:  # No retries; preserve safe error metadata.
        row["error_type"] = type(exc).__name__
        row["error"] = "provider_or_client_error"
    row["duration_seconds"] = round(time.monotonic() - tick, 3)
    row["finished_at"] = datetime.now(timezone.utc).isoformat()
    return row


def run(start: int, count: int, output: Path, *, client: Any = None) -> list[dict[str, Any]]:
    verify_frozen_inputs()
    rows_schedule = schedule()
    if not 0 <= start < len(rows_schedule) or not 1 <= count <= 5 or start + count > len(rows_schedule):
        raise ValueError("batch_must_be_within_schedule_and_at_most_five_calls")
    messages = load_manifest()
    if output.exists():
        raise FileExistsError("output_exists_refusing_overwrite")
    output.parent.mkdir(parents=True, exist_ok=True)
    if client is None:
        client = first_luna_live._provider_client().with_options(max_retries=0)
    rows = []
    with output.open("x", encoding="utf-8") as handle:
        for index, spec in enumerate(rows_schedule[start:start + count], start=start):
            request_id = f"luna-v5-log-20261128-{index + 1:03d}-{spec['case_id']}-{spec['phase']}-r{spec['repetition']}"
            row = _call(client, spec, request_id, messages[spec["case_id"]])
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            handle.flush()
            rows.append(row)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, type=int, help="zero-based schedule position")
    parser.add_argument("--count", required=True, type=int, help="1 to 5 calls in this process")
    parser.add_argument("--output", required=True, type=Path, help="new, unique JSONL receipt file")
    args = parser.parse_args(argv)
    run(args.start, args.count, args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
