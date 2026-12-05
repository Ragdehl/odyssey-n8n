"""Guarded, non-writing replay of Gaia decisions over frozen C unresolved refs."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import gaia
from .first_luna_live import ROOT, _provider_client, _json_hash, append_jsonl

C_DIR = ROOT / "docs/experiments/results/live-resolution-c-backlinks-20261127"
V4_PATH = ROOT / "docs/experiments/results/luna-v4-low-original45-live-20261127.jsonl"
CASES_PATH = ROOT / "docs/experiments/results/first-luna-original45-input-20261127.json"
SCHEMA_PATH = ROOT / "tests/fixtures/odyssey-test-note-schema.json"
C_RECEIPTS_MANIFEST_SHA = "680772b988e151d5c5b0e95ae91565b6517c0df57ebbb55b9bba00d35aac45f2"
SCHEMA_SHA = "2476dcd6eca373d01f282040d950f6f5f0190faa8fef1b562216448a86669920"


def load_frozen_schema() -> dict[str, Any]:
    raw = SCHEMA_PATH.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SCHEMA_SHA:
        raise ValueError("frozen_test_note_schema_sha_mismatch")
    return json.loads(raw)
V4_SHA = "222e42f329cf92a93390b9fe37631123ec9b94e8565b18c630846136642dbd63"
CASES_SHA = "9134f80322f3f7b600c559ecf4b23a6e8e0db22c1387e85de9c3555070a914c4"


def frozen_cases() -> list[dict[str, Any]]:
    if hashlib.sha256(V4_PATH.read_bytes()).hexdigest() != V4_SHA:
        raise ValueError("frozen_v4_sha_mismatch")
    if hashlib.sha256(CASES_PATH.read_bytes()).hexdigest() != CASES_SHA:
        raise ValueError("frozen_cases_sha_mismatch")
    v4_ids = set()
    for line in V4_PATH.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row.get("outcome") == "json_response":
            v4_ids.add(row["request_id"])
    receipt_files = sorted(C_DIR.glob("*.jsonl"))
    manifest = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in receipt_files}
    manifest_sha = hashlib.sha256(json.dumps(
        manifest, ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode()).hexdigest()
    if manifest_sha != C_RECEIPTS_MANIFEST_SHA:
        raise ValueError("frozen_c_receipt_manifest_sha_mismatch")
    receipts = {}
    for path in receipt_files:
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("status") != "COMPLETED" or row.get("case_id") in receipts:
                raise ValueError("frozen_c_resolution_incomplete_or_duplicate")
            if row.get("frozen_sha256", {}).get("v4") != V4_SHA:
                raise ValueError("frozen_c_v4_mismatch")
            receipts[row["case_id"]] = row
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    if len(cases) != 45 or len(receipts) != 45:
        raise ValueError("expected_45_frozen_cases_and_c_receipts")
    result = []
    for case in cases:
        case_id = case["case_id"]
        if case_id not in v4_ids:
            raise ValueError(f"frozen_v4_case_missing:{case_id}")
        receipt = receipts[case_id]
        interpretation = receipt["v4_input"]
        refs = receipt["references"]
        if len(refs) != len(interpretation["references"]):
            raise ValueError(f"reference_mapping_mismatch:{case_id}")
        for original_ref, resolved_ref in zip(interpretation["references"], refs, strict=True):
            frozen_ref = resolved_ref.get("input_v4_reference")
            if not isinstance(frozen_ref, dict) or any(
                original_ref.get(key) != frozen_ref.get(key) for key in ("mention", "description")
            ):
                raise ValueError(f"reference_content_mismatch:{case_id}")
        result.append({"case_id": case_id, "request": case["text"],
                       "luna": interpretation, "references": refs,
                       "eligible": gaia.should_invoke(interpretation["intent"], refs)})
    return result


def run_one(
    source: dict[str, Any], schema: dict[str, Any], *, client: Any, variant: str = "v1",
) -> dict[str, Any]:
    payload = gaia.build_request(source["luna"], source["references"], schema, variant=variant)
    input_value = json.loads(payload["input"])
    row = {
        "case_id": source["case_id"], "request": source["request"],
        "source": "frozen C + original45 Luna receipts",
        "input_mapping": input_value,
        "model": payload["model"], "reasoning_effort": payload["reasoning"]["effort"],
        "max_output_tokens": payload["max_output_tokens"], "store": payload["store"],
        "effective_prompt": payload["instructions"],
        "prompt_sha256": hashlib.sha256(payload["instructions"].encode()).hexdigest(),
        "structured_output_schema": payload["text"]["format"]["schema"],
        "schema_sha256": _json_hash(payload["text"]["format"]["schema"]),
        "note_schema_sha256": _json_hash(schema), "input_sha256": _json_hash(input_value),
        "outcome": "provider_error", "raw_json": None, "parsed_json": None,
        "validated_decisions": None, "response_id": None, "usage": None,
        "error_type": None, "http_status": None,
    }
    if variant != "v1":
        row["variant"] = variant
    started = time.monotonic()
    try:
        receipt = gaia.interpret_with_receipt(source["luna"], source["references"], schema,
                                               client=client, variant=variant)
        row.update(raw_json=receipt.raw_json, parsed_json=receipt.parsed_json,
                   validated_decisions=receipt.decisions, response_id=receipt.response_id,
                   usage=receipt.usage, error_type=receipt.error_type,
                   outcome="validated" if receipt.decisions is not None else "invalid_output")
    except Exception as exc:
        row["error_type"] = type(exc).__name__
        row["http_status"] = getattr(exc, "status_code", None)
        if isinstance(exc, RuntimeError) and str(exc) == "synthetic_provider_budget_guard_rejected":
            row["outcome"] = "guard_rejected"
    row["duration_seconds"] = round(time.monotonic() - started, 3)
    row["recorded_at"] = datetime.now(timezone.utc).isoformat()
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offset", required=True, type=int)
    parser.add_argument("--count", required=True, type=int)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--variant", choices=gaia.VARIANTS, default="v1")
    args = parser.parse_args()
    cases = frozen_cases()
    eligible = [case for case in cases if case["eligible"]]
    if len(eligible) != 10 or len(cases) - len(eligible) != 35:
        raise ValueError("frozen_dispatch_gate_expected_10_eligible_35_skipped")
    if not 1 <= args.count <= 5 or args.offset < 0 or args.offset + args.count > len(eligible):
        parser.error("invalid batch; maximum five calls per process")
    if args.output.exists():
        parser.error("output already exists; no retries or overwrites")
    schema = load_frozen_schema()
    client = _provider_client().with_options(max_retries=0)
    with args.output.open("x", encoding="utf-8") as output:
        for case in eligible[args.offset:args.offset + args.count]:
            row = run_one(case, schema, client=client, variant=args.variant)
            append_jsonl(args.output, row)
            print(case["case_id"], row["outcome"], row["error_type"], row["duration_seconds"], flush=True)
            if row["outcome"] == "guard_rejected" or row["http_status"] in (400, 401, 403, 429):
                return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
