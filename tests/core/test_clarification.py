"""No-provider tests for bounded clarification choices."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from odyssey_core.clarification import (
    ClarificationOption,
    LocalClarificationStore,
    PendingClarification,
    resolve_clarification_reply,
    validate_bounded_classifier_choice,
)

OPTIONS = (
    ClarificationOption("note-a", "Marta in Lyon"),
    ClarificationOption("note-b", "Marta in Madrid"),
)


def test_optional_classifier_cannot_invent_an_identity() -> None:
    """An optional language-model classification has no canonical authority."""
    assert validate_bounded_classifier_choice("note-b", OPTIONS) == "note-b"
    assert validate_bounded_classifier_choice("fabricated", OPTIONS) is None
    assert validate_bounded_classifier_choice(None, OPTIONS) is None


class _Classifier:
    """Supply one deterministic candidate without contacting a provider."""

    def __init__(self, decision: str) -> None:
        self.decision = decision
        self.calls = 0

    def classify(
        self, reply: str, original_request: str, options: tuple[ClarificationOption, ...]
    ) -> str:
        """Record classifier invocation for precedence assertions."""
        assert original_request == "original request"
        assert options == OPTIONS
        self.calls += 1
        return self.decision


def test_pending_reply_is_interpreted_only_by_the_bounded_classifier() -> None:
    """Choice and control meanings come from the bounded classifier result."""
    classifier = _Classifier("NEW_REQUEST")
    assert (
        resolve_clarification_reply("a reply", OPTIONS, classifier, "original request")
        == "NEW_REQUEST"
    )
    assert classifier.calls == 1
    classifier.decision = "CANCEL"
    assert (
        resolve_clarification_reply("another reply", OPTIONS, classifier, "original request")
        == "CANCEL"
    )
    assert classifier.calls == 2
    classifier.decision = "fabricated-note"
    assert (
        resolve_clarification_reply("one more reply", OPTIONS, classifier, "original request")
        == "UNRESOLVED"
    )
    assert classifier.calls == 3


def test_one_durable_pending_decision_per_conversation_without_ttl(tmp_path: Path) -> None:
    """State survives a new store instance and is isolated by conversation identity."""
    first = LocalClarificationStore(tmp_path, "main")
    pending = PendingClarification(
        "original request", "request-1", "pending-1", OPTIONS, ("a" * 64, "b" * 64)
    )
    with first.locked():
        first.replace(pending)
    assert LocalClarificationStore(tmp_path, "main").read() == pending
    assert LocalClarificationStore(tmp_path, "new-conversation").read() is None
    first.clear()
    assert first.read() is None


def test_invalid_pending_guard_is_not_persisted(tmp_path: Path) -> None:
    """Malformed revision guards cannot create durable clarification authority."""
    store = LocalClarificationStore(tmp_path, "main")
    with pytest.raises(ValueError):
        store.replace(
            PendingClarification(
                "original request", "request-1", "pending-1", OPTIONS, ("not-a-digest",)
            )
        )
    assert store.read() is None


def test_rich_pending_version_round_trips_while_legacy_version_remains_readable(
    tmp_path: Path,
) -> None:
    """Persist presentation in v3 without changing the v1/v2 reader contract."""
    rich_options = (
        ClarificationOption("note-a", "Marta", "person", "Marta vive en Lyon."),
        ClarificationOption("note-b", "Marta", "person", "Marta vive en Madrid."),
    )
    pending = PendingClarification(
        "original request",
        "request-1",
        "pending-1",
        rich_options,
        ("a" * 64, "b" * 64),
        requested_reference="Marta",
    )
    store = LocalClarificationStore(tmp_path, "main")
    store.replace(pending)

    assert store.read() == pending
    payload = json.loads((tmp_path / "clarifications" / "main.json").read_text())
    assert payload["version"] == 3
    assert "explanation" not in payload


def test_lowerer_resume_plan_uses_existing_clarification_store_version_five(tmp_path: Path) -> None:
    """Keep the no-write clarification plan and grounded options in the existing store."""
    pending = PendingClarification(
        "Remember that Marta visited Lyon.",
        "request-1",
        "request-1",
        (
            ClarificationOption("note-a", "Marta in Lyon", "person", "Lives in Lyon."),
            ClarificationOption("note-b", "Marta in Madrid", "person", "Lives in Madrid."),
        ),
        ("a" * 64, "b" * 64),
        requested_reference="Marta",
        resume_plan={"actions": [], "limitations": []},
    )
    store = LocalClarificationStore(tmp_path, "main")
    store.replace(pending)

    assert store.read() == pending
    payload = json.loads((tmp_path / "clarifications" / "main.json").read_text())
    assert payload["version"] == 5
    assert payload["resume_plan"] == {"actions": [], "limitations": []}


def test_relational_source_guard_must_be_a_sha256_digest(tmp_path: Path) -> None:
    """Reject malformed source guards before they can authorize a relational continuation."""
    store = LocalClarificationStore(tmp_path, "main")
    with pytest.raises(ValueError, match="source evidence guard"):
        store.replace(
            PendingClarification(
                "original request",
                "request-1",
                "pending-1",
                OPTIONS,
                ("a" * 64, "b" * 64),
                source_evidence_guard="not-a-digest",
            )
        )
    assert store.read() is None


def test_malformed_persisted_relational_source_guard_fails_closed(tmp_path: Path) -> None:
    """Treat a corrupted version-two source guard as invalid pending state on reload."""
    record = tmp_path / "clarifications" / "main.json"
    record.parent.mkdir()
    record.write_text(
        json.dumps(
            {
                "version": 2,
                "original_request": "original request",
                "original_request_id": "request-1",
                "pending_record_id": "pending-1",
                "options": [{"id": item.id, "label": item.label} for item in OPTIONS],
                "evidence_guards": ["a" * 64, "b" * 64],
                "source_evidence_guard": "not-a-digest",
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="source evidence guard"):
        LocalClarificationStore(tmp_path, "main").read()
