## Auditoría de solo lectura

No edité archivos ni cambié el entorno. La rama actual es `recovery/pre-router-mvp-20261113`. Ya tenía cuatro modificaciones locales al comenzar: `docs/testing/recovery-e2e-continuous-cases.md`, `tests/test_odyssey_online_workflow.py`, `workflows/odyssey-online.ts` y un cuarto archivo que no identifiqué en la salida resumida del estado. No las atribuyo a esta auditoría.

### Las 14 skills históricas

Ambos refs contienen el mismo conjunto de 14 skills:

`odyssey-architecture-challenge`, `odyssey-dev-e2e`, `odyssey-diagnose-first`, `odyssey-generality`, `odyssey-implement-change`, `odyssey-live-provider`, `odyssey-llm-stage`, `odyssey-post-merge`, `odyssey-pr-feedback`, `odyssey-results`, `odyssey-skill-steward`, `odyssey-start-work`, `odyssey-ux` y `odyssey-verify-change`.

El conjunto está en `.codex/skills/<skill>/SKILL.md`; once skills también incluyen `agents/openai.yaml`. En la rama actual solo encontré copias archivadas de cuatro: `odyssey-architecture-challenge`, `odyssey-post-merge`, `odyssey-pr-feedback` y `odyssey-verify-change`, bajo `docs/archive/legacy-pre-router-skills/`. La skill activa de dominio está en `.agents/skills/odyssey-domain-contract/`.

### Propuesta de restauración mínima

Restauraría, **después de reconciliar sus instrucciones**, estas skills operativas:

- `odyssey-start-work`: revisar rama, estado y contexto antes de empezar.
- `odyssey-diagnose-first`: localizar el dueño y la capa del fallo antes de proponer una solución.
- `odyssey-implement-change`: TDD focalizado y cambio genérico, subordinado al alcance actual.
- `odyssey-generality`: impedir lógica semántica por frase, idioma, tipo o ejemplo.
- `odyssey-verify-change`: evidencia proporcionada al MVP, con separación entre pruebas de componente y E2E real.
- `odyssey-live-provider`: solo si se autorizan llamadas facturables.
- `odyssey-results`: informe basado en observaciones concretas y límites de lo probado.

Mantendría disponibles, pero no como skills de trabajo diario, `odyssey-architecture-challenge`, `odyssey-llm-stage`, `odyssey-skill-steward`, `odyssey-ux`, `odyssey-pr-feedback` y `odyssey-post-merge`; se activan por tarea. El archivo actual `AGENTS.md` y la skill obligatoria de dominio deben seguir siendo la entrada de recuperación. No restauraría las skills históricas como autoridad sin adaptarlas.

### Contradicciones que impiden copiarlas sin cambios

Los `AGENTS.md` de ambos refs son prácticamente iguales entre sí, pero incompatibles con varias decisiones vigentes del usuario:

- Prescriben Router/Temporal, Apps, E3, aceptación R0–R4, 27+ casos y cuatro auditores como flujo activo. La recuperación vigente pide volver al camino original pre-Router, excluye Router y fija otro orden y alcance de pruebas.
- Tratan la conversación/mensajes compuestos como parte de pruebas de aceptación; la decisión actual excluye saludos y mensajes multifactuales.
- El contrato histórico conserva `concept` y `journal_entry`; la decisión del 14 de noviembre pide quitarlos del NoteSchema de producción y usar un esquema dedicado para fixtures.
- La skill de dominio activa aún refleja parte del contrato anterior: describe `concept` y `journal_entry` como tipos actuales, excluye `calendar_day` de CREATE semántico y solo admite como máximo un cambio semántico principal. Eso contradice las nuevas decisiones: el hecho de “Ayer conocí a Guille” va a `calendar_day`, puede requerir crear la nota `person` Guille y enlazarla, y se permite esa creación auxiliar tipada junto al único fact del usuario.
- Varias skills históricas exigen respuesta de IA natural y evaluación amplia del contestador. La decisión actual fija recuperación literal para el MVP y aplaza el contestador natural.
- Las skills `odyssey-dev-e2e` y `odyssey-verify-change` contienen puertas de DEV, GPT, Router, full cross-surface gate y cuatro auditorías, además de instrucciones de despliegue y gasto. No son autoridad para ampliar el entorno o la prueba autorizados en esta rama.

Hay además una contradicción presente, no solo histórica: la skill activa de dominio y la referencia `references/notes.md` describen el esquema anterior. No verifiqué el contenido actual de `config/note-schema.json` en esta pasada, así que no afirmo que los tipos ya se hayan eliminado. Antes de usar esas reglas para clasificar casos, hay que reconciliar la skill, el esquema de producción y el esquema de fixtures con la decisión explícita del usuario.

### Material histórico reutilizable

- **Procedimiento de diagnóstico:** `.codex/skills/odyssey-diagnose-first/SKILL.md` insiste en seguir la ruta real, buscar dueños ya existentes y distinguir fallo de consulta, datos, permisos, Core y transporte.
- **Protección de generalidad:** `.codex/skills/odyssey-generality/SKILL.md` y `ops/agent-team/generality.md` contienen criterios útiles contra reglas por nombres, frases, idioma y forma superficial.
- **Ciclo de agentes y auditores:** `ops/agent-team/README.md`, `builder.md`, `generality.md`, `quality.md`, `testing.md`, `performance.md`, `review.schema.json`; scripts `scripts/odyssey_agent_cycle.py`, `scripts/odyssey_agent_offline_sandbox.py`, `scripts/odyssey_agent_pacing.py`; pruebas `tests/runtime/test_agent_cycle_supervisor.py` y `tests/runtime/test_agent_offline_sandbox.py`. Son un sistema coordinado de supervisor y cuatro roles, no definiciones listas para activar en esta recuperación.
- **Auditorías de reglas/ramas:** `scripts/audit_semantic_branch_regressions.py` y `scripts/audit_semantic_validator_boundaries.py`. Son candidatos para inspección posterior, pero la auditoría aquí no ejecutó scripts ni certificó su compatibilidad.
- **Evidencia R0:** en `agent/r0-g01-reviewed-path-finish-20261106` están `ops/agent-team/r0-g01-reviewed-path-finish-20261106.json`, varios recibos `r0-g01-g03-*.json` y briefs de `ops/agent-team/briefs/`. Deben tratarse como evidencia histórica, no aprobación de la rama actual ni de los nuevos criterios.

### Riesgos y propuesta para agentes/auditores

El riesgo principal es reactivar documentación que daría instrucciones incompatibles al siguiente agente: podría restaurar Router, usar los tipos que el usuario decidió retirar, probar saludos o juzgar incorrectamente una creación de persona/calendario. Otro riesgo es llamar “fixture de prueba” a una nota escrita por el producto, o contar la nota `person` auxiliar como un segundo fact del usuario.

Propondría un contrato breve de agente en `AGENTS.md` que apunte al alcance vigente y a una skill de dominio reconciliada. Para esta etapa bastan tres responsabilidades:

1. **Implementador:** un único escritor; un fact nuevo por mensaje, con creación auxiliar tipada de identidad permitida cuando corresponda; lógica genérica y pruebas de alcance claro.
2. **Revisor de dominio/generalidad:** solo lectura; verifica NoteSchema de producción, propiedad de `calendar_day`, identidad/enlace, atomicidad y ausencia de reglas por ejemplo.
3. **Validador de evidencia:** independiente; separa lectura literal, no escritura correcta, fixtures, Markdown físico, recarga y replay, sin afirmar E2E real por pruebas offline.

No reactivaría por ahora el supervisor de `odyssey_agent_cycle.py` ni el paquete obligatorio de cuatro auditores: la directiva actual requiere un solo agente escritor y revisiones de solo lectura por hito, y el contexto disponible no demuestra que el sistema histórico sea necesario para el MVP.