---
name: odyssey-llm-stage
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a llm stage.
---

# odyssey-llm-stage — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

Para cambios del planificador o intérpretes, comparar prompt y parser actuales con contrato aprobado, mantener capacidades dinámicas del NoteSchema y apps; evitar regex/casos especiales. Separar interpretación de READ y respuesta natural posterior.

Si cambia IA, escribir tests de salida estructurada y luego E2E con guard y autorización. No reintroducir IA answerer ni Router en el MVP; no forzar nombre de tipo para satisfacer una frase.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
