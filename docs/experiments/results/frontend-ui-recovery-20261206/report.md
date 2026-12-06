# Odyssey frontend recovery — 06-12-2026

## Cambios locales

- Cabecera única y estable en las tres vistas: logo O sin deformar y botones Feed, Notes y Calendar. Se quitaron subtítulo, marca de commit, duplicación de navegación y selector de tema; el color scheme queda oscuro.
- Notes vuelve a agrupar por los tipos declarados por `capabilities`, muestra el total que devuelve cada consulta y conserva cursores separados para «Ver más». Los snapshots históricos respetan el orden recibido y agrupan filas contiguas. No se añadió creación de notas ni endpoint.
- Calendar da más altura a los días y conserva las operaciones existentes `month` y `day` para ver el detalle, contenido, capturas y referencias disponibles.
- Feed conserva el mensaje inicial aunque la lista del servidor llegue después, muestra estado y respuestas, evita repetir el resumen cuando coincide con el mensaje o error y abre el hilo mediante `conversation/load`. Abrir una tarjeta no llama a `/api/request`.

La referencia de agrupación de Notes se contrastó con `4deb9f90` y `archive/pre-clean-engine-rebuild-20261112`; se recuperó la presentación dinámica, omitiendo los controles históricos de creación que no tienen operación de API aprobada.

## Pruebas y revisión visual

- `node tests/odyssey_web_app.test.mjs`: 10/10 PASS.
- `node tests/odyssey_web_notes.test.mjs`: 15/15 PASS.
- `node tests/odyssey_web_calendar.test.mjs`: 7/7 PASS.
- `node tests/odyssey_web_client.test.mjs`: 32/32 PASS.
- `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest tests/test_odyssey_web_static.py -q`: 10 PASS.
- Chromium headless, viewport móvil 390×844: Feed, cuatro grupos Notes, Calendar mensual y detalle de día se renderizaron sin desbordamiento horizontal. Las respuestas API fueron simuladas en el contexto del navegador con datos sintéticos; no se llamó a Odyssey, DEV ni PROD. Esto es comprobación visual local, no E2E.

Capturas:

- [Feed móvil](feed-mobile.png)
- [Notes móvil](notes-mobile.png)
- [Calendar mensual móvil](calendar-month-mobile.png)
- [Calendar día móvil](calendar-day-mobile.png)

## Límite backend y deploy

No se modificaron Python/Core/runtime, prompts, schemas, configuración de modelos, NoteSchema, cola, persistencia, n8n ni contratos API. La causa backend comunicada para el WRITE de las 08:29 es `WriteProposalError: Property value violates its active NoteSchema constraints`. El recibo real de las 08:29 y `odyssey_core/write_proposals.py` identifican la comprobación de valor de propiedad, no la ausencia del tipo ni de la declaración de la propiedad. `person` sí existe en `config/note-schema.json`; no hay en el material de este encargo evidencia suficiente para adjudicar cuál campo/binding concreto activó el error. No se intentó reparar ni verificar un WRITE físico.

Codex no ejecutó el deploy porque su entorno no veía los servicios. La comprobación nativa del host posterior confirmó runtime y n8n sanos, rutas de lectura y estáticas operativas, ruta pública MATCH y los dos hashes de workflows idénticos al despliegue anterior. La publicación puede limitarse a los assets existentes montados en n8n usando las funciones del operador ya presentes, sin reiniciar runtime, republicar workflows ni modificar backend. Se respalda el frontend anterior y sus marcadores antes de publicar; el resultado de publicación se verifica por separado.

La única modificación externa previa del worktree, `docs/roadmap/odyssey-front-20261206-status.md`, ya estaba presente al empezar y se conservó intacta. El diff de esta huella desde `23671eb8` queda limitado a `odyssey_web`, pruebas frontend y documentación de resultados; no incluye backend.

El transporte ntfy se invocó para el primer hito y devolvió `NTFY_MESSAGE_FAILED`; no se considera entregado.
