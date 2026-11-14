# Codex skills y perfiles

Heredar `../AGENTS.md`. El catálogo de skills restaurado es operativo solo si cumple el contrato 14/11. Nombres históricos conservados por descubrimiento, pero se han reemplazado las instrucciones obsoletas.

Usar un único escritor. Revisores independientes en read-only. No asumir que cualquier archivo `agents/openai.yaml` crea por sí solo un agente activo; es metadata de skill. Las descripciones de roles ejecutables están en `../ops/agent-team/`. No activar DEV/PROD ni los supervisores antiguos.

**Sandbox de auditores:** los perfiles TOML de proyecto heredan permisos del padre. Una auditoría de verdad debe ejecutarse en una sesión separada Codex con sandbox read-only, o desde una sesión padre read-only; no confiar solo en la instrucción textual del perfil.
