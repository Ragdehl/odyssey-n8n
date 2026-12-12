# Kronos compacto — informe de primera ronda

Fecha: 29-11-2026  
Protocolo: `protocolo-autorizado.md`  
Estado: 18/18 llamadas únicas completadas; auditorías independientes pre-live y final PASS.

## Huella y método

Se usaron los 9 casos actuales y los 9 candidatos históricos en el orden aprobado, con sus envelopes originales y sin contexto adicional. Los inputs están en `inputs-frozen.json`; los payloads exactos, configuración y hashes están en `preflight.json`. Prompt: `735aae8014f83e686b3f42ec199d0e8a0d735a0118a6a754943fab808cb4bb5d`. Schema: `ebfb19d752bb59bb84625cefd8f1aa9f819649ccf423cf8912ba314153b20363`. Hash del freeze de inputs: `72a20c4c05801bf287aa2678f4516c9fc1503323171fccf89a8586b4ed72e06c`.

Configuración: `gpt-5.6-luna`, esfuerzo `low`, máximo 2048 tokens de salida, `store=false`, cero reintentos. Se hicieron cuatro lotes seriales (5, 5, 5 y 3). El guard oficial permaneció activo; cada llamada tiene reserva y liquidación correlacionadas por `response_id` en `receipt-reconciliation.json`. El SDK Python `openai` no está instalado en el entorno limpio del launcher; para ejecutar el mismo payload se usó `urllib` pasando por la interceptación oficial existente del guard. No se modificó el guard ni se omitió. Dos fallos de arranque previos a la primera llamada no contactaron al proveedor ni crearon reservas; se corrigió el entorno temporal y no se repitió ningún caso.

Todas las llamadas devolvieron JSON parseable: 18 IDs de respuesta únicos, 18 reservas y 18 recibos liquidados. Uso: 10.119 tokens de entrada y 4.169 de salida; latencia media 5,045 s, máxima 10,852 s. Coste liquidado conservador del guard: USD 0,007739. Saldo verificado antes: USD 1,849571 disponibles; después: USD 1,841832. El saldo retenido quedó en USD 3,50. Las respuestas crudas y parseadas completas están en `responses.jsonl`.

## Evaluación caso por caso

La clasificación es una evaluación semántica manual, no un validador. No se impusieron reglas de orden, número de expresiones, forma ISO ni coherencia entre campos. Los casos históricos se informan aparte y no reciben adjudicación nueva.

| Caso | Grupo | Resultado temporal | Evaluación |
|---|---|---|---|
| N01 | Actual | Sin expresiones; no inventa fecha para una frase sin tiempo. | Correcto razonable |
| N11 | Actual | “Ayer” → 2026-11-13; entrega sin hora. | Correcto razonable |
| N12 | Actual | Inicio de Nébula en 2023; precisión de año. | Correcto razonable |
| N24 | Actual | Firma → 2024-06-12; no inventa hora ni zona. | Correcto razonable |
| N28 | Actual | Reparación “ayer” → 2026-11-13; sin hora. | Correcto razonable |
| N29 | Actual | “Anteayer” → 2026-11-12. | Correcto razonable |
| N30 | Actual | “Hace tres días” → 2026-11-11; sin hora. | Correcto razonable |
| H03 | Actual | “El lunes pasado” → 2026-11-09. | Correcto razonable |
| H11 | Actual | Conserva la negación del día 8 sin mes/año y la corrección a 2025-01-11. | Correcto razonable |
| router-v2-unresolved | Histórico sin nueva adjudicación | Deseo de volver a Lyon “algún día”; futuro no fechado, normalizado como null. | Correcto razonable |
| router-v2-planned-day | Histórico sin nueva adjudicación | “Mañana” desde 2026-10-04 → 2026-10-05. | Correcto razonable |
| router-v2-multiple-expressions | Histórico sin nueva adjudicación | Ayer → 2026-10-03 y hoy → 2026-10-04, asociados a Ana y Luis. | Correcto razonable |
| router-v2-exact-datetime | Histórico sin nueva adjudicación | Mañana a las 15:00 → 2026-10-05T15:00:00+02:00. | Correcto razonable |
| router-v2-date-range | Histórico sin nueva adjudicación | Enero–marzo de 2025 conserva los meses y la inclusión en `meaning`; no inventa días. | Correcto razonable |
| router-core-v1-relational-datetime | Histórico sin nueva adjudicación | Encuentro con el amigo mañana a las 15:35 → 2026-10-05T15:35:00+02:00. | Correcto razonable |
| router-core-v1-multiple-scope | Histórico sin nueva adjudicación | Separa mañana, ayer y hoy para convivencia, Ana y Luis. | Correcto razonable |
| router-core-v1-day-event | Histórico sin nueva adjudicación | Llegada del fontanero mañana a las 15:35 → 2026-10-05T15:35:00+02:00. | Correcto razonable |
| router-core-v1-qualified-entity-date | Histórico sin nueva adjudicación | Extrae hoy para la cena y además fecha desde hoy para la preferencia del hijo. | Desviación material: el inicio fechado de la preferencia no está respaldado; además representa “hoy” con inicio y fin iguales pese a que el prompt define un valor puntual como `start` con `end=null`. |

En los nueve casos actuales, las fechas/ausencia de fecha coinciden con el baseline `occurred_at` de Luna V5 registrado en la matriz. Esto solo compara esos valores temporales y no certifica equivalencia general con V5. Los nueve históricos son controles semánticos de candidatos existentes, sin alterar adjudicaciones antiguas.

## Luna B compacta

`luna-b-compacta-propuesta.txt` elimina exactamente dos instrucciones temporales repetidas de la propuesta B previa y conserva la sección `Temporal meaning`. El schema B original queda sin modificar; no se probó ni se llamó a Luna B. El contenido de la propuesta es preparatorio y no cambia ningún prompt activo.

## Límites

La ronda es una evaluación aislada de Kronos, no integración, prueba E2E ni certificación del producto. No se añadieron validadores, casos, reglas por frase ni cambios activos. Se conserva la desviación de `router-core-v1-qualified-entity-date` para decisión posterior; no se corrigió ni se repitió.
