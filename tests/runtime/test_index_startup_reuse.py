"""Reuse a complete derived snapshot at restart, or reconstruct from Markdown."""
from __future__ import annotations

import os
import sqlite3
from copy import deepcopy

import pytest

from odyssey_core.context import ContextIndex
from odyssey_core.semantic import SemanticEntityIndex
from odyssey_core.storage import VaultRepository
from odyssey_runtime.index_startup import indexes_reusable
from tests.core.test_context import KeywordEmbedder, note, write_note
from tests.core.test_context import schema as loaded_schema


@pytest.fixture
def indexes(tmp_path):
    root = tmp_path / "vault"
    root.mkdir()

    class CountingRepo(VaultRepository):
        reads = 0

        def read_text(self, path):
            self.reads += 1
            return super().read_text(path)

    class CountingEmbedder(KeywordEmbedder):
        vectors = 0

        def embed_documents(self, texts):
            self.vectors += len(texts)
            return super().embed_documents(texts)

    repo = CountingRepo(root)
    schema = loaded_schema.__wrapped__()
    write_note(root, "people/ana.md", note("ana", "person", "Known.", name="Ana"))
    write_note(root, "people/old.md", note("old", "person", "Old.", name="Old", deleted=True))
    write_note(root, "projects/source.md", note("source", "project", "[[people/ana|Ana]] works."))
    context = ContextIndex(tmp_path / "context.sqlite3")
    semantic = SemanticEntityIndex(tmp_path / "semantic.sqlite3")
    embedder = CountingEmbedder()
    context.rebuild(repo, schema, embedder)
    semantic.rebuild(repo, schema, embedder)
    return repo, schema, embedder, context, semantic


def test_unchanged_restart_reads_no_markdown_or_embeddings(indexes):
    repo, schema, embedder, context, semantic = indexes
    before = tuple(index.path.read_bytes() for index in (context, semantic))
    repo.reads = embedder.vectors = 0
    assert indexes_reusable(*indexes)
    assert (repo.reads, embedder.vectors) == (0, 0)
    assert tuple(index.path.read_bytes() for index in (context, semantic)) == before
    # An ordinary incremental refresh preserves the restart reuse contract.
    write_note(repo.root, "people/ana.md", note("ana", "person", "Updated.", name="Ana"))
    for index in (context, semantic):
        index.refresh_notes(repo, schema, embedder, note_ids=("ana",))
    repo.reads = embedder.vectors = 0
    assert indexes_reusable(*indexes)
    assert (repo.reads, embedder.vectors) == (0, 0)


@pytest.mark.parametrize("change", ["edit", "new", "delete", "rename", "soft_deleted_removed"])
def test_source_changes_force_rebuild(indexes, change):
    repo, schema, embedder, context, semantic = indexes
    path = repo.root / "people/ana.md"
    if change == "edit":
        stat = path.stat()
        path.write_text(path.read_text().replace("Known.", "Other."))
        os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    elif change == "new":
        write_note(repo.root, "new.md", note("new", "person", "New."))
    elif change == "delete":
        path.unlink()
    elif change == "rename":
        path.rename(path.with_name("moved.md"))
    else:
        (repo.root / "people/old.md").unlink()
    assert not indexes_reusable(*indexes)
    for index in (context, semantic):
        index.rebuild(repo, schema, embedder)
    assert indexes_reusable(*indexes)


@pytest.mark.parametrize("which,sql", [
    (3, "DELETE FROM notes WHERE id='ana'"),
    (3, "DELETE FROM note_links"),
    (3, "UPDATE note_projection SET lexical_text='bad'"),
    (3, "UPDATE vault_inventory SET body='bad' WHERE note_id='ana'"),
    (4, "UPDATE notes SET embedding=zeroblob(length(embedding)) WHERE id='ana'"),
    (4, "DELETE FROM incoming_evidence"),
    (4, "DELETE FROM metadata WHERE key='content_digest'"),
])
def test_corrupt_derived_rows_force_rebuild(indexes, which, sql):
    with sqlite3.connect(indexes[which].path) as db:
        db.execute(sql)
    assert not indexes_reusable(*indexes)


def test_missing_index_or_model_schema_mismatch_force_rebuild(indexes):
    repo, schema, embedder, context, semantic = indexes
    variant = deepcopy(schema)
    variant["description"] = "Different schema"
    assert not indexes_reusable(repo, variant, embedder, context, semantic)
    embedder.model_version = "changed"
    assert not indexes_reusable(*indexes)
    embedder.model_version = KeywordEmbedder.model_version
    semantic.path.unlink()
    assert not indexes_reusable(*indexes)


def test_indexes_without_literal_resolution_marker_are_not_reused(indexes):
    """Rebuild legacy derived indexes whose basename-resolution semantics are unknown."""
    repo, schema, embedder, context, semantic = indexes
    for index in (context, semantic):
        with sqlite3.connect(index.path) as connection:
            connection.execute("DELETE FROM metadata WHERE key='link_resolution_version'")
    assert not indexes_reusable(repo, schema, embedder, context, semantic)


def test_empty_vault_can_be_reused(tmp_path):
    root = tmp_path / "vault"
    root.mkdir()
    repo = VaultRepository(root)
    schema = loaded_schema.__wrapped__()
    embedder = KeywordEmbedder()
    context = ContextIndex(tmp_path / "context.sqlite3")
    semantic = SemanticEntityIndex(tmp_path / "semantic.sqlite3")
    for index in (context, semantic):
        index.rebuild(repo, schema, embedder)
    assert indexes_reusable(repo, schema, embedder, context, semantic)
