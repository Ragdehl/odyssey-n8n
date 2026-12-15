# Rediseño integral Odyssey UX — 15/12/2026

Base aprobada: `8d24715a32aa7bd0c82a7c95c375b3702cb238b0`  
Rama de trabajo: `design/ux-redesign-20261215`  
DEV al inicio: worktree limpio en `feat/insights-v1-iris`, mismo commit.  
PROD: fuera de alcance. Ninguna campaña semántica general.

## Alcance y reglas de ejecución

Implementar los siete requisitos aprobados por el usuario el 15/12/2026: navegación Hades/Cronos/Iris; threads con estados, búsqueda, filtros y archivo restaurable; retratos nativos de IA que hablan con la persona; bienvenida Atenea secuencial, accesible y localizada; controles compactos de Cronos y preferencias; idioma explícito y persistente con onboarding solo para actores nuevos; corrección focal del mapping de fecha de Forja y verificación del acceso a Atenea. Preservar operaciones actuales, IDs, historial, identidades, permisos, CSP y alcance del contenido.

Un único escritor y ejecución serial por límite de RAM/almacenamiento. Solo CLEANROOM sintético para pruebas físicas. No modificar notas ni schema de la cuenta DEV real. El despliegue DEV queda autorizado condicionado a validación. No tocar rutas Cloudflare; cualquier requisito de ruta pública nueva detiene la publicación externa.

## Decisiones de implementación

- Reutilizar frontend, servicios de conversación, preferencias, NoteSchema, Forge, localizadores, rutas públicas inventariadas y operador `scripts/odyssey-dev`.
- Thread conversacional se determina por metadatos/autoría/operación persistida; nunca por título o palabras del mensaje.
- Archivo/restauración conserva ID, mensajes, orden y actor y no implica borrado de notas. La bienvenida archivada no se recrea.
- Preferencia de idioma se asocia al actor existente; selector inicial depende de estado de cuenta, no de que este navegador sea nuevo.
- Localizar presentación y futuras respuestas sin traducir contenido guardado ni reformular prompts de interpretación.
- Retratos se guardan en recursos optimizados del proyecto; revisar tamaño y que el empaquetado respete las rutas actuales y CSP.

## Etapas y evidencia

1. Inventario de contratos/código, rutas públicas, estado DEV y evidencias previas. **Completado.**
2. Implementación de interfaz, almacenamiento/conversaciones, idioma/onboarding, bienvenida y retratos. **Implementada y registrada en `cbab743bfd01a2f0042e7c1a8892366869236137`.**
3. Pruebas existentes y capturas locales. **Parcial:** las suites unitarias y de servicio pasan; las capturas estáticas no son prueba física; no se ejecutó proveedor ni CLEANROOM en este turno.
4. Integración y publicación DEV. **No iniciada:** requiere validación focal y luego revisión de concurrencia/merge. DEV no se ha modificado.

Capturas guardadas en `odyssey-ux-redesign-20261215/`: `candidate-mobile-dark.png` (390×844), `candidate-mobile-light.png` (390×844, francés) y `candidate-desktop-dark.png` (1365×900). Capturadas con Chromium 156.0.8078.108 y Puppeteer-core 24.31.0, sandbox intacto. Se observaron cero errores `pageerror` al cargar. La UI se sirvió estáticamente sin APIs; las peticiones POST recibieron 501. Por ello, las capturas solo acreditan layout inicial/tema/localización. Una interacción ad hoc Chromium falló por selector nulo y no se cuenta como PASS. Las pruebas Node ejercitan controles con las fixtures de la suite existente.

## Estado, commits y pruebas

Base actual: `8d24715a32aa7bd0c82a7c95c375b3702cb238b0`; rama `design/ux-redesign-20261215`; candidato `cbab743bfd01a2f0042e7c1a8892366869236137`. Sin merge ni despliegue.

Lectura inicial de `scripts/odyssey-dev status` y `public-status` (host aprobado): fuente/checkout DEV limpios en base; runtime y n8n saludables; marcador de activos igual a base; `workflow_source_provenance=MATCH`, `public_route_provenance=MATCH`, endpoint accesible y 25 rutas inventariadas con `speaker-identities.js` ya incluida. Es solo el estado previo, no una verificación post-deploy. Cloudflare no se modificó.

Pruebas del candidato (15/12):

- `node --test tests/odyssey_web_app.test.mjs tests/odyssey_web_calendar.test.mjs tests/odyssey_web_preferences.test.mjs tests/odyssey_web_client.test.mjs tests/odyssey_web_notes.test.mjs`: **PASS**, 5 suites, 37 casos de Notes/Forja incluidos.
- `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/core/test_local_conversations.py tests/runtime/test_write_stage_contracts.py -k 'conversation or archive or welcome or athena or apolo'`: **34 passed, 36 deselected**.
- `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/runtime/test_runtime_boundary.py -k 'conversation or archive or welcome'`, con aprobación nativa de sockets locales: **13 passed, 42 deselected**.
- `node --check` de `app.js`, `preferences.js`, `speaker-identities.js`, `calendar.js` y `notes.js`, y `py_compile` de los cinco módulos Python modificados: **PASS** tras la última corrección.
- `git diff --check`: **PASS**.
- Revisión final de inventario/diff: **PASS**; todos los archivos modificados corresponden a este alcance. El inventario antes de publicar ya confirmó que se usa el módulo estático existente.
- Hooks normales de commit: `ruff check`, `ruff format`, regresión pytest completa y NoteSchema canónico: **PASS**. La primera regresión detectó cuatro doubles de Athena con firma anterior al parámetro de idioma y tres expectativas estáticas de navegación obsoletas; se actualizaron esos consumidores de prueba, los siete casos aislados pasaron y el siguiente hook completo terminó PASS.

No se introdujo una ruta pública; los retratos usan el módulo existente. La preferencia se guarda con el actor autenticado de la petición. Las pruebas prueban separación de actores/restauración en servicio local, no una bóveda real ni la cuenta DEV.

## Impacto IA y estado actual (sin cambio de interpretación)

- Se añadió `interface_language` al payload de Atenea pública y Apolo. La fuente es la preferencia persistida del actor autenticado; no se deriva del idioma del mensaje. Los cambios limitados de instrucción en `athena-guide.txt` y `apolo.txt` solo controlan el idioma de `message`/`answer` y preservan texto factual, nombres y evidencia originales.
- Consumidores directos: el renderer de conversación muestra `message`/`answer` y Apolo puede producir una pregunta de aclaración. Consumidores indirectos: el registro de turno y las presentaciones de chat guardan esa misma respuesta; los snapshots, hechos, NoteSchema, IDs, propietarios, permisos, lowering y operaciones no cambian. Forge recibe su `language` existente; las etiquetas Hades/Cronos/Iris y el catálogo usan la localización de UI y `presentation` almacenada con fallback.
- No se cambia Orfeo, Luna/Hermes, clasificación, extracción de facts, identidad, Atlas, roles ni esquema de salida. Ninguna traducción se aplica a hechos, notas, chats previos o schema personalizado.
- Consultadas las guías oficiales vigentes de [generación de texto](https://developers.openai.com/api/docs/guides/text) y [salidas estructuradas](https://developers.openai.com/api/docs/guides/structured-outputs?api-mode=responses). No se cambia SDK, modelo, formato estructurado ni mecanismo de reintento; solo el idioma de presentación explícitamente autorizado.

## Implementación observada

- La navegación inicial ahora selecciona Hades y conserva los tres iconos Hades/Cronos/Iris. El drawer reutiliza el feed como índice de conversaciones; Activas es el filtro inicial. Las ordena por `updated_at` descendente y desempata por ID estable; usa `speaker_id`/estado persistidos, no texto de títulos.
- Servicio local: listado incluye estado archived opcional, restore elimina solo el marcador de archivo, y preferencias de idioma se guardan bajo el estado del actor. Nuevas rutas no agregadas: `/conversation/restore` y `/conversation/preferences` usan el webhook público de conversación existente.
- Bienvenida localizada de cinco mensajes; el actor existente conserva `athena-welcome-v1`. La inicialización no reemplaza turnos y está bloqueada para hilos archivados/conversaciones usadas. La guía visual de Carlos/Lucía y la gráfica son elementos efímeros de UI con datos ficticios, no notas ni llamadas a IA; para un hilo histórico con diálogo se ofrece una continuación visible sin reescribirlo.
- Cinco retratos originales nativos se optimizaron a WebP 320×320 y quedaron embebidos en `speaker-identities.js` (~70 KB binarios). No se añadieron recursos/rutas públicas. La identidad neutral conserva el fallback SVG.

## Pendiente material para validar y publicar

- Ejecutar la cadena real con datos CLEANROOM sintéticos para preferencias existente/nueva, idioma Atenea (lectura/respuesta o aclaración), Forja y preservación; guardar payload/evidence sin datos privados. No se hizo llamada al proveedor en este turno.
- Reutilizar un flujo físico CLEANROOM existente y compatible con el código actual para listar/restaurar, bienvenida, click directo/recuperado a Forja, recarga, errores JS e interacción móvil. Los servicios CLEANROOM estaban detenidos en evidencia del 14/12; el `host.py` y `browser.mjs` antiguos apuntan a rutas/contratos de noviembre y no se usaron. No crear un harness nuevo.
- Reprobar con una cuenta nueva sintética y otra sintética existente: elección inicial explícita y preferencia, cambio ES→FR→EN→CA y retorno, recarga, historial/schema intactos.
- Después, revisar diff/archivos nuevos y carreras; integrar normalmente en DEV, usar `ODYSSEY_DEV_EXISTING_ACCOUNT_WELCOME=1` solo con deploy autorizado, comprobar health, activos, provenance y el thread estable/preferencia existente sin escribir facts. Sin prueba autenticada, no declarar esa parte verificada.

No se habilitaron rutas Cloudflare, no se cambió PROD y no se accedió a la historia de la cuenta DEV durante esta etapa.

## Revisión independiente de ChatGPT (15/12, 11:12)

Se reprodujo con el corpus de bienvenida original de `8d24715a` el fallo `ConversationError: request ID is already bound to another turn`: el seed de cinco mensajes nuevo intentaba reutilizar cuatro IDs históricos con texto distinto. Corrección: conservar los cuatro mensajes exactos existentes y extender solo el hilo automático no usado con IDs de versión `-redesign-01` a `-redesign-05`; reanudar seed interrumpido e impedir regeneración de archivados o hilos usados. No se reescriben mensajes. Primer mensaje localizado ahora presenta a la diosa de la sabiduría. Corregido también el composer oculto en nuevo chat y bienvenida; SUPPORT completado con autoría Atenea permite continuidad sin alterar restricciones READ/WRITE/mixed. Se preserva estado de cancelación activo. Eliminado Journey de turnos automáticos de bienvenida; demo nueva se muestra una sola vez. Actor existente sin preferencia persistida conserva la selección local o el español por defecto histórico; nuevo actor elige. Pruebas independientes: 45 Python de conversación/runtime y 155 Node web PASS; diff limpio. Captura estática móvil revisada: cabecera compacta, tres iconos y Hades inicial coherentes con decisión del usuario; no prueba de carga real.

Pendiente identificado independientemente: Atlas es autor directo del READ integrado pero el parámetro idioma solo llega a Atenea y Apolo; Iris aún no recibe preferencia explícita en texto de gráfico; las definiciones base tienen nombres localizados pero muchas descripciones solo en inglés. No afirmar idioma global completo hasta cubrir estos caminos. Apolo tiene una instrucción previa «user's language» que debe alinearse con la preferencia seleccionada sin cambiar semántica. El fallback sin preferencia no debe forzar inglés en callers históricos. Revisar guardado de preferencia y selección rápida para que UI/actor coincidan y conservar hechos originales. Preparado con runner existente un runtime aislado en `/tmp/odyssey-ux-redesign-focal-20261215/backend-runtime/P2_APP`, workflow SDK renderizado con target 172.19.0.1:18765 y assets candidatos en mount CLEANROOM existente. Sin nuevo harness ni acceso a datos DEV. Aún no deploy.

## Continuación focal de idioma (15/12, 11:12)

La implementación focal cubre los tres huecos pendientes de presentación, sin modificar hechos ni contratos semánticos:

- Atlas recibe `interface_language` solo en el input de su READ dividido. La instrucción se añade después del prompt READ efectivo; `atlas-recovery-common.txt`, `atlas-read.txt`, las decisiones, recuperación, membership, IDs, límites, schema y ramas WRITE conservan su contenido y comportamiento. El consumidor directo es el render de la respuesta READ; la evidencia y el contenido de nota mantienen el idioma original.
- Iris recibe el locale persistido en la presentación de gráficos dentro de `InsightsService.present_existing_read`; `create` y `edit` usan la misma preferencia del actor, y `preview_synthetic` solo recibe el locale que Forge ya lleva. No se repite Atlas/SQL ni se cambian valores, consultas o contratos de gráfico. El renderer sigue consumiendo el contrato existente y el listener de cambio de idioma no reescribe widgets guardados.
- `config/note-schema.json` mantiene intactos los `description`, tipos, IDs, propiedades y constraints. Se completan `presentation.short_descriptions` ES/CA/FR/EN de definiciones base para que Notes/Forge rendericen con `document.documentElement.lang` y fallback al texto fuente. No se traduce el contenido de notas ni schemas personalizados. La demo de bienvenida localiza también etiquetas X/Y “Month/Fictional count”.
- Apolo/Atenea aceptan una preferencia opcional; sin ella, conservan el idioma histórico del usuario. La instrucción modificada de cada prompt solo limita la presentación de la respuesta y preserva texto/facts/evidencia. Callers: actor persistido hacia Atlas/Atenea/Apolo; Iris lo carga desde preferencias para Insights; renderer existente hacia el usuario. Ningún locale influye en búsqueda, interpretación, permisos ni escritura.
- El guardado del selector serializa cambios rápidos y aplica el último locale confirmado; la carga inicial comprueba si el usuario cambió selección mientras llegaban preferencias e historial. El double de app de la suite se actualizó para esta interfaz de controlador y se añadió una prueba de dos selecciones guardadas en orden.

Verificación focal:

- Node: 5 suites de web PASS tras actualizar el double y añadir la prueba de selección rápida.
- Python: 91 PASS, 3 skip y 3 deselected. Los 3 excluidos son comparaciones históricas que requieren `docs/experiments/results/first-luna-original45-input-20261127.json`, ausente en este worktree; no son pruebas del cambio actual.
- `ruff check`, `ruff format --check` y `git diff --check`: PASS.
- CLEANROOM: el runtime sintético y el endpoint estático respondieron 200; una sesión Chromium nueva leyó preferencia `fr` y mostró cabecera localizada “Le royaume de la mémoire”. La escritura del locale pasó por el webhook de conversación y quedó guardada bajo el actor sintético. Varias cargas posteriores del navegador quedaron esperando a que terminara la inicialización, incluida una de 60 s; no se alcanzó el webhook `/api/request`. Por ello no se ejecutó el proveedor y faltan evidencia física de Atlas/Apolo, Iris y Forge, la selección física completa ES/CA/FR/EN y la persistencia tras sus cambios. No es PASS E2E ni certificación.
- Las capturas `focal-live-mobile-conversation-loading.png`, `focal-live-desktop-conversation-loading.png` y `focal-live-mobile-language-load-failure.png` muestran la UI real servida mientras el feed seguía en `Cargando…`; son evidencia del bloqueo observado, no una captura de PASS.
- No se modificó DEV/PROD, no se cambió ningún workflow durante esta corrección y no hubo operación sobre notas Markdown/identidades. El estado de idioma y el manifest vacío generados por esta prueba pertenecen solo al actor sintético P2_APP y se restauran al cerrar CLEANROOM.

La continuidad queda sin merge ni deploy: la autorización condicionada no se ejecuta con el flujo físico incompleto. Mantener el candidato en esta rama para completar la comprobación focal CLEANROOM tras estabilizar la carga de conversación; no repetir rediseño ni campaña general.

### Limpieza CLEANROOM pendiente de autorización de administrador

El runtime PID 67864 fue comprobado en `/tmp/odyssey-ux-redesign-focal-20261215/backend-runtime/P2_APP` y quedó detenido. La plantilla y schema activo de la fixture se restauraron byte por byte a `tests/fixtures/odyssey-test-note-schema.json` (SHA-256 `2476dcd6eca373d01f282040d950f6f5f0190faa8fef1b562216448a86669920`); se eliminó únicamente el directorio de conversación/preferences vacío que la prueba creó para el actor sintético. El contenedor temporal CLEANROOM está detenido; DEV y PROD no se tocaron.

Importé los backups de `odyssey-online` y `odyssey-online-static` con `--activeState=false`, pero la consulta de solo lectura al SQLite de n8n todavía muestra `active=1` para ambos workflows. La desactivación por el endpoint nativo `/rest/workflows/{id}/deactivate` respondió HTTP 401. No intenté leer credenciales ni editar la base de datos. Para cerrar la restauración falta que una sesión administrativa autorizada despublique esos dos workflows; no iniciar el contenedor hasta completar ese paso.

## Diagnóstico independiente de carga y concurrencia (15/12, 12:38)

- Dos Codex coincidieron durante la campaña, incluyendo el despliegue de localizaciones. La lectura de metadatos de CLEANROOM da 191 ejecuciones de `odyssey-online` correctas entre 11:35 y 12:16 local: 54 de conversación (mediana 2,44 s; máximo 21,73 s), 113 de Notes (6,32 s; máximo 20,57 s), 23 de Calendar (4,38 s; máximo 21,07 s) y una petición product de comprobación inválida. El nodo HTTP de conversación tarda normalmente 4–20 ms; el resto de latencia corresponde a ejecución/espera de n8n. No hay OOM en los registros de kernel consultados. La concurrencia es una causa probable de lentitud, no una causa demostrada de todas las esperas.
- Evidencia concreta de la prueba incorrecta: ejecución 5227 guardó `ca` a las 12:09:51; 5246 recuperó `ca`, 5281 listó con `welcome_language=ca`. La prueba posterior exigía `document.documentElement.lang === 'fr'` durante 60 s. Debe esperar el locale persistido real, no un valor fijo de una iteración previa.
- El resultado materializado de las ejecuciones 5145/5199/5226/5281 devolvió únicamente `main` sin turnos, `open_welcome=false`. Corrección acotada: un `main` vacío y no archivado no constituye historial previo, tanto al seleccionar idioma inicial en UI como en `ensure_welcome` y `list_conversations_with_welcome`. Otros threads existentes, incluso vacíos archivados, siguen bloqueando el seed ordinario; el manifest original se conserva. Prueba focal con main vacío, CA, recarga FR sin reescritura: PASS. 9 Python de bienvenida y 54 Node app/preferences PASS; Ruff y diff limpios.
- El candidato de idioma de Codex y la corrección se guardan juntos. Las tres capturas de carga incompleta se conservan explícitamente como evidencia de fallo, no PASS. No se repite campaña física mientras el otro Codex ejecuta validaciones del mapa. DEV ya está en `4a0aa4e1` (localizaciones/Iris); integración futura debe conservar esos cambios, en particular NoteSchema, renderer y navegación de mapa. No arrancar CLEANROOM anterior hasta resolver la restauración de workflows con mecanismo nativo. Sin cambios DEV/PROD.
- La primera ejecución del hook completo detectó una expectativa histórica de `test_ordinary_schema_properties_are_filterable_and_calendar_contract_is_untouched`: prohibía incluso metadatos de presentación en Calendar Day. La comparación estructural de `config/note-schema.json` contra `8d24715a`, excluyendo únicamente `presentation` recursivamente, acredita igualdad de todos los campos restantes. Se actualiza la prueba para exigir las cuatro traducciones, mantener `semantic_definition` ausente y `filterable=false`, y comprobar que Calendar Day sigue fuera de los tipos ordinarios de Forge. Prueba focal PASS. No se altera el contrato semántico de calendario.

## Continuación de integración — 15/12/2026

- DEV actual verificado en `/home/ragdehl/projects/odyssey-dev`: rama `feat/insights-v1-iris`, HEAD `5fb23ee74793b23ea9395cf6e62cae713c932a9e`, checkout limpio. Se integró ese commit en esta rama; se conservaron el tipo Location, los contratos/esquemas de mapa de Iris, el renderer/navegación a notas y las traducciones dinámicas. No se modificó DEV ni PROD.
- El merge tuvo conflictos solo en la navegación de `app.js` y las expectativas web: se conservó Hades/Cronos/Iris (tres destinos) y la navegación del rediseño, incorporando el render `omitted_rows` y los casos de mapa/Location provenientes de DEV. Los workflows y rutas públicas no se cambiaron.
- Se detectó que el doble `FakeDocument` de Calendar no exponía `documentElement.lang`, ya consultado por las etiquetas de NoteSchema. Se completó ese doble; el código de producto no se cambió por este diagnóstico.
- Verificación web focal: `node --test tests/odyssey_web_app.test.mjs tests/odyssey_web_calendar.test.mjs tests/odyssey_web_preferences.test.mjs tests/odyssey_web_client.test.mjs tests/odyssey_web_notes.test.mjs` — **5/5 suites PASS**. La suite Calendar se aisló tras un `SIGKILL` del test runner; `node tests/odyssey_web_calendar.test.mjs` identificó la carencia del doble y pasó **14/14** tras corregirlo.
- Verificación Python focal con permisos nativos para localhost y exclusión únicamente de los tests marcados como históricos: `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q -m 'not historical_experiment' tests/core/test_direct_note_mutations.py tests/core/test_forge.py tests/core/test_local_conversations.py tests/core/test_write_pipeline.py tests/core/test_write_proposals.py tests/runtime/test_forge_runtime.py tests/runtime/test_insights.py tests/runtime/test_queued_runtime.py tests/runtime/test_runtime_boundary.py tests/runtime/test_write_stage_contracts.py tests/test_note_schema.py` — **401 passed, 3 skipped, 3 deselected**. Los tres skips son contratos aplazados ya descritos por la suite; los tres deselected son los casos históricos congelados de `test_write_stage_contracts`.
- `/home/ragdehl/projects/odyssey/.venv/bin/ruff check` sobre los diez módulos Python cambiados y `ruff format --check` sobre los mismos: PASS. `scripts/validate_note_schema.py`, `node --check` de los módulos web modificados y `git diff --check`: PASS. La ejecución exploratoria de `ruff check .` reportó 201 hallazgos; el mismo comando contra el checkout DEV limpio `5fb23ee7` reportó los mismos 201 (errores previos ajenos a este diff). No se reformateó ni cambió código ajeno.
- No se ejecutó CLEANROOM: la evidencia restaurativa previa permanece sin resolución administrativa, y una consulta nativa de solo lectura confirmó que `odyssey-cleanroom-n8n-e2e-temp-20261214` está detenido (`Exited (0)`); no se inició. El informe de restauración conserva que `odyssey-online` y `odyssey-online-static` seguían `active=1` en su SQLite después de importar backups con `activeState=false`, y que la desactivación REST devolvió 401. El estado actual del contenedor no acredita despublicación de esos workflows. Iniciarlo incumpliría la instrucción registrada de no arrancarlo hasta completar la desactivación administrativa.
- También sigue pendiente la evidencia aislada del fallo READ→Iris descrito arriba: un smoke de mapa sintético anterior pasó, pero un READ de Location real del DEV de esa huella obtuvo `InsightsProviderUnavailable`, con causa exacta no preservada. Las pruebas in-process actuales pasan, pero no resuelven ni sustituyen ese límite de proveedor.
- Resultado operativo: merge integrado y cambios focales guardados en esta rama; sin deploy DEV, sin interacción con notas del actor DEV y sin cambios PROD. El deploy queda bloqueado hasta disponer de CLEANROOM con workflows restaurados y completar la verificación focal READ→Iris prevista por la evidencia existente. El caso nuevo de delegación WRITE de Atenea no se ejecutó.
