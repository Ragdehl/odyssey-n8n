# Agentes propios en el thread normal abierto desde una nota (#203, 31/12/2026)

Estado: **implementado en la rama `feat/note-thread-instances-20261231`** (base `dev` 5be404d3). Pruebas offline y sintéticas. El enrutado semántico en vivo **no está evaluado**: no hubo llamadas live.

## Decisión de la persona (31/12, confirmada antes de implementar)

- El «+» contextual de una nota abre un **thread normal de Odyssey**: el mismo mecanismo y la misma vista de conversaciones (Viajes). La nota entra como contexto. No hay chat dentro de la nota ni de Contenido, ni un hilo obligatorio por nota e instancia.
- **Enrutado normal por intención.** Hermes lleva la gestión general; Quirón, el aprendizaje.
- **Ambigüedad entre instancias.** Si la nota está en el ámbito de dos o más instancias, se pregunta a la persona cuál responde, por nombre y objetivo. No se elige ninguna de forma arbitraria ni se crean hilos para todas.
- **Selección explícita.** Se permite `@instancia`.
- **Contenido de la nota.** Se reutiliza la capacidad genérica `notes.editorial`:
  - Quirón explica teoría en la conversación;
  - solo cuando se le pide explícitamente completar o editar, aplica los cambios directamente en los bloques del contenido, sin confirmación bloque a bloque;
  - se respetan los permisos, el historial y el deshacer, y se conserva todo lo que no se pidió cambiar;
  - una pregunta normal no escribe nada.
- **Iris** se usa por el mecanismo existente, con un encargo en lenguaje natural. Nunca se pide JSON a la persona.
- **Nada duplicado.** No hay router, chat ni editor duplicados, ni validadores entre IAs.

## Flujo

1. **Recepción.** `execute_product` guarda el origen como hasta ahora (`note_origins.bind_origin`). Core calcula, por datos y sin IA, las **candidatas**:
   - las instancias cuyo ámbito (`reference_scope`, la raíz más sus miembros) contiene la nota de origen;
   - la instancia que respondió por última vez en ese thread.

   El agente único recibe una línea de contexto con esas candidatas, con su etiqueta inequívoca, su misión y el motivo (`conversation_agents.candidates_line`). Sus turnos anteriores llevan el nombre de la instancia (`_personal_labels`). La línea es un dato que el modelo pondera, no una ruta.
2. **Planificación.** El agente único decide el significado:
   - `units[].agent = "personal_agent"` cuando el mensaje es de la misión de una de esas instancias;
   - `guide` o `hefesto` en lo demás;
   - la gestión de notas, recordatorios o del producto sigue con sus operaciones.

   Es la única frase nueva de `single-agent.txt`.
3. **Despacho.** El despacho de la unidad SUPPORT es el existente, junto a Iris, Mnemósine y Hefesto. `personal_converse` elige así:
   - con `@instancia` o el botón de elección, la instancia elegida;
   - sin elección, `conversation_agents.choose_personal`: primero la que respondió la última; si no, la única con la nota en su ámbito; si hay varias, **pregunta** (`agent_choice`); si no hay ninguna, responde Atenea como antes.
4. **Turno de la instancia.** Reutiliza `PersonalAgentResponder` y `agent_chat.apply_turn` con `ordinary_thread=True`:
   - el historial es el del thread normal, sin las líneas de contexto de Core;
   - la nota de origen llega en `origin_note`, con sus bloques editoriales (nunca el historial de facts) solo si tiene `notes.read`;
   - la respuesta se entrega en ese thread con `speaker_id = pa-…`, y nada se escribe en los hilos propios de la instancia;
   - las propuestas que haga (recordatorios, delegaciones) quedan en su diario con `thread_id` del thread normal, y al decidirlas, la línea fija de Core va a ese thread.

## `notes.editorial`

- **Contrato** (`agent_capabilities`):
  - modos `off` y `autonomous`, sin límite diario;
  - es una herramienta que la persona concede en la ficha;
  - la plantilla de Quirón la sugiere activada, y la activación sigue pidiendo consentimiento.
- **Salida del agente.** `editorial_changes` (máximo 8), cada cambio con:
  - `action`: `replace` (un bloque existente por su `block_key`) o `insert` (después de un bloque, o al final);
  - `kind`: `text` (Markdown con títulos `##`, listas, enlaces y menciones `[[@id|nombre]]`), `code` (con `language`) o `visual` (un encargo en palabras para Iris).
- **Ejecutor de Core** (`composition._editorial_executor`):
  - aplica todo en **una** edición exacta, `edit_note_content`, con `expected_revision` y `expected_source_hash` leídos en ese momento;
  - los bloques no nombrados van como `keep` y se conservan byte a byte;
  - el historial de facts no se toca;
  - un `block_key` inexistente, un texto que el contenido editorial no admite (bloques de código sueltos, títulos de nivel 1, `<!--`) o un encargo visual que Iris no dibuja se omite y se cuenta;
  - una mención a una nota inexistente se queda en texto plano, sin enlace falso;
  - las comprobaciones son técnicas, no semánticas.
- **Visual.** `_agent_iris_consultant`, es decir, `insights_service.illustrate` en modo visual, con el encargo en palabras. El bloque guardado es el mismo `visual` que guarda la persona desde un hilo.
- **Permisos:**
  - sin `notes.editorial` autónomo, nada se escribe y la persona lo lee en la respuesta;
  - sin nota de origen, tampoco;
  - sin `notes.read`, el agente no ve los bloques.
- **Deshacer:**
  - cada edición guarda su contenido previo en `state/…/editorial-undo/<espacio>/<id>.json`;
  - la burbuja muestra «Abrir la nota» y «Deshacer» (`undo_editorial_edit`), que restaura solo si la nota sigue como la dejó la edición (`restore_editorial` con revisión y hash);
  - un cambio posterior de la persona nunca se sobrescribe;
  - un segundo deshacer no cambia nada.
- **Repetición.** El diario del agente es idempotente por `request_id`: el mismo turno no llama dos veces al modelo ni aplica dos veces.

## Plantilla de Quirón

- **Instrucciones.**
  - Se sustituye «No enseñas, no explicas contenidos ni escribes definiciones» por: explica la teoría en la conversación y no escribe en las notas por iniciativa propia.
  - Se añade que solo con una petición explícita completa o edita el contenido de la nota de origen, cambiando solo lo pedido.
  - La misión no cambia.
- **Instancias ya activadas.** Guardan el texto con el que se activaron. `superseded_instructions` lista los digests de los textos anteriores (es y en): una instancia que conserva el texto anterior sin editar recibe el actual. Un texto escrito o editado por la persona no coincide con ningún digest y se queda tal cual (`agent_templates.current_instructions`).
- **Permiso en instancias anteriores.** Las instancias activadas antes de #203 no tienen `notes.editorial`. La persona lo concede en la ficha.

### Metodología pedagógica común (decisión de la persona, 31/12/2026)

Vive en la definición nativa de Quirón (`config/agent-templates/quiron.json`, en español e inglés). No está en `personal-agent.txt`, que es común a todos los agentes propios. Es genérica: no nombra ningún dominio ni producto.

- **Petición breve explícita («Completa esta nota»).** Quirón lee la nota de origen, el objetivo al que sirve y los conocimientos relacionados. Después desarrolla:
  - qué es y qué problema resuelve;
  - cómo funciona, de lo sencillo a lo completo;
  - cómo se aplica al objetivo.
- **Cuando ayudan**, añade:
  - ejemplos prácticos o código;
  - una visualización de Iris, si un esquema aclara más que el texto;
  - menciones @ a notas existentes relacionadas;
  - alguna pregunta o ejercicio para practicar.
- **Forma libre.** El orden lo pide el tema: no hay plantilla ni apartados obligatorios. Amplía lo que ya hay sin perderlo ni repetirlo. Si la petición es concreta, cambia solo eso.
- **Contenido, no hechos.** Es contenido editorial de la nota, no un fact.
- **Sin cambios en lo demás.** Permisos y deshacer siguen igual. Una pregunta no escribe nada. Quirón guía y no impone itinerario.
- **Ejercicios.** «No pones ejercicios» pasa a «no examinas, no evalúas sus respuestas, no puntúas y no certificas». Las preguntas o ejercicios que añade son para practicar. Esto actualiza la fila «Sin lecciones, exámenes, ejercicios…» de `quiron-v1-20261228.md`.
- **«Sé breve».** Se limita a la conversación.
- **Propagación.** Usa el mecanismo existente: `superseded_instructions` añade los digests del texto de #203.
  - `tests/fixtures/quiron-instructions-history.json` guarda todas las versiones anteriores, sacadas del historial Git de todas las refs: dos por idioma.
  - `test_every_earlier_quiron_text_reads_as_the_current_one_and_an_edited_one_stays` comprueba que cada una se lee como la actual y que un texto editado por la persona se queda tal cual.
  - Las instancias nuevas se activan ya con el texto actual.

## Prompts cambiados

- `single-agent.txt`: una frase en la descripción del campo `agent` (`personal_agent`).
- `personal-agent.txt`:
  - el objetivo también contempla una conversación de Odyssey;
  - en la entrada, `origin_note` y el historial de la conversación;
  - en la salida, `editorial_changes`, que solo se usa ante una petición explícita y no se anuncia en la respuesta.

El resto del texto validado se conserva literal.

## Cambio de comportamiento respecto a #190

Hasta ahora, `@instancia` desde un thread normal abría el hilo propio de la instancia. Desde #203 la instancia responde en ese mismo thread, como los agentes de Odyssey. Sus hilos propios siguen existiendo y se abren desde Olimpo o su ficha.

## Pruebas

- `tests/runtime/test_note_thread_instances.py`, 14 casos:
  - una instancia en ámbito;
  - dos instancias: pregunta y ninguna responde;
  - continuidad de la última que respondió;
  - nota fuera de todo ámbito;
  - contexto del agente único;
  - `@` solo para instancias propias;
  - edición explícita: solo los bloques nombrados, historial intacto, omitidos contados, deshacer exacto e idempotente;
  - deshacer que nunca pisa un cambio posterior;
  - sin permiso;
  - visual por Iris;
  - mención sin enlace falso;
  - turno repetido;
  - instrucciones superadas;
  - burbuja;
  - ruta real en cola: `@` y planificador.
- `tests/odyssey_web_app.test.mjs`:
  - «#203: in an ordinary thread the person picks…», que cubre la elección, el reenvío al mismo thread y el deshacer;
  - la prueba «several of the person's agents…», actualizada al nuevo destino.
- Contratos ajustados:
  - `test_agent_chat` (esquema);
  - `test_agent_templates` (alcance de Quirón);
  - `test_single_agent_planner` (enum `agent`).
- Prueba live del 31/12: ver la sección siguiente.

## Prueba live (31/12/2026, autorizada)

Cuenta B sintética nueva en cada ejecución, aprovisionada con `scripts/odyssey_dev_b_provision.py`. Sin notas personales, DEV ni PROD.

- Componentes reales: agente único `gpt-6-luna`, instancias Quirón reales e Iris real.
- Dos instancias: «Cerámica» con `notes.editorial` autónomo y «Maratón» sin ese permiso.
- Notas `knowledge`: una en el ámbito de cada una y otra compartida.
- Oráculos por consecuencias: quién responde, digest del vault antes y después, región editorial, historial de facts byte a byte y deshacer.
- 4 ejecuciones, 56 llamadas, **0,0286 USD**. Ningún rechazo del proveedor.

| Caso | Mensaje (desde la nota) | Resultado |
|---|---|---|
| C1 | pregunta de aprendizaje en el ámbito de una instancia, sin `@` | **PASS** (2/2): responde Cerámica y el vault no cambia |
| C2 | pregunta sobre la nota compartida por las dos | **PASS** (2/2): Core pregunta con nombre y objetivo, no responde ninguna, el vault no cambia |
| C2b | la persona elige Maratón en el mismo thread | **PASS** (2/2): responde Maratón y el vault no cambia |
| C3 | «Apunta que hoy he probado…» (gestión general) | **PASS** (2/2): Hermes escribe un fact y el contenido editorial queda intacto |
| C4 | «Completa el contenido… con un ejemplo en Python» | antes del arreglo **FAIL**; después **PASS** (2/2). Ver el primer fallo |
| C5 | lo mismo, a Maratón, que no tiene el permiso | **PASS** (2/2): el vault no cambia y la instancia dice que no tiene permiso |
| C6 | «Añade un esquema de las capas…» | antes **FAIL**; después **PASS** (2/2). La forma del esquema varía; ver el segundo fallo |
| C6I | un cambio `visual` en palabras, por el ejecutor real | **PASS**: Iris añade un bloque visual y el historial no cambia |
| C7 | deshacer C4 con C6 encima, después C6 y después C4 | antes **FAIL**; después **PASS**. Ver el tercer fallo |

### Fallos reales y arreglos

1. **REG-EDITORIAL-FENCED-TEXT.** La instancia escribió la explicación y el ejemplo de Python cercado dentro de un único cambio `text`. Core lo rechazaba entero (`EDITORIAL_TEXT_INVALID`): la persona leía «No he podido cambiar el contenido» y el diario no decía por qué.
   - Arreglo técnico: un bloque cercado dentro de un `text` se convierte, en su sitio, en un bloque de código, el mismo que guarda el cuaderno.
   - Cada cambio omitido deja su motivo técnico en el diario (`skipped_reasons`, `error_category`). Es solo un diagnóstico: no decide nada.
   - Fixture: la salida real del modelo.
2. **Enrutado del contenido editorial.** Ante «añade un esquema a esta nota», el agente único lo mandó a Hermes, que lo guardó como fact del historial, como si fuera algo vivido.
   - Arreglo: en la frase de `personal_agent` de `single-agent.txt`, pedir completar o cambiar el contenido de la nota de origen va a la instancia. Explicaciones, teoría, ejemplos, código o esquemas no son hechos de la vida de la persona que haya que registrar. Registrar lo que pasó sigue en las otras operaciones.
   - Requisito aprobado de #203. Tras el cambio, C3 sigue en Hermes y C6 va a la instancia.
   - Variabilidad observada: una vez la instancia dibujó el esquema en ASCII como texto, aunque el prompt pide `visual` para Iris; la otra vez usó Iris. No se ha tocado el prompt de la instancia.
3. **REG-EDITORIAL-UNDO-CHAIN.** El deshacer se protegía con la revisión y el hash de la nota entera. Por eso, después de deshacer la edición posterior, la anterior seguía bloqueada aunque el contenido era exactamente el que había dejado. Un fact nuevo en el historial también la habría bloqueado.
   - Arreglo: la guarda es la región editorial que dejó la edición, byte a byte. La escritura se comprueba bajo el cerrojo contra la revisión y el hash actuales.
   - Un cambio posterior del contenido sigue bloqueando el deshacer.

Evidencia (fuera del repo): `~/.local/state/odyssey/note-thread-live-20261231/` (`run1` a `run4`, ledgers y salidas raw de las instancias).

No es E2E físico ni validación visual: la persona valida la interfaz.

## Ficha de la instancia: conceder capacidades nuevas y ámbito compacto (31/12/2026)

**Incidencia, confirmada con capturas móviles.** Una instancia de Quirón activada antes de #203 no mostraba `notes.editorial` en su ficha.

**Causa.** La ficha solo listaba los permisos con modo distinto de `off` y solo ofrecía bajarlos; ampliar exigía pasar por Gaia. En esas instancias, `notes.editorial` está en `off` o falta del registro.

**Arreglo (reutiliza el consentimiento y el historial existentes):**
- `personal_agents.grant_offers(agent)` va incluido en `public_agent`, así que lo reciben el listado, la respuesta de un cambio de permisos y el seguimiento.
- Para cada capacidad que la plantilla nativa sugiere en un modo superior al que tiene la instancia, da el conjunto exacto de permisos con esa capacidad subida y su digest. Mostrar la oferta no cambia nada.
- **Conceder** usa `personal_agent_permissions` → `set_permissions`, con el mismo consentimiento por digest y lista de autónomas que Gaia y el seguimiento. El historial lo registra como `via: sheet`.
- Una instancia nueva no tiene nada que conceder. Un agente escrito con Gaia, sin plantilla, no recibe ofertas.
- Nunca se eleva nada automáticamente, y nunca por encima del modo sugerido.

**Acceso desde el espacio.** El espacio diario muestra un botón «Permisos», o «Permisos · N por conceder» si hay algo pendiente. Abre la configuración y lleva a la sección de permisos.

**Ámbito compacto.**
- Cada nota del ámbito es una etiqueta con el color de su tipo: reutiliza los tonos de `.reference-chip type-*`.
- × la deja fuera. Una nota excluida se ve como etiqueta gris tachada, y + la reincorpora.
- La semántica no cambia: una exclusión guardada se conserva aunque no esté enlazada ahora, y cada gesto cambia solo su nota. No se borra ninguna nota.

**Pruebas:**
- `test_agent_templates`:
  - instancia anterior: la oferta no concede nada, sin consentimiento se rechaza, con consentimiento se concede y queda en el historial, y el resto de permisos no cambia;
  - instancia nueva sin ofertas;
  - registro sin la clave;
  - agente de Gaia.
- `odyssey_web_app.test.mjs`:
  - acceso desde el espacio, casilla obligatoria y consentimiento con digest;
  - etiquetas por tipo con × y +.
- Smoke móvil a 390 px con Chromium headless sobre una fixture sintética local que usa `notes.js` y `styles.css` reales y ningún backend. Capturas privadas fuera del repo.

## Prueba live de la metodología (31/12/2026, autorizada)

Cuenta B sintética nueva en cada ejecución. 2 ejecuciones, 17 llamadas, **0,0093 USD**, sin rechazos del proveedor.

Las dos instancias tienen `notes.editorial` autónomo:
- «Datos», un dominio técnico (diseño de bases de datos), guardada con el texto de #203: representa una instancia antigua;
- «Armonía», un dominio no técnico (armonía musical), activada con el texto actual.

En las dos, cada turno recibió el texto actual (el mismo digest).

| Caso | Resultado |
|---|---|
| P1 «Completa esta nota», en Datos, sobre una nota casi vacía | 2/2 escrito por la instancia, historial idéntico, sin títulos repetidos. Desarrolla qué es, cómo funciona, coste y aplicación al objetivo, con un ejercicio. Una vez incluyó un ejemplo SQL, y menciona «Consultas SQL» |
| P2 «Completa esta nota», en Armonía, sobre una nota con contenido previo | 2/2 ampliada, ejemplos conservados y precisados, sin duplicados, historial idéntico. Conecta con «Escala mayor» y añade un ejercicio |
| P3 pregunta desde la misma nota | PASS: responde en la conversación y el vault no cambia |

**Fallo real y arreglo (REG-EDITORIAL-SINGLE-BRACKET-MENTION).** La instancia escribió `[@pd-sql|Consultas SQL]`, con corchetes simples, y se guardó como sintaxis cruda. Core la lee ahora como la misma mención: un enlace si la nota existe y el nombre en texto si no existe. En la segunda ejecución se guardó como enlace estable.

**Observaciones:**
- El contenido previo se conserva en significado, pero la instancia reformula las frases de la persona dentro de la ampliación; no las deja literales. El deshacer recupera el texto exacto.
- En 4 «completa» la instancia no pidió ningún esquema a Iris: consideró que el texto bastaba. Iris sí se usa ante una petición de esquema (C6 y C6I arriba).
- No se ha iterado el prompt.

  Ambos necesitan live autorizado. Hasta entonces son NO_EVALUABLE, no PASS.

## Preferencias de aprendizaje por instancia (petición de la persona, 31/12/2026)

**Motivo.** En uso real, una nota teórica de definiciones encadenadas sobre un protocolo (host, cliente, servidor) bloqueaba a la persona aunque la releyera. Le funcionó mucho mejor partir de una petición concreta que ya conocía, ver un esquema del conjunto con cada pieza en su sitio, que le explicaran después el papel de cada pieza, y no recibir conceptos nuevos hasta tener el modelo mental.

**Qué hay ahora.**
- En Ajustes, cada instancia de Quirón tiene un campo de texto libre: «Cómo quiero aprender y que redacte mis notas».
- Empieza con un texto pedagógico predeterminado, visible y editable. Pide un ejemplo concreto primero, una imagen del conjunto, los conceptos de uno en uno, nada de cadenas de definiciones y una síntesis para repasar.
- La persona puede sustituirlo por completo, o volver al texto predeterminado.

**Mecanismo.** No hay prompt, jerarquía ni flujo nuevo: se reutiliza lo que ya existe.
- **La plantilla.** `config/agent-templates/quiron.json` declara, en cada idioma, `definitions.<idioma>.preferences` con `label`, `hint` y `default`. Una plantilla que no lo declare no ofrece el campo.
- **Lo que guarda la instancia.** El ajuste de instancia (`agent_instance`, el mismo de alias y ámbito) guarda `preferences` solo cuando la persona escribe su propio texto.
  - Una instancia sin texto propio lee el predeterminado de la plantilla. Es el caso de todas las anteriores y de todas las nuevas, porque la activación no guarda nada. Así no hay migración y no se pierde ninguna configuración.
  - Guardar el texto predeterminado sin cambios deja la instancia en el predeterminado; `null` vuelve a él.
  - Un texto vacío significa «ninguna preferencia».
  - Un texto propio nunca se sustituye, aunque el predeterminado cambie después.
- **Lo que recibe el modelo.** El agente lo recibe en `agent.preferences` desde `agent_chat.turn_context`. Ese contexto alimenta la conversación y también los cambios editoriales, porque el completado y la edición de la nota los produce el mismo turno.
- **El prompt.** `personal-agent.txt` añade una sola frase en INPUT: síguelo en `answer` y en `editorial_changes`, dentro de las instrucciones y los permisos. No pide escribir ni concede nada.
- **Lo que no cambia.**
  - Las instrucciones de Quirón y su política base no cambian, y tampoco su lista de textos anteriores (`superseded_instructions`).
  - Los permisos, el consentimiento y su historial no se tocan. `notes.editorial` sigue siendo un permiso aparte, y escribir sigue exigiendo una petición explícita.
  - No se modifica ninguna nota existente.

**Pruebas (offline).**
- **Python.** `test_each_quiron_instance_has_its_own_preferences_with_the_default_as_fallback` comprueba:
  - el valor predeterminado en una instancia sin texto, y el aislamiento entre dos instancias;
  - la edición y la persistencia, y que guardar el predeterminado no lo convierte en texto propio;
  - el texto vacío, la vuelta al predeterminado con `null` y el límite de 3000 caracteres;
  - que el modelo recibe el texto de cada instancia, que los permisos y el historial no cambian y que la bóveda queda intacta.
- `test_preferences_exist_only_where_a_template_offers_them` comprueba que el campo solo existe si la plantilla lo ofrece.
- La frase del prompt queda fijada en `test_personal_activation.py`.
- **Web.** El test web cubre mostrar, guardar y volver al predeterminado.
- **Resultado.**
  - Smoke móvil a 390 px con datos sintéticos.
  - pytest: 2484 passed. Web: 366/366.

**Pendiente.** Comprobar con una IA real si el contenido sigue de verdad las preferencias: ejemplo primero, conceptos de uno en uno, síntesis final. Necesita live autorizado; hasta entonces es NO_EVALUABLE.

## Feedback en DEV aff36e0b (31/12/2026, 17:36): esquema de Iris y botón «Pedir a Iris»

La persona valida la explicación de Quirón, que ha mejorado mucho. Señala dos cosas: al completar una nota sobre un protocolo, Quirón no creó ningún esquema; y en Contenido > Editar > Crear con Iris, «Pedir a Iris» parecía no hacer nada.

**1. Quirón no pidió ningún visual: no falló Iris ni el ejecutor, y no hubo permiso denegado.** Se leyeron solo los campos estructurales de las trazas DEV de ese turno, sin volcar contenido:
- el diario del agente registra `notes.editorial`, `applied` 1, `skipped` 0, sin `error_category` ni `skipped_reasons`;
- el registro de deshacer muestra que la región editorial resultante no tiene ningún bloque cercado, ni visual ni de código;
- Iris no recibió ninguna petición.

La instancia emitió un único cambio de texto y se aplicó entero. La nota no tenía contenido editorial antes.

En este turno, en el anterior de las 14:50 y en los 4 completados del live sintético, Quirón no pidió ningún esquema por iniciativa propia. El prompt ya lo permite («una visualización de Iris si un esquema lo aclara mejor que el texto») y las preferencias predeterminadas lo piden «cuando aporten claridad». Decidir si dibuja sigue siendo del modelo. No se ha cambiado ningún prompt: hacerlo es una decisión de la persona y necesita live autorizado.

Una regresión offline demuestra que, cuando la instancia pide el visual, el camino funciona: `REG-QUIRON-COMPLETE-WITH-VISUAL` completa una nota vacía con texto y visual; Iris dibuja y los dos bloques se guardan en orden.

**2. El botón bloqueaba en silencio cuando había cambios sin guardar.** Se reprodujo con Chromium real a 390 px, con toque y métricas móviles, cargando la app real (`index.html`, `app.js`, `notes.js`) con un backend sintético:
- **Nota limpia, o tocada sin cambiar y con mención @:** abre el hilo y envía la petición a Iris con la nota de origen. Funciona.
- **Nota con cambios sin guardar:** no envía, como está previsto, para no perder el texto. Pero el aviso aparecía en el estado del editor, después de todo el editor: en el borde inferior de la pantalla con una nota corta, fuera de la vista con una larga y bajo el teclado del móvil.

En DEV no se creó ningún hilo ni origen de nota después de las 17:20:28, así que la petición nunca llegó al servidor. Es coherente con este bloqueo en el navegador.

**Arreglo.** El aviso se muestra en la propia petición a Iris, justo debajo de «Pedir a Iris», como estado accesible y desplazado a la vista. No se guarda nada automáticamente y se conservan el texto sin guardar y la petición. El mecanismo de Iris es el mismo (el hilo «@Iris» de la nota); no hay validador ni funcionalidad nueva.

**Regresiones.**
- `REG-IRIS-REQUEST-NOTICE` (`tests/odyssey_web_notes.test.mjs`): con cambios sin guardar, el aviso aparece junto al botón, el editor y la petición conservan su texto y no se guarda nada; con el editor limpio, la petición se envía.
- `REG-QUIRON-COMPLETE-WITH-VISUAL` (`tests/runtime/test_note_thread_instances.py`).

## Esquemas de Iris desde las preferencias predeterminadas (31/12/2026, live autorizado de 4–6 llamadas)

**Cambio probado (rama `feat/quiron-default-diagrams-20261231`, sin desplegar).** El texto predeterminado de las preferencias de Quirón, en español e inglés, añade lo siguiente: cuando explique un sistema con varios elementos y sus relaciones, una arquitectura o un flujo, pide a Iris un esquema con cada pieza, dónde está y cómo se conecta; si completa o edita la nota con permiso, lo incluye en ella, no se limita a sugerirlo; e Iris solo ve la petición, así que hay que nombrarle cada pieza y cada relación.

Cosas que no cambian:
- El prompt común y las instrucciones de Quirón.
- Un texto propio de la persona.

**Live (cuenta B sintética nueva, 6 llamadas, 0,0056 USD; evidencia en el directorio de estado).**
- **L1, instancia con el texto predeterminado, «Completa esta nota»** en una nota casi vacía sobre cómo viaja una petición web: **FAIL**.
  - Correcto: el enrutado fue a la instancia y esta recibió el predeterminado nuevo. El contenido siguió las preferencias (ejemplo de principio a fin, piezas una a una, recorrido, síntesis y práctica) y el historial quedó idéntico.
  - El fallo: emitió un único cambio de texto (`replace`) y no pidió ningún visual. Iris no recibió nada.
- **L2, instancia con texto propio «Solo texto breve, sin esquemas ni diagramas»:** NO_EVALUABLE.
  - El enrutado eligió la instancia, pero su llamada era la 7.ª y el tope del arnés la bloqueó, así que el turno quedó en `GUIDE_UNAVAILABLE`.
  - Que el texto propio se conserva y es el que recibe el modelo está comprobado offline.

**Conclusión.** Con las preferencias como entrada, el modelo sigue su estilo de redacción pero no decide añadir un bloque visual: van 0 de 7 completados. Iris y el ejecutor funcionan cuando se les pide (C6, C6I y `REG-QUIRON-COMPLETE-WITH-VISUAL`).

No he desplegado ni he iterado más prompts: superaría las llamadas autorizadas y obliga a decidir dónde va la regla. Fallo registrado como `REG-QUIRON-DEFAULT-DIAGRAM`.

### Segunda prueba: la regla en las instrucciones de Quirón (31/12/2026, live autorizado ≤10 llamadas)

**Cambio.**
- El texto predeterminado de las preferencias vuelve al de #209.
- Las instrucciones propias de Quirón, en español e inglés, dicen ahora: si el conocimiento es un sistema con varias piezas que se relacionan (arquitectura, flujo, proceso con etapas), añade también un bloque visual pidiendo a Iris un esquema que nombre cada pieza, dónde está y cómo se conecta, porque Iris solo ve la petición; si las preferencias de la instancia dicen otra cosa sobre esquemas, mandan ellas.
- Las instancias con el texto anterior de las instrucciones (#206) reciben el nuevo.
- El prompt común no cambia.

**Live (cuenta B sintética nueva, 10 de 10 llamadas, 0,0042 USD).**
- **L1, instancia con el predeterminado: FAIL.** Recibió las instrucciones vigentes (digest comprobado) y emitió un solo cambio de texto. Iris no recibió nada.
- **L2, preferencias propias «sin esquemas»: NO_EVALUABLE otra vez.** L1 gastó 6 llamadas en lecturas y la llamada del agente de L2 topó con el tope del arnés.

**Investigación offline del esquema de salida y la presentación de capacidades.**
- El esquema admite varios cambios y el tipo `visual`.
- `delegate.iris.visualize` está concedido y disponible (`available_now`) y `notes.editorial` también.
- No hay `max_output_tokens`.

**Dos hipótesis, sin verificar.**
- **H1:** el agente personal usa razonamiento `low`. En la llamada que compone la nota el modelo no razonó nada (`reasoning_tokens` 0) y emitió el cambio mínimo: un `replace` del único bloque.
- **H2:** en cada prueba uno de los dos textos era condicional («si un esquema lo aclara mejor que el texto» en la primera; «cuando aporten claridad» en el predeterminado de las preferencias, que prevalecen, en la segunda). La condición permite no dibujar.

Comprobar cualquiera de las dos necesita más llamadas live y una decisión de la persona; H1 es además un cambio de configuración y de coste. Sin desplegar.

### Decisión final (31/12/2026)

La persona detiene las pruebas de esquemas automáticos y no autoriza más llamadas live; de momento usará Iris a mano (Contenido > Editar > Crear con Iris, cuyo aviso se corrigió en #210).

- Los cambios probados se conservan en la rama experimental `feat/quiron-default-diagrams-20261231`. El PR #211 se cierra sin merge.
- En dev no cambia ni el texto de las preferencias (#209) ni las instrucciones de Quirón (#206).
- Hipótesis, evidencias y propuesta para retomarlo: backlog #212.

