# Vesta compacta — resultados y comparación final

Fecha: 28/11/2026. **Ronda única completada: 37/37** casos elegibles; cuatro aclaraciones quedaron excluidas por el gate genérico de Facts. Llamadas ejecutadas con `gpt-5.6-luna`, razonamiento `low`, `store=false`, máximo 1.400 tokens y cero retries, por el launcher y guard oficial de CLEANROOM. No hubo escrituras, upstream adicional, producción ni materialización.

## Integridad y evidencia

Los 37 response IDs son únicos y tienen 37 liquidaciones del ledger oficial correlacionadas por response ID. Los ocho JSONL conservan input, prompt y schema efectivos, hashes, Facts response ID, JSON crudo/parseado, usage, respuesta y duración. Las pruebas offline dieron 7/7 y la auditoría independiente read-only dictaminó PASS antes de live. La reparación técnica y los hashes congelados se documentan en [reparación y auditoría ciclo 02](reparacion-y-auditoria-ciclo-02.md).

El runner ejecutó cada proceso con 1–5 IDs y `max_retries=0`. Los outputs de los lotes 10–37 se guardaron inicialmente en el directorio padre de resultados; se reubicaron sin transformación al directorio de este experimento y se verificaron IDs, contenido y liquidaciones. No se repitió ninguna llamada.

## Resultados por caso

Las propuestas de propiedades son idénticas al Vesta original salvo N06. `∅` indica lista vacía; los valores se muestran por referencia y campo local.

| Caso | Vesta original | Vesta compacta | Evaluación |
|---|---|---|---|
| N02 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N05 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| H01 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N01 | r1.color="amarillo" | r1.color="amarillo" | Conserva inicialización del color en la entidad nueva, distinta del destino del fact. |
| N03 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N04 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N06 | r1.color="amarillo" | ∅ | Diferencia correcta: elimina reescritura redundante del color actual usado para identificar el patinete. |
| N07 | ∅ | ∅ | Selector/contexto no se copia como propiedad nueva. |
| N08 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N09 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N10 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N11 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N12 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N13 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N14 | ∅ | ∅ | Selector/contexto no se copia como propiedad nueva. |
| N18 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N19 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N20 | r0.color="azul" | r0.color="azul" | Igual; propuesta válida o abstención coherente. |
| N21 | ∅ | ∅ | Selector/contexto no se copia como propiedad nueva. |
| N22 | ∅ | ∅ | Selector/contexto no se copia como propiedad nueva. |
| N23 | r0.prioridad=2 | r0.prioridad=2 | Actualiza prioridad=2; no copia fase piloto usada como selector. |
| N24 | r0.fecha_firma="2024-06-12" | r0.fecha_firma="2024-06-12" | Igual; propuesta válida o abstención coherente. |
| N25 | r0.plazas=5 | r0.plazas=5 | Igual; propuesta válida o abstención coherente. |
| N27 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N28 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N29 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| N30 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| H02 | r0.paginas=144 | r0.paginas=144 | Igual; propuesta válida o abstención coherente. |
| H03 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| H04 | r0.paginas=212 | r0.paginas=212 | Igual; propuesta válida o abstención coherente. |
| H05 | r0.ciudad="Lugo" | r0.ciudad="Lugo" | Conserva Lugo como ciudad de la entidad identificada por la relación; no lo asigna al destino del fact. |
| H06 | r0.fase="pruebas" | r0.fase="pruebas" | Igual; propuesta válida o abstención coherente. |
| H08 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |
| H10 | ∅ | ∅ | Conserva lista vacía con fact=null; no inventa propiedades. |
| H11 | r0.fecha_firma="2025-01-11" | r0.fecha_firma="2025-01-11" | Conserva la fecha de firma corregida; no cambia el estado firmado. |
| H12 | r0.codigo_postal="03100" | r0.codigo_postal="03100" | Igual; propuesta válida o abstención coherente. |
| H14 | ∅ | ∅ | Igual; propuesta válida o abstención coherente. |

## Calidad semántica

Las 37 respuestas fueron JSON parseable y conformes al schema estricto. Vesta original propuso 12 cambios: 11 válidos y una actualización redundante en N06 (`r1.color="amarillo"`), donde amarillo ya era el valor actual usado para identificar el patinete. Vesta compacta propuso 11 cambios; los 11 son consistentes con mensaje y schema, y los otros 26 casos se abstuvieron coherentemente. No se añadieron reglas para N06: la entrada compacta conserva referencias, valores actuales y contexto semántico, y el modelo se abstuvo de repetir el valor.

Los controles de selectores se mantienen: N07/N14 no copian color usado para identificar; N21 no cambia la ciudad Albi por «trabaja en Nébula»; N22 no copia las 325 páginas usadas para identificar; N23 asigna prioridad 2 sin copiar «fase piloto». N01 inicializa el color de una entidad nueva distinta del destino del fact. H05 actualiza Lugo en la entidad correcta. H11 conserva `fecha_firma=2025-01-11` sin alterar el estado. H10 con `fact=null` produce lista vacía. No se alteraron hechos ni sus destinos: la etapa compacta solo propone propiedades.

## Tokens, coste y latencia

Coste conciliado con liquidaciones por response ID. El guard registra un importe conservador con +10% sobre tarifas de texto; no es un cargo facturado de Odyssey. Tokens y latencias provienen de las respuestas del proveedor; duración es por llamada, sin tiempo de preparación del proceso.

| Métrica (37 llamadas) | Vesta original | Vesta compacta | Cambio |
|---|---:|---:|---:|
| Input tokens | 44,202 | 35,257 | -20.2% |
| Cache-hit input tokens | 0 | 0 | — |
| Cache-write input tokens reportados | 33,635 | 12,461 | -63.0% |
| Output tokens | 3,554 | 3,541 | -0.4% |
| Coste liquidado según guard | USD 0.014433 | USD 0.012448 | -13.8% |
| Latencia media | 2.955 s | 2.778 s | -6.0% |
| Latencia mediana | 2.884 s | 2.615 s | -9.3% |
| Rango | 2.223–4.348 s | 1.977–4.935 s | máximo más alto en compacta |
| Suma de duraciones de llamada | 109.324 s | 102.769 s | -6.0% |
| Coste por 1.000 llamadas (extrapolación de esta ronda) | USD 0.3901 | USD 0.3364 | misma base de 37 |

No hubo cache-hit tokens en ninguna ronda. La API reportó menos cache-write input en compacta (12,461 frente a 33,635); por eso la mejora de coste observada no se atribuye a descuentos por cache-hit. El máximo de latencia aumentó aunque media, mediana y suma bajaron.

Al cierre, el ledger tenía USD 6.467500 liquidados, USD 2.250000 en nueve reservas anteriores pendientes y USD 3.282500 disponibles bajo el cap de USD 12. Los 37 recibos liquidados de esta ronda están copiados con sus response IDs en `provider-receipts-vesta-compact.jsonl`.

La proyección previa redujo bytes serializados de input 85.197 → 53.716 (−37,0%) y de schema 50.244 → 34.043 (−32,2%). La reducción medida de tokens de entrada fue menor (−20,2%); bytes no equivalen a tokens.

## Límite

Este es un resultado de la etapa Properties sobre 37 requests congeladas; no prueba una mejora en escritura, persistencia, reload, backlinks, índice o E2E. No cambia el producto y no autoriza otra variante. El manifest histórico permanece intacto; los hashes actuales de runner/tests y outputs están en `vesta-compact-final-checksums.sha256`.
