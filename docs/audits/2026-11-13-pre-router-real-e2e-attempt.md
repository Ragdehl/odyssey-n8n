# Prueba E2E real pre-Router — intento bloqueado

Fecha: 2026-11-13  
Rama: `recovery/pre-router-mvp-20261113`  
Commit evaluado: `36aed89288b8c8b7f5de10487119d724fa1f7b19`

## Resultado

**BLOQUEADO; no es PASS de producto.** No se envió una petición de producto ni se llamó al proveedor. No hay requestId. No se reservó ni liquidó presupuesto; no se cambió el ledger. No se escribió Markdown. Por tanto no se pudo verificar respuesta de producto, recarga, lectura ni replay.

## Evidencia obtenida

- Docker muestra `odyssey-cleanroom-n8n` y `odyssey-cleanroom-host` arriba; no se ejecutaron comandos contra `n8n` ni `odyssey-dev-n8n`.
- `http://127.0.0.1:18878/healthz` respondió HTTP 200. El host cleanroom en `127.0.0.1:18789/healthz` respondió HTTP 200 con modo `synthetic-cleanroom` y transporte `n8n`.
- El handshake de `/__test/session` rechazó inicialmente una petición sin origen; el handshake same-origin con `Origin` y `Sec-Fetch-Site` generó cookie sintética. No llegó a abrirse una sesión interactiva de navegador.
- No se encontró ejecutable `chromium`, `chromium-browser`, `google-chrome`, `google-chrome-stable` ni `firefox` en `PATH`. El estado archivado de Stage 0/1 también registra que Chromium headless no se pudo iniciar por ausencia del navegador y bibliotecas del sistema.
- El n8n aislado dispone del workflow `Odyssey Cleanroom Stage 0-1 Provider` descrito en `cleanroom/odyssey-stage01-transport.workflow.json`. Ese workflow transporta una interpretación entre el host cleanroom y un adaptador local de proveedor, usando la credencial de transporte separada. No es `workflows/odyssey-online.ts`.

## Comparación del contrato y límite de reutilización

El contrato original en `workflows/odyssey-online.ts` conecta la solicitud de la interfaz con el runtime, da forma a su resultado y atiende las rutas de consulta. El entorno cleanroom disponible expone la UI original estática, pero su endpoint `/api/request` se compone en `cleanroom/host/server.js` con `odyssey_clean_engine`; n8n solo se usa como transporte hacia el proveedor. No pasa por `odyssey_runtime` → `odyssey_core` ni demuestra persistencia mediante la ruta Markdown canónica del runtime original.

Por ello activar o reutilizar ese workflow en su forma actual probaría otra composición semántica, no el recorrido solicitado del MVP recuperado. Importar el workflow original tampoco está preparado por la evidencia disponible: exige configuración de despliegue y runtime, y no se verificó una instancia aislada que lo ejecute con el vault sintético servido por el runtime original. No se modificó el workflow, el n8n, el host ni los servicios.

## Bloqueo concreto y siguiente condición necesaria

La prueba desde la UI original necesita (1) navegador ejecutable con las dependencias disponibles para usar el host loopback cleanroom y (2) una composición n8n aislada del workflow original conectada al runtime original iniciado contra el vault sintético. El transporte Stage 0/1 existente no satisface (2). Hasta verificar ambos puntos, no hay gasto justificado.

No se probó una solicitud de saludo o consulta sin escritura: ambas también requieren atravesar el intérprete semántico real y no resuelven el bloqueo de composición/UI. No se hicieron reintentos IA.
