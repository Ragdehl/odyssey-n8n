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
