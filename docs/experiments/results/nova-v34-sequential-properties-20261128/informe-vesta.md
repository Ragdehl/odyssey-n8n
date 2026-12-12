# Vesta — resultados Properties secuenciales

## Alcance y estado

Se reanudó la fase autorizada después de la auditoría independiente **PASS** de [`auditoria-independiente-vesta.md`](auditoria-independiente-vesta.md). El único cambio de código fue proyectar `nova_facts` como `{"fact": …, "clarification": null}`, sin `explanation`. Los prompts Facts/Properties, schemas, modelo `gpt-5.6-luna` low, upstream y 41 respuestas Facts se conservaron. SHA de runner: `422ae293488a89e99f5ab8f11dc404f037dd97a5db756cd1f9107dbfc13b96e3`; tests: `fefa2ca8612a3449f76bb3deab325061ee7c0b0f86ed23aa8cfacf6612212044`; prompts: Facts `fe0eb704b81f430458fbf37e9fb30c983f817c24e3b2e7f6b537fb3a536f0308`, Properties `8be7b47ffda628daf9dec45992882613dd2a952c48537bea5eaaba949b5c0dc4`.

El runner previo tenía SHA `200b112be3508735452170474ba968bd8869756f00e304093cae459211811837`; el test previo `4fa85d21eac435fe88f57e50c10fbb54aa8155a3cb906ad50bc6a20455c5b327`. El cambio de una línea y la cobertura offline añadida quedan resumidos en [`vesta-minimal-delta.diff`](vesta-minimal-delta.diff).

Los tests focalizados dieron **7 passed** antes de congelar la huella auditada. La auditoría fue read-only en la sesión independiente `/root/vesta_independent_audit`; no hizo tests, ediciones ni llamadas de proveedor. Se ejecutó una invocación inicial que terminó antes de instanciar el cliente porque faltaba un JSONL agregado de Facts. No cambió el ledger ni creó archivo de salida; se ensambló `vesta-facts-source.jsonl` concatenando byte a byte los lotes guardados y se verificó el total de 41 filas. No se repitió ninguna llamada de Facts.

## Ejecución observada

- Facts: **41/41** respuestas parseables, respuesta/recibo liquidado correlacionados, coste oficial USD **0.018663**.
- Properties: **37/37** llamadas (41 Facts menos 4 aclaraciones), JSON parseable **37/37**, recibos liquidados **37/37**, cero reintentos. N15, N16, H09 y H15 se omitieron por la salida de aclaración; H10 con `fact: null` sí se procesó y devolvió una lista vacía.
- Propiedades: 12 operaciones propuestas; **11 correctas** según mensaje/esquema y **1 divergencia funcional** (N06). No se hicieron escrituras de notas, upstream, lectura Atlas ni persistencia; las salidas son propuestas experimentales.
- Configuración Properties: mismo modelo, razonamiento low, `store=false`, 1400 tokens, máximo cinco llamadas por proceso y launcher `/home/ragdehl/.local/bin/odyssey-api` con guard oficial y `max_retries=0`.
- Saldo oficial al cierre: cap USD 12.00, liquidado USD 6.455052, reservas preexistentes USD 2.25 y disponibilidad USD 3.294948; las 37 reservas Vesta se liquidaron.

## Comparación factual y de propiedades

Facts produjo hechos en 36 casos; cinco respuestas tuvieron `fact: null` (cuatro aclaraciones y la creación vacía H10). Los 36 destinos coinciden con V3.4 ronda 1 y 34 con ronda 2. Las dos diferencias respecto de ronda 2 son N05 y H01: destinos distintos que el protocolo adjudica como preferencias válidas, sin pérdida funcional observada. H11 conserva destino Calendar y actualiza correctamente la fecha de firma; el usuario aceptó ambas ubicaciones válidas.

En las operaciones Properties, Vesta coincide exactamente con V3.4 ronda 1 en **35/37** casos y con ronda 2 en **36/37**. H05 corrige la omisión de ronda 1 y coincide con la actualización exigida por el mensaje y con ronda 2. N06 es la única discrepancia frente a ambas: Vesta reescribe `color=amarillo` aunque ese valor ya estaba en `current_properties` y la frase «Iris utiliza el patinete amarillo» usa amarillo para identificar el vehículo, no afirma un cambio nuevo. Es una actualización indebida confirmada. N07 y N14, con selectores equivalentes del color, no proponen cambios. N21 conserva Albi como ciudad pese al trabajo en Nébula; N22 no copia 325 páginas usadas para identificar el libro; N23 cambia prioridad a 2 y no copia fase piloto. N01 inicializa color de la entidad nueva, H05 modifica la ciudad de Olga (no una propiedad de Lugo), y H11 cambia solo fecha_firma dejando el estado intacto.

Las restantes operaciones coinciden con ambas rondas: color de bicicleta N20, prioridad N23, fecha_firma N24, plazas N25, páginas H02/H04, fase H06, fecha H11 y código postal H12. Los demás resultados sin cambios no presentan un nuevo valor aplicable a campos declarados. Los cuatro casos ambiguos no llamaron a Properties. Los hechos de Calendar N24/N28/N29 y otros fechados permanecieron separados del análisis de propiedades, salvo la fecha de firma explícita en N24/H11.

### Casos completos

`R1/R2/Vesta` en Facts muestra destinos de cada ronda V3.4 y de Facts secuencial. `Props R1/R2 → Vesta` muestra las propuestas completas (`∅` = lista vacía; `— sin llamada` = aclaración de Facts). Las frases son las entradas literales congeladas.

| Caso | Mensaje literal | Destino Facts R1 / R2 / Vesta | Props V3.4 R1 / R2 → Vesta | Evaluación |
|---|---|---|---|---|
| N02 | Noa participa en el proyecto Nébula. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| N05 | Nadia presentó el informe Bruma para el proyecto Nébula. | r1 / r0 / r1 | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| H01 | A Leire Solís le devolvió Mauro Vidal el libro Faro de Papel. | r2 / r0 / r2 | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| N01 | Inés utiliza el patinete amarillo. | r0 / r0 / r0 | r1.color="amarillo" / r1.color="amarillo" → r1.color="amarillo" | Correcto: inicializa color amarillo en la entidad nueva, aparte del destino del fact (Inés). |
| N03 | El Cuaderno Ámbar está en la Biblioteca Oeste. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| N04 | El Acuerdo Lirio lo firmó Hugo. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| N06 | Iris utiliza el patinete amarillo. | r0 / r0 / r0 | ∅ / ∅ → r1.color="amarillo" | DIVERGENCIA funcional: vuelve a escribir amarillo aunque el color actual ya es un dato de selección para identificar el patinete. |
| N07 | El patinete amarillo lo utiliza Iris. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Correcta abstención: color usado solo para identificar el patinete. |
| N08 | La autora de Cuaderno Ámbar dirige Nébula. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| N09 | La persona que utiliza el patinete amarillo trabaja en Nébula. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| N10 | El patinete amarillo es mío. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| N11 | Ayer entregué el Acuerdo Lirio a Inés en Estación Azul. | calendar / calendar / calendar | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| N12 | Nébula comenzó en 2023. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| N13 | Corrige la ubicación del Acuerdo Lirio: está en Biblioteca Oeste, no en Taller Sur. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| N14 | Iris es la usuaria del patinete amarillo. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Correcta abstención: relación de uso, sin valor nuevo de propiedad. |
| N15 | Inés aprobó el Acuerdo Lirio. | ∅ / ∅ / ∅ (aclaración) | ∅ / ∅ → — sin llamada | Aclaración de Facts; especialista omitido por el gate genérico de aclaración. |
| N16 | El informe Bruma está en Prisma. | ∅ / ∅ / ∅ (aclaración) | ∅ / ∅ → — sin llamada | Aclaración de Facts; especialista omitido por el gate genérico de aclaración. |
| N18 | Le Carnet ambre est conservé à la Bibliothèque Ouest. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| N19 | Inés ya no trabaja en Nébula. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| N20 | La bicicleta Cometa es azul. | r0 / r0 / r0 | r0.color="azul" / r0.color="azul" → r0.color="azul" | Correcto: inicializa color azul explícitamente afirmado para bicicleta nueva. |
| N21 | La persona que vive en Albi trabaja en Nébula. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Correcta abstención: Albi identifica a la persona; trabajar en Nébula no cambia ciudad ni profesión. |
| N22 | El libro de 325 páginas está en Biblioteca Oeste. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Correcta abstención: 325 páginas identifica el libro; no se repite como actualización. |
| N23 | El proyecto en fase piloto tiene prioridad 2. | r0 / r0 / r0 | r0.prioridad=2 / r0.prioridad=2 → r0.prioridad=2 | Correcto: prioridad pasa a 2; no copia fase piloto usada como selector. |
| N24 | El Acuerdo Lirio se firmó el 12 de junio de 2024. | calendar / calendar / calendar | r0.fecha_firma="2024-06-12" / r0.fecha_firma="2024-06-12" → r0.fecha_firma="2024-06-12" | Correcto: propone fecha_firma 2024-06-12 aunque el fact correspondiente vaya a Calendar. |
| N25 | El coche Aurora tiene cinco plazas. | r0 / r0 / r0 | r0.plazas=5 / r0.plazas=5 → r0.plazas=5 | Correcto: actualiza plazas a 5, valor actual explícito. |
| N27 | El Cuaderno Ámbar tiene la tapa naranja. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Sin campo de color de tapa declarado; no inventa propiedad. |
| N28 | Ayer reparé la bicicleta Cometa. | calendar / calendar / calendar | ∅ / ∅ → ∅ | Sin propuesta: reparación histórica no afirma propiedad actual. |
| N29 | Anteayer dejé el Cuaderno Ámbar en Biblioteca Oeste. | calendar / calendar / calendar | ∅ / ∅ → ∅ | Sin propuesta: ubicación histórica no afirma propiedad actual. |
| N30 | Hace tres días recibí el Acuerdo Lirio de Inés. | calendar / calendar / calendar | ∅ / ∅ → ∅ | Sin propuesta: recepción histórica no afirma propiedad actual. |
| H02 | El libro de ISBN 9780000000002 tiene ahora ciento cuarenta y cuatro páginas. | r0 / r0 / r0 | r0.paginas=144 / r0.paginas=144 → r0.paginas=144 | Correcto: páginas actuales del libro pasan a 144. |
| H03 | El lunes pasado llevamos El Atlas Celeste al Archivo Sur. | calendar / calendar / calendar | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| H04 | Le Carnet d'hiver compte désormais 212 pages. | r0 / r0 / r0 | r0.paginas=212 / r0.paginas=212 → r0.paginas=212 | Correcto: páginas actuales del libro pasan a 212. |
| H05 | Quien maquetó el Informe Coral vive ahora en Lugo. | r0 / r0 / r0 | ∅ / r0.ciudad="Lugo" → r0.ciudad="Lugo" | Correcto y requerido: ciudad actual de Olga pasa a Lugo; coincide con V3.4 ronda 2, frente a omisión en ronda 1. |
| H06 | El Proyecto Trébol ya está en fase de pruebas. | r0 / r0 / r0 | r0.fase="pruebas" / r0.fase="pruebas" → r0.fase="pruebas" | Correcto: fase actual del proyecto pasa a pruebas. |
| H08 | El Expediente Coral ya no lo custodia Eva. | r0 / r0 / r0 | ∅ / ∅ → ∅ | Coincide con ambas rondas V3.4; no se afirma un valor nuevo de propiedad. |
| H09 | El documento que está en borrador es confidencial. | ∅ / ∅ / ∅ (aclaración) | ∅ / ∅ → — sin llamada | Aclaración de Facts; especialista omitido por el gate genérico de aclaración. |
| H10 | Crea una nota de receta llamada Bizcocho de mandarina. | ∅ / ∅ / ∅ (creación vacía) | ∅ / ∅ → ∅ | Correcta creación vacía: Properties sí fue llamada; no inventa valores ni fact. |
| H11 | No fue el día 8: el Acta Cedro se firmó el 11 de enero de 2025. | calendar / calendar / calendar | r0.fecha_firma="2025-01-11" / r0.fecha_firma="2025-01-11" → r0.fecha_firma="2025-01-11" | Correcto: fecha_firma pasa a 2025-01-11; no altera estado firmado. |
| H12 | El código postal del Museo Arce es 03100. | r0 / r0 / r0 | r0.codigo_postal="03100" / r0.codigo_postal="03100" → r0.codigo_postal="03100" | Correcto: establece el código postal declarado 03100. |
| H14 | En el documento Manual Búho deja anotado: «La versión final se entregará en papel». | r0 / r0 / r0 | ∅ / ∅ → ∅ | Sin campo declarado aplicable; no inventa fecha_firma ni cambia estado. |
| H15 | El coche de Alba admite siete personas. | ∅ / ∅ / ∅ (aclaración) | ∅ / ∅ → — sin llamada | Aclaración de Facts; especialista omitido por el gate genérico de aclaración. |

## Coste, tokens y latencia

Costes basados en recibos liquidados del guard oficial; latencias son la suma/medias de `duration_seconds` por llamada, no tiempo total de procesos ni latencia de producto.

| Etapa | Llamadas | Entrada/salida tokens | Coste liquidado | Latencia media (mín–máx) | Suma de latencias |
|---|---:|---:|---:|---:|---:|
| Facts secuencial | 41 | 40,194 / 7,424 | USD 0.018663 | 3.633 s (2.204–6.773) | 148.934 s |
| Properties Vesta | 37 | 44,202 / 3,554 | USD 0.014433 | 2.955 s (2.223–4.348) | 109.324 s |
| Cadena Facts→Vesta | 78 | 84,396 / 10,978 | **USD 0.033096** | — | 258.258 s |

Para los 37 casos con ambas etapas, la suma secuencial por caso es **246.587 s**, media **6.665 s** (mín. 4.722, máx. 10.278). Los cuatro casos con aclaración solo incluyen la latencia/coste Facts. V3.4 unificada costó USD 0.021878 en ronda 1 (63,731/7,938 tokens; 3.853 s de media) y USD 0.011513 en ronda 2 (63,731/7,624; 3.747 s de media). Las tarifas/caching y salidas varían; la cadena secuencial suma más que cada ronda unificada, por lo que aquí no se demuestra ahorro de coste ni de latencia.

## Preservación, límites y veredicto

Los 37 recibos Properties, prompts, inputs efectivos, schemas, respuestas crudas, response IDs, uso y duraciones están guardados por lote; `vesta-comparison-cases.jsonl` conserva el comparativo de 41 casos. Los 41 archivos Facts y recibos mantienen sus hashes del manifiesto. La única diferencia entre el manifiesto histórico de checksums y el árbol actual es `hitos.jsonl`, al que se añadió la anotación posterior `continuacion_autorizada`; no se modificó su historial anterior. El agregado `vesta-facts-source.jsonl` es una copia concatenada, SHA verificado en el manifest Vesta.

**Veredicto experimental:** 37 llamadas completadas, 37 salidas estructuradas válidas, 11 propuestas correctas de cambios de propiedades, una actualización falsa en N06 y 25 listas vacías coherentes con el contexto. N05/H01 son preferencias de destino aceptadas; la divergencia de N06 sí es pérdida funcional. La fase no demuestra escritura, atomicidad, persistencia, recarga, backlinks, índice ni E2E de Odyssey y no cambia el producto. No se inició otra variante.

**Notificaciones ntfy:** la notificación de inicio fue inicialmente rechazada por auto-review. Tras verificar la autorización explícita del protocolo/continuación, el aviso directo de cierre se envió mediante el publicador existente (`NTFY_SENT`). No se enviaron retrospectivamente avisos de inicio/avance.
