"""Reminder references follow the ordinary-note policy (Edgar, 26/12/2026), without the model.

Real RuntimeComposition with note-backed reminders and the injected test NoteSchema plus the
Reminders-managed type; the agent's turns are fixed plans. Covered: a new identity a reminder is
about is created and linked atomically; when the creation cannot happen the mention stays pending
with its origin; «Crear nueva nota» from that pending reference runs the same Hermes WRITE as a
fact's, with the original message as evidence; the reminder keeps its ID and fire state; exact
undo and replay.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from experiments.semantic_reference_lab import first_luna_live
from odyssey_core.identity_boundary import AuthenticatedActorContext, SelfBindingRepository
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore
from odyssey_core.notes import parse_note
from odyssey_core.reminder_notes import parse_pending
from odyssey_core.storage import VaultRepository
from odyssey_runtime import composition
from odyssey_runtime.single_agent import agent as agent_module
from odyssey_runtime.single_agent import planner as planner_module
from scripts import odyssey_mvp_fixtures as fixtures
from tests.core.test_context import KeywordEmbedder

ROOT = Path(__file__).parents[2]
ACTOR = AuthenticatedActorContext("00000000-0000-4000-8000-000000000001")
REMINDER_TYPE = next(
    t
    for t in json.loads((ROOT / "config/note-schema.json").read_text())["types"]
    if t["id"] == "reminder"
)


def _reminder_plan(new_type: str = "person") -> dict[str, Any]:
    return {
        "status": "completed",
        "units": [
            {
                "operation": "REMINDER",
                "fact": None,
                "instructions": [],
                "depends_on": [],
                "agent": None,
            }
        ],
        "references": [
            {
                "ref": "r0",
                "mention": "mi primo Unai",
                "self_claim": None,
                "cardinality": "single",
                "resolution": "new",
                "note_id": None,
                "member_ids": [],
                "candidate_ids": [],
                "new_name": "Unai",
                "new_type": new_type,
                "same_as_ref": None,
            }
        ],
        "facts": [],
        "properties": [
            {
                "target_ref": "r0",
                "field": "relationship_to_user",
                "op": "set",
                "value_json": '["primo"]',
                "unit": 0,
            }
        ],
        "mutations": [],
        "reminders": [
            {
                "unit": 0,
                "action": "create",
                "reminder_id": None,
                "text": "Llamar a {r0|mi primo Unai}",
                "at": "2026-11-15T10:00:00+01:00",
                "anchor_ref": None,
                "anchor_property": None,
                "anchor_time": None,
                "offsets": ["PT0S"],
                "recurrence_json": None,
                "link_refs": ["r0"],
                "confirmation": "Te lo recordaré mañana a las 10.",
            }
        ],
        "answer": None,
        "answer_status": None,
        "answer_member_ids": [],
        "clarification": None,
        "explanation": "a reminder about a new person",
        "write_confirmations": [],
    }


CREATION_PLAN = {
    "status": "completed",
    "units": [
        {"operation": "WRITE", "fact": None, "instructions": [], "depends_on": [], "agent": None}
    ],
    "references": [
        {
            "ref": "r0",
            "mention": "Unai",
            "self_claim": None,
            "cardinality": "single",
            "resolution": "new",
            "note_id": None,
            "member_ids": [],
            "candidate_ids": [],
            "new_name": "Unai",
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
            "value_json": '["primo"]',
            "unit": 0,
        }
    ],
    "mutations": [],
    "reminders": [],
    "answer": None,
    "answer_status": None,
    "answer_member_ids": [],
    "clarification": None,
    "explanation": "the original message says he is a cousin",
    "write_confirmations": [{"unit": 0, "text": "He creado la nota de Unai, tu primo."}],
}


def _git(vault: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=f", "-c", "user.email=f@example.invalid", *args],
        cwd=vault,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    schema = json.loads((ROOT / "tests/regression/schemas/write-enrichment.json").read_text())
    schema["types"].append(REMINDER_TYPE)
    vault = tmp_path / "vault"
    notes = [
        fixtures.FixtureNote(
            "people/alex-test.md", "alex-test", "Alex Test", "person", "Vivo en Logroño.\n"
        )
    ]
    for row in notes:
        (vault / row.path).parent.mkdir(parents=True, exist_ok=True)
        (vault / row.path).write_text(fixtures._markdown(row, schema), encoding="utf-8")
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
        "ODYSSEY_REMINDER_NOTES": "1",
        "ODYSSEY_TEST_CLOCK_NOW": "2026-11-14T12:00:00+01:00",
        "ODYSSEY_ACTOR": ACTOR.stable_user_id,
        "TZ": "Europe/Paris",
    }.items():
        monkeypatch.setenv(key, str(value))
    monkeypatch.setattr(composition, "FastEmbedTextEmbedder", lambda **kw: KeywordEmbedder())
    monkeypatch.setattr(planner_module, "_client", lambda: object())
    monkeypatch.setattr(first_luna_live, "_provider_client", lambda: object())
    plans: list[dict[str, Any]] = []
    calls: list[tuple[Any, ...]] = []

    def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        calls.append(args)
        return {"outcome": "accepted", "plan": json.loads(json.dumps(plans.pop(0)))}

    monkeypatch.setattr(agent_module.SingleAgent, "run", run)
    runtime = composition.build_runtime_from_environment()
    return {
        "runtime": runtime,
        "vault": vault,
        "plans": plans,
        "calls": calls,
        "state": tmp_path / "state",
    }


def _notes(vault: Path) -> dict[str, Any]:
    found = {}
    for path in vault.rglob("*.md"):
        if ".git" in path.parts:
            continue
        note = parse_note(path.read_text(encoding="utf-8"))
        found[str(path.relative_to(vault))] = note
    return found


def _by_type(vault: Path, note_type: str) -> list[Any]:
    return [n for n in _notes(vault).values() if n.metadata.get("type") == note_type]


def _say(world, text: str, request_id: str) -> dict[str, Any]:
    response = world["runtime"].execute_product(text, request_id, None, ACTOR)
    # The web boundary records the turn; here it is seeded as the P1 test does.
    root = ConversationRootResolver(world["state"]).resolve(ACTOR.stable_user_id)
    store = LocalConversationStore(root, "main")
    store.append_turn(
        request_id=request_id, role="user", text=text, created_at="2026-11-14T12:00:00+01:00"
    )
    store.append_turn(
        request_id=request_id,
        role="assistant",
        text="Hecho.",
        created_at="2026-11-14T12:00:00+01:00",
        status="completed",
    )
    return response


def test_a_new_identity_a_reminder_is_about_is_created_and_linked_in_one_request(world) -> None:
    world["plans"].append(_reminder_plan())
    response = _say(world, "Recuérdame mañana a las 10 llamar a mi primo Unai", "req-rem-1")
    assert response["status"] == "completed", response
    (reminder,) = _by_type(world["vault"], "reminder")
    people = [n for n in _by_type(world["vault"], "person") if n.metadata["name"] == "Unai"]
    assert len(people) == 1
    unai = people[0]
    assert unai.metadata.get("relationship_to_user") == ["primo"]
    assert reminder.metadata["about"] == [unai.metadata["id"]]
    assert parse_pending(reminder.content) == []
    assert reminder.metadata["name"] == "Llamar a mi primo Unai"  # no planner markers


def test_without_a_possible_creation_the_mention_stays_pending_with_its_origin(world) -> None:
    world["plans"].append(_reminder_plan(new_type="no-such-type"))
    response = _say(world, "Recuérdame mañana a las 10 llamar a mi primo Unai", "req-rem-2")
    assert response["status"] == "completed", response
    (reminder,) = _by_type(world["vault"], "reminder")
    assert not reminder.metadata.get("about")
    (pending,) = parse_pending(reminder.content)
    assert pending["mention"] == "mi primo Unai" and pending["candidate_ids"] == []
    assert pending["request_id"]
    assert not [n for n in _by_type(world["vault"], "person") if n.metadata["name"] == "Unai"]


def _manual(world, request_id: str) -> tuple[dict[str, Any], str]:
    (reminder,) = _by_type(world["vault"], "reminder")
    reminder_id = reminder.metadata["id"]
    detail = world["runtime"].notes("detail", {"note_id": reminder_id}, ACTOR)
    world["plans"].append(CREATION_PLAN)
    result = world["runtime"].notes(
        "create_note_for_reference",
        {
            "note_id": reminder_id,
            "fact_locator": None,
            "reference_index": 0,
            "new_note": {"type": "person", "name": "Unai"},
            "message": "Crear la nota «Unai» (Persona) para esta mención",
            "expected_revision": detail["mutation"]["revision"],
            "expected_source_hash": detail["mutation"]["source_hash"],
            "request_id": request_id,
        },
        ACTOR,
    )
    return result, reminder_id


def test_crear_nueva_nota_from_a_reminder_runs_the_hermes_write_and_keeps_its_state(world) -> None:
    world["plans"].append(_reminder_plan(new_type="no-such-type"))
    _say(world, "Recuérdame mañana a las 10 llamar a mi primo Unai", "req-rem-3")
    (reminder,) = _by_type(world["vault"], "reminder")
    store = world["runtime"].reminder_service.store
    store.mark_fire(
        "vault",
        reminder.metadata["id"],
        "fire-key-1",
        "snoozed",
        composition.datetime.fromisoformat("2026-11-14T12:00:00+01:00"),
        composition.datetime.fromisoformat("2026-11-14T12:30:00+01:00"),
    )
    before_fires = store.fire_states("vault")
    result, reminder_id = _manual(world, "req-create-1")
    assert result["operation"] == "note_created_for_reference"
    # Hermes got the original message of the reminder as evidence.
    core_context = json.loads(world["calls"][-1][2])
    assert core_context["original_message"] == "Recuérdame mañana a las 10 llamar a mi primo Unai"
    assert core_context["reminder"]["reminder_id"] == reminder_id
    (after,) = _by_type(world["vault"], "reminder")
    unai = next(n for n in _by_type(world["vault"], "person") if n.metadata["name"] == "Unai")
    assert after.metadata["id"] == reminder_id and after.metadata["about"] == [unai.metadata["id"]]
    assert parse_pending(after.content) == []
    assert unai.metadata.get("relationship_to_user") == ["primo"]
    assert store.fire_states("vault") == before_fires
    # Same request again: the recorded creation, never a second note.
    again = world["runtime"].notes(
        "create_note_for_reference",
        {
            "note_id": reminder_id,
            "fact_locator": None,
            "reference_index": 0,
            "new_note": {"type": "person", "name": "Unai"},
            "message": "x",
            "expected_revision": 0,
            "expected_source_hash": "",
            "request_id": "req-create-1",
        },
        ACTOR,
    )
    assert again["note_id"] == unai.metadata["id"]
    assert len([n for n in _by_type(world["vault"], "person") if n.metadata["name"] == "Unai"]) == 1
    # Exact undo: the reminder gets its pending mention back, the new note is soft-deleted.
    world["runtime"].notes(
        "undo_reference_creation",
        {"creation_request_id": "req-create-1", "request_id": "req-undo-1"},
        ACTOR,
    )
    (undone,) = _by_type(world["vault"], "reminder")
    assert not undone.metadata.get("about")
    assert [p["mention"] for p in parse_pending(undone.content)] == ["mi primo Unai"]
    unai_now = next(
        n for n in _notes(world["vault"]).values() if n.metadata["id"] == unai.metadata["id"]
    )
    assert unai_now.metadata.get("deleted") is True
    assert store.fire_states("vault") == before_fires


def test_a_write_unit_creates_the_identity_once_and_the_reminder_links_it(world) -> None:
    """REG live 26/12 (NO-MOTHER-r1): WRITE + REMINDER on the same new identity created it twice."""
    plan = _reminder_plan()
    plan["units"] = [
        {"operation": "WRITE", "fact": None, "instructions": [], "depends_on": [], "agent": None},
        {
            "operation": "REMINDER",
            "fact": None,
            "instructions": [],
            "depends_on": [],
            "agent": None,
        },
    ]
    plan["reminders"][0]["unit"] = 1
    plan["write_confirmations"] = [{"unit": 0, "text": "He creado la nota de Unai."}]
    world["plans"].append(plan)
    response = _say(world, "Recuérdame mañana a las 10 llamar a mi primo Unai", "req-rem-4")
    assert response["status"] == "completed", response
    people = [n for n in _by_type(world["vault"], "person") if n.metadata["name"] == "Unai"]
    assert len(people) == 1
    (reminder,) = _by_type(world["vault"], "reminder")
    assert reminder.metadata["about"] == [people[0].metadata["id"]]
    assert parse_pending(reminder.content) == []


def test_the_reminder_confirmation_is_shown_with_the_notes_it_created(world) -> None:
    world["plans"].append(_reminder_plan())
    response = _say(world, "Recuérdame mañana a las 10 llamar a mi primo Unai", "req-rem-5")
    assert response["message"] == "Te lo recordaré mañana a las 10."
