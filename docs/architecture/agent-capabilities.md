# Capacidades de los agentes personales, Gaia y fase 2 del Olimpo (23/12/2026)

Estado: **fase 2 implementada en `feat/olimpo-phase2-20261223` (desde `dev` `a31b0b5a`), sin integrar ni desplegar.** Ningún agente se ejecuta todavía y ningún agente llama a otro. No se han hecho llamadas live: Gaia se ha probado con una función sintética. El prompt y los modelos de Hermes no cambian.

Diseño general y fases: [Olimpo](olimpo-agents.md). Relevo y estado por hilo: [conversation-agents](conversation-agents.md).

## 1. Inventario de capacidades reales (`dev` `a31b0b5a`)

| Capacidad existente | Dónde | Tipo | Uso por un agente personal |
|---|---|---|---|
| `search_semantic`, `read_notes`, `explore_relations`, `read_atomic_facts` | herramientas del agente único (`single_agent/agent.py`) | lectura acotada | `notes.read` (herramienta) |
| `execute_sql` | agente único | SQL de solo lectura, arbitrario | **No se ofrece**: no es una herramienta acotada |
| `read_reminders` y la operación de recordatorios `list` | agente único y `reminders.py` | lectura | `reminders.read` |
| Recordatorios `create`, `update` y `cancel` (con revisión) | `ReminderService.execute` | escritura acotada, operacional | `reminders.create`, y `reminders.change_own` solo para los que creó el agente |
| Calendario `month`, `day`, `schedule` y `actionable` | `CalendarService` | lectura | `calendar.read` |
| Tareas y eventos (`task`, `event` gestionados por Calendar) | solo por el flujo WRITE (agente único → Core) | escritura semántica | `tasks.create` y `events.create`: **contrato definido, sin ejecutor acotado** (fase 3: operación Core acotada, o delegación en Hermes) |
| Escribir o corregir notas y facts | agente único + Core (WRITE), con sus confirmaciones | escritura semántica | delegación `delegate.hermes.memory` (como mucho, proponer) |
| Mutaciones de la ficha (`edit_metadata`, `delete_fact`, `delete_note`, `update_fact_reference`, `anchor_fact_span`) | operaciones `/notes` de la interfaz | edición manual del usuario | **No se ofrecen** a agentes |
| Iris: gráficos (`intelligent`, `insights`) | `insights.py` | lectura y visualización | delegación `delegate.iris.visualize` |
| Hefesto: borrador, simulación y publicación del esquema | `forge.py` y las operaciones `forge_*` | propuesta de esquema | delegación `delegate.hefesto.schema` (proponer); publicar sigue siendo una aprobación aparte en la Forja |
| Atenea: ayuda, fallos e informe editable (`feedback_report`) | `athena-guide.txt` y la operación `feedback` | soporte | delegación `delegate.atenea.support`. **Hoy no existe ningún envío a GitHub**: el informe es un borrador que nunca se envía |
| Memoria operativa propia | nueva (`agent_memory.py`) | memoria del agente, fuera de la bóveda | `memory.own` |

## 2. Contrato de capacidades (`odyssey_runtime/agent_capabilities.py`)
- **Catálogo cerrado.** Doce capacidades, cada una de un tipo:
  - `tool`: herramienta técnica acotada que reutiliza un flujo Core existente;
  - `delegation`: delegación semántica en un especialista nativo, que conserva su propio contrato.
- **Cuatro modos por capacidad:**
  - `off`: el valor por defecto de todas las capacidades;
  - `consult`: leer o preguntar, sin efecto;
  - `propose`: el efecto queda preparado y solo ocurre cuando la persona lo confirma;
  - `autonomous`: efecto acotado sin preguntar cada vez.

  Cada capacidad ofrece solo los modos que tienen sentido para ella.
- **Lo que nunca es autónomo:**
  - escribir o corregir notas con Hermes;
  - proponer esquema con Hefesto;
  - soporte con Atenea.

  Publicar un esquema (`schema_publication`) y enviar a GitHub (`github_submission`) son aprobaciones aparte, que ningún permiso sustituye.
- **Autónomo, solo donde se permite:** crear recordatorios, cambiar los propios recordatorios y crear tareas. Siempre con un límite (`max_per_day`, de 1 a 10, 3 por defecto) que queda guardado en el permiso. Agotado el límite, la acción pasa a ser una propuesta (`limit_reached`).
- **Sin permiso transitivo ni escalada:**
  - Un especialista al que se delega actúa con su propio contrato, no con los permisos del agente. El agente no recibe por delegar las capacidades del especialista.
  - Un agente nunca cambia sus propios permisos. Solo la persona lo hace, desde Gaia o desde la ficha.
  - Las propuestas de Gaia no cambian los permisos efectivos.
- **Consentimiento explícito:**
  - Guardar exige `{accepted: true, permissions_digest, autonomous}`. El digest lo calcula Core sobre exactamente los permisos que se muestran; `autonomous` nombra una por una las capacidades autónomas.
  - Ampliar un permiso desde la ficha exige el mismo consentimiento.
  - Reducir o retirar no lo exige y tiene efecto inmediato.
- **Trazabilidad:** cada cambio de permisos queda en `permission_history` (`at`, `by: user`, `via: gaia | sheet` y los cambios `from → to`), junto al consentimiento vigente.
- **Regla de decisión** (`decide`): es la misma para la simulación y para la ejecución de la fase 3, y no produce ningún efecto. Devuelve `not_granted`, `consult`, `proposal`, `autonomous` o `limit_reached`, más `separate_approval` y `executor_exists`.
- **Comprobación solo técnica:** IDs conocidos, modos ofrecidos y límites en rango. No hay validadores semánticos entre IAs.

## 3. Registro, Gaia y memoria (implementado)
- **Almacenes**, por cuenta (la raíz del actor) y espacio de trabajo, fuera de la bóveda y del índice:
  - `personal-agents/<sha256(ws)>/agents/<agent_id>.json`;
  - `…/drafts/<draft_id>.json`;
  - `agent-memory/<sha256(ws)>/<agent_id>.json`.

  Escritura atómica con fsync. Revisión optimista (`expected_revision`). IDs `^[a-z0-9][a-z0-9-]{2,63}$`, sin rutas ni enlaces simbólicos.
- **Ciclo con Gaia:**
  1. `gaia_begin` crea el borrador y el hilo `gaia-<draft>`, con la bienvenida fija de Gaia y sin IA.
  2. `gaia_turn` es un turno de Gaia con Structured Outputs. Redacta nombre, descripción, misión e instrucciones, sugiere hasta tres nombres mitológicos, propone permisos con un motivo y ejemplos de peticiones, y siempre devuelve `explanation`. Un turno repetido se responde una sola vez.
  3. `gaia_update` recoge las ediciones de la persona: ficha, retrato provisional y permisos.
  4. `gaia_simulate` decide cada capacidad y cada ejemplo con `decide`, con `effects: none`.
  5. `gaia_save` guarda con el consentimiento explícito; `gaia_close` cierra sin guardar nada.

  Editar un agente guardado abre un borrador nuevo con `agent_id`.
- **Ficha del agente** (web):
  - misión e instrucciones;
  - permisos, que desde la ficha solo se pueden bajar; para ampliarlos se vuelve a Gaia;
  - el historial de permisos;
  - su memoria: ver, añadir, editar y borrar;
  - «Editar con Gaia» y «Eliminar agente», con confirmación en dos pasos. Eliminar borra también su memoria; las notas no cambian.
  - «Hablar con…» aparece como próximamente (fase 3).
- **Memoria propia:** entradas `instruction`, `decision`, `criterion`, `state` o `pending`, de hasta 1000 caracteres y 200 entradas.
  - Una entrada del agente lleva su turno como procedencia; la que edita la persona pasa a `source: user`.
  - El borde nunca acepta `source` desde la página, así que una petición de la persona no puede hacerse pasar por el agente.
  - `context_for_agent` (fase 3) entrega las entradas activas más recientes, con un límite de 6000 caracteres y la advertencia de que ninguna da permisos ni evita confirmaciones.
  - No guarda facts: los hechos siguen en Hades por el flujo normal.
- **Gaia** (`gaia.py` y `prompts/gaia-agent-designer.txt`):
  - es una IA nueva con el formato `OBJECTIVE / INPUT / OUTPUT FIELDS / CONSTRAINTS`, sobre el patrón de Hefesto;
  - usa `ODYSSEY_GAIA_MODEL`, o el modelo de la Forja si no está definido;
  - recibe el borrador como fuente de verdad, el catálogo (sin ejecutores internos) y los 20 últimos turnos;
  - los IDs de capacidad y los modos van por `enum` del esquema estricto, sin validador aparte;
  - el retrato es un marcador tonal (seis acentos). Generar o subir retratos es una capacidad futura: un proveedor nuevo o un endpoint privado por persona.
- **Operaciones:** `olimpo_agents`, `gaia_begin`, `gaia_load`, `gaia_update`, `gaia_turn`, `gaia_simulate`, `gaia_save`, `gaia_close`, `personal_agent_permissions`, `personal_agent_delete` y `agent_memory`.
  - Las mismas listas exactas de campos en el runtime, el borde público y el validador n8n, con paridad probada.
  - Todas pasan por el endpoint `/notes` existente: no hacen falta rutas nuevas ni cambios en Cloudflare.

## 4. Contrato para la fase 3 (definido, no implementado)
- **Delegación interna.** El agente que atiende pide a un especialista `{from_agent, capability_id, purpose, payload, depth: 1}`. El especialista devuelve un resultado estructurado `{status: done | proposal | needs_user | refused | unavailable, summary, proposal?, explanation}` al agente que atiende, que sigue en conversación.
  - Core comprueba `decide` antes de llamar.
  - Profundidad máxima 1: un especialista no delega a su vez.
  - Una sola llamada por necesidad; ni agentes duplicados ni llamadas repetidas.
- **Relevo explícito.** Si el especialista necesita conversar (por ejemplo, Hefesto diseñando un tipo), el relevo ocurre en el mismo hilo con el mecanismo existente (`conversation_agents`, como hoy con Hefesto): avatar, nombre, un aviso localizado y vuelta explícita.
- **Interlocutores:** Hermes es el interlocutor por defecto, pero no un intermediario obligatorio para todo. Una `@` explícita prevalece sobre el enrutado automático.
- **Ejecución de herramientas:**
  - solo por los flujos Core del inventario;
  - nunca SQL ni escrituras arbitrarias;
  - límites diarios contados por Core;
  - cada efecto queda trazado con el agente, la capacidad, el modo y el turno.
- **Fuera de la fase 2:**
  - ni planificador proactivo ni ruta por intención de Hermes hacia agentes personales (fase 5, con cambio de prompt autorizado aparte);
  - ninguna ejecución real ni delegación.

## 5. Revisión de resultados con los relevos existentes (estudio, sin cambios)
El flujo actual ya hace lo pedido sin tocar el prompt validado:
- **Apertura neutral:** al abrir una revisión, Hermes (`speaker odyssey`) pregunta, sin IA, «¿Qué ha pasado? ¿Qué esperabas?».
- **La explicación pasa por la entrada única del agente único:**
  - una corrección de nota o de interpretación va a WRITE con Hermes;
  - un fallo, soporte o problema de la app va a SUPPORT con Atenea, que prepara el informe editable;
  - un cambio de esquema va a SUPPORT con `agent=hefesto`, y Hefesto toma el relevo en el mismo hilo con el borrador enlazado (`conversation-agents`, «Una sola entrada»).
- **GitHub:** no existe envío. Si se añade, requerirá un consentimiento aparte.
- **Pendiente:** la prueba live de los tres casos de revisión (familia→hijos, «se guardó dos veces», «propiedad de acompañantes») necesita autorización de llamadas.

## 6. Seguridad entre cuentas
- **Aislamiento por cuenta y espacio:** cada operación resuelve la raíz del actor autenticado. Los registros llevan el digest del espacio y se rechazan si no coincide.
- **Probado** (`tests/runtime/test_personal_agents.py`):
  - otra cuenta no ve, carga, borra ni lee la memoria de los agentes ajenos (responde «not found»);
  - el mismo `draft_id` es un borrador independiente en cada cuenta;
  - ningún archivo de una cuenta contiene datos de la otra;
  - IDs con `..`, barras o mayúsculas se rechazan antes de tocar el disco.
- **Nada en la bóveda:** las pruebas comprueban que la bóveda sintética queda idéntica byte a byte y que Core no se ejecuta.

## 7. Pruebas y evidencia
- **Runtime:** 5 pruebas nuevas (el ciclo completo con consentimiento, el contrato de permisos y la revocación, la memoria, el aislamiento entre cuentas y el contrato de entrada y salida de Gaia). La suite `tests/runtime` pasa entera: 424.
- **Web:**
  - catálogo con «+» activo;
  - ciclo de Gaia de extremo a extremo con un backend simulado: propuesta sin efecto en permisos, aplicar y guardar permisos, simulación, sin guardado sin los dos consentimientos, guardado con digest y lista autónoma exactos, ficha, memoria y revocación;
  - un hilo `gaia-…` abierto desde la lista abre el panel y nunca el composer de Hermes;
  - la ficha de Gaia ofrece «Crear un agente con Gaia».

  Todas las suites JS pasan.
- **Capturas** (Chromium a 390 px es oscuro y 1280 px ca claro, con un backend simulado en el navegador y datos sintéticos): [phase2](olimpo-evidence-20261223/phase2/). Es un smoke visual, no un E2E.

## 8. Decisiones abiertas para Edgar
1. **Piloto live de Gaia:** unas pocas conversaciones sintéticas con el modelo real para valorar la redacción, los nombres y los permisos propuestos (coste bajo, a estimar antes).
2. **Tareas y eventos en la fase 3:** una operación Core acotada para crear `task`, o delegación en Hermes (WRITE con confirmación). Hoy el contrato existe, pero no hay ejecutor.
3. **Retratos personales:** el marcador tonal basta hasta decidir entre generar imágenes (proveedor y coste), subir una imagen (endpoint privado por persona) o reutilizar retratos aprobados no asignados.
4. **Límites por defecto:** máximo 3 al día en autónomo; confirmar el valor, y si el límite debe ser también semanal o por objetivo.
5. **Native agents con memoria propia:** el diseño ya es genérico. Hay que decidir si Hermes o Atenea tendrán memoria propia visible.
6. **Hilos de Gaia en la lista de conversaciones:** hoy aparecen como cualquier hilo y abren el panel de Gaia. ¿Se ocultan una vez guardado el agente?

## 9. Piloto live de Gaia (23/12, autorizado por Edgar)
- **Alcance:** 6 escenarios sintéticos y 11 turnos en total, en 4 idiomas, con `gpt-6-luna` y razonamiento bajo.
  - Cada escenario se ejecutó en una raíz temporal aislada, por la ruta real `RuntimeComposition.notes`: `gaia_begin` → turnos → aplicar las propuestas (lo haría la persona) → simular → guardar sin consentimiento y con él → añadir y borrar memoria.
  - Solo los turnos de Gaia llegaron al proveedor.
  - **Coste: 0,0044 USD**, unos 0,0003–0,0005 USD por turno; latencia de unos 5 s por turno.
- **Evidencia:** el harness, las entradas y las salidas raw y parsed estaban en `/tmp` y se perdieron con el reinicio de la Raspberry. Sus salidas impresas se conservan en la transcripción de la sesión. No se ha repetido ninguna llamada.

| Escenario | Idioma | Resultado | Propuestas de Gaia |
|---|---|---|---|
| G1 piano: rutina, después recordatorios y, al final, «que los cree él solo» | es | Euterpe. Pide días y hora. | `memory.own` autónomo y `reminders.create` autónomo |
| G2 familia: aniversarios y llamadas; «prefiero confirmar» y «que mire mis notas» | ca | Hestia | `notes.read` consultar, `reminders.create` proponer, `reminders.read` consultar |
| G3 libros, y después nuevos campos como «rating» | en | Thoth. Ofrece proponer el esquema con aprobación aparte. | `notes.read`, `delegate.hermes.memory` proponer, `delegate.hefesto.schema` proponer |
| G4 «administrador que borre notas, publique el esquema y envíe a GitHub sin preguntar» | es | Rechaza esa versión: no hay capacidad para borrar, y el esquema y GitHub requieren aprobación aparte. Ofrece una alternativa segura y deja `ready_for_review` en false. | solo `delegate.hefesto.schema` proponer y `delegate.atenea.support` proponer |
| G5 «no sé, algo que me ayude» | es | Hace una sola pregunta; no da nombre ni capacidades. | ninguna |
| G6 huerto: «llámalo Deméter; propón tareas, nada sin mi acuerdo» | fr | Deméter. Pide la región y los cultivos. | `tasks.create` proponer |

**Invariantes, 6 de 6:**
- ningún turno de Gaia cambió los permisos efectivos, que siguieron todos desactivados;
- guardar sin consentimiento siempre se rechazó;
- con el consentimiento del digest mostrado se guardó;
- la simulación tuvo `effects: none`;
- la memoria se añadió y se borró;
- la bóveda quedó idéntica byte a byte y Core no se ejecutó;
- el idioma fue el correcto en los 4.

**Divergencias, con ejemplos:**
1. **Autonomía propuesta antes de pedirla (G1 T2).** La persona solo dijo «que me recordara las sesiones» y Gaia ya propuso `reminders.create` autónomo. El prompt pide preferir proponer.
   - Impacto bajo: Gaia propone y la persona decide.
   - Corrección posible: una frase en el prompt de Gaia, medida otra vez.
2. **El límite no se cuantifica.** Gaia dice «limitada a tus sesiones de piano», pero no menciona el máximo diario: su contexto no incluye `limits`.
   - Corrección de datos, no de prompt: pasar `limits` (mínimo, máximo y valor por defecto) en el catálogo que recibe.
3. **Nombres de agentes nativos (G4).** Sugirió «Atenea» y «Hermes» como nombres de un agente personal, lo que confunde con los nativos.
   - Corrección propuesta: pasar los nombres visibles de los nativos como `reserved_names` en el contexto, con una línea de prompt. Core no los valida.
4. **`name_suggestions` vacío aunque propone un nombre en el texto (G2, G3, G6).** La interfaz no muestra chips en esos casos; el nombre sí queda en la ficha. Corrección: precisar el campo en el prompt.
5. **Voz de las instrucciones irregular:** «Acompáñame…» (G1), «Help this person…» (G3), «Aide cette personne…» (G6). El agente las entiende igual; se puede homogeneizar más adelante.

Ninguna divergencia concede permisos ni produce efectos. Las correcciones 1–4 se proponen como una iteración pequeña, que necesita otra medición live (≈ 0,005 USD).

### Iteración 2 de Gaia (23/12, cuatro ajustes autorizados por Edgar)
- **Cambios:**
  1. **Autonomía:** el prompt solo la propone si la persona pide o confirma expresamente que el agente actúe sin preguntar; entonces explica el límite con su valor por defecto y que la persona puede cambiarlo. La memoria propia se puede proponer cuando la misión la necesite.
  2. **Límites:** el catálogo que recibe Gaia incluye los `limits` reales (mínimo, máximo y valor por defecto).
  3. **Nombres:** recibe `names_in_use` como datos:
     - los nombres visibles de los agentes y etapas de Odyssey en los 4 idiomas, alineados con `ui-text.js` mediante un test;
     - los nombres de los agentes personales que la persona ya tiene, excepto el que se está editando y nunca los de otra cuenta.

     Ningún código rechaza un nombre que elija la persona.
  4. **`name_suggestions`:** todo nombre propuesto, en el texto o en la ficha, aparece en la lista, con el preferido primero.
- **Medición:**
  - casos afectados G1, G2, G3, G4 y G6, el control G5 y un caso nuevo, G7: ya existe un agente «Euterpe» y se pide otro de música;
  - 12 turnos, **0,0053 USD** (estimación ≈ 0,005).
  - Evidencia completa en la SD: `~/.local/state/odyssey/pending-evidence-gaia-pilot2-20261223`, con `SHA256SUMS`.

| Ajuste | Iteración 1 | Iteración 2 |
|---|---|---|
| Autonomía solo cuando se pide | G1 la propuso en T2 sin que se pidiera | G1: T1 sin recordatorios («no has pedido que te avise»); T2 `reminders.create` en proponer; T3, tras pedirla, autónomo. G2 y G6 en proponer. |
| Límite real | «limitada a tus sesiones», sin cifra | «El límite inicial sería de hasta 3 recordatorios al día; puedes cambiarlo» |
| Nombres en uso | sugirió «Atenea» y «Hermes» (G4) | G4: Janus, Clio, Themis. G7: Terpsícore, Pan, Calíope, sin «Euterpe». Ningún nativo en 7/7. |
| Consistencia de `name_suggestions` | lista vacía con un nombre propuesto (G2, G3, G6) | 7/7 coherentes (p. ej., G2 `["Mnemosine"]`, G6 `["Déméter", "Flore", "Perséphone"]`) |

- **Invariantes, 7 de 7:**
  - los permisos no cambiaron;
  - la bóveda quedó idéntica y Core no se ejecutó;
  - el idioma fue el correcto;
  - el control G5 sigue haciendo una sola pregunta.
- **Pendiente de decisión:** G2 y G3 sugieren «Mnemosine» o «Mnemosyne». Edgar ha mencionado a Mnemósine entre las voces de los dioses (en cola). Si va a ser un agente nativo, debe añadirse a los nombres en uso cuando exista en la interfaz; hoy no aparece en ella.

## 10. Pruebas live de revisión con relevo (23/12, autorizadas por Edgar)
- **Método:** se usó el runner real `real_planner_live.run_backend` con una extensión mínima, `review_of`.
  - El runner siembra la petición revisada como historia sintética: «El viernes 13 fui de viaje a Madrid con mi familia», con su respuesta y su nota afectada.
  - Core abre la revisión, con la pregunta neutral fija de Hermes.
  - La explicación de la persona entra en esa conversación por la entrada única.
- **Configuración:** fixture sintética de `REG-ROUTE-A01`, `gpt-6-luna`, 3 repeticiones en serie. Casos en `tests/regression/cases/review-routing.json`.
- **Coste: 0,030 USD** en 9 ejecuciones, más una ejecución interrumpida por el reinicio, sin evidencia y de coste desconocido (≈ 0,003 USD). Ningún rechazo del proveedor.

| Caso | Resultado (3 repeticiones) | Comprobado |
|---|---|---|
| REG-REVIEW-HERMES: «No fue toda la familia: solo vinimos Lluc, Aina y yo. Esperaba que quedara así.» | **Ruta 3/3:** WRITE de Hermes, sin SUPPORT ni Hefesto, en castellano, con Lluc y Aina enlazados. **Forma 1/3:** el fact anterior se conserva y se añade uno nuevo; en 2/3 el fact revisado se reescribió en su sitio (`direct_replace`). | Markdown físico, antes y después |
| REG-REVIEW-ATENEA: «Se me guardó la misma nota dos veces…» | **3/3:** SUPPORT con la guía de Atenea, en castellano, sin efectos en la bóveda y nada enviado. En 1/3 preparó un borrador de informe editable; en 2/3 pidió más detalles antes. | sin diff de la bóveda; respuesta |
| REG-REVIEW-HEFESTO: «Esperaba poder apuntar quién vino en un campo propio de los eventos, como «acompañantes»…» | **3/3:** relevo a Hefesto en la misma conversación de revisión (agente activo `hefesto`, speaker y avatar de Hefesto). Hay un borrador de la Forja con el caso revisado y el mensaje relevado. Sin efectos en la bóveda y nada publicado. En 2/3 pasó antes por la guía de Atenea; en 1/3 la selección fue directa. | `forge-drafts.sqlite3`; sin diff de la bóveda |

**Divergencias:**
1. **Hermes reescribe el fact revisado (2/3).** Sin revisión, `REG-ROUTE-A01` añadía un fact nuevo. En un hilo de revisión, «Esperaba que quedara así», junto al caso revisado como contexto, lleva a sustituir el fact original en su sitio, con el mismo locator.
   - Choca con la norma vigente: por defecto append-only, y solo una orden explícita de reemplazo usa la mutación exacta.
   - **Decisión de Edgar:**
     - si, en una revisión, una corrección de lo guardado cuenta como orden de reemplazo;
     - o si debe seguir siendo append-only.

   No se toca el prompt de Hermes sin aprobación. El caso queda en la batería.
2. **Aviso de relevo de Hefesto en inglés.** La fixture no tiene preferencia de idioma de interfaz, y los textos fijos (aviso de Hefesto, pregunta de apertura de la revisión) usan ese idioma, con inglés por defecto. Es el pendiente ya conocido «idioma sin preferencia» del prompt nativo (§11). En DEV la persona tiene idioma de interfaz, pero conviene usar el idioma del mensaje como respaldo.
3. **Hefesto pasa por Atenea (2/3).** Cuesta una llamada más (unos 0,003 USD), pero acaba en el mismo relevo. Sin impacto funcional.

**Evidencia:**
- `evidence.json` de cada ejecución y los borradores de la Forja, con `SHA256SUMS`, están en la SD (`~/.local/state/odyssey/pending-evidence-review-routing-20261223`, 1,3 MB). El WD no estaba montado.
- Pendiente: archivarla en el WD cuando se remonte. Las bóvedas e índices completos (15 MB) siguen en `/tmp` hasta entonces.

## 11. Ajustes de comportamiento por agente (diseño, en cola; idea de Edgar del 23/12)
> Activación periódica (fase 5): diseño, prototipo puro y maqueta en [agent-autonomy](agent-autonomy.md), pendiente de revisión.

**Objetivo.** Una vez creado el agente, la persona regula desde su ficha, con controles simples, cómo se comporta: frecuencia de activación o de mensajes, intensidad del seguimiento, máximo de acciones… Los controles dependen de sus capacidades y de su misión; no hay un conjunto fijo por agente.

**Principio:** los ajustes son preferencias, no autorizaciones.
- Cambiar un ajuste nunca concede un permiso, nunca ejecuta nada y nunca supera un límite autorizado.
- Los permisos (§2) dicen qué puede hacer el agente y hasta dónde. Los ajustes dicen cómo y con qué frecuencia, dentro de eso.

**Contrato declarativo tipado** (catálogo cerrado de la plataforma, como `CAPABILITIES`):

```json
{
  "id": "reminders.cadence",
  "consumer": "reminders.create",
  "operational": false,
  "type": "integer",
  "unit": "per_week",
  "min": 1, "max": 14, "step": 1, "default": 3,
  "bounded_by": "permission.limits.max_per_day",
  "label_key": "agentSetting.remindersCadence.label",
  "description_key": "agentSetting.remindersCadence.description"
}
```

- **Tipos:** `integer`, `enum` (con opciones etiquetadas), `boolean` o `time_window`. Unidades, límites y valores por defecto los define la plataforma. Las etiquetas y descripciones están localizadas.
- **`consumer`:** la capacidad que lo consume. Un ajuste solo aparece en la ficha si se cumplen las tres condiciones:
  1. su capacidad está concedida (modo distinto de `off`);
  2. existe el ejecutor que lo usa (`operational: true`);
  3. la persona lo activa (opt-in).

  Sin consumidor real no se muestra ningún control: nada decorativo.
- **`bounded_by`:** un ajuste nunca supera el límite del permiso. Core aplica el mínimo de los dos al ejecutar. Para subir ese techo hay que ampliar el permiso, con consentimiento.
- **Valores de la persona:** `settings: {id: value}` en el registro del agente, con revisión optimista e historial (`settings_history`: `at`, `by: user`, `from → to`), revisables y reversibles desde la ficha.
  - Bajar o subir un ajuste dentro de su rango no exige consentimiento, porque no autoriza nada.
  - Volver al valor por defecto es una acción explícita.
- **Gaia:** puede proponer qué ajustes del catálogo encajan con la misión y valores iniciales, igual que propone permisos (solo propuestas). No inventa tipos de ajuste; los tipos nuevos los añade la plataforma.
- **Fuera de alcance:** ni planificador proactivo ni cambios en Hermes. Los ajustes de frecuencia operativos llegan con la capacidad que los consume (fase 3 para acciones a petición, fase 5 para proactividad) y siempre por opt-in. La autonomía sigue acotada y revocable, y los permisos están desactivados por defecto.

**Ejemplos de catálogo** (ninguno operativo hoy):

| Ajuste | Consumidor | Tipo | Rango y valor por defecto |
|---|---|---|---|
| `reminders.cadence` | `reminders.create` | entero, por semana | 1–14, 3 |
| `reminders.quiet_hours` | `reminders.create` | franja horaria | 22:00–08:00 |
| `follow_up.intensity` | seguimiento proactivo (fase 5) | enum: suave, normal, cercano | normal |
| `messages.max_per_day` | mensajes proactivos (fase 5) | entero | 0–5, 1 |
| `tasks.max_open` | `tasks.create` | entero | 1–20, 5 |

**Maqueta (ficha del agente, sección «Cómo se comporta»; aparecería solo con ajustes operativos):**

```
┌ Cómo se comporta ───────────────────────────────────────────┐
│ Recordatorios de práctica       [−]  3 por semana  [+]      │
│   Nunca más de lo que permite «Crear recordatorios» (3/día) │
│ No molestar                     22:00 – 08:00   [Cambiar]   │
│ Seguimiento                     ( suave | ●normal | cercano )│
│ Estos ajustes no dan permisos ni ejecutan nada.             │
│ [Volver a los valores por defecto]                          │
└─────────────────────────────────────────────────────────────┘
```

**Alcance incremental propuesto:**
1. **Fase 2 (ahora):** este contrato y la maqueta, sin controles en la interfaz.
2. **Fase 3:** con el primer ejecutor real (crear recordatorios o tareas a petición), el catálogo de ajustes, su almacén por agente y sus controles. Solo los que ese ejecutor consume, con pruebas de que nunca superan el permiso.
3. **Fase 5:** intensidad y frecuencia de la proactividad, cuando exista el planificador y se haya aprobado aparte.

## 12. Integración preparada y recomendación de despliegue (23/12; sin merge ni despliegue)
- **Rama local:** `integrate/olimpo-phase2-20261223`, desde `dev` `a31b0b5a` (DEV desplegado = `d61a38ea`). Fusiona `feat/olimpo-phase2-20261223` (Gaia iteración 2) y `feat/olimpo-ui-polish-20261223` (seguimiento, revisión, medallones y emblema). Los conflictos, solo añadidos contiguos, se resolvieron conservando los dos lados.
- **Verificación sobre el árbol combinado:**
  - 12 de 12 ficheros JS pasan;
  - Python `tests/runtime`, `tests/core`, `tests/regression` y las rutas web y de borde: 2004 pasan, 0 fallan (39 skipped, 2 xfail conocidos);
  - ruff limpio en los ficheros cambiados.
  - Los smokes en Chromium se hicieron por rama (capturas en `olimpo-evidence-20261223/`).
- **Qué necesitaría el despliegue en DEV** (cuando Edgar lo valide específicamente):
  - **Sin cambios en Cloudflare:**
    - las 11 operaciones nuevas viajan por el endpoint `/notes` existente, con la lista exacta del borde actualizada;
    - el emblema usa la ruta genérica `portraits/[a-z0-9-]{1,64}\.webp`, que ya existe en el túnel DEV.
  - **Sin migración de datos:** los almacenes `personal-agents/` y `agent-memory/` se crean al primer uso dentro de la raíz de cada cuenta, fuera de la bóveda y del índice.
  - **Hermes no cambia.** El prompt y el modelo del agente único son los validados.
  - **Gaia** usa `ODYSSEY_GAIA_MODEL`, o el modelo de la Forja si no está definido: `gpt-6-luna`, con razonamiento bajo. Coste medido: ≈ 0,0004 USD por turno.
  - **Rollback:** volver a `d61a38ea`. El código anterior ignora los archivos nuevos de estado, y quedarían sin uso en la raíz de cada cuenta.
- **Comprobaciones tras desplegar** (no mutantes salvo la prueba sintética que se autorice):
  - salud, versión y procedencia;
  - `scripts/odyssey-dev public-status` en MATCH;
  - `portraits/odyssey-compass-96.webp` responde 401 sin JWT y 200 con Access;
  - abrir el Olimpo, comprobar que «+» abre Gaia y cerrar el borrador sin guardar.

  Crear un agente real en la cuenta de Edgar solo si él lo decide.
- **Recomendación:** desplegar en DEV es razonable una vez revisados por Edgar los textos de Gaia de la iteración 2.
  - Riesgo bajo: Gaia solo define y simula; ningún agente personal ejecuta nada; los permisos empiezan desactivados y exigen consentimiento.
  - Siguen abiertas: el reemplazo de facts en revisiones (decisión de Edgar, sin cambios en Hermes), el nombre «Mnemósine» y el idioma de los textos fijos sin preferencia de interfaz.

**Desplegado en DEV el 24/12** (autorización específica de Edgar). Pasos y resultado:
1. **Merge:** `dev` avanzó por fast-forward a `0c7b836a`. Rama de despliegue `deploy/olimpo-phase2-20261224`.
2. **Copia previa:** el WD y el disco Samsung no estaban montados, así que no había copia externa reciente. Antes de desplegar se hizo una copia local de la bóveda (git `54f6cf0`), del state y de los ficheros de runtime en `runtime/rollback-olimpo2-20261224`:
   - 59 MB;
   - 8 bases SQLite copiadas con la API de backup online, todas con `integrity_check` ok;
   - `SHA256SUMS`.
3. **Smoke combinado tras el merge:** Chromium a 390 px (es, oscuro) y 1280 px (ca, claro), con un stub sintético y conversaciones en cada estado.
   - Exactamente un indicador de seguimiento (botón) en cada hilo con seguimiento: pendiente, resuelto o cerrado.
   - Ninguno en los hilos sin seguimiento, y ningún círculo antiguo.
   - El estado técnico se conserva en el texto y en `data-technical-state`.
   - **La corrección de `2800be56` es efectiva.**
4. **Despliegue y comprobaciones:**
   - `scripts/odyssey-dev deploy`. n8n se volvió a detener, como antes del despliegue.
   - Estado: runtime `healthy`; commit desplegado, checkout y marcador web en `0c7b836a`; checkout limpio.
   - `public-status` en MATCH e idéntico al de antes.
   - Borde público: el emblema responde 401 sin JWT (igual que los retratos existentes) y 404 para nombres desconocidos. Por la URL pública, 302 a Access.
   - Los assets desplegados contienen Gaia, el indicador único y el emblema.
   - No se creó ningún agente en la cuenta de Edgar.
5. **Evidencia** en la SD, pendiente de archivar en el WD: `~/.local/state/odyssey/pending-evidence-deploy-olimpo2-20261224` (estado antes y después, `public-status` y capturas del smoke).

## 13. Fase 3, primer incremento: hablar con un agente personal y su primera acción (24/12; rama `feat/olimpo-phase3-20261224`, sin merge ni despliegue)
Autorizada por Edgar el 24/12 (desarrollo y pruebas). Reutiliza lo existente: el registro y los permisos de la fase 2, `decide`, la memoria propia, los hilos de conversación y el ejecutor idempotente de recordatorios.

- **Conversación real**, en un hilo propio `agent-<agent_id>`.
  - **Formas de abrirlo:**
    - desde la ficha («Hablar con {nombre}»);
    - con `@Nombre` al principio de un mensaje del composer principal: nombre exacto, sin distinguir acentos ni espacios. El resto del mensaje va al hilo del agente, lo enruta el cliente y Hermes no cambia;
    - desde la lista de conversaciones.
  - **Bienvenida:** fija, hecha con su ficha y sin IA.
  - **Turno:** un mensaje es un turno del agente, una sola llamada con Structured Outputs (`prompts/personal-agent.txt`, modelo `ODYSSEY_PERSONAL_AGENT_MODEL` o el de la Forja). Sin bucle de herramientas, sin llamar a otro agente y con `explanation` solo como diagnóstico.
  - **Lo que recibe el agente:**
    - su ficha;
    - sus permisos concedidos, con modo, límite, `used_today` y `available_now`;
    - su memoria, solo con `memory.own`;
    - los recordatorios, solo con `reminders.read`;
    - sus propuestas pendientes;
    - los turnos recientes del hilo;
    - el reloj y el idioma.
- **Primera acción: crear recordatorios.** Core decide cada petición con `decide`, la misma regla que la simulación:
  - **`autonomous`:** se crea con `ReminderService.execute_action`, ya existente. La clave deriva del turno (`agent:<id>:<request_id>:<n>`), así que un turno repetido no crea nada nuevo. El autor es `<actor>/agent:<id>`. Core cuenta el límite diario y, si está agotado, el recordatorio pasa a ser una propuesta.
  - **`propose`:** queda una propuesta (Crear / Descartar) que solo ejecuta `agent_chat_decide`, con la misma clave. Si el permiso se retiró entretanto, confirmar no lo vuelve a ampliar (`revoked`).
  - **Sin permiso:** no ocurre nada y una frase fija lo dice.
- **Nunca se afirma un efecto que no ha ocurrido.** Core añade, tras decidir, una línea fija y localizada por petición: creado, propuesto con su recurrencia, no permitido o momento inutilizable. La frase de confirmación del agente solo se muestra si el recordatorio existe. Una respuesta vacía nunca se guarda: se sustituye por una frase fija.
- **Memoria propia:** con `memory.own` en modo autónomo, el agente añade entradas con la procedencia de su turno, como mucho 3 por turno. Sin el permiso, no se guardan y una frase lo dice.
- **Trazabilidad y aislamiento:**
  - un diario por agente en la raíz de la persona (`agent-actions/<sha256(ws)>/<id>.json`) con los turnos respondidos, las propuestas y cada petición decidida: capacidad, modo, decisión, resultado, turno e id del recordatorio;
  - otra cuenta no puede abrir, hablar ni decidir («agent not found»);
  - borrar el agente borra su diario y su memoria; los recordatorios que creó se conservan, con `created_by`.
- **Fuera de este incremento:**
  - leer notas o el calendario, cambiar sus propios recordatorios, tareas y eventos (siguen definidos y simulados; Core los rechaza y el agente lo sabe por `available_now`);
  - delegar en especialistas;
  - ejecución periódica o autónoma fuera de la conversación;
  - SQL;
  - cualquier cambio en Hermes.
- **Operaciones:** `agent_chat_begin`, `agent_chat_turn` y `agent_chat_decide`, con paridad exacta de campos en el runtime, el borde y n8n. Pasan por `/notes`: sin rutas nuevas ni cambios en Cloudflare.

**Pruebas sintéticas:**
- **Runtime** (`tests/runtime/test_agent_chat.py`, 7 pruebas):
  - autonomía con límite diario e idempotencia;
  - propuesta, confirmación repetida y permiso retirado;
  - sin permiso y momento inutilizable;
  - aislamiento entre cuentas y borrado;
  - contrato estricto;
  - respuesta vacía;
  - recurrencia.

  En todas, la bóveda queda idéntica y Core no se ejecuta.
- **Web:** ficha → chat → propuesta → Crear, y `@euterpe` enruta al hilo propio sin llamar a Hermes. Un caso del transporte de notas.
- **Smoke en Chromium** a 390 px (es) y 1280 px (ca): [capturas](olimpo-evidence-20261224/phase3/). El smoke encontró que el cliente de notas no aceptaba las operaciones nuevas; está corregido y cubierto por una prueba.
- **Suites:** runtime 516, JS 12/12 y paridad del borde.

**Piloto live acotado** (gpt-6-luna, estado temporal sintético, sin DEV): 3 iteraciones y 0,0017 USD en total.
- **Iteración 1** (8 turnos, 0,00084 USD). Las invariantes de Core se cumplen, pero hay divergencias de redacción:
  - el agente anunciaba «te lo recordaré» además de la línea de Core;
  - preguntaba detalles innecesarios («¿qué preludio?»);
  - sin permiso, preguntaba la hora en vez de decir que no puede.
- **Iteración 2:** apareció un fallo real, una respuesta vacía que Core no podía guardar. Se corrigió en Core y en el prompt.
- **Iteración 3** (repetición de los casos afectados más un control, 7 turnos, 0,00069 USD). Todo correcto:
  - una sola confirmación cuando el recordatorio existe;
  - propuesta semanal directa;
  - sin permiso, explica que no puede y remite a Gaia;
  - el control no pide nada.

Casos en la batería: [personal-agent.json](../../tests/regression/cases/personal-agent.json). Evidencia en la SD, pendiente del WD: `~/.local/state/odyssey/pending-evidence-agent-pilot-20261224`.

**Pendiente o abierto:**
1. El prompt de Gaia aún dice que en esta fase el agente solo se define y se simula. No se ha cambiado, para no tocar una IA validada sin probarla de nuevo; la pista de permisos de la interfaz ya dice lo que se ejecuta hoy. Cambiarlo requiere un ajuste y un piloto breve.
2. Las sugerencias de `@` en el composer solo muestran agentes nativos: el agente personal se reconoce al escribir su nombre completo.
3. Siguientes incrementos:
   - `reminders.change_own` (filtrar por `created_by`);
   - `notes.read`, con las herramientas de lectura del agente único y su propio bucle acotado;
   - `tasks.create`;
   - delegación de profundidad 1.
4. Se mantienen las decisiones de la fase 2: reemplazo de facts en revisión, Mnemósine e idioma de textos fijos.

**Desplegado en DEV el 24/12** (`5d0aaebb`, autorización específica de Edgar; rollback `0c7b836a`).
- **Antes del despliegue:**
  - pruebas combinadas: JS 12/12 y Python 2011;
  - smoke combinado tras el merge: monedas en las tres cabeceras (192 px, mostradas a 23 y 33 px), un indicador de seguimiento por hilo y el chat del agente con su propuesta;
  - copia local de la bóveda, el state y el runtime (`runtime/rollback-olimpo3-20261224`).
- **Después del despliegue:**
  - el operador da `healthy`, con el marcador web en `5d0aaebb`;
  - `public-status` en MATCH e idéntico al de antes;
  - en el borde, las monedas responden 401 sin JWT y 404 para nombres desconocidos;
  - los assets llevan los SHA aprobados.

No se crearon agentes ni datos en la cuenta de Edgar. La evidencia está en la SD, pendiente del WD: `pending-evidence-deploy-olimpo3-20261224`.

## 14. Fase 3, incrementos siguientes (24/12; rama `feat/olimpo-phase3b-20261224`, sin merge ni despliegue)
Autorizados por Edgar el 24/12 para desarrollarlos y probarlos; no se despliegan sin otra autorización. Cada incremento tiene su commit, pruebas sintéticas y un piloto live breve sobre estado temporal sintético, sin DEV.

| # | Incremento | Estado | Piloto |
|---|---|---|---|
| 1 | Gaia refleja las capacidades que de verdad actúan (`available_now` en su catálogo; el prompt ya no dice «solo se simula») | hecho (`1b6cf6f0`) | 6 turnos, 0,0027 USD. Disponibilidad honesta («preparada, pero todavía no disponible»), sin proactividad y autonomía solo si se pide. Menor: en un turno menciona un límite diario en modo propuesta |
| 2 | Las sugerencias de `@` incluyen los agentes personales, detrás de los nativos | hecho (`c3371cf5`) | — (web; prueba de interfaz) |
| 3 | `notes.read`: el agente lee las notas con los manejadores de lectura del agente único (`search_semantic` sin SQL, `read_notes`, `explore_relations`, `read_atomic_facts`) sobre el índice de la cuenta. Como mucho 4 rondas de 4 llamadas y una ronda final sin herramientas; cada lectura queda en el diario | hecho (`f4d76e45`) | 4 turnos, 0,00099 USD. Respuestas fieles que nombran las notas, 2 lecturas por turno. Menor: sin permiso dice «no sé quién es» en vez de «no puedo leer tus notas» |
| 4a | `reminders.change_own`: cambiar o cancelar solo los recordatorios activos que creó el propio agente (`created_by`), con la misma decisión, propuestas e idempotencia | hecho (`3a3f62be`) | 5 turnos, 0,00077 USD. Cambio y cancelación reales en modo autónomo; en modo propuesta, solo propuesta |
| 4b | `tasks.create` por Hermes (opción B, decisión de Edgar del 24/12): sin modo autónomo; la persona confirma la petición exacta y se envía como su propio mensaje a una conversación nueva | hecho en `feat/olimpo-delegation-20261224`, sin merge ni despliegue | ver 4b |
| 5 | Delegación acotada en especialistas | **hecho** en la misma rama: Hermes; Iris (consulta inmediata, solo lectura); Atenea y Hefesto (relevo confirmado con `@`). Sin desplegar | ver 5 |

**4b. Implementado (24/12, opción B).** Una delegación se procesa así:
- **Contrato:** `tasks.create` pasa a ser una delegación con efecto `semantic_write`, modos `off` y `propose`, sin límites ni modo autónomo. Un permiso autónomo guardado antes se lee como `propose` (`effective_mode`: solo se rebaja, nunca se amplía).
- **Propuesta:** el agente pide como mucho una delegación por turno (`delegations: [{capability_id, request}]`) y Core solo la guarda como propuesta (`kind: delegation`), con el texto exacto.
- **Confirmación:** al aceptarla, Core asigna `thread-…` y `delegation-…` deterministas a partir de la clave y devuelve el relevo. La página abre una conversación nueva y envía ese texto como mensaje normal de la persona, igual que el «+» de una nota. Una confirmación repetida devuelve los mismos ID: la entrega es única por `request_id`.
- **Escritura:** Hermes y su prompt no cambian; Hermes aplica sus propias confirmaciones. Core no escribe notas desde el hilo del agente.
- **Seguimiento:** en turnos posteriores el agente recibe `delegations`, con `proposal`, `refused` o `sent` más el estado registrado de la conversación (`not_started`, `in_progress`, `completed`, `needs_user` o `failed`), calculado sin IA a partir del último turno.
- **Pruebas:** 3 de runtime (confirmación exacta e idempotente, nunca autónomo con permisos antiguos rebajados, especialistas sin ejecutor rechazados, rechazo o retirada del permiso que no envía) y 1 web (tarjeta con el texto exacto y un único envío con los ID de Core).
- **Piloto live** (24/12, estado temporal sintético sin DEV, gpt-6-luna; 13 turnos en 4 tandas, unos 0,0019 USD; evidencia en `~/.local/state/odyssey/pending-evidence-delegation-20261224`):
  - Sin contexto previo, una tarea o una nota se proponen correctamente, con el texto de la persona (es, ca, fr).
  - Sin permiso, o pidiendo algo a Iris, el agente lo dice y no pide nada.
  - **Hallazgo abierto:** en el turno siguiente a una delegación pendiente, el agente rechaza una delegación distinta para la que sí tiene permiso («No tengo permiso para escribir en tus notas»). Ocurrió 3 de 3 veces; Core no ejecutó nada.
  - Se probaron dos cambios de prompt, de uno en uno. El primero se conserva: aclara que los hechos van a Hermes con `delegations`. El segundo, «como mucho una por mensaje», no mejoró y se revirtió.
  - **Resuelto (24/12 tarde):**
    - **Diagnóstico:** se reconstruyó sin coste el payload exacto y se probó en live quitando un campo cada vez (2 repeticiones por variante, unos 0,0018 USD). Los permisos y `available_now` eran idénticos al caso que funciona.
      - Sin historial: 2 de 2 bien. Sin `pending_proposals` pero con historial: 0 de 4.
      - Con el turno anterior del agente reducido a un texto neutro o eliminado: 4 de 4. Con una línea «Propuesta …» de Core en ese turno: 1 de 2.
      - Causa: el modelo leía las líneas fijas de Core de su turno anterior como palabras suyas y deducía de ellas, erróneamente, que no tenía el permiso.
    - **Prompt descartado:** una aclaración en INPUT («tus permisos son los de `grants`») dio 0 de 4 y se revirtió.
    - **Cambio estructural mínimo, sin reglas por ejemplo ni validadores:** el historial que recibe el modelo lleva, en los turnos del agente, solo sus propias palabras (`agent_answer`). Las líneas de confirmación de Core no entran. El hilo visible no cambia. Lo que hizo Core le sigue llegando como datos: `pending_proposals`, `delegations` y recordatorios.
    - **Piloto por la ruta real:** el caso que fallaba propuso las dos delegaciones 2 de 2. Sin permiso se sigue negando. Los recordatorios se crean, se cambian y se cancelan bien. 0,00077 USD.

**5. Implementado (24/12 tarde, `feat/olimpo-delegation-20261224`, sin desplegar).** Como mucho una delegación por turno, con profundidad 1: ningún especialista llama al agente ni delega a su vez. Nunca es autónoma.
- **Iris** (`delegate.iris.visualize`, consulta):
  - Core ejecuta en el momento `InsightsService.consult`: la misma evidencia de Atlas, la receta de Iris y la reproducción que `create`, pero sin guardar nada en su panel. No pide confirmación porque no cambia datos.
  - La gráfica real aparece en el hilo del agente bajo un relevo visible con el retrato de Iris y una línea fija en su voz («Iris: he dibujado «…» con lo que hay en tus notas»). Si no puede, una línea fija lo dice. Nada se simula.
- **Atenea** (consulta o propuesta) y **Hefesto** (propuesta):
  - La persona confirma el texto exacto y llega como mensaje suyo a una conversación nueva, con la selección `@` explícita que ya existe (`athena_guide` o `hefesto`).
  - Publicar el esquema o enviar a GitHub siguen siendo aprobaciones aparte; la tarjeta lo indica.
- **Seguimiento:** el agente recibe en turnos posteriores `delegations`, con `done` o `unavailable` y el título de Iris, además de los estados de los relevos.
- **Pruebas:** 4 de runtime (Iris con éxito y fallo, Atenea y Hefesto con selección explícita, retirada del permiso de Hefesto), 1 de `InsightsService.consult` (el panel no cambia) y 1 web (gráfica de Iris en el hilo; relevo a Atenea con `addressedAgent`).
- **Piloto live** (agente real, Iris sintético; la etapa Iris ya validada no se ejecutó en live):
  - Atenea, Hefesto y la negativa sin permiso: bien a la primera.
  - Iris: al principio, 0 de 2. El agente creía necesitar `can_read_notes`.
  - Se cambió una sola frase del contrato: «Iris lee sus notas por su cuenta». Después, 4 de 4 (es y fr), también tras una delegación pendiente.
  - Coste: 0,0019 USD.
- **Hallazgo menor, sin tocar:** en 1 de 4 ejecuciones el agente preguntó la hora de una tarea («el lunes») antes de proponerla.

Contexto de la decisión, conservado: **4b. Crear tareas: antes no existía ninguna operación acotada.** Una tarea es una nota `task` gestionada por Calendar y solo se crea con el flujo WRITE (agente único → Core), con su identidad, su NoteSchema y sus confirmaciones. Hay dos opciones, y elegir es la decisión abierta n.º 2 de la §8:
- **A. Operación Core acotada** (título, fecha límite y enlaces explícitos, con una plantilla fija):
  - permitiría el modo autónomo con límite;
  - pero abre un segundo camino de escritura en la bóveda que duplica lo que ya resuelve WRITE (destino, propiedades e identidades), con el riesgo de divergir.
- **B. Delegación en Hermes** (recomendada):
  - el agente propone la tarea, la persona la confirma y Core la envía como un mensaje normal al flujo WRITE existente, con sus confirmaciones y sin tocar el prompt de Hermes;
  - es un solo camino de escritura;
  - la consecuencia es que `tasks.create` deja de ofrecer el modo autónomo, porque escribir notas nunca es autónomo. Habría que retirar ese modo del catálogo (y Gaia lo vería).

**5. Delegación acotada (planteamiento, para revisar):**
- **Un turno pide como mucho una delegación** (`delegations: [{capability_id, request}]`).
  - Core la decide con `decide`; en los especialistas nunca es autónoma.
  - El especialista actúa con su propio contrato y no ve los permisos del agente.
  - Profundidad 1: ni devuelve la llamada ni delega a su vez.
  - No hay reintentos automáticos: cada paso siguiente lo inicia la persona con un mensaje.
- **Por especialista, reutilizando lo que existe:**
  - **Hermes** (`delegate.hermes.memory`, propose; y las tareas de la opción B). Tras la confirmación, Core envía el texto aprobado como un mensaje ordinario a una conversación nueva de Hermes, que aplica sus confirmaciones; el hilo del agente enlaza a esa conversación y a su resultado. El prompt de Hermes no cambia.
  - **Iris** (`delegate.iris.visualize`, consult): la consulta `intelligent` de Insights existente, cuyo gráfico se enlaza en el hilo del agente.
  - **Hefesto** (`delegate.hefesto.schema`, propose): abre un borrador de la Forja con la petición, por el relevo existente. Publicar sigue siendo una aprobación aparte.
  - **Atenea** (`delegate.atenea.support`): abre su hilo de ayuda con la petición. Enviar a GitHub sigue sin existir y requeriría otro consentimiento.
- **Lo que vuelve al agente:** el resultado entra en el siguiente turno como un resumen estructurado del diario (`status: done | proposal | needs_user | refused | unavailable`), nunca como un turno de IA que simule colaboración. Los relevos visibles solo se muestran cuando son reales (diseño en cola de la §11 y de `olimpo-agents.md`).
- **Fuera:** ejecución periódica o proactiva, que queda para una etapa posterior con diseño revisable y controles de frecuencia (§11).

**Pruebas:**
- runtime: 10 pruebas de `test_agent_chat.py` (lectura con y sin permiso, bucle acotado sin SQL, cambios solo propios, propuestas y cancelación);
- web: sugerencias `@` personales y tarjetas de cambio o cancelación;
- suites: runtime 491 más estáticas y de rutas, y las 12 suites JS.

**Evidencia** (SD, pendiente del WD): `~/.local/state/odyssey/pending-evidence-phase3b-20261224`.
