# Atenea guide · fase 1 implementada — 2026-12-13

Estado: implementación local para revisión. Sin merge, push ni deploy.

## Cambios

- Se añadió el registro común de presentación en `odyssey_web/speaker-identities.js`, con IDs estables, nombres en ES/CA/FR/EN, colores y perfiles declarativos para Odyssey, Apolo, Hefesto e Iris. Odyssey es el fallback neutral. `atenea` no se reasigna y no se registra una nueva Atenea.
- `odyssey_web/icons.js` genera avatares SVG originales para usuario, Odyssey, Apolo, Hefesto e Iris mediante el mecanismo SVG local existente.
- El chat presenta usuario a la derecha e IA a la izquierda; cada burbuja muestra avatar y nombre. La etiqueta de resultado/estado permanece separada de la identidad. El estilo usa el color de cada perfil y conserva el tema existente.
- `speaker_id` es opcional en turnos `assistant`; `role`, `request_id`, replay y continuidad del planificador no cambian. Se conserva en el store segmentado, su índice de idempotencia, respuesta del runtime, workflow n8n, entrega live, recuperación y paginación. Los mensajes históricos sin el campo se muestran como Odyssey.
- La autoría de Apolo se transporta solo cuando el resultado visible procede de su respuesta explícita. Los mensajes de Core, Journey, carga y errores mantienen Odyssey, aunque Journey registre pasos de Apolo. Los turnos recientes del planificador siguen proyectando únicamente `role` y `text`.

## Personalidad y emisores

Los perfiles ligeros de Apolo, Hefesto e Iris quedan declarados en el registro, como preparación de fase 1. No se editaron prompts ni se añadieron llamadas LLM; el texto producido conserva exactamente la salida actual de cada emisor. Apolo es el único de estos emisores que actualmente tiene una respuesta visible identificable en el chat ordinario. La integración visual de Hefesto corresponde a Forja, excluida expresamente de este cambio; Iris no produce actualmente burbujas de chat. No se activaron sus perfiles en salidas estructuradas ni en estados técnicos.

La respuesta de Apolo y sus aclaraciones siguen el contrato existente. La atribución se propaga como metadato opcional; no selecciona etapas, decisiones ni resultados.

## Verificación

- `node tests/odyssey_web_app.test.mjs`: **46 passed**. Incluye reload legacy, paginación, fallback neutral, etiquetas localizadas y alineación de burbujas.
- `node tests/odyssey_web_client.test.mjs`: **49 passed**. Incluye passthrough sintético por n8n en entrega live, persistencia del turno y recuperación.
- `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/core/test_conversations.py tests/core/test_local_conversations.py`: **47 passed**. Incluye lectura tras recarga, compatibilidad del rol y exclusión de `speaker_id` del contexto del planificador.
- `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/runtime/test_product_outcomes.py tests/runtime/test_delivery_results.py tests/runtime/test_runtime_boundary.py tests/core/test_application.py`: **114 passed** con permiso nativo para sockets locales. La prueba HTTP focal también confirmó persistencia de `speaker_id` junto al turno `assistant`.
- `python3 -m compileall -q odyssey_core odyssey_runtime` y `git diff --check`: correctos.
- Chromium headless shell 156.0.8078.108 capturó la fixture sintética en 390×844 y 1365×900. Las capturas muestran usuario a la derecha, Apolo a la izquierda, nombres, avatares y el composer sin overflow visible. Son smoke visual local con HTML sintético; no son una ejecución de la aplicación conectada a runtime/n8n.

Capturas:

- [Móvil 390×844](atenea-guide-phase1-evidence-20261213/mobile.png)
- [Escritorio 1365×900](atenea-guide-phase1-evidence-20261213/desktop.png)

## Límites

- No se ejecutó proveedor ni se comprobó una respuesta nueva de Apolo en vivo; la procedencia está cubierta mediante el serializer real y pruebas de proyección con respuestas sintéticas. No hubo escritura de notas.
- Las pruebas de almacenamiento, n8n y UI verifican reload, entrega y paginación en sus fronteras sintéticas. No equivalen a certificación física completa UI→n8n→runtime.
- No se modificaron Forja, READ/WRITE, Orfeo, TRACS, NoteSchema, almacenamiento de notas, prompts, ni el ID histórico de Atenea. No se implementaron Atenea guía, soporte, proactividad o Iris transversal.

## Revisión independiente y correcciones posteriores

- Se reprodujeron y corrigieron la pérdida de `speaker_id` al serializar una aclaración del planner y el fallo del registro JS con nombres heredados del prototipo (`constructor`, `__proto__`, `toString`). El fallback de autores desconocidos es Odyssey.
- Se comprobó que la ruta READ directa de Atlas reutiliza el campo histórico `apolo` con `source=atlas`. No se atribuye ese texto a Apolo; queda presentado bajo Odyssey, igual que los resultados mixtos sin un autor único. Un resultado vacío de Apolo tampoco se atribuye a esa IA cuando se conserva la aclaración original.
- Se añadió exclusivamente tono de comunicación al `answer` de Apolo y a `assistant_text` de Hefesto, después de verificar los callers reales. Los prompts previos se conservan literalmente; sin cambios de schema, explanation, decisiones, herramientas ni llamadas nuevas. Iris no tiene una burbuja conversacional propia todavía; no se alteró su prompt estructurado ni se reasignó Atenea.
- Tests repetidos directamente: frontend 46, cliente/n8n 49, Core y runtime/conversaciones 163, planner y Forja 107; total **365 correctos**, sin fallos finales. Se añadió cobertura de aclaración, atribución Atlas/Apolo y fallback. Un test de igualdad de PlannerClarification esperaba el metadato antiguo ausente; se ajustó solo el autor, conservando las expectativas semánticas y comprobaciones de efectos.
- Capturas sintéticas móvil y escritorio inspeccionadas: alineación y legibilidad correctas en ambas; no son una comprobación de la aplicación conectada. Los retratos SVG son estilizados y provisionales. No se ejecutó proveedor ni campaña física; el tono real y el E2E conectado quedan pendientes. Sin merge, push o deploy.

## Integración local y pruebas reales focalizadas

- La prueba de publicación detectó que `speaker-identities.js`, importado por la aplicación, no figuraba en el workflow estático ni en el inventario de rutas DEV. Se añadió el GET con MIME JavaScript y se enlazó al mismo servicio de assets existente, sin crear infraestructura nueva. Se actualizaron exclusivamente las expectativas de inventario/publicación y la comprobación de CSS para no depender del orden de declaraciones. Los 64 tests de frontend estático y operadores DEV/PROD pasaron. Total de pruebas offline en las dos revisiones: 429 (365 + 64).
- Se cargó la aplicación original (`index.html`, `app.js`, CSS y módulos) en Chromium en un servidor estático local temporal. Las operaciones de conversación se dirigieron al handler HTTP real del runtime, con una identidad ficticia y almacenamiento temporal; no se usó n8n ni proveedor en esta comprobación. Se persistieron dos intercambios sintéticos, uno con aclaración de Apolo y otro sin autor legacy. En 390×844 y 1365×900 después de recargar se observó la secuencia user/apolo/user/odyssey, los cuatro avatares, nombres, alineación derecha/izquierda y ausencia de overflow horizontal y excepciones JS. Las restantes APIs no formaron parte de la prueba. Capturas inspeccionadas: `atenea-guide-phase1-evidence-20261213/actual-app-mobile.png` y `actual-app-desktop-reload.png`.
- Se realizaron dos llamadas focalizadas reales, con datos ficticios y el launcher existente. Apolo, mediante el adaptador actual y outcome de referencia ambigua: «No se puede determinar a cuál Carlos te refieres: los candidatos son Carlos de Toulouse y Carlos de Barcelona. No se ha confirmado ningún efecto.» 790 tokens de entrada, 65 de salida; preservó ambos candidatos y la ausencia de efectos, aunque el estilo podría ser más conversacional y formular la pregunta directamente. Hefesto, mediante el benchmark existente (`profesion`): «Puedo añadir “Profesión” a Persona como texto libre, para registrar la ocupación conocida sin imponer una lista cerrada. Así podrás filtrar personas por una profesión concreta. ¿Te sirve esta propuesta?» Propuso la propiedad `profession` de `person`, sin publicar, leer notas ni llamar a Atlas/Iris. 4269 tokens de entrada y 329 de salida, coste estimado por el benchmark 0,00069805 USD. Sin errores de proveedor. Total de las dos llamadas: 5453 tokens (5059 entrada, 394 salida). Evidencia temporal `/tmp/odyssey-phase1-apolo-live.log` y `/tmp/odyssey-phase1-hefesto-live.23K9RM/cases/profesion.json`.
- No se ejecutó una campaña completa UI→n8n→runtime→proveedor en una instancia CLEANROOM: no había host/servicios sintéticos activos en los puertos aprobados y el manifiesto histórico original45 no está presente en este worktree. No se tocaron DEV/PROD. La prueba local de conversación y las dos llamadas focales no son una certificación física completa. Los perfiles de Iris y futura Atenea permanecen para las próximas fases. No merge, push ni deploy.
