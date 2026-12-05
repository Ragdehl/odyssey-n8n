# F09 — Calendar

Fecha: 2026-12-05

## Resultado

CERRADA/VERIFICADA contra el servicio Calendar actual. La UI presenta mes con navegación y botón Hoy, Day con anterior/siguiente y vuelta al mes, contenido del día, facts capturados y referencias existentes, con enlaces a las notas fuente. El día virtual vacío se muestra sin materializar contenido desde el navegador.

El servicio Core actual expone operaciones `month` y `day`; por ello no se añadieron vistas de 7/3/1 días, agenda ampliada, journal separado ni proyecciones Tasks/Events. Capturas y referencias son las capacidades reales del projection actual.

## Verificación focal observada

- `node tests/odyssey_web_calendar.test.mjs`: 7 passed.
- `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/core/test_calendar_queries.py tests/core/test_calendar_v0_e2e.py tests/core/test_calendar_managed_writes.py tests/test_odyssey_web_static.py`: 30 passed.

## Límite

Cualquier granularidad adicional o soporte de Tasks/Events requiere que el servicio existente lo exponga y aprobación contractual aparte; F09 no añadió duplicados ni proyecciones.
