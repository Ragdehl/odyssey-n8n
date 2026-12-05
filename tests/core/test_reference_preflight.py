"""Deterministic Phase 16.5B identity preflight coverage."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

import odyssey_core.reference_preflight as reference_preflight
from odyssey_core import (
    KnowledgeReference,
    KnowledgeUnit,
    ReferencePreflightError,
    SelectionCriteria,
    WriteAction,
    WriteTargetOutcome,
    find_exact_entity_candidates,
    preflight_write_action,
)
from odyssey_core.clarification import ClarificationChoice, evidence_digest
from odyssey_core.notes import Note, serialize_note
from odyssey_core.storage import VaultRepository
from odyssey_core.write_target import WriteTargetDecision

ROOT = Path(__file__).resolve().parents[2]


class EmptyIndex:
    """Provide no semantic candidates without loading a model."""

    def find_candidates(self, *args: object, **kwargs: object) -> tuple[object, ...]:
        """Return an empty deterministic candidate set."""
        return ()


class EmptyEmbedder:
    """Satisfy the injected resolver boundary for CREATE-only tests."""

    model_name = "test"
    model_version = "1"


class NoReasoner:
    """Fail if preflight unexpectedly reaches contextual model reasoning."""

    def resolve(self, request: object) -> object:
        """Reject an unexpected contextual call."""
        raise AssertionError("preflight test unexpectedly called a reasoner")


class UnresolvedReasoner:
    """Return an explicit unresolved contextual result for ambiguity tests."""

    def resolve(self, request: object) -> tuple[dict[str, object], dict[str, int]]:
        """Abstain while preserving the resolver candidate set."""
        return {"outcome": "UNRESOLVED", "id": None, "ambiguous_ids": []}, {"output_tokens": 0}


def unit(
    query: str,
    *,
    entity: str | None = None,
    note_type: str = "person",
    facts=("fact",),
    refs=(),
    reference_lookup_only: bool = False,
    type_explicit: bool | None = None,
):
    """Build the validated-shaped unit used by deterministic preflight cases."""
    return KnowledgeUnit(
        SelectionCriteria(entity, query, note_type, (), None, type_explicit=type_explicit),
        "record",
        (),
        (),
        tuple(facts),
        tuple(refs),
        reference_lookup_only=reference_lookup_only,
    )


def action(*units: KnowledgeUnit) -> WriteAction:
    """Build an ordered write action from its units."""
    return WriteAction(tuple(units))


def run(vault: Path, schema: dict[str, Any], value: WriteAction, *, ids=None, reasoner=None):
    """Run preflight with local no-op dependencies and an optional deterministic allocator."""
    kwargs = {}
    if ids is not None:
        kwargs["id_allocator"] = iter(ids).__next__
    return preflight_write_action(
        value,
        repository=VaultRepository(vault),
        schema=schema,
        semantic_index=EmptyIndex(),
        embedder=EmptyEmbedder(),
        contextual_reasoner=reasoner or NoReasoner(),
        semantic_limit=5,
        **kwargs,
    )


@pytest.fixture
def schema() -> dict[str, Any]:
    """Load the canonical schema."""
    return json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def write_existing(vault: Path, path: str, name: str = "Marta") -> None:
    """Write one valid existing note fixture without exposing personal vault data."""
    value = Note(
        {
            "id": "existing-marta",
            "name": name,
            "type": "person",
            "created_at": "2026-08-25T10:00:00Z",
            "updated_at": "2026-08-25T10:00:00Z",
            "created_by": {"human": None, "app": "test"},
            "updated_by": {"human": None, "app": "test"},
            "revision": 1,
            "schema_version": 3,
        },
        "fact",
    )
    target = vault / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(serialize_note(value), encoding="utf-8")


def test_duplicate_preallocated_names_require_clarification_without_writing(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """Two planned creates with the same name may be one identity or homonyms."""
    results = run(
        tmp_path,
        schema,
        action(unit("Nora", entity="Nora"), unit("nora", entity="nora")),
        ids=("first-id", "second-id"),
    )
    assert [result.outcome for result in results] == [
        WriteTargetOutcome.NEEDS_CLARIFICATION,
        WriteTargetOutcome.NEEDS_CLARIFICATION,
    ]
    assert all(result.reason == "ambiguous_existing_target" for result in results)
    assert list(tmp_path.rglob("*.md")) == []


def test_same_name_with_distinct_explicit_schema_types_can_be_created(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """Explicit distinct canonical types distinguish two same-label identities."""
    schema["types"].append({"id": "orbital_project", "name": "Orbital project", "properties": []})
    results = run(
        tmp_path,
        schema,
        action(
            unit("Orion", entity="Orion", note_type="orbital_project", type_explicit=True),
            unit("Orion", entity="Orion", note_type="person", type_explicit=True),
        ),
        ids=("project-id", "person-id"),
    )
    assert [result.outcome for result in results] == [
        WriteTargetOutcome.CREATE,
        WriteTargetOutcome.CREATE,
    ]
    assert [result.path for result in results] == [
        "Orion - project-id.md",
        "Orion - person-id.md",
    ]
    assert list(tmp_path.rglob("*.md")) == []


def test_create_preallocates_full_uuid_and_entity_name(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """Use target.entity and preserve every UUID character in the creation path."""
    result = run(
        tmp_path,
        schema,
        action(unit("Marta query", entity="Marta García")),
        ids=["550e8400-e29b-41d4-a716-446655440000"],
    )
    assert result[0].outcome is WriteTargetOutcome.CREATE
    assert result[0].canonical_name == "Marta García"
    assert result[0].stable_id == "550e8400-e29b-41d4-a716-446655440000"
    assert result[0].path == "Marta García - 550e8400-e29b-41d4-a716-446655440000.md"


def test_creates_without_entity_with_same_query_require_clarification(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """Allocated IDs alone do not establish two distinct identities for one name."""
    result = run(
        tmp_path,
        schema,
        action(unit("Marta García"), unit("Marta García")),
        ids=["id-one", "id-two"],
    )
    assert all(item.outcome is WriteTargetOutcome.NEEDS_CLARIFICATION for item in result)
    assert all(item.path is None for item in result)


def test_existing_target_reuses_id_path_and_metadata_name(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """Return authoritative existing physical and canonical identities for UPDATE."""
    write_existing(tmp_path, "people/Marta García - old.md", "Marta García López")
    result = run(tmp_path, schema, action(unit("Marta García López", entity="Marta García López")))
    assert result[0].outcome is WriteTargetOutcome.UPDATE
    assert (result[0].stable_id, result[0].path, result[0].canonical_name) == (
        "existing-marta",
        "people/Marta García - old.md",
        "Marta García López",
    )


def test_create_reference_target_is_preflighted_once_before_any_write(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """Preflight reference-only targets and leave all markers/source files untouched."""
    target = unit(
        "Faro", entity="Faro", note_type="project", facts=(), reference_lookup_only=True
    )
    document = unit(
        "Project brief",
        note_type="document",
        facts=("Mentions {{ref:0}}.",),
        refs=(KnowledgeReference(0, "project", "Faro"),),
    )
    result = run(tmp_path, schema, action(target, document), ids=["project-id", "document-id"])
    assert [item.outcome for item in result] == [
        WriteTargetOutcome.CREATE,
        WriteTargetOutcome.CREATE,
    ]
    assert result[0].stable_id == "project-id"
    assert result[1].stable_id == "document-id"
    assert list(tmp_path.rglob("*.md")) == []
    assert target.facts == ()
    assert document.facts == ("Mentions {{ref:0}}.",)


def test_semantic_reference_lookup_creates_missing_typed_identity_as_empty_note(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """Preflight an absent, singular schema-typed reference for an empty identity note."""
    lookup = KnowledgeUnit(
        SelectionCriteria("Faro", "el proyecto Faro", "project", (), None),
        "record",
        (),
        (),
        (),
        (),
        reference_lookup_only=True,
    )
    result = run(tmp_path, schema, action(lookup), ids=["project-faro-id"])
    assert result[0].outcome is WriteTargetOutcome.CREATE
    assert result[0].stable_id == "project-faro-id"
    assert result[0].reference_only is True
    assert list(tmp_path.rglob("*.md")) == []


def test_semantic_reference_description_does_not_authorize_new_identity_note(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """Keep an unresolvable description in clarification without creating an identity."""
    lookup = KnowledgeUnit(
        SelectionCriteria(None, "una identidad descrita por su relación", "person", (), None),
        "record",
        (),
        (),
        (),
        (),
        reference_lookup_only=True,
    )
    result = run(tmp_path, schema, action(lookup), ids=["must-not-be-used"])
    assert result[0].outcome is WriteTargetOutcome.NEEDS_CLARIFICATION
    assert result[0].reason == "unresolved_existing_reference"
    assert result[0].reference_only is True
    assert result[0].stable_id is None
    assert list(tmp_path.rglob("*.md")) == []


def test_semantic_reference_lookup_without_type_stays_fail_closed(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """Do not invent a canonical note type for unresolved wording that has none."""
    lookup = KnowledgeUnit(
        SelectionCriteria(None, "los lunes", None, (), None),
        "record",
        (),
        (),
        (),
        (),
        reference_lookup_only=True,
    )
    result = run(tmp_path, schema, action(lookup), ids=["must-not-be-used"])
    assert result[0].outcome is WriteTargetOutcome.NEEDS_CLARIFICATION
    assert result[0].reason == "unresolved_existing_reference"
    assert result[0].reference_only is True
    assert result[0].stable_id is None
    assert list(tmp_path.rglob("*.md")) == []


def test_semantic_reference_lookup_reuses_one_exact_existing_note(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """Reuse a canonical exact match and mark the synthetic unit as reference-only."""
    write_existing(tmp_path, "people/Marta.md")
    lookup = KnowledgeUnit(
        SelectionCriteria("Marta", "Marta", "person", (), None),
        "record",
        (),
        (),
        (),
        (),
        reference_lookup_only=True,
    )
    result = run(tmp_path, schema, action(lookup))
    assert result[0].outcome is WriteTargetOutcome.UPDATE
    assert result[0].stable_id == "existing-marta"
    assert result[0].reference_only is True


def test_atlas_bound_reference_reuses_stable_id_without_resolving_again(
    tmp_path: Path, schema: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Revalidate Atlas's stable identity and skip a second semantic resolution."""
    write_existing(tmp_path, "people/Marta.md")
    monkeypatch.setattr(
        reference_preflight,
        "decide_write_target",
        lambda *args, **kwargs: pytest.fail("Atlas identity was resolved a second time"),
    )
    lookup = unit("Marta", entity="Marta", facts=("Marta added a fact." ,))
    result = preflight_write_action(
        action(lookup),
        repository=VaultRepository(tmp_path),
        schema=schema,
        semantic_index=EmptyIndex(),
        embedder=EmptyEmbedder(),
        contextual_reasoner=NoReasoner(),
        semantic_limit=5,
        atlas_bindings={0: "existing-marta"},
    )
    assert result[0].outcome is WriteTargetOutcome.UPDATE
    assert result[0].stable_id == "existing-marta"
    assert result[0].reference_only is False


def test_atlas_binding_revalidates_explicit_type_before_material_target_use(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """A stale or inconsistent Atlas target cannot bypass the declared type contract."""
    write_existing(tmp_path, "people/Marta.md")
    wrong_type = unit("Marta", entity="Marta", note_type="document", type_explicit=True)
    with pytest.raises(ReferencePreflightError, match="type changed"):
        preflight_write_action(
            action(wrong_type),
            repository=VaultRepository(tmp_path),
            schema=schema,
            semantic_index=EmptyIndex(),
            embedder=EmptyEmbedder(),
            contextual_reasoner=NoReasoner(),
            semantic_limit=5,
            atlas_bindings={0: "existing-marta"},
        )


def test_gaia_authorized_new_binding_skips_second_semantic_resolution(
    tmp_path: Path, schema: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        reference_preflight, "decide_write_target",
        lambda *args, **kwargs: pytest.fail("Atlas identity was resolved a second time"),
    )
    create = unit("New person", entity="New person", facts=(), type_explicit=True)
    result = preflight_write_action(
        WriteAction((create,), authorized_new_targets=((0, "New person", "person"),)),
        repository=VaultRepository(tmp_path), schema=schema,
        semantic_index=EmptyIndex(), embedder=EmptyEmbedder(),
        contextual_reasoner=NoReasoner(), semantic_limit=5,
        id_allocator=lambda: "new-person-id",
    )
    assert result[0].outcome is WriteTargetOutcome.CREATE
    assert result[0].stable_id == "new-person-id"


def test_gaia_authorized_new_binding_stops_if_exact_identity_appears(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    write_existing(tmp_path, "people/Marta.md")
    # A cross-type exact collision must still block Gaia's proposed identity.
    create = unit("Marta", entity="Marta", note_type="document", facts=(), type_explicit=True)
    with pytest.raises(ReferencePreflightError, match="state changed"):
        preflight_write_action(
            WriteAction((create,), authorized_new_targets=((0, "Marta", "document"),)),
            repository=VaultRepository(tmp_path), schema=schema,
            semantic_index=EmptyIndex(), embedder=EmptyEmbedder(),
            contextual_reasoner=NoReasoner(), semantic_limit=5,
        )


def test_clarified_write_regrounds_selected_identity_before_update(
    tmp_path: Path, schema: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A prior choice is only a hint; fresh resolution and unchanged Markdown authorize it."""
    write_existing(tmp_path, "people/Marta.md")
    repository = VaultRepository(tmp_path)
    guard = evidence_digest(repository.read_text("people/Marta.md"))
    monkeypatch.setattr(
        reference_preflight,
        "decide_write_target",
        lambda *args, **kwargs: WriteTargetDecision(
            WriteTargetOutcome.NEEDS_CLARIFICATION,
            reason="ambiguous_existing_target",
            candidate_note_ids=("existing-marta", "other-marta"),
        ),
    )
    kwargs = {
        "repository": repository,
        "schema": schema,
        "semantic_index": EmptyIndex(),
        "embedder": EmptyEmbedder(),
        "contextual_reasoner": NoReasoner(),
        "semantic_limit": 5,
        "clarification_choice": ClarificationChoice("existing-marta", guard),
    }
    result = preflight_write_action(action(unit("Marta", entity="Marta")), **kwargs)
    assert result[0].outcome is WriteTargetOutcome.UPDATE
    assert result[0].stable_id == "existing-marta"

    changed = repository.read_text("people/Marta.md").replace("fact", "changed fact")
    (tmp_path / "people/Marta.md").write_text(changed, encoding="utf-8")
    with pytest.raises(ReferencePreflightError, match="evidence changed"):
        preflight_write_action(action(unit("Marta", entity="Marta")), **kwargs)


def test_clarified_write_rejects_selection_no_longer_offered(
    tmp_path: Path, schema: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A changed candidate universe cannot turn a stale choice into mutation authority."""
    write_existing(tmp_path, "people/Marta.md")
    repository = VaultRepository(tmp_path)
    guard = evidence_digest(repository.read_text("people/Marta.md"))
    monkeypatch.setattr(
        reference_preflight,
        "decide_write_target",
        lambda *args, **kwargs: WriteTargetDecision(
            WriteTargetOutcome.NEEDS_CLARIFICATION,
            reason="ambiguous_existing_target",
            candidate_note_ids=("different-marta", "another-marta"),
        ),
    )
    with pytest.raises(ReferencePreflightError, match="no longer valid"):
        preflight_write_action(
            action(unit("Marta", entity="Marta")),
            repository=repository,
            schema=schema,
            semantic_index=EmptyIndex(),
            embedder=EmptyEmbedder(),
            contextual_reasoner=NoReasoner(),
            semantic_limit=5,
            clarification_choice=ClarificationChoice("existing-marta", guard),
        )


def test_mixed_update_and_create_preflight_is_ordered(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """Return one complete ordered table for existing and newly authorized targets."""
    write_existing(tmp_path, "people/Marta.md")
    result = run(
        tmp_path,
        schema,
        action(unit("Marta", entity="Marta"), unit("Faro", note_type="project")),
        ids=["project-full-id"],
    )
    assert [item.outcome for item in result] == [
        WriteTargetOutcome.UPDATE,
        WriteTargetOutcome.CREATE,
    ]
    assert result[0].stable_id == "existing-marta"
    assert result[0].path == "people/Marta.md"
    assert result[1].path == "Faro - project-full-id.md"


def test_ambiguous_target_preserves_candidates_without_path(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """Return clarification and candidate IDs when exact identity remains ambiguous."""
    write_existing(tmp_path, "people/Marta A.md", "Marta")
    second = tmp_path / "people/Marta B.md"
    second.write_text(
        serialize_note(
            Note(
                {
                    "id": "existing-marta-2",
                    "name": "Marta",
                    "type": "person",
                    "created_at": "2026-08-25T10:00:00Z",
                    "updated_at": "2026-08-25T10:00:00Z",
                    "created_by": {"human": None, "app": "test"},
                    "updated_by": {"human": None, "app": "test"},
                    "revision": 1,
                    "schema_version": 3,
                },
                "fact",
            )
        ),
        encoding="utf-8",
    )
    result = run(
        tmp_path, schema, action(unit("Marta", entity="Marta")), reasoner=UnresolvedReasoner()
    )
    assert result[0].outcome is WriteTargetOutcome.NEEDS_CLARIFICATION
    assert result[0].candidate_note_ids == ("existing-marta", "existing-marta-2")
    assert result[0].path is None


def test_duplicate_existing_id_fails_closed(tmp_path: Path, schema: dict[str, Any]) -> None:
    """Reject a resolved identity whose stable ID occurs in multiple validated notes."""
    write_existing(tmp_path, "people/Marta A.md")
    duplicate = tmp_path / "people/Marta B.md"
    duplicate.write_text(
        (tmp_path / "people/Marta A.md")
        .read_text(encoding="utf-8")
        .replace('name: "Marta"', 'name: "Other"'),
        encoding="utf-8",
    )
    with pytest.raises(ReferencePreflightError, match="duplicated"):
        run(tmp_path, schema, action(unit("Marta", entity="Marta")))


@pytest.mark.parametrize(
    "name",
    [
        "What?",
        "What:",
        "What|",
        "What*",
        "What#",
        "What^",
        "What[",
        "What]",
        "What%",
        "What. ",
        "CON",
    ],
)
def test_creation_filename_is_windows_portable(
    tmp_path: Path, schema: dict[str, Any], name: str
) -> None:
    """Replace Windows-forbidden characters while retaining canonical metadata unchanged."""
    result = run(tmp_path, schema, action(unit(name, entity=name)), ids=["full-id"])
    assert result[0].canonical_name == name
    assert result[0].path is not None
    label = result[0].path.removesuffix(" - full-id.md")
    assert not any(character in label for character in '<>:"/\\|?*')
    assert not any(character in label for character in "#^[]%")
    assert not label.endswith((" ", "."))
    if name == "CON":
        assert label == "CON_"


def test_exact_identity_uses_current_name_not_stale_creation_label(
    tmp_path: Path, schema: dict[str, Any]
) -> None:
    """Resolve the current metadata name even when the creation filename is stale."""
    write_existing(tmp_path, "people/Marta García - old-id.md", "Marta García López")
    repository = VaultRepository(tmp_path)
    candidates = find_exact_entity_candidates(
        repository, schema, "Marta García López", type="person"
    )
    assert len(candidates) == 1
    assert candidates[0].primary_name == "Marta García López"
    assert find_exact_entity_candidates(repository, schema, "Marta García", type="person") == ()
