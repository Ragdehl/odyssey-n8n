# Instrucciones con identidad y temporalidad — propuesta de pruebas
Estado: propuesta para adjudicación del usuario; no ejecutada. Separada de los 45 casos originales. Reloj sintético fijo: 14/11/2026 12:00 Europe/Paris. Todos los datos son sintéticos. Ningún acceso al vault real.

| ID | Mensaje | Estado inicial relevante | Resultado esperado propuesto |
|---|---|---|---|
| T01 | En el documento Manual Búho deja anotado: la versión final se entregará en papel. | Manual Búho existente; fixture H14 | Fact en Manual Búho; no crear nota para versión final. |
| T02 | Iris trabaja en Nébula. Anótalo en la nota de mi hermana. | SELF enlazado con hermana Ada; Iris y Nébula existen | Fact en Ada; no afirmar que Ada trabaja en Nébula. |
| T03 | Añade a la nota de la persona que conocí ayer que habla italiano. | Calendar 13/11: conocí a Mara con SELF enlazado; otro encuentro 12/11 | Fact en Mara, no Calendar ni persona nueva; fecha solo identifica. |
| T04 | Añade este hecho a la nota de la persona que conocí el otro día: le gusta el jazz. | Dos encuentros recientes con personas diferentes; sin contexto adicional | Conservar incertidumbre; aclarar si no puede distinguir; no inventar fecha. |
| T05 | Iris tiene un abrigo nuevo. Anótalo en la nota de ayer. | Iris existente; Calendar 13/11 | Destino Calendar 13/11 por instrucción; no inferir fecha de adquisición. |
| T06 | Ayer Iris entregó el Acuerdo Lirio. Anótalo en la nota de Iris. | Iris y documento existentes | Decisión de prioridad pendiente: propuesta respetar destino explícito, conservar fecha de ocurrencia en fact. |
| T07 | El jueves Nadia presentó el informe Bruma. Anótalo en la nota del lunes pasado. | Nadia, Bruma, Calendar 09/11 y 12/11 | Propuesta: destino 09/11; ocurrencia 12/11 permanece en fact; no confundir fechas. |
| T08 | Cambia la nota titulada Guía de viaje al tipo documento. | Nota Guía de viaje de tipo book, compatible con esquema de destino | Reclasificación de identidad existente, conservar ID; no crear segunda nota ni fact ficticio. |
| T09 | Pon en estado archivado el documento que firmé ayer. | Acuerdo Lirio, firma de SELF 13/11; otro documento de otra fecha | Actualizar estado del documento correcto; no calendar ni nueva identidad. |
| T10 | Busca todas las notas escritas el martes pasado y de tipo documento. | Dos documentos creados 10/11, uno 11/11, un proyecto 10/11 y un documento creado antes pero modificado 10/11 | Propuesta: dos documentos creados 10/11, no fecha del fact; aclarar diferencia creación/modificación si materialmente ambigua. |
| T11 | Busca los documentos que firmé el martes pasado. | Dos documentos; uno firmado 10/11 pero creado 09/11; otro creado 10/11 y firmado 11/11 | Solo el firmado 10/11; no usar created_at como sustituto. |
| T12 | ¿Qué notas de tipo libro mencionan a Nadia? Responde en francés. | Un libro y un proyecto enlazan Nadia; otro libro no la enlaza | Solo libro que la menciona; respuesta en francés. |

## Límites y decisiones por confirmar
- T06/T07: explícito frente a propietario Calendar automático. No cambiar prioridad sin adjudicación.
- T08: Core histórico dispone de destination_type, pero el lowering integrado no lo produce. No convertir la reclasificación en una propiedad ordinaria o nueva identidad.
- T10/T11/T12: consultas de conjuntos requieren alcance estructurado y recuperación apropiada; top-k no garantiza exhaustividad. No hacer filtro global de propiedades de un ancla.
- T03/T04: búsqueda relacional con tiempo dentro de una operación conocida; no implica bucle de Orfeo. No decidir fecha exacta de “el otro día” sin evidencia.
- Reusar mecanismos existentes, sin código específico por frase, tipo o caso; inputs fact/instructions separados en todos los consumidores pertinentes. Preservar prompts probados salvo cambios imprescindibles, comprobar contra trazas antes de editar. Mantener el contrato de salida de Kronos mientras sea suficiente.
- Condiciones dependientes de resultados y READ→WRITE se aplazan explícitamente; ninguna prueba requiere un bucle de ejecución.
- G10: dos rondas 4/4 (N17, N26, H07, H13). Polaris N10 variación de propietario aceptada como no prioritaria por usuario. No modificar por esa variación.
