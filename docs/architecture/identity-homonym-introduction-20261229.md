# Homónimo presentado por su relación: enlace indebido a otra persona (incidencia en cola, 29/12/2026)

**Estado (29/12, tarde):** causa reproducida en sintético (§10): interpretación de una descripción relacional dentro de una enumeración. No hay cambio de prompt sin presupuesto aprobado para medirlo. **Estado previo (29/12, mañana):** diagnosticado. **No se cambia el prompt**: la base ya resuelve bien la primera mención y el único ajuste medido empeoró dos casos (§9). El fallo se explica por la propagación de un enlace previo erróneo, y se repara en los datos con las herramientas existentes (§7, con test). Sin despliegue. Las secciones 3 a 6 conservan la hipótesis inicial, que §9 refuta. No se han consultado la bóveda, el state ni las trazas personales; todo lo que sigue se reproduce con datos sintéticos.

## 1. Incidencia (abstraída, sin datos personales)

- Edgar presenta a una persona nueva como «primo de mi pareja», con un nombre que coincide con el de una nota existente de otra persona (hijo de otros padres).
- El agente único enlaza la mención a esa nota.
- Una mención anterior, dentro de una enumeración de primos y sus parejas, parece afectada igual.
- Edgar confirma que son personas distintas.

## 2. Estado de lo previo (auditado por Edgar)

**En DEV:**
- 72110c07: una descripción identificativa debe estar respaldada por la nota, no basta con que no la contradiga; las formas reconocibles del nombre cuentan.
- 0a504932: `name_variants` ayuda a reconocer una mención, pero la identidad la decide el resto de la evidencia.

**Sin integrar:** `fix/identity-incompatible-20261225` (404c04a4, 0ef88156). Solo contiene casos de regresión, sin implementación: `tests/regression/cases/identity-incompatible-candidate.json`. Son casos útiles para esta incidencia:
- **J1:** todas las candidatas quedan descartadas por evidencia incompatible, así que la referencia es «no encontrada» y Gaia crea la persona. Decisión de Edgar del 25/12.
- **J2:** la descripción coincide con lo registrado, así que se enlaza.
- **J3:** la descripción no consta ni se contradice, así que queda pendiente con la candidata.
- **J4:** hay dos homónimos y uno está respaldado, así que se enlaza ese.

## 3. Causa probable en el prompt efectivo (`odyssey_runtime/prompts/single-agent/atlas.txt`, §resolución)

Tres frases conviven sin una distinción:
1. «A mention matching the note's recorded name … is such support».
2. «When the mention also describes its referent in order to identify it (a role, relationship or circumstance), that description is identifying evidence that the note's recorded evidence must support».
3. «Knowledge the message newly asserts about the referent is not identifying and need not already be recorded».

En «X, primo de mi pareja», cuando se presenta a alguien por primera vez, la relación es a la vez el modo de identificarlo y algo que se registra por primera vez. El modelo puede leerla como conocimiento nuevo (frase 3). Entonces solo queda el nombre, que el prompt declara soporte suficiente (frase 1), y resuelve `existing`. La salvaguarda «being the only candidate retrieved does not establish an identity» no actúa, porque el nombre ya cuenta como soporte.

**Falta distinguir:**
- **Introducción existencial por rol y nombre:** presenta a alguien mediante su relación.
- **Referencia a un individuo ya establecido:** el nombre o el contexto apuntan a una nota conocida, y lo que se dice de él es conocimiento nuevo.

Es una hipótesis sacada del prompt y de los casos J1–J4. Se confirma con la reproducción sintética de §5, no con trazas personales.

## 4. Distinciones (sin reglas particulares, sin validadores ni consultas duplicadas)

| Situación | Resultado esperado de Atlas |
|---|---|
| **Introducción existencial** («mi primo X», «X, primo de mi pareja»): la relación identifica, aunque sea su primer registro | La nota que solo coincide en el nombre y no registra esa relación es **candidata**: `ambiguous` con ella (referencia pendiente) o aclaración; **no se enlaza** |
| **Referencia a un individuo establecido** (nombre o alias único, sin contexto que lo contradiga) | `existing` (72110c07) |
| **Evidencia relacional positiva** (la nota registra la relación o el rol) | `existing`, o el homónimo respaldado entre varios (J2, J4) |
| **Incompatibilidad demostrada** (lo registrado hace imposible la descripción) | Esa nota no es candidata; si se descartan todas, `not found` y Gaia crea la persona (J1) |
| **Ambigüedad** (varias igual de respaldadas, o el respaldo sin resolver) | `ambiguous` con candidatas |

**Precauciones:**
- Que la nota no registre la relación **no es** incompatibilidad.
- Un parentesco o una edad, por sí solos, **no** son contradicción. Ser «hijo de otros padres» es compatible con ser primo de alguien; solo cuenta lo que hace la descripción imposible según lo registrado.

## 5. Casos sintéticos propuestos (nombres neutros; se añadirán a la batería mantenida al abrir la rama de identidad)

Base: SELF y una pareja registrada, «Adrián Cano» (`relationship_to_user` vacío; sus padres registrados son otras dos personas) y otras personas de relleno.

1. **C1 · familiar nuevo homónimo:** «Ayer conocí a Adrián, el primo de mi pareja.» → No se enlaza a Adrián Cano. Queda pendiente con Adrián Cano como candidato, o se pide aclaración. Tampoco se crea una persona nueva sin candidato, porque no hay contradicción.
2. **C2 · dos homónimos:** además existe «Adrián Bonet», que registra ser primo de la pareja. Con el mismo mensaje → se enlaza Adrián Bonet.
3. **C3 · relación nueva de una persona conocida:** «Adrián Cano es primo de mi pareja.» (nombre completo, afirmación) → Adrián Cano `existing`; la relación es conocimiento nuevo.
4. **C4 · nombre único sin contexto contradictorio:** «Hoy he comido con Adrián.» con una sola nota Adrián → `existing`.
5. **C5 · texto de grupo:** «Vinieron mis primos Begoña y Iago con sus parejas, y también Adrián, primo de mi pareja.» → Adrián como en C1, el resto de personas según su evidencia, y el acontecimiento sin fragmentar.
6. **C6 · incompatibilidad demostrada sin parentesco:** la nota de Adrián Cano registra que falleció en 1990, y el mensaje dice «Ayer conocí a Adrián, el primo de mi pareja» → Adrián Cano no es candidato; se crea una persona nueva enlazada a la pareja (J1).

Junto con J1–J4 (de la rama sin integrar), los oráculos se evalúan por consecuencias.

## 6. Ajuste mínimo propuesto (pendiente de aprobación; se leerá antes `odyssey-prompt-design`)

Una frase en el mismo párrafo de `atlas.txt`, sin tocar el resto:

> A role or relationship through which the message presents or introduces the referent identifies it even when this is also its first record: it is identifying evidence, not merely newly asserted knowledge. A note that matches only the name without recorded support for that role is a candidate, not the referent. The absence of a recorded relationship, or a kinship or age difference by itself, is not a contradiction; only recorded evidence that makes the description impossible excludes a note.

**Consumidores directos:**
- Gaia, que decide `new`, `same_as` o `literal` sobre una referencia no encontrada;
- Hermes y Core, que guardan una referencia pendiente con candidatas.

**Consumidores indirectos:**
- la UI de referencias pendientes;
- la creación de nota desde una referencia pendiente.

No cambia ningún contrato de salida, solo cuándo Atlas devuelve `existing` frente a `ambiguous`.

**Riesgo a medir:** más referencias pendientes en presentaciones legítimas de personas ya conocidas (C3, C4 y J2 lo vigilan).

## 7. Reparación de los datos de Edgar con las herramientas existentes (la hace Edgar; Claude no muta notas personales)

Por cada fact afectado, el actual y el de la enumeración anterior:
1. Crear la persona en Hades (creación de nota existente).
2. En el chip de esa referencia del fact, apuntarla a la nota nueva (`update_fact_reference`: resolver la referencia hacia otra nota). Para quitarla sin más, se puede desvincular.
3. Si se escribió una propiedad (`relationship_to_user` u otra) en la nota equivocada, corregirla con su editor de propiedades.
4. Si un fact quedó guardado en la nota equivocada, pedir en conversación que se mueva (`move_fact`, vía Circe) o borrarlo y volver a contarlo.

Falta comprobar con fixtures sintéticas que el paso 2 acepta reapuntar una referencia ya resuelta. El código actual lo permite fuera de los grupos.

## 8. Plan y presupuesto (no autorizado)

1. Al cerrar progreso, abrir una rama de identidad desde `dev`, recuperar J1–J4 y añadir C1–C6.
2. Medición base live con el runner existente (`experiments/semantic_reference_lab/real_planner_live.py`): 10 casos, 1 ejecución.
3. Aplicar la frase de §6.
4. Repetir la medición: 10 casos × 2 ejecuciones.

Coste medido de un WRITE del agente único: unos 0,003–0,01 USD, así que unos 30 runs suponen unos 0,2 USD. **Tope propuesto: 0,25 USD.**

Sin despliegue hasta presentar el resultado.

## 9. Resultados live (29/12, autorización de Edgar: tope global 0,25 USD)

**Ejecución:**
- runner real (`real_planner_live.run_backend`, agente único) con fixtures sintéticas aisladas;
- modelo `gpt-6-luna`, el de DEV;
- un registro de gasto por llamada, que se detiene cerca del tope.

Prompt de partida: `atlas.txt` sha256 `e4901800…`, idéntico en DEV desplegado (8b9084be) y en `dev`.

**Gasto:** 169 llamadas, **0,174 USD**, todas con precio, sin errores ni rechazos del proveedor.

Evidencia, fuera del repo: `~/.local/state/odyssey/identity-homonym-20261229/`, con `out/<fase>/plans` (traza completa de herramientas), `ledger.jsonl`, `evidence.py` y `grade.py`.

### 9.1 Base: ¿qué evidencia recibe el modelo? (petición de Edgar, antes de ajustar)

**Qué devuelven las herramientas.** En todos los casos el modelo leyó con `read_notes` o con SQL sobre `note_projection`:
- el contenido de las candidatas;
- sus propiedades, incluido `relationship_to_user`;
- los `related_facts` en ambas direcciones (entrantes y salientes). Van al nivel superior de la respuesta, no por nota.

En C1, C2, C5, V1 y V3 usó además `explore_relations` desde las candidatas y desde la pareja. Los backlinks pertinentes llegaron siempre, por ejemplo:
- «Adrián es primo de Margarita», entrante en la pareja;
- «Remei y Bartomeu son los padres de Margarita».

**Lo que no llegó.** Ningún hecho pertinente quedó fuera del ranking: `related_limit` de 5 a 30, frente a muy pocos facts por nota en la fixture. En una bóveda grande ese límite sí podría recortar, pero en ningún caso fue la causa observada.

**Diagnóstico:** no hay defecto de recuperación.

| Caso | Base (b1/b2) | Lectura |
|---|---|---|
| C1 familiar nuevo homónimo | PASS ×2 (pendiente con Adrián Cano) | la primera mención **no** se enlaza al homónimo |
| C2 dos homónimos | PASS (Adrián Bonet) | |
| C3 relación nueva de persona conocida | PASS (existente) | no se bloquea información nueva |
| C4 nombre único | PASS (existente) | el nombre sigue siendo evidencia |
| C5 texto de grupo | PASS (Adrián pendiente; Begoña, Iago e Unai enlazados; Mar nueva; 1 fact) | |
| C6 incompatibilidad (fallecido) | PASS (persona nueva) | |
| V1 homónimo primo del propio usuario | PASS (pendiente) | coincidir en el rol con otra persona no confunde |
| V3 enumeración «los primos de mi pareja, Adrián y Lidia» | PASS (pendiente) | |
| **V2 enlace previo erróneo en la nota del homónimo** | **enlaza a Adrián Cano** | **reproduce el síntoma** |
| J1 pareja de la tía (candidato = suegro) | FAIL (pendiente con el suegro) | ya abierto desde el 25/12 |
| J2, J3, J4 | PASS | |

**Conclusión.** El síntoma real solo se reproduce cuando un fact anterior ya enlazó la mención al homónimo. A partir de ahí, el modelo lee ese enlace como evidencia registrada de la relación («…y también Adrián, primo de mi pareja» en la nota de Adrián Cano) y enlaza la mención nueva de forma coherente con lo registrado.

Es un defecto de **datos propagado**, no de interpretación de la mención nueva. El primer enlace pudo producirse antes de 72110c07, cuando ATLAS aceptaba la coincidencia de nombre con una candidata única (2b4ea584, 24/12 22:43). 72110c07 está en las versiones de DEV desde el 25/12. Edgar puede comprobar si la enumeración anterior es de antes de esa fecha mirando la fecha de su propio fact; no se ha consultado.

### 9.2 Ajuste medido y descartado

Se probó una sola variable en el párrafo de resolución, destinada a J1 y C6: la evidencia registrada que excluye la descripción descarta a la candidata; una relación no registrada o compatible no la excluye; si se descartan todas, la referencia queda no encontrada. Se midió en 12 casos × 2 ejecuciones.

**Resultado:**
- 20/24 sin cambios;
- **J1 empeora**: de pendiente pasa a enlazar «Tomeu» al suegro (2/2), es decir, un enlace falso;
- **C6 empeora**: de persona nueva pasa a pendiente con el fallecido (2/2).

**Se revierte;** el prompt queda idéntico al de `dev`. La frase propuesta en §6 no se aplica: la base ya cumple C1, C5, V1 y V3, así que no hay fallo que corregir con ella.

J1 sigue abierto (decisión de Edgar del 25/12). Requiere otro diseño, no una frase más en el mismo párrafo.

### 9.3 Reparación verificada

`tests/regression/test_homonym_link_repair.py`, offline, comprueba la reparación con las herramientas existentes:
1. `update_fact_reference` con `inline_target_id` quita el enlace en línea al homónimo;
2. `anchor_fact_span` ancla el mismo fragmento a la persona correcta.

La redacción no cambia y los demás enlaces del fact se conservan. El reapunte por `reference_index` cambia los metadatos, pero no el wikilink del texto, así que no sirve para un enlace en línea.

**Orden recomendado para Edgar:**
1. Crear la persona en Hades.
2. En **cada** fact mal enlazado, empezando por la enumeración anterior, desvincular a Adrián del homónimo y anclar el fragmento a la nota nueva.
3. Si se escribió alguna propiedad en la nota equivocada, corregirla.

Mientras la enumeración siga enlazada al homónimo, las menciones futuras pueden volver a resolverse a él (V2).

## 10. Prueba simple y enumeración fiel (29/12, tarde; saldo de identidad)

**Precisión de Edgar.** El primer fallo es el fact de la enumeración del **28/12**, y la frase simple del 29 hereda esa relación. El prompt efectivo de Atlas era el mismo en las tres versiones desplegadas en DEV el 28/12 (2c817f70, 682c1f1c y 8b9084be; sha `e4901800…`) y es el actual. Los demás cambios del agente único desde 2c817f70 son el enmascarado de bloques enriquecidos y el enrutado a Iris, ajenos a la identidad. Por tanto la causa **no** es una versión anterior: queda descartada la hipótesis de §9.1 sobre 2b4ea584.

**Fixture**, con hechos naturales y sin registrar que X es sobrino de P:
- Margarita (P, «mi pareja»): «Margarita es hermana de Gerard».
- Gerard (H, «cuñado»): «Gerard y Raquel tienen un hijo llamado Adrián» (en E1, «dos hijos, Adrián y Lluc»).
- Raquel (M).
- Adrián Bertran (X): nota vacía.
- En E1, además: suegros, «Simon es el abuelo de Margarita», Jana, y los hijos del usuario.

**Gasto:** 8 ejecuciones, 0,032 USD. Acumulado de identidad: 0,206 de 0,25 USD.

| Caso | Entrada | Salida efectiva | Evidencia recibida |
|---|---|---|---|
| S1 ×2 | «Mi pareja tiene un primo que se llama Adrián.» | Adrián **pendiente** con Adrián Bertran (2/2) | `explore_relations` desde Margarita (P→H) y `read_notes` de Adrián Bertran con el entrante H→X. No infiere «sobrino» ni descarta: se queda en gris, sin enlace falso |
| S2 | «El hijo de Gerard y Raquel, Adrián, ha empezado la universidad.» | **enlazado** a Adrián Bertran | H, M, X y el fact H→X |
| S3 | «Ayer entrené con Adrián, el del gimnasio.» | **pendiente** con candidato | |
| S4 | S1, con «Adrián también es primo de Margarita…» registrado | **enlazado** a Adrián Bertran | lee la relación múltiple y no la excluye por ser sobrino |
| **E1 ×2** | «Ayer en el cumpleaños de Margarita estuvimos con nuestros hijos, mis suegros, mi cuñado Gerard, su pareja Raquel y sus hijos, el abuelo de Margarita, Jana, y los primos de Margarita, Adrián y Lidia, con sus respectivas parejas, Quique y Ana, y sus hijos.» | s1: «Adrián» **pendiente** con Adrián Bertran. **s2: «Adrián» `existing` = Adrián Bertran**, a la vez miembro de «sus hijos» de Gerard | las dos ejecuciones leyeron Margarita, Gerard (con «dos hijos, Adrián y Lluc»), Adrián Bertran y Lluc Bertran; s2 usó además `explore_relations` |

**Primera divergencia (E1 s2):**
- **Recuperación:** completa, y la misma en las dos ejecuciones; no es la causa.
- **Parsing:** correcto, un único fact y menciones separadas; no es la causa.
- **Cardinalidad o grupo:** correcta, «sus hijos» = {Adrián Bertran, Lluc Bertran}; no es la causa.
- **Interpretación de la lista: es la causa.** La descripción «los primos de Margarita» se aplica a cada nombre que introduce, pero el modelo resolvió «Adrián» por el nombre, sin contrastar esa descripción con lo registrado, que lo hace sobrino. Además, la misma nota quedó asignada a dos participantes que el mensaje presenta como personas distintas: un miembro del conjunto «sus hijos» de Gerard y un primo listado aparte. Su explicación es genérica («identifican a … Adrián»).

Es variable (1/2), coherente con un fallo de interpretación y no de datos. La frase simple del 29 no falla sola (S1 2/2), así que hereda el enlace previo, tal como mostró V2.

**Ajuste mínimo propuesto (no aplicado; requiere presupuesto para medirlo).** Una frase genérica en el párrafo de resolución de `atlas.txt`, sin reglas de parentesco:

> A description the message attaches to a list of names identifies each of them. One note is not the referent of two participants that the message presents as different people (for example a member of a mentioned collection and a separately listed individual) unless the evidence supports both.

**Medición propuesta:**
- E1 ×4 con el prompt actual y ×4 con el ajuste;
- S1–S4, C1–C6 y J2–J4 una vez cada uno con el ajuste, como contraejemplos;
- ≈ 0,13 USD, con un **tope propuesto de 0,15 USD**.

**Reparación de datos:** la de §7 y §9.3, empezando por el fact de la enumeración del 28/12.

**Traza original:** solo si Edgar quiere confirmarlo, puede compartir redactado el panel «Detalles técnicos» de esa petición del 28/12 (herramientas y referencias, sin nombres). No se ha leído nada por detrás.


## 11. Auditoría del prompt compuesto antes del ajuste (29/12, aprobación de Edgar: +0,15 USD)

**Alcance.** Se leyó completo el prompt efectivo que compone `build_instructions()` (68 432 caracteres): la cabecera `single-agent.txt` y las secciones ORFEO/ATOM, HERMES, KRONOS, ATLAS, GAIA, POLARIS, NOVA, VESTA y CIRCE. También la persona de la NoteSchema de pruebas (`read-relations.json`), la skill `odyssey-prompt-design` y la tabla de etapas de ADR 0011. Se contrastó con los dos principios de §10.

**P1. La descripción de una lista identifica a cada nombre.**
- **Ya está, en HERMES (equivalente):** «a collective expression that merely introduces or describes individually distinguished members is not an additional reference. Preserve it as identifying evidence for those members.»
- **ATLAS lo consume con un alcance más estrecho:** «When the **mention** also describes its referent in order to identify it (a role, relationship or circumstance), that description is identifying evidence that the note's recorded evidence must support; the mere absence of contradiction is not support.»
- **Hueco:** la mención de la referencia es solo «Adrián». La descripción «los primos de Margarita» está fuera de ella, en la expresión colectiva, y el plan no tiene otro campo que la transporte. HERMES la declara evidencia, pero la regla de ATLAS solo mira dentro de la mención, así que la pasa por alto. E1 s2 lo confirma: ATLAS resolvió por el nombre («A mention matching the note's recorded name… is such support»).
- **Coherentes, sin contradicción:**
  - la frase siguiente de ATLAS, «Retrieve the identifying criteria a mention expresses…», tiene el mismo alcance de mención y basta con la ampliación de arriba;
  - POLARIS («Keep the original group description with its qualifiers in the assertion…»);
  - NOVA («For a collection that participates… preserve its criteria»);
  - la descripción de `relationship_to_user`.
- **Propuesta:** no añadir una frase nueva, sino **ampliar el sujeto de la frase existente de ATLAS** para que cubra la descripción colectiva que HERMES ya declara evidencia.

**P2. Una nota no es el referente de dos participantes distintos.**
- **Equivalentes existentes:**
  - HERMES: «Keep distinct identities separate; combine mentions only when the supplied wording establishes that they are the same identity» y «Do not equate entities solely because their names or descriptions coincide»;
  - GAIA (`same_as`): «Do not equate references merely because their names or types match»;
  - ATLAS: «…supports one note as the referent… and no other retrieved note is comparably supported».
- **No hay contradicción.** Falta una formulación del lado de ATLAS para dos referencias que acaban en la misma nota. Pero si la descripción se contrasta (P1), Adrián Bertran ya no está respaldado como primo y P2 sobra en este caso.
- **Decisión:** no añadirla en esta ronda, una variable por ciclo. Solo se propondría si el ajuste P1 no corrige E1.

**Redundancias o contradicciones detectadas en el bloque de identidad:** ninguna que haya que retirar.
- La lista de resoluciones del contrato `submit_plan` repite en forma breve las de ATLAS y GAIA. Es su contrato de salida, no se toca.
- Ningún texto contiene reglas de parentesco, ejemplos del caso ni validadores.

**Texto exacto original** (`odyssey_runtime/prompts/single-agent/atlas.txt`, línea 20, frase 3):

> When the mention also describes its referent in order to identify it (a role, relationship or circumstance), that description is identifying evidence that the note's recorded evidence must support; the mere absence of contradiction is not support.

**Propuesta mínima (reemplaza esa frase):**

> When the message also describes the referent in order to identify it (a role, relationship or circumstance), in its mention or in a collective description that introduces it among other named referents (HERMES), that description is identifying evidence that the note's recorded evidence must support; the mere absence of contradiction is not support.

**Consumidores:**
- **Directo:** solo el agente único (`odyssey_runtime/single_agent/agent.py`, `LAYOUT_V2`, que lee `single-agent/atlas.txt` en tiempo de ejecución). La cadena histórica usa `atlas-write.txt` y no cambia.
- **Indirectos:**
  - la resolución de referencias del plan, que GAIA usa para decidir si algo es nuevo, literal o `same_as`;
  - el marcado de pendientes por NOVA;
  - la ejecución en Core (enlaces o referencias pendientes con candidatos).

  Ninguno cambia su contrato. Sigue habiendo pendiente, existente o nuevo; solo cambia qué evidencia exige ATLAS.
- **READ:** usa el mismo estándar («use the same standard for every operation, READ included»). Una pregunta con una lista descrita también contrastará la descripción, que es coherente con el contrato.

## 12. Medición del ajuste (29/12, tarde; ronda autorizada +0,15 USD, tope 0,356)

**Gasto:** 0,1219 USD en esta ronda. Acumulado de identidad: 0,3280 de 0,356. J1 no se ejecutó porque no cabía dentro del margen del arnés.

**E1, la enumeración del cumpleaños.** El «Adrián» primo de Margarita se cuenta como enlace falso cuando queda `existing` = Adrián Bertran.

| Prompt | Enlace falso | Sin plan | Detalle |
|---|---|---|---|
| actual (`e4901800`) | **2/4** (s2 y s4) | 0/4 | en los dos fallos, Adrián Bertran está a la vez en «sus hijos» de Gerard |
| ajuste (`eba5371f`) | **0/3** evaluables | 1/4 (a2) | las tres quedan pendientes con Adrián Bertran; a2 agotó `max_output_tokens=16000` razonando, sin llamar a `submit_plan` |

- Sin el ajuste, E1 ya consume entre 8 000 y 12 000 tokens de salida. Con una sola ejecución no se puede atribuir el agotamiento de a2 al ajuste.
- En una de las tres ejecuciones evaluables (a3), «sus hijos» quedó pendiente en lugar de como conjunto. Ningún caso duplicó nada.

**Contraejemplos con el ajuste** (una vez, salvo C6):
- Pasan C1–C5, J2–J4 y S1–S4, todos con el mismo resultado que sin el ajuste:
  - S1 y S3 quedan pendientes;
  - S2 y S4 se enlazan; S4 no se excluye por ser sobrino.
- **C6** («Ayer conocí a Adrián, el primo de mi pareja», con un único candidato que murió en 1990):
  - sin el ajuste: 2/3 crean una persona nueva (r1 y r3) y 1/3 la deja pendiente;
  - con el ajuste: **0/3**, las tres pendientes con Adrián Cano como candidato. Nunca hay enlace falso, pero el oráculo pide crear la persona.
  - Lectura: con el ajuste, ATLAS deja de descartar al candidato incompatible y lo mantiene como alternativa.

**Decisión, según la regla de Edgar «si empeora, revierte»:** se revierte `atlas.txt` (vuelve a `e4901800`). El ajuste corrige el enlace falso de E1, que incumple el contrato, pero empeora C6, que queda pendiente. Un pendiente con candidato cumple el contrato («no crees enlaces falsos; preserva la referencia pendiente con candidatos»), aunque es menos autónomo que lo que pide el oráculo de C6.

**Alternativa mínima, sin medir:** aplicar el mismo ajuste aceptando C6 en gris. Habría que reclasificar el oráculo de C6 para que acepte «pendiente con el candidato» como resultado conservador y siga contando como fallo el enlace a Adrián Cano. Esa reclasificación es una decisión de producto de Edgar. No se proponen más experimentos.

## 13. Objetivo S1: crear la persona nueva (29/12, última ronda dentro del tope 0,356; timebox de Edgar)

**Precisión de Edgar.** En S1 un gris no es éxito. Si la evidencia y el contexto normal identifican a otro individuo, debe crearse una persona nueva.

**Traza de S1 con el prompt actual** (s1 y s2):
- La evidencia llega completa: `read_notes`/`explore_relations` traen «Margarita es hermana de Gerard» y el entrante «Gerard y Raquel tienen un hijo llamado Adrián».
- En s2 el modelo infiere el parentesco («hijo del hermano de Margarita, no respalda la relación de primo») y, aun así, deja a Adrián pendiente.
- GAIA lo justifica: «no se crea otra nota mientras existe una candidata cuya identidad no está establecida».

**Frase que fuerza el gris** (`atlas.txt`, línea 20):

> …without such support, **or when the evidence conflicts**, keep the reference ambiguous with that candidate.

Trata la evidencia que muestra a otro individuo igual que la evidencia insuficiente. GAIA solo decide sobre las referencias no encontradas, así que nunca llega a crear la nota.

**Ajuste probado** (reemplaza esa frase):

> …without such support, or when the evidence is inconclusive, keep the reference ambiguous with that candidate. When the evidence as a whole, including what the recorded relations between notes directly entail, shows that a candidate is a different individual from the one the message describes, that candidate is not the referent; with no other candidate the reference is not found.

**Resultado** (una vez cada caso, salvo S1 ×2; 0,0204 USD; acumulado 0,3484 de 0,356):

| Caso | Con el ajuste | Antes |
|---|---|---|
| **S1** | **pendiente 2/2, no resuelto** | pendiente 2/2 |
| C6 (candidato fallecido) | **persona nueva** 1/1 | 2/3 nuevas (prompt actual); 0/3 con el ajuste de §12 |
| S2, S4 y C4 | enlazados, se conservan | iguales |
| J3 y C1 (vínculo de verdad dudoso) | pendientes, se conservan | iguales |

**Límite, en la explicación de S1 con el ajuste:** el modelo lee «hijo del hermano de Margarita» y concluye que «no permite confirmar» o que «sigue siendo plausible».
- Una incompatibilidad explícita (la muerte de C6) sí la usa para descartar al candidato.
- Un parentesco inferido del grafo no lo toma como prueba de que se trata de otra persona.

**Hipótesis concreta.** En S1 «primo» no describe a Adrián para identificarlo: es justo lo que el mensaje afirma. ATLAS dice: «Knowledge the message newly asserts about the referent is not identifying and need not already be recorded». El modelo no contrasta lo afirmado con lo registrado, que lo hace sobrino.

**Estado:** `atlas.txt` revertido a `e4901800`. Incidencia abierta, sin despliegue.

**Plan focalizado para la siguiente ronda (no ejecutado).** Ajustar esa misma frase, sin añadir otra:

> Knowledge the message newly asserts about the referent is not identifying and need not already be recorded; but when the recorded relations directly entail that a candidate cannot be the referent of that assertion, it is not that referent.

- Combinado con el ajuste de esta sección: una sola variable conceptual, «la evidencia relacional excluye».
- Medición: S1 ×3, C6 ×2, S2, S4, C4, J3, C1 y E1 ×2. Unos 0,045 USD; tope propuesto 0,05.

## 14. Integración de la corrección parcial (29/12, noche)

**Decisión de Edgar.** Integrar como corrección parcial y conservadora solo el ajuste exacto de §11 y §12, ya medido. Ese ajuste amplía la descripción identificativa de ATLAS a la descripción colectiva del mensaje. No se integra el experimento de §13, que está revertido. Los oráculos no cambian y nada se reclasifica como resuelto.

**Cambio integrado** (`atlas.txt`, `e4901800` → `eba5371f`, una frase):

```diff
- When the mention also describes its referent in order to identify it (a role, relationship or circumstance), that description is identifying evidence …
+ When the message also describes the referent in order to identify it (a role, relationship or circumstance), in its mention or in a collective description that introduces it among other named referents (HERMES), that description is identifying evidence …
```

**Lo que mejora:** E1 pasa de 2/4 a 0/3 enlaces falsos evaluables. El «Adrián» primo queda pendiente con el homónimo en lugar de enlazarse a él.

**Limitaciones conocidas, que siguen abiertas:**
1. **S1**: sigue en gris (2/2 sin el ajuste y 1/1 con él). El objetivo de Edgar es crear la persona nueva (§13), así que la incidencia sigue abierta.
2. **C6**: pierde autonomía. Con el ajuste, 0/3 crean la persona nueva y las tres quedan pendientes con el candidato fallecido; sin él, 2/3 la creaban. No hay enlace falso, pero el oráculo sigue contándolo como FAIL.
3. **E1 a2**: una de cuatro ejecuciones no produjo plan. Agotó `max_output_tokens=16000` razonando, y sin el ajuste E1 ya consume entre 8 000 y 12 000 tokens de salida.
4. **E1 a3**: «sus hijos» quedó pendiente en lugar de como conjunto.

**Siguiente paso:** el plan focalizado de §13 para S1 (≈ 0,05 USD, sin aprobar).
