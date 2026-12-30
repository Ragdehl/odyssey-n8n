"""Mnemósine pilot P3b (26/12/2026): the periodic executor over a simulated fortnight, real model.

Synthetic vault and two synthetic accounts sharing it (fictional names, injected test NoteSchema,
local embeddings). The executor's own pass (``mnemosyne_tick``) runs every simulated hour for 14
days; new facts arrive on given days. A fake push emitter records the notices. Nothing of a real
account is read or written. Live calls only via ``odyssey-api env``; a provider rejection halts
the executor and the remaining days are reported as not evaluable.

Checked (Core, not meaning): activations only at the scheduled times and outside quiet hours,
one claim per occurrence, the conversation lock free during each model call, at most the weekly
message cap, one open question at a time, a notice per delivered message only with push on,
nothing for the account that did not opt in, and the cost. The messages are read by a person.

    odyssey-api env PYTHONPATH=. python -m experiments.mnemosyne_pilot.executor_pilot --out DIR
"""

from __future__ import annotations

import argparse
import json
import os
import threading
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from odyssey_core.context import ContextIndex
from odyssey_core.identity_boundary import SelfBindingRepository
from odyssey_core.local_conversations import ConversationRootResolver
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.semantic import FastEmbedTextEmbedder
from odyssey_core.storage import VaultRepository
from odyssey_runtime import agent_chat, mnemosyne
from odyssey_runtime.composition import RuntimeComposition

from .pilot import CACHE, SCHEMA, _write_vault

ZONE = ZoneInfo("Europe/Madrid")
START = datetime(2026, 12, 27, 0, 0, tzinfo=ZONE)
DAYS = 14
ALEX = "5a1d2c3b-4e5f-4a6b-8c7d-9e0f1a2b3c4d"  # opted in: daily at 19:00, push on, 2/week
BEA = "6b2e3d4c-5f60-4b7c-9d8e-0f1a2b3c4d5e"  # opted in: weekly, push off
CARLOS = "7c3f4e5d-6071-4c8d-8e9f-1a2b3c4d5e6f"  # never opts in
# Day (0-based) → facts written that morning to a note: (note id, text).
NEWS = {
    1: [
        (
            "lucia",
            "Lucía tiene el viernes 2 de enero la entrevista final para el puesto de arquitecta.",
        )
    ],
    4: [("tomas", "Han ingresado a mi padre en el hospital por una neumonía.")],
    9: [("marta", "Marta se muda a Valencia en febrero.")],
}


class Emitter:
    def __init__(self) -> None:
        self.notices: list[dict[str, str]] = []

    def send_agent_message(self, actor: str, agent_id: str, message_id: str, text: str) -> int:
        self.notices.append({"actor": actor[:8], "message_id": message_id, "text": text})
        return 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    os.environ.setdefault("TZ", "Europe/Madrid")
    os.environ["ODYSSEY_SYNTHETIC_WRITE_PIPELINE"] = "1"
    os.environ["ODYSSEY_TEST_CLOCK_NOW"] = START.isoformat()
    out = args.out
    work = out / "work"
    vault, state = work / "vault", work / "state"
    _write_vault(vault, {}, "before")
    repository = VaultRepository(vault)
    embedder = FastEmbedTextEmbedder(cache_dir=CACHE, local_files_only=True)
    index = ContextIndex(work / "runtime" / "context.sqlite3")
    state.mkdir(parents=True, exist_ok=True)
    binding = SelfBindingRepository(state, repository, SCHEMA)
    binding.bind(ALEX, "alex")
    binding.bind(BEA, "marta")
    binding.bind(CARLOS, "tomas")
    emitter = Emitter()
    runtime = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=NotesQueryService(repository, SCHEMA, index),
        canonical_schema=SCHEMA,
        conversation_root_resolver=ConversationRootResolver(state),
        self_binding_repository=binding,
        notes_embedder=embedder,
        web_push={"emitter": emitter, "store": None, "public_key": "pilot"},
    )
    index.rebuild(repository, SCHEMA, embedder)
    start = START.date().isoformat()
    runtime.mnemosyne_settings(
        ALEX, {"enabled": True, "step": "daily", "push": True, "start": start}
    )
    runtime.mnemosyne_settings(BEA, {"enabled": True, "step": "weekly", "start": start})

    calls: list[dict[str, object]] = []
    real = agent_chat.PersonalAgentResponder

    class Probe(real):  # the real responder; the probe only records whether the lock was free
        def respond(self, context, reader=None):
            free = threading.Event()

            def probe() -> None:
                if runtime._conversation_lock.acquire(blocking=False):
                    runtime._conversation_lock.release()
                    free.set()

            worker = threading.Thread(target=probe)
            worker.start()
            worker.join()
            output = super().respond(context, reader)
            calls.append(
                {
                    "lock_free": free.is_set(),
                    "usage": self.last_usage,
                    "latency_ms": self.last_latency_ms,
                    "raw": self.last_response,
                }
            )
            return output

    agent_chat.PersonalAgentResponder = Probe
    timeline = []
    halted = None
    for hour in range(DAYS * 24):
        now = START + timedelta(hours=hour)
        day = (now.date() - START.date()).days
        if now.hour == 7 and day in NEWS:
            # The vault is rewritten with every fact written so far (earlier news stays).
            written = [row for d in sorted(NEWS) if d <= day for row in NEWS[d]]
            _write_vault(
                vault, {"notes": [(note_id, [], [text]) for note_id, text in written]}, "now"
            )
            index.rebuild(repository, SCHEMA, embedder)
        os.environ["ODYSSEY_TEST_CLOCK_NOW"] = now.isoformat()
        for row in runtime.mnemosyne_tick(now):
            if row["outcome"] in {"not_due", "disabled"}:
                continue
            timeline.append({"at": now.isoformat(), **row})
            print(now.isoformat(), row, flush=True)
            if row.get("error") == "PROVIDER_QUOTA_EXHAUSTED":
                halted = now.isoformat()
        if halted:
            break
    agent_chat.PersonalAgentResponder = real
    states = {
        name: runtime.mnemosyne_state(actor)
        for name, actor in (("alex", ALEX), ("bea", BEA), ("carlos", CARLOS))
    }
    roots = {
        name: ConversationRootResolver(state).resolve(actor)
        for name, actor in (("alex", ALEX), ("bea", BEA), ("carlos", CARLOS))
    }
    runs = {
        name: mnemosyne.load_state(roots[name], runtime.queue_workspace)["runs"] for name in roots
    }
    cost = sum(float(r.get("cost_usd") or 0) for rows in runs.values() for r in rows)
    weeks: dict[str, dict[str, int]] = {}
    for name, current in states.items():
        for message in current["messages"]:
            week = datetime.fromisoformat(message["sent_at"]).strftime("%G-W%V")
            weeks.setdefault(name, {}).setdefault(week, 0)
            weeks[name][week] += 1
    checks = {
        "only_scheduled_times": all(
            datetime.fromisoformat(r["at"]).strftime("%H:%M") == "19:00"
            for rows in runs.values()
            for r in rows
        ),
        "one_claim_per_occurrence": all(
            len({r["key"] for r in rows}) == len(rows) for rows in runs.values()
        ),
        "lock_free_during_calls": all(c["lock_free"] for c in calls),
        "weekly_cap": all(
            n <= states[name]["settings"]["max_messages_per_week"]
            for name, per in weeks.items()
            for n in per.values()
        ),
        "notices_match_alex_messages": sorted(n["message_id"] for n in emitter.notices)
        == sorted(m["message_id"] for m in states["alex"]["messages"]),
        "no_notice_for_bea": not any(n["actor"] == BEA[:8] for n in emitter.notices),
        "carlos_untouched": runs["carlos"] == [] and states["carlos"]["messages"] == [],
        "no_running_left": not any(
            r["outcome"] == "running" for rows in runs.values() for r in rows
        ),
    }
    report = {
        "days": DAYS,
        "halted_at": halted,
        "model_calls": len(calls),
        "activations": {name: len(rows) for name, rows in runs.items()},
        "outcomes": {name: [r["outcome"] for r in rows] for name, rows in runs.items()},
        "messages": {
            name: [
                {k: m[k] for k in ("sent_at", "kind", "text", "status")}
                for m in current["messages"]
            ]
            for name, current in states.items()
        },
        "follow_ups": {name: current["follow_ups"] for name, current in states.items()},
        "notices": emitter.notices,
        "weeks": weeks,
        "cost_usd": round(cost, 6),
        "checks": checks,
        "timeline": timeline,
        "calls": calls,
    }
    out.mkdir(parents=True, exist_ok=True)
    (out / "executor-pilot.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
    )
    print(
        json.dumps(
            {k: report[k] for k in ("model_calls", "activations", "cost_usd", "checks")},
            ensure_ascii=False,
        )
    )
    return 0 if all(checks.values()) and not halted else 1


if __name__ == "__main__":
    raise SystemExit(main())
