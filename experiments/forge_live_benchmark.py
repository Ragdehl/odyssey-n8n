"""Run one explicitly selected live Hefesto case through the isolated Forge runtime."""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from odyssey_core.context import ContextIndex  # noqa: E402
from odyssey_core.forge import ForgeDraftRepository  # noqa: E402
from odyssey_core.identity_boundary import AuthenticatedActorContext  # noqa: E402
from odyssey_core.local_conversations import ConversationRootResolver  # noqa: E402
from odyssey_core.note_queries import NotesQueryService  # noqa: E402
from odyssey_core.storage import VaultRepository  # noqa: E402
from odyssey_runtime.composition import RuntimeComposition  # noqa: E402
from odyssey_runtime.forge import HefestoDesigner  # noqa: E402
from odyssey_runtime.insights import InsightsService, OpenAIInsightsIris  # noqa: E402

FORGE_MODEL = "gpt-6-luna"
FORGE_REASONING_EFFORT = "low"
IRIS_DEFAULT_MODEL = "gpt-5.6-luna"
FORGE_OUTPUT_LIMIT = 10_000
IRIS_OUTPUT_LIMIT = 1_600
REQUEST_BYTE_LIMIT = 90_000
TOKEN_FRAMING_ALLOWANCE = 2_048

# Standard USD per million tokens, Responses API implicit prompt cache (30m default).
# Keep each model's tariff separate; no custom retention or processing mode is requested.
MODEL_PRICING = {
    FORGE_MODEL: {
        "input": 0.10,
        "cached_input": 0.01,
        "cache_write_30m": 0.125,
        "output": 0.50,
        "source": "https://developers.openai.com/api/docs/pricing",
    },
    IRIS_DEFAULT_MODEL: {
        "input": 0.20,
        "cached_input": 0.02,
        "cache_write_30m": 0.25,
        "output": 1.20,
        "source": "https://developers.openai.com/api/docs/models/gpt-5.6-luna",
    },
}
PRICING_REGIME = "Standard; implicit prompt caching, 30m default; no 12h retention"
OFFLINE_TOKEN_ESTIMATE_PER_BYTE = 0.19225481835108862
OFFLINE_TOKEN_ESTIMATE_BASIS = (
    "approximate ratio calibrated from 112,580 reported input tokens over 585,577 serialized "
    "request bytes in the archived ten-case GPT-5.6 Luna campaign; not a tokenizer"
)
PRIOR_PILOT_COST_ESTIMATE_USD = 0.0197232
AUTHORIZED_CAMPAIGN_BUDGET_USD = 2.0
SPEND_SOURCE = "https://developers.openai.com/api/docs/guides/spend-limits"

CASES: dict[str, dict[str, object]] = {
    "personnage": {
        "message": "Quiero crear un tipo de nota para personajes de libros",
        "scope": {"kind": "create_type"},
        "title": "Personajes de libros; solapamiento Persona/Personnage",
    },
    "piso": {
        "message": "Quiero crear un tipo de nota Piso porque estoy buscando apartamentos y quiero organizar las visitas y poder compararlos",
        "scope": {"kind": "create_type"},
        "title": "Piso; apartamentos, visitas y comparación",
    },
    "receta": {
        "message": "Quiero crear un tipo de nota Receta",
        "scope": {"kind": "create_type"},
        "title": "Receta",
    },
    "libro": {
        "message": "Quiero crear un tipo de nota Libro",
        "scope": {"kind": "create_type"},
        "title": "Libro; comprobar solapamiento Documento",
    },
    "restaurante": {
        "message": "Quiero crear un tipo de nota Restaurante",
        "scope": {"kind": "create_type"},
        "title": "Restaurante",
    },
    "vehiculo": {
        "message": "Quiero crear un tipo de nota Vehículo",
        "scope": {"kind": "create_type"},
        "title": "Vehículo",
    },
    "entrenamiento": {
        "message": "Quiero crear un tipo de nota Entrenamiento para seguir mi progreso",
        "scope": {"kind": "create_type"},
        "title": "Entrenamiento; seguimiento del progreso",
    },
    "profesion": {
        "message": "Añadir Profesión a Persona",
        "scope": {"kind": "create_property", "type_id": "person"},
        "title": "Profesión en Persona",
    },
    "fecha_nacimiento": {
        "message": "Añadir Fecha de nacimiento a Persona; comprueba si ya existe y evita duplicarla",
        "scope": {"kind": "create_property", "type_id": "person"},
        "title": "Fecha de nacimiento existente en Persona",
    },
    "dependencias": {
        "message": "Añadir dependencias entre tareas; revisa las capacidades del esquema y las propiedades existentes",
        "scope": {"kind": "create_property", "type_id": "task"},
        "title": "Dependencias entre tareas; revisar tipo y capacidades",
    },
    # Guided scope: the user states a need and Hefesto chooses the object (20/12).
    "guia_clientes": {
        "message": "Quiero saber qué personas de mis notas son clientes míos y desde cuándo",
        "scope": {"kind": "guide"},
        "title": "Guiado: papel de cliente en Persona (faceta esperada)",
    },
    "guia_plantas": {
        "message": "Quiero llevar el control de mis plantas y de cuándo las riego",
        "scope": {"kind": "guide"},
        "title": "Guiado: plantas (tipo nuevo esperado)",
    },
    "guia_profesion": {
        "message": "Quiero apuntar a qué se dedica cada persona que conozco",
        "scope": {"kind": "guide"},
        "title": "Guiado: profesión de todas las personas (propiedad esperada)",
    },
}


class PreflightResponseClient:
    """Return an explicitly synthetic no-op draft while capturing the real request shape."""

    def __init__(self) -> None:
        self.payload: dict[str, object] | None = None

    def create(self, **payload: object) -> object:
        self.payload = payload
        result = {
            "assistant_text": "Offline preflight only; no provider call.",
            "explanation": "Synthetic preflight response.",
            "outcome": "no_change",
            "type_proposal": None,
            "property_proposals": [],
            "selected_property_ids": [],
            "filter_examples": [],
            "analytics_questions": [],
            "visual_example": None,
            "unresolved_decision": "",
        }
        return SimpleNamespace(
            status="completed",
            output_text=json.dumps(result, ensure_ascii=False, separators=(",", ":")),
            usage=None,
        )


def _json_bytes(value: object) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))


def _request_component_sizes(request: dict[str, object]) -> dict[str, object]:
    messages = request.get("input", [])
    developer = messages[0]["content"] if len(messages) > 0 else ""
    user = messages[1]["content"] if len(messages) > 1 else "{}"
    context = json.loads(user) if isinstance(user, str) else {}
    components = {
        "developer_prompt": len(developer.encode("utf-8"))
        if isinstance(developer, str)
        else _json_bytes(developer),
        "structured_output_schema": _json_bytes(
            request.get("text", {}).get("format", {}).get("schema", {})
        ),
        "serialized_user_context": len(user.encode("utf-8"))
        if isinstance(user, str)
        else _json_bytes(user),
        "context_fields": {key: _json_bytes(value) for key, value in context.items()},
    }
    return {
        "bytes": components,
        "estimated_tokens": {
            key: (
                {
                    name: round(size * OFFLINE_TOKEN_ESTIMATE_PER_BYTE)
                    for name, size in value.items()
                }
                if isinstance(value, dict)
                else round(value * OFFLINE_TOKEN_ESTIMATE_PER_BYTE)
            )
            for key, value in components.items()
        },
    }


def _secure_write(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path.parent, 0o700)
    data = json.dumps(value, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"
    descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)
        handle.flush()
        os.fsync(handle.fileno())


def _assert_output_dir(path: Path) -> Path:
    resolved = path.resolve()
    try:
        resolved.relative_to(Path("/tmp"))
    except ValueError as error:
        raise SystemExit("Benchmark artifacts must stay under /tmp.") from error
    resolved.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(resolved, 0o700)
    return resolved


def _runtime_for_case(
    case_id: str,
    workspace: Path,
    schema: dict[str, object],
    hefesto: HefestoDesigner,
    *,
    iris_enabled: bool,
) -> tuple[RuntimeComposition, OpenAIInsightsIris | None]:
    workspace.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(workspace, 0o700)
    vault_root = workspace / "vault"
    vault_root.mkdir(mode=0o700)
    state_root = workspace / "state"
    state_root.mkdir(mode=0o700)
    context_index = ContextIndex(workspace / "context.sqlite3")
    vault = VaultRepository(vault_root)
    notes = NotesQueryService(vault, schema, context_index)
    iris = OpenAIInsightsIris(max_request_bytes=REQUEST_BYTE_LIMIT) if iris_enabled else None
    insights = None
    if iris is not None:
        insights = InsightsService(
            context_index=context_index,
            root_resolver=ConversationRootResolver(state_root),
            atlas_reader=lambda *_args: (_ for _ in ()).throw(
                AssertionError("Atlas must not be called in the Forge benchmark")
            ),
            iris_interpreter=iris,
            clock=lambda: {"date": "2026-01-01", "time": "12:00:00", "timezone": "UTC"},
        )
    runtime = RuntimeComposition(
        core_execute=lambda *_args, **_kwargs: None,
        refresh_indexes=lambda: None,
        notes_service=notes,
        insights_service=insights,
        vault_repository=vault,
        canonical_schema=schema,
        forge_repository=ForgeDraftRepository(state_root / "forge-drafts.sqlite3"),
        hefesto_designer=hefesto,
        queue_workspace=f"forge-live-{case_id}",
    )
    return runtime, iris


def _prepare_case(case_id: str, root: Path, *, preflight: bool) -> dict[str, object]:
    case = CASES[case_id]
    schema = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    workspace = root / "workspaces" / case_id
    client = PreflightResponseClient() if preflight else None
    hefesto = HefestoDesigner(
        client=client,
        model=FORGE_MODEL,
        max_output_tokens=FORGE_OUTPUT_LIMIT,
        max_request_bytes=REQUEST_BYTE_LIMIT,
        store=False,
    )
    runtime, iris = _runtime_for_case(
        case_id,
        workspace,
        schema,
        hefesto,
        iris_enabled=not preflight and case["scope"]["kind"] == "create_type",  # type: ignore[index]
    )
    actor = AuthenticatedActorContext(str(uuid4()))
    draft_id = str(uuid4())
    scope = case["scope"]
    draft = runtime.notes("forge_begin", {"draft_id": draft_id, "scope": scope}, actor)
    runtime_error = None
    result = None
    try:
        result = runtime.notes(
            "forge_turn",
            {
                "draft_id": draft_id,
                "expected_revision": draft["revision"],
                "message": case["message"],
                "language": "es",
            },
            actor,
        )
    except Exception as error:
        runtime_error = {
            "type": type(error).__name__,
            "code": getattr(error, "code", None),
            "status_code": getattr(error, "status_code", None),
        }
    return {
        "result": result,
        "hefesto": hefesto,
        "iris": iris,
        "workspace": workspace,
        "actor": actor.stable_user_id,
        "draft_id": draft_id,
        "runtime_error": runtime_error,
    }


def _campaign_upper_bound(hefesto_sizes: dict[str, int]) -> dict[str, object]:
    hefesto_input_tokens = sum(size + TOKEN_FRAMING_ALLOWANCE for size in hefesto_sizes.values())
    iris_input_tokens = 7 * (REQUEST_BYTE_LIMIT + TOKEN_FRAMING_ALLOWANCE)
    hefesto_output_tokens = len(CASES) * FORGE_OUTPUT_LIMIT
    iris_output_tokens = 7 * IRIS_OUTPUT_LIMIT
    hefesto_input_cost = (
        hefesto_input_tokens * MODEL_PRICING[FORGE_MODEL]["cache_write_30m"] / 1_000_000
    )
    iris_input_cost = (
        iris_input_tokens * MODEL_PRICING[IRIS_DEFAULT_MODEL]["cache_write_30m"] / 1_000_000
    )
    hefesto_output_cost = hefesto_output_tokens * MODEL_PRICING[FORGE_MODEL]["output"] / 1_000_000
    iris_output_cost = iris_output_tokens * MODEL_PRICING[IRIS_DEFAULT_MODEL]["output"] / 1_000_000
    input_cost = hefesto_input_cost + iris_input_cost
    output_cost = hefesto_output_cost + iris_output_cost
    total = input_cost + output_cost
    total_including_prior = PRIOR_PILOT_COST_ESTIMATE_USD + total
    return {
        "assumptions": {
            "hefesto_cases": len(CASES),
            "maximum_iris_calls": 7,
            "hefesto_output_limit_each": FORGE_OUTPUT_LIMIT,
            "iris_output_limit_each": IRIS_OUTPUT_LIMIT,
            "request_payload_byte_limit_each": REQUEST_BYTE_LIMIT,
            "token_framing_allowance_each": TOKEN_FRAMING_ALLOWANCE,
            "hefesto_model": FORGE_MODEL,
            "hefesto_reasoning_effort": FORGE_REASONING_EFFORT,
            "iris_model": IRIS_DEFAULT_MODEL,
            "pricing_regime": PRICING_REGIME,
            "hefesto_input_price_upper_usd_per_million": MODEL_PRICING[FORGE_MODEL][
                "cache_write_30m"
            ],
            "iris_input_price_upper_usd_per_million": MODEL_PRICING[IRIS_DEFAULT_MODEL][
                "cache_write_30m"
            ],
            "input_price_basis": "30m cache-write rate per model; no cache-read discount",
            "hefesto_output_price_usd_per_million": MODEL_PRICING[FORGE_MODEL]["output"],
            "iris_output_price_usd_per_million": MODEL_PRICING[IRIS_DEFAULT_MODEL]["output"],
            "output_limit_includes_reasoning_tokens": True,
            "cacheable_input_assumed": "all input at each model's 30m cache-write rate",
            "prior_pilot_cost_estimate_usd": PRIOR_PILOT_COST_ESTIMATE_USD,
        },
        "hefesto_input_token_upper_bound": hefesto_input_tokens,
        "iris_input_token_upper_bound": iris_input_tokens,
        "total_input_token_upper_bound": hefesto_input_tokens + iris_input_tokens,
        "hefesto_output_token_upper_bound": hefesto_output_tokens,
        "iris_output_token_upper_bound": iris_output_tokens,
        "total_output_token_upper_bound": hefesto_output_tokens + iris_output_tokens,
        "hefesto_input_cost_upper_usd": round(hefesto_input_cost, 6),
        "iris_input_cost_upper_usd": round(iris_input_cost, 6),
        "hefesto_output_cost_upper_usd": round(hefesto_output_cost, 6),
        "iris_output_cost_upper_usd": round(iris_output_cost, 6),
        "input_cost_upper_usd": round(input_cost, 6),
        "output_cost_upper_usd": round(output_cost, 6),
        "campaign_cost_upper_usd": round(total, 6),
        "total_spend_upper_usd_including_prior_pilot": round(total_including_prior, 6),
        "remaining_authorized_budget_usd_before_campaign": round(
            AUTHORIZED_CAMPAIGN_BUDGET_USD - PRIOR_PILOT_COST_ESTIMATE_USD, 7
        ),
        "authorized_campaign_ceiling_usd": AUTHORIZED_CAMPAIGN_BUDGET_USD,
        "within_authorized_ceiling": total_including_prior <= AUTHORIZED_CAMPAIGN_BUDGET_USD,
        "pricing_checked_date": datetime.now(UTC).date().isoformat(),
        "pricing_sources": {
            FORGE_MODEL: MODEL_PRICING[FORGE_MODEL]["source"],
            IRIS_DEFAULT_MODEL: MODEL_PRICING[IRIS_DEFAULT_MODEL]["source"],
        },
        "token_estimate_basis": OFFLINE_TOKEN_ESTIMATE_BASIS,
        "spend_limit_source": SPEND_SOURCE,
    }


def run_preflight(output_dir: Path) -> int:
    records: dict[str, object] = {}
    hefesto_sizes: dict[str, int] = {}
    for case_id in CASES:
        root = output_dir / "preflight" / case_id
        prepared = _prepare_case(case_id, root, preflight=True)
        hefesto = prepared["hefesto"]
        assert isinstance(hefesto, HefestoDesigner)
        request = hefesto.last_request
        assert request is not None
        request_size = _json_bytes(request)
        hefesto_sizes[case_id] = request_size
        components = _request_component_sizes(request)
        records[case_id] = {
            "mode": "synthetic preflight; provider not called",
            "message": CASES[case_id]["message"],
            "scope": CASES[case_id]["scope"],
            "request_payload_bytes": request_size,
            "estimated_input_tokens": round(request_size * OFFLINE_TOKEN_ESTIMATE_PER_BYTE),
            "request_components": components,
            "request_payload_byte_limit": REQUEST_BYTE_LIMIT,
            "max_output_tokens": FORGE_OUTPUT_LIMIT,
            "model": FORGE_MODEL,
            "reasoning_effort": FORGE_REASONING_EFFORT,
            "request": request,
        }
        if request_size > REQUEST_BYTE_LIMIT:
            raise SystemExit(f"Preflight request size exceeds the limit for case {case_id}.")
    upper = _campaign_upper_bound(hefesto_sizes)
    summary = {
        "mode": "synthetic preflight; no live provider calls",
        "token_estimate_method": OFFLINE_TOKEN_ESTIMATE_BASIS,
        "cases": records,
        "campaign_upper_bound": upper,
        "iris_input_bound_basis": "per-request 90,000-byte cap plus token framing allowance",
    }
    _secure_write(output_dir / "preflight.json", summary)
    print(
        json.dumps(
            {
                "preflight": "PASS",
                "forge_model": FORGE_MODEL,
                "reasoning_effort": FORGE_REASONING_EFFORT,
                "campaign_upper_bound": upper,
                "request_payload_bytes": sum(hefesto_sizes.values()),
                "estimated_input_tokens": round(
                    sum(hefesto_sizes.values()) * OFFLINE_TOKEN_ESTIMATE_PER_BYTE
                ),
            },
            ensure_ascii=False,
        )
    )
    return 0 if upper["within_authorized_ceiling"] else 2


def _validate_live_environment() -> tuple[str, str, str]:
    if not os.environ.get("OPENAI_API_KEY"):
        raise SystemExit("Existing authorized OpenAI credential is not available in this process.")
    if os.environ.get("OPENAI_BASE_URL"):
        raise SystemExit("A non-default OpenAI API base is configured; refusing the benchmark.")
    if os.environ.get("ODYSSEY_FORGE_MODEL") != FORGE_MODEL:
        raise SystemExit(f"Set ODYSSEY_FORGE_MODEL={FORGE_MODEL} only for this process.")
    iris_model = os.environ.get("ODYSSEY_IRIS_MODEL", IRIS_DEFAULT_MODEL)
    if iris_model != IRIS_DEFAULT_MODEL:
        raise SystemExit(
            f"Iris current model {iris_model!r} has no verified campaign price; refusing to change it."
        )
    import openai

    return FORGE_MODEL, iris_model, str(getattr(openai, "__version__", "unknown"))


def _usage_cost_estimate(usage: dict[str, int] | None, model: str) -> float | None:
    if not usage or "input_tokens" not in usage or "output_tokens" not in usage:
        return None
    pricing = MODEL_PRICING.get(model)
    if pricing is None:
        return None
    input_tokens = usage["input_tokens"]
    cached = min(input_tokens, usage.get("cached_input_tokens", 0))
    cache_write = min(input_tokens - cached, usage.get("cache_write_tokens", 0))
    uncached = input_tokens - cached - cache_write
    input_cost = (
        uncached * pricing["input"]
        + cached * pricing["cached_input"]
        + cache_write * pricing["cache_write_30m"]
    ) / 1_000_000
    output_cost = usage["output_tokens"] * pricing["output"] / 1_000_000
    return input_cost + output_cost


def run_live_case(case_id: str, output_dir: Path) -> int:
    model, iris_model, sdk_version = _validate_live_environment()
    artifact = output_dir / "cases" / f"{case_id}.json"
    if artifact.exists():
        raise SystemExit(
            f"Artifact already exists for {case_id}; this runner never repeats a case."
        )
    root = output_dir / "workspaces" / case_id
    try:
        prepared = _prepare_case(case_id, root, preflight=False)
        hefesto = prepared["hefesto"]
        iris = prepared["iris"]
        assert isinstance(hefesto, HefestoDesigner)
        request_bytes = (
            _json_bytes(hefesto.last_request) if hefesto.last_request is not None else None
        )
        hefesto_usage = hefesto.last_usage
        iris_call = isinstance(iris, OpenAIInsightsIris) and iris.last_request is not None
        iris_usage = iris.last_usage if isinstance(iris, OpenAIInsightsIris) else None
        errors = {
            "hefesto": hefesto.last_error,
            "iris": iris.last_error if isinstance(iris, OpenAIInsightsIris) else None,
        }
        usage_costs = [
            _usage_cost_estimate(hefesto_usage, model),
            _usage_cost_estimate(iris_usage, iris_model) if iris_call else 0.0,
        ]
        cost_estimate = (
            sum(value for value in usage_costs if value is not None)
            if all(value is not None for value in usage_costs)
            else None
        )
        stop = (
            prepared["runtime_error"] is not None
            or errors["hefesto"] is not None
            or errors["iris"] is not None
            or _usage_cost_estimate(hefesto_usage, model) is None
            or (iris_call and _usage_cost_estimate(iris_usage, iris_model) is None)
        )
        record = {
            "created_at": datetime.now(UTC).isoformat(),
            "provider_sdk_version": sdk_version,
            "case_id": case_id,
            "case_title": CASES[case_id]["title"],
            "user_message": CASES[case_id]["message"],
            "scope": CASES[case_id]["scope"],
            "actor": "synthetic UUID; value stored in this artifact only",
            "workspace": f"forge-live-{case_id}",
            "models": {"hefesto": model, "iris": iris_model if iris_call else None},
            "attempts": {"hefesto": 1, "iris": int(iris_call), "translation": 0},
            "published": False,
            "notes_read": False,
            "atlas_called": False,
            "hefesto": {
                "request": hefesto.last_request,
                "request_payload_bytes": request_bytes,
                "output": hefesto.last_response,
                "usage": hefesto_usage,
                "latency_ms": hefesto.last_latency_ms,
                "cost_estimate_usd": _usage_cost_estimate(hefesto_usage, model),
                "output_limit": FORGE_OUTPUT_LIMIT,
                "request_byte_limit": REQUEST_BYTE_LIMIT,
            },
            "iris": (
                {
                    "request": iris.last_request,
                    "output": iris.last_response,
                    "usage": iris_usage,
                    "latency_ms": iris.last_latency_ms,
                    "cost_estimate_usd": _usage_cost_estimate(iris_usage, iris_model),
                    "output_limit": IRIS_OUTPUT_LIMIT,
                    "request_byte_limit": REQUEST_BYTE_LIMIT,
                }
                if isinstance(iris, OpenAIInsightsIris) and iris_call
                else {"called": False, "reason": "not a new-type first-turn chart request"}
            ),
            "runtime_result": prepared["result"],
            "runtime_error": prepared["runtime_error"],
            "stop_campaign": stop,
            "case_cost_estimate_usd": (
                round(cost_estimate, 8) if cost_estimate is not None else None
            ),
            "pricing": {
                "regime": PRICING_REGIME,
                "models": MODEL_PRICING,
                "basis": "Token-class usage estimate at the model-specific Standard rates",
                "checked_date": datetime.now(UTC).date().isoformat(),
            },
            "errors": errors,
        }
    except Exception as error:
        record = {
            "created_at": datetime.now(UTC).isoformat(),
            "provider_sdk_version": sdk_version,
            "case_id": case_id,
            "case_title": CASES[case_id]["title"],
            "user_message": CASES[case_id]["message"],
            "scope": CASES[case_id]["scope"],
            "models": {"hefesto": model, "iris": iris_model},
            "published": False,
            "notes_read": False,
            "atlas_called": False,
            "stop_campaign": True,
            "error": {
                "type": type(error).__name__,
                "code": getattr(error, "code", None),
                "status_code": getattr(error, "status_code", None),
            },
        }
        _secure_write(artifact, record)
        print(json.dumps({"case": case_id, "stop_campaign": True, "error": record["error"]}))
        return 2
    _secure_write(artifact, record)
    print(
        json.dumps(
            {
                "case": case_id,
                "hefesto_usage": hefesto_usage,
                "iris_called": iris_call,
                "iris_usage": iris_usage,
                "case_cost_estimate_usd": record["case_cost_estimate_usd"],
                "stop_campaign": stop,
                "artifact": str(artifact),
            },
            ensure_ascii=False,
        )
    )
    return 2 if stop else 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument(
        "--preflight", action="store_true", help="Build all exact request payloads offline."
    )
    parser.add_argument(
        "--case", action="append", choices=tuple(CASES), help="Run exactly one selected case."
    )
    parser.add_argument("--confirm-live-provider-calls", action="store_true")
    arguments = parser.parse_args()
    output_dir = _assert_output_dir(arguments.output_dir)
    if arguments.preflight:
        if arguments.case or arguments.confirm_live_provider_calls:
            parser.error("--preflight cannot be combined with live-case options")
        return run_preflight(output_dir)
    if not arguments.confirm_live_provider_calls:
        parser.error("Live cases require --confirm-live-provider-calls")
    if not arguments.case or len(arguments.case) != 1:
        parser.error(
            "Select exactly one case per invocation; the runner never repeats or batches cases"
        )
    return run_live_case(arguments.case[0], output_dir)


if __name__ == "__main__":
    raise SystemExit(main())
