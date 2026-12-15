"""Deterministic coverage for root-bound segmented UI-0 transcript state."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from odyssey_core.conversations import ConversationError
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore

NOW = "2026-09-16T10:00:00+00:00"


def _store(tmp_path: Path, actor: str = "actor-a") -> LocalConversationStore:
    resolver = ConversationRootResolver(tmp_path / "state")
    return LocalConversationStore(resolver.resolve(actor))


def _append(store: LocalConversationStore, index: int, *, detail: dict | None = None) -> None:
    store.append_turn(
        request_id=f"req-{index}",
        role="assistant" if index % 2 else "user",
        text=f"turn {index}",
        created_at=NOW,
        status="completed",
        request_detail=detail,
    )


def test_root_resolver_isolates_actors_while_store_has_no_actor_layout(tmp_path: Path) -> None:
    """The hosted resolver owns actor isolation and new store files contain no actor identity."""
    resolver = ConversationRootResolver(tmp_path / "state")
    first = LocalConversationStore(resolver.resolve("actor-a"))
    second = LocalConversationStore(resolver.resolve("actor-b"))
    assert resolver.resolve("actor-a") != resolver.resolve("actor-b")

    first.load_or_create_main(now=NOW)
    _append(first, 1)
    assert second.load_or_create_main(now=NOW)["turns"] == []

    stored = "\n".join(
        path.read_text(encoding="utf-8") for path in resolver.resolve("actor-a").rglob("*.json")
    )
    assert "actor-a" not in stored
    assert "actor_id" not in stored


def test_archiving_hides_thread_from_feed_and_keeps_transcript_across_reload(
    tmp_path: Path,
) -> None:
    resolver = ConversationRootResolver(tmp_path / "state")
    root = resolver.resolve("actor-a")
    LocalConversationStore.create_conversation(root, now=NOW, conversation_id="thread-keep")
    store = LocalConversationStore(root, "thread-keep")
    store.append_turn(request_id="req-user", role="user", text="Keep this history", created_at=NOW)
    store.append_turn(
        request_id="req-user", role="assistant", text="Recorded answer", created_at=NOW
    )
    before_manifest = (store._main_directory() / "manifest.json").read_bytes()
    before_chunk = store._chunk_path("000001.json").read_bytes()

    assert LocalConversationStore.archive_conversation(root, "thread-keep", now=NOW) == {
        "conversation_id": "thread-keep",
        "archived": True,
    }
    assert LocalConversationStore.archive_conversation(root, "thread-keep", now=NOW)["archived"]
    assert "thread-keep" not in {
        item["conversation_id"] for item in LocalConversationStore.list_conversations(root)
    }
    assert "thread-keep" in {
        item["conversation_id"]
        for item in LocalConversationStore.list_conversations(root, workspace="another-workspace")
    }

    reloaded = LocalConversationStore(root, "thread-keep")
    assert [turn["text"] for turn in reloaded.load_main_page()["turns"]] == [
        "Keep this history",
        "Recorded answer",
    ]
    assert (store._main_directory() / "manifest.json").read_bytes() == before_manifest
    assert store._chunk_path("000001.json").read_bytes() == before_chunk
    other_root = resolver.resolve("actor-b")
    LocalConversationStore.create_conversation(other_root, now=NOW, conversation_id="thread-keep")
    assert "thread-keep" in {
        item["conversation_id"] for item in LocalConversationStore.list_conversations(other_root)
    }


def test_archived_listing_and_restore_preserve_history_and_are_actor_scoped(tmp_path: Path) -> None:
    resolver = ConversationRootResolver(tmp_path / "state")
    root = resolver.resolve("actor-a")
    LocalConversationStore.create_conversation(root, now=NOW, conversation_id="thread-restore")
    store = LocalConversationStore(root, "thread-restore")
    store.append_turn(request_id="req", role="assistant", text="Keep this", created_at=NOW)
    transcript = (store._main_directory() / "manifest.json").read_bytes()
    LocalConversationStore.archive_conversation(root, "thread-restore", now=NOW)

    archived = LocalConversationStore.list_conversations(root, include_archived=True)
    row = next(item for item in archived if item["conversation_id"] == "thread-restore")
    assert row["archived"] is True
    assert "thread-restore" not in {
        item["conversation_id"] for item in LocalConversationStore.list_conversations(root)
    }
    assert LocalConversationStore.restore_conversation(root, "thread-restore") == {
        "conversation_id": "thread-restore",
        "archived": False,
    }
    assert (store._main_directory() / "manifest.json").read_bytes() == transcript
    assert not LocalConversationStore._is_archived(root, "thread-restore", "default")
    with pytest.raises(ConversationError):
        LocalConversationStore.restore_conversation(resolver.resolve("actor-b"), "thread-restore")


def test_interface_language_persists_without_identity_or_note_changes(tmp_path: Path) -> None:
    root = _store(tmp_path)._root
    LocalConversationStore.save_interface_language(root, "fr")
    assert LocalConversationStore.load_interface_language(root) == "fr"
    persisted = (root / "preferences.json").read_text(encoding="utf-8")
    assert "actor-a" not in persisted and "stable_user_id" not in persisted
    with pytest.raises(ConversationError):
        LocalConversationStore.save_interface_language(root, "de")


def test_recent_context_is_empty_when_actor_has_no_transcript(tmp_path: Path) -> None:
    """A newly authenticated actor can plan without a preexisting UI transcript."""
    store = _store(tmp_path)

    assert store.recent_context() == []


def test_feedback_edits_persist_in_the_same_assistant_turn_and_keep_original(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    store.append_turn(
        request_id="feedback-request", role="user", text="A fictional report", created_at=NOW
    )
    store.append_turn(
        request_id="feedback-request",
        role="assistant",
        text="Draft prepared",
        created_at=NOW,
        feedback_report="Original synthetic draft",
    )

    edited = store.update_feedback_report(
        "feedback-request", "Edited synthetic draft", updated_at="2026-09-16T10:01:00+00:00"
    )
    reloaded = _store(tmp_path).load_main_page()

    assistant_turns = [turn for turn in reloaded["turns"] if turn["role"] == "assistant"]
    assert len(assistant_turns) == 1
    assert assistant_turns[0]["feedback_report"] == "Edited synthetic draft"
    assert assistant_turns[0]["feedback_report_original"] == "Original synthetic draft"
    assert edited["turns"] == reloaded["turns"]
    assert (
        _store(tmp_path).append_turn(
            request_id="feedback-request",
            role="assistant",
            text="Draft prepared",
            created_at=NOW,
            feedback_report="Original synthetic draft",
        )["turns"]
        == reloaded["turns"]
    )


def test_presentations_keep_order_and_authorship_without_adding_turns(tmp_path: Path) -> None:
    store = _store(tmp_path)
    presentations = [
        {"unit_id": "unit-read", "text": "Synthetic READ", "speaker_id": "atlas"},
        {
            "unit_id": "unit-support",
            "text": "Synthetic SUPPORT",
            "speaker_id": "athena_guide",
            "feedback_report": "Original draft",
            "feedback_report_original": "Original draft",
        },
        {
            "unit_id": "unit-guide",
            "text": "Second synthetic SUPPORT",
            "speaker_id": "apolo",
            "feedback_report": "Second draft",
            "feedback_report_original": "Second draft",
        },
    ]
    store.append_turn(
        request_id="mixed-request",
        role="assistant",
        text="Synthetic READ\n\nSynthetic SUPPORT",
        created_at=NOW,
        presentations=presentations,
    )
    edited = store.update_feedback_report(
        "mixed-request",
        "Edited draft",
        unit_id="unit-support",
        updated_at="2026-09-16T10:01:00+00:00",
    )
    loaded = _store(tmp_path).load_main_page()

    assistant_turns = [turn for turn in loaded["turns"] if turn["role"] == "assistant"]
    assert len(assistant_turns) == 1
    assert assistant_turns[0]["presentations"][0] == presentations[0]
    assert assistant_turns[0]["presentations"][1]["feedback_report"] == "Edited draft"
    assert assistant_turns[0]["presentations"][1]["feedback_report_original"] == "Original draft"
    assert assistant_turns[0]["presentations"][2] == presentations[2]
    assert "feedback_report" not in assistant_turns[0]
    assert (
        store._request_entry("mixed-request", "assistant")["presentations"]
        == assistant_turns[0]["presentations"]
    )
    assert edited["turns"] == loaded["turns"]


def test_edited_presentation_replay_compares_immutable_original_identity(tmp_path: Path) -> None:
    store = _store(tmp_path)
    original = [
        {"unit_id": "write", "text": "Core confirms the saved fact."},
        {
            "unit_id": "support",
            "text": "Guide answer",
            "speaker_id": "athena_guide",
            "feedback_report": "Original draft",
            "feedback_report_original": "Original draft",
            "forge_proposal": {"scope": {"kind": "create_property", "type_id": "person"}},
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
        },
    ]
    kwargs = dict(
        request_id="mixed-replay",
        role="assistant",
        text="Combined response",
        created_at=NOW,
        presentations=original,
    )
    store.append_turn(**kwargs)
    store.update_feedback_report("mixed-replay", "Edited draft", unit_id="support", updated_at=NOW)

    replay = _store(tmp_path).append_turn(**kwargs)
    saved = next(turn for turn in replay["turns"] if turn["role"] == "assistant")
    assert saved["presentations"][0] == original[0]
    assert saved["presentations"][1]["text"] == original[1]["text"]
    assert saved["presentations"][1]["speaker_id"] == "athena_guide"
    assert saved["presentations"][1]["forge_proposal"] == original[1]["forge_proposal"]
    assert saved["presentations"][1]["visualization_demos"] == original[1]["visualization_demos"]
    assert saved["presentations"][1]["feedback_report"] == "Edited draft"
    assert saved["presentations"][1]["feedback_report_original"] == "Original draft"

    for changed in (
        [{**original[0], "text": "Changed confirmation"}, original[1]],
        [original[0], {**original[1], "speaker_id": "apolo"}],
        [original[1], original[0]],
        [original[0], {**original[1], "unit_id": "other-unit"}],
    ):
        with pytest.raises(ConversationError, match="already bound"):
            _store(tmp_path).append_turn(**{**kwargs, "presentations": changed})


def test_feedback_edit_for_missing_thread_does_not_create_storage(tmp_path: Path) -> None:
    store = _store(tmp_path)
    with pytest.raises(ConversationError, match="unavailable"):
        store.update_feedback_report("missing-request", "Edited", updated_at=NOW)
    assert not store._root.exists()
    assert not store._main_directory().exists()


def test_only_cancelled_request_turns_are_not_reused_as_planner_context(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    for request_id, status, text in (
        ("cancelled-request", "cancelled", "cancelled source text"),
        ("partial-request", "partial", "partial source text"),
        ("complete-request", "completed", "completed answer"),
    ):
        store.append_turn(
            request_id=request_id, role="user", text=f"request {request_id}", created_at=NOW
        )
        store.append_turn(
            request_id=request_id, role="assistant", text=text, created_at=NOW, status=status
        )

    assert store.recent_context() == [
        {"role": "user", "text": "request partial-request"},
        {"role": "assistant", "text": "partial source text"},
        {"role": "user", "text": "request complete-request"},
        {"role": "assistant", "text": "completed answer"},
    ]


def test_pages_context_and_append_read_only_required_chunks(tmp_path: Path, monkeypatch) -> None:
    """A 1,001-turn transcript remains complete without lifetime chunk deserialization."""
    store = _store(tmp_path)
    for index in range(1001):
        _append(store, index)

    reads: list[str] = []
    original = store._read_chunk

    def counted(path: Path, expected_count: int):
        reads.append(path.name)
        return original(path, expected_count)

    monkeypatch.setattr(store, "_read_chunk", counted)
    newest = store.load_main_page()
    assert [turn["text"] for turn in newest["turns"]] == [
        f"turn {index}" for index in range(961, 1001)
    ]
    assert newest["has_older"] is True
    assert len(set(reads)) == 2

    reads.clear()
    older = store.load_main_page(before=newest["before"])
    assert [turn["text"] for turn in older["turns"]] == [
        f"turn {index}" for index in range(921, 961)
    ]
    assert len(set(reads)) == 2

    reads.clear()
    context = store.recent_context()
    assert context == [
        {"role": "assistant" if index % 2 else "user", "text": f"turn {index}"}
        for index in range(985, 1001)
    ]
    assert len(set(reads)) == 2
    assert store.load_main_page(limit=50)["turns"][-1]["text"] == "turn 1000"


def test_page_contract_rejects_cross_root_or_malformed_cursor(tmp_path: Path) -> None:
    """Cursors are opaque, root-bound, and never expose filesystem names."""
    first = _store(tmp_path, "actor-a")
    second = _store(tmp_path, "actor-b")
    for index in range(41):
        _append(first, index)
    cursor = first.load_main_page()["before"]
    assert isinstance(cursor, str)
    assert "json" not in cursor and "/" not in cursor
    with pytest.raises(ConversationError, match="cursor"):
        second.load_or_create_main(now=NOW)
        second.load_main_page(before=cursor)
    with pytest.raises(ConversationError, match="cursor"):
        first.load_main_page(before="not-a-cursor")
    with pytest.raises(ConversationError, match="page limit"):
        first.load_main_page(limit=51)


def test_append_idempotency_and_context_bounds_fail_closed(tmp_path: Path) -> None:
    """The operational request index avoids rescans and invalid planner bounds cannot widen reads."""
    store = _store(tmp_path)
    _append(store, 1)
    _append(store, 1)
    assert len(store.load_main_page()["turns"]) == 1
    with pytest.raises(ConversationError, match="already bound"):
        store.append_turn(
            request_id="req-1",
            role="assistant",
            text="different",
            created_at=NOW,
        )
    with pytest.raises(ConversationError, match="bounds"):
        store.recent_context(max_turns=0)
    with pytest.raises(ConversationError, match="bounds"):
        store.recent_context(max_bytes=0)


@pytest.mark.parametrize("interruption", ["after_chunk", "after_request_index", "after_manifest"])
def test_append_retry_recovers_each_atomic_publication_boundary(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, interruption: str
) -> None:
    """Retries after interruption expose one durable turn exactly once."""
    store = _store(tmp_path)
    original_write = store._write
    original_index = store._write_request_entry
    failed = False

    if interruption == "after_chunk":

        def fail_before_index(*args, **kwargs):
            raise OSError("simulated stop after chunk replacement")

        monkeypatch.setattr(store, "_write_request_entry", fail_before_index)
    else:

        def fail_after_replacement(path, record):
            nonlocal failed
            original_write(path, record)
            boundary = (
                path.parent.name == "requests"
                if interruption == "after_request_index"
                else (path.name == "manifest.json" and record.get("turn_count") == 1)
            )
            if boundary and not failed:
                failed = True
                raise OSError(f"simulated stop {interruption}")

        monkeypatch.setattr(store, "_write", fail_after_replacement)

    with pytest.raises(OSError):
        store.append_turn(
            request_id="request-retry",
            role="user",
            text="durable turn",
            created_at=NOW,
        )

    monkeypatch.setattr(store, "_write", original_write)
    monkeypatch.setattr(store, "_write_request_entry", original_index)
    page = store.append_turn(
        request_id="request-retry",
        role="user",
        text="durable turn",
        created_at=NOW,
    )
    assert [turn["text"] for turn in page["turns"]] == ["durable turn"]
    assert page["turns"][0]["request_id"] == "request-retry"


def test_legacy_migration_preserves_safe_turns_and_recovers_incomplete_stage(
    tmp_path: Path,
) -> None:
    """Legacy actor-scoped input migrates once; an interrupted partial stage is safely retried."""
    store = _store(tmp_path)
    root = store._root
    root.mkdir(parents=True)
    legacy = {
        "conversation_id": "main",
        "actor_id": "actor-a",
        "created_at": NOW,
        "updated_at": NOW,
        "turns": [
            {
                "request_id": "req-1",
                "role": "user",
                "text": "Hola",
                "created_at": NOW,
                "status": None,
            },
            {
                "request_id": "req-1",
                "role": "assistant",
                "text": "Respuesta",
                "created_at": NOW,
                "status": "completed",
                "request_detail": {
                    "request_id": "req-1",
                    "operational": {"total_duration_ms": 1, "stages": []},
                },
            },
        ],
    }
    (root / "main.json").write_text(json.dumps(legacy), encoding="utf-8")
    (root / ".main.migrating" / "chunks").mkdir(parents=True)

    loaded = store.load_or_create_main(now=NOW)
    assert loaded["turns"] == legacy["turns"]
    assert (root / "main.json").exists()
    assert not (root / ".main.migrating").exists()
    assert store.load_or_create_main(now=NOW)["turns"] == legacy["turns"]


def test_completed_migration_stage_is_published_without_rewriting_it(tmp_path: Path) -> None:
    """A fully indexed staged migration is safe to publish after an interruption."""
    store = _store(tmp_path)
    root = store._root
    stage = root / ".main.migrating"
    turn = {
        "request_id": "req-staged",
        "role": "assistant",
        "text": "staged reply",
        "created_at": NOW,
        "status": "completed",
    }
    store._write(stage / "chunks" / "000001.json", {"turns": [turn]})
    store._write_request_entry("req-staged", "assistant", "staged reply", None, root=stage)
    store._write(
        stage / "manifest.json",
        {
            "conversation_id": "main",
            "created_at": NOW,
            "updated_at": NOW,
            "turn_count": 1,
            "chunks": [{"name": "000001.json", "count": 1}],
        },
    )
    (root / "main.json").write_text(
        json.dumps(
            {
                "conversation_id": "main",
                "actor_id": "actor-a",
                "created_at": NOW,
                "updated_at": NOW,
                "turns": [turn],
            }
        ),
        encoding="utf-8",
    )

    assert store.load_or_create_main(now=NOW)["turns"] == [turn]
    assert (root / "main").exists()
    assert not stage.exists()


def test_request_detail_is_bounded_safe_and_excluded_from_context(tmp_path: Path) -> None:
    """Only allowlisted operational detail persists and it never enters planner context."""
    store = _store(tmp_path)
    detail = {
        "request_id": "req-1",
        "operational": {"total_duration_ms": 3, "stages": []},
        "changes": {"affected_stable_note_ids": ["note-1"], "units": []},
    }
    _append(store, 1, detail=detail)
    page = store.load_main_page()
    assert page["turns"][0]["request_detail"] == detail
    assert store.recent_context() == [{"role": "assistant", "text": "turn 1"}]
    invalid_details = (
        {**detail, "request_id": "req-3", "prompt": "secret"},
        {
            **detail,
            "request_id": "req-5",
            "operational": {
                "total_duration_ms": 1,
                "stages": [
                    {
                        "name": "x",
                        "outcome": "ok",
                        "provider_calls": [
                            {
                                "name": "nested",
                                "outcome": "ok",
                                "provider_calls": [{"name": "raw", "outcome": "ok"}],
                            }
                        ],
                    }
                ],
            },
        },
        {"request_id": "wrong", "operational": {"total_duration_ms": 1, "stages": []}},
    )
    for index, invalid in zip((3, 5, 7), invalid_details, strict=True):
        request_id = f"req-{index}"
        _append(store, index, detail=invalid)
        assert "request_detail" not in store.load_main_page(limit=1)["turns"][0]
        # Retry the same assistant turn with corrected telemetry, without duplication.
        _append(store, index, detail=detail | {"request_id": request_id})
        assert (
            len(
                [
                    turn
                    for turn in store.load_main_page(limit=50)["turns"]
                    if turn["request_id"] == request_id
                ]
            )
            == 1
        )


def test_request_detail_preserves_only_bounded_operational_summary(tmp_path: Path) -> None:
    """The inspector-safe allowlist retains bounded provider, change, and cost evidence."""
    store = _store(tmp_path)
    detail = {
        "request_id": "req-9",
        "operational": {
            "total_duration_ms": 12.5,
            "stages": [
                {
                    "name": "planner",
                    "outcome": "completed",
                    "duration_ms": 4,
                    "model": "gpt-5-mini",
                    "reasoning_effort": "low",
                    "usage": {"input_tokens": 10, "output_tokens": 2},
                    "provider_calls": [
                        {
                            "name": "planner-model",
                            "outcome": "completed",
                            "usage": {"input_tokens": 10, "output_tokens": 2},
                            "input_sizes": {"request_bytes": 7693},
                        }
                    ],
                }
            ],
        },
        "changes": {
            "affected_stable_note_ids": ["note-1"],
            "units": [{"stable_note_id": "note-1", "operation": "update", "status": "done"}],
        },
        "estimated_cost": {
            "status": "estimated",
            "amount_usd": 0.01,
            "pricing_basis": "2026-09-16",
        },
    }
    _append(store, 9, detail=detail)
    assert store.load_main_page()["turns"][0]["request_detail"] == detail
    _append(
        store,
        11,
        detail={
            **detail,
            "request_id": "req-11",
            "operational": {"total_duration_ms": float("inf"), "stages": []},
        },
    )
    assert "request_detail" not in store.load_main_page(limit=1)["turns"][0]


@pytest.mark.parametrize(
    "detail",
    [
        {"operational": {"total_duration_ms": 1, "stages": [{"name": "x" * 81, "outcome": "ok"}]}},
        {
            "operational": {
                "total_duration_ms": 1,
                "stages": [{"name": "x", "outcome": "ok", "model": "x" * 121}],
            }
        },
        {
            "operational": {
                "total_duration_ms": 1,
                "stages": [{"name": "x", "outcome": "ok", "duration_ms": True}],
            }
        },
        {
            "operational": {
                "total_duration_ms": 1,
                "stages": [{"name": "x", "outcome": "ok", "usage": {"input_tokens": True}}],
            }
        },
        {
            "operational": {"total_duration_ms": 1, "stages": []},
            "changes": {"affected_stable_note_ids": ["x" * 129], "units": []},
        },
        {
            "operational": {"total_duration_ms": 1, "stages": []},
            "changes": {
                "affected_stable_note_ids": [],
                "units": [{"stable_note_id": "note-1", "status": 1}],
            },
        },
    ],
)
def test_invalid_request_detail_is_discarded_without_rejecting_turn(
    tmp_path: Path, detail: dict
) -> None:
    """Nested inspector telemetry is discarded while the visible assistant result persists."""
    store = _store(tmp_path)
    store.append_turn(
        request_id="req-invalid",
        role="assistant",
        text="reply",
        created_at=NOW,
        status="completed",
        request_detail={"request_id": "req-invalid", **detail},
    )
    assert store.load_main_page()["turns"][0]["text"] == "reply"
    assert "request_detail" not in store.load_main_page()["turns"][0]
    store.append_turn(
        request_id="req-invalid", role="assistant", text="reply", created_at=NOW, status="completed"
    )
    assert len(store.load_main_page()["turns"]) == 1


def test_invalid_persisted_request_detail_does_not_break_history_or_replay(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.append_turn(
        request_id="read-detail",
        role="assistant",
        text="Resultado",
        created_at=NOW,
        status="completed",
    )
    chunk_path = store._chunk_path("000001.json")
    chunk = json.loads(chunk_path.read_text(encoding="utf-8"))
    chunk["turns"][0]["request_detail"] = {"request_id": "some-other-request", "raw": "x"}
    chunk_path.write_text(json.dumps(chunk), encoding="utf-8")
    index_path = store._request_path("read-detail", "assistant")
    index = json.loads(index_path.read_text(encoding="utf-8"))
    index["request_detail"] = {"request_id": "read-detail", "operational": {"stages": "bad"}}
    index_path.write_text(json.dumps(index), encoding="utf-8")

    assert store.load_main_page()["turns"][0]["text"] == "Resultado"
    assert "request_detail" not in store.load_main_page()["turns"][0]
    replay = store.append_turn(
        request_id="read-detail",
        role="assistant",
        text="Resultado",
        created_at=NOW,
        status="completed",
    )
    assert len(replay["turns"]) == 1


def test_assistant_snapshot_is_durable_idempotent_and_excluded_from_recent_context(
    tmp_path: Path,
) -> None:
    """Persist result membership beside visible text without entering planner continuity."""
    store = _store(tmp_path)
    snapshot = {
        "version": 1,
        "query": "people",
        "filters": [],
        "sort": "relevance",
        "ranking_version": "ui2-feed-v1",
        "executed_at": NOW,
        "note_ids": ["person-1"],
        "total": 1,
        "truncated": False,
    }
    kwargs = {
        "request_id": "snapshot-1",
        "role": "assistant",
        "text": "Found notes.",
        "created_at": NOW,
        "note_result_snapshot": snapshot,
    }
    store.append_turn(**kwargs)
    store.append_turn(**kwargs)
    assert store.load_main_page()["turns"][0]["note_result_snapshot"] == snapshot
    assert store.recent_context() == [{"role": "assistant", "text": "Found notes."}]


def test_affected_note_snapshot_is_durable_and_excluded_from_recent_context(tmp_path: Path) -> None:
    """Preserve mutation membership across reload without leaking it into planner continuity."""
    store = _store(tmp_path)
    snapshot = {
        "version": 2,
        "kind": "affected_notes",
        "executed_at": NOW,
        "note_ids": ["first", "second"],
        "total": 2,
        "truncated": False,
    }
    store.append_turn(
        request_id="affected-1",
        role="assistant",
        text="La información se ha guardado.",
        created_at=NOW,
        note_result_snapshot=snapshot,
    )

    assert store.load_main_page()["turns"][0]["note_result_snapshot"] == snapshot
    assert store.recent_context() == [
        {"role": "assistant", "text": "La información se ha guardado."}
    ]


def test_detailed_affected_note_snapshot_is_durable_across_reload(tmp_path: Path) -> None:
    store = _store(tmp_path)
    snapshot = {
        "version": 3,
        "kind": "affected_notes",
        "executed_at": NOW,
        "note_ids": ["person-1"],
        "total": 1,
        "truncated": False,
        "notes": [
            {
                "note_id": "person-1",
                "name": "Ana",
                "type": "person",
                "facts": ["Ana vive en Lisboa."],
                "fact_occurrences": [
                    {"locator": "affected-detailed-1:0", "text": "Ana vive en Lisboa."}
                ],
            }
        ],
    }
    store.append_turn(
        request_id="affected-detailed-1",
        role="assistant",
        text="La información se ha guardado.",
        created_at=NOW,
        note_result_snapshot=snapshot,
    )

    assert store.load_main_page()["turns"][0]["note_result_snapshot"] == snapshot


def test_speaker_identity_is_durable_and_does_not_change_planner_context(tmp_path: Path) -> None:
    store = _store(tmp_path)
    store.append_turn(
        request_id="apolo-answer",
        role="assistant",
        text="Respuesta visible de Apolo.",
        created_at=NOW,
        speaker_id="apolo",
    )

    reloaded = LocalConversationStore(store._root)
    turn = reloaded.load_main_page()["turns"][0]
    assert turn["speaker_id"] == "apolo"
    assert turn["text"] == "Respuesta visible de Apolo."
    assert reloaded.recent_context() == [
        {"role": "assistant", "text": "Respuesta visible de Apolo."}
    ]

    with pytest.raises(ConversationError, match="request ID is already bound"):
        reloaded.append_turn(
            request_id="apolo-answer",
            role="assistant",
            text="Respuesta visible de Apolo.",
            created_at=NOW,
            speaker_id="odyssey",
        )


def test_current_iris_chart_and_map_presentations_survive_conversation_storage(
    tmp_path: Path,
) -> None:
    store = _store(tmp_path)
    chart = {
        "type": "bar",
        "title": "Notes by type",
        "x_column": "type",
        "value_column": "count",
        "series_column": None,
        "x_label": "Type",
        "value_label": "Count",
        "unit": "",
        "latitude_column": None,
        "longitude_column": None,
        "note_id_column": None,
        "label_column": None,
    }
    common = {
        "state": "ready",
        "origin": "Atlas READ evidence",
        "scope": "rows materialized by this READ",
        "workspace": "synthetic",
        "observed_at": NOW,
        "explanation": "Observed rows.",
    }
    bar = {**common, "chart": chart, "columns": ["type", "count"], "rows": [["person", 3]]}
    map_chart = {
        **chart,
        "type": "map",
        "title": "Locations",
        "x_column": "longitude",
        "value_column": "latitude",
        "latitude_column": "latitude",
        "longitude_column": "longitude",
        "note_id_column": "note_id",
        "label_column": "label",
    }
    map_value = {
        **common,
        "chart": map_chart,
        "columns": ["note_id", "label", "latitude", "longitude"],
        "rows": [["balma-id", "Balma", 43.611, 1.499]],
        "omitted_rows": 1,
    }
    graph_chart = {
        **chart,
        "type": "graph",
        "x_column": None,
        "value_column": None,
        "mode": None,
        "y_column": None,
        "row_kind_column": "kind",
        "node_id_column": "node_id",
        "node_label_column": "node_label",
        "node_type_column": "node_type",
        "source_id_column": "source_id",
        "source_label_column": "source_label",
        "source_type_column": "source_type",
        "target_id_column": "target_id",
        "target_label_column": "target_label",
        "target_type_column": "target_type",
        "edge_label_column": "edge_label",
        "occurrence_count_column": "occurrences",
    }
    graph_value = {
        **common,
        "chart": graph_chart,
        "columns": [
            "kind",
            "node_id",
            "node_label",
            "node_type",
            "source_id",
            "source_label",
            "source_type",
            "target_id",
            "target_label",
            "target_type",
            "edge_label",
            "occurrences",
        ],
        "rows": [
            [
                "edge",
                None,
                None,
                None,
                "balma-id",
                "Balma",
                "place",
                "guide-id",
                "Guide",
                "document",
                "reference",
                2,
            ]
        ],
    }
    timeline_chart = {
        **chart,
        "type": "timeline",
        "value_column": None,
        "x_column": "date",
        "label_column": "event",
        "note_id_column": "day-id",
    }
    timeline_value = {
        **common,
        "chart": timeline_chart,
        "columns": ["date", "event", "day-id"],
        "rows": [["2026-12", "Partial date", "day-id"]],
    }
    gantt_value = {
        **common,
        "chart": {
            **chart,
            "type": "gantt",
            "title": "Task schedule",
            "x_column": "task",
            "value_column": None,
            "start_date_column": "planned_start",
            "end_date_column": "planned_end",
            "actual_start_column": "actual_start",
            "actual_end_column": "actual_end",
            "dependency_column": "depends_on",
            "note_id_column": "task_id",
            "value_label": "Planned",
            "y_label": "Actual",
        },
        "columns": [
            "task_id",
            "task",
            "planned_start",
            "planned_end",
            "actual_start",
            "actual_end",
            "depends_on",
        ],
        "rows": [
            ["task-a", "Planning", "2026-12-01", "2026-12-10", "2026-12-02", "2026-12-12", None],
            ["task-b", "Visit", "2026-12-08", "2026-12-16", None, None, "task-a"],
        ],
    }
    bubble_value = {
        **common,
        "chart": {
            **chart,
            "type": "bubble",
            "title": "Sizes",
            "x_column": "category",
            "value_column": "amount",
            "series_column": "group",
            "note_id_column": "note_id",
        },
        "columns": ["category", "amount", "group", "note_id"],
        "rows": [["A", 16, "one", "n1"], ["B", 4, "two", "n2"], ["Zero", 0, "one", "n3"]],
    }
    treemap_value = {
        **common,
        "chart": {
            **chart,
            "type": "treemap",
            "title": "Shares",
            "x_column": "category",
            "value_column": "amount",
            "note_id_column": "note_id",
        },
        "columns": ["category", "amount", "note_id"],
        "rows": [["A", 16, "n1"], ["B", 4, "n2"]],
    }
    stacked_value = {
        **common,
        "chart": {
            **chart,
            "type": "stacked_bar",
            "title": "Totals",
            "x_column": "category",
            "value_column": "amount",
            "series_column": "group",
        },
        "columns": ["category", "group", "amount"],
        "rows": [["A", "one", 5], ["A", "two", -2], ["B", "one", 0], ["B", "two", None]],
    }
    scatter_value = {
        **common,
        "chart": {
            **chart,
            "type": "scatter",
            "title": "Measures",
            "x_column": None,
            "value_column": None,
            "x_measure_column": "x",
            "y_measure_column": "y",
            "area_column": "area",
            "series_column": "group",
            "note_id_column": "note_id",
        },
        "columns": ["x", "y", "area", "group", "note_id"],
        "rows": [[-2, 0, 4, "one", "n1"], [0, 3, None, "two", "n2"]],
    }
    for rid, visualization in (
        ("read-bar", bar),
        ("read-map", map_value),
        ("read-graph", graph_value),
        ("read-timeline", timeline_value),
        ("read-gantt", gantt_value),
        ("read-bubble", bubble_value),
        ("read-treemap", treemap_value),
        ("read-stacked", stacked_value),
        ("read-scatter", scatter_value),
    ):
        presentations = [
            {"unit_id": "0", "speaker_id": "atlas", "text": "Observed answer"},
            {
                "unit_id": "0",
                "speaker_id": "iris",
                "text": "Observed chart",
                "visualization": visualization,
            },
        ]
        store.append_turn(
            request_id=rid,
            role="assistant",
            text="Observed answer",
            status="completed",
            created_at=NOW,
            speaker_id="atlas",
            presentations=presentations,
        )
        assert _store(tmp_path).load_main_page()["turns"][-1]["presentations"] == presentations
        store.append_turn(
            request_id=rid,
            role="assistant",
            text="Observed answer",
            status="completed",
            created_at=NOW,
            speaker_id="atlas",
            presentations=presentations,
        )
    assert len(_store(tmp_path).load_main_page()["turns"]) == 9
    import pytest

    from odyssey_core.conversations import ConversationError, _validate_thread_visualization

    for invalid in (
        {**bar, "chart": {**chart, "latitude_column": "type"}},
        {**map_value, "rows": [["id", "Invalid", 91, 1.5]]},
        {**map_value, "rows": [["", "Invalid", 43.6, 1.5]]},
        {**map_value, "omitted_rows": True},
        {**gantt_value, "chart": {**gantt_value["chart"], "end_date_column": None}},
        {**gantt_value, "rows": [["task-a", "Planning", None, None, None, None, None]]},
        {**bubble_value, "rows": [["A", -1, "one", "n1"]]},
        {**scatter_value, "rows": [[-2, 0, -1, "one", "n1"]]},
    ):
        with pytest.raises(ConversationError):
            _validate_thread_visualization(invalid)
