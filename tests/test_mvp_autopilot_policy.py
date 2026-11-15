"""Offline invariants for the bounded autonomous MVP operator (no provider calls)."""

from __future__ import annotations

from scripts import odyssey_mvp_autopilot as supervisor


def test_autopilot_covers_all_17_without_approving_pending() -> None:
    assert len(supervisor.APPROVED) == 9
    assert len(supervisor.PENDING) == 8
    assert len(set(supervisor.APPROVED + supervisor.PENDING)) == 17
    assert set(supervisor.APPROVED).isdisjoint(supervisor.PENDING)
    assert supervisor.MAX_DAILY_CYCLES == 10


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
