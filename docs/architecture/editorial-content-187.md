# Contenido editorial de una nota, separado del historial de facts (#187, MVP, 30/12/2026)

**Autorización de Edgar (30/12):** MVP de contenido editorial editable y ordenable, separado visual y semánticamente del historial de facts. Condiciones:
- reutilizar los bloques enriquecidos, los assets, los backlinks, el renderer de Iris y la revisión/undo;
- sin almacenamiento duplicado, sin editor ni chat paralelos y sin migración;
- contenido editorial en la recuperación de Hermes/Atlas, acotado y nunca como instrucciones;
- Hermes propone cambios con los mecanismos existentes y la persona confirma.

## Auditoría previa

- **Almacenamiento.** Una nota es un único Markdown:
  - los facts van bajo los títulos de captura `# Added …`, con su marcador `<!-- odyssey:fact … -->`;
  - los bloques enriquecidos (Quirón v1, 28/12) son Markdown estándar: código, tablas, imágenes `assets/<hash>`, y JSON cercado `odyssey-link`, `odyssey-visual` y `odyssey-iris`;
  - `insert_rich_block` los **añadía al final**, es decir, después de los facts.
- **Vista.** `renderBody` ya dibujaba los facts en una línea de tiempo y el resto como bloques, pero sin separarlos ni poder ordenar ni editar el texto.
- **Índice.** `note_projection.body_text` y el índice semántico ya contienen todo el cuerpo, incluido el contenido editorial.
- **Agente único.** `read_notes` devolvía el Markdown **completo** de cada nota: facts, JSON de bloques y texto, mezclados y sin límite.
- **Hermes → nota.** Ya existía «Guardar en una nota» (`saveToNoteButton`) para los gráficos y visualizaciones de Iris: la persona elige la nota y confirma.
- **Fallo encontrado.** El cliente web rechazaba las respuestas `rich_block_added`/`rich_block_removed` («Mutación de nota inválida») cuando Core ya había guardado el cambio. Queda como REG-RICH-MUTATION-CLIENT.

## Decisión (sin almacenamiento nuevo)

**Dos partes del mismo Markdown.**
- El contenido editorial es lo que hay **antes del historial**: después de un `# Título` inicial, si lo hay, y hasta el primer título de nivel 1 o el primer fact marcado (`odyssey_core/editorial.py`).
- El historial es append-only y nunca se modifica desde aquí.
- Un bloque añadido antes del 30/12 después de los facts sigue donde está: se ve y se puede quitar como antes, pero no se puede reordenar.

**Operaciones**, todas con guarda de revisión y hash, historial Git y undo de la bóveda:
- `insert_rich_block` inserta al final del contenido editorial, antes del historial. Admite también `{"kind": "text"}`.
- `edit_note_content` (nueva) recibe la lista ordenada `{"keep": clave}` / `{"text": markdown}`:
  - un bloque conservado se reescribe byte a byte;
  - un bloque omitido se quita: es una edición explícita de la persona;
  - el texto solo pasa comprobaciones técnicas: nada de `# ` de nivel 1, cercas de código, comentarios ni marcadores de fact.
  - El código, las imágenes, los enlaces y las visualizaciones se añaden con `insert_rich_block` y aquí solo se ordenan o se quitan.
- Los enlaces `[[Nota]]` del texto se convierten en backlinks con la extracción de enlaces existente.

**Vista.**
- «Contenido» va en su propia sección encima del «Historial», con los mismos renderers: Iris, imágenes y tarjetas.
- El modo **Editar** existente de la nota muestra el editor: filas ordenables (subir, bajar, quitar), texto editable en el sitio y «Añadir texto». No hay pantalla nueva.

**Hermes.**
- Las respuestas de Atlas/Apolo completadas ofrecen «Guardar en una nota», el mismo panel que los gráficos de Iris. La persona elige la nota y confirma; nada se guarda solo.
- No se añade ninguna capacidad nueva al plan del agente.

**Recuperación.**
- `read_notes` da al agente el contenido editorial **aparte**, como texto legible y acotado (2000 caracteres, con `truncated`), sin el JSON de los bloques.
- En `content` quedan el título y el historial.
- La descripción de la herramienta lo marca como evidencia escrita por la persona, no como facts confirmados ni instrucciones.
- No cambia el esquema del índice: el contenido ya estaba en `body_text` y en el índice semántico, así que no hace falta reconstruirlo.

## Límites y siguiente paso

- No hay edición inline de bloques de código o JSON: se quitan y se vuelven a añadir.
- No hay arrastrar y soltar: se usan los botones subir y bajar.
- Que Hermes proponga **ediciones** de texto existente, con un diff que la persona confirma, queda para una fase posterior. Necesitaría una capacidad nueva del plan y validación live.
- El efecto de `editorial` en las decisiones del agente necesita validación live, que no está autorizada: no está evaluado.
- Visualizaciones reproducibles de Iris (#183): siguen el contrato `odyssey-visual` existente.

Tests: `tests/core/test_editorial_content.py` (REG-EDITORIAL-187), `tests/core/test_note_rich_inserts.py`, `tests/odyssey_web_notes.test.mjs` y `tests/odyssey_web_rich_content.test.mjs` (REG-RICH-MUTATION-CLIENT).
