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
