#!/usr/bin/env python3
"""Prepare a clean, versioned, synthetic E2E vault before every approved test.

This is test data, not Odyssey semantic application logic. The case manifest is
an explicit set of preconditions from the user-reviewed MVP test matrix.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from odyssey_core.notes import Note, parse_note, serialize_note, validate_note
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_PATH = ROOT / "tests/fixtures/odyssey-test-note-schema.json"
SENTINEL = ".odyssey-mvp-synthetic-fixture.json"
BASE_TIME = "2026-11-14T11:00:00+01:00"


@dataclass(frozen=True)
class FixtureNote:
    path: str
    note_id: str
    name: str
    note_type: str
    content: str
    properties: tuple[tuple[str, str], ...] = ()


# The descriptions and initial facts below are test inputs, NEVER code routes
# based on user messages, note types, keywords or subject order.
BASE_NOTES = (
    FixtureNote(
        "people/alex-test.md",
        "alex-test",
        "Alex Test",
        "person",
        "Vivo en Toulouse.\nSara es mi mujer.\n",
    ),
    FixtureNote("people/sara.md", "sara", "Sara", "person", "Sara trabaja en una biblioteca.\n"),
    FixtureNote("people/ana.md", "ana", "Ana", "person", "Ana toca el piano.\n"),
    FixtureNote(
        "projects/faro.md", "faro", "Proyecto Faro", "project", "Crear una guía de senderos.\n"
    ),
    FixtureNote(
        "documents/contrato.md",
        "contrato",
        "Contrato de prueba",
        "document",
        "El contrato se firmó el lunes.\n",
    ),
    FixtureNote(
        "books/libro-azul.md", "libro-azul", "Libro azul", "book", "El libro tiene 200 páginas.\n"
    ),
    FixtureNote(
        "places/parque-norte.md",
        "parque-norte",
        "Parque Norte",
        "place",
        "El parque abre al amanecer.\n",
    ),
    FixtureNote(
        "vehicles/bicicleta-roja.md",
        "bicycle-red",
        "Bicicleta roja",
        "vehicle",
        "Tiene dos ruedas.\n",
    ),
    FixtureNote(
        "calendar/days/2026-11-14.md",
        "date:2026-11-14",
        "14 noviembre 2026",
        "calendar_day",
        "He desayunado a las 8.\n",
        (("date", "2026-11-14"),),
    ),
)
APPROVED = frozenset(("C09", "R02", "C08", "R01", "C06", "C07", "C03", "X02"))
ABSENT_ALWAYS = frozenset(("Guille", "Bicicleta azul", "Zafiro imposible 2026", "Marta"))


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    )
    return result.stdout.strip()


def fixture_notes(case_id: str) -> tuple[FixtureNote, ...]:
    if case_id not in APPROVED:
        raise ValueError(f"Case has no approved independent fixture: {case_id}")
    # X02's fixture explicitly removes the reliable relationship fact.
    if case_id == "X02":
        return tuple(
            FixtureNote(
                note.path,
                note.note_id,
                note.name,
                note.note_type,
                "Vivo en Toulouse.\n",
                note.properties,
            )
            if note.note_id == "alex-test"
            else note
            for note in BASE_NOTES
        )
    return BASE_NOTES


def _markdown(note: FixtureNote, schema: dict) -> str:
    meta = {
        "id": note.note_id,
        "name": note.name,
        "type": note.note_type,
        "created_at": BASE_TIME,
        "updated_at": BASE_TIME,
        "created_by": {"human": None, "app": "mvp-synthetic-fixture"},
        "updated_by": {"human": None, "app": "mvp-synthetic-fixture"},
        "revision": 1,
        "schema_version": schema["schema_version"],
        "aliases": [],
        "tags": [],
        **dict(note.properties),
    }
    result = Note(meta, note.content)
    validate_note(result, schema)
    serialized = serialize_note(result)
    validate_note(parse_note(serialized), schema)
    return serialized


def prepare(case_id: str, vault: Path, archives: Path) -> dict:
    """Replace only the sentinel-owned synthetic vault with an isolated Git baseline."""
    vault = vault.resolve(strict=False)
    archives = archives.resolve(strict=False)
    if not vault.name == "mvp-e2e-synthetic-vault":
        raise ValueError("Refusing to touch an unexpected vault path")
    if vault.is_symlink():
        raise ValueError("Refusing a symlink for synthetic vault")
    notes = fixture_notes(case_id)
    schema_bytes = SCHEMA_PATH.read_bytes()
    schema = json.loads(schema_bytes)
    if vault.exists():
        if not vault.is_dir():
            raise ValueError("Synthetic vault is not a directory")
        if any(vault.iterdir()) and not (vault / SENTINEL).is_file():
            raise ValueError("Refusing to replace a nonempty vault without synthetic sentinel")
    vault.parent.mkdir(parents=True, exist_ok=True)
    archives.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="mvp-fixture-stage-", dir=vault.parent) as stage_dir:
        stage = Path(stage_dir)
        for note in notes:
            dest = stage / note.path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(_markdown(note, schema), encoding="utf-8")
        repository = VaultRepository(stage)
        paths = repository.list_markdown_paths()
        if set(paths) != {note.path for note in notes}:
            raise AssertionError("Synthetic fixture paths differ from manifest")
        for path in paths:
            validate_note(parse_note(repository.read_text(path)), schema)
        if any(name in {note.name for note in notes} for name in ABSENT_ALWAYS):
            raise AssertionError("Fixture contains a note that must begin absent")
        signature = {
            "schema": 1,
            "case": case_id,
            "synthetic": True,
            "schema_sha256": hashlib.sha256(schema_bytes).hexdigest(),
            "note_count": len(paths),
            "note_paths": sorted(paths),
            "clock_expected": "2026-11-14T12:00:00+01:00",
        }
        (stage / SENTINEL).write_text(
            json.dumps(signature, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        _git(stage, "init", "--quiet")
        _git(
            stage,
            "-c",
            "user.name=Odyssey synthetic fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "add",
            ".",
        )
        _git(
            stage,
            "-c",
            "user.name=Odyssey synthetic fixture",
            "-c",
            "user.email=fixture@example.invalid",
            "commit",
            "--quiet",
            "-m",
            f"synthetic baseline {case_id}",
        )
        signature["baseline_commit"] = _git(stage, "rev-parse", "HEAD")
        if _git(stage, "status", "--porcelain"):
            raise AssertionError("Generated vault baseline is dirty")
        previous = None
        if vault.exists():
            if any(vault.iterdir()):
                previous = archives / f"previous-{case_id}-{signature['baseline_commit'][:8]}"
                suffix = 0
                while previous.exists():
                    suffix += 1
                    previous = (
                        archives / f"previous-{case_id}-{signature['baseline_commit'][:8]}-{suffix}"
                    )
                vault.rename(previous)
            else:
                vault.rmdir()
        try:
            # TemporaryDirectory cleans only the vacated staging directory.
            stage.rename(vault)
        except Exception:
            if previous is not None and previous.exists() and not vault.exists():
                previous.rename(vault)
            raise
    return signature


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=sorted(APPROVED))
    parser.add_argument(
        "--vault", type=Path, default=Path.home() / ".local/state/odyssey/mvp-e2e-synthetic-vault"
    )
    parser.add_argument(
        "--archives",
        type=Path,
        default=Path.home() / ".local/state/odyssey/mvp-e2e-evidence/vault-archives",
    )
    args = parser.parse_args()
    print(json.dumps(prepare(args.case, args.vault, args.archives), ensure_ascii=False))
