---
name: odyssey-implement-change
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a implement change.
---

# odyssey-implement-change — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Definir primero un test que describa input, notas previas, propietario y entidades auxiliares, delta físico y replay. Usar componentes separados de búsqueda/escritura, reutilizar puerta común, mantener un solo escritor.

Cambiar el dueño real mínimo; eliminar redundancias probadas, sin ramas por frases, idiomas, casos ni tipos ordinarios. Revisar code path real antes de introducir helpers. No tocar proveedor/DEV/PROD por defecto.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
