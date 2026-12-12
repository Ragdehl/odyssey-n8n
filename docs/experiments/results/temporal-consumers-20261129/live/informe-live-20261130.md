# Evaluación live aislada de Nova + Kronos y Vesta — 30/11/2026

## Alcance y autorización

Se ejecutó la ronda única aprobada en `../autorizacion-live-20261129.md`: Nova sucesora sobre los 41 casos WRITE existentes, seguida de Vesta sucesora sobre los 37 casos elegibles con outputs Nova reales. CLEANROOM, launcher y guard oficiales, lotes de hasta cinco, cero reintentos. No se añadió otro proveedor, matriz, holdout, E2E global, producción ni despliegue.

Las fuentes congeladas Nova Facts V3.4 y Vesta compacta permanecen intactas. Los prompt/schema/config e inputs efectivos usados se preservan en `../payloads-optin-por-caso.json` y `vesta-live-preflight.json`; las huellas por caso y las respuestas raw/parsed están junto a sus reconciliaciones y archivos por lote.

## Resultados de llamada y coste

| Etapa | Casos | JSON parseable | IDs respuesta únicos | Coste liquidado | Input / output tokens | Latencia media / máxima |
|---|---:|---:|---:|---:|---:|---:|
| Nova Facts sucesora | 41 | 41 | 41 | USD 0,020486 | 55.587 / 6.241 | 3,717 / 6,431 s |
| Vesta Properties sucesora | 37 | 37 | 37 | USD 0,012563 | 42.549 / 2.411 | 3,083 / 6,144 s |
| **Total** | **78** | **78** | **78** | **USD 0,033049** | **98.136 / 8.652** | — |

Los 78 response IDs se concilian uno a uno con liquidaciones oficiales, usage y modelo `gpt-5.6-luna`; los 78 payloads conservan `low`, 1400 tokens y `store=false`. No hubo reintentos ni outputs fallidos. El ledger de guard registra 78 reservas y 78 liquidaciones adicionales, sin ampliar el cap.

## Nova Facts — comparación semántica

Las 41 entradas y salidas comparadas con Facts V3.4 están en [`nova-live-reconciliation.json`](nova-live-reconciliation.json); cada fila incluye mensaje, baseline, salida sucesora, hashes y recibo conciliado. Cuatro abstenciones siguen siendo abstenciones comparables (N15, N16, H09, H15); 37 casos proponen hecho o creación válida.

La asociación temporal con Kronos conserva la distinción entre 32 casos sin llamada, N01 con `expressions: []`, y ocho casos con expresiones. Las siete propuestas con día exacto producen fechas Calendar coherentes para H03, N11, N24, N28, N29, N30 y H11. N12 conserva año parcial `2023` como hecho del proyecto y `calendar_date=null`.

Hallazgos semánticos independientes:

- **N05, desviación material:** el mensaje afirma que Nadia presentó el informe Bruma para Nébula. La salida sucesora omite la relación con Nébula y cambia el destino al proyecto; el baseline apunta al documento y preserva el contexto.
- **N02, divergencia de destino:** conserva “Noa participa en Nébula” pero cambia el destino de Noa al proyecto. Ambos son focos posibles; queda como divergencia que requiere adjudicación, no como equivalencia exacta.
- **N08, destino distinto plausible:** “Nadia dirige Nébula” se guarda en el proyecto en vez de Nadia; la relación y los participantes permanecen.
- Las demás diferencias revisadas conservan significado material: reformulaciones de voz/agencia, explicitación del antecedente, SELF renderizado con `Alex Test`, corrección H11 y abstenciones comparables. No se reescribieron prompts tras estas observaciones.

## Vesta Properties — comparación semántica

La reconciliación [`vesta-live-reconciliation.json`](vesta-live-reconciliation.json) conserva para cada caso las respuestas reales Nova consumidas, payload/hash Vesta y comparación con la matriz repetida congelada. Las listas de propiedades coinciden con el baseline en **37/37**: once propuestas no vacías y 26 abstenciones vacías, sin operaciones adicionales. Los detalles de cada caso aparecen en la reconciliación; no se juzga Vesta como autoridad de hecho o destino.

## Verificación y límites

Los tests offline autorizados de contratos, lowering y replay físico en bóveda sintética dieron `29 passed` (última ejecución: 5,28 s). Esos tests no son E2E. Las llamadas actuales son pruebas live aisladas de etapas con fixtures y outputs semánticos; no prueban persistencia real, UI, reload ni replay E2E.

El opt-in de planner sigue apagado por defecto y la composición de producción no fue cableada. No se modificaron Luna, Kronos congelado, otras IAs, NoteSchema activo, guard, proveedor o almacenamiento global. No se cambió ningún prompt tras hallar N05/N02/N08. Auditoría independiente final: Generality dicta Nova FAIL semántico por N05 (N02/N08 son divergencias de destino); Vesta PASS en 37/37 propiedades. Testing da PASS de integridad, hashes, matrices, settings, usage y recibos. Ver [`auditoria-live-20261130.md`](auditoria-live-20261130.md).
