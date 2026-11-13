# Diagnóstico del webhook cleanroom

Fecha: 2026-11-13  
Rama: `recovery/pre-router-mvp-20261113`  
HEAD de partida: `8ef52d702f6a70d645ed5a286ae133d854dcca5d`

## Resultado

**BLOCKED — routing live no verificable porque n8n cleanroom está detenido y el daemon Docker no es accesible desde esta sesión.** No se hizo llamada al proveedor, no se modificó ni reimportó el workflow, y no se tocó ningún otro entorno. El estado `active=1` de SQLite no se interpretó como prueba de que hubiera un proceso vivo escuchando.

## Evidencia recogida

- `git status` estaba limpio en la rama solicitada; HEAD coincidía con `8ef52d702f6a70d645ed5a286ae133d854dcca5d`.
- Apertura SQLite estrictamente `mode=ro`: `workflow_entity` contiene `odysseyOct1Transport`, `active=1` y `activeVersionId=versionId=e7830c0d-c0d4-437d-af21-4ab018ceef22`. `webhook_entity` contiene `POST`, `odyssey-transport-oct1`, nodo `Isolated Webhook`.
- La definición persistida conecta `Isolated Webhook` → `Forward to original runtime` (`POST http://172.19.0.1:28777/execute`, JSON `={{ $json.body }}`) → `Return runtime response` (respuesta JSON serializada).
- Los logs de eventos guardan activaciones en modo `init` para ese workflow. El log conserva la ejecución webhook `13`: el nodo Webhook terminó; el nodo HTTP Request empezó y falló con `Bad request - please check your parameters`. Eso prueba que una instancia anterior registró y despachó esa ruta, pero no determina la causa del 404 HTML observado en otra ejecución/instancia.
- El intento actual a `POST http://127.0.0.1:18878/webhook/odyssey-transport-oct1` falla al conectar: no hay listener en 18878. `docker ps` no pudo consultar el daemon: `permission denied while trying to connect to the Docker API`.
- No hay proceso n8n del que observar `WEBHOOK_URL`, `N8N_WEBHOOK_URL` u otras variables de routing. El archivo local `n8n/config` expone únicamente la clave de cifrado; no se leyó su valor.

## Conclusión focalizada

La discrepancia no se explica por workflow inactivo: SQLite y los eventos de inicio contradicen ese diagnóstico. La evidencia disponible separa dos fallos distintos: (1) el HTML `Cannot POST` observado anteriormente requiere inspeccionar el proceso que realmente sirve el puerto y su tabla de rutas en el mismo instante; (2) una solicitud anterior sí atravesó Webhook y falló en el nodo HTTP Request por respuesta 400. Con n8n apagado y sin control del daemon no existe una prueba válida para decidir si el 404 se debe a URL/base path, método/path cargado o proceso/proxy, ni para atribuir una corrección al workflow.

No se hizo reimportación, publicación ni edición de DB a ciegas. La próxima acción verificable es que el operador habilite el acceso de ejecución autorizado al servicio **cleanroom** (sin DEV/PROD): iniciar únicamente esa instancia, capturar desde el mismo proceso la configuración de URL/base path sin valores secretos, repetir el POST inválido con captura de status/body y correlacionarlo con `execution_entity`/eventos. Entonces se puede corregir la causa concreta y repetir el smoke. No usar Admin API con credenciales de otros entornos.

## Gasto y persistencia

- Llamadas a proveedor: **0**; gasto nuevo: **USD 0**.
- No se alteró el ledger ni se creó una reserva.
- No hubo escritura de producto en el vault sintético.
