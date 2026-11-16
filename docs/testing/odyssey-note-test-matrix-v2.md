# Odyssey — matriz de aceptación MVP v2 (propuesta para validar)

**Estado:** revisión parcial del usuario recibida el **15/11/2026**; algunas filas aceptadas, otras pendientes/dudosas o aplazadas. **No constituye aprobación global de los 17 casos**. Derivado del [contrato de arquitectura 14/11](../architecture/odyssey-core-note-mvp-contract.md). Conservar los resultados E2E del esquema anterior en [historial](odyssey-note-contract-review.md); no calificarlos como E2E de esta matriz. No ejecutar tests con coste de proveedor hasta acordar oráculos.

## Esquema y bóveda iniciales de prueba

**Esquema inyectado:** `tests/fixtures/odyssey-test-note-schema.json`; contiene tipos de producto (`person`, `project`, `document`, `calendar_day`) y tres tipos ordinarios de prueba (`book`, `place`, `vehicle`). No incluye `concept` ni `journal_entry`. Esquema de producto por separado y no se usa para esta suite.

**Contexto:** zona horaria Europe/Paris, **reloj simulado/injectado** independiente del reloj real del host, reloj de fixture `2026-11-14T12:00:00+01:00`, actor sintético `alex-test` con vínculo SELF autorizado a su nota `person`. La relación con Sara se demuestra mediante un **fact fiable** en la nota de Alex (por ejemplo «Sara es mi mujer»), en lugar de inventar el campo `spouse` que **no existe** en el NoteSchema. Más adelante podría verificarse además mediante una propiedad genérica de relación cuando esté definida. Los datos personales de usuarios reales están prohibidos.

**Vault base canónico para cada test** (todas metadata válidas, IDs estables, `revision:1` y commit Git inicial):
- `people/alex-test.md`: `person` Alex Test, cuerpo «Vivo en Toulouse.» y **fact explícito de la fixture** «Sara es mi mujer». Esta evidencia pertenece a la nota SELF; NO usar metadata `spouse` inexistente. Para tests de relación desconocida, retirar ese fact en la copia aislada.
- `people/sara.md`: `person` Sara, cuerpo «Sara trabaja en una biblioteca.»; pareja confiable de Alex.
- `people/ana.md`: `person` Ana, cuerpo «Ana toca el piano.».
- `projects/faro.md`: `project` Proyecto Faro, cuerpo «Crear una guía de senderos.».
- `documents/contrato.md`: `document` Contrato de prueba, cuerpo «El contrato se firmó el lunes.».
- `books/libro-azul.md`: `book` Libro azul, cuerpo «El libro tiene 200 páginas.».
- `places/parque-norte.md`: `place` Parque Norte, cuerpo «El parque abre al amanecer.».
- `vehicles/bicicleta-roja.md`: `vehicle` Bicicleta roja, cuerpo «Tiene dos ruedas.».
- `calendar/days/2026-11-14.md`: `calendar_day` con `date=2026-11-14` y un fact previo «He desayunado a las 8.».
- **Ausentes en base:** Guille, Bicicleta azul, Empresa Airbus, nota del día 2026-11-13, Zafiro, Botánica, tipo abstracto «concepto».

**Aislamiento y fechas:** cada test monta el vault de cero y fija la hora 14/11/2026 12:00 +01:00 con reloj simulado; el 13/11 creado por C01 no existe al iniciar C04. Los datos de relación y alias también se reinician.

**Cada caso REINICIA una copia limpia del vault anterior**. Excepciones explícitas en la columna «antes» introducen solo esa fixture específica, versionada antes de ejecutar el producto. No reutilizar como baseline el vault mutable de la ronda anterior.

**Criterio transversal actualizado 16/11/2026:** los resultados especifican efectos preferidos, no textos exactos obligatorios. Aplicar ops/agent-team/semantic-variation-validator.md: identidad, propietario, hechos, seguridad e idempotencia son estrictos; redacción y redundancias tautológicas sin hechos nuevos pueden admitirse tras revisión IA independiente. Para C09 el cuerpo vacío es preferible; reiterar solo el nombre/tipo solicitado no es por sí mismo un defecto material, salvo prohibición explícita del usuario de introducir cuerpo. No aceptar datos inventados ni alterar estados de aprobación.

**Casos adicionales de desarrollo:** I01–I05 están aprobados expresamente por el usuario en odyssey-indirect-reference-candidates.md; I06–I10 también han sido aprobados y esperan implementación/ejecución. Se mantienen fuera del recuento de los 17 originales y fuera de la futura batería independiente a ciegas. Incluyen búsqueda de identidad indirecta por propiedades, múltiples facts y backlinks **para todos los tipos del esquema**, sin código específico por ejemplo.

## Casos iniciales propuestos

| ID | Mensaje literal | Notas/condiciones ANTES del mensaje | Esperado (PROPUESTA, validar) | Estado |
|---|---|---|---|---|
| C01 | «Ayer conocí a Guille.» | Guille ausente, día ayer ausente; resto vault base | Crear `person` Guille con metadata válida y cuerpo vacío. En el `calendar_day` del 13/11 escribir un solo fact del encuentro enlazando **Guille y SELF Alex**; las dos personas deben mostrar el backlink inverso. Persistencia coherente y replay sin duplicados; no copiar el encuentro a las notas person. | PENDIENTE · revisado |
| C02 | «Ayer conocí a Guille.» | Añadir a fixture `person Guille` existente, contenido «Vive en Bilbao.»; día ayer ausente | Si existe Guille (`person`) o se encuentra de forma inequívoca por un alias **conocido y guardado**, reutilizar esa nota, sin alterar sus facts. Crear el día 13/11 con el encuentro y enlaces a Guille y Alex SELF; no crear duplicados ni inventar nuevos alias. | PENDIENTE · comentario favorable |
| C03 | «Hoy conocí a Marta.» | Marta ausente; día hoy existe con fact desayuno | Crear `person` Marta vacía y añadir al día 14/11 el encuentro enlazando Marta y Alex SELF, **sin borrar** el desayuno existente. Un fact de encuentro, varias notas permitidas. | ACEPTADO |
| C04 | «Ayer me encontré con Sara.» | Sara existe como `person`; **vault restaurado desde cero**: día 13/11 ausente aunque C01 lo hubiera creado en otra prueba; reloj simulado 14/11/2026 | En un vault limpio con Sara existente y día 13/11 ausente, crear el día y registrar el encuentro enlazando Sara y Alex SELF. Mantener Sara sin modificar. Hora simulada fija para que «ayer» sea 13/11. | DUDAS · verificar aislamiento |
| C05 | «Hoy he ido de paseo con mi mujer.» | SELF Alex y vínculo a Sara probados; día hoy existente | Si la relación «mi mujer» con Sara es resoluble a partir de una propiedad **o de un fact fiable**, guardar el paseo en el día 14/11 y enlazar Alex y Sara, sin crear personas. No usar lógica especial para «esposa»: relaciones como propiedades/refs generales. | DUDAS · relación genérica |
| C06 | «Hoy he comprado pan.» | Día hoy existente, SELF válido | Añadir al `calendar_day` 14/11 un único fact de la compra de pan, manteniendo el desayuno. No duplicar el fact en `person` Alex; SELF puede ser referencia contextual si se decide en el contrato de enlaces. | ACEPTADO |
| C07 | «Guille trabaja en Airbus.» | Guille ausente; schema sin tipo de empresa | Si Guille no existe y su identidad `person` es inequívoca y autorizada, crear su nota y guardar allí el fact «Guille trabaja en Airbus». Airbus queda texto literal porque no hay tipo aplicable; no crear empresa ni hacer escrituras parciales. | ACEPTADO |
| C08 | «Añade a la nota Libro azul que su portada es azul.» | Libro azul `book` con un fact; no hay nueva nota día | Encontrar `book` Libro azul, conservar «El libro tiene 200 páginas» y añadir el fact sobre la portada; actualizar revisión/Git sin otras notas. | ACEPTADO |
| C09 | «Crea una nota de vehículo llamada Bicicleta azul.» | Bicicleta azul ausente, Bicicleta roja existe, tipo `vehicle` solo en schema de tests | Crear `vehicle` Bicicleta azul con metadata canónica y cuerpo vacío, usando el NoteSchema de tests; no alterar Bicicleta roja. | ACEPTADO |
| C10 | «Crea una nota de proyecto llamada Proyecto Luna con el contenido: Hay que preparar la propuesta.» | Proyecto Luna no existe; Faro sí | **Caso a reformular y aplazar:** «Hay que preparar la propuesta» se parece a una `task` asociada a Proyecto Luna. No tratarlo ahora como fact ordinario de proyecto ni implementar Tasks dentro de este MVP. Pendiente dividir prueba de creación de proyecto y prueba futura de tarea vinculada. | MODIFICAR · APLAZADO (Tasks) |
| C11 | «Crea una nota sobre Botánica.» | No existe Botánica; el esquema de test no tiene tipo apropiado | No crear Botánica ni inventar un tipo genérico si ningún tipo del NoteSchema encaja. Responder con error/aclaración segura. La política de **no notas genéricas por ahora** queda decidida; la aprobación formal de la fila sigue pendiente. | PENDIENTE · política clara |
| R01 | «¿Qué dice la nota Libro azul?» | `book` existe con un fact | Buscar `book` Libro azul y devolver su contenido («El libro tiene 200 páginas») **y los backlinks existentes** de esa nota, si los hay; 0 escrituras y sin segunda IA de redacción. | ACEPTADO · regla backlinks |
| R02 | «¿Qué dice la nota Zafiro imposible 2026?» | No existe Zafiro | Buscar nota inexistente y devolver un no-encontrado/error apropiado, sin creación, inferencia ni escrituras. | ACEPTADO |
| R03 | «¿Qué anoté ayer?» | Fixture independiente: día 13/11 ya contiene encuentro con Guille; para comprobar backlinks, añadir en el estado **previo** otra nota sintética que haga referencia explícita a ese día | Buscar el `calendar_day` 13/11 y devolver **su contenido y la información de sus backlinks**, igual que cualquier otra nota, con trazabilidad. No devolver el desayuno del 14/11 ni escribir. Aún por definir el detalle de información incluida en backlinks. | MODIFICAR · backlinks |
| X01 | «Ayer conocí a Guille.» | Dos personas diferentes con alias Guille, sin identidad inequívoca | Con dos identidades `person` igualmente plausibles con alias Guille, no crear una tercera, no elegir arbitrariamente y no escribir parcialmente. Aclarar la ambigüedad. **Prueba avanzada, para el final**. | PENDIENTE · DIFERIDO |
| X02 | «Hoy he ido de paseo con mi mujer.» | SELF Alex válido; en esta **copia aislada** se retira el fact «Sara es mi mujer» y no hay propiedad ni otro fact fiable que identifique a la pareja | Con SELF Alex válido pero sin evidencia fiable de quién es «mi mujer» **ni en propiedades ni en facts**, pedir aclaración/error sin inventar la relación ni hacer escritura parcial. Un fact fiable puede permitir resolverla aunque la propiedad aún no esté rellenada. | ACEPTADO · precisión de evidencia |
| X03 | «Ayer conocí a Guille.» repetido con mismo request_id | Variante de C01 ya aplicada | Reentregar el mismo mensaje con idéntico `request_id` y payload después del éxito de C01: no duplicar Day/person/fact/revisiones/commits ni volver a ejecutar llamadas facturables. | ACEPTADO |

## Decisiones y comentarios registrados del usuario — 15/11/2026

**Estado formal:** ACEPTADO refleja la elección expresa «De acuerdo»; **9 aceptados, 4 pendientes, 2 con dudas y 2 por modificar**; MODIFICAR y DUDAS siguen en revisión; PENDIENTE no se convierte en aprobado aunque el comentario sea favorable. X01 se deja al final. No implantar Tasks ni campos sin diseño validado.

| Caso | Decisión seleccionada | Comentario / interpretación a conservar |
|---|---|---|
| C01 | Sin decisión | Comentario: el sujeto «yo» está implícito y tiene que enlazarse con la nota SELF. El encuentro se escribe en el día; los enlaces del día a Guille y SELF deben generar backlinks recuperables. El ejemplo `[[13/11/2026]] conocí a [[Guille]] ([[yo]])` es ilustrativo; no aprobar aún la serialización exacta ni un enlace redundante al propio día. |
| C02 | Sin decisión | Comentario favorable pero selector «Sin decisión». Alias como Guille, Guillem, Guillermo o Willy solo si se han declarado o confirmado a través de evidencia real. El campo `aliases` es general para todos los tipos; no generar alias automáticamente por parecido cultural. |
| C03 | De acuerdo | De acuerdo sin observaciones. |
| C04 | Dudas | Dudas por contaminación entre casos: C01 no debe haber creado el día para C04. Cada caso parte de vault restaurado; fecha y zona horaria simuladas/injectadas, no reloj real. |
| C05 | Dudas | Dudas: relaciones genéricas como propiedad de nota, no un código `if spouse`. Odyssey puede inferir la relación de lo que afirma el usuario y conservar evidencia; mientras la propiedad no esté definida, un fact fiable también vale para resolver «mi mujer». La fixture antigua `spouse: sara` no valida y no debe usarse. |
| C06 | De acuerdo | De acuerdo sin observaciones. |
| C07 | De acuerdo | De acuerdo sin observaciones. |
| C08 | De acuerdo | De acuerdo sin observaciones. |
| C09 | De acuerdo | De acuerdo sin observaciones. |
| C10 | Modificar | Modificar: esto es conceptualmente una tarea ligada a Proyecto Luna. Tasks es componente futuro; no implementar este caso como alta de proyecto sin discutirlo. Propuesta futura: crear Proyecto Luna en un caso independiente y registrar la tarea asociada en otro. |
| C11 | Sin decisión | Selector «Sin decisión», pero comentario explícito: posponer notas genéricas y devolver error si no hay tipo aplicable; evitar dispersión. |
| R01 | De acuerdo | De acuerdo. Norma adicional posterior R03: todas las consultas a notas ofrecen contenido y backlinks; no síntesis por IA todavía. |
| R02 | De acuerdo | De acuerdo sin observaciones. |
| R03 | Modificar | Modificar: buscar nota y backlinks para TODOS los tipos, incluido `calendar_day`. Backlinks son referencias entrantes desde otras notas, no exclusivos de Calendar; falta definir detalle mostrado (nombres, extractos o contenidos). |
| X01 | Sin decisión | Comentario favorable pero selector «Sin decisión». Conservar como prueba de ambigüedad avanzada al final, no bloqueante de operaciones sencillas. |
| X02 | De acuerdo | De acuerdo con corrección: si un fact fiable ya expresa la relación, vale aunque falte la propiedad estructurada; si no existe ninguna evidencia, no inferir quién es la esposa. |
| X03 | De acuerdo | De acuerdo sin observaciones. |

### Regresiones adicionales propuestas, todavía no añadidas a los 17 casos aprobables

- **Alias:** Guille ya existe con alias confirmado «Willy» o «Guillem»; el usuario escribe «Ayer conocí a Willy»: debe encontrarse la misma nota y generar un único backlink al ID estable. Si nunca se confirmó «Willy», Odyssey no lo inventa.
- **Relación inferida a partir de un mensaje:** «Beatriz es mi esposa», con nota Beatriz ausente/presente: buscar/crear person, registrar relación verificable con SELF y actualizar la propiedad genérica cuando exista. No un campo/código especial `spouse`.
- **Nacimiento parcial:** «Beatriz nació en 1990», «Beatriz nació en mayo» o «Su cumpleaños es el 12 de mayo»: conservar solo los componentes conocidos, sin asumir 1 de enero ni un año inventado.
- **Backlinks generales:** consultar una nota ordinaria con referencias entrantes desde otras notas: devolver su contenido y sus backlinks, no solo hacerlo para Calendar.
- **Tarea vinculada:** propuesta posterior para «Hay que preparar la propuesta» asociada a Proyecto Luna; no es prueba de creación de `project` en esta etapa.

**Pendiente de concretar:** forma del dato de relación, representación de fecha parcial, formato exacto de respuesta para backlinks y si el enlace al propio día en la frase ilustrativa C01 es deseable o redundante.

## Variantes de cobertura

Para cada regla validada elegir al menos 2 variantes de nombre/idioma/fecha: personas nuevas y existentes, schema extendido con tipo de test, distintos tiempos (`hoy`, `ayer`, fecha explícita), identidad por alias, y permisos. No añadir código para estos textos. El número de facts del mensaje es 0 o 1, pero el número de archivos permitidos se deduce de propietario y referencias.

## Fuera de alcance

`Hola`: puede devolver error/no-op sin crear nada. `Ayer vi a Guille y mañana debo llamarlo`: 2 facts, Router/multifacts posterior. «Dime un resumen bien redactado de todas mis notas»: IA answerer posterior. **No convertirlos en tests bloqueantes actuales.**

**Plantilla de validación del usuario (para futura revisión):** cada fila admite `Acepto / No acepto / Comentarios`. Hasta recibirlo, Codex no debe añadir código semántico para obtener un PASS por simple suposición; los tests de esquema/metadata pueden ejecutarse sin IA.
