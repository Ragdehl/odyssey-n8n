# Progreso como capacidad genérica de propiedades (diseño e implementación, 28–29/12/2026)

Decisión de producto de Edgar (28/12). **Implementado en la rama `feat/property-progress-20261228`, sin merge ni despliegue y sin gasto live** (§6). El diseño de §1–§5 se conserva como base; las decisiones tomadas al implementarlo están en §6. La entrada de cola está en el [roadmap](functional-roadmap.md#en-cola-sin-implementar-diseño-antes-de-construir).

## 1. Auditoría de lo que existe

| Pieza | Estado | Uso para el progreso |
|---|---|---|
| Propiedad `integer` con `minimum`/`maximum` (18 en el esquema) | Integrada | Base del modo manual y de cantidad/total. No hace falta ningún tipo de valor nuevo. |
| `constraints.from_hierarchy` (`note_queries._hierarchy_derived_value`) | Integrada | Precedente directo: un valor que se calcula al leer desde el Markdown actual, nunca se guarda y se declara en el NoteSchema. El progreso sigue el mismo patrón. |
| `editable_properties[].derived` → `derivedPropertyValue` (`odyssey_web/notes.js`) | Integrada en la ficha | Punto de enganche de la ficha: un campo `progress` junto a `derived`. |
| Backlinks (`NoteQueryService.backlinks`, `_backlink_occurrences`) | Integrados | No sirven como base: la decisión excluye contar todos los backlinks. Se usan solo las relaciones declaradas. |
| Relaciones `note`/`array[note]` con `target_types` (`task.project`, `task.parent_task`, …) | Integradas | Fuente del modo por relaciones, en dirección entrante o saliente. |
| `task.status` (enum con `completed` y `cancelled`) | Integrado | El significado de «hecho» no está declarado en ningún sitio. Lo declara la propia definición del progreso, sin código específico de `task`. |
| Hefesto: lista de restricciones aceptadas (`planner_capabilities._SUPPORTED_WRITE_CONSTRAINTS`, `forge.py`) | Integrada | Se añade la clave `progress`, que se valida igual que `from_hierarchy`. |
| Visualizaciones de Iris (`visual_spec`) | Integradas | Iris solo lee el valor calculado; no se necesita un tipo de gráfico nuevo. |
| Algo llamado «progreso» en notas | **No existe** | Lo único con ese nombre es el progreso técnico de una petición en la cola, que no tiene relación con esto. |

## 2. Diseño mínimo

Una restricción declarativa en cualquier propiedad `integer` de cualquier tipo, editable desde Hefesto:

```json
"constraints": {"minimum": 0, "maximum": 100, "progress": {"mode": "manual"}}
"constraints": {"progress": {"mode": "ratio", "current": "<prop integer>", "total": "<prop integer>"}}
"constraints": {"progress": {"mode": "relations", "sources": [
  {"type": "task", "via": "project", "direction": "incoming",
   "done": {"property": "status", "values": ["completed"]},
   "exclude": {"property": "status", "values": ["cancelled"]}},
  {"type": "goal", "via": "subgoals", "direction": "outgoing", "use": "progress"}]}}
```

- **Manual:** el valor guardado es el progreso (0–100) y se edita con el editor de enteros que ya existe.
- **Cantidad/total:** se calcula `current / total`. Si falta uno de los dos o `total ≤ 0`, el resultado es «no calculable».
- **Relaciones:** solo las relaciones listadas. Cada nota relacionada cuenta una vez, aunque llegue por varias relaciones (sin duplicados). Con `done`, cuenta como 0 o 1 y `exclude` la saca del denominador. Con `use: "progress"`, aporta su propio progreso calculado, y una nota sin base no entra en la media. El recorrido guarda las notas visitadas: un ciclo corta el recorrido y se informa (`cycle: true`), sin inventar nada. Sin ninguna nota que cuente, el resultado es «no calculable».
- **Salida (Core, al leer, nunca guardada):** `{"value": 0–100 | null, "basis": {"done": n, "total": m} | {"current": a, "total": b}, "state": "ok" | "not_computable" | "cycle"}`. Es determinista y no llama a ninguna IA. Se recalcula en cada lectura a partir del Markdown actual, así que sigue los cambios de los datos.
- **Validación técnica** (Hefesto y carga del esquema, nunca semántica): el modo debe ser conocido, las propiedades nombradas deben existir con el tipo adecuado y `via` debe ser `note`/`array[note]` hacia ese tipo. `progress` va solo sobre `integer`. En los modos calculados, el valor guardado se ignora y no se puede editar, igual que un valor derivado.

## 3. Interfaz: un único componente

Un componente `progressMeter(progress)` en `odyssey_web`: barra, porcentaje y base («3/5 tareas»), o «No calculable». Lo reutilizan:
- la ficha (vía `editable_properties[].progress`);
- las filas de listado y los backlinks (la proyección de resumen incluye el progreso calculado de las propiedades declaradas);
- la búsqueda;
- el espacio de Quirón, que muestra los objetivos con la misma fila y la misma ficha de Hades.

Iris lo recibe como un dato numérico más.

## 4. Fuera de alcance

Motor general de fórmulas, pesos, fechas objetivo, progreso persistido, contar backlinks no declarados, migración de datos reales y cambios en el esquema personal sin pasar por Hefesto.

## 5. Plan de implementación (rama separada, pruebas sintéticas)

1. Core: `_progress_value` en `note_queries`, junto a `_hierarchy_derived_value`; aceptación de la restricción en `planner_capabilities` y `forge`.
2. Proyección en el detalle, en las filas y en los backlinks.
3. Web: `progressMeter` y su uso en la ficha, las filas y los backlinks; textos en es/ca/fr/en.
4. Plantilla de Quirón: `goal` con `progress` por relaciones (tareas y subobjetivos), propuesto a través de la incorporación de tipos que ya existe.
5. Regresiones sintéticas: los tres modos, «no calculable», duplicados por dos relaciones, ciclo A↔B, `exclude`, actualización tras editar una tarea, y paridad Python/JS si el formato se calcula en los dos lados.

## 6. Implementación (28/12, rama `feat/property-progress-20261228`)

**Hecho, con pruebas sintéticas offline:**
- **Core** (`odyssey_core/property_progress.py`):
  - `ProgressReader` calcula los tres modos sobre una única instantánea de las notas. El índice de relaciones entrantes se construye una vez y solo si hace falta.
  - El redondeo es el contrato común `round_half_away` de `visual_spec`.
  - Salida: `{mode, state, value, basis}`, con `state` = `ok`, `not_computable` o `cycle`.
  - Manual: el valor guardado escalado a sus `minimum`/`maximum` (0–100 por defecto). Si el valor está fuera de rango, «no calculable».
  - Relaciones: una nota cuenta una vez aunque llegue por dos relaciones; `exclude` la saca del cálculo; una nota relacionada sin progreso propio calculable no cuenta. Un ciclo devuelve `cycle`, sin valor parcial.
- **Validación:**
  - `scripts/validate_note_schema.py` comprueba la forma de la declaración y el cruce entre tipos (propiedades existentes, relación de nota real entre los tipos, `progress` hacia una propiedad que lo declare). `planner_capabilities` comprueba la forma.
  - Un progreso calculado (`ratio` o `relations`):
    - no es capacidad de escritura del planificador, y Hermes nunca lo escribe;
    - no es campo de filtro ni en Hades ni en Atlas, porque no tiene valor guardado;
    - la edición directa lo rechaza (`FIELD_NOT_EDITABLE`).
  - El progreso manual sigue siendo editable y filtrable.
- **Consultas:**
  - `NoteSummary.progress` llega a los listados (incluida la búsqueda de Hades), a la ficha y a los backlinks (fuentes).
  - La frontera del runtime lo serializa solo si existe, así que los esquemas sin progreso no cambian.
- **Web:**
  - Un único componente, `progressMeter`: barra y porcentaje con su base («3 de 4», «5 relacionadas»), o «No calculable». La barra se limita al 100%, pero el texto muestra el valor real.
  - Lo usan la ficha, las filas de Hades, las referencias entrantes por propiedad y el espacio de los agentes.
  - El contrato del navegador conserva y comprueba `progress`. La ficha no ofrece editor para un progreso calculado.
- **Hefesto:**
  - Un campo `constraints.progress` en su salida estructurada. Al aplicarla, Core quita las claves nulas para dejar una declaración limpia.
  - Una frase en `hefesto-forge.txt` y `hefesto-evolve.txt` explica los tres modos y pide no declararlo sin petición de la persona ni inventar criterios de «terminado».
- **Quirón:**
  - El tipo Objetivo de la plantilla propone `knowledge_progress` en modo relaciones: los conocimientos enlazados por `goals` en estado entendido o aplicado.
  - Solo se propone si el tipo Conocimiento se crea en el mismo borrador o ya existe con su propio id. Si la persona sirve un rol con otro tipo suyo, ese tipo no tiene la relación y el progreso no se propone.
  - Como antes, la persona lo revisa con Hefesto y lo publica con su gesto.
  - El espacio del Olimpo muestra las notas con el mismo chip que las filas de Hades, más su progreso, sin botones propios.
  - Las instrucciones de guía de Quirón no cambian.

**Decisiones al implementar:**
- La aproximación de redondeo, el «no calculable» de un valor manual fuera de sus límites y el corte por ciclo siguen la regla «sin porcentajes inventados».
- En modo relaciones, `basis.done` cuenta solo las fuentes con `done`; si se mezclan con fuentes de progreso propio, la base visible es el número de notas contadas.
- No existe un tipo «tarea» en el código: «terminado» lo define siempre la declaración (`done`) o, desde el 29/12, la finalización que el tipo relacionado ya declara (`completion: true`, §7).

**Pruebas:**
- `tests/regression/test_property_progress.py` (REG-PROPERTY-PROGRESS, 12 casos): tres modos, deduplicación, ciclo, no calculable, el valor sigue a los datos, listados y backlinks, bóveda sin escribir, rechazos del validador y del planificador, edición directa, filtros, y propuesta de Hefesto con nulos.
- `tests/runtime/test_agent_onboarding.py`: el objetivo de la plantilla en el espacio (50%, «no calculable» y tipo reutilizado).
- Web: el componente, el espacio con el chip de Hades y el contrato del cliente.

**Pieza existente encontrada en la revisión:** la ficha de una tarea ya mostraba «· 1/2» en el título de «Contiene», calculado en el navegador. Desde el 29/12 es el mismo cálculo en Core y el mismo componente (§7).

**Revisión visual en Chromium (28/12, 23:55–00:20, sin API ni despliegue):**
- **Montaje:**
  - un servidor efímero en loopback, fuera del repo, en el scratchpad de la sesión;
  - el handler HTTP real del runtime (`odyssey_runtime.server._handler_for`), `RuntimeComposition` y `NotesQueryService` reales;
  - la UI real (`odyssey_web/notes.js`, `styles.css`);
  - la bóveda y el esquema sintéticos de REG-PROPERTY-PROGRESS, en un directorio temporal;
  - `chromium-headless-shell` con el sandbox activo, a 1365×900 y 390×844.
- **Resultado:**
  - la ficha muestra la barra, el porcentaje y la base («33% · 3 relacionadas», «50% · 2 relacionadas»), y «No calculable» donde no hay base o hay ciclo;
  - los valores coinciden con el oráculo de la regresión (33, 50, 25, 75, 40, 70 y el ciclo);
  - ningún «[object …]».
- **Hallazgo corregido:**
  - las filas de Hades mostraban un «No calculable» compacto y sin nombre por cada progreso declarado ([antes](evidence/property-progress-20261228/list-desktop-before-fix.png));
  - ahora una fila muestra solo los progresos calculados, y el tooltip lleva la propiedad y su base; el estado «No calculable» se explica en la ficha ([después, móvil](evidence/property-progress-20261228/list-mobile.png));
  - cubierto por una prueba web.
- **Capturas:** [ficha](evidence/property-progress-20261228/card-desktop.png), [ficha móvil sin base](evidence/property-progress-20261228/card-mobile-not-computable.png).
- **Límites:**
  - es un smoke visual sintético, no un E2E de DEV;
  - no se capturó el espacio de Quirón en el navegador (cubierto por pruebas web y de runtime);
  - las etiquetas de la fixture están en inglés porque el esquema de prueba no declara traducciones;
  - un progreso manual fuera de rango oculta en la ficha el número guardado tras «No calculable» (se puede editar con el lápiz).

**Pendiente de validación (necesita autorización):**
- **Live de Hefesto:** que proponga un progreso correcto cuando se le pide, y ninguno cuando no. El esquema y el prompt cambian, pero no se ha llamado al modelo.
- **Revisión visual en la app desplegada** (DEV), cuando se autorice el despliegue.
- **Iris:** resuelto el 29/12 con `odyssey_progress` en SQL de solo lectura (§7). Falta validar en vivo que Iris y Atlas lo usen.
- **Despliegue en DEV:** el esquema personal no cambia por desplegar. Un progreso solo existe cuando la persona lo publica con Hefesto.

## 7. Continuación (29/12, misma rama; aprobada por Edgar)

**Fuente de relaciones `completion: true`.**
- Una fuente puede contar con la finalización que el tipo relacionado ya declara: `note_queries.completion_of`, el mismo estado `calendar_role: status` con valores abiertos que usan las casillas de Tareas.
- El valor «hecho» cuenta 1, los abiertos cuentan 0 y cualquier otro valor queda fuera; por ejemplo, cancelada.
- Así no se fijan en la plantilla valores de estado universales.
- El validador rechaza `completion` sobre un tipo sin finalización declarada, y cualquier valor que no sea `true`.

**Objetivo general de Quirón.**
- La plantilla propone para Objetivo:
  - `parent_goal`, nota hacia Objetivo con `hierarchy`, para subobjetivos navegables en «Contiene»;
  - `tasks`, enlaces a las tareas de la persona;
  - `goal_progress`, en modo relaciones: tareas enlazadas por `completion`, más el `goal_progress` de cada subobjetivo.
- Es distinto de `knowledge_progress`, que no cambia y no se mezcla.
- Al preparar el borrador:
  - un enlace a un tipo que la persona no tiene (`tasks` sin tipo Tarea) se omite;
  - también se omite una fuente cuyo tipo no declara finalización o se sirve con otro tipo;
  - un progreso sin fuentes no se propone.
- `type_plan` solo trata como roles los tipos de la plantilla. Un enlace a tareas no convierte Tarea en rol del espacio.
- Como siempre, la persona lo revisa con Hefesto y lo publica con su gesto. Nada se migra sin consentimiento.

**Contador de «Contiene» unificado.**
- `ProgressReader.contained(note_id)` es el mismo recuento sobre los hijos directos por cualquier propiedad `hierarchy` de un tipo con finalización: hechos sobre hechos-o-abiertos.
- Se lee del esquema, no se declara.
- `NoteDetail.contains_progress` lo lleva a la ficha, y la web lo muestra con `progressMeter` en modo fracción.
- Conserva el texto «· 1/2» y la etiqueta accesible «1 de 2 completadas»; añade una barra pequeña.
- Diferencia de comportamiento: antes se contaban solo los hijos cargados en la página del navegador y con control de edición; ahora Core cuenta todos los hijos directos.
- Las casillas y su edición no cambian; nunca se marca el padre.

**Iris y SQL de solo lectura.**
- `ContextIndex.attach_progress` (conectado en la composición) registra `odyssey_progress(note_id, property_id)` en la misma conexión con autorizador que ya registra `odyssey_local_date`.
- Devuelve el porcentaje que calcula Core, o NULL si no hay base, hay ciclo o no está declarado.
- Usa una instantánea de la bóveda por consulta, creada solo si la consulta llama a la función.
- No se guarda nada, no hay vista ni tabla nueva y no se duplica el motor.
- `sql_schema()` añade una entrada descriptiva (no una tabla) con las propiedades declaradas, solo si hay alguna. Así Iris (recetas de gráficos) y Atlas (agente único y cadena) la conocen por la descripción del esquema SQL que ya reciben.
- **Consumidores** de esa entrada: el prompt de Iris (`_create`/`present_existing_read`), el `execute_sql` del agente único y la etapa Atlas de la cadena. Todos la reciben como datos.
- **Riesgo conocido:** el experimento `property_values` del 24/12 mostró que una vista añadida no se consultaba. Hace falta validación live.

**Hefesto.**
- `completion` se añade a la fuente de su salida estructurada.
- Si llega `false` (las salidas estructuradas rellenan todas las claves), se omite al aplicarla.
- La frase de progreso de sus dos prompts menciona la finalización que el tipo ya declara.

**Pruebas:**
- REG-PROPERTY-PROGRESS pasa a 16 casos: fuente `completion` (33% sin contar canceladas), contador «Contiene» en Core (50%, sin hijos, tipo sin tareas), SQL `odyssey_progress` (antes y después de conectar, NULL sin base y en ciclo, sigue a los datos, nada guardado) y dos rechazos nuevos.
- Prueba de runtime: objetivo de la plantilla con tareas, subobjetivo y conocimiento (67%, 100% y conocimiento aparte), y sin tipo Tarea.
- Web: el contador es el componente común con su etiqueta.
- Pytest completo en el hook (3c49e417); web 324/324.

**Chromium (29/12):**
- Mismo montaje que en §6, sobre el esquema de producto más los tipos preparados de Quirón, con datos sintéticos.
- [Tarea con «Contiene · 1/2»](evidence/property-progress-20261228/task-contains-counter.png), [objetivo en móvil](evidence/property-progress-20261228/goal-card-mobile.png) (67%, conocimiento 50%, subobjetivo en «Contiene») y [listado móvil](evidence/property-progress-20261228/goals-list-mobile.png).
- En las filas, un objetivo con dos progresos muestra dos barras: el nombre está en el tooltip, no visible.

**Pendiente de validación (propuesta, sin gasto hecho):**
- **Live de Hefesto:**
  - declarar «avance por tareas hechas» con `completion`;
  - no declararlo si no se pide;
  - preparar Quirón con y sin tipo Tarea.
- **Live de Iris/Atlas:** un gráfico del avance de mis objetivos que use `odyssey_progress`.
- **Despliegue en DEV:** presentar el resultado y pedir autorización.

## 8. Validación live y despliegue (29/12, autorización de Edgar: tope 0,05 USD)

**Ejecución:**
- cuenta B sintética nueva por ejecución, con el motor real y `gpt-6-luna`;
- registro de gasto por llamada, que se detiene cerca del tope;
- sin notas, cuentas ni esquemas personales.

**Gasto:** 77 llamadas, **0,0349 USD**, todas con precio, sin rechazos del proveedor.

Evidencia, fuera del repo: `~/.local/state/odyssey/progress-live-20261229/` (`run*/live.json`, respuestas de I1 y A1, registro de recetas de Iris y `run1-ledger.jsonl`). Las cuentas B se borraron tras cada ejecución.

| Caso | Resultado |
|---|---|
| Preparación de Quirón **con** Tarea | `goal_progress` = tareas por su finalización + subobjetivos; 0 llamadas al modelo |
| Preparación de Quirón **sin** Tarea (segunda cuenta, esquema inicial sin `task`) | sin `tasks`; `goal_progress` solo con subobjetivos; 0 llamadas |
| H1 Hefesto, progreso pedido | PASS: `project.task_progress` por `completion` de las tareas enlazadas por `project`, sin valores inventados |
| H2 Hefesto, control (presupuesto) | PASS: solo `budget_eur`, ningún progreso nuevo |
| I1 @Iris, gráfico del avance | **antes del ajuste, 1/4**; **después, 3/3** (67 y 100 con `odyssey_progress(n.id, 'goal_progress')`) |
| A1 lectura «¿cuánto llevo…?» | PASS ×2: 67 %, sin escrituras |

**Fallos de I1 antes del ajuste:**
- **Identificador mal formado.** La descripción listaba «Declared: goal.goal_progress», así que Iris llamó `odyssey_progress(n.id, 'goal.goal_progress')`: NULL y gráfico vacío.
- **Recálculo propio.** En dos ejecuciones Iris calculó a mano la proporción de tareas directas (50 %), sin el subobjetivo.
- **Dos fallos `InsightsProviderUnavailable`**, cuyo motivo no se conservó; la instrumentación del arnés se añadió después.

**Ajuste**, solo en la descripción de la función, que es texto de esta rama; el prompt de Iris no se toca:
- cita cada `property_id` tal como hay que pasarlo («'goal_progress' on goal notes»), sin el tipo;
- dice que es el progreso que muestra la nota y que recalcularlo con notas relacionadas omitiría sus fuentes declaradas.

Regresión: `test_read_only_sql_reaches_computed_progress_without_storing_it` comprueba el formato nuevo.

**Regresión histórica.** Respecto a `dev`, solo cambian los prompts de Hefesto, una línea cada uno, y los cubren H1 y H2. Para un esquema sin progreso declarado, que es el caso del de producto y de los esquemas existentes, el esquema SQL que recibe el agente único es idéntico byte a byte entre `dev` y la rama (sha `f900c2fb…`), y sus prompts no cambian. Por eso la batería histórica del agente único solo mediría variabilidad del modelo, y no se repite en live. La batería offline completa pasa en el commit.

