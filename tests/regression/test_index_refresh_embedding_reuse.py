"""Regression (DEV 20/12 21:29, 81 s request): each WRITE unit refreshed both indexes and the
context and semantic indexes embedded the same changed projections twice, in batches large
enough to grow the runtime by about 1 GB on the Raspberry Pi.

Offline and synthetic: a fake ``fastembed`` module stands in for the local model (no model
files, no network, no vault of the user). The real ContextIndex and SemanticEntityIndex refresh
a synthetic vault. Expected technical behaviour:

- one refresh after a WRITE embeds each changed projection once, even though both indexes
  need it; the second index reuses the vector;
- the model is called in batches of at most ``DOCUMENT_EMBEDDING_BATCH_SIZE``;
- the vectors stored after the incremental refresh equal those of a full rebuild;
- the memory of document vectors is bounded and its vectors are read-only;
- the refresh stays per unit: a Notes read (backlinks, query, hierarchy, chips) on an
  unrefreshed index is refused as stale, which is why the refresh is not deferred to the end of the request.
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
import types
from pathlib import Path

import numpy as np
import pytest

from odyssey_core import semantic
from odyssey_core.note_queries import NotesQueryError, NotesQueryService
from odyssey_core.semantic import FastEmbedTextEmbedder, SemanticEntityIndex
from tests.core.test_note_queries import ROOT, service, write

DAY = "2026-12-20T00:00:00Z"


class _FakeModel:
    calls: list[list[str]] = []
    batch_sizes: list[int] = []

    def __init__(self, **_kwargs):
        pass

    def embed(self, texts, batch_size=256):
        texts = list(texts)
        type(self).calls.append(texts)
        type(self).batch_sizes.append(batch_size)
        for start in range(0, len(texts), batch_size):
            for text in texts[start : start + batch_size]:
                digest = hashlib.sha256(text.encode("utf-8")).digest()
                yield np.frombuffer(digest[:16], dtype=np.uint8).astype(np.float32) + 1.0

    def query_embed(self, texts):
        return self.embed(texts)


@pytest.fixture
def embedder(monkeypatch) -> FastEmbedTextEmbedder:
    _FakeModel.calls = []
    _FakeModel.batch_sizes = []
    module = types.ModuleType("fastembed")
    module.TextEmbedding = _FakeModel
    module.__version__ = "fake"
    monkeypatch.setitem(sys.modules, "fastembed", module)
    return FastEmbedTextEmbedder(local_files_only=True)


def _vectors(path: Path) -> dict[str, bytes]:
    with sqlite3.connect(path) as db:
        rows = dict(db.execute("SELECT id, embedding FROM notes"))
        rows.update(
            {
                f"in:{target}:{locator}": vector
                for target, locator, vector in db.execute(
                    "SELECT target_id, locator, embedding FROM incoming_evidence"
                )
            }
        )
    return rows


def _vault(tmp_path: Path, embedder: FastEmbedTextEmbedder):
    schema = json.loads((ROOT / "config/note-schema.json").read_text())
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    for i in range(6):
        write(
            vault,
            f"people/p{i}.md",
            f"p{i}",
            f"Persona {i}",
            f"- Coincide con [[people/p{(i + 1) % 6}|Persona {(i + 1) % 6}]].\n",
            updated=DAY,
            note_type="person",
        )
    semantic_index = SemanticEntityIndex(tmp_path / "semantic.sqlite3")
    notes.context_index.rebuild(notes.repository, schema, embedder)
    semantic_index.rebuild(notes.repository, schema, embedder)
    return schema, notes, vault, semantic_index


def _refresh(notes, semantic_index, schema, embedder, ids):
    notes.context_index.refresh_notes(notes.repository, schema, embedder, note_ids=ids)
    semantic_index.refresh_notes(notes.repository, schema, embedder, note_ids=ids)


def test_one_refresh_embeds_each_changed_projection_once(tmp_path, embedder):
    schema, notes, vault, semantic_index = _vault(tmp_path, embedder)
    assert max(_FakeModel.batch_sizes) <= semantic.DOCUMENT_EMBEDDING_BATCH_SIZE
    page = vault / "people/p1.md"
    page.write_text(page.read_text() + "- Se mudó con [[people/p4|Persona 4]].\n")
    _FakeModel.calls = []

    _refresh(notes, semantic_index, schema, embedder, ("p1",))

    embedded = [text for call in _FakeModel.calls for text in call]
    assert embedded, "the changed note must be embedded"
    assert len(embedded) == len(set(embedded)), "a projection was embedded twice"
    assert len(_FakeModel.calls) == 1, "the second index must reuse the first index's vectors"
    assert NotesQueryService(notes.repository, schema, notes.context_index).details(("p1",))


def test_incremental_vectors_equal_a_full_rebuild(tmp_path, embedder):
    schema, notes, vault, semantic_index = _vault(tmp_path, embedder)
    for k in (2, 3):
        page = vault / f"people/p{k}.md"
        page.write_text(page.read_text() + f"- Hecho sintético {k} con [[people/p0|Persona 0]].\n")
        _refresh(notes, semantic_index, schema, embedder, (f"p{k}",))
    rebuilt_context = tmp_path / "rebuilt-context.sqlite3"
    rebuilt_semantic = tmp_path / "rebuilt-semantic.sqlite3"
    fresh = FastEmbedTextEmbedder(local_files_only=True)
    type(notes.context_index)(rebuilt_context).rebuild(notes.repository, schema, fresh)
    SemanticEntityIndex(rebuilt_semantic).rebuild(notes.repository, schema, fresh)

    assert _vectors(notes.context_index.path) == _vectors(rebuilt_context)
    assert _vectors(semantic_index.path) == _vectors(rebuilt_semantic)


def test_vector_memory_is_bounded_ordered_and_read_only(embedder, monkeypatch):
    monkeypatch.setattr(semantic, "DOCUMENT_VECTOR_MEMORY", 3)
    first = embedder.embed_documents(["a", "b", "a"])
    assert [v.tobytes() for v in first] == [
        first[0].tobytes(),
        first[1].tobytes(),
        first[0].tobytes(),
    ]
    assert first[0].tobytes() != first[1].tobytes()
    with pytest.raises(ValueError):
        first[0][0] = 0.0
    embedder.embed_documents(["c", "d", "e"])
    _FakeModel.calls = []
    embedder.embed_documents(["a"])
    assert _FakeModel.calls == [["a"]], "the oldest vector must have been forgotten"


def test_refresh_stays_per_unit_because_reads_refuse_a_stale_index(tmp_path, embedder):
    schema, notes, vault, semantic_index = _vault(tmp_path, embedder)
    page = vault / "people/p5.md"
    page.write_text(page.read_text() + "- Un hecho escrito por una unidad anterior.\n")

    reader = NotesQueryService(notes.repository, schema, notes.context_index)
    with pytest.raises(NotesQueryError, match="stale"):
        reader.backlinks_all("p0")

    _refresh(notes, semantic_index, schema, embedder, ("p5",))
    assert "p5" in [item.source.id for item in reader.backlinks_all("p0").items]


def test_refresh_phases_are_metrics_without_content(tmp_path, embedder):
    from odyssey_core.refresh_phases import REFRESH_PHASES, REFRESH_RESOURCES

    schema, notes, vault, semantic_index = _vault(tmp_path, embedder)
    page = vault / "people/p2.md"
    page.write_text(page.read_text() + "- Persona 2 visitó un lugar secreto.\n")
    collected: dict[str, list] = {}
    measured: dict[str, list] = {}
    for name, index in (("context", notes.context_index), ("semantic", semantic_index)):
        phases: list = []
        resources: list = []
        token = REFRESH_PHASES.set(phases)
        resources_token = REFRESH_RESOURCES.set(resources)
        try:
            index.refresh_notes(notes.repository, schema, embedder, note_ids=("p2",))
        finally:
            REFRESH_PHASES.reset(token)
            REFRESH_RESOURCES.reset(resources_token)
        collected[name] = phases
        measured[name] = resources
    # Thread CPU and page faults come per phase, under the same names, and only when asked.
    for name, phases in collected.items():
        assert [phase for phase, *_ in measured[name]] == [phase for phase, _, _ in phases]
        for _phase, cpu, major, minor in measured[name]:
            assert cpu >= 0 and major >= 0 and minor >= 0
    context_names = [phase for phase, _, _ in collected["context"]]
    assert {"snapshot", "relations", "integrity", "lock", "write", "commit"} <= set(context_names)
    assert any(name.startswith("embed[") for name in context_names)
    # embed[N] counts the texts each index lacks; the semantic ones come from vector memory.
    assert [n for n, _, _ in collected["semantic"] if n.startswith("embed[")] == [
        n for n in context_names if n.startswith("embed[")
    ]
    for phases in collected.values():
        for name, started, duration in phases:
            assert len(name) <= 40 and "secreto" not in name and "/" not in name
            assert duration >= 0 and started > 0
