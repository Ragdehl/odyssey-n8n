# Quirón como primer guía personal de aprendizaje: estudio de viabilidad (28/12/2026)

Estado: **solo auditoría y propuesta.** Rama `docs/quiron-study-20261228` desde `dev` `2ff8c8f5`. No cambia código, prompts, NoteSchema, datos ni despliegues. Encargo de Edgar del 28/12: retomar Quirón (no Sócrates) como primer agente personal de aprendizaje para su transición a Applied AI Engineer, con un bloque transversal de contenido enriquecido para todas las notas y la hipótesis de «Quirón como agente nativo con su propio espacio configurable dentro del Olimpo».

**Corrección vinculante de alcance (Edgar, 28/12, que recupera sus decisiones del 19 y 20/12 sobre Sócrates).** La primera versión de este estudio (`bed3105a`) trataba a Quirón como profesor, con ejercicios y evaluación. Queda corregida así:

- **Quirón es un guía, no un profesor ni una plataforma de formación.** No imparte cursos, no pone exámenes ni puntuaciones, no impone ejercicios, no usa flashcards y no certifica. La evaluación de respuestas o ejercicios **no** es un mecanismo de progreso, ni en el diseño ni en el piloto.
- **La persona decide:** define el objetivo, su ritmo y el tiempo disponible, y valida el itinerario y cada avance.
- **Quirón propone:**
  - competencias y su orden;
  - recursos externos (cursos, artículos, vídeos, libros);
  - lagunas y dependencias que detecta;
  - conexiones con conocimientos, experiencias y facts ya registrados, también los que se escribieron en conversaciones ajenas a Quirón;
  - ajustes de la ruta, próximos pasos, repasos y revisiones periódicas.
- **Estado de cada conocimiento, siempre validado por la persona:** *por explorar*, *en aprendizaje*, *comprendido* o *aplicado*. No hay nota numérica. Un conocimiento se reutiliza entre objetivos.
- **El espacio en el Olimpo** muestra objetivos, conocimientos, plan y progreso. No muestra evaluación académica.
- **Aparte de Quirón**, Iris genera esquemas y maquetas visuales originales, con controles declarativos sencillos cuando hacen falta. Es una capacidad transversal, disponible en cualquier hilo y guardable en notas (§7.6).

El texto de abajo ya incorpora la corrección. Su historial queda en Git.

**Prioridad vigente.** El [roadmap](functional-roadmap.md#objetivo-y-orden-vigente-edgar-26122026) tiene «Quirón y demás agentes nuevos» **aparcados** desde el 26/12, detrás del MVP web multiusuario. Este estudio no cambia ese orden: sirve para decidir con evidencia si se retoma y con qué camino mínimo.

## 0. Resumen

1. **Casi todo lo necesario ya existe y está en DEV:**
   - agentes personales con ficha, permisos por capacidad y consentimiento;
   - memoria operativa propia, hilo propio y lectura de notas;
   - recordatorios autónomos con límite;
   - delegación en Hermes, Iris, Atenea y Hefesto;
   - tipos y propiedades nuevos con Hefesto, sin tocar código;
   - el planificador de activaciones y el ejecutor de Mnemósine;
   - Web Push.

   Lo que **no** existe:
   - un espacio propio de agente que componga vistas de Hades, Cronos e Iris;
   - activación periódica de agentes personales (solo Mnemósine se activa sola);
   - contenido enriquecido en las notas (hoy solo hay títulos, párrafos y listas con enlaces);
   - una forma de que Quirón venga «de serie» sin que la persona lo redacte con Gaia.
2. **Antes de construir hay una solución más simple:** Quirón puede ser hoy mismo un agente personal creado con Gaia, junto con los tipos de aprendizaje creados con Hefesto. Ese **piloto sin código (E0)** cubre:
   - conversación sobre el objetivo y el ritmo;
   - propuesta del itinerario (competencias, orden y recursos);
   - lectura de notas para conectar lo ya registrado;
   - memoria del recorrido;
   - repasos y revisiones con recordatorios;
   - registro del itinerario y de los avances que la persona valida, por Hermes y con confirmación.

   Medirlo antes de nada dice qué brechas son reales.
3. **Sobre la hipótesis de diseño, recomiendo la opción B (§3):** Quirón como **plantilla nativa** (definición, retrato e instrucciones en el repositorio) que se instancia sobre el motor genérico de agentes personales, más un **espacio de agente declarativo** que sirva para cualquier agente.
   - Así Quirón conserva su identidad nativa (retrato aprobado, nombre reservado, ficha propia) sin otro motor.
   - El panel de Mnemósine, hoy cableado por nombre (`panel: "mnemosyne"`), se convertiría en el primer caso del mismo mecanismo.
4. **El contenido enriquecido es transversal y cabe en Markdown estándar.** Hacen falta tres cosas:
   - proyectar bloques nuevos (código, tabla, imagen, diagrama y ficha de enlace) en `note_queries`;
   - almacenar recursos por cuenta;
   - excluir esos bloques del índice de enlaces y del semántico.

   El orden propuesto va de menor a mayor riesgo: código y tablas, después fichas de enlace sin red, después imágenes y SVG importados, después Mermaid y gráficos de Iris guardados.
5. **Representaciones visuales de Iris (§7.6), separadas de Quirón:** Iris generaría esquemas originales como una **especificación declarativa** (primitivas SVG, parámetros y expresiones aritméticas cerradas), nunca como JS. El cliente la dibuja con el mismo método que las gráficas actuales. El orden es:
   - primero esquemas estáticos;
   - después controles mínimos (deslizador, botones, selector) que recalculan valores y actualizan el SVG, como la neurona con un peso variable;
   - los prototipos avanzados, opcionales.

   La especificación se guarda en la nota como un bloque de texto reutilizable. Requiere cambiar el contrato de Iris, y por tanto su prompt.
6. **El mayor riesgo no es técnico, es de alcance:** compite con el MVP multiusuario. Cada etapa propuesta es independiente, se puede aparcar y no requiere nuevas IAs ni validadores.

## 1. Inventario: existente, previsto e inexistente

Comprobado en `dev` `2ff8c8f5` y en la documentación. «DEV» significa que está desplegado en el DEV personal (hoy en `2c817f70`, que incluye `dev`).

| Pieza | Estado | Evidencia |
|---|---|---|
| Quirón: nombre, retrato aprobado (tarjeta y avatar), ficha «Próximamente», voz («mentor paciente, exigente con cariño y alentador») | **DEV**, solo identidad visual. No es funcional y la acción de la ficha es «Próximamente» | `odyssey_web/notes.js` (`PERSONAL_AGENTS = [{id:"quiron", personal:true, soon:true}]`), `speaker-identities.js`, `olimpo-agents.md` §Personalidad |
| Nombre «Quirón/Quiró/Chiron» reservado: Gaia no lo sugiere para un agente personal | **DEV** | `personal_agents.NATIVE_AGENT_NAMES` (no rechaza un nombre elegido por la persona) |
| Registro de agentes personales con Gaia: borrador, simulación, consentimiento con digest e historial de permisos | **DEV** (fase 2) | `personal_agents.py`, `gaia.py`, `agent-capabilities.md` §3 |
| Catálogo de 12 capacidades con modos `off/consult/propose/autonomous` y `decide` técnico | **DEV** | `agent_capabilities.py` |
| Hilo propio `agent-<id>`, `@Nombre`, turno con Structured Outputs (`personal-agent.txt`) | **DEV** (fase 3) | `agent_chat.py`, `agent-capabilities.md` §13 |
| `notes.read` (`search_semantic` sin SQL, `read_notes`, `explore_relations`, `read_atomic_facts`; 4 rondas de 4 llamadas) | **DEV** | `agent_chat.NoteReader`, §14 |
| Recordatorios: crear (autónomo con límite diario) y cambiar o cancelar los propios | **DEV** | `agent_chat.apply_turn`, `_apply_changes` |
| Delegación de profundidad 1: Hermes (notas y tareas, siempre con propuesta), Iris (consulta inmediata con gráfica en el hilo), Atenea y Hefesto (relevo confirmado) | **DEV** (desplegado el 24/12) | `agent_chat._apply_delegations`, `_consult_iris` |
| Memoria operativa por cuenta y agente (`instruction/decision/criterion/state/pending`; 200 entradas de hasta 1000 caracteres), visible y editable en la ficha | **DEV** | `agent_memory.py` |
| Diario de acciones por agente (lecturas, propuestas y decisiones) | **DEV** | `agent-actions/<ws>/<id>.json` |
| Planificador de activaciones (opt-in, no molestar, pausa, topes, presupuesto, claves idempotentes) | **DEV**, genérico | `agent_activation.py`, `agent-autonomy.md` §3 |
| Ejecutor de activaciones | **DEV, solo para Mnemósine** (`ODYSSEY_AGENT_ACTIVATIONS=1`). Para agentes personales está diseñado (`agent-autonomy.md` §4–5) y **no construido**, y su autonomía está aparcada | `composition.mnemosyne_activate` |
| Espacio propio en la ficha (ajustes, mensajes, aviso) | **DEV, solo Mnemósine**, cableado por nombre (`agent.panel === "mnemosyne"`) | `notes.js:4761`, `mnemosyne.js` |
| Seguimiento de hilos (pendiente, resuelto, cerrado) y estado «agente espera tu respuesta» | **DEV** | `thread_follow_up`, `composition._agent_follow_up` |
| Web Push | **DEV**, 0 dispositivos suscritos | `web_push.py` |
| Hefesto: crear tipo o propiedad y añadir faceta, con simulación y publicación aprobada | **DEV** | `forge.py` (`create_type`, `edit_type`, `create_property`, `add_facet`) |
| Tipos de valor de propiedad | `string` (con `enum`), `integer` (con rango), `array[string]`, `date`, `note`, `array[note]` (con `target_types`). **No existen** `url`, `boolean` ni decimales | `planner_capabilities._SUPPORTED_WRITE_VALUE_TYPES` |
| Hades: consulta paginada con filtros por tipo y propiedades filtrables, orden y modo inteligente | **DEV** | `NotesQueryService.query` |
| Iris: widgets como recetas por cuenta (`insights/<ws>.json`), recalculadas; gráfica SVG en el cliente | **DEV** | `insights.py`, `insights-chart.js` (`createElementNS`) |
| Iris: esquemas o maquetas originales (no gráficas de datos de notas), controles interactivos, bloques visuales guardados en notas | **No existe**. Iris solo grafica datos de notas, en su reino y por consulta de un agente personal; no se invoca desde el hilo principal de Hermes | `insights.py`, `agent_chat._consult_iris` |
| Búsqueda web o catálogo de recursos externos para un agente | **No existe**. Un agente personal no puede comprobar que un curso, artículo o vídeo exista ni cuál es su URL | catálogo de capacidades en `agent_capabilities.py` |
| Cuerpo de nota en la interfaz: solo `heading`, `paragraph` y `list_item` con segmentos de texto y enlaces resueltos | **DEV**. Un bloque de código o una tabla se ven como texto plano unido | `note_queries` (proyección), `notes.js:renderBody` |
| Subida de archivos o imágenes a notas | **No existe** | sin endpoint ni UI. Los retratos personales están previstos por un endpoint privado por persona (`olimpo-agents.md`) |
| CSP | `img-src 'self' data: blob:`, `script-src 'self'`, `connect-src 'self'`, `object-src 'none'`, sandbox | `public_edge.CONTENT_SECURITY_POLICY` |
| Motor compartido B multiusuario (loopback, cuentas sintéticas) | **DEV B**, sintético. Agentes personales y Mnemósine con raíz por cuenta. Los agentes personales en B **no están verificados** con pruebas propias | `multi-user-collaboration-direction.md` §11 |

## 2. Principio rector y restricciones

- **«Todo sirve para todo»:**
  - ni motor de aprendizaje ni IA nueva;
  - ni validadores semánticos ni ramas por tema o tipo.

  Quirón es una configuración (instrucciones, permisos, plantilla de espacio y tipos opcionales) sobre piezas genéricas que sirven igual a «Mentora de piano», a un agente de salud o a uno de proyectos.
- **Escritura en notas solo por Hermes y Core**, con confirmación: Quirón nunca escribe notas.
- **La memoria operativa no duplica facts.** El estado del recorrido («vamos por el módulo 3») va en memoria; el conocimiento («entiendo RAG con reranking») va en notas por Hermes.
- **Propiedad = estado actual, fact = historia** ([modelo de conocimiento](knowledge-model-direction.md)). El estado de un conocimiento (*por explorar*, *en aprendizaje*, *comprendido*, *aplicado*) es una propiedad, y cada avance validado es un fact fechado («apliqué RAG con reranking en el prototipo X»).
- **Guía, no profesor.** Esto se fija en las instrucciones de la plantilla y en los oráculos de las pruebas, no con código que lo vigile:
  - Quirón no imparte lecciones ni cursos, no plantea exámenes ni ejercicios obligatorios, no puntúa, no usa flashcards y no certifica;
  - puede aclarar por qué propone un recurso o un orden, y puede responder a una duda puntual si la persona la plantea;
  - el estado de un conocimiento solo cambia cuando la persona lo valida: Quirón puede proponer el cambio, pero no lo infiere ni lo deduce de respuestas.
- **Ningún recurso inventado.** Sin búsqueda web (§1), Quirón propone un recurso solo si aparece en las notas o si la persona lo aporta, o bien por título y autor, marcado como «sin verificar» y sin URL inventada. La persona lo confirma antes de que se registre como Recurso.
- Sin adelantar la migración de la cuenta personal a B ni la retirada de n8n.

## 3. Hipótesis de diseño: Quirón nativo con espacio propio en el Olimpo

Hipótesis acordada: Quirón tiene su espacio dentro de su ficha, no un reino global como Hades, Cronos, Iris o Hefesto. Objetivos, plan y progreso viven ahí y reutilizan la infraestructura transversal.

| | A. Nativo dedicado (como Mnemósine) | **B. Plantilla nativa sobre el motor personal + espacio declarativo** | C. Solo agente personal con Gaia |
|---|---|---|---|
| Qué es | Módulo, prompt y estado propios (`quiron.py`, `quiron.txt`, `quiron/<ws>.json`) y panel propio | Una definición en el repositorio (`agent_templates/quiron.json`: misión, instrucciones, permisos sugeridos, calendario sugerido y secciones del espacio) que la persona **instancia** con consentimiento y que corre en `agent_chat` | La persona redacta Quirón con Gaia, y los tipos con Hefesto |
| Motor nuevo | **Sí**: un segundo motor de agente con su propio turno | No: el turno de `personal-agent.txt`. La plantilla son datos | No |
| Identidad nativa (retrato aprobado, nombre) | Sí | Sí: la plantilla apunta al retrato nativo (ruta estática existente) | No: retrato tonal provisional y nombre reservado |
| Espacio en la ficha | A medida | Genérico: lo usa cualquier agente, y Mnemósine migraría a él | No existe |
| Reutilizable para otros agentes | No | **Sí**: otras plantillas o agentes de Gaia con las mismas secciones | Sí, sin espacio |
| Coste y riesgo | Alto: duplica `mnemosyne.py` y `agent_chat`, y diverge | Medio: espacio declarativo, instanciación y retrato nativo para un agente personal | Nulo: ya funciona |

**Recomendación:** empezar por **C como piloto (E0)** y construir **B** solo con lo que E0 demuestre que falta. A queda descartada: contradice «todo sirve para todo» y Mnemósine ya muestra el coste de un agente con motor propio (ejecutor, estado, chat, panel y 5 listas de operaciones).

**Por qué B y no «nativo puro»:**
- Mnemósine es nativa porque su misión es de plataforma y para todas las cuentas.
- Un mentor de aprendizaje depende del objetivo de cada persona: sus instrucciones, permisos y calendario son personales.
- La plantilla da el «de serie» (identidad, buen punto de partida) sin quitar a la persona el control que ya garantiza Gaia (consentimiento, permisos y edición).

**Espacio de agente declarativo (mínimo, genérico).** La definición del agente gana un campo opcional `space`: una lista corta de secciones, cada una de un tipo cerrado que **reutiliza una vista existente**:

| Sección | Reutiliza | Configuración | Para Quirón |
|---|---|---|---|
| `notes` | `NotesQueryService.query` (Hades) con filtros existentes | `{title, filters: [{type…}, {property…}], sort}` | **Objetivos** (`type=project` con faceta o tipo Objetivo); **Conocimientos** (agrupados por estado) |
| `schedule` | Calendario `schedule/actionable` (Cronos) | `{filters}` (p. ej., tareas del proyecto del objetivo) | **Plan** |
| `reminders` | Lista de recordatorios con `created_by` del agente | — | Repasos y revisiones periódicas |
| `insights` | Widgets de Iris de la persona | `{widget_ids}` | **Progreso**: conocimientos por estado y avances validados por semana |
| `memory` | Memoria del agente | `{kinds: ["state","pending"]}` | Por dónde va el recorrido, el ritmo acordado y lo pendiente |
| `settings` | Planificador (`agent_activation`) | — | Ritmo de revisiones (cuando exista el ejecutor genérico) |

- **Quién configura:** la persona, en la ficha (añadir, quitar u ordenar), o Gaia, que lo propone y la persona confirma. La plantilla trae un espacio inicial.
- **Seguridad:**
  - las secciones solo leen con la identidad de la cuenta;
  - mostrar una sección no concede permisos al agente: su `notes.read` sigue siendo su permiso.
- **Coste:**
  - una operación (`agent_space`), que compone respuestas de servicios existentes;
  - un renderer genérico en la ficha que reutiliza los componentes de lista, agenda y gráfica.

  Es la única pieza de interfaz nueva de cierto tamaño.
- **Encaje con el diseño actual:** la ficha ya tiene secciones («En Odyssey», «Qué puede hacer ahora», memoria, permisos). El espacio va antes de ellas cuando el agente es personal y está activo. Mnemósine pasaría de `panel: "mnemosyne"` a secciones `settings` + `messages`, como refactor posterior y opcional.

## 4. Caso de uso: qué cubre hoy cada pieza

| Necesidad | Cómo se cubriría | ¿Existe? | Brecha |
|---|---|---|---|
| **Objetivo, ritmo y tiempo disponible definidos por la persona** | Conversación en el hilo de Quirón. El objetivo va a una nota (por Hermes, con confirmación), y el ritmo y el tiempo, a la memoria (`criterion`: «4 h por semana, dos tardes») | Sí (chat, `agent_memory`, `delegate.hermes.memory`) | Ninguna técnica |
| **Itinerario propuesto y validado** | Quirón lee las notas y propone competencias, orden y recursos ajustados al tiempo disponible. La persona lo valida y Quirón delega en Hermes un Objetivo con sus Conocimientos y tareas o hitos (Cronos), con propuesta exacta y confirmación | Sí (`notes.read`, `delegate.hermes.memory`, `tasks.create` por Hermes) | Un plan de N hitos son N delegaciones (1 por turno): **fricción**. Ver §8 |
| **Recursos externos** (cursos, artículos, vídeos, libros) | Quirón los propone; la persona los confirma y Hermes registra un Recurso enlazado a los conocimientos que cubre | Parcial | **Sin búsqueda web**: Quirón no puede verificar que el recurso exista ni su URL. Sin verificar, lo marca así y no inventa URL (§2). Una capacidad de búsqueda web sería una decisión aparte |
| **Lagunas y dependencias** | Quirón compara el objetivo con los Conocimientos (estado o ausencia) mediante `read_notes` y `explore_relations` (prerrequisitos `array[note]`) | Sí | Calidad semántica por medir (pilotos sintéticos) |
| **Conectar lo ya registrado**, también lo escrito en conversaciones ajenas a Quirón | `notes.read` lee todas las notas y facts de la cuenta, sin depender del hilo donde se escribieron («ayer monté un RAG para el trabajo», registrado por Hermes, cuenta como experiencia) | Sí | Lo que solo se dijo en un hilo y nunca se registró no está en las notas, y Quirón no lee hilos ajenos. Es correcto: la fuente es la nota |
| **Reutilizar conocimientos entre objetivos** | Un mismo Conocimiento enlaza varios objetivos (`belongs_to: array[note]`); su estado es único | Sí (propiedades `array[note]`) | Ninguna técnica. Hay que medir que Quirón encuentre el Conocimiento existente en vez de proponer uno duplicado |
| **Avances validados por la persona** | La persona cuenta un avance o acepta la propuesta de Quirón («¿lo marcamos como *aplicado*?»). Hermes registra el estado como propiedad y el avance como fact fechado | Parcial | Cada avance supone una confirmación por Hermes: **fricción**. Se puede agrupar por sesión |
| **Adaptar la ruta y proponer próximos pasos** | En el turno, Quirón relee el estado, el plan y los facts recientes, y propone el siguiente paso o un cambio de orden. La persona lo valida | Sí | Ninguna técnica |
| **Repasos y revisiones periódicas** | Recordatorios autónomos con límite (`reminders.create`) y avisos push: «revisar el plan», «retomar X» | Sí | Las fechas las decide Quirón en el turno. Sin repetición espaciada ni flashcards (fuera de alcance) |
| **Seguimiento** | Seguimiento de hilos, memoria `pending` y, cuando exista, activación periódica (por ejemplo, una revisión semanal) | Parcial | **Ejecutor genérico de activación para agentes personales**: no construido y aparcado |
| **Desviaciones** | En una sesión o activación, Quirón lee el calendario (tareas vencidas) y los facts recientes, y propone ajustar el ritmo o la ruta | Parcial (`calendar.read` existe) | Solo con activación periódica tiene iniciativa. Sin ella, es la persona quien vuelve |

## 5. Modelo de conocimiento: tipos genéricos

**Cuestión previa: ¿hacen falta cuatro tipos?** Con lo que ya existe:
- **Objetivo** ≈ `project` (ya tiene `status`, `priority`, `start_date` y `target_date`, y Cronos lo muestra). Opción mínima: reutilizar `project`, añadiendo si acaso una faceta «aprendizaje» con Hefesto. Un tipo Objetivo aparte solo si `project` resulta confuso en el uso real.
- **Plan** = tareas (`task`, con `project`, `depends_on`, fechas y estado). No hace falta tipo.
- **Concepto y Competencia** se solapan. Propuesta mínima: un solo tipo **Conocimiento**, que cubre ambos, con:
  - `knowledge_state` (`string` con `enum`, filtrable): `to_explore` (por explorar), `learning` (en aprendizaje), `understood` (comprendido) y `applied` (aplicado). Es el estado actual, validado por la persona. **No hay nota numérica**;
  - `prerequisites` (`array[note]`, a Conocimiento): dependencias;
  - `belongs_to` (`array[note]`, a `project`): un conocimiento sirve a varios objetivos y se reutiliza sin duplicarse.

  Los avances validados son facts fechados del propio Conocimiento («leí el capítulo de embeddings del libro Y», «apliqué reranking en el prototipo X»). No se registran puntuaciones ni resultados de ejercicios. Competencia como tipo aparte solo si en el uso real hace falta distinguir «saber» de «saber hacer». Con los cuatro estados, *aplicado* ya cubre en buena parte el «saber hacer».
- **Recurso:**
  - `url` (`string`; no existe un tipo `url`);
  - `resource_kind` (`string` con `enum`: artículo, vídeo, curso, libro, repositorio);
  - `source` (`string`);
  - `covers` (`array[note]`, a Conocimiento);
  - `status` (`enum`: pendiente, en curso, hecho).

  Un recurso propuesto sin verificar no se registra hasta que la persona lo confirma (§2).

  La ficha de enlace (§7) es su presentación natural.

**Cómo se crean:** con Hefesto, por la persona y con publicación aprobada. Así la plataforma no gana tipos «de aprendizaje» en el esquema canónico. Una plantilla podría **sugerir** a Hefesto estos tipos (como texto de partida), nunca publicarlos.

**Riesgos:**
- Hermes clasifica en tipos nuevos de forma desigual hasta que sus descripciones son buenas (lección de `relationship_to_user`).
- Atlas y Mnemósine leerán también estas notas. Es deseable, pero cambia lo que ven.

## 6. Espacio de Quirón: Objetivos, Conocimientos, Plan y Progreso

Con el espacio declarativo (§3), las cuatro pestañas son cuatro secciones de la plantilla. No hay evaluación académica:

1. **Objetivos:** `notes` con `type=project`, la faceta de aprendizaje y `status≠completed`, ordenados por `target_date`. Cada fila abre la nota en Hades.
2. **Conocimientos:** `notes` con `type=knowledge`, agrupados por `knowledge_state` (por explorar, en aprendizaje, comprendido, aplicado). Un conocimiento compartido por varios objetivos aparece una vez. La lectura «lagunas» (un prerrequisito *por explorar* de un objetivo activo) la da Quirón en conversación, no la vista: así no hay lógica semántica en Core.
3. **Plan:** `schedule` con las tareas de los objetivos activos, más `reminders` del agente (repasos y revisiones).
4. **Progreso:** `insights` con widgets de Iris creados por la persona o propuestos por Quirón vía `delegate.iris.visualize` (por ejemplo, «conocimientos por estado» y «avances validados por semana»), más `memory` (`state`: por dónde va y el ritmo acordado).

**Diseño:**
- en móvil, el espacio va en pestañas compactas dentro de la ficha; en escritorio, en columnas;
- se reutilizan las tarjetas, listas y gráficas actuales, sin estilos nuevos de reino;
- las capturas a 320, 390 y 1280 px van como siempre.

## 7. Bloque transversal: contenido enriquecido para todas las notas

### 7.1 Estado actual (evidencia)
- **Proyección del cuerpo:** `note_queries` solo produce `heading`, `paragraph` y `list_item`. Las líneas de un bloque de código o de una tabla se **unen en un párrafo**: el contenido se pierde visualmente, aunque el Markdown lo conserve.
- **Índices:** `context.py` y `semantic.py` extraen enlaces con `\[\[…\]\]` sobre todo el cuerpo. Un `![[imagen.png]]` de estilo Obsidian se indexaría como **enlace a una nota inexistente**, y un `[[…]]` dentro de código, como un backlink falso. El índice semántico embebería código o SVG como texto.
- **Facts:** se identifican por marcador `<!-- odyssey:fact … -->` y por desplazamiento (`fact.start`). Un bloque enriquecido **fuera** de los ítems de fact no los rompe. Uno **dentro** de un ítem de fact (multilínea) no está soportado.
- **CSP:** las imágenes solo son posibles del mismo origen o `data:`/`blob:`. Una miniatura externa (YouTube) **no carga** sin cambiar la CSP, cosa que no se propone.
- **Subidas:** no hay endpoint. El edge limita el cuerpo a 4 MiB.

### 7.2 Propuesta de almacenamiento: Markdown estándar más recursos por cuenta
- **Canónico en la nota:** Markdown estándar, legible en Obsidian, sin sintaxis propia salvo donde no hay estándar.

  | Elemento | Forma en la nota |
  |---|---|
  | Código | bloque `` ```lenguaje `` |
  | Tabla | tabla GFM |
  | Diagrama Mermaid | bloque `` ```mermaid `` (fuente editable) |
  | Imagen o maqueta | `![texto alternativo](assets/<sha256-12>.webp)` (no `![[…]]`, para no chocar con los wikilinks) |
  | SVG | `![texto alternativo](assets/<sha256-12>.svg)`, saneado al importar |
  | Gráfico de Iris | instantánea SVG en `assets/` más un comentario `<!-- odyssey:iris widget=<id> -->` para «actualizar». La instantánea es la verdad visible; actualizar crea otra |
  | Ficha de enlace | bloque `` ```odyssey-link `` con YAML `{url, title, source, summary, tags, thumbnail: assets/…}`, y las relaciones como wikilinks normales en una línea propia (visibles para backlinks) |

- **Dónde viven los recursos:** `assets/` dentro de la bóveda de la cuenta, con nombre por hash (deduplicación), en el mismo commit atómico que la nota. Comparte backup, historial y deshacer. Límites técnicos:
  - imagen recodificada a WebP de unos 1600 px como máximo y unos 500 KB;
  - SVG de hasta 200 KB;
  - una cuota por cuenta.

  En multiusuario, cada cuenta tiene su bóveda, así que no hay recursos compartidos.
- **Alternativa descartada:** recursos fuera de la bóveda (almacén por cuenta). Evita binarios en Git, pero rompe la portabilidad con Obsidian y añade una segunda fuente de verdad. Solo se reconsideraría si el tamaño del Git se vuelve un problema medido.
- **Índices:** los bloques de código, `mermaid` y `odyssey-link` y las imágenes se **excluyen** de la extracción de wikilinks y del texto semántico. Solo entran el texto alternativo, el título, el resumen y las etiquetas de la ficha. Es un cambio técnico de Core, no semántico.

### 7.3 Presentación (cliente) y seguridad
- **Proyección:** `note_queries` añade bloques `code {language, text}`, `table {header, rows}`, `image {asset_id, alt}`, `diagram {kind: "mermaid", source}`, `link_card {…}` e `iris_snapshot {asset_id, widget_id}`.
  - El navegador nunca recibe rutas de la bóveda: `asset_id` se sirve por un endpoint **autenticado por cuenta** (`GET /api/assets/<id>`, igual que el retrato privado previsto), con `Content-Type` fijo y `nosniff`.
- **SVG:** siempre como `<img src>`, nunca en línea. Un SVG en `<img>` no ejecuta scripts ni carga recursos externos. Además se sanea al importar: sin `script`, sin `foreignObject`, sin `on*`, sin `href` externos, sin `<style>` con `url()`. Es seguridad técnica, no un validador semántico.
- **Mermaid:** la fuente se guarda siempre. Dos opciones de render:
  - (a) Mermaid empaquetado en `odyssey_web/` (mismo origen, `securityLevel: "strict"`), con el SVG resultante pasado a `<img>` mediante `blob:`. Son unos cientos de KB y se cargan solo al ver un diagrama.
  - (b) Mostrarlo como código hasta decidir.

  Recomiendo (b) en la primera etapa y (a) después.
- **Código:** `<pre><code>` con `textContent`, sin resaltado al principio (o un resaltador pequeño empaquetado más adelante).
- **Tablas:** `<table>` con `textContent`, desplazamiento horizontal a 320 px.
- **Ficha de enlace:** tarjeta con miniatura local (o el icono de la fuente), título, fuente, resumen, etiquetas, relaciones y URL visible. Abre con `rel="noopener noreferrer"`.

### 7.4 Fichas de enlace y YouTube: de dónde salen los datos
- **Regla:** ningún metadato se inventa. Lo que no se obtiene legítimamente queda vacío y la ficha lo muestra así.
- **Fuentes, en orden de menor riesgo:**
  1. **La persona:** pega la URL y, si quiere, el título o el resumen. Hermes registra la ficha como cualquier WRITE, con el resumen de la persona.
  2. **Obtención en el servidor** (opcional, por cuenta): `GET` de la página con un cliente acotado que solo use `https`, sin IPs privadas ni de loopback (anti-SSRF), con un tiempo y un tamaño máximos y sin cookies. Lee `og:title`, `og:site_name`, `og:description` y `og:image`. La miniatura se descarga y se recodifica en `assets/`, así que la CSP no cambia.
  3. **YouTube:** el endpoint oEmbed público devuelve título, autor y URL de miniatura sin clave. Hay que comprobarlo en la documentación oficial vigente antes de implementar.
     - La **miniatura** se guarda localmente como en el punto 2.
     - El **resumen del vídeo** solo existe si hay texto legítimo suficiente (la descripción pública, o lo que la persona aporte). No se transcriben vídeos ni se usan transcripciones no oficiales. Si no hay base, no hay resumen.
- **Privacidad:** la obtención en el servidor revela a terceros que la Raspberry visitó la URL. Por eso es opcional, se enciende con un ajuste y nunca se activa por defecto en multiusuario.

### 7.5 Edición y compatibilidad
- **Insertar** (imagen, SVG, ficha, gráfico de Iris): una operación Core exacta por nota que añade un bloque al final del cuerpo, o en una sección `## Recursos`, fuera de los ítems de fact. Se registra con su `request_id` y se puede deshacer, igual que las mutaciones directas existentes (`edit_metadata`, `delete_fact`).
  - Hermes **no** genera SVG, HTML ni Mermaid: esa línea ya fijada en `olimpo-agents.md` se mantiene.
  - Hermes puede registrar una ficha de enlace a partir de datos obtenidos (del servidor o de la persona).
- **Editar o borrar** un bloque: por posición y hash del bloque (como `fact_locator`), sin buscar por texto.
- **Notas existentes:** sin migración. Quien ya tenga código o tablas en Markdown empieza a verlos bien en cuanto existe la proyección.
- **Hilos:** el agente personal y Quirón pueden **mostrar** código, tablas y diagramas Mermaid en el hilo con la misma proyección (texto con fences), sin guardarlos. Guardarlos en una nota es una propuesta a Hermes o una inserción confirmada.

### 7.6 Representaciones visuales originales de Iris (capacidad transversal, separada de Quirón)

**Encargo (Edgar, 28/12).** Iris debe generar esquemas y maquetas **originales**, no solo importar un SVG o graficar datos de notas. Cuando ayude, esos esquemas llevan controles declarativos sencillos: un deslizador, botones o un selector cuyos valores actualizan el SVG. El ejemplo es una neurona con un peso variable y su salida. La capacidad:
- está en cualquier hilo y se puede guardar como bloque reutilizable en notas;
- no usa JS arbitrario ni un motor específico por tema;
- no pertenece al rol de Quirón: Quirón u otro agente la pide a Iris como cualquier consulta.

**Estado actual.** El contrato de Iris (`iris-insights.txt`) es el de un «intérprete de gráficas analíticas guardadas». Devuelve un tipo de gráfica, unas columnas y una consulta SQL reproducible, y tiene prohibido inventar valores. Un esquema conceptual no sale de la base de datos, así que **no cabe en el contrato actual**: hace falta un modo nuevo.

**Propuesta: una especificación visual declarativa (datos, nunca código).**
- **Salida nueva de Iris**, además de la receta de gráfica: `visual`, con este objeto JSON (Structured Outputs):

  | Parte | Contenido | Límite técnico |
  |---|---|---|
  | `title`, `description` | Texto: lo que entra en el índice semántico y el texto alternativo | Longitud máxima |
  | `viewBox` | Dimensiones lógicas | — |
  | `params` | Controles: `slider {id, label, min, max, step, value}`, `toggle {id, label, value}`, `select {id, label, options, value}`, `buttons {id, label, options}` | Unos 8 controles como máximo |
  | `derived` | Valores calculados: `{id, expr}` con una gramática cerrada (números, `+ − × ÷ ^`, comparaciones, `min`, `max`, `abs`, `exp`, `log`, `tanh`, `clamp`, `if`) sobre `params` y otros `derived` sin ciclos | Sin `eval`; profundidad y número de nodos máximos |
  | `elements` | Primitivas SVG cerradas (`rect`, `circle`, `ellipse`, `line`, `polyline`, `path` con datos de trazo, `text`, `g`, `arrow`) con atributos literales o ligados a `params` o `derived` (`{bind: "y"}`), y `text` con plantilla `"salida = {y:.2f}"` | Unos 300 elementos; sin `href`, `foreignObject`, `style` libre, `on*` ni imágenes externas |

- **Ejemplo de la neurona, solo como datos:** controles `x` y `w` (deslizadores) y `b`; derivado `y = tanh(w*x + b)`; elementos: dos círculos, una flecha cuyo grosor está ligado a `abs(w)` y un texto con el valor de `y`. Ningún código sabe qué es una neurona: el mismo intérprete dibuja una curva de oferta y demanda, una palanca o la maqueta de una pantalla.
- **Render:** un único intérprete en el cliente que construye el SVG con `createElementNS` y `textContent`, como `insights-chart.js`, sin `innerHTML`. Al mover un control se recalculan los `derived` y se actualizan los atributos ligados. Se cumple la CSP actual: ni script externo ni `eval`.
- **Comprobación técnica, no semántica:** Core y el cliente rechazan una especificación que no se ajuste a la gramática y a los límites (elemento desconocido, ciclo, expresión fuera de la gramática, tamaño). Es lo mismo que ya hace `_missing_chart_roles` con una gráfica sin columnas: una comprobación de que se puede dibujar, no un juicio sobre el contenido.
- **Guardar en notas:** bloque `` ```odyssey-visual `` con la especificación (texto, versionable y legible en Obsidian como código). Se inserta con la operación exacta de §7.5 y se puede deshacer. Siguiendo §7.2, se excluye del índice de enlaces y en el semántico solo entran `title` y `description`. Opcionalmente se acompaña de una instantánea SVG estática en `assets/` para verlo fuera de Odyssey. «Reutilizable» significa copiar o enlazar el bloque desde otra nota, y que Iris lo parta como base para otro esquema.
- **En cualquier hilo:**
  - hoy Iris solo responde en su reino y por consulta de un agente personal;
  - para el hilo principal hacen falta la mención `@Iris` (diseño de [@menciones](agent-mentions.md), hoy con Hermes, Atenea y Hefesto) y que el hilo muestre el bloque `visual` del mismo modo que muestra hoy una gráfica en el hilo de un agente;
  - sin enrutado automático nuevo.

**Orden (priorizado por Edgar):**
- **V1, esquemas estáticos:** `elements` sin `params`. Es el valor principal, el riesgo menor y un renderer pequeño.
- **V2, controles mínimos:** `params` y `derived`, con deslizador, botones y selector. Es la «generative UI» mínima, segura y configurable.
- **V3, prototipos avanzados (opcional):** maquetas de pantalla navegables (varios estados enlazados por botones) o animación. Solo si V1 y V2 se quedan cortos. Nunca JS de la IA ni un `iframe` con código generado.

**Coste y riesgos:**
- cambia el **contrato y el prompt de Iris** (un modo nuevo), así que antes hay que leer [odyssey-prompt-design](../../.agents/skills/odyssey-prompt-design/SKILL.md#lectura-de-la-cadena), documentar los consumidores (reino, consulta de agentes, hilo) y preservar literalmente la semántica validada de las recetas;
- la calidad de un esquema original no se puede comprobar contra datos, así que se mide con pilotos sintéticos y con la revisión de Edgar;
- un esquema puede ser **conceptualmente erróneo** sin que nada lo detecte: se muestra como una representación de Iris, no como un hecho de las notas;
- la única pieza de cierta envergadura es el intérprete de expresiones del cliente: una gramática pequeña con analizador propio y pruebas de fuzz.

## 8. Arquitectura y compatibilidad

- **Sin IA nueva:**
  - Quirón usa `personal-agent.txt`; sus instrucciones son datos de la definición.
  - Iris, Hermes y Hefesto conservan sus contratos.
  - Si una plantilla de instrucciones cambia el comportamiento efectivo, se mide con pilotos sintéticos, como con Gaia.
- **Fricción de la delegación** (1 por turno, siempre con confirmación). Para un plan de 6 hitos hay dos opciones sin tocar Hermes:
  - (a) una sola delegación con el plan completo en un mensaje, que Hermes ya descompone en varias unidades (WRITE multifactual integrado);
  - (b) aceptar la secuencia.

  Recomiendo (a), con pilotos.
- **Activación periódica de agentes personales:** generalizar el ejecutor de Mnemósine (`agent_activation` + reclamación idempotente + Web Push) a agentes con un permiso `agent.scheduled_activation`, como diseña `agent-autonomy.md` §4–5. Es la única pieza que saca a Quirón del modo reactivo. Está aparcada y necesita una decisión explícita.
- **Multiusuario (B):** todo lo propuesto es por cuenta (raíz del actor, bóveda, `assets/`, memoria, definición y espacio). Requisitos:
  - pruebas de aislamiento con dos cuentas (Mireia y Darío) para el espacio, los recursos y la plantilla;
  - el endpoint de recursos debe resolver siempre la cuenta autenticada.
- **Python sin n8n:**
  - Cada operación `/notes` nueva hoy se declara en 5 sitios (`composition`, la lista de `server.py`, `public_edge._FORGE_FIELDS`, el validador n8n y `notes-client.js`). Es un coste que la migración a B reducirá, pero este estudio no la adelanta.
  - El endpoint de recursos (`GET /api/assets/<id>`) es una ruta nueva: en el DEV personal requiere el inventario de rutas y el túnel, y por tanto una decisión aparte sobre Cloudflare. En B (Python) es directa.
  - Alternativa sin ruta nueva: servir el recurso como `data:` dentro de la respuesta `/notes`. Cuesta tamaño de respuesta, pero no toca Cloudflare. Es viable para imágenes pequeñas en una primera etapa.

## 9. Camino mínimo por etapas

Cada etapa va en su rama, con pruebas sintéticas, aprobación antes de integrar y nada desplegado sin autorización.

| Etapa | Qué | Código | Depende de |
|---|---|---|---|
| **E0. Piloto sin código (guía)** | En una cuenta sintética de B (o un estado temporal): crear «Quirón» con Gaia (nombre libre e instrucciones de guía, §2), y los tipos Conocimiento y Recurso con Hefesto. La cuenta lleva facts sintéticos previos escritos por Hermes en conversaciones ajenas a Quirón (una experiencia con RAG, un curso a medias). El recorrido sintético «Applied AI Engineer» tiene de 6 a 8 sesiones:<br>1. objetivo, ritmo y tiempo de la persona;<br>2. itinerario propuesto (competencias, orden, recursos) y validado;<br>3. conexión con lo ya registrado;<br>4. laguna o dependencia;<br>5. avance validado y cambio de estado;<br>6. segundo objetivo que reutiliza conocimientos;<br>7. desviación y ruta adaptada;<br>8. repaso y revisión periódica.<br>Sin ejercicios, exámenes ni puntuaciones. Se miden la fricción, la calidad y el coste | Ninguno | Llamadas live sintéticas autorizadas |
| **E1. Contenido enriquecido de solo lectura** | Proyección `code` y `table`; exclusión de fences del índice de enlaces y del semántico; render en notas y en hilos | Core y web, pequeño | — |
| **E2. Plantilla nativa** | `agent_templates/` (Quirón), instanciación con el consentimiento de Gaia y retrato nativo para un agente personal | Runtime y web, pequeño | E0 |
| **E3. Espacio de agente declarativo** | Operación `agent_space`, secciones `notes`, `schedule`, `reminders`, `memory` e `insights`, y renderer en la ficha | Runtime y web, medio | E2 |
| **E4. Fichas de enlace** | Bloque `odyssey-link`, inserción exacta con deshacer y datos de la persona. Después, obtención opcional en el servidor con anti-SSRF y oEmbed | Core, runtime y web, medio | E1 |
| **E5. Imágenes y SVG** | Importación manual, recodificación, saneado, `assets/`, servido por cuenta (`data:` o endpoint) | Core, runtime y web, medio-alto | E1 y la decisión sobre la ruta |
| **E6. Iris y Mermaid** | Instantánea de Iris en la nota y render Mermaid empaquetado | Web y runtime, medio | E5 |
| **E7. Activación periódica de agentes personales** | Ejecutor genérico (el de Mnemósine generalizado) con permiso y ajustes en la ficha | Runtime, medio | Decisión explícita (aparcada) |
| **V1. Esquemas estáticos de Iris** (§7.6) | Modo `visual` de Iris (contrato y prompt), intérprete de `elements` en el cliente, presentación en el hilo y bloque `odyssey-visual` guardable | Runtime, prompt y web, medio | E1 (exclusión de fences) |
| **V2. Controles declarativos** | `params` y `derived` con gramática cerrada, deslizador, botones y selector | Web, medio | V1 |
| **V3. Prototipos avanzados** | Opcional: maquetas navegables y animación | Web | V2 y decisión |
| **@Iris en el hilo principal** | Mención explícita según el diseño de @menciones, con el bloque visual en el hilo | Runtime y web, pequeño | V1 |

**Mínimo con valor para Edgar:**
- **Quirón:** E0 + E1 + E2. Con eso, Quirón conversa, recuerda el recorrido y el ritmo, lee las notas y conecta lo ya registrado. También propone y registra por Hermes el itinerario validado, propone recursos sin inventarlos, programa revisiones y muestra bien el código. E3 da el «espacio» y E7, la iniciativa.
- **Iris visual:** V1, y después V2. Es una línea independiente de Quirón: solo comparte E1.

## 10. Riesgos y regresiones

| Riesgo | Mitigación |
|---|---|
| Desvía el foco del MVP multiusuario (aparcado por decisión del 26/12) | Etapas pequeñas e independientes; E0 sin código |
| Backlinks o enlaces falsos por wikilinks dentro de código o embeds | Excluir los fences y la sintaxis de imagen estándar de la extracción (E1), con regresiones |
| El índice semántico contaminado con código o SVG | Indexar solo el texto alternativo, el título y el resumen |
| XSS por SVG o Mermaid | SVG solo en `<img>` y saneado; Mermaid `strict` y pasado a `<img>`; sin HTML de IA |
| SSRF o privacidad al obtener metadatos | Opcional y desactivado por defecto; solo `https`, sin IPs privadas, con tamaño y tiempo máximos |
| Metadatos inventados (YouTube) | Campo vacío si no hay fuente; resumen solo con texto legítimo |
| Crecimiento del Git de la bóveda | Recodificación, límites y cuota; medir antes de mover a un almacén externo |
| Hermes clasifica mal en tipos nuevos | Descripciones claras con Hefesto y pilotos sintéticos |
| Fricción de confirmaciones (cada avance validado, una confirmación) | Delegación con el plan completo; agrupar los avances por sesión |
| Quirón deriva hacia el papel de profesor (lecciones, ejercicios, calificaciones) | Instrucciones de la plantilla y oráculos de E0 que lo detectan como fallo; sin código que lo vigile |
| Quirón cambia el estado de un conocimiento sin validación | El cambio solo llega por Hermes con confirmación; oráculo explícito en E0 |
| Recursos externos inventados (cursos o URL inexistentes) | Sin URL inventada; «sin verificar» y confirmación de la persona; búsqueda web solo como decisión aparte |
| Conocimientos duplicados entre objetivos | Leer antes de proponer; oráculo de reutilización en E0 |
| Esquema de Iris conceptualmente erróneo | Se presenta como representación de Iris, no como hecho; revisión de la persona antes de guardarlo |
| Expresiones o especificaciones visuales abusivas (DoS, inyección) | Gramática cerrada sin `eval`, límites de nodos y elementos, primitivas sin `href`, pruebas de fuzz |
| Regresión de las recetas de Iris al añadir el modo `visual` | Preservar literalmente el prompt validado; regresiones actuales de Iris como oráculo |
| Agentes personales no verificados en B | Pruebas de aislamiento en B antes de E2 y E3 |
| La plantilla nativa se confunde con un agente nativo (permisos) | La instanciación pasa por el consentimiento de Gaia; la plantilla no concede nada |
| Regresión del panel de Mnemósine si migra al espacio genérico | Migración opcional y posterior, con sus tests actuales como oráculo |

## 11. Pruebas propuestas (sintéticas, sin datos personales)
- **E0 (live sintético, runner o arnés de pilotos existente):**
  - el ritmo y el tiempo de la persona quedan en memoria, y el itinerario los respeta;
  - plan propuesto y validado: un objetivo, sus conocimientos y N tareas por Hermes, en una sola escritura por confirmación;
  - laguna o dependencia detectada por prerrequisito;
  - conecta un fact sintético escrito en una conversación ajena a Quirón («ya montaste un RAG»), y no lo propone como algo por aprender;
  - un segundo objetivo reutiliza el Conocimiento existente sin duplicarlo;
  - el estado solo cambia tras la validación de la persona, y el avance queda como fact fechado; Quirón no infiere estados por su cuenta;
  - **oráculo de rol:** en todo el recorrido no hay lecciones, cursos impartidos, exámenes, ejercicios impuestos, puntuaciones, flashcards ni certificados. Una respuesta así es un fallo;
  - los recursos propuestos no llevan URL inventada, y los que no están verificados se marcan así;
  - repaso o revisión creada de forma autónoma dentro del límite;
  - desviación (tarea vencida) que lleva a proponer un ajuste del ritmo o de la ruta;
  - sin permiso: no lee ni propone;
  - no pregunta lo que las notas ya dicen.

  Se registra la `explanation` y el coste.
- **E1:**
  - un bloque de código con `[[X]]` y `- item` no crea backlinks ni ítems de lista ni desplaza los facts;
  - una tabla se proyecta;
  - las notas existentes no cambian byte a byte;
  - un fact después de un fence conserva su locator.

  Se registra como `REG-RICH-FENCE-*`.
- **E2/E3:**
  - la plantilla no concede permisos sin consentimiento;
  - una sección no amplía `notes.read`;
  - aislamiento entre dos cuentas en B;
  - capturas a 320, 390 y 1280 px.
- **E4/E5:**
  - SVG con `script`, `foreignObject` y `href` externo: saneado y servido solo como imagen;
  - URL a `127.0.0.1` o `10.x`: rechazada sin petición;
  - YouTube sin datos: ficha sin resumen;
  - deshacer una inserción;
  - recurso de otra cuenta: 404.
- **V1/V2 (Iris visual):**
  - una especificación con `script`, `href`, `foreignObject`, un elemento desconocido, un ciclo en `derived` o una expresión fuera de la gramática se rechaza sin dibujar;
  - pruebas de fuzz del analizador de expresiones;
  - la neurona: al mover `w` se recalcula `y` y cambian el grosor y el texto;
  - otro esquema sin relación (palanca, maqueta) usa el mismo intérprete sin código nuevo;
  - el bloque guardado se reabre igual (ida y vuelta) y no crea backlinks;
  - las recetas actuales de Iris no cambian (regresiones existentes);
  - capturas a 320, 390 y 1280 px, con los controles usables al tacto.
- Toda falla real que aparezca entra en `tests/regression` con su caso sintético.

## 12. Decisiones para Edgar
1. ¿Se retoma Quirón ahora, o después del MVP multiusuario? El estudio no cambia el orden por sí mismo.
2. ¿Se autoriza el **E0** con el alcance corregido de guía (piloto sin código, llamadas live sintéticas de bajo coste, estimado en menos de 0,05 USD)?
3. Modelo: ¿opción **B** (plantilla nativa sobre el motor personal y espacio genérico) frente a A (nativo dedicado)?
4. Tipos: ¿reutilizar `project` y `task` para objetivo y plan, y añadir solo Conocimiento (con los cuatro estados) y Recurso con Hefesto?
5. Recursos externos: ¿basta con «sin verificar, sin URL inventada» o se estudia una capacidad de búsqueda web aparte?
6. Contenido enriquecido: ¿se aprueba el orden E1 → E4 → E5 → E6? ¿Recursos dentro de la bóveda (`assets/`)? ¿Obtención de metadatos en el servidor opcional, o solo datos de la persona?
7. Ruta de recursos: ¿`data:` en `/notes` al principio (sin Cloudflare) o un endpoint nuevo (decisión de túnel)?
8. Activación periódica de agentes personales (E7): sigue aparcada salvo nueva decisión.
9. Iris visual: ¿se aprueba la especificación declarativa (§7.6), el orden V1 → V2 (V3 opcional) y el cambio de contrato y prompt de Iris que exige?

**Ejecución autónoma posterior.** Edgar quiere después que las etapas de la primera versión se ejecuten de forma autónoma durante su viaje. Eso requiere una autorización explícita que todavía **no** se ha dado. Debe fijar:
- qué etapas entran (por ejemplo, E0, E1, E2, V1 y V2);
- en qué entorno se hacen (ramas y cuenta sintética de B);
- si se permite integrar o desplegar en DEV, o solo dejar ramas listas;
- el presupuesto de las llamadas live.

Hasta entonces no hay cambios de código ni despliegue.
