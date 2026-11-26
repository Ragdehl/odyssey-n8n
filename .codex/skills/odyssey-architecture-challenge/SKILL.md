---
name: odyssey-architecture-challenge
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a architecture challenge.
---

# odyssey-architecture-challenge — procedimiento actual

La alternativa experimental autorizada 26/11/2026 y sus límites se registran únicamente en [documento central](../../../docs/experiments/semantic-reference-lab-20261126.md); no implica decisión de integrar ni contradice ADR 0010.

**Dirección pos-MVP aprobada (23/11/2026):** [ADR 0010](../../../docs/decisions/0010-post-mvp-sequential-decomposition.md). La alternativa elegida frente al Router histórico es un descompositor de IA separado, que entregue mensajes simples autónomos al MVP en orden y confirme cada efecto antes del siguiente. Auditar el límite entre interpretación y persistencia; no proponer bus E3, reconstrucción de planes transversales ni cambios en Core al integrar Tasks/Events. El siguiente gate es holdout inédito, no implementar la arquitectura hoy.

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Ante cambios importantes, separar hecho observable, opción de producto y propuesta de implementación. Buscar decisiones posteriores al 01-10 en ramas de Git, pero subordinarlas al contrato 14-11.

Revisar costes de alternativas, reutilización de Notes/Calendar/Core y compatibilidad de bóvedas. **No proponer el Router antiguo ni migración DEV/PROD** por una pregunta sobre una nota; **sí está aprobado como diseño FUTURO el descompositor externo de ADR 0010**, sin implementarlo antes del gate.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
