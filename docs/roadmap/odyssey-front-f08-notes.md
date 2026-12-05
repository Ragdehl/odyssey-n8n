# F08 — Notes

Fecha: 2026-12-05

## Resultado

CERRADA/VERIFICADA para las capacidades de Notes existentes: vistas por tipo e iconos SVG, feed/tarjetas, búsqueda clásica local, filtros dinámicos según capabilities/schema, orden, paginación, propiedades, facts y fechas, backlinks y enlaces desde Feed/snapshots. Mutaciones de facts/notas mantienen diálogos de confirmación, revisión/hash actuales, y solo envían la operación después de confirmar. La presentación de Markdown sigue usando bloques estructurados/textContent; no interpreta Markdown crudo en el browser.

La búsqueda inteligente se difiere. La UI anterior invocaba `RuntimeComposition.intelligent_notes`, que ejecuta el antiguo `OpenAIRequestPlanner`; no existe un contrato integrado de Atlas/Apolo read-only que autorice reemplazarlo. Retiré ese acceso de la UI, su re-ejecución histórica y su botón; Enter ahora ejecuta la búsqueda clásica ya existente. Los snapshots inteligentes históricos permanecen legibles y de solo lectura. No se modificó el pipeline semántico de Notes.

## Verificación focal observada

- `node tests/odyssey_web_notes.test.mjs`: 14 passed.
- `node tests/odyssey_web_app.test.mjs`: 10 passed; incluye enlace de tarjeta a hilo/detalles y acceso a notas cuando hay snapshot.
- `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/test_odyssey_web_static.py tests/core/test_note_queries.py tests/core/test_direct_note_mutations.py tests/core/test_context.py`: 98 passed, 2 skipped por contratos diferidos preexistentes (líneas 903 y 1042 de `test_context.py`).

## Límite

La búsqueda inteligente semántica solo se reintroducirá con contrato vigente y ruta read-only Atlas/Apolo. La búsqueda clásica y los snapshots históricos siguen disponibles.
