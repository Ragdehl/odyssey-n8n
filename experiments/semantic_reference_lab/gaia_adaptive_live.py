"""Guarded live runner for the isolated Gaia adaptive-catalog experiment."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import gaia_adaptive as experiment
from .first_luna_live import _provider_client, _plain

ROOT = Path(__file__).resolve().parents[2]
OUTDIR = ROOT / "docs/experiments/results/gaia-adaptive-20261129"
INTERNAL_FIELDS = {"adaptive_variant", "prompt_stage", "unresolved_indices", "effective_prompt_sha256", "effective_input_sha256"}


def _scope(row: dict[str, Any]) -> dict[str, Any]:
    violations = []
    refs = {item["reference_index"]: item for item in row["effective_input"]["references"]}
    for decision in row.get("validated", []) or []:
        index = decision["reference_index"]
        ref = refs[index]
        allowed = ref.get("available_note_types")
        if decision["decision"] == "create" and allowed is not None:
            ids = {x["id"] if isinstance(x, dict) else x for x in allowed}
            if decision["note_type"] not in ids:
                violations.append({"reference_index": index, "note_type": decision["note_type"], "available_note_type_ids": sorted(ids)})
    return {"status": "OUTSIDE_SCOPE" if violations else "WITHIN_SCOPE", "violations": violations}


def run_one(item: dict[str, Any], client: Any) -> dict[str, Any]:
    case, variant, payload = item["case"], item["variant"], item["payload"]
    input_data = json.loads(payload["input"])
    schema = payload["text"]["format"]["schema"]
    row: dict[str, Any] = {
        "experiment": "gaia-adaptive-20261129", "scenario_id": case["scenario_id"],
        "case_id": case["case_id"], "variant": variant, "scenario_kind": case["scenario_kind"],
        "counterfactual": case["counterfactual"], "request": case["request"],
        "expected": case.get("expected"), "historical_gaia_v2_log": case.get("historical_gaia_v2_log"),
        "model": payload["model"], "reasoning_effort": payload["reasoning"]["effort"],
        "max_output_tokens": payload["max_output_tokens"], "store": payload["store"],
        "effective_prompt": payload["instructions"],
        "effective_prompt_sha256": hashlib.sha256(payload["instructions"].encode()).hexdigest(),
        "effective_prompt_bytes": len(payload["instructions"].encode()),
        "effective_input": input_data,
        "effective_input_sha256": hashlib.sha256(payload["input"].encode()).hexdigest(),
        "effective_input_bytes": len(payload["input"].encode()),
        "structured_output_schema": schema,
        "schema_sha256": hashlib.sha256(json.dumps(schema, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        "schema_bytes": len(json.dumps(schema, ensure_ascii=False, separators=(",", ":")).encode()),
        "unresolved_indices": payload["unresolved_indices"],
        "outcome": "provider_error", "raw_output": None, "parsed_output": None,
        "validated": None, "scope_assessment": None, "response_id": None, "usage": None,
    }
    api_payload = {key: value for key, value in payload.items() if key not in INTERNAL_FIELDS}
    start = time.monotonic()
    try:
        response = client.responses.create(**api_payload)
        raw = getattr(response, "output_text", None)
        row.update(raw_output=raw, response_id=getattr(response, "id", None),
                   usage=_plain(getattr(response, "usage", None)), outcome="provider_response")
        try:
            parsed = json.loads(raw)
            row["parsed_output"] = parsed
            row["validated"] = experiment.validate(parsed, case)
            row["outcome"] = "validated"
            row["scope_assessment"] = _scope(row)
        except (TypeError, ValueError, json.JSONDecodeError) as exc:
            row["contract_rejection"] = type(exc).__name__
            try:
                row["contract_rejection_detail"] = str(exc)
            except Exception:
                row["contract_rejection_detail"] = None
            row["outcome"] = "contract_rejected"
    except Exception as exc:
        row.update(error_type=type(exc).__name__, http_status=getattr(exc, "status_code", None),
                   provider_error_code=getattr(exc, "code", None),
                   error="synthetic_provider_budget_guard_rejected" if str(exc) == "synthetic_provider_budget_guard_rejected" else "provider_or_client_error")
    row["duration_seconds"] = round(time.monotonic() - start, 3)
    row["recorded_at"] = datetime.now(timezone.utc).isoformat()
    return row


def matrix(stage: str) -> list[dict[str, Any]]:
    if stage == "ABC":
        return experiment.frozen_matrix(("A", "B", "C"))
    if stage == "D":
        return experiment.frozen_matrix(("D",))
    if stage == "E":
        return experiment.frozen_matrix(("E",))
    if stage == "REPEAT":
        full = {x["scenario_id"]: x for x in experiment.cases()}
        return [{"case": full[case_id], "variant": "C", "payload": experiment.payload(full[case_id], "C"), "repeat": True}
                for case_id in ("N02", "N08-CF-MULTI-TYPE")]
    raise ValueError(stage)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("ABC", "D", "E", "REPEAT"), required=True)
    parser.add_argument("--offset", type=int, required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    items = matrix(args.stage)
    if not 1 <= args.count <= 5 or args.offset < 0 or args.offset + args.count > len(items):
        parser.error("batch must contain 1-5 calls within the frozen matrix")
    if args.output.exists():
        parser.error("output already exists; retries and overwrites are disabled")
    client = _provider_client().with_options(max_retries=0)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as stream:
        for item in items[args.offset:args.offset + args.count]:
            row = run_one(item, client)
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")
            stream.flush()
            print(row["scenario_id"], row["variant"], row["outcome"], row.get("response_id"), flush=True)
            if row.get("error") == "synthetic_provider_budget_guard_rejected":
                return 2
            if args.stage != "E" and row.get("http_status") in (400, 401, 403, 429):
                return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
