## Revisión de arquitectura — V4 45/45 y diseño de etapa 2

Leí las instrucciones de la rama, las skills de arquitectura y prompts, el cierre del laboratorio, el diseño de etapa 2 y los callers indicados. Esto es una revisión de diseño en solo lectura; no ejecuté proveedores ni toqué vaults.

### Recomendación

La adaptación más pequeña es usar la salida V4 como **entrada semántica preservada** para los contratos que ya existen, y dejar la resolución de identidades al Core. V4 ya contiene referencias con marcadores, roles y significado; no hace falta crear un resolver nuevo. Pero sus referencias por sí solas no expresan una operación ejecutable ni todas las decisiones de selección que requieren los contratos actuales.

Para cada referencia independiente, iniciar una búsqueda separada con `resolve_existing_entity(reference, context, ...)`. `reference` debe ser el texto de esa mención; `context`, el original literal y el contexto de la proposición pertinente. El NoteSchema vigente ya se pasa al resolver. Cuando una referencia dependa de otra —por ejemplo, un miembro identificado mediante relaciones— resolver primero el ancla y pasar esa evidencia a la resolución dependiente. Conservar los resultados para que cada identidad se resuelva una vez y se reutilice; no repetir la búsqueda al preparar el write.

### ¿Selección semántica antes de recuperar, o resolver con herramientas?

Hace falta una decisión semántica de **qué significa la petición**: READ o WRITE, qué fragmentos son referencias, qué relación tienen con la afirmación, si el usuario pide un miembro o un conjunto, y qué propiedades, fecha, owner propuesto o filtros expresa. Esa decisión no es una selección de identidad. La IA no debe elegir IDs ni candidatos.

La opción más pequeña es una etapa semántica con acceso a los resultados de las herramientas de resolución ya existentes. El modelo interpreta y pide resolver las referencias; el Core devuelve candidatos/evidencia; el modelo decide cómo encajan esos resultados en la operación. Así, una referencia independiente se busca individualmente, y una dependiente puede esperar a su ancla. La alternativa de que una etapa emita de antemano filtros y selecciones completas reduce llamadas iterativas, pero eleva el riesgo de reconstruir otro planificador grande y de filtrar demasiado pronto.

Esto todavía necesita un contrato de etapa 2: la IA debe conservar el original y el significado de V4, no reinterpretar la frase destruyendo roles, negación, atribución o alcance; Core debe comprobar las identidades propuestas y abstenerse ante ambigüedad. El documento de diseño acierta en que el `owner` de V4 es evidencia orientativa, no una orden de destino. La distinción entre ocurrencia cotidiana fechada y dato de entidad que solo contiene una fecha tampoco queda resuelta por V4 sola.

### Reutilización concreta

- `resolution.py::resolve_existing_entity` ([línea 173](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/odyssey_core/resolution.py:173)) ya combina exact/alias local, candidatos MiniLM y una decisión contextual limitada a esos candidatos. Acepta texto de referencia y contexto, no toda la proposición.
- `write_target.py::decide_write_target` ([línea 58](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/odyssey_core/write_target.py:58)) ya reutiliza ese resolver y añade filtros del NoteSchema, SELF autenticado y la ruta Calendar gestionada. Para una referencia suelta, su caso `reference_lookup_only` puede ser útil; su función principal sigue siendo elegir un target de escritura.
- `reference_preflight.py::preflight_write_action` ([línea 92](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/odyssey_core/reference_preflight.py:92)) prepara una tabla inmutable de destinos y asigna IDs/rutas de CREATE sin persistir. Expresamente evita resolver cada unidad por ocurrencia y sus resultados deben reutilizarse al enlazar facts.
- `application.py::execute_request` ([línea 214](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/odyssey_core/application.py:214)) es el camino que hoy llama al planner una vez y pasa sus acciones a Core. `_execute_write` ([línea 1036](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/odyssey_core/application.py:1036)) ejecuta preflight y materialización; por tanto, la etapa propuesta aún **no está conectada** como etapa de resolución independiente.
- `SemanticWriteIntent` y `compile_semantic_write` ([línea 116](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/odyssey_core/semantic_write.py:116), [línea 654](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/odyssey_core/semantic_write.py:654)) ya ofrecen una representación dinámica basada en NoteSchema y la compilan al contrato existente de `WriteAction`. Conviene reutilizarlas, pero V4 no se convierte directamente en ese intent: faltan decisiones de operación, destino, selección y mutación.
- `relational_resolution.py::resolve_relational_reference` ([línea 86](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/odyssey_core/relational_resolution.py:86)) resuelve anclas, evidencia actual de relaciones y miembros. `semantic_sets` selecciona facts o miembros solo dentro de evidencia suministrada; no sustituye al resolver de identidad.
- `composition.py::build_runtime_from_environment` ([línea 1158](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/odyssey_runtime/composition.py:1158)) ya compone embedder local, índices, reasoner contextual, writer, selectores de facts y conjuntos. `semantic.py::FastEmbedTextEmbedder` ([línea 64](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/odyssey_core/semantic.py:64)) confirma que MiniLM aporta ranking local, no identidad decidida.

### Semánticas aún por fijar

V4 preserva la proposición y las referencias, pero no basta por sí solo para decidir:

- intención y forma ejecutable de READ/WRITE, incluido el límite actual de un fact nuevo;
- resolución de co-referencias y repetición de una referencia sin vincular cada marcador destructivamente;
- anclas y orden cuando hay referencias dependientes o consultas relacionales;
- filtros, selección de facts previos frente a valor nuevo, y cardinalidad de miembro frente a conjunto;
- destino/propiedad del conocimiento, fecha de ocurrencia frente a fecha como atributo;
- creación vacía frente a identidad irresuelta, ambigua o no tipada;
- si un owner sugerido está suficientemente sustentado por el contenido y la política vigente.

La etapa semántica debe proponer estos significados; NoteSchema, Core, SELF autenticado y `managed_by` deben limitar lo ejecutable. No añadir ramas por caso ni tipos ordinarios codificados.

### Primer ensayo read-only

Primero recargar los **45 recibos V4 originales preservados**, comprobando que siguen siendo byte/hash-identical y que sus 85 referencias, marcadores, proposiciones y adjudicaciones quedan intactos al preparar una entrada para etapa 2. No volver a llamar V4. Después, sobre fixtures aisladas y lectura solamente, registrar qué referencias son independientes o dependientes y qué evidencia producirían los resolvers existentes; inspeccionar resultados y fallos caso por caso. El primer pase no necesita fijar un JSON nuevo ni validar wording. No debe escribir notas, llamar contextual reasoner/proveedor ni declarar que demuestra selección semántica o ejecución física.

**Estado:** el código actual implementa la resolución, el preflight, los contratos de write y la composición descritos; no implementa todavía la etapa 2 propuesta ni el paso IA-herramientas-IA. La integración concreta debe decidir cómo transportar referencias V4 y reutilizar bindings sin invocar el preflight dos veces.


Nota posterior: V4 ya no emplea marcadores artificiales. El usuario ha aclarado que no quiere un orden obligatorio de resolución de anclas; backlinks son evidencia de la nota en búsqueda común. Ver diseño fase 2 actualizado.
