"""Isolated A/B/C replay of frozen contextual calls; never resolves or writes notes."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from odyssey_core import contextual
from odyssey_core.contextual import (
    ContextualCandidate,
    ContextualResolutionRequest,
    build_openai_payload,
    validate_contextual_decision,
)

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "docs/experiments/results/live-resolution-v4-20261127"
DEFAULT_OUTPUT = ROOT / "docs/experiments/results/contextual-ablation-20261127"
MODEL = "gpt-5.6-luna"
SYSTEM_ADDENDUM = (
    "Resolve the identity of the referenced entity itself, not another entity that mentions it, "
    "contains it, possesses it or is otherwise related to it. Related information can support "
    "identification but does not establish identity. Distinguish information used to identify an "
    "existing entity from new information asserted about that entity. Newly asserted information "
    "does not need to be present in the existing note."
)
EXPECTED_FROZEN = {
    "v4": "222e42f329cf92a93390b9fe37631123ec9b94e8565b18c630846136642dbd63",
    "cases": "9134f80322f3f7b600c559ecf4b23a6e8e0db22c1387e85de9c3555070a914c4",
}


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def frozen_calls(source_dir: Path | None = None) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Load all receipts, validate the frozen source, and associate calls by mention/index."""
    source_dir = SOURCE if source_dir is None else source_dir
    rows: dict[str, dict[str, Any]] = {}
    source_hashes: dict[str, str] = {}
    for path in sorted(source_dir.glob("*.jsonl")):
        source_hashes[path.name] = sha256(path.read_bytes())
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("status") != "COMPLETED":
                raise ValueError(f"incomplete frozen source receipt: {path.name}")
            case_id = row["case_id"]
            if case_id in rows:
                raise ValueError(f"duplicate frozen case: {case_id}")
            rows[case_id] = row
    if len(rows) != 45 or any(row.get("frozen_sha256") != EXPECTED_FROZEN for row in rows.values()):
        raise ValueError("frozen case set or upstream hashes differ from the approved baseline")

    calls: list[dict[str, Any]] = []
    for case_id, row in rows.items():
        v4_refs = row["v4_input"].get("references", [])
        call_refs = row.get("contextual_calls", [])
        identity_refs = row.get("references", [])
        if len(v4_refs) != len(identity_refs):
            raise ValueError(f"V4 reference count mismatch in {case_id}")
        by_mention: dict[str, list[dict[str, Any]]] = {}
        for ref in identity_refs:
            by_mention.setdefault(ref["mention"], []).append(ref)
        used: dict[str, int] = {}
        for call in call_refs:
            mention = call["reference"]
            options = by_mention.get(mention, [])
            index_in_mention = used.get(mention, 0)
            if index_in_mention >= len(options):
                raise ValueError(f"cannot map contextual call to V4 reference: {case_id}/{mention}")
            ref = options[index_in_mention]
            used[mention] = index_in_mention + 1
            ref_index = ref["index"]
            v4_ref = v4_refs[ref_index]
            if v4_ref.get("mention") != mention or v4_ref.get("description") != ref.get("description"):
                raise ValueError(f"V4 mention/index mismatch: {case_id}/{ref_index}")
            calls.append({
                "case_id": case_id,
                "reference_index": ref_index,
                "mention": mention,
                "description": v4_ref["description"],
                "request": call,
                "baseline_decision": call.get("raw_decision"),
                "baseline_usage": call.get("usage"),
            })
        if sum(used.values()) != len(call_refs):
            raise ValueError(f"unmapped contextual call in {case_id}")
    calls.sort(key=lambda item: (item["case_id"], item["reference_index"]))
    if sum(len(row["v4_input"].get("references", [])) for row in rows.values()) != 85:
        raise ValueError("expected 85 frozen references")
    if len(calls) != 46:
        raise ValueError("expected exactly 46 frozen contextual calls")
    return calls, source_hashes


def effective_payload(call: dict[str, Any], variant: str) -> tuple[ContextualResolutionRequest, dict[str, Any]]:
    frozen = call["request"]
    request = ContextualResolutionRequest(
        reference=frozen["reference"],
        context=frozen["context"],
        entity_type=frozen["entity_type"],
        candidates=tuple(ContextualCandidate(id=c["id"], evidence=c["evidence"]) for c in frozen["candidates"]),
    )
    payload = build_openai_payload(request, MODEL, reasoning_effort="medium", max_output_tokens=512)
    # The active resolver now defaults to approved C. This historical replay must start from
    # its frozen legacy prompt so A/B/C remain the originally authorized comparisons.
    payload["input"][0]["content"] = contextual._LEGACY_SYSTEM_INSTRUCTIONS
    if variant in {"A", "C"}:
        # Re-render only the existing input evidence after replacing its context field.
        user_content = payload["input"][-1]["content"]
        prefix, encoded = user_content.split("\n", 1)
        evidence = json.loads(encoded)
        evidence["context"] = call["description"]
        payload["input"][-1]["content"] = prefix + "\n" + json.dumps(
            evidence, ensure_ascii=False, separators=(",", ":")
        )
    if variant in {"B", "C"}:
        payload["input"][0]["content"] += "\n\n" + SYSTEM_ADDENDUM
    return request, payload


def _invoke_with_payload(client: Any, request: ContextualResolutionRequest,
                         payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], str]:
    """Send the built payload through the SDK method intercepted by the existing guard."""
    response = client.responses.create(**payload)
    response_body = response.model_dump(mode="json")
    raw_output_text = contextual._response_output_text(response_body)
    raw = json.loads(raw_output_text)
    if not isinstance(raw, dict):
        raise ValueError("OpenAI response output was not a JSON object")
    return raw, contextual._usage_metadata(response_body), raw_output_text


def _systemic_provider_error(error: Exception) -> bool:
    """Stop a batch on SDK transport/auth/rate/server failures, without retrying the call."""
    return type(error).__module__.startswith("openai") or type(error).__name__ in {
        "ContextualProviderError",
        "synthetic_provider_budget_guard_rejected",
    }


def run(variant: str, start: int, limit: int, output_dir: Path) -> None:
    calls, source_hashes = frozen_calls()
    if variant not in {"A", "B", "C"} or start < 0 or limit < 1 or limit > 5 or start + limit > len(calls):
        raise ValueError("variant must be A/B/C and each process must select 1-5 in-range calls")
    output_dir.mkdir(parents=True, exist_ok=True)
    planned_paths = [
        output_dir / f"{variant}-{i:03d}-{calls[i]['case_id']}-r{calls[i]['reference_index']}.json"
        for i in range(start, start + limit)
    ]
    if any(path.exists() for path in planned_paths):
        raise FileExistsError("batch overlaps an existing call receipt; refusing to repeat any call")
    from experiments.semantic_reference_lab.first_luna_live import _provider_client
    client = _provider_client()
    for call_index in range(start, start + limit):
        call = calls[call_index]
        receipt_path = output_dir / f"{variant}-{call_index:03d}-{call['case_id']}-r{call['reference_index']}.json"
        if receipt_path.exists():
            raise FileExistsError(f"refusing to repeat a previously recorded call: {receipt_path.name}")
        request, payload = effective_payload(call, variant)
        started = time.monotonic()
        record: dict[str, Any] = {
            "variant": variant,
            "call_index": call_index,
            "case_id": call["case_id"],
            "reference_index": call["reference_index"],
            "mention": call["mention"],
            "description": call["description"],
            "baseline_decision": call["baseline_decision"],
            "baseline_usage": call["baseline_usage"],
            "effective_system": payload["input"][0]["content"],
            "effective_input": payload["input"][-1]["content"],
            "system_sha256": sha256(payload["input"][0]["content"].encode()),
            "input_sha256": sha256(payload["input"][-1]["content"].encode()),
            "payload_sha256": sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()),
            "candidate_ids_in_order": [candidate.id for candidate in request.candidates],
            "candidate_evidence_in_order": [candidate.evidence for candidate in request.candidates],
            "started_at": datetime.now(timezone.utc).isoformat(),
        }
        call_error: Exception | None = None
        try:
            raw, usage, raw_output_text = _invoke_with_payload(client, request, payload)
            validated = validate_contextual_decision(raw, frozenset(c.id for c in request.candidates))
            record.update({
                "raw_result": raw,
                "raw_output_text": raw_output_text,
                "validated_outcome": {"outcome": validated.outcome, "id": validated.id,
                                      "ambiguous_ids": list(validated.ambiguous_ids)},
                "usage": usage,
                "status": "COMPLETED",
            })
        except Exception as error:
            call_error = error
            record.update({"status": "ERROR", "error_type": type(error).__name__, "error": str(error)})
        record["duration_seconds"] = time.monotonic() - started
        record["finished_at"] = datetime.now(timezone.utc).isoformat()
        record["source_hashes"] = source_hashes
        record["stop_batch"] = call_error is not None and _systemic_provider_error(call_error)
        with receipt_path.open("x", encoding="utf-8") as output:
            json.dump(record, output, ensure_ascii=False, indent=2)
            output.write("\n")
            output.flush()
        print(json.dumps({"variant": variant, "call_index": call_index, "status": record["status"],
                          "case_id": call["case_id"], "reference_index": call["reference_index"]}), flush=True)
        if record["stop_batch"] or "synthetic_provider_budget_guard_rejected" in record.get("error", ""):
            break


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", required=True, choices=("A", "B", "C"))
    parser.add_argument("--start", required=True, type=int, help="zero-based frozen-call offset")
    parser.add_argument("--limit", required=True, type=int, help="1-5 provider calls")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    run(args.variant, args.start, args.limit, args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
