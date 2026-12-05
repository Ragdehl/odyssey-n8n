"""Isolated Nova V3/Facts/Properties batches over frozen Nova V1-chain inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Any

from experiments.semantic_reference_lab import nova_v2
from experiments.semantic_reference_lab.first_luna_live import _guarded_client, _json_hash

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/experiments/results/nova-comparison-20261128"
PROMPTS = {name: Path(__file__).with_name(f"nova_{name.lower()}_prompt.txt") for name in ("V3", "Facts", "Properties")}
IDS = nova_v2.CASE_IDS


def _sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _targeted_property_item(prop_items: dict[str, Any], refs: list[str]) -> dict[str, Any]:
    variants = prop_items["items"].get("anyOf", [prop_items["items"]])
    result = []
    for original in variants:
        branch = json.loads(json.dumps(original))
        branch["properties"]["target_ref"] = {"type": "string", "enum": refs}
        branch["required"] = [*branch.get("required", []), "target_ref"]
        result.append(branch)
    return {"type": "array", "items": {"anyOf": result}}


def _schema(item: dict[str, Any], stage: str) -> dict[str, Any]:
    old = item["payload_v2"]["text"]["format"]["schema"]
    actions = old["properties"]["actions"]["items"]["anyOf"]
    record, retrieve = actions
    refs = [b["ref"] for b in item["bindings"]]
    ref = {"anyOf": [{"type": "null"}, {"type": "string", "enum": refs}]}
    prop_items = record["properties"]["properties"]
    targeted_props = _targeted_property_item(prop_items, refs)
    if stage == "V3":
        app_ids = sorted({r["managed_by"] for r in json.loads(item["payload_v2"]["input"]).get("app_capabilities", [])})
        dest = {"type": "string", "enum": refs + app_ids}
        read = {"type": ["object", "null"], "additionalProperties": False,
                "properties": {"target_ref": ref, "query": {"type": "string"},
                               "scope": {"type": "string", "enum": ["one", "collection"]},
                               "presentation": {"type": "string", "enum": ["notes", "answer"]},
                               "filters": retrieve["properties"]["filters"]},
                "required": ["target_ref", "query", "scope", "presentation", "filters"]}
        fact = {"type": ["object", "null"], "additionalProperties": False,
                "properties": {"destination": dest, "text": {"type": "string"}},
                "required": ["destination", "text"]}
        props = targeted_props
        return {"type": "object", "additionalProperties": False,
                "properties": {"fact": fact, "properties": props, "read": read,
                               "clarification": {"type": ["string", "null"]}, "explanation": {"type": "string"}},
                "required": ["fact", "properties", "read", "clarification", "explanation"]}
    if stage == "Facts":
        source = json.loads(item["payload_v2"]["input"])
        apps = sorted({str(row.get("managed_by")) for row in source.get("app_capabilities", []) if row.get("managed_by")})
        fact = {"type": ["object", "null"], "additionalProperties": False,
                "properties": {"destination": {"type": "string", "enum": refs + apps},
                               "text": {"type": "string"}},
                "required": ["destination", "text"]}
        return {"type": "object", "additionalProperties": False,
                "properties": {"fact": fact, "clarification": {"type": ["string", "null"]}},
                "required": ["fact", "clarification"]}
    if stage == "Properties":
        return {"type": "object", "additionalProperties": False,
                "properties": {"properties": targeted_props}, "required": ["properties"]}
    raise ValueError(stage)


def _input(item: dict[str, Any], stage: str) -> dict[str, Any]:
    value = json.loads(item["payload_v2"]["input"])
    if stage == "V3":
        if value.get("interpretation", {}).get("intent") == "WRITE":
            used_types = {row.get("type") for row in value.get("references", []) if row.get("type")}
            definitions = value.get("schema_definitions", {})
            definitions["types"] = [row for row in definitions.get("types", []) if row.get("id") in used_types]
            definitions["metadata_fields"] = []
        if "note_properties" in value:
            value["read_only_note_properties"] = value.pop("note_properties")
        return value
    value.pop("read_catalog", None)
    value.pop("note_properties", None)
    if stage == "Facts":
        value.pop("schema_definitions", None)
    elif stage == "Properties":
        value["interpretation"] = {k: value["interpretation"].get(k) for k in ("intent", "proposition", "occurred_at")}
        value.pop("app_capabilities", None)
        used_types = {row.get("type") for row in value.get("references", []) if row.get("type")}
        definitions = value.get("schema_definitions", {})
        definitions["types"] = [row for row in definitions.get("types", []) if row.get("id") in used_types]
        definitions.pop("metadata_fields", None)
    return value


def prepared(stage: str) -> dict[str, dict[str, Any]]:
    cases = nova_v2.prepared_cases()
    selected = IDS
    # Frozen V1 adjudication marks exactly 41 WRITE cases; READ is not sent to specialist writers.
    if stage != "V3":
        selected = [case for case in selected if json.loads(cases[case]["payload_v2"]["input"])["interpretation"]["intent"] == "WRITE"]
        if len(selected) != 41:
            raise ValueError(f"expected 41 frozen WRITE cases, got {len(selected)}")
    result = {}
    for case in selected:
        item = cases[case]
        payload = dict(item["payload_v2"])
        value = _input(item, stage)
        payload["input"] = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        payload["instructions"] = PROMPTS[stage].read_text(encoding="utf-8")
        payload["max_output_tokens"] = 1400 if stage == "V3" else 900
        payload["text"] = {"format": {"type": "json_schema", "name": f"nova_{stage.lower()}", "strict": True, "schema": _schema(item, stage)}}
        result[case] = {**item, "payload": payload}
    return result


def run_batch(stage: str, case_ids: list[str], output: Path) -> None:
    items = prepared(stage)
    if not 1 <= len(case_ids) <= 5 or len(set(case_ids)) != len(case_ids) or any(c not in items for c in case_ids):
        raise ValueError("batch must contain 1-5 unique eligible frozen case IDs")
    if output.exists():
        raise FileExistsError(output)
    client = _guarded_client().with_options(max_retries=0)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        for case in case_ids:
            payload = items[case]["payload"]
            row: dict[str, Any] = {"case_id": case, "variant": stage, "model": payload["model"],
                "reasoning": payload["reasoning"], "max_output_tokens": payload["max_output_tokens"], "store": payload["store"],
                "input": json.loads(payload["input"]), "input_sha256": _sha(payload["input"].encode()),
                "prompt": payload["instructions"], "prompt_sha256": _sha(payload["instructions"].encode()),
                "schema": payload["text"]["format"]["schema"], "schema_sha256": _json_hash(payload["text"]["format"]["schema"]),
                "upstream_v1_sha256": items[case]["v1_receipt_sha256"], "raw_json": None, "usage": None,
                "response_id": None, "outcome": "provider_error"}
            started = time.monotonic()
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
                except Exception as error:
                    row.update(outcome="shape_or_parser_error", error_type=type(error).__name__, error=str(error))
            except Exception as error:
                row.update(error_type=type(error).__name__, error="provider_or_client_error")
                row["stop_batch"] = nova_v2._should_stop(error)
            row["duration_seconds"] = round(time.monotonic() - started, 3)
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            handle.flush()
            if row.get("stop_batch"):
                return


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--variant", choices=["V3", "Facts", "Properties"], required=True)
    parser.add_argument("--cases", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run_batch(args.variant, args.cases.split(","), args.output)


if __name__ == "__main__":
    main()
