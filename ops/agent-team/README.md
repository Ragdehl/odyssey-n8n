# Odyssey — equipo de agentes, recuperación 14-11-2026

**Dirección y método vigentes (29/11/2026):** [ADR 0011](../../docs/decisions/0011-stage-responsibilities-and-methodology.md) y [mapa de etapas](../../docs/architecture/instruction-map-recovery.md). ADR 0010 sigue vigente contra Router/E3 y a favor de descomposición solo de mensajes complejos; su gate único previo de 10–15 casos y orden fijo de Apps se sustituyeron. Holdouts nuevos se reservan para el E2E final. La documentación del equipo no autoriza integración por sí sola.

**Regla de generalidad transversal:** [ejecución semántica genérica](../../docs/architecture/generic-semantic-execution.md). Prohibido programar por expresión, orden sintáctico o tipo ordinario; los tipos `managed_by` son excepción funcional de app, no de lenguaje. Aplicar solo a casos aprobados y rechazar parches específicos aunque las pruebas pasen.

**Estado:** cinco roles recuperados de la rama histórica `agent/r0-g01-reviewed-path-finish-20261106` y adaptados a [ADR 0011](../../docs/decisions/0011-stage-responsibilities-and-methodology.md) y el [contrato de dominio](../../docs/architecture/odyssey-core-note-mvp-contract.md). R0 no se reactiva. No crear supervisores, validadores semánticos, plantillas ni ciclos propios; usar Goal/permisos nativos de Codex. [Política simplificada](autonomous-mvp-policy.md). Conservar DEV/PROD, controles de acceso y guard API vigente.

## Roles disponibles: un implementador y cuatro perfiles de auditoría

- `builder.md` y `.codex/agents/builder.toml`: **único escritor**. Sigue interfaces y estado de etapa de ADR 0011; productor/consumidor y contrato se comprueban antes de cambiar un campo.
- `generality.md` y `.codex/agents/generality.toml`: revisor de generalidad, duplicaciones y rutas activas.
- `quality.md` y `.codex/agents/quality.toml`: revisor de identidad, permisos, fact en Calendar, atomicidad y Git/replay.
- `testing.md` y `.codex/agents/testing.toml`: revisor de NoteSchema independiente, precondiciones y evidencia E2E.
- `performance.md` y `.codex/agents/performance.toml`: revisor de coste, código innecesario y rendimiento.

Los perfiles describen auditores; el sandbox efectivo depende del host. La auditoría independiente solicitada debe ejecutarse en sesión read-only real. Elegir Generality/Quality/Testing/Performance por riesgo e hito, no hacer las cuatro revisiones por microcambio. Revisores no escriben ni despliegan.

Cada auditor revisa las evidencias disponibles de la misma versión y explica en lenguaje natural qué se ha demostrado y qué sigue pendiente. No se exige un esquema JSON, campos de texto exactos ni plantillas; distinguir pruebas físicas de interpretaciones.

## Flujo

1. Consultar el mapa de etapas para objetivo, inputs/outputs reales, consumidor, schema/contexto y estado de evidencia; definir quién decide cada campo.
2. Aislar cambios por etapa, una variable por iteración; congelar inputs/configuración y repetir casos existentes para medir estabilidad. El schema sintético se inyecta donde corresponda.
3. Tras estabilizar etapas, integrar por autorización. Ejecutar primero E2E de regresión conocida y después holdout ciego/rendimiento final, con efectos físicos y replay; no usar prueba de componente como E2E.
4. Codex hace de escritor y los revisores pertinentes auditan en solo lectura. Usuario conserva decisiones de semántica/adjudicación. Corregir mecanismos compartidos con evidencia, sin ramas por caso.

El supervisor histórico `scripts/odyssey_agent_cycle.py`, los 27/33 casos, R0/E5, viejo modelo de costes, aprobación de DEV y antiguos informes **no son contratos activos**. Fuentes históricas permanecen en Git; no recuperar scripts ni activar gastos/despliegues sin autorización aplicable.

**Estado de integración:** los 5 TOML pasan parseo con `tomllib` y el CLI instalado tiene `multi_agent` estable, pero **no se ha ejecutado una prueba de spawn nativo de estos perfiles nuevos**. No presentarlo como revisor funcionalmente validado hasta realizar esa comprobación con permisos read-only.
