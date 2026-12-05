"""Provider-free Slice 1 coverage for Markdown-grounded relationship evidence."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from odyssey_core.atomic_facts import render_atomic_facts
from odyssey_core.notes import Note, serialize_note
from odyssey_core.relationship_evidence import (
    EvidenceDirection,
    RelationshipEvidenceProjector,
    TargetProjectionStatus,
)
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def schema() -> dict:
    """Inject the canonical synthetic test schema used by Core validators."""
    return json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )


def write(
    vault: Path,
    path: str,
    note_id: str,
    name: str,
    body: str,
    *,
    updated: str = "2026-09-23T00:00:00Z",
    note_type: str = "person",
    properties: dict[str, object] | None = None,
) -> None:
    """Write one schema-valid disposable canonical Markdown fixture."""
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        serialize_note(
            Note(
                {
                    "id": note_id,
                    "name": name,
                    "type": note_type,
                    "created_at": "2026-01-01T00:00:00Z",
                    "updated_at": updated,
                    "created_by": {"human": None, "app": "test"},
                    "updated_by": {"human": None, "app": "test"},
                    "revision": 1,
                    "schema_version": 3,
                    "aliases": [],
                    "tags": [],
                    **(properties or {}),
                },
                body,
            )
        ),
        encoding="utf-8",
    )


def projector(vault: Path, schema: dict) -> RelationshipEvidenceProjector:
    """Build the Slice 1 projector against a disposable authoritative vault."""
    return RelationshipEvidenceProjector(VaultRepository(vault), schema)


def fact(body: str, request: str = "fixture", ordinal: int = 0) -> str:
    """Render one canonical, marker-addressable fact fixture."""
    return render_atomic_facts((body,), request, (ordinal,), "2026-09-23")


def test_unique_singular_target_uses_one_current_literal_link_hop(
    tmp_path: Path, schema: dict
) -> None:
    """Resolve Chloe from Edgar's fact without inventing a relation-named identity or second hop."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write(vault, "people/chloe.md", "chloe", "Chloe", fact("Chloe conoce a [[Marta]]."))
    write(vault, "people/marta.md", "marta", "Marta", "")
    write(vault, "people/edgar.md", "edgar", "Edgar", fact("Mi hija es [[Chloe]]."))

    evidence = projector(vault, schema)
    source_fact = evidence.facts_for_source("edgar")[0]
    result = evidence.project_targets("edgar", source_fact.locator)

    assert result.status is TargetProjectionStatus.COMPLETE
    assert result.complete is True
    assert result.unique_target and result.unique_target.id == "chloe"
    assert [(target.id, target.path) for target in result.targets] == [("chloe", "people/chloe.md")]
    assert [item.target.id for item in result.evidence] == ["chloe"]
    assert result.evidence[0].direction is EvidenceDirection.OUTGOING
    assert "hija" not in {target.id for target in result.targets}
    assert "marta" not in {target.id for target in result.targets}
    assert result.fact and result.fact.source.source_hash == result.source.source_hash

    write(
        vault,
        "people/edgar.md",
        "edgar",
        "Edgar",
        fact("Mi hija es [[Chloe]].") + "\n\n" + fact("Edgar vive en Madrid.", "edgar", 1),
    )
    stale_fact = projector(vault, schema).project_targets("edgar", source_fact.locator)
    assert stale_fact.status is TargetProjectionStatus.FACT_UNAVAILABLE


def test_request_snapshot_reuses_one_validated_markdown_read(
    tmp_path: Path, schema: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Share one authoritative snapshot across candidate and target projections in a request."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write(vault, "people/chloe.md", "chloe", "Chloe", "")
    write(vault, "people/edgar.md", "edgar", "Edgar", fact("Edgar conoce a [[Chloe]]."))
    repository = VaultRepository(vault)
    original = repository.list_markdown_paths
    calls = 0

    def counted_paths() -> tuple[str, ...]:
        nonlocal calls
        calls += 1
        return original()

    monkeypatch.setattr(repository, "list_markdown_paths", counted_paths)
    evidence = RelationshipEvidenceProjector.from_current_markdown(repository, schema)

    candidates = evidence.project_entity_evidence_candidates("edgar")
    assert candidates is not None
    assert [item.target.id for item in candidates.outgoing] == ["chloe"]
    source_fact = candidates.outgoing[0].fact
    targets = evidence.project_targets("edgar", source_fact.locator)

    assert targets.complete is True
    assert [item.id for item in targets.targets] == ["chloe"]
    assert calls == 1


def test_exact_link_occurrence_requires_one_current_path_or_basename_target(
    tmp_path: Path, schema: dict
) -> None:
    """Resolve only an exact literal span and reject ambiguous, invalid, or deleted targets."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write(vault, "people/target.md", "path-target", "Target", "")
    write(vault, "projects/unique.md", "basename-target", "Unique", "")
    write(vault, "people/shared.md", "shared-person", "Shared", "")
    write(vault, "projects/shared.md", "shared-project", "Shared", "")
    source_text = "[[people/target]], [[unique]], [[shared]]"
    write(vault, "people/source.md", "source", "Source", fact(source_text))

    evidence = projector(vault, schema)
    source_fact = evidence.facts_for_source("source")[0]
    path_start = source_fact.text.index("[[people/target]]")
    unique_start = source_fact.text.index("[[unique]]")
    shared_start = source_fact.text.index("[[shared]]")

    assert (
        evidence.resolve_link_occurrence(
            "source", source_fact.locator, path_start, path_start + len("[[people/target]]")
        ).id
        == "path-target"
    )
    assert (
        evidence.resolve_link_occurrence(
            "source", source_fact.locator, unique_start, unique_start + len("[[unique]]")
        ).id
        == "basename-target"
    )
    assert (
        evidence.resolve_link_occurrence(
            "source", source_fact.locator, shared_start, shared_start + len("[[shared]]")
        )
        is None
    )
    assert evidence.resolve_link_occurrence("source", source_fact.locator, -1, 1) is None
    assert evidence.resolve_link_occurrence("source", source_fact.locator, 0, 1) is None

    (vault / "projects" / "unique.md").unlink()
    assert (
        projector(vault, schema).resolve_link_occurrence(
            "source", source_fact.locator, unique_start, unique_start + len("[[unique]]")
        )
        is None
    )


def test_retired_path_remains_a_basename_collision_for_occurrences_and_evidence(
    tmp_path: Path, schema: dict
) -> None:
    """Never redirect a basename link to its remaining active homonym after soft deletion."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write(vault, "people/ada.md", "people-ada", "Ada", "")
    write(vault, "archive/ada.md", "archive-ada", "Archived Ada", "")
    source = fact("[[ada]] and [[people/ada]] and [[archive/ada]].")
    write(vault, "projects/source.md", "source", "Source", source, note_type="project")

    retired = Note(
        {"id": "people-ada", "name": "Ada", "type": "person",
         "created_at": "2026-01-01T00:00:00Z", "updated_at": "2026-09-23T00:00:00Z",
         "created_by": {"human": None, "app": "test"},
         "updated_by": {"human": None, "app": "test"}, "revision": 2,
         "schema_version": 3, "aliases": [], "tags": [], "deleted": True}, "")
    (vault / "people/ada.md").write_text(serialize_note(retired), encoding="utf-8")
    evidence = projector(vault, schema)
    source_fact = evidence.facts_for_source("source")[0]
    links = [(token, source_fact.text.index(token)) for token in
             ("[[ada]]", "[[people/ada]]", "[[archive/ada]]")]
    resolved = [evidence.resolve_link_occurrence("source", source_fact.locator, start,
                 start + len(token)) for token, start in links]

    assert [item.id if item else None for item in resolved] == [None, None, "archive-ada"]
    projection = evidence.project_targets("source", source_fact.locator)
    assert projection.status is TargetProjectionStatus.INCOMPLETE
    assert projection.targets == ()


def test_deleted_link_targets_are_inactive_not_unknown_or_current(
    tmp_path: Path, schema: dict
) -> None:
    """Distinguish known tombstones from broken links without treating them as active identities."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write(vault, "people/cloe.md", "cloe", "Cloe", "")
    write(
        vault,
        "people/retired.md",
        "retired",
        "Retired",
        "",
        properties={"deleted": True},
    )
    write(
        vault,
        "people/edgar.md",
        "edgar",
        "Edgar",
        fact("Mis hijas son [[people/cloe|Cloe]] y [[people/retired|Retired]]."),
    )

    evidence = projector(vault, schema)
    source_fact = evidence.facts_for_source("edgar")[0]
    projection = evidence.project_targets("edgar", source_fact.locator)

    assert projection.status is TargetProjectionStatus.INACTIVE_TARGETS
    assert projection.complete is False
    assert [target.id for target in projection.targets] == ["cloe"]
    assert [item.target.id for item in projection.evidence] == ["cloe"]


def test_complete_finite_set_preserves_literal_order_and_rejects_partial_members(
    tmp_path: Path, schema: dict
) -> None:
    """Return all grounded participants or an empty incomplete result when one link is stale."""
    vault = tmp_path / "vault"
    vault.mkdir()
    for note_id, name in (("marta", "Marta"), ("juan", "Juan"), ("pedro", "Pedro")):
        write(vault, f"people/{note_id}.md", note_id, name, "")
    write(
        vault,
        "events/visit.md",
        "visit",
        "Visita",
        fact("Asistieron [[Marta]], [[Juan]] y [[Pedro]]."),
        note_type="project",
    )
    evidence = projector(vault, schema)
    source_fact = evidence.facts_for_source("visit")[0]
    complete = evidence.project_targets("visit", source_fact.locator)
    assert complete.complete is True
    assert complete.unique_target is None
    assert [target.id for target in complete.targets] == ["marta", "juan", "pedro"]

    (vault / "people" / "pedro.md").unlink()
    incomplete = projector(vault, schema).project_targets("visit", source_fact.locator)
    assert incomplete.status is TargetProjectionStatus.INCOMPLETE
    assert incomplete.complete is False
    assert incomplete.targets == ()
    assert incomplete.evidence == ()


def test_malformed_or_ambiguous_literal_links_fail_closed(tmp_path: Path, schema: dict) -> None:
    """Reject a selected fact when its literal target cannot identify one stable note."""
    ambiguous_vault = tmp_path / "ambiguous"
    ambiguous_vault.mkdir()
    write(ambiguous_vault, "people/chloe.md", "chloe-person", "Chloe", "")
    write(ambiguous_vault, "projects/chloe.md", "chloe-project", "Chloe project", "")
    write(ambiguous_vault, "people/edgar.md", "edgar", "Edgar", fact("Mi hija es [[Chloe]]."))
    ambiguous_source = projector(ambiguous_vault, schema).facts_for_source("edgar")[0]
    ambiguous = projector(ambiguous_vault, schema).project_targets(
        "edgar", ambiguous_source.locator
    )
    assert ambiguous.status is TargetProjectionStatus.INCOMPLETE
    assert ambiguous.targets == ()

    malformed_vault = tmp_path / "malformed"
    malformed_vault.mkdir()
    write(malformed_vault, "people/edgar.md", "edgar", "Edgar", fact("Mi hija es [[Chloe]."))
    malformed_source = projector(malformed_vault, schema).facts_for_source("edgar")[0]
    malformed = projector(malformed_vault, schema).project_targets(
        "edgar", malformed_source.locator
    )
    assert malformed.status is TargetProjectionStatus.INCOMPLETE
    assert malformed.targets == ()


def test_entity_evidence_candidates_keep_later_relevant_backlinks_and_reground_discovery(
    tmp_path: Path, schema: dict
) -> None:
    """Surface fact snippets, never whole source notes, and reject stale backlink candidates."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write(vault, "people/airbus.md", "airbus", "Airbus", "")
    write(
        vault,
        "people/oriol.md",
        "oriol",
        "Oriol",
        fact("Oriol vive en Barcelona.") + "\n\n" + fact("Oriol conoce a [[Airbus]].", "oriol", 1),
    )
    write(
        vault,
        "people/meritxell.md",
        "meritxell",
        "Meritxell",
        fact("Mi hermano [[Oriol]] trabaja en Airbus.") + "\n\nProsa que no debe entrar completa.",
    )
    write(vault, "people/stale.md", "stale", "Stale", fact("Antes enlazaba a [[Oriol]]."))
    for index in range(8):
        write(
            vault,
            f"people/link-{index}.md",
            f"link-{index}",
            f"Link {index}",
            fact(f"Mención {index} de [[Oriol]].", f"many-{index}"),
        )

    candidates = projector(vault, schema).project_entity_evidence_candidates("oriol")
    assert candidates is not None
    assert candidates.entity.path == "people/oriol.md"
    assert [(item.direction, item.fact.text, item.target) for item in candidates.direct] == [
        (EvidenceDirection.DIRECT, "Oriol vive en Barcelona.", None)
    ]
    assert len(candidates.incoming) == 10
    assert all(
        "Prosa que no debe entrar completa" not in item.fact.text for item in candidates.incoming
    )
    meritxell_index = next(
        index
        for index, item in enumerate(candidates.incoming)
        if item.fact.source.id == "meritxell"
    )
    assert meritxell_index > 6
    meritxell = candidates.incoming[meritxell_index]
    assert meritxell.fact.text == "Mi hermano [[Oriol]] trabaja en Airbus."
    assert meritxell.fact.source.path == "people/meritxell.md"
    assert meritxell.fact.source.source_hash
    assert [(item.direction, item.target.id) for item in candidates.outgoing] == [
        (EvidenceDirection.OUTGOING, "airbus")
    ]

    write(vault, "people/stale.md", "stale", "Stale", fact("Ya no enlaza a [[Airbus]]."))
    stale_only = projector(vault, schema).project_entity_evidence_candidates(
        "oriol", discovered_backlink_source_ids=("stale",)
    )
    assert stale_only is not None
    assert stale_only.incoming == ()


def test_entity_evidence_candidates_preserve_late_backlinks_and_never_return_whole_notes(
    tmp_path: Path, schema: dict
) -> None:
    """Keep every grounded one-hop backlink for a later request-aware selector."""
    vault = tmp_path / "vault"
    vault.mkdir()
    write(vault, "people/target.md", "target", "Target", "")
    for index in range(137):
        write(
            vault,
            f"people/source-{index:02d}.md",
            f"source-{index:02d}",
            f"Source {index:02d}",
            fact(f"Hecho {index:02d} sobre [[Target]].", f"source-{index:02d}")
            + "\n\nTexto de nota completa que no es un snippet.",
        )
    write(
        vault,
        "people/zz-relevant.md",
        "zz-relevant",
        "Relevant",
        fact("Mi hermano [[Target]] trabaja en Airbus.", "relevant")
        + "\n\nTexto de nota completa que no es un snippet.",
    )

    evidence = projector(vault, schema)
    first = evidence.project_entity_evidence_candidates("target")
    second = evidence.project_entity_evidence_candidates("target")

    assert first is not None and second is not None
    assert len(first.incoming) == 138
    expected_ids = sorted([*[f"source-{index:02d}" for index in range(137)], "zz-relevant"])
    assert [item.fact.source.id for item in first.incoming] == expected_ids
    assert [item.fact.source.id for item in second.incoming] == expected_ids
    assert (
        first.incoming.index(
            next(item for item in first.incoming if item.fact.source.id == "source-64")
        )
        > 64
    )
    assert first.incoming[-1].fact.text == "Mi hermano [[Target]] trabaja en Airbus."
    assert all("Texto de nota completa" not in item.fact.text for item in first.incoming)
    assert all(item.target and item.target.id == "target" for item in first.incoming)
