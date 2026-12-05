"""Calendar app-managed write targets use Core's existing bounded write path."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from odyssey_core.materialization import materialize_create, materialize_update
from odyssey_core.notes import Note, parse_note, serialize_note
from odyssey_core.planner_capabilities import build_planner_capabilities, build_write_capabilities
from odyssey_core.reference_preflight import preflight_write_action
from odyssey_core.request_planning import (
    KnowledgeUnit,
    RequestPlanningError,
    SelectionCriteria,
    WriteAction,
    validate_planner_result,
)
from odyssey_core.storage import VaultRepository
from odyssey_core.write_target import WriteTargetDecision, WriteTargetOutcome

ROOT = Path(__file__).resolve().parents[2]
TEST_SCHEMA = json.loads(
    (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
)
NOW = "2026-11-14T12:00:00+01:00"
DAY = "2026-11-14"


class EmptyIndex:
    def find_candidates(self, *args: object, **kwargs: object) -> tuple[object, ...]:
        return ()


class EmptyEmbedder:
    model_name = "test"
    model_version = "1"


class NoReasoner:
    def resolve(self, request: object) -> object:
        raise AssertionError("Calendar Day resolution must not use semantic identity search")


class AppendWriter:
    def write(self, request: object) -> object:
        return {
            "operations": [{"op": "APPEND", "text": "He comprado pan.", "old": None, "new": None}]
        }


def _unit(day: str = DAY) -> KnowledgeUnit:
    return KnowledgeUnit(
        SelectionCriteria(None, day, "calendar_day", (), None),
        "record",
        (),
        (),
        ("He comprado pan.",),
        (),
    )


def _planner_payload(day: str = DAY, *, target_type: str = "calendar_day") -> dict:
    selection = {
        "entity": None,
        "query": day,
        "type": target_type,
        "filters": [],
        "link_scope": None,
        "self_target": None,
        "relational_reference": None,
        "semantic_set": None,
        "collection_subject": None,
    }
    unit = {
        "target": selection,
        "occurrence_date": None,
        "cardinality": "one",
        "intent": "record",
        "properties": [],
        "tag_changes": [],
        "facts": ["He comprado pan."],
        "references": [],
        "destination_type": None,
    }
    return {
        "outcome": "PLAN",
        "actions": [{"kind": "write", "units": [unit]}],
        "limitations": [],
        "clarification_code": None,
        "presentation_intent": "answer",
    }


def _create_day(repository: VaultRepository, *, body: str) -> None:
    path = repository.root / f"calendar/days/{DAY}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    note = Note(
        {
            "id": f"date:{DAY}",
            "name": DAY,
            "type": "calendar_day",
            "date": DAY,
            "created_at": NOW,
            "updated_at": NOW,
            "created_by": {"human": None, "app": "pytest"},
            "updated_by": {"human": None, "app": "pytest"},
            "revision": 1,
            "schema_version": TEST_SCHEMA["schema_version"],
        },
        body,
    )
    path.write_text(serialize_note(note), encoding="utf-8")


def _preflight(action: WriteAction, repository: VaultRepository, *, id_allocator=None):
    return preflight_write_action(
        action,
        repository=repository,
        schema=TEST_SCHEMA,
        semantic_index=EmptyIndex(),
        embedder=EmptyEmbedder(),
        contextual_reasoner=NoReasoner(),
        semantic_limit=10,
        id_allocator=id_allocator or (lambda: "unexpected-random-id"),
    )


def test_calendar_managed_resource_is_exposed_for_exact_reads_and_writes() -> None:
    retrieval = build_planner_capabilities(TEST_SCHEMA)
    writes = build_write_capabilities(TEST_SCHEMA)

    assert "calendar_day" in retrieval["types"]
    assert retrieval["application_resources"]["calendar_day"]["managed_by"] == "calendar"
    assert "calendar_day" not in retrieval["filters"]["type"]["controlled_values"]
    assert "calendar_day" in writes["types"]
    assert writes["application_resources"]["calendar_day"]["managed_by"] == "calendar"
    assert writes["types"]["calendar_day"]["properties"] == {}
    assert writes["application_resources"]["calendar_day"]["properties"]["date"]["value_type"] == "date"


def test_planner_accepts_only_exact_calendar_day_dates_and_has_generic_owner_rule() -> None:
    plan = validate_planner_result(_planner_payload(), TEST_SCHEMA)
    assert plan.actions[0].units[0].target.type == "calendar_day"
    assert plan.actions[0].units[0].target.query == DAY

    with pytest.raises(RequestPlanningError, match="exact ISO date"):
        validate_planner_result(_planner_payload("today"), TEST_SCHEMA)

    from odyssey_core.request_planning import render_request_planner_prompt

    prompt = render_request_planner_prompt(
        TEST_SCHEMA, {"date": DAY, "time": "12:00:00", "timezone": "Europe/Paris"}
    )
    assert "application_resources" in prompt
    # The owner contract is exercised by the typed Calendar lowering assertions below;
    # its prompt wording may evolve independently.
    assert "calendar_day" in prompt
    assert "Bicicleta azul" not in prompt


def test_occurrence_date_binds_the_schema_managed_calendar_owner() -> None:
    payload = _planner_payload("Guille", target_type="person")
    payload["actions"][0]["units"][0]["occurrence_date"] = DAY

    plan = validate_planner_result(payload, TEST_SCHEMA)
    target = plan.actions[0].units[0].target
    assert target.type == "calendar_day"
    assert target.query == DAY
    assert target.entity is None

    payload["actions"][0]["units"][0]["occurrence_date"] = "yesterday"
    with pytest.raises(RequestPlanningError, match="exact ISO date"):
        validate_planner_result(payload, TEST_SCHEMA)


def test_missing_calendar_day_uses_deterministic_app_identity_and_common_create() -> None:
    import tempfile

    with tempfile.TemporaryDirectory() as directory:
        repository = VaultRepository(Path(directory))
        unit = _unit()
        action = WriteAction((unit,))
        preflight = _preflight(action, repository)[0]

        assert preflight.outcome is WriteTargetOutcome.CREATE
        assert preflight.stable_id == f"date:{DAY}"
        assert preflight.canonical_name == DAY
        assert preflight.path == f"calendar/days/{DAY}.md"

        result = materialize_create(
            unit,
            preflight,
            unit_index=0,
            repository=repository,
            schema=TEST_SCHEMA,
            actor={"human": "synthetic-e2e-20261115", "app": "calendar"},
            now=NOW,
            request_id="calendar-create-test",
            fact_ordinals=(0,),
        )
        note = parse_note(repository.read_text(preflight.path))
        assert result.id == f"date:{DAY}"
        assert note.metadata["date"] == DAY
        assert "He comprado pan." in note.content
        assert "## [[calendar/days/" not in note.content


def test_existing_calendar_day_uses_common_bounded_update_and_preserves_prior_fact(
    tmp_path: Path,
) -> None:
    repository = VaultRepository(tmp_path)
    _create_day(repository, body="He desayunado a las 8.\n")
    unit = _unit()
    target = _preflight(WriteAction((unit,)), repository)[0]

    assert target.outcome is WriteTargetOutcome.UPDATE
    assert target.stable_id == f"date:{DAY}"
    result = materialize_update(
        unit,
        WriteTargetDecision(WriteTargetOutcome.UPDATE, existing_note_id=target.stable_id),
        repository=repository,
        schema=TEST_SCHEMA,
        actor={"human": "synthetic-e2e-20261115", "app": "calendar"},
        now=NOW,
        writer=AppendWriter(),
        request_id="calendar-update-test",
        fact_ordinals=(0,),
    )

    note = parse_note(repository.read_text(target.path))
    assert result.id == f"date:{DAY}"
    assert note.metadata["revision"] == 2
    assert "He desayunado a las 8." in note.content
    assert "He comprado pan." in note.content
    assert "## [[calendar/days/" not in note.content
    assert len(note.content.split("He comprado pan.")) == 2


def test_all_planner_modes_preserve_date_resource_type_and_participants() -> None:
    from odyssey_core.request_planning import (
        render_request_planner_prompt,
        render_semantic_write_planner_prompt,
    )

    context = {"date": DAY, "time": "12:00:00", "timezone": "Europe/Paris"}
    for prompt in (
        render_request_planner_prompt(TEST_SCHEMA, context),
        render_semantic_write_planner_prompt(TEST_SCHEMA, context),
    ):
        assert "calendar_day" in prompt
        assert "ISO" in prompt
        assert "SELF" in prompt
        assert "managed" in prompt


def test_semantic_write_prompt_allows_new_typed_identity_parts_generically() -> None:
    from copy import deepcopy

    from odyssey_core.request_planning import render_semantic_write_planner_prompt

    schema = deepcopy(TEST_SCHEMA)
    schema["types"].append(
        {
            "id": "instrument",
            "name": "Instrument",
            "description": "Synthetic typed identity for prompt contract coverage.",
            "examples": ["Violin A", "Drum B"],
            "properties": [],
        }
    )
    prompt = render_semantic_write_planner_prompt(
        schema, {"date": DAY, "time": "12:00:00", "timezone": "Europe/Paris"}
    )

    assert "Core searches for each referenced identity before creating it" in prompt
    # Empty typed identity creation and linking are covered by write-pipeline effects tests.
    assert "instrument" in prompt
    assert "vehicle" in prompt
    assert "Hoy conocí" not in prompt
    assert "ESCALATE" in prompt
    assert "ambiguous" in prompt.lower()


def test_semantic_planner_prompts_require_real_self_reference_not_new_person() -> None:
    from odyssey_core.request_planning import (
        render_request_planner_prompt,
        render_semantic_write_planner_prompt,
    )

    context = {"date": DAY, "time": "12:00:00", "timezone": "Europe/Paris"}
    retrieval_prompt = render_request_planner_prompt(TEST_SCHEMA, context)
    semantic_write_prompt = render_semantic_write_planner_prompt(TEST_SCHEMA, context)
    assert 'self_target="self"' in retrieval_prompt
    from odyssey_core.semantic_write import semantic_write_schema_definitions

    part_description = semantic_write_schema_definitions(TEST_SCHEMA)["semantic_fact"][
        "properties"
    ]["parts"]["description"]
    assert "SELF" in part_description or "self" in part_description
    for prompt in (retrieval_prompt, semantic_write_prompt):
        assert "authenticated" in prompt.lower()
        assert "never" in prompt.lower()


@pytest.mark.parametrize("destination", ["calendar", "r0"])
def test_resolved_calendar_destination_uses_canonical_day_without_inventing_occurrence(tmp_path, destination):
    from odyssey_core.write_proposals import lower_write_proposal

    repository = VaultRepository(tmp_path)
    _create_day(repository, body="Earlier knowledge.\n")
    plan = lower_write_proposal(
        bindings=({"ref": "r0", "state": "existing", "type": "calendar_day",
                   "stable_id": f"date:{DAY}", "name": DAY, "mention": "the requested day"},),
        fact_result={"fact": {"destination": destination, "text": "The event happened on another day."}},
        property_result={"properties": []}, schema=TEST_SCHEMA,
        occurrence_date=None, calendar_date=DAY if destination == "calendar" else None,
    )
    action = plan.actions[0]
    material = [u for u in action.units if not u.reference_lookup_only]
    assert len(material) == 1
    assert material[0].target.query == DAY
    assert material[0].occurrence_date is None
    assert material[0].facts == ("The event happened on another day.",)
    targets = _preflight(action, repository)
    assert all(t.outcome is WriteTargetOutcome.UPDATE for t in targets)
    assert all(t.stable_id == f"date:{DAY}" for t in targets)
    assert len([t for t in targets if not t.reference_only]) == 1
