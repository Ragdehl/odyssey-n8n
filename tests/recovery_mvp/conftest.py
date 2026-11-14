from __future__ import annotations

import json
import subprocess
from collections.abc import Sequence
from pathlib import Path

import pytest

from odyssey_core.context import ContextIndex
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.notes import Note, serialize_note
from odyssey_core.storage import VaultRepository

ROOT = Path(__file__).resolve().parents[2]


class _FixtureEmbedder:
    model_name = "tests/recovery-fixture"
    model_version = "1"

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return [[1.0, 0.0] for _ in texts]

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        return self.embed_documents(texts)


@pytest.fixture
def recovery_fixture(tmp_path: Path) -> dict[str, object]:
    """Create a clean, disposable Git vault with one canonical, schema-valid note."""
    vault = tmp_path / "vault"
    note_path = vault / "vehicles" / "bicycle.md"
    note_path.parent.mkdir(parents=True)
    note_path.write_text(
        serialize_note(
            Note(
                {
                    "id": "bicycle",
                    "name": "Bicycle",
                    "type": "vehicle",
                    "created_at": "2026-11-14T00:00:00Z",
                    "updated_at": "2026-11-14T00:00:00Z",
                    "created_by": {"human": None, "app": "recovery-fixture"},
                    "updated_by": {"human": None, "app": "recovery-fixture"},
                    "revision": 1,
                    "schema_version": 3,
                    "aliases": [],
                    "tags": [],
                },
                "A bicycle has two wheels.\n",
            )
        ),
        encoding="utf-8",
    )
    subprocess.run(["git", "init", "--quiet", str(vault)], check=True)
    subprocess.run(
        [
            "git",
            "-C",
            str(vault),
            "-c",
            "user.name=Recovery Fixture",
            "-c",
            "user.email=recovery-fixture@example.invalid",
            "add",
            ".",
        ],
        check=True,
    )
    subprocess.run(
        [
            "git",
            "-C",
            str(vault),
            "-c",
            "user.name=Recovery Fixture",
            "-c",
            "user.email=recovery-fixture@example.invalid",
            "commit",
            "--quiet",
            "-m",
            "synthetic baseline",
        ],
        check=True,
    )
    schema = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(repository, schema, _FixtureEmbedder())
    return {
        "vault": vault,
        "note_path": note_path,
        "schema": schema,
        "notes": NotesQueryService(repository, schema, index),
        "expected_existing": "A bicycle has two wheels.",
        "missing_query": "A subject deliberately absent from this fixture",
    }
