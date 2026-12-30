# Odyssey — contrato del MVP de notas y núcleo (14-11-2026)

**Vigencia y alcance — 29/11/2026:** este documento sigue siendo el contrato funcional del MVP de notas y no cambia las reglas de producto que contiene. La arquitectura entre etapas y metodología están en [ADR 0011](../decisions/0011-stage-responsibilities-and-methodology.md); ADR 0010 conserva las decisiones no sustituidas. La certificación N01–N30, N31, N19 y resultados posteriores corresponden a sus huellas históricas, no certifican este worktree. Las notas de aprobación C01–C17 y bloqueos de 16/11 a continuación son historia del gate.

**Regla de generalidad transversal:** [ejecución semántica genérica](generic-semantic-execution.md). Prohibido programar por expresión, orden sintáctico o tipo ordinario; los tipos `managed_by` son excepción funcional de app, no de lenguaje. Aplicar solo a casos aprobados y rechazar parches específicos aunque las pruebas pasen.

**Estado histórico (16/11/2026, NO estado de certificación actual):** 16 de 17 casos tenían aprobación de producto; C10 estaba aplazado completo. Aprobación no equivale a certificación: no implica que el código haya superado nuevos E2E. **Autoridad:** última decisión explícita del usuario, este contrato, NoteSchema de la rama y matriz. Documentos de octubre posteriores al 01/10 sirven para recuperar intención, no para fusionar Router/E3 antiguos.

## 1. Alcance funcional actual

Buscar notas existentes, crear notas tipadas faltantes y añadir **un único fact de usuario** al propietario correcto. Buscar devuelve **el contenido recuperado y los backlinks**, no una síntesis generada por otra IA en el MVP. Una IA que redacta respuestas naturales es trabajo posterior.

**Evolución aprobada (16/12/2026, integrada en DEV; actualización documental, no cambia las IAs):** el «único fact» se aplica a cada afirmación. Varias afirmaciones independientes de un mismo mensaje pueden producir varios facts, uno por alcance, dentro de una única WriteAction coherente. Información predicable por separado de varios propietarios confirmados se distribuye con un fact por propietario cuando corresponda. Un acontecimiento coherente, o una relación compartida, no se fragmenta: sigue siendo un fact en su propietario. Ver [ADR 0011](../decisions/0011-stage-responsibilities-and-methodology.md).

Fuera de alcance del **núcleo simple** (no del futuro Odyssey): «Hola»/conversación social, dividir 2+ facts en el núcleo, Tasks/Events/Work Sessions aún no recuperados en esta rama, despliegues DEV/PROD. Error/no-op sin escritura para un saludo es aceptable. No crear un tipo genérico a partir de una propuesta previa todavía no aprobada.

## 2. NoteSchema independiente de pruebas

- `config/note-schema.json` contiene tipos **de la rama actual de producto**: `project`, `document`, `person`, `calendar_day` (gestionado por Calendar). **Retirados `journal_entry` y `concept`**. Sin reintroducirlos ni usarlos como fallback.
- `tests/fixtures/odyssey-test-note-schema.json` es una definición **separada** con los tipos de producto y tipos sintéticos `place`, `vehicle` y `book`. Las pruebas nuevas deben inyectarla explícitamente (argumento `schema` o `ODYSSEY_SCHEMA_PATH`) y usar vaults exclusivamente sintéticos.
- No activar el esquema nuevo contra una bóveda real antigua sin revisar si existen notas de tipos retirados. El historial Git conserva su definición antigua; no modificar notas privadas ni DEV/PROD.
- `calendar_day` no es un tipo de nota ordinaria elegido por inferencia: Calendar es la app que administra su identidad temporal y ciclo de vida. Types de Tasks/otras Apps pueden ser gestionados por sus aplicaciones en fases posteriores.
- Seleccionar el tipo semánticamente apropiado más específico declarado en el NoteSchema activo, atendiendo a sus descripciones y exclusiones. Un tipo más general es válido si cubre el objeto y no existe uno más específico; no usar un tipo incompatible.

## 3. Un fact ≠ un solo fichero

**Propietario semántico del fact:** «Ayer conocí a Guille», «Hoy vi a Guille», «Hoy compré pan», «Hoy paseé con mi mujer» → **Calendar Day de la fecha en que ocurrió**, no nota biográfica de la persona ni siempre la fecha de captura. `happened_at != captured_at`. «Guille trabaja en Airbus» → nota de Guille (person), porque describe la entidad.

**Identidad referenciada:** si una mención singular encaja claramente en un tipo canónico y no existe nota sin conflicto, **crear esa nota**, aunque tenga contenido vacío, y **enlazarla** desde el fact. Si ya existe, reutilizarla. Si hay conflicto de alias o falta autorización, no escribir parcialmente. C11 mantiene error seguro sin pedir aclaración por carecer de un tipo aplicable. X01 requiere pedir aclaración ante dos identidades igualmente posibles, sin escrituras ni llamada a una IA answerer; gestionar la respuesta queda fuera del MVP. Si una palabra no corresponde a tipo canónico (empresa/objeto fuera del esquema), no inventar nota; para C11 responder error seguro sin escrituras. No inferir vínculos de parentesco sin evidencia fiable, que puede venir de propiedades o de facts ya registrados con procedencia.

**Ejemplo concreto** con «Ayer conocí a Guille» y contexto hoy=14/11/2026: resolver ayer=13/11; buscar Guille (`person`); si falta, crear nota persona Guille con metadatos y **contenido vacío**; materializar `calendar/days/2026-11-13.md`; escribir allí el fact del encuentro con enlaces canónicos a Guille y al usuario SELF; los backlinks deben ser recuperables desde ambas notas de persona; persistir las operaciones en **una operación coherente**, sin copiar el fact a las personas; Git/recarga/replay no duplican nada. Si Guille ya existe, solo cambia el día.

**Atomicidad:** un fact del usuario puede implicar más de un archivo físico autorizado: la nota propietaria y notas auxiliares de identidad. Validar todas las operaciones antes de confirmar y no dejar la petición parcialmente escrita. Ningún código especial por «Guille», verbos, idioma, tipo ordinario o número de menciones; solo capacidades genéricas basadas en esquema.

**Facts y replay:** un replay del mismo `request_id` debe ser técnicamente idempotente. Esto no es deduplicación semántica ni define una política de supresión literal para operaciones nuevas. Los facts son append-only y una corrección añade un nuevo fact; las matrices pueden conservar oráculos explícitos de caso aprobados, pero no convertirlos en política global de escritura.

**Propiedades y facts (decisión 23/11/2026):** cuando una afirmación nueva corresponde a una propiedad aprobada del esquema, actualizar esa propiedad y conservar la afirmación como un fact en la nota propietaria, en una mutación coherente e idempotente. La propiedad representa el estado estructurado actual y el fact conserva la expresión y procedencia. El cambio de propiedad es un efecto adicional del mismo fact, no otro fact; respetar las correcciones solicitadas, el historial y las demás propiedades.

## 3.1. SELF implícito, alias y backlinks — decisión 15/11/2026

«Ayer conocí a Guille» expresa un encuentro cuyo protagonista es el **usuario autenticado**. Resolver «yo» contra su identidad SELF, no crear una nota literal «yo». El fact pertenece exclusivamente a `calendar_day` de ayer y debe enlazar tanto a **Guille** como a **SELF**. Si Guille falta, materializar su nota `person` vacía; si existe, reutilizarla. Esas referencias deben producir **backlinks recuperables** hacia el día desde ambas notas de persona, sin copiar el fact dentro de ellas. La forma `[[13/11/2026]] conocí a [[Guille]] ([[yo]])` es ilustrativa: aún no se ha aprobado que el día deba enlazarse a sí mismo ni usar `yo` como ID.

Para una persona participante que sea el SELF autenticado, el selector semántico es `self_target="self"` con `relational_reference=null`; `relational_reference` queda reservado para identidad acotada por otra fuente relacional canónica. Los sujetos gramaticales omitidos y la primera persona se interpretan semánticamente, sin ramas por verbo o frase. La atribución de la petición al actor no reemplaza el enlace SELF dentro del fact.

**Alias es genérico:** `aliases` ya figura como metadata común de todos los tipos de nota. Resolución y búsqueda pueden aprovechar nombre y alias conocidos. «Guille», «Guillem», «Guillermo» o «Willy» solo se consideran alias de la misma persona si el usuario los ha proporcionado o confirmado o existe evidencia fiable equivalente; Odyssey no inventa variantes por similitud cultural o lingüística. Si distintos candidatos comparten un alias, no se elige uno arbitrariamente. La prueba de esa ambigüedad (X01) queda para el final.

**Todas las consultas de notas**, incluidas las de `calendar_day`, deben devolver el contenido completo de la nota y backlinks reales de cualquier tipo con destinos identificables. Distinguir enlaces salientes de referencias entrantes. No introducir una IA redactora de respuestas naturales. Para una lectura cuyo significado queda acotado a un día, el contrato estructurado usa `date_scope` ISO; Core lo valida y lo une al recurso `calendar_day` únicamente si NoteSchema declara un único owner Calendar. Es una lectura singular del Day, aunque contenga varios facts o backlinks. `date_scope` queda nulo para consultas que no seleccionan conocimiento por día.

**Recuperación genérica:** todas las notas pueden identificarse por nombre, alias, propiedades, facts contenidos o backlinks procedentes de otras notas. Un backlink es conocimiento perteneciente semánticamente a la nota referenciada y evidencia de primera clase para buscar, recuperar y resolver, con fuente, dirección y vínculo real; el fact permanece físicamente en la nota fuente y no se copia. La búsqueda puede combinar cualquier número de hechos pertinentes; los hechos indirectos cuentan solo con fuente, vínculo y rol respaldados. Se reutiliza el mismo mecanismo en READ, UPDATE y referencias temporales. Si no hay destino inequívoco, no escribir; se puede pedir aclaración cuando corresponda. Para X01, el oráculo vigente del 21/11/2026 es pedir aclaración sin escribir ni llamar a una IA answerer; no gestionar todavía la respuesta. Que alguien tenga vehículos no implica que estos participaran en un paseo. Ver los casos aprobados I01–I10 en docs/testing/odyssey-indirect-reference-candidates.md. Esto no cambia el límite de un fact nuevo por petición simple.

**Edición explícita de referencias (21–22/12/2026, rama `feat/fact-span-reference-20261221`):** el usuario puede resolver, agrupar o desvincular una referencia de un fact, y anclar un fragmento exacto del texto visible a una nota, a un grupo manual o a una referencia pendiente sin candidatos, con deshacer. Es una mutación directa sin IA: no cambia la redacción del fact ni sus otras referencias, no crea alias globales ni deduplica, y exige que el fragmento aparezca una sola vez y no se solape con un enlace. Core comprueba revisión y hash, registra Git y refresca los índices de la nota. Crear una nota nueva desde el fragmento queda para una fase 2. Diseño y límites: [fact-span-reference](fact-span-reference.md).

Las comparaciones se interpretan según el significado solicitado: una capacidad suficiente para una cantidad admite valores mayores, mientras que una igualdad explícita exige el valor exacto.

## 3.2. Propiedades genéricas de `person` y fechas incompletas

Se adopta como objetivo de producto que una nota `person` admita **propiedades que Odyssey complete a partir de hechos fiables**, como fecha de nacimiento y relaciones con otros individuos, especialmente relaciones respecto de SELF. No crear lógica particular para «esposa», «amigo» u otro parentesco; son valores de relaciones generales con identidad de destino, naturaleza de la relación y evidencia, no nombres de ramas de código. Tampoco dar por hecho que una persona solo puede tener una relación.

Si el usuario dice «Margarita es mi esposa», buscar o crear la nota `person` Margarita si falta, relacionarla con SELF y completar la propiedad genérica correspondiente **una vez definida y validada**. Si el usuario dijo anteriormente «Sara es mi mujer» y ese fact pertenece a una nota de identidad fiable, sirve como evidencia para resolver «mi mujer», **aunque la propiedad estructurada no esté rellenada**. Por eso C05 y X02 no deben exigir un campo inventado `spouse`. Si no existe evidencia fiable, no inventar el vínculo ni escribir parcialmente.

**Fecha de nacimiento parcial:** admitir solo año, solo mes, año+mes, día+mes sin año o fecha completa cuando esa sea la información realmente conocida. Nunca añadir «01/01», año ficticio o día inventado. La precisión y los componentes conocidos deben quedar explícitos. Distinguir fecha de nacimiento de cumpleaños recurrente y de fecha de anotación. La representación técnica sigue por definir; un campo `date` ISO completo no sirve por sí solo para fechas incompletas.

**Regla confirmada por el usuario:** si el NoteSchema dispone de una propiedad adecuada y hay evidencia fiable, aplicar la regla general de propiedad y fact anterior. Si no existe una propiedad aplicable, guardar la afirmación como fact. La resolución posterior consulta propiedades estructuradas y facts fiables, sin ramas especiales para relaciones concretas. Una persona puede tener varias relaciones simultáneas, con destinatario y evidencia.

**Deuda de implementación, no decisión pendiente del usuario:** la lista de propiedades de tipo persona sigue vacía en los dos NoteSchema de esta rama. La capacidad genérica de relaciones pedida debe implementarse y probarse, sin inventar un diseño específico para cónyuge ni perder los facts ya guardados. Hasta ese momento, "Sara es mi mujer" es evidencia válida aunque no exista su propiedad. No afirmar que esta capacidad está implementada hasta probarla.

## 3.3. Aprobación y priorización de los 17 casos

Orden operativo: primero corregir la puerta de autorización C03 y el harness UI; luego C01 y su replay dependiente X03; después C02, C04, C05, C11, R03 y X01, manteniendo regresiones aprobadas anteriores. I01–I10 quedan para después de completar y estabilizar los 17. **Un fact de una operación puede producir múltiples archivos físicos**. Según la decisión del usuario del 20/11/2026, facts semánticamente equivalentes de operaciones distintas pueden coexistir; la deduplicación literal y el replay idempotente por `request_id` siguen siendo obligatorios. La consolidación semántica se difiere a una fase posterior.

Todos los tests deben partir de un **vault limpio por caso** y un **reloj simulado/injectado** con zona horaria: que C01 haya creado el día 13/11 no significa que el día ya exista al comenzar C04.

**No crear notas genéricas** cuando no existe tipo aplicable. C11 («Crea una nota sobre Botánica.») está aprobado modificado como error seguro, cero escrituras, sin inferir tipo, pedir aclaración ni answerer IA. X01 exige pedir aclaración cuando el alias identifica a varios candidatos; no escribir ni llamar a una IA answerer. Resolver la respuesta se difiere.

**C10 aplazado completo:** conservar literalmente «Crea una nota de proyecto llamada Proyecto Luna con el contenido: Hay que preparar la propuesta.» No ejecutar ni implementar este caso, Tasks, ni simplificaciones/reemplazos del caso.

**Estados formales HISTÓRICOS (16/11; superados por certificación N01–N30 del 23/11):** 16/17 aprobados y C10 único aplazado. La [matriz](../testing/odyssey-note-test-matrix-v2.md) separa aprobación de certificación E2E. C03 permanece con evidencia E2E INCONCLUSIVE mientras no se demuestre su gate de autorización; esto no revoca la aprobación del producto.

## 4. Separación de componentes

1. Interpretación: identificar READ/WRITE, un fact, fecha, propietario, menciones y capacidades disponibles; no ejecutar persistencia ni introducir casos por frase.
2. Temporal: resolver fechas relativas con zona horaria, sin ser dueño de la escritura.
3. Búsqueda/identidad compartida: encontrar, desambiguar o declarar ausencia; reutilizable por lecturas, updates y referencias de creación.
4. Notes / Calendar / Apps: decidir propietario y restricciones; Calendar gestiona días deterministas, otras Apps sus propios ciclos, sin duplicar escritor.
5. Core/Writer: puerta compartida de validación técnica, autorizaciones, resolución referencial, materialización, Markdown/Git e idempotencia/persistencia atómica. No es un bus E3 de intercambio de contexto entre IAs.
6. Presentación MVP: exponer **contenido real** de las notas recuperadas; IA de respuesta natural vendrá después. Separar fallo de búsqueda de fallo de presentación.

## 5. Evidencia y método

Los contratos y oráculos por caso ya aprobados permanecen en sus matrices. Para cambios de etapas, aplica el método de aislamiento/repetición y E2E final de ADR 0011; los holdouts nuevos no se diseñan como gate anterior a cada etapa. 0/1 fact no equivale a cero/una nota creada. E2E requiere el recorrido físico autorizado hasta Markdown/Git/reload/replay; unit/mocks no equivalen a E2E.

## 6. Estado técnico verificado y límites

- El código existente en `odyssey_core/write_target.py` resuelve o crea notas ordinarias tipadas; `odyssey_core/temporal.py` materializa días; `odyssey_core/calendar_queries.py` construye proyecciones. **NO está demostrado** el recorrido completo de crear una persona auxiliar y escribir el fact en el día. Requiere tests y una corrección de mecanismo general, no un parche por el ejemplo.
- `odyssey_core/atomic_facts.py` genera encabezados por día de **captura**; no son el destino automático del acontecimiento. `calendar_queries.py` incluye ramas legacy `journal_entry` cuya retirada necesita análisis de compatibilidad; no borrarlas solo con grep.
- La propuesta de answerer de `workflows/odyssey-online.ts` está sin commitear ni desplegar y fuera del MVP de lectura literal. Preservarla por seguridad, no integrarla por inercia.
- Los skills, agentes y auditores posteriores a octubre son fuentes históricas: recuperar métodos, no reglas anticuadas de Router, R0, DEV ni presupuestos pasados.
- Diez fallos Core documentados en evidencia histórica no tienen un baseline completo equiparable en esta rama; no imputarlos a la arquitectura nueva ni ocultar esa incertidumbre. READ E2E y la cadena integrada de etapas siguen pendientes de evidencia.
