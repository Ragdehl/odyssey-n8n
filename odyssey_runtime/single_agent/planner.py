"""The single agent as planner inside the canonical RuntimeComposition (V3.3, 18/12/2026).

Selected with ODYSSEY_WRITE_PLANNER=single_agent in place of ``SequentialWritePlanner``. Everything after the plan is
the product path: durable FIFO queue, ``execute_request``, Core lowering
(``lower_write_proposal``), preflight, the prepared delta (published without Apolo WRITE
review in this architecture), Git commit, index refresh, pending references, Calendar, replay and reload.

The agent proposes; this adapter only maps its submit_plan fields to the inputs that the existing
specialist stages give to Core lowering. It makes no semantic decision and adds no validation.
Units that need real results of earlier units are planned only after Core reports them.
"""

from __future__ import annotations

import json
import re
import uuid
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import replace
from functools import partial
from typing import Any

from odyssey_core.atomic_facts import FactReference, photo_reference
from odyssey_core.observability import (
    OperationalOutcome,
    OperationalSpan,
    ProviderCallEvidence,
    normalize_provider_usage,
)
from odyssey_core.request_planning import (
    DirectDeleteAction,
    DirectMoveAction,
    DirectReplaceAction,
    GuideAction,
    PlannerClarification,
    ReferenceBinding,
    ReminderAction,
    RequestPlan,
    RetrieveAction,
    SelectionCriteria,
    WriteAction,
)
from odyssey_core.write_pipeline import SequentialWritePlanner
from odyssey_core.write_proposals import (
    WriteProposalError,
    lower_write_proposal,
    visible_marker_text,
)
from odyssey_runtime.write_stages import _atomic_fact_projection

from . import agent as agent_module
from .agent import SingleAgent

# In-process registry of live reasoning sessions. The durable queue preparation carries the plan,
# so a unit whose session was lost (runtime restart) is still executed from that plan, and a later
# continuation starts a new session with the earlier plan as context. Bounded to recent requests.
SESSIONS: OrderedDict[str, dict[str, Any]] = OrderedDict()
MAX_SESSIONS = 32
CLIENT: Any = None


def _client() -> Any:
    global CLIENT
    if CLIENT is None:
        from openai import OpenAI

        CLIENT = OpenAI(max_retries=0)
    return CLIENT


def _phase(name: str, result: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "phase": name,
        "outcome": result.get("outcome"),
        "plan": result.get("plan"),
        "submits": result.get("submits"),
        "rounds": result.get("rounds"),
        "elapsed_s": result.get("elapsed_s"),
        "usage": result.get("usage"),
    }


def _compact_result(value: Any) -> Any:
    if not isinstance(value, Mapping):
        return value
    keys = (
        "status",
        "product_outcome",
        "product_reason",
        "message",
        "affected_stable_note_ids",
        "actions",
    )
    out = {key: value.get(key) for key in keys if key in value}
    actions = out.get("actions")
    if isinstance(actions, list):
        out["actions"] = [
            {
                k: a.get(k)
                for k in ("kind", "status", "reason", "apolo", "retrieval")
                if isinstance(a, Mapping)
            }
            for a in actions
        ]
    return out


def _photos_context(photos: Sequence[str]) -> str | None:
    """Tell the agent that the message carries photos, and nothing about their content (#188)."""
    if not photos:
        return None
    return json.dumps(
        {
            "core_event": "message_photos",
            "photos": [f"foto{index}" for index in range(1, len(photos) + 1)],
            "instruction": "The person attached these photos to this message. You cannot see "
            "their content: never describe, infer or invent it. The text and the photos are one "
            "message, so a short text may name or caption what the photos show; interpret the "
            "request with that in mind. In each fact you record, set attachments to the photos "
            "that fact is about, and leave it empty for a fact that only follows from the "
            "message, such as one describing the identity of another note. A photo that no fact "
            "is about stays in the conversation.",
        },
        ensure_ascii=False,
    )


class AgentWritePlanner(SequentialWritePlanner):
    """Same constructor and queue-facing methods as SequentialWritePlanner."""

    # Evidence only: Core records ``plan()`` as a provider call, but it reuses the prepared
    # plan whose provider calls were recorded at preparation, so it reaches no provider.
    last_result_kind = "prepared_plan"

    # ---------- preparation (once per request) ----------
    def prepare_request(
        self,
        user_request: str,
        conversation_context: Sequence[Mapping[str, str]] = (),
        *,
        resolve_instructions: bool = False,
        confirmed_reference: Mapping[str, Any] | None = None,
        attachments: Sequence[str] = (),
    ) -> dict[str, Any]:
        if confirmed_reference is not None:
            return self._prepare_confirmed_reference(
                user_request, conversation_context, confirmed_reference
            )
        photos = tuple(attachments)
        self._begin_plan(user_request, conversation_context)
        agent = self._new_agent()
        key = uuid.uuid4().hex
        session: dict[str, Any] = {
            "message": user_request,
            "agent": agent,
            "phases": [],
            "unit_plans": {},
            "lowered": {},
        }
        type(self)._sessions()[key] = session
        while len(type(self)._sessions()) > MAX_SESSIONS:
            type(self)._sessions().popitem(last=False)
        agent.observer = partial(self._observe_agent, "prepare")
        result = self._invoke(
            "single_agent.prepare",
            agent.run,
            user_request,
            list(conversation_context),
            *([_photos_context(photos)] if photos else []),
        )
        session["phases"].append(_phase("prepare", result))
        plan = result.get("plan") if result.get("outcome") == "accepted" else None
        if plan is None:
            raise RuntimeError("single_agent_no_accepted_plan")
        session["plan"] = plan
        units = list(plan["units"])
        status = plan["status"]
        if status != "completed" or not units:
            units = [{"operation": "CLARIFY", "fact": None, "instructions": [], "depends_on": []}]
        decision = {
            "units": [
                {"fact": unit.get("fact"), "instructions": list(unit.get("instructions", ()))}
                for unit in units
            ],
            "operations": [
                {
                    "operation": unit["operation"],
                    "unit_index": index,
                    "depends_on": list(unit.get("depends_on", ())),
                    "requires_prior_result": bool(unit.get("depends_on")),
                    "visualization_question": None,
                }
                for index, unit in enumerate(units)
            ],
            "explanation": plan.get("explanation") or "",
            "shared_entities": [],
        }
        return {
            "message": user_request,
            "decision": decision,
            "interpretations": {},
            "reference_time": dict(self.reference_time),
            "conversation_context": list(conversation_context),
            "agent_session": key,
            "agent_status": status,
            "agent_plan": plan,
            # Durable, so a unit executed after a restart still finds which photo is «foto1».
            **({"attachments": list(photos)} if photos else {}),
        }

    def _prepare_confirmed_reference(
        self,
        user_request: str,
        conversation_context: Sequence[Mapping[str, str]],
        confirmed: Mapping[str, Any],
    ) -> dict[str, Any]:
        """«Crear nueva nota» with Hermes (Edgar, 26/12/2026): the ordinary WRITE plan for a note
        the person confirmed (name and type) from a grey reference of an existing fact.

        The agent gets the fact, the person's original message and the conversation before it as
        evidence, and plans what they establish about the new note. Core keeps only two things
        that are not the model's to decide: the note exists with the confirmed name and type, and
        the request is one WRITE unit, so the creation, its properties and the link to the
        original reference persist together or not at all.
        """
        self._begin_plan(user_request, conversation_context)
        agent = self._new_agent()
        key = uuid.uuid4().hex
        session: dict[str, Any] = {
            "message": user_request,
            "agent": agent,
            "phases": [],
            "unit_plans": {},
            "lowered": {},
        }
        type(self)._sessions()[key] = session
        while len(type(self)._sessions()) > MAX_SESSIONS:
            type(self)._sessions().popitem(last=False)
        agent.observer = partial(self._observe_agent, "prepare")
        if confirmed.get("form") == "reminder_pending":
            # The same creation from a reminder's pending reference (26/12/2026). A reminder is
            # operational: its text is evidence, never knowledge to record again.
            core_context = json.dumps(
                {
                    "core_event": "confirmed_reference_creation",
                    "instruction": "The person confirmed in the reminders view that the pending "
                    f"reference «{confirmed['mention']}» of the reminder below is a NEW note named "
                    f"«{confirmed['new_name']}» of type {confirmed['new_type']}, not any existing "
                    "note (homonyms are possible). Core creates that note with this request and "
                    "links the reminder to it, in the same step. The reminder is a notification, "
                    "not knowledge: do not record it as a fact and do not change it. Plan this "
                    "request as one WRITE about the new note, with reference id r0 (resolution "
                    f"new, new_name «{confirmed['new_name']}», new_type {confirmed['new_type']}): "
                    "the properties of the new note and its links to existing notes that the "
                    "original message, the conversation before it or the notes establish, and a "
                    "fact only for knowledge about the new note that they state. What they leave "
                    "open stays unset.",
                    "reminder": {
                        "reminder_id": confirmed["note_id"],
                        "text": confirmed.get("fact_text"),
                    },
                    "original_message": confirmed.get("original_message"),
                },
                ensure_ascii=False,
            )
        else:
            core_context = None
        core_context = core_context or json.dumps(
            {
                "core_event": "confirmed_reference_creation",
                "instruction": "The person confirmed in the notes view that the pending reference "
                f"«{confirmed['mention']}» of the existing fact below is a NEW note named "
                f"«{confirmed['new_name']}» of type {confirmed['new_type']}, not any existing "
                "note (homonyms are possible). Core creates that note with this request and links "
                "that reference of the existing fact to it, in the same step. The existing fact "
                "is already recorded: do not record it again and do not change its wording. Plan "
                "this request as one WRITE about the new note, with reference id r0 "
                f"(resolution new, new_name «{confirmed['new_name']}», new_type "
                f"{confirmed['new_type']}): the properties of the new note and its links to "
                "existing notes that the fact, the original message, the conversation before it "
                "or the notes establish, and a fact only for knowledge about the new note that the "
                "existing fact does not already record. What they leave open stays unset.",
                "existing_fact": {
                    "note_id": confirmed["note_id"],
                    "note_name": confirmed.get("note_name"),
                    "text": confirmed.get("fact_text"),
                },
                "original_message": confirmed.get("original_message"),
            },
            ensure_ascii=False,
        )
        result = self._invoke(
            "single_agent.prepare",
            agent.run,
            user_request,
            list(conversation_context),
            core_context,
        )
        session["phases"].append(_phase("prepare", result))
        accepted = result.get("plan") if result.get("outcome") == "accepted" else None
        plan = _confirmed_creation_plan(accepted, confirmed)
        session["plan"] = plan
        return {
            "message": user_request,
            "decision": {
                "units": [{"fact": None, "instructions": []}],
                "operations": [
                    {
                        "operation": "WRITE",
                        "unit_index": 0,
                        "depends_on": [],
                        "requires_prior_result": False,
                        "visualization_question": None,
                    }
                ],
                "explanation": plan.get("explanation") or "",
                "shared_entities": [],
            },
            "interpretations": {},
            "reference_time": dict(self.reference_time),
            "conversation_context": list(conversation_context),
            "agent_session": key,
            "agent_status": "completed",
            "agent_plan": plan,
            "confirmed_reference": dict(confirmed),
        }

    # The person chose the agent explicitly with «@Name» (Edgar, 22/12/2026): Core records the
    # same SUPPORT unit the agent would submit for that agent, without calling the model. The
    # unit's request is the person's message unchanged; the chosen agent answers it.
    _ADDRESSED_UNIT_AGENT = {
        "athena_guide": "guide",
        "hefesto": "hefesto",
        "mnemosyne": "mnemosyne",
        "iris": "iris",
    }

    def prepare_addressed(
        self,
        user_request: str,
        conversation_context: Sequence[Mapping[str, str]],
        addressed_agent: str,
    ) -> dict[str, Any]:
        # One of the person's own agents (#203): Core already checked it is theirs; it answers
        # the unit by its id.
        unit_agent = self._ADDRESSED_UNIT_AGENT.get(addressed_agent, addressed_agent)
        self._begin_plan(user_request, conversation_context)
        plan = {
            "status": "completed",
            "units": [
                {
                    "operation": "SUPPORT",
                    "fact": None,
                    "instructions": [user_request],
                    "depends_on": [],
                    "agent": unit_agent,
                }
            ],
            "references": [],
            "facts": [],
            "properties": [],
            "mutations": [],
            "explanation": f"The person addressed this message to {addressed_agent} with @; "
            "Core routed it to that agent without a planner call.",
        }
        key = uuid.uuid4().hex
        type(self)._sessions()[key] = {
            "message": user_request,
            "agent": None,
            "phases": [],
            "unit_plans": {},
            "lowered": {},
            "plan": plan,
        }
        while len(type(self)._sessions()) > MAX_SESSIONS:
            type(self)._sessions().popitem(last=False)
        return {
            "message": user_request,
            "decision": {
                "units": [{"fact": None, "instructions": [user_request]}],
                "operations": [
                    {
                        "operation": "SUPPORT",
                        "unit_index": 0,
                        "depends_on": [],
                        "requires_prior_result": False,
                        "visualization_question": None,
                    }
                ],
                "explanation": plan["explanation"],
                "shared_entities": [],
            },
            "interpretations": {},
            "reference_time": dict(self.reference_time),
            "conversation_context": list(conversation_context),
            "agent_session": key,
            "agent_status": "completed",
            "agent_plan": plan,
            "addressed_agent": addressed_agent,
        }

    _confirmation: str | None = None
    # Read-only reminder listing set by the runtime composition for its own workspace.
    reminder_reader: Any = None
    # Prepared agent sessions, kept between a unit's preparation and its execution: the
    # module registry for the plain class, a composition's own for ``for_composition``.
    sessions: OrderedDict[str, dict[str, Any]] | None = None

    @classmethod
    def _sessions(cls) -> OrderedDict[str, dict[str, Any]]:
        return cls.sessions if cls.sessions is not None else SESSIONS

    @classmethod
    def for_composition(cls) -> type[AgentWritePlanner]:
        """A class of this planner owned by one composition (27/12/2026, shared engine B).

        Its sessions and reminder reader are its own: two accounts' compositions in one
        process never read each other's prepared plans or reminders.
        """
        return type(cls.__name__, (cls,), {"sessions": OrderedDict(), "reminder_reader": None})

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # No Apolo WRITE review: without the review adapter Core publishes the prepared delta
        # directly, exactly as when no reviewer is wired. Core's technical checks stay.
        self.adapters.apolo_review_write = None

    def _new_agent(self) -> SingleAgent:
        binding = self.adapters.authenticated_self_binding()
        return SingleAgent(
            _client(),
            schema=self.schema,
            repository=self.adapters.repository,
            context_index=self.adapters.context_index,
            embedder=self.adapters.embedder,
            self_id=binding["stable_id"] if binding else None,
            clock=dict(self.reference_time),
            reminders=type(self).reminder_reader,
            interface_language=getattr(self.adapters, "interface_language", None),
        )

    # ---------- one queued unit ----------
    def plan(
        self,
        user_request: str,
        conversation_context: Sequence[Mapping[str, str]] = (),
        *,
        temporal_interpretation: Mapping[str, Any] | None = None,
        _preparation: Mapping[str, Any] | None = None,
        _unit_index: int | None = None,
    ) -> RequestPlan | PlannerClarification:
        if _preparation is None and self.prepared_execution is not None:
            # Queue execution passes the prepared unit through the constructor, as for the
            # product SequentialWritePlanner.
            _preparation, _unit_index = self.prepared_execution[0], self.prepared_execution[1]
        if _preparation is None or "agent_session" not in _preparation or _unit_index is None:
            raise RuntimeError("single agent planner runs only through the queued preparation")
        self._begin_plan(user_request, conversation_context)
        self._confirmation = None
        # Effects committed by earlier queued units, for Core's outcome communication.
        self._last_queue_confirmed_effects = (
            tuple(dict(e) for e in self.prepared_execution[3] if isinstance(e, Mapping))
            if self.prepared_execution is not None and len(self.prepared_execution) >= 4
            else ()
        )
        self._message_photos = tuple(_preparation.get("attachments") or ())
        session = type(self)._sessions().get(_preparation["agent_session"])
        if session is None:
            # The live session was lost (restart or eviction): execute from the durable plan; a
            # continuation starts a new session with that plan as context.
            session = {
                "message": user_request,
                "agent": self._new_agent(),
                "phases": [],
                "unit_plans": {},
                "lowered": {},
                "plan": _preparation["agent_plan"],
                "replayed": True,
            }
            type(self)._sessions()[_preparation["agent_session"]] = session
        index = _unit_index
        decision_unit = _preparation["decision"]["units"][index]
        operation = _preparation["decision"]["operations"][index]["operation"]
        if _preparation["agent_status"] != "completed":
            return self._non_effect(session["plan"])
        plan = session["unit_plans"].get(index, session["plan"])
        if self.review_feedback:
            event = {
                "core_event": "write_review_revise",
                "unit_index": index,
                "reviewer_feedback": self.review_feedback,
                "instruction": "The WRITE reviewer saw the prepared delta of this unit before "
                "commit and asked for a revision. Nothing was committed. Submit one corrected "
                "plan for this unit only, with the same units list.",
            }
            plan = self._continue(session, "repair", event, plan)
            session["unit_plans"][index] = plan
        elif _preparation["decision"]["operations"][index]["depends_on"] and (
            index not in session["unit_plans"]
        ):
            dependency_results = {}
            confirmed: Sequence[Any] = ()
            if self.prepared_execution is not None and len(self.prepared_execution) >= 3:
                dependency_results = {
                    str(k): _compact_result(v) for k, v in dict(self.prepared_execution[2]).items()
                }
            if self.prepared_execution is not None and len(self.prepared_execution) >= 4:
                confirmed = list(self.prepared_execution[3])
            event = {
                "core_event": "prior_results",
                "unit_index": index,
                "dependency_results": dependency_results,
                "confirmed_effects": confirmed,
                "instruction": "Core executed the earlier units and refreshed the indexes. Use "
                "the tools on the current state and submit the plan for this unit, with the "
                "same units list.",
            }
            plan = self._continue(session, "dependency", event, plan)
            session["unit_plans"][index] = plan
        for ref, (name, note_type, unit) in list(session.get("pending_new_refs", {}).items()):
            if unit == index:
                continue  # only identities created by an earlier, executed unit
            rows = self.adapters.context_index.query_sql(
                "SELECT id FROM notes WHERE primary_name = '"
                + name.replace("'", "''")
                + "' AND type = '"
                + note_type.replace("'", "''")
                + "'"
            )["rows"]
            if len(rows) == 1:
                session.setdefault("created_new_refs", {})[ref] = rows[0][0]
                session["pending_new_refs"].pop(ref)
        self._confirmation = next(
            (
                row["text"]
                for row in plan.get("write_confirmations") or ()
                if row.get("unit") == index and row.get("text")
            ),
            None,
        )
        lowered = self._lower_unit(plan, index, operation, decision_unit, _preparation, session)
        confirmed = _preparation.get("confirmed_reference")
        if confirmed is not None:
            lowered = _bind_confirmed(lowered, confirmed)
        session["lowered"].setdefault(str(index), []).append(_describe(lowered))
        return lowered

    def _continue(
        self, session: dict[str, Any], name: str, event: Mapping[str, Any], fallback: Any
    ) -> Mapping[str, Any]:
        agent: SingleAgent = session["agent"]
        # The live session may come from the preparation planner: report this phase's rounds
        # to the evidence of the planner executing the unit.
        agent.observer = partial(self._observe_agent, name)
        if session.get("replayed") and not getattr(agent, "history", None):
            # A replayed plan has no live session: start one with the same original message,
            # giving the earlier plan and the Core event as additional context.
            result = self._invoke(
                f"single_agent.{name}",
                agent.run,
                session["message"],
                [],
                json.dumps(
                    {"earlier_plan": session["plan"], **event}, ensure_ascii=False, default=str
                ),
            )
        else:
            result = self._invoke(
                f"single_agent.{name}",
                agent.continue_with,
                json.dumps(event, ensure_ascii=False, default=str),
            )
        session["phases"].append({**_phase(name, result), "event": event})
        return result["plan"] if result.get("outcome") == "accepted" else fallback

    def _observe_agent(self, phase: str, event: str, data: Mapping[str, Any]) -> None:
        """Record one agent round as a provider call in the existing adapter evidence.

        The same two channels as the specialist stages: ProviderCallEvidence for the operational
        receipt (journey, usage, timing) and, in deep DEV observability, the incremental
        diagnostic trace read by live progress. Only metadata, tool names and the agent's own
        plan explanation are recorded; tool arguments and outputs stay in the agent's trace.
        """
        adapters = self.adapters
        name = f"single_agent.{phase}"
        lock = getattr(adapters, "_evidence_lock", None)
        trace = getattr(adapters, "diagnostic_trace", None)
        calls = getattr(adapters, "provider_calls", None)
        round_number = int(data.get("round", 0)) + 1
        if lock is None:
            return
        with lock:
            if event == "started":
                record = {
                    "name": name,
                    "outcome": "started",
                    "round": round_number,
                    "model": agent_module.MODEL,
                    "reasoning_effort": agent_module.REASONING_EFFORT,
                }
                self._agent_record = record
                if isinstance(trace, dict):
                    trace.setdefault("provider_calls", []).append(record)
            else:
                record = getattr(self, "_agent_record", None) or {}
                tools = [dict(tool) for tool in data.get("tools", ())]
                failed = event == "failed"
                usage = None if failed else normalize_provider_usage(data.get("response"))
                record.update(
                    {
                        "outcome": "failed" if failed else "completed",
                        "duration_ms": data.get("duration_ms"),
                        "model_ms": data.get("model_ms"),
                        "usage": usage,
                        "tools": [
                            {
                                "name": tool["name"],
                                "duration_ms": tool["duration_ms"],
                                "failed": tool["failed"],
                            }
                            for tool in tools
                        ],
                    }
                )
                if failed:
                    record["error_type"] = type(data.get("error")).__name__
                explanation = data.get("explanation")
                if isinstance(explanation, str) and explanation:
                    record["parsed_output"] = {"explanation": explanation}
                if isinstance(calls, list):
                    substeps: list[OperationalSpan] = []
                    if data.get("model_ms") is not None:
                        substeps.append(
                            OperationalSpan(
                                "provider.response",
                                OperationalOutcome.COMPLETED,
                                0.0,
                                float(data["model_ms"]),
                            )
                        )
                    substeps.extend(
                        OperationalSpan(
                            f"tool.{tool['name']}",
                            OperationalOutcome.FAILED
                            if tool["failed"]
                            else OperationalOutcome.COMPLETED,
                            float(tool["offset_ms"]),
                            float(tool["duration_ms"]),
                        )
                        for tool in tools
                    )
                    calls.append(
                        ProviderCallEvidence(
                            name=name,
                            outcome=OperationalOutcome.FAILED
                            if failed
                            else OperationalOutcome.COMPLETED,
                            duration_ms=data.get("duration_ms"),
                            model=agent_module.MODEL,
                            reasoning_effort=agent_module.REASONING_EFFORT,
                            usage=usage,
                            error_category=record.get("error_type"),
                            response_id=getattr(data.get("response"), "id", None),
                            attempt_count=1,
                            ordinal=round_number,
                            result_metadata={
                                "round": round_number,
                                "tools": [tool["name"] for tool in tools],
                            },
                            substeps=tuple(substeps),
                        )
                    )
            # Persisted under the same lock as the specialist stages' partial evidence.
            persist = getattr(adapters, "_persist_diagnostic_trace", None)
            if callable(persist) and isinstance(trace, dict):
                persist()

    def communicate_result(self, question: str, result: Any) -> Any:
        """Without Apolo: show the agent's confirmation only for a fully committed unit.

        Core's result decides. The drafted sentence is used only when Core reports the WRITE
        actions of this unit completed with no limitation; every other outcome keeps the
        existing outcome communication. A pending reference kept by the plan is part of the
        committed unit, and the agent's sentence states it as still to be identified.
        """
        status = getattr(getattr(result, "status", None), "value", None)
        actions = tuple(getattr(result, "action_results", ()))
        reminders = [a for a in actions if a.kind == "reminder"]
        # The notes a reminder's new identities needed are part of that reminder (26/12/2026).
        creations = [
            a
            for a in actions
            if a.kind == "write"
            and (getattr(a, "reference_creation", None) or {}).get("form") == "reminder_pending"
        ]
        if (
            reminders
            and len(reminders) + len(creations) == len(actions)
            and all(a.status.value == "completed" for a in (*reminders, *creations))
            and not getattr(result, "message", None)
        ):
            # Each sentence was drafted by the agent and is shown only after Core applied it.
            sentences = [a.apolo["answer"] for a in reminders if a.apolo and a.apolo.get("answer")]
            if sentences:
                return replace(result, message="\n".join(sentences), speaker_id="single_agent")
        writes = [a for a in actions if a.kind in {"write", "direct_replace", "direct_delete"}]
        if (
            getattr(self, "_confirmation", None)
            and status == "completed"
            and writes
            and len(writes) == len(actions)
            and all(a.status.value == "completed" for a in writes)
            and not getattr(result, "limitations", ())
            and not getattr(result, "message", None)
        ):
            return replace(result, message=self._confirmation, speaker_id="single_agent")
        return super().communicate_result(question, result)

    def _reminder_plan(
        self, plan: Mapping[str, Any], index: int, session: dict[str, Any] | None = None
    ) -> RequestPlan | PlannerClarification:
        """Lower one REMINDER unit to Core reminder actions (operational, not notes)."""
        session = session if session is not None else {}
        refs = {row["ref"]: row for row in plan["references"]}
        created_refs = session.setdefault("created_new_refs", {})
        # New identities a WRITE unit of this plan creates (its facts, properties or empty-note
        # request): that unit creates them, never the reminder a second time.
        write_units = [
            i for i, u in enumerate(plan.get("units") or ()) if u.get("operation") == "WRITE"
        ]
        written: set[str] = set()
        for key in ("facts", "properties", "mutations"):
            for row in plan.get(key) or ():
                if row.get("unit", 0) in write_units:
                    text = (row.get("text") or "") + (row.get("replacement_text") or "")
                    written |= set(re.findall(r"\{(r\d+)", text))
                    written |= set(re.findall(r"\b(r\d+)\b", row.get("value_json") or ""))
                    for field in ("destination", "target_ref"):
                        if isinstance(row.get(field), str):
                            written.add(row[field])
        if write_units:
            written |= {r for r, row in refs.items() if row["resolution"] == "new"}
        binding = self.adapters.authenticated_self_binding()

        def note_id(ref: str) -> str | None:
            seen: set[str] = set()
            row = refs.get(ref)
            while row is not None and row["resolution"] == "same_as" and ref not in seen:
                seen.add(ref)
                ref = row.get("same_as_ref") or ""
                row = refs.get(ref)
            if row is None:
                return None
            if row["resolution"] == "self":
                return binding["stable_id"] if binding else None
            if row["resolution"] == "new" and ref in created_refs:
                return created_refs[ref]  # created by an earlier unit of this request
            return row.get("note_id") if row["resolution"] == "existing" else None

        def new_identity(ref: str) -> tuple[str, str, str] | None:
            """(identity ref, name, type) of a new identity the reference designates."""
            row = refs.get(ref)
            if row is not None and row["resolution"] == "same_as":
                ref, row = row.get("same_as_ref") or "", refs.get(row.get("same_as_ref") or "")
            if row is None or row["resolution"] != "new" or ref in created_refs:
                return None
            if not row.get("new_name") or not row.get("new_type"):
                return None
            return ref, row["new_name"], row["new_type"]

        actions = []
        for row in plan.get("reminders", ()):
            if row.get("unit") != index:
                continue
            fields: dict[str, Any] = {}
            if row.get("text"):
                # A reminder's text is plain: markers the agent used are rendered, never stored
                # (REG-REM-MARKER-TEXT, 26/12/2026).
                fields["text"] = visible_marker_text(
                    row["text"], {ref: item.get("mention") for ref, item in refs.items()}
                )
            if row.get("at"):
                fields["anchor"] = {"kind": "absolute", "at": row["at"]}
            elif row.get("anchor_ref"):
                fields["anchor"] = {
                    "kind": "note",
                    "note_id": note_id(row["anchor_ref"]),
                    "property": row.get("anchor_property"),
                    "time": row.get("anchor_time"),
                }
            if row.get("offsets"):
                fields["offsets"] = list(row["offsets"])
            if row.get("recurrence_json"):
                fields["recurrence"] = json.loads(row["recurrence_json"])
            elif row["action"] == "create":
                fields["recurrence"] = None  # an unchanged series is kept on update
            links = [note_id(ref) for ref in row.get("link_refs", ())]
            # An ambiguous reference the reminder is about stays pending with its candidates
            # (never a link) until the user confirms one; Core never chooses it.
            pending = [
                {
                    "mention": refs[ref].get("mention") or "",
                    "candidate_ids": list(refs[ref].get("candidate_ids") or ()),
                }
                for ref in row.get("link_refs", ())
                if ref in refs and refs[ref]["resolution"] == "ambiguous"
            ]
            # A new identity the reminder is about (GAIA, the same policy as a fact's, Edgar
            # 26/12/2026): the reminder keeps it pending, then a WRITE of this plan creates the
            # note and binds that pending reference in its own atomic batch. If the creation
            # fails, the reminder still holds the mention for the person to resolve.
            creations = []
            for ref in dict.fromkeys(row.get("link_refs", ())):
                target = new_identity(ref)
                if target is None or target[0] in {c[1] for c in creations}:
                    continue
                pending.append({"mention": refs[ref].get("mention") or "", "candidate_ids": []})
                if target[0] in written:
                    continue  # a WRITE unit creates it; the reminder keeps the mention pending
                creations.append((len(pending) - 1, *target))
                # Later units of this request bind to the note the reminder's plan creates.
                session.setdefault("pending_new_refs", {})[target[0]] = (
                    target[1],
                    target[2],
                    index,
                )
            if row.get("link_refs") or row["action"] == "create":
                fields["links"] = [link for link in links if link]
            if pending:
                fields["pending_links"] = pending
            actions.append(
                ReminderAction(
                    row["action"],
                    fields,
                    reminder_id=row.get("reminder_id"),
                    confirmation=row.get("confirmation") or None,
                )
            )
            reminder_position = len(actions) - 1
            # Highest pending index first: binding one never moves the ones still to bind.
            for pending_index, ref, name, note_type in sorted(creations, reverse=True):
                created = self._reminder_creation(plan, index, ref, name, note_type)
                if created is None:
                    continue
                actions.append(
                    replace(
                        created,
                        reference_binding=ReferenceBinding(
                            note_id="",
                            note_path="",
                            fact_locator="",
                            reference_index=pending_index,
                            expected_revision=0,
                            expected_source_hash="",
                            new_name=name,
                            new_type=note_type,
                            form="reminder_pending",
                            from_action=reminder_position,
                        ),
                    )
                )
        if not actions:
            return PlannerClarification(
                "CIRCE_CLARIFICATION", plan.get("clarification") or plan.get("explanation")
            )
        return RequestPlan(tuple(actions), ())

    def _reminder_creation(
        self, plan: Mapping[str, Any], index: int, ref: str, name: str, note_type: str
    ) -> WriteAction | None:
        """The ordinary creation of one new identity a reminder is about, with the properties the
        plan gives it in this unit; the same lowering as a WRITE's empty typed note."""
        by_ref = {row["ref"]: row for row in plan["references"]}
        changes = []
        used = {ref}
        for row in plan.get("properties") or ():
            if row.get("unit", 0) != index or row.get("target_ref") != ref:
                continue
            try:
                value = json.loads(row["value_json"])
            except (TypeError, ValueError):
                value = row["value_json"]
            used |= set(re.findall(r"\b(r\d+)\b", row.get("value_json") or ""))
            changes.append(
                {"target_ref": ref, "field": row["field"], "op": row["op"], "value": value}
            )
        binding = self.adapters.authenticated_self_binding()
        bindings: list[dict[str, Any]] = [
            {
                "ref": ref,
                "mention": by_ref[ref].get("mention"),
                "state": "new",
                "type": note_type,
                "name": name,
            }
        ]
        for other in sorted(used - {ref}):
            row = by_ref.get(other)
            if row is None:
                continue
            if row["resolution"] == "self" and binding is not None:
                bindings.append(
                    {
                        "ref": other,
                        "mention": row.get("mention"),
                        "state": "self",
                        "stable_id": binding["stable_id"],
                        "type": "person",
                        "name": binding["name"],
                    }
                )
            elif row["resolution"] == "existing" and row.get("note_id"):
                found = self._note_row(row["note_id"])
                if found is not None:
                    bindings.append(
                        {
                            "ref": other,
                            "mention": row.get("mention"),
                            "state": "existing",
                            "stable_id": row["note_id"],
                            "type": found[0],
                            "name": found[1],
                        }
                    )
        try:
            lowered = lower_write_proposal(
                bindings=bindings,
                fact_result={"fact": None},
                property_result={"properties": changes},
                schema=self.schema,
                occurrence_date=None,
            )
        except WriteProposalError:
            return None  # the reminder keeps the mention pending; nothing is lost
        if not isinstance(lowered, RequestPlan):
            return None
        return next((a for a in lowered.actions if isinstance(a, WriteAction)), None)

    # ---------- mapping to existing Core inputs ----------
    def _non_effect(self, plan: Mapping[str, Any]) -> RequestPlan | PlannerClarification:
        status = plan["status"]
        text = plan.get("clarification") or plan.get("explanation")
        if status == "no_op":
            return RequestPlan((), (), no_op=True, no_op_message=text)
        candidates = tuple(
            {
                "ref": ref["ref"],
                "mention": ref["mention"],
                "candidate_ids": tuple(ref["candidate_ids"]),
                "type": self._note_type(ref["candidate_ids"][0]) or ""
                if ref["candidate_ids"]
                else "",
            }
            for ref in plan["references"]
            if ref["resolution"] == "ambiguous" and ref["candidate_ids"]
        )
        code = "CIRCE_CLARIFICATION" if status == "clarify" else "UNSUPPORTED_REQUEST"
        return PlannerClarification(code, text, candidates=candidates)

    def _note_row(self, note_id: str) -> tuple[str, str] | None:
        rows = self.adapters.context_index.query_sql(
            "SELECT type, primary_name FROM notes WHERE id = '" + note_id.replace("'", "''") + "'"
        )["rows"]
        return (rows[0][0], rows[0][1]) if rows else None

    def _note_type(self, note_id: str) -> str | None:
        row = self._note_row(note_id)
        return row[0] if row else None

    def _bindings(self, plan: Mapping[str, Any]):
        bindings: list[dict[str, Any]] = []
        plain: dict[str, str] = {}
        groups: set[str] = set()
        by_ref = {row["ref"]: row for row in plan["references"]}
        self_binding = self.adapters.authenticated_self_binding()

        def resolved(ref_row: Mapping[str, Any]) -> dict[str, Any] | None:
            res = ref_row["resolution"]
            if res == "existing" and ref_row["note_id"]:
                row = self._note_row(ref_row["note_id"])
                if row is None:
                    return None
                return {
                    "state": "existing",
                    "stable_id": ref_row["note_id"],
                    "type": row[0],
                    "name": row[1],
                }
            if res == "self" and self_binding is not None:
                return {
                    "state": "self",
                    "stable_id": self_binding["stable_id"],
                    "type": "person",
                    "name": self_binding["name"],
                }
            if res == "new":
                return {"state": "new", "type": ref_row["new_type"], "name": ref_row["new_name"]}
            return None

        for ref_row in plan["references"]:
            ref, res, mention = ref_row["ref"], ref_row["resolution"], ref_row["mention"]
            base = resolved(ref_row)
            if base is not None:
                bindings.append({"ref": ref, "mention": mention, **base})
            elif res == "same_as" and ref_row["same_as_ref"] in by_ref:
                target = resolved(by_ref[ref_row["same_as_ref"]])
                if target is None:
                    plain[ref] = mention
                elif target["state"] == "new":
                    bindings.append(
                        {
                            "ref": ref,
                            "mention": mention,
                            **target,
                            "identity_ref": ref_row["same_as_ref"],
                        }
                    )
                else:
                    bindings.append({"ref": ref, "mention": mention, **target})
            elif res == "set":
                members = []
                for member in ref_row["member_ids"]:
                    row = self._note_row(member)
                    if row is not None:
                        members.append({"stable_id": member, "type": row[0], "name": row[1]})
                bindings.append(
                    {"ref": ref, "state": "collection", "mention": mention, "members": members}
                )
                groups.add(ref)
            elif res == "ambiguous":
                types = {self._note_type(c) for c in ref_row["candidate_ids"]}
                bindings.append(
                    {
                        "ref": ref,
                        "state": "ambiguous",
                        "mention": mention,
                        "candidate_ids": list(ref_row["candidate_ids"]),
                        "type": next(iter(types)) if len(types) == 1 else None,
                    }
                )
            else:
                plain[ref] = mention
        return bindings, plain, frozenset(groups)

    def _lower_unit(
        self,
        plan: Mapping[str, Any],
        index: int,
        operation: str,
        decision_unit: Mapping[str, Any],
        preparation: Mapping[str, Any],
        session: dict[str, Any] | None = None,
    ) -> RequestPlan | PlannerClarification:
        question = decision_unit.get("fact") or "\n".join(decision_unit.get("instructions", ()))
        question = question or preparation["message"]
        if operation == "READ":
            ids = list(plan.get("answer_member_ids") or ())
            knowledge = self.adapters.atlas_read_selected(question, {"member_ids": ids})
            return RequestPlan(
                (
                    RetrieveAction(
                        SelectionCriteria(None, question, None, (), None),
                        atlas_context=knowledge,
                        apolo={
                            "answer": plan.get("answer"),
                            "note_ids": ids,
                            "explanation": plan.get("explanation"),
                            # A READ without a stated status is not established: "incomplete" is
                            # the contract's state for that (REG-READ-R15, 23/12/2026), never an
                            # implied "resolved". The explanation stays diagnostic.
                            "status": plan.get("answer_status") or "incomplete",
                            "candidate_ids": [],
                            "source": "atlas",
                        },
                    ),
                ),
                (),
            )
        if operation == "SUPPORT":
            # Same lowering as the specialist chain: Core records the guide action and the agent
            # the plan named answers the unit (no Atlas, no write); without one, Atenea.
            units = plan.get("units") or ()
            agent = units[index].get("agent") if index < len(units) else None
            return RequestPlan(
                (
                    GuideAction(
                        SequentialWritePlanner._unit_request(
                            decision_unit, preparation["message"], True, "SUPPORT"
                        ),
                        agent=agent if isinstance(agent, str) and agent != "guide" else None,
                    ),
                ),
                (),
            )
        if operation == "REMINDER":
            return self._reminder_plan(plan, index, session or {})
        if operation != "WRITE":
            return PlannerClarification(
                "CIRCE_CLARIFICATION" if operation == "CLARIFY" else "UNSUPPORTED_REQUEST",
                plan.get("clarification") or plan.get("explanation"),
            )
        by_ref = {row["ref"]: row for row in plan["references"]}
        facts = [
            row
            for row in plan["facts"]
            if row.get("unit", 0) == index
            and not (
                row["only_if_new"] and by_ref.get(row["destination"], {}).get("resolution") != "new"
            )
        ]
        properties = [row for row in plan["properties"] if row.get("unit", 0) == index]
        mutations = [row for row in plan["mutations"] if row.get("unit", 0) == index]
        plan = self._unit_references(plan, index, [*facts, *mutations], properties, session or {})
        bindings, plain, groups = self._bindings(plan)
        actions: list[Any] = []
        limitations: list[str] = []
        for mutation in mutations:
            direct = self._direct_action(mutation, plan)
            if isinstance(direct, (DirectReplaceAction, DirectDeleteAction)):
                # Reviewed with the same identity evidence as an ordinary WRITE of this unit.
                self._write_review_scopes[id(direct)] = self._review_scope(
                    plan, index, decision_unit, None
                )
            actions.append(direct)
        # A requested creation without facts is still material: Core lowers an authorized
        # new identity with no fact into an empty typed note.
        if facts or properties or any(row.get("state") == "new" for row in bindings):
            primary = facts[0] if facts else None
            changes = []
            for row in properties:
                try:
                    value = json.loads(row["value_json"])
                except ValueError:
                    value = row["value_json"]
                changes.append(
                    {
                        "target_ref": row["target_ref"],
                        "field": row["field"],
                        "op": row["op"],
                        "value": value,
                    }
                )
            binding = self.adapters.authenticated_self_binding()

            def implicit(row: Mapping[str, Any]) -> tuple[FactReference, ...]:
                if not row.get("self_participant") or binding is None:
                    return ()
                return (
                    FactReference(
                        role="implicit_self_participant",
                        mention=None,
                        target_id=binding["stable_id"],
                    ),
                )

            lowered = lower_write_proposal(
                bindings=bindings,
                fact_result={
                    "fact": {
                        "destination": primary["destination"],
                        "text": self._with_photos(primary),
                    }
                    if primary
                    else None
                },
                property_result={"properties": changes},
                schema=self.schema,
                occurrence_date=None,
                calendar_date=primary["calendar_date"] if primary else None,
                plain_refs=frozenset(plain),
                plain_mentions=plain,
                group_refs=groups,
                implicit_fact_references=implicit(primary) if primary else (),
                additional_fact_results=[
                    {
                        "fact": {"destination": row["destination"], "text": self._with_photos(row)},
                        "owner_destinations": (),
                        "owner_facts": (),
                        "calendar_date": row["calendar_date"],
                        "implicit_references_by_owner": (
                            {row["destination"]: implicit(row)} if implicit(row) else {}
                        ),
                    }
                    for row in facts[1:]
                ],
            )
            if isinstance(lowered, PlannerClarification):
                if actions:
                    limitations.append(f"write_not_lowered:{lowered.code}")
                else:
                    return lowered
            else:
                for action in lowered.actions:
                    if isinstance(action, WriteAction):
                        self._write_review_scopes[id(action)] = self._review_scope(
                            plan, index, decision_unit, action
                        )
                actions.extend(lowered.actions)
                limitations.extend(lowered.limitations)
        if not actions:
            return PlannerClarification(
                "WRITE_HAS_NO_MATERIAL_EFFECT", plan.get("clarification") or plan["explanation"]
            )
        return RequestPlan(tuple(actions), tuple(dict.fromkeys(limitations)))

    def _with_photos(self, row: Mapping[str, Any]) -> str:
        """The fact's text with the photos the plan assigned to it (#188).

        The agent names photos by their order in the message («foto1», «foto2»…); Core writes
        the stored photo for each name it knows and ignores any other. A fact the plan gives no
        photo keeps its text alone, so a photo is not copied to facts derived from the message.
        """
        photos = getattr(self, "_message_photos", ())
        chosen = []
        for handle in row.get("attachments") or ():
            match = re.fullmatch(r"foto([1-9][0-9]?)", handle) if isinstance(handle, str) else None
            if match and int(match.group(1)) <= len(photos):
                chosen.append(photos[int(match.group(1)) - 1])
        return " ".join([row["text"], *(photo_reference(name) for name in dict.fromkeys(chosen))])

    def _unit_references(
        self,
        plan: Mapping[str, Any],
        index: int,
        facts: Sequence[Mapping[str, Any]],
        properties: Sequence[Mapping[str, Any]],
        session: dict[str, Any],
    ) -> dict[str, Any]:
        """Give Core only the identities this unit uses, as the product lowers each unit.

        A new identity that no fact or property uses is an empty-note request of the first WRITE
        unit. A new identity already created by an earlier unit is bound to the created note.
        """
        by_ref = {row["ref"]: row for row in plan["references"]}

        def refs_in(row: Mapping[str, Any]) -> set[str]:
            # Fact text, or the replacement text of an exact mutation of this unit.
            found = set(
                re.findall(
                    r"\{(r\d+)", (row.get("text") or "") + (row.get("replacement_text") or "")
                )
            )
            for key in ("destination", "target_ref"):
                if isinstance(row.get(key), str) and row[key] in by_ref:
                    found.add(row[key])
            found |= set(re.findall(r"\b(r\d+)\b", row.get("value_json") or ""))
            return found

        def all_used(unit: int) -> set[str]:
            rows = [
                r
                for k in ("facts", "properties", "mutations")
                for r in plan[k]
                if r.get("unit", 0) == unit
            ]
            return set().union(*(refs_in(r) for r in rows)) if rows else set()

        used = (
            set().union(*(refs_in(r) for r in (*facts, *properties)))
            if (facts or properties)
            else set()
        )
        write_units = [
            i for i, u in enumerate(plan.get("units") or ()) if u.get("operation") == "WRITE"
        ]
        if write_units and index == write_units[0]:
            used_anywhere = set().union(*(all_used(u) for u in write_units))
            used |= {
                ref
                for ref, row in by_ref.items()
                if row["resolution"] == "new" and ref not in used_anywhere
            }
        for ref in list(used):
            target = by_ref.get(ref, {}).get("same_as_ref")
            if target:
                used.add(target)
        created = session.setdefault("created_new_refs", {})
        references = []
        for ref, row in by_ref.items():
            if ref not in used:
                continue
            if row["resolution"] == "new" and ref in created:
                row = {**row, "resolution": "existing", "note_id": created[ref]}
            references.append(row)
        for ref, row in by_ref.items():
            if ref in used and row["resolution"] == "new" and ref not in created:
                session.setdefault("pending_new_refs", {})[ref] = (
                    row["new_name"],
                    row["new_type"],
                    index,
                )
        return {**plan, "references": references}

    def _direct_action(self, mutation: Mapping[str, Any], plan: Mapping[str, Any]) -> Any:
        note = _atomic_fact_projection(
            self.adapters.repository,
            self.schema,
            self.adapters.context_index,
            [mutation["note_id"]],
        )[0]
        capability = mutation["capability"]
        if capability == "core_delete_note":
            return DirectDeleteAction(mutation["note_id"])
        if capability == "core_delete_fact":
            return DirectDeleteAction(
                mutation["note_id"], mutation["fact_locator"], note["revision"], note["source_hash"]
            )
        if capability == "core_move_fact":
            return DirectMoveAction(
                mutation["note_id"],
                mutation["destination_note_id"],
                mutation["fact_locator"],
                note["revision"],
                note["source_hash"],
            )
        bindings, plain, _ = self._bindings(plan)
        rows = [
            {
                k: row[k]
                for k in ("ref", "state", "stable_id", "type", "mention", "name")
                if k in row
            }
            for row in bindings
            if row.get("state") in {"existing", "self"}
        ] + [
            {"ref": ref, "state": "plain", "mention": mention, "name": mention}
            for ref, mention in plain.items()
        ]
        return DirectReplaceAction(
            mutation["note_id"],
            mutation["fact_locator"],
            note["revision"],
            note["source_hash"],
            mutation["replacement_text"],
            tuple(rows),
        )

    def _review_scope(
        self,
        plan: Mapping[str, Any],
        index: int,
        decision_unit: Mapping[str, Any],
        action: WriteAction | None,
    ) -> dict[str, Any]:
        diagnostics = plan.get("diagnostics") or []
        scope: dict[str, Any] = {}
        return scope | {
            "unit": dict(decision_unit),
            "unit_message": json.dumps(decision_unit, ensure_ascii=False),
            "hermes": {
                "references": [
                    {k: ref[k] for k in ("ref", "mention", "cardinality", "self_claim")}
                    for ref in plan["references"]
                ]
            },
            "atlas_identity_evidence": [
                {
                    "ref": ref["ref"],
                    "mention": ref["mention"],
                    "status": ref["resolution"],
                    "member_ids": [ref["note_id"]] if ref["note_id"] else list(ref["member_ids"]),
                    "candidate_ids": list(ref["candidate_ids"]),
                    "justification": next(
                        (d["note"] for d in diagnostics if d["section"] == "ATLAS"), None
                    ),
                }
                for ref in plan["references"]
            ],
            "authorized_new_identities": [
                # Same shape as the product scope: Core's internal note-unit index is
                # not the reviewed operation's unit_index.
                {"name": name, "type": note_type}
                for _, name, note_type in (action.authorized_new_targets if action else ())
            ],
            "temporal_interpretation": {
                "calendar_dates": sorted(
                    {row["calendar_date"] for row in plan["facts"] if row["calendar_date"]}
                ),
                "kronos": [d["note"] for d in diagnostics if d["section"] == "KRONOS"],
            },
            "reference_time": dict(self.reference_time),
            "unit_index": index,
        }


def _describe(value: Any) -> Any:
    """JSON-friendly snapshot of what the adapter handed to Core."""
    from dataclasses import asdict, is_dataclass

    if is_dataclass(value):
        try:
            return {"type": type(value).__name__, **asdict(value)}
        except TypeError:
            return {"type": type(value).__name__, "repr": repr(value)[:4000]}
    return repr(value)[:4000]


def _confirmed_creation_plan(
    plan: Mapping[str, Any] | None, confirmed: Mapping[str, Any]
) -> dict[str, Any]:
    """The agent's plan as one WRITE unit whose reference r0 is the confirmed new note.

    The person's decision (name and type) replaces whatever the plan said about that identity;
    without an accepted plan the note is still created, empty, as in the direct creation.
    """
    plan = json.loads(json.dumps(plan)) if plan else {}
    references = list(plan.get("references") or ())
    row = next((r for r in references if r.get("ref") == "r0"), None) or next(
        (
            r
            for r in references
            if r.get("resolution") == "new"
            and r.get("new_name") == confirmed["new_name"]
            and r.get("new_type") == confirmed["new_type"]
        ),
        None,
    )
    if row is None:
        row = {
            "ref": "r0",
            "mention": confirmed["mention"],
            "self_claim": None,
            "same_as_ref": None,
        }
        references.append(row)
    row.update(
        cardinality="single",
        resolution="new",
        note_id=None,
        member_ids=[],
        candidate_ids=[],
        new_name=confirmed["new_name"],
        new_type=confirmed["new_type"],
    )
    for key in ("facts", "properties", "mutations"):
        plan[key] = [{**item, "unit": 0} for item in plan.get(key) or ()]
    plan.update(
        status="completed",
        units=[
            {
                "operation": "WRITE",
                "fact": None,
                "instructions": [],
                "depends_on": [],
                "agent": None,
            }
        ],
        references=references,
        mutations=[],
        explanation=plan.get("explanation") or "",
    )
    for key in ("answer", "answer_status", "clarification"):
        plan.setdefault(key, None)
    plan.setdefault("answer_member_ids", [])
    plan.setdefault("write_confirmations", plan.get("write_confirmations") or [])
    return plan


def _bind_confirmed(lowered: Any, confirmed: Mapping[str, Any]) -> Any:
    """Attach the confirmed reference to the write that creates its note, or refuse the plan."""
    if not isinstance(lowered, RequestPlan):
        return lowered
    binding = ReferenceBinding(
        note_id=confirmed["note_id"],
        note_path=confirmed["note_path"],
        fact_locator=confirmed["fact_locator"],
        reference_index=confirmed["reference_index"],
        expected_revision=confirmed["expected_revision"],
        expected_source_hash=confirmed["expected_source_hash"],
        new_name=confirmed["new_name"],
        new_type=confirmed["new_type"],
        form=confirmed.get("form", "fact"),
    )
    actions = list(lowered.actions)
    for position, action in enumerate(actions):
        if isinstance(action, WriteAction) and any(
            name == binding.new_name and note_type == binding.new_type
            for _, name, note_type in action.authorized_new_targets
        ):
            actions[position] = replace(action, reference_binding=binding)
            return replace(lowered, actions=tuple(actions))
    return PlannerClarification(
        "REFERENCE_CREATION_NOT_LOWERED",
        "The confirmed note could not be prepared for creation; nothing was written.",
    )
