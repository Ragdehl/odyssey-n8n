"""Study prototype: explore_relations reuses Notes details and backlinks (no second index)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from odyssey_runtime.single_agent import agent as single_agent
from tests.core.test_note_queries import ROOT, Embedder, service, write


@pytest.fixture(name="schema")
def _schema() -> dict:
    return json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))


def _agent(notes, schema):
    agent = object.__new__(single_agent.SingleAgent)
    agent.repository, agent.schema, agent.context_index = (
        notes.repository,
        schema,
        notes.context_index,
    )
    agent._explored = set()
    return agent


def _vault(tmp_path: Path, schema: dict):
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    day = "2026-09-20T00:00:00Z"
    write(vault, "people/ana.md", "ana", "Ana", "", updated=day, note_type="person")
    write(
        vault,
        "people/bo.md",
        "bo",
        "Bo",
        "- Bo works with [[people/ana|Ana]].\n",
        updated=day,
        note_type="person",
    )
    write(vault, "projects/faro.md", "faro", "Faro", "", updated=day)
    write(
        vault,
        "tasks/t1.md",
        "t1",
        "Logo",
        "",
        updated=day,
        note_type="task",
        properties={"assignee": "ana", "project": "faro"},
    )
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    return notes


def test_explore_returns_property_and_fact_relations_in_both_directions(
    tmp_path: Path, schema: dict
) -> None:
    agent = _agent(_vault(tmp_path, schema), schema)
    out = agent._explore_relations({"note_ids": ["ana"], "depth": 2, "max_neighbors": 10})
    edges = {(e["from"], e["to"], e["direction"], e["via"]) for e in out["edges"]}
    assert ("t1", "ana", "in", "property:assignee") in edges
    # #187: Bo's unmarked line sits before any history, so it is Bo's editorial content (the
    # same boundary read_notes uses): a link the person wrote, not a confirmed fact.
    assert ("bo", "ana", "in", "text_link") in edges
    assert ("t1", "faro", "out", "property:project") in edges  # second hop from the task
    assert set(out["nodes"]) >= {"ana", "t1", "bo", "faro"}


def test_explore_does_not_reexpand_and_bounds_fanout_and_budget(
    tmp_path: Path, schema: dict, monkeypatch
) -> None:
    agent = _agent(_vault(tmp_path, schema), schema)
    first = agent._explore_relations({"note_ids": ["ana"], "depth": 1, "max_neighbors": 1})
    assert sum(first["omitted_relations"].values()) == 1 and len(first["edges"]) == 1
    again = agent._explore_relations({"note_ids": ["ana"], "depth": 1, "max_neighbors": 5})
    assert again["already_explored"] == ["ana"] and again["edges"] == []
    monkeypatch.setattr(single_agent, "EXPLORE_BUDGET", 2)
    rest = agent._explore_relations({"note_ids": ["t1", "bo"], "depth": 2, "max_neighbors": 5})
    assert rest["budget_remaining"] == 0 and "bo" in rest["frontier"]
