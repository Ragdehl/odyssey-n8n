from __future__ import annotations

import json

import pytest

from experiments.semantic_reference_lab import luna_v5_log_live as runner


class FakeResponse:
    id = "resp-v5-test"
    usage = {"input_tokens": 100, "output_tokens": 20, "total_tokens": 120}
    output_text = (
        '{"intent":"WRITE","proposition":"claim","references":[],'
        '"occurred_at":null,"explanation":"The message asserts a claim."}'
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


def test_v5_schedule_is_45_full_cases_then_five_new_repeats_for_n14_h15():
    manifest = runner.load_manifest()
    rows = runner.schedule()
    assert len(manifest) == 45
    assert len(rows) == runner.TOTAL_CALLS == 55
    assert [row["case_id"] for row in rows[:45]] == list(manifest)
    assert all(row["phase"] == "full" for row in rows[:45])
    focused = rows[45:]
    assert [(row["case_id"], row["repetition"]) for row in focused] == [
        (case_id, repetition)
        for repetition in range(1, 6)
        for case_id in ("N14", "H15")
    ]


def test_v5_payload_is_ownerless_and_preserves_the_frozen_runtime_contract():
    payload = runner.payload("Iris es la usuaria del patinete amarillo.")
    assert payload["model"] == "gpt-5.6-luna"
    assert payload["reasoning"] == {"effort": "low"}
    assert payload["max_output_tokens"] == 4096
    assert payload["store"] is False
    schema = payload["text"]["format"]["schema"]
    assert "owner" not in schema["properties"]
    assert "owner" not in schema["required"]
    assert schema["required"][-1] == "explanation"
    assert payload["instructions"] == runner.EFFECTIVE_PROMPT


def test_runner_preserves_raw_json_separates_explanation_and_refuses_overwrite(tmp_path):
    output = tmp_path / "batch.jsonl"
    client = FakeClient()
    rows = runner.run(0, 1, output, client=client)
    assert len(client.responses.calls) == 1
    assert rows[0]["request_id"].startswith("luna-v5-log-20261128-")
    assert rows[0]["outcome"] == "json_response"
    assert rows[0]["raw_json"] == FakeResponse.output_text
    assert json.loads(rows[0]["semantic_output"]) == {
        "intent": "WRITE", "proposition": "claim", "references": [], "occurred_at": None
    }
    assert rows[0]["explanation"] == "The message asserts a claim."
    assert rows[0]["usage"] == FakeResponse.usage
    with pytest.raises(FileExistsError, match="output_exists_refusing_overwrite"):
        runner.run(0, 1, output, client=FakeClient())


@pytest.mark.parametrize("start,count", [(-1, 1), (0, 0), (0, 6), (54, 2), (55, 1)])
def test_batches_are_limited_to_five_and_schedule_bounds(start, count, tmp_path):
    with pytest.raises(ValueError, match="batch_must_be_within_schedule"):
        runner.run(start, count, tmp_path / "batch.jsonl", client=FakeClient())
