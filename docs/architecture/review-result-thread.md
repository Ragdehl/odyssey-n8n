# «Revisar resultado»: hilo de revisión independiente (21/12/2026)

Estado:
- **Fase A implementada** en `feat/review-thread-20261221`, sin integrar ni desplegar.
- **Fase B** (Hefesto en el mismo hilo): propuesta pendiente de aprobación.

Diseño validado por Edgar el 21/12. Sustituye la propuesta «Revisar resultado» de `design/thread-follow-up-review-20261221` (§5), que trabajaba dentro del hilo original.

## Comportamiento (fase A)
- **Acción en cada respuesta:** al final de cada respuesta terminada de Odyssey aparece una única acción azul con icono de alerta y el texto «Revisar resultado». El texto accesible y el tooltip dicen: «¿No era lo que esperabas? Revisa este resultado».
  - No aparece en los mensajes de la persona.
  - Tampoco en los hilos de Hefesto ni dentro de una revisión: una revisión no se revisa a sí misma.
- **Crear el hilo de revisión:** al pulsarla se crea, o se reabre si ya existe, un **hilo nuevo** `review-<sha256(conversación, petición)>`.
  - Hay una sola revisión por respuesta, y la conversación original no cambia.
  - En el hilo original la acción pasa a decir «Ver revisión» cuando el feed ya conoce esa revisión. Es la navegación en el sentido original → revisión.
- **Título y estado propios:**
  - el título es «Revisión: <mensaje original recortado>»;
  - el estado es *Revisión abierta* o *Revisión cerrada*, con su propio filtro en Activos/Completados del feed;
  - cerrar o reabrir solo cambia el registro de la revisión.
- **Tarjeta del caso** al inicio del hilo, persistente al recargar porque se vuelve a leer de la cuenta. Contiene:
  - el mensaje original y su fecha;
  - un resumen de la respuesta;
  - las notas afectadas, por nombre y clicables;
  - «Ir al mensaje original», que abre el hilo original y resalta y enfoca el mensaje exacto, cargando páginas anteriores si hace falta (hasta 10);
  - los detalles técnicos plegados: las explicaciones de cada etapa, las etapas con sus herramientas y la versión.
  - **Sin IDs visibles:** se guardan solo en atributos de datos, para navegar.
- **Sin IA al pulsar:** el hilo empieza con una pregunta fija en el idioma de la interfaz: «¿Qué ha pasado? ¿Qué esperabas?».
- **Explicación de la persona:** su respuesta es un turno normal de ese hilo. El **agente único existente** la deriva como siempre:
  - corrección factual → WRITE, con su consentimiento y parámetros normales;
  - fallo o soporte → SUPPORT/Atenea, que puede preparar el borrador de informe editable que ya existe (nunca se envía);
  - cambio de esquema → SUPPORT/Atenea con `forge_proposal`.
  - No hay palabras clave, ni segundo botón, ni routing nuevo.
- **El caso como contexto:** llega al agente como el turno **más antiguo** de su contexto («This conversation reviews an earlier request…», con el mensaje, la respuesta y los nombres de las notas). Así nadie tiene que repetirlo.
  - Es contexto de conversación, no un cambio de prompt.
  - Lo consume la preparación de la petición (`core_execute` → `recent_context`) y `recent_conversation_context`.

## Persistencia y permisos
- **Dónde se guarda:** todo vive en la raíz de conversaciones de la propia cuenta.
  - El hilo usa el almacén de siempre.
  - El registro va en `reviews/<sha256(workspace)>/<conversation_id>.json`, con las claves exactas `conversation_id`, `workspace_digest`, `source_conversation_id`, `request_id`, `title`, `state`, `created_at` y `updated_at`.
- **Contenido del caso:** no se copia. Se vuelve a leer del historial con `forge_cases.load_case`, de solo lectura.
- **Fuera de la cuenta:** otra cuenta no puede abrir ni leer una revisión ajena; su raíz es distinta.
- **Registro manipulado:** se rechaza.
- **Bóveda:** abrir, cargar, cerrar o reabrir no toca la bóveda ni ejecuta peticiones. La prueba lo comprueba con un runtime sin servicio de notas y un ejecutor que falla si se llama.
- **Operaciones** del endpoint de notas: `review_open {request_id, conversation_id}`, `review_load {conversation_id}` y `review_state {conversation_id, state}`. El runtime valida la forma exacta; el edge y n8n solo la reenvían, con paridad.

## Pruebas
- **Python (`tests/runtime/test_review_threads.py`):**
  - hilo nuevo con la pregunta fija;
  - ningún archivo existente cambia: compara los hashes de toda la raíz;
  - idempotencia;
  - caso, título y estado tras recargar;
  - cerrar y reabrir, y rechazo de un estado inválido;
  - aislamiento entre cuentas;
  - revisar una revisión y una petición inexistente;
  - registro manipulado;
  - el caso como primer turno del contexto;
  - operaciones del runtime y listado del feed;
  - el edge.
- **JS (`tests/odyssey_web_app.test.mjs`):**
  - la acción es lo último de la respuesta y no aparece en el mensaje de la persona;
  - `review_open` sin ninguna llamada de producto;
  - la tarjeta sin IDs;
  - la pregunta inicial y el composer disponible;
  - cerrar;
  - volver al mensaje exacto del original sin añadirle nada.
- **Paridad edge/n8n:** añadir casos de prueba cambió la secuencia del fuzz y destapó un desfase anterior: n8n no tenía `request_id`/`use_vault` en `forge_turn` ni `forge_case`/`forge_decide`. Se ha alineado n8n con el edge.
- **Chromium a 390 y 1280 px:** la acción y la tarjeta; capturas en el WD, `review-thread-ui/`.

## Límites de la fase A
- **Hefesto no habla todavía en el mismo hilo.** Si Atenea propone un cambio de esquema dentro de una revisión, la acción actual «Abrir Forja» abre la Forja, que es una pantalla y no un hilo. Ver fase B.
- **Regla vigente de los hilos:** si en una revisión el agente hace un READ y después la persona pide una corrección (WRITE), se le pide empezarla como petición nueva («READ_THREAD_WRITE_REQUIRES_NEW_THREAD»). No se ha cambiado; eximir las revisiones sería una decisión aparte.
- **Sin prueba semántica en vivo:** la derivación semántica (WRITE / Atenea / esquema) no se ha probado en vivo. Es el routing existente, y su prueba sintética con llamadas a proveedor necesita autorización. Faltan los casos: corrección de «mi familia» a «mis hijos» → WRITE; «se ha guardado dos veces» → SUPPORT con informe; «quiero una propiedad de acompañantes» → SUPPORT con `forge_proposal`.
- **Idioma de la pregunta inicial:** se fija al crear la revisión.

## Fase B propuesta: Hefesto en el mismo hilo de revisión (requiere cambio de arquitectura)

> Sustituida (21/12): Edgar pidió generalizarla a toda conversación. Ver [conversation-agents.md](conversation-agents.md).
Hoy un borrador de Hefesto está atado a su hilo `hefesto-<draft_id>`, y la página decide adónde va el composer por ese prefijo. Para que Hefesto conteste dentro de la revisión, sin abrir un tercer hilo y sin repetir la explicación, hace falta:
1. **Borrador enlazado a la revisión.** `forge_begin` acepta un `conversation_id` de revisión propia de la cuenta y el borrador lo guarda.
   - `forge_threads.ensure_thread`, `_hefesto_say` y `_forge_loaded` escriben en ese hilo en lugar de `hefesto-<draft_id>`, sin bienvenida de Hefesto.
   - El registro de la revisión guarda `forge_draft_id`.
2. **«Continuar con Hefesto» en la respuesta de Atenea.** Dentro de la revisión, la acción crea ese borrador enlazado, adjunta el caso (`forge_case`) y envía como primer turno de Hefesto la explicación que la persona ya dio.
3. **Composer de la revisión.** Muestra con quién se habla («Hablando con Hefesto · Volver a Odyssey») y envía a `forge_turn` mientras Hefesto lleva la conversación.
   - Las tarjetas de propuesta, simulación, aprobación de esquema y ejemplo (con consentimiento aparte, como hoy) se pintan sobre las burbujas del mismo hilo.
4. **Edge y n8n:** `forge_begin` con `conversation_id`, con pruebas de paridad.
5. **Pruebas:**
   - persistencia y recarga del hilo mixto;
   - sin tercer hilo;
   - publicar solo con aprobación;
   - el ejemplo solo con su consentimiento;
   - aislamiento entre cuentas;
   - Odyssey y Hefesto no escriben turnos con el mismo `request_id`.

Riesgo principal: dos escritores (la cola de Odyssey y el hilo de Hefesto) en la misma conversación. Se mitiga con el bloqueo de conversación existente y con IDs de petición distintos.
