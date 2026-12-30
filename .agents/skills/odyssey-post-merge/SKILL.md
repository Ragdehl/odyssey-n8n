---
name: odyssey-post-merge
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a post merge.
---

# odyssey-post-merge — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Solo después de verificar un merge real y con aprobación. Reconciliar rama/HEAD/PR, limpiar únicamente artefactos autorizados.

No desplegar automáticamente DEV/PROD; no activar supervisor por el hecho de cerrar un PR.

## Cierre de ramas y worktrees (Claude y Codex; decisión del usuario, 21/12/2026)

Cuando una rama está integrada en `dev` (o `main`) **y** verificada (tests focales y, si se despliega, salud y procedencia), el agente que la creó cierra lo suyo en la misma sesión, para que no se acumulen en la SD:

1. Comprueba la integración por ancestría (`git merge-base --is-ancestor <rama> dev`), no por nombre ni por fecha. Una rama solo equivalente por parche (`git cherry`) o con commits únicos no se cierra: se inventaría y se propone.
2. Comprueba el worktree: limpio (`git status --porcelain --ignored`), sin procesos con cwd dentro y sin ficheros ignorados relevantes. Los ignorados que no sean cachés (por ejemplo `answers.json`) se archivan antes, porque `git worktree remove` los borra.
3. Retira con `git worktree remove <ruta>` sin `--force` y `git branch -d <rama>` (nunca `-D`). Nada de `rm -rf`, `gc`, `prune`, `reset` ni borrar ramas remotas.
4. Conserva siempre `main`, `dev`, la rama de despliegue actual, los marcadores `deploy/*`, `release/*` y `backup/*`, las ramas en commits de rollback documentados y los worktrees que use un servicio (por ejemplo el de PROD).
5. Antes de una limpieza masiva, deja en el disco externo un `git bundle --all` verificado (`git bundle verify`) y el inventario anterior y posterior. Ejemplo: `/mnt/wd/Odyssey-archive-20261221/git-cleanup/`.
6. Registra qué se retiró y el espacio antes y después en el informe; no ejecutes limpiezas en paralelo con otro agente.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.

## Antes de publicar (push o PR; decisión del usuario, 30/12/2026)

El repositorio es público. Antes de cualquier push o PR:

1. Revisa lo saliente, no solo la punta: `git rev-list --objects <rama> --not origin/<base>` (blobs, binarios y mensajes de commit).
2. Escanea en local por categorías: secretos, emails, rutas o identificadores de cuenta, capturas y citas de uso real de DEV.
   - Informa solo de rutas y recuentos.
   - Las capturas se revisan una a una.
3. Si hay datos personales, no publiques esa historia. Publica un commit saneado desde `origin/<base>`, con el mismo árbol y nombres sintéticos, y verifica la equivalencia con tests.
   - La historia original queda privada: etiqueta `private/*` y bundle en el WD.
   - Nunca uses `--tags`, `--mirror` ni `--all`.
4. Sin hooks ni gates nuevos: es un paso del procedimiento, no un automatismo.
