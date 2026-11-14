# Odyssey recovery live E2E — resumen (2026-11-14)

## Estado

La ruta real confirmó que el runtime original podía ejecutar y confirmar una actualización en el vault sintético, y permitió encontrar y corregir dos fallos generales de inicialización de contexto y límite de salida contextual. La aceptación completa del MVP **no está alcanzada**: la UI rechaza la forma cruda de respuesta del runtime, la nota diaria de Calendar quedó fuera de Git y los casos SELF/idioma/compuesto no están probados.

Entorno: UI original `http://127.0.0.1:18790/` → n8n aislado `http://127.0.0.1:18878/webhook/odyssey-transport-oct1` → runtime original `172.19.0.1:28777` → vault sintético `/tmp/odyssey-e2e-live-20261114/vault`. No DEV/PROD ni vault personal. La ejecución de tests fue dirigida; no se ejecutaron las suites masivas.

## Evidencia por resultado

| Resultado | Caso | Evidencia |
|---|---|---|
| FUNCIONA parcialmente | C4 update | La frase `Añade a la nota Jardinería que necesita tierra fértil.` produjo `UPDATED`, revisión 2 y commit `6ef654a664b758fb80de8da9ca448babc99a7704`. La UI mostró error genérico; se creó además un Markdown Calendar sin commit. No es PASS E2E. |
| FUNCIONA | C5 y replay C12 | El mismo UUID `web-775c80d7-f9c4-43b1-b2c4-b6015a1c09e5` reproducido por webhook devolvió el mismo commit; no duplicó el hecho, la revisión ni el archivo Calendar. |
| FALLA | C4 UI/contrato | El cuerpo runtime no incluye `kind` ni `message`, campos exigidos por `odyssey_web/client.js`; el chat muestra error y no una confirmación útil. El runtime sí devolvió `completed`. |
| FALLA parcial | C6 ausente | Zafiro no existe y no se escribió. Tras fijar el límite del razonador, runtime devuelve `CANNOT_ANSWER / INCOMPLETE_EVIDENCE`, pero la UI no muestra una respuesta honesta completa. |
| NO PROBADO | C7/C8 SELF | No existe persona canónica sintética ni binding, y el HTTP runtime no expone registro original de self-binding. C8 depende de C7. |
| NO PROBADO | C9/C10/C11 | No se enviaron: se agotó el máximo de cinco reservas nuevas. |
| FUNCIONA parcialmente | C12 Notes/Calendar | Tras recarga, Notes lista Jardinería y Calendar muestra el día con una captura. El worktree queda sucio por el Markdown diario sin seguimiento. |

## Fallo 500 y arreglos

La traza de un proceso sintético instrumentado mostró `ConversationError` porque `recent_context()` intentaba leer un manifest aún inexistente para el actor de aplicación sintético. Se cambió el store para tratar ausencia de transcript como contexto vacío sin escritura, preservando migración legacy y errores de corrupción. Una prueba dirigida cubre esa regresión.

El primer intento de C6 reservó correctamente el planner, pero el proveedor contextual falló antes de otra reserva: el runtime omitía `max_output_tokens`, que el guard requiere para evitar llamadas sin cota. El runtime ahora limita ese selector JSON a 512 tokens. El límite financiero siguió en USD 7; se conservaron recibos y cinco fue el máximo total de nuevas reservas. Se probaron además los límites configurables solo cuando estrechan el tope predeterminado.

## Presupuesto y ejecución

Al inicio: 8 reservas de USD 0.25 y una liquidación de USD 0.00. Al cierre: 13 reservas, una liquidación de USD 0.00, 14 eventos totales; las cinco reservas nuevas suman USD 1.25. No se borró ni liquidó ningún recibo. Se alcanzó el tope de cinco reservas nuevas aunque quedara margen bajo el cap monetario; no se hicieron más llamadas IA.

## Comparación con base

La rama parte del commit `431dbf3050e8ef54bc5467ce4311ec1b53bf6095`, pero no se ejecutaron estos casos contra esa base. No hay comparación funcional medida ni se afirma que la base pase o falle.

## Regresiones dirigidas

Ejecutadas después de la validación E2E final:

- `test_recent_context_is_empty_when_actor_has_no_transcript`: 1 passed.
- `test_production_contextual_default_and_override_keep_medium_reasoning`: 1 passed.
- Tests del guard `-k synthetic_call_limit`: 2 passed.

Estado de cierre: **MVP E2E no aprobado** por contrato browser/runtime, sidecar Calendar sin commit y prerequisitos/llamadas limitadas para SELF y los casos restantes.

## Cierre de Fase 3

| Caso | Resultado legible |
|---|---|
| FUNCIONA | C12 recargó Notes y Calendar desde Markdown en la UI original; el replay del ID C4 al webhook fue idempotente y devolvió el mismo commit. |
| FALLA | C4 confirma el fallo de contrato UI/runtime; C6 no produjo una respuesta completa visible; el Day de Calendar permanece sin seguimiento Git. |
| NO PROBADO | C9 compuesto, C10 generalidad en otro idioma/tema y C11 identidad sin permiso: no enviados por agotamiento del límite de cinco llamadas nuevas. C12 no es PASS integral porque el replay no fue por UI y el vault quedó sucio. |

Presupuesto: cap incremental autorizado USD 7.00 sobre USD 2.00 reservados antes de Fase2. El ledger quedó con 13 reservas (USD 3.25 bruto), una liquidación de USD 0.00 y 14 eventos; el margen aritmético es USD 3.75, pero el límite de cinco llamadas nuevas ya se agotó. No se añadieron llamadas ni se tocó el ledger. C9–C11 no tienen UUID ni respuesta porque no fueron enviados. No se ejecutó test contra `431dbf3050e8ef54bc5467ce4311ec1b53bf6095`; la comparación con esa base es solo el historial declarado, sin resultado funcional atribuido.

SHA del código probado en la validación E2E de Fase2: `51dec037fd29db6a9d895d62b09619032bcce7f9`. No hubo cambio de lógica en Fase3. Las cuatro regresiones dirigidas listadas arriba se ejecutaron después de validar E2E; no se ejecutaron suites masivas adicionales ni auditoría de cierre, que queda pendiente hasta que todos los casos y regresiones pasen.
