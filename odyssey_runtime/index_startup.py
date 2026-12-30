"""Reuse verified derived indexes at startup; Markdown remains authoritative."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from typing import Any

from odyssey_core.context import _INDEX_MARKERS as CONTEXT_MARKERS
from odyssey_core.context import ContextIndex
from odyssey_core.semantic import _INDEX_MARKERS as SEMANTIC_MARKERS
from odyssey_core.semantic import SemanticEntityIndex, TextEmbedder, _canonical_types
from odyssey_core.source_inventory import (
    INDEX_CONTENT_DIGEST,
    index_content_digest,
    schema_digest,
    source_snapshot,
)
from odyssey_core.storage import VaultRepository


def indexes_reusable(
    repository: VaultRepository,
    schema: dict[str, Any],
    embedder: TextEmbedder,
    context: ContextIndex,
    semantic: SemanticEntityIndex,
) -> bool:
    """Check both complete indexes without reading Markdown bodies or running embeddings.

    Reuse is all-or-nothing. Any unknown, stale, incompatible or inconsistent derived state
    takes the established full rebuild path. This is not a transactional filesystem snapshot.
    """
    try:
        snapshots = []
        dimensions = []
        for index, markers in ((context, CONTEXT_MARKERS), (semantic, SEMANTIC_MARKERS)):
            if repository.contains_filesystem_path(index.path):
                return False
            # Empty affected set: only a complete version-matched inventory can be reused.
            snapshot = source_snapshot(repository, schema, index.path, ())
            snapshots.append(snapshot)
            with closing(
                sqlite3.connect(index.path.resolve().as_uri() + "?mode=ro", uri=True)
            ) as db:
                if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                    return False
                if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
                    return False
                metadata = dict(db.execute("SELECT key, value FROM metadata"))
                expected_meta = {
                    **markers,
                    "schema_digest": schema_digest(schema),
                    "model_name": embedder.model_name,
                    "model_version": embedder.model_version,
                }
                if any(metadata.get(k) != v for k, v in expected_meta.items()):
                    return False
                if metadata.get(INDEX_CONTENT_DIGEST) != index_content_digest(db):
                    return False
                allowed = set(_canonical_types(schema)) if markers == SEMANTIC_MARKERS else None
                expected = {
                    note.metadata["id"]: (
                        path,
                        note.metadata["type"],
                        note.metadata["name"],
                        source_hash,
                    )
                    for path, note, source_hash in snapshot.notes
                    if note.metadata.get("deleted") is not True
                    and (allowed is None or note.metadata["type"] in allowed)
                }
                actual = {
                    row[0]: row[1:]
                    for row in db.execute("SELECT id,path,type,primary_name,source_hash FROM notes")
                }
                if actual != expected:
                    return False
                dimension = int(metadata["dimension"])
                if dimension < 0 or bool(actual) != bool(dimension):
                    return False
                dimensions.append(dimension)
                for table in ("notes", "incoming_evidence"):
                    if (
                        db.execute(
                            f"SELECT 1 FROM {table} WHERE typeof(embedding) != 'blob' OR length(embedding) != ? LIMIT 1",
                            (dimension * 4,),
                        ).fetchone()
                        is not None
                    ):
                        return False
        if snapshots[0].rows != snapshots[1].rows or snapshots[0].versions != snapshots[1].versions:
            return False
        if dimensions[0] != dimensions[1]:
            return False
        snapshots[0].verify_current(repository)
        return True
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, IndexError, AttributeError):
        return False
