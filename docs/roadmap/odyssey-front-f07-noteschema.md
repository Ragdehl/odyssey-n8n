# Odyssey FRONT F07 — NoteSchema para Person, Task y Event

## Alcance y cambios

Solo se cambió `config/note-schema.json` y se actualizaron las expectativas de contrato en tests. Person ofrece `birth_date` como fecha ISO completa opcional, `description` de texto libre opcional y `relationship_to_user` como lista abierta opcional. Sus descripciones evitan inferir precisión, edad o fechas de ciclo de vida, instruyen conservar la descripción existente al añadir facts y aclaran que la relación se refiere al usuario autenticado y puede tener varios valores.

Se registran los tipos ordinarios `task` y `event`; ninguno incluye `managed_by`. Task declara `status`, `target_date`, `deadline_at`, `planned_start_at`, `planned_end_at` y `completed_at`. Event declara `event_status`, `start_date`, `end_date`, `start_at`, `end_at` y `location`. Fecha objetivo y deadline son campos distintos. Los campos `*_at` usan el contrato genérico existente de texto ISO 8601 con offset de zona horaria. Las relaciones responsable/proyecto quedan a cargo de las referencias existentes.

No se agregó proyección al Calendar, servicio, herramienta, recurrencia, sesión, subtarea, reminder, gestor ni comportamiento especial de Core. `calendar_day` sigue siendo el único tipo gestionado por Calendar.

## Efectos downstream

El registro NoteSchema alimenta el constructor genérico de capacidades de escritura de planner, el schema JSON que recibe el consumidor IA de propiedades, los campos consultables de NoteSchema, filtros/índices genéricos y la validación genérica de notas. Las capacidades pasan por `build_write_capabilities` y `build_planner_capabilities`; no se añadieron nombres de tipos/propiedades al código de producción. Notes UI puede obtener estos campos por capacidades y seguir representando sus valores de manera dinámica. El runtime/n8n/browser no cambia por este bloque.

El motor admite `date`, `string`, `array[string]`, `unique_items` y `format: date-time` para valores de propiedad. No admite restricciones de enumeración en propiedades ordinarias: una primera prueba de capacidad falló al introducir `constraints.enum`, por lo que se retiró esa restricción sin tocar Core. Las descripciones de status consignan los valores solicitados, pero Core aún los trata como texto libre; el flujo no garantiza que rechace otro valor. Se informa como límite abierto, sin simular enforcement.

No se usó IA/proveedor. La evidencia focal verifica NoteSchema, proyección genérica de capacidades de escritura/filtros y las rutas genéricas de propuestas. La certificación física de creación/lectura/actualización/índices con nota persistida y relectura de navegador permanece en F11.

## Verificación observada

Comando: `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/test_note_schema.py tests/core/test_planner_capabilities.py tests/core/test_write_proposals.py tests/core/test_context.py` — 78 passed, 5 skipped (los 5 tests existentes se refieren a contratos diferidos/subtipo y tags libres). El comando anterior a actualizar las expectativas del schema encontró 4 fallos esperados: dos expectativas obsoletas de tipos/propiedades, más dos fallos por `enum` no soportado; después se actualizaron los tests de contrato autorizados, se eliminó `enum` y la batería focal pasó.

Límites pendientes: enforcement de valores enumerados para status, identificación repetible bajo nombres ambiguos, efectos reales sobre índices físicos y búsqueda después de reload. No se declaran certificados aquí.
