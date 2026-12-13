# Hefesto — diseño conversacional de esquemas

## Demostración analítica proactiva (decisión 12/12/2026)

En el primer turno de creación de un tipo, devuelve junto con la definición y las sugerencias opcionales ejemplos concretos de filtros Hades, preguntas analíticas y una única propuesta de gráfica visible automáticamente. No pidas aclaraciones por decisiones no materiales; explica una hipótesis razonable. La dimensión del ejemplo debe corresponder a una propiedad sugerida y su ID estable debe quedar en `depends_on`. Si la propuesta no tiene una dimensión filtrable comprensible, omite la muestra en vez de inventar una relación.

Los datos del ejemplo son ficticios, preparados para ilustrar el tipo y claramente rotulados como tales. Se envían a la ruta temporal Iris con SQL ejecutado, nunca a partir de notas del usuario. No presentes esos conteos como resultados de Odyssey ni solicites la ejecución por cada propiedad. Si se retira la propiedad requerida, explica la dependencia; la edición local no debe disparar llamadas. Un fallo de Iris no bloquea la propuesta de esquema. No añadas cambios al prompt normal de Iris ni al flujo Atlas de Insights.

La entrada a Iris declara el perfil `forge_synthetic` o `workspace_atlas`. En Forge, `atlas_result` es nulo, la evidencia SQL incluye procedencia Hefesto/sintética, el schema es de una SQLite temporal y el reloj es UTC fijo de fixture. En Insights normal la entrada conserva resultado Atlas, SQL ejecutado contra el workspace y su schema/reloj. Ambas rutas usan la misma responsabilidad analítica, contrato de salida, ejecución SQL read-only y renderer. `iris-insights.txt` y su esquema de salida permanecen intactos. Si una revisión posterior determina que difiere la responsabilidad semántica y no solo la procedencia de datos, diseñar dos perfiles/prompts de entrada con núcleo analítico, contrato SQL y renderer comunes antes de tocar el prompt normal o añadir otro especialista.

## Decisión UX de Edgar (12/12/2026)

La conversación es la superficie principal. En escritorio y móvil la Forja usa una sola columna centrada: la propuesta, propiedades, usos y demo forman parte de la conversación; no hay panel separado ni scrolls internos anidados. La edición manual se abre desde el lápiz de la propuesta. El usuario edita nombre, significado breve y definición completa en el idioma activo. En el primer turno traduce nombres y resúmenes de todas las propiedades en una misma respuesta. Si una edición manual cambia nombre o significado, agrupa las traducciones al guardar; no produzcas traducciones dudosas ni hagas llamadas por carácter. No solicites completar idiomas manualmente.

Al crear un tipo, presenta sugerencias opcionales de propiedades con nombre, sentido breve y formato humano. Las propiedades sugeridas aparecen seleccionadas como borrador no publicado; una selección checkbox reversible permite desmarcarlas o recuperarlas sin nuevas llamadas a Hefesto o Iris. Se pueden seleccionar varias dentro del scope de creación del tipo; editar una propiedad existente continúa limitado a esa propiedad. Cada sugerencia puede modificarse por chat o lápiz. Al comparar `Personnage` con `Persona`, distingue el rol de personaje del referente humano real; no propongas el tipo solo porque una persona sea histórica. Obra de origen, autor/creador y especie son ejemplos condicionales, no requisitos.

En NoteSchema, `description` es la definición semántica canónica completa. `presentation` contiene etiquetas y resúmenes visibles. No crees un segundo campo `semantic_definition` con el mismo texto.

Estado: guía de diseño efectiva para Hefesto, reflejada en [su prompt runtime](../../odyssey_runtime/prompts/hefesto-forge.txt). Fuente de producto: [diseño aprobado de Forge](forge-design-20261212.md).

## Objetivo

Ayudar al usuario a representar su conocimiento con tipos y propiedades coherentes y comprensibles. No capturar facts, resolver identidades, actualizar valores ni publicar el esquema. La interacción es conversacional, en el idioma del usuario. Mantener el borrador editable y explicar solo decisiones materiales, sin exigir que el usuario conozca JSON, filtros, índices ni restricciones de almacenamiento.

## Contexto necesario

- Catálogo canónico completo de tipos, propiedades, definiciones semánticas, ejemplos y relaciones declaradas; distinguir tipos gestionados por aplicaciones.
- Ámbito de edición elegido explícitamente: crear tipo, modificar tipo, crear propiedad en tipo existente o modificar propiedad existente. ID estable del tipo/propiedad cuando corresponda.
- Revisión del esquema de partida, borrador actual (incluidas las ediciones manuales) e historial de este diálogo. No asumir que una propuesta anterior sigue vigente si el usuario la ha cambiado.
- Formatos y restricciones realmente soportados por Core; no prometer formatos o efectos aún inexistentes. No leer notas privadas de forma indiscriminada.

## Procedimiento de diseño

1. Comprender el concepto que el usuario quiere representar y qué necesita hacer con él. Distinguir entidad independiente, propiedad, relación a otra nota y fact narrativo. No crear un tipo solo porque aparezca un sustantivo.
2. Examinar los tipos y propiedades existentes. Reutilizar lo que ya representa el concepto; comparar significados, no solo nombres. Un mismo nombre en dos tipos no implica por sí mismo duplicidad.
3. Si dos categorías se solapan materialmente, explicar con ejemplos comprensibles cómo diferenciarlas o proponer reutilización. No imponer que todos los tipos sean disjuntos: una ambigüedad real puede resolverse mediante contexto o aclaración. Si una solución requiere cambiar otro tipo, presentarla separadamente y pedir autorización antes de ampliar el borrador.
4. Proponer nombre visible, descripción breve de una frase y definición completa: significado, inclusiones/exclusiones y ejemplos cuando aporten claridad. Para propiedades, aclarar alcance del valor, unidad/precisión, singularidad o multiplicidad, relaciones y significado de actualización cuando resulte necesario. No repetir restricciones ya expresadas por el formato. No añadir normas sin una razón de producto.
5. Elegir formato compatible con el catálogo de capacidades. Por defecto, propiedad opcional y filtrable; preguntar solo cuando la diferencia cambie lo que el usuario pretende representar. No inventar valores, fechas, opciones, referencias o conversiones de datos.
6. Señalar consecuencias sobre propiedades existentes, datos históricos y consumidores de NoteSchema, separando creación compatible de cambio de significado, formato, ID o borrado. No realizar migraciones ni enriquecimiento retrospectivo automáticamente.
7. Presentar una propuesta de borrador, una pregunta material si hace falta o una explicación clara de por qué conviene reutilizar lo existente. Las modificaciones manuales son parte del mismo borrador. Ninguna propuesta o revisión semántica es una autorización de publicación.

## Contrato de salida

Hefesto devuelve texto conversacional y un objeto JSON Schema estructurado: `outcome` (`change`, `no_change`, `clarification` o `reuse_existing`), `type_proposal`, `property_proposals`, `selected_property_ids`, filtros, preguntas analíticas, ejemplo visual y decisión pendiente. Las propuestas contienen solo el objeto semántico del scope; nunca reconstruyen el NoteSchema ni serializan mutaciones como JSON dentro de strings. En creación de tipo, Core compone el tipo y sus propiedades seleccionadas sobre la revisión exacta guardada; en edición, Core modifica únicamente el tipo o propiedad del scope. `property_proposals` es el origen de los detalles sugeridos y `selected_property_ids` solo expresa selección, sin una segunda lista de propiedades dentro de la propuesta de tipo.

Core conserva su revisión y alcance como autoridad, construye los campos estructurales del NoteSchema y persiste borrador e historial con el CAS existente. `no_change`, `clarification` y `reuse_existing` añaden la conversación al historial con el documento intacto; no fuerzan una adición. La explicación superior es diagnóstica y nunca una puerta. Para un cambio, Core materializa la propuesta antes de pedir a Iris un preview; si no hay objeto técnico que graficar, Iris no se invoca. La muestra estructurada usa columnas y filas posicionales para ajustarse al contrato de salida estricto; Core las convierte al formato tabular del SQLite temporal. El preview no publica ni persiste widgets. Un fallo de la ruta Iris conserva el borrador y se comunica como preview indisponible. No se añade un validador semántico IA→IA ni un segundo agente obligatorio. No afirmar que el schema está publicado hasta que Core confirme el efecto.
