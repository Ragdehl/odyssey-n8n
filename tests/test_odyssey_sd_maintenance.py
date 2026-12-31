"""SD maintenance (31/12/2026): synthetic trees only; no real disk, WD or service is touched."""

from __future__ import annotations

import importlib.util
import os
import sys
import tarfile
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "odyssey_sd_maintenance.py"


@pytest.fixture()
def sd(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("odyssey_sd_maintenance", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)  # dataclasses resolve their module
    spec.loader.exec_module(module)
    home = tmp_path / "home"
    (home / ".local/state/odyssey").mkdir(parents=True)
    monkeypatch.setattr(module, "HOME", home)
    monkeypatch.setattr(module, "STATE", home / ".local/state/odyssey/sd-maintenance")
    monkeypatch.setattr(module, "NTFY", home / "missing-ntfy.py")
    monkeypatch.setattr(module, "WD", tmp_path / "wd")
    monkeypatch.setattr(module, "DEV_RUNTIME", tmp_path / "runtime")
    monkeypatch.setattr(module, "wd_problem", lambda: None)
    monkeypatch.setattr(module, "wd_mounted", lambda: True)
    monkeypatch.setattr(module, "PROTECTED", (str(tmp_path / "prod") + "/",))
    return module, tmp_path


def _tree(root: Path, name: str, age_days: float = 3, files: int = 3) -> Path:
    base = root / name
    (base / "sub").mkdir(parents=True)
    for index in range(files):
        (base / "sub" / f"f{index}.txt").write_text(f"{name}-{index}\n" * 50)
    (base / "link").symlink_to("sub")
    old = time.time() - age_days * 86400
    for path in [base, *base.rglob("*")]:
        os.utime(path, (old, old), follow_symlinks=False)
    return base


def test_archive_dry_run_changes_nothing_and_apply_verifies_then_deletes(sd) -> None:
    module, tmp = sd
    source = _tree(tmp / "evidence", "closed-20261224")
    dry = module.Report(apply=False)
    assert module.archive(
        "closed", tmp / "evidence", ["closed-20261224"], tmp / "wd/A", dry, kind="manual"
    )
    assert source.exists() and not (tmp / "wd/A").exists()
    report = module.Report(apply=True)
    assert module.archive(
        "closed", tmp / "evidence", ["closed-20261224"], tmp / "wd/A", report, kind="manual"
    )
    assert not source.exists()
    tar = tmp / "wd/A/closed.tar"
    with tarfile.open(tar) as archive:
        names = archive.getnames()
    assert "closed-20261224/sub/f2.txt" in names and "closed-20261224/link" in names
    digest = (tmp / "wd/A/closed.tar.sha256").read_text().split()[0]
    assert digest == module._sha256(tar)
    manifest = (tmp / "wd/A/MANIFEST.tsv").read_text().splitlines()
    assert manifest[0].startswith("name\tparent") and manifest[1].split("\t")[6] == digest
    assert report.actions[0]["files"] == 4  # 3 files + the symlink
    # Idempotent: a second run finds nothing to do.
    again = module.Report(apply=True)
    assert module.archive(
        "closed", tmp / "evidence", ["closed-20261224"], tmp / "wd/A", again, kind="manual"
    )
    assert again.actions == [] and again.skipped[0]["reason"] == "ya no existe"


def test_active_work_protected_paths_and_a_mismatching_archive_keep_the_originals(sd) -> None:
    module, tmp = sd
    active = _tree(tmp / "evidence", "running", age_days=0.1)
    report = module.Report(apply=True)
    assert not module.archive(
        "running", tmp / "evidence", ["running"], tmp / "wd/A", report, kind="manual"
    )
    assert active.exists() and report.skipped[0]["reason"].startswith("modificado")
    prod = _tree(tmp / "prod", "vault")
    assert not module.archive("vault", tmp / "prod", ["vault"], tmp / "wd/A", report, kind="manual")
    assert prod.exists() and report.skipped[-1]["reason"] == "protegido"
    # An interrupted earlier run left an archive whose content differs: never delete then.
    other = _tree(tmp / "evidence", "other")
    (tmp / "wd/A").mkdir(parents=True)
    (tmp / "wd/A/other.tar").write_bytes(b"")
    with tarfile.open(tmp / "wd/A/other.tar", "w"):
        pass
    assert not module.archive(
        "other", tmp / "evidence", ["other"], tmp / "wd/A", report, kind="manual"
    )
    assert other.exists() and "no coincide" in report.errors[-1]


def test_rollback_retention_keeps_the_newest_three_and_archives_the_rest(sd) -> None:
    module, tmp = sd
    for day in range(1, 6):
        _tree(tmp / "runtime", f"rollback-dev-{day:08x}-2026122{day}", age_days=10 - day)
    report = module.Report(apply=True)
    module.rollbacks(report)
    left = sorted(p.name for p in (tmp / "runtime").iterdir())
    assert left == [
        "rollback-dev-00000003-20261223",
        "rollback-dev-00000004-20261224",
        "rollback-dev-00000005-20261225",
    ]
    archived = sorted(p.name for p in (tmp / "wd/Odyssey-archive-auto/dev-rollbacks").glob("*.tar"))
    assert archived == [
        "dev-rollback-dev-00000001-20261221.tar",
        "dev-rollback-dev-00000002-20261222.tar",
    ]


def test_without_a_safe_wd_rollbacks_stay_and_the_run_says_why(sd, monkeypatch) -> None:
    module, tmp = sd
    for day in range(1, 6):
        _tree(tmp / "runtime", f"rollback-{day}", age_days=10 - day)
    monkeypatch.setattr(module, "wd_problem", lambda: "backup en curso (odyssey-backup-wd.service)")
    report = module.Report(apply=True)
    module.rollbacks(report)
    assert len(list((tmp / "runtime").iterdir())) == 5
    assert len(report.skipped) == 2 and "backup en curso" in report.skipped[0]["reason"]


def test_old_cli_versions_go_but_the_current_and_running_ones_stay(sd, monkeypatch) -> None:
    module, tmp = sd
    versions = module.HOME / ".local/share/claude/versions"
    versions.mkdir(parents=True)
    for index, name in enumerate(["1.0.1", "1.0.2", "1.0.3", "1.0.4"]):
        (versions / name).write_bytes(b"x" * 10)
        os.utime(versions / name, (index, index))
    (module.HOME / ".local/bin").mkdir(parents=True)
    (module.HOME / ".local/bin/claude").symlink_to(versions / "1.0.3")
    monkeypatch.setattr(module, "running_executables", lambda: {str(versions / "1.0.1")})
    monkeypatch.setattr(module.shutil, "which", lambda _name: None)
    report = module.Report(apply=True)
    module.regenerable(report)
    assert sorted(p.name for p in versions.iterdir()) == ["1.0.1", "1.0.3", "1.0.4"]


def test_rollback_age_comes_from_its_name_and_backup_shm_files_are_not_activity(sd) -> None:
    module, tmp = sd
    # Folder times can lie (a copy made later of an older state); the name's date decides.
    for name, age in [
        ("rollback-a-20261231", 9),
        ("rollback-b-20261230", 1),
        ("rollback-c-20261229", 2),
        ("rollback-d-20261220", 0.5),
    ]:
        _tree(tmp / "runtime", name, age_days=age)
    shm = tmp / "runtime/rollback-d-20261220/sub/state.sqlite3-shm"
    shm.write_bytes(b"\0")  # what the nightly backup's SQLite snapshot leaves behind
    os.utime(tmp / "runtime/rollback-d-20261220", (time.time() - 5 * 86400,) * 2)
    for path in (tmp / "runtime/rollback-d-20261220").rglob("*"):
        if path.name != shm.name:
            os.utime(path, (time.time() - 5 * 86400,) * 2, follow_symlinks=False)
    report = module.Report(apply=True)
    module.rollbacks(report)
    assert sorted(p.name for p in (tmp / "runtime").iterdir()) == [
        "rollback-a-20261231",
        "rollback-b-20261230",
        "rollback-c-20261229",
    ]
    assert report.errors == []


def test_if_the_wd_goes_away_after_writing_the_original_is_kept(sd, monkeypatch) -> None:
    module, tmp = sd
    source = _tree(tmp / "evidence", "closed")
    monkeypatch.setattr(module, "wd_mounted", lambda: False)
    report = module.Report(apply=True)
    assert not module.archive(
        "closed", tmp / "evidence", ["closed"], tmp / "wd/A", report, kind="manual"
    )
    assert source.exists() and "ya no está montado" in report.errors[0]
