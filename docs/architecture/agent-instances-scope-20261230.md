# Varias instancias de un agente nativo y ámbito por referencias a notas (diagnóstico y propuesta, 30/12/2026)

Estado: **implementada la propuesta A en la rama `feat/agent-instances-177-20261230`, pendiente de revisión** (sin merge ni despliegue). Base: `dev` af9f81ae. Sin llamadas IA.

Decisiones de Edgar (30/12, comentario de #177):
- propuesta A con una única raíz por instancia: una nota existente, o un objetivo nuevo propuesto en la conversación y creado solo con la confirmación de la persona (delegación existente a Hermes);
- alias opcional, con una etiqueta de ámbito inequívoca también sin alias;
- Olimpo agrupa las instancias por arquetipo;
- hilos asociados a la instancia, con varios posibles;
- arquetipo + ámbito en el chat, las propuestas y las notificaciones;
- se siguen los prerrequisitos de los conocimientos.

Lo implementado, en breve:
- `ProgressReader.related/relation_sources/scope` (recorrido compartido con el progreso) y `NotesQueryService.reference_scope/summaries`;
- `scope` en la plantilla (`root_types`, `also`);
- `alias` y `scope` en el registro de la instancia (`personal_agents.set_instance`, `instance_labels`), con la operación `agent_instance` y `gaia_save.instance`;
- espacio, contexto del turno y activación periódica filtrados por el ámbito;
- hilos `agent-<id>` y `agent-<id>_<n>`;
- `agent_thread` en la lista de conversaciones y `title` en el aviso push;
- una frase del prompt del agente personal que describe `scope`.

Pruebas: `tests/runtime/test_agent_instances.py` y la tabla de `tests/regression/README.md`.

Revisión crítica (30/12, segundo commit de la rama):
- un fallo de lectura del ámbito lo deja «no disponible», sin romper el chat ni el espacio;
- las etiquetas solo leen las notas raíz, por el índice (`NotesQueryService.summaries` reutiliza `_grounded_notes_by_id`, como `reference_summaries`);
- el borrador de una plantilla toma el idioma de la página, y la plantilla se muestra en ese idioma solo para la presentación (`personal_agents.presented`);
- el servidor envía `scope_label` aparte de `label`.

Desde el principio acordado el 30/12 (abajo), el recorrido del ámbito ya no lee la bóveda entera.

Revisión del PR #191 (30/12):
- una mención compartida por varios agentes propios espera a que la persona elija entre las sugerencias;
- las exclusiones guardadas se conservan;
- las notas ilegibles se dejan fuera de los candidatos de raíz y se cuentan;
- sin índice, el ámbito queda «no disponible» y los candidatos «no se pueden listar»;
- la instancia elegida en una mención ambigua vale solo mientras la mención la nombra.

Principio de lectura del ámbito (acordado por Edgar el 30/12, tras R1–R3 de la revisión final; sustituye a las reglas de tolerancia anteriores):
- **El ámbito es foco, no acceso.** Los permisos son siempre independientes: el ámbito llega al agente solo con `notes.read` y no amplía nada.
- **Solo se lee lo alcanzado.** `NotesQueryService.reference_scope` parte de la raíz y sigue las relaciones declaradas (`ProgressReader.scope`). Lee cada nota alcanzada a través del índice, desde Markdown, como `_grounded_notes_by_id`. Toma las relaciones entrantes de la proyección `properties` del índice (`_IndexedGraph`). Una nota que no se alcanza no afecta al ámbito.
- **`root_unavailable`** (`reason`: `missing`, `invalid` o `index_behind`; `root_ref` con lo que el índice registró de la raíz). La persona puede elegir otra raíz y el ámbito nuevo funciona en el acto. Lo guardado no se toca hasta que la persona guarde un cambio.
- **`partial`:**
  - una nota alcanzada cuyo archivo existe pero no se puede leer o validar aparece en `unreadable` con el nombre y el tipo que registró el índice;
  - el progreso que depende de ella es `unknown` (`ProgressReader`, igual que `cycle`), nunca un valor calculado con el resto;
  - Core es el único responsable de reconciliar el índice con la bóveda (refresco tras cada escritura, al arrancar e `index_reconciliation_required`; opción A acordada el 30/12). El ámbito reutiliza el índice como grafo y comprueba cada nota alcanzada contra su Markdown, sin mecanismos propios de búsqueda ni de reconciliación:
    - una nota cambiada desde que se indexó se lee en su estado actual (`stale`, ámbito `partial`), y una relación entrante que su Markdown ya no contiene no se sigue;
    - una nota cuyo archivo ya no está en su ruta indexada, o cuya ruta tiene ahora otra nota, es `unreadable` con motivo `index_behind`, y el progreso que depende de ella es «desconocido»; si es la raíz, el estado es `root_unavailable` (`index_behind`), con aviso de que volverá al reconciliarse el índice y la opción de elegir otra raíz;
    - una nota que el índice aún no tiene no existe para el ámbito hasta la reconciliación (la misma frescura que los feeds);
  - una nota excluida que después no se puede leer sigue excluida, no aparece como ilegible;
- **`unavailable`**: solo si el propio índice no se puede leer. No se ofrece reemplazar la raíz.
- **Lo que no se infiere:** no se usa el contenido de una nota rota ni se suponen relaciones guardadas solo en ella.
- **Retirado:**
  - la lectura completa tolerante (`_grounded_vault_notes(unreadable)`);
  - `_is_unreadable`, la raíz adivinada por la ruta;
  - el fallo ante cualquier nota ilegible;
  - la segunda lectura de la raíz en `_instance_scope`;
  - los estados `root_unreadable` y `root_missing` del ámbito.
- Las etiquetas y la comprobación de la raíz leen las raíces igual que el ámbito (`NotesQueryService.scope_notes`, una lectura por fila del índice, sin recorrer la bóveda). Con la raíz no disponible, la ficha no preselecciona nada, y guardar sin elegir no cambia nada.
- **Sin cambios:** `ProgressReader` sin grafo (navegador de notas, progreso de Quirón) mantiene su semántica.
- **Medido con fixture sintética en la Raspberry** (versión final, árbol de 30 notas, mediana de 7 lecturas): 87 → 13 ms con 300 notas y 432 → 21 ms con 1500. El resultado coincide con la lectura completa (miembros, exclusiones y progreso) en el árbol y en la fixture con ciclo: 0 diferencias.
- **Fuera de alcance:** el bloqueo global preexistente por una nota inválida (indexación, feeds y Hades fallan de forma cerrada) queda registrado aparte como issue de Core.

## 1. Pregunta

¿Puede una persona tener varias instancias de un agente nativo, por ejemplo un Quirón por cada objetivo de aprendizaje? Cada instancia tendría:
- un alias opcional;
- memoria, conversación y seguimiento propios;
- un ámbito definido por un objetivo raíz, con sus subobjetivos y conocimientos descubiertos por enlaces pertinentes, sin recorrer todo el grafo y sin seguir objetivos ajenos.

El ámbito es distinto de los permisos y nunca los amplía.

## 2. Diagnóstico del código (qué existe y qué falta)

### 2.1 Ya es por instancia (clave `agent_id`); no hace falta duplicar nada

| Pieza | Dónde | Clave |
|---|---|---|
| Registro del agente (definición, permisos, consentimiento, historial, activación, `type_bindings`) | `odyssey_runtime/personal_agents.py` (`_agent_path`) | `personal-agents/<ws>/agents/<agent_id>.json` |
| Memoria propia | `odyssey_runtime/agent_memory.py` (`_path`) | `agent-memory/<ws>/<agent_id>.json` |
| Conversación | `odyssey_runtime/agent_chat.py` (`thread_id`) | hilo `agent-<agent_id>` |
| Diario de acciones y propuestas, límites diarios por capacidad | `agent_chat.py` (`_journal_path`, `used_today`) | `agent-actions/<ws>/<agent_id>.json` |
| Recordatorios propios | `composition._agent_own_reminders` | `created_by` = agente |
| Activación periódica | `agent_activation.activation_key` y el ejecutor de `composition.py`, que recorre `list_agents` | `activation:<agent_id>:<instante>` |
| Borrado | `personal_agents.delete_agent` | solo memoria y diario de esa instancia; las notas no se tocan |

### 2.2 Lo que impide hoy varias instancias

- `personal_agents.begin_draft` rechaza una segunda activación con «this native agent is already active» cuando ya existe un agente con el mismo `template_id`. Es la **única** restricción del servidor.
- En la web (`odyssey_web/notes.js`):
  - `PERSONAL_AGENTS` fija `quiron` en el código;
  - Olimpo oculta la tarjeta de la plantilla en cuanto existe una instancia;
  - sin embargo, `olimpo_agents` ya devuelve `templates` desde el servidor.

### 2.3 Lo que no existe: el ámbito

- **Espacio del agente** (`composition._agent_space`):
  - cada sección `notes` lista **todas** las notas del tipo (feed, hasta 40);
  - `_relate_space_sections` solo filtra a un salto entre secciones (`related_to`).
  - No hay raíz, ni exclusiones, ni cierre acotado.
- **Contexto del turno** (`agent_chat.turn_context`): recibe la ficha, los permisos, la memoria y el historial, pero ninguna noción de foco. Las lecturas (`notes.read`) buscan en toda la cuenta.
- **Alias:** no existe. El nombre de una plantilla nativa es fijo desde #170, porque la definición se muestra en solo lectura.

### 2.4 Lo reutilizable para el ámbito

- **Relaciones pertinentes declaradas en el NoteSchema canónico**, en `constraints.progress.sources` (`odyssey_core/property_progress.py`):
  - `goal.goal_progress`: `task` por `tasks` (saliente) y `goal` por `parent_goal` (entrante, recursivo a través de su propio progreso);
  - `goal.knowledge_progress`: `knowledge` por `goals` (entrante).
- `ProgressReader` ya recorre esas fuentes de forma determinista, con índice de entrantes y detección de ciclos.
- `knowledge.prerequisites` (de conocimiento a conocimiento) no forma parte del progreso.

## 3. Propuesta mínima recomendada (A)

### 3.1 Instancias

- Quitar la restricción de unicidad de `begin_draft`:
  - cada activación crea un `agent_id` nuevo, con su propio consentimiento explícito de permisos;
  - una instancia nueva no hereda los permisos de otra.
- Añadir un campo opcional `alias` (≤ 40 caracteres) en el registro, con un setter que siga el patrón existente (`set_activation`, `set_type_bindings`: revisión e idempotencia).
  - La ficha muestra «Quirón · <alias>».
  - La definición sigue fija.

### 3.2 Ámbito (dato de la instancia, no permiso)

```json
"scope": {"root": "<note_id>", "exclude": ["<note_id>", ...]}
```

- **Cierre determinista** (Core, sin IA), calculado al leer y nunca almacenado:
  1. se parte de `root`;
  2. se siguen las relaciones que el **NoteSchema ya declara** en las fuentes de progreso por relaciones del tipo de la raíz, recursivamente por las fuentes que son a su vez `progress`;
  3. se cortan las ramas de `exclude`;
  4. se limita a N notas, informando de lo omitido.
- **Función de recorrido:** se extrae de `ProgressReader` y la comparten el progreso y el ámbito (refactor, no copia).
- **Plantilla:** solo declara qué tipos admite como raíz, `"scope": {"root_types": ["goal"]}`, y opcionalmente relaciones extra (`"also": [{"type": "knowledge", "property": "prerequisites", "direction": "outgoing"}]`), con la misma forma de fuente.
  - Nada específico de Quirón en el código.
- **Objetivos ajenos:**
  - un objetivo que no cuelga de la raíz no entra en el ámbito;
  - uno que sí cuelga se puede excluir con `exclude`;
  - una nota compartida entre dos raíces aparece en las dos instancias (es la misma nota de la persona).
- **Espacio:** con `scope`, las secciones `notes` y `schedule` muestran solo notas del cierre.
  - `related_to` sigue igual.
  - Sin `scope`, todo funciona como hoy.
- **Contexto del turno y de la activación periódica:**
  - se añade `scope` (raíz y notas del cierre, acotadas) **solo si la instancia tiene `notes.read`**;
  - sin ese permiso, el agente no recibe contenido de notas por el ámbito;
  - las lecturas siguen gobernadas por `notes.read`;
  - el ámbito orienta el seguimiento y no restringe ni amplía el acceso.
- **Estados de aprendizaje y plan:**
  - `knowledge_state` y el progreso son propiedades de las notas, compartidas y correctas, porque son el conocimiento de la persona;
  - el plan (sección `schedule`) y la memoria de progreso son de cada instancia.

### 3.3 UX

- **Olimpo:**
  - las tarjetas de plantilla salen de `templates` del servidor (se elimina `PERSONAL_AGENTS` fijo en la web);
  - la tarjeta sigue disponible tras activar, con la acción «Añadir otra instancia»;
  - cada instancia muestra su alias.
- **Activación:**
  - la ficha fija y los permisos con consentimiento, como hoy;
  - un paso «Objetivo raíz» para elegir un objetivo existente (lista de notas del tipo raíz) o definir uno nuevo;
  - el alias es opcional.
- **Objetivo raíz nuevo:** se crea por la ruta existente de creación de nota confirmada por la persona. El agente no escribe notas.
- **Configuración de la instancia:** cambiar raíz, exclusiones y alias. La actividad periódica se configura por instancia, como hoy.

### 3.4 Migración

- Una instancia existente sin `scope` conserva su comportamiento actual (toda la cuenta) y sus datos: memoria, hilo, diario y activación siguen por `agent_id`, sin reescribir nada.
- La ficha ofrece una vez «Elegir objetivo raíz». No se infiere ninguna raíz automáticamente.

## 4. Alternativas

| | Idea | A favor | En contra |
|---|---|---|---|
| **A (recomendada)** | Ámbito como foco: raíz, cierre por relaciones del NoteSchema y exclusiones. Lecturas según `notes.read` | Reutiliza progreso, espacio y permisos; determinista; cambio pequeño; migración nula | No aísla lecturas: el agente puede mencionar notas fuera del ámbito si las busca |
| B | Ámbito también como restricción de lectura (herramientas limitadas al cierre) | Aislamiento fuerte entre instancias | Rompe «conectar lo que ya sabes o has vivido»; filtros en cada herramienta de lectura; riesgo de contexto pobre |
| C | Ámbito decidido por la IA en cada turno (memoria o propuestas) | Flexible, encuentra relaciones no declaradas | No determinista; sin garantía de exclusión; tentación de validadores. Encaja solo como complemento: el agente **propone** añadir una nota y la persona confirma |
| D | Espacio o workspace separado por instancia | Aislamiento total | Duplica notas y estructuras; descartada |

## 5. Riesgos

- **Carga agregada:** N instancias multiplican los recordatorios y las activaciones permitidos, porque los límites son por instancia. Cada instancia exige su propio consentimiento, sin ampliación implícita. La UX debe mostrar cuántas instancias activas hay. No se propone un tope nuevo ni un gate.
- **Grafo mal enlazado:** subobjetivos sin `parent_goal` quedan fuera del ámbito. Se mitiga con la propuesta confirmada de la alternativa C y mostrando las notas omitidas.
- **Ámbitos solapados:** dos instancias pueden comentar la misma nota compartida. Es aceptable y explicable.
- **Identidad visual:** varias tarjetas con el mismo retrato. El alias es obligatorio de facto cuando hay más de una instancia (propuesta de UX, no validación).
- **Cumplimiento del foco:** que el modelo respete el foco es semántico; se evalúa con regresión live autorizada, no con un validador.

## 6. Pruebas

**Offline (runtime):**
- segunda activación de la misma plantilla;
- aislamiento de hilo, memoria, diario y claves de activación;
- cierre del ámbito: recursión, ciclos, exclusiones, límite, raíz ausente o de tipo no admitido;
- espacio filtrado;
- `notes.read` desactivado implica ningún contenido por ámbito;
- fijar ámbito o alias no altera permisos, consentimiento ni historial;
- una instancia heredada sin `scope` se ve igual que hoy;
- borrar una instancia no afecta a otra.

**Offline (web):**
- plantillas desde el servidor;
- «Añadir otra instancia»;
- alias;
- selector de raíz.

**Regresión sintética:**
- dos objetivos de aprendizaje independientes; la instancia A no sigue los objetivos de B (consecuencias, no frases);
- live solo con presupuesto autorizado.

**Chromium:** escritorio y móvil sobre backend sintético, como en #170.

## 7. Decisiones abiertas (resueltas el 30/12: A, raíz única, prerrequisitos incluidos, alias opcional)

1. Elegir entre A, A+C y B.
2. Si `knowledge.prerequisites` entra en el ámbito de Quirón, mediante `also` en la plantilla.
3. Si se permite una raíz múltiple por instancia o solo una.
4. Si con varias instancias el alias es opcional o se pide.

## 8. UX tras la validación móvil (#190, 30/12; rama `feat/olimpo-ux-190-20261230`)

Edgar no aceptó la UX de #177 en el móvil (comentario de #190, 19:03). Correcciones autorizadas el 30/12, sin cambios de arquitectura:

- **Auditoría previa:** los hilos de una instancia ya eran conversaciones del almacén común (`agent-<id>[_n]` en `LocalConversationStore`) y el feed ya los listaba. Lo único paralelo era la vista: un panel de chat propio dentro de Olimpo. No se movió ni se migró ninguna conversación.
- **Un retrato por plantilla.** Olimpo muestra una sola tarjeta por plantilla, con el número de acompañamientos. Su ficha contiene la lista compacta de instancias (retrato, alias o ámbito, descripción) y «Añadir otro…» al final. Los agentes creados con Gaia siguen como tarjetas propias.
- **Ficha diaria y configuración separadas.**
  - Diaria: objetivo raíz, espacio (progreso, conocimientos, plan), conversaciones y «Hablar con…».
  - Configuración: ámbito y alias, actividad periódica, misión, instrucciones, permisos, historial, memoria, editar y borrar.
- **Sin chat paralelo.** El hilo de un agente se abre en la vista normal del chat y el composer normal le escribe (`agent_chat_turn`), como ya ocurría con Hefesto. `createAgentThread` (notes.js) añade solo lo propio del agente: propuestas pendientes, gráficos de Iris y conversaciones delegadas.
  - Las burbujas llevan el retrato y la etiqueta de la instancia.
  - «Nueva conversación» crea un hilo normal (`new_thread`).
  - «@Hermes …» escrito en un hilo de agente abre una conversación normal.
  - Las fotos siguen siendo solo para Hermes.
- **Instancia anterior a los ámbitos** (toda la cuenta): la ficha diaria lo dice y ofrece asignarle un objetivo en la configuración. Ese cambio conserva la memoria, las conversaciones y los permisos, y no se convierte ni se borra nada por sí solo.
- **Mejoras de la revisión propia:**
  1. El chat del agente usa el idioma de la página, si no el guardado, si no español; nunca inglés por defecto.
  2. Las plantillas de Olimpo vienen del servidor (`templates`). Una plantilla sin entrada en el registro de la página se muestra con los textos y el retrato que da el servidor.
  3. El aviso periódico lleva `conversation_id` (hilo 1 de la instancia, donde escribe la activación; Mnemósine, su hilo) y al pulsarlo se abre ese hilo, tanto con la app abierta (`postMessage`) como cerrada (`?conversation=`).
  4. Una raíz «por definir» ofrece el objetivo que Hermes creó en la conversación de una petición confirmada de esa instancia (`suggested_root`). Se lee del efecto registrado de ese turno (`note_result_snapshot`, `change: created`) y debe estar entre los tipos raíz admitidos. Solo se guarda con el gesto de la persona: no se infiere ninguna raíz.
  5. Olimpo ya no recarga la lista de agentes en cada visita. La mantiene en pantalla y la relee en segundo plano como mucho cada 30 s.
  6. `thread_ref` solo acepta dígitos ASCII.
- **No incluido** (decisiones pendientes): si el agente ve los nombres de las notas excluidas, la validación live de la frase de ámbito, el coste del recorrido (ya resuelto en la práctica en #177) y la dependencia `exclude` de las fuentes de progreso.
- **Pruebas:** `tests/runtime/test_olimpo_ux_190.py` (REG-OLIMPO-UX-190), los tests web de Olimpo y del hilo de agente en `odyssey_web_app.test.mjs`, el del service worker en `odyssey_web_push.test.mjs`, y un smoke en Chromium móvil con backend sintético.
