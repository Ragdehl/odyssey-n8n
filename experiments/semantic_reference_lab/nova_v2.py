"""Nova V2 isolated projection and guarded runner over frozen chain evidence."""
from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path
from typing import Any, Mapping

from experiments.semantic_reference_lab import nova, nova_chain
from experiments.semantic_reference_lab.first_luna_live import _provider_client, _json_hash
from odyssey_core.planner_capabilities import build_planner_capabilities

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/experiments/results/nova-v2-20261128"
CHAIN = ROOT / "docs/experiments/results/nova-v1-chain-20261128"
PROMPT_PATH = Path(__file__).with_name("nova_prompt_v2.txt")
MODEL = nova.MODEL
MAX_OUTPUT_TOKENS = nova.MAX_OUTPUT_TOKENS
CASE_IDS = [*(f"N{i:02}" for i in range(1, 31)), *(f"H{i:02}" for i in range(1, 16))]


def sha(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _should_stop(error: Exception) -> bool:
    """Stop only when authorization, rate limits, or the synthetic guard reject a call."""
    return (
        "synthetic_provider_budget_guard_rejected" in str(error)
        or getattr(error, "status_code", None) in (401, 403, 429)
    )


def verify_chain() -> dict[str, str]:
    """Verify every file listed by the frozen V1-chain manifest, without modifying it."""
    manifest = CHAIN / "checksums.sha256"
    expected: dict[str, str] = {}
    for line in manifest.read_text(encoding="utf-8").splitlines():
        digest, name = line.split(None, 1)
        relative = name.strip().removeprefix("*")
        path = ROOT / relative
        if not path.is_file() or sha(path.read_bytes()) != digest:
            raise ValueError(f"frozen V1 chain checksum mismatch: {relative}")
        expected[relative] = digest
    required = {f"docs/experiments/results/nova-v1-chain-20261128/nova-{start:02}-{start+5:02}.jsonl" for start in range(0, 45, 5)}
    if not required <= expected.keys():
        raise ValueError("V1 Nova receipt set is incomplete in checksum manifest")
    return expected


def _decision_rows() -> dict[str, dict[int, Mapping[str, Any]]]:
    rows: dict[str, dict[int, Mapping[str, Any]]] = {}
    for path in sorted(CHAIN.glob("gaia-*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row["case_id"] in rows:
                raise ValueError(f"duplicate frozen Gaia result: {row['case_id']}")
            rows[row["case_id"]] = {
                int(item["reference_index"]): item for item in row.get("decisions", [])
            }
    return rows


def _visible_binding(binding: Mapping[str, Any], decision: Mapping[str, Any] | None) -> dict[str, Any]:
    """Replace historical resolver outcomes with one compact semantic state."""
    kind = binding.get("kind")
    if kind == "self":
        state = "self"
    elif kind == "resolved":
        state = "existing"
    elif kind == "proposed":
        state = "new"
    elif kind == "ambiguous":
        state = "ambiguous"
    elif decision and decision.get("decision") == "clarify":
        state = "clarify"
    elif decision and decision.get("decision") == "no_independent_note":
        state = "plain"
    else:
        state = "plain"
    result: dict[str, Any] = {"ref": binding["ref"], "state": state, "mention": binding.get("mention")}
    name = binding.get("display")
    note_type = binding.get("type") or binding.get("proposed_type")
    if decision and decision.get("decision") == "create":
        name = decision.get("name") or name
        note_type = decision.get("note_type") or note_type
    if name:
        result["name"] = name
    if note_type:
        result["type"] = note_type
    candidate_types = sorted({str(v) for v in binding.get("candidate_types", []) if v})
    if state == "ambiguous" and candidate_types:
        result["candidate_types"] = candidate_types
    return result


def _app_capabilities(schema: Mapping[str, Any]) -> list[dict[str, Any]]:
    capabilities = build_planner_capabilities(schema)
    resources = capabilities.get("application_resources", {})
    return [
        {
            "id": resource_id,
            "managed_by": resource["managed_by"],
            "type": resource_id,
            "description": resource["description"],
            "properties": resource.get("properties", {}),
        }
        for resource_id, resource in sorted(resources.items())
    ]


def build_v2_request(case_id: str, item: Mapping[str, Any], decisions: Mapping[int, Mapping[str, Any]]) -> dict[str, Any]:
    """Build revised request from exact V1 frozen upstream bindings and schema."""
    payload = item["payload"]
    original = json.loads(payload["input"])
    raw_bindings = item["bindings"]
    visible = [_visible_binding(binding, decisions.get(i)) for i, binding in enumerate(raw_bindings)]
    original["references"] = visible
    # Keep the interpreted proposition/roles/date, without upstream explanations or owners.
    original["interpretation"] = {
        key: item["luna"].get(key)
        for key in ("intent", "proposition", "occurred_at", "references")
        if key in item["luna"]
    }
    original["app_capabilities"] = _app_capabilities(item["schema"])
    prompt = PROMPT_PATH.read_text(encoding="utf-8")
    return {
        **payload,
        "model": MODEL,
        "reasoning": {"effort": "low"},
        "max_output_tokens": MAX_OUTPUT_TOKENS,
        "instructions": prompt,
        "input": json.dumps(original, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
        "text": {
            "format": {
                "type": "json_schema",
                "name": "nova_v1",
                "strict": True,
                "schema": nova.response_schema(item["schema"], raw_bindings),
            }
        },
    }


def prepared_cases() -> dict[str, dict[str, Any]]:
    verify_chain()
    cases = nova_chain.nova_cases()
    decisions = _decision_rows()
    if set(cases) != set(CASE_IDS) or len(cases) != 45:
        raise ValueError("frozen V1 chain must provide the exact 45 ordered cases")
    receipts: dict[str, dict[str, Any]] = {}
    for start in range(0, 45, 5):
        path = CHAIN / f"nova-{start:02}-{start + 5:02}.jsonl"
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row["case_id"] in receipts:
                raise ValueError(f"duplicate V1 Nova receipt: {row['case_id']}")
            row["_raw_receipt_sha256"] = sha((line + "\n").encode())
            receipts[row["case_id"]] = row
    if set(receipts) != set(CASE_IDS):
        raise ValueError("V1 Nova receipts do not match the frozen 45-case set")
    result = {}
    for case_id in CASE_IDS:
        item = cases[case_id]
        if item.get("status") == "upstream_blocked":
            raise ValueError(f"frozen upstream input unavailable for {case_id}: {item.get('reason')}")
        receipt = receipts[case_id]
        if receipt.get("message") != item["message"]:
            raise ValueError(f"message mismatch against frozen V1 Nova receipt: {case_id}")
        old_input = receipt.get("input")
        if not isinstance(old_input, dict) or old_input.get("message") != item["message"]:
            raise ValueError(f"V1 Nova input identity mismatch: {case_id}")
        if receipt.get("outcome") not in {"lowered", "shape_or_parser_error"}:
            raise ValueError(f"unexpected frozen V1 Nova outcome: {case_id}")
        pld = build_v2_request(case_id, item, decisions.get(case_id, {}))
        if receipt.get("schema_sha256") != _json_hash(pld["text"]["format"]["schema"]):
            raise ValueError(f"V1 output schema changed for {case_id}")
        if receipt.get("model") != MODEL or receipt.get("reasoning") != {"effort": "low"} or receipt.get("max_output_tokens") != MAX_OUTPUT_TOKENS:
            raise ValueError(f"V1 generation settings changed for {case_id}")
        value = json.loads(pld["input"])
        if any(row.get("state") in {"new", "existing", "self"} and row.get("type") is None for row in value["references"]):
            raise ValueError(f"binding state lacks canonical type: {case_id}")
        result[case_id] = {**item, "v1_receipt_sha256": receipt["_raw_receipt_sha256"],
                           "payload_v2": pld}
    return result


def run_batch(case_ids: list[str], output: Path) -> None:
    if not 1 <= len(case_ids) <= 5 or len(set(case_ids)) != len(case_ids):
        raise ValueError("each Nova V2 process accepts 1-5 unique cases")
    if output.exists():
        raise FileExistsError(output)
    prepared = prepared_cases()
    client = _provider_client().with_options(max_retries=0)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as handle:
        for case_id in case_ids:
            item = prepared[case_id]
            payload = item["payload_v2"]
            started = time.monotonic()
            row = {
                "case_id": case_id,
                "stage": "nova-v2",
                "model": payload["model"],
                "reasoning": payload["reasoning"],
                "max_output_tokens": payload["max_output_tokens"],
                "store": payload["store"],
                "input": json.loads(payload["input"]),
                "input_sha256": sha(payload["input"].encode()),
                "prompt": payload["instructions"],
                "prompt_sha256": sha(payload["instructions"].encode()),
                "schema": payload["text"]["format"]["schema"],
                "schema_sha256": _json_hash(payload["text"]["format"]["schema"]),
                "v1_receipt_sha256": item["v1_receipt_sha256"],
                "raw_json": None,
                "usage": None,
                "response_id": None,
                "outcome": "provider_error",
            }
            try:
                response = client.responses.create(**payload)
                row["raw_json"] = response.output_text
                row["response_id"] = getattr(response, "id", None)
                usage = getattr(response, "usage", None)
                row["usage"] = usage.model_dump(mode="json") if hasattr(usage, "model_dump") else usage
                row["outcome"] = "provider_response"
                try:
                    parsed = json.loads(row["raw_json"])
                    row["parsed_json"] = parsed
                    from dataclasses import asdict
                    row["lowered"] = asdict(nova.lower(parsed, item["bindings"], item["schema"], item["luna"]))
                    row["outcome"] = "lowered"
                except Exception as error:
                    row.update(outcome="shape_or_parser_error", error_type=type(error).__name__, error=str(error))
            except Exception as error:
                row.update(error_type=type(error).__name__, error="provider_or_client_error")
                row["stop_batch"] = _should_stop(error)
            row["duration_seconds"] = round(time.monotonic() - started, 3)
            handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
            handle.flush()
            if row.get("stop_batch"):
                return


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", required=True, help="Comma-separated frozen case IDs; maximum five")
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    run_batch(args.cases.split(","), args.output)


if __name__ == "__main__":
    main()
