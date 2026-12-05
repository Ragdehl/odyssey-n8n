"""Guarded, non-executing IA2 comparison of frozen synthetic IA1 receipts."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from . import ia2
from .first_luna_live import FIXED_TIME, ROOT, _provider_client, _json_hash, append_jsonl

SOURCE = ROOT / "docs/experiments/results/luna-v4-low-original45-live-20261127.jsonl"
SOURCE_SHA = "222e42f329cf92a93390b9fe37631123ec9b94e8565b18c630846136642dbd63"
SCHEMA_PATH = ROOT / "tests/fixtures/odyssey-test-note-schema.json"
CONTEXT = {"date": FIXED_TIME.date().isoformat(), "time": FIXED_TIME.strftime("%H:%M"), "timezone": "Europe/Paris"}


def load_frozen_rows() -> list[dict[str, Any]]:
    raw = SOURCE.read_bytes()
    if hashlib.sha256(raw).hexdigest() != SOURCE_SHA:
        raise ValueError("frozen_ia1_source_changed")
    rows = [json.loads(line) for line in raw.splitlines()]
    if len(rows) != 45 or len({row["request_id"] for row in rows}) != 45:
        raise ValueError("frozen_ia1_source_invalid")
    return rows


def run_one(source: dict[str, Any], schema: dict[str, Any], *, client: Any) -> dict[str, Any]:
    original, interpretation = source["request"], source["parsed_json"]
    payload = ia2.build_ia2_request(original, interpretation, schema, CONTEXT)
    row = {
        "request_id": source["request_id"], "request": original,
        "ia1": interpretation, "ia1_response_id": source.get("response_id"),
        "ia1_source_sha256": SOURCE_SHA,
        "model": payload["model"], "reasoning_effort": payload["reasoning"]["effort"],
        "prompt_sha256": hashlib.sha256(payload["instructions"].encode()).hexdigest(),
        "schema_sha256": _json_hash(payload["text"]["format"]["schema"]),
        "note_schema_sha256": _json_hash(schema), "input_sha256": _json_hash(json.loads(payload["input"])),
        "context": CONTEXT, "max_output_tokens": payload["max_output_tokens"],
        "outcome": "provider_error", "raw_json": None, "parsed_json": None,
        "compiled": None, "compiled_kind": None, "response_id": None,
        "usage": None, "error_type": None, "http_status": None,
    }
    started = time.monotonic()
    try:
        receipt = ia2.interpret_ia2_with_receipt(original, interpretation, schema, CONTEXT, client=client)
        compiled = receipt.compiled
        row.update(raw_json=receipt.raw_json, parsed_json=receipt.parsed_json,
                   compiled=asdict(compiled) if is_dataclass(compiled) else None,
                   compiled_kind=type(compiled).__name__ if compiled is not None else None,
                   response_id=receipt.response_id, usage=receipt.usage,
                   error_type=receipt.error_type,
                   outcome="compiled" if compiled is not None else "invalid_or_uncompiled")
    except Exception as exc:
        row["error_type"] = type(exc).__name__
        row["http_status"] = getattr(exc, "status_code", None)
        if isinstance(exc, RuntimeError) and str(exc) == "synthetic_provider_budget_guard_rejected":
            row["outcome"] = "guard_rejected"
    row["duration_seconds"] = round(time.monotonic() - started, 3)
    return row


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offset", required=True, type=int)
    parser.add_argument("--count", required=True, type=int)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    rows = load_frozen_rows()
    if not 1 <= args.count <= 5 or not 0 <= args.offset < len(rows) or args.offset + args.count > len(rows):
        parser.error("invalid batch; guard permits at most five calls")
    selected = rows[args.offset:args.offset + args.count]
    previous = [json.loads(line) for line in args.output.read_text().splitlines()] if args.output.exists() else []
    if [r["request_id"] for r in previous] != [r["request_id"] for r in rows[:args.offset]]:
        parser.error("output prefix does not match frozen batch; no automatic retry")
    schema = json.loads(SCHEMA_PATH.read_text())
    client = _provider_client().with_options(max_retries=0)
    for source in selected:
        row = run_one(source, schema, client=client)
        append_jsonl(args.output, row)
        print(row["request_id"], row["outcome"], row["compiled_kind"], row["error_type"], row["duration_seconds"], flush=True)
        if row["outcome"] == "guard_rejected" or row["http_status"] in (400, 401, 403, 429):
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
