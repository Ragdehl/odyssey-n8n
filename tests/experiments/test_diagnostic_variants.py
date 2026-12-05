"""Offline contracts for isolated Luna V4-log and Atlas C-log requests."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from experiments.semantic_reference_lab import contextual_ablation, diagnostic_live, diagnostic_variants
from experiments.semantic_reference_lab import first_luna_live

ROOT = Path(__file__).resolve().parents[2]
ATLAS_SOURCE = ROOT / "docs/experiments/results/live-resolution-c-backlinks-20261127"
V4_PROMPT_SHA = "09689ccc61597165eda5b5467205ac9b7a3590e470143c5667a9954171f11e7b"
CASES_SHA = "9134f80322f3f7b600c559ecf4b23a6e8e0db22c1387e85de9c3555070a914c4"
MINIMAL_SCHEMA_SHA = "f66c5a686d0dc67dc5b262b6b1cd7da6f6b419c44127474a8b4db81505ece9aa"


def test_luna_v4_log_preserves_frozen_inputs_model_effort_and_output_ceiling():
    cases = first_luna_live.load_cases(diagnostic_live.LUNA_CASES)
    assert len(cases) == 45
    assert hashlib.sha256(diagnostic_live.LUNA_CASES.read_bytes()).hexdigest() == CASES_SHA
    v4_prompt = ROOT / "experiments/semantic_reference_lab/first_luna_prompt_v4.txt"
    assert hashlib.sha256(v4_prompt.read_bytes()).hexdigest() == V4_PROMPT_SHA
    base_schema = first_luna_live.response_schema("minimal")
    assert diagnostic_variants._hash(base_schema) == MINIMAL_SCHEMA_SHA
    for case in cases:
        payload = diagnostic_variants.luna_payload(case["text"])
        assert payload["model"] == "gpt-5.6-luna"
        assert payload["reasoning"] == {"effort": "low"}
        assert payload["max_output_tokens"] == first_luna_live.MAX_OUTPUT_TOKENS
        expected_input = (
            f"Fixed reference time: {first_luna_live.FIXED_TIME.isoformat()} (Europe/Paris).\n"
            f"User message:\n{case['text']}"
        )
        assert payload["input"] == expected_input
        schema = payload["text"]["format"]["schema"]
        assert {**schema, "properties": {k: v for k, v in schema["properties"].items() if k != "explanation"},
                "required": [k for k in schema["required"] if k != "explanation"]} == base_schema
        assert schema["required"][-1] == "explanation"


def test_atlas_c_log_replays_exact_46_frozen_c_backlinks_calls():
    calls, hashes = contextual_ablation.frozen_calls(ATLAS_SOURCE)
    assert len(calls) == 46
    assert hashes
    for call in calls:
        request, payload = diagnostic_variants.atlas_payload(call)
        _, base = contextual_ablation.effective_payload(call, "C")
        assert payload["model"] == base["model"] == "gpt-5.6-luna"
        assert payload["reasoning"] == base["reasoning"] == {"effort": "medium"}
        assert payload["max_output_tokens"] == base["max_output_tokens"] == 512
        assert payload["input"][-1] == base["input"][-1]
        assert diagnostic_variants._hash(payload["input"][-1]["content"].encode()) == call["request"]["effective_input_sha256"]
        assert payload["input"][-1]["content"] == base["input"][-1]["content"]
        assert json.loads(payload["input"][-1]["content"].split("\n", 1)[1]) == json.loads(
            base["input"][-1]["content"].split("\n", 1)[1]
        )
        assert [c.id for c in request.candidates] == [c["id"] for c in call["request"]["candidates"]]
        assert [c.evidence for c in request.candidates] == [c["evidence"] for c in call["request"]["candidates"]]
        assert payload["text"]["format"]["schema"] == base["text"]["format"]["schema"] | {
            "properties": base["text"]["format"]["schema"]["properties"] | {"explanation": {"type": "string"}},
            "required": base["text"]["format"]["schema"]["required"] + ["explanation"],
        }
        assert payload["input"][0]["content"].replace(
            "Return the requested decision with a concise evidence-based explanation. Do not provide hidden reasoning.",
            "Return only the requested decision.", 1
        ) == base["input"][0]["content"]


def test_diagnostic_is_removed_before_atlas_functional_validation(monkeypatch):
    from odyssey_core import contextual
    observed = {}

    def validate(value, candidates):
        observed["value"] = value
        assert "explanation" not in value
        return contextual.ContextualResolutionDecision(value["outcome"], value["id"], tuple(value["ambiguous_ids"]))

    monkeypatch.setattr(contextual, "validate_contextual_decision", validate)
    decision, explanation, _ = diagnostic_variants.strip_atlas_explanation(
        {"outcome": "UNRESOLVED", "id": None, "ambiguous_ids": [], "explanation": "No candidate is supported."},
        frozenset(),
    )
    assert observed["value"] == decision
    assert explanation == "No candidate is supported."


def test_luna_diagnostic_is_separated_from_functional_json():
    functional, explanation = diagnostic_variants.strip_luna_explanation(
        '{"intent":"READ","proposition":"Find it","references":[],"owner":null,"occurred_at":null,"explanation":"The request asks for retrieval."}'
    )
    assert json.loads(functional) == {
        "intent": "READ", "proposition": "Find it", "references": [], "owner": None, "occurred_at": None
    }
    assert explanation == "The request asks for retrieval."


def test_live_runners_refuse_frozen_input_drift_and_repeated_cases(tmp_path):
    import pytest
    cases = diagnostic_live._frozen_luna_cases()
    assert len(cases) == 45
    (tmp_path / "previous.jsonl").write_text(json.dumps({"case_id": cases[0]["case_id"]}) + "\n")
    with pytest.raises(FileExistsError, match="retries are disabled"):
        diagnostic_live.run_luna(0, 1, tmp_path, client=object())

    first_call = contextual_ablation.frozen_calls(ATLAS_SOURCE)[0][0]
    (tmp_path / f"call-000-{first_call['case_id']}-r{first_call['reference_index']}.json").write_text("{}")
    with pytest.raises(FileExistsError, match="retries are disabled"):
        diagnostic_live.run_atlas(0, 1, tmp_path, client=object())
