---
name: odyssey-start-work
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a start work.
---

# odyssey-start-work — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Antes de cualquier trabajo de código o auditoría, verificar rama, HEAD, worktree y agentes activos. Leer contrato normativo actual; no asumir que una rama posterior a octubre es producción. No tocar archivos con cambios ajenos. El usuario ha autorizado el supervisor MVP autónomo el 15/11/2026; sus límites están en `ops/agent-team/autonomous-mvp-policy.md`. No arrancar un segundo supervisor ni reactivar el runner histórico R0.

Comprobar: `git status -sb`, `git log -1`, NoteSchema de producto/test, procesos Codex, límites de DEV/PROD. Identificar objetivo exacto y oráculo aprobado. No iniciar una auditoría completa para un simple error.

**Entorno de pruebas:** antes de declarar que falta pytest, localizar el ejecutable Python del venv de esta rama o de un checkout hermano existente (p. ej. `../odyssey/.venv/bin/python -m pytest` en este dispositivo). No instalar dependencias ni ejecutar toda la suite por defecto; preferir tests offline focales y documentar el intérprete utilizado.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
