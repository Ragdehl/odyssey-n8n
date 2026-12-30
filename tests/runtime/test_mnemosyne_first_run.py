"""Mnemósine after her first real activation (27/12/2026), offline and synthetic.

Edgar's first activation recited an agenda date: the baseline had marked every fact as seen, so
the only evidence left was that date. Her message showed as «Completed», could not be answered
from her thread, and no device had ever been subscribed to notices. Covered here (Core's
technical part only, the model is a stub):

- the first look hands her the most recently captured facts (bounded), the rest examined;
- news beyond the evidence cap is not marked seen: it waits for the next activation;
- a first look cut by the weekly cap is not consumed;
- her thread is listed by its messages (unread, read, awaiting), not by a technical status;
- opening it reads her messages; writing in it answers them through the ordinary request
  (one write, by Hermes);
- the person's reply operations stay exact and per account.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest

from odyssey_core.atomic_facts import append_atomic_facts, parse_atomic_facts
from odyssey_core.notes import parse_note
from odyssey_runtime import mnemosyne
from tests.runtime.test_mnemosyne import NOW, SCHEMA, SILENT, Model, _activate, _ask
from tests.runtime.test_mnemosyne_executor import (  # noqa: F401 - fixture
    ALEX,
    BEA,
    DUE,
    Responder,
    _baseline,
    _news,
    world,
)


def _note_with_days(note_id: str, days: list[tuple[str, list[str]]]) -> dict[str, Any]:
    """A note whose facts were captured on several days, read as Mnemósine reads notes."""
    body = ""
    for index, (day, facts) in enumerate(days):
        body = append_atomic_facts(
            body, tuple(facts), f"req-{note_id}-{index}", tuple(range(len(facts))), day
        )
    markdown = f"---\nid: {note_id}\nname: {note_id.title()}\ntype: person\n---\n{body}"

    class Repo:
        def list_markdown_paths(self):
            return ["n.md"]

        def read_text(self, _path):
            return markdown

    return mnemosyne.read_notes(Repo(), SCHEMA)[0]


def test_capture_dates_follow_the_added_headings() -> None:
    note = _note_with_days(
        "eva",
        [("2026-11-02T10:00:00Z", ["Antiguo."]), ("2026-12-26T10:00:00Z", ["Reciente."])],
    )
    assert [f.text for f in note["facts"]] == ["Antiguo.", "Reciente."]
    assert note["captured"] == ("2026-11-02", "2026-12-26")
    body = parse_note(
        "---\nid: x\n---\n" + append_atomic_facts("", ("a",), "r", (0,), "2026-12-01T09:00:00Z")
    ).content
    assert parse_atomic_facts(body)[0].text == "a"


def test_the_first_look_gives_the_recent_facts_and_old_ones_never_come_back(tmp_path) -> None:
    old = [f"Hecho antiguo {i}." for i in range(30)]
    recent = ["El 3 de enero es el bautizo de Tomás.", "Tomás es mi sobrino."]
    notes = [
        _note_with_days("eva", [("2026-10-01T10:00:00Z", old), ("2026-12-26T10:00:00Z", recent)])
    ]
    model = Model(SILENT, SILENT)
    _activate(tmp_path, notes, model)
    context = model.contexts[0]
    facts = [i for i in context["evidence"] if i["kind"] == "recent_fact"]
    assert context["first_look"] is True
    assert len(facts) == mnemosyne.FIRST_LOOK_FACTS
    assert {f["text"] for f in facts[:2]} == set(recent)  # the present comes first
    assert facts[0]["captured"] == "2026-12-26"
    # Nothing new afterwards: the history was examined once, not replayed as news.
    _activate(tmp_path, notes, model, NOW + timedelta(days=4))
    later = model.contexts[1] if len(model.contexts) > 1 else {"evidence": []}
    assert all(i["kind"] not in {"new_fact", "recent_fact"} for i in later["evidence"])


def test_news_beyond_the_cap_waits_for_the_next_activation(tmp_path) -> None:
    base = [_note_with_days("eva", [("2026-12-01T10:00:00Z", ["Base."])])]
    _activate(tmp_path, base, Model(SILENT))
    many = [f"Novedad {i}." for i in range(mnemosyne.MAX_EVIDENCE + 10)]
    notes = [
        _note_with_days(
            "eva", [("2026-12-01T10:00:00Z", ["Base."]), ("2026-12-27T10:00:00Z", many)]
        )
    ]
    model = Model(SILENT, SILENT)
    _activate(tmp_path, notes, model, NOW + timedelta(days=1))
    first = [i["text"] for i in model.contexts[0]["evidence"] if i["kind"] == "new_fact"]
    assert len(first) == mnemosyne.MAX_EVIDENCE
    _activate(tmp_path, notes, model, NOW + timedelta(days=2))
    second = [i["text"] for i in model.contexts[1]["evidence"] if i["kind"] == "new_fact"]
    assert len(second) == 10 and not set(first) & set(second)
    assert set(first) | set(second) == set(many)


def test_a_first_look_cut_by_the_weekly_cap_is_not_consumed(tmp_path) -> None:
    notes = [_note_with_days("eva", [("2026-12-26T10:00:00Z", ["Algo reciente."])])]
    state = mnemosyne.load_state(tmp_path, "vault")
    state["settings"]["max_messages_per_week"] = 0
    mnemosyne.save_state(tmp_path, "vault", state)
    model = Model(SILENT)
    assert _activate(tmp_path, notes, model)["outcome"] == "silent:message_limit"
    assert mnemosyne.load_state(tmp_path, "vault")["baseline_done"] is False
    state = mnemosyne.load_state(tmp_path, "vault")
    state["settings"]["max_messages_per_week"] = 2
    mnemosyne.save_state(tmp_path, "vault", state)
    _activate(tmp_path, notes, model, NOW + timedelta(days=8))
    assert model.contexts[0]["first_look"] is True


def test_read_answered_and_thread_view(tmp_path) -> None:
    model = Model(SILENT, _ask(kind="reminder_note", text="Leo cumple el 30.", ids=("leo",)))
    _activate(tmp_path, [_note_with_days("leo", [("2026-12-20T10:00:00Z", ["Hola."])])], model)
    notes = [
        _note_with_days(
            "leo", [("2026-12-20T10:00:00Z", ["Hola."]), ("2026-12-27T10:00:00Z", ["Nuevo."])]
        )
    ]
    assert _activate(tmp_path, notes, model, NOW + timedelta(days=1))["outcome"] == "message"
    state = mnemosyne.load_state(tmp_path, "vault")
    assert mnemosyne.thread_view(state) == {"agent_id": "mnemosyne", "unread": 1, "awaiting": False}
    assert mnemosyne.mark_read(state, NOW) == 1 and mnemosyne.mark_read(state, NOW) == 0
    assert mnemosyne.thread_view(state)["unread"] == 0
    assert state["messages"][0]["status"] == "sent"  # read is not answered
    assert mnemosyne.mark_answered_in_thread(state, "req-1", NOW) == 1
    assert state["messages"][0]["status"] == "answered"


def _listed(runtime: Any, actor: Any) -> dict[str, Any]:
    items = runtime.list_conversations(actor)
    return next(i for i in items if i["conversation_id"] == mnemosyne.THREAD_ID)


def test_her_thread_is_listed_by_her_messages_and_answered_by_writing_in_it(world) -> None:  # noqa: F811
    runtime = world["runtime"]
    Responder.output = SILENT  # the first look stays silent here
    _baseline(world, ALEX)
    Responder.output = _ask(kind="reminder_note", text="El 3 es el bautizo de Tomás.", ids=("ana",))
    _news(world)
    runtime.mnemosyne_tick(DUE)
    item = _listed(runtime, ALEX)
    assert item["agent_messages"] == {"agent_id": "mnemosyne", "unread": 1, "awaiting": False}
    assert item["follow_up"]["state"] == "pending" and "agent" in item["follow_up"]["reasons"]
    assert item["has_conversational_support"] is True
    # Another account sees nothing of hers and cannot read them.
    assert all(i["conversation_id"] != mnemosyne.THREAD_ID for i in runtime.list_conversations(BEA))
    assert runtime.notes("mnemosyne_read", {}, BEA) == {"kind": "mnemosyne_read", "read": 0}
    with pytest.raises(ValueError):
        runtime.notes("mnemosyne_read", {"x": 1}, ALEX)
    assert runtime.notes("mnemosyne_read", {}, ALEX) == {"kind": "mnemosyne_read", "read": 1}
    item = _listed(runtime, ALEX)
    assert item["agent_messages"]["unread"] == 0
    assert item["follow_up"]["state"] != "pending"
    # Writing in her thread is an ordinary request (Hermes) that answers her message.
    head = (world["vault"] / ".git").stat().st_mtime_ns
    runtime.execute_product(
        "Sí, ya tengo el regalo para Tomás.", "req-reply-1", mnemosyne.THREAD_ID, ALEX
    )
    stored = runtime.notes("mnemosyne_state", {}, ALEX)["messages"][0]
    assert stored["status"] == "answered" and stored["answered_request_id"] == "req-reply-1"
    assert (world["vault"] / ".git").stat().st_mtime_ns >= head


def test_her_state_file_is_not_created_by_listing_or_writing(world) -> None:  # noqa: F811
    runtime = world["runtime"]
    root = runtime.conversation_root_resolver.resolve(ALEX.stable_user_id)
    runtime.execute_product("Hola.", "req-x", mnemosyne.THREAD_ID, ALEX)
    runtime.list_conversations(ALEX)
    assert not mnemosyne._state_path(root, runtime.queue_workspace).exists()


def test_the_public_edge_accepts_the_read_operation_only_empty() -> None:
    from odyssey_runtime import public_edge

    assert public_edge._FORGE_FIELDS["mnemosyne_read"] == ()  # noqa: SLF001


def test_an_account_can_have_its_first_look_once_more_keeping_everything_else(tmp_path) -> None:
    """Edgar's account (28/12): its first activation predates the first look."""
    old = [f"Hecho antiguo {i}." for i in range(30)]
    recent = ["El 3 de enero es el bautizo de Tomás.", "Tomás es mi sobrino."]
    notes = [
        _note_with_days("eva", [("2026-10-01T10:00:00Z", old), ("2026-12-26T10:00:00Z", recent)])
    ]
    # As it was: every fact seen before her turn, a reminder sent, a follow-up kept.
    state = mnemosyne.load_state(tmp_path, "vault")
    state["settings"].update(enabled=True, push=True, max_messages_per_week=10)
    state["seen"] = sorted(
        mnemosyne._fact_key(n["id"], f.locator) for n in notes for f in n["facts"]
    )
    state["baseline_done"] = True
    state["messages"] = [
        {
            "kind": "reminder_note",
            "text": "El bautizo de Tomás es el 3 de enero.",
            "topic": {"label": "bautizo de Tomás", "note_ids": ["eva"], "date_key": "k:2027"},
            "message_id": "m-1",
            "sent_at": NOW.isoformat(),
            "status": "sent",
        }
    ]
    state["follow_ups"] = [
        {"label": "regalo", "note_ids": ["eva"], "after": "2027-01-04", "status": "open"}
    ]
    mnemosyne.save_state(tmp_path, "vault", state)
    before = mnemosyne.load_state(tmp_path, "vault")

    later = NOW + timedelta(hours=1)
    assert mnemosyne.reopen_first_look(state, later) is True
    assert mnemosyne.reopen_first_look(state, later + timedelta(hours=1)) is False  # once
    mnemosyne.save_state(tmp_path, "vault", state)
    changed = mnemosyne.load_state(tmp_path, "vault")
    assert {k for k in changed if changed.get(k) != before.get(k)} == {
        "baseline_done",
        "first_look_reopened_at",
    }

    model = Model(SILENT, SILENT)
    _activate(tmp_path, notes, model, NOW + timedelta(days=1))
    context = model.contexts[0]
    facts = [i for i in context["evidence"] if i["kind"] == "recent_fact"]
    assert context["first_look"] is True and len(facts) == mnemosyne.FIRST_LOOK_FACTS
    assert {f["text"] for f in facts[:2]} == set(recent)
    assert context["memory"]["recent_messages"][0]["topic"] == "bautizo de Tomás"
    after = mnemosyne.load_state(tmp_path, "vault")
    assert after["baseline_done"] is True and set(before["seen"]) <= set(after["seen"])
    assert after["messages"] == before["messages"] and after["settings"] == before["settings"]
    # Asking again does nothing: the first look is never replayed.
    assert mnemosyne.reopen_first_look(after, NOW + timedelta(days=2)) is False
    _activate(tmp_path, notes, model, NOW + timedelta(days=5))
    if len(model.contexts) > 1:
        assert model.contexts[1]["first_look"] is False


def test_reopening_does_nothing_before_a_first_look_ran(tmp_path) -> None:
    state = mnemosyne.load_state(tmp_path, "vault")
    assert mnemosyne.reopen_first_look(state, NOW) is False
    assert "first_look_reopened_at" not in state
