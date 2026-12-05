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
    properties: tuple[tuple[str, object], ...] = ()
    aliases: tuple[str, ...] = ()
    raw_markdown: str | None = None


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
APPROVED = frozenset(
    (
        "C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08", "C09",
        "C11", "R01", "R02", "R03", "X01", "X02", "X03",
    )
)
APPROVED_N = frozenset(f"N{i:02d}" for i in range(1, 32))
HOLDOUT_CASE_IDS = frozenset((
    "H01", "H02", "H03", "H04", "H05", "H06", "H07", "H08", "H09", "H10",
    "H11", "H12", "H13", "H14", "H15",
))
HOLDOUT_FIXTURE_ROOT = (
    Path.home() / ".local/state/odyssey/mvp-e2e-evidence/holdout-H01-H15-20261123"
)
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
    if case_id in APPROVED_N:
        def note(path, ident, name, kind, body="", properties=(), aliases=()):
            return FixtureNote(path, ident, name, kind, body, tuple(properties), tuple(aliases))

        alex = note("people/alex-test.md", "alex-test", "Alex Test", "person")
        cases = {
            "N01": (note("people/ines.md", "ines", "Inés", "person"),),
            "N02": (note("projects/nebula.md", "nebula", "Nébula", "project"),),
            "N03": (note("books/cuaderno-ambar.md", "cuaderno-ambar", "Cuaderno Ámbar", "book", properties=(("isbn", "9780000000142"),)),),
            "N04": (note("documents/acuerdo-lirio.md", "acuerdo-lirio", "Acuerdo Lirio", "document"),),
            "N05": (note("people/nadia.md", "nadia", "Nadia", "person"), note("projects/nebula.md", "nebula", "Nébula", "project")),
            "N06": (note("people/iris.md", "iris", "Iris", "person"), note("vehicles/patinete-amarillo.md", "patinete-amarillo", "patinete amarillo", "vehicle", properties=(("color", "amarillo"),))),
            "N07": (note("people/iris.md", "iris", "Iris", "person"), note("vehicles/patinete-amarillo.md", "patinete-amarillo", "patinete amarillo", "vehicle", properties=(("color", "amarillo"),))),
            "N08": (note("books/cuaderno-ambar.md", "cuaderno-ambar", "Cuaderno Ámbar", "book", "La autora es [[people/nadia|Nadia]].\n"), note("people/nadia.md", "nadia", "Nadia", "person"), note("projects/nebula.md", "nebula", "Nébula", "project")),
            "N09": (note("people/iris.md", "iris", "Iris", "person", "[[vehicles/patinete-amarillo|Patinete amarillo]] lo utiliza Iris.\n"), note("vehicles/patinete-amarillo.md", "patinete-amarillo", "patinete amarillo", "vehicle", properties=(("color", "amarillo"),)), note("projects/nebula.md", "nebula", "Nébula", "project")),
            "N10": (note("vehicles/patinete-amarillo.md", "patinete-amarillo", "patinete amarillo", "vehicle", properties=(("color", "amarillo"),)),),
            "N11": (note("documents/acuerdo-lirio.md", "acuerdo-lirio", "Acuerdo Lirio", "document"), note("people/ines.md", "ines", "Inés", "person"), note("places/estacion-azul.md", "estacion-azul", "Estación Azul", "place")),
            "N12": (note("projects/nebula.md", "nebula", "Nébula", "project"),),
            "N13": (note("documents/acuerdo-lirio.md", "acuerdo-lirio", "Acuerdo Lirio", "document", "Está en [[places/taller-sur|Taller Sur]].\n"), note("places/biblioteca-oeste.md", "biblioteca-oeste", "Biblioteca Oeste", "place"), note("places/taller-sur.md", "taller-sur", "Taller Sur", "place")),
            "N14": (note("people/iris.md", "iris", "Iris", "person", "[[vehicles/patinete-amarillo|Patinete amarillo]] es utilizado por Iris.\n"), note("vehicles/patinete-amarillo.md", "patinete-amarillo", "patinete amarillo", "vehicle", properties=(("color", "amarillo"),))),
            "N15": (note("people/ines-a.md", "ines-a", "Inés", "person"), note("people/ines-b.md", "ines-b", "Inés", "person"), note("documents/acuerdo-lirio.md", "acuerdo-lirio", "Acuerdo Lirio", "document")),
            "N16": (note("documents/informe-bruma.md", "informe-bruma", "informe Bruma", "document"), note("projects/prisma.md", "prisma-project", "Prisma", "project"), note("places/prisma.md", "prisma-place", "Prisma", "place")),
            "N17": (note("people/iris.md", "iris", "Iris", "person", "Utiliza [[vehicles/patinete-amarillo|patinete amarillo]].\n"), note("vehicles/patinete-amarillo.md", "patinete-amarillo", "patinete amarillo", "vehicle", properties=(("color", "amarillo"),))),
            "N18": (note("books/cuaderno-ambar.md", "cuaderno-ambar", "Cuaderno Ámbar", "book", aliases=("Le Carnet ambre",)), note("places/biblioteca-oeste.md", "biblioteca-oeste", "Biblioteca Oeste", "place", aliases=("Bibliothèque Ouest",))),
            "N19": (note("people/ines.md", "ines", "Inés", "person", "Inés trabaja en [[projects/nebula|Nébula]].\n"), note("projects/nebula.md", "nebula", "Nébula", "project")),
            "N20": (),
            "N21": (note("people/ines.md", "ines", "Inés", "person", properties=(("ciudad", "Albi"), ("profesion", "arquitecta"))), note("people/iris.md", "iris", "Iris", "person", properties=(("ciudad", "Castres"), ("profesion", "ingeniera"))), note("projects/nebula.md", "nebula", "Nébula", "project")),
            "N22": (note("books/cuaderno-ambar.md", "cuaderno-ambar", "Cuaderno Ámbar", "book", properties=(("paginas", 325), ("idioma", "francés"))), note("books/atlas-verde.md", "atlas-verde", "Atlas Verde", "book", properties=(("paginas", 120), ("idioma", "español"))), note("places/biblioteca-oeste.md", "biblioteca-oeste", "Biblioteca Oeste", "place")),
            "N23": (note("projects/nebula.md", "nebula", "Nébula", "project", properties=(("fase", "piloto"), ("prioridad", 4))), note("projects/aurora.md", "aurora", "Aurora", "project", properties=(("fase", "activo"), ("prioridad", 3)))),
            "N24": (note("documents/acuerdo-lirio.md", "acuerdo-lirio", "Acuerdo Lirio", "document", properties=(("estado", "archivado"),)),),
            "N25": (note("vehicles/coche-aurora.md", "coche-aurora", "coche Aurora", "vehicle", properties=(("color", "rojo"), ("plazas", 4), ("anio", 2020))),),
            "N26": (note("books/cuaderno-ambar.md", "cuaderno-ambar", "Cuaderno Ámbar", "book", properties=(("idioma", "francés"), ("paginas", 325))), note("books/atlas-verde.md", "atlas-verde", "Atlas Verde", "book", properties=(("idioma", "español"), ("paginas", 325))), note("books/relatos-luna.md", "relatos-luna", "Relatos Luna", "book", properties=(("idioma", "francés"), ("paginas", 120)))),
            "N27": (note("books/cuaderno-ambar.md", "cuaderno-ambar", "Cuaderno Ámbar", "book"),),
            "N28": (note("vehicles/bicicleta-cometa.md", "bicicleta-cometa", "bicicleta Cometa", "vehicle"),),
            "N29": (note("books/cuaderno-ambar.md", "cuaderno-ambar", "Cuaderno Ámbar", "book"), note("places/biblioteca-oeste.md", "biblioteca-oeste", "Biblioteca Oeste", "place")),
            "N30": (note("documents/acuerdo-lirio.md", "acuerdo-lirio", "Acuerdo Lirio", "document"), note("people/ines.md", "ines", "Inés", "person")),
            "N31": (note("places/biblioteca-oeste.md", "biblioteca-oeste", "Biblioteca Oeste", "place"),),
        }
        return (alex, *cases[case_id])
    # Holdout baselines include factual context and backlinks that the compact frozen
    # semantic inputs intentionally omit. Read their archived synthetic starting notes intact.
    if case_id in HOLDOUT_CASE_IDS:
        source = HOLDOUT_FIXTURE_ROOT / case_id / "initial-vault"
        if not source.is_dir():
            raise ValueError(f"Approved synthetic holdout fixture is unavailable: {case_id}")
        repository = VaultRepository(source)
        schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
        result = []
        for path in repository.list_markdown_paths():
            raw = repository.read_text(path)
            note = parse_note(raw)
            validate_note(note, schema)
            note_type = note.metadata["type"]
            definition = next(
                (row for row in schema["types"] if row["id"] == note_type), None
            )
            property_names = {
                row["id"] for row in (definition or {}).get("properties", ())
            }
            properties = tuple(
                (key, note.metadata[key]) for key in sorted(property_names)
                if key in note.metadata
            )
            result.append(FixtureNote(
                path, note.metadata["id"], note.metadata["name"], note_type,
                note.content, properties, tuple(note.metadata.get("aliases", ())), raw,
            ))
        return tuple(result)
    if case_id not in APPROVED:
        raise ValueError(f"Case has no approved independent fixture: {case_id}")
    notes = list(BASE_NOTES)
    if case_id == "C02":
        notes.append(FixtureNote("people/guille.md", "guille", "Guille", "person", "Vive en Bilbao.\n"))
    if case_id == "C05":
        notes = [
            FixtureNote(
                note.path,
                note.note_id,
                note.name,
                note.note_type,
                note.content.replace("Sara es mi mujer.", "[[people/sara|Sara]] es mi mujer."),
                note.properties,
                note.aliases,
            )
            if note.note_id == "alex-test"
            else note
            for note in notes
        ]
    if case_id == "X01":
        notes.extend(
            (
                FixtureNote("people/guille-a.md", "guille-a", "Guillermo A", "person", "", aliases=("Guille",)),
                FixtureNote("people/guille-b.md", "guille-b", "Guillermo B", "person", "", aliases=("Guille",)),
            )
        )
    if case_id == "R03":
        day = FixtureNote(
            "calendar/days/2026-11-13.md",
            "date:2026-11-13",
            "13 noviembre 2026",
            "calendar_day",
            "[[people/alex-test|Alex Test]] conoció a [[Guille]].\n",
            (("date", "2026-11-13"),),
        )
        notes.append(day)
        notes.append(FixtureNote("people/guille.md", "guille", "Guille", "person", "[[calendar/days/2026-11-13|13 noviembre 2026]]\n"))
        for path in ("projects/faro.md", "documents/contrato.md", "books/libro-azul.md",
                     "places/parque-norte.md", "vehicles/bicicleta-roja.md",
                     "calendar/days/2026-11-14.md"):
            existing = next(item for item in notes if item.path == path)
            link = "[[calendar/days/2026-11-13|13 noviembre 2026]]"
            notes[notes.index(existing)] = FixtureNote(
                existing.path,
                existing.note_id,
                existing.name,
                existing.note_type,
                existing.content.rstrip() + "\n" + link + "\n",
                existing.properties,
                existing.aliases,
            )
    if case_id == "R01":
        # A real inbound backlink is needed to verify retrieval of related
        # notes, not merely an empty backlinks response. Fixture data only.
        source = next(note for note in notes if note.note_id == "faro")
        notes[notes.index(source)] = FixtureNote(
            source.path, source.note_id, source.name, source.note_type,
            source.content.rstrip() + "\n[[books/libro-azul|Libro azul]]\n",
            source.properties, source.aliases,
        )
    # X02's fixture explicitly removes the reliable relationship fact.
    if case_id == "X02":
        notes = [
            FixtureNote(
                note.path,
                note.note_id,
                note.name,
                note.note_type,
                "Vivo en Toulouse.\n",
                note.properties,
                note.aliases,
            )
            if note.note_id == "alex-test"
            else note
            for note in notes
        ]
    return tuple(notes)


def _markdown(note: FixtureNote, schema: dict) -> str:
    if note.raw_markdown is not None:
        parsed = parse_note(note.raw_markdown)
        validate_note(parsed, schema)
        return note.raw_markdown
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
        "aliases": list(note.aliases),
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
        required_absent = set(ABSENT_ALWAYS)
        if case_id in {"C02", "R03"}:
            required_absent.discard("Guille")
        if any(name in {note.name for note in notes} for name in required_absent):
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
    from experiments.semantic_reference_lab.nova_v34_sequential_properties import CASE_IDS

    parser.add_argument(
        "case", choices=sorted(APPROVED | APPROVED_N | HOLDOUT_CASE_IDS | set(CASE_IDS))
    )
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
