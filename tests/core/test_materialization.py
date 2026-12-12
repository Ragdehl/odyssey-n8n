"""Tests for the bounded Phase 16 UPDATE-only materialization slice."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import Event
from typing import Any

import pytest

from odyssey_core import (
    WRITER_CONTEXT_MODE,
    WRITER_MODEL,
    WRITER_REASONING_EFFORT,
    EntityRevisionMismatchError,
    MaterializationError,
    PersistenceOperation,
    UnitTargetPreflight,
    WriterOutputError,
    WriterProviderError,
    WriterRequest,
    WriteTargetDecision,
    WriteTargetOutcome,
    build_openai_writer_payload,
    create_entity,
    materialize_create,
    materialize_update,
    update_entity,
)
from odyssey_core import application as core_application
from odyssey_core.atomic_facts import append_atomic_facts
from odyssey_core.notes import parse_note, serialize_note
from odyssey_core.request_planning import (
    KnowledgeReference,
    KnowledgeUnit,
    PropertyChange,
    SelectionCriteria,
    TagChange,
)
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
TEST_SCHEMA = json.loads(
    (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
)
NOW = "2026-08-25T10:00:00+02:00"


class FakeWriter:
    """Return one supplied writer response while retaining complete requests for assertions."""

    def __init__(self, response: object | Exception) -> None:
        """Set the deterministic response or failure returned from each writer call."""
        self.response = response
        self.requests: list[Any] = []

    def write(self, request: object) -> object:
        """Record one full-note request and return its configured result."""
        self.requests.append(request)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


@pytest.fixture
def repository(tmp_path: Path) -> VaultRepository:
    """Provide one disposable vault containing the resolved existing person note."""
    (tmp_path / "people").mkdir()
    repo = VaultRepository(tmp_path)
    create_entity(
        repo,
        SCHEMA,
        path="people/bea.md",
        entity_id="person-bea",
        metadata={
            "name": "Bea",
            "type": "person",
        },
        content="# Bea\n\n- Bea works at Airbus.\n- Bea lives in Toulouse.\n\nUnrelated *formatting*.",
        actor="test",
        now=NOW,
    )
    return repo


def unit(
    *,
    properties: tuple[PropertyChange, ...] = (),
    tags: tuple[TagChange, ...] = (),
    facts: tuple[str, ...] = (),
    intent: str = "amend",
    references: tuple[KnowledgeReference, ...] = (),
) -> KnowledgeUnit:
    """Build one already-validated unit aimed at the fixture target."""
    return KnowledgeUnit(
        SelectionCriteria("Bea", "Bea", "person", (), None),
        intent,
        properties,
        tags,
        facts,
        references,
    )


def decision() -> WriteTargetDecision:
    """Build the Phase 16.1 resolved UPDATE decision for the fixture note."""
    return WriteTargetDecision(WriteTargetOutcome.UPDATE, existing_note_id="person-bea")


def count_persistence(monkeypatch: pytest.MonkeyPatch, repository: VaultRepository) -> list[int]:
    """Count final raw note replacements without changing repository behavior."""
    calls = [0]
    original = repository._replace_text_unlocked

    def counted(*args: object, **kwargs: object) -> None:
        """Record the one final replacement before delegating to the repository."""
        calls[0] += 1
        original(*args, **kwargs)

    monkeypatch.setattr(repository, "_replace_text_unlocked", counted)
    return calls


def materialize(
    repository: VaultRepository,
    knowledge: KnowledgeUnit,
    writer: FakeWriter | None = None,
    rendered_facts: tuple[str, ...] | None = None,
    schema: dict[str, Any] = SCHEMA,
    request_id: str | None = None,
):
    """Execute the public UPDATE materialization API with stable lifecycle inputs."""
    return materialize_update(
        knowledge,
        decision(),
        repository=repository,
        schema=schema,
        actor="phase16-test",
        now="2026-08-25T11:00:00+02:00",
        writer=writer,
        rendered_facts=rendered_facts,
        request_id=request_id,
    )


def test_exact_normalized_duplicate_skips_writer_and_persistence(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A01: an exact list-item duplicate is a narrow deterministic no-change."""
    writer = FakeWriter({"operations": [{"op": "APPEND", "text": "must not run"}]})
    calls = count_persistence(monkeypatch, repository)
    before = repository.read_text("people/bea.md")

    result = materialize(repository, unit(facts=("  Bea   works at Airbus.  ",)), writer)

    assert result.operation is PersistenceOperation.NO_CHANGE
    assert writer.requests == []
    assert calls == [0]
    assert repository.read_text("people/bea.md") == before


def test_semantically_equivalent_record_may_append_without_writer_call(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Semantic duplicate detection is deferred; literal dedup remains local."""
    writer = FakeWriter({"operations": [{"op": "NO_CHANGE"}]})
    measured_writer = core_application._MeasuredWriter(
        writer, core_application._ProviderCallRecorder(lambda: 0.0, 0.0)
    )
    calls = count_persistence(monkeypatch, repository)
    before = repository.read_text("people/bea.md")

    result = materialize_update(
        unit(facts=("Bea is employed by Airbus.",), intent="record"),
        decision(),
        repository=repository,
        schema=TEST_SCHEMA,
        actor="test",
        now=NOW,
        writer=measured_writer,
        request_id="semantic-duplicate",
        fact_ordinals=(0,),
    )

    assert result.operation is PersistenceOperation.UPDATED
    assert writer.requests == []
    assert calls == [1]
    assert repository.read_text("people/bea.md") != before


def test_writer_observer_receives_bounded_result_and_cannot_fail_materialization(
    repository: VaultRepository,
) -> None:
    """Diagnostic comparison can inspect the staged writer result without affecting writes."""
    observed: list[str] = []
    writer = FakeWriter({"operations": [{"op": "APPEND", "text": "Bea teaches music."}]})

    result = materialize_update(
        unit(facts=("Bea teaches music.",), intent="record"),
        decision(),
        repository=repository,
        schema=SCHEMA,
        actor="test",
        now=NOW,
        writer=writer,
        writer_output_observer=observed.append,
    )

    assert result.operation is PersistenceOperation.UPDATED
    assert len(observed) == 1
    assert "Bea teaches music." in observed[0]
    assert parse_note(repository.read_text("people/bea.md")).content == observed[0]

    # A failing diagnostic callback is isolated from the already validated business operation.
    second_writer = FakeWriter({"operations": [{"op": "APPEND", "text": "Bea plays cello."}]})
    second = materialize_update(
        unit(facts=("Bea plays cello.",), intent="record"),
        decision(),
        repository=repository,
        schema=SCHEMA,
        actor="test",
        now=NOW,
        writer=second_writer,
        writer_output_observer=lambda _body: (_ for _ in ()).throw(RuntimeError("trace failure")),
    )
    assert second.operation is PersistenceOperation.UPDATED
    assert "Bea plays cello." in repository.read_text("people/bea.md")


def test_same_request_fact_ordinal_skips_planner_variation_on_replay(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reuse the durable request/ordinal locator when a retry's planner wording changes."""
    calls = count_persistence(monkeypatch, repository)
    first = materialize_update(
        unit(facts=("Bea works at Thales.",)),
        decision(),
        repository=repository,
        schema=SCHEMA,
        actor="test",
        now=NOW,
        request_id="delivery-replay",
        fact_ordinals=(0,),
    )
    writer = FakeWriter({"operations": [{"op": "APPEND", "text": "must not run"}]})
    second = materialize_update(
        unit(facts=("Bea works for Thales.",)),
        decision(),
        repository=repository,
        schema=SCHEMA,
        actor="test",
        now=NOW,
        writer=writer,
        request_id="delivery-replay",
        fact_ordinals=(0,),
    )

    assert first.operation is PersistenceOperation.UPDATED
    assert second.operation is PersistenceOperation.NO_CHANGE
    assert writer.requests == []
    assert calls == [1]
    assert repository.read_text("people/bea.md").count("Bea works at Thales.") == 1


def test_production_writer_payload_is_luna_medium_full_note_and_no_storage() -> None:
    """The runtime writer policy remains the selected single Phase 16.3 policy."""
    payload = build_openai_writer_payload(
        WriterRequest("person-bea", "person", "amend", ("Bea plays piano.",), "# Bea")
    )
    assert (WRITER_MODEL, WRITER_REASONING_EFFORT, WRITER_CONTEXT_MODE) == (
        "gpt-5.6-luna",
        "medium",
        "FULL_NOTE",
    )
    assert payload["model"] == WRITER_MODEL and payload["store"] is False
    assert payload["max_output_tokens"] == 1024
    assert payload["reasoning"] == {"effort": "medium"}
    assert "current_authoritative_markdown_body" in payload["input"][1]["content"]


def test_append_uses_full_note_context_and_one_persistence_call(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A02: an independent fact appends once while preserving existing Markdown."""
    writer = FakeWriter({"operations": [{"op": "APPEND", "text": "- Bea plays piano."}]})
    calls = count_persistence(monkeypatch, repository)

    result = materialize(repository, unit(facts=("Bea plays piano.",)), writer)

    assert result.operation is PersistenceOperation.UPDATED
    assert calls == [1]
    assert (
        writer.requests[0].current_body
        == "# Bea\n\n- Bea works at Airbus.\n- Bea lives in Toulouse.\n\nUnrelated *formatting*."
    )
    body = repository.read_text("people/bea.md")
    assert "Bea works at Airbus." in body and "Bea plays piano." in body


def test_remove_exact_existing_fact_without_writer_persists_once(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An exact whole-line removal uses the Core-bounded span without a provider decision."""
    writer = FakeWriter({"operations": [{"op": "NO_CHANGE"}]})
    calls = count_persistence(monkeypatch, repository)

    result = materialize(repository, unit(intent="remove", facts=("Bea works at Airbus.",)), writer)

    assert result.operation is PersistenceOperation.UPDATED
    assert writer.requests == []
    assert calls == [1]
    assert "Bea works at Airbus." not in repository.read_text("people/bea.md")


def test_request_context_removes_marked_fact_without_writer(repository: VaultRepository) -> None:
    """Use parser-derived atomic spans for explicit marked-fact removal and preserve neighbors."""
    existing = repository.read_text("people/bea.md")
    note = parse_note(existing)
    note.content = append_atomic_facts(
        "Legacy prose.", ("Bea works at Airbus.", "Bea plays piano."), "old", (0, 1), NOW
    )
    repository.replace_text("people/bea.md", serialize_note(note))
    removal = unit(intent="remove", facts=("Bea works at Airbus.",))
    result = materialize_update(
        removal,
        decision(),
        repository=repository,
        schema=SCHEMA,
        actor="test",
        now=NOW,
        request_id="remove-request",
        fact_ordinals=(3,),
    )
    body = parse_note(repository.read_text("people/bea.md")).content
    assert result.operation is PersistenceOperation.UPDATED
    assert (
        "Bea works at Airbus." not in body
        and "Bea plays piano." in body
        and "Legacy prose." in body
    )


def test_remove_legacy_fact_ignores_atomic_facts_created_earlier_in_same_request(
    repository: VaultRepository,
) -> None:
    """A same-request addition is not a selector candidate for removing legacy prose."""
    note = parse_note(repository.read_text("people/bea.md"))
    note.content = append_atomic_facts(
        "- Bea lives in Toulouse.\n",
        ("Bea lives in Paris.",),
        "correction-request",
        (1,),
        NOW,
    )
    repository.replace_text("people/bea.md", serialize_note(note))
    writer = FakeWriter({"operations": [{"op": "REMOVE", "old": "- Bea lives in Toulouse.\n"}]})

    result = materialize_update(
        unit(intent="remove", facts=("Bea no longer lives in Toulouse.",)),
        decision(),
        repository=repository,
        schema=SCHEMA,
        actor="test",
        now=NOW,
        writer=writer,
        request_id="correction-request",
        fact_ordinals=(0,),
    )

    body = parse_note(repository.read_text("people/bea.md")).content
    assert result.operation is PersistenceOperation.UPDATED
    assert len(writer.requests) == 1
    assert "Bea lives in Toulouse." not in body
    assert "Bea lives in Paris." in body
    assert "ordinal=1" in body


def test_remove_writer_cannot_delete_a_fact_created_by_the_same_request(
    repository: VaultRepository,
) -> None:
    """A bounded model result cannot erase a current-request atomic fact or persist partial edits."""
    note = parse_note(repository.read_text("people/bea.md"))
    note.content = append_atomic_facts(
        "Legacy statement.\n",
        ("Bea lives in Paris.",),
        "correction-request",
        (1,),
        NOW,
    )
    repository.replace_text("people/bea.md", serialize_note(note))
    before = repository.read_text("people/bea.md")
    marked_fact = (
        "# Added 25-08-2026\n"
        "- Bea lives in Paris.\n"
        "  <!-- odyssey:fact request=correction-request ordinal=1 -->"
    )
    writer = FakeWriter({"operations": [{"op": "REMOVE", "old": marked_fact}]})

    with pytest.raises(MaterializationError, match="changed a fact from the current request"):
        materialize_update(
            unit(intent="remove", facts=("Bea lives in Paris.",)),
            decision(),
            repository=repository,
            schema=SCHEMA,
            actor="test",
            now=NOW,
            writer=writer,
            request_id="correction-request",
            fact_ordinals=(0,),
        )

    assert repository.read_text("people/bea.md") == before


def test_ordered_remove_then_add_correction_preserves_plan_ordinal(
    repository: VaultRepository,
) -> None:
    """Compose correction as safe removal followed by append with its original ordinal."""
    note = parse_note(repository.read_text("people/bea.md"))
    note.content = append_atomic_facts(
        "Legacy prose.", ("Bea works at Airbus.", "Bea plays piano."), "old", (0, 1), NOW
    )
    repository.replace_text("people/bea.md", serialize_note(note))
    remove = unit(intent="remove", facts=("Bea works at Airbus.",))
    amend = unit(facts=("Bea works at Thales.",))
    materialize_update(
        remove,
        decision(),
        repository=repository,
        schema=SCHEMA,
        actor="test",
        now=NOW,
        request_id="correction-request",
        fact_ordinals=(0,),
    )
    materialize_update(
        amend,
        decision(),
        repository=repository,
        schema=SCHEMA,
        actor="test",
        now=NOW,
        request_id="correction-request",
        fact_ordinals=(1,),
    )
    body = repository.read_text("people/bea.md")
    assert "Bea works at Airbus." not in body
    assert "Bea works at Thales." in body and "ordinal=1" in body
    assert "Bea plays piano." in body and "Legacy prose." in body


@pytest.mark.parametrize(
    ("fact", "response", "present", "absent"),
    [
        (
            "Bea works at Thales.",
            {"operations": [{"op": "REPLACE", "old": "Airbus", "new": "Thales"}]},
            "Thales",
            "Airbus",
        ),
        (
            "Bea no longer lives in Toulouse.",
            {"operations": [{"op": "REMOVE", "old": "- Bea lives in Toulouse.\n"}]},
            "Unrelated",
            "Bea lives in Toulouse",
        ),
        (
            "Bea stopped piano.",
            {
                "operations": [
                    {
                        "op": "REPLACE",
                        "old": "Bea lives in Toulouse.",
                        "new": "Bea stopped playing piano.",
                    }
                ]
            },
            "stopped playing",
            "lives in Toulouse",
        ),
    ],
)
def test_replace_remove_and_negation_apply_exact_spans(
    repository: VaultRepository, fact: str, response: object, present: str, absent: str
) -> None:
    """A03-A05: replacements and removals preserve unrelated authoritative text."""
    result = materialize(repository, unit(facts=(fact,)), FakeWriter(response))
    body = repository.read_text("people/bea.md")
    assert result.operation is PersistenceOperation.UPDATED
    assert present in body and absent not in body
    assert "Unrelated *formatting*." in body


def test_replace_and_append_apply_once(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A06: multiple non-overlapping operations apply safely in one persistence call."""
    writer = FakeWriter(
        {
            "operations": [
                {"op": "REPLACE", "old": "Airbus", "new": "Thales"},
                {"op": "APPEND", "text": "- Bea plays piano."},
            ]
        }
    )
    calls = count_persistence(monkeypatch, repository)

    materialize(repository, unit(facts=("Bea works at Thales.", "Bea plays piano.")), writer)

    body = repository.read_text("people/bea.md")
    assert calls == [1]
    assert "Thales" in body and "plays piano" in body and "Airbus" not in body


def test_property_only_and_tag_only_updates_skip_writer(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A07-A08: generic properties and tags mutate without writer involvement."""
    schema = deepcopy(SCHEMA)
    next(item for item in schema["types"] if item["id"] == "person")["properties"] = [
        {
            "id": "origin",
            "value_type": "string",
            "required": False,
            "description": "Synthetic app-owned property for Core contract testing.",
        }
    ]
    calls = count_persistence(monkeypatch, repository)
    result = materialize(
        repository, unit(properties=(PropertyChange("origin", "set", "friend"),)), schema=schema
    )
    assert result.operation is PersistenceOperation.UPDATED and calls == [1]
    result = materialize(
        repository,
        unit(tags=(TagChange("add", "review"), TagChange("remove", "idea"))),
        schema=schema,
    )
    assert result.operation is PersistenceOperation.UPDATED and calls == [2]
    raw = repository.read_text("people/bea.md")
    assert 'origin: "friend"' in raw and 'tags: ["review"]' in raw


def test_cancel_after_blocked_writer_prevents_fact_and_property_mutation(
    repository: VaultRepository,
) -> None:
    """The cooperative check runs after the final IA writer and before canonical persistence."""

    class BlockingWriter:
        def __init__(self, entered: Event, release: Event) -> None:
            self.returned = False
            self.entered = entered
            self.release = release

        def write(self, request: object) -> object:
            self.entered.set()
            assert self.release.wait(5)
            self.returned = True
            return {
                "operations": [
                    {"op": "APPEND", "text": "A new supported fact.", "old": None, "new": None}
                ]
            }

    schema = deepcopy(SCHEMA)
    next(item for item in schema["types"] if item["id"] == "person")["properties"] = [
        {
            "id": "origin",
            "value_type": "string",
            "required": False,
            "description": "Synthetic property.",
        }
    ]
    before = repository.read_text("people/bea.md")
    entered, release, cancelled = Event(), Event(), Event()
    writer = BlockingWriter(entered, release)
    with ThreadPoolExecutor(max_workers=1) as pool:
        work = pool.submit(
            materialize_update,
            unit(
                facts=("A new supported fact.",),
                properties=(PropertyChange("origin", "set", "friend"),),
            ),
            decision(),
            repository=repository,
            schema=schema,
            actor="test",
            now=NOW,
            writer=writer,
            before_effect=lambda: not cancelled.is_set(),
        )
        assert entered.wait(5)
        cancelled.set()
        release.set()
        with pytest.raises(MaterializationError, match="cancelled before canonical mutation"):
            work.result(timeout=5)
    assert writer.returned is True
    assert repository.read_text("people/bea.md") == before


def test_cancel_after_blocked_fact_selector_prevents_atomic_removal(
    repository: VaultRepository,
) -> None:
    class BlockingSelector:
        def __init__(self, entered: Event, release: Event) -> None:
            self.called = False
            self.entered = entered
            self.release = release

        def select(self, note_id, description, candidates):
            self.called = True
            self.entered.set()
            assert self.release.wait(5)
            return {"outcome": "MATCH", "locator": candidates[0].locator}

    current = parse_note(repository.read_text("people/bea.md"))
    content = append_atomic_facts(
        current.content, ("Bea works at Airbus.",), "prior-request", (0,), NOW
    )
    update_entity(
        repository,
        SCHEMA,
        path="people/bea.md",
        expected_id="person-bea",
        expected_revision=current.metadata["revision"],
        set_metadata={},
        remove_metadata=(),
        content=content,
        actor="test",
        now=NOW,
    )
    before = repository.read_text("people/bea.md")
    entered, release, cancelled = Event(), Event(), Event()
    selector = BlockingSelector(entered, release)
    with ThreadPoolExecutor(max_workers=1) as pool:
        work = pool.submit(
            materialize_update,
            unit(intent="remove", facts=("employment fact",)),
            decision(),
            repository=repository,
            schema=SCHEMA,
            actor="test",
            now=NOW,
            request_id="remove-request",
            fact_selector=selector,
            before_effect=lambda: not cancelled.is_set(),
        )
        assert entered.wait(5)
        cancelled.set()
        release.set()
        with pytest.raises(MaterializationError, match="cancelled before canonical mutation"):
            work.result(timeout=5)
    assert selector.called is True
    assert repository.read_text("people/bea.md") == before


def test_note_array_member_mutations_preserve_other_ids(
    tmp_path: Path, repository: VaultRepository
) -> None:
    schema = deepcopy(SCHEMA)
    next(item for item in schema["types"] if item["id"] == "person")["properties"] = [
        {
            "id": "related",
            "value_type": "array[note]",
            "required": False,
            "description": "Related notes",
            "constraints": {"target_types": ["person"], "unique_items": True},
        }
    ]
    for identifier, name in (
        ("person-ada", "Ada"),
        ("person-grace", "Grace"),
        ("person-noa", "Noa"),
    ):
        create_entity(
            repository,
            schema,
            path=f"people/{name.lower()}.md",
            entity_id=identifier,
            metadata={"name": name, "type": "person"},
            content="",
            actor="test",
            now=NOW,
        )
    update_entity(
        repository,
        schema,
        path="people/bea.md",
        expected_id="person-bea",
        set_metadata={"related": ["person-ada"]},
        actor="test",
        now=NOW,
    )

    materialize(
        repository,
        unit(
            properties=(
                PropertyChange("related", "add_member", "person-grace"),
                PropertyChange("related", "add_member", "person-noa"),
            )
        ),
        schema=schema,
    )
    assert parse_note(repository.read_text("people/bea.md")).metadata["related"] == [
        "person-ada",
        "person-grace",
        "person-noa",
    ]
    materialize(
        repository,
        unit(
            properties=(
                PropertyChange("related", "remove_member", "person-ada"),
                PropertyChange("related", "remove_member", "person-grace"),
                PropertyChange("related", "remove_member", "person-noa"),
            )
        ),
        schema=schema,
    )
    assert parse_note(repository.read_text("people/bea.md")).metadata["related"] == []


def test_note_array_member_changes_conflict_with_replacement_atomically(
    repository: VaultRepository,
) -> None:
    schema = deepcopy(SCHEMA)
    next(item for item in schema["types"] if item["id"] == "person")["properties"] = [
        {
            "id": "related",
            "value_type": "array[note]",
            "required": False,
            "description": "Related people",
            "constraints": {"target_types": ["person"], "unique_items": True},
        }
    ]
    original = repository.read_text("people/bea.md")
    with pytest.raises(MaterializationError, match="Conflicting UPDATE property mutations"):
        materialize(
            repository,
            unit(
                properties=(
                    PropertyChange("related", "set", ["person-bea"]),
                    PropertyChange("related", "add_member", "person-bea"),
                )
            ),
            schema=schema,
        )
    assert repository.read_text("people/bea.md") == original


def test_create_note_array_member_sequence_preserves_explicit_empty_and_rejects_replacement_mix(
    repository: VaultRepository,
) -> None:
    schema = deepcopy(SCHEMA)
    next(item for item in schema["types"] if item["id"] == "person")["properties"] = [
        {
            "id": "related",
            "value_type": "array[note]",
            "required": False,
            "description": "Related people",
            "constraints": {"target_types": ["person"], "unique_items": True},
        }
    ]
    create_entity(
        repository,
        schema,
        path="people/ada.md",
        entity_id="person-ada",
        metadata={"name": "Ada", "type": "person"},
        content="",
        actor="test",
        now=NOW,
    )
    target = UnitTargetPreflight(
        unit_index=0,
        outcome=WriteTargetOutcome.CREATE,
        stable_id="person-cora",
        canonical_name="Cora",
        path="people/cora.md",
    )
    knowledge = KnowledgeUnit(
        SelectionCriteria("Cora", "Cora", "person", (), None),
        "record",
        (
            PropertyChange("related", "add_member", "person-bea"),
            PropertyChange("related", "add_member", "person-ada"),
            PropertyChange("related", "remove_member", "person-bea"),
            PropertyChange("related", "remove_member", "person-ada"),
        ),
        (),
        (),
        (),
    )
    created = materialize_create(
        knowledge,
        target,
        unit_index=0,
        repository=repository,
        schema=schema,
        actor="test",
        now=NOW,
    )
    created_note = parse_note(repository.read_text("people/cora.md"))
    assert created.operation is PersistenceOperation.CREATED
    assert created_note.metadata["related"] == []

    rejected = KnowledgeUnit(
        SelectionCriteria("Dora", "Dora", "person", (), None),
        "record",
        (
            PropertyChange("related", "set", ["person-ada"]),
            PropertyChange("related", "add_member", "person-ada"),
        ),
        (),
        (),
        (),
    )
    rejected_target = UnitTargetPreflight(
        unit_index=0,
        outcome=WriteTargetOutcome.CREATE,
        stable_id="person-dora",
        canonical_name="Dora",
        path="people/dora.md",
    )
    with pytest.raises(MaterializationError, match="Conflicting CREATE property mutations"):
        materialize_create(
            rejected,
            rejected_target,
            unit_index=0,
            repository=repository,
            schema=schema,
            actor="test",
            now=NOW,
        )
    assert "people/dora.md" not in repository.list_markdown_paths()


def test_fact_and_property_share_one_update_and_preserve_unrelated_metadata(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    update_entity(
        repository,
        TEST_SCHEMA,
        path="people/bea.md",
        expected_id="person-bea",
        expected_revision=1,
        set_metadata={"ciudad": "Toulouse", "profesion": "Designer"},
        actor="test",
        now=NOW,
    )
    calls = count_persistence(monkeypatch, repository)
    assertion = "Bea now lives in Nantes."
    writer = FakeWriter({"operations": [{"op": "APPEND", "text": "- " + assertion}]})
    materialize(
        repository,
        unit(
            intent="record",
            properties=(PropertyChange("ciudad", "set", "Nantes"),),
            facts=(assertion,),
        ),
        writer,
        schema=TEST_SCHEMA,
    )
    note = parse_note(repository.read_text("people/bea.md"))
    assert calls == [1]
    assert note.metadata["ciudad"] == "Nantes"
    assert note.metadata["profesion"] == "Designer"
    assert assertion in note.content and "Bea lives in Toulouse" in note.content


def test_update_tag_mutations_are_idempotent_and_revision_guarded(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Treat repeated tag adds and absent removes as deterministic no-ops."""
    update_entity(
        repository,
        SCHEMA,
        path="people/bea.md",
        expected_id="person-bea",
        set_metadata={"tags": ["review"]},
        actor="setup",
        now=NOW,
    )
    before = parse_note(repository.read_text("people/bea.md"))
    calls = count_persistence(monkeypatch, repository)
    add_result = materialize(repository, unit(tags=(TagChange("add", "review"),)))
    remove_result = materialize(repository, unit(tags=(TagChange("remove", "missing"),)))
    after = parse_note(repository.read_text("people/bea.md"))
    assert add_result.operation is PersistenceOperation.NO_CHANGE
    assert remove_result.operation is PersistenceOperation.NO_CHANGE
    assert calls == [0]
    assert after.metadata["revision"] == before.metadata["revision"]
    assert after.metadata["tags"] == ["review"]


def test_structured_and_free_text_commit_together(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A09: deterministic tags and writer changes commit together once."""
    calls = count_persistence(monkeypatch, repository)
    writer = FakeWriter({"operations": [{"op": "APPEND", "text": "- Bea plays piano."}]})

    materialize(
        repository,
        unit(
            tags=(TagChange("add", "review"),),
            facts=("Bea plays piano.",),
        ),
        writer,
    )

    raw = repository.read_text("people/bea.md")
    assert calls == [1] and 'tags: ["review"]' in raw and "plays piano" in raw


@pytest.mark.parametrize(
    "response",
    [
        {"operations": [{"op": "REPLACE", "old": "missing", "new": "new"}]},
        {
            "operations": [
                {"op": "REPLACE", "old": "Airbus", "new": "Thales"},
                {"op": "REMOVE", "old": "Airbus"},
            ]
        },
        {"operations": [{"op": "NO_CHANGE"}, {"op": "APPEND", "text": "x"}]},
        {"operations": [{"op": "APPEND", "old": None, "new": None, "text": None}]},
    ],
)
def test_invalid_writer_operations_fail_closed(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch, response: object
) -> None:
    """A10-A13: malformed, absent, conflicting, and ambiguous output persists nothing."""
    calls = count_persistence(monkeypatch, repository)
    before = repository.read_text("people/bea.md")
    with pytest.raises(WriterOutputError):
        materialize(repository, unit(facts=("new fact",)), FakeWriter(response))
    assert calls == [0] and repository.read_text("people/bea.md") == before


@pytest.mark.parametrize(
    ("intent", "operation"),
    [
        ("record", {"op": "REPLACE", "old": "Airbus", "new": "Thales"}),
        ("record", {"op": "REMOVE", "old": "Airbus"}),
        ("remove", {"op": "APPEND", "text": "- unrelated"}),
        ("remove", {"op": "REPLACE", "old": "Airbus", "new": "Thales"}),
    ],
)
def test_writer_operations_must_match_mutation_intent(
    repository: VaultRepository,
    monkeypatch: pytest.MonkeyPatch,
    intent: str,
    operation: dict[str, str],
) -> None:
    """Reject a bounded writer action that exceeds the authorized mutation intent."""
    calls = count_persistence(monkeypatch, repository)
    before = repository.read_text("people/bea.md")

    with pytest.raises(WriterOutputError, match="not allowed for this intent"):
        materialize(
            repository,
            unit(facts=("Bea's current assertion.",), intent=intent),
            FakeWriter({"operations": [operation]}),
        )

    assert calls == [0]
    assert repository.read_text("people/bea.md") == before


def test_writer_payload_keeps_record_and_amend_instructions_consistent() -> None:
    """The model sees the same per-intent operation boundary enforced by Core."""
    payload = build_openai_writer_payload(
        WriterRequest("person-bea", "person", "amend", ("Corrected fact.",), "Old fact.", "Bea")
    )
    instructions = payload["input"][0]["content"]
    user_context = json.loads(payload["input"][1]["content"])

    assert "For record intent, use only NO_CHANGE or APPEND" in instructions
    assert "For amend intent, use APPEND for a new assertion" in instructions
    assert "REMOVE only when the supplied correction explicitly negates" in instructions
    assert "for remove, the supplied content is absent" in instructions
    assert (
        "When remove intent supplies content that is present, REMOVE its exact span" in instructions
    )
    assert "For remove intent, use only NO_CHANGE or REMOVE" in instructions
    assert "canonical subject" in instructions
    assert user_context["canonical_note_name"] == "Bea"


def test_remove_writer_gets_note_subject_when_body_uses_implicit_subject(
    repository: VaultRepository,
) -> None:
    """A note's canonical name is context when its body omits the assertion subject."""
    path = "people/bea.md"
    current = parse_note(repository.read_text(path))
    body = "# Acuerdo Lirio\n\nEstá en [[places/taller-sur|Taller Sur]].\n\nNota distinta."
    update_entity(
        repository,
        SCHEMA,
        path=path,
        expected_id="person-bea",
        expected_revision=current.metadata["revision"],
        set_metadata={"name": "Acuerdo Lirio"},
        remove_metadata=(),
        content=body,
        actor="fixture",
        now=NOW,
    )
    writer = FakeWriter(
        {"operations": [{"op": "REMOVE", "old": "Está en [[places/taller-sur|Taller Sur]]."}]}
    )

    result = materialize(
        repository,
        unit(facts=("Acuerdo Lirio está en Taller Sur.",), intent="remove"),
        writer,
    )

    assert result.operation is PersistenceOperation.UPDATED
    assert writer.requests[0].note_name == "Acuerdo Lirio"
    payload_context = json.loads(
        build_openai_writer_payload(writer.requests[0])["input"][1]["content"]
    )
    assert payload_context["canonical_note_name"] == "Acuerdo Lirio"
    after = repository.read_text(path)
    assert "Está en [[places/taller-sur|Taller Sur]]." not in after
    assert "Nota distinta." in after


def test_provider_failure_persists_nothing(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A12: provider failures leave both structure and body untouched."""
    calls = count_persistence(monkeypatch, repository)
    before = repository.read_text("people/bea.md")
    with pytest.raises(WriterProviderError):
        materialize(
            repository,
            unit(
                tags=(TagChange("add", "review"),),
                facts=("new fact",),
            ),
            FakeWriter(WriterProviderError("offline")),
        )
    assert calls == [0] and repository.read_text("people/bea.md") == before


def test_structured_schema_failure_persists_nothing(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Invalid deterministic structure fails before the one persistence operation."""
    calls = count_persistence(monkeypatch, repository)
    before = repository.read_text("people/bea.md")
    with pytest.raises(ValueError):
        materialize(
            repository, unit(properties=(PropertyChange("birth_date", "set", "not-a-date"),))
        )
    assert calls == [0] and repository.read_text("people/bea.md") == before


def test_writer_no_change_and_unrelated_formatting_are_preserved(
    repository: VaultRepository,
) -> None:
    """A14: a valid no-change leaves unrelated Markdown byte-for-byte unchanged."""
    before = repository.read_text("people/bea.md")
    result = materialize(
        repository,
        unit(facts=("Bea is a person.",)),
        FakeWriter({"operations": [{"op": "NO_CHANGE"}]}),
    )
    assert result.operation is PersistenceOperation.NO_CHANGE
    assert repository.read_text("people/bea.md") == before


def test_remove_exact_legacy_line_with_wikilink_label_without_writer(
    repository: VaultRepository,
) -> None:
    """An explicit removal can safely match one exact legacy line by visible link label."""
    path = "people/bea.md"
    current = parse_note(repository.read_text(path))
    body = "# Bea\n\nBea lives in [[places/toulouse|Toulouse]].\n\nKeep this unrelated note."
    update_entity(
        repository,
        SCHEMA,
        path=path,
        expected_id="person-bea",
        expected_revision=current.metadata["revision"],
        set_metadata={},
        remove_metadata=(),
        content=body,
        actor="fixture",
        now=NOW,
    )

    before = repository.read_text(path)
    writer = FakeWriter({"operations": [{"op": "NO_CHANGE"}]})
    result = materialize(
        repository,
        unit(facts=("Bea lives in Toulouse.",), intent="remove"),
        writer=writer,
        request_id="correction-request",
    )
    after = repository.read_text(path)

    assert result.operation is PersistenceOperation.UPDATED
    assert "Bea lives in [[places/toulouse|Toulouse]]." not in after
    assert "Keep this unrelated note." in after
    assert before != after
    assert writer.requests == []
    assert result.operation is not PersistenceOperation.NO_CHANGE


def test_remove_ambiguous_legacy_lines_fails_closed(repository: VaultRepository) -> None:
    """Never choose between repeated legacy assertions by deleting more than one."""
    path = "people/bea.md"
    current = parse_note(repository.read_text(path))
    body = "# Bea\n\nBea lives in Toulouse.\n\nBea lives in Toulouse."
    update_entity(
        repository,
        SCHEMA,
        path=path,
        expected_id="person-bea",
        expected_revision=current.metadata["revision"],
        set_metadata={},
        remove_metadata=(),
        content=body,
        actor="fixture",
        now=NOW,
    )
    before = repository.read_text(path)

    with pytest.raises(MaterializationError, match="removal is ambiguous"):
        materialize(
            repository,
            unit(facts=("Bea lives in Toulouse.",), intent="remove"),
            request_id="correction-request",
        )

    assert repository.read_text(path) == before


def test_remove_no_change_is_rejected_while_visible_content_remains(
    repository: VaultRepository,
) -> None:
    """A bounded writer cannot acknowledge an explicit removal while its text remains."""
    path = "people/bea.md"
    current = parse_note(repository.read_text(path))
    body = "# Bea\n\nHistory: Bea lives in Toulouse. Keep the rest of this sentence."
    update_entity(
        repository,
        SCHEMA,
        path=path,
        expected_id="person-bea",
        expected_revision=current.metadata["revision"],
        set_metadata={},
        remove_metadata=(),
        content=body,
        actor="fixture",
        now=NOW,
    )
    before = repository.read_text(path)
    writer = FakeWriter({"operations": [{"op": "NO_CHANGE"}]})

    with pytest.raises(WriterOutputError, match="requested removal remains"):
        materialize(
            repository,
            unit(facts=("Bea lives in Toulouse.",), intent="remove"),
            writer=writer,
            request_id="correction-request",
        )

    assert len(writer.requests) == 1
    assert repository.read_text(path) == before


def test_changed_target_revision_fails_closed_before_materializer_persistence(
    repository: VaultRepository,
) -> None:
    """A changed authoritative revision after loading prevents the planned update."""

    class StaleWriter:
        """Simulate an independent valid update while the writer is deciding."""

        def write(self, request: object) -> object:
            """Advance the fixture revision before returning an otherwise valid operation."""
            update_entity(
                repository,
                SCHEMA,
                path="people/bea.md",
                expected_id="person-bea",
                set_metadata={"tags": ["colleague"]},
                actor="other-writer",
                now="2026-08-25T10:30:00+02:00",
            )
            return {"operations": [{"op": "APPEND", "text": "- Bea plays piano."}]}

    with pytest.raises(EntityRevisionMismatchError):
        materialize(repository, unit(facts=("Bea plays piano.",)), StaleWriter())
    raw = repository.read_text("people/bea.md")
    assert 'tags: ["colleague"]' in raw and "plays piano" not in raw


def test_non_update_decision_is_rejected(repository: VaultRepository) -> None:
    """UPDATE-only materialization never allocates or creates an entity."""
    with pytest.raises(MaterializationError):
        materialize_update(
            unit(),
            WriteTargetDecision(WriteTargetOutcome.CREATE, target_type="person"),
            repository=repository,
            schema=SCHEMA,
            actor="test",
            now=NOW,
        )


def test_update_with_references_without_rendered_facts_fails_closed(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Raw marker facts cannot reach the writer without an explicit renderer result."""
    calls = count_persistence(monkeypatch, repository)
    writer = FakeWriter({"operations": [{"op": "APPEND", "text": "must not run"}]})

    with pytest.raises(MaterializationError, match="rendered_facts"):
        materialize(
            repository,
            unit(
                facts=("Bea works with {{ref:0}}.",),
                references=(KnowledgeReference(1, "colleague", "Ada"),),
            ),
            writer,
        )

    assert writer.requests == []
    assert calls == [0]


def test_update_passes_rendered_reference_facts_to_writer(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Prepared Core links reach the writer and are persisted in one bounded update."""
    calls = count_persistence(monkeypatch, repository)
    link = "[[products/Leche Pascual - id|Leche Pascual]]"
    writer = FakeWriter({"operations": [{"op": "APPEND", "text": f"- Bea buys {link}."}]})

    result = materialize(
        repository,
        unit(
            facts=("Bea buys {{ref:0}}.",),
            references=(KnowledgeReference(1, "product", "Leche Pascual"),),
        ),
        writer,
        rendered_facts=(f"Bea buys {link}.",),
    )

    assert result.operation is PersistenceOperation.UPDATED
    assert writer.requests[0].facts == (f"Bea buys {link}.",)
    assert link in repository.read_text("people/bea.md")
    assert calls == [1]


@pytest.mark.parametrize(
    "response",
    [
        {"operations": [{"op": "APPEND", "text": "- Bea buys milk."}]},
        {"operations": [{"op": "APPEND", "text": "- Bea buys [[other/id|Milk]]."}]},
    ],
)
def test_writer_cannot_drop_or_invent_bound_wikilinks(
    repository: VaultRepository, response: object
) -> None:
    """Reject output that drops a required link or introduces an unrelated link."""
    link = "[[products/Leche Pascual - id|Leche Pascual]]"
    with pytest.raises(WriterOutputError, match="wikilink"):
        materialize(
            repository,
            unit(
                facts=("Bea buys {{ref:0}}.",),
                references=(KnowledgeReference(1, "product", "Leche Pascual"),),
            ),
            FakeWriter(response),
            rendered_facts=(f"Bea buys {link}.",),
        )


def test_delete_intent_is_rejected_without_persistence(
    repository: VaultRepository, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whole-note delete remains explicitly unsupported rather than becoming NO_CHANGE."""
    calls = count_persistence(monkeypatch, repository)
    before = repository.read_text("people/bea.md")

    with pytest.raises(MaterializationError, match="delete materialization is not implemented"):
        materialize(repository, unit(intent="delete"))

    assert calls == [0]
    assert repository.read_text("people/bea.md") == before


def test_atomic_update_does_not_materialize_capture_day(repository: VaultRepository) -> None:
    """Capture metadata alone does not create an event Calendar Day."""
    result = materialize_update(
        unit(facts=("Bea started a new project.",)),
        decision(),
        repository=repository,
        schema=SCHEMA,
        actor="phase16-test",
        now="2026-08-25T11:00:00+02:00",
        request_id="capture-day",
        fact_ordinals=(0,),
    )

    assert result.operation is PersistenceOperation.UPDATED
    source = parse_note(repository.read_text("people/bea.md"))
    assert "# Added 25-08-2026" in source.content
    assert "calendar/days/2026-08-25.md" not in repository.list_markdown_paths()


def test_malformed_reserved_calendar_link_fails_before_source_persistence(
    repository: VaultRepository,
) -> None:
    """Never commit a source fact or partial Day when its reserved Calendar target is invalid."""
    before = repository.read_text("people/bea.md")

    with pytest.raises(MaterializationError, match="Calendar Day link materialization failed"):
        materialize_update(
            unit(facts=("Meet on [[calendar/days/2026-02-30|bad date]].",)),
            decision(),
            repository=repository,
            schema=SCHEMA,
            actor="phase16-test",
            now="2026-08-25T11:00:00+02:00",
            request_id="bad-calendar-link",
            fact_ordinals=(0,),
        )

    assert repository.read_text("people/bea.md") == before
    assert not (repository.root / "calendar").exists()
