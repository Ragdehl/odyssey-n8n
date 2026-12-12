# Propuesta: propiedades Note genéricas

**Estado: integración de producto de esta entrega. El despliegue DEV se determina por el marcador registrado en `scripts/odyssey-dev status`; esta nota no lo infiere.** Esta nota conserva el diseño inicial como antecedente; las decisiones efectivas y límites implementados figuran en “Ejecución autorizada y evidencia”. Timeline/Gantt sigue fuera de alcance.

## Objetivo y límites

Una propiedad Note expresa una relación tipada y consultable entre una nota propietaria y otra nota. Debe permitir resolver referencias por identidad, mantener integridad y ofrecer filtros/consultas deterministas con los índices existentes. La fuente de verdad seguiría siendo Markdown/frontmatter; SQLite sería una proyección reconstruible, igual que los facts y enlaces actuales.

No se introducen una capa de grafos aparte, workflows, estados, automatización de lifecycle ni reglas por idioma o tipo de nota. Un esquema puede declarar una relación, pero la IA conserva la interpretación de qué quiso decir el usuario. Una referencia no crea por sí sola el destino ni lo inventa.

## Forma candidata del esquema

Propuesta inicial de campo dentro de `properties`:

```json
{
  "id": "project",
  "value_type": "note",
  "required": false,
  "description": "Project this task belongs to.",
  "constraints": {
    "target_types": ["project"],
    "hierarchy": false
  },
  "filterable": true
}
```

Forma y reglas propuestas (salvo la decisión de cardinalidad múltiple indicada arriba):

- El valor almacenado es un ID lógico estable de Note, nunca título, ruta ni nombre de archivo. El destino puede renombrarse sin reescribir referencias.
- `target_types` es opcional e igual para ambas cardinalidades: si se omite, no añade una restricción de tipo; si aparece, contiene IDs canónicos permitidos según el NoteSchema inyectado. La validación de lista vacía/duplicados sigue pendiente. No se crea un tipo por defecto.
- `value_type: "note"` representa una referencia singular: un ID estable.
- `value_type: "array[note]"` representa varias referencias: una lista de IDs estables, únicos y con orden de presentación conservado. Ese orden no expresa precedencia, prioridad ni secuencia de ejecución. La cardinalidad múltiple está aprobada; esta sintaxis y los detalles de persistencia/validación siguen siendo propuesta.
- Las operaciones sobre una lista deben añadir, quitar o reemplazar miembros explícitamente y preservar todos los demás miembros. No se interpreta una actualización parcial como reemplazo total. La lista vacía puede distinguir “ninguna referencia” de “campo ausente” únicamente si el modelo actual de propiedades/frontmatter conserva esa distinción; comprobarlo antes de fijar el contrato. Si el modelo no la conserva, decidir otra representación antes de implementar.
- La resolución debe ser exacta por identidad. Un único destino resuelto permite operar; una ambigüedad requiere aclaración antes de alterar la propiedad. No confirmar una operación parcial como completa. Un fact enlazado y una propiedad Note pueden coexistir como conocimiento complementario, pero la misma relación no debe duplicarse como enlaces de fact y propiedad dentro de una misma operación.
- `hierarchy` ausente o `false` significa relación semántica general. Solo `true` declara que esa propiedad concreta forma una jerarquía y habilita rechazo de self-reference y ciclos para esa relación. No se prohíben ciclos en el resto del modelo.
- La UI puede presentar una propiedad como selector de nota o mostrar un nombre de tipo `Note`; el contrato persistido sigue siendo `note` + ID y restricciones.

Ejemplos de declaración, sin registrar tipos/properties de producto en este cambio:

| Propiedad hipotética | Tipos destino | Jerarquía |
| --- | --- | --- |
| Task.project | `project` | No |
| Task.parent_task | `task` | Sí |
| Task.assignee | `person` | No |
| Document.project | `project` | No |
| propiedad declarada en cualquier tipo | omitido: cualquiera | No |

`parent_task` sería una posible relación jerárquica entre Tasks, pero no se reintroduce el contrato histórico de Tasks ni su lifecycle. La estructura de Task tampoco determina estados, tableros, fechas, ejecución ni automatización.

Ejemplo futuro de cardinalidad múltiple, solo para ilustrar el contrato y sin registrar Task en el esquema de producto:

```json
{
  "id": "depends_on",
  "value_type": "array[note]",
  "required": false,
  "constraints": { "target_types": ["task"] },
  "filterable": true
}
```

`Task.depends_on` expresa dependencias Finish-to-Start entre Tasks. Es una relación de planificación, no jerarquía `parent_task`; no impone bloqueos de estado, fechas, orden de ejecución ni scheduling automático. Si un análisis futuro de Timeline encuentra un ciclo en el grafo de dependencias, debe detectarlo e informar que no puede calcular el timeline afectado; no debe imponer un workflow ni impedir por sí solo el uso/edición de la propiedad. La política de ciclos para propiedades declaradas jerárquicas permanece separada.

## Resolución y escritura

1. **Vesta** recibe el NoteSchema y distingue propiedad usada para SEARCH de valor nuevo WRITE, conservando esa responsabilidad y operandos. No resuelve IDs ni decide que una coincidencia es la identidad correcta.
2. **Atlas** busca por identidad/contenido y aplica tipos destino declarados como restricciones del campo. Debe devolver evidencia, candidatos y ambigüedad reales; una búsqueda sin resultado no autoriza a fabricar una nota.
3. **Gaia/Core** resuelve el candidato a identidad estable con la evidencia existente. La resolución es exacta; ante ambigüedad se solicita aclaración antes de modificar la propiedad. Un campo ausente no equivale a cualquier candidato. No hay falso enlace ni sustitución por título/ruta.
4. **Vesta y Core** transmiten el ID confirmado y el campo declarado. Core comprueba integridad técnica: ID existente, destino activo, tipo permitido, permisos y reglas de jerarquía declaradas. Estas comprobaciones son de almacenamiento, no validadores semánticos IA→IA.
5. **Hades** expone el valor y permite editarlo mediante búsqueda/selector de notas, usando las mismas capacidades de resolución. Para `array[note]`, el selector permite añadir/quitar miembros y reemplazar la lista solo mediante acción explícita, conservando el resto al añadir/quitar. Eliminar o cambiar una referencia solo muta la propiedad de la nota seleccionada, con revisión/hash y permisos actuales; no reescribe otras notas. La interacción concreta del selector múltiple queda por diseñar.

Si una etapa no puede resolver el destino, no persiste un ID provisional como si fuera confirmado. La representación de una referencia pendiente dentro de propiedades (cola separada, objeto tagged o solo contexto de operación) es una decisión pendiente: no se debe encajar un nombre libre en un campo `note` que promete integridad. Hasta decidirlo, el fallback seguro es no aplicar ese cambio de propiedad y comunicar la resolución pendiente, preservando los facts/texto autorizado que puedan guardarse fielmente de forma independiente.

## Markdown, integridad y ciclo de vida

Persistir IDs en frontmatter protege identidad ante renombres, pero es menos legible que `[[wikilinks]]` y puede exponer detalles técnicos al editar archivos a mano. Persistir títulos/rutas mejora lectura humana, pero rompe al renombrar o mover notas y crea ambigüedad. La propuesta prioriza ID estable en frontmatter y deja a UI la presentación del nombre actual.

Los enlaces inline actuales en Markdown continúan siendo facts y backlinks textuales. Una propiedad Note no duplica el mismo hecho dentro del cuerpo. La interfaz puede presentar ambos en una misma sección de relaciones, con origen distinguible (propiedad estructurada o fact enlazado), mientras el índice conserva provenance suficiente para editar solo el origen correcto.

- **Rename/move:** no altera el ID guardado; la proyección resuelve el nombre/ruta vigentes.
- **Soft delete:** propuesta: conservar el ID y marcar la referencia como no disponible/retirada al mostrarla; no borrar ni sustituir silenciosamente el valor. La política de filtros sobre destinos borrados debe decidirse explícitamente.
- **Hard delete/retención:** no está autorizada por este diseño. Si existiera, requiere decidir rechazo, tombstone o referencias rotas visibles; nunca una resolución por nombre que conecte otra identidad.
- **Restore:** vuelve a resolver el mismo ID; una identidad distinta con mismo nombre no hereda la relación.
- **Destino con tipo cambiado:** el esquema puede dejar de admitirlo. La validación y UI deben mostrar incompatibilidad para reparación explícita; no cambiar el ID automáticamente.
- **Jerarquía:** al declarar `hierarchy: true`, la escritura comprueba que origen y destino sean distintos y que agregar la arista no cree ciclo en esa relación/campo. Relaciones generales no ejecutan esa consulta ni reciben esa restricción.
- **Permisos/workspace:** resolver y escribir respetan el espacio autorizado. No se confirma existencia de destinos inaccesibles, no se filtra su título, y no se escribe un ID que el actor no puede referenciar bajo la política aún por acordar.
- **Ámbito y límites:** cada operación se limita a la nota propietaria, la propiedad declarada y el espacio autorizado. Los límites de cantidad/tamaño de miembros, paginación de selectores y comportamiento ante listas grandes se deben definir técnicamente; no deben truncar escrituras ni consultas silenciosamente.

## Índice, consultas y backlinks

Reutilizar el índice SQLite existente y su reconstrucción desde Markdown. Añadir una proyección genérica propiedad-origen/ID-destino, o extender la proyección `properties` actual si su esquema ya puede representar el ID sin perder cardinalidad/provenance. No crear un almacén de grafos paralelo.

Una tabla relacional dedicada hace explícita la identidad destino y permite índices/filtros; extender `properties` reduce cambios de esquema, pero su valor actual está orientado a valores escalares. La decisión debe basarse en el esquema SQLite vigente y en la ruta común de refresh/rebuild antes de implementar. En ambas opciones la fuente canónica sigue siendo el frontmatter Markdown; el índice no constituye autoridad.

Consultas conceptuales para propiedad singular o cada miembro de una lista (el esquema SQL es ilustrativo):

```sql
-- Notas que apuntan a un proyecto estable
SELECT source_note_id
FROM note_references
WHERE property_id = :property_id AND target_note_id = :project_id;

-- Relaciones salientes de una nota
SELECT property_id, target_note_id
FROM note_references
WHERE source_note_id = :note_id;

-- Backlinks estructurados al mismo destino, junto a enlaces derivados de facts
SELECT source_note_id, property_id
FROM note_references
WHERE target_note_id = :note_id;
```

El nombre `note_references` es ilustrativo, no una decisión de tabla. Un índice por `(target_note_id, property_id)` sirve backlinks; `(property_id, target_note_id)` sirve filtros; `(source_note_id, property_id)` sirve lectura de propiedades. El rebuild debe validar cada fuente contra el NoteSchema activo y conservar el hash de origen para descartar proyecciones obsoletas.

Los backlinks existentes que cuentan wikilinks del cuerpo deberían incluir también cada miembro de las referencias Note, pero etiquetarlos por origen y no fingir que son ocurrencias Markdown. El mismo `target_note_id` debe resolverse por ID en ambos caminos; los contadores pueden agregarse en presentación sin duplicar la referencia subyacente.

Atlas podría seleccionar destinos por una relación exacta mediante el índice/SQL de solo lectura ya disponible. La consulta debe limitarse a campos y operadores declarados; un target type ausente no se estrecha automáticamente. Para listas, un filtro `contains` busca una coincidencia exacta de ID miembro, no texto parcial. Backlinks y filtros consideran cada miembro sin atribuir semántica al orden. Iris puede usar esas relaciones confirmadas como dimensiones para agrupar/filtrar (por ejemplo, facts por proyecto o responsable) solo cuando el usuario pide ese análisis y la consulta respeta el contrato de propiedades. Iris no infiere pertenencia, estado ni jerarquía a partir de proximidad o texto.

## Compatibilidad y migración

- No convertir wikilinks históricos en propiedades Note automáticamente: los enlaces pueden ser facts, referencias incidentales o relaciones ambiguas.
- Una migración futura tendría que ser por campo/tipo declarado, revisar candidatos de destino, preservar el body original y ofrecer dry-run con recuento de pendientes/ambigüedades. La autorización de migración queda aparte.
- Notes sin campos Note siguen siendo válidas. Versionado de schema y lectura de frontmatter deben definir cómo se detecta un valor `note` desconocido: fallo seguro al escribir, y diagnóstico explícito al leer datos antiguos.
- No traducir IDs, etiquetas ni valores persistidos. Los nombres visibles son presentación derivada del destino.
- Fact + propiedad pueden expresar conocimiento complementario. La propiedad no reemplaza ni borra un fact humano append-only, y un fact no se copia al destino solo por existir una relación.

## Entrega incremental candidata

1. **Contrato y decisión:** aprobar forma de schema, representación de IDs, unresolved, delete/restore, permisos y política de índice.
2. **Core aislado:** esquema sintético, validación de integridad, lowering de operaciones y pruebas SQL/filtros sobre fixtures. Sin proveedor ni runtime HTTP.
3. **Índice/READ:** rebuild y refresh existentes, Atlas exact lookup y backlinks con evidencia de origen; verificar rename, soft-delete, restore y consulta.
4. **WRITE/Hades:** selector de referencias resueltas y edición singular y múltiple con revisión/hash, permisos y feedback de ambigüedad/pendiente; para listas, operaciones explícitas sin pérdida accidental de otros miembros.
5. **Iris/Atlas/SQL:** habilitar filtros exactos (`contains` para listas), backlinks por miembro y dimensiones declaradas; verificar índice/rebuild/refresh y que Vesta/Atlas transmitan el campo y operandos sin inferir semántica. Evaluar aparte que Iris no infiera lifecycle.
6. **Timeline futuro:** posible vista/análisis de dependencias `Task.depends_on`, fuera de la implementación de propiedades y sin autorización actual. El análisis detectaría ciclos e informaría imposibilidad de cálculo; no impondría workflow. No implementar scheduling, bloqueo de estados, fechas ni Gantt por esta propuesta.
7. **Integración final:** una vez estable la cadena, campaña física autorizada en la fase correspondiente. Ninguna fase previa implica certificación E2E.

## Decisiones que siguen siendo del usuario

1. ¿`value_type: "note"` representa IDs estables en frontmatter o se prefiere otra forma serializada compatible con Markdown?
2. ¿Qué significa `required` para una relación singular y se necesita un estado explícito de referencia pendiente persistida?
3. ¿Una propiedad sin `target_types` permite todo tipo visible y referenciable, incluidos tipos gestionados, o todos los tipos canónicos accesibles?
4. ¿Cómo afectan soft-delete, hard-delete, restore y cambio de tipo a referencias existentes y a los filtros?
5. ¿Las referencias estructuradas deben sumarse a backlinks visibles junto a facts, y cómo distinguir origen en UI?
6. ¿Qué reglas de acceso permiten revelar que un destino existe sin permiso de lectura, y qué implica escribir una referencia hacia él?
7. ¿Conviene tabla SQLite relacional nueva o extender la proyección de propiedades actual tras inspeccionar su forma e índices?
8. La cardinalidad múltiple está aprobada para el diseño. Siguen pendientes la sintaxis final, distinción entre campo ausente/lista vacía, tratamiento de duplicados, edición explícita de miembros, filtros `contains`, compatibilidad y orden (la propuesta conserva orden de presentación sin significado de precedencia).
9. ¿Qué campos declaran jerarquía? La declaración es explícita por propiedad; no se deduce de nombres como `parent` ni se aplica a relaciones generales.
10. ¿Cuándo, si alguna vez, se autoriza migrar wikilinks Markdown existentes a propiedades Note?

## Ejecución autorizada y evidencia — 11/12/2026

La instrucción de Edgar para este worktree supersede las preguntas de diseño anteriores en estos puntos:

- Frontmatter Markdown es canónico: `note` guarda un ID estable; `array[note]` guarda IDs únicos como lista. Ausencia queda ausente; `[]` es lista vacía. El orden solo sirve a presentación. `target_types` opcional omite restricción de tipo; cuando está declarado, limita los destinos permitidos. No se fabrican valores por defecto.
- Se reutiliza el frontmatter y la proyección SQLite `properties` existente, reconstruible desde Markdown; no se añade tabla/grafo. Filtros singulares usan `eq`/`in`, múltiples `contains`; backlinks estructurados muestran el campo de origen, separados de snippets/facts. Rename resuelve nombres por ID al refrescar.
- Core valida ID, existencia activa, tipo declarado y permisos de ejecución ya existentes. Referencias pendientes no impiden conservar el fact autorizado; el lowering omite solo la propiedad no resoluble. El feedback no afirma que la referencia se aplicó. La UI edita singularmente y añade/quita miembros explícitos; el array resultante preserva el resto. Solo `set` reemplaza la lista completa.
- Soft-delete conserva Markdown e ID; restore actualiza el mismo archivo/ID. La mutación restore está expuesta en el contrato de composición. No se implementa hard delete ni una nueva política de acceso.
- Solo `hierarchy: true` activa comprobación técnica de ciclos. `depends_on` no lleva esa marca: no bloquea estado, fechas o ejecución.
- El cambio mínimo de prompt afecta únicamente `odyssey_runtime/prompts/vesta-write.txt`: declara que las referencias de propiedades usan tokens locales ya resueltos, nunca IDs estables inventados, y separa operaciones de miembro de reemplazo. Impacta directamente Vesta y el lowering Core posterior; indirectamente protege el flujo de escritura sin cambiar responsabilidades ni prompts de Hermes/Atlas/Gaia/Nova/Polaris. No se modifican modelos. No se cambió ningún prompt adicional ni modelo. El NoteSchema activo incorpora únicamente las propiedades aprobadas de Project y Task en `config/note-schema.json`; conserva `schema_version` 3 para compatibilidad con las notas existentes. La comprobación de metadata DEV se ejecutó en modo de solo lectura y registró cero notas incompatibles.

La definición integrada en `config/note-schema.json` valida y es la única definición activa: Task conserva sus seis propiedades acordadas y suma únicamente las indicadas en el encargo; Project incorpora solo status, priority y las tres fechas aprobadas. Enum status se filtra por tipo, con dominios distintos (`Project`: planned/in_progress/on_hold/completed/cancelled; `Task`: pending/in_progress/in_review/blocked/completed/cancelled). Los filtros de valores ya presentes en NoteSchema se conservaron. Se inspeccionaron solo frontmatter DEV de forma read-only: 24 archivos Markdown, dos Project, cero Task, cero errores de parseo y cero incompatibilidades; no se leyó ni imprimió contenido de notas ni identificadores, y no se migró contenido. Para conservar la reproducibilidad de los hooks existentes, se restauraron desde el worktree de evidencia los recibos y fixtures históricos que faltaban; los manifiestos/checksums verifican los bytes copiados y no se reescribieron ni se regeneraron. El candidato conserva valores Task documentados previamente como legacy si aparecen en su enum; no incorpora workflow ni app.

### Verificación focal registrada

- `/home/ragdehl/projects/odyssey/.venv/bin/python scripts/validate_note_schema.py config/note-schema-project-task-candidate.json` — PASS.
- `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/core/test_note_queries.py::test_note_property_index_filters_and_backlinks_keep_relation_provenance tests/runtime/test_write_stage_contracts.py::test_vesta_prepared_schema_accepts_note_schema_string_arrays_and_remove_null tests/core/test_direct_note_mutations.py::test_direct_notes_editor_adds_note_array_member_without_replacing_other_members tests/core/test_direct_note_mutations.py::test_optional_enum_property_can_be_explicitly_unset tests/core/test_notes.py -k 'test_note_property_index_filters_and_backlinks_keep_relation_provenance or test_vesta_prepared_schema_accepts_note_schema_string_arrays_and_remove_null or test_direct_notes_editor_adds_note_array_member_without_replacing_other_members or test_optional_enum_property_can_be_explicitly_unset or note_array or reference'` — 6 passed, 28 deselected.
- En selección serial adicional de referencias/índice/Vesta/Enum: `pytest ... -k 'note_property or note_array or reference or vesta_prepared_schema or optional_enum_property_can_be_explicitly_unset'` — 9 passed, 117 deselected; revisión focal de soft-delete, backlinks y lowering — 12 passed, 13 deselected; validación aislada de duplicados, tipo y ciclo jerárquico más mutación de miembros — 3 passed, 75 deselected.
- `node tests/odyssey_web_notes.test.mjs` — anteriormente 28 passed tras los cambios de editor; debe repetirse al cerrar.
- Una ejecución exploratoria más amplia incluyó `test_frozen_first_entity_prompt_keeps_reference_marker_wording` y falló por fixture histórico ausente `docs/experiments/results/nova-first-entity-v1-20261130/nova-facts-first-entity-v1.txt`. No se cambió ese fixture ni se atribuye al código funcional. Debe mantenerse como límite de esa selección.

No se ejecutaron proveedor ni cadena IA. La integración física reportada se limita al despliegue DEV y sus health/marker/assets; no equivale a certificación global. Se repitieron 28 pruebas Notes de Node (28 PASS), validador del candidato (PASS), `compileall` (PASS) y `git diff --check` (PASS). No hay commit.

Hasta resolver estas preguntas, la propuesta no autoriza cambios de prompts, NoteSchema de producto, tipos Task/Project, persistencia, UI ni runtime. La cardinalidad múltiple aprobada es una decisión de alcance de diseño, no aprobación de estos detalles técnicos. Timeline/Gantt sigue siendo idea futura sin implementación autorizada.
