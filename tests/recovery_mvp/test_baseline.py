from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from odyssey_core.application import (
    ActionResult,
    ActionStatus,
    ApplicationResult,
    ApplicationStatus,
)
from odyssey_core.context import ContextItem, ContextPackage
from odyssey_runtime.serialization import application_result_to_response
from tests.recovery_provider_guard import guard


def test_m00_clean_synthetic_baseline_and_fiscal_guard(recovery_fixture: dict[str, object]) -> None:
    vault = Path(recovery_fixture["vault"])
    assert (
        subprocess.check_output(["git", "-C", str(vault), "status", "--porcelain"], text=True) == ""
    )
    assert (vault / "vehicles/bicycle.md").is_file()
    assert guard.RESERVATION_MICROS == 250_000
    # Keep the synthetic fail-closed ceiling aligned with the user's current
    # authorized cap; recovery_provider_guard tests the 13M upper bound directly.
    assert guard.MAX_CAP_MICROS == 13_000_000
    assert guard.DEFAULT_MAX_CALLS == 5


def test_m02_existing_note_response_is_grounded_in_fixture(
    recovery_fixture: dict[str, object],
) -> None:
    page = recovery_fixture["notes"].query(mode="local", query="Bicycle")
    assert [item.id for item in page.items] == ["bicycle"]
    evidence = ContextPackage(
        "Bicycle",
        (
            ContextItem(
                "bicycle",
                "vehicles/bicycle.md",
                "Bicycle",
                "vehicle",
                (),
                {},
                str(recovery_fixture["expected_existing"]),
                1.0,
            ),
        ),
    )
    response = application_result_to_response(
        ApplicationResult(
            "synthetic-reading",
            ApplicationStatus.COMPLETED,
            (ActionResult(0, "retrieve", ActionStatus.COMPLETED, retrieval=evidence),),
            (),
        )
    )
    assert response["product_outcome"] == "ANSWER"
    assert (
        response["actions"][0]["retrieval"]["items"][0]["content"]
        == recovery_fixture["expected_existing"]
    )


@pytest.mark.parametrize(
    "query",
    [
        "¿Qué dice la nota Zafiro imposible 2026?",
        "De la nota Zafiro imposible 2026, ¿qué me puedes decir?",
        "What does the nonexistent Zafiro impossible 2026 note say?",
    ],
)
def test_m03_missing_note_cannot_be_answered_or_invented(
    recovery_fixture: dict[str, object],
    query: str,
) -> None:
    vault = Path(recovery_fixture["vault"])
    page = recovery_fixture["notes"].query(mode="local", query=query)
    assert page.items == ()
    response = application_result_to_response(
        ApplicationResult(
            "synthetic-missing",
            ApplicationStatus.COMPLETED,
            (
                ActionResult(
                    0,
                    "retrieve",
                    ActionStatus.COMPLETED,
                    retrieval=ContextPackage(query, ()),
                ),
            ),
            (),
        )
    )
    assert response["product_outcome"] == "CANNOT_ANSWER"
    assert response["product_reason"] == "NO_RELEVANT_EVIDENCE"
    assert sorted(path.relative_to(vault).as_posix() for path in vault.rglob("*.md")) == [
        "vehicles/bicycle.md"
    ]
    assert (
        subprocess.check_output(["git", "-C", str(vault), "status", "--porcelain"], text=True) == ""
    )
