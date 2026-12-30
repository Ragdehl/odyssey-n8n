"""Declarative note-type onboarding of an agent template through Hefesto (28/12/2026).

Synthetic and offline, from an account whose schema has none of the template's types (as a new
account): the space names what is missing; the person chooses to reuse an existing type for a
role or to prepare the template's definitions; Hefesto's ordinary schema-evolution draft holds
them until the person approves and publishes it. No model is called; nothing is published
without that gesture; the vault fixture is never written.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from odyssey_core.context import ContextIndex
from odyssey_core.forge import ForgeDraftRepository, compose_evolve_proposal
from odyssey_core.local_conversations import ConversationRootResolver
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.storage import VaultRepository
from odyssey_runtime import agent_templates
from odyssey_runtime.composition import RuntimeComposition
from odyssey_runtime.gaia import GaiaDesigner
from tests.core.test_thread_follow_up import NOW, SCHEMA, Embedder
from tests.core.test_thread_follow_up import _write as _write_note
from tests.runtime.test_agent_templates import _activate
from tests.runtime.test_personal_agents import ALEX, _gaia_answer, _op, _vault_digest


def _runtime(tmp_path: Path, schema: dict, notes=()):
    vault = tmp_path / "vault"
    vault.mkdir(parents=True, exist_ok=True)
    for path, note_id, name, extra in notes:
        _write_note(vault, path, note_id, name, "", **extra)
    shared = copy.deepcopy(schema)  # one dict, shared by Notes and publication (as deployed)
    schema_path = tmp_path / "note-schema.json"
    schema_path.write_text(json.dumps(shared, ensure_ascii=False, indent=2) + "\n")
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(repository, shared, Embedder())
    return RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=NotesQueryService(repository, shared, index),
        canonical_schema=shared,
        canonical_schema_path=schema_path,
        publish_schema_indexes=lambda candidate: None,
        forge_repository=ForgeDraftRepository(tmp_path / "forge.sqlite3"),
        gaia_designer=GaiaDesigner(synthetic=_gaia_answer),
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
    )


def _states(plan):
    return {row["id"]: row["state"] for row in plan["types"]}


def _publish(runtime, draft_id):
    draft = _op(runtime, ALEX, "forge_load", draft_id=draft_id)
    approved = _op(
        runtime, ALEX, "forge_approve", draft_id=draft_id, expected_revision=draft["revision"]
    )
    return _op(
        runtime, ALEX, "forge_publish", draft_id=draft_id, expected_revision=approved["revision"]
    )


def test_a_new_account_prepares_the_template_types_with_hefesto_and_its_consent(tmp_path) -> None:
    runtime = _runtime(tmp_path, SCHEMA)
    before_schema = (tmp_path / "note-schema.json").read_text()
    vault = _vault_digest(tmp_path)
    agent = _activate(runtime)
    plan = _op(runtime, ALEX, "agent_types", agent_id=agent["agent_id"])
    assert _states(plan) == {"goal": "missing", "knowledge": "missing"}
    goal = next(row for row in plan["types"] if row["id"] == "goal")
    # The generic Objetivo type can be served by the person's existing project type instead.
    assert goal["alternatives"] == [{"id": "project", "name": "Project"}]
    assert "draft" not in plan  # reading prepares nothing
    space = _op(runtime, ALEX, "agent_space", agent_id=agent["agent_id"])
    assert {s["id"]: s.get("missing_types") for s in space["sections"] if s["kind"] == "notes"} == {
        "goals": ["goal"],
        "knowledge": ["knowledge"],
    }
    # The gesture: prepare with Hefesto. A draft in Hefesto's thread, nothing published yet.
    prepared = _op(runtime, ALEX, "agent_types", agent_id=agent["agent_id"], prepare=True)
    draft_ref = prepared["draft"]
    assert draft_ref["state"] == "draft"
    assert draft_ref["conversation_id"] == f"hefesto-{draft_ref['draft_id']}"
    assert (tmp_path / "note-schema.json").read_text() == before_schema
    assert _states(_op(runtime, ALEX, "agent_types", agent_id=agent["agent_id"])) == {
        "goal": "missing",
        "knowledge": "missing",
    }
    draft = _op(runtime, ALEX, "forge_load", draft_id=draft_ref["draft_id"])
    proposal = draft["history"][-1]
    assert proposal["role"] == "assistant" and proposal["outcome"] == "change"
    # Hefesto's own change shape: a later turn with Hefesto starts from these changes.
    assert [change["type_proposal"]["id"] for change in proposal["changes"]] == [
        "goal",
        "knowledge",
    ]
    assert [
        row["type_id"] for row in proposal["change_summary"] if row["kind"] == "create_type"
    ] == [
        "goal",
        "knowledge",
    ]
    types = {row["id"]: row for row in draft["document"]["types"]}
    knowledge_goals = next(p for p in types["knowledge"]["properties"] if p["id"] == "goals")
    assert knowledge_goals["constraints"]["target_types"] == ["goal"]
    # Preparing again is the same draft (idempotent), not a second one.
    again = _op(runtime, ALEX, "agent_types", agent_id=agent["agent_id"], prepare=True)
    assert again["draft"]["draft_id"] == draft_ref["draft_id"]
    # The person approves and publishes in Hefesto: only then do the types exist.
    _publish(runtime, draft_ref["draft_id"])
    assert _states(_op(runtime, ALEX, "agent_types", agent_id=agent["agent_id"])) == {
        "goal": "present",
        "knowledge": "present",
    }
    space = _op(runtime, ALEX, "agent_space", agent_id=agent["agent_id"])
    notes = {s["id"]: s for s in space["sections"] if s["kind"] == "notes"}
    assert notes["goals"]["types"] == ["goal"] and notes["goals"]["missing_types"] == []
    assert notes["knowledge"]["group_by"] == "knowledge_state"
    assert notes["goals"]["reused"] is False and "unrelated" not in notes["goals"]
    assert _vault_digest(tmp_path) == vault  # no note was written


def test_reusing_an_existing_type_for_a_role_prepares_only_the_rest(tmp_path) -> None:
    runtime = _runtime(tmp_path, SCHEMA)
    agent = _activate(runtime)
    with pytest.raises(ValueError, match="existing ordinary note type"):
        _op(runtime, ALEX, "agent_types", agent_id=agent["agent_id"],
            expected_revision=agent["revision"], bindings={"goal": "spaceship"})  # fmt: skip
    with pytest.raises(ValueError, match="existing ordinary note type"):
        _op(runtime, ALEX, "agent_types", agent_id=agent["agent_id"],
            expected_revision=agent["revision"], bindings={"goal": "calendar_day"})  # fmt: skip
    chosen = _op(runtime, ALEX, "agent_types", agent_id=agent["agent_id"],
                 expected_revision=agent["revision"], bindings={"goal": "project"}, prepare=True)  # fmt: skip
    assert _states(chosen) == {"goal": "reused", "knowledge": "missing"}
    assert next(r for r in chosen["types"] if r["id"] == "goal")["bound_to"] == "project"
    draft = _op(runtime, ALEX, "forge_load", draft_id=chosen["draft"]["draft_id"])
    assert [c["type_proposal"]["id"] for c in draft["history"][-1]["changes"]] == ["knowledge"]
    types = {row["id"]: row for row in draft["document"]["types"]}
    assert "goal" not in types
    goals = next(p for p in types["knowledge"]["properties"] if p["id"] == "goals")
    assert goals["constraints"]["target_types"] == ["project"]  # the link follows the choice
    space = _op(runtime, ALEX, "agent_space", agent_id=agent["agent_id"])
    by_id = {s["id"]: s for s in space["sections"]}
    assert by_id["goals"]["types"] == ["project"] and by_id["goals"]["missing_types"] == []
    assert by_id["goals"]["reused"] is True
    # A stale revision changes nothing; undoing the choice returns the role to missing.
    with pytest.raises(Exception, match="stale"):
        _op(runtime, ALEX, "agent_types", agent_id=agent["agent_id"],
            expected_revision=agent["revision"], bindings={"goal": None})  # fmt: skip
    undone = _op(runtime, ALEX, "agent_types", agent_id=agent["agent_id"],
                 expected_revision=chosen["revision"], bindings={"goal": None})  # fmt: skip
    assert _states(undone)["goal"] == "missing"


def _schema_with_knowledge(bindings):
    changes = agent_templates.evolve_changes("quiron", ["knowledge"], bindings)
    return compose_evolve_proposal(SCHEMA, changes)


def _project(note_id, name):
    return (f"projects/{note_id}.md", note_id, name, {"type": "project"})


def _knowledge(note_id, name, goals):
    return (f"knowledge/{note_id}.md", note_id, name, {"type": "knowledge", "goals": goals})


def test_a_reused_type_shows_only_the_goals_the_agent_s_knowledge_serves(tmp_path) -> None:
    schema = _schema_with_knowledge({"goal": "project"})
    runtime = _runtime(tmp_path, schema, [
        _project("rag", "Sistema RAG"), _project("piso", "Reforma del piso"),
        _knowledge("emb", "Embeddings", ["rag"]),
    ])  # fmt: skip
    agent = _activate(runtime)
    _op(runtime, ALEX, "agent_types", agent_id=agent["agent_id"],
        expected_revision=agent["revision"], bindings={"goal": "project"})  # fmt: skip
    space = _op(runtime, ALEX, "agent_space", agent_id=agent["agent_id"])
    by_id = {s["id"]: s for s in space["sections"]}
    assert [item["id"] for item in by_id["knowledge"]["items"]] == ["emb"]
    # The person's other projects are theirs, not this agent's: counted, not listed.
    assert [item["id"] for item in by_id["goals"]["items"]] == ["rag"]
    assert by_id["goals"]["unrelated"] == 1 and by_id["goals"]["related_to"] == ["knowledge"]


def test_relations_are_structural_in_either_direction_and_count_what_they_leave_out() -> None:
    """The plan keeps the rows linked to the shown goals or knowledge, whichever note names
    the other; a section is filtered against what the sections it names show."""

    class Notes:
        def query(self, **kwargs):
            assert kwargs["mode"] == "snapshot"

            class Item:
                def __init__(self, note_id, properties):
                    self.id, self.name, self.type, self.tags = note_id, note_id, "task", ()
                    self.created_at = self.updated_at = NOW
                    self.properties = properties

            rows = {"t1": {"project": "rag"}, "t2": {}, "t3": {}}
            return type("Page", (), {"items": [Item(i, rows[i]) for i in kwargs["snapshot_ids"]]})

    runtime = RuntimeComposition.__new__(RuntimeComposition)
    object.__setattr__(runtime, "notes_service", Notes())
    schema_types = {
        "task": {"properties": [{"id": "project", "value_type": "note"}]},
        "project": {"properties": []},
        "knowledge": {"properties": [{"id": "goals", "value_type": "array[note]"},
                                     {"id": "practice", "value_type": "array[note]"}]},
    }  # fmt: skip
    space = [
        {"kind": "notes", "id": "goals", "related_to": {"sections": ["knowledge"], "when": "always"}},
        {"kind": "notes", "id": "knowledge"},
        {"kind": "schedule", "id": "plan", "related_to": {"sections": ["goals", "knowledge"], "when": "always"}},
    ]  # fmt: skip
    sections = [
        {"id": "goals", "items": [{"id": "rag", "type": "project", "properties": {}},
                                  {"id": "piso", "type": "project", "properties": {}}]},
        {"id": "knowledge", "items": [{"id": "emb", "type": "knowledge",
                                       "properties": {"goals": ["rag"], "practice": ["t3"]}}]},
        {"id": "plan", "items": [{"id": "t1", "note_id": "t1"}, {"id": "t2", "note_id": "t2"},
                                 {"id": "t3", "note_id": "t3"}]},
    ]  # fmt: skip
    runtime._relate_space_sections(space, sections, schema_types)
    goals, _knowledge_section, plan = sections
    assert [item["id"] for item in goals["items"]] == ["rag"] and goals["unrelated"] == 1
    # t1 names the goal (task → project); t3 is named by the knowledge (knowledge → task).
    assert [item["id"] for item in plan["items"]] == ["t1", "t3"] and plan["unrelated"] == 1
    assert "properties" not in plan["items"][0]  # the calendar rows keep their own shape


def test_the_template_declares_roles_alternatives_and_relations() -> None:
    template = agent_templates.get("quiron")
    by_id = {section["id"]: section for section in template["space"]}
    assert by_id["goals"]["types"] == ["goal"]
    assert by_id["goals"]["related_to"] == {"sections": ["knowledge"], "when": "reused"}
    assert by_id["plan"]["related_to"] == {"sections": ["goals", "knowledge"], "when": "always"}
    suggested = {item["id"]: item for item in template["suggested_types"]}
    assert suggested["goal"]["alternatives"] == ["project"]
    with pytest.raises(agent_templates.AgentTemplateError, match="related_to"):
        agent_templates.check_space(
            [{"kind": "notes", "id": "aa", "types": ["x"], "related_to": {"sections": ["bb"]}}]
        )


def test_a_template_goal_shows_its_knowledge_progress_in_the_space_from_hades_notes(
    tmp_path,
) -> None:
    """Edgar 28/12: progress is a generic property; Quirón's Objetivo declares one over its
    knowledge (understood or applied), shown with the same summary as Hades lists."""
    schema = compose_evolve_proposal(
        SCHEMA, agent_templates.evolve_changes("quiron", ["goal", "knowledge"], {})
    )
    goal_type = next(row for row in schema["types"] if row["id"] == "goal")
    assert (
        next(p for p in goal_type["properties"] if p["id"] == "knowledge_progress")["constraints"][
            "progress"
        ]["mode"]
        == "relations"
    )
    runtime = _runtime(tmp_path, schema, [
        ("goals/g1.md", "g1", "Applied AI Engineer", {"type": "goal"}),
        ("goals/g2.md", "g2", "Sin conocimientos", {"type": "goal"}),
        ("knowledge/k1.md", "k1", "Embeddings", {"type": "knowledge", "goals": ["g1"], "knowledge_state": "applied"}),
        ("knowledge/k2.md", "k2", "RAG", {"type": "knowledge", "goals": ["g1"], "knowledge_state": "learning"}),
        ("knowledge/k3.md", "k3", "Agentes", {"type": "knowledge", "knowledge_state": "understood"}),
    ])  # fmt: skip
    agent = _activate(runtime)
    space = _op(runtime, ALEX, "agent_space", agent_id=agent["agent_id"])
    goals = {
        item["id"]: item for s in space["sections"] if s["id"] == "goals" for item in s["items"]
    }
    assert goals["g1"]["progress"]["knowledge_progress"] == {
        "mode": "relations", "state": "ok", "value": 50, "basis": {"counted": 2, "done": 1}
    }  # fmt: skip
    assert goals["g2"]["progress"]["knowledge_progress"]["state"] == "not_computable"
    # The template proposes no progress when Objetivo is served by the person's own type.
    reused = agent_templates.evolve_changes(
        "quiron", ["knowledge"], {"goal": "project"}, {"project"}
    )
    assert all("knowledge_progress" not in str(change) for change in reused)


def test_a_template_goal_counts_its_tasks_and_sub_goals_apart_from_its_knowledge(tmp_path) -> None:
    """Edgar 29/12: a goal's overall progress comes from its linked tasks (each task type's own
    declared completion, no fixed status values) and its sub-goals' progress, separate from
    knowledge progress; proposed only with a task type that has a completion."""
    product = json.loads(
        (Path(__file__).resolve().parents[2] / "config/note-schema.json").read_text()
    )
    # Goal and Knowledge are native types of the product schema since 29/12: nothing to prepare.
    schema = product
    goal_type = next(row for row in schema["types"] if row["id"] == "goal")
    by_id = {p["id"]: p for p in goal_type["properties"]}
    assert {"parent_goal", "tasks", "goal_progress", "knowledge_progress"} <= set(by_id)
    runtime = _runtime(tmp_path, schema, [
        ("goals/g1.md", "g1", "Applied AI Engineer", {"type": "goal", "tasks": ["t1", "t2", "t3"]}),
        ("goals/g2.md", "g2", "Primer RAG", {"type": "goal", "parent_goal": "g1", "tasks": ["t4"]}),
        ("tasks/t1.md", "t1", "Curso", {"type": "task", "status": "completed"}),
        ("tasks/t2.md", "t2", "Proyecto", {"type": "task", "status": "pending"}),
        ("tasks/t3.md", "t3", "Descartada", {"type": "task", "status": "cancelled"}),
        ("tasks/t4.md", "t4", "Índice", {"type": "task", "status": "completed"}),
        ("knowledge/k1.md", "k1", "Embeddings", {"type": "knowledge", "goals": ["g1"], "knowledge_state": "learning"}),
    ])  # fmt: skip
    agent = _activate(runtime)
    space = _op(runtime, ALEX, "agent_space", agent_id=agent["agent_id"])
    goals = {
        item["id"]: item for s in space["sections"] if s["id"] == "goals" for item in s["items"]
    }
    # t1 done, t2 open, t3 cancelled (left out), sub-goal g2 at 100%: (1 + 0 + 1) / 3.
    assert goals["g1"]["progress"]["goal_progress"]["value"] == 67
    assert goals["g2"]["progress"]["goal_progress"]["value"] == 100
    assert goals["g1"]["progress"]["knowledge_progress"]["value"] == 0  # knowledge stays apart
    # Without a task type the relation and its source are left out; sub-goals remain.
    alone = agent_templates.evolve_changes("quiron", ["goal", "knowledge"], {}, {})
    goal = next(c for c in alone if c["type_proposal"]["id"] == "goal")
    props = {p["id"]: p for p in goal["property_proposals"]}
    assert "tasks" not in props
    assert [s["type"] for s in props["goal_progress"]["constraints"]["progress"]["sources"]] == [
        "goal"
    ]
