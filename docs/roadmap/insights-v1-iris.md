# Insights V1 e Iris

**Estado:** implementación en candidato aislado desde `2d3de7db`; todavía no desplegado. Esta entrega no altera prompts existentes ni contratos del chat ordinario.

## Producto incluido

- Navegación a Feed, Notes, Calendar e Insights mediante iconos SVG en la cabecera; Maps aparece allí como destino deshabilitado «próximamente». El drawer izquierdo conserva preferencias y no ofrece enlaces a pantallas. Los cinco iconos mantienen etiquetas accesibles traducidas. La vista usa los cuatro idiomas de interfaz y los dos temas existentes.
- Cuatro gráficos iniciales calculados por consultas deterministas del índice actual: total de notas, distribución por tipo, 10 notas con más menciones entrantes y serie diaria de creación con 30 fechas (los ceros también aparecen).
- Cada tarjeta muestra su pregunta, resultado actual y acciones accesibles para editar, borrar, cambiar anchura/altura y mover antes/después. Las recetas y el layout se guardan bajo el estado del actor autenticado, con una huella del índice/workspace; los valores del gráfico no se guardan y se vuelven a consultar al entrar o refrescar.
- Las cuatro consultas de base no llaman a IA. Una pregunta añadida/editada explícitamente en Insights recorre la operación READ SQL existente de Atlas, conserva la SQL y filas reales de esa consulta como evidencia de entrada, llama a Iris una vez y ejecuta la receta resultante con el authorizer read-only del `ContextIndex`.
- La receta persistida es SQL con bindings de reloj del workspace. `:insights_today`, `:insights_now` y `:insights_timezone` se resuelven en cada ejecución. La serie diaria usa `odyssey_local_date(timestamp, :insights_timezone)` para convertir timestamps ISO a la zona IANA del reloj, incluidos cambios de horario estacional. El endpoint de navegador no acepta ni transporta SQL.
- Maps tiene icono propio y permanece deshabilitado como función próxima.

## Límites deliberados

- Iris no participa en el READ normal, el planificador, WRITE, Circe ni la escritura de notas. No se modifican archivos de prompt existentes; el prompt y schema nuevos de Iris solo se usan desde el alta/edición explícita de widgets.
- La tarjeta gráfica instantánea dentro de un hilo se aplaza. No hay un contrato de respuesta ordinaria para gráficos ni persistencia del gráfico en los mensajes del hilo; el acceso disponible en V1 es explícito desde Insights.
- El runtime actual mantiene un único índice de workspace compartido. El archivo de recetas/layout sí se aísla por actor y workspace, pero el esquema actual no atribuye cada nota a un actor; por ello una consulta analiza el workspace completo que Notes/Atlas ya exponen. No se simula una partición de datos por usuario que no existe.
- El reloj y zona horaria son los que ya configura el runtime (`TZ`, ahora `Europe/Paris` en DEV); aún no existe preferencia de zona horaria por actor.
- Consultas con más de 200 filas se marcan como error de visualización en vez de truncarse y presentarse como si fueran completas. El panel admite hasta 40 tarjetas para mantener acotadas las operaciones de layout. La consulta conserva el timeout/authorizer existente.
- El dashboard se refresca al entrar, al pulsar Actualizar, al volver desde otra vista y al terminar un WRITE confirmado cuyo snapshot declara notas afectadas. Un cambio en otro dispositivo mientras Insights permanece abierto requiere actualizar; el índice no emite una notificación en tiempo real.

## Verificación focal del candidato

- `tests/runtime/test_insights.py` + `tests/core/test_context.py`: 50 passed, 2 skips históricos/no aplicables. `tests/runtime/test_runtime_boundary.py -k 'calendar or notes or insights'`: 8 passed (requiere socket local nativo).
- Tests JS de frontend: 7 passed; pruebas de rutas/assets/operator: 46 passed. El test de escritura confirmada comprueba que Insights se refresca si está visible.
- El render aislado existente de n8n produjo los dos workflows; el inventario coincide en 19 rutas y 11 módulos browser. No se activó ni publicó ningún workflow.
- Prueba live focal sobre índice y bóveda sintéticos: Atlas `gpt-6-luna`, 4091 tokens totales; Iris `gpt-5.6-luna`, 1038 tokens totales. Atlas devolvió `resolved` y SQL ejecutada; Iris propuso una barra agrupada por tipo y la misma receta, al ejecutarse read-only, devolvió `calendar_day=1`, `document=1`, `person=1`. Evidencia completa privada: `~/.local/state/odyssey/insights-v1/atlas-iris-focal.json` (600). No se accedió a la bóveda diaria ni se escribió ningún fact.
- No hay Chromium/Firefox ni Playwright disponible en este entorno. Por eso las pruebas visuales móvil/escritorio y una captura en navegador real quedan pendientes; el test DOM, CSS responsive y render n8n no sustituyen ese smoke visual.

## Comprobaciones antes de publicación

Usar fixtures sintéticos para agregaciones, huecos diarios, valores numéricos, recálculo con el reloj, SQL read-only, receta reproducible, estados vacío/error y aislamiento de layouts. Comprobar la huella de todos los prompts existentes y las rutas n8n/estáticas nuevas. La llamada focal Atlas+Iris, si se autoriza por el launcher nativo, usa únicamente la bóveda y el índice sintéticos. No escribir facts ni alterar la instancia DEV desplegada hasta que el smoke y el release diff del candidato estén revisados.
