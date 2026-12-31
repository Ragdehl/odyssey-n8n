#!/usr/bin/env python3
"""SD-card maintenance for the Odyssey Raspberry (31/12/2026).

Dry-run by default; ``--apply`` acts. Runbook: docs/infrastructure/sd-maintenance.md.

What a periodic run may do on its own (``policy``):
- remove caches that tools regenerate: apt archives, pip and virtualenv caches, Docker's unused
  build cache, and Claude/Codex CLI versions that are neither current nor running;
- keep the newest DEV rollback copies on the SD and archive the older ones to the external WD
  disk, deleting an SD copy only after its archive is verified (per-file sha256, ``tar
  --compare`` and a re-read of the archive from the disk);
- report everything else (evidence, worktrees, Docker images) and alert through ntfy when the
  SD passes a threshold.

It never touches PROD (``/data/odyssey``), vaults, state, secrets, worktrees or branches, and it
skips any tree with a file modified in the last 24 hours (active work).

``archive`` archives chosen trees by hand with the same verification (used for one-off cleanups).
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

HOME = Path(os.environ.get("ODYSSEY_SD_HOME", "/home/ragdehl"))
ROOT_FS = Path(os.environ.get("ODYSSEY_SD_ROOT_FS", "/"))
WD = Path(os.environ.get("ODYSSEY_SD_WD", "/mnt/wd"))
WD_UUID = os.environ.get("ODYSSEY_SD_WD_UUID", "5C97-CF93")
WD_WITNESS = ".odyssey-backup-target"  # the same witness the WD backup checks
WD_MIN_FREE_GB = 20  # above the backup's own 15 GB guard
AUTO_ARCHIVE = "Odyssey-archive-auto"
DEV_RUNTIME = Path(os.environ.get("ODYSSEY_SD_DEV_RUNTIME", "/data/odyssey-dev/runtime"))
KEEP_ROLLBACKS = 3
ACTIVE_SECONDS = 24 * 3600
WARN_PERCENT = 85
CRITICAL_PERCENT = 92
STATE = HOME / ".local/state/odyssey/sd-maintenance"
NTFY = HOME / ".local/bin/odyssey-codex-ntfy.py"
NTFY_WORKTREE = HOME / "projects/odyssey-dev"  # the transport only sends from a worktree
BACKUP_UNITS = ("odyssey-backup.service", "odyssey-backup-wd.service")
PROTECTED = ("/data/odyssey/", "/data/odyssey-dev/vault", "/data/odyssey-dev/state")


@dataclass
class Report:
    apply: bool
    started: str = field(
        default_factory=lambda: datetime.now().astimezone().isoformat(timespec="seconds")
    )
    actions: list[dict] = field(default_factory=list)
    skipped: list[dict] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    sd_before: dict = field(default_factory=dict)
    sd_after: dict = field(default_factory=dict)

    def act(self, kind: str, path: str, size: int, **extra) -> None:
        self.actions.append(
            {"kind": kind, "path": path, "bytes": size, "applied": self.apply, **extra}
        )


def sd_usage() -> dict:
    stat = os.statvfs(ROOT_FS)
    total = stat.f_blocks * stat.f_frsize
    free = stat.f_bavail * stat.f_frsize
    used = total - stat.f_bfree * stat.f_frsize
    return {
        "total": total,
        "free": free,
        "percent": round(100 * used / (used + free), 1) if used + free else 0,
    }


def tree_size(path: Path) -> int:
    if path.is_symlink() or path.is_file():
        return path.lstat().st_size
    total = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).lstat().st_size
            except OSError:
                pass
    return total


def newest_mtime(path: Path) -> float:
    """Newest change in a tree. SQLite ``-shm`` files are ignored: the nightly backup opens every
    database under /data/odyssey-dev, rollback copies included, and only touches that index."""
    newest = path.lstat().st_mtime
    if path.is_dir() and not path.is_symlink():
        for root, dirs, files in os.walk(path):
            for name in files + dirs:
                if name.endswith("-shm"):
                    continue
                try:
                    newest = max(newest, (Path(root) / name).lstat().st_mtime)
                except OSError:
                    pass
    return newest


def is_active(path: Path, now: float | None = None) -> bool:
    return (now or time.time()) - newest_mtime(path) < ACTIVE_SECONDS


def protected(path: Path) -> bool:
    text = str(path.resolve()) + ("/" if path.is_dir() else "")
    return any(text.startswith(prefix) for prefix in PROTECTED)


def running_executables() -> set[str]:
    found: set[str] = set()
    for entry in Path("/proc").iterdir():
        if entry.name.isdigit():
            try:
                found.add(os.readlink(entry / "exe"))
            except OSError:
                pass
    return found


def remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path)
    else:
        path.unlink()


# --- WD guard (the same checks as /usr/local/sbin/odyssey-backup-wd) ---------------------------


def wd_problem() -> str | None:
    """Why the WD must not be written now, or None."""
    for unit in BACKUP_UNITS:
        state = subprocess.run(
            ["systemctl", "is-active", unit], capture_output=True, text=True
        ).stdout.strip()
        if state in {"active", "activating"}:
            return f"backup en curso ({unit})"
    mount = subprocess.run(
        ["findmnt", "-no", "SOURCE,FSTYPE,OPTIONS", "--mountpoint", str(WD)],
        capture_output=True,
        text=True,
    )
    if mount.returncode != 0 or not mount.stdout.strip():
        return "WD no montado"
    source, fstype, options = mount.stdout.split()[:3]
    uuid = subprocess.run(
        ["blkid", "-s", "UUID", "-o", "value", source], capture_output=True, text=True
    ).stdout.strip()
    if fstype != "exfat" or uuid != WD_UUID:
        return "dispositivo inesperado en el punto de montaje del WD"
    if "rw" not in options.split(","):
        return "WD no está en RW"
    if not (WD / WD_WITNESS).is_file():
        return "falta el testigo del WD"
    stat = os.statvfs(WD)
    if stat.f_bavail * stat.f_frsize < WD_MIN_FREE_GB * 1024**3:
        return f"menos de {WD_MIN_FREE_GB} GB libres en el WD"
    return None


def wd_mounted() -> bool:
    return os.path.ismount(WD)


# --- Verified archive -------------------------------------------------------------------------


def _file_hashes(parent: Path, rels: list[str]) -> dict[str, str]:
    hashes: dict[str, str] = {}
    for rel in rels:
        base = parent / rel
        paths = (
            [base]
            if not base.is_dir() or base.is_symlink()
            else [
                Path(r) / n
                for r, ds, fs in os.walk(base)
                for n in fs + [d for d in ds if (Path(r) / d).is_symlink()]
            ]
        )
        for path in paths:
            key = str(path.relative_to(parent))
            if path.is_symlink():
                hashes[key] = "symlink:" + os.readlink(path)
            elif path.is_file():
                digest = hashlib.sha256()
                with path.open("rb") as handle:
                    for chunk in iter(lambda: handle.read(1 << 20), b""):
                        digest.update(chunk)
                hashes[key] = digest.hexdigest()
    return hashes


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        os.posix_fadvise(handle.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _reread(tar_path: Path) -> dict[str, str]:
    """Each member's hash, read back from the disk (page cache dropped first)."""
    with tar_path.open("rb") as raw:
        os.posix_fadvise(raw.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
    hashes: dict[str, str] = {}
    with tarfile.open(tar_path, "r:") as archive:
        for member in archive:
            if member.issym():
                hashes[member.name] = "symlink:" + member.linkname
            elif member.isfile() or member.islnk():
                handle = archive.extractfile(member)
                digest = hashlib.sha256()
                while chunk := handle.read(1 << 20):
                    digest.update(chunk)
                hashes[member.name] = digest.hexdigest()
    return hashes


def archive(
    name: str, parent: Path, rels: list[str], destination: Path, report: Report, *, kind: str
) -> bool:
    """tar to ``destination``; verify; delete the originals. Idempotent by ``name``."""
    sources = [
        parent / rel for rel in rels if (parent / rel).exists() or (parent / rel).is_symlink()
    ]
    size = sum(tree_size(path) for path in sources)
    if not sources:
        report.skipped.append(
            {"path": str(parent / rels[0]) if rels else str(parent), "reason": "ya no existe"}
        )
        return True
    for path in sources:
        if protected(path):
            report.skipped.append({"path": str(path), "reason": "protegido"})
            return False
        if is_active(path):
            report.skipped.append({"path": str(path), "reason": "modificado en las últimas 24 h"})
            return False
    if not report.apply:
        report.act(
            kind, ", ".join(str(p) for p in sources), size, to=str(destination / f"{name}.tar")
        )
        return True
    destination.mkdir(parents=True, exist_ok=True)
    tar_path = destination / f"{name}.tar"
    present = [str(p.relative_to(parent)) for p in sources]
    expected = _file_hashes(parent, present)
    if tar_path.exists():
        # A previous run stopped after writing the archive: reuse it only if it matches exactly.
        if _reread(tar_path) != expected:
            report.errors.append(
                f"{tar_path.name}: existe y no coincide con el original; no se toca"
            )
            return False
    else:
        partial = tar_path.with_suffix(".tar.partial")
        subprocess.run(["tar", "-cf", str(partial), "-C", str(parent), "--", *present], check=True)
        with partial.open("rb") as handle:
            os.fsync(handle.fileno())
        partial.rename(tar_path)
    compare = subprocess.run(
        ["tar", "--compare", "-f", str(tar_path), "-C", str(parent)], capture_output=True, text=True
    )
    reread = _reread(tar_path)
    if compare.returncode != 0 or reread != expected:
        report.errors.append(f"{tar_path.name}: verificación fallida; el original se conserva")
        return False
    digest = _sha256(tar_path)
    (destination / f"{name}.tar.sha256").write_text(f"{digest}  {tar_path.name}\n")
    (destination / f"{name}.files.sha256").write_text(
        "".join(f"{h}  {p}\n" for p, h in sorted(expected.items()))
    )
    manifest = destination / "MANIFEST.tsv"
    if not manifest.exists():
        manifest.write_text(
            "name\tparent\trel\tmode\tfiles\tbytes\ttar_sha256\trestore\tarchived_at\n"
        )
    with manifest.open("a") as handle:
        handle.write(
            "\t".join(
                [
                    name,
                    str(parent),
                    " ".join(present),
                    "move",
                    str(len(expected)),
                    str(size),
                    digest,
                    f"tar -xpf {tar_path} -C {parent}",
                    datetime.now().astimezone().isoformat(timespec="seconds"),
                ]
            )
            + "\n"
        )
    if destination.is_relative_to(WD) and not wd_mounted():
        # The disk went away after writing: the tar may sit on the SD itself under WD.
        report.errors.append(f"{tar_path.name}: el WD ya no está montado; el original se conserva")
        return False
    for path in sources:
        remove(path)
    report.act(
        kind,
        ", ".join(str(p) for p in sources),
        size,
        to=str(tar_path),
        tar_sha256=digest,
        files=len(expected),
    )
    return True


# --- Policy -----------------------------------------------------------------------------------


def regenerable(report: Report) -> None:
    for cache in (HOME / ".cache/pip", HOME / ".cache/virtualenv"):
        if cache.exists():
            size = tree_size(cache)
            if report.apply:
                remove(cache)
            report.act("cache", str(cache), size)
    apt = Path("/var/cache/apt/archives")
    if apt.exists():
        size = sum(p.stat().st_size for p in apt.glob("*.deb"))
        if size:
            if (
                report.apply
                and subprocess.run(["apt-get", "clean"], capture_output=True).returncode
            ):
                report.skipped.append({"path": str(apt), "reason": "apt ocupado"})
            else:
                report.act("apt", str(apt), size)
    if shutil.which("docker"):
        if report.apply:
            out = subprocess.run(
                ["docker", "builder", "prune", "-f"], capture_output=True, text=True
            )
            report.act(
                "docker-build-cache",
                "docker builder",
                0,
                output=out.stdout.strip().splitlines()[-1:] or [],
            )
        else:
            report.act("docker-build-cache", "docker builder", 0)
    running = running_executables()
    claude = HOME / ".local/share/claude/versions"
    if claude.is_dir():
        current = (HOME / ".local/bin/claude").resolve()
        versions = sorted(claude.iterdir(), key=lambda p: p.stat().st_mtime)
        keep = {current, versions[-1]} if versions else set()
        for version in versions:
            if version.resolve() in keep or str(version.resolve()) in running:
                continue
            size = version.stat().st_size
            if report.apply:
                version.unlink()
            report.act("claude-cli-old", str(version), size)
    for package in (HOME / ".codex/packages").glob("*"):
        releases = package / "releases"
        if not releases.is_dir():
            continue
        current = (package / "current").resolve()
        for release in releases.iterdir():
            if release.resolve() == current or any(exe.startswith(str(release)) for exe in running):
                continue
            size = tree_size(release)
            if report.apply:
                remove(release)
            report.act("codex-cli-old", str(release), size)


def rollbacks(report: Report) -> None:
    if not DEV_RUNTIME.is_dir():
        return

    # Age from the date in the name (rollback-…-YYYYMMDD[b]); the folder's time breaks ties.
    def age(path: Path) -> tuple[str, float]:
        found = re.findall(r"(20\d{6})", path.name)
        return (found[-1] if found else "", path.stat().st_mtime)

    copies = sorted(
        (p for p in DEV_RUNTIME.glob("rollback-*") if p.is_dir()), key=age, reverse=True
    )
    old = copies[KEEP_ROLLBACKS:]
    if not old:
        return
    for copy in old:
        # Checked before each copy: a backup may start, or the disk go away, during the run.
        problem = wd_problem()
        if problem:
            report.skipped.append({"path": str(copy), "reason": f"WD: {problem}"})
            continue
        archive(
            f"dev-{copy.name}",
            DEV_RUNTIME,
            [copy.name],
            WD / AUTO_ARCHIVE / "dev-rollbacks",
            report,
            kind="dev-rollback",
        )


def survey(report: Report) -> None:
    """Report-only: what a person decides about."""
    evidence = HOME / ".local/state/odyssey"
    if evidence.is_dir():
        now = time.time()
        old = [
            p
            for p in evidence.iterdir()
            if p.is_dir() and p.name != "sd-maintenance" and now - newest_mtime(p) > 14 * 86400
        ]
        report.candidates.append(
            {
                "kind": "evidence-older-14d",
                "count": len(old),
                "bytes": sum(tree_size(p) for p in old),
            }
        )
    projects = HOME / "projects"
    if projects.is_dir():
        report.candidates.append(
            {
                "kind": "worktrees",
                "count": sum(1 for p in projects.iterdir() if (p / ".git").is_file()),
            }
        )


def alert(message: str) -> None:
    if not NTFY.exists():
        return
    command = ["python3", str(NTFY), "--message", message]
    if os.geteuid() == 0:
        command = ["runuser", "-u", HOME.name, "--", *command]
    subprocess.run(
        command,
        cwd=NTFY_WORKTREE if NTFY_WORKTREE.is_dir() else None,
        capture_output=True,
        text=True,
    )


def save(report: Report) -> Path:
    runs = STATE / "runs"
    runs.mkdir(parents=True, exist_ok=True)
    path = (
        runs / f"{report.started.replace(':', '')[:17]}-{'apply' if report.apply else 'dry'}.json"
    )
    path.write_text(json.dumps(report.__dict__, ensure_ascii=False, indent=1))
    if os.geteuid() == 0:
        uid, gid = HOME.stat().st_uid, HOME.stat().st_gid
        for item in (STATE, runs, path, STATE / ".lock"):
            os.chown(item, uid, gid)
    return path


def gib(value: int) -> str:
    return f"{value / 1024**3:.2f} GiB"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    policy = sub.add_parser(
        "policy", help="periodic run (regenerable caches, DEV rollback retention, alerts)"
    )
    policy.add_argument("--apply", action="store_true")
    policy.add_argument(
        "--quiet-ok",
        action="store_true",
        help="no ntfy when the SD is under the thresholds and nothing failed",
    )
    manual = sub.add_parser(
        "archive", help="archive chosen trees to the WD with verification, then delete them"
    )
    manual.add_argument("--apply", action="store_true")
    manual.add_argument("--label", required=True, help="WD folder, e.g. Odyssey-archive-20261231")
    manual.add_argument("--name", required=True)
    manual.add_argument("--parent", required=True, type=Path)
    manual.add_argument("rels", nargs="+")
    args = parser.parse_args(argv)

    STATE.mkdir(parents=True, exist_ok=True)
    lock = open(STATE / ".lock", "w")  # noqa: SIM115 - held for the whole run
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("otra ejecución en curso", file=sys.stderr)
        return 75
    report = Report(apply=args.apply)
    report.sd_before = sd_usage()
    try:
        if args.command == "archive":
            problem = wd_problem()
            if problem:
                report.errors.append(f"WD: {problem}")
            else:
                archive(args.name, args.parent, args.rels, WD / args.label, report, kind="manual")
        else:
            regenerable(report)
            rollbacks(report)
            survey(report)
    except Exception as error:  # noqa: BLE001 - reported and alerted below
        report.errors.append(f"{type(error).__name__}: {error}")
    report.sd_after = sd_usage()
    path = save(report)
    freed = sum(a["bytes"] for a in report.actions)
    print(
        json.dumps(
            {
                "report": str(path),
                "apply": report.apply,
                "actions": len(report.actions),
                "bytes": freed,
                "skipped": report.skipped,
                "errors": report.errors,
                "sd_before": report.sd_before,
                "sd_after": report.sd_after,
            },
            ensure_ascii=False,
            indent=1,
        )
    )
    percent = report.sd_after["percent"]
    if args.command == "policy" and args.apply:
        level = (
            "🚧 BLOQUEADO"
            if report.errors or percent >= CRITICAL_PERCENT
            else "🟢 HITO"
            if percent >= WARN_PERCENT
            else "✅ TERMINADO"
        )
        if level != "✅ TERMINADO" or not args.quiet_ok:
            alert(
                f"{level} mantenimiento SD: {percent}% usado, {gib(report.sd_after['free'])} libres; "
                f"{len(report.actions)} acciones ({gib(freed)}); {len(report.skipped)} omitidas; "
                f"{len(report.errors)} errores. Informe: {path.name}"
            )
    return 1 if report.errors else 0


if __name__ == "__main__":
    sys.exit(main())
