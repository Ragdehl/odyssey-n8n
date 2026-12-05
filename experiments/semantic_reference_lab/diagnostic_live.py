"""Guarded, non-writing live runner for isolated V4-log and C-log variants."""
from __future__ import annotations

import argparse
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import contextual_ablation, diagnostic_variants as variants, first_luna_live, gaia_live

ROOT = first_luna_live.ROOT
LUNA_CASES = ROOT / "docs/experiments/results/first-luna-original45-input-20261127.json"
LUNA_V4_RECEIPTS = ROOT / "docs/experiments/results/luna-v4-low-original45-live-20261127.jsonl"
LUNA_OUTPUT = ROOT / "docs/experiments/results/luna-v4-log-20261128"
ATLAS_OUTPUT = ROOT / "docs/experiments/results/atlas-c-log-20261128"
ATLAS_SOURCE = ROOT / "docs/experiments/results/live-resolution-c-backlinks-20261127"
LUNA_CASES_SHA = "9134f80322f3f7b600c559ecf4b23a6e8e0db22c1387e85de9c3555070a914c4"
LUNA_V4_RECEIPTS_SHA = "222e42f329cf92a93390b9fe37631123ec9b94e8565b18c630846136642dbd63"
LUNA_V4_PROMPT_SHA = "09689ccc61597165eda5b5467205ac9b7a3590e470143c5667a9954171f11e7b"
LUNA_MINIMAL_SCHEMA_SHA = "f66c5a686d0dc67dc5b262b6b1cd7da6f6b419c44127474a8b4db81505ece9aa"


def _frozen_luna_cases() -> list[dict[str, str]]:
    prompt_path = Path(__file__).with_name("first_luna_prompt_v4.txt")
    if variants._hash(prompt_path.read_bytes()) != LUNA_V4_PROMPT_SHA:
        raise ValueError("frozen_v4_prompt_hash_mismatch")
    if variants._hash(first_luna_live.response_schema("minimal")) != LUNA_MINIMAL_SCHEMA_SHA:
        raise ValueError("frozen_v4_minimal_schema_hash_mismatch")
    if variants._hash(LUNA_V4_RECEIPTS.read_bytes()) != LUNA_V4_RECEIPTS_SHA:
        raise ValueError("frozen_v4_receipts_hash_mismatch")
    if variants._hash(LUNA_CASES.read_bytes()) != LUNA_CASES_SHA:
        raise ValueError("frozen_original45_cases_hash_mismatch")
    cases = first_luna_live.load_cases(LUNA_CASES)
    if len(cases) != 45 or len({row["case_id"] for row in cases}) != 45:
        raise ValueError("frozen_original45_case_set_mismatch")
    return cases


def _client() -> Any:
    return first_luna_live._provider_client()


def _provider_or_guard_block(error: Exception) -> bool:
    return str(error) == "synthetic_provider_budget_guard_rejected" or type(error).__module__.startswith("openai")


def run_luna(offset: int, count: int, output_dir: Path = LUNA_OUTPUT, *, client: Any = None) -> None:
    cases = _frozen_luna_cases()
    if len(cases) != 45 or not 1 <= count <= 5 or offset < 0 or offset + count > 45:
        raise ValueError("V4-log requires a frozen 45-case slice of at most five")
    output_dir.mkdir(parents=True, exist_ok=True)
    existing_case_ids = set()
    for receipt_path in output_dir.glob("*.jsonl"):
        for line in receipt_path.read_text(encoding="utf-8").splitlines():
            case_id = json.loads(line).get("case_id")
            if case_id in existing_case_ids:
                raise ValueError("duplicate_case_in_existing_luna_receipts")
            if case_id is not None:
                existing_case_ids.add(case_id)
    if existing_case_ids.intersection(row["case_id"] for row in cases[offset:offset + count]):
        raise FileExistsError("Luna case already has a receipt; retries are disabled")
    if client is None:
        client = _client()
    path = output_dir / f"batch-{offset:02d}-{offset + count:02d}.jsonl"
    with path.open("x", encoding="utf-8") as stream:
        for case in cases[offset:offset + count]:
            payload = variants.luna_payload(case["text"])
            started = time.monotonic()
            record = {
                "case_id": case["case_id"], "request": case["text"], "variant": "V4-log",
                "model": payload["model"], "reasoning_effort": payload["reasoning"]["effort"],
                "max_output_tokens": payload["max_output_tokens"], "effective_prompt": payload["instructions"],
                "frozen_v4_prompt_sha256": "09689ccc61597165eda5b5467205ac9b7a3590e470143c5667a9954171f11e7b",
                "prompt_sha256": variants._hash(payload["instructions"].encode()),
                "effective_schema": payload["text"]["format"]["schema"],
                "schema_sha256": variants._hash(payload["text"]["format"]["schema"]),
                "effective_input": payload["input"], "input_sha256": variants._hash(payload["input"].encode()),
                "status": "ERROR", "raw_output": None, "semantic_output": None,
                "explanation": None, "usage": None, "response_id": None,
            }
            try:
                response = client.responses.create(**payload)
                raw = first_luna_live._response_text(response)
                record["raw_output"] = raw
                functional, explanation = variants.strip_luna_explanation(raw)
                record.update(status="COMPLETED", raw_output=raw, semantic_output=functional,
                              explanation=explanation,
                              usage=first_luna_live._plain(getattr(response, "usage", None)),
                              response_id=getattr(response, "id", None))
            except Exception as exc:
                record.update(error_type=type(exc).__name__, error=(
                    "synthetic_provider_budget_guard_rejected"
                    if str(exc) == "synthetic_provider_budget_guard_rejected" else "provider_or_output_error"
                ))
                record["stop_batch"] = _provider_or_guard_block(exc)
            record["duration_seconds"] = round(time.monotonic() - started, 3)
            record["recorded_at"] = datetime.now(timezone.utc).isoformat()
            stream.write(json.dumps(record, ensure_ascii=False) + "\n")
            stream.flush()
            if record.get("stop_batch"):
                break


def run_atlas(offset: int, count: int, output_dir: Path = ATLAS_OUTPUT, *, client: Any = None) -> None:
    # Reuse Gaia's approved frozen-source verifier, including the C+backlinks receipt manifest.
    gaia_live.frozen_cases()
    calls, source_hashes = contextual_ablation.frozen_calls(ATLAS_SOURCE)
    if len(calls) != 46 or not 1 <= count <= 5 or offset < 0 or offset + count > 46:
        raise ValueError("C-log requires a frozen 46-call slice of at most five")
    output_dir.mkdir(parents=True, exist_ok=True)
    planned_paths = [
        output_dir / f"call-{index:03d}-{calls[index]['case_id']}-r{calls[index]['reference_index']}.json"
        for index in range(offset, offset + count)
    ]
    if any(path.exists() for path in planned_paths):
        raise FileExistsError("Atlas call already has a receipt; retries are disabled")
    if client is None:
        client = _client()
    for index, call in enumerate(calls[offset:offset + count], start=offset):
        path = output_dir / f"call-{index:03d}-{call['case_id']}-r{call['reference_index']}.json"
        payload_request, payload = variants.atlas_payload(call)
        _, frozen_c_payload = contextual_ablation.effective_payload(call, "C")
        record = {
            "variant": "C-log", "call_index": index, "case_id": call["case_id"],
            "reference_index": call["reference_index"], "mention": call["mention"],
            "baseline_decision": call["baseline_decision"],
            "effective_system": payload["input"][0]["content"],
            "effective_input": payload["input"][-1]["content"],
            "frozen_c_system_sha256": variants._hash(frozen_c_payload["input"][0]["content"].encode()),
            "frozen_c_input_sha256": variants._hash(frozen_c_payload["input"][-1]["content"].encode()),
            "system_sha256": variants._hash(payload["input"][0]["content"].encode()),
            "input_sha256": variants._hash(payload["input"][-1]["content"].encode()),
            "effective_schema": payload["text"]["format"]["schema"],
            "schema_sha256": variants._hash(payload["text"]["format"]["schema"]),
            "candidate_ids_in_order": [c.id for c in payload_request.candidates],
            "candidate_evidence_in_order": [c.evidence for c in payload_request.candidates],
            "model": payload["model"], "reasoning_effort": payload["reasoning"]["effort"],
            "max_output_tokens": payload["max_output_tokens"], "source_hashes": source_hashes,
            "status": "ERROR", "raw_output": None, "semantic_output": None,
            "explanation": None, "usage": None, "response_id": None,
        }
        started = time.monotonic()
        try:
            response = client.responses.create(**payload)
            raw_text = contextual_ablation.contextual._response_output_text(response.model_dump(mode="json"))
            record["raw_output"] = raw_text
            raw = json.loads(raw_text)
            decision, explanation, validated = variants.strip_atlas_explanation(
                raw, frozenset(c.id for c in payload_request.candidates)
            )
            record.update(status="COMPLETED", raw_output=raw_text, semantic_output=decision,
                          validated_decision={"outcome": validated.outcome, "id": validated.id,
                                              "ambiguous_ids": list(validated.ambiguous_ids)},
                          explanation=explanation,
                          usage=contextual_ablation.contextual._usage_metadata(response.model_dump(mode="json")),
                          response_id=getattr(response, "id", None))
        except Exception as exc:
            record.update(error_type=type(exc).__name__, error=(
                "synthetic_provider_budget_guard_rejected"
                if str(exc) == "synthetic_provider_budget_guard_rejected" else "provider_or_output_error"
            ))
            record["stop_batch"] = _provider_or_guard_block(exc)
        record["duration_seconds"] = round(time.monotonic() - started, 3)
        record["recorded_at"] = datetime.now(timezone.utc).isoformat()
        with path.open("x", encoding="utf-8") as stream:
            json.dump(record, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        print(json.dumps({"call_index": index, "case_id": call["case_id"], "status": record["status"]}), flush=True)
        if record.get("stop_batch"):
            break


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", required=True, choices=("luna", "atlas"))
    parser.add_argument("--offset", required=True, type=int)
    parser.add_argument("--count", required=True, type=int)
    args = parser.parse_args()
    (run_luna if args.stage == "luna" else run_atlas)(args.offset, args.count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
