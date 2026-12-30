"""Web Push (design 24/12, not active): consent per device, once per fire, bounded, no leaks."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from odyssey_core.reminder_notes import NoteReminderStore
from odyssey_core.storage import VaultRepository
from odyssey_runtime import web_push
from odyssey_runtime.reminders import ReminderService
from odyssey_runtime.web_push import PushError, PushStore, WebPushEmitter

SCHEMA = json.loads((Path(__file__).resolve().parents[2] / "config/note-schema.json").read_text())
P256DH = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
AUTH = "BTBZMqHH6r4Tts7J_aSIgg"


def sub(endpoint="https://fcm.googleapis.com/fcm/send/device-1", expiration=None):
    return {
        "endpoint": endpoint,
        "expirationTime": expiration,
        "keys": {"p256dh": P256DH, "auth": AUTH},
    }


class Clock:
    def __init__(self, at: str) -> None:
        self.now = datetime.fromisoformat(at)

    def __call__(self) -> datetime:
        return self.now


class Calendar:
    def calendar_roles(self):
        return {}

    def note_metadata(self):
        return {"gemma": {"type": "person", "name": "Gemma Codina"}}


class Sender:
    def __init__(self, codes=None) -> None:
        self.codes, self.sent = list(codes or []), []

    def send(self, subscription, payload, *, ttl, topic):
        self.sent.append((subscription["id"], json.loads(payload), ttl, topic))
        return self.codes.pop(0) if self.codes else 201


@pytest.fixture
def world(tmp_path: Path):
    clock = Clock("2026-12-26T14:59:00+01:00")
    (tmp_path / "vault").mkdir()
    store = NoteReminderStore(VaultRepository(tmp_path / "vault"), SCHEMA, tmp_path / "r.sqlite3")
    service = ReminderService(
        store,
        "ws",
        Calendar(),
        lambda: {"timestamp": clock.now.isoformat(), "timezone": "Europe/Paris"},
    )
    service.execute(
        "create",
        {
            "reminder": {
                "text": "Recoger el regalo para mi madre",
                "anchor": {"kind": "absolute", "at": "2026-12-26T16:00:00+01:00"},
                "offsets": ["-PT1H", "PT0S"],
                "links": ["gemma"],
            }
        },
        "user-1",
    )
    service.execute(
        "create",
        {
            "reminder": {
                "text": "De otra persona",
                "anchor": {"kind": "absolute", "at": "2026-12-26T15:00:00+01:00"},
                "offsets": ["PT0S"],
            }
        },
        "user-2",
    )
    push = PushStore(tmp_path / "state" / "push.sqlite3")
    logs: list[str] = []
    return {"clock": clock, "service": service, "push": push, "logs": logs}


def emitter(world, sender, **kw):
    return WebPushEmitter(
        world["service"], world["push"], sender, world["clock"], log=world["logs"].append, **kw
    )


def test_subscriptions_are_validated_technically_and_never_to_arbitrary_hosts(world):
    push, now = world["push"], world["clock"].now
    with pytest.raises(PushError):
        push.subscribe("ws", "user-1", sub("https://evil.example/collect"), None, now)
    with pytest.raises(PushError):
        push.subscribe("ws", "user-1", sub("http://fcm.googleapis.com/x"), None, now)
    with pytest.raises(PushError):
        push.subscribe(
            "ws", "user-1", {**sub(), "keys": {"p256dh": "AAAA", "auth": AUTH}}, None, now
        )
    created = push.subscribe("ws", "user-1", sub(), "Móvil", now)
    assert push.devices("ws", "user-1") == [
        {"id": created["id"], "label": "Móvil", "status": "active", "created_at": now.isoformat()}
    ]  # endpoints and keys never leave the store
    with pytest.raises(PushError):  # the same device cannot be claimed by another account
        push.subscribe("ws", "user-2", sub(), None, now)


def test_a_due_fire_is_sent_once_per_device_only_to_its_owner_and_never_again(world):
    push, clock = world["push"], world["clock"]
    phone = push.subscribe("ws", "user-1", sub(), None, clock.now)["id"]
    push.subscribe(
        "ws", "user-1", sub("https://updates.push.services.mozilla.com/wpush/v2/x"), None, clock.now
    )
    sender = Sender()
    clock.now = datetime.fromisoformat("2026-12-26T15:00:30+01:00")
    report = emitter(world, sender).tick()
    assert report.sent == 2  # one fire (-PT1H) × two devices of user-1; user-2 has none
    assert {item[1]["body"] for item in sender.sent} == {"Recoger el regalo para mi madre"}
    assert sender.sent[0][1]["links"] == ["Gemma Codina"] and sender.sent[0][2] == 3600
    assert emitter(world, sender).tick().sent == 0  # restart or second tick: no duplicate
    assert len(sender.sent) == 2 and phone in {item[0] for item in sender.sent}


def test_a_snoozed_fire_is_announced_again_at_its_new_time(world):
    push, clock, service = world["push"], world["clock"], world["service"]
    push.subscribe("ws", "user-1", sub(), None, clock.now)
    sender = Sender()
    clock.now = datetime.fromisoformat("2026-12-26T15:00:30+01:00")
    emitter(world, sender).tick()
    (fire,) = [
        f
        for f in service.execute("fires", {"hours": 0}, "user-1")["fires"]
        if f["due"] and f["text"].startswith("Recoger")
    ]
    service.execute(
        "mark",
        {"id": fire["reminder_id"], "key": fire["key"], "state": "snoozed", "snooze_minutes": 10},
        "user-1",
    )
    clock.now += timedelta(minutes=11)
    assert emitter(world, sender).tick().sent == 1 and len(sender.sent) == 2


def test_gone_devices_are_retired_and_transient_errors_retry_a_bounded_number_of_times(world):
    push, clock = world["push"], world["clock"]
    push.subscribe("ws", "user-1", sub(), None, clock.now)
    clock.now = datetime.fromisoformat("2026-12-26T15:00:30+01:00")
    flaky = Sender([503, 0, 429])
    for _ in range(5):
        emitter(world, flaky).tick()
    assert len(flaky.sent) == 3  # MAX_ATTEMPTS, then given up
    gone = Sender([410])
    push.subscribe("ws", "user-1", sub("https://web.push.apple.com/QX"), None, clock.now)
    report = emitter(world, gone).tick()
    assert report.retired == 1 and len(push.devices("ws", "user-1")) == 1


def test_stale_fires_expired_subscriptions_and_the_per_tick_cap(world):
    push, clock = world["push"], world["clock"]
    soon = int(datetime.fromisoformat("2026-12-26T15:00:00+01:00").timestamp() * 1000)
    push.subscribe("ws", "user-1", sub(expiration=soon), None, clock.now)
    clock.now = datetime.fromisoformat("2026-12-26T15:00:30+01:00")
    report = emitter(world, Sender()).tick()
    assert report.retired == 1 and report.sent == 0 and push.devices("ws", "user-1") == []
    for index in range(3):
        push.subscribe(
            "ws", "user-1", sub(f"https://fcm.googleapis.com/fcm/send/d{index}"), None, clock.now
        )
    capped = Sender()
    assert emitter(world, capped, max_per_tick=2).tick().sent == 2
    clock.now = datetime.fromisoformat("2026-12-26T17:30:00+01:00")  # both fires older than 1 h
    late = Sender()
    assert emitter(world, late).tick().sent == 0 and late.sent == []


def test_revoked_devices_get_nothing_and_logs_carry_only_counts(world):
    push, clock = world["push"], world["clock"]
    device = push.subscribe("ws", "user-1", sub(), None, clock.now)["id"]
    assert push.unsubscribe("ws", "user-2", device, clock.now) is False  # not theirs
    assert push.unsubscribe("ws", "user-1", device, clock.now) is True
    clock.now = datetime.fromisoformat("2026-12-26T15:00:30+01:00")
    sender = Sender()
    emitter(world, sender).tick()
    assert sender.sent == []
    push.subscribe("ws", "user-1", sub("https://fcm.googleapis.com/fcm/send/new"), None, clock.now)
    emitter(world, sender).tick()
    text = "\n".join(world["logs"])
    assert "Recoger" not in text and "fcm.googleapis" not in text and AUTH not in text
    assert "sent=1" in text


def test_owner_of_a_personal_agent_reminder_is_its_person():
    assert web_push.owner_of("user-1/agent:a7") == "user-1"
    assert web_push.owner_of("user-1") == "user-1"
    assert web_push.owner_of(None) is None


def test_encryption_matches_rfc8291_when_the_crypto_package_is_available():
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives.asymmetric import ec

    from odyssey_runtime.web_push_crypto import b64url, b64url_decode, encrypt

    server = ec.derive_private_key(
        int.from_bytes(b64url_decode("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"),
        ec.SECP256R1(),
    )
    out = encrypt(
        b"When I grow up, I want to be a watermelon",
        b64url_decode(P256DH),
        b64url_decode(AUTH),
        server_private_key=server,
        salt=b64url_decode("DGv6ra1nlYgDCS1FRnbzlw"),
    )
    assert b64url(out) == (
        "DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLoc"
        "InmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLV"
        "WGNWQexSgSxsj_Qulcy4a-fN"
    )


def test_device_operations_go_through_the_runtime_only_when_enabled(world):
    from odyssey_core.identity_boundary import AuthenticatedActorContext
    from odyssey_core.reminders import ReminderError
    from odyssey_runtime.composition import RuntimeComposition
    from odyssey_runtime.public_edge import validate_reminders

    actor = AuthenticatedActorContext("5b0d8a52-9a7e-4c43-9d0e-1f2a3b4c5d6e")
    off = RuntimeComposition(
        core_execute=lambda *a: None,
        refresh_indexes=lambda: None,
        reminder_service=world["service"],
    )
    with pytest.raises(ReminderError):
        off.reminders("push_key", {}, actor)
    on = RuntimeComposition(
        core_execute=lambda *a: None,
        refresh_indexes=lambda: None,
        reminder_service=world["service"],
        web_push={"store": world["push"], "public_key": "BPUB"},
    )
    assert on.reminders("push_key", {}, actor)["application_server_key"] == "BPUB"
    device = on.reminders("push_subscribe", {"subscription": sub(), "label": "Móvil"}, actor)[
        "device"
    ]
    assert [d["id"] for d in on.reminders("push_devices", {}, actor)["devices"]] == [device["id"]]
    with pytest.raises(ReminderError):
        on.reminders("push_subscribe", {"subscription": sub("https://evil.example/x")}, actor)
    assert on.reminders("push_unsubscribe", {"id": device["id"]}, actor)["removed"] is True
    assert validate_reminders({"operation": "push_subscribe", "subscription": sub()}) is not None
    assert validate_reminders({"operation": "push_key", "extra": 1}) is None


def test_a_personal_agent_reminder_reaches_its_person_devices_only(world):
    push, clock, service = world["push"], world["clock"], world["service"]
    service.execute(
        "create",
        {
            "reminder": {
                "text": "Llamar al taller",
                "anchor": {"kind": "absolute", "at": "2026-12-26T15:00:00+01:00"},
                "offsets": ["PT0S"],
            }
        },
        "user-1/agent:a7",
    )
    mine = push.subscribe("ws", "user-1", sub(), None, clock.now)["id"]
    push.subscribe(
        "ws", "user-3", sub("https://fcm.googleapis.com/fcm/send/other"), None, clock.now
    )
    clock.now = datetime.fromisoformat("2026-12-26T15:00:30+01:00")
    sender = Sender()
    emitter(world, sender).tick()
    assert {(item[0], item[1]["body"]) for item in sender.sent} == {
        (mine, "Recoger el regalo para mi madre"),
        (mine, "Llamar al taller"),
    }  # user-2's reminder and user-3's device never meet


def test_a_fire_marked_done_is_not_pushed_and_the_next_fire_still_is(world):
    push, clock, service = world["push"], world["clock"], world["service"]
    push.subscribe("ws", "user-1", sub(), None, clock.now)
    clock.now = datetime.fromisoformat("2026-12-26T15:00:30+01:00")
    (fire,) = [
        f
        for f in service.execute("fires", {"hours": 0}, "user-1")["fires"]
        if f["due"] and f["text"].startswith("Recoger")
    ]
    service.execute(
        "mark", {"id": fire["reminder_id"], "key": fire["key"], "state": "delivered"}, "user-1"
    )  # done in the open app before the emitter's pass
    sender = Sender()
    assert emitter(world, sender).tick().sent == 0
    clock.now = datetime.fromisoformat("2026-12-26T16:00:20+01:00")
    assert emitter(world, sender).tick().sent == 1  # the PT0S fire at 16:00
    assert emitter(world, sender).tick().sent == 0
    assert [item[1]["key"] for item in sender.sent] != [fire["key"]]


def _vapid_file(tmp_path: Path, mode: int) -> Path:
    from odyssey_runtime.web_push_crypto import VapidKey

    path = tmp_path / "vapid.pem"
    path.write_bytes(VapidKey.generate_pem())
    path.chmod(mode)
    return path


def test_vapid_key_must_be_private_and_signs_a_bounded_token_for_the_push_origin(tmp_path):
    pytest.importorskip("cryptography")
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec, utils

    from odyssey_runtime.web_push_crypto import VapidKey, b64url_decode

    with pytest.raises(PermissionError):
        VapidKey.load(_vapid_file(tmp_path, 0o640))
    key = VapidKey.load(_vapid_file(tmp_path, 0o600))
    header = key.authorization(
        "https://fcm.googleapis.com/fcm/send/device-1", "mailto:ops@example.org", now=1_000
    )
    token, public = header.removeprefix("vapid t=").split(", k=")
    assert public == key.application_server_key()
    head, claims, signature = token.split(".")
    assert json.loads(b64url_decode(claims)) == {
        "aud": "https://fcm.googleapis.com",
        "exp": 1_000 + 12 * 3600,  # RFC 8292: at most 24 h
        "sub": "mailto:ops@example.org",
    }
    raw = b64url_decode(signature)
    ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), b64url_decode(public)).verify(
        utils.encode_dss_signature(
            int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")
        ),
        f"{head}.{claims}".encode(),
        ec.ECDSA(hashes.SHA256()),
    )


def test_switch_off_starts_nothing_and_a_bad_configuration_refuses_to_start(tmp_path, monkeypatch):
    from odyssey_runtime import composition

    def start():
        engine = composition.SharedEngine(
            composition.EngineSettings(push=composition.PushSettings.from_environment()),
            embedder=object(),
        )
        return composition._start_web_push(None, tmp_path, engine)

    for name in ("ODYSSEY_WEB_PUSH", "ODYSSEY_VAPID_PRIVATE_KEY_FILE", "ODYSSEY_VAPID_SUBJECT"):
        monkeypatch.delenv(name, raising=False)
    assert start() is None
    assert not (tmp_path / "push.sqlite3").exists()
    monkeypatch.setenv("ODYSSEY_WEB_PUSH", "0")
    assert start() is None
    pytest.importorskip("cryptography")
    monkeypatch.setenv("ODYSSEY_WEB_PUSH", "1")
    monkeypatch.setenv("ODYSSEY_VAPID_PRIVATE_KEY_FILE", str(_vapid_file(tmp_path, 0o644)))
    monkeypatch.setenv("ODYSSEY_VAPID_SUBJECT", "mailto:ops@example.org")
    with pytest.raises(PermissionError):
        start()
    monkeypatch.setenv("ODYSSEY_VAPID_SUBJECT", "ops@example.org")
    with pytest.raises(ValueError):
        start()
    assert not (tmp_path / "push.sqlite3").exists()


def test_the_sender_posts_only_ciphertext_the_device_can_decrypt(tmp_path, monkeypatch):
    pytest.importorskip("cryptography")
    import hashlib as _hashlib
    import hmac
    import os

    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    from odyssey_runtime.web_push import HttpPushSender
    from odyssey_runtime.web_push_crypto import VapidKey, b64url

    device = ec.generate_private_key(ec.SECP256R1())
    device_public = device.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    auth = os.urandom(16)
    subscription = {
        "endpoint": "https://fcm.googleapis.com/fcm/send/device-1",
        "p256dh": b64url(device_public),
        "auth": b64url(auth),
    }
    captured = {}

    class Response:
        status = 201

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def urlopen(request, timeout):
        captured.update(
            url=request.full_url, headers=dict(request.header_items()), body=request.data
        )
        return Response()

    monkeypatch.setattr(web_push.urllib.request, "urlopen", urlopen)
    sender = HttpPushSender(VapidKey.load(_vapid_file(tmp_path, 0o600)), "mailto:ops@example.org")
    payload = json.dumps({"reminder_id": "r1", "body": "Recoger el regalo"}).encode()
    assert sender.send(subscription, payload, ttl=3600, topic="t" * 32) == 201
    assert captured["url"] == subscription["endpoint"]
    headers = {key.lower(): value for key, value in captured["headers"].items()}
    assert headers["content-encoding"] == "aes128gcm" and headers["ttl"] == "3600"
    assert headers["authorization"].startswith("vapid t=") and b"Recoger" not in captured["body"]

    def hkdf(salt, ikm, info, length):  # RFC 5869, independent of the module under test
        prk = hmac.new(salt, ikm, _hashlib.sha256).digest()
        return hmac.new(prk, info + b"\x01", _hashlib.sha256).digest()[:length]

    body = captured["body"]
    salt, id_len = body[:16], body[20]
    server_public = body[21 : 21 + id_len]
    shared = device.exchange(
        ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), server_public)
    )
    ikm = hkdf(auth, shared, b"WebPush: info\x00" + device_public + server_public, 32)
    plain = AESGCM(hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)).decrypt(
        hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12), body[21 + id_len :], None
    )
    assert plain == payload + b"\x02"
    # A subscription row that was tampered with to point elsewhere is never contacted.
    captured.clear()
    assert (
        sender.send(
            {**subscription, "endpoint": "https://evil.example/x"}, payload, ttl=1, topic="t"
        )
        == 400
    )
    assert captured == {}
