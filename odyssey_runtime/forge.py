"""Hefesto's bounded conversational adapter for schema design drafts."""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol

from odyssey_core.observability import normalize_provider_usage

_LOCALES = ("es", "ca", "fr", "en")
DEFAULT_MODEL = "gpt-6-luna"
DEFAULT_REASONING_EFFORT = "low"


def _strict_object(properties: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": dict(properties),
        "required": list(properties),
    }


def _nullable(schema: Mapping[str, Any]) -> dict[str, Any]:
    return {"anyOf": [dict(schema), {"type": "null"}]}


def _forge_response_schema() -> dict[str, Any]:
    """Structured proposal contract; it intentionally contains no full NoteSchema document."""
    text = {"type": "string"}
    locale_map = _strict_object({locale: text for locale in _LOCALES})
    nullable_text = _nullable(text)
    nullable_integer = _nullable({"type": "integer"})
    nullable_string_array = _nullable({"type": "array", "items": text})
    # constraints.progress (docs/architecture/property-progress.md): how Core computes a
    # progress percentage on read; null keys are dropped when the proposal is applied.
    value_match = _nullable(
        _strict_object({"property": text, "values": {"type": "array", "items": text}})
    )
    progress_source = _strict_object(
        {
            "type": text,
            "property": text,
            "direction": {"type": "string", "enum": ["incoming", "outgoing"]},
            "done": value_match,
            "progress": nullable_text,
            "completion": _nullable({"type": "boolean"}),
            "exclude": value_match,
        }
    )
    progress = _strict_object(
        {
            "mode": {"type": "string", "enum": ["manual", "ratio", "relations"]},
            "current": nullable_text,
            "total": nullable_text,
            "sources": _nullable({"type": "array", "items": progress_source}),
        }
    )
    constraints = _strict_object(
        {
            "enum": nullable_string_array,
            "format": nullable_text,
            "minimum": nullable_integer,
            "maximum": nullable_integer,
            "target_types": nullable_string_array,
            "unique_items": _nullable({"type": "boolean"}),
            "hierarchy": _nullable({"type": "boolean"}),
            "progress": _nullable(progress),
        }
    )
    presentation = _strict_object({"names": locale_map, "short_descriptions": locale_map})
    property_proposal = _strict_object(
        {
            "id": text,
            "name": text,
            "meaning": text,
            "definition": text,
            "value_type": text,
            "constraints": constraints,
            "format_label": text,
            "presentation": presentation,
            "facet": nullable_text,
        }
    )
    facet_proposal = _strict_object(
        {
            "id": text,
            "name": text,
            "meaning": text,
            "definition": text,
            "presentation": presentation,
        }
    )
    target = _strict_object(
        {
            "kind": {
                "type": "string",
                "enum": ["create_type", "edit_type", "create_property", "add_facet"],
            },
            "type_id": nullable_text,
        }
    )
    type_proposal = _strict_object(
        {
            "id": text,
            "name": text,
            "meaning": text,
            "definition": text,
            "examples": {"type": "array", "items": text},
            "presentation": presentation,
        }
    )
    chart_column = _strict_object(
        {
            "property_id": text,
            "value_type": text,
            "constraints": _nullable(constraints),
            "unit": nullable_text,
        }
    )
    chart_row = _strict_object(
        {
            "note_name": text,
            "values": {
                "type": "array",
                "items": {
                    "anyOf": [text, {"type": "number"}, {"type": "boolean"}, {"type": "null"}]
                },
            },
        }
    )
    visual_example = _strict_object(
        {
            "question": text,
            "columns": {"type": "array", "items": chart_column},
            "rows": {"type": "array", "items": chart_row},
            "depends_on": {"type": "array", "items": text},
        }
    )
    return _strict_object(
        {
            "assistant_text": text,
            "explanation": text,
            "outcome": {
                "type": "string",
                "enum": ["change", "no_change", "clarification", "reuse_existing"],
            },
            "target": _nullable(target),
            "type_proposal": _nullable(type_proposal),
            "facet_proposal": _nullable(facet_proposal),
            "property_proposals": {"type": "array", "items": property_proposal},
            "selected_property_ids": {"type": "array", "items": text},
            "filter_examples": {
                "type": "array",
                "items": _strict_object({"property_id": text, "filter": text, "purpose": text}),
            },
            "analytics_questions": {"type": "array", "items": text},
            "visual_example": _nullable(visual_example),
            "unresolved_decision": text,
        }
    )


class ForgeResponseClient(Protocol):
    """The subset of the Responses client used by Hefesto."""

    def create(self, **payload: Any) -> Any: ...


class HefestoDesigner:
    """Pass a scoped Forge discussion to the configured Responses model."""

    def __init__(
        self,
        client: ForgeResponseClient | None = None,
        *,
        model: str | None = None,
        synthetic: Callable[[Mapping[str, Any]], Mapping[str, Any]] | None = None,
        max_output_tokens: int | None = None,
        max_request_bytes: int | None = None,
        store: bool | None = None,
    ) -> None:
        self.client = client
        self.model = model or os.environ.get("ODYSSEY_FORGE_MODEL") or DEFAULT_MODEL
        self.synthetic = synthetic
        self.max_output_tokens = max_output_tokens
        self.max_request_bytes = max_request_bytes
        self.store = store
        self.last_request: dict[str, Any] | None = None
        self.last_response: str | None = None
        self.last_usage: dict[str, int] | None = None
        self.last_latency_ms: float | None = None
        self.last_error: dict[str, object] | None = None

    def respond(self, context: Mapping[str, Any]) -> dict[str, Any]:
        """Return Hefesto text, a candidate draft and diagnostic explanation."""
        if self.synthetic is not None:
            return dict(self.synthetic(context))
        if self.client is None:
            if not self.model:
                raise RuntimeError("Hefesto model is not configured")
            from openai import OpenAI

            self.client = OpenAI(max_retries=0).responses
        prompt = (Path(__file__).parent / "prompts/hefesto-forge.txt").read_text(encoding="utf-8")
        payload = {
            "model": self.model,
            "reasoning": {"effort": DEFAULT_REASONING_EFFORT},
            "input": [
                {"role": "developer", "content": prompt},
                {
                    "role": "user",
                    "content": json.dumps(context, ensure_ascii=False, separators=(",", ":")),
                },
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "hefesto_forge_turn",
                    "strict": True,
                    "schema": _forge_response_schema(),
                }
            },
        }
        if self.max_output_tokens is not None:
            payload["max_output_tokens"] = self.max_output_tokens
        if self.store is not None:
            payload["store"] = self.store
        request_size = len(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )
        if self.max_request_bytes is not None and request_size > self.max_request_bytes:
            raise RuntimeError("Hefesto request exceeds the configured request-size ceiling")
        self.last_request = payload
        self.last_response = None
        self.last_usage = None
        self.last_error = None
        started = time.perf_counter()
        try:
            response = self.client.create(**payload)
        except Exception as error:
            self.last_error = {
                "type": type(error).__name__,
                "code": getattr(error, "code", None),
                "status_code": getattr(error, "status_code", None),
            }
            raise
        finally:
            self.last_latency_ms = (time.perf_counter() - started) * 1000
        self.last_usage = normalize_provider_usage(response)
        raw = getattr(response, "output_text", None)
        self.last_response = raw if isinstance(raw, str) else None
        if getattr(response, "status", None) != "completed":
            raise RuntimeError("Hefesto response did not complete")
        if not isinstance(raw, str) or not raw:
            raise RuntimeError("Hefesto response did not contain structured text")
        value = json.loads(raw)
        return value

    def translate_presentations(self, context: Mapping[str, Any]) -> dict[str, Any]:
        """Translate the edited name and brief together, once at explicit save time."""
        request = {"task": "translate_presentations", **dict(context)}
        if self.synthetic is not None:
            return dict(self.synthetic(request))
        if self.client is None:
            if not self.model:
                raise RuntimeError("Hefesto model is not configured")
            from openai import OpenAI

            self.client = OpenAI(max_retries=0).responses
        response = self.client.create(
            model=self.model,
            reasoning={"effort": DEFAULT_REASONING_EFFORT},
            input=[
                {
                    "role": "developer",
                    "content": (
                        Path(__file__).parent / "prompts/hefesto-forge-translations.txt"
                    ).read_text(encoding="utf-8"),
                },
                {"role": "user", "content": json.dumps(request, ensure_ascii=False)},
            ],
            text={
                "format": {
                    "type": "json_schema",
                    "name": "hefesto_forge_translations",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "translations_json": {"type": "string"},
                            "explanation": {"type": "string"},
                        },
                        "required": ["translations_json", "explanation"],
                    },
                }
            },
        )
        if getattr(response, "status", None) != "completed":
            raise RuntimeError("Hefesto translation response did not complete")
        value = json.loads(response.output_text)
        return json.loads(value["translations_json"]) | {"explanation": value["explanation"]}


EVOLVE_MAX_ROUNDS = 8
EVOLVE_MAX_SIMULATIONS = 6


def _evolve_tools() -> list[dict[str, Any]]:
    """Function tools of the schema-evolution turn (same proposal shapes as scoped Forge)."""
    base = _forge_response_schema()["properties"]
    property_proposal = base["property_proposals"]["items"]
    change = _strict_object(
        {
            "kind": {
                "type": "string",
                "enum": [
                    "create_type",
                    "edit_type",
                    "create_property",
                    "edit_property",
                    "add_facet",
                ],
            },
            "type_id": _nullable({"type": "string"}),
            "type_proposal": base["type_proposal"],
            "facet_proposal": base["facet_proposal"],
            "property_proposals": {"type": "array", "items": property_proposal},
        }
    )
    return [
        {
            "type": "function",
            "name": "propose_changes",
            "description": "Replace the draft's whole change set; Core applies it to the "
            "published schema and returns a summary or the technical reason it is not "
            "publishable.",
            "strict": True,
            "parameters": _strict_object({"changes": {"type": "array", "items": change}}),
        },
        {
            "type": "function",
            "name": "simulate_examples",
            "description": "Run Odyssey's unchanged engine on example messages over a "
            "disposable copy of the user's notes, with the proposed or the published "
            "schema. Nothing is saved.",
            "strict": True,
            "parameters": _strict_object(
                {
                    "messages": {"type": "array", "items": {"type": "string"}},
                    "schema": {"type": "string", "enum": ["proposed", "published"]},
                }
            ),
        },
        {
            "type": "function",
            "name": "find_cases",
            "description": "Search only this user's own past requests (message or answer "
            "contains every word, or an exact request ID). Returns up to five candidates; "
            "read-only.",
            "strict": True,
            "parameters": _strict_object(
                {"query": {"type": "string"}, "request_id": _nullable({"type": "string"})}
            ),
        },
        {
            "type": "function",
            "name": "read_case",
            "description": "Read one of this user's past requests: exact message, answer, "
            "receipt of effects and the observable diagnostics kept for it (stage "
            "explanations, tools, outcomes, version when recorded). Read-only.",
            "strict": True,
            "parameters": _strict_object(
                {"request_id": {"type": "string"}, "conversation_id": {"type": "string"}}
            ),
        },
        {
            "type": "function",
            "name": "read_notes",
            "description": "Read up to five of this user's current notes by ID (for example the "
            "IDs in a case's effects or in another note's links): name, type, properties, "
            "text and links. Read-only.",
            "strict": True,
            "parameters": _strict_object(
                {"note_ids": {"type": "array", "items": {"type": "string"}}}
            ),
        },
    ]


def _evolve_output_schema() -> dict[str, Any]:
    text = {"type": "string"}
    return _strict_object(
        {
            "assistant_text": text,
            "explanation": text,
            "goal": text,
            "assessment": {
                "type": "string",
                "enum": ["met", "partial", "not_met", "not_simulated"],
            },
            "outcome": {
                "type": "string",
                "enum": ["change", "no_change", "clarification", "reuse_existing"],
            },
            "example_messages": {"type": "array", "items": text},
            "simulation_reviews": {
                "type": "array",
                "items": _strict_object(
                    {
                        "message": text,
                        "schema": {"type": "string", "enum": ["proposed", "published"]},
                        "verdict": {
                            "type": "string",
                            "enum": ["expected", "unexpected", "technical_failure"],
                        },
                        "comment": text,
                    }
                ),
            },
            "untested": text,
        }
    )


class HefestoEvolver:
    """Run one schema-evolution turn: propose, simulate and refine with native tool calls.

    ``apply_changes(changes) -> summary`` and ``simulate(messages, which) -> results`` are Core
    and runtime callables; this adapter only relays the model's calls, within fixed round and
    simulation budgets, and returns the final structured answer with what was simulated.
    """

    def __init__(
        self,
        client: Any = None,
        *,
        model: str | None = None,
        synthetic: Callable[..., Mapping[str, Any]] | None = None,
    ) -> None:
        self.client = client
        self.model = model or os.environ.get("ODYSSEY_FORGE_MODEL") or DEFAULT_MODEL
        self.synthetic = synthetic
        self.usage: list[dict[str, int] | None] = []

    def run(
        self,
        context: Mapping[str, Any],
        apply_changes: Callable[[list[Mapping[str, Any]]], Mapping[str, Any]],
        simulate: Callable[[list[str], str], list[Mapping[str, Any]]],
        progress: Callable[[Mapping[str, Any]], None] = lambda event: None,
        cases: Mapping[str, Callable[..., Any]] | None = None,
        *,
        usage: list[dict[str, Any] | None] | None = None,
    ) -> dict[str, Any]:
        """``cases`` holds read-only ``find(query, request_id)`` and ``read(request_id,
        conversation_id)`` over the user's own history and ``notes(note_ids)`` over the user's
        current notes; without them those tools report that they are unavailable.

        ``usage`` receives this run's provider usage, one entry per call (``None`` when a call
        failed without usage), so concurrent turns never share one list."""
        cases = cases or {}
        self.usage = usage if usage is not None else []
        if self.synthetic is not None:
            return dict(self.synthetic(context, apply_changes, simulate, progress, cases))
        if self.client is None:
            from openai import OpenAI

            self.client = OpenAI(max_retries=0).responses
        prompt = (Path(__file__).parent / "prompts/hefesto-evolve.txt").read_text(encoding="utf-8")
        history: list[Any] = [
            {"role": "developer", "content": prompt},
            {
                "role": "user",
                "content": json.dumps(context, ensure_ascii=False, separators=(",", ":")),
            },
        ]
        simulations: list[Mapping[str, Any]] = []
        cases_read: list[Mapping[str, Any]] = []
        simulated = 0
        for round_index in range(EVOLVE_MAX_ROUNDS):
            progress({"stage": "thinking", "round": round_index})
            try:
                response = self.client.create(
                    model=self.model,
                    reasoning={"effort": DEFAULT_REASONING_EFFORT},
                    store=False,
                    include=["reasoning.encrypted_content"],
                    tools=_evolve_tools(),
                    input=history,
                    text={
                        "format": {
                            "type": "json_schema",
                            "name": "hefesto_evolve_turn",
                            "strict": True,
                            "schema": _evolve_output_schema(),
                        }
                    },
                )
            except Exception:
                self.usage.append(None)  # reached or not, its cost is unknown
                raise
            self.usage.append(normalize_provider_usage(response))
            history.extend(item.model_dump(exclude_none=True) for item in response.output)
            calls = [
                item for item in response.output if getattr(item, "type", None) == "function_call"
            ]
            if not calls:
                raw = getattr(response, "output_text", None)
                if getattr(response, "status", None) != "completed" or not raw:
                    raise RuntimeError("Hefesto response did not complete")
                return json.loads(raw) | {"simulations": simulations, "cases": cases_read}
            for call in calls:
                try:
                    args = json.loads(call.arguments)
                except ValueError as error:
                    output: Any = {"error": f"invalid JSON arguments: {error}"}
                else:
                    if call.name == "propose_changes":
                        output = apply_changes(list(args["changes"]))
                    elif call.name == "simulate_examples":
                        messages = [m for m in args["messages"] if m.strip()]
                        room = EVOLVE_MAX_SIMULATIONS - simulated
                        if room <= 0:
                            output = {"error": "simulation budget of this turn is used; answer"}
                        else:
                            results = simulate(messages[:room], args["schema"])
                            simulated += len(results)
                            simulations.extend(results)
                            output = {
                                "results": results,
                                **({"skipped": messages[room:]} if len(messages) > room else {}),
                            }
                    elif call.name == "find_cases" and "find" in cases:
                        output = {"candidates": cases["find"](args["query"], args["request_id"])}
                    elif call.name == "read_case" and "read" in cases:
                        found = cases["read"](args["request_id"], args["conversation_id"])
                        if found is None:
                            output = {"error": "no such request in this user's history"}
                        else:
                            output = found
                            if all(c.get("request_id") != found["request_id"] for c in cases_read):
                                cases_read.append(found)
                    elif call.name == "read_notes" and "notes" in cases:
                        output = {"notes": cases["notes"](list(args["note_ids"])[:5])}
                    elif call.name in {"find_cases", "read_case", "read_notes"}:
                        output = {"error": "the user's history is not available here"}
                    else:
                        output = {"error": f"unknown tool {call.name}"}
                history.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": json.dumps(output, ensure_ascii=False, default=str),
                    }
                )
        # Out of rounds: report transparently what was simulated instead of failing silently.
        return {
            "assistant_text": "",
            "explanation": "round budget exhausted before a final answer",
            "goal": "",
            "assessment": "not_met" if simulations else "not_simulated",
            "outcome": "no_change",
            "example_messages": [],
            "simulation_reviews": [],
            "untested": "",
            "incomplete": True,
            "simulations": simulations,
            "cases": cases_read,
        }
