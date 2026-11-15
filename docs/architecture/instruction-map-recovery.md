# Mapa normativo Odyssey — versión de recuperación 14-11-2026

**Regla de generalidad transversal:** [ejecución semántica genérica](generic-semantic-execution.md). Prohibido programar por expresión, orden sintáctico o tipo ordinario; los tipos `managed_by` son excepción funcional de app, no de lenguaje. Aplicar solo a casos aprobados y rechazar parches específicos aunque las pruebas pasen.

## Orden de autoridad

1. Decisión explícita más reciente del usuario y límites de seguridad.
2. `AGENTS.md` raíz y [contrato de MVP](odyssey-core-note-mvp-contract.md).
3. `config/note-schema.json` (tipos de producto) **o** `tests/fixtures/odyssey-test-note-schema.json` (casos sintéticos): no mezclarlos.
4. `docs/testing/odyssey-note-test-matrix-v2.md` (matriz **parcialmente validada**; cada caso conserva su estado individual y los comentarios no sustituyen una aprobación formal); `docs/testing/odyssey-note-contract-review.md` es evidencia histórica, no oráculo actual.
5. `.agents/skills/odyssey-domain-contract/SKILL.md` y AGENTS locales por carpeta.
6. Skills de proceso, roles de subagentes y auditores: instrumentos, no nuevas reglas de producto.

## Skills de Codex recuperadas (14)

| Cuándo usarla | Skill |
|---|---|
| Antes de trabajar | `odyssey-start-work` |
| Error o bloqueo funcional | `odyssey-diagnose-first` |
| Implementación | `odyssey-implement-change` |
| Arquitectura y reutilización | `odyssey-generality` |
| Tests y evidencia | `odyssey-verify-change` |
| Gastos OpenAI autorizados | `odyssey-live-provider` |
| Cambios de prompts/modelos | `odyssey-llm-stage` |
| Informar resultados | `odyssey-results` |
| Corregir skills/contradicciones | `odyssey-skill-steward` |
| Debate de arquitectura | `odyssey-architecture-challenge` |
| Interfaz | `odyssey-ux` |
| DEV con autorización expresa | `odyssey-dev-e2e` |
| PR existente | `odyssey-pr-feedback` |
| Después de merge confirmado | `odyssey-post-merge` |

Todas están bajo `.codex/skills/<name>/SKILL.md`, recuperadas del ref `agent/r0-g01-reviewed-path-finish-20261106` y editadas para no reintroducir Router/R0/E5, tipos eliminados o exigencias de proveedor antiguas.

## Agentes y auditoría

`.codex/agents/builder.toml` es el **único escritor**; `generality.toml`, `quality.toml`, `testing.toml`, `performance.toml` definen subagentes para revisar sobre SHA estable en solo lectura. Sus instrucciones y contrato común están en `ops/agent-team/`. No se activa supervisor por restaurar archivos.

## Conflictos reconocidos y tratamiento

- `concept`/`journal_entry` ya no son tipos actuales. Los 2 esquemas se validan independientemente. Textos y pruebas del pasado pueden mencionarlos como **historia**, no como nuevos destinos de escritura.
- **Un fact de usuario NO implica una sola nota física.** Calendar Day es propietario de un acontecimiento y una mención singular de `person` nueva puede producir otra nota vacía enlazada. Lo antiguo que prohíbe todo segundo archivo queda obsoleto.
- `Hola` y mensajes 2+ facts fuera de aceptación; READ devuelve contenido, no respuesta generativa natural por otra IA ahora.
- `odyssey_core/calendar_queries.py` contiene ramas legacy de `journal_entry`; no llamarlas código muerto sin evaluar compatibilidad de notas antiguas y tests.
- Cambios sin commit de un answerer en `workflows/odyssey-online.ts` **son anteriores y quedan pendientes, fuera de este contrato**; no desplegar.
- Los documentos de Router/R0/E5 de ramas históricas son evidencia, no instrucciones activas. No traer intacto un runbook que active gasto/DEV/PR.

Para auditar este mapa antes de editar instrucciones, ejecutar `python3 scripts/check_instruction_contract.py`.

## Procedimientos históricos conservados

Cada skill restaurada contiene ahora `references/legacy-20261106.md` con el texto completo recuperado del 06/11, **expresamente archivado y no normativo**. También se conservaron `docs/archive/legacy-agent-team-README-20261106.md` y `docs/archive/legacy-recovery-AGENTS-20261114.md`. Permiten rescatar técnicas útiles en el futuro sin reactivar instrucciones antiguas.
