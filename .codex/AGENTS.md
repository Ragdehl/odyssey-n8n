# Codex skills y perfiles

**Norma arquitectónica obligatoria:** leer [ejecución semántica genérica](../docs/architecture/generic-semantic-execution.md). La IA interpreta significado y el código ejecuta herramientas y contratos; **prohibido** código por frase, verbo, idioma, posición/orden del sujeto o **tipo ordinario de nota**, incluso si los tests pasan. **Solo** especialización por contrato de app Odyssey gestionadora (Calendar hoy; Tasks/otras apps cuando se aprueben), jamás por texto. Auditoría de generalidad antes de aceptar.

Heredar `../AGENTS.md`. El catálogo de skills restaurado es operativo solo si cumple el contrato 14/11. Nombres históricos conservados por descubrimiento, pero se han reemplazado las instrucciones obsoletas.

Usar un único escritor. Revisores independientes en read-only. No asumir que cualquier archivo `agents/openai.yaml` crea por sí solo un agente activo; es metadata de skill. Las descripciones de roles ejecutables están en `../ops/agent-team/`. No activar DEV/PROD ni los supervisores antiguos.

**Sandbox de auditores:** los perfiles TOML de proyecto heredan permisos del padre. Una auditoría de verdad debe ejecutarse en una sesión separada Codex con sandbox read-only, o desde una sesión padre read-only; no confiar solo en la instrucción textual del perfil.
