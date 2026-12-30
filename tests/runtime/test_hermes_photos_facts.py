"""REG-PHOTOS-188-FACT: a photo goes with the fact it is about, chosen by the planner (#188).

Mobile validation of 30/12/2026, reproduced with synthetic data:
- a visit with a photo also created a place note, and the photo was copied into that derived
  fact too, because Core attached every photo to every fact of the message;
- a short caption with a photo ended in a clarification, because no model knew a photo was there.

Through the real RuntimeComposition (queue, single-agent adapter, Core, vault) with the agent's
turn replaced by a fixed plan: no provider is called. What the model decides with the photo
context is semantic and needs a live run (not evaluated here).
"""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Any

import pytest

from experiments.semantic_reference_lab import first_luna_live
from odyssey_core import note_assets
from odyssey_core.identity_boundary import AuthenticatedActorContext, SelfBindingRepository
from odyssey_core.storage import VaultRepository
from odyssey_runtime import composition
from odyssey_runtime.single_agent import agent as agent_module
from odyssey_runtime.single_agent import planner as planner_module
from scripts import odyssey_mvp_fixtures as fixtures
from tests.core.test_context import KeywordEmbedder
from tests.runtime.test_reference_creation_runtime import CASES, _git

ACTOR = AuthenticatedActorContext("00000000-0000-4000-8000-000000000001")


def _plan(photos_of_main: list[str]) -> dict[str, Any]:
    """A visit with an existing person and a new place: one WRITE, two facts."""
    return {
        "status": "completed",
        "units": [
            {
                "operation": "WRITE",
                "fact": None,
                "instructions": [],
                "depends_on": [],
                "agent": None,
            }
        ],
        "references": [
            {
                "ref": "r0",
                "mention": "Noelia",
                "self_claim": None,
                "cardinality": "single",
                "resolution": "existing",
                "note_id": "noelia-codina",
                "member_ids": [],
                "candidate_ids": [],
                "new_name": None,
                "new_type": None,
                "same_as_ref": None,
            },
            {
                "ref": "r1",
                "mention": "la plaza del Reloj",
                "self_claim": None,
                "cardinality": "single",
                "resolution": "new",
                "note_id": None,
                "member_ids": [],
                "candidate_ids": [],
                "new_name": "Plaza del Reloj",
                "new_type": "location",
                "same_as_ref": None,
            },
        ],
        "facts": [
            {
                "destination": "calendar",
                "calendar_date": "2026-11-14",
                "only_if_new": False,
                "text": "{r0|Noelia} y yo estuvimos esta mañana en {r1|la plaza del Reloj}.",
                "unit": 0,
                "self_participant": False,
                "attachments": photos_of_main,
            },
            {
                "destination": "r1",
                "calendar_date": None,
                "only_if_new": True,
                "text": "Plaza con un reloj en la fachada.",
                "unit": 0,
                "self_participant": False,
                "attachments": [],
            },
        ],
        "properties": [],
        "mutations": [],
        "answer": None,
        "answer_status": None,
        "answer_member_ids": [],
        "clarification": None,
        "explanation": "A visit today with an existing person to a new place.",
        "write_confirmations": [{"unit": 0, "text": "He registrado la visita."}],
        "reminders": [],
    }


def _photo() -> str:
    from PIL import Image

    output = io.BytesIO()
    Image.new("RGB", (320, 240), (40, 120, 200)).save(output, format="JPEG")
    return base64.b64encode(output.getvalue()).decode()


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
    monkeypatch.setattr(first_luna_live, "_provider_client", lambda: object())
    state: dict[str, Any] = {"calls": [], "plan": _plan(["foto1"])}

    def run(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        state["calls"].append(args)
        return {"outcome": "accepted", "plan": json.loads(json.dumps(state["plan"]))}

    monkeypatch.setattr(agent_module.SingleAgent, "run", run)
    state["runtime"] = composition.build_runtime_from_environment()
    state["vault"] = vault
    return state


def _notes_with(vault: Path, text: str) -> list[str]:
    return sorted(
        str(path.relative_to(vault))
        for path in vault.rglob("*.md")
        if ".git" not in path.parts and text in path.read_text(encoding="utf-8")
    )


def test_the_photo_goes_only_with_the_fact_the_plan_names(world) -> None:
    vault = world["vault"]
    stored = note_assets.store(vault, "image/jpeg", _photo())
    message = "Esta mañana con Noelia en la plaza del Reloj."
    result = world["runtime"].execute_product(
        message, "r-visit", "t1", ACTOR, None, attachments=[stored.name]
    )
    assert result["status"] == "completed", result

    # The agent knew a photo came with the message, by its order only; the text is unchanged.
    user_request, _context, core_context = world["calls"][0][:3]
    assert user_request == message
    event = json.loads(core_context)
    assert event["core_event"] == "message_photos" and event["photos"] == ["foto1"]
    assert stored.name not in core_context

    # The main fact carries the photo; the new place's derived fact does not.
    with_photo = _notes_with(vault, f"(assets/{stored.name})")
    assert len(with_photo) == 1 and with_photo == _notes_with(vault, "plaza del Reloj")
    place = _notes_with(vault, "Plaza con un reloj en la fachada.")
    assert len(place) == 1 and "assets/" not in (vault / place[0]).read_text(encoding="utf-8")
    # One physical copy: the bytes were stored once, before the request, and never copied.
    assert sorted(p.name for p in (vault / "assets").iterdir()) == [stored.name]


def test_without_photos_the_agent_gets_no_photo_context_and_facts_get_none(world) -> None:
    world["plan"] = _plan([])
    result = world["runtime"].execute_product(
        "Esta mañana con Noelia en la plaza del Reloj.", "r-plain", "t1", ACTOR, None
    )
    assert result["status"] == "completed", result
    assert len(world["calls"][0]) == 2  # message and conversation, nothing else
    assert _notes_with(world["vault"], "assets/") == []


def test_a_photo_no_fact_is_about_stays_in_the_chat_and_unknown_names_are_ignored(world) -> None:
    vault = world["vault"]
    stored = note_assets.store(vault, "image/jpeg", _photo())
    world["plan"] = _plan(["foto2", "../x.md"])  # no such photo in this message
    result = world["runtime"].execute_product(
        "Esta mañana con Noelia en la plaza del Reloj.",
        "r-none",
        "t1",
        ACTOR,
        None,
        attachments=[stored.name],
    )
    assert result["status"] == "completed", result
    assert _notes_with(vault, "assets/") == []
