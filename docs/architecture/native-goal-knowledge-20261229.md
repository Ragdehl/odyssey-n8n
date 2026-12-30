# Objetivo y Conocimiento como tipos nativos del NoteSchema (29/12/2026)

**Decisión de producto de Edgar (29/12):** Objetivo (`goal`) y Conocimiento (`knowledge`) son tipos **nativos** del NoteSchema canónico. Cualquier cuenta los tiene, active o no a Quirón. Crear tipos por usuario queda como excepción, no como requisito para funciones nativas.

**Estado:** rama `feat/native-goal-knowledge-20261229` (desde `dev` `6a6981bf`). Sin merge ni despliegue. Sin llamadas live.

## 1. Auditoría (antes del cambio)

| Pieza | Hallazgo |
|---|---|
| `config/note-schema.json` | 8 tipos: project, document, person, task, event, location, calendar_day (gestionado) y reminder (gestionado). Sin `goal` ni `knowledge`. |
| `config/agent-templates/quiron.json` | `goal` y `knowledge` solo como `suggested_types`, con su definición completa copiada en la plantilla. |
| Esquema efectivo por cuenta (`_load_workspace_schema`) | Cada espacio publica una **copia** del esquema canónico en `state/schemas/<workspace>/note-schema.json` la primera vez. Hefesto edita esa copia; el canónico solo llega a cuentas existentes mediante `upgrade_published_schema`. |
| `odyssey_core/schema_upgrade.py` | Aditivo: campos de metadatos opcionales, propiedades y metadatos de Calendar, y tipos **gestionados** completos (Recordatorios, 24/12). No añadía tipos ordinarios. |
| Hefesto / Forge | Nunca elimina un tipo ni una propiedad (`validate_publish_compatibility`). Por tanto, un tipo ausente en una cuenta nunca fue descartado por la persona. |
| Quirón (`type_plan`, `evolve_changes`, `agent_types`) | Cada rol es `present`, `reused` (otro tipo elegido por la persona, `type_bindings`) o `missing`. Si falta, se prepara un borrador de Hefesto con la definición de la plantilla. |
| Hades | El listado de inicio ya muestra **todos** los tipos del esquema, aunque no tengan notas (contraídos). Las etiquetas salen de `presentation.names`; los iconos, de `TYPE_PRESENTATION` en `notes.js`. |

## 2. Cambio

- **Fuente única.** `goal` y `knowledge` pasan a `config/note-schema.json`, justo después de Tarea. La definición es exactamente la que Hefesto publicaba desde la plantilla validada: se generó con `evolve_changes` y `compose_evolve_proposal` sobre el esquema de `dev` y pasa `validate_publish_compatibility`.
  - Objetivo: `goal_state`, `target_date`, `parent_goal` (→ goal, jerarquía), `tasks` (→ task), `goal_progress` y `knowledge_progress`.
  - Conocimiento: `knowledge_state`, `prerequisites` (→ knowledge) y `goals` (→ goal).
  - Ambos llevan traducciones es/ca/fr/en.
- **La plantilla de Quirón ya no copia definiciones.** `suggested_types` solo lleva `{id, alternatives}`. `agent_templates._load` lee la definición del esquema canónico; un id que no exista allí es un error de plantilla. Todo lo demás (preparar con Hefesto, alternativas, progreso) sigue igual.
- **Migración aditiva** (`upgrade_published_schema`): un tipo ordinario del canónico que falta en la cuenta se añade **entero**, con estas condiciones:
  - nunca sobre un tipo que la cuenta ya tenga con ese id: es de la persona y no se toca;
  - solo si el esquema publicado sigue siendo válido con la misma validación de Hefesto. Primero se prueban todos los tipos juntos; si no valen, cada uno por separado. Un tipo que no cabe se deja fuera, nunca se fuerza;
  - no cambia nada más: ni otros tipos, ni propiedades, ni metadatos, ni notas, ni IDs.

  El cambio de digest del esquema hace que el arranque reconstruya los índices (mecanismo existente).
- **La elección de la persona prevalece.** Si alguien eligió antes otro tipo para un rol (p. ej. Objetivo servido por Proyecto), Quirón sigue usando ese tipo aunque ahora exista `goal`: `type_plan` y `_agent_space` miran antes el binding. Se puede deshacer con el binding a `null`.
- **Web.** Hades muestra Objetivo (icono de diana) y Conocimiento (icono de libro) con tonos claros y oscuros y etiquetas de respaldo en los 4 idiomas. Además:
  - las filas con progreso nombran la propiedad traducida en el tooltip y en `aria-label` (antes, el id: «knowledge progress»);
  - el porcentaje ya no se parte en móvil;
  - en el espacio del agente, los medidores pasan a otra línea en vez de comprimir el nombre.
- **Defecto preexistente corregido.** El cliente web rechazaba las respuestas `agent_space`, `agent_types` y `agent_activation` («Respuesta de notas no compatible»), así que en el navegador no se veían el espacio de Quirón ni su seguimiento periódico. Las pruebas web renderizaban la sección directamente y no pasaban por el cliente. Ahora se aceptan con la misma comprobación de forma que las demás respuestas de Olimpo, con un test de regresión.

## 3. Consumidores

| Consumidor | Efecto |
|---|---|
| Hermes / agente único | Ve los tipos por el NoteSchema, sin cambiar el prompt. `goal_progress` y `knowledge_progress` no son escribibles: Core los calcula al leer (comprobado con `build_write_capabilities`). Puede crear objetivos y conocimientos en una conversación normal. |
| Hades | Las categorías aparecen aunque estén vacías. Se reutilizan la ficha, el listado, los filtros, el «Contiene», los backlinks y el progreso. |
| Quirón | Los tipos están `present` en cualquier cuenta: no pide prepararlos. El espacio reutiliza las mismas filas de Hades. |
| Hefesto | Puede ampliar los tipos nativos (propiedades opcionales, facetas) como cualquier otro tipo. No puede eliminarlos. |
| Cronos | Las tareas enlazadas a un objetivo aparecen como siempre. `goal.target_date` no tiene rol de Calendar, igual que `project.target_date` (coherencia con el core; sin rediseño). |
| Iris | `odyssey_progress` y el SQL de solo lectura sirven igual para cuentas nuevas y migradas. |

## 4. Ejemplos de migración

| Cuenta (sintética en los tests) | Resultado |
|---|---|
| Nueva | Recibe la copia del canónico con los 10 tipos. La actualización no hace nada. |
| Existente sin estos tipos | Se añaden `goal` y `knowledge` tal cual el canónico, al final de la lista; el resto queda idéntico. Idempotente. |
| Existente con tipos y propiedades propios (p. ej. `recipe`, `person.nickname`) | Se conservan intactos; se añaden los nativos. |
| Ya preparó `goal`/`knowledge` con Hefesto para Quirón | Las definiciones coinciden: no cambia nada. |
| Tiene un `goal` propio, distinto | Su `goal` no se toca. Se añade `knowledge`, cuyo `goals` enlaza a su Objetivo. |
| Conflicto (p. ej. `goals` ya es un campo de texto filtrable en otro tipo) | No se añade ninguno: el progreso de Objetivo cuenta Conocimientos y Conocimiento enlaza a Objetivos. El esquema queda como estaba. Quirón sigue pudiendo usar otros tipos o prepararlos con Hefesto. |
| Su Tarea no declara compleción (estados editados con Hefesto) | No se añaden: el progreso de Objetivo cuenta las tareas por su compleción. |
| Eligió Proyecto para el rol Objetivo | Se añade el tipo nativo, pero Quirón sigue con Proyecto. |

**Impacto en DEV (pendiente de comprobar antes de desplegar):** no he leído el esquema publicado de la cuenta de Edgar. Si ya tiene `goal`/`knowledge` creados por Quirón con Hefesto, nada cambia. Si no, se añaden al arrancar y se reconstruyen los índices una vez. En ningún caso se modifica una nota.

## 5. Rollback

- **Código:** volver al commit anterior. El esquema publicado conserva `goal` y `knowledge`; el código anterior los trata como tipos de la cuenta y Quirón los ve `present` (la plantilla anterior trae la misma definición). La actualización antigua no los elimina (test `test_rollback_to_a_template_without_them_keeps_the_published_types`).
- **Datos:** si se quisiera el esquema previo exacto, se restaura `state/schemas/<workspace>/note-schema.json` desde la copia previa al despliegue (procedimiento habitual con el runtime parado). La migración no toca notas.

## 6. Pruebas

- **Nuevos tests:**
  - `tests/core/test_native_goal_knowledge_types.py` (12 tests): definición y relaciones; Quirón lee la definición nativa; cuenta nueva; cuenta existente; personalizaciones conservadas; tipo propio con el mismo id; tipo ya preparado con Hefesto; conflicto; tarea sin compleción; rollback; binding previo; archivo de esquema actualizado en disco sin tocar notas.
  - Test web `the browser accepts an agent's space…`.
- **Tests ajustados**, porque daban por hecho que el canónico no tenía estos tipos: registro de tipos (`test_note_schema.py`), roles de Calendar sobre un esquema anterior, conflicto de campo filtrable (ahora sobre el Objetivo nativo) y progreso de objetivos en el onboarding.
- **Batería offline completa** (`-m "not historical_experiment"`, filtro del hook) y **web** (20 ficheros): resultados en el informe de la rama.
- **Chromium** (`chromium-headless-shell`, sandbox activo, 1365×900 y 390×844):
  - **Backend:** el real (`RuntimeComposition.notes`) sobre una bóveda sintética. Su esquema se publicó **sin** los tipos nativos y se cargó con `_load_workspace_schema`, así que las capturas muestran una cuenta migrada.
  - **Capturas** en [evidence/native-goal-knowledge-20261229](evidence/native-goal-knowledge-20261229/):
    - Hades: escritorio, móvil, tema claro, y cuenta vacía en escritorio y móvil;
    - ficha de objetivo (escritorio) y de conocimiento (móvil);
    - espacio de Quirón (escritorio y móvil).
  - **Comprobaciones:** sin desbordamiento horizontal y ningún medidor fuera de su fila.
  - **Límites:** es un smoke visual sintético, no un E2E de DEV. Sin n8n, autenticación real, calendario ni recordatorios («Plan» y «Revisiones» aparecen como no disponibles).

## 7. Observaciones fuera de alcance (no tocadas)

- Los valores de enumeración se muestran como id (`active`, `learning`) en todas las fichas, también en Tarea y Proyecto: el esquema no declara etiquetas de valor.
- En la ficha, los nombres de propiedad se capitalizan por CSS en todos los tipos.
- `goal.target_date` no aparece en Cronos, igual que `project.target_date`.

## 8. Comprobación de DEV y validación live (29/12, autorizadas por Edgar)

**Esquema publicado de DEV, solo lectura:** se cargó en memoria, sin escribir el fichero ni leer notas, y se ensayó la migración con el código de la rama.
- **Cuenta principal de DEV:** 8 tipos, sin `goal` ni `knowledge`. La migración añade exactamente esos dos. No cambia ningún otro tipo, los metadatos quedan iguales y el resultado pasa `validate_publish_compatibility`.
- **Cuentas del motor B (3, sintéticas o de invitado):** el mismo resultado. Son un despliegue aparte y este despliegue no las toca.

**Live sintético:**
- **Montaje:** runner real (`regression_battery`, agente único), cuenta sintética y esquema de producto, en `tests/regression/cases/native-goal-knowledge.json`.
- **Volumen y coste:** 8 ejecuciones, **0,0230 USD** de un tope de 0,06. Sin rechazo económico.
- **Evidencia:** `~/.local/state/odyssey/native-types-live-20261229`.

| Caso | Resultado |
|---|---|
| N1 ×2: «Me he propuesto ser ingeniera de IA aplicada para el 30 de junio de 2027» | **PASS 2/2.** Objetivo nuevo con `target_date` 2027-06-30. `goal_state` queda vacío en r1 y `active` en r2. |
| N2: subobjetivo «primer sistema RAG evaluable» | **PASS.** Objetivo nuevo con `parent_goal` = objetivo existente; sin duplicados. Pone `goal_state` = `active`. |
| N3: «empezando a aprender búsqueda vectorial…; antes necesito dominar los embeddings» | **PASS.** Conocimiento nuevo con `goals` = [sistema RAG], `prerequisites` = [Embeddings] y estado `learning`. |
| N4: «Ya he comprendido los embeddings» | **PASS.** Embeddings pasa a `understood`; sin notas nuevas. |
| N5 (contraejemplo): «Ayer leí en el tren un artículo sobre embeddings» | **PASS.** Sin objetivo ni conocimiento nuevos ni cambios de estado. Crea un Documento para el artículo y un fact enlazado a Embeddings. |
| N6 ×2: «Para mi objetivo del sistema RAG tengo que indexar 100 documentos de prueba» | **1/2.** r2 crea la Tarea y la añade a `goal.tasks`. r1 solo registra el fact enlazado al objetivo, sin crear la tarea: registra de menos, sin datos falsos. |

**Lectura:**
- El fallo parcial de N6 y el `goal_state` = `active` deducido de «me he propuesto» o «quiero» son comportamiento del planificador sobre estas definiciones. No dependen de que los tipos sean nativos: son idénticos a los que Quirón ya creaba con Hefesto, y el prompt no cambia.
- Se registran como observaciones, sin cambiar prompts (fuera de alcance).

### N6: ¿regresión causada por el cambio?

**No hay evidencia de que lo sea.** Los dos planes (`plans/REG-NAT-TASK-N6-r1|r2.json`) usan el mismo prompt y el mismo esquema:
- **Ambos** resuelven bien el objetivo existente.
- **r1** clasifica «tengo que indexar…» como una obligación que se registra en SELF. Su diagnóstico VESTA dice: «el mensaje no … solicita crear o vincular una tarea».
- **r2** lo clasifica como una tarea nueva y la añade a `goal.tasks`.

La diferencia está en si una obligación en primera persona crea una Tarea. Eso depende del prompt del agente único y del tipo Tarea, y ninguno de los dos cambia en esta rama: `git diff 6a6981bf..HEAD -- odyssey_runtime/prompts odyssey_runtime/single_agent` está vacío.

Sí cambia la disponibilidad del tipo Objetivo:
- antes, en una cuenta sin Quirón, «mi objetivo del sistema RAG» no podía resolverse a una nota Objetivo, así que no hay línea base idéntica;
- en una cuenta que preparó Objetivo con Hefesto, la definición es la misma.

**Alcance:** registra de menos (el fact queda enlazado al objetivo) y no crea datos falsos. Medir la variabilidad previa exigiría una línea base live con el código anterior y un Objetivo preparado con Hefesto (unas 4 ejecuciones, unos 0,012 USD). No se ha hecho: requiere autorización.

## 10. Despliegue en DEV (29/12)

**Copia previa**, con el runtime parado: `runtime/rollback-dev-5a21f1c3-20261229`.
- 1631 ficheros con `SHA256SUMS`; los 696 del vault, verificados iguales al origen.
- Sin `public-edge.env`.
- `ROLLBACK.txt` con el procedimiento.

**Primer intento fallido.** El script exigía la salud del runtime en 60 s fijos. El runtime no había fallado: reconstruía los índices derivados por el cambio de digest del esquema y tardó unos 2 minutos. El script abortó antes de publicar los workflows. Se repitió y se completó (`df35e3e9`).

**Corrección genérica** (`wait_health` en `scripts/odyssey-dev`):
- espera mientras la unidad siga activa, con un tope configurable `ODYSSEY_DEV_HEALTH_TIMEOUT` (600 s por defecto, de 1 a 3600);
- falla en cuanto la unidad deja de estar activa o systemd la reinicia;
- avisa del progreso cada 30 s.

Tests en `tests/test_odyssey_dev_operator.py`: arranque de 150 s tolerado, tope respetado, valores inválidos rechazados, unidad caída y reinicio detectados.

## 9. Reflexión para una ampliación futura del Core (no implementada)

- **Catálogo nativo por módulos:** grupos de tipos nativos (aprendizaje, salud, finanzas…) que una cuenta puede mostrar u ocultar por preferencia, sin crear tipos por usuario.
- **Evolución versionada de definiciones nativas:** hoy solo se añaden tipos enteros, propiedades de Calendar y metadatos opcionales. Cambiar una definición nativa existente necesitaría una migración explícita por versión.
- **Etiquetas de valores de enumeración** en el NoteSchema, para mostrar «Activo» o «En aprendizaje» en vez del id.
- **Rol de Calendar para fechas objetivo** (de Objetivo y de Proyecto), si Edgar quiere verlas en Cronos.
- **Orden de categorías en Hades** común a cuentas nuevas y migradas (hoy los tipos migrados aparecen al final).
