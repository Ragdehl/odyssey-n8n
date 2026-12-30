"""Why a WRITE took ~19 s with three accounts in B and ~12 s alone (26/12 PoC, n small).

Diagnosis only (Edgar 26/12: no optimization without evidence). Three synthetic accounts in one
SharedRuntimeHost (the B builder: no environment per account, one bounded embedding model). The
same WRITE kind runs in three blocks: alone before, the three accounts at once, alone after (the
two solo blocks bracket provider drift). Per request it keeps the wall time, the thread's CPU
time and the existing operational phases: each agent round's model time and tools, Core's write,
history and index refresh, and the queue wait. Real model via ``odyssey-api env``; a provider
rejection stops the run and the rest is not evaluable.

    odyssey-api env PYTHONPATH=. python -m experiments.multiuser_poc.write_latency --out DIR --n 6
"""

from __future__ import annotations

import argparse
import json
import os
import resource
import statistics
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from odyssey_core.identity_boundary import AuthenticatedActorContext, SelfBindingRepository
from odyssey_core.storage import VaultRepository
from odyssey_runtime import accounts, composition
from scripts import odyssey_mvp_fixtures as fixtures

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "tests/regression/schemas/write-enrichment.json"
CACHE = Path("/data/odyssey/runtime/phase11a-benchmark/embedding-cache")
ACCOUNTS = [
    ("aaaaaaaa-1111-4000-8000-000000000001", "mireia-demo", "Mireia Montoro", "Soria"),
    ("bbbbbbbb-2222-4000-8000-000000000002", "dario-guest", "Darío Bielsa", "Cuenca"),
    ("cccccccc-3333-4000-8000-000000000003", "elia-guest", "Elia Ibáñez", "Manresa"),
]


def _git(vault: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=lat", "-c", "user.email=lat@example.invalid", *args],
        cwd=vault,
        check=True,
        capture_output=True,
    )


def provision(base: Path) -> None:
    schema = json.loads(SCHEMA_PATH.read_text())
    for actor, slug, name, city in ACCOUNTS:
        vault = base / slug / "vault"
        rows = [
            fixtures.FixtureNote(
                "people/alex-test.md", "alex-test", "Alex Test", "person", "Vivo en Logroño.\n"
            ),
            fixtures.FixtureNote(
                f"people/{slug}.md",
                slug,
                name,
                "person",
                f"{name} es mi hermana y vive en {city}. Le encanta el remo.\n",
                (("relationship_to_user", ["hermana"]),),
            ),
        ]
        for row in rows:
            (vault / row.path).parent.mkdir(parents=True, exist_ok=True)
            (vault / row.path).write_text(fixtures._markdown(row, schema), encoding="utf-8")
        _git(vault, "init", "--quiet")
        _git(vault, "add", ".")
        _git(vault, "commit", "--quiet", "-m", "synthetic baseline")
        (base / slug / "state").mkdir(parents=True, exist_ok=True)
        SelfBindingRepository(base / slug / "state", VaultRepository(vault), schema).bind(
            actor, "alex-test"
        )
    (base.parent / "accounts.json").write_text(
        json.dumps(
            {
                "v": 1,
                "accounts": [
                    {"actor": actor, "slug": slug, "kind": "demo"} for actor, slug, _, _ in ACCOUNTS
                ],
            }
        ),
        encoding="utf-8",
    )


def phases(response: dict[str, Any]) -> dict[str, float]:
    """Sum the recorded spans of one response by phase (milliseconds)."""
    operational = response.get("operational") or {}
    out: dict[str, float] = {"queue_wait": float(operational.get("queue_wait_duration_ms") or 0)}
    rounds = 0
    for stage in operational.get("stages") or ():
        name = stage.get("name") or "?"
        out[f"stage.{name}"] = out.get(f"stage.{name}", 0.0) + float(stage.get("duration_ms") or 0)
        for call in stage.get("provider_calls") or ():
            if not str(call.get("name", "")).startswith("single_agent."):
                continue
            rounds += 1
            for span in call.get("substeps") or ():
                key = "model" if span.get("name") == "provider.response" else "tools"
                out[key] = out.get(key, 0.0) + float(span.get("duration_ms") or 0)
                if key == "tools":
                    tool = f"tool.{span.get('name', '').removeprefix('tool.')}"
                    out[tool] = out.get(tool, 0.0) + float(span.get("duration_ms") or 0)
    out["rounds"] = rounds
    return out


def one(host, actor: str, message: str, request_id: str) -> dict[str, Any]:
    cpu0 = resource.getrusage(resource.RUSAGE_THREAD)
    started = time.monotonic()
    try:
        response = host.execute_product(AuthenticatedActorContext(actor), message, request_id)
        status = response.get("status")
    except Exception as error:  # noqa: BLE001 - recorded; a quota rejection stops the run
        response, status = {}, f"error:{type(error).__name__}"
    wall = (time.monotonic() - started) * 1000
    cpu1 = resource.getrusage(resource.RUSAGE_THREAD)
    cpu = (cpu1.ru_utime - cpu0.ru_utime + cpu1.ru_stime - cpu0.ru_stime) * 1000
    return {
        "request_id": request_id,
        "status": status,
        "wall_ms": round(wall),
        "thread_cpu_ms": round(cpu),
        "phases": phases(response),
        "product_reason": response.get("product_reason"),
    }


def block(host, name: str, accounts_used, n: int, start: int) -> list[dict[str, Any]]:
    def run(entry):
        actor, slug, person, _ = entry
        rows = []
        for i in range(start, start + n):
            message = f"Hoy {person.split()[0]} ha ganado una regata de remo (ronda {i})."
            row = one(host, actor, message, f"lat-{slug}-{i}")
            row.update(block=name, account=slug)
            rows.append(row)
            print(name, slug, i, row["status"], row["wall_ms"], flush=True)
            if str(row["status"]).startswith("error"):
                break
        return rows

    with ThreadPoolExecutor(len(accounts_used)) as pool:
        return [row for part in pool.map(run, accounts_used) for row in part]


def summary(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ok = [r for r in rows if r["status"] == "completed"]
    keys = sorted({k for r in ok for k in r["phases"]} | {"wall_ms", "thread_cpu_ms"})

    def value(r, k):
        return r[k] if k in ("wall_ms", "thread_cpu_ms") else r["phases"].get(k, 0.0)

    return (
        {
            "n": len(ok),
            "failed": len(rows) - len(ok),
            **{
                k: {
                    "p50": round(statistics.median([value(r, k) for r in ok]), 1),
                    "mean": round(statistics.fmean([value(r, k) for r in ok]), 1),
                }
                for k in keys
            },
        }
        if ok
        else {"n": 0, "failed": len(rows)}
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--n", type=int, default=6)
    args = parser.parse_args()
    os.environ.setdefault("TZ", "Europe/Madrid")
    os.environ["ODYSSEY_SYNTHETIC_WRITE_PIPELINE"] = "1"
    os.environ["ODYSSEY_TEST_CLOCK_NOW"] = "2026-12-27T12:00:00+01:00"
    base = args.out / "accounts"
    base.mkdir(parents=True)
    provision(base)
    engine = composition.SharedEngine(
        composition.EngineSettings(
            synthetic_write=True, write_planner="single_agent", embedding_cache=CACHE
        )
    )
    registry = accounts.AccountRegistry.load(args.out / "accounts.json", base)
    host = accounts.SharedRuntimeHost(registry, engine, SCHEMA_PATH, request_slots=3)
    for actor, slug, person, _ in ACCOUNTS:  # build and index each account once, unmeasured
        print(
            "warmup",
            slug,
            one(host, actor, f"{person.split()[0]} vive cerca del río.", f"lat-{slug}-warm")[
                "status"
            ],
            flush=True,
        )
    rows = block(host, "solo_before", ACCOUNTS[:1], args.n, 0)
    if not any(str(r["status"]).startswith("error") for r in rows):
        rows += block(host, "three_at_once", ACCOUNTS, args.n, 100)
    if not any(str(r["status"]).startswith("error") for r in rows):
        rows += block(host, "solo_after", ACCOUNTS[:1], args.n, 200)
    report = {
        "cpu_count": os.cpu_count(),
        "blocks": {
            name: summary([r for r in rows if r["block"] == name])
            for name in ("solo_before", "three_at_once", "solo_after")
        },
        "rows": rows,
    }
    (args.out / "write-latency.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    for name, data in report["blocks"].items():
        print(
            name,
            json.dumps(
                {
                    k: data[k]
                    for k in data
                    if k
                    in (
                        "n",
                        "failed",
                        "wall_ms",
                        "thread_cpu_ms",
                        "model",
                        "tools",
                        "rounds",
                        "queue_wait",
                        "stage.planner.preparation",
                        "stage.action.write",
                        "stage.git",
                        "stage.index_refresh",
                    )
                }
            ),
        )
    return 0 if all(r["status"] == "completed" for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main())
