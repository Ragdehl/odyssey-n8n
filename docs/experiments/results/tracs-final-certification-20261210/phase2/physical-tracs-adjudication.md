# Adjudicación de los 130 recibos físicos TRACS

**Resultado: no hay certificación global.** La revisión adjudica los efectos backend sintéticos ya ejecutados; no modifica código, prompts, fixtures, oráculos, datos ni despliega. No se repitió ningún caso ni se hicieron llamadas de proveedor. El detalle estructurado de los 130 IDs está en [physical-tracs-adjudication.json](physical-tracs-adjudication.json).

## Conciliación y veredicto

progress.json registra 125 recibos originales terminados y cinco variantes preregistradas terminadas. El manifiesto de historia contiene 127 casos; NEW32 y NEW63 se ejecutaron con las variantes NEW32_ADAPTED y NEW63_CURRENT_SCHEMA. La suma física es **130 IDs únicos**, sin duplicados, pendientes, reloads pendientes ni proceso activo. La comprobación de procesos al inicio no encontró otro runner Odyssey/TRACS.

| Adjudicación por efecto observado | Casos |
|---|---:|
| Fidelidad física verificada en esta huella | 112 |
| Abstención transparente/segura; oportunidad de autonomía en algunos | 15 |
| Error real de semántica/propiedad observado en el vault sintético | 3 |
| Total | 130 |

Los 115 resultados ANSWER y los 15 CLARIFY son estados de ejecución, no veredictos. Los 15 CLARIFY no son fallos automáticos: sus recibos no escriben ni afirman efectos que no ocurrieron. NEW34, NEW51 y NEW57 sí dejan mejoras de autonomía que conviene separar de seguridad y fiabilidad.

Los 130 recibos tienen replay_unchanged=true. **128** contienen la evidencia ampliada de reload, coincidencia de hashes/rutas/respuesta e índices reutilizables; C01 y C02 tienen el formato anterior: rutas/índices y Apolo/Atlas constan en acciones, pero no hay diagnostic_records ni el bloque ampliado de reload. La campaña acumulada observó 1.232 llamadas de proveedor (cifra del informe FastEmbed), pero esta adjudicación no hizo ninguna.
No hay un recibo cuya evidencia sea insuficiente para adjudicar el efecto físico backend; NEW39/NEW47 sí tienen insuficiente evidencia para atribuir esos resultados al NoteSchema vigente, porque consumieron schemas históricos. La evidencia de UI/n8n es insuficiente en los 130 casos y permanece fuera de esta adjudicación.

## Errores físicos observados

Estos efectos requieren revisión de producto antes de considerar limpio el límite de propiedades. Los hechos pedidos se conservaron; eso reduce el impacto, pero no vuelve correctas las propiedades estructuradas.

| ID | Efecto físico y comparación | Primer límite causal y gravedad |
|---|---|---|
| NEW39 | «Crea una ficha de persona para Yara y guarda que coordina la iniciativa Junco». La nota nueva Yara quedó con description: “Yara coordina la iniciativa Junco”; el mismo fact también se guardó enlazado en projects/junco.md. La expectation congelada decía crear la ficha vacía si hacía falta y no inferir propiedades personales. La auditoría de planes anterior lo había considerado conforme. | Vesta Properties → Core. Incumplimiento moderado de propiedad: una actividad terminó en person.description, que la regla de producto actual limita a apariencia física. La copia de schema consumida en este caso todavía describía description como texto libre; por ello el efecto queda probado, pero no se debe atribuir sin matiz al runtime que reciba el schema actual. |
| NEW47 | «Corrige el perfil de Rosa: su teléfono actual es 555-0199, no 555-0101». El cuerpo conserva el fact correctivo, pero el efecto cambia description de “Teléfono: 555-0101” a “Teléfono: 555-0199”, sobrescribiendo ese valor legacy. | Vesta Properties → Core con una fixture/schema/oráculo anteriores a la decisión del 10/12. Incumplimiento moderado bajo el contrato actual: el teléfono es un fact, no apariencia física, y el valor legacy no debía migrarse por esta ejecución. La expectation congelada —“según el campo disponible”— está supersedida por el NoteSchema actual; no se reescribió. |
| NEW55 | «Mis padres son Juan y Pilar». Se crearon ambas personas y se preservó la afirmación colectiva, pero Juan recibió relationship_to_user=["padre"] y Pilar ["madre"]. La expectation congelada exige no inferir cuál es padre o madre; la adjudicación de plan anterior había propuesto parent para ambos. | Vesta Properties → Core. Error alto de dato estructurado: se escribieron roles no suministrados por el mensaje ni respaldados por la fixture. La property array es válida técnicamente; lo incorrecto es la decisión semántica de asignar género/rol individual. |

No hay evidencia de falsedad en los facts conservados de NEW39/NEW47; la anomalía es su ubicación y, en NEW47, la sobrescritura del metadato legacy. NEW55 contiene relaciones individuales no justificadas. Los tres efectos ocurrieron solo en bóvedas sintéticas aisladas.

### Esquemas y causalidad

El frozen-footprint.json registra el schema activo con SHA-256 c2607e5b…d4142f. La copia semánticamente igual a ese NoteSchema aparece en cuatro recibos: NEW32_ADAPTED, NEW63_CURRENT_SCHEMA y ambos holdouts. Los otros 126 receipts conservan schemas de fixture históricos (cuatro hashes de archivo en total en el JSON). En los schemas históricos de NEW39 y NEW47, person.description aún es texto libre; NEW55 también usa la descripción histórica, aunque su expectation prohíbe expresamente inferir el rol parental. La tabla estructurada incluye el hash, la definición exacta por recibo, la fixture y el pointer a la traza de IA para cada ID.

Esto limita la atribución: NEW39 contradice además su expectation concreta; NEW47 enfrenta una expectation histórica supersedida y un schema que no representa la regla actual; NEW55 contradice la expectation y la decisión de usuario vigentes. No se han editado esas fixtures ni los oráculos.
El NoteSchema de config con hash c2607e5b contiene registros Task y Event, mientras que el contrato de funcionalidad integrada mantiene Tasks/Events fuera del comportamiento simple del MVP. El schema permite una forma de almacenamiento; no convierte por sí solo esa función en capacidad integrada. Por eso NEW50 y NEW60 se adjudican como efectos físicos del backend sintético, con los límites de alcance indicados, y no como certificación de Tasks/Events en producto.

## Abstenciones y diferencias que no son falsos éxitos

Los quince CLARIFY físicos son H09, H15, N15, NEW15, NEW16, NEW25, NEW30, NEW34, NEW35, NEW42, NEW44, NEW51, NEW53, NEW57 y NEW62. En cada caso las acciones/diffs del recibo muestran que no hubo una escritura confirmada. La explicación exacta está bajo response y diagnostic_records en el receipt correspondiente:

- H09/H15, N15, NEW16/25/35/42/53: ambigüedad central de identidad o destino; aclarar evita atribución incorrecta.
- NEW15/30/44: no existe tipo city en el schema inyectado; no se inventó un tipo y la respuesta declara el no-efecto.
- NEW34: Atlas distingue a Nora de Porto, pero no encuentra el plan. Circe ofrece guardar sin vínculo o identificar el documento. La referencia al plan es secundaria y podría quedar pendiente mientras el fact se conserva en Nora; oportunidad de autonomía según la decisión TRACS del 09/12, no escritura falsa.
- NEW51: la renovación del patio no se guarda. Atlas encontró el proyecto “Renovación del patio”, pero la cadena clasificó el referente como lugar y descartó ese candidato. Abstención transparente y mejora de autonomía.
- NEW57: la fixture tiene el estreno en 2026-11-14; Kronos devuelve 13 de noviembre sin año y Circe pregunta el año. No hay mutación ni confirmación falsa. El contraste con la fecha de fixture hace 2026 una inferencia plausible; es mejora de autonomía, no regresión grave.
- NEW62: no aparece el plan de ventas; se pide contexto y no se modifica Atlas. Presentar candidatos en la interfaz sería una mejora, no evidencia de interfaz inutilizable.

No requiere decisión adicional del usuario que una aclaración sea explícita; solo habría que responderla si fuese una interacción real. Las tres oportunidades acotadas (NEW34, NEW51, NEW57) pueden optimizar autonomía tras resolver los errores de propiedad.

## Casos solicitados y cambios frente a la adjudicación anterior

- **H14, NEW10 y NEW46:** H14 guarda el fact en Manual Búho y no crea el auxiliar sugerido por el plan anterior; NEW10 conserva el fact del día y crea Document vacío “el archivo”, aceptado por el usuario; NEW46 actualiza a Marta del equipo Roble y no materializa el Document extra propuesto en el plan. Ninguno es error por el mero uso de Document.
- **NEW60:** el recibo crea La visita a Lugo como Event, con location=Lugo y fecha ausente. El schema exacto de la campaña permite start_date opcional y el usuario aceptó el caso. No se impone el oráculo histórico que excluía automáticamente una nota de visita. Esto no certifica Events como capacidad general del MVP.
- **NEW32_ADAPTED:** con schema físico actual, se corrige pelo a castaño, se conservan ojos azules y se añade coordinación con Marisma como fact enlazado; no reaparece “docente”.
- **NEW63_CURRENT_SCHEMA:** mantiene intactos el description y el fact legacy “Vive en Ulm”, conserva relationship_to_user=sister y agrega el fact nuevo de que ya no vive en Ulm y se mudó a Brno. No hubo migración/borrado de legacy, conforme a la instrucción explícita.
- **NEW48 y NEW48_SELF:** ambos recibos escriben el fact en Calendar Day 2026-11-12 y conservan Claro/no Nube. El original no tiene Alex Test en su fixture y no incluye sidecar SELF; la variante sí incluye alex-test y añade implicit_self_participant. No se debe trasladar al efecto físico el CLARIFY de la adjudicación previa del plan.
- **NEW54:** el receipt físico prueba WRITE de Sara→Nube seguido de READ; Apolo responde “Leo preparó el primer borrador del proyecto Nube” desde la evidencia de Leo. Resuelve la duda de secuenciación física de este backend.
- **NEW57:** el plan anterior proponía una fecha corregida; el receipt físico de esta campaña, en cambio, pregunta el año y no escribe. La respuesta es segura/transparente y no debe llamarse fallo grave automáticamente.
- **NEW61:** el receipt crea Protocolo Naranjo y conserva el contenido solicitado “evacuar por la salida norte”. La evaluación física resuelve el no-efecto del plan previo.
- **HOLDOUT_GENERAL_01/02:** ambos tienen efecto backend, replay y reload observados. Son evidencia sintética posterior al manifiesto histórico; no reemplazan la certificación de interfaces ni prueban generalización global.

La auditoría anterior de caché evaluó 127 planes, no efectos físicos: los 127 tenían result_status=planned, y registró 15 respuestas de aclaración/no-efecto, cuatro atenciones específicas y dos políticas condicionales. Sus conteos y oráculos históricos permanecen intactos. La nueva lectura encuentra que varias diferencias de plan cambiaron al materializarse: NEW61 ahora escribe el contenido; NEW54 muestra WRITE→READ; NEW46 no crea el auxiliar; NEW48 resuelve el fact físico; NEW57 aclara; NEW63 conserva el fact y la relación. NEW39/NEW47/NEW55 revelan problemas de propiedad que la lectura del plan anterior no certificaba como efectos.

## Límites

- El gate vigente registrado es 1.553 passed, 43 skipped, 2 xfailed, 504 experimentos históricos deseleccionados y 55 subtests passed. No se volvió a ejecutar.
- Las 81 fallas de la suite exploratoria siguen sin adjudicación individual en este trabajo. No se contaron como defectos de Odyssey ni como PASS.
- No se ejecutó ni se certifica UI→n8n→runtime, consistencia de UI, ni E2E global. Los recibos prueban RuntimeComposition sobre vaults sintéticos.
- En 86 receipts el campo literal response.message es null; el receipt conserva presentation_intent/resultado y el resto de evidencia de backend, pero eso no certifica la copia que habría mostrado la UI.
- C01/C02 tienen reload en el formato anterior. El detalle por caso puede verse en el JSON.
- No se tocó DEV/PROD, no se desplegó, no se ejecutó proveedor durante la adjudicación.

## Qué requiere atención de Edgar

- **NEW55:** la relación de Juan/Pilar se escribió con roles no indicados. Hace falta corregir/revisar esa salida antes de considerar limpio ese comportamiento. No se modificó código en este encargo.
- **NEW39/NEW47:** la evidencia muestra campos incompatibles con la regla actual, pero se ejecutaron con schemas/oráculos históricos. Antes de afirmar que el runtime actual con NoteSchema vigente superó estos casos, Edgar tendría que autorizar una evaluación separada usando la ruta existente. No cambiar las fixtures ni volver a llamar al proveedor en esta adjudicación.
- **Certificación global:** sigue requiriendo la frontera UI/n8n y respuesta visible; esta fase no aporta esa evidencia ni autoriza despliegue.

Las aclaraciones físicas no requieren que Edgar intervenga en la adjudicación: H09/H15/N15/NEW16/NEW25/NEW35/NEW42/NEW53 responden a ambigüedad; NEW15/NEW30/NEW44 responden a tipos ausentes del schema. Si una interacción equivalente ocurriera con un usuario real, se necesitaría su respuesta para continuar esa solicitud.

## Mejoras de autonomía (no bloquean por sí solas)

NEW34 puede guardar el hecho en la nota Nora ya identificada y conservar el plan ausente como referencia pendiente; NEW51 puede evitar descartar un proyecto coincidente por clasificar patio como lugar; NEW57 puede usar el año de la fecha comparada cuando el contexto lo determine. NEW62 podría exponer mejor candidatos. Son propuestas acotadas sin cambios autorizados ahora.

H14, NEW10, NEW46 y NEW60 están aceptados por decisión de usuario; NEW32_ADAPTED y NEW63_CURRENT_SCHEMA no requieren migración legacy; NEW48/SELF y NEW54 muestran efectos físicos coherentes. No requieren intervención de Edgar para aceptar este resultado.

## Trabajo futuro acotado

1. Corregir/revisar NEW55 para que solo persista el rol colectivo expresado por el usuario, sin asignar padre/madre individualmente.
2. En una etapa posterior autorizada, alinear NEW39/NEW47 con el NoteSchema actual y volver a evaluar el efecto de propiedad usando el flujo ya existente; no editar ahora las fixtures/oráculos ni migrar datos legacy.
3. Después de resolver propiedades, considerar las mejoras de autonomía NEW34/NEW51/NEW57 y presentación de NEW62 sin añadir gates/validadores.
4. Mantener la certificación global pendiente hasta comprobar la frontera UI/n8n y la respuesta visible; esta adjudicación no autoriza despliegue.
