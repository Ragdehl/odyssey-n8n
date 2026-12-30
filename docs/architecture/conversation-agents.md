# Agente de la conversación y relevo semántico (21/12/2026)

Estado:
- **Fase B, relevo:** implementada en `feat/agent-handoff-20261221` (dc6cae27), construida sobre la fase A de `feat/review-thread-20261221` y sobre el arreglo del composer (cherry-pick de da63a7de).
- **Selección directa y continuidad:** implementadas en la sucesora `feat/agent-selection-20261221`, construida sobre dc6cae27; ver [más abajo](#selección-directa-desde-el-agente-único-featagent-selection-20261221).
- **Entrada única y retorno semántico (alternativa A):** validada por Edgar el 21/12 e implementada en `feat/agent-selection-20261221` el 22/12; ver [más abajo](#una-sola-entrada-y-retorno-semántico-alternativa-a-validada-2112-implementada-2212).

Nada está integrado ni desplegado. Edgar lo validó como principio general: no es una excepción de las revisiones.

## Principio
- **Quién empieza:** toda conversación (normal o de revisión) empieza con Odyssey.
- **Quién decide el relevo:** el routing existente; no hay un planificador ni un clasificador nuevos.
  - El agente único decide la operación: WRITE, READ, SUPPORT…
  - Dentro de SUPPORT, el agente único nombra quién atiende la unidad (`units[].agent`: `hefesto` para diseñar o cambiar el NoteSchema, `guide` para ayuda, fallos y propuestas). Distinguir «crear nota» (WRITE) de «crear tipo» (SUPPORT con Hefesto) sigue siendo cosa de la definición ORFEO existente.
  - Si el plan no nombra agente (planes antiguos, la cadena histórica), la guía de Atenea decide como antes si hay `forge_proposal`.
- **El relevo:** cuando hay `forge_proposal` (elegida por el plan o por Atenea) y la conversación existe, Hefesto toma ese turno directamente en la misma conversación:
  - sin botón «Abrir Forja»;
  - sin mostrar la respuesta de Atenea, que queda en el diagnóstico;
  - sin que la persona repita el texto.
- **Intenciones mixtas:** un mensaje con varias partes (por ejemplo WRITE + diseño de esquema) conserva la descomposición del agente único. Solo la parte de esquema cambia de interlocutor; la escritura sigue siendo de Odyssey, con sus confirmaciones.

## Estado explícito, no prefijo
- **Archivo de estado:** `conversation-agents/<sha256(workspace)>/<sha256(conversación)>.json`, con `{conversation_id, workspace_digest, agent, draft_id, updated_at}`, en la raíz de la cuenta y aparte de la transcripción.
- **Agentes posibles:** hoy `odyssey` y `hefesto`.
- **Ampliación futura:** un agente nuevo (Quirón, antes «Sócrates»; ver [Olimpo](olimpo-agents.md)) se añadiría al conjunto con su trabajo enlazado; no se ha construido ninguno.
- **Hilos antiguos:** los `hefesto-<draft>` se leen como de Hefesto sin necesidad de archivo.
- **Borrador enlazado y aislado:**
  - su scope es `{"kind": "evolve", "conversation_id": …}`;
  - su ID es estable por cuenta y conversación, así que un segundo relevo continúa el mismo borrador;
  - la Forja no lo confunde con su conversación de evolución general, porque el scope es distinto.
- **Dónde escribe Hefesto:** en la conversación enlazada (`forge_threads.thread_of`):
  - nunca la crea ni le añade bienvenida;
  - el mensaje relevado (`relayed_from`) no se duplica, porque ya es el turno de la persona.
- **Escritores y relevo:**
  - Odyssey y Hefesto escriben en la conversación bajo el mismo `_conversation_lock`, con IDs distintos;
  - el turno de Hefesto es `hefesto-<sha256(request_id)>`;
  - el relevo es idempotente por petición: una entrega recuperada no arranca un segundo turno.
- **Dónde ocurre el relevo:** en el único punto donde se guarda la respuesta final de la cola (`_execute_queued_product`) y en la reconstrucción tras un reinicio (`product_progress`).
  - El turno de la petición pasa a ser un aviso fijo de Hefesto, sin IA: «Soy Hefesto: esto es diseño de tus notas…».
  - Su respuesta real llega como turno propio cuando termina.
- **En una revisión:** el caso se adjunta al borrador una sola vez y sin burbuja, porque la tarjeta ya lo muestra.
- **Fallo del relevo:** si falla, queda la respuesta de Atenea con su acción de Forja, como hoy.

## Interfaz
- **Al abrir o recargar** una conversación, la página lee `conversation_agent`, que es una lectura local sin proveedor.
  - Si el agente es Hefesto, sigue su borrador en la misma vista: burbujas, tarjetas de propuesta, simulación y publicación.
  - El composer envía a la cola de Odyssey (entrada única); solo los hilos Forja antiguos envían a `forge_turn`.
- **Barra sobre el composer:** «Hablando con Hefesto · Volver a Odyssey».
  - Volver es explícito y durable.
  - El borrador sigue enlazado: un nuevo relevo semántico lo retoma.
  - Al volver se restauran el placeholder, el modo y el handler de Odyssey (arreglo da63a7de).
- **Confirmaciones:** publicar el esquema y guardar un ejemplo siguen pidiendo su confirmación propia; enviar un informe, también.

## Pruebas
- **`tests/runtime/test_conversation_agents.py`:**
  - el relevo en la misma conversación, con aviso, borrador enlazado, el mensaje tal cual, sin duplicado y nada publicado;
  - la idempotencia;
  - los casos que no se relevan: SUPPORT sin propuesta, WRITE y petición sin conversación;
  - el mensaje mixto;
  - la revisión, con el caso adjunto sin burbuja y el original intacto;
  - la recarga, volver a Odyssey, retomar y continuar el mismo borrador;
  - Hefesto sin borrador, el aislamiento entre cuentas, un agente desconocido y los hilos antiguos;
  - el edge.
- **JS:** una conversación relevada recarga con Hefesto; la continuación entra por producto (nunca `forge_turn`) y sigue el hilo; un plan sin Hefesto retira la barra sin clic; el botón de volver sigue funcionando. Paridad edge/n8n.
- **Entrada única (`test_conversation_agents.py`):** continuación con aviso corto e idempotente, fallo que conserva el estado, retorno, nuevo aviso completo al volver, hilos Forja intactos, contexto con nombres y línea de agente activo, aislamiento por workspace, la ruta en cola y el reparto de un mensaje mixto.
- **Chromium a 390 y 1280 px:** la barra del agente.
- **Selección directa y continuidad:** ver la sección propia.

## Selección directa desde el agente único (`feat/agent-selection-20261221`)
- **Contrato del agente único:** cada unidad lleva `agent` (`guide`, `hefesto` o null), obligatorio en el esquema estricto de `submit_plan`.
  - En el prompt cambia una sola línea, la de `units`: una unidad SUPPORT la responde el agente de su campo `agent`; `hefesto` cuando pide diseñar o cambiar el NoteSchema (como ya define SUPPORT en ORFEO), `guide` para ayuda, fallos o propuestas, null para el resto de operaciones.
  - No hay clasificador nuevo ni regla por frase: es la misma decisión que el prompt ya tomaba al elegir SUPPORT, ahora explícita.
- **Del plan a Core:** el planificador baja la unidad a `GuideAction(request, agent=…)`; Core la registra con `ActionResult.delegated_agent`, que se serializa como `delegated_agent`.
- **En el runtime:** si el agente es Hefesto, no se llama a Atenea.
  - La unidad queda con una oferta fija y localizada («Esto es diseño de tus notas: puedes trabajarlo con Hefesto en la Forja.») y `forge_proposal` sin scope.
  - `_agent_handoff` la convierte, como antes, en el turno de Hefesto en la misma conversación.
  - Sin conversación queda la oferta con su acción «Abrir Forja», que es un camino válido.
  - La etapa se registra como `agent_selection`, sin llamada al proveedor.
  - `guide` o null siguen yendo a Atenea, sin cambios.
- **Arreglo encontrado en vivo (A03):** tras el relevo, la respuesta conservaba arriba el `feedback_report` de Atenea, y la interfaz habría mostrado «Enviar informe» bajo el aviso de Hefesto. Ahora el relevo lo quita si ninguna presentación conserva un informe.
- **Continuidad de contexto, de Odyssey a Hefesto:** si el borrador está enlazado a una conversación, Hefesto recibe como `conversation_history` esa conversación y no solo su borrador.
  - Incluye los turnos de la persona y de Odyssey anteriores al relevo y los que haya entre sus propios turnos, con quién dijo cada uno (`speaker`: Odyssey, Atenea o Hefesto).
  - Excluye el mensaje actual.
  - Límites: 64 turnos y 32 KiB.
  - Los borradores no enlazados siguen usando su propio historial.
- **De Hefesto a Odyssey:** el planificador ya ve los turnos de Hefesto como turnos del asistente (`recent_context`). No se ha cambiado su entrada.
- **Pruebas offline nuevas:**
  - el agente nombrado llega a `GuideAction` (`hefesto`, `guide` y null);
  - en el runtime del entorno, con la cola: la selección directa no llama a Atenea, releva, no escribe nada ni deja informe, y una entrega repetida no arranca a Hefesto dos veces;
  - `guide` sigue en Atenea;
  - Hefesto lee la conversación a la que se une y luego sus propios turnos;
  - la ruta con cola da a una revisión su caso como primer turno del contexto, lo que cierra el hueco de la fase A.

### Pruebas en vivo (21/12, autorizadas, fixtures sintéticas aisladas)
Se usó el runner real del agente único (`experiments.single_agent.run_physical` con `ODYSSEY_SA_PRODUCT_PIPELINE=1`) con [`tests/regression/cases/agent-routing.json`](../../tests/regression/cases/agent-routing.json): una bóveda sintética por caso, en serie, con `gpt-6-luna`. No hubo rechazos del proveedor.

| Caso | Mensaje (resumen) | Antes (dc6cae27) | Después (selección directa) |
|---|---|---|---|
| A01 corrección | «no venía toda mi familia: solo fuimos Lluc y Aina» | WRITE; fixture con fecha futura (precondición inválida) | WRITE en el día 13: el viaje enlazado, Lluc y Aina enlazados, «tu familia» pendiente con candidatos; nada borrado; sin Hefesto. **PASS** (fixture corregida) |
| A02 fallo | «se me guardó la misma nota dos veces, ¿me ayudas a reportarlo?» | SUPPORT con Atenea, sin efectos | igual: Atenea ofrece un borrador editable y no envía nada. **PASS** |
| A03 esquema | «propiedad acompañantes en los eventos» | SUPPORT, Atenea y relevo; 5,8 s; quedaba el informe arriba | SUPPORT con `agent=hefesto`: relevo sin Atenea, sin informe; 3,2 s. **PASS** |
| A04 crear nota | «crea una nota para el viaje a Valencia… con Laia» | WRITE | WRITE: nota de evento, Laia enlazada y jerarquía geográfica; sin Hefesto. **PASS** |
| A05 mixto | «apunta el cine con Laia, y quiero una propiedad de valoración» | — | WRITE (día 14, Laia enlazada) y SUPPORT con Hefesto; solo la segunda parte cambia de interlocutor. **PASS** |
| A06 crear tipo | «un tipo de nota nuevo para recetas» | — | SUPPORT con Hefesto, ninguna nota creada. **PASS** |

- **Ahorro por petición de esquema:** una llamada a Atenea, ≈ 2 s y ≈ 12,5 k tokens de entrada.
- **Lo que estas pruebas no ven:**
  - la respuesta real de Hefesto, porque el runner termina antes que su hilo de fondo;
  - el idioma del aviso, en inglés porque la fixture no guarda idioma de interfaz.
- **Muestra:** es una ejecución por caso, no una certificación.
- **Evidencia:** en el WD, `agent-handoff/live-route-20261221/`.

## Una sola entrada y retorno semántico (alternativa A, validada 21/12, implementada 22/12)
**Entrada única.** Todo mensaje de una conversación pasa por la cola de Odyssey, también con Hefesto activo. El agente único decide igual que en el primer turno; no hay router, clasificador ni validador nuevo:
- **Unidad `SUPPORT` con `agent=hefesto`:** continúa el borrador enlazado mediante `_agent_handoff`.
  - Si el estado ya era Hefesto con ese borrador, el aviso es corto («Sigo con ello.») y la entrada del borrador guarda `continued`.
  - Si se vuelve a un borrador existente desde Odyssey, el aviso completo se repite.
- **Sin unidad para Hefesto (WRITE, READ, ayuda…):** responde Odyssey y `_return_to_odyssey` deja el estado en `odyssey`. El `draft_id` se conserva para retomarlo.
  - Un turno fallido o cancelado no cambia el estado.
  - Los hilos Forja antiguos (`hefesto-…`) no cambian.
- **Mensaje mixto:** se resuelven ambas partes.
  - Hefesto recibe solo el `delegated_request` de sus unidades (`_relayed_message`), no el texto entero, para no rehacer lo que Odyssey ya registró.
  - Un mensaje que va entero a Hefesto le llega tal como se escribió.

**Contexto con identidad del interlocutor.** `_planner_context` sustituye a las tres llamadas que había:
- recibo en cola;
- `recent_conversation_context`;
- `core_execute`.

Lo que añade al contexto:
- `speaker` en cada turno del asistente (Odyssey, Atenea o Hefesto), mediante `recent_context(with_speakers=True)`;
- el caso de revisión primero, como antes;
- con un agente activo, una última línea que dice que la persona está hablando con Hefesto y tiene un borrador abierto.

Hefesto recibe el mismo historial con nombres (`_bound_conversation_history`). En el prompt del agente único hay dos cambios:
- INPUT describe esas marcas;
- la frase de `agent` añade que todo mensaje llega primero al agente único, y que es unidad del otro agente solo lo que continúa su trabajo según el significado en contexto.

No hay reglas por palabra ni por idioma.

**Web.** Solo los hilos Forja antiguos envían directamente a `forge_turn`. Tras cada resultado, `syncConversationAgent` lee el estado:
- con Hefesto: abre o sigue (`follow`) su hilo;
- con Odyssey: retira la barra sin clic.

### Pruebas en vivo (22/12, autorizadas; fixtures sintéticas aisladas de `REG-ROUTE-A03`, runtime real en cola y espera real a Hefesto)
**S1 (`thread-s1`):**

| Turno | Mensaje | Plan | Estado tras el turno | Odyssey | Hefesto |
|---|---|---|---|---|---|
| 0 | petición de esquema | SUPPORT → Hefesto, aviso completo | hefesto | 4,3 s | 84 s, propone y simula |
| 1 | «Sí, que se puedan elegir varias personas.» | continuación, «Sigo con ello.» | hefesto | 8,6 s | 81 s, mantiene la lista |
| 2 | «Vale.» (ambiguo) | continuación | hefesto | 8,4 s | 81 s |
| 3 | «Apunta que el sábado 14 fui al cine con Laia.» | WRITE | odyssey (borrador conservado) | 25,7 s | — |
| — | recarga del runtime | | | | |
| 4 | vuelta al borrador (mascotas) | SUPPORT → Hefesto, mismo borrador, aviso completo | hefesto | 3,8 s | **falló a los 96 s** (fallo F2 de la Forja, abajo) |
| 5 | «Perfecto. Y apunta que el domingo 15 comí con Lluc.» | solo WRITE: «Perfecto» no pedía nada a Hefesto | odyssey | 30,9 s | — |
| 6 | reenvío del mismo `request_id` | `delivery_replayed`, sin efectos | | 0,0 s | — |

**S2:**
- Probó un mensaje mixto con Hefesto activo y un READ de vuelta. El routing fue correcto: SUPPORT+WRITE en 22,6 s y READ «Comiste con Lluc» en 15,7 s.
- Hefesto recibió el mensaje entero, simuló también la comida y ofreció guardarla como ejemplo. De ahí `_relayed_message`.

**S3, tras el arreglo:**

| Turno | Mensaje | Resultado | Odyssey | Hefesto |
|---|---|---|---|---|
| 0 | petición de esquema | SUPPORT → Hefesto | 2,6 s | 54 s, propone y simula 2 casos |
| 1 | «Sí, adelante con eso, y apunta que el domingo 15 comí con Lluc.» | WRITE (día 15) + continuación con solo su parte | 15,8 s | 51 s; ya no simula la comida |
| — | recarga | | | |
| 2 | «Que no sea obligatoria.» | continuación corta en el mismo borrador | 7,9 s | 51 s; responde sobre el carácter opcional |
| 3 | «¿Con quién comí el domingo 15?» | READ «comiste con Lluc»; estado odyssey | 16,8 s | — |
| 4 | reenvío del mismo `request_id` | replay, sin efectos | 0,0 s | — |

En todos los escenarios:
- el esquema real quedó intacto y `published_revision` siguió vacío;
- Hefesto dijo siempre que no había publicado nada.

**Coste.** Cada turno de Hefesto lleva antes una llamada del agente único: 2,6–8,6 s, frente a 50–96 s del propio turno de Hefesto.

### Fallos encontrados y corrección (rama `fix/create-members-draft-edit-20261222`, sobre f17afaaa)
- **F1 (Core, desplegado desde 71cadffc), corregido:**
  - **Fallo:** una nota cuya propiedad `array[note]` nombra notas creadas en la misma escritura fallaba con `Conflicting CREATE property mutations` y la escritura entera se revertía.
  - **Causa:** `lower_write_proposal` deja un `set` con los miembros existentes y un `add_member` por cada nota nueva; `_bind_property_targets` los añadía detrás; los materializadores de CREATE y UPDATE rechazan mezclar valor completo y miembros.
  - **Arreglo:** en `_bind_property_targets`, un miembro de una lista que la unidad ya fija entera se une a ese `set`. La validación de esquema (tipos destino, unicidad, jerarquía) y la atomicidad no cambian.
  - **Efecto visible:** los existentes quedan primero y los creados detrás.
  - **Pruebas:** `tests/regression/test_create_with_new_note_members.py`, de extremo a extremo por Core: solo nuevos, nuevos y existentes, reemplazo en nota existente, `add_member` suelto, tipo no admitido.
- **F2 (Forja), corregido:**
  - **Causa:** `ForgeDraftRepository.update` comparaba cada edición `evolve` con el propio borrador, así que una propiedad añadida por el borrador parecía publicada.
  - **Arreglo:**
    - el borrador guarda el esquema del que partió (columna `base_document`, añadida en sitio como `published_revision`);
    - la edición se compara con ese esquema;
    - la publicación vuelve a comparar con el esquema publicado en ese momento (sin cambios);
    - los borradores anteriores a la columna mantienen la comparación antigua.
  - **Pruebas:** `tests/regression/test_forge_draft_property_edit.py`: cambiar, quitar, publicada protegida, almacén antiguo y su actualización.
- **F3 (Core), corregido el 22/12:**
  - **Fallo:** si el fact de un miembro nuevo enlaza la nota nueva que lo lista («Ana y Max vienen a mi cena»), cada creación esperaba a la otra (`CYCLIC_CREATE_DEPENDENCY`) y no se escribía nada.
  - **Arreglo, solo dentro de una escritura todo o nada** (lote atómico o lote preparado para revisión):
    - las aristas de enlace (fact o propiedad de nota) entre notas de un mismo ciclo de creación dejan de imponer orden;
    - un enlace de fact ya lleva la ruta preasignada del destino;
    - una propiedad que nombra una nota aún no creada se aplica a la nota creada en cuanto el destino existe, con una mutación diferida (`amend` solo de propiedades) en la misma transacción.
  - **Se conserva:**
    - la validación normal: tipos destino, unicidad y ciclos de jerarquía, que ahora se rechazan al aplicar el enlace y revierten todo;
    - si una nota del ciclo no se escribe o el enlace diferido falla, la transacción no publica nada;
    - sin lote atómico, el ciclo se sigue aplazando como antes.
  - **Efecto visible:** la nota que lista recibe una revisión más dentro de la misma petición.
  - **Pruebas:** ciclo mutuo, ciclo de tres notas, varios miembros con nuevos y existentes, fallo del enlace diferido con rollback completo, ruta no atómica aplazada y ciclo de jerarquía rechazado (prueba previa).
- **Observación F4 (anterior, solo documentada; queda para después porque corregirlo bien no es de presentación, sino crear un repositorio Git en el sandbox de simulación):** las simulaciones de Hefesto sobre bóveda vacía no tienen repositorio Git. La etapa `git` falla siempre sin impedir la escritura, pero cuando otra cosa falla el mensaje culpa a Git.

**Verificación en vivo de las correcciones:**
- **F3, simulaciones reales de Hefesto** («Ana viene a la cena con su perro Max», «Ana y Max vienen a mi cena», 2 veces cada una):
  - 4/4 completadas; antes, 0/5.
  - En 3 se crea el evento con Ana y Max en `attendees`. En la cuarta el modelo no creó nota de evento y registró el hecho en Ana y Max.
- **Conversación S5 (como S4, tras F3):**
  - los 6 pasos con el reparto esperado (Hefesto, continuación, recarga, WRITE con retorno, vuelta al borrador, replay sin efectos);
  - Odyssey: 2,7–3,4 s en los turnos con Hefesto y 27,9 s en el WRITE; Hefesto: 39–72 s;
  - turno 1: aclaración (ver límites).
- **Simulación real de Hefesto:**
  - «El sábado voy al concierto con Marta y Luis» con `attendees` propuesto: 2/2 completadas, con el evento creado y `attendees` = [Marta, Luis]. Antes, 3/3 fallidas.
- **Turno de S1 que había fallado (F2), repetido** sobre una copia con `base_document`: `met`, 2/2 simulaciones completadas.
- **Conversación S4:**

  | Turno | Mensaje | Resultado | Odyssey | Hefesto |
  |---|---|---|---|---|
  | 0 | lista de asistentes | SUPPORT → Hefesto | 3,5 s | 75 s; simula Ana y Luis como asistentes (F1) |
  | 1 | «Que también se puedan poner mascotas.» | continuación corta; Hefesto edita su propiedad (F2) | 3,4 s | 78 s, `partial`: 1 simulación cae en F3 |
  | — | recarga | | | |
  | 2 | «Apunta que el sábado 14 fui al cine con Laia.» | WRITE; estado odyssey | 25,7 s | — |
  | 3 | vuelta a los acompañantes | mismo borrador, aviso completo | 3,1 s | 72 s, `partial` (F3) |
  | 4 | reenvío del turno 2 | replay, sin efectos | 0,0 s | — |

  El esquema real quedó intacto y no se publicó nada.

## Límites
- **Reparto semántico:**
  - depende de que el agente único rellene `agent` y reparta las continuaciones;
  - en vivo, «Vale.» siguió con Hefesto, y «Perfecto.» seguido de otra petición no generó unidad para él (aceptable, pero no la única lectura posible);
  - la muestra es pequeña;
  - si el plan no nombra agente, se usa la guía de Atenea;
  - la cadena histórica (`chain`) no emite `agent`.
- **Mensaje mixto:** Hefesto recibe la redacción del planificador de su parte (`delegated_request`), no las palabras de la persona; el historial con nombres sí las conserva.
- **Latencia:** cada turno con Hefesto pasa antes por el agente único (≈ 3–9 s, con historial).
- **Mientras Hefesto trabaja:** si llega otra continuación para él, la Forja la rechaza como ocupada; la persona ve la oferta de Hefesto, pero su mensaje no llega a él y debe repetirlo al terminar. Sin prueba en vivo. Odyssey sí atiende las demás peticiones.
- **Composer:** tras un WRITE con Hefesto activo, siguen vigentes las reglas de modo del hilo.
- **F4:** en un fallo de simulación, el mensaje puede citar Git aunque esa no sea la causa.
- **Hefesto y sus propias propiedades:** `propose_changes` sustituye el conjunto completo sobre el esquema publicado. Una vez (S5), Hefesto usó `edit_property` sobre una propiedad que solo existía en el borrador; la herramienta la rechazó y Hefesto pidió aclaración. En S4, el mismo mensaje salió bien con el `create_property` ampliado. Es variabilidad del modelo dentro del contrato vigente, sin cambio de prompt.
- **Fuera de este alcance:** Quirón y otros agentes personales ([Olimpo](olimpo-agents.md)); el conjunto de agentes y el enum de `agent` se ampliarían con su contrato.
