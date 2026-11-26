---
name: odyssey-skill-steward
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a skill steward.
---

# odyssey-skill-steward — procedimiento actual

**Dirección pos-MVP aprobada (23/11/2026):** [ADR 0010](../../../docs/decisions/0010-post-mvp-sequential-decomposition.md). La ADR 0010 es la fuente canónica de la NUEVA decisión: holdout de 10–15 casos inéditos en el próximo mensaje, descompositor externo más ejecución por MVP simple secuencial, Tasks/Events/Work Sessions después. El alcance 'fuera del MVP simple' no es prohibición futura. Si roadmap, contrato o skills antiguos dicen Router/E3 activo o ausencia de E2E, actualizarlos por referencia a la ADR y marcar historia; no duplicar contratos ni crear validadores nuevos.

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Cuando una corrección del usuario revela contradicción, buscar en AGENTS, contrato, skills y tests. Resolver el conflicto en la única autoridad; no añadir instrucciones duplicadas que el próximo Codex ignore.

Revisar coherencia de instrucciones directamente; no crear ni ejecutar validadores estructurales por textos fijos. No reflotar reglas de Router/R0/E5 ni viejos topes. Versionar cualquier cambio y revisar que sea descubierto.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
