"""One-shot compact Vesta Properties experiment over frozen actual Facts."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Any

from experiments.semantic_reference_lab import nova_v34_sequential_properties as source
from experiments.semantic_reference_lab.first_luna_live import _provider_client, _json_hash

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/experiments/results/vesta-compact-20261128"
PROMPT = Path(__file__).with_name("vesta_compact_properties_prompt.txt")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _relevant_schema(definitions: dict[str, Any], bindings: list[dict[str, Any]]) -> dict[str, Any]:
    types = {str(row.get("id")): row for row in definitions.get("types", []) if isinstance(row, dict)}
    relevant: dict[str, Any] = {}
    for binding in bindings:
        type_id = str(binding.get("type", ""))
        note_type = types.get(type_id)
        if not note_type:
            continue
        props = note_type.get("properties", [])
        # The existing output schema is the authority for applicable fields.
        compact_type = {"id": type_id, "properties": [
                {key: value for key, value in prop.items()
                 if key in {"id", "description", "value_type", "required", "constraints"}}
                for prop in props if isinstance(prop, dict)
            ]}
        if note_type.get("managed_by") is not None:
            compact_type["managed_by"] = note_type["managed_by"]
        relevant[type_id] = compact_type
    return {"types": list(relevant.values())}


def compact_input(item: dict[str, Any], facts_row: dict[str, Any]) -> dict[str, Any] | None:
    if facts_row.get("case_id") not in {None, item.get("case_id")}:
        raise ValueError("case_id mismatch")
    if facts_row.get("outcome") != "parsed_json":
        return None
    output = facts_row.get("parsed_json")
    if not isinstance(output, dict) or output.get("clarification") is not None:
        return None
    frozen = json.loads(item["payload_properties_base"]["input"])
    bindings = frozen["usable_bindings"]
    interpretation = frozen["interpretation"]
    # Keep the original semantic proposition, participant descriptions and exact
    # resolved occurrence date; remove only the redundant intent discriminator.
    compact: dict[str, Any] = {
        "message": frozen["message"],
        "interpretation": {
            "proposition": interpretation.get("proposition"),
            "references": interpretation.get("references", []),
            "resolved_occurrence_date": interpretation.get("resolved_occurrence_date"),
        },
        "resolved_bindings": bindings,
        "unbound_mentions": frozen.get("unbound_mentions", []),
        "schema_definitions": _relevant_schema(frozen.get("schema_definitions", {}), bindings),
        "current_properties": [
            {key: row[key] for key in ("ref", "field", "value") if key in row}
            for row in frozen.get("read_only_note_properties", [])
        ],
        "nova_facts": {"fact": output.get("fact"), "clarification": None},
    }
    factual = frozen.get("read_catalog", [])
    if factual:
        compact["existing_factual_context"] = factual
    return compact


def compact_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Merge branches only when their field/value contracts are identical."""
    result = json.loads(json.dumps(schema))
    items = result["properties"]["properties"]["items"]
    branches = items.get("anyOf", [])
    groups: dict[str, dict[str, Any]] = {}
    for branch in branches:
        props = branch["properties"]
        target = props["target_ref"]
        field = props["field"]
        other = {key: value for key, value in props.items() if key != "field"}
        key_data = {"additionalProperties": branch.get("additionalProperties"),
                    "required": branch.get("required"), "type": branch.get("type"),
                    "target_ref": target, "field_constraints": {
                        key: value for key, value in field.items() if key != "enum"
                    }, "other": other}
        key = json.dumps(key_data, sort_keys=True, separators=(",", ":"))
        if key not in groups:
            clone = json.loads(json.dumps(branch))
            clone["properties"]["field"] = {**field, "enum": []}
            groups[key] = clone
        groups[key]["properties"]["field"]["enum"].extend(field.get("enum", []))
    compacted = list(groups.values())
    for branch in compacted:
        branch["properties"]["field"]["enum"] = sorted(set(branch["properties"]["field"]["enum"]))
    items["anyOf"] = compacted
    return result


def prepared() -> dict[str, dict[str, Any]]:
    cases = source.prepared_cases()
    facts_path = OUT / "../nova-v34-sequential-properties-20261128/vesta-facts-source.jsonl"
    rows = {row["case_id"]: row for row in map(json.loads, facts_path.read_text(encoding="utf-8").splitlines())}
    result = {}
    for case_id, item in cases.items():
        facts = rows[case_id]
        payload = source.properties_payload(item, facts)
        if payload is None:
            continue
        original_input = json.loads(payload["input"])
        projected = compact_input(item, facts)
        payload = {**payload,
                   "input": json.dumps(projected, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
                   "text": {"format": {**payload["text"]["format"],
                                        "schema": compact_schema(payload["text"]["format"]["schema"])}}}
        payload["instructions"] = PROMPT.read_text(encoding="utf-8")
        result[case_id] = {"payload": payload, "original_input": original_input, "facts": facts}
    return result


def run_batch(case_ids: list[str], output: Path) -> None:
    if not 1 <= len(case_ids) <= 5 or len(set(case_ids)) != len(case_ids):
        raise ValueError("each process accepts 1-5 unique case IDs")
    if output.exists():
        raise FileExistsError(output)
    cases = prepared()
    if any(case_id not in cases for case_id in case_ids):
        raise ValueError("case outside eligible frozen Facts set")
    client = _provider_client().with_options(max_retries=0)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        for case_id in case_ids:
            item = cases[case_id]
            payload = item["payload"]
            row = {"case_id": case_id, "stage": "properties", "model": payload["model"],
                   "reasoning": payload["reasoning"], "max_output_tokens": payload["max_output_tokens"],
                   "store": payload["store"], "input": json.loads(payload["input"]),
                   "input_sha256": sha(payload["input"].encode()), "prompt": payload["instructions"],
                   "prompt_sha256": sha(payload["instructions"].encode()),
                   "schema": payload["text"]["format"]["schema"],
                   "schema_sha256": _json_hash(payload["text"]["format"]["schema"]),
                   "facts_response_id": item["facts"].get("response_id"), "raw_json": None,
                   "usage": None, "response_id": None, "outcome": "provider_error"}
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
                    row.update(outcome="shape_or_parser_error", error_type=type(error).__name__,
                               error=str(error))
            except Exception as error:
                row.update(error_type=type(error).__name__, error="provider_or_client_error",
                           stop_batch=source.nova_v2._should_stop(error))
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
