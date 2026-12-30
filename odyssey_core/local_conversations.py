"""Root-bound, segmented conversation presentation state."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import shutil
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import Any
from uuid import uuid4

from .conversations import (
    _CHUNK_MAX_TURNS,
    _PAGE_DEFAULT_TURNS,
    _PAGE_MAX_TURNS,
    _RECENT_CONTEXT_MAX_BYTES,
    _RECENT_CONTEXT_MAX_TURNS,
    MAIN_CONVERSATION_ID,
    ConversationError,
    _safe_request_detail,
    _timestamp,
    _validate_actor,
    _validate_addressed_agent,
    _validate_attachments,
    _validate_id,
    _validate_speaker_id,
    _validate_turn,
)
from .note_result_snapshots import NoteResultSnapshotError, validate_note_result_snapshot
from .thread_follow_up import ConversationFacts

_MAX_RECORD_BYTES = 256 * 1024
_MAX_TURN_TEXT_BYTES = 64 * 1024


def _original_presentations(value: list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    """Return presentation identities as originally committed, ignoring editable drafts only."""
    if value is None:
        return None
    original = []
    for presentation in value:
        item = dict(presentation)
        report = item.get("feedback_report_original", item.get("feedback_report"))
        item.pop("feedback_report", None)
        item.pop("feedback_report_original", None)
        if report is not None:
            item["feedback_report"] = report
            item["feedback_report_original"] = report
        original.append(item)
    return original


class ConversationRootResolver:
    """Resolve authenticated actors to isolated, user-local conversation roots.

    This is the hosted compatibility boundary.  The root-bound store receives no actor identity and
    therefore does not persist it inside its new manifest, chunks, or request index.
    """

    def __init__(self, state_root: Path) -> None:
        self._root = state_root / "conversations"

    @property
    def base(self) -> Path:
        """The state root that holds every account's conversation root."""
        return self._root.parent

    def resolve(self, actor_id: str) -> Path:
        """Return one stable local state root for a validated internal actor."""
        actor = _validate_actor(actor_id)
        return self._root / hashlib.sha256(actor.encode("utf-8")).hexdigest()


class ConversationActiveError(ConversationError):
    """The latest request has not reached a terminal state and cannot be archived yet."""


class LocalConversationStore:
    """Persist one local root's durable segmented conversation transcript.

    Each JSON document is atomically replaced.  A corrupt manifest, chunk, cursor, or incomplete
    migration fails closed.  This store is presentation/operational state only: it is not a vault,
    semantic index, retrieval corpus, or multi-user tenancy layer.
    """

    def __init__(self, root: Path, conversation_id: str = MAIN_CONVERSATION_ID) -> None:
        _validate_id(conversation_id, "conversation_id")
        self._root = root
        self._conversation_id = conversation_id
        self._cursor_key = hashlib.sha256(f"{root.absolute()}:{conversation_id}".encode()).digest()

    @classmethod
    def load_interface_language(cls, root: Path) -> str | None:
        """Read the authenticated actor's UI-language preference from the local state root."""
        path = root / "preferences.json"
        if not path.exists():
            return None
        record = cls._read_json(path)
        if set(record) != {"version", "interface_language"} or record.get("version") != 1:
            raise ConversationError("actor preferences are invalid")
        language = record.get("interface_language")
        if language not in {"es", "ca", "fr", "en"}:
            raise ConversationError("actor preferences are invalid")
        return language

    @classmethod
    def save_interface_language(cls, root: Path, language: str) -> dict[str, str]:
        """Persist one supported language without storing actor identity or touching notes."""
        if language not in {"es", "ca", "fr", "en"}:
            raise ConversationError("interface language is invalid")
        cls._write(root / "preferences.json", {"version": 1, "interface_language": language})
        return {"language": language}

    def load_or_create_main(self, *, now: str) -> dict[str, Any]:
        """Return this conversation, creating it once and migrating legacy `main` if needed."""
        if self._main_directory().exists():
            return self.load_main_page()
        if self._conversation_id == MAIN_CONVERSATION_ID and self._legacy_main_path().exists():
            self._migrate_legacy_main()
            return self.load_main_page()
        self._write(
            self._main_directory() / "manifest.json",
            {
                "conversation_id": self._conversation_id,
                "created_at": _timestamp(now),
                "updated_at": _timestamp(now),
                "turn_count": 0,
                "chunks": [],
            },
        )
        return self.load_main_page()

    @classmethod
    def create_conversation(
        cls, root: Path, *, now: str, conversation_id: str | None = None
    ) -> dict[str, Any]:
        """Create a fresh, empty durable thread under an actor-owned state root."""
        identifier = conversation_id or f"thread-{uuid4().hex}"
        _validate_id(identifier, "conversation_id")
        if identifier == MAIN_CONVERSATION_ID:
            raise ConversationError("main conversation already exists")
        store = cls(root, identifier)
        if store._main_directory().exists():
            return store.load_main_page()
        return store.load_or_create_main(now=now)

    @classmethod
    def list_conversations(
        cls, root: Path, *, workspace: str = "default", include_archived: bool = False
    ) -> list[dict[str, Any]]:
        """Return actor-owned main and thread summaries, newest activity first."""
        identifiers: list[str] = []
        main = cls(root, MAIN_CONVERSATION_ID)
        if main._legacy_main_path().exists() and not main._main_directory().exists():
            main._migrate_legacy_main()
        if main._main_directory().exists():
            identifiers.append(MAIN_CONVERSATION_ID)
        threads = root / "threads"
        if threads.exists():
            if threads.is_symlink() or not threads.is_dir():
                raise ConversationError("conversation thread index is unsafe")
            for directory in threads.iterdir():
                if directory.is_symlink() or not directory.is_dir():
                    raise ConversationError("conversation thread index is unsafe")
                manifest = cls._read_json(directory / "manifest.json")
                identifier = manifest.get("conversation_id")
                try:
                    _validate_id(identifier, "conversation_id")
                except ConversationError as error:
                    raise ConversationError("conversation thread index is invalid") from error
                expected = hashlib.sha256(identifier.encode("utf-8")).hexdigest()
                if identifier == MAIN_CONVERSATION_ID or directory.name != expected:
                    raise ConversationError("conversation thread index is invalid")
                identifiers.append(identifier)

        summaries: list[dict[str, Any]] = []
        for identifier in identifiers:
            archived = cls._is_archived(root, identifier, workspace)
            if not include_archived and archived:
                continue
            store = cls(root, identifier)
            manifest = store._manifest()
            first = store._slice(manifest, 0, min(1, manifest["turn_count"]))
            latest = store._slice(
                manifest, max(0, manifest["turn_count"] - 40), manifest["turn_count"]
            )
            first_user = next((turn["text"] for turn in first if turn["role"] == "user"), "")
            first_message = first_user or (
                first[0]["text"] if first and first[0]["role"] == "assistant" else ""
            )
            last_user_turn = next(
                (turn for turn in reversed(latest) if turn["role"] == "user"), None
            )
            last_assistant = next(
                (
                    turn
                    for turn in reversed(latest)
                    if turn["role"] == "assistant"
                    and last_user_turn is not None
                    and turn["request_id"] == last_user_turn["request_id"]
                ),
                None,
            )
            last_user = last_user_turn["text"] if last_user_turn else ""
            response_count = 0
            has_conversational_support = False
            user_turns = 0
            facts = ConversationFacts()
            for chunk in manifest["chunks"]:
                for turn in store._read_chunk(store._chunk_path(chunk["name"]), chunk["count"])[
                    "turns"
                ]:
                    if turn["role"] == "user":
                        user_turns += 1
                    if turn["role"] == "assistant":
                        response_count += 1
                        facts.add_snapshot(turn.get("note_result_snapshot"))
                        # Conversational agents (Atenea's guide, Hefesto) keep a thread active.
                        has_conversational_support |= turn.get("speaker_id") in {
                            "athena_guide",
                            "hefesto",
                            "mnemosyne",
                        }
            summaries.append(
                {
                    "conversation_id": identifier,
                    "created_at": manifest["created_at"],
                    "updated_at": manifest["updated_at"],
                    "archived": archived,
                    "turn_count": manifest["turn_count"],
                    "initial_message": first_message,
                    "latest_message": last_user,
                    "response_count": response_count,
                    "status": (
                        last_assistant.get("status")
                        if last_assistant
                        else latest[-1].get("status")
                        if not last_user_turn and latest and latest[-1]["role"] == "assistant"
                        else None
                    ),
                    "summary": last_assistant["text"][:240]
                    if last_assistant
                    else (
                        latest[-1]["text"][:240]
                        if not last_user_turn and latest and latest[-1]["role"] == "assistant"
                        else ""
                    ),
                    "request_detail": last_assistant.get("request_detail")
                    if last_assistant
                    else None,
                    "last_speaker_id": last_assistant.get("speaker_id") if last_assistant else None,
                    "has_conversational_support": has_conversational_support,
                    "note_result_snapshot": last_assistant.get("note_result_snapshot")
                    if last_assistant
                    else None,
                    # Inputs of the follow-up state; the runtime derives it and removes this.
                    "_follow_up": {
                        "facts": facts,
                        "user_turns": user_turns,
                        "closed_at_user_turns": cls._follow_up_closure(root, identifier, workspace),
                        "offer_pending": _offers_next_step(last_assistant),
                    },
                    "_pending_request": (
                        {
                            "request_id": last_user_turn["request_id"],
                            "message": last_user_turn["text"],
                        }
                        if last_user_turn is not None and last_assistant is None
                        else None
                    ),
                }
            )
        return sorted(
            summaries, key=lambda item: (item["updated_at"], item["conversation_id"]), reverse=True
        )

    @classmethod
    def ensure_welcome(
        cls,
        root: Path,
        *,
        conversation_id: str,
        language: str,
        messages: dict[str, tuple[str, ...]],
        now: str,
        workspace: str,
        allow_existing_history: bool = False,
        previous_messages: dict[str, tuple[str, ...]] | None = None,
    ) -> bool:
        """Seed or repair one actor-owned welcome using durable turn IDs, under the runtime lock."""
        store = cls(root, conversation_id)
        if cls._is_archived(root, conversation_id, workspace):
            return False
        if not store._main_directory().exists():
            if not allow_existing_history and any(
                item["conversation_id"] != MAIN_CONVERSATION_ID
                or item["turn_count"] != 0
                or item["archived"]
                for item in cls.list_conversations(root, workspace=workspace, include_archived=True)
            ):
                return False
            store.load_or_create_main(now=now)
        page = store.load_main_page()
        turns = page["turns"]
        if page["has_older"]:
            return False
        prefix = conversation_id
        first = store._request_entry(f"{prefix}-01", "assistant")
        legacy_language = next(
            (
                locale
                for locale, rows in (previous_messages or {}).items()
                if first is not None and rows[0] == first["text"]
            ),
            None,
        )
        if legacy_language is not None:
            # The original automatic turns have immutable request IDs. Append the
            # refreshed guide under distinct IDs; never replace a user transcript.
            original = previous_messages[legacy_language]
            legacy_count = min(len(turns), len(original))
            if any(
                turn["role"] != "assistant"
                or turn.get("speaker_id") != "athena_guide"
                or turn["request_id"] != f"{conversation_id}-{i + 1:02d}"
                or turn["text"] != original[i]
                for i, turn in enumerate(turns[:legacy_count])
            ):
                return False
            prefix = f"{conversation_id}-redesign"
            turns = turns[legacy_count:]
            if any(
                turn["role"] != "assistant"
                or turn.get("speaker_id") != "athena_guide"
                or turn["request_id"] != f"{prefix}-{i + 1:02d}"
                for i, turn in enumerate(turns)
            ):
                return False
            # Repair an interrupted original seed before extending it.
            for index in range(legacy_count, len(original)):
                store.append_turn(
                    request_id=f"{conversation_id}-{index + 1:02d}",
                    role="assistant",
                    text=original[index],
                    status="completed",
                    speaker_id="athena_guide",
                    created_at=now,
                )
            first = store._request_entry(f"{prefix}-01", "assistant")
        if len(turns) >= len(messages[language]):
            return False
        # A previously interrupted write can have an idempotency record before its
        # manifest commit. Reuse its original language, even from a different device.
        if first is not None:
            language = next(
                (locale for locale, rows in messages.items() if rows[0] == first["text"]), language
            )
        if any(
            turn["role"] != "assistant"
            or turn.get("speaker_id") != "athena_guide"
            or turn["request_id"] != f"{prefix}-{i + 1:02d}"
            or turn["text"] != messages[language][i]
            for i, turn in enumerate(turns)
        ):
            return False  # Never rewrite or insert messages in a conversation already in use.
        for index, text in enumerate(messages[language], 1):
            store.append_turn(
                request_id=f"{prefix}-{index:02d}",
                role="assistant",
                text=text,
                status="completed",
                speaker_id="athena_guide",
                created_at=now,
            )
        return True

    @classmethod
    def archive_conversation(
        cls, root: Path, conversation_id: str, *, now: str, workspace: str = "default"
    ) -> dict[str, Any]:
        """Hide a transcript from the feed without changing its durable conversation data."""
        _validate_id(conversation_id, "conversation_id")
        if conversation_id not in {
            item["conversation_id"] for item in cls.list_conversations(root, workspace=workspace)
        }:
            # An already archived ID is an idempotent success; unknown IDs remain unavailable.
            if not cls._is_archived(root, conversation_id, workspace):
                raise ConversationError("conversation is unavailable")
        marker = cls._archive_path(root, conversation_id, workspace)
        if not marker.exists():
            cls._write(
                marker,
                {
                    "conversation_id": conversation_id,
                    "workspace_digest": hashlib.sha256(workspace.encode("utf-8")).hexdigest(),
                    "archived_at": _timestamp(now),
                },
            )
        return {"conversation_id": conversation_id, "archived": True}

    @classmethod
    def restore_conversation(
        cls, root: Path, conversation_id: str, *, workspace: str = "default"
    ) -> dict[str, Any]:
        """Restore one archived actor-owned thread without changing its transcript."""
        _validate_id(conversation_id, "conversation_id")
        summaries = cls.list_conversations(root, workspace=workspace, include_archived=True)
        if conversation_id not in {item["conversation_id"] for item in summaries}:
            raise ConversationError("conversation is unavailable")
        marker = cls._archive_path(root, conversation_id, workspace)
        if cls._is_archived(root, conversation_id, workspace):
            marker.unlink()
            directory = os.open(marker.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        return {"conversation_id": conversation_id, "archived": False}

    @classmethod
    def set_follow_up(
        cls,
        root: Path,
        conversation_id: str,
        state: str,
        *,
        now: str,
        workspace: str = "default",
    ) -> dict[str, Any]:
        """Record or remove the person's explicit close of a conversation's follow-up.

        Closing records how many of the person's messages it saw: a later message reopens the
        conversation without rewriting this file. Closing never changes a turn or a fact.
        """
        _validate_id(conversation_id, "conversation_id")
        if state not in {"closed", "open"}:
            raise ConversationError("follow-up state is invalid")
        store = cls(root, conversation_id)
        manifest = store._manifest()
        marker = cls._follow_up_path(root, conversation_id, workspace)
        if state == "open":
            if cls._follow_up_closure(root, conversation_id, workspace) is not None or (
                marker.exists() and not marker.is_symlink()
            ):
                marker.unlink()
                cls._fsync_parent(marker)
            return {"conversation_id": conversation_id, "closed": False}
        user_turns = 0
        for chunk in manifest["chunks"]:
            user_turns += sum(
                turn["role"] == "user"
                for turn in store._read_chunk(store._chunk_path(chunk["name"]), chunk["count"])[
                    "turns"
                ]
            )
        current = cls._follow_up_closure(root, conversation_id, workspace)
        if current != user_turns:
            cls._write(
                marker,
                {
                    "conversation_id": conversation_id,
                    "workspace_digest": hashlib.sha256(workspace.encode("utf-8")).hexdigest(),
                    "closed_at": _timestamp(now),
                    "user_turns": user_turns,
                },
            )
        return {"conversation_id": conversation_id, "closed": True}

    @staticmethod
    def _fsync_parent(path: Path) -> None:
        directory = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory)
        finally:
            os.close(directory)

    @classmethod
    def _follow_up_path(cls, root: Path, conversation_id: str, workspace: str) -> Path:
        workspace_digest = hashlib.sha256(workspace.encode("utf-8")).hexdigest()
        conversation_digest = hashlib.sha256(conversation_id.encode("utf-8")).hexdigest()
        return root / "follow-up" / workspace_digest / f"{conversation_digest}.json"

    @classmethod
    def _follow_up_closure(cls, root: Path, conversation_id: str, workspace: str) -> int | None:
        """The person's messages an explicit close saw, or ``None`` when not closed."""
        path = cls._follow_up_path(root, conversation_id, workspace)
        if not path.exists() and not path.is_symlink():
            return None
        if path.is_symlink() or path.parent.resolve() != path.parent.absolute():
            raise ConversationError("conversation follow-up path is unsafe")
        record = cls._read_json(path)
        user_turns = record.get("user_turns")
        if (
            set(record) != {"conversation_id", "workspace_digest", "closed_at", "user_turns"}
            or record.get("conversation_id") != conversation_id
            or record.get("workspace_digest")
            != hashlib.sha256(workspace.encode("utf-8")).hexdigest()
            or not isinstance(user_turns, int)
            or isinstance(user_turns, bool)
            or user_turns < 0
        ):
            raise ConversationError("conversation follow-up index is invalid")
        try:
            _timestamp(record["closed_at"])
        except (ConversationError, TypeError) as error:
            raise ConversationError("conversation follow-up index is invalid") from error
        return user_turns

    def follow_up_inputs(self, *, workspace: str = "default") -> dict[str, Any]:
        """The same follow-up inputs the list gives, for one conversation."""
        manifest = self._manifest()
        facts = ConversationFacts()
        user_turns = 0
        last_user: Mapping[str, Any] | None = None
        last_assistant: Mapping[str, Any] | None = None
        for chunk in manifest["chunks"]:
            for turn in self._read_chunk(self._chunk_path(chunk["name"]), chunk["count"])["turns"]:
                if turn["role"] == "user":
                    user_turns += 1
                    last_user = turn
                elif turn["role"] == "assistant":
                    facts.add_snapshot(turn.get("note_result_snapshot"))
                    if last_user is None or turn["request_id"] == last_user["request_id"]:
                        last_assistant = turn
        if last_user is not None and (
            last_assistant is None or last_assistant["request_id"] != last_user["request_id"]
        ):
            last_assistant = None
        return {
            "facts": facts,
            "user_turns": user_turns,
            "closed_at_user_turns": self._follow_up_closure(
                self._root, self._conversation_id, workspace
            ),
            "status": last_assistant.get("status") if last_assistant else None,
            "speaker_id": last_assistant.get("speaker_id") if last_assistant else None,
            "offer_pending": _offers_next_step(last_assistant),
        }

    @classmethod
    def _archive_path(cls, root: Path, conversation_id: str, workspace: str) -> Path:
        workspace_digest = hashlib.sha256(workspace.encode("utf-8")).hexdigest()
        conversation_digest = hashlib.sha256(conversation_id.encode("utf-8")).hexdigest()
        return root / "feed-archive" / workspace_digest / f"{conversation_digest}.json"

    @classmethod
    def _is_archived(cls, root: Path, conversation_id: str, workspace: str) -> bool:
        path = cls._archive_path(root, conversation_id, workspace)
        if not path.exists():
            return False
        if path.parent.resolve() != path.parent.absolute() or path.is_symlink():
            raise ConversationError("conversation archive path is unsafe")
        record = cls._read_json(path)
        if (
            set(record) != {"conversation_id", "workspace_digest", "archived_at"}
            or record.get("conversation_id") != conversation_id
            or record.get("workspace_digest")
            != hashlib.sha256(workspace.encode("utf-8")).hexdigest()
        ):
            raise ConversationError("conversation archive index is invalid")
        try:
            _timestamp(record["archived_at"])
        except (ConversationError, TypeError) as error:
            raise ConversationError("conversation archive index is invalid") from error
        return True

    def load_main_page(
        self, *, limit: int = _PAGE_DEFAULT_TURNS, before: str | None = None
    ) -> dict[str, Any]:
        """Return one chronological page without deserializing unrelated history chunks."""
        if (
            not isinstance(limit, int)
            or isinstance(limit, bool)
            or not 1 <= limit <= _PAGE_MAX_TURNS
        ):
            raise ConversationError("conversation page limit is invalid")
        manifest = self._manifest()
        end = (
            manifest["turn_count"]
            if before is None
            else self._decode_cursor(before, manifest["turn_count"])
        )
        start = max(0, end - limit)
        return {
            "conversation_id": self._conversation_id,
            "created_at": manifest["created_at"],
            "updated_at": manifest["updated_at"],
            "turns": self._slice(manifest, start, end),
            "has_older": start > 0,
            "before": self._encode_cursor(start) if start else None,
        }

    def append_turn(
        self,
        *,
        request_id: str,
        role: str,
        text: str,
        created_at: str,
        status: str | None = None,
        request_detail: dict[str, Any] | None = None,
        note_result_snapshot: dict[str, Any] | None = None,
        speaker_id: str | None = None,
        feedback_report: str | None = None,
        presentations: list[dict[str, Any]] | None = None,
        addressed_agent: str | None = None,
        attachments: list[str] | None = None,
    ) -> dict[str, Any]:
        """Append one turn using a constant-time operational request-id lookup."""
        _validate_id(request_id, "request_id")
        if (
            role not in {"user", "assistant"}
            or not isinstance(text, str)
            or not text.strip()
            or len(text.encode("utf-8")) > _MAX_TURN_TEXT_BYTES
        ):
            raise ConversationError("turn is invalid")
        if status is not None and (not isinstance(status, str) or len(status) > 80):
            raise ConversationError("turn is invalid")
        _validate_speaker_id(speaker_id, role)
        _validate_addressed_agent(addressed_agent, role)
        _validate_attachments(attachments, role)
        if feedback_report is not None and (
            role != "assistant"
            or not isinstance(feedback_report, str)
            or len(feedback_report.encode("utf-8")) > 8192
        ):
            raise ConversationError("conversation feedback report is invalid")
        candidate = {
            "request_id": request_id,
            "role": role,
            "text": text,
            "created_at": _timestamp(created_at),
            "status": status,
        }
        if speaker_id is not None:
            candidate["speaker_id"] = speaker_id
        if feedback_report is not None:
            candidate["feedback_report"] = feedback_report
            candidate["feedback_report_original"] = feedback_report
        if presentations is not None:
            candidate["presentations"] = presentations
        if addressed_agent is not None:
            candidate["addressed_agent"] = addressed_agent
        if attachments is not None:
            candidate["attachments"] = list(attachments)
        _validate_turn(candidate)
        # Inspector detail is optional telemetry. Keep its existing safe projection when valid,
        # but never let a bad/mismatched detail object veto the visible product turn.
        detail = _safe_request_detail(request_detail, request_id, role)
        try:
            snapshot = validate_note_result_snapshot(note_result_snapshot)
        except NoteResultSnapshotError as error:
            raise ConversationError("turn snapshot is invalid") from error
        if snapshot is not None and role != "assistant":
            raise ConversationError("turn snapshot is invalid")
        self.load_or_create_main(now=created_at)
        existing = self._request_entry(request_id, role)
        if existing is not None:
            if (
                existing["text"] != text
                or ("status" in existing and existing["status"] != status)
                or existing.get("speaker_id") != speaker_id
                or existing.get("addressed_agent") != addressed_agent
                or existing.get("attachments") != attachments
                or existing.get("feedback_report_original", existing.get("feedback_report"))
                != feedback_report
                or _original_presentations(existing.get("presentations"))
                != _original_presentations(presentations)
            ):
                raise ConversationError("request ID is already bound to another turn")
            committed = self._find_committed_turn(request_id, role)
            recorded_snapshot = (
                existing.get("note_result_snapshot")
                if "note_result_snapshot" in existing
                else committed.get("note_result_snapshot")
                if committed is not None
                else None
            )
            if recorded_snapshot != (snapshot.to_payload() if snapshot else None):
                raise ConversationError("request ID is already bound to another turn")
            if committed is not None:
                if (
                    committed["text"] != text
                    or committed.get("status") != status
                    or committed.get("note_result_snapshot")
                    != (snapshot.to_payload() if snapshot else None)
                    or committed.get("speaker_id") != speaker_id
                    or committed.get("addressed_agent") != addressed_agent
                    or committed.get("attachments") != attachments
                    or committed.get("feedback_report_original", committed.get("feedback_report"))
                    != feedback_report
                    or _original_presentations(committed.get("presentations"))
                    != _original_presentations(presentations)
                ):
                    raise ConversationError("request ID index does not match its committed turn")
                return self.load_main_page()

        manifest = self._manifest()
        chunks = manifest["chunks"]
        target = self._chunk_path(chunks[-1]["name"]) if chunks else self._chunk_path("000001.json")
        chunk = (
            {"turns": []}
            if not chunks
            else self._read_committed_chunk_for_append(target, chunks[-1]["count"])
        )
        if len(chunk["turns"]) >= _CHUNK_MAX_TURNS:
            target = self._chunk_path(f"{len(chunks) + 1:06d}.json")
            chunk = {"turns": []}
        turn: dict[str, Any] = {
            "request_id": request_id,
            "role": role,
            "text": text,
            "created_at": _timestamp(created_at),
            "status": status,
        }
        if detail is not None:
            turn["request_detail"] = detail
        if snapshot is not None:
            turn["note_result_snapshot"] = snapshot.to_payload()
        if speaker_id is not None:
            turn["speaker_id"] = speaker_id
        if feedback_report is not None:
            turn["feedback_report"] = feedback_report
            turn["feedback_report_original"] = feedback_report
        if presentations is not None:
            turn["presentations"] = presentations
        if addressed_agent is not None:
            turn["addressed_agent"] = addressed_agent
        if attachments is not None:
            turn["attachments"] = list(attachments)
        chunk["turns"].append(turn)
        self._write(target, chunk)
        # The manifest is the visibility/commit point. Chunk and idempotency records
        # must reach stable storage before that point; retries repair a trailing chunk
        # or index left by interruption before the manifest replacement.
        self._write_request_entry(
            request_id,
            role,
            text,
            detail,
            snapshot.to_payload() if snapshot else None,
            status=status,
            speaker_id=speaker_id,
            feedback_report=feedback_report,
            feedback_report_original=feedback_report,
            presentations=presentations,
            addressed_agent=addressed_agent,
            attachments=attachments,
        )
        if chunks and target.name == chunks[-1]["name"]:
            chunks[-1]["count"] += 1
        else:
            chunks.append({"name": target.name, "count": 1})
        manifest["turn_count"] += 1
        manifest["updated_at"] = _timestamp(created_at)
        self._write(self._main_directory() / "manifest.json", manifest)
        return self.load_main_page()

    def update_feedback_report(
        self, request_id: str, report: str, *, updated_at: str, unit_id: str | None = None
    ) -> dict[str, Any]:
        """Edit only an assistant turn's reviewable feedback draft for this actor/thread."""
        _validate_id(request_id, "request_id")
        if unit_id is not None:
            _validate_id(unit_id, "unit_id")
        if not isinstance(report, str) or len(report.encode("utf-8")) > 8192:
            raise ConversationError("conversation feedback report is invalid")
        if not self._main_directory().exists() and not self._legacy_main_path().exists():
            raise ConversationError("assistant turn is unavailable")
        self.load_or_create_main(now=updated_at)
        entry = self._request_entry(request_id, "assistant")
        committed = self._find_committed_turn(request_id, "assistant")
        if entry is None or committed is None:
            raise ConversationError("assistant turn is unavailable")
        if unit_id is None:
            if "feedback_report" not in committed and "feedback_report_original" not in committed:
                raise ConversationError("assistant turn has no feedback draft")
            if "feedback_report_original" not in committed:
                committed["feedback_report_original"] = committed.get("feedback_report", "")
            committed["feedback_report"] = report
        else:
            presentations = committed.get("presentations", [])
            item = next((value for value in presentations if value.get("unit_id") == unit_id), None)
            if item is None or (
                "feedback_report" not in item and "feedback_report_original" not in item
            ):
                raise ConversationError("presentation has no feedback draft")
            if "feedback_report_original" not in item:
                item["feedback_report_original"] = item.get("feedback_report", "")
            item["feedback_report"] = report
            if committed.get("feedback_report") == item["feedback_report_original"]:
                if "feedback_report_original" not in committed:
                    committed["feedback_report_original"] = committed["feedback_report"]
                committed["feedback_report"] = report
        _validate_turn(committed)
        manifest = self._manifest()
        for descriptor in manifest["chunks"]:
            path = self._chunk_path(descriptor["name"])
            chunk = self._read_chunk(path, descriptor["count"])
            found = False
            for index, turn in enumerate(chunk["turns"]):
                if turn["request_id"] == request_id and turn["role"] == "assistant":
                    chunk["turns"][index] = committed
                    found = True
                    break
            if found:
                self._write(path, chunk)
                break
        for key in ("feedback_report", "feedback_report_original", "presentations"):
            if key in committed:
                entry[key] = committed[key]
            else:
                entry.pop(key, None)
        self._write(self._request_path(request_id, "assistant"), entry)
        manifest["updated_at"] = _timestamp(updated_at)
        self._write(self._main_directory() / "manifest.json", manifest)
        return self.load_main_page()

    def recent_context(
        self,
        *,
        exclude_request_id: str | None = None,
        max_turns: int = _RECENT_CONTEXT_MAX_TURNS,
        max_bytes: int = _RECENT_CONTEXT_MAX_BYTES,
        with_speakers: bool = False,
    ) -> list[dict[str, str]]:
        """Return only complete newest role/text turns within explicit planner bounds.

        ``with_speakers`` adds who said each assistant turn (its ``speaker_id``), for an agent
        that joins a conversation where others spoke before it.
        """
        if (
            not isinstance(max_turns, int)
            or not isinstance(max_bytes, int)
            or max_turns <= 0
            or max_bytes <= 0
        ):
            raise ConversationError("recent context bounds are invalid")
        if exclude_request_id is not None:
            _validate_id(exclude_request_id, "request_id")
        if not self._main_directory().exists():
            if self._legacy_main_path().exists():
                self._migrate_legacy_main()
            else:
                return []

        chunks = self._manifest()["chunks"]
        cancelled_requests: set[str] = set()
        selected: list[dict[str, str]] = []
        size = 0
        for entry in reversed(chunks):
            chunk_turns = self._read_chunk(self._chunk_path(entry["name"]), entry["count"])["turns"]
            for turn in reversed(chunk_turns):
                detail = turn.get("request_detail")
                rejected = (
                    isinstance(detail, dict)
                    and detail.get("product_reason") == "READ_THREAD_WRITE_REQUIRES_NEW_THREAD"
                )
                if turn["role"] == "assistant" and (turn.get("status") == "cancelled" or rejected):
                    cancelled_requests.add(turn["request_id"])
                if (
                    turn["request_id"] == exclude_request_id
                    or turn["request_id"] in cancelled_requests
                ):
                    continue
                item = {"role": turn["role"], "text": turn["text"]}
                if with_speakers and isinstance(turn.get("speaker_id"), str):
                    item["speaker"] = turn["speaker_id"]
                cost = len(
                    json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                )
                if len(selected) >= max_turns or size + cost > max_bytes:
                    return list(reversed(selected))
                selected.append(item)
                size += cost
                if len(selected) >= max_turns:
                    break
            if len(selected) >= max_turns:
                break
        return list(reversed(selected))

    def request_context(
        self,
        matches: Any,
        *,
        max_turns: int = _RECENT_CONTEXT_MAX_TURNS,
        max_bytes: int = _RECENT_CONTEXT_MAX_BYTES,
    ) -> tuple[str, list[dict[str, str]]] | None:
        """The person's message of the first request ``matches`` accepts, and the turns before it.

        For an action on something a past request wrote (a grey reference of its fact): what the
        person said then and what the conversation already held, within the planner bounds.
        """
        if not self._main_directory().exists():
            return None
        earlier: list[dict[str, str]] = []
        for entry in self._manifest()["chunks"]:
            for turn in self._read_chunk(self._chunk_path(entry["name"]), entry["count"])["turns"]:
                if turn["role"] == "user" and matches(turn["request_id"]):
                    selected: list[dict[str, str]] = []
                    size = 0
                    for item in reversed(earlier):
                        cost = len(json.dumps(item, ensure_ascii=False).encode("utf-8"))
                        if len(selected) >= max_turns or size + cost > max_bytes:
                            break
                        selected.append(item)
                        size += cost
                    return turn["text"], list(reversed(selected))
                item = {"role": turn["role"], "text": turn["text"]}
                if isinstance(turn.get("speaker_id"), str):
                    item["speaker"] = turn["speaker_id"]
                earlier.append(item)
        return None

    def _migrate_legacy_main(self) -> None:
        """Atomically stage legacy `main.json` conversion while preserving the source file."""
        staging = self._main_directory().with_name(".main.migrating")
        if staging.exists():
            if self._stage_is_complete(staging):
                os.replace(staging, self._main_directory())
                return
            shutil.rmtree(staging)
        legacy = self._read_json(self._legacy_main_path())
        if (
            not isinstance(legacy.get("actor_id"), str)
            or legacy.get("conversation_id") != MAIN_CONVERSATION_ID
            or not isinstance(legacy.get("turns"), list)
        ):
            raise ConversationError("legacy conversation is invalid")
        _timestamp(legacy.get("created_at"))
        for turn in legacy["turns"]:
            _validate_turn(turn)
        chunks: list[dict[str, Any]] = []
        for index in range(0, len(legacy["turns"]), _CHUNK_MAX_TURNS):
            name = f"{index // _CHUNK_MAX_TURNS + 1:06d}.json"
            turns = legacy["turns"][index : index + _CHUNK_MAX_TURNS]
            self._write(staging / "chunks" / name, {"turns": turns})
            chunks.append({"name": name, "count": len(turns)})
        for turn in legacy["turns"]:
            self._write_request_entry(
                turn["request_id"],
                turn["role"],
                turn["text"],
                _safe_request_detail(turn.get("request_detail"), turn["request_id"], turn["role"]),
                turn.get("note_result_snapshot"),
                status=turn.get("status"),
                speaker_id=turn.get("speaker_id"),
                feedback_report=turn.get("feedback_report"),
                feedback_report_original=turn.get("feedback_report_original"),
                presentations=turn.get("presentations"),
                addressed_agent=turn.get("addressed_agent"),
                attachments=turn.get("attachments"),
                root=staging,
            )
        self._write(
            staging / "manifest.json",
            {
                "conversation_id": MAIN_CONVERSATION_ID,
                "created_at": legacy["created_at"],
                "updated_at": legacy.get("updated_at", legacy["created_at"]),
                "turn_count": len(legacy["turns"]),
                "chunks": chunks,
            },
        )
        os.replace(staging, self._main_directory())

    def _stage_is_complete(self, staging: Path) -> bool:
        """Determine whether an interrupted migration stage can be published safely."""
        try:
            manifest = self._manifest(root=staging)
            return all(
                self._request_entry(turn["request_id"], turn["role"], root=staging) is not None
                for entry in manifest["chunks"]
                for turn in self._read_chunk(staging / "chunks" / entry["name"], entry["count"])[
                    "turns"
                ]
            )
        except ConversationError:
            return False

    def _manifest(self, *, root: Path | None = None) -> dict[str, Any]:
        root = root or self._main_directory()
        if root.is_symlink() or root.parent.is_symlink() or self._root.is_symlink():
            raise ConversationError("conversation path is unsafe")
        manifest = self._read_json(root / "manifest.json")
        if (
            not isinstance(manifest, dict)
            or set(manifest)
            != {"conversation_id", "created_at", "updated_at", "turn_count", "chunks"}
            or manifest.get("conversation_id") != self._conversation_id
            or not isinstance(manifest.get("turn_count"), int)
            or manifest["turn_count"] < 0
            or not isinstance(manifest.get("chunks"), list)
        ):
            raise ConversationError("conversation manifest is invalid")
        _timestamp(manifest["created_at"])
        _timestamp(manifest["updated_at"])
        total = 0
        for position, entry in enumerate(manifest["chunks"], start=1):
            if (
                not isinstance(entry, dict)
                or set(entry) != {"name", "count"}
                or entry.get("name") != f"{position:06d}.json"
                or not isinstance(entry.get("count"), int)
                or not 1 <= entry["count"] <= _CHUNK_MAX_TURNS
            ):
                raise ConversationError("conversation manifest is invalid")
            total += entry["count"]
        if total != manifest["turn_count"]:
            raise ConversationError("conversation manifest is invalid")
        return manifest

    def _slice(self, manifest: dict[str, Any], start: int, end: int) -> list[dict[str, Any]]:
        """Load only chunks overlapping the requested chronological range."""
        turns: list[dict[str, Any]] = []
        offset = 0
        for entry in manifest["chunks"]:
            next_offset = offset + entry["count"]
            if next_offset > start and offset < end:
                chunk = self._read_chunk(self._chunk_path(entry["name"]), entry["count"])["turns"]
                turns.extend(chunk[max(0, start - offset) : min(entry["count"], end - offset)])
            offset = next_offset
        if len(turns) != end - start:
            raise ConversationError("conversation manifest is invalid")
        return turns

    def _read_chunk(self, path: Path, expected_count: int) -> dict[str, Any]:
        chunk = self._read_json(path)
        if (
            set(chunk) != {"turns"}
            or not isinstance(chunk["turns"], list)
            or len(chunk["turns"]) != expected_count
            or len(chunk["turns"]) > _CHUNK_MAX_TURNS
        ):
            raise ConversationError("conversation chunk is invalid")
        for turn in chunk["turns"]:
            _validate_turn(turn)
        return chunk

    def _read_committed_chunk_for_append(self, path: Path, committed_count: int) -> dict[str, Any]:
        """Trim only turns beyond the manifest commit point after interrupted appends."""
        chunk = self._read_json(path)
        turns = chunk.get("turns")
        if not isinstance(turns, list) or len(turns) < committed_count:
            raise ConversationError("conversation chunk is invalid")
        for turn in turns[:committed_count]:
            _validate_turn(turn)
        if len(turns) > committed_count:
            self._write(path, {"turns": turns[:committed_count]})
        return self._read_chunk(path, committed_count)

    def has_committed_assistant_turn(self, request_id: str) -> bool:
        """Check the durable index before looking for a turn across page boundaries."""
        return self._request_entry(request_id, "assistant") is not None and (
            self._find_committed_turn(request_id, "assistant") is not None
        )

    def _find_committed_turn(self, request_id: str, role: str) -> dict[str, Any] | None:
        """Check whether an idempotency index entry is visible under the manifest."""
        manifest = self._manifest()
        found = None
        for entry in manifest["chunks"]:
            chunk = self._read_chunk(self._chunk_path(entry["name"]), entry["count"])
            for turn in chunk["turns"]:
                if turn["request_id"] == request_id and turn["role"] == role:
                    if found is not None:
                        raise ConversationError("conversation contains duplicate request turns")
                    found = turn
        return found

    def _request_entry(
        self, request_id: str, role: str, *, root: Path | None = None
    ) -> dict[str, Any] | None:
        path = self._request_path(request_id, role, root=root)
        if not path.exists():
            return None
        entry = self._read_json(path)
        if (
            not {"request_id", "role", "text"} <= set(entry)
            or set(entry)
            - {
                "request_id",
                "role",
                "text",
                "request_detail",
                "status",
                "note_result_snapshot",
                "speaker_id",
                "feedback_report",
                "feedback_report_original",
                "presentations",
                "addressed_agent",
                "attachments",
            }
            or entry.get("request_id") != request_id
            or entry.get("role") != role
            or not isinstance(entry.get("text"), str)
        ):
            raise ConversationError("conversation request index is invalid")
        if entry.get("status") is not None and not isinstance(entry["status"], str):
            raise ConversationError("conversation request index is invalid")
        _validate_speaker_id(entry.get("speaker_id"), role)
        feedback_report = entry.get("feedback_report")
        if feedback_report is not None and (
            role != "assistant"
            or not isinstance(feedback_report, str)
            or len(feedback_report.encode("utf-8")) > 8192
        ):
            raise ConversationError("conversation request index is invalid")
        candidate = {
            "request_id": request_id,
            "role": role,
            "text": entry["text"],
            "created_at": "2000-01-01T00:00:00+00:00",
            "status": entry.get("status"),
        }
        for key in (
            "speaker_id",
            "feedback_report",
            "feedback_report_original",
            "presentations",
            "addressed_agent",
            "attachments",
        ):
            if entry.get(key) is not None:
                candidate[key] = entry[key]
        _validate_turn(candidate)
        entry["request_detail"] = _safe_request_detail(
            entry.get("request_detail"), request_id, role
        )
        try:
            validate_note_result_snapshot(entry.get("note_result_snapshot"))
        except NoteResultSnapshotError as error:
            raise ConversationError("conversation request index is invalid") from error
        return entry

    def _write_request_entry(
        self,
        request_id: str,
        role: str,
        text: str,
        detail: dict[str, Any] | None,
        snapshot: dict[str, Any] | None = None,
        *,
        status: str | None = None,
        speaker_id: str | None = None,
        feedback_report: str | None = None,
        feedback_report_original: str | None = None,
        presentations: list[dict[str, Any]] | None = None,
        addressed_agent: str | None = None,
        attachments: list[str] | None = None,
        root: Path | None = None,
    ) -> None:
        self._write(
            self._request_path(request_id, role, root=root),
            {
                "request_id": request_id,
                "role": role,
                "text": text,
                "request_detail": detail,
                "status": status,
                "note_result_snapshot": snapshot,
                **({"speaker_id": speaker_id} if speaker_id is not None else {}),
                **({"feedback_report": feedback_report} if feedback_report is not None else {}),
                **(
                    {"feedback_report_original": feedback_report_original}
                    if feedback_report_original is not None
                    else {}
                ),
                **({"presentations": presentations} if presentations is not None else {}),
                **({"addressed_agent": addressed_agent} if addressed_agent is not None else {}),
                **({"attachments": list(attachments)} if attachments is not None else {}),
            },
        )

    def _encode_cursor(self, offset: int) -> str:
        raw = str(offset).encode("ascii")
        signature = hmac.digest(self._cursor_key, raw, "sha256")[:16]
        return base64.urlsafe_b64encode(raw + signature).decode("ascii").rstrip("=")

    def _decode_cursor(self, value: str, total: int) -> int:
        if not isinstance(value, str) or len(value) > 128:
            raise ConversationError("conversation cursor is invalid")
        try:
            decoded = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
            raw, signature = decoded[:-16], decoded[-16:]
            offset = int(raw.decode("ascii"))
        except (UnicodeDecodeError, ValueError) as error:
            raise ConversationError("conversation cursor is invalid") from error
        if (
            not hmac.compare_digest(signature, hmac.digest(self._cursor_key, raw, "sha256")[:16])
            or not 0 <= offset <= total
        ):
            raise ConversationError("conversation cursor is invalid")
        return offset

    def _main_directory(self) -> Path:
        if self._conversation_id == MAIN_CONVERSATION_ID:
            return self._root / MAIN_CONVERSATION_ID
        digest = hashlib.sha256(self._conversation_id.encode("utf-8")).hexdigest()
        return self._root / "threads" / digest

    def _legacy_main_path(self) -> Path:
        return self._root / "main.json"

    def _chunk_path(self, name: str) -> Path:
        if re.fullmatch(r"[0-9]{6}\.json", name) is None:
            raise ConversationError("conversation manifest is invalid")
        return self._main_directory() / "chunks" / name

    def _request_path(self, request_id: str, role: str, *, root: Path | None = None) -> Path:
        digest = hashlib.sha256(f"{request_id}:{role}".encode()).hexdigest()
        return (root or self._main_directory()) / "requests" / f"{digest}.json"

    @staticmethod
    def _read_json(path: Path) -> dict[str, Any]:
        if path.is_symlink():
            raise ConversationError("conversation path is unsafe")
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ConversationError("conversation is unavailable") from error
        if not isinstance(value, dict):
            raise ConversationError("conversation is unavailable")
        return value

    @staticmethod
    def _write(path: Path, record: dict[str, Any]) -> None:
        encoded = json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
        if len(encoded) > _MAX_RECORD_BYTES:
            raise ConversationError("conversation record is too large")
        if (
            path.parent.is_symlink()
            or path.parent.resolve() != path.parent.absolute()
            or path.is_symlink()
        ):
            raise ConversationError("conversation path is unsafe")
        path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            directory = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)


def _offers_next_step(turn: Mapping[str, Any] | None) -> bool:
    """A last answer that offers the person a next step they have not taken yet.

    Structural only: a guide answer carrying a ``forge_proposal`` (continue with Hefesto).
    """
    presentations = turn.get("presentations") if isinstance(turn, Mapping) else None
    return isinstance(presentations, list) and any(
        isinstance(item, Mapping) and isinstance(item.get("forge_proposal"), Mapping)
        for item in presentations
    )
