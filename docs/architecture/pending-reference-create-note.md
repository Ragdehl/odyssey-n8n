# Propuesta: «Crear nueva nota» desde una referencia pendiente (25/12/2026)

Estado: fase A integrada y desplegada en DEV (9100a07b, 25/12). **Fase B (Hermes) candidata en
`fix/create-note-hermes-20261226` (26/12), sin desplegar**: ver [Fase B](#fase-b-la-nota-confirmada-por-el-write-habitual-26122026).

Edgar confirmó (25/12): botón «Crear nueva nota» en la referencia gris cuando hay duda, con nombre y tipo propuestos y
contexto, confirmación de la persona, creación y referencia atómicas, y homónimos permitidos sin deduplicar por nombre.

Lo implementado, y sus diferencias con la propuesta de abajo:

- **Propuesta sin IA (fase A).** Nombre = la mención; tipo = el de los candidatos que conserva la referencia
  cuando todos comparten uno (`candidate_types` en el chip pendiente, sin exponer sus IDs). Si no, la persona lo
  elige. Solo tipos sin `managed_by`. El contexto es el fact y la descripción que ya muestra el diálogo.
- **Ámbito.** Cualquier referencia sin destino de un fact (pendiente o ambigua, con su rol original), excepto las
  de grupo y los fragmentos aún sin anclar. Recordatorios «Por identificar»: fuera.
- **Atomicidad.** `create_note_for_reference` escribe la nota nueva (nombre, tipo y cuerpo vacío) y la referencia
  en una transacción duradera `replace_text_batch` (la nota nueva con imagen previa `None`) y un único commit de
  historia con las dos notas. Las dos se reindexan.
- **Reintentos.** No hay tabla por `request_id`: un reintento con los tokens viejos choca con la revisión (`STALE_NOTE`)
  y no crea una segunda nota. Comprobado en el test de Core.
- **Deshacer.** Solo como aviso inmediato (12 s, mismo patrón que el fragmento). `undo_create_note_for_reference`
  restaura exactamente la referencia anterior (rol, motivo y candidatos, devueltos por la creación) y hace
  soft-delete de la nota nueva, en una transacción. Se rechaza si la nota nueva ya tiene contenido o revisión > 1,
  o si la referencia cambió.
- **Homónimos.** El diálogo avisa si los resultados ya muestran una nota con el mismo nombre y tipo, sin bloquear.
- **Corrección incluida.** En Hades, el refresco tras deshacer no se pintaba, porque la vista se daba por abandonada
  tras el primer refresco. Afectaba también al deshacer de fragmentos.

Verificación: tests de Core (atomicidad, homónimo, reintento, deshacer, rechazos), paridad de los validadores
edge/n8n, tests de UI del diálogo, y smoke móvil en el mundo sintético (crear → enlazado → deshacer → gris).
Sin llamadas al modelo.

## Problema

El modal de referencia pendiente (`openFactReferenceEditor`, `odyssey_web/notes.js`) permite buscar y enlazar
una nota existente (`update_fact_reference`, `anchor_fact_span`) o dejarla pendiente. Si la persona, lugar u
objeto aún no tiene nota, hoy no hay salida en la UI. La creación de notas solo existe en la cadena de escritura
(agente único → Core). La API de notas no tiene ninguna operación que cree una nota.

## UX propuesta (móvil primero)

1. En el mismo modal, bajo los resultados de búsqueda (local y «Buscar con Atlas»), aparece una sección
   **«Crear nota nueva»**:
   - Nombre: precargado con la mención literal («Tomeu») y editable.
   - Tipo: selector con los tipos del NoteSchema activo que no tienen `managed_by`, con el icono y color de
     Hades. Si la referencia ya trae un tipo esperado, ese tipo se preselecciona; nunca se infiere otro.
   - Un botón: **«Crear y enlazar»**.
2. Si la búsqueda ya muestra una nota con el mismo nombre y tipo, la sección lo avisa («Ya existe «Tomeu Grau»;
   ¿es otra persona?»), sin bloquear: la identidad la decide la persona.
3. Al terminar, el modal se cierra, el chip del fact pasa a enlace a la nota nueva y aparece un aviso con
   **«Deshacer»**, el mismo patrón que `offerSpanUndo`.
4. En la fase A, la nota nueva solo tiene nombre y tipo. No se copia el fact ni se infieren propiedades. La nota nueva
   muestra el fact como backlink («Referenciada por»), así que Hermes/Atlas lo leen por la relación, sin
   duplicarlo.

## Quién propone nombre, tipo y relación

La cola registra que «Hermes usa el fact y la mención contextual» para proponer la nota. Hay dos formas de
hacerlo, y las dos terminan en la misma ejecución atómica de Core (siguiente apartado):

- **A. Fase 1 sin IA (recomendada para empezar):** el formulario se precarga con la mención literal y con el tipo
  esperado de la referencia, si lo trae; la persona confirma o corrige. No hay llamada al modelo ni cambio en
  Hermes, y nada se infiere ni se persiste sin un gesto explícito.
- **B. Fase 2, propuesta de Hermes:** el botón pide a Hermes, en modo solo lectura y con el fact, la mención y los
  candidatos ya descartados como contexto, una propuesta de nombre, tipo y, si el fact lo respalda, la relación
  (por ejemplo `relationship_to_user`). La persona la confirma antes de escribir. Es un caller nuevo del agente
  único, así que requiere la aprobación específica de Edgar (Hermes recién validado). Si se aprueba, se evalúa con
  la batería IA y casos sintéticos antes de integrarlo.

En ambas, la escritura la hace Core con la petición confirmada. Hermes no escribe y no se lanza una segunda
escritura que pudiera duplicar el fact.

## Contrato técnico (Core; sin cambios de IA ni de prompt)

Una operación nueva, `create_note_for_reference`, con la misma forma que `update_fact_reference`:

```json
{"note_id": "<nota que contiene el fact>", "fact_locator": "...",
 "reference_index": 0, "mention": "Tomeu",          // reference_index para pendiente, mention para fragmento
 "new_note": {"type": "person", "name": "Tomeu"},
 "expected_revision": 7, "expected_source_hash": "...", "request_id": "notes-…"}
```

Core, en **una sola unidad atómica**, con la misma intención de transacción duradera y el mismo commit de historia con dos notas que ya usa `move_fact` (`odyssey_core/direct_note_mutations.py`):

1. Comprueba revisión y hash de la nota origen (conflicto → nada cambia).
2. Valida `type`/`name` contra el NoteSchema, como cualquier creación de Core.
3. Crea la nota (ID estable nuevo, cuerpo vacío) y reescribe solo esa referencia del fact para que apunte a
   ella. No toca otros facts ni otras referencias, y no deduplica globalmente.
4. Registra un único commit de historia con las dos notas afectadas y reindexa ambas.
5. Es idempotente por `request_id`: un reintento devuelve el mismo resultado y no crea una segunda nota.

**Deshacer** (`undo_create_note_for_reference`, mismo `request_id`): si la nota nueva sigue sin contenido, sin
propiedades y sin otros backlinks, y la nota origen está en la revisión que dejó la creación, devuelve la
referencia a su estado pendiente anterior, con sus candidatos, y hace soft-delete de la nota nueva, todo en una
unidad. Si algo cambió después, el deshacer se rechaza con un mensaje honesto y no se fuerza nada.

## Fase B: la nota confirmada por el WRITE habitual (26/12/2026)

**Fallo real (Edgar, DEV 26/12).** Al crear «Rafa» desde su referencia gris, la nota quedó vacía. El fact y el
mensaje original decían que era su tío y la pareja de Noelia. La fase A no llamaba a ninguna IA.

**Decisión de Edgar (26/12).** La persona confirma nombre y tipo. Hermes recibe el fact, el mensaje original, el
contexto anterior pertinente y el NoteSchema efectivo, y reutiliza el flujo WRITE habitual para las propiedades,
facts y enlaces respaldados. Creación y enlace de la referencia original son atómicos, con undo e idempotencia.
No hay lógica por familia o tipo ni un segundo mecanismo de escritura.

### Flujo
1. La UI envía `create_note_for_reference` con `message`: la petición visible, p. ej. «Crear la nota «Rafa»
   (Persona) para esta mención». Solo el diálogo la envía; sin `message` sigue la fase A.
2. Runtime (`_confirmed_reference`) solo comprueba lo técnico:
   - el tipo existe y no tiene `managed_by`;
   - la revisión y el hash de la nota son los vistos;
   - la referencia sigue pendiente, es singular y no es de grupo.

   Después busca, **solo en las conversaciones de esa persona**, el turno cuyo `request_id` escribió el fact (o su
   unidad de cola). De ahí salen el mensaje original y los turnos anteriores.
3. `execute_product(..., confirmed_reference=…)` ejecuta un WRITE de cola ordinario. El agente único recibe
   `core_context` (`core_event: confirmed_reference_creation`, el fact existente y el mensaje original) y el
   contexto de conversación, y planifica con sus herramientas habituales. Core solo fija lo que no decide el
   modelo:
   - la referencia `r0` es nueva, con el nombre y el tipo confirmados;
   - la petición es una sola unidad WRITE.

   Lo demás (propiedades, facts y enlaces) es el plan del agente. El prompt no cambia.
4. Core (`_execute_single_units`):
   - comprueba el `ReferenceBinding` antes de cualquier efecto (`REFERENCE_BINDING_STALE` o `_UNAVAILABLE`);
   - escribe la unidad;
   - dentro del **mismo lote atómico**, apunta la referencia original a la nota creada (`bind_pending_reference`,
     compartido con la fase A).

   Si algo falla, no persiste nada.
5. Runtime guarda las imágenes previas y posteriores de las notas tocadas en
   `<raíz de conversación>/reference-creations/<request_id>.json`, sin exponerlas en la respuesta. La UI muestra
   el mensaje de Hermes y «Deshacer».
6. `undo_reference_creation {creation_request_id}`: restaura las notas previas (nueva revisión) y hace
   soft-delete de la nota creada, en un lote. Solo funciona si cada nota sigue exactamente como la dejó la
   creación; si no, `UNDO_UNAVAILABLE`.
7. Idempotencia: el mismo `request_id` devuelve la creación registrada, sin una segunda nota. Un reintento con
   otro ID falla porque la referencia ya no está pendiente.

Límite conocido: el enlace atómico solo existe en la ruta de unidades simples (la que fuerza el plan). Las rutas
relacional y masiva no lo reciben.

### Resultados (26/12, agente único real, fixtures sintéticas, `regression_battery`)

Casos de `tests/regression/cases/reference-create-note.json`: 4 ejecuciones, 0,013 USD. En las cuatro hubo una
sola nota nueva, la referencia original quedó enlazada en el mismo commit, el fact original no se duplicó ni
cambió de redacción, y el replay con el mismo ID no tuvo efecto físico.

| Caso | Evidencia | Consecuencia |
|---|---|---|
| J1 | «Ayer comí con mi tío Rafa y su pareja Noelia.» | Rafa con `relationship_to_user: tío`; la pareja la conserva el fact original, enlazado a Rafa y a Noelia (visible en los backlinks de Rafa) |
| J2 | «Ayer comí con Rafa.» | Nota sin propiedades: nada inventado |
| J3 | «…mi tío Rafa. Por la tarde… café con Noelia, la enfermera.» | Solo `tío`; sin relación con Noelia |
| J4 | Turno anterior: «Mi tío Rafa se ha mudado a Zaragoza con su pareja Noelia.» | `tío` y un fact en Rafa con enlace a Noelia; «Zaragoza» pendiente (no hay nota) |

Undo y replay, comprobados sin modelo sobre el estado real de J1:
- el replay con el mismo ID devuelve la misma nota;
- el undo restaura la referencia y el cuerpo de la nota de origen, y hace soft-delete de Rafa;
- un segundo undo se rechaza.

En J1 el esquema de pruebas no tiene propiedad de pareja, y el agente no añadió un segundo fact porque el original
ya lo recoge. Es la regla de no duplicar; no se añadió ninguna instrucción por caso.

### Verificación antes del deploy (26/12, por decisión de Edgar: sin batería histórica completa todavía)

**Alcance justificado.** En el WRITE ordinario el cambio solo toca tres puntos, y los tres son inertes sin una
referencia confirmada:
- `_execute_single_units` recibe `binding_outcome` vacío y `reason` sigue en `None`;
- `plan()` solo llama a `_bind_confirmed` si hay una referencia confirmada;
- `_keep_reference_creations` solo actúa si una acción trae `reference_creation`.

La fase A pasa a usar el helper compartido `bind_pending_reference`. El prompt y la semántica del agente no
cambian. Por eso basta con pruebas deterministas de esas rutas y una regresión live dirigida a WRITE con creación,
propiedades y enlaces.

**Pruebas deterministas.**
- Nuevo `tests/runtime/test_reference_creation_runtime.py` (6 tests): reproduce por el `RuntimeComposition` real
  el plan grabado en live de J1, sin modelo. Comprueba:
  - las pruebas que recibe Hermes (fact, mensaje original, turno anterior);
  - una sola nota nueva con `tío` y la referencia enlazada;
  - que ningún fact se duplica y que no cambian otras notas;
  - que el replay con el mismo ID no vuelve a llamar al modelo y que un ID nuevo no crea otra nota;
  - el undo exacto y su rechazo, tanto al repetirlo como tras un cambio posterior;
  - que una vista caducada no crea nada ni llama al modelo;
  - que otra cuenta no alcanza el registro de undo.

  Cubre los dos defectos que antes solo aparecían en live.
- Suites dirigidas de Core WRITE, cola, entrega, edge, planner y `tests/regression`: 840 pasan (2 xfail
  conocidos). Web y edge: 135 pasan.

**Regresión live dirigida** (9 ejecuciones de 7 casos existentes, 0,044 USD), comparada caso por caso con la
auditoría del 25/12:

| Caso | Antes (25/12) | Ahora |
|---|---|---|
| REG-ENRICH-PERSON-NEW-KNOW, PERSON-EX-KNOW, NAMEMATCH-ASSERTED-INFO | PASS | PASS |
| REG-REL-REAL-NONFAMILY | PASS (aislado 1/9) | PASS |
| REG-WRITE-G01 | PASS | PASS |
| REG-WRITE-G07-RITA | PASS | PASS (Rita→Margarita Bertran, Tomeu→Bartomeu Grau, conjuntos exactos) |
| REG-ENRICH-LOC-NEW ×3 | FAIL_PREEXISTING (D02) | FAIL_PREEXISTING (D02): cadena incompleta 3/3, sin Barcelona |

Sin divergencias atribuibles al cambio. La única diferencia con el 25/12 está en G01: también crea «Cine de Plaza
Nova» y un evento, algo que el oráculo admite. Repetida ×2 en el candidato y ×2 en `dev` 994965b0, la base
también lo crea en 1 de 2 ejecuciones, así que es variabilidad del modelo. Veredictos por ejecución en
`verdicts-rafa-20261226.json`, junto a los dossiers en `~/.local/state/odyssey/createnote-20261226/`.

## Recordatorios: por qué sus referencias difieren y cómo reutilizar la fase B (diagnóstico, 26/12; sin cambios)

### Qué difiere hoy (código de `dev`)
| Aspecto | Fact de una nota ordinaria | Recordatorio (`managed_by: reminders`) |
|---|---|---|
| Dónde vive la referencia | Marcador `odyssey:refs` del fact (rol, mención, `target_id`, motivo, candidatos, grupo), direccionable por `fact_locator` + índice | Enlaces confirmados en `about` (frontmatter, lista de IDs); pendientes en el comentario `odyssey:reminder-refs` del cuerpo, solo `{mention, candidate_ids}`, sin rol, motivo ni grupo, direccionados por su posición en la lista (`reminder_notes.with_pending`/`parse_pending`) |
| Qué admite el plan | `existing`, `self`, `ambiguous`, `new` y pendiente sin candidatos (`not_found`) | `link_refs` solo `existing`, `self` o `ambiguous` (`agent.py`, validación de filas de recordatorio). Una mención `new` o sin candidatos no se representa: queda solo en el texto. Es el defecto abierto REG-REM-SHORT-NAME (README, «pendiente de corrección»). Ojo: no figura en la tabla de `KNOWN-DEFECTS.md` |
| Quién escribe | Core (`_execute_single_units`, `DirectNoteMutationService`) | Solo `ReminderService`/`NoteReminderStore` (revisión del recordatorio, historia Git propia, refresco de índice). `DirectNoteMutationService` rechaza las notas con `managed_by`, así que la fase A/B no puede tocar un recordatorio |
| Estado operativo | — | `reminder_fires` en SQLite, por ID de recordatorio (entregado, descartado, pospuesto); Web Push deduplica por clave de disparo |
| UI | Chip gris en Hades: buscar, Atlas, fragmento, grupo y «Crear nueva nota» | `reminders.js` `pendingRow`: «confirmar candidato» o «ninguno», vía `update {links, pending_links}`. Sin búsqueda ni creación |
| Origen para Hermes | El `request_id` del fact lleva al turno que lo escribió | El recordatorio no guarda su `request_id` de origen; solo su historia Git lo tiene. Hay que localizarlo (pendiente de verificar) o usar el texto del recordatorio como evidencia |

### Cómo reutilizar el mecanismo de la fase B sin duplicar lógica (propuesta, no implementada)
1. **Un solo flujo:** la misma operación `create_note_for_reference`, el mismo WRITE de cola con
   `confirmed_reference`, el mismo plan forzado (`r0` nuevo, una unidad) y el mismo registro y undo exacto
   (`reference-creations/<request_id>.json`, imágenes antes/después). Solo cambia **el destino del enlace**:
   `ReferenceBinding` pasaría a tener dos formas de origen, `fact` (hoy) y `reminder_pending` (`reminder_id`,
   revisión, índice del pendiente).
2. **El enlace dentro del mismo lote atómico.** El recordatorio es una nota Markdown de la bóveda: el paso de
   enlace reescribiría su frontmatter (`about` + el ID creado) y su comentario de pendientes (sin ese elemento).
   Usaría las funciones puras que ya existen (`spec_to_metadata`, `with_pending`), sin un codec nuevo, y
   incrementaría la revisión como lo hace `NoteReminderStore.update`. Si algo falla, se revierte todo.
3. **Estado operativo intacto:** el ID del recordatorio no cambia, así que `reminder_fires`, la deduplicación de
   push y los disparos ya gestionados se conservan. Cambiar `about` no altera el ancla ni los disparos.
   Habría que comprobarlo con un test: un recordatorio con un disparo pospuesto mantiene su estado tras la
   creación y tras el undo.
4. **Evidencia para Hermes:** el texto del recordatorio, la mención y el mensaje original si se localiza. Para
   eso haría falta guardar el `request_id` de origen al crear el recordatorio (un campo operativo, no del
   NoteSchema), lo que pide decisión.
5. **Requisito previo independiente:** para que haya algo gris que crear, el plan debe poder dejar en un
   recordatorio una mención `new` o sin candidatos como pendiente, que es la corrección del defecto
   REG-REM-SHORT-NAME. Es un cambio del contrato del agente y de su validación: necesita aprobación y
   regresión propia.

### Riesgos y preguntas
- **R1.** `NoteReminderStore` tiene su propio commit de historia; dentro del lote WRITE habría uno solo. Hay que
  confirmar que el journal de recordatorios no espera un commit propio por cambio.
- **R2.** La concurrencia con el emisor de push y el notificador: leen la nota y los fires. Se escribe con la
  revisión esperada (`replace_text_if_unchanged`), así que un cambio concurrente aborta la creación, no la
  pisa.
- **Q1.** ¿Se corrige primero REG-REM-SHORT-NAME (pendientes sin candidato y menciones `new` en
  recordatorios)? Sin eso, la UI de recordatorios casi nunca tendría un gris que crear.
- **Q2.** ¿Se guarda el `request_id` de origen en los recordatorios nuevos, para darle a Hermes el mensaje
  original?

## Fuera de alcance de esta propuesta

- Referencias colectivas o de grupo (añadir un miembro nuevo): esperan a decidir la política de grupo.
- Recordatorios con «Por identificar»: mismo patrón, pero el recordatorio guarda la referencia en otro almacén.
  Se haría en una segunda fase.
- Persistir alias o `name_variants` automáticamente (decisión de Edgar: nunca sin decisión explícita).

## Pruebas previstas

- Core: atomicidad (fallo inyectado tras crear → nada persiste), conflicto de revisión, idempotencia por
  `request_id`, deshacer válido y deshacer rechazado tras un cambio posterior, NoteSchema de tests inyectado.
- UI: mobile smoke sobre el mundo sintético (crear y enlazar, chip actualizado, backlink en la nota nueva,
  deshacer), y comprobación de que el fact sigue existiendo una sola vez.
- Regresión: un caso sintético en `tests/regression` (referencia pendiente sin candidato → crear → una sola nota
  y un solo fact).

## Decisiones que necesita Edgar

1. ¿Empezar por la fase A (sin IA) y dejar la propuesta de Hermes (B) para después, con su aprobación aparte?
2. ¿Limitar el selector a los tipos sin `managed_by` (recordatorios y similares excluidos)?
3. ¿Deshacer solo como aviso inmediato (como el de fragmento) o también desde el historial de la nota?
4. ¿Incluir los recordatorios «Por identificar» en la primera fase o dejarlos para la segunda?
