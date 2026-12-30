"""Audit a regression battery run case by case against each case's oracle (read-only).

The verdict is a reviewer's judgement against ``oracle.expect``/``oracle.not``; this tool does not
judge semantics. It gathers the evidence a verdict needs and checks that every case got one.

    python -m experiments.semantic_reference_lab.regression_audit dossier OUT [--ids ID ...] > dossier.txt
    python -m experiments.semantic_reference_lab.regression_audit dossier BASE_OUT --ids ID ...   # base runs
    python -m experiments.semantic_reference_lab.regression_audit sheet OUT verdicts.json          # template
    python -m experiments.semantic_reference_lab.regression_audit check OUT verdicts.json          # coverage

dossier: per run, the full oracle, route/status/actions, the complete user-facing response, plan
references, per note the frontmatter changes with values (before -> after), added and removed body
lines, the fact reference markers (pending, set members, candidates, reason), removed notes and the
persisted reminders (full spec). Works on any run directory with backend-runtime/<run>/evidence.json.

sheet/check: one entry per case of the battery with ``verdict`` in VERDICTS and non-empty ``evidence``;
``check`` fails when a case lacks a verdict or has fewer runs than ``oracle.repeat`` requires. A
persistence-fingerprint comparison with earlier runs is an aid for finding divergences, never a verdict.
"""

from __future__ import annotations

import argparse
import glob
import json
import re
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CASES_DIR = REPO / "tests" / "regression" / "cases"
NOISE = {"updated_at", "updated_by", "revision", "created_at", "created_by", "schema_version"}
REFS = re.compile(r"<!-- odyssey:refs (\{.*\}) -->")
VERDICTS = {
    "PASS",  # oracle met
    "FAIL_PRODUCT",  # oracle not met and attributable to the change under test
    "FAIL_PREEXISTING",  # oracle not met; the same failure is in earlier evidence (cite it)
    "INSTABILITY_HISTORICAL",  # varies between runs, demonstrated in earlier evidence or repetitions
    "INSTABILITY_ISOLATED",  # one divergent run that repetitions did not reproduce (cite them)
    "INVALID_PRECONDITION",  # fixture or harness defect
    "NOT_EVALUABLE",  # provider rejection (quota/billing) or no result
}


def all_cases():
    cases = {}
    for f in sorted(glob.glob(str(CASES_DIR / "*.json"))):
        for c in json.loads(Path(f).read_text())["cases"]:
            cases[c["id"]] = (Path(f).name, c)
    return cases


def case_of(run, cases):
    m = re.match(r"^(.*)-[a-z]+\d+$", run)
    return m.group(1) if m and m.group(1) in cases else (run if run in cases else None)


def frontmatter(text):
    if not text or not text.startswith("---"):
        return {}, text or ""
    parts = text.split("---", 2)
    fm, cur = {}, None
    for line in parts[1].split("\n"):
        if not line.strip():
            continue
        if not line.startswith((" ", "\t")) and ":" in line:
            cur, val = line.split(":", 1)
            fm[cur] = val.strip()
        elif cur:
            fm[cur] += " " + line.strip()
    return fm, parts[2]


def refs_summary(line):
    m = REFS.search(line)
    if not m:
        return None
    try:
        d = json.loads(m.group(1))
    except ValueError:
        return "refs?"
    out = []
    for r in d.get("references", []):
        s = f"{r.get('role')}:{r.get('mention')!r}"
        if r.get("target_id"):
            s += f"->{r['target_id'][:12]}"
        if r.get("candidate_ids"):
            s += f" cand={[c[:8] for c in r['candidate_ids']]}"
        if r.get("reason"):
            s += f" reason={r['reason']}"
        if r.get("group_id"):
            s += f" grp={r['group_id'][:6]}"
        out.append(s)
    return "; ".join(out)


def describe(root: Path, run: str):
    e = json.loads((root / "backend-runtime" / run / "evidence.json").read_text())
    r = e.get("response") or {}
    acts = [
        (a.get("kind"), a.get("status"), a.get("reason"), len(a.get("candidate_note_ids") or []))
        for a in r.get("actions") or []
    ]
    print(
        f"ROUTE: mode={r.get('thread_mode')} outcome={e.get('outcome')} product={r.get('product_outcome')}/{r.get('product_reason')} "
        f"status={r.get('status')} clar={r.get('clarification_code')} actions={acts} hist={(r.get('history') or {}).get('status')} "
        f"speaker={r.get('speaker_id')} handoff={r.get('agent_handoff')} planning_error={r.get('planning_error')}"
    )
    print(f"RESP: {r.get('message')}")
    plan_path = root / "plans" / f"{run}.json"
    if plan_path.exists():
        pl = json.loads(plan_path.read_text()).get("plan") or {}
        refs = []
        for x in pl.get("references", []):
            ids = x.get("member_ids") or x.get("candidate_ids") or []
            target = x.get("note_id") or x.get("new_name") or ""
            refs.append(
                f"{x['mention']}:{x['resolution']}"
                + (f"({len(ids)})" if ids else "")
                + (f"={target[:14]}" if target else "")
            )
        print(f"PLAN: status={pl.get('status')} refs={refs}")
    for path, d in sorted((e.get("physical_note_diff") or {}).items()):
        b, a = d.get("before"), d.get("after")
        fb, bb = frontmatter(b)
        fa, ba = frontmatter(a)
        kind = "NEW" if b is None else ("GONE" if a is None else "CHG")
        print(f"  [{kind}] {path}")
        for k in sorted(set(fa) | set(fb)):
            if k not in NOISE and fa.get(k) != fb.get(k):
                print(f"     {k}: {fb.get(k, '∅')[:120]} -> {fa.get(k, '∅')[:160]}")
        lb, la = bb.split("\n"), ba.split("\n")
        for line in la:
            if line not in lb and line.strip():
                s = refs_summary(line)
                if s is not None:
                    print(f"       refs: {s[:400]}")
                elif "odyssey:fact" not in line:
                    print(f"     + {line.strip()[:300]}")
        for line in lb:
            if line not in la and line.strip() and "odyssey:" not in line:
                print(f"     - {line.strip()[:300]}")
    for p in e.get("removed_paths") or []:
        print(f"  [REMOVED] {p}")
    db = root / "backend-runtime" / run / "state" / "reminders.sqlite3"
    if db.exists():
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        for _, spec, st in con.execute("select id, spec, status from reminders"):
            print(f"  [REMINDER {st}] {spec[:500]}")


def runs_in(root: Path):
    return sorted(p.parent.name for p in root.glob("backend-runtime/*/evidence.json"))


def cmd_dossier(args):
    cases, root = all_cases(), Path(args.out).expanduser()
    shown = set()
    for run in runs_in(root):
        cid = case_of(run, cases)
        if cid is None or (args.ids and cid not in args.ids):
            continue
        fname, case = cases[cid]
        if cid not in shown:
            shown.add(cid)
            print(
                f"\n######## {cid}  [{fname}]\nMSG: {case.get('message')}\nORACLE: {json.dumps(case.get('oracle'), ensure_ascii=False)}"
            )
        print(f"---- RUN {run}")
        try:
            describe(root, run)
        except Exception as exc:
            print(f"!! {exc}")


def expected(cases):
    return {cid: c for cid, (_, c) in cases.items() if c.get("kind", "semantic") == "semantic"}


def counts(root, cases):
    n = {}
    for run in runs_in(root):
        cid = case_of(run, cases)
        if cid:
            n[cid] = n.get(cid, 0) + 1
    return n


def required(case):
    o = case.get("oracle")
    return int(o.get("repeat", 1)) if isinstance(o, dict) else 1


def cmd_sheet(args):
    cases = all_cases()
    n = counts(Path(args.out).expanduser(), cases)
    sheet = {
        cid: {"verdict": None, "evidence": "", "runs": n.get(cid, 0), "required_runs": required(c)}
        for cid, c in expected(cases).items()
    }
    Path(args.verdicts).write_text(json.dumps(sheet, ensure_ascii=False, indent=1) + "\n")
    print(f"sheet with {len(sheet)} cases -> {args.verdicts}")


def cmd_check(args):
    cases = all_cases()
    n = counts(Path(args.out).expanduser(), cases)
    sheet = json.loads(Path(args.verdicts).read_text())
    problems, tally = [], {}
    for cid, case in expected(cases).items():
        v = sheet.get(cid) or {}
        verdict = v.get("verdict")
        tally[verdict] = tally.get(verdict, 0) + 1
        if verdict not in VERDICTS:
            problems.append(f"{cid}: verdict {verdict!r} not in {sorted(VERDICTS)}")
        elif not (v.get("evidence") or "").strip():
            problems.append(f"{cid}: verdict without evidence")
        if verdict != "NOT_EVALUABLE" and n.get(cid, 0) < required(case):
            problems.append(f"{cid}: {n.get(cid, 0)} runs, oracle.repeat requires {required(case)}")
    print("verdicts:", json.dumps(tally, ensure_ascii=False))
    for p in problems:
        print("MISSING", p)
    print("AUDIT_COMPLETE" if not problems else f"AUDIT_INCOMPLETE {len(problems)}")
    return 0 if not problems else 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("dossier")
    d.add_argument("out")
    d.add_argument("--ids", nargs="*")
    for name in ("sheet", "check"):
        s = sub.add_parser(name)
        s.add_argument("out")
        s.add_argument("verdicts")
    args = ap.parse_args(argv)
    return {"dossier": cmd_dossier, "sheet": cmd_sheet, "check": cmd_check}[args.cmd](args) or 0


if __name__ == "__main__":
    sys.exit(main())
