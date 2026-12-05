"""Isolated explanation-restoration repeat for the existing temporal consumer matrix."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from pathlib import Path
from typing import Any

from experiments.semantic_reference_lab.first_luna_live import _guarded_client, _json_hash
from experiments.semantic_reference_lab.nova_v2 import _should_stop

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs/experiments/results/temporal-consumers-20261129"
OUT = SOURCE / "explanation-restored-20261130"
NOVA_PROMPT = OUT / "nova-facts-explanation.txt"
VESTA_PROMPT = OUT / "vesta-properties-explanation.txt"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _explanation_schema(schema: dict[str, Any], field: str) -> dict[str, Any]:
    result = json.loads(json.dumps(schema))
    result["properties"][field] = {"type": "string"}
    if field not in result["required"]:
        result["required"].append(field)
    return result


def nova_requests() -> dict[str, dict[str, Any]]:
    source = json.loads((SOURCE / "payloads-optin-por-caso.json").read_text(encoding="utf-8"))
    prompt = NOVA_PROMPT.read_text(encoding="utf-8")
    result = {}
    for item in source["nova_facts"]:
        payload = json.loads(json.dumps(item["request_payload"]))
        payload["instructions"] = prompt
        payload["text"]["format"]["schema"] = _explanation_schema(
            payload["text"]["format"]["schema"], "explanation")
        result[item["case_id"]] = payload
    return result


def vesta_requests(facts_path: Path) -> dict[str, dict[str, Any]]:
    source = json.loads((OUT / "vesta-preflight.json").read_text(encoding="utf-8"))
    facts: dict[str, dict[str, Any]] = {}
    for line in facts_path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row["case_id"] in facts:
            raise ValueError(f"duplicate Nova result for {row['case_id']}")
        facts[row["case_id"]] = row

    prompt = VESTA_PROMPT.read_text(encoding="utf-8")
    result = {}
    for item in source["payloads"]:
        case_id = item["case_id"]
        facts_row = facts.get(case_id)
        if facts_row is None:
            raise ValueError(f"missing actual Nova result for {case_id}")
        if facts_row.get("outcome") != "parsed_json":
            continue
        output = facts_row.get("parsed_json")
        if not isinstance(output, dict) or output.get("clarification") is not None:
            continue
        payload = json.loads(json.dumps(item["request_payload"]))
        request_input = json.loads(payload["input"])
        request_input["nova_facts"] = {
            "fact": output.get("fact"),
            "clarification": output.get("clarification"),
        }
        payload["input"] = json.dumps(request_input, ensure_ascii=False, sort_keys=True,
                                      separators=(",", ":"))
        payload["instructions"] = prompt
        payload["text"]["format"]["schema"] = _explanation_schema(
            payload["text"]["format"]["schema"], "explanation")
        result[case_id] = {"payload": payload, "facts_response_id": facts_row.get("response_id")}
    return result


def _write_batch(stage: str, case_ids: list[str], output: Path,
                 facts_path: Path | None = None) -> None:
    if not 1 <= len(case_ids) <= 5 or len(set(case_ids)) != len(case_ids):
        raise ValueError("each process accepts 1-5 unique case IDs")
    if output.exists():
        raise FileExistsError(output)
    if stage == "facts":
        requests: dict[str, Any] = nova_requests()
    else:
        if facts_path is None:
            raise ValueError("properties requires saved actual Nova results")
        requests = vesta_requests(facts_path)
    if any(case_id not in requests for case_id in case_ids):
        raise ValueError("case outside the eligible frozen set")

    client = _guarded_client().with_options(max_retries=0)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        for case_id in case_ids:
            entry = requests[case_id]
            payload = entry["payload"] if stage == "properties" else entry
            started = time.monotonic()
            row = {
                "case_id": case_id, "stage": stage, "model": payload["model"],
                "reasoning": payload["reasoning"], "max_output_tokens": payload["max_output_tokens"],
                "store": payload["store"], "input": json.loads(payload["input"]),
                "input_sha256": sha(payload["input"].encode()),
                "prompt": payload["instructions"],
                "prompt_sha256": sha(payload["instructions"].encode()),
                "schema": payload["text"]["format"]["schema"],
                "schema_sha256": _json_hash(payload["text"]["format"]["schema"]),
                "facts_response_id": entry.get("facts_response_id") if stage == "properties" else None,
                "raw_json": None, "usage": None, "response_id": None,
                "outcome": "provider_error",
            }
            try:
                response = client.responses.create(**payload)
                row["raw_json"] = response.output_text
                row["response_id"] = getattr(response, "id", None)
                usage = getattr(response, "usage", None)
                row["usage"] = usage.model_dump(mode="json") if hasattr(usage, "model_dump") else usage
                row["outcome"] = "provider_response"
                try:
                    row["parsed_json"] = json.loads(row["raw_json"])
                    row["outcome"] = "parsed_json"
                except (TypeError, ValueError):
                    row["outcome"] = "invalid_json"
            except Exception as error:
                row["error_type"] = type(error).__name__
                row["error"] = "provider_or_client_error"
                row["stop_batch"] = _should_stop(error)
            row["duration_seconds"] = round(time.monotonic() - started, 3)
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            handle.flush()
            if row.get("stop_batch"):
                raise SystemExit("live batch stopped after guard/authorization/provider rejection; no retry")


def offline_preflight() -> dict[str, Any]:
    nova = nova_requests()
    source = json.loads((SOURCE / "payloads-optin-por-caso.json").read_text(encoding="utf-8"))
    baseline_nova = {row["case_id"]: row["request_payload"] for row in source["nova_facts"]}
    diffs = []
    for case_id, payload in nova.items():
        original = baseline_nova[case_id]
        for key in ("model", "reasoning", "store", "max_output_tokens", "input"):
            if payload[key] != original[key]:
                raise AssertionError(f"Nova non-prompt/schema field changed: {case_id}/{key}")
        schema_before = original["text"]["format"]["schema"]
        schema_after = payload["text"]["format"]["schema"]
        expected = json.loads(json.dumps(schema_before))
        expected["properties"]["explanation"] = {"type": "string"}
        expected["required"].append("explanation")
        if schema_after != expected:
            raise AssertionError(f"Nova schema has changes beyond explanation: {case_id}")
        diffs.append({"case_id": case_id, "input_sha256": sha(payload["input"].encode()),
                      "prompt_sha256": sha(payload["instructions"].encode()),
                      "schema_sha256": _json_hash(schema_after)})

    vesta = json.loads((OUT / "vesta-preflight.json").read_text(encoding="utf-8"))
    if len(vesta.get("payloads", [])) != 37:
        raise AssertionError("Vesta preflight must retain 37 eligible existing cases")
    return {"nova_case_count": len(nova), "nova_payload_hashes": diffs,
            "vesta_preview_case_count": len(vesta["payloads"]),
            "nova_changed_fields": ["instructions", "text.format.schema.properties.explanation",
                                    "text.format.schema.required"],
            "vesta_changed_fields": ["instructions", "text.format.schema.properties.explanation",
                                      "text.format.schema.required", "input.nova_facts from actual repeat"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline-preflight", action="store_true")
    parser.add_argument("--stage", choices=("facts", "properties"))
    parser.add_argument("--cases")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--facts-source", type=Path)
    args = parser.parse_args()
    if args.offline_preflight:
        print(json.dumps(offline_preflight(), ensure_ascii=False, indent=2))
        return
    if not args.stage or not args.cases or not args.output:
        parser.error("live runs require --stage, --cases, and --output")
    _write_batch(args.stage, args.cases.split(","), args.output, args.facts_source)


if __name__ == "__main__":
    main()
