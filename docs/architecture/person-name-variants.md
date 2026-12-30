# Variantes de nombre inferidas para Persona (diseño, 24/12/2026)

Esta es la idea de Edgar, implementada en la rama `fix/identity-refs-20261224`. Todavía no se ha validado en live, no se ha migrado ningún dato ni se ha desplegado.

## Qué existe ya
- `aliases` es un campo de metadatos común a todos los tipos (`metadata_fields`, filtrable). El agente puede escribirlo desde 320d7e8c y el índice lo proyecta en `note_projection.aliases` y `lexical_text`.
- Location ya pide alias declarativamente en su descripción («set aliases to its well-known names in other languages»). Es el mismo mecanismo que su enriquecimiento geográfico.
- Persona no tenía ninguna instrucción sobre nombres alternativos.
- Desde 926bd435, los candidatos de `search_semantic` muestran sus valores filtrables.

## Diseño mínimo
- **Una propiedad declarativa nueva de Persona en NoteSchema:** `name_variants` (`array[string]`, filtrable).
- **Instrucción declarativa en NoteSchema:** la descripción de la propiedad, más una frase en la descripción del tipo Persona que pide rellenarla al crear la persona o cambiar su nombre. Con la propiedad sola se cumplía 1/3; con la frase del tipo, 3/3 (§6 de la auditoría).
- **Detalle de la descripción de la propiedad:** Al crear la persona, o cuando se da o se corrige su nombre, se proponen las formas cortas o variantes **habituales** de ese nombre exacto. Si no hay ninguna habitual, se deja vacío. Nunca apellidos, apodos no dados por el usuario ni nombres de otras personas.
- **Son evidencia candidata y nunca prueban la identidad por sí solas.** VESTA ya aplica las descripciones de propiedades al crear o cambiar una nota. ATLAS ya resuelve por «la evidencia en conjunto», sin aceptar a una candidata solo por ser la única (a4689f94 y 04dac6c2).
- **`aliases` queda para los nombres que el usuario ha usado o confirmado.** No se convierte automáticamente un alias inferido ni una confirmación en alias (decisión vigente).
- **Sin diccionario, código ni reglas en el prompt general.** Es el principio de `generic-semantic-execution.md` del 24/12.

## Consecuencias
- **Índice y búsqueda.** El campo es filtrable: entra en la tabla `properties`, en los valores que muestran los candidatos de `search_semantic` y en `read_notes`. Basta con el refresco ordinario del índice.
- **Hades.** Se ve y se edita como la propiedad «Variantes del nombre».
- **Personas existentes.** No tendrán variantes hasta que se creen o se enriquezcan (el enriquecimiento de notas existentes es débil, auditoría del 23/12). Para rellenarlas haría falta una migración de datos reales, que requiere autorización. Las opciones están en el informe.
- **DEV.** Su NoteSchema es el del usuario: añadir la propiedad es un cambio de esquema que necesita autorización en el deploy.
- **Riesgos.** Sobreinferencia (variantes poco habituales) y una falsa identificación en caso de conflicto. Están cubiertos con los contraejemplos de `tests/regression/cases/person-name-variants.json`.

## Alternativas descartadas
- **Guardar las variantes en `aliases`.** Mezcla lo inferido con lo confirmado.
- **No guardar nada** y dejar que el modelo infiera la variante al buscar. No deja evidencia visible ni consultable, y los resultados de hoy muestran que el modelo duda sin ella.
- **Un campo común a todos los tipos.** Es más general de lo necesario; otros tipos podrían declararlo después en su propia descripción.
