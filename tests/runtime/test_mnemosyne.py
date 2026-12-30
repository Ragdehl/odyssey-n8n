"""Mnemósine's technical part, offline (design 26/12/2026): evidence, silence, limits, memory.

Synthetic notes only; the model turn is a stub. Meaning (what is worth saying) is never checked
here: these tests cover what Core decides before and after the turn.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from odyssey_core.atomic_facts import FactReference, append_atomic_facts, parse_atomic_facts
from odyssey_core.local_conversations import LocalConversationStore
from odyssey_runtime import agent_activation, mnemosyne

ZONE = ZoneInfo("Europe/Madrid")
NOW = datetime(2026, 12, 26, 19, 0, tzinfo=ZONE)
SCHEMA = {
    "types": [
        {
            "id": "person",
            "properties": [
                {"id": "birth_date", "value_type": "date"},
                {"id": "relationship_to_user", "value_type": "array[string]"},
            ],
        },
        {"id": "reminder", "managed_by": "reminders", "properties": []},
    ]
}


def _note(note_id: str, name: str, facts=(), refs=None, **metadata):
    body = (
        append_atomic_facts(
            "",
            tuple(facts),
            "req-" + hashlib.sha256("|".join(facts).encode()).hexdigest()[:12],
            tuple(range(len(facts))),
            "2026-12-20T10:00:00Z",
            references_by_fact=refs,
        )
        if facts
        else ""
    )
    return {
        "id": note_id,
        "name": name,
        "type": "person",
        "metadata": {"id": note_id, "name": name, "type": "person", **metadata},
        "facts": parse_atomic_facts(body),
    }


def _world(extra_fact: str | None = None):
    ana_refs = ((FactReference("participant", "Ana", "ana"),),) * 2
    notes = [
        _note("alex", "Alex", ["Comí con Ana.", "Ana empieza un trabajo nuevo."], refs=ana_refs),
        _note("ana", "Ana", relationship_to_user=["hermana"]),
        _note("leo", "Leo", birth_date="1990-12-30"),
    ]
    if extra_fact:
        notes[0] = _note(
            "alex",
            "Alex",
            ["Comí con Ana.", "Ana empieza un trabajo nuevo.", extra_fact],
            refs=ana_refs + ((),),
        )
    return notes


class Model:
    def __init__(self, *outputs):
        self.outputs, self.contexts = list(outputs), []

    def __call__(self, context):
        self.contexts.append(context)
        return self.outputs.pop(0), 0.001


def _ask(
    kind="question", text="¿Qué tal le va a Ana en el trabajo nuevo?", ids=("ana",), follow=None
):
    return {
        "explanation": "e",
        "decision": "message",
        "kind": kind,
        "text": text,
        "topic": {"label": "trabajo de Ana", "note_ids": list(ids), "date_key": None},
        "follow_up": follow,
    }


SILENT = {
    "explanation": "nada aporta",
    "decision": "silent",
    "kind": None,
    "text": None,
    "topic": None,
    "follow_up": None,
}


def _activate(root, notes, model, now=NOW):
    return mnemosyne.activate(
        root=root,
        workspace="vault",
        notes=notes,
        schema=SCHEMA,
        now=now,
        language="es",
        respond=model,
        force=True,
    )


def test_disabled_by_default_and_opting_in_does_not_replay_old_facts(tmp_path: Path) -> None:
    state = mnemosyne.load_state(tmp_path, "vault")
    assert state["settings"]["enabled"] is False
    model = Model(SILENT)
    assert (
        mnemosyne.activate(
            root=tmp_path,
            workspace="vault",
            notes=_world(),
            schema=SCHEMA,
            now=NOW,
            language="es",
            respond=model,
        )["outcome"]
        == "disabled"
    )
    record = _activate(tmp_path, _world(), model)
    # First look (27/12/2026): the recent facts give her the person's present, then the near
    # yearly date (Leo, 30/12); nothing is presented as new, and old facts never come back.
    kinds = [i["kind"] for i in model.contexts[0]["evidence"]]
    assert kinds[0] == "recent_fact" and "upcoming_date" in kinds and "new_fact" not in kinds
    assert model.contexts[0]["first_look"] is True
    assert record["outcome"] == "silent"
    # Nothing new and a call made recently: silence without calling the model.
    again = _activate(tmp_path, _world(), model, NOW + timedelta(hours=2))
    assert again["outcome"] == "silent:nothing_new" and len(model.contexts) == 1


def test_a_new_fact_may_produce_one_message_and_an_open_question_blocks_another(tmp_path) -> None:
    _activate(tmp_path, _world(), Model(SILENT))
    model = Model(
        _ask(),
        _ask(text="¿Y Ana qué tal?"),
        _ask(kind="reminder_note", text="Leo cumple el 30.", ids=("leo",)),
    )
    record = _activate(
        tmp_path, _world("Ana está nerviosa por su primer día."), model, NOW + timedelta(days=1)
    )
    assert record["outcome"] == "message"
    assert any(i["kind"] == "new_fact" for i in model.contexts[0]["evidence"])
    thread = LocalConversationStore(tmp_path, mnemosyne.THREAD_ID).load_main_page()["turns"]
    assert thread[-1]["text"].startswith("¿Qué tal le va a Ana")
    second = _activate(tmp_path, _world("Ana ya trabaja."), model, NOW + timedelta(days=2))
    assert second["outcome"] == "rejected:open_question"
    third = _activate(
        tmp_path, _world("Ana está contenta."), model, NOW + timedelta(days=2, hours=1)
    )
    assert third["outcome"] == "message"  # recalling something near is allowed meanwhile


def test_dated_facts_in_a_calendar_day_reach_the_evidence_and_reminders_do_not(tmp_path) -> None:
    """Pilot 27/12: «Mi madre Berta se opera de la rodilla el lunes» went to the Calendar day and
    Mnemósine never saw it, because every managed type was skipped."""
    schema = {
        "types": [
            *SCHEMA["types"],
            {"id": "calendar_day", "managed_by": "calendar", "properties": []},
        ]
    }
    body = append_atomic_facts(
        "",
        ("Mi madre Berta se opera de la rodilla el lunes.",),
        "req-cal",
        (0,),
        "2026-12-27T10:00:00Z",
        references_by_fact=((FactReference("participant", "Berta", "berta"),),),
    )
    files = {
        "calendar/days/2026-12-28.md": '---\nid: "2026-12-28"\nname: "2026-12-28"\n'
        'type: "calendar_day"\n---\n' + body,
        "reminders/r.md": '---\nid: "rem-1"\nname: "Comprar pan"\ntype: "reminder"\n---\n',
        "people/berta.md": '---\nid: "berta"\nname: "Berta"\ntype: "person"\n---\n',
    }

    class Repo:
        def list_markdown_paths(self):
            return sorted(files)

        def read_text(self, path):
            return files[path]

    notes = mnemosyne.read_notes(Repo(), schema)
    assert {n["id"] for n in notes} == {"2026-12-28", "berta"}
    _activate(tmp_path, [n for n in notes if n["id"] == "berta"], Model(SILENT))  # baseline
    evidence = mnemosyne.gather_evidence(
        notes, schema, mnemosyne.load_state(tmp_path, "vault"), NOW
    )
    assert any(
        i["kind"] == "new_fact" and "rodilla" in json.dumps(i, ensure_ascii=False)
        for i in evidence["items"]
    )


def test_message_ids_differ_between_accounts_on_the_same_schedule(tmp_path) -> None:
    ids = []
    for account in ("a", "b"):
        root = tmp_path / account
        _activate(root, _world(), Model(SILENT))
        record = _activate(
            root, _world("Ana cambia de trabajo."), Model(_ask()), NOW + timedelta(days=1)
        )
        ids.append(record["message_id"])
    assert ids[0] != ids[1]


def test_omitted_topics_leave_the_evidence_and_are_refused(tmp_path) -> None:
    _activate(tmp_path, _world(), Model(SILENT))
    model = Model(_ask())
    _activate(tmp_path, _world("Ana cambia de ciudad."), model, NOW + timedelta(days=1))
    state = mnemosyne.load_state(tmp_path, "vault")
    mnemosyne.dismiss(state, state["messages"][0]["message_id"], "omit", NOW)
    mnemosyne.save_state(tmp_path, "vault", state)
    notes = _world("Ana cambia de ciudad otra vez.")
    evidence = mnemosyne.gather_evidence(
        notes, SCHEMA, mnemosyne.load_state(tmp_path, "vault"), NOW + timedelta(days=2)
    )
    # Facts written in Alex's note still appear, but nothing whose note is Ana's.
    assert all(i["note_id"] != "ana" for i in evidence["items"])
    outcome, message, _ = mnemosyne.check_turn(
        _ask(), set(evidence["names"]), mnemosyne.load_state(tmp_path, "vault"), NOW.date()
    )
    assert outcome == "rejected:omitted_topic" and message is None


def test_a_follow_up_is_kept_and_returns_when_its_date_arrives(tmp_path) -> None:
    _activate(tmp_path, _world(), Model(SILENT))
    after = (NOW + timedelta(days=5)).date().isoformat()
    follow = {"label": "primer día de Ana", "note_ids": ["ana"], "after": after}
    _activate(
        tmp_path,
        _world("Ana empieza el lunes."),
        Model({**SILENT, "follow_up": follow}),
        NOW + timedelta(days=1),
    )
    early = mnemosyne.gather_evidence(
        _world("Ana empieza el lunes."),
        SCHEMA,
        mnemosyne.load_state(tmp_path, "vault"),
        NOW + timedelta(days=2),
    )
    assert not [i for i in early["items"] if i["kind"] == "follow_up"]
    due = mnemosyne.gather_evidence(
        _world("Ana empieza el lunes."),
        SCHEMA,
        mnemosyne.load_state(tmp_path, "vault"),
        NOW + timedelta(days=6),
    )
    assert [i["label"] for i in due["items"] if i["kind"] == "follow_up"] == ["primer día de Ana"]
    assert due["has_news"] is True


def test_a_follow_up_waits_while_a_question_is_open_and_returns_marked_deferred(tmp_path) -> None:
    """O1 (pilot 27/12): a due follow-up was consumed by a turn that could not raise it."""
    _activate(tmp_path, _world(), Model(SILENT))
    after = (NOW + timedelta(days=3)).date().isoformat()
    follow = {"label": "entrevista de Ana", "note_ids": ["ana"], "after": after}
    # Day 1: a question goes out and the agent sets a follow-up for day 3.
    _activate(
        tmp_path,
        _world("Ana tiene una entrevista."),
        Model(_ask(follow=follow)),
        NOW + timedelta(days=1),
    )
    # Day 4: the question is still open; the follow-up is due but waits, unconsumed.
    model = Model(SILENT)
    _activate(tmp_path, _world("Ana prepara la entrevista."), model, NOW + timedelta(days=4))
    assert not [i for i in model.contexts[0]["evidence"] if i["kind"] == "follow_up"]
    state = mnemosyne.load_state(tmp_path, "vault")
    (stored,) = state["follow_ups"]
    assert stored["status"] == "open" and stored["deferred_at"]
    # The person answers; on day 5 the follow-up returns, marked so the agent weighs it again.
    state["messages"][0]["status"] = "answered"
    mnemosyne.save_state(tmp_path, "vault", state)
    back = Model({**_ask(kind="check_in", text="¿Qué tal fue la entrevista de Ana?")})
    record = _activate(
        tmp_path, _world("Ana prepara la entrevista."), back, NOW + timedelta(days=5)
    )
    items = [i for i in back.contexts[0]["evidence"] if i["kind"] == "follow_up"]
    assert items == [
        {
            "kind": "follow_up",
            "label": "entrevista de Ana",
            "note_ids": ["ana"],
            "after": after,
            "deferred": True,
        }
    ]
    assert record["outcome"] == "message"
    assert mnemosyne.load_state(tmp_path, "vault")["follow_ups"][0]["status"] == "raised"


def test_a_rejected_turn_does_not_consume_a_follow_up(tmp_path) -> None:
    _activate(tmp_path, _world(), Model(SILENT))
    after = (NOW + timedelta(days=2)).date().isoformat()
    follow = {"label": "mudanza de Ana", "note_ids": ["ana"], "after": after}
    _activate(
        tmp_path,
        _world("Ana se muda."),
        Model({**SILENT, "follow_up": follow}),
        NOW + timedelta(days=1),
    )
    bad = _ask(kind="check_in", text="¿Qué tal la mudanza?", ids=("nadie",))
    record = _activate(tmp_path, _world("Ana se muda."), Model(bad), NOW + timedelta(days=3))
    assert record["outcome"] == "rejected:unknown_note"
    assert mnemosyne.load_state(tmp_path, "vault")["follow_ups"][0]["status"] == "open"
    _activate(tmp_path, _world("Ana se muda."), Model(SILENT), NOW + timedelta(days=4))
    assert mnemosyne.load_state(tmp_path, "vault")["follow_ups"][0]["status"] == "considered"


def test_weekly_message_cap_and_technical_checks(tmp_path) -> None:
    _activate(tmp_path, _world(), Model(SILENT))
    state = mnemosyne.load_state(tmp_path, "vault")
    state["settings"]["max_messages_per_week"] = 0
    mnemosyne.save_state(tmp_path, "vault", state)
    model = Model(_ask())
    assert _activate(tmp_path, _world("Algo nuevo."), model, NOW + timedelta(days=1))[
        "outcome"
    ] == ("silent:message_limit")
    assert model.contexts == []
    known = {"ana", "leo", "alex"}
    empty = mnemosyne.load_state(tmp_path / "other", "vault")
    assert (
        mnemosyne.check_turn(_ask(ids=("ghost",)), known, empty, NOW.date())[0]
        == "rejected:unknown_note"
    )
    assert (
        mnemosyne.check_turn(_ask(text="x" * 601), known, empty, NOW.date())[0] == "rejected:shape"
    )
    bad_follow = {**SILENT, "follow_up": {"label": "x", "note_ids": ["ana"], "after": "2020-01-01"}}
    assert mnemosyne.check_turn(bad_follow, known, empty, NOW.date())[2] is None


def test_slider_steps_plan_their_occurrences_and_never_force_a_message() -> None:
    def due_count(step: str, days: int) -> int:
        settings = {
            **mnemosyne.DEFAULT_SETTINGS,
            "enabled": True,
            "step": step,
            "start": "2026-12-01",
            "quiet_hours": {"start": "23:00", "end": "07:00"},
        }
        prefs = mnemosyne.activation(settings)
        rows = agent_activation.plan(
            "mnemosyne",
            prefs,
            [],
            datetime(2026, 12, 1, 6, 0, tzinfo=ZONE),
            horizon=timedelta(days=days),
        )
        return len([r for r in rows if r.status in ("scheduled", "due")])

    assert due_count("several_daily", 7) == 21
    assert due_count("twice_daily", 7) == 14
    assert due_count("daily", 7) == 7
    assert due_count("every_3_days", 9) == 3
    assert due_count("weekly", 28) == 4
    assert due_count("fortnightly", 28) == 2
    with pytest.raises(agent_activation.ActivationError):
        agent_activation.schedule_for_step("hourly", "2026-12-01")


def test_answer_conversation_carries_the_message_and_accounts_are_separate(tmp_path) -> None:
    a, b = tmp_path / "a", tmp_path / "b"
    _activate(a, _world(), Model(SILENT))
    _activate(a, _world("Ana empieza."), Model(_ask()), NOW + timedelta(days=1))
    state = mnemosyne.load_state(a, "vault")
    conversation = mnemosyne.answer_conversation(a, state["messages"][0], NOW + timedelta(days=1))
    turns = LocalConversationStore(a, conversation).load_main_page()["turns"]
    assert turns[0]["role"] == "assistant" and "Ana" in turns[0]["text"]
    assert mnemosyne.load_state(b, "vault")["messages"] == []
    assert not (b / "mnemosyne").exists()


def test_composition_pilot_two_accounts_reads_notes_and_answers_through_hermes(
    tmp_path, monkeypatch
) -> None:
    """P0 through the real composition: opt-in per account, read tools only, vault untouched."""
    from odyssey_core.local_conversations import ConversationRootResolver
    from odyssey_core.note_queries import NotesQueryService
    from odyssey_runtime.agent_chat import AgentChatError, PersonalAgentResponder
    from odyssey_runtime.composition import RuntimeComposition
    from tests.core.test_thread_follow_up import SCHEMA as VAULT_SCHEMA
    from tests.core.test_thread_follow_up import Embedder, _vault
    from tests.runtime.test_personal_agents import ALEX, BEA, _vault_digest

    monkeypatch.setenv("TZ", "Europe/Madrid")
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    monkeypatch.setenv("ODYSSEY_TEST_CLOCK_NOW", "2026-12-26T19:00:00+01:00")
    repository, index = _vault(tmp_path)
    before = _vault_digest(tmp_path)
    seen = []

    def turn(context, reader):
        seen.append(context)
        notes = reader("read_notes", {"note_ids": ["ana"], "query": "Ana", "related_limit": 3})
        with pytest.raises(AgentChatError):
            reader("execute_sql", {"sql": "select 1"})
        grey = [i for i in context["evidence"] if i["kind"] == "grey_reference"]
        return {
            "explanation": f"{len(notes['notes'])} nota leída; mención sin identificar",
            "decision": "message",
            "kind": "question",
            "text": f"¿Quién es «{grey[0]['mention']}» en lo que contaste de Ana?",
            "topic": {"label": "familia de Ana", "note_ids": ["ana"], "date_key": None},
            "follow_up": None,
        }

    runtime = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=NotesQueryService(repository, VAULT_SCHEMA, index),
        canonical_schema=VAULT_SCHEMA,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        notes_embedder=Embedder(),
    )
    responder = PersonalAgentResponder(synthetic=turn)
    assert runtime.mnemosyne_activate(ALEX, responder=responder) == {"outcome": "disabled"}
    with pytest.raises(mnemosyne.MnemosyneError):
        runtime.mnemosyne_settings(ALEX, {"step": "hourly"})
    runtime.mnemosyne_settings(ALEX, {"enabled": True, "step": "daily", "times": ["19:00"]})
    record = runtime.mnemosyne_activate(ALEX, responder=responder)
    assert record["outcome"] == "message", record
    assert runtime.mnemosyne_activate(BEA, responder=responder) == {"outcome": "disabled"}
    # The same instant is done: a second call does not activate twice.
    assert runtime.mnemosyne_activate(ALEX, responder=responder)["outcome"] == "not_due"
    message = runtime.mnemosyne_state(ALEX)["messages"][0]
    assert runtime.mnemosyne_state(BEA)["messages"] == []
    calls = []
    monkeypatch.setattr(
        RuntimeComposition, "execute_product", lambda self, *args: calls.append(args) or {"ok": 1}
    )
    runtime.mnemosyne_answer(ALEX, message["message_id"], "Mi hermana Mia.", "req-answer-1")
    text, request_id, conversation_id, _actor = calls[0]
    assert (text, request_id) == ("Mi hermana Mia.", "req-answer-1")
    root = ConversationRootResolver(tmp_path / "state").resolve(ALEX)
    first = LocalConversationStore(root, conversation_id).load_main_page()["turns"][0]
    assert first["text"] == message["text"]
    assert runtime.mnemosyne_state(ALEX)["messages"][0]["status"] == "answered"
    assert len(seen) == 1 and _vault_digest(tmp_path) == before


def test_p3_simulated_clock_three_weeks_daily_respects_schedule_and_message_cap(tmp_path) -> None:
    """P3: a clock ticking every hour for 21 days; the planner decides what is due."""
    state = mnemosyne.load_state(tmp_path, "vault")
    mnemosyne.update_settings(
        state,
        {"enabled": True, "step": "daily", "times": ["19:00"], "start": "2026-12-01"},
        NOW.date(),
    )
    mnemosyne.save_state(tmp_path, "vault", state)
    calls = []

    def model(context):
        calls.append(context["now"])
        return _ask(text=f"¿Y lo de Ana? {len(calls)}"), 0.001

    outcomes = []
    for hour in range(21 * 24):
        now = datetime(2026, 12, 28, 0, 0, tzinfo=ZONE) + timedelta(hours=hour)
        extra = f"Novedad {hour // 24}." if hour % 24 == 10 else None
        notes = _world(extra) if extra else _world(f"Novedad {(hour // 24)}.")
        record = mnemosyne.activate(
            root=tmp_path,
            workspace="vault",
            notes=notes,
            schema=SCHEMA,
            now=now,
            language="es",
            respond=model,
        )
        if record["outcome"] != "not_due":
            outcomes.append((now, record["outcome"]))
    assert len(outcomes) == 21 and all(at.hour == 19 for at, _ in outcomes)
    sent = mnemosyne.load_state(tmp_path, "vault")["messages"]
    weeks = {}
    for message in sent:
        week = datetime.fromisoformat(message["sent_at"]).isocalendar()[:2]
        weeks[week] = weeks.get(week, 0) + 1
    assert sent and max(weeks.values()) <= 2
    # One open question at a time: a new one only after the previous one expired (7 days).
    opened = sorted(datetime.fromisoformat(m["sent_at"]) for m in sent)
    assert all(b - a >= timedelta(days=7) for a, b in zip(opened, opened[1:], strict=False))
