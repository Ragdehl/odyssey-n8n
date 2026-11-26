---
name: odyssey-llm-stage
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a llm stage.
---

# odyssey-llm-stage — procedimiento actual

El laboratorio offline autorizado 26/11/2026 no usa proveedor ni cambia etapa/modelo; sus límites están en [documento central](../../../docs/experiments/semantic-reference-lab-20261126.md).

**Dirección pos-MVP aprobada (23/11/2026):** [ADR 0010](../../../docs/decisions/0010-post-mvp-sequential-decomposition.md). Un nuevo descompositor es una etapa FUTURA independiente y no un segundo planificador para cada solicitud simple. Solo después de gate y PoC aprobados se diseñará su prompt/contrato: preservar significado y contexto, producir peticiones autosuficientes y no pasar fragmentos de planes ni IDs ficticios. Skills de prompt y guard siguen aplicando; no editar Luna MVP para resolver la descomposición.

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

**Para CUALQUIER cambio de prompt, aunque NO cambie el modelo, activar primero `odyssey-prompt-design`** (`.codex/skills/odyssey-prompt-design/SKILL.md`). Esta skill cubre el diseño, la reducción de longitud, las contradicciones y los ejemplos; `odyssey-llm-stage` conserva el ámbito de cambio de modelo/etapa y contratos estructurados.

Para cambios del planificador o intérpretes, comparar prompt y parser actuales con contrato aprobado, mantener capacidades dinámicas del NoteSchema y apps; evitar regex/casos especiales. Separar interpretación de READ y respuesta natural posterior.

Si cambia IA, escribir tests de salida estructurada y luego E2E con guard y autorización. No reintroducir IA answerer ni Router histórico **dentro del MVP simple**; el descompositor externo de ADR 0010 es una etapa FUTURA distinta y autorizada en orden. No forzar nombre de tipo para satisfacer una frase.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
