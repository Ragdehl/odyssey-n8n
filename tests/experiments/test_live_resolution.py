"""Offline checks for the isolated live resolver runner; no provider is invoked."""
import json
from pathlib import Path

import pytest

from experiments.semantic_reference_lab import live_resolution as runner


def test_frozen_v4_and_original_case_inputs_are_complete_and_unchanged():
    v4, cases = runner.read_frozen()
    assert set(v4) == set(cases)
    assert len(v4) == 45
    assert all(row["outcome"] == "json_response" for row in v4.values())
    assert all(isinstance(row["parsed_json"].get("references"), list) for row in v4.values())


def test_n_fixture_baseline_is_built_in_temp_and_fingerprinted(tmp_path):
    schema = json.loads((runner.ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())
    manifest = runner._baseline("N01", tmp_path, schema)
    assert manifest["source"].endswith("fixture_notes + _markdown")
    assert len(manifest["notes"]) == 2
    assert manifest["fingerprint"]
    assert not list(tmp_path.glob("*.sqlite"))


def test_h_fixture_source_is_required_and_never_synthesized(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "H_SOURCE", tmp_path / "missing")
    schema = json.loads((runner.ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())
    with pytest.raises(FileNotFoundError, match="authoritative initial fixture unavailable"):
        runner._baseline("H01", tmp_path / "vault", schema)


def test_v4_reference_adapter_does_not_authorize_writes():
    source = (runner.ROOT / "experiments/semantic_reference_lab/resolution_adapter.py").read_text()
    assert "write_authorized: bool = False" in source
