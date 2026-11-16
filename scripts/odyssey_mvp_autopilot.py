#!/usr/bin/env python3
"""One durable host-side Codex tick for the approved Odyssey recovery MVP.

A systemd user timer repeats ticks. Only a read-only reviewer can confirm a
builder's documented real-browser E2E. No changes to the Odyssey product's
semantic routing; this is an operator-side process supervisor.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import signal
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from scripts.odyssey_mvp_fixtures import prepare as prepare_fixture

REPO = Path("/home/ragdehl/projects/odyssey-recovery-pre-router-20261113")
STATE = Path("/home/ragdehl/.local/state/odyssey/mvp-autopilot-20261115")
VAULT = Path("/home/ragdehl/.local/state/odyssey/mvp-e2e-synthetic-vault")
EVIDENCE = Path("/home/ragdehl/.local/state/odyssey/mvp-e2e-evidence")
GUARD = Path("/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/budget_state.py")
POLICY = REPO / "ops/agent-team/autonomous-mvp-policy.md"
SEMANTIC_REVIEW_POLICY = REPO / "ops/agent-team/semantic-variation-validator.md"
APPROVED = ("C09", "R02", "C08", "R01", "C06", "C07", "C03", "X02", "X03")
PENDING = ("C01", "C02", "C04", "C05", "C10", "C11", "R03", "X01")
# Case IDs are operator scheduling metadata, never language-specific product logic.
REPAIR_GROUPS = (
    (
        "trace",
        ("C03", "C06", "R01", "C07", "C08", "C09", "R02", "X02"),
        "FIRST repair shared observability: correlate request_id across original UI, n8n CLEANROOM, "
        "runtime stage, planner, provider guard, Git and replay; emit nonsecret stage/error reason "
        "and exact runtime module fingerprint. Diagnose replay that re-bills the provider.",
    ),
    (
        "calendar",
        ("C03", "C06"),
        "Fix generic Calendar Day ownership, temporal materialization and atomic references; "
        "don't match specific phrases or names. Use newly available structured stage evidence.",
    ),
    (
        "read",
        ("R01",),
        "Fix generic structured READ and incoming backlinks without second generative answerer "
        "or writes; inspect actual CLEANROOM integration safely.",
    ),
)
# Limit consecutive stalled repair attempts, NEVER productive repair/test cycles.
MAX_STALLED_REPAIRS_PER_GROUP = 3
MAX_SECONDS_BUILDER = 1500
MAX_SECONDS_REVIEW = 720
TZ = ZoneInfo("Europe/Paris")


def now() -> str:
    return datetime.now(TZ).isoformat(timespec="seconds")


def atomically_write(path: Path, data: str) -> None:
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(data, encoding="utf-8")
    tmp.replace(path)


def save(state: dict) -> None:
    state["updated_at"] = now()
    atomically_write(STATE / "status.json", json.dumps(state, ensure_ascii=False, indent=2) + "\n")
    summary = (
        "Odyssey MVP — supervisor autónomo Raspberry\n"
        f"Actualizado: {state['updated_at']}\n"
        f"Estado: {state.get('status', 'unknown')} · caso: {state.get('current_case', '-')}\n"
        f"E2E confirmados: {len(state.get('passed', []))}/{len(APPROVED)} aprobados; "
        f"{len(PENDING)} casos con decisiones de producto pendientes\n"
        f"Confirmados: {', '.join(state.get('passed', [])) or 'ninguno'}\n"
        f"Último resultado: {state.get('last_summary', 'sin ciclos nuevos')}\n"
        f"Presupuesto API: {state.get('budget', {}).get('available_usd', 'sin verificar')} USD disponibles "
        "(de los 7 USD ya autorizados; conservador)\n"
        f"Ciclos hoy: {state.get('cycles_today', 0)} (sin límite artificial)\n"
        f"Bloqueo real: {state.get('needs_user_reason', 'ninguno')}\n"
    )
    atomically_write(STATE / "status.md", summary)


def load() -> dict:
    p = STATE / "status.json"
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    result = {
        "version": 1,
        "status": "initialized",
        "passed": [],
        "cursor": 0,
        "cycles_today": 0,
        "date": "",
        "attempts": {},
        "current_case": None,
        "last_summary": "Autorización del usuario registrada; sin E2E nuevos",
        "needs_user_reason": None,
        "budget": {},
        "history": [],
    }
    save(result)
    return result


def notify(title: str, body: str) -> None:
    import runpy

    cleaned = re.sub(
        r"(?i)(sk-[a-z0-9_-]{10,}|bearer\s+\S+|api[_-]?key\s*[:=]\s*\S+)", "[redactado]", body
    )
    try:
        publish = runpy.run_path("/home/ragdehl/.local/bin/odyssey-codex-ntfy.py")["publish"]
        ok = publish(title[:100], cleaned[:900], "robot")
        if not ok:
            print("NOTIFY_FAILED", title, flush=True)
    except Exception as exc:
        print("NOTIFY_ERROR", type(exc).__name__, flush=True)


def check_budget() -> dict:
    env = dict(os.environ, PYTHONPATH=str(REPO))
    cmd = [sys.executable, str(GUARD), "--check-reserve"]
    run = subprocess.run(
        cmd, cwd=REPO, env=env, capture_output=True, text=True, timeout=15, check=False
    )
    try:
        data = json.loads(run.stdout)
    except ValueError:
        data = {"status": "INVALID_LEDGER", "error": "unparseable_budget"}
    if (
        run.returncode != 0
        or data.get("status") != "VERIFIED"
        or data.get("can_reserve_one") is not True
    ):
        raise RuntimeError("guard_no_capacity_or_invalid:" + str(data.get("status")))
    if data.get("cap_usd") != 7.0:
        raise RuntimeError("guard_authorized_cap_changed")
    return data


def attest_cleanroom_runtime(case: str, service_env: dict) -> Path:
    """Check only non-secret runtime fields and ready UI, then save the evidence."""
    from urllib.request import urlopen

    proc = subprocess.run(
        ["systemctl", "--user", "show", "-P", "MainPID", "odyssey-mvp-synthetic-runtime.service"],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
        env=service_env,
    )
    pid = int(proc.stdout.strip())
    if pid <= 0:
        raise RuntimeError("synthetic_runtime_process_not_running")
    expected = {
        "ODYSSEY_SYNTHETIC_PROVIDER_GUARD": "1",
        "ODYSSEY_SYNTHETIC_BUDGET_MAX_NEW_CALLS": "5",
        "ODYSSEY_TEST_CLOCK_NOW": "2026-11-14T12:00:00+01:00",
        "ODYSSEY_VAULT_ROOT": str(VAULT),
        "ODYSSEY_SCHEMA_PATH": str(REPO / "tests/fixtures/odyssey-test-note-schema.json"),
        "ODYSSEY_ACTOR": "synthetic-e2e-20261115",
    }
    observed = {}
    for item in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0"):
        k, sep, v = item.partition(b"=")
        key = k.decode("ascii", "ignore")
        if sep and key in expected:
            observed[key] = v.decode("utf-8", "replace")
    if observed != expected:
        raise RuntimeError("synthetic_runtime_attestation_mismatch")
    for url in ("http://127.0.0.1:18790/", "http://127.0.0.1:18878/healthz"):
        with urlopen(url, timeout=4) as response:
            if response.status != 200:
                raise RuntimeError("synthetic_cleanroom_http_failure")
    report = {
        "case": case,
        "verified_at": now(),
        "runtime_pid": pid,
        "environment_nonsecret": observed,
        "host_ui_http_status": 200,
        "cleanroom_n8n_http_status": 200,
        "scope": "synthetic only; not a provider-call or E2E success attestation",
    }
    path = EVIDENCE / f"preflight-{case}-current.json"
    atomically_write(path, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
    return path


def codex_execution_environment() -> dict[str, str]:
    """Provide the installed local test browser to every autonomous Codex turn."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env["PATH"] = "/home/ragdehl/.local/bin:/usr/local/bin:/usr/bin:/bin:" + env.get("PATH", "")
    home = Path.home()
    browser = home / ".cache/puppeteer/chrome/linux_arm-154.0.8037.57/chrome-linux-arm64/chrome"
    libraries = home / ".local/share/odyssey-recovery-e2e/chromium-libs"
    if not browser.is_file() or not libraries.is_dir():
        raise RuntimeError("Original synthetic Chrome E2E binary or libraries unavailable")
    env["ODYSSEY_E2E_CHROME"] = str(browser)
    ld_paths = (
        str(libraries / "usr/lib/aarch64-linux-gnu"),
        str(libraries / "lib/aarch64-linux-gnu"),
    )
    env["LD_LIBRARY_PATH"] = ":".join(
        (*ld_paths, *([env["LD_LIBRARY_PATH"]] if env.get("LD_LIBRARY_PATH") else []))
    )
    return env


def call_codex(
    args: list[str], prompt: str, log: Path, seconds: int, state: dict
) -> tuple[int, str]:
    env = codex_execution_environment()
    # No credentials or budget ledger directories are added to the writable sandbox.
    with log.open("w", encoding="utf-8") as out:
        process = subprocess.Popen(
            args,
            stdin=subprocess.PIPE,
            stdout=out,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=REPO,
            env=env,
            start_new_session=True,
        )
        assert process.stdin is not None
        process.stdin.write(prompt)
        process.stdin.close()
        begun = time.monotonic()
        last_heartbeat = begun
        try:
            while process.poll() is None:
                elapsed = time.monotonic() - begun
                if elapsed >= seconds:
                    os.killpg(process.pid, signal.SIGINT)
                    try:
                        process.wait(timeout=12)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait(timeout=10)
                    return 124, "timeout"
                if elapsed - (last_heartbeat - begun) >= 900:
                    notify(
                        "Odyssey | agentes trabajando",
                        f"Caso {state['current_case']}; {int(elapsed // 60)} min en este ciclo. "
                        f"Confirmados {len(state['passed'])}/{len(APPROVED)}, presupuesto verificado {state['budget'].get('available_usd')} USD. "
                        "El supervisor vigila tiempo, bloqueo y reanudación.",
                    )
                    last_heartbeat = time.monotonic()
                time.sleep(5)
        except BaseException:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGINT)
            raise
    return process.returncode or 0, "finished"


def marker(body: str, key: str) -> str:
    found = re.findall(r"^" + re.escape(key) + r":\s*(.+?)\s*$", body, flags=re.MULTILINE)
    return found[-1].strip() if found else ""


def independent_review_passes(body: str, case: str) -> bool:
    """A forgiving semantic judge cannot override hard evidence requirements."""
    return (
        marker(body, "REVIEW_CASE") == case
        and marker(body, "REVIEW_HARD_GATES") == "PASS"
        and marker(body, "REVIEW_SEMANTICS") in ("EXACT", "ACCEPTABLE")
        and marker(body, "REVIEW_VERDICT") == "PASS"
    )


def safe_evidence_path(raw: str) -> Path | None:
    """Accept a single E2E file path even if an optional audit note follows it.

    The Builder may append e.g. "(auditoría: /path/to/audit)". Never treat
    a builder's verdict as acceptance; this only finds the candidate file.
    """
    path_token = raw.strip().split(" (", 1)[0]
    if not path_token or path_token == "NONE":
        return None
    path = Path(path_token)
    try:
        resolved = path.resolve(strict=True)
    except OSError:
        return None
    if not resolved.is_file() or not resolved.is_relative_to(EVIDENCE.resolve()):
        return None
    return resolved


def has_real_execution_evidence(path: Path) -> bool:
    """A past NO may be a cosmetic deviation; examine real traces, not preflights."""
    if path.stat().st_size > 2_000_000:
        return False
    body = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix == ".json":
        try:
            data = json.loads(body)
        except ValueError:
            return False
        return bool(
            isinstance(data, dict)
            and (
                isinstance(data.get("request"), dict)
                and isinstance(data.get("response"), dict)
                or isinstance(data.get("request_id"), str)
                and (
                    isinstance(data.get("initial_ui_e2e"), dict)
                    or isinstance(data.get("observed_browser"), dict)
                )
            )
        )
    if path.suffix == ".md":
        return (
            "request_id" in body
            and ("E2E real" in body or "UI original" in body or "navegador" in body)
            and ("Git" in body or "Markdown" in body)
        )
    return False


def archived_e2e_for_independent_review(state: dict) -> tuple[dict, Path] | None:
    """Recover completed E2E evidence not counted due to a previous parser error."""
    already_passed = set(state.get("passed", []))
    reviewed_under_current_policy = {
        h.get("case") for h in state.get("history", []) if h.get("review_policy_version") == 2
    }
    # Inspect only the most recent usable real execution for a case under
    # this semantic policy. Never repeat every failed attempt indefinitely.
    for entry in reversed(state.get("history", [])):
        case = entry.get("case")
        if (
            case not in APPROVED
            or case in already_passed
            or case in reviewed_under_current_policy
            or entry.get("rc") != 0
        ):
            continue
        result = Path(entry.get("builder_result", ""))
        if not result.is_file():
            continue
        body = result.read_text(encoding="utf-8", errors="replace")
        milestone = marker(body, "MILESTONE_E2E")
        if marker(body, "CASE_ID") != case or milestone not in ("PASS", "NO"):
            continue
        evidence = safe_evidence_path(marker(body, "E2E_EVIDENCE"))
        if evidence is not None and (milestone == "PASS" or has_real_execution_evidence(evidence)):
            return entry, evidence
    return None


def review_archived_e2e(state: dict) -> bool:
    """Review one historical successful real E2E without repeating a product call.

    Return True when a candidate has consumed this tick (success or failure).
    The old vault is not reused: read-only audit must inspect the frozen
    evidence and its source snapshot and must reject missing provenance.
    """
    match = archived_e2e_for_independent_review(state)
    if match is None:
        return False
    entry, evidence = match
    case = entry["case"]
    entry["review_attempted"] = True
    entry["review_policy_version"] = 2
    state["status"] = "review_running"
    state["current_case"] = case
    save(state)
    index = len(state.get("history", []))
    review = STATE / f"recovered-review-{index}-{case}.md"
    tolerance_rules = SEMANTIC_REVIEW_POLICY.read_text(encoding="utf-8")
    prompt = (
        "MANDATO DE EVALUACIÓN SEMÁNTICA: "
        + tolerance_rules
        + "\n"
        + f"REVISIÓN INDEPENDIENTE EN SOLO LECTURA, CASO {case}. "
        "No llamar IA del producto, no enviar ningún mensaje ni modificar archivos. "
        f"Lee la evidencia congelada {evidence}, el resultado del Builder "
        f"{entry['builder_result']}, AGENTS.md, la matriz de 17 casos y el contrato "
        "de generalidad. Audita integralmente la frase literal, respuesta de UI, "
        "efectos físicos Markdown/Git, recarga, replay, recibos y trazabilidad, "
        "identidad y NoteSchema. El vault actual pertenece a OTRO test y NO debe "
        "usarse para desmentir el estado físico archivado. Busca también las bóvedas "
        f"Git archivadas en {EVIDENCE / 'vault-archives'} y correlaciona su commit "
        "con el caso cuando los datos congelados lo permitan. Correlación de proveedor "
        "y revisión independiente deben tener pruebas verificables. Rechaza cualquier "
        "auditoría autocertificada, escenario no autorizado o evidencia insuficiente. "
        "Ninguna lógica por frase, idioma, orden o tipo ordinario. "
        "Aunque Builder dijera MILESTONE_E2E: NO, examina el efecto real; "
        "un desvío cosmético puede ser ACCEPTABLE. No rebajes requisitos duros: "
        "si falta evidencia de replay, trazabilidad o integridad, marca INCONCLUSIVE. "
        "No confundir una preferencia de redacción con un invariante ni tolerar hechos nuevos. "
        f"Al final emite REVIEW_CASE: {case}, REVIEW_HARD_GATES: PASS|FAIL|UNKNOWN, "
        "REVIEW_SEMANTICS: EXACT|ACCEPTABLE|MATERIAL|UNKNOWN y "
        "REVIEW_VERDICT: PASS|FAIL|INCONCLUSIVE, con motivos/evidencias. "
        "Un PASS certifica solo este caso, no toda la matriz."
    )
    cmd = [
        "codex",
        "exec",
        "-s",
        "read-only",
        "-m",
        "gpt-6-luna",
        "-c",
        'model_reasoning_effort="low"',
        "-C",
        str(REPO),
        "-o",
        str(review),
        "-",
    ]
    result, _ = call_codex(
        cmd,
        prompt,
        STATE / f"recovered-review-{index}-{case}.log",
        MAX_SECONDS_REVIEW,
        state,
    )
    review_text = review.read_text(encoding="utf-8", errors="replace") if review.exists() else ""
    entry["review_file"] = str(review)
    entry["semantic_review"] = {
        "hard_gates": marker(review_text, "REVIEW_HARD_GATES") or "UNKNOWN",
        "semantics": marker(review_text, "REVIEW_SEMANTICS") or "UNKNOWN",
        "verdict": marker(review_text, "REVIEW_VERDICT") or "INCONCLUSIVE",
    }
    accepted = result == 0 and independent_review_passes(review_text, case)
    entry["review_pass"] = accepted
    if accepted:
        state["passed"].append(case)
        state["cursor"] = 0
        state["status"] = "case_completed"
        state["last_summary"] = (
            f"{case}: E2E anterior aceptado por revisor independiente; sin repetir llamadas IA"
        )
        notify(
            "Odyssey | E2E validado",
            f"{case} verificado con evidencia archivada. {len(state['passed'])}/{len(APPROVED)} aprobados.",
        )
    else:
        state["status"] = "continuing"
        evaluation = entry["semantic_review"]
        state["last_summary"] = (
            f"{case}: revisión de evidencia anterior; semántica={evaluation['semantics']}, "
            f"integridad={evaluation['hard_gates']}, dictamen={evaluation['verdict']}. "
            f"Ver {review}"
        )
    save(state)
    return True


def source_fingerprint() -> str:
    """Hash the actual executable checkout content, not docs or commit timestamps.

    Changing a document or writing another audit cannot authorize a new E2E.
    Uncommitted and untracked product/harness code is included.
    """
    scan_paths = (
        "odyssey_core",
        "odyssey_runtime",
        "odyssey_web",
        "workflows",
        "config",
        "tests/recovery_real_e2e",
        "scripts",
    )
    tracked = subprocess.run(
        ["git", "-C", str(REPO), "ls-files", "-z", "--", *scan_paths],
        capture_output=True,
        check=True,
    ).stdout
    untracked = subprocess.run(
        [
            "git",
            "-C",
            str(REPO),
            "ls-files",
            "-z",
            "--others",
            "--exclude-standard",
            "--",
            *scan_paths,
        ],
        capture_output=True,
        check=True,
    ).stdout
    digest = hashlib.sha256()
    for name in sorted(set((tracked + untracked).split(b"\x00")) - {b""}):
        rel = name.decode("utf-8")
        if rel in {"scripts/odyssey_mvp_autopilot.py"}:
            continue
        path = REPO / rel
        if not path.is_file():
            continue
        if path.stat().st_size > 2_000_000:
            continue
        digest.update(name + b"\x00")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def regression_cases() -> list[str]:
    """Executable approved E2Es: X03 depends on pending C01."""
    return [case for case in APPROVED if case != "X03"]


def initialize_repair_control(state: dict) -> None:
    """Migrate old round-robin without repeating E2E on unchanged code."""
    if state.get("repair_protocol") == 2:
        return
    state["repair_protocol"] = 2
    state["repair_group_index"] = 0
    state["repair_stalled"] = {}
    state["repair_blockers"] = {}
    state.setdefault("repair_attempts", {})
    state.setdefault("e2e_signatures", {})
    state.setdefault("pending_retest", [])
    if not state.get("history"):
        state["pending_retest"] = regression_cases()
    state["last_summary"] = (
        "Antibucle v2: reparar diagnóstico general primero; tras cada cambio "
        "de producto hacer E2E y regresión de los ocho casos aprobados ejecutables."
    )
    save(state)


def next_untried_case(state: dict) -> str | None:
    current = source_fingerprint()
    queue = state.setdefault("pending_retest", [])
    while queue:
        case = queue[0]
        if case in state.get("passed", []) or (
            current in state.setdefault("e2e_signatures", {}).get(case, [])
        ):
            queue.pop(0)
            continue
        return case
    return None


def next_repair_group(state: dict) -> tuple[int, tuple] | None:
    """Skip certified groups and stalled approaches; try other common causes."""
    start = state.get("repair_group_index", 0) % len(REPAIR_GROUPS)
    for offset in range(len(REPAIR_GROUPS)):
        index = (start + offset) % len(REPAIR_GROUPS)
        name, cases, goal = REPAIR_GROUPS[index]
        if all(case in state.get("passed", []) for case in cases):
            continue
        if state.setdefault("repair_stalled", {}).get(name, 0) >= MAX_STALLED_REPAIRS_PER_GROUP:
            continue
        return index, (name, cases, goal)
    return None


def run_repair_cycle(state: dict) -> None:
    """Repair shared cause, then E2E *and regression*; continue while productive."""
    if any(
        "codex exec" in line
        for line in subprocess.run(
            ["pgrep", "-af", "^codex exec"], capture_output=True, text=True, check=False
        ).stdout.splitlines()
    ):
        state["status"] = "waiting_other_codex"
        save(state)
        return
    selected = next_repair_group(state)
    if selected is None:
        state["status"] = "needs_user"
        unresolved = [c for c in regression_cases() if c not in state.get("passed", [])]
        blockers = state.get("repair_blockers", {})
        if unresolved:
            state["needs_user_reason"] = (
                "Varios intentos sin cambios verificables en los mecanismos comunes; "
                f"casos pendientes: {', '.join(unresolved)}. Diagnósticos: "
                + "; ".join(blockers.values())
            )
        else:
            state["needs_user_reason"] = (
                "8/8 E2E certificados; X03 requiere C01 y quedan decisiones pendientes."
            )
        state["last_summary"] = state["needs_user_reason"]
        save(state)
        notify("Odyssey | intervención técnica o decisión necesaria", state["needs_user_reason"])
        return
    idx, (name, cases, goal) = selected
    signature_before = source_fingerprint()
    state.setdefault("repair_attempts", {})[name] = state["repair_attempts"].get(name, 0) + 1
    attempt = state["repair_attempts"][name]
    stalled = state.setdefault("repair_stalled", {}).get(name, 0)
    state["status"] = "repair_running"
    state["current_case"] = name
    state["last_summary"] = (
        f"Reparación {name}, intento {attempt}, {stalled} sin cambios recientes; "
        "después toca E2E de la versión nueva y regresión global."
    )
    save(state)
    report = STATE / f"repair-{name}-{attempt}.md"
    log = STATE / f"repair-{name}-{attempt}.log"
    prior = [h for h in reversed(state.get("history", [])) if h.get("case") in cases][:8]
    attempts = [h for h in reversed(state.get("repair_history", [])) if h.get("group") == name][:4]
    prompt = (
        "OBJETIVO: CICLO CONTINUO CORREGIR -> PROBAR E2E -> REGRESIÓN -> "
        "CORREGIR DE NUEVO SI FALLA. ESTA SESIÓN CORRIGE: NO LLAMES A LA IA "
        "DEL PRODUCTO NI EJECUTES EL NAVEGADOR; el supervisor realizará los E2E. "
        "Lee AGENTS.md, docs/architecture/generic-semantic-execution.md, "
        "ops/agent-team/semantic-variation-validator.md. "
        f"Grupo {name}; casos {', '.join(cases)}. Objetivo: {goal}\n"
        f"Historial de diagnósticos: {json.dumps(attempts, ensure_ascii=False)[:4000]}\n"
        f"Evidencia física: {json.dumps(prior, ensure_ascii=False)[:7500]}\n"
        "Inspecciona y PRESERVA cambios de trabajo no confirmados de otros agentes. "
        "Si no se sabe qué etapa falló, desarrolla trazas seguras por request_id, "
        "categoría de error y huella de código activo. La ausencia de diagnóstico "
        "no es justificación para abandonar sin intentar instrumentar. "
        "Si ya hubo un intento sin cambio, investiga una alternativa técnica "
        "DIFERENTE y explica qué has descubierto. "
        "El fallo de C03 y C06 es MATERIAL cuando no se escribe el hecho: "
        "no se trata de una diferencia de estilo. Una tautología de nombre/tipo "
        "sí puede ser aceptable sin perseguir una frase exacta. "
        "Implementa la reparación del mecanismo general, sin reglas por texto, "
        "orden, nombre, pronombre, idioma ni tipo ordinario. "
        "Realiza pruebas focales Y regresiones unitarias de otros mecanismos. "
        "No modifiques oráculos pendientes, datos privados, DEV/PROD ni "
        "workflows remotos que no puedas operar de forma autorizada. "
        "Preserva presupuesto y evidencias. "
        f"Final obligatorio: REPAIR_GROUP: {name}; REPAIR_OUTCOME: CHANGED|BLOCKED; "
        "REPAIR_REASON: causa y corrección o bloqueo específico; "
        "REPAIR_TESTS: pruebas locales ejecutadas."
    )
    args = [
        "codex",
        "exec",
        "--approve-for-me",
        "-c",
        "sandbox_workspace_write.network_access=true",
        "-m",
        "gpt-6-luna",
        "-c",
        'model_reasoning_effort="medium"',
        "-C",
        str(REPO),
        "--add-dir",
        str(EVIDENCE),
        "-o",
        str(report),
        "-",
    ]
    rc, why = call_codex(args, prompt, log, MAX_SECONDS_BUILDER, state)
    signature_after = source_fingerprint()
    body = report.read_text(encoding="utf-8", errors="replace") if report.exists() else ""
    productive = signature_after != signature_before and rc == 0
    state.setdefault("repair_history", []).append(
        {
            "at": now(),
            "group": name,
            "attempt": attempt,
            "code_changed": signature_after != signature_before,
            "rc": rc,
            "report": str(report),
            "before": signature_before,
            "after": signature_after,
        }
    )
    state["repair_history"] = state["repair_history"][-50:]
    state["repair_group_index"] = (idx + 1) % len(REPAIR_GROUPS)
    if productive:
        old_passes = list(state.get("passed", []))
        if old_passes:
            state.setdefault("historical_passes", []).append(
                {"at": now(), "signature": signature_before, "cases": old_passes}
            )
        # Any material product change may regress previously successful cases.
        state["passed"] = []
        state["pending_retest"] = regression_cases()
        state["repair_stalled"] = {}
        state["repair_blockers"] = {}
        state["status"] = "repair_ready_for_regression"
        state["last_summary"] = (
            f"Cambio comprobable en {name}; E2E más regresión de todos los casos "
            f"aprobados ejecutables: {', '.join(state['pending_retest'])}; {report}"
        )
        notify("Odyssey | corrección y nueva regresión E2E", state["last_summary"])
    else:
        count = state["repair_stalled"].get(name, 0) + 1
        state["repair_stalled"][name] = count
        state.setdefault("repair_blockers", {})[name] = (
            f"{name}: {count} diagnósticos sin cambio comprobable ({why}), "
            f"ver {report}; {body[:280]}"
        )
        state["status"] = "repair_no_progress"
        state["last_summary"] = (
            f"{name} no ha producido código nuevo "
            f"({count}/{MAX_STALLED_REPAIRS_PER_GROUP} sin progreso); "
            "pasará a otra estrategia o mecanismo, no repetirá E2E."
        )
        if count >= MAX_STALLED_REPAIRS_PER_GROUP:
            notify("Odyssey | mecanismo sin progreso", state["repair_blockers"][name])
    save(state)


def selected_case(state: dict) -> str | None:
    available = [case for case in APPROVED if case != "X03" and case not in state["passed"]]
    if not available:
        return None
    pos = state["cursor"] % len(available)
    return available[pos]


def run_tick(state: dict) -> None:
    today = datetime.now(TZ).date().isoformat()
    if state.get("date") != today:
        state["date"] = today
        state["cycles_today"] = 0
    if state["status"] == "needs_user":
        save(state)
        return
    initialize_repair_control(state)
    case = next_untried_case(state)
    if case is None:
        if all(c in state.get("passed", []) for c in regression_cases()):
            state["status"] = "needs_user"
            state["needs_user_reason"] = (
                "8/8 E2E aprobados ejecutables certificados sobre esta versión; "
                "X03 depende de C01 y hay casos de la matriz pendientes de decisión. "
                "I01-I10 están aprobados como casos adicionales que requieren fixtures."
            )
            state["last_summary"] = state["needs_user_reason"]
            save(state)
            notify("Odyssey | 8 casos E2E validados", state["last_summary"])
            return
        run_repair_cycle(state)
        return
    if any(
        "codex exec" in ln
        for ln in subprocess.run(
            ["pgrep", "-af", "^codex exec"], capture_output=True, text=True, check=False
        ).stdout.splitlines()
    ):
        state["status"] = "waiting_other_codex"
        state["last_summary"] = (
            "Otro Codex activo; se evita escritor en paralelo y se reintentará en el próximo tick."
        )
        save(state)
        return
    try:
        state["budget"] = check_budget()
    except Exception as exc:
        state["status"] = "needs_user"
        state["needs_user_reason"] = (
            "Guard de 7 USD sin margen verificable (" + str(exc)[:130] + ")"
        )
        save(state)
        notify("Odyssey | presupuesto detenido", state["needs_user_reason"])
        return
    # Build and verify the Git-committed NoteSchema fixture before any E2E
    # runner or Codex session. This is an operator responsibility, not a
    # semantic product path or a task that the model must remember.
    try:
        fixture = prepare_fixture(case, VAULT, EVIDENCE / "vault-archives")
        state["fixture"] = fixture
    except Exception as exc:
        state["status"] = "recover_next_tick"
        state["last_summary"] = (
            f"Preparación automática del vault sintético falló "
            f"({type(exc).__name__}: {str(exc)[:110]}); se reintentará"
        )
        save(state)
        notify("Odyssey | fixture sintética", state["last_summary"])
        return
    # The provider guard permits five attempts per runtime *process*. Restarting
    # only our isolated synthetic runtime resets this per-process counter;
    # immutable receipts/settlements and the $7 lifetime cap are never reset.
    service_env = dict(os.environ)
    runtime_dir = f"/run/user/{os.getuid()}"
    service_env.setdefault("XDG_RUNTIME_DIR", runtime_dir)
    service_env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={runtime_dir}/bus")
    try:
        subprocess.run(
            ["systemctl", "--user", "restart", "odyssey-mvp-synthetic-runtime.service"],
            env=service_env,
            check=True,
            capture_output=True,
            text=True,
            timeout=40,
        )
        import urllib.request

        for _ in range(25):
            try:
                with urllib.request.urlopen("http://172.19.0.1:28777/healthz", timeout=2) as reply:
                    if reply.status == 200:
                        break
            except (OSError, TimeoutError):
                pass
            time.sleep(2)
        else:
            raise RuntimeError("synthetic_runtime_health_unavailable")
    except Exception as exc:
        state["status"] = "recover_next_tick"
        state["last_summary"] = (
            f"Runtime sintético no disponible ({type(exc).__name__}); reintento próximo tick"
        )
        save(state)
        notify("Odyssey | reparación infraestructura", state["last_summary"])
        return
    try:
        preflight = attest_cleanroom_runtime(case, service_env)
        state["preflight"] = str(preflight)
    except Exception as exc:
        state["status"] = "recover_next_tick"
        state["last_summary"] = (
            f"Preflight del runtime/UI sintético no verificable ({type(exc).__name__}: "
            f"{str(exc)[:80]}); reintento sin gasto de Codex"
        )
        save(state)
        notify("Odyssey | infraestructura", state["last_summary"])
        return
    tested_signature = source_fingerprint()
    state["pending_retest"].pop(0)
    state.setdefault("e2e_signatures", {}).setdefault(case, []).append(tested_signature)
    state["e2e_signatures"][case] = state["e2e_signatures"][case][-5:]
    state["cycles_today"] += 1
    index = sum(state.get("attempts", {}).values()) + 1
    state["attempts"][case] = state["attempts"].get(case, 0) + 1
    state["current_case"] = case
    state["status"] = "builder_running"
    state["last_summary"] = (
        f"Intento {state['attempts'][case]} de {case}; se busca E2E real, no solo tests locales"
    )
    save(state)
    notify(
        "Odyssey | ciclo iniciado",
        f"{case} · ciclo {state['cycles_today']} de hoy (sin límite artificial), "
        f"confirmados {len(state['passed'])}/{len(APPROVED)}; "
        f"margen API {state['budget']['available_usd']:.3f} USD.",
    )
    result = STATE / f"builder-{index}-{case}.md"
    log = STATE / f"builder-{index}-{case}.log"
    policy = POLICY.read_text(encoding="utf-8")
    tolerance_rules = SEMANTIC_REVIEW_POLICY.read_text(encoding="utf-8")
    prev = (STATE / "status.md").read_text(encoding="utf-8")
    prev_review = (
        (STATE / "last-review.md").read_text(encoding="utf-8")
        if (STATE / "last-review.md").exists()
        else ""
    )
    prompt = (
        "MANDATO AUTÓNOMO VIGENTE — LEER AGENTS.md Y SKILLS ACTUALES.\n"
        + policy
        + "\nVALIDADOR SEMÁNTICO IA VIGENTE:\n"
        + tolerance_rules
        + f"\nCASO ÚNICO DE ESTE CICLO: {case}. No cambiar otros oráculos ni repetir casos ya revisados.\n"
        "FASE: revisar evidencias y precondiciones; ejecutar UN intento E2E inicial real con IA y guard, "
        "más replay del MISMO request_id si es necesario para la idempotencia. "
        "Si falla, diagnosticar con evidencia por etapa sin volver a enviar la "
        "misma petición facturable bajo idéntico código; el supervisor hará "
        "una nueva fase de reparación y regresión. NO modificar producto "
        "durante la fase de verificación salvo reparación imprescindible "
        "perfectamente registrada; la separación reparación y E2E es preferente. "
        "No perseguir diferencias cosméticas, pero no aceptar hechos omitidos. "
        "Documentar hechos físicos, diffs, Git, reload y replay. Si el replay "
        "arriesga doble llamada al proveedor, registrar el defecto y detener. "
        "Si infraestructura cleanroom necesita ajuste, restaurar solo rutas de prueba permitidas. "
        "No usar sudo, docker DEV/PROD, datos personales ni --dangerously-bypass. "
        "El NoteSchema de TEST debe inyectarse; el antiguo vault concept no es oráculo.\n"
        "PRECONDICIONES YA PREPARADAS POR EL SUPERVISOR: la bóveda contiene las notas canónicas "
        "y un commit Git inicial limpio. NO borres ni vuelvas a preparar el vault durante este ciclo. "
        "Comprueba los tipos, la identidad previa y las ausencias del caso.\n"
        "No salir tras un test unitario, documento o componente: alcanzar E2E real o describir siguiente bloqueo técnico reproducible. "
        "Una variación cosmética o redundancia derivable íntegramente de la petición puede ser "
        "ACCEPTABLE sin arreglarla: no repetir indefinidamente para lograr texto exacto. "
        "Si integridad y semántica son válidas, envía el E2E como candidato para revisión "
        "independiente. Si inventa hechos, omite la operación, pierde contenido o duplica, "
        "es fallo MATERIAL y debes reparar el mecanismo general. "
        "Nunca convertir un test verde en permiso para hardcoding. Entrega evidencias auditables. "
        "No editar estado privado del supervisor. Evita commits que incluyan los tres archivos preexistentes modificados.\n"
        f"ATESTACIÓN HOST DE CLEANROOM: {state['preflight']} (JSON sin secretos). "
        "Guard, NoteSchema, vault y reloj se han verificado contra el entorno del proceso REAL "
        "de systemd y la UI ya está levantada en http://127.0.0.1:18790/. "
        "No volver a bloquear porque falte el host UI o un endpoint /__test que no existe. "
        "El smoke antiguo browser.mjs tiene una aserción obsoleta sobre envelope HTTP; "
        "para E2E usar el harness live_case.mjs y verificar comportamiento literal.\n"
        f"ESTADO PREVIO:\n{prev[:3000]}\nÚLTIMA AUDITORÍA:\n{prev_review[-2200:]}\n"
        f"SALIDA FINAL, cuatro líneas obligatorias:\nCASE_ID: {case}\nMILESTONE_E2E: PASS|NO\n"
        "NEXT_STATE: CONTINUE|DONE_ALL_APPROVED|BLOCKED_BUDGET|BLOCKED_NEEDS_USER\n"
        "E2E_EVIDENCE: /ruta/absoluta/a/prueba/real o NONE\n"
    )
    args = [
        "codex",
        "exec",
        "--approve-for-me",
        "-c",
        "sandbox_workspace_write.network_access=true",
        "-m",
        "gpt-6-luna",
        "-c",
        'model_reasoning_effort="medium"',
        "-C",
        str(REPO),
        "--add-dir",
        str(VAULT),
        "--add-dir",
        str(EVIDENCE),
        "-o",
        str(result),
        "-",
    ]
    rc, why = call_codex(args, prompt, log, MAX_SECONDS_BUILDER, state)
    final = result.read_text(encoding="utf-8", errors="replace") if result.exists() else ""
    headline = " ".join(final.strip().splitlines()[-8:])[-600:]
    state["last_summary"] = f"{case} Builder rc={rc} {why}: {headline[:250]}"
    state["status"] = "review_pending" if marker(final, "MILESTONE_E2E") == "PASS" else "continuing"
    reviewed_pass = False
    evidence_candidate = safe_evidence_path(marker(final, "E2E_EVIDENCE"))
    evidence = str(evidence_candidate) if evidence_candidate is not None else ""
    if (
        rc == 0
        and marker(final, "CASE_ID") == case
        and marker(final, "MILESTONE_E2E") == "PASS"
        and evidence not in ("", "NONE")
        and Path(evidence).is_file()
    ):
        state["status"] = "review_running"
        save(state)
        review = STATE / f"review-{index}-{case}.md"
        reviewer_prompt = (
            f"REVISIÓN INDEPENDIENTE SOLO LECTURA, CASE {case}. Lee AGENTS.md, "
            "docs/architecture/generic-semantic-execution.md, matriz aprobada y evidencias reales. "
            f"Inspecciona Builder: {result}, prueba E2E: {evidence}, repo actual, git diff y pruebas físicas. "
            "NO llamadas de proveedor ni cambios. Solo confirmar PASS si verifica de forma independiente "
            "literal del caso, UI original→n8n CLEANROOM→runtime→IA real→Markdown/Git→reload/replay, "
            "schema sintético, sin hacks por frase/orden/tipo ordinario, y sin modificar oráculos pendientes. "
            "Diferenciar ejecución de componente, screenshots y E2E real. Si no hay trazabilidad, FAIL.\n"
            f"Identificar el caso REVIEW_CASE: {case}; aplicar obligatoriamente el formato completo "
            "de las dos puertas descrito en el mandato del validador semántico, con motivos y rutas.\n"
        )
        tolerance_rules = SEMANTIC_REVIEW_POLICY.read_text(encoding="utf-8")
        reviewer_prompt = (
            "MANDATO DE EVALUACIÓN SEMÁNTICA: "
            + tolerance_rules
            + "\n"
            + reviewer_prompt
            + "\nSeparar expresamente puertas duras y equivalencia semántica. "
            "No exigir coincidencia literal o cuerpo vacío preferido si la diferencia "
            "solo repite nombre/tipo y no hay hechos nuevos. "
            "No aprobar falta de evidencia, invención o pérdida. "
            f"Al final emite REVIEW_CASE: {case}, REVIEW_HARD_GATES: PASS|FAIL|UNKNOWN, "
            "REVIEW_SEMANTICS: EXACT|ACCEPTABLE|MATERIAL|UNKNOWN y "
            "REVIEW_VERDICT: PASS|FAIL|INCONCLUSIVE."
        )
        review_args = [
            "codex",
            "exec",
            "-s",
            "read-only",
            "-m",
            "gpt-6-luna",
            "-c",
            'model_reasoning_effort="low"',
            "-C",
            str(REPO),
            "-o",
            str(review),
            "-",
        ]
        rv, _ = call_codex(
            review_args,
            reviewer_prompt,
            STATE / f"review-{index}-{case}.log",
            MAX_SECONDS_REVIEW,
            state,
        )
        body = review.read_text(encoding="utf-8", errors="replace") if review.exists() else ""
        atomically_write(STATE / "last-review.md", body)
        state["last_semantic_review"] = {
            "case": case,
            "hard_gates": marker(body, "REVIEW_HARD_GATES") or "UNKNOWN",
            "semantics": marker(body, "REVIEW_SEMANTICS") or "UNKNOWN",
            "verdict": marker(body, "REVIEW_VERDICT") or "INCONCLUSIVE",
            "evidence": evidence,
        }
        reviewed_pass = rv == 0 and independent_review_passes(body, case)
    if reviewed_pass:
        state["passed"].append(case)
        state["cursor"] = 0
        state["last_summary"] = (
            f"{case}: PASS_REAL_E2E verificado por auditor externo; evidencia {evidence}"
        )
        state["status"] = "case_completed"
        notify(
            "Odyssey | E2E validado",
            f"{case} aprobado y verificado; {len(state['passed'])}/{len(APPROVED)} casos. {evidence[:110]}",
        )
    else:
        # The next tick moves to another case; a single difficult case never blocks the queue.
        state["cursor"] += 1
        state["status"] = "continuing"
        state["last_summary"] += " · sin PASS E2E independiente; se continúa en el siguiente ciclo"
        notify(
            "Odyssey | progreso",
            f"Caso {case} sin cierre E2E aún (rc {rc}); siguiente caso o nueva estrategia en próximo tick. "
            f"{len(state['passed'])}/{len(APPROVED)} aprobados verificados.",
        )
    history = state.setdefault("history", [])
    history.append(
        {
            "at": now(),
            "case": case,
            "rc": rc,
            "review_pass": reviewed_pass,
            "builder_result": str(result),
            "evidence": evidence,
        }
    )
    state["history"] = history[-100:]
    if source_fingerprint() != tested_signature:
        # If a builder changed the product during verification, that starts
        # a new version; old successes are not proof against regression.
        state["passed"] = []
        state["pending_retest"] = regression_cases()
        state["last_summary"] += (
            " · código modificado durante verificación: "
            "nueva regresión completa de la versión actual"
        )
    try:
        state["budget"] = check_budget()
    except Exception:
        pass  # the next tick must recheck and will fail closed
    save(state)


def main() -> int:
    os.umask(0o077)
    for directory in (STATE, VAULT, EVIDENCE):
        directory.mkdir(parents=True, exist_ok=True, mode=0o700)
    if len(sys.argv) > 1 and sys.argv[1] == "status":
        print(json.dumps(load(), ensure_ascii=False, indent=2))
        return 0
    if len(sys.argv) > 1 and sys.argv[1] == "resume":
        state = load()
        state["status"] = "initialized"
        state["needs_user_reason"] = None
        save(state)
        return 0
    with (STATE / "supervisor.lock").open("w") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("Another supervised cycle is already running.")
            return 0
        state = load()
        try:
            run_tick(state)
        except BaseException as exc:
            state["status"] = "recover_next_tick"
            state["last_summary"] = (
                f"Fallo supervisor {type(exc).__name__}: {str(exc)[:120]}; siguiente tick reintentará"
            )
            save(state)
            notify("Odyssey | reintento automático", state["last_summary"])
            raise
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
