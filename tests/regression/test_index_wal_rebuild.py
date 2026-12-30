"""Derived indexes in WAL: a full rebuild never replays a surviving WAL onto new content.

Origin: synthetic check 21/12/2026 (perf/safe-index-rebuild-20261221). Renaming a rebuilt
file over a WAL database while another connection kept the old -wal made new connections
read the old rows with quick_check ok. Rebuilds now copy into the live file with SQLite's
backup API. Markdown stays authoritative; only the derived context/semantic files change.
"""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from odyssey_core.context import ContextIndex, ContextIndexError
from odyssey_core.index_file import (
    IndexInstallDeferred,
    configure_index_writer,
    ensure_installable,
    install_index,
    remove_sidecars,
)
from odyssey_core.semantic import SemanticEntityIndex
from odyssey_core.storage import VaultRepository
from odyssey_runtime.index_startup import indexes_reusable
from tests.core.test_context import KeywordEmbedder, note, write_note
from tests.core.test_context import schema as loaded_schema

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def indexes(tmp_path):
    vault = tmp_path / "vault"
    vault.mkdir()
    repo = VaultRepository(vault)
    schema = loaded_schema.__wrapped__()
    write_note(vault, "people/ana.md", note("ana", "person", "Known.", name="Ana"))
    write_note(vault, "projects/source.md", note("source", "project", "[[people/ana|Ana]] works."))
    context = ContextIndex(tmp_path / "derived" / "context.sqlite3")
    semantic = SemanticEntityIndex(tmp_path / "derived" / "semantic.sqlite3")
    embedder = KeywordEmbedder()
    context.rebuild(repo, schema, embedder)
    semantic.rebuild(repo, schema, embedder)
    return repo, schema, embedder, context, semantic


def _refresh(indexes, note_ids):
    repo, schema, embedder, context, semantic = indexes
    for index in (context, semantic):
        index.refresh_notes(repo, schema, embedder, note_ids=note_ids)


def _rebuild(indexes):
    repo, schema, embedder, context, semantic = indexes
    context.rebuild(repo, schema, embedder)
    semantic.rebuild(repo, schema, embedder)


def _ids(path: Path) -> list[str]:
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        return [row[0] for row in db.execute("SELECT id FROM notes ORDER BY id")]


def _journal(path: Path) -> str:
    with closing(sqlite3.connect(path)) as db:
        return db.execute("PRAGMA journal_mode").fetchone()[0]


def test_incremental_refresh_switches_derived_index_to_wal_normal(indexes):
    repo, *_, context, semantic = indexes
    write_note(repo.root, "people/ana.md", note("ana", "person", "Updated.", name="Ana"))
    _refresh(indexes, ("ana",))
    for index in (context, semantic):
        assert _journal(index.path) == "wal"
    with closing(sqlite3.connect(context.path)) as db:
        assert configure_index_writer(db) == "wal"
        assert db.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
    assert indexes_reusable(*indexes)


def test_rebuild_with_a_surviving_wal_serves_the_new_content(indexes):
    repo, *_, context, semantic = indexes
    write_note(repo.root, "people/ana.md", note("ana", "person", "Updated.", name="Ana"))
    _refresh(indexes, ("ana",))
    # Another connection keeps each -wal alive across the rebuild, with frames in it.
    readers = [
        sqlite3.connect(i.path.resolve().as_uri() + "?mode=ro", uri=True)
        for i in (context, semantic)
    ]
    try:
        for reader in readers:
            reader.execute("SELECT count(*) FROM notes").fetchone()
        assert all(Path(f"{i.path}-wal").exists() for i in (context, semantic))
        (repo.root / "people/ana.md").unlink()
        write_note(repo.root, "people/bea.md", note("bea", "person", "New.", name="Bea"))
        _rebuild(indexes)
        for index in (context, semantic):
            assert _ids(index.path) == sorted(["bea", "source"])
            with closing(sqlite3.connect(index.path)) as db:
                assert db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
            assert _journal(index.path) == "wal"
    finally:
        for reader in readers:
            reader.close()
    assert indexes_reusable(*indexes)


def test_reader_keeps_its_snapshot_during_a_rebuild_then_sees_new_content(indexes):
    repo, *_, context, _semantic = indexes
    _refresh(indexes, ("ana",))
    reader = sqlite3.connect(
        context.path.resolve().as_uri() + "?mode=ro", uri=True, isolation_level=None
    )
    try:
        reader.execute("BEGIN")
        before = [row[0] for row in reader.execute("SELECT id FROM notes ORDER BY id")]
        write_note(repo.root, "people/bea.md", note("bea", "person", "New.", name="Bea"))
        _rebuild(indexes)
        assert [row[0] for row in reader.execute("SELECT id FROM notes ORDER BY id")] == before
        reader.execute("COMMIT")
        assert "bea" in [row[0] for row in reader.execute("SELECT id FROM notes")]
    finally:
        reader.close()


def test_missing_live_file_with_orphan_sidecars_is_replaced_cleanly(indexes, tmp_path):
    repo, *_, context, semantic = indexes
    write_note(repo.root, "people/ana.md", note("ana", "person", "Updated.", name="Ana"))
    _refresh(indexes, ("ana",))
    keeper = sqlite3.connect(context.path)
    keeper.execute("SELECT 1 FROM notes").fetchone()
    orphan = tmp_path / "orphan-wal"
    shutil.copy(f"{context.path}-wal", orphan)
    keeper.close()
    context.path.unlink()
    shutil.copy(orphan, f"{context.path}-wal")
    write_note(repo.root, "people/bea.md", note("bea", "person", "New.", name="Bea"))
    _rebuild(indexes)
    assert _ids(context.path) == ["ana", "bea", "source"]
    with closing(sqlite3.connect(context.path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert indexes_reusable(*indexes)


def test_unreadable_live_file_is_left_untouched_and_the_rebuild_deferred(indexes):
    """No rename over an existing file: a reader could pair the old inode with the new WAL."""
    *_, context, _semantic = indexes
    garbage = b"not a database" * 64
    context.path.write_bytes(garbage)
    inode = context.path.stat().st_ino
    with pytest.raises(ContextIndexError) as raised:
        _rebuild(indexes)
    assert isinstance(raised.value.__cause__, IndexInstallDeferred)
    assert context.path.read_bytes() == garbage and context.path.stat().st_ino == inode
    with pytest.raises(IndexInstallDeferred):
        ensure_installable(context.path)
    # Maintenance window: runtime stopped, index files and sidecars removed, rebuilt.
    context.path.unlink()
    remove_sidecars(context.path)
    _rebuild(indexes)
    assert _ids(context.path) == ["ana", "source"]
    assert indexes_reusable(*indexes)


def test_live_index_with_corrupt_pages_is_repaired_in_place(indexes):
    *_, context, _semantic = indexes
    _refresh(indexes, ("ana",))
    with closing(sqlite3.connect(context.path)) as db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    inode = context.path.stat().st_ino
    with open(context.path, "r+b") as handle:
        handle.seek(4096 * 2)
        handle.write(b"\xff" * 4096)
    _rebuild(indexes)
    assert context.path.stat().st_ino == inode
    with closing(sqlite3.connect(context.path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert indexes_reusable(*indexes)


def test_another_page_size_is_matched_on_the_temporary_and_copied_in_place(tmp_path):
    live, temporary = tmp_path / "live.sqlite3", tmp_path / "new.sqlite3"
    with closing(sqlite3.connect(live)) as db:
        db.execute("PRAGMA page_size=8192")
        db.execute("CREATE TABLE t(x)")
        db.execute("INSERT INTO t VALUES (1)")
        db.commit()
        assert configure_index_writer(db) == "wal"
    with closing(sqlite3.connect(temporary)) as db:
        db.execute("CREATE TABLE t(x)")
        db.execute("INSERT INTO t VALUES (99)")
        db.commit()
    inode = live.stat().st_ino
    reader = sqlite3.connect(live.resolve().as_uri() + "?mode=ro", uri=True, isolation_level=None)
    try:
        reader.execute("BEGIN")
        assert reader.execute("SELECT x FROM t").fetchall() == [(1,)]
        install_index(temporary, live)
        assert reader.execute("SELECT x FROM t").fetchall() == [(1,)]
        reader.execute("COMMIT")
        assert reader.execute("SELECT x FROM t").fetchall() == [(99,)]
    finally:
        reader.close()
    assert live.stat().st_ino == inode
    with closing(sqlite3.connect(live)) as db:
        assert db.execute("SELECT x FROM t").fetchall() == [(99,)]
        assert db.execute("PRAGMA page_size").fetchone()[0] == 8192
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


_OLD_READER = r"""
import sqlite3, sys
c = sqlite3.connect("file:" + sys.argv[1] + "?mode=ro", uri=True)
c.execute("SELECT count(*) FROM notes").fetchone()
print("open", flush=True)
sys.stdin.readline()
c.close()
"""


@pytest.mark.parametrize("where", ["same_process", "other_process"])
def test_a_reader_of_a_removed_file_cannot_drop_the_new_files_wal(indexes, where):
    """Rename happens only for a missing path; a reader still holding the removed file closes
    later without touching the new file's -wal (SQLite sees its file has moved)."""
    repo, *_, context, _semantic = indexes
    _refresh(indexes, ("ana",))
    if where == "same_process":
        reader = sqlite3.connect(context.path.resolve().as_uri() + "?mode=ro", uri=True)
        reader.execute("SELECT count(*) FROM notes").fetchone()
    else:
        child = subprocess.Popen(
            [sys.executable, "-c", _OLD_READER, str(context.path)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        )
        assert child.stdout.readline().strip() == "open"
    context.path.unlink()
    remove_sidecars(context.path)
    write_note(repo.root, "people/bea.md", note("bea", "person", "New.", name="Bea"))
    _rebuild(indexes)
    write_note(repo.root, "people/cai.md", note("cai", "person", "Later.", name="Cai"))
    _refresh(indexes, ("cai",))
    assert Path(f"{context.path}-wal").exists()
    if where == "same_process":
        reader.close()
    else:
        child.stdin.write("\n")
        child.stdin.close()
        assert child.wait() == 0
    assert Path(f"{context.path}-wal").exists()
    assert _ids(context.path) == ["ana", "bea", "cai", "source"]
    with closing(sqlite3.connect(context.path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert indexes_reusable(*indexes)


def test_writer_keeps_rollback_mode_while_another_connection_blocks_the_switch(tmp_path):
    path = tmp_path / "index.sqlite3"
    with closing(sqlite3.connect(path)) as db:
        db.execute("CREATE TABLE t(x)")
        db.commit()
    reader = sqlite3.connect(path, isolation_level=None)
    try:
        reader.execute("BEGIN")
        reader.execute("SELECT * FROM t").fetchall()
        with closing(sqlite3.connect(path, timeout=0.05)) as writer:
            assert configure_index_writer(writer) == "delete"
            assert writer.execute("PRAGMA synchronous").fetchone()[0] == 2  # default FULL
    finally:
        reader.close()


_CHILD = r"""
import os, sys
sys.path.insert(0, {root!r})
from pathlib import Path
from odyssey_core.index_file import open_index_writer
db = open_index_writer(Path({path!r}))
db.execute("BEGIN IMMEDIATE")
db.execute("DELETE FROM notes")
if {commit!r}:
    db.commit()
os._exit(9)
"""


@pytest.mark.parametrize("commit", [False, True])
def test_abrupt_exit_leaves_a_consistent_index_that_matches_or_is_rebuilt(indexes, commit):
    repo, schema, embedder, context, semantic = indexes
    _refresh(indexes, ("ana",))
    code = _CHILD.format(root=str(ROOT), path=str(context.path), commit=commit)
    assert subprocess.run([sys.executable, "-c", code], check=False).returncode == 9
    with closing(sqlite3.connect(context.path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    if commit:
        # A committed change not made from Markdown is drift: not reused, rebuilt from source.
        assert _ids(context.path) == []
        assert not indexes_reusable(*indexes)
        _rebuild(indexes)
    assert _ids(context.path) == ["ana", "source"]
    assert indexes_reusable(*indexes)


def test_lost_last_commit_is_detected_and_rebuilt(indexes, tmp_path):
    """Power-cut model for synchronous=NORMAL: the files fall back to an older commit.

    The older files are restored into a fresh directory, as after a reboot; overwriting them
    in place under this process's open SQLite state would not model a power cut.
    """
    repo, schema, embedder, context, semantic = indexes
    _refresh(indexes, ("ana",))
    restored = tmp_path / "restored"
    restored.mkdir()
    for index in (context, semantic):
        for suffix in ("", "-wal"):
            if Path(f"{index.path}{suffix}").exists():
                shutil.copy(f"{index.path}{suffix}", restored / f"{index.path.name}{suffix}")
    write_note(repo.root, "people/bea.md", note("bea", "person", "New.", name="Bea"))
    _refresh(indexes, ("bea",))
    older = (
        repo,
        schema,
        embedder,
        ContextIndex(restored / context.path.name),
        SemanticEntityIndex(restored / semantic.path.name),
    )
    old_context = older[3]
    assert "bea" not in _ids(old_context.path)
    assert not indexes_reusable(*older)
    write_note(repo.root, "people/cai.md", note("cai", "person", "Later.", name="Cai"))
    with pytest.raises(Exception, match="refresh"):
        old_context.refresh_notes(repo, schema, embedder, note_ids=("cai",))
    _rebuild(older)
    assert _ids(old_context.path) == ["ana", "bea", "cai", "source"]
    assert indexes_reusable(*older)


def test_renaming_over_a_live_wal_is_the_reproduced_hazard(tmp_path):
    """Documents why rebuilds no longer rename: SQLite replays the surviving -wal."""
    live, temporary = tmp_path / "live.sqlite3", tmp_path / "new.sqlite3"
    with closing(sqlite3.connect(live)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE t(x)")
        db.commit()
    holder = sqlite3.connect(live)
    holder.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
    holder.executemany("INSERT INTO t VALUES (?)", [(1,), (2,)])
    holder.commit()
    with closing(sqlite3.connect(temporary)) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE t(x)")
        db.execute("INSERT INTO t VALUES (99)")
        db.commit()
    renamed = tmp_path / "renamed.sqlite3"
    shutil.copy(live, renamed)
    shutil.copy(f"{live}-wal", f"{renamed}-wal")
    holder.close()
    os.replace(temporary, renamed)
    with closing(sqlite3.connect(renamed)) as db:
        stale = db.execute("SELECT x FROM t ORDER BY x").fetchall()
    assert stale != [(99,)]


def _composed_runtime(tmp_path, monkeypatch):
    from tests.runtime.test_conversation_agents import _factory

    runtime, vault = _factory(tmp_path, monkeypatch, [])
    runtime_root = tmp_path / "runtime"
    return runtime, runtime_root / "context.sqlite3", runtime_root / "semantic.sqlite3"


def _to_page_size(path: Path, size: int) -> None:
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA journal_mode=DELETE")
        db.execute(f"PRAGMA page_size={size}")
        db.execute("VACUUM")
        db.execute("PRAGMA journal_mode=WAL")


def test_schema_publication_copies_in_place_with_another_page_size_and_an_open_reader(
    tmp_path, monkeypatch
):
    runtime, context_path, semantic_path = _composed_runtime(tmp_path, monkeypatch)
    for path in (context_path, semantic_path):
        _to_page_size(path, 8192)
    inodes = [path.stat().st_ino for path in (context_path, semantic_path)]
    reader = sqlite3.connect(
        context_path.resolve().as_uri() + "?mode=ro", uri=True, isolation_level=None
    )
    try:
        reader.execute("BEGIN")
        before = reader.execute("SELECT value FROM metadata WHERE key='schema_digest'").fetchone()
        candidate = json.loads(json.dumps(runtime.canonical_schema))
        candidate["types"][0]["description"] = "Changed by a synthetic publication test."
        runtime.publish_schema_indexes(candidate)
        assert (
            reader.execute("SELECT value FROM metadata WHERE key='schema_digest'").fetchone()
            == before
        )
        reader.execute("COMMIT")
        after = reader.execute("SELECT value FROM metadata WHERE key='schema_digest'").fetchone()
        assert after != before
    finally:
        reader.close()
    assert [path.stat().st_ino for path in (context_path, semantic_path)] == inodes
    for path in (context_path, semantic_path):
        with closing(sqlite3.connect(path)) as db:
            assert db.execute("PRAGMA page_size").fetchone()[0] == 8192
            assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
            assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_schema_publication_changes_neither_index_when_one_cannot_be_updated(tmp_path, monkeypatch):
    runtime, context_path, semantic_path = _composed_runtime(tmp_path, monkeypatch)
    semantic_path.write_bytes(b"not a database" * 64)
    remove_sidecars(semantic_path)
    context_before = context_path.read_bytes()
    candidate = json.loads(json.dumps(runtime.canonical_schema))
    candidate["types"][0]["description"] = "Changed by a synthetic publication test."
    with pytest.raises(IndexInstallDeferred):
        runtime.publish_schema_indexes(candidate)
    with closing(sqlite3.connect(context_path)) as db:
        db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    assert context_path.read_bytes() == context_before
    assert semantic_path.read_bytes() == b"not a database" * 64


def test_startup_with_an_unreadable_index_stops_without_replacing_it(tmp_path, monkeypatch):
    """Accepted limit (22/12): maintenance removes the index files; no rename at startup."""
    _runtime, context_path, _semantic_path = _composed_runtime(tmp_path, monkeypatch)
    context_path.write_bytes(b"not a database" * 64)
    remove_sidecars(context_path)
    from odyssey_runtime import composition

    with pytest.raises(ContextIndexError):
        composition.build_runtime_from_environment()
    assert context_path.read_bytes() == b"not a database" * 64
    context_path.unlink()
    composition.build_runtime_from_environment()
    with closing(sqlite3.connect(context_path)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
