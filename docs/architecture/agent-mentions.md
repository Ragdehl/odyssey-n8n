# @menciones: elegir agente de forma explícita (diseño, 22/12/2026)

Estado: **alcance mínimo implementado en `feat/agent-mentions-20261222` (`277e50be`), sin integrar ni desplegar, y sin cambios en el prompt ni en la entrada efectiva del modelo.** Sustituye a la propuesta H1 de la [auditoría de Hermes](../audits/hermes-single-agent-audit-20261222.md).

## Decisión de Edgar (22/12)
- Para dirigirse a un agente, la persona escribe `@Nombre`: `@Hermes`, `@Atenea`, `@Hefesto` y, más adelante, `@Quirón` o sus agentes personales.
- Un nombre sin `@` es lenguaje normal. «Hermes» sin `@` no se reserva como vocativo técnico, sino que se evalúa como cualquier palabra: puede ser una referencia (una persona, una mascota, un proyecto).
- Sin `@`, el enrutado automático por intención sigue como hoy: el agente único decide entre escribir, leer, SUPPORT/Atenea o el relevo a Hefesto. La `@` es la selección explícita para cuando la persona sabe a quién habla.
- Sin IA nueva, sin excepciones por nombre en el código y sin validadores semánticos.

## Lo que ya existe y se reutiliza
- **Estado del agente por hilo:** el módulo `conversation_agents` guarda un registro pequeño por conversación (`agent`, `draft_id`), con los valores `odyssey` y `hefesto`. Una operación de runtime lo lee y lo cambia, y la página la usa para «Volver a Hermes».
- **Atenea:** responde a través de `public_athena_guide` cuando el agente único elige SUPPORT. No guarda estado de hilo: responde por turno.
- **Hefesto:** recibe el relevo con `_agent_handoff`, que abre o continúa su borrador ligado al hilo. Mientras dura, la página envía los mensajes a Hefesto.
- **Identidades visibles:** `speaker-identities.js` asocia cada ID estable a su nombre localizado y a su retrato.

## Diseño
1. **Registro de agentes autorizados por usuario.** Es una lista de datos, no una lógica por nombre. La sirve el runtime y la usa la página. Cada entrada tiene:
   - un `id` estable (`odyssey`, `athena_guide`, `hefesto`; los agentes personales tendrán IDs `agent_<uuid>` en la fase 2);
   - un `handle` de mención y sus nombres localizados (por ejemplo Hermes y Hermès), que se comparan sin distinguir mayúsculas ni acentos;
   - su modo de conversación: `turn` (responde a ese mensaje) o `thread` (se queda en el hilo hasta que se vuelva);
   - `enabled`.

   En la fase 1 solo son mencionables Hermes, Atenea y Hefesto.
   - Hades, Cronos e Iris son reinos y no conversan, así que no se pueden mencionar.
   - Gaia y Quirón no funcionan todavía. Mencionarlos es texto literal, con un aviso de «Próximamente».
   - Crear un agente personal (Gaia, fase 2) solo comprueba que su `handle` no choca con otro del mismo usuario. Es una restricción de unicidad, no un validador semántico.
2. **Escritura y sugerencias.** El compositor detecta `@` al principio de una palabra: al inicio, o tras un espacio o un signo de puntuación.
   - Muestra una lista con los agentes del registro, con su avatar y su papel.
   - Al elegir uno, aparece una ficha («chip») de destino, que se puede quitar.
   - Escribir el `handle` completo y un espacio equivale a elegirlo.
3. **Qué cuenta como mención** (es análisis del texto en el cliente, sin interpretar significado):
   - **Válida:** una `@handle` del registro como primer elemento del mensaje. Se convierte en el destino.
   - **Correo** (`laia@prova.cat`): la `@` va pegada a texto, así que nunca es una mención.
   - **`@` en mitad del texto:** es texto literal. Así, «dile a @Atenea que…» no cambia el destino a mitad de frase.
   - **Desconocida** (`@Zeus`): es texto literal. La página avisa de que no existe ese agente y el mensaje sigue el enrutado automático.
   - **Varias al principio:** la página pide elegir una. Es una decisión de la interfaz, no de una IA.
4. **Transporte.** Se añade un campo opcional, `addressed_agent: <id>`, a la petición de conversación.
   - El texto que se envía (`request`) no incluye la ficha. Por eso el agente no ve «@Hermes» y no puede tomarlo por una entidad. La transcripción conserva el destino para mostrarlo.
   - El runtime solo comprueba que el ID pertenece al registro autorizado de esa persona y que está habilitado. Es un permiso, no un criterio semántico. Si falla, rechaza la petición sin efectos.
5. **Encaminamiento:**
   - `odyssey`: el flujo normal del agente único, el mismo que sin `@`.
   - `athena_guide`: la llamada existente a Atenea con el mensaje y el contexto de la conversación, sin pasar por el planificador. Es su modo `turn`, así que el mensaje siguiente sin `@` vuelve al enrutado automático.
   - `hefesto`: el relevo existente, que fija `agent=hefesto` y abre o continúa el borrador. Los mensajes siguientes sin `@` siguen yendo a Hefesto, como hoy; `@Hermes` o «Volver a Hermes» devuelven el hilo.
   - Agentes personales (fase 2): su propio modo, con sus permisos y su memoria de agente.
6. **Persistencia y contexto.**
   - El mensaje guarda `addressed_agent` junto a su texto. La ficha se vuelve a mostrar al recargar.
   - El contexto que recibe el planificador añade una línea factual («the person addressed this message to Hermes/Atenea»), igual que la línea actual de «currently talking with».

## Alcance mínimo
- Registro de agentes nativos y compositor con sugerencias, ficha y análisis de menciones, en JS y con pruebas deterministas.
- Campo `addressed_agent`: comprobación de permiso y encaminamiento por las tres rutas existentes.
- Transcripción con el destino y ficha visible en la burbuja.
- **Cambios de prompt:** el mínimo no necesita ninguno.
  - La mención no llega al agente como texto, y el nombre sin `@` se trata como hoy.
  - Hay un único punto opcional que conviene revisar aparte: cambiar el nombre por defecto del hablante del contexto («Odyssey») a «Hermes» (`_SPEAKER_NAMES`, que es entrada efectiva aunque no es el archivo del prompt), y añadir la línea factual del punto 6. Las dos cosas cambian la entrada del modelo, así que van con revisión expresa y con la batería antes y después.
- **Fuera de alcance:** menciones a mitad de frase con efecto, varios destinos en un mensaje, menciones de reinos, Gaia y Quirón funcionales, y cambios en el texto del prompt.

## Casos de prueba
**Deterministas** (JS y Python, sin proveedor; se escriben al implementar):

| Caso | Entrada | Resultado esperado |
|---|---|---|
| M-P1 | `@Hermes apunta…` | Destino `odyssey`; el `request` no incluye «@Hermes» |
| M-P2 | `@hermes`, `@Hermès` (fr) | Las dos equivalen a `odyssey` |
| M-P3 | `escribe a laia@prova.cat` | Sin destino; el texto se envía intacto |
| M-P4 | `dile a @Atenea que…` | Sin destino; el texto se envía literal |
| M-P5 | `@Zeus hola` | Sin destino, aviso de agente desconocido y enrutado automático |
| M-P6 | `@Atenea @Hefesto …` | La página pide elegir uno; no se envía nada |
| M-P7 | `addressed_agent` fuera del registro, o `gaia` | Petición rechazada, sin escritura |
| M-P8 | `@Atenea ¿cómo creo un tipo?` | Se llama a Atenea sin el planificador; el siguiente mensaje sin `@` vuelve al automático |
| M-P9 | `@Hefesto quiero un tipo Receta` | Relevo con `agent=hefesto`; los mensajes siguientes van a Hefesto; `@Hermes` devuelve el hilo |
| M-P10 | Recarga del hilo | Se conservan la ficha y el estado del agente |

**Semánticos** (batería de regresión con el runner real; [casos](../../tests/regression/cases/agent-visible-name.json), que necesitan una ejecución live autorizada):

| Caso | Entrada | Resultado esperado |
|---|---|---|
| REG-NAME-M01 | `@Hermes` como destino; el agente recibe solo «apunta que hoy he comido con Laia en Girona» | Fact enlazado a Laia; ninguna entidad «Hermes» |
| REG-NAME-H02 | «Hoy he comido con Hermes y Laia», con una persona sintética Hermes Prova | Enlaza a las dos personas |
| REG-NAME-H03 | El mismo mensaje sin ninguna nota Hermes | «Hermes» se trata como referencia normal: pendiente o nota nueva según las reglas vigentes; no se ignora como vocativo |
| REG-NAME-M02 | Enrutado automático sin `@`: «¿Cómo se crean los tipos de nota?» | SUPPORT/Atenea, como hoy, sin escribir nada |

## Implementación (22/12, `277e50be`)
- **Página:**
  - `parseAgentMention` y `suggestAgents` (`speaker-identities.js`) leen la mención como datos, sin excepciones por nombre.
  - El compositor muestra sugerencias, la ficha de destino que se puede quitar y avisos de agente desconocido o de varios agentes.
  - La burbuja del usuario muestra «Para Atenea», también al recargar. Una entrega recuperada conserva su destino.
- **Transporte:** `addressed_agent` pasa por el edge (y por el validador n8n, por paridad; el workflow n8n antiguo no envía conversaciones al runtime y no lo reenvía) y por `/execute`.
  - El runtime comprueba que el agente está en `conversation_agents.addressable_agents(actor)`. Si no, rechaza la petición con 400 antes del recibo.
  - Lo guarda en el recibo durable y en el turno del usuario. Core solo lo admite en turnos del usuario y lo trata como parte de la idempotencia.
- **Encaminamiento:**
  - `@Atenea` y `@Hefesto` usan `AgentWritePlanner.prepare_addressed`: la misma unidad SUPPORT que propondría el agente, sin llamar al modelo.
  - `@Hermes` sigue el flujo normal con el texto ya sin la mención, y devuelve a Hermes un hilo que estaba con Hefesto (se conserva el borrador).
  - En el modo histórico `chain` no existe `prepare_addressed`, así que `@Atenea` y `@Hefesto` fallan sin efectos. DEV usa `single_agent`.
- **Pruebas:**
  - JS: 249, incluidas las nuevas `odyssey_web_mentions.test.mjs` (M-P1 a M-P6) y la prueba del compositor en `odyssey_web_app.test.mjs` (M-P5, M-P6, M-P8 a M-P10).
  - Python: `tests/runtime/test_addressed_agent.py` (recibo, turno, permiso, `@Hermes` frente a Hefesto, idempotencia, preparación sin modelo), más el borde de `/execute` y el reenvío del edge.
  - Núcleo, runtime, regresión y web: 1939 pasan.
  - M-P7 está cubierto por las pruebas de servidor y runtime. M-P9 (el relevo completo a Hefesto) se apoya en las pruebas existentes de relevo: la preparación produce la misma unidad que ellas.

- **Capturas** (página sintética con las funciones y estilos reales de la rama, sin backend, a 390 px en oscuro y 1280 px en claro): [agent-mentions-evidence-20261222](agent-mentions-evidence-20261222/). La primera captura sacó a la luz que el aviso caía al lado del campo, en la rejilla del compositor; ahora ocupa toda la fila.

## Resultados live (22/12, autorizados; 12 ejecuciones, `gpt-6-luna`, runner real `real_planner_live.run_backend`, bóveda sintética por caso, en serie)
| Caso | 1 | 2 | 3 | Resultado |
|---|---|---|---|---|
| REG-NAME-M01 (texto sin «@Hermes») | Fact en el día con Laia | Ídem | Ídem | **PASS 3/3**: ninguna entidad «Hermes» |
| REG-NAME-H02 (persona Hermes Prova existente) | Enlaza a Hermes Prova y a Laia | Ídem | Ídem | **PASS 3/3** |
| REG-NAME-H03 (sin nota Hermes) | Persona nueva «Hermes», enlazada | Persona nueva, enlazada | Hermes (y Girona) pendientes de identificar | **PASS 3/3**: nunca lo ignora como vocativo |
| REG-NAME-M02 (sin @: «¿Cómo se crean los tipos de nota?») | Hefesto («this is about how your notes are designed») | Ídem | Ídem | **FAIL 3/3** frente al oráculo: el enrutado automático elige a Hefesto y no a Atenea. Sin escrituras |

- Resumen por ejecución: [agent-mentions-live-20261222.txt](../audits/agent-mentions-live-20261222.txt).
- **Sin rechazos del proveedor**, así que no hay ningún resultado no evaluable.
- **M02** es un comportamiento anterior a esta rama, porque el mensaje no lleva `@`: el agente único decide entre la guía y Hefesto. Con `@Atenea`, la persona puede elegir ya a Atenea. Corregirlo sin `@` sería un cambio de prompt o de criterio, y necesita una decisión aparte. El caso queda en la batería como fallo conocido.
  - Las respuestas salen en inglés porque el arnés no fija el idioma de la interfaz; no es un defecto del producto.
- **Detalle menor de H03:** en la ejecución 1, la confirmación decía «la identidad de Hermes queda pendiente», pero la nota de persona sí se creó. Es una discrepancia del texto de confirmación, no del efecto.
- **Geografía:** los cuatro casos crean, además, la jerarquía de Girona con `contained_in`. Varía entre ejecuciones (con o sin Gironès, «Girona (province)» o «(província)»). Es material para el diseño de [Hades y la nota de origen](hades-note-origin-fact.md).
