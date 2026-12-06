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

## Revisión local adicional — 06-12-2026 09:33 UTC

- Suites frontend repetidas en este checkout: app 10/10, Notes 15/15, Calendar 7/7, cliente 32/32 y prueba estática 10/10; `git diff --check` limpio.
- Las cuatro capturas móviles existentes fueron inspeccionadas. Corresponden a respuestas simuladas sintéticas en Chromium headless, no a llamadas a DEV ni a E2E.
- `scripts/odyssey-dev status` confirma que el commit registrado y el marcador web son `bcdb8a9ccda180f4394762861bdd2497d8793c03`, igual al HEAD. El hash de assets del host coincide con el hash guardado en el registro de despliegue; los módulos, HTML y CSS publicados coinciden con los del checkout. El deploy frontend ya estaba aplicado.
- En esta comprobación el runtime DEV y el contenedor n8n estaban detenidos/no disponibles; salud del runtime/n8n: `unhealthy`, metadatos de workflows: `unavailable`, ruta pública: `UNKNOWN`. Por ello no se pudo verificar el servicio de esos assets desde navegador contra DEV. El comando `scripts/odyssey-dev deploy` reinicia runtime, renderiza y publica workflows y levanta n8n; no se ejecutó porque excede el despliegue exclusivo de frontend y alteraría el estado de backend/n8n.
- El único cambio rastreado desde `23671eb8` permanece en `odyssey_web`, pruebas frontend y documentación/capturas. El directorio no está limpio por el informe backend de solo lectura ya presente; se conservó sin alterarlo.

## Ajustes visuales solicitados — 06-12-2026

- La navegación usa los tres SVG históricos de Odyssey en botones fijos de tamaño uniforme. Los botones no muestran texto ni emojis; conservan nombres accesibles y `title` para Feed, Notes y Calendar. Se mantuvo la O como marca sin deformarla.
- Calendar usa números pequeños en la esquina y casillas de altura flexible; se quitó el ancho mínimo que causaba scroll horizontal. Al abrir un día con la operación existente y volver al mes, la casilla puede mostrar hasta tres extractos reales de su respuesta, sin pedir otra operación. El API mensual solo devuelve fechas, disponibilidad y contadores: por eso las demás casillas muestran únicamente los indicadores que entrega la API hasta que se consulta el día. No se inventan notas ni se consulta automáticamente todo el mes.
- Chromium headless a 390×844 con fixture sintética poblada: `data-visual-fixture=ready`, `data-horizontal-overflow=false`. La captura está en [calendar-month-icons-flexible-mobile.png](calendar-month-icons-flexible-mobile.png). Es una comprobación visual local, no E2E.
- Verificación focal posterior: app 10/10, Notes 15/15, Calendar 7/7, cliente 32/32 y prueba estática 10/10. No se cambió `calendar-client.js` ni ningún contrato.
- No se publicó esta corrección: DEV continúa con runtime y n8n detenidos y la regla de certificación prohíbe un despliegue parcial. No se reinició ningún servicio ni se tocó backend.
# Captura estática adicional — móvil, 06-12-2026

- Chromium headless cargó `index.html` servido desde `odyssey_web` en viewport 390×844. La captura `header-mobile-local-static-20261206.png` muestra la O sin deformación, los tres SVG históricos fijos arriba a la derecha y el tema oscuro, sin texto visible de navegación, hamburguesa ni selector de tema.
- Es una comprobación visual local del HTML/CSS/JS. El servidor estático no implementa API y respondió 501 a los POST; la UI mostró su estado de error de Feed. Esto no es una prueba de integración ni sustituye las capturas pobladas sintéticas que ya están guardadas en este directorio.

## Cambio de objetivo: publicación DEV — 06-12-2026

Por instrucción explícita posterior, se detuvo la ronda 137 y la expansión de casos. Se autoriza publicar el estado integrado actual por el deploy DEV existente; esto no certifica la batería global ni convierte en aprobados los resultados anteriores. Se respaldaron antes del deploy `/data/odyssey-dev`, el volumen Docker `odyssey-dev-n8n-data` y todas las evidencias no versionadas en Samsung; hashes y ruta se registran en el mensaje de entrega.

Pendientes conocidos que no bloquean el arranque: NEW57 requiere comprobar el valor persistido de `start_date` (no aceptar el mensaje de Apolo como evidencia del cambio); NEW45 dejó una divergencia material entre los IDs de relación producidos por Nova y el fact materializado por Core; y Vesta rechazó una propiedad opcional escalar frente al tipo array del schema. No se repitieron ni se adjudicaron de nuevo en esta publicación. Tampoco se declara certificación UI→n8n→runtime→persistencia/READ/replay completa; solo se reportarán las comprobaciones esenciales efectivamente observadas en DEV.
