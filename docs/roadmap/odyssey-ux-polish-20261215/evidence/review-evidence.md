# Odyssey UX polish — evidencia para revisión

Fecha: 2026-12-15. Rama `design/ux-polish-20261215`, base observada `fb30e939ee48546ab500f7466479ae48d5d9c225`. No se inició ni modificó DEV/PROD. Los cambios están en commits separados por bloque; esta nota registra el alcance verificado y los límites antes de revisar/deploy.

## A — Atenea, guía e identidades visuales

- `b1b76729` actualiza la bienvenida breve y localizada, separa las descripciones de Hades/Cronos/Iris con los SVG de la navegación, muestra la demostración ficticia como tres notas coherentes y añade el ejemplo de distribución en Iris. `de788de8` sustituye los cinco retratos incrustados por bustos de mármol clásicos, optimizados como WebP; los originales generados se conservan en `portrait-originals/`.
- `odyssey_web/app.js` y `odyssey_web/notes.js` mantienen Atenea como autora, enlazan las superficies/ruta existente de Forja y presentan a Hefesto localmente sin llamar al proveedor ni escribir en el historial del borrador.
- Verificación enfocada antes de guardar A: `node tests/odyssey_web_app.test.mjs` (52), `node tests/odyssey_web_notes.test.mjs` (40), comprobación sintáctica Node/Python y `git diff --check`. Los hooks de ambos commits ejecutaron pytest completo y validación del NoteSchema sin fallos.
- **Pendiente seguro de la bienvenida existente:** `LocalConversationStore.ensure_welcome` detecta seeds previos por ID/speaker/texto, pero repara/añade turnos con `append_turn`; no tiene una operación canónica que retire turns y sincronice chunks, manifest e índice de request. Además, una bienvenida rediseñada ya sembrada se conserva por sus IDs `-redesign-*`. No hice edición directa de ficheros ni borrado de historia. Por tanto, las cuentas con la secuencia previa todavía pueden conservarla. Propuesta para una iteración autorizada: añadir en el dueño canónico de conversaciones una sustitución transaccional restringida a la lista completa exacta de IDs, speaker y textos conocidos; abortar si hay cualquier turno real/desconocido o conversación archivada, preservar ID/preferencias/archivo, y cubrir ambas generaciones, interrupción y replay. Hasta entonces, no afirmar que el historial de cuentas existentes quedó limpiado.

## B — Cronos

- `f272cefa` compacta controles a dos filas en móvil, coloca Hoy junto a anterior/mes/siguiente y deja solo el porcentaje visible manteniendo `aria-label` y `title`. En escritorio usa una fila para controles cuando cabe; no cambia estado ni semántica de navegación.
- Prueba focal: `node tests/odyssey_web_calendar.test.mjs` (14/14); `node --check odyssey_web/calendar.js`; `git diff --check`. El hook del commit ejecutó pytest completo y validación del NoteSchema sin fallos.
- Capturas Chromium ARM64 de HTML sintético con la hoja CSS real del worktree, estructura e IDs reales: 360×844 oscuro/claro, 390×844 claro, 1365×900 oscuro/claro. Se confirma la colocación visual de controles. No son E2E del runtime: la grilla de la fixture y el calendario son datos estáticos; no prueban gestos, lector de pantalla, fullscreen real ni consultas Calendar.

## C — diagnóstico Core, sin cambio de contrato

La evidencia no permite presentar «Nueva/Actualizada» ni valores anteriores/nuevos con fiabilidad histórica:

1. La persistencia sí produce `PersistenceOperation.CREATED`, `UPDATED` y `NO_CHANGE` en `odyssey_core/persistence.py`; la ruta normal pasa su valor a `UnitResult.operation` en `odyssey_core/application.py`.
2. El filtro de efectos `_affected_ids` solo exige `status == SUCCEEDED`, `materially_affected` e ID. `UnitResult.materially_affected` tiene default `True`, y la ruta normal que recibe `NO_CHANGE` no lo establece explícitamente. Así, ese estado no basta para justificar una etiqueta de mutación; hay que corregir y probar la evidencia de efecto antes de etiquetar.
3. El snapshot durable v3 de `odyssey_core/note_result_snapshots.py` solo admite nombre, tipo, facts y locators; no almacena operation ni cambios de propiedades. Está limitado a 16 KiB y v1/v2/v3 siguen siendo contratos cerrados. `appendNoteSetAffordance` en `odyssey_web/app.js` solo renderiza las cards/facts v3; no tiene badges ni render de propiedades.
4. `materialize_update` (`odyssey_core/materialization.py`) carga el Note autoritativo, calcula `set_metadata`/`remove_metadata`, valida el candidato y llama a persistencia condicional por revision. Aquí existen los valores anterior y candidato en memoria, pero no se devuelven como recibo. La composición vuelve a leer después para snapshot de facts; esa lectura posterior no puede reconstruir el before y no es evidencia válida de un delta histórico.
5. También hay mutaciones directas (`odyssey_core/direct_note_mutations.py`) y unidades agrupadas que pueden tocar la misma nota. Un cambio completo requiere transportar un recibo bounded por operación desde el límite Core que tiene el before/after, borrar sus efectos al rollback/cancelación, distinguir ausencia de `null`, preservar el orden y combinar unidades de la misma request antes de versionar el snapshot. La creación necesita sus propiedades iniciales confirmadas; no-op/replay no debe convertirse en etiqueta.

**Conclusión de C:** no cambié el snapshot o UI a medias porque se producirían etiquetas/diffs no respaldados. Próximo diseño acotado: recibo Core de mutación para cada nota (operación efectiva y propiedades explícitamente cambiadas, con `before_present`/valor y `after_present`/valor tipados), emitido solo tras commit exitoso; luego snapshot v4 bounded, compatibilidad de v1–v3 y UI localizada tipada. Para multiunidad, agregar deltas en orden dentro de la misma ejecución; rollback/failed/deferred/no-op produce cero recibos. Añadir pruebas sintéticas para create/update/null/ausente/remove/no-op/rollback/replay/misma nota y lectura antigua antes de integrar la etiqueta.

## Estado de entrega

- Commits de producto: `b1b76729` (A), `de788de8` (retratos A), `f272cefa` (B).
- No se ejecutó deploy. DEV/PROD, cuentas reales y datos privados permanecieron intactos.
- La revisión pendiente debe considerar el límite de migración del seed A y decidir el alcance Core del recibo C antes de cualquier deploy.
