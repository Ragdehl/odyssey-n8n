# Odyssey TRACS — estado de certificación física, actualización 10 de diciembre de 2026

**Rectificación de huella (23:05, 10/12):** el config activo coincide byte a byte con el candidato exacto aprobado y verificado de NEW55, SHA-256 `13f08c9ef8a303dba3b93f2285d3b104cece292979cd5461d00cbcce04732a88`. La huella anterior `9f3aad3e…` correspondía a otra serialización del mismo JSON; no es una diferencia semántica. Se elimina ese bloqueo documental, no el de conexión UI/runtime.


## Cierre focal de interfaz/backend CLEANROOM — 10 de diciembre de 2026

**Decisión de readiness:** la UI actual puede renderizarse desde el checkout; no se ha demostrado que la versión actual complete operaciones contra backend CLEANROOM. No conectar el front a `127.0.0.1:18790` esperando una ruta vigente: el puerto no está escuchando ahora. La evidencia anterior `tracs-integration-20261210/ui-cleanroom-20261210/evidence.json` cubre pending→resolución→backlink tras reload→unlink y conservación de texto, pero su log posterior compara los seis recursos web servidos con el checkout y todos difieren. Por ello, esa evidencia no certifica el front actual.

La comprobación nueva fue de solo lectura y sin proveedor: el servidor estático temporal sirvió el checkout actual en `127.0.0.1:18791`; Chromium 156 cargó `index.html` y los módulos solicitados con HTTP 200. Las solicitudes iniciales POST de `/api/notes`, `/api/calendar` y `/api/conversation` recibieron HTTP 501 del servidor estático. No hubo escritura, persistencia, reload funcional, replay, referencia pendiente/resuelta/unlink ni WRITE→READ en backend en esta huella. El servidor temporal se cerró tras la comprobación.

Los endpoints CLEANROOM del harness existente no estaban disponibles durante el cierre: no había listener en `127.0.0.1:18790`, `127.0.0.1:18878` ni `172.19.0.1:28777`, y no se observaban procesos Odyssey/n8n activos. El log previo registra los procesos temporales PID 1171 (runtime en `172.19.0.1:28777`) y PID 1172 (host UI en `127.0.0.1:18790`); ya no estaban activos y no se pararon ni modificaron. El último log disponible (`phase2/final-property-and-ui-codex.log`, solo se consultaron líneas de UI recientes) muestra que n8n respondía salud pero `/webhook/odyssey-transport-oct1` devolvía 404; también registra que `index.html`, `app.js`, `client.js`, `notes.js`, `calendar.js` y `styles.css` servidos en `:18790` no coincidían con el checkout. No se inició ni modificó runtime, n8n, workflows, mounts, DEV o PROD.

La regla aprobada para `relationship_to_user` está presente en `config/note-schema.json`, incluyendo relación colectiva al nivel declarado y prohibición de inferir rol individual. Sin embargo, la huella solicitada `9f3aad3e1c3bad4860947459719f7bae8cf9277464a1c6267c192ae598c71d2a` **no coincide**: el archivo actual hashea `13f08c9ef8a303dba3b93f2285d3b104cece292979cd5461d00cbcce04732a88`. Se registra como discrepancia de huella; no se modificó el schema.

El candidato físico NEW55 ya completado conserva su propio resultado: Vesta propuso `padres` para ambas personas, Polaris se abstuvo y no hubo efecto; la decisión de Edgar acepta esa relación genérica. No se relanzó NEW55 ni ningún caso de la campaña de 130. El bloqueo actual es disponibilidad/identidad de la ruta CLEANROOM y discrepancia de huella, no un defecto demostrado en el checkout. Para usar el front con seguridad, primero debe servirse el checkout actual en un host aislado y confirmarse que sus proxies apuntan al runtime y webhook CLEANROOM correctos; hasta entonces, limitarse a navegación visual sin enviar operaciones. No hay readiness para uso funcional con persistencia ni autorización de despliegue.

## Resultado

**La campaña física terminó 130/130; la certificación global sigue incompleta y no hay despliegue.** La adjudicación de efectos clasifica 112 casos con fidelidad física verificada, 15 abstenciones seguras/transparentes y 3 errores de propiedad en datos sintéticos (NEW39, NEW47, NEW55). El detalle por ID, los efectos Markdown, fixture/schema exactos, trazas, replay/reload y comparación anterior están en [adjudicación física](phase2/physical-tracs-adjudication.md) y [JSON de los 130 IDs](phase2/physical-tracs-adjudication.json).

Los 125 recibos originales más cinco variantes forman 130 IDs únicos; no quedan pendientes ni procesos activos. Los 130 replay quedaron sin cambios y 128 tienen reload ampliado; C01/C02 conservan el formato previo: Apolo/Atlas constan en acciones, pero no hay diagnostic_records ni el bloque ampliado de reload. La campaña registró 1.232 llamadas de proveedor; esta revisión no repitió casos ni hizo llamadas. No se ejecutó UI/n8n E2E, no se adjudicaron individualmente las 81 fallas exploratorias y no se desplegó. El gate vigente registrado sigue en 1.553 passed, 43 skipped, 2 xfailed, 504 históricos deseleccionados y 55 subtests passed; no se volvió a ejecutar.

El corte de 8/130 descrito en la documentación histórica fue superado por el cierre de campaña y se conserva debajo como antecedente. La sección de huellas y el historial de ejecución no se reescriben.

## Huellas y alcance congelado

- HEAD de inicio: `652f474d25c29f9b9a1425172de3994635e731dd` (`feat/insights-v1-iris`); se conservaron los cambios dirty previos.
- NoteSchema actual: SHA-256 `c2607e5bbcdfd9d3df750ca7f40b3e9c4d221d381e98c4bbc7a8bed6d7d4142f`.
- Manifiesto de fase 2: [campaign-manifest.json](phase2/campaign-manifest.json), SHA-256 `735d45b975ba003b0147f023be0f690455e514d9ef2ae97761aaf4cbf6d94a54`; huella de código/prompts/config: [frozen-footprint.json](phase2/frozen-footprint.json), SHA-256 `c82ca8f74b137abe1319dc2acf7587a92636f41a69db207072b84138f278b188`.
- Corpus: 127 IDs históricos con fixtures y adjudicación preservados; 125 ejecuciones originales previstas usando variantes explícitas de schema actual para NEW32/NEW63, variante NEW48 con SELF y dos holdouts sintéticos preregistrados (130 físicas). Originales y oráculos históricos permanecen intactos. NEW32/NEW63 adaptados son evidencia separada; no se reetiquetaron resultados previos.
- Ejecutor existente: `experiments.semantic_reference_lab.real_planner_live.run_backend`; una pipeline real cada vez. Modelo/configuración congelados en el manifiesto. El cambio está limitado al harness experimental: añade `--defer-reload` y `--reload-only`, y permite resolver las fixtures originales desde `campaign-manifest.json` verificando su SHA-256 y mensaje. No se cambió código de producto, prompts, Gaia, NoteSchema, modelo ni settings.
- La huella [frozen-footprint.json](phase2/frozen-footprint.json) sigue intacta: su SHA-256 continúa siendo `c82ca8f74b137abe1319dc2acf7587a92636f41a69db207072b84138f278b188`. El SHA-256 actual del harness es `f55cd4a014d4fda32c67cbae50d75d7cbd960ce4a4bb570190dcdd9eea6f50c2`; la comparación de sus 364 archivos fuente detecta únicamente ese runner modificado. Los SHA-256 de los 127 fixtures originales del corpus coinciden con el manifiesto y C03 se cargó desde su fixture histórico exacto. Evidencia operacional: [operational-change.json](phase2/reload-split-validation/operational-change.json).

## Fase 1 — secuenciación física de propiedades

**PASS focal.** Evidencia: [análisis](phase1-property-sequencing/analysis.json), [manifest](phase1-property-sequencing/manifest.json), expectativas congeladas y recibos del backend bajo `phase1-property-sequencing/`.

La ejecución PROPSEQ01 generó dos operaciones WRITE dependientes en la misma nota de persona. La primera Vesta recibió `Rubia, con ojos azules.` y persistió `Cabello castaño, ojos azules.`. El segundo Vesta recibió como `current_properties` ese valor ya persistido y produjo `Cabello castaño, ojos verdes.`. Se observó el commit físico entre operaciones, revisión final 3, ambos facts en Markdown, nota e índices con hashes concordantes, reload con tres notas y replay sin cambios. Orfeo separó las dos unidades y la segunda declaró dependencia de la primera; no se simuló ni fabricó salida IA. Esta evidencia acredita el límite concreto de estado sucesivo en este fixture.

Una primera tentativa desde sandbox falló antes de proveedor por conexión de red y no produjo mutaciones ni uso; hubo una sola ejecución repetida mediante aprobación nativa, completada sin reintentos posteriores.

## Fase 2 — checkpoint C01–C08 (histórico)

Ejecuciones físicas C01–C08 terminaron con `ANSWER`, 5, 6, 5, 5, 5, 5, 6 y 6 llamadas respectivamente. C03 respondió «Hay 4 libros en francés con menos de 200 páginas» e incluyó los IDs `book-01`, `book-05`, `book-10` y `book-06`. C04 respondió que el libro de 100 páginas es «Brújula de Sal» e incluyó `book-05`. C05 devolvió los tres proyectos piloto `nebula`, `orion` y `trebol`; C06 encontró tres notas creadas el 13/11/2026 con IDs `acta-cedro`, `acuerdo-lirio` y `nadia`. C07 recuperó a Iris y Nadia; Apolo añadió correctamente que Leire ya no trabaja en Nébula, respaldado por la nota de Leire aunque no apareciera como miembro activo. C08 identificó Acuerdo Lirio y Acta Cedro como los dos documentos firmados ayer (`acuerdo-lirio`, `acta-cedro`). Coinciden con la evidencia del manifiesto y del fixture. El estado incremental está en [progress.json](phase2/progress.json). No apareció error nativo de autenticación, cuota o rate limit.

Durante C02 el muestreo registró `MemAvailable=324176 kB` y `SwapFree=160 kB`; después de salir el proceso quedaban unos 37 MiB de swap libres. Esa lectura motivó la pausa; no se limpió swap, reinició ni alteró servicio alguno. C03 se ejecutó después de comprobar el cambio en `prepare_only` y en una copia sintética de C02. En C03, el proceso de ejecución/replay tomó 21 muestras: mínimo `MemAvailable=1,363,008 kB`, mínimo `SwapFree=88,256 kB`, `pswpout=0`, `oom_kill=0` y mínimo de disco libre 4,239,958,016 bytes. El proceso de reload separado registró mínimo `MemAvailable=1,510,208 kB`, cero entrada/salida de swap durante esa fase, cero OOM y mínimo de disco libre 4,239,306,752 bytes. No hubo servicios externos alterados.

Los recibos C03–C08 permanecieron `reload_pending` hasta que salieron sus primeros procesos. Cada proceso de reload reconstruyó la composición canónica, confirmó antes del replay el resultado durable coincidente, verificó las mismas rutas y hashes Markdown, comprobó que ambos índices eran reutilizables con esos hashes, recibió `delivery_replayed=true`, mantuvo el efecto físico y no añadió diagnósticos ni llamadas de proveedor. En C05, el mínimo de `MemAvailable` fue 1,385,632 kB durante ejecución/replay y 1,531,984 kB durante reload; en C06 fue 1,373,472 kB y 1,701,296 kB; en C07 fue 1,335,200 kB y 1,521,728 kB; en C08 fue 1,360,672 kB y 1,697,872 kB. Para C05–C07 `oom_kill=0` y salida de swap fue 0. C08 registró 467 páginas de salida de swap (~1.8 MiB) en ejecución, sin crecimiento adicional durante reload; `MemAvailable` se mantuvo sobre 1.36 GiB y `oom_kill=0`. El disco libre mínimo durante C08 fue 4,229,718,016 bytes. Los PIDs, muestras y resultados están en [C03 evidence](phase2/physical-originals/backend-runtime/C03/evidence.json), [C04 evidence](phase2/physical-originals/backend-runtime/C04/evidence.json) y [C05 evidence](phase2/physical-originals/backend-runtime/C05/evidence.json) y [C06 evidence](phase2/physical-originals/backend-runtime/C06/evidence.json) y [C07 evidence](phase2/physical-originals/backend-runtime/C07/evidence.json) y [C08 evidence](phase2/physical-originals/backend-runtime/C08/evidence.json). El uso de PROPSEQ01 y C01–C08 suma 177,436 tokens de entrada, 10,559 de salida, 120,812 de entrada cacheada, 39,171 de escritura de caché y 4,615 de razonamiento; no se calcula coste sin tarifa/recibo económico verificado.

Al redactarse este checkpoint, NEW57/NEW61, NEW48, NEW32/NEW63 y los demás casos aún no tenían recibo físico en esta fase. Esa limitación quedó superada por el cierre de 130 recibos descrito al final; las adjudicaciones y oráculos históricos permanecen intactos. Una abstención segura no se convierte automáticamente en fallo, y planned no equivale a efecto físico.

## Verificación offline

- Gate actual de producto: `pytest -q -m 'not historical_experiment'` — **1553 passed, 43 skipped, 504 deselected, 2 xfailed, 55 subtests passed**. Log: [pytest-product-gate.log](phase2/pytest-product-gate.log).
- NoteSchema focal: **21 passed, 3 skipped**. Los skips corresponden a contratos diferidos/libres documentados por los tests.
- JS: **7 passed**. Log: [js-tests.log](phase2/js-tests.log).
- Suite completa exploratoria: **81 failed, 1939 passed, 80 skipped, 2 xfailed, 55 subtests passed**. Los fallos observados incluyen binds de socket impedidos por sandbox, tests históricos/offline con fixtures/contratos congelados incompletos o desactualizados y tres fixtures sintéticas fuera de la raíz escribible. No se alteraron oráculos; el gate de producto aprobado con ejecución nativa pasó.
- `git diff --check` informa trailing whitespace preexistente en las líneas de traducciones añadidas de `odyssey_web/ui-text.js` (es/en/fr/ca). No se tocó porque forma parte del dirty diff previo.

## Límites restantes y política legacy

No se ejecutó la frontera UI→n8n→runtime→Markdown/Git→reload/replay ni consistencia incremental vs rebuild en el alcance completo. Chromium ARM64 está instalado, pero no se identificó una ruta CLEANROOM aislada de n8n/runtime explícitamente utilizable para esta campaña; no se lanzó ningún servicio. Por tanto, esto no certifica el E2E físico global.

La política de person.description es exclusivamente apariencia física según el NoteSchema actual. Los valores legacy de profesión/residencia se conservan; la decisión vigente es no migrarlos ni borrarlos. No se propone migración automática ni manual en esta adjudicación.

## Siguiente paso

La fase física acumulativa ya terminó: no hay más recibos pendientes. El trabajo futuro acotado y sus límites están en la adjudicación final; cualquier corrección requiere un encargo separado. La frontera UI/n8n sigue sin comprobarse y no hay autorización de despliegue en este informe.

## Adjudicación final — 10 de diciembre de 2026

El archivo [physical-tracs-adjudication.md](phase2/physical-tracs-adjudication.md) actualiza el veredicto por consecuencias y reconcilia el manifest/progress. NEW39 y NEW47 muestran escrituras en person.description bajo schemas históricos de fixture; NEW55 asigna roles parentales individuales no declarados. Los hechos pedidos se conservaron; el impacto es de propiedad/estado estructurado y la atribución para NEW39/NEW47 queda condicionada por el schema/oráculo legacy. Las 15 aclaraciones no son fallos automáticos. H14, NEW10, NEW46 y NEW60 se evalúan según la aceptación del usuario del 10/12. NEW32_ADAPTED, NEW63_CURRENT_SCHEMA, NEW48/SELF, NEW54, NEW57, NEW61 y los dos holdouts se comparan contra sus efectos físicos, no contra planes previos.

Esta evidencia es backend en bóvedas sintéticas. No certifica la respuesta visible de UI, n8n ni el E2E global, y no autoriza despliegue.
