"""Technical spec for READ multi-hop evidence (cases REG-READ-R08, R10, R18; no model, no API).

The same synthetic vaults as the live READ battery. explore_relations, chained over its own
frontier as the agent does, must reach every note an indirect answer needs, through explicit
relations only (properties, links and their inverses), and must never connect notes that no
relation connects. It must return the same evidence however the vault is grounded.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from odyssey_core.context import ContextIndex
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.storage import VaultRepository
from odyssey_runtime.single_agent import agent as single_agent
from tests.core.test_note_queries import Embedder, write

CASES = Path(__file__).parent / "cases/read-relations.json"
DAY = "2026-12-20T00:00:00Z"


def _case(case_id: str):
    data = json.loads(CASES.read_text(encoding="utf-8"))
    schema = json.loads((CASES.parent / data["schema_file"]).read_text(encoding="utf-8"))
    return schema, next(case for case in data["cases"] if case["id"] == case_id)


def _agent(tmp_path: Path, case_id: str):
    schema, case = _case(case_id)
    vault = tmp_path / "vault"
    vault.mkdir()
    for note in case["synthetic_notes"]:
        write(
            vault,
            note["path"],
            note["note_id"],
            note["name"],
            note["content"],
            updated=DAY,
            note_type=note["note_type"],
            properties=note.get("properties") or {},
        )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "context.sqlite3")
    index.rebuild(repository, schema, Embedder())
    agent = object.__new__(single_agent.SingleAgent)
    agent.repository, agent.schema, agent.context_index = repository, schema, index
    agent._explored = set()
    assert NotesQueryService(repository, schema, index).details(("alex-test",))
    return agent


def _reach(agent, start: list[str], calls: int = 6) -> tuple[set[str], list[dict]]:
    """Chain explorations over the returned frontier, as the agent does, within its budget."""
    reached, edges, pending = set(start), [], list(start)
    for _ in range(calls):
        if not pending:
            break
        result = agent._explore_relations({"note_ids": pending, "depth": 2, "max_neighbors": 40})
        reached.update(result["nodes"])
        edges.extend(result["edges"])
        pending = result["frontier"]
    return reached, edges


def test_r10_prerequisite_chain_is_reached_in_one_exploration(tmp_path) -> None:
    agent = _agent(tmp_path, "REG-READ-R10")
    result = agent._explore_relations({"note_ids": ["redes"], "depth": 2, "max_neighbors": 40})
    assert {"algebra", "derivadas", "vectores", "funciones"} <= set(result["nodes"])
    assert "grafos" not in result["nodes"], "no relation reaches an unrelated concept"
    via = {(edge["from"], edge["to"]): edge["via"] for edge in result["edges"]}
    assert via[("algebra", "vectores")] == "property:requires"


@pytest.mark.parametrize(
    ("case_id", "needed", "unrelated"),
    [
        ("REG-READ-R08", {"t1", "faro", "acme"}, {"delta", "brisa-sl"}),
        ("REG-READ-R18", {"t1", "faro", "acme"}, {"delta", "brisa-sl", "calella", "espana"}),
    ],
)
def test_indirect_chain_through_inverse_and_direct_properties(
    tmp_path, case_id, needed, unrelated
) -> None:
    agent = _agent(tmp_path, case_id)
    reached, edges = _reach(agent, ["ainhoa-ortega"])
    assert needed <= reached
    assert not reached & unrelated, "the answer must not borrow another client's country"
    assert {"from": "t1", "to": "ainhoa-ortega", "direction": "in"}.items() <= next(
        edge for edge in edges if edge["from"] == "t1" and edge["to"] == "ainhoa-ortega"
    ).items()


def test_location_chain_is_reached_by_chaining_frontiers(tmp_path) -> None:
    agent = _agent(tmp_path, "REG-READ-R18")
    reached, _ = _reach(agent, ["brisa-sl"])
    assert {"calella", "maresme", "catalunya", "espana", "europa"} <= reached


def test_one_exploration_reads_and_lists_the_vault_once(tmp_path, monkeypatch) -> None:
    """Latency (study 20/12: 2.8-4.4 s per call at 2 877 notes): no per-level or per-note
    re-reading of the whole vault; the index is not needed to explore."""
    agent = _agent(tmp_path, "REG-READ-R18")
    counts = {"list": 0, "ground": 0, "index": 0}
    listing = VaultRepository.list_markdown_paths
    grounding = NotesQueryService._grounded_vault_notes
    indexed = NotesQueryService._grounded_index_notes

    def count(name, original):
        def wrapper(*args, **kwargs):
            counts[name] += 1
            return original(*args, **kwargs)

        return wrapper

    monkeypatch.setattr(VaultRepository, "list_markdown_paths", count("list", listing))
    monkeypatch.setattr(NotesQueryService, "_grounded_vault_notes", count("ground", grounding))
    monkeypatch.setattr(NotesQueryService, "_grounded_index_notes", count("index", indexed))
    result = agent._explore_relations({"note_ids": ["brisa-sl"], "depth": 2, "max_neighbors": 40})
    assert len(result["nodes"]) > 3
    assert counts == {"list": 2, "ground": 1, "index": 0}
