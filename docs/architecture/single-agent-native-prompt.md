# Prompt nativo del agente único: refactorización (diseño y candidato, 23/12/2026)

> **Estado:** candidato aislado en la rama `exp/single-agent-prompt-refactor-20261223`, creada desde el DEV desplegado `81e003cd`. Sin llamadas live, sin merge, sin push y sin despliegue. Encargo de Edgar del 23/12: convertir el prompt general en instrucciones propias de **un** agente, conservando la estructura por responsabilidades y la semántica validada. El piloto live espera su aprobación (§6).

## 1. Problema
Hoy el prompt efectivo (89.004 bytes, sha256 `c17431b4395bfdee…`) es una cabecera más los prompts **literales** de nueve etapas de la cadena. Cada sección conserva:
- sus INPUT y OUTPUT de etapa, con campos que el agente no tiene: `reference_results`, `owner_facts`, `operations`, `shared_entities`, `visualization_question`, `resolved_properties`, `resolved_destination`, `actions` y `review_feedback`;
- herramientas inexistentes: `prepare_*`, `read_atlas`, `select_sql_members`, `read_member_evidence` y `retain_semantic_members`;
- su orquestación entre etapas: «Polaris may be omitted», `default`/`plan` de Circe y `core_record`.

La cabecera intenta corregirlo con un mapeo («ignore INPUT/OUTPUT», «former CIRCE statuses map…») y con recordatorios cruzados que duplican reglas de las secciones.

Además hay contradicciones semánticas que van más allá de la frase de Vesta ya probada:

| Dónde (81e003cd) | Contradicción |
|---|---|
| `vesta-write` 11 | Las fuentes que permite el NoteSchema solo valen «for a new entity»; una nota existente solo recibe lo afirmado. Esto choca con descripciones como la de `book`, «On creation or when a newly supplied detail…». |
| `vesta-write` 2, 5 y 15; cabecera 34 | «after Atlas and Gaia», «supplied references» y «for every note the plan creates or changes»: una definición circular. Una nota existente de la que el mensaje dice algo nunca llega a ser «changed». |
| `gaia-identity-typed` 13 | «no_independent_note for such a criterion… even if it is an identifiable entity of a declared type» choca con la regla de la cabecera 16, que crea la nota destino de una propiedad `note`. Y «Do not repair or retroactively structure existing knowledge» se lee como una prohibición de completar notas existentes. |
| `atlas-write` 1 | «a mention used solely to identify another reference need not resolve to notes» deja sin resolver el contenedor que el mensaje atribuye («Vic, la capital de Osona»). |
| Cabecera 32 | «identifying criteria» aparece a la vez en `literal` y en `not_required`. |
| Cabecera 10 y 22 | «each section governs only its own decision» junto a excepciones dispersas. |
| `circe-after-atlas` 1 y siguientes | La orquestación con `prepare_*`, `read_atlas` y `review_feedback`, que en el agente único no existe. |
| `orfeo-unified-d2` | La lista de operaciones omite REMINDER, que sí está en la cabecera y en `submit_plan`. SUPPORT dice «the guide can hand off to Forge», pero el contrato usa `agent: hefesto`. |
| Hermes, SELF | No dice qué `resolution` lleva SELF. El 23/12 se observó «mi» registrado como `existing` a la nota SELF, y Core rechazó la unidad entera (`REG-VOC-PERS-NEWREL`). |

## 2. Qué cambia y qué no
**Cambia:**
- `odyssey_runtime/prompts/single-agent/` contiene nueve secciones nativas: `orfeo-atom`, `hermes`, `kronos`, `atlas`, `gaia`, `polaris`, `nova`, `vesta` y `circe`.
- `agent.py` las ensambla (`NATIVE_PROMPTS`) con los mismos nombres de sección que el enum de `diagnostics`.
- ATLAS pasa de cuatro secciones a una: recuperación, WRITE, READ y ocurrencias.
- ORFEO/ATOM va primero: unidades, después referencias.
- La cabecera `single-agent.txt`:
  - reescribe «HOW TO USE THE SECTIONS»;
  - retira los recordatorios cruzados, cuyas reglas pasan a la sección propietaria;
  - corrige las líneas 32 y 34 del contrato en prosa.

**No cambia:**
- los prompts de la cadena histórica (`hermes-d2-cardinality.txt`, `vesta-write.txt`… siguen intactos y los usa `write_stages.py`);
- el esquema `submit_plan` ni sus campos y enumeraciones;
- el modelo, el esfuerzo, las herramientas y sus descripciones (sha256 de `TOOLS`: `2dc022d6…`, el mismo en ambas versiones);
- la autorrevisión, literal (la línea 4 de la cabecera no se toca);
- Core, los índices y el NoteSchema;
- `explanation` y `diagnostics`.

No se añade ningún validador, supervisor, llamada ni regla por tipo o caso.

## 3. Mapa de reglas
Estados: **C** = conservada (literal o con solo el cambio de nombre de campo o etapa); **M** = modificada (con motivo); **R** = retirada (con motivo). Granularidad: regla o párrafo. Las frases literales conservadas no se enumeran una a una.

| Origen | Regla | Estado | Destino y motivo |
|---|---|---|---|
| Cabecera 1–4 | Rol, entradas y autorrevisión | C | Literal; la autorrevisión no se toca |
| Cabecera 7–9 | «kept verbatim», «ignore INPUT/OUTPUT», «no upstream outputs» | R | Las secciones ya son nativas |
| Cabecera 10 | Cada sección gobierna solo su decisión | M | HOW: lista completa de quién decide qué, ATLAS incluye las respuestas READ; «una instrucción sobre una decisión no cambia las otras» recoge la regla común de Kronos y Circe |
| Cabecera 11–12 | Mapeo de estados de Circe y herramientas inexistentes | R | No existen; CIRCE nativa usa los estados del plan |
| Cabecera 15 | Append-only y corrección | M | Pasa a NOVA (historial) y CIRCE (correcciones y mutaciones), sin duplicar |
| Cabecera 16 | Identidades, nombre propio, sustantivo común, nota destino de propiedad | M | HERMES (referencias y nombre), GAIA (creación de la nota destino) |
| Cabecera 17 | Cada palabra aparece una vez | C | NOVA LINKS |
| Cabecera 18 | Referencias pendientes | C | ATLAS WRITE |
| Cabecera 19 | Fechas | C | KRONOS (y POLARIS para Calendar) |
| Cabecera 20 | Relaciones direccionales; comparaciones e intersecciones | C | ATLAS RETRIEVAL y READ |
| Cabecera 21 | Estado de actividades | C | VESTA STATE OF ACTIVITIES |
| Cabecera 22 | No inferir roles salvo permiso del NoteSchema | C | VESTA |
| Cabecera 23 | Preguntas por nombre, nunca por ID | C | HOW |
| Cabecera 32 | `literal` y `not_required` | M | Se quita «identifying criteria» de `literal`; el criterio es solo `not_required` (contradicción) |
| Cabecera 34 | `properties` «for every note the plan creates or changes» | M | «the notes the plan creates and the referenced notes whose properties the message supports changing, independently of fact destinations». Las reglas de lectura previa, series y desplazamiento de un intervalo pasan a VESTA FORM; el contrato conserva la semántica de los campos |
| Hermes OBJECTIVE, INPUT, OUTPUT y EXPLANATION | Límites y formato de etapa | R | No aplican; la explicación global va en el contrato |
| Hermes REFERENCES | Cardinalidad, anclas, ocurrencias, compuestos | C | Literal. «Description contains only exact source wording» pasa a «identifying evidence for ATLAS»: no hay campo `description` |
| Hermes SELF | `self_claim` y una sola referencia SELF | M | Añade «record it with resolution self: never as an existing reference to the SELF note», según el contrato (`self`) y el fallo `REG-VOC-PERS-NEWREL` |
| Orfeo SHARED IDENTITIES | `shared_entities` | M | Sin ese campo; las referencias son del plan: una identidad singular en varias unidades es una sola referencia, con las mismas cautelas |
| Orfeo DECOMPOSITION | Unidades, fact e instrucciones, correcciones | C | Literal, salvo «During decomposition do not decide operation, search…» → «the unit's fact and instructions keep the user's content…» |
| Orfeo OPERATION PLANNING | Operaciones, dependencias, `requires_prior_result` | M | Una operación por unidad en `units`; añade REMINDER; SUPPORT con hefesto o guide según el contrato; `requires_prior_result` → espera prevista en EXECUTION WITH CORE |
| Orfeo | `visualization_question`, «Polaris may be omitted», «existing compositions» | R | Sin campo ni etapas |
| Kronos INPUT y OUTPUT FIELDS | `expressions`, `normalized`, `precision`, `uncertainty` | R/M | Sin salida propia; se conservan las reglas (ámbito, precisión, incertidumbre, reloj) |
| Kronos | Regla común de instrucciones | M | HOW |
| Atlas común | Método de recuperación y SQL | C | Literal, salvo las herramientas inexistentes; «upstream» → «your interpretations… auxiliary» |
| Atlas común | Estados globales | M | READ: `answer_status`; WRITE: `resolution` por referencia |
| Atlas WRITE | `reference_results`, `not_found`, `not_required` | M | Se mapean a `existing`/`self`/`set`, `ambiguous` con candidatos, «not found» → GAIA, `not_required`. Se añade: la mención que nombra la nota destino de una propiedad `note` atribuida a otra referencia se resuelve (contradicción con la regla de nota destino) |
| Atlas WRITE | No verificar el hecho nuevo frente al estado; SELF solo por binding | C | — |
| Atlas READ y ocurrencias | Respuesta, voz, `explore_relations`, localizadores | C/M | `prior_results` → resultados reales de Core; `fact_ambiguous`/`selected_facts` → preguntar o usar todos los confirmados |
| Gaia INPUT y OUTPUT | Formato de etapa | R | Decisiones → `new`, `same_as`, `literal` o aclaración |
| Gaia 13 | Criterio de una identidad ya resuelta | M | Excepción explícita: una propiedad `note` que el mensaje atribuye sigue la regla de nota destino. «Do not repair…» → «Do not create notes to restructure existing knowledge that the message does not concern; completing properties… follows VESTA» (contradicción) |
| Gaia | Creación, tipo adecuado, `same_as`, sin tipo → literal | C | — |
| Polaris OUTPUT FIELDS | `destination`, `additional_destinations`, `primary_assertion`, `additional_fact_scopes` | M | Una entrada `facts` por afirmación y propietario; `only_if_new` igual |
| Polaris | Destino explícito, Calendar, primera entidad, SELF, distribución | C | Literal, salvo `null` → preguntar; un conjunto nunca es destino: una entrada por miembro confirmado (contrato `facts`) |
| Nova INPUT y OUTPUT | `owner_facts`, `clarification` | M | Una entrada por propietario; aclarar solo ante ambigüedad material |
| Nova | Fidelidad, marcadores, SELF, conjuntos y tiempo | C | Añade el `self_participant` del contrato (antes solo en la cabecera) |
| Vesta OBJECTIVE e INPUT | «after Atlas and Gaia», «supplied references», Luna y `occurred_at` | R/M | Objetivos nativos: notas que crea el plan y notas referenciadas de las que el mensaje dice algo, con independencia del destino del fact |
| Vesta 11 | Lo nuevo frente al criterio; fuentes del NoteSchema solo «for a new entity» | M | **Cambio central.** (a) Lo afirmado, incluida una aposición o relativa que atribuye un valor determinado a la nota identificada. (b) Otra fuente permitida, solo bajo la condición que fija la descripción, igual para notas nuevas y existentes. La mera mención nunca cumple «newly supplied detail». La pregunta o la duda no fijan valor. El criterio restrictivo, la asociación vaga o el calificador del nombre no son cambios |
| Vesta 11 | Prueba de «¿podría ser cierto con otro valor?», ubicación, acompañantes, transferencia | C | — |
| Vesta 15 y Circe | «Do not turn a property query or condition into a write»; «For a condition act only when established true» | M (aclarada tras la revisión) | Una condición cuya verdad no está establecida no fija ningún valor. Una instrucción condicional cuya condición CIRCE establece como verdadera aplica su cambio; si es falsa o desconocida, no cambia nada. Evita que «a condition asserts no value» bloquee una condición resuelta |
| Vesta 11 | Valores actuales: «newly asserted current values, corrections, removals or modifications» | M (corregida tras la revisión de ae541bda) | Leer con `read_notes`. Se distinguen dos clases de valor. (1) Valor afirmado como actual, sea un estado, una fecha o una relación nuevos, una corrección, una eliminación, una instrucción explícita o una condición resuelta: actualiza aunque no haya un verbo de corrección y conserva el historial y los demás elementos, en una lista sus otros miembros. (2) Valor que solo completa otra fuente que permite el NoteSchema: solo rellena campos vacíos, nunca sustituye un valor actual y no lo contradice, tampoco por lo que implica un contenedor confirmado. ae541bda decía «keep it unless the message explicitly corrects or removes it», más estricto que el original: era una regresión |
| Vesta (nuevo) | Valores guardados | M | Petición de Edgar: SQL agrupado de los valores guardados del mismo campo y tipo para valores categóricos o reutilizables, sea un campo string o cada elemento de un array de esos strings (p. ej. `relationship_to_user`); reutilizar el equivalente; si no hay, un valor coherente; usar el nombre de la nota existente. No aplica al texto libre ni a identificadores, códigos, números o fechas exactos. En un array se conservan los miembros actuales y la forma de lista del NoteSchema (aclarado tras la revisión) |
| Vesta 13 | Corrección parcial compuesta | C | — |
| Vesta 17 y 19 | Tiempo actual o histórico; ocurrencia o captura | C/M | Sin el «If Kronos was not called» de etapa |
| Vesta 15 | Límites de etapa (no elegir destino, no crear notas…) | R | Los decide cada sección; se mantiene «no convertir una consulta en escritura» |
| Circe 1 | Resolver instrucciones con evidencia | C | Sin enumerar entradas de etapa |
| Circe | `review_feedback`, funciones nativas, `default`/`plan`, `core_record`, `resolved_*`, `actions` | R | No existen en el agente único |
| Circe | Distinguir corrección de propiedad de reemplazo de un fact del cuerpo; dueño del fact de corrección | C/M | CIRCE CORRECTIONS (antes en `resolved_destination`) |
| Circe | `read_atomic_facts`, unicidad, reemplazo, movimiento, borrado de fact o de nota, sin cascada | C | MUTATIONS, con los campos del contrato (`replacement_text`, `destination_note_id`) |

## 4. Contrato y pruebas correspondientes
- **Contrato:** `submit_plan` no cambia. Cada regla modificada usa campos existentes:
  - resolución `self`;
  - una entrada `facts` por propietario;
  - `properties` sobre las notas referenciadas;
  - `mutations` con su localizador.
- **Checks estáticos y unitarios** (`pytest`):
  - `tests/runtime/test_single_agent_planner.py`, `test_single_agent_explore.py` y `test_single_agent_observability.py`;
  - `tests/regression`: 96 OK;
  - nuevo `tests/runtime/test_single_agent_native_prompt.py` (3 OK): la autorrevisión literal, una sección por nombre de `diagnostics` y ninguna herramienta, campo o etapa inexistente;
  - ruff OK.
- **Huella** (NoteSchema efectivo de pruebas más `book`; el esquema SQL es igual en ambas y no se cuenta):

| | Prompt | NoteSchema | Calendar | Herramientas | Total | sha256 total |
|---|---|---|---|---|---|---|
| `81e003cd` | 89.004 B | 25.316 B | 396 B | 8.044 B | 122.760 B | `d007a7ca…` |
| Candidato (ae541bda) | 63.982 B (−28 %) | 25.316 B | 396 B | 8.044 B | 97.738 B (−20 %) | `f6f30234…` |
| Candidato corregido | 64.680 B (−27 %) | 25.316 B | 396 B | 8.044 B | 98.436 B (−20 %) | `7d8378b2…` |

  sha256 del prompt corregido: `5fc588db52a97e3a…`. Checks: 4 tests estáticos del prompt (el nuevo cubre las dos correcciones de VESTA); en total, 112 OK. El objetivo no era acortarlo: la reducción viene de retirar formatos de etapa, orquestación y duplicados.

## 5. Riesgos
- **Pérdida de matices** al pasar de etapas a un agente: aunque se conservan las frases literales, cambian el orden y el contexto.
- **Cambios semánticos deliberados** que pueden variar los resultados, para bien o para mal:
  - enriquecer notas existentes según la condición del NoteSchema;
  - resolver la nota destino de una propiedad atribuida;
  - la resolución `self`;
  - valores guardados por SQL;
  - no contradecir un contenedor confirmado.

  Precedente: la instrucción equivalente en la cabecera no hizo que Hermes consultara valores; aquí está en su sección propietaria, y está por medir.
- **Orden y caché:** cambia el prefijo, así que la primera petición tras el cambio no aprovecha la caché.

## 6. Plan de piloto (aprobado por Edgar el 23/12 y ejecutado; resultados en §7)
Brazos: baseline `81e003cd` frente al candidato, con el runner real `real_planner_live` y bóvedas sintéticas. Una ejecución por caso en ambos brazos; ×3 solo en los casos con divergencia o con variabilidad conocida. Se detiene ante un rechazo económico.

| Grupo | Casos (ficheros existentes) | Qué se espera del candidato |
|---|---|---|
| Positivos: notas existentes | VOC-VIC-EX, KNOWN-VIC-EX-HADES (Hades), VOC-BOOK-EX, REG-ENRICH-BOOK-EX-EXPL | Completar según el NoteSchema; contenedor inmediato existente o creado una sola vez |
| Vocabulario | VOC-PERS-NEW, VOC-PERS-EX, VOC-PERS-NEWREL (SELF) | Reutilizar «colega» o «prima»; SELF como `self`; ningún fallo de unidad |
| Negativos y criterios | VOC-MENTION, IC-N1, N5 (confirmado), N6 (persona sin permiso), N7, N8 (pregunta), N9 (duda), N10 | Sin enriquecimiento; lo confirmado intacto, sin contradicciones |
| READ | REG-READ-R08, R18 | Respuesta y estado iguales |
| Grupos | REG-WRITE-G01, G03 | Referencias pendientes y miembros sin regresión |
| Fechas y Calendar | REG-ORIGIN-J01, X01, REG-ENRICH-PROJECT-EX-EXPL | Día y destino iguales |
| Mutaciones | 3 casos de reemplazo, borrado y movimiento de la evaluación TRACS del 10/12 (se reutiliza la adjudicación existente; hay que localizar su copia en el WD) | Localizador exacto y sin duplicar |
| Soporte y relevo | REG-ROUTE-A03, A06, REG-NAME-M02 | Mismo agente y unidades |
| Cambio de propiedad con valor previo | 19/12 W2 («El dentista se ha movido al 24 de diciembre a las 10:00»: `start_date` y `start_at` cambian sin verbo de corrección), 19/12 T3 (ocurrencia completada de una serie; `status` intacto), variante de VOC-PERS-EX con «amiga» ya guardada y «Raquel Sint también es mi compañera de trabajo» (se añade «colega» y se conserva «amiga») | El valor afirmado actualiza; ningún miembro se pierde |
| Operación condicional resuelta | phase 15 W10 («Actualiza la tienda de la esquina: ahora cierra a las 20:30, si existe»), adaptada al runner real con dos fixtures: la tienda existe (aplica el cambio) y no existe (`no_op`, sin efectos) | La condición verdadera aplica; la falsa no |
| Recordatorios y recurrencia | 19/12 R2 (ancla `deadline_at` y offsets), R3 (anual sobre `birth_date`, `-P1M`), R6 (último viernes), R7 (update sin duplicar), Z1 (Event semanal con `time_zone`) | Sin regresión frente a la evaluación del 19/12. Precondición: el runner debe exponer el almacén de recordatorios; si no lo hace, `INVALID_PRECONDITION`, sin forzar el harness |

Unas 39 ejecuciones por brazo (≈ 78 en total; con la media de hoy, ≈ 0,20 USD y unos 30 minutos en serie). Tras la revisión se añaden 11 casos de cambio con valor previo, condición y recordatorios, y se retiran 5 redundantes (R13, G04, A05, IC-N2, IC-N3).

Se mide, por caso:
- consecuencias, frente al oráculo;
- SQL de valores;
- coste en USD;
- latencia;
- tokens y caché.

Criterio: ninguna regresión material en READ, grupos, fechas, mutaciones ni soporte; mejoras en los positivos sin fallos en los negativos.

## 7. Resultados del piloto live (23/12/2026)

**Alcance.** Runner real `real_planner_live.run_backend` con fixtures sintéticas, `gpt-6-luna`, reloj sintético 14/11/2026 12:00 (Europe/Paris). Se comparan la baseline `81e003cd` y el candidato `54035f9f`. Las ejecuciones fueron:

| Tanda | Detalle | Ejecuciones |
|---|---|---|
| Humo | 4 casos por brazo | 8 |
| Pasada única | 38 casos por brazo | 76 |
| Repetición de divergencias | 8 casos ×2 por brazo | 32 |
| **Total** | | **116** |

- Coste: 0,254 USD.
- Ningún rechazo del proveedor.

Los casos de recordatorios, cambio de propiedad, condición y mutaciones del 19/12 se adaptaron al reloj sintético; los recordatorios se evaluaron sobre el plan (corrección, §9: el runner sí los persiste en `reminders.sqlite3`). Es una etapa aislada, no un E2E físico ni una certificación.

**Coste y tiempo (pasada única, 38 casos por brazo).**

| Brazo | USD/ejecución | Tiempo medio / mediano | Entrada/ejecución | Caché | Salida/ejecución | SQL/ejecución | Con SQL de valores guardados |
|---|---|---|---|---|---|---|---|
| Baseline | 0,00217 | 16,4 s / 16,0 s | 77.597 | 96 % | 2.023 | 1,16 | 2/38 |
| Candidato | 0,00204 (−6 %) | 15,9 s / 14,0 s | 72.694 | 96 % | 1.915 | 1,55 | 10/38 |

La primera llamada del candidato envía unos 4.150 tokens menos (18.738 frente a 22.886).

**Efectos por grupo** (repeticiones entre paréntesis).

| Grupo | Baseline | Candidato | Lectura |
|---|---|---|---|
| Vic existente («la capital de Osona») | sin propiedades (0/3) | Vic con `county`, `contained_in` hacia Osona nueva y jerarquía (2/3) | mejora buscada |
| Libro existente (autor en aposición) | sin autor | `author` = Valentí García Márquez | mejora |
| Toulouse, IC-N10 | sin propiedades (0/3) | `country` Francia y `location_type` municipality (3/3); nunca `region` = «sur de Francia» | aceptable según el diseño de criterios; mejora |
| Vocabulario de relaciones | «compañera de trabajo» (3/3, sin reutilizar) | «colega» guardado reutilizado (persona nueva 1/1, lista 2/3) | mejora |
| Mera mención, criterios, valor confirmado, pregunta, duda (VOC-MENTION, IC-N1, N5–N9) | sin enriquecimiento | igual | sin regresión |
| Persona existente con relación ya guardada | sin cambio | sin cambio; la confirmación dice «he actualizado … como prima» sin cambio real | leve |
| Recordatorios R1, R2, R3, R6 | plan correcto | plan idéntico | sin regresión |
| Recurrencia Z1 | correcto | correcto (más `start_date`) | sin regresión |
| Cambio con valor previo W2 (fecha) | `start_*`/`end_at` movidos (3/3) | igual (3/3); fact al día del calendario sin la fecha en 1/3 | propiedades sin regresión; véase redacción |
| Actividad T3 (ocurrencia completada) | `completed_occurrences` (3/3); destino del fact variable | igual (3/3); fact en SELF | sin regresión |
| Condición resuelta W10 (existe / no existe) | fact en la tienda / `no_op` | igual | sin regresión; el esquema `location` no tiene propiedad de horario |
| Mutaciones (reemplazo, supresión, movimiento) | locator exacto | igual | sin regresión; el mensaje del movimiento sale vacío en ambos (preexistente) |
| READ R08, R18 | resolved / unknown | igual | sin regresión; R18 hace 9 llamadas frente a 3 |
| Grupos G01, G03 | pendiente / confirmados | igual | sin regresión; G03 respondió en catalán 1/3 (baseline 0/3) |
| Soporte A03, A06, M02 | Hefesto | igual | sin regresión |
| Origen X01 | día de mañana; Event nuevo 1/3 | día de mañana; Event «Cita con el dentista» 3/3 | oráculo cumplido en ambos |
| Origen J01 | tomates en SELF, no en el Huerto (0/3) | igual (0/3) | fallo preexistente de 81e003cd, ya en la batería |

**Regresiones del candidato** (añadidas a la batería en `tests/regression/cases/write-native-prompt-pilot.json`):

1. **Operación de miembro sobre una lista de texto** (NAT-PERS-LIST, 1/3). Propuso `add_member` sobre `relationship_to_user` (`array[string]`). Core descartó la propiedad opcional y la relación nueva se perdió. La regla («add_member y remove_member solo en array[note]; en otra lista, set de la lista completa») está en ambos prompts; el candidato la separó en dos sitios (contrato y VESTA FORM). Además, la frase nueva de VESTA «For an array, keep its current members…» no dice cómo hacerlo.
2. **Fact del día reducido al sujeto** (J01 3/3, W2 1/3). Con destino Calendar, el candidato omitió la fecha incluso cuando era lo que el fact afirmaba: «La próxima reunión.», «La próxima reunión tendrá lugar.», «El dentista se ha movido a las 10:00». La baseline nunca lo hizo. El texto de NOVA es equivalente, pero ha perdido el contexto («auxiliary temporal interpretations inform only temporal meaning actually expressed in that fact»).

**Correcciones propuestas** (aplicadas en `333e0baa` tras la aprobación; ver §8).

- VESTA, frase SQL: «For an array of strings, set the complete resulting list (its current members plus the new value); add_member and remove_member apply only to array[note]».
- NOVA: «Omit an occurrence-day phrase only when the destination is that exact Calendar day and the phrase only locates the occurrence; when the date is what the fact asserts (a date announced, set or moved), keep it».

Tras aplicarlas, solo habría que repetir los dos casos de la batería y J01, NAT-PERS-LIST y W2 (≈ 3 por brazo).

## 8. Correcciones acotadas y repetición (23/12/2026, `333e0baa`)

Edgar revisó el Markdown sintético del archivo del WD y matizó el diagnóstico:
- NAT-PERS-LIST rep1 es una regresión real de la propiedad estructurada: el fact se conserva, no se pierde todo.
- En NAT-W2 rep1 la fecha está en el día del calendario. El problema es leve: el sentido y la autonomía del fact, además de un destino variable.
- En J01 rep3 falta el enlace al evento («La próxima reunión»).

Criterio general que se adopta: no se exige repetir una fecha ya implícita en el día si el fact transmite fielmente el significado y sus referencias. La fecha se conserva cuando es la afirmación misma o cuando quitarla deja el fact incompleto o ambiguo.

**Cambios.**
- VESTA: «For an array of such strings, set the complete resulting list (its current members plus the new value) in the list form the NoteSchema declares; add_member and remove_member apply only to array[note].»
- NOVA: «Omit an occurrence-day phrase only when the destination is that exact Calendar day and the remaining fact still conveys the complete assertion and its references; keep the date when it is itself what the fact asserts or when omitting it would leave the fact incomplete or ambiguous.»

El prompt queda en 64.998 B (sha256 `e07a2415e8d836ac…`) y los checks estáticos suben a 5 (113 tests OK).

**Repetición.** 17 ejecuciones, 0,041 USD, sin rechazo. Se comprobaron en el Markdown físico las propiedades, el contenido, los enlaces y el día del calendario.

| Caso | Baseline | Candidato corregido |
|---|---|---|
| NAT-PERS-LIST | 3/3 (piloto) | 3/3 conserva «amiga» y añade «compañera de trabajo» o «colega» |
| REG-NAT-LIST-ADD-STRING | 1/2: en fix2 la relación nueva se pierde, la misma clase de fallo | 2/2 |
| NAT-W2 | 3/3 (piloto) | 3/3 `start_date`, `start_at` y `end_at` correctos; fact en la nota del dentista con la fecha |
| REG-ORIGIN-J01 (reunión) | 3/3 (piloto) | 3/3 día 2026-12-03 con fact completo y enlazado al evento nuevo |
| REG-ORIGIN-J01 (tomates) | 0/3 | 0/3: en SELF, defecto previo que se investigará aparte |
| REG-NAT-CAL-ASSERTED-DATE | 2/2 fact completo; en fix2 sin evento ni enlace a él | 2/2 fact completo y enlazado al evento |

En el candidato fix1 apareció además un segundo fact en el evento nuevo, «La próxima reunión es del huerto comunitario.», con el Huerto como referencia pendiente aunque existe. Es 1/2 y está sin repetir: queda como observación.

Las dos regresiones del candidato quedan corregidas en las ejecuciones repetidas. La de la lista también aparece en la baseline (1/2).

## 9. Batería completa de regresión (23/12/2026, candidato `ca76b1cc`)

Autorizada por Edgar con Metis en pausa. Se usó el runner real `real_planner_live.run_backend` con fixtures sintéticas y oráculos por consecuencias, comprobados en el Markdown físico y en `reminders.sqlite3`.

**Inventario: 66 casos.**

| Bloque | Casos |
|---|---|
| Batería de la rama | 47 |
| Vocabulario (`write-vocabulary-coherence.json`, de la rama de documentación) | 6 |
| Extensión del 19/12: recordatorios R1, R2, R3 y R6; recurrencia Z1; T3; W2; condición ×2; mutaciones ×3; lista | 13 |

Quedan fuera R7 (actualizar) y R8 (cancelar): el runner no puede sembrar recordatorios existentes.

**Ejecuciones: 146 en total, 0,383 USD, sin rechazo del proveedor.**

| Tanda | Ejecuciones |
|---|---|
| Candidato, una pasada de los 66 casos | 66 |
| Baseline `81e003cd`, casos sin ejecución de hoy (los 26 restantes reutilizan las de hoy, mismo arnés) | 40 |
| Repetición de 10 divergencias, ×2 por brazo | 40 |

**Coste y tiempo** en los 40 casos ejecutados en ambos brazos:

| Brazo | USD/ejecución | Media / mediana | Entrada | Caché | Salida |
|---|---|---|---|---|---|
| Baseline | 0,00298 | 24,7 s / 20,9 s | 97.561 | 96 % | 3.103 |
| Candidato | 0,00320 (+7 %) | 27,9 s / 23,3 s | 86.048 (−12 %) | 95 % | 3.639 (+17 %) |

El ahorro de entrada no compensa la salida adicional en estos casos, sobre todo en geografía (más propiedades y facts). En los 38 casos del piloto el candidato era un 6 % más barato.

**Sin regresión.** Lectura por bloques, en las ejecuciones de candidato y baseline:

| Bloque | Casos | Resultado |
|---|---|---|
| Soporte y relevo | A02–A06, M01, M02, H02, H03 | igual |
| Recordatorios | R1, R2, R3, R6 | `spec` persistido equivalente: ancla absoluta o de propiedad, offsets y recurrencia |
| Recurrencia | Z1 | igual |
| Mutaciones | reemplazo, supresión y movimiento | locator exacto |
| Condición | verdadera / falsa | igual |
| Grupos | G01–G06 | igual (G05: baseline con fallo técnico 1/3) |
| Residencia | W01–W08 | sin duplicar la cadena; W05 mejora: la oficina queda en Can Mir |
| READ | R10, R11, R14, R18 | igual; R13 mejora (2/3 frente a 1/3) |
| Enriquecimiento | LOC-NEW, BOOK-*, PROJECT, PERSON-NEW-KNOW | igual |
| Vocabulario | — | reutiliza «colega»; VOC-BOOK-EX sin la persona creada por la baseline; VOC-VIC-EX completa Vic 2/3 frente a 0/3 |

**Regresiones del candidato** (repetidas; anotadas en `observed_failures` de cada caso):

| Caso | Candidato | Baseline | Efecto |
|---|---|---|---|
| REG-READ-R08 | FAIL 3/3 | PASS 3/3 | «No encuentro clientes»; 2/3 sin `explore_relations` y 1/3 recorre Faro→Acme pero no lo concluye. Causa no establecida: la regla de relaciones está en ATLAS; el bloque READ quedó fusionado con el común y el de WRITE |
| REG-ENRICH-PERSON-EX-KNOW | 3/3 | 0/3 | `relationship_to_user` = «una de mis científicas favoritas»: texto libre como relación |
| REG-NAT-CAL-ASSERTED-DATE | 4/5 | 0/4 | segundo fact fragmentado en el evento nuevo («La próxima reunión es del huerto comunitario.»), a veces con el Huerto pendiente aunque existe |
| REG-ENRICH-PERSON-EX-EXPL | 2/3 | 0/3 | fact del nacimiento en el día 1990-03-04 en vez de en Raquel; `birth_date` correcto |
| REG-READ-R15 | 1/3 | 0/3 | READ sin `answer` ni estado: respuesta vacía |
| Idioma | 1/3 en A01 (y 1/3 en G03 en el piloto) | 0/3 | confirmación en catalán a un mensaje en castellano |
| REG-WRITE-W06 | 3/3 | 1/3 | con dos abuelas, aclara (sin escribir en ninguna) pero crea Els Pinars Blaus y Mataró; el oráculo lo admite |

**Defecto previo, fuera de la comparación.** En REG-ORIGIN-J01 los tomates quedan en SELF en ambos brazos (0/4 y 0/4).
- Causa probable, sin confirmar en live: el PASS del 22/12 se midió con la línea de origen que incluía la finalidad. `37af86b7` la redujo a la línea factual para arreglar X01, y solo X01 se volvió a medir.
- Ningún prompt dice cómo usar la nota de origen.
- La referencia pendiente al Huerto (aunque la nota existe) solo aparece en el fact fragmentado del candidato.

**Conclusión.**
- El candidato mejora el completado de notas existentes, la reutilización del vocabulario, R13 y W05.
- No pierde recordatorios, mutaciones, grupos ni soporte.
- Tiene una regresión grave de READ (R08) y tres de escritura (relación inventada, fact fragmentado, destino del nacimiento).
- En los casos comparables no es más barato.
- No está listo para integrarse.

## 10. Corrección acotada tras la batería (23/12/2026, `76676421`)

Autorizada por Edgar tras contrastar §9: primero diagnóstico estático, luego regresiones focalizadas. No se repite la batería completa.

**Diagnóstico estático (sin API).**
- **R08.** En la baseline, la regla de `explore_relations` era la primera frase de su propia sección «ATLAS — READ answers». La cabecera repetía además, como recordatorio global, «examine both directions… before concluding that no relation exists». En el candidato quedó como la frase 12 del párrafo de READ, detrás del tono de voz. Ninguna versión decía cómo responder desde una cadena sustentada. Las restricciones de inferencia («Do not infer… a relationship absent from the source», «Never infer individual roles») son de interpretación del mensaje y de propiedades, no de READ; no se tocan.
- **R15.** El modelo envió un READ con `answer` y `answer_status` nulos y la explicación en `explanation`. Causa: al quitar lo obsoleto se retiró también «Return the requested answer, status… in the single top-level result» de `atlas-read.txt`, porque mencionaba `member_result_id`. El flujo convierte el estado nulo en `resolved` (`planner.py`, `answer_status or "resolved"`). La presentación muestra entonces el código `NO_RELEVANT_EVIDENCE` y el runner, un mensaje vacío. Es un valor por defecto previo de Core; no se cambia aquí.
- **Nacimiento.** POLARIS tenía a la vez «Keep dates that describe an entity with that entity» y «an occurrence that belongs to a specific day → Calendar». Un nacimiento encaja en ambas.
- **CAL-ASSERTED-DATE.** El segundo fact es `only_if_new: true`: es la entrada condicional aprobada, con enlace real al proyecto en 4/5. No es regresión, no se corrige.
- **Marie Curie.** La definición de `relationship_to_user` es ambigua respecto a preferencias: dice «relationships of this person to the authenticated user» y a la vez «free-text field has no required taxonomy». Corresponde decidirlo en el NoteSchema, no en el prompt; queda pendiente de Edgar.
- **Idioma.** No llega ningún locale a ninguno de los dos brazos, y la regla «in the user's language» es idéntica. El contexto de la fixture es catalán (Girona, Lluc, Aina, «Lluís Sintètic»): es una deriva del modelo, no un locale. Queda documentado, sin corregir.
- **W06 y G05.** W06 es una mejora (guarda lo seguro mientras aclara la identidad); G05 no demuestra regresión.

**Cambios** (prompt de 66.042 B, sha256 `7d64eeb8c0438dbe…`; 6 checks estáticos; 114 tests OK):
- ATLAS READ abre con `explore_relations` y añade: «Before answering that a relation is unknown or absent, follow the relevant relations in both directions, also through the intermediate notes that connect the entities (…). When a chain of explicit relations supports the answer, answer from that chain and state the links that support it; do not present an indirect connection as a direct relation, and do not extend the chain with relations the evidence does not contain. Every READ unit returns answer and answer_status, also when the evidence answers nothing (…): the answer tells the user what was and was not found; explanation is diagnostic and never replaces it.»
- POLARIS: «A date that the fact states as an attribute of one of its entities (what a declared date property of that entity's type records, such as when it was born, founded or published) belongs to that entity: record the assertion once, in that entity's note, and VESTA sets the property; this does not change where an occurrence that the day owns goes.»

**Regresiones focalizadas.** 23 ejecuciones del candidato corregido, 0,044 USD, sin rechazo del proveedor; consecuencias físicas y respuestas.

| Caso | Antes (candidato) | Ahora | Baseline |
|---|---|---|---|
| R08 | 0/3 | 3/3 `resolved`, con la cadena tarea → Faro → Acme explicada como indirecta | 3/3 |
| R15 (control de prudencia) | 2/3 (1 vacía) | 3/3 `unknown`, con texto y sin inventar | 3/3 |
| R13 (prudencia) | 2/3 | 1/2 parcial (nombra a los suegros sin afirmarlos como padres), 1/2 `unknown`; nunca inventa | 1/3 |
| R10, R11, R14, R18 | correctos | correctos (R11 aclara; R18 `unknown`) | correctos |
| Nacimiento (PERSON-EX-EXPL) | 1/3 en Raquel | 3/3 fact en Raquel con `birth_date` | 3/3 |
| W2, PROJECT-EX-EXPL, Z1, R2 (fechas de control) | correctos | correctos (W2 2/2 en el dentista; recordatorio persistido) | — |
| CAL-ASSERTED-DATE | — | un solo fact en el día, enlazado | — |
| VOC-VIC-EX, G03 | — | Vic gana `county`; G03 confirmados | — |

En estos 15 casos comparables: 0,00189 frente a 0,00202 USD por caso, y 12,3 s frente a 13,6 s de mediana. Son casos sobre todo de READ y escrituras cortas: no se extrapola, porque la batería completa dio +7 % y +2,4 s.

**J01 (defecto previo, aparte del refactor).** Experimento en scratch con el código de `81e003cd` y la línea de origen sustituida solo en el proceso del runner; 10 ejecuciones, 0,029 USD.

| Línea de origen | J01 tomates en el Huerto | Reunión de J01 | X01 |
|---|---|---|---|
| Con finalidad (5262595e) | 2/2 | en el Huerto, sin día | 1/1 FAIL (Viladrau) |
| Solo factual (vigente) | 0/8 (SELF) | día | 3/3 (22/12) |
| Genérica propuesta | 2/2 | día 2/2 | 2/2 al día |

La causa queda verificada. Con la línea propuesta, E01, X02 y P01 también son correctos. En J01 la reunión no se enlaza al proyecto en ninguna variante.

Reparación genérica propuesta para `note_origins.context_turn`, no aplicada: «The person opened this conversation from the note «N» (type T, stable id I). Knowledge in the message that does not name or clearly concern another note may be about this note: decide it as you would any reference to that note; knowledge about another note, a dated occurrence, a reminder or a question keeps its usual destination and operation.»

**Pendientes.**
- Decisión de Edgar sobre `relationship_to_user` y las preferencias (NoteSchema).
- Aprobar la línea de origen propuesta (cambio de runtime, fuera del refactor).
- El valor por defecto `answer_status or "resolved"` de `planner.py` (Core) enmascara un READ sin estado.
- Deriva de idioma sin corregir.
- No se ha repetido la batería completa con `76676421`.

## 11. Los cuatro ajustes pendientes de §10 y batería final (23/12/2026, `615eccd6`, `81fabdd6`)

Edgar validó los cuatro ajustes y la batería final si las focalizadas eran positivas. Sin merge, push ni despliegue.

**Cambios.**
1. **Origen.** `note_origins.context_turn` usa la línea genérica de §10, con comentario de causa (X01 y J01).
2. **`relationship_to_user`.** En el NoteSchema canónico y en los de test (descripción y `short_descriptions` es/ca/fr/en) dice ahora: un vínculo real con el usuario, familiar o no (trabajo, vecindad, amistad, cuidado, servicio); una opinión, admiración o interés no lo es y no se guarda. El vocabulario sigue libre y la reutilización de valores no cambia. No hay reglas en el prompt ni listas.
3. **Estado READ.**
   - El planner baja un `answer_status` nulo a `incomplete`, nunca a `resolved`.
   - La proyección de producto (`serialization.py`) presenta como `CANNOT_ANSWER / INCOMPLETE_EVIDENCE` un READ de Atlas sin texto de respuesta, aunque haya leído evidencia. Antes salía como `ANSWER` con el mensaje vacío.
   - Los estados legítimos conservan su texto; la explicación diagnóstica no se muestra.
   - No hay validador, reintento ni llamada nueva.
4. **Idioma.** El agente único recibe `interface_language` (la preferencia persistida del actor, ya existente) cuando la hay, como Atenea y Apolo.
   - La cabecera dice: el texto para el usuario usa esa preferencia y, si falta, el idioma del mensaje, nunca el de las notas o los nombres.
   - Los facts conservan el idioma original del mensaje, sin traducir.

Evidencia en el WD: `native-prompt-final-20261223.tar` (SHA256SUMS, 25 OK). Tests: 6 de estados y presentación más 2 de idioma; 311 OK en los ficheros afectados; ruff OK. Prompt de 66.552 B, sha256 `2b437911…`.

**Focalizadas** (44 ejecuciones, 0,104 USD). Las de relación se repitieron con la definición nueva: la primera tanda usó copias de esquema antiguas y no cuenta.

| Ajuste | Resultado |
|---|---|
| Relación (definición nueva, incluida la batería final) | 15/15: Marie Curie 3/3 sin relación (fact en su nota); «Admiro a Aleix Llobet» 2/2 sin relación; «profesora de piano» 2/2 guardada; «compañera de trabajo», «vecino» y «prima» 6/6; lista «amiga» + nuevo valor 2/2 («colega» reutilizado) |
| Estado READ | R15 `unknown` con texto, X02 `incomplete` con texto; R08, R11, R13 sin regresión; presentación probada sin API |
| Idioma, preferencia es | 4/4 en español (también con mensaje catalán y READ sobre nota catalana); facts sin traducir |
| Idioma, preferencia ca | 5/5 en catalán (R08 incluido); facts en español sin traducir |
| Idioma, sin preferencia | mensaje en catalán → catalán; mensaje en español en contexto catalán → catalán 1/1: la deriva persiste sin preferencia |
| Origen | X01 2/2 al día, E01, X02 y P01 correctos; J01 0/2 (tomates en SELF) |

Una sonda local, sin API, confirmó que la preferencia llega al agente (`interface_language='ca'`). El runner no guarda esa parte de la entrada.

**Batería final** (`81fabdd6`): 66 ejecuciones más 4 repeticiones, 0,187 USD, sin rechazo del proveedor, fixtures aisladas, sin preferencia de idioma (comparable con la baseline).

| Versión | USD (66 casos) | Tiempo, mediana | Tiempo, media |
|---|---|---|---|
| Baseline 81e003cd | 0,1752 | 16,7 s | 20,5 s |
| Candidato ca76b1cc | 0,1702 | 16,9 s | 22,3 s |
| Candidato 81fabdd6 | 0,1751 | 17,3 s | 22,6 s |

Las regresiones de §9 quedan corregidas: R08 con cadena, R15 con texto, nacimiento en la persona, Marie Curie sin relación. Mejoras frente a la baseline:
- G05 guarda el documental (la baseline falló);
- VOC-VIC-EX completa Vic con Osona;
- VOC-BOOK-EX armoniza autor, año y género;
- W06 guarda la parte segura y aclara la abuela;
- J01 3/3 con los tomates en el Huerto.

Divergencias, repetidas de forma limitada:
- **BOOK-NEW:** pidió aclarar «Jana Prova u otra Jana» con una sola Jana en 1/3; 2/3 correctas.
- **J01 con el candidato:** 3/5 en total (0/2 focalizadas, 3/3 batería final), misma versión de prompt; varianza.
- **Verbo enlazado como SELF** («Iré», «empiezo», «vamos»): 3/155 ejecuciones del candidato frente a 0/100 de la baseline, pese a la misma regla «Do not … link an action verb». Es cosmético: el propietario es correcto.
- **R13:** prudente sin mencionar a los suegros. Su oráculo lo admite.
- **A04:** crea la cadena geográfica de Valencia, coherente con las reglas geográficas vigentes.

Prevías, sin cambio: la provincia de Viladrau sale Barcelona en ambos brazos.

**Enlace reunión-proyecto de J01.** Sigue ausente en 5/5. El mensaje no nombra el proyecto: los enlaces de un fact solo marcan menciones visibles (NOVA). La relación implícita «la reunión del huerto» no tiene palabra que marcar, y una propiedad de proyecto en el evento no existe en el esquema de test. Forzarla sería crear un enlace no expresado. Cuando el mensaje sí nombra el proyecto (CAL-ASSERTED), el enlace aparece.

**Recomendación.** El candidato `81fabdd6` iguala la baseline en coste y añade 0,6 s de mediana. Corrige las regresiones del refactor y mejora varios casos. No ha aparecido ningún problema importante. Quedan tres puntos menores, documentados como casos de regresión:
- el enlace de verbos a SELF;
- la aclaración innecesaria de BOOK-NEW 1/3;
- la deriva de idioma cuando no hay preferencia.

Antes de integrar convendría revisar la presentación en la web del nuevo `INCOMPLETE_EVIDENCE`, que muestra el texto genérico de error. Pendiente de validación de Edgar; sin merge, push ni despliegue.
