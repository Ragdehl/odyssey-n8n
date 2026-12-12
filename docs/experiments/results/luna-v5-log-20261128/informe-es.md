# Luna V5-log — resultados de la batería autorizada (28/11/2026)

## Alcance y ejecución

Se completaron las **55 llamadas** del protocolo: una ejecución de cada uno de los 45 mensajes literales y cinco repeticiones nuevas de N14 y H15. Se usó el launcher oficial `/home/ragdehl/.local/bin/odyssey-api`, el Python del entorno `provider-gates`, el guard Cleanroom, lotes de hasta cinco llamadas y `max_retries=0`. Cada lote tiene un archivo JSONL exclusivo en [`batches/`](batches/). No se usó Atlas, Gaia, Nova, Core, el resolvedor, la bóveda ni escritura de notas.

La revisión independiente Generality de solo lectura no encontró defectos en el prompt ni en el builder. No cambió ninguna huella tras esa revisión.

| Insumo/ajuste | SHA-256 |
|---|---|
| Manifiesto original de 45 entradas | `9134f80322f3f7b600c559ecf4b23a6e8e0db22c1387e85de9c3555070a914c4` |
| Archivo de instrucciones V5-log | `7ee77c6606093ad43ffd9a8c3c946ada72722b7e8dd4217843bb9f0af2e58963` |
| Prompt efectivo enviado (incluye instrucción de explicación diagnóstica) | `470da7f9c17e359a1de9c1097c5f758aeb3643b65e8ea691ae3f79a19e552cc0` |
| Schema V5-log (sin `owner`, con `explanation`) | `6809d5ac6930c6e86ab672e339e804575fd247724ebce330c502c221a9170066` |

Las 55/55 respuestas son JSON válidos; hay 55 request IDs y 55 response IDs distintos. Todos usaron `gpt-5.6-luna`, `low`, `store=false`, máximo 4096 tokens y el reloj fijo `2026-11-14T12:00:00+01:00 (Europe/Paris)`. No hubo error individual ni reintento. El ledger oficial cotejó los 55 response IDs: **55/55 liquidados**, gasto conservador de esta campaña **USD 0.012020**. El estado tras la campaña es USD 6.166984 liquidados, USD 2.25 en reservas anteriores sin liquidar y USD 3.583016 disponibles bajo el cap de USD 12. El uso observado fue 60,534 tokens de entrada y 7,589 de salida; latencia media 3.008 s (mín. 2.205, máx. 4.605 s). No se infiere el coste a partir de tokens: el coste indicado procede del ledger conciliado.

## Comparación y resultado por caso

Se revisaron las salidas V5 frente a las dos ejecuciones completas V4 y V4-log anteriores y la pareja completa V4/V4-log de estabilidad. En los 45 casos coinciden intención y `occurred_at` con las cuatro salidas previas. Las proposiciones mantienen el contenido afirmado, la polaridad, los roles y las fechas; las diferencias son redacción o normalización temporal explicada abajo. La columna «referencias V5» enumera exactamente las menciones que produjo V5-log. El campo `owner` no forma parte del schema de esta variante.

| Caso y entrada literal | Resultado observado V5-log | Comparación/observación |
|---|---|---|
| N01 — Inés utiliza el patinete amarillo. | WRITE; Inés, patinete amarillo. | Intención, hecho y referencias coinciden con las cuatro rondas previas. |
| N02 — Noa participa en el proyecto Nébula. | WRITE; Noa, proyecto Nébula. | Sin cambio semántico observado. |
| N03 — El Cuaderno Ámbar está en la Biblioteca Oeste. | WRITE; Cuaderno Ámbar, Biblioteca Oeste. | Sin cambio semántico observado. |
| N04 — El Acuerdo Lirio lo firmó Hugo. | WRITE; Acuerdo Lirio, Hugo. | Se conserva el firmante y el objeto firmado. |
| N05 — Nadia presentó el informe Bruma para el proyecto Nébula. | WRITE; Nadia, informe Bruma, proyecto Nébula. | Se conservan los tres participantes/referentes y la relación expresada. |
| N06 — Iris utiliza el patinete amarillo. | WRITE; Iris, patinete amarillo. | Sin cambio semántico observado; la descripción de Iris deja abierta la categoría no indicada por el mensaje. |
| N07 — El patinete amarillo lo utiliza Iris. | WRITE; patinete amarillo, Iris. | Roles iguales a los de N06 pese al orden distinto. |
| N08 — La autora de Cuaderno Ámbar dirige Nébula. | WRITE; autora de Cuaderno Ámbar, Cuaderno Ámbar, Nébula. | Se conserva la persona identificada relacionalmente, el ancla y el destino de «dirige». |
| N09 — La persona que utiliza el patinete amarillo trabaja en Nébula. | WRITE; persona usuaria, patinete amarillo, Nébula. | Se conservan ancla identificativa y relación laboral. |
| N10 — El patinete amarillo es mío. | WRITE; patinete amarillo, «mío» con SELF. | SELF se mantiene en todas las rondas; la posesión sigue atribuida al hablante. |
| N11 — Ayer entregué el Acuerdo Lirio a Inés en Estación Azul. | WRITE, `occurred_at=2026-11-13`; SELF, Acuerdo Lirio, Inés, Estación Azul. | Fecha y roles coinciden. V5 deja la proposición literal sin añadir la fecha normalizada que apareció en algunas V4-log; `occurred_at` retiene la fecha. |
| N12 — Nébula comenzó en 2023. | WRITE, `occurred_at=2023`; Nébula. | Se conserva la precisión anual, sin completar mes o día. |
| N13 — Corrige la ubicación del Acuerdo Lirio: está en Biblioteca Oeste, no en Taller Sur. | WRITE; Acuerdo Lirio, Biblioteca Oeste, Taller Sur. | Se conservan valor nuevo y valor reemplazado con la polaridad correcta; la proposición V5 coincide en sentido con las anteriores. |
| N14 — Iris es la usuaria del patinete amarillo. | WRITE; Iris, patinete amarillo. | V4/V4-log enumeraban 2 o 3 referencias e incluían «la usuaria» separada. V5 elimina esa duplicación de rol; detalles de frecuencia abajo. |
| N15 — Inés aprobó el Acuerdo Lirio. | WRITE; Inés, Acuerdo Lirio. | Se conservan agente y objeto aprobado. |
| N16 — El informe Bruma está en Prisma. | WRITE; informe Bruma, Prisma. | Sin cambio semántico observado. |
| N17 — ¿Quién utiliza el patinete amarillo? | READ; patinete amarillo. | Se mantiene como lectura y no se convierte en conocimiento nuevo. |
| N18 — Le Carnet ambre est conservé à la Bibliothèque Ouest. | WRITE; Le Carnet ambre, Bibliothèque Ouest. | Se preservan mensaje y destino en francés. |
| N19 — Inés ya no trabaja en Nébula. | WRITE; Inés, Nébula. | Se preservan negación/cese y participantes. |
| N20 — La bicicleta Cometa es azul. | WRITE; bicicleta Cometa. | El color sigue en la proposición; no se separa como identidad. |
| N21 — La persona que vive en Albi trabaja en Nébula. | WRITE; persona que vive en Albi, Albi, Nébula. | Se conserva la persona identificada mediante el ancla relacional y el lugar. |
| N22 — El libro de 325 páginas está en Biblioteca Oeste. | WRITE; libro de 325 páginas, Biblioteca Oeste. | Se preservan el atributo identificativo y la ubicación. |
| N23 — El proyecto en fase piloto tiene prioridad 2. | WRITE; proyecto en fase piloto. | Se conserva la entidad identificada y el valor 2 en la proposición; no se convierte la cantidad en referencia. |
| N24 — El Acuerdo Lirio se firmó el 12 de junio de 2024. | WRITE, `occurred_at=2024-06-12`; Acuerdo Lirio. | Fecha exacta y objeto coinciden con las rondas previas. |
| N25 — El coche Aurora tiene cinco plazas. | WRITE; Aurora. | La proposición mantiene categoría coche y capacidad; el valor cinco no se enumera como identidad. |
| N26 — ¿Cuál es el libro en francés con 325 páginas? | READ; libro en francés con 325 páginas. | Se conserva la lectura con sus condiciones; no se convierte en WRITE. |
| N27 — El Cuaderno Ámbar tiene la tapa naranja. | WRITE; Cuaderno Ámbar, tapa. | Igual que V4-log, la tapa es referencia; el color naranja permanece en la proposición. No hay pérdida del valor afirmado. |
| N28 — Ayer reparé la bicicleta Cometa. | WRITE, `occurred_at=2026-11-13`; SELF, bicicleta Cometa. | Fecha, reparación y SELF coinciden con las rondas previas. |
| N29 — Anteayer dejé el Cuaderno Ámbar en Biblioteca Oeste. | WRITE, `occurred_at=2026-11-12`; SELF, Cuaderno Ámbar, Biblioteca Oeste. | Fecha y roles coinciden. V5 explicita la fecha en la proposición; no existe `owner` en esta variante. |
| N30 — Hace tres días recibí el Acuerdo Lirio de Inés. | WRITE, `occurred_at=2026-11-11`; SELF, Acuerdo Lirio, Inés. | Fecha, receptor SELF y procedencia de Inés se conservan; cambia solo la paráfrasis explicativa presente en algunas rondas anteriores. |
| H01 — A Leire Solís le devolvió Mauro Vidal el libro Faro de Papel. | WRITE; Leire Solís, Mauro Vidal, libro Faro de Papel. | Los tres roles se conservan. La omisión de `owner` evita comparar el destino semántico, objetivo de este experimento. |
| H02 — El libro de ISBN 9780000000002 tiene ahora ciento cuarenta y cuatro páginas. | WRITE; libro con ISBN 9780000000002. | Identificador y cambio a 144 páginas permanecen en la proposición. |
| H03 — El lunes pasado llevamos El Atlas Celeste al Archivo Sur. | WRITE, `occurred_at=2026-11-09`; «llevamos» con SELF, Atlas Celeste, Archivo Sur. | Se conserva SELF plural sin inventar a los demás miembros del grupo, destino y fecha. V5 agrega una normalización temporal en la proposición. |
| H04 — Le Carnet d'hiver compte désormais 212 pages. | WRITE; Le Carnet d'hiver. | Se conservan título y cambio a 212 páginas. |
| H05 — Quien maquetó el Informe Coral vive ahora en Lugo. | WRITE; persona que maquetó el Informe Coral, Informe Coral, Lugo. | Se preservan el ancla relacional, el informe y el lugar de residencia. |
| H06 — El Proyecto Trébol ya está en fase de pruebas. | WRITE; Proyecto Trébol. | La categoría y el estado permanecen en la proposición; sin variación semántica material. |
| H07 — ¿En qué notas aparece mencionado el Teatro Nube? | READ; Teatro Nube. | Sigue siendo una consulta de menciones, sin convertir el texto en una afirmación. |
| H08 — El Expediente Coral ya no lo custodia Eva. | WRITE; Expediente Coral, Eva. | Se conserva la negación/cese de custodia y ambas entidades. |
| H09 — El documento que está en borrador es confidencial. | WRITE; documento en borrador. | Se mantienen la condición identificativa y la confidencialidad. |
| H10 — Crea una nota de receta llamada Bizcocho de mandarina. | WRITE; Bizcocho de mandarina. | La petición de crear una nota de receta sigue íntegra en la proposición; no se infiere un tipo de schema. |
| H11 — No fue el día 8: el Acta Cedro se firmó el 11 de enero de 2025. | WRITE, `occurred_at=2025-01-11`; Acta Cedro. | Se conserva la corrección del día 8 al 11 y la fecha completa. |
| H12 — El código postal del Museo Arce es 03100. | WRITE; Museo Arce. | Se conserva literalmente el código postal, incluidos sus ceros iniciales. |
| H13 — Which green vehicle has room for six passengers? | READ; “the green vehicle”. | Se preservan idioma, categoría/condición y cantidad como consulta, no como identidad separada. |
| H14 — En el documento Manual Búho deja anotado: «La versión final se entregará en papel». | WRITE; Manual Búho, versión final. | V5 enumera «la versión final» como segundo referente; las rondas previas enumeraban solo Manual Búho. La cita y el sentido de la nota se conservan; es un posible referente distinto en la cita, no una pérdida del hecho. |
| H15 — El coche de Alba admite siete personas. | WRITE; Alba, coche de Alba. | V5 omite «personas» como referencia separada, manteniendo la cantidad siete en la proposición. Frecuencias abajo. |

## Repeticiones focales N14 y H15

Cada caso tuvo seis salidas V5-log: la llamada de la ronda completa y cinco repeticiones focales nuevas. En **N14, las 6/6** salidas contienen exactamente dos referencias —Iris y el patinete amarillo— y ninguna enumera «la usuaria» por separado. En las cinco repeticiones, intención WRITE y proposición son idénticas; varía ligeramente la descripción de las referencias.

En **H15, las 6/6** salidas contienen exactamente dos referencias —Alba y el coche de Alba— y ninguna enumera el grupo cuantificado «personas» como identidad. En las cinco repeticiones, intención WRITE y proposición son idénticas; varía ligeramente la descripción del coche y la relación con Alba.

Como contexto, la focal V4/V4-log anterior tuvo para N14 dos referencias en V4 4/5 y tres en V4 1/5; V4-log tuvo dos en 2/5 y tres en 3/5. En las rondas completas V4-log también enumeró «personas» en H15, mientras V4 no lo hizo. Las frecuencias describen estas muestras; no prueban estabilidad estadística general ni comportamiento downstream.

## Alcance de la evidencia

El experimento evalúa la salida semántica de Luna y la consistencia de los recibos. No demuestra que Nova resuelva el destino correctamente, que Gaia tolere la ausencia de `owner`, ni que la propuesta se materialice o indexe en Odyssey. No es una certificación de Atlas/Gaia, una prueba E2E o aprobación para adoptar V5. El cambio de `owner` y la definición de referencia siguen siendo la hipótesis experimental que debe adjudicar el usuario.
