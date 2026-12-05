"""Isolated, read-only comparison of frozen V4 references through Core resolution."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from odyssey_core.contextual import OpenAIContextualReasoner, build_openai_payload
from odyssey_core.identity_boundary import AuthenticatedActorContext, SelfBindingRepository
from odyssey_core.notes import parse_note, validate_note
from odyssey_core.semantic import FastEmbedTextEmbedder, SemanticEntityIndex
from odyssey_core.storage import VaultRepository
from experiments.semantic_reference_lab.resolution_adapter import prepare_reference_resolution
from scripts import odyssey_mvp_fixtures as fixtures

ROOT = Path(__file__).resolve().parents[2]
V4_PATH = ROOT / "docs/experiments/results/luna-v4-low-original45-live-20261127.jsonl"
CASES_PATH = ROOT / "docs/experiments/results/first-luna-original45-input-20261127.json"
ORIGINAL_RETRIEVAL_DIR = ROOT / "docs/experiments/results/live-resolution-v4-20261127"
H_SOURCE = Path.home() / ".local/state/odyssey/mvp-e2e-evidence/holdout-H01-H15-20261123"
SEMANTIC_LIMIT = 10  # Same value supplied by the current MVP application entry point.
ACTOR_ID = "38d741cb-6c7d-4af5-8d9a-d0a9934a73f1"
FROZEN_SHA256 = {
    "v4": "222e42f329cf92a93390b9fe37631123ec9b94e8565b18c630846136642dbd63",
    "cases": "9134f80322f3f7b600c559ecf4b23a6e8e0db22c1387e85de9c3555070a914c4",
}


def read_frozen() -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
    if hashlib.sha256(V4_PATH.read_bytes()).hexdigest() != FROZEN_SHA256["v4"]:
        raise ValueError("frozen V4 receipt SHA-256 mismatch")
    if hashlib.sha256(CASES_PATH.read_bytes()).hexdigest() != FROZEN_SHA256["cases"]:
        raise ValueError("frozen original case input SHA-256 mismatch")
    v4 = {}
    for line in V4_PATH.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        if row.get("outcome") == "json_response" and isinstance(row.get("parsed_json"), dict):
            v4[row["request_id"]] = row
    cases = {row["case_id"]: row for row in json.loads(CASES_PATH.read_text(encoding="utf-8"))}
    return v4, cases


def read_original_retrieval() -> tuple[dict[str, dict[str, Any]], str]:
    """Load the completed pre-backlink Core resolution receipts as the retrieval baseline."""
    rows: dict[str, dict[str, Any]] = {}
    files = sorted(ORIGINAL_RETRIEVAL_DIR.glob("*.jsonl"))
    file_hashes = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in files}
    for path in files:
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("status") != "COMPLETED":
                raise ValueError(f"original retrieval baseline is incomplete: {path.name}")
            case_id = row["case_id"]
            if case_id in rows:
                raise ValueError(f"duplicate original retrieval case: {case_id}")
            if row.get("frozen_sha256") != FROZEN_SHA256:
                raise ValueError(f"original retrieval baseline has different frozen inputs: {case_id}")
            rows[case_id] = row
    if len(rows) != 45:
        raise ValueError("expected all 45 completed original retrieval cases")
    manifest_hash = hashlib.sha256(
        json.dumps(file_hashes, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return rows, manifest_hash


def _baseline(case_id: str, dest: Path, schema: dict[str, Any]) -> dict[str, Any]:
    if case_id.startswith("N"):
        notes = fixtures.fixture_notes(case_id)
        for note in notes:
            target = dest / note.path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(fixtures._markdown(note, schema), encoding="utf-8")
        source = "scripts/odyssey_mvp_fixtures.py::fixture_notes + _markdown"
    else:
        src = H_SOURCE / case_id / "initial-vault"
        if not src.is_dir():
            raise FileNotFoundError(f"authoritative initial fixture unavailable: {src}")
        for item in sorted(src.rglob("*.md")):
            relative = item.relative_to(src)
            target = dest / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(item, target)
        source = str(src)
    repo = VaultRepository(dest)
    rows = []
    for path in repo.list_markdown_paths():
        raw = repo.read_text(path)
        parsed = parse_note(raw)
        validate_note(parsed, schema)
        rows.append({"path": path, "sha256": hashlib.sha256(raw.encode()).hexdigest(), "id": parsed.metadata["id"]})
    return {"source": source, "notes": rows, "fingerprint": hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()}


class CapturingReasoner:
    def __init__(self, inner: OpenAIContextualReasoner):
        self.inner = inner
        self.calls: list[dict[str, Any]] = []

    def resolve(self, request):
        started = time.monotonic()
        payload = build_openai_payload(
            request, "gpt-5.6-luna", reasoning_effort="medium", max_output_tokens=512
        )
        effective_system = payload["input"][0]["content"]
        effective_input = payload["input"][-1]["content"]
        try:
            raw, usage = self.inner.resolve(request)
            elapsed = time.monotonic() - started
            self.calls.append({
                "reference": request.reference, "context": request.context,
                "entity_type": request.entity_type,
                "effective_system": effective_system,
                "effective_input": effective_input,
                "effective_system_sha256": hashlib.sha256(effective_system.encode()).hexdigest(),
                "effective_input_sha256": hashlib.sha256(effective_input.encode()).hexdigest(),
                "candidates": [{"id": c.id, "evidence": c.evidence} for c in request.candidates],
                "raw_decision": raw, "usage": usage, "duration_seconds": elapsed,
            })
            return raw, usage
        except Exception as error:
            self.calls.append({"reference": request.reference, "context": request.context,
                "entity_type": request.entity_type,
                "effective_system": effective_system,
                "effective_input": effective_input,
                "effective_system_sha256": hashlib.sha256(effective_system.encode()).hexdigest(),
                "effective_input_sha256": hashlib.sha256(effective_input.encode()).hexdigest(),
                "candidates": [{"id": c.id, "evidence": c.evidence} for c in request.candidates],
                "error_type": type(error).__name__, "error": str(error),
                "duration_seconds": time.monotonic() - started})
            raise


def run_case(case_id: str, *, embedder: FastEmbedTextEmbedder, reasoner: CapturingReasoner,
             v4_rows: dict[str, dict[str, Any]], cases: dict[str, dict[str, Any]],
             original_retrieval: dict[str, dict[str, Any]],
             original_retrieval_manifest_sha256: str, schema: dict[str, Any]) -> dict[str, Any]:
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix=f"odyssey-ref-{case_id}-") as temporary:
        root = Path(temporary)
        vault = root / "vault"
        vault.mkdir()
        baseline = _baseline(case_id, vault, schema)
        if baseline["fingerprint"] != original_retrieval[case_id]["fixture"]["fingerprint"]:
            raise ValueError(f"original fixture snapshot fingerprint mismatch: {case_id}")
        repository = VaultRepository(vault)
        index = SemanticEntityIndex(root / "semantic.sqlite")
        index.rebuild(repository, schema, embedder)
        binding_root = root / "identity"
        binding_root.mkdir()
        self_repo = SelfBindingRepository(binding_root, repository, schema)
        self_repo.bind(ACTOR_ID, "alex-test")
        frozen = v4_rows[case_id]
        original = cases[case_id]["text"]
        raw_v4 = frozen["parsed_json"]
        refs = raw_v4.get("references", [])
        # Exploratory mode: every declared reference is submitted as an identity lookup.
        # Plural/query interpretation remains provisional and is reviewed against its oracle.
        identity_indexes = frozenset(range(len(refs)))
        preparation = prepare_reference_resolution(
            original, raw_v4, identity_reference_indexes=identity_indexes,
            repository=repository, schema=schema, semantic_index=index, embedder=embedder,
            contextual_reasoner=reasoner, semantic_limit=SEMANTIC_LIMIT,
            actor=AuthenticatedActorContext(ACTOR_ID), self_binding_repository=self_repo,
        )
        refs_out = []
        for binding in preparation.bindings:
            refs_out.append({
                "index": binding.index, "mention": binding.mention, "description": binding.description,
                "input_v4_reference": dict(binding.raw_reference or {}), "mode": binding.mode,
                "outcome": binding.outcome, "id": binding.canonical_id, "type": binding.canonical_type,
                "evidence": binding.canonical_evidence, "candidate_ids": list(binding.candidate_ids),
                "resolution_source": binding.resolution_source,
            })
        original_row = original_retrieval[case_id]
        def contextual_calls_by_index(references, calls):
            by_mention: dict[str, list[dict[str, Any]]] = {}
            for call in calls:
                by_mention.setdefault(call["reference"], []).append(call)
            offsets: dict[str, int] = {}
            indexed = {}
            for reference_row in references:
                if reference_row.get("resolution_source") != "contextual":
                    continue
                mention = reference_row["mention"]
                options = by_mention.get(mention, [])
                offset = offsets.get(mention, 0)
                if offset < len(options):
                    indexed[reference_row["index"]] = options[offset]
                    offsets[mention] = offset + 1
            return indexed

        original_calls = contextual_calls_by_index(
            original_row.get("references", []), original_row.get("contextual_calls", [])
        )
        current_calls = contextual_calls_by_index(
            [
                {
                    "index": binding.index,
                    "mention": binding.mention,
                    "resolution_source": binding.resolution_source,
                }
                for binding in preparation.bindings
            ],
            reasoner.calls,
        )
        retrieval_comparison = []
        for binding in preparation.bindings:
            mention = binding.mention
            original_call = original_calls.get(binding.index)
            current_call = current_calls.get(binding.index)
            original_ids = [item["id"] for item in original_call.get("candidates", [])] if original_call else None
            current_ids = [item["id"] for item in current_call.get("candidates", [])] if current_call else None
            retrieval_comparison.append({
                "reference_index": binding.index,
                "mention": mention,
                "original_retrieval_candidate_ids": original_ids,
                "c_variant_retrieval_candidate_ids": current_ids,
                "added_by_c_retrieval": (
                    [item for item in current_ids if item not in original_ids]
                    if original_ids is not None and current_ids is not None else None
                ),
                "removed_by_c_retrieval": (
                    [item for item in original_ids if item not in current_ids]
                    if original_ids is not None and current_ids is not None else None
                ),
                "original_contextual_decision": original_call.get("raw_decision") if original_call else None,
                "c_variant_contextual_decision": current_call.get("raw_decision") if current_call else None,
                "original_contextual_invoked": original_call is not None,
                "contextual_invoked": current_call is not None,
                "candidate_retrieval_changed": (
                    original_ids != current_ids
                    if original_ids is not None and current_ids is not None else None
                ),
                "contextual_selection_changed": (
                    (original_call.get("raw_decision") if original_call else None)
                    != (current_call.get("raw_decision") if current_call else None)
                    if original_call is not None and current_call is not None else None
                ),
            })
        return {
            "case_id": case_id, "request": original, "v4_input": raw_v4,
            "v4_source_response_id": frozen.get("response_id"), "fixture": baseline,
            "semantic_limit": SEMANTIC_LIMIT, "references": refs_out,
            "retrieval_comparison": retrieval_comparison,
            "contextual_calls": reasoner.calls[:], "self_note_id": preparation.self_note_id,
            "case_duration_seconds": time.monotonic() - started,
            "frozen_sha256": dict(FROZEN_SHA256),
            "original_retrieval_manifest_sha256": original_retrieval_manifest_sha256,
            "interpretation_oracle_review": "Exploratory identity lookups are scored separately; query/collection and scalar/nonentity references are not treated as identity failures. Review against frozen V4 adjudication and original fixture; retrieval of sets/backlinks is outside this run.",
            "write_authorized": False,
        }


def main() -> int:
    global H_SOURCE
    parser = argparse.ArgumentParser()
    parser.add_argument("--cases", required=True, help="comma-separated case IDs, maximum five per process")
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--fixture-root", type=Path, default=H_SOURCE)
    args = parser.parse_args()
    case_ids = args.cases.split(",")
    if not case_ids or len(set(case_ids)) != len(case_ids):
        parser.error("supply unique case IDs")
    H_SOURCE = args.fixture_root
    v4_rows, cases = read_frozen()
    original_retrieval, original_retrieval_manifest_sha256 = read_original_retrieval()
    reference_count = sum(len(v4_rows[case_id]["parsed_json"].get("references", [])) for case_id in case_ids)
    schema = json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())
    embedding_cache = Path(
        os.environ.get(
            "FASTEMBED_CACHE_PATH",
            str(Path.home() / ".local/state/odyssey/recovery-e2e-continuous/embedding-cache"),
        )
    )
    embedder = FastEmbedTextEmbedder(cache_dir=embedding_cache, local_files_only=True)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    result_path = args.output_dir / f"live-resolution-{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}-{case_ids[0]}-{case_ids[-1]}.jsonl"
    if os.environ.get("ODYSSEY_SYNTHETIC_WRITE_PIPELINE") != "1":
        raise RuntimeError("synthetic_lab_mode_required")
    with result_path.open("x", encoding="utf-8") as output:
        for case_id in case_ids:
            reasoner = CapturingReasoner(OpenAIContextualReasoner("gpt-5.6-luna", reasoning_effort="medium", max_output_tokens=512))
            try:
                row = run_case(
                    case_id, embedder=embedder, reasoner=reasoner, v4_rows=v4_rows,
                    cases=cases, original_retrieval=original_retrieval,
                    original_retrieval_manifest_sha256=original_retrieval_manifest_sha256,
                    schema=schema
                )
                row["status"] = "COMPLETED"
            except Exception as error:
                row = {"case_id": case_id, "status": "ERROR", "error_type": type(error).__name__, "error": str(error), "contextual_calls": reasoner.calls, "frozen_sha256": dict(FROZEN_SHA256)}
                if "synthetic_provider_budget_guard_rejected" in str(error):
                    row["stop_batch"] = True
                elif type(error).__module__.startswith("openai") or type(error).__name__ == "ContextualProviderError":
                    row["stop_batch"] = True
                elif not reasoner.calls:
                    # An exception before the contextual boundary is a local fixture,
                    # schema, index, or adapter failure; repeating it across cases is not useful.
                    row["stop_batch"] = True
            row["recorded_at"] = datetime.now(timezone.utc).isoformat()
            output.write(json.dumps(row, ensure_ascii=False) + "\n")
            output.flush()
            print(json.dumps({"case_id": case_id, "status": row["status"], "calls": len(reasoner.calls), "stop_batch": row.get("stop_batch", False)}), flush=True)
            if row.get("stop_batch"):
                break
    print(result_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
