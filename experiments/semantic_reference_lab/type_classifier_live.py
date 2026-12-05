"""Guarded, non-writing live runner for the isolated type classifier."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import type_classifier as classifier
from .first_luna_live import ROOT, _provider_client, _plain

V5_DIR = ROOT / "docs/experiments/results/luna-v5-log-20261128/batches"
CASE_FILE = ROOT / "docs/experiments/results/first-luna-original45-input-20261127.json"
SCHEMA_FILE = ROOT / "tests/fixtures/odyssey-test-note-schema.json"
CONTROLS = ROOT / "docs/experiments/results/type-classification-20261129/controls.json"


def frozen_sources(which: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if which in {"originals", "both"}:
        originals = {row["case_id"]: row for row in json.loads(CASE_FILE.read_text(encoding="utf-8"))}
        luna = {}
        for path in sorted(V5_DIR.glob("batch-*.jsonl")):
            for line in path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if row.get("phase") == "full" and row.get("repetition") == 1 and row["case_id"] in originals:
                    luna[row["case_id"]] = row
        if set(originals) - set(luna):
            raise ValueError("incomplete frozen Luna V5 original45")
        for case_id, case in originals.items():
            row = luna[case_id]
            rows.append({"case_id": case_id, "request": case["text"],
                         "luna": json.loads(row["semantic_output"]),
                         "luna_response_id": row.get("response_id"),
                         "luna_payload_sha256": row.get("payload_sha256")})
    if which in {"controls", "both"}:
        control_data = json.loads(CONTROLS.read_text(encoding="utf-8"))
        for case in control_data["cases"]:
            rows.append({"case_id": case["id"], "request": case["message"],
                         "luna": case["luna"], "expected": case["expected"]})
    return rows


def run_one(source: dict[str, Any], schema: dict[str, Any], client: Any) -> dict[str, Any]:
    payload = classifier.build_payload(source["request"], source["luna"], schema)
    effective_input = json.loads(payload["input"])
    row = {"experiment_variant": "classifier-v2-schema-array-constraints-supported",
           "implementation_sha256": hashlib.sha256(Path(classifier.__file__).read_bytes()).hexdigest(),
           "case_id": source["case_id"], "request": source["request"],
           "luna": source["luna"], "luna_response_id": source.get("luna_response_id"),
           "luna_payload_sha256": source.get("luna_payload_sha256"),
           "expected": source.get("expected"), "effective_input": effective_input,
           "input_sha256": hashlib.sha256(payload["input"].encode()).hexdigest(),
           "model": payload["model"], "reasoning_effort": payload["reasoning"]["effort"],
           "max_output_tokens": payload["max_output_tokens"], "store": payload["store"],
           "effective_prompt": payload["instructions"],
           "prompt_sha256": hashlib.sha256(payload["instructions"].encode()).hexdigest(),
           "structured_output_schema": payload["text"]["format"]["schema"],
           "schema_sha256": hashlib.sha256(json.dumps(payload["text"]["format"]["schema"], sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
           "outcome": "provider_error", "raw_output": None, "validated": None,
           "response_id": None, "usage": None}
    start = time.monotonic()
    try:
        response = client.responses.create(**payload)
        raw = getattr(response, "output_text", None)
        row.update(raw_output=raw, response_id=getattr(response, "id", None),
                   usage=_plain(getattr(response, "usage", None)), outcome="provider_response")
        try:
            parsed = json.loads(raw)
            row["validated"] = classifier.validate(parsed, source["luna"]["references"], schema)
            row["outcome"] = "validated"
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            row["parse_or_validation_error"] = type(exc).__name__
    except Exception as exc:
        row["error_type"] = type(exc).__name__
        row["http_status"] = getattr(exc, "status_code", None)
        row["provider_error_code"] = getattr(exc, "code", None)
        row["error"] = "synthetic_provider_budget_guard_rejected" if str(exc) == "synthetic_provider_budget_guard_rejected" else "provider_or_client_error"
    row["duration_seconds"] = round(time.monotonic() - start, 3)
    row["recorded_at"] = datetime.now(timezone.utc).isoformat()
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("originals", "controls", "both"), required=True)
    parser.add_argument("--offset", type=int, required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sources = frozen_sources(args.source)
    if not 1 <= args.count <= 5 or args.offset < 0 or args.offset + args.count > len(sources):
        parser.error("batch must contain 1-5 calls within frozen source")
    if args.output.exists():
        parser.error("output exists; overwrites and retries are disabled")
    schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    client = _provider_client().with_options(max_retries=0)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        for source in sources[args.offset:args.offset + args.count]:
            result = run_one(source, schema, client)
            stream.write(json.dumps(result, ensure_ascii=False) + "\n")
            stream.flush()
            print(source["case_id"], result["outcome"], result.get("response_id"), flush=True)
            if result.get("error") == "synthetic_provider_budget_guard_rejected":
                return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
