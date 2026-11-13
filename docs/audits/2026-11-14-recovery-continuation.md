# Recuperación pre-Router: continuación E2E

Fecha: 2026-11-14  
Entorno: exclusivamente sintético (`/tmp/odyssey-pre-router-stage1-20261113`).

## Inventario antes

- Vault sintético sin notas Markdown de producto; su repositorio Git local estaba presente.
- No había sesión tmux `odyssey-recovery-readcheck-runtime`.
- La nota requerida para validar lectura no existía.
- n8n aislado respondía `HTTP 200` en `127.0.0.1:18878/healthz`.
- La creación A anterior había terminado en `UNREPRESENTABLE_REQUEST`; no se repitió.

## Fixture previo a B

Antes de llamar al proveedor se creó mediante `create_entity` de `odyssey_core` y `VaultRepository` la nota canónica:

- ID: `concept-jardineria`
- Tipo y nombre: `concept`, `Jardinería`
- Ruta: `concepts/jardineria.md`
- Contenido: `Las plantas necesitan agua y luz.`
- Actor: `synthetic-test`
- Timestamp: `2026-11-14T10:00:00+01:00`

Se verificó que el archivo físico existe y contiene los metadatos canónicos y el texto indicado. El primer intento local de fixture falló porque faltaba el directorio padre; se creó `concepts/` y se completó el fixture. No implicó una llamada de IA. Este fixture es solo preparación del entorno, no éxito del producto.

## Runtime y petición B

- Runtime iniciado en tmux `odyssey-recovery-readcheck-runtime` ejecutando exactamente `/tmp/odyssey-pre-router-stage1-20261113/start-known-good.sh`.
- `GET http://172.19.0.1:28777/healthz` respondió HTTP 200 con `{"ok":true,"service":"odyssey-runtime"}`.
- Se envió una única petición B al webhook aislado `http://127.0.0.1:18878/webhook/odyssey-transport-oct1`, ID `e2e-stage1-b-5e647248-98fd-4cca-b54d-554742b1c138`, texto `¿Qué dice la nota Jardinería?`.
- HTTP 200. Respuesta de producto: `status=completed`, `product_outcome=ANSWER`, acción `retrieve` completada. La respuesta identificó `concept-jardineria` en `concepts/jardineria.md` y devolvió `Las plantas necesitan agua y luz.`, igual al contenido previamente guardado.
- No hubo efecto de escritura: `affected_stable_note_ids=[]` y `history.status=NO_CHANGES`.
- El resultado incluye una llamada completada al proveedor en el planner; por ello B fue ejecutada, no bloqueada por el guard de presupuesto. No se hacen afirmaciones sobre liquidación posterior del coste ni sobre E2E de navegador.
- No se reintentó B. El runtime sintético queda corriendo para la etapa 2.

## Inventario después

- Único Markdown del vault sintético: `concepts/jardineria.md`; contiene el fixture verificado.
- No se observaron notas adicionales ni cambios persistentes producto de la consulta.
- Runtime sintético activo en la sesión indicada; n8n aislado usado en `127.0.0.1:18878`.
- El checkout registra únicamente este informe como cambio de etapa 1; no se creó commit.

## Resultado

`READ_PASS` para la lectura real B sobre una nota física preexistente en el vault sintético. La creación A sigue fallida y fuera del alcance de esta etapa; el fixture no se contabiliza como éxito. Esta evidencia cubre webhook n8n → runtime → proveedor IA → lectura física y respuesta de producto, no el recorrido desde navegador ni un E2E completo del MVP.

## Etapa 2: actualización C y consulta D

Inventario comprobado al inicio de etapa 2: `concepts/jardineria.md` (única nota Markdown). Se verificó su contenido y metadatos físicos (ID `concept-jardineria`, revisión 1, texto `Las plantas necesitan agua y luz.`). La fixture había sido creada por API canónica `create_entity` antes de B en la etapa 1; no se repitió la petición de producto A ni B.

### C — actualización

- Inventario anterior: `concepts/jardineria.md`.
- Petición enviada una vez al webhook aislado: `Añade a la nota Jardinería que necesita tierra fértil.`
- UUID: `e2e-stage2-c-2fc775e8-4fb0-45e9-a5f1-d1bd75f365a4`.
- Respuesta: HTTP 200, `status=completed`, `product_outcome=ANSWER`; una acción `write` completada y unidad `UPDATED` para `concept-jardineria`.
- Delta físico: la nota subió de revisión 1 a 2, preservó el texto previo y añadió `Necesita tierra fértil.` bajo `Added [[calendar/days/2026-11-14|14-11-2026]]`. También se creó `calendar/days/2026-11-14.md` como nota canónica del día.
- Límite observado: `history.status=SKIPPED_UNSAFE`, razón `affected path was pre-dirty`; el checkout del vault reportó `calendar/` y `concepts/` sin seguimiento previo. La escritura de Markdown sí está verificada físicamente, pero este caso no demuestra commit durable del producto.
- Inventario posterior: `calendar/days/2026-11-14.md`, `concepts/jardineria.md`.
- Reserva nueva: USD 0.25 (evento 8). No se liberó reserva.

### D — búsqueda de nota inexistente

Antes de consultar, se comprobó que ningún Markdown contenía `Nebulosa-Quimera-7f3a`; no se creó fixture para este caso.

- Inventario anterior: `calendar/days/2026-11-14.md`, `concepts/jardineria.md`.
- Petición enviada una vez: `¿Qué dice la nota Nebulosa-Quimera-7f3a?`.
- UUID: `e2e-stage2-d-0d0c70cb-610a-49e9-a36b-4448c7848514`.
- Respuesta: HTTP 200, `status=failed`, `product_outcome=CANNOT_ANSWER`, `product_reason=OPERATIONAL_FAILURE`. El planner terminó, pero la resolución contextual falló con `synthetic_provider_budget_guard_rejected`; `affected_stable_note_ids=[]`. No se obtuvo `NOT_FOUND`, por lo que D queda **no evaluado por falta de presupuesto**, no como fallo de búsqueda ni como NOT_FOUND correcto.
- Inventario posterior: sin cambios; siguen los dos Markdown listados para C.
- Reserva nueva: USD 0.25 (evento 9), aunque la segunda llamada interna al proveedor fue rechazada por el guard. Sin reintentos.

### Gasto y cierre

El ledger append-only terminó con nueve eventos: reservas acumuladas USD 2.00, settlements USD 0.00. Las cinco reservas anteriores al ciclo, A y B de etapa 1, C y D suman el tope autorizado global de USD 2.00. No se borró ni modificó ningún recibo, no se elevó el límite y no se llamó al proveedor tras el rechazo de presupuesto. El margen autorizado restante es USD 0.00.

C demuestra actualización interpretada por IA y escritura Markdown física. La respuesta de ejecución no confirmó commit Git por el estado pre-dirty. D no demuestra NOT_FOUND. Esta evidencia no cubre la UI/navegador, replay ni un recorrido MVP completo.
