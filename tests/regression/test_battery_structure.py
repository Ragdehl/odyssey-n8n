"""Structure of the maintained regression battery (offline; no semantic judgement).

Every semantic case can be run from the repository (its schema is here) and has an explicit
oracle to be judged against; ``repeat`` marks demonstrated instability. The audit tool's coverage
check refuses a battery run without a verdict per case or with fewer runs than ``repeat`` asks.
"""

import json
from pathlib import Path

from experiments.semantic_reference_lab import regression_audit, regression_battery

CASES = Path(__file__).parent / "cases"


def _cases():
    for f in sorted(CASES.glob("*.json")):
        data = json.loads(f.read_text())
        for case in data["cases"]:
            yield f, data, case


def test_case_ids_are_unique():
    ids = [c["id"] for _, _, c in _cases()]
    assert len(ids) == len(set(ids))


def test_semantic_cases_are_reproducible_from_the_repo_and_have_an_oracle():
    for f, data, case in _cases():
        if case.get("kind", "semantic") != "semantic":
            continue
        assert (f.parent / data["schema_file"]).is_file(), f.name
        assert case["message"] and case["synthetic_notes"], case["id"]
        oracle = case.get("oracle")
        assert isinstance(oracle, dict) and (
            set(oracle) & {"expect", "members_or_answer", "members", "acceptable"}
        ), case["id"]
        if "repeat" in oracle:
            assert isinstance(oracle["repeat"], int) and oracle["repeat"] >= 2, case["id"]


def test_runner_selects_every_semantic_case_and_its_repetitions():
    selected, skipped = regression_battery.load_cases(sorted(CASES.glob("*.json")))
    every = list(_cases())
    assert len(selected) + len(skipped) == len(every)
    assert all(c.get("kind", "semantic") == "semantic" for _, _, c in selected)
    for _, _, case in selected:
        assert regression_battery.repetitions(case, 1) == case["oracle"].get("repeat", 1)


def _run(root: Path, run: str):
    (root / "backend-runtime" / run).mkdir(parents=True)
    (root / "backend-runtime" / run / "evidence.json").write_text("{}")


def test_audit_check_requires_a_verdict_and_the_repetitions(tmp_path, capsys):
    cases = regression_audit.expected(regression_audit.all_cases())
    unstable = next(cid for cid, c in cases.items() if c["oracle"].get("repeat"))
    for cid in cases:
        _run(tmp_path, f"{cid}-r1")
    sheet = {cid: {"verdict": "PASS", "evidence": "visto"} for cid in cases}
    verdicts = tmp_path / "verdicts.json"
    verdicts.write_text(json.dumps(sheet))
    args = type("A", (), {"out": str(tmp_path), "verdicts": str(verdicts)})
    assert regression_audit.cmd_check(args) == 1
    assert f"{unstable}: 1 runs" in capsys.readouterr().out
    for cid, c in cases.items():
        for k in range(2, c["oracle"].get("repeat", 1) + 1):
            _run(tmp_path, f"{cid}-r{k}")
    assert regression_audit.cmd_check(args) == 0
    sheet[unstable] = {"verdict": "SAME", "evidence": "huella"}
    verdicts.write_text(json.dumps(sheet))
    assert regression_audit.cmd_check(args) == 1
