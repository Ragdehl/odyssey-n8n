# Prueba E2E backend pre-Router — bloqueo de transporte

Fecha: 2026-11-13  
Rama: `recovery/pre-router-mvp-20261113`  
Commit base: `d684b95b3a031f988546eb57253f7a42b66b7de3`

## Resultado

**BLOCKED; no es PASS_BACKEND ni PASS de producto.** No se envió una solicitud de producto ni se llamó al proveedor. No hay requestId. No se escribió Markdown y no se probó replay. La UI y Chromium no son el bloqueo de este intento.

## Pruebas de transporte sin IA

- El contenedor `odyssey-cleanroom-n8n` sigue publicado solo en `127.0.0.1:18878`; `odyssey-cleanroom-host` sigue en `127.0.0.1:18789`. Ambos están en la red Docker `odyssey-cleanroom-net`; n8n tiene dirección `172.19.0.3` y gateway de host `172.19.0.1`.
- El runtime del checkout original arrancó con el wrapper seguro y solo con actor/vault/estado sintéticos en `/tmp/odyssey-pre-router-stage1-20261113`, configurado en `127.0.0.1:28777`. `GET http://127.0.0.1:28777/healthz` respondió `200` y `{"ok":true,"service":"odyssey-runtime"}`.
- La petición HTTP no facturable desde el contenedor n8n a `http://172.19.0.1:28777/healthz` terminó en `ECONNREFUSED`. El runtime escucha solo en loopback, por lo que el gateway de Docker no puede alcanzarlo. No se creó ni activó un workflow que no pudiera transportar la petición al runtime.
- No se cambió la red del contenedor, el bind del runtime, otros servicios ni las instalaciones n8n fuera de cleanroom. No se usaron credenciales DEV/PROD. No se configuró un host, parser, router o motor alternativo.

## Gasto y persistencia

- Llamadas a proveedor en este intento: **0**. Gasto nuevo: **USD 0**.
- El ledger previo contiene tres reservas de USD 0.25 (USD 0.75 reservados), una de ellas con settlement de USD 0. Queda margen conservador máximo de **USD 1.25** dentro del límite incremental de USD 2. No se añadió, liberó ni liquidó ninguna reserva en este intento.
- No se cambió ningún Markdown del vault sintético por una solicitud de producto. El runtime de prueba se detuvo al terminar el intento.

## Condición concreta para reanudar

Hace falta una ruta desde el contenedor cleanroom al listener del runtime que respete el aislamiento acordado. El bind actual en loopback cumple la condición de host sintético, pero es inalcanzable desde el bridge Docker. Sin cambiar a un bind accesible desde la red cleanroom o un mecanismo equivalente de red expresamente autorizado, n8n no puede transportar la petición. No se debe hacer una llamada IA hasta que un GET/POST no facturable desde n8n atraviese esa ruta correctamente.
