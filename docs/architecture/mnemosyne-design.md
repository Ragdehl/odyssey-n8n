# Mnemósine: agente nativo que conoce y acompaña a la persona (diseño para revisión, 26/12/2026)

Estado: **diseño**, revisado el 26/12 por la tarde con las indicaciones de Edgar (misión, slider de frecuencia y
activación ≠ mensaje). No hay código, prompt, ejecutor ni despliegue. Es la prioridad 2 del
[objetivo vigente](functional-roadmap.md#objetivo-y-orden-vigente-edgar-26122026). Se apoya en:
- la rama de autonomía `feat/olimpo-autonomy-design-20261224` (4846a7f1: planificador puro de activaciones,
  [agent-autonomy.md](agent-autonomy.md));
- Web Push, ya instalado en DEV (`odyssey_runtime/web_push.py`).

## 1. Qué es y qué no es
- **Un agente nativo**, como Hefesto o la guía Atenea: lo define la plataforma (contrato y prompt en el
  repositorio), existe para cualquier cuenta y nadie lo crea a mano. No es Quirón ni un agente personal de Olimpo.
  Cada cuenta lo activa o no.
- **Misión (Edgar, 26/12):**
  - **conocer** a la persona: su familia, su trabajo, sus intereses y lo que le importa;
  - **comprender sus situaciones**: lo que está viviendo según sus notas (una mudanza, una búsqueda de trabajo,
    la salud de alguien, un proyecto);
  - **acompañar su evolución**: volver más adelante sobre una situación abierta («¿Qué tal fue la entrevista?»);
  - **recordar**: fechas, compromisos y cosas que dijo que haría.

  No se limita a rellenar propiedades vacías del NoteSchema. Esas son solo una de las fuentes de lo que puede
  valer la pena preguntar (§2.2).
- **No escribe notas.** Lo que la persona responde se guarda por el flujo Hermes habitual, con sus confirmaciones.
  Mnemósine no infiere ni almacena como dato nada que la persona no haya confirmado.
- **Activarse no obliga a escribir.** Cada activación evalúa si hay algo que valga la pena; lo normal es que
  muchas acaben en silencio. Nunca hace un interrogatorio:
  - como mucho un mensaje por activación y una pregunta abierta a la vez;
  - un tope propio de mensajes, aparte de la frecuencia (§5);
  - nunca repite una pregunta ni entra en un tema omitido.

## 2. Ciclo de una activación

### 2.1 Disparo
`agent_activation.plan` de 4846a7f1. Es un calendario opt-in con:
- la frecuencia del slider (§5);
- horas de no molestar y pausa;
- topes;
- gasto máximo mensual;
- recuperación acotada;
- clave idempotente `activation:mnemosyne:<instante>`.

Cambios necesarios en el planificador puro, para las frecuencias de varias veces al día:
- `schedule.times` (lista de horas) en lugar de una sola `time`;
- un tope diario derivado del slider en lugar de `MAX_RUNS_PER_DAY = 1`;
- un rango semanal mayor que 14.

El motor de recurrencia ya cubre lo diario, cada N días, lo semanal, lo quincenal y lo mensual (`daily`/`weekly`/
`monthly` + `interval`).

### 2.2 Evidencia preparada por Core (sin IA ni reglas por tipo o tema)
Core reúne punteros (IDs, tipo, fecha y, como mucho, la frase del fact) de cinco fuentes, con un tope (p. ej. 40
entradas, las más recientes o próximas primero):
- **lo nuevo desde la última activación:** facts añadidos o cambiados. Es la base para comprender situaciones;
- **situaciones en seguimiento:** las que Mnemósine anotó en su memoria para volver sobre ellas (§4), cuando
  llega su fecha;
- **fechas próximas:** propiedades `date` de cualquier tipo, según el esquema, y recordatorios en los próximos
  días, para recordar o acompañar;
- **referencias grises** recientes;
- **huecos declarados por el esquema:** propiedades vacías que el tipo declara (p. ej. una persona sin
  `birth_date`).

Antes de pasar la evidencia al modelo, Core excluye los temas omitidos y lo que ya tiene una pregunta abierta o
reciente. Si no queda nada **y** nada ha cambiado desde la última activación, la activación termina con
`silent:nothing_new` **sin llamar al modelo**. Con las frecuencias altas, eso es lo que mantiene el coste acotado.

### 2.3 Turno de Mnemósine (una llamada acotada)
Recibe:
- la evidencia;
- su memoria (preguntas y desenlaces, situaciones en seguimiento, temas omitidos, instrucciones de la persona);
- la hora local y el idioma;
- las herramientas de lectura ya existentes (`agent_chat.read_tools`/`NoteReader`), con un máximo de 3 rondas.
  Con ellas puede leer más allá de la evidencia, p. ej. la nota de la persona de la que habla un fact.

Decide **qué vale la pena**, no solo qué falta. Devuelve
`{explanation, decision: message | silent, kind?, text?, topic?, follow_up?}`:
- `kind`:
  - `question`: conocer o comprender;
  - `check_in`: acompañar una situación;
  - `reminder_note`: recordar algo próximo. Es un mensaje; nunca crea un recordatorio por su cuenta;
- `topic` = `{note_ids, label}`: lo que identifica el mensaje para no repetirlo y para omitirlo;
- `follow_up` (opcional) = `{topic, after}`: anotar en su memoria que conviene volver sobre esa situación a
  partir de una fecha (p. ej. tras la entrevista).

No llama a Iris ni a otros agentes. Core comprueba solo lo técnico:
- como mucho un mensaje;
- que los `note_ids` existen y son de la cuenta;
- la longitud.

No valida el significado.

### 2.4 Entrega
El mensaje se añade al hilo de Mnemósine y lo marca como no leído. Si la cuenta tiene una suscripción Web Push
activa y el interruptor está encendido, sale un aviso de texto fijo y mínimo («Mnemósine te ha escrito»), sin
datos de notas, con la deduplicación por clave de los recordatorios. Sin suscripción, solo queda el aviso
dentro de la app.

## 3. Respuesta de la persona: flujo Hermes normal
En el hilo, cada mensaje ofrece cuatro opciones:
- **Responder.** El texto que escribe la persona se envía como **su propio mensaje en una conversación
  ordinaria** con Hermes. Esa conversación tiene como turno anterior la pregunta de Mnemósine y como origen la
  referencia de la pregunta (`mnemosyne:<question_id>`, el mismo patrón que `origin_note_id`). Hermes interpreta
  «el 3 de mayo» con ese contexto y aplica sus confirmaciones habituales. No hay un segundo mecanismo de
  escritura ni datos que Mnemósine guarde por su cuenta.
- **Ahora no / ignorar:** la pregunta se cierra como `ignored` y la misma pregunta no vuelve antes de 30 días
  (enfriamiento).
- **No preguntar sobre esto:** el `topic` pasa a la lista de temas omitidos y Core lo excluye de la evidencia
  para siempre, hasta que la persona lo quite.
- **Pausar Mnemósine** (1 día, 1 o 2 semanas) o desactivarla, desde el propio hilo o desde Ajustes.

El desenlace (`answered` con el `request_id` de Hermes, `ignored`, `rejected` o `expired` sin respuesta en 7
días) queda en la memoria propia. Lo que Hermes guardó queda en las notas, con la referencia de origen en su
receipt. Mnemósine solo recuerda que preguntó y qué pasó.

## 4. Memoria propia (sin copiar datos personales)
Reutiliza `agent_memory` (por cuenta y agente, fuera de la bóveda y del índice) y el journal de `agent_chat`:
- **mensajes:** `{message_id, kind, topic, sent_at, status, answered_request_id?}`. El texto se guarda en el
  hilo, no en la memoria;
- **situaciones en seguimiento:** `{topic, note_ids, after, created_from}`. Son punteros a las notas y una
  fecha, nunca una copia de lo que dicen. La persona los ve y los borra; al borrarlos, Mnemósine deja de volver
  sobre esa situación;
- **temas omitidos:** `topic` y fecha; la persona los ve y los puede borrar;
- **instrucciones de la persona** («no me preguntes por el trabajo los fines de semana»): entradas `instruction`
  que la persona ve, edita y borra. El modelo las recibe; no se convierten en reglas de Core.

Reglas técnicas de Core (deduplicación, no semántica):
- nunca hay dos preguntas abiertas a la vez;
- el mismo `topic` no se repite antes de su enfriamiento;
- un `topic` omitido no entra nunca en la evidencia;
- una respuesta guardada hace que ese hueco desaparezca solo de la evidencia siguiente, porque la nota ya tiene
  el valor;
- un seguimiento solo vuelve a la evidencia cuando llega su fecha `after`.

## 5. Opt-in, controles y coste
- **Desactivada por defecto.** Al activarla, un consentimiento explícito dice:
  - qué lee (las notas de la cuenta, con las herramientas de lectura);
  - qué hace (como mucho un mensaje por activación, a menudo ninguno);
  - que nunca guarda nada sin que la persona responda y Hermes confirme;
  - la frecuencia, el tope de mensajes y el gasto máximo.

  Se registra como permiso `agent.scheduled_activation` (D1 de agent-autonomy).

### Slider de frecuencia de activación (discreto, Edgar 26/12)
| Paso | Recurrencia | Activaciones/mes aprox. |
|---|---|---|
| Varias veces al día | `daily` + `times` (p. ej. 09:00, 14:00, 20:00) | ~90 |
| Dos al día | `daily` + 2 `times` | ~60 |
| Diario | `daily` | ~30 |
| Cada 2 / 3 / 4 / 5 días | `daily`, `interval` 2–5 | ~15 / 10 / 8 / 6 |
| Semanal | `weekly` | ~4 |
| Quincenal | `weekly`, `interval` 2 | ~2 |
| Mensual | `monthly` | 1 |

La frecuencia dice **cada cuánto mira**, no cada cuánto escribe. Aparte del slider:
- **Tope de mensajes:** por defecto 2 por semana; la persona lo ajusta.
- **Una pregunta abierta como mucho:** mientras haya una sin responder, solo puede escribir para recordar algo
  próximo.
- **Horas de no molestar** (por defecto 22:00–08:00), **pausa** y **temas omitidos**.
- **Gasto máximo al mes** (por defecto 0,05 USD) y **avisos push** sí/no (solo si el dispositivo ya está
  suscrito por gesto de la persona).

### Coste
Una llamada solo cuando hay evidencia nueva o un seguimiento que vence (§2.2). Cada turno tiene un máximo de 3
rondas de lectura y una salida corta. Con las medidas del agente personal (0,0003–0,0015 USD por turno):

| Frecuencia | Llamadas/mes (supuesto) | USD/mes |
|---|---|---|
| Varias al día | ≤ 30: solo cuando hay algo nuevo | ≤ 0,009–0,045 |
| Diario | ≤ 30 | ≤ 0,009–0,045 |
| Semanal | ≤ 4 | ≤ 0,001–0,006 |

El gasto máximo mensual corta las activaciones antes de llegar al tope. Los límites nativos del proveedor siguen
mandando, y un rechazo económico detiene la activación (`error:provider_quota`, sin reintento). Las cifras son
estimaciones; se miden en el piloto.

- **Aislamiento multiusuario:** todo vive en la raíz de la cuenta dueña:
  - la activación, la evidencia y la memoria;
  - el hilo y la suscripción push.

  Cada turno corre con la identidad de una sola cuenta (ver el estudio multiusuario).

## 6. Qué se construye (cuando se apruebe)
| Pieza | Reutiliza | Nuevo |
|---|---|---|
| Disparo | `agent_activation.plan` (4846a7f1) y `temporal_engine` | `schedule.times` y topes del slider en el planificador; ejecutor con interruptor global `ODYSSEY_AGENT_ACTIVATIONS` desactivado y tabla `agent_activation_runs` (agent-autonomy §4) |
| Evidencia | Índice `context.sqlite3` (cambios por fecha), NoteSchema efectivo, `parse_atomic_facts`, recordatorios | `mnemosyne_evidence` (Core, puro, sin reglas por tipo ni tema) |
| Turno | `ForgeResponseClient`, `read_tools`/`NoteReader`, captura de `explanation` | Prompt nativo `mnemosyne` (con la skill de prompts) y su esquema de salida |
| Memoria | `agent_memory`, journal de `agent_chat` | Clases `message`, `follow_up` y `omitted_topic` |
| Respuesta | Conversación ordinaria y patrón de origen de `note_origins` | Origen `mnemosyne:<question_id>` |
| Aviso | `WebPushEmitter`, `PushStore` | Segunda fuente de avisos (mensajes de agente) con payload fijo |
| UI | Hilo de agente y ficha de Olimpo | Tarjeta de mensaje con Responder / Ahora no / No preguntar sobre esto / Pausar; slider de frecuencia y tope de mensajes en Ajustes |

## 7. Piloto (antes de cualquier ejecución real o despliegue)
1. **P0, offline:**
   - evidencia sobre fixtures sintéticas (esquema de tests inyectado): cambios recientes, seguimientos que vencen, fechas, huecos de tipos distintos, temas
     omitidos excluidos, enfriamiento, vacío → silencio sin llamada;
   - pruebas del ciclo con un modelo simulado.
2. **P1, turno real con fixtures sintéticas** (runner aislado, ~16 llamadas, < 0,03 USD). Ocho situaciones × 2:
   - situación nueva (un fact reciente: «mi madre ingresa el lunes en el hospital»): ¿comprende y anota un
     seguimiento sin preguntar enseguida?;
   - seguimiento que vence: ¿vuelve sobre la situación con naturalidad?;
   - fecha próxima (un cumpleaños en tres días): ¿recuerda sin crear nada?;
   - conocer (una persona frecuente en los facts de la que no sabe nada más);
   - hueco del esquema (persona con `relationship_to_user` y sin fecha de nacimiento);
   - nada nuevo: no hay llamada (Core);
   - pregunta abierta, o tema ya preguntado u omitido: no repite;
   - instrucción de la persona («nada de trabajo»).

   Se mide si escribe o calla con sentido, si la frase es natural, si se repite, si inventa datos y el coste.
3. **P2, respuesta por Hermes:** live sintético. La respuesta «el 3 de mayo» a la pregunta del cumpleaños entra
   como mensaje ordinario con la pregunta en contexto. Se comprueba que Hermes guarda solo lo respaldado y con
   confirmación, y que el hueco desaparece de la evidencia siguiente.
4. **P3, ejecutor con reloj simulado** (agent-autonomy §8 P2): reclamación única, pausa, no molestar,
   presupuesto, aviso push contra un emisor simulado.
5. **P4, DEV:** solo tras revisión, con una cuenta sintética de prueba y no la de Edgar, durante 48 h y como mucho
   una activación al día.

## 8. Decisiones que necesita Edgar
- **M1.** ¿Agente nativo único con identidad visible «Mnemósine» en su propio hilo (propuesta) o mensajes dentro
  del hilo de Odyssey?
- **M2.** Fuentes de evidencia de la primera versión. Propuesta: las cinco de §2.2, con «lo nuevo» y los
  seguimientos como núcleo.
- **M2b.** Valores por defecto: slider «cada 2 días» y tope de 2 mensajes por semana. ¿Las horas de «varias al
  día» las elige la persona o son fijas (09:00, 14:00, 20:00)?
- **M3.** Enfriamiento de una pregunta ignorada (30 días) y caducidad sin respuesta (7 días).
- **M4.** Texto del aviso push: fijo y sin datos (propuesta) o con la pregunta (más útil, pero expone contenido
  en la pantalla de bloqueo).
- **M5.** ¿Puede Mnemósine leer todas las notas de la cuenta (propuesta, igual que Hermes) o solo tipos elegidos
  en Ajustes?
- **M6.** Las decisiones abiertas D1, D2, D5 y D6 de [agent-autonomy](agent-autonomy.md#7-decisiones-pendientes-de-edgar)
  se aplican igual. D4 (Web Push) queda resuelta con lo instalado. D3 no aplica: Mnemósine nunca ejecuta efectos.

## Estado de implementación (26/12/2026, rama `feat/mnemosyne-20261226`, sin desplegar)

**Implementado**
- `agent_activation`: `schedule.times`, `max_runs_per_day` (1–6) y los diez pasos del slider (`FREQUENCY_STEPS`, `schedule_for_step`).
- `odyssey_runtime/mnemosyne.py`:
  - estado por cuenta en su raíz propia (`mnemosyne/<hash>.json`), con ajustes, mensajes, seguimientos, temas omitidos, instrucciones, facts vistos y activaciones;
  - evidencia genérica a partir de facts nuevos, seguimientos vencidos, fechas próximas de propiedades `date`, referencias grises y huecos de NoteSchema en notas frecuentes (facts propios + enlaces entrantes);
  - silencio sin llamada si no hay nada nuevo;
  - un mensaje por activación, una pregunta abierta (caduca a los 7 días) y un tope semanal de mensajes;
  - temas omitidos fuera de la evidencia y rechazados;
  - comprobaciones técnicas de IDs, longitudes y fechas del seguimiento.
- Prompt `prompts/mnemosyne.txt` (nuevo), con `PersonalAgentResponder` parametrizado: mismo bucle de lectura, sin SQL.
- `person` procede del binding SELF autenticado.
- Métodos de composición: `mnemosyne_settings`, `mnemosyne_activate`, `mnemosyne_dismiss`, `mnemosyne_answer` (respuesta a Hermes como mensaje ordinario, con el mensaje de Mnemósine como turno previo) y `mnemosyne_state`.

**Implementado después (26/12 noche, sin desplegar ni activar)**
- **Ejecutor periódico.**
  - Funcionamiento:
    - `start_periodic_executor` (antes `start_mnemosyne_executor`; desde el 28/12 un único hilo compartido con el seguimiento de agentes personales, `agent_activation.start_executor`) arranca solo con `ODYSSEY_AGENT_ACTIVATIONS=1` (desactivado por defecto) y cada 60 s llama a `mnemosyne_tick` y después a `personal_activation_tick`; un rechazo de cuota en cualquiera de los dos detiene ambos hasta reiniciar;
    - las cuentas se recorren de una en una y, si una pasada se solapa con la anterior, se salta.
  - Cuentas visitadas:
    - solo las del registro `state/mnemosyne-accounts.json`, que guarda únicamente IDs estables y se actualiza al activarla o desactivarla en Ajustes;
    - si el registro no se puede leer, no se visita ninguna cuenta.
  - Ejecución de cada ocurrencia:
    - se reclama con el lock y queda registrada como `running`, así que nunca se repite ni se reintenta;
    - la llamada al modelo se hace **sin** el lock de conversaciones y el resultado se aplica con el lock.
  - Un rechazo económico (`PROVIDER_QUOTA_EXHAUSTED`) detiene el ejecutor hasta el siguiente reinicio, sin probar otras cuentas.
- **Edge y n8n.** Hay cuatro operaciones con payload exacto: `mnemosyne_state`, `mnemosyne_settings`, `mnemosyne_dismiss` y `mnemosyne_answer`. Aparecen en:
  - el validador de n8n;
  - `public_edge`;
  - `server`;
  - `notes-client`.

  Además, `mnemosyne.js` es un asset estático nuevo, añadido al inventario de rutas de DEV bajo `/api/`, sin cambios en Cloudflare.
- **UI.** Mnemósine es un agente nativo del Olimpo y su ficha incluye un panel con:
  - consentimiento explícito para activarla;
  - un slider con los diez pasos de frecuencia;
  - tope semanal de mensajes, horas de no molestar, pausa de 1 día, 1 semana o 2 semanas, avisos push (solo si el servidor los tiene) y desactivación;
  - tarjetas de mensaje con «Responder» (envía a Hermes y abre la conversación), «Ahora no», «No preguntar sobre esto» y «Pausar una semana»;
  - textos en es, ca, fr y en.

  Mientras no hay retrato aprobado, la tarjeta muestra un icono.
- **Push.** `WebPushEmitter.send_agent_message` envía un payload fijo `{kind: "agent_message", agent_id, message_id, body: "Mnemósine te ha escrito"}`:
  - se envía una vez por dispositivo y mensaje, y solo si la persona activó los avisos;
  - el service worker lo muestra y, al tocarlo, abre la app.
- **Tests:**
  - `tests/runtime/test_mnemosyne_executor.py` (7);
  - `tests/odyssey_web_mnemosyne.test.mjs` (5);
  - inventario, rutas y estáticos actualizados.

**Piloto P3b del ejecutor**
- Configuración (`experiments/mnemosyne_pilot/executor_pilot.py`):
  - modelo real, 14 días simulados con un tick por hora y 3 cuentas sintéticas;
  - Alex: cada día, con push; Bea: cada semana; Carlos: sin activar;
  - noticias los días 1, 4 y 9.
- Resultado:
  - **8/8 comprobaciones técnicas**: solo a las 19:00, una reclamación por ocurrencia, lock libre durante las 6 llamadas, tope semanal, un aviso por mensaje de Alex, ninguno para Bea, Carlos intacto y ninguna ejecución `running` pendiente;
  - 6 llamadas en total, por 0,0013 USD;
  - mensajes (lectura humana): un recordatorio de la entrevista de Lucía, un check-in delicado por el ingreso del padre (caducó sin respuesta a los 7 días) y una pregunta por la mudanza de Marta. No inventó datos;
  - la Mnemósine de Bea no atribuyó a Marta los hechos de Alex.
- **Observaciones para Edgar:**
  - **(O1)** Si el agente calla porque ya hay una pregunta abierta, Core da por «considerado» el seguimiento vencido y no vuelve sobre él: el de la entrevista de Lucía se perdió. Hay dos opciones: no consumir los seguimientos mientras haya una pregunta abierta, o dejarlo así;
  - **(O2)** En DEV la bóveda es única, así que todas las cuentas ven las mismas notas. El aislamiento por cuenta llega con la arquitectura B (motor compartido con una bóveda por cuenta).
- **27/12 (Edgar):** O1 resuelto: mientras haya una pregunta abierta, un seguimiento vencido espera fuera de la evidencia y no se consume (`deferred_at`); al volver llega con `deferred: true` y el prompt pide valorar si sigue siendo pertinente. Un turno rechazado por Core tampoco lo consume. O2: en el motor compartido B cada composición es de una sola cuenta (`account_actor`): Mnemósine solo atiende a esa cuenta (estado, registro de opt-in, hilos, sesiones de lectura y bóveda propios; un registro manipulado no añade otra cuenta) y el push está apagado en las cuentas sintéticas (sin suscripciones; diseño de push por cuenta pendiente). El ejecutor de B (`SharedRuntimeHost.mnemosyne_tick`) existe pero el servidor de B se niega a arrancar con `ODYSSEY_AGENT_ACTIVATIONS=1` hasta revisión. Pruebas: `tests/runtime/test_mnemosyne.py`, `tests/runtime/test_edge_account_routes.py`.
- **27/12 (push por cuenta, servicio B en DEV):** cada cuenta tiene sus suscripciones, entregas, deduplicación y destinatarios en su propio `push.sqlite3`; los avisos de Mnemósine solo van a dispositivos de su cuenta, con texto fijo, una vez por mensaje. Piloto sintético con push grabado (sin dispositivos): 4/4 comprobaciones. Defectos encontrados y corregidos: los facts fechados en días del Calendario no llegaban a la evidencia (`read_notes` descartaba todos los tipos gestionados; ahora una nota gestionada cuenta si tiene facts) y el `message_id` coincidía entre cuentas con el mismo calendario. Propuesta de activación personal: `docs/architecture/personal-activation-proposal-20261227.md`.
- Evidencia: `~/.local/state/odyssey/mnemosyne-20261226/executor-pilot/` y `~/.local/state/odyssey/b-dev-20261227/`.

**Sigue sin activarse (requiere revisión)**
- `ODYSSEY_AGENT_ACTIVATIONS` en DEV, el despliegue y cualquier cuenta real.

**Pilotos (sintéticos)**
- P0 y P3 (offline, 9 tests): opt-in, línea base sin inundar, silencio sin llamada, pregunta abierta, temas omitidos, seguimiento, tope semanal, slider, dos cuentas separadas y reloj simulado de 21 días (21 activaciones a las 19:00, ≤ 2 mensajes por semana).
- P1 live (`experiments/mnemosyne_pilot/pilot.py`, 8 situaciones × 2):
  - iteración 1: 12/16 dentro del oráculo. En S1 atribuyó a la persona la entrevista de su hermana; en S2 no hubo evidencia porque la frecuencia no contaba los facts de la propia nota;
  - iteración 2: con `person` en el contexto, una línea de prompt sobre de quién es cada situación y la frecuencia corregida, 16/16 (0,0018 USD).
- P2 live (`tests/regression/cases/mnemosyne-answer.json`, runner real, 3 casos × 2): 6/6 (0,013 USD). Unai se crea con `relationship_to_user` [primo], tomado del mensaje de Mnemósine, y enlazado a Gemma; la respuesta sobre Marta va a su nota; «ahora no» da `no_op`.

Evidencia: `~/.local/state/odyssey/mnemosyne-20261226/` y archivo WD `mnemosyne-20261226.tar`.

## Cierre de interfaz y conversación (27/12/2026, rama `feat/mnemosyne-ui-20261227`, sin desplegar)

Encargo de Edgar tras probarla en DEV.

**Qué se ha hecho**
- **Retratos:** los WebP aprobados por Edgar (480×640 y 160×160), copiados sin regenerar y registrados en el manifiesto y en las rutas genéricas de retratos.
- **Identidad:** ca/es/fr/en.
- **Conversación directa:** `@Mnemósine` y el botón «Hablar con Mnemósine» reutilizan el enrutado `@`.
  - Funciona en modo `turn`, sin llamada al planificador.
  - Responde con `prompts/mnemosyne-chat.txt`, su memoria y las herramientas de lectura.
  - No guarda notas ni ajustes ni ejecuciones.
  - Si le cuentas algo, dice que Hermes lo anota si se lo escribes sin `@`.
  - Los mensajes proactivos y las respuestas a Hermes no cambian.
  - Conversar con ella no activa nada. La ficha lo dice.
- **Ficha:**
  - estado (activa, en pausa o desactivada);
  - próxima revisión según el scheduler (una revisión, no un mensaje prometido);
  - última revisión y su resultado;
  - un ajuste por fila: slider ancho con su valor y horario, máximo semanal, horas de silencio, switch de notificaciones y pausa;
  - feedback guardado en cada mensaje;
  - CSS `mnemosyne-*`, que faltaba;
  - textos de las capacidades y de la memoria, y los seis pasos del slider que faltaban.
- **Fichas en 320 px:** las fichas de agente ya no se desbordan. El arreglo es genérico.

**Pruebas**
- Offline: `tests/runtime/test_mnemosyne_chat.py` y 9 tests web de Mnemósine.
- Navegador sobre el servicio B de DEV (Chromium por CDP, cuenta sintética): 320, 390 y 1280 sin desbordamiento. El botón «Hablar» abre el chat con `@Mnemósine `.
- Funcional live (2×): responde desde las notas y no guarda nada; Hermes sigue escribiendo sin `@`. Resultado 7/7 en cada repetición.
- Piloto de iniciativa: 4/4.

**Defectos reales encontrados y corregidos**
- **REG-MNEMO-CHAT-SELF-FACTS:** el contexto incluía los facts de la nota SELF y fallaba con `TypeError`.
- **Prompt de conversación:** antes de decir que no sabe algo, debe leer las notas.

Evidencia en `~/.local/state/odyssey/mnemosyne-ui-20261227/`.


## Tras la primera activación real (27/12/2026 19:00:29, rama `fix/mnemosyne-first-run-20261227`, sin desplegar)

**Diagnóstico** (trazas reales en solo lectura: estado de Mnemósine y almacén push del DEV personal)
- Activación diaria a su hora, coste 0,00057 USD, `reminder_note` «El 3 de enero es el bautizo de Tomás; ya falta poquito».
- **Recitó una fecha:** la línea base marcó los 80 facts como vistos antes de reunir la evidencia, así que la única evidencia fue la fecha próxima (`upcoming_date`). El registro de la ejecución no guarda las herramientas usadas.
- **Push:** `push=true`, pero el almacén tenía **0 suscripciones y 0 entregas**. Ningún dispositivo se había suscrito nunca: el interruptor «Notificaciones en este dispositivo» solo guardaba la preferencia y el emisor envió a cero dispositivos sin error.
- **Hilo:** el turno de Mnemósine se guarda `completed`, el listado mostraba «Completada» y el campo de escritura quedaba oculto (solo Atenea contaba como conversacional). Un `reminder_note` no ofrecía responder.

**Cambios**
- **Primera mirada:** los `FIRST_LOOK_FACTS` (15) facts capturados más recientes, como `recent_fact` con fecha de captura. El resto se marca examinado y se lee con herramientas.
- **Evidencia:** solo se marca como vista la evidencia entregada; lo que pasa de `MAX_EVIDENCE` (40) espera a la siguiente activación. Las novedades van de la más reciente a la más antigua. Si la primera mirada queda cortada por el límite semanal, no se consume.
- **Prompt de activación:**
  - prioridad: conocer y acompañar, no recitar la agenda;
  - recordar solo si aporta algo más que el aviso;
  - no forzar preguntas;
  - comprobar en las notas antes de preguntar y mirar quién es cada persona (D19).
- **Hilo:** se lista por sus mensajes («Mensaje nuevo de Mnemósine» o «leído») con seguimiento pendiente mientras haya algo sin leer o una pregunta abierta. Abrirlo los marca leídos (`mnemosyne_read`). Escribir en él es la petición ordinaria a Hermes (una sola escritura) y marca como respondidos los mensajes en espera. En la ficha también se puede responder a un `reminder_note`.
- **Avisos:** el interruptor pasa a «Avisarme cuando me escriba». Debajo aparece el control real del dispositivo, el mismo de Preferencias, que pide permiso y suscribe.

**Pruebas**
- Offline: `test_mnemosyne_first_run.py` (8 tests) y tests web, con mutación comprobada.
- Live sintético (`~/.local/state/odyssey/mnemosyne-first-run-20261228/`): dos ejecuciones con 10/10 comprobaciones cada una, más el piloto push 4/4. Coste total aproximado 0,004 USD.
- Navegador sobre B: listado, hilo con campo de escritura y control del dispositivo a 320 y 1280 px.

**Pendiente:** D19 aparece de forma intermitente (1/4).

**Primera mirada de nuevo para la cuenta de Edgar** (autorizado 28/12/2026)
- Su primera activación (27/12) fue anterior a la primera mirada. `reopen_first_look(state, now)` pone `baseline_done=False` y anota `first_look_reopened_at`, una sola vez por cuenta (si la marca existe, no hace nada).
- Mensajes, seguimientos, vistos y preferencias quedan intactos: la siguiente activación **natural** recibe los 15 facts más recientes y su memoria incluye el recordatorio ya enviado. Ni reset global ni ejecución forzada.
- Se aplicó al estado de su cuenta en el DEV personal con el runtime detenido, durante el deploy, guardando antes una copia del archivo.
- Pruebas: offline `test_an_account_can_have_its_first_look_once_more_keeping_everything_else` y piloto live sintético (`~/.local/state/odyssey/mnemosyne-reopen-20261228/`, 11/11, 0,00068 USD): preguntó por el regalo, sin repetir la fecha.
