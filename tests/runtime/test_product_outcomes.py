"""Product-facing outcome regression tests with no provider or network calls."""

from __future__ import annotations

from odyssey_core.application import (
    ActionResult,
    ActionStatus,
    ApplicationResult,
    ApplicationStatus,
    UnitResult,
    UnitStatus,
    _bounded_result_metadata,
)
from odyssey_core.context import ContextPackage
from odyssey_core.observability import (
    OperationalDecision,
    OperationalEvidence,
    OperationalOutcome,
    OperationalStage,
    ProviderCallEvidence,
)
from odyssey_core.semantic_sets import (
    GroundedSemanticSet,
    LiteralSetMember,
    SemanticSetCompleteness,
    SemanticSetOutcome,
    SemanticSetResolution,
    SetEvidenceProvenance,
)
from odyssey_runtime.delivery_results import LocalDeliveryResultStore
from odyssey_runtime.serialization import application_result_to_response


def _result(action: ActionResult, status: ApplicationStatus) -> dict:
    """Project one action through the public boundary without a runtime server."""
    return application_result_to_response(ApplicationResult("request", status, (action,), ()))


def test_multiple_grounded_collection_members_are_answer_not_ambiguity() -> None:
    """Cardinality alone must never trigger clarification for a collection."""
    members = tuple(
        LiteralSetMember(
            f"member-{index}",
            SetEvidenceProvenance("source", "fact", "hash", index, index + 1, "literal"),
        )
        for index in range(8)
    )
    grounded = GroundedSemanticSet(
        None, None, members, SemanticSetCompleteness.COMPLETE_WITHIN_SCANNED_SCOPE, 1, 1, 80
    )
    response = _result(
        ActionResult(
            0,
            "retrieve",
            ActionStatus.COMPLETED,
            semantic_set=SemanticSetResolution(SemanticSetOutcome.ANSWERABLE, grounded),
        ),
        ApplicationStatus.COMPLETED,
    )

    assert response["product_outcome"] == "ANSWER"
    assert [member["value"] for member in response["actions"][0]["collection"]["members"]] == [
        f"member-{index}" for index in range(8)
    ]


def test_optional_trace_is_dropped_before_it_can_overflow_delivery_receipt(tmp_path) -> None:
    """A near-limit business response remains deliverable when trace metadata is present."""
    result = ApplicationResult(
        "request",
        ApplicationStatus.COMPLETED,
        (),
        (),
        operational=OperationalEvidence(
            decisions=(
                OperationalDecision(
                    "core.persist",
                    "materialize",
                    "completed",
                    "persisted",
                    None,
                    None,
                    (),
                    (),
                    (),
                ),
            )
        ),
        note_result_snapshot={"synthetic": "x" * (2 * 1024 * 1024 - 1_300)},
    )

    response = application_result_to_response(result)

    assert "decisions" not in response["operational"]
    store = LocalDeliveryResultStore(tmp_path / "results")
    fingerprint = store.fingerprint("synthetic request", "main")
    store.save("request", fingerprint, response, "2026-11-25T12:00:00Z")
    assert store.load("request", fingerprint) == response


def test_scope_ambiguity_clarifies_but_missing_evidence_cannot_answer() -> None:
    """Only a resolvable decision is a clarification, not all non-answers."""
    ambiguous = _result(
        ActionResult(
            0,
            "retrieve",
            ActionStatus.DEFERRED,
            semantic_set=SemanticSetResolution(SemanticSetOutcome.AMBIGUOUS_SET_SCOPE),
        ),
        ApplicationStatus.NEEDS_ATTENTION,
    )
    absent = _result(
        ActionResult(
            0,
            "retrieve",
            ActionStatus.DEFERRED,
            semantic_set=SemanticSetResolution(SemanticSetOutcome.NO_RELEVANT_EVIDENCE),
        ),
        ApplicationStatus.NEEDS_ATTENTION,
    )

    assert (ambiguous["product_outcome"], ambiguous["product_reason"]) == (
        "CLARIFY",
        "AMBIGUOUS_SET_SCOPE",
    )
    assert (absent["product_outcome"], absent["product_reason"]) == (
        "CANNOT_ANSWER",
        "NO_RELEVANT_EVIDENCE",
    )


def test_resolved_atlas_answer_can_report_an_empty_exact_collection() -> None:
    """An exact empty set can answer a READ even when it has no notes to display."""
    response = _result(
        ActionResult(
            0,
            "retrieve",
            ActionStatus.COMPLETED,
            retrieval=ContextPackage("no matching notes", ()),
            apolo={
                "answer": "No hay instrumentos que cumplan el criterio.",
                "note_ids": [],
                "explanation": "La selección exacta no devolvió miembros.",
                "status": "resolved",
                "candidate_ids": [],
                "source": "atlas",
            },
        ),
        ApplicationStatus.COMPLETED,
    )

    assert response["product_outcome"] == "ANSWER"
    assert response["message"] == "No hay instrumentos que cumplan el criterio."
    assert (
        response["speaker_id"] == "atlas"
    )  # Actual source, despite the historical transport field.


def test_actual_apolo_clarification_keeps_its_author() -> None:
    result = ApplicationResult(
        "request",
        ApplicationStatus.NEEDS_ATTENTION,
        (),
        (),
        clarification_code="AMBIGUOUS_REFERENCE",
        clarification_message="¿Qué Carlos?",
        speaker_id="apolo",
    )
    response = application_result_to_response(result)
    assert response["product_outcome"] == "CLARIFY"
    assert response["message"] == "¿Qué Carlos?"
    assert response["speaker_id"] == "apolo"


def test_actual_apolo_read_answer_keeps_its_author() -> None:
    response = _result(
        ActionResult(
            0,
            "retrieve",
            ActionStatus.COMPLETED,
            apolo={"answer": "Respuesta de Apolo", "note_ids": [], "explanation": "Evidence."},
        ),
        ApplicationStatus.COMPLETED,
    )
    assert response["message"] == "Respuesta de Apolo"
    assert response["speaker_id"] == "apolo"


def test_core_owned_message_keeps_odyssey_authorship_even_when_apolo_is_in_journey() -> None:
    result = ApplicationResult(
        "request",
        ApplicationStatus.COMPLETED,
        (ActionResult(0, "retrieve", ActionStatus.COMPLETED, apolo={"answer": "IA evidence"}),),
        (),
        message="Core-owned status message.",
    )

    response = application_result_to_response(result)

    assert response["message"] == "Core-owned status message."
    assert "speaker_id" not in response


def test_ambiguous_write_target_asks_for_clarification_without_writing() -> None:
    """An ambiguous mutation target is exposed as a clarification before execution."""
    response = _result(
        ActionResult(
            0,
            "write",
            ActionStatus.DEFERRED,
            unit_results=(
                UnitResult(
                    0,
                    UnitStatus.DEFERRED,
                    reason="ambiguous_existing_target",
                    candidates=("note-one", "note-two"),
                ),
            ),
        ),
        ApplicationStatus.NEEDS_ATTENTION,
    )
    assert response["product_outcome"] == "CLARIFY"
    assert response["product_reason"] == "AMBIGUOUS_REFERENCE"
    assert response["actions"][0]["units"][0]["candidates"] == ["note-one", "note-two"]


def test_ambiguous_typed_reference_asks_for_clarification_without_writing() -> None:
    """Ambiguity in a referenced identity blocks the whole write as well."""
    response = _result(
        ActionResult(
            0,
            "write",
            ActionStatus.DEFERRED,
            unit_results=(
                UnitResult(
                    0,
                    UnitStatus.DEFERRED,
                    reason="ambiguous_existing_reference",
                    candidates=("project-one", "place-one"),
                ),
            ),
        ),
        ApplicationStatus.NEEDS_ATTENTION,
    )
    assert response["product_outcome"] == "CLARIFY"
    assert response["product_reason"] == "AMBIGUOUS_REFERENCE"
    assert response["actions"][0]["units"][0]["candidates"] == [
        "project-one",
        "place-one",
    ]


def test_static_semantic_compile_diagnostics_survive_the_runtime_boundary() -> None:
    """Retain bounded compiler literals while refusing arbitrary planner prose."""
    safe = {
        "local_semantic_compile_reasons": [
            "Amend and remove require a mutation payload",
        ],
    }
    assert _bounded_result_metadata(safe) == safe
    assert (
        _bounded_result_metadata(
            {"local_semantic_compile_reasons": ["user supplied content: secret"]}
        )
        is None
    )


def test_understood_but_unrepresentable_planner_result_is_unavailable() -> None:
    """Keep planner inability distinct from unintelligible user input."""
    response = application_result_to_response(
        ApplicationResult(
            "request",
            ApplicationStatus.NEEDS_ATTENTION,
            (),
            (),
            clarification_code="UNREPRESENTABLE_REQUEST",
        )
    )

    assert (response["product_outcome"], response["product_reason"]) == (
        "CANNOT_ANSWER",
        "UNREPRESENTABLE_REQUEST",
    )


def test_ambiguous_planner_result_remains_terminal_clarification() -> None:
    """An understood ambiguous request is distinct from unsupported meaning."""
    response = application_result_to_response(
        ApplicationResult(
            "request",
            ApplicationStatus.NEEDS_ATTENTION,
            (),
            (),
            clarification_code="AMBIGUOUS_REFERENCE",
        )
    )

    assert (response["product_outcome"], response["product_reason"]) == (
        "CLARIFY",
        "AMBIGUOUS_REFERENCE",
    )


def test_all_local_planner_validation_rejections_are_safe_non_answers() -> None:
    """A rejected structured plan gets safe wording while retaining its operational evidence."""
    calls = tuple(
        ProviderCallEvidence(
            name=name,
            outcome=OperationalOutcome.FAILED,
            error_category="LocalPlannerValidationError",
            validation_stage=stage,
            validation_code="INVALID_MUTATION",
        )
        for name, stage in (
            ("planner.luna", "WRITE_ACTION"),
            ("planner.sol_fallback", "KNOWLEDGE_UNIT"),
        )
    )
    response = application_result_to_response(
        ApplicationResult(
            "request",
            ApplicationStatus.FAILED,
            (),
            (),
            operational=OperationalEvidence(
                stages=(
                    OperationalStage("planner", OperationalOutcome.FAILED, provider_calls=calls),
                )
            ),
        )
    )

    assert (response["product_outcome"], response["product_reason"]) == (
        "CANNOT_ANSWER",
        "UNREPRESENTABLE_REQUEST",
    )
    assert response["actions"] == []
    assert len(response["operational"]["stages"][0]["provider_calls"]) == 2


def test_planner_transport_failure_remains_an_operational_failure() -> None:
    """Do not mask planner transport errors as semantic inability or ambiguity."""
    response = application_result_to_response(
        ApplicationResult(
            "request",
            ApplicationStatus.FAILED,
            (),
            (),
            operational=OperationalEvidence(
                stages=(
                    OperationalStage(
                        "planner",
                        OperationalOutcome.FAILED,
                        provider_calls=(
                            ProviderCallEvidence(
                                name="planner.luna",
                                outcome=OperationalOutcome.FAILED,
                                error_category="TimeoutError",
                            ),
                        ),
                    ),
                )
            ),
        )
    )

    assert (response["product_outcome"], response["product_reason"]) == (
        "CANNOT_ANSWER",
        "OPERATIONAL_FAILURE",
    )


def test_note_set_uses_matching_note_snapshot_not_singular_retrieval_cardinality() -> None:
    """Seven matching Notes are a valid set even if the ordinary answer context is empty."""
    result = ApplicationResult(
        "request",
        ApplicationStatus.COMPLETED,
        (
            ActionResult(
                0, "retrieve", ActionStatus.COMPLETED, retrieval=ContextPackage("notes", ())
            ),
        ),
        (),
        presentation_intent="note_set",
        note_result_snapshot={
            "version": 1,
            "query": "notes",
            "filters": [],
            "note_ids": [f"note-{index}" for index in range(7)],
            "total": 7,
            "truncated": False,
        },
    )
    response = application_result_to_response(result)

    assert response["product_outcome"] == "ANSWER"
    assert response["note_result_snapshot"]["note_ids"] == [f"note-{index}" for index in range(7)]


def test_atlas_read_states_are_presented_by_their_answer_never_as_an_empty_answer() -> None:
    """REG-READ-R15 (23/12/2026): a READ without answer was presented as ANSWER with an empty
    message when evidence had been read. Legitimate statuses keep their answer text."""
    from odyssey_core.context import ContextItem

    item = ContextItem(
        "paula-saez", "people/paula-saez.md", "Paula Sáez", "person", (), {}, "- Enfermera.", 0.9
    )

    def outcome(items: tuple, status: str, answer: str | None) -> dict:
        return _result(
            ActionResult(
                0,
                "retrieve",
                ActionStatus.COMPLETED,
                retrieval=ContextPackage("q", items),
                apolo={
                    "answer": answer,
                    "note_ids": [],
                    "explanation": "Diagnóstico.",
                    "status": status,
                    "candidate_ids": [],
                    "source": "atlas",
                },
            ),
            ApplicationStatus.COMPLETED,
        )

    for items in ((), (item,)):
        for status in ("unknown", "incomplete", "entity_ambiguous"):
            text = f"Respuesta {status}."
            assert outcome(items, status, text)["message"] == text
        missing = outcome(items, "incomplete", None)
        assert missing["product_outcome"] == "CANNOT_ANSWER"
        assert missing["product_reason"] in {"INCOMPLETE_EVIDENCE", "NO_RELEVANT_EVIDENCE"}
        assert "Diagnóstico." not in str(missing.get("message"))
    assert outcome((item,), "resolved", "Es enfermera.")["product_outcome"] == "ANSWER"
    assert outcome((item,), "unknown", "No consta.")["message"] == "No consta."
