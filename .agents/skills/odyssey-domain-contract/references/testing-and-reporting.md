# Pruebas y reportes

**Regla de generalidad transversal:** [ejecución semántica genérica](../../../../docs/architecture/generic-semantic-execution.md). Prohibido programar por expresión, orden sintáctico o tipo ordinario; los tipos `managed_by` son excepción funcional de app, no de lenguaje. Aplicar solo a casos aprobados y rechazar parches específicos aunque las pruebas pasen.

Antes de cada test: inyectar explícitamente `tests/fixtures/odyssey-test-note-schema.json`, preparar un vault **sintético limpio para cada caso** y fijar un **reloj simulado**. Registrar mensaje literal, ID, actor, fecha/zona, **notas exactas ANTES** (id, nombre, tipo, contenido, alias, revisión), intención, propietario, notas auxiliares, enlaces y respuesta esperada. La fixture no demuestra creación por Odyssey.

Pruebas prioritarias:
1. «Ayer conocí a Guille» con Guille y Day ausentes: un fact en Day de ayer y nota `person` Guille vacía, wikilink; recarga y replay.
2. Igual con Guille existente: actualizar solo Day, enlazar identidad previa, sin duplicado.
3. **Al final de la batería**, homónimo ambiguo X01 o falta de permisos: nada parcial; no bloquear casos sencillos con esta prueba avanzada.
4. «Hoy compré pan»: contenido en Day hoy, no `person` SELF.
5. «Guille trabaja en Airbus»: fact en la nota Guille, sin materialización automática de tipos no permitidos.
6. READ de nota existente y ausente: contenido literal y backlinks de cualquier tipo, o no encontrado, 0 escrituras y sin IA adicional.
7. Crear/editar `book`, `place`, `vehicle` (esquema de test), demostrar generalidad y validación del tipo.
8. Replay, Git, Markdown, indexación, notas y Calendar tras recarga; variar fechas, referencias y lenguas.

Cada resultado: **frase literal | notas antes y tipos | resultado esperado | resultado observado | PASS/FAIL/INCONCLUSO y causa confirmada/hipótesis**. Distinguir tests de componente de E2E UI original→n8n CLEANROOM→runtime→IA real si usa la ruta→Markdown/Git→recarga. No exigir saludo, Router, síntesis natural ni tipos eliminados.

Un resultado E2E de escritura solo puede ser PASS si se coteja el conjunto completo de destinos esperados con los wikilinks del Markdown canónico del fact y con los backlinks físicos consultados desde cada destino. La etiqueta o resumen de un recibo no reemplaza esa comparación: cualquier destino esperado ausente, incluido SELF cuando lo exige el contrato del hecho, hace fallar ese resultado. Registrar los conjuntos esperados y observados y su diferencia; distinguir enlaces salientes de backlinks entrantes.

La matriz vigente registra 16/17 casos aprobados y C10 aplazado completo. Aprobación no es certificación E2E. C11 y X01 tienen un resultado aprobado de error seguro sin aclaración ni answerer IA. Las propiedades `person` de relaciones y nacimiento parcial siguen pendientes de representación técnica.

No bloquear el MVP por un test antiguo diseñado con otro schema o expectativas no aprobadas. No modificar DEV/PROD ni su bóveda.
