"""«Crear nueva nota» with Hermes through the real RuntimeComposition, without the model.

The agent's turn is the plan recorded live on 26/12/2026 for the regression case
REG-CREATE-REF-J1-UNCLE-PARTNER (synthetic fixture); everything else is product code: the notes
boundary, the queued WRITE, Core's atomic batch, the creation record, replay and undo. Two runtime
defects (schema and note-id access) surfaced only in live runs before this test existed.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from experiments.semantic_reference_lab import first_luna_live
from odyssey_core.atomic_facts import parse_atomic_facts
from odyssey_core.direct_note_mutations import DirectNoteMutationError
from odyssey_core.identity_boundary import AuthenticatedActorContext, SelfBindingRepository
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore
from odyssey_core.notes import parse_note
from odyssey_core.storage import VaultRepository
from odyssey_runtime import composition
from odyssey_runtime.single_agent import agent as agent_module
from odyssey_runtime.single_agent import planner as planner_module
from scripts import odyssey_mvp_fixtures as fixtures
from tests.core.test_context import KeywordEmbedder

ROOT = Path(__file__).parents[2]
CASES = ROOT / "tests/regression/cases/reference-create-note.json"
ACTOR = AuthenticatedActorContext("00000000-0000-4000-8000-000000000001")
RECORDED_PLAN = {
    "status": "completed",
    "units": [
        {"operation": "WRITE", "fact": None, "instructions": [], "depends_on": [], "agent": None}
    ],
    "references": [
        {
            "ref": "r0",
            "mention": "Rafa",
            "self_claim": None,
            "cardinality": "single",
            "resolution": "new",
            "note_id": None,
            "member_ids": [],
            "candidate_ids": [],
            "new_name": "Rafa",
            "new_type": "person",
            "same_as_ref": None,
        }
    ],
    "facts": [],
    "properties": [
        {
            "target_ref": "r0",
            "field": "relationship_to_user",
            "op": "set",
            "value_json": '["tío"]',
            "unit": 0,
        }
    ],
    "mutations": [],
    "answer": None,
    "answer_status": None,
    "answer_member_ids": [],
    "clarification": None,
    "explanation": "«mi tío» establishes the relationship; the existing fact is not repeated.",
    "write_confirmations": [{"unit": 0, "text": "He creado la nota de Rafa, tu tío."}],
    "reminders": [],
}


def _git(vault: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=fixture", "-c", "user.email=f@example.invalid", *args],
        cwd=vault,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    data = json.loads(CASES.read_text(encoding="utf-8"))
    case = next(c for c in data["cases"] if c["id"] == "REG-CREATE-REF-J1-UNCLE-PARTNER")
    schema = json.loads((CASES.parent / data["schema_file"]).read_text(encoding="utf-8"))
    vault = tmp_path / "vault"
    for row in case["synthetic_notes"]:
        target = vault / row["path"]
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(fixtures._markdown(fixtures.FixtureNote(**row), schema), encoding="utf-8")
    _git(vault, "init", "--quiet")
    _git(vault, "add", ".")
    _git(vault, "commit", "--quiet", "-m", "synthetic baseline")
    schema_path = tmp_path / "note-schema.json"
    schema_path.write_text(json.dumps(schema), encoding="utf-8")
    for name in ("runtime", "state", "pending"):
        (tmp_path / name).mkdir()
    SelfBindingRepository(tmp_path / "state", VaultRepository(vault), schema).bind(
        ACTOR.stable_user_id, "alex-test"
    )
    for key, value in {
        "ODYSSEY_VAULT_ROOT": vault,
        "ODYSSEY_RUNTIME_ROOT": tmp_path / "runtime",
        "ODYSSEY_STATE_ROOT": tmp_path / "state",
        "ODYSSEY_PENDING_ROOT": tmp_path / "pending",
        "ODYSSEY_SCHEMA_PATH": schema_path,
        "ODYSSEY_SYNTHETIC_WRITE_PIPELINE": "1",
        "ODYSSEY_WRITE_PLANNER": "single_agent",
        "ODYSSEY_TEST_CLOCK_NOW": "2026-11-14T12:00:00+01:00",
        "ODYSSEY_ACTOR": ACTOR.stable_user_id,
        "TZ": "Europe/Paris",
    }.items():
        monkeypatch.setenv(key, str(value))
    monkeypatch.setattr(composition, "FastEmbedTextEmbedder", lambda **kw: KeywordEmbedder())
    monkeypatch.setattr(planner_module, "_client", lambda: object())
    # The write stages build their provider client at start; nothing here ever calls it.
    monkeypatch.setattr(first_luna_live, "_provider_client", lambda: object())
    calls: list[tuple[Any, ...]] = []

    def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(args)
        return {"outcome": "accepted", "plan": json.loads(json.dumps(RECORDED_PLAN))}

    monkeypatch.setattr(agent_module.SingleAgent, "run", run)
    runtime = composition.build_runtime_from_environment()
    store = LocalConversationStore(
        ConversationRootResolver(tmp_path / "state").resolve(ACTOR.stable_user_id), "main"
    )
    for request_id, text in (
        ("req-earlier", "Mi tío Rafa vive en Valencia."),
        (
            case["create_from_reference"]["history"][-1]["request_id"],
            "Ayer comí con mi tío Rafa y su pareja Noelia.",
        ),
    ):
        store.append_turn(
            request_id=request_id, role="user", text=text, created_at="2026-11-13T21:00:00+01:00"
        )
        store.append_turn(
            request_id=request_id,
            role="assistant",
            text="Anotado.",
            created_at="2026-11-13T21:00:00+01:00",
            status="completed",
        )
    return {"runtime": runtime, "vault": vault, "calls": calls}


def _payload(world: dict[str, Any], request_id: str) -> dict[str, Any]:
    detail = world["runtime"].notes("detail", {"note_id": "alex-test"}, ACTOR)
    raw = (world["vault"] / "people/alex-test.md").read_text(encoding="utf-8")
    fact = parse_atomic_facts(parse_note(raw).content)[0]
    return {
        "note_id": "alex-test",
        "fact_locator": fact.locator,
        "reference_index": 0,
        "new_note": {"type": "person", "name": "Rafa"},
        "message": "Crear la nota «Rafa» (Persona) para esta mención",
        "expected_revision": detail["mutation"]["revision"],
        "expected_source_hash": detail["mutation"]["source_hash"],
        "request_id": request_id,
    }


def _files(vault: Path) -> dict[str, str]:
    return {
        str(p.relative_to(vault)): p.read_text(encoding="utf-8")
        for p in vault.rglob("*.md")
        if ".git" not in p.parts
    }


def _source_reference(vault: Path) -> dict[str, Any]:
    raw = (vault / "people/alex-test.md").read_text(encoding="utf-8")
    return parse_atomic_facts(parse_note(raw).content)[0].references[0]


def test_confirmed_creation_runs_one_write_with_the_evidence_and_links_atomically(world) -> None:
    before = _files(world["vault"])
    response = world["runtime"].notes(
        "create_note_for_reference", _payload(world, "notes-c1"), ACTOR
    )

    # Hermes received the existing fact, the original message and the earlier turn.
    assert len(world["calls"]) == 1
    user_request, context, core_context = world["calls"][0][:3]
    evidence = json.loads(core_context)
    assert evidence["core_event"] == "confirmed_reference_creation"
    assert evidence["existing_fact"]["text"] == "Comí con mi tío Rafa y su pareja Noelia."
    assert evidence["original_message"] == "Ayer comí con mi tío Rafa y su pareja Noelia."
    assert any("Valencia" in json.dumps(turn, ensure_ascii=False) for turn in context)
    assert "Rafa" in user_request

    after = _files(world["vault"])
    created = sorted(set(after) - set(before))
    assert len(created) == 1
    note = parse_note(after[created[0]])
    assert (note.metadata["name"], note.metadata["type"]) == ("Rafa", "person")
    assert note.metadata["relationship_to_user"] == ["tío"]
    assert response["note_id"] == note.metadata["id"]
    assert response["details"]["undo"] == "reference_creation"
    assert response["message"]
    reference = _source_reference(world["vault"])
    assert reference.target_id == note.metadata["id"]
    # The original fact keeps its wording and is not recorded again anywhere.
    assert after["people/alex-test.md"].count("Comí con mi tío Rafa") == 1
    assert sum(text.count("Comí con mi tío Rafa") for text in after.values()) == 1
    # Other existing notes are untouched.
    assert {p for p in after if after[p] != before.get(p)} == {"people/alex-test.md", created[0]}


def test_same_request_returns_the_recorded_creation_and_a_new_request_cannot_create_twice(
    world,
) -> None:
    payload = _payload(world, "notes-c2")
    first = world["runtime"].notes("create_note_for_reference", payload, ACTOR)
    files = _files(world["vault"])
    again = world["runtime"].notes("create_note_for_reference", payload, ACTOR)
    assert again["note_id"] == first["note_id"] and len(world["calls"]) == 1
    assert _files(world["vault"]) == files
    with pytest.raises(DirectNoteMutationError):
        world["runtime"].notes(
            "create_note_for_reference", {**payload, "request_id": "notes-c3"}, ACTOR
        )
    with pytest.raises(DirectNoteMutationError):  # fresh tokens, but the reference is taken
        world["runtime"].notes("create_note_for_reference", _payload(world, "notes-c4"), ACTOR)
    assert _files(world["vault"]) == files and len(world["calls"]) == 1


def test_undo_restores_every_image_and_refuses_twice(world) -> None:
    before = _files(world["vault"])
    created = world["runtime"].notes(
        "create_note_for_reference", _payload(world, "notes-u1"), ACTOR
    )
    undone = world["runtime"].notes(
        "undo_reference_creation",
        {"creation_request_id": "notes-u1", "request_id": "notes-u2"},
        ACTOR,
    )
    assert undone["operation"] == "reference_creation_undone"
    reference = _source_reference(world["vault"])
    assert reference.target_id is None and reference.mention == "Rafa"
    assert reference.reason == "not_found"
    after = _files(world["vault"])
    strip = lambda text: [  # noqa: E731
        line for line in text.splitlines() if not line.startswith(("revision", "updated_"))
    ]
    assert strip(after["people/alex-test.md"]) == strip(before["people/alex-test.md"])
    removed = next(p for p in after if p not in before)
    assert parse_note(after[removed]).metadata.get("deleted") is True
    assert parse_note(after[removed]).metadata["id"] == created["note_id"]
    with pytest.raises(DirectNoteMutationError, match="UNDO_UNAVAILABLE"):
        world["runtime"].notes(
            "undo_reference_creation",
            {"creation_request_id": "notes-u1", "request_id": "notes-u3"},
            ACTOR,
        )


def test_undo_is_refused_after_a_later_change(world) -> None:
    world["runtime"].notes("create_note_for_reference", _payload(world, "notes-l1"), ACTOR)
    path = world["vault"] / "people/alex-test.md"
    path.write_text(path.read_text(encoding="utf-8") + "\nOtra línea.\n", encoding="utf-8")
    files = _files(world["vault"])
    with pytest.raises(DirectNoteMutationError, match="UNDO_UNAVAILABLE"):
        world["runtime"].notes(
            "undo_reference_creation",
            {"creation_request_id": "notes-l1", "request_id": "notes-l2"},
            ACTOR,
        )
    assert _files(world["vault"]) == files


def test_a_stale_view_creates_nothing_and_calls_no_model(world) -> None:
    payload = _payload(world, "notes-s1")
    path = world["vault"] / "people/alex-test.md"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    files = _files(world["vault"])
    with pytest.raises(DirectNoteMutationError, match="STALE_NOTE"):
        world["runtime"].notes("create_note_for_reference", payload, ACTOR)
    assert _files(world["vault"]) == files and world["calls"] == []


def test_another_persons_undo_record_is_not_reachable(world) -> None:
    world["runtime"].notes("create_note_for_reference", _payload(world, "notes-o1"), ACTOR)
    other = AuthenticatedActorContext("00000000-0000-4000-8000-000000000002")
    with pytest.raises(DirectNoteMutationError):
        world["runtime"].notes(
            "undo_reference_creation",
            {"creation_request_id": "notes-o1", "request_id": "notes-o2"},
            other,
        )
