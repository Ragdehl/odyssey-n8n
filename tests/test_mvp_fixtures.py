"""Offline tests for canonical synthetic MVP baselines, never personal notes."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from odyssey_core.notes import parse_note, validate_note
from scripts import odyssey_mvp_fixtures as fixtures


def _test_vault(tmp_path: Path) -> Path:
    return tmp_path / "mvp-e2e-synthetic-vault"


def test_c09_prepares_every_baseline_note_before_product_run(tmp_path: Path) -> None:
    vault = _test_vault(tmp_path)
    baseline = fixtures.prepare("C09", vault, tmp_path / "archives")
    assert baseline["note_count"] == 9
    assert baseline["case"] == "C09"
    schema = json.loads(fixtures.SCHEMA_PATH.read_text(encoding="utf-8"))
    for path in baseline["note_paths"]:
        validate_note(parse_note((vault / path).read_text(encoding="utf-8")), schema)
    red = parse_note((vault / "vehicles/bicicleta-roja.md").read_text(encoding="utf-8"))
    assert red.metadata["name"] == "Bicicleta roja"
    assert red.metadata["type"] == "vehicle"
    assert "Tiene dos ruedas" in red.content
    assert not (vault / "vehicles/bicicleta-azul.md").exists()
    assert not (vault / "people/guille.md").exists()
    assert (vault / "books/libro-azul.md").is_file()
    assert (vault / "calendar/days/2026-11-14.md").is_file()
    result = subprocess.run(
        ["git", "-C", str(vault), "status", "--porcelain"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout == ""
    assert len(baseline["baseline_commit"]) == 40


def test_new_case_replaces_mutated_fixture_and_saves_old_for_diagnosis(tmp_path: Path) -> None:
    vault = _test_vault(tmp_path)
    archives = tmp_path / "archives"
    fixtures.prepare("C09", vault, archives)
    (vault / "unexpected-after-product.md").write_text("synthetic write", encoding="utf-8")
    baseline = fixtures.prepare("R01", vault, archives)
    assert baseline["case"] == "R01"
    assert not (vault / "unexpected-after-product.md").exists()
    assert len(list(archives.iterdir())) == 1
    assert (next(iter(archives.iterdir())) / "unexpected-after-product.md").exists()
    assert (vault / "books/libro-azul.md").is_file()


def test_x02_removes_relationship_evidence_before_test(tmp_path: Path) -> None:
    vault = _test_vault(tmp_path)
    fixtures.prepare("X02", vault, tmp_path / "archives")
    alex = parse_note((vault / "people/alex-test.md").read_text(encoding="utf-8"))
    assert "Sara es mi mujer" not in alex.content
    assert "Vivo en Toulouse" in alex.content
    assert (vault / "people/sara.md").exists()


def test_fixture_builder_refuses_unowned_and_unapproved_state(tmp_path: Path) -> None:
    vault = _test_vault(tmp_path)
    vault.mkdir()
    (vault / "private-note.md").write_text("Do not touch", encoding="utf-8")
    with pytest.raises(ValueError, match="without synthetic sentinel"):
        fixtures.prepare("C09", vault, tmp_path / "archives")
    assert (vault / "private-note.md").read_text(encoding="utf-8") == "Do not touch"
    with pytest.raises(ValueError, match="no approved independent fixture"):
        fixtures.prepare("Z99", _test_vault(tmp_path), tmp_path / "archives")


def test_r01_baseline_contains_a_real_incoming_book_link(tmp_path: Path) -> None:
    vault = _test_vault(tmp_path)
    receipt = fixtures.prepare("R01", vault, tmp_path / "archives")
    assert receipt["note_count"] == 9
    source = parse_note((vault / "projects/faro.md").read_text(encoding="utf-8"))
    book = parse_note((vault / "books/libro-azul.md").read_text(encoding="utf-8"))
    assert "[[books/libro-azul|Libro azul]]" in source.content
    assert book.content == "El libro tiene 200 páginas.\n"
    assert not (vault / "people/guille.md").exists()


def test_all_frozen_write_integration_cases_have_clean_synthetic_baselines(
    tmp_path: Path,
) -> None:
    """Prepare all paired 41 WRITE baselines through the existing fixture command."""
    from experiments.semantic_reference_lab.nova_v34_sequential_properties import CASE_IDS

    vault = _test_vault(tmp_path)
    archives = tmp_path / "archives"
    schema = json.loads(fixtures.SCHEMA_PATH.read_text(encoding="utf-8"))
    assert len(CASE_IDS) == 41
    for case_id in CASE_IDS:
        receipt = fixtures.prepare(case_id, vault, archives)
        assert receipt["case"] == case_id
        assert receipt["note_count"] == len(receipt["note_paths"])
        for relative_path in receipt["note_paths"]:
            note = parse_note((vault / relative_path).read_text(encoding="utf-8"))
            validate_note(note, schema)
        status = subprocess.run(
            ["git", "-C", str(vault), "status", "--porcelain"],
            capture_output=True, text=True, check=True,
        )
        assert status.stdout == ""
        if case_id in fixtures.HOLDOUT_CASE_IDS:
            source = fixtures.HOLDOUT_FIXTURE_ROOT / case_id / "initial-vault"
            for relative_path in receipt["note_paths"]:
                assert (vault / relative_path).read_bytes() == (
                    source / relative_path
                ).read_bytes()


@pytest.mark.parametrize("case_id", ["H07", "H13"])
def test_original45_read_holdouts_have_clean_synthetic_baselines(
    tmp_path: Path, case_id: str,
) -> None:
    vault = _test_vault(tmp_path)
    receipt = fixtures.prepare(case_id, vault, tmp_path / "archives")
    schema = json.loads(fixtures.SCHEMA_PATH.read_text(encoding="utf-8"))
    source = fixtures.HOLDOUT_FIXTURE_ROOT / case_id / "initial-vault"
    assert receipt["case"] == case_id
    assert receipt["note_count"] == len(receipt["note_paths"])
    for relative_path in receipt["note_paths"]:
        raw = (vault / relative_path).read_bytes()
        assert raw == (source / relative_path).read_bytes()
        validate_note(parse_note(raw.decode("utf-8")), schema)
    status = subprocess.run(
        ["git", "-C", str(vault), "status", "--porcelain"],
        capture_output=True, text=True, check=True,
    )
    assert status.stdout == ""
