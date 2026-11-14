---
name: odyssey-dev-e2e
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a dev e2e.
---

# odyssey-dev-e2e — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**No ejecutar sin autorización nueva de DEV**. Para pruebas actuales usar exclusivamente UI original contra CLEANROOM sintético, runtime con schema de tests y vault temporal.

Comprobar navegador→n8n→runtime→IA cuando proceda→Markdown/Git→recarga. Guardar antes/después, replay, permisos, coste. No interpretar un HTTP200 como PASS.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
