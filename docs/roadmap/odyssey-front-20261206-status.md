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

9/14 verificadas (64%). F05 se reabre por la captura móvil previa: el usuario veía la conversación lineal en vez del feed. F04, F05, F06, F11 y F13 permanecen abiertas. La continuación contiene PASS físico parcial de WRITE/reload, pero no certifica el flujo completo navegador → n8n DEV → runtime/proveedor → Core/Markdown/índice → READ conforme → replay. No se repiten F00/F01 ni la campaña congelada de 63 casos.

## Resultado E2E y estado final — 06-12

- 9/14 verificadas (64%); no aumenta el porcentaje. F04, F05, F06, F11 y F13 siguen abiertas. La huella no certifica el flujo completo porque READ no cumplió el contrato de presentación y no se observó una nueva tarjeta `failed` después del arreglo de transporte.
- Cambios propios: `7f892b06` selecciona el SDK OpenAI oficial con `max_retries=0` solo para `ODYSSEY_WRITE_PIPELINE=sequential`; el guard experimental sigue activo para el laboratorio. Prueba focal: PASS. La selección de cliente no altera modelos, prompts, schemas, payloads, outputs ni consumidores. Los datos pasan por `SequentialWritePlanner` y Core. La opción SDK está documentada en el [README oficial de OpenAI Python](https://github.com/openai/openai-python#retries). `ee40ae2a` recupera tres archivos congelados y byte por byte iguales a trazas de campañas; hashes: Kronos prompt `5cf287254af524226f6a459d2ac17c1a6c7a73484d2b1d6a1ca36835f74203c6`, Kronos schema `ebfb19d752bb59bb84625cefd8f1aa9f819649ccf423cf8912ba314153b20363`, Hermes/Luna-B schema `b66b01970c1f809a49fe708b6c9a5bb041940e720b2ed00e216925b0b0b2d6de`. No se reformularon prompts. `3d3d9bdc` reenvía `status` desde la solicitud de hilo hasta el runtime; antes el workflow n8n descartaba ese dato y guardaba `null`.
- Tres envíos de escritura al proveedor en la UI sintética: el primero falló antes de proveedor (`RuntimeError` por cliente bloqueado); el segundo llamó a Orfeo (`gpt-6-luna`, 770 input / 91 output tokens, sin retries) y falló antes de Kronos por los tres archivos locales ausentes; el tercero completó WRITE, Git e index refresh. Su recibo termina `completed`, y la operación 0 aparece `completed` en la cola.
- Efecto físico observado en el vault sintético: creó la nota `person` vacía de Juan Hidalgo y escribió en SELF el fact «Mi padre se llama Juan Hidalgo» con enlace a esa nota. Se conservó la atribución tal como salió del pipeline; la ubicación semántica del fact requiere adjudicación del contrato y no se certifica aquí.
- READ en un request/hilo independiente terminó `completed`. La respuesta al usuario fue «Juan Hidalgo es el padre del usuario identificado en esta conversación. No hay más información sobre él en la nota recuperada», pero la acción serializada tenía `retrieval.items=[]` y `related_items=[]` y devolvía respuesta en `action.apolo` con `source: atlas`. Esto no satisface el contrato vigente de devolver nota/contenido y backlinks sin síntesis libre. No se cambió ningún prompt para acomodarlo ni se declara READ conforme.
- Abrir el hilo WRITE, volver al feed, abrir el hilo READ y recargar persistió ambas tarjetas completadas. Capturas y hashes están en `/mnt/samsung/Odyssey_Backups/odyssey-front-20261206-e2e/evidence/`; respuestas, trazas parciales y el patch del vault sintético están en `evidence/raw/`. La interfaz conserva dos fallos antiguos con estado `null` como «Recibida»; no son fallos del producto actual verificables con el nuevo passthrough. El request nuevo «Hola» acabó en `needs_attention` y el feed mostró «Espera aclaración»; no es una tarjeta de fallo.
- ntfy confirmó `NTFY_MESSAGE_SENT` para el hito de WRITE/READ; el resumen enviado indica explícitamente el límite de READ y 9/14 (64%).

## DEV restaurado

- Drop-in sintético respaldado en `/mnt/samsung/Odyssey_Backups/odyssey-front-20261206-e2e/restore-state/90-odyssey-front-e2e.conf.before-restore`; SHA-256 `c6881a47952c14a24355d41d7edb2ca936e99a3f2e1bd28f2b50bdda3887e7b7`. Se retiró y systemd se recargó. `scripts/odyssey-dev deploy` volvió a desplegar sin overrides sobre las rutas diarias, commit `3d3d9bdcb7d8ec1aebfe800def001dccd4d07cd6`.
- Verificación final: runtime y n8n DEV activos/sanos, workflow y huellas de assets en `MATCH`, checkout limpio y marca desplegada igual al HEAD. `GET /healthz` local respondió `{"ok": true, "service": "odyssey-runtime"}`. La URL pública `https://odyssey-dev.ragdehl.com/api/odyssey` respondió HTTP 302 y el route checker indicó `MATCH`; esto confirma la protección de acceso, no una sesión Access autenticada.
- El vault diario tiene solo `people/odyssey-dev-synthetic-person.md` (SELF); no hay pendientes. El único manifest de conversación restante pertenece al otro actor preservado. El archivo temporal de actor/SELF conserva modo 600. PROD PID 1704, PROD y su n8n no se tocaron. CLEANROOM sigue suspendido.
- Para restaurar los cuatro servicios CLEANROOM a demanda: `systemctl --user start odyssey-mvp-synthetic-runtime.service odyssey-mvp-ui-host.service` y `docker start odyssey-cleanroom-n8n odyssey-cleanroom-host`. No se iniciaron al terminar, para evitar volver a presionar la RAM del Pi. El drop-in sintético de DEV se puede recuperar desde el backup anterior y requiere `systemctl --user daemon-reload`; la ruta diaria actual no depende de él.

## Impacto downstream de recuperar los archivos consumidos

`GuardedWriteStageAdapters` lee los prompts/schemas de Kronos y Hermes/Luna-B; sus resultados pasan a `SequentialWritePlanner`, Atlas y Core/Writer. Los archivos restaurados son idénticos a los incluidos en trazas congeladas, así que no cambian entradas, interpretación, modelos/settings, salidas ni consumidores frente a esa evidencia. La recuperación de archivos solo evita `FileNotFoundError`. La observación de que la ruta READ devuelve un `answer` con recuperación serializada vacía permanece como desvío sin corregir.
