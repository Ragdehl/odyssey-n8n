"""Isolated semantic decisions for unresolved references; never executes writes."""
from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROMPT_PATH = Path(__file__).with_name("gaia_prompt.txt")
V2_PROMPT_PATH = Path(__file__).with_name("gaia_prompt_v2.txt")
MODEL = "gpt-5.6-luna"
EFFORT = "low"
MAX_OUTPUT_TOKENS = 768
VARIANTS = ("v1", "v2", "v2-log")
GAIA_E_PROMPT_PATH = (
    Path(__file__).resolve().parents[2]
    / "docs/experiments/results/gaia-adaptive-e-20261129/prompt-e-autorizado.txt"
)


@dataclass(frozen=True, slots=True)
class GaiaReceipt:
    raw_json: str
    parsed_json: Mapping[str, Any] | None
    decisions: tuple[Mapping[str, Any], ...] | None
    response_id: str | None
    usage: Any
    error_type: str | None = None


def should_invoke(intent: str, references: Sequence[Mapping[str, Any]]) -> bool:
    """A proposed identity can only support a WRITE with an unresolved reference."""
    return intent == "WRITE" and any(ref.get("outcome") == "UNRESOLVED" for ref in references)


def _ordinary_types(schema: Mapping[str, Any]) -> list[dict[str, str]]:
    rows = schema.get("types")
    if not isinstance(rows, list):
        raise ValueError("NoteSchema types must be a list")
    result = []
    for row in rows:
        if not isinstance(row, Mapping) or row.get("managed_by"):
            continue
        type_id, name, description = row.get("id"), row.get("name"), row.get("description")
        if all(isinstance(value, str) and value.strip() for value in (type_id, name, description)):
            result.append({"id": type_id, "name": name, "description": description})
    if not result:
        raise ValueError("NoteSchema has no ordinary types")
    return result


def _output_schema(type_ids: Sequence[str], *, with_explanation: bool = False) -> dict[str, Any]:
    nullable_type = {"type": ["string", "null"], "enum": [*type_ids, None]}
    decision = {
        "type": "object", "additionalProperties": False,
        "properties": {
            "reference_index": {"type": "integer", "minimum": 0},
            "decision": {"type": "string", "enum": ["create", "no_independent_note", "clarify"]},
            "name": {"type": ["string", "null"]},
            "note_type": nullable_type,
        },
        "required": ["reference_index", "decision", "name", "note_type"],
    }
    if with_explanation:
        decision["properties"]["explanation"] = {"type": "string"}
        decision["required"].append("explanation")
        decision["required"].remove("note_type")
        decision["required"].append("note_type")
    return {"type": "object", "additionalProperties": False,
            "properties": {"decisions": {"type": "array", "items": decision},
                           "explanation": {"type": "string"}},
            "required": ["decisions", "explanation"]}


def build_request(
    luna: Mapping[str, Any], references: Sequence[Mapping[str, Any]],
    note_schema: Mapping[str, Any], *, variant: str = "v1",
    prompt_path: Path | None = None,
) -> dict[str, Any]:
    if variant not in VARIANTS:
        raise ValueError(f"unknown Gaia variant: {variant}")
    intent = luna.get("intent")
    if not isinstance(intent, str) or not should_invoke(intent, references):
        raise ValueError("Gaia dispatch gate is closed")
    unresolved = [
        {"reference_index": i, "mention": ref.get("mention"),
         "description": ref.get("description"), "outcome": ref.get("outcome")}
        for i, ref in enumerate(references)
        if ref.get("outcome") == "UNRESOLVED"
    ]
    if any(not isinstance(ref["mention"], str) or not isinstance(ref["description"], str)
           for ref in unresolved):
        raise ValueError("unresolved references require mention and description")
    types = _ordinary_types(note_schema)
    if prompt_path is None:
        prompt_path = V2_PROMPT_PATH if variant != "v1" else PROMPT_PATH
    prompt = prompt_path.read_text(encoding="utf-8")
    if variant == "v2-log":
        prompt = prompt.replace(
            "Return one decision for each unresolved reference and no other fields.",
            "Return one decision and a concise explanation grounded in the supplied evidence for each unresolved reference, with no other fields. Give the decision basis only; do not provide hidden chain-of-thought or private reasoning.",
        )
    input_data = {
        "luna": {key: luna.get(key) for key in ("intent", "proposition", "owner", "occurred_at")},
        "references": [
            {"reference_index": i, "mention": ref.get("mention"),
             "description": ref.get("description"), "outcome": ref.get("outcome")}
            for i, ref in enumerate(references)
        ],
        "ordinary_note_types": types,
    }
    return {
        "model": MODEL, "reasoning": {"effort": EFFORT}, "store": False,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "instructions": prompt,
        "input": json.dumps(input_data, ensure_ascii=False, separators=(",", ":")),
        "text": {"format": {"type": "json_schema", "name": "gaia_reference_decisions",
                             "strict": True, "schema": _output_schema(
                                 [x["id"] for x in types], with_explanation=variant == "v2-log"
                             )}},
    }


def build_request_e(
    luna: Mapping[str, Any],
    references: Sequence[Mapping[str, Any]],
    note_schema: Mapping[str, Any],
    original_user_message: str,
) -> dict[str, Any]:
    """Build the approved frozen Gaia E contract with an unrestricted type catalog.

    Atenea is advisory and is not part of this caller. Every unresolved reference therefore
    receives the complete ordinary NoteSchema catalog; resolved/ambiguous rows are never
    eligible for Gaia creation.
    """
    if not isinstance(original_user_message, str):
        raise ValueError("Gaia E requires the original user message")
    if not should_invoke(str(luna.get("intent", "")), references):
        raise ValueError("Gaia dispatch gate is closed")
    ordinary_types = _ordinary_types(note_schema)
    type_ids = [item["id"] for item in ordinary_types]
    input_references = []
    for index, reference in enumerate(references):
        outcome = reference.get("outcome")
        if outcome != "UNRESOLVED":
            continue
        atlas_result = reference.get("atlas_result")
        if not isinstance(atlas_result, Mapping):
            atlas_result = {"outcome": outcome}
        input_references.append({
            "reference_index": index,
            "mention": reference.get("mention"),
            "description": reference.get("description"),
            "outcome": outcome,
            "atlas_result": dict(atlas_result),
            "available_note_types": ordinary_types,
        })
    input_data = {
        "luna": {
            key: luna.get(key) for key in ("intent", "proposition", "owner", "occurred_at")
        },
        "references": input_references,
        "original_user_message": original_user_message,
    }
    return {
        "model": MODEL,
        "reasoning": {"effort": EFFORT},
        "store": False,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "instructions": GAIA_E_PROMPT_PATH.read_text(encoding="utf-8"),
        "input": json.dumps(input_data, ensure_ascii=False, separators=(",", ":")),
        "text": {"format": {
            "type": "json_schema",
            "name": "gaia_reference_decisions",
            "strict": True,
            "schema": _output_schema(type_ids, with_explanation=True),
        }},
    }
def validate_decisions(
    raw_value: Any, references: Sequence[Mapping[str, Any]], schema: Mapping[str, Any], *,
    variant: str = "v1",
) -> tuple[Mapping[str, Any], ...]:
    if variant not in (*VARIANTS, "e"):
        raise ValueError(f"unknown Gaia variant: {variant}")
    if not isinstance(raw_value, Mapping) or set(raw_value) - {"decisions", "explanation"} or not isinstance(raw_value.get("decisions"), list):
        raise ValueError("invalid Gaia response envelope")
    unresolved_indices = [i for i, ref in enumerate(references) if ref.get("outcome") == "UNRESOLVED"]
    types = {row["id"] for row in _ordinary_types(schema)}
    decisions = raw_value["decisions"]
    seen = []
    for item in decisions:
        expected_fields = {"reference_index", "decision", "name", "note_type"}
        if variant in {"v2-log", "e"}:
            expected_fields.add("explanation")
        if not isinstance(item, Mapping) or set(item) != expected_fields:
            raise ValueError("invalid Gaia decision shape")
        if variant in {"v2-log", "e"} and not isinstance(item["explanation"], str):
            raise ValueError("invalid Gaia explanation")
        index, kind = item["reference_index"], item["decision"]
        if isinstance(index, bool) or not isinstance(index, int) or kind not in {"create", "no_independent_note", "clarify"}:
            raise ValueError("invalid Gaia decision")
        if index not in unresolved_indices or index in seen:
            raise ValueError("Gaia decision does not map uniquely to an unresolved reference")
        seen.append(index)
        name, note_type = item["name"], item["note_type"]
        if kind == "create":
            if not isinstance(name, str) or not name.strip() or note_type not in types:
                raise ValueError("create decision requires a name and declared ordinary type")
        elif name is not None or note_type is not None:
            raise ValueError("non-create decisions cannot propose a name or type")
    if set(seen) != set(unresolved_indices):
        raise ValueError("Gaia must decide every unresolved reference exactly once")
    return tuple(dict(item) for item in sorted(decisions, key=lambda row: row["reference_index"]))


def interpret_with_receipt(
    luna: Mapping[str, Any], references: Sequence[Mapping[str, Any]], schema: Mapping[str, Any], *,
    client: Any, variant: str = "v1", prompt_path: Path | None = None,
) -> GaiaReceipt:
    payload = build_request(luna, references, schema, variant=variant, prompt_path=prompt_path)
    response = client.responses.create(**payload)
    raw = getattr(response, "output_text", None)
    if not isinstance(raw, str):
        raise ValueError("Gaia provider response has no output text")
    parsed = None
    decisions = None
    error_type = None
    try:
        parsed = json.loads(raw)
        decisions = validate_decisions(parsed, references, schema, variant=variant)
    except (TypeError, ValueError) as error:
        error_type = type(error).__name__
    return GaiaReceipt(raw, parsed if isinstance(parsed, Mapping) else None, decisions,
                       getattr(response, "id", None), _plain(getattr(response, "usage", None)), error_type)


def prompt_sha256(prompt_path: Path = PROMPT_PATH) -> str:
    return hashlib.sha256(prompt_path.read_bytes()).hexdigest()


def _plain(value: Any) -> Any:
    if value is None or isinstance(value, (dict, list, str, int, float, bool)):
        return value
    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")
    return str(value)
