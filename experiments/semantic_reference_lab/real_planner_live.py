"""One original case through the real planner, with synthetic fixtures and native provider limits."""
from __future__ import annotations

import sys
import json
import os
import hashlib
import shutil
import tempfile
from pathlib import Path

from experiments.semantic_reference_lab.global_stages_live import (
    FIXED_TIME, TEST_SCHEMA, _original_atlas_fixture, _original_cases, _save,
)
from odyssey_core.context import ContextIndex
from odyssey_core.write_pipeline import SequentialWritePlanner, _trace_json
from odyssey_runtime.write_stages import GuardedWriteStageAdapters


def main(case_id: str, manifest_path: str | None = None, output_dir: str | None = None) -> None:
    base = Path("docs/experiments/results/global-stages-live-multiunit-20261130")
    fixture_rows = None
    if manifest_path is not None or case_id.startswith("X"):
        from scripts.odyssey_mvp_fixtures import FixtureNote
        manifest = json.loads((Path(manifest_path) if manifest_path is not None else base / "phase7-challenge-inputs-20261203.json").read_text())
        case = {"message": next(row["message"] for row in manifest["cases"] if row["case_id"] == case_id),
                "schema": manifest["schema"]}
        fixture_rows = [FixtureNote(**r) for r in manifest["synthetic_notes"]]
    elif case_id in {"M01", "M02", "M03", "C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08"}:
        # Reuse the already approved collection fixture and message.
        from scripts.odyssey_mvp_fixtures import FixtureNote
        prior = json.loads((base / "atlas-combined-personal-regression-v2-20261203" / f"{case_id}.json").read_text())
        case = {"message": prior["message"], "schema": json.loads(TEST_SCHEMA.read_text())}
        fixture = "M01" if case_id == "M01" else "C04"
        fixture_rows = [FixtureNote(**r) for r in json.loads(
            (base / "collection-cardinality-preparation-20261202" / f"{fixture}.json").read_text())["synthetic_notes"]]
    else:
        case = _original_cases({case_id})[case_id]
    schema = case["schema"]
    if manifest_path is None and not case_id.startswith("X"):
        schema = json.loads(TEST_SCHEMA.with_name("odyssey-test-note-schema-state-clarified.json").read_text())
    target = (Path(output_dir) if output_dir is not None else base / "real-planner-phase7-final-regression-20261204") / f"{case_id}.json"
    if target.exists():
        raise SystemExit(f"Evidence already exists: {target}")
    result = {"case_id": case_id, "message": case["message"], "reference_time": FIXED_TIME,
              "scope": "real planner with synthetic fixture, no physical Writer", "outcome": "started"}
    _save(target, result)
    try:
        temporary, repo, index, embedder, actor, self_binding, manifest = _original_atlas_fixture(case_id, schema, fixture_rows)
        with temporary:
            result["fixture"] = manifest
            def capture(trace):
                result["adapter_trace"] = _trace_json(trace)
                _save(target, result)
            context_index = ContextIndex(Path(temporary.name) / "context.sqlite3")
            context_index.rebuild(repo, schema, embedder)
            adapter = GuardedWriteStageAdapters(schema=schema, repository=repo, semantic_index=index,
                context_index=context_index,
                embedder=embedder, actor=actor, self_binding_repository=self_binding, persist_diagnostic_trace=capture)
            planner = SequentialWritePlanner(adapter, schema=schema, reference_time=FIXED_TIME)
            try:
                plan = planner.plan(case["message"])
                result.update(plan=_trace_json(plan), outcome="planned")
            finally:
                result["planner_trace"] = _trace_json(planner.last_diagnostic_trace)
                result["adapter_trace"] = _trace_json(adapter.diagnostic_trace)
    except Exception as error:
        result.update(outcome="error", error_type=type(error).__name__, error=str(error))
        raise
    finally:
        _save(target, result)
        print(case_id, result["outcome"], target, flush=True)


def run_backend(case_id: str, manifest_path: str | None, output_dir: str, prepare_only: bool = False) -> None:
    """Use the canonical product RuntimeComposition with one frozen synthetic fixture."""
    from scripts import odyssey_mvp_fixtures as fixtures
    from odyssey_core.identity_boundary import SelfBindingRepository
    from odyssey_core.identity_boundary import AuthenticatedActorContext
    from odyssey_runtime.composition import MAIN_CONVERSATION_ID, build_runtime_from_environment

    base = Path("docs/experiments/results/global-stages-live-multiunit-20261130")
    fixture_rows = None
    if manifest_path is not None or case_id.startswith("X"):
        challenge = json.loads((Path(manifest_path) if manifest_path is not None else
                                base / "phase7-challenge-inputs-20261203.json").read_text())
        case_row = next(row for row in challenge["cases"] if row["case_id"] == case_id)
        case = {"message": case_row.get("message", case_row.get("text")), "schema": challenge["schema"]}
        fixture_rows = [fixtures.FixtureNote(**row) for row in challenge["synthetic_notes"]]
    elif case_id in {"M01", "M02", "M03", "C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08"}:
        prior = json.loads((base / "atlas-combined-personal-regression-v2-20261203" / f"{case_id}.json").read_text())
        case = {"message": prior["message"], "schema": json.loads(TEST_SCHEMA.read_text())}
        fixture_name = "M01" if case_id == "M01" else "C04"
        fixture_path = base / "collection-cardinality-preparation-20261202" / f"{fixture_name}.json"
        fixture_rows = [fixtures.FixtureNote(**row) for row in json.loads(fixture_path.read_text())["synthetic_notes"]]
    else:
        case = _original_cases({case_id})[case_id]
    schema = case["schema"]
    if manifest_path is None and not case_id.startswith("X"):
        schema = json.loads(TEST_SCHEMA.with_name("odyssey-test-note-schema-state-clarified.json").read_text())
    holdout_fixture_copy = None
    if fixture_rows is None and case_id in fixtures.HOLDOUT_CASE_IDS:
        source = fixtures.HOLDOUT_FIXTURE_ROOT / case_id / "initial-vault"
        holdout_fixture_copy = tempfile.TemporaryDirectory(prefix=f"odyssey-holdout-{case_id}-")
        copied_root = Path(holdout_fixture_copy.name) / case_id / "initial-vault"
        shutil.copytree(source, copied_root)
        original_fixture_root = fixtures.HOLDOUT_FIXTURE_ROOT
        fixtures.HOLDOUT_FIXTURE_ROOT = Path(holdout_fixture_copy.name)
        try:
            fixture_rows = list(fixtures.fixture_notes(case_id))
        finally:
            fixtures.HOLDOUT_FIXTURE_ROOT = original_fixture_root
    elif fixture_rows is None:
        fixture_rows = list(fixtures.fixture_notes(case_id))

    output_root = Path(output_dir).resolve()
    case_root = output_root / "backend-runtime" / case_id
    if case_root.exists():
        raise SystemExit(f"Evidence already exists: {case_root}")
    case_root.mkdir(parents=True)
    vault = case_root / "vault"
    vault.mkdir()
    for row in fixture_rows:
        target = vault / row.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(fixtures._markdown(row, schema), encoding="utf-8")
    fixtures._git(vault, "init", "--quiet")
    fixtures._git(vault, "-c", "user.name=Odyssey synthetic fixture", "-c",
                   "user.email=fixture@example.invalid", "add", ".")
    fixtures._git(vault, "-c", "user.name=Odyssey synthetic fixture", "-c",
                   "user.email=fixture@example.invalid", "commit", "--quiet",
                   "-m", f"synthetic baseline {case_id}")
    schema_path = case_root / "note-schema.json"
    schema_path.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    runtime_root, state_root, pending_root = case_root / "runtime", case_root / "state", case_root / "pending"
    for item in (runtime_root, state_root, pending_root):
        item.mkdir()
    actor = AuthenticatedActorContext("00000000-0000-4000-8000-000000000001")
    actor_note = next((row.note_id for row in fixture_rows if row.note_id == "alex-test"), None)
    if actor_note is not None:
        SelfBindingRepository(state_root, fixtures.VaultRepository(vault), schema).bind(actor.stable_user_id, actor_note)
    expected_ids = sorted(row.note_id for row in fixture_rows)
    prior_path = Path("docs/experiments/results/global-backend-certification-20261205/provider-approved-first-pass") / f"{case_id}.json"
    if prior_path.exists():
        prior_ids = sorted(json.loads(prior_path.read_text())["fixture"]["note_ids"])
    elif manifest_path is not None and challenge.get("expected_fixture_note_ids") is not None:
        prior_ids = sorted(challenge["expected_fixture_note_ids"])
    else:
        raise RuntimeError(f"missing_frozen_fixture_ids:{case_id}")
    if expected_ids != prior_ids:
        raise RuntimeError(f"synthetic_fixture_mismatch:{case_id}")
    request_id = f"backend-{case_id.lower()}"
    record = {"case_id": case_id, "message": case["message"], "scope": "canonical RuntimeComposition.execute_product; synthetic isolated vault; live provider", "request_id": request_id, "fixture_note_ids": expected_ids, "fixture_paths": sorted(row.path for row in fixture_rows), "outcome": "fixture_ready"}
    target = case_root / "evidence.json"
    _save(target, record)

    # All runtime-owned mutable roots are case-local and the synthetic clock is explicit.
    for name, value in {
        "ODYSSEY_VAULT_ROOT": str(vault), "ODYSSEY_RUNTIME_ROOT": str(runtime_root),
        "ODYSSEY_STATE_ROOT": str(state_root), "ODYSSEY_PENDING_ROOT": str(pending_root),
        "ODYSSEY_SCHEMA_PATH": str(schema_path), "ODYSSEY_SYNTHETIC_WRITE_PIPELINE": "1",
        "ODYSSEY_TEST_CLOCK_NOW": "2026-11-14T12:00:00+01:00", "TZ": "Europe/Paris",
        "ODYSSEY_ACTOR": actor.stable_user_id,
    }.items():
        os.environ[name] = value
    mutable_roots = [Path(os.environ[name]).resolve() for name in
                     ("ODYSSEY_VAULT_ROOT", "ODYSSEY_RUNTIME_ROOT", "ODYSSEY_STATE_ROOT", "ODYSSEY_PENDING_ROOT")]
    if any(not item.is_relative_to(case_root) for item in mutable_roots):
        raise RuntimeError("runtime_root_escaped_case_fixture")
    try:
        runtime = build_runtime_from_environment()
    except Exception as error:
        _save(target, {**record, "outcome": "runtime_build_error",
                       "error_type": type(error).__name__, "error": str(error)})
        print(case_id, "runtime_build_error", type(error).__name__, target, flush=True)
        return
    if prepare_only:
        record.update(outcome="isolated_runtime_ready", runtime_roots=[str(item.relative_to(case_root)) for item in mutable_roots], indexed_notes=len(runtime.vault_repository.list_markdown_paths()))
        _save(target, record)
        print(case_id, record["outcome"], target, flush=True)
        return

    def snapshot():
        return {str(path.relative_to(vault)): path.read_bytes().decode("utf-8")
                for path in sorted(vault.rglob("*.md"))}
    def snapshot_hashes(values):
        return {name: hashlib.sha256(text.encode("utf-8")).hexdigest()
                for name, text in values.items()}
    before = snapshot()
    started = __import__("time").monotonic()
    try:
        response = runtime.execute_product(case["message"], request_id, MAIN_CONVERSATION_ID, actor)
    except Exception as error:
        diag_dir = state_root / actor.stable_user_id / "delivery-results" / "diagnostics"
        partial_diagnostics = [json.loads(p.read_text()) for p in sorted(diag_dir.glob("*.partial.json"))]
        _save(target, {**record, "outcome": "runtime_error", "error_type": type(error).__name__,
                       "error": str(error), "diagnostic_records": partial_diagnostics,
                       "elapsed_ms": (__import__("time").monotonic() - started) * 1000})
        print(case_id, "runtime_error", type(error).__name__, target, flush=True)
        return
    elapsed_ms = (__import__("time").monotonic() - started) * 1000
    after_first = snapshot()
    _save(target, {**record, "outcome": "runtime_returned", "response": response, "elapsed_ms": elapsed_ms,
                   "physical_note_diff": {path: {"before": before.get(path), "after": after_first.get(path)}
                                           for path in sorted(set(before) | set(after_first))
                                           if before.get(path) != after_first.get(path)},
                   "physical_manifest_before": snapshot_hashes(before),
                   "physical_manifest_after": snapshot_hashes(after_first),
                   "created_paths": sorted(set(after_first) - set(before)),
                   "removed_paths": sorted(set(before) - set(after_first)),
                   "git_head": fixtures._git(vault, "rev-parse", "HEAD"),
                   "git_status": fixtures._git(vault, "status", "--porcelain"),
                   "git_log": fixtures._git(vault, "log", "--oneline", "-3")})
    # Same-ID replay must return the persisted delivery without another provider call.
    replay = runtime.execute_product(case["message"], request_id, MAIN_CONVERSATION_ID, actor)
    after_replay = snapshot()
    diag_dir = state_root / actor.stable_user_id / "delivery-results" / "diagnostics"
    partial_diagnostics = [json.loads(p.read_text()) for p in sorted(diag_dir.glob("*.partial.json"))]
    _save(target, {**record, "outcome": "completed", "response": response, "replay": replay,
                          "elapsed_ms": elapsed_ms, "physical_note_diff":
                          {path: {"before": before.get(path), "after": after_first.get(path)}
                           for path in sorted(set(before) | set(after_first))
                           if before.get(path) != after_first.get(path)},
                          "physical_manifest_before": snapshot_hashes(before),
                          "physical_manifest_after": snapshot_hashes(after_first),
                          "replay_unchanged": after_first == after_replay,
                          "created_paths": sorted(set(after_replay) - set(before)),
                          "removed_paths": sorted(set(before) - set(after_replay)),
                          "git_head": fixtures._git(vault, "rev-parse", "HEAD"),
                          "git_status": fixtures._git(vault, "status", "--porcelain"),
                          "git_log": fixtures._git(vault, "log", "--oneline", "-3"),
                          "diagnostic_records": partial_diagnostics})
    reloaded = build_runtime_from_environment()
    if sorted(reloaded.vault_repository.list_markdown_paths()) != sorted(runtime.vault_repository.list_markdown_paths()):
        raise RuntimeError("reload_markdown_path_mismatch")
    record = json.loads(target.read_text(encoding="utf-8"))
    record["reload"] = {"markdown_paths_match": True,
                        "semantic_index": str((runtime_root / "semantic.sqlite3").relative_to(case_root)),
                        "context_index": str((runtime_root / "context.sqlite3").relative_to(case_root)),
                        "note_count": len(reloaded.vault_repository.list_markdown_paths())}
    _save(target, record)
    print(case_id, "completed", response.get("status"), target, flush=True)


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--backend":
        run_backend(sys.argv[2], sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] != "-" else None,
                    sys.argv[4], prepare_only="--prepare-only" in sys.argv[5:])
    else:
        main(*sys.argv[1:])
