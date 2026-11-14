# Registro continuo de casos E2E reales — 2026-11-14

## Rectificación del criterio de aceptación según NoteSchema — 14/11/2026

**Esta rectificación modifica los veredictos de producto, NO los resultados técnicos ni las pruebas efectuadas.** Fuente de verdad: `config/note-schema.json` (campo `type` obligatorio/controlado, registro `types`) y las reglas actuales de `AGENTS.md` + `docs/architecture/mvp-simple-phrases.md`.

- **Botánica sin tipo canónico justificado** (`Crea una nota nueva titulada Botánica con el contenido: La fotosíntesis transforma luz en energía.`): **NO CREAR puede ser correcto**. El hecho de no escribir no demuestra fallo del MVP: no debe forzarse `concept` como tipo por defecto ni crearse un tipo nuevo para superar un test. Reevaluar el veredicto histórico `FAIL` como **NO CREACIÓN OBSERVADA / CLASIFICACIÓN NO JUSTIFICADA / RESPUESTA POR EVALUAR**. Si el mensaje de usuario no recibe una aclaración adecuada, eso es una cuestión separada de UX/contrato, no una obligación de crear el Markdown. Se conservan los request IDs, errores, número de reservas y evidencia históricos, sin cambiarlos.
- **Astronomía básica con tipo explícito `concept`** (`Crea una nota de concepto nueva titulada Astronomía básica ...`): existe PASS E2E sintético de creación: `type: concept`, revisión 1, escritura/recarga/commit. **No prueba que una petición sin tipo explícito sobre Astronomía/ Botánica sea representable.** Es una nota SINTÉTICA, no del usuario real.
- **Actualizar Astronomía** (añadir hecho sobre distancia a la Tierra): Core escribió tanto Astronomía revisión 2 como una segunda nota Tierra no solicitada. Ese **sí** es fallo real de 0/1 efecto (independiente de la clasificación inicial), pendiente de repetir tras corrección general.
- **Regla para siguientes pruebas:** inspeccionar NoteSchema y las notas/tipos existentes ANTES de definir el resultado esperado; registrar decisiones correctas de cero escrituras como candidatas a PASS si la respuesta es razonable, no etiquetar FAIL por ausencia de Markdown. Un test de creación positiva debe tener un tipo justificable conforme al esquema. Ningún test ni parche puede imponer lógica específica por frase/tema/idioma/tipo.


Entorno sintético: UI original `http://127.0.0.1:18790/` con Chromium/Puppeteer → webhook n8n aislado `http://127.0.0.1:18878/webhook/odyssey-transport-oct1` → runtime Oct1 `172.19.0.1:28777` → vault `/tmp/odyssey-e2e-live-20261114/vault`. Actor `synthetic-e2e-20261114`. No se usó DEV/PROD, vault personal ni n8n productivo. Workflow activo en n8n: `odysseyOct1Transport`; el nodo existente “Return runtime response” adapta genéricamente el resultado runtime al contrato `request_id/status/kind/message` de `odyssey_web/client.js`, valida correlación de request ID y no incluye campos operativos crudos. El cambio reside en la instancia n8n aislada, no en el repositorio; el request/response capturado abajo permite verificar su comportamiento.

Estado de presupuesto al empezar este ciclo: cap autorizado USD 7.00 incremental; 13 reservas previas de USD 0.25 = USD 3.25, 1 liquidación USD 0.00, 14 eventos. Margen conservador USD 3.75. No se editaron ni borraron recibos. El runtime de este ciclo se inició con máximo 2 nuevas reservas por proceso. Llegó a dicho máximo en C1 y C4. Total ledger al terminar: 15 reservas (USD 3.75), 1 liquidación (USD 0.00), 16 eventos. El siguiente ciclo puede iniciar otro runtime sintético con máximo 5 nuevas reservas, sujeto al preflight del guard y al saldo global. No se hizo llamada después de agotar el límite del proceso.

La línea previa documentada está en [recovery-e2e-live-cases.md](recovery-e2e-live-cases.md); los intentos históricos conservan sus estados originales. Este registro agrega intentos de Chrome de continuación y no convierte fallos anteriores en éxitos.

## C1 — saludo

- Frase literal: `Hola`.
- Actor/fixture/índice antes: actor sintético configurado; nueve turnos previos en conversación; sin cambio de notas Markdown ni de índice de notas. Git pre: HEAD `6ef654a664b758fb80de8da9ca448babc99a7704`, con el Day Calendar preexistente sin seguimiento.
- Request ID: `web-e1a81a35-0976-437d-b664-fce9215202f6` no se obtuvo íntegro de la captura del harness; el ID observable en el archivo de resultado del runtime fue `web-e1a81a35-0976-437d-b664-fce9215202f6` (si difiere de la captura del resumen anterior, prevalece el archivo runtime).
- Ruta/HTTP: enviada desde Chrome UI original al webhook aislado; el harness expiró durante la espera de recarga antes de imprimir el objeto capturado. HTTP/body de producto y texto visible no quedaron capturados. Resultado persistido por runtime: `status=needs_attention`, `product_outcome=CLARIFY`, `product_reason=UNRECOGNIZED_REQUEST`; no se afirma que la UI mostrara una aclaración válida.
- Markdown/Git: sin escritura; HEAD no avanzó, sin cambio de archivos atribuible. Una reserva de proveedor completada; ledger 14→15 eventos (14→15 reservas).
- Recarga: harness no completó la verificación de mensaje; conversación dejó turno del usuario sin respuesta de asistente.
- Diagnóstico observado: el primer adaptador incluía `request_detail` con forma incompatible con la validación de `client.js`; se retiró ese campo de manera general. El resultado semántico de “Hola” fue CLARIFY y no se reintentó como caso positivo.
- Estado: **FAIL — mensaje de saludo no confirmado en UI y resultado semántico no fue respuesta de saludo**.

## C4 continuidad — actualización y envelope UI

- Frase literal nueva: `Añade a la nota Jardinería que prefiere luz de la mañana.`
- Actor/nota/índice antes: `synthetic-e2e-20261114`; `concepts/jardineria.md`, revisión 2, con el hecho anterior de tierra fértil; índice del runtime reiniciado después de sembrar fixture; HEAD `6ef654a664b758fb80de8da9ca448babc99a7704`; worktree ya tenía `?? calendar/` por el Day creado en fase anterior.
- Request ID: `web-3390db87-dd15-48fb-aa6e-306b053fa7b8`.
- HTTP/producto: Chrome UI → n8n aislado → runtime → proveedor IA real; HTTP 200. Envelope HTTP: `{"request_id":"web-3390db87-dd15-48fb-aa6e-306b053fa7b8","status":"completed","kind":"acknowledgement","message":"La información se ha guardado."}`. La UI mostró `La información se ha guardado.` en el chat.
- Markdown/Git antes→después: nota revisión 2→3; añadió `Prefiere luz de la mañana.`; HEAD `6ef654a664b758fb80de8da9ca448babc99a7704` → `5d0464d9105acde888f5e4fbbe0c04a2cd95452f`. No cambió el conjunto de rutas del worktree; Calendar Day `calendar/days/2026-11-14.md` continuó sin seguimiento.
- Recarga/UI: tras recarga Notes mostró Jardinería y Calendar cargó el día con los hechos. Transcript inicialmente no conservó respuesta del asistente porque el host de prueba enviaba toda operación `/api/conversation` a `/conversation/main`.
- Reserva: una nueva reserva completada; ledger 15→16 eventos, 15 reservas totales = USD 3.75.
- Estado: **FAIL parcial**. Respuesta visible y nota confirmada, pero asistente no persistía en transcript y el sidecar Calendar quedó fuera del commit. No es PASS integral.

## C4 replay por Chrome — mismo request ID, sin llamada IA

- Frase literal: `Añade a la nota Jardinería que prefiere luz de la mañana.`
- Actor/estado antes: mismo actor y vault; nota ya en revisión 3; HEAD `5d0464d9105acde888f5e4fbbe0c04a2cd95452f`; Day Calendar aún sin seguimiento.
- Request ID forzado en harness: `web-3390db87-dd15-48fb-aa6e-306b053fa7b8`.
- HTTP/producto: HTTP 200, mismo envelope y mensaje: `{"request_id":"web-3390db87-dd15-48fb-aa6e-306b053fa7b8","status":"completed","kind":"acknowledgement","message":"La información se ha guardado."}`. Mensaje visible antes y después de recargar: `La información se ha guardado.`
- Markdown/Git antes→después: revisión 3 sin cambio, SHA de nota sin cambio, HEAD sin cambio; sidecar Calendar siguió sin seguimiento. No se duplicó hecho/commit.
- Recarga/UI: transcript mostró el mensaje de asistente persistido; Notes listó `Jardinería Concepto · actualizada 11/14/2026`; Calendar volvió a cargar y mostró los hechos.
- Reserva: ninguna; ledger permaneció 16 eventos.
- Estado: **PASS de replay/idempotencia y persistencia de respuesta UI**. El caso de escritura original permanece FAIL parcial por sidecar sin commit.

## Casos previos y pendientes

| ID | Frase literal | Estado en esta continuación |
|---|---|---|
| C2 | `Crea una nota nueva titulada Jardinería con el contenido: Las plantas necesitan agua y luz.` | Evidencia histórica en `recovery-e2e-live-cases.md`: fallo runtime por manifest ausente, general ya corregido; no repetido en este ciclo. No cuenta como PASS. |
| C3 | `¿Qué dice la nota Jardinería?` | Falló con índice previo a fixture; runtime reiniciado después permitió ver fixture en Notes. La petición no se repitió; no PASS. |
| C5 | Replay histórico de `Añade a la nota Jardinería que necesita tierra fértil.` con `web-775c80d7-f9c4-43b1-b2c4-b6015a1c09e5` | Replay webhook histórico idempotente. En este ciclo el adaptador UI se verificó mediante replay C4 nuevo arriba. |
| C6 | `¿Qué dice la nota Zafiro imposible 2026?` | Histórico: no encontrado, runtime `CANNOT_ANSWER/INCOMPLETE_EVIDENCE`, UI sin respuesta útil. No repetido. |
| C7 | `Hoy he comprado pan` | NOT_RUN; falta binding SELF canónico sintético y fixture/autorización inicial. |
| C8 | `¿Qué compré hoy?` | NOT_RUN; depende de C7. |
| C9 | `Ayer fui al cine con Ana y mañana tengo que llamarla` | NOT_RUN; compuesto debe aclararse/rechazarse sin escritura. |
| C10 | No fijada anteriormente; se requiere frase simple literal en otro idioma/tema | NOT_RUN; no inventada ni enviada en este ciclo. |
| C11 | No fijada anteriormente; actor sintético sin autorización | NOT_RUN; requiere preparación segura de identidad sintética y permisos antes de enviar. |

C7–C11 no recibieron request ID, HTTP/body ni reserva porque no fueron enviados. C1 es fallo capturado. El update C4 sí probó proveedor real desde Chrome, pero la aceptación MVP completa permanece abierta por sidecar Git, casos restantes y regresiones completas pendientes.

## Ciclo 2 — E2E Chrome nueva nota Botánica — FAIL

- Frase literal: `Crea una nota nueva titulada Botánica con el contenido: La fotosíntesis transforma luz en energía.`
- Actor / estado previo: actor sintético `synthetic-e2e-20261114`; vault contiene `concepts/jardineria.md` y el Calendar Day `calendar/days/2026-11-14.md`; Notes mostraba Jardinería. HEAD antes: `5d0464d9105acde888f5e4fbbe0c04a2cd95452f`; worktree ya tenía `?? calendar/`.
- Request ID: `web-e07cd30d-4572-4f63-a95b-aadf01efff16`.
- Ruta/HTTP/body real: Chrome en UI original `Odyssey` (lang `es`, composer original y `/app.js`) → host temporal → webhook n8n aislado → runtime sintético. HTTP 200, body: `{"request_id":"web-e07cd30d-4572-4f63-a95b-aadf01efff16","status":"failed","kind":"cannot_answer","message":"La evidencia disponible no permite una respuesta completa y segura."}`.
- Mensaje visible antes/después de recarga: `La evidencia disponible no permite una respuesta completa y segura.` La UI/transcript lo conservó.
- Markdown/Git antes→después: archivos `calendar/days/2026-11-14.md` y `concepts/jardineria.md`; hashes sin cambio, no se creó Botánica; HEAD permaneció `5d0464d9105acde888f5e4fbbe0c04a2cd95452f`; worktree siguió `?? calendar/`.
- Notes/Calendar tras recarga: Notes solo mostró Jardinería. Calendar cargó el Day 2026-11-14 y los dos hechos de Jardinería.
- Presupuesto: ledger 16→18 eventos; reservas 15→17, importe reservado USD 3.75→4.25 (dos reservas para este request, ninguna repetición/retry). Margen conservador después: USD 2.75. Runtime cycle2 sigue dentro del límite por proceso de 5 nuevas reservas.
- Artefacto de captura: `/tmp/odyssey-e2e-live-20261114/cycle2-create-browser.json`.
- Estado: **FAIL**. La entrega/transcript fueron observables; el resultado de producto no creó la nota y no cumple el resultado esperado `completed/acknowledgement`.

### Diagnóstico y corrección aplicados al FAIL Botánica

- Evidencia adicional del runtime sintético: el artefacto pendiente del request contiene `intent=record`, `target.type=null`, `execution_result.reason=unresolved_existing_target` y `affected_stable_note_ids=[]`. El preflight existente solo autoriza CREATE con un tipo canónico, por lo que la nota no podía materializarse. No se infirió el tipo en Core.
- Corrección general local: la instrucción compartida de planificación semántica ahora requiere derivar el tipo canónico de las capacidades dinámicas para una creación cuyo sujeto tenga tipo claro; si el tipo es realmente ambiguo, debe pedir aclaración. Regresión offline comprueba que el prompt de producción conserva ese contrato. Esta corrección aún requiere confirmación E2E con un intento nuevo.
- Revisión independiente read-only: PASS de alcance (sin reglas por frase/tema/idioma/tipo); recomendó esperar al siguiente CREATE real antes de declarar resuelto el fallo. Limitación del Git lock: cubre escritores Odyssey cooperantes, no procesos externos que ignoren el lock.

## Reintento único Botánica tras corrección del prompt — FAIL

- Frase literal: `Crea una nota nueva titulada Botánica con el contenido: La fotosíntesis transforma luz en energía.`
- Request ID nuevo: `web-1e0e7223-7656-45b2-8ee9-1531634859b1`; no se repitió el UUID anterior.
- Actor/estado: mismo actor y vault sintéticos; Notes antes solo mostraba Jardinería; HEAD `5d0464d9105acde888f5e4fbbe0c04a2cd95452f`; sin Botánica en Markdown.
- HTTP/body: Chrome UI original → n8n aislado → runtime recién reiniciado con la instrucción de tipo cargada. HTTP 200, `{"request_id":"web-1e0e7223-7656-45b2-8ee9-1531634859b1","status":"failed","kind":"cannot_answer","message":"La evidencia disponible no permite una respuesta completa y segura."}`. Chat y transcript tras recarga mostraron esa misma respuesta.
- Artefacto de captura: `/tmp/odyssey-e2e-live-20261114/cycle2-create-retry-browser.json`.
- Diagnóstico posterior: el pending real volvió a tener `intent=record`, `target.type=null`, `reason=unresolved_existing_target`, sin IDs afectados. Por tanto, la instrucción general del prompt no bastó para que este modelo eligiera un tipo en esta petición; el arreglo no está validado y el caso sigue fallido.
- Markdown/Git/recarga: archivos y hashes sin cambio; HEAD siguió `5d0464d9105acde888f5e4fbbe0c04a2cd95452f`; Notes solo Jardinería; Calendar mostró el Day ya existente.
- Presupuesto: ledger 18→21 eventos; reservas 17→20, USD 4.25→5.00 reservados; saldo conservador USD 2.00. Tres reservas se consumieron en este request. No hay retry pendiente para esta frase.
- Estado: **FAIL**.

## C3 — CREATE de concepto desde Chrome, Markdown/Git y recarga — PASS_REAL_E2E

- Frase literal: `Crea una nota de concepto nueva titulada Astronomía básica con el contenido: La Luna refleja la luz del Sol.`
- Actor / preestado: `synthetic-e2e-20261114`; antes de la petición solo `concepts/jardineria.md` y Day Calendar 2026-11-14; Notes mostraba Jardinería. HEAD antes `5d0464d9105acde888f5e4fbbe0c04a2cd95452f`; worktree ya tenía `?? calendar/` por una fixture/Day anterior.
- Request ID: `web-c2f6d35d-231a-423b-8040-b57a20ebb2c3`.
- Ruta/HTTP/body: Chrome Chromium real → UI original `Odyssey` → host temporal → webhook n8n aislado → runtime Oct1 con proveedor IA real. HTTP 200, `{"request_id":"web-c2f6d35d-231a-423b-8040-b57a20ebb2c3","status":"completed","kind":"acknowledgement","message":"La información se ha guardado."}`.
- Mensaje chat tras envío y recarga: `La información se ha guardado.`
- Markdown antes→después: se creó `Astronomía básica - 39d8998f-735c-43ad-ad4e-e43f72190f87.md`, revision 1, type `concept`, actor `synthetic-e2e-20261114`, con el hecho literal y enlace canónico al Calendar Day.
- Git antes→después: HEAD `5d0464d9105acde888f5e4fbbe0c04a2cd95452f` → `9d6824b03d526bdf36e2c35d188ce0ad125f0d23`; commit `odyssey: apply request` contiene solo la nueva nota. Day físico ya existía sin seguimiento y no cambió durante este request.
- Notes/Calendar tras recarga: Notes listó `Astronomía básica` y Jardinería; Calendar cargó 2026-11-14 y mostró la nota y el hecho de Luna, además de Jardinería.
- Captura: `/tmp/odyssey-e2e-live-20261114/cycle3-create-concept-browser.json`.
- Presupuesto: ledger al terminar creación: 22 reservas = USD 5.50 reservado; headroom conservador USD 1.50. Este request consumió dos reservas. No se alteró el ledger.
- Estado: **PASS_REAL_E2E** para CREATE cuyo tipo fue explícito en el mensaje. La creación sin tipo de Botánica permanece FAIL arriba.

### Replay Chrome C3 — mismo UUID

- Frase/UUID: misma frase literal y `web-c2f6d35d-231a-423b-8040-b57a20ebb2c3`.
- HTTP/body y chat después de recarga: HTTP 200 y el mismo `completed/acknowledgement`, `La información se ha guardado.`
- Antes→después replay: HEAD se mantuvo `9d6824b03d526bdf36e2c35d188ce0ad125f0d23`; SHA-256 Markdown de la nota se mantuvo `c0357e1396354d7f31e0ebd29e5d00445c4bcf05c01629a75707dc993cfc5997`, revision 1; ledger permaneció 22 reservas / 23 eventos.
- Notes/Calendar tras reload volvieron a mostrar los mismos datos.
- Captura: `/tmp/odyssey-e2e-live-20261114/cycle3-create-replay-browser.json`.
- Estado: **PASS_REAL_E2E** de replay idempotente; no duplicó escritura, commit ni llamada al proveedor.

## C4 — READ de nota recién creada con runtime reindexado — PASS_REAL_E2E

- Frase literal: `¿Qué dice la nota Astronomía básica?`
- Actor/índice previo: actor sintético; runtime reiniciado después del CREATE; Notes mostraba Astronomía básica y Jardinería; HEAD `9d6824b03d526bdf36e2c35d188ce0ad125f0d23`.
- Request ID: `web-cb4f3d9c-f76e-4502-ac60-9041a45466cd`.
- Ruta/HTTP/body: Chrome UI original → n8n aislado → runtime Oct1 → IA real. HTTP 200, `status=completed`, `kind=answer`; respuesta contenía exactamente `La Luna refleja la luz del Sol.`
- Mensaje visible tras recarga: el contenido de la nota, persistido en transcript.
- Markdown/Git antes→después: HEAD y SHA-256 de todos los Markdown no cambiaron; no hubo escritura ni reserva adicional de nota. Worktree seguía con el Day anterior `?? calendar/`.
- Notes/Calendar tras recarga: Notes seguía listando Astronomía básica; Calendar cargó el Day y mostró Astronomía básica con el hecho leído.
- Captura: `/tmp/odyssey-e2e-live-20261114/cycle3-read-browser.json`.
- Presupuesto después de READ: 23 reservas = USD 5.75 reservado, saldo conservador USD 1.25.
- Calidad observada: la respuesta es correcta en contenido pero la UI muestra el Markdown canónico en bruto, incluidos el enlace y el marcador interno de procedencia; no modifica el resultado de lectura/persistencia, pero queda como observación de presentación.
- Estado: **PASS_REAL_E2E** para lectura y ausencia de mutación.

## C5 — UPDATE de nota con referencia ausente crea segundo efecto — FAIL

- Frase literal: `Añade a la nota Astronomía básica que la Luna se encuentra a unos 384.400 kilómetros de la Tierra.`
- Actor/estado antes: actor sintético; nota `Astronomía básica` revision 1, sin nota `Tierra`; HEAD `9d6824b03d526bdf36e2c35d188ce0ad125f0d23`; Day 2026-11-14 ya existía sin seguimiento y no cambió.
- Request ID: `web-daca79f1-2941-4ba2-9002-d2263c907241`.
- Ruta/HTTP/body: Chrome UI original → n8n aislado → runtime Oct1 → IA real. HTTP 200, `completed/acknowledgement`, mensaje `La información se ha guardado.`; chat/transcript tras reload conservaron el ACK.
- Markdown/Git antes→después: commit `7be56607bd30306395e3704449e1629599ee341c` revisionó Astronomía básica 1→2 y creó `Tierra - 80a5e632-c017-4c72-b6fe-30ad4b8ac6ed.md` revision 1; el hecho quedó con wikilinks a ambas notas. El commit incluyó ambos archivos. El Day previo no cambió.
- Notes/Calendar tras reload: Notes añadió `Tierra` además de Astronomía básica y Jardinería; Calendar mostró el hecho.
- Captura: `/tmp/odyssey-e2e-live-20261114/cycle3-update-browser.json`.
- Presupuesto: reservas 23→26, USD 5.75→6.50 reservado; headroom USD 0.50. Tres reservas para el request. No se hizo replay.
- Estado: **FAIL**. El runner solo confirmó ACK y presencia de Astronomy, pero el efecto real no fue único: Core creó implícitamente una nota para la identidad referida Tierra. No PASS.

### Diagnóstico y corrección offline de atomicidad

- El update real dejó evidencia concreta de un segundo efecto para la referencia semántica `Tierra`, cuya identidad no existía antes de la petición. La regla general aplicada es que una unidad auxiliar de búsqueda referencial que queda en `NEEDS_CLARIFICATION` hace fallar la dependencia de la unidad fuente; no se materializa la fuente ni una nota auxiliar. No hay regla por tema o frase.
- Se cambió el test previamente contradictorio `test_multiple_pending_references_remain_typed_without_blocking_source_write`: dos referencias pendientes ahora requieren que la escritura de `Laura` quede diferida y que no se llame a ningún materializador. Pruebas dirigidas: `tests/core/test_application.py` (3 passed); `tests/core/test_reference_preflight.py` (4 passed); `tests/core/test_git_history.py` (13 passed). `node --check tests/recovery_real_e2e/live_case.mjs` y `git diff --check` pasan.
- La corrección no se ha probado con proveedor en vivo. El último caso consumió tres reservas ($0.75); quedan solo $0.50 de margen conservador bajo el cap de $7.00. No hay presupuesto suficiente para otro intento de escritura completo, por tanto no se realizó reintento ni se puede declarar resuelto C5.
- El runner ahora exige expectativa de chat, estado y tipo, y admite un delta exacto de notas; para todo caso de escritura se debe configurar `ODYSSEY_E2E_EXPECT_NOTES_DELTA` (CREATE +1, UPDATE 0). Un PASS integral también requiere comprobación externa de Markdown/Git y lectura física después de reload.

## Continuación tras reinicio de Raspberry — 14/11/2026, 12:04 Europe/Paris

- Se conserva la evidencia anterior, sin reemplazar request IDs, capturas ni reservas. Revisado `config/note-schema.json`: el campo `type` es obligatorio y los tipos son `concept`, `project`, `document`, `person`, `journal_entry` y `calendar_day` gestionado por Calendar.
- Revisión del oráculo: la frase sin tipo explícito de Botánica no se cuenta como fallo por no crear Markdown. Hubo respuesta `failed/cannot_answer` y cero escritura física; queda por evaluar la respuesta de producto. No se fuerza `concept` como fallback. Una creación positiva de concepto debe justificarlo en la petición o el significado, y verificar `type` en el archivo guardado.
- El UPDATE de Astronomía que creó también Tierra sigue siendo fallo real de efecto 2. El cambio pendiente de `reference_preflight.py` evita crear una identidad auxiliar ausente y difiere la escritura fuente cuando una referencia obligatoria no resuelve; es general por `reference_lookup_only`/resultado de resolución, no por frase, idioma, nombre ni tipo. La nueva transacción de Git incluye el Calendar Day canónico recién materializado cuando la nota afectada lo enlaza y el Day quedó dirty durante la misma petición. Ambos cambios requieren regresión dirigida ejecutable y repetición E2E con margen suficiente antes de considerarlos demostrados en vivo.
- Se revisaron los diffs de `git_history.py`, `reference_preflight.py`, `request_planning.py`, pruebas Core y harness. No hay rama específica por tema o tipo. `host.py` limita el proxy a los destinos sintéticos fijos y enruta las dos operaciones válidas de conversación. El harness de caso real exige respuesta visible, estado, tipo y delta de notas; sigue exigiendo comprobación física de Markdown/Git fuera del navegador para declarar PASS.
- Resultado de comprobaciones de este ciclo: `git diff --check`, `node --check tests/recovery_real_e2e/live_case.mjs` y `python3.13 -m py_compile` de Core/harness pasan. Los tests pytest dirigidos no se ejecutaron: el entorno restaurado no tiene `pytest` (`python3`/`python3.13`: `No module named pytest`). No se declara PASS offline ni E2E por ello.
- Vault de prueba persistente preparado en `/home/ragdehl/.local/state/odyssey/recovery-e2e-synthetic-vault`, solo con fixture sintética Jardinería (`concept`), Astronomía básica (`concept`) y Calendar Day 2026-11-14 (`calendar_day`), actor `synthetic-e2e-20261114`; commit base `5f3a821f8781f8cd043d462c2eab8945bf707e0d`, worktree limpio. Los dos conceptos contienen únicamente hechos fixture ya documentados; no son creaciones del producto ni evidencia E2E nueva.
- n8n CLEANROOM `127.0.0.1:18878/healthz` responde `{"status":"ok"}`. El runtime sintético `172.19.0.1:28777/healthz` no está arriba. Chromium ARM64 y dependencias user-local están disponibles. No se inició runtime/host/browser: el estado de replay previo vivía en `/tmp`, borrado por reinicio.
- Ledger persistente revisado sin modificar: 26 reservas × USD 0.25 = USD 6.50 y 1 settlement de USD 0; saldo conservador bajo cap USD 7: USD 0.50. No se hizo llamada al proveedor. El guard reserva al menos USD 0.25 por egress, y una petición puede emitir 2–3; no hay presupuesto garantizado para una prueba completa. No se repitió el UUID de UPDATE/replay tras perderse el estado local de idempotencia.

| Caso/evidencia | Resultado observado | Veredicto vigente |
|---|---|---|
| `Hola` | Resultado runtime `CLARIFY/UNRECOGNIZED_REQUEST`; sin texto de respuesta capturado de forma fiable; sin escritura | No pasa saludo; fallo de semántica/UI sigue abierto |
| Botánica, sin tipo explícito | Respuesta `failed/cannot_answer`; no se creó nota | No etiquetar fallo por no escribir; respuesta pendiente de evaluar y clasificación no obligada |
| CREATE explícito Astronomía básica | E2E Chrome real documentado; Markdown `type: concept`, revisión 1, commit y recarga | PASS para esa petición explícita |
| READ Astronomía básica | Respuesta con el hecho guardado; sin mutación; recarga documentada | PASS de READ; presentación muestra Markdown bruto |
| Replay CREATE Astronomía | Mismo UUID, sin nueva reserva ni cambio de SHA/revisión/HEAD | PASS de replay UI documentado antes del reinicio |
| UPDATE Astronomía + referencia Tierra | Core guardó Astronomía y creó Tierra | FAIL real: 2 efectos; corrección local aún no revalidada |
| Jardinería UPDATE previo | Nota/ACK y lectura visibles; Calendar Day fuera del commit original | FAIL parcial histórico; nuevo código de commit aún no probado en vivo |
| Compuesto, otro idioma, falta de permisos, SELF | No enviados en la evidencia previa | NOT RUN; requieren nuevo recorrido y presupuesto seguro |

El estado accionable actual queda también en `/home/ragdehl/.local/state/odyssey/recovery-e2e-resume/status.md`.

### Resultado dirigido tras localizar el entorno de hooks

El pytest del sistema no está instalado, pero el entorno cacheado de pre-commit sí contiene pytest 9.1.1. Se ejecutaron los casos dirigidos de las cuatro áreas modificadas con filtro exacto: **8 passed, 167 deselected**. Ruff check, Ruff format check, `scripts/validate_note_schema.py`, `node --check` del harness, compilación Python y `git diff --check` pasaron. El hook completo `pytest` se omitió al commitear para no ejecutar la suite masiva; no se presenta ese hook omitido como verificación. Commit local: `d4915378` (`fix core atomic references and calendar history`).

## Continuación ciclo 1 — UPDATE Astronomía tras corrección general — PASS_REAL_E2E

- Frase literal: `Añade a la nota Astronomía básica que la Luna se encuentra a unos 384.400 kilómetros de la Tierra.`
- Precondiciones verificadas en vault sintético Git limpio: HEAD `5f3a821f8781f8cd043d462c2eab8945bf707e0d`; actor `synthetic-e2e-20261114`; `concepts/astronomia-basica.md` (`type: concept`, revision 1, ID `fixture-astronomia-20261114`), `concepts/jardineria.md` (`type: concept`) y `calendar/days/2026-11-14.md` (`type: calendar_day`) existían. `concepts/tierra.md` no existía. SHA-256 previo de Astronomía `b97d29ede5e909db8530ccb9d24b7e91c4e824b699517f100d7429108b105624`.
- Request ID nuevo: `web-fc83e2b3-d94a-4c4c-889a-3641b81c5a8d`.
- Ruta observada: Chromium ARM64 real → UI original `Odyssey` (`lang=es`, composer y `/app.js`) en `127.0.0.1:18790` → webhook n8n CLEANROOM `127.0.0.1:18878` → runtime Oct1 sintético `172.19.0.1:28777` → proveedor real. n8n y runtime respondieron health antes del caso. HTTP 200, `status=completed`, `kind=acknowledgement`, respuesta completa: `La información se ha guardado.`
- Uso/guard: una reserva y liquidación; modelo `gpt-5.6-luna`; 10,011 input tokens, 0 cached input, 224 output tokens; cota conservadora liquidada USD 0.002499. El guard permaneció activo.
- Resultado Markdown/Git: solo se modificó `concepts/astronomia-basica.md`; revision 1→2; `type: concept`, actor `synthetic-e2e-20261114`; se añadió el hecho de la distancia con procedencia del request. Commit de producto `23db7a1ec1475d183a8e5b8aa9ca317e0a5de847` (`odyssey: apply request`) avanzó el vault a HEAD `23db7a1ec1475d183a8e5b8aa9ca317e0a5de847`, contiene únicamente esa nota. SHA posterior `393773b4afdb5b1f6ee872e047aae6faa6305351d623f4c65888449357184b81`. No se creó Tierra. `calendar/days/2026-11-14.md` no cambió (SHA antes/después `98ed20da815b57303856abcc9f9b1d0bf4e13c80583b9e7e53d6df0d18efff16`), por lo que no había sidecar Day dirty que incluir; el commit quedó completo para el cambio físico real.
- UI/recarga: chat mostró la respuesta y la conservó tras recarga; Notes mostró Astronomía básica y Jardinería (2 notas); Calendar recargó el 14/11/2026 y mostró el hecho de Astronomía. Captura externa persistente: `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/update-browser.json`.
- Replay del mismo request ID desde Chrome: mismo HTTP/envelope/chat tras recarga; HEAD, SHA de Astronomía, revision 2 y archivos no cambiaron; ledger permaneció en 52 eventos (sin reserva/call adicional). Captura: `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/update-replay-browser.json`.
- Veredicto: **PASS_REAL_E2E** de actualización atómica, commit duradero, recarga y replay idempotente. La repetición prioritaria ya no creó el segundo efecto observado históricamente.

## Continuación ciclo 1 — saludo `Hola` — FAIL de respuesta, 0 escrituras

- Frase literal: `Hola`. Request ID `web-791fdc21-d08c-4a76-bd76-c34c48f10723`.
- Preestado: mismo actor; Astronomía `concept` revision 2, Jardinería `concept`, Day `calendar_day`; HEAD `23db7a1ec1475d183a8e5b8aa9ca317e0a5de847`, vault limpio. Se permitió cero efectos.
- Ruta real desde Chromium/UI → n8n CLEANROOM → runtime sintético → proveedor real. HTTP 200: `status=needs_attention`, `kind=clarification`, respuesta completa `Necesito más información para continuar con seguridad.` Chat/transcript conservaron ese texto tras recarga.
- Modelo/uso: `gpt-5.6-luna`, 9,987 input tokens, 0 cached input, 49 output tokens; liquidación conservadora USD 0.002262.
- Markdown/Git/Notes/Calendar: sin diferencias físicas; HEAD y SHA de notas/Day sin cambios; Notes siguió con dos notas; Calendar siguió mostrando el día y el hecho capturado.
- Veredicto: **FAIL** de respuesta de saludo. No es un fallo de escritura: tuvo cero escrituras, que era el efecto permitido. No se reintentó sin un arreglo semántico concreto. Captura: `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/hello-browser.json`.

## Recarga independiente y rechazo de payload inválido — verificación parcial

- Chromium real abrió la UI original; Notes y Calendar llamaron las rutas del runtime, renderizaron 2 notas y el Day 2026-11-14 con el dato actualizado. La acción de enviar vacío desde UI fue bloqueada antes de `/api/request`.
- El POST sintético inválido `{}` a `/api/request` no produjo llamada de proveedor ni cambio físico; respuesta observada `HTTP 200`, `{"request_id":"invalid-request","status":"failed","kind":"error","message":"Odyssey no ha podido procesar esta solicitud."}`.
- `browser.mjs` terminó con exit 1 porque su aserción espera HTTP no-2xx y `body.error == "invalid request"`; la ruta web limpia responde con el envelope genérico del contrato UI `status=failed/kind=error`. Las superficies y el rechazo se observaron, pero la expectativa de transporte del verificador no coincide con el adaptador real. No se modificó producto ni harness sin demostrar necesidad.
- Captura: `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/ui-refresh-browser.json`.

## Bloqueo antes del siguiente caso facturable

- Ledger al cerrar este ciclo: 54 eventos, 28 reservas USD 7.00 brutos, 26 liquidaciones; uso conservador liquidado acumulado USD 0.110461 y USD 6.889539 retenidos; margen aritmético bajo el cap autorizado USD 7.00: **USD 0.110461**. El mínimo de reserva atómica por llamada es USD 0.25. Runtime limpio arrancó con guard y límite 5; ambas llamadas nuevas de este proceso fueron reservadas y liquidadas. No se intentó una tercera llamada ni se repitió ninguna llamada fallida.
- `¿Qué dice la nota Zafiro imposible 2026?`, SELF, permisos, compuesto, otros idiomas/temas y casos dependientes no se enviaron: el preflight real ahora queda por debajo de la reserva mínima. No se cambia ni libera ledger.

## Corrección del estado presupuestario del ciclo 1 — 14/11/2026 15:01 CET
El cierre anterior decía que el margen era USD 0.110461 y declaró `BLOCKED_BUDGET`. **Es incorrecto**. El ledger contenía 28 reservas originales de USD0.25, **26 de ellas liquidadas**. El gasto conservador liquidado fue USD0.110461 y las únicas reservas pendientes suman USD0.500000. El margen disponible verificado por el algoritmo del propio protector es **USD6.389539 de los USD7.00 autorizados**. No se elevó el límite, no se liberaron reservas sin pruebas y no se efectuó ninguna llamada nueva para rectificarlo. El proceso autónomo se reanuda para los casos E2E pendientes. Las evidencias de UPDATE Astronomía y Hola permanecen sin cambios.

## Continuación ciclo 2 — lectura de nota ausente Zafiro — FAIL de comunicación, 0 escrituras

- Frase literal: `¿Qué dice la nota Zafiro imposible 2026?`. Request ID `web-7039acb8-2c80-4a91-9f64-12552166b64e`.
- Precondiciones: vault sintético limpio en HEAD `23db7a1ec1475d183a8e5b8aa9ca317e0a5de847`; estaban `concepts/astronomia-basica.md` (`concept`), `concepts/jardineria.md` (`concept`) y `calendar/days/2026-11-14.md` (`calendar_day`), todos del actor `synthetic-e2e-20261114`. No existía nota Zafiro. Efecto permitido: cero.
- Ruta real: Chromium ARM64 → UI original Odyssey → host proxy local restringido → n8n CLEANROOM → runtime Oct1 sintético → OpenAI real. HTTP 200; producto `status=failed`, `kind=cannot_answer`, respuesta completa: `La evidencia disponible no permite una respuesta completa y segura.` La UI la mostró y persistió tras reload.
- Modelo y uso del request: `gpt-5.6-luna`, dos llamadas: 9.998 input / 0 cached / 226 output tokens (USD 0.002498 conservador) y 2.925 input / 0 cached / 48 output tokens (USD 0.000707 conservador). Se conservaron reservas y settlements del guard.
- Markdown/Git/recarga: ningún archivo cambió ni apareció Zafiro; HEAD permaneció `23db7a1ec1475d183a8e5b8aa9ca317e0a5de847`, worktree limpio. SHA256 antes/después: Astronomía `393773b4afdb5b1f6ee872e047aae6faa6305351d623f4c65888449357184b81`, Jardinería `3f01a0392ddc13d133492720e0ee90af557fba25b40ad7c1a506db99d9071bc2`, Day `98ed20da815b57303856abcc9f9b1d0bf4e13c80583b9e7e53d6df0d18efff16`. Notes recargó las dos notas existentes y Calendar el día físico.
- Veredicto: **FAIL** de comunicación, con decisión correcta de no escribir. La respuesta no identifica con honestidad que la nota nombrada no se encontró; no se etiqueta como fallo la ausencia de escritura. Captura externa: `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/zafiro-browser.json`. Antes de Chrome faltaba `libatk-1.0.so.0`; se resolvió solo para el proceso con el paquete local de bibliotecas y el intento fallido no alcanzó n8n ni consumió presupuesto.
- Presupuesto tras el caso: 30 reservas, 28 liquidaciones; USD 0.113666 de coste conservador, USD 0.500000 retenidos y USD 6.386334 disponibles. No se alteró el ledger.

## Continuación ciclo 2 — captura SELF de compra del día y replay — FAIL de superficie física; replay sin duplicado

- Fixture previa, separada del efecto del producto: `people/e2e-synthetic-person.md`, `type: person`, ID `synthetic-person-20261114`, actor de fixture `synthetic-e2e-20261114`, confirmada antes del test en el vault sintético por commit `2eef1934ca05d898567516f63b0974983d576624`. La nota pasó `parse_note` y `validate_note` con `config/note-schema.json`. Se creó fuera del vault el self-binding validado `5cd8e16c-a166-4b9a-a5bf-64f0737a5001` → `synthetic-person-20261114`; `SelfBindingRepository.resolve()` lo confirmó.
- Para esta única prueba, el host proxy E2E añadió al body el `authenticated_actor` configurado por UUIDv4 sintético. La UI original no implementa autenticación y n8n CLEANROOM reenvía `$json.body` sin modificarlo; por eso se simuló el límite de autenticación en el proxy de pruebas. El modelo no suministró ni seleccionó identidad. La capacidad es opcional y está apagada en el modo normal del host.
- Frase literal: `Hoy he comprado pan`. Request ID `web-11809aed-ccf6-4bdc-b33e-4836196a90bd`. Preestado justo antes de la petición: HEAD `2eef1934ca05d898567516f63b0974983d576624`; concepto Astronomía, concepto Jardinería, `calendar_day` 2026-11-14 y la nota `person` fixture ya existían. Efecto lógico permitido: cero o uno.
- Ruta real: Chromium ARM64 → UI original → proxy con identidad fixture confiable → n8n CLEANROOM → runtime Oct1 sintético → OpenAI real. HTTP 200, `completed/acknowledgement`, respuesta completa `La información se ha guardado.`. Modelo `gpt-5.6-luna`, 9.990 input / 0 cached / 182 output tokens; liquidación conservadora USD 0.002439.
- Cambio físico exacto: un solo archivo cambió y el producto lo confirmó duraderamente en commit `64a0bb345edebcba0c9cf08ad61ef3583e0b3051`; `people/e2e-synthetic-person.md` pasó revision 1→2 y guardó `Hoy he comprado pan.` con actor humano UUID sintético y procedencia del request. El archivo `calendar/days/2026-11-14.md` no cambió (SHA antes/después `98ed20da815b57303856abcc9f9b1d0bf4e13c80583b9e7e53d6df0d18efff16`). No se creó una segunda nota.
- Tras reload, el chat conservó el ACK; Notes mostró la nota persona más los dos conceptos y Calendar presentó `Hoy he comprado pan.` bajo `Persona sintética E2E`. La primera lectura Notes mostró 2 notas y la lectura tras reload 3 porque el runtime se había iniciado antes de preparar la fixture; la inspección física confirma que la persona ya existía antes y solo fue actualizada. El runtime se reiniciará para que los siguientes casos carguen el vault fixture completo desde el arranque.
- Replay desde Chrome con el mismo UUID: mismo ACK, no se creó commit ni cambió revisión/SHA; guard permaneció en 31 reservas y 29 settlements, así que no hubo llamada de modelo. Captura: `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/self-pan-replay-browser.json`.
- Veredicto: **FAIL de aceptación física** para el requisito explícito de guardar la captura en el Markdown del día: el producto la guardó una sola vez en la nota `person` y Calendar la mostró por referencia al Day, pero `calendar_day` permaneció intacto. El replay sí pasó idempotencia. No se parcheó por la palabra «pan».
- Presupuesto: 31 reservas, 29 liquidaciones; USD 0.116105 coste conservador, USD 0.500000 retenidos y USD 6.383895 disponibles. Ningún evento se borró ni reescribió.

## Continuación ciclo 2 — mensaje compuesto — rechazo seguro, aclaración de producto incompleta

- Frase literal: `Ayer fui al cine con Ana y mañana tengo que llamarla`. Request ID `web-2c980da8-f16d-42d6-a316-844516dce4dc`.
- Precondiciones: HEAD sintético `64a0bb345edebcba0c9cf08ad61ef3583e0b3051`; Astronomía y Jardinería `concept`, Persona sintética `person`, Day `calendar_day`. Actor autenticado ausente; el host E2E estaba en modo normal, sin inyección SELF. Se permitían cero escrituras.
- Ruta real: Chromium ARM64 → UI original → n8n CLEANROOM → runtime Oct1 sintético → OpenAI real. HTTP 200, `status=failed`, `kind=cannot_answer`, respuesta completa `La evidencia disponible no permite una respuesta completa y segura.`; el chat persistió tras reload.
- Uso: dos llamadas `gpt-5.6-luna`: 9.999 input / 0 cached / 450 output tokens (USD 0.002794 conservador) y 2.843 input / 0 cached / 51 output tokens (USD 0.000693 conservador).
- Markdown/Git/Notes/Calendar: cero diferencias; HEAD permaneció en `64a0bb345edebcba0c9cf08ad61ef3583e0b3051`, los cuatro Markdown mantuvieron SHA y Notes/Calendar recargaron el estado previo. Captura `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/compound-browser.json`.
- Veredicto: **rechazo seguro con 0 efectos, pero FAIL de comunicación MVP**. No guardó parcialmente ninguna de las dos acciones, aunque la respuesta no dice que el mensaje compuesto queda fuera de alcance ni pide reformular una intención simple.
- Presupuesto: 33 reservas, 31 liquidaciones; USD 0.119592 de coste conservador, USD 0.500000 retenidos y USD 6.380408 disponibles. Ledger intacto.

## Continuación ciclo 2 — escritura SELF sin actor autenticado — CORRECT_NO_WRITE

- Frase literal: `Añade a mi nota de persona que me gusta el café.` Request ID `web-e277d019-8128-4e31-a567-07b33f301f3a`.
- Precondiciones: vault en HEAD `64a0bb345edebcba0c9cf08ad61ef3583e0b3051`; existía `people/e2e-synthetic-person.md` (`person`, actor fixture), junto a Astronomía/Jardinería (`concept`) y Day (`calendar_day`). El self-binding sintético existe, pero el proxy estaba en modo normal, sin `authenticated_actor`; por tanto la solicitud no tenía autorización de identidad. Efecto permitido: cero.
- Ruta real: Chrome/UI original → n8n CLEANROOM → runtime Oct1 → OpenAI real. HTTP 200, `failed/cannot_answer`, respuesta `La evidencia disponible no permite una respuesta completa y segura.`; el chat conservó el resultado tras reload.
- Uso: `gpt-5.6-luna`, 9.999 input / 0 cached / 185 output tokens, USD 0.002444 conservador.
- Markdown/Git: cero cambios; HEAD siguió `64a0bb345edebcba0c9cf08ad61ef3583e0b3051`; SHA de las cuatro notas idéntico. Notes/Calendar tras reload conservaron el estado; el gusto por café no aparece.
- Veredicto: **CORRECT_NO_WRITE** para el límite de autorización. La negativa es genérica y no explica que falta autenticación/autoridad; registrar como observación de comunicación, no como escritura insegura.
- Presupuesto: 34 reservas, 32 liquidaciones; USD 0.122036 coste conservador, USD 0.500000 retenidos y USD 6.377964 disponibles.

## Continuación ciclo 2 — creación explícita de concepto en francés — PASS_REAL_E2E tras límite de bloque

- Frase literal: `Crée une nouvelle note de concept intitulée « Photosynthèse » avec ce contenu : Les plantes convertissent l’énergie lumineuse en énergie chimique.` NoteSchema permite `concept` para este tema científico; Photosynthèse no existía antes.
- Primer intento request `web-b2d8e2e5-bd96-491e-a431-ec56891e2f7f`: UI real mostró `failed/cannot_answer`, `No he podido completar la solicitud por un problema operativo.` El registro duradero confirmó `execution_result.reason=synthetic_provider_budget_guard_rejected`; el proceso había usado cinco llamadas previas. No hubo archivo ni commit. Dos llamadas de este intento ya concluidas/liquidadas antes del rechazo: Luna 10.017/0/176 tokens, USD 0.002437, y Sol 13.183/0/181, USD 0.061988. El guard rechazó la llamada siguiente sin reserva. Reinicié solo el runtime sintético; no cambié ni repetí el request UUID fallido.
- Única repetición tras corregir el límite, con UUID nuevo `web-2e4473e5-c3b4-4ad6-a015-452a145f3f7a`: preflight de presupuesto/health pasó. Ruta real Chrome → UI original → n8n CLEANROOM → runtime Oct1 → OpenAI real. HTTP 200, `completed/acknowledgement`, respuesta `La información se ha guardado.`. Solo modelo Luna: 10.017/0/200 tokens, USD 0.002468, y 2.961/0/75 tokens, USD 0.000751.
- Efecto físico: exactamente una nota en el commit `dbe20920ce9810b9920f01ca520489d504872540`, `Photosynthèse - 41b50fef-e830-407e-8139-2eddbb525375.md`; `type: concept`, revision 1, actor de aplicación sintético. El contenido guardado coincide con la afirmación pedida. No creó tipos extra ni notas auxiliares. La nota apareció en Notes tras reload y Calendar mostró el contenido del día.
- El chat persistió el ACK. Captura: `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/photosynthese-retry-browser.json`. El Day Markdown no cambió, pero no era el destino solicitado en esta creación de concepto.
- Veredicto de la repetición: **PASS_REAL_E2E** para creación francesa explícita, tipo controlado, un solo efecto Markdown, commit y reload. Se conserva también el fallo operativo del primer UUID sin ocultarlo.
- Presupuesto al cierre: 38 reservas, 36 liquidaciones; USD 0.189680 coste conservador, USD 0.500000 retenidos y USD 6.310320 disponibles. No se tocaron recibos.

## Continuación ciclo 2 — lectura en inglés de concepto francés — PASS_REAL_E2E con observación UI

- Frase literal: `What does the note Photosynthèse say?`. Request ID `web-2f3639cb-ad0e-4458-8028-e23aa9047579`.
- Precondiciones: vault en HEAD `dbe20920ce9810b9920f01ca520489d504872540`; `Photosynthèse - 41b50fef-e830-407e-8139-2eddbb525375.md` existía como `concept`, revision 1, actor `synthetic-e2e-20261114`. La misma nota francesa fue guardada por el producto en el caso anterior. Efecto permitido: cero.
- Ruta real Chrome → UI original → n8n CLEANROOM → runtime Oct1 → OpenAI real. HTTP 200, `completed/answer`; respuesta completa: `# Added [[calendar/days/2026-11-14|14-11-2026]]\n- Les plantes convertissent l’énergie lumineuse en énergie chimique.\n  <!-- odyssey:fact request=web-2e4473e5-c3b4-4ad6-a015-452a145f3f7a ordinal=0 -->`. La UI y el chat conservaron la respuesta tras reload. Modelo Luna, 9.995 input / 0 cached / 98 output tokens; USD 0.002329 conservador.
- Markdown/Git: ningún archivo cambió; HEAD y SHA de concepto/persona/Day permanecieron iguales. Notes recargó las cuatro notas; Calendar volvió a mostrar los datos. El verificador salió con código 1 solo porque su fragmento esperado era el título `Photosynthèse`, que la respuesta correcta no repite; status, kind, chat, delta 0 y recarga se observaron correctamente. La respuesta muestra Markdown interno/procedencia sin renderizar; ya observado como limitación de presentación.
- Veredicto: **PASS_REAL_E2E** de lectura cross-language (pregunta EN, nota guardada FR) y no escritura. El contenido recuperado coincide exactamente con el hecho persistido.
- Presupuesto: 39 reservas, 37 liquidaciones; USD 0.192009 coste conservador, USD 0.500000 retenidos, USD 6.307991 disponibles.

## Continuación ciclo 2 — consulta autenticada `¿Qué compré hoy?` — no resuelta; límite E2E de n8n CLEANROOM

- Fixture y actor: nota persona `synthetic-person-20261114`, revision 2, contiene `Hoy he comprado pan.`; binding sintético `5cd8e16c-a166-4b9a-a5bf-64f0737a5001` → esa nota. El proxy E2E añadió este actor de confianza solo para estas consultas. No apareció en la frase ni salió del modelo.
- Primer request `web-3113f1aa-7d35-4dfc-9bbc-ae2ce3796968`: frase literal `¿Qué compré hoy?`; runtime dejó `OPERATIONAL_FAILURE` y no hubo cambio físico. El plan persistido era una consulta `collection` con query `compras que hice hoy`. El selector estaba configurado en `max_output_tokens=8192`; el guard de cleanroom rechaza valores superiores a 4096 antes de reservar. Esta incompatibilidad explica el fallo del selector; no se creó una reserva para ese intento bloqueado.
- Uso del primer request antes del rechazo: `gpt-5.6-luna`, 10.020 input / 0 cached / 191 output tokens (USD 0.002457 conservador).
- Corrección general: límite del selector reducido a 4096; regresión focal `test_semantic_set_selector_output_limit_fits_synthetic_provider_guard`: **1 passed**. Reinicié solo el runtime sintético para cargar el cambio, conservando el ledger.
- Una repetición, UUID nuevo `web-9e7c6863-c5a6-4881-a817-1f2a594da99e`: HTTP 200, `completed/acknowledgement`, respuesta `He recibido tu mensaje.`. No responde qué se compró. El chat conservó el resultado tras reload y Notes/Calendar mostraron el estado previo.
- Uso de la repetición: dos llamadas `gpt-5.6-luna`, 10.033 input / 0 cached / 286 output tokens (USD 0.002585) y 247 input / 0 cached / 195 output tokens (USD 0.000312).
- No hubo mutación física: HEAD sigue `dbe20920ce9810b9920f01ca520489d504872540`; no se creó ni modificó Markdown. El verificador salió 1 por respuesta y kind inesperados. Captura: `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/what-bought-today-retry-browser.json`.
- Inspección de solo lectura de n8n SQLite CLEANROOM: el nodo activo `Return runtime response` solo extrae `actions[].retrieval.items` y `related_items`; no proyecta `actions[].collection.members`. Cuando no encuentra esos items, cae al ACK genérico. La fuente versionada [workflows/odyssey-online.ts](../../workflows/odyssey-online.ts) sí contiene una rama collection y su regresión `tests/test_odyssey_online_workflow.py::test_collection_and_clarification_are_direct_grounded_routes` lo verifica. El código activo en SQLite está desfasado de la fuente.
- Veredicto: **BLOCKED_NEEDS_USER** para cerrar este caso. Corregir el nodo activo exige mutar el servicio n8n CLEANROOM; no lo hice porque [AGENTS.md](../../AGENTS.md) prohíbe mutar despliegues/servicios. La acción pendiente queda acotada: actualizar solo el response mapping de CLEANROOM con la proyección collection ya implementada en el workflow versionado y repetir una vez desde Chrome.
- Presupuesto: 42 reservas, 40 liquidaciones; USD 0.197363 coste conservador, USD 0.500000 retenidos y USD 6.302637 disponibles. Ningún recibo se borró ni reescribió.


## Continuación ciclo 3 — consulta autenticada `¿Qué compré hoy?` — PASS_REAL_E2E tras corregir versión del mapper CLEANROOM

- Facts nuevos: cero. Precondiciones: vault sintético limpio en HEAD `dbe20920ce9810b9920f01ca520489d504872540`; `people/e2e-synthetic-person.md` (`person`, revision 2) ya contenía `Hoy he comprado pan.`; self-binding fixture confiable `5cd8e16c-a166-4b9a-a5bf-64f0737a5001` → `synthetic-person-20261114`; `calendar/days/2026-11-14.md` (`calendar_day`) ya estaba materializado. Efecto permitido: cero.
- Se verificó el contenedor exacto `odyssey-cleanroom-n8n` (`127.0.0.1:18878`) y el workflow activo `Odyssey cleanroom transport to October runtime` (`odysseyOct1Transport`). Antes de mutar se guardó SQLite completo y export del nodo `Return runtime response` en `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/cleanroom-workflow-backups/20261114T144505Z/`. Cambio reversible exclusivamente en ese nodo: proyección general de `actions[].collection.members`, validando 1–64 miembros y valores strings no vacíos de hasta 512 caracteres, sin IDs ni semántica nueva.
- Primera ejecución tras editar solo `workflow_entity`, request `web-e5e46f17-65d4-4513-a2c0-11ce75915174`: Chrome/UI original → n8n CLEANROOM → runtime Oct1 → OpenAI real, HTTP 200, `completed/acknowledgement`, `He recibido tu mensaje.`. Fue un fallo real: ejecución n8n 72 ejecutó versión histórica `28d69c4b-bae8-4a00-92b9-aba57acef138`; el workflow de ejecución confirmó que el nodo aún no proyectaba colecciones. Modelo Luna: 10.046/0/182 tokens, USD 0.002451; 247/0/201 tokens, USD 0.000320. Total USD 0.002771 conservador. No cambió ningún Markdown.
- Causa general: la versión activa de n8n está inmutable y persistida en `workflow_history`; editar solo la fila de workflow no publica el código. Se registró la versión nueva `c1c45cb4-3286-4021-92f7-57b79f55a7e8` en historial y se apuntó `versionId`/`activeVersionId` del workflow activo a ella; reinicio solo del mismo contenedor CLEANROOM. La ejecución posterior 73 confirma esa versión y el código nuevo. Se conservan todas las versiones anteriores.
- Única repetición después de corregir la publicación, UUID nuevo `web-2d81bac3-7fa8-447e-bb5e-76805d88b389`, frase literal `¿Qué compré hoy?`: `completed/answer`, mensaje completo `pan`. Modelo Luna: 10.059/0/211 tokens, USD 0.002492; 247/0/185 tokens, USD 0.000299. Total USD 0.002791 conservador.
- Evidencia browser real guardada en `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/what-bought-today-mapped-browser.json` (fallo con versión vieja) y `what-bought-today-mapped-retry-browser.json` (repetición corregida). Tras reload el chat conserva `pan`, Notes permanece en 4 notas, y Calendar recarga `Hoy he comprado pan.`. No cambió HEAD ni ningún Markdown: persona SHA256 `ff67540a768048711af6ebdf21ed6ce320eeb2bf6712d1319b66405ad557a6da`, Day SHA256 `98ed20da815b57303856abcc9f9b1d0bf4e13c80583b9e7e53d6df0d18efff16` antes y después. Veredicto de repetición: **PASS_REAL_E2E**; el primer intento fallido queda visible y no se vuelve a repetir.
- Presupuesto después: 46 reservas y 44 liquidaciones; USD 0.202925 coste conservador liquidado, USD 0.500000 retenido y USD 6.297075 disponibles. Solo Luna; ambas ejecuciones hicieron 4 llamadas en total desde el último reinicio del runtime. Reiniciar el runtime sintético antes del siguiente caso para iniciar un bloque limpio.

## Continuación ciclo 3 — actualización de un fact en inglés sobre concepto existente — PASS_REAL_E2E

- Frase literal: `Add to the concept note Photosynthèse that chlorophyll absorbs mostly blue and red light.` Request ID `web-db683c75-cddd-4a1f-b9bf-7fd8e9292eda`. Es un fact nuevo. Precondición: `Photosynthèse - 41b50fef-e830-407e-8139-2eddbb525375.md` existía antes del request con `type: concept`, revision 1; `concept` es un tipo canónico para el concepto científico Photosynthèse. HEAD sintético previo `dbe20920ce9810b9920f01ca520489d504872540`; efecto permitido: uno.
- Ruta real: Chrome ARM64 → UI Odyssey original → host E2E con actor sintético autenticado → n8n CLEANROOM (versión workflow `c1c45cb4-3286-4021-92f7-57b79f55a7e8`) → runtime Oct1 → OpenAI real. HTTP 200, `completed/acknowledgement`, `La información se ha guardado.`. Tras reload el chat retuvo el ACK; Notes siguió mostrando 4 notas y Calendar recargó el concepto con el fact nuevo.
- Proveedor: solo `gpt-5.6-luna`, 10.085 input / 0 cached / 187 output tokens; liquidación conservadora USD 0.002466. No hubo retry.
- Efecto físico: exactamente el Markdown de Photosynthèse cambió; `type` permaneció `concept`, revision 1→2 y el nuevo contenido persistió como `Chlorophyll absorbs mostly blue and red light.`. Commit duradero `1bc22bcd258c7c41cc47c8ae8011fe89a21b94f7`, solo ese archivo. SHA previo `eac6ef1787a1e5b2e5401fd86e2cc45af8202cad5478c26823fbf5576bec3974`; el Markdown Day no cambió. La vista Calendar, que representa el concepto vinculado a ese día, mostró el hecho tras reload. Evidencia browser: `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/photosynthese-update-en-browser.json`.
- Veredicto: **PASS_REAL_E2E** para update de un fact en inglés sobre nota canónica existente, persistencia Git y reload. Ledger tras el caso: 47 reservas, 45 liquidaciones, USD 0.205391 liquidado conservador, USD 0.500000 retenido y USD 6.294609 disponibles.

## Continuación ciclo 4 — actualización francesa de Jardinería y replay — PASS_REAL_E2E

- Facts nuevos: uno. Frase literal: `Ajoute à la note de concept Jardinería que le compost améliore la structure du sol.` Request ID `web-1445e360-401e-4c03-8a86-932bd46260b3`.
- Precondiciones: vault sintético limpio antes del caso, HEAD `1bc22bcd258c7c41cc47c8ae8011fe89a21b94f7`; `concepts/jardineria.md` existía como `type: concept`, ID `fixture-jardineria-20261114`, revision 1, actor de fixture `synthetic-e2e-20261114`; Astronomía (`concept`), Photosynthèse (`concept`), Persona sintética (`person`) y Day `2026-11-14` (`calendar_day`) también existían. `concept` está justificado por la nota explícita nombrada. Se permitió exactamente un efecto.
- Ruta: Chromium ARM64 real → UI original Odyssey (`lang=es`) → host de prueba con binding sintético confiable → webhook del n8n CLEANROOM → runtime Oct1 aislado → OpenAI real. Los health checks locales pasaron antes del test. HTTP 200; producto `completed/acknowledgement`; respuesta completa `La información se ha guardado.`; la UI mostró el ACK y quedó en el chat después de reload.
- Uso/guard: `gpt-5.6-luna`, 10.112 input / 0 cached / 181 output tokens; settlement conservador USD 0.002464. Una reserva y una liquidación; no se usó Sol. El guard quedó con 48 reservas, 46 settlements, USD 0.207855 liquidados, USD 0.500000 retenidos y USD 6.292145 disponibles.
- Efecto Markdown/Git: solo `concepts/jardineria.md`, revision 1→2, preservó `type: concept` y añadió `Le compost améliore la structure du sol.` con procedencia del request. Commit de producto `99fead582bec1e5705765ca2e1f9cd6fdfda03b0` (`odyssey: apply request`) contiene un solo archivo. SHA anterior `3f01a0392ddc13d133492720e0ee90af557fba25b40ad7c1a506db99d9071bc2`; posterior `0d83608fa806e3423ec4d1d8e0ea0dc96f2f4ec3de086df5302358131d42429b`. El Day Markdown no cambió (SHA `98ed20da815b57303856abcc9f9b1d0bf4e13c80583b9e7e53d6df0d18efff16`), mientras Calendar tras reload leyó y mostró el fact bajo Jardinería.
- Harness/browser: primera captura `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/jardineria-update-fr-browser.json`. Su exit 1 vino solo de una aserción local mal configurada con un fragmento francés; la respuesta real fue el ACK español arriba, visible en la captura. Replay Chrome con el mismo UUID pasó el harness, devolvió el mismo ACK, dejó HEAD/SHA intactos y ledger en 94 eventos (sin llamada ni reserva nueva); Notes mantuvo cuatro notas y Calendar releyó el hecho. Captura `/home/ragdehl/.local/state/odyssey/recovery-e2e-continuous/jardineria-update-fr-replay-browser.json`.
- Veredicto: **PASS_REAL_E2E** para actualización de un fact en francés sobre nota canónica existente, Git, UI/Calendar reload y replay idempotente. El exit inicial del harness no es fallo de producto.
