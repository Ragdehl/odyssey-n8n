"""Web Push per account in the shared engine (27/12/2026): subscriptions, deduplication,
recipients and state isolated by account; a recorder stands in for the push services, so nothing
reaches a device. Synthetic accounts and stubbed agent turns from ``test_shared_engine``."""

from __future__ import annotations

import json
import sqlite3

import pytest

pytest.importorskip("cryptography")  # record mode makes a process-only VAPID key

from odyssey_core.reminders import ReminderError  # noqa: E402
from odyssey_runtime import accounts, composition  # noqa: E402
from tests.runtime.test_shared_engine import (  # noqa: F401, E402 - fixture used by name
    ANA,
    BRUNO,
    SCHEMA_PATH,
    world,
)
from tests.runtime.test_web_push import sub  # noqa: E402


@pytest.fixture
def pushed(world):  # noqa: F811 - the imported fixture
    engine = composition.SharedEngine(
        composition.EngineSettings(
            synthetic_write=True,
            write_planner="single_agent",
            push=composition.PushSettings("record"),
        ),
        embedder=world["engine"].embedder,
    )
    registry = accounts.AccountRegistry.load(world["registry_path"], world["base"])
    host = accounts.SharedRuntimeHost(registry, engine, SCHEMA_PATH)
    ana, bruno = host.composition(ANA), host.composition(BRUNO)
    yield {**world, "host": host, "ana": ana, "bruno": bruno, "sent": engine.push_sender.sent}
    for runtime in (ana, bruno):
        runtime.web_push["emitter"].stop()


def _remind(runtime, actor, text: str) -> None:
    runtime.reminders(
        "create",
        {
            "reminder": {
                "text": text,
                "anchor": {"kind": "absolute", "at": "2026-12-27T12:00:00+01:00"},
                "offsets": ["PT0S"],
            }
        },
        actor,
    )


def test_each_account_keeps_its_own_devices_in_its_own_state(pushed) -> None:
    ana, bruno = pushed["ana"], pushed["bruno"]
    device = ana.reminders("push_subscribe", {"subscription": sub(), "label": "Móvil"}, ANA)[
        "device"
    ]
    assert ana.reminders("push_devices", {}, ANA)["devices"][0]["id"] == device["id"]
    assert bruno.reminders("push_devices", {}, BRUNO)["devices"] == []
    # Bruno cannot remove Ana's device, not even knowing its id.
    assert bruno.reminders("push_unsubscribe", {"id": device["id"]}, BRUNO)["removed"] is False
    assert len(ana.reminders("push_devices", {}, ANA)["devices"]) == 1
    # Each account's subscriptions live in its own database under its own state root.
    for slug, count in (("ana-demo", 1), ("bruno-guest", 0)):
        db = pushed["base"] / slug / "state" / "push.sqlite3"
        with sqlite3.connect(db) as conn:
            assert conn.execute("select count(*) from push_subscriptions").fetchone()[0] == count
    # A dedicated composition never serves another account's devices.
    with pytest.raises(ReminderError):
        ana.reminders("push_devices", {}, BRUNO)
    with pytest.raises(ReminderError):
        ana.reminders("push_subscribe", {"subscription": sub()}, BRUNO)


def test_a_reminder_reaches_only_its_own_accounts_devices_once(pushed) -> None:
    ana, bruno = pushed["ana"], pushed["bruno"]
    ana.reminders(
        "push_subscribe", {"subscription": sub("https://fcm.googleapis.com/fcm/send/a")}, ANA
    )
    bruno.reminders(
        "push_subscribe", {"subscription": sub("https://fcm.googleapis.com/fcm/send/b")}, BRUNO
    )
    _remind(ana, ANA, "Llamar a la gestoría")
    assert ana.web_push["emitter"].tick().sent == 1
    assert bruno.web_push["emitter"].tick().sent == 0  # Bruno has no due reminder
    assert ana.web_push["emitter"].tick().sent == 0  # once per fire and device
    (row,) = pushed["sent"]
    assert row["actor"] == ANA.stable_user_id and row["payload"]["body"] == "Llamar a la gestoría"


def test_the_same_device_in_two_accounts_is_two_independent_subscriptions(pushed) -> None:
    ana, bruno = pushed["ana"], pushed["bruno"]
    shared = sub("https://fcm.googleapis.com/fcm/send/shared-device")
    ana.reminders("push_subscribe", {"subscription": shared}, ANA)
    bruno.reminders("push_subscribe", {"subscription": shared}, BRUNO)
    _remind(ana, ANA, "Recordatorio de Ana")
    _remind(bruno, BRUNO, "Recordatorio de Bruno")
    ana.web_push["emitter"].tick()
    bruno.web_push["emitter"].tick()
    bodies = sorted((r["actor"], r["payload"]["body"]) for r in pushed["sent"])
    assert bodies == sorted(
        [
            (ANA.stable_user_id, "Recordatorio de Ana"),
            (BRUNO.stable_user_id, "Recordatorio de Bruno"),
        ]
    )
    # Deduplication is per account: Ana's delivery never counts as Bruno's.
    for runtime, actor in ((ana, ANA), (bruno, BRUNO)):
        assert runtime.web_push["emitter"].tick().sent == 0
        runtime.reminders(
            "push_unsubscribe",
            {"id": runtime.reminders("push_devices", {}, actor)["devices"][0]["id"]},
            actor,
        )
    assert len(pushed["sent"]) == 2


def test_mnemosyne_notices_go_to_its_own_account_with_fixed_text_once(pushed) -> None:
    ana = pushed["ana"]
    ana.reminders("push_subscribe", {"subscription": sub()}, ANA)
    notify = ana._mnemosyne_notify(ANA.stable_user_id)
    assert ana._mnemosyne_notify(BRUNO.stable_user_id) is None  # never another account's
    notify("m-1", "Mnemósine te ha escrito")
    notify("m-1", "Mnemósine te ha escrito")
    (row,) = pushed["sent"]
    assert row["payload"] == {
        "v": 1,
        "kind": "agent_message",
        "agent_id": "mnemosyne",
        "message_id": "m-1",
        "body": "Mnemósine te ha escrito",
    }
    state = ana.mnemosyne_state(ANA.stable_user_id)
    assert state["push_available"] is True and state["executor"] is False


def test_push_records_nothing_but_metadata_and_never_opens_a_connection(
    pushed, monkeypatch
) -> None:
    import urllib.request

    def refuse(*args, **kwargs):
        raise AssertionError("no network")

    monkeypatch.setattr(urllib.request, "urlopen", refuse)
    ana = pushed["ana"]
    ana.reminders("push_subscribe", {"subscription": sub()}, ANA)
    _remind(ana, ANA, "Sin red")
    assert ana.web_push["emitter"].tick().sent == 1
    assert set(pushed["sent"][0]) == {"subscription_id", "actor", "workspace", "topic", "payload"}
    json.dumps(pushed["sent"])  # serializable metadata only (no keys, no endpoint secrets)
    assert "p256dh" not in json.dumps(pushed["sent"])
