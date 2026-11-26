"""Provider-free semantic WRITE compiler coverage."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path

import pytest

from odyssey_core.context import ContextFilter
from odyssey_core.planner_capabilities import build_write_capabilities
from odyssey_core.reference_binding import render_reference_facts, validate_rendered_facts
from odyssey_core.reference_preflight import UnitTargetPreflight
from odyssey_core.request_planning import PropertyChange, TagChange
from odyssey_core.semantic_write import (
    ApplyTo,
    CandidateScope,
    CandidateScopeExtent,
    ExistingSource,
    IdentityBinding,
    IdentityIntent,
    IdentityPart,
    LiteralPart,
    SemanticFact,
    SemanticWriteCompileError,
    SemanticWriteIntent,
    SemanticWriteOperation,
    compile_semantic_write,
    decode_semantic_write_action,
    semantic_write_action_json_schema,
    semantic_write_schema_definitions,
)
from odyssey_core.write_target import WriteTargetOutcome

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def schema() -> dict:
    """Load the active schema whose existing validator remains compiler authority."""
    return json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def person(
    description: str,
    *,
    name: str | None = None,
    scope: CandidateScope | None = None,
    filters: tuple[ContextFilter, ...] = (),
) -> IdentityIntent:
    """Build one ordinary person identity for compact compiler tests."""
    return IdentityIntent(description, IdentityBinding.DESCRIBED, name, "person", filters, scope)


def scoped_self(
    member_query: str, extent: CandidateScopeExtent = CandidateScopeExtent.ONE_MEMBER
) -> CandidateScope:
    """Build one self-grounded candidate scope."""
    return CandidateScope(IdentityBinding.SELF, member_query, extent)


def scoped_existing(source: str, member_query: str) -> CandidateScope:
    """Build one non-recursive existing-source candidate scope."""
    return CandidateScope(ExistingSource(source), member_query, CandidateScopeExtent.ONE_MEMBER)


def fact(*parts: LiteralPart | IdentityPart) -> SemanticFact:
    """Build ordered stored wording with literal and visible identity parts."""
    return SemanticFact(parts)


def operation(
    target: IdentityIntent,
    *fact_values: SemanticFact,
    apply_to: ApplyTo = ApplyTo.ONE,
    intent: str = "record",
    properties: tuple[PropertyChange, ...] = (),
    tags: tuple[TagChange, ...] = (),
    destination_type: str | None = None,
) -> SemanticWriteOperation:
    """Build one semantic operation with concise defaults."""
    return SemanticWriteOperation(
        target, apply_to, intent, fact_values, properties, tags, destination_type
    )


def compile_one(schema: dict, *operations: SemanticWriteOperation):
    """Compile ordered operations through the public provider-free boundary."""
    return compile_semantic_write(SemanticWriteIntent(operations), schema)


def raw_identity(
    description: str = "Marta",
    *,
    binding: str = "described",
    direct_name: str | None = "Marta",
    note_type: str | None = "person",
    filters: list[dict] | None = None,
    candidate_scope: dict | None = None,
) -> dict:
    """Build one complete provider semantic identity object."""
    return {
        "description": description,
        "binding": binding,
        "direct_name": direct_name,
        "note_type": note_type,
        "type_explicit": False,
        "filters": filters or [],
        "candidate_scope": candidate_scope,
    }


def raw_operation(
    *,
    target: dict | None = None,
    apply_to: str = "one",
    facts: list[dict] | None = None,
) -> dict:
    """Build one complete provider semantic operation object."""
    return {
        "target": target or raw_identity(),
        "apply_to": apply_to,
        "intent": "record",
        "facts": facts
        if facts is not None
        else [{"parts": [{"kind": "literal", "text": "Lives in Lyon."}]}],
        "properties": [],
        "tag_changes": [],
        "destination_type": None,
    }


def raw_action(*operations: dict) -> dict:
    """Build one complete provider semantic write action."""
    return {"kind": "write", "operations": list(operations) or [raw_operation()]}


def test_simple_named_and_multiple_facts_lower_without_reference_plumbing(schema: dict) -> None:
    """Keep the lower-level compiler faithful to each operation it is given."""
    action = compile_one(
        schema,
        operation(
            person("Marta", name="Marta"),
            fact(LiteralPart("Trabaja en Toulouse.")),
            fact(LiteralPart("Prefiere"), LiteralPart(" "), LiteralPart("el tren.")),
        ),
    )

    unit = action.units[0]
    assert unit.target.entity == "Marta"
    assert unit.target.query == "Marta"
    assert unit.facts == ("Trabaja en Toulouse.", "Prefiere el tren.")
    assert unit.references == ()


def test_explicit_type_evidence_survives_decoding_and_reference_lowering(schema: dict) -> None:
    """Core receives explicit typing for both the owner and the linked participant."""
    owner = raw_identity("Orion", direct_name="Orion", note_type="project")
    owner["type_explicit"] = True
    participant = raw_identity("Ada", direct_name="Ada", note_type="person")
    participant["type_explicit"] = True
    action = raw_action(raw_operation(target=owner, facts=[{"parts": [
        {"kind": "literal", "text": "Associated with "},
        {"kind": "identity", "text": "Ada", "identity": participant},
    ]}]))
    compiled = compile_semantic_write(decode_semantic_write_action(action), schema)
    assert compiled.units[0].target.type_explicit is True
    reference_index = compiled.units[0].references[0].target_index
    assert compiled.units[reference_index].target.type_explicit is True


def test_repeated_owner_identity_keeps_strongest_type_evidence(schema: dict) -> None:
    """Different evidence annotations for one owner must not create a second identity."""
    owner = IdentityIntent("Ada", IdentityBinding.DESCRIBED, "Ada", "person", type_explicit=False)
    mention = IdentityIntent("Ada", IdentityBinding.DESCRIBED, "Ada", "person", type_explicit=True)
    compiled = compile_one(schema, operation(owner, fact(IdentityPart("Ada", mention), LiteralPart(" attended."))))
    assert len(compiled.units) == 1
    assert compiled.units[0].target.type_explicit is True
    assert compiled.units[0].references == ()


def test_legacy_identity_without_type_evidence_remains_unknown(schema: dict) -> None:
    """A missing legacy annotation must not be treated as evidence of inference."""
    owner = raw_identity("Orion", direct_name="Orion", note_type="project")
    del owner["type_explicit"]
    compiled = compile_semantic_write(decode_semantic_write_action(raw_action(raw_operation(target=owner))), schema)
    assert compiled.units[0].target.type_explicit is None


def test_repeated_participant_keeps_strongest_type_evidence(schema: dict) -> None:
    """Repeated declarations of the same participant share one strict lookup."""
    owner = IdentityIntent("Orion", IdentityBinding.DESCRIBED, "Orion", "project")
    inferred = IdentityIntent("Ada", IdentityBinding.DESCRIBED, "Ada", "person", type_explicit=False)
    explicit = IdentityIntent("Ada", IdentityBinding.DESCRIBED, "Ada", "person", type_explicit=True)
    action = compile_one(schema, operation(owner, fact(
        IdentityPart("Ada", inferred), LiteralPart(" and "), IdentityPart("Ada", explicit),
    )))
    assert len(action.units) == 2
    assert len(action.units[0].references) == 1
    assert action.units[action.units[0].references[0].target_index].target.type_explicit is True


def test_explicit_type_evidence_requires_a_type() -> None:
    owner = raw_identity("Unclassified", direct_name="Unclassified", note_type=None)
    owner["type_explicit"] = True
    with pytest.raises(SemanticWriteCompileError, match="type evidence"):
        decode_semantic_write_action(raw_action(raw_operation(target=owner)))


def test_independent_targets_remain_ordered_independent_units(schema: dict) -> None:
    """Avoid compiler ownership regrouping across semantic operations."""
    action = compile_one(
        schema,
        operation(person("Denis", name="Denis"), fact(LiteralPart("Es zurdo."))),
        operation(person("Axel", name="Axel"), fact(LiteralPart("Es zurdo."))),
    )

    assert [(unit.target.entity, unit.facts) for unit in action.units] == [
        ("Denis", ("Es zurdo.",)),
        ("Axel", ("Es zurdo.",)),
    ]


def test_swr01_self_owned_two_participants_lowers_to_core_lookup_units(schema: dict) -> None:
    """Represent two coworkers as references owned by the authenticated self fact."""
    action = compile_one(
        schema,
        operation(
            IdentityIntent("yo", IdentityBinding.SELF, note_type="person"),
            fact(
                IdentityPart("Axel", person("Axel", name="Axel")),
                LiteralPart(" y "),
                IdentityPart("Denis", person("Denis", name="Denis")),
                LiteralPart(" son mis compañeros de trabajo."),
            ),
        ),
    )

    source, axel, denis = action.units
    assert source.target.self_target == "self"
    assert source.facts == ("{{ref:0}} y {{ref:1}} son mis compañeros de trabajo.",)
    assert [reference.role for reference in source.references] == ["identity", "identity"]
    assert [reference.target_index for reference in source.references] == [1, 2]
    assert (axel.reference_lookup_only, denis.reference_lookup_only) == (True, True)


@pytest.mark.parametrize(
    ("target", "expected_reference", "expected_source", "expected_member"),
    [
        (
            person(
                "mi hija a la que le gusta ver detectives de animales",
                scope=scoped_self("mi hija"),
            ),
            "mi hija",
            None,
            "mi hija a la que le gusta ver detectives de animales",
        ),
        (
            person(
                "el amigo de Bruno que vive en Lyon",
                scope=scoped_existing("Bruno", "los amigos de Bruno"),
            ),
            "los amigos de Bruno",
            "Bruno",
            "el amigo de Bruno que vive en Lyon",
        ),
        (
            person(
                "la persona de la cena relacional de prueba que trabaja en Airbus Test",
                scope=scoped_existing(
                    "cena relacional de prueba",
                    "las personas que estuvieron en la cena relacional de prueba",
                ),
            ),
            "las personas que estuvieron en la cena relacional de prueba",
            "cena relacional de prueba",
            "la persona de la cena relacional de prueba que trabaja en Airbus Test",
        ),
    ],
    ids=["SWR02", "SWR06", "SWR07"],
)
def test_swr_scoped_targets_preserve_description_and_candidate_scope(
    schema: dict,
    target: IdentityIntent,
    expected_reference: str,
    expected_source: str | None,
    expected_member: str,
) -> None:
    """Map non-recursive candidate scopes without replacing full target wording."""
    action = compile_one(schema, operation(target, fact(LiteralPart("Se muda a Toulouse."))))

    relational = action.units[0].target.relational_reference
    assert action.units[0].target.query == expected_member
    assert relational is not None
    assert relational.reference == expected_reference
    assert relational.source_kind == ("self" if expected_source is None else "existing")
    assert relational.source_query == expected_source
    assert relational.members == "one"


def test_candidate_scope_is_note_type_agnostic_for_project_target(schema: dict) -> None:
    """Keep the same bounded candidate semantics for non-person note types."""
    target = IdentityIntent(
        "uno de mis proyectos",
        IdentityBinding.DESCRIBED,
        note_type="project",
        candidate_scope=scoped_self("mis proyectos"),
    )
    action = compile_one(
        schema,
        operation(target, fact(LiteralPart("Ha cambiado de prioridad."))),
    )

    unit = action.units[0]
    assert unit.target.type == "project"
    assert unit.target.query == "uno de mis proyectos"
    assert unit.target.relational_reference is not None
    assert unit.target.relational_reference.source_kind == "self"
    assert unit.target.relational_reference.reference == "mis proyectos"
    assert unit.target.relational_reference.members == "one"


def test_swr03_ordinary_described_target_stays_unscoped(schema: dict) -> None:
    """Keep an ordinary described target independent of relational representation."""
    action = compile_one(
        schema,
        operation(person("la amiga con la que cené ayer"), fact(LiteralPart("Se muda a París."))),
    )
    assert action.units[0].target.query == "la amiga con la que cené ayer"
    assert action.units[0].target.relational_reference is None


def test_swr04_scoped_child_target_and_described_friend_reference(schema: dict) -> None:
    """Keep the child as owner while Core creates the separate friend lookup reference."""
    target = person("mi hijo mayor", scope=scoped_self("mi hijo"))
    friend = person("la amiga que vive en Lyon")
    action = compile_one(
        schema,
        operation(
            target,
            fact(
                LiteralPart("Fue al cine con "),
                IdentityPart("la amiga que vive en Lyon", friend),
                LiteralPart("."),
            ),
        ),
    )

    source, lookup = action.units
    assert source.target.query == "mi hijo mayor"
    assert source.target.relational_reference is not None
    assert source.target.relational_reference.reference == "mi hijo"
    assert source.facts == ("Fue al cine con {{ref:0}}.",)
    assert lookup.reference_lookup_only is True
    assert lookup.target.query == "la amiga que vive en Lyon"
    assert lookup.target.relational_reference is None


def test_swr08_scoped_target_and_scoped_participant(schema: dict) -> None:
    """Lower target and participant scopes independently through Core lookup lowering."""
    target = person("mi hija mayor", scope=scoped_self("mi hija"))
    participant = person(
        "la persona de la cena relacional de prueba que trabaja en Airbus Test",
        scope=scoped_existing(
            "cena relacional de prueba", "las personas de la cena relacional de prueba"
        ),
    )
    action = compile_one(
        schema,
        operation(
            target,
            fact(
                LiteralPart("Va a cenar con "),
                IdentityPart(
                    "la persona de la cena relacional de prueba que trabaja en Airbus Test",
                    participant,
                ),
                LiteralPart("."),
            ),
        ),
    )

    source, lookup = action.units
    assert source.target.relational_reference is not None
    assert source.target.relational_reference.reference == "mi hija"
    assert source.facts == ("Va a cenar con {{ref:0}}.",)
    assert lookup.reference_lookup_only is True
    assert lookup.target.relational_reference is not None
    assert lookup.target.relational_reference.source_query == "cena relacional de prueba"


def test_swr09_independent_shared_predicate_is_not_merged(schema: dict) -> None:
    """Keep each semantically independent shared-predicate target as one operation."""
    action = compile_one(
        schema,
        operation(person("Denis", name="Denis"), fact(LiteralPart("Es zurdo."))),
        operation(person("Axel", name="Axel"), fact(LiteralPart("Es zurdo."))),
    )
    assert len(action.units) == 2
    assert [unit.facts for unit in action.units] == [("Es zurdo.",), ("Es zurdo.",)]


def test_swr10_target_and_two_bounded_references_preserve_literal_saturday(schema: dict) -> None:
    """Assign local markers in occurrence order while retaining literal context exactly."""
    target = person("mi hija mayor", scope=scoped_self("mi hija"))
    airbus = person(
        "la persona de la cena relacional de prueba que trabaja en Airbus Test",
        scope=scoped_existing(
            "cena relacional de prueba", "las personas de la cena relacional de prueba"
        ),
    )
    italian = person(
        "la persona de la cena relacional de prueba que habla italiano",
        scope=scoped_existing(
            "cena relacional de prueba", "las personas de la cena relacional de prueba"
        ),
    )
    action = compile_one(
        schema,
        operation(
            target,
            fact(
                LiteralPart("Va al parque el sábado con "),
                IdentityPart(
                    "la persona de la cena relacional de prueba que trabaja en Airbus Test", airbus
                ),
                LiteralPart(" y con "),
                IdentityPart(
                    "la persona de la cena relacional de prueba que habla italiano", italian
                ),
                LiteralPart("."),
            ),
        ),
    )

    assert action.units[0].facts == ("Va al parque el sábado con {{ref:0}} y con {{ref:1}}.",)
    assert [unit.target.relational_reference.source_query for unit in action.units[1:]] == [
        "cena relacional de prueba",
        "cena relacional de prueba",
    ]


def test_repeated_reference_and_cross_operation_reference_reuse_core_lookup(schema: dict) -> None:
    """Reuse only exact identities, locally and across operations, through existing Core lowering."""
    faro = IdentityIntent("el proyecto Faro", IdentityBinding.DESCRIBED, "Faro", "project")
    action = compile_one(
        schema,
        operation(
            IdentityIntent("el informe", IdentityBinding.DESCRIBED, note_type="document"),
            fact(
                LiteralPart("Menciona "),
                IdentityPart("Faro", faro),
                LiteralPart(" y vuelve a mencionar "),
                IdentityPart("Faro", faro),
                LiteralPart("."),
            ),
        ),
        operation(
            person("Marta", name="Marta"),
            fact(LiteralPart("Colabora con "), IdentityPart("Faro", faro), LiteralPart(".")),
        ),
    )

    first, second, lookup = action.units
    assert first.facts == ("Menciona {{ref:0}} y vuelve a mencionar {{ref:0}}.",)
    assert [reference.target_index for reference in first.references] == [2]
    assert second.references[0].target_index == 2
    assert lookup.reference_lookup_only is True
    assert lookup.target.type == "project"
    assert lookup.target.entity == "Faro"


def test_same_identity_with_distinct_mentions_preserves_each_occurrence(schema: dict) -> None:
    """Do not collapse distinct pending wording merely because identity evidence matches."""
    faro = IdentityIntent("el proyecto Faro", IdentityBinding.DESCRIBED, "Faro", "project")
    action = compile_one(
        schema,
        operation(
            IdentityIntent("el informe", IdentityBinding.DESCRIBED, note_type="document"),
            fact(
                LiteralPart("Menciona "),
                IdentityPart("Faro", faro),
                LiteralPart(" y después el "),
                IdentityPart("proyecto", faro),
                LiteralPart(" otra vez."),
            ),
        ),
    )

    source, lookup = action.units
    assert source.facts == ("Menciona {{ref:0}} y después el {{ref:1}} otra vez.",)
    assert [reference.mention for reference in source.references] == ["Faro", "proyecto"]
    assert [reference.target_index for reference in source.references] == [1, 1]
    assert lookup.reference_lookup_only is True

    preflight = (
        UnitTargetPreflight(
            0,
            WriteTargetOutcome.UPDATE,
            stable_id="source-id",
            canonical_name="Informe",
            path="documents/informe.md",
        ),
        UnitTargetPreflight(
            1,
            WriteTargetOutcome.NEEDS_CLARIFICATION,
            candidate_note_ids=("project-faro",),
            reason="ambiguous",
            reference_only=True,
        ),
    )
    rendered = render_reference_facts(action, preflight)
    assert rendered.rendered_facts[0] == ("Menciona Faro y después el proyecto otra vez.",)
    assert [pending.mention for pending in rendered.pending_references] == ["Faro", "proyecto"]


def test_literal_fact_text_preserves_urls_paths_and_external_identifiers(schema: dict) -> None:
    """Keep representation guards from censoring ordinary durable user fact content."""
    text = (
        "La documentación está en https://example.com/README.md y el UUID externo "
        "123e4567-e89b-12d3-a456-426614174000 sigue vigente."
    )
    action = compile_one(
        schema,
        operation(person("Marta", name="Marta"), fact(LiteralPart(text))),
    )
    assert action.units[0].facts == (text,)


def test_reference_reuses_one_unique_material_target_and_ambiguous_match_fails(
    schema: dict,
) -> None:
    """Leave same-request target reuse and its ambiguity guard with the existing Core lowering."""
    faro = IdentityIntent("Faro", IdentityBinding.DESCRIBED, "Faro", "project")
    action = compile_one(
        schema,
        operation(
            IdentityIntent("el informe", IdentityBinding.DESCRIBED, note_type="document"),
            fact(LiteralPart("Menciona "), IdentityPart("Faro", faro), LiteralPart(".")),
        ),
        operation(faro, fact(LiteralPart("Está activo."))),
    )
    assert len(action.units) == 2
    assert action.units[0].references[0].target_index == 1
    assert action.units[1].reference_lookup_only is False

    with pytest.raises(SemanticWriteCompileError):
        compile_one(
            schema,
            operation(
                IdentityIntent("el informe", IdentityBinding.DESCRIBED, note_type="document"),
                fact(LiteralPart("Menciona "), IdentityPart("Faro", faro), LiteralPart(".")),
            ),
            operation(faro, fact(LiteralPart("Está activo."))),
            operation(faro, fact(LiteralPart("Tiene presupuesto."))),
        )


def test_properties_tags_intents_migration_bulk_and_complete_set_use_core_validation(
    schema: dict,
) -> None:
    """Cover supported mutation forms while routing field and tag rules to the current validator."""
    schema = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    metadata = PropertyChange("isbn", "set", "9780000000001")
    mutation = compile_one(
        schema,
        operation(
            IdentityIntent("libro", IdentityBinding.DESCRIBED, note_type="book"),
            fact(LiteralPart("Es una novela.")),
            properties=(metadata,),
            tags=(TagChange("add", "review"),),
        ),
        operation(
            person("Marta", name="Marta"),
            fact(LiteralPart("Vive en Lyon.")),
            intent="amend",
        ),
        operation(
            person("Marta", name="Marta"),
            fact(LiteralPart("Vivía en París.")),
            intent="remove",
        ),
        operation(person("Obsoleto", name="Obsoleto"), intent="delete"),
    )
    assert mutation.units[0].facts == ("Es una novela.",)
    assert mutation.units[0].properties == (metadata,)
    assert mutation.units[0].tag_changes == (TagChange("add", "review"),)
    assert [unit.intent for unit in mutation.units] == ["record", "amend", "remove", "delete"]

    migration = compile_one(
        schema,
        operation(
            IdentityIntent("libro", IdentityBinding.DESCRIBED, note_type="book"),
            intent="amend",
            properties=(metadata,),
            destination_type="book",
        ),
    )
    assert migration.units[0].destination_type == "book"
    assert migration.units[0].facts == ()

    bulk = compile_one(
        schema,
        operation(
            IdentityIntent("personas favoritas", IdentityBinding.DESCRIBED, note_type="person"),
            fact(LiteralPart("Recibieron la invitación.")),
            apply_to=ApplyTo.ALL_MATCHING,
        ),
    )
    assert bulk.units[0].cardinality == "all_matching"

    complete = compile_one(
        schema,
        operation(
            person(
                "mis hijos",
                scope=CandidateScope(
                    IdentityBinding.SELF, "mis hijos", CandidateScopeExtent.COMPLETE_SET
                ),
            ),
            fact(LiteralPart("Fueron "), LiteralPart("al colegio.")),
        ),
    )
    assert complete.units[0].cardinality == "one"
    assert complete.units[0].target.relational_reference is not None
    assert complete.units[0].target.relational_reference.members == "complete_set"


@pytest.mark.parametrize(
    "bad_operation",
    [
        operation(person("Marta"), fact(LiteralPart("No.")), intent="delete"),
        operation(person("Marta"), intent="amend"),
        operation(person("Marta"), intent="remove"),
        operation(
            person("Marta"),
            fact(LiteralPart("Texto.")),
            intent="amend",
            destination_type="project",
        ),
        operation(
            person("todas las personas", scope=scoped_self("mis hijos")),
            fact(LiteralPart("Texto.")),
            apply_to=ApplyTo.ALL_MATCHING,
        ),
        operation(
            IdentityIntent("yo", IdentityBinding.SELF, note_type="person"),
            fact(LiteralPart("Texto.")),
            apply_to=ApplyTo.ALL_MATCHING,
        ),
        operation(
            person("todas las personas"),
            fact(
                LiteralPart("Con "),
                IdentityPart("Marta", person("Marta", name="Marta")),
                LiteralPart("."),
            ),
            apply_to=ApplyTo.ALL_MATCHING,
        ),
        operation(
            IdentityIntent("todas las personas", IdentityBinding.DESCRIBED),
            fact(LiteralPart("Texto.")),
            apply_to=ApplyTo.ALL_MATCHING,
        ),
        operation(
            person(
                "mis hijos",
                scope=CandidateScope(
                    IdentityBinding.SELF, "mis hijos", CandidateScopeExtent.COMPLETE_SET
                ),
            ),
            fact(LiteralPart("Texto.")),
            properties=(PropertyChange("entry_date", "set", "2026-09-29"),),
        ),
    ],
    ids=[
        "delete-payload",
        "amend-empty",
        "remove-empty",
        "migration-fact",
        "bulk-scope",
        "bulk-self",
        "bulk-reference",
        "bulk-unbounded",
        "complete-set-payload",
    ],
)
def test_unsupported_operation_shapes_fail_closed(
    schema: dict, bad_operation: SemanticWriteOperation
) -> None:
    """Reject shapes outside the approved first slice before any execution boundary."""
    with pytest.raises(SemanticWriteCompileError):
        compile_one(schema, bad_operation)


def test_same_target_mentions_stay_literal_and_other_invariants_fail_closed(
    schema: dict,
) -> None:
    """Keep owner mentions literal while Core rejects unrelated invalid mutations."""
    marta = person("Marta", name="Marta")
    action = compile_one(
        schema,
        operation(
            marta,
            fact(LiteralPart("Habla con "), IdentityPart("Marta", marta), LiteralPart(".")),
        )
    )
    assert action.units[0].facts == ("Habla con Marta.",)
    assert action.units[0].references == ()
    with pytest.raises(SemanticWriteCompileError):
        compile_one(
            schema,
            operation(
                marta,
                fact(LiteralPart("Es puntual.")),
                fact(LiteralPart("Es puntual.")),
            ),
        )
    with pytest.raises(SemanticWriteCompileError):
        compile_one(
            schema,
            operation(
                IdentityIntent("diario", IdentityBinding.DESCRIBED, note_type="journal_entry"),
                fact(LiteralPart("Texto.")),
                properties=(
                    PropertyChange("entry_date", "set", "2026-09-29"),
                    PropertyChange("entry_date", "set", "2026-09-30"),
                ),
            ),
        )
    with pytest.raises(SemanticWriteCompileError):
        compile_one(
            schema,
            operation(
                person("Marta"),
                fact(LiteralPart("Texto.")),
                tags=(TagChange("add", "review"), TagChange("remove", "review")),
            ),
        )


def test_identity_description_preserves_benign_pathlike_and_uuid_wording(schema: dict) -> None:
    """Do not treat ordinary query wording as repository authority merely by its syntax."""
    description = "la referencia notes/marta.md con UUID 123e4567-e89b-12d3-a456-426614174000"
    action = compile_one(
        schema,
        operation(
            IdentityIntent(description, IdentityBinding.DESCRIBED, note_type="person"),
            fact(LiteralPart("Tiene una descripción externa.")),
        ),
    )
    assert action.units[0].target.query == description


@pytest.mark.parametrize("unsafe", ["", "dos\nlíneas", "[[Marta]]", "{{ref:0}}"])
def test_unsafe_identity_wording_fails_closed(schema: dict, unsafe: str) -> None:
    """Reject unsafe identity/source wording before raw lowering."""
    with pytest.raises(SemanticWriteCompileError):
        compile_one(schema, operation(person(unsafe), fact(LiteralPart("Texto."))))


@pytest.mark.parametrize("unsafe", ["", "dos\nlíneas", "[[Marta]]", "{{ref:0}}"])
def test_unsafe_literal_representation_syntax_fails_closed(schema: dict, unsafe: str) -> None:
    """Reserve Core marker/wikilink syntax while allowing ordinary path-like fact text."""
    with pytest.raises(SemanticWriteCompileError):
        compile_one(schema, operation(person("Marta"), fact(LiteralPart(unsafe))))


def test_self_and_candidate_scope_selector_conflicts_fail_closed(schema: dict) -> None:
    """Keep direct-name and relational scope authority mutually exclusive as Core requires."""
    with pytest.raises(SemanticWriteCompileError):
        compile_one(
            schema,
            operation(
                IdentityIntent("yo", IdentityBinding.SELF, direct_name="Marta"),
                fact(LiteralPart("Texto.")),
            ),
        )
    with pytest.raises(SemanticWriteCompileError):
        compile_one(
            schema,
            operation(
                IdentityIntent("yo", IdentityBinding.SELF, candidate_scope=scoped_self("mi hija")),
                fact(LiteralPart("Texto.")),
            ),
        )
    with pytest.raises(SemanticWriteCompileError):
        compile_one(
            schema,
            operation(
                person("mi hija", name="Marta", scope=scoped_self("mi hija")),
                fact(LiteralPart("Texto.")),
            ),
        )
    with pytest.raises(SemanticWriteCompileError):
        compile_one(
            schema,
            operation(
                person(
                    "mi hija",
                    scope=scoped_self("mi hija"),
                    filters=(ContextFilter("tags", "contains", "family"),),
                ),
                fact(LiteralPart("Texto.")),
            ),
        )


def test_semantic_provider_objects_are_closed_and_fully_required(schema: dict) -> None:
    """Keep every Structured Outputs object closed with all declared properties required."""
    root = {
        "type": "object",
        "properties": semantic_write_action_json_schema()["properties"],
        "required": semantic_write_action_json_schema()["required"],
        "additionalProperties": False,
        "$defs": semantic_write_schema_definitions(schema),
    }

    def assert_closed(value: object) -> None:
        if isinstance(value, dict):
            if value.get("type") == "object":
                assert value.get("additionalProperties") is False
                assert set(value.get("required", [])) == set(value.get("properties", {}))
            for child in value.values():
                assert_closed(child)
        elif isinstance(value, list):
            for child in value:
                assert_closed(child)

    assert_closed(root)


def test_occurrence_date_schema_explains_calendar_owned_write_date(schema: dict) -> None:
    """Expose the temporal contract next to the provider field that carries it."""
    occurrence_date = semantic_write_schema_definitions(schema)["semantic_operation"][
        "properties"
    ]["occurrence_date"]

    assert occurrence_date["anyOf"] == [{"type": "null"}, {"type": "string"}]
    assert "exact ISO event date (YYYY-MM-DD)" in occurrence_date["description"]
    assert "Core binds a non-null date" in occurrence_date["description"]


def test_apply_to_schema_distinguishes_target_scope_from_match_count(schema: dict) -> None:
    """Provider schema keeps a one-target mutation distinct from an explicit bulk request."""
    apply_to = semantic_write_schema_definitions(schema)["semantic_operation"][
        "properties"
    ]["apply_to"]

    assert apply_to["enum"] == ["one", "all_matching"]
    assert "one intended target" in apply_to["description"]
    assert "complete matching set" in apply_to["description"]


def test_fact_schema_uses_one_identity_part_for_semantics_and_visible_mention(schema: dict) -> None:
    """The visible identity part is the single structured participant declaration."""
    definitions = semantic_write_schema_definitions(schema)
    identity_part = definitions["semantic_identity_part"]

    assert set(identity_part["properties"]) == {"kind", "text", "identity"}
    assert identity_part["properties"]["identity"] == {
        "$ref": "#/$defs/semantic_participant_identity"
    }
    assert list(definitions["semantic_fact"]["properties"]) == ["parts"]
    assert definitions["semantic_fact"]["required"] == ["parts"]
    fact_description = definitions["semantic_fact"]["properties"]["parts"]["description"]
    assert "each identity part declares one participant" in fact_description.lower()
    assert "visible mention" in fact_description.lower()
    target_description = definitions["semantic_identity"]["properties"]["description"]["description"]
    assert "declared NoteSchema property narrows this identity" in target_description
    assert "separate asserted fact" in target_description
    assert "a verb or predicate may establish a role but is not itself a visible identity mention" in fact_description.lower()
    assert "the mention must denote that identity" in fact_description.lower()
    assert "represent the target as a participant only when the proposition establishes that role" in fact_description.lower()
    assert "this part alone declares that participant" in identity_part["description"]
    assert "insert a concise natural mention" not in identity_part["description"]
    assert identity_part["properties"]["text"]["minLength"] == 1
    assert "free of Markdown" in identity_part["description"]
    assert "no identity reference embedded" in definitions["semantic_literal_part"]["description"]


def test_semantic_identity_schema_uses_topic_owner_and_distinguishes_candidate_evidence(
    schema: dict,
) -> None:
    """Keep semantic owner, relationship evidence, and property filters distinct."""
    definitions = semantic_write_schema_definitions(schema)
    owner = definitions["semantic_identity"]["description"].lower()
    candidate_scope = definitions["semantic_candidate_scope"]["description"].lower()

    assert "primary topic" in owner
    assert "other established identities are participants" in owner
    assert "canonical links" in candidate_scope
    assert "use filters instead" in candidate_scope
    assert "self is not a default relationship anchor" in candidate_scope


def test_participant_identity_schema_matches_reference_compiler_contract(schema: dict) -> None:
    """Keep participant identities narrower than operation targets where Core requires it."""
    definitions = semantic_write_schema_definitions(schema)
    variants = definitions["semantic_participant_identity"]["anyOf"]
    self_variant = next(
        item for item in variants
        if item["properties"]["binding"]["enum"] == ["self"]
    )
    described_variants = [
        item for item in variants
        if item["properties"]["binding"]["enum"] == ["described"]
    ]
    assert self_variant["properties"]["direct_name"] == {"type": "null"}
    assert self_variant["properties"]["candidate_scope"] == {"type": "null"}
    assert self_variant["properties"]["filters"] == {
        "$ref": "#/$defs/semantic_empty_filter_array"
    }
    assert definitions["semantic_empty_filter_array"]["maxItems"] == 0
    assert definitions["semantic_empty_filter_array"]["items"] == definitions[
        "filter_array"
    ]["items"]
    assert described_variants[1]["properties"]["filters"] == {
        "$ref": "#/$defs/semantic_empty_filter_array"
    }
    self_types = self_variant["properties"]["note_type"]["anyOf"]
    assert self_types[0] == {"type": "null"}
    assert self_types[1]["enum"] == ["person"]
    assert len(described_variants) == 2
    assert described_variants[0]["properties"]["note_type"] == definitions[
        "semantic_identity"
    ]["properties"]["note_type"]
    scoped = next(
        item for item in described_variants
        if item["properties"]["candidate_scope"] != {"type": "null"}
    )
    assert scoped["properties"]["candidate_scope"]["$ref"] == "#/$defs/semantic_participant_candidate_scope"
    definitions_scope = definitions["semantic_participant_candidate_scope"]
    assert definitions_scope["properties"]["extent"]["enum"] == ["one_member"]


def test_operation_identity_schema_restricts_self_to_supported_selectors(schema: dict) -> None:
    """Keep provider SELF values within the subset the shared identity compiler can execute."""
    identity = semantic_write_schema_definitions(schema)["semantic_identity"]
    self_branch = identity["anyOf"][0]["properties"]

    assert self_branch["binding"]["enum"] == ["self"]
    assert self_branch["direct_name"] == {"type": "null"}
    assert self_branch["note_type"]["anyOf"][1]["enum"] == ["person"]
    assert self_branch["type_explicit"]["enum"] == [False]
    assert self_branch["filters"] == {"$ref": "#/$defs/semantic_empty_filter_array"}
    assert self_branch["candidate_scope"] == {"type": "null"}
    assert identity["anyOf"][1]["properties"]["binding"]["enum"] == ["described"]


def test_implicit_participant_uses_visible_identity_mention(schema: dict) -> None:
    """Bind an unspoken participant through the model-supplied visible output mention."""
    active = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    owner = person("Marta", name="Marta")
    self_ref = IdentityIntent("authenticated human", IdentityBinding.SELF, None, "person")

    action = compile_one(
        active,
        operation(
            owner,
            fact(
                IdentityPart("I", self_ref),
                LiteralPart(" completed the task."),
            ),
        ),
    )

    assert action.units[0].facts == ("{{ref:0}} completed the task.",)
    assert action.units[1].target.self_target == "self"
    assert action.units[0].references[0].mention == "I"
    assert action.units[1].target.self_target == "self"


def test_visible_identity_part_compiles_one_reference(schema: dict) -> None:
    """Compile a visible identity declaration into its single canonical reference."""
    active = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    owner = person("the record owner", name="Marta")
    subject = person("Amira, the explicit agent", name="Amira")

    action = compile_one(
        active,
        operation(
            owner,
            fact(
                IdentityPart("Amira", subject),
                LiteralPart(" completed the task."),
            ),
        ),
    )

    assert action.units[0].facts == ("{{ref:0}} completed the task.",)
    assert len(action.units[0].references) == 1
    assert action.units[0].references[0].mention == "Amira"
    assert action.units[1].target.entity == "Amira"


def test_identity_type_and_destination_type_describe_distinct_semantics(schema: dict) -> None:
    definitions = semantic_write_schema_definitions(schema)
    identity_type = definitions["semantic_identity"]["properties"]["note_type"]
    destination_type = definitions["semantic_operation"]["properties"]["destination_type"]

    assert "including a missing identity" in identity_type["description"]
    assert "do not use destination_type" in identity_type["description"]
    assert "Null for every write" in destination_type["description"]
    assert "Never use it to identify a new or app-managed target type" in destination_type["description"]
    assert "explicit reclassification" in destination_type["description"]
    assert "apply_to one" in destination_type["description"]
    assert destination_type["anyOf"][1]["enum"] == build_write_capabilities(schema)[
        "ordinary_types"
    ]


@pytest.mark.parametrize(
    "mechanical_field",
    [
        "units",
        "cardinality",
        "references",
        "target_index",
        "reference_lookup_only",
        "role",
        "source_kind",
        "source_query",
        "members",
    ],
)
def test_raw_decoder_rejects_core_mechanical_fields(schema: dict, mechanical_field: str) -> None:
    """Keep every legacy unit/reference/relational plumbing field outside Luna WRITE."""
    raw = raw_action(raw_operation())
    if mechanical_field == "units":
        raw[mechanical_field] = []
    elif mechanical_field in {"cardinality", "references", "reference_lookup_only"}:
        raw["operations"][0][mechanical_field] = None
    elif mechanical_field in {"target_index", "role"}:
        raw["operations"][0]["facts"][0]["parts"][0][mechanical_field] = None
    else:
        raw["operations"][0]["target"]["candidate_scope"] = {
            "source": {"kind": "SELF"},
            "member_query": "my colleagues",
            "extent": "one_member",
            mechanical_field: None,
        }
    with pytest.raises(SemanticWriteCompileError):
        compile_semantic_write(decode_semantic_write_action(raw), schema)


@pytest.mark.parametrize(
    "source",
    [
        {"kind": "SELF", "description": "me"},
        {"kind": "SOURCE_DESCRIPTION"},
        {"kind": "SOURCE_DESCRIPTION", "description": "dinner", "identity": {}},
        {"kind": "EXISTING_DESCRIPTION", "description": "dinner"},
        {"kind": "OTHER"},
        {
            "kind": "SOURCE_DESCRIPTION",
            "description": "dinner",
            "source": {"kind": "SELF"},
        },
    ],
)
def test_candidate_source_union_rejects_correlated_or_recursive_states(source: dict) -> None:
    """Accept only SELF or one non-recursive described source for Core grounding."""
    target = raw_identity(
        direct_name=None,
        candidate_scope={
            "source": source,
            "member_query": "participants",
            "extent": "one_member",
        },
    )
    with pytest.raises(SemanticWriteCompileError):
        decode_semantic_write_action(raw_action(raw_operation(target=target)))


def test_semantic_schema_is_derived_from_synthetic_canonical_additions(schema: dict) -> None:
    """Prove types, filters, properties, value shapes, and destinations are not hardcoded."""
    synthetic = deepcopy(schema)
    synthetic["types"].append(
        {
            "id": "synthetic_type",
            "name": "Synthetic",
            "description": "Test-only dynamic type.",
            "examples": ["Synthetic note"],
            "properties": [
                {
                    "id": "priority_score",
                    "value_type": "integer",
                    "required": False,
                    "description": "Test-only score.",
                    "filterable": True,
                },
                {
                    "id": "reviewers",
                    "value_type": "array[string]",
                    "required": False,
                    "description": "Test-only reviewers.",
                    "filterable": False,
                },
            ],
        }
    )
    definitions = semantic_write_schema_definitions(synthetic)
    serialized = json.dumps(definitions, sort_keys=True)
    assert (
        "synthetic_type"
        in definitions["semantic_identity"]["properties"]["note_type"]["anyOf"][1]["enum"]
    )
    assert "priority_score" in serialized
    assert '"type": "integer"' in serialized
    assert "reviewers" in serialized
    assert '"type": "array"' in serialized
    destination = definitions["semantic_operation"]["properties"]["destination_type"]
    assert "synthetic_type" in destination["anyOf"][1]["enum"]


def test_action_wide_unsupported_execution_shapes_fail_locally(schema: dict) -> None:
    """Reject mixed/bulk/relational/complete-set combinations before application execution."""
    one = operation(person("Marta"), fact(LiteralPart("Texto.")))
    bulk = operation(
        person("todas las personas"),
        fact(LiteralPart("Texto.")),
        apply_to=ApplyTo.ALL_MATCHING,
    )
    relational_a = operation(
        person("mi hija", scope=scoped_self("mi hija")), fact(LiteralPart("Texto."))
    )
    relational_b = operation(
        person("mi hijo", scope=scoped_self("mi hijo")), fact(LiteralPart("Texto."))
    )
    complete = operation(
        person(
            "mis hijos",
            scope=scoped_self("mis hijos", CandidateScopeExtent.COMPLETE_SET),
        ),
        fact(LiteralPart("Texto.")),
    )
    for operations in (
        (one, bulk),
        (bulk, bulk),
        (relational_a, relational_b),
        (complete, one),
    ):
        with pytest.raises(SemanticWriteCompileError):
            compile_one(schema, *operations)


def test_semantic_identity_256_character_bound_fails_locally(schema: dict) -> None:
    """Keep overlong model wording on the normal fail-closed planner path."""
    intent = decode_semantic_write_action(
        raw_action(raw_operation(target=raw_identity("x" * 257, direct_name=None)))
    )
    with pytest.raises(SemanticWriteCompileError):
        compile_semantic_write(intent, schema)


def test_semantic_calendar_fact_can_reference_authenticated_self_without_new_person() -> None:
    """Luna's semantic WRITE can encode SELF as a fact participant in Core."""
    active = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    target = IdentityIntent("2026-11-14", IdentityBinding.DESCRIBED, None, "calendar_day")
    self_ref = IdentityIntent("authenticated speaker", IdentityBinding.SELF, None, "person")
    other = person("a distinct existing person", name="Marta")
    action = compile_one(
        active,
        operation(
            target,
            fact(
                IdentityPart("I", self_ref),
                LiteralPart(" met "),
                IdentityPart("Marta", other),
                LiteralPart("."),
            ),
        ),
    )
    assert action.units[0].target.type == "calendar_day"
    assert action.units[0].target.query == "2026-11-14"
    assert len(action.units) == 3
    assert action.units[1].target.self_target == "self"
    assert action.units[1].target.entity is None
    assert action.units[1].reference_lookup_only
    assert action.units[2].target.entity == "Marta"
    assert action.units[2].reference_lookup_only


def test_unspoken_self_participant_can_be_projected_to_a_visible_span() -> None:
    """Project an identified implicit participant into an output identity span."""
    active = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    target = IdentityIntent("2026-11-13", IdentityBinding.DESCRIBED, None, "calendar_day")
    self_ref = IdentityIntent("authenticated speaker", IdentityBinding.SELF, None, "person")
    action = compile_one(
        active,
        operation(
            target,
            fact(
                IdentityPart("yo", self_ref),
                LiteralPart(" reparé la bicicleta."),
            ),
        ),
    )

    source = action.units[0]
    assert source.facts == ("{{ref:0}} reparé la bicicleta.",)
    assert action.units[1].target.self_target == "self"
    assert source.references[0].mention == "yo"
    assert len(action.units) == 2
    assert action.units[1].reference_lookup_only
    assert action.units[1].target.self_target == "self"
    rendered = render_reference_facts(
        action,
        (
            UnitTargetPreflight(
                0, WriteTargetOutcome.UPDATE, stable_id="day", canonical_name="13/11/2026",
                path="calendar/days/2026-11-13.md",
            ),
            UnitTargetPreflight(
                1, WriteTargetOutcome.UPDATE, stable_id="self", canonical_name="Alex Test",
                path="people/alex-test.md", reference_only=True,
            ),
        ),
    )
    assert rendered.rendered_facts[0] == (
        "[[people/alex-test|yo]] reparé la bicicleta.",
    )
    validate_rendered_facts(source, rendered.rendered_facts[0])


def test_semantic_decoder_keeps_visible_identity_declaration(schema: dict) -> None:
    """Decode the visible output mention and its participant identity together."""
    operation = raw_operation(
        target=raw_identity("2026-11-13", direct_name=None, note_type="calendar_day"),
        facts=[
            {
                "parts": [
                    {"kind": "identity", "text": "yo", "identity": raw_identity(
                        "authenticated speaker", binding="self", direct_name=None, note_type="person"
                    )},
                    {"kind": "literal", "text": " reparé la bicicleta."},
                ],
            }
        ],
    )

    decoded = decode_semantic_write_action(raw_action(operation))
    action = compile_semantic_write(decoded, schema)

    assert action.units[0].facts == ("{{ref:0}} reparé la bicicleta.",)
    assert action.units[1].target.self_target == "self"


def test_semantic_decoder_rejects_empty_visible_identity_mention(schema: dict) -> None:
    """Never materialize an empty-label backlink for a declared identity participant."""
    payload = raw_action(raw_operation(facts=[{
        "parts": [{"kind": "identity", "text": "", "identity": raw_identity(
            "authenticated speaker", binding="self", direct_name=None, note_type="person"
        )}],
    }]))
    with pytest.raises(SemanticWriteCompileError):
        compile_semantic_write(decode_semantic_write_action(payload), schema)


def test_semantic_decoder_binds_visible_span_to_its_identity(schema: dict) -> None:
    """An exact written span carries the identity it denotes."""
    payload = raw_action(raw_operation(facts=[{
        "parts": [
            {"kind": "identity", "text": "Amira", "identity": raw_identity("Amira", direct_name="Amira")},
            {"kind": "literal", "text": " spoke."},
        ],
    }]))
    action = compile_semantic_write(decode_semantic_write_action(payload), schema)
    assert action.units[0].facts == ("{{ref:0}} spoke.",)
    assert action.units[0].references[0].mention == "Amira"


def test_semantic_decoder_rejects_identity_span_without_identity(schema: dict) -> None:
    """A written identity span must preserve its own semantic identity."""
    payload = raw_action(raw_operation(facts=[{
        "parts": [{"kind": "identity", "text": "Amira", "participant_index": 0}],
    }]))
    with pytest.raises(SemanticWriteCompileError, match="Semantic fact part fields"):
        decode_semantic_write_action(payload)


def test_implicit_and_explicit_self_renderings_resolve_to_the_same_identity() -> None:
    """The input wording may vary while both outputs bind the same SELF identity."""
    active = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    target = IdentityIntent("2026-11-13", IdentityBinding.DESCRIBED, None, "calendar_day")
    self_ref = IdentityIntent("authenticated speaker", IdentityBinding.SELF, None, "person")

    implicit = compile_one(
        active,
        operation(
            target,
            fact(
                IdentityPart("Yo", self_ref),
                LiteralPart(" reparé la bici."),
            ),
        ),
    )
    explicit = compile_one(
        active,
        operation(
            target,
            fact(IdentityPart("Yo", self_ref), LiteralPart(" reparé la bici.")),
        ),
    )

    assert implicit.units[1].target.self_target == "self"
    assert explicit.units[1].target.self_target == "self"
    assert implicit.units[1].target.self_target == explicit.units[1].target.self_target == "self"
    assert implicit.units[0].facts[0] == "{{ref:0}} reparé la bici."
    assert explicit.units[0].facts[0].startswith("{{ref:0}}")
    assert len(explicit.units) == 2


def test_managed_occurrence_keeps_participant_equal_to_pre_mapping_target() -> None:
    """Resolve duplicate ownership only after the managed Calendar target is selected."""
    active = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    self_ref = IdentityIntent("authenticated speaker", IdentityBinding.SELF, None, "person")
    operation = SemanticWriteOperation(
        target=self_ref,
        apply_to=ApplyTo.ONE,
        intent="record",
        facts=(
            fact(
                IdentityPart("I", self_ref),
                LiteralPart(" completed the repair."),
            ),
        ),
        occurrence_date="2026-11-13",
    )

    action = compile_one(active, operation)

    assert action.units[0].target.type == "calendar_day"
    assert action.units[0].target.query == "2026-11-13"
    assert action.units[0].facts == ("{{ref:0}} completed the repair.",)
    assert action.units[0].references[0].mention == "I"
    assert len(action.units) == 2
    assert action.units[1].target.self_target == "self"
    assert action.units[1].references == ()
    assert action.units[1].reference_lookup_only

    explicit = compile_one(
        active,
        SemanticWriteOperation(
            target=self_ref,
            apply_to=ApplyTo.ONE,
            intent="record",
            facts=(
                fact(IdentityPart("I", self_ref), LiteralPart(" completed the repair.")),
            ),
            occurrence_date="2026-11-13",
        ),
    )
    assert explicit.units[0].facts == ("{{ref:0}} completed the repair.",)
    assert explicit.units[0].references[0].mention == "I"
    assert explicit.units[1].target.self_target == "self"

    self_owned = compile_one(
        active,
        SemanticWriteOperation(
            target=self_ref,
            apply_to=ApplyTo.ONE,
            intent="record",
            facts=(
                fact(
                    LiteralPart("Completed the repair."),
                ),
            ),
        ),
    )
    assert len(self_owned.units) == 1
    assert self_owned.units[0].target.self_target == "self"
    assert self_owned.units[0].facts == ("Completed the repair.",)


def test_managed_occurrence_does_not_infer_participation_from_self_target() -> None:
    """A SELF storage target is not a participant declaration after Calendar remapping."""
    active = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    self_ref = IdentityIntent("authenticated participant", IdentityBinding.SELF, None, "person")
    described_speaker = person("Nadia", name="Nadia")

    target_only = compile_one(
        active,
        SemanticWriteOperation(
            target=self_ref,
            apply_to=ApplyTo.ONE,
            intent="record",
            facts=(fact(LiteralPart("Delivered the report.")),),
            occurrence_date="2026-11-13",
        ),
    )
    explicit = compile_one(
        active,
        SemanticWriteOperation(
            target=self_ref,
            apply_to=ApplyTo.ONE,
            intent="record",
            facts=(fact(IdentityPart("I", self_ref), LiteralPart(" delivered the report.")),),
            occurrence_date="2026-11-13",
        ),
    )
    third_party = compile_one(
        active,
        SemanticWriteOperation(
            target=described_speaker,
            apply_to=ApplyTo.ONE,
            intent="record",
            facts=(fact(LiteralPart("Said, 'I delivered the report.'")),),
            occurrence_date="2026-11-13",
        ),
    )
    undated_self_target = compile_one(
        active,
        operation(self_ref, fact(LiteralPart("The scooter is mine."))),
    )

    assert target_only.units[0].facts == ("Delivered the report.",)
    assert target_only.units[0].references == ()
    assert len(target_only.units) == 1
    assert explicit.units[0].facts == ("{{ref:0}} delivered the report.",)
    assert len(explicit.units[0].references) == 1
    assert explicit.units[0].references[0].mention == "I"
    assert third_party.units[0].target.type == "calendar_day"
    assert all(unit.target.self_target != "self" for unit in third_party.units)
    assert undated_self_target.units[0].facts == ("The scooter is mine.",)
    assert len(undated_self_target.units) == 1


def test_managed_occurrence_keeps_explicit_self_participant_for_another_owner() -> None:
    """Calendar storage preserves the speaker link declared by the proposition."""
    active = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    project = IdentityIntent(
        "a project", IdentityBinding.DESCRIBED, "a project", "project", type_explicit=False
    )
    self_ref = IdentityIntent("authenticated speaker", IdentityBinding.SELF, None, "person")
    action = compile_one(
        active,
        SemanticWriteOperation(
            target=project,
            apply_to=ApplyTo.ONE,
            intent="record",
            facts=(fact(IdentityPart("I", self_ref), LiteralPart(" worked on it.")),),
            occurrence_date="2026-11-13",
        ),
    )

    source = action.units[0]
    assert source.target.type == "calendar_day"
    assert source.target.query == "2026-11-13"
    assert source.facts == ("{{ref:0}} worked on it.",)
    assert source.references[0].mention == "I"
    assert action.units[1].target.self_target == "self"
    assert action.units[1].reference_lookup_only


def test_unspoken_nonself_participant_preserves_third_person_identity() -> None:
    """A non-SELF semantic participant remains a described identity."""
    active = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    target = IdentityIntent("2026-11-13", IdentityBinding.DESCRIBED, None, "calendar_day")
    speaker = person("Inés, the speaker", name="Inés")
    action = compile_one(
        active,
        operation(
            target,
            fact(
                IdentityPart("Inés", speaker),
                LiteralPart(" dijo que vendría."),
            ),
        ),
    )

    assert action.units[1].target.entity == "Inés"
    assert action.units[1].target.self_target is None
    assert action.units[0].references[0].mention == "Inés"
    assert action.units[0].facts == ("{{ref:0}} dijo que vendría.",)


def test_attributed_first_person_does_not_bind_the_request_author_as_subject() -> None:
    """Resolve the subject of attributed wording while keeping it distinct from the requester."""
    active = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    target = person("Marta", name="Marta")
    speaker = person("Amira", name="Amira")
    action = compile_one(
        active,
        operation(
            target,
            fact(
                IdentityPart("Amira", speaker),
                LiteralPart(" said, ‘I finished the task.’"),
            ),
        ),
    )

    assert action.units[0].facts == ("{{ref:0}} said, ‘I finished the task.’",)
    assert action.units[0].references[0].mention == "Amira"
    assert len(action.units[0].references) == 1
    assert action.units[1].target.self_target is None


@pytest.mark.parametrize(
    ("visible_mention", "literal_tail"),
    [
        ("yo", " no asistí."),
        ("I", " did not attend."),
    ],
)
def test_minimal_self_projection_preserves_negation_across_wording_variants(
    schema: dict, visible_mention: str, literal_tail: str
) -> None:
    """Link an explicitly declared SELF without changing negation in the stored assertion."""
    active = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    target = IdentityIntent("2026-11-13", IdentityBinding.DESCRIBED, None, "calendar_day")
    self_ref = IdentityIntent("authenticated participant", IdentityBinding.SELF, None, "person")
    action = compile_one(
        active,
        operation(
            target,
            fact(
                IdentityPart(visible_mention, self_ref),
                LiteralPart(literal_tail),
            ),
        ),
    )

    assert action.units[0].facts == ("{{ref:0}}" + literal_tail,)
    assert action.units[1].target.self_target == "self"
    assert action.units[0].references[0].mention == visible_mention
    assert action.units[0].facts[0].endswith(literal_tail)


def test_fact_without_identified_subject_does_not_infer_self_from_request_context() -> None:
    """Keep the compiler from deriving SELF merely because a user submitted the fact."""
    active = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    target = person("Marta", name="Marta")

    action = compile_one(active, operation(target, fact(LiteralPart("It is raining."))))

    assert action.units[0].facts == ("It is raining.",)
    assert action.units[0].references == ()


def test_semantic_self_reference_cannot_claim_an_untrusted_named_person() -> None:
    active = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    target = IdentityIntent("2026-11-14", IdentityBinding.DESCRIBED, None, "calendar_day")
    invalid = IdentityIntent("speaker", IdentityBinding.SELF, "Someone", "person")
    with pytest.raises(SemanticWriteCompileError, match="Core contract"):
        compile_one(active, operation(target, fact(IdentityPart("I", invalid))))


@pytest.mark.parametrize("occurrence_date", [None, "2026-11-13"])
def test_provider_required_occurrence_date_is_accepted_by_semantic_decoder(
    schema: dict, occurrence_date: str | None
) -> None:
    """A field required by Luna's Structured Output schema must not be rejected."""
    operation = raw_operation()
    operation["occurrence_date"] = occurrence_date
    action = decode_semantic_write_action(raw_action(operation))
    assert len(action.operations) == 1
    assert action.operations[0].occurrence_date == occurrence_date


def test_provider_decoder_rejects_multiple_new_facts_but_allows_empty_auxiliaries(
    schema: dict,
) -> None:
    """Enforce the simple-message fact bound at the untrusted provider boundary."""
    first = raw_operation(facts=[{"parts": [{"kind": "literal", "text": "Lives in Lyon."}]}])
    second = raw_operation(
        target=raw_identity("Nébula", direct_name="Nébula", note_type="project"),
        facts=[{"parts": [{"kind": "literal", "text": "Works there."}]}],
    )
    with pytest.raises(SemanticWriteCompileError, match="multiple independent facts"):
        decode_semantic_write_action(raw_action(first, second))

    empty_auxiliary = raw_operation(
        target=raw_identity("Lyon", direct_name="Lyon", note_type="place"), facts=[]
    )
    decoded = decode_semantic_write_action(raw_action(first, empty_auxiliary))
    assert len(decoded.operations[0].facts) == 1
    assert decoded.operations[1].facts == ()


def test_provider_decoder_allows_one_new_fact_with_superseded_fact_removal(
    schema: dict,
) -> None:
    """A requested correction may remove history while introducing one replacement fact."""
    superseded = raw_operation(
        facts=[{"parts": [{"kind": "literal", "text": "Lives in Paris."}]}]
    )
    superseded["intent"] = "remove"
    replacement = raw_operation(
        facts=[{"parts": [{"kind": "literal", "text": "Lives in Lyon."}]}]
    )
    replacement["intent"] = "amend"
    decoded = decode_semantic_write_action(raw_action(superseded, replacement))
    assert len(decoded.operations) == 2
    assert decoded.operations[0].intent == "remove"
    assert decoded.operations[0].facts[0].parts[0].text == "Lives in Paris."
    assert decoded.operations[1].intent == "amend"
    assert decoded.operations[1].facts[0].parts[0].text == "Lives in Lyon."


def test_provider_required_occurrence_date_compiles_without_local_invalid_mutation(
    schema: dict,
) -> None:
    """Production Luna must compile a schema-valid, explicit null occurrence date."""
    operation = raw_operation()
    operation["occurrence_date"] = None
    action = compile_semantic_write(
        decode_semantic_write_action(raw_action(operation)), schema
    )
    assert len(action.units) == 1
    assert action.units[0].facts == ("Lives in Lyon.",)


def test_semantic_decoder_rejects_unknown_fields_even_with_occurrence_date(
    schema: dict,
) -> None:
    """Keep the structured provider boundary closed rather than loosening validation."""
    operation = raw_operation()
    operation["occurrence_date"] = None
    operation["unauthorized_internal_field"] = True
    with pytest.raises(SemanticWriteCompileError, match="fields"):
        decode_semantic_write_action(raw_action(operation))
