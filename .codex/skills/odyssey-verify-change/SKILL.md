---
name: odyssey-verify-change
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a verify change.
---

# odyssey-verify-change — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

Ejecutar validación NoteSchema producto y tests, tests focalizados de capa, y test de regresión sobre request con ausencia/existencia/ambigüedad, Git, replay. Distinguir `PASS_COMPONENT_ONLY` de E2E navegador real.

No exigir 27/33 pruebas ni cuatro auditores por microcambio. En hitos revisables, auditores independientes Generality, Quality, Testing y Performance en solo lectura sobre SHA estable. Auditoría sin evidencia no da PASS.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
