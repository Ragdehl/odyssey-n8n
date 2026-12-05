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
- Captura comparativa móvil pendiente; se conserva como evidencia UX en F03 junto con la captura tras modo oscuro.
