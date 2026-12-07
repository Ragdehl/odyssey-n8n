# Candidato Odyssey: cronología, progreso y ejecución — 7 diciembre 2026

## Alcance y estado

Candidato local para la petición de UX. **No se publicó ni se modificaron datos de DEV/PROD.** DEV permaneció operativo. La única ampliación fuera del frontend restaura la ruta histórica existente `/conversation/progress` y el transporte de la clave de métricas `request_bytes`, según la autorización explícita del usuario. No se creó una ruta nueva, servicio, cola, escritura, prompt ni contrato de proveedor.

Referencias históricas: `078c66ba` y `c34d700a` (cronología), `92813d7a` (gráfico), `e59f28ae` (hitos observados y progreso aproximado).

## Cambios preparados

- **Notes:** hechos locales y backlinks comparten cronología por fecha `Added dd-mm-yyyy`; los elementos sin fecha se agrupan aparte. Se conservan edición, borrado y enlaces a Calendar. La fuente de cada referencia entrante permanece visible.
- **Progreso en Feed e hilo:** polling usa el transporte existente `/api/conversation` con operación `progress`, que vuelve a encaminarse por la ruta histórica `/conversation/progress`. El runtime proyecta los estados reales de la cola `received`, `preparing`, `prepared`, `executing` y terminales. El porcentaje se marca como aproximado por hitos observados: 0, 50, 68, 76/78/84 y 94. La vista no usa reloj ni anima avance. No muestra 100 hasta que el resultado durable esté guardado; la UI retira el progreso al recibir la respuesta.
- **Datos de actividad:** mientras la operación sigue en cola, se presenta el estado real de la etapa. Las etapas y llamadas ya terminadas se incluyen desde `preparation_evidence` y los resultados de unidades completadas; las llamadas que aún no han producido recibo no se inventan.
- **Gráfico:** SVG/HTML accesible basado solo en `operational.stages` y `provider_calls` presentes. Muestra los nombres actuales de IA reconocidos (incluida la compatibilidad del identificador histórico `luna` → Hermes), icono, modelo, estado y duración informados. Mantiene el orden e intentos repetidos. No dibuja ramas porque la respuesta actual no transporta relaciones de dependencia que demuestren ramas.
- **Métricas:** el sanitizador n8n y el contrato de cliente ahora admiten `input_sizes.request_bytes`. Esto corrige el descarte de una etapa completa cuando el proveedor devuelve esa clave.
- **Burbujas de notas:** mantienen SVG de tipo y muestran la etiqueta de los links Markdown/wikilinks sin exponer el destino UUID.

## Causa de las etapas vacías

El runtime ya registraba `input_sizes.request_bytes` en [write_stages.py](/home/ragdehl/projects/odyssey-dev/odyssey_runtime/write_stages.py:1553), pero el sanitizador [safeInputSizes](/home/ragdehl/projects/odyssey-dev/workflows/odyssey-online.ts:46) no lo aceptaba. [safeDetailStage](/home/ragdehl/projects/odyssey-dev/workflows/odyssey-online.ts:52) descartaba entonces la etapa; [safeOperational](/home/ragdehl/projects/odyssey-dev/workflows/odyssey-online.ts:83) vaciaba toda la secuencia al encontrar una etapa inválida. El navegador conservaba `queue_wait_duration_ms`, de ahí la combinación de espera visible y detalle de etapas vacío. El cambio añade esa clave al allowlist existente y al cliente.

La operación de progreso ya tenía un encaminamiento histórico en los commits anteriores, pero fue retirada de la versión integrada: n8n rechazaba `progress` y el runtime no exponía el método. Se restauró el mismo camino con la identidad que n8n ya adjunta. El runtime consulta la cola existente y lee el resultado durable del actor correspondiente; si la cola aún no contiene la solicitud, responde sin datos observados. No persiste una nueva bitácora.

## Verificación focal

Ejecutado:

```text
node --test tests/odyssey_web_app.test.mjs tests/odyssey_web_notes.test.mjs tests/odyssey_web_client.test.mjs tests/odyssey_web_progress.test.mjs
4 archivos aprobados; 0 fallos.

/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/runtime/test_queue_progress.py
2 pruebas aprobadas; 0 fallos.
```

La fixture de `request_bytes` tiene la forma real de `operational.stages[].provider_calls[].input_sizes`; la prueba ejecuta las funciones actuales `safeOperational` embebidas en el workflow y confirma que la etapa y `queue_wait_duration_ms` sobreviven la proyección. Las pruebas runtime recorren hitos reales de cola, nombres repetidos de proveedor, aislamiento por actor y el límite 94→100 tras persistir el resultado.

Chromium headless a 390×844 renderizó el shell y el componente de progreso/gráfico con una fixture sintética en memoria. [Captura móvil](frontend-progress-mobile-20261207.png). Se observó el ancho de documento 390 px, sin desbordamiento horizontal de página. Los tracks de etapas tienen desplazamiento horizontal indicado en pantalla. El `file://` no tiene backend local: la carga normal del Feed devuelve el error esperado del endpoint ausente en esa prueba visual; **la captura no es E2E ni certifica transporte en DEV**.

## Archivos

- Frontend: `odyssey_web/app.js`, `odyssey_web/client.js`, `odyssey_web/notes.js`, `odyssey_web/progress.js`, `odyssey_web/styles.css`
- Runtime y transporte existente: `odyssey_runtime/composition.py`, `odyssey_runtime/server.py`, `workflows/odyssey-online.ts`
- Pruebas focales: `tests/odyssey_web_app.test.mjs`, `tests/odyssey_web_client.test.mjs`, `tests/odyssey_web_notes.test.mjs`, `tests/odyssey_web_progress.test.mjs`, `tests/runtime/test_queue_progress.py`
- Evidencia: `docs/experiments/results/frontend-progress-mobile-20261207.png`

## Seguimiento focal — invalidación Notes y enlaces Calendar Day

- **Grupos de Notes obsoletos tras WRITE:** el controlador permanece montado y conserva sus grupos paginados. La navegación a Notes solo cambiaba la superficie visible; no invalidaba ni recargaba esos grupos. Tras recibir un `note_result_snapshot` de tipo `affected_notes`, la app marca Notes como obsoleto. Al volver a la superficie, vuelve a consultar los grupos y sus contadores. Si está abierto el detalle de una nota, conserva esa vista y refresca cuando se regresa a la lista. No se consultó ni modificó ninguna nota real; la prueba usa cuatro personas sintéticas iniciales y una quinta tras WRITE.
- **Enlace a Calendar Day desde burbuja:** el fallo provenía de emitir `odyssey:open-note` con `date:YYYY-MM-DD`; el manejador de Notes correctamente rechaza ese identificador como ID de nota. La burbuja ahora emite el evento ya existente `odyssey:open-calendar-day` con `{date: "YYYY-MM-DD"}`. La prueba comprueba la fecha y que Calendar, no Notes, sea la superficie seleccionada.
- **Defecto lingüístico Nova pendiente:** se registró nuevamente la salida «La hermana de mí, Laura, nació». No se cambió ningún prompt ni se infirió una causa.

Pruebas focales posteriores: `tests/odyssey_web_app.test.mjs`, `tests/odyssey_web_notes.test.mjs` y `tests/odyssey_web_calendar.test.mjs`; las tres suites pasan. El candidato sigue sin desplegarse.

## Seguimiento focal — enlaces tipados en burbujas de facts

Las versiones 3 de snapshots guardan los facts persistidos como Markdown y ya incluyen nombre/tipo de la nota afectada, pero no incluyen destinos tipados para sus enlaces. La burbuja conserva el texto visible de snapshots antiguos y, cuando hay sintaxis de enlace, consulta la operación existente `detail` de Notes para esa nota. Solo si la respuesta autorizada del runtime incluye segmentos con `target_id` y `target_type`, reemplaza el texto por enlaces SVG usando `appendBodySegments`, el mismo renderer seguro de Notes. SELF y otras personas abren sus IDs canónicos; Calendar Day emite el evento de fecha existente. Si no se puede resolver el detalle o el bloque no coincide, se conserva la presentación legible sin enlace ni ID inferido. No cambian los snapshots, hechos persistidos, prompts ni endpoints.

La prueba focal cubre un mismo fact con SELF, Laura y Calendar Day, más un enlace Markdown etiquetado cuya identidad/tipo se toma exclusivamente de `detail`; comprueba iconos SVG y navegación destino. Las cuatro suites web focales pasan tras el cambio.
