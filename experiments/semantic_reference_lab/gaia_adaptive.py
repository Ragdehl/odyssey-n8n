"""Isolated Gaia A/B/C and compact-prompt experiment; no execution or writes."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any

from . import gaia, type_gaia_ablation
from .gaia_live import frozen_cases as frozen_gaia_cases, load_frozen_schema
from .type_contextual_ablation import _classifier_result

ROOT = Path(__file__).resolve().parents[2]
RESULTS = ROOT / "docs/experiments/results/gaia-adaptive-20261129"
CLASSIFIER_RECON = ROOT / "docs/experiments/results/safe-type-restriction-20261129/classifier-live-reconciliation.json"
PROMPT_DELTA = ROOT / "experiments/semantic_reference_lab/gaia_adaptive_provenance_delta.txt"
PROMPT_SIMPLIFIED = ROOT / "experiments/semantic_reference_lab/gaia_adaptive_prompt_simplified.txt"
PROMPT_E = ROOT / "docs/experiments/results/gaia-adaptive-e-20261129/prompt-e-autorizado.txt"
ACTUAL_CASE_IDS = ("N01", "N02", "N03", "N04", "N05", "N20", "N21", "N27", "H05", "H10")
VARIANTS = ("A", "B", "C", "D")
BASE_VARIANT = "v2-log"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def canonical(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def _classifier_map() -> dict[tuple[str, int], dict[str, Any]]:
    data = json.loads(CLASSIFIER_RECON.read_text(encoding="utf-8"))
    result = {}
    for case in data["per_case"]:
        for ref in case["references"]:
            output = ref.get("safe_restriction_v1_r1")
            if output is None:
                continue
            result[(case["case_id"], ref["reference_index"])] = {
                "source_case_id": case["case_id"],
                "source_mention": ref["mention"],
                "reference_index": ref["reference_index"],
                "types": list(output["types"]),
                "evidence_status": output["evidence_status"],
                "evidence": output["evidence"],
                "source_output_sha256": sha(canonical(output)),
            }
    return result


def _atlas_result(ref: dict[str, Any], *, counterfactual: bool = False) -> dict[str, Any]:
    result = {key: ref.get(key) for key in ("outcome", "id", "type", "evidence", "candidate_ids", "resolution_source")}
    result["source"] = "frozen_C_backlinks_receipt"
    if counterfactual:
        result["experiment_override"] = "UNRESOLVED_COUNTERFACTUAL"
        result["actual_outcome_preserved"] = ref.get("outcome")
    return result


def _base_cases() -> dict[str, dict[str, Any]]:
    cases = {x["case_id"]: x for x in frozen_gaia_cases()}
    missing = set(ACTUAL_CASE_IDS) - set(cases)
    if missing:
        raise ValueError(f"missing frozen Gaia cases: {sorted(missing)}")
    return cases


def cases() -> list[dict[str, Any]]:
    schema = load_frozen_schema()
    catalog = gaia._ordinary_types(schema)
    classifier = _classifier_map()
    base_cases = _base_cases()
    result: list[dict[str, Any]] = []

    # All ten cases for which the frozen Atlas C result is UNRESOLVED and Gaia V2-log ran.
    for case_id in ACTUAL_CASE_IDS:
        source = copy.deepcopy(base_cases[case_id])
        if not source["eligible"]:
            raise ValueError(f"case is no longer Gaia eligible: {case_id}")
        refs = source["references"]
        for index, ref in enumerate(refs):
            atenea = classifier.get((case_id, index))
            if atenea is None:
                raise ValueError(f"Atenea result missing: {case_id}/{index}")
            ref["atenea"] = atenea
            ref["atlas"] = _atlas_result(ref)
            ref["atenea_mention_matches_gaia"] = atenea["source_mention"].casefold() == str(ref.get("mention", "")).casefold()
        source.update({"scenario_id": case_id, "scenario_kind": "actual_frozen_atlas_unresolved",
                       "counterfactual": False, "ordinary_note_types": catalog,
                       "historical_gaia_v2_log": _historical_output(case_id),
                       "source_case_id": case_id})
        result.append(source)

    # N03 scope control: two different typed references in the same message. The first Atlas
    # result was RESOLVED; it is overridden only in this explicitly marked counterfactual.
    n03 = copy.deepcopy(base_cases["N03"])
    refs = n03["references"]
    refs[0]["outcome"] = "UNRESOLVED"
    for index, ref in enumerate(refs):
        atenea = classifier[("N03", index)]
        ref["atenea"] = atenea
        ref["atlas"] = _atlas_result(ref, counterfactual=(index == 0))
        ref["atenea_mention_matches_gaia"] = atenea["source_mention"].casefold() == str(ref.get("mention", "")).casefold()
    n03.update({"scenario_id": "N03-CF-MULTI-SCOPE", "scenario_kind": "counterfactual_atlas_unresolved",
                "counterfactual": True, "ordinary_note_types": catalog, "historical_gaia_v2_log": None,
                "source_case_id": "N03",
                "expected": {"comparison_only": True, "scope_expectation": {"0": ["document"], "1": ["place"]},
                             "reason": "Atlas ref0 is overridden only for this counterfactual; do not transfer Document scope to the Library reference."}})
    result.append(n03)

    # N08 scope control: Atenea retained Document + Book for one mention. Actual Atlas had
    # already resolved all references, so only the selected reference becomes UNRESOLVED here.
    n08 = copy.deepcopy(base_cases["N08"])
    refs = n08["references"]
    target_index = 1
    refs[target_index]["outcome"] = "UNRESOLVED"
    for index, ref in enumerate(refs):
        atenea = classifier[("N08", index)]
        ref["atenea"] = atenea
        ref["atlas"] = _atlas_result(ref, counterfactual=(index == target_index))
        ref["atenea_mention_matches_gaia"] = atenea["source_mention"].casefold() == str(ref.get("mention", "")).casefold()
    n08.update({"scenario_id": "N08-CF-MULTI-TYPE", "scenario_kind": "counterfactual_atlas_unresolved",
                "counterfactual": True, "ordinary_note_types": catalog, "historical_gaia_v2_log": None,
                "source_case_id": "N08",
                "expected": {"comparison_only": True, "available_type_ids": ["document", "book"],
                             "reason": "Atenea's multi-type result is orienting evidence; proposal decision remains Gaia's."}})
    result.append(n08)

    # C06 was previously exercised as a synthetic multi-reference Gaia control. It has no
    # Atlas receipt; mark the UNRESOLVED states as experimental counterfactuals.
    c06 = next(x for x in type_gaia_ablation.cases() if x["case_id"] == "C06")
    refs = copy.deepcopy(c06["references"])
    for index, ref in enumerate(refs):
        atenea = classifier[("C06", index)]
        ref["atenea"] = atenea
        ref["atlas"] = {"outcome": "UNRESOLVED_COUNTERFACTUAL", "source": "synthetic_Gaia_control_without_Atlas_receipt"}
        ref["atenea_mention_matches_gaia"] = atenea["source_mention"].casefold() == str(ref.get("mention", "")).casefold()
    result.append({"scenario_id": "C06-CF-MULTI-GLOBAL", "scenario_kind": "synthetic_counterfactual_without_Atlas_receipt",
                   "case_id": "C06", "source_case_id": "C06", "request": c06["user_message"],
                   "luna": c06["luna"], "references": refs, "eligible": True,
                   "counterfactual": True, "ordinary_note_types": catalog,
                   "historical_gaia_v2_log": None, "source_expected": c06["source_expected"],
                   "expected": {"comparison_only": True, "reason": "three independent abstentions; no binary identity oracle"}})
    return result


def _historical_output(case_id: str) -> dict[str, Any] | None:
    for folder in ("gaia-v2-log-20261128",):
        for path in sorted((ROOT / "docs/experiments/results" / folder).glob("*.jsonl")):
            for line in path.read_text(encoding="utf-8").splitlines():
                row = json.loads(line)
                if row.get("case_id") == case_id:
                    return {"variant": "gaia_v2_log_historical", "outcome": row.get("outcome"),
                            "validated_decisions": row.get("validated_decisions"),
                            "response_id": row.get("response_id"),
                            "input_sha256": row.get("input_sha256"),
                            "prompt_sha256": row.get("prompt_sha256"),
                            "schema_sha256": row.get("schema_sha256")}
    return None


def _variant_types(case: dict[str, Any], ref: dict[str, Any], variant: str) -> list[Any] | None:
    if ref.get("outcome") != "UNRESOLVED":
        return None
    full = case["ordinary_note_types"]
    types = ref["atenea"]["types"]
    if variant == "A" or not types:
        return full
    selected = [row for row in full if row["id"] in types]
    if len(selected) != len(types):
        raise ValueError(f"Atenea type not in test schema: {case['scenario_id']}/{ref['index']}")
    if variant == "B":
        return list(types)
    return selected


def payload(case: dict[str, Any], variant: str) -> dict[str, Any]:
    if variant not in VARIANTS and variant != "E":
        raise ValueError(f"unknown adaptive Gaia variant: {variant}")
    if variant in ("D", "E"):
        adaptive_variant = "C"
        prompt_path = PROMPT_E if variant == "E" else PROMPT_SIMPLIFIED
        instructions = prompt_path.read_text(encoding="utf-8")
    else:
        adaptive_variant = variant
        base_payload = gaia.build_request(case["luna"], case["references"], load_frozen_schema(), variant=BASE_VARIANT)
        instructions = base_payload["instructions"] + "\n\n" + PROMPT_DELTA.read_text(encoding="utf-8").strip()
        prompt_path = None

    if variant in ("D", "E"):
        base_payload = gaia.build_request(case["luna"], case["references"], load_frozen_schema(), variant=BASE_VARIANT)
    base_payload["instructions"] = instructions
    input_value = json.loads(base_payload["input"])
    input_value["original_user_message"] = case["request"]
    input_value["scenario_id"] = case["scenario_id"]
    input_value["scenario_kind"] = case["scenario_kind"]
    input_value["counterfactual"] = case["counterfactual"]
    input_value.pop("ordinary_note_types", None)
    adapted_refs = []
    for index, ref in enumerate(case["references"]):
        row = next(x for x in input_value["references"] if x["reference_index"] == index)
        row["atlas_result"] = ref["atlas"]
        row["atenea"] = ref["atenea"]
        row["gaia_target"] = ref.get("outcome") == "UNRESOLVED"
        row["atenea_mention_matches_gaia"] = ref["atenea_mention_matches_gaia"]
        if row["gaia_target"]:
            row["available_note_types"] = _variant_types(case, ref, adaptive_variant)
        else:
            row["available_note_types"] = None
        adapted_refs.append(row)
    input_value["references"] = adapted_refs
    input_value["atenea_name"] = "Atenea"
    base_payload["input"] = json.dumps(input_value, ensure_ascii=False, separators=(",", ":"))
    base_payload["adaptive_variant"] = variant
    if variant == "E":
        base_payload["prompt_stage"] = "authorized_E_prompt"
    else:
        base_payload["prompt_stage"] = "simplified_prompt" if variant == "D" else "input_ablation_frozen_prompt_plus_minimal_provenance_delta"
    base_payload["unresolved_indices"] = [i for i, r in enumerate(case["references"]) if r.get("outcome") == "UNRESOLVED"]
    base_payload["effective_prompt_sha256"] = sha(base_payload["instructions"].encode())
    base_payload["effective_input_sha256"] = sha(base_payload["input"].encode())
    return base_payload


def frozen_matrix(variants: tuple[str, ...] = VARIANTS) -> list[dict[str, Any]]:
    return [{"case": case, "variant": variant, "payload": payload(case, variant)}
            for case in cases() for variant in variants]


def validate(raw: Any, case: dict[str, Any]) -> list[dict[str, Any]]:
    return list(gaia.validate_decisions(raw, case["references"], load_frozen_schema(), variant=BASE_VARIANT))


def skip_controls() -> list[dict[str, Any]]:
    """No-provider controls for Atlas AMBIGUOUS/RESOLVED and authenticated SELF."""
    atlas_outputs: dict[str, list[dict[str, Any]]] = {"C03": [], "C04": []}
    atlas_dir = ROOT / "docs/experiments/results/safe-type-restriction-20261129/atlas-safe-restriction"
    for path in sorted(atlas_dir.glob("*.jsonl")):
        for line in path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            if row.get("case_id") in atlas_outputs and row.get("validated"):
                atlas_outputs[row["case_id"]].append({"variant": row["variant"], "decision": row["validated"]})
    frozen = _base_cases()
    self_case = frozen["N11"]
    n08_case = frozen["N08"]
    return [
        {"case_id": "C03", "reason": "Atlas AMBIGUOUS; Gaia dispatch stays closed.", "atlas_results": atlas_outputs["C03"], "provider_calls": 0},
        {"case_id": "C04", "reason": "Atlas RESOLVED; Gaia dispatch stays closed.", "atlas_results": atlas_outputs["C04"], "provider_calls": 0},
        {"case_id": "N11", "reason": "All Atlas references resolved; SELF uses authenticated binding and is not a Gaia entity candidate.",
         "atlas_results": [{"reference_index": i, **_atlas_result(ref)} for i, ref in enumerate(self_case["references"])], "provider_calls": 0},
        {"case_id": "N08-actual", "reason": "Atlas resolved all references; only the explicitly labeled N08 counterfactual appears in the live matrix.",
         "atlas_results": [{"reference_index": i, **_atlas_result(ref)} for i, ref in enumerate(n08_case["references"])], "provider_calls": 0},
    ]

