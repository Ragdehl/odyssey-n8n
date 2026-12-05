from __future__ import annotations

import json
import hashlib

import pytest

from experiments.semantic_reference_lab import diagnostic_variants, luna_stability_live as runner


class FakeResponse:
    id = "resp-stability-test"
    usage = {"input_tokens": 10, "output_tokens": 4, "total_tokens": 14}
    output_text = (
        '{"intent":"WRITE","proposition":"claim","references":[],'
        '"owner":null,"occurred_at":null,"explanation":"evidence"}'
    )


class FakeResponses:
    def __init__(self):
        self.calls = []

    def create(self, **payload):
        self.calls.append(payload)
        return FakeResponse()


class FakeClient:
    def __init__(self):
        self.responses = FakeResponses()


def test_schedule_is_complete_deterministic_and_interleaves_variants():
    rows = runner.schedule()
    assert len(rows) == 40
    assert rows == runner.schedule()
    assert {(r["case_id"], r["repetition"], r["variant"]) for r in rows} == {
        (case, repetition, variant)
        for case in runner.CASES
        for repetition in range(1, 6)
        for variant in runner.VARIANTS
    }
    for index in range(0, len(rows), 2):
        pair = rows[index:index + 2]
        assert pair[0]["case_id"] == pair[1]["case_id"]
        assert pair[0]["repetition"] == pair[1]["repetition"]
        assert set(row["variant"] for row in pair) == set(runner.VARIANTS)
    assert [r["variant"] for r in rows[:8]] == ["V4", "V4-log"] * 4
    assert [r["variant"] for r in rows[8:12]] == ["V4-log", "V4"] * 2


def test_full_manifest_schedule_has_one_pair_per_case_and_alternates_order():
    messages = runner.load_full_manifest()
    rows = runner.schedule(tuple(messages), repetitions=1)
    assert len(messages) == 45
    assert len(rows) == runner.FULL_TOTAL_CALLS == 90
    assert [rows[i]["variant"] for i in range(0, len(rows), 2)] == [
        "V4" if i % 2 == 0 else "V4-log" for i in range(45)
    ]
    assert all(rows[i]["case_id"] == rows[i + 1]["case_id"] for i in range(0, 90, 2))


def test_frozen_payloads_have_exact_prompt_schema_input_and_runtime_settings():
    runner.verify_frozen_inputs()
    for case_id, message in runner.MESSAGES.items():
        a, b = runner._payload(case_id, "V4"), runner._payload(case_id, "V4-log")
        assert a["instructions"] == runner.PROMPT_PATH.read_text(encoding="utf-8")
        assert b == diagnostic_variants.luna_payload(message)
        assert a["model"] == b["model"] == "gpt-5.6-luna"
        assert a["reasoning"] == b["reasoning"] == {"effort": "low"}
        assert a["max_output_tokens"] == b["max_output_tokens"] == 4096
        assert a["input"] == b["input"]
        assert runner._hash(a["text"]["format"]["schema"]) == runner.MINIMAL_SCHEMA_SHA256
        assert runner._hash(b["text"]["format"]["schema"]) == runner.V4_LOG_SCHEMA_SHA256
        assert hashlib.sha256(b["instructions"].encode()).hexdigest() == runner.V4_LOG_PROMPT_SHA256


def test_runner_preserves_raw_semantic_explanation_usage_and_unique_receipts(tmp_path):
    output = tmp_path / "batch.jsonl"
    client = FakeClient()
    rows = runner.run(0, 2, output, client=client)
    assert len(client.responses.calls) == 2
    assert client.responses.calls == [runner._payload("N14", "V4"), runner._payload("N14", "V4-log")]
    assert len({row["request_id"] for row in rows}) == 2
    assert rows[0]["variant"] == "V4" and rows[1]["variant"] == "V4-log"
    assert rows[0]["semantic_output"] == FakeResponse.output_text
    assert rows[1]["raw_json"] == FakeResponse.output_text
    assert json.loads(rows[1]["semantic_output"]) == {
        "intent": "WRITE", "proposition": "claim", "references": [], "owner": None, "occurred_at": None
    }
    assert rows[1]["explanation"] == "evidence"
    assert all(row["usage"] == FakeResponse.usage for row in rows)
    assert all(row["duration_seconds"] >= 0 for row in rows)
    assert len(output.read_text(encoding="utf-8").splitlines()) == 2
    with pytest.raises(FileExistsError, match="output_exists_refusing_overwrite"):
        runner.run(0, 2, output, client=FakeClient())


def test_full_manifest_runner_uses_literal_case_input_and_new_id_namespace(tmp_path):
    output = tmp_path / "batch.jsonl"
    client = FakeClient()
    rows = runner.run(0, 2, output, client=client, full_manifest=True)
    manifest = runner.load_full_manifest()
    assert rows[0]["case_id"] == rows[1]["case_id"]
    assert [row["variant"] for row in rows] == ["V4", "V4-log"]
    assert all(row["request"] == manifest[row["case_id"]] for row in rows)
    assert all(row["request_id"].startswith("luna-full-stability-20261128-") for row in rows)
    assert len({row["request_id"] for row in rows}) == 2


@pytest.mark.parametrize("start,count", [(-1, 1), (0, 0), (0, 6), (39, 2), (40, 1)])
def test_batches_are_bounded_to_schedule_and_five_calls(start, count, tmp_path):
    with pytest.raises(ValueError, match="batch_must_be_within_schedule"):
        runner.run(start, count, tmp_path / "x.jsonl", client=FakeClient())
