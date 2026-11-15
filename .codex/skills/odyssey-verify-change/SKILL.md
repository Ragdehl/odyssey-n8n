---
name: odyssey-verify-change
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a verify change.
---

# odyssey-verify-change — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Ejecutar validación NoteSchema producto y tests, tests focalizados de capa, y test de regresión sobre request con ausencia/existencia/ambigüedad, Git, replay. Distinguir `PASS_COMPONENT_ONLY` de E2E navegador real.

No exigir 27/33 pruebas ni cuatro auditores por microcambio. En hitos revisables, auditores independientes Generality, Quality, Testing y Performance en solo lectura sobre SHA estable. Auditoría sin evidencia no da PASS.

**Runner local:** un fallo `pytest: command not found` del Python global NO es un fallo de producto. Antes de bloquear, comprobar venv del worktree o checkout compartido (en el Pi suele existir `../odyssey/.venv/bin/python`), ejecutar `<venv>/bin/python -m pytest` con selección focal y registrar si es componente o E2E. No activar proveedor ni DEV/PROD por encontrar un venv.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
