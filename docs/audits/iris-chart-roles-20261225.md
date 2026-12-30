# Iris: roles de columna de las gráficas (bug DEV 25/12/2026)

## Fallo

Edgar vio a las 02:06 que el widget «Notes creades per setmana» dibujaba un eje vacío.

- La receta guardada tenía `type: bar`, `x_column: week`, `y_column: notes_created` y `value_column: null`.
- Su SQL devolvía 4 filas con valores positivos.
- `renderInsightsChart` solo lee `value_column`; con índice −1 descartaba todos los valores. En un KPI habría
  mostrado 0.

## Causa (de productor a consumidor)

- **Prompt de Iris:** pedía «name the actual result columns needed by that format», pero no decía qué rol lleva la
  medida en `bar`, `line`, `donut` y `kpi`.
- **Esquema estricto** (`iris_insights_schema.json`): todos los roles son `string | null`, así que una medida en
  `y_column` es válida.
- **Core** (`odyssey_runtime/insights.py`): `_chart_columns()` solo exigía los roles que *estaban* rellenos. Una barra
  sin `value_column` pasaba la creación, la recarga y la gráfica del hilo.
- **Página:** no distinguía una gráfica incompleta de una vacía.

## Corrección (genérica; sin datos personales ni reescritura de recetas)

1. **Contrato técnico de Core.** `_MANDATORY_CHART_ROLES` fija los roles sin los que no se puede dibujar cada tipo:
   - bar, line y donut: categoría y medida;
   - kpi: medida;
   - heatmap: categoría y medida, más `y_column` en modo matriz;
   - bubble y treemap: categoría y medida;
   - stacked_bar: categoría, medida y serie;
   - scatter: las dos medidas;
   - timeline: fecha y etiqueta;
   - gantt: tarea;
   - map: latitud y longitud.

   Si falta uno, el contrato no es utilizable:
   - al crear, no se guarda nada;
   - una receta antigua se muestra en estado de error («No se puede mostrar esta gráfica»);
   - en el hilo, se explica que faltan columnas.
2. **Compatibilidad.** En los tipos de medida única (sin rol `y_column`), una receta que nombró su medida en
   `y_column` y dejó `value_column` vacío se lee con esa columna como `value_column`. Esto se hace al leerla y al
   recibir la propuesta de Iris; la receta guardada no se modifica. Es un alias de rol, no una inferencia: la
   columna la nombró la propia receta.
3. **Prompt.** Se añade una frase con el rol de cada columna en bar, line, donut y kpi, y con `y_column` reservado
   a la segunda categoría de un heatmap de tipo matriz. No cambia nada más.
4. **Página.** Una gráfica de medida única sin columna de medida muestra «A esta gráfica le falta la columna que
   mide los valores; pídele a Iris que la rehaga», en lugar de un eje vacío o un 0.

Consumidores revisados:
- creación de widgets (`_create`);
- recarga del panel (`_run_widget`);
- gráfica en el hilo (`present_existing_read`);
- vista previa sintética de la Forja (`preview_synthetic`);
- consulta delegada de agentes personales (`consult`, que reutiliza `_create`);
- el renderizador web.

## Evidencia

- **Offline:**
  - `tests/runtime/test_insights.py`: 35/35, con 4 tests nuevos para la receta exacta del fallo (SQL idéntica sobre
    el índice sintético), la receta antigua, una gráfica sin medida y un heatmap de calendario con la medida en
    `y_column`;
  - `tests/odyssey_web_insights.test.mjs`: 8/8.
- **Live** (runner propio sobre el índice sintético de tests y el Iris real `gpt-6-luna`; 12 llamadas,
  0,0026 USD; salidas en `~/.local/state/odyssey/iris-20261225/`):
  - Prompt anterior: 4/4 respuestas con la medida en `y_column`, el mismo fallo de DEV. Con la corrección de Core
    las cuatro se guardan y recargan `ready`.
  - Prompt nuevo: 8/8 con `value_column` correcto y `y_column` nulo (4 barras y 4 líneas), guardadas y recargadas
    `ready`, con los valores positivos.

## Límites

- No se probó el widget real de DEV ni sus datos. Tras desplegar, la receta guardada debería mostrarse sin
  tocarla, porque se lee con la compatibilidad del punto 2.
- Gráficas de grafo: sin cambios; ya comprueban sus propias columnas.
