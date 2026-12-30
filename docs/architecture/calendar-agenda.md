# Calendar: agenda con horas, recurrencias, vista Tasks y recordatorios

Estado 19/12/2026, rama `feat/calendar-agenda-20261219` (desde `09829091`, que incluye SUPPORT). La agenda (§1) está **desplegada en DEV** con autorización del usuario. §2–§5 están implementados en la rama `feat/temporal-reminders-20261219` (desde `e16083d0`) con tests sintéticos, **sin desplegar**: pendientes de revisión del usuario (decisión del 19/12).

## 1. Implementado: agenda 1/3/7 días

Recupera la proyección determinista histórica (`c8bbc5df^:odyssey_apps/calendar/queries.py`, `tasks/query.py`) sin la arquitectura antigua (sin Apps E3 ni Router) y sin work sessions.

- **Roles declarativos en NoteSchema.** Cada propiedad puede declarar `calendar_role`: `occurrence_start_date`, `occurrence_end_date`, `occurrence_start_time`, `occurrence_end_time`, `planned_start`, `planned_end`, `deadline`, `target` o `status` (con `calendar_hidden_values`). El código lee roles, no tipos: no hay ramas por `task`/`event`. `scripts/validate_note_schema.py` comprueba solo lo técnico (rol conocido, único por tipo, compatible con `date` o `date-time`).
- **Producto.** Task: `status` (oculta `cancelled`), `target_date`, `deadline_at`, `planned_start_at`, `planned_end_at`. Event: `event_status` (oculta `cancelled`), `start_date`, `end_date`, `start_at`, `end_at`. El esquema de tests no cambia.
- **Migración compatible.** El esquema activo de cada workspace se copia una vez de la plantilla. `odyssey_core/schema_upgrade.py` añade los roles al cargar, solo donde la propiedad publicada sigue idéntica a la plantilla (id, tipo, requerido, restricciones). Pasa por `validate_publish_compatibility` de Forge, no toca tipos `managed_by`, es idempotente y se escribe de forma atómica. No reindexa: los roles no cambian valores ni filtros.
- **Proyección** `CalendarQueryService.schedule(start_date, day_count∈{1,3,7}, timezone)`:
  - los instantes (Core exige offset al escribir) se muestran en la zona del runtime (`TZ`, en Android la del dispositivo);
  - un evento que cruza la medianoche aparece en cada día cubierto, sin inventar hora de fin;
  - el plazo con hora es un elemento horario y el plazo solo con fecha, de todo el día;
  - el objetivo no se repite si coincide con el día del plazo o de la planificación;
  - un valor ilegible se omite en lugar de romper la vista.
- **API.** Operación `schedule` en `/calendar` (runtime, servidor y edge con validación acotada: fecha ISO, `day_count` ∈ {1,3,7}). Respuesta `calendar_schedule`; el elemento SELF lleva `identity_role: "self"` como el resto de vistas.
- **UI.** La vista por rangos (1/3/7 días) pide la agenda junto a los resúmenes mensuales y lista «Todo el día» y luego las franjas horarias (con etiqueta de rol). Si la agenda falla, el rango de Calendar Days sigue usable. En columnas estrechas la hora se apila sobre el nombre.

**Evidencia.**
- Core + runtime: 1638 passed, 39 skipped, 2 xfailed.
- Web JS: 192/192.
- Estáticos y rutas públicas: 52.
- E2E sintético sin proveedor:
  - entorno: runtime y edge reales sobre una bóveda nueva de Tasks y Events, esquema de producto, y esquema de workspace publicado sin roles (versión `09829091`);
  - la migración aplicó los 10 roles;
  - en `/api/calendar`, los cancelados no aparecen, una llamada guardada en UTC sale a las 00:30 del día siguiente en Europe/Paris y `day_count=5` se rechaza;
  - Chromium headless (1365×900 y 390×844) muestra la agenda sin desbordamiento;
  - después se borró todo el entorno.

**Límites.** No hay recurrencias ni recordatorios. Los facts con anclaje temporal siguen en la vista de Calendar Days, no en la agenda. Las vistas «tareas pendientes/vencidas» de `TaskQueryService` no se han recuperado aún: hoy Atlas las responde por lectura.

### Despliegue en DEV (19/12/2026)

- Rama `deploy/calendar-agenda-20261219` en `4eff3857` y `scripts/odyssey-dev deploy`. n8n DEV se detuvo después (`restart=no`; volumen conservado).
- Estado: runtime `healthy`; commit desplegado = commit del checkout; `public_route_provenance=MATCH`; la URL pública responde 302 a Cloudflare Access. `workflow_source_provenance=DRIFT` y n8n `unhealthy` son esperados con n8n parado.
- Migración: el esquema activo del workspace DEV recibió las 10 anotaciones `calendar_role` y sigue siendo JSON válido. Se contaron las anotaciones sin leer contenido. No se consultó la agenda con datos DEV: solo comprobaciones no mutantes de salud y procedencia.
- Regresión en el checkout desplegado: 1690 passed, 39 skipped, 2 xfailed (Core, runtime, estáticos y operador DEV), más 192/192 de JS.
- **Rollback:**
  1. `git switch deploy/single-agent-support-20261219` (`52b7af1d`) en el checkout DEV, `scripts/odyssey-dev deploy` y `docker stop odyssey-dev-n8n`.
  2. Restaurar el esquema previo desde `/data/odyssey-dev/runtime/rollback-calendar-agenda-20261219/note-schema.json.pre-agenda` (sha256 `95f2a497af7a33f4…`) sobre el archivo activo de `state/schemas/<workspace>/`, con el runtime parado.

  Si no se restaura, el código anterior ignora las claves extra porque son compatibles.

## 2. Motor temporal compartido (`odyssey_core/temporal_engine.py`)

Determinista y sin IA; lo usan la agenda y los recordatorios.

- Frecuencias `daily`, `weekly`, `monthly` y `yearly`, con `interval`, `until` (inclusivo), `count` y `exceptions`. `count` se cuenta antes de quitar excepciones (como RFC 5545).
- `weekdays` (`mo`…`su`) con semanal; `ordinal` ±1…±5 junto con `weekdays` da la n-ésima (o, en negativo, desde el final) aparición en el mes. Ejemplo: `-1` + `fr` es el último viernes.
- `month_day` literal: un día que el mes no tiene **se omite**; el 29/02 anual solo cae en bisiestos (defecto estándar). `month_day: -1` es la regla distinta «último día del mes».
- Una regla incoherente (frecuencia desconocida, `ordinal` sin `weekdays`, `ordinal` con `month_day`) lanza `RecurrenceError`. No interpreta lenguaje: la IA rellena los campos y aclara la ambigüedad relevante.
- La hora local de cada ocurrencia se conserva y el offset se recalcula con `zoneinfo` (horario de verano).
- Los offsets de aviso son duraciones ISO 8601 con signo (`-PT15M`, `-P1DT2H`, `-P1M`, `PT0S`), según RFC 5545:
  - años, meses, semanas y días son nominales y mueven la fecha local (un mes que no tiene el día se acota a su último día: un mes antes del 31/03 es el 28/02, o el 29/02 en bisiesto);
  - horas, minutos y segundos son exactos.

## 3. Events recurrentes y vista Tasks

**Esquema.** Event y Task tienen:
- 9 propiedades opcionales y filtrables con roles `recurrence_*`: `frequency`, `interval`, `weekdays`, `ordinal`, `month_day`, `month`, `until`, `count` y `exceptions`;
- `time_zone` (zona IANA de la serie).

Task añade `completed_occurrences` (fechas base de las ocurrencias completadas). Todo se añade al espacio de trabajo con la migración aditiva de §1 (`schema_upgrade.py`), que no reescribe las descripciones de propiedades ya publicadas.

**Serie de una nota (`odyssey_core/note_series.py`).** Una nota es una serie:
- todas sus fechas con rol temporal se mueven los mismos días por ocurrencia;
- la base es la primera presente de inicio, inicio planificado, plazo u objetivo;
- con `time_zone`, cada ocurrencia conserva la hora local de esa zona al ver la agenda desde otra (09:00 en Madrid son las 03:00 en Nueva York); sin ella, la zona del usuario.

**Tasks recurrentes.** Una sola nota, con estado por ocurrencia:
- completar una añade su fecha a `completed_occurrences`, y la serie sigue abierta y su `status` no cambia;
- un `status` cerrado cierra la serie entera.

**Agenda.** Expande las ocurrencias en la ventana pedida, sin crear notas por ocurrencia, y las marca con ↻. Una regla ilegible deja ver solo la primera ocurrencia.

**Vista Tasks (Cronos).** Operación `actionable`: abiertas según `calendar_open_values` del esquema, y vencidas cuando el plazo ya pasó (un plazo solo-fecha vence a partir del día siguiente). Orden: plazo, objetivo, inicio planificado; las Tasks sin fecha, al final.

Una Task recurrente aparece así:
- cada ocurrencia sin completar de los últimos 31 días, como vencida;
- la siguiente ocurrencia abierta.

«Completar esta» edita `completed_occurrences` con la edición de metadatos de Hades, protegida por revisión y hash. La agenda marca con ✓ las ocurrencias completadas.

## 4. Recordatorios (`odyssey_core/reminders.py`, `odyssey_core/reminder_notes.py`, `odyssey_runtime/reminders.py`)

### 4.0 Reforma 24/12: recordatorios como notas (implementada en `feat/reminder-notes-20261224`, sin desplegar)

Decisión del usuario del 24/12; sustituye a la del 19/12 («no son notas» y «Hades sin recordatorios»).

- **Fuente de verdad: Markdown.** Tipo gestionado `reminder` (`managed_by: reminders`) en `config/note-schema.json`, con notas en `reminders/<id>.md`. Propiedades:
  - `reminder_status`, `reminder_timezone`, `remind_at` o `anchor_note`/`anchor_property`/`anchor_time`, `reminder_offsets` y `recurrence_*` (las de Event);
  - `about`: las notas enlazadas.

  `created_by`/`updated_by` conservan humano y app (`agent:<id>` para un agente personal), así que cada agente sigue reconociendo solo sus recordatorios.
- **SQLite solo operativo.** `reminders.sqlite3` guarda los disparos (`reminder_fires`: entregado, descartado, pospuesto). La clave de disparo no cambia, porque se mantiene el id.
- **Sin escrituras genéricas.** Al ser un tipo gestionado, el planificador no lo crea ni lo edita como nota ordinaria, Hades no edita sus propiedades gestionadas y Forge no lo modifica. Solo la app Reminders (API, acción `REMINDER` del planificador y agentes según su permiso) lo escribe.
- **Historial e índices.** Fuera de una petición Core, cada escritura es un registro Git y un refresco de índice. Dentro de una petición planificada se une al registro de la propia petición: no abre un segundo bloqueo, añade la nota a las afectadas y la muestra como tarjeta en el hilo.
- **UI.**
  - Tarjeta «Recordatorio · creado/actualizado» en el hilo.
  - En Hades, el recordatorio aparece entre los backlinks de las notas en `about`.
  - Cronos sigue siendo la lista y gestión central, con la misma API.
- **Activación:** `ODYSSEY_REMINDER_NOTES=1` y el tipo en el esquema activo. La actualización del esquema publicado añade el tipo gestionado entero, una vez. Sin el interruptor sigue el almacén SQLite actual.
- **Migración** (`scripts/reminder_notes_migration.py`), con el runtime detenido y autorización:
  - `plan`: solo lectura;
  - `apply`: mismos ids, autor y fechas; con diario; idempotente; nunca sobrescribe una nota distinta (`conflict`); deja intactas las filas antiguas;
  - `undo`: exporta todas las notas, incluidas las creadas después, a la tabla antigua y las retira con soft delete; después se apaga el interruptor.

  Previsualización del único recordatorio de DEV, sobre una copia en lectura: 1 `to_create`; tras `apply`, 1 `already_migrated`. DEV no se modificó.
- **Caso «mi madre» (DEV 24/12).** Antes: la referencia quedó `ambiguous` sin candidatos y el aviso solo se enlazó a SELF. Causa: la identidad solo se buscó por similitud, y la nota con `relationship_to_user=madre` no estaba en el top‑10/20. Después (926bd435): los candidatos semánticos traen sus valores filtrables registrados; el modelo ve el vocabulario y consulta `properties` por SQL. Resultado: 9 de 9 enlazados, frente a 2 de 6, y sin falsos enlaces. Revisión de Edgar del 24/12: ver §6.
- **Caso «Rita» (DEV 24/12 17:35–17:47, «Recuérdame hablar con Rita hoy a las 17:40»): diagnóstico, sin corregir.**
  - Búsqueda: correcta. La semántica puso a Margarita Carrero en 8.º lugar. El SQL `LIKE '%rita%'` sobre nombre y alias encontró a la única candidata (sus alias están vacíos) y a una nota que solo la menciona. `read_notes` no aportó ningún alias.
  - Decisión: prudente. El modelo dejó la referencia `ambiguous` con `candidate_ids` = [Margarita].
  - Fallo real, en Core: un recordatorio solo admite enlaces existentes o SELF (`odyssey_runtime/single_agent/agent.py`). La candidata se perdió sin aviso, porque el recordatorio no conserva referencias pendientes, a diferencia de los facts (TRACS).
  - Propuesta genérica (decisión pendiente de Edgar), sin reglas de diminutivos ni validadores:
    - el recordatorio conserva la referencia pendiente con sus candidatos;
    - la persona la confirma desde la nota;
    - opcionalmente, esa confirmación explícita guarda «Rita» como alias.
  - Regresión: `tests/regression/cases/reminder-short-name-identity.json`, con cinco casos: una candidata, dos candidatas, nota ordinaria, alias conocido y ninguna candidata.
  - Reproducción live del 24/12, autorizada por Edgar: 17 ejecuciones, 0,026 USD, misma versión del planificador que DEV `d4c73dd9`. Evidencia en `~/.local/state/odyssey/bealive-20261224` y en el WD.
    - Recordatorio con una candidata: 5/5 `ambiguous` con Margarita y recordatorio sin enlace. Es sistemático.
    - Nota ordinaria («Hoy he hablado con Rita…»): 3/3 con la misma decisión, y el fact conserva «Rita» como `pending_reference` con la candidata.
    - Alias registrado: 3/3 enlazado. Sin candidata: 3/3 sin enlace falso. Dos Margarita: 3/3 con ambas candidatas.
  - Conclusión: la decisión de identidad es coherente con el contrato («la similitud sola no es identidad»; solo los alias conocidos cuentan). La pérdida está en el contrato del recordatorio: `link_refs: existing or self references`, comprobado por Core en `agent.py`. El modelo lo cumple.
- **UX 24/12 tarde (`502905cd`, sin desplegar).** En Hades, Recordatorio aparece como un tipo más, con icono, contador, filtros y desplegable. Los días de calendario siguen ocultos.
  - La nota se abre con la estructura normal: propiedades legibles (cuándo, avisos, estado y recurrencia en una sola fila), enlaces y backlinks. Añade los controles de Recordatorios: próximo aviso, Editar y Cancelar.
  - La edición sigue pasando solo por la app. Core rechaza `APP_MANAGED_PROPERTY` en el editor genérico.
- **Forja de Hefesto como sección propia (24/12, sin desplegar).** Tiene botón propio (yunque) entre Iris y Olimpo y cabecera «Forja de Hefesto».
  - Medallón de la cabecera: provisionalmente, el avatar-medallón aprobado de Hefesto. Edgar no ha aprobado todavía una moneda dorada propia.
  - El catálogo de tipos, las definiciones y las acciones (nuevo tipo, editar tipo o propiedad, «Describe lo que necesitas», «Probar y mejorar con Hefesto») pasan de los diálogos de Hades a la sección. El editor existente de la Forja se abre igual y, al volver, regresa a la sección.
  - Hades pierde «+ tipo» e «i». El nombre de un tipo solo despliega o pliega sus notas.

### 4.1 Modelo operativo (vigente; con la reforma solo cambia el almacén)

- **Almacén.** SQLite `state/reminders.sqlite3` (WAL), por espacio de trabajo. El backup restic lo incluye automáticamente, porque detecta las SQLite por contenido.
- **Campos.**
  - `text`;
  - `timezone` IANA;
  - un ancla: absoluta (`at` con offset) o de nota (`note_id` + propiedad temporal, y `time` si la propiedad es solo fecha);
  - uno o varios `offsets`;
  - `recurrence`: con ancla absoluta, repite esa fecha. Con ancla de nota, repite la fecha de la propiedad; es el caso del cumpleaños anual sobre `birth_date`, que solo guarda fechas completas. Sin `recurrence`, un ancla de nota recurrente sigue la serie de la nota y salta las ocurrencias completadas. Un 29/02 anual solo avisa en bisiestos;
  - `links` a notas cualesquiera;
  - `revision` (concurrencia optimista).
- **Reprogramación.** El ancla de nota se resuelve en cada consulta, así que cambiar la fecha de la nota mueve los avisos sin tocar el recordatorio. Una nota solo-fecha sin hora explícita no avisa: no se inventa la hora.
- **Estado de entrega.** Va por disparo (`ancla UTC|offset`): entregado, descartado o pospuesto hasta una hora. Está separado del conocimiento y no crea revisiones ni facts. Se ignoran los disparos anteriores a la creación o con más de 7 días.
- **API** `/reminders`: `list`, `create`, `update`, `cancel`, `fires` y `mark`. Pasa por la ruta pública del edge con validación técnica de forma y tamaño.
- **UI.**
  - Gestión centralizada solo en la vista Tasks (Cronos) y por el agente conversacional. Las fichas de Hades no muestran panel ni formulario de recordatorios, ni siquiera vacíos (decisión del usuario del 19/12); los enlaces y anclas a notas y propiedades siguen en el modelo y la API, y Cronos conserva el ancla de nota al editar.
  - Avisador en la app abierta: consulta periódica, con Hecho / Posponer 10 min / Descartar. Muestra la notificación del navegador solo si el permiso ya estaba concedido.

## 5. Herramientas del agente único

- Nueva herramienta de solo lectura `read_reminders`.
- `submit_plan` admite la operación de unidad `REMINDER` y filas `reminders` (`create`/`update`/`cancel`). Cada fila lleva `at` o `anchor_ref`+`anchor_property`(+`anchor_time`), `offsets`, `recurrence_json`, `link_refs` y una `confirmation` redactada por el agente.
- **Comprobaciones solo técnicas:** formatos ISO, regla legible, referencias existentes o SELF, propiedad de ancla de tipo fecha y `reminder_id` existente.
- **Ejecución.** El planificador la convierte en `ReminderAction`, que Core ejecuta en orden con un ejecutor inyectado y una clave estable por petición y acción. Repetir la cola no duplica ni reaplica nada.
- **Lo que no hace la acción:** no es trabajo pendiente ni cambia el modo del hilo de notas. La frase del agente se muestra solo cuando Core confirma que aplicó el cambio.
- **Prompt.** `single-agent.txt` añade la operación y el contrato `reminders`; las secciones validadas no se tocan.
- **Cobertura:**
  - tests con proveedor falso;
  - batería con modelo real sobre datos sintéticos (19/12), en [RESULTS](../experiments/results/temporal-reminders-20261219/RESULTS.md): 13 de 14 casos correctos, entre ellos cumpleaños anual con `-P1M`, último viernes, una ocurrencia completada y una serie con zona propia. Un cumpleaños parcial (solo fact) da un recordatorio absoluto anual, sin inventar año.

## 6. Límites y decisiones abiertas

- **Revisión de identidades (Edgar, 24/12).** Edgar quiere que la IA entienda NoteSchema y el valor de las propiedades filtrables, sepa consultar sus valores existentes y elija libremente las herramientas, sin estrategia impuesta. Evidencia sintética con el runner real (casos `reminder-relational-identity` e `identity-structured-properties`):
  - en las 9 ejecuciones con 926bd435, el éxito llegó por SQL sobre `properties`, y la nota correcta nunca estuvo en el top‑k semántico, así que no depende del ranking;
  - sin el enriquecimiento ni cambios de prompt: 2 de 6;
  - con una frase ligera y descriptiva en ATLAS («puedes inspeccionar los valores existentes, p. ej. con SELECT DISTINCT») pero sin enriquecimiento: 2 de 3;
  - con ambos: 3 de 3;
  - en referencias de otros tipos (autor de un libro, proyecto `in_progress`), en ambigüedad y en no coincidencia, todas las variantes evitaron enlaces falsos; con dos proyectos, unas aclararon y otras guardaron el aviso con candidatos.

  **Decisión de Edgar (24/12):** se conserva 926bd435 (las propiedades filtrables van en los candidatos) sin imponer estrategia ni cambiar el prompt.

  Métricas, a partir de las trazas ya guardadas y sin llamadas nuevas (medias por ejecución; la entrada está casi toda en caché):

  | Variante | Casos | n | Rondas | Tokens de entrada (sin caché) | Salida | Latencia | Herramientas |
  |---|---|---|---|---|---|---|---|
  | Sin cambio | madre | 5 | 4,0 | 79 381 (1 845) | 1 794 | 15,3 s | 3,0 |
  | 926bd435 | madre | 9 | 3,8 | 74 744 (1 733) | 1 636 | 12,8 s | 2,6 |
  | Sin cambio | otros tipos | 6 | 3,2 | 61 581 (998) | 1 580 | 12,6 s | 3,0 |
  | 926bd435 | otros tipos | 8 | 3,2 | 64 040 (1 484) | 1 805 | 14,1 s | 2,9 |

  En el caso de la madre, el cambio reduce rondas, tokens y latencia. En los demás tipos añade unos 500 tokens sin caché por ejecución, que corresponden a los valores mostrados; las muestras son pequeñas.

- **Completar sin nombrar la tarea** («ya he regado las plantas esta semana»): el agente guarda un fact en lugar de completar la ocurrencia. Es una cuestión general de reconocer una Task existente; no se añaden reglas por frase.
- **Descripciones ya publicadas:** la migración no las actualiza (por ejemplo, la de `recurrence_frequency` de Event en un espacio existente).
- **Editar una ocurrencia:** cancelarla añade la fecha a `recurrence_exceptions`. Mover solo una, o dividir la serie, queda fuera.
- **Avisos con la app cerrada.** Estudio del 24/12; no se ha implementado nada ni se promete la entrega.
  - **Web Push (PWA).** Service worker + Push API + VAPID. El servidor envía el aviso cifrado (RFC 8291) al servicio push del navegador: FCM en Chrome/Android, Mozilla o APNs en iOS. El servicio ve metadatos, no el texto.
    - En iOS/iPadOS ≥ 16.4 solo funciona en una web app añadida a la pantalla de inicio en modo `standalone`; el permiso exige un gesto del usuario; no admite push silencioso.
    - La CSP actual ya permite `worker-src 'self'` y el manifiesto es `standalone` con scope `/api/`.
    - Cloudflare Access no bloquea la recepción, pero sí puede rechazar las acciones desde la notificación si la sesión caducó. Por eso el texto debe ir en el payload, y las acciones Hecho/Posponer pueden fallar y abrir la app.
    - Requiere tres cosas: un emisor periódico en el servidor (un temporizador de entrega, que debe autorizarse igual que un scheduler), almacenar las suscripciones por dispositivo y una salida HTTPS a los servicios push.
    - Entrega verificable: solo «aceptado por el servicio push» (HTTP 201) y, cuando el usuario actúa, el `mark`. La visualización no se confirma de forma fiable.
    - Coste en la Pi: mínimo, una consulta por minuto y un POST por aviso.
  - **Android nativo.** `AlarmManager` exacto, más `POST_NOTIFICATIONS` y la reprogramación tras reinicio o cambio de hora.
    - Desde Android 14, `SCHEDULE_EXACT_ALARM` está denegado por defecto. `USE_EXACT_ALARM` se concede al instalar, pero solo es legítimo para apps de calendario o alarma y las tiendas lo auditan; sin permiso hay que degradar a alarmas inexactas.
    - Ventaja: funciona sin red y sin servidor.
    - Coste: una app que hay que construir, firmar y mantener, con sincronización de recordatorios. No existe hoy en el repo (no construir APK sin aprobación).
  - **Decisión de Edgar (24/12):** Web Push es el complemento para el modo servidor/PWA. El futuro modo Android local usará notificación nativa sobre el mismo modelo Reminder.
  - **Implementado, inactivo** (`odyssey_runtime/web_push.py`, `web_push_crypto.py`, `odyssey_web/push-sw.js`):
    - **Consentimiento:** «Activar en este dispositivo» en Cronos. El permiso se pide dentro del gesto; luego `push_key`, registro del service worker (scope `/api/`), `subscribe` con `userVisibleOnly` y `push_subscribe`. «Desactivar» da de baja en el navegador y en el servidor.
    - **Suscripciones:** `state/push.sqlite3`, por actor, como máximo 10 por actor. Un endpoint no puede pasar a otra cuenta. Solo se aceptan servicios push conocidos por https (FCM, Mozilla, Apple, Windows), así que el servidor nunca hace peticiones a una URL arbitraria. El usuario solo ve id, etiqueta y fecha.
    - **Emisor acotado:** un hilo cada 60 s, como máximo 50 envíos por pasada.
      - Cada disparo vencido se envía una sola vez por dispositivo y solo al propietario; el recordatorio de un agente es de su persona.
      - La deduplicación usa (suscripción, recordatorio, clave de disparo + instante): sobrevive a reinicios, y un disparo pospuesto se vuelve a avisar.
      - Los disparos con más de 1 h no se envían; TTL 3600 s.
      - 404/410 retiran la suscripción, igual que una `expirationTime` vencida. 429/5xx/red: hasta 3 intentos. Otros 4xx: fallo sin reintento.
      - Un 201 se registra como «aceptado», no como «visto»: el disparo sigue pendiente en la app hasta que se marca.
    - **Cifrado y VAPID:** RFC 8291 (aes128gcm), verificado con el vector del apéndice A, y VAPID ES256 (RFC 8292).
      - La clave privada se lee de `ODYSSEY_VAPID_PRIVATE_KEY_FILE` (PEM, se rechaza si el grupo u otros pueden leerla), fuera del repositorio. El contacto va en `ODYSSEY_VAPID_SUBJECT`.
      - Los logs solo llevan recuentos y códigos HTTP; nunca texto, endpoints ni claves.
    - **Service worker:** muestra el aviso con el mismo `tag` que el avisador de la app abierta (una notificación por disparo). Las acciones Hecho/Posponer llaman a `mark`; si la sesión de Access caducó, abre la app. No almacena nada.
    - **Interruptor:** `ODYSSEY_WEB_PUSH=1`, apagado por defecto. Sin él no se arranca nada y las operaciones `push_*` responden «no habilitado».
  - **Pendiente de autorización antes de activar en DEV:**
    1. Dependencia `cryptography` en el venv del runtime. Hoy solo está la de Debian (`python3-cryptography` 43) en el sistema.
    2. Generar la clave VAPID en el estado de DEV (0600) y fijar el contacto.
    3. Ruta pública `GET /api/push-sw.js` en el inventario, el workflow estático y el túnel.
    4. Salida HTTPS de la Pi a los servicios push.
    5. Prueba real en un dispositivo Android y en una PWA de iOS. La entrega no se puede garantizar.
  - **Activado en DEV el 25/12/26** (commit `77516da6`, autorización de Edgar). La rama `feat/web-push-dev-20261225` está integrada en `dev`. Ningún dispositivo suscrito y recepción real aún sin comprobar: queda pendiente la prueba de Edgar en Android con la app cerrada.
    - **Correcciones encontradas en la revisión:**
      - El validador n8n de Recordatorios no aceptaba las operaciones `push_*` que sí acepta el edge. Ya las acepta, y la prueba de paridad cubre ahora Recordatorios.
      - El service worker no estaba en el inventario de rutas (`GET /api/push-sw.js`), en el workflow estático ni en la huella de assets del deploy.
      - Dependencia fijada en `requirements-webpush.txt` (`cryptography` 51.0.1, con rueda aarch64).
    - **Pruebas offline añadidas:**
      - un recordatorio de un agente personal llega solo a los dispositivos de su persona;
      - un disparo marcado «Hecho» antes de la pasada no se envía, y el siguiente sí;
      - la clave VAPID se rechaza si el grupo u otros pueden leerla;
      - el JWT VAPID lleva `aud` = origen del servicio push, `exp` ≤ 24 h y firma ES256 verificable;
      - el interruptor apagado no arranca nada ni crea `push.sqlite3`, y una configuración inválida no arranca;
      - el cuerpo enviado solo es descifrable por el dispositivo (RFC 8291, descifrado independiente);
      - un endpoint manipulado nunca se contacta;
      - el service worker, ejecutado en un sandbox: una notificación por disparo con el `tag` de la app, «Hecho» y «Posponer» llaman a `mark`, y una sesión caducada abre la app;
      - el edge sirve el worker sin caché larga y sin reescribirlo.
    - **Activación propuesta**, cada paso con confirmación de Edgar:
      1. instalar `requirements-webpush.txt` en el venv de DEV;
      2. generar la clave fuera del repositorio y del estado (`~/.config/odyssey/secrets/odyssey-dev-vapid.pem`, 0600, sin mostrarla), con contacto `https://odyssey-dev.ragdehl.com`;
      3. desplegar la rama con las tres variables en la unidad;
      4. añadir `/api/push-sw.js` al túnel DEV con `odyssey_dev_public_routes.py update --authorized-dev-change` (PROD y Access sin cambios).
    - **Rollback:**
      - redesplegar `0a504932`, cuya unidad no lleva las variables;
      - reconciliar el túnel desde ese checkout.

      `push.sqlite3` y la clave se conservan (no se borran sin permiso). Las suscripciones del navegador quedan sin uso; «Desactivar» en Cronos las retira.
- **Alarmas Android:** no implementadas. Requieren:
  - `USE_EXACT_ALARM` (apps de calendario) o `SCHEDULE_EXACT_ALARM`, declarando solo uno;
  - `POST_NOTIFICATIONS`;
  - reprogramación en `BOOT_COMPLETED`/`TIME_SET`/`TIMEZONE_CHANGED`.

  Se verificarán en dispositivo, nunca simuladas.

Fuentes Android: [alarmas exactas denegadas por defecto](https://developer.android.com/about/versions/14/changes/schedule-exact-alarms), [programar alarmas](https://developer.android.com/develop/background-work/services/alarms), [política de permisos de Play](https://support.google.com/googleplay/android-developer/answer/16558241).

### Referencias pendientes en recordatorios (24/12/2026, aprobado por Edgar)
- Una referencia `ambiguous` en `link_refs` ya no se rechaza: Core la guarda en `pending_links` (mención + candidatas), nunca como enlace ni alias.
- En una nota Recordatorio se guarda como una línea marcador `<!-- odyssey:reminder-refs … -->` en su propio cuerpo; Hades la oculta como los demás marcadores. No cambia NoteSchema ni crea backlinks a candidatas.
- En el panel del recordatorio el usuario elige «Es <candidata>» (pasa a `links`) o «Ninguna de estas» (se descarta); no se guarda ningún alias.
