"""Regression (29/12): repairing a mention that was linked to a homonym, with existing tools only.

Origin: user, DEV 29/12 (screenshots; no personal traces read). A person introduced as «primo de
mi pareja» was linked to another person's note with the same name, and an earlier mention in a
list of cousins and partners also. The live diagnosis (`identity-homonym-introduction-20261229`)
shows that a wrong earlier link is later read as recorded support (variant V2), so the repair is
on the data: unlink the inline wrong target and anchor the same fragment to the right note.

Oracle by consequences, synthetic and offline (no AI):
- the visible wording of the fact never changes;
- the homonym loses the link and the right person gains it;
- the other links of the fact stay as they were.
"""

from __future__ import annotations

from odyssey_core.atomic_facts import append_atomic_facts, parse_atomic_facts
from odyssey_core.notes import parse_note
from tests.core.test_direct_note_mutations import NOW, build, mutation_tokens, write

PATH = "events/cena.md"
WORDING = (
    "Vinieron [[people/begona|Begoña]] y [[people/iago|Iago]] con sus parejas, "
    "y también [[people/adrian-cano|Adrián]], primo de mi pareja."
)


def _fact(repository):
    return parse_atomic_facts(parse_note(repository.read_text(PATH)).content)[0]


def test_a_mention_linked_to_a_homonym_is_moved_to_the_right_person(tmp_path) -> None:
    repository, _notes, service, _schema = build(tmp_path)
    for slug, name in (("begona", "Begoña"), ("iago", "Iago"), ("adrian-cano", "Adrián Cano")):
        write(repository.root, f"people/{slug}.md", slug, name, "")
    write(repository.root, "people/adrian-nuevo.md", "adrian-nuevo", "Adrián", "")
    write(
        repository.root,
        PATH,
        "cena",
        "Cena",
        append_atomic_facts("", (WORDING,), "web-homonym", (0,), NOW),
    )
    locator = _fact(repository).locator

    revision, source_hash = mutation_tokens(repository, PATH)
    service.update_fact_reference(
        note_id="cena",
        fact_locator=locator,
        reference_index=None,
        target_id=None,
        inline_target_id="adrian-cano",
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="repair-unlink",
        actor="test",
        now=NOW,
    )
    revision, source_hash = mutation_tokens(repository, PATH)
    service.anchor_fact_span(
        note_id="cena",
        fact_locator=locator,
        mention="Adrián",
        target_id="adrian-nuevo",
        expected_revision=revision,
        expected_source_hash=source_hash,
        request_id="repair-anchor",
        actor="test",
        now=NOW,
    )

    fact = _fact(repository)
    assert fact.text == WORDING.replace("people/adrian-cano", "people/adrian-nuevo")
    assert all(ref.target_id != "adrian-cano" for ref in fact.references)
