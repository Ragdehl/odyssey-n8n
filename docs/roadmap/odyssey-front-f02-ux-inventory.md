# F02 — inventario UX histórica y adaptación actual

Fecha de revisión: 2026-12-05. Fuentes visuales: `431dbf30` y `4deb9f90b2b5196a06567ad6792d06808584f70c`; base efectiva actual: worktree sucio sobre `530e6eefe5d5fe1d46806b622a62e655b5ba43c8`.

## Recuperado o conservado

- Navegación entre Chat, Notas y Calendario. Se recupera el lenguaje histórico de iconos SVG personalizados, con nombre accesible y tooltip; sin pictogramas Unicode como iconos.
- Tarjetas y agrupación de Notes, filtros clásicos, búsqueda, detalle de nota, facts, backlinks y diálogos existentes permanecen en el controlador actual.
- Calendario mantiene las vistas mensuales y de día, hechos capturados, referencias y enlaces navegables que el runtime actual devuelve.
- Se centralizan SVG presentacionales de acciones compartidas (`odyssey_web/icons.js`) sin dependencia de framework ni cambio de endpoint.

## Adaptado al contrato/runtime actual

- Los clientes mantienen los endpoints same-origin existentes: `/api/request`, `/api/conversation`, `/api/notes` y `/api/calendar`.
- El servidor actual admite Calendar `month`/`day`; Notes `capabilities`, `query`, `intelligent`, `detail`, `backlinks`, `delete_fact` y `delete_note`; conversación `main`/`turn`; ejecución en `/execute` detrás de la ruta de despliegue. Los cambios F02 solo afectan presentación y accesibilidad.
- Se preservan las modificaciones preexistentes a `client.js` y `notes.js`; no se restauraron contratos viejos.

## Diferido por incompatibilidad comprobada

- `4deb9f90` incluye agenda `schedule` y botones 7/3/1 días. El `CalendarQueryService`/servidor actual solo admite `month` y `day`; no se expone el control hasta que exista contrato de servicio aprobado.
- `progress.js` y el grafo histórico consultan la operación `progress` y contienen etapas/copy de Router, routing, temporal, planner y Tasks. Esa operación no figura entre las operaciones admitidas por el runtime actual; su semántica y nombres contradicen ADR 0011. No se conectan ni se simulan. F04/F06 deben usar estados y telemetría realmente persistidos por la cadena actual.
- `presence.js`, diagnóstico diferido, editor/modelo de esquema antiguo y capacidades de mutación Tasks/Events pertenecen a interfaces antiguas; no se restauran como contratos de producto.

## Verificación de F02

- Revisión de diferencias completa entre las dos referencias históricas, `HEAD` y cambios locales.
- `node --check` de `app.js`, `calendar.js`, `notes.js` e `icons.js`.
- Suite focal Node: `node --test tests/odyssey_web_app.test.mjs tests/odyssey_web_calendar.test.mjs tests/odyssey_web_notes.test.mjs tests/odyssey_web_client.test.mjs` — 4/4 archivos PASS.
- Capturas Chromium locales de Facts/Backlinks, Calendario y Journey se conservan en `docs/experiments/results/ui-facts-backlinks-20261208/`; usan fixtures sintéticas y no representan E2E API/DEV.

## Bloque UX aprobado por el usuario — candidato local 2026-12-08

La implementación frontend está preparada en el worktree sobre `305e12d4`; todavía no está desplegada. Prompt, Core/runtime, contratos API, persistencia de datos diarios y PROD no se modificaron.

### Hechos, backlinks y propiedades

- Facts propios y backlinks entrantes comparten una cronología por fecha. Cada entrada conserva su línea visual; los entrantes usan acento distinto y origen clicable con SVG canónico/tipo.
- SVG inline de hechos en el thread usa `fill:none` y `stroke:currentColor`.
- Auditoría de recibos: el snapshot de escritura conserva facts/notas afectadas y `request_detail.changes.units` conserva estado, operación e ID; ninguno registra delta de propiedad por mensaje con valores antes/después. No inferir el delta leyendo Notes actual, porque podría incluir cambios posteriores. Se documenta como una necesidad separada de procedencia API; la UI sigue mostrando solo efectos confirmados.
- Filtros de propiedades continúan derivados de `capabilities` por tipo. Los controles `+` e información de esquema aparecen deshabilitados y marcados como futuros; el cliente no tiene operación para crear tipos o editar NoteSchema.
- Edición manual sin IA: el candidato local añade `edit_metadata` en la ruta directa de Notes. Permite cambiar el nombre o propiedades tipadas que ya están presentes en la nota; conserva path, ID, SELF binding, aliases, facts y referencias. La API no añade aliases al renombrar y no permite editarlos en este formulario. Se serializa con `_execute_lock`, usa revisión/hash y el historial existente, y llama `refresh_affected_indexes` para ContextIndex (filas SQL de propiedades, enlaces y proyección) y SemanticIndex (nombre/embedding), con rebuild completo existente si falla el refresco incremental. No hay migración de archivos ni de identificadores. Pruebas sintéticas comparan digest incremental vs rebuild y cubren búsqueda, filtros, backlinks, SQL y reapertura de índices.
- El rename real de SELF DEV `Odyssey DEV Synthetic User` → `Usuario` sigue pendiente: no se aplicó sobre Markdown ni contra DEV porque la instancia está unhealthy y su procedencia/ruta no es confiable. No se modificarán propiedades de recursos Calendar gestionados que cambien su identidad canónica sin una mutación específica de esa aplicación. Los nombres ya guardados no se traducen automáticamente.

### Calendario y marca

- Se recuperaron vistas de mes, 7, 3 y 1 día, Hoy, navegación y fullscreen. La vista de intervalo resume únicamente respuestas existentes `month`; el detalle de día se pide al seleccionarlo mediante operación `day`. No hay schedule, Tasks ni Events sintéticos.
- Constelación usa la misma geometría SVG elegida en cabecera y drawer; solo la estrella central rota −30°. El color toma el lila de tema actual.

### Feed, backlog y rendimiento

- Tarjetas del Feed se compactaron y ya no muestran acciones de información o notas afectadas. Esos accesos permanecen en el thread. El orden existente muestra los hilos más antiguos arriba y los nuevos al final.
- No se implementó ocultar/archivar conversación: el contrato actual no ofrece una operación persistente de archivo, y el estado local del navegador no se presenta como persistencia durable.
- Detail y backlinks siguen consultándose en secuencia con su caché de sesión existente. La medición real estaba bloqueada porque `scripts/odyssey-dev status` reportó runtime y n8n no saludables, ruta pública desconocida. No se optimizó sin mediciones.

### Insights V1.1

- En defaults intactos, el gráfico de creación diaria queda panorámico `wide/normal`; cualquier personalización impide la migración automática.
- El diálogo de creación ofrece sugerencias traducidas que solo rellenan el textarea editable. La confirmación del formulario conserva el flujo existente.
- Se ajustó la altura disponible de la serie temporal y la leyenda donut envuelve los nombres completos. No se cambió Iris, Atlas, SQL ni prompts.

### The Journey

- Cada respuesta persistida del assistant muestra `El viaje de tu mensaje` plegado. Al expandirlo, usa el recibo de la conversación y, cuando existe, la operación actor-scoped `progress`; durante una solicitud activa refleja hitos observados. Se conservan repeticiones y orden registrado.
- Presenta solo intervenciones con evidencia de proveedor o actividad estructurada, con SVG, nombre, descripción localizada y estado. Los outputs se proyectan desde los resúmenes estructurados existentes; se excluyen prompts, modelos, timings y JSON crudo. Hades aparece únicamente como marca de persistencia cuando el snapshot confirma notas afectadas.
- Las etiquetas/descripciones y estados se actualizan a ES/CA/FR/EN inmediatamente en el thread, sin reescribir texto original o facts.
- Límite: los receipts históricos que no incluyan actividad estructurada muestran únicamente sus etapas con proveedor; si ni eso existe, la sección indica que no se registraron intervenciones. No se reconstruyen outputs ausentes. Si el turno assistant no se pudo persistir, la aplicación tampoco puede restaurar una sección durable tras reload.

### Verificación y entrega

- Suites frontend Node: `app` 22, `calendar` 8, `client` 35, `insights` 3, `notes` 17, `preferences` 1 y `progress` 5; `tests/test_odyssey_web_static.py`: 10. `node --check` para los módulos frontend y `git diff --check` pasan.
- Capturas Chromium headless para facts/backlinks y calendario sintéticos a 390×844 y 1365×900 son evidencia visual local, no E2E API/DEV.
- La lectura de `scripts/odyssey-dev status` reportó runtime unhealthy, n8n ausente/no saludable y ruta pública `UNKNOWN`; no se reiniciaron servicios ni se desplegó. El candidato queda checkpointed en el worktree/evidencias locales; deploy permanece pendiente de recuperar salud/procedencia DEV.
- Las capturas/fixture y resumen detallado están en `docs/experiments/results/ui-facts-backlinks-20261208/`. No incluyen datos reales.
