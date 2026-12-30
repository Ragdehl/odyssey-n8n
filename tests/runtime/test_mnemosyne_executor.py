"""Mnemósine's executor, operations and push notice, offline (26/12/2026).

Real RuntimeComposition over a synthetic vault; the model turn is a stub class standing in for
PersonalAgentResponder. Covered: the executor runs only behind ODYSSEY_AGENT_ACTIVATIONS=1, visits
only opted-in accounts (an unreadable registry runs nobody), claims an occurrence once, never holds
the conversation lock during the model call, halts on a quota rejection, announces a message with
fixed text once per device, and the mnemosyne_* operations accept exact payloads only.
"""

from __future__ import annotations

import json
import subprocess
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

from odyssey_core.atomic_facts import append_atomic_facts
from odyssey_core.identity_boundary import AuthenticatedActorContext, SelfBindingRepository
from odyssey_core.storage import VaultRepository
from odyssey_runtime import agent_chat, composition, mnemosyne
from odyssey_runtime.web_push import PushStore, WebPushEmitter
from scripts import odyssey_mvp_fixtures as fixtures
from tests.core.test_context import KeywordEmbedder

ROOT = Path(__file__).parents[2]
ZONE = ZoneInfo("Europe/Madrid")
ALEX = AuthenticatedActorContext("00000000-0000-4000-8000-000000000001")
BEA = AuthenticatedActorContext("00000000-0000-4000-8000-000000000002")
DUE = datetime(2026, 12, 27, 19, 0, tzinfo=ZONE)  # every_2_days at 19:00 from 2026-12-27

MESSAGE = {
    "explanation": "Ana empieza un trabajo nuevo; preguntar cómo le va acompaña la situación.",
    "decision": "message",
    "kind": "question",
    "text": "¿Qué tal le va a Ana en el trabajo nuevo?",
    "topic": {"label": "trabajo de Ana", "note_ids": ["ana"], "date_key": None},
    "follow_up": None,
}


class Responder:
    """Stands in for PersonalAgentResponder; records whether the lock was free during the call."""

    calls: list[dict[str, Any]] = []
    output: Any = MESSAGE
    runtime: Any = None

    def __init__(self, **_: Any) -> None:
        self.model, self.last_usage = "stub", {}

    def respond(self, context: Any, reader: Any) -> Any:
        free = threading.Event()

        def probe() -> None:
            if Responder.runtime._conversation_lock.acquire(blocking=False):
                Responder.runtime._conversation_lock.release()
                free.set()

        worker = threading.Thread(target=probe)
        worker.start()
        worker.join()
        Responder.calls.append({"lock_free": free.is_set()})
        if isinstance(Responder.output, BaseException):
            raise Responder.output
        return Responder.output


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
    vault = tmp_path / "vault"
    body = append_atomic_facts(
        "Vivo en Logroño.\n",
        ("Ana empieza un trabajo nuevo.",),
        "req-seed",
        (0,),
        "2026-12-20T10:00:00Z",
    )
    for row in (
        fixtures.FixtureNote("people/alex-test.md", "alex-test", "Alex Test", "person", body),
        fixtures.FixtureNote("people/ana.md", "ana", "Ana", "person", "Mi hermana.\n"),
        fixtures.FixtureNote("people/bea-test.md", "bea-test", "Bea Test", "person", ""),
    ):
        (vault / row.path).parent.mkdir(parents=True, exist_ok=True)
        (vault / row.path).write_text(fixtures._markdown(row, schema), encoding="utf-8")
    _git(vault, "init", "--quiet")
    _git(vault, "add", ".")
    _git(vault, "commit", "--quiet", "-m", "synthetic baseline")
    schema_path = tmp_path / "note-schema.json"
    schema_path.write_text(json.dumps(schema), encoding="utf-8")
    for name in ("runtime", "state", "pending"):
        (tmp_path / name).mkdir()
    bindings = SelfBindingRepository(tmp_path / "state", VaultRepository(vault), schema)
    bindings.bind(ALEX.stable_user_id, "alex-test")
    bindings.bind(BEA.stable_user_id, "bea-test")
    for key, value in {
        "ODYSSEY_VAULT_ROOT": vault,
        "ODYSSEY_RUNTIME_ROOT": tmp_path / "runtime",
        "ODYSSEY_STATE_ROOT": tmp_path / "state",
        "ODYSSEY_PENDING_ROOT": tmp_path / "pending",
        "ODYSSEY_SCHEMA_PATH": schema_path,
        "ODYSSEY_SYNTHETIC_WRITE_PIPELINE": "1",
        "ODYSSEY_TEST_CLOCK_NOW": "2026-12-26T12:00:00+01:00",
        "ODYSSEY_ACTOR": ALEX.stable_user_id,
        "TZ": "Europe/Madrid",
    }.items():
        monkeypatch.setenv(key, str(value))
    monkeypatch.delenv("ODYSSEY_AGENT_ACTIVATIONS", raising=False)
    monkeypatch.setattr(composition, "FastEmbedTextEmbedder", lambda **kw: KeywordEmbedder())
    monkeypatch.setattr(agent_chat, "PersonalAgentResponder", Responder)
    Responder.calls, Responder.output = [], MESSAGE
    runtime = composition.build_runtime_from_environment()
    Responder.runtime = runtime
    return {"runtime": runtime, "state": tmp_path / "state", "vault": vault}


def _news(world: dict[str, Any], text: str = "Ana empieza un trabajo nuevo el lunes.") -> None:
    """A fact written after the person opted in (the baseline counts earlier ones as seen)."""
    path = world["vault"] / "people/alex-test.md"
    content = path.read_text(encoding="utf-8")
    head, _, body = content.partition("\n---\n")
    path.write_text(
        head
        + "\n---\n"
        + append_atomic_facts(
            body, (text,), "req-news-" + str(len(content)), (0,), "2026-12-27T10:00:00Z"
        ),
        encoding="utf-8",
    )


def _baseline(world: dict[str, Any], actor: AuthenticatedActorContext) -> None:
    """Opt in and take the first look silently (since 27/12 the first look sees recent facts)."""
    _opt_in(world["runtime"], actor)
    output, Responder.output = Responder.output, {**MESSAGE, "decision": "silent"}
    try:
        world["runtime"].mnemosyne_activate(
            actor.stable_user_id, now=DUE - timedelta(days=1), force=True
        )
    finally:
        Responder.output = output
        Responder.calls = []  # the tests count the calls after the first look


def _opt_in(runtime: Any, actor: AuthenticatedActorContext, **changes: Any) -> dict[str, Any]:
    return runtime.notes(
        "mnemosyne_settings",
        {"changes": {"enabled": True, "start": "2026-12-27", **changes}},
        actor,
    )


def test_the_executor_is_off_unless_switched_on(world, monkeypatch) -> None:
    runtime = world["runtime"]
    assert runtime.start_periodic_executor(3600) is None
    state = runtime.notes("mnemosyne_state", {}, ALEX)
    assert state["executor"] is False and state["settings"]["enabled"] is False
    monkeypatch.setenv("ODYSSEY_AGENT_ACTIVATIONS", "1")
    thread = runtime.start_periodic_executor(3600)
    assert thread is not None and thread.is_alive()
    runtime._periodic_stop.set()
    thread.join(5)


def test_only_opted_in_accounts_run_once_per_occurrence_without_holding_the_lock(world) -> None:
    runtime = world["runtime"]
    assert runtime.mnemosyne_tick(DUE) == []  # nobody opted in
    _baseline(world, ALEX)
    _news(world)
    report = runtime.mnemosyne_tick(DUE)
    assert [row["outcome"] for row in report] == ["message"]
    assert Responder.calls == [{"lock_free": True}]
    # The same occurrence again: already done, no second call.
    assert [row["outcome"] for row in runtime.mnemosyne_tick(DUE)] == ["not_due"]
    assert len(Responder.calls) == 1
    state = runtime.notes("mnemosyne_state", {}, ALEX)
    assert [m["text"] for m in state["messages"]] == [MESSAGE["text"]]
    # Bea never opted in: nothing of hers exists.
    assert runtime.notes("mnemosyne_state", {}, BEA)["messages"] == []
    # Opting out removes the account from the executor's visits.
    runtime.notes("mnemosyne_settings", {"changes": {"enabled": False}}, ALEX)
    assert runtime.mnemosyne_tick(DUE + timedelta(days=2)) == []


def test_an_unreadable_registry_runs_nobody(world) -> None:
    runtime = world["runtime"]
    _opt_in(runtime, ALEX)
    runtime._mnemosyne_registry().write_text("{not json", encoding="utf-8")
    assert runtime.mnemosyne_tick(DUE) == []
    assert Responder.calls == []


def test_a_quota_rejection_halts_the_executor(world) -> None:
    runtime = world["runtime"]
    _baseline(world, ALEX)
    _baseline(world, BEA)
    _news(world)

    class Quota(Exception):
        status_code = 429
        code = "insufficient_quota"

    Responder.output = Quota("insufficient_quota")
    report = runtime.mnemosyne_tick(DUE)
    assert report[0]["error"] == "PROVIDER_QUOTA_EXHAUSTED"
    assert len(report) == 1  # the other account is not tried
    assert runtime.mnemosyne_tick(DUE + timedelta(days=2)) == []
    assert runtime.notes("mnemosyne_state", {}, ALEX)["executor"] is False


class Sender:
    def __init__(self, code: int = 201) -> None:
        self.code, self.sent = code, []

    def send(self, sub, payload, *, ttl, topic):
        self.sent.append(json.loads(payload))
        return self.code


class Service:
    workspace = "vault"


def test_the_push_notice_is_fixed_text_once_per_device(tmp_path: Path) -> None:
    store = PushStore(tmp_path / "push.sqlite3")
    now = datetime(2026, 12, 27, 19, 0, tzinfo=ZONE)
    for endpoint in (
        "https://fcm.googleapis.com/fcm/send/a",
        "https://fcm.googleapis.com/fcm/send/b",
    ):
        store.subscribe(
            "vault",
            ALEX.stable_user_id,
            {"endpoint": endpoint, "keys": {"p256dh": "BPk" + "A" * 84, "auth": "A" * 22}},
            "phone",
            now,
        )
    sender = Sender()
    emitter = WebPushEmitter(Service(), store, sender, lambda: now)
    assert (
        emitter.send_agent_message(ALEX.stable_user_id, "mnemosyne", "m-1", mnemosyne.PUSH_TEXT)
        == 2
    )
    assert (
        emitter.send_agent_message(ALEX.stable_user_id, "mnemosyne", "m-1", mnemosyne.PUSH_TEXT)
        == 0
    )
    assert {json.dumps(p, sort_keys=True) for p in sender.sent} == {
        json.dumps(
            {
                "v": 1,
                "kind": "agent_message",
                "agent_id": "mnemosyne",
                "message_id": "m-1",
                "body": "Mnemósine te ha escrito",
            },
            sort_keys=True,
        )
    }
    assert emitter.send_agent_message(BEA.stable_user_id, "mnemosyne", "m-2", "x") == 0
    # #177: a personal agent's notice names its instance (archetype and scope) as its title.
    sent = emitter.send_agent_message(
        ALEX.stable_user_id, "pa-1", "m-3", "Hola", title="Quirón · Cerámica"
    )
    assert sent == 2 and sender.sent[-1]["title"] == "Quirón · Cerámica"


def test_a_delivered_message_is_announced_only_when_the_person_asked(world) -> None:
    runtime = world["runtime"]
    notices: list[tuple[str, str]] = []

    class Emitter:
        def send_agent_message(self, actor, agent_id, message_id, text, *, conversation_id=None):
            assert conversation_id == "mnemosyne"  # a tap opens her thread (#190)
            notices.append((agent_id, text))
            return 1

    runtime.web_push = {"emitter": Emitter(), "store": None, "public_key": "k"}
    _baseline(world, ALEX)
    _news(world)
    runtime.mnemosyne_tick(DUE)
    assert notices == []  # push is off by default
    runtime.notes("mnemosyne_settings", {"changes": {"push": True}}, ALEX)
    state = runtime.notes("mnemosyne_state", {}, ALEX)
    runtime.notes(
        "mnemosyne_dismiss",
        {"message_id": state["messages"][0]["message_id"], "how": "ignore"},
        ALEX,
    )
    Responder.output = {**MESSAGE, "topic": {**MESSAGE["topic"], "label": "otra cosa"}}
    _news(world, "Ana ha firmado el contrato.")
    runtime.mnemosyne_tick(DUE + timedelta(days=2))
    assert notices == [("mnemosyne", "Mnemósine te ha escrito")]


def test_operations_take_exact_payloads_and_dismissals_are_recorded(world) -> None:
    runtime = world["runtime"]
    for operation, payload in (
        ("mnemosyne_state", {"extra": 1}),
        ("mnemosyne_settings", {}),
        ("mnemosyne_settings", {"changes": {"enabled": True}, "x": 1}),
        ("mnemosyne_settings", {"changes": {"unknown": 1}}),
        ("mnemosyne_dismiss", {"message_id": "m"}),
        ("mnemosyne_answer", {"message_id": "m", "message": "hola"}),
    ):
        with pytest.raises(ValueError):
            runtime.notes(operation, payload, ALEX)
    _baseline(world, ALEX)
    _news(world)
    runtime.mnemosyne_tick(DUE)
    message_id = runtime.notes("mnemosyne_state", {}, ALEX)["messages"][0]["message_id"]
    with pytest.raises(ValueError):
        runtime.notes(
            "mnemosyne_dismiss", {"message_id": message_id, "how": "pause", "days": 3}, ALEX
        )
    result = runtime.notes("mnemosyne_dismiss", {"message_id": message_id, "how": "omit"}, ALEX)
    assert result == {"kind": "mnemosyne_dismiss", "status": "rejected"}
    state = runtime.notes("mnemosyne_state", {}, ALEX)
    assert [o["label"] for o in state["omitted"]] == ["trabajo de Ana"]
    assert state["steps"][0] == "several_daily" and "monthly" in state["steps"]
    # Another account cannot see or act on Alex's message.
    with pytest.raises(ValueError):
        runtime.notes("mnemosyne_dismiss", {"message_id": message_id, "how": "ignore"}, BEA)
