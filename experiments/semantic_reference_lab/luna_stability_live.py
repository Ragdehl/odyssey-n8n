"""Repeated V4/V4-log stability experiment for frozen lab inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import diagnostic_variants, first_luna_live

ROOT = Path(__file__).resolve().parents[2]
PROMPT_PATH = Path(__file__).with_name("first_luna_prompt_v4.txt")
INPUT_PATH = ROOT / "docs/experiments/results/first-luna-original45-input-20261127.json"
INPUT_FILE_SHA256 = "9134f80322f3f7b600c559ecf4b23a6e8e0db22c1387e85de9c3555070a914c4"
CASES = ("N14", "N13", "H01", "H06")
MESSAGES = {
    "N14": "Iris es la usuaria del patinete amarillo.",
    "N13": "Corrige la ubicación del Acuerdo Lirio: está en Biblioteca Oeste, no en Taller Sur.",
    "H01": "A Leire Solís le devolvió Mauro Vidal el libro Faro de Papel.",
    "H06": "El Proyecto Trébol ya está en fase de pruebas.",
}
PROMPT_SHA256 = "09689ccc61597165eda5b5467205ac9b7a3590e470143c5667a9954171f11e7b"
MINIMAL_SCHEMA_SHA256 = "f66c5a686d0dc67dc5b262b6b1cd7da6f6b419c44127474a8b4db81505ece9aa"
V4_LOG_PROMPT_SHA256 = "d458202dfb30683bcc2f4f204aa07469b7b44cd661e5007a3b16188d0b294c61"
V4_LOG_SCHEMA_SHA256 = "7aed8c8a098e0a8e01446cd7e2b35dcc0b42dfc50bdfbefd313aa5731940dcc6"
VARIANTS = ("V4", "V4-log")
REPETITIONS = 5
TOTAL_CALLS = len(CASES) * REPETITIONS * len(VARIANTS)
FULL_CASE_COUNT = 45
FULL_TOTAL_CALLS = FULL_CASE_COUNT * len(VARIANTS)


def _hash(value: Any) -> str:
    data = value if isinstance(value, bytes) else json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()
    return hashlib.sha256(data).hexdigest()


def schedule(case_ids: tuple[str, ...] | None = None, *, repetitions: int = REPETITIONS) -> list[dict[str, Any]]:
    """Interleave each case/repetition pair, alternating which variant is first."""
    focused = case_ids is None
    case_ids = CASES if focused else case_ids
    rows = []
    for repetition in range(1, repetitions + 1):
        for case_index, case_id in enumerate(case_ids):
            first_v4 = (repetition % 2 == 1) if focused else (case_index % 2 == 0)
            pair = list(VARIANTS if first_v4 else reversed(VARIANTS))
            for variant in pair:
                rows.append({"case_id": case_id, "repetition": repetition, "variant": variant})
    return rows


def verify_frozen_inputs() -> None:
    if hashlib.sha256(INPUT_PATH.read_bytes()).hexdigest() != INPUT_FILE_SHA256:
        raise RuntimeError("frozen_case_file_fingerprint_drift")
    cases = first_luna_live.load_cases(INPUT_PATH)
    selected = {row["case_id"]: row["text"] for row in cases if row["case_id"] in CASES}
    if selected != MESSAGES:
        raise RuntimeError("stability_input_drift")
    prompt = PROMPT_PATH.read_bytes()
    if hashlib.sha256(prompt).hexdigest() != PROMPT_SHA256:
        raise RuntimeError("v4_prompt_fingerprint_drift")
    base_schema = first_luna_live.response_schema("minimal")
    if _hash(base_schema) != MINIMAL_SCHEMA_SHA256:
        raise RuntimeError("minimal_schema_fingerprint_drift")
    if first_luna_live.MODEL != "gpt-5.6-luna" or first_luna_live.MAX_OUTPUT_TOKENS != 4096:
        raise RuntimeError("frozen_model_or_token_limit_drift")
    if first_luna_live.EFFORT != "low":
        raise RuntimeError("frozen_effort_drift")
    for message in MESSAGES.values():
        v4log = diagnostic_variants.luna_payload(message)
        if v4log["model"] != "gpt-5.6-luna" or v4log["reasoning"] != {"effort": "low"}:
            raise RuntimeError("v4_log_model_or_effort_drift")
        if v4log["max_output_tokens"] != 4096:
            raise RuntimeError("v4_log_token_limit_drift")
        expected_input = (
            f"Fixed reference time: {first_luna_live.FIXED_TIME.isoformat()} (Europe/Paris).\n"
            f"User message:\n{message}"
        )
        if v4log["input"] != expected_input:
            raise RuntimeError("frozen_input_payload_drift")
        schema = v4log["text"]["format"]["schema"]
        expected_schema = diagnostic_variants.luna_schema()
        if schema != expected_schema or _hash(schema) != V4_LOG_SCHEMA_SHA256:
            raise RuntimeError("v4_log_schema_drift")
        if hashlib.sha256(v4log["instructions"].encode()).hexdigest() != V4_LOG_PROMPT_SHA256:
            raise RuntimeError("v4_log_prompt_fingerprint_drift")


def load_full_manifest() -> dict[str, str]:
    rows = first_luna_live.load_cases(INPUT_PATH)
    result = {row["case_id"]: row["text"] for row in rows}
    if len(rows) != FULL_CASE_COUNT or len(result) != FULL_CASE_COUNT:
        raise RuntimeError("full_manifest_case_count_or_id_drift")
    return result


def _payload(case_id: str, variant: str, message: str | None = None) -> dict[str, Any]:
    message = message if message is not None else MESSAGES[case_id]
    if variant == "V4":
        return {
            "model": first_luna_live.MODEL,
            "reasoning": {"effort": first_luna_live.EFFORT},
            "store": False,
            "max_output_tokens": first_luna_live.MAX_OUTPUT_TOKENS,
            "instructions": PROMPT_PATH.read_text(encoding="utf-8"),
            "input": (
                f"Fixed reference time: {first_luna_live.FIXED_TIME.isoformat()} (Europe/Paris).\n"
                f"User message:\n{message}"
            ),
            "text": {"format": {"type": "json_schema", "name": "semantic_interpretation", "strict": True,
                                 "schema": first_luna_live.response_schema("minimal")}},
        }
    return diagnostic_variants.luna_payload(message)


def _call(client: Any, spec: dict[str, Any], request_id: str, messages: dict[str, str] | None = None) -> dict[str, Any]:
    case_id, variant = spec["case_id"], spec["variant"]
    messages = messages or MESSAGES
    message = messages[case_id]
    payload = _payload(case_id, variant, message)
    start = datetime.now(timezone.utc)
    tick = time.monotonic()
    row: dict[str, Any] = {
        **spec,
        "request_id": request_id,
        "request": message,
        "model": payload["model"],
        "reasoning_effort": payload["reasoning"]["effort"],
        "max_output_tokens": payload["max_output_tokens"],
        "prompt_sha256": hashlib.sha256(payload["instructions"].encode()).hexdigest(),
        "schema_sha256": _hash(payload["text"]["format"]["schema"]),
        "input_sha256": hashlib.sha256(payload["input"].encode()).hexdigest(),
        "payload_sha256": _hash(payload),
        "started_at": start.isoformat(),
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
        if variant == "V4":
            interpreted = first_luna_live.interpret(
                message, client=client, request_id=request_id,
                prompt_path=PROMPT_PATH, effort="low", schema_version="minimal",
            )
            raw = interpreted.get("raw_json") or ""
            row.update({
                "raw_json": interpreted.get("raw_json"),
                "response_id": interpreted.get("response_id"),
                "usage": interpreted.get("usage"),
                "outcome": interpreted.get("outcome"),
                "error_type": interpreted.get("error_type"),
                "error": interpreted.get("error"),
            })
            if interpreted.get("parsed_json") is not None:
                row["semantic_output"] = json.dumps(
                    interpreted["parsed_json"], ensure_ascii=False, separators=(",", ":")
                )
        else:
            response = client.responses.create(**payload)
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
    except Exception as exc:  # no retry; preserve safe error metadata
        row["error_type"] = type(exc).__name__
        row["error"] = "provider_or_client_error"
    row["duration_seconds"] = round(time.monotonic() - tick, 3)
    row["finished_at"] = datetime.now(timezone.utc).isoformat()
    return row


def run(start: int, count: int, output: Path, *, client: Any = None, full_manifest: bool = False) -> list[dict[str, Any]]:
    messages = load_full_manifest() if full_manifest else MESSAGES
    rows_schedule = schedule(tuple(messages), repetitions=1) if full_manifest else schedule()
    total_calls = len(rows_schedule)
    if not 0 <= start < total_calls or not 1 <= count <= 5 or start + count > total_calls:
        raise ValueError("batch_must_be_within_schedule_and_at_most_five_calls")
    verify_frozen_inputs()
    if output.exists():
        raise FileExistsError("output_exists_refusing_overwrite")
    output.parent.mkdir(parents=True, exist_ok=True)
    if client is None:
        client = first_luna_live._provider_client()
        if full_manifest:
            client = client.with_options(max_retries=0)
    rows = []
    # Exclusive create makes a repeated invocation with this output impossible.
    with output.open("x", encoding="utf-8") as handle:
        prefix = "luna-full-stability-20261128" if full_manifest else "luna-stability-20261128"
        for index, spec in enumerate(rows_schedule[start:start + count], start=start):
            request_id = f"{prefix}-{index + 1:03d}-{spec['case_id']}-{spec['variant']}"
            row = _call(client, spec, request_id, messages)
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            handle.flush()
            rows.append(row)
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True, type=int, help="zero-based schedule position")
    parser.add_argument("--count", required=True, type=int, help="1 to 5 calls in this process")
    parser.add_argument("--output", required=True, type=Path, help="new, unique JSONL receipt file")
    parser.add_argument("--full-manifest", action="store_true", help="use the frozen original 45-case manifest once per variant")
    args = parser.parse_args(argv)
    run(args.start, args.count, args.output, full_manifest=args.full_manifest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
