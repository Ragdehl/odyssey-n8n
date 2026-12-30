# Auditoría de decisiones tras la simplificación de instrucciones — 17/12/2026

Informe (no política). Compara la ADR 0011 previa (`git show e5866841:docs/decisions/0011-stage-responsibilities-and-methodology.md`, 370 KB) con la ADR simplificada, los AGENTS, las skills, el [contrato MVP](../architecture/odyssey-core-note-mvp-contract.md) y el código (`odyssey_core/write_pipeline.py`, `odyssey_runtime/write_stages.py`, `odyssey_runtime/composition.py`). Rama: `docs/instruction-recovery-20261217`. Solo documentación; no se tocaron prompts, código ni comportamiento.

Estados: **vigente** (en fuente activa y coherente con el código), **recuperada** (vigente pero perdida o mal descrita; restaurada ahora), **evolucionada**, **reemplazada/obsoleta** (solo en Git), **abierta**.

## Decisiones

| Decisión | Origen | Estado | Código | Corrección |
|---|---|---|---|---|
| IA interpreta, Core ejecuta; sin validadores IA→IA; salidas incompletas pasan | ADR 0011 29/11 | vigente | coherente | — |
| `explanation` diagnóstico, no gate | 29/11 | vigente | coherente | — |
| Sin ramas por frase/idioma/tipo; especialización solo `managed_by` | ejecución semántica genérica | vigente | coherente | AGENTS locales enlazan la norma en vez de copiarla |
| TRACS: referencias pendientes con destino seguro, facts append-only, corrección = otro fact | 05–10/12 | vigente | coherente | — |
| Cola FIFO durable por espacio, sin reintento ante efecto incierto | 03–05/12 | vigente | coherente | — |
| Calendar día exacto (Kronos), destino explícito prioritario (Polaris) | 30/11–05/12 | vigente | coherente | — |
| Contratos Hermes/Atom/Orfeo/Polaris/Nova/Vesta | 29/11–16/12 | vigente | coherente | — |
| Apolo WRITE revisa delta antes del commit, una reparación | 16/12 | vigente | coherente | — |
| Gasto: límites nativos OpenAI, sin guard/ledger | 01/12 | vigente | coherente | — |
| Método: una variable, holdouts al E2E final, campaña física al final | 29/11–10/12 | vigente | — | — |
| Aislamiento DEV/PROD/CLEANROOM | permanente | vigente | — | — |
| **Circe** tras Atlas, solo WRITE con instrucciones o dependencias; function calling; capacidades Core `record/delete_fact/delete_note/replace_fact/move_fact`; sustituciones completas (`null` = delega) | 05–08/12 | recuperada | `circe_after_atlas` (write_stages) y herramientas en write_pipeline | fila Circe en ADR 0011 |
| **Atlas** recuperación universal: SQL read-only, `select_sql_members`, semántica, notas/facts; estados `resolved/entity_ambiguous/unknown/incomplete/empty`; `member_ids` ≠ `candidate_ids`; IDs solo de `notes.id`; evidencia literal prioritaria; riesgo de exhaustividad aceptado | 01–03/12 | recuperada | coherente | fila Atlas en ADR 0011 |
| **READ**: Atlas recupera y responde; Apolo opcional | 03–15/12 | recuperada (evolucionada) | ruta integrada y legacy Atlas→Apolo coexisten | ADR, AGENTS raíz, runtime |
| **Atenea**: papel histórico (orientación de tipos/búsqueda antes de Atlas) sustituido por Atlas directo + Gaia tipada; hoy llamada condicional (`needs_type` si quedan refs `unresolved` o fuera de la ruta combinada). **Atenea guía** conversacional es ruta de producto distinta | 03/12, 13–15/12 | recuperada (separada) | coherente | dos filas en ADR |
| **Gaia tipada** `create/no_independent_note/clarify`; identidad singular con descripción relacional | 16/12 (sustituye `defer`) | recuperada | coherente | fila ADR |
| Cardinalidad `single/set`; conjunto no es destino ni nota | 01–05/12 | recuperada | coherente | viñeta ADR |
| Separación fact / instrucciones extremo a extremo | 01–05/12 | recuperada | coherente | viñeta ADR |
| Fact nativo con locator `(note_id, request_id, ordinal)`; nunca borrar por texto | 05/12 | recuperada | coherente | viñeta ADR |
| Supresión: soft-delete de nota con backlinks, sin cascada, SELF protegida, homónimos retirados | 04–06/12 | recuperada | `SELF_NOTE_PROTECTED` | viñeta ADR |
| Identidad: buscar antes de crear; criterio identificativo no crea ni reescribe | 29/11–16/12 | recuperada | coherente | viñeta ADR |
| Propiedad = estado actual, fact = histórico; coexisten | 05/12 | recuperada | coherente | viñeta ADR |
| Markdown canónico, índices derivados, `index_reconciliation_required` | 02–04/12 | recuperada | coherente | viñeta ADR |
| Multifact: varias afirmaciones independientes → varios facts; distribución por propietario; acontecimiento coherente no se fragmenta | 16/12, usuario 17/12 | evolucionada | integrada en DEV | párrafo en contrato MVP (solo documental) |
| Hefesto (Forge), Iris, Atenea guía como apps de producto | 13–15/12 | recuperada | `forge.py`, Iris | fila ADR |
| Guard/ledger económico | 25–29/11 | obsoleta | retirado | solo Git |
| Router/E3 | ADR 0010 | reemplazada | inexistente | se mantiene el veto |
| Gate de 10–15 holdouts | 29/11 | reemplazada | — | holdouts al E2E final |
| Orden fijo de Apps | 30/11 | reemplazada | — | Orfeo/cola |
| Circe V1–V8 enumerada / Temis | 05/12 | reemplazada | function calling | — |
| Atlas `complete` | 01/12 | reemplazada | estados | — |
| Gaia `defer` | 03/12 | reemplazada | descripción relacional | — |
| `fact_participant` | 30/11 | obsoleta | — | — |
| Regla transversal de instrucciones | 30/11 | revertida 01/12 | — | — |
| Atenea+Vesta como preparación de búsqueda | 01/12 | reemplazada 03/12 | — | — |
| Límite ADR 0010 «Core interpreta UNA solicitud simple, sin plan multifactual» | ADR 0010 | obsoleta | contradicho por Atom/Orfeo y `fact_scopes` | eliminado de `odyssey_core/AGENTS.md` |
| Laboratorio del 26/11 como contexto activo | 26/11 | histórico | — | quitado de AGENTS; enlaces marcados como evidencia |

## Decisiones abiertas (verificadas contra el código el 17/12)

- **Deshacer/revertir un WRITE por el usuario:** sigue abierta. Solo existe rollback técnico de lote (`VaultBatchRollbackError` en `odyssey_core/storage/repository.py`), journal e historial Git; `restore_conversation` es de conversaciones. La revisión UX del 15/12 identificó como prerequisito un recibo Core de mutación before/after (ver roadmap).
- **Reactivar una nota retirada:** no implementado («no implementar restauración todavía», 04/12).
- **Revertir propiedades al borrar un fact:** sin decisión; hoy no se revierten.
- **Propietario colectivo no resuelto:** sin política cerrada.

## Instrucciones y descubrimiento

- Codex 0.172 descubre skills de repositorio solo en `.agents/skills` (doc. oficial); 15 de 16 estaban en `.codex/skills`. Movidas; `.claude/skills` es un symlink a la misma carpeta (Claude Code no lee `.agents`).
- Codex solo carga AGENTS anidados si arranca en ese directorio; el AGENTS raíz ahora lo indica. Claude los carga bajo demanda.
- Enlaces y anclajes de las fuentes activas: 23 rotos → 0 (anclajes sin acentos/«—» corregidos; enlace Kronos inexistente sustituido).
- Fuente única de estado: [functional-roadmap](../architecture/functional-roadmap.md); el contenido anterior se archivó sin cambios en `docs/archive/`.

## Problemas funcionales observados (no corregidos)

- `odyssey-container-dns-reconcile.service` en estado failed.
- Muchos contenedores antiguos detenidos y unidades systemd de usuario de campañas pasadas (`odyssey-codex-luna-resume-20261124`, `odyssey-focus-nine-20261126`, etc.).
- `answers.json` sin seguimiento en la raíz del worktree (ignorado).
- `UnitResult.materially_affected` tiene default `True` y la ruta `NO_CHANGE` no lo fija (detectado en la revisión UX del 15/12; afecta a etiquetas «actualizada»).
- `/data/odyssey-dev/runtime` guarda ~600 MB de backups de esquema de octubre (`schema-*`) y `/data/odyssey/runtime` ~280 MB de benchmarks de fases; candidatos a archivar en el disco externo con autorización.

## Backup

Ver [procedimiento](../infrastructure/backup.md). Resultado de la primera copia y la restauración de prueba: sección siguiente.

### Resultado 17/12/2026

- Snapshot `1e4646db` (tras etiquetarlo `keep`, `37d4cb52`): 11 033 archivos, 2,56 GiB lógicos, 1,76 GiB almacenados (compresión 1,40×); 21 bases SQLite copiadas en caliente y verificadas. `restic check --read-data`: sin errores.
- Restauración completa a un directorio temporal 0700 de la SD (borrado después): bóvedas, state, config, secretos y n8n PROD idénticos por sha256 (0 diferencias, 0 ausentes); `SHA256SUMS` del backup histórico DEV correcto; 21/21 bases con `integrity_check` ok, mismas filas que el manifiesto y que la base viva; inventarios de índice DEV 57/57 notas presentes con hash igual al Markdown, sin Markdown sin indexar; cola DEV sin operaciones huérfanas; `git fsck` ok y HEAD igual al vivo en ambas bóvedas. No se arrancó ningún servicio.
- Contraseña restic guardada por el usuario fuera de la Raspberry. Backup histórico DEV del 07/12 verificado desde restic (sha256 igual al original y a su `SHA256SUMS`, `check --read-data` sin errores) y eliminado de la SD con autorización: espacio libre de 3,6 GB a 4,5 GB. No había otra copia en claro en el Samsung; el snapshot que lo contiene está protegido de la rotación.
- Pendiente de decisión del usuario: segunda copia fuera de casa.
