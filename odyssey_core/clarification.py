"""Bounded choice interpretation for an already grounded clarification decision."""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import tempfile
import urllib.error
import urllib.request
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

_SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,127}\Z")
_CLASSIFIER_DECISIONS = frozenset({"CANCEL", "NEW_REQUEST", "UNRESOLVED"})


@dataclass(frozen=True, slots=True)
class ClarificationOption:
    """Carry one Core-supplied opaque identity and its user-safe displayed label."""

    id: str
    label: str
    note_type: str = ""
    evidence: str = ""


@dataclass(frozen=True, slots=True)
class PendingClarification:
    """Hold one actor/conversation-scoped decision without becoming knowledge authority."""

    original_request: str
    original_request_id: str
    pending_record_id: str
    options: tuple[ClarificationOption, ...]
    evidence_guards: tuple[str, ...]
    source_evidence_guard: str | None = None
    requested_reference: str | None = None
    target_unit_index: int | None = None
    resume_plan: dict[str, object] | None = None


@dataclass(frozen=True, slots=True)
class ClarificationChoice:
    """Bind a user's selected stable identity to its canonical revision guard."""

    stable_id: str
    evidence_guard: str
    source_evidence_guard: str | None = None
    unit_index: int | None = None


class ClarificationClassifier(Protocol):
    """Classify only among the bounded options and three control outcomes."""

    def classify(
        self, reply: str, original_request: str, options: tuple[ClarificationOption, ...]
    ) -> str:
        """Return one supplied option ID, CANCEL, NEW_REQUEST, or UNRESOLVED."""


class OpenAILunaClarificationClassifier:
    """Classify a reply without giving the model identity or mutation authority."""

    model = "gpt-5.6-luna"
    reasoning_effort = "low"

    def __init__(self) -> None:
        """Keep only bounded telemetry from the most recent classification call."""
        self.last_called = False
        self.last_usage: dict[str, int] | None = None
        self.last_error_category: str | None = None
        self.last_response_id: str | None = None

    def classify(
        self, reply: str, original_request: str, options: tuple[ClarificationOption, ...]
    ) -> str:
        """Return only an allowlisted decision from one strict, non-retried Luna call."""
        self.last_called = False
        self.last_usage = None
        self.last_error_category = None
        self.last_response_id = None
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            self.last_error_category = "MissingCredentials"
            return "UNRESOLVED"
        allowed = [item.id for item in options] + ["CANCEL", "NEW_REQUEST", "UNRESOLVED"]
        payload = {
            "model": self.model,
            "store": False,
            "reasoning": {"effort": self.reasoning_effort},
            "max_output_tokens": 128,
            "input": [
                {
                    "role": "system",
                    "content": (
                        "Interpret the next message only as a reply to the pending choice. "
                        "Select a supplied option ID only when uniquely intended; CANCEL for an "
                        "explicit cancellation; NEW_REQUEST for a clearly unrelated new request; "
                        "otherwise UNRESOLVED. Never invent an option, identity, or fact."
                    ),
                },
                {
                    "role": "user",
                    "content": json.dumps(
                        {
                            "original_request": original_request,
                            "reply": reply,
                            "options": [{"id": item.id, "label": item.label} for item in options],
                        },
                        ensure_ascii=False,
                    ),
                },
            ],
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "odyssey_clarification_decision",
                    "strict": True,
                    "schema": {
                        "type": "object",
                        "properties": {"decision": {"type": "string", "enum": allowed}},
                        "required": ["decision"],
                        "additionalProperties": False,
                    },
                }
            },
        }
        request = urllib.request.Request(
            "https://api.openai.com/v1/responses",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            self.last_called = True
            with urllib.request.urlopen(request, timeout=30) as response:
                body = json.loads(response.read().decode("utf-8"))
            from .observability import normalize_provider_usage

            self.last_usage = normalize_provider_usage(body)
            response_id = body.get("id")
            if isinstance(response_id, str) and len(response_id) <= 128:
                self.last_response_id = response_id
            content = next(
                part["text"]
                for item in body["output"]
                if item.get("type") == "message"
                for part in item["content"]
                if part.get("type") == "output_text"
            )
            parsed = json.loads(content)
            if (
                not isinstance(parsed, dict)
                or set(parsed) != {"decision"}
                or parsed["decision"] not in allowed
            ):
                self.last_error_category = "InvalidResponse"
                return "UNRESOLVED"
            return parsed["decision"]
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            ValueError,
            TypeError,
            KeyError,
            StopIteration,
        ) as error:
            self.last_error_category = type(error).__name__
            return "UNRESOLVED"


class LocalClarificationStore:
    """Persist at most one active clarification beneath one isolated conversation root."""

    def __init__(self, root: Path, conversation_id: str) -> None:
        """Bind the store to a trusted actor root and bounded conversation identity."""
        if not isinstance(root, Path) or _SAFE_ID.fullmatch(conversation_id) is None:
            raise ValueError("clarification scope is invalid")
        self._path = root / "clarifications" / f"{conversation_id}.json"

    @contextmanager
    def locked(self) -> Iterator[None]:
        """Serialize read/consume/execute across runtime processes for this conversation."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        lock_path = self._path.with_suffix(".lock")
        if lock_path.is_symlink():
            raise ValueError("clarification lock is invalid")
        descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def read(self) -> PendingClarification | None:
        """Load a validated active decision or return None when no decision is pending."""
        if not self._path.exists():
            return None
        if self._path.is_symlink() or self._path.stat().st_size > 32_768:
            raise ValueError("clarification record is invalid")
        try:
            payload = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError("clarification record is unreadable") from error
        version_one = {
            "version",
            "original_request",
            "original_request_id",
            "pending_record_id",
            "options",
            "evidence_guards",
        }
        version_two = {*version_one, "source_evidence_guard"}
        version_three = {*version_two, "requested_reference"}
        version_three_legacy = {*version_three, "explanation"}
        version_four = {*version_three, "target_unit_index"}
        version_four_shapes = {
            frozenset({*version_one, "target_unit_index", "requested_reference"}),
            frozenset({*version_one, "target_unit_index", "requested_reference", "source_evidence_guard"}),
            frozenset({*version_one, "target_unit_index", "source_evidence_guard"}),
        }
        version_five = {*version_four, "resume_plan"}
        if (
            not isinstance(payload, dict)
            or frozenset(payload)
            not in {
                frozenset(version_one),
                frozenset(version_two),
                frozenset(version_three),
                frozenset(version_three_legacy),
                frozenset(version_four),
                frozenset(version_five),
            } | version_four_shapes
            or payload["version"] not in {1, 2, 3, 4, 5}
            or (payload["version"] == 1) != (set(payload) == version_one)
            or (payload["version"] == 2) != (set(payload) == version_two)
            or (
                payload["version"] == 3
                and frozenset(payload) not in {
                    frozenset(version_three),
                    frozenset(version_three_legacy),
                }
            )
            or (payload["version"] == 4 and frozenset(payload) not in version_four_shapes)
            or (payload["version"] == 5 and frozenset(payload) != frozenset(version_five))
        ):
            raise ValueError("clarification record is invalid")
        if (
            not isinstance(payload["original_request"], str)
            or not payload["original_request"].strip()
            or len(payload["original_request"].encode("utf-8")) > 16_384
            or any(
                not isinstance(payload[key], str) or _SAFE_ID.fullmatch(payload[key]) is None
                for key in ("original_request_id", "pending_record_id")
            )
            or not isinstance(payload["options"], list)
            or not isinstance(payload["evidence_guards"], list)
        ):
            raise ValueError("clarification record is invalid")
        try:
            options = tuple(ClarificationOption(**item) for item in payload["options"])
        except (TypeError, ValueError) as error:
            raise ValueError("clarification options are invalid") from error
        _validate_clarification_options(options)
        guards = tuple(payload["evidence_guards"])
        if len(guards) != len(options) or any(
            not isinstance(guard, str) or re.fullmatch(r"[0-9a-f]{64}", guard) is None
            for guard in guards
        ):
            raise ValueError("clarification evidence guards are invalid")
        source_guard = payload.get("source_evidence_guard")
        if source_guard is not None and (
            not isinstance(source_guard, str) or re.fullmatch(r"[0-9a-f]{64}", source_guard) is None
        ):
            raise ValueError("clarification source evidence guard is invalid")
        requested_reference = payload.get("requested_reference")
        if payload["version"] == 3 and (
            not isinstance(requested_reference, str)
            or not requested_reference.strip()
            or len(requested_reference) > 240
            or any(
                not option.note_type.strip() or not option.evidence.strip() for option in options
            )
        ):
            raise ValueError("clarification presentation is invalid")
        if payload["version"] == 4 and requested_reference is not None and (
            not isinstance(requested_reference, str)
            or not requested_reference.strip()
            or len(requested_reference) > 240
            or any(not option.note_type.strip() or not option.evidence.strip() for option in options)
        ):
            raise ValueError("clarification presentation is invalid")
        target_unit_index = payload.get("target_unit_index")
        if payload["version"] == 4 and (
            not isinstance(target_unit_index, int)
            or isinstance(target_unit_index, bool)
            or not 0 <= target_unit_index < 32
        ):
            raise ValueError("clarification target unit is invalid")
        if payload["version"] == 5 and target_unit_index is not None and (
            not isinstance(target_unit_index, int)
            or isinstance(target_unit_index, bool)
            or not 0 <= target_unit_index < 32
        ):
            raise ValueError("clarification target unit is invalid")
        resume_plan = payload.get("resume_plan")
        if payload["version"] == 5 and not isinstance(resume_plan, dict):
            raise ValueError("clarification resume plan is invalid")
        return PendingClarification(
            payload["original_request"],
            payload["original_request_id"],
            payload["pending_record_id"],
            options,
            guards,
            source_guard,
            requested_reference,
            target_unit_index,
            resume_plan,
        )

    def replace(self, pending: PendingClarification) -> None:
        """Atomically replace the sole pending decision after validating its bounded shape."""
        rich = _validate_pending_record(pending)
        payload = _pending_payload(pending, rich)
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) > 32_768:
            raise ValueError("clarification record is too large")
        self._path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".pending-", dir=self._path.parent)
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(encoded)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, self._path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        self.read()

    def clear(self) -> None:
        """Forget the active decision without touching the immutable pending-work evidence."""
        self._path.unlink(missing_ok=True)


def _validate_pending_record(pending: PendingClarification) -> bool:
    """Validate durable clarification state and report whether it carries rich presentation."""
    if not isinstance(pending, PendingClarification):
        raise ValueError("clarification record is invalid")
    _validate_clarification_options(pending.options)
    _validate_pending_identity_fields(pending)
    _validate_source_guard(pending.source_evidence_guard)
    rich = pending.requested_reference is not None
    if rich:
        _validate_rich_pending(pending)
    if pending.target_unit_index is not None and (
        not isinstance(pending.target_unit_index, int)
        or isinstance(pending.target_unit_index, bool)
        or not 0 <= pending.target_unit_index < 32
    ):
        raise ValueError("clarification target unit is invalid")
    if pending.resume_plan is not None and not isinstance(pending.resume_plan, dict):
        raise ValueError("clarification resume plan is invalid")
    return rich


def _validate_pending_identity_fields(pending: PendingClarification) -> None:
    if (
        not pending.original_request.strip()
        or len(pending.original_request.encode("utf-8")) > 16_384
        or any(
            _SAFE_ID.fullmatch(value) is None
            for value in (pending.original_request_id, pending.pending_record_id)
        )
        or len(pending.evidence_guards) != len(pending.options)
        or any(re.fullmatch(r"[0-9a-f]{64}", guard) is None for guard in pending.evidence_guards)
    ):
        raise ValueError("clarification record is invalid")


def _validate_source_guard(source_guard: str | None) -> None:
    if source_guard is not None and re.fullmatch(r"[0-9a-f]{64}", source_guard) is None:
        raise ValueError("clarification source evidence guard is invalid")


def _validate_rich_pending(pending: PendingClarification) -> None:
    if (
        not isinstance(pending.requested_reference, str)
        or not pending.requested_reference.strip()
        or len(pending.requested_reference) > 240
        or any(not option.note_type or not option.evidence for option in pending.options)
    ):
        raise ValueError("clarification presentation is invalid")


def _pending_payload(pending: PendingClarification, rich: bool) -> dict[str, object]:
    """Build the versioned durable payload without nested version-selection expressions."""
    if pending.resume_plan is not None:
        version = 5
    elif pending.target_unit_index is not None:
        version = 4
    elif rich:
        version = 3
    elif pending.source_evidence_guard is not None:
        version = 2
    else:
        version = 1
    options = [
        {
            "id": item.id,
            "label": item.label,
            **({"note_type": item.note_type, "evidence": item.evidence} if rich else {}),
        }
        for item in pending.options
    ]
    payload: dict[str, object] = {
        "version": version,
        "original_request": pending.original_request,
        "original_request_id": pending.original_request_id,
        "pending_record_id": pending.pending_record_id,
        "options": options,
        "evidence_guards": list(pending.evidence_guards),
    }
    if pending.source_evidence_guard is not None or rich:
        payload["source_evidence_guard"] = pending.source_evidence_guard
    if rich:
        payload["requested_reference"] = pending.requested_reference
    if version == 4:
        payload["requested_reference"] = pending.requested_reference
        payload["target_unit_index"] = pending.target_unit_index
    if version == 5:
        payload["requested_reference"] = pending.requested_reference
        payload["target_unit_index"] = pending.target_unit_index
        payload["resume_plan"] = pending.resume_plan
    return payload


def resolve_clarification_reply(
    reply: str,
    options: tuple[ClarificationOption, ...],
    classifier: ClarificationClassifier | None = None,
    original_request: str = "",
) -> str:
    """Interpret the pending reply once against its bounded options and control outcomes."""
    _validate_clarification_options(options)
    if not isinstance(reply, str) or classifier is None:
        return "UNRESOLVED"
    try:
        candidate = classifier.classify(reply, original_request, options)
    except Exception:
        return "UNRESOLVED"
    return (
        candidate
        if candidate in ({option.id for option in options} | _CLASSIFIER_DECISIONS)
        else "UNRESOLVED"
    )


def evidence_digest(markdown: str) -> str:
    """Bind a supplied choice to current canonical Markdown without persisting its content."""
    return hashlib.sha256(markdown.encode("utf-8")).hexdigest()


def _validate_clarification_options(options: tuple[ClarificationOption, ...]) -> None:
    """Validate every grounded canonical option without interpreting user wording."""
    if not isinstance(options, tuple) or len(options) < 2:
        raise ValueError("Clarification option set is invalid")
    if any(
        not isinstance(option, ClarificationOption)
        or not isinstance(option.id, str)
        or not option.id
        or not isinstance(option.label, str)
        or not option.label.strip()
        or len(option.label) > 160
        or not isinstance(option.note_type, str)
        or len(option.note_type) > 80
        or not isinstance(option.evidence, str)
        or len(option.evidence) > 320
        for option in options
    ) or len({option.id for option in options}) != len(options):
        raise ValueError("Clarification options are invalid")


def validate_bounded_classifier_choice(
    proposed_id: str | None, options: tuple[ClarificationOption, ...]
) -> str | None:
    """Constrain any optional language-model classifier to one supplied option or unresolved."""
    if proposed_id is None:
        return None
    return proposed_id if proposed_id in {option.id for option in options} else None
