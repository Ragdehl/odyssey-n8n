# Planner de agente único para el pipeline WRITE secuencial (V3.3, sin Apolo WRITE)

**Estado:** integrado detrás de una opción, `ODYSSEY_WRITE_PLANNER=single_agent`. Por defecto se usa `chain`, la cadena de especialistas actual, que no cambia.

**Decisiones del usuario:**
- 17–18/12/2026: experimento de agente único, fases 1–3.
- 18/12/2026: «podemos quitar Apolo».
- 18/12/2026: identidades relacionales y facts relacionales útiles.
- 18/12/2026: autorización de los 40 y los 130 casos, de la integración y del despliegue en DEV.

Evidencia: rama `experiment/single-agent-20261217`, `docs/experiments/results/single-agent-20261217/` y `docs/experiments/independent-eval-20261218/`.

## Qué cambia

**Interpretación del mensaje.** Un modelo (`gpt-6-luna`, esfuerzo `medium`) con las herramientas de lectura de Atlas propone un plan completo mediante `submit_plan`. Su prompt combina:
- la cabecera `odyssey_runtime/prompts/single-agent.txt`;
- **literalmente**, los prompts vigentes de Hermes, Orfeo/Atom, Kronos, Atlas, Gaia, Polaris, Nova, Vesta y Circe, como secciones con nombre.

Esto sustituye la cadena de llamadas de especialistas, solo en este modo.

**Adaptador** `odyssey_runtime/single_agent/planner.py` (`AgentWritePlanner`, subclase de `SequentialWritePlanner`):
- traduce el plan a las mismas entradas que la cadena entrega a Core (`lower_write_proposal`, acciones directas exactas, `RetrieveAction`);
- no toma decisiones semánticas ni añade validaciones.

**Sin Apolo WRITE.** El delta preparado se publica sin revisión IA previa, tanto en las escrituras ordinarias como en `direct_replace`/`direct_delete`. No hay sustituto, validador semántico ni ciclo.

**Confirmación de escrituras.**
- El agente redacta en su plan una frase por cada unidad WRITE (`write_confirmations`).
- Core la muestra solo si confirma esa unidad **completada, sin limitaciones ni referencias pendientes**.
- En cualquier otro caso se usa la comunicación de resultado existente.

**Referencias cortas de IDs (24/12/2026, aprobado por Edgar).**
- Core sustituye cada UUID independiente que muestra al modelo por `n1`, `n2`… (por petición, en orden de aparición, estables entre rondas y en `continue_with`): resultados de herramientas, errores de `submit_plan`, contexto y resultados de Core.
- Antes de ejecutar, traduce de vuelta los valores exactos de argumentos y plan, y los literales `'nN'` de SQL. Core, la traza y los efectos usan siempre los UUID reales; el resultado incluye `id_handles`.
- Es mecánico y biyectivo: sin IA, heurística ni validador. Los IDs que no son UUID (slugs, SELF) no cambian. Motivo: G07 (24/12), UUID mal copiados en mensajes con muchas entidades ([auditoría](../audits/identity-id-regression-history-20261224.md)).

## Qué se conserva

- **Core** sin cambios:
  - cola FIFO durable;
  - preflight;
  - permisos e identidad;
  - NoteSchema;
  - atomicidad;
  - idempotencia y replay del mismo ID;
  - Git;
  - refresco de índices;
  - Calendar;
  - borrado lógico.
- **TRACS:** referencias pendientes con candidatos, grupos, distribución aprobada, facts append-only y mutaciones exactas solo ante una orden explícita con locator.
- **Respuestas READ** basadas en evidencia; dependencias entre unidades con resultados reales de Core.
- **Diagnóstico.** `explanation` y `diagnostics` de cada sección se capturan como trazas, no como gates. Las llamadas al proveedor quedan en `provider_calls` y en la observabilidad profunda existente.
- **Apolo** sigue disponible en la cadena (`chain`). Su implementación histórica no se toca.

## Robustez de la sesión

- La sesión de razonamiento vive en memoria, con un máximo de 32 peticiones recientes.
- La preparación durable de la cola guarda el plan (`agent_plan`). Si la sesión se pierde por un reinicio, la unidad se ejecuta desde ese plan.
- Si hace falta una continuación (unidad dependiente), se abre una sesión nueva con el plan anterior como contexto.

## Activación y rollback

| Operación | Configuración |
|---|---|
| Activar (DEV) | `ODYSSEY_WRITE_PIPELINE=sequential`, `ODYSSEY_WRITE_MODEL=gpt-6-luna`, `ODYSSEY_WRITE_PLANNER=single_agent` |
| Rollback inmediato | quitar `ODYSSEY_WRITE_PLANNER` (o ponerlo a `chain`) y reiniciar el runtime: vuelve a la cadena con Apolo |
| Rollback de código | desplegar de nuevo el commit anterior |

Los dos modos comparten cola, Core y formato de bóveda. En la cola no quedan datos propios del agente que la cadena no sepa ignorar.

## Límites conocidos

Ver los informes de la fase 3 y de la evaluación independiente:
- variación de redacción:
  - un pronombre sin referente;
  - valores de relación en inglés para mensajes en español;
  - redundancia menor de una relación;
- omisión ocasional del marcador de una referencia resuelta (X06: 1 de 10 ejecuciones);
- variación del destino en NEW55, dentro de la expectativa.

## Verificación previa al despliegue (18/12/2026)

- **Experimento, mismo código y mismo header:**
  - 130 casos TRACS: sin fallos materiales y con los 3 `real_failure` de 10/12 corregidos;
  - 40 casos;
  - 24 casos independientes.

  Evidencia en `experiment/single-agent-20261217` (`docs/experiments/results/single-agent-20261217/phase4-v33/`).
- **Regresión de esta rama:**
  - `tests/runtime` y `tests/core`: 1607 tests en verde;
  - resto de `tests/`: los mismos 48 fallos que `dev` @ `1f6e5d0c` (benchmarks y experimentos históricos);
  - tests JS: 10/10.
- **Smoke físico del camino integrado** (`ODYSSEY_WRITE_PLANNER=single_agent`, sin parche del harness): 18/18 casos con el resultado esperado.
  - Casos: 10 TRACS, 4 independientes y 4 sintéticos con el NoteSchema de producto (`location` y `task`).
  - Ninguna llamada a `apolo_write_review`.

## Despliegue en DEV (18/12/2026, 09:58)

**Autorización del usuario:** desplegar en DEV una vez verificadas las condiciones; nunca en PROD.

| | Antes | Después |
|---|---|---|
| Rama de `odyssey-dev` | `deploy/hermes-apolo-20261216` | `deploy/single-agent-20261218` |
| Commit | `14827319` | `5faf1fdd` |
| Variables WRITE | — | El unit añade `ODYSSEY_WRITE_PLANNER=single_agent` |

Entre los dos commits, el único cambio de producto aparte del agente es `odyssey_runtime/AGENTS.md`.

**Antes del despliegue:**
- checkout de DEV limpio;
- ningún proceso de otro agente activo;
- cola de DEV sin peticiones en curso.

**Comprobaciones posteriores, sin mutaciones:**
- servicio activo y `deployed-commit` en `5faf1fdd`;
- `web_deployment_marker` actualizado;
- n8n `healthy`;
- `public-status` correcto;
- sin errores en el journal desde el arranque.

**Riesgo conocido:** hay 6 aclaraciones antiguas en la cola de DEV preparadas por la cadena. Una respuesta a ellas con el agente activo puede no reanudarse; en ese caso se pide de nuevo la petición o se hace rollback.

**Rollback** (en `/home/ragdehl/projects/odyssey-dev`):

```sh
git switch deploy/hermes-apolo-20261216   # 14827319
scripts/odyssey-dev deploy
```

**Alternativa sin cambiar de código:** quitar `ODYSSEY_WRITE_PLANNER` del unit instalado y ejecutar `systemctl --user daemon-reload && systemctl --user restart odyssey-dev-runtime.service`. Vuelve a la cadena con Apolo.

## E2E en DEV con vault sintético y correcciones posteriores (18/12/2026)

**Ventana E2E:** 11:05–11:37.
- **Qué se paró:** el runtime DEV se detuvo; una unidad transitoria ejecutó el código desplegado (`5faf1fdd`) contra el vault sintético, con estado e índices propios en `/data/odyssey-dev/runtime/e2e-synthetic-20261218/`. n8n de DEV no cambió.
- **Al terminar:** DEV se restauró y se comprobó: commit `5faf1fdd`, checkout limpio, n8n `healthy`, cola DEV intacta (`clarification` 6, `completed` 35, `error` 2).

**Resultados:**
- 12 peticiones por la frontera n8n real con efectos Git correctos:
  - escritura;
  - Day nuevo;
  - propiedad más fact;
  - aclaración y respuesta;
  - lectura;
  - corrección;
  - identidad relacional;
  - referencia pendiente.
- Recarga correcta vía `/api/notes`.

**Correcciones en `fix/single-agent-followups-20261218`** (sin desplegar):
- Las preparaciones en cola se ejecutan con el planner que las creó (rollback seguro en ambos sentidos).
- La confirmación del agente explica las referencias pendientes.

**Verificación de las correcciones:**
- Tests unitarios.
- N16 y NEW41 correctos en 6/6.
- E2E en DEV con el código corregido.
- Una aclaración creada por la cadena y respondida con el agente se resolvió bien: los 6 hilos antiguos de DEV no necesitan migración.

Detalle en `docs/audits/odyssey-general-audit-20261218.md`.

## Restauración de SUPPORT, soporte de Atenea (19/12/2026, rama `fix/single-agent-support-20261219`)

- **Regresión confirmada:**
  - `AgentWritePlanner.prepare_request` sustituye a Orfeo en toda la petición.
  - El prompt del agente incluye literalmente la sección ORFEO (`orfeo-unified-d2.txt`), que define `SUPPORT` (ayuda del producto, bug, propuesta, diseño de NoteSchema).
  - Sin embargo, el contrato `submit_plan` y su enum solo admitían `WRITE`, `READ`, `CLARIFY` y `UNSUPPORTED`, y `_lower_unit` convertía cualquier otra operación en una aclaración.
  - Desde el despliegue del agente único, las peticiones de soporte no llegaban a Atenea.
  - El test `test_support_units_reach_the_athena_guide` falló antes del cambio.
- **Cambio mínimo, sin semántica nueva:**
  - `SUPPORT` entra en el enum y en la línea del contrato, remitiendo a la definición ORFEO existente.
  - `status=completed` cubre también una unidad SUPPORT.
  - `_lower_unit` produce la misma `GuideAction` que la cadena de especialistas (`SequentialWritePlanner._unit_request`), sin Atlas ni escritura. Core y Atenea no cambian.
- **Verificación:**
  - tests del agente: 6/6;
  - regresión de Core y runtime: 1633 passed, 39 skipped, 2 xfailed;
  - **E2E sintético** con el runtime real de la rama y un proveedor falso, a través del edge loopback: agente → unidad SUPPORT → Atenea (`speaker_id=athena_guide`); `feedback_report` en la respuesta y en el hilo recargado; bóveda sin cambios; 2 llamadas al proveedor; 4,2 s.
- **Pendiente:**
  - comprobar con el modelo real que emite `SUPPORT` para ayuda, bug y propuesta. Requiere un despliegue en DEV autorizado y un mensaje del usuario, o una llamada live autorizada;
  - el envío del informe (A1/A2) sigue sin existir.

### Despliegue en DEV y verificación con el modelo real (19/12/2026)

- **Despliegue autorizado:** `52b7af1d` (rama `deploy/single-agent-support-20261219`) con `scripts/odyssey-dev deploy`.
  - Runtime sano, checkout limpio, `public_route_provenance=MATCH`, la URL pública responde 302 a Access.
  - n8n DEV se volvió a parar tras el deploy (`restart=no`, volumen conservado), igual que en el estado anterior.
  - Rollback: `deploy/thread-note-snapshot-20261218` (`7de181f5`) + `scripts/odyssey-dev deploy` + `docker stop odyssey-dev-n8n`.
- **Prueba live:**
  - Runtime del mismo commit sobre una **copia de la bóveda sintética**, a través del edge loopback.
  - La clave de DEV la inyecta systemd (`EnvironmentFile`) sin leerla.
  - Sin datos personales ni la bóveda de DEV. La copia se borró al terminar.

| Caso (sintético) | Ruta observada | Bóveda |
|---|---|---|
| Pregunta sobre la app | agente → SUPPORT → Atenea (`athena_guide`), respuesta sobre Hades/Notes | sin cambios |
| Bug | SUPPORT → Atenea, que pide modelo y síntoma antes de redactar el borrador | sin cambios |
| Propuesta | SUPPORT → Atenea, que ofrece preparar un borrador editable | sin cambios |
| Mixto (hecho + pregunta) | WRITE (`single_agent`) + SUPPORT (Atenea) en dos burbujas | solo la escritura del hecho |

- **Consumo:** 18 registros de llamada, unos 185k tokens de entrada (0 cacheados, en frío) y unos 4,9k de salida. Las entradas `planner` podrían duplicar rondas del agente en el recibo.
- **Latencia:** 8,7–12,2 s en los casos simples y 33,5 s en el mixto.

### Agente de una unidad SUPPORT (21/12/2026, rama `feat/agent-selection-20261221`, sin desplegar)
- **Contrato:** cada unidad de `submit_plan` lleva `agent` (`guide`, `hefesto` o null). En el prompt cambia solo la línea de `units`.
- **Hefesto:** Core no llama a Atenea y el turno pasa a Hefesto en la misma conversación.
- **`guide` o null:** Atenea, como antes.
- **Diseño, pruebas en vivo y límites:** [conversation-agents.md](conversation-agents.md#selección-directa-desde-el-agente-único-featagent-selection-20261221).
- **Entrada única (22/12, misma rama):**
  - con Hefesto activo, cada mensaje pasa también por el agente único;
  - el contexto marca quién habló en cada turno y si hay otro agente activo;
  - INPUT y la frase de `agent` del prompt lo describen.
  - Ver [conversation-agents.md](conversation-agents.md#una-sola-entrada-y-retorno-semántico-alternativa-a-validada-2112-implementada-2212).
