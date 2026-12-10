"""Focused guarded live calls for the approved Atom/Orfeo/Hermes/Polaris contracts."""

from __future__ import annotations

import argparse
import hashlib
import json
import tempfile
from datetime import datetime
from pathlib import Path
from threading import Lock
from zoneinfo import ZoneInfo

from experiments.semantic_reference_lab.first_luna_live import _provider_client
from experiments.semantic_reference_lab.nova_v34_sequential_properties import prepared_cases
from odyssey_core.context import ContextFilter
from odyssey_core.identity_boundary import AuthenticatedActorContext, SelfBindingRepository
from odyssey_core.notes import Note, serialize_note
from odyssey_core.request_planning import (
    PlannerClarification,
    RequestPlan,
    RetrieveAction,
    SelectionCriteria,
)
from odyssey_core.semantic import FastEmbedTextEmbedder, SemanticEntityIndex
from odyssey_core.storage import VaultRepository
from odyssey_core.write_pipeline import _trace_json
from odyssey_core.write_proposals import lower_write_proposal
from odyssey_runtime.write_stages import (
    GuardedContextualReasoner,
    GuardedWriteStageAdapters,
    _atenea_types,
)

ROOT = Path(__file__).resolve().parents[2]
ORIGINAL45 = ROOT / "docs/experiments/results/first-luna-original45-input-20261127.json"
TEST_SCHEMA = ROOT / "tests/fixtures/odyssey-test-note-schema.json"
DEFAULT_TRACE = ROOT / "docs/experiments/results/global-stages-live-multiunit-20261130/trace.json"
FIXED_TIME = {
    "date": "2026-11-14",
    "time": "12:00:00",
    "timezone": "Europe/Paris",
    "timestamp": "2026-11-14T12:00:00+01:00",
}
MULTI_MESSAGE = (
    "Mara inició el proyecto Roble en 2025. El proyecto Roble tiene ocho sedes. "
    "Para la primera afirmación, conserva 2025 sin inventar una fecha exacta; "
    "para la segunda, registra el número de sedes sin deducir otro estado."
)
N10_MESSAGE = "El patinete amarillo es mío."

# Fixtures have independent vaults and indexes; only the stateless model is shared.
_atlas_embedder: FastEmbedTextEmbedder | None = None
_atlas_embedder_init_lock = Lock()
_atlas_embedding_lock = Lock()


def _lock_shared_embeddings(embedder: FastEmbedTextEmbedder) -> FastEmbedTextEmbedder:
    """Keep the shared local model's transient inference buffers single-flight."""
    embed_documents = embedder.embed_documents
    embed_queries = embedder.embed_queries

    def documents(texts):
        with _atlas_embedding_lock:
            return embed_documents(texts)

    def queries(texts):
        with _atlas_embedding_lock:
            return embed_queries(texts)

    embedder.embed_documents = documents
    embedder.embed_queries = queries
    return embedder


def _shared_atlas_embedder() -> FastEmbedTextEmbedder:
    global _atlas_embedder
    with _atlas_embedder_init_lock:
        if _atlas_embedder is None:
            _atlas_embedder = _lock_shared_embeddings(
                FastEmbedTextEmbedder(
                    cache_dir=Path(
                        "/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/embedding-cache"
                    ),
                    local_files_only=True,
                )
            )
        return _atlas_embedder


def _sha(value: object) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _load(path: Path) -> dict:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or value.get("format_version") != 1:
        raise ValueError("unsupported_or_missing_trace")
    return value


def _original_cases(case_ids: set[str] | None = None) -> dict[str, dict]:
    rows = json.loads(ORIGINAL45.read_text(encoding="utf-8"))
    schema = json.loads(TEST_SCHEMA.read_text(encoding="utf-8"))
    selected = {
        row["case_id"]: {"message": row["text"], "schema": schema}
        for row in rows
        if case_ids is None or row.get("case_id") in case_ids
    }
    if case_ids is not None and set(selected) != case_ids:
        raise ValueError("requested case IDs are outside the frozen original45 manifest")
    return selected


def _save(path: Path, trace: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(trace, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _adapter(schema: dict) -> GuardedWriteStageAdapters:
    adapter = object.__new__(GuardedWriteStageAdapters)
    adapter.schema = schema
    adapter.last_usage = None
    adapter.provider_calls = []
    adapter._evidence_lock = Lock()
    adapter.client = _provider_client().with_options(max_retries=0)
    adapter.diagnostic_trace = {
        "provider_calls": [],
        "atlas_resolutions": [],
        "atlas_contextual": [],
    }
    return adapter


def _atlas_fixture(schema: dict):
    temporary = tempfile.TemporaryDirectory(prefix="odyssey-global-stages-atlas-")
    root = Path(temporary.name)
    vault = root / "vault"
    vault.mkdir()
    repository = VaultRepository(vault)
    fixtures = (
        (
            "people/nadia.md",
            "person-nadia",
            "Nadia",
            "person",
            {},
            "Nadia presentó el informe Bruma para el proyecto Nébula.",
        ),
        (
            "people/synthetic-user.md",
            "person-synthetic-user",
            "Synthetic User",
            "person",
            {},
            "Synthetic authenticated user fixture.",
        ),
        (
            "documents/bruma.md",
            "document-bruma",
            "Bruma",
            "document",
            {},
            "Informe Bruma presentado para el proyecto Nébula.",
        ),
        ("projects/nebula.md", "project-nebula", "Nébula", "project", {}, "Proyecto Nébula."),
        (
            "books/livre-bleu.md",
            "book-livre-bleu",
            "Livre Bleu",
            "book",
            {"idioma": "francés", "paginas": 325},
            "Libro en francés de 325 páginas.",
        ),
    )
    for path, note_id, name, note_type, fields, body in fixtures:
        metadata = {
            "id": note_id,
            "name": name,
            "type": note_type,
            "created_at": "2026-11-14T12:00:00+01:00",
            "updated_at": "2026-11-14T12:00:00+01:00",
            "created_by": {"human": None, "app": "synthetic-fixture"},
            "updated_by": {"human": None, "app": "synthetic-fixture"},
            "revision": 1,
            "schema_version": 3,
            **fields,
        }
        target = vault / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(serialize_note(Note(metadata=metadata, content=body)), encoding="utf-8")
    embedder = _shared_atlas_embedder()
    index = SemanticEntityIndex(root / "semantic.sqlite3")
    count = index.rebuild(repository, schema, embedder)
    state = root / "state"
    state.mkdir()
    actor = AuthenticatedActorContext("00000000-0000-4000-8000-000000000001")
    self_bindings = SelfBindingRepository(state, repository, schema)
    self_bindings.bind(actor.stable_user_id, "person-synthetic-user")
    return temporary, repository, index, embedder, count, actor, self_bindings


def _atlas_adapter(
    schema: dict,
    repository: VaultRepository,
    index: SemanticEntityIndex,
    embedder: FastEmbedTextEmbedder,
    actor: AuthenticatedActorContext,
    self_bindings: SelfBindingRepository,
) -> GuardedWriteStageAdapters:
    adapter = _adapter(schema)
    adapter.repository = repository
    adapter.semantic_index = index
    adapter.embedder = embedder
    adapter.actor = actor
    adapter.self_binding_repository = self_bindings
    adapter.contextual_reasoner = GuardedContextualReasoner(adapter._call, adapter.diagnostic_trace)
    return adapter


def _original_atlas_fixture(case_id: str, schema: dict, fixture_rows=None):
    from scripts import odyssey_mvp_fixtures

    temporary = tempfile.TemporaryDirectory(prefix=f"odyssey-global-{case_id}-atlas-")
    root = Path(temporary.name)
    vault = root / "vault"
    vault.mkdir()
    fixture_notes = (
        odyssey_mvp_fixtures.fixture_notes(case_id) if fixture_rows is None else fixture_rows
    )
    for fixture in fixture_notes:
        target = vault / fixture.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(odyssey_mvp_fixtures._markdown(fixture, schema), encoding="utf-8")
    repository = VaultRepository(vault)
    embedder = _shared_atlas_embedder()
    index = SemanticEntityIndex(root / "semantic.sqlite3")
    count = index.rebuild(repository, schema, embedder)
    state = root / "state"
    state.mkdir()
    actor = AuthenticatedActorContext("00000000-0000-4000-8000-000000000001")
    self_bindings = SelfBindingRepository(state, repository, schema)
    self_note = next((row for row in fixture_notes if row.note_id == "alex-test"), None)
    if self_note is not None:
        self_bindings.bind(actor.stable_user_id, self_note.note_id)
    manifest = {
        "case_id": case_id,
        "note_ids": [row.note_id for row in fixture_notes],
        "note_paths": [row.path for row in fixture_notes],
        "indexed_notes": count,
        "embedding_model": embedder.model_name,
        "embedding_version": embedder.model_version,
    }
    return temporary, repository, index, embedder, actor, self_bindings, manifest


def _selected_unit(case: dict, stages: dict) -> tuple[dict, str, dict]:
    operation = stages["orfeo"]["output"]["operations"][0]
    unit = stages["atom"]["output"]["units"][operation.get("unit_index", 0)]
    message = unit.get("fact") if isinstance(unit.get("fact"), str) else case["message"]
    if unit.get("instructions"):
        message += "\n" + "\n".join(str(item) for item in unit["instructions"])
    return operation, message, unit


def _planned_result(case: dict, stages: dict) -> dict:
    operation, message, unit = _selected_unit(case, stages)
    action = operation.get("operation")
    if action == "READ":
        vesta = stages.get("vesta_prepared", {}).get("output", {})
        search_criteria = vesta.get("search_criteria", ())
        bindings = stages.get("atlas", {}).get("output", ())
        references = [
            str(row.get("name") or row.get("mention") or "")
            for row in bindings
            if row.get("state") in {"existing", "self"}
        ]
        hermes = stages.get("hermes", {}).get("output", {})
        query = str(hermes.get("proposition") or message)
        if search_criteria:
            query += "\n" + json.dumps(search_criteria, ensure_ascii=False, separators=(",", ":"))
        filters = tuple(
            ContextFilter(row["field"], row["operator"], row["value"])
            for row in search_criteria
            if isinstance(row, dict)
            and isinstance(row.get("field"), str)
            and isinstance(row.get("operator"), str)
            and row.get("operator") != "identify"
            and row.get("value") is not None
        )
        temporal = stages.get("kronos", {}).get("output", {})
        expressions = temporal.get("expressions") if isinstance(temporal, dict) else None
        if isinstance(expressions, list) and expressions:
            query += "\n" + json.dumps(expressions, ensure_ascii=False, separators=(",", ":"))
        if references:
            query += "\n" + "\n".join(references)
        plan = RequestPlan(
            actions=(
                RetrieveAction(
                    SelectionCriteria(
                        entity=None, query=query, type=None, filters=filters, link_scope=None
                    )
                ),
            ),
            limitations=(),
            presentation_intent="note_set",
        )
        return {"operation": "READ", "plan": _trace_json(plan), "physical_retrieval": False}
    if action != "WRITE":
        clarification = PlannerClarification("WRITE_STAGE_NOT_WRITE")
        return {"operation": action, "plan": _trace_json(clarification), "physical_write": False}

    atlas_bindings = stages.get("atlas", {}).get("output", ())
    gaia = stages.get("gaia", {}).get("output")
    bindings = gaia if isinstance(gaia, list) else atlas_bindings
    unresolved = [
        row for row in bindings if row.get("state") in {"unresolved", "ambiguous", "clarify"}
    ]
    if unresolved:
        clarification = PlannerClarification("IDENTITY_CLARIFICATION")
        return {"operation": "WRITE", "plan": _trace_json(clarification), "physical_write": False}
    plain = [row for row in bindings if row.get("state") == "plain"]
    bindings = [row for row in bindings if row.get("state") != "plain"]
    nova = stages.get("nova_facts_prepared", {}).get("output", {})
    vesta = stages.get("vesta_prepared", {}).get("output", {})
    polaris = stages.get("polaris", {}).get("output", {})
    nova_fact = nova.get("fact")
    if nova_fact is not None:
        fact_result = {
            **nova,
            "fact": {"destination": polaris.get("destination"), "text": nova_fact.get("text")},
        }
    else:
        fact_result = {**nova, "fact": None}
    property_result = {**vesta, "properties": vesta.get("properties", [])}
    occurrence_date = polaris.get("calendar_date")
    try:
        plan = lower_write_proposal(
            bindings=bindings,
            fact_result=fact_result,
            property_result=property_result,
            schema=case["schema"],
            occurrence_date=occurrence_date,
        )
    except Exception as error:
        return {
            "operation": "WRITE",
            "plan": None,
            "physical_write": False,
            "lowering_error_type": type(error).__name__,
            "lowering_error": str(error),
        }
    return {
        "operation": "WRITE",
        "plan": _trace_json(plan),
        "physical_write": False,
        "plain_mentions": plain,
    }


def _record(
    trace: dict,
    adapter: GuardedWriteStageAdapters,
    path: Path,
    case_id: str,
    stage: str,
    output: object,
) -> None:
    calls = adapter.diagnostic_trace["provider_calls"]
    trace["cases"].setdefault(case_id, {}).setdefault("stages", {})[stage] = {
        "output": output,
        "explanation": output.get("explanation") if isinstance(output, dict) else None,
        "provider_call": calls[-1] if calls else None,
    }
    trace["adapter_trace"] = adapter.diagnostic_trace
    _save(path, trace)


def run(phase: int, path: Path, case_ids: list[str] | None = None) -> None:
    if phase == 1 or (phase >= 13 and not path.exists()):
        if phase == 1 and path.exists():
            raise FileExistsError(path)
        trace = {
            "format_version": 1,
            "scope": "synthetic in-process IA stages and logical RequestPlan only; no physical Core/Writer/persistence/runtime",
            "reference_time": FIXED_TIME,
            "cases": {},
        }
    else:
        if not path.is_file():
            raise FileNotFoundError(path)
        trace = _load(path)

    cases = prepared_cases()
    cases.update(_original_cases(set(case_ids) if case_ids else None))
    selected_ids = (
        case_ids or ["N05", "H01"] if phase in (13, 14, 15, 16, 17, 18, 19, 20, 21) else []
    )
    limits = {13: 2, 14: 2, 15: 5, 16: 5, 17: 5, 18: 5, 19: 1, 20: 5, 21: 45}
    if phase in limits and (not selected_ids or len(selected_ids) > limits[phase]):
        raise ValueError(
            f"phase {phase} requires 1-{limits[phase]} original45 case IDs per process"
        )
    schema = (
        cases["N05"]["schema"]
        if phase in (3, 4)
        else cases["H01"]["schema"]
        if phase == 2
        else {"types": []}
    )
    adapter = _adapter(schema)
    try:
        if phase == 1:
            atom_multi = adapter.atom(MULTI_MESSAGE, ())
            _record(trace, adapter, path, "ATOM_ORFEO_MULTI", "atom", atom_multi)
            orfeo_multi = adapter.orfeo(MULTI_MESSAGE, atom_multi)
            _record(trace, adapter, path, "ATOM_ORFEO_MULTI", "orfeo", orfeo_multi)
            hermes_n10 = adapter.luna(N10_MESSAGE, (), FIXED_TIME)
            _record(trace, adapter, path, "N10", "hermes", hermes_n10)
            for case_id in ("N05", "H01"):
                message = cases[case_id]["message"]
                atom = adapter.atom(message, ())
                _record(trace, adapter, path, case_id, "atom", atom)
        elif phase == 2:
            for case_id in ("N05", "H01"):
                message = cases[case_id]["message"]
                hermes = adapter.luna(message, (), FIXED_TIME)
                _record(trace, adapter, path, case_id, "hermes", hermes)
                kronos = adapter.kronos(message, (), FIXED_TIME)
                _record(trace, adapter, path, case_id, "kronos", kronos)
        elif phase == 3:
            for case_id in ("N05", "H01"):
                case_trace = trace["cases"][case_id]["stages"]
                unit = case_trace["atom"]["output"]["units"][0]
                hermes = case_trace["hermes"]["output"]
                kronos = case_trace["kronos"]["output"]
                destination = adapter.polaris(unit, hermes, cases[case_id]["bindings"], kronos)
                _record(trace, adapter, path, case_id, "polaris", destination)
        elif phase in (4, 5, 6):
            for case_id in ("N05", "H01"):
                case = cases[case_id]
                stages = trace["cases"][case_id]["stages"]
                unit = stages["atom"]["output"]["units"][0]
                hermes = stages["hermes"]["output"]
                kronos = stages["kronos"]["output"]
                destination = stages["polaris"]["output"]
                case_adapter = _adapter(case["schema"])
                if phase == 4:
                    atenea = case_adapter.atenea(hermes, case["message"])
                    _record(trace, case_adapter, path, case_id, "atenea", atenea)
                elif phase == 5:
                    atenea = stages["atenea"]["output"]
                    vesta = case_adapter.vesta_prepared(
                        hermes, unit, atenea, case["message"], kronos
                    )
                    _record(trace, case_adapter, path, case_id, "vesta_prepared", vesta)
                else:
                    nova = case_adapter.nova_facts_prepared(hermes, unit, kronos)
                    _record(trace, case_adapter, path, case_id, "nova_facts_prepared", nova)
        elif phase == 7:
            for case_id in ("N25", "N26"):
                case = cases[case_id]
                case_adapter = _adapter(case["schema"])
                atom = case_adapter.atom(case["message"], ())
                _record(trace, case_adapter, path, case_id, "atom", atom)
                orfeo = case_adapter.orfeo(case["message"], atom)
                _record(trace, case_adapter, path, case_id, "orfeo", orfeo)
        elif phase == 8:
            for case_id in ("N25", "N26"):
                case = cases[case_id]
                case_adapter = _adapter(case["schema"])
                hermes = case_adapter.luna(case["message"], (), FIXED_TIME)
                _record(trace, case_adapter, path, case_id, "hermes", hermes)
                kronos = case_adapter.kronos(case["message"], (), FIXED_TIME)
                _record(trace, case_adapter, path, case_id, "kronos", kronos)
        elif phase == 9:
            for case_id in ("N25", "N26"):
                case = cases[case_id]
                stages = trace["cases"][case_id]["stages"]
                case_adapter = _adapter(case["schema"])
                atenea = case_adapter.atenea(stages["hermes"]["output"], case["message"])
                _record(trace, case_adapter, path, case_id, "atenea", atenea)
        elif phase == 10:
            for case_id in ("N25", "N26"):
                case = cases[case_id]
                stages = trace["cases"][case_id]["stages"]
                case_adapter = _adapter(case["schema"])
                unit = stages["atom"]["output"]["units"][0]
                vesta = case_adapter.vesta_prepared(
                    stages["hermes"]["output"],
                    unit,
                    stages["atenea"]["output"],
                    case["message"],
                    stages["kronos"]["output"],
                )
                _record(trace, case_adapter, path, case_id, "vesta_prepared", vesta)
        elif phase in (11, 12):
            fixture_schema = cases["N25"]["schema"]
            (temporary, repository, index, embedder, indexed_count, actor, self_bindings) = (
                _atlas_fixture(fixture_schema)
            )
            try:
                for case_id in ("N25", "N26"):
                    case = cases[case_id]
                    stages = trace["cases"][case_id]["stages"]
                    case_adapter = _atlas_adapter(
                        fixture_schema, repository, index, embedder, actor, self_bindings
                    )
                    if phase == 11:
                        if "atlas" in stages:
                            continue
                        bindings = case_adapter.atlas_prepared(
                            stages["hermes"]["output"],
                            case["message"],
                            stages["atenea"]["output"],
                            stages["vesta_prepared"]["output"].get("search_criteria", ()),
                        )
                        _record(trace, case_adapter, path, case_id, "atlas", bindings)
                        trace["cases"][case_id]["stages"]["atlas"]["fixture_index"] = {
                            "synthetic_notes": indexed_count,
                            "embedding_model": embedder.model_name,
                            "embedding_version": embedder.model_version,
                        }
                    else:
                        if "gaia" in stages:
                            continue
                        bindings = stages["atlas"]["output"]
                        if any(row.get("state") == "unresolved" for row in bindings):
                            gaia = case_adapter.gaia_prepared(
                                stages["hermes"]["output"],
                                bindings,
                                case["message"],
                                stages["atenea"]["output"],
                            )
                            _record(trace, case_adapter, path, case_id, "gaia", gaia)
                        else:
                            _record(
                                trace,
                                case_adapter,
                                path,
                                case_id,
                                "gaia",
                                {
                                    "skipped": "Atlas returned no unresolved references",
                                    "explanation": "Gaia only receives unresolved references after Atlas.",
                                },
                            )
            finally:
                temporary.cleanup()
        elif phase in (13, 14, 15, 16, 17, 18, 19, 20, 21):
            for case_id in selected_ids:
                case = cases[case_id]
                stages = trace["cases"].setdefault(case_id, {}).setdefault("stages", {})
                stage_name = {
                    13: "atom_orfeo",
                    14: "hermes_kronos",
                    15: "atenea",
                    16: "polaris",
                    17: "vesta_prepared",
                    18: "nova_facts_prepared",
                    19: "atlas",
                    20: "gaia",
                    21: "logical_result",
                }[phase]
                already_recorded = (
                    stage_name in stages
                    or (phase == 13 and {"atom", "orfeo"} <= set(stages))
                    or (phase == 14 and {"hermes", "kronos"} <= set(stages))
                    or any(
                        error.get("phase") == phase
                        for error in trace["cases"][case_id].get("stage_errors", ())
                    )
                )
                if already_recorded:
                    continue
                case_adapter = None
                try:
                    if phase == 13:
                        case_adapter = _adapter(case["schema"])
                        if "atom" not in stages:
                            atom = case_adapter.atom(case["message"], ())
                            _record(trace, case_adapter, path, case_id, "atom", atom)
                        else:
                            atom = stages["atom"]["output"]
                        if "orfeo" not in stages:
                            orfeo = case_adapter.orfeo(case["message"], atom)
                            _record(trace, case_adapter, path, case_id, "orfeo", orfeo)
                    elif phase == 14:
                        operation, unit_message, unit = _selected_unit(case, stages)
                        if operation.get("operation") not in {"WRITE", "READ"}:
                            for name in ("hermes", "kronos"):
                                _record(
                                    trace,
                                    _adapter(case["schema"]),
                                    path,
                                    case_id,
                                    name,
                                    {"skipped": "Orfeo selected no supported operation"},
                                )
                            continue
                        case_adapter = _adapter(case["schema"])
                        if "hermes" not in stages:
                            hermes = case_adapter.luna(unit_message, (), FIXED_TIME)
                            _record(trace, case_adapter, path, case_id, "hermes", hermes)
                        if "kronos" not in stages:
                            kronos = case_adapter.kronos(unit_message, (), FIXED_TIME)
                            _record(trace, case_adapter, path, case_id, "kronos", kronos)
                    elif phase == 15:
                        operation, unit_message, _unit = _selected_unit(case, stages)
                        if operation.get("operation") not in {"WRITE", "READ"}:
                            result = {"skipped": "Orfeo selected no supported operation"}
                            case_adapter = _adapter(case["schema"])
                        else:
                            case_adapter = _adapter(case["schema"])
                            result = case_adapter.atenea(stages["hermes"]["output"], unit_message)
                        _record(trace, case_adapter, path, case_id, "atenea", result)
                    elif phase == 16:
                        operation, _unit_message, unit = _selected_unit(case, stages)
                        if operation.get("operation") != "WRITE" or unit.get("fact") is None:
                            result = {"skipped": "Polaris is only prepared for factual WRITE units"}
                            _record(
                                trace, _adapter(case["schema"]), path, case_id, "polaris", result
                            )
                            continue
                        hermes = stages["hermes"]["output"]
                        atenea = stages["atenea"]["output"]
                        provisional_refs = tuple(
                            {
                                "ref": f"r{index}",
                                "state": "provisional",
                                "mention": row.get("mention"),
                                "candidate_types": _atenea_types(atenea, index),
                                "self_claim": row.get("self_claim"),
                            }
                            for index, row in enumerate(hermes.get("references", ()))
                            if isinstance(row, dict)
                        )
                        case_adapter = _adapter(case["schema"])
                        result = case_adapter.polaris(
                            unit, hermes, provisional_refs, stages["kronos"]["output"]
                        )
                        _record(trace, case_adapter, path, case_id, "polaris", result)
                    elif phase == 17:
                        operation, unit_message, unit = _selected_unit(case, stages)
                        if operation.get("operation") not in {"WRITE", "READ"}:
                            result = {"skipped": "Orfeo selected no supported operation"}
                            case_adapter = _adapter(case["schema"])
                        else:
                            case_adapter = _adapter(case["schema"])
                            result = case_adapter.vesta_prepared(
                                stages["hermes"]["output"],
                                unit,
                                stages["atenea"]["output"],
                                unit_message,
                                stages["kronos"]["output"],
                            )
                        _record(trace, case_adapter, path, case_id, "vesta_prepared", result)
                    elif phase == 18:
                        operation, _unit_message, unit = _selected_unit(case, stages)
                        if operation.get("operation") != "WRITE" or unit.get("fact") is None:
                            result = {
                                "skipped": "Nova Facts is only prepared for factual WRITE units"
                            }
                            _record(
                                trace,
                                _adapter(case["schema"]),
                                path,
                                case_id,
                                "nova_facts_prepared",
                                result,
                            )
                            continue
                        case_adapter = _adapter(case["schema"])
                        result = case_adapter.nova_facts_prepared(
                            stages["hermes"]["output"], unit, stages["kronos"]["output"]
                        )
                        _record(trace, case_adapter, path, case_id, "nova_facts_prepared", result)
                    elif phase == 19:
                        if case["message"] == "":
                            result = {"skipped": "empty original input"}
                            _record(trace, _adapter(case["schema"]), path, case_id, "atlas", result)
                            continue
                        _operation, _message, unit = _selected_unit(case, stages)
                        operation = stages["orfeo"]["output"]["operations"][0].get("operation")
                        if operation not in {"WRITE", "READ"}:
                            result = {"skipped": "Orfeo selected no supported operation"}
                            _record(trace, _adapter(case["schema"]), path, case_id, "atlas", result)
                            continue
                        (
                            temporary,
                            repository,
                            index,
                            embedder,
                            actor,
                            self_bindings,
                            fixture_manifest,
                        ) = _original_atlas_fixture(case_id, case["schema"])
                        try:
                            case_adapter = _atlas_adapter(
                                case["schema"], repository, index, embedder, actor, self_bindings
                            )
                            atenea = stages["atenea"]["output"]
                            vesta = stages.get("vesta_prepared", {}).get("output", {})
                            bindings = case_adapter.atlas_prepared(
                                stages["hermes"]["output"],
                                case["message"],
                                atenea,
                                vesta.get("search_criteria", ()),
                            )
                            _record(trace, case_adapter, path, case_id, "atlas", bindings)
                            trace["cases"][case_id]["stages"]["atlas"]["fixture_index"] = (
                                fixture_manifest
                            )
                            _save(path, trace)
                        finally:
                            temporary.cleanup()
                    elif phase == 20:
                        operation, unit_message, _unit = _selected_unit(case, stages)
                        atlas_bindings = stages.get("atlas", {}).get("output", ())
                        if operation.get("operation") != "WRITE" or not any(
                            row.get("state") == "unresolved" for row in atlas_bindings
                        ):
                            result = {
                                "skipped": "Gaia is selected only for unresolved WRITE references"
                            }
                            _record(trace, _adapter(case["schema"]), path, case_id, "gaia", result)
                        else:
                            case_adapter = _adapter(case["schema"])
                            result = case_adapter.gaia_prepared(
                                stages["hermes"]["output"],
                                atlas_bindings,
                                unit_message,
                                stages["atenea"]["output"],
                            )
                            _record(trace, case_adapter, path, case_id, "gaia", result)
                    else:
                        result = _planned_result(case, stages)
                        _record(trace, adapter, path, case_id, "logical_result", result)
                except Exception as error:
                    if str(error) == "synthetic_provider_budget_guard_rejected":
                        trace["cases"].setdefault(case_id, {}).setdefault(
                            "stage_errors", []
                        ).append(
                            {
                                "phase": phase,
                                "stage": stage_name,
                                "error_type": type(error).__name__,
                                "error": "synthetic_provider_budget_guard_rejected",
                            }
                        )
                        _save(path, trace)
                        raise
                    trace["cases"].setdefault(case_id, {}).setdefault("stage_errors", []).append(
                        {
                            "phase": phase,
                            "stage": stage_name,
                            "error_type": type(error).__name__,
                            "error": str(error),
                        }
                    )
                    if case_adapter is not None and case_adapter.diagnostic_trace:
                        trace["cases"][case_id]["adapter_trace_on_error"] = (
                            case_adapter.diagnostic_trace
                        )
                    _save(path, trace)
        else:
            raise ValueError("unknown global stage phase")
    finally:
        trace["input_sha256"] = {
            case_id: _sha(case["message"])
            for case_id, case in cases.items()
            if isinstance(case.get("message"), str)
        }
        trace["input_sha256"].update(
            {
                "N10": _sha(N10_MESSAGE),
                "ATOM_ORFEO_MULTI": _sha(MULTI_MESSAGE),
            }
        )
        trace["recorded_at"] = datetime.now(ZoneInfo("UTC")).isoformat()
        trace["adapter_trace"] = adapter.diagnostic_trace
        _save(path, trace)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--phase", type=int, choices=tuple(range(1, 22)), required=True)
    parser.add_argument("--trace", type=Path, default=DEFAULT_TRACE)
    parser.add_argument("--case-ids", help="Comma-separated original45 case IDs for phases 13-21")
    args = parser.parse_args()
    case_ids = args.case_ids.split(",") if args.case_ids else None
    run(args.phase, args.trace, case_ids)


if __name__ == "__main__":
    main()
