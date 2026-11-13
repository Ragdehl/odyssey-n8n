# Odyssey pre-Router — primera evaluación de la base antigua

**Fecha local:** 13 noviembre 2026, 20:09–20:12 CET. **Origen:** snapshot de código `431dbf3050e8ef54bc5467ce4311ec1b53bf6095` (1 octubre, antes del Router). **Checkout independiente:** `/home/ragdehl/projects/odyssey-recovery-pre-router-20261113`. Las instrucciones MVP fueron actualizadas después, **sin modificar código productivo**, en `7e4d3109`.

## Resultado reproducible sin proveedor (todos PASS)

| Parte | Orden de verificación | Resultado |
|---|---|---|
| Web original: chat, Notes y Calendar | `node --test tests/odyssey_web_app.test.mjs tests/odyssey_web_client.test.mjs tests/odyssey_web_notes.test.mjs tests/odyssey_web_calendar.test.mjs` | **58/58 PASS**, ~0,4s |
| Core: formato Markdown, consultas de notas, Calendar E2E sintético y mutaciones | `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/core/test_notes.py tests/core/test_note_queries.py tests/core/test_calendar_v0_e2e.py tests/core/test_direct_note_mutations.py` | **59/59 PASS + 45 subtests**, ~0,6s |
| Runtime, contrato n8n y replay/seguridad de proceso | `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/test_odyssey_online_workflow.py tests/runtime/test_runtime_process_safety.py tests/runtime/test_runtime_boundary.py` | **108/108 PASS**, ~15s |

Las pruebas Python usaron `PYTHONDONTWRITEBYTECODE=1`. Las pruebas de escritura de notas citadas usan fixtures temporales y/o fakes, **no** la bóveda personal. Los 225 tests de nivel superior (y 45 subtests) **no prueban** que el modelo IA interprete correctamente una frase real enviada desde la interfaz, ni que todo el workflow esté activo y conectado.

## Estado operativo tras cortes eléctricos

Raspberry Pi volvió a arrancar aproximadamente a las 20:04 CET, Desktop Commander conectado, y contenedores n8n/DEV/PROD existentes aparecen activos. Disco de 29GB ~85% ocupado (4,2–4,3 GB libres). La restauración del checkout solo ocupó ~20 MB. No se reinició, modificó ni redeplegó ningún servicio de usuario como parte de esta evaluación. La rama `cleanroom/odyssey-20261113` permanece separada.

## Próximo criterio (aún PENDIENTE)

**Una petición real, corta, autosuficiente y con una única operación**, enviada desde la interfaz original a un n8n/runtimes aislados con actor/vault sintéticos, interpretada por IA real, persistida y recuperable en Markdown después de recarga. Repetir exactamente el requestId debe devolver el resultado sin duplicación; saludo y mensaje complejo no deben escribir.

No ejecutar llamadas facturables hasta validar restricciones del proveedor, reservas previas de presupuesto y el aislamiento efectivo. Se prohíbe interpretar esta batería offline como MVP completado.

**Documentos normativos:** [AGENTS](../../AGENTS.md) y [MVP](../architecture/mvp-simple-phrases.md). **Funciones pospuestas:** [inventario](../roadmap/2026-11-13-deferred-functionality.md).

## Primera sonda de runtime sintético, sin proveedor — PASS parcial

**20:19–20:22 CET:** se preparó `/tmp/odyssey-pre-router-stage1-20261113` (modo 0700), una bóveda Git vacía y actor `synthetic-recovery`, con `ODYSSEY_VAULT_ROOT`, `ODYSSEY_STATE_ROOT`, `ODYSSEY_PENDING_ROOT`, `ODYSSEY_RUNTIME_ROOT`, `ODYSSEY_EMBEDDING_CACHE` y `ODYSSEY_SCHEMA_PATH` explícitos, `ODYSSEY_RUNTIME_HOST=127.0.0.1` y puerto `28777`. Sin acceso a red del proveedor: `OPENAI_API_KEY` de prueba **falsa**, `HF_HUB_OFFLINE=1` y `TRANSFORMERS_OFFLINE=1`.

- Primer arranque con caché sintética vacía: **FAIL esperado de prerrequisito**, `SemanticIndexError`: modelo `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2` no disponible localmente.
- Se identificó una caché de **artefactos públicos del modelo únicamente** en `/data/odyssey/runtime/phase11a-benchmark/embedding-cache`. Solo esos archivos de pesos/tokenizador/configuración (~241 MB) se **copiaron** a la caché sintética; no se usó ni modificó la bóveda, índices de usuario, secretos ni servicios productivos.
- Segundo arranque con artefactos aislados: **`GET http://127.0.0.1:28777/healthz` → HTTP 200** y cuerpo `{"ok": true, "service": "odyssey-runtime"}`.
- Se detuvo la instancia sintética inmediatamente después de verificarla y el puerto `28777` quedó cerrado. Al detenerla la memoria disponible volvió a ~1,4 GiB. No se realizó llamada de interpretación ni cambio de Markdown de usuario. Los contenedores DEV/PROD/n8n siguieron activos sin alteraciones.

**Próximo límite de aceptación todavía pendiente:** petición real del usuario desde la UI original → n8n aislado → IA real → escritura/consulta bajo bóveda sintética → recarga y replay. El resultado de `/healthz` prueba arranque, **no** funcionalidad completa. El saldo incremental y reservas de proveedor deben verificarse y reservarse antes de facturar.
