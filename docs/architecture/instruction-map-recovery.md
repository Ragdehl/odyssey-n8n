# Mapa normativo Odyssey — versión de recuperación 14-11-2026

**Actualización normativa 23/11/2026:** [ADR 0010](../decisions/0010-post-mvp-sequential-decomposition.md) fija el próximo gate (10–15 holdouts inéditos, aún no definidos) y el orden posterior: descompositor EXTERNO → ejecución secuencial por el núcleo SIMPLE intacto → Tasks simples → Events simples → Work Sessions → composición. No usar un Router/E3 histórico como alternativa. El motor actual tiene certificación N01–N30 sobre HEAD `11e48f25` + diff `e442afcf`, con N31 SELF intermitente aceptado y N19 defecto menor de espacios. **No mezclar una certificación pasada con otra huella.**

**Regla de generalidad transversal:** [ejecución semántica genérica](generic-semantic-execution.md). Prohibido programar por expresión, orden sintáctico o tipo ordinario; los tipos `managed_by` son excepción funcional de app, no de lenguaje. Aplicar solo a casos aprobados y rechazar parches específicos aunque las pruebas pasen.

## Orden de autoridad

1. Decisión explícita más reciente del usuario y límites de seguridad.
2. `AGENTS.md` raíz, [ADR 0010](../decisions/0010-post-mvp-sequential-decomposition.md) (decisión y orden pos-MVP), [roadmap activo](functional-roadmap.md) y [contrato de MVP simple](odyssey-core-note-mvp-contract.md), cada cual en su ámbito.
3. `config/note-schema.json` (tipos de producto) **o** `tests/fixtures/odyssey-test-note-schema.json` (casos sintéticos): no mezclarlos.
4. `docs/testing/odyssey-note-test-matrix-v2.md` (aprobaciones C históricas de 16/11), más certificación física N01–N30 del 23/11 en la ruta citada por ADR 0010; N31 excluido. Los 10–15 futuros holdouts se diseñarán **en la próxima conversación** y no se exponen anticipadamente; `docs/testing/odyssey-note-contract-review.md` es evidencia histórica.
5. `.agents/skills/odyssey-domain-contract/SKILL.md` y AGENTS locales por carpeta.
6. Skills de proceso, roles de subagentes y auditores: instrumentos, no nuevas reglas de producto.

## Skills de Codex actuales (15)

| Cuándo usarla | Skill |
|---|---|
| Antes de trabajar | `odyssey-start-work` |
| Error o bloqueo funcional | `odyssey-diagnose-first` |
| Implementación | `odyssey-implement-change` |
| Arquitectura y reutilización | `odyssey-generality` |
| Tests y evidencia | `odyssey-verify-change` |
| Gastos OpenAI autorizados | `odyssey-live-provider` |
| Cualquier creación, edición, revisión o simplificación de prompts | `odyssey-prompt-design` |
| Cambio de modelo o etapa IA (complementaria a prompt-design si cambia el prompt) | `odyssey-llm-stage` |
| Informar resultados | `odyssey-results` |
| Corregir skills/contradicciones | `odyssey-skill-steward` |
| Debate de arquitectura | `odyssey-architecture-challenge` |
| Interfaz | `odyssey-ux` |
| DEV con autorización expresa | `odyssey-dev-e2e` |
| PR existente | `odyssey-pr-feedback` |
| Después de merge confirmado | `odyssey-post-merge` |

Todas están bajo `.codex/skills/<name>/SKILL.md`, recuperadas del ref `agent/r0-g01-reviewed-path-finish-20261106` y editadas para no reintroducir Router/R0/E5, tipos eliminados o exigencias de proveedor antiguas.

**Skill de escritura de prompts (21/11/2026):** `odyssey-prompt-design` es obligatoria antes de crear o modificar cualquier prompt, renderizador o ejemplos IA, aunque no cambie de modelo. `odyssey-llm-stage` es complementaria cuando también cambia modelo/etapa. El revisor independiente existente es `generality` en modo solo lectura.

## Agentes y auditoría

`.codex/agents/builder.toml` es el **único escritor**; `generality.toml`, `quality.toml`, `testing.toml`, `performance.toml` definen subagentes para revisar sobre SHA estable en solo lectura. Sus instrucciones y contrato común están en `ops/agent-team/`. No se activa supervisor por restaurar archivos.

## Conflictos reconocidos y tratamiento

- **Decisión más reciente 23/11:** mensajes multifactuales están fuera del **MVP simple actual**, PERO la solución futura aprobada es descomponer con IA en peticiones simples autónomas, y ejecutarlas en orden por el MVP, con persistencia/índice verificados entre pasos. El descompositor no traslada IDs/estado en un bus Router/E3; las Apps se recuperan por separado. No presentar ni crear todavía los 10–15 holdouts.
- **Roadmap antiguo:** la sección histórica de `functional-roadmap.md` describe hitos de la rama anterior (incluidos fallback Sol y DEV/PROD). No puede revocar la nueva sección de recuperación ni ADR 0010.

- `concept`/`journal_entry` ya no son tipos actuales. Los 2 esquemas se validan independientemente. Textos y pruebas del pasado pueden mencionarlos como **historia**, no como nuevos destinos de escritura.
- **Un fact de usuario NO implica una sola nota física.** Calendar Day es propietario de un acontecimiento y una mención singular de `person` nueva puede producir otra nota vacía enlazada. Lo antiguo que prohíbe todo segundo archivo queda obsoleto.
- `Hola` y mensajes 2+ facts fuera de aceptación; READ devuelve contenido, no respuesta generativa natural por otra IA ahora.
- `odyssey_core/calendar_queries.py` contiene ramas legacy de `journal_entry`; no llamarlas código muerto sin evaluar compatibilidad de notas antiguas y tests.
- Cambios sin commit de un answerer en `workflows/odyssey-online.ts` **son anteriores y quedan pendientes, fuera de este contrato**; no desplegar.
- Los documentos de Router/R0/E5 de ramas históricas son evidencia, no instrucciones activas. No traer intacto un runbook que active gasto/DEV/PR.

Resolver contradicciones leyendo las instrucciones vigentes, sin herramientas propias que exijan frases o formatos fijos.

## Procedimientos históricos conservados

Cada skill restaurada contiene ahora `references/legacy-20261106.md` con el texto completo recuperado del 06/11, **expresamente archivado y no normativo**. También se conservaron `docs/archive/legacy-agent-team-README-20261106.md` y `docs/archive/legacy-recovery-AGENTS-20261114.md`. Permiten rescatar técnicas útiles en el futuro sin reactivar instrucciones antiguas.
