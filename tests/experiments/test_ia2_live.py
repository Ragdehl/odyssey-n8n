"""Frozen-source runner evidence, no provider or persistence."""
import json
from types import SimpleNamespace

from experiments.semantic_reference_lab import ia2_live


def test_frozen_source_and_safe_noncompiling_receipt():
    rows = ia2_live.load_frozen_rows()
    schema = json.loads(ia2_live.SCHEMA_PATH.read_text())
    calls = []
    def create(**payload):
        calls.append(payload)
        return SimpleNamespace(output_text="invalid JSON", id="fake", usage=None)
    client = SimpleNamespace(responses=SimpleNamespace(create=create))
    row = ia2_live.run_one(rows[0], schema, client=client)
    assert len(calls) == 1
    assert json.loads(calls[0]["input"])["ia1_interpretation"] == rows[0]["parsed_json"]
    assert row["request_id"] == rows[0]["request_id"]
    assert row["raw_json"] == "invalid JSON"
    assert row["outcome"] == "invalid_or_uncompiled"
    assert row["compiled"] is None


def test_guard_rejection_is_recorded_without_retry():
    schema = json.loads(ia2_live.SCHEMA_PATH.read_text())
    calls = []
    def create(**payload):
        calls.append(payload)
        raise RuntimeError("synthetic_provider_budget_guard_rejected")
    row = ia2_live.run_one(ia2_live.load_frozen_rows()[0], schema, client=SimpleNamespace(responses=SimpleNamespace(create=create)))
    assert len(calls) == 1
    assert row["outcome"] == "guard_rejected"
