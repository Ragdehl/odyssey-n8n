"""Frozen A/B/C Gaia proposal comparison with original text and advisory types."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from . import gaia
from .type_contextual_ablation import _classifier_result
from .type_classifier_live import frozen_sources

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "tests/fixtures/odyssey-test-note-schema.json"
PROMPT_ADDENDUM = (
    "The literal original user message is direct evidence; Luna's proposition and reference "
    "descriptions are interpretations. A supplied type classification is advisory only. Keep "
    "the full supplied type catalog and make the creation proposal from the evidence; do not let "
    "a type inference force or exclude a proposal."
)
MODEL = gaia.MODEL
VARIANTS = ("A", "B", "C")


def cases() -> list[dict[str, Any]]:
    sources = {x["case_id"]: x for x in frozen_sources("controls")}
    result = []
    for case_id in ("C03", "C04", "C06"):
        src = sources[case_id]
        luna = dict(src["luna"])
        refs = [dict(ref, outcome="UNRESOLVED") for ref in luna["references"]]
        luna["references"] = refs
        assert gaia.should_invoke(luna["intent"], refs)
        classifications = [_classifier_result(case_id, i) for i in range(len(refs))]
        result.append({"case_id": case_id, "user_message": src["request"], "luna": luna,
                       "references": refs, "classifications": classifications,
                       "source_expected": src["expected"],
                       "expected": ({"decision": "clarify", "reason": "Prisma has no expressed category in the original message."}
                                   if case_id == "C03" else
                                   {"decision": "create", "name": "Prisma", "note_type": "project"}
                                   if case_id == "C04" else
                                   {"comparison": "C must not force a type or create proposal solely from inferred advisory classification; review B/C delta without binary accuracy scoring."}),
                       "synthetic": True})
    return result


def payload(case: dict[str, Any], variant: str) -> dict[str, Any]:
    if variant not in VARIANTS:
        raise ValueError("unknown Gaia comparison variant")
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    out = gaia.build_request(case["luna"], case["references"], schema, variant="v2-log")
    if variant in {"B", "C"}:
        out["instructions"] += "\n\n" + PROMPT_ADDENDUM
        luna_payload = json.loads(out["input"])
        extra = {"original_user_message": case["user_message"],
                 "type_classification": case["classifications"] if variant == "C" else None}
        out["input"] = [
            {"role": "user", "content": json.dumps(luna_payload, ensure_ascii=False, separators=(",", ":"))},
            {"role": "user", "content": json.dumps(extra, ensure_ascii=False, separators=(",", ":"))},
        ]
    return out


def frozen_matrix() -> list[dict[str, Any]]:
    return [{"case": c, "variant": v, "payload": payload(c, v)} for c in cases() for v in VARIANTS]


def validate(raw: Any, case: dict[str, Any]) -> list[dict[str, Any]]:
    schema=json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    return list(gaia.validate_decisions(raw, case["references"], schema, variant="v2-log"))
