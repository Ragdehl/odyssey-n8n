# Recuperación pre-Router: casos E2E de mensajes (14 noviembre 2026)

## Alcance y entorno

Prueba desde el webhook n8n original `POST /webhook/odyssey-transport-oct1` al runtime sintético aislado, con proveedor IA real y el guard de presupuesto activo. Runtime health: `HTTP 200` en `http://172.19.0.1:28777/healthz`. n8n respondió por `127.0.0.1:18878`. No se usaron DEV/PROD, sus credenciales ni vaults personales. No se probó navegador/UI.

El inventario Markdown del vault sintético `/tmp/odyssey-pre-router-stage1-20261113/vault` fue cero antes del primer mensaje y continuó en cero tras él. La ausencia inicial de notas se registra como prerrequisito, no como fallo de búsqueda.

## Casos

| Caso | Mensaje | Notas previas | ID | Resultado de producto | Evidencia física | Reserva | Fixture |
|---|---|---:|---|---|---|---:|---|
| A | `Crea una nota nueva titulada Jardinería con el contenido: Las plantas necesitan agua y luz.` | 0 | `aa6f21c3-b8df-4959-bb3a-2a7bfac9cea8` | HTTP 200; `status=needs_attention`, `product_outcome=CANNOT_ANSWER`, `product_reason=UNREPRESENTABLE_REQUEST`, `clarification_code=UNREPRESENTABLE_REQUEST`. No es éxito. | `affected_stable_note_ids=[]`, `actions=[]`; vault quedó con 0 Markdown. Un único llamado de planner completado (`gpt-5.6-luna`), sin reintento. | USD 0.25 reservado; costo asentado por guard: USD 0.00. | No |
| B | Lectura “¿Qué dice la nota Jardinería?” | No ejecutado: sigue habiendo 0 notas. | — | — | — | USD 0 | No |
| C | Actualización “Añade a la nota Jardinería que necesita tierra fértil.” | No ejecutado: sigue habiendo 0 notas. | — | — | — | USD 0 | No |
| D | Consulta deliberadamente inexistente | No ejecutado. | — | — | — | USD 0 | No |

No se sembró fixture: la preparación no era necesaria para documentar el fallo de creación, y no había una nota real que habilitara B o C.

## Evidencia y gasto

La única petición A se envió una vez. Su respuesta completa incluyó `HTTP 200` y el resultado de producto citado arriba; verificar solo el código HTTP habría dado una conclusión incorrecta. No hubo escritura Markdown, no se hizo replay por tratarse de una creación fallida y no se repitió la petición.

El ledger append-only terminó con reservas acumuladas de USD 1.25 y settlements de USD 0.00: cinco reservas existentes de USD 0.25 más la nueva reserva de este caso. Retención conservadora USD 1.25; margen restante frente al tope incremental USD 2.00: USD 0.75. No se liberó ni reinició ninguna reserva. Las llamadas facturables consumidas en este turno: una.

## Conclusión

A no funciona en esta ejecución real: el planificador interpretó la petición, pero la elevó como `UNREPRESENTABLE_REQUEST` y no creó la nota. B, C y D quedan sin evaluar por ausencia de notas; esto no constituye un fallo de lectura. No se afirma PASS de UI ni funcionalidad E2E completa.
