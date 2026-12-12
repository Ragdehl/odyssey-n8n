from __future__ import annotations

import json
from pathlib import Path

from experiments.semantic_reference_lab import nova_v34_sequential_properties
from experiments.semantic_reference_lab import vesta_compact as compact


def _contracts(schema: dict) -> set[str]:
    branches = schema["properties"]["properties"]["items"]["anyOf"]
    contracts = set()
    for branch in branches:
        props = branch["properties"]
        for target in props["target_ref"]["enum"]:
            for field in props["field"]["enum"]:
                contracts.add(
                    json.dumps(
                        {
                            "target_ref": target,
                            "field": field,
                            "field_constraints": {
                                key: value for key, value in props["field"].items() if key != "enum"
                            },
                            "op": props["op"],
                            "value": props["value"],
                            "constraints": props.get("constraints"),
                            "required": branch["required"],
                            "type": branch["type"],
                            "additionalProperties": branch["additionalProperties"],
                        },
                        sort_keys=True,
                        separators=(",", ":"),
                    )
                )
    return contracts


def _schema_without_anyof(schema: dict) -> dict:
    clone = json.loads(json.dumps(schema))
    del clone["properties"]["properties"]["items"]["anyOf"]
    return clone


def test_compaction_preserves_every_target_field_value_contract() -> None:
    compact_total = 0
    original_total = 0
    for item in compact.prepared().values():
        original = item["payload"]["text"]["format"]["schema"]
        # Rebuild the uncompressed schema using the existing dynamic contract.
        source_item = compact.source.prepared_cases()[item["facts"]["case_id"]]
        facts = item["facts"]
        source_payload = compact.source.properties_payload(source_item, facts)
        assert source_payload is not None
        original_schema = source_payload["text"]["format"]["schema"]
        assert _contracts(original) == _contracts(original_schema)
        assert _schema_without_anyof(original) == _schema_without_anyof(original_schema)
        compact_total += len(json.dumps(original, separators=(",", ":")))
        original_total += len(json.dumps(original_schema, separators=(",", ":")))
    assert compact_total < original_total


def test_projection_preserves_message_bindings_fact_and_current_value() -> None:
    cases = compact.prepared()
    for _case_id, item in cases.items():
        data = json.loads(item["payload"]["input"])
        base = item["original_input"]
        assert data["message"] == base["message"]
        assert data["resolved_bindings"] == base["resolved_bindings"]
        assert data["nova_facts"] == base["nova_facts"]
        assert (
            data["interpretation"]["resolved_occurrence_date"]
            == base["interpretation"]["resolved_occurrence_date"]
        )
        assert data["interpretation"]["references"] == base["interpretation"]["references"]
    assert json.loads(cases["H10"]["payload"]["input"])["nova_facts"]["fact"] is None
    assert json.loads(cases["N01"]["payload"]["input"])["resolved_bindings"]
    assert json.loads(cases["N06"]["payload"]["input"])["current_properties"] == [
        {"ref": "r1", "field": "color", "value": "amarillo"}
    ]


def test_actual_facts_gate_and_all_eligible_cases() -> None:
    rows = compact.prepared()
    assert len(rows) == 37
    assert len({row["facts"]["response_id"] for row in rows.values()}) == 37
    for case in ("N15", "N16", "H09", "H15"):
        item = compact.source.prepared_cases()[case]
        facts_path = (
            compact.OUT.parent
            / "nova-v34-sequential-properties-20261128"
            / "vesta-facts-source.jsonl"
        )
        fact = next(
            json.loads(line)
            for line in facts_path.read_text().splitlines()
            if json.loads(line)["case_id"] == case
        )
        assert compact.compact_input(item, fact) is None


def test_dynamic_unseen_type_constraints_remain_in_schema() -> None:
    source_schema = {
        "properties": {
            "properties": {
                "items": {
                    "anyOf": [
                        {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["target_ref", "field", "op", "value"],
                            "properties": {
                                "target_ref": {"type": "string", "enum": ["r7"]},
                                "field": {"type": "string", "enum": ["status"]},
                                "op": {"type": "string", "enum": ["set"]},
                                "value": {"type": "string", "enum": ["open", "closed"]},
                            },
                        }
                    ]
                }
            }
        }
    }
    compacted = compact.compact_schema(source_schema)
    assert _contracts(compacted) == _contracts(source_schema)
    assert compacted["properties"]["properties"]["items"]["anyOf"][0]["properties"]["value"][
        "enum"
    ] == ["open", "closed"]


def test_note_schema_enum_reaches_vesta_value_schema() -> None:
    schema = {
        "type": "object",
        "properties": {
            "properties": {
                "items": {
                    "anyOf": [
                        {
                            "type": "object",
                            "properties": {
                                "target_ref": {"type": "string", "enum": ["r1"]},
                                "field": {"type": "string", "enum": ["category"]},
                                "op": {"type": "string", "enum": ["set"]},
                                "value": {"type": "string"},
                            },
                        },
                    ]
                }
            }
        },
    }
    definitions = {
        "types": [
            {
                "id": "record",
                "properties": [
                    {
                        "id": "category",
                        "value_type": "string",
                        "constraints": {"enum": ["research", "personal"]},
                    }
                ],
            }
        ]
    }
    constrained = nova_v34_sequential_properties._apply_dynamic_constraints(
        schema,
        [{"ref": "r1", "type": "record"}],
        definitions,
    )
    assert constrained["properties"]["properties"]["items"]["anyOf"][0]["properties"]["value"][
        "enum"
    ] == ["research", "personal"]


def test_compaction_does_not_merge_distinct_field_constraints() -> None:
    source_schema = {
        "properties": {
            "properties": {
                "items": {
                    "anyOf": [
                        {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["target_ref", "field", "op", "value"],
                            "properties": {
                                "target_ref": {"type": "string", "enum": ["r1"]},
                                "field": {
                                    "type": "string",
                                    "enum": ["code"],
                                    "pattern": "^[A-Z]+$",
                                },
                                "op": {"type": "string", "enum": ["set"]},
                                "value": {"type": "string", "minLength": 2},
                            },
                        },
                        {
                            "type": "object",
                            "additionalProperties": False,
                            "required": ["target_ref", "field", "op", "value"],
                            "properties": {
                                "target_ref": {"type": "string", "enum": ["r1"]},
                                "field": {
                                    "type": "string",
                                    "enum": ["code_alias"],
                                    "pattern": "^[a-z]+$",
                                },
                                "op": {"type": "string", "enum": ["set"]},
                                "value": {"type": "string", "minLength": 2},
                            },
                        },
                    ]
                }
            }
        }
    }
    compacted = compact.compact_schema(source_schema)
    assert _contracts(compacted) == _contracts(source_schema)
    assert len(compacted["properties"]["properties"]["items"]["anyOf"]) == 2


def test_prompt_diff_is_limited_to_the_supplied_field_list(tmp_path: Path) -> None:
    old = Path(compact.source.PROPERTIES_PROMPT).read_bytes()
    new = compact.PROMPT.read_bytes()
    assert old != new
    text_old, text_new = old.decode(), new.decode()
    assert text_old.count("Use the original message,") == 1
    assert text_new.count("Use the original message,") == 1
    assert (
        text_old.replace(
            "Use the original message, interpretation, resolved occurrence date, resolved bindings, unbound mentions, dynamic NoteSchema definitions, current property values, app capabilities, and Nova Facts result together. Explanation fields are diagnostic only and are not evidence. Consider all supplied references as potential property targets, including a target distinct from the fact destination.",
            "Use the original message, interpretation, resolved occurrence date, resolved bindings, unbound mentions, relevant dynamic NoteSchema definitions, current property values, existing factual evidence when supplied, and Nova Facts result together. Explanation fields are diagnostic only and are not evidence. Consider all supplied references as potential property targets, including a target distinct from the fact destination.",
        )
        == text_new
    )


def test_nonempty_factual_evidence_is_retained() -> None:
    item = compact.source.prepared_cases()["N01"]
    frozen = json.loads(item["payload_properties_base"]["input"])
    frozen["read_catalog"] = [{"ref": "r1", "text": "Color confirmado por una nota previa."}]
    frozen["schema_definitions"]["types"][0]["properties"][0]["constraints"] = {
        "min_length": 2,
        "allowed_values": ["rojo", "azul"],
    }
    item["payload_properties_base"]["input"] = json.dumps(frozen)
    facts_path = (
        compact.OUT.parent / "nova-v34-sequential-properties-20261128" / "vesta-facts-source.jsonl"
    )
    facts = next(
        json.loads(line)
        for line in facts_path.read_text().splitlines()
        if json.loads(line)["case_id"] == "N01"
    )
    projected = compact.compact_input(item, facts)
    assert projected["existing_factual_context"] == frozen["read_catalog"]
    assert (
        projected["schema_definitions"]["types"][0]["properties"][0]["constraints"]
        == frozen["schema_definitions"]["types"][0]["properties"][0]["constraints"]
    )
