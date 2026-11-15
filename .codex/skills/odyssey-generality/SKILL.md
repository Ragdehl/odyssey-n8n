---
name: odyssey-generality
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a generality.
---

# odyssey-generality — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Auditar los caminos de entrada hasta el efecto final. Garantizar que el mismo mecanismo funciona para `person`, `project` y tipos de tests `book`/`vehicle` sin código particular. Calendar sí puede especializarse porque `managed_by` lo justifica.

Buscar duplicidad de resolución y escritores; N:M menciones/referencias no debe implicar N facts. Evaluar creación de identidad vacía y Day propietario en una transacción. Hallazgos concretos con archivo, causa y reparación mínima.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
