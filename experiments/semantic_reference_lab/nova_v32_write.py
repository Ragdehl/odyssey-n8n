"""Isolated Nova V3.2 WRITE proposal builder over frozen V1-chain inputs."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Mapping

from experiments.semantic_reference_lab import nova_comparison, nova_v2
from experiments.semantic_reference_lab.first_luna_live import _guarded_client, _json_hash

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/experiments/results/nova-v32-write-20261128"
PROMPT_PATH = Path(__file__).with_name("nova_v32_write_prompt.txt")
READ_ONLY_CASES = {"N17", "N26", "H07", "H13"}
FOCAL_CASES = ["N02", "N05", "H01", "N01"]
CASE_IDS = FOCAL_CASES + [case_id for case_id in nova_v2.CASE_IDS if case_id not in READ_ONLY_CASES and case_id not in FOCAL_CASES]


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _property_schema(bindings: list[dict[str, Any]], definitions: Mapping[str, Any]) -> dict[str, Any]:
    by_type = {str(row.get("id")): row for row in definitions.get("types", []) if isinstance(row, Mapping)}
    variants: list[dict[str, Any]] = []
    for binding in bindings:
        target = binding["ref"]
        note_type = by_type.get(str(binding.get("type")), {})
        for prop in note_type.get("properties", []):
            field = prop.get("id")
            value_type = prop.get("value_type")
            if not field or not value_type:
                continue
            json_type = {"string": "string", "integer": "integer", "date": "string", "array[string]": "array"}.get(value_type)
            if json_type is None:
                raise ValueError(f"unsupported writable property value type: {value_type!r}")
            value_schema: dict[str, Any] = {"type": json_type}
            if json_type == "array":
                value_schema["items"] = {"type": "string"}
            constraints = prop.get("constraints", {})
            allowed = constraints.get("allowed_values", constraints.get("enum")) if isinstance(constraints, Mapping) else None
            if allowed is not None:
                value_schema["enum"] = allowed
            variants.append({
                "type": "object", "additionalProperties": False,
                "properties": {
                    "target_ref": {"type": "string", "enum": [target]},
                    "field": {"type": "string", "enum": [field]},
                    "op": {"type": "string", "enum": ["set"]},
                    "value": value_schema,
                }, "required": ["target_ref", "field", "op", "value"],
            })
    return {"type": "array", "items": {"anyOf": variants}} if variants else {"type": "array", "items": {"type": "object", "additionalProperties": False, "properties": {}, "required": []}, "maxItems": 0}


def _project_input(source: dict[str, Any]) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    value = json.loads(json.dumps(source))
    original = value.pop("references", [])
    usable = [row for row in original if row.get("state") in {"existing", "new", "self"} and row.get("type")]
    mentions = [{"mention": row.get("mention"), "state": row.get("state")} for row in original if row not in usable]
    value["usable_bindings"] = usable
    value["unbound_mentions"] = mentions
    if "interpretation" in value:
        value["interpretation"]["resolved_occurrence_date"] = value["interpretation"].pop("occurred_at", None)
    if "note_properties" in value:
        value["read_only_properties"] = value.pop("note_properties")
    used_types = {str(row["type"]) for row in usable}
    definitions = value.get("schema_definitions", {})
    definitions["types"] = [row for row in definitions.get("types", []) if row.get("id") in used_types]
    definitions["metadata_fields"] = []
    return value, usable


def _schema(source: dict[str, Any], projected: dict[str, Any], bindings: list[dict[str, Any]]) -> dict[str, Any]:
    schema = json.loads(json.dumps(source["text"]["format"]["schema"]))
    refs = [row["ref"] for row in bindings]
    fact_refs = refs + [str(row["managed_by"]) for row in projected.get("app_capabilities", []) if row.get("managed_by")]
    schema["properties"]["fact"]["properties"]["destination"] = {"type": "string", "enum": fact_refs}
    schema["properties"]["properties"] = _property_schema(bindings, projected.get("schema_definitions", {}))
    schema["properties"]["read"] = {"type": "null"}
    return schema


def prepared_cases() -> dict[str, dict[str, Any]]:
    frozen = nova_comparison.prepared("V3")
    result: dict[str, dict[str, Any]] = {}
    for case_id in CASE_IDS:
        item = frozen[case_id]
        source_payload = item["payload"]
        source_input = json.loads(source_payload["input"])
        projected, bindings = _project_input(source_input)
        prompt = PROMPT_PATH.read_text(encoding="utf-8")
        payload = {
            **source_payload,
            "instructions": prompt,
            "input": json.dumps(projected, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            "max_output_tokens": 1400,
            "text": {"format": {"type": "json_schema", "name": "nova_v32_write", "strict": True, "schema": _schema(source_payload, projected, bindings)}},
        }
        result[case_id] = {**item, "payload_v32_write": payload, "bindings_v32_write": bindings}
    return result


def run_batch(case_ids: list[str], output: Path) -> None:
    if not 1 <= len(case_ids) <= 5 or len(set(case_ids)) != len(case_ids) or any(case_id not in CASE_IDS for case_id in case_ids):
        raise ValueError("each Nova V3.2 WRITE process accepts 1-5 unique frozen WRITE case IDs")
    if output.exists():
        raise FileExistsError(output)
    prepared = prepared_cases()
    client = _guarded_client().with_options(max_retries=0)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        for case_id in case_ids:
            item = prepared[case_id]
            payload = item["payload_v32_write"]
            row: dict[str, Any] = {
                "case_id": case_id, "variant": "V3.2-WRITE", "model": payload["model"],
                "reasoning": payload["reasoning"], "max_output_tokens": payload["max_output_tokens"], "store": payload["store"],
                "input": json.loads(payload["input"]), "input_sha256": sha(payload["input"].encode()),
                "prompt": payload["instructions"], "prompt_sha256": sha(payload["instructions"].encode()),
                "schema": payload["text"]["format"]["schema"], "schema_sha256": _json_hash(payload["text"]["format"]["schema"]),
                "upstream_v1_sha256": item["v1_receipt_sha256"],
                "output_ref_bindings": [{"ref": r["ref"], "source_mention": r.get("mention")} for r in item["bindings_v32_write"]],
                "raw_json": None, "usage": None, "response_id": None, "outcome": "provider_error",
            }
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
    parser.add_argument("--cases", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    run_batch(args.cases.split(","), args.output)


if __name__ == "__main__":
    main()
