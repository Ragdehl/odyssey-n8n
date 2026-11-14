---
name: odyssey-post-merge
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a post merge.
---

# odyssey-post-merge — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

Solo después de verificar un merge real y con aprobación. Reconciliar rama/HEAD/PR, limpiar únicamente artefactos autorizados.

No borrar worktrees históricos ni desplegar automáticamente DEV/PROD; no activar supervisor por el hecho de cerrar un PR.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
