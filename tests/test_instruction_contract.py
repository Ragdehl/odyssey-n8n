"""Ensure current Odyssey instructions and isolated NoteSchema remain coherent."""

from __future__ import annotations

import json
from pathlib import Path

from scripts.check_instruction_contract import validate

ROOT = Path(__file__).resolve().parents[1]


def test_current_instruction_contract_has_no_detected_contradictions() -> None:
    assert validate() == []


def test_production_and_test_type_registries_are_separate() -> None:
    product = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    synthetic = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    assert {note_type["id"] for note_type in product["types"]} == {
        "person",
        "project",
        "document",
        "calendar_day",
    }
    assert {note_type["id"] for note_type in synthetic["types"]} == {
        "person",
        "project",
        "document",
        "calendar_day",
        "place",
        "vehicle",
        "book",
    }
    assert (
        next(note_type for note_type in product["types"] if note_type["id"] == "calendar_day")[
            "managed_by"
        ]
        == "calendar"
    )
