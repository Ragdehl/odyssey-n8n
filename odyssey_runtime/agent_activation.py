"""Periodic activation of a personal agent: the pure planning rule (design prototype, phase 5).

The planning rule runs no model, writes no file and schedules nothing. Given an agent's
activation preferences, the runs already recorded and the current instant, Core decides which
scheduled occurrences are due now and why every other one is not; the caller claims a due
occurrence by its key exactly once and runs one bounded agent turn. The end of this module holds
the periodic executor that Mnemósine and personal agents share (registry, pass, thread).

The schedule reuses the reminders' recurrence engine (``temporal_engine``: RFC 5545 subset,
local wall time kept across daylight-saving changes). Activation is opt-in: absent or disabled
preferences plan nothing. Preferences never grant permissions; the grant's limits bound them.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from threading import Event, Thread
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from odyssey_core.temporal_engine import (
    RecurrenceError,
    localize,
    occurrence_dates,
    parse_instant,
    parse_recurrence,
)

# Platform bounds (the person's values must sit inside them; the grant can lower them).
MAX_RUNS_PER_WEEK = (0, 42, 2)  # (low, high, default)
MAX_RUNS_PER_DAY = (1, 6, 1)  # (low, high, default): several a day only when the person chose it
# The discrete activation slider (Edgar, 26/12/2026). An activation looks; it need not write.
FREQUENCY_STEPS: dict[str, dict[str, Any]] = {
    "several_daily": {"recurrence": {"frequency": "daily"}, "times": ["09:00", "14:00", "20:00"]},
    "twice_daily": {"recurrence": {"frequency": "daily"}, "times": ["09:00", "20:00"]},
    "daily": {"recurrence": {"frequency": "daily"}, "times": ["19:00"]},
    "every_2_days": {"recurrence": {"frequency": "daily", "interval": 2}, "times": ["19:00"]},
    "every_3_days": {"recurrence": {"frequency": "daily", "interval": 3}, "times": ["19:00"]},
    "every_4_days": {"recurrence": {"frequency": "daily", "interval": 4}, "times": ["19:00"]},
    "every_5_days": {"recurrence": {"frequency": "daily", "interval": 5}, "times": ["19:00"]},
    "weekly": {"recurrence": {"frequency": "weekly"}, "times": ["19:00"]},
    "fortnightly": {"recurrence": {"frequency": "weekly", "interval": 2}, "times": ["19:00"]},
    "monthly": {"recurrence": {"frequency": "monthly"}, "times": ["19:00"]},
}


def schedule_for_step(step: str, start: str, times: Sequence[str] | None = None) -> dict[str, Any]:
    """The schedule one slider step stands for; the person may choose other times."""
    if step not in FREQUENCY_STEPS:
        raise ActivationError("unknown frequency step")
    preset = FREQUENCY_STEPS[step]
    chosen = list(times or preset["times"])
    if len(chosen) != len(preset["times"]):
        raise ActivationError("this step takes a fixed number of times")
    return {"recurrence": dict(preset["recurrence"]), "times": chosen, "start": start}


def _times(schedule: Mapping[str, Any]) -> list[time]:
    raw = schedule.get("times")
    if raw is None:
        raw = [schedule.get("time")]
    if isinstance(raw, str) or not isinstance(raw, Sequence) or not raw or len(raw) > 6:
        raise ActivationError("schedule times must be 1-6 HH:MM values")
    return sorted({_wall(item, "schedule time") for item in raw})


GRACE = timedelta(hours=2)  # a missed occurrence is caught up only this late, never in a burst
DEFAULT_QUIET_HOURS = ("22:00", "08:00")


class ActivationError(ValueError):
    """The stored preferences are technically unusable (not a semantic judgement)."""


@dataclass(frozen=True, slots=True)
class PlannedActivation:
    key: str
    at: str
    status: str  # due | scheduled | done | skipped
    reason: str | None = None


def _wall(value: Any, name: str) -> time:
    if not isinstance(value, str):
        raise ActivationError(f"{name} must be HH:MM")
    try:
        parsed = time.fromisoformat(value)
    except ValueError as error:
        raise ActivationError(f"{name} must be HH:MM") from error
    return parsed.replace(second=0, microsecond=0)


def _zone(value: Any) -> ZoneInfo:
    if not isinstance(value, str) or not value:
        raise ActivationError("activation timezone is required")
    try:
        return ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError) as error:
        raise ActivationError("activation timezone is unknown") from error


def normalize_activation(raw: Mapping[str, Any] | None, *, grant_max_per_week: int | None = None):
    """Return the stored shape, rejecting only what Core could not execute.

    ``grant_max_per_week`` is the limit the person consented to for the activation capability;
    a preference above it is lowered to it, never the other way round.
    """
    if raw is None:
        return {"enabled": False}
    if not isinstance(raw, Mapping):
        raise ActivationError("activation must be an object")
    enabled = raw.get("enabled", False)
    if type(enabled) is not bool:
        raise ActivationError("activation enabled must be true or false")
    _zone(raw.get("timezone"))
    schedule = raw.get("schedule")
    if not isinstance(schedule, Mapping):
        raise ActivationError("activation schedule is required")
    try:
        parse_recurrence(schedule.get("recurrence") or {})
    except RecurrenceError as error:
        raise ActivationError(str(error)) from error
    wall_times = _times(schedule)
    try:
        date.fromisoformat(str(schedule.get("start")))
    except ValueError as error:
        raise ActivationError("schedule start must be an ISO date") from error
    quiet = raw.get("quiet_hours") or {
        "start": DEFAULT_QUIET_HOURS[0],
        "end": DEFAULT_QUIET_HOURS[1],
    }
    _wall(quiet.get("start"), "quiet start")
    _wall(quiet.get("end"), "quiet end")
    paused_until = raw.get("paused_until")
    if paused_until is not None and parse_instant(paused_until) is None:
        raise ActivationError("paused_until must be an offset-aware instant")
    low, high, default = MAX_RUNS_PER_WEEK
    per_week = raw.get("max_runs_per_week", default)
    if type(per_week) is not int or not low <= per_week <= high:
        raise ActivationError("max_runs_per_week is out of range")
    if grant_max_per_week is not None:
        per_week = min(per_week, grant_max_per_week)
    day_low, day_high, day_default = MAX_RUNS_PER_DAY
    per_day = raw.get("max_runs_per_day", max(day_default, len(wall_times)))
    if type(per_day) is not int or not day_low <= per_day <= day_high:
        raise ActivationError("max_runs_per_day is out of range")
    budget = raw.get("monthly_budget_usd")
    if budget is not None and (not isinstance(budget, (int, float)) or budget < 0):
        raise ActivationError("monthly_budget_usd must be a non-negative number")
    return {
        "enabled": enabled,
        "timezone": raw["timezone"],
        "schedule": {
            "recurrence": dict(schedule.get("recurrence") or {}),
            "times": [item.strftime("%H:%M") for item in wall_times],
            "start": str(schedule["start"]),
        },
        "quiet_hours": {"start": quiet["start"], "end": quiet["end"]},
        "paused_until": paused_until,
        "max_runs_per_week": per_week,
        "max_runs_per_day": per_day,
        "monthly_budget_usd": budget,
    }


def _in_quiet_hours(moment: datetime, quiet: Mapping[str, str]) -> bool:
    start, end, wall = _wall(quiet["start"], "q"), _wall(quiet["end"], "q"), moment.time()
    if start == end:
        return False
    return start <= wall or wall < end if start > end else start <= wall < end


def activation_key(agent_id: str, at: datetime) -> str:
    """The claim key of one occurrence: an executor runs each key at most once."""
    return f"activation:{agent_id}:{at.isoformat()}"


def plan(
    agent_id: str,
    activation: Mapping[str, Any],
    runs: Sequence[Mapping[str, Any]],
    now: datetime,
    *,
    horizon: timedelta = timedelta(days=7),
    expected_cost_usd: float = 0.0,
) -> list[PlannedActivation]:
    """Return every occurrence from ``now - GRACE`` to ``now + horizon`` with its status.

    ``runs`` are the recorded activations of this agent: ``{"key", "at", "cost_usd"}``.
    A ``due`` row is the only one an executor may claim, and at most one is due at a time.
    """
    if not activation.get("enabled"):
        return []
    zone = _zone(activation["timezone"])
    schedule = activation["schedule"]
    rule = parse_recurrence(schedule["recurrence"])
    walls = _times(schedule)
    per_day = activation.get("max_runs_per_day", MAX_RUNS_PER_DAY[2])
    local_now = now.astimezone(zone)
    window_start = local_now - GRACE
    done = {row["key"] for row in runs}
    run_times = sorted(parse_instant(row["at"]).astimezone(zone) for row in runs)
    month_cost: dict[str, float] = {}
    for row in runs:
        month = parse_instant(row["at"]).astimezone(zone).strftime("%Y-%m")
        month_cost[month] = month_cost.get(month, 0.0) + float(row.get("cost_usd") or 0)
    paused = (
        parse_instant(activation.get("paused_until")) if activation.get("paused_until") else None
    )
    budget = activation.get("monthly_budget_usd")
    per_week = activation["max_runs_per_week"]
    rows: list[PlannedActivation] = []
    planned_times: list[datetime] = []
    for day in occurrence_dates(
        rule,
        date.fromisoformat(schedule["start"]),
        window_start.date(),
        (local_now + horizon).date(),
    ):
        for wall in walls:
            at = localize(day, wall, zone)
            if at < window_start or at > local_now + horizon:
                continue
            key = activation_key(agent_id, at)
            if key in done:
                rows.append(PlannedActivation(key, at.isoformat(), "done"))
                continue
            week = at.isocalendar()[:2]
            counted = [t for t in run_times + planned_times if t.isocalendar()[:2] == week]
            same_day = [t for t in run_times + planned_times if t.date() == at.date()]
            reason = None
            if paused is not None and at < paused:
                reason = "paused"
            elif _in_quiet_hours(at, activation["quiet_hours"]):
                reason = "quiet_hours"
            elif len(same_day) >= per_day:
                reason = "limit_day"
            elif len(counted) >= per_week:
                reason = "limit_week"
            elif (
                budget is not None
                and month_cost.get(at.strftime("%Y-%m"), 0.0) + expected_cost_usd > budget
            ):
                reason = "budget"
            if reason is not None:
                rows.append(PlannedActivation(key, at.isoformat(), "skipped", reason))
                continue
            if at <= local_now:
                if _in_quiet_hours(local_now, activation["quiet_hours"]):
                    rows.append(PlannedActivation(key, at.isoformat(), "skipped", "missed_quiet"))
                    continue
                rows.append(PlannedActivation(key, at.isoformat(), "due"))
            else:
                rows.append(PlannedActivation(key, at.isoformat(), "scheduled"))
            planned_times.append(at)
            month = at.strftime("%Y-%m")
            month_cost[month] = month_cost.get(month, 0.0) + expected_cost_usd
    # Only the latest past occurrence may be due: an older one becomes superseded.
    due = [index for index, row in enumerate(rows) if row.status == "due"]
    for index in due[:-1]:
        rows[index] = PlannedActivation(rows[index].key, rows[index].at, "skipped", "superseded")
    return rows


# The periodic executor shared by Mnemósine and personal agents (unified 28/12/2026; before,
# each had its own copy of the registry, the pass and the thread). Each keeps its own opt-in
# registry file and its own records; only the mechanism is one.
QUOTA_HALT = "PROVIDER_QUOTA_EXHAUSTED"


def read_accounts(path: Path, only: str | None = None) -> list[str]:
    """The stable actor ids listed in an opt-in registry; unreadable means nobody (fail closed).

    ``only``: in a one-account composition, an id other than its own is never visited even if
    the file lists it.
    """
    if not path.is_file():
        return []
    try:
        accounts = json.loads(path.read_text(encoding="utf-8")).get("accounts")
    except (OSError, ValueError, AttributeError):
        return []
    if not isinstance(accounts, list):
        return []
    return [a for a in accounts if isinstance(a, str) and (only is None or a == only)]


def list_account(path: Path, actor: str, listed: bool, only: str | None = None) -> None:
    """Add the account to the registry or take it out (atomic write, ids only)."""
    from odyssey_core.local_conversations import LocalConversationStore

    accounts = set(read_accounts(path, only))
    accounts = accounts | {actor} if listed else accounts - {actor}
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    LocalConversationStore._write(path, {"v": 1, "accounts": sorted(accounts)})


def run_pass(
    lock: Any,
    halted: Callable[[], str | None],
    halt: Callable[[str], None],
    visits: Iterable[tuple[str, Callable[[], Mapping[str, Any]]]],
) -> list[dict[str, Any]]:
    """One pass, one activation at a time; an overlapping pass is skipped, not queued.

    ``visits`` yields ``(actor, activate)`` lazily. A failure is that visit's outcome and never
    stops the others; a provider quota rejection halts every periodic activation until restart
    (no retry, nobody else tried): the quota is the provider's, not ours to work around.
    """
    if halted() or not lock.acquire(blocking=False):
        return []
    try:
        report = []
        for actor, activate in visits:
            try:
                record = activate()
            except Exception as error:  # noqa: BLE001 - one visit never stops the others
                record = {"outcome": "error", "error": type(error).__name__}
            report.append(
                {
                    "account": hashlib.sha256(actor.encode()).hexdigest()[:12],
                    **{k: record[k] for k in ("outcome", "key", "error") if k in record},
                }
            )
            if record.get("error") == QUOTA_HALT:
                halt(QUOTA_HALT)
                break
        return report
    finally:
        lock.release()


def start_executor(
    stop: Event,
    passes: Sequence[tuple[str, Callable[[], list[dict[str, Any]]]]],
    interval_seconds: float,
    log: Callable[[str], None] | None,
) -> Thread:
    """One thread for every periodic pass, run in order each interval until ``stop`` is set.

    Only what ran is logged (account digests, outcomes, keys, error kinds; never text).
    """

    def run() -> None:
        while not stop.wait(interval_seconds):
            for label, tick in passes:
                try:
                    report = tick()
                except Exception as error:  # noqa: BLE001 - keep the executor alive; type only
                    report = [{"outcome": "error", "error": type(error).__name__}]
                ran = [row for row in report if row["outcome"] not in {"not_due", "disabled"}]
                if ran and log is not None:
                    log(f"{label} tick " + json.dumps(ran, sort_keys=True))

    thread = Thread(target=run, name="periodic-activation-executor", daemon=True)
    thread.start()
    return thread
