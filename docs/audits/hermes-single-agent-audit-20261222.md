# Auditoría del agente único «Hermes» (22/12/2026)

Encargo de Edgar (22/12): auditar la estructura del agente único, que desde la fase 1 de Olimpo se muestra como Hermes. Hay que revisar el prompt efectivo, las secciones heredadas del antiguo copiar y pegar, la coherencia, las redundancias, las contradicciones, las herramientas, las responsabilidades y las trazas.

**Primero auditoría y propuestas:** no se ha modificado ningún prompt ni modelo, y no se ha añadido ningún validador. Base: `dev` `44506d26`. El prompt efectivo se reconstruyó con `build_instructions()` en local, sin proveedor.

## Qué es hoy el prompt efectivo
- **Montaje** (`odyssey_runtime/single_agent/agent.py`): la cabecera `single-agent.txt` (17 KB) más 12 secciones copiadas literalmente de las etapas de la cadena (`LAYOUT_V2`, 18/12). En total son **89 KB**, unas 13 100 palabras y del orden de 22 000 tokens.
  - Le siguen el contexto dinámico (reloj, SELF, conversación, esquema SQLite, NoteSchema y Calendar) y las herramientas.
  - Modelo `gpt-6-luna` con esfuerzo `medium` (sin cambios), hasta 16 rondas y 3 envíos.
- **Tamaño de las secciones:**

  | Sección | Bytes |
  |---|---|
  | CIRCE | 15 903 |
  | ATLAS (las cuatro) | 15 832 |
  | ORFEO/ATOM | 8 313 |
  | POLARIS | 7 981 |
  | GAIA | 6 118 |
  | VESTA | 5 963 |
  | HERMES | 4 856 |
  | NOVA | 4 370 |
  | KRONOS | 2 684 |
- **Herramientas reales:** `execute_sql`, `search_semantic`, `read_notes`, `explore_relations`, `read_atomic_facts`, `read_reminders` y `submit_plan`.
- **Caché:** la medición de coste del 22/12 mostró unos 42 000 tokens en caché de 52 000 de entrada por petición. El prefijo estable se aprovecha, así que el tamaño cuesta sobre todo en atención y claridad, no tanto en dinero.

## Lo que está bien
- **La cabecera es coherente y hace de adaptador:**
  - asigna a cada sección una sola decisión;
  - declara que no hay salidas de otras etapas;
  - manda ignorar los formatos INPUT/OUTPUT de cada sección;
  - traduce los estados de CIRCE y las capacidades Core a `submit_plan`;
  - declara inexistentes `prepare_*`, `read_atlas` y `select_sql_members`.
- **Responsabilidades claras:** Core ejecuta y el agente propone. No hay escrituras desde el modelo, y las dependencias entre unidades se replanifican con resultados reales (`depends_on`).
- **Trazas:** por ronda se guardan la duración, el tiempo de modelo, la respuesta, las herramientas usadas y la `explanation`. El plan lleva `diagnostics` por sección, una por sección que decidió algo no trivial.
- **Duplicación literal mínima:** solo tres frases sobre SELF se repiten, entre ATLAS WRITE y ATLAS READ.

## Hallazgos
| # | Tipo | Hallazgo | Riesgo |
|---|---|---|---|
| H1 | **Nuevo por Olimpo** | La interfaz llama «Hermes» al agente, pero el prompt y el contexto le siguen llamando Odyssey (`_SPEAKER_NAMES`, que por defecto es `"Odyssey"`). La cabecera dice además «Every named entity in the message is a reference», así que un mensaje como «Hermes, apunta que…» puede acabar tratando «Hermes» como una persona que buscar, crear o dejar pendiente | **Medio**; Edgar lo resolvió el 22/12 con `@Nombre` (ver propuesta 1) |
| H2 | Herencia | Las secciones HERMES, KRONOS, GAIA, POLARIS, NOVA y VESTA conservan sus bloques INPUT/OUTPUT/OUTPUT FIELDS: unos 10 KB (11 %) que la cabecera manda ignorar. Describen campos que `submit_plan` no tiene | Bajo-medio: ruido y posibles confusiones de formato |
| H3 | Herencia | CIRCE (16 KB) sigue describiendo la orquestación de la cadena (llamar a `prepare_*`, a `read_atlas`, «call only the specialist…», estados `default/plan`). La cabecera lo traduce, pero es la sección más larga y la más lejana del modo actual | Medio: el modelo debe traducir cada regla |
| H4 | Obsoleto | CIRCE conserva el párrafo `review_feedback` (revisión de Apolo WRITE), retirada el 18/12 por decisión de Edgar: nunca llega ese campo | Bajo: instrucción muerta |
| H5 | Contradicción resuelta por la cabecera | ATLAS (común) explica cómo usar `select_sql_members` y empieza con «You are Atlas»; la cabecera dice que esa herramienta no existe y que el rol es el del agente único | Bajo-medio |
| H6 | Obsoleto | VESTA dice «Do not use Luna's `occurred_at`»; Luna es el nombre antiguo de Hermes y ese campo no existe en el agente único | Bajo |
| H7 | Dos vocabularios | ATLAS razona con `resolved/entity_ambiguous/not_found/not_required` y `submit_plan` pide `existing/self/new/same_as/set/ambiguous/literal/not_required`. La correspondencia es implícita, a cargo de la cabecera | Bajo-medio |
| H8 | Repetición deliberada | «CROSS-SECTION REMINDERS» resume reglas que viven en las secciones (append-only, identidades, pendientes, fechas). Es útil, pero se puede desalinear si cambia una sección | Bajo, a vigilar |
| H9 | Trazas | La traza no guarda una huella del prompt efectivo (versión o hash). Un fallo no se puede atar con certeza a la versión de las secciones que lo produjo | Bajo, de diagnóstico |
| H10 | Sin contradicción real | CIRCE pide aclarar cuando varias ocurrencias coinciden; la cabecera pide un fact nuevo cuando no hay ninguna ocurrencia editable. Son casos distintos y compatibles | — |

## Propuestas (ninguna aplicada; las de prompt requieren tu aprobación expresa)
1. **H1, replanteada por Edgar el 22/12:** no se reserva «Hermes» como vocativo. Para dirigirse a un agente se escribe `@Nombre`, y sin `@` el nombre es lenguaje normal y una referencia potencial. El diseño y el alcance mínimo están en [@menciones](../architecture/agent-mentions.md); el mínimo no requiere cambiar el prompt.
   - Casos en `tests/regression/cases/agent-visible-name.json`: REG-NAME-M01, H02, H03 y M02, pendientes de ejecución live autorizada.
   - El cambio opcional del nombre del hablante del contexto («Odyssey» → «Hermes») queda para una revisión expresa.
2. **H9, solo código y sin cambiar el prompt:** añadir a la traza de cada petición `prompt_sha256` del prompt efectivo y la lista de secciones. Tiene coste nulo y ayuda a diagnosticar.
3. **H2, H5, H6 y H4:** un adaptador al montar el prompt que retire los bloques INPUT/OUTPUT de cada sección y las frases que nombran herramientas o campos inexistentes, sin tocar los archivos de la cadena (que siguen siendo la fuente del modo `chain`).
   - Cambia el prompt efectivo: hace falta la lectura de la cadena de [odyssey-prompt-design](../../.agents/skills/odyssey-prompt-design/SKILL.md), la batería de regresión completa (REG-*) antes y después con autorización live, y medir tokens y latencia.
4. **H3:** condensar CIRCE para el agente único, conservando literalmente su semántica validada (estados, capacidades exactas, aclarar ante ocurrencias múltiples) y quitando la orquestación de especialistas. Es la propuesta de más impacto y la de más riesgo: necesita un diseño aparte con diff semántico regla a regla.
5. **H7:** una tabla de una línea en la cabecera que diga qué decisión de ATLAS corresponde a cada estado de `submit_plan`. Es un cambio de prompt.
6. **H8:** que cada recordatorio transversal cite su fuente (sección y regla), para detectar desalineaciones al editar una sección. Solo documental, si se hace en un archivo aparte.

Orden recomendado: 1 (diseño de @menciones, pendiente de revisión), 2, y después 3 y 5 juntas con una sola campaña de regresión, dejando 4 para el final.
