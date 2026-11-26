---
name: odyssey-diagnose-first
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a diagnose first.
---

# odyssey-diagnose-first — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

**Antes de reproducir**, leer los resultados y trazas existentes por request_id y encontrar el primer fallo real. Las notas sintéticas de CLEANROOM se pueden inspeccionar directamente; no inventar campos de error, wrappers, validadores ni instrucciones adicionales.

Reproducir error con frase literal, estado inicial y esquema inyectado; identificar capa exacta: interpretación, Temporal, resolver identidad, Calendar/Notes, Core, Markdown/Git, n8n o presentación. Buscar ya-existente antes de proponer otro mecanismo.

No confundir 1 fact con 1 fichero; una referencia tipada ausente puede requerir crear nota vacía. No atribuir a Core una fixture inválida ni llamar error a no-creación legítima.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
