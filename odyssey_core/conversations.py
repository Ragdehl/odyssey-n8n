"""Durable actor-scoped conversation records outside canonical personal knowledge."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
_MAX_RECORD_BYTES = 256 * 1024
_MAX_TURNS = 200
_PAGE_DEFAULT_TURNS = 40
_PAGE_MAX_TURNS = 50
_CHUNK_MAX_TURNS = 50
_MAX_DETAIL_BYTES = 64 * 1024
MAIN_CONVERSATION_ID = "main"
_RECENT_CONTEXT_MAX_BYTES = 4096
_RECENT_CONTEXT_MAX_TURNS = 16


class ConversationError(ValueError):
    """Indicate invalid, unavailable, or cross-actor conversation state."""


@dataclass(frozen=True, slots=True)
class ConversationSummary:
    """Bounded list projection for one actor-owned conversation."""

    conversation_id: str
    title: str
    created_at: str
    updated_at: str
    turn_count: int


class ConversationRepository:
    """Persist visible conversation turns as validated JSON under durable state.

    Records are deliberately outside the vault and indexes. Actor ownership is checked on every
    read/write, and writes use a temporary file plus atomic replace so a partial record is never
    presented as a resumable conversation.
    """

    def __init__(self, root: Path) -> None:
        self._root = root / "conversations"
        self._root.mkdir(parents=True, exist_ok=True)

    def create(
        self, actor_id: str, *, now: str, conversation_id: str | None = None
    ) -> dict[str, Any]:
        """Create one empty actor-owned conversation and return its public record."""
        actor = _validate_actor(actor_id)
        identifier = conversation_id or f"conv-{uuid4()}"
        _validate_id(identifier, "conversation_id")
        target = self._path(actor, identifier)
        if target.exists():
            raise ConversationError("conversation already exists")
        record = {
            "conversation_id": identifier,
            "actor_id": actor,
            "created_at": _timestamp(now),
            "updated_at": _timestamp(now),
            "turns": [],
        }
        self._write(target, record)
        return self._public(record)

    def load_or_create_main(self, actor_id: str, *, now: str) -> dict[str, Any]:
        """Return the actor's durable main conversation, creating it once when absent."""
        actor = _validate_actor(actor_id)
        directory = self._main_directory(actor)
        if directory.exists():
            return self.load_main_page(actor, limit=_PAGE_DEFAULT_TURNS)
        target = self._path(actor, MAIN_CONVERSATION_ID)
        if target.exists():
            self._migrate_main(actor)
            return self.load_main_page(actor, limit=_PAGE_DEFAULT_TURNS)
        directory.mkdir(parents=True)
        self._write(
            directory / "manifest.json",
            {
                "conversation_id": MAIN_CONVERSATION_ID,
                "actor_id": actor,
                "created_at": _timestamp(now),
                "turn_count": 0,
                "chunks": [],
                "request_index": {},
            },
        )
        return self.load_main_page(actor, limit=_PAGE_DEFAULT_TURNS)

    def load_main_page(
        self, actor_id: str, *, limit: int = _PAGE_DEFAULT_TURNS, before: str | None = None
    ) -> dict[str, Any]:
        """Return one chronological presentation page without loading a full transcript."""
        actor = _validate_actor(actor_id)
        if not isinstance(limit, int) or not 1 <= limit <= _PAGE_MAX_TURNS:
            raise ConversationError("conversation page limit is invalid")
        self.load_or_create_main(
            actor, now=datetime.now(UTC).isoformat()
        ) if not self._main_directory(actor).exists() else None
        manifest = self._main_manifest(actor)
        end = (
            manifest["turn_count"]
            if before is None
            else _decode_cursor(before, actor, manifest["turn_count"])
        )
        start = max(0, end - limit)
        page = self._main_slice(actor, manifest, start, end)
        return {
            "conversation_id": MAIN_CONVERSATION_ID,
            "turns": page,
            "has_older": start > 0,
            "before": _encode_cursor(actor, start) if start else None,
        }

    def load(self, actor_id: str, conversation_id: str) -> dict[str, Any]:
        """Load one validated actor-owned conversation without exposing internal actor data."""
        actor = _validate_actor(actor_id)
        if conversation_id == MAIN_CONVERSATION_ID and self._main_directory(actor).exists():
            return self.load_main_page(actor)
        path = self._path(actor, conversation_id)
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as error:
            raise ConversationError("conversation not found") from error
        except (OSError, json.JSONDecodeError) as error:
            raise ConversationError("conversation is unavailable") from error
        _validate_record(record, actor, conversation_id)
        return self._public(record)

    def list(self, actor_id: str) -> list[ConversationSummary]:
        """Return deterministic summaries for only one validated actor."""
        actor = _validate_actor(actor_id)
        directory = self._actor_directory(actor)
        if not directory.exists():
            return []
        summaries = []
        for path in sorted(directory.glob("*.json")):
            try:
                record = json.loads(path.read_text(encoding="utf-8"))
                _validate_record(record, actor, path.stem)
            except (OSError, json.JSONDecodeError, ConversationError):
                continue
            turns = record["turns"]
            first_user = next(
                (t["text"] for t in turns if t["role"] == "user"), "Nueva conversación"
            )
            summaries.append(
                ConversationSummary(
                    record["conversation_id"],
                    _title(first_user),
                    record["created_at"],
                    record["updated_at"],
                    len(turns),
                )
            )
        return sorted(summaries, key=lambda item: item.updated_at, reverse=True)

    def append_turn(
        self,
        actor_id: str,
        conversation_id: str,
        *,
        request_id: str,
        role: str,
        text: str,
        created_at: str,
        status: str | None = None,
        request_detail: dict[str, Any] | None = None,
        speaker_id: str | None = None,
    ) -> dict[str, Any]:
        """Append one visible turn idempotently by request ID and role."""
        actor = _validate_actor(actor_id)
        _validate_id(request_id, "request_id")
        if role not in {"user", "assistant"} or not isinstance(text, str) or not text.strip():
            raise ConversationError("turn is invalid")
        _validate_speaker_id(speaker_id, role)
        if conversation_id == MAIN_CONVERSATION_ID:
            return self._append_main(
                actor,
                request_id=request_id,
                role=role,
                text=text,
                created_at=created_at,
                status=status,
                request_detail=request_detail,
                speaker_id=speaker_id,
            )
        if request_detail is not None:
            raise ConversationError("request detail is supported only for main assistant turns")
        path = self._path(actor, conversation_id)
        record = self.load(actor, conversation_id)
        internal = self._read_internal(path)
        for turn in internal["turns"]:
            if turn["request_id"] == request_id and turn["role"] == role:
                if turn["text"] != text or turn.get("speaker_id") != speaker_id:
                    raise ConversationError("request ID is already bound to another turn")
                return record
        if len(internal["turns"]) >= _MAX_TURNS:
            raise ConversationError("conversation turn limit reached")
        turn = {
            "request_id": request_id,
            "role": role,
            "text": text,
            "created_at": _timestamp(created_at),
            "status": status,
        }
        if speaker_id is not None:
            turn["speaker_id"] = speaker_id
        internal["turns"].append(turn)
        internal["updated_at"] = _timestamp(created_at)
        self._write(path, internal)
        return self._public(internal)

    def _append_main(
        self,
        actor: str,
        *,
        request_id: str,
        role: str,
        text: str,
        created_at: str,
        status: str | None,
        request_detail: dict[str, Any] | None,
        speaker_id: str | None,
    ) -> dict[str, Any]:
        """Append one main turn to its bounded tail chunk with lifetime idempotency."""
        self.load_or_create_main(actor, now=created_at)
        detail = _validate_request_detail(request_detail, request_id, role)
        manifest = self._main_manifest(actor)
        identity = f"{request_id}:{role}"
        existing = manifest["request_index"].get(identity)
        if existing is not None:
            if (
                existing["text"] != text
                or existing.get("request_detail") != detail
                or existing.get("speaker_id") != speaker_id
            ):
                raise ConversationError("request ID is already bound to another turn")
            return self.load_main_page(actor)
        turn = {
            "request_id": request_id,
            "role": role,
            "text": text,
            "created_at": _timestamp(created_at),
            "status": status,
        }
        if detail is not None:
            turn["request_detail"] = detail
        if speaker_id is not None:
            turn["speaker_id"] = speaker_id
        directory = self._main_directory(actor) / "chunks"
        chunks = manifest["chunks"]
        target = directory / (chunks[-1]["name"] if chunks else "000001.json")
        chunk = {"turns": []} if not chunks else self._read_chunk(target, chunks[-1]["count"])
        if len(chunk["turns"]) >= _CHUNK_MAX_TURNS:
            target = directory / f"{len(chunks) + 1:06d}.json"
            chunk = {"turns": []}
        chunk["turns"].append(turn)
        self._write(target, chunk)
        if chunks and target.name == chunks[-1]["name"]:
            chunks[-1]["count"] += 1
        else:
            chunks.append({"name": target.name, "count": 1})
        manifest["turn_count"] += 1
        manifest["request_index"][identity] = {
            "text": text,
            "request_detail": detail,
            "speaker_id": speaker_id,
        }
        self._write(self._main_directory(actor) / "manifest.json", manifest)
        return self.load_main_page(actor)

    def _main_directory(self, actor: str) -> Path:
        return self._actor_directory(actor) / MAIN_CONVERSATION_ID

    def _migrate_main(self, actor: str) -> None:
        """Copy a validated legacy main record into segmented state without deleting it."""
        legacy = self._read_internal(self._path(actor, MAIN_CONVERSATION_ID))
        _validate_record(legacy, actor, MAIN_CONVERSATION_ID)
        directory = self._main_directory(actor)
        staging = directory.with_name(f".{directory.name}.migrating")
        if staging.exists():
            raise ConversationError("conversation migration is incomplete")
        staging.mkdir(parents=True)
        chunks: list[dict[str, Any]] = []
        request_index: dict[str, Any] = {}
        for index in range(0, len(legacy["turns"]), _CHUNK_MAX_TURNS):
            name = f"{index // _CHUNK_MAX_TURNS + 1:06d}.json"
            self._write(
                staging / "chunks" / name,
                {"turns": legacy["turns"][index : index + _CHUNK_MAX_TURNS]},
            )
            chunks.append(
                {"name": name, "count": len(legacy["turns"][index : index + _CHUNK_MAX_TURNS])}
            )
        for turn in legacy["turns"]:
            request_index[f"{turn['request_id']}:{turn['role']}"] = {
                "text": turn["text"],
                "request_detail": turn.get("request_detail"),
                "speaker_id": turn.get("speaker_id"),
            }
        self._write(
            staging / "manifest.json",
            {
                "conversation_id": MAIN_CONVERSATION_ID,
                "actor_id": actor,
                "created_at": legacy["created_at"],
                "turn_count": len(legacy["turns"]),
                "chunks": chunks,
                "request_index": request_index,
            },
        )
        os.replace(staging, directory)

    def _main_manifest(self, actor: str) -> dict[str, Any]:
        directory = self._main_directory(actor)
        manifest = self._read_internal(directory / "manifest.json")
        if (
            manifest.get("conversation_id") != MAIN_CONVERSATION_ID
            or manifest.get("actor_id") != actor
            or not isinstance(manifest.get("turn_count"), int)
            or not isinstance(manifest.get("chunks"), list)
            or not isinstance(manifest.get("request_index"), dict)
        ):
            raise ConversationError("conversation ownership is invalid")
        return manifest

    def _main_slice(
        self, actor: str, manifest: dict[str, Any], start: int, end: int
    ) -> list[dict[str, Any]]:
        """Read only chunks overlapping one requested chronological page."""
        turns: list[dict[str, Any]] = []
        offset = 0
        for entry in manifest["chunks"]:
            count = entry.get("count")
            name = entry.get("name")
            if (
                not isinstance(count, int)
                or not isinstance(name, str)
                or count < 1
                or not re.fullmatch(r"[0-9]{6}\\.json", name)
            ):
                raise ConversationError("conversation manifest is invalid")
            next_offset = offset + count
            if next_offset > start and offset < end:
                chunk = self._read_chunk(self._main_directory(actor) / "chunks" / name, count)[
                    "turns"
                ]
                turns.extend(chunk[max(0, start - offset) : min(count, end - offset)])
            offset = next_offset
        if offset != manifest["turn_count"] or len(turns) != end - start:
            raise ConversationError("conversation manifest is invalid")
        return turns

    def _read_chunk(self, path: Path, expected_count: int | None = None) -> dict[str, Any]:
        chunk = self._read_internal(path)
        if (
            set(chunk) != {"turns"}
            or not isinstance(chunk["turns"], list)
            or len(chunk["turns"]) > _CHUNK_MAX_TURNS
        ):
            raise ConversationError("conversation chunk is invalid")
        for turn in chunk["turns"]:
            _validate_turn(turn)
        if expected_count is not None and len(chunk["turns"]) != expected_count:
            raise ConversationError("conversation chunk is inconsistent")
        return chunk

    def recent_context(
        self,
        actor_id: str,
        conversation_id: str,
        *,
        exclude_request_id: str | None = None,
        max_turns: int = _RECENT_CONTEXT_MAX_TURNS,
        max_bytes: int = _RECENT_CONTEXT_MAX_BYTES,
    ) -> list[dict[str, str]]:
        """Return complete recent visible turns for one planner call without current-turn duplication."""
        if max_turns <= 0 or max_bytes <= 0:
            raise ConversationError("recent context bounds are invalid")
        if exclude_request_id is not None:
            _validate_id(exclude_request_id, "request_id")
        record = (
            self.load_main_page(actor_id, limit=_PAGE_MAX_TURNS)
            if conversation_id == MAIN_CONVERSATION_ID
            else self.load(actor_id, conversation_id)
        )
        selected: list[dict[str, str]] = []
        size = 0
        source = record["turns"]
        if conversation_id == MAIN_CONVERSATION_ID:
            manifest = self._main_manifest(_validate_actor(actor_id))
            source = []
            for entry in reversed(manifest["chunks"]):
                source = (
                    self._read_chunk(
                        self._main_directory(_validate_actor(actor_id)) / "chunks" / entry["name"],
                        entry["count"],
                    )["turns"]
                    + source
                )
                # A tail chunk is enough once the bounded selector fills.
                if len(source) >= max_turns:
                    break
        for turn in reversed(source):
            if turn["request_id"] == exclude_request_id:
                continue
            item = {"role": turn["role"], "text": turn["text"]}
            cost = len(json.dumps(item, ensure_ascii=False).encode("utf-8"))
            if len(selected) >= max_turns or size + cost > max_bytes:
                break
            selected.append(item)
            size += cost
        return list(reversed(selected))

    def _actor_directory(self, actor: str) -> Path:
        return self._root / hashlib.sha256(actor.encode("utf-8")).hexdigest()

    def _path(self, actor: str, conversation_id: str) -> Path:
        _validate_id(conversation_id, "conversation_id")
        return self._actor_directory(actor) / f"{conversation_id}.json"

    def _read_internal(self, path: Path) -> dict[str, Any]:
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ConversationError("conversation is unavailable") from error

    @staticmethod
    def _public(record: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in record.items() if key != "actor_id"}

    @staticmethod
    def _write(path: Path, record: dict[str, Any]) -> None:
        encoded = json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
        if len(encoded) > _MAX_RECORD_BYTES:
            raise ConversationError("conversation record is too large")
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def _validate_actor(actor: str) -> str:
    if not isinstance(actor, str) or not actor.strip() or len(actor) > 256:
        raise ConversationError("actor is invalid")
    return actor.strip()


def _validate_id(value: str, name: str) -> None:
    if not isinstance(value, str) or _SAFE_ID.fullmatch(value) is None:
        raise ConversationError(f"{name} is invalid")


def _timestamp(value: str) -> str:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (TypeError, ValueError) as error:
        raise ConversationError("timestamp is invalid") from error
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.isoformat()


def _validate_record(record: Any, actor: str, conversation_id: str) -> None:
    if (
        not isinstance(record, dict)
        or record.get("actor_id") != actor
        or record.get("conversation_id") != conversation_id
    ):
        raise ConversationError("conversation ownership is invalid")
    if not isinstance(record.get("turns"), list) or len(record["turns"]) > _MAX_TURNS:
        raise ConversationError("conversation turns are invalid")
    for turn in record["turns"]:
        _validate_turn(turn)


def _validate_turn(turn: Any) -> None:
    from .note_result_snapshots import NoteResultSnapshotError, validate_note_result_snapshot

    allowed = {
        "request_id",
        "role",
        "text",
        "created_at",
        "status",
        "request_detail",
        "note_result_snapshot",
        "speaker_id",
        "feedback_report",
        "feedback_report_original",
        "presentations",
        "addressed_agent",
        "attachments",
    }
    if (
        not isinstance(turn, dict)
        or not set(turn) <= allowed
        or not {"request_id", "role", "text", "created_at", "status"} <= set(turn)
    ):
        raise ConversationError("conversation turn is invalid")
    _validate_id(turn["request_id"], "request_id")
    if turn["role"] not in {"user", "assistant"} or not isinstance(turn["text"], str):
        raise ConversationError("conversation turn is invalid")
    _validate_speaker_id(turn.get("speaker_id"), turn["role"])
    _validate_addressed_agent(turn.get("addressed_agent"), turn["role"])
    _validate_attachments(turn.get("attachments"), turn["role"])
    feedback_report = turn.get("feedback_report")
    if feedback_report is not None and (
        turn["role"] != "assistant"
        or not isinstance(feedback_report, str)
        or len(feedback_report.encode("utf-8")) > 8192
    ):
        raise ConversationError("conversation feedback report is invalid")
    original_report = turn.get("feedback_report_original")
    if original_report is not None and (
        turn["role"] != "assistant"
        or not isinstance(original_report, str)
        or len(original_report.encode("utf-8")) > 8192
    ):
        raise ConversationError("conversation feedback report is invalid")
    presentations = turn.get("presentations")
    if presentations is not None:
        if (
            turn["role"] != "assistant"
            or not isinstance(presentations, list)
            or not 1 <= len(presentations) <= 64
        ):
            raise ConversationError("conversation presentations are invalid")
        for item in presentations:
            if not isinstance(item, dict) or set(item) - {
                "text",
                "speaker_id",
                "unit_id",
                "feedback_report",
                "feedback_report_original",
                "forge_proposal",
                "visualization",
                "visualization_demos",
                "visual",
            }:
                raise ConversationError("conversation presentations are invalid")
            if (
                not isinstance(item.get("text"), str)
                or not item["text"].strip()
                or len(item["text"].encode("utf-8")) > 65536
            ):
                raise ConversationError("conversation presentations are invalid")
            _validate_speaker_id(item.get("speaker_id"), "assistant")
            if item.get("unit_id") is not None:
                _validate_id(item["unit_id"], "unit_id")
            report = item.get("feedback_report")
            if report is not None and (
                not isinstance(report, str) or len(report.encode("utf-8")) > 8192
            ):
                raise ConversationError("conversation presentations are invalid")
            original = item.get("feedback_report_original")
            if original is not None and (
                not isinstance(original, str) or len(original.encode("utf-8")) > 8192
            ):
                raise ConversationError("conversation presentations are invalid")
            proposal = item.get("forge_proposal")
            if proposal is not None:
                scope = (
                    proposal.get("scope")
                    if isinstance(proposal, dict) and set(proposal) == {"scope"}
                    else object()
                )
                valid_scope = scope is None
                if isinstance(scope, dict):
                    kind = scope.get("kind")
                    if kind == "create_type":
                        valid_scope = set(scope) == {"kind"}
                    elif kind in {"edit_type", "create_property"}:
                        valid_scope = set(scope) == {"kind", "type_id"} and _safe_presentation_id(
                            scope.get("type_id")
                        )
                    elif kind == "edit_property":
                        valid_scope = (
                            set(scope) == {"kind", "type_id", "property_id"}
                            and _safe_presentation_id(scope.get("type_id"))
                            and _safe_presentation_id(scope.get("property_id"))
                        )
                if not isinstance(proposal, dict) or set(proposal) != {"scope"} or not valid_scope:
                    raise ConversationError("conversation presentations are invalid")
            if item.get("visualization") is not None:
                _validate_thread_visualization(item["visualization"])
            if item.get("visual") is not None:
                # An Iris illustration: stored only if it can be drawn (shape and limits).
                from odyssey_core import visual_spec

                if not visual_spec.check(item["visual"]).ok:
                    raise ConversationError("conversation visual is invalid")
            demos = item.get("visualization_demos")
            if demos is not None and (
                not isinstance(demos, list)
                or len(demos) > 13
                or any(
                    name
                    not in {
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
                    }
                    for name in demos
                )
            ):
                raise ConversationError("conversation visualization demos are invalid")
    _timestamp(turn["created_at"])
    detail = _safe_request_detail(turn.get("request_detail"), turn["request_id"], turn["role"])
    if detail is None:
        turn.pop("request_detail", None)
    else:
        turn["request_detail"] = detail

    try:
        if turn.get("note_result_snapshot") is not None and turn["role"] != "assistant":
            raise NoteResultSnapshotError("Snapshot belongs only to an assistant turn")
        validate_note_result_snapshot(turn.get("note_result_snapshot"))
    except NoteResultSnapshotError as error:
        raise ConversationError("conversation turn is invalid") from error


def _safe_presentation_id(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}", value))


def _validate_thread_visualization(value: Any) -> None:
    """Validate the bounded chart data contract used by the shared renderer."""
    if not isinstance(value, dict) or value.get("state") not in {"ready", "unavailable"}:
        raise ConversationError("conversation visualization is invalid")
    if value["state"] == "unavailable":
        if set(value) != {"state"}:
            raise ConversationError("conversation visualization is invalid")
        return
    required = {
        "state",
        "chart",
        "columns",
        "rows",
        "origin",
        "scope",
        "workspace",
        "observed_at",
        "explanation",
    }
    text_fields = {"type", "title", "x_label", "y_label", "value_label", "unit"}
    required_chart_fields = {
        "type",
        "title",
        "x_column",
        "value_column",
        "series_column",
        "x_label",
        "value_label",
        "unit",
    }
    nullable_column_fields = {
        "x_column",
        "y_column",
        "value_column",
        "series_column",
        "mode",
        "x_measure_column",
        "y_measure_column",
        "area_column",
        "latitude_column",
        "longitude_column",
        "note_id_column",
        "label_column",
        "row_kind_column",
        "node_id_column",
        "node_label_column",
        "node_type_column",
        "source_id_column",
        "source_label_column",
        "source_type_column",
        "target_id_column",
        "target_label_column",
        "target_type_column",
        "edge_label_column",
        "occurrence_count_column",
        "start_date_column",
        "end_date_column",
        "actual_start_column",
        "actual_end_column",
        "dependency_column",
    }
    chart_fields = text_fields | nullable_column_fields
    chart = value.get("chart")
    columns = value.get("columns")
    rows = value.get("rows")
    map_fields = {"latitude_column", "longitude_column", "note_id_column", "label_column"}
    map_only_fields = {"latitude_column", "longitude_column"}
    is_map = isinstance(chart, dict) and chart.get("type") == "map"
    allowed_types = {
        "kpi",
        "bar",
        "donut",
        "line",
        "map",
        "graph",
        "heatmap",
        "timeline",
        "gantt",
        "bubble",
        "treemap",
        "stacked_bar",
        "scatter",
    }
    roles: dict[str, tuple[str, ...]] = {
        "graph": (
            "row_kind_column",
            "node_id_column",
            "node_label_column",
            "node_type_column",
            "source_id_column",
            "source_label_column",
            "source_type_column",
            "target_id_column",
            "target_label_column",
            "target_type_column",
            "edge_label_column",
        ),
        "heatmap": ("x_column", "value_column"),
        "timeline": ("x_column", "label_column"),
        "gantt": ("x_column",),
        "bubble": ("x_column", "value_column"),
        "treemap": ("x_column", "value_column"),
        "stacked_bar": ("x_column", "value_column", "series_column"),
        "scatter": ("x_measure_column", "y_measure_column"),
    }
    required_columns = list(roles.get(chart.get("type") if isinstance(chart, dict) else "", ()))
    if isinstance(chart, dict) and chart.get("type") == "gantt":
        has_plan = isinstance(chart.get("start_date_column"), str) and isinstance(
            chart.get("end_date_column"), str
        )
        has_actual = isinstance(chart.get("actual_start_column"), str) and isinstance(
            chart.get("actual_end_column"), str
        )
        if not (has_plan or has_actual):
            required_columns.append("__missing_gantt_date_range__")
        if (chart.get("start_date_column") is None) != (chart.get("end_date_column") is None):
            required_columns.append("__incomplete_gantt_plan_pair__")
        if (chart.get("actual_start_column") is None) != (chart.get("actual_end_column") is None):
            required_columns.append("__incomplete_gantt_actual_pair__")
        for role in (
            "start_date_column",
            "end_date_column",
            "actual_start_column",
            "actual_end_column",
            "dependency_column",
        ):
            if isinstance(chart.get(role), str):
                required_columns.append(role)
        if chart.get("dependency_column"):
            required_columns.append("note_id_column")
    if isinstance(chart, dict) and chart.get("type") == "heatmap" and chart.get("mode") == "matrix":
        required_columns.append("y_column")
    if isinstance(chart, dict) and chart.get("type") == "map":
        required_columns = ["x_column", "value_column", *sorted(map_fields)]
    if isinstance(chart, dict) and chart.get("type") in {"bar", "line", "donut"}:
        required_columns = ["x_column", "value_column"]
    if isinstance(chart, dict) and chart.get("type") == "kpi":
        required_columns = ["value_column"]
    if (
        isinstance(chart, dict)
        and chart.get("type")
        in {"timeline", "gantt", "bubble", "treemap", "stacked_bar", "scatter"}
        and chart.get("note_id_column")
    ):
        required_columns.append("note_id_column")
    if isinstance(chart, dict) and chart.get("type") == "scatter" and chart.get("area_column"):
        required_columns.append("area_column")
    if (
        isinstance(chart, dict)
        and chart.get("type") in {"bubble", "scatter"}
        and chart.get("series_column")
    ):
        required_columns.append("series_column")
    if (
        not required <= set(value)
        or set(value) - required - ({"omitted_rows"} if is_map else set())
        or (
            "omitted_rows" in value
            and (type(value["omitted_rows"]) is not int or not 1 <= value["omitted_rows"] <= 200)
        )
        or not isinstance(chart, dict)
        or not required_chart_fields <= set(chart)
        or set(chart) - chart_fields - map_fields
        or (not is_map and any(chart.get(key) is not None for key in map_only_fields))
        or chart.get("type") not in allowed_types
        or not all(
            isinstance(chart.get(key), str) for key in ("title", "x_label", "value_label", "unit")
        )
        or any(
            chart.get(key) is not None and not isinstance(chart.get(key), str)
            for key in nullable_column_fields
        )
        or chart.get("mode") not in {None, "calendar", "matrix"}
        or chart.get("series_column") is not None
        and chart.get("type") not in {"stacked_bar", "bubble", "scatter"}
        or not isinstance(columns, list)
        or not 1 <= len(columns) <= 32
        or not all(isinstance(column, str) and 0 < len(column) <= 128 for column in columns)
        or len(set(columns)) != len(columns)
        or any(
            not isinstance(chart.get(role), str) or chart[role] not in columns
            for role in required_columns
        )
        or not isinstance(rows, list)
        or len(rows) > 200
        or not all(isinstance(row, list) and len(row) == len(columns) for row in rows)
    ):
        raise ConversationError("conversation visualization is invalid")
    measure_roles = {
        "bar": ("value_column",),
        "line": ("value_column",),
        "donut": ("value_column",),
        "kpi": ("value_column",),
        "heatmap": ("value_column",),
        "bubble": ("value_column",),
        "treemap": ("value_column",),
        "stacked_bar": ("value_column",),
        "scatter": ("x_measure_column", "y_measure_column"),
    }
    numeric_columns = [
        chart[role]
        for role in measure_roles.get(chart["type"], ())
        if isinstance(chart.get(role), str)
    ]
    if chart.get("type") == "scatter" and chart.get("area_column"):
        numeric_columns.append(chart["area_column"])
    if chart.get("type") == "graph" and chart.get("occurrence_count_column"):
        numeric_columns.append(chart["occurrence_count_column"])
    if is_map:
        if not rows or any(
            not isinstance(chart.get(key), str) or chart[key] not in columns for key in map_fields
        ):
            raise ConversationError("conversation visualization is invalid")
        lat, lon, note_id, label = (
            columns.index(chart[key])
            for key in ("latitude_column", "longitude_column", "note_id_column", "label_column")
        )
        for row in rows:
            if any(
                type(row[index]) not in (int, float)
                or not math.isfinite(row[index])
                or not minimum <= row[index] <= maximum
                for index, minimum, maximum in ((lat, -90, 90), (lon, -180, 180))
            ) or any(
                not isinstance(row[index], str) or not row[index].strip()
                for index in (note_id, label)
            ):
                raise ConversationError("conversation visualization is invalid")
    if chart.get("type") == "gantt":
        date_columns = [
            chart.get(role)
            for role in (
                "start_date_column",
                "end_date_column",
                "actual_start_column",
                "actual_end_column",
            )
            if chart.get(role)
        ]
        dependency = chart.get("dependency_column")
        date_pairs = (
            (chart.get("start_date_column"), chart.get("end_date_column")),
            (chart.get("actual_start_column"), chart.get("actual_end_column")),
        )
        if not any(
            isinstance(start, str)
            and isinstance(end, str)
            and start in columns
            and end in columns
            and any(
                isinstance(row[columns.index(start)], str)
                and row[columns.index(start)].strip()
                and isinstance(row[columns.index(end)], str)
                and row[columns.index(end)].strip()
                for row in rows
            )
            for start, end in date_pairs
        ):
            raise ConversationError("conversation visualization is invalid")
        for row in rows:
            if any(
                row[columns.index(name)] is not None
                and not isinstance(row[columns.index(name)], str)
                for name in date_columns
            ):
                raise ConversationError("conversation visualization is invalid")
            if (
                dependency
                and row[columns.index(dependency)] is not None
                and not isinstance(row[columns.index(dependency)], str)
            ):
                raise ConversationError("conversation visualization is invalid")
    category_roles = {
        "bubble": ("x_column",),
        "treemap": ("x_column",),
        "stacked_bar": ("x_column", "series_column"),
    }.get(chart["type"], ())
    for role in category_roles:
        index = columns.index(chart[role])
        if any(
            row[index] is None or isinstance(row[index], str) and not row[index].strip()
            for row in rows
        ):
            raise ConversationError("conversation visualization is invalid")
    for row in rows:
        if (
            any(
                item is not None
                and (
                    not isinstance(item, (str, int, float, bool))
                    or isinstance(item, float)
                    and not math.isfinite(item)
                )
                for item in row
            )
            or any(
                row[columns.index(column)] is None
                and not (
                    chart["type"] in {"heatmap", "stacked_bar"}
                    or chart["type"] == "scatter"
                    and column == chart.get("area_column")
                    or column == chart.get("occurrence_count_column")
                )
                or row[columns.index(column)] is not None
                and (
                    type(row[columns.index(column)]) not in (int, float)
                    or not math.isfinite(row[columns.index(column)])
                )
                for column in numeric_columns
            )
            or any(
                isinstance(row[columns.index(column)], (int, float))
                and row[columns.index(column)] < 0
                for column in numeric_columns
                if chart["type"] in {"bubble", "treemap", "graph"}
                or chart["type"] == "scatter"
                and column == chart.get("area_column")
            )
        ):
            raise ConversationError("conversation visualization is invalid")
    for key in ("origin", "scope", "workspace", "observed_at", "explanation"):
        if not isinstance(value.get(key), str) or len(value[key].encode("utf-8")) > 4096:
            raise ConversationError("conversation visualization is invalid")
    _timestamp(value["observed_at"])
    if (
        len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        > 48 * 1024
    ):
        raise ConversationError("conversation visualization is invalid")


def _validate_addressed_agent(value: Any, role: str) -> None:
    """The agent a person chose explicitly with @ (22/12/2026): a stable ID on user turns only."""
    if value is None:
        return
    if role != "user" or not isinstance(value, str) or _SAFE_ID.fullmatch(value) is None:
        raise ConversationError("turn addressed agent is invalid")


_ATTACHMENT_NAME = re.compile(r"[0-9a-f]{24}\.webp")


def _validate_attachments(value: Any, role: str) -> None:
    """Photos sent with a user turn (#188): stored asset names only, at most four."""
    if value is None:
        return
    if (
        role != "user"
        or not isinstance(value, list)
        or not 1 <= len(value) <= 4
        or len(set(value)) != len(value)
        or any(
            not isinstance(item, str) or _ATTACHMENT_NAME.fullmatch(item) is None for item in value
        )
    ):
        raise ConversationError("turn attachments are invalid")


def _validate_speaker_id(value: Any, role: str) -> None:
    """Keep optional presentation authors bounded and attached only to assistant turns."""
    if value is None:
        return
    if role != "assistant" or not isinstance(value, str) or _SAFE_ID.fullmatch(value) is None:
        raise ConversationError("turn speaker is invalid")


def _safe_request_detail(value: Any, request_id: str, role: str) -> dict[str, Any] | None:
    """Treat inspector detail as optional while retaining the existing bounded validator."""
    try:
        return _validate_request_detail(value, request_id, role)
    except (ConversationError, TypeError, ValueError, OverflowError, RecursionError):
        return None


def _validate_request_detail(value: Any, request_id: str, role: str) -> dict[str, Any] | None:
    if value is None:
        return None
    if role != "assistant" or not isinstance(value, dict) or value.get("request_id") != request_id:
        raise ConversationError("request detail is invalid")
    try:
        encoded = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ConversationError("request detail is invalid") from error
    if len(encoded) > _MAX_DETAIL_BYTES or set(value) - {
        "request_id",
        "operational",
        "changes",
        "estimated_cost",
    }:
        raise ConversationError("request detail is invalid")
    operational = value.get("operational")
    if (
        not isinstance(operational, dict)
        or set(operational)
        - {
            "total_duration_ms",
            "product_execution_duration_ms",
            "browser_product_duration_ms",
            "queue_wait_duration_ms",
            "coverage",
            "stages",
            "activity",
        }
        or not isinstance(operational.get("stages"), list)
        or len(operational["stages"]) > 16
    ):
        raise ConversationError("request detail is invalid")
    if operational.get("total_duration_ms") is not None and not _safe_number(
        operational.get("total_duration_ms")
    ):
        raise ConversationError("request detail is invalid")
    for key in (
        "product_execution_duration_ms",
        "browser_product_duration_ms",
        "queue_wait_duration_ms",
    ):
        if key in operational and not _safe_number(operational[key]):
            raise ConversationError("request detail is invalid")
    if "coverage" in operational:
        _validate_coverage(operational["coverage"])
    for stage in operational["stages"]:
        _validate_detail_stage(stage, allow_calls=True)
    if "activity" in operational:
        _validate_request_activity(operational["activity"])
    if "changes" in value:
        _validate_detail_changes(value["changes"])
    if "estimated_cost" in value:
        _validate_estimated_cost(value["estimated_cost"])
    return json.loads(encoded)


def _validate_request_activity(value: Any) -> None:
    """Keep the already projected, bounded Journey activity in durable assistant turns."""
    if not isinstance(value, list) or len(value) > 96:
        raise ConversationError("request detail is invalid")

    def safe_value(item: Any, depth: int = 0) -> bool:
        if item is None or isinstance(item, (bool, int, float)):
            return not isinstance(item, float) or math.isfinite(item)
        if isinstance(item, str):
            return len(item.encode("utf-8")) <= 4096
        if depth >= 4:
            return False
        if isinstance(item, list):
            return len(item) <= 64 and all(safe_value(child, depth + 1) for child in item)
        if isinstance(item, dict):
            return len(item) <= 32 and all(
                isinstance(key, str) and len(key) <= 80 and safe_value(child, depth + 1)
                for key, child in item.items()
            )
        return False

    for entry in value:
        if (
            not isinstance(entry, dict)
            or set(entry) - {"name", "outcome", "unit_id", "summary"}
            or not isinstance(entry.get("name"), str)
            or not entry["name"]
            or len(entry["name"]) > 80
            or not isinstance(entry.get("outcome"), str)
            or len(entry["outcome"]) > 40
            or (
                "unit_id" in entry
                and (
                    not isinstance(entry["unit_id"], str)
                    or not entry["unit_id"].isdigit()
                    or len(entry["unit_id"]) > 3
                )
            )
            or (
                "summary" in entry
                and (not isinstance(entry["summary"], dict) or not safe_value(entry["summary"]))
            )
        ):
            raise ConversationError("request detail is invalid")


def _safe_number(value: Any) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and value >= 0
    )


def _validate_coverage(value: Any) -> None:
    """Reject malformed child-union timing before persisting request detail."""
    keys = {"attributed_ms", "unattributed_ms", "coverage_pct", "overlapping_ms"}
    if (
        not isinstance(value, dict)
        or set(value) != keys
        or any(not _safe_number(value[key]) for key in keys)
        or value["coverage_pct"] > 100
    ):
        raise ConversationError("request detail is invalid")


def _validate_detail_spans(value: Any) -> None:
    """Allow only bounded, content-free repeated operation intervals."""
    if not isinstance(value, list) or len(value) > 128:
        raise ConversationError("request detail is invalid")
    for span in value:
        if (
            not isinstance(span, dict)
            or set(span) - {"name", "outcome", "start_offset_ms", "duration_ms", "error_category"}
            or not isinstance(span.get("name"), str)
            or len(span["name"]) > 80
            or not isinstance(span.get("outcome"), str)
            or len(span["outcome"]) > 80
            or not _safe_number(span.get("start_offset_ms"))
            or not _safe_number(span.get("duration_ms"))
            or (
                span.get("error_category") is not None
                and (
                    not isinstance(span["error_category"], str) or len(span["error_category"]) > 120
                )
            )
        ):
            raise ConversationError("request detail is invalid")


def _validate_detail_stage(value: Any, *, allow_calls: bool) -> None:
    allowed = {
        "name",
        "outcome",
        "duration_ms",
        "model",
        "reasoning_effort",
        "error_category",
        "estimated_cost_usd",
        "usage",
        "provider_calls",
        "start_offset_ms",
        "substeps",
        "coverage",
        "input_sizes",
        "validation_stage",
        "validation_code",
        "provider_status",
        "incomplete_reason",
        "parse_status",
        "result_kind",
        "response_id",
        "ordinal",
        "attempt_count",
        "output_text_chars",
        "output_text_bytes",
    }
    if (
        not isinstance(value, dict)
        or set(value) - allowed
        or not isinstance(value.get("name"), str)
        or not isinstance(value.get("outcome"), str)
        or len(value["name"]) > 80
        or len(value["outcome"]) > 80
    ):
        raise ConversationError("request detail is invalid")
    for key in ("model", "reasoning_effort", "error_category"):
        if value.get(key) is not None and (
            not isinstance(value[key], str) or len(value[key]) > 120
        ):
            raise ConversationError("request detail is invalid")
    if value.get("duration_ms") is not None and not _safe_number(value["duration_ms"]):
        raise ConversationError("request detail is invalid")
    if value.get("estimated_cost_usd") is not None and not _safe_number(
        value["estimated_cost_usd"]
    ):
        raise ConversationError("request detail is invalid")
    if value.get("start_offset_ms") is not None and not _safe_number(value["start_offset_ms"]):
        raise ConversationError("request detail is invalid")
    if "coverage" in value:
        _validate_coverage(value["coverage"])
    if "substeps" in value:
        _validate_detail_spans(value["substeps"])
    if "input_sizes" in value:
        sizes = value["input_sizes"]
        allowed_sizes = {
            "fixed_instructions_bytes",
            "retrieval_capabilities_bytes",
            "write_capabilities_bytes",
            "recent_context_bytes",
            "luna_rules_examples_bytes",
            "user_request_bytes",
            "structured_output_schema_bytes",
            "request_bytes",
        }
        if (
            not isinstance(sizes, dict)
            or set(sizes) - allowed_sizes
            or len(sizes) > 12
            or any(
                not isinstance(number, int) or isinstance(number, bool) or number < 0
                for number in sizes.values()
            )
        ):
            raise ConversationError("request detail is invalid")
    for key in (
        "validation_stage",
        "validation_code",
        "provider_status",
        "incomplete_reason",
        "parse_status",
        "result_kind",
        "response_id",
    ):
        if value.get(key) is not None and (
            not isinstance(value[key], str)
            or len(value[key]) > (160 if key == "response_id" else 120)
        ):
            raise ConversationError("request detail is invalid")
    for key in ("ordinal", "attempt_count", "output_text_chars", "output_text_bytes"):
        if value.get(key) is not None and (
            not isinstance(value[key], int) or isinstance(value[key], bool) or value[key] < 0
        ):
            raise ConversationError("request detail is invalid")
    if value.get("usage") is not None:
        usage = value["usage"]
        if (
            not isinstance(usage, dict)
            or set(usage)
            - {
                "input_tokens",
                "cached_input_tokens",
                "cache_write_tokens",
                "output_tokens",
                "reasoning_tokens",
            }
            or any(
                not isinstance(number, int) or isinstance(number, bool) or number < 0
                for number in usage.values()
            )
        ):
            raise ConversationError("request detail is invalid")
    calls = value.get("provider_calls", [])
    if not isinstance(calls, list) or len(calls) > 32 or (not allow_calls and calls):
        raise ConversationError("request detail is invalid")
    for call in calls:
        _validate_detail_stage(call, allow_calls=False)


def _validate_detail_changes(value: Any) -> None:
    if (
        not isinstance(value, dict)
        or set(value) - {"affected_stable_note_ids", "units"}
        or not isinstance(value.get("affected_stable_note_ids"), list)
        or not isinstance(value.get("units"), list)
        or len(value["affected_stable_note_ids"]) > 64
        or len(value["units"]) > 64
    ):
        raise ConversationError("request detail is invalid")
    if any(
        not isinstance(item, str) or len(item) > 128 for item in value["affected_stable_note_ids"]
    ):
        raise ConversationError("request detail is invalid")
    for unit in value["units"]:
        if (
            not isinstance(unit, dict)
            or set(unit) - {"stable_note_id", "operation", "status"}
            or not isinstance(unit.get("status"), str)
            or len(unit["status"]) > 80
            or (
                unit.get("stable_note_id") is not None
                and (
                    not isinstance(unit["stable_note_id"], str) or len(unit["stable_note_id"]) > 128
                )
            )
            or (
                unit.get("operation") is not None
                and (not isinstance(unit["operation"], str) or len(unit["operation"]) > 80)
            )
        ):
            raise ConversationError("request detail is invalid")


_COST_STATUSES = {"estimated", "partial", "unavailable"}


def _validate_cost_tokens(value: Any) -> None:
    if (
        not isinstance(value, dict)
        or set(value) - {"input", "cached_input", "output"}
        or not all(isinstance(item, int) and 0 <= item < 10**12 for item in value.values())
    ):
        raise ConversationError("request detail is invalid")


def _validate_estimated_cost(value: Any) -> None:
    """Estimated cost (``odyssey_core.cost_estimate``): known part, never an invented zero."""
    if (
        not isinstance(value, dict)
        or set(value) - {"status", "amount_usd", "pricing_basis", "tokens", "by_agent", "replayed"}
        or value.get("status") not in _COST_STATUSES
        or not isinstance(value.get("pricing_basis"), str)
        or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value["pricing_basis"])
        or ("replayed" in value and value["replayed"] is not True)
    ):
        raise ConversationError("request detail is invalid")
    amount = value.get("amount_usd")
    if value["status"] == "unavailable":
        if amount is not None:
            raise ConversationError("request detail is invalid")
    elif not _safe_number(amount):
        raise ConversationError("request detail is invalid")
    if "tokens" in value:
        _validate_cost_tokens(value["tokens"])
    agents = value.get("by_agent", [])
    if not isinstance(agents, list) or len(agents) > 8:
        raise ConversationError("request detail is invalid")
    for row in agents:
        if (
            not isinstance(row, dict)
            or set(row) - {"agent", "status", "amount_usd", "calls", "unknown_calls", "tokens"}
            or not isinstance(row.get("agent"), str)
            or not 0 < len(row["agent"]) <= 40
            or row.get("status") not in _COST_STATUSES
            or not all(
                isinstance(row.get(key), int) and 0 <= row[key] <= 1000
                for key in ("calls", "unknown_calls")
            )
        ):
            raise ConversationError("request detail is invalid")
        if row["status"] == "unavailable":
            if row.get("amount_usd") is not None:
                raise ConversationError("request detail is invalid")
        elif not _safe_number(row.get("amount_usd")):
            raise ConversationError("request detail is invalid")
        if "tokens" in row:
            _validate_cost_tokens(row["tokens"])


def _encode_cursor(actor: str, offset: int) -> str:
    return (
        __import__("base64")
        .urlsafe_b64encode(
            json.dumps({"a": hashlib.sha256(actor.encode()).hexdigest(), "o": offset}).encode()
        )
        .decode()
        .rstrip("=")
    )


def _decode_cursor(value: str, actor: str, total: int) -> int:
    try:
        payload = json.loads(
            __import__("base64").urlsafe_b64decode(value + "=" * (-len(value) % 4))
        )
    except Exception as error:
        raise ConversationError("conversation cursor is invalid") from error
    if (
        not isinstance(payload, dict)
        or payload.get("a") != hashlib.sha256(actor.encode()).hexdigest()
        or not isinstance(payload.get("o"), int)
        or not 0 <= payload["o"] <= total
    ):
        raise ConversationError("conversation cursor is invalid")
    return payload["o"]


def _title(value: str) -> str:
    compact = " ".join(value.split())
    return compact[:80] + ("…" if len(compact) > 80 else "")
