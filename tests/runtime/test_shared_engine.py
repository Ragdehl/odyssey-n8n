"""Shared engine B (27/12/2026): parameterized builder, fail-closed registry, isolation, limits.

Synthetic accounts only (fictional names, injected test NoteSchema, keyword embedder); the agent's
turns are fixed plans chosen by message. The environment points at a decoy «personal» account
that must stay untouched: the builder reads no account setting from it.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from experiments.semantic_reference_lab import first_luna_live
from odyssey_core.identity_boundary import AuthenticatedActorContext, SelfBindingRepository
from odyssey_core.notes import parse_note
from odyssey_core.storage import VaultRepository
from odyssey_runtime import accounts, composition
from odyssey_runtime.single_agent import agent as agent_module
from odyssey_runtime.single_agent import planner as planner_module
from scripts import odyssey_mvp_fixtures as fixtures
from tests.core.test_context import KeywordEmbedder

ROOT = Path(__file__).parents[2]
SCHEMA_PATH = ROOT / "tests/regression/schemas/write-enrichment.json"
ANA = AuthenticatedActorContext("aaaaaaaa-0000-4000-8000-000000000001")
BRUNO = AuthenticatedActorContext("bbbbbbbb-0000-4000-8000-000000000002")
STRANGER = AuthenticatedActorContext("cccccccc-0000-4000-8000-000000000003")


def _creation(name: str) -> dict[str, Any]:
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
                "mention": name,
                "self_claim": None,
                "cardinality": "single",
                "resolution": "new",
                "note_id": None,
                "member_ids": [],
                "candidate_ids": [],
                "new_name": name,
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
        "explanation": "synthetic",
        "write_confirmations": [{"unit": 0, "text": f"He creado la nota de {name}."}],
    }


def _update_other(note_id: str) -> dict[str, Any]:
    """An adversarial plan: an existing reference to a note of another account."""
    plan = _creation("x")
    plan["references"][0].update(
        resolution="existing", note_id=note_id, new_name=None, new_type=None
    )
    return plan


def _git(vault: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=f", "-c", "user.email=f@example.invalid", *args],
        cwd=vault,
        check=True,
        capture_output=True,
    )


def _provision(base: Path, slug: str, actor: AuthenticatedActorContext, self_name: str) -> None:
    schema = json.loads(SCHEMA_PATH.read_text())
    vault = base / slug / "vault"
    row = fixtures.FixtureNote(f"people/{slug}.md", slug, self_name, "person", "Vivo en Soria.\n")
    (vault / row.path).parent.mkdir(parents=True, exist_ok=True)
    (vault / row.path).write_text(fixtures._markdown(row, schema), encoding="utf-8")
    _git(vault, "init", "--quiet")
    _git(vault, "add", ".")
    _git(vault, "commit", "--quiet", "-m", "synthetic baseline")
    (base / slug / "state").mkdir(parents=True, exist_ok=True)
    SelfBindingRepository(base / slug / "state", VaultRepository(vault), schema).bind(
        actor.stable_user_id, slug
    )


@pytest.fixture
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    base = tmp_path / "accounts"
    base.mkdir()
    _provision(base, "ana-demo", ANA, "Ana Demo")
    _provision(base, "bruno-guest", BRUNO, "Bruno Invitado")
    registry_path = tmp_path / "accounts.json"
    registry_path.write_text(
        json.dumps(
            {
                "v": 1,
                "accounts": [
                    {"actor": ANA.stable_user_id, "slug": "ana-demo", "kind": "demo"},
                    {"actor": BRUNO.stable_user_id, "slug": "bruno-guest", "kind": "guest"},
                ],
            }
        ),
        encoding="utf-8",
    )
    decoy = tmp_path / "personal"
    decoy.mkdir()
    # Process-wide by design: the clock. Everything an account owns comes from its settings.
    for key, value in {
        "TZ": "Europe/Madrid",
        "ODYSSEY_TEST_CLOCK_NOW": "2026-12-27T12:00:00+01:00",
        "ODYSSEY_SYNTHETIC_WRITE_PIPELINE": "1",
        "ODYSSEY_VAULT_ROOT": decoy / "vault",
        "ODYSSEY_STATE_ROOT": decoy / "state",
        "ODYSSEY_RUNTIME_ROOT": decoy / "runtime",
        "ODYSSEY_PENDING_ROOT": decoy / "pending",
        "ODYSSEY_ACTOR": "dddddddd-0000-4000-8000-000000000004",
    }.items():
        monkeypatch.setenv(key, str(value))
    monkeypatch.setattr(planner_module, "_client", lambda: object())
    monkeypatch.setattr(first_luna_live, "_provider_client", lambda: object())
    plans: dict[str, dict[str, Any]] = {}
    active = {"now": 0, "max": 0}
    guard = threading.Lock()

    seen_reminders: dict[str, list[str]] = {}

    def run(self, message, *args, **kwargs):
        seen_reminders[message] = [r["text"] for r in (self.reminders() if self.reminders else ())]
        with guard:
            active["now"] += 1
            active["max"] = max(active["max"], active["now"])
        time.sleep(0.05)
        with guard:
            active["now"] -= 1
        return {"outcome": "accepted", "plan": json.loads(json.dumps(plans[message]))}

    monkeypatch.setattr(agent_module.SingleAgent, "run", run)
    engine = composition.SharedEngine(
        composition.EngineSettings(synthetic_write=True, write_planner="single_agent"),
        embedder=KeywordEmbedder(),
    )
    registry = accounts.AccountRegistry.load(registry_path, base)
    host = accounts.SharedRuntimeHost(registry, engine, SCHEMA_PATH)
    return {
        "host": host,
        "engine": engine,
        "base": base,
        "plans": plans,
        "decoy": decoy,
        "registry_path": registry_path,
        "active": active,
        "seen_reminders": seen_reminders,
    }


def _people(vault: Path) -> dict[str, str]:
    found = {}
    for path in vault.rglob("*.md"):
        if ".git" in path.parts:
            continue
        note = parse_note(path.read_text(encoding="utf-8"))
        if note.metadata.get("type") == "person":
            found[note.metadata["name"]] = note.metadata["id"]
    return found


def test_building_compositions_reads_and_changes_no_environment(world) -> None:
    before = dict(os.environ)
    host = world["host"]
    ana, bruno = host.composition(ANA), host.composition(BRUNO)
    assert dict(os.environ) == before
    assert not any(world["decoy"].iterdir())  # the «personal» roots were never touched
    assert host.composition(ANA) is ana  # built once
    # One shared bounded embedding model; each composition keeps its own planner class.
    assert ana.notes_embedder is bruno.notes_embedder is world["engine"].embedder
    assert ana.notes_service.repository.root != bruno.notes_service.repository.root


def test_an_actor_reaches_only_its_own_account(world) -> None:
    host, plans = world["host"], world["plans"]
    plans["Crea a Secreto Azul"] = _creation("Secreto Azul")
    result = host.execute_product(ANA, "Crea a Secreto Azul", "req-ana-1")
    assert result["status"] == "completed", result
    ana_vault = world["base"] / "ana-demo" / "vault"
    bruno_vault = world["base"] / "bruno-guest" / "vault"
    secret_id = _people(ana_vault)["Secreto Azul"]
    assert "Secreto Azul" not in _people(bruno_vault)
    # Bruno cannot find, open or link Ana's note, whatever id or text he uses.
    found = host.notes(BRUNO, "query", {"query": "Secreto Azul", "filters": [], "snapshot_ids": []})
    assert all(item["id"] != secret_id for item in found["items"])
    with pytest.raises(ValueError):  # not found in Bruno's own notes
        host.notes(BRUNO, "detail", {"note_id": secret_id})
    plans["Bruno escribe sobre la nota de Ana"] = _update_other(secret_id)
    attempt = host.execute_product(BRUNO, "Bruno escribe sobre la nota de Ana", "req-bruno-1")
    assert attempt["status"] != "completed"
    assert secret_id not in "".join(
        p.read_text(encoding="utf-8") for p in bruno_vault.rglob("*.md")
    )
    # Ana's own copy is unchanged by Bruno's attempt.
    note = next(
        parse_note(p.read_text(encoding="utf-8"))
        for p in ana_vault.rglob("*.md")
        if ".git" not in p.parts and secret_id in p.read_text(encoding="utf-8")
    )
    assert note.metadata["relationship_to_user"] == ["primo"]


def test_unregistered_or_unauthenticated_actors_are_refused_without_fallback(world) -> None:
    host = world["host"]
    with pytest.raises(accounts.UnknownAccount):
        host.composition(STRANGER)
    with pytest.raises(accounts.UnknownAccount):
        host.composition(None)  # type: ignore[arg-type]
    with pytest.raises(accounts.UnknownAccount):
        host.notes(STRANGER, "capabilities", {})
    assert not any(world["decoy"].iterdir())


@pytest.mark.parametrize(
    "registry",
    [
        "{not json",
        json.dumps({"v": 2, "accounts": []}),
        json.dumps({"v": 1, "accounts": [], "extra": 1}),
        json.dumps({"v": 1, "accounts": [{"actor": "x", "slug": "a", "kind": "demo"}]}),
        json.dumps(
            {
                "v": 1,
                "accounts": [
                    {
                        "actor": "aaaaaaaa-0000-4000-8000-000000000001",
                        "slug": "../escape",
                        "kind": "demo",
                    }
                ],
            }
        ),
        json.dumps(
            {
                "v": 1,
                "accounts": [
                    {
                        "actor": "aaaaaaaa-0000-4000-8000-000000000001",
                        "slug": "ana",
                        "kind": "personal",
                    }
                ],
            }
        ),
        json.dumps(
            {
                "v": 1,
                "accounts": [
                    {"actor": "aaaaaaaa-0000-4000-8000-000000000001", "slug": "a", "kind": "demo"},
                    {"actor": "aaaaaaaa-0000-4000-8000-000000000001", "slug": "b", "kind": "demo"},
                ],
            }
        ),
        json.dumps(
            {
                "v": 1,
                "accounts": [
                    {
                        "actor": "aaaaaaaa-0000-4000-8000-000000000001",
                        "slug": "a",
                        "kind": "demo",
                        "vault": "/data/odyssey/vault",
                    }
                ],
            }
        ),
    ],
)
def test_an_invalid_registry_serves_nobody(tmp_path: Path, registry: str) -> None:
    path = tmp_path / "accounts.json"
    path.write_text(registry, encoding="utf-8")
    (tmp_path / "base").mkdir()
    with pytest.raises(accounts.AccountRegistryError):
        accounts.AccountRegistry.load(path, tmp_path / "base")


def test_linked_account_directories_are_refused(world, tmp_path: Path) -> None:
    base = world["base"]
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (base / "linked").symlink_to(elsewhere, target_is_directory=True)
    path = tmp_path / "linked.json"
    path.write_text(
        json.dumps(
            {
                "v": 1,
                "accounts": [{"actor": STRANGER.stable_user_id, "slug": "linked", "kind": "guest"}],
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(accounts.AccountRegistryError):
        accounts.AccountRegistry.load(path, base)
    # A vault replaced by a link after loading is refused when the account is first used.
    registry = accounts.AccountRegistry.load(world["registry_path"], base)
    vault = base / "bruno-guest" / "vault"
    vault.rename(base / "bruno-guest" / "vault-real")
    vault.symlink_to(base / "bruno-guest" / "vault-real", target_is_directory=True)
    host = accounts.SharedRuntimeHost(registry, world["engine"], SCHEMA_PATH)
    with pytest.raises(accounts.AccountRegistryError):
        host.composition(BRUNO)
    # An absent registry file serves nobody.
    assert accounts.AccountRegistry.load(tmp_path / "missing.json", base).actors() == []


def test_planner_sessions_and_reminder_readers_are_per_composition(world) -> None:
    from odyssey_runtime.single_agent.planner import AgentWritePlanner

    first, second = AgentWritePlanner.for_composition(), AgentWritePlanner.for_composition()
    first.sessions["k"] = {"plan": 1}
    assert "k" not in second.sessions and "k" not in planner_module.SESSIONS
    first.reminder_reader = staticmethod(lambda: ["ana"])
    assert second.reminder_reader is None and AgentWritePlanner.reminder_reader is None
    # Through the real compositions: Bruno's agent never lists Ana's reminder.
    host, plans = world["host"], world["plans"]
    plan = _creation("unused")
    plan.update(
        units=[
            {
                "operation": "REMINDER",
                "fact": None,
                "instructions": [],
                "depends_on": [],
                "agent": None,
            }
        ],
        references=[],
        properties=[],
        write_confirmations=[],
        reminders=[
            {
                "unit": 0,
                "action": "create",
                "reminder_id": None,
                "text": "Llamar al dentista de Ana",
                "at": "2026-12-28T10:00:00+01:00",
                "anchor_ref": None,
                "anchor_property": None,
                "anchor_time": None,
                "offsets": ["PT0S"],
                "recurrence_json": None,
                "link_refs": [],
                "confirmation": "Te lo recordaré.",
            }
        ],
    )
    plans["Recuérdame llamar al dentista"] = plan
    assert host.execute_product(ANA, "Recuérdame llamar al dentista", "req-r1")["status"] == (
        "completed"
    )
    plans["Ana vuelve"] = _creation("Alguien")
    plans["Bruno mira"] = _creation("Otro")
    host.execute_product(ANA, "Ana vuelve", "req-r2")
    host.execute_product(BRUNO, "Bruno mira", "req-r3")
    assert world["seen_reminders"]["Ana vuelve"] == ["Llamar al dentista de Ana"]
    assert world["seen_reminders"]["Bruno mira"] == []


def test_concurrent_accounts_stay_apart_and_requests_are_bounded(world) -> None:
    host, plans = world["host"], world["plans"]
    plans["Crea a Nube Roja"] = _creation("Nube Roja")
    plans["Crea a Río Verde"] = _creation("Río Verde")
    host._requests = threading.BoundedSemaphore(1)
    results = {}

    def go(actor, message, key):
        results[key] = host.execute_product(actor, message, f"req-{key}")

    threads = [
        threading.Thread(target=go, args=(ANA, "Crea a Nube Roja", "a")),
        threading.Thread(target=go, args=(BRUNO, "Crea a Río Verde", "b")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert results["a"]["status"] == results["b"]["status"] == "completed"
    assert world["active"]["max"] == 1  # one request at a time with one slot
    assert set(_people(world["base"] / "ana-demo" / "vault")) == {"Ana Demo", "Nube Roja"}
    assert set(_people(world["base"] / "bruno-guest" / "vault")) == {"Bruno Invitado", "Río Verde"}


def test_the_host_holds_at_most_its_maximum_of_live_accounts(world) -> None:
    registry = accounts.AccountRegistry.load(world["registry_path"], world["base"])
    host = accounts.SharedRuntimeHost(registry, world["engine"], SCHEMA_PATH, max_accounts=1)
    host.composition(ANA)
    with pytest.raises(accounts.AccountLimit):
        host.composition(BRUNO)
