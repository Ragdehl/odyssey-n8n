"""Tests for bounded body-free historical Notes result snapshots."""

from __future__ import annotations

import pytest

from odyssey_core.note_result_snapshots import (
    NoteResultSnapshotError,
    affected_notes_snapshot,
    validate_note_result_snapshot,
)


def payload(**changes):
    """Build one valid v1 snapshot fixture."""
    value = {
        "version": 1,
        "query": "people in Toulouse",
        "filters": [{"field": "tags", "op": "contains", "value": "travel"}],
        "sort": "relevance",
        "ranking_version": "ui2-feed-v1",
        "executed_at": "2026-09-19T10:00:00Z",
        "note_ids": ["a", "b"],
        "total": 2,
        "truncated": False,
    }
    return value | changes


def test_snapshot_round_trip_preserves_only_bounded_membership_metadata():
    """Serialize stable IDs/order without note bodies, paths, or provider material."""
    snapshot = validate_note_result_snapshot(payload())
    assert snapshot and snapshot.note_ids == ("a", "b")
    assert snapshot.to_payload() == payload()
    assert validate_note_result_snapshot(snapshot.to_payload()) == snapshot
    assert "body" not in snapshot.to_payload()


@pytest.mark.parametrize(
    "changes",
    [
        {"query": "x" * 513},
        {"filters": [{}] * 17},
        {"note_ids": [str(i) for i in range(65)], "total": 65, "truncated": True},
        {"note_ids": ["a", "a"], "total": 2},
        {"truncated": True},
        {"unexpected": "x"},
    ],
)
def test_snapshot_bounds_and_malformed_payloads_fail_closed(changes):
    """Reject malformed, oversized, duplicate, or inconsistent durable snapshots."""
    with pytest.raises(NoteResultSnapshotError):
        validate_note_result_snapshot(payload(**changes))


def test_snapshot_truncation_is_explicit_and_consistent():
    """Require a historical prefix to disclose that not all matched members were saved."""
    snapshot = validate_note_result_snapshot(payload(total=3, truncated=True))
    assert snapshot and snapshot.truncated is True


def test_affected_note_snapshot_preserves_unique_first_occurrence_order_and_bounds():
    """Keep mutation membership exact without inventing a query or re-searching current Notes."""
    snapshot = affected_notes_snapshot(
        ("first", "second", "first", "third"), "2026-09-21T10:00:00Z"
    )

    assert snapshot.kind == "affected_notes"
    assert snapshot.note_ids == ("first", "second", "third")
    assert snapshot.total == 3
    assert snapshot.query is None
    assert validate_note_result_snapshot(snapshot.to_payload()) == snapshot

    bounded = affected_notes_snapshot(
        tuple(str(index) for index in range(66)), "2026-09-21T10:00:00Z"
    )
    assert len(bounded.note_ids) == 64
    assert bounded.total == 66
    assert bounded.truncated is True


def test_detailed_mutation_snapshot_keeps_only_persisted_facts_per_note():
    snapshot = affected_notes_snapshot(
        ("person-1",),
        "2026-09-21T10:00:00Z",
        (
            {
                "note_id": "person-1",
                "name": "Ana",
                "type": "person",
                "facts": ["Ana vive en Lisboa."],
                "fact_occurrences": [{"locator": "request-1:0", "text": "Ana vive en Lisboa."}],
            },
        ),
    )
    assert snapshot.version == 3
    assert snapshot.to_payload()["notes"] == [
        {
            "note_id": "person-1",
            "name": "Ana",
            "type": "person",
            "facts": ["Ana vive en Lisboa."],
            "fact_occurrences": [{"locator": "request-1:0", "text": "Ana vive en Lisboa."}],
        }
    ]
    assert validate_note_result_snapshot(snapshot.to_payload()) == snapshot


def test_oversized_detailed_snapshot_keeps_membership_without_inventing_facts():
    snapshot = affected_notes_snapshot(
        ("person-1",),
        "2026-09-21T10:00:00Z",
        ({"note_id": "person-1", "name": "Ana", "type": "person", "facts": ["x" * 4096] * 5},),
    )
    assert snapshot.version == 2
    assert snapshot.note_ids == ("person-1",)


def test_affected_note_snapshot_is_closed_and_rejects_search_or_body_fields():
    """Reject hybrid mutation/search snapshots and any durable knowledge content."""
    payload = affected_notes_snapshot(("a",), "2026-09-21T10:00:00Z").to_payload()
    with pytest.raises(NoteResultSnapshotError):
        validate_note_result_snapshot(payload | {"query": "invented"})
    with pytest.raises(NoteResultSnapshotError):
        affected_notes_snapshot((), "2026-09-21T10:00:00Z")
    with pytest.raises(NoteResultSnapshotError):
        validate_note_result_snapshot(
            {
                "version": 2,
                "kind": "affected_notes",
                "executed_at": "2026-09-21T10:00:00Z",
                "note_ids": [],
                "total": 0,
                "truncated": False,
            }
        )


def test_affected_snapshot_keeps_core_confirmed_property_changes_and_merges_units() -> None:
    """Property changes persist with the turn; facts are not duplicated across units."""
    from odyssey_core.note_result_snapshots import (
        affected_notes_snapshot,
        merge_note_effects,
        validate_note_result_snapshot,
    )

    base = {"note_id": "ana", "name": "Ana", "type": "person"}
    effects = merge_note_effects(
        [
            {
                **base,
                "facts": ["Hecho A."],
                "fact_occurrences": [{"locator": "l0", "text": "Hecho A."}],
                "property_changes": [
                    {"property": "birth_date", "previous": None, "current": "1990-04-02"},
                    {"property": "ciudad", "previous": "Lyon", "current": "Cádiz"},
                ],
            },
            {
                **base,
                "facts": ["Hecho A."],
                "fact_occurrences": [{"locator": "l0", "text": "Hecho A."}],
                "property_changes": [
                    {"property": "ciudad", "previous": "Cádiz", "current": "Lyon"},
                    {"property": "profesion", "previous": "Maestra", "current": None},
                ],
            },
        ]
    )
    snapshot = affected_notes_snapshot(("ana",), "2026-12-18T18:00:00Z", effects).to_payload()
    assert snapshot["version"] == 3
    (note,) = snapshot["notes"]
    assert note["facts"] == ["Hecho A."] and len(note["fact_occurrences"]) == 1
    # ciudad went Lyon → Cádiz → Lyon: no net confirmed change is shown.
    assert note["property_changes"] == [
        {"property": "birth_date", "change": "added", "previous": None, "current": "1990-04-02"},
        {"property": "profesion", "change": "removed", "previous": "Maestra", "current": None},
    ]
    assert validate_note_result_snapshot(snapshot).to_payload() == snapshot


def test_affected_snapshot_rejects_property_changes_that_contradict_their_values() -> None:
    """An 'added' change with a prior value is not Core evidence; the snapshot drops to v2."""
    from odyssey_core.note_result_snapshots import affected_notes_snapshot

    effect = {
        "note_id": "ana",
        "name": "Ana",
        "type": "person",
        "facts": [],
        "property_changes": [
            {"property": "ciudad", "change": "added", "previous": "Lyon", "current": "Cádiz"}
        ],
    }
    snapshot = affected_notes_snapshot(("ana",), "2026-12-18T18:00:00Z", (effect,))
    assert snapshot.version == 2
