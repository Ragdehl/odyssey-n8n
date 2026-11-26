"""Independent offline contract tests; no provider, vault, Core, or prompt involved."""

import pytest

from experiments.semantic_reference_lab import evaluate_interpretation
from experiments.semantic_reference_lab.contract import ContractError


def proposal(proposition="The proposition as supplied.", references=None, **extra):
    value = {
        "intent": "record",
        "proposition": proposition,
        "occurred_at": "2031-04-05",
        "owner": {"description": "the semantic owner"},
        "references": references or [
            {"mention": "⟦r1⟧", "description": "the referenced entity"}
        ],
    }
    value.update(extra)
    return value


def resolved(description, context):
    return {"outcome": "RESOLVED", "id": "canonical-1", "candidate_ids": ["canonical-1"]}


def self_ok(claim, actor):
    return actor.get("self_id") if claim == "authenticated-self" else None


def test_proposal_and_reference_context_reach_injected_resolver_unchanged():
    proposal_value = proposal(references=[{
        "mention": "⟦rel⟧",
        "description": "the colleague connected through the described relation",
        "type_hint": "person",
        "type_hint_source": "inferred",
        "relation_context": {"description": "member of the mentioned group"},
    }])
    received = []

    def resolver(description, context):
        received.append((description, context))
        return resolved(description, context)

    result = evaluate_interpretation(
        proposal_value, resolver=resolver, actor={"self_id": "actor-self"}, verify_self=self_ok
    )
    assert result.status == "RESOLVER_REPORTED_MATCHES"
    assert result.proposition is proposal_value["proposition"]
    assert result.owner == proposal_value["owner"]
    assert result.occurred_at == proposal_value["occurred_at"]
    assert received[0][0] == proposal_value["references"][0]["description"]
    assert received[0][1]["reference"] == proposal_value["references"][0]
    assert received[0][1]["owner"] == proposal_value["owner"]
    assert received[0][1]["occurred_at"] == proposal_value["occurred_at"]


@pytest.mark.parametrize("language", ["es", "fr", "en"])
def test_wording_variants_are_data_and_not_interpreted_by_harness(language):
    texts = {
        "es": "No dijo que Lucía hubiera aceptado; quizá lo proponga mañana.",
        "fr": "Elle n'a pas dit que Lucía avait accepté; elle le proposera peut-être demain.",
        "en": "She did not say Lucía had accepted; perhaps she will propose it tomorrow.",
    }
    value = proposal(texts[language])
    result = evaluate_interpretation(value, resolver=resolved, actor={}, verify_self=self_ok)
    assert result.proposition == texts[language]
    assert not result.write_authorized
    assert result.blocks_write


def test_reference_order_permutation_preserves_each_reference_and_is_not_semantic_order():
    first = {"mention": "⟦a⟧", "description": "source entity"}
    second = {"mention": "⟦b⟧", "description": "related entity", "relation_context": "related to source"}
    proposals = [proposal(references=[first, second]), proposal(references=[second, first])]
    seen = []
    def resolver(description, context):
        seen.append((description, context["reference"]["mention"]))
        return {"outcome": "RESOLVED", "id": context["reference"]["mention"], "candidate_ids": [context["reference"]["mention"]]}
    results = [evaluate_interpretation(p, resolver=resolver, actor={}, verify_self=self_ok) for p in proposals]
    assert all(not r.write_authorized and r.blocks_write for r in results)
    assert set(seen) == {("source entity", "⟦a⟧"), ("related entity", "⟦b⟧")}


def test_unknown_schema_type_hint_is_forwarded_without_type_branching():
    ref = {"mention": "⟦x⟧", "description": "an entity described by a novel test schema", "type_hint": "specimen", "type_hint_source": "explicit"}
    captured = []
    result = evaluate_interpretation(proposal(references=[ref]), resolver=lambda d, c: (captured.append(c["reference"]) or resolved(d, c)), actor={}, verify_self=self_ok)
    assert not result.write_authorized
    assert result.blocks_write
    assert captured == [ref]


def test_negation_attribution_and_modality_remain_in_full_proposition():
    text = "Mara afirmó que el equipo no canceló la visita y quizá la reprograme."
    result = evaluate_interpretation(proposal(text), resolver=resolved, actor={}, verify_self=self_ok)
    assert result.proposition == text


@pytest.mark.parametrize("description", [
    "identifier property that distinguishes the existing entity",
    "a proposed new value, not an identifying property",
])
def test_identifier_evidence_and_new_value_are_forwarded_as_distinct_descriptions(description):
    ref = {"mention": "⟦value⟧", "description": description}
    seen = []
    evaluate_interpretation(proposal(references=[ref]), resolver=lambda d, c: (seen.append(d) or resolved(d, c)), actor={}, verify_self=self_ok)
    assert seen == [description]


def test_explicit_self_is_verified_against_actor_but_unstated_self_is_not_invented():
    no_claim = evaluate_interpretation(proposal(), resolver=resolved, actor={"self_id": "s1"}, verify_self=self_ok)
    assert no_claim.self_claims == ()
    declared = proposal(references=[{"mention": "⟦self⟧", "description": "the speaker", "self_claim": "authenticated-self"}])
    self_resolver = lambda d, c: {"outcome": "RESOLVED", "id": "s1", "candidate_ids": ["s1"]}
    yes = evaluate_interpretation(declared, resolver=self_resolver, actor={"self_id": "s1"}, verify_self=self_ok)
    assert yes.self_claims == ((0, "s1"),)
    assert not yes.write_authorized
    assert yes.blocks_write
    rejected = evaluate_interpretation(declared, resolver=self_resolver, actor={}, verify_self=self_ok)
    assert not rejected.write_authorized
    assert rejected.blocks_write
    assert rejected.status == "ABSTAIN"


@pytest.mark.parametrize("outcome", ["AMBIGUOUS", "UNRESOLVED"])
def test_ambiguous_or_missing_identity_never_authorizes_write(outcome):
    result = evaluate_interpretation(proposal(), resolver=lambda d, c: {"outcome": outcome, "id": None, "candidate_ids": ["a", "b"] if outcome == "AMBIGUOUS" else []}, actor={}, verify_self=self_ok)
    assert result.status == ("CLARIFY" if outcome == "AMBIGUOUS" else "ABSTAIN")
    assert not result.write_authorized
    assert result.blocks_write
    assert result.references[0].canonical_id is None


def test_resolver_cannot_claim_resolved_when_id_is_missing():
    result = evaluate_interpretation(proposal(), resolver=lambda d, c: {"outcome": "RESOLVED", "id": None}, actor={}, verify_self=self_ok)
    assert result.status == "ABSTAIN"
    assert result.references[0].outcome == "UNRESOLVED"
    assert not result.write_authorized
    assert result.blocks_write


def test_verified_self_claim_must_match_the_resolved_reference_identity():
    declared = proposal(references=[{"mention": "⟦self⟧", "description": "the speaker", "self_claim": "authenticated-self"}])
    result = evaluate_interpretation(declared, resolver=lambda d, c: {"outcome": "RESOLVED", "id": "someone-else"}, actor={"self_id": "s1"}, verify_self=self_ok)
    assert result.status == "ABSTAIN"
    assert result.blocks_write


def test_nested_reference_evidence_is_retained_for_resolution():
    nested = {"mention": "⟦nested⟧", "description": "the item within the group", "evidence": {"relation": "membership", "anchor": "⟦anchor⟧"}}
    captured = []
    evaluate_interpretation(proposal(references=[nested]), resolver=lambda d, c: (captured.append(c) or resolved(d, c)), actor={}, verify_self=self_ok)
    assert captured[0]["reference"]["evidence"] == nested["evidence"]


def test_duplicate_or_dangling_reference_structure_fails_closed():
    duplicated = proposal(references=[{"mention": "⟦same⟧", "description": "first"}, {"mention": "⟦same⟧", "description": "second"}])
    with pytest.raises(ContractError):
        evaluate_interpretation(duplicated, resolver=resolved, actor={}, verify_self=self_ok)
    dangling = proposal()
    dangling["references"] = [{"description": "missing marker"}]
    with pytest.raises(ContractError):
        evaluate_interpretation(dangling, resolver=resolved, actor={}, verify_self=self_ok)


def test_unbound_reference_in_proposition_never_licenses_a_write():
    input_data = proposal(proposition="⟦missing⟧ participated", references=[{"mention": "⟦existing⟧", "description": "a candidate"}])
    result = evaluate_interpretation(input_data, resolver=resolved, actor={}, verify_self=self_ok)
    assert result.status == "RESOLVER_REPORTED_MATCHES"
    assert result.blocks_write and not result.write_authorized
    # The harness does not yet verify that the proposition and bindings agree.


def test_unverified_owner_date_and_empty_reference_list_remain_non_writable():
    input_data = proposal(owner={"ref": "unresolved-owner"}, occurred_at=None)
    input_data["references"] = []
    result = evaluate_interpretation(input_data, resolver=resolved, actor={}, verify_self=self_ok)
    assert result.blocks_write and not result.write_authorized
    assert result.owner == {"ref": "unresolved-owner"}
    assert result.occurred_at is None
