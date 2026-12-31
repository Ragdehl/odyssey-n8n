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

## Segunda iteración: pestañas, cuaderno y menciones «@» (31/12/2026)

**Origen.** Edgar rechazó la validación móvil (comentario del 31/12 en #187):
- el menú + no ofrecía texto normal;
- el contenido se veía junto a los facts.

Pidió pestañas reales en cualquier nota, un contenido estilo cuaderno, menciones «@» con el selector común de notas y comprobar la recuperación contextual de Atlas/Hermes, no solo `read_notes`. Antes de tocar nada se comprobó DEV: `c08f05ae`, marcador web y assets versionados con `?v=<commit>` coincidentes, y `push-sw.js` sin caché de fetch. Las capturas, por tanto, mostraban la versión desplegada.

**Vista** (`odyssey_web/notes.js`; el cuaderno vive en `odyssey_web/rich-content.js`, junto a `richComposer` y `renderRichBlock`, para no abrir una ruta pública nueva en el túnel de DEV):
- **Pestañas.** Toda nota tiene tres pestañas reales (`role="tablist"`, flechas izquierda/derecha):
  - **Contenido**: el contenido editorial en modo lectura limpio, sin botones en los bloques;
  - **Historial**: los facts propios y los entrantes;
  - **Relaciones**: «Referenciada por», «Contiene» y «Mencionada en».

  La cabecera, las propiedades y las etiquetas son comunes y van encima de las pestañas, sin repetirse dentro. Una nota abre en Contenido si tiene contenido o no tiene facts; si no, en Historial.
- **Cuaderno.** Con «Editar contenido» («Escribir» en una nota vacía):
  - hay un + arriba, entre cada par de bloques y abajo, con Texto, Título, Imagen, Enlace, Código y Visualización;
  - cada bloque se edita en el sitio (texto, título, código y lenguaje), se sube, se baja o se quita;
  - todo se guarda en un único `edit_note_content`.

  El código solo se muestra y nunca se ejecuta. El botón de enlace de la cabecera abre este mismo menú al final: ya no hay un segundo compositor.
- **«@».** Escribir @ y un nombre lista notas existentes:
  - las da la consulta ordinaria de notas (`query` local), con sus permisos, sin IA y nunca la propia nota;
  - los homónimos se distinguen por tipo y fecha de creación;
  - se maneja con teclado (flechas, Intro, Tab, Esc) o tocando la opción.

  Al elegir, el texto muestra «@Nombre» y se guarda como `[[@<id>|Nombre]]`. Si no se elige nada, el texto queda literal. Al editar, los enlaces existentes se muestran como «@Etiqueta» y vuelven intactos.

**Core** (sin almacenamiento, índice ni migración nuevos):
- `edit_note_content` acepta también `{"block": {...}}`: un bloque nuevo en cualquier posición, con las mismas comprobaciones e id que `insert_rich_block` (`rich_block_markdown`).
- Cada `[[@<id>|label]]` se convierte en el wikilink estable que Core ya escribe para las referencias de facts (`[[ruta|label]]`). El id debe corresponder a una nota activa distinta de la propia; si no, `EDITORIAL_MENTION_UNAVAILABLE`. Los backlinks existentes lo ven sin cambios.
- Cada aparición de backlink lleva `in_content`: está en el contenido editorial de la nota origen, con la misma frontera que `editorial.region`. Viaja como `content: true`, y el cliente la muestra en Relaciones («Mencionada en»), no como fact.

**Recuperación contextual** (comprobada en tests offline, sin gasto live):
- el texto que se embebe (`build_semantic_retrieval_text`) y la búsqueda local ya incluían el contenido, con la etiqueta visible de la mención y sin la ruta;
- `read_notes` lo da aparte, en `editorial`;
- `explore_relations` marcaba los enlaces del contenido como «links inside facts». Ahora distingue `via: "link"` (historial) de `via: "text_link"` (contenido editorial: escrito por la persona, no facts confirmados), y su descripción lo dice.

  Consecuencia: el texto sin marcar anterior a cualquier historial cuenta como contenido, la misma frontera que `read_notes` aplica en DEV desde el 30/12. El efecto en las decisiones del agente **no está evaluado en live**.

**Fallos encontrados en el smoke móvil** (Chromium 390×844, servidor real y `handle_api` real sobre bóveda sintética):
- los códigos de Core (`EDITORIAL_UNCHANGED`…) se mostraban como error genérico, porque el cliente buscaba el código en el mensaje y no en `code` (REG-EDITORIAL-ERROR-CODE);
- el bloque nuevo no recibía el foco, porque se enfocaba antes de estar en la página.

Ambos están corregidos.

**Límites.**
- La edición es Markdown en un textarea, no WYSIWYG, y no hay arrastrar y soltar.
- Una imagen nueva no se previsualiza hasta guardar.
- Los homónimos creados el mismo día solo se distinguen por el tipo.
- El undo inmediato tras insertar un bloque desde la cabecera desaparece con el compositor antiguo; queda el historial Git de la bóveda.
- Hermes sigue sin proponer ediciones con diff.

## Tercera iteración: Iris sin JSON, editor compacto y formato (31/12/2026)

Origen: comentario de validación móvil 8248531927 en #187. Las pestañas, Relaciones y «@» se aceptaron.

- **Sin ejemplo ni JSON.** Se retiran el ejemplo de neurona y la opción «Esquema interactivo (JSON)» del panel de añadir (`richComposer`). Las visuales ya guardadas en notas no se tocan: se muestran igual y se pueden mover o quitar en el cuaderno, sin regenerarse al abrir.
- **«Crear con Iris».** No se añade ninguna operación ni mecanismo. El cuaderno abre el mismo hilo que el «+» de la nota (`odyssey:add-fact-from-note`, con la nota como origen) dirigido a Iris, con el mismo `addressed_agent` que «@Iris». Iris responde en su modo visual de siempre (`iris_converse`): una ilustración, una pregunta o un límite. La vista previa es ese hilo, y la confirmación es «Guardar en esta nota: «X»», que `saveToNotePanel` ofrece primero cuando el hilo tiene nota de origen; guarda con el mismo `insert_rich_block` (al final del contenido, con historial). Para modificar la visual, se le pide a Iris en el mismo hilo: ella recibe su última ilustración (`previous_visual`). El texto explica lo que Iris hace de verdad: esquemas, diagramas, maquetas y simulaciones, nunca fotos ni imágenes raster. Si el cuaderno tiene cambios sin guardar, pide guardarlos o cancelarlos antes.
- **Fallo previo corregido (REG-IRIS-SAVE-SHAPE).** «Guardar en una nota» bajo una ilustración de «@Iris» en un hilo, y en el relé de Olimpo, enviaba `data: {spec}`, y Core lo rechazaba siempre.
- **Compacto en el móvil.** Los botones de mover y quitar y los puntos de inserción de al lado solo se muestran para el bloque seleccionado; sin selección, solo quedan el primero y el último. Enfocar un bloque lo selecciona, así que todo sigue al alcance del teclado. Los bloques que no son texto se pueden enfocar. Los objetivos táctiles son de 2rem y hay menos espacio entre bloques. El foco de un bloque nuevo va a su texto y, tras mover, a una flecha activa.
- **Barra de formato.** Antes de añadirla se comprobó qué Markdown dibuja el modo lectura: títulos, listas, enlaces `[[…]]`, código en bloque, imágenes y tablas. La negrita, la cursiva, el código en línea y `[texto](url)` se veían literales; Core no los proyecta y la web los pinta ahora en el contenido (`appendInlineMarkdown`), elemento a elemento con `textContent`; un enlace solo se crea para http(s) y abre en otra pestaña. Los facts del historial no cambian. La barra ofrece negrita, cursiva, título `##`, lista `-`, código, enlace y «@», y edita a través del editor del navegador (`execCommand insertText`), así que el deshacer nativo sigue funcionando (comprobado en Chromium). No hay subrayado: Markdown no lo tiene y las notas no guardan HTML.

Límites:
- Una visual creada con Iris se añade al final del contenido, no en el punto donde se pidió (se mueve después).
- Una visual ya guardada no se puede modificar con Iris desde la nota sin un mecanismo nuevo; se pide en un hilo nuevo y se guarda otra.
- La negrita no se combina con una mención dentro del mismo tramo.
- Las listas numeradas se muestran con viñetas (comportamiento previo).
- El efecto live de Iris no se ha evaluado (sin gasto autorizado).
