"""Reconcile *only* synthetic reservations matched to persisted n8n usage.

Dry-run by default. Every proposed settlement has an exact, unique temporal
match to one cleanroom execution and exactly as many usage records as
reservations in that execution. Unmatched/ambiguous records stay held.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from tests.recovery_provider_guard.guard import _load_events
from tests.recovery_provider_guard.settlements import (
    RATE_USD_PER_MILLION, conservative_cost_micros, record_settlement
)


def _utc_stamp(text: str) -> datetime:
    return datetime.fromisoformat(text.replace(" ", "T")).replace(tzinfo=timezone.utc)


def _resolve(parts: list, item):
    if isinstance(item, str) and item.isdigit() and int(item) < len(parts):
        return parts[int(item)]
    return item


def _usage_stages(raw: str) -> list[dict]:
    parts = json.loads(raw)
    if not isinstance(parts, list):
        return []
    found = []
    for stage_id, stage in enumerate(parts):
        if not isinstance(stage, dict) or "usage" not in stage or "model" not in stage:
            continue
        model = _resolve(parts, stage["model"])
        usage = _resolve(parts, stage["usage"])
        if model not in RATE_USD_PER_MILLION or not isinstance(usage, dict):
            continue
        response_id = _resolve(parts, stage.get("response_id"))
        if response_id is not None and not isinstance(response_id, str):
            continue
        if conservative_cost_micros(model, usage) is None:
            continue
        found.append({
            "stage_id": stage_id,
            "model": model,
            "usage": usage,
            "response_id": response_id,
        })
    return found


def plan(ledger: Path, db: Path) -> tuple[list[dict], dict]:
    receipts = _load_events(ledger)
    # Filename + filesystem mtime provide provenance; never rely on ledger
    # sequence alone to attribute usage from an unrelated execution.
    file_map = {}
    for file in ledger.glob("event-*.json"):
        obj = json.loads(file.read_text(encoding="utf-8"))
        file_map[obj["sequence"]] = file
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        executions = []
        for eid, started, stopped, raw in con.execute(
            "SELECT e.id,e.startedAt,e.stoppedAt,d.data "
            "FROM execution_entity e JOIN execution_data d "
            "ON e.id=d.executionId ORDER BY e.id"
        ):
            if started and stopped:
                executions.append({
                    "id": eid,
                    "started": _utc_stamp(started),
                    "stopped": _utc_stamp(stopped),
                    "raw": raw,
                })
    finally:
        con.close()
    by_execution = defaultdict(list)
    unmatched = []
    for event in receipts:
        if event["kind"] != "reserved":
            continue
        timestamp = datetime.fromtimestamp(file_map[event["sequence"]].stat().st_mtime, timezone.utc)
        hits = [
            execution for execution in executions
            if execution["started"] <= timestamp <= execution["stopped"]
        ]
        if len(hits) == 1 and event["attempt_id"].startswith("synthetic-"):
            by_execution[hits[0]["id"]].append(event)
        else:
            unmatched.append(event["sequence"])
    matched = []
    ambiguous_executions = []
    for execution in executions:
        reserved = by_execution.get(execution["id"], [])
        if not reserved:
            continue
        stages = _usage_stages(execution["raw"])
        if len(reserved) != len(stages):
            ambiguous_executions.append((execution["id"], len(reserved), len(stages)))
            continue  # strict count equality, no guessed pairs
        digest = hashlib.sha256(execution["raw"].encode("utf-8")).hexdigest()
        for event, stage in zip(reserved, stages):
            matched.append({
                "attempt_id": event["attempt_id"],
                "reservation_sequence": event["sequence"],
                "execution_id": execution["id"],
                "stage_index": stage["stage_id"],
                "data_sha256": digest,
                "model": stage["model"],
                "usage": stage["usage"],
                "response_id": stage["response_id"],
                "settlement_micros": conservative_cost_micros(stage["model"], stage["usage"]),
            })
    return matched, {
        "unmatched_sequences": unmatched,
        "ambiguous_executions": ambiguous_executions,
        "total_reservations": sum(e["kind"] == "reserved" for e in receipts),
        "existing_settlements": sum(e["kind"] == "settled" for e in receipts),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--ledger", type=Path, required=True)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--apply", action="store_true", help="Append reconciled events; no existing event is edited")
    args = parser.parse_args()
    matched, summary = plan(args.ledger, args.db)
    count = len(matched)
    micro = sum(x["settlement_micros"] for x in matched)
    print(f"matched={count} cost_upper_bound_usd={micro / 1_000_000:.6f}")
    print(f"unmatched_reservation_sequences={summary['unmatched_sequences']}")
    print(f"ambiguous_executions={summary['ambiguous_executions']}")
    if not args.apply:
        print("DRY_RUN: ledger not changed")
        return
    if summary["ambiguous_executions"]:
        raise SystemExit("REJECTED: ambiguous execution(s), no ledger writes")
    written = 0
    for row in matched:
        if record_settlement(
            args.ledger,
            row["attempt_id"],
            row["model"],
            row["usage"],
            response_id=row["response_id"],
            evidence={
                "n8n_execution_id": row["execution_id"],
                "n8n_stage_index": row["stage_index"],
                "n8n_data_sha256": row["data_sha256"],
            },
        ):
            written += 1
    print(f"SETTLED_EVENTS_APPENDED={written} original_events_untouched=true")


if __name__ == "__main__":
    main()
