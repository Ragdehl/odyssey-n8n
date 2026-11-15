---
name: odyssey-skill-steward
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a skill steward.
---

# odyssey-skill-steward — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Cuando una corrección del usuario revela contradicción, buscar en AGENTS, contrato, skills y tests. Resolver el conflicto en la única autoridad; no añadir instrucciones duplicadas que el próximo Codex ignore.

Validar skill-creator y ejecutar scripts/check_instruction_contract.py. No reflotar reglas de Router/R0/E5 ni viejos topes. Versionar cualquier cambio y revisar que sea descubierto.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
