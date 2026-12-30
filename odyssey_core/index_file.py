"""Derived SQLite index files: WAL writers and a rebuild that never renames over a live WAL.

Only the rebuildable context and semantic indexes use this module. Markdown stays
authoritative: an index commit lost to a power cut leaves an older consistent index, which
the incremental refresh reports as source drift and the startup check rebuilds. Durable
stores (operation queue, reminders, drafts, conversations) keep their own settings.
"""

from __future__ import annotations

import os
import sqlite3
from contextlib import closing
from pathlib import Path

_SIDECARS = ("-wal", "-shm", "-journal")
_LOCK_ERRORS = {"SQLITE_BUSY", "SQLITE_LOCKED"}


class IndexInstallDeferred(sqlite3.DatabaseError):
    """The live index cannot take the rebuilt pages in place, and it is not replaced.

    Renaming over an existing file is never safe while the runtime may read it: a reader
    opening the old file in that window pairs the old inode with the new -wal. The live file
    stays as it is until a maintenance window (runtime stopped, both index files and their
    sidecars removed, then the startup rebuild creates them).
    """


def configure_index_writer(connection: sqlite3.Connection) -> str:
    """Write a derived index in WAL with synchronous=NORMAL and no checkpoint on close.

    A commit then appends to the WAL without fsync, and closing the connection does not run
    a synchronous checkpoint; SQLite's automatic checkpoint keeps the WAL bounded. If another
    connection prevents switching a rollback-journal file to WAL, this write keeps that mode
    and its default synchronous level; a later writer switches it.

    Returns:
        The journal mode in effect for this connection.
    """
    try:
        mode = str(connection.execute("PRAGMA journal_mode=WAL").fetchone()[0]).lower()
    except sqlite3.OperationalError as error:
        if getattr(error, "sqlite_errorname", None) not in _LOCK_ERRORS:
            raise
        mode = str(connection.execute("PRAGMA journal_mode").fetchone()[0]).lower()
    if mode == "wal":
        connection.execute("PRAGMA synchronous=NORMAL")
        no_checkpoint = getattr(sqlite3, "SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE", None)
        if no_checkpoint is not None:
            connection.setconfig(no_checkpoint, True)
    return mode


def open_index_writer(path: Path) -> sqlite3.Connection:
    """Open an existing derived index for writing, configured by configure_index_writer."""
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=rw", uri=True)
    try:
        configure_index_writer(connection)
    except BaseException:
        connection.close()
        raise
    return connection


def install_index(temporary: Path, live: Path) -> None:
    """Make a complete, closed temporary index the live one, never renaming over it.

    An existing live file receives the pages through SQLite's backup API in one write
    transaction, so it keeps its inode and the -wal and -shm that SQLite coordinates; open
    readers finish on their snapshot and new ones see the new content. A different page size
    is matched on the temporary (it belongs to the caller alone) before the copy. If the live
    file cannot be opened or copied into, IndexInstallDeferred leaves it untouched.

    Only a missing live file is created by rename: nothing can open a missing path with the
    runtime's mode=ro/mode=rw URIs. Sidecars left by a former file are removed first, so no
    stale -wal is replayed, and the new file is born in WAL and synced.
    """
    if live.exists():
        _copy_into_live(temporary, live)
        return
    # A new live file is born in WAL, so later writers never rewrite its header.
    with closing(sqlite3.connect(temporary)) as connection:
        connection.execute("PRAGMA journal_mode=WAL")
    with open(temporary, "rb+") as handle:
        os.fsync(handle.fileno())
    remove_sidecars(live)
    os.replace(temporary, live)


def ensure_installable(live: Path) -> None:
    """Fail with IndexInstallDeferred, before any change, if install_index would defer."""
    if not live.exists():
        return
    try:
        with closing(open_index_writer(live)) as connection:
            connection.execute("PRAGMA page_size").fetchone()
            connection.execute("SELECT count(*) FROM sqlite_schema").fetchone()
    except sqlite3.DatabaseError as error:
        if getattr(error, "sqlite_errorname", None) in _LOCK_ERRORS:
            raise
        raise IndexInstallDeferred("live derived index cannot be updated in place") from error


def remove_sidecars(live: Path) -> None:
    """Remove journal sidecars of a derived index whose main file is being replaced."""
    for suffix in _SIDECARS:
        Path(f"{live}{suffix}").unlink(missing_ok=True)


def _copy_into_live(temporary: Path, live: Path) -> None:
    def deferred(error: sqlite3.DatabaseError) -> IndexInstallDeferred:
        if getattr(error, "sqlite_errorname", None) in _LOCK_ERRORS:
            raise error
        return IndexInstallDeferred("live derived index cannot be updated in place")

    try:
        target = open_index_writer(live)
    except sqlite3.DatabaseError as error:
        raise deferred(error) from error
    with closing(target), closing(sqlite3.connect(temporary)) as source:
        try:
            target_page = target.execute("PRAGMA page_size").fetchone()[0]
        except sqlite3.DatabaseError as error:
            raise deferred(error) from error
        if source.execute("PRAGMA page_size").fetchone()[0] != target_page:
            # A WAL target cannot change page size; the caller's temporary can.
            source.execute("PRAGMA journal_mode=DELETE")
            source.execute(f"PRAGMA page_size={int(target_page)}")
            source.execute("VACUUM")
        try:
            source.backup(target)
        except sqlite3.DatabaseError as error:
            raise deferred(error) from error
        try:
            # A full copy fills the WAL with every page; fold it back now, not later.
            target.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.OperationalError as error:
            if getattr(error, "sqlite_errorname", None) not in _LOCK_ERRORS:
                raise
