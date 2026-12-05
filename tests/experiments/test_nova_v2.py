import json
from pathlib import Path

from experiments.semantic_reference_lab import nova
from experiments.semantic_reference_lab.nova_v2 import (
    CASE_IDS,
    _app_capabilities,
    _should_stop,
    _visible_binding,
    prepared_cases,
)

ROOT = Path(__file__).resolve().parents[2]


def test_final_reference_projection_removes_history_and_keeps_single_type():
    visible = _visible_binding(
        {
            "ref": "r2",
            "kind": "proposed",
            "stable_id": None,
            "type": None,
            "proposed_type": "specimen",
            "display": "Mica",
            "mention": "the specimen Mica",
            "outcome": "UNRESOLVED",
        },
        {"decision": "create", "note_type": "specimen", "name": "Mica"},
    )
    assert visible == {
        "ref": "r2",
        "state": "new",
        "mention": "the specimen Mica",
        "name": "Mica",
        "type": "specimen",
    }
    assert not {"stable_id", "proposed_type", "outcome", "explanation"} & visible.keys()
    ambiguous = _visible_binding({"ref": "r0", "kind": "ambiguous", "mention": "that item"}, None)
    assert ambiguous == {"ref": "r0", "state": "ambiguous", "mention": "that item"}


def test_gaia_no_note_and_clarification_are_distinct():
    base = {"ref": "r0", "kind": "unresolved", "mention": "the label"}
    assert _visible_binding(base, {"decision": "no_independent_note"})["state"] == "plain"
    assert _visible_binding(base, {"decision": "clarify"})["state"] == "clarify"


def test_runner_continues_after_ordinary_provider_errors_but_stops_on_guard_rejection():
    class ProviderError(Exception):
        pass

    class StatusError(Exception):
        def __init__(self, status):
            self.status_code = status

    assert not _should_stop(ProviderError("temporary upstream error"))
    assert not _should_stop(StatusError(503))
    assert _should_stop(StatusError(429))
    assert _should_stop(ProviderError("synthetic_provider_budget_guard_rejected"))


def test_application_capabilities_are_derived_from_declared_schema():
    schema = json.loads((ROOT / "config/note-schema.json").read_text())
    apps = _app_capabilities(schema)
    calendar = next(row for row in schema["types"] if row["id"] == "calendar_day")
    assert len(apps) == 1
    assert apps[0]["id"] == calendar["id"]
    assert apps[0]["type"] == calendar["id"]
    assert apps[0]["managed_by"] == calendar["managed_by"]
    assert apps[0]["description"] == calendar["description"]
    assert apps[0]["properties"]["date"]["value_type"] == calendar["properties"][0]["value_type"]
    assert apps[0]["properties"]["date"]["description"] == calendar["properties"][0]["description"]


def test_frozen_45_projections_reuse_receipts_and_preserve_v1_schema():
    cases = prepared_cases()
    assert list(cases) == CASE_IDS
    assert len(cases) == 45
    for case_id, item in cases.items():
        payload = item["payload_v2"]
        source = json.loads(payload["input"])
        assert source["message"] == item["message"]
        assert payload["input"] == json.dumps(source, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        assert source["app_capabilities"]
        assert payload["text"]["format"]["schema"] == item["payload"]["text"]["format"]["schema"]
        assert item["v1_receipt_sha256"]
        assert payload["model"] == nova.MODEL
        assert payload["reasoning"] == {"effort": "low"}
        assert payload["max_output_tokens"] == nova.MAX_OUTPUT_TOKENS
        assert "outcome" not in json.dumps(source["references"])


def test_synthetic_unseen_type_remains_dynamic_in_output_contract():
    schema = json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())
    product_schema = json.loads((ROOT / "config/note-schema.json").read_text())
    product_fields = {
        prop["id"] for row in product_schema["types"] for prop in row.get("properties", [])
    }
    synthetic_fields = {
        prop["id"] for row in schema["types"] for prop in row.get("properties", [])
    } - product_fields
    unseen_field = next(iter(synthetic_fields))
    output_schema = nova.response_schema(schema, [{"ref": "r0", "kind": "resolved"}])
    serialized = json.dumps(output_schema)
    assert unseen_field in serialized
    assert output_schema == nova.response_schema(schema, [{"ref": "r0", "kind": "resolved"}])
