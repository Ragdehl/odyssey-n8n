"""Serialize typed Odyssey application evidence for external callers."""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from typing import Any

from odyssey_core.application import (
    ActionResult,
    ActionStatus,
    ApplicationResult,
    ApplicationStatus,
    UnitResult,
)
from odyssey_core.observability import (
    OperationalDecision,
    OperationalEvidence,
    OperationalSpan,
    ProviderCallEvidence,
    reconcile_duration,
)
from odyssey_core.semantic_sets import IdentitySetMember, SemanticSetOutcome

from .delivery_results import LocalDeliveryResultStore


def _span_response(span: OperationalSpan) -> dict[str, Any]:
    """Serialize one content-free timed child interval."""
    return {
        "name": span.name,
        "outcome": span.outcome.value,
        "start_offset_ms": span.start_offset_ms,
        "duration_ms": span.duration_ms,
        "error_category": span.error_category,
    }


def _coverage_response(
    total: float | None, intervals: list[tuple[float, float]]
) -> dict[str, float] | None:
    """Return a safe interval-union summary or explicit unavailable timing."""
    if total is None:
        return None
    coverage = reconcile_duration(total, tuple(intervals))
    return (
        None
        if coverage is None
        else {
            "attributed_ms": coverage.attributed_ms,
            "unattributed_ms": coverage.unattributed_ms,
            "coverage_pct": coverage.coverage_pct,
            "overlapping_ms": coverage.overlapping_ms,
        }
    )


def _call_response(call: ProviderCallEvidence) -> dict[str, Any]:
    """Keep every provider attempt and its timed phases in the existing call record."""
    result: dict[str, Any] = {
        "name": call.name,
        "outcome": call.outcome.value,
        "duration_ms": call.duration_ms,
        "model": call.model,
        "reasoning_effort": call.reasoning_effort,
        "usage": call.usage,
        "error_category": call.error_category,
        "validation_stage": call.validation_stage,
        "validation_code": call.validation_code,
        "attempt_count": call.attempt_count,
        "response_id": call.response_id,
        "provider_status": call.provider_status,
        "incomplete_reason": call.incomplete_reason,
        "output_text_chars": call.output_text_chars,
        "output_text_bytes": call.output_text_bytes,
        "parse_status": call.parse_status,
        "result_kind": call.result_kind,
        "result_counts": call.result_counts,
        "result_metadata": call.result_metadata,
    }
    if call.start_offset_ms is not None:
        result["start_offset_ms"] = call.start_offset_ms
    if call.ordinal is not None:
        result["ordinal"] = call.ordinal
    if call.input_sizes is not None:
        result["input_sizes"] = call.input_sizes
    if call.substeps:
        result["substeps"] = [_span_response(span) for span in call.substeps]
        result["coverage"] = _coverage_response(
            call.duration_ms,
            [(span.start_offset_ms, span.duration_ms) for span in call.substeps],
        )
    return result


def _stage_response(stage: Any) -> dict[str, Any]:
    """Serialize one stage and reconcile only child intervals with known offsets."""
    response: dict[str, Any] = {
        "name": stage.name,
        "outcome": stage.outcome.value,
        "duration_ms": stage.duration_ms,
        "model": stage.model,
        "reasoning_effort": stage.reasoning_effort,
        "usage": stage.usage,
        "estimated_cost_usd": stage.estimated_cost_usd,
        "error_category": stage.error_category,
        "provider_calls": [_call_response(call) for call in stage.provider_calls],
    }
    if stage.start_offset_ms is not None:
        response["start_offset_ms"] = stage.start_offset_ms
    if stage.substeps:
        response["substeps"] = [_span_response(span) for span in stage.substeps]
    intervals = [(span.start_offset_ms, span.duration_ms) for span in stage.substeps]
    intervals += [
        (call.start_offset_ms, call.duration_ms)
        for call in stage.provider_calls
        if call.start_offset_ms is not None and call.duration_ms is not None
    ]
    if intervals and not any(
        call.duration_ms is not None and call.start_offset_ms is None
        for call in stage.provider_calls
    ):
        response["coverage"] = _coverage_response(stage.duration_ms, intervals)
    return response


def _decision_response(decision: OperationalDecision) -> dict[str, Any]:
    """Serialize the typed decision allowlist, never arbitrary runtime objects."""
    return {
        "stage": decision.stage,
        "decision": decision.decision,
        "outcome": decision.outcome,
        "reason_code": decision.reason_code,
        "action_index": decision.action_index,
        "unit_index": decision.unit_index,
        "counts": dict(decision.counts),
        "attributes": dict(decision.attributes),
        "details": dict(decision.details),
    }


def operational_to_response(
    evidence: OperationalEvidence, request_id: str | None = None
) -> dict[str, Any]:
    """Project one bounded timed hierarchy for Chat or Notes without payload content."""
    operational: dict[str, Any] = {
        "total_duration_ms": evidence.total_duration_ms,
        "stages": [_stage_response(stage) for stage in evidence.stages],
    }
    activity = diagnostic_trace_to_activity(evidence.diagnostic_trace)
    if activity:
        operational["activity"] = activity
    if evidence.decisions:
        operational["decisions"] = [_decision_response(item) for item in evidence.decisions]
    if request_id is not None:
        operational["request_id"] = request_id
        for stage in operational["stages"]:
            stage["request_id"] = request_id
            for call in stage["provider_calls"]:
                call["request_id"] = request_id
        for decision in operational.get("decisions", ()):
            decision["request_id"] = request_id
    measured_stages = [stage for stage in evidence.stages if stage.duration_ms is not None]
    if measured_stages and all(stage.start_offset_ms is not None for stage in measured_stages):
        operational["coverage"] = _coverage_response(
            evidence.total_duration_ms,
            [(stage.start_offset_ms, stage.duration_ms) for stage in measured_stages],
        )
    return operational


def diagnostic_trace_to_activity(
    trace: object, *, include_adapter: bool = True
) -> list[dict[str, Any]]:
    """Project observed structured results for the opted-in DEV message journey."""
    if (
        os.environ.get("ODYSSEY_OBSERVABILITY_MODE", "").strip().lower() != "deep"
        or os.environ.get("ODYSSEY_ACTOR", "") != "odyssey-dev"
    ):
        return []
    if not isinstance(trace, Mapping):
        return []

    def short(value: object, limit: int = 800) -> str | None:
        if not isinstance(value, str) or not value:
            return None
        if re.fullmatch(r"(?:[0-9a-f]{8}-[0-9a-f-]{27}|[0-9a-f]{24,}|r\d+)", value, re.IGNORECASE):
            return None
        return value[:limit]

    def rows(value: object, fields: tuple[str, ...]) -> list[dict[str, Any]]:
        if not isinstance(value, list):
            return []
        projected = []
        for row in value[:32]:
            if not isinstance(row, Mapping):
                continue
            item = {
                key: row[key]
                for key in fields
                if key in row
                and isinstance(row[key], (str, int, float, bool, list, dict, type(None)))
            }
            if item:
                projected.append(item)
        return projected

    def summary_with_explanation(summary: dict[str, Any], output: object) -> dict[str, Any]:
        if isinstance(output, Mapping):
            explanation = short(output.get("explanation"), 1000)
            if explanation is not None:
                summary["explanation"] = explanation
        return summary

    activity: list[dict[str, Any]] = []
    trace_stages = trace.get("stages", ())
    orfeo_units: list[Mapping[str, Any]] = []
    deferred_hermes: list[dict[str, Any]] = []
    projected_hermes = False
    if isinstance(trace_stages, list):
        for event in trace_stages:
            if not isinstance(event, Mapping):
                continue
            evidence = event.get("evidence")
            output = evidence.get("output") if isinstance(evidence, Mapping) else None
            stage = event.get("stage")
            outcome = event.get("outcome") if isinstance(event.get("outcome"), str) else "observed"
            if stage == "orfeo" and isinstance(output, Mapping):
                decision = output.get("decision", output)
                units = decision.get("units") if isinstance(decision, Mapping) else None
                if isinstance(units, list):
                    orfeo_units = [row for row in units if isinstance(row, Mapping)]
                    projected = []
                    operations = (
                        decision.get("operations", ()) if isinstance(decision, Mapping) else ()
                    )
                    operation_by_index = (
                        {
                            row.get("unit_index"): row.get("operation")
                            for row in operations
                            if isinstance(row, Mapping)
                        }
                        if isinstance(operations, list)
                        else {}
                    )
                    for index, row in enumerate(units[:32]):
                        if not isinstance(row, Mapping):
                            continue
                        item = {
                            key: short(row.get(key), 1000)
                            for key in ("fact", "instructions")
                            if isinstance(row.get(key), str) and row.get(key)
                        }
                        item["unit"] = index + 1
                        operation = operation_by_index.get(index)
                        if isinstance(operation, str):
                            item["operation"] = operation
                        if item:
                            projected.append(item)
                    activity.append(
                        {
                            "name": "orfeo",
                            "outcome": outcome,
                            "summary": summary_with_explanation({"units": projected}, decision),
                        }
                    )
            elif stage in {"luna", "hermes"} and isinstance(output, Mapping):
                references = rows(output.get("references"), ("mention", "cardinality"))
                deferred_hermes.append(
                    {"name": "hermes", "outcome": outcome, "summary": {"references": references}}
                )
            elif stage == "hermes.projection" and isinstance(evidence, Mapping):
                provider_output = evidence.get("provider_output")
                projected = evidence.get("projected_output")
                source_unit = evidence.get("orfeo_unit")
                unit_id = next(
                    (str(index) for index, row in enumerate(orfeo_units) if row == source_unit),
                    None,
                )
                references = (
                    rows(provider_output.get("references"), ("mention", "cardinality"))
                    if isinstance(provider_output, Mapping)
                    else []
                )
                projected_hermes = True
                activity.append(
                    {
                        "name": "hermes",
                        "outcome": outcome,
                        "summary": summary_with_explanation(
                            {"references": references},
                            provider_output if isinstance(provider_output, Mapping) else projected,
                        ),
                        **({"unit_id": unit_id} if unit_id is not None else {}),
                    }
                )
            elif stage == "kronos" and isinstance(output, Mapping):
                expressions = []
                for expression in (
                    output.get("expressions", ())[:32]
                    if isinstance(output.get("expressions"), list)
                    else ()
                ):
                    if not isinstance(expression, Mapping):
                        continue
                    normalized = expression.get("normalized")
                    expressions.append(
                        {
                            key: value
                            for key, value in {
                                "meaning": short(expression.get("meaning"), 300),
                                "start": short(normalized.get("start"), 80)
                                if isinstance(normalized, Mapping)
                                else None,
                                "end": short(normalized.get("end"), 80)
                                if isinstance(normalized, Mapping)
                                else None,
                                "precision": short(expression.get("precision"), 80),
                            }.items()
                            if value is not None
                        }
                    )
                activity.append(
                    {
                        "name": "kronos",
                        "outcome": outcome,
                        "summary": summary_with_explanation({"expressions": expressions}, output),
                    }
                )
            elif stage == "atlas.internal" and isinstance(output, Mapping):
                inputs = evidence.get("input") if isinstance(evidence, Mapping) else None
                preparation = (
                    inputs[1]
                    if isinstance(inputs, list)
                    and len(inputs) > 1
                    and isinstance(inputs[1], Mapping)
                    else {}
                )
                hermes = preparation.get("luna") if isinstance(preparation, Mapping) else None
                hermes_refs = hermes.get("references", ()) if isinstance(hermes, Mapping) else ()
                references = []
                for row in (
                    output.get("reference_results", ())[:32]
                    if isinstance(output.get("reference_results"), list)
                    else ()
                ):
                    if not isinstance(row, Mapping):
                        continue
                    ref = row.get("ref")
                    mention = None
                    if isinstance(ref, str) and re.fullmatch(r"r\d+", ref):
                        index = int(ref[1:])
                        if index < len(hermes_refs) and isinstance(hermes_refs[index], Mapping):
                            mention = short(hermes_refs[index].get("mention"), 300)
                    references.append(
                        {
                            key: value
                            for key, value in {
                                "mention": mention,
                                "status": short(row.get("status"), 60),
                            }.items()
                            if value is not None
                        }
                    )
                activity.append(
                    {
                        "name": "atlas",
                        "outcome": outcome,
                        "summary": summary_with_explanation({"references": references}, output),
                    }
                )
            elif stage == "circe" and isinstance(output, Mapping):
                inputs = evidence.get("input") if isinstance(evidence, Mapping) else None
                source_unit = (
                    inputs[0]
                    if isinstance(inputs, list) and inputs and isinstance(inputs[0], Mapping)
                    else None
                )
                unit_id = next(
                    (str(index) for index, row in enumerate(orfeo_units) if row == source_unit),
                    None,
                )
                instructions = output.get("instructions")
                summary = (
                    {
                        "instructions": [
                            short(item, 1000) for item in instructions[:32] if isinstance(item, str)
                        ]
                    }
                    if isinstance(instructions, list)
                    else {}
                )
                if output.get("status"):
                    summary["status"] = short(output.get("status"), 60)
                activity.append(
                    {
                        "name": "circe",
                        "outcome": outcome,
                        "summary": summary_with_explanation(summary, output),
                        **({"unit_id": unit_id} if unit_id is not None else {}),
                    }
                )
            elif stage == "polaris" and isinstance(output, Mapping):
                inputs = evidence.get("input") if isinstance(evidence, Mapping) else None
                mentions = _trace_hermes_references(inputs)
                destination = output.get("destination")
                if isinstance(destination, str):
                    match = re.fullmatch(r"r(\d+)", destination)
                    if match:
                        index = int(match.group(1))
                        destination = (
                            mentions[index].get("mention") if index < len(mentions) else None
                        )
                    elif re.search(r"[0-9a-f]{16,}", destination, re.IGNORECASE):
                        destination = None
                summary = {
                    key: value
                    for key, value in {
                        "destination": short(destination, 300)
                        if isinstance(destination, str)
                        else None,
                        "calendar_date": short(output.get("calendar_date"), 80),
                    }.items()
                    if value is not None
                }
                activity.append(
                    {
                        "name": "polaris",
                        "outcome": outcome,
                        "summary": summary_with_explanation(summary, output),
                    }
                )

    if not projected_hermes:
        activity.extend(deferred_hermes)
    has_hermes = any(item.get("name") == "hermes" for item in activity)
    has_kronos = any(item.get("name") == "kronos" for item in activity)
    if not has_hermes or not has_kronos:
        for event in trace_stages if isinstance(trace_stages, list) else ():
            if not isinstance(event, Mapping) or event.get("stage") != "atlas":
                continue
            evidence = event.get("evidence")
            inputs = evidence.get("input") if isinstance(evidence, Mapping) else None
            source = (
                next(
                    (item for item in inputs if isinstance(item, Mapping) and "luna" in item), None
                )
                if isinstance(inputs, list)
                else None
            )
            if not isinstance(source, Mapping):
                continue
            if not has_hermes and isinstance(source.get("luna"), Mapping):
                references = rows(source["luna"].get("references"), ("mention", "cardinality"))
                activity.append(
                    {"name": "hermes", "outcome": "observed", "summary": {"references": references}}
                )
                has_hermes = True
            if not has_kronos and isinstance(source.get("kronos"), Mapping):
                expressions = []
                for expression in (
                    source["kronos"].get("expressions", ())[:32]
                    if isinstance(source["kronos"].get("expressions"), list)
                    else ()
                ):
                    if not isinstance(expression, Mapping):
                        continue
                    normalized = expression.get("normalized")
                    expressions.append(
                        {
                            key: value
                            for key, value in {
                                "meaning": short(expression.get("meaning"), 300),
                                "start": short(normalized.get("start"), 80)
                                if isinstance(normalized, Mapping)
                                else None,
                                "end": short(normalized.get("end"), 80)
                                if isinstance(normalized, Mapping)
                                else None,
                                "precision": short(expression.get("precision"), 80),
                            }.items()
                            if value is not None
                        }
                    )
                activity.append(
                    {
                        "name": "kronos",
                        "outcome": "observed",
                        "summary": {"expressions": expressions},
                    }
                )
                has_kronos = True
            if has_hermes and has_kronos:
                break

    adapter = trace.get("adapter") if include_adapter else None
    calls = adapter.get("provider_calls", ()) if isinstance(adapter, Mapping) else ()
    if isinstance(calls, list):
        for call in calls[:32]:
            if not isinstance(call, Mapping) or not isinstance(call.get("name"), str):
                continue
            name = call["name"]
            output = call.get("parsed_output")
            summary: dict[str, Any] = {}
            if isinstance(output, Mapping):
                if name == "atlas_recovery":
                    payload = call.get("input")
                    hermes_refs = _trace_hermes_references(payload)
                    references = []
                    for row in (
                        output.get("reference_results", ())[:32]
                        if isinstance(output.get("reference_results"), list)
                        else ()
                    ):
                        if not isinstance(row, Mapping):
                            continue
                        ref = row.get("ref")
                        mention = None
                        if isinstance(ref, str) and re.fullmatch(r"r\d+", ref):
                            index = int(ref[1:])
                            if index < len(hermes_refs):
                                mention = short(hermes_refs[index].get("mention"), 300)
                        references.append(
                            {
                                key: value
                                for key, value in {
                                    "mention": mention,
                                    "status": short(row.get("status"), 60),
                                }.items()
                                if value is not None
                            }
                        )
                    summary = {"references": references}
                elif name == "gaia":
                    summary = {
                        "identities": rows(
                            output.get("decisions"), ("decision", "name", "note_type")
                        )
                    }
                elif name == "polaris":
                    payload = call.get("input")
                    mentions = _trace_hermes_references(payload)
                    destination = output.get("destination")
                    if isinstance(destination, str):
                        match = re.fullmatch(r"r(\d+)", destination)
                        if match:
                            index = int(match.group(1))
                            destination = (
                                mentions[index].get("mention") if index < len(mentions) else None
                            )
                        elif re.search(r"[0-9a-f]{16,}", destination, re.IGNORECASE):
                            destination = None
                    summary = {
                        key: value
                        for key, value in {
                            "destination": short(destination, 300)
                            if isinstance(destination, str)
                            else None,
                            "calendar_date": short(output.get("calendar_date"), 80),
                        }.items()
                        if value is not None
                    }
                elif name == "vesta_properties":
                    properties = rows(output.get("properties"), ("field", "value"))
                    summary = {
                        "properties": [
                            {
                                key: value
                                for key, value in {
                                    "property": short(row.get("field"), 120),
                                    "value": row.get("value"),
                                }.items()
                                if value is not None
                            }
                            for row in properties
                        ]
                    }
                elif name == "nova_facts":
                    fact = output.get("fact")
                    text = fact.get("text") if isinstance(fact, Mapping) else None
                    if isinstance(text, str):
                        references = _trace_hermes_references(call.get("input"))
                        for index, reference in enumerate(references):
                            mention = reference.get("mention")
                            if isinstance(mention, str):
                                text = re.sub(
                                    rf"(?<![A-Za-z0-9_])r{index}(?![A-Za-z0-9_])",
                                    lambda _match, mention=mention: mention,
                                    text,
                                )
                        text = re.sub(r"\[\[([^\]]+)\]\]", r"\1", text)
                        text = re.sub(r"(?<![A-Za-z0-9_])r\d+(?![A-Za-z0-9_])", "", text)
                        text = re.sub(r"\b[0-9a-f]{24,}\b", "", text, flags=re.IGNORECASE)
                    summary = (
                        {"fact": short(text, 1000)}
                        if isinstance(text, str) and text.strip()
                        else {}
                    )
                elif name == "apolo":
                    answer = short(output.get("answer"), 1000)
                    summary = {"answer": answer} if answer is not None else {}
            if name.startswith("single_agent.") and isinstance(call.get("round"), int):
                # One round of the single agent: its number and the tools it used, by name.
                summary["round"] = call["round"]
                tools = call.get("tools")
                if isinstance(tools, list):
                    summary["tools"] = [
                        tool["name"]
                        for tool in tools[:16]
                        if isinstance(tool, Mapping) and isinstance(tool.get("name"), str)
                    ]
            summary_with_explanation(summary, output)
            activity.append(
                {
                    "name": name,
                    "outcome": call.get("outcome")
                    if isinstance(call.get("outcome"), str)
                    else "observed",
                    **({"summary": summary} if summary else {}),
                }
            )

    return activity


def _trace_hermes_references(value: object) -> list[Mapping[str, Any]]:
    """Find only a same-call Hermes reference list carried in the Atlas input payload."""
    pending = [value]
    while pending:
        current = pending.pop()
        if isinstance(current, Mapping):
            references = current.get("references")
            if (
                isinstance(references, list)
                and references
                and all(
                    isinstance(row, Mapping) and isinstance(row.get("mention"), str)
                    for row in references
                )
            ):
                return references
            pending.extend(current.values())
        elif isinstance(current, (list, tuple)):
            pending.extend(current)
    return []


def application_result_to_response(result: ApplicationResult) -> dict[str, Any]:
    """Project an ApplicationResult into safe JSON-compatible public evidence.

    Args:
        result: Typed result returned by odyssey_core.execute_request.

    Returns:
        Stable response containing status, action evidence, affected note IDs, pending work,
        and bounded Git history. Provider payloads, prompts, exceptions, and hidden reasoning
        are never copied into the response.

    Raises:
        TypeError: If result is not an ApplicationResult.
    """
    if not isinstance(result, ApplicationResult):
        raise TypeError("runtime executor must return ApplicationResult")
    product_outcome, product_reason = _product_outcome(result)
    response = {
        "request_id": result.request_id,
        "status": result.status.value,
        "product_outcome": product_outcome,
        "product_reason": product_reason,
        "planning_error": result.planning_error,
        "clarification_code": result.clarification_code,
        "presentation_intent": result.presentation_intent,
        "note_result_snapshot": (
            dict(result.note_result_snapshot) if result.note_result_snapshot is not None else None
        ),
        "affected_stable_note_ids": list(result.affected_stable_note_ids),
        "actions": [_serialize_action(action) for action in result.action_results],
        "pending_work": {
            "required": result.pending_work.required,
            "persisted": result.pending_work.persisted,
            "record_id": result.pending_work.record_id,
            "error": result.pending_work.error,
        },
        "history": {
            "status": result.history.status.value,
            "commit_sha": result.history.commit_sha,
            "reason": result.history.reason,
        },
        "operational": operational_to_response(result.operational, result.request_id),
    }
    if result.message is not None:
        response["message"] = result.message
        if result.speaker_id is not None:
            response["speaker_id"] = result.speaker_id
    if result.feedback_report is not None:
        response["feedback_report"] = result.feedback_report
    if (
        result.message is None
        and result.action_results
        and all(action.apolo is not None for action in result.action_results)
        and all(
            any(
                isinstance(action.apolo.get(key), str) and action.apolo[key].strip()
                for key in ("answer", "success_message")
            )
            for action in result.action_results
        )
    ):
        response["message"] = "\n\n".join(
            action.apolo.get("answer", action.apolo.get("success_message", ""))
            for action in result.action_results
        )
        sources = {action.apolo.get("source", "apolo") for action in result.action_results}
        if sources == {"apolo"}:
            response["speaker_id"] = "apolo"
        elif sources == {"atlas"}:
            response["speaker_id"] = "atlas"
    elif result.message is None and result.no_op_message is not None:
        response["message"] = result.no_op_message
    elif result.message is None and result.clarification_message is not None:
        response["message"] = result.clarification_message
        if result.speaker_id is not None:
            response["speaker_id"] = result.speaker_id
    operational = response["operational"]
    if operational.get("decisions"):
        # Use the receipt store's actual envelope and indentation so optional observability
        # cannot make an otherwise deliverable business response fail replay persistence.
        if not LocalDeliveryResultStore.response_fits_record(result.request_id, response):
            operational.pop("decisions", None)
    return response


def _product_outcome(result: ApplicationResult) -> tuple[str, str | None]:
    """Reduce internal execution outcomes to the three user-facing decisions."""
    if result.clarification_code == "UNREPRESENTABLE_REQUEST":
        return "CANNOT_ANSWER", result.clarification_code
    if result.clarification_code is not None:
        return "CLARIFY", result.clarification_code
    for action in result.action_results:
        collection = action.semantic_set
        if collection is not None:
            if collection.outcome in {
                SemanticSetOutcome.AMBIGUOUS_REFERENCE,
                SemanticSetOutcome.AMBIGUOUS_SET_SCOPE,
            }:
                return "CLARIFY", collection.outcome.value
            if collection.outcome is not SemanticSetOutcome.ANSWERABLE:
                return "CANNOT_ANSWER", collection.outcome.value
        if action.kind == "write" and (
            action.reason == "ambiguous_existing_target"
            or any(
                unit.reason
                in {
                    "ambiguous_existing_target",
                    "ambiguous_existing_reference",
                }
                for unit in action.unit_results
            )
        ):
            # A singular mutation cannot proceed while its target identity is ambiguous. Surface
            # the unresolved choice so the user can disambiguate before any write is attempted.
            return "CLARIFY", "AMBIGUOUS_REFERENCE"
        if action.reason in {
            "relational_evidence_ambiguous",
            "relational_singular_ambiguous",
        }:
            return "CLARIFY", "AMBIGUOUS_REFERENCE"
    if result.status is not ApplicationStatus.COMPLETED:
        if _planner_validation_abstention(result):
            return "CANNOT_ANSWER", "UNREPRESENTABLE_REQUEST"
        return (
            "CANNOT_ANSWER",
            "OPERATIONAL_FAILURE"
            if result.status is ApplicationStatus.FAILED
            else "INCOMPLETE_EVIDENCE",
        )
    for action in result.action_results:
        if action.status is not ActionStatus.COMPLETED:
            return "CANNOT_ANSWER", "INCOMPLETE_EVIDENCE"
        if (
            result.presentation_intent != "note_set"
            and action.retrieval is not None
            and not (action.retrieval.items or action.retrieval.related_items)
            and not (
                isinstance(action.apolo, Mapping)
                and action.apolo.get("source") == "atlas"
                and action.apolo.get("status") in {"resolved", "empty"}
                and isinstance(action.apolo.get("answer"), str)
                and action.apolo["answer"].strip()
            )
        ):
            return "CANNOT_ANSWER", "NO_RELEVANT_EVIDENCE"
        if (
            result.presentation_intent == "answer"
            and isinstance(action.apolo, Mapping)
            and action.apolo.get("source") == "atlas"
            and not (isinstance(action.apolo.get("answer"), str) and action.apolo["answer"].strip())
        ):
            # An Atlas READ that states no answer is not an answer, whatever evidence it read
            # (REG-READ-R15, 23/12/2026): never an empty bubble presented as ANSWER.
            return "CANNOT_ANSWER", "INCOMPLETE_EVIDENCE"
    if result.presentation_intent != "answer":
        if result.note_result_snapshot is None:
            return "CANNOT_ANSWER", "INCOMPLETE_EVIDENCE"
        if result.note_result_snapshot.get("total") == 0:
            return "CANNOT_ANSWER", "NO_RELEVANT_EVIDENCE"
    return "ANSWER", None


def _planner_validation_abstention(result: ApplicationResult) -> bool:
    """Recognize only an all-local-validation planner rejection as a safe non-answer.

    Provider, transport, and other operational failures remain operational failures. A rejected
    structured plan has no executable actions, so this projection can safely tell the user that
    Odyssey could not complete the request without implying that a write occurred.
    """
    if result.action_results or not result.operational.stages:
        return False
    planner_stages = [stage for stage in result.operational.stages if stage.name == "planner"]
    if len(planner_stages) != 1 or planner_stages[0].outcome.value != "failed":
        return False
    calls = planner_stages[0].provider_calls
    return bool(calls) and all(
        call.outcome.value == "failed"
        and call.error_category == "LocalPlannerValidationError"
        and isinstance(call.validation_stage, str)
        and bool(call.validation_stage)
        and isinstance(call.validation_code, str)
        and bool(call.validation_code)
        for call in calls
    )


def _serialize_action(action: ActionResult) -> dict[str, Any]:
    """Serialize one action while retaining only caller-useful semantic evidence."""
    serialized: dict[str, Any] = {
        "action_index": action.action_index,
        "kind": action.kind,
        "status": action.status.value,
        "reason": action.reason,
        "candidate_note_ids": list(action.candidate_note_ids),
        "units": [_serialize_unit(unit) for unit in action.unit_results],
    }
    if action.apolo is not None:
        serialized["apolo"] = dict(action.apolo)
    if action.retrieval is not None:
        serialized["retrieval"] = {
            "query": action.retrieval.query,
            "items": [
                {
                    "id": item.id,
                    "path": item.path,
                    "primary_name": item.primary_name,
                    "type": item.type,
                    "tags": list(item.tags),
                    "metadata": dict(item.metadata),
                    "content": item.content,
                    "similarity": item.similarity,
                }
                for item in action.retrieval.items
            ],
            "related_items": [
                {
                    "id": item.id,
                    "target_id": item.target_id,
                    "target_name": item.target_name,
                    "direction": item.direction,
                    "source_id": item.source_id,
                    "source_path": item.source_path,
                    "source_name": item.source_name,
                    "source_type": item.source_type,
                    "content": item.content,
                    "similarity": item.similarity,
                }
                for item in action.retrieval.related_items
            ],
        }
    if action.semantic_set is not None:
        grounded = action.semantic_set.grounded_set
        serialized["collection"] = {
            "outcome": action.semantic_set.outcome.value,
            "reason": action.semantic_set.reason,
            "completeness": grounded.completeness.value if grounded is not None else None,
            "members": [
                {
                    "kind": "identity" if isinstance(member, IdentitySetMember) else "literal",
                    "value": (
                        member.display_name
                        if isinstance(member, IdentitySetMember)
                        else member.value
                    ),
                    "stable_note_id": (
                        member.stable_id if isinstance(member, IdentitySetMember) else None
                    ),
                    "source_note_id": member.evidence.source_note_id,
                    "target_note_id": member.evidence.target_note_id,
                    "evidence_kind": member.evidence.kind,
                }
                for member in grounded.members
            ]
            if grounded is not None and action.semantic_set.outcome is SemanticSetOutcome.ANSWERABLE
            else [],
        }
    if action.bulk_result is not None:
        serialized["bulk"] = {
            "succeeded": [item.stable_id for item in action.bulk_result.succeeded],
            "failed": [
                {"stable_note_id": item.stable_id, "reason": item.reason}
                for item in action.bulk_result.failed
            ],
        }
    if action.delegated_request is not None:
        serialized["delegated_request"] = action.delegated_request
    if action.delegated_agent is not None:
        serialized["delegated_agent"] = action.delegated_agent
    if action.reference_creation is not None:
        # Composition keeps the exact images server-side and removes them from the response.
        serialized["reference_creation"] = dict(action.reference_creation)
    return serialized


def _serialize_unit(unit: UnitResult) -> dict[str, Any]:
    """Serialize one bounded write-unit outcome without raw exception details."""
    return {
        "unit_index": unit.unit_index,
        "status": unit.status.value,
        "operation": unit.operation,
        "stable_note_id": unit.stable_note_id,
        "reason": unit.reason,
        "candidates": list(unit.candidates),
        "dependencies": [
            {
                "source_unit_index": dependency.source_unit_index,
                "target_unit_index": dependency.target_unit_index,
                "reason": dependency.reason,
                "candidate_stable_ids": list(dependency.candidate_stable_ids),
            }
            for dependency in unit.dependencies
        ],
    }
