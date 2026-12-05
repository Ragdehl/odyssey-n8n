"""Offline contract checks for the approved contextual ablation; no provider calls."""
import json

from experiments.semantic_reference_lab import contextual_ablation as experiment
from odyssey_core.contextual import ContextualProviderError


def test_all_frozen_calls_map_to_the_approved_45_cases_85_references():
    calls, hashes = experiment.frozen_calls()
    assert len(calls) == 46
    assert len({call["case_id"] for call in calls}) == 36
    assert set(hashes)
    assert all(call["request"]["candidates"] for call in calls)
    assert all(call["request"]["raw_decision"] for call in calls)


def test_variants_change_only_the_approved_context_and_system_axes():
    calls, _ = experiment.frozen_calls()
    call = calls[0]
    request_a, payload_a = experiment.effective_payload(call, "A")
    request_b, payload_b = experiment.effective_payload(call, "B")
    request_c, payload_c = experiment.effective_payload(call, "C")
    from odyssey_core.contextual import build_openai_payload
    original_payload = build_openai_payload(request_a, experiment.MODEL, reasoning_effort="medium", max_output_tokens=512)
    from odyssey_core.contextual import _LEGACY_SYSTEM_INSTRUCTIONS
    assert payload_a["input"][0]["content"] == _LEGACY_SYSTEM_INSTRUCTIONS
    assert payload_b["input"][0]["content"] == (
        _LEGACY_SYSTEM_INSTRUCTIONS + "\n\n" + experiment.SYSTEM_ADDENDUM
    )
    assert payload_c["input"][0] == payload_b["input"][0]
    assert payload_b["input"][-1] == original_payload["input"][-1]
    assert payload_b["input"][0] == payload_c["input"][0]
    original_evidence = json.loads(original_payload["input"][-1]["content"].split("\n", 1)[1])
    variant_a_evidence = json.loads(payload_a["input"][-1]["content"].split("\n", 1)[1])
    assert variant_a_evidence == original_evidence | {"context": call["description"]}
    assert request_a == request_b == request_c
    for payload in (payload_a, payload_b, payload_c):
        assert payload["model"] == "gpt-5.6-luna"
        assert payload["reasoning"] == {"effort": "medium"}
        assert payload["max_output_tokens"] == 512
        assert payload["text"] == original_payload["text"]
        assert payload["input"][-1]["content"].startswith("Resolve this already-extracted entity reference:\n")


def test_candidate_evidence_and_order_are_identical_in_all_variants():
    calls, _ = experiment.frozen_calls()
    for call in calls:
        rendered = []
        for variant in "ABC":
            request, payload = experiment.effective_payload(call, variant)
            rendered.append((
                [candidate.id for candidate in request.candidates],
                [candidate.evidence for candidate in request.candidates],
                payload["text"], payload["model"], payload["reasoning"],
            ))
        assert rendered[0] == rendered[1] == rendered[2]


def test_provider_infrastructure_errors_stop_but_local_contract_errors_can_continue():
    assert experiment._systemic_provider_error(ContextualProviderError("offline"))
    assert not experiment._systemic_provider_error(ValueError("invalid model JSON"))

