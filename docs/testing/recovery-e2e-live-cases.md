# Recovery E2E live cases (2026-11-14)

Branch/commit under test: `recovery/pre-router-mvp-20261113` / `630e72cc3a4f936a473d7fa610433d7b2d7b6c3c`.

All cases use the original `odyssey_web` through Puppeteer/Chrome ARM64, the isolated n8n webhook at `127.0.0.1:18878/webhook/odyssey-transport-oct1`, and the October runtime at `172.19.0.1:28777`. Actor is `synthetic-e2e-20261114`. Vault is `/tmp/odyssey-e2e-live-20261114/vault`; it began empty, with initial empty Git commit `1b5d7cb02203b0a618f139b2bfcfae3fb28e58b7` by `Odyssey Synthetic Test <odyssey-synthetic@example.invalid>`. No DEV/PROD or personal vault was used.

Budget preflight: authorized cap USD 7.00, eight prior USD 0.25 reservations and one USD 0.00 settlement; USD 2.00 accounted, USD 5.00 remaining maximum. No receipt was removed or settled. Guard permits at most five new calls. Initial live health: n8n `GET /healthz` returned `{"status":"ok"}`; runtime `POST /notes` with `operation=capabilities` returned canonical capability data.

## Case 1 — greeting, initial browser attempt

- Literal: `Hola`
- Intended acceptance: assistant chat answer, no Markdown write.
- Precondition: zero Markdown notes; synthetic actor configured by runtime environment; clean initial Git commit above.
- Request ID, product HTTP/body, and assistant text: **not captured**. Browser automation timed out after the request while looking for a calendar day cell; the script exited before emitting its captured response record. No request/response was captured. Aggregate ledger count remained unchanged across the three cases; individual event-to-case correlation was unavailable because this attempt did not emit its captured request ID.
- Postcondition evidence: vault remained without Markdown; Git remained at baseline. Conversation result is not available in the captured state.
- Status: **INCONCLUSIVE / HARNESS CAPTURE FAILURE**. This attempt is preserved and was not replayed.

## Case 2 — create Jardinería, first and only submission

- Literal: `Crea una nota nueva titulada Jardinería con el contenido: Las plantas necesitan agua y luz.`
- Request ID: `web-57665019-b43c-4fde-8b37-a32b435444e6` (captured from the browser request body).
- Precondition: no Markdown note existed; actor `synthetic-e2e-20261114`; Git HEAD was empty baseline `1b5d7cb02203b0a618f139b2bfcfae3fb28e58b7`, worktree clean.
- Product result: HTTP 200, body `{"error":"runtime failure","request_id":"web-57665019-b43c-4fde-8b37-a32b435444e6","stage":"runtime"}`. This is not a product PASS.
- Chat: UI rendered `Odyssey no ha podido procesar esta solicitud.`; after reload, the user turn was visible but no assistant result.
- Provider receipts before/after: unchanged at 9 events (8 reservations, 1 settlement at USD 0.00; seven held reservations totaling USD 1.75). No case-specific reservation was added.
- Markdown/Git: no note file; Git still at baseline, no product write. Notes view after reload empty; Calendar view loaded with its month grid.
- Status: **FAIL — runtime stage error; no persisted write**. Failure captured before diagnosis or correction. No retry/replay will be made for this request ID.

## Case 3 — read Jardinería, first and only submission

- Literal: `¿Qué dice la nota Jardinería?`
- Request ID: `web-ee55314c-09ce-474e-9020-4ad6d8b6f20b`.
- Precondition: canonical fixture `concepts/jardineria.md`, ID `fixture-jardineria-20261114`, name `Jardinería`, type `concept`, body `La nota fixture registra que las plantas necesitan agua y luz.`. It was committed as fixture-only commit `4b51d7fff5edcb139992a29d3578c3e66b039439`; worktree clean. No product-created note existed. Actor remained `synthetic-e2e-20261114`.
- Setup note: runtime had been started against the empty vault before this fixture was seeded. The first browser request therefore ran against a process whose in-memory indexes had not loaded the fixture. This ordering error was recorded; no second phrase submission was made.
- Product result: HTTP 200 at the original UI bridge, body `{"error":"runtime failure","request_id":"web-ee55314c-09ce-474e-9020-4ad6d8b6f20b","stage":"runtime"}`. Chat rendered `Odyssey no ha podido procesar esta solicitud.`; after reload the user turn appeared without an assistant answer.
- Notes UI immediately after the request: query returned HTTP 200 with an empty page (`total: 0`). After restarting the same runtime with the committed fixture already present (no new product phrase), the original UI Notes query returned HTTP 200, `total: 1`, and rendered `Jardinería`. This confirms fixture visibility after the runtime reload, but does not convert the failed product request into a PASS.
- Provider receipts before/after all three cases: unchanged at 9 events (8 reservations totaling USD 2.00, 1 settlement totaling USD 0.00; 7 held reservations). None of the three requests added a reservation. No receipts were removed or settled.
- Markdown/Git after case: fixture is the only Markdown file; Git HEAD remains fixture commit `4b51d7fff5edcb139992a29d3578c3e66b039439`, worktree clean.
- Status: **INCONCLUSIVE — runtime failed and fixture index was stale at request time**. This request was not repeated.

## Aggregate outcome

No case establishes product PASS. Case 1 is inconclusive because the browser harness timed out after the request and lost the captured request record. Cases 2 and 3 returned runtime errors; case 3 also had a stale-index setup condition. The runtime error responses did not expose a safe exception category or stack trace, and runtime logs contain startup warnings only, so no code change was made without a concrete failure diagnosis.

## Fase 2 — diagnóstico real y casos 4–8 (continuación, 2026-11-14)

Entorno conservado: UI original en `http://127.0.0.1:18790/`, webhook n8n aislado `http://127.0.0.1:18878/webhook/odyssey-transport-oct1`, runtime original de octubre en `172.19.0.1:28777`, vault sintético `/tmp/odyssey-e2e-live-20261114/vault`. El puente de UI original se restauró al terminar; no se modificó n8n ni se tocó DEV/PROD.

### Diagnóstico del runtime 500

- Primera llamada de diagnóstico por Chrome: `¿Qué información contiene Jardinería?`, ID `web-cb671d23-d5cc-468c-b078-54933dafdefe`. UI recibió HTTP 200 con cuerpo vacío y mostró “No se ha podido confirmar la solicitud”. El runtime dejó de estar disponible durante ese intento; no se contabilizó llamada ni reserva. **No constituye una reproducción válida del 500 y no se repitió ese ID.**
- C4 inicial, frase literal `Añade a la nota Jardinería que necesita tierra fértil.`, ID `web-1c0bb9f1-7bab-4979-b23f-c28175ba5778`: HTTP 200 `runtime failure`, sin escritura ni reserva.
- Con instrumentación temporal solo en el runtime sintético, se hizo una reproducción controlada con ID nuevo `web-80dcc4f7-3807-4893-afd3-f6f8b04cdd79`, frase `Añade a Jardinería que la tierra debe ser fértil.`. Stack: `ConversationError: conversation is unavailable`, desde `LocalConversationStore.recent_context()` al leer un `manifest.json` inexistente bajo el root cuyo hash correspondía a `synthetic-e2e-20261114`. La UI de lectura directa había inicializado otro root, del actor interno por defecto `odyssey-runtime`; el n8n de esta prueba usaba `ODYSSEY_ACTOR=synthetic-e2e-20261114`. El fallo ocurría antes del planner y antes del ledger. Fixture Jardinería sí existía y Git estaba limpio en `4b51d7fff5edcb139992a29d3578c3e66b039439`.
- Arreglo general mínimo: `recent_context()` devuelve contexto vacío si ese actor todavía no tiene transcript; si existe un `main.json` legacy, conserva su migración. Un manifest existente pero corrupto sigue fallando cerrado. Regresión dirigida: **1 passed**.
- Hallazgo adicional en las respuestas reales: el runtime devuelve `status`, `product_outcome`, `actions` y `history`, pero no `kind` ni `message`, que exige el validador de `odyssey_web/client.js`. La UI presenta el error genérico aunque el resultado de producto pueda haberse completado. No se mutó el workflow n8n ni se agregó un adaptador alternativo.
- Un puente temporal intentó añadir `authenticated_actor` desde el host local y produjo HTTP 400 porque usó un identificador que no es UUIDv4. Se retiró íntegramente y se volvió al puente original sin identidad inventada. Las lecturas posteriores con el puente original funcionaron.

### Case4 — añadir a Jardinería

- Frase literal: `Añade a la nota Jardinería que necesita tierra fértil.`
- Antes: fixture existente `concepts/jardineria.md`, revisión 1, texto `La nota fixture registra que las plantas necesitan agua y luz.`; HEAD `4b51d7fff5edcb139992a29d3578c3e66b039439`, worktree limpio.
- Solicitud de revalidación controlada tras el arreglo general: ID `web-775c80d7-f9c4-43b1-b2c4-b6015a1c09e5`; URL UI `http://127.0.0.1:18790/`, webhook n8n anterior. HTTP 200. Resultado de runtime `status=completed`, acción `UPDATED` sobre `fixture-jardineria-20261114`, `history=COMMITTED`, commit `6ef654a664b758fb80de8da9ca448babc99a7704`. Reservó una llamada de proveedor.
- Markdown después: `concepts/jardineria.md`, revisión 2, conserva el texto anterior y añade `Necesita tierra fértil.` con atribución `synthetic-e2e-20261114`. Notes UI tras recarga mostró `Jardinería`; Notes API respondió HTTP 200, `total=1`.
- Resultado de interfaz: el compositor original mostró `Odyssey no ha podido procesar esta solicitud.` porque rechazó la forma cruda del runtime; no mostró la confirmación. El transcript conserva el turno del usuario, sin turno de asistente.
- Efecto adicional: se creó `calendar/days/2026-11-14.md` con una captura del hecho. Calendar API lo mostró como materializado, `captured_fact_count=1`; el archivo quedó **sin seguimiento Git** y fuera del commit del producto. Worktree sintético no está limpio. Por ello C4 es **FAIL / parcial**, no PASS, aunque la actualización canónica de Jardinería sí quedó confirmada.

### Case5 — replay de C4

- Frase y request ID idénticos a C4: `Añade a la nota Jardinería que necesita tierra fértil.`, `web-775c80d7-f9c4-43b1-b2c4-b6015a1c09e5`.
- Método: POST real directo al webhook n8n (el compositor no permite fijar el UUID existente), URL `http://127.0.0.1:18878/webhook/odyssey-transport-oct1`. HTTP 200; devolvió `status=completed` y el mismo commit `6ef654a664b758fb80de8da9ca448babc99a7704`.
- Verificación antes/después: nota sigue en revisión 2, un solo bloque con `odyssey:fact`, mismo HEAD y mismo SHA del archivo Calendar. No duplicó la actualización ni generó reserva. **PASS de idempotencia de API**; no prueba render del compositor.

### Case6 — nota ausente Zafiro

- Antes de cada intento se inspeccionó el vault físicamente: no existe nota con nombre/ruta Zafiro. No se creó fixture para una entidad que debe estar ausente.
- Literal: `¿Qué dice la nota Zafiro imposible 2026?`
- Primer ID `web-ec3b4a15-394e-4f9e-8f7d-6a2ba990f813`: HTTP 200, plan completado, recuperación fallida con `synthetic_provider_budget_guard_rejected`; el selector contextual no tenía límite `max_output_tokens`. No hubo escritura. Se reservó la llamada del planner, pero el rechazo del proveedor quedó antes de otra reserva.
- Revalidación ID `web-9a08fafe-6d0c-453a-9a47-08aca069956e`: tras una corrección inicial incompleta al límite del guard, volvió a fallar por el mismo límite contextual y reservó otra llamada de planner. Se registra explícitamente como revalidación fallida, no PASS.
- Corrección general final: el runtime configura el razonador contextual con salida acotada a 512 tokens. El guard conserva su límite de USD 7, su tope de cinco llamadas nuevas y su límite de payload; no se aumentó el presupuesto. La variable temporal `ODYSSEY_SYNTHETIC_BUDGET_MAX_NEW_CALLS=2` limitó el último proceso a las dos reservas que quedaban.
- Revalidación controlada ID `web-37a09814-99fc-4899-9521-d264d1b9d6a2`: HTTP 200, `status=needs_attention`, `product_outcome=CANNOT_ANSWER`, `product_reason=INCOMPLETE_EVIDENCE`, acción `deferred/unresolved_existing_target`, `history=NO_CHANGES`. Zafiro siguió ausente y no hubo Markdown/Git write. El runtime se abstuvo sin inventar contenido, pero no entregó una explicación completa; además la UI volvió a rechazar la forma de respuesta y mostró error genérico. **PARTIAL / no PASS de interfaz ni de respuesta honesta completa.**

### Cases7–8 — captura y lectura de SELF

- No ejecutados. El vault no contiene una nota persona canónica sintética y `/tmp/odyssey-e2e-live-20261114/state/self-bindings.json` no existe. El servidor original no ofrece endpoint HTTP de registro de self-binding; el actor de aplicación configurado no es un `AuthenticatedActorContext` UUIDv4. No se fabricó ni asignó identidad por texto ni se escribió directamente un binding. C7 queda **BLOCKED / NOT RUN**; C8 queda **SKIPPED** porque no existe captura previa.
- Independientemente, el límite autorizado de cinco reservas nuevas ya se consumió; no se emitió ninguna llamada adicional.

### Ledger al cierre de Fase2

El ledger append-only quedó intacto: 14 eventos, 13 reservas (USD 3.25 bruto reservado) y una liquidación de USD 0.00; no se borró ni liquidó recibo. Cinco reservas nuevas desde la línea base de Fase1, exactamente el máximo autorizado. No quedan llamadas nuevas permitidas aunque el límite financiero agregado de USD 7 no se haya alcanzado. El runtime y el host sintéticos se detuvieron tras las lecturas/replay.

## Fase 3 — casos sin saldo, lectura y replay

- Case9 `Ayer fui al cine con Ana y mañana tengo que llamarla`: **BLOCKED**, cero reservas nuevas permitidas; no enviado.
- Case10 ejemplo simple en francés o inglés: **BLOCKED**, cero reservas nuevas permitidas; no enviado ni se creó fixture.
- Case11 identidad sin permiso: **BLOCKED**, cero reservas nuevas permitidas; no enviado.
- Case12 lectura tras recarga y replay: lectura real del navegador original en `http://127.0.0.1:18790/`. Notes HTTP 200 muestra Jardinería (`total=1`); Calendar HTTP 200 indica `2026-11-14 materialized=true, captured_fact_count=1`. Replay adicional del mismo ID C4 por el webhook HTTP 200 devolvió el mismo commit; nota revisión 2, un hecho, mismo SHA Calendar y mismo HEAD. No duplicó efectos. El worktree sigue **sucio** por `calendar/days/2026-11-14.md` sin seguimiento, así que C12 es **PARTIAL**, no PASS.

No se comparó con una ejecución de `431dbf30`; no se afirma resultado de base. No se ejecutaron suites masivas. Regresiones dirigidas posteriores a la validación E2E se registran en el resumen de Fase3.

### Registro literal y cierre de Fase 3

El límite vigente del guard permite cinco llamadas nuevas y ya se consumió completo en Fase2. El cap autorizado es USD 7.00 incremental sobre USD 2.00 en reservas previas; el ledger conserva 13 reservas por USD 3.25 bruto (8 previas = USD 2.00 y 5 nuevas = USD 1.25), además de una liquidación de USD 0.00. Queda USD 3.75 de margen aritmético bajo el cap, pero **cero llamadas nuevas permitidas** por el límite de cantidad. No se modificó el guard ni se amplió autorización.

| Caso | Frase literal / UUID | Precondición observada | Respuesta y UI | Markdown / Git / punto de fallo | Estado |
|---|---|---|---|---|---|
| C9 | `Ayer fui al cine con Ana y mañana tengo que llamarla` / sin UUID | No enviada: guard sin llamadas nuevas disponibles; no hay estado por caso que atribuir. | Sin respuesta de producto ni render UI porque no hubo petición. | Sin efecto atribuible; el vault sintético ya contiene Jardinería y el Day derivado previo. | BLOCKED, sin saldo de llamadas. |
| C10 | Ejemplo simple en francés o inglés, tema distinto / sin UUID; no se fijó frase ni se creó fixture porque la petición no llegó a enviarse. | No enviada: guard sin llamadas nuevas disponibles. | Sin respuesta ni render UI. | Sin fixture ni cambio. | BLOCKED, sin saldo de llamadas. |
| C11 | Identidad sin permiso / sin UUID; no se inventó frase para un caso que no pudo enviarse. | No enviada: guard sin llamadas nuevas disponibles. | Sin respuesta ni render UI. | No se evaluó si identidad, autorización y datos permanecen ocultos en la ruta real. | BLOCKED, sin saldo de llamadas. |
| C12 lectura | No es una petición semántica nueva; recarga Notes y Calendar desde la UI original. | Vault de prueba con Jardinería en revisión 2 y Calendar `2026-11-14`; actor sintético. | UI original: Notes HTTP 200, `total=1`, Jardinería visible; Calendar HTTP 200, `materialized=true`, `captured_fact_count=1`. | Lectura desde Markdown tras recarga observada. El Day `calendar/days/2026-11-14.md` permanece sin seguimiento. | PASS de lectura solamente. |
| C12 replay | Reutilizó la frase C4 `Añade a la nota Jardinería que necesita tierra fértil.` y UUID `web-775c80d7-f9c4-43b1-b2c4-b6015a1c09e5`, POST directo al webhook; no fue replay desde el compositor del navegador. | La nota ya estaba en revisión 2 y el commit de producto era `6ef654a664b758fb80de8da9ca448babc99a7704`. | HTTP 200; mismo resultado y commit, sin nueva reserva. | Revisión, hecho, SHA de Calendar y HEAD del vault no cambiaron; el worktree seguía sucio por el Day sin seguimiento. | PASS de idempotencia API; C12 completo PARTIAL. |

No se generó UUID para C9–C11 porque no se emitió petición. No se ejecutó una comparación contra `431dbf3050e8ef54bc5467ce4311ec1b53bf6095`; las diferencias reportadas son evidencia del checkout actual frente a esa base declarada, no resultados de test de base. Las regresiones dirigidas de Fase2 se ejecutaron después de validar E2E: 1 prueba de contexto, 1 calibración contextual y 2 pruebas del límite de llamadas. En Fase3 no hubo corrección de lógica ni regresiones nuevas. La auditoría de cierre queda pendiente hasta que todos los casos y regresiones pasen.
