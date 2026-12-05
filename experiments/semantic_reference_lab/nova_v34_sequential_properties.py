"""Sequential Nova Facts then Properties experiment over frozen V3.4 requests."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Any

from experiments.semantic_reference_lab import nova_v2, nova_v34_ambiguity
from experiments.semantic_reference_lab.first_luna_live import _provider_client, _json_hash

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/experiments/results/nova-v34-sequential-properties-20261128"
FACTS_PROMPT = Path(__file__).with_name("nova_v34_sequential_facts_prompt.txt")
PROPERTIES_PROMPT = Path(__file__).with_name("nova_v34_sequential_properties_prompt.txt")
FACTS_SCHEMA_NAME = "nova_v34_facts"
PROPERTIES_SCHEMA_NAME = "nova_v34_properties"
CASE_IDS = list(nova_v34_ambiguity.CASE_IDS)


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _schema(source_schema: dict[str, Any], stage: str) -> dict[str, Any]:
    if stage == "facts":
        fact = json.loads(json.dumps(source_schema["properties"]["fact"]))
        return {
            "type": "object", "additionalProperties": False,
            "properties": {
                "fact": fact,
                "clarification": {"type": ["string", "null"]},
                "explanation": {"type": "string"},
            },
            "required": ["fact", "clarification", "explanation"],
        }
    if stage == "properties":
        return {
            "type": "object", "additionalProperties": False,
            "properties": {
                "properties": json.loads(json.dumps(source_schema["properties"]["properties"])),
                "explanation": {"type": "string"},
            },
            "required": ["properties", "explanation"],
        }
    raise ValueError(stage)


def _apply_dynamic_constraints(schema: dict[str, Any], bindings: list[dict[str, Any]],
                               definitions: dict[str, Any]) -> dict[str, Any]:
    """Carry schema-declared allowed values into the specialist's output contract."""
    result = json.loads(json.dumps(schema))
    types = {str(row.get("id")): row for row in definitions.get("types", [])
             if isinstance(row, dict)}
    variants = result["properties"]["properties"]["items"].get("anyOf", [])
    by_ref = {str(row.get("ref")): row for row in bindings}
    for variant in variants:
        fields = variant["properties"]
        target_values = fields["target_ref"].get("enum", [])
        field_values = fields["field"].get("enum", [])
        if len(target_values) != 1 or len(field_values) != 1:
            continue
        binding = by_ref.get(str(target_values[0]), {})
        note_type = types.get(str(binding.get("type")), {})
        prop = next((row for row in note_type.get("properties", [])
                     if str(row.get("id")) == str(field_values[0])), {})
        constraints = prop.get("constraints", {})
        allowed = constraints.get("allowed_values", constraints.get("enum")) \
            if isinstance(constraints, dict) else None
        if allowed is not None:
            fields["value"]["enum"] = allowed
    return result


def prepared_cases() -> dict[str, dict[str, Any]]:
    """Use the exact V3.4 frozen projection, removing only irrelevant cases/fields."""
    frozen = nova_v34_ambiguity.prepared_cases()
    result: dict[str, dict[str, Any]] = {}
    for case_id in CASE_IDS:
        item = frozen[case_id]
        base = item["payload_v33"]
        if json.loads(base["input"])["interpretation"].get("intent") != "WRITE":
            raise ValueError(f"V3.4 selected non-WRITE case: {case_id}")
        source_schema = base["text"]["format"]["schema"]
        facts_payload = {
            **base,
            "instructions": FACTS_PROMPT.read_text(encoding="utf-8"),
            "text": {"format": {"type": "json_schema", "name": FACTS_SCHEMA_NAME,
                                "strict": True, "schema": _schema(source_schema, "facts")}},
        }
        result[case_id] = {
            **item,
            "payload_facts": facts_payload,
            "payload_properties_base": base,
            "bindings": item["bindings_v33"],
        }
    if len(result) != 41:
        raise ValueError(f"expected 41 frozen WRITE cases, got {len(result)}")
    return result


def properties_payload(item: dict[str, Any], facts_row: dict[str, Any]) -> dict[str, Any] | None:
    """Build the specialist input from the actual paired Facts response."""
    if facts_row.get("case_id") not in {None, item.get("case_id")}:
        raise ValueError("case_id mismatch between Facts response and frozen request")
    if facts_row.get("outcome") != "parsed_json":
        return None
    output = facts_row.get("parsed_json")
    if not isinstance(output, dict) or output.get("clarification") is not None:
        return None

    base = item["payload_properties_base"]
    frozen_input = json.loads(base["input"])
    # Keep the original message, semantic interpretation/date, resolved identities,
    # dynamic type/property definitions, current values and relevant app context.
    specialist_input = {
        "message": frozen_input["message"],
        "interpretation": frozen_input["interpretation"],
        "resolved_bindings": frozen_input["usable_bindings"],
        "unbound_mentions": frozen_input["unbound_mentions"],
        "schema_definitions": frozen_input.get("schema_definitions", {}),
        "current_properties": frozen_input.get("read_only_note_properties", {}),
        "existing_factual_context": frozen_input.get("read_catalog", []),
        "app_capabilities": frozen_input.get("app_capabilities", []),
        "nova_facts": {
            "fact": output.get("fact"),
            "clarification": None,
        },
    }
    prompt = PROPERTIES_PROMPT.read_text(encoding="utf-8")
    specialist_schema = _schema(base["text"]["format"]["schema"], "properties")
    specialist_schema = _apply_dynamic_constraints(
        specialist_schema, item["bindings"], frozen_input.get("schema_definitions", {}))
    return {
        **base,
        "instructions": prompt,
        "input": json.dumps(specialist_input, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        "text": {"format": {"type": "json_schema", "name": PROPERTIES_SCHEMA_NAME,
                            "strict": True,
                            "schema": specialist_schema}},
    }


def _run_batch(stage: str, case_ids: list[str], output: Path,
               facts_source: Path | None = None) -> None:
    if not 1 <= len(case_ids) <= 5 or len(set(case_ids)) != len(case_ids):
        raise ValueError("each process accepts 1-5 unique case IDs")
    if output.exists():
        raise FileExistsError(output)
    prepared = prepared_cases()
    if any(case_id not in prepared for case_id in case_ids):
        raise ValueError("case ID is outside frozen WRITE set")
    facts_rows: dict[str, dict[str, Any]] = {}
    if stage == "properties":
        if facts_source is None:
            raise ValueError("Properties stage requires saved actual Facts responses")
        for line in facts_source.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row["case_id"] in facts_rows:
                raise ValueError(f"duplicate Facts response: {row['case_id']}")
            facts_rows[row["case_id"]] = row

    client = _provider_client().with_options(max_retries=0)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        for case_id in case_ids:
            item = prepared[case_id]
            if stage == "facts":
                payload = item["payload_facts"]
                facts_source_row = None
            else:
                facts_source_row = facts_rows.get(case_id)
                if facts_source_row is None:
                    raise ValueError(f"no actual Facts result for {case_id}")
                payload = properties_payload(item, facts_source_row)
                if payload is None:
                    handle.write(json.dumps({"case_id": case_id,
                                             "stage": "properties",
                                             "outcome": "skipped_facts_clarification_or_error",
                                             "facts_response_id": facts_source_row.get("response_id")},
                                            ensure_ascii=False) + "\n")
                    handle.flush()
                    continue
            row: dict[str, Any] = {
                "case_id": case_id, "stage": stage, "model": payload["model"],
                "reasoning": payload["reasoning"], "max_output_tokens": payload["max_output_tokens"],
                "store": payload["store"], "input": json.loads(payload["input"]),
                "input_sha256": sha(payload["input"].encode()), "prompt": payload["instructions"],
                "prompt_sha256": sha(payload["instructions"].encode()),
                "schema": payload["text"]["format"]["schema"],
                "schema_sha256": _json_hash(payload["text"]["format"]["schema"]),
                "v34_upstream_v1_sha256": item["v1_receipt_sha256"],
                "v34_input_sha256": sha(item["payload_properties_base"]["input"].encode()),
                "facts_response_id": facts_source_row.get("response_id") if facts_source_row else None,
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
                    row.update(outcome="shape_or_parser_error", error_type=type(error).__name__,
                               error=str(error))
            except Exception as error:
                row.update(error_type=type(error).__name__, error="provider_or_client_error")
                row["stop_batch"] = nova_v2._should_stop(error)
            row["duration_seconds"] = round(time.monotonic() - started, 3)
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            handle.flush()
            if row.get("stop_batch"):
                return


def run_batch(stage: str, case_ids: list[str], output: Path,
              facts_source: Path | None = None) -> None:
    if stage not in {"facts", "properties"}:
        raise ValueError(stage)
    _run_batch(stage, case_ids, output, facts_source)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=["facts", "properties"], required=True)
    parser.add_argument("--cases", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--facts-source", type=Path)
    args = parser.parse_args()
    run_batch(args.stage, args.cases.split(","), args.output, args.facts_source)


if __name__ == "__main__":
    main()
