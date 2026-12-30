# Navegación jerárquica derivada, referencias con nombre y motivo técnico visible (20/12/2026)

Aprobado por el usuario el 20/12 (estudio `read-multihop-20261220`). Es genérico: no tiene lógica de Location ni de ningún tipo.

## Jerarquía
- **Qué forma la jerarquía:** solo las propiedades `note`/`array[note]` declaradas con `constraints.hierarchy: true` en el NoteSchema (hoy `location.contained_in` y `task.parent_task`). Los facts que enlazan una nota son evidencia de la cronología, nunca jerarquía.
- **`NotesQueryService.hierarchy(note_id, direction, field?, page_size, cursor)`:**
  - devuelve ancestros o descendientes calculados del mismo snapshot validado que los backlinks;
  - cada nota aparece a su profundidad mínima, sin repetidos, y un DAG conserva todos sus padres (`via`);
  - es segura ante ciclos heredados (`cycle_detected`, tope de 64 niveles);
  - pagina con un cursor ligado a la generación del índice (`STALE_CURSOR`);
  - incluye `depth_counts`;
  - **no persiste nada**.
- **Operación de Notes `hierarchy`:** expuesta en runtime, en el edge y en el nodo n8n, con paridad comprobada por fuzz.
- **Filtro `within`:** operador derivado que solo ofrecen los campos `hierarchy` (`capabilities`). Significa «a cualquier profundidad por debajo de X»; `eq` sigue significando hijo directo.
- **Hades:**
  - ruta de ancestros navegable sobre las propiedades, de la raíz al padre;
  - «Contiene» con los hijos directos, sacados de los backlinks de propiedad del campo `hierarchy` y separados de «Referenciada por». Si el tipo hijo declara finalización, el recuento «· hechos/total» lo calcula Core (`contains_progress`, [progreso](property-progress.md#7-continuación-2912-misma-rama-aprobada-por-edgar));
  - «Descendientes indirectos», plegable, por nivel y paginado;
  - casilla «dentro de (cualquier nivel)» en el filtro del campo.
- **Campos de texto derivables de la cadena** (20/12 noche, rama `feat/geo-derived-text-20261220`): una propiedad `string` puede declarar en el NoteSchema `constraints.from_hierarchy = {field, ancestor_property, ancestor_value}`. Al leer, `details` nombra la nota más cercana de la cadena `field` (incluida la propia nota) cuyo `ancestor_property` vale `ancestor_value`, e indica si el texto guardado coincide (`matches_stored`: sin distinguir mayúsculas, acentos, espacios ni alias), difiere o falta. No se persiste nada.
  - Hades muestra ese nivel como enlace en lugar de repetir el texto; si el texto guardado difiere, lo mantiene visible junto a lo que dice la cadena; si falta, muestra el nivel «según la jerarquía».
  - La plantilla lo declara en los campos de nivel de Location (`street` … `continent`, con `location_type`). El código no conoce Location. El esquema activo de DEV no cambia al desplegar: requiere publicarlo en La Forja (autorización).
  - Los textos guardados no se borran: su retirada es el plan de migración aparte.

## Cambios de propiedades en el hilo
- Al confirmar el efecto, Core añade `previous_refs`/`current_refs` (`[{id, name, type}]`) a los cambios de propiedades `note`/`array[note]`, según el NoteSchema.
- El valor guardado sigue siendo el ID estable.
- La interfaz pinta chips clicables.
- En turnos antiguos sin nombres, un valor con forma de ID estable se muestra como chip neutro («Nota enlazada»), que se nombra consultando Notes. El ID nunca se muestra como texto.

## Motivo técnico visible
- Si el proveedor rechaza la preparación, el runtime clasifica la excepción por hechos de transporte (estado HTTP, código del proveedor, clase), sin interpretar la petición:
  - `PROVIDER_QUOTA_EXHAUSTED`;
  - `PROVIDER_RATE_LIMITED`;
  - `PROVIDER_UNAVAILABLE`.
- Cualquier otro fallo sigue siendo `PLANNER_PREPARATION_FAILED`.
- La interfaz muestra un texto legible («No se ha guardado nada…»), en directo y tras recargar; nunca el código crudo. El detalle técnico sigue accesible.

## Rendimiento medido (sintético, Raspberry Pi, 2 877 notas, 1 877 lugares, 6 niveles)

| Operación | Latencia |
|---|---|
| `hierarchy` ancestros | ≈ 750 ms |
| `hierarchy` descendientes, página de 40 | ≈ 750 ms |
| `backlinks` (referencia, ya existente) | ≈ 890 ms |
| `detail` (referencia, ya existente) | ≈ 845 ms |
| Consulta con `within` | ≈ 890 ms (≈ +15 ms sobre `eq`) |
| Nombres de referencias | ≈ 1 ms |

`explore_relations` (READ multisalto) tarda entre 2,8 y 4,4 s por llamada a esa escala. Todo está dominado por el re-anclaje del snapshot completo, que ya existía. Optimización pendiente: un único índice de entrada por llamada.
