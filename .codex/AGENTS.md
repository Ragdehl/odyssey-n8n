# Codex — perfiles

Heredar `../AGENTS.md`. Las skills del repositorio están en `../.agents/skills/` (ubicación que descubre Codex); `.claude/skills` es un enlace a la misma carpeta. No duplicarlas. Los perfiles de auditor están en `../ops/agent-team/`; `agents/openai.yaml` de cada skill no crea un agente activo.

- Antes de crear, editar o auditar prompts IA, leer `../.agents/skills/odyssey-prompt-design/SKILL.md`; aplica al prompt efectivo de cualquier etapa, aunque cambie una línea.
- Diagnóstico por trazas: revisar `OperationalEvidence` por `request_id` y localizar la primera frontera divergente (plan, selectores, identidad, Core, writer, Markdown/Git, replay). Metadatos por defecto; selectores y texto solo con modo diagnóstico explícito sobre CLEANROOM sintética.
- Auditorías read-only en sesión separada con sandbox read-only; no confiar solo en el texto del perfil.
