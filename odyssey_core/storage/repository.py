"""Contained raw-text filesystem access for the Odyssey Markdown vault."""

from __future__ import annotations

import fcntl
import json
import os
import stat
import tempfile
import threading
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path, PurePosixPath

_CONDITIONAL_REPLACE_LOCK = threading.RLock()
_WRITE_BATCH_LOCAL = threading.local()
_UNSTAGED = object()


class InvalidNotePath(ValueError):
    """Indicate that a caller supplied an invalid vault-relative note path."""


class NoteUnavailableError(OSError):
    """Indicate that a valid note path cannot identify an accessible note file."""


class NoteAlreadyExistsError(OSError):
    """Indicate that create-only storage refused an existing target."""


class ConcurrentNoteUpdateError(OSError):
    """Indicate that note content changed after a caller read it for mutation."""


class VaultAccessError(OSError):
    """Indicate an unexpected or unsafe filesystem access outcome."""


class VaultBatchRollbackError(VaultAccessError):
    """Indicate that an ordinary write failure could not be fully rolled back."""


class _WriteBatch:
    def __init__(self, repository: VaultRepository, *, prepare: bool = False) -> None:
        self.repository = repository
        self.before: dict[str, str | None] = {}
        self.after: dict[str, str] = {}
        self.prepare = prepare


@contextmanager
def _atomic_write_batch(repository: VaultRepository) -> Iterator[None]:
    """Rollback this repository's writes if an ordinary exception escapes the batch.

    This is request-level failure atomicity, not crash/recovery atomicity. Each individual file
    transition remains atomic; a process crash during a multi-file commit is outside this API.
    """
    active = getattr(_WRITE_BATCH_LOCAL, "batch", None)
    if active is not None:
        if active.repository is not repository or active.prepare:
            raise VaultAccessError("Nested write batches are unsupported")
        yield
        return
    batch = _WriteBatch(repository)
    _WRITE_BATCH_LOCAL.batch = batch
    try:
        yield
    except BaseException as original_error:
        _WRITE_BATCH_LOCAL.batch = None
        try:
            # Only paths with a completed mutation are ours to undo. A failed conditional
            # operation can have a snapshot but no write; treating it as a batch effect would
            # misreport an unrelated concurrent edit as a rollback failure.
            for path in reversed(tuple(batch.after)):
                before = batch.before[path]
                expected_after = batch.after.get(path)
                current = repository._read_text_or_none(path)
                if current == before:
                    continue
                if current != expected_after:
                    raise VaultBatchRollbackError(
                        "Vault changed concurrently during write rollback"
                    )
                if before is None:
                    repository._delete_text_if_unchanged(path, expected_after or "")
                elif current is None:
                    repository.create_text(path, before)
                else:
                    repository.replace_text_if_unchanged(path, current, before)
        except BaseException as rollback_error:
            raise VaultBatchRollbackError("Vault write batch rollback failed") from rollback_error
        raise original_error
    finally:
        _WRITE_BATCH_LOCAL.batch = None


@contextmanager
def _prepare_write_batch(
    repository: VaultRepository,
) -> Iterator[dict[str, tuple[str | None, str]]]:
    """Stage this thread's note changes in memory and return their final physical delta."""
    if getattr(_WRITE_BATCH_LOCAL, "batch", None) is not None:
        raise VaultAccessError("Nested write batches are unsupported")
    batch = _WriteBatch(repository, prepare=True)
    result: dict[str, tuple[str | None, str]] = {}
    _WRITE_BATCH_LOCAL.batch = batch
    try:
        yield result
    except BaseException:
        raise
    else:
        result.clear()
        result.update(
            (path, (batch.before[path], after))
            for path, after in batch.after.items()
            if batch.before[path] != after
        )
    finally:
        _WRITE_BATCH_LOCAL.batch = None


class VaultRepository:
    """Provide contained raw Markdown text access beneath one configured vault root."""

    def __init__(self, vault_root: str | os.PathLike[str]) -> None:
        """Configure a repository for an existing usable vault directory.

        Args:
            vault_root: Filesystem directory that contains authoritative Markdown notes.

        Raises:
            VaultAccessError: If the root is missing, not a directory, or unusable.
        """
        try:
            root = Path(vault_root).resolve(strict=True)
        except (FileNotFoundError, OSError, RuntimeError, TypeError):
            raise VaultAccessError("Vault root is unavailable") from None

        if not root.is_dir() or not os.access(root, os.R_OK | os.X_OK):
            raise VaultAccessError("Vault root is unusable")
        self._root = root
        git_metadata = self._root / ".git"
        self._transaction_root = (
            git_metadata / "odyssey-transactions"
            if git_metadata.is_dir() and not git_metadata.is_symlink()
            else self._root / ".odyssey-transactions"
        )
        self._transaction_local = threading.local()
        if os.access(self._transaction_root.parent, os.W_OK) and os.access(root, os.W_OK):
            self._ensure_transaction_root()
        self.recover_transactions()

    @property
    def root(self) -> Path:
        """Return the resolved canonical filesystem root owned by this vault repository."""
        return self._root

    def contains_filesystem_path(self, path: Path) -> bool:
        """Report whether a filesystem path resolves beneath the configured vault.

        This containment check lets derived-storage callers prevent accidental placement inside
        authoritative vault knowledge. It does not require the candidate path to exist.

        Args:
            path: Filesystem path whose resolved location should be checked.

        Returns:
            ``True`` when the path is the vault root or is contained beneath it.

        Raises:
            TypeError: If ``path`` is not a ``pathlib.Path``.
        """
        if not isinstance(path, Path):
            raise TypeError("Filesystem path must be a pathlib.Path")
        try:
            return path.resolve(strict=False).is_relative_to(self._root)
        except (OSError, RuntimeError):
            return False

    @staticmethod
    def _validate_note_path(path: str) -> PurePosixPath:
        """Return a normalized literal POSIX Markdown path after caller validation.

        Args:
            path: Caller-supplied path relative to the configured vault.

        Returns:
            A normalized relative POSIX path ending in ``.md``.

        Raises:
            InvalidNotePath: If the value is unsafe, ambiguous, absolute, or not Markdown.
        """
        if not isinstance(path, str) or not path or "\\" in path or "\x00" in path:
            raise InvalidNotePath("Invalid note path")
        if path.startswith("/") or (len(path) >= 3 and path[0].isalpha() and path[1:3] == ":/"):
            raise InvalidNotePath("Invalid note path")

        normalized = PurePosixPath(path)
        if not normalized.parts or ".." in normalized.parts or normalized.suffix != ".md":
            raise InvalidNotePath("Invalid note path")
        return normalized

    def read_text(self, path: str) -> str:
        """Read one contained Markdown file as unchanged UTF-8 text.

        Args:
            path: Vault-relative POSIX Markdown path.

        Returns:
            Raw Markdown text exactly as decoded from UTF-8.

        Raises:
            InvalidNotePath: If the caller path violates the repository contract.
            NoteUnavailableError: If the valid path is missing, not a file, or escapes containment.
            VaultAccessError: If another filesystem or decoding failure occurs.

        Example:
            Given ``people/ada.md`` beneath the configured root::

                markdown = repository.read_text("people/ada.md")
        """
        with self._transaction_guard(), _CONDITIONAL_REPLACE_LOCK:
            batch = self._active_prepare_batch()
            if batch is not None and batch.repository is self:
                canonical_path = self._validate_note_path(path).as_posix()
                if canonical_path in batch.after:
                    return batch.after[canonical_path]
            return self._read_text_unlocked(path)

    def _read_text_unlocked(self, path: str) -> str:
        relative_path = self._validate_note_path(path)
        try:
            # Resolve before opening so a symlink cannot redirect a read outside the vault.
            target = self._root.joinpath(*relative_path.parts).resolve(strict=True)
        except (FileNotFoundError, RuntimeError):
            raise NoteUnavailableError(f"Note is unavailable: {relative_path.as_posix()}") from None
        except OSError:
            raise VaultAccessError("Unable to read note") from None

        if not target.is_relative_to(self._root) or not target.is_file():
            raise NoteUnavailableError(f"Note is unavailable: {relative_path.as_posix()}")

        try:
            with target.open("r", encoding="utf-8", newline="") as note_file:
                return note_file.read()
        except (FileNotFoundError, IsADirectoryError):
            raise NoteUnavailableError(f"Note is unavailable: {relative_path.as_posix()}") from None
        except (OSError, UnicodeError):
            raise VaultAccessError("Unable to read note") from None

    def create_text(self, path: str, content: str) -> None:
        """Create one contained UTF-8 Markdown file without replacing any target.

        The target's parent directory must already exist; this method never creates directory trees.

        Args:
            path: Vault-relative POSIX Markdown path.
            content: Raw Markdown text to store unchanged.

        Raises:
            InvalidNotePath: If the caller path violates the repository contract.
            TypeError: If content is not text.
            NoteAlreadyExistsError: If any filesystem entry already occupies the target.
            VaultAccessError: If the parent is unavailable or another filesystem failure occurs.

        Example:
            Create a note only after its parent collection already exists::

                repository.create_text("people/ada.md", "# Ada Lovelace\n")
        """
        relative_path = self._validate_note_path(path)
        if not isinstance(content, str):
            raise TypeError("Note content must be text")
        with self._transaction_guard(write=True), _CONDITIONAL_REPLACE_LOCK:
            if self._active_prepare_batch() is not None:
                self._prepare_create_text(path, content, relative_path.as_posix())
                return
            self._record_batch_before(path)
            directory_fd, locked_parent = self._lock_note_parent(relative_path.as_posix())
            try:
                self._create_text_unlocked(path, content, locked_parent)
                self._record_batch_after(path, content)
            finally:
                self._unlock_note_parent(directory_fd)

    def _create_text_unlocked(self, path: str, content: str, locked_parent: Path) -> None:
        """Perform the create-only operation while the parent directory is locked."""
        relative_path = self._validate_note_path(path)
        if not isinstance(content, str):
            raise TypeError("Note content must be text")
        try:
            encoded_content = content.encode("utf-8")
        except UnicodeEncodeError:
            raise VaultAccessError("Unable to create note") from None

        try:
            # Resolve the parent before opening the target so a symlink cannot redirect
            # creation outside the configured vault.
            parent = self._root.joinpath(*relative_path.parts[:-1]).resolve(strict=True)
        except FileNotFoundError:
            raise VaultAccessError("Note parent is unavailable") from None
        except (OSError, RuntimeError):
            raise VaultAccessError("Note parent is unavailable") from None

        if not parent.is_relative_to(self._root) or not parent.is_dir() or parent != locked_parent:
            raise VaultAccessError("Note parent is unavailable")

        target = parent / relative_path.name
        temporary_path: str | None = None
        published_identity: tuple[int, int] | None = None
        try:
            descriptor, temporary_path = tempfile.mkstemp(
                prefix=f".{target.name}.", suffix=".tmp", dir=parent
            )
            with os.fdopen(descriptor, "wb") as note_file:
                note_file.write(encoded_content)
                note_file.flush()
                os.fsync(note_file.fileno())
            # link() publishes the complete inode atomically and fails if any entry,
            # including a symlink, already occupies the destination.
            os.link(temporary_path, target, follow_symlinks=False)
            published_stat = target.lstat()
            published_identity = (published_stat.st_dev, published_stat.st_ino)
            os.unlink(temporary_path)
            temporary_path = None
            self._fsync_directory(parent)
        except FileExistsError:
            raise NoteAlreadyExistsError(
                f"Note already exists: {relative_path.as_posix()}"
            ) from None
        except OSError:
            if published_identity is not None:
                try:
                    current_stat = target.lstat()
                    if (current_stat.st_dev, current_stat.st_ino) == published_identity:
                        target.unlink()
                        self._fsync_directory(parent)
                except FileNotFoundError:
                    pass
                except OSError as cleanup_error:
                    raise VaultAccessError(
                        "Unable to create note and clean up published note"
                    ) from cleanup_error
            raise VaultAccessError("Unable to create note") from None
        finally:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except FileNotFoundError:
                    pass
                except OSError:
                    pass

    def replace_text(self, path: str, content: str) -> None:
        """Atomically replace one existing contained Markdown file with UTF-8 text.

        Args:
            path: Vault-relative POSIX Markdown path identifying an existing file.
            content: Replacement text to encode as UTF-8.

        Raises:
            InvalidNotePath: If the caller path violates the repository contract.
            TypeError: If content is not text.
            NoteUnavailableError: If the target is missing, not regular, or unsafe.
            VaultAccessError: If encoding, temporary-file, or replacement I/O fails.

        The temporary file is created beside the target so ``os.replace`` provides an
        atomic authoritative-file transition without creating parent directories.
        """
        relative_path = self._validate_note_path(path)
        if not isinstance(content, str):
            raise TypeError("Note content must be text")
        with self._transaction_guard(write=True), _CONDITIONAL_REPLACE_LOCK:
            if self._active_prepare_batch() is not None:
                self._prepare_replace_text(path, content, relative_path.as_posix())
                return
            directory_fd, locked_parent = self._lock_note_parent(
                relative_path.as_posix(), missing_parent_is_unavailable=True
            )
            try:
                # Snapshot only after acquiring the cross-process directory lock so a later
                # batch rollback cannot restore content that another repository wrote first.
                self._record_batch_before(path)
                self._replace_text_unlocked(path, content, locked_parent)
                self._record_batch_after(path, content)
            finally:
                self._unlock_note_parent(directory_fd)

    def _delete_text_if_unchanged(self, path: str, expected_content: str) -> None:
        """Remove a note during rollback only while it still matches this batch's write."""
        if self._active_prepare_batch() is not None:
            raise VaultAccessError("Physical deletion is unavailable inside a prepare batch")
        relative_path = self._validate_note_path(path)
        with self._transaction_guard(write=True), _CONDITIONAL_REPLACE_LOCK:
            directory_fd, locked_parent = self._lock_note_parent(
                relative_path.as_posix(), missing_parent_is_unavailable=True
            )
            try:
                target = locked_parent / relative_path.name
                if target.is_symlink() or not target.is_file():
                    raise NoteUnavailableError("Note is unavailable")
                if self._read_text_unlocked(path) != expected_content:
                    raise ConcurrentNoteUpdateError("Note changed before rollback deletion")
                target.unlink()
            except OSError:
                raise VaultAccessError("Unable to delete note") from None
            finally:
                self._unlock_note_parent(directory_fd)

    def atomic_write_batch(self) -> Iterator[None]:
        """Return a context manager that rolls back all this request's note mutations on failure."""
        return _atomic_write_batch(self)

    def prepare_write_batch(self) -> Iterator[dict[str, tuple[str | None, str]]]:
        """Stage note mutations in memory and yield their final ``(before, after)`` delta."""
        return _prepare_write_batch(self)

    def active_write_batch_delta(self) -> dict[str, tuple[str | None, str]]:
        """The ``(before, after)`` images this thread's open batch has changed so far."""
        batch = getattr(_WRITE_BATCH_LOCAL, "batch", None)
        if batch is None or batch.repository is not self:
            return {}
        return {
            path: (batch.before[path], after)
            for path, after in batch.after.items()
            if batch.before[path] != after
        }

    def replace_text_batch(self, changes: dict[str, tuple[str | None, str]]) -> None:
        """Durably roll forward an exact multi-note Markdown transaction after interruption.

        The journal is written and fsynced before the first note changes. Recovery applies each
        desired image only when the current file still equals its recorded before image; already
        applied images are accepted. A ``None`` before image means the target must not exist and
        is recorded in a version 2 journal. Any third image is an external conflict and fails closed.
        """
        active_batch = getattr(_WRITE_BATCH_LOCAL, "batch", None)
        if active_batch is not None and active_batch.prepare:
            raise VaultAccessError("Durable publication is unavailable inside a prepare batch")
        if not isinstance(changes, dict) or len(changes) < 2:
            raise TypeError("A durable note transaction requires at least two changed paths")
        normalized = {}
        for path, pair in changes.items():
            canonical_path = self._validate_note_path(path).as_posix()
            if (
                not isinstance(pair, tuple)
                or len(pair) != 2
                or (pair[0] is not None and not isinstance(pair[0], str))
                or not isinstance(pair[1], str)
            ):
                raise TypeError(
                    "Transaction changes must map paths to (before or None, after) text"
                )
            if pair[0] == pair[1]:
                raise ValueError("Transaction contains an unchanged note")
            if canonical_path in normalized:
                raise ValueError("Transaction contains duplicate note paths")
            normalized[canonical_path] = {"before": pair[0], "after": pair[1]}
        self.recover_transactions()
        with self._transaction_lock():
            # Reject the entire request before creating a durable intent if any current
            # image, target kind, or parent differs from the caller's reviewed snapshot.
            for path, images in normalized.items():
                directory_fd, locked_parent = self._lock_note_parent(path)
                try:
                    relative = self._validate_note_path(path)
                    target = locked_parent / relative.name
                    try:
                        mode = target.lstat().st_mode
                    except FileNotFoundError:
                        current = None
                    else:
                        if not stat.S_ISREG(mode):
                            raise NoteUnavailableError("Transaction target is not a regular note")
                        current = self._read_text_unlocked(path)
                    if current != images["before"]:
                        raise ConcurrentNoteUpdateError(
                            "Note changed before durable transaction intent"
                        )
                finally:
                    self._unlock_note_parent(directory_fd)
            self._ensure_transaction_root()
            journal = self._transaction_root / f"{uuid.uuid4().hex}.json"
            version = 2 if any(images["before"] is None for images in normalized.values()) else 1
            payload = json.dumps(
                {"version": version, "changes": normalized},
                ensure_ascii=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            self._write_durable_file(journal, payload)
            self._fsync_directory(self._transaction_root)
            previous_recovery = self._is_recovering()
            self._transaction_local.recovering = True
            try:
                self._apply_journal(journal, normalized)
                journal.unlink()
                self._fsync_directory(self._transaction_root)
            finally:
                self._transaction_local.recovering = previous_recovery

    def recover_transactions(self) -> None:
        """Complete pending durable note intents before exposing repository state."""
        if self._is_recovering():
            return
        if not self._transaction_root.exists():
            return
        previous_recovery = self._is_recovering()
        self._transaction_local.recovering = True
        try:
            with self._transaction_lock(create=False):
                for journal in sorted(self._transaction_root.glob("*.json")):
                    try:
                        if not stat.S_ISREG(journal.lstat().st_mode):
                            raise ValueError("transaction journal is not a regular file")
                        payload = json.loads(journal.read_text(encoding="utf-8"))
                        changes = payload["changes"]
                        version = payload.get("version")
                        if (
                            version not in (1, 2)
                            or not isinstance(changes, dict)
                            or len(changes) < 2
                        ):
                            raise ValueError("invalid transaction journal")
                        for path, images in changes.items():
                            self._validate_note_path(path)
                            if (
                                set(images) != {"before", "after"}
                                or not isinstance(images["after"], str)
                                or (
                                    images["before"] is not None
                                    and not isinstance(images["before"], str)
                                )
                                or (version == 1 and images["before"] is None)
                            ):
                                raise ValueError("invalid transaction images")
                        self._apply_journal(journal, changes)
                        journal.unlink()
                        self._fsync_directory(self._transaction_root)
                    except Exception as error:
                        raise VaultAccessError(
                            "Pending note transaction conflicts with current vault state"
                        ) from error
        finally:
            self._transaction_local.recovering = previous_recovery

    @contextmanager
    def _transaction_lock(self, *, create: bool = True) -> Iterator[None]:
        depth = getattr(self._transaction_local, "lock_depth", 0)
        if depth:
            self._transaction_local.lock_depth = depth + 1
            try:
                yield
            finally:
                self._transaction_local.lock_depth -= 1
            return
        if not create and not self._transaction_root.exists():
            yield
            return
        if create:
            self._ensure_transaction_root()
        descriptor = os.open(
            self._transaction_root / ".lock",
            os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0),
            0o600,
        )
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX)
            self._transaction_local.lock_depth = 1
            yield
        finally:
            self._transaction_local.lock_depth = 0
            fcntl.flock(descriptor, fcntl.LOCK_UN)
            os.close(descriptor)

    def _is_recovering(self) -> bool:
        return bool(getattr(self._transaction_local, "recovering", False))

    @contextmanager
    def _transaction_guard(self, *, write: bool = False) -> Iterator[None]:
        batch = getattr(_WRITE_BATCH_LOCAL, "batch", None)
        if batch is not None and batch.prepare and batch.repository is self:
            with self._transaction_lock(create=write):
                yield
            return
        if self._is_recovering():
            yield
            return
        if not write and not self._transaction_root.exists():
            yield
            return
        with self._transaction_lock(create=write):
            self.recover_transactions()
            yield

    def _ensure_transaction_root(self) -> None:
        self._transaction_root.mkdir(mode=0o700, exist_ok=True)
        status = self._transaction_root.lstat()
        resolved = self._transaction_root.resolve(strict=True)
        if not stat.S_ISDIR(status.st_mode) or not resolved.is_relative_to(self._root):
            raise VaultAccessError("Transaction journal directory is unsafe")
        self._fsync_directory(self._transaction_root.parent)

    def _apply_journal(self, journal: Path, changes: dict[str, dict[str, str | None]]) -> None:
        for path, images in changes.items():
            relative = self._validate_note_path(path)
            directory_fd, locked_parent = self._lock_note_parent(path)
            try:
                target = locked_parent / relative.name
                try:
                    mode = target.lstat().st_mode
                except FileNotFoundError:
                    current = None
                else:
                    if not stat.S_ISREG(mode):
                        raise NoteUnavailableError("Transaction target is not a regular note")
                    current = self._read_text_unlocked(path)
            finally:
                self._unlock_note_parent(directory_fd)
            if current == images["after"]:
                continue
            if current != images["before"]:
                raise ConcurrentNoteUpdateError("Note changed after durable transaction intent")
            if images["before"] is None:
                self.create_text(path, images["after"])
            else:
                self.replace_text_if_unchanged(path, images["before"], images["after"])

    @staticmethod
    def _write_durable_file(path: Path, payload: bytes) -> None:
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
        )
        try:
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
        finally:
            try:
                os.unlink(temporary)
            except FileNotFoundError:
                pass

    @staticmethod
    def _fsync_directory(path: Path) -> None:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

    def _read_text_or_none(self, path: str) -> str | None:
        try:
            return self._read_text_unlocked(path)
        except NoteUnavailableError:
            return None

    def _record_batch_before(self, path: str) -> None:
        batch = getattr(_WRITE_BATCH_LOCAL, "batch", None)
        if batch is not None and batch.repository is self and path not in batch.before:
            batch.before[path] = self._read_text_or_none(path)

    def _record_batch_after(self, path: str, content: str) -> None:
        batch = getattr(_WRITE_BATCH_LOCAL, "batch", None)
        if batch is not None and batch.repository is self:
            batch.after[path] = content

    @staticmethod
    def _active_prepare_batch() -> _WriteBatch | None:
        batch = getattr(_WRITE_BATCH_LOCAL, "batch", None)
        return batch if batch is not None and batch.prepare else None

    def _prepare_create_text(self, path: str, content: str, canonical_path: str) -> None:
        try:
            content.encode("utf-8")
        except UnicodeEncodeError:
            raise VaultAccessError("Unable to create note") from None
        batch = self._active_prepare_batch()
        if batch is None or batch.repository is not self:
            raise VaultAccessError("Prepared writes cannot span repositories")
        directory_fd, parent = self._lock_note_parent(canonical_path)
        try:
            target = parent / self._validate_note_path(canonical_path).name
            previous = batch.after.get(canonical_path)
            if previous is not None:
                raise NoteAlreadyExistsError(f"Note already exists: {canonical_path}")
            try:
                target.lstat()
            except FileNotFoundError:
                pass
            else:
                raise NoteAlreadyExistsError(f"Note already exists: {canonical_path}")
            batch.before.setdefault(canonical_path, None)
            batch.after[canonical_path] = content
        finally:
            self._unlock_note_parent(directory_fd)

    def _prepare_replace_text(
        self, path: str, content: str, canonical_path: str, expected_content: str | None = None
    ) -> None:
        try:
            content.encode("utf-8")
        except UnicodeEncodeError:
            raise VaultAccessError("Unable to replace note") from None
        batch = self._active_prepare_batch()
        if batch is None or batch.repository is not self:
            raise VaultAccessError("Prepared writes cannot span repositories")
        directory_fd, parent = self._lock_note_parent(
            canonical_path, missing_parent_is_unavailable=True
        )
        try:
            target = parent / self._validate_note_path(canonical_path).name
            original = batch.before.get(canonical_path, _UNSTAGED)
            staged = batch.after.get(canonical_path, _UNSTAGED)
            try:
                status = target.lstat()
            except FileNotFoundError:
                physical = None
            else:
                if not stat.S_ISREG(status.st_mode):
                    raise NoteUnavailableError(f"Note is unavailable: {canonical_path}")
                physical = self._read_text_unlocked(canonical_path)

            if original is _UNSTAGED:
                if physical is None:
                    raise NoteUnavailableError(f"Note is unavailable: {canonical_path}")
                original = physical
            elif physical != original:
                raise ConcurrentNoteUpdateError("Note changed during prepared write")

            current = staged if staged is not _UNSTAGED else original
            if expected_content is not None and current != expected_content:
                raise ConcurrentNoteUpdateError("Note changed before conditional replacement")
            batch.before.setdefault(canonical_path, original)
            batch.after[canonical_path] = content
        finally:
            self._unlock_note_parent(directory_fd)

    def _replace_text_unlocked(self, path: str, content: str, locked_parent: Path) -> None:
        """Perform the validated atomic replacement while the parent directory is locked."""
        relative_path = self._validate_note_path(path)
        if not isinstance(content, str):
            raise TypeError("Note content must be text")
        try:
            encoded_content = content.encode("utf-8")
        except UnicodeEncodeError:
            raise VaultAccessError("Unable to replace note") from None

        candidate = self._root.joinpath(*relative_path.parts)
        try:
            parent = candidate.parent.resolve(strict=True)
            target = parent / candidate.name
            resolved_target = target.resolve(strict=True)
        except (FileNotFoundError, RuntimeError):
            raise NoteUnavailableError(f"Note is unavailable: {relative_path.as_posix()}") from None
        except OSError:
            raise VaultAccessError("Unable to replace note") from None

        if (
            not parent.is_relative_to(self._root)
            or parent != locked_parent
            or target.is_symlink()
            or not resolved_target.is_relative_to(self._root)
            or not resolved_target.is_file()
        ):
            raise NoteUnavailableError(f"Note is unavailable: {relative_path.as_posix()}")

        temporary_path: str | None = None
        try:
            descriptor, temporary_path = tempfile.mkstemp(
                prefix=f".{target.name}.", suffix=".tmp", dir=parent
            )
            with os.fdopen(descriptor, "wb") as temporary_file:
                temporary_file.write(encoded_content)
                temporary_file.flush()
                os.fsync(temporary_file.fileno())
            os.replace(temporary_path, target)
            temporary_path = None
            self._fsync_directory(parent)
        except OSError:
            raise VaultAccessError("Unable to replace note") from None
        finally:
            if temporary_path is not None:
                try:
                    os.unlink(temporary_path)
                except FileNotFoundError:
                    pass
                except OSError:
                    pass

    def _lock_note_parent(
        self, path: str, *, missing_parent_is_unavailable: bool = False
    ) -> tuple[int, Path]:
        """Return an advisory exclusive lock held on the contained note's parent directory."""
        relative_path = self._validate_note_path(path)
        try:
            parent = self._root.joinpath(*relative_path.parts[:-1]).resolve(strict=True)
            if not parent.is_relative_to(self._root) or not parent.is_dir():
                raise VaultAccessError("Note parent is unavailable")
            directory_fd = os.open(parent, os.O_RDONLY | os.O_DIRECTORY)
        except FileNotFoundError:
            if missing_parent_is_unavailable:
                raise NoteUnavailableError(
                    f"Note is unavailable: {relative_path.as_posix()}"
                ) from None
            raise VaultAccessError("Note parent is unavailable") from None
        except (OSError, RuntimeError):
            raise VaultAccessError("Note parent is unavailable") from None
        try:
            fcntl.flock(directory_fd, fcntl.LOCK_EX)
        except OSError:
            os.close(directory_fd)
            raise VaultAccessError("Unable to lock note parent") from None
        return directory_fd, parent

    @staticmethod
    def _unlock_note_parent(directory_fd: int) -> None:
        """Release and close a parent directory lock acquired by this repository."""
        try:
            fcntl.flock(directory_fd, fcntl.LOCK_UN)
        finally:
            os.close(directory_fd)

    def replace_text_if_unchanged(self, path: str, expected_content: str, content: str) -> None:
        """Atomically replace one note only if its current bytes still match the caller's read.

        A process-local lock serializes threads, while an advisory lock on the containing
        directory serializes repository instances in other processes. The exact content check
        detects edits made after the caller parsed the note and before this write boundary.
        """
        relative_path = self._validate_note_path(path)
        if not isinstance(expected_content, str):
            raise TypeError("Expected note content must be text")
        if not isinstance(content, str):
            raise TypeError("Note content must be text")
        with self._transaction_guard(write=True), _CONDITIONAL_REPLACE_LOCK:
            if self._active_prepare_batch() is not None:
                self._prepare_replace_text(
                    path, content, relative_path.as_posix(), expected_content=expected_content
                )
                return
            directory_fd, locked_parent = self._lock_note_parent(
                relative_path.as_posix(), missing_parent_is_unavailable=True
            )
            try:
                self._record_batch_before(path)
                if self.read_text(path) != expected_content:
                    raise ConcurrentNoteUpdateError("Note changed before conditional replacement")
                self._replace_text_unlocked(path, content, locked_parent)
                self._record_batch_after(path, content)
            finally:
                self._unlock_note_parent(directory_fd)

    def note_version_snapshot(self) -> dict[str, tuple[int, ...]]:
        """Detect physical Markdown changes in one contained, no-symlink traversal."""
        with self._transaction_guard(), _CONDITIONAL_REPLACE_LOCK:
            versions: dict[str, tuple[int, ...]] = {}
            directories = [self._root]
            visited = []

            def fingerprint(status):
                return (
                    status.st_dev,
                    status.st_ino,
                    status.st_size,
                    status.st_mtime_ns,
                    status.st_ctime_ns,
                )

            try:
                while directories:
                    folder = directories.pop()
                    before = folder.lstat()
                    if not stat.S_ISDIR(before.st_mode):
                        raise VaultAccessError("Vault folder changed during version scan")
                    visited.append((folder, fingerprint(before)))
                    with os.scandir(folder) as entries:
                        for entry in entries:
                            status = entry.stat(follow_symlinks=False)
                            if stat.S_ISDIR(status.st_mode):
                                if (
                                    Path(entry.path) != self._transaction_root
                                    and entry.name != ".git"
                                ):
                                    directories.append(Path(entry.path))
                            elif stat.S_ISREG(status.st_mode) and entry.name.endswith(".md"):
                                path = Path(entry.path).relative_to(self._root).as_posix()
                                versions[path] = fingerprint(status)
                for folder, previous in visited:
                    if fingerprint(folder.lstat()) != previous:
                        raise VaultAccessError("Vault folder changed during version scan")
            except OSError as error:
                raise VaultAccessError("Cannot check vault source versions") from error
            return dict(sorted(versions.items()))

    def list_markdown_paths(self) -> list[str]:
        """List contained regular Markdown files without reading or following symlinks.

        Returns:
            Vault-relative POSIX ``.md`` paths in deterministic lexical order.

        Raises:
            VaultAccessError: If filesystem traversal cannot complete safely.

        Example:
            A vault containing ``index.md`` and ``people/ada.md`` returns::

                ["index.md", "people/ada.md"]
        """
        with self._transaction_guard(), _CONDITIONAL_REPLACE_LOCK:
            paths = set(self._list_markdown_paths_unlocked())
            batch = self._active_prepare_batch()
            if batch is not None and batch.repository is self:
                for path, _after in batch.after.items():
                    if batch.before[path] is None:
                        paths.add(path)
            return sorted(paths)

    def _list_markdown_paths_unlocked(self) -> list[str]:
        paths: list[str] = []
        directories = [self._root]
        try:
            while directories:
                directory = directories.pop()
                with os.scandir(directory) as entries:
                    for entry in entries:
                        # Symlinks are excluded entirely: even an in-vault target could be
                        # replaced between discovery and later access by a caller.
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            if Path(entry.path) != self._transaction_root and entry.name != ".git":
                                directories.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False) and entry.name.endswith(".md"):
                            paths.append(Path(entry.path).relative_to(self._root).as_posix())
        except OSError:
            raise VaultAccessError("Unable to list vault") from None

        paths.sort()
        return paths
