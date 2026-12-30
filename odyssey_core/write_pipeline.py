"""Sequential orchestration for the approved isolated semantic WRITE stages."""

from __future__ import annotations

import json
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, fields, is_dataclass, replace
from enum import Enum
from functools import partial
from threading import Lock
from time import perf_counter
from typing import Any, Protocol

from .atomic_facts import FactReference
from .context import ContextFilter, ContextPackage
from .observability import (
    OperationalOutcome,
    OperationalSpan,
    ProviderCallEvidence,
    deep_write_trace_enabled,
    safe_diagnostic_value,
)
from .request_planning import (
    DirectDeleteAction,
    DirectMoveAction,
    DirectReplaceAction,
    GuideAction,
    PlannerClarification,
    RequestPlan,
    RetrieveAction,
    SelectionCriteria,
    WriteAction,
)
from .write_proposals import lower_write_proposal


class WriteStageAdapters(Protocol):
    """Provide frozen semantic stages and shared identity resolution at runtime."""

    def luna(
        self,
        message: str,
        conversation_context: Sequence[Mapping[str, str]],
        reference_time: Mapping[str, str],
    ) -> Mapping[str, Any]: ...

    def kronos(
        self,
        message: str,
        conversation_context: Sequence[Mapping[str, str]],
        reference_time: Mapping[str, str],
    ) -> Mapping[str, Any]: ...

    def atom(
        self, message: str, conversation_context: Sequence[Mapping[str, str]]
    ) -> Mapping[str, Any]: ...

    def orfeo(self, message: str, atom: Mapping[str, Any]) -> Mapping[str, Any]: ...

    def polaris(
        self,
        unit: Mapping[str, Any],
        hermes: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        temporal_interpretation: Mapping[str, Any] | None,
    ) -> Mapping[str, Any]: ...

    def nova_facts_prepared(
        self,
        hermes: Mapping[str, Any],
        unit: Mapping[str, Any],
        temporal_interpretation: Mapping[str, Any] | None,
        provisional_destination: Mapping[str, Any] | None,
        resolved_bindings: Sequence[Mapping[str, Any]] | None = None,
    ) -> Mapping[str, Any]: ...

    def vesta_prepared(
        self,
        hermes: Mapping[str, Any],
        unit: Mapping[str, Any],
        atenea: Mapping[str, Any] | None,
        message: str,
        temporal_interpretation: Mapping[str, Any] | None,
        operation: str,
    ) -> Mapping[str, Any]: ...

    def atenea(self, luna: Mapping[str, Any], message: str) -> Mapping[str, Any]: ...

    def atlas(self, luna: Mapping[str, Any], message: str) -> Sequence[Mapping[str, Any]]: ...

    def gaia(
        self, luna: Mapping[str, Any], bindings: Sequence[Mapping[str, Any]], message: str
    ) -> Sequence[Mapping[str, Any]]: ...

    def nova_facts(
        self,
        luna: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        unbound_mentions: Sequence[Mapping[str, Any]],
        message: str,
    ) -> Mapping[str, Any]: ...

    def vesta_properties(
        self,
        luna: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        unbound_mentions: Sequence[Mapping[str, Any]],
        facts: Mapping[str, Any],
        message: str,
    ) -> Mapping[str, Any]: ...

    def nova_facts_kronos(
        self,
        luna: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        unbound_mentions: Sequence[Mapping[str, Any]],
        message: str,
        temporal_interpretation: Mapping[str, Any] | None,
    ) -> Mapping[str, Any]: ...

    def vesta_properties_kronos(
        self,
        luna: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        unbound_mentions: Sequence[Mapping[str, Any]],
        facts: Mapping[str, Any],
        message: str,
        temporal_interpretation: Mapping[str, Any] | None,
    ) -> Mapping[str, Any]: ...

    def apolo(
        self,
        question: str,
        knowledge: ContextPackage,
        bindings: Sequence[Mapping[str, Any]],
        search_criteria: Sequence[Mapping[str, Any]],
        temporal_interpretation: Mapping[str, Any] | None,
        cycle_outcome: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]: ...


@dataclass(frozen=True, slots=True)
class PreparedWriteUnit:
    """Semantic evidence prepared before Atlas; it contains no note bindings or IDs."""

    operation: str
    unit_index: int
    unit: Mapping[str, Any]
    message: str
    hermes: Mapping[str, Any]
    atenea: Mapping[str, Any] | None
    temporal: Mapping[str, Any] | None
    polaris: Mapping[str, Any] | None = None
    nova: Mapping[str, Any] | None = None
    vesta: Mapping[str, Any] | None = None


def project_hermes_interpretation(
    hermes_output: Mapping[str, Any],
    unit: Mapping[str, Any],
    unit_request: str,
    operation: str,
) -> Mapping[str, Any]:
    """Keep Hermes-owned references and source Orfeo's proposition for consumers.

    READ questions are carried in Orfeo instructions rather than ``fact``. WRITE
    instructions remain on the Orfeo unit and are never folded into proposition.
    This also adapts legacy snapshots whose Hermes output contains a rewritten
    proposition, without changing their references or explanations.
    """
    projected = dict(hermes_output)
    if "fact" not in unit:
        return projected
    if operation == "READ" and unit.get("fact") is None:
        proposition: Any = unit_request
    else:
        proposition = unit.get("fact")
    projected["proposition"] = proposition
    return projected


class SequentialWritePlanner:
    """Run the frozen WRITE sequence, then lower its outputs once to existing Core actions.

    This class does no semantic interpretation itself. Stage adapters own their established
    prompts, settings, provider guard and shared Atlas resolution implementation.
    """

    def __init__(
        self,
        adapters: WriteStageAdapters,
        *,
        schema: Mapping[str, Any],
        reference_time: Mapping[str, str],
        kronos_write_opt_in: bool = True,
        prepared_execution: tuple[Mapping[str, Any], int]
        | tuple[Mapping[str, Any], int, Mapping[str, Any]]
        | tuple[Mapping[str, Any], int, Mapping[str, Any], Sequence[Mapping[str, Any]]]
        | tuple[
            Mapping[str, Any],
            int,
            Mapping[str, Any],
            Sequence[Mapping[str, Any]],
            Mapping[int, str],
        ]
        | None = None,
    ) -> None:
        self.adapters = adapters
        self.schema = schema
        self.reference_time = dict(reference_time)
        self.kronos_write_opt_in = kronos_write_opt_in
        self.prepared_execution = prepared_execution
        self.model = "gpt-5.6-luna"
        self.reasoning_effort = "low"
        self.last_spans: tuple[OperationalSpan, ...] = ()
        self.last_provider_calls: tuple[ProviderCallEvidence, ...] = ()
        self.last_usage: dict[str, int] | None = None
        self.last_diagnostic_trace: dict[str, Any] | None = None
        self.apolo_outcome_attempted = False
        self._last_queue_confirmed_effects: tuple[Mapping[str, Any], ...] = ()
        self.last_shared_targets: dict[int, tuple[int, int]] = {}
        self._prior_shared_identity_ids: dict[int, str] = {}
        self._write_review_scopes: dict[int, Mapping[str, Any]] = {}
        self.review_feedback: str | None = None

    def write_review_scope(self, action: WriteAction) -> Mapping[str, Any] | None:
        """Return semantic scope captured from the prepared unit for this exact action."""
        return self._write_review_scopes.get(id(action))

    def _begin_plan(
        self, user_request: str, conversation_context: Sequence[Mapping[str, str]]
    ) -> None:
        self.last_spans = ()
        self.last_provider_calls = ()
        self.last_usage = None
        self.last_diagnostic_trace = (
            {"format_version": 1, "stages": [], "provider_calls": []}
            if deep_write_trace_enabled()
            else None
        )
        self._record_trace(
            "request",
            "received",
            {
                "message": user_request,
                "conversation_context": conversation_context,
                "reference_time": self.reference_time,
            },
        )
        self._plan_origin = perf_counter()
        self._plan_evidence_lock = Lock()

    def _invoke(self, name: str, function: Any, *args: Any) -> Any:
        started = perf_counter()
        stage_input = args
        try:
            result = function(*args)
        except Exception as error:
            with self._plan_evidence_lock:
                self.last_spans += (
                    OperationalSpan(
                        name,
                        OperationalOutcome.FAILED,
                        (started - self._plan_origin) * 1000,
                        (perf_counter() - started) * 1000,
                        type(error).__name__,
                    ),
                )
                self._capture_adapter_evidence()
                self._record_trace(
                    name,
                    "failed",
                    {"input": stage_input, "error_type": type(error).__name__, "error": str(error)},
                )
            self._record_skipped_after(name, "EARLIER_STAGE_FAILED")
            raise
        with self._plan_evidence_lock:
            self.last_spans += (
                OperationalSpan(
                    name,
                    OperationalOutcome.COMPLETED,
                    (started - self._plan_origin) * 1000,
                    (perf_counter() - started) * 1000,
                ),
            )
            self._capture_adapter_evidence()
            self._record_trace(name, "completed", {"input": stage_input, "output": result})
        return result

    def _project_hermes_for_unit(
        self,
        hermes_output: Mapping[str, Any],
        unit: Mapping[str, Any],
        unit_request: str,
        operation: str,
        original_message: str,
        conversation_context: Sequence[Mapping[str, str]],
    ) -> Mapping[str, Any]:
        projected = project_hermes_interpretation(hermes_output, unit, unit_request, operation)
        self._record_trace(
            "hermes.projection",
            "completed",
            {
                "provider_output": hermes_output,
                "orfeo_unit": unit,
                "unit_request": unit_request,
                "operation": operation,
                "original_message": original_message,
                "conversation_context": conversation_context,
                "projected_output": projected,
            },
        )
        return projected

    @staticmethod
    def _unit_request(
        selected_unit: Mapping[str, Any],
        user_request: str,
        use_unified: bool,
        operation: str | None = None,
    ) -> str:
        unit_fact = selected_unit.get("fact")
        unit_instructions = selected_unit.get("instructions", ())
        if use_unified and operation == "WRITE" and unit_instructions:
            return json.dumps(
                {"fact": unit_fact, "instructions": unit_instructions}, ensure_ascii=False
            )
        unit_message = unit_fact if isinstance(unit_fact, str) else user_request
        if use_unified and unit_fact is None and unit_instructions:
            unit_message = "\n".join(str(item) for item in unit_instructions)
        elif unit_instructions:
            unit_message += "\n" + "\n".join(str(item) for item in unit_instructions)
        unit_request = unit_message
        return unit_request

    def _scheduled_indexes(
        self, operation_rows: Sequence[Mapping[str, Any]], unit_rows: Sequence[Mapping[str, Any]]
    ) -> set[int]:
        """Use the existing Core scheduling checks before selecting unit payloads."""
        seen_indexes: set[int] = set()
        for row in operation_rows:
            index = row.get("unit_index") if isinstance(row, Mapping) else None
            if (
                isinstance(index, bool)
                or not isinstance(index, int)
                or not 0 <= index < len(unit_rows)
                or index in seen_indexes
            ):
                self._record_skipped_after("orfeo", "INVALID_UNIT_INDEX")
                raise ValueError("Orfeo unit_index is invalid or duplicated")
            seen_indexes.add(index)
            dependencies = row.get("depends_on", ())
            if not isinstance(dependencies, Sequence) or isinstance(dependencies, (str, bytes)):
                self._record_skipped_after("orfeo", "INVALID_DEPENDENCY")
                raise ValueError("Orfeo dependencies are malformed")
            if any(
                isinstance(dep, bool)
                or not isinstance(dep, int)
                or dep not in seen_indexes - {index}
                for dep in dependencies
            ):
                self._record_skipped_after("orfeo", "INVALID_DEPENDENCY")
                raise ValueError("Orfeo dependencies must refer to earlier planned units")
        if seen_indexes != set(range(len(unit_rows))):
            raise ValueError("Core cannot execute an incomplete unit plan")
        return seen_indexes

    def prepare_request(
        self,
        user_request: str,
        conversation_context: Sequence[Mapping[str, str]] = (),
        *,
        resolve_instructions: bool = False,
        attachments: Sequence[str] = (),
    ) -> dict[str, Any]:
        """Prepare autonomous units before Atlas, retaining the original Orfeo decision.

        ``attachments`` (photos sent with the message, #188) are not offered to this historical
        chain: none of its stages chooses the fact a photo belongs to, so they stay in the chat.

        The returned payload contains no resolved note IDs or knowledge retrieved from the vault.
        Units that require a prior execution result remain deferred; no result is invented.
        The caller owns the FIFO/physical execution boundary.
        """
        self._begin_plan(user_request, conversation_context)
        if resolve_instructions:
            # Select the explicit experimental variant without changing the frozen default.
            from functools import partial

            orfeo = partial(self.adapters.orfeo_unified, resolve_instructions=True)
        else:
            orfeo = self.adapters.orfeo_unified
        decision = self._invoke("orfeo", orfeo, user_request, conversation_context)
        interpretations: dict[str, Any] = {}
        unit_rows = decision.get("units", ())
        operation_rows = decision.get("operations", ())
        self._scheduled_indexes(operation_rows, unit_rows)
        for row in operation_rows:
            if (
                row.get("operation") not in {"READ", "WRITE"}
                or row.get("requires_prior_result") is True
                or (resolve_instructions and row.get("resolution_requests"))
            ):
                continue
            index = row["unit_index"]
            selected_unit = decision["units"][index]
            message = self._unit_request(selected_unit, user_request, True, row.get("operation"))
            shared_context = self._shared_identity_context(decision, index)
            hermes, temporal = self._interpret_unit(message, conversation_context, shared_context)
            projected_hermes = self._project_hermes_for_unit(
                hermes,
                selected_unit,
                message,
                row.get("operation"),
                user_request,
                conversation_context,
            )
            interpretations[str(index)] = {
                "hermes": projected_hermes,
                "temporal": temporal,
                "hermes_projection": "orfeo-unit-v1",
                **({"shared_identity_context": shared_context} if shared_context else {}),
            }
        return {
            "message": user_request,
            "decision": decision,
            "interpretations": interpretations,
            "reference_time": dict(self.reference_time),
            "conversation_context": list(conversation_context),
        }

    @staticmethod
    def _shared_identity_context(
        decision: Mapping[str, Any] | None, unit_index: int
    ) -> list[dict[str, Any]]:
        if decision is None:
            return []
        groups = decision.get("shared_entities")
        if not isinstance(groups, Sequence) or isinstance(groups, (str, bytes)):
            return []
        unit_rows = decision.get("units")
        if not isinstance(unit_rows, Sequence) or isinstance(unit_rows, (str, bytes)):
            return []
        context = []
        for group_index, group in enumerate(groups):
            mentions = group.get("mentions") if isinstance(group, Mapping) else None
            if not isinstance(mentions, Sequence) or isinstance(mentions, (str, bytes)):
                continue
            local = [
                row
                for row in mentions
                if isinstance(row, Mapping)
                and type(row.get("unit_index")) is int
                and 0 <= row["unit_index"] < len(unit_rows)
                and row.get("unit_index") == unit_index
                and isinstance(row.get("mention"), str)
                and row.get("mention").strip()
            ]
            others = [
                row
                for row in mentions
                if isinstance(row, Mapping)
                and type(row.get("unit_index")) is int
                and 0 <= row["unit_index"] < len(unit_rows)
                and row.get("unit_index") != unit_index
                and isinstance(row.get("mention"), str)
                and row.get("mention").strip()
            ]
            if local and others:
                context.append(
                    {
                        "group_index": group_index,
                        "local_mentions": list(dict.fromkeys(row["mention"] for row in local)),
                        "other_mentions": [
                            {"unit_index": row["unit_index"], "mention": row["mention"]}
                            for row in others
                        ],
                    }
                )
        return context

    def _interpret_unit(
        self,
        message: str,
        conversation_context: Sequence[Mapping[str, str]],
        shared_identity_context: Sequence[Mapping[str, Any]] = (),
    ) -> tuple[Mapping[str, Any], Mapping[str, Any] | None]:
        kronos_call = getattr(self.adapters, "kronos", None)
        hermes_call = self.adapters.luna
        if shared_identity_context:
            shared_call = getattr(self.adapters, "luna_shared", None)
            if callable(shared_call):
                hermes_call = partial(shared_call, shared_identity_context=shared_identity_context)
        if self.kronos_write_opt_in and callable(kronos_call):
            with ThreadPoolExecutor(max_workers=2, thread_name_prefix="odyssey-semantic") as pool:
                hermes_future = pool.submit(
                    self._invoke,
                    "luna",
                    hermes_call,
                    message,
                    conversation_context,
                    self.reference_time,
                )
                kronos_future = pool.submit(
                    self._invoke,
                    "kronos",
                    kronos_call,
                    message,
                    conversation_context,
                    self.reference_time,
                )
                return hermes_future.result(), kronos_future.result()
        return self._invoke(
            "luna", hermes_call, message, conversation_context, self.reference_time
        ), None

    def resolve_prepared_instructions(
        self,
        preparation: Mapping[str, Any],
        unit_index: int,
        prior_results: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any] | None:
        """Experimental internal READ → Circe seam; caller must own the Atlas FIFO boundary.

        Preserve evidence and original unit. Never emit a user-facing READ action or a write.
        Ordinary operations do not incur any additional calls. The result is a proposal only;
        subsequent execution must use existing Core identity/schema/permission boundaries.
        """
        decision = preparation["decision"]
        row = next(item for item in decision["operations"] if item["unit_index"] == unit_index)
        requests = row.get("resolution_requests", ())
        if not requests and not row.get("requires_prior_result"):
            return None
        self.reference_time = dict(preparation["reference_time"])
        if not hasattr(self, "_plan_origin"):
            self._begin_plan(preparation["message"], preparation["conversation_context"])
        resolutions = []
        for request in requests:
            question = request["question"]
            hermes, temporal = self._interpret_unit(question, preparation["conversation_context"])
            result = self._invoke(
                "atlas.internal",
                self.adapters.atlas_recovery,
                question,
                {"operation": "READ", "luna": hermes, "kronos": temporal},
            )
            # Keep exact member IDs and status separately from candidate IDs; never infer
            # membership from an answer string. The canonical READ materializer is unchanged.
            knowledge = self._invoke(
                "atlas.internal.knowledge", self.adapters.atlas_read_selected, question, result
            )
            resolutions.append(
                {
                    "request": request,
                    "result": result,
                    "knowledge": asdict(knowledge),
                    "temporal": temporal,
                }
            )
        return self._invoke(
            "circe",
            self.adapters.circe,
            decision["units"][unit_index],
            preparation["message"],
            resolutions,
            prior_results or {},
            self.reference_time,
        )

    def plan_prepared_unit(
        self, preparation: Mapping[str, Any], unit_index: int
    ) -> RequestPlan | PlannerClarification:
        """Resolve one already prepared operation using the existing planner's Atlas/lowering path.

        The caller must complete its effect and refresh indexes before calling the next unit.
        A unit requiring a prior result is deliberately not executed until that result can be consumed.
        """
        self.reference_time = dict(preparation["reference_time"])
        return self.plan(
            preparation["message"],
            preparation["conversation_context"],
            _preparation=preparation,
            _unit_index=unit_index,
        )

    def plan(
        self,
        user_request: str,
        conversation_context: Sequence[Mapping[str, str]] = (),
        *,
        temporal_interpretation: Mapping[str, Any] | None = None,
        _preparation: Mapping[str, Any] | None = None,
        _unit_index: int | None = None,
    ) -> RequestPlan | PlannerClarification:
        """Plan normally, then let Apolo communicate only a closed non-executing outcome."""
        self._last_communication_bindings = ()
        self._last_communication_knowledge = None
        result = self._plan(
            user_request,
            conversation_context,
            temporal_interpretation=temporal_interpretation,
            _preparation=_preparation,
            _unit_index=_unit_index,
        )
        if not isinstance(result, PlannerClarification):
            return result
        apolo = getattr(self.adapters, "apolo", None)
        if not callable(apolo):
            return result
        self.apolo_outcome_attempted = True
        question = user_request
        if _preparation is not None:
            question = str(_preparation.get("message", user_request))
        candidates = [dict(row) for row in result.candidates]
        confirmed_effects_by_unit: dict[str, Mapping[str, Any]] = {}
        for unit_id, prior in getattr(self, "_last_dependency_results", {}).items():
            if not isinstance(prior, Mapping):
                continue
            affected = prior.get("affected_stable_note_ids", ())
            confirmed_effects_by_unit[str(unit_id)] = {
                "unit_id": str(unit_id),
                "status": prior.get("status"),
                "product_outcome": prior.get("product_outcome"),
                "reason": prior.get("product_reason"),
                "affected_note_ids": list(affected) if isinstance(affected, (list, tuple)) else [],
                "message": prior.get("message"),
            }
        for prior in self._last_queue_confirmed_effects:
            unit_id = str(prior.get("unit_id", ""))
            if unit_id:
                confirmed_effects_by_unit.setdefault(unit_id, dict(prior))
        cycle_outcome = {
            "status": "needs_attention",
            "reason": result.code,
            "message": result.message,
            "candidates": candidates,
            "confirmed_effects": list(confirmed_effects_by_unit.values()),
            "pending_unit_index": _unit_index,
        }
        try:
            answer = self._invoke(
                "apolo.outcome",
                apolo,
                question,
                self._last_communication_knowledge or ContextPackage(question, ()),
                self._last_communication_bindings,
                self._last_search_criteria,
                self._last_temporal_interpretation or temporal_interpretation,
                cycle_outcome,
            )
        except Exception as error:
            self._record_trace(
                "apolo.outcome",
                "unavailable",
                {"error_type": type(error).__name__, "reason": result.code},
            )
            return result
        if not isinstance(answer, Mapping) or not isinstance(answer.get("answer"), str):
            return result
        message = answer["answer"].strip()
        if not message:
            return result
        return PlannerClarification(
            result.code,
            message,
            result.resume_plan,
            result.candidates,
            result.requested_reference,
            speaker_id="apolo",
        )

    def communicate_result(self, question: str, result: Any) -> Any:
        """Use Apolo once for a non-provider terminal execution result, preserving its facts."""
        status = getattr(getattr(result, "status", None), "value", getattr(result, "status", None))
        limitations = tuple(getattr(result, "limitations", ()))
        has_pending_references = any(
            getattr(unit, "pending_references", ())
            for action in getattr(result, "action_results", ())
            for unit in getattr(action, "unit_results", ())
        )
        if (
            status is None
            or (status == "completed" and not limitations and not has_pending_references)
            or self.apolo_outcome_attempted
        ):
            return result
        operational = getattr(result, "operational", None)
        stage_outcomes = []
        for stage in getattr(operational, "stages", ()):
            stage_outcomes.append(
                {
                    "stage": stage.name,
                    "outcome": getattr(stage.outcome, "value", stage.outcome),
                    "reason": stage.error_category,
                }
            )
            if stage.name.startswith("planner") and stage.outcome is OperationalOutcome.FAILED:
                return result
            if any(call.outcome is OperationalOutcome.FAILED for call in stage.provider_calls):
                return result
        apolo = getattr(self.adapters, "apolo", None)
        if not callable(apolo):
            return result
        self.apolo_outcome_attempted = True
        if not hasattr(self, "_plan_origin"):
            self._begin_plan(question, ())
        actions = []
        pending_operations = []
        for action in getattr(result, "action_results", ()):
            action_status = getattr(getattr(action, "status", None), "value", None)
            row = {
                "kind": getattr(action, "kind", None),
                "status": action_status,
                "reason": getattr(action, "reason", None),
            }
            units = []
            for unit in getattr(action, "unit_results", ()):
                unit_status = getattr(getattr(unit, "status", None), "value", None)
                unit_row = {
                    "unit_index": getattr(unit, "unit_index", None),
                    "status": unit_status,
                    "reason": getattr(unit, "reason", None),
                }
                pending_references = tuple(getattr(unit, "pending_references", ()))
                if pending_references:
                    unit_row["pending_references"] = [
                        {
                            key: value
                            for key, value in {
                                "mention": reference.mention,
                                "description": reference.description,
                                "reason": reference.reason,
                                "role": reference.role,
                            }.items()
                            if value is not None
                        }
                        for reference in pending_references
                    ]
                units.append(unit_row)
                if unit_status != "succeeded":
                    pending_operations.append(unit_row)
            if units:
                row["units"] = units
            actions.append(row)
        confirmed_effects = [
            {"note_id": note_id} for note_id in getattr(result, "affected_stable_note_ids", ())
        ]
        cycle_outcome = {
            "status": status,
            "reason": getattr(result, "clarification_code", None),
            "message": getattr(result, "clarification_message", None)
            or getattr(result, "no_op_message", None),
            "stage_outcomes": stage_outcomes,
            "limitations": list(limitations),
            "candidates": [dict(row) for row in getattr(result, "clarification_options", ())],
            "actions": actions,
            "confirmed_effects": confirmed_effects,
            "pending_operations": pending_operations,
            "pending_work": {
                "required": getattr(getattr(result, "pending_work", None), "required", False),
                "persisted": getattr(getattr(result, "pending_work", None), "persisted", False),
            },
        }
        try:
            answer = self._invoke(
                "apolo.outcome",
                apolo,
                question,
                ContextPackage(question, ()),
                (),
                (),
                None,
                cycle_outcome,
            )
        except Exception:
            return result
        if not isinstance(answer, Mapping) or not isinstance(answer.get("answer"), str):
            return result
        message = answer["answer"].strip()
        if not message:
            return result
        return replace(result, message=message, speaker_id="apolo")

    def _plan(
        self,
        user_request: str,
        conversation_context: Sequence[Mapping[str, str]] = (),
        *,
        temporal_interpretation: Mapping[str, Any] | None = None,
        _preparation: Mapping[str, Any] | None = None,
        _unit_index: int | None = None,
    ) -> RequestPlan | PlannerClarification:
        """Run stages in order; a clarification/error returns before Core can persist anything."""
        dependency_results: Mapping[str, Any] = {}
        self._last_queue_confirmed_effects = ()
        self.last_shared_targets = {}
        self._prior_shared_identity_ids = {}
        if _preparation is None and self.prepared_execution is not None:
            _preparation, _unit_index = self.prepared_execution[:2]
            if len(self.prepared_execution) >= 3:
                supplied_results = self.prepared_execution[2]
                if not isinstance(supplied_results, Mapping):
                    raise ValueError("queued dependency results are malformed")
                dependency_results = supplied_results
            if len(self.prepared_execution) >= 4:
                self._last_queue_confirmed_effects = tuple(
                    dict(effect)
                    for effect in self.prepared_execution[3]
                    if isinstance(effect, Mapping)
                )
            if len(self.prepared_execution) >= 5 and isinstance(
                self.prepared_execution[4], Mapping
            ):
                self._prior_shared_identity_ids = {
                    key: value
                    for key, value in self.prepared_execution[4].items()
                    if type(key) is int and isinstance(value, str) and value
                }
            self.reference_time = dict(_preparation["reference_time"])
            user_request = _preparation["message"]
            conversation_context = _preparation["conversation_context"]
        elif self.prepared_execution is not None and len(self.prepared_execution) >= 3:
            supplied_results = self.prepared_execution[2]
            if not isinstance(supplied_results, Mapping):
                raise ValueError("queued dependency results are malformed")
            dependency_results = supplied_results
            if len(self.prepared_execution) >= 4:
                self._last_queue_confirmed_effects = tuple(
                    dict(effect)
                    for effect in self.prepared_execution[3]
                    if isinstance(effect, Mapping)
                )
            if len(self.prepared_execution) >= 5 and isinstance(
                self.prepared_execution[4], Mapping
            ):
                self._prior_shared_identity_ids = {
                    key: value
                    for key, value in self.prepared_execution[4].items()
                    if type(key) is int and isinstance(value, str) and value
                }
        if _preparation is None or not hasattr(self, "_plan_origin"):
            self._begin_plan(user_request, conversation_context)
        self._last_dependency_results = dependency_results
        self._last_search_criteria = ()
        self._last_temporal_interpretation = temporal_interpretation
        invoke = self._invoke

        atom_call = getattr(self.adapters, "atom", None)
        orfeo_call = getattr(self.adapters, "orfeo", None)
        unified_call = getattr(self.adapters, "orfeo_unified", None)
        use_unified = (
            callable(unified_call) and getattr(self.adapters, "context_index", None) is not None
        )
        orfeo_unit_route = use_unified or (callable(orfeo_call) and callable(atom_call))
        legacy_luna: Mapping[str, Any] | None = None
        temporal_interpretation = temporal_interpretation
        legacy_kronos = self.kronos_write_opt_in and callable(
            getattr(self.adapters, "kronos", None)
        )
        if not use_unified and (not callable(atom_call) or not callable(orfeo_call)):
            kronos_call = getattr(self.adapters, "kronos", None)
            if legacy_kronos:
                with ThreadPoolExecutor(
                    max_workers=2, thread_name_prefix="odyssey-semantic"
                ) as pool:
                    luna_future = pool.submit(
                        invoke,
                        "luna",
                        self.adapters.luna,
                        user_request,
                        conversation_context,
                        self.reference_time,
                    )
                    kronos_future = pool.submit(
                        invoke,
                        "kronos",
                        kronos_call,
                        user_request,
                        conversation_context,
                        self.reference_time,
                    )
                    legacy_luna = luna_future.result()
                    temporal_interpretation = kronos_future.result()
            else:
                legacy_luna = invoke(
                    "luna",
                    self.adapters.luna,
                    user_request,
                    conversation_context,
                    self.reference_time,
                )
        if use_unified:
            decision = (
                _preparation["decision"]
                if _preparation is not None
                else invoke("orfeo", unified_call, user_request, conversation_context)
            )
            atom = decision
        else:
            atom = (
                invoke("atom", atom_call, user_request, conversation_context)
                if callable(atom_call)
                else None
            )
            decision = None
            if callable(orfeo_call) and callable(atom_call):
                decision = invoke("orfeo", orfeo_call, user_request, atom or {})
        legacy_operation = legacy_luna.get("intent") if isinstance(legacy_luna, Mapping) else None
        unit_rows = atom.get("units", ()) if isinstance(atom, Mapping) else ()
        if not use_unified and not callable(atom_call):
            unit_rows = ({"fact": user_request, "instructions": []},)
        if not unit_rows:
            return PlannerClarification("WRITE_STAGE_NOT_WRITE")

        if use_unified or (callable(orfeo_call) and callable(atom_call)):
            operation_rows = decision.get("operations") if isinstance(decision, Mapping) else None
            if operation_rows is None and isinstance(decision, Mapping) and "operation" in decision:
                operation_rows = [
                    {
                        "operation": decision.get("operation"),
                        "unit_index": decision.get("unit_index", 0),
                        "depends_on": [],
                        "requires_prior_result": False,
                    }
                ]
        else:
            operation_rows = [
                {
                    "operation": legacy_operation,
                    "unit_index": 0,
                    "depends_on": [],
                    "requires_prior_result": False,
                }
            ]

        seen_indexes = self._scheduled_indexes(operation_rows, unit_rows)
        for row in operation_rows:
            index = row["unit_index"]
            if row.get("requires_prior_result") is True and (
                _unit_index is None or _unit_index == index
            ):
                dependency_ids = tuple(str(dep) for dep in row.get("depends_on", ()))
                if not dependency_ids or any(
                    dep not in dependency_results for dep in dependency_ids
                ):
                    self._record_trace(
                        "orfeo",
                        "limited",
                        {
                            "unit_index": index,
                            "depends_on": list(dependency_ids),
                            "reason": "PRIOR_PHYSICAL_RESULT_UNAVAILABLE",
                        },
                    )
                    return PlannerClarification("ORFEO_DEPENDENCY_REQUIRES_EXECUTION")

        planned_actions = []
        plan_limitations: list[str] = []
        no_op_messages: list[str] = []
        if _unit_index is not None and _unit_index not in seen_indexes:
            raise ValueError("Core cannot execute an unknown prepared unit")
        for operation_row in operation_rows:
            if _unit_index is not None and operation_row["unit_index"] != _unit_index:
                continue
            operation = operation_row.get("operation")
            unit_requires_prior_result = operation_row.get("requires_prior_result") is True
            if isinstance(decision, Mapping) and operation in {"CLARIFY", "UNSUPPORTED"}:
                self._record_skipped_after(
                    "orfeo" if callable(orfeo_call) and callable(atom_call) else "luna",
                    "ORFEO_CLARIFY" if operation == "CLARIFY" else "ORFEO_UNSUPPORTED",
                )
                code = "ORFEO_CLARIFY" if operation == "CLARIFY" else "ORFEO_UNSUPPORTED"
                message = decision.get("explanation") if isinstance(decision, Mapping) else None
                return PlannerClarification(code, message)
            if operation not in {"WRITE", "READ", "SUPPORT"}:
                self._record_skipped_after(
                    "orfeo" if callable(orfeo_call) and callable(atom_call) else "luna",
                    "OUTSIDE_READ_WRITE_SCOPE"
                    if callable(orfeo_call) and callable(atom_call)
                    else "LUNA_OUTSIDE_READ_WRITE_SCOPE",
                )
                return PlannerClarification("WRITE_STAGE_NOT_WRITE")
            unit_index = operation_row["unit_index"]
            selected_unit = unit_rows[unit_index]
            if operation == "SUPPORT":
                self._record_trace(
                    "orfeo.operation",
                    "scheduled",
                    {"unit_index": unit_index, "operation": "SUPPORT"},
                )
                support_request = self._unit_request(
                    selected_unit, user_request, use_unified, operation
                )
                existing_guide = next(
                    (
                        i
                        for i, action in enumerate(planned_actions)
                        if isinstance(action, GuideAction)
                    ),
                    None,
                )
                if existing_guide is None:
                    planned_actions.append(GuideAction(support_request))
                else:
                    planned_actions[existing_guide] = GuideAction(
                        planned_actions[existing_guide].request + "\n" + support_request
                    )
                continue
            if use_unified or (callable(orfeo_call) and callable(atom_call)):
                self._record_trace(
                    "orfeo.operation",
                    "scheduled",
                    {
                        "unit_index": unit_index,
                        "operation": operation,
                        "depends_on": list(operation_row.get("depends_on", ())),
                        "requires_prior_result": operation_row.get("requires_prior_result") is True,
                    },
                )
            unit_request = self._unit_request(selected_unit, user_request, use_unified, operation)
            kronos_call = getattr(self.adapters, "kronos", None)
            use_kronos = self.kronos_write_opt_in and (
                callable(kronos_call) or isinstance(temporal_interpretation, Mapping)
            )
            if _preparation is not None:
                interpretation = _preparation["interpretations"].get(str(unit_index))
                if interpretation is None:
                    shared_context = self._shared_identity_context(decision, unit_index)
                    hermes, temporal_interpretation = self._interpret_unit(
                        unit_request, conversation_context, shared_context
                    )
                    hermes_projection = None
                else:
                    hermes = interpretation["hermes"]
                    temporal_interpretation = interpretation["temporal"]
                    hermes_projection = interpretation.get("hermes_projection")
            elif isinstance(legacy_luna, Mapping):
                hermes = legacy_luna
                hermes_projection = None
                use_kronos = legacy_kronos or isinstance(temporal_interpretation, Mapping)
            elif use_unified and use_kronos and callable(kronos_call):
                hermes, temporal_interpretation = self._interpret_unit(
                    unit_request,
                    conversation_context,
                    self._shared_identity_context(decision, unit_index),
                )
                hermes_projection = None
            elif use_kronos:
                # This preparation phase is deliberately before Atlas. Its adapters receive only
                # the unit, message/context and clock; note state is unavailable at this boundary.
                with ThreadPoolExecutor(
                    max_workers=2, thread_name_prefix="odyssey-semantic"
                ) as pool:
                    hermes_future = pool.submit(
                        invoke,
                        "luna",
                        self.adapters.luna,
                        unit_request,
                        conversation_context,
                        self.reference_time,
                    )
                    kronos_future = pool.submit(
                        invoke,
                        "kronos",
                        kronos_call,
                        unit_request,
                        conversation_context,
                        self.reference_time,
                    )
                    hermes = hermes_future.result()
                    temporal_interpretation = kronos_future.result()
                    hermes_projection = None
            else:
                if use_unified:
                    hermes, temporal_interpretation = self._interpret_unit(
                        unit_request,
                        conversation_context,
                        self._shared_identity_context(decision, unit_index),
                    )
                else:
                    hermes = invoke(
                        "luna",
                        self.adapters.luna,
                        unit_request,
                        conversation_context,
                        self.reference_time,
                    )
                hermes_projection = None
            if orfeo_unit_route and hermes_projection != "orfeo-unit-v1":
                hermes = self._project_hermes_for_unit(
                    hermes,
                    selected_unit,
                    unit_request,
                    operation,
                    user_request,
                    conversation_context,
                )
            shared_group_indexes = {
                row["group_index"]
                for row in self._shared_identity_context(decision, unit_index)
                if type(row.get("group_index")) is int
            }
            confirmed_reference_ids = {
                f"r{index}": self._prior_shared_identity_ids[reference["shared_group_index"]]
                for index, reference in enumerate(hermes.get("references", ()))
                if isinstance(reference, Mapping)
                and type(reference.get("shared_group_index")) is int
                and reference.get("shared_group_index") in shared_group_indexes
                and reference.get("shared_group_index") in self._prior_shared_identity_ids
                and not reference.get("self_claim")
                and reference.get("cardinality") != "set"
            }
            recovery = getattr(self.adapters, "atlas_recovery", None)
            if (
                operation == "READ"
                and callable(recovery)
                and getattr(self.adapters, "context_index", None) is not None
            ):
                question = unit_request if len(unit_rows) > 1 else user_request
                visualization_question = operation_row.get("visualization_question")
                read_preparation = {
                    "operation": operation,
                    "luna": hermes,
                    "kronos": temporal_interpretation,
                }
                if isinstance(visualization_question, str) and visualization_question.strip():
                    read_preparation["visualization_question"] = visualization_question.strip()
                if dependency_results:
                    read_preparation["prior_results"] = dependency_results
                if confirmed_reference_ids:
                    read_preparation["confirmed_reference_ids"] = confirmed_reference_ids
                if len(unit_rows) > 1:
                    read_preparation["original_user_message"] = user_request
                result = invoke("atlas", recovery, question, read_preparation)
                knowledge = invoke(
                    "atlas.knowledge", self.adapters.atlas_read_selected, question, result
                )
                visualization_evidence = (
                    list(getattr(self.adapters, "last_atlas_evidence", ()))
                    if isinstance(visualization_question, str) and visualization_question.strip()
                    else None
                )
                planned_actions.append(
                    RetrieveAction(
                        SelectionCriteria(None, question, None, (), None),
                        atlas_context=knowledge,
                        apolo={
                            "answer": result["answer"],
                            "note_ids": result["member_ids"],
                            "explanation": result["explanation"],
                            "status": result["status"],
                            "candidate_ids": result["candidate_ids"],
                            "source": "atlas",
                            **(
                                {
                                    "visualization_question": visualization_question.strip(),
                                    "visualization_sql_evidence": visualization_evidence,
                                    "visualization_atlas_result": dict(result),
                                }
                                if visualization_evidence is not None
                                else {}
                            ),
                        },
                    )
                )
                self._record_skipped_after("atlas", "READ_ATLAS_DIRECT")
                continue
            combined_write = (
                operation == "WRITE"
                and callable(recovery)
                and getattr(self.adapters, "context_index", None) is not None
            )
            atlas_result_for_review: Mapping[str, Any] | None = None
            atenea_call = getattr(self.adapters, "atenea", None)
            recovery_bindings = None
            circe_destination = None
            polaris_selected_self = False
            circe_properties = None
            circe_vesta_output = None
            circe_nova = None
            circe_atenea = None
            circe_prepared_outputs: dict[str, Mapping[str, Any]] = {}
            circe_supplemental: dict[str, list[str]] = {}
            if combined_write:
                result = invoke(
                    "atlas",
                    recovery,
                    unit_request,
                    {
                        "operation": operation,
                        "luna": hermes,
                        "kronos": temporal_interpretation,
                        **(
                            {
                                "confirmed_reference_ids": confirmed_reference_ids,
                                "allow_confirmed_only": bool(confirmed_reference_ids)
                                and not selected_unit.get("instructions")
                                and not unit_requires_prior_result,
                            }
                            if confirmed_reference_ids
                            else {}
                        ),
                    },
                )
                atlas_result_for_review = result if isinstance(result, Mapping) else None
                circe_call = getattr(self.adapters, "circe_after_atlas", None)
                if (
                    use_unified
                    and (
                        selected_unit.get("instructions")
                        or unit_requires_prior_result
                        or self.review_feedback
                    )
                    and callable(circe_call)
                ):
                    bindings_call = getattr(self.adapters, "atlas_write_bindings", None)
                    atlas_evidence = list(getattr(self.adapters, "last_atlas_evidence", ()))
                    completed_requests = set()
                    cached_recovery_results: dict[tuple[Any, ...], Mapping[str, Any]] = {}
                    recovered_results = []
                    circe_atlas_bindings: tuple[Mapping[str, Any], ...] | None = None
                    circe_gaia_input_key: str | None = None
                    confirmed_note_ids = {
                        note_id
                        for row in result.get("reference_results", ())
                        if row.get("status") == "resolved"
                        for note_id in row.get("member_ids", ())
                    }

                    # Circe invokes these callbacks synchronously in this iteration.
                    def atlas_tool(
                        capability: str, arguments: Mapping[str, Any]
                    ) -> Mapping[str, Any]:
                        question = arguments.get("question")
                        note_ids = arguments.get("note_ids", ())
                        if not isinstance(question, str) or not question.strip():
                            raise ValueError("Atlas function requires a nonempty question")
                        if not isinstance(note_ids, (list, tuple)) or any(
                            not isinstance(value, str) for value in note_ids
                        ):
                            raise ValueError("Atlas note_ids must be strings")
                        key = (capability, question, tuple(sorted(set(note_ids))))
                        if key in completed_requests:  # noqa: B023
                            return cached_recovery_results.get(key, {"status": "incomplete"})  # noqa: B023
                        completed_requests.add(key)  # noqa: B023
                        preparation: dict[str, Any] = {
                            "operation": "READ",
                            "luna": None,
                            "kronos": None,
                            "confirmed_note_ids": tuple(confirmed_note_ids),  # noqa: B023
                        }
                        if capability == "read_atomic_facts":
                            preparation["select_facts"] = True
                            scoped_ids = tuple(dict.fromkeys(note_ids))
                            if scoped_ids and all(
                                note_id in confirmed_note_ids  # noqa: B023
                                for note_id in scoped_ids  # noqa: B023
                            ):
                                preparation["direct_atomic_note_ids"] = scoped_ids
                        recovered = invoke("atlas.internal", recovery, question, preparation)  # noqa: B023
                        cached_recovery_results[key] = recovered  # noqa: B023
                        recovered_results.append(recovered)  # noqa: B023
                        if recovered.get("status") == "resolved":
                            confirmed_note_ids.update(recovered.get("member_ids", ()))  # noqa: B023
                        atlas_evidence.extend(getattr(self.adapters, "last_atlas_evidence", ()))  # noqa: B023
                        atlas_evidence.append(  # noqa: B023
                            {
                                "tool_name": "atlas_read_result",
                                "output": recovered,
                                "request": {"question": question, "note_ids": list(note_ids)},
                                "completed": True,
                            }
                        )
                        return recovered

                    circe_function_tools = [
                        {
                            "type": "function",
                            "name": "read_atlas",
                            "description": "Read Odyssey knowledge with Atlas for one focused question. Returns Atlas's actual status, confirmed IDs, and explanation; it does not change notes.",
                            "strict": True,
                            "parameters": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "question": {"type": "string"},
                                    "note_ids": {"type": "array", "items": {"type": "string"}},
                                },
                                "required": ["question", "note_ids"],
                            },
                        },
                        {
                            "type": "function",
                            "name": "read_atomic_facts",
                            "description": "Retrieve current editable, marked fact occurrences from the confirmed notes. Returns real locators with note revision and source hash; legacy unmarked text has no locator.",
                            "strict": True,
                            "parameters": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "question": {"type": "string"},
                                    "note_ids": {"type": "array", "items": {"type": "string"}},
                                },
                                "required": ["question", "note_ids"],
                            },
                        },
                        {
                            "type": "function",
                            "name": "prepare_gaia",
                            "description": "Run Gaia's existing identity eligibility and type contract for Atlas-unresolved references. Returns Gaia's actual binding output; it does not create notes.",
                            "strict": True,
                            "parameters": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "instructions": {"type": "array", "items": {"type": "string"}}
                                },
                                "required": ["instructions"],
                            },
                        },
                        {
                            "type": "function",
                            "name": "prepare_polaris",
                            "description": "Run Polaris's existing destination contract for the supplied factual unit. Returns the actual provisional destination; it does not write.",
                            "strict": True,
                            "parameters": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "instructions": {"type": "array", "items": {"type": "string"}}
                                },
                                "required": ["instructions"],
                            },
                        },
                        {
                            "type": "function",
                            "name": "prepare_vesta",
                            "description": "Run Vesta's existing dynamic NoteSchema property contract. Vesta already receives the original unit, confirmed identities, current declared properties, NoteSchema and temporal interpretation; it owns property interpretation. Return default instead of calling this tool if ordinary WRITE already has enough information. If a specialist result is actually needed here, pass instructions=[] unless there is genuinely new instruction-resolution evidence or a resolved condition unavailable in Vesta's normal inputs. Do not paraphrase the user's instruction or convert upstream diagnostic uncertainty into an extra restriction. Returns Vesta's proposal; does not write.",
                            "strict": True,
                            "parameters": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "instructions": {"type": "array", "items": {"type": "string"}}
                                },
                                "required": ["instructions"],
                            },
                        },
                        {
                            "type": "function",
                            "name": "prepare_nova",
                            "description": "Run Nova's existing factual rendering contract with actual bindings and a prepared destination when required. Returns Nova's actual factual proposal; it does not write.",
                            "strict": True,
                            "parameters": {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "instructions": {"type": "array", "items": {"type": "string"}}
                                },
                                "required": ["instructions"],
                            },
                        },
                    ]
                    typed_gaia = getattr(self.adapters, "gaia_typed", None)
                    polaris_stage = getattr(self.adapters, "polaris", None)
                    vesta_stage = getattr(self.adapters, "vesta_prepared", None)
                    nova_stage = getattr(self.adapters, "nova_facts_prepared", None)
                    reference_statuses = {
                        row.get("status") for row in result.get("reference_results", ())
                    }
                    unresolved_bindings = "not_found" in reference_statuses
                    available_tools = {"read_atlas", "read_atomic_facts"}
                    if unresolved_bindings and callable(typed_gaia):
                        available_tools.add("prepare_gaia")
                    if selected_unit.get("fact") is not None and callable(polaris_stage):
                        available_tools.add("prepare_polaris")
                    if callable(vesta_stage):
                        available_tools.add("prepare_vesta")
                    if selected_unit.get("fact") is not None and callable(nova_stage):
                        available_tools.add("prepare_nova")
                    all_circe_function_tools = {tool["name"]: tool for tool in circe_function_tools}
                    circe_function_tools = [
                        tool for tool in circe_function_tools if tool["name"] in available_tools
                    ]

                    def supplemental_unit(
                        arguments: Mapping[str, Any],
                    ) -> tuple[dict[str, Any], str]:
                        instructions = arguments.get("instructions", ())
                        if not isinstance(instructions, (list, tuple)) or any(
                            not isinstance(row, str) for row in instructions
                        ):
                            raise ValueError("specialist instructions must be strings")
                        unit = dict(selected_unit)  # noqa: B023
                        if instructions:
                            unit["instructions"] = [
                                *selected_unit.get("instructions", ()),  # noqa: B023
                                *instructions,
                            ]
                        request = self._unit_request(unit, user_request, use_unified, operation)  # noqa: B023
                        return unit, request

                    def prepare_identity(
                        arguments: Mapping[str, Any] | None = None,
                    ) -> Mapping[str, Any]:
                        nonlocal recovery_bindings, circe_atlas_bindings, circe_gaia_input_key
                        nonlocal circe_destination, polaris_selected_self, circe_properties
                        nonlocal circe_vesta_output, circe_nova, circe_atenea
                        if recovery_bindings is None:
                            recovery_bindings = invoke(
                                "atlas.bindings",
                                bindings_call,  # noqa: B023
                                hermes,  # noqa: B023
                                result,  # noqa: B023
                            )
                        if circe_atlas_bindings is None:
                            circe_atlas_bindings = tuple(
                                dict(row)
                                for row in recovery_bindings  # noqa: B023
                            )
                        gaia_unit, _request = supplemental_unit(arguments or {})
                        gaia_input_key = json.dumps(
                            {
                                "unit": gaia_unit,
                                "request": user_request,  # noqa: B023
                                "hermes": hermes,  # noqa: B023
                                "atlas_result": result,  # noqa: B023
                                "atlas_bindings": circe_atlas_bindings,
                            },
                            ensure_ascii=False,
                            sort_keys=True,
                            default=str,
                        )
                        if gaia_input_key != circe_gaia_input_key and any(
                            row.get("state") == "unresolved" for row in circe_atlas_bindings
                        ):
                            previous_bindings = recovery_bindings
                            recovery_bindings = invoke(
                                "gaia",
                                typed_gaia,  # noqa: B023
                                hermes,  # noqa: B023
                                [dict(row) for row in circe_atlas_bindings],
                                user_request,  # noqa: B023
                                gaia_unit,
                            )
                            circe_gaia_input_key = gaia_input_key
                            if recovery_bindings != previous_bindings:
                                # Prepared consumers depend on Atlas/Gaia bindings. Let
                                # the normal downstream preparation recalculate them.
                                circe_destination = None
                                polaris_selected_self = False
                                circe_properties = None
                                circe_vesta_output = None
                                circe_nova = None
                                circe_atenea = None
                        output = {"bindings": list(recovery_bindings)}
                        circe_prepared_outputs["gaia"] = output  # noqa: B023
                        return output

                    def prepare_identity_bindings() -> None:
                        nonlocal recovery_bindings, circe_atlas_bindings
                        if recovery_bindings is None:
                            recovery_bindings = invoke(
                                "atlas.bindings",
                                bindings_call,  # noqa: B023
                                hermes,  # noqa: B023
                                result,  # noqa: B023
                            )
                        if circe_atlas_bindings is None:
                            circe_atlas_bindings = tuple(
                                dict(row)
                                for row in recovery_bindings  # noqa: B023
                            )

                    def prepare_destination(arguments: Mapping[str, Any]) -> Mapping[str, Any]:
                        nonlocal circe_destination, polaris_selected_self
                        stage_unit, _request = supplemental_unit(arguments)
                        prepare_identity_bindings()
                        provisional_refs = tuple(
                            {
                                "ref": f"r{index}",
                                "mention": row.get("mention"),
                                "description": row.get("description"),
                                "candidate_types": (
                                    [binding.get("type")]
                                    if recovery_bindings  # noqa: B023
                                    and index < len(recovery_bindings)  # noqa: B023
                                    and isinstance(binding.get("type"), str)
                                    else []
                                ),
                                "self_claim": row.get("self_claim"),
                            }
                            for index, row in enumerate(hermes.get("references", ()))  # noqa: B023
                            for binding in (
                                (recovery_bindings[index],)  # noqa: B023
                                if recovery_bindings and index < len(recovery_bindings)  # noqa: B023
                                else ({},)
                            )
                        )
                        circe_destination = invoke(
                            "polaris",
                            polaris_stage,  # noqa: B023
                            stage_unit,
                            hermes,  # noqa: B023
                            provisional_refs,
                            temporal_interpretation,  # noqa: B023
                        )
                        polaris_selected_self = (
                            isinstance(circe_destination, Mapping)
                            and circe_destination.get("destination") == "self"
                        )
                        circe_prepared_outputs["polaris"] = circe_destination  # noqa: B023
                        return circe_destination

                    def prepare_properties(arguments: Mapping[str, Any]) -> Mapping[str, Any]:
                        nonlocal circe_atenea, recovery_bindings, circe_vesta_output
                        stage_unit, request = supplemental_unit(arguments)
                        prepare_identity_bindings()
                        if circe_atenea is None:
                            raw_types = (
                                invoke("atenea", atenea_call, hermes, unit_request)  # noqa: B023
                                if callable(atenea_call)  # noqa: B023
                                and any(
                                    row.get("state") == "unresolved"
                                    for row in recovery_bindings  # noqa: B023
                                )
                                else None
                            )
                            classifications = []
                            for index, binding in enumerate(recovery_bindings):  # noqa: B023
                                types = (
                                    [binding["type"]]
                                    if binding.get("state") in {"existing", "self", "new"}
                                    else list(
                                        dict.fromkeys(
                                            member["type"] for member in binding.get("members", ())
                                        )
                                    )
                                    if binding.get("state") == "collection"
                                    else _proposed_types(raw_types, index)
                                )
                                classifications.append({"reference_index": index, "types": types})
                            circe_atenea = {"classifications": classifications}
                        circe_vesta_output = invoke(
                            "vesta_properties",
                            vesta_stage,  # noqa: B023
                            hermes,  # noqa: B023
                            stage_unit,
                            circe_atenea,
                            request,
                            temporal_interpretation,  # noqa: B023
                            operation,  # noqa: B023
                            recovery_bindings,  # noqa: B023
                        )
                        circe_prepared_outputs["vesta"] = circe_vesta_output  # noqa: B023
                        return circe_vesta_output

                    def prepare_facts(arguments: Mapping[str, Any]) -> Mapping[str, Any]:
                        nonlocal circe_nova
                        if recovery_bindings is None or any(  # noqa: B023
                            row.get("state") == "unresolved"
                            for row in recovery_bindings  # noqa: B023
                        ):
                            prepare_identity()
                        if circe_destination is None:  # noqa: B023
                            prepare_destination({"instructions": []})  # noqa: B023
                        stage_unit, _request = supplemental_unit(arguments)
                        circe_nova = invoke(
                            "nova_facts",
                            nova_stage,  # noqa: B023
                            hermes,  # noqa: B023
                            stage_unit,
                            temporal_interpretation,  # noqa: B023
                            circe_destination,  # noqa: B023
                            recovery_bindings,  # noqa: B023
                        )
                        circe_prepared_outputs["nova"] = circe_nova  # noqa: B023
                        return circe_nova

                    function_handlers: dict[
                        str, Callable[[Mapping[str, Any]], Mapping[str, Any]]
                    ] = {
                        "read_atlas": lambda args: atlas_tool("read_atlas", args),
                        "read_atomic_facts": lambda args: atlas_tool("read_atomic_facts", args),
                    }
                    if unresolved_bindings and callable(typed_gaia):
                        function_handlers["prepare_gaia"] = lambda args: prepare_identity(args)
                    if "prepare_polaris" in available_tools:
                        function_handlers["prepare_polaris"] = prepare_destination
                    if "prepare_vesta" in available_tools:
                        function_handlers["prepare_vesta"] = prepare_properties
                    if "prepare_nova" in available_tools:
                        function_handlers["prepare_nova"] = prepare_facts

                    def dispatch_circe_tool(
                        name: str, arguments: Mapping[str, Any]
                    ) -> Mapping[str, Any]:
                        handler = function_handlers.get(name)  # noqa: B023
                        if handler is None:
                            raise ValueError("Circe requested an unavailable function")
                        output = handler(arguments)
                        if name == "prepare_gaia":
                            newly_available = set()
                            if selected_unit.get("fact") is not None:  # noqa: B023
                                newly_available.update({"prepare_polaris", "prepare_nova"})
                            newly_available.add("prepare_vesta")
                            present = {tool["name"] for tool in circe_function_tools}  # noqa: B023
                            circe_function_tools.extend(  # noqa: B023
                                all_circe_function_tools[tool_name]  # noqa: B023
                                for tool_name in newly_available
                                if tool_name in all_circe_function_tools  # noqa: B023
                                and tool_name not in present
                            )
                        return output

                    while True:
                        circe_arguments = {
                            "unit": selected_unit,
                            "message": unit_request if len(unit_rows) > 1 else user_request,
                            "hermes": hermes,
                            "temporal_interpretation": temporal_interpretation,
                            "atlas_result": result,
                            "atlas_evidence": tuple(atlas_evidence),
                            "prior_results": dependency_results,
                            "reference_time": self.reference_time,
                            "function_tools": circe_function_tools,
                            "function_dispatch": dispatch_circe_tool,
                        }
                        if self.review_feedback is not None:
                            circe_arguments["review_feedback"] = self.review_feedback
                        circe = invoke(
                            "circe",
                            partial(circe_call, **circe_arguments),
                        )
                        if circe.get("status") != "needs_evidence":
                            break
                        progressed = False
                        for requested in circe.get("actions", ()):
                            capability = requested.get("capability")
                            if capability not in {"atlas", "atlas_atomic"}:
                                continue
                            instructions = requested.get("instructions", ())
                            question = "\n".join(instructions)
                            note_ids = requested.get("note_ids", ())
                            key = (capability, question, tuple(sorted(set(note_ids))))
                            if not question or key in completed_requests:
                                continue
                            completed_requests.add(key)
                            preparation = {
                                "operation": "READ",
                                "luna": None,
                                "kronos": None,
                                "confirmed_note_ids": tuple(confirmed_note_ids),
                            }
                            if capability == "atlas_atomic":
                                preparation["select_facts"] = True
                                scoped_ids = (
                                    tuple(dict.fromkeys(note_ids))
                                    if isinstance(note_ids, (list, tuple))
                                    else ()
                                )
                                if scoped_ids and all(
                                    isinstance(note_id, str) and note_id in confirmed_note_ids
                                    for note_id in scoped_ids
                                ):
                                    preparation["direct_atomic_note_ids"] = scoped_ids
                            recovered = invoke("atlas.internal", recovery, question, preparation)
                            recovered_results.append(recovered)
                            if recovered.get("status") == "resolved":
                                confirmed_note_ids.update(recovered.get("member_ids", ()))
                            atlas_evidence.extend(getattr(self.adapters, "last_atlas_evidence", ()))
                            atlas_evidence.append(
                                {
                                    "tool_name": "atlas_read_result",
                                    "output": recovered,
                                    "request": {"instructions": instructions, "note_ids": note_ids},
                                    "completed": True,
                                }
                            )
                            progressed = True
                        if not progressed:
                            return PlannerClarification(
                                "CIRCE_CLARIFICATION", circe.get("explanation")
                            )
                    status = circe.get("status")
                    if status == "clarify":
                        return PlannerClarification("CIRCE_CLARIFICATION", circe.get("explanation"))
                    if status == "unsupported":
                        return PlannerClarification(
                            "UNREPRESENTABLE_REQUEST", circe.get("explanation")
                        )
                    if status == "no_op":
                        no_op_messages.append(circe.get("explanation") or "No changes were made.")
                        continue
                    circe_destination = circe.get("resolved_destination") or circe_destination
                    circe_properties = circe.get("resolved_properties") or circe_properties
                    if status == "plan":
                        actions = circe.get("actions", ())
                        core_actions = [
                            action
                            for action in actions
                            if action.get("capability")
                            in {
                                "core_delete_fact",
                                "core_delete_note",
                                "core_replace_fact",
                                "core_move_fact",
                            }
                        ]
                        replacing = any(
                            action.get("capability") == "core_replace_fact"
                            for action in core_actions
                        )
                        moving = any(
                            action.get("capability") == "core_move_fact" for action in core_actions
                        )
                        if core_actions:
                            allowed_companions = {"nova"} if replacing else set()
                            if len(core_actions) != 1 or any(
                                action.get("capability")
                                not in allowed_companions | {core_actions[0].get("capability")}
                                for action in actions
                            ):
                                return PlannerClarification(
                                    "UNREPRESENTABLE_REQUEST",
                                    "The requested combination of Core effects is not connected yet.",
                                )
                            # Lower only the exact, singular operation and its actual Atlas evidence.
                            # Revision/hash for an ordinary note are technical Core inputs, not AI output.
                            if not replacing and selected_unit.get("fact") is not None:
                                return PlannerClarification(
                                    "UNREPRESENTABLE_REQUEST",
                                    "Mixed recording and deletion in one unit are not connected yet.",
                                )
                            deletion = core_actions[0]
                            core_capability = deletion.get("capability")
                            if core_capability == "core_delete_note":
                                confirmed_ids = {
                                    note_id
                                    for row in result.get("reference_results", ())
                                    if row.get("status") == "resolved"
                                    for note_id in row.get("member_ids", ())
                                }
                                confirmed_ids.update(
                                    note_id
                                    for row in recovered_results
                                    if row.get("status") == "resolved"
                                    for note_id in row.get("member_ids", ())
                                )
                                note_ids = deletion.get("note_ids", ())
                                if len(note_ids) != 1 or note_ids[0] not in confirmed_ids:
                                    return PlannerClarification(
                                        "CIRCE_CLARIFICATION",
                                        "No se ha identificado una única nota para eliminar.",
                                    )
                                planned_actions.append(DirectDeleteAction(note_ids[0]))
                            else:
                                targets = deletion.get("fact_targets", ())
                                if len(targets) != 1:
                                    return PlannerClarification(
                                        "CIRCE_CLARIFICATION",
                                        "No se ha identificado una única ocurrencia para eliminar.",
                                    )
                                target = targets[0]
                                # Only actual atomic retrieval provides a durable locator and its snapshot.
                                matches = {
                                    (evidence["revision"], evidence["source_hash"])
                                    for row in recovered_results
                                    if row.get("status") == "resolved"
                                    for evidence in row.get("fact_evidence", ())
                                    if evidence.get("note_id") == target["note_id"]
                                    and any(
                                        item.get("fact_locator") == target["fact_locator"]
                                        for item in evidence.get("atomic_facts", ())
                                    )
                                    and (
                                        row.get("atomic_scope_confirmed") is True
                                        or any(
                                            item == target for item in row.get("selected_facts", ())
                                        )
                                    )
                                }
                                if len(matches) != 1:
                                    return PlannerClarification(
                                        "CIRCE_CLARIFICATION",
                                        "No se ha recuperado una ocurrencia editable exacta para eliminar.",
                                    )
                                revision, source_hash = next(iter(matches))
                                if moving:
                                    confirmed_ids = {
                                        note_id
                                        for row in result.get("reference_results", ())
                                        if row.get("status") == "resolved"
                                        for note_id in row.get("member_ids", ())
                                    }
                                    confirmed_ids.update(
                                        note_id
                                        for row in recovered_results
                                        if row.get("status") == "resolved"
                                        for note_id in row.get("member_ids", ())
                                    )
                                    destination_ids = deletion.get("note_ids", ())
                                    if (
                                        len(destination_ids) != 1
                                        or destination_ids[0] == target["note_id"]
                                        or destination_ids[0] not in confirmed_ids
                                    ):
                                        return PlannerClarification(
                                            "CIRCE_CLARIFICATION",
                                            "No se ha identificado una única nota de destino confirmada.",
                                        )
                                    planned_actions.append(
                                        DirectMoveAction(
                                            target["note_id"],
                                            destination_ids[0],
                                            target["fact_locator"],
                                            revision,
                                            source_hash,
                                        )
                                    )
                                elif replacing:
                                    replacement = circe.get("replacement_fact")
                                    if circe_nova is not None and isinstance(
                                        circe_nova.get("fact"), Mapping
                                    ):
                                        replacement = circe_nova["fact"].get("text")
                                    if not isinstance(replacement, str) or not replacement.strip():
                                        return PlannerClarification(
                                            "CIRCE_CLARIFICATION", "Falta el texto de reemplazo."
                                        )
                                    replacement_bindings = recovery_bindings or invoke(
                                        "atlas.bindings",
                                        self.adapters.atlas_write_bindings,
                                        hermes,
                                        result,
                                    )
                                    if circe_nova is None and any(
                                        action.get("capability") == "nova" for action in actions
                                    ):
                                        owner_ref = next(
                                            (
                                                row["ref"]
                                                for row in replacement_bindings
                                                if row.get("stable_id") == target["note_id"]
                                                and row.get("state") in {"existing", "self"}
                                            ),
                                            None,
                                        )
                                        nova_unit = {
                                            "fact": replacement,
                                            "instructions": list(
                                                actions[0].get("instructions", ())
                                            ),
                                        }
                                        nova = invoke(
                                            "nova_facts",
                                            self.adapters.nova_facts_prepared,
                                            hermes,
                                            nova_unit,
                                            temporal_interpretation,
                                            {"destination": owner_ref, "calendar_date": None}
                                            if owner_ref
                                            else None,
                                            replacement_bindings,
                                        )
                                        if nova.get("clarification") is not None or not isinstance(
                                            nova.get("fact"), Mapping
                                        ):
                                            return PlannerClarification(
                                                "WRITE_CLARIFICATION", nova.get("clarification")
                                            )
                                        replacement = nova["fact"]["text"]
                                    planned_actions.append(
                                        DirectReplaceAction(
                                            target["note_id"],
                                            target["fact_locator"],
                                            revision,
                                            source_hash,
                                            replacement,
                                            tuple(
                                                {
                                                    key: row[key]
                                                    for key in (
                                                        "ref",
                                                        "state",
                                                        "stable_id",
                                                        "type",
                                                        "mention",
                                                        "name",
                                                    )
                                                    if key in row
                                                }
                                                for row in replacement_bindings
                                                if row.get("state") in {"existing", "self", "plain"}
                                            ),
                                        )
                                    )
                                else:
                                    planned_actions.append(
                                        DirectDeleteAction(
                                            target["note_id"],
                                            target["fact_locator"],
                                            revision,
                                            source_hash,
                                        )
                                    )
                            continue
                        capabilities = {action.get("capability") for action in actions}
                        connected_write_capabilities = {
                            "gaia",
                            "polaris",
                            "vesta",
                            "nova",
                            "core_record",
                        }
                        if "core_record" not in capabilities or not capabilities.issubset(
                            connected_write_capabilities
                        ):
                            return PlannerClarification(
                                "UNREPRESENTABLE_REQUEST",
                                "The requested capability is not connected yet.",
                            )
                        for action in actions:
                            capability = action.get("capability")
                            if capability in {"gaia", "polaris", "vesta", "nova"}:
                                circe_supplemental.setdefault(capability, []).extend(
                                    action.get("instructions", ())
                                )
                        if circe_supplemental.get("gaia") and callable(typed_gaia):
                            prepare_identity({"instructions": circe_supplemental["gaia"]})
                        if circe_supplemental.get("polaris"):
                            prepare_destination({"instructions": circe_supplemental["polaris"]})
                        if circe_supplemental.get("vesta"):
                            prepare_properties({"instructions": circe_supplemental["vesta"]})
                        if circe_supplemental.get("nova"):
                            prepare_facts({"instructions": circe_supplemental["nova"]})
            typed_gaia = getattr(self.adapters, "gaia_typed", None)
            if recovery_bindings is None and combined_write:
                recovery_bindings = invoke(
                    "atlas.bindings", self.adapters.atlas_write_bindings, hermes, result
                )
            used_typed_gaia = combined_write and "gaia" in circe_prepared_outputs
            used_typed_gaia = used_typed_gaia or (
                combined_write
                and callable(typed_gaia)
                and any(row["state"] == "unresolved" for row in recovery_bindings)
            )
            if used_typed_gaia:
                if "gaia" not in circe_prepared_outputs:
                    recovery_bindings = invoke(
                        "gaia",
                        typed_gaia,
                        hermes,
                        recovery_bindings,
                        user_request,
                        selected_unit,
                    )
            needs_type = not combined_write or any(
                row["state"] == "unresolved" for row in recovery_bindings
            )
            atenea = (
                invoke("atenea", atenea_call, hermes, unit_request)
                if needs_type and callable(atenea_call)
                else None
            )
            if combined_write and circe_atenea is None:
                # Use canonical existing types and Gaia's proposed new types.
                # Preserve the temporary type projection for Vesta/Polaris.
                classifications = []
                for index, binding in enumerate(recovery_bindings):
                    if binding["state"] in {"existing", "self", "new"}:
                        types = [binding["type"]]
                    elif binding["state"] == "collection":
                        types = list(dict.fromkeys(member["type"] for member in binding["members"]))
                    else:
                        types = _proposed_types(atenea, index)
                    classifications.append({"reference_index": index, "types": types})
                atenea = {"classifications": classifications}
            elif circe_atenea is not None:
                atenea = circe_atenea
            provisional_refs = tuple(
                {
                    "ref": f"r{index}",
                    "mention": row.get("mention"),
                    "description": row.get("description"),
                    "candidate_types": _proposed_types(atenea, index),
                    "self_claim": row.get("self_claim"),
                }
                for index, row in enumerate(hermes.get("references", ()))
                if isinstance(row, Mapping)
            )
            polaris_call = getattr(self.adapters, "polaris", None)
            vesta_call = getattr(self.adapters, "vesta_prepared", None)
            prepare_destination = (
                operation == "WRITE"
                and selected_unit.get("fact") is not None
                and callable(polaris_call)
            )
            prepared_destination = circe_destination
            prepared_properties = (
                {"properties": circe_properties}
                if circe_properties is not None
                else circe_vesta_output
            )
            prepared_nova = circe_nova
            nova_prepared_call = getattr(self.adapters, "nova_facts_prepared", None)
            prepare_nova = (
                operation == "WRITE"
                and selected_unit.get("fact") is not None
                and callable(nova_prepared_call)
            )
            if prepare_destination or callable(vesta_call) or prepare_nova:
                with ThreadPoolExecutor(
                    max_workers=3, thread_name_prefix="odyssey-prepare"
                ) as pool:
                    polaris_unit = dict(selected_unit)
                    if circe_supplemental.get("polaris"):
                        polaris_unit["instructions"] = [
                            *selected_unit.get("instructions", ()),
                            *circe_supplemental["polaris"],
                        ]
                    vesta_unit = dict(selected_unit)
                    if circe_supplemental.get("vesta"):
                        vesta_unit["instructions"] = [
                            *selected_unit.get("instructions", ()),
                            *circe_supplemental["vesta"],
                        ]
                    vesta_request = (
                        self._unit_request(vesta_unit, user_request, use_unified, operation)
                        if circe_supplemental.get("vesta")
                        else unit_request
                    )
                    nova_unit = dict(selected_unit)
                    if circe_supplemental.get("nova"):
                        nova_unit["instructions"] = [
                            *selected_unit.get("instructions", ()),
                            *circe_supplemental["nova"],
                        ]
                    destination_future = (
                        pool.submit(
                            invoke,
                            "polaris",
                            polaris_call,
                            polaris_unit,
                            hermes,
                            provisional_refs,
                            temporal_interpretation,
                        )
                        if prepare_destination and prepared_destination is None
                        else None
                    )
                    properties_future = (
                        pool.submit(
                            invoke,
                            "vesta_properties",
                            vesta_call,
                            hermes,
                            vesta_unit,
                            atenea,
                            vesta_request,
                            temporal_interpretation,
                            operation,
                            *((recovery_bindings,) if combined_write else ()),
                        )
                        if callable(vesta_call) and prepared_properties is None
                        else None
                    )
                    if destination_future is not None:
                        prepared_destination = destination_future.result()
                        polaris_selected_self = (
                            isinstance(prepared_destination, Mapping)
                            and prepared_destination.get("destination") == "self"
                        )
                    nova_future = (
                        pool.submit(
                            invoke,
                            "nova_facts",
                            nova_prepared_call,
                            hermes,
                            nova_unit,
                            temporal_interpretation,
                            prepared_destination,
                            *((recovery_bindings,) if combined_write else ()),
                        )
                        if prepare_nova
                        and prepared_nova is None
                        and not _nova_requires_atlas_bindings(prepared_destination, hermes)
                        else None
                    )
                    if properties_future is not None:
                        prepared_properties = properties_future.result()
                    if nova_future is not None:
                        prepared_nova = nova_future.result()
            prepared = PreparedWriteUnit(
                operation=operation,
                unit_index=unit_index,
                unit=selected_unit,
                message=unit_request,
                hermes=hermes,
                atenea=atenea,
                temporal=temporal_interpretation
                if isinstance(temporal_interpretation, Mapping)
                else None,
                polaris=prepared_destination,
                nova=prepared_nova,
                vesta=prepared_properties,
            )
            # The first vault-aware boundary is Atlas. Downstream consumers use this explicit
            # prepared value so future queue integration has a stable phase seam.
            atlas_prepared = getattr(self.adapters, "atlas_prepared", None)
            search_criteria = (
                prepared_properties.get("search_criteria", ())
                if isinstance(prepared_properties, Mapping)
                else ()
            )
            self._last_search_criteria = tuple(search_criteria)
            self._last_temporal_interpretation = prepared.temporal
            if combined_write:
                bindings = recovery_bindings
            elif callable(atlas_prepared):
                bindings = invoke(
                    "atlas",
                    atlas_prepared,
                    prepared.hermes,
                    prepared.message,
                    prepared.atenea,
                    search_criteria,
                    user_request,
                    prepared.temporal,
                )
            else:
                bindings = (
                    invoke(
                        "atlas",
                        self.adapters.atlas,
                        prepared.hermes,
                        prepared.message,
                        prepared.atenea,
                    )
                    if callable(atenea_call)
                    else invoke("atlas", self.adapters.atlas, prepared.hermes, prepared.message)
                )
            if operation == "READ":
                atlas_read = getattr(self.adapters, "atlas_read", None)
                apolo = getattr(self.adapters, "apolo", None)
                if callable(atlas_read) and callable(apolo):
                    # Atlas owns the selected IDs and their knowledge. READ does not
                    # turn scoped identification criteria into global result filters.
                    question = unit_request if len(unit_rows) > 1 else user_request
                    knowledge = invoke("atlas.knowledge", atlas_read, bindings, question)
                    answer = invoke(
                        "apolo",
                        apolo,
                        question,
                        knowledge,
                        bindings,
                        search_criteria,
                        prepared.temporal,
                    )
                    planned_actions.append(
                        RetrieveAction(
                            SelectionCriteria(None, question, None, (), None),
                            atlas_context=knowledge,
                            apolo=answer,
                        )
                    )
                    self._record_skipped_after("atlas", "READ_ATLAS_APOLO")
                    continue
                references = [
                    str(item.get("name") or item.get("mention") or "")
                    for item in bindings
                    if item.get("state") in {"existing", "self"}
                ]
                query = str(prepared.hermes.get("proposition") or unit_request)
                if search_criteria:
                    query += "\n" + json.dumps(
                        search_criteria, ensure_ascii=False, separators=(",", ":")
                    )
                filters = tuple(
                    ContextFilter(row["field"], row["operator"], row["value"])
                    for row in search_criteria
                    if isinstance(row, Mapping)
                    and isinstance(row.get("field"), str)
                    and isinstance(row.get("operator"), str)
                    and row.get("operator") != "identify"
                    and row.get("value") is not None
                )
                expressions = (
                    prepared.temporal.get("expressions")
                    if isinstance(prepared.temporal, Mapping)
                    else None
                )
                if isinstance(expressions, list) and expressions:
                    query += "\n" + json.dumps(
                        expressions, ensure_ascii=False, separators=(",", ":")
                    )
                if references:
                    query = query + "\n" + "\n".join(references)
                plan = RequestPlan(
                    actions=(
                        RetrieveAction(
                            SelectionCriteria(
                                entity=None,
                                query=query,
                                type=None,
                                filters=filters,
                                link_scope=None,
                            )
                        ),
                    ),
                    limitations=(),
                    presentation_intent="note_set",
                )
                self._record_skipped_after("atlas", "READ_RETRIEVAL_PLAN")
                planned_actions.extend(plan.actions)
                continue
            if operation != "WRITE":
                self._record_skipped_after("atlas", "ORFEO_NOT_WRITE")
                return PlannerClarification("WRITE_STAGE_NOT_WRITE")
            if any(item.get("state") == "unresolved" for item in bindings) and not used_typed_gaia:
                gaia_prepared = getattr(self.adapters, "gaia_prepared", None)
                if callable(gaia_prepared):
                    bindings = invoke(
                        "gaia",
                        gaia_prepared,
                        prepared.hermes,
                        bindings,
                        unit_request,
                        prepared.atenea,
                    )
                else:
                    bindings = invoke(
                        "gaia", self.adapters.gaia, prepared.hermes, bindings, unit_request
                    )
            elif not used_typed_gaia:
                self._record_trace("gaia", "skipped", {"reason": "NO_UNRESOLVED_REFERENCES"})
            unbound_mentions = tuple(
                {
                    key: item[key]
                    for key in ("ref", "mention", "description", "state")
                    if key in item
                }
                for item in bindings
                if item.get("state") == "plain"
            )
            bindings = tuple(item for item in bindings if item.get("state") != "plain")
            self._last_communication_bindings = tuple(bindings)

            polaris_call = getattr(self.adapters, "polaris", None)
            destination: Mapping[str, Any] | None = prepared_destination
            if (
                destination is None
                and callable(polaris_call)
                and selected_unit.get("fact") is not None
            ):
                destination = invoke(
                    "polaris",
                    polaris_call,
                    selected_unit,
                    prepared.hermes,
                    bindings,
                    prepared.temporal,
                )
                polaris_selected_self = (
                    destination.get("destination") == "self"
                    if isinstance(destination, Mapping)
                    else False
                )
            elif destination is None and callable(polaris_call):
                destination = {"destination": None, "calendar_date": None}

            if (
                callable(polaris_call)
                and selected_unit.get("fact") is not None
                and (not isinstance(destination, Mapping) or destination.get("destination") is None)
            ):
                self._record_trace("core.lowering", "skipped", {"reason": "NO_DESTINATION"})
                return PlannerClarification("WRITE_DESTINATION_UNRESOLVED")

            if (
                destination is not None
                and destination.get("destination") == "self"
                and not polaris_selected_self
            ):
                self._record_trace(
                    "core.lowering", "skipped", {"reason": "SELF_NOT_SELECTED_BY_POLARIS"}
                )
                return PlannerClarification("WRITE_DESTINATION_UNRESOLVED")

            if (
                prepare_nova
                and prepared_nova is None
                and _nova_requires_atlas_bindings(destination, hermes)
            ):
                # Polaris can select a collection or multiple owners before Atlas,
                # but Nova needs their actual bindings to produce owner-specific facts.
                # Defer this single existing call; never rerun a prepared Nova result.
                prepared_nova = invoke(
                    "nova_facts",
                    nova_prepared_call,
                    hermes,
                    nova_unit,
                    temporal_interpretation,
                    destination,
                    (*bindings, *unbound_mentions),
                )

            resolved_nova = getattr(self.adapters, "nova_facts_resolved", None)
            if prepared_nova is not None:
                facts = prepared_nova
            elif (
                use_unified
                and combined_write
                and "fact" in selected_unit
                and selected_unit["fact"] is None
            ):
                # Orfeo explicitly declared no assertion. There is no fact to redact;
                # pass the empty factual component to Core, not a fabricated Nova response.
                facts = {"fact": None, "clarification": None}
                self._record_trace("nova_facts", "skipped", {"reason": "NO_FACT_IN_UNIT"})
            elif callable(resolved_nova):
                facts = invoke(
                    "nova_facts",
                    resolved_nova,
                    prepared.hermes,
                    bindings,
                    unbound_mentions,
                    unit_request,
                    selected_unit,
                    prepared.temporal,
                    destination,
                )
            elif use_kronos and not callable(polaris_call):
                facts = invoke(
                    "nova_facts",
                    self.adapters.nova_facts_kronos,
                    prepared.hermes,
                    bindings,
                    unbound_mentions,
                    unit_request,
                    prepared.temporal,
                )
            elif not callable(polaris_call):
                facts = invoke(
                    "nova_facts",
                    self.adapters.nova_facts,
                    prepared.hermes,
                    bindings,
                    unbound_mentions,
                    unit_request,
                )
            if destination is not None and isinstance(facts.get("fact"), Mapping):
                facts = {
                    **facts,
                    "destination": destination.get("destination"),
                    "calendar_date": destination.get("calendar_date"),
                }
            if facts.get("clarification") is not None:
                self._record_trace("vesta_properties", "skipped", {"reason": "FACTS_CLARIFICATION"})
                self._record_trace("core.lowering", "skipped", {"reason": "FACTS_CLARIFICATION"})
                return PlannerClarification("WRITE_CLARIFICATION")

            # A null fact is a valid empty-note request; Properties still runs for all valid Facts.
            if prepared_properties is not None:
                properties = prepared_properties
            elif use_kronos:
                properties = invoke(
                    "vesta_properties",
                    self.adapters.vesta_properties_kronos,
                    prepared.hermes,
                    bindings,
                    unbound_mentions,
                    facts,
                    unit_request,
                    prepared.temporal,
                )
            else:
                properties = invoke(
                    "vesta_properties",
                    self.adapters.vesta_properties,
                    prepared.hermes,
                    bindings,
                    unbound_mentions,
                    facts,
                    unit_request,
                )
            lowering_bindings = bindings
            lowering_destination = (
                destination.get("destination") if destination is not None else None
            )
            resolve_authenticated_self = getattr(self.adapters, "authenticated_self_binding", None)
            authenticated_self = (
                invoke("self_binding", resolve_authenticated_self)
                if callable(resolve_authenticated_self)
                else None
            )
            authenticated_self_ref = None
            if (
                isinstance(authenticated_self, Mapping)
                and isinstance(authenticated_self.get("stable_id"), str)
                and authenticated_self.get("type") == "person"
                and isinstance(authenticated_self.get("name"), str)
            ):
                from odyssey_runtime.write_stages import authenticated_self_reference

                authenticated_self_ref = authenticated_self_reference(
                    prepared.hermes,
                    (*bindings, *unbound_mentions),
                    authenticated_self,
                )
            fact_text = (
                facts.get("fact", {}).get("text")
                if isinstance(facts.get("fact"), Mapping)
                else None
            )
            nova_consumes_self = (
                authenticated_self_ref is not None
                and any(
                    f"{{{authenticated_self_ref}|" in text
                    or f"{{{authenticated_self_ref}}}" in text
                    for text in ((fact_text,) if isinstance(fact_text, str) else ())
                    + tuple(
                        row["text"]
                        for row in facts.get("owner_facts", ())
                        if isinstance(row, Mapping) and isinstance(row.get("text"), str)
                    )
                )
                if authenticated_self_ref is not None
                else False
            )
            implicit_fact_references: tuple[FactReference, ...] = ()
            # self_role is global; it cannot safely assign SELF to selected owners
            # independently, so distributed owner_facts rely only on their own refs.
            if (
                isinstance(fact_text, str)
                and not facts.get("owner_facts")
                and facts.get("self_role") == "participant"
                and isinstance(authenticated_self, Mapping)
                and isinstance(authenticated_self.get("stable_id"), str)
                and not nova_consumes_self
                and lowering_destination != "self"
            ):
                implicit_fact_references = (
                    FactReference(
                        role="implicit_self_participant",
                        mention=None,
                        target_id=authenticated_self["stable_id"],
                    ),
                )
            if lowering_destination == "self" and authenticated_self_ref is None:
                self._record_trace(
                    "core.lowering", "skipped", {"reason": "AUTHENTICATED_SELF_UNAVAILABLE"}
                )
                return PlannerClarification("WRITE_DESTINATION_UNRESOLVED")
            if authenticated_self_ref is not None:
                matching_self = next(
                    (
                        item
                        for item in bindings
                        if item.get("stable_id") == authenticated_self["stable_id"]
                        and item.get("state") in {"existing", "self"}
                    ),
                    None,
                )
                self_is_collection_member = any(
                    member.get("stable_id") == authenticated_self["stable_id"]
                    for binding in bindings
                    if binding.get("state") == "collection"
                    for member in binding.get("members", ())
                )
                lowering_bindings = tuple(bindings)
                if matching_self is not None:
                    lowering_bindings = tuple(
                        {**item, "state": "self"}
                        if item.get("ref") == matching_self.get("ref")
                        else item
                        for item in bindings
                    )
                    if lowering_destination == "self":
                        lowering_destination = matching_self.get("ref")
                elif not self_is_collection_member:
                    lowering_bindings = (
                        *bindings,
                        {
                            "ref": authenticated_self_ref,
                            "state": "self",
                            "stable_id": authenticated_self["stable_id"],
                            "type": "person",
                            "mention": authenticated_self["name"],
                            "name": authenticated_self["name"],
                        },
                    )
                if lowering_destination == "self":
                    lowering_destination = authenticated_self_ref
            extra_destinations = (
                tuple(
                    authenticated_self_ref
                    if ref == "self" and authenticated_self_ref is not None
                    else ref
                    for ref in destination.get("additional_destinations", ())
                )
                if destination is not None
                else ()
            )
            # Scope ownership comes from Polaris, not the wording model. Use the same
            # lowering contract for each scope and preserve per-fact SELF participation.
            additional_fact_results = []
            if destination is not None and destination.get("additional_fact_scopes"):

                def resolved_owner_ref(
                    ref: str | None, self_ref: str | None = authenticated_self_ref
                ) -> str | None:
                    return self_ref if ref == "self" and self_ref is not None else ref

                binding_states = {row.get("ref"): row.get("state") for row in lowering_bindings}
                for scope_index, scope in enumerate(destination["additional_fact_scopes"]):
                    scope_destination = resolved_owner_ref(scope.get("destination"))
                    if scope.get("only_if_new") and binding_states.get(scope_destination) != "new":
                        continue
                    scope_rows = []
                    implicit_by_owner = {}
                    for row in facts.get("scoped_facts", ()):
                        if row.get("scope_index") != scope_index:
                            continue
                        owner_ref = resolved_owner_ref(row.get("destination"))
                        text = row.get("text")
                        scope_rows.append({"destination": owner_ref, "text": text})
                        if (
                            isinstance(text, str)
                            and row.get("self_role") == "participant"
                            and authenticated_self_ref is not None
                            and owner_ref != authenticated_self_ref
                            and f"{{{authenticated_self_ref}|" not in text
                            and f"{{{authenticated_self_ref}}}" not in text
                        ):
                            implicit_by_owner[owner_ref] = (
                                FactReference(
                                    role="implicit_self_participant",
                                    mention=None,
                                    target_id=authenticated_self["stable_id"],
                                ),
                            )
                    additional_fact_results.append(
                        {
                            "fact": {
                                "destination": scope_destination,
                                "text": scope_rows[0]["text"] if scope_rows else None,
                            },
                            "owner_destinations": tuple(
                                resolved_owner_ref(ref)
                                for ref in scope.get("additional_destinations", ())
                            ),
                            "owner_facts": tuple(scope_rows),
                            "calendar_date": scope.get("calendar_date"),
                            "implicit_references_by_owner": implicit_by_owner,
                        }
                    )
            try:
                reference_unit_indexes: dict[str, int] = {}
                lowered = lower_write_proposal(
                    bindings=lowering_bindings,
                    plain_refs=frozenset(item["ref"] for item in unbound_mentions),
                    plain_mentions={item["ref"]: item["mention"] for item in unbound_mentions},
                    fact_result=(
                        {
                            **facts,
                            "owner_destinations": extra_destinations,
                            "fact": {
                                "destination": lowering_destination,
                                "text": (
                                    facts["fact"].get("text")
                                    if isinstance(facts.get("fact"), Mapping)
                                    else facts.get("owner_facts", [{}])[0].get("text")
                                    if facts.get("owner_facts")
                                    and isinstance(facts["owner_facts"][0], Mapping)
                                    else None
                                ),
                            },
                        }
                        if callable(polaris_call)
                        and (
                            isinstance(facts.get("fact"), Mapping) or bool(facts.get("owner_facts"))
                        )
                        else facts
                    ),
                    property_result=properties,
                    schema=self.schema,
                    calendar_date=destination.get("calendar_date")
                    if destination is not None
                    else None,
                    occurrence_date=(
                        None
                        if destination is not None
                        else facts.get("calendar_date")
                        if use_kronos
                        else (
                            prepared.hermes.get("occurred_at")
                            if isinstance(prepared.hermes.get("occurred_at"), str)
                            and len(prepared.hermes["occurred_at"]) == 10
                            else None
                        )
                    ),
                    reference_unit_indexes=reference_unit_indexes,
                    implicit_fact_references=implicit_fact_references,
                    additional_fact_results=additional_fact_results,
                    group_refs=frozenset(
                        f"r{index}"
                        for index, row in enumerate(hermes.get("references", ()))
                        if isinstance(row, Mapping) and row.get("cardinality") == "set"
                    ),
                )
            except Exception as error:
                self._record_trace(
                    "core.lowering",
                    "failed",
                    {"error_type": type(error).__name__, "error": str(error)},
                )
                raise
            self._record_trace("core.lowering", "completed", {"output": lowered})
            if isinstance(lowered, PlannerClarification):
                atlas_read = getattr(self.adapters, "atlas_read", None)
                if lowered.code == "WRITE_CLARIFICATION" and callable(atlas_read):
                    clarification_bindings = tuple(
                        item
                        for item in bindings
                        if item.get("state") in {"ambiguous", "unresolved"}
                    )
                    candidate_ids = tuple(
                        dict.fromkeys(
                            str(note_id)
                            for item in lowered.candidates
                            for note_id in item.get("candidate_ids", ())
                        )
                    )
                    if not candidate_ids:
                        candidate_ids = tuple(
                            dict.fromkeys(
                                str(note_id)
                                for item in clarification_bindings
                                for note_id in item.get("candidate_ids", ())
                            )
                        )
                    if candidate_ids:
                        knowledge = invoke(
                            "atlas.clarification_context", atlas_read, bindings, user_request
                        )
                        self._last_communication_knowledge = knowledge
                        note_by_id = {
                            item.id: item
                            for item in getattr(knowledge, "items", ())
                            if getattr(item, "id", None) in candidate_ids
                        }
                        options = tuple(
                            {
                                "id": note_id,
                                "label": note_by_id[note_id].primary_name,
                                "note_type": note_by_id[note_id].type,
                                "evidence": note_by_id[note_id].content[:320].strip(),
                            }
                            for note_id in candidate_ids
                            if note_id in note_by_id
                            and note_by_id[note_id].primary_name
                            and note_by_id[note_id].type
                        )
                        requested_reference = lowered.requested_reference or next(
                            (
                                item.get("mention")
                                for item in clarification_bindings
                                if isinstance(item.get("mention"), str)
                            ),
                            None,
                        )
                        lowered = PlannerClarification(
                            lowered.code,
                            lowered.message,
                            lowered.resume_plan,
                            options or lowered.candidates,
                            requested_reference,
                        )
                return lowered
            if operation == "WRITE" and shared_group_indexes and lowered.actions:
                action_index = len(planned_actions)
                candidate_targets: dict[int, list[tuple[int, int]]] = {}
                for ref, lowered_unit_index in reference_unit_indexes.items():
                    reference_index = (
                        int(ref[1:]) if ref.startswith("r") and ref[1:].isdigit() else -1
                    )
                    references = hermes.get("references", ())
                    if not 0 <= reference_index < len(references):
                        continue
                    reference = references[reference_index]
                    group_index = reference.get("shared_group_index")
                    if (
                        type(group_index) is int
                        and group_index in shared_group_indexes
                        and not reference.get("self_claim")
                        and reference.get("cardinality") != "set"
                    ):
                        target = (action_index, lowered_unit_index)
                        group_targets = candidate_targets.setdefault(group_index, [])
                        if target not in group_targets:
                            group_targets.append(target)
                self.last_shared_targets.update(
                    {
                        group_index: targets[0]
                        for group_index, targets in candidate_targets.items()
                        if len(targets) == 1
                    }
                )
            for lowered_action in lowered.actions:
                if isinstance(lowered_action, WriteAction):
                    reference_results = (
                        atlas_result_for_review.get("reference_results", ())
                        if atlas_result_for_review is not None
                        else ()
                    )
                    hermes_references = hermes.get("references", ())
                    identity_evidence = []
                    for evidence_row in reference_results:
                        if not isinstance(evidence_row, Mapping):
                            continue
                        ref = evidence_row.get("ref")
                        ref_index = (
                            int(ref[1:])
                            if isinstance(ref, str) and ref.startswith("r") and ref[1:].isdigit()
                            else -1
                        )
                        if not 0 <= ref_index < len(hermes_references):
                            continue
                        reference = hermes_references[ref_index]
                        if not isinstance(reference, Mapping):
                            continue
                        identity_evidence.append(
                            {
                                "ref": ref,
                                "mention": reference.get("mention"),
                                "description": reference.get("description"),
                                "status": evidence_row.get("status"),
                                "member_ids": list(evidence_row.get("member_ids", ())),
                                "candidate_ids": list(evidence_row.get("candidate_ids", ())),
                                "justification": evidence_row.get("explanation"),
                            }
                        )
                    self._write_review_scopes[id(lowered_action)] = {
                        "unit": dict(selected_unit),
                        "unit_message": unit_request,
                        "hermes": dict(prepared.hermes),
                        "atlas_identity_evidence": identity_evidence,
                        "authorized_new_identities": [
                            {
                                "unit_index": target_index,
                                "name": name,
                                "type": note_type,
                            }
                            for target_index, name, note_type in lowered_action.authorized_new_targets
                        ],
                        "temporal_interpretation": prepared.temporal,
                        "reference_time": dict(self.reference_time),
                        "unit_index": unit_index,
                    }
            planned_actions.extend(lowered.actions)
            plan_limitations.extend(
                item for item in lowered.limitations if item not in plan_limitations
            )

        if not planned_actions and no_op_messages:
            return RequestPlan((), (), no_op=True, no_op_message="\n".join(no_op_messages))
        presentation_intent = (
            "note_set"
            if any(
                isinstance(action, RetrieveAction) and action.atlas_context is None
                for action in planned_actions
            )
            else "answer"
        )
        return RequestPlan(
            actions=tuple(planned_actions),
            limitations=tuple(plan_limitations),
            presentation_intent=presentation_intent,
        )

    def _capture_adapter_evidence(self) -> None:
        snapshot = getattr(self.adapters, "diagnostic_snapshot", None)
        if callable(snapshot):
            calls, adapter_trace = snapshot()
        else:
            calls = getattr(self.adapters, "provider_calls", ())
            adapter_trace = getattr(self.adapters, "diagnostic_trace", None)
        if isinstance(calls, (tuple, list)) and all(
            isinstance(call, ProviderCallEvidence) for call in calls
        ):
            self.last_provider_calls = tuple(calls)
        usage_rows = [call.usage for call in self.last_provider_calls if call.usage]
        if usage_rows:
            totals = {
                key: sum(row.get(key, 0) for row in usage_rows)
                for key in ("input_tokens", "output_tokens", "total_tokens")
            }
            self.last_usage = {key: value for key, value in totals.items() if value > 0}
        if self.last_diagnostic_trace is not None:
            self.last_diagnostic_trace["adapter"] = (
                safe_diagnostic_value(adapter_trace) if isinstance(adapter_trace, Mapping) else {}
            )

    def _record_trace(self, stage: str, outcome: str, value: Any) -> None:
        if self.last_diagnostic_trace is None:
            return
        events = self.last_diagnostic_trace.setdefault("stages", [])
        events.append({"stage": stage, "outcome": outcome, "evidence": _trace_json(value)})

    def _record_skipped_after(self, stage: str, reason: str) -> None:
        """Record each downstream boundary omitted by one terminal planning decision."""
        order = ("luna", "atlas", "gaia", "nova_facts", "vesta_properties", "core.lowering")
        if stage not in order:
            return
        for downstream in order[order.index(stage) + 1 :]:
            self._record_trace(downstream, "skipped", {"reason": reason})


def _trace_json(value: Any) -> Any:
    """Convert typed Core proposals into JSON-compatible diagnostic evidence."""
    if isinstance(value, Enum):
        return value.value
    if is_dataclass(value) and not isinstance(value, type):
        return {field.name: _trace_json(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, Mapping):
        return {str(key): _trace_json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_trace_json(item) for item in value]
    return safe_diagnostic_value(value)


def _proposed_types(atenea: Mapping[str, Any] | None, reference_index: int) -> list[str]:
    if not isinstance(atenea, Mapping):
        return []
    classifications = atenea.get("classifications", ())
    for row in classifications:
        if isinstance(row, Mapping) and row.get("reference_index") == reference_index:
            types = row.get("types", ())
            if isinstance(types, Sequence) and not isinstance(types, (str, bytes)):
                return list(types)
    return []


def _nova_requires_atlas_bindings(
    destination: Mapping[str, Any] | None, hermes: Mapping[str, Any]
) -> bool:
    """Whether Polaris selected owners whose identities are unavailable before Atlas."""
    if not isinstance(destination, Mapping):
        return False
    if destination.get("additional_fact_scopes"):
        return True
    additional = destination.get("additional_destinations", ())
    if isinstance(additional, Sequence) and not isinstance(additional, (str, bytes)) and additional:
        return True
    selected = destination.get("destination")
    if not isinstance(selected, str) or not selected.startswith("r"):
        return False
    suffix = selected[1:]
    if not suffix.isdigit():
        return False
    references = hermes.get("references", ())
    index = int(suffix)
    return (
        isinstance(references, Sequence)
        and not isinstance(references, (str, bytes))
        and index < len(references)
        and isinstance(references[index], Mapping)
        and references[index].get("cardinality") == "set"
    )
