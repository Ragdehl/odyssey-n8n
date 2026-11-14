# Pruebas y reportes

Antes de cada test: inyectar explícitamente `tests/fixtures/odyssey-test-note-schema.json` y preparar vault **sintético limpio**. Registrar mensaje literal, ID, actor, fecha/zona, **notas exactas ANTES** (id, nombre, tipo, contenido, alias, revisión), intención, propietario, notas auxiliares, enlaces y respuesta esperada. La fixture no demuestra creación por Odyssey.

Pruebas prioritarias:
1. «Ayer conocí a Guille» con Guille y Day ausentes: un fact en Day de ayer y nota `person` Guille vacía, wikilink; recarga y replay.
2. Igual con Guille existente: actualizar solo Day, enlazar identidad previa, sin duplicado.
3. Homónimo ambiguo o permiso insuficiente: nada parcial.
4. «Hoy compré pan»: contenido en Day hoy, no `person` SELF.
5. «Guille trabaja en Airbus»: fact en la nota Guille, sin materialización automática de tipos no permitidos.
6. READ de nota existente y ausente: contenido literal o no encontrado, 0 escrituras y sin IA adicional.
7. Crear/editar `book`, `place`, `vehicle` (esquema de test), demostrar generalidad y validación del tipo.
8. Replay, Git, Markdown, indexación, notas y Calendar tras recarga; variar fechas, referencias y lenguas.

Cada resultado: **frase literal | notas antes y tipos | resultado esperado | resultado observado | PASS/FAIL/INCONCLUSO y causa confirmada/hipótesis**. Distinguir tests de componente de E2E UI original→n8n CLEANROOM→runtime→IA real si usa la ruta→Markdown/Git→recarga. No exigir saludo, Router, síntesis natural ni tipos eliminados.

No bloquear el MVP por un test antiguo diseñado con otro schema o expectativas no aprobadas. No modificar DEV/PROD ni su bóveda.
