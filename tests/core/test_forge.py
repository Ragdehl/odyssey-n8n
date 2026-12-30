import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from odyssey_core.filtering import supported_filter_operators
from odyssey_core.forge import (
    ForgeDraftRepository,
    ForgeError,
    compose_hefesto_proposal,
    validate_publish_compatibility,
    validate_scope_change,
)
from odyssey_core.schema_types import ordinary_type_definitions


def _schema() -> dict:
    return json.loads(Path("config/note-schema.json").read_text(encoding="utf-8"))


def _property_proposal(
    property_id: str, name: str, definition: str, value_type: str = "string"
) -> dict:
    return {
        "id": property_id,
        "name": name,
        "meaning": name,
        "definition": definition,
        "value_type": value_type,
        "constraints": {
            "enum": None,
            "format": None,
            "minimum": None,
            "maximum": None,
            "target_types": None,
            "unique_items": None,
            "hierarchy": None,
        },
        "format_label": "Texto",
        "unit": None,
        "presentation": {
            "names": {locale: name for locale in ("es", "ca", "fr", "en")},
            "short_descriptions": {locale: name for locale in ("es", "ca", "fr", "en")},
        },
    }


def _type_proposal(type_id: str = "book_character") -> dict:
    return {
        "id": type_id,
        "name": "Personnage",
        "meaning": "Personaje de ficción.",
        "definition": "Entidad que representa un personaje de ficción.",
        "examples": ["Personaje de una novela"],
        "presentation": {
            "names": {locale: "Personnage" for locale in ("es", "ca", "fr", "en")},
            "short_descriptions": {
                locale: "Personaje de ficción." for locale in ("es", "ca", "fr", "en")
            },
        },
    }


def _hefesto_proposal(**changes) -> dict:
    proposal = {
        "assistant_text": "Propuesta sintética.",
        "explanation": "Basada en el alcance y el catálogo.",
        "outcome": "change",
        "type_proposal": None,
        "property_proposals": [],
        "selected_property_ids": [],
        "filter_examples": [],
        "analytics_questions": [],
        "visual_example": None,
        "unresolved_decision": "",
    }
    proposal.update(changes)
    return proposal


def test_draft_is_actor_scoped_revisioned_and_approval_tracks_exact_revision(tmp_path):
    database_path = tmp_path / "forge.sqlite3"
    repository = ForgeDraftRepository(database_path)
    initial = _schema()
    draft = repository.create(
        "test", "edgar", "draft-1", initial, {"kind": "create_property", "type_id": "person"}
    )
    with pytest.raises(ForgeError, match="unchanged"):
        repository.approve("test", "edgar", "draft-1", draft["revision"])

    changed = json.loads(json.dumps(initial))
    changed["types"][2]["properties"].append(
        {
            "id": "profession",
            "value_type": "string",
            "required": False,
            "description": "The person's profession.",
            "semantic_definition": "The person's profession.",
            "presentation": {"names": {"fr": "Profession"}},
            "filterable": True,
        }
    )
    updated = repository.update(
        "test",
        "edgar",
        "draft-1",
        draft["revision"],
        changed,
        {"role": "user", "text": "Profession"},
    )
    assert updated["approved_revision"] is None
    assert updated["history"] == [{"role": "user", "text": "Profession"}]
    reopened = ForgeDraftRepository(database_path)
    recovered = reopened.get("test", "edgar", "draft-1")
    assert recovered["revision"] == updated["revision"]
    assert recovered["document"] == changed
    assert recovered["history"] == updated["history"]
    approved = reopened.approve("test", "edgar", "draft-1", updated["revision"])
    assert approved["approved_revision"] == updated["revision"]
    assert approved["approved_by"] == "edgar"
    with pytest.raises(ForgeError, match="unavailable"):
        repository.get("test", "other", "draft-1")
    with pytest.raises(ForgeError, match="unavailable"):
        repository.get("another-workspace", "edgar", "draft-1")
    with pytest.raises(ForgeError, match="stale"):
        repository.approve("test", "edgar", "draft-1", draft["revision"])


def test_latest_unpublished_draft_is_scoped_to_workspace_actor_and_scope(tmp_path):
    repository = ForgeDraftRepository(tmp_path / "forge.sqlite3")
    scope = {"kind": "create_type"}
    repository.create("w1", "a1", "first", _schema(), scope)
    assert repository.latest("w1", "a1", scope)["draft_id"] == "first"
    assert repository.latest("w2", "a1", scope) is None
    assert repository.latest("w1", "a2", scope) is None
    assert repository.latest("w1", "a1", {"kind": "edit_type"}) is None


def test_only_additive_optional_ordinary_changes_publish_compatibly():
    current = _schema()
    candidate = json.loads(json.dumps(current))
    person = next(item for item in candidate["types"] if item["id"] == "person")
    person["properties"].append(
        {
            "id": "profession",
            "value_type": "string",
            "required": False,
            "description": "The person's profession.",
            "semantic_definition": "The person's profession.",
            "presentation": {"names": {"fr": "Profession"}, "short_description": "Profession."},
            "filterable": True,
        }
    )
    validate_publish_compatibility(current, candidate)

    breaking = json.loads(json.dumps(candidate))
    person = next(item for item in breaking["types"] if item["id"] == "person")
    person["properties"][0]["value_type"] = "integer"
    with pytest.raises(ForgeError, match="storage format"):
        validate_publish_compatibility(current, breaking)


def test_properties_suggested_for_a_new_type_must_be_optional():
    current = _schema()
    candidate = json.loads(json.dumps(current))
    person = json.loads(
        json.dumps(next(item for item in current["types"] if item["id"] == "person"))
    )
    person["id"] = "personnage"
    person["name"] = "Personnage"
    person["presentation"]["names"] = {"fr": "Personnage"}
    person["properties"] = [
        {
            "id": "source_work",
            "value_type": "string",
            "required": False,
            "description": "Work of origin.",
            "filterable": True,
        }
    ]
    candidate["types"].append(person)
    validate_publish_compatibility(current, candidate)

    person["properties"][0]["required"] = True
    with pytest.raises(ForgeError, match="optional"):
        validate_publish_compatibility(current, candidate)


def test_existing_string_properties_can_become_filterable():
    current = _schema()
    candidate = json.loads(json.dumps(current))
    person = next(item for item in candidate["types"] if item["id"] == "person")
    next(field for field in person["properties"] if field["id"] == "description")["filterable"] = (
        True
    )
    validate_publish_compatibility(current, candidate)


def test_ordinary_schema_properties_are_filterable_and_calendar_contract_is_untouched():
    schema = _schema()
    calendar = next(item for item in schema["types"] if item["id"] == "calendar_day")
    assert calendar["managed_by"] == "calendar"
    assert "semantic_definition" not in calendar
    # Localization is presentation-only; the managed calendar remains outside Forge.
    assert calendar["presentation"]["short_descriptions"].keys() == {"es", "ca", "fr", "en"}
    assert calendar["properties"][0]["presentation"]["short_descriptions"].keys() == {
        "es",
        "ca",
        "fr",
        "en",
    }
    assert calendar not in ordinary_type_definitions(schema)
    assert calendar["properties"][0]["filterable"] is False
    for note_type in ordinary_type_definitions(schema):
        assert note_type["presentation"]["names"].keys() == {"es", "ca", "fr", "en"}
        for field in note_type["properties"]:
            assert field["filterable"] is True
            assert field["presentation"]["names"].keys() == {"es", "ca", "fr", "en"}
            assert supported_filter_operators(field)


def test_scope_allows_edits_only_on_the_created_property_and_preserves_root_metadata():
    initial = _schema()
    candidate = json.loads(json.dumps(initial))
    person = next(item for item in candidate["types"] if item["id"] == "person")
    person["properties"].append(
        {
            "id": "profession",
            "value_type": "string",
            "required": False,
            "filterable": True,
            "description": "Profession.",
            "semantic_definition": "Profession.",
            "presentation": {"names": {"fr": "Profession"}},
        }
    )
    scope = {"kind": "create_property", "type_id": "person"}
    assert validate_scope_change(initial, candidate, scope) == "profession"
    scoped = {**scope, "_created_property_id": "profession"}
    revised = json.loads(json.dumps(candidate))
    prop = next(
        item
        for item in next(item for item in revised["types"] if item["id"] == "person")["properties"]
        if item["id"] == "profession"
    )
    prop["semantic_definition"] = (
        "Une profession connue, sans déduction à partir d’activités ponctuelles."
    )
    assert validate_scope_change(candidate, revised, scoped) is None

    out_of_scope = json.loads(json.dumps(revised))
    out_of_scope["types"][0]["description"] = "changed unrelated type"
    with pytest.raises(ForgeError, match="selected type scope"):
        validate_scope_change(candidate, out_of_scope, scoped)
    root_change = json.loads(json.dumps(revised))
    root_change["metadata_fields"][0]["description"] = "changed root field"
    with pytest.raises(ForgeError, match="schema scope"):
        validate_scope_change(candidate, root_change, scoped)


def test_composer_replays_reduced_real_piso_response_without_replacing_schema():
    current = _schema()
    proposal = json.loads(
        Path("tests/fixtures/forge-live-piso-normalized.json").read_text(encoding="utf-8")
    )
    candidate = compose_hefesto_proposal(current, {"kind": "create_type"}, proposal)
    assert validate_scope_change(current, candidate, {"kind": "create_type"}) == "apartment"
    validate_publish_compatibility(current, candidate)
    assert len(candidate["types"]) == len(current["types"]) + 1
    apartment = next(item for item in candidate["types"] if item["id"] == "apartment")
    assert apartment["description"] == proposal["type_proposal"]["definition"]
    assert {item["id"] for item in apartment["properties"]} == {
        "address",
        "neighborhood",
        "bedrooms",
        "bathrooms",
        "area_m2",
        "listing_url",
        "visits",
    }
    assert all(
        item["required"] is False and item["filterable"] is True for item in apartment["properties"]
    )
    assert next(item for item in apartment["properties"] if item["id"] == "visits")[
        "constraints"
    ] == {"target_types": ["event"], "unique_items": True}
    assert "price" not in {item["id"] for item in apartment["properties"]}
    assert proposal["unresolved_decision"]
    assert "semantic_definition" not in apartment
    assert candidate["types"][: len(current["types"])] == current["types"]


def test_composer_supports_type_and_isolated_property_edits():
    current = _schema()
    person = next(item for item in current["types"] if item["id"] == "person")
    original_properties = json.loads(json.dumps(person["properties"]))

    type_edit = _hefesto_proposal(
        type_proposal={
            "id": "person",
            "name": "Personne",
            "meaning": "Être humain.",
            "definition": "Une personne humaine connue.",
            "examples": [],
            "presentation": {"names": {}, "short_descriptions": {}},
        }
    )
    edited_type = compose_hefesto_proposal(
        current, {"kind": "edit_type", "type_id": "person"}, type_edit
    )
    edited_person = next(item for item in edited_type["types"] if item["id"] == "person")
    assert edited_person["properties"] == original_properties
    assert edited_person["description"] == "Une personne humaine connue."

    create_property = _hefesto_proposal(
        property_proposals=[_property_proposal("profession", "Profession", "Métier connu.")]
    )
    added = compose_hefesto_proposal(
        current, {"kind": "create_property", "type_id": "person"}, create_property
    )
    added_person = next(item for item in added["types"] if item["id"] == "person")
    assert added_person["properties"][:-1] == original_properties
    assert added_person["properties"][-1]["id"] == "profession"
    assert (
        validate_scope_change(current, added, {"kind": "create_property", "type_id": "person"})
        == "profession"
    )

    profession = next(item for item in added_person["properties"] if item["id"] == "profession")
    profession["constraints"] = {"format": "email"}
    edited_profession = _property_proposal("profession", "Profession", "Occupation actuelle.")
    edited_profession["constraints"]["format"] = "email"
    edit_property = _hefesto_proposal(property_proposals=[edited_profession])
    edited = compose_hefesto_proposal(
        added,
        {"kind": "edit_property", "type_id": "person", "property_id": "profession"},
        edit_property,
    )
    edited_person = next(item for item in edited["types"] if item["id"] == "person")
    assert edited_person["properties"][:-1] == original_properties
    assert edited_person["properties"][-1]["constraints"] == {"format": "email"}
    assert edited_person["properties"][-1]["description"] == "Occupation actuelle."


def test_semantic_property_edits_preserve_absent_and_existing_storage_constraints():
    current = _schema()
    birth_date = _property_proposal(
        "birth_date", "Date de naissance", "Date de naissance vérifiée.", "date"
    )
    birth_candidate = compose_hefesto_proposal(
        current,
        {"kind": "edit_property", "type_id": "person", "property_id": "birth_date"},
        _hefesto_proposal(property_proposals=[birth_date]),
    )
    old_birth = next(
        p
        for t in current["types"]
        if t["id"] == "person"
        for p in t["properties"]
        if p["id"] == "birth_date"
    )
    new_birth = next(
        p
        for t in birth_candidate["types"]
        if t["id"] == "person"
        for p in t["properties"]
        if p["id"] == "birth_date"
    )
    assert new_birth["description"] == "Date de naissance vérifiée."
    assert ("constraints" in new_birth) == ("constraints" in old_birth)
    validate_publish_compatibility(current, birth_candidate)

    current_with_constraints = json.loads(json.dumps(current))
    task = next(item for item in current_with_constraints["types"] if item["id"] == "task")
    restricted = next(item for item in task["properties"] if item["id"] == "depends_on")
    original_constraints = json.loads(json.dumps(restricted["constraints"]))
    proposal = _property_proposal(
        "depends_on", "Dépend de", "Tâches dont celle-ci dépend.", "array[note]"
    )
    edited = compose_hefesto_proposal(
        current_with_constraints,
        {"kind": "edit_property", "type_id": "task", "property_id": "depends_on"},
        _hefesto_proposal(property_proposals=[proposal]),
    )
    edited_task = next(item for item in edited["types"] if item["id"] == "task")
    edited_restricted = next(
        item for item in edited_task["properties"] if item["id"] == "depends_on"
    )
    assert edited_restricted["constraints"] == original_constraints
    assert edited_restricted["required"] == restricted["required"]
    assert edited_restricted["filterable"] == restricted["filterable"]
    assert [item for item in edited_task["properties"] if item["id"] != "depends_on"] == [
        item for item in task["properties"] if item["id"] != "depends_on"
    ]
    validate_publish_compatibility(current_with_constraints, edited)


@pytest.mark.parametrize("outcome", ["no_change", "clarification", "reuse_existing"])
def test_non_mutating_outcomes_preserve_the_schema(outcome):
    current = _schema()
    proposal = _hefesto_proposal(
        outcome=outcome,
        type_proposal=_type_proposal(),
        property_proposals=[_property_proposal("creator", "Créateur", "Auteur connu.")],
        selected_property_ids=["creator"],
    )
    assert compose_hefesto_proposal(current, {"kind": "create_type"}, proposal) == current


def test_composer_rejects_technical_duplicate_ids_and_existing_type_ids():
    current = _schema()
    duplicate_properties = _hefesto_proposal(
        type_proposal=_type_proposal(),
        property_proposals=[
            _property_proposal("creator", "Creator", "Creator."),
            _property_proposal("creator", "Creator two", "Creator two."),
        ],
        selected_property_ids=["creator"],
    )
    with pytest.raises(ForgeError, match="duplicate property proposal id"):
        compose_hefesto_proposal(current, {"kind": "create_type"}, duplicate_properties)
    colliding_type = _hefesto_proposal(type_proposal=_type_proposal("person"))
    with pytest.raises(ForgeError, match="type id already exists"):
        compose_hefesto_proposal(current, {"kind": "create_type"}, colliding_type)


def test_concurrent_draft_edits_have_one_winner(tmp_path):
    repository = ForgeDraftRepository(tmp_path / "forge.sqlite3")
    initial = _schema()
    draft = repository.create(
        "workspace",
        "actor",
        "concurrent",
        initial,
        {"kind": "create_property", "type_id": "person"},
    )
    candidates = []
    for label in ("Profession A", "Profession B"):
        candidate = json.loads(json.dumps(initial))
        person = next(item for item in candidate["types"] if item["id"] == "person")
        person["properties"].append(
            {
                "id": "profession",
                "value_type": "string",
                "required": False,
                "filterable": True,
                "description": label,
                "semantic_definition": label,
                "presentation": {"names": {"en": label}},
            }
        )
        candidates.append(candidate)

    def update(candidate):
        try:
            return repository.update(
                "workspace", "actor", "concurrent", draft["revision"], candidate
            )
        except ForgeError:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(update, candidates))
    winners = [result for result in results if result is not None]
    assert len(winners) == 1
    assert winners[0]["revision"] == draft["revision"] + 1


def _facet_proposal(facet_id: str = "client") -> dict:
    return {
        "id": facet_id,
        "name": "Cliente",
        "meaning": "Persona que compra al usuario.",
        "definition": "Papel de una persona que compra productos o servicios al usuario.",
        "presentation": {
            "names": {locale: "Cliente" for locale in ("es", "ca", "fr", "en")},
            "short_descriptions": {
                locale: "Compra al usuario." for locale in ("es", "ca", "fr", "en")
            },
        },
    }


def test_guided_draft_resolves_to_one_facet_and_keeps_that_scope(tmp_path):
    """The user states a need; Hefesto picks a facet; the draft is then that facet only."""
    repository = ForgeDraftRepository(tmp_path / "forge.sqlite3")
    initial = _schema()
    draft = repository.create("test", "edgar", "guided", initial, {"kind": "guide"})
    proposal = _hefesto_proposal(
        target={"kind": "add_facet", "type_id": "person"},
        facet_proposal=_facet_proposal(),
        property_proposals=[_property_proposal("client_since", "Cliente desde", "Año.")],
        selected_property_ids=["client_since"],
    )
    candidate = compose_hefesto_proposal(draft["document"], draft["scope"], proposal)
    person = next(item for item in candidate["types"] if item["id"] == "person")
    assert [facet["id"] for facet in person["facets"]] == ["client"]
    assert person["properties"][-1]["id"] == "client_since"
    assert person["properties"][-1]["facet"] == "client"
    validate_publish_compatibility(initial, candidate)

    updated = repository.update("test", "edgar", "guided", draft["revision"], candidate)
    assert updated["scope"]["_resolved"] == {"kind": "add_facet", "type_id": "person"}
    assert updated["scope"]["_created_facet_id"] == "client"

    # A later turn refines the same facet; touching another type is out of scope.
    refined = compose_hefesto_proposal(
        updated["document"],
        updated["scope"],
        _hefesto_proposal(
            facet_proposal=_facet_proposal("ignored"),
            property_proposals=[_property_proposal("client_tier", "Nivel", "Nivel del cliente.")],
            selected_property_ids=["client_tier"],
        ),
    )
    person = next(item for item in refined["types"] if item["id"] == "person")
    assert [facet["id"] for facet in person["facets"]] == ["client"]
    assert {p["id"] for p in person["properties"] if p.get("facet") == "client"} == {
        "client_since",
        "client_tier",
    }
    repository.update("test", "edgar", "guided", updated["revision"], refined)
    outside = json.loads(json.dumps(refined))
    next(item for item in outside["types"] if item["id"] == "project")["name"] = "Changed"
    with pytest.raises(ForgeError):
        validate_scope_change(
            refined,
            outside,
            repository.get("test", "edgar", "guided")["scope"]
            | {"kind": "add_facet", "type_id": "person"},
        )


def test_guided_draft_can_resolve_to_a_new_type_or_property():
    schema = _schema()
    as_type = compose_hefesto_proposal(
        schema,
        {"kind": "guide"},
        _hefesto_proposal(
            target={"kind": "create_type", "type_id": None}, type_proposal=_type_proposal()
        ),
    )
    assert any(item["id"] == "book_character" for item in as_type["types"])
    as_property = compose_hefesto_proposal(
        schema,
        {"kind": "guide"},
        _hefesto_proposal(
            target={"kind": "create_property", "type_id": "person"},
            property_proposals=[_property_proposal("nickname_es", "Apodo", "Apodo.")],
        ),
    )
    person = next(item for item in as_property["types"] if item["id"] == "person")
    assert person["properties"][-1]["id"] == "nickname_es"
    with pytest.raises(ForgeError, match="must name the object"):
        compose_hefesto_proposal(schema, {"kind": "guide"}, _hefesto_proposal())
