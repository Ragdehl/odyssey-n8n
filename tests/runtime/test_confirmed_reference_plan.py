"""The single agent's plan for «Crear nueva nota» (Edgar, 26/12/2026): only the person's decision
and the single-unit atomicity are Core's; everything else is the agent's plan, unchanged."""

from __future__ import annotations

from odyssey_core.request_planning import PlannerClarification, RequestPlan, WriteAction
from odyssey_runtime.single_agent.planner import _bind_confirmed, _confirmed_creation_plan

CONFIRMED = {
    "note_id": "ada",
    "note_path": "people/ada.md",
    "fact_locator": "unit-x:0",
    "reference_index": 0,
    "mention": "Rafa",
    "expected_revision": 3,
    "expected_source_hash": "a" * 64,
    "new_name": "Rafa",
    "new_type": "person",
}


def test_the_confirmed_identity_and_one_write_unit_replace_what_the_plan_said() -> None:
    agent_plan = {
        "status": "clarify",
        "units": [
            {
                "operation": "WRITE",
                "fact": "x",
                "instructions": [],
                "depends_on": [],
                "agent": None,
            },
            {
                "operation": "WRITE",
                "fact": "y",
                "instructions": [],
                "depends_on": [0],
                "agent": None,
            },
        ],
        "references": [
            {
                "ref": "r1",
                "mention": "Rafa",
                "resolution": "existing",
                "note_id": "javier",
                "new_name": None,
                "new_type": None,
                "cardinality": "single",
            },
            {
                "ref": "r0",
                "mention": "Rafa",
                "resolution": "ambiguous",
                "note_id": None,
                "candidate_ids": ["javier"],
                "new_name": None,
                "new_type": None,
            },
        ],
        "facts": [{"destination": "r0", "text": "Rafa es tío.", "unit": 1}],
        "properties": [
            {
                "target_ref": "r0",
                "field": "relationship_to_user",
                "op": "set",
                "value_json": '["tío"]',
                "unit": 1,
            }
        ],
        "mutations": [{"capability": "core_delete_fact", "note_id": "ada", "unit": 0}],
        "explanation": "e",
    }
    plan = _confirmed_creation_plan(agent_plan, CONFIRMED)
    assert plan["status"] == "completed" and [u["operation"] for u in plan["units"]] == ["WRITE"]
    r0 = next(r for r in plan["references"] if r["ref"] == "r0")
    assert (r0["resolution"], r0["new_name"], r0["new_type"], r0["candidate_ids"]) == (
        "new",
        "Rafa",
        "person",
        [],
    )
    # Another reference keeps the agent's decision; facts and properties are kept, in unit 0.
    assert next(r for r in plan["references"] if r["ref"] == "r1")["resolution"] == "existing"
    assert [row["unit"] for row in plan["facts"] + plan["properties"]] == [0, 0]
    assert plan["mutations"] == []  # an exact mutation is never part of a creation


def test_without_an_accepted_plan_the_note_is_still_created() -> None:
    plan = _confirmed_creation_plan(None, CONFIRMED)
    assert [(r["ref"], r["resolution"], r["new_name"]) for r in plan["references"]] == [
        ("r0", "new", "Rafa")
    ]


def test_the_binding_goes_to_the_write_that_creates_the_note_or_nothing_runs() -> None:
    write = WriteAction(units=(), authorized_new_targets=())
    refused = _bind_confirmed(RequestPlan((write,), ()), CONFIRMED)
    assert isinstance(refused, PlannerClarification)
    assert refused.code == "REFERENCE_CREATION_NOT_LOWERED"
