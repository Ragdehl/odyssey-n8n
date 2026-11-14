> **HISTÓRICO NO ACTIVO**: antiguo supervisor y runbook de agentes; no ejecutar sin una autorización y rediseño explícitos.

# Odyssey autonomous development — one native Codex worklist

**Current owner:** scripts/odyssey_agent_cycle.py. The former Testing-first frozen RED
workday, micro-step controller, incremental review controller, reviewer-retry state
machines, and their tests have been retired from active source. Their prior Git
commits and immutable run receipts remain available as historical evidence.
This is NOT a change to the Odyssey user-facing Router/Core/E3 product.

## The only development path

1. A human approves a finite, source-committed JSON worklist of 1–12 independent,
   precisely scoped tasks, each with one or more relevant Python or Node tests.
   For cross-owner/R0 architectural edits use **version 2**: each step must
   include 2–8 bounded `{path, symbol}` anchors to EXISTING, tracked producer
   and consumer source files. The host rejects missing, unsafe or ambiguous
   anchors, and injects the actual source excerpts into the Codex Builder before
   its FIRST coding call. The Builder must prove producer/consumer parity with
   positive AND negative cross-boundary tests before checkpoint. Version 1
   remains only for previously approved/historical small isolated worklists.
   The trusted Pi validates this manifest, the approved integration checkout,
   a clean source commit, a budget quote and current daily pacing BEFORE work.
2. The host creates one isolated agent/<job> worktree. **Codex native** owns each
   implementation step, can delegate a single read-only subagent when useful,
   writes its own tests, and uses focused tests while making changes. No Testing
   specialist writes speculative REDs before the Builder.
3. The host runs deterministic Ruff formatting inside the existing sandbox,
   then checks focused tests, lint and schema. Do not spend a Codex repair
   session on a mechanical format-only failure. Each successful step gets a Git
   checkpoint in the SAME isolated agent branch. Failed changes stay intact
   with the actual test log, not erased or silently converted to success.
   A failed step does not trigger blind paid repairs.
4. Once every approved step passes, the existing full cross-surface Python/Node
   gate runs **once**. Only then do four truly independent, read-only Codex
   reviewers inspect the final pinned source: Generality, Quality, Testing and
   Performance. All four apply reuse-first source comparison and the thin
   coordinator rule; duplicated semantic ownership is blocking. Each verdict
   and its source evidence is preserved.
5. The source-only result and token accounting are saved and an optional
   phone notification is sent by the trusted host. Human approval is still
   required for merge, DEV/PROD deployment and full real GPT/browser/R0
   acceptance. A source-only PASS must NEVER be reported as product accepted.

## Safety that is NOT removed

- One active integration checkout and a single supervisor lock.
- Native OS permission profiles: Builder can read the existing trusted
  Python **virtualenv only** to run focused pytest in its own sandbox. It
  cannot read DEV source, credentials, private vault, or use network; the
  virtualenv is never writable by the model. Its pytest scratch files now go
  exclusively to a **private, owner-only /tmp directory outside the Git tree**;
  this path is permitted for that Builder alone and never contains personal
  source, credentials or the user's vault. Without this explicit scratch path,
  Linux's sandbox caused tempfile/pytest to put synthetic `.env` fixtures in
  the source checkout, which correctly blocked Git checkpoints. Independent
  read-only reviewers cannot access the virtualenv or write to their isolated
  worktree. Host focused gates independently run with Bubblewrap and do NOT
  trust a Builder's assertion that tests passed.
- Native read-only reviewers must **never** require a writable tempfile path.
  Calling `tempfile.gettempdir()` during an audit permission probe failed before
  any Codex session existed. The host now checks reviewer permissions without
  requiring a write-capable directory. If systemd later resumes a clean,
  committed source and an already PASS source gate at `reviewing`, the next
  auditor can start only if its own model log/artifact/token record does NOT
  exist. A potentially billable interrupted review still fails closed.
- Daily token-pacing proxy, preflight budget reserve for all required reviewers,
  reported per-session usage, STOP, a time limit, and no silent unlimited retries.
  **Reported tokens are not real-time billing or a hard in-session cap.**
- The same host now records elapsed time, sampled available RAM, used swap,
  system CPU utilization and optional thermal readings **during each real Codex
  subprocess**. The four final read-only reviewers receive these source-pinned
  host observations and the verified Python/Node test summary; no reviewer
  needs private host access to run pytest. No historic CPU/RAM peaks are
  fabricated for earlier jobs. A tool-less review gets at most one retry;
  a substantive external review can be revisited only once with NEW measured,
  SHA-pinned host evidence. Real blocking defects never turn into PASS by retry.
- Exact approved task scope, clean checkpoints, detached source-only reviews,
  no automatic push, merge or deployment. Historical jobs are immutable.
- **Cross-owner test integrity (G01 audit lesson, 06-11):** the Builder must
  identify the active canonical acceptance and UI navigation owners *before*
  changing validation/browser logic. Do not implement a second per-unit
  disposition contract: reuse the stage acceptance owner for persisted,
  existing-proven and safe-pending meanings. Tests must prove a passing final
  effect first, then tamper exactly one dimension, not invent a self-consistent
  hash that never came from canonical readback. For any changed `.js`, `.cjs`
  or `.mjs`, the **same host supervisor** now executes the complete Node
  integration suite during focused precommit acceptance, not only in final
  audit. This does not substitute for real GPT/Chromium/n8n acceptance.


## Approve a finite worklist

Create and commit e.g. ops/agent-team/approved-worklist.json:

    {
      "version": 1,
      "job": "r0-small-worklist",
      "steps": [
        {
          "id": "generic-contract-1",
          "instruction": "Improve the named existing shared owner for an approved R0 finding, with positive and negative proof.",
          "tests": ["tests/runtime/test_existing_contract.py"]
        }
      ]
    }

A task test may be an existing checked-in test or a new test file created by
Codex at that exact path. A good worklist has short independent steps: 10
approved steps can proceed without repeated human approval, but 10 successful
cycles/day is a **target to measure**, not a guaranteed rate.

    python3 scripts/odyssey_agent_cycle.py plan --job r0-small-worklist \
      --manifest ops/agent-team/approved-worklist.json --token-budget 650000
    python3 scripts/odyssey_agent_cycle.py run --job r0-small-worklist --live
    python3 scripts/odyssey_agent_cycle.py status --job r0-small-worklist
    python3 scripts/odyssey_agent_cycle.py stop --job r0-small-worklist

### Jornada autónoma con reanudación al día siguiente

El **mismo** ejecutor acepta `day --live`. Un único servicio y timer
`odyssey-agent-day.service/.timer` de systemd **del usuario de la Raspberry**
lo invoca de 08:00 a 19:40 (Europe/Paris), cada 20 minutos; no hay un segundo
coordinador ni automatizaciones de ChatGPT. El servicio conserva el bloqueo
`SUPERVISOR.lock` durante la ejecución, por lo que no crea sesiones en paralelo.
Cada tick lee exclusivamente `/home/ragdehl/projects/.odyssey-agent-runs/active-day-job.json`
(0600 y directorio 0700), que especifica un job ya `plan` y su Git SHA,
fecha inicial/final y horario 08–20. El modelo no puede modificar esa autorización.

El host no lanza nuevos modelos fuera del horario, si la cuota diaria local es
insuficiente, si se consumió el presupuesto finito del lote o después del STOP.
Un checkpoint íntegro se retoma al reabrir la ventana, sin repetir commits ni
revisiones; un crash con cambios sin comprobar queda **blocked** y se notifica,
no se reintenta gasto desconocido. La tarea finalizada o bloqueada no vuelve
a relanzarse al siguiente tick. La Raspberry tiene `loginctl Linger=yes`, de
modo que el timer del usuario puede sobrevivir a cierres de sesión y reinicios.
Las notificaciones Android (`ntfy.sh`) son explícitas y en español:
`AGENTES INICIADOS` o `REANUDADOS` al abrir una sesión de trabajo,
`PAUSA POR TOKENS` indicando tarea/auditorías ya validadas y reanudación
programada, `LOTE COMPLETADO` solamente tras todas las auditorías y
`BLOQUEADO` con motivo si no puede continuar. Se envían con título propio,
progreso de tareas y auditores; los pasos aprobados no se repetirán.
Cuando existe configuración de notificaciones, un error de envío del aviso
de inicio bloquea **el inicio de modelos**, y se vuelve a intentar en el
siguiente tick. La confirmación `sent` significa HTTP 2xx del servicio, no
que Android haya mostrado la alerta: eso depende de ntfy y del teléfono.
Los permisos de despliegue, secretos, push y merge no cambian.

**La cuota es un proxy local de tokens CLI**, no una consulta a la cuenta de
Codex; los modelos pueden exceder su reserva durante una sola llamada.
Una excepción explícita por fecha (`agent-pacing-one-day-exception.json`, host
0600) puede conceder **otro margen diario completo** sumando el gasto ya
contabilizado al límite normal. Nunca borra el registro original ni modifica
la cuota real del proveedor; vence automáticamente al cambiar de fecha. No se
prometen diez ciclos por día: se informa del número real de checkpoints.
El resultado completo de un lote se audita una sola vez, no cada 20 minutos.

El servicio instalado se prueba con `systemctl --user status
odyssey-agent-day.timer` y el mismo `day --live`; para pausar todo:
`systemctl --user stop odyssey-agent-day.timer`, y `odyssey_agent_cycle.py
stop --job <job>` marca un STOP duradero. No iniciar otro job sin cambiar la
autorización host explícita. Los recibos antiguos permanecen inmutables.

**Cost quote:** 205k reported tokens reserved for the four reviewers,
100k conservative reported-token headroom per task (initial plus one
   evidence-based repair), plus 50k slack. The
actual native Codex session may exceed this headroom before telemetry arrives:
this is a preflight *reservation*, not an enforcement of an impossible exact
session-token cap. Stop before the next session if reserves are insufficient.

## Verification

Safety, no-model Git workflow, test failures, immutable job IDs, budget refusal,
STOP, native CLI flags, reviewer verdicts and notification receipts:
tests/runtime/test_agent_native_worklist.py.
The official full gate: scripts/odyssey_cross_surface_gate.py.
A focused fake test does not prove a genuine Codex run or 10-step unattended
completion. Real Codex/browser evidence must be documented separately.

Historical detail and former designs: Git history before the removal commit.
