# Insights V1 e Iris

**Estado:** Insights V1.1 está desplegado y verificado en DEV. El commit funcional es `8bb47c7f` sobre `97c5ed81`, e incluye la guía documental `45b81d12`. La iteración no altera prompts existentes, Atlas/Iris ni contratos del chat ordinario.

## Producto incluido

- Navegación a Feed, Notes, Calendar e Insights mediante iconos SVG en la cabecera; Maps aparece allí como destino deshabilitado «próximamente». El drawer izquierdo conserva preferencias y no ofrece enlaces a pantallas. Los cinco iconos mantienen etiquetas accesibles traducidas. La vista usa los cuatro idiomas de interfaz y los dos temas existentes.
- Cuatro gráficos iniciales calculados por consultas deterministas del índice actual: total de notas, distribución por tipo, 10 notas con más menciones entrantes y serie diaria de creación con 30 fechas (los ceros también aparecen).
- Cada tarjeta muestra título/pregunta y gráfico. Un clic abre el diálogo de configuración; eliminar requiere confirmación. La última tarjeta `+` abre el diálogo de creación. No hay controles permanentes dentro de tarjetas ni botón manual de refresh; el dashboard se consulta al entrar. El layout se edita con pulsación larga y arrastre, o con el botón global de distribución accesible por teclado; dentro del modo hay botones para orden y pasos de tamaño. Cambiar orden/tamaño usa exclusivamente `layout`; no regenera SQL ni llama Atlas/Iris. Las recetas y el layout se guardan bajo el estado del actor autenticado, con una huella del índice/workspace; los valores del gráfico no se guardan.
- En escritorio y móvil se conserva una cuadrícula de dos columnas. Los widgets compactos son cuadrados; los widgets anchos ocupan ambas columnas. Los defaults se ordenan como total (arriba izquierda), distribución (arriba derecha), serie temporal (ancha) y referencias debajo. El donut usa anillo y leyenda compactos.
- En el primer dashboard, solo si siguen presentes exactamente los cuatro widgets iniciales, con las preguntas iniciales y cada orden/tamaño predeterminado intacto, el cliente actualiza el orden y tamaño mediante la API existente `layout`. Si hay widgets añadidos, falta alguno, o se editó pregunta/orden/tamaño, no migra nada. La migración no modifica preguntas, recetas ni datos de notas.
- Las cuatro consultas de base no llaman a IA. Una pregunta añadida/editada explícitamente en Insights recorre la operación READ SQL existente de Atlas, conserva la SQL y filas reales de esa consulta como evidencia de entrada, llama a Iris una vez y ejecuta la receta resultante con el authorizer read-only del `ContextIndex`.
- La receta persistida es SQL con bindings de reloj del workspace. `:insights_today`, `:insights_now` y `:insights_timezone` se resuelven en cada ejecución. La serie diaria usa `odyssey_local_date(timestamp, :insights_timezone)` para convertir timestamps ISO a la zona IANA del reloj, incluidos cambios de horario estacional. El endpoint de navegador no acepta ni transporta SQL.
- Maps tiene icono propio y permanece deshabilitado como función próxima.

## Límites deliberados

- Iris no participa en el READ normal, el planificador, WRITE, Circe ni la escritura de notas. No se modifican archivos de prompt existentes; el prompt y schema nuevos de Iris solo se usan desde el alta/edición explícita de widgets.
- La tarjeta gráfica instantánea dentro de un hilo se aplaza. No hay un contrato de respuesta ordinaria para gráficos ni persistencia del gráfico en los mensajes del hilo; el acceso disponible en V1 es explícito desde Insights.
- El runtime actual mantiene un único índice de workspace compartido. El archivo de recetas/layout sí se aísla por actor y workspace, pero el esquema actual no atribuye cada nota a un actor; por ello una consulta analiza el workspace completo que Notes/Atlas ya exponen. No se simula una partición de datos por usuario que no existe.
- El reloj y zona horaria son los que ya configura el runtime (`TZ`, ahora `Europe/Paris` en DEV); aún no existe preferencia de zona horaria por actor.
- Consultas con más de 200 filas se marcan como error de visualización en vez de truncarse y presentarse como si fueran completas. El panel admite hasta 40 tarjetas para mantener acotadas las operaciones de layout. La consulta conserva el timeout/authorizer existente.
- El dashboard se refresca al entrar, al volver desde otra vista y al terminar un WRITE confirmado cuyo snapshot declara notas afectadas. El layout no ejecuta una consulta analítica nueva. Un cambio en otro dispositivo mientras Insights permanece abierto se recoge la siguiente vez que se entra; el índice no emite una notificación en tiempo real.

## Verificación focal

- `tests/runtime/test_insights.py` + `tests/core/test_context.py`: 50 passed, 2 skips históricos/no aplicables. `tests/runtime/test_runtime_boundary.py -k 'calendar or notes or insights'`: 8 passed (requiere socket local nativo).
- Suite frontend: 7 módulos `tests/odyssey_web*.test.mjs` pasan; `tests/test_odyssey_web_static.py`: 10 pasan. Los casos nuevos verifican defaults intactos, preservación de preguntas/layout ajustados, SVG/leyenda, diálogo y que layout local no genere peticiones analíticas.
- En la validación original de V1, el render aislado de n8n produjo los dos workflows; el inventario coincidió en 19 rutas y 11 módulos browser.
- Prueba live focal sobre índice y bóveda sintéticos: Atlas `gpt-6-luna`, 4091 tokens totales; Iris `gpt-5.6-luna`, 1038 tokens totales. Atlas devolvió `resolved` y SQL ejecutada; Iris propuso una barra agrupada por tipo y la misma receta, al ejecutarse read-only, devolvió `calendar_day=1`, `document=1`, `person=1`. Evidencia completa privada: `~/.local/state/odyssey/insights-v1/atlas-iris-focal.json` (600). No se accedió a la bóveda diaria ni se escribió ningún fact.
- El smoke visual V1.1 pasó en Chromium 156 headless con sandbox intacto y fixture/API sintética: viewport 390×844 y 1365×900; cuadrícula de dos columnas y compactas cuadradas; teclado abre/cierra layout sin llamadas; scroll táctil cancela long press (scroll 40 px); tap abre configuración; long press activa layout sin abrir configuración; drag reordena; resize solo produce `layout` + `dashboard`; `+` crea por diálogo; reload conserva el orden del fixture; el panel se carga con `dashboard` (más una única migración `layout` en el primer acceso de defaults intactos). Diálogo móvil sin overflow (350 px de ancho y scrollWidth igual a clientWidth). Capturas y métricas privadas: estado local `~/.local/state/odyssey/insights-v1-1/evidence/`; fixture versionada en `tests/fixtures/insights-v11-browser.html`.
- Esto es smoke real de Chromium sobre módulos frontend y una API sintética local, no E2E UI→n8n→runtime ni escritura de notas DEV. El procedimiento oficial de deploy verificó health, ambos workflows, endpoints, assets estáticos y procedencia pública. Sus readiness checks de Notes/Calendar fueron de lectura; no crearon ni editaron facts. PROD no se modificó.

## Pulido focal solicitado tras feedback DEV — candidato local implementado 2026-12-08

Integrado localmente en el candidato frontend sobre `305e12d4`; no desplegado. Iris, Atlas, sus prompts, SQL y lógica de consulta siguen intactos; no PROD.

- Para el widget inicial de creación diaria de los últimos 30 días, usar por defecto tamaño panorámico `wide` 2×1 y altura `normal` (no `tall`), únicamente cuando el dashboard conserve sus defaults intactos. Ajustar el gráfico al área disponible para quitar espacio vertical vacío excesivo. Respetar cualquier orden, pregunta, tamaño o layout manual existente; no resetear ni migrar estados personalizados.
- En el diálogo de alta, añadir 4–6 sugerencias de preguntas discretas y pulsables. Al elegir una, solo rellenar el textarea editable: no enviar ni llamar a Atlas/Iris hasta que el usuario confirme el formulario.
- Localizar las sugerencias en ES/CA/FR/EN según la preferencia actual. Pueden incluir notas por semana, distribución por tipo, notas más referenciadas y notas actualizadas en los últimos 7 días. La sugerencia de personas por mes de cumpleaños solo aparece si las capacidades reales del esquema ofrecen esa propiedad; no inferir tipos o campos ni ejecutar precarga costosa.
- Si cabe sin afectar legibilidad, compactar la leyenda donut; mantener visibles los nombres de tipos completos, sin truncarlos.

Validación focal: dashboard default versus layout manual preservado; visualización temporal con altura disponible; tocar sugerencias solo modifica el texto y no genera peticiones; confirmación sigue el flujo actual; cuatro idiomas y smoke Chromium móvil. No ejecutar campaña general.

## Seguimiento de publicación V1.1

- Runtime y n8n DEV activos y saludables; marker de assets y commit fuente coinciden. El inventario de workflows y la ruta pública DEV reportaron `MATCH`.
- El cambio está acotado a UI, traducciones SVG, pruebas frontend y documentación; backend, schemas, prompts, consultas y contratos Atlas/Iris quedan intactos.
- Capturas/métricas locales privadas y el resumen posterior al deploy están en `~/.local/state/odyssey/insights-v1-1/`. El rollback de código conserva el baseline `97c5ed81`; no se copió ni reemplazó el vault.
