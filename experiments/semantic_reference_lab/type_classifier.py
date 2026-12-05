"""Isolated ordinary-note type classification proposal; no vault access or writes."""
from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

PROMPT = Path(__file__).with_name("type_classifier_prompt.txt")
MODEL = "gpt-5.6-luna"


def ordinary_types(schema: Mapping[str, Any]) -> list[dict[str, str]]:
    rows = schema.get("types")
    if not isinstance(rows, list):
        raise ValueError("NoteSchema types must be a list")
    result = []
    for row in rows:
        if not isinstance(row, Mapping) or row.get("managed_by"):
            continue
        values = (row.get("id"), row.get("name"), row.get("description"))
        if all(isinstance(value, str) and value.strip() for value in values):
            result.append(dict(zip(("id", "name", "description"), values, strict=True)))
    if not result:
        raise ValueError("NoteSchema has no ordinary note types")
    return result


def output_schema(refs: Sequence[Mapping[str, Any]], types: Sequence[Mapping[str, str]]) -> dict[str, Any]:
    allowed = [row["id"] for row in types]
    item = {
        "type": "object", "additionalProperties": False,
        "properties": {
            "reference_index": {"type": "integer", "minimum": 0},
            "types": {"type": "array", "items": {"type": "string", "enum": allowed}},
            "evidence_status": {"type": "string", "enum": ["explicit", "inferred", "indeterminate"]},
            "evidence": {"type": "string"},
        },
        "required": ["reference_index", "types", "evidence_status", "evidence"],
    }
    return {"type": "object", "additionalProperties": False,
            "properties": {"classifications": {"type": "array", "items": item}},
            "required": ["classifications"]}


def build_payload(message: str, luna: Mapping[str, Any], schema: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(message, str) or not isinstance(luna.get("references"), list):
        raise ValueError("message and Luna references are required")
    types = ordinary_types(schema)
    refs = luna["references"]
    input_value = {
        "user_message": message,
        "references": [{"reference_index": i, "mention": r.get("mention"),
                        "description": r.get("description"), "self_claim": r.get("self_claim")}
                       for i, r in enumerate(refs)],
        "ordinary_note_types": types,
    }
    return {
        "model": MODEL, "reasoning": {"effort": "low"}, "store": False,
        "max_output_tokens": 1024, "instructions": PROMPT.read_text(encoding="utf-8"),
        "input": json.dumps(input_value, ensure_ascii=False, separators=(",", ":")),
        "text": {"format": {"type": "json_schema", "name": "ordinary_note_type_classification",
                             "strict": True, "schema": output_schema(refs, types)}},
    }


def validate(value: Any, refs: Sequence[Mapping[str, Any]], schema: Mapping[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(value, Mapping) or set(value) != {"classifications"} or not isinstance(value["classifications"], list):
        raise ValueError("invalid classification envelope")
    allowed = {row["id"] for row in ordinary_types(schema)}
    rows = value["classifications"]
    if len(rows) != len(refs):
        raise ValueError("classification count must match Luna references")
    result = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping) or set(row) != {"reference_index", "types", "evidence_status", "evidence"}:
            raise ValueError("invalid classification row")
        if type(row["reference_index"]) is not int or row["reference_index"] != index or not isinstance(row["types"], list) or len(row["types"]) != len(set(row["types"])) or not set(row["types"]) <= allowed:
            raise ValueError("classification must map to source-order references and declared types")
        if row["evidence_status"] not in {"explicit", "inferred", "indeterminate"} or not isinstance(row["evidence"], str):
            raise ValueError("invalid evidence status")
        if row["evidence_status"] == "indeterminate" and row["types"]:
            raise ValueError("indeterminate classification must abstain")
        if row["evidence_status"] != "indeterminate" and not row["types"]:
            raise ValueError("classified evidence requires at least one type")
        result.append(dict(row))
    return result
