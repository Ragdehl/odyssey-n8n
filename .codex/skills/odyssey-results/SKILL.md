---
name: odyssey-results
description: Informar resultados Odyssey según su evidencia, etapa, huella y límites reales.
---

# Odyssey — resultados e informes

Reportar la cola SQLite de sesión 454632 y sus 85 PASS como evidencia aislada conservada, no como integración. Para el addendum pre-Atlas de ADR 0011, distinguir estructura de preparación probada, caller integrado, ejecución/visibilidad física y certificación final; indicar con precisión qué fronteras siguen sin cablear.

Seguir el vocabulario de estado y mapa de evidencia de [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md). No repetir el mapa completo; señalar dónde están los contratos y recibos.

Separar claramente:

- resultado de modelo/etapa aislada;
- lowering o efecto funcional observado;
- auditoría independiente de esa misma huella;
- E2E físico y certificación (si existen).

Informar input/config efectivo, prompt/schema/modelo congelados o mutables, outputs raw/parsed, explicación, métricas/recibos observados, archivos/IDs/facts afectados, enlaces/backlinks, Markdown/Git, reload y replay cuando apliquen. Coste/latencia solo como cifras observadas o hipótesis identificadas; no convertir estimaciones en resultados.

La explicación de Nova es breve y diagnóstica, sin autoridad para seleccionar destino, enlazar identidad, validar una operación o controlar consumidores downstream.

Si el cambio modifica una IA o su output, incluir en el informe natural los consumidores downstream directos/indirectos afectados, campos/semánticas, pérdida/compatibilidad y adaptación mínima; distinguir ruta integrada de prevista. No usar una plantilla obligatoria ni crear un gate.

Aceptar equivalencia semántica razonable, conservar evaluaciones originales y documentar adjudicaciones del usuario aparte. No deduplicar resultados ni redefinir oráculos retrospectivamente. Un informe histórico no certifica otra huella. Holdouts nuevos permanecen reservados al E2E final, no exponerlos anticipadamente en prompts o materiales de implementación.

El laboratorio aislado tiene su propio [documento central](../../../docs/experiments/semantic-reference-lab-20261126.md); Kronos tiene el [diseño general](../../../docs/experiments/results/kronos-temporal-20261129/diseno-kronos.md) y una primera ronda compacta de proveedor aislada con su [informe](../../../docs/experiments/results/kronos-compact-20261129/informe-primera-ronda.md) y [conciliación de recibos](../../../docs/experiments/results/kronos-compact-20261129/receipt-reconciliation.json). No existe caller de producto ni integración; la separación Kronos/Luna sigue propuesta.

Para la cola aprobada 30/11, distinguir pruebas deterministas del módulo SQLite de su conexión real a `RuntimeComposition`/planner/Atlas. No declarar que se aceptan concurrentemente entradas del producto ni que una búsqueda ve físicamente un write hasta verificar esos callers y el índice. La cola no implica exactly-once.
