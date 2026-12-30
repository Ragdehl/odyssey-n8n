"""Hefesto real-case retrieval (user request 21/12/2026), synthetic histories only.

A case is read from the actor's own conversation root: exact message, answer, write receipt and
observable diagnostics. Another account cannot reach it, nothing is written to the history, and
an attached case reaches the evolve turn as context.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import pytest

from odyssey_core.forge import ForgeDraftRepository, ForgeError
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore
from odyssey_runtime import forge_cases
from odyssey_runtime.composition import RuntimeComposition
from odyssey_runtime.delivery_results import LocalDeliveryResultStore
from odyssey_runtime.forge import HefestoEvolver

ALEX = "0f3c6a1e-2b7d-4c8e-9a41-5d6e7f809a1b"
BEA = "7b2e9c4d-1a3f-4e5b-8c6d-9e0f1a2b3c4d"
SCHEMA = json.loads(
    (Path(__file__).parents[2] / "config/note-schema.json").read_text(encoding="utf-8")
)


def _history(state: Path) -> ConversationRootResolver:
    resolver = ConversationRootResolver(state)
    alex = LocalConversationStore(resolver.resolve(ALEX))
    alex.append_turn(
        request_id="req-dinner",
        role="user",
        text="Cena familiar el sábado con Bea",
        created_at="2026-12-20T20:00:00+01:00",
    )
    alex.append_turn(
        request_id="req-dinner",
        role="assistant",
        text="He anotado la cena en el calendario del sábado.",
        created_at="2026-12-20T20:00:40+01:00",
        status="completed",
        note_result_snapshot={
            "version": 2,
            "kind": "affected_notes",
            "executed_at": "2026-12-20T20:00:39+01:00",
            "note_ids": ["date:2026-12-26"],
            "total": 1,
            "truncated": False,
        },
    )
    alex.append_turn(
        request_id="req-read",
        role="user",
        text="¿Qué cenas tengo esta semana?",
        created_at="2026-12-21T09:00:00+01:00",
    )
    alex.append_turn(
        request_id="req-read",
        role="assistant",
        text="La cena familiar del sábado.",
        created_at="2026-12-21T09:00:10+01:00",
        status="completed",
    )
    store = LocalDeliveryResultStore(resolver.resolve(ALEX) / "delivery-results")
    store.save_incremental_diagnostic_trace(
        "req-dinner",
        store.fingerprint("Cena familiar el sábado con Bea", "main"),
        {
            "runtime_version": "3f89d040",
            "adapter": {
                "provider_calls": [
                    {
                        "name": "single_agent.plan",
                        "outcome": "completed",
                        "tools": [{"name": "search_semantic"}, {"name": "submit_plan"}],
                        "parsed_output": {"explanation": "Plan dated fact for Saturday."},
                        "input": {"secret": "tool arguments stay out"},
                    }
                ]
            },
        },
    )
    LocalConversationStore(resolver.resolve(BEA)).append_turn(
        request_id="req-bea",
        role="user",
        text="Cena con mis compañeros",
        created_at="2026-12-19T20:00:00+01:00",
    )
    return resolver


def _digest(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_cases_are_found_and_read_from_the_own_history_only(tmp_path):
    resolver = _history(tmp_path / "state")
    before = _digest(tmp_path / "state")
    alex_root = resolver.resolve(ALEX)

    found = forge_cases.find_cases(alex_root, query="cena")
    assert [row["request_id"] for row in found] == ["req-read", "req-dinner"]
    assert forge_cases.find_cases(alex_root, query="cena sábado bea") == [found[1]]
    assert forge_cases.find_cases(alex_root, query="compañeros") == []
    assert forge_cases.find_cases(alex_root, query="", request_id="req-dinner") == [found[1]]
    # Another account's request is not reachable from this root, by text or by ID.
    assert forge_cases.find_cases(alex_root, query="", request_id="req-bea") == []
    assert forge_cases.load_case(alex_root, "req-bea") is None

    case = forge_cases.load_case(alex_root, "req-dinner")
    assert case["message"] == "Cena familiar el sábado con Bea"
    assert case["answer"] == "He anotado la cena en el calendario del sábado."
    assert case["saved"] is True
    assert case["runtime_version"] == "3f89d040"
    assert case["diagnostics"]["available"] is True
    assert case["diagnostics"]["explanations"] == [
        {"stage": "single_agent.plan", "explanation": "Plan dated fact for Saturday."}
    ]
    assert case["diagnostics"]["stages"][0]["tools"] == ["search_semantic", "submit_plan"]
    assert "tool arguments stay out" not in json.dumps(case)

    read = forge_cases.load_case(alex_root, "req-read")
    assert read["saved"] is False  # an answer to a question is not a write receipt
    assert read["diagnostics"] == {"available": False, "explanations": [], "stages": []}
    assert read["runtime_version"] is None
    assert _digest(tmp_path / "state") == before  # retrieval writes nothing


def _runtime(tmp_path: Path, resolver, synthetic) -> RuntimeComposition:
    schema_path = tmp_path / "note-schema.json"
    schema_path.write_text(json.dumps(SCHEMA), encoding="utf-8")
    return RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=object(),
        canonical_schema=SCHEMA,
        forge_repository=ForgeDraftRepository(tmp_path / "forge.sqlite3"),
        hefesto_evolver=HefestoEvolver(synthetic=synthetic),
        forge_simulator=lambda schema, message, actor, use_vault: {
            "message": message,
            "state": "simulated",
            "effects": [],
        },
        canonical_schema_path=schema_path,
        publish_schema_indexes=lambda candidate: None,
        conversation_root_resolver=resolver,
    )


def _finish(runtime, actor, draft_id):
    from odyssey_core.local_conversations import ConversationRootResolver  # noqa: F401

    for _ in range(200):
        loaded = runtime.notes("forge_load", {"draft_id": draft_id}, authenticated_actor=actor)
        if loaded["job"]["state"] != "running":
            return loaded
        time.sleep(0.01)
    raise AssertionError("turn did not finish")


def test_an_attached_case_reaches_the_turn_and_tools_stay_in_the_account(tmp_path):
    from odyssey_runtime.composition import AuthenticatedActorContext

    resolver = _history(tmp_path / "state")
    seen = {}

    def synthetic(context, apply_changes, simulate, progress, cases):
        seen["attached"] = context["attached_cases"]
        seen["bea_by_id"] = cases["find"]("", "req-bea")
        seen["read"] = cases["read"]("req-dinner", "main")
        original = simulate([context["attached_cases"][0]["message"]], "published")
        return {
            "assistant_text": "Comparado con el caso original.",
            "explanation": "case simulated with the published schema",
            "goal": "Detect planned dinners as events.",
            "assessment": "not_met",
            "outcome": "no_change",
            "example_messages": [],
            "simulations": original,
            "cases": [seen["read"]],
        }

    runtime = _runtime(tmp_path, resolver, synthetic)
    alex = AuthenticatedActorContext(ALEX)
    bea = AuthenticatedActorContext(BEA)
    draft = runtime.notes(
        "forge_begin",
        {"draft_id": "evolve-c", "scope": {"kind": "evolve"}},
        authenticated_actor=alex,
    )
    # Bea cannot attach Alex's request, and Alex cannot attach an unknown one.
    bea_draft = runtime.notes(
        "forge_begin",
        {"draft_id": "evolve-b", "scope": {"kind": "evolve"}},
        authenticated_actor=bea,
    )
    with pytest.raises(ForgeError, match="case unavailable"):
        runtime.notes(
            "forge_case",
            {
                "draft_id": "evolve-b",
                "expected_revision": bea_draft["revision"],
                "request_id": "req-dinner",
                "conversation_id": "main",
            },
            authenticated_actor=bea,
        )
    attached = runtime.notes(
        "forge_case",
        {
            "draft_id": "evolve-c",
            "expected_revision": draft["revision"],
            "request_id": "req-dinner",
            "conversation_id": "main",
        },
        authenticated_actor=alex,
    )
    assert attached["history"][-1]["role"] == "case"
    assert attached["history"][-1]["case"]["message"] == "Cena familiar el sábado con Bea"

    runtime.notes(
        "forge_turn",
        {
            "draft_id": "evolve-c",
            "expected_revision": attached["revision"],
            "message": "Esperaba que la cena fuera un evento",
            "language": "es",
        },
        authenticated_actor=alex,
    )
    finished = _finish(runtime, alex, "evolve-c")
    entry = finished["history"][-1]
    assert entry["role"] == "assistant" and not entry.get("failed")
    assert seen["attached"][0]["request_id"] == "req-dinner"
    assert seen["bea_by_id"] == []  # the tool searches only Alex's history
    assert seen["read"]["saved"] is True
    assert entry["cases"][0]["request_id"] == "req-dinner"
    assert entry["simulations"][0]["schema"] == "published"


def test_cases_attach_only_to_evolve_drafts(tmp_path):
    from odyssey_runtime.composition import AuthenticatedActorContext

    resolver = _history(tmp_path / "state")
    runtime = _runtime(tmp_path, resolver, lambda *args: {})
    alex = AuthenticatedActorContext(ALEX)
    draft = runtime.notes(
        "forge_begin",
        {"draft_id": "guide-1", "scope": {"kind": "guide"}},
        authenticated_actor=alex,
    )
    with pytest.raises(ForgeError, match="schema-evolution"):
        runtime.notes(
            "forge_case",
            {
                "draft_id": "guide-1",
                "expected_revision": draft["revision"],
                "request_id": "req-dinner",
                "conversation_id": "main",
            },
            authenticated_actor=alex,
        )
