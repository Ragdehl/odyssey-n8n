from __future__ import annotations

import subprocess
from pathlib import Path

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
    assert (vault / "concepts/botany.md").is_file()
    assert guard.RESERVATION_MICROS == 250_000
    assert guard.CAP_MICROS == 2_000_000
    assert guard.MAX_CALLS == 5


def test_m01_greeting_contract_has_no_persistent_effect() -> None:
    result = ApplicationResult("synthetic-greeting", ApplicationStatus.COMPLETED, (), ())
    response = application_result_to_response(result)
    assert response["product_outcome"] == "ANSWER"
    assert response["actions"] == []


def test_m02_existing_note_response_is_grounded_in_fixture(
    recovery_fixture: dict[str, object],
) -> None:
    page = recovery_fixture["notes"].query(mode="local", query="Botany")
    assert [item.id for item in page.items] == ["botany"]
    evidence = ContextPackage(
        "Botany",
        (
            ContextItem(
                "botany",
                "concepts/botany.md",
                "Botany",
                "concept",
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


def test_m03_missing_note_cannot_be_answered_or_invented(
    recovery_fixture: dict[str, object],
) -> None:
    page = recovery_fixture["notes"].query(
        mode="local", query=str(recovery_fixture["missing_query"])
    )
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
                    retrieval=ContextPackage(str(recovery_fixture["missing_query"]), ()),
                ),
            ),
            (),
        )
    )
    assert response["product_outcome"] == "CANNOT_ANSWER"
    assert response["product_reason"] == "NO_RELEVANT_EVIDENCE"
