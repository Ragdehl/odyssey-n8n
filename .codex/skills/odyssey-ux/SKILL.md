---
name: odyssey-ux
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a ux.
---

# odyssey-ux — procedimiento actual

**Dirección pos-MVP aprobada (23/11/2026):** [ADR 0010](../../../docs/decisions/0010-post-mvp-sequential-decomposition.md). Las mejoras de Notes/Calendar UI históricas pueden recuperarse según gates sin imponer Router. Tasks y Events vuelven como capacidades simples por separado; el descompositor futuro solo prepara instrucciones, no decide UI, estado o almacenamiento. No describir esas Apps como ya recuperadas en la rama.

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Solo si el usuario pide interfaz o una prueba falla en presentación; verificar Notes/Calendar y chat original sin inventar estado de backend.

READ en MVP muestra contenido real, sin IA redactora adicional; marcadores técnicos son un asunto de presentación a documentar. No reescribir transporte/core para arreglar estética sin evidencia.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
