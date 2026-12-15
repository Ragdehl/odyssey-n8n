import json
import os
import shutil
import tempfile
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from odyssey_core.context import ContextFilter, ContextIndex
from odyssey_core.forge import ForgeDraftRepository, ForgeError
from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.local_conversations import ConversationRootResolver
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.notes import Note, serialize_note
from odyssey_core.semantic import SemanticEntityIndex
from odyssey_core.storage import VaultRepository
from odyssey_runtime.composition import (
    RuntimeComposition,
    _forge_conversation_history,
    _forge_pending_property_proposals,
    _load_workspace_schema,
)
from odyssey_runtime.forge import HefestoDesigner
from odyssey_runtime.insights import InsightsService
from odyssey_runtime.write_stages import _schema_for_model


def _localized(name: str, meaning: str) -> dict:
    return {
        "names": {locale: name for locale in ("es", "ca", "fr", "en")},
        "short_descriptions": {locale: meaning for locale in ("es", "ca", "fr", "en")},
    }


def _property_proposal(
    property_id: str,
    name: str,
    meaning: str,
    definition: str,
    value_type: str = "string",
) -> dict:
    return {
        "id": property_id,
        "name": name,
        "meaning": meaning,
        "definition": definition,
        "value_type": value_type,
        "constraints": {
            "enum": None,
            "format": None,
            "minimum": None,
            "maximum": None,
            "target_types": None,
            "unique_items": None,
            "hierarchy": None,
        },
        "format_label": "Texto" if value_type == "string" else "Número entero",
        "presentation": _localized(name, meaning),
    }


def test_hefesto_transport_does_not_require_explanation_to_keep_a_useful_draft():
    class Client:
        def create(self, **_payload):
            return type(
                "Response",
                (),
                {
                    "status": "completed",
                    "output_text": json.dumps(
                        {
                            "assistant_text": "La propuesta conserva el borrador.",
                            "outcome": "no_change",
                            "type_proposal": None,
                            "property_proposals": [],
                            "selected_property_ids": [],
                            "filter_examples": [],
                            "analytics_questions": [],
                            "visual_example": None,
                            "unresolved_decision": "",
                        }
                    ),
                },
            )()

    result = HefestoDesigner(client=Client(), model="synthetic-test").respond({})
    assert result["assistant_text"] == "La propuesta conserva el borrador."
    assert result["outcome"] == "no_change"
    assert result["type_proposal"] is None
    assert "explanation" not in result


def test_hefesto_pins_gpt6_luna_low_and_honors_explicit_override(monkeypatch):
    monkeypatch.delenv("ODYSSEY_FORGE_MODEL", raising=False)

    observed = []

    class Client:
        def create(self, **payload):
            observed.append(payload)
            if payload["text"]["format"]["name"] == "hefesto_forge_translations":
                output_text = json.dumps(
                    {
                        "translations_json": json.dumps(
                            {
                                "names": {"es": "x", "ca": "x", "fr": "x", "en": "x"},
                                "short_descriptions": {
                                    "es": "x",
                                    "ca": "x",
                                    "fr": "x",
                                    "en": "x",
                                },
                            }
                        ),
                        "explanation": "Presentation fields translated.",
                    }
                )
            else:
                output_text = json.dumps(
                    {
                        "assistant_text": "Proposition synthétique.",
                        "explanation": "La réponse est synthétique.",
                        "outcome": "no_change",
                        "type_proposal": None,
                        "property_proposals": [],
                        "selected_property_ids": [],
                        "filter_examples": [],
                        "analytics_questions": [],
                        "visual_example": None,
                        "unresolved_decision": "",
                    }
                )
            return type(
                "Response",
                (),
                {
                    "status": "completed",
                    "output_text": output_text,
                },
            )()

    designer = HefestoDesigner(client=Client())
    result = designer.respond({"synthetic": True})
    assert observed[0]["model"] == "gpt-6-luna"
    assert observed[0]["reasoning"] == {"effort": "low"}
    translated = designer.translate_presentations(
        {
            "language": "fr",
            "name": "Profession",
            "short_meaning": "Métier.",
            "semantic_definition": "Métier déclaré.",
            "requested_locales": ["es", "ca", "fr", "en"],
        }
    )
    assert observed[1]["model"] == "gpt-6-luna"
    assert observed[1]["reasoning"] == {"effort": "low"}
    assert "existing_names" not in json.loads(observed[1]["input"][1]["content"])
    assert translated["explanation"] == "Presentation fields translated."

    monkeypatch.setenv("ODYSSEY_FORGE_MODEL", "synthetic-configured-model")
    result = HefestoDesigner(client=Client()).respond({"synthetic": True})
    assert observed[2]["model"] == "synthetic-configured-model"
    assert observed[2]["reasoning"] == {"effort": "low"}
    assert result["assistant_text"] == "Proposition synthétique."
    structured = observed[2]["text"]["format"]
    assert structured["type"] == "json_schema" and structured["strict"] is True
    output_schema = structured["schema"]
    assert "draft_document_json" not in output_schema["properties"]
    assert output_schema["properties"]["property_proposals"]["items"]["type"] == "object"
    chart_row_schema = output_schema["properties"]["visual_example"]["anyOf"][0]["properties"][
        "rows"
    ]["items"]
    assert chart_row_schema["required"] == ["note_name", "values"]

    def assert_strict_objects(value):
        if isinstance(value, dict):
            if value.get("type") == "object":
                assert value["additionalProperties"] is False
                assert set(value["required"]) == set(value["properties"])
            for child in value.values():
                assert_strict_objects(child)
        elif isinstance(value, list):
            for child in value:
                assert_strict_objects(child)

    assert_strict_objects(output_schema)


def test_hefesto_history_projection_keeps_dialogue_without_structured_snapshots():
    history = [
        {"role": "user", "text": "Quiero un tipo nuevo."},
        {
            "role": "assistant",
            "text": "Propongo el tipo con tres propiedades.",
            "property_suggestions": [{"id": "profession", "definition": "..."}],
            "visual_example": {"rows": [["dato ficticio"]]},
            "explanation": "Structured output already represented in the current draft.",
        },
    ]
    projected = _forge_conversation_history(history)
    assert projected == [
        {"role": "user", "text": "Quiero un tipo nuevo."},
        {"role": "assistant", "text": "Propongo el tipo con tres propiedades."},
    ]


def test_hefesto_pending_proposals_preserve_latest_manual_definition_without_selected_duplicates():
    chosen = _property_proposal("chosen", "Chosen", "Chosen", "Selected definition")
    pending = _property_proposal("pending", "Pending", "Pending", "Old definition")
    scope = {"kind": "create_type", "type_id": "new_type"}
    doc = {"types": [{"id": "new_type", "properties": [{"id": "chosen"}]}]}
    snapshot = {
        "id": "pending",
        "description": "Latest manual definition",
        "value_type": "integer",
        "constraints": {"minimum": 1},
        "presentation": _localized("Edited", "Edited brief"),
    }
    history = [
        {"role": "assistant", "property_suggestions": [chosen, pending]},
        {"role": "user", "property_snapshot": {"type_id": "new_type", "property": snapshot}},
    ]
    assert _forge_pending_property_proposals(history, doc, scope, "fr") == [
        {
            "id": "pending",
            "name": "Edited",
            "meaning": "Edited brief",
            "definition": "Latest manual definition",
            "value_type": "integer",
            "constraints": {"minimum": 1},
        }
    ]
    doc["types"][0]["properties"].append(snapshot)
    assert _forge_pending_property_proposals(history, doc, scope, "fr") == []


def test_hefesto_adapter_applies_optional_live_output_cap_and_keeps_usage_receipt():
    raw = json.dumps(
        {
            "assistant_text": "Proposition factice.",
            "explanation": "Respuesta de prueba.",
            "outcome": "no_change",
            "type_proposal": None,
            "property_proposals": [],
            "selected_property_ids": [],
            "filter_examples": [],
            "analytics_questions": [],
            "visual_example": None,
            "unresolved_decision": "",
        }
    )
    observed = {}

    class Client:
        def create(self, **payload):
            observed.update(payload)
            return type(
                "Response",
                (),
                {
                    "status": "completed",
                    "output_text": raw,
                    "usage": type(
                        "Usage",
                        (),
                        {
                            "input_tokens": 30,
                            "output_tokens": 14,
                            "input_tokens_details": type(
                                "InputDetails", (), {"cached_tokens": 5, "cache_write_tokens": 2}
                            )(),
                            "output_tokens_details": type(
                                "OutputDetails", (), {"reasoning_tokens": 6}
                            )(),
                        },
                    )(),
                },
            )()

    designer = HefestoDesigner(
        client=Client(),
        model="gpt-5.6-luna",
        max_output_tokens=10_000,
        max_request_bytes=90_000,
        store=False,
    )
    designer.respond({"synthetic": True})
    assert observed["max_output_tokens"] == 10_000
    assert observed["store"] is False
    assert designer.last_usage == {
        "input_tokens": 30,
        "output_tokens": 14,
        "cached_input_tokens": 5,
        "cache_write_tokens": 2,
        "reasoning_tokens": 6,
    }
    assert designer.last_response == raw
    assert designer.last_latency_ms is not None


def test_semantic_model_schema_inputs_exclude_ui_presentation_metadata():
    schema = json.loads(Path("config/note-schema.json").read_text(encoding="utf-8"))
    projected = _schema_for_model(schema)
    for canonical_type, model_type in zip(schema["types"], projected["types"], strict=True):
        assert "presentation" in canonical_type
        assert "presentation" not in model_type
        assert model_type["description"] == canonical_type["description"]
        assert "semantic_definition" not in model_type
        for canonical_field, model_field in zip(
            canonical_type["properties"], model_type["properties"], strict=True
        ):
            assert "presentation" in canonical_field
            assert "presentation" not in model_field
            assert model_field["description"] == canonical_field["description"]
            assert "semantic_definition" not in model_field


@pytest.mark.parametrize("include_note_names", [False, True])
def test_forge_first_turn_runs_iris_sql_over_fictional_apartment_table_and_degrades_without_persistence(
    tmp_path, include_note_names
):
    proposal = json.loads(Path("tests/fixtures/forge-live-piso-normalized.json").read_text())
    if include_note_names:
        for index, row in enumerate(proposal["visual_example"]["rows"], start=1):
            row["note_name"] = f"Fictional home {index}"
    type_id, type_name, property_id = "apartment", "Piso", "neighborhood"
    schema = json.loads(Path("config/note-schema.json").read_text(encoding="utf-8"))
    captured = {}
    iris_calls = []

    class SyntheticHefesto:
        def respond(self, context):
            if context["user_message"] == "Explique la surface désélectionnée.":
                assert context["scope"] == {"kind": "create_type", "type_id": type_id}
                pending = context["pending_property_proposals"]
                assert [item["id"] for item in pending] == ["area_m2"]
                assert pending[0]["definition"] == next(
                    item["definition"]
                    for item in proposal["property_proposals"]
                    if item["id"] == "area_m2"
                )
                assert pending[0]["value_type"] == "integer"
                return {
                    **proposal,
                    "outcome": "no_change",
                    "assistant_text": "La surface en m².",
                    "type_proposal": None,
                    "property_proposals": [],
                    "selected_property_ids": [],
                    "filter_examples": [],
                    "analytics_questions": [],
                    "visual_example": None,
                }
            assert context["pending_property_proposals"] == []
            return json.loads(json.dumps(proposal))

    def synthetic_iris(
        question_value,
        atlas_result,
        evidence,
        sqlite_schema,
        _clock,
        column_semantics,
        *,
        interface_language=None,
    ):
        iris_calls.append(question_value)
        captured.update(
            question=question_value,
            atlas=atlas_result,
            evidence=list(evidence),
            schema=list(sqlite_schema),
            column_semantics=list(column_semantics),
            interface_language=interface_language,
        )
        sql = (
            "SELECT forge_note_name AS note, c_2 * 1.0 / NULLIF(c_1, 0) "
            "AS area_per_bedroom FROM forge_example ORDER BY area_per_bedroom DESC"
            if include_note_names
            else "SELECT c_0 AS address, c_2 * 1.0 / NULLIF(c_1, 0) "
            "AS area_per_bedroom FROM forge_example ORDER BY area_per_bedroom DESC"
        )
        return {
            "status": "ready",
            "explanation": "Iris test seam: chart recipe selected from executed synthetic evidence.",
            "sql": sql,
            "chart": {
                "type": "bar",
                "title": question_value,
                "x_column": "note" if include_note_names else "address",
                "value_column": "area_per_bedroom",
                "series_column": None,
                "x_label": "Adresse",
                "value_label": "m² por habitación",
                "unit": "m² por habitación",
            },
        }

    workspace_index_path = tmp_path / "real-workspace-index-must-not-be-read.sqlite3"
    service = InsightsService(
        context_index=ContextIndex(workspace_index_path),
        root_resolver=ConversationRootResolver(tmp_path / "insights-state"),
        atlas_reader=lambda *_args: (_ for _ in ()).throw(
            AssertionError("normal Atlas reader must not be used")
        ),
        iris_interpreter=synthetic_iris,
        clock=lambda: {"date": "2026-12-12", "time": "12:00:00", "timezone": "Europe/Paris"},
    )
    runtime = RuntimeComposition(
        core_execute=lambda *_args: None,
        refresh_indexes=lambda: None,
        notes_service=object(),
        canonical_schema=schema,
        forge_repository=ForgeDraftRepository(tmp_path / "forge-drafts.sqlite3"),
        hefesto_designer=SyntheticHefesto(),
        insights_service=service,
    )
    actor = AuthenticatedActorContext("11111111-1111-4111-8111-111111111111")
    started = runtime.notes(
        "forge_begin", {"draft_id": "first-turn", "scope": {"kind": "create_type"}}, actor
    )
    response = runtime.notes(
        "forge_turn",
        {
            "draft_id": "first-turn",
            "expected_revision": started["revision"],
            "message": f"Créer {type_name}",
            "language": "fr",
        },
        actor,
    )

    preview = response["chart_preview"]
    assert preview["state"] == "ready" and preview["synthetic"] is True
    assert preview["rows"] == (
        [
            ["Fictional home 3", 40.5],
            ["Fictional home 1", 34.0],
            ["Fictional home 2", 30.666666666666668],
        ]
        if include_note_names
        else [
            ["[FICTICIO] Plaza del Olmo 7", 40.5],
            ["[FICTICIO] Calle Limonero 12", 34.0],
            ["[FICTICIO] Avenida del Parque 4", 30.666666666666668],
        ]
    )
    assert preview["depends_on"] == ["address", "bedrooms", "area_m2"]
    assert response["filter_examples"][0]["property_id"] == property_id
    assert response["analytics_questions"]
    assert captured["atlas"] is None
    assert {
        item["property_id"]: item["unit"] for item in captured["column_semantics"] if "unit" in item
    } == {"area_m2": "m²"}
    semantics = {
        item["property_id"]: item for item in captured["column_semantics"] if "property_id" in item
    }
    assert semantics["address"]["sql_alias"] == "c_0"
    assert semantics["area_m2"]["sql_alias"] == "c_2"
    assert semantics["area_m2"]["definition"] == next(
        item["definition"] for item in proposal["property_proposals"] if item["id"] == "area_m2"
    )
    if include_note_names:
        assert captured["column_semantics"][-1] == {
            "sql_alias": "forge_note_name",
            "metadata_field_id": "name",
            "visible_name": "Note name",
            "meaning": "Canonical human-readable identity; independent of the creation-time filename label.",
            "value_type": "string",
            "constraints": {"non_empty": True},
            "provenance": "NoteSchema.metadata_fields[name]",
        }
        assert captured["evidence"][0]["columns"] == [
            "forge_note_name",
            "c_0",
            "c_1",
            "c_2",
        ]
        assert captured["evidence"][0]["rows"] == [
            ["Fictional home 1", "[FICTICIO] Calle Limonero 12", 2, 68],
            ["Fictional home 2", "[FICTICIO] Avenida del Parque 4", 3, 92],
            ["Fictional home 3", "[FICTICIO] Plaza del Olmo 7", 2, 81],
        ]
    else:
        assert captured["evidence"][0]["rows"] == [
            ["[FICTICIO] Calle Limonero 12", 2, 68],
            ["[FICTICIO] Avenida del Parque 4", 3, 92],
            ["[FICTICIO] Plaza del Olmo 7", 2, 81],
        ]
    assert [item["name"] for item in captured["schema"]] == ["forge_example"]
    assert {item["id"] for item in response["draft"]["document"]["types"][-1]["properties"]} == {
        "address",
        "neighborhood",
        "bedrooms",
        "bathrooms",
        "area_m2",
        "listing_url",
        "visits",
    }
    assert not workspace_index_path.exists()
    assert not list((tmp_path / "insights-state").rglob("*.json"))
    initial_history = response["draft"]["history"]
    original_type = response["draft"]["document"]["types"][-1]
    original_area = next(item for item in original_type["properties"] if item["id"] == "area_m2")
    deselected = json.loads(json.dumps(response["draft"]["document"]))
    next(item for item in deselected["types"] if item["id"] == type_id)["properties"] = [
        item
        for item in next(item for item in deselected["types"] if item["id"] == type_id)[
            "properties"
        ]
        if item["id"] != "area_m2"
    ]
    changed = runtime.notes(
        "forge_update",
        {
            "draft_id": "first-turn",
            "expected_revision": response["draft"]["revision"],
            "document": deselected,
        },
        actor,
    )
    reloaded = runtime.notes("forge_load", {"scope": {"kind": "create_type"}}, actor)
    assert reloaded["draft_id"] == "first-turn"
    assert not any(
        item["id"] == "area_m2" for item in reloaded["document"]["types"][-1]["properties"]
    )
    assert reloaded["history"] == initial_history
    followup = runtime.notes(
        "forge_turn",
        {
            "draft_id": "first-turn",
            "expected_revision": reloaded["revision"],
            "message": "Explique la surface désélectionnée.",
            "language": "fr",
        },
        actor,
    )
    assert followup["draft"]["document"] == reloaded["document"]
    reloaded = followup["draft"]
    reselected = json.loads(json.dumps(reloaded["document"]))
    next(item for item in reselected["types"] if item["id"] == type_id)["properties"].append(
        original_area
    )
    selected_again = runtime.notes(
        "forge_update",
        {
            "draft_id": "first-turn",
            "expected_revision": reloaded["revision"],
            "document": reselected,
        },
        actor,
    )
    assert {item["id"] for item in selected_again["document"]["types"][-1]["properties"]} == {
        "address",
        "neighborhood",
        "bedrooms",
        "bathrooms",
        "area_m2",
        "listing_url",
        "visits",
    }
    assert len(iris_calls) == 1
    assert changed["history"] == initial_history

    class FailingIris:
        def __call__(self, *_args):
            raise RuntimeError("synthetic Iris outage")

    service.iris_interpreter = FailingIris()
    second = runtime.notes(
        "forge_begin", {"draft_id": "failure", "scope": {"kind": "create_type"}}, actor
    )
    failed = runtime.notes(
        "forge_turn",
        {
            "draft_id": "failure",
            "expected_revision": second["revision"],
            "message": f"Créer {type_name}",
            "language": "fr",
        },
        actor,
    )
    assert type_name in failed["draft"]["history"][-1]["text"]
    assert failed["draft"]["history"][-1]["chart_preview"]["state"] == "unavailable"


def test_malformed_visual_sample_degrades_preview_without_discarding_the_forge_turn(tmp_path):
    schema = json.loads(Path("config/note-schema.json").read_text(encoding="utf-8"))
    proposal = json.loads(
        Path("tests/fixtures/forge-live-piso-normalized.json").read_text(encoding="utf-8")
    )
    proposal["visual_example"]["rows"][0]["values"].pop()

    class SyntheticHefesto:
        def respond(self, _context):
            return proposal

    class IrisMustNotRun:
        def __init__(self):
            self.calls = 0

        def preview_synthetic(self, *_args, **_kwargs):
            self.calls += 1
            raise AssertionError("Malformed sample data must not reach Iris")

    iris = IrisMustNotRun()
    runtime = RuntimeComposition(
        core_execute=lambda *_args: None,
        refresh_indexes=lambda: None,
        notes_service=object(),
        canonical_schema=schema,
        forge_repository=ForgeDraftRepository(tmp_path / "forge.sqlite3"),
        hefesto_designer=SyntheticHefesto(),
        insights_service=iris,
    )
    actor = AuthenticatedActorContext("11111111-1111-4111-8111-111111111111")
    draft = runtime.notes(
        "forge_begin", {"draft_id": "malformed-chart", "scope": {"kind": "create_type"}}, actor
    )

    turn = runtime.notes(
        "forge_turn",
        {
            "draft_id": "malformed-chart",
            "expected_revision": draft["revision"],
            "message": "Quiero comparar apartamentos ficticios.",
            "language": "es",
        },
        actor,
    )

    apartment = next(
        item for item in turn["draft"]["document"]["types"] if item["id"] == "apartment"
    )
    assistant_entry = turn["draft"]["history"][-1]
    assert len(apartment["properties"]) == 7
    assert assistant_entry["outcome"] == "change"
    assert len(assistant_entry["property_suggestions"]) == 7
    assert assistant_entry["chart_preview"]["state"] == "unavailable"
    assert "chart_preview" in turn
    assert iris.calls == 0


def test_workspace_schema_is_persistent_separate_from_template_and_isolated(tmp_path):
    template = tmp_path / "source-schema.json"
    source = json.loads(Path("config/note-schema.json").read_text(encoding="utf-8"))
    template.write_text(json.dumps(source, ensure_ascii=False), encoding="utf-8")
    state = tmp_path / "state"
    vault_a = tmp_path / "vault-a"
    vault_b = tmp_path / "vault-b"

    first, active_a, workspace_a = _load_workspace_schema(template, state, vault_a)
    first["types"].append(
        {"id": "synthetic_only", "name": "Synthetic", "description": "Temporary."}
    )
    active_a.write_text(json.dumps(first, ensure_ascii=False), encoding="utf-8")
    reopened, active_again, same_workspace = _load_workspace_schema(template, state, vault_a)
    other, active_b, workspace_b = _load_workspace_schema(template, state, vault_b)

    assert active_again == active_a and same_workspace == workspace_a
    assert any(item["id"] == "synthetic_only" for item in reopened["types"])
    assert active_a != template and active_b != template and active_a != active_b
    assert workspace_a != workspace_b
    assert not any(item["id"] == "synthetic_only" for item in other["types"])
    assert json.loads(template.read_text(encoding="utf-8")) == source

    checkout = tmp_path / "checkout"
    checkout.mkdir()
    with pytest.raises(ValueError, match="outside the source checkout"):
        _load_workspace_schema(template, checkout / "state", vault_a, source_root=checkout)
    assert not (checkout / "state").exists()


def test_concurrent_schema_publication_has_one_winner_and_rejects_stale_base(tmp_path):
    schema = json.loads(Path("config/note-schema.json").read_text(encoding="utf-8"))
    schema_path = tmp_path / "active-schema.json"
    schema_path.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
    repository = ForgeDraftRepository(tmp_path / "drafts.sqlite3")
    runtime = RuntimeComposition(
        core_execute=lambda *_args: None,
        refresh_indexes=lambda: None,
        canonical_schema=schema,
        forge_repository=repository,
        canonical_schema_path=schema_path,
        publish_schema_indexes=lambda _candidate: None,
    )
    drafts = []
    for actor, field_id in (("actor-a", "profession_a"), ("actor-b", "profession_b")):
        draft = repository.create(
            "workspace", actor, field_id, schema, {"kind": "create_property", "type_id": "person"}
        )
        candidate = json.loads(json.dumps(schema))
        person = next(item for item in candidate["types"] if item["id"] == "person")
        person["properties"].append(
            {
                "id": field_id,
                "name": field_id,
                "value_type": "string",
                "required": False,
                "filterable": True,
                "description": "A synthetic optional field.",
                "presentation": {"names": {"en": field_id}},
            }
        )
        updated = repository.update("workspace", actor, field_id, draft["revision"], candidate)
        approved = repository.approve("workspace", actor, field_id, updated["revision"])
        drafts.append((actor, field_id, approved["revision"]))

    def publish(item):
        actor, draft_id, revision = item
        try:
            runtime._publish_forge_schema("workspace", actor, draft_id, revision)
            return actor
        except ForgeError:
            return None

    with ThreadPoolExecutor(max_workers=2) as executor:
        winners = list(executor.map(publish, drafts))
    assert sum(winner is not None for winner in winners) == 1
    active = json.loads(schema_path.read_text(encoding="utf-8"))
    assert (
        sum(
            field["id"] in {"profession_a", "profession_b"}
            for field in next(item for item in active["types"] if item["id"] == "person")[
                "properties"
            ]
        )
        == 1
    )


def test_synthetic_hefesto_turn_persists_scoped_draft_then_approves_exact_revision(tmp_path):
    schema = json.loads(Path("config/note-schema.json").read_text(encoding="utf-8"))
    schema_path = tmp_path / "schema.json"
    schema_path.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
    person = next(item for item in schema["types"] if item["id"] == "person")

    class SyntheticHefesto:
        def __init__(self):
            self.contexts = []

        def respond(self, context):
            self.contexts.append(context)
            if len(self.contexts) > 1:
                assert context["user_message"] == "Explique les filtres proposés."
                assert context["scope"] == {
                    "kind": "create_property",
                    "type_id": "person",
                    "property_id": "profession",
                }
                assert context["pending_property_proposals"] == []
                assert len(context["conversation_history"]) == 2
                assert all(set(row) == {"role", "text"} for row in context["conversation_history"])
                assert "property_suggestions" not in json.dumps(context["conversation_history"])
                person_view = context["note_schema"]["types"][2]
                assert any(field["id"] == "profession" for field in person_view["properties"])
                assert "catalog" not in context and "draft_document" not in context
                return {
                    "assistant_text": "Le filtre peut rechercher une profession déclarée.",
                    "explanation": "Le brouillon contient cette propriété filtrable.",
                    "outcome": "no_change",
                    "type_proposal": None,
                    "property_proposals": [],
                    "selected_property_ids": [],
                    "filter_examples": [],
                    "analytics_questions": [],
                    "visual_example": None,
                    "unresolved_decision": "",
                }
            assert context["scope"] == {"kind": "create_property", "type_id": "person"}
            assert "draft_document" not in context and "catalog" not in context
            assert "workspace" not in context
            assert "base_revision" not in context and "draft_revision" not in context
            person_view = context["note_schema"]["types"][2]
            assert "presentation" not in person_view and "name" not in person_view
            assert person_view["description"] == person["description"]
            assert (
                next(field for field in person_view["properties"] if field["id"] == "birth_date")[
                    "description"
                ]
                == next(field for field in person["properties"] if field["id"] == "birth_date")[
                    "description"
                ]
            )
            birth_date_view = next(
                field for field in person_view["properties"] if field["id"] == "birth_date"
            )
            assert "required" not in birth_date_view and "filterable" not in birth_date_view
            assert context["presentation_metadata"]["types"]["person"]["name"] == "Personne"
            assert (
                context["presentation_metadata"]["types"]["person"]["properties"]["birth_date"]
                == "Date de naissance"
            )
            assert "fr" not in context["presentation_metadata"]["types"]["person"]["properties"]
            task_view = next(
                item for item in context["note_schema"]["types"] if item["id"] == "task"
            )
            depends_on = next(
                field for field in task_view["properties"] if field["id"] == "depends_on"
            )
            assert depends_on["constraints"] == {
                "target_types": ["task"],
                "unique_items": True,
            }
            assert any(
                field["id"] == "type" and field.get("description")
                for field in context["note_schema"]["metadata_fields"]
            )
            assert context["active_language"] == "fr"
            assert context["conversation_history"] == []
            capability_text = json.dumps(context["capabilities"], ensure_ascii=False)
            assert "description" not in context["capabilities"]
            assert "relationship_to_user" not in capability_text
            assert "array[note]" in context["capabilities"]["writable_property_value_types"]
            assert {
                "value_type": "array[note]",
                "operators": ["contains"],
            } in context["capabilities"]["filter_operator_rules"]
            return {
                "assistant_text": "Une propriété Profession peut représenter le métier.",
                "explanation": "Le champ exprime une profession connue.",
                "outcome": "change",
                "type_proposal": None,
                "property_proposals": [
                    _property_proposal(
                        "profession",
                        "Profession",
                        "Métier établi.",
                        "Profession connue de la personne.",
                    )
                ],
                "selected_property_ids": [],
                "filter_examples": [],
                "analytics_questions": [],
                "visual_example": None,
                "unresolved_decision": "",
            }

        def translate_presentations(self, context):
            assert context["language"] == "fr"
            assert "existing_names" not in context
            assert "existing_short_meanings" not in context
            return {
                "es": {"name": "Profesión", "short_meaning": "Ocupación conocida."},
                "ca": {"name": "Professió", "short_meaning": "Ocupació coneguda."},
                "en": {"name": "Profession", "short_meaning": "Known occupation."},
            }

    vault_path = tmp_path / "vault"
    note_path = vault_path / "people" / "ada.md"
    note_path.parent.mkdir(parents=True)
    note_path.write_text(
        serialize_note(
            Note(
                {
                    "id": "ada",
                    "name": "Ada",
                    "type": "person",
                    "created_at": "2026-01-01T00:00:00Z",
                    "updated_at": "2026-01-01T00:00:00Z",
                    "created_by": {"human": None, "app": "test"},
                    "updated_by": {"human": None, "app": "test"},
                    "revision": 1,
                    "schema_version": 3,
                    "aliases": [],
                    "tags": [],
                    "profession": "Ingénieure",
                },
                "Travaille sur des systèmes synthétiques.",
            )
        ),
        encoding="utf-8",
    )
    repository = VaultRepository(vault_path)
    index_root = tmp_path / "indexes"
    index_root.mkdir()
    context_path = index_root / "context.sqlite3"
    semantic_path = index_root / "semantic.sqlite3"

    class Embedder:
        model_name = "tests/forge"
        model_version = "1"

        def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
            return [[1.0, float(len(text) % 7)] for text in texts]

        def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
            return self.embed_documents(texts)

    embedder = Embedder()

    def publish_indexes(candidate):
        staging = Path(tempfile.mkdtemp(prefix="forge-index-test-", dir=tmp_path))
        try:
            staged_context = staging / "context.sqlite3"
            staged_semantic = staging / "semantic.sqlite3"
            ContextIndex(staged_context).rebuild(repository, dict(candidate), embedder)
            SemanticEntityIndex(staged_semantic).rebuild(repository, dict(candidate), embedder)
            os.replace(staged_context, context_path)
            os.replace(staged_semantic, semantic_path)
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    context_index = ContextIndex(context_path)
    notes_service = NotesQueryService(repository, schema, context_index)
    designer = SyntheticHefesto()
    runtime = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=notes_service,
        canonical_schema=schema,
        forge_repository=ForgeDraftRepository(tmp_path / "forge.sqlite3"),
        hefesto_designer=designer,
        canonical_schema_path=schema_path,
        publish_schema_indexes=publish_indexes,
    )
    started = runtime.notes(
        "forge_begin",
        {
            "draft_id": "fr-profession",
            "scope": {"kind": "create_property", "type_id": "person"},
        },
    )
    assert started["kind"] == "forge_begin"
    turn = runtime.notes(
        "forge_turn",
        {
            "draft_id": "fr-profession",
            "expected_revision": started["revision"],
            "message": "Ajoute Profession à Personne.",
            "language": "fr",
        },
    )
    assert turn["kind"] == "forge_turn"
    assert turn["explanation"] == "Le champ exprime une profession connue."
    assert turn["draft"]["history"][-2]["text"] == "Ajoute Profession à Personne."
    assert turn["draft"]["history"][-1]["property_suggestions"][0]["proposal_id"]
    followup = runtime.notes(
        "forge_turn",
        {
            "draft_id": "fr-profession",
            "expected_revision": turn["draft"]["revision"],
            "message": "Explique les filtres proposés.",
            "language": "fr",
        },
    )
    translated = runtime.notes(
        "forge_translate",
        {
            "draft_id": "fr-profession",
            "expected_revision": followup["draft"]["revision"],
            "language": "fr",
            "target": {"kind": "property", "type_id": "person", "property_id": "profession"},
        },
    )["draft"]
    localized_profession = translated["document"]["types"][2]["properties"][-1]["presentation"]
    assert localized_profession["names"]["en"] == "Profession"
    assert localized_profession["short_descriptions"]["en"] == "Known occupation."
    approved = runtime.notes(
        "forge_approve",
        {
            "draft_id": "fr-profession",
            "expected_revision": translated["revision"],
        },
    )
    assert approved["approved_revision"] == translated["revision"]
    published = runtime.notes(
        "forge_publish",
        {
            "draft_id": "fr-profession",
            "expected_revision": translated["revision"],
        },
    )
    assert published["published_revision"] == translated["revision"]
    assert "profession" in [
        item["id"]
        for item in next(
            item for item in runtime.canonical_schema["types"] if item["id"] == "person"
        )["properties"]
    ]
    assert (
        json.loads(schema_path.read_text(encoding="utf-8"))["types"][2]["properties"][-1]["id"]
        == "profession"
    )
    disk_reloaded_schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert disk_reloaded_schema == runtime.canonical_schema
    reopened = NotesQueryService(repository, disk_reloaded_schema, ContextIndex(context_path))
    assert [
        item.id
        for item in reopened.query(
            mode="feed", filters=[ContextFilter("profession", "eq", "Ingénieure")]
        ).items
    ] == ["ada"]
    assert next(item for item in reopened.capabilities().fields if item["id"] == "profession")[
        "operators"
    ] == ("eq", "in")
    assert semantic_path.exists()
    assert (
        runtime.notes(
            "forge_publish",
            {
                "draft_id": "fr-profession",
                "expected_revision": translated["revision"],
            },
        )["published_revision"]
        == translated["revision"]
    )
    with pytest.raises(ForgeError, match="stale"):
        runtime.notes(
            "forge_approve",
            {
                "draft_id": "fr-profession",
                "expected_revision": started["revision"],
            },
        )


@pytest.mark.parametrize("outcome", ["no_change", "clarification", "reuse_existing"])
def test_non_mutating_turn_persists_chat_without_schema_change_or_iris(tmp_path, outcome):
    schema = json.loads(Path("config/note-schema.json").read_text(encoding="utf-8"))

    class SyntheticHefesto:
        def respond(self, _context):
            proposal = json.loads(
                Path("tests/fixtures/forge-live-piso-normalized.json").read_text(encoding="utf-8")
            )
            proposal["outcome"] = outcome
            return proposal

    class IrisMustNotRun:
        def preview_synthetic(self, *_args, **_kwargs):
            raise AssertionError("Iris must not run when no schema change is materialized")

    repository = ForgeDraftRepository(tmp_path / "forge.sqlite3")
    runtime = RuntimeComposition(
        core_execute=lambda *_args: None,
        refresh_indexes=lambda: None,
        notes_service=object(),
        canonical_schema=schema,
        forge_repository=repository,
        hefesto_designer=SyntheticHefesto(),
        insights_service=IrisMustNotRun(),
    )
    actor = AuthenticatedActorContext("22222222-2222-4222-8222-222222222222")
    draft = runtime.notes(
        "forge_begin", {"draft_id": "noop", "scope": {"kind": "create_type"}}, actor
    )
    turn = runtime.notes(
        "forge_turn",
        {
            "draft_id": "noop",
            "expected_revision": draft["revision"],
            "message": "Quiero añadir una categoría que quizá ya existe.",
            "language": "es",
        },
        actor,
    )
    assert turn["draft"]["document"] == schema
    assert turn["draft"]["revision"] == draft["revision"] + 1
    assert [entry["role"] for entry in turn["draft"]["history"]] == ["user", "assistant"]
    assert turn["draft"]["history"][-1]["outcome"] == outcome
    assert "chart_preview" not in turn
    with pytest.raises(ForgeError, match="unchanged"):
        runtime.notes(
            "forge_approve",
            {"draft_id": "noop", "expected_revision": turn["draft"]["revision"]},
            actor,
        )


def test_failed_index_publication_restores_temporary_schema_and_indexes(tmp_path):
    schema = json.loads(Path("config/note-schema.json").read_text(encoding="utf-8"))
    schema_path = tmp_path / "schema.json"
    schema_path.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
    repo = ForgeDraftRepository(tmp_path / "forge.sqlite3")
    draft = repo.create(
        "workspace",
        "odyssey-runtime",
        "rollback",
        schema,
        {"kind": "create_property", "type_id": "person"},
    )
    candidate = json.loads(json.dumps(schema))
    next(item for item in candidate["types"] if item["id"] == "person")["properties"].append(
        {
            "id": "profession",
            "value_type": "string",
            "required": False,
            "filterable": True,
            "description": "Profession.",
            "semantic_definition": "Profession.",
            "presentation": {"names": {"en": "Profession"}},
        }
    )
    changed = repo.update("workspace", "odyssey-runtime", "rollback", draft["revision"], candidate)
    approved = repo.approve("workspace", "odyssey-runtime", "rollback", changed["revision"])
    installed = []

    def replace_indexes(value):
        installed.append(value)
        if any(
            field["id"] == "profession"
            for note_type in value["types"]
            for field in note_type["properties"]
        ):
            raise OSError("synthetic index replacement failure")

    runtime = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=object(),
        canonical_schema=schema,
        forge_repository=repo,
        queue_workspace="workspace",
        canonical_schema_path=schema_path,
        publish_schema_indexes=replace_indexes,
    )
    with pytest.raises(ForgeError, match="schema publication failed"):
        runtime.notes(
            "forge_publish",
            {"draft_id": "rollback", "expected_revision": approved["revision"]},
        )
    assert runtime.canonical_schema["types"] == schema["types"]
    assert json.loads(schema_path.read_text(encoding="utf-8")) == schema
    assert installed[-1] is schema
    assert repo.get("workspace", "odyssey-runtime", "rollback")["published_revision"] is None
