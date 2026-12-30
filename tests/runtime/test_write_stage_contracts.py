from __future__ import annotations

import hashlib
import json
from pathlib import Path
from threading import Lock
from types import SimpleNamespace

import pytest

from experiments.semantic_reference_lab import (
    diagnostic_variants,
    gaia,
    luna_v5_log,
    luna_v5_log_live,
    vesta_compact,
)
from experiments.semantic_reference_lab.nova_v34_sequential_properties import OUT, prepared_cases
from odyssey_core.application import ApplicationResult, ApplicationStatus
from odyssey_core.context import ContextIndex
from odyssey_core.contextual import ContextualCandidate, ContextualResolutionRequest
from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.notes import Note, serialize_note
from odyssey_core.resolution import ExistingEntityOutcome
from odyssey_core.storage import VaultRepository
from odyssey_core.write_pipeline import PreparedWriteUnit, SequentialWritePlanner
from odyssey_runtime import composition, write_stages
from odyssey_runtime.delivery_results import LocalDeliveryResultStore
from odyssey_runtime.write_stages import (
    _atlas_state,
    _nova_facts_kronos_payload,
    _nova_facts_payload,
    _vesta_kronos_payload,
    _vesta_payload,
)

ROOT = Path(__file__).resolve().parents[2]
_TEST_SCHEMA = json.loads(
    (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
)


def test_sequential_product_pipeline_uses_native_sdk_without_lab_guard(monkeypatch) -> None:
    calls = []
    client = object()
    monkeypatch.setenv("ODYSSEY_WRITE_PIPELINE", "sequential")
    monkeypatch.delenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", raising=False)
    monkeypatch.setattr("openai.OpenAI", lambda **kwargs: calls.append(kwargs) or client)
    monkeypatch.setattr(
        write_stages.first_luna_live,
        "_provider_client",
        lambda: (_ for _ in ()).throw(AssertionError("lab guard must not be used")),
    )

    adapter = write_stages.GuardedWriteStageAdapters(
        schema={},
        repository=None,
        semantic_index=None,
        embedder=None,
        actor=None,
        self_binding_repository=None,
    )

    assert adapter.client is client
    assert calls == [{"max_retries": 0}]


def test_prepared_write_unit_is_a_pre_atlas_semantic_value_without_note_state() -> None:
    prepared = PreparedWriteUnit(
        operation="WRITE",
        unit_index=0,
        unit={"fact": "Ada conoce Noa."},
        message="Ada conoce Noa.",
        hermes={"references": [{"mention": "Ada"}], "explanation": "Refs."},
        atenea={"classifications": [], "explanation": "Type evidence."},
        temporal={"expressions": [], "explanation": "No temporal expression."},
    )

    assert prepared.operation == "WRITE"
    assert prepared.hermes["references"][0]["mention"] == "Ada"
    assert set(prepared.__dataclass_fields__) == {
        "operation",
        "unit_index",
        "unit",
        "message",
        "hermes",
        "atenea",
        "temporal",
        "polaris",
        "nova",
        "vesta",
    }


def _sha(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _prepared_case(case_id: str, tmp_path: Path):
    case = prepared_cases()[case_id]
    full_schema = json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())
    schema = {**case["schema"], "metadata_fields": full_schema["metadata_fields"]}
    repository = VaultRepository(tmp_path)
    fixtures_by_name = {
        entity["name"].casefold(): entity for entity in case["fixture_entities"].values()
    }
    for entity in case["fixture_entities"].values():
        if entity["type"] not in {row["id"] for row in schema["types"]}:
            continue
        repository.create_text(f"{entity['id']}.md", serialize_note(Note(entity["metadata"], "")))
    bindings = []
    for row in case["bindings"]:
        binding = dict(row)
        if binding["state"] in {"existing", "self"}:
            binding["stable_id"] = fixtures_by_name[binding["name"].casefold()]["id"]
        bindings.append(binding)
    return case, schema, repository, bindings


def _prepared_n02(tmp_path: Path):
    return _prepared_case("N02", tmp_path)


def _synthetic_resolved_case(tmp_path: Path, message: str = "Ada knows Noa."):
    """Use explicit local identities for current adapter contracts, independent of lab receipts."""
    schema = _TEST_SCHEMA
    repository = VaultRepository(tmp_path)
    references = []
    bindings = []
    for index, (stable_id, name) in enumerate((("ada", "Ada"), ("noa", "Noa"))):
        metadata = {
            "id": stable_id,
            "name": name,
            "type": "person",
            "created_at": "2026-12-09T10:00:00Z",
            "updated_at": "2026-12-09T10:00:00Z",
            "created_by": {"human": None, "app": "test"},
            "updated_by": {"human": None, "app": "test"},
            "revision": 1,
            "schema_version": 3,
            "aliases": [],
            "tags": [],
        }
        repository.create_text(f"{stable_id}.md", serialize_note(Note(metadata, "")))
        references.append(
            {
                "mention": name,
                "description": f"the named person {name}",
                "self_claim": None,
                "cardinality": "single",
            }
        )
        bindings.append(
            {
                "ref": f"r{index}",
                "state": "existing",
                "type": "person",
                "mention": name,
                "name": name,
                "stable_id": stable_id,
                "candidate_types": ["person"],
            }
        )
    case = {
        "message": message,
        "luna": {
            "proposition": message,
            "references": references,
            "explanation": "Two individually named synthetic people.",
        },
    }
    return case, schema, repository, bindings


def _use_synthetic_stage_prompts(monkeypatch, tmp_path: Path) -> None:
    """Keep payload-builder tests independent of ignored live-experiment prompt receipts."""
    for name in ("_NOVA_FIRST_ENTITY_PROMPT", "_VESTA_EXPLANATION_PROMPT"):
        path = tmp_path / f"{name.removeprefix('_').lower()}.txt"
        path.write_text("Synthetic prompt fixture for payload construction only.", encoding="utf-8")
        monkeypatch.setattr(write_stages, name, path)


@pytest.mark.historical_experiment
def test_frozen_write_stage_payloads_match_validated_nova_vesta_contracts(tmp_path: Path) -> None:
    case, schema, repository, bindings = _prepared_n02(tmp_path)
    facts_source = next(
        row
        for row in map(json.loads, (OUT / "vesta-facts-source.jsonl").read_text().splitlines())
        if row["case_id"] == "N02"
    )
    facts = facts_source["parsed_json"]
    nova = _nova_facts_payload(case["luna"], bindings, (), case["message"], schema, repository)
    assert nova["instructions"] == write_stages._NOVA_FIRST_ENTITY_PROMPT.read_text()
    assert "occurred_at" not in json.loads(nova["input"])["interpretation"]
    assert set(nova["text"]["format"]["schema"]["properties"]) == {
        "fact",
        "clarification",
        "calendar_date",
        "explanation",
    }
    assert (nova["model"], nova["reasoning"], nova["store"], nova["max_output_tokens"]) == (
        "gpt-5.6-luna",
        {"effort": "low"},
        False,
        1400,
    )

    vesta = _vesta_payload(case["luna"], bindings, (), facts, case["message"], schema, repository)
    assert vesta["instructions"] == write_stages._VESTA_EXPLANATION_PROMPT.read_text()
    assert json.loads(vesta["input"])["nova_facts"] == {
        "fact": facts.get("fact"),
        "clarification": facts.get("clarification"),
    }
    assert set(vesta["text"]["format"]["schema"]["properties"]) == {
        "properties",
        "explanation",
    }
    assert (vesta["model"], vesta["reasoning"], vesta["store"], vesta["max_output_tokens"]) == (
        "gpt-5.6-luna",
        {"effort": "low"},
        False,
        1400,
    )


def test_new_global_stage_adapters_build_and_consume_offline_contract_payloads(
    tmp_path: Path, monkeypatch
) -> None:
    _use_synthetic_stage_prompts(monkeypatch, tmp_path)
    case, schema, repository, bindings = _synthetic_resolved_case(tmp_path)
    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapter.schema = schema
    adapter.repository = repository
    adapter.last_usage = None
    calls = []

    def fake_call(stage, payload):
        calls.append((stage, payload))
        output = {
            "atom": {
                "units": [{"fact": "Ada knows Noa.", "instructions": ["Keep it concise."]}],
                "explanation": "One unit.",
            },
            "orfeo": {
                "operations": [
                    {
                        "operation": "WRITE",
                        "unit_index": 0,
                        "depends_on": [],
                        "requires_prior_result": False,
                    }
                ],
                "explanation": "Write.",
            },
            "polaris": {
                "destination": "r0",
                "calendar_date": None,
                "explanation": "First bound entity.",
            },
            "nova_facts": {
                "fact": {"text": "Ada knows Noa."},
                "clarification": None,
                "explanation": "Faithful.",
            },
        }[stage]
        return SimpleNamespace(output_text=json.dumps(output), usage=None)

    adapter._call = fake_call
    atom = adapter.atom(case["message"], ())
    orfeo = adapter.orfeo(case["message"], atom)
    polaris = adapter.polaris(atom["units"][0], case["luna"], bindings, None)
    nova = adapter.nova_facts_resolved(
        case["luna"],
        bindings,
        (),
        case["message"],
        atom["units"][0],
        None,
        polaris,
    )

    assert [stage for stage, _ in calls] == ["atom", "orfeo", "polaris", "nova_facts"]
    assert atom["units"][0]["fact"] == "Ada knows Noa."
    assert orfeo["operations"][0]["operation"] == "WRITE"
    orfeo_schema = calls[1][1]["text"]["format"]["schema"]
    assert set(orfeo_schema["properties"]) == {"operations", "explanation"}
    assert set(orfeo_schema["properties"]["operations"]["items"]["properties"]) == {
        "operation",
        "unit_index",
        "depends_on",
        "requires_prior_result",
        "visualization_question",
    }
    assert polaris["destination"] == "r0"
    nova_payload = calls[-1][1]
    nova_input = json.loads(nova_payload["input"])
    nova_schema = nova_payload["text"]["format"]["schema"]
    assert "resolved_destination" not in nova_input
    assert nova_input["provisional_destination"] == polaris
    assert "destination" not in nova_schema["properties"]["fact"]["properties"]
    assert "calendar_date" not in nova_schema["properties"]
    assert nova_input["fact"] == "Ada knows Noa."
    assert nova_input["instructions"] == ["Keep it concise."]
    assert "atom_unit" not in nova_input and "message" not in nova_input
    assert nova["fact"] == {"text": "Ada knows Noa."}


def test_pre_atlas_vesta_nova_and_atlas_share_provisional_evidence_without_note_state(
    monkeypatch,
    tmp_path: Path,
) -> None:
    _use_synthetic_stage_prompts(monkeypatch, tmp_path)
    case, schema, repository, _bindings = _synthetic_resolved_case(tmp_path)
    person = next(row for row in schema["types"] if row["id"] == "person")
    person["properties"].append(
        {
            "id": "category",
            "value_type": "string",
            "required": False,
            "description": "Synthetic category",
            "constraints": {"enum": ["research", "personal"]},
        }
    )
    person["properties"].append(
        {
            "id": "related",
            "value_type": "array[note]",
            "required": False,
            "description": "Related people",
            "constraints": {"target_types": ["person"], "unique_items": True},
        }
    )
    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapter.schema = schema
    adapter.repository = repository
    adapter.last_usage = None
    adapter.actor = None
    adapter.self_binding_repository = None
    adapter.semantic_index = object()
    adapter.embedder = object()
    adapter.contextual_reasoner = SimpleNamespace(last_usage=None)
    adapter.diagnostic_trace = None
    observed = []

    def fake_call(stage, payload):
        observed.append((stage, payload))
        output = {
            "vesta_properties": {
                "search_criteria": [],
                "properties": [],
                "explanation": "No property value asserted.",
            },
            "nova_facts": {
                "fact": {"text": "Ada knows {r1|Noa}."},
                "clarification": None,
                "explanation": "Preserves the assertion.",
            },
        }[stage]
        return SimpleNamespace(output_text=json.dumps(output), usage=None)

    adapter._call = fake_call
    hermes = {**case["luna"], "explanation": "Two entities."}
    atenea = {
        "classifications": [
            {"reference_index": 0, "types": ["person"]},
            {"reference_index": 1, "types": ["person"]},
        ],
        "explanation": "Both references may be people.",
    }
    unit = {"fact": case["message"], "instructions": ["Keep it concise."]}
    vesta = adapter.vesta_prepared(hermes, unit, atenea, case["message"], None, "WRITE")
    destination = {
        "destination": "calendar",
        "calendar_date": "2026-11-13",
        "explanation": "Occurrence day.",
    }
    nova = adapter.nova_facts_prepared(hermes, unit, None, destination)
    assert vesta["search_criteria"] == []
    assert nova["fact"]["text"] == "Ada knows {r1|Noa}."
    vesta_input = json.loads(observed[0][1]["input"])
    nova_input = json.loads(observed[1][1]["input"])
    assert vesta_input["operation"] == "WRITE"
    vesta_person = next(row for row in vesta_input["note_schema"] if row["id"] == "person")
    assert next(prop for prop in vesta_person["properties"] if prop["id"] == "category")[
        "constraints"
    ]["enum"] == ["research", "personal"]
    assert (
        next(prop for prop in vesta_person["properties"] if prop["id"] == "related")["value_type"]
        == "array[note]"
    )
    assert vesta_input["fact"] == unit["fact"]
    assert vesta_input["instructions"] == unit["instructions"]
    vesta_result_schema = observed[0][1]["text"]["format"]["schema"]
    category_item = next(
        item
        for item in vesta_result_schema["properties"]["properties"]["items"]["anyOf"]
        if item["properties"]["field"].get("enum") == ["category"]
    )
    assert {"type": "string", "enum": ["research", "personal"]} in category_item["properties"][
        "value"
    ]["anyOf"]
    related_item = next(
        item
        for item in vesta_result_schema["properties"]["properties"]["items"]["anyOf"]
        if item["properties"]["field"].get("enum") == ["related"]
        and "add_member" in item["properties"]["op"].get("enum", [])
    )
    assert related_item["properties"]["op"]["enum"] == ["add_member", "remove_member"]
    assert related_item["properties"]["value"] == {"type": "string", "enum": ["r0", "r1"]}
    assert set(vesta_input) == {
        "operation",
        "fact",
        "instructions",
        "references",
        "note_schema",
        "metadata_fields",
        "temporal_interpretation",
    }
    assert vesta_input["metadata_fields"] == [
        row for row in schema["metadata_fields"] if row.get("filterable") is True
    ]
    output_properties = observed[0][1]["text"]["format"]["schema"]["properties"]
    search_items = output_properties["search_criteria"]["items"]["anyOf"]
    write_items = output_properties["properties"]["items"]["anyOf"]
    assert all("created_at" in item["properties"]["field"]["enum"] for item in search_items)
    assert all("updated_at" in item["properties"]["field"]["enum"] for item in search_items)
    assert all(
        "gte" in item["properties"]["operator"]["enum"]
        and "lt" in item["properties"]["operator"]["enum"]
        for item in search_items
    )
    assert all(
        not {"created_at", "updated_at", "type", "tags", "aliases"}.intersection(
            item["properties"]["field"]["enum"]
        )
        for item in write_items
    )
    assert "resolved_bindings" not in vesta_input and "current_properties" not in vesta_input
    assert "stable_id" not in json.dumps(vesta_input)
    assert "resolved_destination" not in nova_input and "stable_id" not in json.dumps(nova_input)
    assert nova_input["provisional_destination"] == destination
    assert nova_input["provisional_references"] == [
        {
            "ref": f"r{i}",
            "mention": row.get("mention"),
            "description": row.get("description"),
            "state": "provisional",
            "name": row.get("mention"),
            "self_claim": row.get("self_claim"),
        }
        for i, row in enumerate(hermes["references"])
    ]
    self_evidence = "The authenticated speaker is the actor."
    self_hermes = {
        **hermes,
        "references": [
            {**hermes["references"][0], "self_claim": self_evidence},
            *hermes["references"][1:],
        ],
    }
    adapter.nova_facts_prepared(self_hermes, unit, None, destination)
    assert (
        json.loads(observed[-1][1]["input"])["provisional_references"][0]["self_claim"]
        == self_evidence
    )
    assert nova_input["fact"] == unit["fact"]
    assert nova_input["instructions"] == unit["instructions"]
    assert "atom_unit" not in nova_input and "message" not in nova_input
    assert "explanation" in observed[0][1]["text"]["format"]["schema"]["required"]
    assert "explanation" in observed[1][1]["text"]["format"]["schema"]["required"]

    captured = {}

    class Prepared:
        bindings = ()

    def fake_prepare(message, luna, refs, **kwargs):
        captured.update(kwargs)
        return Prepared()

    monkeypatch.setattr(write_stages, "_prepare_atlas", fake_prepare)
    adapter.atlas_prepared(
        hermes,
        case["message"],
        atenea,
        [{"target_ref": "r0", "field": "profesion", "operator": "eq", "value": "docente"}],
        "Original user wording.",
        {
            "expressions": [{"meaning": "yesterday", "normalized": "2026-11-13"}],
            "explanation": "Temporal context.",
        },
    )
    assert captured["temporal_interpretation"] == {
        "expressions": [{"meaning": "yesterday", "normalized": "2026-11-13"}],
        "explanation": "Temporal context.",
    }
    assert captured["search_criteria"][0]["value"] == "docente"
    assert captured["original_message"] == "Original user wording."

    # An abstention is evidence for Vesta, not permission to synthesize its answer.
    for classifications in ([], [{"reference_index": 0, "types": ["person"]}]):
        adapter.vesta_prepared(
            hermes, unit, {"classifications": classifications}, case["message"], None, "WRITE"
        )
        stage, payload = observed[-1]
        assert stage == "vesta_properties"
        data = json.loads(payload["input"])
        assert data["references"][1]["candidate_types"] == []
        assert {t["id"] for t in data["note_schema"]} == {
            t["id"] for t in schema["types"] if not t.get("managed_by")
        }
        assert any(
            item["properties"]["target_ref"]["enum"] == ["r1"]
            for item in payload["text"]["format"]["schema"]["properties"]["properties"]["items"][
                "anyOf"
            ]
        )

    adapter.vesta_prepared(
        hermes,
        {"fact": None, "instructions": []},
        atenea,
        "What is Ada's profession?",
        None,
        "READ",
    )
    data = json.loads(observed[-1][1]["input"])
    assert data["operation"] == "READ" and data["fact"] is None
    assert data["question"] == "What is Ada's profession?"
    adapter.vesta_prepared(
        hermes,
        {"fact": None, "instructions": ["Create an empty note."]},
        atenea,
        "Create an empty note for Ada.",
        None,
        "WRITE",
    )
    data = json.loads(observed[-1][1]["input"])
    assert data["operation"] == "WRITE" and data["request"] == "Create an empty note for Ada."
    assert data["instructions"] == ["Create an empty note."]


def test_nova_receives_confirmed_individual_owners_for_distributive_collection(
    monkeypatch, tmp_path: Path
) -> None:
    _use_synthetic_stage_prompts(monkeypatch, tmp_path)
    case, schema, repository, _ = _synthetic_resolved_case(tmp_path)
    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapter.schema, adapter.repository = schema, repository
    adapter.last_usage = adapter.actor = adapter.self_binding_repository = None
    observed = []

    def fake_call(stage, payload):
        observed.append(payload)
        return SimpleNamespace(
            output_text=json.dumps(
                {
                    "fact": {"text": "A fact."},
                    "owner_facts": [],
                    "clarification": None,
                    "explanation": "Prepared.",
                }
            ),
            usage=None,
        )

    adapter._call = fake_call
    hermes = {
        "references": [
            {"mention": "my children", "description": None},
            {"mention": "the school", "description": None},
        ]
    }
    bindings = (
        {
            "ref": "r0",
            "state": "collection",
            "mention": "my children",
            "members": [
                {"stable_id": "bruno", "name": "Bruno", "type": "person"},
                {"stable_id": "chloe", "name": "Chloe", "type": "person"},
            ],
        },
    )
    adapter.nova_facts_prepared(
        hermes,
        {"fact": "Both are teachers.", "instructions": []},
        None,
        {"destination": "r0", "calendar_date": None},
        bindings,
    )
    payload = observed[0]
    value = json.loads(payload["input"])
    assert value["fact_owners"] == [
        {"ref": "r2", "name": "Bruno", "type": "person"},
        {"ref": "r3", "name": "Chloe", "type": "person"},
    ]
    assert {row["ref"] for row in value["resolved_references"]} >= {"r2", "r3"}
    assert "owner_facts" in payload["text"]["format"]["schema"]["required"]
    multi_hermes = {
        "references": [
            {"mention": "Ada", "description": None},
            {"mention": "Noa", "description": None},
        ]
    }
    multi_bindings = (
        {
            "ref": "r0",
            "state": "existing",
            "stable_id": "ada",
            "type": "person",
            "mention": "Ada",
            "name": "Ada",
        },
        {
            "ref": "r1",
            "state": "existing",
            "stable_id": "noa",
            "type": "person",
            "mention": "Noa",
            "name": "Noa",
        },
    )
    adapter.nova_facts_prepared(
        multi_hermes,
        {"fact": "Ada and Noa each teach.", "instructions": []},
        None,
        {"destination": "r0", "additional_destinations": ["r1"]},
        multi_bindings,
    )
    assert json.loads(observed[-1]["input"])["fact_owners"] == [
        {"ref": "r0", "name": "Ada", "type": "person"},
        {"ref": "r1", "name": "Noa", "type": "person"},
    ]


def test_frozen_first_entity_prompt_keeps_reference_marker_wording() -> None:
    """Keep the old ignored experiment-prompt expectation visible in the historical gate."""
    assert "{rN|visible text}" in write_stages._NOVA_FIRST_ENTITY_PROMPT.read_text(encoding="utf-8")


def test_vesta_prepared_schema_accepts_note_schema_string_arrays_and_remove_null(
    tmp_path: Path,
) -> None:
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    repository = VaultRepository(tmp_path)
    (tmp_path / "people").mkdir()
    actor_id = "synthetic-self"
    actor_meta = {
        "id": actor_id,
        "name": "Alex Test",
        "type": "person",
        "aliases": [],
        "tags": [],
        "created_at": "2026-11-14T11:00:00+01:00",
        "updated_at": "2026-11-14T11:00:00+01:00",
        "created_by": {"app": "mvp-synthetic-fixture", "human": None},
        "updated_by": {"app": "mvp-synthetic-fixture", "human": None},
        "revision": 1,
        "schema_version": schema["schema_version"],
    }
    repository.create_text("people/alex-test.md", serialize_note(Note(actor_meta, "")))
    hermes = {
        "proposition": "Mi padre se llama Juan.",
        "references": [
            {"mention": "Mi", "description": "Mi", "self_claim": "Mi"},
            {"mention": "Mi padre", "description": "Mi padre se llama Juan", "self_claim": None},
        ],
    }
    atenea = {
        "classifications": [
            {"reference_index": 0, "types": ["person"]},
            {"reference_index": 1, "types": ["person"]},
        ]
    }
    resolved_bindings = [
        {
            "ref": "r0",
            "state": "self",
            "type": "person",
            "name": "Alex Test",
            "stable_id": actor_id,
        },
        {"ref": "r1", "state": "new", "type": "person", "name": "Juan"},
    ]
    expected = {
        "properties": [
            {
                "target_ref": "r1",
                "field": "relationship_to_user",
                "op": "set",
                "value": ["padre"],
            }
        ],
        "explanation": "The declared property accepts a string array.",
    }
    captured = {}
    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapter.schema = schema
    adapter.repository = repository
    adapter.last_usage = None

    def fake_call(stage, payload):
        captured.update(stage=stage, payload=payload)
        return SimpleNamespace(output_text=json.dumps(expected), usage=None)

    adapter._call = fake_call
    output = adapter.vesta_prepared(
        hermes,
        {"fact": "Mi padre se llama Juan.", "instructions": []},
        atenea,
        "Mi padre se llama Juan.",
        {"expressions": []},
        "WRITE",
        resolved_bindings,
    )

    assert captured["stage"] == "vesta_properties"
    assert captured["payload"]["reasoning"] == {"effort": "medium"}
    output_schema = captured["payload"]["text"]["format"]["schema"]
    property_items = output_schema["properties"]["properties"]["items"]["anyOf"]
    relationship_item = next(
        row
        for row in property_items
        if row["properties"]["target_ref"]["enum"] == ["r1"]
        and row["properties"]["field"]["enum"] == ["relationship_to_user"]
    )
    value_schema = relationship_item["properties"]["value"]
    assert {"type": "array", "items": {"type": "string"}} in value_schema["anyOf"]
    assert {"type": "null"} in value_schema["anyOf"]
    assert relationship_item["properties"]["op"]["enum"] == ["set", "remove"]
    assert output == expected


def test_hermes_provider_uses_references_schema_and_keeps_self_identity_separate() -> None:
    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapter.last_usage = None
    observed = {}

    def fake_call(stage, payload):
        observed.update(payload)
        return SimpleNamespace(
            output_text=json.dumps(
                {
                    "references": [
                        {
                            "mention": "I",
                            "description": "the authenticated user",
                            "self_claim": "speaker",
                            "cardinality": "single",
                        },
                        {
                            "mention": "Ada",
                            "description": "a person",
                            "self_claim": None,
                            "cardinality": "single",
                        },
                    ],
                    "explanation": "Separate participant identities.",
                }
            ),
            usage=None,
        )

    adapter._call = fake_call
    result = adapter.luna(
        "I met Ada.", (), {"date": "2026-11-30", "time": "12:00:00", "timezone": "Europe/Paris"}
    )

    schema = observed["text"]["format"]["schema"]
    expected_schema = json.loads(
        (ROOT / "odyssey_runtime/hermes-references-schema-d2.json").read_text()
    )
    assert schema == expected_schema
    assert set(schema["properties"]) == {"references", "explanation"}
    assert schema["required"] == ["references", "explanation"]
    reference_schema = schema["properties"]["references"]["items"]
    assert reference_schema["properties"]["cardinality"]["enum"] == ["single", "set"]
    assert "cardinality" in reference_schema["required"]
    assert all(row["cardinality"] == "single" for row in result["references"])
    assert "Cardinality reflects the intended scope of each referent" in observed["instructions"]
    assert (
        observed["instructions"]
        == (ROOT / "odyssey_runtime/prompts/hermes-d2-cardinality.txt").read_text()
    )
    assert "SELF" in observed["instructions"]
    assert "proposition" not in result


@pytest.mark.historical_experiment
def test_all_37_eligible_frozen_pairs_keep_nova_vesta_payload_parity(tmp_path: Path) -> None:
    """Dynamic bindings/schema must render the validated prompt contracts for every pair."""
    facts_rows = {
        row["case_id"]: row
        for row in map(json.loads, (OUT / "vesta-facts-source.jsonl").read_text().splitlines())
    }
    properties = vesta_compact.prepared()
    for case_id, case in prepared_cases().items():
        facts_row = facts_rows[case_id]
        if facts_row["parsed_json"].get("clarification") is not None:
            assert case_id not in properties
            continue
        assert case_id in properties
        vault_path = tmp_path / case_id
        vault_path.mkdir()
        schema = {**case["schema"], "metadata_fields": _TEST_SCHEMA["metadata_fields"]}
        repository = VaultRepository(vault_path)
        fixtures_by_name = {
            str(entity["name"]).casefold(): entity for entity in case["fixture_entities"].values()
        }
        for entity in case["fixture_entities"].values():
            if entity["type"] not in {row["id"] for row in schema["types"]}:
                continue
            (vault_path / entity["type"]).mkdir(exist_ok=True)
            repository.create_text(
                f"{entity['type']}/{entity['id']}.md",
                serialize_note(Note(entity["metadata"], "")),
            )
        bindings = []
        for original in case["bindings"]:
            binding = dict(original)
            if binding["state"] in {"existing", "self"}:
                binding["stable_id"] = fixtures_by_name[binding["name"].casefold()]["id"]
            bindings.append(binding)

        facts_payload = _nova_facts_payload(
            case["luna"],
            bindings,
            json.loads(case["payload_facts"]["input"]).get("unbound_mentions", ()),
            case["message"],
            schema,
            repository,
        )
        properties_payload = _vesta_payload(
            case["luna"],
            bindings,
            json.loads(case["payload_facts"]["input"]).get("unbound_mentions", ()),
            facts_row["parsed_json"],
            case["message"],
            schema,
            repository,
        )
        assert (
            facts_payload["instructions"] == write_stages._NOVA_FIRST_ENTITY_PROMPT.read_text()
        ), case_id
        assert facts_payload["model"] == "gpt-5.6-luna" and facts_payload["reasoning"] == {
            "effort": "low"
        }, case_id
        assert facts_payload["store"] is False and facts_payload["max_output_tokens"] == 1400, (
            case_id
        )
        assert "occurred_at" not in json.loads(facts_payload["input"])["interpretation"], case_id
        assert set(facts_payload["text"]["format"]["schema"]["properties"]) == {
            "fact",
            "clarification",
            "calendar_date",
            "explanation",
        }, case_id
        assert (
            properties_payload["instructions"] == write_stages._VESTA_EXPLANATION_PROMPT.read_text()
        ), case_id
        assert properties_payload["model"] == "gpt-5.6-luna" and properties_payload[
            "reasoning"
        ] == {"effort": "low"}, case_id
        assert (
            properties_payload["store"] is False and properties_payload["max_output_tokens"] == 1400
        ), case_id
        assert "explanation" in properties_payload["text"]["format"]["schema"]["properties"], (
            case_id
        )


def test_kronos_successor_payloads_keep_temporal_result_separate_and_omit_luna_date(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _use_synthetic_stage_prompts(monkeypatch, tmp_path)
    case, schema, repository, bindings = _synthetic_resolved_case(tmp_path)
    temporal = {
        "expressions": [{"meaning": "on January 11", "normalized": {"start": "2025-01-11"}}],
        "explanation": "A synthetic date was normalized.",
    }
    facts = {"fact": {"destination": "calendar", "text": "Ada met Noa."}, "clarification": None}
    facts["calendar_date"] = "2025-01-11"
    nova = _nova_facts_kronos_payload(
        case["luna"],
        bindings,
        (),
        case["message"],
        schema,
        repository,
        temporal,
    )
    nova_input = json.loads(nova["input"])
    assert nova_input["message"] == case["message"]
    assert nova_input["temporal_interpretation"] == temporal
    assert "occurred_at" not in nova_input["interpretation"]
    assert "resolved_occurrence_date" not in nova_input["interpretation"]
    assert set(nova["text"]["format"]["schema"]["properties"]) == {
        "fact",
        "clarification",
        "calendar_date",
        "explanation",
    }

    vesta = _vesta_kronos_payload(
        case["luna"],
        bindings,
        (),
        facts,
        case["message"],
        schema,
        repository,
        temporal,
    )
    vesta_input = json.loads(vesta["input"])
    assert vesta_input["temporal_interpretation"] == temporal
    assert "resolved_occurrence_date" not in vesta_input["interpretation"]
    assert vesta_input["nova_facts"]["calendar_date"] == "2025-01-11"
    assert set(vesta["text"]["format"]["schema"]["properties"]) == {
        "properties",
        "explanation",
    }
    expected_runtime = ("gpt-5.6-luna", {"effort": "low"}, False, 1400)
    assert (
        nova["model"],
        nova["reasoning"],
        nova["store"],
        nova["max_output_tokens"],
    ) == expected_runtime
    assert (
        vesta["model"],
        vesta["reasoning"],
        vesta["store"],
        vesta["max_output_tokens"],
    ) == expected_runtime


def test_kronos_adapter_accepts_consumer_outputs_without_diagnostic_explanation(
    tmp_path: Path,
    monkeypatch,
) -> None:
    _use_synthetic_stage_prompts(monkeypatch, tmp_path)
    case, schema, repository, bindings = _synthetic_resolved_case(tmp_path)
    temporal = {"expressions": [], "explanation": "No temporal expression in the synthetic input."}
    facts_output = {
        "fact": {"destination": "calendar", "text": "El {r0|Acuerdo Lirio} se firmó."},
        "clarification": None,
        "calendar_date": "2024-06-12",
    }
    properties_output = {
        "properties": [
            {"target_ref": "r0", "field": "fecha_firma", "op": "set", "value": "2024-06-12"}
        ]
    }
    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapter.schema = schema
    adapter.repository = repository
    adapter.last_usage = None
    received = []
    responses = iter((facts_output, properties_output))

    def call(stage, payload):
        received.append((stage, payload))
        return SimpleNamespace(
            output_text=json.dumps(next(responses), ensure_ascii=False), usage=None
        )

    adapter._call = call
    nova_result = adapter.nova_facts_kronos(
        case["luna"],
        bindings,
        (),
        case["message"],
        temporal,
    )
    vesta_result = adapter.vesta_properties_kronos(
        case["luna"],
        bindings,
        (),
        nova_result,
        case["message"],
        temporal,
    )
    assert nova_result == facts_output
    assert vesta_result == properties_output
    assert [stage for stage, _ in received] == ["nova_facts", "vesta_properties"]


@pytest.mark.historical_experiment
def test_all_frozen_nova_41_and_vesta_37_payloads_inject_only_existing_kronos_results(
    tmp_path: Path,
) -> None:
    kronos_rows = {
        row["case_id"]: row["parsed_json"]
        for row in map(
            json.loads,
            (ROOT / "docs/experiments/results/kronos-compact-20261129/responses.jsonl")
            .read_text(encoding="utf-8")
            .splitlines(),
        )
    }
    facts_rows = {
        row["case_id"]: row
        for row in map(
            json.loads, (OUT / "vesta-facts-source.jsonl").read_text(encoding="utf-8").splitlines()
        )
    }
    vesta_rows = {}
    for path in sorted(vesta_compact.OUT.glob("vesta-compact-*.jsonl")):
        if path.name.endswith("preflight.jsonl"):
            continue
        for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
            assert row["case_id"] not in vesta_rows
            vesta_rows[row["case_id"]] = row

    cases = prepared_cases()
    baseline_vesta_payloads = vesta_compact.prepared()
    nova_payload_count = 0
    vesta_payload_count = 0
    called_with_empty_temporal_result = False
    for case_id, case in cases.items():
        vault_path = tmp_path / case_id
        vault_path.mkdir()
        schema = {**case["schema"], "metadata_fields": _TEST_SCHEMA["metadata_fields"]}
        repository = VaultRepository(vault_path)
        fixture_by_name = {
            str(entity["name"]).casefold(): entity for entity in case["fixture_entities"].values()
        }
        for entity in case["fixture_entities"].values():
            if entity["type"] not in {row["id"] for row in schema["types"]}:
                continue
            repository.create_text(
                f"{entity['id']}.md",
                serialize_note(Note(entity["metadata"], "")),
            )
        bindings = []
        for original in case["bindings"]:
            binding = dict(original)
            if binding["state"] in {"existing", "self"}:
                binding["stable_id"] = fixture_by_name[binding["name"].casefold()]["id"]
            bindings.append(binding)

        facts_input = json.loads(case["payload_facts"]["input"])
        temporal = kronos_rows.get(case_id)
        nova_payload = _nova_facts_kronos_payload(
            case["luna"],
            bindings,
            facts_input.get("unbound_mentions", ()),
            case["message"],
            schema,
            repository,
            temporal,
        )
        nova_input = json.loads(nova_payload["input"])
        baseline_nova_input = facts_input
        assert nova_payload["model"] == case["payload_facts"]["model"]
        assert nova_payload["reasoning"] == case["payload_facts"]["reasoning"]
        assert nova_payload["max_output_tokens"] == case["payload_facts"]["max_output_tokens"]
        assert nova_payload["store"] == case["payload_facts"]["store"]
        assert nova_input["message"] == case["message"]
        assert nova_input["interpretation"]["proposition"] == case["luna"]["proposition"]
        assert "occurred_at" not in nova_input["interpretation"]
        assert "resolved_occurrence_date" not in nova_input["interpretation"]
        assert nova_input["interpretation"] == {
            key: value
            for key, value in baseline_nova_input["interpretation"].items()
            if key not in {"resolved_occurrence_date", "intent"}
        }
        for key in set(baseline_nova_input) - {"interpretation"}:
            assert nova_input[key] == baseline_nova_input[key], (case_id, key)
        expected_nova_keys = set(baseline_nova_input) | (
            {"temporal_interpretation"} if case_id in kronos_rows else set()
        )
        assert set(nova_input) == expected_nova_keys
        baseline_fact_schema = case["payload_facts"]["text"]["format"]["schema"]
        new_fact_schema = nova_payload["text"]["format"]["schema"]
        assert new_fact_schema["properties"]["fact"] == baseline_fact_schema["properties"]["fact"]
        assert (
            new_fact_schema["properties"]["clarification"]
            == baseline_fact_schema["properties"]["clarification"]
        )
        if case_id in kronos_rows:
            assert nova_input["temporal_interpretation"] == kronos_rows[case_id]
            if not kronos_rows[case_id].get("expressions"):
                called_with_empty_temporal_result = True
        else:
            assert "temporal_interpretation" not in nova_input
        nova_payload_count += 1

        nova_result = facts_rows[case_id]["parsed_json"]
        if nova_result.get("clarification") is not None:
            assert case_id not in vesta_rows
            continue
        assert case_id in vesta_rows
        vesta_result = {
            key: nova_result[key]
            for key in ("fact", "clarification", "calendar_date")
            if key in nova_result
        }
        vesta_payload = _vesta_kronos_payload(
            case["luna"],
            bindings,
            facts_input.get("unbound_mentions", ()),
            vesta_result,
            case["message"],
            schema,
            repository,
            temporal,
        )
        vesta_input = json.loads(vesta_payload["input"])
        baseline_vesta = baseline_vesta_payloads[case_id]["payload"]
        baseline_input = json.loads(baseline_vesta["input"])
        assert vesta_payload["model"] == baseline_vesta["model"]
        assert vesta_payload["reasoning"] == baseline_vesta["reasoning"]
        assert vesta_payload["max_output_tokens"] == baseline_vesta["max_output_tokens"]
        assert vesta_payload["store"] == baseline_vesta["store"]
        assert vesta_input["message"] == case["message"]
        assert vesta_input["interpretation"] == {
            "proposition": baseline_input["interpretation"]["proposition"],
            "references": baseline_input["interpretation"]["references"],
        }
        assert "resolved_occurrence_date" not in vesta_input["interpretation"]
        for key in set(baseline_input) - {"interpretation"}:
            assert vesta_input[key] == baseline_input[key], (case_id, key)
        expected_vesta_keys = set(baseline_input) | (
            {"temporal_interpretation"} if case_id in kronos_rows else set()
        )
        assert set(vesta_input) == expected_vesta_keys
        assert vesta_input["nova_facts"]["fact"] == nova_result.get("fact")
        assert "explanation" in vesta_payload["text"]["format"]["schema"]["properties"]
        if case_id in kronos_rows:
            assert vesta_input["temporal_interpretation"] == kronos_rows[case_id]
        else:
            assert "temporal_interpretation" not in vesta_input
        vesta_payload_count += 1

    assert (nova_payload_count, vesta_payload_count) == (41, 37)
    assert called_with_empty_temporal_result


def test_luna_gaia_and_atlas_builders_keep_the_frozen_prompt_settings() -> None:
    luna = luna_v5_log.luna_payload("Hecho sintético")
    assert _sha(luna["instructions"]) == luna_v5_log_live.EXPECTED_EFFECTIVE_PROMPT_SHA256
    assert (luna["model"], luna["reasoning"], luna["store"], luna["max_output_tokens"]) == (
        "gpt-5.6-luna",
        {"effort": "low"},
        False,
        4096,
    )

    gaia_payload = gaia.build_request(
        {
            "intent": "WRITE",
            "proposition": "Hecho",
            "references": [
                {"mention": "Ada", "description": "persona mencionada", "self_claim": None}
            ],
        },
        ({"outcome": "UNRESOLVED", "mention": "Ada", "description": "persona mencionada"},),
        json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text()),
        variant="v2-log",
        prompt_path=gaia.V2_PROMPT_PATH,
    )
    assert _sha(gaia_payload["instructions"]) == (
        "86a549915d18d907a0be28e298a296c832de67e2995dc65498db6787e85d29ba"
    )
    assert (
        gaia_payload["model"],
        gaia_payload["reasoning"],
        gaia_payload["store"],
        gaia_payload["max_output_tokens"],
    ) == ("gpt-5.6-luna", {"effort": "low"}, False, 768)

    contextual = ContextualResolutionRequest(
        "Ada",
        "persona identificada como Ada",
        "unspecified",
        (ContextualCandidate("ada-id", "Name: Ada\nType: person"),),
    )
    call = {
        "request": {
            "reference": contextual.reference,
            "context": contextual.context,
            "entity_type": contextual.entity_type,
            "candidates": [
                {"id": item.id, "evidence": item.evidence} for item in contextual.candidates
            ],
        },
        "description": contextual.context,
    }
    _request, payload = diagnostic_variants.atlas_payload(call)
    assert (payload["model"], payload["reasoning"]["effort"], payload["max_output_tokens"]) == (
        "gpt-5.6-luna",
        "medium",
        512,
    )
    assert (
        _sha(payload["input"][0]["content"])
        == "63f4687c9062e173f8eecaf9f2cf2c2cbb7dc09724f92737d053d462a4b1b0d7"
    )

    raw = {"outcome": "RESOLVED", "id": "ada-id"}
    sent = []
    reasoner = write_stages.GuardedContextualReasoner(
        lambda stage, request: (
            sent.append(request) or SimpleNamespace(output_text=json.dumps(raw), usage=None)
        ),
        diagnostic_trace={},
    )
    decision, _usage = reasoner.resolve(contextual)
    assert decision == raw
    assert sent[0]["input"][0]["content"].startswith(payload["input"][0]["content"] + "\n\n")
    assert "Use original_message as the primary evidence" in sent[0]["input"][0]["content"]
    assert sent[0]["text"] == payload["text"]


def test_authenticated_atlas_self_binding_remains_self_for_write_lowering() -> None:
    assert _atlas_state(ExistingEntityOutcome.RESOLVED.value, mode="self") == "self"
    assert _atlas_state(ExistingEntityOutcome.RESOLVED.value, mode="identity") == "existing"
    assert _atlas_state(ExistingEntityOutcome.UNRESOLVED.value, mode="identity") == "unresolved"


def test_write_adapter_calls_frozen_gaia_e_for_only_unresolved_references() -> None:
    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapter.schema = _TEST_SCHEMA
    adapter.last_usage = None
    adapter.diagnostic_trace = None
    received = []

    def call(stage, payload):
        received.append((stage, payload))
        return SimpleNamespace(
            output_text=json.dumps(
                {
                    "decisions": [
                        {
                            "reference_index": 2,
                            "decision": "create",
                            "name": "Vehículo señalado",
                            "explanation": "El mensaje identifica un vehículo independiente.",
                        }
                    ],
                    "explanation": "Solo una referencia sigue sin resolver.",
                }
            ),
            usage=None,
        )

    adapter._call = call
    luna = {
        "intent": "WRITE",
        "proposition": "Ada utiliza el vehículo señalado.",
        "references": [
            {"mention": "Ada", "description": "authenticated person"},
            {"mention": "el vehículo", "description": "ambiguous vehicle"},
            {"mention": "el vehículo señalado", "description": "vehicle"},
            {"mention": "amarillo", "description": "color value"},
        ],
    }
    updated = adapter.gaia(
        luna,
        (
            {"ref": "r0", "mention": "Ada", "state": "self"},
            {"ref": "r1", "mention": "el vehículo", "state": "ambiguous"},
            {
                "ref": "r2",
                "mention": "el vehículo señalado",
                "state": "unresolved",
                "candidate_ids": ["candidate-a", "candidate-b"],
                "evidence": "semantic-and-backlink evidence",
                "resolution_source": "contextual",
            },
            {"ref": "r3", "mention": "amarillo", "state": "plain"},
        ),
        "Ada utiliza el vehículo señalado.",
        {"classifications": [{"reference_index": 2, "types": ["vehicle", "document"]}]},
    )
    assert [stage for stage, _ in received] == ["gaia"]
    payload_input = json.loads(received[0][1]["input"])
    assert payload_input["original_user_message"] == "Ada utiliza el vehículo señalado."
    assert [item["reference_index"] for item in payload_input["references"]] == [2]
    assert payload_input["references"][0]["proposed_types"] == ["vehicle", "document"]
    assert (
        "note_type"
        not in received[0][1]["text"]["format"]["schema"]["properties"]["decisions"]["items"][
            "properties"
        ]
    )
    assert [item["outcome"] for item in payload_input["references"]] == ["UNRESOLVED"]
    assert payload_input["interpretation"] == luna
    assert "available_note_types" not in payload_input["references"][0]
    assert payload_input["references"][0]["atlas_result"]["candidate_ids"] == [
        "candidate-a",
        "candidate-b",
    ]
    assert (
        payload_input["references"][0]["atlas_result"]["evidence"]
        == "semantic-and-backlink evidence"
    )
    assert updated[2]["state"] == "new"
    assert updated[2]["type"] == "vehicle"


@pytest.mark.parametrize("target_state", ["existing", "new"])
def test_typed_gaia_can_link_an_unresolved_local_ref_to_an_approved_identity(target_state):
    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapter.schema = _TEST_SCHEMA
    adapter.last_usage = None
    adapter.authenticated_self_binding = lambda: None
    captured = {}
    if target_state == "existing":
        rows = [
            {
                "ref": "r0",
                "state": "existing",
                "type": "project",
                "mention": "Odyssey",
                "name": "Odyssey canonical",
                "stable_id": "project-odyssey",
            },
            {"ref": "r1", "state": "unresolved", "type": "project", "mention": "el proyecto"},
        ]
        decisions = [
            {
                "reference_index": 1,
                "decision": "same_identity",
                "name": None,
                "note_type": None,
                "same_identity_ref": 0,
                "explanation": "Ambas referencias señalan la identidad confirmada.",
            }
        ]
    else:
        rows = [
            {"ref": "r0", "state": "unresolved", "type": "project", "mention": "Odyssey"},
            {"ref": "r1", "state": "unresolved", "type": "project", "mention": "crear Odyssey"},
        ]
        decisions = [
            {
                "reference_index": 0,
                "decision": "create",
                "name": "Odyssey",
                "note_type": "project",
                "same_identity_ref": None,
                "explanation": "El fact establece un proyecto Odyssey.",
            },
            {
                "reference_index": 1,
                "decision": "same_identity",
                "name": None,
                "note_type": None,
                "same_identity_ref": 0,
                "explanation": "La instrucción crea el proyecto afirmado.",
            },
        ]

    def stage(stage_name, prompt_path, input_value, schema_name, output_schema):
        captured.update(
            stage=stage_name,
            prompt=Path(prompt_path).read_text(encoding="utf-8"),
            input=input_value,
            schema_name=schema_name,
            schema=output_schema,
        )
        return {"decisions": decisions, "explanation": "Decisión conjunta."}

    adapter._structured_stage = stage
    updated = adapter.gaia_typed(
        {"proposition": "Un proyecto llamado Odyssey está en curso.", "references": []},
        rows,
        "Crea Odyssey y registra su estado.",
        {"fact": "Un proyecto llamado Odyssey está en curso.", "instructions": ["Crea Odyssey."]},
    )

    decision_item = captured["schema"]["properties"]["decisions"]["items"]
    assert decision_item["properties"]["decision"]["enum"] == [
        "create",
        "same_identity",
        "no_independent_note",
        "clarify",
    ]
    assert decision_item["properties"]["same_identity_ref"]["anyOf"][0]["enum"] == list(
        range(len(rows))
    )
    assert captured["input"]["original_user_message"] == "Crea Odyssey y registra su estado."
    assert captured["input"]["unit"] == {
        "fact": "Un proyecto llamado Odyssey está en curso.",
        "instructions": ["Crea Odyssey."],
    }
    assert "Hermes's explanation is diagnostic, not proof" in captured["prompt"]
    assert (
        "Do not equate references merely because their names or types match" in captured["prompt"]
    )
    if target_state == "existing":
        assert updated[0]["stable_id"] == "project-odyssey"
        assert updated[0]["state"] == "existing"
        assert updated[1]["state"] == "existing"
        assert updated[1]["stable_id"] == "project-odyssey"
        assert updated[1]["identity_ref"] == "r0"
        assert updated[1]["name"] == "Odyssey canonical"
    else:
        assert updated[0]["state"] == "new"
        assert updated[1]["state"] == "new"
        assert updated[1]["identity_ref"] == "r0"
        assert updated[1]["type"] == "project"
        assert updated[1]["name"] == "Odyssey"


def test_deep_guarded_call_retains_exact_payload_and_complete_raw_output(
    monkeypatch,
    tmp_path: Path,
) -> None:
    """Deep mode records the same provider request and raw JSON without affecting the call."""
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")

    raw_output = '{"decision":"resolved","identity":"marta-id","explanation":"exact alias"}'
    response = type(
        "FakeResponse",
        (),
        {
            "output_text": raw_output,
            "id": "resp-diagnostic-test",
            "usage": {"input_tokens": 17, "output_tokens": 4},
        },
    )()
    received = []

    class FakeResponses:
        def create(self, **payload):
            received.append(payload)
            return response

    adapters = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapters.client = type("FakeClient", (), {"responses": FakeResponses()})()
    adapters.provider_calls = []
    adapters.diagnostic_trace = {"provider_calls": []}
    adapters._evidence_lock = Lock()
    payload = {
        "model": "gpt-5.6-luna",
        "reasoning": {"effort": "medium"},
        "max_output_tokens": 512,
        "instructions": "frozen synthetic instructions",
        "input": [{"role": "user", "content": "candidate evidence"}],
    }

    adapters._call("atlas", payload)

    assert received == [payload]
    call = adapters.diagnostic_trace["provider_calls"][0]
    assert call["input"] == payload
    assert call["raw_output"] == raw_output
    assert call["parsed_output"]["explanation"] == "exact alias"
    assert call["response_id"] == "resp-diagnostic-test"
    assert call["usage"] == {"input_tokens": 17, "output_tokens": 4}
    assert adapters.provider_calls[0].response_id == "resp-diagnostic-test"


@pytest.mark.parametrize("stage", ["vesta_properties", "gaia", "nova_facts", "atenea"])
def test_guarded_one_shot_cache_transport_preserves_instruction_and_user_text(
    monkeypatch,
    stage: str,
) -> None:
    monkeypatch.setenv("ODYSSEY_WRITE_MODEL", "gpt-6-luna")
    original_instructions = "Exact frozen instructions.\nSecond line."
    original_input = '{"message":"texto exacto","facts":[1,2]}'
    received = []

    class FakeResponses:
        def create(self, **payload):
            received.append(payload)
            return SimpleNamespace(
                output_text='{"explanation":"ok"}',
                id="resp-cache-transport",
                usage={"input_tokens": 9, "output_tokens": 2},
            )

    adapters = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapters.client = SimpleNamespace(responses=FakeResponses())
    adapters.provider_calls = []
    adapters.diagnostic_trace = None
    adapters._evidence_lock = Lock()
    payload = {
        "model": "gpt-5.6-luna",
        "instructions": original_instructions,
        "input": original_input,
        "reasoning": {"effort": "low"},
        "text": {
            "format": {
                "type": "json_schema",
                "name": "frozen",
                "strict": True,
                "schema": {"type": "object"},
            }
        },
    }

    adapters._call(stage, payload)

    request = received[0]
    assert "instructions" not in request
    assert request["prompt_cache_options"] == {"mode": "explicit"}
    assert request["input"] == [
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
    ]
    assert request["model"] == "gpt-6-luna"
    assert request["reasoning"] == payload["reasoning"]
    assert request["text"] == payload["text"]
    assert payload["instructions"] == original_instructions
    assert payload["input"] == original_input


@pytest.mark.parametrize(
    "stage,model,input_value,tools",
    [
        ("atlas", "gpt-6-luna", "plain input", None),
        ("circe", "gpt-6-luna", "plain input", None),
        ("polaris", "gpt-6-luna", "plain input", None),
        ("nova_facts", "gpt-5.6-luna", "plain input", None),
        ("nova_facts", "gpt-6-luna", [{"type": "function_call", "id": "call-1"}], None),
        ("nova_facts", "gpt-6-luna", "plain input", [{"type": "function"}]),
    ],
)
def test_guarded_cache_transport_leaves_other_calls_unchanged(
    monkeypatch,
    stage: str,
    model: str,
    input_value,
    tools,
) -> None:
    monkeypatch.setenv("ODYSSEY_WRITE_MODEL", model)
    received = []

    class FakeResponses:
        def create(self, **payload):
            received.append(payload)
            return SimpleNamespace(output_text="{}", id="resp-unchanged", usage={})

    adapters = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapters.client = SimpleNamespace(responses=FakeResponses())
    adapters.provider_calls = []
    adapters.diagnostic_trace = None
    adapters._evidence_lock = Lock()
    payload = {"model": model, "instructions": "unchanged", "input": input_value}
    if tools is not None:
        payload["tools"] = tools

    adapters._call(stage, payload)

    assert received == [payload]


def test_deep_guarded_call_persists_partial_trace_when_provider_fails(
    monkeypatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")

    class FakeResponses:
        def create(self, **_payload):
            error = RuntimeError("synthetic transport failure")
            error.request_id = "req-diagnostic-failure"
            error.response_id = "resp-diagnostic-failure"
            error.status_code = 429
            raise error

    adapters = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapters.client = type("FakeClient", (), {"responses": FakeResponses()})()
    adapters.provider_calls = []
    adapters.diagnostic_trace = {"provider_calls": []}
    adapters._evidence_lock = Lock()
    store = LocalDeliveryResultStore(tmp_path / "delivery-results")
    fingerprint = store.fingerprint("synthetic input", "main")
    adapters.persist_diagnostic_trace = lambda trace: store.save_incremental_diagnostic_trace(
        "web-trace-failure", fingerprint, trace
    )
    payload = {"model": "gpt-5.6-luna", "input": "synthetic input"}

    import pytest

    with pytest.raises(RuntimeError, match="synthetic transport failure"):
        adapters._call("luna", payload)

    call = adapters.diagnostic_trace["provider_calls"][0]
    assert call["input"] == payload
    assert call["outcome"] == "failed"
    assert call["error"] == "synthetic transport failure"
    assert call["provider_request_id"] == "req-diagnostic-failure"
    assert call["provider_response_id"] == "resp-diagnostic-failure"
    assert call["provider_status"] == 429
    assert adapters.provider_calls[0].error_category == "RuntimeError"
    partial_path = (
        tmp_path
        / "delivery-results"
        / "diagnostics"
        / f"{hashlib.sha256(b'web-trace-failure').hexdigest()}.partial.json"
    )
    persisted = json.loads(partial_path.read_text(encoding="utf-8"))
    assert persisted["request_fingerprint"] == fingerprint
    assert persisted["trace"]["provider_calls"][0]["outcome"] == "failed"
    assert persisted["trace"]["provider_calls"][0]["input"] == payload


def test_composition_selects_write_chain_only_for_guarded_synthetic_mode(
    monkeypatch, tmp_path: Path
) -> None:
    """Exercise the explicit isolated runtime seam without constructing a provider client."""
    vault = tmp_path / "vault"
    vault.mkdir()
    (tmp_path / "state").mkdir()
    for key, path in {
        "ODYSSEY_VAULT_ROOT": vault,
        "ODYSSEY_RUNTIME_ROOT": tmp_path / "runtime",
        "ODYSSEY_PENDING_ROOT": tmp_path / "pending",
        "ODYSSEY_STATE_ROOT": tmp_path / "state",
        "ODYSSEY_SCHEMA_PATH": ROOT / "config/note-schema.json",
    }.items():
        monkeypatch.setenv(key, str(path))
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")

    class FakeIndex:
        def attach_progress(self, reader, declared):  # read-only SQL progress
            self.progress = (reader, declared)

        def __init__(self, path, *_args, **_kwargs):
            # InsightsService derives its synthetic workspace scope from the index path.
            self.path = Path(path)

        def rebuild(self, *_args, **_kwargs):
            return 0

        def refresh_notes(self, *_args, **_kwargs):
            return 0

    monkeypatch.setattr(composition, "ContextIndex", FakeIndex)
    monkeypatch.setattr(composition, "SemanticEntityIndex", FakeIndex)
    monkeypatch.setattr(composition, "FastEmbedTextEmbedder", lambda **_kwargs: object())
    monkeypatch.setattr(composition, "OpenAIContextualReasoner", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(composition, "OpenAILunaWriter", lambda: object())
    monkeypatch.setattr(composition, "OpenAILunaFactSelector", lambda: object())
    monkeypatch.setattr(composition, "GitHistoryRecorder", lambda _root: object())
    monkeypatch.setattr(composition, "NotesQueryService", lambda *_args, **_kwargs: object())
    monkeypatch.setattr(composition, "CalendarQueryService", lambda *_args, **_kwargs: object())

    adapter_options = {}

    class FakeAdapters:
        def __init__(self, **kwargs):
            adapter_options.update(kwargs)
            self.provider_calls = []
            self.context_index = kwargs["context_index"]

        def orfeo_unified(self, message, context):
            return {
                "units": [{"fact": message, "instructions": []}],
                "operations": [
                    {
                        "operation": "WRITE",
                        "unit_index": 0,
                        "depends_on": [],
                        "requires_prior_result": False,
                    }
                ],
                "explanation": "Write.",
            }

        def luna(self, *args):
            return {"references": [], "explanation": "Synthetic."}

        def kronos(self, *args):
            return {"expressions": [], "explanation": "No date."}

    monkeypatch.setattr(write_stages, "GuardedWriteStageAdapters", FakeAdapters)
    executed = {}
    execute_calls = []

    def fake_execute(_request, **kwargs):
        execute_calls.append(_request)
        executed.update(kwargs)
        return ApplicationResult(
            kwargs["request_id_factory"](),
            ApplicationStatus.COMPLETED,
            (),
            ("synthetic-note",),
        )

    monkeypatch.setattr(composition, "execute_request", fake_execute)
    runtime = composition.build_runtime_from_environment()
    actor = AuthenticatedActorContext("10000000-0000-4000-8000-000000000001")
    first = runtime.execute_product("synthetic request", "runtime-write-test", None, actor)
    replay = runtime.execute_product("synthetic request", "runtime-write-test", None, actor)

    assert execute_calls == ["synthetic request"]
    assert first["status"] == "completed"
    assert runtime.operation_queue is not None
    assert first["queue_operations"][0]["request_id"] != first["request_id"]
    assert replay["delivery_replayed"] is True
    assert replay["request_id"] == first["request_id"] == "runtime-write-test"
    assert isinstance(executed["planner"], SequentialWritePlanner)
    assert isinstance(executed["planner"].adapters, FakeAdapters)
    assert (
        executed["planner"].prepared_execution[0]["interpretations"]["0"]["hermes"]["explanation"]
        == "Synthetic."
    )
    assert adapter_options["repository"] is runtime.vault_repository
    assert adapter_options["schema"] == runtime.canonical_schema


def test_apolo_uses_only_selected_atlas_ids_and_preserves_scoped_criteria(monkeypatch) -> None:
    from odyssey_core.context import ContextItem, ContextPackage, RelatedContextItem

    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapter.schema = _TEST_SCHEMA
    adapter.repository = object()
    adapter.embedder = object()
    adapter.semantic_index = object()
    adapter.context_limit = 10
    adapter.interface_language = "fr"
    question = "Who uses the yellow scooter?"
    package = ContextPackage(
        question,
        (
            ContextItem(
                "vehicle-id",
                "vehicles/scooter.md",
                "Scooter",
                "vehicle",
                (),
                {"color": "yellow"},
                "",
                0.0,
            ),
        ),
        (
            RelatedContextItem(
                "related-source",
                "vehicle-id",
                "Scooter",
                "incoming",
                "user-id",
                "people/user.md",
                "Ada",
                "person",
                "Uses the scooter.",
                0.9,
            ),
        ),
    )
    bindings = [
        {
            "ref": "r0",
            "state": "existing",
            "stable_id": "vehicle-id",
            "mention": "yellow scooter",
            "type": "vehicle",
            "name": "Scooter",
            "candidate_ids": ["vehicle-id", "irrelevant"],
        }
    ]
    criteria = [{"target_ref": "r0", "field": "color", "operator": "eq", "value": "yellow"}]

    def unexpected_search(*args, **kwargs):
        raise AssertionError("Resolved Atlas IDs must not trigger global search")

    def capture_context(*args, **kwargs):
        assert kwargs == {"query": question, "limit": 10, "resolved_note_ids": ["vehicle-id"]}
        return package

    monkeypatch.setattr(write_stages, "find_semantic_entity_candidates", unexpected_search)
    monkeypatch.setattr(write_stages, "get_context", capture_context)
    assert adapter.atlas_read(bindings, question) is package

    def fake_call(stage, payload):
        assert stage == "apolo"
        sent = json.loads(payload["input"])
        assert sent["interface_language"] == "fr"
        assert sent["search_criteria"] == criteria
        assert sent["references"][0]["stable_id"] == "vehicle-id"
        assert "candidate_ids" not in sent["references"][0]
        assert [row["id"] for row in sent["notes"]] == ["vehicle-id"]
        assert sent["related_facts"][0]["source_id"] == "user-id"
        return SimpleNamespace(
            output_text=json.dumps(
                {"answer": "Ada.", "note_ids": ["user-id"], "explanation": "Backlink."}
            ),
            usage=None,
        )

    adapter._call = fake_call
    assert adapter.apolo(question, package, bindings, criteria, None)["note_ids"] == ["user-id"]


def test_recovery_write_bindings_distinguish_missing_identity_from_incomplete_retrieval():
    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    refs = [
        {"mention": "Cometa", "description": "Cometa", "cardinality": "single", "self_claim": None},
        {
            "mention": "otra persona",
            "description": "otra persona",
            "cardinality": "single",
            "self_claim": None,
        },
        {"mention": "yo", "description": "SELF", "cardinality": "single", "self_claim": "speaker"},
        {"mention": "todos", "description": "all", "cardinality": "set", "self_claim": None},
    ]
    result = {
        "reference_results": [
            {
                "ref": f"r{i}",
                "status": status,
                "member_ids": [],
                "candidate_ids": [],
                "explanation": "diagnostic",
            }
            for i, status in enumerate(("not_found", "incomplete", "not_found", "empty"))
        ]
    }
    bindings = adapter.atlas_write_bindings({"references": refs}, result)
    assert [row["state"] for row in bindings] == ["unresolved", "clarify", "clarify", "collection"]
    assert bindings[-1]["members"] == []
    # A descriptive category can be plural without denoting a selected set.
    result["reference_results"][-1]["status"] = "not_required"
    bindings = adapter.atlas_write_bindings({"references": refs}, result)
    assert bindings[-1]["state"] == "plain"
    # SELF must still resolve through the authenticated identity.
    result["reference_results"][2]["status"] = "not_required"
    assert adapter.atlas_write_bindings({"references": refs}, result)[2]["state"] == "clarify"


def test_circe_and_opt_in_orfeo_preserve_frozen_default_payload():
    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    calls = []

    def capture(name, prompt, value, schema_name, schema, **options):
        calls.append((name, prompt.read_text(), value, schema_name, schema, options))
        return {"explanation": "test"}

    adapter._structured_stage = capture
    adapter.orfeo_unified("Aumenta la prioridad de Nébula.", [])
    base = calls[-1]
    candidate = (ROOT / "odyssey_runtime/prompts/orfeo-unified-d2.txt").read_text()
    assert base[1] == candidate
    assert set(base[4]["properties"]) == {"units", "operations", "explanation", "shared_entities"}
    assert base[4]["required"] == ["units", "operations", "explanation", "shared_entities"]
    operation_enum = base[4]["properties"]["operations"]["items"]["properties"]["operation"]["enum"]
    assert operation_enum == ["WRITE", "READ", "SUPPORT", "CLARIFY", "UNSUPPORTED"]
    operation_item = base[4]["properties"]["operations"]["items"]
    assert operation_item["properties"]["visualization_question"] == {"type": ["string", "null"]}
    assert operation_item["required"] == [
        "operation",
        "unit_index",
        "depends_on",
        "requires_prior_result",
        "visualization_question",
    ]
    assert set(operation_item["required"]) == set(operation_item["properties"])
    assert base[4]["additionalProperties"] is False
    assert operation_item["additionalProperties"] is False
    assert "A support question is not a fact to store" in base[1]
    shared_schema = base[4]["properties"]["shared_entities"]
    assert "shared_entities" in base[4]["required"]
    assert shared_schema["type"] == "array"
    assert shared_schema["items"]["required"] == ["mentions"]
    assert shared_schema["items"]["properties"]["mentions"]["items"]["required"] == [
        "unit_index",
        "mention",
    ]
    adapter.orfeo_unified("Aumenta la prioridad de Nébula.", [], resolve_instructions=True)
    variant = calls[-1]
    assert variant[1].startswith(base[1].rstrip() + "\n\n")
    assert (
        variant[1]
        == (ROOT / "odyssey_runtime/prompts/orfeo-unified-instructions-d2.txt").read_text()
    )
    common_prompt = base[1].rstrip() + "\n\n"
    assert variant[1].startswith(common_prompt)
    assert variant[1].index("SHARED IDENTITIES") < variant[1].index(
        "For each operation also return resolution_requests"
    )
    assert variant[4]["properties"]["shared_entities"] == base[4]["properties"]["shared_entities"]
    assert "shared_entities" in variant[4]["required"]
    variant_item = variant[4]["properties"]["operations"]["items"]
    assert "resolution_requests" in variant_item["required"]
    assert "visualization_question" in variant_item["required"]
    assert set(variant_item["required"]) == set(variant_item["properties"])
    assert base[5] == variant[5] == {"reasoning_effort": "medium"}
    adapter.circe({"fact": None, "instructions": []}, "message", [], {}, {})
    call = calls[-1]
    assert call[0] == "circe"
    assert call[4]["additionalProperties"] is False
    assert set(call[4]["required"]) == {
        "status",
        "instructions",
        "confirmed_note_ids",
        "explanation",
    }


class _AtlasFactsEmbedder:
    model_name = "tests/atlas-facts"
    model_version = "1"

    def embed_documents(self, texts):
        return [[1.0, 0.0] for _ in texts]

    def embed_queries(self, texts):
        return [[1.0, 0.0] for _ in texts]


def test_atlas_write_exact_prefetch_is_unicode_evidence_and_read_is_unchanged(
    tmp_path: Path,
) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    repository = VaultRepository(vault)
    metadata = {
        "id": "",
        "name": "",
        "type": "person",
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
        "created_by": {"human": None, "app": "test"},
        "updated_by": {"human": None, "app": "test"},
        "revision": 1,
        "schema_version": 3,
        "aliases": [],
        "tags": [],
    }
    for note_id, name, aliases, body in [
        ("accent", "Élodie", ["E\u0301lodie alias"], "Conoce a Iris."),
        ("same-a", "Mina", [], "Primera."),
        ("same-b", "Mina", [], "Segunda."),
        ("self", "Alex Auth", [], "SELF content."),
    ]:
        note_metadata = {**metadata, "id": note_id, "name": name, "aliases": aliases}
        repository.create_text(f"{note_id}.md", serialize_note(Note(note_metadata, body)))
    schema = json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())
    context_index = ContextIndex(tmp_path / "context.sqlite3")
    context_index.rebuild(repository, schema, _AtlasFactsEmbedder())
    preparation = {
        "luna": {
            "references": [
                {
                    "mention": "e\u0301lodie alias",
                    "description": "Una descripción larga de otra entidad",
                },
                {
                    "mention": "Mina",
                    "description": "La entidad homónima cuya prioridad quiero cambiar",
                },
                {"mention": "Missing", "description": "Mina"},
                {
                    "mention": "me",
                    "description": "El usuario que es propietario de la hermana",
                    "self_claim": True,
                },
            ]
        }
    }
    prefetch = write_stages._prefetch_exact_write_candidates(context_index, preparation, "self")
    refs = prefetch["references"]
    assert [row["ref"] for row in refs] == ["r0", "r1", "r2", "r3"]
    assert [row["id"] for row in refs[0]["candidates"]] == ["accent"]
    assert refs[0]["candidates"][0]["aliases"] == ["E\u0301lodie alias"]
    assert [row["id"] for row in refs[1]["candidates"]] == ["same-a", "same-b"]
    assert refs[2]["candidates"] == []
    assert [row["id"] for row in refs[3]["candidates"]] == ["self"]
    assert refs[0]["candidates"][0]["body_text"] == "Conoce a Iris."
    assert set(refs[0]["candidates"][0]) == {
        "id",
        "name",
        "type",
        "aliases",
        "indexed_properties",
        "body_text",
    }
    assert any(p["field"] == "type" for p in refs[0]["candidates"][0]["indexed_properties"])

    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapter.context_index, adapter.schema = context_index, schema
    adapter.repository, adapter.embedder = repository, _AtlasFactsEmbedder()
    adapter.actor = None
    adapter.self_binding_repository = None
    adapter.interface_language = "fr"
    adapter.diagnostic_trace = None
    adapter.last_usage = None

    class Response:
        output = []
        output_text = json.dumps(
            {
                "status": "incomplete",
                "member_ids": [],
                "member_result_id": None,
                "candidate_ids": [],
                "reference_results": [],
                "answer": "",
                "explanation": "No semantic decision.",
            }
        )
        usage = None

    calls = []
    adapter._call = lambda stage, payload: calls.append((stage, payload)) or Response()
    write_preparation = {"operation": "WRITE", **preparation}
    adapter.atlas_sql(
        context_index,
        "Add a fact.",
        preparation=write_preparation,
        combined_retrieval=True,
        split_output=True,
    )
    write_payload = calls[-1][1]
    write_history = write_payload["input"]
    assert [row["role"] for row in write_history] == ["developer", "user"]
    stable_developer = write_history[0]
    stable_text = "\n".join(block["text"] for block in stable_developer["content"])
    assert stable_text.startswith(
        (ROOT / "odyssey_runtime/prompts/atlas-recovery-common.txt").read_text()
    )
    assert "SQLite database schema (read-only structure):" in stable_text
    assert "NoteSchema (authoritative note types and properties):" in stable_text
    assert "instructions" not in write_payload
    assert "prompt_cache_key" not in write_payload
    assert "prompt_cache_options" not in write_payload
    sent_input = json.loads(write_history[1]["content"][0]["text"])
    sent = sent_input["prefetched_exact_candidates"]
    assert sent["description"] == (
        "Actual read-only SQLite name/alias candidates and indexed note bodies/properties, or authenticated SELF. "
        "Candidates are evidence, not confirmed semantic identity. Empty exact matches do not establish absence; "
        "use tools for missing evidence, ambiguity or relational criteria."
    )
    assert sent_input["preparation"] == write_preparation
    assert sent["references"][:3] == prefetch["references"][:3]
    assert sent["references"][3]["candidates"] == []  # no authenticated binding was supplied
    assert adapter.last_atlas_evidence[0]["tool_name"] == "prefetch_exact_candidates"
    atlas_evidence = tuple(adapter.last_atlas_evidence)
    adapter.atlas_sql(
        context_index,
        "Search.",
        preparation={"operation": "READ", **preparation},
        combined_retrieval=True,
        split_output=True,
    )
    read_payload = calls[-1][1]
    read_history = read_payload["input"]
    read_input = json.loads(read_history[1]["content"][0]["text"])
    assert read_input["preparation"] == {"operation": "READ", **preparation}
    assert read_input["interface_language"] == "fr"
    assert "use the supplied interface_language" in read_history[0]["content"][0]["text"]
    assert "prefetched_exact_candidates" not in read_input
    assert "visualization_question" not in read_input["preparation"]
    assert "When this READ includes visualization_question" not in "\n".join(
        block["text"] for block in read_history[0]["content"]
    )
    assert atlas_evidence[0]["output"] == sent

    first_read_history = read_history
    adapter.atlas_sql(
        context_index,
        "Search a different note.",
        preparation={"operation": "READ", **preparation},
        combined_retrieval=True,
        split_output=True,
    )
    second_read_payload = calls[-1][1]
    second_read_history = second_read_payload["input"]
    assert second_read_history[0] == first_read_history[0]
    assert second_read_history[1] != first_read_history[1]
    assert second_read_payload["tools"] == read_payload["tools"]
    assert second_read_payload["text"] == read_payload["text"]

    prior_result = {
        "status": "completed",
        "product_outcome": "ANSWER",
        "product_reason": None,
        "affected_stable_note_ids": ["same-b"],
        "message": "Confirmed prior effect.",
        "operational": {"stages": [{"provider_calls": []}]},
        "history": {"commit_sha": "test"},
        "_shared_identity_ids": [[0, "same-b"]],
        "actions": [{"kind": "write", "status": "completed"}],
    }
    multi_read = {
        "operation": "READ",
        **preparation,
        "visualization_question": "Show the confirmed records on a chart.",
        "confirmed_reference_ids": {"r1": "same-b"},
        "original_user_message": "Record a fact about Mina and read more about her.",
        "prior_results": {"0": prior_result},
    }
    adapter.atlas_recovery("Search.", multi_read)
    effective = calls[-1][1]["input"]
    actual = json.loads(effective[1]["content"][0]["text"])["preparation"]
    assert actual["original_user_message"] == multi_read["original_user_message"]
    assert actual["visualization_question"] == multi_read["visualization_question"]
    assert actual["prior_results"] == {
        "0": {
            key: prior_result[key]
            for key in (
                "status",
                "product_outcome",
                "product_reason",
                "affected_stable_note_ids",
                "message",
            )
        }
    }
    assert actual["confirmed_reference_anchors"]["r1"]["id"] == "same-b"
    assert (
        "When original_user_message is provided, use it only as semantic context"
        in effective[0]["content"][0]["text"]
    )
    assert "When this READ includes visualization_question" in effective[0]["content"][0]["text"]
    assert "row_kind column (node or edge)" in effective[0]["content"][0]["text"]
    assert "explicit stored note_links" in effective[0]["content"][0]["text"]
    assert "alias its canonical note ID as note_id" in effective[0]["content"][0]["text"]
    assert "pivot only the needed fields into columns" in effective[0]["content"][0]["text"]
    assert (
        "operational" in multi_read["prior_results"]["0"]
    )  # preserve durable input for other consumers
    previous_read = {
        **prior_result,
        "actions": [{"kind": "retrieve", "apolo": {"note_ids": ["same-b"], "answer": "Mina"}}],
    }
    adapter.atlas_recovery("Search.", {**multi_read, "prior_results": {"0": previous_read}})
    actual = json.loads(calls[-1][1]["input"][1]["content"][0]["text"])["preparation"][
        "prior_results"
    ]["0"]
    assert actual["actions"] == previous_read["actions"]
    assert "operational" not in actual and "_shared_identity_ids" not in actual


def test_atlas_opt_in_reads_only_marked_atomic_facts_and_preserves_default(tmp_path: Path) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    repository = VaultRepository(vault)
    metadata = {
        "id": "marked",
        "name": "Marked",
        "type": "project",
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-01-01T00:00:00Z",
        "created_by": {"human": None, "app": "test"},
        "updated_by": {"human": None, "app": "test"},
        "revision": 1,
        "schema_version": 3,
        "aliases": [],
        "tags": [],
    }
    repository.create_text(
        "marked.md",
        serialize_note(
            Note(
                metadata,
                "- Ada owns a blue bicycle.\n<!-- odyssey:fact request=req-a ordinal=2 -->\n",
            )
        ),
    )
    repository.create_text(
        "legacy.md",
        serialize_note(
            Note({**metadata, "id": "legacy", "name": "Legacy"}, "Ada owns a red bicycle.\n")
        ),
    )
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    embedder = _AtlasFactsEmbedder()
    context_index = ContextIndex(tmp_path / "context.sqlite3")
    context_index.rebuild(repository, schema, embedder)
    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapter.repository, adapter.schema, adapter.embedder = repository, schema, embedder
    adapter.diagnostic_trace = None
    adapter.last_usage = None
    recorded = []

    class FunctionCall:
        type = "function_call"
        name = "read_atomic_facts"
        call_id = "call-facts"
        arguments = json.dumps({"note_ids": ["marked", "legacy"]})

        def model_dump(self, **_kwargs):
            return {
                "type": self.type,
                "name": self.name,
                "call_id": self.call_id,
                "arguments": self.arguments,
            }

    class Response:
        def __init__(self, output, output_text=""):
            self.output, self.output_text, self.usage = output, output_text, None

    outputs = [
        Response([FunctionCall()]),
        Response(
            [],
            json.dumps(
                {
                    "status": "resolved",
                    "member_ids": ["marked"],
                    "member_result_id": None,
                    "candidate_ids": [],
                    "answer": "Ada owns a blue bicycle.",
                    "explanation": "The marked occurrence matches.",
                    "selected_facts": [{"note_id": "marked", "fact_locator": "req-a:2"}],
                    "candidate_facts": [],
                }
            ),
        ),
    ]

    def fake_call(_stage, payload):
        recorded.append(payload)
        return outputs.pop(0)

    adapter._call = fake_call
    result = adapter.atlas_sql(
        context_index,
        "Which bicycle?",
        preparation={"operation": "READ"},
        combined_retrieval=True,
        split_output=True,
        select_facts=True,
    )
    opt_payload = recorded[0]
    first_history = opt_payload["input"][:2]
    continued_history = recorded[1]["input"]
    assert continued_history[:2] == first_history
    assert [row["type"] for row in continued_history[2:]] == [
        "function_call",
        "function_call_output",
    ]
    developer_instructions = opt_payload["input"][0]["content"][0]["text"]
    assert developer_instructions.endswith(
        (ROOT / "odyssey_runtime/prompts/atlas-facts.txt").read_text()
    )
    assert "read_atomic_facts" in {tool["name"] for tool in opt_payload["tools"]}
    evidence = result["fact_evidence"]
    assert [(row["note_id"], row["name"], row["atomic_facts"]) for row in evidence] == [
        ("marked", "Marked", [{"fact_locator": "req-a:2", "text": "Ada owns a blue bicycle."}]),
        ("legacy", "Legacy", []),
    ]
    assert all(isinstance(row["revision"], int) and row["source_hash"] for row in evidence)
    assert result["selected_facts"] == [{"note_id": "marked", "fact_locator": "req-a:2"}]

    recorded.clear()
    direct = adapter.atlas_sql(
        context_index,
        "Which bicycle?",
        preparation={
            "operation": "READ",
            "confirmed_note_ids": ["marked", "legacy"],
            "direct_atomic_note_ids": ["marked", "legacy"],
        },
        combined_retrieval=True,
        split_output=True,
        select_facts=True,
    )
    assert recorded == []
    assert direct["atomic_scope_confirmed"] is True
    assert "selected_facts" not in direct
    assert [row["note_id"] for row in direct["fact_evidence"]] == ["marked", "legacy"]
    assert direct["fact_evidence"][0]["atomic_facts"] == [
        {"fact_locator": "req-a:2", "text": "Ada owns a blue bicycle."}
    ]
    assert direct["fact_evidence"][1]["atomic_facts"] == []
    assert adapter.last_atlas_evidence[0]["output"]["notes"] == direct["fact_evidence"]

    adapter._call = lambda _stage, payload: (
        recorded.append(payload)
        or Response(
            [],
            json.dumps(
                {
                    "status": "unknown",
                    "member_ids": [],
                    "member_result_id": None,
                    "candidate_ids": [],
                    "answer": "",
                    "explanation": "No match.",
                }
            ),
        )
    )
    unconfirmed = adapter.atlas_sql(
        context_index,
        "Which bicycle?",
        preparation={
            "operation": "READ",
            "confirmed_note_ids": [],
            "direct_atomic_note_ids": ["marked"],
        },
        combined_retrieval=True,
        split_output=True,
        select_facts=True,
    )
    assert "atomic_scope_confirmed" not in unconfirmed
    assert recorded  # rejected direct scope falls through to the existing Atlas retrieval

    recorded.clear()
    adapter._call = lambda _stage, payload: (
        recorded.append(payload)
        or Response(
            [],
            json.dumps(
                {
                    "status": "unknown",
                    "member_ids": [],
                    "member_result_id": None,
                    "candidate_ids": [],
                    "answer": "",
                    "explanation": "No match.",
                }
            ),
        )
    )
    adapter.atlas_sql(
        context_index,
        "Which bicycle?",
        preparation={"operation": "READ"},
        combined_retrieval=True,
        split_output=True,
    )
    default_payload = recorded[0]
    default_schema = default_payload["text"]["format"]["schema"]
    default_developer_instructions = default_payload["input"][0]["content"][0]["text"]
    assert not default_developer_instructions.endswith(
        (ROOT / "odyssey_runtime/prompts/atlas-facts.txt").read_text()
    )
    assert "read_atomic_facts" not in {tool["name"] for tool in default_payload["tools"]}
    assert "selected_facts" not in default_schema["properties"]
    assert "candidate_facts" not in default_schema["properties"]


def test_circe_responses_functions_preserve_call_id_and_return_real_tool_output() -> None:
    """Circe continues through the shared Responses loop with the provider's actual call ID."""
    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapter.schema = {"types": []}
    adapter.last_usage = None

    class FunctionCall:
        type = "function_call"
        name = "read_atlas"
        call_id = "call-atlas-17"
        arguments = json.dumps({"question": "Nébula priority", "note_ids": ["nebula"]})

        def model_dump(self, **_kwargs):
            return {
                "type": self.type,
                "name": self.name,
                "call_id": self.call_id,
                "arguments": self.arguments,
            }

    class Response:
        def __init__(self, output, output_text=""):
            self.output, self.output_text, self.usage = output, output_text, None

    final = {
        "status": "default",
        "actions": [],
        "explanation": "Atlas supplied the requested evidence.",
        "resolved_properties": None,
        "resolved_destination": None,
        "replacement_fact": None,
    }
    responses = [Response([FunctionCall()]), Response([], json.dumps(final))]
    payloads = []

    def fake_call(_stage, payload):
        payloads.append(payload)
        return responses.pop(0)

    adapter._call = fake_call
    observed = []
    tools = [
        {
            "type": "function",
            "name": "read_atlas",
            "strict": True,
            "parameters": {
                "type": "object",
                "properties": {},
                "required": [],
                "additionalProperties": False,
            },
        }
    ]
    actual = {"status": "resolved", "member_ids": ["nebula"], "answer": "priority is 2"}

    def dispatch(name, arguments):
        observed.append((name, dict(arguments)))
        tools.append(
            {
                "type": "function",
                "name": "prepare_vesta",
                "strict": True,
                "parameters": {
                    "type": "object",
                    "properties": {},
                    "required": [],
                    "additionalProperties": False,
                },
            }
        )
        return actual

    result = adapter.circe_after_atlas(
        unit={"fact": None, "instructions": ["When true, update the priority."]},
        message="When priority is 2, increase it.",
        hermes={"references": []},
        temporal_interpretation=None,
        atlas_result={"reference_results": []},
        atlas_evidence=(),
        prior_results={},
        reference_time={},
        review_feedback="Preserve the unit's missing qualification.",
        function_tools=tools,
        function_dispatch=dispatch,
    )

    assert observed == [("read_atlas", {"question": "Nébula priority", "note_ids": ["nebula"]})]
    assert result["status"] == "default"
    assert result["function_tool_results"] == [
        {
            "name": "read_atlas",
            "arguments": observed[0][1],
            "output": actual,
            "call_id": "call-atlas-17",
        }
    ]
    assert [row["name"] for row in payloads[0]["tools"]] == ["read_atlas"]
    assert [row["name"] for row in payloads[1]["tools"]] == ["read_atlas", "prepare_vesta"]
    assert payloads[0]["parallel_tool_calls"] is False
    circe_input = json.loads(payloads[0]["input"][0]["content"])
    assert circe_input["message"] == "When priority is 2, increase it."
    assert circe_input["unit"] == {
        "fact": None,
        "instructions": ["When true, update the priority."],
    }
    assert circe_input["review_feedback"] == "Preserve the unit's missing qualification."
    assert payloads[1]["input"][-1] == {
        "type": "function_call_output",
        "call_id": "call-atlas-17",
        "output": json.dumps(actual),
    }


def test_athena_reads_active_schema_after_forge_publication():
    import json
    from types import SimpleNamespace

    from odyssey_runtime.write_stages import PublicAthenaGuide

    calls = []
    schemas = []

    def create(**payload):
        calls.append(json.loads(payload["input"]))
        schemas.append(payload["text"]["format"]["schema"])
        return SimpleNamespace(
            output_text=json.dumps(
                {
                    "message": "Hello",
                    "feedback_report": None,
                    "explanation": "",
                    "forge_proposal": None,
                    "visualization_demos": None,
                }
            ),
            usage=None,
        )

    schema = {"types": [{"id": "person"}]}
    guide = PublicAthenaGuide(
        schema, client=SimpleNamespace(responses=SimpleNamespace(create=create))
    )
    guide.respond("What types are available?", [])
    schema["types"] = [{"id": "person"}, {"id": "book"}]
    guide.respond("And now?", [{"role": "assistant", "text": "Hello"}], interface_language="ca")
    assert calls[0]["active_note_schema"]["types"] == [{"id": "person"}]
    assert calls[0]["interface_language"] is None
    assert calls[1]["active_note_schema"]["types"] == schema["types"]
    assert calls[1]["conversation_context"] == [{"role": "assistant", "text": "Hello"}]
    assert calls[1]["interface_language"] == "ca"
    assert calls[1]["authorized_read_context"] == []
    documentation = calls[1]["public_product_documentation"]
    for format_name in (
        "barras",
        "líneas",
        "anillo",
        "KPI",
        "mapa",
        "grafo",
        "heatmap",
        "línea del tiempo",
        "Gantt",
        "burbujas",
        "treemap plano",
        "barras apiladas",
        "dispersión",
    ):
        assert format_name in documentation
    assert "ficticio" in documentation.lower()
    assert "no consulta notas" in documentation.lower()
    assert schemas[0]["properties"]["visualization_demos"]["maxItems"] == 13


def test_athena_receives_only_explicit_same_request_read_evidence():
    import json
    from types import SimpleNamespace

    from odyssey_runtime.write_stages import PublicAthenaGuide

    calls = []
    schemas = []

    def create(**payload):
        calls.append(json.loads(payload["input"]))
        schemas.append(payload["text"]["format"]["schema"])
        return SimpleNamespace(
            output_text=json.dumps(
                {
                    "message": "Based on the requested note…",
                    "feedback_report": None,
                    "explanation": "The answer uses supplied READ evidence.",
                    "forge_proposal": {
                        "scope": {
                            "kind": "create_property",
                            "type_id": "document",
                            "property_id": None,
                        }
                    },
                    "visualization_demos": ["graph", "heatmap", "timeline"],
                }
            ),
            usage=None,
        )

    guide = PublicAthenaGuide(
        {"types": []}, client=SimpleNamespace(responses=SimpleNamespace(create=create))
    )
    read_evidence = [{"name": "Synthetic note", "type": "document", "content": "Synthetic fact."}]
    response = guide.respond("Explain this note", [], read_evidence)

    assert calls[0]["authorized_read_context"] == read_evidence
    assert response["forge_proposal"]["scope"] == {
        "kind": "create_property",
        "type_id": "document",
        "property_id": None,
    }
    assert response["visualization_demos"] == ["graph", "heatmap", "timeline"]
    assert schemas[0]["required"] == [
        "message",
        "feedback_report",
        "explanation",
        "forge_proposal",
        "visualization_demos",
    ]
    assert schemas[0]["additionalProperties"] is False
