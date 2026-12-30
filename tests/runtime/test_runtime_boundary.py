"""Deterministic tests for the n8n-facing Odyssey runtime boundary."""

from __future__ import annotations

import json
import threading
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace

import pytest

from odyssey_core.application import (
    ActionResult,
    ActionStatus,
    ApplicationResult,
    ApplicationStatus,
    PendingWorkStatus,
    UnitResult,
    UnitStatus,
)
from odyssey_core.bulk_update import BulkUpdateFailure, BulkUpdateResult
from odyssey_core.calendar_queries import CalendarDayView
from odyssey_core.context import ContextItem, ContextPackage, RelatedContextItem
from odyssey_core.direct_note_mutations import DirectNoteMutationError
from odyssey_core.forge import ForgeError
from odyssey_core.git_history import GitHistoryResult
from odyssey_core.identity_boundary import (
    AuthenticatedActorContext,
    ExternalPrincipal,
    IdentityMappingRepository,
    OdysseyUser,
)
from odyssey_core.local_conversations import (
    ConversationActiveError,
    ConversationRootResolver,
    LocalConversationStore,
)
from odyssey_core.note_queries import NoteBodyBlock, NoteBodySegment, StaleCursorError
from odyssey_core.observability import (
    OperationalEvidence,
    OperationalOutcome,
    OperationalStage,
    ProviderCallEvidence,
)
from odyssey_runtime import __main__ as runtime_main
from odyssey_runtime import composition, conversation_agents
from odyssey_runtime.composition import RuntimeComposition
from odyssey_runtime.serialization import application_result_to_response
from odyssey_runtime.server import _handler_for


def _result() -> ApplicationResult:
    """Return minimal typed application evidence for boundary tests."""
    return ApplicationResult(
        request_id="request-test",
        status=ApplicationStatus.COMPLETED,
        action_results=(),
        affected_stable_note_ids=("note-test",),
        pending_work=PendingWorkStatus(),
        history=GitHistoryResult.disabled(),
    )


def test_application_result_serialization_exposes_only_public_evidence() -> None:
    """Serialization keeps stable evidence and omits provider/internal fields."""
    response = application_result_to_response(_result())

    assert response == {
        "request_id": "request-test",
        "status": "completed",
        "product_outcome": "ANSWER",
        "product_reason": None,
        "planning_error": None,
        "clarification_code": None,
        "presentation_intent": "answer",
        "note_result_snapshot": None,
        "affected_stable_note_ids": ["note-test"],
        "actions": [],
        "pending_work": {"required": False, "persisted": False, "record_id": None, "error": None},
        "history": {"status": "DISABLED", "commit_sha": None, "reason": None},
        "operational": {
            "total_duration_ms": None,
            "stages": [],
            "request_id": "request-test",
        },
    }
    assert "reasoning" not in json.dumps(response)
    assert "prompt" not in json.dumps(response)


def test_committed_write_review_sentence_serializes_from_success_message() -> None:
    response = application_result_to_response(
        ApplicationResult(
            request_id="write-reviewed",
            status=ApplicationStatus.COMPLETED,
            action_results=(
                ActionResult(
                    0,
                    "write",
                    ActionStatus.COMPLETED,
                    apolo={
                        "decision": "accept",
                        "success_message": "He guardado el dato.",
                        "explanation": "El cambio revisado se confirmó.",
                    },
                ),
            ),
            affected_stable_note_ids=("note-1",),
        )
    )

    assert response["message"] == "He guardado el dato."
    assert response["speaker_id"] == "apolo"


def test_revised_write_review_never_serializes_a_success_message() -> None:
    response = application_result_to_response(
        ApplicationResult(
            request_id="write-revise",
            status=ApplicationStatus.NEEDS_ATTENTION,
            action_results=(
                ActionResult(
                    0,
                    "write",
                    ActionStatus.DEFERRED,
                    reason="WRITE_REVIEW_REVISE",
                    apolo={
                        "decision": "revise",
                        "feedback": "Preserve the qualification.",
                        "explanation": "The staged proposal omits a detail.",
                    },
                ),
            ),
            affected_stable_note_ids=(),
        )
    )
    assert response["status"] == "needs_attention"
    assert "message" not in response


def test_application_result_serialization_exposes_bounded_operational_evidence() -> None:
    """Serialize stage timing and counters while excluding provider payload details."""
    result = ApplicationResult(
        request_id="request-observed",
        status=ApplicationStatus.COMPLETED,
        action_results=(),
        affected_stable_note_ids=(),
        operational=OperationalEvidence(
            total_duration_ms=12.5,
            stages=(
                OperationalStage(
                    "planner",
                    OperationalOutcome.COMPLETED,
                    duration_ms=4.0,
                    model="gpt-5.6-sol",
                    reasoning_effort="low",
                    usage={"input_tokens": 10, "output_tokens": 2},
                ),
            ),
        ),
    )

    response = application_result_to_response(result)

    assert response["operational"] == {
        "total_duration_ms": 12.5,
        "request_id": "request-observed",
        "stages": [
            {
                "name": "planner",
                "request_id": "request-observed",
                "outcome": "completed",
                "duration_ms": 4.0,
                "model": "gpt-5.6-sol",
                "reasoning_effort": "low",
                "usage": {"input_tokens": 10, "output_tokens": 2},
                "estimated_cost_usd": None,
                "error_category": None,
                "provider_calls": [],
            }
        ],
    }
    encoded = json.dumps(response)
    assert "prompt" not in encoded
    assert "provider_payload" not in encoded
    assert "reasoning" in encoded  # only the safe configuration field is present


def test_clarification_and_provider_diagnostics_serialize_without_raw_output() -> None:
    """Expose a deterministic clarification and bounded attempt evidence only."""
    result = ApplicationResult(
        request_id="request-bdbd-sentinel",
        status=ApplicationStatus.NEEDS_ATTENTION,
        action_results=(),
        affected_stable_note_ids=(),
        clarification_code="UNRECOGNIZED_REQUEST",
        operational=OperationalEvidence(
            stages=(
                OperationalStage(
                    "planner",
                    OperationalOutcome.COMPLETED,
                    provider_calls=(
                        ProviderCallEvidence(
                            "planner",
                            OperationalOutcome.COMPLETED,
                            attempt_count=1,
                            response_id="resp_safe",
                            provider_status="completed",
                            output_text_chars=91,
                            output_text_bytes=91,
                            parse_status="succeeded",
                            result_kind="clarify",
                            result_counts={"actions": 0, "units": 0},
                            result_metadata={
                                "application_resource_selections": [
                                    "calendar:calendar_day:retrieve"
                                ],
                                "date_scoped_application_reads": 1,
                                "exact_date_keyed_application_reads": 1,
                            },
                        ),
                    ),
                ),
            )
        ),
    )

    response = application_result_to_response(result)

    assert response["clarification_code"] == "UNRECOGNIZED_REQUEST"
    assert response["actions"] == []
    provider = response["operational"]["stages"][0]["provider_calls"][0]
    assert response["operational"]["request_id"] == "request-bdbd-sentinel"
    assert response["operational"]["stages"][0]["request_id"] == "request-bdbd-sentinel"
    assert provider == {
        "request_id": "request-bdbd-sentinel",
        "name": "planner",
        "outcome": "completed",
        "duration_ms": None,
        "model": None,
        "reasoning_effort": None,
        "usage": None,
        "error_category": None,
        "validation_stage": None,
        "validation_code": None,
        "attempt_count": 1,
        "response_id": "resp_safe",
        "provider_status": "completed",
        "incomplete_reason": None,
        "output_text_chars": 91,
        "output_text_bytes": 91,
        "parse_status": "succeeded",
        "result_kind": "clarify",
        "result_counts": {"actions": 0, "units": 0},
        "result_metadata": {
            "application_resource_selections": ["calendar:calendar_day:retrieve"],
            "date_scoped_application_reads": 1,
            "exact_date_keyed_application_reads": 1,
        },
    }
    encoded = json.dumps(response)
    assert '"output_text":' not in encoded
    assert "Bdbd" not in encoded
    assert "provider_payload" not in encoded


def test_validation_diagnostics_serialize_only_allowlisted_values() -> None:
    """Never project rejected planner/request values through operational evidence."""
    sentinels = (
        "SECRET_ENTITY_SENTINEL",
        "SECRET_QUERY_SENTINEL",
        "SECRET_FACT_SENTINEL",
        "SECRET_FILTER_VALUE_SENTINEL",
        "SECRET_REQUEST_SENTINEL",
    )
    result = ApplicationResult(
        request_id="request-safe",
        status=ApplicationStatus.FAILED,
        action_results=(),
        affected_stable_note_ids=(),
        planning_error="RequestPlanningError",
        operational=OperationalEvidence(
            stages=(
                OperationalStage(
                    "planner",
                    OperationalOutcome.FAILED,
                    provider_calls=(
                        ProviderCallEvidence(
                            "planner",
                            OperationalOutcome.FAILED,
                            error_category="LocalPlannerValidationError",
                            validation_stage="SELECTION",
                            validation_code="EMPTY_QUERY",
                            parse_status="succeeded",
                        ),
                    ),
                ),
            )
        ),
    )

    encoded = json.dumps(application_result_to_response(result))

    assert "LocalPlannerValidationError" in encoded
    assert "SELECTION" in encoded
    assert "EMPTY_QUERY" in encoded
    assert all(sentinel not in encoded for sentinel in sentinels)


def test_application_result_serialization_maps_action_evidence() -> None:
    """Serialization preserves bounded retrieval, unit, bulk, and delegation evidence."""
    item = ContextItem(
        id="note-1",
        path="notes/note-1.md",
        primary_name="Note 1",
        type="concept",
        tags=("tag",),
        metadata={"name": "Note 1"},
        content="safe content",
        similarity=0.9,
    )
    action = ActionResult(
        action_index=0,
        kind="retrieve",
        status=ActionStatus.COMPLETED,
        retrieval=ContextPackage(query="find note", items=(item,)),
        unit_results=(
            UnitResult(
                unit_index=1,
                status=UnitStatus.DEFERRED,
                operation="update",
                stable_note_id="note-1",
                reason="needs review",
                candidates=("note-1",),
                dependencies=(),
            ),
        ),
        bulk_result=BulkUpdateResult(
            requested_cardinality="all",
            selected_note_ids=("note-1",),
            succeeded=(),
            failed=(BulkUpdateFailure("note-2", "error", "not writable"),),
            status="partial",
        ),
        delegated_request="follow-up",
    )
    response = application_result_to_response(
        ApplicationResult(
            request_id="request-rich",
            status=ApplicationStatus.PARTIAL,
            action_results=(action,),
            affected_stable_note_ids=(),
        )
    )

    assert response["actions"][0]["retrieval"]["items"][0]["id"] == "note-1"
    assert response["actions"][0]["units"][0]["dependencies"] == []
    assert response["actions"][0]["bulk"]["failed"] == [
        {"stable_note_id": "note-2", "reason": "not writable"}
    ]
    assert response["actions"][0]["delegated_request"] == "follow-up"


def test_retrieval_serialization_preserves_grounded_identity_and_all_content() -> None:
    """Expose enough whole-note evidence for ChatGPT without generating an answer in Core."""
    item = ContextItem(
        id="marta-id",
        path="Marta - marta-id.md",
        primary_name="Marta",
        type="person",
        tags=(),
        metadata={"name": "Marta"},
        content="Marta trabaja en Thales.\nMarta vive en Lyon.",
        similarity=0.5,
    )
    response = application_result_to_response(
        ApplicationResult(
            request_id="read-marta",
            status=ApplicationStatus.COMPLETED,
            action_results=(
                ActionResult(
                    0,
                    "retrieve",
                    ActionStatus.COMPLETED,
                    retrieval=ContextPackage(query="Dónde trabaja Marta", items=(item,)),
                ),
            ),
            affected_stable_note_ids=(),
        )
    )

    serialized_item = response["actions"][0]["retrieval"]["items"][0]
    assert response["request_id"] == "read-marta"
    assert response["status"] == "completed"
    assert serialized_item["id"] == "marta-id"
    assert serialized_item["path"] == "Marta - marta-id.md"
    assert serialized_item["type"] == "person"
    assert serialized_item["content"] == "Marta trabaja en Thales.\nMarta vive en Lyon."
    assert response["affected_stable_note_ids"] == []
    encoded = json.dumps(response)
    assert "prompt" not in encoded
    assert "reasoning" not in encoded
    assert "provider" not in encoded


def test_retrieval_serialization_keeps_related_fact_source_provenance() -> None:
    """Expose a linked fact as source evidence rather than pretending it belongs to Bruno."""
    related = RelatedContextItem(
        id="related-calendar-day",
        target_id="bruno",
        target_name="Bruno",
        direction="incoming",
        source_id="calendar-day-2026-09-24",
        source_path="calendar/days/2026-09-24.md",
        source_name="2026-09-24",
        source_type="calendar_day",
        content="Bruno fue al colegio Laia con [[Bruno]].",
        similarity=0.9,
    )
    response = application_result_to_response(
        ApplicationResult(
            request_id="read-bruno",
            status=ApplicationStatus.COMPLETED,
            action_results=(
                ActionResult(
                    0,
                    "retrieve",
                    ActionStatus.COMPLETED,
                    retrieval=ContextPackage(
                        query="¿A qué colegio fue Bruno?", items=(), related_items=(related,)
                    ),
                ),
            ),
            affected_stable_note_ids=(),
        )
    )

    item = response["actions"][0]["retrieval"]["related_items"][0]
    assert item["source_id"] == "calendar-day-2026-09-24"
    assert item["source_path"] == "calendar/days/2026-09-24.md"
    assert item["target_id"] == "bruno"
    assert item["content"] == "Bruno fue al colegio Laia con [[Bruno]]."


def test_empty_retrieval_serializes_as_completed_evidence_without_items() -> None:
    """Keep a successful no-evidence retrieval distinct from a retrieval containing notes."""
    response = application_result_to_response(
        ApplicationResult(
            request_id="read-empty",
            status=ApplicationStatus.COMPLETED,
            action_results=(
                ActionResult(
                    0,
                    "retrieve",
                    ActionStatus.COMPLETED,
                    retrieval=ContextPackage(query="unknown", items=()),
                ),
            ),
            affected_stable_note_ids=(),
        )
    )

    retrieval = response["actions"][0]["retrieval"]
    assert response["request_id"] == "read-empty"
    assert response["status"] == "completed"
    assert retrieval == {"query": "unknown", "items": [], "related_items": []}
    assert response["affected_stable_note_ids"] == []


def test_application_result_serialization_rejects_non_result() -> None:
    """The adapter rejects an incorrectly wired Core executor safely."""
    try:
        application_result_to_response(SimpleNamespace())
    except TypeError as error:
        assert str(error) == "runtime executor must return ApplicationResult"
    else:
        raise AssertionError("expected TypeError")


def test_http_boundary_rejects_invalid_input_without_calling_core() -> None:
    """Malformed payloads return a stable 400 response and never reach Core."""
    calls: list[str] = []
    runtime = RuntimeComposition(
        core_execute=lambda request, request_id: calls.append(request), refresh_indexes=lambda: None
    )
    server = _test_server(runtime)
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        for body in (
            json.dumps({"request": ""}),
            "{malformed-json",
            json.dumps({"request": "synthetic", "request_id": []}),
        ):
            connection.request("POST", "/execute", body=body)
            response = connection.getresponse()
            assert response.status == 400
            assert json.loads(response.read()) == {"error": "invalid request"}
        assert calls == []
    finally:
        server.shutdown()
        server.server_close()


def test_http_calendar_boundary_projects_month_and_day_with_typed_actor() -> None:
    """The private Calendar route forwards only one bounded operation and typed actor context."""
    user = OdysseyUser.new()
    calls: list[tuple[object, ...]] = []

    class CalendarRuntime:
        def calendar(self, operation, payload, actor, principal):
            calls.append((operation, payload, actor.stable_user_id, principal))
            return {"kind": f"calendar_{operation}", **payload}

    server = _test_server(CalendarRuntime())
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/calendar",
            body=json.dumps(
                {
                    "operation": "month",
                    "month": "2026-10",
                    "authenticated_actor": {"stable_user_id": user.stable_user_id},
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read()) == {"kind": "calendar_month", "month": "2026-10"}

        connection.request(
            "POST",
            "/calendar",
            body=json.dumps(
                {
                    "operation": "day",
                    "date": "2026-10-01",
                    "authenticated_actor": {"stable_user_id": user.stable_user_id},
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read()) == {"kind": "calendar_day", "date": "2026-10-01"}
        assert calls == [
            ("month", {"month": "2026-10"}, user.stable_user_id, None),
            ("day", {"date": "2026-10-01"}, user.stable_user_id, None),
        ]
    finally:
        server.shutdown()
        server.server_close()


def test_http_calendar_boundary_serializes_day_content_without_legacy_journal_shape() -> None:
    """Serialize the app-managed Day contract without a retired journal subresource."""
    user = OdysseyUser.new()
    day = CalendarDayView(
        date="2026-10-01",
        materialized=True,
        content=(NoteBodyBlock("paragraph", (NoteBodySegment("Buen día."),)),),
        captures=(),
        references=(),
    )
    runtime = RuntimeComposition(
        core_execute=lambda *args, **kwargs: _result(),
        refresh_indexes=lambda: None,
        calendar_service=SimpleNamespace(day=lambda value: day),
    )
    server = _test_server(runtime)
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/calendar",
            body=json.dumps(
                {
                    "operation": "day",
                    "date": "2026-10-01",
                    "authenticated_actor": {"stable_user_id": user.stable_user_id},
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 200
        payload = json.loads(response.read())
        assert payload == {
            "kind": "calendar_day",
            "date": "2026-10-01",
            "materialized": True,
            "content": [{"kind": "paragraph", "segments": [{"text": "Buen día."}]}],
            "captures": [],
            "references": [],
        }
    finally:
        server.shutdown()
        server.server_close()


def test_http_calendar_boundary_rejects_unknown_or_invalid_operations() -> None:
    """Calendar exposes only month/day and maps bounded runtime validation to one safe 400."""
    calls: list[str] = []

    class CalendarRuntime:
        def calendar(self, operation, payload, actor, principal):
            del actor, principal
            calls.append(operation)
            if operation == "day":
                raise ValueError("invalid date")
            return {}

    server = _test_server(CalendarRuntime())
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request("POST", "/calendar", body=json.dumps({"operation": "unknown"}))
        response = connection.getresponse()
        assert response.status == 400
        assert json.loads(response.read()) == {"error": "invalid calendar request"}

        connection.request(
            "POST", "/calendar", body=json.dumps({"operation": "day", "date": "bad"})
        )
        response = connection.getresponse()
        assert response.status == 400
        assert json.loads(response.read()) == {"error": "invalid calendar request"}
        assert calls == ["day"]
    finally:
        server.shutdown()
        server.server_close()


def test_http_notes_boundary_projects_one_typed_operation_and_actor() -> None:
    """The private Notes route forwards only the operation payload and typed actor context."""
    user = OdysseyUser.new()
    calls: list[tuple[object, ...]] = []

    class NotesRuntime:
        def notes(self, operation, payload, actor, principal):
            calls.append((operation, payload, actor.stable_user_id, principal))
            return {"kind": "page", "items": [], "total": 0}

    server = _test_server(NotesRuntime())
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/notes",
            body=json.dumps(
                {
                    "operation": "query",
                    "mode": "feed",
                    "authenticated_actor": {"stable_user_id": user.stable_user_id},
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read()) == {"kind": "page", "items": [], "total": 0}
        assert calls == [("query", {"mode": "feed"}, user.stable_user_id, None)]
    finally:
        server.shutdown()
        server.server_close()


def test_http_notes_boundary_fails_closed_for_stale_or_malformed_operations() -> None:
    """Notes transport distinguishes only the safe stale-cursor condition from invalid input."""
    calls: list[str] = []

    class NotesRuntime:
        def notes(self, operation, payload, actor, principal):
            calls.append(operation)
            if operation == "query":
                raise StaleCursorError("STALE_CURSOR")
            return {}

    server = _test_server(NotesRuntime())
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request("POST", "/notes", body=json.dumps({"operation": "query"}))
        response = connection.getresponse()
        assert response.status == 409
        assert json.loads(response.read()) == {"error": "STALE_CURSOR"}

        connection.request("POST", "/notes", body=json.dumps({"operation": "unknown"}))
        response = connection.getresponse()
        assert response.status == 400
        assert json.loads(response.read()) == {"error": "invalid notes request"}
        assert calls == ["query"]
    finally:
        server.shutdown()
        server.server_close()


def test_http_forge_boundary_forwards_scope_and_maps_revision_conflicts() -> None:
    user = OdysseyUser.new()
    calls = []

    class ForgeRuntime:
        def notes(self, operation, payload, actor, principal):
            calls.append((operation, payload, actor.stable_user_id if actor else None, principal))
            if operation == "forge_update":
                raise ForgeError("stale draft revision")
            return {"kind": operation, "draft_id": "synthetic"}

    server = _test_server(ForgeRuntime())
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        scope = {"kind": "create_property", "type_id": "person"}
        connection.request(
            "POST",
            "/notes",
            body=json.dumps(
                {
                    "operation": "forge_begin",
                    "draft_id": "synthetic",
                    "scope": scope,
                    "authenticated_actor": {"stable_user_id": user.stable_user_id},
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read()) == {"kind": "forge_begin", "draft_id": "synthetic"}

        connection.request(
            "POST",
            "/notes",
            body=json.dumps({"operation": "forge_update", "draft_id": "synthetic"}),
        )
        response = connection.getresponse()
        assert response.status == 409
        assert json.loads(response.read()) == {"error": "stale draft revision"}
        assert calls == [
            ("forge_begin", {"draft_id": "synthetic", "scope": scope}, user.stable_user_id, None),
            ("forge_update", {"draft_id": "synthetic"}, None, None),
        ]
    finally:
        server.shutdown()
        server.server_close()


def test_http_notes_accepts_mutations_maps_bounded_conflicts_and_rejects_malformed_payloads() -> (
    None
):
    """Expose typed direct Notes mutations and map Core conflicts to HTTP 409."""
    calls: list[str] = []

    class NotesRuntime:
        def notes(self, operation, payload, actor, principal):
            calls.append(operation)
            if operation == "delete_fact":
                raise DirectNoteMutationError("FACT_UNAVAILABLE")
            if operation == "delete_note":
                return {"kind": "mutation", "operation": "note_deleted"}
            if operation == "edit_metadata":
                return {"kind": "mutation", "operation": "metadata_updated"}
            raise AssertionError("unexpected operation")

    server = _test_server(NotesRuntime())
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/notes",
            body=json.dumps(
                {
                    "operation": "delete_fact",
                    "note_id": "ada",
                    "fact_locator": "request-1:0",
                    "expected_revision": 1,
                    "expected_source_hash": "a" * 64,
                    "request_id": "delete-1",
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 409
        assert json.loads(response.read()) == {"error": "FACT_UNAVAILABLE"}

        connection.request(
            "POST",
            "/notes",
            body=json.dumps(
                {
                    "operation": "delete_note",
                    "note_id": "ada",
                    "expected_revision": 1,
                    "expected_source_hash": "a" * 64,
                    "request_id": "delete-2",
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read()) == {"kind": "mutation", "operation": "note_deleted"}

        connection.request(
            "POST",
            "/notes",
            body=json.dumps(
                {
                    "operation": "edit_metadata",
                    "note_id": "ada",
                    "changes": {"name": "Ada Byron", "birth_date": "1815-12-11"},
                    "expected_revision": 2,
                    "expected_source_hash": "b" * 64,
                    "request_id": "edit-1",
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read()) == {"kind": "mutation", "operation": "metadata_updated"}
        assert calls == ["delete_fact", "delete_note", "edit_metadata"]
    finally:
        server.shutdown()
        server.server_close()


def test_http_notes_rejects_malformed_mutation_without_leaking_details() -> None:
    """Return a stable 400 when runtime validation rejects an allowed but malformed operation."""
    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: None,
        notes_service=object(),
        direct_notes_mutations=object(),
        notes_mutation_actor=lambda *args: "test",
    )
    server = _test_server(runtime)
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST", "/notes", body=json.dumps({"operation": "delete_note", "note_id": "ada"})
        )
        response = connection.getresponse()
        assert response.status == 400
        assert json.loads(response.read()) == {"error": "invalid notes request"}
    finally:
        server.shutdown()
        server.server_close()


def test_http_boundary_forwards_only_normalized_actor_context(tmp_path: Path) -> None:
    """Forward a validated Odyssey user identity while excluding raw provider identity."""
    calls: list[tuple[str, str | None, str | None]] = []
    user = OdysseyUser.new()

    def execute(request: str, request_id: str | None, actor) -> ApplicationResult:
        """Capture only the typed actor context reaching the Core adapter."""
        calls.append((request, request_id, actor.stable_user_id))
        return _result()

    server = _test_server(
        RuntimeComposition(
            core_execute=execute,
            refresh_indexes=lambda: None,
            conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        )
    )
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/execute",
            body=json.dumps(
                {
                    "request": "hello",
                    "request_id": "trusted-1",
                    "authenticated_actor": {"stable_user_id": user.stable_user_id},
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 200
        response.read()
        assert calls == [("hello", "trusted-1", user.stable_user_id)]
    finally:
        server.shutdown()
        server.server_close()


def test_http_boundary_resolves_existing_external_principal_before_core(tmp_path: Path) -> None:
    """Map one trusted external principal to the Odyssey-owned actor before Core execution."""
    calls: list[str] = []
    repository = IdentityMappingRepository(tmp_path)
    principal = ExternalPrincipal("issuer", "subject")
    user = repository.resolve_or_create(principal)

    def execute(request: str, request_id: str | None, actor) -> ApplicationResult:
        """Capture only the normalized Odyssey actor reaching Core."""
        calls.append(actor.stable_user_id)
        return _result()

    server = _test_server(
        RuntimeComposition(
            core_execute=execute,
            refresh_indexes=lambda: None,
            identity_mapping_repository=repository,
        )
    )
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/execute",
            body=json.dumps(
                {
                    "request": "hello",
                    "external_principal": {"issuer": "issuer", "subject": "subject"},
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 200
        response.read()
        assert calls == [user.stable_user_id]
    finally:
        server.shutdown()
        server.server_close()


def test_http_boundary_unknown_external_principal_fails_before_core(tmp_path: Path) -> None:
    """Reject an unmapped external principal without invoking semantic Core execution."""
    calls: list[str] = []
    repository = IdentityMappingRepository(tmp_path)
    server = _test_server(
        RuntimeComposition(
            core_execute=lambda request, request_id: calls.append(request),
            refresh_indexes=lambda: None,
            identity_mapping_repository=repository,
        )
    )
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/execute",
            body=json.dumps(
                {
                    "request": "hello",
                    "external_principal": {"issuer": "issuer", "subject": "unknown"},
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 400
        assert json.loads(response.read()) == {"error": "invalid request"}
        assert calls == []
        assert not (tmp_path / "identity-mappings.json").exists()
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize(
    "principal",
    [
        {"issuer": "issuer"},
        {"issuer": "issuer", "subject": ""},
        {"issuer": "issuer", "subject": "subject", "email": "ignored"},
    ],
)
def test_http_boundary_rejects_malformed_external_principal_without_core(principal) -> None:
    """Reject malformed/provider-shaped principals before semantic execution."""
    calls: list[str] = []
    server = _test_server(
        RuntimeComposition(
            core_execute=lambda request, request_id: calls.append(request),
            refresh_indexes=lambda: None,
        )
    )
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/execute",
            body=json.dumps({"request": "hello", "external_principal": principal}),
        )
        response = connection.getresponse()
        assert response.status == 400
        response.read()
        assert calls == []
    finally:
        server.shutdown()
        server.server_close()


def test_http_boundary_rejects_actor_and_external_principal_together() -> None:
    """Do not permit two competing identity authorities in one runtime request."""
    user = OdysseyUser.new()
    calls: list[str] = []
    server = _test_server(
        RuntimeComposition(
            core_execute=lambda request, request_id: calls.append(request),
            refresh_indexes=lambda: None,
        )
    )
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/execute",
            body=json.dumps(
                {
                    "request": "hello",
                    "authenticated_actor": {"stable_user_id": user.stable_user_id},
                    "external_principal": {"issuer": "issuer", "subject": "subject"},
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 400
        response.read()
        assert calls == []
    finally:
        server.shutdown()
        server.server_close()


def test_http_boundary_rejects_browser_identity_fields_without_calling_core() -> None:
    """Reject raw subject-shaped fields rather than treating them as actor authority."""
    calls: list[str] = []
    server = _test_server(
        RuntimeComposition(
            core_execute=lambda request, request_id: calls.append(request),
            refresh_indexes=lambda: None,
        )
    )
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/execute",
            body=json.dumps({"request": "hello", "subject": "provider-subject"}),
            headers={"Cf-Access-Authenticated-User-Email": "untrusted@example.invalid"},
        )
        response = connection.getresponse()
        assert response.status == 400
        response.read()
        assert calls == []
    finally:
        server.shutdown()
        server.server_close()


def test_http_boundary_returns_serialized_application_result() -> None:
    """A valid request invokes Core once and returns its public ApplicationResult mapping."""
    calls: list[str] = []

    def execute(request: str, request_id: str | None) -> ApplicationResult:
        """Record the request and return deterministic application evidence."""
        calls.append(f"{request}:{request_id}")
        return _result()

    server = _test_server(RuntimeComposition(core_execute=execute, refresh_indexes=lambda: None))
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/execute",
            body=json.dumps({"request": "remember this"}),
            headers={"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read())["request_id"] == "request-test"
        assert calls == ["remember this:None"]
    finally:
        server.shutdown()
        server.server_close()


def test_http_boundary_supports_health_and_rejects_unknown_paths() -> None:
    """Only the documented health and execute paths are exposed."""
    server = _test_server(
        RuntimeComposition(
            core_execute=lambda request, request_id: _result(), refresh_indexes=lambda: None
        )
    )
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request("GET", "/healthz")
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read())["ok"] is True

        connection.request("GET", "/unknown")
        response = connection.getresponse()
        assert response.status == 404
        assert json.loads(response.read()) == {"error": "not found"}

        connection.request("POST", "/unknown", body="{}")
        response = connection.getresponse()
        assert response.status == 404
        assert json.loads(response.read()) == {"error": "not found"}
    finally:
        server.shutdown()
        server.server_close()


def test_http_boundary_returns_safe_500_for_core_failure() -> None:
    """Unexpected Core failures become a generic response without exception details."""
    server = _test_server(
        RuntimeComposition(
            core_execute=lambda request, request_id: (_ for _ in ()).throw(
                RuntimeError("secret detail")
            ),
            refresh_indexes=lambda: None,
        )
    )
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request("POST", "/execute", body=json.dumps({"request": "hello"}))
        response = connection.getresponse()
        assert response.status == 500
        assert json.loads(response.read()) == {"error": "runtime failure"}
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("failure", (ValueError("internal value"), TypeError("internal type")))
def test_http_boundary_classifies_internal_value_and_type_errors_as_500(
    failure: Exception,
) -> None:
    """Do not misclassify validated Core/runtime failures as client input errors."""
    server = _test_server(
        RuntimeComposition(
            core_execute=lambda request, request_id: (_ for _ in ()).throw(failure),
            refresh_indexes=lambda: None,
        )
    )
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request("POST", "/execute", body=json.dumps({"request": "hello"}))
        response = connection.getresponse()
        assert response.status == 500
        assert json.loads(response.read()) == {"error": "runtime failure"}
    finally:
        server.shutdown()
        server.server_close()


def test_http_runtime_failure_retains_safe_delivery_correlation(tmp_path: Path) -> None:
    """Expose only the supplied correlation and runtime stage when Core fails before a result."""
    server = _test_server(
        RuntimeComposition(
            core_execute=lambda request, request_id: (_ for _ in ()).throw(RuntimeError("secret")),
            refresh_indexes=lambda: None,
            conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        )
    )
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/execute",
            body=json.dumps({"request": "hello", "request_id": "delivery-1"}),
        )
        response = connection.getresponse()
        assert response.status == 500
        payload = json.loads(response.read())
        assert payload == {
            "error": "runtime failure",
            "request_id": "delivery-1",
            "stage": "runtime",
            "error_category": "RuntimeError",
        }
    finally:
        server.shutdown()
        server.server_close()


def test_runtime_refreshes_indexes_after_core_reports_a_mutation() -> None:
    """A successful mutation refreshes derived indexes exactly once."""
    refreshed: list[bool] = []
    runtime = RuntimeComposition(
        core_execute=lambda request, request_id: _result(),
        refresh_indexes=lambda: refreshed.append(True),
    )

    assert runtime.execute("remember this").request_id == "request-test"
    assert refreshed == [True]


def test_runtime_exposes_index_refresh_failure_after_core_mutation() -> None:
    """Leave post-Core refresh failure explicit while preserving Core's mutation result boundary."""
    calls: list[tuple[str, str | None]] = []

    def refresh() -> None:
        """Simulate an unavailable derived-index rebuild."""
        raise RuntimeError("index unavailable")

    def execute(request: str, request_id: str | None) -> ApplicationResult:
        """Return mutation evidence before the derived refresh fails."""
        calls.append((request, request_id))
        return _result()

    runtime = RuntimeComposition(core_execute=execute, refresh_indexes=refresh)

    result = runtime.execute("remember this", "delivery-1")
    assert result.request_id == "request-test"
    assert result.operational.stages[-1].name == "index_refresh"
    assert result.operational.stages[-1].outcome.value == "failed"
    assert result.operational.stages[-1].error_category == "RuntimeError"
    assert calls == [("remember this", "delivery-1")]


def test_http_boundary_preserves_delivery_identity_for_retries_and_distinguishes_duplicates(
    tmp_path: Path,
) -> None:
    """Forward one stable delivery ID while keeping intentional executions distinguishable."""
    calls: list[tuple[str, str | None]] = []

    def execute(request: str, request_id: str | None) -> ApplicationResult:
        """Capture request identity at the Core boundary without executing semantic work."""
        calls.append((request, request_id))
        return ApplicationResult(
            request_id=request_id or "request-test",
            status=ApplicationStatus.COMPLETED,
            action_results=(),
            affected_stable_note_ids=("note-test",),
            history=GitHistoryResult.disabled(),
        )

    server = _test_server(
        RuntimeComposition(
            core_execute=execute,
            refresh_indexes=lambda: None,
            conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        )
    )
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        for index, request_id in enumerate(("n8n-123", "n8n-123", "n8n-124")):
            connection.request(
                "POST",
                "/execute",
                body=json.dumps({"request": "remember this", "request_id": request_id}),
            )
            response = connection.getresponse()
            assert response.status == 200
            body = json.loads(response.read())
            assert body["request_id"] == request_id
            assert body.get("delivery_replayed", False) is (index == 1)
        assert calls == [("remember this", "n8n-123"), ("remember this", "n8n-124")]
    finally:
        server.shutdown()
        server.server_close()


def test_slow_product_execution_does_not_block_health_notes_or_conversation() -> None:
    """Threaded delivery keeps read-only product boundaries responsive during slow planning."""
    entered = threading.Event()
    release = threading.Event()
    completed: dict[str, tuple[int, dict[str, object]]] = {}

    class SlowRuntime:
        def execute_product(self, *args):
            entered.set()
            assert release.wait(3)
            return {"request_id": "delivery-slow", "status": "completed", "actions": []}

        def notes(self, operation, payload, actor, principal):
            assert operation == "query"
            return {"kind": "page", "items": [], "total": 0}

        def main_conversation(
            self, actor, principal, *, conversation_id="main", limit=None, before=None
        ):
            return {
                "conversation_id": conversation_id,
                "turns": [],
                "has_older": False,
                "before": None,
            }

    server = _test_server(SlowRuntime())

    def post(name, path, payload):
        connection = HTTPConnection("127.0.0.1", server.server_port, timeout=2)
        connection.request("POST", path, body=json.dumps(payload))
        response = connection.getresponse()
        completed[name] = (response.status, json.loads(response.read()))

    slow = threading.Thread(
        target=post,
        args=(
            "execute",
            "/execute",
            {"request": "synthetic slow write", "request_id": "delivery-slow"},
        ),
    )
    try:
        slow.start()
        assert entered.wait(2)
        actor = {"stable_user_id": OdysseyUser.new().stable_user_id}
        probes = [
            threading.Thread(
                target=post,
                args=(
                    "notes",
                    "/notes",
                    {"operation": "query", "mode": "feed", "authenticated_actor": actor},
                ),
            ),
            threading.Thread(
                target=post,
                args=(
                    "conversation",
                    "/conversation/main",
                    {"operation": "main", "authenticated_actor": actor},
                ),
            ),
        ]

        def health() -> None:
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=2)
            connection.request("GET", "/healthz")
            response = connection.getresponse()
            completed["health"] = (response.status, json.loads(response.read()))

        probes.append(threading.Thread(target=health))
        for probe in probes:
            probe.start()
        for probe in probes:
            probe.join(2)

        assert not any(probe.is_alive() for probe in probes)
        assert {name: result[0] for name, result in completed.items()} == {
            "notes": 200,
            "conversation": 200,
            "health": 200,
        }
    finally:
        release.set()
        slow.join(3)
        server.shutdown()
        server.server_close()


def test_http_retry_replays_completed_mutation_without_second_core_call(tmp_path: Path) -> None:
    """The actual execute boundary returns durable mutation evidence on a lost-response retry."""
    calls: list[str] = []
    user = OdysseyUser.new()

    def execute(request, request_id, actor, conversation_id):
        calls.append(request_id)
        return ApplicationResult(
            request_id=request_id,
            status=ApplicationStatus.COMPLETED,
            action_results=(),
            affected_stable_note_ids=("note-test",),
            history=GitHistoryResult.disabled(),
        )

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )
    server = _test_server(runtime)
    payload = {
        "request": "synthetic mutation",
        "request_id": "delivery-replay",
        "conversation_id": "main",
        "authenticated_actor": {"stable_user_id": user.stable_user_id},
    }
    try:
        responses = []
        for _ in range(2):
            connection = HTTPConnection("127.0.0.1", server.server_port)
            connection.request("POST", "/execute", body=json.dumps(payload))
            response = connection.getresponse()
            assert response.status == 200
            responses.append(json.loads(response.read()))

        assert calls == ["delivery-replay"]
        assert "delivery_replayed" not in responses[0]
        assert responses[1]["delivery_replayed"] is True
    finally:
        server.shutdown()
        server.server_close()


def test_http_boundary_supports_actor_scoped_durable_conversations(tmp_path: Path) -> None:
    """The browser can create, load, append, and list only its authenticated actor's threads."""
    user = OdysseyUser.new()
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=lambda request, request_id: _result(),
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    server = _test_server(runtime)
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        body = json.dumps({"authenticated_actor": {"stable_user_id": user.stable_user_id}})
        connection.request("POST", "/conversation/main", body=body)
        response = connection.getresponse()
        assert response.status == 200
        conversation = json.loads(response.read())
        assert conversation["conversation_id"] == "main"
        assert conversation["turns"] == []
        assert isinstance(conversation["created_at"], str)
        assert isinstance(conversation["updated_at"], str)
        connection.request(
            "POST",
            "/conversation/main",
            body=json.dumps(
                {"limit": 51, "authenticated_actor": {"stable_user_id": user.stable_user_id}}
            ),
        )
        assert connection.getresponse().status == 400
        thread_body = json.dumps(
            {
                "conversation_id": "thread-http",
                "authenticated_actor": {"stable_user_id": user.stable_user_id},
            }
        )
        connection.request("POST", "/conversation/create", body=thread_body)
        response = connection.getresponse()
        assert response.status == 200
        created = json.loads(response.read())
        assert created["conversation_id"] == "thread-http"
        connection.request("POST", "/conversation/load", body=thread_body)
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read())["conversation_id"] == "thread-http"
        connection.request("POST", "/conversation/list", body=body)
        response = connection.getresponse()
        assert response.status == 200
        listed = json.loads(response.read())["conversations"]
        assert {item["conversation_id"] for item in listed} == {"main", "thread-http"}
        other = OdysseyUser.new()
        connection.request(
            "POST",
            "/conversation/load",
            body=json.dumps(
                {
                    "conversation_id": "thread-http",
                    "authenticated_actor": {"stable_user_id": other.stable_user_id},
                }
            ),
        )
        assert connection.getresponse().status == 400
        connection.request("POST", "/conversation/archive", body=thread_body)
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read()) == {"conversation_id": "thread-http", "archived": True}
        connection.request(
            "POST",
            "/conversation/list",
            body=json.dumps(
                {
                    "include_archived": True,
                    "authenticated_actor": {"stable_user_id": user.stable_user_id},
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 200
        archived = next(
            item
            for item in json.loads(response.read())["conversations"]
            if item["conversation_id"] == "thread-http"
        )
        assert archived["archived"] is True
        connection.request("POST", "/conversation/restore", body=thread_body)
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read()) == {"conversation_id": "thread-http", "archived": False}
        connection.request("POST", "/conversation/list", body=body)
        response = connection.getresponse()
        assert response.status == 200
        assert "thread-http" in {
            item["conversation_id"] for item in json.loads(response.read())["conversations"]
        }
        preference_body = json.dumps(
            {"language": "fr", "authenticated_actor": {"stable_user_id": user.stable_user_id}}
        )
        connection.request("POST", "/conversation/preferences", body=preference_body)
        response = connection.getresponse()
        assert response.status == 200 and json.loads(response.read()) == {"language": "fr"}
        connection.request(
            "POST",
            "/conversation/preferences",
            body=json.dumps({"authenticated_actor": {"stable_user_id": user.stable_user_id}}),
        )
        response = connection.getresponse()
        assert response.status == 200 and json.loads(response.read()) == {"language": "fr"}
        connection.request(
            "POST",
            "/conversation/preferences",
            body=json.dumps({"authenticated_actor": {"stable_user_id": other.stable_user_id}}),
        )
        response = connection.getresponse()
        assert response.status == 200 and json.loads(response.read()) == {"language": None}
        connection.request("POST", "/conversation/archive", body=thread_body)
        response = connection.getresponse()
        assert response.status == 200
        connection.request("POST", "/conversation/list", body=body)
        response = connection.getresponse()
        assert response.status == 200
        assert {
            item["conversation_id"] for item in json.loads(response.read())["conversations"]
        } == {"main"}
        connection.request("POST", "/conversation/load", body=thread_body)
        response = connection.getresponse()
        assert response.status == 200
        assert json.loads(response.read())["turns"] == []
        other_body = json.dumps({"authenticated_actor": {"stable_user_id": other.stable_user_id}})
        other_thread = {
            "conversation_id": "thread-http",
            "authenticated_actor": {"stable_user_id": other.stable_user_id},
        }
        connection.request("POST", "/conversation/create", body=json.dumps(other_thread))
        assert connection.getresponse().status == 200
        connection.request("POST", "/conversation/list", body=other_body)
        response = connection.getresponse()
        assert {
            item["conversation_id"] for item in json.loads(response.read())["conversations"]
        } == {"thread-http"}
    finally:
        server.shutdown()
        server.server_close()


def test_archiving_refuses_a_conversation_with_an_active_queue_request(tmp_path: Path) -> None:
    user = OdysseyUser.new()
    resolver = ConversationRootResolver(tmp_path / "state")
    root = resolver.resolve(user.stable_user_id)
    LocalConversationStore.create_conversation(
        root, now="2026-09-16T10:00:00+00:00", conversation_id="thread-active"
    )
    LocalConversationStore(root, "thread-active").append_turn(
        request_id="request-active",
        role="user",
        text="Still running",
        created_at="2026-09-16T10:00:00+00:00",
    )

    class ActiveQueue:
        def status(self, workspace, request_id):
            return {"status": "executing"}

    runtime = RuntimeComposition(
        core_execute=lambda request, request_id: _result(),
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
        operation_queue=ActiveQueue(),
    )
    with pytest.raises(ConversationActiveError):
        runtime.archive_conversation(
            "thread-active", authenticated_actor=AuthenticatedActorContext(user.stable_user_id)
        )
    assert "thread-active" in {
        item["conversation_id"] for item in LocalConversationStore.list_conversations(root)
    }


def test_http_archive_reports_active_thread_conflict_without_archiving(tmp_path: Path) -> None:
    user = OdysseyUser.new()
    resolver = ConversationRootResolver(tmp_path / "state")
    root = resolver.resolve(user.stable_user_id)
    LocalConversationStore.create_conversation(
        root, now="2026-09-16T10:00:00+00:00", conversation_id="thread-active-http"
    )
    LocalConversationStore(root, "thread-active-http").append_turn(
        request_id="request-active-http",
        role="user",
        text="Still running",
        created_at="2026-09-16T10:00:00+00:00",
    )

    class ActiveQueue:
        def status(self, workspace, request_id):
            return {"status": "executing"}

    runtime = RuntimeComposition(
        core_execute=lambda request, request_id: _result(),
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
        operation_queue=ActiveQueue(),
    )
    server = _test_server(runtime)
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/conversation/archive",
            body=json.dumps(
                {
                    "conversation_id": "thread-active-http",
                    "authenticated_actor": {"stable_user_id": user.stable_user_id},
                }
            ),
        )
        response = connection.getresponse()
        assert response.status == 409
        assert json.loads(response.read()) == {"error": "conversation is still active"}
        assert "thread-active-http" in {
            item["conversation_id"] for item in LocalConversationStore.list_conversations(root)
        }
    finally:
        server.shutdown()
        server.server_close()


def test_http_conversation_json_escapes_html_significant_text_without_changing_it(
    tmp_path: Path,
) -> None:
    """A durable transcript stays JSON-safe even if a client ignores the response media type."""
    user = OdysseyUser.new()
    runtime = RuntimeComposition(
        core_execute=lambda request, request_id: _result(),
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )
    runtime.append_conversation_turn(
        "main",
        "html-safe-1",
        "assistant",
        "<script>alert('not executable')</script>",
        authenticated_actor=AuthenticatedActorContext(user.stable_user_id),
    )
    server = _test_server(runtime)
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/conversation/main",
            body=json.dumps({"authenticated_actor": {"stable_user_id": user.stable_user_id}}),
        )
        response = connection.getresponse()
        body = response.read()
        assert response.getheader("Content-Type") == "application/json; charset=utf-8"
        assert response.getheader("X-Content-Type-Options") == "nosniff"
        assert b"<script>" not in body
        assert json.loads(body)["turns"][0]["text"] == "<script>alert('not executable')</script>"
    finally:
        server.shutdown()
        server.server_close()


def test_http_boundary_persists_safe_detail_on_conversation_turn(tmp_path: Path) -> None:
    """The n8n-facing turn route persists inspector-safe detail and rejects extra fields."""
    user = OdysseyUser.new()
    runtime = RuntimeComposition(
        core_execute=lambda request, request_id: _result(),
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )
    server = _test_server(runtime)
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        body = {
            "conversation_id": "main",
            "request_id": "detail-1",
            "role": "assistant",
            "text": "visible answer",
            "status": "completed",
            "speaker_id": "apolo",
            "request_detail": {
                "request_id": "detail-1",
                "operational": {
                    "total_duration_ms": 1,
                    "stages": [],
                    "activity": [
                        {
                            "name": "orfeo",
                            "outcome": "completed",
                            "summary": {
                                "units": [{"unit": 1, "fact": "Synthetic fact."}],
                                "explanation": "The input contained one factual unit.",
                            },
                        },
                    ],
                },
            },
            "authenticated_actor": {"stable_user_id": user.stable_user_id},
        }
        connection.request("POST", "/conversation/turn", body=json.dumps(body))
        response = connection.getresponse()
        assert response.status == 200
        persisted = json.loads(response.read())["turns"][0]
        assert persisted["request_detail"] == body["request_detail"]
        assert persisted["role"] == "assistant"
        assert persisted["speaker_id"] == "apolo"

        connection.request(
            "POST", "/conversation/turn", body=json.dumps({**body, "prompt": "secret"})
        )
        assert connection.getresponse().status == 400
    finally:
        server.shutdown()
        server.server_close()


def test_http_boundary_rejects_unsafe_delivery_identity_without_calling_core() -> None:
    """Reject path/control characters before an externally supplied identity reaches Core."""
    calls: list[tuple[str, str | None]] = []
    server = _test_server(
        RuntimeComposition(
            core_execute=lambda request, request_id: calls.append((request, request_id)),
            refresh_indexes=lambda: None,
        )
    )
    try:
        connection = HTTPConnection("127.0.0.1", server.server_port)
        connection.request(
            "POST",
            "/execute",
            body=json.dumps({"request": "hello", "request_id": "../unsafe"}),
        )
        response = connection.getresponse()
        assert response.status == 400
        assert json.loads(response.read()) == {"error": "invalid request"}
        assert calls == []
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("reuse_at_startup", [False, True])
def test_runtime_composition_builds_from_environment(
    monkeypatch, tmp_path: Path, reuse_at_startup
) -> None:
    """The composition root wires environment paths into the existing production boundaries."""
    schema_path = tmp_path / "schema.json"
    schema_path.write_text('{"fields": {}}', encoding="utf-8")
    pending = tmp_path / "pending"
    runtime_root = tmp_path / "runtime"
    vault_root = tmp_path / "vault"
    monkeypatch.setenv("ODYSSEY_SCHEMA_PATH", str(schema_path))
    monkeypatch.setenv("ODYSSEY_PENDING_ROOT", str(pending))
    monkeypatch.setenv("ODYSSEY_RUNTIME_ROOT", str(runtime_root))
    monkeypatch.setenv("ODYSSEY_VAULT_ROOT", str(vault_root))
    monkeypatch.setenv("ODYSSEY_EMBEDDING_CACHE", str(tmp_path / "embeddings"))
    monkeypatch.setenv("ODYSSEY_CONTEXT_LIMIT", "4")
    monkeypatch.setenv("ODYSSEY_ACTOR", "test-runtime")

    indexes = []

    class FakeIndex:
        def attach_progress(self, reader, declared):  # read-only SQL progress
            self.progress = (reader, declared)

        def __init__(self, path):
            self.path = path
            self.rebuild_calls = 0
            self.refresh_calls = []
            self.fail_refresh = False
            indexes.append(self)

        def rebuild(self, repository, schema, embedder):
            self.rebuild_calls += 1

        def refresh_notes(self, repository, schema, embedder, *, note_ids):
            self.refresh_calls.append(tuple(note_ids))
            if self.fail_refresh:
                raise composition.ContextIndexError("Unrelated source drift")

    class FakePlanner:
        @classmethod
        def from_environment(cls, schema, context):
            return cls()

    monkeypatch.setattr(composition, "VaultRepository", lambda root: ("repository", root))
    monkeypatch.setattr(composition, "FastEmbedTextEmbedder", lambda **kwargs: kwargs)
    monkeypatch.setattr(composition, "ContextIndex", FakeIndex)
    monkeypatch.setattr(composition, "SemanticEntityIndex", FakeIndex)
    monkeypatch.setattr(composition, "OpenAIRequestPlanner", FakePlanner)
    monkeypatch.setattr(composition, "OpenAIContextualReasoner", lambda *args, **kwargs: args)
    monkeypatch.setattr(composition, "OpenAILunaWriter", lambda: "writer")
    monkeypatch.setattr(composition, "OpenAILunaFactSelector", lambda: "selector")
    monkeypatch.setattr(composition, "PendingWorkRepository", lambda root: ("pending", root))
    monkeypatch.setattr(composition, "GitHistoryRecorder", lambda root: ("history", root))
    monkeypatch.setattr(
        composition,
        "_current_time",
        lambda: {
            "date": "2026-09-02",
            "time": "12:00:00",
            "timezone": "Europe/Paris",
            "timestamp": "2026-09-02T12:00:00+02:00",
        },
    )
    monkeypatch.setattr(composition, "execute_request", lambda request, **kwargs: _result())

    from odyssey_runtime import index_startup

    monkeypatch.setattr(index_startup, "indexes_reusable", lambda *args: reuse_at_startup)
    runtime = composition.build_runtime_from_environment()
    assert pending.is_dir()
    assert isinstance(runtime.identity_mapping_repository, IdentityMappingRepository)
    assert runtime.execute("hello").request_id == "request-test"
    assert len(indexes) == 2
    assert [index.rebuild_calls for index in indexes] == [int(not reuse_at_startup)] * 2
    assert [index.refresh_calls for index in indexes] == [[("note-test",)], [("note-test",)]]
    indexes[0].fail_refresh = True
    runtime.refresh_affected_indexes(("note-test",))
    assert [index.rebuild_calls for index in indexes] == [1 + int(not reuse_at_startup)] * 2


def test_composition_replaces_only_planner_provider_evidence() -> None:
    """Exact Luna/Sol call evidence replaces only the synthetic planner stage."""
    calls = (ProviderCallEvidence("planner.luna", OperationalOutcome.COMPLETED),)
    result = ApplicationResult(
        request_id="request-evidence",
        status=ApplicationStatus.COMPLETED,
        action_results=(),
        affected_stable_note_ids=(),
        operational=OperationalEvidence(
            stages=(
                OperationalStage("planner", OperationalOutcome.COMPLETED),
                OperationalStage("writer", OperationalOutcome.SKIPPED),
            )
        ),
    )

    replaced = composition._replace_planner_provider_calls(result, calls)

    assert replaced.operational.stages[0].provider_calls == calls
    assert replaced.operational.stages[1].provider_calls == ()
    assert composition._replace_planner_provider_calls(result, ()) is result


def test_runtime_entrypoint_passes_environment_transport_settings(monkeypatch) -> None:
    """The process entrypoint passes explicit host and port settings to the adapter."""
    calls: list[tuple[str, int]] = []
    runtime = object()
    monkeypatch.setenv("ODYSSEY_RUNTIME_HOST", "172.18.0.1")
    monkeypatch.setenv("ODYSSEY_RUNTIME_PORT", "18765")
    monkeypatch.setattr(runtime_main, "build_runtime_from_environment", lambda: runtime)
    monkeypatch.setattr(
        runtime_main, "serve", lambda received, host, port: calls.append((host, port))
    )

    runtime_main.main()

    assert calls == [("172.18.0.1", 18765)]


def _test_server(runtime: RuntimeComposition):
    """Start one local-only HTTP server using the production request handler."""
    from http.server import ThreadingHTTPServer

    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler_for(runtime))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def test_runtime_prefers_incremental_refresh_for_changed_ids() -> None:
    affected = []
    rebuilt = []
    runtime = RuntimeComposition(
        core_execute=lambda request, request_id: _result(),
        refresh_indexes=lambda: rebuilt.append(True),
        refresh_affected_indexes=lambda ids: affected.append(tuple(ids)),
    )
    assert runtime.execute("remember this").request_id == "request-test"
    assert affected == [("note-test",)]
    assert not rebuilt


def test_welcome_server_initialization_is_localized_idempotent_and_actor_scoped(tmp_path):
    from odyssey_core.identity_boundary import OdysseyUser
    from odyssey_runtime.athena_welcome import ATHENA_WELCOME_ID, ATHENA_WELCOME_MESSAGES

    actor = AuthenticatedActorContext(OdysseyUser.new().stable_user_id)
    other = AuthenticatedActorContext(OdysseyUser.new().stable_user_id)
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=lambda *a: None,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    result = runtime.list_conversations_with_welcome("es", actor)
    assert result["open_welcome"] is True
    assert len(result["conversations"]) == 1
    assert runtime.list_conversations_with_welcome("fr", actor)["open_welcome"] is False
    store = LocalConversationStore(resolver.resolve(actor.stable_user_id), ATHENA_WELCOME_ID)
    turns = store.load_main_page()["turns"]
    assert [turn["text"] for turn in turns] == list(ATHENA_WELCOME_MESSAGES["es"])
    assert all(t["role"] == "assistant" and t["speaker_id"] == "athena_guide" for t in turns)
    assert runtime.list_conversations_with_welcome("fr", other)["open_welcome"] is True
    assert (
        LocalConversationStore(
            resolver.resolve(other.stable_user_id), ATHENA_WELCOME_ID
        ).load_main_page()["turns"][0]["text"]
        == ATHENA_WELCOME_MESSAGES["fr"][0]
    )
    runtime.archive_conversation(ATHENA_WELCOME_ID, actor)
    assert runtime.list_conversations_with_welcome("es", actor) == {
        "conversations": [],
        "open_welcome": False,
    }


def test_existing_legacy_welcome_refreshes_without_rebinding_request_ids(tmp_path):
    from odyssey_core.identity_boundary import OdysseyUser
    from odyssey_runtime.athena_welcome import (
        ATHENA_WELCOME_ID,
        ATHENA_WELCOME_LEGACY_MESSAGES,
        ATHENA_WELCOME_MESSAGES,
    )

    actor = AuthenticatedActorContext(OdysseyUser.new().stable_user_id)
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=lambda *a: None,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    root = resolver.resolve(actor.stable_user_id)
    LocalConversationStore.ensure_welcome(
        root,
        conversation_id=ATHENA_WELCOME_ID,
        language="es",
        messages=ATHENA_WELCOME_LEGACY_MESSAGES,
        now="2026-12-14T08:00:00+00:00",
        workspace=runtime.queue_workspace,
    )
    store = LocalConversationStore(root, ATHENA_WELCOME_ID)
    before = store.load_main_page()["turns"]
    result = runtime.list_conversations_with_welcome("es", actor, allow_existing_account=True)
    after = store.load_main_page()["turns"]
    assert result["open_welcome"] is False
    assert len(result["conversations"]) == 1
    assert after[:4] == before
    assert [turn["text"] for turn in after[4:]] == list(ATHENA_WELCOME_MESSAGES["es"])
    assert len({turn["request_id"] for turn in after}) == 9
    runtime.list_conversations_with_welcome("fr", actor, allow_existing_account=True)
    assert store.load_main_page()["turns"] == after
    runtime.archive_conversation(ATHENA_WELCOME_ID, actor)
    assert (
        runtime.list_conversations_with_welcome("es", actor, allow_existing_account=True)[
            "conversations"
        ]
        == []
    )
    assert store.load_main_page()["turns"] == after


def test_empty_legacy_main_does_not_prevent_first_welcome(tmp_path):
    from odyssey_core.identity_boundary import OdysseyUser
    from odyssey_runtime.athena_welcome import ATHENA_WELCOME_ID, ATHENA_WELCOME_MESSAGES

    actor = AuthenticatedActorContext(OdysseyUser.new().stable_user_id)
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=lambda *a: None,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    before = runtime.main_conversation(actor)
    assert before["turns"] == []
    result = runtime.list_conversations_with_welcome("ca", actor)
    assert result["open_welcome"] is True
    assert {row["conversation_id"] for row in result["conversations"]} == {
        "main",
        ATHENA_WELCOME_ID,
    }
    store = LocalConversationStore(resolver.resolve(actor.stable_user_id), ATHENA_WELCOME_ID)
    assert [turn["text"] for turn in store.load_main_page()["turns"]] == list(
        ATHENA_WELCOME_MESSAGES["ca"]
    )
    assert runtime.main_conversation(actor) == before
    assert runtime.list_conversations_with_welcome("fr", actor)["open_welcome"] is False
    assert len(store.load_main_page()["turns"]) == 5


def test_welcome_resumes_interrupted_creation_in_original_language(tmp_path):
    from odyssey_core.identity_boundary import OdysseyUser
    from odyssey_runtime.athena_welcome import ATHENA_WELCOME_ID, ATHENA_WELCOME_MESSAGES

    actor = AuthenticatedActorContext(OdysseyUser.new().stable_user_id)
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=lambda *a: None,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    root = resolver.resolve(actor.stable_user_id)
    store = LocalConversationStore(root, ATHENA_WELCOME_ID)
    store.append_turn(
        request_id=f"{ATHENA_WELCOME_ID}-01",
        role="assistant",
        text=ATHENA_WELCOME_MESSAGES["ca"][0],
        status="completed",
        speaker_id="athena_guide",
        created_at="2026-12-14T08:00:00+00:00",
    )
    assert runtime.list_conversations_with_welcome("en", actor)["open_welcome"] is True
    assert [t["text"] for t in store.load_main_page()["turns"]] == list(
        ATHENA_WELCOME_MESSAGES["ca"]
    )
    assert runtime.list_conversations_with_welcome("en", actor)["open_welcome"] is False


def test_welcome_does_not_initialize_actor_with_archived_existing_history(tmp_path):
    from odyssey_core.identity_boundary import OdysseyUser

    actor = AuthenticatedActorContext(OdysseyUser.new().stable_user_id)
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=lambda *a: None,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    runtime.create_conversation(actor, conversation_id="old-thread")
    runtime.archive_conversation("old-thread", actor)
    assert runtime.list_conversations_with_welcome("es", actor) == {
        "conversations": [],
        "open_welcome": False,
    }


def test_dev_opt_in_welcomes_existing_actor_without_opening_or_touching_other_actor(tmp_path):
    from odyssey_core.identity_boundary import OdysseyUser
    from odyssey_runtime.athena_welcome import ATHENA_WELCOME_ID, ATHENA_WELCOME_MESSAGES

    actor = AuthenticatedActorContext(OdysseyUser.new().stable_user_id)
    other = AuthenticatedActorContext(OdysseyUser.new().stable_user_id)
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=lambda *a: None,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    runtime.create_conversation(actor, conversation_id="existing-thread")
    first = runtime.list_conversations_with_welcome("en", actor, allow_existing_account=True)
    assert first["open_welcome"] is False
    assert {row["conversation_id"] for row in first["conversations"]} == {
        "existing-thread",
        ATHENA_WELCOME_ID,
    }
    store = LocalConversationStore(resolver.resolve(actor.stable_user_id), ATHENA_WELCOME_ID)
    assert [turn["text"] for turn in store.load_main_page()["turns"]] == list(
        ATHENA_WELCOME_MESSAGES["en"]
    )
    assert (
        len(
            runtime.list_conversations_with_welcome("fr", actor, allow_existing_account=True)[
                "conversations"
            ]
        )
        == 2
    )
    reloaded_runtime = RuntimeComposition(
        core_execute=lambda *a: None,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    reloaded = reloaded_runtime.list_conversations_with_welcome(
        "fr", actor, allow_existing_account=True
    )
    assert reloaded["open_welcome"] is False
    assert len(reloaded["conversations"]) == 2
    assert len(store.load_main_page()["turns"]) == 5
    assert runtime.list_conversations_with_welcome("fr", other)["open_welcome"] is True

    runtime.archive_conversation(ATHENA_WELCOME_ID, actor)
    archived = runtime.list_conversations_with_welcome("es", actor, allow_existing_account=True)
    assert archived["open_welcome"] is False
    assert all(row["conversation_id"] != ATHENA_WELCOME_ID for row in archived["conversations"])


def test_existing_account_welcome_opt_in_requires_authenticated_actor(tmp_path):
    runtime = RuntimeComposition(
        core_execute=lambda *a: None,
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )
    with pytest.raises(ValueError, match="trusted DEV actor"):
        runtime.list_conversations_with_welcome(
            "en",
            external_principal=ExternalPrincipal("issuer", "subject"),
            allow_existing_account=True,
        )


def test_http_welcome_list_contract_resumes_without_browser_turn_writes(tmp_path):
    actor = OdysseyUser.new()
    runtime = RuntimeComposition(
        core_execute=lambda *a: None,
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )
    server = _test_server(runtime)
    try:
        conn = HTTPConnection("127.0.0.1", server.server_port)
        payload = {
            "authenticated_actor": {"stable_user_id": actor.stable_user_id},
            "welcome_language": "en",
        }
        conn.request("POST", "/conversation/list", body=json.dumps(payload))
        res = conn.getresponse()
        assert res.status == 200
        data = json.loads(res.read())
        assert data["open_welcome"] is True
        assert data["conversations"][0]["response_count"] == 5
        conn.request("POST", "/conversation/list", body=json.dumps(payload))
        res = conn.getresponse()
        assert res.status == 200
        assert json.loads(res.read())["open_welcome"] is False
        conn.close()
    finally:
        server.shutdown()
        server.server_close()


def test_http_existing_account_welcome_is_opt_in_and_does_not_auto_open(tmp_path):
    actor = OdysseyUser.new()
    runtime = RuntimeComposition(
        core_execute=lambda *a: None,
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )
    runtime.create_conversation(
        AuthenticatedActorContext(actor.stable_user_id), conversation_id="prior-thread"
    )
    server = _test_server(runtime)
    try:
        conn = HTTPConnection("127.0.0.1", server.server_port)
        payload = {
            "authenticated_actor": {"stable_user_id": actor.stable_user_id},
            "welcome_language": "en",
            "allow_existing_account_welcome": True,
        }
        conn.request("POST", "/conversation/list", body=json.dumps(payload))
        res = conn.getresponse()
        assert res.status == 200
        data = json.loads(res.read())
        assert data["open_welcome"] is False
        assert {row["conversation_id"] for row in data["conversations"]} == {
            "prior-thread",
            "athena-welcome-v1",
        }
        conn.request("POST", "/conversation/list", body=json.dumps(payload))
        res = conn.getresponse()
        assert res.status == 200
        reloaded = json.loads(res.read())
        welcome = next(
            row
            for row in reloaded["conversations"]
            if row["conversation_id"] == "athena-welcome-v1"
        )
        assert welcome["turn_count"] == 5
        assert reloaded["open_welcome"] is False
        conn.close()
    finally:
        server.shutdown()
        server.server_close()


def test_index_refresh_shows_the_path_that_ran_without_vault_details() -> None:
    """Timed refresh substeps name the path and a fixed reason code, never a vault path."""
    from odyssey_core.observability import OperationalOutcome, OperationalSpan
    from odyssey_runtime.composition import _index_refresh_error_code

    spans = (
        OperationalSpan(
            "semantic.incremental",
            OperationalOutcome.FAILED,
            1.0,
            2.0,
            "SemanticIndexError:source_drift",
        ),
        OperationalSpan("semantic.rebuild", OperationalOutcome.COMPLETED, 3.0, 4.0),
    )
    runtime = RuntimeComposition(
        core_execute=lambda request, request_id: _result(),
        refresh_indexes=lambda: None,
        refresh_affected_indexes=lambda ids: spans,
    )
    stage = runtime.execute("remember this").operational.stages[-1]
    assert stage.name == "index_refresh" and stage.substeps == spans
    legacy = RuntimeComposition(
        core_execute=lambda request, request_id: _result(),
        refresh_indexes=lambda: None,
        refresh_affected_indexes=lambda ids: None,
    )
    assert legacy.execute("remember this").operational.stages[-1].substeps == ()
    leaked = ValueError("Cannot safely index invalid note: people/Private Name.md")
    assert _index_refresh_error_code(leaked) == "ValueError:invalid_note"
    drift = RuntimeError("Incremental refresh detected unrelated source drift")
    assert _index_refresh_error_code(drift) == "RuntimeError:source_drift"
    assert _index_refresh_error_code(OSError("disk")) == "OSError:other"


def test_index_refresh_resources_are_metrics_beside_unchanged_substeps() -> None:
    """Resource counts travel as one metrics decision; the substeps and result stay as before."""
    from odyssey_core.observability import OperationalDecision, OperationalOutcome, OperationalSpan
    from odyssey_runtime.composition import _process_memory_kb, _thread_count
    from odyssey_runtime.serialization import operational_to_response

    spans = (OperationalSpan("context.incremental", OperationalOutcome.COMPLETED, 0.0, 5.0),)
    resources = OperationalDecision(
        stage="index_refresh",
        decision="resources",
        outcome="measured",
        counts=(("context.incremental.cpu_ms", 4), ("context.incremental.major_faults", 0)),
    )
    runtime = RuntimeComposition(
        core_execute=lambda request, request_id: _result(),
        refresh_indexes=lambda: None,
        refresh_affected_indexes=lambda ids: (*spans, resources),
    )
    result = runtime.execute("remember this")
    plain = RuntimeComposition(
        core_execute=lambda request, request_id: _result(),
        refresh_indexes=lambda: None,
        refresh_affected_indexes=lambda ids: spans,
    ).execute("remember this")
    assert result.operational.stages[-1].substeps == spans
    assert result.operational.decisions == (*plain.operational.decisions, resources)
    assert result.status == plain.status
    assert result.affected_stable_note_ids == plain.affected_stable_note_ids
    payload = operational_to_response(result.operational)
    assert payload["decisions"][-1]["counts"] == {
        "context.incremental.cpu_ms": 4,
        "context.incremental.major_faults": 0,
    }
    assert _thread_count() >= 1
    memory = _process_memory_kb()
    assert set(memory) <= {"rss_kb", "swap_kb"}
    assert all(isinstance(value, int) and value >= 0 for value in memory.values())


def test_http_boundary_forwards_an_explicit_agent_only_with_a_safe_id_in_a_conversation() -> None:
    """«@Name» (22/12/2026): ``addressed_agent`` reaches the runtime; malformed ones never do."""
    seen: list[dict[str, object]] = []

    class Recording:
        def execute_product(self, request, request_id, conversation_id, actor, principal, **kw):
            seen.append({"request": request, "conversation_id": conversation_id, **kw})
            if kw.get("addressed_agent") == "gaia":
                raise conversation_agents.AddressedAgentError("not addressable")
            return {"request_id": request_id, "status": "completed"}

    server = _test_server(Recording())
    try:

        def post(body: dict[str, object]) -> int:
            connection = HTTPConnection("127.0.0.1", server.server_port)
            connection.request(
                "POST",
                "/execute",
                body=json.dumps(body),
                headers={"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            response.read()
            return response.status

        base = {"request": "hola", "request_id": "r1", "conversation_id": "thread-a"}
        assert post({**base, "addressed_agent": "athena_guide"}) == 200
        assert post(base) == 200
        assert post({**base, "addressed_agent": "a b"}) == 400
        assert post({**base, "addressed_agent": None}) == 400
        assert post({"request": "hola", "request_id": "r2", "addressed_agent": "hefesto"}) == 400
        assert post({**base, "addressed_agent": "gaia"}) == 400
        assert seen[:2] == [
            {"request": "hola", "conversation_id": "thread-a", "addressed_agent": "athena_guide"},
            {"request": "hola", "conversation_id": "thread-a"},
        ]
        assert len(seen) == 3  # only the refused «gaia» reached the runtime besides the two
    finally:
        server.shutdown()
        server.server_close()
