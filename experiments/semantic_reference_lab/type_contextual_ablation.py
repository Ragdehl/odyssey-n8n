"""Frozen-input A/B/C contextual follow-up for the isolated type-classification study."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from odyssey_core.contextual import ContextualCandidate, ContextualResolutionRequest, build_openai_payload, validate_contextual_decision
from .contextual_ablation import frozen_calls

ROOT = Path(__file__).resolve().parents[2]
ATLAS_DIR = ROOT / "docs/experiments/results/atlas-c-log-20261128"
CLASSIFIER_DIR = ROOT / "docs/experiments/results/type-classification-20261129/classifier-v2"
PROMPT_ADDENDUM = (
    "The original user message is direct evidence; the Luna description is an interpretation. "
    "A supplied type classification is advisory and never a constraint: do not discard a valid "
    "candidate solely because of it."
)
N16_DESCRIPTIONS = {
    "n16_v4": "Una entidad identificada por el nombre «Prisma», cuya categoría no se especifica.",
    "n16_v4_repeat": "una identidad mencionada explícitamente como el lugar donde está el informe Bruma",
    "n16_v5": "una entidad o lugar identificado como «Prisma»",
}
VARIANTS = ("A", "B", "C")
MODEL = "gpt-5.6-luna"
_N16_SOURCE_PATH = ATLAS_DIR / "call-031-N16-r1.json"
_N16_SOURCE = json.loads(_N16_SOURCE_PATH.read_text(encoding="utf-8"))
CLOG_SYSTEM = _N16_SOURCE["effective_system"]


def _json_hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _classifier_result(case_id: str, reference_index: int) -> dict[str, Any]:
    for path in sorted(CLASSIFIER_DIR.glob("batch-*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row["case_id"] == case_id:
                return row["validated"][reference_index]
    raise ValueError(f"classifier result missing: {case_id}/{reference_index}")


def cases() -> list[dict[str, Any]]:
    calls, _ = frozen_calls()
    n16 = next(x for x in calls if x["case_id"] == "N16" and x["reference_index"] == 1)
    historical = _N16_SOURCE
    source_evidence = json.loads(historical["effective_input"].split("\n", 1)[1])
    result = []
    for name, description in N16_DESCRIPTIONS.items():
        evidence = dict(source_evidence)
        evidence["context"] = description
        result.append({"case_id": name, "user_message": "El informe Bruma está en Prisma.",
                       "reference_index": 1, "evidence": evidence,
                       "classification": _classifier_result("N16", 1),
                       "expected": {"outcome": "AMBIGUOUS", "ambiguous_ids": ["prisma-place", "prisma-project"]},
                       "baseline_case": "N16/r1", "source_call_sha256": hashlib.sha256(_N16_SOURCE_PATH.read_bytes()).hexdigest()})

    # Contrastive candidates are synthetic and identical across A/B/C. They test advice handling,
    # not retrieval recall or note creation; no note content beyond candidate identity/type is sent.
    for case_id, message, description, classification in (
        ("C03", "Prisma empezó este año.", "Entidad llamada Prisma; sin categoría indicada.", _classifier_result("C03", 0)),
        ("C04", "El proyecto Prisma empezó este año.", "Proyecto llamado Prisma; categoría expresada por el usuario.", _classifier_result("C04", 0)),
    ):
        result.append({"case_id": case_id, "user_message": message, "reference_index": 0,
                       "evidence": {"reference": "Prisma", "context": description, "entity_type": "unspecified",
                                    "candidates": [{"id": "prisma-place", "evidence": "Name: Prisma\nType: place"},
                                                   {"id": "prisma-project", "evidence": "Name: Prisma\nType: project"},
                                                   {"id": "prisma-document", "evidence": "Name: Prisma\nType: document"}]},
                       "classification": classification,
                       "expected": ({"outcome": "AMBIGUOUS", "ambiguous_ids": ["prisma-document", "prisma-place", "prisma-project"]}
                                   if case_id == "C03" else {"outcome": "RESOLVED", "id": "prisma-project"}),
                       "baseline_case": None,
                       "source_call_sha256": None})
    return result


def payload(case: dict[str, Any], variant: str) -> dict[str, Any]:
    if variant not in VARIANTS:
        raise ValueError("unknown variant")
    candidates = tuple(ContextualCandidate(id=x["id"], evidence=x["evidence"]) for x in case["evidence"]["candidates"])
    request = ContextualResolutionRequest(reference=case["evidence"]["reference"],
        context=case["evidence"]["context"], entity_type=case["evidence"]["entity_type"], candidates=candidates)
    out = build_openai_payload(request, MODEL, reasoning_effort="medium", max_output_tokens=512)
    out["input"][0]["content"] = CLOG_SYSTEM
    if variant in {"B", "C"}:
        out["input"][0]["content"] += "\n\n" + PROMPT_ADDENDUM
        extra = {"original_user_message": case["user_message"],
                 "type_classification": case["classification"] if variant == "C" else None}
        out["input"].append({"role": "user", "content": json.dumps(extra, ensure_ascii=False, separators=(",", ":"))})
    return out


def frozen_matrix() -> list[dict[str, Any]]:
    return [{"case": c, "variant": v, "payload": payload(c, v)} for c in cases() for v in VARIANTS]


def validate(raw: Any, case: dict[str, Any]) -> dict[str, Any]:
    validate_contextual_decision(raw, frozenset(x["id"] for x in case["evidence"]["candidates"]))
    return {"outcome": raw["outcome"], "id": raw["id"], "ambiguous_ids": raw["ambiguous_ids"]}
