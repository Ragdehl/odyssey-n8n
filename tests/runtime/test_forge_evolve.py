"""Hefesto schema evolution (user request 21/12/2026), synthetic only.

The user explains an unexpected result; Hefesto proposes several compatible schema changes in
one draft, simulates the unchanged engine with the provisional schema on a disposable copy, and
refines. Nothing reaches the operational vault, indexes, state or schema until the user
approves publication; saving an example is a separate request through the ordinary chat.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import pytest

from odyssey_core.forge import (
    ForgeDraftRepository,
    ForgeError,
    compose_evolve_proposal,
    validate_scope_change,
)
from odyssey_core.notes import Note, parse_note, serialize_note
from odyssey_runtime import forge_simulation
from odyssey_runtime.composition import RuntimeComposition
from odyssey_runtime.forge import HefestoEvolver

ROOT = Path(__file__).resolve().parents[2]
LOCALES = ("es", "ca", "fr", "en")
EMPTY_CONSTRAINTS = {
    "enum": None,
    "format": None,
    "minimum": None,
    "maximum": None,
    "target_types": None,
    "unique_items": None,
    "hierarchy": None,
}


def _schema() -> dict:
    return json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def _event_definition_change(definition: str) -> dict:
    return {
        "kind": "edit_type",
        "type_id": "event",
        "type_proposal": {
            "id": "event",
            "name": "",
            "meaning": "",
            "definition": definition,
            "examples": [],
            "presentation": {
                "names": {locale: "" for locale in LOCALES},
                "short_descriptions": {locale: "" for locale in LOCALES},
            },
        },
        "facet_proposal": None,
        "property_proposals": [],
    }


def _participants_change() -> dict:
    return {
        "kind": "create_property",
        "type_id": "event",
        "type_proposal": None,
        "facet_proposal": None,
        "property_proposals": [
            {
                "id": "participants",
                "name": "Participants",
                "meaning": "People taking part.",
                "definition": "People who take part in the event, linked to their notes.",
                "value_type": "array[note]",
                "constraints": EMPTY_CONSTRAINTS | {"target_types": ["person"]},
                "format_label": "Notes",
                "presentation": {
                    "names": {locale: "Participants" for locale in LOCALES},
                    "short_descriptions": {locale: "People taking part." for locale in LOCALES},
                },
                "facet": None,
            }
        ],
    }


def _type(schema: dict, type_id: str) -> dict:
    return next(row for row in schema["types"] if row["id"] == type_id)


def test_one_evolve_draft_redefines_a_type_and_adds_a_linkable_property() -> None:
    published = _schema()
    candidate = compose_evolve_proposal(
        published,
        [
            _event_definition_change("A planned or past gathering at a time."),
            _participants_change(),
        ],
    )
    event, before = _type(candidate, "event"), _type(published, "event")
    assert event["description"] == "A planned or past gathering at a time."
    assert (
        event["name"] == before["name"]
        and event["presentation"]["names"] == (before["presentation"]["names"])
    ), "empty texts keep the existing ones"
    participants = next(row for row in event["properties"] if row["id"] == "participants")
    assert participants["value_type"] == "array[note]"
    assert participants["constraints"]["target_types"] == ["person"]
    assert participants["required"] is False and participants["filterable"] is True
    kept = {row["id"]: row for row in before["properties"]}
    for row in event["properties"]:
        if row["id"] in kept:
            assert row == kept[row["id"]], "existing properties, roles included, stay intact"
    assert validate_scope_change(published, candidate, {"kind": "evolve"}) is None
    assert published == _schema(), "composition never mutates the published schema"


def test_evolve_scope_refuses_storage_changes_and_managed_types() -> None:
    published = _schema()
    changed = json.loads(json.dumps(published))
    _type(changed, "event")["properties"][0]["value_type"] = "integer"
    with pytest.raises(ForgeError):
        validate_scope_change(published, changed, {"kind": "evolve"})
    managed = next(row for row in published["types"] if row.get("managed_by"))
    with pytest.raises(ForgeError):
        compose_evolve_proposal(
            published,
            [_event_definition_change("x") | {"type_id": managed["id"]}],
        )


def _note(path: Path, note_id: str, name: str, note_type: str, body: str = "", **props) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "id": note_id,
        "name": name,
        "type": note_type,
        "created_at": "2026-12-01T10:00:00+01:00",
        "updated_at": "2026-12-01T10:00:00+01:00",
        "created_by": {"human": None, "app": "test"},
        "updated_by": {"human": None, "app": "test"},
        "revision": 1,
        "schema_version": 3,
        **props,
    }
    path.write_text(serialize_note(Note(meta, body)), encoding="utf-8")


def _tree_digest(root: Path) -> dict[str, str]:
    return {
        str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _operational(tmp_path: Path) -> tuple[Path, Path]:
    vault, state = tmp_path / "vault", tmp_path / "state"
    _note(vault / "people/ana.md", "ana-test", "Ana Test", "person", "- Ana es mi hermana.\n")
    _note(vault / "people/self.md", "self-test", "Alex Test", "person")
    state.mkdir()
    (state / "self-bindings.json").write_text('{"bindings": []}\n', encoding="utf-8")
    (state / "operation-queue.sqlite3").write_bytes(b"real queue")
    return vault, state


def test_simulation_reports_effects_and_never_touches_the_operational_state(tmp_path) -> None:
    vault, state = _operational(tmp_path)
    before_vault, before_state = _tree_digest(vault), _tree_digest(state)
    seen = {}

    def runner(sandbox: Path, message: str, actor_id: str, request_id: str) -> dict:
        seen["schema"] = json.loads((sandbox / "note-schema.json").read_text(encoding="utf-8"))
        seen["files"] = sorted(p.name for p in (sandbox / "vault").rglob("*.md"))
        seen["state"] = sorted(p.name for p in (sandbox / "state").iterdir())
        # What the engine would do: create an event and add a fact to an existing note.
        _note(
            sandbox / "vault/events/cena.md",
            "cena-1",
            "Cena familiar",
            "event",
            "- Cena con [[people/ana|Ana Test]].\n",
            participants=["ana-test"],
        )
        ana = sandbox / "vault/people/ana.md"
        note = parse_note(ana.read_text(encoding="utf-8"))
        ana.write_text(serialize_note(Note(note.metadata, note.content + "- Vendrá a cenar.\n")))
        return {"status": "completed", "product_outcome": "applied", "message": "Guardado."}

    schema = compose_evolve_proposal(_schema(), [_participants_change()])
    result = forge_simulation.simulate(
        vault, state, "actor-1", schema, "Cena con Ana el día 24", use_vault=True, runner=runner
    )

    assert result["state"] == "simulated" and result["context"] == "user_notes"
    assert seen["files"] == ["ana.md", "self.md"], "the user's notes were copied by choice"
    assert seen["state"] == ["pending", "self-bindings.json"], "only identity bindings"
    assert any(f["id"] == "participants" for f in _type(seen["schema"], "event")["properties"])
    effects = {row["note_id"]: row for row in result["effects"]}
    assert effects["cena-1"]["change"] == "created"
    assert {
        "property": "participants",
        "before": None,
        "after": ["ana-test"],
        "after_names": ["Ana Test"],
    } in effects["cena-1"]["property_changes"]
    assert effects["ana-test"]["added_lines"] == ["- Vendrá a cenar."]
    assert _tree_digest(vault) == before_vault and _tree_digest(state) == {**before_state}, (
        "operational vault and state are byte-identical"
    )
    assert not (state / forge_simulation.SIMULATION_DIRECTORY).exists() or not any(
        (state / forge_simulation.SIMULATION_DIRECTORY).rglob("*.md")
    ), "the sandbox is removed"


def test_without_explicit_choice_the_simulation_sees_no_user_notes(tmp_path) -> None:
    vault, state = _operational(tmp_path)
    seen = {}

    def runner(sandbox, message, actor_id, request_id):
        seen["files"] = list((sandbox / "vault").rglob("*.md"))
        return {"status": "completed"}

    result = forge_simulation.simulate(vault, state, "actor-1", _schema(), "Hola", runner=runner)
    assert result["context"] == "empty_vault" and seen["files"] == []


def test_child_process_runs_with_sandbox_roots_only(tmp_path, monkeypatch) -> None:
    captured = {}

    class Completed:
        returncode = 0
        stdout = '{"status": "completed"}\n'

    def fake_run(command, **kwargs):
        captured.update(kwargs | {"command": command})
        return Completed()

    monkeypatch.setattr(forge_simulation.subprocess, "run", fake_run)
    sandbox = tmp_path / "sandbox"
    assert forge_simulation.run_child(sandbox, "hola", "actor-1", "req-1") == {
        "status": "completed"
    }
    env = captured["env"]
    assert env["ODYSSEY_VAULT_ROOT"] == str(sandbox / "vault")
    assert env["ODYSSEY_STATE_ROOT"] == str(sandbox / "state")
    assert env["ODYSSEY_RUNTIME_ROOT"] == str(sandbox / "runtime")
    assert env["ODYSSEY_SCHEMA_PATH"] == str(sandbox / "note-schema.json")
    assert captured["command"][1:3] == ["-m", "odyssey_runtime.forge_simulation"]


def _wait(runtime: RuntimeComposition, draft_id: str) -> dict:
    for _ in range(200):
        loaded = runtime.notes("forge_load", {"draft_id": draft_id})
        if loaded.get("job", {}).get("state") != "running":
            return loaded
        time.sleep(0.02)
    raise AssertionError("evolve turn did not finish")


def test_evolve_turn_proposes_simulates_refines_and_publishes_only_after_approval(tmp_path):
    published = _schema()
    schema_path = tmp_path / "schema.json"
    schema_path.write_text(json.dumps(published, ensure_ascii=False), encoding="utf-8")
    simulated: list[tuple[str, bool, bool]] = []

    def simulator(schema, message, actor_id, use_vault):
        has_participants = any(
            row["id"] == "participants" for row in _type(schema, "event")["properties"]
        )
        simulated.append((message, has_participants, use_vault))
        return {
            "message": message,
            "state": "simulated",
            "effects": [
                {
                    "note_id": "cena-1",
                    "type": "event" if has_participants else "calendar_day",
                    "change": "created",
                }
            ],
        }

    def synthetic(context, apply_changes, simulate, progress, cases):
        # First proposal only redefines the type; its simulation misses the goal, so the
        # turn refines the draft and simulates again before answering.
        assert context["current_changes"] == []
        assert apply_changes([_event_definition_change("A planned gathering.")])["accepted"]
        first = simulate(["Cena familiar el 24"], "proposed")
        assert first[0]["effects"][0]["type"] == "calendar_day"
        refused = apply_changes([{"kind": "edit_type", "type_id": "calendar_day"}])
        assert refused["accepted"] is False
        assert apply_changes(
            [_event_definition_change("A planned gathering."), _participants_change()]
        )["accepted"]
        second = simulate(["Cena familiar el 24", "Compré pan"], "proposed")
        return {
            "assistant_text": "Simulado: ahora se crearía un evento con participantes.",
            "explanation": "second simulation created an event",
            "goal": "Detect planned family dinners as events with linked participants.",
            "assessment": "met",
            "outcome": "change",
            "example_messages": ["Cena familiar el 24"],
            "simulations": first + second,
        }

    runtime = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=object(),  # Forge operations do not read notes
        canonical_schema=published,
        forge_repository=ForgeDraftRepository(tmp_path / "forge.sqlite3"),
        hefesto_evolver=HefestoEvolver(synthetic=synthetic),
        forge_simulator=simulator,
        canonical_schema_path=schema_path,
        publish_schema_indexes=lambda candidate: None,
    )
    started = runtime.notes(
        "forge_begin", {"draft_id": "evolve-1", "scope": {"kind": "evolve", "_use_vault": True}}
    )
    # The opt-in does not hide the draft from a later open of the evolve kind.
    assert runtime.notes("forge_load", {"scope": {"kind": "evolve"}})["draft_id"] == "evolve-1"
    turn = runtime.notes(
        "forge_turn",
        {
            "draft_id": "evolve-1",
            "expected_revision": started["revision"],
            "message": "Pensaba que detectaría la cena como evento",
            "language": "es",
        },
    )
    assert turn["state"] == "running"
    assert turn["draft"]["history"][-1] == {
        "role": "user",
        "text": "Pensaba que detectaría la cena como evento",
        "request_id": "hefesto-turn-1",
        "use_vault": False,
    }
    loaded = _wait(runtime, "evolve-1")
    assert loaded["job"]["state"] == "done"
    stages = [event["stage"] for event in loaded["job"]["events"]]
    assert stages.count("simulating") == 3 and "proposed" in stages
    entry = loaded["history"][-1]
    assert entry["assessment"] == "met" and entry["example_messages"] == ["Cena familiar el 24"]
    assert [row["kind"] for row in entry["changes"]] == ["edit_type", "create_property"]
    assert {row["kind"] for row in entry["change_summary"]} == {"edit_type", "create_property"}
    assert len(entry["simulations"]) == 3
    assert simulated == [
        ("Cena familiar el 24", False, True),
        ("Cena familiar el 24", True, True),
        ("Compré pan", True, True),
    ]
    assert runtime.canonical_schema == _schema(), "nothing published while drafting"
    assert json.loads(schema_path.read_text(encoding="utf-8")) == _schema()

    approved = runtime.notes(
        "forge_approve", {"draft_id": "evolve-1", "expected_revision": loaded["revision"]}
    )
    runtime.notes(
        "forge_publish", {"draft_id": "evolve-1", "expected_revision": approved["revision"]}
    )
    assert any(
        row["id"] == "participants"
        for row in _type(runtime.canonical_schema, "event")["properties"]
    )


def test_a_failed_evolve_turn_is_reported_and_keeps_the_previous_draft(tmp_path):
    def synthetic(context, apply_changes, simulate, progress, cases):
        raise RuntimeError("provider rejected")

    runtime = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=object(),  # Forge operations do not read notes
        canonical_schema=_schema(),
        forge_repository=ForgeDraftRepository(tmp_path / "forge.sqlite3"),
        hefesto_evolver=HefestoEvolver(synthetic=synthetic),
        forge_simulator=lambda *args: {},
    )
    started = runtime.notes("forge_begin", {"draft_id": "e2", "scope": {"kind": "evolve"}})
    runtime.notes(
        "forge_turn",
        {"draft_id": "e2", "expected_revision": started["revision"], "message": "hola"},
    )
    loaded = _wait(runtime, "e2")
    assert loaded["job"]["state"] == "failed"
    assert loaded["history"][-1]["failed"] is True
    assert loaded["document"] == _schema()


class _Item:
    def __init__(self, **values):
        self.__dict__.update(values)

    def model_dump(self, exclude_none=True):
        return {k: v for k, v in self.__dict__.items() if v is not None}


class _ScriptedResponses:
    """Responses stand-in: function calls first, then the structured final answer."""

    def __init__(self, rounds):
        self.rounds = list(rounds)
        self.requests = []

    def create(self, **payload):
        self.requests.append(payload)
        calls = self.rounds.pop(0)
        if isinstance(calls, dict):
            return _Item(status="completed", output=[], output_text=json.dumps(calls), usage=None)
        output = [
            _Item(type="function_call", name=name, arguments=json.dumps(args), call_id=f"c{i}")
            for i, (name, args) in enumerate(calls)
        ]
        return _Item(status="completed", output=output, output_text="", usage=None)


def test_tool_loop_relays_calls_and_keeps_the_simulation_budget() -> None:
    final = {
        "assistant_text": "Listo",
        "explanation": "e",
        "goal": "g",
        "assessment": "partial",
        "outcome": "change",
        "example_messages": [],
    }
    client = _ScriptedResponses(
        [
            [("propose_changes", {"changes": [_participants_change()]})],
            [
                (
                    "simulate_examples",
                    {"messages": [f"m{i}" for i in range(5)], "schema": "proposed"},
                )
            ],
            [("simulate_examples", {"messages": ["a", "b", "c"], "schema": "published"})],
            [("simulate_examples", {"messages": ["z"], "schema": "proposed"})],
            final,
        ]
    )
    applied, ran = [], []
    evolver = HefestoEvolver(client=client, model="test-model")
    result = evolver.run(
        {"user_message": "x"},
        lambda changes: applied.append(changes) or {"accepted": True},
        lambda messages, which: [ran.append((m, which)) or {"message": m} for m in messages],
    )
    assert applied == [[_participants_change()]]
    assert len(ran) == 6, "the per-turn simulation budget is a fixed native-loop bound"
    assert ran[-1] == ("a", "published")
    budget_reply = json.loads(client.requests[4]["input"][-1]["output"])
    assert "budget" in budget_reply["error"]
    assert result["assessment"] == "partial" and len(result["simulations"]) == 6
    first = client.requests[0]
    assert first["reasoning"] == {"effort": "low"}, "Hefesto keeps its configured effort"
    assert {tool["name"] for tool in first["tools"]} == {
        "propose_changes",
        "simulate_examples",
        "find_cases",
        "read_case",
        "read_notes",
    }


def test_simulated_effects_show_what_a_reader_sees(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    before = forge_simulation.snapshot_notes(vault)
    (vault / "dinner.md").write_text(
        "---\nid: dinner\nname: Dinner\ntype: event\nschema_version: 3\nrevision: 1\n---\n"
        "- Dinner with [[people/ana-test|Ana]] and [[Luis - x1]].\n"
        "  <!-- odyssey:fact request=r1 ordinal=0 -->\n",
        encoding="utf-8",
    )
    effects = forge_simulation.note_effects(
        before, forge_simulation.snapshot_notes(vault), {"types": []}
    )
    assert effects == [
        {
            "note_id": "dinner",
            "name": "Dinner",
            "type": "event",
            "change": "created",
            "property_changes": [],
            "added_lines": ["- Dinner with Ana and Luis - x1."],
            "removed_lines": [],
            # The temporary preview of the simulated note, as a reader would see it.
            "after": {"properties": {}, "tags": [], "lines": ["- Dinner with Ana and Luis - x1."]},
        }
    ]
