---
name: odyssey-start-work
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a start work.
---

# odyssey-start-work — procedimiento actual

Excepción autorizada 26/11/2026, solo en copia aislada: [laboratorio de referencias semánticas](../../../docs/experiments/semantic-reference-lab-20261126.md). Mantener su alcance experimental separado de la secuencia de producto.

**Dirección pos-MVP aprobada (23/11/2026):** [ADR 0010](../../../docs/decisions/0010-post-mvp-sequential-decomposition.md). El paso siguiente, y SOLO él, es preparar con el usuario en el próximo mensaje 10–15 pruebas nuevas no vistas por Codex; no redactarlas por adelantado. Registrar HEAD y diff del MVP N01–N30 antes de tocar código; N31 intermitente y N19 espaciado son límites conocidos. Tras la prueba ciega, PoC separada del descompositor y ejecución secuencial por el MVP; luego Tasks, Events, Work Sessions, composición. No restaurar Router/E3.

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Antes de cualquier trabajo de código o auditoría, releer la **Lección de incidentes de infraestructura del 17/11/2026 en AGENTS.md**: no introducir supervisores, validadores, plantillas, wrappers ni mecanismos de reintento; no restaurar los eliminados. Un bloqueo de sandbox/fixture/host no es un fallo del producto; usar aprobación nativa puntual y comandos existentes. Verificar rama, HEAD, worktree y agentes activos. Leer contrato normativo actual; no asumir que una rama posterior a octubre es producción. No tocar archivos con cambios ajenos. El usuario autoriza autonomía mediante capacidades nativas de Codex, NO nuevos supervisores, validadores ni plantillas. Prevalece la política simplificada en `ops/agent-team/autonomous-mvp-policy.md`; no iniciar el supervisor propio anterior ni el runner R0.

Comprobar: `git status -sb`, `git log -1`, NoteSchema de producto/test, procesos Codex, límites de DEV/PROD. Identificar objetivo exacto y oráculo aprobado. No iniciar una auditoría completa para un simple error.

**Entorno de pruebas:** antes de declarar que falta pytest, localizar el ejecutable Python del venv de esta rama o de un checkout hermano existente (p. ej. `../odyssey/.venv/bin/python -m pytest` en este dispositivo). No instalar dependencias ni ejecutar toda la suite por defecto; preferir tests offline focales y documentar el intérprete utilizado.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
