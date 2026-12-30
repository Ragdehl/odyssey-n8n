"""Olimpo phase 2: Gaia's simulated creation cycle, permissions, memory and account isolation.

Synthetic and offline: Gaia is a synthetic function, no provider is called, no tool runs and no
agent calls another one. The vault is a synthetic fixture whose files must stay byte-identical.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from odyssey_core.local_conversations import ConversationRootResolver
from odyssey_core.note_queries import NotesQueryService
from odyssey_runtime import agent_capabilities as caps
from odyssey_runtime import agent_memory
from odyssey_runtime.composition import AuthenticatedActorContext, RuntimeComposition
from odyssey_runtime.gaia import GaiaDesigner, response_schema, turn_context
from tests.core.test_thread_follow_up import SCHEMA, _vault

ALEX = "0f3c6a1e-2b7d-4c8e-9a41-5d6e7f809a1b"
BEA = "7b2e9c4d-1a3f-4e5b-8c6d-9e0f1a2b3c4d"


def _gaia_answer(context):
    """A synthetic Gaia turn; it even proposes an autonomous grant, which must stay a proposal."""
    return {
        "assistant_text": "Te propongo un agente que te acompañe a estudiar piano.",
        "definition_update": {
            "name": "Euterpe",
            "description": "Te acompaña en tu práctica de piano.",
            "mission": "Ayudarte a mantener una práctica regular de piano.",
            "instructions": "Pregunta qué piezas practica y recuérdale sus sesiones.",
        },
        "name_suggestions": ["Euterpe", "Orfeo"],
        "capability_proposals": [
            {"capability_id": "reminders.create", "mode": "autonomous", "reason": "Sesiones."},
            {"capability_id": "notes.read", "mode": "consult", "reason": "Ver su repertorio."},
        ],
        "simulation_scenarios": [
            {"request": "Recuérdame practicar el jueves", "capability_id": "reminders.create"},
            {
                "request": "Apunta que ya domino el preludio",
                "capability_id": "delegate.hermes.memory",
            },
        ],
        "ready_for_review": True,
        "unresolved_decision": None,
        "explanation": f"synthetic; saw {len(context['capabilities'])} capabilities",
    }


def _runtime(tmp_path: Path, calls: list | None = None):
    repository, index = _vault(tmp_path)
    executed = []

    def gaia(context):
        if calls is not None:
            calls.append(context)
        return _gaia_answer(context)

    runtime = RuntimeComposition(
        core_execute=lambda *args: executed.append(args),
        refresh_indexes=lambda: None,
        notes_service=NotesQueryService(repository, SCHEMA, index),
        canonical_schema=SCHEMA,
        gaia_designer=GaiaDesigner(synthetic=gaia),
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )
    return runtime, executed


def _vault_digest(tmp_path: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted((tmp_path / "vault").rglob("*")):
        if path.is_file():
            digest.update(str(path.relative_to(tmp_path)).encode() + path.read_bytes())
    return digest.hexdigest()


def _op(runtime, actor, operation, **payload):
    return runtime.notes(operation, payload, authenticated_actor=AuthenticatedActorContext(actor))


GRANTS = {
    "reminders.create": {"mode": "autonomous", "limits": {"max_per_day": 2}},
    "notes.read": {"mode": "consult"},
    "delegate.hermes.memory": {"mode": "propose"},
}


def _create(runtime, actor=ALEX, draft_id="gaia-piano"):
    begun = _op(runtime, actor, "gaia_begin", draft_id=draft_id)
    turn = _op(
        runtime,
        actor,
        "gaia_turn",
        draft_id=draft_id,
        expected_revision=begun["draft"]["revision"],
        message="Quiero un agente que me ayude a practicar piano",
        request_id="gaia-turn-0001",
        language="es",
    )
    updated = _op(
        runtime,
        actor,
        "gaia_update",
        draft_id=draft_id,
        expected_revision=turn["draft"]["revision"],
        permissions=GRANTS,
        definition={"portrait": {"kind": "placeholder", "accent": "dawn"}},
    )
    simulated = _op(
        runtime,
        actor,
        "gaia_simulate",
        draft_id=draft_id,
        expected_revision=updated["draft"]["revision"],
    )
    return begun, turn, updated, simulated


def test_gaia_creation_cycle_is_simulated_and_saved_only_with_explicit_consent(tmp_path):
    calls: list = []
    runtime, executed = _runtime(tmp_path, calls)
    vault_before = _vault_digest(tmp_path)
    begun, turn, updated, simulated = _create(runtime)

    # Gaia's thread starts with her fixed welcome, with no AI call.
    assert begun["conversation_id"] == "gaia-gaia-piano"
    turns = runtime.load_conversation("gaia-gaia-piano", AuthenticatedActorContext(ALEX))["turns"]
    assert turns[0]["speaker_id"] == "gaia" and turns[0]["request_id"] == "gaia-welcome"
    assert [row["role"] for row in turns] == ["assistant", "user", "assistant"]
    assert len(calls) == 1

    # Gaia drafts the definition; her proposals never change effective permissions.
    draft = turn["draft"]
    assert draft["definition"]["name"] == "Euterpe"
    assert all(grant == {"mode": "off"} for grant in draft["permissions"].values())
    assert draft["proposed_permissions"][0]["mode"] == "autonomous"
    assert draft["name_suggestions"] == ["Euterpe", "Orfeo"] and draft["ready_for_review"] is True

    # The same turn sent twice is answered once.
    again = _op(
        runtime,
        ALEX,
        "gaia_turn",
        draft_id="gaia-piano",
        expected_revision=turn["draft"]["revision"],
        message="Quiero un agente que me ayude a practicar piano",
        request_id="gaia-turn-0001",
    )
    assert len(calls) == 1 and again["draft"]["revision"] == simulated["draft"]["revision"]

    # The simulation decides every capability and example without any effect.
    simulation = simulated["draft"]["simulations"][0]
    decisions = {row["capability_id"]: row["decision"] for row in simulation["capabilities"]}
    assert decisions["reminders.create"] == "autonomous"
    assert decisions["notes.read"] == "consult"
    assert decisions["delegate.hermes.memory"] == "proposal"
    assert decisions["delegate.hefesto.schema"] == "not_granted"
    assert [row["decision"] for row in simulation["scenarios"]] == ["autonomous", "proposal"]
    assert simulation["effects"] == "none"

    # Saving needs consent to exactly the permissions shown, autonomous ones named explicitly.
    revision = simulated["draft"]["revision"]
    digest = caps.permissions_digest(simulated["draft"]["permissions"])
    for consent in (
        {"accepted": False, "permissions_digest": digest, "autonomous": ["reminders.create"]},
        {"accepted": True, "permissions_digest": "0" * 64, "autonomous": ["reminders.create"]},
        {"accepted": True, "permissions_digest": digest, "autonomous": []},
    ):
        with pytest.raises(ValueError, match="consent"):
            _op(
                runtime,
                ALEX,
                "gaia_save",
                draft_id="gaia-piano",
                expected_revision=revision,
                consent=consent,
            )
    saved = _op(
        runtime,
        ALEX,
        "gaia_save",
        draft_id="gaia-piano",
        expected_revision=revision,
        consent={
            "accepted": True,
            "permissions_digest": digest,
            "autonomous": ["reminders.create"],
        },
    )
    agent = saved["agent"]
    assert agent["agent_id"].startswith("pa-") and agent["revision"] == 1
    assert agent["name"] == "Euterpe" and agent["portrait"] == {
        "kind": "placeholder",
        "accent": "dawn",
    }
    assert agent["permissions"]["reminders.create"] == {
        "mode": "autonomous",
        "limits": {"max_per_day": 2},
    }
    assert agent["consent"]["autonomous"] == ["reminders.create"]
    assert {row["capability_id"] for row in agent["permission_history"][0]["changes"]} == set(
        GRANTS
    )
    assert saved["draft"]["state"] == "saved"
    listed = _op(runtime, ALEX, "olimpo_agents")
    assert [item["agent_id"] for item in listed["agents"]] == [agent["agent_id"]]
    assert {row["id"] for row in listed["capabilities"]} == set(caps.CAPABILITIES)

    # Nothing ran: no Core execution, the vault is byte-identical, nothing lives in the vault.
    assert executed == []
    assert _vault_digest(tmp_path) == vault_before
    assert not list((tmp_path / "vault").rglob("*personal*"))


def test_permission_contract_rejects_escalation_and_records_revocation(tmp_path):
    runtime, _ = _runtime(tmp_path)
    *_, simulated = _create(runtime)
    draft = simulated["draft"]
    digest = caps.permissions_digest(draft["permissions"])
    agent = _op(
        runtime,
        ALEX,
        "gaia_save",
        draft_id="gaia-piano",
        expected_revision=draft["revision"],
        consent={
            "accepted": True,
            "permissions_digest": digest,
            "autonomous": ["reminders.create"],
        },
    )["agent"]

    # Writing notes, schema and support never run autonomously; unknown IDs and limits fail.
    for permissions in (
        {"delegate.hermes.memory": {"mode": "autonomous"}},
        {"delegate.hefesto.schema": {"mode": "autonomous"}},
        {"execute_sql": {"mode": "consult"}},
        {"reminders.create": {"mode": "autonomous", "limits": {"max_per_day": 99}}},
        {"notes.read": {"mode": "propose"}},
    ):
        with pytest.raises(ValueError):
            _op(
                runtime,
                ALEX,
                "personal_agent_permissions",
                agent_id=agent["agent_id"],
                expected_revision=agent["revision"],
                permissions=permissions,
            )

    # Revoking needs no consent, takes effect at once and is traced.
    revoked = _op(
        runtime,
        ALEX,
        "personal_agent_permissions",
        agent_id=agent["agent_id"],
        expected_revision=agent["revision"],
        permissions={"notes.read": {"mode": "consult"}},
    )["agent"]
    assert revoked["permissions"]["reminders.create"] == {"mode": "off"}
    assert revoked["permission_history"][-1]["via"] == "sheet"
    assert {row["capability_id"] for row in revoked["permission_history"][-1]["changes"]} == {
        "reminders.create",
        "delegate.hermes.memory",
    }

    # Raising again needs explicit consent; a stale sheet is refused.
    raised = {"notes.read": {"mode": "consult"}, "reminders.change_own": {"mode": "autonomous"}}
    with pytest.raises(ValueError, match="consent"):
        _op(
            runtime,
            ALEX,
            "personal_agent_permissions",
            agent_id=agent["agent_id"],
            expected_revision=revoked["revision"],
            permissions=raised,
        )
    with pytest.raises(ValueError, match="stale"):
        _op(
            runtime,
            ALEX,
            "personal_agent_permissions",
            agent_id=agent["agent_id"],
            expected_revision=agent["revision"],
            permissions={},
        )
    normalized = caps.normalize_permissions(raised)
    accepted = _op(
        runtime,
        ALEX,
        "personal_agent_permissions",
        agent_id=agent["agent_id"],
        expected_revision=revoked["revision"],
        permissions=raised,
        consent={
            "accepted": True,
            "permissions_digest": caps.permissions_digest(normalized),
            "autonomous": ["reminders.change_own"],
        },
    )["agent"]
    assert accepted["permissions"]["reminders.change_own"] == {
        "mode": "autonomous",
        "limits": {"max_per_day": 3},
    }

    # The phase-3 rule, decided with no effect: a used-up autonomous grant becomes a proposal.
    assert (
        caps.decide(accepted["permissions"], "reminders.change_own", used_today=3)["decision"]
        == "limit_reached"
    )
    hefesto = caps.decide(
        {"delegate.hefesto.schema": {"mode": "propose"}}, "delegate.hefesto.schema"
    )
    assert (
        hefesto["separate_approval"] == "schema_publication" and hefesto["specialist"] == "hefesto"
    )
    assert caps.decide({}, "events.create")["executor_exists"] is False


def test_agent_memory_is_visible_editable_deletable_and_dies_with_the_agent(tmp_path):
    runtime, _ = _runtime(tmp_path)
    *_, simulated = _create(runtime)
    draft = simulated["draft"]
    agent = _op(
        runtime,
        ALEX,
        "gaia_save",
        draft_id="gaia-piano",
        expected_revision=draft["revision"],
        consent={
            "accepted": True,
            "permissions_digest": caps.permissions_digest(draft["permissions"]),
            "autonomous": ["reminders.create"],
        },
    )["agent"]
    agent_id = agent["agent_id"]
    empty = _op(runtime, ALEX, "agent_memory", agent_id=agent_id, action="list")["memory"]
    assert empty["revision"] == 0 and empty["entries"] == []
    added = _op(
        runtime,
        ALEX,
        "agent_memory",
        agent_id=agent_id,
        action="add",
        expected_revision=0,
        kind="criterion",
        text="Prefiere sesiones cortas por la mañana.",
    )["memory"]
    entry = added["entries"][0]
    assert (entry["kind"], entry["source"], entry["status"]) == ("criterion", "user", "active")
    # An agent's own entry (phase 3 path) carries its turn as provenance; edits mark the user.
    root = ConversationRootResolver(tmp_path / "state").resolve(ALEX)
    by_agent = agent_memory.add_entry(
        root,
        runtime.queue_workspace,
        agent_id,
        1,
        kind="pending",
        text="Proponer el preludio n.º 2.",
        now="2026-12-23T10:00:00Z",
        source={"conversation_id": "thread-1", "request_id": "req-1"},
    )
    assert by_agent["entries"][1]["source"] == {
        "conversation_id": "thread-1",
        "request_id": "req-1",
    }
    edited = _op(
        runtime,
        ALEX,
        "agent_memory",
        agent_id=agent_id,
        action="edit",
        expected_revision=2,
        entry_id=by_agent["entries"][1]["id"],
        status="done",
    )["memory"]
    assert edited["entries"][1]["source"] == "user" and edited["entries"][1]["status"] == "done"
    with pytest.raises(ValueError, match="stale"):
        _op(
            runtime,
            ALEX,
            "agent_memory",
            agent_id=agent_id,
            action="delete",
            expected_revision=1,
            entry_id=entry["id"],
        )
    deleted = _op(
        runtime,
        ALEX,
        "agent_memory",
        agent_id=agent_id,
        action="delete",
        expected_revision=3,
        entry_id=entry["id"],
    )["memory"]
    assert [item["kind"] for item in deleted["entries"]] == ["pending"]
    context = agent_memory.context_for_agent(root, runtime.queue_workspace, agent_id)
    assert (
        context["entries"] == [] and "grants" in context["authority"]
    )  # done entries are not context
    # The edge never forwards an agent source: a person's request cannot pose as the agent.
    with pytest.raises(ValueError):
        _op(
            runtime,
            ALEX,
            "agent_memory",
            agent_id=agent_id,
            action="add",
            expected_revision=4,
            kind="decision",
            text="x",
            source={"conversation_id": "c", "request_id": "r"},
        )
    # No memory for an agent that does not exist; deleting the agent deletes its memory.
    with pytest.raises(ValueError):
        _op(runtime, ALEX, "agent_memory", agent_id="pa-0000000000000000", action="list")
    memory_file = (
        root
        / "agent-memory"
        / hashlib.sha256(runtime.queue_workspace.encode()).hexdigest()
        / f"{agent_id}.json"
    )
    assert memory_file.exists()
    _op(
        runtime,
        ALEX,
        "personal_agent_delete",
        agent_id=agent_id,
        expected_revision=agent["revision"],
    )
    assert not memory_file.exists()
    assert _op(runtime, ALEX, "olimpo_agents")["agents"] == []


def test_accounts_never_see_each_others_agents_drafts_or_memory(tmp_path):
    runtime, _ = _runtime(tmp_path)
    *_, simulated = _create(runtime, ALEX)
    draft = simulated["draft"]
    agent = _op(
        runtime,
        ALEX,
        "gaia_save",
        draft_id="gaia-piano",
        expected_revision=draft["revision"],
        consent={
            "accepted": True,
            "permissions_digest": caps.permissions_digest(draft["permissions"]),
            "autonomous": ["reminders.create"],
        },
    )["agent"]
    _op(
        runtime,
        ALEX,
        "agent_memory",
        agent_id=agent["agent_id"],
        action="add",
        expected_revision=0,
        kind="decision",
        text="Solo Alex lo sabe.",
    )
    assert _op(runtime, BEA, "olimpo_agents")["agents"] == []
    for operation, payload in (
        ("gaia_load", {"draft_id": "gaia-piano"}),
        ("agent_memory", {"agent_id": agent["agent_id"], "action": "list"}),
        ("personal_agent_delete", {"agent_id": agent["agent_id"], "expected_revision": 1}),
    ):
        with pytest.raises(ValueError, match="not found"):
            _op(runtime, BEA, operation, **payload)
    # The same draft ID is an independent draft in each account.
    bea = _op(runtime, BEA, "gaia_begin", draft_id="gaia-piano")["draft"]
    assert bea["definition"]["name"] == "" and bea["revision"] == 1
    resolver = ConversationRootResolver(tmp_path / "state")
    assert resolver.resolve(ALEX) != resolver.resolve(BEA)
    assert "Solo Alex" not in json.dumps(
        [p.read_text() for p in resolver.resolve(BEA).rglob("*.json")], ensure_ascii=False
    )
    # IDs are plain names: traversal and odd shapes are refused before touching disk.
    for bad in ("../x", "gaia/../../x", "A", ""):
        with pytest.raises(ValueError):
            _op(runtime, ALEX, "gaia_begin", draft_id=bad)


def test_gaia_receives_the_draft_as_truth_and_a_closed_structured_contract():
    draft = {
        "definition": {
            "name": "N",
            "description": "",
            "mission": "M",
            "instructions": "",
            "portrait": {},
        },
        "permissions": caps.default_permissions(),
        "proposed_permissions": [],
        "history": [
            {"role": "user", "text": "hola"},
            {"role": "assistant", "text": "hola", "explanation": "x"},
        ],
    }
    context = turn_context(draft, "Quiero otra cosa", "ca")
    assert set(context) == {
        "definition",
        "permissions",
        "proposed_permissions",
        "capabilities",
        "conversation_history",
        "names_in_use",
        "user_message",
        "active_language",
    }
    assert all("explanation" not in row for row in context["conversation_history"])
    assert "executor" not in json.dumps(context["capabilities"])
    # Gaia knows which capabilities really act when the person talks to the agent (24/12).
    available = {row["id"]: row["available_now"] for row in context["capabilities"]}
    assert {key for key, value in available.items() if value} == set(caps.EXECUTABLE_NOW)
    schema = response_schema()
    assert "explanation" in schema["required"]
    proposal = schema["properties"]["capability_proposals"]["items"]["properties"]
    assert proposal["capability_id"]["enum"] == list(caps.CAPABILITIES)
    prompt = (
        Path(__file__).resolve().parents[2] / "odyssey_runtime/prompts/gaia-agent-designer.txt"
    ).read_text()
    for section in ("OBJECTIVE", "INPUT", "OUTPUT FIELDS", "CONSTRAINTS"):
        assert section in prompt


def test_gaia_sees_real_limits_and_the_names_already_in_use(tmp_path):
    """Gaia gets the platform limits and the names in use as data; nothing enforces a name."""
    runtime, _ = _runtime(tmp_path)
    calls: list = []
    runtime.gaia_designer.synthetic = lambda context: (
        calls.append(context),
        _gaia_answer(context),
    )[1]
    _create(runtime, draft_id="gaia-first")
    begun = _op(runtime, ALEX, "gaia_load", draft_id="gaia-first")["draft"]
    _op(
        runtime,
        ALEX,
        "gaia_save",
        draft_id="gaia-first",
        expected_revision=begun["revision"],
        consent={
            "accepted": True,
            "permissions_digest": begun["permissions_digest"],
            "autonomous": begun["autonomous"],
        },
    )
    second = _op(runtime, ALEX, "gaia_begin", draft_id="gaia-second")["draft"]
    _op(
        runtime,
        ALEX,
        "gaia_turn",
        draft_id="gaia-second",
        expected_revision=second["revision"],
        message="Otro agente de música",
        request_id="gaia-turn-0002",
        language="es",
    )
    context = calls[-1]
    reminders = next(row for row in context["capabilities"] if row["id"] == "reminders.create")
    assert reminders["limits"] == {"max_per_day": {"min": 1, "max": 10, "default": 3}}
    assert "Hermes" in context["names_in_use"]["odyssey_agents"]
    assert "Atenea" in context["names_in_use"]["odyssey_agents"]
    assert context["names_in_use"]["your_agents"] == ["Euterpe"]
    # Another account's agents are never named; nor is the agent being edited itself.
    other = _op(runtime, BEA, "gaia_begin", draft_id="gaia-second")["draft"]
    _op(
        runtime,
        BEA,
        "gaia_turn",
        draft_id="gaia-second",
        expected_revision=other["revision"],
        message="Un agente",
        request_id="gaia-turn-0003",
        language="es",
    )
    assert calls[-1]["names_in_use"]["your_agents"] == []
    agent_id = _op(runtime, ALEX, "olimpo_agents")["agents"][0]["agent_id"]
    editing = _op(runtime, ALEX, "gaia_begin", draft_id="gaia-edit", agent_id=agent_id)["draft"]
    _op(
        runtime,
        ALEX,
        "gaia_turn",
        draft_id="gaia-edit",
        expected_revision=editing["revision"],
        message="Cambia su descripción",
        request_id="gaia-turn-0004",
        language="es",
    )
    assert calls[-1]["names_in_use"]["your_agents"] == []


def test_native_names_given_to_gaia_cover_every_visible_agent_name():
    import re

    from odyssey_runtime.personal_agents import NATIVE_AGENT_NAMES

    text = (Path(__file__).resolve().parents[2] / "odyssey_web/ui-text.js").read_text("utf-8")
    shown = {
        value
        for value in re.findall(
            r'"(?:olimpo\.agent\.[a-z_]+|journey\.ai\.[a-z_]+)\.name":\s*"([^"]+)"', text
        )
        if "·" not in value
    }
    assert shown and shown <= NATIVE_AGENT_NAMES, sorted(shown - NATIVE_AGENT_NAMES)
