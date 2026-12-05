"""Guarded live runner for the isolated Gaia A/B/C type-advice comparison."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import type_gaia_ablation as experiment
from .first_luna_live import _provider_client, _plain


def run_one(item: dict[str, Any], client: Any) -> dict[str, Any]:
    case, variant, payload = item["case"], item["variant"], item["payload"]
    raw_input = payload["input"] if isinstance(payload["input"], list) else json.loads(payload["input"])
    row={"stage":"gaia-type-advice-ablation","case_id":case["case_id"],"variant":variant,
         "user_message":case["user_message"],"synthetic":True,
         "unresolved_references":case["references"],
         "expected":case["expected"],
         "classifier_advice":case["classifications"] if variant=="C" else None,
         "catalog_types":json.loads(raw_input[0]["content"] if isinstance(raw_input,list) else json.dumps(raw_input)).get("ordinary_note_types") if isinstance(raw_input,list) else raw_input.get("ordinary_note_types"),
         "model":payload["model"],"reasoning_effort":payload["reasoning"]["effort"],
         "max_output_tokens":payload["max_output_tokens"],"store":payload["store"],
         "effective_prompt":payload["instructions"],
         "prompt_sha256":hashlib.sha256(payload["instructions"].encode()).hexdigest(),
         "effective_input":raw_input,
         "input_sha256":hashlib.sha256(json.dumps(raw_input,ensure_ascii=False,separators=(",", ":")).encode()).hexdigest(),
         "structured_output_schema":payload["text"]["format"]["schema"],
         "schema_sha256":hashlib.sha256(json.dumps(payload["text"]["format"]["schema"],sort_keys=True,separators=(",", ":")).encode()).hexdigest(),
         "outcome":"provider_error","raw_output":None,"response_id":None,"usage":None}
    start=time.monotonic()
    try:
        response=client.responses.create(**payload); raw=getattr(response,"output_text",None)
        row.update(raw_output=raw,response_id=getattr(response,"id",None),usage=_plain(getattr(response,"usage",None)),outcome="provider_response")
        try:
            parsed=json.loads(raw); row["validated"]=experiment.validate(parsed,case);row["outcome"]="validated"
        except (TypeError,ValueError,json.JSONDecodeError) as exc:row["parse_or_validation_error"]=type(exc).__name__
    except Exception as exc:
        row.update(error_type=type(exc).__name__,http_status=getattr(exc,"status_code",None),provider_error_code=getattr(exc,"code",None),error="synthetic_provider_budget_guard_rejected" if str(exc)=="synthetic_provider_budget_guard_rejected" else "provider_or_client_error")
    row["duration_seconds"]=round(time.monotonic()-start,3);row["recorded_at"]=datetime.now(timezone.utc).isoformat()
    return row


def main()->int:
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument("--offset",type=int,required=True);parser.add_argument("--count",type=int,required=True);parser.add_argument("--output",type=Path,required=True);args=parser.parse_args()
    matrix=experiment.frozen_matrix()
    if not 1<=args.count<=5 or args.offset<0 or args.offset+args.count>len(matrix):parser.error("batch must contain 1-5 calls")
    if args.output.exists():parser.error("output exists; overwrites/retries disabled")
    client=_provider_client().with_options(max_retries=0);args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open("x",encoding="utf-8") as f:
        for item in matrix[args.offset:args.offset+args.count]:
            row=run_one(item,client);f.write(json.dumps(row,ensure_ascii=False)+"\n");f.flush();print(row["case_id"],row["variant"],row["outcome"],row.get("response_id"),flush=True)
            if row.get("error") or row["outcome"]!="validated":return 2
    return 0


if __name__=="__main__":raise SystemExit(main())
