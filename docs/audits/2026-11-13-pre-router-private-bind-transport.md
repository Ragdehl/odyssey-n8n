# Recuperación del bind privado y transporte cleanroom

Fecha: 2026-11-13  
Rama: `recovery/pre-router-mvp-20261113`  
HEAD evaluado: `a1a99e783c8e56d3a20cc2e7dfa1ad910864d90d`

## Resultado

**BLOCKED; no es PASS_BACKEND ni PASS de producto.** Se corrigió el bloqueo de red original en la instancia sintética, pero el webhook de n8n no quedó activo tras importarlo/publicarlo. No se hizo una llamada de producto ni al proveedor; no hay requestId, escritura Markdown ni replay.

## Evidencia

- Solo se modificó `/tmp/odyssey-pre-router-stage1-20261113/run.sh`: `ODYSSEY_RUNTIME_HOST=172.19.0.1`, conservando puerto `28777`. El código del runtime y los servicios DEV/PROD no se tocaron.
- El runtime sintético inició con vault/estado/actor de `/tmp/odyssey-pre-router-stage1-20261113`; `GET http://172.19.0.1:28777/healthz` respondió `200` y `{"ok": true, "service": "odyssey-runtime"}` desde host y desde `odyssey-cleanroom-n8n`.
- Se importó en el n8n cleanroom el flujo aislado `odysseyOct1Transport`: Webhook `POST /webhook/odyssey-transport-oct1` → HTTP `POST http://172.19.0.1:28777/execute` → Respond to Webhook. No interpreta contenido.
- La petición directa de control `{"request":"Hola","request_id":"bad/id"}` a `/execute` respondió `400 {"error": "invalid request"}` antes de Core/proveedor. Es el control no facturable.
- La misma petición al webhook respondió inicialmente `200` sin cuerpo, sin evidencia suficiente de la respuesta del runtime. Tras reimportar/publicar y reiniciar únicamente `odyssey-cleanroom-n8n`, el webhook respondió `404 Cannot POST /webhook/odyssey-transport-oct1`; no se alcanzó el runtime en esta repetición. El comando CLI `update:workflow`/`publish:workflow` informó que no aplica cambios mientras n8n está en ejecución; tras reinicio el webhook siguió sin registrarse. Flujo importado, pero activación no demostrada.

## Coste y persistencia

- Llamadas al proveedor: **0**. Gasto nuevo: **USD 0**.
- No se modificó ni liberó el ledger. El límite incremental sigue en USD 2.00; reservas previas conocidas: USD 0.75, liquidación conocida USD 0.00 y margen conservador máximo USD 1.25.
- No hubo escritura de producto en Markdown ni replay.

## Bloqueo restante

La comprobación de red ya está resuelta: el listener privado `172.19.0.1:28777` es alcanzable desde n8n. Falta una activación efectiva del workflow en n8n cleanroom; evidencia verificable: `404 Cannot POST` después de importación/publicación y reinicio. No se debe hacer una llamada IA hasta que el webhook registrado devuelva, de forma observable, el JSON `400` del control inválido encaminado por `/execute`.
