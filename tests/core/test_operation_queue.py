from __future__ import annotations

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
