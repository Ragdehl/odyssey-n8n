"""A list of notes that names notes created by the same write (found 22/12/2026, fixed 22/12).

Live test of the agent handoff: Hefesto's simulation of «El sábado voy al concierto con Marta y
Luis» with a proposed ``event.attendees`` (array[note]) rolled the whole write back
(``ATOMIC_WRITE_ROLLED_BACK``). ``lower_write_proposal`` keeps a ``set`` of the existing members
plus one ``add_member`` target per new note; ``_bind_property_targets`` appended those after the
``set``; the materializer refuses a whole value and member changes on one field. Since 71cadffc.

The members now join the ``set`` they belong to. Consequences checked through the real Core
application boundary: notes, stable-ID values, schema validation and atomic rollback.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import odyssey_core.application as application
from odyssey_core.notes import parse_note
from odyssey_core.write_proposals import lower_write_proposal
from tests.core.test_relational_application import domain_markdown_paths, run, write_note

ROOT = Path(__file__).parents[2]


@pytest.fixture
def schema() -> dict[str, Any]:
    """The synthetic test schema plus a list of people on projects, as Hefesto proposed."""
    document = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    project = next(item for item in document["types"] if item["id"] == "project")
    project["properties"].append(
        {
            "id": "members",
            "value_type": "array[note]",
            "required": False,
            "filterable": True,
            "description": "People taking part in the project.",
            "constraints": {"target_types": ["person"], "unique_items": True},
        }
    )
    return document


def _new(ref: str, name: str, note_type: str = "person") -> dict[str, Any]:
    return {"ref": ref, "state": "new", "type": note_type, "mention": name, "name": name}


def _existing(ref: str, name: str, stable_id: str, note_type: str = "person") -> dict[str, Any]:
    return {
        "ref": ref,
        "state": "existing",
        "type": note_type,
        "mention": name,
        "name": name,
        "stable_id": stable_id,
    }


def _notes(vault: Path) -> dict[str, Any]:
    return {
        note.metadata["name"]: note
        for note in (parse_note(path.read_text()) for path in domain_markdown_paths(vault))
    }


def _write(vault: Path, schema: dict, bindings: tuple, value: list[str], destination="r0"):
    plan = lower_write_proposal(
        bindings=bindings,
        fact_result={"fact": {"destination": destination, "text": "Kickoff with the team."}},
        property_result={
            "properties": [{"target_ref": "r0", "field": "members", "op": "set", "value": value}]
        },
        schema=schema,
        occurrence_date=None,
    )
    return run(vault, schema, plan)


def test_a_new_note_lists_only_people_created_by_the_same_write(tmp_path, schema) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    bindings = (_new("r0", "Apollo", "project"), _new("r1", "Marta"), _new("r2", "Luis"))
    result = _write(vault, schema, bindings, ["r1", "r2"])
    assert result.status is application.ApplicationStatus.COMPLETED, result.action_results
    notes = _notes(vault)
    assert set(notes) == {"Apollo", "Marta", "Luis"}
    assert notes["Apollo"].metadata["members"] == [
        notes["Marta"].metadata["id"],
        notes["Luis"].metadata["id"],
    ]


def test_a_new_note_lists_existing_and_new_people(tmp_path, schema) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/aina.md", "aina", "Aina", "")
    bindings = (
        _new("r0", "Apollo", "project"),
        _new("r1", "Marta"),
        _existing("r2", "Aina", "aina"),
    )
    result = _write(vault, schema, bindings, ["r1", "r2"])
    assert result.status is application.ApplicationStatus.COMPLETED, result.action_results
    notes = _notes(vault)
    # Existing members keep their place first; members created by the write follow.
    assert notes["Apollo"].metadata["members"] == ["aina", notes["Marta"].metadata["id"]]


def test_an_existing_note_replaces_its_list_with_existing_and_new_people(tmp_path, schema) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/aina.md", "aina", "Aina", "")
    write_note(vault, "people/lluc.md", "lluc", "Lluc", "")
    write_note(
        vault,
        "projects/apollo.md",
        "apollo",
        "Apollo",
        "",
        note_type="project",
        properties={"members": ["lluc"]},
    )
    bindings = (
        _existing("r0", "Apollo", "apollo", "project"),
        _new("r1", "Marta"),
        _existing("r2", "Aina", "aina"),
    )
    result = _write(vault, schema, bindings, ["r2", "r1"])
    assert result.status is application.ApplicationStatus.COMPLETED, result.action_results
    notes = _notes(vault)
    assert notes["Apollo"].metadata["members"] == ["aina", notes["Marta"].metadata["id"]]


def test_a_new_member_added_to_an_existing_list_keeps_the_others(tmp_path, schema) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/lluc.md", "lluc", "Lluc", "")
    write_note(
        vault,
        "projects/apollo.md",
        "apollo",
        "Apollo",
        "",
        note_type="project",
        properties={"members": ["lluc"]},
    )
    plan = lower_write_proposal(
        bindings=(_existing("r0", "Apollo", "apollo", "project"), _new("r1", "Marta")),
        fact_result={"fact": {"destination": "r0", "text": "Marta joined."}},
        property_result={
            "properties": [
                {"target_ref": "r0", "field": "members", "op": "add_member", "value": "r1"}
            ]
        },
        schema=schema,
        occurrence_date=None,
    )
    result = run(vault, schema, plan)
    assert result.status is application.ApplicationStatus.COMPLETED, result.action_results
    notes = _notes(vault)
    assert notes["Apollo"].metadata["members"] == ["lluc", notes["Marta"].metadata["id"]]


def test_a_member_of_a_type_the_list_does_not_accept_is_left_out(tmp_path, schema) -> None:
    """Schema constraints still apply: the place is not listed and the limitation is reported."""
    vault = tmp_path / "vault"
    vault.mkdir()
    bindings = (_new("r0", "Apollo", "project"), _new("r1", "Marta"), _new("r2", "Lake", "place"))
    result = _write(vault, schema, bindings, ["r1", "r2"])
    assert "optional_property_not_applied" in result.limitations
    notes = _notes(vault)
    assert notes["Apollo"].metadata.get("members", []) in ([], [notes["Marta"].metadata["id"]])


# F3, found live after the F1 fix (Hefesto simulations «Ana y Max vienen a mi cena»): a new
# member's fact links the new note that lists it, so each creation waited for the other
# (CYCLIC_CREATE_DEPENDENCY) and nothing was written. Fixed 22/12: inside the atomic write the
# link edges of a create cycle stop ordering it; a property naming a note created later is applied
# to the created note once that note exists, in the same transaction.


def _cycle_plan(schema, bindings, facts, members, extra_properties=()):
    first, *rest = facts
    return lower_write_proposal(
        bindings=bindings,
        fact_result={"fact": first},
        additional_fact_results=tuple({"fact": fact} for fact in rest),
        property_result={
            "properties": [
                {"target_ref": "r0", "field": "members", "op": "set", "value": members},
                *extra_properties,
            ]
        },
        schema=schema,
        occurrence_date=None,
    )


def _links(note) -> str:
    return note.content


def test_a_new_member_whose_fact_links_the_new_note(tmp_path, schema) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    plan = _cycle_plan(
        schema,
        (_new("r0", "Apollo", "project"), _new("r1", "Marta")),
        [{"destination": "r1", "text": "Marta joins {r0|Apollo}."}],
        ["r1"],
    )
    result = run(vault, schema, plan)
    assert result.status is application.ApplicationStatus.COMPLETED, result.action_results
    notes = _notes(vault)
    apollo, marta = notes["Apollo"], notes["Marta"]
    assert apollo.metadata["members"] == [marta.metadata["id"]]
    assert "|Apollo]]" in _links(marta) and apollo.metadata["id"] in _links(marta)


def test_several_new_members_whose_facts_link_the_new_note(tmp_path, schema) -> None:
    vault = tmp_path / "vault"
    vault.mkdir()
    write_note(vault, "people/aina.md", "aina", "Aina", "")
    plan = _cycle_plan(
        schema,
        (
            _new("r0", "Apollo", "project"),
            _new("r1", "Marta"),
            _new("r2", "Luis"),
            _existing("r3", "Aina", "aina"),
        ),
        [
            {"destination": "r1", "text": "Marta joins {r0|Apollo}."},
            {"destination": "r2", "text": "Luis joins {r0|Apollo}."},
        ],
        ["r1", "r3", "r2"],
    )
    result = run(vault, schema, plan)
    assert result.status is application.ApplicationStatus.COMPLETED, result.action_results
    notes = _notes(vault)
    assert set(notes) == {"Apollo", "Marta", "Luis", "Aina"}
    members = notes["Apollo"].metadata["members"]
    assert sorted(members) == sorted(
        ["aina", notes["Marta"].metadata["id"], notes["Luis"].metadata["id"]]
    )
    assert len(members) == 3
    for name in ("Marta", "Luis"):
        assert notes["Apollo"].metadata["id"] in _links(notes[name])
    assert "Apollo" not in _links(notes["Aina"])


def test_a_cycle_through_three_new_notes(tmp_path, schema) -> None:
    """Apollo lists Marta; Marta's fact links Luis; Luis's fact links Apollo."""
    vault = tmp_path / "vault"
    vault.mkdir()
    plan = _cycle_plan(
        schema,
        (_new("r0", "Apollo", "project"), _new("r1", "Marta"), _new("r2", "Luis")),
        [
            {"destination": "r1", "text": "Marta works with {r2|Luis}."},
            {"destination": "r2", "text": "Luis leads {r0|Apollo}."},
        ],
        ["r1"],
    )
    result = run(vault, schema, plan)
    assert result.status is application.ApplicationStatus.COMPLETED, result.action_results
    notes = _notes(vault)
    assert notes["Apollo"].metadata["members"] == [notes["Marta"].metadata["id"]]
    assert notes["Luis"].metadata["id"] in _links(notes["Marta"])
    assert notes["Apollo"].metadata["id"] in _links(notes["Luis"])


def test_a_failed_postponed_link_writes_nothing(tmp_path, schema, monkeypatch) -> None:
    """The link applied at the end fails: the atomic write rolls back every created note."""
    vault = tmp_path / "vault"
    vault.mkdir()
    real_update = application.materialize_update

    def failing_update(unit, *args, **kwargs):
        if unit.intent == "amend" and not unit.facts:
            raise RuntimeError("synthetic link failure")
        return real_update(unit, *args, **kwargs)

    monkeypatch.setattr(application, "materialize_update", failing_update)
    plan = _cycle_plan(
        schema,
        (_new("r0", "Apollo", "project"), _new("r1", "Marta")),
        [{"destination": "r1", "text": "Marta joins {r0|Apollo}."}],
        ["r1"],
    )
    result = run(vault, schema, plan)
    assert result.status is not application.ApplicationStatus.COMPLETED
    assert domain_markdown_paths(vault) == []


def test_without_an_atomic_write_a_cycle_is_still_deferred(tmp_path, schema, monkeypatch) -> None:
    """Only an all-or-nothing write may create a cycle together; otherwise nothing is written."""
    from odyssey_core.storage import VaultRepository

    monkeypatch.setattr(VaultRepository, "atomic_write_batch", None)
    vault = tmp_path / "vault"
    vault.mkdir()
    plan = _cycle_plan(
        schema,
        (_new("r0", "Apollo", "project"), _new("r1", "Marta")),
        [{"destination": "r1", "text": "Marta joins {r0|Apollo}."}],
        ["r1"],
    )
    result = run(vault, schema, plan)
    reasons = {unit.reason for action in result.action_results for unit in action.unit_results}
    assert "CYCLIC_CREATE_DEPENDENCY" in reasons
    assert domain_markdown_paths(vault) == []
