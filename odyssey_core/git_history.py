"""Request-scoped local Git history for the canonical Markdown vault."""

from __future__ import annotations

import fcntl
import hashlib
import re
import subprocess
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from .notes import NoteFormatError, NoteValidationError, parse_note, validate_note
from .temporal import calendar_day_link_dates, calendar_day_path

_ASSET_REFERENCE = re.compile(
    r"\(assets/([0-9a-f]{24}\.(?:webp|svg))\)|\"(?:thumbnail|asset)\": \"(?:assets/)?([0-9a-f]{24}\.(?:webp|svg))\""
)


def _uncommitted_assets(root: Path, notes: list[Any], dirty: set[str] | frozenset[str]) -> set[str]:
    """Vault asset paths the notes reference that are dirty and whose bytes match their name."""
    found: set[str] = set()
    for note in notes:
        for match in _ASSET_REFERENCE.finditer(note.content):
            name = match.group(1) or match.group(2)
            path = f"assets/{name}"
            if path not in dirty:
                continue
            target = root / "assets" / name
            try:
                if target.is_symlink() or not target.is_file():
                    continue
                digest = hashlib.sha256(target.read_bytes()).hexdigest()[:24]
            except OSError:
                continue
            if digest == name.split(".", 1)[0]:
                found.add(path)
    return found


if TYPE_CHECKING:
    from .storage import VaultRepository


class HistoryStatus(StrEnum):
    """Describe the bounded outcome of request-level Git history recording."""

    DISABLED = "DISABLED"
    NO_CHANGES = "NO_CHANGES"
    COMMITTED = "COMMITTED"
    SKIPPED_UNSAFE = "SKIPPED_UNSAFE"
    FAILED = "FAILED"
    NOT_ATTEMPTED = "NOT_ATTEMPTED"


@dataclass(frozen=True, slots=True)
class GitHistoryResult:
    """Expose bounded Git evidence without retaining requests or note contents."""

    status: HistoryStatus
    commit_sha: str | None = None
    reason: str | None = None

    @classmethod
    def disabled(cls) -> GitHistoryResult:
        """Return evidence for an unconfigured history recorder."""
        return cls(HistoryStatus.DISABLED)


@dataclass(frozen=True, slots=True)
class GitHistorySnapshot:
    """Capture paths already dirty before a valid request begins."""

    dirty_paths: frozenset[str]
    lock_file: Any


class HistoryRecorder(Protocol):
    """Define the application boundary for optional request-level history."""

    def begin(self, request_id: str) -> GitHistorySnapshot:
        """Inspect the exact vault and return its pre-request dirty-path snapshot."""

    def record(
        self,
        *,
        request_id: str,
        snapshot: GitHistorySnapshot,
        affected_stable_note_ids: tuple[str, ...],
        repository: VaultRepository,
        schema: dict[str, Any],
    ) -> GitHistoryResult:
        """Attribute successful note IDs and create at most one safe local commit."""


class GitHistoryRecorder:
    """Record safe Markdown mutations in the exact configured vault repository."""

    def __init__(self, vault_root: str | Path) -> None:
        """Configure a recorder for an existing local vault Git repository."""
        self.vault_root = Path(vault_root)

    def begin(self, request_id: str) -> GitHistorySnapshot:
        """Lock request mutations through commit, then snapshot pre-existing dirty paths."""
        del request_id
        root = self._git_root()
        lock_path = root / ".git" / "odyssey-history.lock"
        lock_fd = lock_path.open("a+b")
        fcntl.flock(lock_fd.fileno(), fcntl.LOCK_EX)
        try:
            return GitHistorySnapshot(frozenset(self._status_paths(root)), lock_fd)
        except BaseException:
            fcntl.flock(lock_fd.fileno(), fcntl.LOCK_UN)
            lock_fd.close()
            raise

    def record(
        self,
        *,
        request_id: str,
        snapshot: GitHistorySnapshot,
        affected_stable_note_ids: tuple[str, ...],
        repository: VaultRepository,
        schema: dict[str, Any],
    ) -> GitHistoryResult:
        """Resolve successful IDs, reject unsafe attribution, and commit exact paths only."""
        try:
            root = self._git_root()
            return self._record_locked(
                request_id=request_id,
                snapshot=snapshot,
                affected_stable_note_ids=affected_stable_note_ids,
                repository=repository,
                schema=schema,
                root=root,
            )
        finally:
            fcntl.flock(snapshot.lock_file.fileno(), fcntl.LOCK_UN)
            snapshot.lock_file.close()

    def _record_locked(
        self,
        *,
        request_id: str,
        snapshot: GitHistorySnapshot,
        affected_stable_note_ids: tuple[str, ...],
        repository: VaultRepository,
        schema: dict[str, Any],
        root: Path,
    ) -> GitHistoryResult:
        if repository.root.resolve() != root:
            return GitHistoryResult(HistoryStatus.FAILED, reason="repository root mismatch")
        requested_ids = tuple(dict.fromkeys(affected_stable_note_ids))
        if not requested_ids:
            return GitHistoryResult(HistoryStatus.NO_CHANGES)

        matches_by_id = {stable_id: [] for stable_id in requested_ids}
        for path in repository.list_markdown_paths():
            try:
                note = parse_note(repository.read_text(path))
                validate_note(note, schema)
            except (NoteFormatError, NoteValidationError, OSError):
                return GitHistoryResult(HistoryStatus.FAILED, reason="canonical attribution failed")
            stable_id = note.metadata.get("id")
            if stable_id in matches_by_id:
                matches_by_id[stable_id].append(path)

        paths: list[str] = []
        affected_notes = []
        for stable_id in requested_ids:
            matches = matches_by_id[stable_id]
            if len(matches) != 1:
                return GitHistoryResult(HistoryStatus.FAILED, reason="affected ID cannot be mapped")
            path = matches[0]
            paths.append(path)
            try:
                affected_notes.append(parse_note(repository.read_text(path)))
            except (NoteFormatError, NoteValidationError, OSError):
                return GitHistoryResult(HistoryStatus.FAILED, reason="affected note cannot be read")

        # Calendar Days materialized by the same Markdown write are part of that request's durable
        # effect. Include only canonical linked Days that became dirty after the request snapshot.
        dirty_after = self._status_paths(root)
        newly_dirty = dirty_after - snapshot.dirty_paths
        day_paths: set[str] = set()
        try:
            linked_dates = {
                value for note in affected_notes for value in calendar_day_link_dates(note.content)
            }
        except ValueError:
            return GitHistoryResult(HistoryStatus.FAILED, reason="Calendar Day attribution failed")
        for value in linked_dates:
            path = calendar_day_path(value)
            if path not in newly_dirty:
                continue
            try:
                day = parse_note(repository.read_text(path))
                validate_note(day, schema)
            except (NoteFormatError, NoteValidationError, OSError):
                return GitHistoryResult(
                    HistoryStatus.FAILED, reason="Calendar Day attribution failed"
                )
            if (
                day.metadata.get("type") != "calendar_day"
                or day.metadata.get("id") != f"date:{value}"
                or day.metadata.get("date") != value
            ):
                return GitHistoryResult(
                    HistoryStatus.FAILED, reason="Calendar Day attribution failed"
                )
            day_paths.add(path)

        paths.extend(day_paths)
        paths = list(dict.fromkeys(paths))
        paths.sort()
        if set(paths) & snapshot.dirty_paths:
            return GitHistoryResult(
                HistoryStatus.SKIPPED_UNSAFE, reason="affected path was pre-dirty"
            )
        # Note assets (Quirón v1, 28/12/2026) are content-addressed and immutable: an image a
        # committed note references joins the same commit when it is not yet in history, even if
        # it was uploaded before this request began. Only names whose bytes match are added.
        paths.extend(
            sorted(_uncommitted_assets(root, affected_notes, dirty_after | snapshot.dirty_paths))
        )
        self._run(root, "add", "--", *paths)
        diff = self._run(root, "diff", "--cached", "--quiet", "--", *paths, check=False)
        if diff.returncode == 0:
            return GitHistoryResult(HistoryStatus.NO_CHANGES)
        if diff.returncode != 1:
            raise RuntimeError("Git staged diff inspection failed")
        message = f"odyssey: apply request\n\nOdyssey-Request: {request_id}"
        self._run(
            root,
            "-c",
            "user.name=Odyssey Local",
            "-c",
            "user.email=odyssey@localhost",
            "commit",
            "--only",
            "-m",
            message,
            "--",
            *paths,
        )
        sha = self._run(root, "rev-parse", "HEAD").stdout.strip()
        return GitHistoryResult(HistoryStatus.COMMITTED, commit_sha=sha)

    def _git_root(self) -> Path:
        """Return the exact initialized vault Git root with an existing baseline commit."""
        root = self.vault_root.resolve(strict=True)
        actual = Path(self._run(root, "rev-parse", "--show-toplevel").stdout.strip()).resolve()
        if actual != root:
            raise RuntimeError("Git repository root does not match vault root")
        head = self._run(root, "rev-parse", "--verify", "HEAD", check=False)
        if head.returncode != 0:
            raise RuntimeError("Git repository has no baseline commit")
        return root

    @staticmethod
    def _run(root: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
        """Run one fixed-argument Git operation beneath the configured root."""
        result = subprocess.run(
            ["git", *args], cwd=root, text=True, capture_output=True, check=False, shell=False
        )
        if check and result.returncode != 0:
            raise RuntimeError(f"Git operation failed: {args[0]}")
        return result

    def _status_paths(self, root: Path) -> set[str]:
        """Parse NUL-delimited porcelain status while preserving rename/copy path pairs."""
        result = self._run(root, "status", "--porcelain=v1", "-z", "--untracked-files=all")
        tokens = result.stdout.split("\0")
        paths: set[str] = set()
        index = 0
        while index < len(tokens) - 1:
            entry = tokens[index]
            if len(entry) < 4:
                raise RuntimeError("Git status output is malformed")
            paths.add(entry[3:])
            if entry[0] in "RC" or entry[1] in "RC":
                index += 1
                if index >= len(tokens) - 1:
                    raise RuntimeError("Git status rename output is malformed")
                paths.add(tokens[index])
            index += 1
        return paths
