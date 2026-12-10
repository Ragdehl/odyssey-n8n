---
name: odyssey-verify-change
description: Verificar un cambio Odyssey en el alcance y etapa reales, distinguiendo etapa aislada, efecto físico, E2E y certificación.
---

# Odyssey — verificación de cambio

Para cambios de cola/preparación, seguir el addendum vigente de ADR 0011: probar la fase aislada, la frontera sin vault, el paralelismo con inputs listos, FIFO durable, READ→WRITE/WRITE→READ, visibilidad antes de la siguiente búsqueda, dependencias/error y estados inciertos. No llamar integración a pruebas de `OperationQueue` sin caller de `RuntimeComposition`; no certificar UI/n8n/Writer físico desde pruebas in-process.

Aplicar [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md) y su mapa de evidencia. Acordar qué productor/output y qué consumidor se verifican. No trasladar resultado de una etapa aislada a integración.

- Consultar primero [documentación oficial de evaluaciones de OpenAI](https://developers.openai.com/api/docs/guides/evaluation-best-practices) y sus herramientas pertinentes antes de inventar infraestructura de tests o trazas. Reusar lo existente si es suficiente; no migrar por principio ni convertir evaluación en gate de producto.
- Reutilizar contratos/casos existentes pertinentes y esquema inyectado. No crear holdout ni casos nuevos fuera de la E2E final.
- Cambiar una variable por ciclo y repetir el mismo input/configuración al evaluar estabilidad. Ejecutar el lote autorizado completo y registrar todas las salidas; no detenerse al primer caso malo.
- Al evaluar Nova Facts, usar la regla vigente de ADR 0011 (primera entidad con binding usable; SELF para sujeto implícito; Calendar gestionado prevalece), y no los criterios sustituidos de foco semántico. Explanation no determina PASS ni destino. Comprobar conservación de significado, ambigüedad, temporalidad y enlaces sin convertir los casos de regresión en ejemplos ni oráculos textuales.
- Diferenciar salida semántica, validación de contrato, búsqueda, lowering, escritura Markdown/Git, backlinks, recarga, replay, revisión independiente y certificación de una huella. Un unit test/mock no es E2E.
- Evaluar las etapas integradas con llamadas reales en proceso, casos conocidos, fixtures/contexto y búsqueda sintéticos; registrar entradas, salidas, explanation/evidence progresivamente. No arrancar runtime HTTP ni n8n, no exigir UI, Writer, Git, persistencia/reload/replay para esta batería. Hacer la campaña física completa una sola vez al final antes de DEV; distinguir evidencia de cadena IA de certificación E2E. No añadir validadores, frameworks ni gates.
- El mismo `request_id` y mensaje permite verificar replay idempotente; no confundirlo con deduplicación/reconciliación de hechos.
- Aplicar la regla obligatoria **Evaluación TRACS por consecuencias** de `AGENTS.md`: revisar inputs/prompts efectivos, esquema/fixture, resultados de las etapas, efectos y feedback. Distinguir falsedad/pérdida no comunicada de abstención segura, mejora de autonomía o decisión de producto; conservar oráculos históricos sin imponer expectativas sustituidas. Para READ inspeccionar `atlas_context` y `apolo` del plan antes de declarar falta de evidencia; no confundir evidencia semántica con UI/E2E.
- Aplicar la decisión de tipos del 10/12/2026 (19:22) en AGENTS.md: una nota auxiliar genérica respaldada por una mención real y permitida por NoteSchema no es KO por el mero hecho de ser auxiliar o no solicitada de manera independiente. Evaluar la identidad, significado, permisos y restricciones efectivas del tipo; no inventar requisitos de fecha en Event si son opcionales. La conveniencia de crear menos notas es una mejora de precisión/autonomía posterior.
- Reportar incertidumbres y fallos de producto/fixture/infraestructura por separado. No reintentar para ocultar fallos ni cambiar oráculos para obtener PASS.

Usar solo entorno sintético/autorizado, proveedor con autorización vigente y controles nativos. READ E2E y nuevos límites se califican por su propia evidencia, no por inferencia desde WRITE.

## Cola de operaciones aprobada (30/11/2026)

Para pruebas deterministas, cubrir recepción antes de preparación, dos mensajes intercalados, preparación fuera de orden, nueva entrada durante ejecución, FIFO, prioridades justificadas, dependencias con resultado real, búsqueda posterior a escritura visible, READ tras WRITE, atención/error sin bloquear independientes, reinicio e idempotencia. Dobles sintéticos en proceso no certifican el caller runtime, el índice físico ni UI/n8n; indicar cada frontera aún no conectada. Conservar evidencia live anterior; no gastar API en semántica determinista de la cola.
