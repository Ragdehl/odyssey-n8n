# Pool físico con un FastEmbed compartido

## Resultado

La fase física terminó con **130/130 recibos**: los 125 originales del manifiesto y 5 variantes preregistradas. `progress.json` termina con `status=completed`, sin originales/variantes pendientes, reloads pendientes ni procesos activos. No se repitieron llamadas API de NEW52/NEW53: sus recibos ya ejecutados se reanudaron en la etapa `reload`.

La campaña observó 1.232 llamadas de proveedor en los recibos físicos combinados. Las 24 ejecuciones que faltaban al reanudar (19 originales y 5 variantes) usaron el embedder compartido real: 22 workers hablaron con el propietario PID 29401 y 2 con PID 30692, todos con el mismo `model_name` (`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`) y `model_version` (`fastembed-0.7.3`). Cada pool continuo tuvo exactamente un dueño de modelo. El pool inicial se cerró por el error del harness de HOLDOUT_GENERAL_01 antes de proveedor; se inició un segundo pool para los tres reloads y las dos ejecuciones pendientes. No hubo dos dueños simultáneos. Los recuentos por worker y por PID están en [shared-embedder-pid-reconciliation.json](shared-embedder-pid-reconciliation.json). NEW52/NEW53 solo usaron esos servicios durante reload; sus ejecuciones originales se conservaron sin repetirse.

Los 130 recibos tienen `outcome=completed` y replay idempotente observado. La verificación ampliada de reload (rutas Markdown, hashes del efecto, replay durable, respuesta, ausencia de nuevas llamadas/diagnósticos e índices reutilizables) está registrada en 128 recibos. C01/C02 conservan su evidencia histórica anterior: respuesta durable, replay sin cambios y coincidencia de rutas tras reload; su formato antiguo no incluye los hashes de índice y el conjunto ampliado de campos de reload. No se repitieron sus ejecuciones.

Los dos holdouts produjeron efectos físicos esperados por su fixture: HOLDOUT_GENERAL_01 creó un Document `Cuaderno de mareas` con el hecho suministrado; HOLDOUT_GENERAL_02 guardó “No estudio alemán” en SELF y “empecé a estudiar italiano” en el Calendar Day del 13 de noviembre. Ambos pasaron reload, replay, hashes e índices sin nuevas llamadas.

La campaña física acabó; eso no convierte todos los resultados de producto en PASS semántico. En los 130 recibos hay 115 respuestas con estado `completed` y 15 `needs_attention`/`CLARIFY`: H09, H15, N15, NEW15, NEW16, NEW25, NEW30, NEW34, NEW35, NEW42, NEW44, NEW51, NEW53, NEW57 y NEW62. NEW53 preserva la ambigüedad entre dos personas llamadas Luis. No hubo respuestas `failed` en los recibos finales. La ejecución confirma efectos, no adjudica de nuevo los oráculos históricos.

## Mecanismo reutilizable

[shared_local_embedder.py](../../../../../experiments/semantic_reference_lab/shared_local_embedder.py) ofrece `SharedFastEmbedderServer` y `SharedFastEmbedderClient`. El dueño carga una sola instancia de `FastEmbedTextEmbedder` con el modelo, cache local y `local_files_only=True`. Un directorio temporal privado (`0700`) contiene un socket Unix privado (`0600`); el protocolo JSON transmite operaciones `embed_documents` y `embed_queries`, conserva el orden y devuelve los floats con round-trip JSON. Un lock del propietario serializa el acceso al modelo. No abre un puerto de red, no incluye credenciales en mensajes y no guarda texto de embeddings en el log de PIDs.

El worker ejecuta `run_backend` y la composición canónica. Solo el proceso aislado de harness sustituye la factory importada por `odyssey_runtime.composition.FastEmbedTextEmbedder` por un cliente del socket. Sus roots, repositorios, índices, identidad y entorno siguen separados por caso; no se muta el entorno global entre hilos. El producto no importa este módulo.

El dispatcher existente [parallel-physical-originals.py](parallel-physical-originals.py) ahora deriva el trabajo desde el manifiesto y los recibos: reanuda `reload_pending`, reconcilia recibos completos, rechaza sobrescribir estados inciertos, valida los hashes de fixtures y continúa los casos no ejecutados. Desde la raíz del worktree se invoca con:

```bash
/home/ragdehl/projects/odyssey/.venv/bin/python docs/experiments/results/tracs-final-certification-20261210/phase2/parallel-physical-originals.py
```

El host debe permitir sockets Unix y el acceso local autorizado al proveedor. El dispatcher guarda el progreso incremental en `progress.json`/`parallel-physical-progress.jsonl`, las ejecuciones en logs y los workers por PID en cada recibo.

Paridad local sin proveedor: `embed_documents` produjo exactamente los mismos vectores dentro del propietario y a través del socket; lo mismo ocurrió con `embed_queries`. La evidencia registra modelo/versión y permisos del filesystem en [shared-embedder-parity.json](shared-embedder-parity.json). Las llamadas de worker se concilian en [shared-embedder-pid-reconciliation.json](shared-embedder-pid-reconciliation.json). La implementación usa el `FastEmbedTextEmbedder` real; no sustituye resultados ni modelo por un mock.

## Pool y recursos

El dispatcher probó niveles objetivo 2, 3, 4 y 5 con admisión basada en RAM disponible, RSS observado, swap-out, OOM y boot ID. El pico observado fue **5 runtimes** y el máximo nivel que completó dos ciclos antes de escalar fue **4**. Al objetivo 5, la fase registró un mínimo de 1.046 MiB disponibles y 929 páginas acumuladas de swap-out; no hubo OOM, reinicio ni cambio de boot. El disco libre se mantuvo sobre 4 GiB. La cola se agotó después de los holdouts; el último tramo de dos ejecuciones usó pico 2. No se reiniciaron servicios ni se modificó swap.

Esta medición comparte deliberadamente el proceso del modelo local. **No es una medición cold-start independiente por runtime**, ni una certificación de rendimiento de producto bajo carga general. El servicio serializa inferencias FastEmbed; el paralelismo restante ocurre entre runtimes y llamadas del proveedor.

## Incidente conservado

La primera invocación de HOLDOUT_GENERAL_01 terminó antes del proveedor con `KeyError: 'schema'`: el manifiesto preregistrado tiene `schema_source` y `schema_sha256`, sin schema inline. Se corrigió solo el harness para cargar el archivo declarado tras verificar su SHA-256. La ejecución posterior y su reload completaron. El evento inicial queda conservado en [campaign-harness-incidents.jsonl](campaign-harness-incidents.jsonl); no se borró ni se reintentó ninguna llamada API aceptada.

La paridad local inicial encontró `EPERM` al crear el socket dentro del sandbox. Se repitió mediante aprobación nativa del host, como indica el procedimiento del worktree. El transporte de notificaciones también se confirmó con `NTFY_MESSAGE_SENT` en inicio, paridad, cada escalada y fin.

## Huella y alcance

Se modificaron solo el harness experimental, el dispatcher y los artefactos de esta fase. Se conservaron los dirty diffs presentes al comenzar. No se cambiaron prompts, fixtures, oráculos, Core, Runtime de producto, DEV/PROD, servicios ni swap. Se ejecutó compilación Python focal del harness; no se repitió la suite completa del producto.

La campaña usó Git HEAD `652f474d25c29f9b9a1425172de3994635e731dd`. Manifiesto y huella congelada se conservaron (SHA-256 `735d45b975ba003b0147f023be0f690455e514d9ef2ae97761aaf4cbf6d94a54` y `c82ca8f74b137abe1319dc2acf7587a92636f41a69db207072b84138f278b188`). SHA-256 final: `real_planner_live.py` `ffad1069f3392ac50c2424f23e9a589ba3338b107b8e08acd8da6dba91bb7a6e`; [shared_local_embedder.py](../../../../../experiments/semantic_reference_lab/shared_local_embedder.py) `90f9107f2dec0e3469d99d083d7f483058b05d7ace741b4004ccb2f393a1e0c4`; dispatcher `5cf7fe2e4689e070fb9ec900b4ab748e2402697976e41e4a8103d93a511a3876`.
