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

FORGE_MODEL = "gpt-5.6-luna"
IRIS_DEFAULT_MODEL = "gpt-5.6-luna"
FORGE_OUTPUT_LIMIT = 10_000
IRIS_OUTPUT_LIMIT = 1_600
REQUEST_BYTE_LIMIT = 90_000
TOKEN_FRAMING_ALLOWANCE = 2_048

# Conservative GPT-5.6 Luna long-context Standard rates, USD per million tokens.
# The 12h cache-write rate is used for every input token in the campaign upper bound.
PRICE_INPUT = 0.40
PRICE_CACHED_INPUT = 0.04
PRICE_CACHE_WRITE = 1.00
PRICE_OUTPUT = 2.40
PRIOR_PILOT_SPEND_USD = 0.0197232
AUTHORIZED_CAMPAIGN_BUDGET_USD = 2.0
PRICE_SOURCE = "https://developers.openai.com/api/docs/pricing?context-length=long"
MODEL_SOURCE = "https://developers.openai.com/api/docs/models/gpt-5.6-luna"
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
    max_input_tokens = hefesto_input_tokens + iris_input_tokens
    max_output_tokens = len(CASES) * FORGE_OUTPUT_LIMIT + 7 * IRIS_OUTPUT_LIMIT
    input_cost = max_input_tokens * PRICE_CACHE_WRITE / 1_000_000
    output_cost = max_output_tokens * PRICE_OUTPUT / 1_000_000
    total = input_cost + output_cost
    total_including_prior = PRIOR_PILOT_SPEND_USD + total
    return {
        "assumptions": {
            "hefesto_cases": len(CASES),
            "maximum_iris_calls": 7,
            "hefesto_output_limit_each": FORGE_OUTPUT_LIMIT,
            "iris_output_limit_each": IRIS_OUTPUT_LIMIT,
            "request_payload_byte_limit_each": REQUEST_BYTE_LIMIT,
            "token_framing_allowance_each": TOKEN_FRAMING_ALLOWANCE,
            "input_price_upper_usd_per_million": PRICE_CACHE_WRITE,
            "input_price_basis": "12h cache write, long-context Standard rate used conservatively",
            "output_price_usd_per_million": PRICE_OUTPUT,
            "output_limit_includes_reasoning_tokens": True,
            "cacheable_input_assumed": "all input at 12h cache-write maximum; no cache discount",
            "prior_pilot_spend_usd": PRIOR_PILOT_SPEND_USD,
        },
        "hefesto_input_token_upper_bound": hefesto_input_tokens,
        "iris_input_token_upper_bound": iris_input_tokens,
        "total_input_token_upper_bound": max_input_tokens,
        "total_output_token_upper_bound": max_output_tokens,
        "input_cost_upper_usd": round(input_cost, 6),
        "output_cost_upper_usd": round(output_cost, 6),
        "campaign_cost_upper_usd": round(total, 6),
        "total_spend_upper_usd_including_prior_pilot": round(total_including_prior, 6),
        "remaining_authorized_budget_usd_before_campaign": round(
            AUTHORIZED_CAMPAIGN_BUDGET_USD - PRIOR_PILOT_SPEND_USD, 7
        ),
        "authorized_campaign_ceiling_usd": AUTHORIZED_CAMPAIGN_BUDGET_USD,
        "within_authorized_ceiling": total_including_prior <= AUTHORIZED_CAMPAIGN_BUDGET_USD,
        "pricing_checked_date": datetime.now(UTC).date().isoformat(),
        "pricing_source": PRICE_SOURCE,
        "model_source": MODEL_SOURCE,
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
        records[case_id] = {
            "mode": "synthetic preflight; provider not called",
            "message": CASES[case_id]["message"],
            "scope": CASES[case_id]["scope"],
            "request_payload_bytes": request_size,
            "request_payload_byte_limit": REQUEST_BYTE_LIMIT,
            "max_output_tokens": FORGE_OUTPUT_LIMIT,
            "request": request,
        }
        if request_size > REQUEST_BYTE_LIMIT:
            raise SystemExit(f"Preflight request size exceeds the limit for case {case_id}.")
    upper = _campaign_upper_bound(hefesto_sizes)
    summary = {
        "mode": "synthetic preflight; no live provider calls",
        "cases": records,
        "campaign_upper_bound": upper,
        "iris_input_bound_basis": "per-request 90,000-byte cap plus token framing allowance",
    }
    _secure_write(output_dir / "preflight.json", summary)
    print(json.dumps({"preflight": "PASS", "campaign_upper_bound": upper}, ensure_ascii=False))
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


def _usage_cost_upper(usage: dict[str, int] | None) -> float | None:
    if not usage or "input_tokens" not in usage or "output_tokens" not in usage:
        return None
    input_tokens = usage["input_tokens"]
    cached = min(input_tokens, usage.get("cached_input_tokens", 0))
    cache_write = min(input_tokens - cached, usage.get("cache_write_tokens", 0))
    uncached = input_tokens - cached - cache_write
    input_cost = (
        uncached * PRICE_INPUT + cached * PRICE_CACHED_INPUT + cache_write * PRICE_CACHE_WRITE
    ) / 1_000_000
    output_cost = usage["output_tokens"] * PRICE_OUTPUT / 1_000_000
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
            _usage_cost_upper(hefesto_usage),
            _usage_cost_upper(iris_usage) if iris_call else 0.0,
        ]
        cost_upper = (
            sum(value for value in usage_costs if value is not None)
            if all(value is not None for value in usage_costs)
            else None
        )
        stop = (
            prepared["runtime_error"] is not None
            or errors["hefesto"] is not None
            or errors["iris"] is not None
            or _usage_cost_upper(hefesto_usage) is None
            or (iris_call and _usage_cost_upper(iris_usage) is None)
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
                "cost_upper_usd": _usage_cost_upper(hefesto_usage),
                "output_limit": FORGE_OUTPUT_LIMIT,
                "request_byte_limit": REQUEST_BYTE_LIMIT,
            },
            "iris": (
                {
                    "request": iris.last_request,
                    "output": iris.last_response,
                    "usage": iris_usage,
                    "latency_ms": iris.last_latency_ms,
                    "cost_upper_usd": _usage_cost_upper(iris_usage),
                    "output_limit": IRIS_OUTPUT_LIMIT,
                    "request_byte_limit": REQUEST_BYTE_LIMIT,
                }
                if isinstance(iris, OpenAIInsightsIris) and iris_call
                else {"called": False, "reason": "not a new-type first-turn chart request"}
            ),
            "runtime_result": prepared["result"],
            "runtime_error": prepared["runtime_error"],
            "stop_campaign": stop,
            "case_cost_upper_usd": round(cost_upper, 8) if cost_upper is not None else None,
            "pricing": {
                "input_usd_per_million": PRICE_INPUT,
                "cached_input_usd_per_million": PRICE_CACHED_INPUT,
                "cache_write_12h_usd_per_million_upper": PRICE_CACHE_WRITE,
                "output_usd_per_million": PRICE_OUTPUT,
                "basis": "GPT-5.6 Luna long-context Standard; conservative published rates",
                "source": PRICE_SOURCE,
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
                "case_cost_upper_usd": record["case_cost_upper_usd"],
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
