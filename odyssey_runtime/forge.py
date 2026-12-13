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
    constraints = _strict_object(
        {
            "enum": nullable_string_array,
            "format": nullable_text,
            "minimum": nullable_integer,
            "maximum": nullable_integer,
            "target_types": nullable_string_array,
            "unique_items": _nullable({"type": "boolean"}),
            "hierarchy": _nullable({"type": "boolean"}),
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
            "type_proposal": _nullable(type_proposal),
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
