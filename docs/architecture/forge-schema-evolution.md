# Hefesto: evolución del NoteSchema con simulación (21/12/2026)

Estado: **experimental, en rama** `feat/hefesto-evolve-20261221` (base `f7d8f424`). No integrado en `dev` ni desplegado. Encargo del usuario del 21/12. No sustituye al [diseño de Forja](forge-design-20261212.md).

## Qué hace

El usuario cuenta un resultado inesperado o una necesidad. Hefesto entiende el objetivo, lee el esquema publicado y propone un borrador: cambios semánticos de tipos y propiedades, y tipos y propiedades nuevos, incluidas `array[note]` con `target_types`. Después ejecuta mensajes de ejemplo con **el mismo runtime y planificador** sobre una copia desechable con el esquema provisional, valora si el efecto cumple el objetivo y puede refinar y repetir. Publicar y guardar un ejemplo son decisiones separadas del usuario.

| Pieza | Dónde | Notas |
|---|---|---|
| Scope `evolve` | `odyssey_core/forge.py` (`compose_evolve_proposal`, `validate_scope_change`) | Varios objetos por borrador. Solo admite cambios compatibles con la publicación (`validate_publish_compatibility`): no cambian id, `value_type`, `required` ni restricciones de propiedades existentes; no toca tipos gestionados. Cada edición se compara con el esquema del que partió el borrador (`base_document`, desde el 22/12), así que lo que el propio borrador añadió sigue editable antes de publicar; la publicación compara con el esquema publicado en ese momento. Sin migración de notas. |
| Agente | `odyssey_runtime/forge.py` (`HefestoEvolver`), prompt `prompts/hefesto-evolve.txt` | Bucle nativo de function calling (`propose_changes`, `simulate_examples`). Mismo modelo y esfuerzo que Hefesto. Límites fijos: 8 rondas y 6 simulaciones por turno. Si se agotan, la salida lo dice (`incomplete`). Sin validadores entre IAs: la valoración (`met/partial/not_met/not_simulated`) es diagnóstico, no un gate. |
| Simulación | `odyssey_runtime/forge_simulation.py` | Proceso hijo con raíces propias en `state/forge-simulations/<actor>/<uuid>`, que se borran siempre. Bóveda vacía por defecto; copia de las notas del usuario solo si lo elige en ese borrador (`_use_vault`). Ni commit ni índices reales, y ningún recordatorio puede dispararse (el runtime no tiene dispatcher push). Devuelve respuesta, efectos por nota (creada/modificada, tipo, propiedades antes→después con nombres enlazados, líneas tal como se leen) y recordatorios. |
| Turno asíncrono | `composition.py` (`_start_forge_evolve_turn`) | `forge_turn` responde `state: running`. La UI sigue el progreso con `forge_load` (eventos `thinking/proposed/simulating/simulated`). Evita el límite de unos 100 s de Cloudflare. |
| UI | `odyssey_web/notes.js` (`drawEvolvePage`) | Entrada «Probar y mejorar con Hefesto» en el catálogo y en el modal del tipo. Muestra el borrador, las simulaciones (marcadas como «simulado, no se ha guardado nada») y la valoración. Publicar está en la cabecera; tras publicar, pregunta aparte si guardar el ejemplo: «sí» lo envía por el chat normal con el estado actual; «no» o el silencio no escriben nada. |

## Límites comprobados (validación live sintética, 21/12)

- Bóveda sintética nueva y 3 ejecuciones (4 turnos): la bóveda y el estado del entorno quedaron idénticos byte a byte (11 ficheros) en todas.
- El esquema puede no bastar. Con la definición mejorada, la misma petición creó un Evento en una ejecución y no en otra (en esa, el fact fue al día de Calendar). El motor no es determinista: **una simulación es evidencia, no garantía**. Hefesto lo informó como `partial`. No se tocaron prompts del motor ni reglas de Calendar.
- `participants` se rellenó con una persona existente, pero se descartó (`optional_property_not_applied`) en un caso con personas nuevas y una referencia colectiva («mis padres»). La causa exacta no se observa porque el sandbox no conserva trazas; candidato a caso de regresión si ocurre en uso real.

## Casos reales (rama `feat/hefesto-cases-20261221`, 21/12; no integrada ni desplegada)

- **Entrada:**
  - en el chat, cada respuesta tiene el icono «Mejorar este comportamiento con Hefesto», que abre una conversación de evolución con ese caso adjunto (operación `forge_case`, solo en borradores de evolución);
  - en la conversación con Hefesto, el usuario puede pedir un caso de su historial y Hefesto lo busca con `find_cases` y lo lee con `read_case`.
- **Contenido del caso** (`odyssey_runtime/forge_cases.py`): solo lectura y solo del almacenamiento de conversaciones de la propia cuenta (`ConversationRootResolver(actor)`).
  - El caso incluye el mensaje exacto, la respuesta, los efectos o el recibo, el request_id, la fecha y la versión del runtime cuando consta.
  - Del rastro diagnóstico solo se toman las `explanation` y el resultado de cada etapa (nombre, resultado y herramientas). Nunca el input, la salida raw, los argumentos ni el razonamiento.
  - La búsqueda devuelve como mucho 5 candidatos, entre los 600 turnos más recientes. Si hay varios, Hefesto los muestra o pregunta. Sin rastro diagnóstico lo dice («No constan trazas diagnósticas»).
- **Método:** Hefesto compara lo esperado con el resultado original y simula el mensaje con el esquema actual y con el borrador, sobre la copia sandbox de siempre.
  - Publicar el esquema y guardar un ejemplo siguen siendo pasos separados.
  - Si el caso ya cambió notas (recibo `affected_notes`), la UI no ofrece guardarlo otra vez y el prompt pide no proponerlo como ejemplo.
- **Límites:**
  - la versión del runtime se registra solo en las trazas nuevas (`runtime_version`, desde `deployed-commit`); los casos anteriores muestran «versión no registrada»;
  - las `explanation` solo existen si la traza profunda estaba activa en esa petición;
  - no hay búsqueda semántica en el historial: se buscan palabras exactas o el request_id;
  - el usuario no puede adjuntar el caso de otra cuenta, porque cada cuenta lee solo su propia raíz.

## Casillas de finalización y jerarquía (misma rama)

- **Capacidad derivada del esquema** (`completion_of` en `odyssey_core/note_queries.py`), sin booleanos ni ramas por tipo. Un tipo tiene casilla si su propiedad con `calendar_role: status` declara `calendar_open_values` y su `enum` contiene exactamente un valor que no es ni abierto ni oculto (el valor «hecho»). Si existe una propiedad opcional `completed_at` de tipo date-time, se rellena.
  - En el esquema de producto solo `task` cumple estas condiciones. Las definiciones de Task y Event no se han modificado.
- **Dónde aparece:**
  - en el título de la nota;
  - junto a cada hijo directo en «Contiene», con progreso «hechas/total», donde total son los hijos abiertos o hechos (un cancelado se muestra, pero sin casilla activa);
  - en las tareas no recurrentes de la vista Tareas de Cronos (las recurrentes mantienen «Completar esta»).
- **Mutación:** una única `edit_metadata` con control de revisión y hash.
  - Marcar escribe `status` = hecho y `completed_at` = ahora con desfase horario.
  - Reabrir escribe el primer valor abierto (`pending`) y borra `completed_at`. Para permitirlo, Core admite ahora `null` en una propiedad opcional de fecha (el texto libre sigue sin admitirse).
  - Después se emite `odyssey:notes-mutated` y Hades y Cronos se refrescan.
  - **La tarea superior nunca se marca automáticamente.**
- **Jerarquía:** la vista ya era genérica para cualquier propiedad `hierarchy: true`: ruta de ancestros navegable, «Contiene» con los hijos directos (desde backlinks, sin duplicar contenido) y descendientes indirectos aparte. Se comprobó con `parent_task` sobre tres niveles; `depends_on`, que no es jerárquica, se mantiene como referencia ordinaria. No se cambian datos.
- **Límites:**
  - reabrir siempre vuelve al primer valor abierto, no al estado anterior (por ejemplo, `in_progress`);
  - `completed_at` se reconoce por su id de propiedad; para marcarlo con un rol habría que modificar el esquema, y esto no se ha hecho;
  - la tarea superior no muestra casilla de progreso propia; el progreso solo aparece en «Contiene».
- **Pruebas:**
  - `tests/runtime/test_forge_cases.py`: historial propio, aislamiento entre cuentas, sin escrituras, traza y versión, una respuesta READ no se cuenta como guardada, y adjuntar solo a borradores de evolución;
  - `tests/core/test_direct_note_mutations.py`: completar, reabrir y capacidad derivada;
  - pruebas JS de app, notes y calendar;
  - smoke Chromium a 390 px y 1280 px con datos sintéticos:
    - completar y reabrir una subtarea, sin tocar la tarea superior;
    - completar en Cronos y comprobar la coherencia con Hades;
    - acción del chat y tarjeta del caso;
    - bóveda idéntica tras abrir un caso;
    - sin desbordamiento.

## Hefesto como conversación real (rama `feat/hefesto-thread-20261221`, 21/12; no integrada ni desplegada)

- **Thread normal.** Cada borrador de evolución tiene un thread `hefesto-<draft_id>` en el almacén de conversaciones de la propia cuenta: aparece en la lista y se busca, se archiva y se reabre como cualquier otro. No se ha creado un segundo sistema de threads.
  - Los mensajes del usuario y las respuestas de Hefesto (`speaker_id: hefesto`, con el mismo `request_id`) los escribe el servidor, también cuando no hay ninguna página abierta.
  - El borrador conserva el trabajo de esquema (documento, cambios, simulaciones y casos) y da su `request_id` a cada entrada.
  - Un borrador anterior a esta rama recupera su thread al abrirse, a partir de lo que guardó.
- **UI.** Es la vista de chat, con avatar, nombre, burbujas y el compositor fijo. `createHefestoThread` (en `notes.js`, sin módulo ni ruta nuevos) añade junto a cada respuesta:
  - la propuesta y las simulaciones;
  - los casos aportados o consultados;
  - «Publicar cambios», que es un paso aparte y confirmado;
  - solo después de publicar, la oferta de guardar un ejemplo. Ese guardado va por el chat normal y en una conversación nueva; un caso que ya se guardó no se vuelve a ofrecer.

  Accesos: desde Forja, «Probar y mejorar con Hefesto» continúa la conversación abierta o crea una; en una respuesta del chat, «Mejorar este comportamiento» abre una nueva con el caso.
- **Turnos robustos:**
  - el `request_id` lo elige la página: si se reenvía mientras el turno corre o cuando ya terminó, se sigue el mismo turno y no se ejecuta otra vez;
  - un turno cortado por un reinicio se marca como `interrupted` y se puede reintentar con el mismo id;
  - una conexión perdida no pierde nada: el aviso indica que la conversación se conserva, se reintenta con espera creciente y al volver a la pestaña, y hay un botón «Reintentar ahora»;
  - un mensaje que no llegó a enviarse se conserva y se reenvía con el mismo id;
  - la copia de las notas para simular se elige en cada turno.
- **Lectura.** Hefesto dispone de `read_notes`: lee hasta cinco notas actuales por ID a través del servicio de notas, en solo lectura y dentro de la cuenta. Sirve para entender lo que se guardó realmente en un caso y las notas relacionadas. Los threads de Hefesto nunca se ofrecen como casos.
- **Límites:**
  - el progreso de un turno en curso (las etapas) vive en la memoria del proceso; tras un reinicio solo queda «interrumpido»;
  - la decisión de guardar o no un ejemplo se recuerda en el navegador (`localStorage`), no en el servidor;
  - el thread muestra las últimas 40 intervenciones;
  - la lista usa como título el primer turno, que en un thread nuevo es la bienvenida de Hefesto.
- **Pruebas:**
  - `tests/runtime/test_forge_threads.py` (7): thread listado, turno repetido sin duplicar, abandonar y reabrir con el turno en curso, reinicio con reintento, fallo, borrador antiguo reconstruido, casos de otros threads y aislamiento entre cuentas, confirmación de la publicación;
  - `tests/odyssey_web_hefesto_thread.test.mjs` (6) y una prueba de app;
  - smoke en Chromium a 390 y 1280 px sobre datos sintéticos (sin clave de proveedor, así que los turnos fallan a propósito): borrador antiguo rescatado, lista, fallo con reintento, corte del edge con el mensaje conservado y reenviado una sola vez, recarga, acción contextual con caso, sin desbordamiento y bóveda idéntica.

### Fallo DEV del 21/12 a las 10:44 (versión 3f89d040), diagnóstico

- **Backend:** el turno terminó. El borrador (con copia de notas) guardó la respuesta de Hefesto con `assessment: partial`, dos cambios (definición de evento y `participants`) y dos simulaciones. Las simulaciones se limpiaron a las 10:44:58. El runtime no se reinició (sigue activo desde las 10:11) y el túnel no registra errores a esa hora.
- **UI:** «No se han podido cargar las notas.» apareció en castellano con la interfaz en catalán. Ese texto fijo solo lo produce `notes-client.js` cuando `fetch` falla sin respuesta HTTP. Por tanto falló la conexión del sondeo, no el servidor ni el proveedor. La página antigua dejaba ese error fijo y no ofrecía cómo continuar.
- **Causa de la desconexión:** no se puede determinar más (el edge no registra peticiones). Encaja con un corte de red en el móvil, la app en segundo plano o la caducidad de la sesión de Access. El disco (al 99 %) no impidió la escritura del borrador.
- **Recuperación:** el resultado sigue en el borrador. Con 3f89d040 o ee4a3dca reaparece al reabrir «Probar y mejorar con Hefesto»; con esta rama aparece como thread.

## Comunicación, previsualizaciones y estado de la conversación (rama `feat/hefesto-ux-20261221`, 21/12; no integrada ni desplegada)

- **Comunicación.**
  - El prompt de Hefesto pide respuestas breves y naturales, sin jerga técnica.
  - Debe distinguir una propuesta sin probar, una prueba positiva, una prueba negativa y un fallo técnico.
  - Si hay un caso original (aportado o que la persona pide revisar), Hefesto lo recupera con `read_case`/`read_notes` en lugar de inventar ejemplos, y dice si no puede acceder a él.
  - `explanation` es el detalle técnico preciso y se muestra plegado.
  - Campos nuevos de salida: `simulation_reviews` (por simulación: `expected`, `unexpected` o `technical_failure`, con comentario) y `untested` (lo que queda sin probar o sin conseguir).
  - Entrada nueva: `simulation_context` (`user_notes` o `empty_vault`).
- **Iteración y fallos.**
  - Hefesto itera dentro del presupuesto existente: 8 rondas y 6 simulaciones por turno.
  - Un fallo técnico de la simulación se reintenta una sola vez en el runtime y se informa como tal (`attempts: 2`), nunca como resultado.
  - El prompt prohíbe ajustar la definición por un fallo técnico y repetir simulaciones sin cambios.
- **Previsualizaciones.**
  - Cada nota simulada trae `after` (propiedades, nombres enlazados, etiquetas y hasta 30 líneas), sacado del sandbox descartado.
  - Se pinta con el mismo componente de nota de los hilos de Odyssey (`appendNoteEffectGroups` en `app.js`, pasado a Hefesto), con contorno discontinuo y la etiqueta «Simulación · nueva/modificada».
  - Al pulsarla se abre una vista previa temporal de solo lectura: no consulta ni modifica la bóveda.
- **Etiquetas en todos los hilos.**
  - Core añade `change: created|updated` a cada nota de `affected_notes` v3, según la operación confirmada (`CREATED`, o `UPDATED`/`MIGRATED`).
  - Se muestra como etiqueta pequeña arriba a la derecha, en espacio reservado junto al nombre, sin desplazarlo; traducida a es/ca/fr/en.
  - Los turnos antiguos, sin la marca, no muestran etiqueta.
- **Estado de la conversación**, separado del estado del turno:
  - `pending_validation` hasta que la persona publique o cierre;
  - `example_pending` tras publicar, si queda un ejemplo por decidir;
  - `validated`;
  - `closed`.

  `forge_decide` registra las decisiones explícitas: cerrar, reabrir, ejemplo guardado o descartado. La decisión del ejemplo deja de guardarse en el navegador. Un mensaje nuevo reabre la conversación. El estado se ve en una barra del hilo y en la lista.
- **Sin cambios:**
  - las definiciones reales de Event/Task;
  - los prompts del motor de memoria;
  - los presupuestos de rondas y simulaciones;
  - no se ha añadido ningún validador entre IAs.
- **Límites:**
  - `simulation_reviews` es el juicio de Hefesto; solo el fallo técnico lo fija Core.
  - La vista previa muestra los IDs internos de las propiedades, no sus nombres visibles.
  - En las simulaciones antiguas (sin `after`), la vista previa muestra solo las líneas añadidas.
  - No se ha hecho ninguna llamada real al proveedor en esta etapa: el comportamiento del prompt nuevo no está medido.
- **Pruebas:**
  - Python: `test_forge_threads.py` (10), `test_forge_evolve.py`, snapshots y procesos;
  - JS: `odyssey_web_hefesto_thread.test.mjs` (8) y app (63, con etiquetas y estado en la lista);
  - smoke en Chromium a 390 y 1280 px con datos sintéticos.

  El smoke comprueba:
  - las etiquetas arriba a la derecha sin solaparse con el nombre;
  - el contorno discontinuo;
  - los veredictos;
  - la vista previa;
  - cerrar y reabrir;
  - el estado en la lista y tras recargar;
  - que no hay desbordes y que la bóveda queda idéntica.

## Pruebas

- `tests/runtime/test_forge_evolve.py`: composición, rechazo de cambios de almacenamiento o gestionados, aislamiento byte a byte, bóveda vacía sin opt-in, flujo propuesta→simulación→refinado→publicación solo tras aprobación, fallo transparente, bucle con cliente guionizado y efectos legibles.
- `tests/odyssey_web_notes.test.mjs`: flujo UI con guardar ejemplo sí/no/silencio.
- Smoke Chromium a 390 px y 1280 px sin desbordamiento.
