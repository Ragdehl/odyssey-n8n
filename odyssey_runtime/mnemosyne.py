"""Mnemósine, a native companion agent (design: docs/architecture/mnemosyne-design.md, 26/12/2026).

Its mission is to know the person, understand their situations, accompany how they evolve and
remember. It never writes notes: what the person answers goes to Hermes as their own ordinary
message. An activation looks; it need not write.

Core's part here is technical only:

- the account's opt-in settings and Mnemósine's own state (messages, follow-ups, omitted topics,
  facts already seen, activation runs), in the account's own root, never in the vault;
- the evidence: pointers (note ids, names, fact text) gathered generically from the notes and the
  NoteSchema: new facts, follow-ups that are due, upcoming dates, grey references and properties
  a type declares but a frequent note lacks. No rule by type, field name or topic;
- whether a model call is worth making (nothing new → silence without a call), the limits
  (one message per activation, one open question, weekly message cap, omitted topics) and the
  technical checks of the agent's output (ids exist, lengths). Meaning is the agent's.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager, nullcontext
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from odyssey_core.atomic_facts import AtomicFactError, fact_capture_dates, parse_atomic_facts
from odyssey_core.local_conversations import LocalConversationStore
from odyssey_core.notes import parse_note

from . import agent_activation

AGENT_ID = "mnemosyne"
THREAD_ID = "mnemosyne"
KINDS = ("question", "check_in", "reminder_note")
MAX_TEXT = 600
MAX_EVIDENCE = 40
MAX_FACT_TEXT = 300
FIRST_LOOK_FACTS = 15  # the first activation sees the most recently captured facts
UPCOMING_DAYS = 14
IGNORED_COOLDOWN = timedelta(days=30)
OPEN_EXPIRY = timedelta(days=7)
QUIET_RECALL = timedelta(days=3)  # with nothing new, look at long-standing gaps at most this often
MAX_FOLLOW_UP_DAYS = 180
FREQUENT_NOTE_FACTS = 2  # a note named in this many facts may be worth knowing better
EXPECTED_COST_USD = 0.0015
DEFAULT_SETTINGS: dict[str, Any] = {
    "enabled": False,
    "step": "every_2_days",
    "times": None,
    "timezone": "Europe/Madrid",
    "quiet_hours": {"start": "22:00", "end": "08:00"},
    "paused_until": None,
    "max_messages_per_week": 2,
    "monthly_budget_usd": 0.05,
    "push": False,
    "start": None,
}


class MnemosyneError(ValueError):
    """The request cannot be applied; nothing was changed."""


class ProviderRejected(RuntimeError):
    """The model provider refused the turn (quota, rate, availability); recorded, not retried."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


# State ---------------------------------------------------------------------------------------


def _state_path(root: Path, workspace: str) -> Path:
    digest = hashlib.sha256(workspace.encode()).hexdigest()[:16]
    return root / "mnemosyne" / f"{digest}.json"


def load_state(root: Path, workspace: str) -> dict[str, Any]:
    path = _state_path(root, workspace)
    if not path.is_file():
        return {
            "settings": dict(DEFAULT_SETTINGS),
            "seen": [],
            "baseline_done": False,
            "messages": [],
            "follow_ups": [],
            "omitted": [],
            "instructions": [],
            "runs": [],
            "last_call_at": None,
        }
    return json.loads(path.read_text(encoding="utf-8"))


def save_state(root: Path, workspace: str, state: Mapping[str, Any]) -> None:
    path = _state_path(root, workspace)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    LocalConversationStore._write(path, dict(state))


def update_settings(state: dict[str, Any], changes: Mapping[str, Any], today: date) -> None:
    """Apply the person's settings; the activation schedule must stay executable."""
    allowed = set(DEFAULT_SETTINGS)
    if not changes or set(changes) - allowed:
        raise MnemosyneError("settings changes are invalid")
    settings = {**state["settings"], **changes}
    if type(settings["enabled"]) is not bool or type(settings["push"]) is not bool:
        raise MnemosyneError("enabled and push must be true or false")
    cap = settings["max_messages_per_week"]
    if type(cap) is not int or not 0 <= cap <= 14:
        raise MnemosyneError("max_messages_per_week is out of range")
    settings["start"] = settings.get("start") or today.isoformat()
    try:
        activation(settings)
    except agent_activation.ActivationError as error:
        raise MnemosyneError(str(error)) from error
    state["settings"] = settings


def activation(settings: Mapping[str, Any]) -> dict[str, Any]:
    """The activation preferences the shared planner understands."""
    schedule = agent_activation.schedule_for_step(
        settings["step"], settings.get("start") or date.today().isoformat(), settings.get("times")
    )
    return agent_activation.normalize_activation(
        {
            "enabled": settings["enabled"],
            "timezone": settings["timezone"],
            "schedule": schedule,
            "quiet_hours": settings["quiet_hours"],
            "paused_until": settings.get("paused_until"),
            "max_runs_per_week": min(42, 7 * len(schedule["times"])),
            "max_runs_per_day": len(schedule["times"]),
            "monthly_budget_usd": settings.get("monthly_budget_usd"),
        }
    )


# Evidence ------------------------------------------------------------------------------------


def _fact_key(note_id: str, locator: str) -> str:
    return hashlib.sha256(f"{note_id}\0{locator}".encode()).hexdigest()[:20]


def _date_value(value: Any) -> date | None:
    if not isinstance(value, str) or len(value) < 10:
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def read_notes(repository: Any, schema: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Active notes with their facts. A managed note counts only when it holds facts: a Calendar
    day's dated facts are knowledge, an operational note without facts (a reminder) is not
    (pilot 27/12/2026: «se opera el lunes» went to the Calendar and Mnemósine never saw it)."""
    managed = {t["id"] for t in schema.get("types", ()) if t.get("managed_by")}
    notes = []
    for path in repository.list_markdown_paths():
        try:
            note = parse_note(repository.read_text(path))
        except Exception:  # noqa: BLE001 - an unreadable note is skipped, not guessed
            continue
        meta = note.metadata
        if meta.get("deleted") is True or not meta.get("id"):
            continue
        try:
            facts = parse_atomic_facts(note.content)
        except AtomicFactError:
            facts = ()
        if meta.get("type") in managed and not facts:
            continue
        notes.append(
            {
                "id": meta["id"],
                "name": meta.get("name"),
                "type": meta.get("type"),
                "metadata": meta,
                "facts": facts,
                "captured": fact_capture_dates(note.content, facts),
            }
        )
    return notes


def _topic_ids(state: Mapping[str, Any], now: datetime) -> tuple[set[str], set[str]]:
    """Note ids never to raise (omitted) and ids with an open or recently answered message."""
    omitted = {i for item in state["omitted"] for i in item.get("note_ids", ())}
    busy: set[str] = set()
    for message in state["messages"]:
        sent = datetime.fromisoformat(message["sent_at"])
        if message["status"] == "open" or now - sent < IGNORED_COOLDOWN:
            busy |= set(message["topic"].get("note_ids", ()))
    return omitted, busy


def open_question(state: Mapping[str, Any]) -> bool:
    """Whether a question or check-in of Mnemósine's is still waiting for an answer."""
    return any(m["status"] == "open" and m["kind"] != "reminder_note" for m in state["messages"])


def due_follow_ups(state: Mapping[str, Any], today: date) -> list[Mapping[str, Any]]:
    return [
        f
        for f in state["follow_ups"]
        if f["status"] == "open" and date.fromisoformat(f["after"]) <= today
    ]


def gather_evidence(
    notes: Sequence[Mapping[str, Any]],
    schema: Mapping[str, Any],
    state: Mapping[str, Any],
    now: datetime,
) -> dict[str, Any]:
    """Pointers worth Mnemósine's attention, and whether any of them is new since last time.

    The first activation (no baseline yet) is a first look: the most recently captured facts,
    so she starts from the person's present rather than from nothing (Edgar 27/12/2026); older
    ones she can read with her tools. Only what is handed to her is marked as examined: news
    beyond ``MAX_EVIDENCE`` waits for the next activation instead of being marked seen.
    """
    omitted, busy = _topic_ids(state, now)
    seen = set(state["seen"])
    first_look = not state.get("baseline_done")
    recent: list[dict[str, Any]] = []
    names = {n["id"]: n["name"] for n in notes}
    types = {t["id"]: t for t in schema.get("types", ())}
    new_facts, grey, mentions = [], [], {}
    for note in notes:
        # Frequency: facts written in the note and facts elsewhere that link to it.
        mentions[note["id"]] = mentions.get(note["id"], 0) + len(note["facts"])
        captured = note.get("captured") or (None,) * len(note["facts"])
        for fact, day in zip(note["facts"], captured, strict=False):
            for ref in fact.references:
                if ref.target_id:
                    mentions[ref.target_id] = mentions.get(ref.target_id, 0) + 1
            if note["id"] in omitted:
                continue
            key = _fact_key(note["id"], fact.locator)
            item = {
                "note_id": note["id"],
                "note_name": note["name"],
                "note_type": note["type"],
                "text": fact.text[:MAX_FACT_TEXT],
                "captured": day,
            }
            if first_look:
                recent.append({"kind": "recent_fact", **item, "_key": key})
            elif key not in seen:
                new_facts.append({"kind": "new_fact", **item, "_key": key})
            for ref in fact.pending_references:
                if ref.mention and note["id"] not in busy:
                    grey.append({"kind": "grey_reference", **item, "mention": ref.mention})
    today = now.date()
    upcoming, gaps = [], []
    for note in notes:
        if note["id"] in omitted:
            continue
        definition = types.get(note["type"]) or {}
        for prop in definition.get("properties", ()):
            value = note["metadata"].get(prop["id"])
            if prop.get("value_type") == "date" and (when := _date_value(value)):
                upcoming.extend(_upcoming(note, prop["id"], when, today))
            elif (
                value in (None, "", [])
                and mentions.get(note["id"], 0) >= FREQUENT_NOTE_FACTS
                and note["id"] not in busy
                and not prop.get("managed_by")
            ):
                gaps.append(
                    {
                        "kind": "schema_gap",
                        "note_id": note["id"],
                        "note_name": note["name"],
                        "note_type": note["type"],
                        "field": prop["id"],
                        "field_name": prop.get("name") or prop["id"],
                    }
                )
    mentioned_dates = {
        (m["topic"].get("date_key")) for m in state["messages"] if m["topic"].get("date_key")
    }
    upcoming = [
        u for u in upcoming if u["date_key"] not in mentioned_dates and u["date_key"] not in seen
    ]
    # A follow-up waits while a question of Mnemósine's is open (it could not be raised then);
    # when it comes back, ``deferred`` tells the agent to weigh whether it still matters (O1,
    # Edgar 27/12/2026).
    follow_ups = [
        {
            "kind": "follow_up",
            "label": f["label"],
            "note_ids": f["note_ids"],
            "after": f["after"],
            "deferred": bool(f.get("deferred_at")),
        }
        for f in due_follow_ups(state, today)
        if not open_question(state) and not set(f["note_ids"]) & omitted
    ]

    def latest_first(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return sorted(rows, key=lambda row: row.get("captured") or "", reverse=True)

    recent = latest_first(recent)[:FIRST_LOOK_FACTS]
    news = recent + latest_first(new_facts) + follow_ups + upcoming
    items = (news + grey + gaps)[:MAX_EVIDENCE]
    examined = [i.get("_key") or i.get("date_key") for i in items]
    if first_look:  # the rest of the history is known through her tools, not as news
        examined += [_fact_key(n["id"], f.locator) for n in notes for f in n["facts"]]
    return {
        "items": [{k: v for k, v in i.items() if k != "_key"} for i in items],
        "has_news": bool(news),
        "first_look": first_look,
        "names": names,
        "examined": [key for key in examined if key],
    }


def _upcoming(note: Mapping[str, Any], field: str, when: date, today: date) -> list[dict]:
    """A date property within the next days: the date itself or, for a past one, its yearly return."""
    candidates = [when]
    if when < today:
        for year in (today.year, today.year + 1):
            try:
                candidates.append(when.replace(year=year))
            except ValueError:  # 29 February
                candidates.append(date(year, 3, 1))
    for day in candidates:
        if today <= day <= today + timedelta(days=UPCOMING_DAYS):
            return [
                {
                    "kind": "upcoming_date",
                    "note_id": note["id"],
                    "note_name": note["name"],
                    "note_type": note["type"],
                    "field": field,
                    "date": day.isoformat(),
                    "original": when.isoformat(),
                    "date_key": f"{note['id']}:{field}:{day}",
                }
            ]
    return []


# Turn ----------------------------------------------------------------------------------------


def response_schema() -> dict[str, Any]:
    nullable_str = {"type": ["string", "null"]}
    topic = {
        "type": ["object", "null"],
        "additionalProperties": False,
        "properties": {
            "label": {"type": "string"},
            "note_ids": {"type": "array", "items": {"type": "string"}},
            "date_key": nullable_str,
        },
        "required": ["label", "note_ids", "date_key"],
    }
    follow_up = {
        "type": ["object", "null"],
        "additionalProperties": False,
        "properties": {
            "label": {"type": "string"},
            "note_ids": {"type": "array", "items": {"type": "string"}},
            "after": {"type": "string"},
        },
        "required": ["label", "note_ids", "after"],
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "explanation": {"type": "string"},
            "decision": {"type": "string", "enum": ["message", "silent"]},
            "kind": {"type": ["string", "null"], "enum": [*KINDS, None]},
            "text": nullable_str,
            "topic": topic,
            "follow_up": follow_up,
        },
        "required": ["explanation", "decision", "kind", "text", "topic", "follow_up"],
    }


def schedule_summary(state: Mapping[str, Any], now: datetime) -> dict[str, Any]:
    """What the sheet shows: whether she is active, paused or disabled, the next check the
    scheduler would make (a check, never a promised message) and the last one she made."""
    settings = state["settings"]
    paused_until = settings.get("paused_until")
    paused = bool(paused_until) and agent_activation.parse_instant(paused_until) > now
    status = "disabled" if not settings["enabled"] else "paused" if paused else "active"
    next_check = None
    if settings["enabled"]:
        rows = agent_activation.plan(
            AGENT_ID,
            activation(settings),
            state["runs"],
            now,
            horizon=timedelta(days=40),
            expected_cost_usd=EXPECTED_COST_USD,
        )
        upcoming = [row for row in rows if row.status in {"due", "scheduled"}]
        next_check = upcoming[0].at if upcoming else None
    finished = [run for run in state["runs"] if run.get("outcome") != "running"]
    last = finished[-1] if finished else None
    schedule = activation(settings)["schedule"]
    return {
        "status": status,
        "times": list(schedule.get("times") or ()),
        "timezone": settings.get("timezone") or activation(settings).get("timezone"),
        "next_check": next_check,
        "last_check": {"at": last["at"], "outcome": last.get("outcome")} if last else None,
    }


def chat_schema() -> dict[str, Any]:
    """Her reply when the person addresses her directly (27/12/2026)."""
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {"explanation": {"type": "string"}, "message": {"type": "string"}},
        "required": ["explanation", "message"],
    }


def chat_context(
    message: str,
    conversation: Sequence[Mapping[str, Any]],
    state: Mapping[str, Any],
    now: datetime,
    language: str,
    person: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """The direct conversation's input: her memory, without evidence or limits to decide on."""
    memory = turn_context({"items": []}, state, now, language, person)["memory"]
    return {
        "now": now.isoformat(),
        "language": language,
        "person": dict(person) if person else None,
        "message": message,
        "conversation": [dict(turn) for turn in conversation][-12:],
        "memory": memory,
    }


def turn_context(
    evidence: Mapping[str, Any],
    state: Mapping[str, Any],
    now: datetime,
    language: str,
    person: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    recent = sorted(state["messages"], key=lambda m: m["sent_at"])[-12:]
    return {
        "now": now.isoformat(),
        "language": language,
        "person": dict(person) if person else None,
        "evidence": list(evidence["items"]),
        "first_look": bool(evidence.get("first_look")),
        "memory": {
            "recent_messages": [
                {
                    "kind": m["kind"],
                    "topic": m["topic"]["label"],
                    "sent_at": m["sent_at"],
                    "status": m["status"],
                }
                for m in recent
            ],
            "follow_ups": [
                {"label": f["label"], "after": f["after"], "status": f["status"]}
                for f in state["follow_ups"][-12:]
            ],
            "omitted_topics": [o["label"] for o in state["omitted"]],
            "instructions": list(state["instructions"]),
        },
        "limits": {"open_question": open_question(state), "max_text_chars": MAX_TEXT},
    }


def check_turn(
    output: Mapping[str, Any], known_ids: set[str], state: Mapping[str, Any], today: date
) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None]:
    """Technical checks only. Returns (outcome, message, follow_up)."""
    follow = output.get("follow_up")
    accepted_follow = None
    if isinstance(follow, Mapping) and follow.get("label") and follow.get("note_ids"):
        try:
            after = date.fromisoformat(str(follow["after"])[:10])
        except ValueError:
            after = None
        if (
            after is not None
            and today < after <= today + timedelta(days=MAX_FOLLOW_UP_DAYS)
            and set(follow["note_ids"]) <= known_ids
        ):
            accepted_follow = {
                "label": str(follow["label"])[:200],
                "note_ids": list(follow["note_ids"])[:8],
                "after": after.isoformat(),
            }
    if output.get("decision") != "message":
        return "silent", None, accepted_follow
    text, kind, topic = output.get("text"), output.get("kind"), output.get("topic")
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_TEXT or kind not in KINDS:
        return "rejected:shape", None, accepted_follow
    if not isinstance(topic, Mapping) or not set(topic.get("note_ids") or ()) <= known_ids:
        return "rejected:unknown_note", None, accepted_follow
    omitted = {i for item in state["omitted"] for i in item.get("note_ids", ())}
    if set(topic.get("note_ids") or ()) & omitted:
        return "rejected:omitted_topic", None, accepted_follow
    if kind != "reminder_note" and open_question(state):
        return "rejected:open_question", None, accepted_follow
    return (
        "message",
        {
            "kind": kind,
            "text": text.strip(),
            "topic": {
                "label": str(topic.get("label") or "")[:200],
                "note_ids": list(topic.get("note_ids") or ())[:8],
                "date_key": topic.get("date_key"),
            },
        },
        accepted_follow,
    )


# Activation ----------------------------------------------------------------------------------


def _week(moment: datetime) -> tuple[int, int]:
    return moment.isocalendar()[:2]


def _expire(state: dict[str, Any], now: datetime) -> None:
    for message in state["messages"]:
        if (
            message["status"] == "open"
            and now - datetime.fromisoformat(message["sent_at"]) > OPEN_EXPIRY
        ):
            message["status"] = "expired"


def activate(
    *,
    root: Path,
    workspace: str,
    notes: Sequence[Mapping[str, Any]],
    schema: Mapping[str, Any],
    now: datetime,
    language: str,
    respond: Callable[[Mapping[str, Any]], tuple[Mapping[str, Any], float]],
    notify: Callable[[str, str], None] | None = None,
    force: bool = False,
    self_note_id: str | None = None,
    lock: AbstractContextManager[Any] | None = None,
) -> dict[str, Any]:
    """One activation if one is due (or ``force`` in a pilot). Returns its record.

    ``respond(context) -> (output, cost_usd)`` is the model turn; it is called only when the
    evidence holds something new, or long-standing items and no call for a while. ``lock``
    guards the account's state and threads: the occurrence is claimed under it (recorded as
    ``running``, so it is never run twice, and never retried if the process stops), the model
    is called without it, and the outcome is applied under it again.
    ``notify(message_id, text)`` announces a delivered message (fixed text, no content).
    """
    guard = lock if lock is not None else nullcontext()
    with guard:
        state = load_state(root, workspace)
        settings = state["settings"]
        if not settings["enabled"] and not force:
            return {"outcome": "disabled"}
        key = f"forced:{now.isoformat()}"
        if not force:
            rows = agent_activation.plan(
                AGENT_ID,
                activation(settings),
                state["runs"],
                now,
                horizon=timedelta(0),
                expected_cost_usd=EXPECTED_COST_USD,
            )
            due = [row for row in rows if row.status == "due"]
            if not due:
                return {
                    "outcome": "not_due",
                    "skipped": [r.reason for r in rows if r.status == "skipped"],
                }
            key = due[-1].key
        if any(run["key"] == key for run in state["runs"]):
            return {"outcome": "already_claimed", "key": key}
        _expire(state, now)
        record: dict[str, Any] = {"key": key, "at": now.isoformat(), "cost_usd": 0.0}
        evidence = gather_evidence(notes, schema, state, now)
        if open_question(state):
            for waiting in due_follow_ups(state, now.date()):
                waiting.setdefault("deferred_at", now.isoformat())
        sent_this_week = [
            m
            for m in state["messages"]
            if _week(datetime.fromisoformat(m["sent_at"])) == _week(now)
        ]
        last_call = state.get("last_call_at")
        stale = last_call is None or now - datetime.fromisoformat(last_call) >= QUIET_RECALL
        context = None
        if len(sent_this_week) >= settings["max_messages_per_week"]:
            record["outcome"] = "silent:message_limit"
        elif not evidence["items"] or (not evidence["has_news"] and not stale):
            record["outcome"] = "silent:nothing_new"
        else:
            person = next(
                ({"note_id": n["id"], "name": n["name"]} for n in notes if n["id"] == self_note_id),
                None,
            )
            context = turn_context(evidence, state, now, language, person)
            record["outcome"] = "running"
        if context is None:
            return _finish(root, workspace, state, record, evidence)
        state["runs"].append(dict(record))
        save_state(root, workspace, state)
    try:
        output, cost = respond(context)
    except Exception as error:  # noqa: BLE001 - recorded; a quota rejection stops this run
        with guard:
            state = load_state(root, workspace)
            record.update(
                outcome="error", error=getattr(error, "reason", None) or type(error).__name__
            )
            _replace_run(state, record)
            save_state(root, workspace, state)
        return record
    with guard:
        state = load_state(root, workspace)
        record["cost_usd"] = round(float(cost or 0.0), 6)
        record["explanation"] = str(output.get("explanation") or "")[:600]
        state["last_call_at"] = now.isoformat()
        outcome, message, follow = check_turn(output, set(evidence["names"]), state, now.date())
        record["outcome"] = outcome
        if follow is not None:
            state["follow_ups"].append({**follow, "status": "open", "created_at": now.isoformat()})
            record["follow_up"] = follow["label"]
        for item in evidence["items"]:
            if item["kind"] == "follow_up" and (message is not None or outcome == "silent"):
                for stored in state["follow_ups"]:
                    if stored["label"] == item["label"] and stored["status"] == "open":
                        # Weighed once: the agent sets a new follow-up if it wants to return.
                        # A turn Core rejected did not weigh it; it stays for the next one.
                        stored["status"] = "raised" if message else "considered"
        if message is not None:
            # Unique per account too: two accounts on the same schedule share activation keys
            # (pilot 27/12), and a device subscribed in both must not merge their notices.
            message_id = (
                "m-" + hashlib.sha256(f"{root}|{workspace}|{key}".encode()).hexdigest()[:16]
            )
            _deliver(root, message_id, message["text"], now)
            state["messages"].append(
                {
                    **message,
                    "message_id": message_id,
                    "sent_at": now.isoformat(),
                    "status": "open" if message["kind"] != "reminder_note" else "sent",
                }
            )
            record["message_id"] = message_id
        result = _finish(root, workspace, state, record, evidence)
    if record.get("message_id") and notify is not None and state["settings"].get("push"):
        try:
            notify(record["message_id"], PUSH_TEXT)
        except Exception:  # noqa: BLE001 - the message is in its thread; the notice is best effort
            pass
    return result


PUSH_TEXT = "Mnemósine te ha escrito"  # fixed: no content on a lock screen (design M4)


def _replace_run(state: dict[str, Any], record: Mapping[str, Any]) -> None:
    runs = [run for run in state["runs"] if run["key"] != record["key"]]
    state["runs"] = [*runs, dict(record)][-500:]


def _finish(
    root: Path,
    workspace: str,
    state: dict[str, Any],
    record: dict[str, Any],
    evidence: Mapping[str, Any],
) -> dict[str, Any]:
    if record["outcome"] != "silent:message_limit":  # unseen news waits for the next week
        state["seen"] = sorted(set(state["seen"]) | set(evidence["examined"]))
        # Opting in does not flood the person with what they already wrote: the first look
        # saw the recent facts and marked the rest as examined (``gather_evidence``).
        state["baseline_done"] = True
    _replace_run(state, record)
    save_state(root, workspace, state)
    return record


def _deliver(root: Path, message_id: str, text: str, now: datetime) -> None:
    LocalConversationStore.create_conversation(root, now=now.isoformat(), conversation_id=THREAD_ID)
    LocalConversationStore(root, THREAD_ID).append_turn(
        request_id=message_id,
        role="assistant",
        text=text,
        created_at=now.isoformat(),
        status="completed",
        speaker_id=AGENT_ID,
    )


# The person's reply ---------------------------------------------------------------------------


def find_message(state: Mapping[str, Any], message_id: str) -> dict[str, Any]:
    for message in state["messages"]:
        if message["message_id"] == message_id:
            return message
    raise MnemosyneError("message not found")


def dismiss(state: dict[str, Any], message_id: str, how: str, now: datetime, days: int = 0) -> None:
    """«Ahora no» (ignored), «No preguntar sobre esto» (omit) or pause Mnemósine."""
    message = find_message(state, message_id)
    if how == "ignore":
        message["status"] = "ignored"
    elif how == "omit":
        message["status"] = "rejected"
        state["omitted"].append(
            {
                "label": message["topic"]["label"],
                "note_ids": list(message["topic"]["note_ids"]),
                "at": now.isoformat(),
            }
        )
    elif how == "pause" and days in (1, 7, 14):
        message["status"] = "ignored"
        state["settings"]["paused_until"] = (now + timedelta(days=days)).isoformat()
    else:
        raise MnemosyneError("dismissal is invalid")


def reopen_first_look(state: dict[str, Any], now: datetime) -> bool:
    """Give an account the first look once more, at its next natural activation.

    For an account whose first activation ran before the first look existed (Edgar's, 27/12/2026,
    authorized 28/12): only ``baseline_done`` changes; messages, follow-ups, what was seen and
    the settings stay. Done once per account (``first_look_reopened_at``), so repeating it never
    replays the first look. Returns whether it changed the state.
    """
    if state.get("first_look_reopened_at") or not state.get("baseline_done"):
        return False
    state["baseline_done"] = False
    state["first_look_reopened_at"] = now.isoformat()
    return True


def mark_read(state: dict[str, Any], now: datetime) -> int:
    """The person has seen her messages (opened her thread or her sheet). Returns how many."""
    unread = [m for m in state["messages"] if not m.get("read_at")]
    for message in unread:
        message["read_at"] = now.isoformat()
    return len(unread)


def mark_answered_in_thread(state: dict[str, Any], request_id: str, now: datetime) -> int:
    """The person wrote in her thread: the messages waiting there are answered by it."""
    waiting = [m for m in state["messages"] if m["status"] in {"open", "sent"}]
    for message in waiting:
        message.update(status="answered", answered_request_id=request_id)
        message.setdefault("read_at", now.isoformat())
    return len(waiting)


def thread_view(state: Mapping[str, Any]) -> dict[str, Any]:
    """Her thread in the conversation list: unread messages and whether one awaits the person."""
    messages = state["messages"]
    return {
        "agent_id": AGENT_ID,
        "unread": sum(1 for m in messages if not m.get("read_at")),
        "awaiting": any(m["status"] == "open" for m in messages),
    }


def answer_conversation(root: Path, message: Mapping[str, Any], now: datetime) -> str:
    """An ordinary conversation whose earlier turn is Mnemósine's message, for Hermes."""
    conversation_id = "thread-mnemosyne-" + message["message_id"][2:]
    LocalConversationStore.create_conversation(
        root, now=now.isoformat(), conversation_id=conversation_id
    )
    store = LocalConversationStore(root, conversation_id)
    page = store.load_main_page()
    if not page.get("turns"):
        store.append_turn(
            request_id="mnemosyne-" + message["message_id"],
            role="assistant",
            text=message["text"],
            created_at=now.isoformat(),
            status="completed",
            speaker_id=AGENT_ID,
        )
    return conversation_id
