"""Run the maintained regression battery (tests/regression/cases) through the real runner.

It reuses ``real_planner_live.run_backend`` (canonical RuntimeComposition over a frozen synthetic
fixture) with the single-agent planner; it adds no planner, validator or budget guard of its own.

Usage (live: only with authorization, in series, on the Raspberry or another isolated host):

    odyssey-api env PYTHONPATH=. python -m experiments.semantic_reference_lab.regression_battery \
        --out ~/.local/state/odyssey/regr-<name> [--cases tests/regression/cases/x.json ...] \
        [--ids ID ...] [--repeat N] [--tag r] [--prompt-dir DIR] [--list]

- Selection: every case of kind ``semantic`` (or without kind) in the given case files, all files by
  default. Cases of another kind (``personal_agent``, ``technical``) are listed as out of scope.
- Repetitions: ``oracle.repeat`` when present (demonstrated instability), otherwise ``--repeat``
  (default 1). Run ids are ``<case>-<tag><k>``; a run whose plan already exists is skipped (resume).
- Stops on an economic rejection from the provider (quota or billing) and reports the affected run;
  those results are NOT_EVALUABLE, never a semantic regression.
- One subprocess per run (limited RAM); serial.
- Output per run: ``manifests/``, ``backend-runtime/<run>/`` (evidence.json, vault, state) and
  ``plans/<run>.json`` (the planner output with trace and usage). Audit with ``regression_audit``.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CASES_DIR = REPO / "tests" / "regression" / "cases"
ECONOMIC = (
    "insufficient_quota",
    "billing",
    "PROVIDER_QUOTA_EXHAUSTED",
    "exceeded your current quota",
)
MIN_AVAILABLE_MB = 1200


def load_cases(files):
    selected, skipped = [], []
    for f in files:
        data = json.loads(Path(f).read_text())
        for case in data["cases"]:
            entry = (Path(f), data, case)
            (selected if case.get("kind", "semantic") == "semantic" else skipped).append(entry)
    return selected, skipped


def repetitions(case, default):
    oracle = case.get("oracle")
    return int(oracle.get("repeat", default)) if isinstance(oracle, dict) else default


def available_mb():
    for line in open("/proc/meminfo"):
        if line.startswith("MemAvailable"):
            return int(line.split()[1]) // 1024
    return MIN_AVAILABLE_MB


def run_cost(out: Path) -> float | None:
    from odyssey_core.cost_estimate import call_cost, load_pricing
    from odyssey_runtime.single_agent.agent import MODEL

    pricing, total = load_pricing(), 0.0
    for f in out.glob("plans/*.json"):
        for u in json.loads(f.read_text()).get("usage", []) or []:
            d = u.get("input_tokens_details") or {}
            usage = {
                "input_tokens": u["input_tokens"],
                "output_tokens": u["output_tokens"],
                "cached_input_tokens": d.get("cached_tokens", 0),
                "cache_write_tokens": d.get("cache_write_tokens", 0),
            }
            c = call_cost(MODEL, usage, pricing)
            if c is None:
                return None
            total += c
    return total


def run_one(out: Path, case_file: Path, case_id: str, run: str, prompt_dir: str | None) -> int:
    os.environ.setdefault("ODYSSEY_WRITE_PLANNER", "single_agent")
    from experiments.semantic_reference_lab import real_planner_live
    from odyssey_runtime.single_agent import agent as sa

    if prompt_dir:
        sa.NATIVE_PROMPTS = Path(prompt_dir)
    captured = []
    original = sa.SingleAgent.run

    def capture(self, *a, **k):
        result = original(self, *a, **k)
        captured.append(result)
        return result

    sa.SingleAgent.run = capture
    data = json.loads(case_file.read_text())
    case = next(c for c in data["cases"] if c["id"] == case_id)
    schema = json.loads((case_file.parent / data["schema_file"]).read_text())
    manifest = out / "manifests" / f"{run}.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    extra = {
        key: case[key]
        for key in (
            "origin_note_id",
            "review_of",
            "create_from_reference",
            "reminder_notes",
            "mnemosyne_message",
        )
        if key in case
    }
    manifest.write_text(
        json.dumps(
            {
                "cases": [{"case_id": run, "message": case["message"], **extra}],
                "schema": schema,
                "synthetic_notes": case["synthetic_notes"],
                "expected_fixture_note_ids": sorted(x["note_id"] for x in case["synthetic_notes"]),
            },
            ensure_ascii=False,
        )
    )
    error = None
    try:
        real_planner_live.run_backend(run, str(manifest), str(out))
    except Exception as exc:  # recorded; the battery continues after semantic failures
        error = f"{type(exc).__name__}: {exc}"
        print(error, file=sys.stderr)
    result = captured[-1] if captured else {"error": error}
    (out / "plans").mkdir(parents=True, exist_ok=True)
    (out / "plans" / f"{run}.json").write_text(
        json.dumps(result, ensure_ascii=False, default=str, indent=1)
    )
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--cases", nargs="*", default=sorted(glob.glob(str(CASES_DIR / "*.json"))))
    ap.add_argument("--ids", nargs="*")
    ap.add_argument("--repeat", type=int, default=1)
    ap.add_argument("--tag", default="r")
    ap.add_argument("--prompt-dir")
    ap.add_argument(
        "--list", action="store_true", help="print the selection and exit (no live calls)"
    )
    ap.add_argument(
        "--one", nargs=3, metavar=("CASE_FILE", "CASE_ID", "RUN"), help=argparse.SUPPRESS
    )
    args = ap.parse_args(argv)
    if args.one:
        return run_one(
            Path(args.out).expanduser(),
            Path(args.one[0]),
            args.one[1],
            args.one[2],
            args.prompt_dir,
        )

    selected, skipped = load_cases(args.cases)
    if args.ids:
        selected = [e for e in selected if e[2]["id"] in set(args.ids)]
    plan = [(f, d, c, k) for f, d, c in selected for k in range(1, repetitions(c, args.repeat) + 1)]
    for _, _, c in skipped:
        print(f"OUT_OF_SCOPE {c['id']} kind={c.get('kind')}")
    print(f"SELECTION cases={len(selected)} runs={len(plan)}")
    if args.list:
        for f, _, c, k in plan:
            print(f"{f.name} {c['id']} {args.tag}{k}")
        return 0

    out = Path(args.out).expanduser()
    (out / "plans").mkdir(parents=True, exist_ok=True)
    for n, (f, _, case, k) in enumerate(plan, 1):
        run = f"{case['id']}-{args.tag}{k}"
        if (out / "plans" / f"{run}.json").exists():
            continue
        while available_mb() < MIN_AVAILABLE_MB:
            print(f"MEM_WAIT {available_mb()}MB", flush=True)
            time.sleep(15)
        # One process per run: the embedding model and runtime are released between runs (limited RAM).
        cmd = [
            sys.executable,
            "-m",
            "experiments.semantic_reference_lab.regression_battery",
            "--out",
            str(out),
            "--one",
            str(f),
            case["id"],
            run,
        ] + (["--prompt-dir", args.prompt_dir] if args.prompt_dir else [])
        t0 = time.time()
        proc = subprocess.run(cmd, cwd=REPO, capture_output=True, text=True)
        error = (
            None if proc.returncode == 0 else (proc.stderr.strip().splitlines() or ["?"])[-1][:300]
        )
        result = (
            json.loads((out / "plans" / f"{run}.json").read_text())
            if (out / "plans" / f"{run}.json").exists()
            else {}
        )
        evidence = out / "backend-runtime" / run / "evidence.json"
        blob = (
            proc.stdout
            + proc.stderr
            + (evidence.read_text(errors="replace") if evidence.exists() else "")
        )
        print(
            json.dumps(
                {
                    "n": n,
                    "of": len(plan),
                    "run": run,
                    "secs": round(time.time() - t0, 1),
                    "error": error,
                    "status": ((result or {}).get("plan") or {}).get("status"),
                },
                ensure_ascii=False,
            ),
            flush=True,
        )
        if any(s in blob for s in ECONOMIC):
            print(
                f"ECONOMIC_STOP at {run}: provider rejected the call; affected results are NOT_EVALUABLE",
                flush=True,
            )
            return 2
    cost = run_cost(out)
    print(
        f"DONE runs={len(plan)} estimated_cost_usd={'unknown' if cost is None else f'{cost:.4f}'}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
