# Odyssey FRONT — continuación 06-12-2026

## Estado al retomar

- Rama `feat/odyssey-front-20261205`, base `ac49daa7e3c5ef13e33ab1caf63d575fdcc39e0c`.
- Se conservaron los 12 cambios del encargo anterior. Se actualizó una expectativa estática obsoleta de la UI para reflejar feed e hilos; no se modificaron prompts ni sus esquemas.
- La comparación con el manifiesto del backup DEV dio 1.397/1.397 SHA-256 iguales. El archivo externo conserva SHA-256 `c7825466ad62b3a313b6996517e2762968b2d2125e807e1bc8760e7438b5d54d`.
- Con DEV runtime detenido de forma normal, se retiraron 1.349 archivos del actor `9773774b…` y 48 pendientes. Se confirmó que siguen `self-bindings.json`, `dev-actor.json` y el actor `4da43f…`. El backup continúa disponible para restauración. El runtime DEV está detenido; PROD y los servicios principales permanecen fuera del alcance.
- `odyssey-cleanroom-host`, `odyssey-cleanroom-n8n`, `odyssey-mvp-ui-host.service` y `odyssey-mvp-synthetic-runtime.service` están detenidos según la comprobación nativa del usuario. No se borraron ni deshabilitaron.
- Recursos tras limpieza: 2.2 GiB disponibles, 227 MiB de swap usada y 4.8 GiB libres en raíz.

## Revisión y evidencia

- El cambio activa la ruta `SequentialWritePlanner` con la cola existente únicamente si `ODYSSEY_WRITE_PIPELINE=sequential`; el modelo configurado para DEV es `gpt-6-luna`. La campaña congelada del 05-12 registra ese mismo modelo, Polaris `medium`, `store=false`, prompts/contratos conservados y reloj sintético en su fixture. El runtime DEV conservará el reloj real; no se cambia a modo sintético.
- La UI ahora abre en feed, crea hilos separados, conserva solicitudes fallidas visibles y mantiene la continuación de aclaraciones deshabilitada, con su límite comunicado. La reanudación física de feed/hilos y escritura/lectura sigue pendiente.
- Node UI: 4 suites PASS. Python focal: 112 PASS. `git diff --check`: PASS.
- Una corrida más amplia dio 9 fallos al buscar fixtures históricos ausentes (`docs/experiments/results/nova-v1-chain-20261128/checksums.sha256` y `N21.json`), además de expectativas estáticas ya corregidas. No se regeneraron ni copiaron esos artefactos; la suite `test_write_stage_contracts.py` no se considera validada por esta corrida.

## Estado de las 14 etapas

9/14 verificadas (64%). F05 se reabre por la captura móvil previa: el usuario veía la conversación lineal en vez del feed. F04, F05, F06, F11 y F13 permanecen abiertas. No hay PASS físico de navegador → n8n DEV → runtime secuencial/proveedor → Core/Markdown/índice → reload/replay. No se repiten F00/F01 ni la campaña congelada de 63 casos.

## Próximo paso

Preparar una fixture sintética con el comando existente y aislar temporalmente el servicio DEV y su n8n, respaldando primero configuración/deployment markers y comprobando rollback. Ejecutar el E2E de forma secuencial con un navegador, sin un runtime o n8n paralelo. Tras la prueba, restaurar la configuración diaria, dejar únicamente SELF y verificar el servicio/URL DEV. No arrancar automáticamente CLEANROOM al cerrar.

## Continuación del E2E — 06-12

- Commit `7f892b06154bb99ee4f26e3eeed6cc55a187362e`: el adaptador secuencial elige el SDK oficial OpenAI con `max_retries=0`; el modo de laboratorio conserva su guard. Prueba focal de selección de cliente: PASS. No cambia modelos, prompts, schemas, payloads, outputs ni consumidores. Los resultados siguen entrando por `SequentialWritePlanner` y Core; el cliente solo proporciona transporte. La opción de reintentos está documentada en el [README oficial del SDK Python](https://github.com/openai/openai-python#retries).
- E2E desde la UI móvil contra n8n/runtime DEV sintéticos: primera operación terminó en `RuntimeError` antes de llamadas IA; segunda alcanzó Orfeo real (`gpt-6-luna`, 770 input / 91 output tokens, un intento) y terminó antes de Kronos por `FileNotFoundError` de tres artefactos que el caller ya referencia.
- Los archivos exactos se encontraron en el laboratorio de referencias y aparecen byte por byte en trazas congeladas: `kronos-compact-20261129` prompt/schema y esquema Hermes/Luna-B. Hashes: prompt `5cf287254af524226f6a459d2ac17c1a6c7a73484d2b1d6a1ca36835f74203c6`; schema Kronos `ebfb19d752bb59bb84625cefd8f1aa9f819649ccf423cf8912ba314153b20363`; schema Luna-B `b66b01970c1f809a49fe708b6c9a5bb041940e720b2ed00e216925b0b0b2d6de`. Se restauran exactamente, sin reformular instrucciones.
- En ambas operaciones no se crearon operaciones de cola ni hubo efectos en Markdown. La primera llamada efectiva fue Orfeo y el proveedor respondió con explicación; la etapa siguiente falló en carga local. La observación de interfaz sigue pendiente para feed/estado y respuesta después de recarga.
- Estado actual del runtime/n8n tras deploy `7f892b06`: saludable; workflow activo y ruta pública protegida responden. DEV sigue temporalmente unido al vault/actor sintético. No se ha restaurado aún la configuración diaria.

### Impacto downstream de recuperar los archivos consumidos

El caller `GuardedWriteStageAdapters` lee la instrucción y schema de Kronos, y el schema Luna-B al preparar Hermes. Las IAs son productoras; sus resultados pasan al planificador secuencial y luego al consumidor Core/Writer. Recuperar snapshots idénticos no cambia los inputs efectivos respecto a las trazas congeladas, los outputs esperados, el orden, la identidad, las decisiones Core, ni las escrituras/lecturas. Los consumidores directos son los adapters; los indirectos son `SequentialWritePlanner`, Core y el recibo diagnóstico. Se mantienen diferenciados los límites existentes de campaña y runtime.
