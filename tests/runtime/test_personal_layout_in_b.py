"""The personal account's layout and state opened in place by the shared engine B (27/12/2026).

Edgar 27/12: the goal is one shared engine B for every account, the personal one included, with
no special treatment. Before moving anything personal, this checks with synthetic data that what
the environment-built (personal) runtime leaves on disk is what a B composition reads: the
same roots (``vault``, ``runtime``, ``state`` with ``state/pending``, as under
/data/odyssey-dev), keyed by the same stable actor that the DEV boundary sends. Nothing is
copied or converted; the personal runtime is closed before B opens the roots (never both).
"""

from __future__ import annotations

import json

import pytest

pytest.importorskip("cryptography")  # record-mode push makes a process-only VAPID key

from odyssey_runtime import accounts, composition  # noqa: E402
from tests.runtime.test_shared_engine import (  # noqa: F401, E402 - fixture used by name
    ANA,
    SCHEMA_PATH,
    _creation,
    _people,
    world,
)
from tests.runtime.test_web_push import sub  # noqa: E402


def _engine(world):  # noqa: F811
    return composition.SharedEngine(
        composition.EngineSettings(
            synthetic_write=True,
            write_planner="single_agent",
            push=composition.PushSettings("record"),
        ),
        embedder=world["engine"].embedder,
    )


def _personal_settings(root):
    """What ``AccountSettings.from_environment`` gives the personal DEV unit, for this root."""
    return composition.AccountSettings(
        vault_root=root / "vault",
        runtime_root=root / "runtime",
        state_root=root / "state",
        pending_root=root / "state" / "pending",
        schema_template_path=SCHEMA_PATH,
        actor="odyssey-dev",  # ODYSSEY_ACTOR; the state is keyed by the authenticated actor
        reminder_notes=True,
        web_push=True,
    )


def test_what_the_personal_runtime_leaves_is_what_b_serves_in_place(world) -> None:  # noqa: F811
    root = world["base"] / "ana-demo"
    personal = composition.build_runtime(_personal_settings(root), _engine(world))
    world["plans"]["Crea a Teo Lindo"] = _creation("Teo Lindo")
    done = personal.execute_product("Crea a Teo Lindo", "req-personal-1", None, ANA)
    assert done["status"] == "completed", done
    conversation = personal.create_conversation(ANA)
    personal.reminders(
        "create",
        {
            "reminder": {
                "text": "Renovar el pasaporte",
                "anchor": {"kind": "absolute", "at": "2026-12-27T12:00:00+01:00"},
                "offsets": ["PT0S"],
            }
        },
        ANA,
    )
    device = personal.reminders("push_subscribe", {"subscription": sub()}, ANA)["device"]
    personal.mnemosyne_settings(ANA.stable_user_id, {"enabled": True, "step": "weekly"})
    personal.web_push["emitter"].stop()
    before = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())

    # The same roots, now one registered account of B (dedicated composition), nothing moved.
    engine = _engine(world)
    host = accounts.SharedRuntimeHost(
        accounts.AccountRegistry.load(world["registry_path"], world["base"]), engine, SCHEMA_PATH
    )
    started = host.start()
    assert started[ANA.stable_user_id] == "started"
    b = host.composition(ANA)
    try:
        assert "Teo Lindo" in _people(root / "vault")
        found = b.notes("query", {"query": "Teo Lindo", "filters": [], "snapshot_ids": []}, ANA)
        assert any(item.get("name") == "Teo Lindo" for item in found["items"])
        listed = json.dumps(b.list_conversations(ANA))
        assert str(conversation.get("conversation_id") or conversation.get("id")) in listed
        texts = [r["text"] for r in b.reminders("list", {}, ANA)["reminders"]]
        assert "Renovar el pasaporte" in texts
        assert [d["id"] for d in b.reminders("push_devices", {}, ANA)["devices"]] == [device["id"]]
        assert b.mnemosyne_state(ANA.stable_user_id)["settings"]["enabled"] is True
        # The due reminder reaches the device once, without any request to B (eager start).
        assert b.web_push["emitter"].tick().sent == 1
        assert b.web_push["emitter"].tick().sent == 0
        (row,) = engine.push_sender.sent
        assert row["actor"] == ANA.stable_user_id and row["subscription_id"] == device["id"]
        # B writes into the same vault, next to what the personal runtime wrote.
        world["plans"]["Crea a Lía Prado"] = _creation("Lía Prado")
        assert host.execute_product(ANA, "Crea a Lía Prado", "req-b-1")["status"] == "completed"
        assert {"Teo Lindo", "Lía Prado"} <= set(_people(root / "vault"))
    finally:
        b.web_push["emitter"].stop()
    after = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    # Nothing the personal runtime left was removed or renamed by B.
    assert set(before) <= after
