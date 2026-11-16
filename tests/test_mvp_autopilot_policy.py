"""Offline invariants for the autonomous MVP operator (no provider calls)."""

from __future__ import annotations

from scripts import odyssey_mvp_autopilot as supervisor


def test_autopilot_covers_all_17_without_approving_pending() -> None:
    assert len(supervisor.APPROVED) == 9
    assert len(supervisor.PENDING) == 8
    assert len(set(supervisor.APPROVED + supervisor.PENDING)) == 17
    assert set(supervisor.APPROVED).isdisjoint(supervisor.PENDING)


def test_autopilot_does_not_mark_dependency_x03_as_complete() -> None:
    state = {"passed": [], "cursor": 0}
    assert supervisor.selected_case(state) == "C09"
    state["cursor"] = 2
    assert supervisor.selected_case(state) == "C08"
    state["passed"] = [case for case in supervisor.APPROVED if case != "X03"]
    assert supervisor.selected_case(state) is None


def test_reviewer_verdict_parser_requires_a_literal_final_marker() -> None:
    assert (
        supervisor.marker("REVIEW_VERDICT: FAIL\nREVIEW_VERDICT: PASS\n", "REVIEW_VERDICT")
        == "PASS"
    )
    assert supervisor.marker("I think this passed", "REVIEW_VERDICT") == ""
    assert supervisor.marker("CASE_ID: C09\n", "CASE_ID") == "C09"


def test_no_fixed_daily_limit_prevents_later_cycles(monkeypatch, tmp_path) -> None:
    """Cycle 1001 must still run when budget, case and runtime are available."""
    import subprocess
    from datetime import datetime
    from zoneinfo import ZoneInfo

    today = datetime.now(ZoneInfo("Europe/Paris")).date().isoformat()
    state = {
        "date": today,
        "cycles_today": 1000,
        "status": "continuing",
        "passed": [],
        "cursor": 0,
        "attempts": {},
        "history": [],
    }
    calls = []
    (tmp_path / "status.md").write_text("Estado sintético", encoding="utf-8")
    monkeypatch.setattr(supervisor, "STATE", tmp_path)
    monkeypatch.setattr(supervisor, "save", lambda s: None)
    monkeypatch.setattr(supervisor, "notify", lambda *args: None)
    monkeypatch.setattr(supervisor, "check_budget", lambda: {"available_usd": 6.0})
    monkeypatch.setattr(
        supervisor, "attest_cleanroom_runtime", lambda *args: tmp_path / "safe-preflight.json"
    )
    monkeypatch.setattr(
        supervisor, "prepare_fixture", lambda *args: {"case": "C09", "baseline_commit": "synthetic"}
    )
    monkeypatch.setattr(
        supervisor.subprocess,
        "run",
        lambda args, **kwargs: (
            subprocess.CompletedProcess(args, 0, "2048 codex-not-running\n", "")
            if args[0] == "pgrep"
            else subprocess.CompletedProcess(args, 0, "", "")
        ),
    )

    class Healthy:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr("urllib.request.urlopen", lambda *args, **kwargs: Healthy())
    monkeypatch.setattr(
        supervisor, "call_codex", lambda *args: calls.append(args) or (0, "finished")
    )

    supervisor.run_tick(state)

    assert state["cycles_today"] == 1001
    assert state["attempts"] == {"C09": 1}
    assert len(calls) == 1
    assert state["status"] == "continuing"


def test_codex_sessions_receive_installed_e2e_chromium() -> None:
    """The worker must never rediscover a missing browser path on each turn."""
    env = supervisor.codex_execution_environment()
    assert env["ODYSSEY_E2E_CHROME"].endswith("/chrome")
    assert "/odyssey-recovery-e2e/chromium-libs/" in env["LD_LIBRARY_PATH"]


def test_recover_audited_e2e_path_with_optional_comment(monkeypatch, tmp_path) -> None:
    """An audit footnote must not hide a real E2E from the independent reviewer."""
    root = tmp_path / "frozen"
    root.mkdir()
    evidence = root / "evidence.json"
    evidence.write_text('{"case_id":"C07"}', encoding="utf-8")
    monkeypatch.setattr(supervisor, "EVIDENCE", root)
    source = f"{evidence} (auditoría: {root / 'independent-audit.json'})"
    assert supervisor.safe_evidence_path(source) == evidence
    assert supervisor.safe_evidence_path("NONE") is None
    assert supervisor.safe_evidence_path("/etc/passwd") is None

    builder = tmp_path / "builder-result.md"
    builder.write_text(
        f"CASE_ID: C07\nMILESTONE_E2E: PASS\nNEXT_STATE: CONTINUE\nE2E_EVIDENCE: {source}\n",
        encoding="utf-8",
    )
    recorded = {"case": "C07", "rc": 0, "review_pass": False, "builder_result": str(builder)}
    state = {"passed": [], "history": [recorded]}
    assert supervisor.archived_e2e_for_independent_review(state) == (recorded, evidence)
    recorded["review_attempted"] = True
    recorded["review_policy_version"] = 2
    assert supervisor.archived_e2e_for_independent_review(state) is None
    recorded["review_attempted"] = False
    state["passed"] = ["C07"]
    assert supervisor.archived_e2e_for_independent_review(state) is None


def test_ai_semantic_review_requires_hard_evidence_and_permits_minor_variation() -> None:
    """AI can accept a safe paraphrase, not invented facts or missing E2E proof."""
    safe = (
        "REVIEW_CASE: any-case\n"
        "REVIEW_HARD_GATES: PASS\n"
        "REVIEW_SEMANTICS: ACCEPTABLE\n"
        "REVIEW_VERDICT: PASS\n"
    )
    assert supervisor.independent_review_passes(safe, "any-case")
    assert supervisor.independent_review_passes(safe.replace("ACCEPTABLE", "EXACT"), "any-case")
    assert not supervisor.independent_review_passes(safe, "other-case")
    assert not supervisor.independent_review_passes(
        safe.replace("REVIEW_HARD_GATES: PASS", "REVIEW_HARD_GATES: UNKNOWN"),
        "any-case",
    )
    assert not supervisor.independent_review_passes(
        safe.replace("ACCEPTABLE", "MATERIAL"), "any-case"
    )
    assert not supervisor.independent_review_passes(
        safe.replace("REVIEW_VERDICT: PASS", "REVIEW_VERDICT: INCONCLUSIVE"), "any-case"
    )
    assert not supervisor.independent_review_passes(
        "REVIEW_CASE: any-case\nREVIEW_VERDICT: PASS\n", "any-case"
    )


def test_existing_real_e2e_no_milestone_may_be_reviewed_without_replay(
    monkeypatch, tmp_path
) -> None:
    """Old NO may be a semantic over-rejection; do not blindly convert to PASS."""
    import json

    root = tmp_path / "evidence"
    root.mkdir()
    monkeypatch.setattr(supervisor, "EVIDENCE", root)
    proof = root / "real-e2e.json"
    proof.write_text(
        json.dumps(
            {
                "request": {"request_id": "test-123"},
                "response": {"status": "completed"},
                "originalUi": {"title": "Odyssey"},
            }
        ),
        encoding="utf-8",
    )
    report = tmp_path / "builder-no.md"
    report.write_text(
        f"CASE_ID: C09\nMILESTONE_E2E: NO\nE2E_EVIDENCE: {proof}\n",
        encoding="utf-8",
    )
    entry = {"case": "C09", "rc": 0, "builder_result": str(report)}
    state = {"history": [entry], "passed": []}
    assert supervisor.archived_e2e_for_independent_review(state) == (entry, proof)
    entry["review_policy_version"] = 2
    assert supervisor.archived_e2e_for_independent_review(state) is None
    entry.pop("review_policy_version")
    proof.write_text(json.dumps({"status": "no runtime request"}), encoding="utf-8")
    assert supervisor.archived_e2e_for_independent_review(state) is None
