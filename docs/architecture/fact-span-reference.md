# Anclar una referencia a un fragmento de un fact (diseño, 21/12/2026)

Estado: **fase 1 integrada en `dev` y desplegada en DEV como `5b4a58e0` (22/12 21:13, autorizada por Edgar; rollback `20267721`)** (nota existente, grupo, pendiente y deshacer; la creación de nota nueva sigue siendo fase 2). Implementación: `anchor_fact_span` en Core con modos `target_id`, `target_ids`, `pending` y `clear`; botón de enlace por fact en modo edición (notas, días y hilos); selector por toque de palabras y el selector de referencias existente. Errores técnicos: `FACT_SPAN_ABSENT`, `FACT_SPAN_NOT_UNIQUE`, `FACT_SPAN_OVERLAP`, `FACT_SPAN_TARGET_PRESENT`, `FACT_SPAN_UNAVAILABLE` y `FACT_REFERENCE_OWNER_LINK`. Origen:

## Qué existe ya (reutilizable)
- **Core:** `DirectNoteMutations.update_fact_reference` resuelve una referencia pendiente, crea o edita un grupo (`target_ids`) o desenlaza un enlace en línea (`inline_target_id`). Está protegido por `expected_revision`/`expected_source_hash` y el bloqueo de ejecución, registra Git con el `request_id` y luego refresca los índices de la nota.
- **Formato:** los enlaces `[[ruta|texto]]` en el texto del fact y el bloque `odyssey:refs` v1 (`pending_reference`, `collection_member` con `group_id`). El lector de `refs` es estricto con las claves.
- **Índice:** los enlaces en línea y las `refs` con `target_id` producen backlinks; las pendientes no.
- **Interfaz:** `openFactReferenceEditor` es el selector compartido de Hades, Kronos y los hilos (búsqueda de notas, grupos y miembros). Una mención solo se pinta en línea si aparece **una única vez** en el texto visible; si no, el chip se añade al final.
- **Edge:** `_MUTATIONS` y los campos permitidos por operación, con Access y el actor ligado.

## Propuesta
Una mutación nueva de Core, `anchor_fact_reference`, más un modo de selección en la interfaz.

**Entrada:** `note_id`, `fact_locator`, `mention` (texto exacto seleccionado), `expected_revision`, `expected_source_hash`, `request_id` y exactamente uno de:
- `target_id`: una nota existente. Core inserta `[[ruta|mention]]` en su posición. El texto visible no cambia y es compatible con el rollback, porque solo usa enlaces que ya existen.
- `target_ids`: un grupo de 1–64 notas. Core añade filas `collection_member` con la `mention` y `group_id = manual:<request_id>`, el mismo formato que ya genera la edición manual de grupos.
- `pending: true`: un grupo o identidad gris sin candidatos. Core añade una `pending_reference` con `candidate_ids = []`; más adelante se resuelve con el selector actual.
- `create: {type, name}` (segunda fase): crea la nota con NoteSchema y la ancla en el mismo commit. Hoy no hay mutación directa de creación, así que es la parte de mayor coste.

**Comprobaciones de Core** (solo técnicas, sin juicio semántico):
- `mention` es una subcadena no vacía del texto visible del fact y aparece una sola vez.
- No se solapa con un enlace en línea ni con la mención de otra referencia.
- Los destinos existen y están activos, y no son la propia nota propietaria (`FACT_REFERENCE_OWNER_LINK`).
- La revisión y el hash coinciden.
- El fact tiene marcador `odyssey:fact`; los hechos legacy sin marcador no se editan.

**Atomicidad:** una escritura de un fichero bajo el bloqueo existente, un commit de Git y un refresco de los índices de la nota. Si algo falla, el comportamiento es el de las mutaciones directas actuales.

**Deshacer:** la inversa explícita ya existe: desenlazar (`inline_target_id`) o quitar miembros o el grupo. Tras guardar, la interfaz ofrece «Deshacer» con esa inversa y la nueva revisión. El historial Git conserva la versión anterior.

**Fuera de alcance:** relanzar la IA, alias globales, editar otros facts u otras notas, y cambiar el texto del usuario.

## Frases repetidas, solapes y móvil
- **Repetidas:** no se guarda posición, porque cambiaría el formato `refs` v1 y rompería el rollback. Si el fragmento aparece más de una vez, la interfaz pide ampliar la selección hasta que sea único (por ejemplo, «con mi familia» en vez de «mi familia»). Así el renderizado actual lo coloca en línea sin adivinar. En enlaces de destino único, la posición queda en el propio texto porque Core inserta el enlace en el lugar exacto; aun así se exige unicidad para que la petición no sea ambigua.
- **Solapes:** las palabras que ya pertenecen a un enlace o chip no se pueden seleccionar; se ofrece editar ese chip.
- **Móvil:** la selección nativa de texto choca con los chips y el desplazamiento. Se propone un modo «Vincular fragmento»: el fact se muestra como palabras tocables; se toca la primera y la última y se resalta el rango, con aviso en vivo de unicidad y solape. En escritorio también vale arrastrar para seleccionar. Después se abre el selector existente con «Nota», «Grupo», «Dejar pendiente» y, en la segunda fase, «Crear».

## Permisos y aislamiento
Mismo camino que `update_fact_reference`: operación en la lista del edge, Access y actor ligado, y DEV/PROD aislados. Sin IA, sin red externa y sin datos fuera de la nota.

## Mapa de impacto
| Capa | Cambio |
|---|---|
| `odyssey_core/direct_note_mutations.py` | método `anchor_fact_reference` (reutiliza `_load_current`, `replace_atomic_fact`, `_begin_history`/`_record_history`) |
| `odyssey_core/atomic_facts.py` | sin cambio de formato; quizá un ayudante de rangos visibles compartido con el renderizado |
| `odyssey_runtime/composition.py`, `server.py`, `public_edge.py` | enrutado, validación de carga y lista de mutaciones permitidas |
| `odyssey_web/notes-client.js`, `notes.js`, `app.js` | operación nueva, modo de selección, reutilización de `openFactReferenceEditor` en notas y en hilos, «Deshacer» |
| `odyssey_web/ui-text.js`, `styles.css` | textos en es/ca/fr/en y estilos del rango seleccionado |
| Pruebas | Core: unicidad, solape, legacy, propietaria, revisión obsoleta, enlace, grupo, pendiente y backlinks tras el refresco. Edge: lista de permitidas. JS: toque de palabras, aviso de unicidad, móvil y escritorio. Regresión: el caso «mi familia» del 21/12 |
| Docs | contrato MVP (edición explícita de referencias) y este documento |

Coste estimado: medio para enlace, grupo y pendiente; la creación atómica añade una mutación de creación con NoteSchema. Riesgo principal: la experiencia de selección en móvil, que debe probarse en Chromium a 390 y 1280 px.

Maqueta estática, solo visual y con datos sintéticos: [mockups/fact-span-reference.html](mockups/fact-span-reference.html).

## Verificación de la fase 1 (22/12/2026)
- **Base:** fusionada con `dev` `e3a06308` (seguimiento de hilos, revisión, agentes). Hubo cuatro conflictos mecánicos en listas de operaciones, catálogos de texto y el final de la hoja de estilos; se conservan las adiciones de ambos lados.
- **Seguimiento de hilos:** el anclaje y el deshacer disparan `odyssey:notes-mutated`, así que el seguimiento se recalcula. Un fragmento dejado pendiente vuelve a poner en pendiente el hilo que escribió el fact; un grupo de notas existentes lo resuelve; `clear` es el inverso exacto. Prueba: `tests/regression/test_fact_span_anchor_follow_up.py`, que pasa por la operación del runtime, con lista y carga coherentes.
- **Regresión «mi familia»:** el mismo archivo reproduce en sintético el fallo del 21/12 (mención colectiva en texto plano). Contraejemplo: un fragmento repetido se rechaza (`FACT_SPAN_NOT_UNIQUE`) sin cambiar ni la nota ni el seguimiento, y una selección más larga y única funciona.
- **Chromium a 390 y 1280 px** (oscuro y claro), con una página sintética. Las capturas están en [fact-span-evidence-20261222](fact-span-evidence-20261222/).
  - Problema encontrado y corregido: a 390 px las tres acciones del selector («Guardar grupo», «Dejar pendiente», «Cancelar») medían 337 px en 318 px útiles y desbordaban el diálogo. Ahora hacen salto de línea. El cambio afecta al selector de referencias compartido y solo a su fila de acciones.
- **Límites:** la selección es por toque de palabras: no se puede elegir media palabra ni un fragmento que cruce un enlace existente. La fase 2 (crear una nota desde el fragmento) no está implementada.
