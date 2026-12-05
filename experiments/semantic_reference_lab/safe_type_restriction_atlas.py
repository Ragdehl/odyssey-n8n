"""Isolated consultative safe-restriction replay for the Atlas C-log cases."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import type_contextual_ablation as base

ROOT = Path(__file__).resolve().parents[2]
RECONCILIATION = ROOT / "docs/experiments/results/safe-type-restriction-20261129/classifier-live-reconciliation.json"
VARIANTS = ("A", "B", "C")


def _classifier(case_id: str, reference_index: int) -> dict[str, Any]:
    data = json.loads(RECONCILIATION.read_text(encoding="utf-8"))
    case = next(x for x in data["per_case"] if x["case_id"] == case_id)
    ref = next(x for x in case["references"] if x["reference_index"] == reference_index)
    result = ref.get("safe_restriction_v1_r1")
    if result is None:
        raise ValueError(f"missing first-pass safe restriction: {case_id}/{reference_index}")
    return {
        "mode": "restricted" if result["types"] else "global",
        "safe_types": result["types"],
        "evidence_status": result["evidence_status"],
        "evidence": result["evidence"],
    }


def cases() -> list[dict[str, Any]]:
    wanted = base.cases()
    # Three independently frozen Luna interpretations of the historical N16 ambiguity,
    # plus the globally ambiguous and explicitly typed controls.
    selected = [x for x in wanted if x["case_id"] in {"n16_v4", "n16_v4_repeat", "n16_v5", "C03", "C04"}]
    for case in selected:
        case["classification"] = _classifier(case["baseline_case"].split("/")[0] if case["baseline_case"] else case["case_id"], case["reference_index"])
    return selected


def payload(case: dict[str, Any], variant: str) -> dict[str, Any]:
    item = {"case": case, "variant": variant, "payload": base.payload(case, variant)}
    out = item["payload"]
    if variant == "C":
        turn = out["input"][-1]
        value = json.loads(turn["content"])
        value["type_classification"] = case["classification"]
        turn["content"] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return out


def frozen_matrix() -> list[dict[str, Any]]:
    return [{"case": c, "variant": v, "payload": payload(c, v)} for c in cases() for v in VARIANTS]

