"""Tests for blind contextual requests and fail-closed Core validation."""

from __future__ import annotations

import json

import pytest

from odyssey_core.contextual import (
    SOL_FEW_SHOT_PROMPT_CACHE_KEY,
    ContextualCandidate,
    ContextualResolutionDecision,
    ContextualResolutionError,
    ContextualResolutionExample,
    ContextualResolutionRequest,
    build_openai_payload,
    validate_contextual_decision,
)


def request() -> ContextualResolutionRequest:
    """Return one synthetic contextual request with two plausible people."""
    return ContextualResolutionRequest(
        reference="the other Beatriz",
        context="Dinner with Xavi and his partner",
        entity_type="person",
        candidates=(
            ContextualCandidate("beatriz-alonso", "The user's spouse."),
            ContextualCandidate("beatriz-costa", "Xavi's partner."),
        ),
    )


def test_openai_payload_is_blind_and_uses_required_api_controls() -> None:
    """Exclude labels and case identity while enforcing privacy and output controls."""
    payload = build_openai_payload(request(), "gpt-5.6-luna")
    serialized = json.dumps(payload)

    assert payload["store"] is False
    assert payload["reasoning"] == {"effort": "medium"}
    assert payload["text"]["format"]["type"] == "json_schema"
    assert payload["text"]["format"]["strict"] is True
    assert "prompt_cache_key" not in payload
    assert "prompt_cache_options" not in payload
    assert "prompt_cache_breakpoint" not in json.dumps(payload)
    assert "expected" not in serialized.casefold()
    assert "case_id" not in serialized.casefold()
    assert "correct" not in serialized.casefold()
    assert "label_disputed" not in serialized.casefold()


def test_contextual_prompt_uses_approved_variant_c_addendum_only() -> None:
    """Keep the historical system text intact and append the approved general clarification."""
    from odyssey_core.contextual import (
        _LEGACY_SYSTEM_INSTRUCTIONS,
        _VARIANT_C_ADDENDUM,
    )

    payload = build_openai_payload(request(), "gpt-5.6-luna")
    system = payload["input"][0]["content"]

    assert system.startswith(_LEGACY_SYSTEM_INSTRUCTIONS)
    assert system == _LEGACY_SYSTEM_INSTRUCTIONS + "\n\n" + _VARIANT_C_ADDENDUM
    assert payload["model"] == "gpt-5.6-luna"
    assert payload["reasoning"] == {"effort": "medium"}
    assert payload["text"]["format"]["schema"]["required"] == [
        "outcome",
        "id",
        "ambiguous_ids",
    ]


def test_expected_labels_cannot_enter_payload_through_request_contract() -> None:
    """Keep benchmark truth outside the request type accepted by the provider builder."""
    assert set(ContextualResolutionRequest.__dataclass_fields__) == {
        "reference",
        "context",
        "entity_type",
        "candidates",
    }


def test_frozen_examples_are_compact_turns_and_evaluation_stays_blind() -> None:
    """Include labelled calibration turns without leaking evaluation identity or truth."""
    example = ContextualResolutionExample(
        request=request(),
        decision=ContextualResolutionDecision("RESOLVED", "beatriz-costa"),
    )
    evaluation = ContextualResolutionRequest(
        reference="EVALUATION-REFERENCE",
        context="EVALUATION-CONTEXT",
        entity_type="person",
        candidates=(ContextualCandidate("evaluation-candidate", "EVALUATION-EVIDENCE"),),
    )

    payload = build_openai_payload(evaluation, "gpt-5.6-luna", examples=(example,))
    turns = payload["input"]

    assert [turn["role"] for turn in turns] == ["system", "user", "assistant", "user"]
    assert json.loads(turns[2]["content"]) == {
        "outcome": "RESOLVED",
        "id": "beatriz-costa",
        "ambiguous_ids": [],
    }
    assert isinstance(turns[1]["content"], str)
    assert "prompt_cache_key" not in payload
    assert "prompt_cache_options" not in payload
    assert "prompt_cache_breakpoint" not in json.dumps(payload)
    assert "EVALUATION-REFERENCE" in turns[-1]["content"]
    assert "EVALUATION-CONTEXT" in turns[-1]["content"]
    assert "case_id" not in json.dumps(payload).casefold()


def test_frozen_prefix_breakpoint_marks_final_calibration_user_turn() -> None:
    """Mark only the final calibration user block and preserve the full few-shot sequence."""
    examples = tuple(
        ContextualResolutionExample(
            request=request(),
            decision=ContextualResolutionDecision("RESOLVED", "beatriz-costa"),
        )
        for _ in range(10)
    )

    payload = build_openai_payload(
        request(),
        "gpt-5.6-sol",
        examples=examples,
        prompt_cache_key=SOL_FEW_SHOT_PROMPT_CACHE_KEY,
    )
    uncached = build_openai_payload(request(), "gpt-5.6-sol", examples=examples)
    assert "prompt_cache_key" not in uncached
    assert "prompt_cache_options" not in uncached
    assert "prompt_cache_breakpoint" not in json.dumps(uncached)
    turns = payload["input"]
    breakpoints = [
        (index, block)
        for index, turn in enumerate(turns)
        for block in (turn["content"] if isinstance(turn["content"], list) else [])
        if "prompt_cache_breakpoint" in block
    ]

    assert payload["prompt_cache_key"] == SOL_FEW_SHOT_PROMPT_CACHE_KEY
    assert payload["prompt_cache_options"] == {"mode": "explicit"}
    assert len(breakpoints) == 1
    assert breakpoints[0][0] == len(turns) - 3
    assert turns[breakpoints[0][0]]["role"] == "user"
    assert turns[breakpoints[0][0] + 1]["role"] == "assistant"
    assert turns[breakpoints[0][0] + 1] == uncached["input"][breakpoints[0][0] + 1]
    assert turns[-1]["role"] == "user"
    assert isinstance(turns[-1]["content"], str)
    assert "prompt_cache_breakpoint" not in json.dumps(turns[-1])
    assert all(turn["role"] != "developer" for turn in turns)
    assert len(turns) == 22


def test_cache_configuration_does_not_change_semantic_prompt_or_contract() -> None:
    """Keep prompt meaning and output validation identical across cache configurations."""
    example = ContextualResolutionExample(
        request=request(), decision=ContextualResolutionDecision("RESOLVED", "beatriz-costa")
    )
    cached = build_openai_payload(
        request(),
        "gpt-5.6-sol",
        examples=(example,),
        prompt_cache_key=SOL_FEW_SHOT_PROMPT_CACHE_KEY,
    )
    changed_key = build_openai_payload(
        request(), "gpt-5.6-sol", examples=(example,), prompt_cache_key="another-stable-key"
    )
    uncached = build_openai_payload(request(), "gpt-5.6-sol", examples=(example,))

    def semantic_payload(payload):
        """Remove only cache transport metadata from one test payload."""
        normalized = json.loads(json.dumps(payload))
        normalized.pop("prompt_cache_key", None)
        normalized.pop("prompt_cache_options", None)
        for turn in normalized["input"]:
            if isinstance(turn["content"], list):
                turn["content"] = turn["content"][0]["text"]
        return normalized

    assert semantic_payload(cached) == semantic_payload(changed_key) == semantic_payload(uncached)
    for payload in (cached, changed_key, uncached):
        assert payload["store"] is False
        assert payload["reasoning"] == {"effort": "medium"}
        assert payload["text"] == uncached["text"]


@pytest.mark.parametrize(
    ("output", "message"),
    [
        ({"outcome": "RESOLVED", "id": "a"}, "invalid schema"),
        ({"outcome": "AMBIGUOUS", "id": None}, "invalid schema"),
        ({"outcome": "UNRESOLVED", "id": None}, "invalid schema"),
        ({"outcome": "MAYBE", "id": None, "ambiguous_ids": []}, "invalid outcome"),
        ({"outcome": "RESOLVED", "id": None, "ambiguous_ids": []}, "non-null"),
        ({"outcome": "AMBIGUOUS", "id": "a", "ambiguous_ids": ["a", "b"]}, "null ID"),
        ({"outcome": "AMBIGUOUS", "id": None, "ambiguous_ids": []}, "at least two"),
        ({"outcome": "AMBIGUOUS", "id": None, "ambiguous_ids": ["a"]}, "at least two"),
        (
            {"outcome": "AMBIGUOUS", "id": None, "ambiguous_ids": ["a", "a"]},
            "unique",
        ),
        (
            {"outcome": "AMBIGUOUS", "id": None, "ambiguous_ids": ["a", "outside"]},
            "outside",
        ),
        ({"outcome": "UNRESOLVED", "id": "a", "ambiguous_ids": []}, "null ID"),
        (
            {"outcome": "UNRESOLVED", "id": None, "ambiguous_ids": ["a", "outside"]},
            "outside",
        ),
        ({"outcome": "RESOLVED", "id": "outside", "ambiguous_ids": []}, "outside"),
        ({"outcome": "RESOLVED", "id": "a", "ambiguous_ids": ["a", "b"]}, "empty"),
        ({"outcome": "RESOLVED", "id": "a", "extra": True, "ambiguous_ids": []}, "schema"),
        (["RESOLVED", "a"], "schema"),
    ],
)
def test_invalid_model_output_fails_closed(output: object, message: str) -> None:
    """Reject malformed, inconsistent, and out-of-candidate model decisions."""
    with pytest.raises(ContextualResolutionError, match=message):
        validate_contextual_decision(output, {"a", "b"})


def test_contextual_decisions_preserve_all_supplied_candidates_without_a_cardinality_cap() -> None:
    candidates = tuple(
        ContextualCandidate(f"candidate-{index}", f"Evidence {index}")
        for index in range(5)
    )
    request_with_five = ContextualResolutionRequest(
        reference="the described person", context="synthetic evidence", entity_type="person",
        candidates=candidates,
    )
    payload = build_openai_payload(request_with_five, "gpt-5.6-luna")
    schema = payload["text"]["format"]["schema"]["properties"]["ambiguous_ids"]
    assert "maxItems" not in schema
    candidate_ids = {candidate.id for candidate in candidates}
    ids = [candidate.id for candidate in candidates]
    decision = validate_contextual_decision(
        {"outcome": "AMBIGUOUS", "id": None, "ambiguous_ids": ids}, candidate_ids
    )
    assert decision.ambiguous_ids == tuple(ids)
    unresolved = validate_contextual_decision(
        {"outcome": "UNRESOLVED", "id": None, "ambiguous_ids": [ids[0]]}, candidate_ids
    )
    assert unresolved.ambiguous_ids == (ids[0],)


def test_unresolved_can_keep_supplied_clarification_candidates() -> None:
    """Abstention may still expose safe supplied alternatives for a human choice."""
    decision = validate_contextual_decision(
        {"outcome": "UNRESOLVED", "id": None, "ambiguous_ids": ["a", "b"]},
        {"a", "b", "c"},
    )

    assert decision.outcome == "UNRESOLVED"
    assert decision.id is None
    assert decision.ambiguous_ids == ("a", "b")


@pytest.mark.parametrize(
    ("output", "outcome", "identity"),
    [
        ({"outcome": "RESOLVED", "id": "a", "ambiguous_ids": []}, "RESOLVED", "a"),
        (
            {"outcome": "AMBIGUOUS", "id": None, "ambiguous_ids": ["a", "b"]},
            "AMBIGUOUS",
            None,
        ),
        ({"outcome": "UNRESOLVED", "id": None, "ambiguous_ids": []}, "UNRESOLVED", None),
    ],
)
def test_valid_model_output_is_accepted(output: object, outcome: str, identity: str | None) -> None:
    """Accept each valid outcome only with its required ID semantics."""
    decision = validate_contextual_decision(output, {"a", "b"})

    assert decision.outcome == outcome
    assert decision.id == identity
