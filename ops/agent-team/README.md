# Odyssey — equipo de agentes, recuperación 14-11-2026

**Regla de generalidad transversal:** [ejecución semántica genérica](../../docs/architecture/generic-semantic-execution.md). Prohibido programar por expresión, orden sintáctico o tipo ordinario; los tipos `managed_by` son excepción funcional de app, no de lenguaje. Aplicar solo a casos aprobados y rechazar parches específicos aunque las pruebas pasen.

**Estado:** cinco roles recuperados de la rama histórica `agent/r0-g01-reviewed-path-finish-20261106` y actualizados a [contrato vigente](../../docs/architecture/odyssey-core-note-mvp-contract.md). El supervisor antiguo R0 no se reactiva. El usuario autorizó el 15/11/2026 un supervisor **nuevo limitado al MVP aprobado**, descrito en [política autónoma](autonomous-mvp-policy.md), sin cambiar el alcance de DEV/PROD ni el presupuesto previo.

## Roles disponibles: un implementador y cuatro perfiles de auditoría

- `builder.md` y `.codex/agents/builder.toml`: **único escritor**. Implementa solo pruebas cuyo resultado haya sido aceptado; cambia el dueño genérico de la función, no el caso particular.
- `generality.md` y `.codex/agents/generality.toml`: revisor de generalidad, duplicaciones y rutas activas.
- `quality.md` y `.codex/agents/quality.toml`: revisor de identidad, permisos, fact en Calendar, atomicidad y Git/replay.
- `testing.md` y `.codex/agents/testing.toml`: revisor de NoteSchema independiente, precondiciones y evidencia E2E.
- `performance.md` y `.codex/agents/performance.toml`: revisor de coste, código innecesario y rendimiento.

Los perfiles TOML son subagentes nativos de Codex (documentación oficial: https://learn.chatgpt.com/docs/agent-configuration/subagents). **Los subagentes heredan permisos del padre**: sus archivos TOML no imponen sandbox de solo lectura. **No lanzar un subagente de auditoría desde un padre writable y asumir que es read-only.** Para auditoría independiente, abrir una sesión Codex SEPARADA con `codex exec -s read-only` o iniciar el padre en sandbox read-only antes de delegar; mantener esa política durante toda la revisión. Elegir los revisores pertinentes al hito, sin imponer las cuatro revisiones por cada microcambio. Los roles de revisión NUNCA deben editar ni desplegar.

Se preserva el esquema común `review.schema.json` (verdict pass/fail/blocked, findings con path/reason/action/severity/actionability, evidence y audit_scope con SHA). Cada auditor revisa la misma instantánea y devuelve hallazgos verificables, distinguiendo diagnóstico de hipótesis.

## Flujo

1. Usuario/coordinador validan **casos y vault inicial**: un fact puede necesitar Calendar Day y nota de identidad tipada vacía. El schema de test se inyecta explícitamente.
2. Solo Builder escribe; usa tests focales y confirma cambio físico Markdown/Git, sin duplicar resolutores o escritores.
3. Revisores read-only auditan un **hito ya demostrado**, no cada línea. Pruebas de componente y E2E de navegador no son equivalentes.
4. Los fallos se corrigen por mecanismo general y se vuelve a demostrar el efecto. No permitir que el revisor redefina la especificación.

El supervisor histórico `scripts/odyssey_agent_cycle.py`, los 27/33 casos, R0/E5, viejo modelo de costes, la aprobación de DEV y antiguos informes de auditoría **no son contratos activos**. Sus fuentes permanecen en Git; no recuperar los scripts ejecutables ni activar gastos/despliegues sin un plan nuevo.

**Estado de integración:** los 5 TOML pasan parseo con `tomllib` y el CLI instalado tiene `multi_agent` estable, pero **no se ha ejecutado una prueba de spawn nativo de estos perfiles nuevos**. No presentarlo como revisor funcionalmente validado hasta realizar esa comprobación con permisos read-only.
