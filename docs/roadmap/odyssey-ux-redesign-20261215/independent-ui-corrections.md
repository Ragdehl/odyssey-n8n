# Revisión independiente de ChatGPT — 15/12, 16:09

Dos fallos de presentación observados en la campaña real de Codex, corregidos de forma acotada en los archivos que no estaba editando (comprobación de diff previa). No se tocó ningún prompt, IA, schema, runtime, workflow ni dato DEV. Mantener las correcciones al cerrar el candidato; no es necesario repetir llamadas al proveedor para verificarlas.

## Menú lateral

La evidencia `evidence-language-ca.json` mostraba `Conversaciones`, `Activas`, `Completadas`, `Archivadas` y botón `Nuevo chat` en CA. `ui-text.js` ya tiene las traducciones en `REDESIGN_CATALOG`; `preferences.js:applyLanguage` solo buscaba en sus propios `STRINGS` y `EXTRA_STRINGS`. Se reutiliza `uiText` como fallback (sin escribir claves desconocidas) y se localizan `#new-chat`, búsqueda, filtro, feed y preferencias. Prueba de sidebar en los cuatro locales y persistencia de selección: las 4 pruebas de `tests/odyssey_web_preferences.test.mjs` pasan. Ningún texto histórico ni fact se retraduce.

## Vista previa de fecha de Hefesto

SQLite sintético `forge_drafts`: revisión 2, `data_naixement`, `value_type=date`, `constraints={format:date}`, `required=false`; approved_revision/published_revision NULL. Fixture activa solo contiene formatos date/{}, integer/{}, string/{}. `humanFormat` ya distinguía date correctamente; el problema real es que el desplegable construía las combinaciones a partir del schema activo, no incluía la combinación exacta del borrador y seleccionaba automáticamente Texto. `candidateFromInputs` copiaba esa selección al preview y podría arrastrarla al guardar. Se incluye/selecciona la combinación exacta ya presente en el borrador cuando no existe en el catálogo, sin alterar los formatos para una propiedad sin propuesta. Regresión nueva abre Forja con el borrador date/{format:date} y catálogo sin combinación, verifica select, preview «Data», tipo persistido intacto y ausencia de update/approve/publish. Las 40 pruebas de `tests/odyssey_web_notes.test.mjs` pasan. El doble DOM ahora representa options, selección inicial e insertBefore; también mantiene el binding local de humanFormat al exponerlo al test. `git diff --check` PASS.

## READ Iris real

La primera entrega falló por conectividad al runtime, no por una salida de Iris. Tras recuperación, lectura directa de SQLite sintético confirma request completed, modo READ, una operación READ completed, `NO_CHANGES`, autor atlas, y `thread_visualization` con título «Distribució de notes per tipus» y filas [[book,1],[calendar_day,1],[document,1],[person,3],[place,1],[project,1],[vehicle,1]], total 9. El log del navegador muestra gráfico y mismos valores, etiquetas en catalán. La lectura no requiere otra llamada al proveedor para verificar estas filas. Se observó que el vault sintético permanece limpio. Codex debe conservar su propia evidencia completa y comprobar la representación final Atlas/Iris.

Estas dos correcciones de UI y sus tests se han hecho durante la campaña, después de las capturas iniciales. Antes de deploy incluir archivos y esta nota en el candidato, ejecutar checks focales y verificar que los assets desplegados corresponden al commit final. No utilizar las capturas antiguas con «Text» y etiquetas españolas como PASS de estas correcciones. No lanzar otro Codex ni reiniciar la sesión que está usando el worker.
