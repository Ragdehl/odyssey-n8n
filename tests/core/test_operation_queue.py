from __future__ import annotations

import hashlib
import json

import pytest

from odyssey_core.operation_queue import OperationQueue, QueuedOperation, QueueStatus


def _receive(queue: OperationQueue, request_id: str, message: str) -> None:
    queue.receive("space-a", request_id, message, f"fp-{request_id}")
    queue.start_preparation("space-a", request_id)


def _prepare(queue: OperationQueue, request_id: str, *rows: QueuedOperation) -> None:
    queue.prepare("space-a", request_id, rows, explanation="synthetic explanation")


def _op(
    request_id: str, unit_id: str, *, deps: tuple[str, ...] = (), priority: int = 0
) -> QueuedOperation:
    return QueuedOperation(
        request_id, unit_id, "WRITE", {"unit": unit_id}, deps, bool(deps), priority
    )


def test_receipt_order_survives_out_of_order_preparation_and_new_arrival_during_execution(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    assert queue.receive("space-a", "r1", "first", "fp-r1") == 1
    queue.start_preparation("space-a", "r1")
    queue.receive("space-a", "r2", "second", "fp-r2")
    queue.start_preparation("space-a", "r2")
    _prepare(queue, "r2", _op("r2", "u2"))
    assert queue.claim_next("space-a") is None
    _prepare(queue, "r1", _op("r1", "u1"))
    first = queue.claim_next("space-a")
    assert (first.request_id, first.unit_id) == ("r1", "u1")
    queue.receive("space-a", "r3", "third", "fp-r3")
    assert queue.claim_next("space-a") is None
    queue.finish("space-a", "r1", "u1", {"visible": True})
    second = queue.claim_next("space-a")
    assert (second.request_id, second.unit_id) == ("r2", "u2")


def test_fifo_ignores_priority_and_dependency_consumes_actual_previous_result(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    _receive(queue, "r1", "two writes")
    _prepare(
        queue, "r1", _op("r1", "u1", priority=-50), _op("r1", "u2", deps=("u1",), priority=100)
    )
    first = queue.claim_next("space-a")
    queue.finish("space-a", "r1", "u1", {"note_id": "n-1", "indexed": True})
    second = queue.claim_next("space-a")
    assert first.unit_id == "u1" and second.unit_id == "u2"
    assert second.dependency_results == {"u1": {"indexed": True, "note_id": "n-1"}}


def test_read_dependencies_are_request_and_workspace_scoped(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    request_ids = [
        hashlib.sha256(json.dumps([actor, "same"], ensure_ascii=False).encode()).hexdigest()
        for actor in ("actor-a", "actor-b")
    ]
    for request_id in request_ids:
        _receive(queue, request_id, "READ then SUPPORT")
        _prepare(
            queue,
            request_id,
            QueuedOperation(request_id, "read", "READ", {}, (), False),
            QueuedOperation(request_id, "support", "SUPPORT", {}, ("read",), True),
        )
    first_read = queue.claim_next("space-a")
    assert first_read.request_id == request_ids[0] and first_read.unit_id == "read"
    queue.finish("space-a", first_read.request_id, "read", {"status": "completed", "fact": "A"})
    first_support = queue.claim_next("space-a")
    assert first_support.request_id == request_ids[0]
    assert first_support.dependency_results == {"read": {"status": "completed", "fact": "A"}}
    queue.finish("space-a", first_support.request_id, "support", {"status": "completed"})
    second_read = queue.claim_next("space-a")
    assert second_read.request_id == request_ids[1] and second_read.dependency_results == {}
    queue.finish("space-a", second_read.request_id, "read", {"status": "completed", "fact": "B"})
    second_support = queue.claim_next("space-a")
    assert second_support.request_id == request_ids[1]
    assert second_support.dependency_results == {"read": {"status": "completed", "fact": "B"}}
    assert queue.claim_next("other-workspace") is None


def test_repeated_search_operation_can_observe_prior_write_result_only_after_completion(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    _receive(queue, "r1", "write then read")
    _prepare(
        queue, "r1", _op("r1", "write"), QueuedOperation("r1", "read", "READ", {}, ("write",), True)
    )
    visible_index: dict[str, str] = {}
    write = queue.claim_next("space-a")
    assert write.operation == "WRITE"
    # Synthetic Core/Writer effect plus index refresh happens before the durable completion mark.
    visible_index["n1"] = "Mara inició Roble"
    queue.finish("space-a", "r1", "write", {"note_id": "n1", "indexed": True})
    read = queue.claim_next("space-a")
    assert read.operation == "READ"
    assert read.dependency_results["write"]["indexed"] is True
    observed = [text for text in visible_index.values() if "Roble" in text]
    assert observed == ["Mara inició Roble"]


def test_error_and_clarification_do_not_block_independent_later_request(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    _receive(queue, "r1", "dependent and independent")
    _prepare(
        queue,
        "r1",
        _op("r1", "needs-result"),
        _op("r1", "dependent", deps=("needs-result",)),
        _op("r1", "independent"),
    )
    _receive(queue, "r2", "after clarification")
    queue.clarify("space-a", "r2", "needs user input")
    assert queue.claim_next("space-a").unit_id == "needs-result"
    queue.fail_operation("space-a", "r1", "needs-result", "effect failed")
    independent = queue.claim_next("space-a")
    assert independent.unit_id == "independent"
    queue.finish("space-a", "r1", "independent", {"ok": True})
    assert queue.claim_next("space-a") is None
    assert queue.status("space-a", "r1")["operations"][1]["status"] == "clarification"

    queue2 = OperationQueue(tmp_path / "second.sqlite3")
    _receive(queue2, "c1", "clarification")
    queue2.clarify("space-a", "c1", "clarify")
    _receive(queue2, "c2", "independent")
    _prepare(queue2, "c2", _op("c2", "u"))
    assert queue2.claim_next("space-a").request_id == "c2"


def test_request_id_replay_is_idempotent_and_conflict_is_rejected(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    first = queue.receive("space-a", "r1", "hello", "same")
    assert queue.receive("space-a", "r1", "hello", "same") == first
    try:
        queue.receive("space-a", "r1", "different", "different")
    except Exception as error:
        assert "conflicts" in str(error)
    else:
        raise AssertionError("conflicting request ID should fail")


def test_cancel_is_actor_receipt_bound_idempotent_and_durable_before_preparation(tmp_path):
    path = tmp_path / "queue.sqlite3"
    queue = OperationQueue(path)
    queue.receive(
        "space-a",
        "actor-request",
        "synthetic",
        "fp",
        receipt={"conversation_id": "thread-a", "actor": "actor-a"},
    )
    assert queue.request_cancel("space-a", "actor-request", "wrong-thread") == "not_found"
    assert queue.request_cancel("space-a", "actor-request", "thread-a") == "cancelled"
    assert queue.request_cancel("space-a", "actor-request", "thread-a") == "cancelled"
    assert queue.claim_preparation("space-a", parallelism=2) is None
    reopened = OperationQueue(path)
    assert reopened.status("space-a", "actor-request")["status"] == "cancelled"
    assert reopened.claim_next("space-a") is None


def test_cancel_preparing_wins_atomically_against_late_prepare_without_global_error(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    queue.receive("space-a", "r1", "synthetic", "fp", receipt={"conversation_id": "thread-a"})
    assert queue.claim_preparation("space-a", parallelism=1) == "r1"
    assert queue.request_cancel("space-a", "r1", "thread-a") == "requested"
    # The in-flight planner still owns its preparation slot until it returns.
    queue.receive("space-a", "r2", "later", "fp2", receipt={"conversation_id": "thread-b"})
    assert queue.claim_preparation("space-a", parallelism=1) is None
    _prepare(queue, "r1", _op("r1", "u1"))
    state = queue.status("space-a", "r1")
    assert state["status"] == "cancelled"
    assert state["error"] is None
    assert queue.claim_next("space-a") is None
    assert queue.claim_preparation("space-a", parallelism=1) == "r2"


def test_cancel_and_canonical_effect_boundary_are_serialized(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    queue.receive("space-a", "r1", "synthetic", "fp", receipt={"conversation_id": "thread-a"})
    queue.start_preparation("space-a", "r1")
    _prepare(queue, "r1", _op("r1", "u1"), _op("r1", "u2"))
    assert queue.claim_next("space-a").unit_id == "u1"
    assert queue.cancellation_boundary("space-a", "r1") is True
    assert queue.request_cancel("space-a", "r1", "thread-a") == "requested"
    assert queue.cancellation_boundary("space-a", "r1") is False
    queue.finish(
        "space-a", "r1", "u1", {"affected_stable_note_ids": ["note-1"]}, cancelled_at_boundary=True
    )
    state = queue.status("space-a", "r1")
    assert state["status"] == "cancelled"
    assert [row["status"] for row in state["operations"]] == ["completed", "cancelled"]
    assert queue.request_cancel("space-a", "r1", "thread-a") == "cancelled"


@pytest.mark.parametrize("terminal", ["failure", "clarification", "restart"])
def test_cancelled_request_never_reclaims_later_unit_after_uncertain_terminal(tmp_path, terminal):
    path = tmp_path / f"{terminal}.sqlite3"
    queue = OperationQueue(path)
    queue.receive("space-a", "r1", "synthetic", "fp", receipt={"conversation_id": "thread-a"})
    queue.start_preparation("space-a", "r1")
    _prepare(queue, "r1", _op("r1", "first"), _op("r1", "later"))
    assert queue.claim_next("space-a").unit_id == "first"
    assert queue.request_cancel("space-a", "r1", "thread-a") == "requested"
    if terminal == "failure":
        queue.fail_operation("space-a", "r1", "first", "uncertain", index_uncertain=True)
    elif terminal == "clarification":
        queue.clarify_operation("space-a", "r1", "first", "needs user input")
    else:
        queue = OperationQueue(path)
    state = queue.status("space-a", "r1")
    assert state["status"] in {"error", "clarification", "cancelled"}
    assert state["operations"][1]["status"] == "cancelled"
    if terminal == "failure":
        assert state["operations"][0]["index_reconciliation_required"] is True
        assert state["error"] == "uncertain"
    assert queue.claim_next("space-a") is None


def test_cancel_after_successful_unit_prevents_next_unit_and_keeps_effect(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    queue.receive("space-a", "r1", "synthetic", "fp", receipt={"conversation_id": "thread-a"})
    queue.start_preparation("space-a", "r1")
    _prepare(queue, "r1", _op("r1", "first"), _op("r1", "later"))
    first = queue.claim_next("space-a")
    queue.finish("space-a", "r1", first.unit_id, {"affected_stable_note_ids": ["note-1"]})
    assert queue.request_cancel("space-a", "r1", "thread-a") == "cancelled"
    assert queue.claim_next("space-a") is None
    state = queue.status("space-a", "r1")
    assert state["operations"][0]["result"]["affected_stable_note_ids"] == ["note-1"]
    assert state["operations"][1]["status"] == "cancelled"


def test_late_cancel_after_last_unit_reports_too_late_and_keeps_completion(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    queue.receive("space-a", "r1", "synthetic", "fp", receipt={"conversation_id": "thread-a"})
    queue.start_preparation("space-a", "r1")
    _prepare(queue, "r1", _op("r1", "u1"))
    assert queue.claim_next("space-a").unit_id == "u1"
    queue.finish("space-a", "r1", "u1", {"affected_stable_note_ids": ["note-1"]})
    assert queue.request_cancel("space-a", "r1", "thread-a") == "too_late"
    assert queue.status("space-a", "r1")["status"] == "completed"


def test_thread_mode_is_projected_from_orfeo_operation_decisions(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    _receive(queue, "r1", "read plus write")
    _prepare(queue, "r1", QueuedOperation("r1", "read", "READ", {}), _op("r1", "write"))
    assert queue.status("space-a", "r1")["thread_mode"] == "mixed"


def test_earlier_read_decision_rejects_later_prepared_write_after_race(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    receipt = {"actor": "actor-a", "conversation_id": "thread-a"}
    queue.receive("space-a", "read", "read", "fp-read", receipt=receipt)
    queue.receive("space-a", "write", "write", "fp-write", receipt=receipt)
    assert queue.claim_preparation("space-a", parallelism=2) == "read"
    assert queue.claim_preparation("space-a", parallelism=2) == "write"
    _prepare(queue, "write", _op("write", "write-unit"))
    _prepare(queue, "read", QueuedOperation("read", "read-unit", "READ", {}))
    assert queue.status("space-a", "write")["status"] == "clarification"
    assert queue.status("space-a", "write")["operations"][0]["error"] == (
        "READ_THREAD_WRITE_REQUIRES_NEW_THREAD"
    )
    assert queue.claim_next("space-a").request_id == "read"
    queue.finish("space-a", "read", "read-unit", {"answer": "synthetic"})
    assert queue.claim_next("space-a") is None


def test_restart_preserves_prepared_work_but_quarantines_uncertain_effect(tmp_path):
    path = tmp_path / "queue.sqlite3"
    queue = OperationQueue(path)
    _receive(queue, "r1", "prepared")
    _prepare(queue, "r1", _op("r1", "u1"))
    _receive(queue, "r2", "in flight")
    _prepare(queue, "r2", _op("r2", "u2"))
    queue.claim_next("space-a")
    restarted = OperationQueue(path)
    assert restarted.status("space-a", "r1")["status"] == QueueStatus.ERROR
    assert (
        restarted.status("space-a", "r1")["operations"][0]["error"]
        == "effect_uncertain_after_restart"
    )

    clean_path = tmp_path / "prepared.sqlite3"
    clean = OperationQueue(clean_path)
    _receive(clean, "p", "prepared")
    _prepare(clean, "p", _op("p", "u"))
    reopened = OperationQueue(clean_path)
    assert reopened.claim_next("space-a").unit_id == "u"


def test_failed_dependency_only_is_settled_and_does_not_leave_fifo_head_stuck(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    _receive(queue, "r1", "dependent chain")
    _prepare(
        queue,
        "r1",
        _op("r1", "first"),
        _op("r1", "second", deps=("first",)),
        _op("r1", "third", deps=("second",)),
    )
    assert queue.claim_next("space-a").unit_id == "first"
    queue.fail_operation("space-a", "r1", "first", "effect failed")
    assert queue.claim_next("space-a") is None
    result = queue.status("space-a", "r1")
    assert result["status"] == "error"
    assert [op["status"] for op in result["operations"]] == [
        "error",
        "clarification",
        "clarification",
    ]
    _receive(queue, "r2", "later request")
    _prepare(queue, "r2", _op("r2", "later"))
    assert queue.claim_next("space-a").request_id == "r2"


def test_restart_does_not_discard_independent_prepared_units(tmp_path):
    path = tmp_path / "queue.sqlite3"
    queue = OperationQueue(path)
    _receive(queue, "r1", "first in flight")
    _prepare(
        queue,
        "r1",
        _op("r1", "first"),
        _op("r1", "dependent", deps=("first",)),
        _op("r1", "independent"),
    )
    _receive(queue, "r2", "preparation interrupted")
    assert queue.claim_next("space-a").unit_id == "first"
    restarted = OperationQueue(path)
    assert restarted.status("space-a", "r2")["status"] == "received"
    assert restarted.claim_next("space-a").unit_id == "independent"
    restarted.finish("space-a", "r1", "independent", {"ok": True})
    assert restarted.status("space-a", "r1")["status"] == "error"
    assert restarted.claim_next("space-a") is None


def test_unit_clarification_keeps_independent_work_and_terminal_attention(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    _receive(queue, "r1", "needs clarification")
    _prepare(
        queue,
        "r1",
        _op("r1", "first"),
        _op("r1", "dependent", deps=("first",)),
        _op("r1", "independent"),
    )
    assert queue.claim_next("space-a").unit_id == "first"
    queue.clarify_operation("space-a", "r1", "first", "Which entity?")
    assert queue.claim_next("space-a").unit_id == "independent"
    queue.finish("space-a", "r1", "independent", {"ok": True})
    assert queue.status("space-a", "r1")["status"] == "clarification"
    assert queue.claim_next("space-a") is None


def test_preparation_claims_are_durable_and_capacity_is_configurable(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    for i in range(3):
        queue.receive("space-a", str(i), f"message {i}", f"fingerprint {i}", receipt={"id": i})
    assert queue.claim_preparation("space-a", parallelism=2) == "0"
    assert queue.claim_preparation("space-a", parallelism=2) == "1"
    assert queue.claim_preparation("space-a", parallelism=2) is None
    assert queue.receipt("space-a", "1") == {"id": 1, "message": "message 1"}
    queue.fail_preparation("space-a", "0", "failure")
    assert queue.claim_preparation("space-a", parallelism=2) == "2"


def test_restart_terminalizes_cancelled_preparation_but_reclaims_uncancelled_requests(tmp_path):
    path = tmp_path / "queue.sqlite3"
    queue = OperationQueue(path)
    queue.receive(
        "space-a",
        "cancelled",
        "cancel this",
        "fp-cancelled",
        receipt={"actor": "synthetic", "conversation_id": "thread-a"},
    )
    queue.start_preparation("space-a", "cancelled")
    assert queue.request_cancel("space-a", "cancelled", "thread-a") == "requested"
    queue.receive(
        "space-a",
        "continue",
        "continue this",
        "fp-continue",
        receipt={"actor": "synthetic", "conversation_id": "thread-b"},
    )
    queue.start_preparation("space-a", "continue")

    restarted = OperationQueue(path)
    cancelled = restarted.status("space-a", "cancelled")
    assert cancelled["status"] == "cancelled"
    assert cancelled["cancel_requested"] is True
    assert restarted.receipt("space-a", "cancelled") == {
        "actor": "synthetic",
        "conversation_id": "thread-a",
        "message": "cancel this",
    }
    # Recovery/progress readers see the same durable terminal state; no provider claim is made.
    assert restarted.claim_preparation("space-a", parallelism=1) == "continue"
    assert restarted.claim_preparation("space-a", parallelism=1) is None
    assert restarted.status("space-a", "cancelled")["status"] == "cancelled"


def test_fail_preparation_after_cancel_preserves_real_failure_and_releases_slot(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    queue.receive(
        "space-a",
        "cancelled-error",
        "request",
        "fp",
        receipt={"conversation_id": "thread"},
    )
    queue.start_preparation("space-a", "cancelled-error")
    assert queue.request_cancel("space-a", "cancelled-error", "thread") == "requested"
    # The in-flight preparation retains its slot until its provider call exits with an error.
    queue.receive("space-a", "other", "other", "fp-other")
    assert queue.claim_preparation("space-a", parallelism=1) is None
    queue.fail_preparation("space-a", "cancelled-error", "actual provider failure")
    assert queue.status("space-a", "cancelled-error")["status"] == "error"
    assert queue.claim_preparation("space-a", parallelism=1) == "other"


def test_unsettled_work_reports_only_nonterminal_requests(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    assert queue.has_unsettled_work("space-a") is False
    _receive(queue, "r1", "synthetic write")
    assert queue.has_unsettled_work("space-a") is True
    _prepare(queue, "r1", _op("r1", "u1"))
    assert queue.has_unsettled_work("space-a") is True
    operation = queue.claim_next("space-a")
    queue.finish("space-a", "r1", operation.unit_id, {"ok": True})
    assert queue.has_unsettled_work("space-a") is False


@pytest.mark.parametrize(
    "operations,expected",
    [
        (("SUPPORT",), "unknown"),
        (("READ", "SUPPORT"), "READ"),
        (("SUPPORT", "WRITE"), "WRITE"),
        (("READ", "WRITE", "SUPPORT"), "mixed"),
    ],
)
def test_support_is_neutral_for_existing_note_thread_modes(tmp_path, operations, expected):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    _receive(queue, "r1", "request")
    _prepare(
        queue, "r1", *(QueuedOperation("r1", str(i), op, {}) for i, op in enumerate(operations))
    )
    assert queue.status("space-a", "r1")["thread_mode"] == expected


def test_support_cannot_bypass_existing_read_thread_write_boundary(tmp_path):
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    receipt = {"actor": "actor-a", "conversation_id": "thread-a"}
    for rid, names in [("read", ["READ"]), ("help", ["SUPPORT"]), ("mixed", ["WRITE", "SUPPORT"])]:
        queue.receive("space-a", rid, rid, f"fp-{rid}", receipt=receipt)
        queue.start_preparation("space-a", rid)
        _prepare(
            queue, rid, *(QueuedOperation(rid, str(i), name, {}) for i, name in enumerate(names))
        )
    state = queue.status("space-a", "mixed")
    assert state["thread_mode"] == "WRITE"
    assert state["status"] == "clarification"
    assert state["operations"][0]["error"] == "READ_THREAD_WRITE_REQUIRES_NEW_THREAD"
