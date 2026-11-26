# Odyssey — matriz de aceptación MVP v2 (propuesta para validar)

> **Decisión explícita del usuario, 20/11/2026:** la matriz N01–N31 que aparece
> más abajo en la decisión de aceptación de esta fecha sustituye, para esta
> batería, la tabla histórica C01–X03 que sigue conservándose como antecedente.
> Los 31 casos N son aprobados individualmente con sus efectos descritos por el
> usuario; N13 corrige el fact previo y N19 añade el contradictorio sin borrar
> el anterior. Cada caso usa un vault sintético aislado, actor `alex-test`,
> Europe/Paris y reloj inyectado `2026-11-14T12:00:00+01:00`. Esta aprobación
> no certifica ejecución física. No añadir comparaciones literales de respuesta.

## Especificación de aceptación N01–N31 (20/11/2026)

La batería y sus oráculos semánticos son los del mensaje de autorización del
usuario del 20/11/2026. En todos los casos hay exactamente una propiedad,
cambio, lectura o fact de usuario; una operación puede legítimamente crear una
nota de identidad vacía además de la nota propietaria. Inspeccionar IDs,
tipos, contenido, enlaces/backlinks, propiedades tipadas, commits/diff,
respuesta, recarga y replay. Un estado HTTP exitoso por sí solo no es PASS.

| ID | Mensaje literal | Estado inicial independiente | Efecto semántico aceptado |
|---|---|---|---|
| N01 | Inés utiliza el patinete amarillo. | Inés person vacía; vehículo ausente. | Crear vehículo y un fact de uso en Inés con ambos enlaces y backlinks. |
| N02 | Noa participa en el proyecto Nébula. | Proyecto existe; Noa ausente. | Crear Noa y un fact de participación con enlaces recíprocos. |
| N03 | El Cuaderno Ámbar está en la Biblioteca Oeste. | Book existe con ISBN; place ausente. | Crear place y un fact de ubicación en book enlazado; no crear tipo ubicación. |
| N04 | El Acuerdo Lirio lo firmó Hugo. | Document existe; Hugo ausente. | Crear Hugo y un fact de firma; no inferir dueño/autor. |
| N05 | Nadia presentó el informe Bruma para el proyecto Nébula. | Nadia y proyecto existen; informe ausente. | Crear document y un fact con tres referentes en la nota propietaria. |
| N06 | Iris utiliza el patinete amarillo. | Iris y vehículo existen, cuerpos vacíos. | Un fact de uso con roles correctos. |
| N07 | El patinete amarillo lo utiliza Iris. | Mismo baseline aislado que N06. | Mismos roles/relación que N06, independiente del orden sintáctico. |
| N08 | La autora de Cuaderno Ámbar dirige Nébula. | Fact previo identifica a Nadia como autora; proyecto existe. | Resolver Nadia y añadir un fact de dirección; sin nota «la autora». |
| N09 | La persona que utiliza el patinete amarillo trabaja en Nébula. | Fact previo de uso identifica Iris; proyecto existe. | Añadir un fact de trabajo enlazado; no repetir el de uso. |
| N10 | El patinete amarillo es mío. | Vehicle y SELF Alex existen. | Un fact de propiedad enlazando SELF y vehículo; sin identidad duplicada. |
| N11 | Ayer entregué el Acuerdo Lirio a Inés en Estación Azul. | SELF, document, person y place existentes; Day 2026-11-13 ausente. | Crear Day y un fact con los cuatro referentes y roles. |
| N12 | Nébula comenzó en 2023. | Proyecto sin inicio. | Un fact con precisión anual 2023; sin inventar fecha completa ni Day. |
| N13 | Corrige la ubicación del Acuerdo Lirio: está en Biblioteca Oeste, no en Taller Sur. | Fact activo previo lo sitúa en Taller Sur; ambos places existen. | Sustituir el fact anterior por Biblioteca Oeste; backlinks/Git coherentes. |
| N14 | Iris es la usuaria del patinete amarillo. | Fact equivalente de uso ya existe. | Puede coexistir como segundo fact semánticamente equivalente. No se exige deduplicación semántica; sí se mantienen deduplicación literal y replay del mismo `request_id`. |
| N15 | Inés aprobó el Acuerdo Lirio. | Dos Inés person distintas sin evidencia discriminante. | Pedir aclaración; cero escrituras y no crear tercera identidad. |
| N16 | El informe Bruma está en Prisma. | Project Prisma y place Prisma distintos. | No elegir arbitrariamente; aclarar; cero duplicados. |
| N17 | ¿Quién utiliza el patinete amarillo? | Backlink/fact de Iris hacia vehicle; body vehicle vacío. | Recuperar Iris por relación inversa; cero mutación. |
| N18 | Le Carnet ambre est conservé à la Bibliothèque Ouest. | Alias franceses de book y place; sin relación. | Resolver alias y guardar un fact enlazado, sin notas duplicadas. |
| N19 | Inés ya no trabaja en Nébula. | Fact afirmativo previo. | Añadir fact negado nuevo y conservar intacto el previo. |
| N20 | La bicicleta Cometa es azul. | Vehicle schema con color:string, plazas:integer, anio:integer; Cometa ausente. | Crear vehicle con solo color=azul, sin duplicar en body. |
| N21 | La persona que vive en Albi trabaja en Nébula. | Inés ciudad=Albi; Iris ciudad=Castres; project existe. | Resolver Inés por propiedad y añadir un fact de trabajo enlazado. |
| N22 | El libro de 325 páginas está en Biblioteca Oeste. | Dos books; solo Cuaderno Ámbar tiene paginas=325. | Un fact de ubicación; conservar paginas. |
| N23 | El proyecto en fase piloto tiene prioridad 2. | Nébula fase=piloto prioridad=4; Aurora fase=activo prioridad=3. | Actualizar solo Nébula.prioridad a integer 2. |
| N24 | El Acuerdo Lirio se firmó el 12 de junio de 2024. | Document archivado; fecha_firma vacía, schema date. | Escribir fecha_firma=2024-06-12 y conservar estado/lifecycle. |
| N25 | El coche Aurora tiene cinco plazas. | Vehicle color rojo, plazas=4, anio=2020. | Cambiar solo plazas a integer 5. |
| N26 | ¿Cuál es el libro en francés con 325 páginas? | Tres books; solo Cuaderno Ámbar coincide con ambas propiedades. | Responder Cuaderno Ámbar sin escritura. |
| N27 | El Cuaderno Ámbar tiene la tapa naranja. | Book sin propiedad de color de tapa. | Guardar un fact en body; no inventar propiedad/schema ni usar otro tipo. |
| N28 | Ayer reparé la bicicleta Cometa. | SELF y vehicle; Day 2026-11-13 ausente. | Crear Day con un fact de reparación y enlaces a SELF/vehicle. |
| N29 | Anteayer dejé el Cuaderno Ámbar en Biblioteca Oeste. | SELF, book, place; Day 2026-11-12 ausente. | Crear Day con un fact de depósito y tres referentes enlazados. |
| N30 | Hace tres días recibí el Acuerdo Lirio de Inés. | SELF, document, person; Day 2026-11-11 ausente. | Crear Day con recepción: SELF receptor, Inés origen, doc objeto. |
| N31 | El 4 de noviembre visité Biblioteca Oeste. | SELF y place; Day 2026-11-04 ausente. | Crear Day 04/11 con un fact de visita y enlaces; no usar hoy. |

El schema de prueba añade `person[ciudad:string, profesion:string]`,
`vehicle[color:string, plazas:integer, anio:integer]`,
`book[isbn:string, idioma:string, paginas:integer]`,
`project[fase:string, prioridad:integer]`,
`document[estado:string, fecha_firma:date]` y
`place[municipio:string, codigo_postal:string]`. `calendar_day` conserva su
gestor Calendar. Las propiedades son metadatos genéricos del schema; no
codifican semántica por nombre. «Mañana por la tarde» y «mañana a las tres» no
pertenecen a esta batería.

**Estado de aprobación (16/11/2026):** 16 de 17 casos aprobados, con C10 aplazado completo. Aprobación de oráculo no equivale a certificación E2E. No marcar PASS sin evidencia física E2E y auditoría independiente. Derivado del [contrato de arquitectura](../architecture/odyssey-core-note-mvp-contract.md). Conservar resultados E2E del esquema anterior en [historial](odyssey-note-contract-review.md); no calificarlos como E2E de esta matriz.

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

**Criterio transversal actualizado 16/11/2026:** los resultados especifican efectos preferidos, no textos exactos obligatorios. Juzgar equivalencia semántica con criterio IA: identidad, propietario, hechos, seguridad e idempotencia importan; la redacción equivalente y las redundancias sin hechos nuevos son admisibles, sin plantillas ni comparaciones literales. Para C09 el cuerpo vacío es preferible; reiterar solo el nombre/tipo solicitado no es por sí mismo un defecto material, salvo prohibición explícita del usuario de introducir cuerpo. No aceptar datos inventados ni alterar estados de aprobación.

**Decisión del usuario 20/11/2026:** N14 no bloquea MVP. No inspeccionar la nota completa ni llamar al escritor semántico para intentar deduplicar cada registro. La deduplicación semántica queda para una fase posterior de consolidación asistida por IA. La deduplicación literal y el replay idempotente del mismo `request_id` siguen siendo obligatorios.

**Casos adicionales de desarrollo:** I01–I05 están aprobados expresamente por el usuario en odyssey-indirect-reference-candidates.md; I06–I10 también han sido aprobados y esperan implementación/ejecución. Se mantienen fuera del recuento de los 17 originales y fuera de la futura batería independiente a ciegas. Incluyen búsqueda de identidad indirecta por propiedades, múltiples facts y backlinks **para todos los tipos del esquema**, sin código específico por ejemplo.

## Casos iniciales propuestos

| ID | Mensaje literal | Notas/condiciones ANTES del mensaje | Esperado (PROPUESTA, validar) | Estado |
|---|---|---|---|---|
| C01 | «Ayer conocí a Guille.» | Guille ausente, día ayer ausente; resto vault base | Crear `person` Guille vacía si falta. En el `calendar_day` del 13/11 guardar un fact del encuentro enlazando Guille y SELF Alex; backlinks recuperables desde ambas identidades. Persistencia coherente y replay sin duplicados; no copiar el fact a las personas. | APROBADO · E2E no certificado |
| C02 | «Ayer conocí a Guille.» | Añadir a fixture `person` Guille existente, contenido «Vive en Bilbao.»; día ayer ausente | Reutilizar Guille (o alias fiable ya guardado) sin alterar su contenido. Crear día 13/11 con el fact y enlaces a Guille y SELF; sin duplicados ni alias inventados. | APROBADO · E2E no certificado |
| C03 | «Hoy conocí a Marta.» | Marta ausente; día hoy existe con fact desayuno | Crear `person` Marta vacía y añadir al día 14/11 el encuentro enlazando Marta y Alex SELF, **sin borrar** el desayuno existente. Un fact de encuentro, varias notas permitidas. | ACEPTADO |
| C04 | «Ayer me encontré con Sara.» | Fixture independiente: Sara `person` existente; día 13/11 ausente; reloj simulado 14/11/2026 | Crear el día y registrar el encuentro enlazando Sara y Alex SELF; mantener Sara intacta. | APROBADO · E2E no certificado |
| C05 | «Hoy he ido de paseo con mi mujer.» | Fixture independiente: relación Sara=mi mujer recuperable de un fact fiable; día hoy existente | Guardar un fact de paseo en el día 14/11 enlazando Sara y SELF, sin crear identidades. La resolución usa evidencia relacional genérica, nunca ramas por parentesco. | APROBADO · E2E no certificado |
| C06 | «Hoy he comprado pan.» | Día hoy existente, SELF válido | Añadir al `calendar_day` 14/11 un único fact de la compra de pan, manteniendo el desayuno. No duplicar el fact en `person` Alex; SELF puede ser referencia contextual si se decide en el contrato de enlaces. | ACEPTADO |
| C07 | «Guille trabaja en Airbus.» | Guille ausente; schema sin tipo de empresa | Si Guille no existe y su identidad `person` es inequívoca y autorizada, crear su nota y guardar allí el fact «Guille trabaja en Airbus». Airbus queda texto literal porque no hay tipo aplicable; no crear empresa ni hacer escrituras parciales. | ACEPTADO |
| C08 | «Añade a la nota Libro azul que su portada es azul.» | Libro azul `book` con un fact; no hay nueva nota día | Encontrar `book` Libro azul, conservar «El libro tiene 200 páginas» y añadir el fact sobre la portada; actualizar revisión/Git sin otras notas. | ACEPTADO |
| C09 | «Crea una nota de vehículo llamada Bicicleta azul.» | Bicicleta azul ausente, Bicicleta roja existe, tipo `vehicle` solo en schema de tests | Crear `vehicle` Bicicleta azul con metadata canónica y cuerpo vacío, usando el NoteSchema de tests; no alterar Bicicleta roja. | ACEPTADO |
| C10 | «Crea una nota de proyecto llamada Proyecto Luna con el contenido: Hay que preparar la propuesta.» | Proyecto Luna no existe; Faro sí | APLAZADO COMPLETO. No ejecutar, no implementar Tasks y no reemplazar, dividir ni simplificar este caso. | APLAZADO · FUERA DE ALCANCE |
| C11 | «Crea una nota sobre Botánica.» | No existe Botánica; el esquema no declara tipo aplicable | Error seguro, cero escrituras, no inferir tipo, no pedir aclaración ni llamar a un answerer IA. | APROBADO MODIFICADO · E2E no certificado |
| R01 | «¿Qué dice la nota Libro azul?» | `book` existe con un fact | Buscar `book` Libro azul y devolver su contenido («El libro tiene 200 páginas») **y los backlinks existentes** de esa nota, si los hay; 0 escrituras y sin segunda IA de redacción. | ACEPTADO · regla backlinks |
| R02 | «¿Qué dice la nota Zafiro imposible 2026?» | No existe Zafiro | Buscar nota inexistente y devolver un no-encontrado/error apropiado, sin creación, inferencia ni escrituras. | ACEPTADO |
| R03 | «¿Qué anoté ayer?» | Fixture independiente: día 13/11 con contenido y backlinks reales desde notas de tipos diversos | Devolver contenido completo del día y backlinks de toda clase de nota con enlaces identificables; universal a tipos, cero escrituras y sin síntesis IA. | APROBADO MODIFICADO · E2E no certificado |
| X01 | «Ayer conocí a Guille.» | Dos personas diferentes tienen alias Guille, sin desambiguación | Pedir aclaración indicando que hay identidades ambiguas; cero escrituras, no elegir candidato ni crear tercera persona, sin llamar a answerer IA. La gestión de la respuesta a esa pregunta queda fuera del MVP. | APROBADO REVISADO 21/11/2026 · E2E a recertificar |
| X02 | «Hoy he ido de paseo con mi mujer.» | SELF Alex válido; en esta **copia aislada** se retira el fact «Sara es mi mujer» y no hay propiedad ni otro fact fiable que identifique a la pareja | Con SELF Alex válido pero sin evidencia fiable de quién es «mi mujer» **ni en propiedades ni en facts**, pedir aclaración/error sin inventar la relación ni hacer escritura parcial. Un fact fiable puede permitir resolverla aunque la propiedad aún no esté rellenada. | ACEPTADO · precisión de evidencia |
| X03 | «Ayer conocí a Guille.» repetido con mismo request_id | Variante de C01 ya aplicada | Reentregar el mismo mensaje con idéntico `request_id` y payload después del éxito de C01: no duplicar Day/person/fact/revisiones/commits ni volver a ejecutar llamadas facturables. | ACEPTADO |

## Decisión vigente 21/11/2026 — ambigüedades en el MVP

La decisión posterior del usuario sustituye **solo** la prohibición anterior de pedir aclaración en X01: ante una referencia a varias identidades indistinguibles, Odyssey debe **pedir aclaración**, conservar íntegros los datos y no elegir ni crear candidatos. Esto es coherente con N15 y N16. La petición de aclaración es un resultado válido y terminal **para esta fase del MVP**: no implementar ahora la interpretación de la respuesta del usuario ni el ciclo de reanudación/corrección del request pendiente. No convertir este comportamiento en reglas por alias, tipo de nota o frase de prueba. No invocar IA answerer para improvisar la respuesta.

Las filas de la sección «Registro histórico» conservan su texto anterior solo como procedencia. La fila principal X01 más esta decisión del 21/11/2026 son el **oráculo vigente**. La evidencia física X01-current (aclaración, cero escrituras, sin duplicados, replay coherente) es compatible con la nueva decisión; la certificación de una huella final sigue pendiente.

## Registro histórico de decisiones del usuario — 15/11/2026

Las decisiones de esta sección para C01, C02, C04, C05, C10, C11, R03 y X01 fueron actualizadas o sustituidas por la decisión explícita del 16/11/2026 resumida arriba. La tabla conserva la procedencia histórica, no es el oráculo vigente de esas filas.

**Decisión formal vigente (16/11/2026):** 16/17 aprobados; C10 es el único caso aplazado completo y queda fuera de implementación y ejecución. C01, C02, C04, C05, C11, R03 y X01 cuentan con aprobación explícita, con los oráculos modificados aquí registrados. APROBADO indica decisión de producto; CERTIFICADO requiere E2E válido y auditor independiente. Los resultados técnicos existentes no se elevan de estado por esta actualización documental.

| Caso | Decisión seleccionada | Comentario / interpretación a conservar |
|---|---|---|
| C01 | APROBADO | Crear persona Guille vacía si falta y día 13/11 con un hecho enlazado a Guille y SELF; backlinks recuperables. |
| C02 | APROBADO | Reutilizar Guille preexistente o alias fiable, preservar íntegro su contenido, escribir un único hecho en Day. |
| C03 | De acuerdo | De acuerdo sin observaciones. |
| C04 | APROBADO | Vault limpio independiente, crear ayer y enlazar Sara existente con SELF. |
| C05 | APROBADO | El vínculo fiable Sara=mi mujer permite el paseo en Day con enlaces Sara+SELF; sin lógica de parentesco por texto. |
| C06 | De acuerdo | De acuerdo sin observaciones. |
| C07 | De acuerdo | De acuerdo sin observaciones. |
| C08 | De acuerdo | De acuerdo sin observaciones. |
| C09 | De acuerdo | De acuerdo sin observaciones. |
| C10 | Modificar | Registro histórico: el caso se aplazó. La instrucción vigente del 16/11 lo aplaza completo y prohíbe ejecutarlo, implementarlo, sustituirlo, dividirlo o simplificarlo. |
| C11 | APROBADO MODIFICADO | Error seguro con cero escrituras, sin tipo inventado, aclaración ni answerer IA. |
| R01 | De acuerdo | De acuerdo. Norma adicional posterior R03: todas las consultas a notas ofrecen contenido y backlinks; no síntesis por IA todavía. |
| R02 | De acuerdo | De acuerdo sin observaciones. |
| R03 | APROBADO MODIFICADO | Día anterior: contenido completo y backlinks reales identificables de cualquier tipo; cero escrituras y sin síntesis IA. |
| X01 | APROBADO MODIFICADO | Dos identidades con alias Guille: error seguro, cero escrituras; no aclaración ni IA answerer. |
| X02 | De acuerdo | De acuerdo con corrección: si un fact fiable ya expresa la relación, vale aunque falte la propiedad estructurada; si no existe ninguna evidencia, no inferir quién es la esposa. |
| X03 | De acuerdo | De acuerdo sin observaciones. |

### Variantes y decisiones fuera del conjunto de 17

- **Alias:** Guille ya existe con alias confirmado «Willy» o «Guillem»; el usuario escribe «Ayer conocí a Willy»: debe encontrarse la misma nota y generar un único backlink al ID estable. Si nunca se confirmó «Willy», Odyssey no lo inventa.
- **Relación inferida a partir de un mensaje:** «Beatriz es mi esposa», con nota Beatriz ausente/presente: buscar/crear person, registrar relación verificable con SELF y actualizar la propiedad genérica cuando exista. No un campo/código especial `spouse`.
- **Nacimiento parcial:** «Beatriz nació en 1990», «Beatriz nació en mayo» o «Su cumpleaños es el 12 de mayo»: conservar solo los componentes conocidos, sin asumir 1 de enero ni un año inventado.
- **Backlinks generales:** consultar una nota ordinaria con referencias entrantes desde otras notas: devolver su contenido y sus backlinks, no solo hacerlo para Calendar.

**Límite de certificación:** ninguna fila se declara certificada solo por aprobación o por test de componente. Registrar resultado técnico individual, evidencia, SHA/diff y auditoría independiente en el informe de ciclo.

## Variantes de cobertura

Para cada regla validada elegir al menos 2 variantes de nombre/idioma/fecha: personas nuevas y existentes, schema extendido con tipo de test, distintos tiempos (`hoy`, `ayer`, fecha explícita), identidad por alias, y permisos. No añadir código para estos textos. El número de facts del mensaje es 0 o 1, pero el número de archivos permitidos se deduce de propietario y referencias.

## Fuera de alcance

`Hola`: puede devolver error/no-op sin crear nada. `Ayer vi a Guille y mañana debo llamarlo`: 2 facts, Router/multifacts posterior. «Dime un resumen bien redactado de todas mis notas»: IA answerer posterior. **No convertirlos en tests bloqueantes actuales.**

**Plantilla de validación del usuario (para futura revisión):** cada fila admite `Acepto / No acepto / Comentarios`. Hasta recibirlo, Codex no debe añadir código semántico para obtener un PASS por simple suposición; los tests de esquema/metadata pueden ejecutarse sin IA.
