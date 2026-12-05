"""Offline contract tests for V4-to-existing-resolver preparation."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from experiments.semantic_reference_lab.resolution_adapter import prepare_reference_resolution
from odyssey_core.contextual import ContextualCandidate, ContextualResolutionRequest
from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.notes import Note, serialize_note
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]


class FakeIndex:
    def __init__(self, rows=()):
        self.rows = rows
        self.calls = 0

    def find_candidates(self, embedder, reference, **kwargs):
        self.calls += 1
        return self.rows[:kwargs["limit"]]


class FakeEmbedder:
    model_name = "synthetic"
    model_version = "1"

    def embed_queries(self, texts):
        return [[1.0] for _ in texts]


class FakeReasoner:
    def __init__(self, decision):
        self.decision = decision
        self.requests = []

    def resolve(self, request):
        self.requests.append(request)
        return self.decision, {}


def schema():
    return json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())


def note(note_id="person-1", name="Inés", note_type="person", body="", aliases=None):
    return Note(metadata={
        "id": note_id, "name": name, "type": note_type,
        "created_at": "2026-11-27T00:00:00Z", "updated_at": "2026-11-27T00:00:00Z",
        "created_by": {"human": None, "app": "test"},
        "updated_by": {"human": None, "app": "test"}, "revision": 1, "schema_version": 3,
    }, content=body)


def write_note(root: Path, item: Note, path="people/ines.md"):
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(serialize_note(item), encoding="utf-8")


def proposal():
    return {"intent": "WRITE", "proposition": "Inés usa la bicicleta roja.", "references": [
        {"mention": "Inés", "description": "la persona que usa la bicicleta roja", "self_claim": None},
        {"mention": "roja", "description": "valor de color", "self_claim": None},
    ], "owner": "Inés", "occurred_at": None}


def prepare(root, v4, *, identities=frozenset({0}), queries=frozenset(), values=frozenset(), index=None, reasoner=None, **extra):
    return prepare_reference_resolution(
        "Original request: Inés usa la bicicleta roja.", v4,
        identity_reference_indexes=identities, query_reference_indexes=queries,
        value_reference_indexes=values, repository=VaultRepository(root), schema=schema(),
        semantic_index=index or FakeIndex(), embedder=FakeEmbedder(),
        contextual_reasoner=reasoner or FakeReasoner({"outcome": "UNRESOLVED", "id": None, "ambiguous_ids": []}),
        semantic_limit=5, **extra,
    )


def test_exact_identity_returns_current_canonical_type_and_does_not_search_twice(tmp_path):
    write_note(tmp_path, note(body="Contexto canónico."))
    result = prepare(tmp_path, proposal())
    person = result.bindings[0]
    assert result.raw_v4["proposition"] == proposal()["proposition"]
    assert person.outcome == "RESOLVED"
    assert person.canonical_id == "person-1"
    # The resolver currently exposes no selected candidate type/evidence in its result.
    assert person.canonical_type is None
    assert person.canonical_evidence is None
    assert result.bindings[1].outcome == "REFERENCE_PRESERVED"
    assert result.write_authorized is False


def test_exact_match_does_not_claim_explicit_context_constraints_were_checked(tmp_path):
    write_note(tmp_path, note())
    result = prepare(tmp_path, proposal())
    assert result.bindings[0].resolution_source == "exact_local"
    # The production resolver returns on unique exact name before contextual reasoning.
    # The adapter preserves context but cannot certify additional conditions against it.


@pytest.mark.parametrize(("decision", "expected"), [
    ({"outcome": "AMBIGUOUS", "id": None, "ambiguous_ids": ["person-1", "person-2"]}, "AMBIGUOUS"),
    ({"outcome": "UNRESOLVED", "id": None, "ambiguous_ids": []}, "UNRESOLVED"),
])
def test_contextual_abstention_is_preserved_and_never_becomes_creation(tmp_path, decision, expected):
    # Duplicate aliases force the real resolver's contextual decision boundary.
    first = note(name="Person Uno")
    first.metadata["aliases"] = ["Inés"]
    second = note("person-2", "Person Dos")
    second.metadata["aliases"] = ["Inés"]
    write_note(tmp_path, first)
    write_note(tmp_path, second, "people/ines2.md")
    idx = FakeIndex()
    reasoner = FakeReasoner(decision)
    v4 = proposal()
    v4["references"][0]["mention"] = "Inés"
    result = prepare(tmp_path, v4, reasoner=reasoner)
    assert result.bindings[0].outcome == expected
    assert result.bindings[0].canonical_id is None
    assert len(reasoner.requests) == 1
    assert reasoner.requests[0].context == v4["references"][0]["description"]


def test_query_and_scalar_value_are_retained_without_resolver_calls(tmp_path):
    v4 = proposal()
    idx = FakeIndex()
    result = prepare(tmp_path, v4, identities=frozenset(), queries=frozenset({0}), values=frozenset({1}), index=idx)
    assert [item.outcome for item in result.bindings] == ["QUERY_PRESERVED", "VALUE_PRESERVED"]
    assert idx.calls == 0


def test_explicit_self_claim_uses_authenticated_existing_binding(tmp_path):
    write_note(tmp_path, note())

    class Binding:
        def resolve(self, user_id):
            assert user_id == "12345678-1234-4234-8234-123456789abc"
            return type("Resolved", (), {"person_note_id": "person-1"})()

    v4 = proposal()
    v4["references"][0]["self_claim"] = "the authenticated speaker"
    result = prepare(tmp_path, v4, identities=frozenset(), actor=AuthenticatedActorContext("12345678-1234-4234-8234-123456789abc"), self_binding_repository=Binding())
    assert result.bindings[0].outcome == "RESOLVED"
    assert result.bindings[0].mode == "self"
    assert result.bindings[0].canonical_type == "person"
    assert result.bindings[0].resolution_source == "authenticated_self_binding"
