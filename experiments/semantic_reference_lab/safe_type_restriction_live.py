"""Guarded live runner for the isolated safe type restriction experiment."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import safe_type_restriction as classifier
from .first_luna_live import ROOT, _provider_client, _plain

MATRIX = ROOT / "docs/experiments/results/safe-type-restriction-20261129/expectation-matrix.json"
SCHEMA_FILE = ROOT / "tests/fixtures/odyssey-test-note-schema.json"
V2_DIR = ROOT / "docs/experiments/results/type-classification-20261129/classifier-v2"


def frozen_sources(source: str, *, repeat: bool = False) -> list[dict[str, Any]]:
    matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
    rows = matrix["cases"]
    if source == "originals":
        rows = [x for x in rows if x["source"] == "frozen_original45_luna_v5"]
    elif source == "controls":
        rows = [x for x in rows if x["source"] != "frozen_original45_luna_v5"]
    elif source == "new_controls":
        rows = [x for x in rows if x["source"] == "new_contrastive_control_interpretation_frozen_for_this_experiment"]
    elif source != "all":
        raise ValueError("unknown source")
    if repeat:
        rows = [x for x in rows if x["source"] != "frozen_original45_luna_v5"]
    return [{"case_id": x["case_id"], "source": x["source"], "request": x["message"],
             "luna": x["luna"], "luna_response_id": x.get("luna_response_id"),
             "luna_payload_sha256": x.get("luna_payload_sha256"),
             "expected": x["references"]} for x in rows]


def previous_v2(case_id: str) -> list[dict[str, Any]] | None:
    for path in sorted(V2_DIR.glob("batch-*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("case_id") == case_id and row.get("validated"):
                return row["validated"]
    return None


def run_one(source: dict[str, Any], schema: dict[str, Any], client: Any, repetition: int) -> dict[str, Any]:
    payload = classifier.build_payload(source["request"], source["luna"], schema)
    effective_input = json.loads(payload["input"])
    row = {"experiment_variant": "safe-type-restriction-v1",
           "implementation_sha256": hashlib.sha256(Path(classifier.__file__).read_bytes()).hexdigest(),
           "case_id": source["case_id"], "source": source["source"], "repetition": repetition,
           "request": source["request"], "luna": source["luna"],
           "luna_response_id": source.get("luna_response_id"),
           "luna_payload_sha256": source.get("luna_payload_sha256"),
           "expected_safe_restriction": source["expected"],
           "previous_v2_classification": previous_v2(source["case_id"]),
           "effective_input": effective_input,
           "input_sha256": hashlib.sha256(payload["input"].encode()).hexdigest(),
           "model": payload["model"], "reasoning_effort": payload["reasoning"]["effort"],
           "max_output_tokens": payload["max_output_tokens"], "store": payload["store"],
           "effective_prompt": payload["instructions"],
           "prompt_sha256": hashlib.sha256(payload["instructions"].encode()).hexdigest(),
           "structured_output_schema": payload["text"]["format"]["schema"],
           "schema_sha256": hashlib.sha256(json.dumps(payload["text"]["format"]["schema"], sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
           "outcome": "provider_error", "raw_output": None, "validated": None,
           "response_id": None, "usage": None}
    started = time.monotonic()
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
    row["duration_seconds"] = round(time.monotonic() - started, 3)
    row["recorded_at"] = datetime.now(timezone.utc).isoformat()
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("originals", "controls", "new_controls", "all"), required=True)
    parser.add_argument("--repeat-controls", action="store_true")
    parser.add_argument("--offset", type=int, required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sources = frozen_sources(args.source, repeat=args.repeat_controls)
    if not 1 <= args.count <= 5 or args.offset < 0 or args.offset + args.count > len(sources):
        parser.error("batch must contain 1-5 calls within frozen source")
    if args.output.exists():
        parser.error("output exists; overwrites and retries are disabled")
    schema = json.loads(SCHEMA_FILE.read_text(encoding="utf-8"))
    client = _provider_client().with_options(max_retries=0)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    repetition = 2 if args.repeat_controls else 1
    with args.output.open("x", encoding="utf-8") as stream:
        for source in sources[args.offset:args.offset + args.count]:
            result = run_one(source, schema, client, repetition)
            stream.write(json.dumps(result, ensure_ascii=False) + "\n")
            stream.flush()
            print(source["case_id"], result["outcome"], result.get("response_id"), flush=True)
            if result.get("error") == "synthetic_provider_budget_guard_rejected":
                return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
