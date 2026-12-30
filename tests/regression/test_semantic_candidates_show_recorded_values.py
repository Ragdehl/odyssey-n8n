"""Regression (DEV 24/12, «mi madre» reminder): a ranked candidate carries its recorded values.

The planner searched «my mother» semantically, read four candidates that were not her and closed
the reference as ambiguous without candidates, although a person note records
relationship_to_user=madre. Each semantic candidate now carries the values of the fields its
NoteSchema declares filterable (generic: any type, any field), so the planner judges candidates
on recorded data. Note-valued fields stay out, values are bounded, nothing is inferred.
"""

import json
from pathlib import Path

from odyssey_core.context import ContextIndex
from odyssey_core.storage import VaultRepository
from odyssey_runtime.single_agent.agent import SingleAgent
from tests.core.test_thread_follow_up import Embedder, _write

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "tests/regression/schemas/write-enrichment.json").read_text())


def _agent(tmp_path: Path) -> SingleAgent:
    vault = tmp_path / "vault"
    _write(vault, "people/gemma.md", "gemma", "Gemma", "", relationship_to_user=["madre"])
    _write(vault, "people/chelo.md", "chelo", "Chelo", "", relationship_to_user=["tía", "madrina"])
    _write(vault, "people/isaac.md", "isaac", "Isaac", "")
    for item in ("people/gemma.md", "people/chelo.md", "people/isaac.md"):
        text = (
            (vault / item)
            .read_text()
            .replace('schema_version: "', f'schema_version: "{SCHEMA["schema_version"]}')
        )
        (vault / item).write_text(text)
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(repository, SCHEMA, Embedder())
    return SingleAgent(
        None,
        schema=SCHEMA,
        repository=repository,
        context_index=index,
        embedder=Embedder(),
        self_id=None,
        clock={},
    )


def test_semantic_candidates_carry_their_filterable_recorded_values(tmp_path):
    agent = _agent(tmp_path)
    result = agent._search_semantic({"query": "mi madre", "limit": 10, "scope_sql": None})
    by_id = {row["id"]: row for row in result["candidates"]}
    assert by_id["gemma"]["properties"] == {"relationship_to_user": ["madre"]}
    assert sorted(by_id["chelo"]["properties"]["relationship_to_user"]) == ["madrina", "tía"]
    assert "properties" not in by_id["isaac"]  # nothing recorded: nothing shown, nothing inferred
    assert set(by_id["gemma"]) == {"id", "name", "type", "similarity", "properties"}


def test_no_candidate_means_no_property_query(tmp_path):
    agent = _agent(tmp_path)
    assert agent._filterable_values([]) == {}
