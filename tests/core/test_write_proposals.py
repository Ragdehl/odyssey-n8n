from __future__ import annotations

from odyssey_core.write_proposals import lower_write_proposal


def test_lowering_preserves_fact_owner_links_property_target_and_identity_bindings() -> None:
    schema = {"types": [{"id": "person", "properties": [
        {"id": "nickname", "value_type": "string"},
    ]}]}
    plan = lower_write_proposal(
        bindings=(
            {"ref": "r1", "state": "new", "type": "person", "mention": "a new person", "name": "Ada"},
            {"ref": "r2", "state": "existing", "type": "person", "mention": "Ada", "name": "Ada Lovelace", "stable_id": "ada-id"},
        ),
        fact_result={"fact": {"destination": "r1", "text": "Works with {r2|Ada}."}, "clarification": None},
        property_result={"properties": [{"target_ref": "r2", "field": "nickname", "op": "set", "value": "Enchantress"}], "clarification": None},
        schema=schema,
        occurrence_date=None,
    )
    action = plan.actions[0]
    assert action.units[0].facts == ("Works with {{ref:0}}.",)
    assert action.units[0].references[0].target_index == 1
    assert action.units[1].properties[0].field == "nickname"
    assert action.atlas_bindings == ((1, "ada-id"),)
    assert action.authorized_new_targets == ((0, "Ada", "person"),)


def test_lowering_returns_clarification_without_constructing_a_write() -> None:
    result = lower_write_proposal(
        bindings=(), fact_result={"clarification": {"reason": "ambiguous"}},
        property_result={"clarification": None, "properties": []},
        schema={"types": []}, occurrence_date=None,
    )
    assert result.code == "WRITE_CLARIFICATION"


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
    schema = {"types": [{"id": "person", "properties": [
        {"id": "nickname", "value_type": "string"},
    ]}]}
    plan = lower_write_proposal(
        bindings=({"ref": "r0", "state": "existing", "type": "person",
                   "mention": "Ada", "name": "Ada", "stable_id": "ada-id"},),
        plain_refs=frozenset({"r1"}),
        plain_mentions={"r1": "el abrigo"},
        fact_result={"fact": {"destination": "r0", "text": "{r0|Ada} lleva {r1|el abrigo} rojo."},
                     "clarification": None},
        property_result={"properties": [
            {"target_ref": "r1", "field": "color", "op": "set", "value": "rojo"},
            {"target_ref": "r0", "field": "nickname", "op": "set", "value": "Ada"},
        ]},
        schema=schema, occurrence_date=None,
    )
    action = plan.actions[0]
    assert len(action.units) == 1
    assert action.units[0].facts == ("{{ref:0}} lleva el abrigo rojo.",)
    assert [change.field for change in action.units[0].properties] == ["nickname"]
    assert action.authorized_new_targets == ()


def test_collection_reference_lowers_to_existing_members_without_creating_a_collection_note() -> None:
    schema = {"types": [{"id": "person", "properties": []}, {"id": "book", "properties": []}]}
    plan = lower_write_proposal(
        bindings=(
            {"ref": "r0", "state": "existing", "type": "person", "mention": "Iris", "name": "Iris", "stable_id": "iris"},
            {"ref": "r1", "state": "collection", "mention": "todos los libros", "members": [
                {"stable_id": "book-01", "name": "Libro 1", "type": "book"},
                {"stable_id": "book-02", "name": "Libro 2", "type": "book"},
            ]},
        ),
        fact_result={"fact": {"destination": "r0", "text": "{r0|Iris} ha recomendado {r1|todos los libros}."}},
        property_result={"properties": []}, schema=schema, occurrence_date=None,
    )
    action = plan.actions[0]
    assert action.authorized_new_targets == ()
    assert action.atlas_bindings == ((0, "iris"), (1, "book-01"), (2, "book-02"))
    assert action.units[0].facts == ("{{ref:0}} ha recomendado todos los libros ({{ref:1}}, {{ref:2}}).",)
    assert [r.target_index for r in action.units[0].references] == [0, 1, 2]
    assert all(u.reference_lookup_only for u in action.units[1:])
