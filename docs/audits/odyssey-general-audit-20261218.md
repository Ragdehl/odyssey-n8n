# Auditoría general de Odyssey (18/12/2026)

**Alcance:**
- Rama `fix/single-agent-followups-20261218`, basada en `dev` @ `1f6e5d0c`, más la integración del agente único.
- Evidencia medida en código, pruebas y la pila DEV con vault sintético.
- Criterio: **eliminar complejidad antes de añadir capas**, sin validadores semánticos ni hardcodes.

Esto es diagnóstico y propuesta: no hay ningún refactor implementado. Las dos correcciones autorizadas están en la sección 1.

## 0. Resumen ejecutivo

1. **El cuello de botella de experiencia es la entrega por n8n, no el runtime ni la IA de lectura** ([auditoría de Hades](hades-performance-20261218.md)). Primer cambio recomendado: dejar de persistir en n8n las ejecuciones con éxito (P1, 2 líneas).
2. **WRITE ya está simplificado con el agente único.** En el E2E en DEV, la misma aclaración costó ~2-4 llamadas IA con el agente frente a ~11-14 con la cadena especialista. La cadena (`write_stages.py`, 4.132 líneas, y la revisión de Apolo WRITE) sigue como fallback de rollback. **Propuesta:** fijar un periodo de observación en DEV y, después, decidir si se retira la cadena WRITE.
3. **La raíz de composición concentra lógica de negocio:** `odyssey_runtime/composition.py` tiene 5.248 líneas, con la continuación de aclaraciones, la cola, el replay de entregas y la persistencia de diagnósticos. **Propuesta:** extraer esas responsabilidades a módulos de Core o runtime con interfaces ya existentes, sin cambiar el comportamiento.
4. **El mantenimiento está lastrado por material histórico dentro de las rutas activas:**
   - 48 tests de `tests/experiments` y `tests/benchmarks` fallan también en `dev`, de forma permanente;
   - 30.000 líneas de `experiments/` y `benchmarks/`;
   - 35 MB en `docs/`, de los que 30 MB son de `roadmap` y `experiments`.

   **Propuesta:** archivar o excluir lo histórico de la suite por defecto, sin borrar nada.

## 1. Pendientes del despliegue, corregidos en esta rama

| Pendiente | Diagnóstico | Corrección | Verificación |
|---|---|---|---|
| **Reanudar aclaraciones antiguas** (6 hilos en la cola DEV, preparados por la cadena) | Responder a una aclaración no reanuda la preparación antigua: `_handle_pending_delivery` borra la marca pendiente y la respuesta se planifica como petición nueva con el historial del hilo. Los 6 hilos ya son compatibles. El riesgo real estaba en otro sitio: una **preparación en cola** de la cadena ejecutada con el agente activo, o al revés tras un rollback, fallaba (`runs only through the queued preparation`). | `composition._planner_for_preparation`: cada preparación durable se ejecuta con el planner que la creó; una petición nueva usa el configurado. Sin migración y sin tocar datos. | Test unitario en ambos sentidos. **E2E en DEV:** aclaración creada con la cadena (con Apolo) y respondida con el agente → efecto correcto («Quique Arana ha empezado a trabajar en [[Proyecto Faro]]»). La cola real de DEV no se tocó. |
| **Comunicar las referencias pendientes** (N16/NEW41) | Con una referencia pendiente, la confirmación del agente se descartaba y Apolo de outcome redactaba el mensaje sin saber qué se escribió. Resultado: «He guardado el informe Bruma.», sin mencionar «Prisma». | Header: si la unidad conserva una referencia pendiente, la frase dice que queda por identificar, con los candidatos. Core muestra la confirmación del agente también en ese caso, siempre tras el commit de la unidad y sin limitaciones. | N16 y NEW41 correctos en 6/6 («…; «Prisma» queda pendiente de identificar entre el lugar y el proyecto»). Muestra de 10 casos sin referencias pendientes: confirmaciones correctas y efectos iguales o con la variación de redacción conocida. **E2E en DEV:** «Hoy he visto a Quique…» → fact en el día del calendario, referencia pendiente con 2 candidatos y mensaje correcto. |

**Sin desplegar:** el usuario debe revisarlo antes de desplegar en DEV.

## 2. Hallazgos por área

### Responsabilidades y arquitectura
- **WRITE:** el agente único sustituye a Hermes, Atom, Orfeo, Kronos, Atlas, Gaia, Polaris, Nova, Vesta, Circe y Apolo WRITE. Core sigue validando técnicamente y ejecutando. Los prompts de los especialistas siguen vivos como secciones de referencia del agente (`agent.py` los incorpora), así que retirar la cadena solo liberaría `write_stages.py` y los prompts exclusivos de la cadena (`orfeo-instructions*`, `nova-facts-bound`, `vesta-pre-atlas`, `atlas-sql`, `hermes-shared-identities-suffix`, `apolo-write-review`). **No retirar** hasta decidirlo tras la observación en DEV.
- **READ:** en la ruta de cola integrada, la lectura del E2E («¿Dónde vive Lía Vidal?») la respondió el agente con evidencia. Apolo de outcome sigue redactando las aclaraciones y los resultados no confirmados por el agente. Esa división (agente para confirmaciones confirmadas, Apolo para el resto) es razonable y no conviene añadir capas.
- **`composition.py`** mezcla la raíz de composición con el comportamiento: entrega, replay, aclaraciones, cola, diagnóstico y cancelación. Es el punto más caro de mantener. Propuesta: separar en `delivery.py` (replay, fingerprint, persistencia), `queue_execution.py` y `clarification_flow.py`, moviendo código existente sin reescribirlo y con los tests actuales como red.
- **Código muerto en producto:** casi nulo. Solo `write_stages._stage_input` y `observability.synthetic_write_trace_enabled` no tienen ningún uso. Hay ~540 líneas usadas únicamente por tests: `conversations.ConversationRepository` (415, sustituido por `local_conversations`), `contextual_calibration`, partes de `experimental_luna_planning` y `clarification.resolve_clarification_reply`. Propuesta: confirmar que no las usa ninguna ruta y retirarlas junto con sus tests.
- **Módulos «experimentales» en Core:** `odyssey_core/experimental_luna_planning.py` lo importa `cost_aware_planning`. Conviene revisar si esa ruta sigue activa antes de seguir manteniéndolo.

### Core, TRACS e integridad (verificado en E2E)
- **Facts append-only** con marcador `odyssey:fact` y localizador; una corrección añade otro fact.
- **Propiedades:** `ciudad` se reemplaza y el fact histórico se conserva.
- **Calendar:** se crea el Day canónico `date:YYYY-MM-DD`.
- **Referencias:** las pendientes conservan sus candidatos; el participante SELF implícito queda en `odyssey:refs`.
- **Identidades:** las relacionales (Noemí) siguen la decisión del 18/12.
- **Git:** un commit por petición.
- **Recarga:** `detail` muestra los facts con sus localizadores.
- **Sin pérdidas:** ninguna pérdida de datos ni efecto afirmado de más en las 12 peticiones E2E.
- **Variabilidad conocida** (redacción, no datos): marcadores de SELF sobre un verbo y, en X06, la perspectiva o la duplicación de «j’» en algunas ejecuciones. No se corrige caso a caso.

### Frontend
- 8.365 líneas en 14 módulos ES sin empaquetar; `notes.js` tiene 2.709 y `app.js` 2.005.
- Cada carga hace 29 peticiones; las vistas no activas (calendario, insights, chat) cargan datos y módulos desde el arranque.
- Ver P3 y P4 de la auditoría de Hades. Una carga diferida de módulos por vista reduciría el trabajo inicial, pero conviene después de P1 y P2, que son las causas medidas.

### Almacenamiento e índices
- **Markdown y Git como fuente canónica, con índices derivados** (`context.sqlite3`, `semantic.sqlite3`) en `ODYSSEY_RUNTIME_ROOT`: correcto.
- **Defecto de aislamiento operativo detectado:** `scripts/odyssey-dev runtime` con el vault sintético solo separa `ODYSSEY_STATE_ROOT`. `ODYSSEY_RUNTIME_ROOT` sigue siendo `/data/odyssey-dev/runtime`, así que los índices derivados de DEV real y del vault sintético **compartirían** `context.sqlite3` y `semantic.sqlite3`. Además, con `ProtectSystem=strict` la unidad no puede escribir en el vault sintético (que está bajo `$HOME`). Por eso este E2E usó una unidad transitoria con todas las rutas propias bajo `/data/odyssey-dev/runtime/e2e-synthetic-20261218/`. **Propuesta:** en modo sintético, `DEV_RUNTIME` propio (dos líneas en `odyssey-dev`). No implementado: es un script de despliegue.
- **n8n de DEV:** `database.sqlite` de 662 MB, más 219 MB en `storage/`, por las ejecuciones guardadas (ver P1).

### Seguridad y aislamiento
- **Bien:** DEV, PROD y CLEANROOM están separados por rutas y unidades.
  - `ProtectSystem=strict` y `NoNewPrivileges`.
  - Los secretos van por `EnvironmentFile`.
  - Runtime en `127.0.0.1`.
  - Sin acceso de las pruebas a datos personales.
  - `max_retries=0` en el agente.
- **Defensa en profundidad:**
  - El runtime confía en `authenticated_actor` del cuerpo, que inyecta n8n.
  - n8n escucha en `172.18.0.1:28780`, el puente Docker, alcanzable por cualquier contenedor de esa red y por el host sin pasar por Cloudflare Access. En una Pi personal de un solo usuario es aceptable, pero conviene documentarlo o limitarlo: bind solo a la interfaz del túnel, o una cabecera secreta compartida entre túnel y n8n.
- **CSP:** en el origen local, n8n añade `sandbox` sin `allow-same-origin`. La app no funciona en local y el E2E de UI necesita ignorar la CSP. Verificar y documentar qué hace el borde público.

### Llamadas IA y coste
- **Escrituras:** con el agente, 3,3 llamadas por caso, 0,0016 USD y 17 s de media en los 130 casos. La cadena 10/12 hacía 10,4 llamadas, gastaba 0,0024 USD y tardaba 53 s.
- **Aclaraciones:** con el agente, el mensaje lo redacta Apolo de outcome (+1-2 llamadas).
- **Pendiente de medir:** el coste de READ con el agente frente al READ anterior en una batería de lectura. Solo hay una muestra E2E.

### Mantenimiento
- **Tests:**
  - 1.607 de runtime y core en verde;
  - fuera de esas carpetas, 48 fallos que también están en `dev`;
  - 452 tests en `tests/experiments` y `tests/benchmarks` validan artefactos congelados de fases cerradas.

  Propuesta: marcarlos como `historical` y excluirlos de la ejecución por defecto, para que una regresión real no quede escondida entre fallos conocidos.
- **Docs:** 575 ficheros y 35 MB. `.ignore` ya excluye resultados y evidencias de las búsquedas. Propuesta: mover a `docs/archive/` las evidencias de fases cerradas que no enlaza ninguna fuente activa, sin borrarlas.

## 3. Orden recomendado

1. **P1 de n8n:** medir en una ventana DEV aprobada.
2. **Desplegar `fix/single-agent-followups-20261218`** tras la revisión del usuario.
3. **Aislar `DEV_RUNTIME` en modo sintético** en `odyssey-dev`.
4. **Observar el agente en DEV** y decidir si se retira la cadena WRITE.
5. **Partir `composition.py`.**
6. **P2/P3:** estáticos fuera de n8n y consulta agrupada.
7. **Archivar lo histórico** (tests y docs).

Cada paso se puede revertir por sí solo y ninguno añade validadores ni capas nuevas.
