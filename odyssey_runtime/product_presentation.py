"""Browser product response projection (prototype port of the n8n ``odyssey-online`` code nodes).

This is a faithful port of ``presentProduct``/``detailHelpers`` (Route bounded product result),
``Return product response`` and ``Project saved conversation result`` from
``workflows/odyssey-online.ts``. The JavaScript remains the reference while n8n is the product
edge: ``tests/odyssey_presentation_parity.test.mjs`` runs both on the same inputs and requires
identical JSON. JavaScript semantics that matter for parity (``undefined`` versus ``null``,
truthiness, UTF-16 lengths, strict equality, TypeError on property access of ``null``) are
reproduced explicitly instead of approximated.
"""

from __future__ import annotations

import math
import re
from typing import Any


class _Missing:
    """JavaScript ``undefined``: dropped from JSON objects."""

    def __repr__(self) -> str:
        return "undefined"

    def __bool__(self) -> bool:
        return False


MISSING: Any = _Missing()


class JsTypeError(TypeError):
    """Property access on ``null``/``undefined`` (the n8n node would fail)."""


_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}")
_UNIT_ID = re.compile(r"[0-9]{1,3}")
# String.prototype.trim: WhiteSpace and LineTerminator code points.
_JS_WS = (
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000\ufeff"
)


def _get(value: Any, key: str) -> Any:
    """``value.key``: TypeError on null/undefined, undefined on non-objects."""
    if value is None or value is MISSING:
        raise JsTypeError(key)
    if isinstance(value, dict):
        return value.get(key, MISSING)
    return MISSING


def _opt(value: Any, key: str) -> Any:
    """``value?.key``."""
    if value is None or value is MISSING:
        return MISSING
    return _get(value, key)


def _truthy(value: Any) -> bool:
    if value is MISSING or value is None or value is False or value == "":
        return False
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value != 0 and not (isinstance(value, float) and math.isnan(value))
    return True


def _is_str(value: Any) -> bool:
    return isinstance(value, str)


def _is_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_int(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value) and value.is_integer()


def _js_len(value: str) -> int:
    return len(value.encode("utf-16-le", "surrogatepass")) // 2


def _js_slice(value: str, end: int) -> str:
    units = value.encode("utf-16-le", "surrogatepass")[: end * 2]
    return units.decode("utf-16-le", "surrogatepass")


def _js_trim(value: str) -> str:
    return value.strip(_JS_WS)


def _nonblank(value: Any) -> bool:
    return _is_str(value) and bool(_js_trim(value))


def _eq(left: Any, right: Any) -> bool:
    """JavaScript ``===`` for JSON values."""
    if left is MISSING or right is MISSING:
        return left is right
    if left is None or right is None:
        return left is right
    if isinstance(left, bool) or isinstance(right, bool):
        return isinstance(left, bool) and isinstance(right, bool) and left == right
    if _is_num(left) and _is_num(right):
        return left == right
    if _is_str(left) and _is_str(right):
        return left == right
    return left is right


def _in(value: Any, options: tuple[str, ...]) -> bool:
    return _is_str(value) and value in options


def _unique(items: list[Any]) -> bool:
    """``new Set(items).size === items.length`` (SameValueZero)."""
    seen = set()
    for item in items:
        if isinstance(item, bool):
            key: Any = ("b", item)
        elif _is_num(item):
            key = ("n", "nan" if isinstance(item, float) and math.isnan(item) else float(item))
        elif _is_str(item):
            key = ("s", item)
        elif item is None:
            key = ("null",)
        else:
            key = ("o", id(item))
        if key in seen:
            return False
        seen.add(key)
    return True


def _obj(**fields: Any) -> dict[str, Any]:
    return {key: value for key, value in fields.items() if value is not MISSING}


def _clean(value: Any) -> Any:
    """JSON round trip: drop undefined object members and map undefined array items to null."""
    if isinstance(value, dict):
        return {key: _clean(item) for key, item in value.items() if item is not MISSING}
    if isinstance(value, list):
        return [None if item is MISSING else _clean(item) for item in value]
    return value


# --- detailHelpers ------------------------------------------------------------------------


def _safe_usage(value: Any) -> Any:
    if not isinstance(value, dict):
        return MISSING
    result = {}
    for key in (
        "input_tokens",
        "cached_input_tokens",
        "cache_write_tokens",
        "output_tokens",
        "reasoning_tokens",
    ):
        item = value.get(key, MISSING)
        if item is MISSING or item is None:
            continue
        if not _is_int(item) or item < 0:
            return MISSING
        result[key] = item
    return result


def _safe_ms(value: Any) -> Any:
    return value if _is_num(value) and math.isfinite(value) and value >= 0 else MISSING


def _safe_coverage(value: Any) -> Any:
    if not isinstance(value, dict):
        return MISSING
    fields = ("attributed_ms", "unattributed_ms", "coverage_pct", "overlapping_ms")
    if any(_safe_ms(value.get(key, MISSING)) is MISSING for key in fields):
        return MISSING
    if value["coverage_pct"] > 100:
        return MISSING
    return {key: value[key] for key in fields}


def _safe_spans(value: Any) -> Any:
    if not isinstance(value, list) or len(value) > 128:
        return MISSING
    result = []
    for span in value:
        if (
            not isinstance(span, dict)
            or not _is_str(span.get("name"))
            or _js_len(span["name"]) > 80
            or not _is_str(span.get("outcome"))
            or _js_len(span["outcome"]) > 80
            or _safe_ms(span.get("start_offset_ms", MISSING)) is MISSING
            or _safe_ms(span.get("duration_ms", MISSING)) is MISSING
        ):
            result.append(MISSING)
            continue
        error = span.get("error_category", MISSING)
        if (
            error is not None
            and error is not MISSING
            and (not _is_str(error) or _js_len(error) > 120)
        ):
            result.append(MISSING)
            continue
        result.append(
            {
                "name": span["name"],
                "outcome": span["outcome"],
                "start_offset_ms": span["start_offset_ms"],
                "duration_ms": span["duration_ms"],
                "error_category": None if error is MISSING else error,
            }
        )
    return MISSING if any(item is MISSING for item in result) else result


_INPUT_SIZE_KEYS = frozenset(
    {
        "fixed_instructions_bytes",
        "retrieval_capabilities_bytes",
        "write_capabilities_bytes",
        "recent_context_bytes",
        "luna_rules_examples_bytes",
        "user_request_bytes",
        "structured_output_schema_bytes",
        "request_bytes",
    }
)


def _safe_input_sizes(value: Any) -> Any:
    if not isinstance(value, dict) or len(value) > 12:
        return MISSING
    if any(
        key not in _INPUT_SIZE_KEYS or not _is_int(number) or number < 0
        for key, number in value.items()
    ):
        return MISSING
    return value


def _nullish(value: Any) -> bool:
    return value is None or value is MISSING


def _safe_detail_stage(value: Any, nested: bool = False) -> Any:
    if (
        not isinstance(value, dict)
        or not _is_str(value.get("name"))
        or not _is_str(value.get("outcome"))
    ):
        return MISSING

    def text(key: str, maximum: int) -> Any:
        item = value.get(key, MISSING)
        if _nullish(item):
            return None
        if _is_str(item) and _js_len(item) <= maximum:
            return item
        return MISSING

    def non_negative(key: str) -> Any:
        item = value.get(key, MISSING)
        if _nullish(item):
            return None
        if _is_num(item) and math.isfinite(item) and item >= 0:
            return item
        return MISSING

    duration = non_negative("duration_ms")
    cost = non_negative("estimated_cost_usd")
    model = text("model", 120)
    reasoning = text("reasoning_effort", 120)
    error = text("error_category", 120)
    if (
        _js_len(value["name"]) > 80
        or _js_len(value["outcome"]) > 80
        or MISSING in (model, reasoning, error, duration, cost)
    ):
        return MISSING
    usage = _safe_usage(value.get("usage", MISSING))
    if not _nullish(value.get("usage", MISSING)) and usage is MISSING:
        return MISSING
    if nested:
        calls: Any = []
    elif isinstance(value.get("provider_calls"), list):
        calls = [_safe_detail_stage(call, True) for call in value["provider_calls"]]
    else:
        calls = MISSING
    if calls is MISSING or any(call is MISSING for call in calls) or len(calls) > 32:
        return MISSING
    raw_start = value.get("start_offset_ms", MISSING)
    start = MISSING if _nullish(raw_start) else _safe_ms(raw_start)
    raw_spans = value.get("substeps", MISSING)
    spans = MISSING if raw_spans is MISSING else _safe_spans(raw_spans)
    raw_coverage = value.get("coverage", MISSING)
    coverage = MISSING if _nullish(raw_coverage) else _safe_coverage(raw_coverage)
    raw_sizes = value.get("input_sizes", MISSING)
    sizes = MISSING if _nullish(raw_sizes) else _safe_input_sizes(raw_sizes)
    if (
        (not _nullish(raw_start) and start is MISSING)
        or (raw_spans is not MISSING and spans is MISSING)
        or (not _nullish(raw_coverage) and coverage is MISSING)
        or (not _nullish(raw_sizes) and sizes is MISSING)
    ):
        return MISSING
    result: dict[str, Any] = {
        "name": value["name"],
        "outcome": value["outcome"],
        "duration_ms": duration,
        "model": model,
        "reasoning_effort": reasoning,
        "error_category": error,
        "estimated_cost_usd": cost,
    }
    if usage is not MISSING:
        result["usage"] = usage
    result["provider_calls"] = calls
    if start is not MISSING:
        result["start_offset_ms"] = start
    if spans is not MISSING:
        result["substeps"] = spans
    if coverage is not MISSING:
        result["coverage"] = coverage
    if sizes is not MISSING:
        result["input_sizes"] = sizes
    if nested:
        for key in (
            "validation_stage",
            "validation_code",
            "provider_status",
            "incomplete_reason",
            "parse_status",
            "result_kind",
        ):
            item = text(key, 120)
            if item is MISSING:
                return MISSING
            if item is not None:
                result[key] = item
        for key in ("ordinal", "attempt_count", "output_text_chars", "output_text_bytes"):
            item = value.get(key, MISSING)
            if _nullish(item):
                continue
            if not _is_int(item) or item < 0:
                return MISSING
            result[key] = item
        response_id = text("response_id", 160)
        if response_id is MISSING:
            return MISSING
        if response_id is not None:
            result["response_id"] = response_id
    return result


def _short(item: Any, limit: int = 1000) -> Any:
    return item if _is_str(item) and _js_len(item) <= limit else MISSING


def _rows(value: Any) -> list[Any]:
    """``rows.slice(0, 32).flatMap(row => row && typeof row === 'object' ? [...] : [])``."""
    return [row for row in value[:32] if _truthy(row) and isinstance(row, (dict, list))]


def _pick(row: Any, pairs: tuple[tuple[str, str, int], ...]) -> dict[str, Any]:
    result = {}
    for target, source, limit in pairs:
        item = _short(_get(row, source), limit)
        if _truthy(item):
            result[target] = item
    return result


def _activity_entry(entry: Any) -> Any:
    if not _truthy(entry) or not isinstance(entry, (dict, list)):
        return MISSING
    name = _get(entry, "name")
    if not _is_str(name) or _js_len(name) > 80:
        return MISSING
    outcome = _get(entry, "outcome")
    result: dict[str, Any] = {
        "name": name,
        "outcome": _js_slice(outcome, 40) if _is_str(outcome) else "observed",
    }
    unit_id = _get(entry, "unit_id")
    if _is_str(unit_id) and _UNIT_ID.fullmatch(unit_id):
        result["unit_id"] = unit_id
    summary = _get(entry, "summary")
    source: Any = summary if _truthy(summary) and isinstance(summary, dict) else {}
    field = source.get
    if name == "orfeo" and isinstance(field("units"), list):
        units = []
        for unit in _rows(field("units")):
            item = _pick(unit, (("fact", "fact", 1000), ("instructions", "instructions", 1000)))
            if _is_int(_get(unit, "unit")):
                item["unit"] = _get(unit, "unit")
            item.update(_pick(unit, (("operation", "operation", 40),)))
            units.append(item)
        result["summary"] = {"units": units}
    elif name in ("luna", "hermes") and isinstance(field("references"), list):
        result["summary"] = {
            "references": [
                _pick(row, (("mention", "mention", 300), ("cardinality", "cardinality", 30)))
                for row in _rows(field("references"))
            ]
        }
    elif name == "kronos" and isinstance(field("expressions"), list):
        result["summary"] = {
            "expressions": [
                _pick(
                    row,
                    (
                        ("meaning", "meaning", 300),
                        ("start", "start", 80),
                        ("end", "end", 80),
                        ("precision", "precision", 80),
                    ),
                )
                for row in _rows(field("expressions"))
            ]
        }
    elif name in ("atlas", "atlas_recovery", "atlas_bindings") and isinstance(
        field("references") if _truthy(field("references", MISSING)) else field("bindings"), list
    ):
        references = []
        source_rows = (
            field("references") if _truthy(field("references", MISSING)) else field("bindings")
        )
        for row in _rows(source_rows):
            item = _pick(row, (("mention", "mention", 300),))
            status = _get(row, "status")
            status = status if _truthy(status) else _get(row, "state")
            if _truthy(_short(status, 60)):
                item["status"] = status
            item.update(_pick(row, (("name", "name", 300), ("type", "type", 80))))
            references.append(item)
        result["summary"] = {"references": references}
    elif name == "circe":
        circe: dict[str, Any] = {}
        if isinstance(field("instructions"), list):
            circe["instructions"] = [
                item for item in field("instructions")[:32] if _truthy(_short(item, 1000))
            ]
        if _truthy(_short(field("status", MISSING), 60)):
            circe["status"] = field("status")
        result["summary"] = circe
    elif name == "gaia" and isinstance(field("identities"), list):
        result["summary"] = {
            "identities": [
                _pick(
                    row,
                    (
                        ("decision", "decision", 40),
                        ("name", "name", 300),
                        ("note_type", "note_type", 60),
                    ),
                )
                for row in _rows(field("identities"))
            ]
        }
    elif name == "polaris":
        polaris = {}
        for key, limit in (("destination", 300), ("calendar_date", 80)):
            if _truthy(_short(field(key, MISSING), limit)):
                polaris[key] = field(key)
        result["summary"] = polaris
    elif name == "vesta_properties" and isinstance(field("properties"), list):
        properties = []
        for row in _rows(field("properties")):
            item = _pick(row, (("property", "field", 80),))
            value = _get(row, "value")
            if isinstance(value, (str, bool, int, float, list)):
                item["value"] = value
            properties.append(item)
        result["summary"] = {"properties": properties}
    elif name == "nova_facts" and _truthy(_short(field("fact", MISSING), 1000)):
        result["summary"] = {"fact": field("fact")}
    elif name == "apolo" and _truthy(_short(field("answer", MISSING), 1000)):
        result["summary"] = {"answer": field("answer")}
    explanation = _short(field("explanation", MISSING), 1000)
    if _truthy(explanation):
        result["summary"] = {**result.get("summary", {}), "explanation": explanation}
    return result


def _safe_operational(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or not isinstance(value.get("stages"), list):
        return {"total_duration_ms": None, "stages": []}
    raw_total = value.get("total_duration_ms", MISSING)
    total = (
        None
        if _nullish(raw_total)
        else raw_total
        if _is_num(raw_total) and math.isfinite(raw_total) and raw_total >= 0
        else None
    )
    stages = [stage for stage in map(_safe_detail_stage, value["stages"]) if stage is not MISSING][
        :16
    ]
    raw_coverage = value.get("coverage", MISSING)
    coverage = MISSING if _nullish(raw_coverage) else _safe_coverage(raw_coverage)
    raw_product = value.get("product_execution_duration_ms", MISSING)
    product = MISSING if _nullish(raw_product) else _safe_ms(raw_product)
    raw_queue = value.get("queue_wait_duration_ms", MISSING)
    queue_wait = MISSING if _nullish(raw_queue) else _safe_ms(raw_queue)
    activity = []
    if isinstance(value.get("activity"), list):
        for entry in value["activity"][:96]:
            item = _activity_entry(entry)
            if item is not MISSING:
                activity.append(item)
    result: dict[str, Any] = {"total_duration_ms": total, "stages": stages}
    if activity:
        result["activity"] = activity
    if coverage is not MISSING:
        result["coverage"] = coverage
    if product is not MISSING:
        result["product_execution_duration_ms"] = product
    if queue_wait is not MISSING:
        result["queue_wait_duration_ms"] = queue_wait
    return result


# --- presentProduct -----------------------------------------------------------------------


def _note_ids_ok(note_ids: Any) -> bool:
    return (
        isinstance(note_ids, list)
        and len(note_ids) <= 64
        and _unique(note_ids)
        and all(_is_str(item) and 0 < _js_len(item) <= 128 for item in note_ids)
    )


def _truncation_ok(value: dict[str, Any]) -> bool:
    truncated = value.get("truncated")
    return isinstance(truncated, bool) and truncated == (value["total"] > len(value["note_ids"]))


def _safe_search_snapshot(value: Any) -> bool:
    if not (_truthy(value) and isinstance(value, dict)):
        return False
    query = value.get("query")
    filters = value.get("filters")
    return (
        _eq(value.get("version", MISSING), 1)
        and _is_str(query)
        and 0 < _js_len(query) <= 512
        and isinstance(filters, list)
        and len(filters) <= 16
        and _note_ids_ok(value.get("note_ids"))
        and _is_int(value.get("total"))
        and value["total"] >= len(value["note_ids"])
        and _truncation_ok(value)
        and _is_str(value.get("sort"))
        and _is_str(value.get("ranking_version"))
        and _is_str(value.get("executed_at"))
    )


def _safe_affected_snapshot(value: Any) -> bool:
    if not (_truthy(value) and isinstance(value, dict)):
        return False
    version = value.get("version", MISSING)
    return (
        (_eq(version, 2) or _eq(version, 3))
        and _eq(value.get("kind", MISSING), "affected_notes")
        and _is_str(value.get("executed_at"))
        and _note_ids_ok(value.get("note_ids"))
        and _is_int(value.get("total"))
        and value["total"] >= 1
        and value["total"] >= len(value["note_ids"])
        and _truncation_ok(value)
    )


def _safe_snapshot(value: Any) -> Any:
    return value if _safe_search_snapshot(value) or _safe_affected_snapshot(value) else MISSING


def _request_detail(r: dict[str, Any], request_id: Any) -> Any:
    operational = _get(r, "operational")
    has_operational = _truthy(operational) and isinstance(operational, (dict, list))
    affected = _get(r, "affected_stable_note_ids")
    actions = _get(r, "actions")
    if not (has_operational or isinstance(affected, list) or isinstance(actions, list)):
        return MISSING
    units: list[Any] = []
    if isinstance(actions, list):
        for action in actions:
            action_units = _get(action, "units")
            if not isinstance(action_units, list):
                continue
            for unit in action_units:
                stable = _get(unit, "stable_note_id")
                operation = _get(unit, "operation")
                status = _get(unit, "status")
                units.append(
                    {
                        "stable_note_id": stable
                        if _is_str(stable) and _js_len(stable) <= 128
                        else None,
                        "operation": operation
                        if _is_str(operation) and _js_len(operation) <= 80
                        else None,
                        "status": status
                        if _is_str(status) and _js_len(status) <= 80
                        else "unknown",
                    }
                )
    return {
        "request_id": request_id,
        "operational": _safe_operational(operational)
        if has_operational
        else {"total_duration_ms": None, "stages": []},
        "changes": {
            "affected_stable_note_ids": [
                item for item in affected if _is_str(item) and _js_len(item) <= 128
            ][:64]
            if isinstance(affected, list)
            else [],
            "units": units[:64],
        },
    }


def present_product(r: Any, input_text: Any, request_id: Any) -> dict[str, Any]:
    """Port of ``presentProduct(r, inputText, id)[0].json`` (undefined members still present)."""
    error = {
        "route": "direct",
        "request_id": request_id,
        "status": "failed",
        "kind": "error",
        "message": input_text,
    }
    if not _truthy(request_id) or not _truthy(r) or not _eq(_get(r, "request_id"), request_id):
        return error
    detail = _request_detail(r, request_id)
    thread_mode = _get(r, "thread_mode")
    thread = (
        {"thread_mode": thread_mode}
        if _in(thread_mode, ("READ", "WRITE", "mixed", "unknown"))
        else {}
    )
    raw_outcome = _get(r, "product_outcome")
    outcome = (
        raw_outcome
        if _in(raw_outcome, ("ANSWER", "CLARIFY", "CANNOT_ANSWER", "CANCELLED"))
        else "CANNOT_ANSWER"
    )
    message = _get(r, "message")
    product_reason = _get(r, "product_reason")
    head = {"route": "direct", "request_id": request_id, **thread}
    if _eq(_get(r, "product_control"), "CANCEL"):
        return {
            **head,
            "status": "completed",
            "kind": "acknowledgement",
            "message": input_text,
            "request_detail": detail,
        }
    if outcome == "CANCELLED":
        result = {
            **head,
            "status": "partial" if _eq(_get(r, "status"), "partial") else "cancelled",
            "kind": "cancelled",
            "message": message if _nonblank(message) else "Request cancelled.",
            "request_detail": detail,
            "product_reason": product_reason,
        }
        if _truthy(_get(r, "note_result_snapshot")):
            result["note_result_snapshot"] = _safe_snapshot(_get(r, "note_result_snapshot"))
        return result
    if outcome == "CLARIFY":
        c = _get(r, "clarification")
        raw = _opt(c, "options")
        reference = _get(c, "requested_reference") if isinstance(raw, list) else MISSING
        rich = (
            isinstance(raw, list)
            and len(raw) >= 2
            and _is_str(reference)
            and 0 < _js_len(reference) <= 240
            and all(_clarification_option_ok(option) for option in raw)
            and _unique([_get(option, "id") for option in raw])
        )
        options = (
            [
                {key: _get(option, key) for key in ("id", "label", "note_type", "evidence")}
                for option in raw
            ]
            if rich
            else []
        )
        pending = _opt(c, "pending_record_id")
        continuation = (
            "resume" if rich and _is_str(pending) and _js_len(pending) > 0 else "new_request"
        )
        clarification_id = _opt(c, "request_id")
        clarification: dict[str, Any] = {
            "request_id": clarification_id if _truthy(clarification_id) else request_id
        }
        if rich:
            clarification["requested_reference"] = reference
        clarification["options"] = options
        clarification["continuation"] = continuation
        return {
            **head,
            "status": "needs_attention",
            "kind": "clarification",
            "message": message if _nonblank(message) else input_text,
            "request_detail": detail,
            "clarification": clarification,
            "product_reason": product_reason,
        }
    if outcome == "CANNOT_ANSWER":
        return {
            **head,
            "status": "failed",
            "kind": "cannot_answer",
            "message": message
            if _nonblank(message)
            else product_reason
            if _is_str(product_reason)
            else input_text,
            "request_detail": detail,
        }
    snapshot = _safe_snapshot(_get(r, "note_result_snapshot"))
    raw_intent = _get(r, "presentation_intent")
    intent = raw_intent if _in(raw_intent, ("note_set", "answer_and_note_set")) else "answer"
    if intent != "answer" and snapshot is MISSING:
        return {**error, "request_detail": detail} if _truthy(detail) else error
    if intent == "note_set":
        return {
            **head,
            "status": "completed",
            "kind": "note_set",
            "message": message if _nonblank(message) else input_text,
            "request_detail": detail,
            "note_result_snapshot": snapshot,
        }
    actions = _get(r, "actions")
    actions = actions if isinstance(actions, list) else []
    has_guide = any(
        _eq(_get(action, "kind"), "guide") and _eq(_get(action, "status"), "completed")
        for action in actions
    )
    collections = [
        action
        for action in actions
        if _eq(_opt(_get(action, "collection"), "outcome"), "ANSWERABLE")
    ]
    if collections:
        members: list[Any] = []
        for action in collections:
            raw_members = _get(_get(action, "collection"), "members")
            if isinstance(raw_members, list):
                members.extend(raw_members)
        if (
            not members
            or len(members) > 64
            or any(
                not _truthy(member)
                or not _is_str(_get(member, "value"))
                or not _js_trim(_get(member, "value"))
                or _js_len(_get(member, "value")) > 512
                for member in members
            )
        ):
            return {**error, "request_detail": detail}
        return {
            **head,
            "status": "completed",
            "kind": "answer",
            "message": message
            if has_guide and _nonblank(message)
            else ", ".join(_get(member, "value") for member in members),
            "collection_members": members,
            "request_detail": detail,
        }
    items = []
    for field, mapping in (
        ("items", ("id", "id", "type", "path", "content", "primary_name")),
        (
            "related_items",
            ("id", "source_id", "source_type", "source_path", "content", "source_name"),
        ),
    ):
        for current in actions:
            retrieved = _opt(_get(current, "retrieval"), field)
            if not isinstance(retrieved, list):
                continue
            for raw_item in retrieved:
                if not _truthy(raw_item):
                    items.append(raw_item)
                    continue
                items.append(
                    {
                        target: _get(raw_item, source)
                        for target, source in zip(
                            ("id", "note_id", "type", "path", "content", "name"),
                            mapping,
                            strict=True,
                        )
                    }
                )
    items = [
        item
        for item in items
        if _truthy(item)
        and all(_is_str(item.get(key)) for key in ("id", "note_id", "type", "path", "content"))
    ]
    if items:
        fallback = "\n\n".join(
            text
            for text in (
                "\n".join(
                    part
                    for part in (
                        item["name"] if _is_str(item["name"]) else "",
                        _js_trim(item["content"]),
                    )
                    if part
                )
                for item in items
            )
            if text
        )
        return {
            **head,
            "status": "completed",
            "kind": "answer",
            "message": message if _nonblank(message) else fallback,
            "request_detail": detail,
            "note_result_snapshot": snapshot,
        }
    wrote = any(
        isinstance(_get(action, "units"), list)
        and any(
            _eq(_get(unit, "status"), "completed") or _eq(_get(unit, "status"), "succeeded")
            for unit in _get(action, "units")
        )
        for action in actions
    )
    # An operational reminder applied by Core is a completed effect, not an unanswered request.
    wrote = wrote or any(
        _eq(_get(action, "kind"), "reminder") and _eq(_get(action, "status"), "completed")
        for action in actions
    )
    read_answer = any(_read_answer(action) for action in actions)
    result = {
        **head,
        "status": "completed",
        "kind": "acknowledgement"
        if wrote
        else "answer"
        if has_guide or read_answer
        else "cannot_answer",
        "message": message
        if _nonblank(message)
        else input_text
        if wrote
        else product_reason
        if _is_str(product_reason)
        else input_text,
        "request_detail": detail,
    }
    if _truthy(snapshot):
        result["note_result_snapshot"] = snapshot
    return result


def _clarification_option_ok(option: Any) -> bool:
    if not _truthy(option):
        return False
    option_id = _get(option, "id")
    label = _get(option, "label")
    note_type = _get(option, "note_type")
    evidence = _get(option, "evidence")
    return (
        _is_str(option_id)
        and bool(_SAFE_ID.fullmatch(option_id))
        and _is_str(label)
        and 0 < _js_len(label) <= 160
        and _is_str(note_type)
        and 0 < _js_len(note_type) <= 80
        and _is_str(evidence)
        and 0 < _js_len(evidence) <= 320
    )


def _read_answer(action: Any) -> bool:
    if not (_eq(_get(action, "kind"), "retrieve") and _eq(_get(action, "status"), "completed")):
        return False
    apolo = _get(action, "apolo")
    if not _eq(_opt(apolo, "status"), "resolved"):
        return False
    answer = _get(apolo, "answer")
    return _is_str(answer) and bool(_js_trim(answer))


def _with_delivery_extras(response: dict[str, Any], source: Any) -> dict[str, Any]:
    speaker = _get(source, "speaker_id")
    if _is_str(speaker) and _eq(response.get("message", MISSING), _get(source, "message")):
        response["speaker_id"] = speaker
    feedback = _get(source, "feedback_report")
    if _is_str(feedback) and _js_len(feedback) <= 8192:
        response["feedback_report"] = feedback
    presentations = _get(source, "presentations")
    if isinstance(presentations, list):
        response["presentations"] = presentations
    return response


def route_product_result(r: Any, user_request: Any, request_id: Any) -> dict[str, Any]:
    """Port of ``Route bounded product result`` (before JSON cleaning)."""
    input_text = user_request if _is_str(user_request) else ""
    return _with_delivery_extras(present_product(r, input_text, request_id), r)


def browser_product_response(routed: dict[str, Any]) -> dict[str, Any]:
    """Port of ``Return product response``: the JSON the browser receives."""
    get = routed.get
    result: dict[str, Any] = _obj(
        request_id=get("request_id", MISSING),
        status=get("status", MISSING),
        kind=get("kind", MISSING),
        message=get("message", MISSING),
        request_detail=get("request_detail", MISSING),
    )
    if _is_str(get("speaker_id")):
        result["speaker_id"] = routed["speaker_id"]
    if _is_str(get("feedback_report")):
        result["feedback_report"] = routed["feedback_report"]
    if isinstance(get("presentations"), list):
        result["presentations"] = routed["presentations"]
    if _in(get("thread_mode"), ("READ", "WRITE", "mixed", "unknown")):
        result["thread_mode"] = routed["thread_mode"]
    for key in ("product_reason", "note_result_snapshot", "collection_members", "clarification"):
        if _truthy(get(key, MISSING)):
            result[key] = routed[key]
    return _clean(result)


def project_conversation(value: Any) -> Any:
    """Port of ``Project saved conversation result`` followed by the ``body || json`` response."""
    body = _get(value, "body")
    payload = body if _truthy(body) else value
    turns = _get(payload, "turns")
    if not isinstance(turns, list):
        return _respond_body(payload)
    projected = []
    for turn in turns:
        if turn is None or turn is MISSING:
            raise JsTypeError("turn")
        public_turn = (
            {key: item for key, item in turn.items() if key != "delivery_result"}
            if isinstance(turn, dict)
            else {}
        )
        delivery = _get(turn, "delivery_result")
        if not _truthy(delivery):
            projected.append(public_turn)
            continue
        saved = present_product(
            delivery, public_turn.get("text", MISSING), public_turn.get("request_id", MISSING)
        )
        saved = {key: item for key, item in saved.items() if key != "route"}
        projected.append({**public_turn, "saved_result": _with_delivery_extras(saved, delivery)})
    return _respond_body({**payload, "turns": projected})


def _respond_body(value: Any) -> Any:
    """respondToWebhook answers ``$json.body || $json``."""
    body = _get(value, "body")
    return _clean(body if _truthy(body) else value)


def clean(value: Any) -> Any:
    """Public JSON cleaning for routed results that are persisted before delivery."""
    return _clean(value)
