"""Offline Nova V1 proposal builder and deterministic, non-executing lowering."""
from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from odyssey_core.planner_capabilities import build_planner_capabilities, build_write_capabilities
from odyssey_core.context import validate_context_filters
from odyssey_core.request_planning import (
    ContextFilter, PropertyChange, RetrieveAction, SelectionCriteria,
    planner_property_changes_json_schema, _validate_property_changes,
)

PROMPT_PATH = Path(__file__).with_name("nova_prompt.txt")
MODEL = "gpt-5.6-luna"
MAX_OUTPUT_TOKENS = 1800
_REF_TOKEN = re.compile(r"\{(r[0-9]+)\|")


@dataclass(frozen=True, slots=True)
class LoweredReference:
    local_id: str
    stable_id: str | None
    kind: str
    display: str | None = None


@dataclass(frozen=True, slots=True)
class LoweredAction:
    kind: str
    target_ref: str | None
    query: str | None
    scope: str | None
    presentation: str | None
    fact_template: str | None
    references: tuple[LoweredReference, ...]
    properties: tuple[PropertyChange, ...]
    filters: tuple[ContextFilter, ...]
    occurrence_date: str | None
    core_action: RetrieveAction | None
    executable: bool = False


@dataclass(frozen=True, slots=True)
class NovaLowering:
    actions: tuple[LoweredAction, ...]
    clarification: str | None
    explanation: str


def _ref_ids(bindings: Sequence[Mapping[str, Any]]) -> list[str]:
    ids = []
    for index, binding in enumerate(bindings):
        local_id = binding.get("ref", f"r{index}")
        if not isinstance(local_id, str) or not re.fullmatch(r"r[0-9]+", local_id):
            raise ValueError("reference bindings require local rN identifiers")
        ids.append(local_id)
    if len(ids) != len(set(ids)):
        raise ValueError("reference binding IDs must be unique")
    return ids


def _property_schema(schema: Mapping[str, Any]) -> dict[str, Any]:
    return _without_descriptions(
        planner_property_changes_json_schema(build_write_capabilities(dict(schema)))
    )


def _without_descriptions(value: Any) -> Any:
    """Keep dynamic contract shape while avoiding repeated prose in structured schema."""
    if isinstance(value, Mapping):
        return {key: _without_descriptions(item) for key, item in value.items() if key != "description"}
    if isinstance(value, list):
        return [_without_descriptions(item) for item in value]
    return value


def response_schema(schema: Mapping[str, Any], bindings: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Build a compact closed output shape with schema-derived filter/property values."""
    ids = _ref_ids(bindings)
    ref = {"anyOf": [{"type": "null"}, {"type": "string", "enum": ids}]}
    filters = _compact_filter_schema(build_planner_capabilities(dict(schema)))
    properties = _property_schema(schema)
    record = {
        "type": "object", "additionalProperties": False,
        "properties": {
            "kind": {"type": "string", "enum": ["record"]}, "target_ref": ref,
            "managed_destination": {"type": ["string", "null"]},
            "fact": {"type": ["string", "null"]}, "properties": properties,
            "filters": {"type": "array", "items": {"type": "object", "properties": {}, "additionalProperties": False}, "maxItems": 0},
        },
        "required": ["kind", "target_ref", "managed_destination", "fact", "properties", "filters"],
    }
    retrieve = {
        "type": "object", "additionalProperties": False,
        "properties": {
            "kind": {"type": "string", "enum": ["retrieve"]}, "target_ref": ref,
            "query": {"type": "string"}, "scope": {"type": "string", "enum": ["one", "collection"]},
            "presentation": {"type": "string", "enum": ["notes", "answer"]}, "filters": filters,
            "managed_destination": {"type": ["string", "null"]}, "fact": {"type": "null"},
            "properties": {"type": "array", "items": {"type": "object", "properties": {}, "additionalProperties": False}, "maxItems": 0},
        },
        "required": ["kind", "target_ref", "query", "scope", "presentation", "filters", "managed_destination", "fact", "properties"],
    }
    managed_apps = sorted({str(row["managed_by"]) for row in schema.get("types", []) if isinstance(row, Mapping) and row.get("managed_by")})
    destinations = [None, *managed_apps]
    record["properties"]["managed_destination"] = {"type": ["string", "null"], "enum": destinations}
    retrieve["properties"]["managed_destination"] = {"type": ["string", "null"], "enum": destinations}
    return {
        "type": "object", "additionalProperties": False,
        "properties": {
            "actions": {"type": "array", "items": {"anyOf": [record, retrieve]}},
            "clarification": {"type": ["string", "null"]},
            "explanation": {"type": "string"},
        }, "required": ["actions", "clarification", "explanation"],
    }


def _compact_filter_schema(capabilities: Mapping[str, Any]) -> dict[str, Any]:
    """Keep schema-derived IDs/types compact; Core's existing filter validator checks pairings."""
    definitions = capabilities["filters"]
    fields = sorted(definitions)
    operators = sorted({op for definition in definitions.values() for op in definition["operators"]})
    value_types = {definition["value_type"] for definition in definitions.values()}
    scalar_types = set()
    if value_types & {"string", "date", "date-time", "array[string]"}:
        scalar_types.add("string")
    if "integer" in value_types:
        scalar_types.add("integer")
    value_options: list[dict[str, Any]] = [{"type": item} for item in sorted(scalar_types)]
    if "in" in operators:
        item_types = sorted(scalar_types)
        value_options.append({"type": "array", "items": {"type": item_types[0] if len(item_types) == 1 else item_types}})
    return {
        "type": "array",
        "items": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "field": {"type": "string", "enum": fields},
                "op": {"type": "string", "enum": operators},
                "value": {"anyOf": value_options},
            }, "required": ["field", "op", "value"],
        },
    }
def build_request(
    message: str, *, luna: Mapping[str, Any], bindings: Sequence[Mapping[str, Any]],
    note_properties: Sequence[Mapping[str, Any]], schema: Mapping[str, Any],
    app_capabilities: Sequence[Mapping[str, Any]] = (),
    read_catalog: Sequence[Mapping[str, Any]] = (), prompt_path: Path = PROMPT_PATH,
) -> dict[str, Any]:
    """Assemble only supplied semantic context; note content/backlinks are never defaulted in."""
    if not isinstance(message, str) or not message.strip():
        raise ValueError("original message is required")
    ids = _ref_ids(bindings)
    safe_luna = {key: luna.get(key) for key in ("intent", "proposition", "occurred_at")}
    safe_luna["references"] = [
        {key: item[key] for key in ("mention", "description", "self_claim") if key in item}
        for item in luna.get("references", []) if isinstance(item, Mapping)
    ]
    def project(rows: Sequence[Mapping[str, Any]], keys: set[str]) -> list[dict[str, Any]]:
        return [{key: row[key] for key in keys if key in row} for row in rows]

    input_value = {
        "message": message,
        "interpretation": safe_luna,
        "references": project(bindings, {"ref", "stable_id", "kind", "type", "proposed_type", "mention", "display", "outcome"}),
        "note_properties": project(note_properties, {"ref", "field", "value", "value_type", "description", "constraints"}),
        "schema_definitions": {
            "types": [{"id": row.get("id"), "name": row.get("name"), "description": row.get("description"), "managed_by": row.get("managed_by"), "properties": row.get("properties", [])} for row in schema.get("types", []) if isinstance(row, Mapping)],
            "metadata_fields": [row for row in schema.get("metadata_fields", []) if isinstance(row, Mapping) and row.get("filterable")],
        },
        "app_capabilities": project(app_capabilities, {"id", "managed_by", "type", "operations", "description"}),
        "read_catalog": project(read_catalog, {"id", "name", "description", "managed_by", "operations"}) if luna.get("intent") == "READ" else [],
    }
    return {
        "model": MODEL, "reasoning": {"effort": "low"}, "store": False,
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "instructions": prompt_path.read_text(encoding="utf-8"),
        "input": json.dumps(input_value, ensure_ascii=False, separators=(",", ":")),
        "text": {"format": {"type": "json_schema", "name": "nova_v1", "strict": True,
                             "schema": response_schema(schema, bindings)}},
    }


def interpret(message: str, *, client: Any, **context: Any) -> Mapping[str, Any]:
    """Call only an injected client; this prototype has no provider construction or guard bypass."""
    response = client.responses.create(**build_request(message, **context))
    raw = getattr(response, "output_text", None)
    if not isinstance(raw, str):
        raise ValueError("Nova response has no output text")
    parsed = json.loads(raw)
    return lower(parsed, context["bindings"], context["schema"], context["luna"])


def _parse_fact(value: str, bindings: Sequence[Mapping[str, Any]]) -> tuple[str, tuple[LoweredReference, ...]]:
    ids = set(_ref_ids(bindings))
    by_id = {str(row.get("ref", f"r{i}")): row for i, row in enumerate(bindings)}
    out: list[str] = []
    refs: list[LoweredReference] = []
    i = 0
    while i < len(value):
        if value.startswith("{{", i):
            out.append("{"); i += 2; continue
        if value.startswith("}}", i):
            out.append("}"); i += 2; continue
        if value.startswith("{r", i):
            match = _REF_TOKEN.match(value, i)
            if match:
                local_id = match.group(1)
                if local_id not in ids:
                    raise ValueError("fact references an unknown local binding")
                cursor, visible = match.end(), []
                while cursor < len(value):
                    char = value[cursor]
                    if char == "\\":
                        cursor += 1
                        if cursor >= len(value) or value[cursor] not in "\\|}":
                            raise ValueError("invalid reference escape")
                        visible.append(value[cursor]); cursor += 1
                    elif char == "}":
                        break
                    else:
                        visible.append(char); cursor += 1
                if cursor >= len(value) or not visible:
                    raise ValueError("unterminated or empty fact reference")
                binding = by_id[local_id]
                if binding.get("kind", "unresolved") in {"unresolved", "ambiguous", "unbound"}:
                    raise ValueError("only supplied existing or proposed bindings can be linked")
                refs.append(LoweredReference(local_id, binding.get("stable_id"), binding.get("kind", "unresolved"), "".join(visible)))
                out.append("{{ref:" + str(len(refs)-1) + "}}")
                i = cursor + 1
                continue
        if value[i] == "\\":
            if i + 1 >= len(value) or value[i+1] not in "\\{}|":
                raise ValueError("invalid literal escape")
            out.append(value[i+1]); i += 2; continue
        out.append(value[i]); i += 1
    return "".join(out), tuple(refs)


def lower(value: Any, bindings: Sequence[Mapping[str, Any]], schema: Mapping[str, Any], luna: Mapping[str, Any]) -> NovaLowering:
    """Parse the closed candidate and lower selectors/properties without execution authority."""
    if not isinstance(value, Mapping) or set(value) != {"actions", "clarification", "explanation"}:
        raise ValueError("invalid Nova envelope")
    if not isinstance(value["actions"], list) or not isinstance(value["explanation"], str):
        raise ValueError("invalid Nova actions or explanation")
    intent = luna.get("intent")
    if intent not in {"READ", "WRITE", "CLARIFY"}:
        raise ValueError("Nova lowering requires a supported Luna intent")
    if intent == "CLARIFY" and value["actions"]:
        raise ValueError("CLARIFY intent cannot lower actions")
    ids = set(_ref_ids(bindings)); lowered = []
    binding_by_id = {str(row.get("ref", f"r{i}")): row for i, row in enumerate(bindings)}
    for action in value["actions"]:
        if not isinstance(action, Mapping):
            raise ValueError("Nova action must be an object")
        kind = action.get("kind")
        expected = ({"kind", "target_ref", "managed_destination", "fact", "properties", "filters"}
                    if kind == "record" else
                    {"kind", "target_ref", "query", "scope", "presentation", "filters", "managed_destination", "fact", "properties"}
                    if kind == "retrieve" else set())
        if not expected or set(action) != expected:
            raise ValueError("Nova action fields do not match its declared kind")
        target_ref = action.get("target_ref")
        if target_ref is not None and target_ref not in ids:
            raise ValueError("Nova action target is not a supplied binding")
        if target_ref is not None and binding_by_id[target_ref].get("kind", "unresolved") in {"unresolved", "ambiguous", "unbound"}:
            raise ValueError("Nova action target is not a usable binding")
        filters = tuple(ContextFilter(f["field"], f["op"], f["value"]) for f in action.get("filters", []))
        validate_context_filters(dict(schema), filters)
        if kind == "record":
            if intent != "WRITE":
                raise ValueError("record action requires Luna WRITE intent")
            if target_ref is None and action.get("managed_destination") is None:
                raise ValueError("record action requires a target or managed destination")
            managed = action.get("managed_destination")
            declared_apps = {row.get("managed_by") for row in schema.get("types", []) if isinstance(row, Mapping)}
            if managed is not None and managed not in declared_apps:
                raise ValueError("record destination is not a declared managed application")
            if target_ref is not None and managed is not None:
                raise ValueError("record target and managed destination are alternate owners")
            if managed == "calendar" and not luna.get("occurred_at"):
                raise ValueError("Calendar record requires Luna's interpreted occurrence date")
            if action.get("filters"):
                raise ValueError("record action cannot carry retrieval filters")
            if action.get("fact") is not None and not isinstance(action["fact"], str):
                raise ValueError("record fact must be text or null")
            if action.get("fact") is not None and not action["fact"].strip():
                raise ValueError("record fact must not be empty")
            template, refs = _parse_fact(action["fact"], bindings) if action.get("fact") is not None else (None, ())
            if any(ref.kind in {"unresolved", "ambiguous", "unbound"} for ref in refs):
                # Keep the reference evidence; the future general binding preflight decides.
                pass
            raw_properties = action.get("properties", [])
            target_type = binding_by_id[target_ref].get("type") or binding_by_id[target_ref].get("proposed_type") if target_ref is not None else None
            props = _validate_property_changes(
                raw_properties, target_type, "amend", build_write_capabilities(dict(schema))
            )
            if action["fact"] is None and not props:
                raise ValueError("record action has no fact or property change")
            lowered.append(LoweredAction(kind, target_ref, None, None, None, template, refs, props, (),
                                         luna.get("occurred_at") if managed == "calendar" else None, None))
        elif kind == "retrieve":
            if action.get("managed_destination") is not None or action.get("fact") is not None or action.get("properties"):
                raise ValueError("retrieve action cannot create or mutate notes")
            query = action.get("query")
            scope = action.get("scope")
            if (not isinstance(query, str) or not query.strip() or scope not in {"one", "collection"}
                    or action.get("presentation") not in {"notes", "answer"}):
                raise ValueError("retrieve action requires query and scope")
            selection = SelectionCriteria(entity=None, query=query, type=None, filters=filters, link_scope=None,
                                          collection_subject="query" if scope == "collection" else None)
            # Existing RetrieveAction has semantic selectors, not a trusted stable-ID anchor.
            # Keep a Core-shaped action only when no supplied binding would be silently ignored.
            core = RetrieveAction(selection, result_shape=scope) if target_ref is None else None
            lowered.append(LoweredAction(kind, target_ref, query, scope, action.get("presentation"), None, (), (), filters, None, core))
        else:
            raise ValueError("unsupported Nova action")
    if value["clarification"] is not None and not isinstance(value["clarification"], str):
        raise ValueError("clarification must be text or null")
    clarification = value["clarification"]
    fact_count = sum(item.kind == "record" and item.fact_template is not None for item in lowered)
    if fact_count > 1:
        raise ValueError("one request may add at most one user fact")
    if clarification is not None and any(item.kind == "record" for item in lowered):
        raise ValueError("clarification cannot accompany a proposed record")
    if clarification is not None and not isinstance(clarification, str):
        raise ValueError("clarification must be text or null")
    return NovaLowering(tuple(lowered), clarification, value["explanation"])
