## Hallazgos

### P1 — El modo de solo lectura no está impuesto por los perfiles

[ops/agent-team/README.md](/home/ragdehl/projects/odyssey-recovery-pre-router-20261113/ops/agent-team/README.md:13) advierte que los revisores heredan permisos, pero dice que el operador debe arrancarlos con `--sandbox read-only`. La política se fija en la **sesión padre** y los subagentes la heredan; las instrucciones “nunca editar” de los TOML son conductuales, no una barrera técnica. Los cinco perfiles TOML no configuran un sandbox. [La documentación de Codex confirma esa herencia y que el sandbox debe fijarse en la sesión padre](https://learn.chatgpt.com/docs/agent-configuration/subagents).

**Reparación:** aclarar que antes de delegar hay que iniciar o poner la sesión coordinadora en `read-only`, y mantener esa política durante la auditoría. No presentar los perfiles por sí solos como revisores técnicamente aislados.

### P2 — El encabezado puede reactivar la exigencia de cuatro auditores

[ops/agent-team/README.md](/home/ragdehl/projects/odyssey-recovery-pre-router-20261113/ops/agent-team/README.md:5) titula el equipo «Un implementador y cuatro auditores». Aunque la línea 21 limita revisiones a hitos y [AGENTS.md](/home/ragdehl/projects/odyssey-recovery-pre-router-20261113/AGENTS.md:22) prohíbe volver a exigir cuatro auditores por microcambio, el encabezado se puede leer como dotación obligatoria.

**Reparación:** cambiarlo por «Roles disponibles: un escritor y cuatro perfiles de auditoría» y explicitar que la selección de revisores depende del hito, según la instrucción raíz.

### P2 — La excepción `Tasks` queda ambigua frente al alcance actual

[AGENTS.md](/home/ragdehl/projects/odyssey-recovery-pre-router-20261113/AGENTS.md:17) menciona `Calendar/Tasks` como ejemplos de especialización legítima por `managed_by`, mientras que la línea 12 excluye Tasks del MVP. No ordena implementar Tasks, pero la excepción podría interpretarse como autorización presente.

**Reparación:** limitar el ejemplo activo a Calendar y decir que una futura app gestionada solo entra en alcance tras una decisión aprobada.

## Comprobaciones

- Revisé los 8 `AGENTS.md`, el contrato y el mapa normativo, los 4 documentos de `odyssey-domain-contract`, las 14 skills y los 5 perfiles TOML.
- El contenido vigente coincide en los puntos solicitados: `concept` y `journal_entry` retirados; un fact puede materializar un Calendar Day y una identidad `person` auxiliar vacía; READ devuelve contenido de nota sin answerer; esquema de tests separado e inyectado; `Hola`, Router y Tasks fuera de alcance.
- Los cinco TOML parsean y contienen `name`, `description` y `developer_instructions`; `.codex/agents/` es una ubicación nativa válida para perfiles de proyecto. El CLI local es `0.163.0` y reporta multi-agent estable y habilitado. Esto confirma descubribilidad/configuración válida, pero no demuestra que una sesión concreta haya cargado cada perfil.
- No encontré enlaces locales rotos en los documentos auditados. No hallé mandatos activos que pidan escribir en `concept`/`journal_entry`, generar respuestas AI en READ, o tratar «un fact» como «un solo archivo».
- No modifiqué archivos. El worktree tenía cambios ajenos; el dictamen se limita al HEAD solicitado `abc999536eef794ea4f34c5e4894370f5a0cb093`.