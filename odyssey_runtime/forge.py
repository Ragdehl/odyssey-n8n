"""Hefesto's bounded conversational adapter for schema design drafts."""

from __future__ import annotations

import json
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, Protocol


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
    ) -> None:
        self.client = client
        self.model = model or os.environ.get("ODYSSEY_FORGE_MODEL")
        self.synthetic = synthetic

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
        response = self.client.create(
            model=self.model,
            input=[
                {"role": "developer", "content": prompt},
                {
                    "role": "user",
                    "content": json.dumps(context, ensure_ascii=False, separators=(",", ":")),
                },
            ],
            text={
                "format": {
                    "type": "json_schema",
                    "name": "hefesto_forge_turn",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "assistant_text": {"type": "string"},
                            "draft_document_json": {"type": "string"},
                            "property_suggestions_json": {"type": "string"},
                            "filter_examples_json": {"type": "string"},
                            "analytics_questions_json": {"type": "string"},
                            "visual_example_json": {"type": "string"},
                            "explanation": {"type": "string"},
                        },
                        "required": [
                            "assistant_text",
                            "draft_document_json",
                            "explanation",
                            "property_suggestions_json",
                            "filter_examples_json",
                            "analytics_questions_json",
                            "visual_example_json",
                        ],
                    },
                }
            },
        )
        if getattr(response, "status", None) != "completed":
            raise RuntimeError("Hefesto response did not complete")
        raw = getattr(response, "output_text", None)
        if not isinstance(raw, str) or not raw:
            raise RuntimeError("Hefesto response did not contain structured text")
        value = json.loads(raw)
        # Parse only the transport envelope. Core's approval operation owns schema compatibility.
        document = json.loads(value["draft_document_json"])
        suggestions = json.loads(value.get("property_suggestions_json", "[]"))
        filter_examples = json.loads(value.get("filter_examples_json", "[]"))
        analytics_questions = json.loads(value.get("analytics_questions_json", "[]"))
        visual_example = json.loads(value.get("visual_example_json", "{}"))
        return {
            "assistant_text": value["assistant_text"],
            "draft_document": document,
            "property_suggestions": suggestions,
            "filter_examples": filter_examples,
            "analytics_questions": analytics_questions,
            "visual_example": visual_example,
            **({"explanation": value["explanation"]} if "explanation" in value else {}),
        }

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
