# Seguimiento de conversaciones: pendiente, resuelto o cerrado

Rama `feat/thread-follow-up-20261222` desde `dev` `d0eca9ce`. **Integrada en `dev` y desplegada en DEV como `20267721`** (22/12, 18:13) con autorización del usuario; rollback `ea700b20` (`deploy/request-cost-20261222`, sin cambios de datos: el archivo `follow-up/` de cierres queda ignorado por la versión anterior). Los tres límites de abajo (1–3) quedan aceptados tal cual por el usuario.

Retoma el diseño `48a58692` (`git show 48a58692:docs/architecture/thread-follow-up-and-review.md`), secciones 1–4 y 6–7, actualizado a la conversación multiagente (Atenea, Hefesto vinculado, revisión) y al coste por mensaje. **La sección 5 antigua (revisión) queda superada** por el hilo de revisión vinculado y el routing ya desplegados: no se reimplementa; su estado `open/closed` es la fuente del seguimiento de una revisión.

Origen: pruebas DEV del 21/12. «Mi familia» quedaba como referencia gris pendiente (correcto), pero la conversación aparecía como completada.

## Dos estados distintos

- **Técnico** (sin cambios): el donut y el texto «Completada/Parcial/Espera aclaración…» dicen cómo terminó el último turno.
- **Seguimiento** (nuevo): si queda algo por hacer en la conversación.

| Estado | Marca | Cuándo |
|---|---|---|
| `pending` | anillo ámbar | queda al menos un motivo (abajo) |
| `resolved` | círculo verde con ✓ | sin motivos y derivable |
| `closed` | cuadrado verde | la persona lo cerró y no ha escrito después |
| `unknown` | sin marca; se ve solo el estado técnico | no se puede derivar (abajo) |

La forma distingue los estados sin depender del color. Cada marca lleva `role="img"` y un `aria-label` como «Seguimiento: pendiente · 2 referencias sin resolver · 1 grupo con miembros sin confirmar». En `forced-colors` usa los colores del sistema.

## Motivos de «pendiente» (`reasons`)

1. **`references`**: un fact escrito por la conversación tiene **ahora** una referencia sin destino (`target_id` nulo), o con un destino que ya no es una nota activa (el mismo criterio del chip gris de Hades). Esto incluye a los miembros de grupo sin confirmar: son referencias con `group_id`, según el contrato real de `odyssey:refs` v1. Un grupo cuenta una vez por fact.
2. **`turn`**: el último turno quedó en `needs_attention`, `partial`, `failed` o `error`.
3. **`agent`**: el estado propio del agente espera a la persona:
   - **revisión** `open`;
   - **borrador de Hefesto** en `pending_validation` o `example_pending`, tanto en su propio hilo como vinculado a otra conversación (`conversation_agents`);
   - **respuesta de Atenea** con oferta estructurada de continuar con Hefesto (`forge_proposal`) que la persona aún no ha tomado.

Un turno técnicamente completado nunca resuelve por sí solo una revisión ni un borrador. Un turno todavía en curso no se evalúa: lo muestra el donut.

## Derivación desde el fact vigente

- Fuente: `note_result_snapshot` `affected_notes` v3 de los turnos del asistente (`fact_occurrences[].locator`, es decir `request:ordinal`). Se lee el fact **actual** de esa nota (`parse_atomic_facts`) y sus referencias. Sin texto, sin IA y sin reglas por frase o tipo.
- **Edición externa** (Hades, Cronos, Markdown): se refleja porque se relee la nota.
  - El parseo se cachea por `(ruta, sha256)`, en un LRU de 4096 entradas.
  - La web vuelve a pedir el seguimiento en `odyssey:notes-mutated` y en cada recarga.
- **Fact borrado o movido**: deja de contar, porque ya no está en esa nota. **Nota borrada o inexistente**: no cuenta.
- **Coste del listado**: cada nota tocada se lee una vez por listado, aunque la toquen muchas conversaciones. La correspondencia id→ruta y la existencia de destinos salen del índice de contexto, en consultas de solo lectura por lotes de 400. Las conversaciones archivadas no se calculan. Medido: 30 conversaciones sobre la misma nota, 1 lectura. El listado ya leía todos los fragmentos, así que no se añaden lecturas de conversación.
- **No derivable (`unknown`)**: snapshots v2 (solo `note_ids`), truncados, o notas con facts pero sin `fact_occurrences`. Tampoco se deriva si el índice no se puede leer: entonces nunca se afirma «resuelto».

## Cierre y reapertura explícitos

- Operación Notes `follow_up {conversation_id, state: closed|open}`. Payload exacto. Usa el bloqueo de conversación y la raíz del actor: otro actor no ve ni cierra el hilo. Es idempotente.
- Cada tipo de conversación conserva **una sola fuente** de cierre:
  - **revisión**: `review_threads.set_state`;
  - **hilo propio de Hefesto**: la misma decisión explícita `closed`/`reopened` de `forge_decide`, con una sola decisión aunque se repita;
  - **cualquier otra**: el registro `follow-up/<workspace>/<conversación>.json` `{conversation_id, workspace_digest, closed_at, user_turns}`. Valida las claves exactas, rechaza symlinks y fsync; si está manipulado, falla cerrado.
- **Un mensaje nuevo de la persona reactiva** la conversación (más turnos de usuario que los registrados al cerrar). Las respuestas asíncronas de un agente no la reactivan.
- **Cerrar no resuelve nada**: las referencias siguen grises en Hades y se siguen contando en el `aria-label` («cerrado · 2 referencias sin resolver»). El menú lo dice: «Cerrar no confirma ninguna referencia».

## Interfaz

- **Hilo**: control arriba a la derecha (`#thread-follow-up`), con un objetivo táctil de 44 px. Abre un menú con el resumen, «Ver pendientes» (lleva al primer chip pendiente), «Cerrar/Reabrir seguimiento» y la nota sobre el cierre. Escape lo cierra.
- **Menú izquierdo**: marca junto al donut y texto en la línea meta. El filtro «Activos» incluye las conversaciones con seguimiento pendiente aunque el turno esté completado, y «Completadas» incluye las resueltas y las cerradas. Una conversación `unknown` mantiene el criterio anterior.
- Textos en es, ca, fr y en. El código está en `notes.js` (ya servido), para no añadir rutas estáticas ni nodos n8n.
- Capturas sintéticas a 390 px, tema oscuro y claro: [evidencia](thread-follow-up-evidence-20261222/).

## Contratos tocados

- **Lista y carga** añaden `follow_up {state, pending_references, pending_groups, reasons, derivable}`: solo recuentos y códigos, nunca texto.
- **Operación `follow_up`** en el runtime, el edge público, el validador n8n (`workflows/odyssey-online.ts`) y `notes-client.js`, con prueba de paridad.
- **Sin cambios** en prompts, schemas, modelos, IA, NoteSchema, escritura, revisión, routing ni coste.

## Límites y alternativas que requieren decisión

1. **Soporte de Atenea sin oferta**: una respuesta de guía normal cuenta como resuelta.
   - Atenea no tiene una señal estructurada de «espero respuesta», e inferirla del texto estaría prohibido.
   - Antes, cualquier hilo con guía aparecía en «Activos»; ahora solo la oferta `forge_proposal` lo mantiene pendiente.
   - *Alternativa*: un campo estructurado `awaiting_user` en la salida de Atenea. Requiere cambiar su prompt y su contrato: decisión del usuario.
2. **Conversaciones antiguas** (snapshot v2 o sin ocurrencias): quedan en `unknown` y muestran solo el estado técnico. El cierre explícito sí funciona.
   - *Alternativas*: (a) dejarlo así (recomendado); (b) migrar los snapshots reconstruyendo los locators por `request_id` desde las notas, que es una migración de datos reales y requiere autorización.
3. **Borrador de Hefesto vinculado a otra conversación**: mientras espera validación, la conversación queda pendiente.
   - Cerrar esa conversación no cierra el borrador. El borrador solo se cierra con su propia decisión en Hefesto, para no mezclar dos fuentes.
   - Una vez cerrado o validado el borrador, la conversación se deriva por sus facts y turnos.
4. **Propiedad del fact**: cuenta solo lo que la conversación escribió (sus locators). Una referencia pendiente que otra conversación añada a otra nota no la afecta.
5. **Cerrado durante un turno en curso**: el donut muestra la ejecución y, al terminar, el cierre se mantiene hasta un nuevo mensaje de la persona.
6. Sin vinculación manual de fragmentos (pedido explícito).

## Pruebas (offline, sintéticas)

- **Core**, `tests/core/test_thread_follow_up.py` (16 pruebas):
  - referencia y miembro sin confirmar;
  - resolución externa;
  - destino borrado;
  - fact borrado y nota inexistente;
  - snapshots v2 y búsqueda;
  - turnos y agente;
  - cierre y reapertura;
  - una lectura por nota;
  - cierre durable e idempotente;
  - aislamiento y manipulación;
  - concurrencia.
- **Runtime**, `tests/runtime/test_thread_follow_up_runtime.py` (9 pruebas):
  - lista y carga;
  - edición externa;
  - cierre, reinicio y nuevo mensaje;
  - otro actor y payloads;
  - turno sin terminar y archivadas;
  - revisión, Hefesto propio y Hefesto vinculado;
  - oferta de Atenea;
  - rendimiento del listado.
- **Web**, `tests/odyssey_web_app.test.mjs` (4 pruebas):
  - marcas y accesibilidad en es/en;
  - menú con teclado;
  - filtro «Activos»;
  - hilo abierto, cierre y refresco por `notes-mutated`.

  Además, la paridad del edge cubre `follow_up`.
- **Regresión**: `tests/core` + `tests/runtime` 1784 aprobadas; JS 236/236; `tests/regression` incluida en las 377 de las suites afectadas.
