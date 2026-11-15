# Mensajes e interpretación

**Regla de generalidad transversal:** [ejecución semántica genérica](../../../../docs/architecture/generic-semantic-execution.md). Prohibido programar por expresión, orden sintáctico o tipo ordinario; los tipos `managed_by` son excepción funcional de app, no de lenguaje. Aplicar solo a casos aprobados y rechazar parches específicos aunque las pruebas pasen.

**Simple** = un máximo de **un fact nuevo** en la petición. No limita el número de identidades que ese fact referencia ni el número de notas necesarias para materializarlo correctamente.

| Mensaje | Qué debe hacer |
| --- | --- |
| `Ayer conocí a Guille` | Fact del encuentro en Calendar Day de ayer; crear nota `person` Guille vacía si falta; enlazar Guille y SELF con backlinks recuperables |
| `Hoy he comprado pan` | Un fact en Calendar Day de hoy; no guardarlo en la ficha personal |
| `Hoy he ido de paseo con mi mujer` | Fact del día; enlazar SELF y pareja cuando una propiedad genérica o un fact fiable permita resolverla |
| `Guille trabaja en Airbus` | Buscar o crear la nota `person` de Guille, guardar ese hecho allí; no crear empresa si no hay tipo |
| `¿Qué dice la nota de Guille?` | Buscar/READ (0 facts nuevos), devolver contenido existente y backlinks, sin escrituras |
| `Crea la nota Libro azul` | Buscar primero; crear solo con tipo del schema aplicable; el usuario no tiene por qué conocer el schema |
| `Hola` | Funcionalidad social fuera del MVP; error/no-op sin escritura permitido |
| `Ayer vi a Guille y mañana debo llamarlo` | Múltiples facts, fuera de alcance; no escribir parcialmente |

No crear reglas por las palabras «ayer», «conocí», un nombre propio, idioma, longitud o ejemplo. Interpretación, Temporal, búsqueda, Calendar/Notes y Core son mecanismos distintos y reutilizables. Los tipos ordinarios provienen del NoteSchema, los especiales app-managed de sus Apps. No introducir IA de respuesta natural en READ durante este MVP.

Si la identidad singular es ambigua, insuficientemente tipada o sin autorización, evitar escrituras parciales y pedir aclaración/error trazable; **ausencia de una persona inequívoca de tipo válido sí activa creación auxiliar**, no mera denegación por «una nota por mensaje».
