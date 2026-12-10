"""Focused deterministic coverage for Phase 17D atomic fact markup."""

import pytest

from odyssey_core.atomic_facts import (
    AtomicFactError,
    FactReference,
    append_atomic_block,
    append_atomic_facts,
    find_unique_atomic_fact,
    parse_atomic_facts,
    remove_atomic_fact,
    render_atomic_facts,
    replace_atomic_fact,
)
from odyssey_core.fact_selection import FactCandidate


def test_atomic_facts_render_parse_and_note_scoped_identity() -> None:
    """Preserve ordered locators while deriving global identity from the containing note."""
    body = append_atomic_facts(
        "Legacy prose.",
        ("Works at Thales.", "Has two children."),
        "R1",
        (4, 5),
        "2026-08-29T10:00:00+02:00",
    )
    facts = parse_atomic_facts(body)
    assert [fact.text for fact in facts] == ["Works at Thales.", "Has two children."]
    assert facts[0].global_identity("marta") == ("marta", "R1", 4)
    assert "# Added 29-08-2026" in body and "Legacy prose." in body


def test_capture_heading_uses_calendar_day_not_timestamp_details() -> None:
    """Expose the request capture day once without per-fact timestamps."""
    rendered = render_atomic_facts(("Works at Thales.",), "R1", (0,), "2026-08-30T23:45:00+02:00")
    assert rendered.startswith("# Added 30-08-2026\n- Works at Thales.")
    assert "23:45" not in rendered


def test_malformed_odyssey_marker_fails_closed() -> None:
    """Reject malformed owned markers without treating arbitrary comments as facts."""
    with pytest.raises(AtomicFactError):
        parse_atomic_facts("- fact\n  <!-- odyssey:fact request=R1 -->")
    assert parse_atomic_facts("<!-- user comment -->") == ()


@pytest.mark.parametrize(
    "fact",
    ["line one\nline two", "line one\rline two", "human <!-- odyssey:fact text"],
)
def test_renderer_rejects_noncanonical_fact_text(fact: str) -> None:
    """Keep canonical fact text single-line and outside Odyssey's reserved marker namespace."""
    with pytest.raises(AtomicFactError):
        render_atomic_facts((fact,), "R1", (0,), "2026-08-29")


def test_exact_marked_fact_removal_leaves_neighbors_untouched() -> None:
    """Remove a complete marker block only after unique exact normalized targeting."""
    body = append_atomic_facts(
        "Legacy prose.", ("Works at Airbus.", "Has two children."), "R1", (0, 1), "2026-08-29"
    )
    target = find_unique_atomic_fact(body, " Works   at Airbus. ")
    assert target is not None
    result = remove_atomic_fact(body, target)
    assert (
        "Works at Airbus." not in result
        and "Has two children." in result
        and "Legacy prose." in result
    )
    assert "# Added 29-08-2026" in result


def test_last_fact_removal_also_removes_empty_capture_heading() -> None:
    """Do not leave an Added-date heading behind when its only atomic fact is removed."""
    body = append_atomic_facts("Legacy prose.", ("Works at Airbus.",), "R1", (0,), "2026-08-29")
    target = parse_atomic_facts(body)[0]

    result = remove_atomic_fact(body, target)

    assert result == "Legacy prose."
    assert "Added 29-08-2026" not in result


def test_empty_capture_cleanup_preserves_following_sections() -> None:
    """Remove only the emptied capture section and retain the next canonical section unchanged."""
    first = append_atomic_facts("", ("Works at Airbus.",), "R1", (0,), "2026-08-29")
    body = append_atomic_facts(first, ("Has two children.",), "R2", (0,), "2026-08-30")
    target = find_unique_atomic_fact(body, "Works at Airbus.")
    assert target is not None

    result = remove_atomic_fact(body, target)

    assert "Added 29-08-2026" not in result
    assert result.startswith("# Added 30-08-2026\n- Has two children.")
    assert "R2" in result


def test_locator_is_note_scoped_for_global_identity() -> None:
    """Use the same request/ordinal locator in distinct containing notes without collision."""
    fact = parse_atomic_facts(
        append_atomic_facts("", ("Works at Airbus.",), "R1", (0,), "2026-08-29")
    )[0]
    assert fact.locator == "R1:0"
    assert fact.global_identity("marta") != fact.global_identity("ada")
    assert FactCandidate(fact.locator, fact.text).text == "Works at Airbus."


def test_same_day_append_reuses_one_capture_heading() -> None:
    """Group later same-day captures under the existing Day heading without duplicate sections."""
    body = append_atomic_facts("", ("First fact.",), "R1", (0,), "2026-10-01T09:00:00+02:00")
    body = append_atomic_facts(body, ("Second fact.",), "R2", (0,), "2026-10-01T18:00:00+02:00")

    assert body.count("# Added 01-10-2026") == 1
    assert [fact.text for fact in parse_atomic_facts(body)] == ["First fact.", "Second fact."]
    assert "request=R1 ordinal=0" in body
    assert "request=R2 ordinal=0" in body


def test_same_day_append_upgrades_selected_legacy_heading_without_rewriting_duplicates() -> None:
    """Tolerate historical duplicate headings and append to the last one without adding a third."""
    body = (
        "# Added 01-10-2026\n"
        "- Older fact.\n"
        "  <!-- odyssey:fact request=OLD1 ordinal=0 -->\n\n"
        "# Added 01-10-2026\n"
        "- Later fact.\n"
        "  <!-- odyssey:fact request=OLD2 ordinal=0 -->"
    )

    updated = append_atomic_facts(body, ("New fact.",), "NEW", (0,), "2026-10-01T20:00:00+02:00")

    assert updated.count("# Added ") == 2
    assert updated.count("# Added 01-10-2026") == 2
    assert updated.count("New fact.") == 1
    assert [fact.text for fact in parse_atomic_facts(updated)] == [
        "Older fact.",
        "Later fact.",
        "New fact.",
    ]


def test_historical_and_reference_bearing_facts_round_trip() -> None:
    implicit = FactReference("participant", None, "people/self")
    pending = FactReference("place", "the studio", None, "Studio", "not found", ("p1",))
    body = "- Historical.\n  <!-- odyssey:fact request=OLD ordinal=0 -->\n\n" + render_atomic_facts(
        ("New fact.",),
        "NEW",
        (0,),
        "2026-10-02",
        capture_heading=False,
        references_by_fact=((implicit, pending),),
    )
    parsed = parse_atomic_facts(body)
    assert parsed[0].references == ()
    assert parsed[1].references == (implicit, pending)
    assert parsed[1].pending_references == (pending,)
    assert parsed[1].references[0].mention is None
    assert parsed[1].references[0].target_id == "people/self"
    assert parsed[1].references[0].pending is False
    assert parsed[1].references[1].pending is True
    assert parsed[1].references[1].candidate_ids == ("p1",)


def test_reference_metadata_escapes_comment_and_wiki_markup_in_values() -> None:
    reference = FactReference(
        "entity", "[[x|<b>-- >]]", None, "<script>--[[open]]", "candidate description", ("a<!--x",)
    )
    rendered = render_atomic_facts(
        ("Fact.",),
        "R",
        (0,),
        "2026-10-02",
        capture_heading=False,
        references_by_fact=((reference,),),
    )
    assert "<!--x" not in rendered and "<script>" not in rendered and "[[open]]" not in rendered
    assert parse_atomic_facts(rendered)[0].references == (reference,)


def test_reference_span_moves_and_removes_as_one_exact_block() -> None:
    reference = FactReference("person", "Marta", "people/marta")
    source = append_atomic_facts(
        "",
        ("Works with Marta.",),
        "R",
        (0,),
        "2026-10-02",
        capture_heading=False,
        references_by_fact=((reference,),),
    )
    fact = parse_atomic_facts(source)[0]
    exact_block = source[fact.start : fact.end]
    moved = append_atomic_block("", exact_block, None)
    assert moved == exact_block
    assert parse_atomic_facts(moved)[0].references == (reference,)
    assert remove_atomic_fact(source, fact) == ""


def test_append_atomic_facts_accepts_parallel_reference_tuples() -> None:
    reference = FactReference("project", "Nébula", None, candidate_ids=("projects/nebula",))
    body = append_atomic_facts(
        "",
        ("Works on Nébula.",),
        "R",
        (0,),
        "2026-10-02",
        capture_heading=False,
        references_by_fact=((reference,),),
    )
    assert parse_atomic_facts(body)[0].references == (reference,)


def test_metadata_only_replace_preserves_locator_and_text() -> None:
    original = FactReference("person", "Marta", None)
    replacement = FactReference("person", None, "people/marta")
    body = render_atomic_facts(
        ("Works with Marta.",), "R", (7,), "2026-10-02", references_by_fact=((original,),)
    )
    fact = parse_atomic_facts(body)[0]
    updated = replace_atomic_fact(body, fact, fact.text, (replacement,))
    changed = parse_atomic_facts(updated)[0]
    assert changed.text == fact.text and changed.locator == fact.locator
    assert changed.references == (replacement,)


@pytest.mark.parametrize("index", [0, 1])
@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_metadata_add_and_remove_preserves_adjacent_facts(index, newline) -> None:
    original = render_atomic_facts(("First.", "Second."), "R", (0, 1), "2026-10-02")
    original = original.replace("\n", newline)
    selected = parse_atomic_facts(original)[index]
    reference = FactReference("participant", None, "self-id")
    updated = replace_atomic_fact(original, selected, selected.text, (reference,))
    facts = parse_atomic_facts(updated)
    assert [fact.text for fact in facts] == ["First.", "Second."]
    assert [fact.locator for fact in facts] == ["R:0", "R:1"]
    assert facts[index].references == (reference,)
    assert not facts[1 - index].references
    assert replace_atomic_fact(updated, facts[index], selected.text, ()) == original


def test_replace_text_requires_explicit_reference_replacement_and_keeps_locator() -> None:
    reference = FactReference("person", "Marta", "people/marta")
    body = render_atomic_facts(
        ("Works with Marta.",), "R", (7,), "2026-10-02", references_by_fact=((reference,),)
    )
    fact = parse_atomic_facts(body)[0]
    with pytest.raises(AtomicFactError):
        replace_atomic_fact(body, fact, "Works with Iris.")
    new_reference = FactReference("person", "Iris", "people/iris")
    updated = replace_atomic_fact(body, fact, "Works with Iris.", (new_reference,))
    changed = parse_atomic_facts(updated)[0]
    assert changed.text == "Works with Iris." and changed.locator == fact.locator
    assert changed.references == (new_reference,)


@pytest.mark.parametrize(
    "metadata",
    [
        "<!-- odyssey:refs {bad} -->",
        '<!-- odyssey:refs {"v":2,"references":[]} -->',
        '<!-- odyssey:refs {"v":1,"references":[]} -->',
    ],
)
def test_malformed_or_detached_reserved_reference_markers_fail(metadata: str) -> None:
    with pytest.raises(AtomicFactError):
        parse_atomic_facts(metadata)
    with pytest.raises(AtomicFactError):
        parse_atomic_facts(f"- Fact.\n  <!-- odyssey:fact request=R ordinal=0 -->\n{metadata}")


def test_historical_render_remains_byte_identical_without_references() -> None:
    assert render_atomic_facts(("Fact.",), "R", (0,), "2026-10-02") == (
        "# Added 02-10-2026\n- Fact.\n  <!-- odyssey:fact request=R ordinal=0 -->"
    )
