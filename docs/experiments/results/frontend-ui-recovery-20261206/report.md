# Odyssey frontend recovery — 06-12-2026

## Continuación del Goal — 07-12-2026

- El manifiesto de evidencia extraído del respaldo conserva los 127 IDs del corpus congelado. La campaña de `round-5-native-network-127` tiene 127 recibos originales; la ejecución posterior sobre la huella Hermes tiene evidencia para los 127 IDs (63 históricos y NEW01–NEW64) y conserva aparte la variante marcada de N13. No se repitieron llamadas durante esta continuación.
- Adjudicación focal por huella: el recibo original de X06 en el corpus congelado terminó `completed / ANSWER`, con reload y replay estables. En la repetición candidata `backend-regression/X06`, en cambio, falló `nova_facts`: el proveedor devolvió un response sin texto (`output_text_chars=0`) y el parser downstream produjo `JSONDecodeError`; no llegó a persistencia ni modificó Markdown. No se atribuye el fallo a Hermes.
- N13 conserva dos manifiestos separados. La variante sin marcador terminó en aclaración de Circe porque no encontró localizador editable para reemplazar la ubicación y no escribió; la variante `N13-current-format-v1`, con marcador, terminó `completed` con `direct_replace`. No son resultados comparables como regresión equivalente. H14 terminó en aclaración de Circe porque «la versión final» no estaba identificada en las notas disponibles; no hubo mutación, por lo que la aclaración es legítima.
- La adjudicación histórica distingue N31 de NEW31: el N31 histórico guardó la visita en SELF y omitió el Calendar Day del 4 de noviembre que exige su caso aprobado; es una pérdida material de destino. H05 creó Lugo, pero guardó el domicilio de Olga en el documento Informe Coral y dejó sin actualizar su nota Person; también es una divergencia material de propietario. Ninguno justifica validadores o reglas por frase. El NEW31 del lote es otro mensaje y otro fixture.
- Corregí en Feed y Notes acciones con texto visible para usar SVG con `aria-label` y `title`; la recuperación muestra «Recuperando el resultado…» mientras espera, y el botón conserva icono SVG y estado accesible. Los títulos/nombres de nota, contenido y valores de filtro permanecen visibles. Se ajustaron pruebas existentes a la interfaz accesible.
- Verificación local: `tests/test_odyssey_web_static.py` 10/10; suites Node de app, cliente, Notes y Calendar 4/4. No hubo prueba Chromium actual ni E2E físico en esta continuación: lectura de solo lectura del host encontró sin listeners los puertos CLEANROOM históricos 18790 (UI), 18878 (n8n) y 28777 (runtime). No se iniciaron/reiniciaron servicios ni se usaron llamadas directas como sustituto de UI. El estado actual mostró 2,09 GiB disponibles; zram seguía prácticamente llena con `si/so` no medidos en este muestreo. No se modificó swap.
- No se desplegó. DEV/PROD y datos diarios permanecen intactos. Quedan sin comprobar desde navegador la secuencia familiar física, el estado persistido durante recarga y las burbujas con facts reales por nota; los tests offline no certifican esas superficies.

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

## Continuación del Goal — estados del Feed persistidos, 07-12-2026

- Corregí una reconciliación de UI que descartaba el estado `pending` local cuando `/conversation/list` devolvía `status: null` mientras el resultado aún no se había añadido al transcript. La tarjeta conserva «En curso» durante esa petición; estados desconocidos se muestran como «Sin respuesta registrada», nunca como recepción/actividad supuesta. El donut diferencia ejecución, resultado completado, error y aclaración.
- Extendí la proyección de la operación existente `conversation/list`: el store identifica internamente el último turno de usuario aún sin respuesta, y el runtime consulta la cola durable para el actor autenticado. La tarjeta puede mostrar tras recarga `queued`, `preparing`, `prepared`, `executing`, `completed`, `needs_attention` o `failed`. Cuando ya existe recibo de entrega se presenta su mensaje y snapshot almacenados. No se creó endpoint ni se reenvió la petición. El identificador interno de correlación no se expone en el resumen público.
- Corregí el resumen para que un assistant anterior no preste su estado/mensaje a una petición posterior todavía sin respuesta. El orden del Feed sigue ascendente por fecha de creación (antiguas arriba, nuevas abajo).
- Pruebas focales: `test_feed_projects_durable_queue_state_for_latest_unanswered_turn`, aislamiento de actor y tests de store/conversaciones: 3 PASS; app Feed 10/10; cliente 32/32; Notes 15/15; Calendar 7/7; test estático y suites Core conversation/runtime safety: 67 PASS. `git diff --check` limpio. No se ejecutó una llamada de proveedor ni se repitió la batería 127.
- La verificación host de solo lectura `scripts/odyssey-dev status` informa runtime DEV `unhealthy`, contenedor n8n ausente/unhealthy y endpoint público no disponible. No se arrancaron servicios ni se publicó una huella parcial. Por tanto siguen pendientes el E2E browser→n8n→runtime→persistencia→READ/reload/replay, la secuencia familiar física y la publicación reversible en DEV. No se modificó PROD ni el vault diario.

## Burbujas de efectos por nota — continuación 07-12-2026

- La escritura conserva ahora evidencia de presentación después de confirmar cada materialización: nombre/tipo leídos del Markdown y exclusivamente facts atómicos cuyo marcador pertenece al request actual. No toma el texto planeado ni vuelve a consultar o resumir la nota. Si una transacción se revierte, sus facts de presentación también se descartan.
- El snapshot de mutaciones v3 añade una entrada breve por ID afectado con nombre, tipo y facts persistidos. Los snapshots v1/v2 se siguen leyendo. Si falta evidencia completa o el detalle supera el límite durable existente, se conserva el snapshot v2 de IDs y no se muestran facts supuestos. La conversación persiste el snapshot y el hilo muestra cada nota como burbuja; pulsar el nombre abre esa nota por la ruta existente.
- Evidencia local focal: las suites Python de snapshots, materialización/application, conversaciones, outcomes y runtime safety: 124 PASS; Node Feed 11/11 y cliente 33/33; Notes 15/15 y Calendar 7/7. La prueba de aplicación comprueba que el fact del request se extrae de Markdown realmente persistido y que una nota auxiliar vacía no recibe facts inventados. `git diff --check` limpio.
- Este resultado prueba integración de código y persistencia local sintética, no el recorrido físico de navegador→n8n→runtime. DEV continúa `unhealthy`/no disponible, por lo que no se ejecutó el caso familiar, no se verificó la secuencia UI real y no se desplegó. La captura móvil previa sigue siendo una visualización local sintética de la huella anterior; no certifica estas nuevas burbujas.
- Notificación de este hito: el transporte nativo ntfy devolvió `NTFY_MESSAGE_FAILED`; no se considera entregada y no se usó otro canal.

- Revisión final de la proyección: respuestas fuera de orden se emparejan por `request_id`, no solo por posición; así no se atribuye a un mensaje nuevo la respuesta tardía de otro. El donut animado cubre también los estados duraderos `prepared` y `executing`.
- Última verificación tras esos ajustes: suites Python focales 145 PASS; Feed 12/12; cliente 33/33; Notes 15/15; Calendar 7/7; `git diff --check` limpio. ntfy volvió a devolver `NTFY_MESSAGE_FAILED` y no se probó transporte alternativo.

## Comprobación visual móvil de burbuja — Chromium local, 07-12-2026

- Reutilicé el Chromium ARM64 y `puppeteer-core` ya presentes. Un servidor estático temporal sirvió `odyssey_web`; Puppeteer interceptó solo las rutas API con respuestas sintéticas. La secuencia de UI Feed→hilo mostró el mensaje inicial, la respuesta y una burbuja con el nombre y el fact del snapshot v3.
- Viewport 390×844: `bubbles=1`, `overflow=false`; se inspeccionó la captura real [thread-effects-mobile-20261207.png](thread-effects-mobile-20261207.png). Feed móvil guardado en [feed-effects-mobile-20261207.png](feed-effects-mobile-20261207.png). No hubo llamadas a DEV/n8n, proveedor ni escrituras. Esto confirma renderizado local con datos sintéticos, no el E2E de producto.
- El servidor estático temporal se cerró tras las capturas. DEV/n8n siguen no disponibles; la secuencia familiar física y el deploy permanecen pendientes.

## Adjudicación de campaña y límites de verificación — 07-12-2026

- Recuperé y contrasté los recibos congelados y los de la ejecución candidata ya existente. El corpus original contiene 127 IDs y 127 recibos. La candidata conserva los mismos 127 IDs distintos (63 históricos y NEW01–NEW64) en 128 recibos porque N13 aparece con dos manifiestos; la variante sin marcador no se compara como regresión equivalente a `N13-current-format-v1`. Todos esos recibos conservan `reload.markdown_paths_match=true` y `replay_unchanged=true`. En las evidencias candidatas observadas hubo 105 estados `completed`, 17 `needs_attention` y 6 `failed`; son estados técnicos y requieren adjudicación por efecto/oráculo, no son 127 aprobaciones.
- **X06**: en el recibo candidato [`X06/evidence.json`](../hermes-extraction-focal-20261206/backend-regression/backend-runtime/X06/evidence.json), Orfeo, Kronos y Luna completaron preparación. Durante `planner`, Atlas pudo recuperarse y Vesta/Polaris respondieron; `nova_facts` devolvió una respuesta de proveedor sin texto (`output_text_chars=0`). El consumidor intentó parsear ese texto vacío y expuso `JSONDecodeError: Expecting value`. No hubo acciones ni cambio físico; reload/replay conservaron el vault. La avería observada está en la salida vacía de Nova y su parsing downstream, no en Hermes. El recibo congelado original de X06 sí completó el fact del día y replay.
- Las otras fallas técnicas identificadas en esos recibos no se reintentaron: NEW31 falló durante `planner` con `WriteProposalError`; NEW02 y NEW03 no superaron `planner.preparation` por `APIConnectionError` de Orfeo; NEW01 y N31 terminaron con `OpenAIError` sin suficiente detalle de proveedor para atribuirles causa más precisa. No hubo escrituras en esas ejecuciones fallidas.
- **N13**: el manifiesto histórico sin marcador tiene `atomic_facts=[]`; Circe no aceptó el localizador que Atlas recuperó desde el cuerpo Markdown y solicitó autorización para convertirlo en editable. En el manifiesto correcto `N13-current-format-v1`, que sí contiene el marcador `odyssey:fact`, la misma operación terminó `direct_replace` y actualizó el fact. La diferencia de fixture explica los resultados: el run sin marcador no es evidencia de regresión frente al aprobado actual.
- **H14**: Luna separó el contenido citado correctamente, pero añadió «La versión final» como referencia de identidad. Atlas no encontró esa identidad y devolvió `incomplete`; Circe hizo de esa referencia no resuelta una aclaración, aunque Manual Búho estaba confirmado como destino y el mensaje pide anotar literalmente la frase citada. No hubo escritura. La etapa que emite la aclaración es Circe; el primer desvío de interpretación aparece antes, al elevar un sujeto de texto literal a identidad que Atlas debe resolver. Clasificación: bloqueo material probable del caso, no corrupción; no se cambió prompt ni oráculo en esta revisión.
- **Familia y UI**: el recibo físico sintético existente NEW45 escribió en SELF «Mi padre se llama [[Juan|Juan]]», creó una sola nota `person` Juan y pasó reload/replay. Comprueba únicamente ese primer mensaje, no la secuencia multi-turno padre→fecha de nacimiento ni la reutilización de la misma identidad en el segundo turno. Las capturas Chromium existentes usan respuestas sintéticas y muestran burbujas genéricas, no esa secuencia. `scripts/odyssey-dev status` sigue mostrando runtime `unhealthy`, n8n ausente y endpoint público no disponible. Por tanto no se pudo verificar ahora la secuencia familiar por navegador ni sus efectos físicos end-to-end; no se inició ningún servicio ni se repitió una llamada.
- **Paralelismo y recursos**: se conserva la medición previa de dos procesos aislados concurrentes (mínimo observado 781 MiB disponibles, sin OOM); no repetí casos ya ejecutados. En reposo en esta sesión hay ~2,0 GiB disponibles y `si/so=0`; zram permanece casi llena, pero no se observó presión activa. No se modificó swap ni se activó writeback. No hay batería pendiente que justifique más llamadas o escalar workers ahora.
- Verificación frontend local repetida: app 12/12, cliente 33/33, Notes 15/15, Calendar 7/7 y prueba estática 10/10 (77 PASS). No equivale al recorrido real de UI→n8n→runtime. El transporte ntfy devolvió `NTFY_MESSAGE_FAILED`; no se afirma entrega.
