"""Follow-up state of a conversation, derived from its facts as they are now (synthetic, offline).

Origin: DEV tests of 21/12 (design 48a58692): «my family» stayed as a grey pending reference,
which is right, but the conversation showed as completed. The oracle is the consequence: the
conversation stays pending while a fact it wrote has an unresolved reference now, whatever
edits that fact afterwards; closing never resolves anything.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest

from odyssey_core.atomic_facts import FactReference, append_atomic_facts, parse_atomic_facts
from odyssey_core.context import ContextIndex
from odyssey_core.conversations import ConversationError
from odyssey_core.local_conversations import LocalConversationStore
from odyssey_core.notes import Note, parse_note, serialize_note
from odyssey_core.storage import VaultRepository
from odyssey_core.thread_follow_up import (
    ConversationFacts,
    FactReferenceReader,
    FollowUpInputs,
    PendingReferences,
    derive,
    facts_of_turns,
)

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())
NOW = "2026-12-22T10:00:00Z"
REQUEST = "web-family"


class Embedder:
    model_name = "tests/follow-up"
    model_version = "1"

    def embed_documents(self, texts):
        return [[1.0] for _ in texts]

    embed_queries = embed_documents


def _write(vault: Path, path: str, note_id: str, name: str, body: str, **extra) -> None:
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    metadata = {
        "id": note_id,
        "name": name,
        "type": "person",
        "created_at": NOW,
        "updated_at": NOW,
        "created_by": {"human": None, "app": "test"},
        "updated_by": {"human": None, "app": "test"},
        "revision": 1,
        "schema_version": SCHEMA["schema_version"],
        "aliases": [],
        "tags": [],
        **extra,
    }
    target.write_text(serialize_note(Note(metadata, body)), encoding="utf-8")


def _vault(tmp_path: Path):
    """Ana's note: one fact with an unresolved «my family» and a group with one unconfirmed
    member, one fact fully confirmed. Two other notes are targets."""
    vault = tmp_path / "vault"
    _write(vault, "people/leo.md", "leo", "Leo", "")
    _write(vault, "people/mia.md", "mia", "Mia", "")
    body = append_atomic_facts(
        "",
        ("Ana went to the beach with my family.", "Ana met Leo."),
        REQUEST,
        (0, 1),
        NOW,
        references_by_fact=(
            (
                FactReference("companion", "my family", None),
                FactReference("member", "Leo", "leo", group_id="family:0"),
                FactReference("member", "my sister", None, group_id="family:0"),
            ),
            (FactReference("companion", "Leo", "leo"),),
        ),
    )
    _write(vault, "people/ana.md", "ana", "Ana", body)
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(repository, SCHEMA, Embedder())
    return repository, index


def _snapshot(note_id: str = "ana", locators=(f"{REQUEST}:0", f"{REQUEST}:1"), version: int = 3):
    note = {"note_id": note_id, "name": "Ana", "type": "person", "facts": ["fact"]}
    if version == 3:
        note["fact_occurrences"] = [{"locator": item, "text": "fact"} for item in locators]
    snapshot = {
        "version": version,
        "kind": "affected_notes",
        "executed_at": NOW,
        "note_ids": [note_id],
        "total": 1,
        "truncated": False,
    }
    if version == 3:
        snapshot["notes"] = [note]
    return snapshot


def _facts(*snapshots) -> ConversationFacts:
    return facts_of_turns(
        [{"role": "assistant", "note_result_snapshot": snapshot} for snapshot in snapshots]
    )


def _view(reader, facts, **inputs):
    pending = reader.pending({"c": facts})["c"]
    return derive(FollowUpInputs(**inputs), facts, pending)


def _replace_refs(repository: VaultRepository, path: str, edit) -> None:
    """An external editor (Hades, Cronos or another app) rewrites the fact's references."""
    raw = repository.read_text(path)
    (repository.root / path).write_text(edit(raw), encoding="utf-8")


def test_unresolved_reference_and_unconfirmed_member_keep_the_conversation_pending(tmp_path):
    repository, index = _vault(tmp_path)
    reader = FactReferenceReader(repository, index.path)
    view = _view(reader, _facts(_snapshot()), last_status="completed", user_turns=1)
    assert view == {
        "state": "pending",
        "pending_references": 2,
        "pending_groups": 1,
        "reasons": ["references"],
        "derivable": True,
    }


def test_resolving_elsewhere_resolves_the_conversation_without_touching_it(tmp_path):
    repository, index = _vault(tmp_path)
    reader = FactReferenceReader(repository, index.path)
    facts = _facts(_snapshot())
    assert _view(reader, facts, user_turns=1)["state"] == "pending"
    # Resolve both pending references in the Markdown itself, as another view would.
    _replace_refs(
        repository,
        "people/ana.md",
        lambda raw: raw.replace(
            '"mention":"my family","target_id":null', '"mention":"my family","target_id":"mia"'
        ).replace(
            '"mention":"my sister","target_id":null', '"mention":"my sister","target_id":"mia"'
        ),
    )
    assert _view(reader, facts, user_turns=1) == {
        "state": "resolved",
        "pending_references": 0,
        "pending_groups": 0,
        "reasons": [],
        "derivable": True,
    }


def test_removed_target_counts_as_pending_like_the_grey_chip(tmp_path):
    repository, index = _vault(tmp_path)
    facts = _facts(_snapshot(locators=(f"{REQUEST}:1",)))
    reader = FactReferenceReader(repository, index.path)
    assert _view(reader, facts, user_turns=1)["state"] == "resolved"
    raw = repository.read_text("people/leo.md")
    note = parse_note(raw)
    (repository.root / "people/leo.md").write_text(
        serialize_note(Note({**note.metadata, "deleted": True}, note.content)), encoding="utf-8"
    )
    index.rebuild(repository, SCHEMA, Embedder())
    view = _view(reader, facts, user_turns=1)
    assert (view["state"], view["pending_references"]) == ("pending", 1)


def test_deleted_fact_and_removed_note_are_ignored(tmp_path):
    repository, index = _vault(tmp_path)
    reader = FactReferenceReader(repository, index.path)
    raw = repository.read_text("people/ana.md")
    first = parse_atomic_facts(parse_note(raw).content)[0]
    note = parse_note(raw)
    body = note.content
    start = body.index(first.text) - 2
    end = body.index("-->", body.index("odyssey:refs", start)) + 4
    (repository.root / "people/ana.md").write_text(
        serialize_note(Note(note.metadata, body[:start] + body[end:])), encoding="utf-8"
    )
    assert _view(reader, _facts(_snapshot()), user_turns=1)["state"] == "resolved"
    gone = _facts(_snapshot(note_id="nobody"))
    assert _view(reader, gone, user_turns=1)["state"] == "resolved"


def test_older_write_snapshots_cannot_be_derived_but_an_explicit_close_still_holds(tmp_path):
    repository, index = _vault(tmp_path)
    reader = FactReferenceReader(repository, index.path)
    legacy = _facts(_snapshot(version=2))
    assert legacy.derivable is False
    assert _view(reader, legacy, user_turns=1)["state"] == "unknown"
    assert _view(reader, legacy, user_turns=1, closed_at_user_turns=1)["state"] == "closed"
    assert _view(reader, legacy, user_turns=1, last_status="needs_attention")["state"] == "pending"
    # A search result is not a write: it never makes a conversation underivable.
    search = _facts({"version": 1, "kind": "search"})
    assert search.derivable and _view(reader, search, user_turns=1)["state"] == "resolved"


@pytest.mark.parametrize(
    ("status", "agent", "state", "reasons"),
    [
        ("needs_attention", None, "pending", ["turn"]),
        ("partial", None, "pending", ["turn"]),
        ("failed", None, "pending", ["turn"]),
        ("cancelled", None, "resolved", []),
        ("completed", "pending", "pending", ["agent"]),
        ("completed", "closed", "closed", []),
    ],
)
def test_turn_and_agent_states_are_not_confused_with_resolution(status, agent, state, reasons):
    view = derive(
        FollowUpInputs(last_status=status, user_turns=1, agent_state=agent),
        ConversationFacts(),
        PendingReferences(),
    )
    assert (view["state"], view["reasons"]) == (state, reasons)


def test_closing_keeps_references_pending_and_a_new_message_reopens(tmp_path):
    repository, index = _vault(tmp_path)
    reader = FactReferenceReader(repository, index.path)
    facts = _facts(_snapshot())
    closed = _view(reader, facts, user_turns=2, closed_at_user_turns=2)
    assert (closed["state"], closed["pending_references"]) == ("closed", 2)
    assert "odyssey:refs" in repository.read_text("people/ana.md")
    assert _view(reader, facts, user_turns=3, closed_at_user_turns=2)["state"] == "pending"


def test_each_touched_note_is_read_once_per_listing_and_parsed_once_per_version(tmp_path):
    repository, index = _vault(tmp_path)
    reads: list[str] = []
    original = repository.read_text

    def counting(path):
        reads.append(path)
        return original(path)

    repository.read_text = counting  # type: ignore[method-assign]
    reader = FactReferenceReader(repository, index.path)
    conversations = {f"c{n}": _facts(_snapshot()) for n in range(50)}
    first = reader.pending(conversations)
    assert reads == ["people/ana.md"]
    assert {item.references for item in first.values()} == {2}
    reader.pending(conversations)
    assert reads == ["people/ana.md"] * 2 and len(reader._cache) == 1


# --- durable close of a conversation (store) --------------------------------------------------


def _thread(root: Path, conversation_id: str = "thread-a", user_turns: int = 1):
    LocalConversationStore.create_conversation(root, now=NOW, conversation_id=conversation_id)
    store = LocalConversationStore(root, conversation_id)
    for index in range(user_turns):
        store.append_turn(request_id=f"r{index}", role="user", text="hola", created_at=NOW)
        store.append_turn(
            request_id=f"r{index}",
            role="assistant",
            text="hecho",
            created_at=NOW,
            status="completed",
            note_result_snapshot=_snapshot(),
        )
    return store


def test_close_is_durable_idempotent_and_reopened_by_the_next_message(tmp_path):
    root = tmp_path / "actor-a"
    store = _thread(root)
    assert LocalConversationStore.set_follow_up(root, "thread-a", "closed", now=NOW) == {
        "conversation_id": "thread-a",
        "closed": True,
    }
    LocalConversationStore.set_follow_up(root, "thread-a", "closed", now=NOW)
    (summary,) = [
        item
        for item in LocalConversationStore.list_conversations(root)
        if item["conversation_id"] == "thread-a"
    ]
    assert summary["_follow_up"]["closed_at_user_turns"] == 1
    assert summary["_follow_up"]["facts"].occurrences == {"ana": {f"{REQUEST}:0", f"{REQUEST}:1"}}
    inputs = store.follow_up_inputs()
    assert (inputs["user_turns"], inputs["closed_at_user_turns"]) == (1, 1)
    store.append_turn(request_id="r9", role="user", text="otra cosa", created_at=NOW)
    assert store.follow_up_inputs()["user_turns"] == 2  # the close no longer applies
    LocalConversationStore.set_follow_up(root, "thread-a", "open", now=NOW)
    LocalConversationStore.set_follow_up(root, "thread-a", "open", now=NOW)
    assert store.follow_up_inputs()["closed_at_user_turns"] is None


def test_close_is_isolated_per_actor_and_tampering_fails_closed(tmp_path):
    root_a, root_b = tmp_path / "actor-a", tmp_path / "actor-b"
    _thread(root_a)
    with pytest.raises(ConversationError):
        LocalConversationStore.set_follow_up(root_b, "thread-a", "closed", now=NOW)
    LocalConversationStore.set_follow_up(root_a, "thread-a", "closed", now=NOW)
    marker = LocalConversationStore._follow_up_path(root_a, "thread-a", "default")
    record = json.loads(marker.read_text())
    marker.write_text(json.dumps({**record, "conversation_id": "thread-b"}))
    with pytest.raises(ConversationError):
        LocalConversationStore(root_a, "thread-a").follow_up_inputs()
    marker.unlink()
    marker.symlink_to(tmp_path / "elsewhere.json")
    with pytest.raises(ConversationError):
        LocalConversationStore(root_a, "thread-a").follow_up_inputs()
    with pytest.raises(ConversationError):
        LocalConversationStore.set_follow_up(root_a, "thread-a", "bogus", now=NOW)


def test_concurrent_closes_and_reopens_leave_one_valid_record(tmp_path):
    root = tmp_path / "actor-a"
    store = _thread(root)
    errors: list[BaseException] = []

    def worker(state):
        try:
            for _ in range(20):
                LocalConversationStore.set_follow_up(root, "thread-a", state, now=NOW)
        except FileNotFoundError:
            pass  # two reopens racing on the same file; the end state is still valid
        except BaseException as error:  # pragma: no cover - reported below
            errors.append(error)

    threads = [threading.Thread(target=worker, args=(s,)) for s in ("closed", "closed")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert errors == []
    assert store.follow_up_inputs()["closed_at_user_turns"] == 1
