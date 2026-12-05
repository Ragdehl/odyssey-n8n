"""Isolated consultative safe-restriction replay for Gaia UNRESOLVED proposals."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from . import type_gaia_ablation as base
from .safe_type_restriction_atlas import _classifier

VARIANTS = ("A", "B", "C")


def cases() -> list[dict[str, Any]]:
    selected = base.cases()
    for case in selected:
        case["classifications"] = [_classifier(case["case_id"], i) for i, _ in enumerate(case["references"])]
    return selected


def payload(case: dict[str, Any], variant: str) -> dict[str, Any]:
    out = base.payload(case, variant)
    if variant == "C":
        # Keep the full dynamic catalog in the first input. Add consultative safe restriction
        # decisions in the second input; no candidates/types are removed.
        value = json.loads(out["input"][1]["content"])
        value["type_classification"] = case["classifications"]
        out["input"][1]["content"] = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return out


def frozen_matrix() -> list[dict[str, Any]]:
    return [{"case": c, "variant": v, "payload": payload(c, v)} for c in cases() for v in VARIANTS]

