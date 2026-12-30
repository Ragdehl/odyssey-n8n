"""Regression tests for persistent-runtime time and execution-safety boundaries."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from threading import Event, Thread
from types import SimpleNamespace

import pytest

from odyssey_core.application import (
    ActionResult,
    ActionStatus,
    ApplicationResult,
    ApplicationStatus,
    UnitResult,
    UnitStatus,
)
from odyssey_core.context import ContextFilter
from odyssey_core.conversations import MAIN_CONVERSATION_ID
from odyssey_core.direct_note_mutations import DirectNoteMutationError
from odyssey_core.git_history import GitHistoryResult, HistoryStatus
from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore
from odyssey_core.note_queries import (
    Backlink,
    BacklinkPage,
    NoteBodyBlock,
    NoteBodySegment,
    NoteCapabilities,
    NoteDetail,
    NoteLink,
    NotePage,
    NotesQueryError,
    NoteSummary,
)
from odyssey_core.note_result_snapshots import affected_notes_snapshot
from odyssey_core.observability import (
    OperationalEvidence,
    OperationalOutcome,
    OperationalStage,
    ProviderCallEvidence,
)
from odyssey_core.operation_queue import OperationQueue
from odyssey_core.request_planning import RequestPlan, RetrieveAction, SelectionCriteria
from odyssey_runtime import composition
from odyssey_runtime import server as runtime_server
from odyssey_runtime.composition import (
    RuntimeComposition,
    _current_time,
    _path_env,
    _positive_int_env,
)
from odyssey_runtime.delivery_results import LocalDeliveryResultStore

USER_A = "11111111-1111-4111-8111-111111111111"
USER_B = "22222222-2222-4222-8222-222222222222"
MAPPED_USER = "33333333-3333-4333-8333-333333333333"


def _result() -> ApplicationResult:
    """Return a completed non-mutating result for runtime wiring tests."""
    return ApplicationResult(
        request_id="request-runtime-safety",
        status=ApplicationStatus.COMPLETED,
        action_results=(),
        affected_stable_note_ids=(),
        history=GitHistoryResult.disabled(),
    )


def _mutation_result(request_id: str) -> ApplicationResult:
    """Return completed mutation evidence suitable for durable delivery replay."""
    return ApplicationResult(
        request_id=request_id,
        status=ApplicationStatus.COMPLETED,
        action_results=(),
        affected_stable_note_ids=("note-1",),
        history=GitHistoryResult.disabled(),
    )


def test_completed_mutation_result_replays_across_runtime_restart(tmp_path: Path) -> None:
    """A lost response is recoverable without another Core/planner/mutation pass."""
    resolver = ConversationRootResolver(tmp_path / "state")
    actor = AuthenticatedActorContext(USER_A)
    calls: list[str] = []

    def execute(request, request_id, authenticated_actor, conversation_id):
        calls.append(request_id)
        return _mutation_result(request_id)

    first = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    original = first.execute_product("remember synthetic fact", "delivery-1", "main", actor)

    restarted = RuntimeComposition(
        core_execute=lambda *args: (_ for _ in ()).throw(AssertionError("must replay")),
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    replay = restarted.execute_product("remember synthetic fact", "delivery-1", "main", actor)

    assert calls == ["delivery-1"]
    assert replay["delivery_replayed"] is True
    assert {key: value for key, value in replay.items() if key != "delivery_replayed"} == original
    turns = LocalConversationStore(resolver.resolve(USER_A)).load_main_page()["turns"]
    assert [(turn["request_id"], turn["role"]) for turn in turns] == [("delivery-1", "user")]


def test_identity_presentation_uses_only_authenticated_actor_binding() -> None:
    """SELF is an outbound typed-ID decoration and is absent for anonymous/name-only data."""

    class Binding:
        def __init__(self) -> None:
            self.calls: list[str] = []

        def resolve(self, actor_id: str) -> SimpleNamespace:
            self.calls.append(actor_id)
            return SimpleNamespace(person_note_id="self-note")

    binding = Binding()
    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: None,
        self_binding_repository=binding,
    )
    payload = {
        "items": [
            {"id": "self-note", "name": "Ana", "type": "person"},
            {"id": "other", "name": "Usuario", "type": "person"},
        ],
        "segments": [
            {"text": "Ana", "target_id": "self-note", "target_type": "person"},
            {"text": "Ana", "target_id": "other", "target_type": "person"},
        ],
    }

    anonymous = runtime.project_identity_presentation(payload)
    assert all("identity_role" not in item for item in anonymous["items"])
    assert binding.calls == []

    authenticated = runtime.project_identity_presentation(
        payload, AuthenticatedActorContext(USER_A)
    )
    assert authenticated["items"][0]["identity_role"] == "self"
    assert "identity_role" not in authenticated["items"][1]
    assert authenticated["segments"][0]["identity_role"] == "self"
    assert "identity_role" not in authenticated["segments"][1]
    assert binding.calls == [USER_A]


def test_journey_activity_and_located_note_result_survive_reload_and_same_id_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Durable result recovery keeps the same Journey and note locators without re-executing Core."""
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_WRITE_PIPELINE", "sequential")
    monkeypatch.setenv("ODYSSEY_ACTOR", "odyssey-dev")
    resolver = ConversationRootResolver(tmp_path / "state")
    actor = AuthenticatedActorContext(USER_A)
    request_id = "journey-durable"
    calls: list[str] = []
    snapshot = affected_notes_snapshot(
        ("synthetic-note",),
        "2026-12-09T10:00:00Z",
        (
            {
                "note_id": "synthetic-note",
                "name": "Synthetic note",
                "type": "person",
                "facts": ["Synthetic fact."],
                "fact_occurrences": [{"locator": "journey-durable:0", "text": "Synthetic fact."}],
            },
        ),
    ).to_payload()
    result = ApplicationResult(
        request_id,
        ApplicationStatus.COMPLETED,
        (),
        (),
        note_result_snapshot=snapshot,
        operational=OperationalEvidence(
            stages=(
                OperationalStage(
                    "planner",
                    OperationalOutcome.COMPLETED,
                    provider_calls=(ProviderCallEvidence("orfeo", OperationalOutcome.COMPLETED),),
                ),
            ),
            diagnostic_trace={
                "stages": [
                    {
                        "stage": "orfeo",
                        "outcome": "completed",
                        "evidence": {
                            "output": {
                                "units": [{"fact": "Synthetic fact.", "instructions": ""}],
                                "explanation": "One synthetic factual unit was observed.",
                            }
                        },
                    }
                ],
                "adapter": {
                    "provider_calls": [
                        {
                            "name": "nova_facts",
                            "outcome": "completed",
                            "parsed_output": {
                                "fact": {"text": "Synthetic fact."},
                                "explanation": "The synthetic wording is retained.",
                            },
                        }
                    ]
                },
            },
        ),
    )

    def execute(*_args, **_kwargs):
        calls.append(request_id)
        return result

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    delivered = runtime.execute_product("Synthetic request", request_id, "thread-synthetic", actor)
    detail = {
        "request_id": request_id,
        "operational": {
            "total_duration_ms": delivered["operational"]["total_duration_ms"],
            # The n8n conversation route projects stage metadata through safeDetailStage;
            # this test is specifically about durable Journey activity and note locators.
            "stages": [],
            "activity": delivered["operational"]["activity"],
        },
    }
    runtime.append_conversation_turn(
        "thread-synthetic",
        request_id,
        "assistant",
        "Synthetic result.",
        "completed",
        detail,
        delivered["note_result_snapshot"],
        actor,
    )

    restarted = RuntimeComposition(
        core_execute=lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("must replay")),
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    replay = restarted.execute_product("Synthetic request", request_id, "thread-synthetic", actor)
    page = restarted.load_conversation("thread-synthetic", actor)
    assistant = next(turn for turn in page["turns"] if turn["role"] == "assistant")

    assert calls == [request_id]
    assert replay["delivery_replayed"] is True
    assert replay["operational"]["activity"] == delivered["operational"]["activity"]
    assert (
        assistant["request_detail"]["operational"]["activity"]
        == delivered["operational"]["activity"]
    )
    assert assistant["note_result_snapshot"]["notes"][0]["fact_occurrences"] == [
        {"locator": "journey-durable:0", "text": "Synthetic fact."}
    ]


def test_duplicate_delivery_waits_for_original_and_executes_core_once(tmp_path: Path) -> None:
    """A retry arriving while the original runs receives its result without duplicate mutation."""
    entered = Event()
    release = Event()
    calls: list[str] = []
    responses: list[dict[str, object]] = []
    resolver = ConversationRootResolver(tmp_path / "state")
    actor = AuthenticatedActorContext(USER_A)

    def execute(request, request_id, authenticated_actor, conversation_id):
        calls.append(request_id)
        entered.set()
        assert release.wait(2)
        return _mutation_result(request_id)

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )

    first = Thread(
        target=lambda: responses.append(
            runtime.execute_product("remember synthetic fact", "delivery-1", "main", actor)
        )
    )
    retry = Thread(
        target=lambda: responses.append(
            runtime.execute_product("remember synthetic fact", "delivery-1", "main", actor)
        )
    )
    first.start()
    assert entered.wait(2)
    retry.start()
    release.set()
    first.join(2)
    retry.join(2)

    assert calls == ["delivery-1"]
    assert len(responses) == 2
    assert sum(response.get("delivery_replayed") is True for response in responses) == 1


def test_failure_before_result_allows_same_id_retry(tmp_path: Path) -> None:
    """A pre-result failure records no completion and permits one later safe attempt."""
    attempts = 0
    resolver = ConversationRootResolver(tmp_path / "state")

    def execute(request, request_id, authenticated_actor, conversation_id):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise RuntimeError("synthetic pre-commit failure")
        return _mutation_result(request_id)

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    actor = AuthenticatedActorContext(USER_A)

    with pytest.raises(RuntimeError, match="pre-commit"):
        runtime.execute_product("remember synthetic fact", "delivery-1", "main", actor)
    result = runtime.execute_product("remember synthetic fact", "delivery-1", "main", actor)

    assert attempts == 2
    assert result["request_id"] == "delivery-1"


def test_failed_core_result_can_retry_same_id_without_any_effect(tmp_path: Path) -> None:
    """A safe failed result leaves no completion record and retry still has zero effects."""
    resolver = ConversationRootResolver(tmp_path / "state")
    actor = AuthenticatedActorContext(USER_A)
    calls: list[str] = []

    def fail_safely(request, request_id, authenticated_actor, conversation_id):
        calls.append(request_id)
        return ApplicationResult(
            request_id=request_id,
            status=ApplicationStatus.FAILED,
            action_results=(),
            affected_stable_note_ids=(),
            planning_error="TimeoutError",
            history=GitHistoryResult.disabled(),
        )

    runtime = RuntimeComposition(
        core_execute=fail_safely,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    first = runtime.execute_product("synthetic request", "delivery-failed", "main", actor)
    replay = runtime.execute_product("synthetic request", "delivery-failed", "main", actor)

    assert calls == ["delivery-failed", "delivery-failed"]
    assert first["status"] == replay["status"] == "failed"
    assert replay.get("delivery_replayed") is not True
    turns = LocalConversationStore(resolver.resolve(USER_A)).load_main_page()["turns"]
    assert [(turn["request_id"], turn["role"]) for turn in turns] == [("delivery-failed", "user")]


def test_provider_attempt_result_replays_without_rebilling(tmp_path: Path) -> None:
    """A terminal provider-backed failure is immutable for its delivery ID."""
    resolver = ConversationRootResolver(tmp_path / "state")
    actor = AuthenticatedActorContext(USER_A)
    calls: list[str] = []

    def fail_after_provider(request, request_id, authenticated_actor, conversation_id=None):
        calls.append(request_id)
        return ApplicationResult(
            request_id=request_id,
            status=ApplicationStatus.FAILED,
            action_results=(),
            affected_stable_note_ids=(),
            planning_error="RequestPlanningError",
            history=GitHistoryResult.disabled(),
            operational=OperationalEvidence(
                stages=(
                    OperationalStage(
                        "planner",
                        OperationalOutcome.FAILED,
                        provider_calls=(
                            ProviderCallEvidence("planner", OperationalOutcome.FAILED),
                        ),
                        error_category="RequestPlanningError",
                    ),
                )
            ),
        )

    runtime = RuntimeComposition(
        core_execute=fail_after_provider,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    first = runtime.execute_product("synthetic request", "delivery-provider-failed", "main", actor)
    replay = runtime.execute_product("synthetic request", "delivery-provider-failed", "main", actor)

    assert calls == ["delivery-provider-failed"]
    assert replay["delivery_replayed"] is True
    assert first["operational"]["request_id"] == "delivery-provider-failed"
    stage = first["operational"]["stages"][0]
    assert stage["request_id"] == "delivery-provider-failed"
    assert stage["error_category"] == "RequestPlanningError"
    assert stage["provider_calls"][0]["request_id"] == "delivery-provider-failed"


def test_provider_attempt_result_replays_without_conversation_id(tmp_path: Path) -> None:
    """A transport without a conversation field still gets durable request-ID replay."""
    resolver = ConversationRootResolver(tmp_path / "state")
    actor = AuthenticatedActorContext(USER_A)
    calls: list[str] = []

    def fail_after_provider(request, request_id, authenticated_actor, conversation_id=None):
        calls.append(request_id)
        return ApplicationResult(
            request_id=request_id,
            status=ApplicationStatus.FAILED,
            action_results=(),
            affected_stable_note_ids=(),
            planning_error="RequestPlanningError",
            history=GitHistoryResult.disabled(),
            operational=OperationalEvidence(
                stages=(
                    OperationalStage(
                        "planner",
                        OperationalOutcome.FAILED,
                        provider_calls=(
                            ProviderCallEvidence("planner", OperationalOutcome.FAILED),
                        ),
                        error_category="RequestPlanningError",
                    ),
                )
            ),
        )

    runtime = RuntimeComposition(
        core_execute=fail_after_provider,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    first = runtime.execute_product("synthetic request", "delivery-no-conversation", None, actor)
    replay = runtime.execute_product("synthetic request", "delivery-no-conversation", None, actor)

    assert calls == ["delivery-no-conversation"]
    assert replay["delivery_replayed"] is True
    assert first["request_id"] == replay["request_id"] == "delivery-no-conversation"


def test_persistent_runtime_refreshes_planner_clock_for_each_request(
    monkeypatch, tmp_path: Path
) -> None:
    """Relative-date planning must not keep the process-start timestamp forever."""
    schema_path = tmp_path / "schema.json"
    schema_path.write_text('{"fields": {}}', encoding="utf-8")
    monkeypatch.setenv("ODYSSEY_SCHEMA_PATH", str(schema_path))
    monkeypatch.setenv("ODYSSEY_PENDING_ROOT", str(tmp_path / "pending"))
    monkeypatch.setenv("ODYSSEY_RUNTIME_ROOT", str(tmp_path / "runtime"))
    monkeypatch.setenv("ODYSSEY_VAULT_ROOT", str(tmp_path / "vault"))
    monkeypatch.setenv("ODYSSEY_EMBEDDING_CACHE", str(tmp_path / "embeddings"))

    class FakeIndex:
        def attach_progress(self, reader, declared):  # read-only SQL progress
            self.progress = (reader, declared)

        """Provide a no-op rebuildable index."""

        def __init__(self, path):
            self.path = path

        def rebuild(self, repository, schema, embedder):
            return None

    planner_contexts: list[dict[str, str]] = []

    class FakePlanner:
        """Record the current-context snapshot used for each request."""

        @classmethod
        def from_environment(cls, schema, context):
            planner_contexts.append(dict(context))
            return cls()

    clocks = iter(
        [
            {
                "date": "2026-09-02",
                "time": "23:59:59",
                "timezone": "Europe/Paris",
                "timestamp": "2026-09-02T23:59:59+02:00",
            },
            {
                "date": "2026-09-03",
                "time": "00:00:01",
                "timezone": "Europe/Paris",
                "timestamp": "2026-09-03T00:00:01+02:00",
            },
        ]
    )
    persistence_times: list[str] = []
    request_ids: list[str] = []

    monkeypatch.setattr(composition, "VaultRepository", lambda root: ("repository", root))
    monkeypatch.setattr(composition, "FastEmbedTextEmbedder", lambda **kwargs: kwargs)
    monkeypatch.setattr(composition, "ContextIndex", FakeIndex)
    monkeypatch.setattr(composition, "SemanticEntityIndex", FakeIndex)
    monkeypatch.setattr(composition, "OpenAIRequestPlanner", FakePlanner)
    monkeypatch.setattr(composition, "OpenAIContextualReasoner", lambda *args, **kwargs: "reasoner")
    monkeypatch.setattr(composition, "OpenAILunaWriter", lambda: "writer")
    monkeypatch.setattr(composition, "OpenAILunaFactSelector", lambda: "selector")
    monkeypatch.setattr(composition, "PendingWorkRepository", lambda root: ("pending", root))
    monkeypatch.setattr(composition, "GitHistoryRecorder", lambda root: ("history", root))
    monkeypatch.setattr(composition, "_current_time", lambda: next(clocks))

    def fake_execute_request(request, **kwargs):
        persistence_times.append(kwargs["now"])
        request_ids.append(kwargs["request_id_factory"]())
        return _result()

    monkeypatch.setattr(composition, "execute_request", fake_execute_request)

    runtime = composition.build_runtime_from_environment()
    runtime.execute("¿Qué pasa hoy?", "delivery-1")
    runtime.execute("¿Qué pasa hoy?", "delivery-2")

    assert [context["date"] for context in planner_contexts] == ["2026-09-02", "2026-09-03"]
    assert persistence_times == ["2026-09-02T23:59:59+02:00", "2026-09-03T00:00:01+02:00"]
    assert request_ids == ["delivery-1", "delivery-2"]


def test_runtime_server_uses_concurrent_http_execution(monkeypatch) -> None:
    """The adapter keeps reads responsive while composition serializes product writes."""
    calls: list[tuple[str, int]] = []

    class FakeHTTPServer:
        """Record the production server choice without opening a socket."""

        def __init__(self, address, handler):
            calls.append(address)
            self.handler = handler

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, traceback):
            return False

        def serve_forever(self):
            return None

    monkeypatch.setattr(runtime_server, "ThreadingHTTPServer", FakeHTTPServer)
    runtime = RuntimeComposition(
        core_execute=lambda request, request_id: _result(), refresh_indexes=lambda: None
    )

    runtime_server.serve(runtime, host="127.0.0.1", port=18765)

    assert calls == [("127.0.0.1", 18765)]


def test_runtime_builds_note_set_snapshot_from_the_canonical_notes_service() -> None:
    """A validated note-set request uses Notes ordering and does not need an answerer seam."""
    selection = SelectionCriteria(
        entity=None,
        query="personas en Toulouse",
        type="person",
        filters=(ContextFilter("tags", "contains", "people"),),
        link_scope=None,
    )
    source = ApplicationResult(
        request_id="notes-request",
        status=ApplicationStatus.COMPLETED,
        action_results=(),
        affected_stable_note_ids=(),
        presentation_intent="note_set",
        note_set_selection=selection,
    )
    calls: list[dict[str, object]] = []

    class Notes:
        def query(self, **kwargs):
            calls.append(kwargs)
            return NotePage(
                mode="intelligent",
                sort="relevance",
                ranking_version="ui2-feed-v1",
                as_of="2026-09-19T10:00:00+00:00",
                applied_filters=(),
                items=(
                    NoteSummary(
                        "a", "Ada", "person", (), "2026-01-01T00:00:00Z", "2026-09-01T00:00:00Z", {}
                    ),
                    NoteSummary(
                        "b",
                        "Beto",
                        "person",
                        (),
                        "2026-01-01T00:00:00Z",
                        "2026-09-02T00:00:00Z",
                        {},
                    ),
                ),
                total=2,
                next_cursor=None,
            )

    runtime = RuntimeComposition(
        core_execute=lambda *args: source,
        refresh_indexes=lambda: None,
        notes_service=Notes(),
        notes_embedder=object(),
    )
    result = runtime.execute("Muéstrame las personas de Toulouse", "notes-request")

    assert result.note_result_snapshot is not None
    assert result.note_result_snapshot["note_ids"] == ["a", "b"]
    assert result.note_result_snapshot["filters"] == [
        {"field": "tags", "op": "contains", "value": "people"},
        {"field": "type", "op": "eq", "value": "person"},
    ]
    assert len(calls) == 1
    assert calls[0]["mode"] == "intelligent"


def test_runtime_builds_exact_affected_note_snapshot_without_a_notes_query() -> None:
    """A mutation set is derived only from Core action evidence, never a fresh search."""
    source = ApplicationResult(
        request_id="write-request",
        status=ApplicationStatus.COMPLETED,
        action_results=(),
        affected_stable_note_ids=("first", "second", "first", "third"),
    )

    class Notes:
        def query(self, **kwargs):
            raise AssertionError("affected-note membership must not query Notes")

    runtime = RuntimeComposition(
        core_execute=lambda *args: source,
        refresh_indexes=lambda: None,
        notes_service=Notes(),
    )
    result = runtime.execute("Guarda esto", "write-request")

    assert result.note_result_snapshot == {
        "version": 2,
        "kind": "affected_notes",
        "executed_at": result.note_result_snapshot["executed_at"],
        "note_ids": ["first", "second", "third"],
        "total": 3,
        "truncated": False,
    }


def test_runtime_answer_intent_does_not_execute_an_extra_notes_query() -> None:
    """Normal Chat answers retain their existing request path without Notes side effects."""
    calls: list[object] = []

    class Notes:
        def query(self, **kwargs):
            calls.append(kwargs)
            raise AssertionError("answer intent must not query Notes")

    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: None,
        notes_service=Notes(),
        notes_embedder=object(),
    )
    assert runtime.execute("¿Dónde trabaja Marta?", "answer-request").note_result_snapshot is None
    assert calls == []


def test_runtime_answer_and_note_set_attaches_membership_without_altering_answer_evidence() -> None:
    """An answer-plus-set request retains its normal Core result while adding a Notes snapshot."""
    selection = SelectionCriteria(None, "Airbus", None, (), None)
    source = ApplicationResult(
        request_id="answer-and-set",
        status=ApplicationStatus.COMPLETED,
        action_results=(),
        affected_stable_note_ids=(),
        presentation_intent="answer_and_note_set",
        note_set_selection=selection,
    )

    class Notes:
        def query(self, **kwargs):
            return NotePage(
                "intelligent",
                "relevance",
                "ui2-feed-v1",
                "2026-09-19T10:00:00+00:00",
                (),
                (
                    NoteSummary(
                        "airbus",
                        "Airbus",
                        "project",
                        (),
                        "2026-01-01T00:00:00Z",
                        "2026-09-01T00:00:00Z",
                        {},
                    ),
                ),
                1,
                None,
            )

    result = RuntimeComposition(
        core_execute=lambda *args: source,
        refresh_indexes=lambda: None,
        notes_service=Notes(),
        notes_embedder=object(),
    ).execute("Explica Airbus y muestra las notas", "answer-and-set")

    assert result is not source
    assert result.presentation_intent == "answer_and_note_set"
    assert result.note_result_snapshot is not None
    assert result.note_result_snapshot["note_ids"] == ["airbus"]


def test_runtime_notes_operations_project_only_typed_core_evidence() -> None:
    """The runtime forwards typed Notes operations without adding filter/ranking semantics."""
    summary = NoteSummary(
        "ada", "Ada", "person", ("people",), "2026-01-01T00:00:00Z", "2026-09-01T00:00:00Z", {}
    )
    page = NotePage(
        "feed", "relevance", "ui2-feed-v1", "2026-09-19T00:00:00Z", (), (summary,), 1, None
    )

    class Notes:
        def capabilities(self):
            return NoteCapabilities(({"id": "person", "name": "Person"},), ())

        def query(self, **kwargs):
            assert kwargs["mode"] == "feed"
            return page

        def detail(self, note_id):
            assert note_id == "ada"
            return NoteDetail(
                summary,
                "Current canonical body.",
                (
                    NoteBodyBlock(
                        "list_item",
                        (
                            NoteBodySegment("Con "),
                            NoteBodySegment("Ada", "ada", "person"),
                            NoteBodySegment("."),
                        ),
                        "request-1:0",
                        True,
                    ),
                    NoteBodyBlock("paragraph", (NoteBodySegment("Current canonical body."),)),
                ),
                (NoteLink("ada", "Ada", "person", "Ada", 1),),
            )

        def backlinks(self, note_id, **kwargs):
            assert note_id == "ada"
            return BacklinkPage("ada", (Backlink(summary, 1, (), False),), 1, None)

    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(), refresh_indexes=lambda: None, notes_service=Notes()
    )
    assert runtime.notes("capabilities", {})["kind"] == "capabilities"
    single = runtime.notes("query", {"mode": "feed"})
    assert single["items"][0]["id"] == "ada"
    batch = runtime.notes("query_batch", {"queries": [{"mode": "feed"}, {"mode": "feed"}]})
    assert batch == {"kind": "page_batch", "pages": [single, single]}
    for invalid in ({"queries": []}, {"queries": [{"mode": "feed"}], "extra": 1}, {"queries": [1]}):
        try:
            runtime.notes("query_batch", invalid)
        except ValueError:
            pass
        else:
            raise AssertionError(f"accepted invalid batch {invalid}")
    detail = runtime.notes("detail", {"note_id": "ada"})
    assert detail["body"] == "Current canonical body."
    assert detail["body_blocks"] == [
        {
            "kind": "list_item",
            "fact_locator": "request-1:0",
            "deletable": True,
            "segments": [
                {"text": "Con "},
                {"text": "Ada", "target_id": "ada", "target_type": "person"},
                {"text": "."},
            ],
        },
        {"kind": "paragraph", "segments": [{"text": "Current canonical body."}]},
    ]
    assert detail["mutation"] == {"revision": 1, "source_hash": "0" * 64}
    assert detail["links"][0]["target_id"] == "ada"
    assert runtime.notes("backlinks", {"note_id": "ada"})["items"][0]["source"]["id"] == "ada"
    with pytest.raises(ValueError, match="unsupported"):
        runtime.notes("unknown", {})


@pytest.mark.parametrize("incremental", [False, True])
def test_runtime_notes_mutations_validate_dispatch_and_refresh_only_after_success(
    incremental,
) -> None:
    """Validate bounded delete payloads and refresh indexes only after Core confirms mutation."""
    mutation_calls: list[tuple[str, dict[str, object]]] = []
    refreshes: list[str] = []
    actor_calls: list[tuple[object, object]] = []

    class MutationService:
        def delete_fact(self, **kwargs):
            mutation_calls.append(("delete_fact", kwargs))
            return SimpleNamespace(
                operation="fact_deleted",
                note_id="ada",
                history=GitHistoryResult.disabled(),
            )

        def delete_note(self, **kwargs):
            mutation_calls.append(("delete_note", kwargs))
            return SimpleNamespace(
                operation="note_deleted",
                note_id="ada",
                history=GitHistoryResult(HistoryStatus.COMMITTED, commit_sha="a" * 40),
            )

        def edit_metadata(self, **kwargs):
            mutation_calls.append(("edit_metadata", kwargs))
            return SimpleNamespace(
                operation="metadata_updated",
                note_id="ada",
                history=GitHistoryResult(HistoryStatus.COMMITTED, commit_sha="b" * 40),
            )

    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: refreshes.append("refresh"),
        refresh_affected_indexes=(lambda ids: refreshes.extend(ids)) if incremental else None,
        notes_service=object(),
        direct_notes_mutations=MutationService(),
        notes_mutation_actor=lambda actor, principal: (
            actor_calls.append((actor, principal)) or "test"
        ),
    )
    fact_payload = {
        "note_id": "ada",
        "fact_locator": "request-1:0",
        "expected_revision": 3,
        "expected_source_hash": "a" * 64,
        "request_id": "notes-fact",
    }
    note_payload = {
        "note_id": "ada",
        "expected_revision": 3,
        "expected_source_hash": "a" * 64,
        "request_id": "notes-note",
    }
    metadata_payload = {
        "note_id": "ada",
        "changes": {"name": "Ada Byron", "birth_date": "1815-12-11"},
        "expected_revision": 3,
        "expected_source_hash": "a" * 64,
        "request_id": "notes-metadata",
    }

    fact_result = runtime.notes("delete_fact", fact_payload)
    note_result = runtime.notes("delete_note", note_payload)
    metadata_result = runtime.notes("edit_metadata", metadata_payload)

    assert fact_result == {
        "kind": "mutation",
        "operation": "fact_deleted",
        "note_id": "ada",
        "history": {"status": "DISABLED"},
    }
    assert note_result["operation"] == "note_deleted"
    assert note_result["history"] == {"status": "COMMITTED"}
    assert metadata_result["operation"] == "metadata_updated"
    assert [kind for kind, _ in mutation_calls] == ["delete_fact", "delete_note", "edit_metadata"]
    assert mutation_calls[0][1]["fact_locator"] == "request-1:0"
    assert mutation_calls[2][1]["changes"] == metadata_payload["changes"]
    assert refreshes == (
        ["ada", "ada", "ada"] if incremental else ["refresh", "refresh", "refresh"]
    )
    assert actor_calls == [(None, None), (None, None), (None, None)]


@pytest.mark.parametrize(
    ("operation", "payload"),
    [
        (
            "delete_fact",
            {
                "note_id": "ada",
                "fact_locator": "x",
                "expected_revision": 1,
                "expected_source_hash": "a" * 64,
            },
        ),
        (
            "delete_fact",
            {
                "note_id": "ada",
                "fact_locator": "x",
                "expected_revision": 1,
                "expected_source_hash": "a" * 64,
                "request_id": "r",
                "extra": True,
            },
        ),
        (
            "delete_fact",
            {
                "note_id": "ada",
                "fact_locator": None,
                "expected_revision": 1,
                "expected_source_hash": "a" * 64,
                "request_id": "r",
            },
        ),
        (
            "delete_note",
            {
                "note_id": "ada",
                "expected_revision": 1,
                "expected_source_hash": "a" * 64,
                "request_id": "r",
                "fact_locator": "x",
            },
        ),
        (
            "delete_note",
            {"note_id": "ada", "expected_revision": 1, "expected_source_hash": "a" * 64},
        ),
        (
            "delete_note",
            {
                "note_id": "ada",
                "expected_revision": 1,
                "expected_source_hash": "a" * 64,
                "request_id": "",
            },
        ),
        (
            "delete_note",
            {
                "note_id": "ada",
                "expected_revision": 1,
                "expected_source_hash": "a" * 64,
                "request_id": 7,
            },
        ),
    ],
)
def test_runtime_notes_mutations_reject_malformed_payloads_before_refresh(
    operation, payload
) -> None:
    """Reject invalid mutation shapes and missing correlation before calling Core or refreshing."""
    called: list[str] = []
    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: called.append("refresh"),
        direct_notes_mutations=object(),
        notes_mutation_actor=lambda *args: "test",
    )

    with pytest.raises(ValueError):
        runtime.notes(operation, payload)

    assert called == []


@pytest.mark.parametrize(
    ("mutation_service", "actor_factory"),
    [(None, lambda *args: "test"), (object(), None)],
)
def test_runtime_notes_mutations_fail_when_service_or_actor_mapping_is_unavailable(
    mutation_service, actor_factory
) -> None:
    """Require both the existing Core mutation service and trusted actor mapping seam."""
    refreshed: list[bool] = []
    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: refreshed.append(True),
        notes_service=object(),
        direct_notes_mutations=mutation_service,
        notes_mutation_actor=actor_factory,
    )

    with pytest.raises(ValueError, match="unavailable"):
        runtime.notes(
            "delete_note",
            {
                "note_id": "ada",
                "expected_revision": 1,
                "expected_source_hash": "a" * 64,
                "request_id": "r",
            },
        )

    assert refreshed == []


def test_runtime_notes_propagates_core_mutation_error_without_refresh() -> None:
    """Preserve bounded mutation conflicts for HTTP mapping and never refresh failed writes."""
    refreshed: list[bool] = []

    class MutationService:
        def delete_note(self, **kwargs):
            raise DirectNoteMutationError("INCOMING_REFERENCES")

    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: refreshed.append(True),
        notes_service=object(),
        direct_notes_mutations=MutationService(),
        notes_mutation_actor=lambda *args: "test",
    )

    with pytest.raises(DirectNoteMutationError, match="INCOMING_REFERENCES"):
        runtime.notes(
            "delete_note",
            {
                "note_id": "ada",
                "expected_revision": 1,
                "expected_source_hash": "a" * 64,
                "request_id": "r",
            },
        )

    assert refreshed == []


def test_runtime_intelligent_notes_rejects_invalid_transport_without_replanning() -> None:
    """The runtime allows the explicit intelligent operation only through its injected Core seam."""
    calls: list[tuple[str, object]] = []
    summary = NoteSummary(
        "ada", "Ada", "person", (), "2026-01-01T00:00:00Z", "2026-09-01T00:00:00Z", {}
    )

    def intelligent(query, filters):
        calls.append((query, filters))
        return NotePage(
            "intelligent",
            "relevance",
            "ui2-feed-v1",
            "2026-09-19T00:00:00Z",
            (),
            (summary,),
            1,
            None,
        )

    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: None,
        notes_service=object(),
        intelligent_notes_execute=intelligent,
    )
    assert runtime.notes("intelligent", {"query": "Ada", "filters": []})["mode"] == "intelligent"
    assert calls == [("Ada", [])]
    with pytest.raises(NotesQueryError, match="do not re-plan"):
        runtime.notes("intelligent", {"query": "Ada", "filters": [], "cursor": "forbidden"})


def test_atlas_reference_search_is_manual_read_only_and_returns_grounded_ids() -> None:
    calls = []
    summaries = {
        "candidate": NoteSummary(
            "candidate",
            "Ada Lovelace",
            "person",
            ("mathematician",),
            "2026-01-01T00:00:00Z",
            "2026-09-01T00:00:00Z",
            {},
        ),
    }

    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: None,
        notes_service=SimpleNamespace(
            detail=lambda note_id: SimpleNamespace(note=summaries[note_id])
        ),
        atlas_reference_candidates=lambda query, mention, fact, actor: (
            calls.append((query, mention, fact, actor)) or ["candidate", "missing", "source"]
        ),
    )
    response = runtime.notes(
        "reference_atlas_search",
        {
            "note_id": "source",
            "mention": "my old colleague",
            "query": "Ada",
            "fact": "I worked with Ada on the proof.",
        },
    )

    assert response["kind"] == "reference_candidates"
    assert [item["id"] for item in response["items"]] == ["candidate"]
    assert calls == [
        ("Ada", "my old colleague", "I worked with Ada on the proof.", "odyssey-runtime")
    ]
    with pytest.raises(ValueError, match="payload is invalid"):
        runtime.notes(
            "reference_atlas_search",
            {
                "note_id": "source",
                "mention": "Ada",
                "query": "Ada",
                "fact": "x",
                "write": True,
            },
        )


def test_intelligent_notes_uses_the_injected_planner_and_surfaces_deduplicated_filters(
    monkeypatch, tmp_path: Path
) -> None:
    """Keep the explicit Notes action on the one validated planner and Core query path."""
    captured: list[dict[str, object]] = []

    class FakeIndex:
        def attach_progress(self, reader, declared):  # read-only SQL progress
            self.progress = (reader, declared)

        """Accept the derived-index build seam without touching a provider."""

        def __init__(self, *args, **kwargs):
            del kwargs
            self.path = Path(args[0])

        def rebuild(self, *args, **kwargs):
            del args, kwargs

    class FakePlanner:
        """Return one safe planner-backed direct retrieval for the explicit Notes action."""

        @classmethod
        def from_environment(cls, schema, clock):
            del schema, clock
            return cls()

        def plan(self, query):
            assert query == "personas relacionadas con Toulouse"
            return RequestPlan(
                (
                    RetrieveAction(
                        SelectionCriteria(
                            None,
                            "Toulouse",
                            "person",
                            (ContextFilter("type", "eq", "person"),),
                            None,
                        )
                    ),
                ),
                (),
            )

    class FakeNotes:
        """Record only the Core query selected after the validated plan."""

        def __init__(self, *args, **kwargs):
            del args, kwargs

        def query(self, **kwargs):
            captured.append(kwargs)
            return NotePage(
                "intelligent",
                "relevance",
                "ui2-feed-v1",
                "2026-09-21T10:00:00Z",
                (ContextFilter("type", "eq", "person"),),
                (),
                0,
                None,
            )

    monkeypatch.setenv("ODYSSEY_VAULT_ROOT", str(tmp_path / "vault"))
    monkeypatch.setenv("ODYSSEY_RUNTIME_ROOT", str(tmp_path / "runtime"))
    monkeypatch.setenv("ODYSSEY_PENDING_ROOT", str(tmp_path / "pending"))
    monkeypatch.setenv("ODYSSEY_STATE_ROOT", str(tmp_path / "state"))
    (tmp_path / "state").mkdir()
    monkeypatch.setattr(composition, "VaultRepository", lambda root: ("vault", root))
    monkeypatch.setattr(composition, "FastEmbedTextEmbedder", lambda **kwargs: object())
    monkeypatch.setattr(composition, "ContextIndex", FakeIndex)
    monkeypatch.setattr(composition, "SemanticEntityIndex", FakeIndex)
    monkeypatch.setattr(composition, "NotesQueryService", FakeNotes)
    monkeypatch.setattr(composition, "OpenAIRequestPlanner", FakePlanner)
    monkeypatch.setattr(composition, "OpenAIContextualReasoner", lambda *args, **kwargs: object())
    monkeypatch.setattr(composition, "OpenAILunaWriter", lambda: object())
    monkeypatch.setattr(composition, "OpenAILunaFactSelector", lambda: object())
    monkeypatch.setattr(composition, "PendingWorkRepository", lambda root: object())
    monkeypatch.setattr(composition, "GitHistoryRecorder", lambda root: object())

    runtime = composition.build_runtime_from_environment()
    result = runtime.notes(
        "intelligent",
        {
            "query": "personas relacionadas con Toulouse",
            "filters": [{"field": "type", "op": "eq", "value": "person"}],
        },
    )

    assert result["kind"] == "page"
    assert len(captured) == 1
    assert captured[0]["mode"] == "intelligent"
    assert captured[0]["query"] == "Toulouse"
    assert captured[0]["filters"] == ({"field": "type", "op": "eq", "value": "person"},)


def test_runtime_server_rejects_invalid_port() -> None:
    """Transport configuration fails before attempting a socket bind."""
    with pytest.raises(ValueError, match="between 1 and 65535"):
        runtime_server.serve(object(), port=0)


def test_runtime_configuration_helpers_fail_closed_and_read_timezone(
    monkeypatch, tmp_path: Path
) -> None:
    """Runtime configuration rejects empty/invalid values and exposes explicit clock context."""
    monkeypatch.setenv("TEST_PATH", "   ")
    with pytest.raises(ValueError, match="must not be empty"):
        _path_env("TEST_PATH", str(tmp_path))

    monkeypatch.setenv("TEST_INT", "not-an-int")
    with pytest.raises(ValueError, match="must be a positive integer"):
        _positive_int_env("TEST_INT", "4")
    monkeypatch.setenv("TEST_INT", "0")
    with pytest.raises(ValueError, match="must be a positive integer"):
        _positive_int_env("TEST_INT", "4")

    monkeypatch.setenv("TZ", "Europe/Paris")
    current = _current_time()
    assert set(current) == {"date", "time", "timezone", "timestamp"}
    assert current["timezone"] == "Europe/Paris"

    monkeypatch.setenv("TZ", "Not/AZone")
    with pytest.raises(ValueError, match="valid IANA timezone"):
        _current_time()


def test_runtime_clock_can_be_fixed_only_for_guarded_synthetic_execution(monkeypatch) -> None:
    """The same injected instant drives planner and persistence time in synthetic E2E."""
    monkeypatch.setenv("TZ", "Europe/Paris")
    monkeypatch.setenv("ODYSSEY_TEST_CLOCK_NOW", "2026-11-14T12:00:00+01:00")
    monkeypatch.delenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", raising=False)
    with pytest.raises(ValueError, match="requires explicit synthetic mode"):
        _current_time()

    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    assert _current_time() == {
        "date": "2026-11-14",
        "time": "12:00:00",
        "timezone": "Europe/Paris",
        "timestamp": "2026-11-14T12:00:00+01:00",
    }

    monkeypatch.setenv("ODYSSEY_TEST_CLOCK_NOW", "2026-11-14T12:00:00")
    with pytest.raises(ValueError, match="timezone-aware ISO timestamp"):
        _current_time()


def test_runtime_main_conversation_is_actor_scoped_and_has_recent_context(tmp_path: Path) -> None:
    """The product main conversation is durable, actor-scoped, and safely windowed."""
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    actor = AuthenticatedActorContext(USER_A)

    created = runtime.main_conversation(authenticated_actor=actor)
    conversation_id = str(created["conversation_id"])
    runtime.append_conversation_turn(
        conversation_id,
        "req-1",
        "user",
        "Hablamos de Marta",
        authenticated_actor=actor,
    )
    runtime.append_conversation_turn(
        conversation_id,
        "req-1",
        "assistant",
        "Marta vive en Lyon",
        status="completed",
        authenticated_actor=actor,
    )

    loaded = runtime.load_conversation(conversation_id, authenticated_actor=actor)
    context = runtime.recent_conversation_context(conversation_id, authenticated_actor=actor)

    assert conversation_id == MAIN_CONVERSATION_ID
    assert loaded["conversation_id"] == conversation_id
    assert "actor_id" not in loaded
    assert context == [
        {"role": "user", "text": "Hablamos de Marta"},
        {"role": "assistant", "text": "Marta vive en Lyon", "speaker": "Odyssey"},
    ]
    other = AuthenticatedActorContext(USER_B)
    assert runtime.main_conversation(authenticated_actor=other)["turns"] == []


def test_conversation_load_recovers_exact_delivery_even_when_assistant_turn_exists(
    tmp_path: Path,
) -> None:
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    actor = AuthenticatedActorContext(USER_A)
    conversation_id = "thread-synthetic"
    request_id = "req-exact"
    request_text = "Guardar dato sintético"
    runtime.append_conversation_turn(
        conversation_id, request_id, "user", request_text, authenticated_actor=actor
    )
    runtime.append_conversation_turn(
        conversation_id,
        request_id,
        "assistant",
        "Confirmado",
        status="completed",
        authenticated_actor=actor,
    )
    saved = {
        "request_id": request_id,
        "status": "completed",
        "product_outcome": "ANSWER",
        "actions": [{"units": [{"status": "succeeded", "stable_note_id": "synthetic"}]}],
        "message": "Confirmación exacta",
    }
    store = LocalDeliveryResultStore(resolver.resolve(USER_A) / "delivery-results")
    store.save(
        request_id, store.fingerprint(request_text, conversation_id), saved, "2026-12-12T10:00:00Z"
    )

    ordinary = runtime.load_conversation(conversation_id, authenticated_actor=actor)
    recovered = runtime.load_conversation(
        conversation_id, authenticated_actor=actor, request_id=request_id
    )
    user_turn = next(turn for turn in recovered["turns"] if turn["role"] == "user")
    assert "delivery_result" not in next(
        turn for turn in ordinary["turns"] if turn["role"] == "user"
    )
    assert user_turn["delivery_result"] == saved
    assert any(
        turn["role"] == "assistant" and turn["text"] == "Confirmado" for turn in recovered["turns"]
    )


def test_runtime_execute_forwards_conversation(tmp_path: Path) -> None:
    """Conversation execution persists the visible user turn before forwarding to Core."""
    resolver = ConversationRootResolver(tmp_path / "state")
    calls: list[tuple[object, ...]] = []

    def execute(*args):
        calls.append(args)
        return _result()

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    actor = AuthenticatedActorContext(USER_A)

    runtime.execute(
        "¿Dónde vive?",
        request_id="req-1",
        conversation_id=MAIN_CONVERSATION_ID,
        authenticated_actor=actor,
    )

    assert calls == [("¿Dónde vive?", "req-1", actor, MAIN_CONVERSATION_ID)]
    loaded = LocalConversationStore(resolver.resolve(USER_A)).load_main_page()
    turns = [(turn["request_id"], turn["role"], turn["text"]) for turn in loaded["turns"]]
    assert turns == [("req-1", "user", "¿Dónde vive?")]


def test_runtime_conversation_dependencies_fail_closed(tmp_path: Path) -> None:
    """Missing conversation and identity dependencies are explicit failures."""
    actor = AuthenticatedActorContext(USER_A)
    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: None,
    )

    with pytest.raises(ValueError, match="conversation root resolver is unavailable"):
        runtime.execute(
            "hola",
            conversation_id="conv-1",
            authenticated_actor=actor,
        )
    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )
    with pytest.raises(ValueError, match="mutually exclusive"):
        runtime.execute("hola", authenticated_actor=actor, external_principal=object())
    with pytest.raises(ValueError, match="external principal mapping"):
        runtime.execute("hola", external_principal=object())
    with pytest.raises(ValueError, match="conversation root resolver"):
        RuntimeComposition(
            core_execute=lambda *args: _result(), refresh_indexes=lambda: None
        ).main_conversation()


def test_feed_projects_durable_queue_state_for_latest_unanswered_turn(tmp_path: Path) -> None:
    resolver = ConversationRootResolver(tmp_path / "state")
    queue = OperationQueue(tmp_path / "queue.sqlite")
    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
        operation_queue=queue,
        queue_workspace="synthetic-vault",
    )
    conversation_id = runtime.create_conversation(
        authenticated_actor=AuthenticatedActorContext(USER_A)
    )["conversation_id"]
    request_id = "feed-in-flight"
    message = "Una solicitud sintética todavía en cola"
    runtime.append_conversation_turn(
        conversation_id,
        request_id,
        "user",
        message,
        authenticated_actor=AuthenticatedActorContext(USER_A),
    )
    queue_id = hashlib.sha256(
        json.dumps([USER_A, request_id], ensure_ascii=False).encode()
    ).hexdigest()
    queue.receive(
        "synthetic-vault",
        queue_id,
        message,
        "fingerprint",
        receipt={"request_id": request_id, "actor": USER_A},
    )

    listed = runtime.list_conversations(authenticated_actor=AuthenticatedActorContext(USER_A))
    item = next(row for row in listed if row["conversation_id"] == conversation_id)
    assert item["initial_message"] == message
    assert item["status"] == "queued"
    assert "_pending_request" not in item
    assert runtime.list_conversations(authenticated_actor=AuthenticatedActorContext(USER_B)) == []


def test_runtime_snapshot_carries_only_materialized_facts_per_affected_note() -> None:
    runtime = RuntimeComposition(core_execute=lambda *args: _result(), refresh_indexes=lambda: None)
    result = ApplicationResult(
        "req-effects",
        ApplicationStatus.COMPLETED,
        (
            ActionResult(
                0,
                "write",
                ActionStatus.COMPLETED,
                unit_results=(
                    UnitResult(
                        0,
                        UnitStatus.SUCCEEDED,
                        operation="UPDATED",
                        stable_note_id="ana",
                        persisted_note_name="Ana",
                        persisted_note_type="person",
                        persisted_facts=("Ana vive en Lisboa.",),
                        persisted_fact_locators=("req-effects:0",),
                    ),
                ),
            ),
        ),
        ("ana",),
    )

    attached = runtime._attach_note_result_snapshot(result)
    assert attached.note_result_snapshot["version"] == 3
    assert attached.note_result_snapshot["notes"] == [
        {
            "note_id": "ana",
            "name": "Ana",
            "type": "person",
            "facts": ["Ana vive en Lisboa."],
            "fact_occurrences": [{"locator": "req-effects:0", "text": "Ana vive en Lisboa."}],
            "change": "updated",
        }
    ]


def test_a_reminder_note_written_with_a_fact_is_one_more_card_in_the_thread() -> None:
    """Reminders as notes (24/12): the thread shows the reminder note beside the fact's note."""
    runtime = RuntimeComposition(core_execute=lambda *args: _result(), refresh_indexes=lambda: None)
    write = ActionResult(
        0,
        "write",
        ActionStatus.COMPLETED,
        unit_results=(
            UnitResult(
                0,
                UnitStatus.SUCCEEDED,
                operation="UPDATED",
                stable_note_id="ana",
                persisted_note_name="Ana",
                persisted_note_type="person",
                persisted_facts=("Ana vive en Lisboa.",),
                persisted_fact_locators=("req-r:0",),
            ),
        ),
    )
    reminder = ActionResult(
        1,
        "reminder",
        ActionStatus.COMPLETED,
        apolo={
            "source": "reminders",
            "reminder": {
                "id": "rem-1",
                "text": "Llamar a Ana",
                "revision": 1,
                "note_path": "reminders/rem-1.md",
            },
        },
    )
    result = ApplicationResult(
        "req-r", ApplicationStatus.COMPLETED, (write, reminder), ("ana", "rem-1")
    )
    notes = runtime._attach_note_result_snapshot(result).note_result_snapshot
    assert notes["version"] == 3
    assert [(n["note_id"], n["type"], n.get("change")) for n in notes["notes"]] == [
        ("ana", "person", "updated"),
        ("rem-1", "reminder", "created"),
    ]


def test_runtime_external_principal_maps_actor(tmp_path: Path) -> None:
    """External principals resolve to the stable internal actor before state access."""
    resolver = ConversationRootResolver(tmp_path / "state")
    marker = object()

    class MappingRepository:
        def resolve_existing(self, principal):
            assert principal is marker
            return AuthenticatedActorContext(MAPPED_USER)

    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: None,
        identity_mapping_repository=MappingRepository(),
        conversation_root_resolver=resolver,
    )

    loaded = runtime.main_conversation(external_principal=marker)
    assert loaded["conversation_id"] == MAIN_CONVERSATION_ID
    assert LocalConversationStore(resolver.resolve(MAPPED_USER)).load_main_page()["turns"] == []


def test_runtime_supports_actor_scoped_thread_operations(tmp_path: Path) -> None:
    """Create, page, append, and list independent durable conversation threads."""
    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )
    first = runtime.create_conversation(authenticated_actor=AuthenticatedActorContext(USER_A))
    second = runtime.create_conversation(authenticated_actor=AuthenticatedActorContext(USER_A))
    first_id = first["conversation_id"]
    second_id = second["conversation_id"]
    assert first_id != second_id
    runtime.append_conversation_turn(
        first_id,
        "req-first",
        "user",
        "first thread",
        authenticated_actor=AuthenticatedActorContext(USER_A),
    )
    runtime.append_conversation_turn(
        second_id,
        "req-second",
        "user",
        "second thread",
        authenticated_actor=AuthenticatedActorContext(USER_A),
    )
    assert runtime.recent_conversation_context(
        first_id, authenticated_actor=AuthenticatedActorContext(USER_A)
    ) == [{"role": "user", "text": "first thread"}]
    assert (
        runtime.load_conversation(first_id, authenticated_actor=AuthenticatedActorContext(USER_A))[
            "turns"
        ][0]["text"]
        == "first thread"
    )
    assert {
        item["conversation_id"]
        for item in runtime.list_conversations(
            authenticated_actor=AuthenticatedActorContext(USER_A)
        )
    } == {first_id, second_id}
    assert runtime.list_conversations(authenticated_actor=AuthenticatedActorContext(USER_B)) == []
    with pytest.raises(ValueError, match="mutually exclusive"):
        runtime.main_conversation(
            authenticated_actor=AuthenticatedActorContext(USER_A), external_principal=object()
        )
    with pytest.raises(ValueError, match="external principal mapping"):
        runtime.main_conversation(external_principal=object())


def test_runtime_execute_forwards_anonymous_thread(tmp_path: Path) -> None:
    """Execution preserves the thread ID and persists its user turn independently."""
    calls: list[tuple[object, ...]] = []

    def execute(*args):
        calls.append(args)
        return _result()

    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    runtime.execute("text", conversation_id="thread-safe")
    assert calls[0][0] == "text"
    assert isinstance(calls[0][1], str)
    assert calls[0][2:] == (None, "thread-safe")
    persisted = LocalConversationStore(
        resolver.resolve("odyssey-runtime"), "thread-safe"
    ).load_main_page()
    assert persisted["turns"][0]["text"] == "text"


def test_runtime_anchor_fact_span_calls_core_once_and_refreshes_the_owner_note() -> None:
    """Route one explicit span anchor with exactly one mode; refresh only the edited note."""
    calls: list[tuple[str, dict]] = []

    class Mutations:
        def anchor_fact_span(self, **kwargs):
            calls.append(("anchor", kwargs))
            return SimpleNamespace(
                operation="reference_updated",
                note_id=kwargs["note_id"],
                history=SimpleNamespace(status=SimpleNamespace(value="recorded")),
            )

    runtime = RuntimeComposition(
        core_execute=lambda *args: _result(),
        refresh_indexes=lambda: calls.append(("refresh_all", {})),
        refresh_affected_indexes=lambda ids: calls.append(("refresh", {"ids": tuple(ids)})),
        notes_service=object(),
        direct_notes_mutations=Mutations(),
        notes_mutation_actor=lambda *args: "test",
    )
    payload = {
        "note_id": "ada",
        "fact_locator": "r:0",
        "mention": "su familia",
        "target_ids": ["grace", "bob"],
        "expected_revision": 1,
        "expected_source_hash": "a" * 64,
        "request_id": "anchor-1",
    }
    assert runtime.notes("anchor_fact_span", payload)["operation"] == "reference_updated"
    assert [name for name, _ in calls] == ["anchor", "refresh"]
    assert calls[0][1]["target_ids"] == ["grace", "bob"] and calls[0][1]["pending"] is False
    assert calls[1][1] == {"ids": ("ada",)}
    for bad in ({}, {"pending": True}, {"reference_index": 0}):
        broken = {**payload, **bad}
        if not bad:
            broken.pop("target_ids")
        with pytest.raises(ValueError):
            runtime.notes("anchor_fact_span", broken)
    assert len(calls) == 2
