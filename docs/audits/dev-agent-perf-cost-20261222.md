# Rendimiento del agente y coste estimado por mensaje (22/12/2026)

Rama `feat/request-cost-20261222` desde `dev` `850f2c34`. Revisada, integrada en `dev` y **desplegada solo en DEV como `ea700b20`** el 22/12 a las 16:15 (ver § 8). Sin cambios de prompts, modelo, esfuerzo de razonamiento, rondas ni comportamiento semántico; sin llamadas live (todo con usage ya registrado y fixtures sintéticas).

Datos DEV: solo métricas agregadas (duraciones, rondas, tokens, modelo) de 19 escrituras desde el 17/12, extraídas con lista blanca y sin texto de notas ni mensajes. Bancos en la SD con vaults sintéticos de 80 y 400 notas.

## 1. Checkpoints WAL periódicos o en segundo plano

| Variante (80 notas) | p50 | p95 |
|---|---|---|
| Actual: autocheckpoint cada 1000 páginas, sin checkpoint al cerrar | 192 ms | 216–268 ms |
| Autocheckpoint off + `PASSIVE` en hilo tras cada refresco, SD cargada | 593 ms | — |
| Ídem sin carga | — | 943 ms |
| Ídem con 5 s entre escrituras, SD cargada | 1642 ms | — |

Cada checkpoint de fondo tardó 2–6 s con la SD cargada y compite por la misma E/S. **Conclusión: no cambiar.** El p95 residual de 1–3 s bajo carga es un autocheckpoint ocasional.

## 2. Lectura de fuentes con caché fría

`posix_fadvise(DONTNEED)` sobre la vault sintética y los índices:

| Vault | Caliente p50 / p95 | Fría p50 / p95 |
|---|---|---|
| 80 notas | 192 / 268 ms | 264 / 851 ms |
| 400 notas | 522 / 584 ms | 707 / 1232 ms |

`source_snapshot` recorre y hace `stat` de todos los ficheros, lee el inventario y solo relee los cambiados; cada índice lo hace por separado.

**Límite:** sin root no se pueden vaciar las cachés de dentry/inode, así que el 1,3 s visto en DEV no se reproduce del todo.

**Propuestas transparentes (no implementadas):**
- precalentar en segundo plano los metadatos de la vault y los índices durante la preparación IA, que pasa 29–40 s esperando la red;
- compartir un único recorrido del snapshot entre ambos índices (ganancia pequeña).

## 3. Preparación del agente (15 escrituras con instrumentación)

- **Tiempo:** proveedor 92,5 %, herramientas locales 4,5 %, entre llamadas 3,1 %.
- **Rondas:** p50 4, máx. 8.
- **Caché de prompt:** 81 % de la entrada viene de caché.
- **Razonamiento:** 72 % de la salida.

| Ronda | Duración p50 | Salida p50 | ms/token de salida |
|---|---|---|---|
| Primera | 5,5 s | 344 | 15,7 |
| Intermedias | 4,0 s | 450 | 8,7 |
| Final (plan) | 20,4 s | 2975 (1937 de razonamiento) | 4,4 |

El cuello de botella real es la generación del plan final, sobre todo el razonamiento. Reducirlo exigiría cambiar esfuerzo, modelo o formato, lo que queda fuera de lo autorizado. Ni el código local ni las herramientas pesan lo suficiente para una optimización transparente apreciable.

**Límites de observabilidad:**
- no hay streaming ni tiempo hasta el primer token, así que red y modelo no se pueden separar;
- `total_duration_ms` llega a `None` en los resultados recientes;
- las 3 escrituras del 18/12 no tienen llamadas registradas;
- la del 20/12 18:10 es el rechazo 429 por cuota (no evaluable).

## 4. Auditoría de los contratos de coste

| Contrato | Estado encontrado |
|---|---|
| `OperationalStage.estimated_cost_usd` | Sin productor: siempre `None`. Se deja tal cual. |
| `request_detail.estimated_cost` | Validado en Core y en el cliente. Lo producía el workflow n8n retirado; el edge actual no lo genera. Solo se mostraba en el modal técnico. |
| `provider_calls[].usage` | `input_tokens`, `cached_input_tokens`, `cache_write_tokens`, `output_tokens`, `reasoning_tokens`. Caché y escritura de caché son partes de la entrada; el razonamiento es parte de la salida. |
| Agente único | Cada ronda es una llamada `single_agent.prepare` con usage. El registro `planner` (≈90 ms) no es una llamada API: reutiliza el plan preparado, pero el registrador genérico lo anotaba como llamada sin usage. |
| Atenea (`athena_guide`) | Registra el usage en la etapa y en su llamada: sumar ambos lo contaría dos veces. Además: el usage se guardaba en el singleton **después** del parseo, así que un fallo de parseo dejaba el usage del mensaje anterior; `_usage` descartaba los tokens en caché; un fallo anotaba siempre una llamada desconocida, hubiera petición o no. |
| Hefesto | El usage iba a una lista compartida del singleton: nunca se reiniciaba, nunca se mostraba y crecía sin límite. Las llamadas fallidas no se anotaban. |
| Simulaciones de Hefesto | `_compact_response` descartaba la evidencia operativa del proceso hijo: el coste se perdía, también en las simulaciones fallidas. |
| Replay | `delivery_replayed` devuelve la respuesta guardada: no hay coste nuevo. |
| Reintentos | Los clientes OpenAI usan `max_retries=0`; cada intento propio queda como llamada propia. |
| Tarifa | `gpt-6-luna` no figuraba en `benchmarks/phase20_answerer/pricing_snapshot.json` (2026-09-07). No se fija `service_tier`, así que aplica Standard. |

## 5. Implementación (rama, sin desplegar)

**Tarifas:** `config/provider-pricing.json`, fechado (`as_of` 2026-12-22), con la URL oficial ([modelo gpt-6-luna](https://developers.openai.com/api/docs/models/gpt-6-luna)).

| Concepto | USD por 1M tokens |
|---|---|
| Entrada | 0,10 |
| Entrada en caché | 0,01 |
| Escritura de caché | 0,125 |
| Salida | 0,50 |

Por encima de 272K tokens de entrada, la entrada y la caché se multiplican por 2 y la salida por 1,5. Solo figura ese modelo: cualquier otro sale desconocido.

**Estimador** (`odyssey_core/cost_estimate.py`):
- suma solo las llamadas registradas, y el usage de una etapa solo si esa etapa no tiene llamadas;
- resta la caché y la escritura de caché de la entrada, y nunca vuelve a sumar el razonamiento;
- aplica el tramo de contexto largo;
- estados `estimated` / `partial` (importe conocido) / `unavailable` (`amount_usd: null`), nunca cero inventado;
- `prepared_plan` sin coste;
- desglose `by_agent` (odyssey, atenea, hefesto, simulation) con tokens de entrada, caché y salida, y `replayed: true` para una entrega repetida.

**Productores:**
- **Edge:** añade `estimated_cost` al detalle de cada mensaje desde el `operational` bruto, fuera del port de presentación n8n, que no cambia.
- **Agente único:** marca `last_result_kind = "prepared_plan"`, solo evidencia.
- **Hefesto:** usage por ejecución, con las llamadas fallidas como desconocidas. Cada simulación conserva modelo, usage y `result_kind` del hijo en una clave interna, que se retira antes de que el resultado llegue al modelo (su input no cambia). El turno de Hefesto lleva el coste en su `request_detail`.

**Atenea (corrección del 22/12, tras la revisión):** `PublicAthenaGuide.respond(..., calls=)` anota cada petición justo antes de enviarla, en una lista propia de la solicitud y no en el singleton. Toma el usage normalizado (con caché y razonamiento) en cuanto responde el proveedor, antes del parseo.
- Éxito: una llamada con su usage.
- Respuesta inutilizable (parseo o mensaje vacío): una llamada `completed` con usage, porque se cobró, y la etapa `failed`.
- Fallo de red o del proveedor: una llamada `failed` desconocida.
- Fallo antes de enviar nada: ninguna llamada.
- Un intento nuevo cuenta solo su petición.
- El replay no repite la petición y conserva la misma evidencia.

Ni el input ni la lectura de la respuesta cambian: el payload es idéntico con y sin lista. Un `respond` que no admite `calls` (los dobles de prueba) cuenta como una petición, como antes.

**Validadores:** Core y cliente aceptan `partial`, `tokens`, `by_agent` y `replayed`. Rechazan un importe en `unavailable` y un `partial` o `estimated` sin importe. Un coste inválido no invalida la respuesta: solo se descarta el detalle, como antes.

**UI** (localizada es/ca/fr/en), sin modal:
- junto al título «El viaje de tu mensaje» aparece «≈ 0,0068 US$», «≥ …» si es parcial, «coste desconocido» o «· sin coste nuevo»; el tooltip indica la fecha de la tarifa y que no es una factura;
- dentro del viaje hay una línea por agente, con tokens compactos en K/M.

## 6. Verificación

- **Python:** `tests/regression/test_request_cost_estimate.py`, 23 pruebas (7 de Atenea: éxito, fallo antes y después de la respuesta, fallo antes de enviar, reintento sin herencia de usage, mezcla con otros agentes y replay); antes 16 (aritmética, contexto largo, desconocidos, parcial, `prepared_plan`, etapa frente a llamadas, mezcla de agentes, validadores, tabla, edge con replay, simulación, turno de Hefesto). Suites afectadas (edge, forge/Hefesto, conversaciones, agente único, estáticos, regresión): 243 pasadas.
- **Mutaciones de Atenea:** fallan las cinco (usage tras el parseo, sin reinicio, fallo con evidencia antigua, usage sin caché, llamada duplicada). Suites afectadas tras la corrección, incluidas `test_queued_runtime`, `test_write_stage_contracts` y `test_runtime_boundary`: 392 pasadas.
- **Mutaciones del estimador:** fallan las cinco (no restar caché, sumar razonamiento, contar `prepared_plan`, ocultar llamadas desconocidas, contar la etapa además de sus llamadas).
- **JS:** 232 pasadas, incluida la aserción de app «coste visible junto al título»; quitar el coste del título la hace fallar.
- **Recalculado con las métricas DEV agregadas** (simulando la marca `prepared_plan` en registros antiguos): 15 estimadas, p50 $0,0068, máx. $0,0129, total $0,102. 1 `unavailable` (el 429). 3 sin llamadas registradas, que no muestran coste.

## 7. Límites

- **Es una estimación** con tarifas públicas Standard fechadas, no una factura: no conoce descuentos, créditos ni cambios de precio posteriores. La página oficial no fecha sus precios ni detalla cómo cobra el razonamiento; se asume dentro de `output_tokens`, como indica el usage de la API.
- **Una llamada fallida sin usage queda desconocida** (el proveedor puede o no haberla cobrado), sin estimarla.
- **Mensajes antiguos:** no llevan coste (no se recalcula el historial). Un mensaje sin ninguna llamada registrada no muestra coste en lugar de «0».
- **Tamaño del detalle:** como máximo 8 filas por agente; el límite total de 64 KiB no cambia.
- **Pendiente:** con el despliegue WAL aún no hay escrituras reales; las métricas de la fase de commit de `index_refresh` se leerán cuando existan.

## 8. Despliegue DEV (22/12, 16:15)

- **Antes:** checkout DEV limpio en `850f2c34`, `dev` con avance rápido posible y ningún proceso Codex. Suite Python completa: 2465 pasadas y 48 fallos; son los mismos 48 que en `850f2c34` (benchmarks y experimentos congelados, anteriores). JS: 232/232.
- **Integración:** `dev` pasa a `ea700b20` (sin push). Rama `deploy/request-cost-20261222`; `scripts/odyssey-dev deploy` termina con exit 0 y `odyssey-dev-n8n` se vuelve a parar.
- **Después:**
  - `runtime_health=healthy`;
  - commit desplegado = checkout = `ea700b20`, checkout limpio;
  - `public_route_provenance=MATCH`, `/healthz` 200;
  - `workflow_source_provenance=DRIFT` es lo esperado, porque n8n está parado;
  - el runtime arrancó a las 16:15:21 desde el checkout;
  - los assets del edge exigen Access (401 sin JWT, como debe), así que no se piden por la vía pública;
  - ninguna escritura real.
- **Rollback:**
  1. `git switch deploy/index-wal-20261222` (`850f2c34`) en `odyssey-dev`;
  2. `scripts/odyssey-dev deploy`;
  3. `docker stop odyssey-dev-n8n`.

  No hace falta tocar índices ni datos: el cambio no modifica formatos. Límite: `850f2c34` lee con el validador antiguo, así que oculta (no borra) el detalle del viaje de los turnos guardados con coste. Al volver a desplegar `ea700b20` reaparece.
- **Métricas reales tras WAL:** 0 escrituras reales desde el despliegue de las 14:07; la comparación de la fase de commit de `index_refresh` sigue pendiente.
