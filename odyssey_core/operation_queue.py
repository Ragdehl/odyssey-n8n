"""Durable FIFO operation queue for one Odyssey notes space.

This is operational state, separate from knowledge Markdown and from the legacy
post-execution PendingWorkRepository. SQLite serializes queue transitions; one runtime consumer
must call ``claim_next`` for a notes space. Claimed work is never retried automatically after a
restart because its physical effect may be uncertain.
"""

from __future__ import annotations

import json
import os
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any


class QueueStatus(StrEnum):
    RECEIVED = "received"
    PREPARING = "preparing"
    PREPARED = "prepared"
    EXECUTING = "executing"
    COMPLETED = "completed"
    CLARIFICATION = "clarification"
    ERROR = "error"
    CANCELLED = "cancelled"


@dataclass(frozen=True, slots=True)
class QueuedOperation:
    request_id: str
    unit_id: str
    operation: str
    payload: Mapping[str, Any]
    depends_on: tuple[str, ...] = ()
    requires_prior_result: bool = False
    priority: int = 0
    dependency_results: Mapping[str, Mapping[str, Any]] | None = None


class OperationQueueError(RuntimeError):
    """Invalid or unsafe durable queue transition."""


class OperationQueue:
    """Persist request receipt order and deterministically execute prepared units FIFO."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript(
                """
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS queue_requests (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    request_fingerprint TEXT NOT NULL,
                    message TEXT NOT NULL,
                    receipt_json TEXT,
                    preparation_evidence TEXT,
                    status TEXT NOT NULL,
                    explanation TEXT,
                    error TEXT,
                    UNIQUE(workspace, request_id)
                );
                CREATE INDEX IF NOT EXISTS queue_requests_order
                    ON queue_requests(workspace, sequence);
                CREATE TABLE IF NOT EXISTS queue_operations (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    workspace TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    unit_id TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    payload TEXT NOT NULL,
                    depends_on TEXT NOT NULL,
                    requires_prior_result INTEGER NOT NULL,
                    priority INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'prepared',
                    result TEXT,
                    error TEXT,
                    index_reconciliation_required INTEGER NOT NULL DEFAULT 0,
                    UNIQUE(workspace, request_id, unit_id),
                    FOREIGN KEY(workspace, request_id)
                        REFERENCES queue_requests(workspace, request_id)
                );
                CREATE INDEX IF NOT EXISTS queue_operations_order
                    ON queue_operations(workspace, sequence);
                """
            )
            columns = {row[1] for row in db.execute("PRAGMA table_info(queue_requests)")}
            for column in ("receipt_json", "preparation_evidence"):
                if column not in columns:
                    db.execute(f"ALTER TABLE queue_requests ADD COLUMN {column} TEXT")
            if "cancel_requested" not in columns:
                db.execute(
                    "ALTER TABLE queue_requests ADD COLUMN cancel_requested INTEGER NOT NULL DEFAULT 0"
                )
            if "thread_mode" not in columns:
                db.execute(
                    "ALTER TABLE queue_requests ADD COLUMN thread_mode TEXT NOT NULL DEFAULT 'unknown'"
                )
            operation_columns = {
                row[1] for row in db.execute("PRAGMA table_info(queue_operations)")
            }
            if "index_reconciliation_required" not in operation_columns:
                db.execute(
                    "ALTER TABLE queue_operations ADD COLUMN index_reconciliation_required INTEGER NOT NULL DEFAULT 0"
                )
            # Any in-flight effect at process death is uncertain. Quarantine it, never replay it.
            db.execute("BEGIN IMMEDIATE")
            interrupted = db.execute(
                "SELECT workspace,request_id FROM queue_requests WHERE status='executing'"
            ).fetchall()
            db.execute(
                "UPDATE queue_operations SET status='error', error='effect_uncertain_after_restart', index_reconciliation_required=1 "
                "WHERE status='executing'"
            )
            for row in interrupted:
                db.execute(
                    "UPDATE queue_requests SET error='effect_uncertain_after_restart' WHERE workspace=? AND request_id=?",
                    (row["workspace"], row["request_id"]),
                )
                self._settle_request(db, row["workspace"], row["request_id"])
            # Uncancelled preparation may be retried after restart. A durable cancellation is
            # terminal because preparation has no note effects and must never reach the provider.
            db.execute(
                "UPDATE queue_requests SET status='cancelled' WHERE status='preparing' AND cancel_requested=1"
            )
            db.execute(
                "UPDATE queue_requests SET status='received' WHERE status='preparing' AND cancel_requested=0"
            )
            db.commit()
        # Queue rows include the original request needed for recovery. Keep the durable state
        # private to the runtime account, matching other actor-scoped operational state.
        os.chmod(self.path, 0o600)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        return db

    def receive(
        self,
        workspace: str,
        request_id: str,
        message: str,
        fingerprint: str,
        *,
        receipt: Mapping[str, Any] | None = None,
    ) -> int:
        """Durably record arrival before any preparation stage runs; repeated IDs are idempotent."""
        if not all(
            isinstance(value, str) and value
            for value in (workspace, request_id, message, fingerprint)
        ):
            raise OperationQueueError("invalid request receipt")
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT sequence, request_fingerprint, message FROM queue_requests WHERE workspace=? AND request_id=?",
                (workspace, request_id),
            ).fetchone()
            if row:
                if row["request_fingerprint"] != fingerprint or row["message"] != message:
                    raise OperationQueueError("request ID conflicts with existing receipt")
                db.commit()
                return int(row["sequence"])
            cursor = db.execute(
                "INSERT INTO queue_requests(workspace,request_id,request_fingerprint,message,status,receipt_json) VALUES(?,?,?,?,?,?)",
                (
                    workspace,
                    request_id,
                    fingerprint,
                    message,
                    QueueStatus.RECEIVED.value,
                    json.dumps(dict(receipt), ensure_ascii=False) if receipt is not None else None,
                ),
            )
            db.commit()
            return int(cursor.lastrowid)

    def claim_preparation(self, workspace: str, *, parallelism: int) -> str | None:
        """Claim the oldest received request while preparation capacity is available."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            count = db.execute(
                "SELECT count(*) FROM queue_requests WHERE workspace=? AND status='preparing'",
                (workspace,),
            ).fetchone()[0]
            if count >= parallelism:
                db.commit()
                return None
            row = db.execute(
                "SELECT request_id FROM queue_requests WHERE workspace=? AND status='received' ORDER BY sequence LIMIT 1",
                (workspace,),
            ).fetchone()
            if row is None:
                db.commit()
                return None
            db.execute(
                "UPDATE queue_requests SET status='preparing' WHERE workspace=? AND request_id=?",
                (workspace, row[0]),
            )
            db.commit()
            return str(row[0])

    def receipt(self, workspace: str, request_id: str) -> dict[str, Any]:
        """Return server-owned delivery context for recovery; never exposed as Atlas data."""
        with self._connect() as db:
            row = db.execute(
                "SELECT message,receipt_json FROM queue_requests WHERE workspace=? AND request_id=?",
                (workspace, request_id),
            ).fetchone()
            if row is None or row["receipt_json"] is None:
                raise OperationQueueError("delivery receipt context is unavailable")
            return {**json.loads(row["receipt_json"]), "message": row["message"]}

    def request_cancel(self, workspace: str, request_id: str, conversation_id: str) -> str:
        """Durably request cancellation for the matching conversation receipt.

        ``not_received`` is deliberately distinct from cancellation: the product request may be
        between browser submission and durable queue receipt, so the caller may retry briefly.
        """
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status,receipt_json,cancel_requested FROM queue_requests WHERE workspace=? AND request_id=?",
                (workspace, request_id),
            ).fetchone()
            if row is None or row["receipt_json"] is None:
                db.commit()
                return "not_received"
            receipt = json.loads(row["receipt_json"])
            if receipt.get("conversation_id") != conversation_id:
                db.commit()
                return "not_found"
            status = row["status"]
            if status == QueueStatus.CANCELLED:
                db.commit()
                return "cancelled"
            if status in {QueueStatus.COMPLETED, QueueStatus.CLARIFICATION, QueueStatus.ERROR}:
                db.commit()
                return "too_late"
            if status == QueueStatus.RECEIVED:
                db.execute(
                    "UPDATE queue_requests SET status='cancelled',cancel_requested=1 WHERE workspace=? AND request_id=?",
                    (workspace, request_id),
                )
                db.execute(
                    "UPDATE queue_operations SET status='cancelled',error='cancelled_before_execution' WHERE workspace=? AND request_id=? AND status='prepared'",
                    (workspace, request_id),
                )
                db.commit()
                return "cancelled"
            if status == QueueStatus.PREPARING:
                # Keep the preparation slot occupied until the in-flight provider call exits.
                db.execute(
                    "UPDATE queue_requests SET cancel_requested=1 WHERE workspace=? AND request_id=?",
                    (workspace, request_id),
                )
                db.commit()
                return "requested"
            if status == QueueStatus.PREPARED:
                db.execute(
                    "UPDATE queue_requests SET status='cancelled',cancel_requested=1 WHERE workspace=? AND request_id=?",
                    (workspace, request_id),
                )
                db.execute(
                    "UPDATE queue_operations SET status='cancelled',error='cancelled_before_execution' WHERE workspace=? AND request_id=? AND status='prepared'",
                    (workspace, request_id),
                )
                db.commit()
                return "cancelled"
            db.execute(
                "UPDATE queue_requests SET cancel_requested=1 WHERE workspace=? AND request_id=?",
                (workspace, request_id),
            )
            db.commit()
            return "requested"

    def cancellation_requested(self, workspace: str, request_id: str) -> bool:
        with self._connect() as db:
            row = db.execute(
                "SELECT cancel_requested FROM queue_requests WHERE workspace=? AND request_id=?",
                (workspace, request_id),
            ).fetchone()
            return bool(row and row[0])

    def cancellation_boundary(self, workspace: str, request_id: str) -> bool:
        """Linearize cancellation against the next canonical mutation boundary."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status,cancel_requested FROM queue_requests WHERE workspace=? AND request_id=?",
                (workspace, request_id),
            ).fetchone()
            allowed = bool(
                row and row["status"] == QueueStatus.EXECUTING and not row["cancel_requested"]
            )
            db.commit()
            return allowed

    def start_preparation(self, workspace: str, request_id: str) -> None:
        self._request_transition(workspace, request_id, QueueStatus.RECEIVED, QueueStatus.PREPARING)

    def prepare(
        self,
        workspace: str,
        request_id: str,
        operations: Sequence[QueuedOperation],
        *,
        explanation: str = "",
        evidence: Mapping[str, Any] | None = None,
    ) -> None:
        """Store Orfeo-ordered prepared operations; dependencies name earlier unit IDs."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute(
                "SELECT status,sequence,receipt_json,cancel_requested FROM queue_requests WHERE workspace=? AND request_id=?",
                (workspace, request_id),
            ).fetchone()
            if row is None or row["status"] != QueueStatus.PREPARING:
                raise OperationQueueError("request is not preparing")
            if row["cancel_requested"]:
                db.execute(
                    "UPDATE queue_requests SET status='cancelled' WHERE workspace=? AND request_id=?",
                    (workspace, request_id),
                )
                db.commit()
                return
            seen: set[str] = set()
            for operation in operations:
                if (
                    operation.request_id != request_id
                    or not operation.unit_id
                    or operation.unit_id in seen
                ):
                    raise OperationQueueError("invalid or duplicate unit identity")
                if any(dependency not in seen for dependency in operation.depends_on):
                    raise OperationQueueError("dependencies must reference earlier units")
                seen.add(operation.unit_id)
                db.execute(
                    "INSERT INTO queue_operations(workspace,request_id,unit_id,operation,payload,depends_on,requires_prior_result,priority) VALUES(?,?,?,?,?,?,?,?)",
                    (
                        workspace,
                        request_id,
                        operation.unit_id,
                        operation.operation,
                        json.dumps(dict(operation.payload), ensure_ascii=False, sort_keys=True),
                        json.dumps(operation.depends_on),
                        int(operation.requires_prior_result),
                        operation.priority,
                    ),
                )
            status = QueueStatus.PREPARED if operations else QueueStatus.CLARIFICATION
            modes = set()
            for operation in operations:
                name = operation.operation.upper()
                if name in {"SUPPORT", "REMINDER"}:
                    # Product help and operational reminders do not change the note thread mode.
                    continue
                modes.add(
                    "READ"
                    if name in {"READ", "RETRIEVE", "SEARCH"}
                    else "WRITE"
                    if name in {"WRITE", "DELETE", "MOVE", "UPDATE"}
                    else "unknown"
                )
            thread_mode = (
                next(iter(modes))
                if len(modes) == 1
                else "mixed"
                if modes == {"READ", "WRITE"}
                else "unknown"
            )
            receipt = json.loads(row["receipt_json"]) if row["receipt_json"] else {}
            thread_key = (receipt.get("actor"), receipt.get("conversation_id"))
            previous_mode = None
            if all(isinstance(value, str) and value for value in thread_key):
                prior = db.execute(
                    "SELECT status,thread_mode,receipt_json,request_id FROM queue_requests WHERE workspace=? AND sequence<? ORDER BY sequence DESC",
                    (workspace, row["sequence"]),
                ).fetchall()
                for candidate in prior:
                    prior_receipt = (
                        json.loads(candidate["receipt_json"]) if candidate["receipt_json"] else {}
                    )
                    if (
                        prior_receipt.get("actor"),
                        prior_receipt.get("conversation_id"),
                    ) == thread_key:
                        was_rejected = db.execute(
                            "SELECT 1 FROM queue_operations WHERE workspace=? AND request_id=? "
                            "AND error='READ_THREAD_WRITE_REQUIRES_NEW_THREAD' LIMIT 1",
                            (workspace, candidate["request_id"]),
                        ).fetchone()
                        if (
                            candidate["status"]
                            in {
                                QueueStatus.PREPARED,
                                QueueStatus.EXECUTING,
                                QueueStatus.COMPLETED,
                                QueueStatus.CLARIFICATION,
                            }
                            and candidate["thread_mode"] in {"READ", "WRITE", "mixed"}
                            and was_rejected is None
                        ):
                            previous_mode = candidate["thread_mode"]
                            break
                        if candidate["status"] in {QueueStatus.ERROR, QueueStatus.CANCELLED}:
                            continue
            require_new_thread = previous_mode == "READ" and thread_mode in {"WRITE", "mixed"}
            final_status = QueueStatus.CLARIFICATION if require_new_thread else status
            rejection_explanation = "This request would write after a read in this thread. Start it as a new request from the feed."
            final_explanation = rejection_explanation if require_new_thread else explanation
            db.execute(
                "UPDATE queue_requests SET status=?, explanation=?, preparation_evidence=?,thread_mode=? WHERE workspace=? AND request_id=?",
                (
                    final_status.value,
                    final_explanation,
                    json.dumps(dict(evidence), ensure_ascii=False)
                    if evidence is not None
                    else None,
                    thread_mode,
                    workspace,
                    request_id,
                ),
            )
            if require_new_thread:
                db.execute(
                    "UPDATE queue_operations SET status='clarification',error='READ_THREAD_WRITE_REQUIRES_NEW_THREAD' WHERE workspace=? AND request_id=? AND status='prepared'",
                    (workspace, request_id),
                )
            if all(isinstance(value, str) and value for value in thread_key):
                durable_mode = previous_mode
                if not require_new_thread and thread_mode in {"READ", "WRITE", "mixed"}:
                    durable_mode = thread_mode
                later = db.execute(
                    "SELECT request_id,status,thread_mode,explanation,receipt_json FROM queue_requests "
                    "WHERE workspace=? AND sequence>? ORDER BY sequence",
                    (workspace, row["sequence"]),
                ).fetchall()
                for candidate in later:
                    candidate_receipt = (
                        json.loads(candidate["receipt_json"]) if candidate["receipt_json"] else {}
                    )
                    if (
                        candidate_receipt.get("actor"),
                        candidate_receipt.get("conversation_id"),
                    ) != thread_key:
                        continue
                    was_rejected = db.execute(
                        "SELECT 1 FROM queue_operations WHERE workspace=? AND request_id=? "
                        "AND error='READ_THREAD_WRITE_REQUIRES_NEW_THREAD' LIMIT 1",
                        (workspace, candidate["request_id"]),
                    ).fetchone()
                    candidate_mode = candidate["thread_mode"]
                    if candidate["status"] == QueueStatus.PREPARED and (
                        durable_mode == "READ" and candidate_mode in {"WRITE", "mixed"}
                    ):
                        db.execute(
                            "UPDATE queue_requests SET status='clarification',explanation=? "
                            "WHERE workspace=? AND request_id=? AND status='prepared'",
                            (rejection_explanation, workspace, candidate["request_id"]),
                        )
                        db.execute(
                            "UPDATE queue_operations SET status='clarification',error='READ_THREAD_WRITE_REQUIRES_NEW_THREAD' "
                            "WHERE workspace=? AND request_id=? AND status='prepared'",
                            (workspace, candidate["request_id"]),
                        )
                        continue
                    if (
                        candidate["status"]
                        in {
                            QueueStatus.PREPARED,
                            QueueStatus.EXECUTING,
                            QueueStatus.COMPLETED,
                            QueueStatus.CLARIFICATION,
                        }
                        and candidate_mode in {"READ", "WRITE", "mixed"}
                        and was_rejected is None
                    ):
                        durable_mode = candidate_mode
            db.commit()

    def fail_preparation(
        self,
        workspace: str,
        request_id: str,
        error: str,
        *,
        evidence: Mapping[str, Any] | None = None,
    ) -> None:
        self._set_terminal_request(
            workspace, request_id, QueueStatus.ERROR, error, evidence=evidence
        )

    def clarify(self, workspace: str, request_id: str, explanation: str) -> None:
        self._set_terminal_request(workspace, request_id, QueueStatus.CLARIFICATION, explanation)

    def _request_transition(
        self, workspace: str, request_id: str, old: QueueStatus, new: QueueStatus
    ) -> None:
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE queue_requests SET status=? WHERE workspace=? AND request_id=? AND status=?",
                (new.value, workspace, request_id, old.value),
            )
            if cursor.rowcount != 1:
                current = db.execute(
                    "SELECT status FROM queue_requests WHERE workspace=? AND request_id=?",
                    (workspace, request_id),
                ).fetchone()
                if current is not None and current["status"] == QueueStatus.CANCELLED:
                    db.commit()
                    return
                raise OperationQueueError("invalid request state transition")

    def _set_terminal_request(
        self,
        workspace: str,
        request_id: str,
        status: QueueStatus,
        detail: str,
        *,
        evidence: Mapping[str, Any] | None = None,
    ) -> None:
        if status not in (QueueStatus.ERROR, QueueStatus.CLARIFICATION):
            raise OperationQueueError("invalid terminal state")
        with self._connect() as db:
            cursor = db.execute(
                "UPDATE queue_requests SET status=?, error=?, preparation_evidence=? WHERE workspace=? AND request_id=? AND status IN ('received','preparing')",
                (
                    status.value,
                    detail,
                    json.dumps(dict(evidence), ensure_ascii=False)
                    if evidence is not None
                    else None,
                    workspace,
                    request_id,
                ),
            )
            if cursor.rowcount != 1:
                current = db.execute(
                    "SELECT status FROM queue_requests WHERE workspace=? AND request_id=?",
                    (workspace, request_id),
                ).fetchone()
                if current is not None and current["status"] == QueueStatus.CANCELLED:
                    return
                raise OperationQueueError("invalid request state transition")

    @staticmethod
    def _settle_request(db: sqlite3.Connection, workspace: str, request_id: str) -> None:
        """Derive request state from its operations without losing terminal errors."""
        request = db.execute(
            "SELECT cancel_requested FROM queue_requests WHERE workspace=? AND request_id=?",
            (workspace, request_id),
        ).fetchone()
        states = {
            row[0]
            for row in db.execute(
                "SELECT status FROM queue_operations WHERE workspace=? AND request_id=?",
                (workspace, request_id),
            )
        }
        if request and request["cancel_requested"] and "executing" not in states:
            cancelled = db.execute(
                "UPDATE queue_operations SET status='cancelled',error='cancelled_before_execution' "
                "WHERE workspace=? AND request_id=? AND status='prepared'",
                (workspace, request_id),
            )
            if cancelled.rowcount:
                states.discard("prepared")
                states.add("cancelled")
        if "executing" in states:
            status = QueueStatus.EXECUTING
        elif "prepared" in states:
            status = QueueStatus.PREPARED
        elif "error" in states:
            status = QueueStatus.ERROR
        elif "clarification" in states:
            status = QueueStatus.CLARIFICATION
        elif request and request["cancel_requested"] and "cancelled" in states:
            status = QueueStatus.CANCELLED
        elif states == {"completed"}:
            status = QueueStatus.COMPLETED
        else:
            raise OperationQueueError("cannot settle request without operations")
        db.execute(
            "UPDATE queue_requests SET status=? WHERE workspace=? AND request_id=?",
            (status.value, workspace, request_id),
        )

    def claim_next(self, workspace: str) -> QueuedOperation | None:
        """Claim the next eligible FIFO operation; at most one active operation per workspace."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute(
                "SELECT 1 FROM queue_operations WHERE workspace=? AND status='executing'",
                (workspace,),
            ).fetchone():
                db.rollback()
                return None
            rows = db.execute(
                "SELECT o.*, r.sequence AS request_sequence FROM queue_operations o "
                "JOIN queue_requests r USING(workspace,request_id) "
                "WHERE o.workspace=? AND o.status='prepared' AND r.status='prepared' "
                "ORDER BY r.sequence, o.sequence",
                (workspace,),
            ).fetchall()
            for row in rows:
                if db.execute(
                    "SELECT 1 FROM queue_requests earlier WHERE earlier.workspace=? "
                    "AND earlier.sequence < ? AND earlier.status IN ('received','preparing') LIMIT 1",
                    (workspace, row["request_sequence"]),
                ).fetchone():
                    db.commit()
                    return None
                dependencies = json.loads(row["depends_on"])
                dep_rows = [
                    db.execute(
                        "SELECT status,result FROM queue_operations WHERE workspace=? AND request_id=? AND unit_id=?",
                        (workspace, row["request_id"], dep),
                    ).fetchone()
                    for dep in dependencies
                ]
                unavailable = any(
                    dep is None
                    or dep["status"] in {"error", "clarification"}
                    or (dep["status"] == "completed" and dep["result"] is None)
                    for dep in dep_rows
                )
                if unavailable or (row["requires_prior_result"] and not dependencies):
                    db.execute(
                        "UPDATE queue_operations SET status='clarification',error='dependency_requires_attention' WHERE sequence=?",
                        (row["sequence"],),
                    )
                    self._settle_request(db, workspace, row["request_id"])
                    continue
                if any(dep["status"] != "completed" for dep in dep_rows):
                    # No later request may overtake an unfinished dependency of the head.
                    db.commit()
                    return None
                db.execute(
                    "UPDATE queue_operations SET status='executing' WHERE sequence=?",
                    (row["sequence"],),
                )
                db.execute(
                    "UPDATE queue_requests SET status='executing' WHERE workspace=? AND request_id=?",
                    (workspace, row["request_id"]),
                )
                db.commit()
                return QueuedOperation(
                    row["request_id"],
                    row["unit_id"],
                    row["operation"],
                    json.loads(row["payload"]),
                    tuple(dependencies),
                    bool(row["requires_prior_result"]),
                    row["priority"],
                    {
                        dep: json.loads(dep_row["result"])
                        for dep, dep_row in zip(dependencies, dep_rows, strict=True)
                    },
                )
            db.commit()
            return None

    def finish(
        self,
        workspace: str,
        request_id: str,
        unit_id: str,
        result: Mapping[str, Any],
        *,
        cancelled_at_boundary: bool = False,
    ) -> None:
        """Persist actual execution result and release the next operation."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute(
                "UPDATE queue_operations SET status='completed',result=? WHERE workspace=? AND request_id=? AND unit_id=? AND status='executing'",
                (
                    json.dumps(dict(result), ensure_ascii=False, sort_keys=True),
                    workspace,
                    request_id,
                    unit_id,
                ),
            )
            if cursor.rowcount != 1:
                raise OperationQueueError("operation is not executing")
            request = db.execute(
                "SELECT cancel_requested FROM queue_requests WHERE workspace=? AND request_id=?",
                (workspace, request_id),
            ).fetchone()
            if request and request["cancel_requested"] and cancelled_at_boundary:
                db.execute(
                    "UPDATE queue_operations SET status='cancelled',error='cancelled_before_execution' WHERE workspace=? AND request_id=? AND status='prepared'",
                    (workspace, request_id),
                )
                db.execute(
                    "UPDATE queue_requests SET status='cancelled' WHERE workspace=? AND request_id=?",
                    (workspace, request_id),
                )
            elif request and request["cancel_requested"]:
                remaining = db.execute(
                    "SELECT count(*) FROM queue_operations WHERE workspace=? AND request_id=? AND status='prepared'",
                    (workspace, request_id),
                ).fetchone()[0]
                if remaining:
                    db.execute(
                        "UPDATE queue_operations SET status='cancelled',error='cancelled_before_execution' WHERE workspace=? AND request_id=? AND status='prepared'",
                        (workspace, request_id),
                    )
                    db.execute(
                        "UPDATE queue_requests SET status='cancelled' WHERE workspace=? AND request_id=?",
                        (workspace, request_id),
                    )
                else:
                    self._settle_request(db, workspace, request_id)
            else:
                self._settle_request(db, workspace, request_id)
            db.commit()

    def fail_operation(
        self,
        workspace: str,
        request_id: str,
        unit_id: str,
        error: str,
        *,
        result: Mapping[str, Any] | None = None,
        index_uncertain: bool = False,
    ) -> None:
        """Record an uncertain/failed effect without retrying; unrelated requests remain runnable."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute(
                "UPDATE queue_operations SET status='error',error=?,result=?,index_reconciliation_required=? WHERE workspace=? AND request_id=? AND unit_id=? AND status='executing'",
                (
                    error,
                    json.dumps(dict(result), ensure_ascii=False) if result is not None else None,
                    int(index_uncertain),
                    workspace,
                    request_id,
                    unit_id,
                ),
            )
            if cursor.rowcount != 1:
                raise OperationQueueError("operation is not executing")
            db.execute(
                "UPDATE queue_requests SET error=? WHERE workspace=? AND request_id=?",
                (error, workspace, request_id),
            )
            self._settle_request(db, workspace, request_id)
            db.commit()

    def clarify_operation(
        self,
        workspace: str,
        request_id: str,
        unit_id: str,
        explanation: str,
        *,
        result: Mapping[str, Any] | None = None,
    ) -> None:
        """Persist a unit needing user attention; independent work remains eligible."""
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cursor = db.execute(
                "UPDATE queue_operations SET status='clarification',error=?,result=? WHERE workspace=? AND request_id=? AND unit_id=? AND status='executing'",
                (
                    explanation,
                    json.dumps(dict(result), ensure_ascii=False) if result is not None else None,
                    workspace,
                    request_id,
                    unit_id,
                ),
            )
            if cursor.rowcount != 1:
                raise OperationQueueError("operation is not executing")
            self._settle_request(db, workspace, request_id)
            db.commit()

    def index_reconciliation_required(self, workspace: str) -> bool:
        """An interrupted or failed effect must not expose stale knowledge to Atlas."""
        with self._connect() as db:
            return (
                db.execute(
                    "SELECT 1 FROM queue_operations WHERE workspace=? AND index_reconciliation_required=1 LIMIT 1",
                    (workspace,),
                ).fetchone()
                is not None
            )

    def has_unsettled_work(self, workspace: str) -> bool:
        """Report queue work not yet terminal in one notes workspace."""
        with self._connect() as db:
            return (
                db.execute(
                    "SELECT 1 FROM queue_requests WHERE workspace=? "
                    "AND status IN ('received','preparing','prepared','executing') LIMIT 1",
                    (workspace,),
                ).fetchone()
                is not None
            )

    def mark_indexes_reconciled(self, workspace: str) -> None:
        """Clear the durable marker only after the caller has successfully rebuilt both indexes."""
        with self._connect() as db:
            db.execute(
                "UPDATE queue_operations SET index_reconciliation_required=0 WHERE workspace=? AND index_reconciliation_required=1",
                (workspace,),
            )

    def status(self, workspace: str, request_id: str) -> Mapping[str, Any]:
        with self._connect() as db:
            request = db.execute(
                "SELECT * FROM queue_requests WHERE workspace=? AND request_id=?",
                (workspace, request_id),
            ).fetchone()
            if request is None:
                raise OperationQueueError("request not found")
            operations = db.execute(
                "SELECT * FROM queue_operations WHERE workspace=? AND request_id=? ORDER BY sequence",
                (workspace, request_id),
            ).fetchall()
            return {
                "sequence": request["sequence"],
                "request_id": request_id,
                "status": request["status"],
                "cancel_requested": bool(request["cancel_requested"]),
                "thread_mode": request["thread_mode"],
                "explanation": request["explanation"],
                "error": request["error"],
                "preparation_evidence": json.loads(request["preparation_evidence"])
                if request["preparation_evidence"]
                else None,
                "operations": [
                    {
                        "unit_id": row["unit_id"],
                        "operation": row["operation"],
                        "status": row["status"],
                        "result": json.loads(row["result"]) if row["result"] else None,
                        "error": row["error"],
                        "index_reconciliation_required": bool(row["index_reconciliation_required"]),
                    }
                    for row in operations
                ],
            }
