from __future__ import annotations

import json
from pathlib import Path

import pytest

from odyssey_core.request_planning import PlannerClarification
from odyssey_core.write_proposals import WriteProposalError, lower_write_proposal


def test_lowering_preserves_fact_owner_links_property_target_and_identity_bindings() -> None:
    schema = {
        "types": [
            {
                "id": "person",
                "properties": [
                    {"id": "nickname", "value_type": "string"},
                ],
            }
        ]
    }
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r1",
                "state": "new",
                "type": "person",
                "mention": "a new person",
                "name": "Ada",
            },
            {
                "ref": "r2",
                "state": "existing",
                "type": "person",
                "mention": "Ada",
                "name": "Ada Lovelace",
                "stable_id": "ada-id",
            },
        ),
        fact_result={
            "fact": {"destination": "r1", "text": "Works with {r2|Ada}."},
            "clarification": None,
        },
        property_result={
            "properties": [
                {"target_ref": "r2", "field": "nickname", "op": "set", "value": "Enchantress"}
            ],
            "clarification": None,
        },
        schema=schema,
        occurrence_date=None,
    )
    action = plan.actions[0]
    assert action.units[0].facts == ("Works with {{ref:0}}.",)
    assert action.units[0].references[0].target_index == 1
    assert action.units[1].properties[0].field == "nickname"
    assert action.atlas_bindings == ((1, "ada-id"),)
    assert action.authorized_new_targets == ((0, "Ada", "person"),)


def test_note_property_references_lower_local_refs_to_confirmed_stable_ids() -> None:
    schema = {
        "types": [
            {
                "id": "task",
                "properties": [
                    {
                        "id": "depends_on",
                        "value_type": "array[note]",
                        "required": False,
                        "description": "Dependencies",
                        "constraints": {"target_types": ["task"], "unique_items": True},
                    }
                ],
            }
        ]
    }
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "type": "task",
                "mention": "Task A",
                "name": "Task A",
                "stable_id": "task-a",
            },
            {
                "ref": "r1",
                "state": "existing",
                "type": "task",
                "mention": "Task B",
                "name": "Task B",
                "stable_id": "task-b",
            },
        ),
        fact_result={"fact": None},
        property_result={
            "properties": [
                {"target_ref": "r0", "field": "depends_on", "op": "add_member", "value": "r1"}
            ]
        },
        schema=schema,
        occurrence_date=None,
    )
    assert plan.actions[0].units[0].properties[0].value == "task-b"
    assert plan.actions[0].units[0].properties[0].op == "add_member"


_CHAIN_SCHEMA = {
    "types": [
        {
            "id": "place",
            "properties": [
                {
                    "id": "inside",
                    "value_type": "note",
                    "required": False,
                    "constraints": {"target_types": ["place"], "hierarchy": True},
                },
                {
                    "id": "near",
                    "value_type": "array[note]",
                    "required": False,
                    "constraints": {"target_types": ["place"], "unique_items": True},
                },
            ],
        },
        {"id": "thing", "properties": []},
    ]
}


def _new(ref: str, name: str, note_type: str = "place") -> dict:
    return {"ref": ref, "state": "new", "type": note_type, "mention": name, "name": name}


def test_note_properties_pointing_to_notes_created_by_the_same_write_become_targets() -> None:
    plan = lower_write_proposal(
        bindings=(
            _new("r0", "Town"),
            _new("r1", "County"),
            _new("r2", "Region"),
            {
                "ref": "r3",
                "state": "existing",
                "type": "place",
                "mention": "Lake",
                "name": "Lake",
                "stable_id": "lake",
            },
        ),
        fact_result={"fact": {"destination": "r0", "text": "I visited Town."}},
        property_result={
            "properties": [
                {"target_ref": "r0", "field": "inside", "op": "set", "value": "r1"},
                {"target_ref": "r1", "field": "inside", "op": "set", "value": "r2"},
                {"target_ref": "r0", "field": "near", "op": "set", "value": ["r3", "r2"]},
            ]
        },
        schema=_CHAIN_SCHEMA,
        occurrence_date=None,
    )
    town, county, region = plan.actions[0].units[:3]
    assert [(item.field, item.op, item.target_index) for item in town.property_targets] == [
        ("inside", "set", 1),
        ("near", "add_member", 2),
    ]
    assert [(item.field, item.op, item.value) for item in town.properties] == [
        ("near", "set", ["lake"])
    ]
    assert [(item.field, item.op, item.target_index) for item in county.property_targets] == [
        ("inside", "set", 2)
    ]
    assert region.property_targets == () and not region.reference_lookup_only
    assert plan.limitations == ()


@pytest.mark.parametrize(
    ("value", "binding"),
    [("r0", None), ("r1", _new("r1", "Hammer", "thing"))],
    ids=["self-reference", "type-not-allowed"],
)
def test_new_note_property_targets_keep_type_and_self_reference_limits(
    value: str, binding: dict | None
) -> None:
    plan = lower_write_proposal(
        bindings=(_new("r0", "Town"), *((binding,) if binding else ())),
        fact_result={"fact": {"destination": "r0", "text": "I visited Town."}},
        property_result={
            "properties": [{"target_ref": "r0", "field": "inside", "op": "set", "value": value}]
        },
        schema=_CHAIN_SCHEMA,
        occurrence_date=None,
    )
    assert plan.actions[0].units[0].property_targets == ()
    assert plan.limitations == ("optional_property_not_applied",)


def test_lowering_preserves_each_visible_alias_for_repeated_identity_reference() -> None:
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "self",
                "type": "person",
                "mention": "Mi",
                "name": "Alex Test",
                "stable_id": "alex-test",
            },
            {
                "ref": "r1",
                "state": "new",
                "type": "person",
                "mention": "mi padre; Juan",
                "name": "Juan",
            },
        ),
        fact_result={
            "fact": {
                "destination": "r0",
                "text": "{r0|Mi} {r1|padre} se llama {r1|Juan}.",
            }
        },
        property_result={"properties": []},
        schema={"types": [{"id": "person", "properties": []}]},
        occurrence_date=None,
    )

    owner = plan.actions[0].units[0]
    assert owner.facts == ("{{ref:0}} {{ref:1}} se llama {{ref:2}}.",)
    assert [(row.target_index, row.mention) for row in owner.references] == [
        (0, "Mi"),
        (1, "padre"),
        (1, "Juan"),
    ]


def test_gaia_shared_new_identity_lowers_to_one_target_and_keeps_each_fact_label() -> None:
    reference_unit_indexes: dict[str, int] = {}
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "new",
                "type": "project",
                "mention": "Un proyecto llamado Odyssey",
                "name": "Odyssey",
            },
            {
                "ref": "r1",
                "state": "new",
                "type": "project",
                "mention": "crear Odyssey",
                "name": "Odyssey",
                "identity_ref": "r0",
            },
        ),
        fact_result={
            "fact": {
                "destination": "r0",
                "text": "{r0|Un proyecto llamado Odyssey} está en curso y tiene prioridad 1.",
            }
        },
        property_result={
            "properties": [
                {"target_ref": "r1", "field": "status", "op": "set", "value": "in_progress"},
                {"target_ref": "r0", "field": "priority", "op": "set", "value": 1},
            ]
        },
        schema={
            "types": [
                {
                    "id": "project",
                    "properties": [
                        {"id": "status", "value_type": "string"},
                        {"id": "priority", "value_type": "integer"},
                    ],
                }
            ]
        },
        occurrence_date=None,
        reference_unit_indexes=reference_unit_indexes,
    )

    action = plan.actions[0]
    assert len(action.units) == 1
    assert action.authorized_new_targets == ((0, "Odyssey", "project"),)
    assert [change.field for change in action.units[0].properties] == ["status", "priority"]
    assert action.units[0].facts == ("{{ref:0}} está en curso y tiene prioridad 1.",)
    assert [(row.target_index, row.mention) for row in action.units[0].references] == [
        (0, "Un proyecto llamado Odyssey"),
    ]
    assert reference_unit_indexes == {"r0": 0, "r1": 0}


def test_duplicate_confirmed_stable_id_uses_one_unit_and_keeps_property_updates() -> None:
    reference_unit_indexes: dict[str, int] = {}
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "type": "project",
                "mention": "Odyssey",
                "name": "Odyssey",
                "stable_id": "project-odyssey",
            },
            {
                "ref": "r1",
                "state": "existing",
                "type": "project",
                "mention": "el proyecto que se crea",
                "name": "Odyssey",
                "stable_id": "project-odyssey",
            },
        ),
        fact_result={
            "fact": {
                "destination": "r0",
                "text": "{r0|Odyssey} está en curso. La referencia {r1|el proyecto que se crea} "
                "es la misma identidad.",
            }
        },
        property_result={
            "properties": [
                {"target_ref": "r1", "field": "status", "op": "set", "value": "in_progress"},
                {"target_ref": "r0", "field": "priority", "op": "set", "value": 1},
            ]
        },
        schema={
            "types": [
                {
                    "id": "project",
                    "properties": [
                        {"id": "status", "value_type": "string"},
                        {"id": "priority", "value_type": "integer"},
                    ],
                }
            ]
        },
        occurrence_date=None,
        reference_unit_indexes=reference_unit_indexes,
    )

    action = plan.actions[0]
    assert len(action.units) == 1
    assert action.atlas_bindings == ((0, "project-odyssey"),)
    assert [change.field for change in action.units[0].properties] == ["status", "priority"]
    assert [(row.target_index, row.mention) for row in action.units[0].references] == [
        (0, "Odyssey"),
        (0, "el proyecto que se crea"),
    ]
    assert reference_unit_indexes == {"r0": 0, "r1": 0}


def test_collection_owner_fans_out_once_per_canonical_member_without_self_links() -> None:
    reference_unit_indexes: dict[str, int] = {}
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "type": "person",
                "mention": "Nora",
                "name": "Nora",
                "stable_id": "nora",
            },
            {
                "ref": "r1",
                "state": "existing",
                "type": "person",
                "mention": "mi hija",
                "name": "Nora",
                "stable_id": "nora",
            },
            {
                "ref": "r2",
                "state": "collection",
                "mention": "mis hijos",
                "members": [
                    {"stable_id": "nora", "type": "person", "name": "Nora"},
                    {"stable_id": "alex", "type": "person", "name": "Alex"},
                ],
            },
        ),
        fact_result={
            "fact": {"destination": "r2", "text": "{r2|Mis hijos} se apellidan Solís."},
            "owner_facts": [
                {"destination": "r0", "text": "Nora se apellida Solís."},
                {"destination": "r3", "text": "Alex se apellida Solís."},
            ],
        },
        property_result={"properties": []},
        schema={"types": [{"id": "person", "properties": []}]},
        occurrence_date=None,
        reference_unit_indexes=reference_unit_indexes,
    )

    units = plan.actions[0].units
    assert len(units) == 2
    assert [unit.facts for unit in units] == [
        ("Nora se apellida Solís.",),
        ("Alex se apellida Solís.",),
    ]
    assert all(unit.references == () for unit in units)
    assert all(unit.fact_references_by_fact == ((),) for unit in units)
    assert reference_unit_indexes == {"r0": 0, "r1": 0, "r3": 1}


def test_duplicate_identity_property_conflict_is_not_resolved_by_first_value() -> None:
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "type": "project",
                "mention": "Odyssey",
                "name": "Odyssey",
                "stable_id": "project-odyssey",
            },
            {
                "ref": "r1",
                "state": "existing",
                "type": "project",
                "mention": "el mismo proyecto",
                "name": "Odyssey",
                "stable_id": "project-odyssey",
            },
        ),
        fact_result={"fact": None},
        property_result={
            "properties": [
                {"target_ref": "r0", "field": "status", "op": "set", "value": "in_progress"},
                {"target_ref": "r1", "field": "status", "op": "set", "value": "done"},
            ]
        },
        schema={
            "types": [
                {
                    "id": "project",
                    "properties": [{"id": "status", "value_type": "string"}],
                }
            ]
        },
        occurrence_date=None,
    )

    assert isinstance(plan, PlannerClarification)
    assert plan.code == "WRITE_HAS_NO_MATERIAL_EFFECT"


def test_note_array_property_canonicalizes_alias_references_to_one_stable_id() -> None:
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "type": "project",
                "mention": "Odyssey",
                "name": "Odyssey",
                "stable_id": "project-odyssey",
            },
            {
                "ref": "r1",
                "state": "existing",
                "type": "project",
                "mention": "the project being created",
                "name": "Odyssey",
                "stable_id": "project-odyssey",
            },
            {
                "ref": "r2",
                "state": "existing",
                "type": "project",
                "mention": "Roadmap",
                "name": "Roadmap",
                "stable_id": "roadmap",
            },
        ),
        fact_result={"fact": None},
        property_result={
            "properties": [
                {"target_ref": "r2", "field": "related", "op": "set", "value": ["r0", "r1"]}
            ]
        },
        schema={
            "types": [
                {
                    "id": "project",
                    "properties": [
                        {
                            "id": "related",
                            "value_type": "array[note]",
                            "constraints": {"target_types": ["project"], "unique_items": True},
                        }
                    ],
                }
            ]
        },
        occurrence_date=None,
    )

    action = plan.actions[0]
    assert len(action.units) == 2
    roadmap_unit = next(unit for unit in action.units if unit.target.entity == "Roadmap")
    assert roadmap_unit.properties[0].value == ["project-odyssey"]
    assert action.atlas_bindings == ((0, "project-odyssey"), (1, "roadmap"))


def test_same_name_without_atlas_or_gaia_equivalence_remains_two_new_identities() -> None:
    refs: dict[str, int] = {}
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "new",
                "type": "project",
                "mention": "Odyssey",
                "name": "Odyssey",
            },
            {
                "ref": "r1",
                "state": "new",
                "type": "project",
                "mention": "Odyssey",
                "name": "Odyssey",
            },
        ),
        fact_result={"fact": {"destination": "r0", "text": "{r0|Odyssey} y {r1|Odyssey}."}},
        property_result={"properties": []},
        schema={"types": [{"id": "project", "properties": []}]},
        occurrence_date=None,
        reference_unit_indexes=refs,
    )

    action = plan.actions[0]
    assert len(action.units) == 2
    assert action.authorized_new_targets == ((0, "Odyssey", "project"), (1, "Odyssey", "project"))
    assert refs == {"r0": 0, "r1": 1}


def test_lowering_returns_clarification_without_constructing_a_write() -> None:
    result = lower_write_proposal(
        bindings=(),
        fact_result={"clarification": {"reason": "ambiguous"}},
        property_result={"clarification": None, "properties": []},
        schema={"types": []},
        occurrence_date=None,
    )
    assert result.code == "WRITE_CLARIFICATION"


def test_invalid_optional_property_does_not_discard_an_independent_fact() -> None:
    schema = json.loads(
        (Path(__file__).resolve().parents[2] / "config/note-schema.json").read_text()
    )
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "type": "person",
                "mention": "Juan",
                "name": "Juan",
                "stable_id": "juan-id",
            },
        ),
        fact_result={
            "fact": {"destination": "r0", "text": "Juan es mi padre."},
            "clarification": None,
        },
        property_result={
            "properties": [
                {"target_ref": "r0", "field": "relationship_to_user", "op": "set", "value": "padre"}
            ]
        },
        schema=schema,
        occurrence_date=None,
    )

    assert plan.actions[0].units[0].facts == ("Juan es mi padre.",)
    assert plan.actions[0].units[0].properties == ()
    assert plan.limitations == ("optional_property_not_applied",)


def test_vesta_clarification_keeps_fact_and_applies_usable_property_rows() -> None:
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "type": "person",
                "mention": "Ada",
                "name": "Ada",
                "stable_id": "ada-id",
            },
        ),
        fact_result={
            "fact": {"destination": "r0", "text": "Ada volvió a casa."},
            "clarification": None,
        },
        property_result={
            "clarification": "No estoy seguro del cambio opcional",
            "properties": [
                {"target_ref": "r0", "field": "nickname", "op": "set", "value": "Addie"}
            ],
        },
        schema={
            "types": [{"id": "person", "properties": [{"id": "nickname", "value_type": "string"}]}]
        },
        occurrence_date=None,
    )

    assert plan.actions[0].units[0].facts == ("Ada volvió a casa.",)
    assert [(row.field, row.value) for row in plan.actions[0].units[0].properties] == [
        ("nickname", "Addie")
    ]
    assert plan.limitations == ("optional_property_not_applied",)


def test_unrelated_unresolved_identity_does_not_cancel_valid_fact() -> None:
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "type": "person",
                "mention": "Ada",
                "name": "Ada",
                "stable_id": "ada-id",
            },
            {
                "ref": "r1",
                "state": "ambiguous",
                "mention": "el abrigo",
                "candidate_ids": ["abrigo-a", "abrigo-b"],
            },
        ),
        fact_result={"fact": {"destination": "r0", "text": "Ada volvió a casa."}},
        property_result={
            "properties": [{"target_ref": "r1", "field": "color", "op": "set", "value": "rojo"}]
        },
        schema={"types": [{"id": "person", "properties": []}]},
        occurrence_date=None,
    )

    assert len(plan.actions) == 1
    assert plan.actions[0].units[0].facts == ("Ada volvió a casa.",)
    assert plan.actions[0].units[0].properties == ()
    assert plan.limitations == ("optional_property_not_applied",)


@pytest.mark.parametrize(
    "note_type",
    ["person", "project", "document", "task", "event", "location", "custom_fixture_type"],
)
def test_ambiguous_secondary_reference_is_pending_for_any_ordinary_type(note_type: str) -> None:
    result = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "type": "person",
                "mention": "Ada",
                "name": "Ada",
                "stable_id": "ada-id",
            },
            {
                "ref": "r1",
                "state": "ambiguous",
                "type": note_type,
                "mention": "Noa",
                "candidate_ids": ["noa-a", "noa-b"],
                "evidence": "Hay dos identidades posibles para Noa.",
            },
        ),
        fact_result={"fact": {"destination": "r0", "text": "Ada conoce {r1|Noa}."}},
        property_result={"properties": []},
        schema={
            "types": [{"id": t, "properties": []} for t in dict.fromkeys(("person", note_type))]
        },
        occurrence_date=None,
    )

    reference = result.actions[0].units[0].fact_references_by_fact[0][0]
    assert reference.mention == "Noa"
    assert reference.candidate_ids == ("noa-a", "noa-b")

    assert reference.target_id is None
    assert result.actions[0].authorized_new_targets == ()
    assert result.actions[0].units[0].facts == ("Ada conoce Noa.",)


@pytest.mark.parametrize(
    "note_type",
    ["person", "project", "document", "task", "event", "location", "custom_fixture_type"],
)
def test_ambiguous_fact_destination_returns_clarification_without_a_write(note_type: str) -> None:
    result = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "ambiguous",
                "type": note_type,
                "mention": "Carmen",
                "candidate_ids": ["carmen-a", "carmen-b"],
                "evidence": "Dos notas coinciden con este nombre.",
            },
        ),
        fact_result={"fact": {"destination": "r0", "text": "Carmen llamó por la tarde."}},
        property_result={"properties": []},
        schema={"types": [{"id": note_type, "properties": []}]},
        occurrence_date=None,
    )

    assert result.code == "WRITE_CLARIFICATION"
    assert result.resume_plan is not None
    assert result.resume_plan.actions[0].units[0].facts == ("Carmen llamó por la tarde.",)
    assert result.requested_reference == "Carmen"
    assert result.candidates[0]["candidate_ids"] == ("carmen-a", "carmen-b")

    assert isinstance(result, PlannerClarification)
    assert result.resume_plan.actions[0].atlas_bindings == ()
    assert result.resume_plan.actions[0].authorized_new_targets == ()


def test_unbound_fact_destination_returns_clarification_instead_of_operational_error() -> None:
    result = lower_write_proposal(
        bindings=(),
        fact_result={
            "fact": {"destination": "r0", "text": "La fecha del estreno fue el 13 de noviembre."}
        },
        property_result={"properties": []},
        schema={"types": []},
        occurrence_date=None,
        plain_refs=frozenset({"r0"}),
    )

    assert result.code == "WRITE_DESTINATION_UNRESOLVED"
    assert "nota de destino" in result.message


@pytest.mark.parametrize(
    "note_type",
    ["person", "project", "document", "task", "event", "location", "custom_fixture_type"],
)
def test_ambiguous_property_target_keeps_the_change_pending_for_clarification(
    note_type: str,
) -> None:
    result = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "ambiguous",
                "type": note_type,
                "mention": "Nora",
                "candidate_ids": ["nora-a", "nora-b"],
            },
        ),
        fact_result={"fact": None, "clarification": None},
        property_result={
            "properties": [
                {
                    "target_ref": "r0",
                    "field": "description",
                    "op": "set",
                    "value": "Geóloga",
                }
            ]
        },
        schema={
            "types": [
                {"id": note_type, "properties": [{"id": "description", "value_type": "string"}]}
            ]
        },
        occurrence_date=None,
    )

    assert result.code == "WRITE_CLARIFICATION"
    assert result.resume_plan is not None
    unit = result.resume_plan.actions[0].units[0]
    assert unit.target.entity == "Nora"
    assert unit.properties[0].value == "Geóloga"

    assert isinstance(result, PlannerClarification)
    assert result.resume_plan.actions[0].atlas_bindings == ()
    assert result.resume_plan.actions[0].authorized_new_targets == ()


def test_unknown_fact_reference_remains_a_proposal_error() -> None:
    with pytest.raises(WriteProposalError, match="approved binding"):
        lower_write_proposal(
            bindings=(
                {
                    "ref": "r0",
                    "state": "existing",
                    "type": "person",
                    "mention": "Ada",
                    "name": "Ada",
                    "stable_id": "ada-id",
                },
            ),
            fact_result={"fact": {"destination": "r0", "text": "Ada conoce {r9|Noa}."}},
            property_result={"properties": []},
            schema={"types": [{"id": "person", "properties": []}]},
            occurrence_date=None,
        )


def test_invalid_optional_property_does_not_discard_other_usable_property_rows() -> None:
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "type": "person",
                "mention": "Juan",
                "name": "Juan",
                "stable_id": "juan-id",
            },
        ),
        fact_result={
            "fact": {"destination": "r0", "text": "Juan es mi padre."},
            "clarification": None,
        },
        property_result={
            "properties": [
                {"target_ref": "r0", "field": "description", "op": "set", "value": "Mi padre"},
                {
                    "target_ref": "r0",
                    "field": "relationship_to_user",
                    "op": "set",
                    "value": "padre",
                },
            ]
        },
        schema={
            "types": [
                {
                    "id": "person",
                    "properties": [
                        {"id": "description", "value_type": "string"},
                        {"id": "relationship_to_user", "value_type": "array[string]"},
                    ],
                }
            ]
        },
        occurrence_date=None,
    )

    assert plan.actions[0].units[0].facts == ("Juan es mi padre.",)
    assert [(row.field, row.value) for row in plan.actions[0].units[0].properties] == [
        ("description", "Mi padre")
    ]
    assert plan.limitations == ("optional_property_not_applied",)


def test_calendar_lowering_reuses_exact_date_validation_for_the_operation_argument() -> None:
    result = lower_write_proposal(
        bindings=(),
        fact_result={
            "fact": {"destination": "calendar", "text": "A signed document."},
            "clarification": None,
            "calendar_date": "2025-02-30",
        },
        property_result={"properties": []},
        schema={"types": [{"id": "calendar_day", "managed_by": "calendar", "properties": []}]},
        occurrence_date="2025-02-30",
    )
    assert result.code == "CALENDAR_DATE_UNAVAILABLE"


def test_plain_reference_has_no_property_target_but_keeps_factual_wording() -> None:
    schema = {
        "types": [
            {
                "id": "person",
                "properties": [
                    {"id": "nickname", "value_type": "string"},
                ],
            }
        ]
    }
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "type": "person",
                "mention": "Ada",
                "name": "Ada",
                "stable_id": "ada-id",
            },
        ),
        plain_refs=frozenset({"r1"}),
        plain_mentions={"r1": "el abrigo"},
        fact_result={
            "fact": {"destination": "r0", "text": "{r0|Ada} lleva {r1|el abrigo} rojo."},
            "clarification": None,
        },
        property_result={
            "properties": [
                {"target_ref": "r1", "field": "color", "op": "set", "value": "rojo"},
                {"target_ref": "r0", "field": "nickname", "op": "set", "value": "Ada"},
            ]
        },
        schema=schema,
        occurrence_date=None,
    )
    action = plan.actions[0]
    assert len(action.units) == 1
    assert action.units[0].facts == ("{{ref:0}} lleva el abrigo rojo.",)
    assert [change.field for change in action.units[0].properties] == ["nickname"]
    assert action.authorized_new_targets == ()


def test_collection_reference_lowers_to_existing_members_without_creating_a_collection_note() -> (
    None
):
    schema = {"types": [{"id": "person", "properties": []}, {"id": "book", "properties": []}]}
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "type": "person",
                "mention": "Iris",
                "name": "Iris",
                "stable_id": "iris",
            },
            {
                "ref": "r1",
                "state": "collection",
                "mention": "todos los libros",
                "members": [
                    {"stable_id": "book-01", "name": "Libro 1", "type": "book"},
                    {"stable_id": "book-02", "name": "Libro 2", "type": "book"},
                ],
            },
        ),
        fact_result={
            "fact": {"destination": "r0", "text": "{r0|Iris} ha recomendado {r1|todos los libros}."}
        },
        property_result={"properties": []},
        schema=schema,
        occurrence_date=None,
    )
    action = plan.actions[0]
    assert action.authorized_new_targets == ()
    assert action.atlas_bindings == ((0, "iris"), (1, "book-01"), (2, "book-02"))
    assert action.units[0].facts == ("{{ref:0}} ha recomendado todos los libros.",)
    assert [r.target_index for r in action.units[0].references] == [0]
    group = action.units[0].fact_references_by_fact[0]
    assert [ref.target_id for ref in group] == ["book-01", "book-02"]
    assert all(
        ref.role == "collection_member" and ref.mention == "todos los libros" for ref in group
    )
    assert len({ref.group_id for ref in group}) == 1 and group[0].group_id
    assert all(u.reference_lookup_only for u in action.units[1:])


def test_collection_destination_distributes_one_fact_to_each_resolved_member() -> None:
    schema = {"types": [{"id": "person", "properties": []}]}
    reference_unit_indexes: dict[str, int] = {}
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "self",
                "type": "person",
                "mention": "Mis",
                "name": "Edgar Sintético",
                "stable_id": "edgar-synthetic",
            },
            {
                "ref": "r1",
                "state": "collection",
                "mention": "Mis hijos",
                "members": [
                    {"stable_id": "bruno-synthetic", "name": "Bruno Sintético", "type": "person"},
                    {"stable_id": "chloe-synthetic", "name": "Chloe Sintética", "type": "person"},
                ],
            },
        ),
        fact_result={
            "fact": {
                "destination": "r1",
                "text": "{r1|Mis hijos} se apellidan Solís Vera.",
            },
            "owner_facts": [
                {"destination": "r2", "text": "Bruno se apellida Solís Vera."},
                {"destination": "r3", "text": "Chloe se apellida Solís Vera."},
            ],
        },
        property_result={"properties": []},
        schema=schema,
        occurrence_date=None,
        reference_unit_indexes=reference_unit_indexes,
    )

    action = plan.actions[0]
    assert len(action.units) == 3
    assert action.units[0].reference_lookup_only
    assert action.units[1].facts == ("Bruno se apellida Solís Vera.",)
    assert action.units[2].facts == ("Chloe se apellida Solís Vera.",)
    assert action.units[1].references == action.units[2].references == ()
    assert action.atlas_bindings == (
        (0, "edgar-synthetic"),
        (1, "bruno-synthetic"),
        (2, "chloe-synthetic"),
    )
    assert reference_unit_indexes == {"r2": 1, "r3": 2}


def test_collection_destination_requires_complete_non_empty_members() -> None:
    shared = {
        "fact_result": {"fact": {"destination": "r1", "text": "El grupo comparte el apellido."}},
        "property_result": {"properties": []},
        "schema": {"types": [{"id": "person", "properties": []}]},
        "occurrence_date": None,
    }
    empty = lower_write_proposal(
        bindings=({"ref": "r1", "state": "collection", "mention": "el grupo", "members": []},),
        **shared,
    )
    assert empty.code == "WRITE_EMPTY_COLLECTION"

    incomplete = lower_write_proposal(
        bindings=(
            {
                "ref": "r1",
                "state": "clarify",
                "mention": "el grupo",
                "description": "el grupo",
                "candidate_ids": [],
                "evidence": "Falta resolver un miembro.",
            },
        ),
        **shared,
    )
    assert incomplete.code in {"WRITE_CLARIFICATION", "WRITE_DESTINATION_UNRESOLVED"}


def test_collection_destination_rejects_partial_owner_facts() -> None:
    with pytest.raises(WriteProposalError, match="complete confirmed owner set"):
        lower_write_proposal(
            bindings=(
                {
                    "ref": "r1",
                    "state": "collection",
                    "mention": "the members",
                    "members": [
                        {"stable_id": "a", "name": "A", "type": "person"},
                        {"stable_id": "b", "name": "B", "type": "person"},
                    ],
                },
            ),
            fact_result={
                "fact": {"destination": "r1", "text": "The fact."},
                "owner_facts": [{"destination": "r2", "text": "A fact."}],
            },
            property_result={"properties": []},
            schema={"types": [{"id": "person", "properties": []}]},
            occurrence_date=None,
        )


def test_explicit_individual_destinations_receive_distinct_facts_in_one_action() -> None:
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "type": "person",
                "mention": "Ada",
                "name": "Ada",
                "stable_id": "ada",
            },
            {
                "ref": "r1",
                "state": "existing",
                "type": "person",
                "mention": "Noa",
                "name": "Noa",
                "stable_id": "noa",
            },
        ),
        fact_result={
            "fact": {"destination": "r0", "text": "Ada and Noa each teach."},
            "owner_destinations": ["r1"],
            "owner_facts": [
                {"destination": "r0", "text": "Ada teaches."},
                {"destination": "r1", "text": "Noa teaches."},
            ],
        },
        property_result={"properties": []},
        schema={"types": [{"id": "person", "properties": []}]},
        occurrence_date=None,
    )
    assert len(plan.actions) == 1
    assert [unit.facts for unit in plan.actions[0].units] == [("Ada teaches.",), ("Noa teaches.",)]
    assert all(not unit.references for unit in plan.actions[0].units)


def test_calendar_destination_keeps_group_occurrence_as_one_fact() -> None:
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "collection",
                "mention": "the group",
                "members": [
                    {"stable_id": "a", "name": "A", "type": "person"},
                    {"stable_id": "b", "name": "B", "type": "person"},
                ],
            },
        ),
        fact_result={"fact": {"destination": "calendar", "text": "The group met."}},
        property_result={"properties": []},
        schema={
            "types": [
                {"id": "person", "properties": []},
                {"id": "calendar_day", "properties": [], "managed_by": "calendar"},
            ]
        },
        occurrence_date=None,
        calendar_date="2026-12-10",
    )
    facts = [fact for unit in plan.actions[0].units for fact in unit.facts]
    assert facts == ["The group met."]


def test_d2_recorded_explicit_owner_facts_replay_without_self_links() -> None:
    """Replay the recorded D2 Polaris/Nova values through the current Core lowering."""
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "existing",
                "name": "Ada",
                "mention": "Ada",
                "type": "person",
                "stable_id": "ada-fixture",
            },
            {
                "ref": "r1",
                "state": "existing",
                "name": "Noa",
                "mention": "Noa",
                "type": "person",
                "stable_id": "noa-fixture",
            },
        ),
        fact_result={
            "fact": {"destination": "r0", "text": "{r0|Ada} habla español."},
            "owner_destinations": ["r1"],
            "owner_facts": [
                {"destination": "r0", "text": "{r0|Ada} habla español."},
                {"destination": "r1", "text": "{r1|Noa} habla español."},
            ],
        },
        property_result={"properties": []},
        schema={"types": [{"id": "person", "properties": []}]},
        occurrence_date=None,
    )

    action = plan.actions[0]
    assert [unit.facts for unit in action.units] == [
        ("Ada habla español.",),
        ("Noa habla español.",),
    ]
    assert all(not unit.references for unit in action.units)
    assert all(unit.intent == "record" for unit in action.units[:2])
    assert len([unit for unit in action.units if unit.facts]) == 2


def test_d4_recorded_resolved_owner_facts_replay_with_secondary_reference_links() -> None:
    """Replay the original D4 proposal, where Atlas resolved Nébula."""
    plan = lower_write_proposal(
        bindings=(
            {
                "ref": "r0",
                "state": "collection",
                "mention": "mis hijos",
                "members": [
                    {"stable_id": "ada-fixture", "name": "Ada", "type": "person"},
                    {"stable_id": "noa-fixture", "name": "Noa", "type": "person"},
                ],
            },
            {
                "ref": "r1",
                "state": "existing",
                "name": "Nébula",
                "mention": "Nébula",
                "type": "project",
                "stable_id": "nébula-fixture",
            },
        ),
        fact_result={
            "fact": {"destination": "r0", "text": "Ada trabaja en Nébula."},
            "owner_facts": [
                {"destination": "r2", "text": "{r2|Ada} trabaja en {r1|Nébula}."},
                {"destination": "r3", "text": "{r3|Noa} trabaja en {r1|Nébula}."},
            ],
        },
        property_result={"properties": []},
        schema={"types": [{"id": "person", "properties": []}, {"id": "project", "properties": []}]},
        occurrence_date=None,
    )

    action = plan.actions[0]
    ada, noa = [unit for unit in action.units if unit.facts]
    assert ada.facts == ("Ada trabaja en {{ref:0}}.",)
    assert noa.facts == ("Noa trabaja en {{ref:0}}.",)
    assert [reference.target_index for reference in ada.references] == [0]
    assert [reference.target_index for reference in noa.references] == [0]
    assert [reference.mention for reference in ada.references] == ["Nébula"]
    assert [reference.mention for reference in noa.references] == ["Nébula"]


def test_multiple_scopes_share_canonical_owner_and_keep_fact_metadata_separate() -> None:
    from odyssey_core.atomic_facts import FactReference

    schema = {
        "types": [
            {"id": "person", "properties": []},
            {"id": "calendar_day", "properties": [], "managed_by": "calendar"},
        ]
    }
    bindings = (
        {
            "ref": "r0",
            "state": "self",
            "type": "person",
            "name": "Self",
            "mention": "I",
            "stable_id": "self-id",
        },
        {"ref": "r1", "state": "new", "type": "person", "name": "Marta", "mention": "Marta"},
        {"ref": "r2", "state": "new", "type": "person", "name": "Pau", "mention": "Pau"},
        {"ref": "r3", "state": "ambiguous", "mention": "Leo", "candidate_ids": ["leo-a", "leo-b"]},
    )
    self_ref = FactReference(role="implicit_self_participant", mention=None, target_id="self-id")
    plan = lower_write_proposal(
        bindings=bindings,
        schema=schema,
        calendar_date="2026-12-19",
        occurrence_date=None,
        fact_result={
            "fact": {"destination": "calendar", "text": "Haremos una cena con {r1|Marta}."}
        },
        property_result={"properties": []},
        implicit_fact_references=(self_ref,),
        additional_fact_results=(
            {
                "fact": {"destination": "r1", "text": "Es amiga mía."},
                "owner_facts": [{"destination": "r1", "text": "Es amiga mía."}],
                "implicit_references_by_owner": {"r1": (self_ref,)},
            },
            {
                "fact": {"destination": "r1", "text": "Con {r2|Pau} tiene a {r3|Leo}."},
                "owner_facts": [{"destination": "r1", "text": "Con {r2|Pau} tiene a {r3|Leo}."}],
            },
        ),
    )
    assert len(plan.actions) == 1
    action = plan.actions[0]
    assert len(action.units) == 4
    assert action.authorized_new_targets == ((1, "Marta", "person"), (2, "Pau", "person"))
    owner = action.units[1]
    assert owner.facts == ("Es amiga mía.", "Con {{ref:0}} tiene a Leo.")
    assert owner.references[0].target_index == 2
    assert owner.fact_references_by_fact[0] == (self_ref,)
    (pending,) = owner.fact_references_by_fact[1]
    assert pending.role == "pending_reference" and pending.candidate_ids == ("leo-a", "leo-b")
    assert action.units[-1].fact_references_by_fact == ((self_ref,),)


def test_unassigned_additional_fact_defers_the_whole_proposal() -> None:
    """A nullable Polaris destination is unresolved, even with a valid primary owner."""
    result = lower_write_proposal(
        bindings=(
            {"ref": "r0", "state": "new", "type": "person", "name": "Ada", "mention": "Ada"},
        ),
        schema={"types": [{"id": "person", "properties": []}]},
        occurrence_date=None,
        fact_result={"fact": {"destination": "r0", "text": "Ada viaja."}},
        property_result={"properties": []},
        additional_fact_results=(
            {
                "fact": {"destination": None, "text": "El equipo se reúne."},
                "owner_facts": ({"destination": None, "text": "El equipo se reúne."},),
            },
        ),
    )
    assert isinstance(result, PlannerClarification)
    assert result.code == "WRITE_DESTINATION_UNRESOLVED"
    assert result.resume_plan is None


def test_aliases_are_written_like_a_declared_property_on_any_type() -> None:
    schema = {
        "metadata_fields": [
            {"id": "aliases", "value_type": "array[string]", "constraints": {"unique_items": True}},
            {"id": "created_at", "value_type": "string"},
        ],
        "types": [{"id": "thing", "properties": []}],
    }
    plan = lower_write_proposal(
        bindings=(_new("r0", "Catalunya", "thing"),),
        fact_result={"fact": None},
        property_result={
            "properties": [
                {"target_ref": "r0", "field": "aliases", "op": "set", "value": ["Cataluña"]},
                {"target_ref": "r0", "field": "created_at", "op": "set", "value": "2020"},
            ]
        },
        schema=schema,
        occurrence_date=None,
    )
    unit = plan.actions[0].units[0]
    assert [(item.field, item.value) for item in unit.properties] == [("aliases", ["Cataluña"])]
    assert plan.limitations == ("optional_property_not_applied",)
