"""Exercise the durable product queue through the real runtime boundary in process."""

from __future__ import annotations

import hashlib
import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock
from uuid import uuid4

import pytest

from odyssey_core.application import (
    ActionResult,
    ActionStatus,
    ApplicationResult,
    ApplicationStatus,
)
from odyssey_core.clarification import LocalClarificationStore
from odyssey_core.context import ContextIndex, ContextItem, ContextPackage
from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore
from odyssey_core.operation_queue import OperationQueue, QueuedOperation
from odyssey_core.pending_work import PendingWorkRepository
from odyssey_core.request_planning import KnowledgeUnit, RequestPlan, SelectionCriteria, WriteAction
from odyssey_core.storage import VaultRepository
from odyssey_runtime.composition import RuntimeComposition, _current_time
from odyssey_runtime.delivery_results import LocalDeliveryResultStore
from tests.core.test_context import KeywordEmbedder, note, write_note
from tests.core.test_write_pipeline import Stages
from tests.runtime.test_runtime_process_safety import USER_A, USER_B


def _decision(message, *operations):
    return {
        "message": message,
        "decision": {
            "units": [{"fact": None, "instructions": [message]} for _ in operations],
            "operations": [
                {"unit_index": i, "operation": op, "depends_on": [], "requires_prior_result": False}
                for i, op in enumerate(operations)
            ],
            "explanation": "test preparation",
        },
    }


def _qid(actor, request_id):
    return hashlib.sha256(json.dumps([actor, request_id], ensure_ascii=False).encode()).hexdigest()


def test_runtime_concurrent_preparation_fifo_and_duplicate_delivery(tmp_path):
    first_preparing, second_prepared, refresh_started, release_refresh = (Event() for _ in range(4))

    class ObservedQueue(OperationQueue):
        def prepare(self, workspace, request_id, operations, **kwargs):
            super().prepare(workspace, request_id, operations, **kwargs)
            if request_id == _qid(USER_B, "same-id"):
                second_prepared.set()

    queue = ObservedQueue(tmp_path / "queue.sqlite3")
    resolver = ConversationRootResolver(tmp_path / "state")
    ordered = []
    contexts = {}

    def prepare(receipt):
        message = receipt["message"]
        contexts[message] = receipt["conversation_context"]
        if message == "first":
            first_preparing.set()
            assert second_prepared.wait(5)
        elif message == "second":
            assert first_preparing.wait(5)
        return _decision(message, "WRITE" if message == "first" else "READ"), {"message": message}

    def execute(message, request_id, actor, conversation_id, *, prepared_execution, before_effect):
        ordered.append((message, actor.stable_user_id, request_id))
        assert prepared_execution[0]["message"] == message
        return ApplicationResult(
            request_id, ApplicationStatus.COMPLETED, (), ("n1",) if message == "first" else ()
        )

    def refresh(ids):
        assert ids == ("n1",)
        refresh_started.set()
        assert release_refresh.wait(5)

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        refresh_affected_indexes=refresh,
        conversation_root_resolver=resolver,
        operation_queue=queue,
        prepare_queued=prepare,
    )
    with ThreadPoolExecutor(max_workers=3) as pool:
        f1 = pool.submit(
            runtime.execute_product, "first", "same-id", "main", AuthenticatedActorContext(USER_A)
        )
        assert first_preparing.wait(5)
        f2 = pool.submit(
            runtime.execute_product, "second", "same-id", "main", AuthenticatedActorContext(USER_B)
        )
        assert refresh_started.wait(5)
        retry = pool.submit(
            runtime.execute_product, "first", "same-id", "main", AuthenticatedActorContext(USER_A)
        )
        assert [(a, b) for a, b, _ in ordered] == [("first", USER_A)]
        assert queue.status("vault", _qid(USER_B, "same-id"))["status"] == "prepared"
        release_refresh.set()
        r1, r2, rr = f1.result(10), f2.result(10), retry.result(10)
    assert [(a, b) for a, b, _ in ordered] == [("first", USER_A), ("second", USER_B)]
    assert len({c for _, _, c in ordered}) == 2
    assert contexts == {"first": [], "second": []}
    assert r1["request_id"] == rr["request_id"] == r2["request_id"] == "same-id"
    assert sum(r.get("delivery_replayed") is True for r in (r1, rr)) == 1
    assert r2["queue_operations"][0]["status"] == "completed"
    for actor, message in [(USER_A, "first"), (USER_B, "second")]:
        turns = LocalConversationStore(resolver.resolve(actor)).load_main_page()["turns"]
        assert [turn["text"] for turn in turns] == [message]


@pytest.mark.parametrize("parallelism", [2, 4, 8, 10, 20])
def test_shared_runtime_preparation_levels_and_serial_execution(tmp_path, parallelism):
    """Measure queue preparation concurrency separately from the write execution lock."""
    all_preparing = Event()
    release_preparation = Event()
    active_lock = Lock()
    active_preparations = 0
    maximum_preparations = 0
    active_executions = 0
    maximum_executions = 0
    preparation_durations = []

    def prepare(receipt):
        nonlocal active_preparations, maximum_preparations
        started = time.perf_counter()
        with active_lock:
            active_preparations += 1
            maximum_preparations = max(maximum_preparations, active_preparations)
            if active_preparations == parallelism:
                all_preparing.set()
        if not release_preparation.wait(10):
            raise TimeoutError("preparation measurement was not released")
        with active_lock:
            active_preparations -= 1
            preparation_durations.append((time.perf_counter() - started) * 1000)
        return _decision(receipt["message"], "WRITE"), {}

    def execute(message, request_id, *_args, prepared_execution, before_effect):
        nonlocal active_executions, maximum_executions
        with active_lock:
            active_executions += 1
            maximum_executions = max(maximum_executions, active_executions)
        time.sleep(0.005)
        with active_lock:
            active_executions -= 1
        return ApplicationResult(request_id, ApplicationStatus.COMPLETED, (), ())

    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
        operation_queue=OperationQueue(tmp_path / "queue.sqlite3"),
        prepare_queued=prepare,
        preparation_parallelism=parallelism,
    )
    actors = [AuthenticatedActorContext(str(uuid4())) for _ in range(parallelism)]
    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=parallelism) as pool:
        futures = [
            pool.submit(runtime.execute_product, f"request-{i}", f"id-{i}", None, actor)
            for i, actor in enumerate(actors)
        ]
        try:
            assert all_preparing.wait(10), "configured preparation concurrency was not reached"
            assert maximum_preparations == parallelism
        finally:
            release_preparation.set()
        responses = [future.result(timeout=20) for future in futures]
    wall_ms = (time.perf_counter() - started) * 1000
    assert len(responses) == parallelism
    assert all(response["status"] == "completed" for response in responses)
    assert maximum_executions == 1
    assert len(preparation_durations) == parallelism
    queue_waits = [
        response["operational"].get("queue_wait_duration_ms")
        for response in responses
        if isinstance(response.get("operational", {}).get("queue_wait_duration_ms"), (int, float))
    ]
    print(
        f"shared-runtime synthetic measurement: requests={parallelism}, "
        f"max_preparations={maximum_preparations}, max_executions={maximum_executions}, "
        f"wall_ms={wall_ms:.1f}, prep_ms_max={max(preparation_durations):.1f}, "
        f"queue_wait_ms_max={max(queue_waits, default=0):.1f}"
    )


def test_queued_write_clarification_returns_reply_to_normal_planner(tmp_path):
    schema = json.loads(
        (Path(__file__).resolve().parents[2] / "config/note-schema.json").read_text()
    )
    vault = tmp_path / "vault"
    vault.mkdir()
    for note_id, city in (("marta-1", "Lyon"), ("marta-2", "Madrid")):
        write_note(
            vault,
            f"people/{note_id}.md",
            note(note_id, "person", f"Vive en {city}.", name=f"Marta de {city}"),
        )
    repository = VaultRepository(vault)
    plan = RequestPlan(
        (
            WriteAction(
                (
                    KnowledgeUnit(
                        SelectionCriteria("Marta", "Marta", "person", (), None),
                        "record",
                        (),
                        (),
                        ("Marta visitó Lyon.",),
                        (),
                    ),
                )
            ),
        ),
        (),
    )
    options = (
        {
            "id": "marta-1",
            "label": "Marta de Lyon",
            "note_type": "person",
            "evidence": "Vive en Lyon.",
        },
        {
            "id": "marta-2",
            "label": "Marta de Madrid",
            "note_type": "person",
            "evidence": "Vive en Madrid.",
        },
    )
    calls = []
    preparations = []

    def core(
        message,
        request_id,
        actor,
        conversation_id,
        resume_plan=None,
        clarification_choice=None,
        *,
        prepared_execution=None,
        before_effect=None,
    ):
        calls.append((message, resume_plan, clarification_choice))
        if message == "La de Madrid.":
            return ApplicationResult(request_id, ApplicationStatus.COMPLETED, (), ())
        return ApplicationResult(
            request_id,
            ApplicationStatus.NEEDS_ATTENTION,
            (),
            (),
            clarification_code="WRITE_CLARIFICATION",
            clarification_message="¿Marta de Lyon o Marta de Madrid?",
            clarification_options=options,
            clarification_resume_plan=plan,
            clarification_reference="Marta",
        )

    class Classifier:
        def classify(self, reply, original_request, bounded_options):
            assert original_request == "Remember that Marta visited Lyon."
            assert tuple(option.id for option in bounded_options) == ("marta-1", "marta-2")
            return "marta-2"

    resolver = ConversationRootResolver(tmp_path / "state")
    pending_root = tmp_path / "pending"
    pending_root.mkdir()
    runtime = RuntimeComposition(
        core_execute=core,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
        operation_queue=OperationQueue(tmp_path / "queue.sqlite3"),
        prepare_queued=lambda receipt: (
            preparations.append(receipt["conversation_context"])
            or (_decision(receipt["message"], "WRITE"), {})
        ),
        vault_repository=repository,
        canonical_schema=schema,
        pending_recorder=PendingWorkRepository(pending_root),
        clarification_classifier=Classifier(),
        clarification_continuation_enabled=True,
    )

    actor = AuthenticatedActorContext(USER_A)
    first = runtime.execute_product(
        "Remember that Marta visited Lyon.", "clarify-write", "main", actor
    )
    assert first["product_outcome"] == "CLARIFY"
    assert first["message"] == "¿Marta de Lyon o Marta de Madrid?"
    assert first["clarification"]["options"][1]["id"] == "marta-2"
    pending = LocalClarificationStore(resolver.resolve(USER_A), "main").read()
    assert pending is not None and pending.resume_plan is not None

    runtime.append_conversation_turn(
        "main",
        "clarify-write",
        "assistant",
        first["message"],
        status="needs_attention",
        authenticated_actor=actor,
    )
    resumed = runtime.execute_product("La de Madrid.", "clarify-reply", "main", actor)
    assert resumed["product_outcome"] == "ANSWER"
    assert calls[-1] == ("La de Madrid.", None, None)
    assert preparations[-1] == [
        {"role": "user", "text": "Remember that Marta visited Lyon."},
        {"role": "assistant", "text": first["message"], "speaker": "Odyssey"},
    ]
    assert len(calls) == 2
    turns = LocalConversationStore(resolver.resolve(USER_A), "main").load_main_page()["turns"]
    assert [turn["text"] for turn in turns] == [
        "Remember that Marta visited Lyon.",
        "¿Marta de Lyon o Marta de Madrid?",
        "La de Madrid.",
    ]
    replay = runtime.execute_product("La de Madrid.", "clarify-reply", "main", actor)
    assert replay["delivery_replayed"] is True
    assert len(calls) == 2


def test_queued_no_op_finishes_without_physical_effects(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    runtime = RuntimeComposition(
        core_execute=lambda message, request_id, *_args, **_kwargs: ApplicationResult(
            request_id,
            ApplicationStatus.COMPLETED,
            (),
            (),
            no_op_message="Condition false; no changes made.",
        ),
        refresh_indexes=lambda: (_ for _ in ()).throw(
            AssertionError("no-op must not refresh indexes")
        ),
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        operation_queue=queue,
        prepare_queued=lambda receipt: (_decision(receipt["message"], "WRITE"), {}),
    )

    result = runtime.execute_product(
        "conditional request", "conditional-id", "main", AuthenticatedActorContext(USER_A)
    )

    assert result["status"] == "completed"
    assert result["message"] == "Condition false; no changes made."
    assert result["affected_stable_note_ids"] == []
    assert result["queue_operations"][0]["status"] == "completed"


def test_restart_recovers_received_prepared_and_never_reexecutes_uncertain_units(tmp_path):
    path = tmp_path / "queue.sqlite3"
    resolver = ConversationRootResolver(tmp_path / "state")
    queue = OperationQueue(path)
    clock = _current_time()
    for request_id in ("uncertain", "prepared", "received"):
        queue_id = _qid(USER_A, request_id)
        queue.receive(
            "vault",
            queue_id,
            request_id,
            LocalDeliveryResultStore.fingerprint(request_id, "main"),
            receipt={
                "request_id": request_id,
                "actor": USER_A,
                "authenticated": True,
                "conversation_id": None,
                "conversation_context": [],
                "clock": clock,
            },
        )
        queue.start_preparation("vault", queue_id)
        if request_id != "received":
            queue.prepare(
                "vault",
                queue_id,
                [QueuedOperation(queue_id, "0", "READ", _decision(request_id, "READ"))],
            )
    assert queue.claim_next("vault").request_id == _qid(USER_A, "uncertain")
    seen = []
    prepared_again = []

    def prepare(receipt):
        prepared_again.append(receipt["message"])
        return _decision(receipt["message"], "READ"), {}

    def execute(message, request_id, actor, conversation_id, **kwargs):
        seen.append(message)
        return ApplicationResult(request_id, ApplicationStatus.COMPLETED, (), ())

    restarted = OperationQueue(path)
    assert restarted.index_reconciliation_required("vault")
    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: seen.append("rebuild"),
        conversation_root_resolver=resolver,
        operation_queue=restarted,
        prepare_queued=prepare,
    )
    response = runtime.execute_product("new", "new", None, AuthenticatedActorContext(USER_A))
    assert response["status"] == "completed"
    assert seen == ["rebuild", "prepared", "received", "new"]
    assert not restarted.index_reconciliation_required("vault")
    assert prepared_again == ["received", "new"]
    uncertain = runtime.execute_product(
        "uncertain", "uncertain", None, AuthenticatedActorContext(USER_A)
    )
    assert (
        uncertain["status"] == "failed"
        and uncertain["queue_operations"][0]["error"] == "effect_uncertain_after_restart"
    )
    assert "uncertain" not in seen
    replay = runtime.execute_product(
        "prepared", "prepared", None, AuthenticatedActorContext(USER_A)
    )
    assert replay["status"] == "completed" and seen.count("prepared") == 1


def test_failed_index_refresh_recovers_before_next_atlas_and_reports_partial_effect(tmp_path):
    seen = []
    fail_rebuild = True

    def execute(message, request_id, actor, conversation_id, *, prepared_execution, before_effect):
        seen.append(message)
        return ApplicationResult(
            request_id, ApplicationStatus.COMPLETED, (), ("n1",) if message == "write" else ()
        )

    def rebuild():
        seen.append("rebuild")
        if fail_rebuild:
            raise RuntimeError("rebuild failed")

    def refresh(ids):
        raise RuntimeError("index refresh failed")

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=rebuild,
        refresh_affected_indexes=refresh,
        operation_queue=OperationQueue(tmp_path / "queue.sqlite3"),
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        prepare_queued=lambda receipt: (_decision(receipt["message"], "READ"), {}),
    )
    write = runtime.execute_product("write", "write")
    assert write["status"] == "partial" and write["product_reason"] == "INDEX_REFRESH_FAILED"
    assert write["affected_stable_note_ids"] == ["n1"]
    assert runtime.operation_queue.index_reconciliation_required("vault")
    denied = runtime.execute_product("read", "read")
    assert denied["status"] == "failed" and seen == ["write", "rebuild"]
    assert runtime.operation_queue.index_reconciliation_required("vault")
    fail_rebuild = False
    assert runtime.execute_product("read again", "read-again")["status"] == "completed"
    assert seen == ["write", "rebuild", "rebuild", "read again"]
    assert not runtime.operation_queue.index_reconciliation_required("vault")


def test_factory_queued_write_then_read_observes_actual_markdown_and_sql(tmp_path, monkeypatch):
    from odyssey_core.notes import Note, parse_note, serialize_note
    from odyssey_runtime import composition, write_stages

    schema_path = tmp_path / "schema.json"
    from pathlib import Path

    schema_path.write_bytes(
        (
            Path(__file__).resolve().parents[2] / "tests/fixtures/odyssey-test-note-schema.json"
        ).read_bytes()
    )
    root = tmp_path / "vault"
    root.mkdir()
    write_note(root, "people/ada.md", note("ada-id", "person", "Earlier fact.", name="Ada"))
    for name, value in {
        "ODYSSEY_VAULT_ROOT": root,
        "ODYSSEY_RUNTIME_ROOT": tmp_path / "runtime",
        "ODYSSEY_STATE_ROOT": tmp_path / "state",
        "ODYSSEY_PENDING_ROOT": tmp_path / "state/pending",
        "ODYSSEY_SCHEMA_PATH": schema_path,
        "ODYSSEY_EMBEDDING_CACHE": tmp_path / "unused",
    }.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "metadata")
    calls = []

    class Adapters(Stages):
        def __init__(self, *, context_index, repository, **kwargs):
            super().__init__()
            self.context_index = context_index
            self.repository = repository
            self.provider_calls = ()

        def orfeo_unified(self, message, context):
            calls.append("orfeo")
            return {
                "units": [
                    {"fact": "Ada knows Noa.", "instructions": []},
                    {"fact": None, "instructions": ["Find Noa."]},
                ],
                "operations": [
                    {
                        "unit_index": 0,
                        "operation": "WRITE",
                        "depends_on": [],
                        "requires_prior_result": False,
                    },
                    {
                        "unit_index": 1,
                        "operation": "READ",
                        "depends_on": [0],
                        "requires_prior_result": False,
                    },
                ],
                "explanation": "Write then read.",
            }

        def luna(self, *args):
            calls.append("hermes")
            return super().luna(*args)

        def kronos(self, *args):
            calls.append("kronos")
            return {"expressions": []}

        def atlas_recovery(self, question, context):
            calls.append("atlas-" + context["operation"])
            rows = self.context_index.query_sql(
                "SELECT id,path FROM notes WHERE primary_name='Noa'"
            )["rows"]
            if context["operation"] == "WRITE":
                assert not rows
                return {
                    "member_ids": ["ada-id"],
                    "candidate_ids": [],
                    "status": "resolved",
                    "answer": "Ada",
                    "explanation": "Ada.",
                }
            assert len(rows) == 1, "the following read must see the write in the real SQLite index"
            return {
                "member_ids": [rows[0][0]],
                "candidate_ids": [],
                "status": "resolved",
                "answer": "Found Noa",
                "explanation": "SQL found Noa.",
            }

        def atlas_write_bindings(self, hermes, result):
            return [
                {
                    "ref": "r0",
                    "state": "existing",
                    "type": "person",
                    "name": "Ada",
                    "mention": "Ada",
                    "stable_id": "ada-id",
                },
                {"ref": "r1", "state": "new", "type": "person", "name": "Noa", "mention": "Noa"},
            ]

        def polaris(self, *args):
            return {"destination": "r0", "calendar_date": None}

        def nova_facts_prepared(self, *args):
            return {"fact": {"text": "Ada knows {r1|Noa}."}, "clarification": None}

        def vesta_prepared(self, *args):
            return {
                "properties": [
                    {"target_ref": "r1", "field": "profesion", "op": "set", "value": "diseñadora"}
                ]
            }

        def atlas_read_selected(self, question, result):
            rows = self.context_index.query_sql(
                "SELECT id,path FROM notes WHERE primary_name='Noa'"
            )["rows"]
            identifier, path = rows[0]
            item = parse_note(self.repository.read_text(path))
            assert item.metadata["profesion"] == "diseñadora"
            return ContextPackage(
                question,
                (
                    ContextItem(
                        identifier, path, "Noa", "person", (), item.metadata, item.content, 1.0
                    ),
                ),
            )

    class Writer:
        def write(self, request):
            return {
                "operations": [
                    {"op": "APPEND", "text": fact, "old": None, "new": None}
                    for fact in request.facts
                ]
            }

    monkeypatch.setattr(write_stages, "GuardedWriteStageAdapters", Adapters)
    monkeypatch.setattr(composition, "FastEmbedTextEmbedder", lambda **kw: KeywordEmbedder())
    monkeypatch.setattr(composition, "_build_contextual_reasoner", object)
    monkeypatch.setattr(composition, "OpenAILunaWriter", Writer)
    monkeypatch.setattr(composition, "OpenAILunaFactSelector", object)
    monkeypatch.setattr(composition, "OpenAILunaSemanticSetSelector", object)
    monkeypatch.setattr(composition, "GitHistoryRecorder", lambda root: None)
    runtime = composition.build_runtime_from_environment()
    response = runtime.execute_product("Ada knows Noa. Find Noa.", "parent", "main")
    assert response["status"] == "completed", response
    assert [action["kind"] for action in response["actions"]] == ["write", "retrieve"]
    assert response["actions"][1]["apolo"]["answer"] == "Found Noa"
    assert calls.count("orfeo") == 1 and calls.count("hermes") == calls.count("kronos") == 2
    assert calls.index("atlas-WRITE") < calls.index("atlas-READ")
    assert "Ada knows" in parse_note((root / "people/ada.md").read_text()).content
    assert ContextIndex(tmp_path / "runtime/context.sqlite3").query_sql(
        "SELECT value FROM properties WHERE field='profesion'"
    )["rows"] == [["diseñadora"]]
    replay = runtime.execute_product("Ada knows Noa. Find Noa.", "parent", "main")
    assert replay["delivery_replayed"] is True and calls.count("orfeo") == 1
    # Simulate a crash after a physical edit but before marking its queued effect visible.
    queue = runtime.operation_queue
    workspace = runtime.queue_workspace
    interrupted = _qid("odyssey-runtime", "crashed")
    queue.receive(
        workspace,
        interrupted,
        "crashed",
        LocalDeliveryResultStore.fingerprint("crashed", "main"),
        receipt={
            "request_id": "crashed",
            "actor": "odyssey-runtime",
            "authenticated": False,
            "conversation_id": None,
            "conversation_context": [],
            "clock": _current_time(),
        },
    )
    queue.start_preparation(workspace, interrupted)
    queue.prepare(
        workspace,
        interrupted,
        [QueuedOperation(interrupted, "0", "WRITE", _decision("crashed", "WRITE"))],
    )
    assert queue.claim_next(workspace).request_id == interrupted
    index = ContextIndex(tmp_path / "runtime/context.sqlite3")
    _, path = index.query_sql("SELECT id,path FROM notes WHERE primary_name='Noa'")["rows"][0]
    source = parse_note((root / path).read_text())
    updated = {
        **source.metadata,
        "profesion": "ingeniera",
        "revision": source.metadata["revision"] + 1,
    }
    (root / path).write_text(serialize_note(Note(updated, source.content)))
    assert index.query_sql("SELECT value FROM properties WHERE field='profesion'")["rows"] == [
        ["diseñadora"]
    ]
    restarted = composition.build_runtime_from_environment()
    assert not restarted.operation_queue.index_reconciliation_required(workspace)
    assert index.query_sql("SELECT value FROM properties WHERE field='profesion'")["rows"] == [
        ["ingeniera"]
    ]
    uncertain = restarted.execute_product("crashed", "crashed")
    assert (
        uncertain["status"] == "failed"
        and uncertain["queue_operations"][0]["error"] == "effect_uncertain_after_restart"
    )
    assert calls.count("orfeo") == 1  # neither interrupted write nor completed parent repeated


def test_composed_runtime_move_crash_recovers_markdown_indexes_and_quarantines_replay(tmp_path):
    """Exercise the real queue→planner→Core move across a process crash and runtime restart."""
    import multiprocessing
    import os

    from odyssey_core.application import execute_request
    from odyssey_core.atomic_facts import (
        append_atomic_facts,
        capture_heading_for_fact,
        parse_atomic_facts,
    )
    from odyssey_core.context import ContextIndex
    from odyssey_core.note_queries import NotesQueryService
    from odyssey_core.notes import Note, parse_note, serialize_note
    from odyssey_core.semantic import SemanticEntityIndex
    from odyssey_core.write_pipeline import SequentialWritePlanner
    from tests.core.test_direct_note_mutations import Embedder, build, mutation_tokens, write
    from tests.core.test_write_pipeline import Stages

    repository, _notes, _mutations, schema = build(tmp_path)
    write(repository.root, "people/grace.md", "grace", "Grace", "Grace's prior prose.")
    write(repository.root, "people/noa.md", "noa", "Noa", "Noa lives in Lyon.")
    capture = "2026-09-26T10:00:00Z"
    source_body = append_atomic_facts(
        "Legacy source prose.",
        ("Ada knows [[people/noa|Noa]].", "Ada plays piano."),
        "capture-original",
        (0, 1),
        capture,
    )
    repository.replace_text(
        "people/ada.md",
        serialize_note(
            Note(
                {**parse_note(repository.read_text("people/ada.md")).metadata, "revision": 2},
                source_body,
            )
        ),
    )
    context_index = ContextIndex(tmp_path / "runtime/context.sqlite3")
    semantic_index = SemanticEntityIndex(tmp_path / "runtime/semantic.sqlite3")
    embedder = Embedder()
    context_index.rebuild(repository, schema, embedder)
    semantic_index.rebuild(repository, schema, embedder)
    source_fact = parse_atomic_facts(source_body)[0]
    source_block = source_body[source_fact.start : source_fact.end]

    class MoveStages(Stages):
        provider_calls = ()

        def orfeo_unified(self, message, context):
            return {
                "units": [{"fact": None, "instructions": [message]}],
                "operations": [
                    {
                        "unit_index": 0,
                        "operation": "WRITE",
                        "depends_on": [],
                        "requires_prior_result": False,
                    }
                ],
                "explanation": "A single move.",
            }

        def luna(self, *args, **kwargs):
            return {
                "proposition": "Move the selected fact from Ada to Grace.",
                "references": [
                    {"mention": "Ada", "description": "source person", "self_claim": None},
                    {"mention": "Grace", "description": "destination person", "self_claim": None},
                ],
                "explanation": "Both named identities are explicit.",
            }

        def kronos(self, *args, **kwargs):
            return {"expressions": [], "explanation": "No temporal interpretation is needed."}

        def atlas_recovery(self, question, preparation):
            if preparation.get("select_facts"):
                revision, source_hash = mutation_tokens(repository, "people/ada.md")
                note = parse_note(repository.read_text("people/ada.md"))
                facts = parse_atomic_facts(note.content)
                return {
                    "status": "resolved",
                    "member_ids": ["ada"],
                    "candidate_ids": [],
                    "selected_facts": [{"note_id": "ada", "fact_locator": source_fact.locator}],
                    "fact_evidence": [
                        {
                            "note_id": "ada",
                            "revision": revision,
                            "source_hash": source_hash,
                            "atomic_facts": [
                                {"fact_locator": item.locator, "text": item.text} for item in facts
                            ],
                        }
                    ],
                    "answer": "Exact fact selected",
                    "explanation": "Current Markdown locator.",
                }
            return {
                "status": "resolved",
                "reference_results": [
                    {"ref": "r0", "status": "resolved", "member_ids": ["ada"]},
                    {"ref": "r1", "status": "resolved", "member_ids": ["grace"]},
                ],
                "member_ids": ["ada", "grace"],
                "candidate_ids": [],
                "answer": "",
                "explanation": "Exact IDs.",
            }

        def atlas_write_bindings(self, hermes, result):
            return [
                {
                    "ref": "r0",
                    "state": "existing",
                    "type": "person",
                    "name": "Ada",
                    "mention": "Ada",
                    "stable_id": "ada",
                },
                {
                    "ref": "r1",
                    "state": "existing",
                    "type": "person",
                    "name": "Grace",
                    "mention": "Grace",
                    "stable_id": "grace",
                },
            ]

        def circe_after_atlas(self, **kwargs):
            if not any(
                row.get("tool_name") == "atlas_read_result" for row in kwargs["atlas_evidence"]
            ):
                return {
                    "status": "needs_evidence",
                    "actions": [
                        {
                            "capability": "atlas_atomic",
                            "note_ids": ["ada"],
                            "instructions": ["Select the exact fact from Ada."],
                        }
                    ],
                    "explanation": "The move needs a current atomic fact locator.",
                }
            return {
                "status": "plan",
                "actions": [
                    {
                        "capability": "core_move_fact",
                        "note_ids": ["grace"],
                        "fact_targets": [{"note_id": "ada", "fact_locator": source_fact.locator}],
                        "instructions": [],
                    }
                ],
                "explanation": "Move the selected fact unchanged.",
            }

    def make_planner(prepared_execution=None):
        adapters = MoveStages()
        adapters.context_index = context_index
        return SequentialWritePlanner(
            adapters,
            schema=schema,
            reference_time={"date": "2026-09-26", "time": "10:00:00", "timezone": "UTC"},
            prepared_execution=prepared_execution,
        )

    def prepare(receipt):
        planner = make_planner()
        prepared = planner.prepare_request(receipt["message"], receipt["conversation_context"])
        return prepared, {}

    def core_execute(
        message, request_id, actor, conversation_id, *, prepared_execution, before_effect
    ):
        result = execute_request(
            message,
            planner=make_planner(prepared_execution),
            repository=repository,
            schema=schema,
            context_index=context_index,
            semantic_index=semantic_index,
            embedder=embedder,
            contextual_reasoner=object(),
            actor="odyssey-runtime",
            now=capture,
            context_limit=10,
            request_id_factory=lambda: request_id,
        )
        return result

    queue_path = tmp_path / "runtime/queue.sqlite3"
    state = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=core_execute,
        refresh_indexes=lambda: (
            context_index.rebuild(repository, schema, embedder),
            semantic_index.rebuild(repository, schema, embedder),
        ),
        refresh_affected_indexes=lambda ids: (
            context_index.refresh_notes(repository, schema, embedder, note_ids=ids),
            semantic_index.refresh_notes(repository, schema, embedder, note_ids=ids),
        ),
        conversation_root_resolver=state,
        operation_queue=OperationQueue(queue_path),
        prepare_queued=prepare,
    )

    def crash_between_note_writes():
        original = repository.replace_text_if_unchanged
        count = 0

        def stop_after_first(*args, **kwargs):
            nonlocal count
            result = original(*args, **kwargs)
            count += 1
            if count == 1:
                os._exit(79)
            return result

        repository.replace_text_if_unchanged = stop_after_first
        runtime.execute_product("Move Ada's fact to Grace.", "move-restart", "main")

    child = multiprocessing.get_context("fork").Process(target=crash_between_note_writes)
    child.start()
    child.join(20)
    if child.is_alive():
        child.kill()
        child.join()
        pytest.fail("composed move child did not terminate")
    assert child.exitcode == 79

    # Reconstruct the normal runtime dependencies: repository construction recovers the
    # durable Markdown intent, then the existing startup path rebuilds both search indexes.
    from odyssey_core.storage import VaultRepository

    recovered_repository = VaultRepository(repository.root)
    assert not list((repository.root / ".odyssey-transactions").glob("*.json"))
    recovered_context = ContextIndex(context_index.path)
    recovered_semantic = SemanticEntityIndex(semantic_index.path)
    recovered_context.rebuild(recovered_repository, schema, embedder)
    recovered_semantic.rebuild(recovered_repository, schema, embedder)

    def recovered_core(
        message, request_id, actor, conversation_id, *, prepared_execution, before_effect
    ):
        return execute_request(
            message,
            planner=make_planner(prepared_execution),
            repository=recovered_repository,
            schema=schema,
            context_index=recovered_context,
            semantic_index=recovered_semantic,
            embedder=embedder,
            contextual_reasoner=object(),
            actor="odyssey-runtime",
            now=capture,
            context_limit=10,
            request_id_factory=lambda: request_id,
        )

    restarted_queue = OperationQueue(queue_path)
    restarted = RuntimeComposition(
        core_execute=recovered_core,
        refresh_indexes=lambda: (
            recovered_context.rebuild(recovered_repository, schema, embedder),
            recovered_semantic.rebuild(recovered_repository, schema, embedder),
        ),
        refresh_affected_indexes=lambda ids: (
            recovered_context.refresh_notes(recovered_repository, schema, embedder, note_ids=ids),
            recovered_semantic.refresh_notes(recovered_repository, schema, embedder, note_ids=ids),
        ),
        conversation_root_resolver=state,
        operation_queue=restarted_queue,
        prepare_queued=prepare,
    )
    quarantined = restarted.execute_product("Move Ada's fact to Grace.", "move-restart", "main")
    assert quarantined["status"] == "failed"
    assert quarantined["queue_operations"][0]["error"] == "effect_uncertain_after_restart"

    source_after = parse_note(recovered_repository.read_text("people/ada.md"))
    destination_after = parse_note(recovered_repository.read_text("people/grace.md"))
    source_facts = parse_atomic_facts(source_after.content)
    destination_facts = parse_atomic_facts(destination_after.content)
    assert [fact.text for fact in source_facts] == ["Ada plays piano."]
    moved = [fact for fact in destination_facts if fact.text == "Ada knows [[people/noa|Noa]]."]
    assert len(moved) == 1 and moved[0].request_id == "capture-original" and moved[0].ordinal == 0
    assert capture_heading_for_fact(destination_after.content, moved[0]) == "# Added 26-09-2026"
    assert source_block.strip() in destination_after.content
    assert (
        "Legacy source prose." in source_after.content
        and "Grace's prior prose." in destination_after.content
    )
    assert recovered_context.query_sql(
        "SELECT source_id,target_id FROM note_links WHERE target_id='noa'"
    )["rows"] == [["grace", "noa"]]
    backlinks = NotesQueryService(recovered_repository, schema, recovered_context).backlinks("noa")
    assert any(item.source.id == "grace" for item in backlinks.items)
    assert recovered_context.query_sql(
        "SELECT primary_name FROM notes WHERE id IN ('ada','grace','noa')"
    )["rows"] == [["Ada"], ["Grace"], ["Noa"]]
    semantic_visible = {
        item.id for item in recovered_semantic.find_candidates(embedder, "Ada", limit=20)
    }
    assert {"ada", "grace", "noa"}.issubset(semantic_visible)
    import sqlite3

    with sqlite3.connect(semantic_index.path) as db:
        assert db.execute(
            "SELECT source_id,target_id FROM incoming_evidence WHERE source_id='grace' AND target_id='noa'"
        ).fetchall() == [("grace", "noa")]

    replay = restarted.execute_product("Move Ada's fact to Grace.", "move-restart", "main")
    assert replay["delivery_replayed"] is True
    assert replay["queue_operations"][0]["error"] == "effect_uncertain_after_restart"
    assert (
        len(
            [
                fact
                for fact in parse_atomic_facts(
                    parse_note(recovered_repository.read_text("people/grace.md")).content
                )
                if fact.text == moved[0].text
            ]
        )
        == 1
    )
    # A subsequent runtime restart is idempotent and keeps current physical/index state.
    second_repository = VaultRepository(repository.root)
    second_context = ContextIndex(recovered_context.path)
    second_context.rebuild(second_repository, schema, embedder)
    assert (
        len(
            [
                fact
                for fact in parse_atomic_facts(
                    parse_note(second_repository.read_text("people/grace.md")).content
                )
                if fact.text == moved[0].text
            ]
        )
        == 1
    )
    assert second_context.query_sql(
        "SELECT source_id,target_id FROM note_links WHERE target_id='noa'"
    )["rows"] == [["grace", "noa"]]
    second_semantic = SemanticEntityIndex(semantic_index.path)
    assert {item.id for item in second_semantic.find_candidates(embedder, "Ada", limit=20)} >= {
        "ada",
        "grace",
        "noa",
    }


def test_read_then_write_order_and_independent_units_survive_attention(tmp_path):
    seen = []

    def prepare(receipt):
        prepared = _decision(receipt["message"], "READ", "WRITE", "READ", "WRITE")
        prepared["decision"]["operations"][2]["depends_on"] = [1]
        return prepared, {}

    def execute(message, request_id, actor, conversation_id, *, prepared_execution, before_effect):
        index = prepared_execution[1]
        seen.append(index)
        if index == 1:
            return ApplicationResult(
                request_id,
                ApplicationStatus.NEEDS_ATTENTION,
                (),
                (),
                clarification_code="IDENTITY_CLARIFICATION",
            )
        return ApplicationResult(request_id, ApplicationStatus.COMPLETED, (), ())

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        operation_queue=OperationQueue(tmp_path / "queue.sqlite3"),
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        prepare_queued=prepare,
    )
    response = runtime.execute_product("mixed operations", "mixed")
    assert seen == [0, 1, 3]
    assert response["status"] == "partial" and response["product_outcome"] == "CLARIFY"
    assert [op["status"] for op in response["queue_operations"]] == [
        "completed",
        "clarification",
        "clarification",
        "completed",
    ]
    assert response["clarification"]["request_id"] == "mixed"


def test_runtime_supplies_actual_completed_dependency_result_to_next_unit(tmp_path):
    received = []

    def prepare(receipt):
        prepared = _decision(receipt["message"], "WRITE", "WRITE")
        prepared["decision"]["operations"][1]["depends_on"] = [0]
        prepared["decision"]["operations"][1]["requires_prior_result"] = True
        return prepared, {}

    def execute(message, request_id, actor, conversation_id, *, prepared_execution, before_effect):
        index = prepared_execution[1]
        received.append(prepared_execution)
        return ApplicationResult(
            request_id, ApplicationStatus.COMPLETED, (), ("project-1",) if index == 0 else ()
        )

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        operation_queue=OperationQueue(tmp_path / "queue.sqlite3"),
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        prepare_queued=prepare,
    )
    response = runtime.execute_product("Create a project, then use it.", "dependent")

    assert response["status"] == "completed"
    assert received[0][2] == {}
    assert received[1][2]["0"]["affected_stable_note_ids"] == ["project-1"]


def test_runtime_supplies_prior_independent_effects_for_outcome_communication(tmp_path):
    received = []

    def prepare(receipt):
        return _decision(receipt["message"], "WRITE", "WRITE"), {}

    def execute(message, request_id, actor, conversation_id, *, prepared_execution, before_effect):
        index = prepared_execution[1]
        received.append(prepared_execution)
        if index == 0:
            return ApplicationResult(request_id, ApplicationStatus.COMPLETED, (), ("iris-note",))
        return ApplicationResult(
            request_id,
            ApplicationStatus.NEEDS_ATTENTION,
            (),
            (),
            clarification_code="WRITE_CLARIFICATION",
        )

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        operation_queue=OperationQueue(tmp_path / "queue.sqlite3"),
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        prepare_queued=prepare,
    )
    response = runtime.execute_product(
        "Iris hizo una tarea y falta aclarar otra.", "partial-effects"
    )

    assert response["status"] == "partial"
    assert received[0][3] == ()
    assert received[1][2] == {}  # prior independent outcomes do not become Orfeo dependencies
    assert received[1][3] == (
        {
            "unit_id": "0",
            "status": "completed",
            "product_outcome": "ANSWER",
            "reason": None,
            "affected_note_ids": ["iris-note"],
            "message": None,
        },
    )


def test_failed_preparation_does_not_block_independent_request(tmp_path):
    seen = []

    def prepare(receipt):
        if receipt["message"] == "failure":
            return None, {
                "stages": [
                    {"name": "planner.preparation", "outcome": "failed", "provider_calls": []}
                ]
            }
        return _decision(receipt["message"], "READ"), {}

    def execute(message, request_id, actor, conversation_id, **kwargs):
        seen.append(message)
        return ApplicationResult(request_id, ApplicationStatus.COMPLETED, (), ())

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        operation_queue=OperationQueue(tmp_path / "queue.sqlite3"),
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        prepare_queued=prepare,
    )
    result = runtime.execute_product("failure", "failure")
    assert (
        result["status"] == "failed" and result["operational"]["stages"][0]["outcome"] == "failed"
    )
    assert runtime.execute_product("success", "success")["status"] == "completed"
    assert seen == ["success"]


def test_same_conversation_preparation_uses_only_receipt_time_context(tmp_path):
    entered, later_entered = Event(), Event()
    contexts = {}

    def prepare(receipt):
        message = receipt["message"]
        if message == "first":
            entered.set()
            assert later_entered.wait(5)
        contexts[message] = receipt["conversation_context"]
        if message == "second":
            later_entered.set()
        return _decision(message, "READ"), {}

    def execute(message, request_id, actor, conversation_id, **kwargs):
        return ApplicationResult(request_id, ApplicationStatus.COMPLETED, (), ())

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        operation_queue=OperationQueue(tmp_path / "queue.sqlite3"),
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        prepare_queued=prepare,
    )
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(runtime.execute_product, "first", "first", "main")
        assert entered.wait(5)
        f2 = pool.submit(runtime.execute_product, "second", "second", "main")
        assert f1.result(10)["status"] == f2.result(10)["status"] == "completed"
    assert contexts == {"first": [], "second": [{"role": "user", "text": "first"}]}


@pytest.mark.parametrize("authenticated", [False, True])
def test_factory_queued_circe_deletions_fifo_stale_and_replay(tmp_path, monkeypatch, authenticated):
    """Existing deletion contracts through the real factory, queue, Core and both indexes."""
    import sqlite3
    from pathlib import Path

    from odyssey_core.atomic_facts import append_atomic_facts, parse_atomic_facts
    from odyssey_core.notes import parse_note
    from odyssey_runtime import composition, write_stages

    schema_path = tmp_path / "schema.json"
    schema_path.write_bytes(
        (
            Path(__file__).resolve().parents[2] / "tests/fixtures/odyssey-test-note-schema.json"
        ).read_bytes()
    )
    root = tmp_path / "vault"
    root.mkdir()
    body = append_atomic_facts(
        "",
        ("Trabajo en [[projects/nebula|Nébula]].", "Cumple años el 14 de marzo."),
        "historical-fixture",
        (0, 1),
        "2026-11-14T12:00:00+01:00",
    )
    write_note(root, "people/iris.md", note("iris", "person", body, name="Iris"))
    write_note(root, "projects/nebula.md", note("nebula", "project", "", name="Nébula"))
    write_note(
        root,
        "people/nadia.md",
        note("nadia", "person", "Nadia trabaja en [[projects/nebula|Nébula]].", name="Nadia"),
    )
    iris_path = root / "people/iris.md"
    nebula_path = root / "projects/nebula.md"
    source_path = root / "people/nadia.md"
    original_iris = iris_path.read_bytes()
    original_nebula = nebula_path.read_bytes()
    original_source = source_path.read_bytes()
    original_hash = hashlib.sha256(original_iris).hexdigest()
    target = {"note_id": "iris", "fact_locator": "historical-fixture:0"}
    fact_message = "Borra lo que anoté sobre el trabajo de Iris."
    note_message = "Elimina la nota del proyecto Nébula."
    protected_message = "Elimina la nota de Nadia."
    for key, value in {
        "ODYSSEY_VAULT_ROOT": root,
        "ODYSSEY_RUNTIME_ROOT": tmp_path / "runtime",
        "ODYSSEY_STATE_ROOT": tmp_path / "state",
        "ODYSSEY_PENDING_ROOT": tmp_path / "state/pending",
        "ODYSSEY_SCHEMA_PATH": schema_path,
        "ODYSSEY_EMBEDDING_CACHE": tmp_path / "unused",
        "ODYSSEY_SYNTHETIC_WRITE_PIPELINE": "1",
        "ODYSSEY_OBSERVABILITY_MODE": "metadata",
    }.items():
        monkeypatch.setenv(key, str(value))
    first_preparing, second_prepared, refresh_started, release_refresh = (Event() for _ in range(4))
    events = []

    class Adapters(Stages):
        def __init__(self, *, context_index, repository, **kwargs):
            super().__init__()
            self.context_index = context_index
            self.repository = repository
            self.provider_calls = ()
            self.last_atlas_evidence = []

        def orfeo_unified(self, message, context):
            events.append(("orfeo", message))
            if message == fact_message and not first_preparing.is_set():
                first_preparing.set()
                assert second_prepared.wait(8)
            return {
                "units": [{"fact": None, "instructions": [message]}],
                "operations": [
                    {
                        "unit_index": 0,
                        "operation": "WRITE",
                        "depends_on": [],
                        "requires_prior_result": False,
                    }
                ],
                "explanation": "WRITE",
            }

        def luna(self, *args):
            return {
                "proposition": "Deletion request",
                "references": [
                    {"mention": "target", "description": "existing note", "self_claim": None}
                ],
            }

        def kronos(self, *args):
            return {"expressions": []}

        def atlas_recovery(self, question, preparation):
            if preparation["operation"] == "WRITE":
                unit = json.loads(question)
                self.message = unit["instructions"][0]
                link_rows = self.context_index.query_sql(
                    "SELECT source_id FROM note_links WHERE source_id='iris' AND target_id='nebula'"
                )["rows"]
                events.append(("atlas-write", self.message, len(link_rows)))
                selected = (
                    "iris"
                    if self.message == fact_message
                    else "nadia"
                    if self.message == protected_message
                    else "nebula"
                )
                return {
                    "status": "resolved",
                    "reference_results": [
                        {"ref": "r0", "status": "resolved", "member_ids": [selected]}
                    ],
                }
            assert preparation["select_facts"] is True
            events.append(("atlas-atomic", self.message))
            # Deliberately replay the original selection on the second delivery with a NEW ID,
            # to exercise the Core stale guard, not to simulate a fresh semantic Atlas result.
            result = {
                "status": "resolved",
                "selected_facts": [target],
                "fact_evidence": [
                    {
                        "note_id": "iris",
                        "revision": 1,
                        "source_hash": original_hash,
                        "atomic_facts": [
                            {
                                "fact_locator": target["fact_locator"],
                                "text": "Trabajo en [[projects/nebula|Nébula]].",
                            }
                        ],
                    }
                ],
            }
            self.last_atlas_evidence = [
                {"tool_name": "read_atomic_facts", "output": {"notes": result["fact_evidence"]}}
            ]
            return result

        def circe_after_atlas(self, **kw):
            events.append(("circe", kw["message"]))
            if kw["message"] in {note_message, protected_message}:
                selected = "nadia" if kw["message"] == protected_message else "nebula"
                return {
                    "status": "plan",
                    "actions": [
                        {
                            "capability": "core_delete_note",
                            "note_ids": [selected],
                            "fact_targets": [],
                        }
                    ],
                    "explanation": "Confirmed note.",
                }
            if not any(row.get("tool_name") == "atlas_read_result" for row in kw["atlas_evidence"]):
                return {
                    "status": "needs_evidence",
                    "actions": [
                        {
                            "capability": "atlas_atomic",
                            "instructions": ["Find exact occurrence"],
                            "note_ids": ["iris"],
                        }
                    ],
                    "explanation": "Need exact occurrence.",
                }
            return {
                "status": "plan",
                "actions": [
                    {
                        "capability": "core_delete_fact",
                        "note_ids": ["iris"],
                        "fact_targets": [target],
                    }
                ],
                "explanation": "Confirmed occurrence.",
            }

        def atlas_write_bindings(self, *args):
            raise AssertionError("Deletion must not enter ordinary recording")

    monkeypatch.setattr(write_stages, "GuardedWriteStageAdapters", Adapters)
    monkeypatch.setattr(composition, "FastEmbedTextEmbedder", lambda **kw: KeywordEmbedder())
    monkeypatch.setattr(composition, "_build_contextual_reasoner", object)
    monkeypatch.setattr(composition, "OpenAILunaWriter", object)
    monkeypatch.setattr(composition, "OpenAILunaFactSelector", object)
    monkeypatch.setattr(composition, "OpenAILunaSemanticSetSelector", object)
    monkeypatch.setattr(composition, "GitHistoryRecorder", lambda root: None)
    from odyssey_core.identity_boundary import SelfBindingRepository
    from odyssey_core.storage import VaultRepository

    actor = AuthenticatedActorContext(USER_A) if authenticated else None
    if actor is not None:
        (tmp_path / "state").mkdir()
        binding = SelfBindingRepository(
            tmp_path / "state", VaultRepository(root), json.loads(schema_path.read_text())
        )
        binding.bind(actor.stable_user_id, "nadia")
    runtime = composition.build_runtime_from_environment()
    queue = runtime.operation_queue
    index = ContextIndex(tmp_path / "runtime/context.sqlite3")
    original_prepare = queue.prepare
    second_id = _qid(USER_A if authenticated else "odyssey-runtime", "stale-delete")

    def prepare(workspace, request_id, operations, **kwargs):
        original_prepare(workspace, request_id, operations, **kwargs)
        if request_id == second_id:
            events.append(("prepared", "stale-delete"))
            second_prepared.set()

    monkeypatch.setattr(queue, "prepare", prepare)
    original_refresh = runtime.refresh_affected_indexes

    def refresh(ids):
        events.append(("refresh-start", ids))
        if ids == ("iris",):
            refresh_started.set()
            assert release_refresh.wait(8)
        original_refresh(ids)
        events.append(("refresh-end", ids))

    monkeypatch.setattr(runtime, "refresh_affected_indexes", refresh)
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1 = pool.submit(runtime.execute_product, fact_message, "delete-fact", "main", actor)
        assert first_preparing.wait(5)
        f2 = pool.submit(runtime.execute_product, fact_message, "stale-delete", "main", actor)
        try:
            assert refresh_started.wait(8), f1.result(1) if f1.done() else events
            assert second_prepared.is_set()
            assert len(parse_atomic_facts(parse_note(iris_path.read_text()).content)) == 1
            assert index.query_sql(
                "SELECT source_id FROM note_links WHERE source_id='iris' AND target_id='nebula'"
            )["rows"] == [["iris"]]
            assert [e for e in events if e[0] == "atlas-write"] == [
                ("atlas-write", fact_message, 1)
            ]
            assert queue.status(runtime.queue_workspace, second_id)["status"] == "prepared"
        finally:
            release_refresh.set()
        first, stale = f1.result(10), f2.result(10)
    assert first["status"] == "completed", first
    assert first["actions"][0]["units"][0]["operation"] == "fact_deleted"
    assert first["affected_stable_note_ids"] == ["iris"]
    assert stale["status"] == "failed", stale
    assert stale["actions"][0]["units"][0]["reason"] == "STALE_NOTE"
    assert not stale["affected_stable_note_ids"] and stale["pending_work"]["persisted"]
    assert events.index(("refresh-end", ("iris",))) < events.index(("atlas-write", fact_message, 0))
    assert [e for e in events if e[0] == "refresh-start"] == [("refresh-start", ("iris",))]
    after_fact = iris_path.read_bytes()
    assert [f.locator for f in parse_atomic_facts(parse_note(iris_path.read_text()).content)] == [
        "historical-fixture:1"
    ]
    assert (
        nebula_path.read_bytes() == original_nebula and source_path.read_bytes() == original_source
    )
    removed = runtime.execute_product(note_message, "delete-note", "main", actor)
    assert removed["status"] == "completed", removed
    assert removed["actions"][0]["units"][0]["operation"] == "note_deleted"
    assert removed["affected_stable_note_ids"] == ["nebula"]
    retired = parse_note(nebula_path.read_text())
    assert retired.metadata["updated_by"]["human"] == (USER_A if authenticated else None)
    assert parse_note(iris_path.read_text()).metadata["updated_by"]["human"] == (
        USER_A if authenticated else None
    )
    if actor is not None:
        assert binding.resolve(actor.stable_user_id).person_note_id == "nadia"
    assert (
        retired.metadata["deleted"] is True
        and retired.content == parse_note(original_nebula.decode()).content
    )
    assert iris_path.read_bytes() == after_fact and source_path.read_bytes() == original_source
    assert index.query_sql("SELECT id FROM notes WHERE id='nebula'")["rows"] == []
    assert (
        index.query_sql("SELECT source_id FROM note_links WHERE target_id='nebula'")["rows"] == []
    )
    with sqlite3.connect(tmp_path / "runtime/semantic.sqlite3") as conn:
        assert conn.execute("SELECT id FROM notes WHERE id='nebula'").fetchall() == []
        assert (
            conn.execute(
                "SELECT source_id FROM incoming_evidence WHERE target_id='nebula'"
            ).fetchall()
            == []
        )
    assert [e for e in events if e[0] == "refresh-start"] == [
        ("refresh-start", ("iris",)),
        ("refresh-start", ("nebula",)),
    ]
    assert not queue.index_reconciliation_required(runtime.queue_workspace)
    count = len(events)
    final = {p: p.read_bytes() for p in (iris_path, nebula_path, source_path)}
    for message, request_id, original in [
        (fact_message, "delete-fact", first),
        (fact_message, "stale-delete", stale),
        (note_message, "delete-note", removed),
    ]:
        replay = runtime.execute_product(message, request_id, "main", actor)
        assert replay["delivery_replayed"] is True and replay["status"] == original["status"]
    assert len(events) == count and all(p.read_bytes() == data for p, data in final.items())

    if authenticated:
        from odyssey_core.direct_note_mutations import DirectNoteMutationError

        protected = runtime.execute_product(protected_message, "protected-self", "main", actor)
        assert (
            protected["status"] == "failed"
            and protected["actions"][0]["units"][0]["reason"] == "SELF_NOTE_PROTECTED"
        )
        assert not protected["affected_stable_note_ids"]
        with pytest.raises(DirectNoteMutationError, match="SELF_NOTE_PROTECTED"):
            runtime.notes(
                "delete_note",
                {
                    "note_id": "nadia",
                    "expected_revision": 1,
                    "expected_source_hash": hashlib.sha256(original_source).hexdigest(),
                    "request_id": "direct-self",
                },
                actor,
            )
        assert binding.resolve(actor.stable_user_id).person_note_id == "nadia"
        assert [e for e in events if e[0] == "refresh-start"] == [
            ("refresh-start", ("iris",)),
            ("refresh-start", ("nebula",)),
        ]
        assert source_path.read_bytes() == original_source


def test_queued_fact_move_refreshes_both_note_ids_before_completion(tmp_path):
    from odyssey_core.application import execute_request
    from odyssey_core.atomic_facts import parse_atomic_facts
    from odyssey_core.notes import parse_note
    from odyssey_core.request_planning import DirectMoveAction, RequestPlan
    from tests.core.test_direct_note_mutations import NOW, build, mutation_tokens, write

    repository, notes, _, schema = build(tmp_path)
    write(repository.root, "people/grace.md", "grace", "Grace", "Destination prose.")
    source_revision, source_hash = mutation_tokens(repository, "people/ada.md")
    plan = RequestPlan(
        (DirectMoveAction("ada", "grace", "first:0", source_revision, source_hash),), ()
    )

    class Prepared:
        def plan(self, *_args):
            return plan

    def execute(message, request_id, actor, _conversation_id, *, prepared_execution, before_effect):
        return execute_request(
            message,
            planner=Prepared(),
            repository=repository,
            schema=schema,
            context_index=notes.context_index,
            semantic_index=object(),
            embedder=KeywordEmbedder(),
            contextual_reasoner=object(),
            actor="test",
            now=NOW,
            context_limit=10,
            request_id_factory=lambda: request_id,
        )

    refreshed = []

    def refresh(ids):
        refreshed.append(tuple(ids))
        try:
            notes.context_index.refresh_notes(repository, schema, KeywordEmbedder(), note_ids=ids)
        except Exception:
            notes.context_index.rebuild(repository, schema, KeywordEmbedder())

    queue = OperationQueue(tmp_path / "queue.sqlite3")
    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        refresh_affected_indexes=refresh,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        operation_queue=queue,
        prepare_queued=lambda receipt: (_decision(receipt["message"], "WRITE"), {}),
    )
    result = runtime.execute_product(
        "move exact fact", "move-queue", "main", AuthenticatedActorContext(USER_A)
    )
    assert result["status"] == "completed", result
    assert result["affected_stable_note_ids"] == ["ada", "grace"]
    assert refreshed == [("ada", "grace")]
    assert result["queue_operations"][0]["status"] == "completed"
    assert not queue.index_reconciliation_required(runtime.queue_workspace)
    assert notes.context_index.query_sql(
        "SELECT id FROM notes WHERE id IN ('ada','grace') ORDER BY id"
    )["rows"] == [["ada"], ["grace"]]
    assert len(parse_atomic_facts(parse_note(repository.read_text("people/grace.md")).content)) == 1


def test_terminal_cancel_progress_recovers_from_sqlite_without_original_waiter(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    queue_id = _qid(USER_A, "durable-cancel")
    queue.receive(
        "vault",
        queue_id,
        "synthetic",
        "fingerprint",
        receipt={"actor": USER_A, "conversation_id": "durable-thread"},
    )
    assert queue.request_cancel("vault", queue_id, "durable-thread") == "cancelled"
    runtime = RuntimeComposition(
        core_execute=lambda *args, **kwargs: None,
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        operation_queue=OperationQueue(tmp_path / "queue.sqlite3"),
        queue_workspace="vault",
    )
    progress = runtime.product_progress("durable-cancel", AuthenticatedActorContext(USER_A))
    assert progress["complete"] is True
    assert progress["terminal_status"] == "cancelled"
    assert progress["product_reason"] == "CANCELLED_NO_EFFECTS"


def test_preparing_cancel_survives_restart_and_recovers_progress_without_provider(tmp_path):
    request, thread = "preparing-restart-cancel", "thread-preparing-restart"
    queue_path = tmp_path / "queue.sqlite3"
    queue = OperationQueue(queue_path)
    queue_id = _qid(USER_A, request)
    queue.receive(
        "vault",
        queue_id,
        "synthetic preparing request",
        LocalDeliveryResultStore.fingerprint("synthetic preparing request", thread),
        receipt={
            "request_id": request,
            "actor": USER_A,
            "authenticated": True,
            "conversation_id": thread,
            "conversation_context": [],
            "clock": _current_time(),
        },
    )
    queue.start_preparation("vault", queue_id)
    assert queue.request_cancel("vault", queue_id, thread) == "requested"

    calls = []
    resolver = ConversationRootResolver(tmp_path / "state")
    restarted_queue = OperationQueue(queue_path)
    runtime = RuntimeComposition(
        core_execute=lambda *_args, **_kwargs: calls.append("core"),
        refresh_indexes=lambda: calls.append("refresh"),
        conversation_root_resolver=resolver,
        operation_queue=restarted_queue,
        prepare_queued=lambda _receipt: calls.append("provider"),
    )

    progress = runtime.product_progress(request, AuthenticatedActorContext(USER_A))
    assert progress["complete"] is True
    assert progress["terminal_status"] == "cancelled"
    assert progress["product_reason"] == "CANCELLED_NO_EFFECTS"
    recovered = runtime.execute_product(
        "synthetic preparing request", request, thread, AuthenticatedActorContext(USER_A)
    )
    assert recovered["product_reason"] == "CANCELLED_NO_EFFECTS"
    assert calls == []
    assert restarted_queue.receipt("vault", queue_id)["conversation_id"] == thread
    assert restarted_queue.claim_preparation("vault", parallelism=1) is None


def test_factory_cancel_after_planning_before_effect_and_actor_scoping(tmp_path):
    entered_core, continue_core = Event(), Event()
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    resolver = ConversationRootResolver(tmp_path / "state")

    def execute(message, request_id, actor, conversation_id, *, prepared_execution, before_effect):
        entered_core.set()  # Synthetic planning/Atlas work has reached the Core boundary.
        assert continue_core.wait(5)
        assert before_effect() is False
        return ApplicationResult(request_id, ApplicationStatus.NEEDS_ATTENTION, (), ())

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
        operation_queue=queue,
        prepare_queued=lambda receipt: (_decision(receipt["message"], "WRITE"), {}),
    )
    request = "cancel-after-atlas"
    thread = "thread-cancel-after-atlas"
    with ThreadPoolExecutor(max_workers=1) as pool:
        delivery = pool.submit(
            runtime.execute_product,
            "synthetic write",
            request,
            thread,
            AuthenticatedActorContext(USER_A),
        )
        assert entered_core.wait(5)
        assert (
            runtime.cancel_product_request(thread, request, AuthenticatedActorContext(USER_B))[
                "outcome"
            ]
            == "not_received"
        )
        assert (
            runtime.cancel_product_request(thread, request, AuthenticatedActorContext(USER_A))[
                "outcome"
            ]
            == "requested"
        )
        assert (
            runtime.cancel_product_request(thread, request, AuthenticatedActorContext(USER_A))[
                "outcome"
            ]
            == "requested"
        )
        continue_core.set()
        response = delivery.result(timeout=5)
    assert response["status"] == "cancelled"
    assert response["product_reason"] == "CANCELLED_NO_EFFECTS"
    assert queue.status("vault", _qid(USER_A, request))["status"] == "cancelled"
    assert (
        runtime.product_progress(request, AuthenticatedActorContext(USER_A))["thread_mode"]
        == "WRITE"
    )
    assert (
        runtime.product_progress(request, AuthenticatedActorContext(USER_A))["product_reason"]
        == "CANCELLED_NO_EFFECTS"
    )
    reopened = OperationQueue(tmp_path / "queue.sqlite3")
    assert reopened.status("vault", _qid(USER_A, request))["status"] == "cancelled"
    assert reopened.claim_next("vault") is None
    assert (
        runtime.cancel_product_request(thread, request, AuthenticatedActorContext(USER_A))[
            "outcome"
        ]
        == "cancelled"
    )


def test_factory_cancel_during_effect_finishes_unit_then_reports_partial(tmp_path):
    effect_started, continue_effect = Event(), Event()
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    resolver = ConversationRootResolver(tmp_path / "state")
    refreshes = []

    def execute(message, request_id, actor, conversation_id, *, prepared_execution, before_effect):
        assert before_effect() is True
        effect_started.set()
        assert continue_effect.wait(5)
        # A second physical unit observes cancellation and is not started.
        assert before_effect() is False
        return ApplicationResult(request_id, ApplicationStatus.NEEDS_ATTENTION, (), ("note-1",))

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        refresh_affected_indexes=lambda ids: refreshes.append(tuple(ids)),
        conversation_root_resolver=resolver,
        operation_queue=queue,
        prepare_queued=lambda receipt: (_decision(receipt["message"], "WRITE", "WRITE"), {}),
    )
    request, thread = "cancel-partial", "thread-cancel-partial"
    with ThreadPoolExecutor(max_workers=1) as pool:
        delivery = pool.submit(
            runtime.execute_product,
            "two synthetic writes",
            request,
            thread,
            AuthenticatedActorContext(USER_A),
        )
        assert effect_started.wait(5)
        assert (
            runtime.cancel_product_request(thread, request, AuthenticatedActorContext(USER_A))[
                "outcome"
            ]
            == "requested"
        )
        continue_effect.set()
        response = delivery.result(timeout=5)
    assert response["status"] == "partial"
    assert response["product_reason"] == "CANCELLED_WITH_EFFECTS"
    assert response["affected_stable_note_ids"] == ["note-1"]
    assert refreshes == [("note-1",)]
    assert queue.status("vault", _qid(USER_A, request))["status"] == "cancelled"


def test_core_bulk_cancel_from_runtime_persists_partial_effect_and_refreshes_index(tmp_path):
    """Exercise cancellation through the real execute_request bulk path and durable runtime."""
    import json
    import subprocess

    from odyssey_core.application import execute_request
    from odyssey_core.context import ContextIndex
    from odyssey_core.git_history import GitHistoryRecorder
    from odyssey_core.notes import parse_note
    from odyssey_core.request_planning import (
        KnowledgeUnit,
        PropertyChange,
        SelectionCriteria,
        TagChange,
    )
    from odyssey_core.semantic import SemanticEntityIndex
    from tests.core.test_context import note, write_note

    vault = tmp_path / "vault"
    vault.mkdir()
    repository = VaultRepository(vault)
    for note_id in ("a-person", "other", "z-person"):
        write_note(vault, f"people/{note_id}.md", note(note_id, "person", f"Synthetic {note_id}."))
    subprocess.run(["git", "init", "-q"], cwd=vault, check=True)
    subprocess.run(["git", "add", "."], cwd=vault, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=fixture",
            "-c",
            "user.email=fixture@example.com",
            "commit",
            "-m",
            "synthetic baseline",
        ],
        cwd=vault,
        check=True,
        capture_output=True,
        text=True,
    )
    schema = json.loads(
        (Path(__file__).resolve().parents[2] / "config/note-schema.json").read_text()
    )
    unit = KnowledgeUnit(
        SelectionCriteria(None, "all matching people", "person", (), None),
        "amend",
        (PropertyChange("relationship_to_user", "set", ["friend"]),),
        (TagChange("add", "review"),),
        (),
        (),
        "all_matching",
    )
    plan = RequestPlan((WriteAction((unit,)),), ())

    class Planner:
        def plan(self, _message, *_args):
            return plan

    context_index = ContextIndex(tmp_path / "context.sqlite3")
    semantic_index = SemanticEntityIndex(tmp_path / "semantic.sqlite3")
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    resolver = ConversationRootResolver(tmp_path / "state")
    refreshed = []
    runtime = RuntimeComposition(
        core_execute=lambda message, request_id, actor, _conversation_id, *, prepared_execution, before_effect: (
            execute_request(
                message,
                planner=Planner(),
                repository=repository,
                schema=schema,
                context_index=context_index,
                semantic_index=semantic_index,
                embedder=KeywordEmbedder(),
                contextual_reasoner=object(),
                actor="pytest",
                now="2026-12-12T10:00:00Z",
                context_limit=10,
                request_id_factory=lambda: request_id,
                before_effect=before_effect,
                history_recorder=GitHistoryRecorder(vault),
            )
        ),
        refresh_indexes=lambda: None,
        refresh_affected_indexes=lambda ids: refreshed.append(tuple(ids)),
        conversation_root_resolver=resolver,
        operation_queue=queue,
        prepare_queued=lambda receipt: (_decision(receipt["message"], "WRITE"), {}),
    )
    original_replace = repository.replace_text_if_unchanged
    cancellation = []

    def replace_and_cancel(path, expected, replacement):
        result = original_replace(path, expected, replacement)
        if not cancellation:
            cancellation.append(
                runtime.cancel_product_request(
                    "bulk-thread", "bulk-cancel", AuthenticatedActorContext(USER_A)
                )["outcome"]
            )
        return result

    repository.replace_text_if_unchanged = replace_and_cancel
    response = runtime.execute_product(
        "add friend relationship to all synthetic people",
        "bulk-cancel",
        "bulk-thread",
        AuthenticatedActorContext(USER_A),
    )

    assert cancellation == ["requested"], json.dumps(response, indent=2)
    assert response["status"] == "partial"
    assert response["product_reason"] == "CANCELLED_WITH_EFFECTS"
    assert response["affected_stable_note_ids"] == ["a-person"]
    assert response["note_result_snapshot"]["note_ids"] == ["a-person"]
    assert response["history"]["status"] == "COMMITTED"
    assert response["history"]["commit_sha"]
    assert refreshed == [("a-person",)]
    affected_note = parse_note(repository.read_text("people/a-person.md"))
    assert affected_note.metadata["relationship_to_user"] == ["friend"]
    assert "review" in affected_note.metadata["tags"]
    assert all(
        "relationship_to_user"
        not in parse_note(repository.read_text(f"people/{note_id}.md")).metadata
        and "review"
        not in parse_note(repository.read_text(f"people/{note_id}.md")).metadata.get("tags", [])
        for note_id in ("other", "z-person")
    )
    durable = queue.status("vault", _qid(USER_A, "bulk-cancel"))
    assert durable["status"] == "cancelled"
    assert durable["operations"][0]["result"]["product_reason"] == "CANCELLED_WITH_EFFECTS"
    assert durable["operations"][0]["result"]["note_result_snapshot"]["note_ids"] == ["a-person"]
    assert durable["operations"][0]["result"]["history"]["status"] == "COMMITTED"
    progress = runtime.product_progress("bulk-cancel", AuthenticatedActorContext(USER_A))
    assert progress["complete"] is True and progress["terminal_status"] == "cancelled"


def test_real_core_failure_after_cancel_is_not_projected_as_cancelled_no_effects(tmp_path):
    entered, release = Event(), Event()
    runtime = RuntimeComposition(
        core_execute=lambda message, request_id, actor, conversation_id, *, prepared_execution, before_effect: (
            (
                entered.set(),
                release.wait(5),
                before_effect(),
                ApplicationResult(
                    request_id, ApplicationStatus.FAILED, (), (), reason="writer failed"
                ),
            )[-1]
        ),
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        operation_queue=OperationQueue(tmp_path / "queue.sqlite3"),
        prepare_queued=lambda receipt: (_decision(receipt["message"], "WRITE"), {}),
    )
    actor = AuthenticatedActorContext(USER_A)
    with ThreadPoolExecutor(max_workers=1) as pool:
        delivery = pool.submit(
            runtime.execute_product, "synthetic failure", "cancel-fail", "thread", actor
        )
        assert entered.wait(5)
        assert (
            runtime.cancel_product_request("thread", "cancel-fail", actor)["outcome"] == "requested"
        )
        release.set()
        response = delivery.result(timeout=5)
    assert response["status"] == "failed"
    assert response["product_reason"] != "CANCELLED_NO_EFFECTS"


def test_bulk_failure_mixed_with_cancellation_keeps_the_error_terminal(tmp_path):
    """A real bulk failure alongside confirmed prior effects is never relabeled cancelled."""
    from odyssey_core.bulk_update import BulkUpdateFailure, BulkUpdateResult

    entered, release = Event(), Event()
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    actor = AuthenticatedActorContext(USER_A)

    def execute(
        message, request_id, _actor, _conversation_id, *, prepared_execution, before_effect
    ):
        entered.set()
        assert release.wait(5)
        assert before_effect() is False
        failed_bulk = BulkUpdateResult(
            "all_matching",
            ("note-1", "note-2"),
            (),
            (BulkUpdateFailure("note-2", "OSError", "confirmed write failure"),),
            "FAILURE",
        )
        return ApplicationResult(
            request_id,
            ApplicationStatus.PARTIAL,
            (ActionResult(0, "write", ActionStatus.DEFERRED, bulk_result=failed_bulk),),
            ("note-1",),
        )

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        operation_queue=queue,
        prepare_queued=lambda receipt: (_decision(receipt["message"], "WRITE"), {}),
    )
    with ThreadPoolExecutor(max_workers=1) as pool:
        delivery = pool.submit(runtime.execute_product, "mixed", "bulk-mixed", "thread", actor)
        assert entered.wait(5)
        assert (
            runtime.cancel_product_request("thread", "bulk-mixed", actor)["outcome"] == "requested"
        )
        release.set()
        response = delivery.result(timeout=5)

    assert response["status"] == "partial"
    assert response["product_reason"] != "CANCELLED_WITH_EFFECTS"
    assert response["product_reason"] != "CANCELLED_NO_EFFECTS"
    assert response["affected_stable_note_ids"] == ["note-1"]
    assert queue.status("vault", _qid(USER_A, "bulk-mixed"))["status"] == "error"


def test_factory_cancel_after_last_effect_is_too_late(tmp_path):
    effect_started, continue_effect = Event(), Event()
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    resolver = ConversationRootResolver(tmp_path / "state")

    def execute(message, request_id, actor, conversation_id, *, prepared_execution, before_effect):
        assert before_effect() is True
        effect_started.set()
        assert continue_effect.wait(5)
        return ApplicationResult(request_id, ApplicationStatus.COMPLETED, (), ("note-1",))

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
        operation_queue=queue,
        prepare_queued=lambda receipt: (_decision(receipt["message"], "WRITE"), {}),
    )
    request, thread = "cancel-late", "thread-cancel-late"
    with ThreadPoolExecutor(max_workers=1) as pool:
        delivery = pool.submit(
            runtime.execute_product,
            "synthetic write",
            request,
            thread,
            AuthenticatedActorContext(USER_A),
        )
        assert effect_started.wait(5)
        assert (
            runtime.cancel_product_request(thread, request, AuthenticatedActorContext(USER_A))[
                "outcome"
            ]
            == "requested"
        )
        continue_effect.set()
        response = delivery.result(timeout=5)
    assert response["status"] == "completed"
    assert (
        runtime.cancel_product_request(thread, request, AuthenticatedActorContext(USER_A))[
            "outcome"
        ]
        == "too_late"
    )


def test_read_thread_write_classification_requires_new_explicit_feed_request(tmp_path):
    executions = []
    queue_path = tmp_path / "queue.sqlite3"
    queue = OperationQueue(queue_path)
    runtime = RuntimeComposition(
        core_execute=lambda message, request_id, actor, conversation_id, *, prepared_execution, before_effect: (
            executions.append(message)
            or ApplicationResult(request_id, ApplicationStatus.COMPLETED, (), ())
        ),
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        operation_queue=queue,
        prepare_queued=lambda receipt: (
            _decision(receipt["message"], "READ" if receipt["message"] == "read" else "WRITE"),
            {},
        ),
    )
    actor = AuthenticatedActorContext(USER_A)
    first = runtime.execute_product("read", "read-request", "read-thread", actor)
    assert first["status"] == "completed"
    assert first["thread_mode"] == "READ"
    assert runtime.product_progress("read-request", actor)["thread_mode"] == "READ"

    second = runtime.execute_product("write", "write-followup", "read-thread", actor)
    assert second["status"] == "needs_attention"
    assert second["thread_mode"] == "WRITE"
    assert second["product_reason"] == "READ_THREAD_WRITE_REQUIRES_NEW_THREAD"
    assert "new request from the feed" in second["message"]
    assert executions == ["read"]
    assert runtime.product_progress("write-followup", actor)["thread_mode"] == "WRITE"
    restarted = RuntimeComposition(
        core_execute=runtime.core_execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        operation_queue=OperationQueue(queue_path),
        prepare_queued=runtime.prepare_queued,
    )
    third = restarted.execute_product("write again", "write-followup-2", "read-thread", actor)
    assert third["product_reason"] == "READ_THREAD_WRITE_REQUIRES_NEW_THREAD"
    assert executions == ["read"]


def test_genuine_write_clarification_keeps_its_thread_mode_for_apolo_continuation(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    executions = []

    def execute(message, request_id, actor, conversation_id, *, prepared_execution, before_effect):
        executions.append(message)
        if message == "write needing Apolo":
            return ApplicationResult(
                request_id, ApplicationStatus.NEEDS_ATTENTION, (), (), clarification_code="APOLO"
            )
        return ApplicationResult(request_id, ApplicationStatus.COMPLETED, (), ())

    runtime = RuntimeComposition(
        core_execute=execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        operation_queue=queue,
        prepare_queued=lambda receipt: (_decision(receipt["message"], "WRITE"), {}),
    )
    actor = AuthenticatedActorContext(USER_A)
    first = runtime.execute_product("write needing Apolo", "clarify-write", "write-thread", actor)
    assert first["status"] == "needs_attention"
    followup = runtime.execute_product(
        "Apolo clarification", "apolo-followup", "write-thread", actor
    )
    assert followup["status"] == "completed"
    assert executions == ["write needing Apolo", "Apolo clarification"]


def test_queued_mixed_support_preserves_feedback_and_neutral_author(tmp_path):
    from odyssey_runtime.serialization import application_result_to_response

    runtime = RuntimeComposition(core_execute=lambda *a: None, refresh_indexes=lambda: None)
    base = application_result_to_response(
        ApplicationResult("unit", ApplicationStatus.COMPLETED, (), ())
    )
    state = {
        "operations": [
            {
                "unit_id": "0",
                "operation": "SUPPORT",
                "status": "completed",
                "error": None,
                "result": {
                    **base,
                    "message": "Help answer",
                    "speaker_id": "athena_guide",
                    "feedback_report": "Bug draft",
                },
            },
            {
                "unit_id": "1",
                "operation": "READ",
                "status": "completed",
                "error": None,
                "result": {**base, "message": "Read answer", "speaker_id": "atlas"},
            },
        ],
        "status": "completed",
        "thread_mode": "READ",
    }
    result = runtime._queued_response("mixed", state)
    assert result["message"] == "Help answer\n\nRead answer"
    assert result["feedback_report"] == "Bug draft"
    assert "speaker_id" not in result
    assert result["presentations"] == [
        {
            "text": "Help answer",
            "unit_id": "0",
            "speaker_id": "athena_guide",
            "feedback_report": "Bug draft",
            "feedback_report_original": "Bug draft",
        },
        {"text": "Read answer", "unit_id": "1", "speaker_id": "atlas"},
    ]


@pytest.mark.parametrize("support_first", [False, True])
def test_queued_write_support_preserves_each_real_presentation_and_write_snapshot(
    tmp_path, support_first
):
    from odyssey_runtime.serialization import application_result_to_response

    runtime = RuntimeComposition(core_execute=lambda *a: None, refresh_indexes=lambda: None)
    base = application_result_to_response(
        ApplicationResult("unit", ApplicationStatus.COMPLETED, (), ())
    )
    write = {**base, "affected_stable_note_ids": ["alex-fixture"]}
    support = {
        **base,
        "message": "Atenea responde sobre Notes.",
        "speaker_id": "athena_guide",
        "feedback_report": "Informe sintético revisable.",
    }
    entries = [
        {
            "unit_id": "write",
            "operation": "WRITE",
            "status": "completed",
            "error": None,
            "result": write,
        },
        {
            "unit_id": "support",
            "operation": "SUPPORT",
            "status": "completed",
            "error": None,
            "result": support,
        },
    ]
    if support_first:
        entries.reverse()
    result = runtime._queued_response(
        "mixed-write-support",
        {"operations": entries, "status": "completed", "thread_mode": "WRITE"},
    )

    assert result["message"] == "Atenea responde sobre Notes."
    assert [item["unit_id"] for item in result["presentations"]] == ["support"]
    assert result["presentations"][0]["text"] == "Atenea responde sobre Notes."
    guide = next(item for item in result["presentations"] if item["unit_id"] == "support")
    assert guide["speaker_id"] == "athena_guide"
    assert guide["feedback_report"] == "Informe sintético revisable."
    assert [item["unit_id"] for item in result["queue_operations"]] == [
        item["unit_id"] for item in entries
    ]
    assert result["note_result_snapshot"]["note_ids"] == ["alex-fixture"]


def test_factory_support_receives_durable_thread_context_without_note_stages(tmp_path, monkeypatch):
    from odyssey_runtime import composition, write_stages

    schema_path = tmp_path / "schema.json"
    schema_path.write_bytes(
        (
            Path(__file__).resolve().parents[2] / "tests/fixtures/odyssey-test-note-schema.json"
        ).read_bytes()
    )
    root = tmp_path / "vault"
    root.mkdir()
    for name, value in {
        "ODYSSEY_VAULT_ROOT": root,
        "ODYSSEY_RUNTIME_ROOT": tmp_path / "runtime",
        "ODYSSEY_STATE_ROOT": tmp_path / "state",
        "ODYSSEY_PENDING_ROOT": tmp_path / "state/pending",
        "ODYSSEY_SCHEMA_PATH": schema_path,
        "ODYSSEY_EMBEDDING_CACHE": tmp_path / "unused",
    }.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "metadata")
    observed = []

    class Adapters:
        def __init__(self, *, context_index, **kwargs):
            self.context_index = context_index
            self.provider_calls = ()

        def orfeo_unified(self, message, context):
            observed.append(("orfeo", message, list(context)))
            return {
                "units": [{"fact": None, "instructions": ["Explain that feature."]}],
                "operations": [
                    {
                        "operation": "SUPPORT",
                        "unit_index": 0,
                        "depends_on": [],
                        "requires_prior_result": False,
                    }
                ],
                "explanation": "Product help.",
            }

    class Guide:
        MODEL = "gpt-6-luna"
        last_usage = None

        def __init__(self, schema):
            self.schema = schema

        def respond(self, request, context, authorized_read_context=(), interface_language="en"):
            observed.append(("athena", request, list(context), list(authorized_read_context)))
            return {
                "message": "Here is the explanation.",
                "feedback_report": "Draft",
                "explanation": "Help.",
                "visualization_demos": [
                    "bar",
                    "line",
                    "donut",
                    "kpi",
                    "map",
                    "graph",
                    "heatmap",
                    "timeline",
                    "gantt",
                    "bubble",
                    "treemap",
                    "stacked_bar",
                    "scatter",
                ],
            }

    monkeypatch.setattr(write_stages, "GuardedWriteStageAdapters", Adapters)
    monkeypatch.setattr(write_stages, "PublicAthenaGuide", Guide)
    monkeypatch.setattr(composition, "FastEmbedTextEmbedder", lambda **kw: KeywordEmbedder())
    monkeypatch.setattr(composition, "_build_contextual_reasoner", object)
    monkeypatch.setattr(composition, "OpenAILunaWriter", object)
    monkeypatch.setattr(composition, "OpenAILunaFactSelector", object)
    monkeypatch.setattr(composition, "OpenAILunaSemanticSetSelector", object)
    monkeypatch.setattr(composition, "GitHistoryRecorder", lambda root: None)
    runtime = composition.build_runtime_from_environment()
    actor = AuthenticatedActorContext(USER_A)
    thread = "thread-support"
    runtime.create_conversation(actor, conversation_id=thread)
    runtime.append_conversation_turn(
        thread,
        "previous",
        "assistant",
        "We were discussing Notes.",
        authenticated_actor=actor,
        speaker_id="athena_guide",
        status="completed",
    )
    response = runtime.execute_product("Can you explain it?", "support-followup", thread, actor)
    assert response["status"] == "completed", response
    assert response["speaker_id"] == "athena_guide"
    assert response["message"] == "Here is the explanation."
    assert response["feedback_report"] == "Draft"
    assert response["presentations"][0]["visualization_demos"] == [
        "bar",
        "line",
        "donut",
        "kpi",
        "map",
        "graph",
        "heatmap",
        "timeline",
        "gantt",
        "bubble",
        "treemap",
        "stacked_bar",
        "scatter",
    ]
    assert "forge_proposal" not in response["presentations"][0]
    assert response["affected_stable_note_ids"] == []
    assert [row[0] for row in observed] == ["orfeo", "athena"]
    assert observed[1][1] == "Explain that feature."
    assert (
        observed[0][2]
        == observed[1][2]
        == [{"role": "assistant", "text": "We were discussing Notes.", "speaker": "Atenea"}]
    )
    assert observed[1][3] == []
    assert not list(root.rglob("*.md"))


def test_factory_support_uses_only_completed_same_request_read_evidence(tmp_path, monkeypatch):
    from odyssey_runtime import composition, write_stages
    from odyssey_runtime.insights import InsightsService

    schema_path = tmp_path / "schema.json"
    schema_path.write_bytes(
        (
            Path(__file__).resolve().parents[2] / "tests/fixtures/odyssey-test-note-schema.json"
        ).read_bytes()
    )
    root = tmp_path / "vault"
    root.mkdir()
    for name, value in {
        "ODYSSEY_VAULT_ROOT": root,
        "ODYSSEY_RUNTIME_ROOT": tmp_path / "runtime",
        "ODYSSEY_STATE_ROOT": tmp_path / "state",
        "ODYSSEY_PENDING_ROOT": tmp_path / "state/pending",
        "ODYSSEY_SCHEMA_PATH": schema_path,
        "ODYSSEY_EMBEDDING_CACHE": tmp_path / "unused",
    }.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "metadata")
    observed = []
    atlas_calls = []
    iris_calls = []

    class ObservedInsightsService(InsightsService):
        def __init__(self, **kwargs):
            super().__init__(**kwargs, iris_interpreter=lambda *args: iris_calls.append(args))

    class Adapters:
        def __init__(self, **kwargs):
            self.provider_calls = ()
            self.context_index = kwargs.get("context_index")

        def orfeo_unified(self, message, context):
            return {
                "units": [
                    {"fact": None, "instructions": ["Read the requested note."]},
                    {"fact": None, "instructions": ["Explain the retrieved note."]},
                ],
                "operations": [
                    {
                        "operation": "READ",
                        "unit_index": 0,
                        "depends_on": [],
                        "requires_prior_result": False,
                    },
                    {
                        "operation": "SUPPORT",
                        "unit_index": 1,
                        "depends_on": [0],
                        "requires_prior_result": True,
                    },
                ],
                "explanation": "A normal READ precedes dependent support.",
            }

        def luna(self, message, context, reference_time):
            return {"references": [], "explanation": "Synthetic interpretation."}

        def atlas_recovery(self, question, preparation):
            atlas_calls.append(question)
            assert preparation["operation"] == "READ"
            return {
                "status": "resolved",
                "member_ids": ["read-id"],
                "candidate_ids": [],
                "answer": "Synthetic note",
                "explanation": "Fixture READ.",
            }

        def atlas_read_selected(self, question, result):
            assert result["member_ids"] == ["read-id"]
            return ContextPackage(question, (read_item,))

    class Guide:
        MODEL = "gpt-6-luna"
        last_usage = None

        def __init__(self, schema):
            pass

        def respond(self, request, context, authorized_read_context=(), interface_language="en"):
            observed.append(list(authorized_read_context))
            return {
                "message": "Here is the requested explanation.",
                "feedback_report": None,
                "explanation": "Uses supplied evidence.",
            }

    read_item = ContextItem(
        "read-id",
        "private/path.md",
        "Synthetic note",
        "document",
        (),
        {"category": "fixture"},
        "Synthetic READ fact.",
        1.0,
    )

    monkeypatch.setattr(write_stages, "GuardedWriteStageAdapters", Adapters)
    monkeypatch.setattr(write_stages, "PublicAthenaGuide", Guide)
    monkeypatch.setattr(composition, "InsightsService", ObservedInsightsService)
    monkeypatch.setattr(composition, "FastEmbedTextEmbedder", lambda **kw: KeywordEmbedder())
    monkeypatch.setattr(composition, "_build_contextual_reasoner", object)
    monkeypatch.setattr(composition, "OpenAILunaWriter", object)
    monkeypatch.setattr(composition, "OpenAILunaFactSelector", object)
    monkeypatch.setattr(composition, "OpenAILunaSemanticSetSelector", object)
    monkeypatch.setattr(composition, "GitHistoryRecorder", lambda root: None)

    runtime = composition.build_runtime_from_environment()
    response = runtime.execute_product(
        "Read the note, then explain it.",
        "read-support",
        "thread",
        AuthenticatedActorContext(USER_A),
    )

    assert response["status"] == "completed", response
    assert observed == [
        [
            {
                "id": "read-id",
                "name": "Synthetic note",
                "type": "document",
                "tags": [],
                "properties": {"category": "fixture"},
                "content": "Synthetic READ fact.",
            }
        ]
    ]
    assert "private/path.md" not in json.dumps(observed)
    assert response["queue_operations"][0]["status"] == "completed"
    assert response["queue_operations"][1]["status"] == "completed"
    assert len([row for row in observed]) == 1
    assert len(atlas_calls) == 1
    assert not iris_calls
    assert not list(root.rglob("*.md"))


@pytest.mark.parametrize(
    ("with_support", "visual_intent", "iris_fails"),
    [(True, True, False), (False, True, False), (True, False, False), (True, True, True)],
)
def test_factory_threads_iris_chart_from_one_read_across_support_and_replay(
    tmp_path, monkeypatch, with_support, visual_intent, iris_fails
):
    from odyssey_runtime import composition, write_stages
    from odyssey_runtime.insights import InsightsService

    schema_path = tmp_path / "schema.json"
    schema_path.write_bytes(
        (
            Path(__file__).resolve().parents[2] / "tests/fixtures/odyssey-test-note-schema.json"
        ).read_bytes()
    )
    root = tmp_path / "vault"
    root.mkdir()
    write_note(
        root,
        "docs/guide.md",
        note("guide-note", "document", "Synthetic guide content.", name="Guide"),
    )
    write_note(
        root,
        "people/outsider.md",
        note("outsider", "person", "Outside the authorized READ.", name="Outsider"),
    )
    write_note(
        root,
        "docs/other.md",
        note("other-doc", "document", "Also outside the authorized READ.", name="Other"),
    )
    for name, value in {
        "ODYSSEY_VAULT_ROOT": root,
        "ODYSSEY_RUNTIME_ROOT": tmp_path / "runtime",
        "ODYSSEY_STATE_ROOT": tmp_path / "state",
        "ODYSSEY_PENDING_ROOT": tmp_path / "state/pending",
        "ODYSSEY_SCHEMA_PATH": schema_path,
        "ODYSSEY_EMBEDDING_CACHE": tmp_path / "unused",
    }.items():
        monkeypatch.setenv(name, str(value))
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "metadata")
    atlas_calls = []
    iris_calls = []
    read_item = ContextItem(
        "guide-note", "docs/guide.md", "Guide", "document", (), {}, "Synthetic guide content.", 1.0
    )
    read_sql = "SELECT type, COUNT(*) AS value FROM notes WHERE id = 'guide-note' GROUP BY type"
    iris_sql = "SELECT type, COUNT(*) AS value FROM notes GROUP BY type ORDER BY type"

    class Adapters:
        def __init__(self, *, context_index, **kwargs):
            self.context_index = context_index
            self.provider_calls = ()
            self.last_atlas_evidence = []

        def orfeo_unified(self, message, context):
            units = [{"fact": None, "instructions": ["Read the Guide note and its type."]}]
            operations = [
                {
                    "operation": "READ",
                    "unit_index": 0,
                    "depends_on": [],
                    "requires_prior_result": False,
                    "visualization_question": "Show the type of the retrieved Guide note."
                    if visual_intent
                    else None,
                }
            ]
            if with_support:
                units.append({"fact": None, "instructions": ["Explain the retrieved note."]})
                operations.append(
                    {
                        "operation": "SUPPORT",
                        "unit_index": 1,
                        "depends_on": [0],
                        "requires_prior_result": True,
                        "visualization_question": None,
                    }
                )
            return {
                "units": units,
                "operations": operations,
                "explanation": "The READ scope is limited to the selected Guide note.",
            }

        def luna(self, message, context, reference_time):
            return {"references": [], "explanation": "Synthetic interpretation."}

        def atlas_recovery(self, question, preparation):
            atlas_calls.append(question)
            output = self.context_index.query_sql(read_sql)
            self.last_atlas_evidence = [
                {
                    "tool_name": "execute_sql",
                    "sql": read_sql,
                    "output": output,
                    "tool_output": output,
                    "call_id": "synthetic-sql-call",
                }
            ]
            return {
                "status": "resolved",
                "member_ids": ["guide-note"],
                "candidate_ids": [],
                "answer": "One synthetic document was found.",
                "explanation": "Fixture READ.",
            }

        def atlas_read_selected(self, question, result):
            return ContextPackage(question, (read_item,))

    class Iris:
        def __init__(self):
            self.last_request = None
            self.last_response = None
            self.last_usage = None
            self.last_latency_ms = None
            self.last_error = None

        def __call__(self, question, atlas_result, evidence, schema, clock):
            iris_calls.append((question, list(evidence)))
            self.last_request = {"model": "synthetic-iris-model", "reasoning": {"effort": "low"}}
            self.last_latency_ms = 1.25
            if iris_fails:
                self.last_error = {"type": "SyntheticProviderError"}
                raise RuntimeError("synthetic Iris failure")
            output = {
                "status": "ready",
                "explanation": "One document appears in the workspace index.",
                "sql": iris_sql,
                "chart": {
                    "type": "bar",
                    "title": "Notes by type",
                    "x_column": "type",
                    "value_column": "value",
                    "series_column": None,
                    "x_label": "Type",
                    "value_label": "Notes",
                    "unit": "",
                },
            }
            self.last_usage = {"input_tokens": 9, "output_tokens": 3}
            self.last_response = json.dumps(output)
            return output

    real_insights_service = InsightsService

    class SyntheticInsightsService(real_insights_service):
        def __init__(self, **kwargs):
            super().__init__(**kwargs, iris_interpreter=Iris())

    class Guide:
        MODEL = "gpt-6-luna"
        last_usage = None

        def __init__(self, schema):
            pass

        def respond(self, request, context, authorized_read_context=(), interface_language="en"):
            assert [item["id"] for item in authorized_read_context] == ["guide-note"]
            assert authorized_read_context == [
                {
                    "id": "guide-note",
                    "name": "Guide",
                    "type": "document",
                    "tags": [],
                    "properties": {},
                    "content": "Synthetic guide content.",
                }
            ]
            return {
                "message": "The notes are all documents.",
                "feedback_report": None,
                "explanation": "Uses the completed READ.",
            }

    monkeypatch.setattr(composition, "InsightsService", SyntheticInsightsService)
    monkeypatch.setattr(write_stages, "GuardedWriteStageAdapters", Adapters)
    monkeypatch.setattr(write_stages, "PublicAthenaGuide", Guide)
    monkeypatch.setattr(composition, "FastEmbedTextEmbedder", lambda **kw: KeywordEmbedder())
    monkeypatch.setattr(composition, "_build_contextual_reasoner", object)
    monkeypatch.setattr(composition, "OpenAILunaWriter", object)
    monkeypatch.setattr(composition, "OpenAILunaFactSelector", object)
    monkeypatch.setattr(composition, "OpenAILunaSemanticSetSelector", object)
    monkeypatch.setattr(composition, "GitHistoryRecorder", lambda root: None)

    runtime = composition.build_runtime_from_environment()
    runtime.refresh_indexes()
    actor = AuthenticatedActorContext(USER_A)
    thread = "thread-iris-read"
    request_id = "read-iris-support" if with_support else "read-iris-only"
    request_text = (
        "Read the Guide note and show its type, then explain it."
        if with_support and visual_intent
        else "Read the Guide note and show its type."
        if visual_intent
        else "Read the Guide note."
    )
    runtime.create_conversation(actor, conversation_id=thread)
    original_notes = {path: path.read_bytes() for path in root.rglob("*.md")}
    response = runtime.execute_product(request_text, request_id, thread, actor)

    assert response["status"] == "completed", response
    assert len(atlas_calls) == 1
    assert len(iris_calls) == int(visual_intent)
    if visual_intent and not iris_fails:
        visual_item = next(
            item for item in response["presentations"] if item.get("speaker_id") == "iris"
        )
        visual = visual_item["visualization"]
        assert visual["rows"] == [["document", 1]]
        assert visual["origin"] == "Atlas READ evidence"
        assert visual["scope"] == "rows materialized by this READ"
        assert visual["explanation"] == "One document appears in the workspace index."
        assert visual["chart"]["type"] == "bar"
        assert visual["workspace"] == runtime.insights_service.workspace_id
    elif visual_intent:
        unavailable = next(item for item in response["presentations"] if item.get("visualization"))
        assert unavailable["visualization"] == {"state": "unavailable"}
        assert "One synthetic document was found." in response["message"]
    else:
        assert all(item.get("speaker_id") != "iris" for item in response.get("presentations", []))
    iris_stages = [stage for stage in response["operational"]["stages"] if stage["name"] == "iris"]
    assert len(iris_stages) == int(visual_intent)
    if visual_intent:
        assert iris_stages[0]["outcome"] == ("failed" if iris_fails else "completed")
        provider_call = iris_stages[0]["provider_calls"][0]
        assert provider_call["outcome"] == ("failed" if iris_fails else "completed")
        assert provider_call["model"] == "synthetic-iris-model"
        assert provider_call["reasoning_effort"] == "low"
        assert provider_call["duration_ms"] == 1.25
        assert provider_call.get("usage") == (
            None if iris_fails else {"input_tokens": 9, "output_tokens": 3}
        )
        assert iris_stages[0].get("estimated_cost_usd") is None
        journey = runtime.product_progress(request_id, actor)
        assert "iris" in journey["details"]
        assert any(stage["name"] == "iris" for stage in journey["observed_stages"])
    assert "SELECT type" not in json.dumps(response)
    assert not list((tmp_path / "state").rglob("insights/*.json"))
    dashboard = runtime.insights("dashboard", {}, actor)
    assert {widget["kind"] for widget in dashboard["widgets"]} == {
        "created_30_days",
        "by_type",
        "most_referenced",
        "total",
    }
    assert {path: path.read_bytes() for path in root.rglob("*.md")} == original_notes

    runtime.append_conversation_turn(
        thread,
        request_id,
        "assistant",
        response["message"],
        "completed",
        authenticated_actor=actor,
        presentations=response["presentations"],
    )
    restored = runtime.load_conversation(thread, actor, limit=1)
    replay = runtime.execute_product(request_text, request_id, thread, actor)
    if visual_intent:
        replay_iris = [
            stage for stage in replay["operational"]["stages"] if stage["name"] == "iris"
        ]
        assert replay_iris == iris_stages
    if visual_intent and not iris_fails:
        restored_visual = next(
            item
            for item in restored["turns"][-1]["presentations"]
            if item.get("speaker_id") == "iris"
        )["visualization"]
        replay_visual = next(
            item for item in replay["presentations"] if item.get("speaker_id") == "iris"
        )["visualization"]
        assert restored_visual == visual == replay_visual
    assert len(atlas_calls) == 1
    assert len(iris_calls) == int(visual_intent)


def test_athena_dependency_projection_ignores_failed_read_and_write_results():
    from odyssey_runtime.composition import _authorized_read_context_from_result

    retrieval = {
        "items": [
            {
                "id": "n1",
                "primary_name": "Note",
                "type": "document",
                "tags": [],
                "metadata": {},
                "content": "READ fact.",
            }
        ],
        "related_items": [],
    }
    completed_read = {
        "status": "completed",
        "actions": [{"kind": "retrieve", "status": "completed", "retrieval": retrieval}],
    }
    assert _authorized_read_context_from_result(completed_read) == [
        {
            "id": "n1",
            "name": "Note",
            "type": "document",
            "tags": [],
            "properties": {},
            "content": "READ fact.",
        }
    ]
    failed_read = {
        "status": "failed",
        "actions": [{"kind": "retrieve", "status": "completed", "retrieval": retrieval}],
    }
    completed_write = {
        "status": "completed",
        "actions": [{"kind": "write", "status": "completed", "retrieval": retrieval}],
    }
    assert _authorized_read_context_from_result(failed_read) == []
    assert _authorized_read_context_from_result(completed_write) == []


def test_failed_read_strips_internal_iris_sql_and_records_not_called():
    from odyssey_core.application import ApplicationResult, ApplicationStatus
    from odyssey_runtime.composition import _present_read_visualizations

    result = ApplicationResult(
        "failed-read",
        ApplicationStatus.FAILED,
        (
            ActionResult(
                0,
                "retrieve",
                ActionStatus.FAILED,
                apolo={
                    "visualization_question": "Show the selected values.",
                    "visualization_sql_evidence": [{"arguments": {"sql": "SELECT secret"}}],
                    "visualization_atlas_result": {"answer": "internal"},
                    "answer": "The READ failed.",
                },
            ),
        ),
        (),
    )
    projected = _present_read_visualizations(result, None, actor_id="synthetic-actor")
    apolo = projected.action_results[0].apolo
    assert apolo == {"answer": "The READ failed."}
    assert projected.operational.stages[-1].name == "iris"
    assert projected.operational.stages[-1].outcome.value == "not_called"


def test_athena_forge_proposal_is_limited_to_active_schema_scopes():
    from odyssey_runtime.composition import _validated_forge_proposal

    schema = {
        "types": [
            {"id": "person", "properties": [{"id": "birth_date"}]},
            {"id": "calendar_day", "managed_by": "calendar", "properties": []},
        ]
    }
    assert _validated_forge_proposal(
        {"scope": {"kind": "create_type", "type_id": None, "property_id": None}}, schema
    ) == {"scope": {"kind": "create_type"}}
    assert _validated_forge_proposal(
        {"scope": {"kind": "edit_type", "type_id": "person", "property_id": None}}, schema
    ) == {"scope": {"kind": "edit_type", "type_id": "person"}}
    assert _validated_forge_proposal(
        {"scope": {"kind": "create_property", "type_id": "person", "property_id": None}}, schema
    ) == {"scope": {"kind": "create_property", "type_id": "person"}}
    assert _validated_forge_proposal(
        {"scope": {"kind": "edit_property", "type_id": "person", "property_id": "birth_date"}},
        schema,
    ) == {"scope": {"kind": "edit_property", "type_id": "person", "property_id": "birth_date"}}
    assert _validated_forge_proposal(
        {"scope": {"kind": "edit_property", "type_id": "person", "property_id": "missing"}}, schema
    ) == {"scope": None}
    assert _validated_forge_proposal(
        {"scope": {"kind": "edit_type", "type_id": "calendar_day", "property_id": None}}, schema
    ) == {"scope": None}
    assert _validated_forge_proposal(
        {"scope": {"kind": "create_type", "actor": "forged"}}, schema
    ) == {"scope": None}
