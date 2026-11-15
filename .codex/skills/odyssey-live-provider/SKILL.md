---
name: odyssey-live-provider
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a live provider.
---

# odyssey-live-provider — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Solo llamadas con autorización explícita vigente y guard sintético; no leer secretos ni cambiar EnvironmentFile. Confirmar saldo como gasto liquidado + reservas NO liquidadas; nunca sumar reservas brutas ya conciliadas.

Usar la envoltura existente de tests/recovery_provider_guard, guardar respuesta/uso/coste, y frenar ante presupuesto real agotado. No repetir por error de fixture o presentación. Solo CLEANROOM, jamás proveedor en DEV/PROD sin autorización.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
