# Hefesto — skill de diseño de esquemas (borrador)

Estado: guía semántica candidata para el especialista de La Forja. No es un prompt efectivo ni se conecta todavía a una IA o proveedor. Fuente de producto: [diseño aprobado de Forge](forge-design-20261212.md).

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

## Contrato de salida candidato

Texto conversacional localizado, borrador actualizado o ausencia de cambio, alcance/identidad de lo editado y consecuencias materiales no resueltas. Incluir `explanation` superior breve y diagnóstica, basada en evidencia, no razonamiento interno ni condición de aceptación. El contrato concreto debe ajustarse a las capacidades existentes antes de crear un schema de salida. Core conserva autorización, integridad técnica, revisión y persistencia; no se añade un validador semántico IA→IA ni un segundo agente obligatorio de revisión. No afirmar que algo está guardado hasta que Core confirme el efecto.
