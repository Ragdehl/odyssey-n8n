"""«@Mnemósine» and «Hablar con Mnemósine» (Edgar 27/12/2026): she answers in her own role,
reusing the @mention routing (turn mode, no planner call), reads notes only through the read
tools, and saves nothing: no note, no setting, no activation run. Synthetic account and a
synthetic responder (no provider call)."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from odyssey_core.atomic_facts import append_atomic_facts
from odyssey_core.local_conversations import LocalConversationStore
from odyssey_runtime import agent_chat, conversation_agents, mnemosyne
from tests.runtime.test_shared_engine import (  # noqa: F401 - fixture used by name
    ANA,
    world,
)


def _snapshot(vault):
    return subprocess.run(
        ["git", "status", "--porcelain", "--untracked-files=all"],
        cwd=vault,
        capture_output=True,
        text=True,
        check=True,
    ).stdout + "".join(p.read_text() for p in sorted(vault.rglob("*.md")) if ".git" not in p.parts)


def test_addressed_mnemosyne_answers_in_her_role_and_saves_nothing(world, monkeypatch) -> None:  # noqa: F811
    seen: list[dict] = []

    def respond(self, context, reader=None):
        seen.append({"prompt": self.prompt, "context": context, "reader": reader is not None})
        return {
            "explanation": "Solo tengo su nota.",
            "message": "De Ana Demo sé que vive en Soria.",
        }

    monkeypatch.setattr(agent_chat.PersonalAgentResponder, "respond", respond)
    host = world["host"]
    runtime = host.composition(ANA)
    vault = world["base"] / "ana-demo" / "vault"
    # Her own note holds facts (live 27/12: the context failed to serialize them).
    self_note = next(p for p in vault.rglob("*.md") if p.name.startswith("ana-demo"))
    self_note.write_text(
        self_note.read_text(encoding="utf-8")
        + append_atomic_facts(
            "", ("Me he apuntado a cerámica.",), "req-self", (0,), "2026-12-27T10:00:00Z"
        ),
        encoding="utf-8",
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(vault),
            "-c",
            "user.name=f",
            "-c",
            "user.email=f@example.invalid",
            "commit",
            "-qam",
            "self fact",
        ],
        check=True,
    )
    before = _snapshot(vault)
    root = runtime.conversation_root_resolver.resolve(ANA.stable_user_id)
    state_before = mnemosyne.load_state(root, runtime.queue_workspace)
    assert conversation_agents.MNEMOSYNE in conversation_agents.addressable_agents(
        ANA.stable_user_id
    )
    result = runtime.execute_product(
        "¿Qué recuerdas de mí?", "chat-1", "thread-m", ANA, None, addressed_agent="mnemosyne"
    )
    assert result["status"] == "completed", result
    assert result["message"] == "De Ana Demo sé que vive en Soria."
    (call,) = seen
    assert call["prompt"] == "mnemosyne-chat.txt" and call["reader"] is True
    assert call["context"]["message"] == "¿Qué recuerdas de mí?"
    assert set(call["context"]) == {
        "now",
        "language",
        "person",
        "message",
        "conversation",
        "memory",
    }
    assert call["context"]["person"] == {"note_id": "ana-demo", "name": "Ana Demo"}
    json.dumps(call["context"])  # what the provider receives must serialize
    assert result.get("speaker_id") == "mnemosyne", {k: result.get(k) for k in ("speaker_id",)}
    turns = LocalConversationStore(root, "thread-m").load_main_page()["turns"]
    assert [(t["role"], t.get("addressed_agent")) for t in turns] == [("user", "mnemosyne")]
    # Nothing saved: the vault, her settings, runs and messages are as before.
    assert _snapshot(vault) == before
    state_after = mnemosyne.load_state(root, runtime.queue_workspace)
    for key in ("settings", "runs", "messages", "follow_ups"):
        assert state_after[key] == state_before[key]
    # Without the mention the conversation goes back to the ordinary route (turn mode).
    assert conversation_agents.read_state(root, "thread-m", runtime.queue_workspace)["agent"] == (
        "odyssey"
    )


def test_the_sheet_summary_says_active_paused_or_disabled_and_the_next_check(tmp_path) -> None:
    zone = ZoneInfo("Europe/Madrid")
    now = datetime(2026, 12, 27, 12, 0, tzinfo=zone)
    state = mnemosyne.load_state(tmp_path, "w")
    summary = mnemosyne.schedule_summary(state, now)
    assert (summary["status"], summary["next_check"], summary["last_check"]) == (
        "disabled",
        None,
        None,
    )
    mnemosyne.update_settings(state, {"enabled": True, "step": "daily"}, now.date())
    summary = mnemosyne.schedule_summary(state, now)
    assert summary["status"] == "active" and summary["times"] == ["19:00"]
    assert datetime.fromisoformat(summary["next_check"]) == datetime(
        2026, 12, 27, 19, 0, tzinfo=zone
    )
    state["runs"].append({"key": "k", "at": now.isoformat(), "outcome": "silent:nothing_new"})
    assert mnemosyne.schedule_summary(state, now)["last_check"] == {
        "at": now.isoformat(),
        "outcome": "silent:nothing_new",
    }
    pause = (now + timedelta(days=7)).isoformat()
    mnemosyne.update_settings(state, {"paused_until": pause}, now.date())
    summary = mnemosyne.schedule_summary(state, now)
    assert summary["status"] == "paused"
    assert datetime.fromisoformat(summary["next_check"]) >= now + timedelta(days=7)
