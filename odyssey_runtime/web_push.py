"""Web Push for due reminder fires while the app is closed (design approved 24/12, not active).

- A device subscribes only after the person's explicit action (browser permission + subscribe);
  the subscription is stored per actor and can be removed at any time.
- A bounded emitter, started only when ODYSSEY_WEB_PUSH=1 and a VAPID key file is configured,
  sends each due fire once per subscription: the delivery table is keyed by subscription,
  reminder and fire key, so a restart or a second tick never sends the same fire again.
- Push acceptance (HTTP 201) is recorded as ``sent``; it is not proof the person saw it, and the
  fire stays pending in the app until marked. 404/410 retire the subscription; 429/5xx/network
  errors retry a bounded number of times; stale fires are not sent.
- Payloads are encrypted for the device (RFC 8291). Logs carry counts and status codes only:
  never reminder text, endpoints or keys.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import urllib.error
import urllib.request
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

# Push services the server may POST to; any other endpoint is refused (no server-side request
# to an arbitrary URL supplied by a browser).
PUSH_SERVICE_HOSTS = (
    "fcm.googleapis.com",
    "updates.push.services.mozilla.com",
    "web.push.apple.com",
    ".push.apple.com",
    ".notify.windows.com",
)
MAX_SUBSCRIPTIONS_PER_ACTOR = 10
MAX_ATTEMPTS = 3
MAX_BODY_CHARS = 240
MAX_TITLE_CHARS = 80


class PushError(ValueError):
    """A subscription or push operation that cannot be accepted."""


def owner_of(created_by: str | None) -> str | None:
    """The person a reminder belongs to: a personal agent's reminder is its person's."""
    return created_by.split("/", 1)[0] if isinstance(created_by, str) and created_by else None


def _allowed_host(host: str) -> bool:
    return any(
        host == item if not item.startswith(".") else host.endswith(item)
        for item in PUSH_SERVICE_HOSTS
    )


def validate_subscription(value: object) -> dict[str, Any]:
    """The browser's ``PushSubscription.toJSON()``, checked technically (no content decisions)."""
    from .web_push_crypto import b64url_decode

    if not isinstance(value, Mapping):
        raise PushError("subscription is invalid")
    endpoint, keys = value.get("endpoint"), value.get("keys")
    if not isinstance(endpoint, str) or len(endpoint) > 2048 or not isinstance(keys, Mapping):
        raise PushError("subscription is invalid")
    parts = urlsplit(endpoint)
    if parts.scheme != "https" or not parts.hostname or not _allowed_host(parts.hostname):
        raise PushError("push service is not allowed")
    try:
        p256dh = b64url_decode(str(keys.get("p256dh", "")))
        auth = b64url_decode(str(keys.get("auth", "")))
    except ValueError as error:
        raise PushError("subscription keys are invalid") from error
    if len(p256dh) != 65 or p256dh[0] != 4 or len(auth) != 16:
        raise PushError("subscription keys are invalid")
    expiration = value.get("expirationTime")
    if expiration is not None and (type(expiration) is not int or expiration <= 0):
        raise PushError("subscription expiration is invalid")
    return {
        "endpoint": endpoint,
        "p256dh": str(keys["p256dh"]),
        "auth": str(keys["auth"]),
        "expires_ms": expiration,
    }


def subscription_id(endpoint: str) -> str:
    return "sub-" + hashlib.sha256(endpoint.encode()).hexdigest()[:16]


class PushStore:
    """SQLite: subscriptions per actor and one delivery row per (subscription, reminder, fire)."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with self._db() as db:
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS push_subscriptions (
                  id TEXT PRIMARY KEY, workspace TEXT NOT NULL, actor TEXT NOT NULL,
                  endpoint TEXT NOT NULL, p256dh TEXT NOT NULL, auth TEXT NOT NULL,
                  label TEXT, expires_ms INTEGER, status TEXT NOT NULL,
                  created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS push_deliveries (
                  subscription_id TEXT NOT NULL, reminder_id TEXT NOT NULL, fire_key TEXT NOT NULL,
                  state TEXT NOT NULL, attempts INTEGER NOT NULL, status_code INTEGER,
                  updated_at TEXT NOT NULL,
                  PRIMARY KEY (subscription_id, reminder_id, fire_key));
                """
            )

    @contextmanager
    def _db(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            db = sqlite3.connect(self.path)
            db.row_factory = sqlite3.Row
            try:
                with db:
                    yield db
            finally:
                db.close()

    def subscribe(
        self, workspace: str, actor: str, value: object, label: str | None, now: datetime
    ) -> dict[str, Any]:
        sub = validate_subscription(value)
        label = (label or "")[:80] or None
        identifier = subscription_id(sub["endpoint"])
        stamp = now.isoformat()
        with self._db() as db:
            owner = db.execute(
                "SELECT workspace, actor FROM push_subscriptions WHERE id=?", (identifier,)
            ).fetchone()
            if owner is not None and (owner["workspace"], owner["actor"]) != (workspace, actor):
                raise PushError("subscription belongs to another account")
            count = db.execute(
                "SELECT count(*) FROM push_subscriptions WHERE workspace=? AND actor=?"
                " AND status='active' AND id<>?",
                (workspace, actor, identifier),
            ).fetchone()[0]
            if count >= MAX_SUBSCRIPTIONS_PER_ACTOR:
                raise PushError("too many devices")
            db.execute(
                "INSERT INTO push_subscriptions VALUES (?,?,?,?,?,?,?,?, 'active', ?, ?)"
                " ON CONFLICT(id) DO UPDATE SET p256dh=excluded.p256dh, auth=excluded.auth,"
                " label=excluded.label, expires_ms=excluded.expires_ms, status='active',"
                " updated_at=excluded.updated_at",
                (
                    identifier,
                    workspace,
                    actor,
                    sub["endpoint"],
                    sub["p256dh"],
                    sub["auth"],
                    label,
                    sub["expires_ms"],
                    stamp,
                    stamp,
                ),
            )
        return {"id": identifier, "label": label, "status": "active"}

    def unsubscribe(self, workspace: str, actor: str, identifier: str, now: datetime) -> bool:
        with self._db() as db:
            changed = db.execute(
                "UPDATE push_subscriptions SET status='revoked', updated_at=?"
                " WHERE id=? AND workspace=? AND actor=? AND status='active'",
                (now.isoformat(), identifier, workspace, actor),
            ).rowcount
        return bool(changed)

    def devices(self, workspace: str, actor: str) -> list[dict[str, Any]]:
        """What the person sees of their devices: never endpoints or keys."""
        with self._db() as db:
            rows = db.execute(
                "SELECT id, label, status, created_at FROM push_subscriptions"
                " WHERE workspace=? AND actor=? AND status='active' ORDER BY created_at",
                (workspace, actor),
            ).fetchall()
        return [dict(row) for row in rows]

    def active(self, workspace: str, actor: str) -> list[sqlite3.Row]:
        with self._db() as db:
            return db.execute(
                "SELECT * FROM push_subscriptions WHERE workspace=? AND actor=? AND status='active'",
                (workspace, actor),
            ).fetchall()

    def retire(self, identifier: str, status: str, now: datetime) -> None:
        with self._db() as db:
            db.execute(
                "UPDATE push_subscriptions SET status=?, updated_at=? WHERE id=?",
                (status, now.isoformat(), identifier),
            )

    def delivery(self, sub: str, reminder_id: str, key: str) -> sqlite3.Row | None:
        with self._db() as db:
            return db.execute(
                "SELECT * FROM push_deliveries WHERE subscription_id=? AND reminder_id=?"
                " AND fire_key=?",
                (sub, reminder_id, key),
            ).fetchone()

    def record(
        self, sub: str, reminder_id: str, key: str, state: str, code: int | None, now: datetime
    ) -> None:
        with self._db() as db:
            db.execute(
                "INSERT INTO push_deliveries VALUES (?,?,?,?,1,?,?)"
                " ON CONFLICT(subscription_id, reminder_id, fire_key) DO UPDATE SET"
                " state=excluded.state, attempts=attempts+1, status_code=excluded.status_code,"
                " updated_at=excluded.updated_at",
                (sub, reminder_id, key, state, code, now.isoformat()),
            )


class PushSender(Protocol):
    def send(self, subscription: Mapping[str, Any], payload: bytes, *, ttl: int, topic: str) -> int:
        """POST one encrypted message; the push service's HTTP status (0 = network error)."""


class HttpPushSender:
    """Encrypts (RFC 8291) and POSTs to the subscription's push service with VAPID."""

    def __init__(self, vapid: Any, subject: str, timeout: float = 10.0) -> None:
        self.vapid, self.subject, self.timeout = vapid, subject, timeout

    def send(self, subscription: Mapping[str, Any], payload: bytes, *, ttl: int, topic: str) -> int:
        from .web_push_crypto import b64url_decode, encrypt

        endpoint = str(subscription["endpoint"])
        if not _allowed_host(urlsplit(endpoint).hostname or ""):
            return 400
        body = encrypt(
            payload,
            b64url_decode(str(subscription["p256dh"])),
            b64url_decode(str(subscription["auth"])),
        )
        request = urllib.request.Request(
            endpoint,
            data=body,
            method="POST",
            headers={
                "Authorization": self.vapid.authorization(endpoint, self.subject),
                "Content-Encoding": "aes128gcm",
                "Content-Type": "application/octet-stream",
                "TTL": str(ttl),
                "Urgency": "high",
                "Topic": topic,
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:  # noqa: S310 - allow-listed https push service
                return int(response.status)
        except urllib.error.HTTPError as error:
            return int(error.code)
        except OSError:
            return 0


@dataclass
class TickReport:
    """Counts only: what one emitter tick did (safe to log)."""

    due: int = 0
    sent: int = 0
    skipped: int = 0
    retried: int = 0
    failed: int = 0
    retired: int = 0

    def as_log(self) -> str:
        return " ".join(f"{key}={value}" for key, value in vars(self).items())


class WebPushEmitter:
    """One bounded pass over due fires; call ``tick`` periodically (``start`` runs a thread)."""

    def __init__(
        self,
        reminder_service: Any,
        store: PushStore,
        sender: PushSender,
        clock: Callable[[], datetime],
        *,
        max_per_tick: int = 50,
        max_age: timedelta = timedelta(hours=1),
        ttl_seconds: int = 3600,
        log: Callable[[str], None] = lambda line: None,
    ) -> None:
        self.service, self.store, self.sender, self.clock = reminder_service, store, sender, clock
        self.max_per_tick, self.max_age, self.ttl = max_per_tick, max_age, ttl_seconds
        self.log = log
        self._stop = threading.Event()

    def tick(self) -> TickReport:
        report = TickReport()
        now = self.clock()
        workspace = self.service.workspace
        fires = self.service.execute("fires", {"hours": 0}, "odyssey-runtime")["fires"]
        owners = {
            item["id"]: owner_of(item.get("created_by"))
            for item in self.service.store.list(workspace, "active")
        }
        attempts = 0
        for fire in fires:
            if not fire["due"]:
                continue
            report.due += 1
            fire_at = datetime.fromisoformat(fire["fire_at"])
            owner = owners.get(fire["reminder_id"])
            if owner is None or now - fire_at > self.max_age:
                report.skipped += 1
                continue
            for sub in self.store.active(workspace, owner):
                if sub["expires_ms"] is not None and sub["expires_ms"] <= now.timestamp() * 1000:
                    self.store.retire(sub["id"], "expired", now)
                    report.retired += 1
                    continue
                # Same fire key and instant: sent once. A snoozed fire has a new instant and
                # is announced again, as the in-app notifier does.
                dedup = f"{fire['key']}@{fire['fire_at']}"
                done = self.store.delivery(sub["id"], fire["reminder_id"], dedup)
                if done is not None and (
                    done["state"] in {"sent", "failed", "gone"} or done["attempts"] >= MAX_ATTEMPTS
                ):
                    continue
                if attempts >= self.max_per_tick:
                    self.log(f"web-push tick capped {report.as_log()}")
                    return report
                attempts += 1
                code = self.sender.send(
                    dict(sub), self._payload(fire), ttl=self.ttl, topic=self._topic(fire)
                )
                if code in (200, 201, 202):
                    state = "sent"
                    report.sent += 1
                elif code in (404, 410):
                    state = "gone"
                    self.store.retire(sub["id"], "gone", now)
                    report.retired += 1
                elif code == 0 or code == 429 or code >= 500:
                    tries = 1 + (done["attempts"] if done is not None else 0)
                    state = "failed" if tries >= MAX_ATTEMPTS else "retry"
                    report.retried += state == "retry"
                    report.failed += state == "failed"
                else:
                    state = "failed"
                    report.failed += 1
                self.store.record(sub["id"], fire["reminder_id"], dedup, state, code, now)
        if report.due:
            self.log(f"web-push tick {report.as_log()}")
        return report

    @staticmethod
    def _payload(fire: Mapping[str, Any]) -> bytes:
        text = str(fire["text"])
        body = text if len(text) <= MAX_BODY_CHARS else text[: MAX_BODY_CHARS - 1] + "…"
        return json.dumps(
            {
                "v": 1,
                "reminder_id": fire["reminder_id"],
                "key": fire["key"],
                "fire_at": fire["fire_at"],
                "body": body,
                "links": sorted((fire.get("link_names") or {}).values())[:3],
            },
            ensure_ascii=False,
        ).encode()

    @staticmethod
    def _topic(fire: Mapping[str, Any]) -> str:
        # RFC 8030 Topic: up to 32 URL-safe characters; a newer message for the same fire replaces.
        return hashlib.sha256(f"{fire['reminder_id']}|{fire['key']}".encode()).hexdigest()[:32]

    def send_agent_message(
        self,
        actor: str,
        agent_id: str,
        message_id: str,
        text: str,
        *,
        title: str | None = None,
        conversation_id: str | None = None,
    ) -> int:
        """Announce an agent's new message to this person's devices, once per device.

        The payload is fixed text and ids (never the message), the dedup key is the message id,
        and the same retry and retirement rules as reminders apply. Returns how many were sent.
        ``title`` names the instance that speaks («Quirón · its scope», #177);
        ``conversation_id`` is the thread the message is in, which a tap opens (#190).
        """
        now = self.clock()
        workspace = self.service.workspace
        source = f"agent:{agent_id}"
        payload = json.dumps(
            {
                "v": 1,
                "kind": "agent_message",
                "agent_id": agent_id,
                "message_id": message_id,
                "body": text[:MAX_BODY_CHARS],
                **({"title": title[:MAX_TITLE_CHARS]} if title else {}),
                **({"conversation_id": conversation_id} if conversation_id else {}),
            },
            ensure_ascii=False,
        ).encode()
        topic = hashlib.sha256(f"{source}|{message_id}".encode()).hexdigest()[:32]
        sent = 0
        for sub in self.store.active(workspace, actor):
            if sub["expires_ms"] is not None and sub["expires_ms"] <= now.timestamp() * 1000:
                self.store.retire(sub["id"], "expired", now)
                continue
            done = self.store.delivery(sub["id"], source, message_id)
            if done is not None and (
                done["state"] in {"sent", "failed", "gone"} or done["attempts"] >= MAX_ATTEMPTS
            ):
                continue
            code = self.sender.send(dict(sub), payload, ttl=self.ttl, topic=topic)
            if code in (200, 201, 202):
                state = "sent"
                sent += 1
            elif code in (404, 410):
                state = "gone"
                self.store.retire(sub["id"], "gone", now)
            else:
                state = "failed"
            self.store.record(sub["id"], source, message_id, state, code, now)
        return sent

    def start(self, interval_seconds: float = 60.0) -> threading.Thread:
        def run() -> None:
            while not self._stop.wait(interval_seconds):
                try:
                    self.tick()
                except Exception as error:  # noqa: BLE001 - keep the emitter alive; type only
                    self.log(f"web-push tick failed: {type(error).__name__}")

        thread = threading.Thread(target=run, name="web-push-emitter", daemon=True)
        thread.start()
        return thread

    def stop(self) -> None:
        self._stop.set()
