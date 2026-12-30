"""Guarded adapters for the frozen isolated semantic WRITE stages."""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from pathlib import Path
from threading import Lock
from time import perf_counter
from typing import Any

from experiments.semantic_reference_lab import (
    diagnostic_variants,
    first_luna_live,
    luna_v5_log,
    nova_v34_sequential_properties,
    vesta_compact,
)
from odyssey_core.context import (
    ContextIndex,
    ContextIndexError,
    ContextPackage,
    ContextRetrievalError,
    get_context,
)
from odyssey_core.contextual import (
    ContextualResolutionRequest,
)
from odyssey_core.filtering import supported_filter_operators
from odyssey_core.identity import _normalize_reference
from odyssey_core.identity_boundary import (
    AuthenticatedActorContext,
    SelfBindingError,
    SelfBindingRepository,
)
from odyssey_core.note_queries import NotesQueryError, NotesQueryService
from odyssey_core.notes import parse_note, validate_note
from odyssey_core.observability import (
    OperationalOutcome,
    ProviderCallEvidence,
    deep_write_trace_enabled,
    normalize_provider_usage,
    safe_diagnostic_value,
)
from odyssey_core.planner_capabilities import build_planner_capabilities
from odyssey_core.resolution import ExistingEntityOutcome
from odyssey_core.semantic import find_semantic_entity_candidates
from odyssey_core.storage import VaultRepository
from odyssey_core.write_proposals import expand_collection_bindings

_ROOT = Path(__file__).resolve().parents[1]
_LUNA_B_PROMPT = (
    _ROOT / "docs/experiments/results/kronos-compact-20261129/luna-b-compacta-propuesta.txt"
)
_LUNA_B_SCHEMA = _ROOT / "odyssey_runtime/hermes-references-schema-d2.json"
_NOVA_FIRST_ENTITY_PROMPT = (
    _ROOT / "docs/experiments/results/nova-first-entity-v1-20261130/nova-facts-first-entity-v1.txt"
)
_VESTA_EXPLANATION_PROMPT = (
    _ROOT
    / "docs/experiments/results/temporal-consumers-20261129/explanation-restored-20261130/vesta-properties-explanation.txt"
)
_ATOM_PROMPT = _ROOT / "odyssey_runtime/prompts/atom.txt"
_ORFEO_PROMPT = _ROOT / "odyssey_runtime/prompts/orfeo.txt"
_POLARIS_PROMPT = _ROOT / "odyssey_runtime/prompts/polaris.txt"
_NOVA_FACT_PROMPT = _ROOT / "odyssey_runtime/prompts/nova-facts.txt"
_HERMES_PROMPT = _ROOT / "odyssey_runtime/prompts/hermes-d2-cardinality.txt"
_ORFEO_UNIFIED_PROMPT = _ROOT / "odyssey_runtime/prompts/orfeo-unified-d2.txt"
_ORFEO_UNIFIED_INSTRUCTIONS_PROMPT = (
    _ROOT / "odyssey_runtime/prompts/orfeo-unified-instructions-d2.txt"
)
_APOLO_PROMPT = _ROOT / "odyssey_runtime/prompts/apolo.txt"
_APOLO_WRITE_REVIEW_PROMPT = _ROOT / "odyssey_runtime/prompts/apolo-write-review.txt"
_VESTA_PRE_ATLAS_PROMPT = _ROOT / "odyssey_runtime/prompts/vesta-pre-atlas.txt"
_GAIA_PRE_ATLAS_PROMPT = _ROOT / "odyssey_runtime/prompts/gaia-identity.txt"


class PublicAthenaGuide:
    """Answer only planner-selected product-help requests using public product context."""

    MODEL = "gpt-6-luna"

    def __init__(self, schema: Mapping[str, Any], client: Any | None = None) -> None:
        self.schema = schema  # Read the active schema, including later Forge publications.
        if client is None:
            from openai import OpenAI

            client = OpenAI(max_retries=0)
        self.client = client
        self.last_usage: dict[str, Any] | None = None

    def respond(
        self,
        request: str,
        conversation_context: Sequence[Mapping[str, str]],
        authorized_read_context: Sequence[Mapping[str, Any]] = (),
        interface_language: str | None = None,
        *,
        calls: list[dict[str, Any]] | None = None,
    ) -> Mapping[str, Any]:
        """``calls`` receives one entry per provider request actually sent by this answer:
        its usage (cached input included) once the provider responded, ``None`` otherwise.
        Evidence only: it changes neither the request nor how the response is read."""
        self.last_usage = None
        prompt = (_ROOT / "odyssey_runtime/prompts/athena-guide.txt").read_text(encoding="utf-8")
        documentation = (_ROOT / "docs/product/athena-guide-capabilities.md").read_text(
            encoding="utf-8"
        )
        call: dict[str, Any] = {"usage": None, "responded": False}
        if calls is not None:
            calls.append(call)
        response = self.client.responses.create(
            model=self.MODEL,
            reasoning={"effort": "low"},
            store=False,
            max_output_tokens=2048,
            instructions=prompt,
            input=json.dumps(
                {
                    "support_request": request,
                    "conversation_context": list(conversation_context),
                    "authorized_read_context": list(authorized_read_context),
                    "public_product_documentation": documentation,
                    "active_note_schema": self.schema,
                    "interface_language": interface_language,
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            text={
                "format": {
                    "type": "json_schema",
                    "name": "athena_guide_response",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "message": {"type": "string"},
                            "feedback_report": {"type": ["string", "null"]},
                            "explanation": {"type": "string"},
                            "visualization_demos": {
                                "type": ["array", "null"],
                                "items": {
                                    "type": "string",
                                    "enum": [
                                        "bar",
                                        "line",
                                        "donut",
                                        "kpi",
                                        "map",
                                        "graph",
                                        "heatmap",
                                        "timeline",
                                        "gantt",
                                        "bubble",
                                        "treemap",
                                        "stacked_bar",
                                        "scatter",
                                    ],
                                },
                                "maxItems": 13,
                            },
                            "forge_proposal": {
                                "type": ["object", "null"],
                                "additionalProperties": False,
                                "properties": {
                                    "scope": {
                                        "type": ["object", "null"],
                                        "additionalProperties": False,
                                        "properties": {
                                            "kind": {
                                                "type": "string",
                                                "enum": [
                                                    "create_type",
                                                    "edit_type",
                                                    "create_property",
                                                    "edit_property",
                                                ],
                                            },
                                            "type_id": {"type": ["string", "null"]},
                                            "property_id": {"type": ["string", "null"]},
                                        },
                                        "required": ["kind", "type_id", "property_id"],
                                    }
                                },
                                "required": ["scope"],
                            },
                        },
                        "required": [
                            "message",
                            "feedback_report",
                            "explanation",
                            "forge_proposal",
                            "visualization_demos",
                        ],
                    },
                }
            },
        )
        call.update(usage=normalize_provider_usage(response), responded=True)
        self.last_usage = _usage(response)
        return _parse_response(response)


def authenticated_self_reference(
    hermes: Mapping[str, Any],
    bindings: Sequence[Mapping[str, Any]],
    authenticated_self: Mapping[str, Any],
) -> str:
    """Return SELF's stable local ref, reusing an authorized binding or the next free slot."""
    stable_id = authenticated_self.get("stable_id")
    for binding in bindings:
        if (
            binding.get("stable_id") == stable_id
            and binding.get("state") in {"existing", "self"}
            and isinstance(binding.get("ref"), str)
        ):
            return binding["ref"]
    expanded, _collections = expand_collection_bindings(
        bindings,
        tuple(f"r{index}" for index, _ in enumerate(hermes.get("references", ()))),
    )
    for binding in expanded:
        if binding.get("stable_id") == stable_id and isinstance(binding.get("ref"), str):
            return binding["ref"]
    used = {f"r{index}" for index, _ in enumerate(hermes.get("references", ()))}
    used.update(binding.get("ref") for binding in bindings if isinstance(binding.get("ref"), str))
    indexes = [int(ref[1:]) for ref in used if ref.startswith("r") and ref[1:].isdigit()]
    return f"r{max(indexes, default=-1) + 1}"


def _schema_for_model(schema: Mapping[str, Any]) -> dict[str, Any]:
    """Keep UI-only names and summaries out of semantic model inputs."""
    projected = dict(schema)
    projected["types"] = [
        {key: value for key, value in note_type.items() if key != "presentation"}
        | {
            "properties": [
                {key: value for key, value in field.items() if key != "presentation"}
                for field in note_type.get("properties", ())
            ]
        }
        for note_type in schema.get("types", ())
    ]
    return projected


def _atomic_fact_projection(
    repository: VaultRepository,
    schema: Mapping[str, Any],
    context_index: ContextIndex,
    note_ids: Sequence[str],
) -> list[dict[str, Any]]:
    """Project editable atomic occurrences and their canonical note snapshots."""
    details = NotesQueryService(repository, schema, context_index).details(note_ids)
    return [
        {
            "note_id": note_id,
            "name": detail.note.name,
            "revision": detail.revision,
            "source_hash": detail.source_hash,
            "atomic_facts": [
                {"fact_locator": locator, "text": text} for locator, text in detail.atomic_facts
            ],
        }
        for note_id, detail in details.items()
    ]


class GuardedContextualReasoner:
    """Call the exact frozen Atlas C-log payload through the installed synthetic guard."""

    model = "gpt-5.6-luna"
    reasoning_effort = "medium"

    def __init__(self, call: Any, diagnostic_trace: dict[str, Any] | None = None) -> None:
        self.call = call
        self.last_usage: dict[str, Any] | None = None
        self.diagnostic_trace = diagnostic_trace

    def resolve(
        self, request: ContextualResolutionRequest
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        local_request = {
            "reference": request.reference,
            "context": request.context,
            "entity_type": request.entity_type,
            "candidates": [
                {"id": candidate.id, "evidence": candidate.evidence}
                for candidate in request.candidates
            ],
        }
        call = {"request": local_request, "description": request.context}
        _request, payload = diagnostic_variants.atlas_payload(call)
        payload["input"][0]["content"] += (
            "\n\nUse original_message as the primary evidence of what the user expressed. "
            "Hermes descriptions, Atenea type proposals and Vesta search criteria are auxiliary "
            "interpretations, not independent confirmation. Do not treat an inferred category or "
            "relation as explicit evidence unless the original wording supports it."
        )
        response = self.call("atlas", payload)
        raw_text = first_luna_live._response_text(response)
        parsed = json.loads(raw_text)
        decision = parsed
        _explanation = parsed.get("explanation")
        if self.diagnostic_trace is not None:
            self.diagnostic_trace.setdefault("atlas_contextual", []).append(
                {
                    "input": safe_diagnostic_value(local_request),
                    "parsed_output": safe_diagnostic_value(parsed),
                    "interpreted_output": safe_diagnostic_value(decision),
                    "explanation": safe_diagnostic_value(_explanation),
                }
            )
        usage = _usage(response)
        self.last_usage = usage
        return decision, usage or {}


class GuardedWriteStageAdapters:
    """Run Luna V5-log, shared Atlas resolution, Gaia V2-log, Nova Facts and Vesta compact."""

    def __init__(
        self,
        *,
        schema: Mapping[str, Any],
        repository: VaultRepository,
        semantic_index: Any,
        embedder: Any,
        actor: AuthenticatedActorContext | None,
        self_binding_repository: SelfBindingRepository | None,
        persist_diagnostic_trace: Callable[[Mapping[str, Any]], None] | None = None,
        context_limit: int = 10,
        context_index: ContextIndex | None = None,
        interface_language: str | None = None,
    ) -> None:
        self.context_index = context_index
        self.schema = dict(schema)
        self.repository = repository
        self.semantic_index = semantic_index
        self.embedder = embedder
        self.actor = actor
        self.self_binding_repository = self_binding_repository
        self.persist_diagnostic_trace = persist_diagnostic_trace
        self.context_limit = context_limit
        self.interface_language = (
            interface_language if interface_language in {"es", "ca", "fr", "en"} else None
        )
        self._evidence_lock = Lock()
        # Product sequential mode uses the official SDK directly; the historical helper
        # deliberately requires explicit synthetic-lab mode.
        if os.environ.get("ODYSSEY_WRITE_PIPELINE", "").strip().lower() == "sequential":
            from openai import OpenAI

            self.client = OpenAI(max_retries=0)
        else:
            self.client = first_luna_live._provider_client()
        self.provider_calls: list[ProviderCallEvidence] = []
        self.diagnostic_trace: dict[str, Any] | None = (
            {"provider_calls": [], "atlas_resolutions": [], "atlas_contextual": []}
            if deep_write_trace_enabled()
            else None
        )
        self.contextual_reasoner = GuardedContextualReasoner(self._call, self.diagnostic_trace)
        self.last_usage: dict[str, Any] | None = None
        self.last_atlas_evidence: list[Mapping[str, Any]] = []

    def luna(
        self,
        message: str,
        conversation_context: Sequence[Mapping[str, str]],
        reference_time: Mapping[str, str],
        *,
        shared_identity_context: Sequence[Mapping[str, Any]] = (),
    ) -> Mapping[str, Any]:
        payload = luna_v5_log.luna_payload(message)
        payload["instructions"] = _HERMES_PROMPT.read_text(encoding="utf-8")
        hermes_schema = json.loads(_LUNA_B_SCHEMA.read_text(encoding="utf-8"))
        hermes_schema["properties"].pop("intent", None)
        hermes_schema["required"] = [key for key in hermes_schema["required"] if key != "intent"]
        reference_schema = hermes_schema["properties"]["references"]["items"]
        reference_schema["properties"]["cardinality"] = {
            "type": "string",
            "enum": ["single", "set"],
        }
        if "cardinality" not in reference_schema["required"]:
            reference_schema["required"].append("cardinality")
        groups = [
            row
            for row in shared_identity_context
            if isinstance(row, Mapping)
            and isinstance(row.get("group_index"), int)
            and isinstance(row.get("local_mentions"), list)
            and isinstance(row.get("other_mentions"), list)
        ]
        if groups:
            suffix_path = _HERMES_PROMPT.with_name("hermes-shared-identities-suffix.txt")
            payload["instructions"] += "\n\n" + suffix_path.read_text(encoding="utf-8")
            group_indexes = list(dict.fromkeys(row["group_index"] for row in groups))
            reference_schema["properties"]["shared_group_index"] = {
                "type": ["integer", "null"],
                "enum": [*group_indexes, None],
            }
            if "shared_group_index" not in reference_schema["required"]:
                reference_schema["required"].append("shared_group_index")
            payload["input"] += (
                "\n\nOrfeo shared_identity_context (semantic correspondence only):\n"
                + json.dumps(groups, ensure_ascii=False, separators=(",", ":"))
            )
        payload["text"]["format"]["schema"] = hermes_schema
        response = self._call("luna", payload)
        raw = first_luna_live._response_text(response)
        value = json.loads(raw)
        self.last_usage = _usage(response)
        return value

    def luna_shared(
        self,
        message: str,
        conversation_context: Sequence[Mapping[str, str]],
        reference_time: Mapping[str, str],
        *,
        shared_identity_context: Sequence[Mapping[str, Any]],
    ) -> Mapping[str, Any]:
        """Interpret one unit with only Orfeo's request-local shared identity context."""
        return self.luna(
            message,
            conversation_context,
            reference_time,
            shared_identity_context=shared_identity_context,
        )

    def kronos(
        self,
        message: str,
        conversation_context: Sequence[Mapping[str, str]],
        reference_time: Mapping[str, str],
    ) -> Mapping[str, Any]:
        """Interpret temporal meaning independently from Luna for every in-scope message."""
        prompt = _ROOT / "docs/experiments/results/kronos-compact-20261129/prompt-compacto.txt"
        schema = _ROOT / "docs/experiments/results/kronos-compact-20261129/schema-compacto.json"
        payload = {
            "model": "gpt-5.6-luna",
            "reasoning": {"effort": "low"},
            "store": False,
            "max_output_tokens": 2048,
            "instructions": prompt.read_text(encoding="utf-8"),
            "input": json.dumps(
                {
                    "message": message,
                    "reference_time": reference_time,
                    "conversation_context": list(conversation_context),
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "kronos_temporal_interpretation",
                    "strict": True,
                    "schema": json.loads(schema.read_text(encoding="utf-8")),
                }
            },
        }
        response = self._call("kronos", payload)
        value = _parse_response(response)
        self.last_usage = _usage(response)
        return value

    def atom(
        self, message: str, conversation_context: Sequence[Mapping[str, str]]
    ) -> Mapping[str, Any]:
        return self._structured_stage(
            "atom",
            _ATOM_PROMPT,
            {"message": message, "conversation_context": list(conversation_context)},
            "atom_units",
            {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "units": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "fact": {"type": ["string", "null"]},
                                "instructions": {"type": "array", "items": {"type": "string"}},
                            },
                            "required": ["fact", "instructions"],
                        },
                    },
                    "explanation": {"type": "string"},
                },
                "required": ["units", "explanation"],
            },
        )

    def orfeo(
        self,
        message: str,
        atom: Mapping[str, Any],
        *,
        resolve_instructions: bool = False,
    ) -> Mapping[str, Any]:
        output_schema = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "operations": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "operation": {
                                "type": "string",
                                "enum": ["WRITE", "READ", "SUPPORT", "CLARIFY", "UNSUPPORTED"],
                            },
                            "unit_index": {"type": "integer"},
                            "depends_on": {"type": "array", "items": {"type": "integer"}},
                            "requires_prior_result": {"type": "boolean"},
                            "visualization_question": {"type": ["string", "null"]},
                        },
                        "required": [
                            "operation",
                            "unit_index",
                            "depends_on",
                            "requires_prior_result",
                            "visualization_question",
                        ],
                    },
                },
                "explanation": {"type": "string"},
            },
            "required": ["operations", "explanation"],
        }
        prompt = _ORFEO_PROMPT
        if resolve_instructions:
            # Experimental contract: the active planner keeps the validated default.
            prompt = _ORFEO_PROMPT.with_name("orfeo-instructions.txt")
            item = output_schema["properties"]["operations"]["items"]
            item["properties"]["resolution_requests"] = {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {"question": {"type": "string"}, "purpose": {"type": "string"}},
                    "required": ["question", "purpose"],
                },
            }
            item["required"].append("resolution_requests")
        return self._structured_stage(
            "orfeo",
            prompt,
            {"message": message, "atom": atom},
            "orfeo_operation",
            output_schema,
        )

    def orfeo_unified(
        self,
        message: str,
        conversation_context: Sequence[Mapping[str, str]],
        *,
        resolve_instructions: bool = False,
    ) -> Mapping[str, Any]:
        """Decompose and schedule in one native structured response."""
        schema = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "units": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "fact": {"type": ["string", "null"]},
                            "instructions": {"type": "array", "items": {"type": "string"}},
                        },
                        "required": ["fact", "instructions"],
                    },
                },
                "operations": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "operation": {
                                "type": "string",
                                "enum": ["WRITE", "READ", "SUPPORT", "CLARIFY", "UNSUPPORTED"],
                            },
                            "unit_index": {"type": "integer"},
                            "depends_on": {"type": "array", "items": {"type": "integer"}},
                            "requires_prior_result": {"type": "boolean"},
                            "visualization_question": {"type": ["string", "null"]},
                        },
                        "required": [
                            "operation",
                            "unit_index",
                            "depends_on",
                            "requires_prior_result",
                            "visualization_question",
                        ],
                    },
                },
                "explanation": {"type": "string"},
                "shared_entities": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "mentions": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "additionalProperties": False,
                                    "properties": {
                                        "unit_index": {"type": "integer"},
                                        "mention": {"type": "string"},
                                    },
                                    "required": ["unit_index", "mention"],
                                },
                            }
                        },
                        "required": ["mentions"],
                    },
                },
            },
            "required": ["units", "operations", "explanation"],
        }
        schema["required"].append("shared_entities")
        prompt = _ORFEO_UNIFIED_PROMPT
        if resolve_instructions:
            prompt = _ORFEO_UNIFIED_INSTRUCTIONS_PROMPT
            item = schema["properties"]["operations"]["items"]
            item["properties"]["resolution_requests"] = {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {"question": {"type": "string"}, "purpose": {"type": "string"}},
                    "required": ["question", "purpose"],
                },
            }
            item["required"].append("resolution_requests")
        return self._structured_stage(
            "orfeo",
            prompt,
            {"message": message, "conversation_context": list(conversation_context)},
            "orfeo_unified",
            schema,
            reasoning_effort="medium",
        )

    def circe(
        self,
        unit: Mapping[str, Any],
        message: str,
        resolutions: Sequence[Mapping[str, Any]],
        prior_results: Mapping[str, Any],
        reference_time: Mapping[str, str],
    ) -> Mapping[str, Any]:
        """Experimental instruction resolution; not a storage operation or stage override."""
        return self._structured_stage(
            "circe",
            _ORFEO_PROMPT.with_name("circe.txt"),
            {
                "unit": unit,
                "message": message,
                "resolutions": list(resolutions),
                "prior_results": prior_results,
                "reference_time": reference_time,
            },
            "circe_instruction_resolution",
            {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "status": {"type": "string", "enum": ["ready", "no_op", "clarify"]},
                    "instructions": {"type": "array", "items": {"type": "string"}},
                    "confirmed_note_ids": {"type": "array", "items": {"type": "string"}},
                    "explanation": {"type": "string"},
                },
                "required": ["status", "instructions", "confirmed_note_ids", "explanation"],
            },
            reasoning_effort="medium",
        )

    def circe_after_atlas(
        self,
        *,
        unit: Mapping[str, Any],
        message: str,
        hermes: Mapping[str, Any] | None,
        temporal_interpretation: Mapping[str, Any] | None,
        atlas_result: Mapping[str, Any],
        atlas_evidence: Sequence[Mapping[str, Any]],
        prior_results: Mapping[str, Any],
        reference_time: Mapping[str, str],
        review_feedback: str | None = None,
        function_tools: Sequence[Mapping[str, Any]] = (),
        function_dispatch: Callable[[str, Mapping[str, Any]], Mapping[str, Any]] | None = None,
    ) -> Mapping[str, Any]:
        """Propose ordered capabilities after Atlas for one WRITE instruction."""
        collection_refs = {
            f"r{index}"
            for index, reference in enumerate((hermes or {}).get("references", ()))
            if isinstance(reference, Mapping) and reference.get("cardinality") == "set"
        }
        confirmed_notes_by_ref: list[tuple[str, str]] = []
        seen_confirmed_notes: set[tuple[str, str]] = set()
        for reference_result in atlas_result.get("reference_results", ()):
            if (
                not isinstance(reference_result, Mapping)
                or reference_result.get("status") != "resolved"
            ):
                continue
            member_ids = reference_result.get("member_ids")
            ref = reference_result.get("ref")
            if (
                not isinstance(member_ids, (list, tuple))
                or len(member_ids) != 1
                or not isinstance(member_ids[0], str)
                or not member_ids[0]
                or not isinstance(ref, str)
                or not ref
                or ref in collection_refs
                or reference_result.get("member_result_id") is not None
            ):
                continue
            confirmed_note = (ref, member_ids[0])
            if confirmed_note not in seen_confirmed_notes:
                seen_confirmed_notes.add(confirmed_note)
                confirmed_notes_by_ref.append(confirmed_note)

        schema_properties_by_type = {
            type_row.get("id"): {
                prop.get("id")
                for prop in type_row.get("properties", ())
                if isinstance(prop, Mapping) and isinstance(prop.get("id"), str)
            }
            for type_row in self.schema.get("types", ())
            if isinstance(type_row, Mapping) and isinstance(type_row.get("id"), str)
        }
        confirmed_current_properties: list[dict[str, Any]] = []
        projected_notes: set[tuple[str, str]] = set()
        for evidence in atlas_evidence:
            if not isinstance(evidence, Mapping) or evidence.get("tool_name") != "read_notes":
                continue
            output = evidence.get("output")
            notes = output.get("notes", ()) if isinstance(output, Mapping) else ()
            for note in notes:
                if not isinstance(note, Mapping):
                    continue
                note_id = note.get("id")
                note_type = note.get("type")
                if not isinstance(note_id, str) or not isinstance(note_type, str):
                    continue
                declared_fields = schema_properties_by_type.get(note_type, set())
                properties = note.get("properties")
                if not isinstance(properties, Mapping):
                    continue
                current_properties = {
                    field: value for field, value in properties.items() if field in declared_fields
                }
                if not current_properties:
                    continue
                for ref, confirmed_note_id in confirmed_notes_by_ref:
                    key = (ref, confirmed_note_id)
                    if confirmed_note_id == note_id and key not in projected_notes:
                        projected_notes.add(key)
                        confirmed_current_properties.append(
                            {
                                "ref": ref,
                                "note_id": note_id,
                                "type": note_type,
                                "current_declared_properties": current_properties,
                            }
                        )

        refs = list(
            dict.fromkeys(
                x["ref"]
                for x in atlas_result.get("reference_results", [])
                if x.get("status") == "resolved" and len(x.get("member_ids", [])) == 1
            )
        )
        has_calendar = any(
            row.get("managed_by") == "calendar"
            for row in self.schema.get("types", [])
            if isinstance(row, Mapping)
        )
        destinations = list(refs)
        if has_calendar:
            destinations.append("calendar")
        resolved_properties_schema: dict[str, Any] = {"type": "null"}
        if refs:
            resolved_properties_schema = {
                "type": ["array", "null"],
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "target_ref": {"type": "string", "enum": refs},
                        "field": {"type": "string"},
                        "op": {"type": "string", "enum": ["set", "remove"]},
                        "value": {"type": ["string", "number", "boolean", "null"]},
                    },
                    "required": ["target_ref", "field", "op", "value"],
                },
            }
        resolved_destination_schema: dict[str, Any] = {"type": "null"}
        if destinations:
            resolved_destination_schema = {
                "type": ["object", "null"],
                "additionalProperties": False,
                "properties": {
                    "destination": {"type": "string", "enum": destinations},
                    "calendar_date": {"type": ["string", "null"]},
                },
                "required": ["destination", "calendar_date"],
            }
        input_value = {
            **(
                {"confirmed_current_properties": confirmed_current_properties}
                if confirmed_current_properties
                else {}
            ),
            "unit": unit,
            "message": message,
            "hermes": hermes,
            "temporal_interpretation": temporal_interpretation,
            "atlas_result": atlas_result,
            "atlas_evidence": list(atlas_evidence),
            "prior_results": prior_results,
            "reference_time": reference_time,
            "note_schema": _schema_for_model(self.schema),
        }
        if review_feedback is not None:
            input_value["review_feedback"] = review_feedback
        output_schema = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "status": {
                    "type": "string",
                    "enum": ["default", "plan", "no_op", "clarify", "unsupported"],
                },
                "actions": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "capability": {
                                "type": "string",
                                "enum": [
                                    "core_record",
                                    "core_delete_fact",
                                    "core_delete_note",
                                    "core_replace_fact",
                                    "core_move_fact",
                                ],
                            },
                            "instructions": {"type": "array", "items": {"type": "string"}},
                            "note_ids": {"type": "array", "items": {"type": "string"}},
                            "fact_targets": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "additionalProperties": False,
                                    "properties": {
                                        "note_id": {"type": "string"},
                                        "fact_locator": {"type": "string"},
                                    },
                                    "required": ["note_id", "fact_locator"],
                                },
                            },
                        },
                        "required": ["capability", "instructions", "note_ids", "fact_targets"],
                    },
                },
                "explanation": {"type": "string"},
                "resolved_properties": resolved_properties_schema,
                "resolved_destination": resolved_destination_schema,
                "replacement_fact": {"type": ["string", "null"]},
            },
            "required": [
                "status",
                "actions",
                "explanation",
                "resolved_properties",
                "resolved_destination",
                "replacement_fact",
            ],
        }
        prompt = _ORFEO_PROMPT.with_name("circe-after-atlas.txt")
        if not function_tools or function_dispatch is None:
            return self._structured_stage(
                "circe_after_atlas",
                prompt,
                input_value,
                "circe_after_atlas",
                output_schema,
                reasoning_effort="low",
            )
        payload = {
            "model": "gpt-5.6-luna",
            "reasoning": {"effort": "low"},
            "store": False,
            "max_output_tokens": 1800,
            "instructions": prompt.read_text(encoding="utf-8"),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "circe_after_atlas",
                    "strict": True,
                    "schema": output_schema,
                }
            },
            "tools": list(function_tools),
            "parallel_tool_calls": False,
        }
        history: list[Mapping[str, Any]] = [
            {
                "role": "user",
                "content": json.dumps(input_value, ensure_ascii=False, separators=(",", ":")),
            }
        ]
        results: list[dict[str, Any]] = []
        while True:
            payload["tools"] = list(function_tools)
            response, calls = self._responses_tool_round("circe_after_atlas", payload, history)
            if not calls:
                decision = _parse_response(response)
                decision["function_tool_results"] = results
                return decision
            for call in calls:
                arguments = json.loads(call.arguments)
                output = function_dispatch(call.name, arguments)
                results.append(
                    {
                        "name": call.name,
                        "arguments": arguments,
                        "output": output,
                        "call_id": call.call_id,
                    }
                )
                history.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": json.dumps(output, ensure_ascii=False),
                    }
                )

    def polaris(
        self,
        unit: Mapping[str, Any],
        hermes: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        temporal_interpretation: Mapping[str, Any] | None,
    ) -> Mapping[str, Any]:
        destinations = [str(row.get("ref")) for row in bindings if isinstance(row.get("ref"), str)]
        if any(
            row.get("managed_by") == "calendar"
            for row in self.schema.get("types", ())
            if isinstance(row, Mapping)
        ):
            destinations.append("calendar")
        authenticated_self = self.authenticated_self_binding()
        if authenticated_self is not None:
            destinations.append("self")
        input_value = {
            "unit": unit,
            "hermes": hermes,
            "bindings": _semantic_bindings(bindings),
            "temporal_interpretation": temporal_interpretation,
            "calendar_capabilities": _calendar_capabilities(self.schema),
        }
        if authenticated_self is not None:
            input_value["authenticated_self"] = {
                "ref": "self",
                "identity_type": "person",
                "name": authenticated_self["name"],
                "available": True,
            }
        return self._structured_stage(
            "polaris",
            _POLARIS_PROMPT,
            input_value,
            "polaris_destination",
            {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "destination": {"type": ["string", "null"], "enum": destinations + [None]},
                    "additional_destinations": {
                        "type": "array",
                        "items": {"type": "string", "enum": destinations},
                    },
                    "calendar_date": {"type": ["string", "null"]},
                    "primary_assertion": {"type": ["string", "null"]},
                    "additional_fact_scopes": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "assertion": {"type": "string"},
                                "destination": {
                                    "type": ["string", "null"],
                                    "enum": destinations + [None],
                                },
                                "additional_destinations": {
                                    "type": "array",
                                    "items": {"type": "string", "enum": destinations},
                                },
                                "calendar_date": {"type": ["string", "null"]},
                                "only_if_new": {"type": "boolean"},
                            },
                            "required": [
                                "assertion",
                                "destination",
                                "additional_destinations",
                                "calendar_date",
                                "only_if_new",
                            ],
                        },
                    },
                    "explanation": {"type": "string"},
                },
                "required": [
                    "destination",
                    "additional_destinations",
                    "calendar_date",
                    "primary_assertion",
                    "additional_fact_scopes",
                    "explanation",
                ],
            },
            reasoning_effort="medium",
            max_output_tokens=4096,
        )

    def authenticated_self_binding(self) -> Mapping[str, str] | None:
        """Return the active authenticated SELF target after revalidating its canonical note."""
        actor = getattr(self, "actor", None)
        self_bindings = getattr(self, "self_binding_repository", None)
        if actor is None or self_bindings is None:
            return None
        try:
            stable_id = self_bindings.resolve(actor.stable_user_id).person_note_id
            note = _read_bound_note(self.repository, self.schema, stable_id)
        except (SelfBindingError, OSError, ValueError, TypeError, KeyError):
            return None
        name = note.metadata.get("name")
        if (
            note.metadata.get("id") != stable_id
            or note.metadata.get("type") != "person"
            or not isinstance(name, str)
            or not name.strip()
        ):
            return None
        return {"stable_id": stable_id, "type": "person", "name": name}

    def atlas_prepared(
        self,
        luna: Mapping[str, Any],
        message: str,
        atenea: Mapping[str, Any] | None,
        search_criteria: Sequence[Mapping[str, Any]],
        original_message: str | None = None,
        temporal_interpretation: Mapping[str, Any] | None = None,
    ) -> Sequence[Mapping[str, Any]]:
        return self.atlas(
            luna, message, atenea, search_criteria, original_message, temporal_interpretation
        )

    def atlas_recovery(self, question: str, preparation: Mapping[str, Any]) -> Mapping[str, Any]:
        """Run the validated combined recovery against the existing space index."""
        if self.context_index is None:
            raise ValueError("Atlas recovery requires the context index.")
        self.last_atlas_evidence = []
        confirmed = preparation.get("confirmed_reference_ids")
        references = (preparation.get("luna") or {}).get("references", ())
        if (
            preparation.get("operation") == "WRITE"
            and preparation.get("allow_confirmed_only") is True
            and isinstance(confirmed, Mapping)
            and references
            and len(confirmed) == len(references)
            and all(confirmed.get(f"r{index}") for index in range(len(references)))
        ):
            rows = []
            try:
                for index, _reference in enumerate(references):
                    note_id = confirmed[f"r{index}"]
                    _read_bound_note(self.repository, self.schema, note_id)
                    rows.append(
                        {
                            "ref": f"r{index}",
                            "status": "resolved",
                            "member_ids": [note_id],
                            "member_result_id": None,
                            "candidate_ids": [],
                            "resolution_source": "shared_identity_reuse",
                            "explanation": "Confirmed request-local identity; current canonical note verified.",
                        }
                    )
            except Exception:
                rows = []
            if rows:
                evidence = {
                    "tool_name": "confirmed_reference_reuse",
                    "output": {"reference_results": rows},
                }
                self.last_atlas_evidence = [evidence]
                if self.diagnostic_trace is not None:
                    self.diagnostic_trace.setdefault("atlas_retrieval_tools", []).append(
                        safe_diagnostic_value(evidence)
                    )
                    self._persist_diagnostic_trace()
                return {
                    "status": "resolved",
                    "member_ids": [],
                    "member_result_id": None,
                    "candidate_ids": [],
                    "reference_results": rows,
                    "answer": "",
                    "explanation": "All WRITE references are confirmed and currently valid.",
                }
        return self.atlas_sql(
            self.context_index,
            question,
            preparation=preparation,
            combined_retrieval=True,
            split_output=True,
            select_facts=preparation.get("select_facts") is True,
        )

    def atlas_write_bindings(
        self,
        hermes: Mapping[str, Any],
        result: Mapping[str, Any],
    ) -> Sequence[Mapping[str, Any]]:
        """Translate recovery results to the existing WRITE identity contract."""
        by_ref = {row["ref"]: row for row in result["reference_results"]}
        bindings = []
        for index, reference in enumerate(hermes.get("references", ())):
            ref = f"r{index}"
            found = by_ref.get(ref, {})
            status = found.get("status", "incomplete")
            ids = found.get("member_ids", ())
            row = {
                "ref": ref,
                "mention": reference["mention"],
                "description": reference["description"],
                "state": "clarify",
                "candidate_ids": found.get("candidate_ids", []),
                "evidence": found.get("explanation"),
                "resolution_source": found.get("resolution_source", "atlas_recovery"),
            }
            is_set = reference.get("cardinality") == "set"
            is_self = bool(reference.get("self_claim"))
            if status == "resolved" and not is_set and len(ids) == 1:
                if is_self:
                    try:
                        authenticated = self.self_binding_repository.resolve(
                            self.actor.stable_user_id
                        ).person_note_id
                    except (SelfBindingError, AttributeError):
                        authenticated = None
                    if ids[0] != authenticated:
                        bindings.append(row)
                        continue
                note = _read_bound_note(self.repository, self.schema, ids[0])
                row.update(
                    state="self" if is_self else "existing",
                    stable_id=ids[0],
                    name=note.metadata["name"],
                    type=note.metadata["type"],
                )
            elif is_set and status in {"resolved", "empty"}:
                members = []
                for note_id in dict.fromkeys(ids):
                    note = _read_bound_note(self.repository, self.schema, note_id)
                    members.append(
                        {
                            "stable_id": note_id,
                            "name": note.metadata["name"],
                            "type": note.metadata["type"],
                        }
                    )
                row.update(state="collection", members=members)
            elif status == "entity_ambiguous":
                row["state"] = "ambiguous"
            elif status == "not_found" and not is_set and not is_self:
                row["state"] = "unresolved"
            elif status == "not_required" and not is_self:
                row["state"] = "plain"
            bindings.append(row)
        return tuple(bindings)

    def atlas_read_selected(self, question: str, result: Mapping[str, Any]) -> ContextPackage:
        """Materialize selected READ members, never repeat candidate discovery."""
        return get_context(
            self.repository,
            self.schema,
            None,
            self.embedder,
            query=question,
            limit=self.context_limit,
            resolved_note_ids=result["member_ids"],
        )

    def atlas_read(
        self,
        bindings: Sequence[Mapping[str, Any]],
        question: str,
    ) -> ContextPackage:
        """Load Atlas-selected notes and their evidence without re-running global retrieval."""
        ids = []
        for binding in bindings:
            if binding.get("state") in {"existing", "self"}:
                ids.append(binding["stable_id"])
            elif binding.get("state") in {"ambiguous", "unresolved"}:
                # Keep offered alternatives as evidence, not resolved identities.
                ids.extend(binding.get("candidate_ids", ()))
        if not ids:
            # General knowledge lookup without an identified anchor: use the same
            # local Atlas index, not the legacy second context search.
            ids = [
                row.id
                for row in find_semantic_entity_candidates(
                    self.semantic_index,
                    self.embedder,
                    question,
                    limit=self.context_limit,
                )
            ]
        return get_context(
            self.repository,
            self.schema,
            None,
            self.embedder,
            query=question,
            limit=self.context_limit,
            resolved_note_ids=ids,
        )

    def apolo(
        self,
        question: str,
        knowledge: ContextPackage,
        bindings: Sequence[Mapping[str, Any]],
        search_criteria: Sequence[Mapping[str, Any]],
        temporal_interpretation: Mapping[str, Any] | None,
        cycle_outcome: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        references = []
        for binding in bindings:
            row = {
                key: binding[key]
                for key in ("ref", "mention", "state", "name", "type", "stable_id")
                if key in binding
            }
            if binding.get("state") in {"ambiguous", "unresolved"}:
                row["candidate_ids"] = binding.get("candidate_ids", ())
            references.append(row)
        input_value = {
            "question": question,
            "interface_language": self.interface_language,
            "references": references,
            "search_criteria": search_criteria,
            "temporal_interpretation": temporal_interpretation,
            "notes": [
                {
                    "id": item.id,
                    "name": item.primary_name,
                    "type": item.type,
                    "properties": dict(item.metadata),
                    "tags": item.tags,
                    "content": item.content,
                }
                for item in knowledge.items
            ],
            "related_facts": [
                {
                    "source_id": item.source_id,
                    "source_name": item.source_name,
                    "source_type": item.source_type,
                    "target_id": item.target_id,
                    "direction": item.direction,
                    "content": item.content,
                }
                for item in knowledge.related_items
            ],
            **({"cycle_outcome": dict(cycle_outcome)} if cycle_outcome is not None else {}),
        }
        authenticated_self = self.authenticated_self_binding()
        if authenticated_self is not None:
            input_value["authenticated_self"] = authenticated_self
        return self._structured_stage(
            "apolo",
            _APOLO_PROMPT,
            input_value,
            "apolo_answer",
            {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "answer": {"type": "string"},
                    "note_ids": {"type": "array", "items": {"type": "string"}},
                    "explanation": {"type": "string"},
                },
                "required": ["answer", "note_ids", "explanation"],
            },
        )

    def apolo_review_write(
        self,
        message: str,
        proposed_changes: Sequence[Mapping[str, Any]],
        review_scope: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        """Review a proposed WRITE result without executing or changing it."""
        input_value: dict[str, Any] = {
            "message": message,
            "proposed_changes": proposed_changes,
        }
        if review_scope is not None:
            input_value["review_scope"] = review_scope
        if self.interface_language is not None:
            input_value["interface_language"] = self.interface_language
        authenticated_self = self.authenticated_self_binding()
        if authenticated_self is not None:
            input_value["authenticated_self"] = authenticated_self
        return self._structured_stage(
            "apolo_write_review",
            _APOLO_WRITE_REVIEW_PROMPT,
            input_value,
            "apolo_write_review",
            {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "decision": {"type": "string", "enum": ["accept", "revise"]},
                    "feedback": {"type": ["string", "null"]},
                    "success_message": {"type": ["string", "null"]},
                    "explanation": {"type": "string"},
                },
                "required": ["decision", "feedback", "success_message", "explanation"],
            },
        )

    def nova_facts_prepared(
        self,
        hermes: Mapping[str, Any],
        unit: Mapping[str, Any],
        temporal_interpretation: Mapping[str, Any] | None,
        provisional_destination: Mapping[str, Any] | None = None,
        resolved_bindings: Sequence[Mapping[str, Any]] | None = None,
    ) -> Mapping[str, Any]:
        fact_scopes = tuple((provisional_destination or {}).get("additional_fact_scopes", ()))
        scope_owners = []
        refs = tuple(
            {
                "ref": f"r{index}",
                "mention": row.get("mention"),
                "description": row.get("description"),
                "state": "provisional",
                "name": row.get("mention"),
                "self_claim": row.get("self_claim"),
            }
            for index, row in enumerate(hermes.get("references", ()))
            if isinstance(row, Mapping)
        )
        collection_refs: dict[str, tuple[str, ...]] = {}
        distributed_owners: tuple[Mapping[str, Any], ...] = ()
        authenticated = None
        self_ref = None
        bindings_for_expansion = tuple(resolved_bindings or ())
        if resolved_bindings is not None:
            authenticated = self.authenticated_self_binding()
            if authenticated is not None:
                self_ref = authenticated_self_reference(
                    hermes, bindings_for_expansion, authenticated
                )
                self_is_bound = any(
                    row.get("stable_id") == authenticated.get("stable_id")
                    and row.get("state") in {"existing", "self"}
                    for row in bindings_for_expansion
                )
                self_is_member = any(
                    member.get("stable_id") == authenticated.get("stable_id")
                    for row in bindings_for_expansion
                    if row.get("state") == "collection"
                    for member in row.get("members", ())
                )
                if not self_is_bound and not self_is_member:
                    bindings_for_expansion += (
                        {
                            "ref": self_ref,
                            "state": "self",
                            "stable_id": authenticated["stable_id"],
                            "type": "person",
                            "mention": authenticated["name"],
                            "name": authenticated["name"],
                        },
                    )
        if resolved_bindings is not None:
            expanded, collection_refs = expand_collection_bindings(
                bindings_for_expansion,
                tuple(row["ref"] for row in refs),
            )
            destination_ref = (
                provisional_destination.get("destination")
                if isinstance(provisional_destination, Mapping)
                else None
            )
            if destination_ref == "self" and self_ref is not None:
                destination_ref = self_ref
            member_refs = collection_refs.get(destination_ref, ())
            extra_refs = (
                provisional_destination.get("additional_destinations", ())
                if isinstance(provisional_destination, Mapping)
                else ()
            )
            if member_refs or extra_refs:
                by_ref = {row.get("ref"): row for row in expanded}
                canonical_owner_refs: dict[str, str] = {}
                for row in expanded:
                    stable_id, ref = row.get("stable_id"), row.get("ref")
                    if isinstance(stable_id, str) and isinstance(ref, str):
                        canonical_owner_refs.setdefault(stable_id, ref)
                if authenticated is not None and isinstance(authenticated.get("stable_id"), str):
                    if self_ref is not None:
                        canonical_owner_refs[authenticated["stable_id"]] = self_ref

                def canonical_owner_ref(ref: str) -> str:
                    binding = by_ref.get(ref)
                    stable_id = binding.get("stable_id") if isinstance(binding, Mapping) else None
                    return canonical_owner_refs.get(stable_id, ref)

                resolved_extras = tuple(
                    self_ref if ref == "self" and self_ref is not None else ref
                    for ref in extra_refs
                )
                selected_owner_refs = (
                    tuple(member_refs)
                    if member_refs
                    else ((destination_ref,) if isinstance(destination_ref, str) else ())
                )
                owner_refs = tuple(
                    dict.fromkeys(
                        canonical_owner_ref(ref) for ref in (*selected_owner_refs, *resolved_extras)
                    )
                )
                distributed_owners = tuple(
                    {
                        "ref": ref,
                        "name": by_ref[ref]["name"],
                        "type": by_ref[ref]["type"],
                    }
                    for ref in owner_refs
                    if ref in by_ref and by_ref[ref].get("state") in {"existing", "new", "self"}
                )
                refs = refs + tuple(
                    {
                        "ref": row["ref"],
                        "mention": row["name"],
                        "description": None,
                        "state": "confirmed",
                        "name": row["name"],
                        "type": row["type"],
                    }
                    for row in distributed_owners
                    if row["ref"] not in {item["ref"] for item in refs}
                )
        if fact_scopes and resolved_bindings is not None:
            by_ref = {row.get("ref"): row for row in expanded}
            for index, scope in enumerate(fact_scopes):
                destination_ref = scope.get("destination")
                owners = (
                    *collection_refs.get(destination_ref, (destination_ref,)),
                    *scope.get("additional_destinations", ()),
                )
                if destination_ref in collection_refs or scope.get("additional_destinations"):
                    scope_owners.append(
                        {
                            "scope_index": index,
                            "owners": [
                                self_ref if ref == "self" and self_ref is not None else ref
                                for ref in owners
                            ],
                        }
                    )
            known_refs = {item["ref"] for item in refs}
            refs += tuple(
                {
                    "ref": ref,
                    "mention": row["name"],
                    "description": None,
                    "state": row["state"],
                    "name": row["name"],
                    "type": row["type"],
                }
                for ref, row in by_ref.items()
                if ref not in known_refs and row.get("state") in {"existing", "new", "self"}
            )
        authenticated_self = (
            {
                "ref": self_ref,
                "name": authenticated["name"],
                "state": "self",
                "type": "person",
            }
            if authenticated is not None and self_ref is not None
            else None
        )
        output_schema = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "fact": {
                    "type": ["object", "null"],
                    "additionalProperties": False,
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                },
                "owner_facts": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "destination": {
                                "type": "string",
                                **(
                                    {"enum": [row["ref"] for row in distributed_owners]}
                                    if distributed_owners
                                    else {}
                                ),
                            },
                            "text": {"type": "string"},
                        },
                        "required": ["destination", "text"],
                    },
                },
                "clarification": {"type": ["string", "null"]},
                "explanation": {"type": "string"},
                **(
                    {
                        "self_role": {
                            "type": "string",
                            "enum": ["participant", "identifying_anchor", "none"],
                        }
                    }
                    if authenticated_self is not None
                    else {}
                ),
            },
            "required": [
                "fact",
                "owner_facts",
                "clarification",
                "explanation",
                *(["self_role"] if authenticated_self is not None else []),
            ],
        }
        if fact_scopes:
            output_schema["properties"]["scoped_facts"] = {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "scope_index": {"type": "integer"},
                        "destination": {"type": ["string", "null"]},
                        "text": {"type": "string"},
                        "self_role": {
                            "type": "string",
                            "enum": ["participant", "identifying_anchor", "none"],
                        },
                    },
                    "required": ["scope_index", "destination", "text", "self_role"],
                },
            }
            output_schema["required"].append("scoped_facts")
        temporal = (
            {}
            if temporal_interpretation is None
            else {"temporal_interpretation": temporal_interpretation}
        )
        payload = {
            "model": "gpt-5.6-luna",
            "reasoning": {"effort": "low"},
            "store": False,
            "max_output_tokens": 4096 if fact_scopes else 1400,
            "instructions": _NOVA_FACT_PROMPT.read_text(encoding="utf-8"),
            "input": json.dumps(
                {
                    "fact": unit.get("fact"),
                    "instructions": unit.get("instructions", ()),
                    "interpretation": hermes,
                    "provisional_references": refs,
                    "provisional_destination": provisional_destination,
                    **({"fact_owners": distributed_owners} if distributed_owners else {}),
                    **temporal,
                },
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "nova_fact_prepared",
                    "strict": True,
                    "schema": output_schema,
                }
            },
        }
        if resolved_bindings is not None:
            value = json.loads(payload["input"])
            value.pop("provisional_references")
            value["interpretation"] = {"proposition": hermes.get("proposition")}
            reference_by_ref = {
                f"r{index}": row for index, row in enumerate(hermes.get("references", ()))
            }
            value["resolved_references"] = [
                {
                    **{
                        key: binding[key]
                        for key in ("ref", "mention", "description", "state", "name")
                        if key in binding
                    },
                    "self_claim": reference_by_ref.get(binding.get("ref"), {}).get("self_claim"),
                }
                for binding in resolved_bindings
            ]
            value["resolved_references"].extend(
                {
                    "ref": row["ref"],
                    "mention": row["name"],
                    "description": None,
                    "state": "existing",
                    "name": row["name"],
                    "type": row["type"],
                }
                for row in distributed_owners
                if row["ref"] not in {item["ref"] for item in value["resolved_references"]}
            )
            if fact_scopes:
                value["scope_owners"] = scope_owners
                known_refs = {item["ref"] for item in value["resolved_references"]}
                value["resolved_references"].extend(
                    row for row in refs if row["ref"] not in known_refs
                )
            if authenticated_self is not None and authenticated_self["ref"] not in {
                item["ref"] for item in value["resolved_references"]
            }:
                value["resolved_references"].append(
                    {
                        **authenticated_self,
                        "mention": authenticated_self["name"],
                        "description": None,
                    }
                )
            if authenticated_self is not None:
                value["authenticated_self"] = authenticated_self
            payload["input"] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
            payload["instructions"] = _NOVA_FACT_PROMPT.with_name("nova-facts-bound.txt").read_text(
                encoding="utf-8"
            )
            if authenticated_self is not None:
                instructions = payload["instructions"]
                old_self_instruction = "A supplied self_claim identifies the authenticated speaker. Link SELF whenever they participate, including when first-person inflection or possession conveys that participation. Preserve original wording, number, and possession; when no separate pronoun or possessive can be linked, use a natural visible first-person label of matching number. Do not add a parenthetical, link an action verb, or make related people part of SELF."
                new_self_instruction = "The separate authenticated_self context is an authenticated identity available even when Hermes omitted it. Do not treat availability or a first-person request as evidence of participation. In self_role report participant when the factual assertion itself concerns the speaker as an actor, experiencer, possessor, or party to an asserted relation; identifying_anchor when the speaker is used only to identify another entity, even though the speaker does not participate in the newly asserted relation; none only when the speaker neither participates nor serves as an identifying anchor. A factual scope about a related identity does not by itself assert the identifying relationship again; only a separate applicable identifying relationship scope asserts that relationship. Keep the factual text natural and faithful. For SELF that participates, a natural explicit pronoun or possessive may be linked with authenticated_self.ref, if not already represented by a supplied SELF reference. Never add a word or change a verb merely to display SELF; if participation is only implicit, retain the original wording and report participant in self_role. Do not link SELF just because it is available or is the owner. Do not link an identifying_anchor as a participant. Keep all other reference rules unchanged."
                payload["instructions"] = instructions.replace(
                    old_self_instruction, new_self_instruction, 1
                )
            payload["reasoning"]["effort"] = "medium"
        response = self._call("nova_facts", payload)
        self.last_usage = _usage(response)
        return _parse_response(response)

    def vesta_prepared(
        self,
        hermes: Mapping[str, Any],
        unit: Mapping[str, Any],
        atenea: Mapping[str, Any] | None,
        message: str,
        temporal_interpretation: Mapping[str, Any] | None,
        operation: str | None = None,
        resolved_bindings: Sequence[Mapping[str, Any]] | None = None,
    ) -> Mapping[str, Any]:
        references = hermes.get("references", ())
        provisional = [
            {
                "ref": f"r{index}",
                "mention": row.get("mention"),
                "description": row.get("description"),
                "candidate_types": _atenea_types(atenea, index),
                "self_claim": row.get("self_claim"),
            }
            for index, row in enumerate(references)
            if isinstance(row, Mapping)
        ]
        write_only = resolved_bindings is not None
        authenticated_self = None
        self_ref = None
        if write_only and operation == "WRITE":
            authenticated_self = self.authenticated_self_binding()
            if authenticated_self is not None:
                self_ref = authenticated_self_reference(
                    hermes, resolved_bindings or (), authenticated_self
                )
        if write_only:
            for ref, binding in zip(provisional, resolved_bindings, strict=False):
                ref.update({key: binding[key] for key in ("state", "name") if key in binding})
        ordinary_definitions = [
            row for row in self.schema.get("types", ()) if not row.get("managed_by")
        ]
        if authenticated_self is not None and not any(
            row.get("id") == "person" for row in ordinary_definitions
        ):
            person_definition = next(
                (
                    row
                    for row in self.schema.get("types", ())
                    if row.get("id") == "person" and not row.get("managed_by")
                ),
                None,
            )
            if person_definition is not None:
                ordinary_definitions.append(person_definition)
        allowed_types = {type_id for row in provisional for type_id in row["candidate_types"]}
        if authenticated_self is not None:
            allowed_types.add("person")
        definitions = [
            row
            for row in ordinary_definitions
            if row["id"] in allowed_types
            or (
                not write_only
                and (not provisional or any(not ref["candidate_types"] for ref in provisional))
            )
        ]
        property_targets = list(provisional)
        if authenticated_self is not None and self_ref not in {row["ref"] for row in provisional}:
            property_targets.append({"ref": self_ref, "candidate_types": ["person"]})
        fields_by_ref = {
            row["ref"]: sorted(
                {
                    str(prop.get("id"))
                    for type_row in definitions
                    if type_row.get("id") in row["candidate_types"]
                    or (not write_only and not row["candidate_types"])
                    for prop in type_row.get("properties", ())
                    if isinstance(prop, Mapping) and isinstance(prop.get("id"), str)
                }
            )
            for row in property_targets
        }
        metadata_fields = [
            row for row in self.schema.get("metadata_fields", ()) if row.get("filterable") is True
        ]
        metadata_ids = {row["id"] for row in metadata_fields}
        search_fields_by_ref = {
            ref: sorted(set(fields) | metadata_ids) for ref, fields in fields_by_ref.items()
        }
        field_ids = {field for values in fields_by_ref.values() for field in values}
        filter_operators = sorted(
            {
                operator
                for row in definitions
                for prop in row.get("properties", ())
                if isinstance(prop, Mapping) and prop.get("id") in field_ids
                for operator in _safe_filter_operators(prop)
            }
            | {operator for prop in metadata_fields for operator in _safe_filter_operators(prop)}
        )
        criterion_operators = ["identify", *filter_operators]
        criteria_items = [
            {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "target_ref": {"type": "string", "enum": [ref]},
                    "field": {"type": "string", "enum": search_fields_by_ref[ref]},
                    "operator": {"type": "string", "enum": criterion_operators},
                    "value": {"type": ["string", "number", "boolean", "null"]},
                },
                "required": ["target_ref", "field", "operator", "value"],
            }
            for ref in search_fields_by_ref
            if search_fields_by_ref[ref]
        ]
        property_value_schemas: dict[str, dict[str, dict[str, dict[str, Any]]]] = {}
        property_value_types: dict[str, dict[str, set[str]]] = {}
        for reference in property_targets:
            ref = reference["ref"]
            eligible_types = set(reference["candidate_types"])
            properties_by_field: dict[str, dict[str, dict[str, Any]]] = {}
            for type_row in definitions:
                if type_row.get("id") not in eligible_types and (
                    write_only or reference["candidate_types"]
                ):
                    continue
                for prop in type_row.get("properties", ()):
                    if not isinstance(prop, Mapping) or not isinstance(prop.get("id"), str):
                        continue
                    target_types = prop.get("constraints", {}).get("target_types")
                    reference_ids = [
                        str(candidate["ref"])
                        for candidate in property_targets
                        if not target_types
                        or bool(set(target_types) & set(candidate.get("candidate_types", ())))
                    ]
                    if prop.get("value_type") in {"note", "array[note]"} and not reference_ids:
                        property_value_types.setdefault(ref, {}).setdefault(prop["id"], set()).add(
                            str(prop.get("value_type"))
                        )
                        continue
                    value_schema = _vesta_property_value_schema(prop, reference_ids)
                    key = json.dumps(value_schema, sort_keys=True, separators=(",", ":"))
                    properties_by_field.setdefault(prop["id"], {})[key] = value_schema
                    property_value_types.setdefault(ref, {}).setdefault(prop["id"], set()).add(
                        str(prop.get("value_type"))
                    )
            property_value_schemas[ref] = properties_by_field
        property_items = []
        for ref, fields in fields_by_ref.items():
            for field in fields:
                schemas = property_value_schemas.get(ref, {}).get(field, {})
                value_alternatives = [schemas[key] for key in sorted(schemas)]
                value_alternatives.append({"type": "null"})
                reference_field = bool(
                    property_value_types.get(ref, {}).get(field, set()) & {"note", "array[note]"}
                )
                base_operations = (
                    ["set", "remove"] if schemas or not reference_field else ["remove"]
                )
                property_items.append(
                    {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "target_ref": {"type": "string", "enum": [ref]},
                            "field": {"type": "string", "enum": [field]},
                            "op": {"type": "string", "enum": base_operations},
                            "value": {"anyOf": value_alternatives},
                        },
                        "required": ["target_ref", "field", "op", "value"],
                    }
                )
                if "array[note]" in property_value_types.get(ref, {}).get(field, set()) and schemas:
                    member_value_schema = next(
                        (schema for schema in value_alternatives if schema.get("type") == "array"),
                        None,
                    )
                    if member_value_schema is not None:
                        property_items.append(
                            {
                                "type": "object",
                                "additionalProperties": False,
                                "properties": {
                                    "target_ref": {"type": "string", "enum": [ref]},
                                    "field": {"type": "string", "enum": [field]},
                                    "op": {
                                        "type": "string",
                                        "enum": ["add_member", "remove_member"],
                                    },
                                    "value": member_value_schema["items"],
                                },
                                "required": ["target_ref", "field", "op", "value"],
                            }
                        )
        output_schema = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "search_criteria": {
                    "type": "array",
                    "items": {"anyOf": criteria_items}
                    if criteria_items
                    else {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "target_ref": {"type": "string"},
                            "field": {"type": "string"},
                            "operator": {"type": "string"},
                            "value": {"type": ["string", "number", "boolean", "null"]},
                        },
                        "required": ["target_ref", "field", "operator", "value"],
                    },
                },
                "properties": {
                    "type": "array",
                    "items": {"anyOf": property_items}
                    if property_items
                    else {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "target_ref": {"type": "string"},
                            "field": {"type": "string"},
                            "op": {"type": "string", "enum": ["set", "remove"]},
                            "value": {"type": ["string", "number", "boolean", "null"]},
                        },
                        "required": ["target_ref", "field", "op", "value"],
                    },
                },
                "explanation": {"type": "string"},
            },
            "required": ["search_criteria", "properties", "explanation"],
        }
        input_value = {
            "operation": operation,
            "fact": unit.get("fact"),
            "instructions": unit.get("instructions", ()),
            "references": provisional,
            "note_schema": definitions,
            "metadata_fields": metadata_fields,
            "temporal_interpretation": temporal_interpretation,
        }
        if operation == "READ":
            input_value["question"] = message
        elif unit.get("fact") is None or operation is None:
            input_value["request"] = message
        prompt = _VESTA_PRE_ATLAS_PROMPT
        if write_only:
            output_schema["properties"].pop("search_criteria")
            output_schema["required"].remove("search_criteria")
            if not property_items:
                output_schema["properties"]["properties"]["maxItems"] = 0
            input_value.pop("metadata_fields")
            input_value["current_properties"] = [
                {key: row[key] for key in ("ref", "field", "value")}
                for row in _current_properties(resolved_bindings, self.schema, self.repository)
            ]
            if authenticated_self is not None:
                input_value["authenticated_self"] = {
                    "ref": self_ref,
                    "state": "self",
                    "name": authenticated_self["name"],
                    "candidate_types": ["person"],
                    "current_properties": [
                        {key: row[key] for key in ("field", "value")}
                        for row in _current_properties(
                            (
                                {
                                    "ref": self_ref,
                                    "state": "self",
                                    "stable_id": authenticated_self["stable_id"],
                                    "type": "person",
                                    "name": authenticated_self["name"],
                                },
                            ),
                            self.schema,
                            self.repository,
                        )
                    ],
                }
            prompt = _ROOT / "odyssey_runtime/prompts/vesta-write.txt"
        instructions = prompt.read_text(encoding="utf-8")
        if authenticated_self is not None:
            instructions += "\n\nThe separate authenticated_self context is a confirmed existing person and an available property target with the supplied local ref, type and NoteSchema fields, even if Hermes omitted it. Propose a change to that target only if the original assertion or explicit instruction attributes that property to the authenticated speaker. Availability, a possessive used only to identify another person, or ownership of the fact is not evidence that a property concerns SELF. Preserve existing rules for current versus historical values and all other reference targets."
        payload = {
            "model": "gpt-5.6-luna",
            "reasoning": {"effort": "medium" if write_only else "low"},
            "store": False,
            "max_output_tokens": 4096 if write_only else 1400,
            "instructions": instructions,
            "input": json.dumps(input_value, ensure_ascii=False, separators=(",", ":")),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "vesta_prepared",
                    "strict": True,
                    "schema": output_schema,
                }
            },
        }
        response = self._call("vesta_properties", payload)
        self.last_usage = _usage(response)
        return _parse_response(response)

    def _structured_stage(
        self,
        name: str,
        prompt: Path,
        input_value: Mapping[str, Any],
        schema_name: str,
        output_schema: Mapping[str, Any],
        *,
        reasoning_effort: str = "low",
        max_output_tokens: int = 1200,
    ) -> dict[str, Any]:
        payload = {
            "model": "gpt-5.6-luna",
            "reasoning": {"effort": reasoning_effort},
            "store": False,
            "max_output_tokens": max_output_tokens,
            "instructions": prompt.read_text(encoding="utf-8"),
            "input": json.dumps(input_value, ensure_ascii=False, separators=(",", ":")),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": schema_name,
                    "strict": True,
                    "schema": dict(output_schema),
                }
            },
        }
        response = self._call(name, payload)
        self.last_usage = _usage(response)
        return _parse_response(response)

    def _responses_tool_round(
        self,
        name: str,
        payload: Mapping[str, Any],
        history: list[Mapping[str, Any]],
    ) -> tuple[Any, list[Any]]:
        """Use the shared Responses adapter for one function-call turn."""
        response = self._call(name, {**payload, "input": history})
        self.last_usage = _usage(response)
        calls = [item for item in response.output if item.type == "function_call"]
        if calls:
            history.extend(
                item.model_dump(mode="json", exclude_none=True) for item in response.output
            )
        return response, calls

    def atenea(self, luna: Mapping[str, Any], message: str) -> Mapping[str, Any]:
        """Return advisory type evidence; Atlas remains responsible for identity selection."""
        from experiments.semantic_reference_lab import safe_type_restriction

        payload = safe_type_restriction.build_payload(message, luna, _schema_for_model(self.schema))
        response = self._call("atenea", payload)
        value = _parse_response(response)
        self.last_usage = _usage(response)
        return value

    def atlas_sql(
        self,
        context_index: ContextIndex,
        question: str,
        *,
        preparation: Mapping[str, Any] | None = None,
        combined_retrieval: bool = False,
        split_output: bool = False,
        select_facts: bool = False,
    ) -> Mapping[str, Any]:
        """Read-only Atlas recovery loop; integrated READ/WRITE use distinct outputs."""
        self.last_atlas_evidence = []
        direct_scope = (preparation or {}).get("direct_atomic_note_ids")
        confirmed_scope = (preparation or {}).get("confirmed_note_ids")
        if select_facts and isinstance(direct_scope, (list, tuple)) and direct_scope:
            requested_ids = tuple(dict.fromkeys(direct_scope))
            confirmed_ids = (
                set(confirmed_scope) if isinstance(confirmed_scope, (list, tuple, set)) else set()
            )
            if all(
                isinstance(note_id, str) and note_id and note_id in confirmed_ids
                for note_id in requested_ids
            ):
                try:
                    fact_evidence = _atomic_fact_projection(
                        self.repository, self.schema, context_index, requested_ids
                    )
                    output = {"notes": fact_evidence}
                    evidence = {
                        "tool_name": "read_atomic_facts",
                        "arguments": {"note_ids": list(requested_ids)},
                        "output": output,
                    }
                    self.last_atlas_evidence = [evidence]
                    if self.diagnostic_trace is not None:
                        self.diagnostic_trace.setdefault("atlas_retrieval_tools", []).append(
                            safe_diagnostic_value(evidence)
                        )
                        self._persist_diagnostic_trace()
                    return {
                        "status": "resolved",
                        "fact_evidence": fact_evidence,
                        "atomic_scope_confirmed": True,
                    }
                except (NotesQueryError, ValueError, KeyError, TypeError, sqlite3.Error) as error:
                    return {
                        "status": "incomplete",
                        "fact_evidence": [],
                        "error": str(error),
                        "atomic_scope_confirmed": True,
                    }
        atlas_sql_evidence: list[Mapping[str, Any]] = []
        atlas_retrieval_evidence: list[Mapping[str, Any]] = []
        prompt = "atlas-recovery.txt" if combined_retrieval else "atlas-sql.txt"
        instructions = (_ROOT / "odyssey_runtime/prompts" / prompt).read_text(encoding="utf-8")
        operation = (preparation or {}).get("operation")
        split = split_output and combined_retrieval and operation in {"READ", "WRITE"}
        if split:
            directory = _ROOT / "odyssey_runtime/prompts"
            instructions = (
                (directory / "atlas-recovery-common.txt").read_text(encoding="utf-8")
                + "\n"
                + (
                    directory / ("atlas-read.txt" if operation == "READ" else "atlas-write.txt")
                ).read_text(encoding="utf-8")
            )
        facts_opt_in = select_facts and split and operation == "READ"
        if facts_opt_in:
            instructions += "\n" + (_ROOT / "odyssey_runtime/prompts/atlas-facts.txt").read_text(
                encoding="utf-8"
            )
        authenticated_self_id = None
        actor = getattr(self, "actor", None)
        self_bindings = getattr(self, "self_binding_repository", None)
        if actor is not None and self_bindings is not None:
            try:
                authenticated_self_id = self_bindings.resolve(actor.stable_user_id).person_note_id
            except SelfBindingError:
                pass
        confirmed_reference_ids = (preparation or {}).get("confirmed_reference_ids")
        confirmed_reference_anchors: dict[str, dict[str, str]] = {}
        if split and isinstance(confirmed_reference_ids, Mapping):
            for ref, note_id in confirmed_reference_ids.items():
                if not isinstance(ref, str) or not isinstance(note_id, str):
                    continue
                try:
                    note = _read_bound_note(self.repository, self.schema, note_id)
                except Exception:
                    continue
                confirmed_reference_anchors[ref] = {
                    "id": note_id,
                    "name": str(note.metadata["name"]),
                    "type": str(note.metadata["type"]),
                }
            # Never prefetch or transmit a stale ID as a confirmed identity.
            preparation = dict(preparation or {})
            preparation.pop("confirmed_reference_ids", None)
            if confirmed_reference_anchors:
                preparation["confirmed_reference_ids"] = {
                    ref: anchor["id"] for ref, anchor in confirmed_reference_anchors.items()
                }
                preparation["confirmed_reference_anchors"] = confirmed_reference_anchors
                if operation == "WRITE":
                    instructions += (
                        "\n\nConfirmed WRITE reference anchors: use these verified canonical identities for the listed local refs; "
                        "do not resolve those refs again. Resolve all other refs normally. These anchors are scoped to this WRITE only."
                    )
                else:
                    instructions += (
                        "\n\nConfirmed READ reference anchors: use these verified canonical identities for the listed local refs; "
                        "do not resolve those refs again. Retrieve the knowledge needed to answer the question, "
                        "and return the requested result members, not the anchors merely because they are confirmed."
                    )
        if split and operation == "READ":
            visualization_question = (preparation or {}).get("visualization_question")
            if isinstance(visualization_question, str) and visualization_question.strip():
                instructions += (
                    "\n\n"
                    + "When this READ includes visualization_question, use it only to prepare evidence for that requested presentation while preserving the READ's semantic scope and confirmed membership. Use the supplied SQLite schema and NoteSchema to retrieve, with execute_sql, the rows and actual result columns needed to present that analysis; for per-note rows, return one row per confirmed member, alias its canonical note ID as note_id and readable name as label, and include each requested measure as its own column. When properties are stored as field/value rows, pivot only the needed fields into columns using joins, subqueries, or conditional aggregation. Keep aggregate output only when the requested analysis is aggregate. For a relationship graph, materialize one SQL result table with a row_kind column (node or edge), node_id, node_label, node_type, source_id, source_label, source_type, target_id, target_label, target_type, edge_label and occurrence_count. Use node rows for confirmed notes (including requested isolated notes), and edge rows only for explicit stored note_links joined to their source and target notes; use SQL NULL for roles that do not apply to a row, not invented links or labels. A UNION ALL can combine the two real row shapes in a single result even when the edge set is empty. Keep the requested scope and return the actual note membership as usual. Prefer already materialized SQL evidence when it is sufficient; do not repeat an adequate query. Do not invent values, columns, members, or identities."
                )
            prior_results = (preparation or {}).get("prior_results")
            if isinstance(prior_results, Mapping):
                preparation = dict(preparation or {})
                # WRITE dependencies need only confirmed effect anchors. Preserve the semantic
                # result of earlier READs or other actions; remove only operational metadata there.
                compact_results = {}
                for unit_id, result in prior_results.items():
                    if not isinstance(result, Mapping):
                        continue
                    if any(action.get("kind") != "write" for action in result.get("actions", ())):
                        compact_results[unit_id] = {
                            field: value
                            for field, value in result.items()
                            if field not in {"operational", "history", "_shared_identity_ids"}
                        }
                    else:
                        compact_results[unit_id] = {
                            field: result[field]
                            for field in (
                                "status",
                                "product_outcome",
                                "product_reason",
                                "affected_stable_note_ids",
                                "message",
                            )
                            if field in result
                        }
                preparation["prior_results"] = compact_results
            if (preparation or {}).get("original_user_message"):
                instructions += (
                    "\n\n"
                    + "When original_user_message is provided, use it only as semantic context for the current question, including antecedents, comparisons and exclusions established by preceding units. Do not execute or answer the other units again. The authenticated speaker is relevant only when the current question actually depends on that identity; do not infer such dependence from request wording alone. Confirm the answer with retrieved evidence."
                )
        prefetched = None
        if split and operation == "WRITE":
            prefetched = _prefetch_exact_write_candidates(
                context_index, preparation or {}, authenticated_self_id
            )
            evidence = {"tool_name": "prefetch_exact_candidates", "output": prefetched}
            atlas_sql_evidence.append(evidence)
            if self.diagnostic_trace is not None:
                self.diagnostic_trace.setdefault("atlas_retrieval_tools", []).append(
                    safe_diagnostic_value(evidence)
                )
                self._persist_diagnostic_trace()
        variable_input = {
            "question": question,
            "preparation": preparation,
            "authenticated_self_id": authenticated_self_id,
            **({"prefetched_exact_candidates": prefetched} if prefetched is not None else {}),
        }
        interface_language = getattr(self, "interface_language", None)
        if split and operation == "READ" and interface_language:
            variable_input["interface_language"] = interface_language
            instructions += (
                "\n\nIn the user-facing answer only, use the supplied interface_language when present. "
                "Keep quoted facts, note content, names, and evidence in their original language; "
                "this preference changes no retrieval, membership, IDs, decisions, or limits."
            )
        # Keep reusable Atlas material in the initial developer prefix. The tool
        # definitions and output schema remain top-level and in their existing
        # stable order; request-specific interpretation and identity evidence stay
        # in the following user message. The default implicit cache breakpoint at
        # the initial developer-message boundary is sufficient; do not set cache
        # options or alter the tool history here.
        history = [
            {
                "role": "developer",
                "content": [
                    {"type": "input_text", "text": instructions},
                    {
                        "type": "input_text",
                        "text": "SQLite database schema (read-only structure):\n"
                        + json.dumps(
                            context_index.sql_schema(),
                            ensure_ascii=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        ),
                    },
                    {
                        "type": "input_text",
                        "text": "NoteSchema (authoritative note types and properties):\n"
                        + json.dumps(
                            _schema_for_model(self.schema),
                            ensure_ascii=False,
                            sort_keys=True,
                            separators=(",", ":"),
                        ),
                    },
                ],
            },
            {
                "role": "user",
                "content": [
                    {
                        "type": "input_text",
                        "text": json.dumps(
                            variable_input, ensure_ascii=False, separators=(",", ":")
                        ),
                    }
                ],
            },
        ]
        payload = {
            "model": "gpt-5.6-luna",
            "reasoning": {"effort": "medium" if split else "low"},
            "store": False,
            "include": ["reasoning.encrypted_content"],
            "max_output_tokens": 4096,
            "tools": [
                {
                    "type": "function",
                    "name": "execute_sql",
                    "description": "Execute a read-only SQLite query against the supplied knowledge schema; return all rows and column names or a SQLite error.",
                    "strict": True,
                    "parameters": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {"sql": {"type": "string"}},
                        "required": ["sql"],
                    },
                },
                {
                    "type": "function",
                    "name": "select_sql_members",
                    "description": "Execute a read-only SQL query selecting an exact confirmed collection. Return only its local result reference and distinct member count. SQL must return a single column named id of canonical note IDs; use execute_sql instead if the rows require interpretation.",
                    "strict": True,
                    "parameters": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {"sql": {"type": "string"}},
                        "required": ["sql"],
                    },
                },
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "atlas_sql_result",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "status": {
                                "type": "string",
                                "enum": [
                                    "resolved",
                                    "empty",
                                    "entity_ambiguous",
                                    "unknown",
                                    "incomplete",
                                ],
                            },
                            "member_ids": {"type": "array", "items": {"type": "string"}},
                            "member_result_id": {"type": ["string", "null"]},
                            "candidate_ids": {"type": "array", "items": {"type": "string"}},
                            "reference_results": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "additionalProperties": False,
                                    "properties": {
                                        "ref": {"type": "string"},
                                        "status": {
                                            "type": "string",
                                            "enum": [
                                                "resolved",
                                                "empty",
                                                "entity_ambiguous",
                                                "unknown",
                                                "incomplete",
                                                "not_required",
                                            ],
                                        },
                                        "member_ids": {
                                            "type": "array",
                                            "items": {"type": "string"},
                                        },
                                        "member_result_id": {"type": ["string", "null"]},
                                        "candidate_ids": {
                                            "type": "array",
                                            "items": {"type": "string"},
                                        },
                                        "explanation": {"type": "string"},
                                    },
                                    "required": [
                                        "ref",
                                        "status",
                                        "member_ids",
                                        "member_result_id",
                                        "candidate_ids",
                                        "explanation",
                                    ],
                                },
                            },
                            "answer": {"type": "string"},
                            "explanation": {"type": "string"},
                        },
                        "required": [
                            "status",
                            "member_ids",
                            "member_result_id",
                            "candidate_ids",
                            "reference_results",
                            "answer",
                            "explanation",
                        ],
                    },
                }
            },
        }
        if combined_retrieval:
            payload["tools"][1]["description"] = (
                "Execute read-only SQL selecting an exact ID collection; retain distinct IDs locally "
                "and return its selection reference and count. SQL must return one column named id. "
                "May scope later semantic retrieval, but a candidate scope is not confirmed final membership."
            )
            payload["tools"].extend(
                [
                    {
                        "type": "function",
                        "name": "search_semantic",
                        "description": "Rank note candidates using local embeddings of notes and incoming evidence. Scores are not proof of membership or exhaustiveness. Restrict ranking with scope_sql (one read-only query returning a single canonical id column) or reuse scope_result_id. Set both null for unrestricted ranking.",
                        "strict": True,
                        "parameters": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "query": {"type": "string"},
                                "limit": {"type": "integer"},
                                "scope_result_id": {"type": ["string", "null"]},
                                "scope_sql": {"type": ["string", "null"]},
                            },
                            "required": ["query", "limit", "scope_result_id", "scope_sql"],
                        },
                    },
                    {
                        "type": "function",
                        "name": "read_notes",
                        "description": "Read current validated Markdown by canonical note IDs, with a ranked selection of source-grounded related facts. The related_limit is an explicit evidence budget, not a complete list of backlinks.",
                        "strict": True,
                        "parameters": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "note_ids": {"type": "array", "items": {"type": "string"}},
                                "query": {"type": "string"},
                                "related_limit": {"type": "integer"},
                            },
                            "required": ["note_ids", "query", "related_limit"],
                        },
                    },
                ]
            )
            payload["tools"].extend(
                [
                    {
                        "type": "function",
                        "name": "read_member_evidence",
                        "description": "Retrieve semantic candidate evidence with compact member numbers. Start with one read-only SQL query returning id and relevant evidence columns, or continue an existing evidence_result_id. Supply exactly one of sql and evidence_result_id. member_limit bounds the number of unreviewed members returned, not the scope; null returns all remaining members. All evidence rows of each returned member stay together.",
                        "strict": True,
                        "parameters": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "sql": {"type": ["string", "null"]},
                                "evidence_result_id": {"type": ["string", "null"]},
                                "member_limit": {"type": ["integer", "null"]},
                            },
                            "required": ["sql", "evidence_result_id", "member_limit"],
                        },
                    },
                    {
                        "type": "function",
                        "name": "retain_semantic_members",
                        "description": "Record your semantic decisions for the specified reviewed member numbers from an evidence result. member_numbers are the confirmed subset of reviewed_member_numbers. Accumulates decisions for the same evidence result, preserves original IDs and returns a selection reference plus remaining unreviewed count. This tool does not classify evidence.",
                        "strict": True,
                        "parameters": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "evidence_result_id": {"type": "string"},
                                "member_numbers": {"type": "array", "items": {"type": "integer"}},
                                "reviewed_member_numbers": {
                                    "type": "array",
                                    "items": {"type": "integer"},
                                },
                            },
                            "required": [
                                "evidence_result_id",
                                "member_numbers",
                                "reviewed_member_numbers",
                            ],
                        },
                    },
                ]
            )
        if facts_opt_in:
            payload["tools"].append(
                {
                    "type": "function",
                    "name": "read_atomic_facts",
                    "description": "Read-only projection of current Odyssey-marked atomic facts from canonical notes. Returns note identity, revision and source hash with each fact locator and text. Legacy unmarked Markdown is not assigned locators.",
                    "strict": True,
                    "parameters": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {"note_ids": {"type": "array", "items": {"type": "string"}}},
                        "required": ["note_ids"],
                    },
                }
            )
        # No upstream reference namespace exists when Hermes supplied no references.
        # Express that structural fact using native Structured Outputs, not a post-validator.
        hermes_references = ((preparation or {}).get("luna") or {}).get("references")
        reference_schema = payload["text"]["format"]["schema"]["properties"]["reference_results"]
        if not hermes_references:
            reference_schema["maxItems"] = 0
        elif combined_retrieval:
            # Only Hermes owns reference identifiers. This describes the available
            # input namespace; note identity and semantic decisions remain free.
            reference_schema["items"]["properties"]["ref"]["enum"] = [
                f"r{index}" for index in range(len(hermes_references))
            ]
        if combined_retrieval and (preparation or {}).get("operation") == "WRITE":
            reference_schema["items"]["properties"]["status"]["enum"].append("not_found")
        if split:
            output_schema = payload["text"]["format"]["schema"]
            removed = (
                ("reference_results",)
                if operation == "READ"
                else ("member_ids", "member_result_id", "candidate_ids", "answer")
            )
            for key in removed:
                output_schema["properties"].pop(key)
                output_schema["required"].remove(key)
        if facts_opt_in:
            output_schema = payload["text"]["format"]["schema"]
            output_schema["properties"]["status"]["enum"].append("fact_ambiguous")
            fact_selection = {
                "type": "array",
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "note_id": {"type": "string"},
                        "fact_locator": {"type": "string"},
                    },
                    "required": ["note_id", "fact_locator"],
                },
            }
            output_schema["properties"]["selected_facts"] = fact_selection
            output_schema["properties"]["candidate_facts"] = json.loads(json.dumps(fact_selection))
            output_schema["required"].extend(["selected_facts", "candidate_facts"])
        retained_members: dict[str, list[str]] = {}
        evidence_members: dict[str, list[str]] = {}
        evidence_rows: dict[str, dict[str, Any]] = {}
        fact_evidence: list[dict[str, Any]] = []
        while True:
            response, calls = self._responses_tool_round(
                "atlas_recovery" if combined_retrieval else "atlas_sql", payload, history
            )
            if not calls:
                result = _parse_response(response)
                self.last_atlas_evidence = atlas_sql_evidence + atlas_retrieval_evidence
                # Materialize each selected collection independently, not regenerated IDs.
                for selection in (result, *result.get("reference_results", ())):
                    result_id = selection.get("member_result_id")
                    if result_id is not None:
                        selection["member_ids"] = list(
                            dict.fromkeys(retained_members[result_id] + selection["member_ids"])
                        )
                if facts_opt_in:
                    result["fact_evidence"] = fact_evidence
                if confirmed_reference_anchors and operation == "WRITE":
                    by_ref = {row.get("ref"): row for row in result.get("reference_results", ())}
                    for ref, anchor in confirmed_reference_anchors.items():
                        by_ref[ref] = {
                            "ref": ref,
                            "status": "resolved",
                            "member_ids": [anchor["id"]],
                            "member_result_id": None,
                            "candidate_ids": [],
                            "resolution_source": "shared_identity_reuse",
                            "explanation": "Confirmed request-local identity; current canonical note verified.",
                        }
                    result["reference_results"] = [
                        by_ref.get(
                            f"r{index}",
                            {
                                "ref": f"r{index}",
                                "status": "incomplete",
                                "member_ids": [],
                                "member_result_id": None,
                                "candidate_ids": [],
                                "explanation": "No Atlas result.",
                            },
                        )
                        for index in range(len(hermes_references or ()))
                    ]
                    self.last_atlas_evidence.append(
                        {
                            "tool_name": "confirmed_reference_anchors",
                            "output": {
                                "reference_results": [
                                    row
                                    for row in result["reference_results"]
                                    if row.get("resolution_source") == "shared_identity_reuse"
                                ]
                            },
                        }
                    )
                    statuses = {row["status"] for row in result["reference_results"]}
                    if statuses == {"resolved"}:
                        result["status"] = "resolved"
                    elif statuses & {"incomplete", "unknown", "not_found"}:
                        result["status"] = "incomplete"
                    elif "entity_ambiguous" in statuses:
                        result["status"] = "entity_ambiguous"
                    elif statuses <= {"resolved", "not_required", "empty"}:
                        result["status"] = "resolved"
                return result
            # The shared adapter round retained all output items, including reasoning.
            for call in calls:
                arguments = json.loads(call.arguments)
                if call.name in {"read_member_evidence", "retain_semantic_members"}:
                    try:
                        if call.name == "read_member_evidence":
                            sql = arguments["sql"]
                            evidence_id = arguments["evidence_result_id"]
                            limit = arguments["member_limit"]
                            if (sql is None) == (evidence_id is None):
                                raise ValueError("Supply sql or evidence_result_id, not both.")
                            if limit is not None and limit < 1:
                                raise ValueError("member_limit must be positive or null.")
                            if sql is not None:
                                rows = context_index.query_sql(sql)
                                columns = rows["columns"]
                                if columns.count("id") != 1:
                                    raise ValueError(
                                        "Evidence SQL must return exactly one candidate column named id."
                                    )
                                id_column = columns.index("id")
                                ids = list(dict.fromkeys(row[id_column] for row in rows["rows"]))
                                if any(
                                    not isinstance(note_id, str) or not note_id for note_id in ids
                                ):
                                    raise ValueError("Candidate IDs must be nonempty strings.")
                                numbers = {note_id: i for i, note_id in enumerate(ids, 1)}
                                evidence_id = f"e{len(evidence_members) + 1}"
                                evidence_members[evidence_id] = ids
                                evidence_rows[evidence_id] = {
                                    "columns": [
                                        "member_number" if i == id_column else name
                                        for i, name in enumerate(columns)
                                    ],
                                    "rows": [
                                        list(row[:id_column])
                                        + [numbers[row[id_column]]]
                                        + list(row[id_column + 1 :])
                                        for row in rows["rows"]
                                    ],
                                    "id_column": id_column,
                                    "reviewed": set(),
                                    "confirmed": set(),
                                    "exposed": set(),
                                }
                            evidence = evidence_rows[evidence_id]
                            ids = evidence_members[evidence_id]
                            remaining = [
                                n for n in range(1, len(ids) + 1) if n not in evidence["reviewed"]
                            ]
                            page = remaining if limit is None else remaining[:limit]
                            page_set = set(page)
                            evidence["exposed"].update(page_set)
                            output = {
                                "evidence_result_id": evidence_id,
                                "member_count": len(ids),
                                "reviewed_count": len(evidence["reviewed"]),
                                "remaining_count": len(remaining),
                                "returned_member_numbers": page,
                                "columns": evidence["columns"],
                                "rows": [
                                    row
                                    for row in evidence["rows"]
                                    if row[evidence["id_column"]] in page_set
                                ],
                            }
                        else:
                            evidence_id = arguments["evidence_result_id"]
                            ids = evidence_members[evidence_id]
                            evidence = evidence_rows[evidence_id]
                            reviewed = set(arguments["reviewed_member_numbers"])
                            confirmed = set(arguments["member_numbers"])
                            if not reviewed <= evidence["exposed"] or not confirmed <= reviewed:
                                raise ValueError(
                                    "Review only returned members; confirmed numbers must be a subset of reviewed numbers."
                                )
                            evidence["reviewed"].update(reviewed)
                            evidence["confirmed"].difference_update(reviewed)
                            evidence["confirmed"].update(confirmed)
                            selected = [ids[n - 1] for n in sorted(evidence["confirmed"])]
                            selection_id = f"s{len(retained_members) + 1}"
                            retained_members[selection_id] = selected
                            output = {
                                "member_result_id": selection_id,
                                "member_count": len(selected),
                                "reviewed_count": len(evidence["reviewed"]),
                                "remaining_count": len(ids) - len(evidence["reviewed"]),
                            }
                    except (ValueError, KeyError, TypeError, sqlite3.Error) as error:
                        output = {"error": str(error)}
                    trace = {
                        "tool_name": call.name,
                        "arguments": arguments,
                        "output": output,
                        "call_id": call.call_id,
                    }
                    if "evidence_result_id" in output:
                        trace["member_ids"] = evidence_members[output["evidence_result_id"]]
                    if "member_result_id" in output:
                        trace["member_ids"] = retained_members[output["member_result_id"]]
                    atlas_retrieval_evidence.append(trace)
                    if self.diagnostic_trace is not None:
                        self.diagnostic_trace.setdefault("atlas_retrieval_tools", []).append(
                            safe_diagnostic_value(trace)
                        )
                        self._persist_diagnostic_trace()
                    history.append(
                        {
                            "type": "function_call_output",
                            "call_id": call.call_id,
                            "output": json.dumps(output, ensure_ascii=False),
                        }
                    )
                    continue
                if call.name == "read_atomic_facts" and facts_opt_in:
                    try:
                        ids = list(dict.fromkeys(arguments["note_ids"]))
                        output = {
                            "notes": _atomic_fact_projection(
                                self.repository, self.schema, context_index, ids
                            )
                        }
                        fact_evidence.extend(output["notes"])
                    except (
                        NotesQueryError,
                        ValueError,
                        KeyError,
                        TypeError,
                        sqlite3.Error,
                    ) as error:
                        output = {"error": str(error)}
                    evidence = {
                        "tool_name": call.name,
                        "arguments": arguments,
                        "output": output,
                        "call_id": call.call_id,
                    }
                    atlas_retrieval_evidence.append(evidence)
                    if self.diagnostic_trace is not None:
                        self.diagnostic_trace.setdefault("atlas_retrieval_tools", []).append(
                            safe_diagnostic_value(evidence)
                        )
                        self._persist_diagnostic_trace()
                    history.append(
                        {
                            "type": "function_call_output",
                            "call_id": call.call_id,
                            "output": json.dumps(output, ensure_ascii=False),
                        }
                    )
                    continue
                if call.name in {"search_semantic", "read_notes"}:
                    try:
                        if call.name == "search_semantic":
                            scope_id = arguments["scope_result_id"]
                            scope_sql = arguments["scope_sql"]
                            if scope_sql is not None:
                                if scope_id is not None:
                                    raise ValueError(
                                        "Supply scope_sql or scope_result_id, not both."
                                    )
                                selected = context_index.query_sql(scope_sql)
                                if selected["columns"] != ["id"] or any(
                                    not isinstance(row[0], str) or not row[0]
                                    for row in selected["rows"]
                                ):
                                    raise ValueError(
                                        "Scope SQL must return one column named id containing nonempty canonical note IDs."
                                    )
                                scope_id = f"s{len(retained_members) + 1}"
                                retained_members[scope_id] = list(
                                    dict.fromkeys(row[0] for row in selected["rows"])
                                )
                            scope = (
                                None if scope_id is None else frozenset(retained_members[scope_id])
                            )
                            candidates = context_index.find_candidates(
                                self.schema,
                                self.embedder,
                                arguments["query"],
                                limit=arguments["limit"],
                                allowed_note_ids=scope,
                            )
                            output = {
                                "candidates": [
                                    {
                                        "id": row.id,
                                        "name": row.primary_name,
                                        "type": row.type,
                                        "similarity": row.similarity,
                                    }
                                    for row in candidates
                                ],
                                "limit": arguments["limit"],
                                "scope_result_id": scope_id,
                                "scope_member_count": len(scope) if scope is not None else None,
                                "unreturned_scope_count": len(
                                    scope.difference(row.id for row in candidates)
                                )
                                if scope is not None
                                else None,
                            }
                        else:
                            knowledge = get_context(
                                self.repository,
                                self.schema,
                                None,
                                self.embedder,
                                query=arguments["query"],
                                limit=arguments["related_limit"],
                                resolved_note_ids=arguments["note_ids"],
                            )
                            output = {
                                "notes": [
                                    {
                                        "id": row.id,
                                        "name": row.primary_name,
                                        "type": row.type,
                                        "properties": dict(row.metadata),
                                        "tags": row.tags,
                                        "content": row.content,
                                    }
                                    for row in knowledge.items
                                ],
                                "related_facts": [
                                    {
                                        "source_id": row.source_id,
                                        "source_name": row.source_name,
                                        "target_id": row.target_id,
                                        "direction": row.direction,
                                        "content": row.content,
                                    }
                                    for row in knowledge.related_items
                                ],
                                "related_limit": arguments["related_limit"],
                            }
                    except (
                        ContextIndexError,
                        ContextRetrievalError,
                        ValueError,
                        KeyError,
                        sqlite3.Error,
                    ) as error:
                        output = {"error": str(error)}
                    evidence = {
                        "tool_name": call.name,
                        "arguments": arguments,
                        "output": output,
                        "call_id": call.call_id,
                    }
                    atlas_retrieval_evidence.append(evidence)
                    if self.diagnostic_trace is not None:
                        self.diagnostic_trace.setdefault("atlas_retrieval_tools", []).append(
                            safe_diagnostic_value(evidence)
                        )
                        self._persist_diagnostic_trace()
                    history.append(
                        {
                            "type": "function_call_output",
                            "call_id": call.call_id,
                            "output": json.dumps(output, ensure_ascii=False),
                        }
                    )
                    continue
                sql = arguments["sql"]
                try:
                    output = context_index.query_sql(sql)
                except sqlite3.Error as error:
                    output = {"error": str(error)}
                tool_output = output
                if call.name == "select_sql_members" and "error" not in output:
                    # Technical tool contract: a collection consists of canonical ID values.
                    if output["columns"] != ["id"] or any(
                        not isinstance(row[0], str) or not row[0] for row in output["rows"]
                    ):
                        tool_output = {
                            "error": "Select one column named id containing nonempty canonical note IDs."
                        }
                    else:
                        ids = list(dict.fromkeys(row[0] for row in output["rows"]))
                        selection_id = f"s{len(retained_members) + 1}"
                        retained_members[selection_id] = ids
                        tool_output = {"member_result_id": selection_id, "member_count": len(ids)}
                evidence = {
                    "sql": sql,
                    "output": output,
                    "tool_output": tool_output,
                    "tool_name": call.name,
                    "call_id": call.call_id,
                }
                atlas_sql_evidence.append(evidence)
                if self.diagnostic_trace is not None:
                    self.diagnostic_trace.setdefault("atlas_sql_queries", []).append(
                        safe_diagnostic_value(evidence)
                    )
                    self._persist_diagnostic_trace()
                history.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": json.dumps(tool_output, ensure_ascii=False),
                    }
                )

    def atlas(
        self,
        luna: Mapping[str, Any],
        message: str,
        atenea: Mapping[str, Any] | None = None,
        search_criteria: Sequence[Mapping[str, Any]] = (),
        original_message: str | None = None,
        temporal_interpretation: Mapping[str, Any] | None = None,
    ) -> Sequence[Mapping[str, Any]]:
        references = luna.get("references")
        preparation = _prepare_atlas(
            message,
            luna,
            references,
            repository=self.repository,
            schema=self.schema,
            semantic_index=self.semantic_index,
            embedder=self.embedder,
            contextual_reasoner=self.contextual_reasoner,
            actor=self.actor,
            self_binding_repository=self.self_binding_repository,
            atenea=atenea,
            search_criteria=search_criteria,
            original_message=original_message if original_message is not None else message,
            temporal_interpretation=temporal_interpretation,
        )
        result = []
        for binding in preparation.bindings:
            row: dict[str, Any] = {
                "ref": f"r{binding.index}",
                "mention": binding.mention,
                "description": binding.description,
                "state": _atlas_state(binding.outcome, mode=binding.mode),
            }
            if binding.canonical_id is not None:
                row["stable_id"] = binding.canonical_id
                note = _read_bound_note(self.repository, self.schema, binding.canonical_id)
                row["name"] = note.metadata["name"]
                row["type"] = note.metadata["type"]
            row["evidence"] = binding.canonical_evidence
            row["candidate_ids"] = list(binding.candidate_ids)
            row["resolution_source"] = binding.resolution_source
            result.append(row)
        if self.diagnostic_trace is not None:
            self.diagnostic_trace["atlas_resolutions"].append(
                {
                    "input": safe_diagnostic_value(
                        {
                            "message": message,
                            "original_message": original_message
                            if original_message is not None
                            else message,
                            "luna": luna,
                            "temporal_interpretation": temporal_interpretation,
                        }
                    ),
                    "bindings": safe_diagnostic_value(
                        [
                            {
                                "index": item.index,
                                "mention": item.mention,
                                "description": item.description,
                                "mode": item.mode,
                                "outcome": item.outcome,
                                "canonical_id": item.canonical_id,
                                "canonical_type": item.canonical_type,
                                "canonical_evidence": item.canonical_evidence,
                                "candidate_ids": item.candidate_ids,
                                "resolution_source": item.resolution_source,
                                "raw_reference": item.raw_reference,
                            }
                            for item in preparation.bindings
                        ]
                    ),
                    "runtime_bindings": safe_diagnostic_value(result),
                    "authenticated_self_id": preparation.self_note_id,
                }
            )
        self.last_usage = self.contextual_reasoner.last_usage
        return tuple(result)

    def gaia(
        self,
        luna: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        message: str,
        atenea: Mapping[str, Any] | None = None,
    ) -> Sequence[Mapping[str, Any]]:
        source_refs = luna.get("references")
        gaia_refs = tuple(
            {
                "reference_index": index,
                "mention": source_refs[index]["mention"],
                "description": source_refs[index]["description"],
                "outcome": _gaia_resolution_outcome(str(binding.get("state", ""))),
                "proposed_types": _atenea_types(atenea, index),
                "atlas_result": {
                    "outcome": _gaia_resolution_outcome(str(binding.get("state", ""))),
                    "id": binding.get("stable_id"),
                    "type": binding.get("type"),
                    "evidence": binding.get("evidence"),
                    "candidate_ids": list(binding.get("candidate_ids", ())),
                    "resolution_source": binding.get("resolution_source"),
                },
            }
            for index, binding in enumerate(bindings)
            if binding.get("state") == "unresolved"
        )
        payload = {
            "model": "gpt-5.6-luna",
            "reasoning": {"effort": "low"},
            "store": False,
            "max_output_tokens": 768,
            "instructions": _GAIA_PRE_ATLAS_PROMPT.read_text(encoding="utf-8"),
            "input": json.dumps(
                {"interpretation": luna, "references": gaia_refs, "original_user_message": message},
                ensure_ascii=False,
                separators=(",", ":"),
            ),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "gaia_identity_decisions",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {
                            "decisions": {
                                "type": "array",
                                "items": {
                                    "type": "object",
                                    "additionalProperties": False,
                                    "properties": {
                                        "reference_index": {"type": "integer"},
                                        "decision": {
                                            "type": "string",
                                            "enum": ["create", "no_independent_note", "clarify"],
                                        },
                                        "name": {"type": ["string", "null"]},
                                        "explanation": {"type": "string"},
                                    },
                                    "required": [
                                        "reference_index",
                                        "decision",
                                        "name",
                                        "explanation",
                                    ],
                                },
                            },
                            "explanation": {"type": "string"},
                        },
                        "required": ["decisions", "explanation"],
                    },
                }
            },
        }
        response = self._call("gaia", payload)
        value = _parse_response(response)
        by_reference = {
            item.get("reference_index"): item
            for item in value.get("decisions", ())
            if isinstance(item, Mapping)
        }
        updated = []
        for index, binding in enumerate(bindings):
            row = dict(binding)
            decision = by_reference.get(index)
            if decision is not None:
                if decision["decision"] == "create":
                    proposed_types = _atenea_types(atenea, index)
                    if proposed_types:
                        row.update(state="new", name=decision["name"], type=proposed_types[0])
                    else:
                        row.update(state="clarify")
                elif decision["decision"] == "no_independent_note":
                    row.update(state="plain")
                else:
                    row.update(state="clarify")
            updated.append(row)
        self.last_usage = _usage(response)
        return tuple(updated)

    def gaia_typed(
        self,
        hermes: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        message: str,
        unit: Mapping[str, Any],
    ) -> Sequence[Mapping[str, Any]]:
        """Decide independence and type together for Atlas's not-found individuals."""
        from experiments.semantic_reference_lab.safe_type_restriction import ordinary_types

        types = ordinary_types(self.schema)
        targets = [i for i, row in enumerate(bindings) if row.get("state") == "unresolved"]
        if not targets:
            return bindings
        reference_indexes = list(range(len(bindings)))
        input_value = {
            "original_user_message": message,
            "unit": unit,
            "interpretation": hermes,
            "atlas_bindings": list(bindings),
            "target_reference_indices": targets,
            "ordinary_note_types": types,
        }
        authenticated_self = self.authenticated_self_binding()
        if authenticated_self is not None:
            input_value["authenticated_self"] = authenticated_self
        result = self._structured_stage(
            "gaia",
            _ROOT / "odyssey_runtime/prompts/gaia-identity-typed.txt",
            input_value,
            "gaia_typed_identity_decisions",
            {
                "type": "object",
                "additionalProperties": False,
                "properties": {
                    "decisions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "additionalProperties": False,
                            "properties": {
                                "reference_index": {"type": "integer", "enum": targets},
                                "decision": {
                                    "type": "string",
                                    "enum": [
                                        "create",
                                        "same_identity",
                                        "no_independent_note",
                                        "clarify",
                                    ],
                                },
                                "name": {"type": ["string", "null"]},
                                "same_identity_ref": {
                                    "anyOf": [
                                        {"type": "integer", "enum": reference_indexes},
                                        {"type": "null"},
                                    ]
                                },
                                "note_type": {
                                    "anyOf": [
                                        {"type": "string", "enum": [t["id"] for t in types]},
                                        {"type": "null"},
                                    ]
                                },
                                "explanation": {"type": "string"},
                            },
                            "required": [
                                "reference_index",
                                "decision",
                                "name",
                                "same_identity_ref",
                                "note_type",
                                "explanation",
                            ],
                        },
                    },
                    "explanation": {"type": "string"},
                },
                "required": ["decisions", "explanation"],
            },
        )
        decisions = {row["reference_index"]: row for row in result["decisions"]}
        updated = [dict(binding) for binding in bindings]
        same_identity_decisions = {}
        for i in targets:
            if i in decisions:
                decision = decisions[i]
                if decision["decision"] == "create":
                    updated[i].update(
                        state="new", name=decision["name"], type=decision["note_type"]
                    )
                elif decision["decision"] == "same_identity":
                    same_identity_decisions[i] = decision.get("same_identity_ref")
                elif decision["decision"] == "no_independent_note":
                    updated[i].update(state="plain")
                else:
                    updated[i].update(state="clarify")

        for source_index, target_index in same_identity_decisions.items():
            if (
                not isinstance(target_index, int)
                or isinstance(target_index, bool)
                or not 0 <= target_index < len(updated)
                or target_index == source_index
            ):
                continue
            target = updated[target_index]
            if target.get("state") not in {"existing", "new"}:
                continue
            if target.get("state") == "existing" and not isinstance(target.get("stable_id"), str):
                continue
            source = updated[source_index]
            if source.get("state") != "unresolved" or source.get("self_claim"):
                continue
            if source.get("type") not in (None, target.get("type")):
                continue
            source.update(
                state=target["state"],
                type=target["type"],
                name=target["name"],
                identity_ref=target.get("identity_ref", target.get("ref", f"r{target_index}")),
            )
            if target.get("state") == "existing":
                source["stable_id"] = target["stable_id"]
        return tuple(updated)

    def gaia_prepared(
        self,
        luna: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        message: str,
        atenea: Mapping[str, Any] | None,
    ) -> Sequence[Mapping[str, Any]]:
        return self.gaia(luna, bindings, message, atenea)

    def nova_facts(
        self,
        luna: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        unbound_mentions: Sequence[Mapping[str, Any]],
        message: str,
    ) -> Mapping[str, Any]:
        payload = _nova_facts_payload(
            luna, bindings, unbound_mentions, message, self.schema, self.repository
        )
        response = self._call("nova_facts", payload)
        value = _parse_response(response)
        self.last_usage = _usage(response)
        return value

    def nova_facts_kronos(
        self,
        luna: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        unbound_mentions: Sequence[Mapping[str, Any]],
        message: str,
        temporal_interpretation: Mapping[str, Any] | None,
    ) -> Mapping[str, Any]:
        """Opt-in successor contract: Kronos is separate input; explanation is not a gate."""
        payload = _nova_facts_kronos_payload(
            luna,
            bindings,
            unbound_mentions,
            message,
            self.schema,
            self.repository,
            temporal_interpretation,
        )
        response = self._call("nova_facts", payload)
        self.last_usage = _usage(response)
        return _parse_response(response)

    def nova_facts_resolved(
        self,
        luna: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        unbound_mentions: Sequence[Mapping[str, Any]],
        message: str,
        atom: Mapping[str, Any],
        temporal_interpretation: Mapping[str, Any] | None,
        provisional_destination: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any]:
        """Return Nova's factual wording with the destination supplied by Polaris."""
        payload = _nova_facts_kronos_payload(
            luna,
            bindings,
            unbound_mentions,
            message,
            self.schema,
            self.repository,
            temporal_interpretation,
        )
        schema = payload["text"]["format"]["schema"]
        schema["properties"]["fact"]["properties"].pop("destination", None)
        schema["properties"].pop("calendar_date", None)
        schema["required"] = ["fact", "clarification", "explanation"]
        schema["properties"]["fact"]["required"] = ["text"]
        input_value = json.loads(payload["input"])
        input_value.pop("message", None)
        input_value["fact"] = atom.get("fact")
        input_value["instructions"] = atom.get("instructions", ())
        input_value["provisional_destination"] = provisional_destination
        payload["input"] = json.dumps(input_value, ensure_ascii=False, separators=(",", ":"))
        payload["instructions"] = _NOVA_FACT_PROMPT.read_text(encoding="utf-8")
        payload["text"]["format"]["name"] = "nova_fact_text"
        response = self._call("nova_facts", payload)
        self.last_usage = _usage(response)
        return _parse_response(response)

    def vesta_properties(
        self,
        luna: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        unbound_mentions: Sequence[Mapping[str, Any]],
        facts: Mapping[str, Any],
        message: str,
    ) -> Mapping[str, Any]:
        payload = _vesta_payload(
            luna, bindings, unbound_mentions, facts, message, self.schema, self.repository
        )
        response = self._call("vesta_properties", payload)
        value = _parse_response(response)
        self.last_usage = _usage(response)
        return value

    def vesta_properties_kronos(
        self,
        luna: Mapping[str, Any],
        bindings: Sequence[Mapping[str, Any]],
        unbound_mentions: Sequence[Mapping[str, Any]],
        facts: Mapping[str, Any],
        message: str,
        temporal_interpretation: Mapping[str, Any] | None,
    ) -> Mapping[str, Any]:
        """Opt-in successor contract; pass parsed stage output through without semantic checks."""
        payload = _vesta_kronos_payload(
            luna,
            bindings,
            unbound_mentions,
            facts,
            message,
            self.schema,
            self.repository,
            temporal_interpretation,
        )
        response = self._call("vesta_properties", payload)
        self.last_usage = _usage(response)
        return _parse_response(response)

    def _call(self, stage: str, payload: Mapping[str, Any]) -> Any:
        # Product DEV selects the exact model frozen by the physical backend campaign.
        # Historical isolated builders retain their own payload model when no product
        # pipeline is explicitly selected.
        configured_model = os.environ.get("ODYSSEY_WRITE_MODEL")
        if configured_model is not None:
            payload = {**payload, "model": configured_model}
        elif (
            getattr(self, "context_index", None) is not None
            and payload.get("model") == "gpt-5.6-luna"
        ):
            payload = {**payload, "model": "gpt-6-luna"}
        # Keep the stage's exact instruction text as a stable, explicitly cacheable
        # developer prefix. Only the approved one-shot stages use this transport;
        # tool rounds and replayed Responses history retain their original payload.
        cacheable_stages = {"vesta_properties", "gaia", "nova_facts", "atenea"}
        original_instructions = payload.get("instructions")
        original_input = payload.get("input")
        if (
            stage in cacheable_stages
            and payload.get("model") == "gpt-6-luna"
            and isinstance(original_instructions, str)
            and isinstance(original_input, str)
            and "tools" not in payload
        ):
            payload = {
                **payload,
                "input": [
                    {
                        "role": "developer",
                        "content": [
                            {
                                "type": "input_text",
                                "text": original_instructions,
                                "prompt_cache_breakpoint": {"mode": "explicit"},
                            }
                        ],
                    },
                    {"role": "user", "content": original_input},
                ],
                "prompt_cache_options": {"mode": "explicit"},
            }
            payload.pop("instructions", None)
        started = perf_counter()
        call_record: dict[str, Any] | None = None
        if self.diagnostic_trace is not None:
            call_record = {
                "name": stage,
                "outcome": "started",
                "input": safe_diagnostic_value(payload),
                "model": str(payload.get("model", "gpt-5.6-luna")),
                "reasoning_effort": str(payload.get("reasoning", {}).get("effort", "low")),
            }
            with self._evidence_lock:
                self.diagnostic_trace["provider_calls"].append(call_record)
                self._persist_diagnostic_trace()
        try:
            response = self.client.responses.create(**dict(payload))
        except Exception as error:
            duration_ms = (perf_counter() - started) * 1000
            if self.diagnostic_trace is not None:
                assert call_record is not None
                with self._evidence_lock:
                    call_record.update(
                        {
                            "outcome": "failed",
                            "error_type": type(error).__name__,
                            "error": safe_diagnostic_value(str(error)),
                            "provider_request_id": getattr(error, "request_id", None),
                            "provider_response_id": getattr(error, "response_id", None),
                            "provider_status": getattr(error, "status_code", None),
                            "duration_ms": duration_ms,
                        }
                    )
                    self._persist_diagnostic_trace()
            with self._evidence_lock:
                self.provider_calls.append(
                    ProviderCallEvidence(
                        name=stage,
                        outcome=OperationalOutcome.FAILED,
                        duration_ms=duration_ms,
                        model=str(payload.get("model", "gpt-5.6-luna")),
                        reasoning_effort=str(payload.get("reasoning", {}).get("effort", "low")),
                        error_category=type(error).__name__,
                        attempt_count=1,
                        provider_status=str(getattr(error, "status_code", "")) or None,
                        input_sizes={
                            "request_bytes": len(json.dumps(payload, ensure_ascii=False).encode())
                        },
                    )
                )
            raise
        duration_ms = (perf_counter() - started) * 1000
        usage = normalize_provider_usage(response)
        output = first_luna_live._response_text(response)
        if self.diagnostic_trace is not None:
            try:
                parsed_output: Any = json.loads(output)
            except (TypeError, ValueError):
                parsed_output = None
            assert call_record is not None
            with self._evidence_lock:
                call_record.update(
                    {
                        "outcome": "completed",
                        "raw_output": safe_diagnostic_value(output),
                        "parsed_output": safe_diagnostic_value(parsed_output),
                        "response_id": getattr(response, "id", None),
                        "usage": usage,
                        "duration_ms": duration_ms,
                    }
                )
                self._persist_diagnostic_trace()
        with self._evidence_lock:
            self.provider_calls.append(
                ProviderCallEvidence(
                    name=stage,
                    outcome=OperationalOutcome.COMPLETED,
                    duration_ms=duration_ms,
                    model=str(payload.get("model", "gpt-5.6-luna")),
                    reasoning_effort=str(payload.get("reasoning", {}).get("effort", "low")),
                    usage=usage,
                    response_id=getattr(response, "id", None),
                    output_text_chars=len(output),
                    output_text_bytes=len(output.encode("utf-8")),
                    attempt_count=1,
                    parse_status="provider_response",
                    input_sizes={
                        "request_bytes": len(json.dumps(payload, ensure_ascii=False).encode())
                    },
                )
            )
        return response

    def diagnostic_snapshot(self) -> tuple[tuple[ProviderCallEvidence, ...], Any]:
        """Copy diagnostics under the same lock used by provider call writers."""
        with self._evidence_lock:
            return tuple(self.provider_calls), safe_diagnostic_value(self.diagnostic_trace)

    def _persist_diagnostic_trace(self) -> None:
        """Persist partial evidence best-effort; telemetry never controls stage execution."""
        persist = getattr(self, "persist_diagnostic_trace", None)
        if self.diagnostic_trace is None or persist is None:
            return
        try:
            persist(safe_diagnostic_value(self.diagnostic_trace))
        except Exception:
            pass


def _prepare_atlas(
    message: str,
    luna: Mapping[str, Any],
    references: Sequence[Mapping[str, Any]],
    **dependencies: Any,
) -> Any:
    from experiments.semantic_reference_lab.resolution_adapter import prepare_reference_resolution

    atenea = dependencies.get("atenea")
    search_criteria = dependencies.get("search_criteria", ())
    original_message = dependencies.get("original_message", message)
    temporal_interpretation = dependencies.get("temporal_interpretation")
    classifications = atenea.get("classifications", []) if isinstance(atenea, Mapping) else []
    by_index = (
        {
            row.get("reference_index"): row
            for row in classifications
            if isinstance(row, Mapping) and isinstance(row.get("reference_index"), int)
        }
        if isinstance(classifications, list)
        else {}
    )
    enriched_luna = dict(luna)
    enriched_refs = []
    for index, reference in enumerate(references):
        item = dict(reference)
        classification = by_index.get(index)
        if classification is not None:
            item["atenea"] = classification
        enriched_refs.append(item)
    enriched_luna["references"] = enriched_refs
    return prepare_reference_resolution(
        message,
        enriched_luna,
        identity_reference_indexes=frozenset(range(len(references))),
        include_managed=True,
        repository=dependencies["repository"],
        schema=dependencies["schema"],
        semantic_index=dependencies["semantic_index"],
        embedder=dependencies["embedder"],
        contextual_reasoner=dependencies["contextual_reasoner"],
        semantic_limit=100,
        shortlist_limit=12,
        reference_contexts={
            index: json.dumps(
                {
                    "original_message": original_message,
                    **({"unit_message": message} if message != original_message else {}),
                    "description": ref.get("description"),
                    "atenea": ref.get("atenea"),
                    **(
                        {"temporal_interpretation": temporal_interpretation}
                        if temporal_interpretation is not None
                        else {}
                    ),
                    "search_criteria": [
                        row
                        for row in search_criteria
                        if isinstance(row, Mapping) and row.get("target_ref") == f"r{index}"
                    ],
                },
                ensure_ascii=False,
            )
            for index, ref in enumerate(enriched_refs)
        },
        actor=dependencies["actor"],
        self_binding_repository=dependencies["self_binding_repository"],
    )


def _atlas_state(outcome: str, *, mode: str | None = None) -> str:
    if mode == "self":
        return "self"
    return {
        ExistingEntityOutcome.RESOLVED.value: "existing",
        ExistingEntityOutcome.UNRESOLVED.value: "unresolved",
        ExistingEntityOutcome.AMBIGUOUS.value: "ambiguous",
    }[outcome]


def _gaia_resolution_outcome(state: str) -> str:
    """Preserve Atlas's distinct resolution outcomes in Gaia's diagnostic context."""
    try:
        return {
            "unresolved": "UNRESOLVED",
            "ambiguous": "AMBIGUOUS",
            "existing": "RESOLVED",
            "self": "SELF",
            "plain": "PLAIN",
        }[state]
    except KeyError:
        raise ValueError("Atlas binding has an unknown resolution state") from None


def _read_bound_note(repository: VaultRepository, schema: Mapping[str, Any], stable_id: str) -> Any:
    from odyssey_core.reference_preflight import _find_existing_identity

    path, _name = _find_existing_identity(repository, dict(schema), stable_id)
    note = parse_note(repository.read_text(path))
    validate_note(note, dict(schema))
    return note


def _type_definitions(
    schema: Mapping[str, Any], bindings: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    used = {str(binding["type"]) for binding in bindings}
    types = []
    for row in schema.get("types", ()):
        if not isinstance(row, Mapping) or row.get("id") not in used:
            continue
        types.append(
            {
                "id": row.get("id"),
                "name": row.get("name"),
                "description": row.get("description"),
                "managed_by": row.get("managed_by"),
                "properties": row.get("properties", []),
            }
        )
    return {"types": types, "metadata_fields": []}


def _semantic_bindings(bindings: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Project resolved identities to the frozen semantic contract without stable storage IDs."""
    visible_fields = ("ref", "state", "type", "mention", "name", "candidate_types")
    return [{key: binding[key] for key in visible_fields if key in binding} for binding in bindings]


def _current_properties(
    bindings: Sequence[Mapping[str, Any]], schema: Mapping[str, Any], repository: VaultRepository
) -> list[dict[str, Any]]:
    definitions = {row["id"]: row for row in schema.get("types", ()) if isinstance(row, Mapping)}
    result = []
    for binding in bindings:
        if binding.get("state") not in {"existing", "self"}:
            continue
        note = _read_bound_note(repository, schema, binding["stable_id"])
        type_definition = definitions.get(note.metadata["type"], {})
        for prop in type_definition.get("properties", ()):
            field = prop.get("id")
            if field in note.metadata:
                result.append(
                    {
                        "ref": binding["ref"],
                        "field": field,
                        "value": note.metadata[field],
                        "value_type": prop.get("value_type"),
                        "description": prop.get("description"),
                        "constraints": prop.get("constraints", {}),
                    }
                )
    return result


def _prefetch_exact_write_candidates(
    context_index: ContextIndex,
    preparation: Mapping[str, Any],
    authenticated_self_id: str | None,
) -> Mapping[str, Any]:
    """Return exact active identity candidates as evidence, without resolving them."""
    hermes = preparation.get("luna", {})
    references = hermes.get("references", ()) if isinstance(hermes, Mapping) else ()
    with closing(
        sqlite3.connect(context_index.path.resolve().as_uri() + "?mode=ro", uri=True)
    ) as connection:
        connection.execute("PRAGMA query_only = ON")
        connection.execute("PRAGMA trusted_schema = OFF")
        connection.create_function(
            "normalize_reference", 1, _normalize_reference, deterministic=True
        )

        confirmed_ids = preparation.get("confirmed_reference_ids", {})

        def exact_rows(
            reference: Mapping[str, Any], ref: str, is_self: bool
        ) -> list[tuple[Any, ...]]:
            if is_self:
                authenticated_id = authenticated_self_id
                if not authenticated_id:
                    return []
                return connection.execute(
                    "SELECT n.id, n.primary_name, n.type, p.aliases, p.body_text "
                    "FROM notes AS n JOIN note_projection AS p ON p.note_id = n.id WHERE n.id = ?",
                    (authenticated_id,),
                ).fetchall()
            confirmed_id = confirmed_ids.get(ref) if isinstance(confirmed_ids, Mapping) else None
            if isinstance(confirmed_id, str) and confirmed_id:
                return connection.execute(
                    "SELECT n.id, n.primary_name, n.type, p.aliases, p.body_text "
                    "FROM notes AS n JOIN note_projection AS p ON p.note_id = n.id WHERE n.id = ?",
                    (confirmed_id,),
                ).fetchall()
            mention = reference.get("mention")
            if not isinstance(mention, str) or not mention.strip():
                return []
            normalized = _normalize_reference(mention)
            return connection.execute(
                "SELECT n.id, n.primary_name, n.type, p.aliases, p.body_text "
                "FROM notes AS n JOIN note_projection AS p ON p.note_id = n.id "
                "WHERE normalize_reference(n.primary_name) = ? OR EXISTS ("
                "SELECT 1 FROM json_each(p.aliases) AS a WHERE normalize_reference(a.value) = ?) "
                "ORDER BY n.id",
                (normalized, normalized),
            ).fetchall()

        def candidate_properties(note_ids: Sequence[str]) -> dict[str, list[dict[str, Any]]]:
            values = {note_id: [] for note_id in note_ids}
            if not note_ids:
                return values
            placeholders = ",".join("?" for _ in note_ids)
            for note_id, field, value, value_type in connection.execute(
                "SELECT note_id, field, value, value_type FROM properties WHERE note_id IN ("
                + placeholders
                + ") ORDER BY note_id, field, value",
                tuple(note_ids),
            ):
                values[note_id].append({"field": field, "value": value, "value_type": value_type})
            return values

        reference_rows = []
        for index, reference in enumerate(references):
            ref = f"r{index}"
            is_self = isinstance(reference, Mapping) and bool(reference.get("self_claim"))
            match_kind = "authenticated_self" if is_self else "exact_name_or_alias_candidates"
            raw_candidates = exact_rows(
                reference if isinstance(reference, Mapping) else {}, ref, is_self
            )
            properties = candidate_properties([row[0] for row in raw_candidates])
            candidates = []
            for note_id, name, note_type, aliases_json, body_text in raw_candidates:
                candidate = {
                    "id": note_id,
                    "name": name,
                    "type": note_type,
                    "aliases": json.loads(aliases_json),
                    "indexed_properties": properties[note_id],
                    "body_text": body_text,
                }
                candidates.append(candidate)
            reference_rows.append({"ref": ref, "match_kind": match_kind, "candidates": candidates})
    return {
        "description": "Actual read-only SQLite name/alias candidates and indexed note bodies/properties, or authenticated SELF. Candidates are evidence, not confirmed semantic identity. Empty exact matches do not establish absence; use tools for missing evidence, ambiguity or relational criteria.",
        "references": reference_rows,
    }


def _nova_facts_payload(
    luna: Mapping[str, Any],
    bindings: Sequence[Mapping[str, Any]],
    unbound: Sequence[Mapping[str, Any]],
    message: str,
    schema: Mapping[str, Any],
    repository: VaultRepository,
) -> dict[str, Any]:
    return _nova_first_entity_payload(luna, bindings, unbound, message, schema, repository, None)


def _nova_first_entity_payload(
    luna: Mapping[str, Any],
    bindings: Sequence[Mapping[str, Any]],
    unbound: Sequence[Mapping[str, Any]],
    message: str,
    schema: Mapping[str, Any],
    repository: VaultRepository,
    temporal_interpretation: Mapping[str, Any] | None,
) -> dict[str, Any]:
    destination_refs = [str(binding["ref"]) for binding in bindings]
    if any(
        row.get("managed_by") == "calendar"
        for row in schema.get("types", ())
        if isinstance(row, Mapping)
    ):
        destination_refs.append("calendar")
    output_schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "fact": {
                "type": ["object", "null"],
                "additionalProperties": False,
                "properties": {
                    "destination": {"type": "string", "enum": destination_refs},
                    "text": {"type": "string"},
                },
                "required": ["destination", "text"],
            },
            "clarification": {"type": ["string", "null"]},
            "calendar_date": {"type": ["string", "null"]},
            "explanation": {"type": "string"},
        },
        "required": ["fact", "clarification", "calendar_date", "explanation"],
    }
    input_value = _temporal_stage_input(
        luna, bindings, unbound, message, schema, repository, temporal_interpretation
    )
    return {
        "model": "gpt-5.6-luna",
        "reasoning": {"effort": "low"},
        "store": False,
        "max_output_tokens": 1400,
        "instructions": _NOVA_FIRST_ENTITY_PROMPT.read_text(encoding="utf-8"),
        "input": json.dumps(input_value, ensure_ascii=False, separators=(",", ":")),
        "text": {
            "format": {
                "type": "json_schema",
                "name": "nova_v34_kronos_facts",
                "strict": True,
                "schema": output_schema,
            }
        },
    }


def _nova_facts_kronos_payload(
    luna: Mapping[str, Any],
    bindings: Sequence[Mapping[str, Any]],
    unbound: Sequence[Mapping[str, Any]],
    message: str,
    schema: Mapping[str, Any],
    repository: VaultRepository,
    temporal_interpretation: Mapping[str, Any] | None,
) -> dict[str, Any]:
    return _nova_first_entity_payload(
        luna, bindings, unbound, message, schema, repository, temporal_interpretation
    )


def _vesta_payload(
    luna: Mapping[str, Any],
    bindings: Sequence[Mapping[str, Any]],
    unbound: Sequence[Mapping[str, Any]],
    facts: Mapping[str, Any],
    message: str,
    schema: Mapping[str, Any],
    repository: VaultRepository,
) -> dict[str, Any]:
    definitions = _type_definitions(schema, bindings)
    properties_schema = _vesta_property_schema(bindings, definitions)
    output_schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"properties": properties_schema, "explanation": {"type": "string"}},
        "required": ["properties", "explanation"],
    }
    full_output_schema = vesta_compact.compact_schema(output_schema)
    visible_bindings = _semantic_bindings(bindings)
    input_value = {
        "message": message,
        "interpretation": {
            "proposition": luna.get("proposition"),
            "references": luna.get("references", []),
        },
        "resolved_bindings": visible_bindings,
        "unbound_mentions": list(unbound),
        "schema_definitions": vesta_compact._relevant_schema(definitions, list(bindings)),
        "current_properties": [
            {key: row[key] for key in ("ref", "field", "value")}
            for row in _current_properties(bindings, schema, repository)
        ],
        "nova_facts": {"fact": facts.get("fact"), "clarification": facts.get("clarification")},
    }
    temporal_interpretation = facts.get("temporal_interpretation")
    if isinstance(temporal_interpretation, Mapping):
        input_value["temporal_interpretation"] = temporal_interpretation
    return {
        "model": "gpt-5.6-luna",
        "reasoning": {"effort": "low"},
        "store": False,
        "max_output_tokens": 1400,
        "instructions": _VESTA_EXPLANATION_PROMPT.read_text(encoding="utf-8"),
        "input": json.dumps(input_value, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        "text": {
            "format": {
                "type": "json_schema",
                "name": "nova_v34_kronos_properties",
                "strict": True,
                "schema": full_output_schema,
            }
        },
    }


def _vesta_kronos_payload(
    luna: Mapping[str, Any],
    bindings: Sequence[Mapping[str, Any]],
    unbound: Sequence[Mapping[str, Any]],
    facts: Mapping[str, Any],
    message: str,
    schema: Mapping[str, Any],
    repository: VaultRepository,
    temporal_interpretation: Mapping[str, Any] | None,
) -> dict[str, Any]:
    definitions = _type_definitions(schema, bindings)
    properties_schema = _vesta_property_schema(bindings, definitions)
    output_schema = {
        "type": "object",
        "additionalProperties": False,
        "properties": {"properties": properties_schema, "explanation": {"type": "string"}},
        "required": ["properties", "explanation"],
    }
    output_schema = nova_v34_sequential_properties._apply_dynamic_constraints(
        output_schema, list(bindings), definitions
    )
    output_schema = vesta_compact.compact_schema(output_schema)
    input_value = {
        "message": message,
        "interpretation": {
            "proposition": luna.get("proposition"),
            "references": luna.get("references", []),
        },
        "resolved_bindings": _semantic_bindings(bindings),
        "unbound_mentions": list(unbound),
        "schema_definitions": vesta_compact._relevant_schema(definitions, list(bindings)),
        "current_properties": [
            {key: row[key] for key in ("ref", "field", "value")}
            for row in _current_properties(bindings, schema, repository)
        ],
        "nova_facts": {
            key: facts.get(key)
            for key in ("fact", "clarification", "calendar_date")
            if key in facts
        },
    }
    if temporal_interpretation is not None:
        input_value["temporal_interpretation"] = temporal_interpretation
    return {
        "model": "gpt-5.6-luna",
        "reasoning": {"effort": "low"},
        "store": False,
        "max_output_tokens": 1400,
        "instructions": _VESTA_EXPLANATION_PROMPT.read_text(encoding="utf-8"),
        "input": json.dumps(input_value, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        "text": {
            "format": {
                "type": "json_schema",
                "name": "nova_v34_kronos_properties",
                "strict": True,
                "schema": output_schema,
            }
        },
    }


def _temporal_stage_input(
    luna: Mapping[str, Any],
    bindings: Sequence[Mapping[str, Any]],
    unbound: Sequence[Mapping[str, Any]],
    message: str,
    schema: Mapping[str, Any],
    repository: VaultRepository,
    temporal_interpretation: Mapping[str, Any] | None,
) -> dict[str, Any]:
    """Prepare the explicit successor envelope without Luna's calculated date field."""
    value: dict[str, Any] = {
        "message": message,
        "interpretation": {
            "proposition": luna.get("proposition"),
            "references": luna.get("references", []),
        },
        "usable_bindings": _semantic_bindings(bindings),
        "unbound_mentions": list(unbound),
        "schema_definitions": _type_definitions(schema, bindings),
        "read_only_note_properties": _current_properties(bindings, schema, repository),
        "read_catalog": [],
        "app_capabilities": _calendar_capabilities(schema),
    }
    if temporal_interpretation is not None:
        # Pass the actual parsed Kronos result unchanged, including an empty expression list.
        value["temporal_interpretation"] = temporal_interpretation
    return value


def _stage_input(
    luna: Mapping[str, Any],
    bindings: Sequence[Mapping[str, Any]],
    unbound: Sequence[Mapping[str, Any]],
    message: str,
    schema: Mapping[str, Any],
    repository: VaultRepository,
) -> dict[str, Any]:
    return {
        "message": message,
        "interpretation": {
            "proposition": luna.get("proposition"),
            "references": luna.get("references", []),
            "resolved_occurrence_date": luna.get("occurred_at"),
        },
        "usable_bindings": _semantic_bindings(bindings),
        "unbound_mentions": list(unbound),
        "schema_definitions": _type_definitions(schema, bindings),
        "read_only_note_properties": _current_properties(bindings, schema, repository),
        "read_catalog": [],
        "app_capabilities": _calendar_capabilities(schema),
    }


def _calendar_capabilities(schema: Mapping[str, Any]) -> list[dict[str, Any]]:
    resources = build_planner_capabilities(dict(schema)).get("application_resources", {})
    return [
        {
            "id": key,
            "managed_by": row["managed_by"],
            "type": key,
            "description": row["description"],
            "properties": row.get("properties", {}),
        }
        for key, row in sorted(resources.items())
    ]


def _atenea_types(atenea: Mapping[str, Any] | None, reference_index: int) -> list[str]:
    if not isinstance(atenea, Mapping):
        return []
    rows = atenea.get("classifications", ())
    for row in rows:
        if isinstance(row, Mapping) and row.get("reference_index") == reference_index:
            types = row.get("types", ())
            if isinstance(types, Sequence) and not isinstance(types, (str, bytes)):
                return list(types)
    return []


def _safe_filter_operators(definition: Mapping[str, Any]) -> tuple[str, ...]:
    try:
        return supported_filter_operators(definition)
    except ValueError:
        return ()


def _vesta_property_value_schema(
    definition: Any, reference_ids: Sequence[str] = ()
) -> dict[str, Any]:
    """Project a NoteSchema property value type into its strict Vesta JSON shape."""
    value_type = definition.get("value_type") if isinstance(definition, Mapping) else definition
    if value_type == "note":
        return {"type": "string", "enum": list(reference_ids)}
    if value_type == "array[note]":
        return {"type": "array", "items": {"type": "string", "enum": list(reference_ids)}}
    scalar_types = {
        "string": {"type": "string"},
        "date": {"type": "string"},
        "integer": {"type": "integer"},
        "number": {"type": "number"},
        "boolean": {"type": "boolean"},
    }
    if isinstance(value_type, str):
        if value_type in scalar_types:
            value_schema = dict(scalar_types[value_type])
            constraints = (
                definition.get("constraints", {}) if isinstance(definition, Mapping) else {}
            )
            enum = constraints.get("allowed_values", constraints.get("enum"))
            if value_type == "string" and isinstance(enum, list) and enum:
                value_schema["enum"] = list(enum)
            return value_schema
        if value_type.startswith("array[") and value_type.endswith("]"):
            item_schema = scalar_types.get(value_type[6:-1])
            if item_schema is not None:
                return {"type": "array", "items": item_schema}
    # Keep the prior scalar contract for schema types that this stage does not yet model.
    return {"type": ["string", "number", "boolean"]}


def _vesta_property_schema(
    bindings: Sequence[Mapping[str, Any]], definitions: Mapping[str, Any]
) -> dict[str, Any]:
    """Describe Vesta changes using only fields and reference IDs available in this call."""
    by_type = {
        str(row.get("id")): row for row in definitions.get("types", ()) if isinstance(row, Mapping)
    }
    usable_bindings = [
        row
        for row in bindings
        if row.get("state") in {"existing", "new", "self"}
        and isinstance(row.get("ref"), str)
        and isinstance(row.get("type"), str)
    ]
    variants: list[dict[str, Any]] = []
    for binding in usable_bindings:
        target_ref = str(binding["ref"])
        type_definition = by_type.get(str(binding["type"]), {})
        for prop in type_definition.get("properties", ()):
            if not isinstance(prop, Mapping) or not isinstance(prop.get("id"), str):
                continue
            value_type = prop.get("value_type")
            target_types = prop.get("constraints", {}).get("target_types")
            reference_ids = [
                str(candidate["ref"])
                for candidate in usable_bindings
                if target_types is None or candidate.get("type") in target_types
            ]
            if value_type in {"note", "array[note]"} and not reference_ids:
                continue
            value_schema = _vesta_property_value_schema(prop, reference_ids)

            def variant(
                op: str,
                op_value_schema: Mapping[str, Any],
                target_ref: str = target_ref,
                prop_id: str = str(prop["id"]),
            ) -> dict[str, Any]:
                return {
                    "type": "object",
                    "additionalProperties": False,
                    "properties": {
                        "target_ref": {"type": "string", "enum": [target_ref]},
                        "field": {"type": "string", "enum": [prop_id]},
                        "op": {"type": "string", "enum": [op]},
                        "value": dict(op_value_schema),
                    },
                    "required": ["target_ref", "field", "op", "value"],
                }

            if prop.get("required") is not True:
                variants.append(variant("remove", {"type": "null"}))
            if value_type == "array[note]":
                variants.append(variant("set", value_schema))
                member_schema = {"type": "string", "enum": reference_ids}
                variants.extend(
                    (variant("add_member", member_schema), variant("remove_member", member_schema))
                )
            else:
                variants.append(variant("set", value_schema))
    item_schema = (
        {"anyOf": variants}
        if variants
        else {"type": "object", "additionalProperties": False, "properties": {}, "required": []}
    )
    return {"type": "array", "items": item_schema, **({} if variants else {"maxItems": 0})}


def _parse_response(response: Any) -> dict[str, Any]:
    raw = first_luna_live._response_text(response)
    return json.loads(raw)


def _usage(response: Any) -> dict[str, Any] | None:
    value = getattr(response, "usage", None)
    if value is None:
        return None
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    return _usage_from_mapping(value)


def _usage_from_mapping(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, Mapping):
        return None
    return {
        key: value[key]
        for key in ("input_tokens", "output_tokens", "total_tokens")
        if isinstance(value.get(key), int)
    }
