# Estado E2E real de recuperación — 14 noviembre 2026

Checkout `recovery/pre-router-mvp-20261113` en `48af96cc2db5833acdfb65a8d37e304d6370f0fd`. Prueba ejecutada con Chromium headless ARM64 real, abriendo el `odyssey_web/` del checkout en `http://127.0.0.1:18790/`; el arnés reenvía `/api/request` al webhook n8n cleanroom y Notes/Calendar/Conversation al runtime original. No se usó el HTML provisional de `18789`, DOM simulado, DEV/PROD ni llamadas directas a `/execute` para afirmar UI.

## Matriz ejecutada

| Caso | Resultado | Evidencia observable |
|---|---|---|
| Interfaz original en navegador | PASS | `title=Odyssey`, `lang=es`, composer, módulos y superficies originales presentes en Chromium. URL: `http://127.0.0.1:18790/`. |
| Envío vacío | PASS, sin petición | Click en Enviar no llamó `/api/request`. No cuenta como saludo semántico. |
| Preflight inválido `{}` desde la página | PASS, rechazo seguro | `/api/request` alcanzó el webhook y devolvió `HTTP 200 {"error":"invalid request"}`. No contiene una petición de usuario válida. |
| Recarga de Notes desde Markdown | PASS de lectura | La UI llamó `/api/notes`; respuesta runtime `kind=page`, `total=1`; mostró `Jardinería`. |
| Recarga de Calendar desde Markdown | PASS de lectura | La UI llamó `/api/calendar`; runtime devolvió mes `2026-11`, un día materializado y la vista diaria mostró `Jardinería` / `Necesita tierra fértil.` |
| Saludo semántico, creación, búsqueda no encontrada, modificación limpia, replay y mensaje compuesto | BLOCKED | No se enviaron peticiones válidas al proveedor. Ledger: 9 recibos antes y después; no se añadieron ni liberaron reservas. Evidencia previa registra USD 2.00 reservados, USD 0.00 liquidados. |

Las lecturas confirman el recorrido navegador original → APIs del runtime → Markdown sintético existente → render UI. El fixture actual proviene de intentos anteriores y su Git estaba pre-dirty; no se usó para modificar ni para afirmar aceptación de escritura durable. En este recorrido no se provisionó una sesión de actor sintético autenticado, no hubo escritura ni replay, y no se afirma PASS del MVP.

## Bloqueo y reanudación

La autorización incremental existente de USD 2 está agotada y las reservas anteriores siguen inciertas. Estado exacto para habilitar una petición de producto: `NEED_ADDITIONAL_USD_AUTHORIZATION`. No elevar el límite, reconciliar reservas ni llamar al proveedor hasta recibir autorización y capacidad presupuestaria verificable. El runtime sintético continúa en tmux `odyssey-recovery-ui-e2e`; n8n cleanroom sigue en `127.0.0.1:18878`.

El runner reproducible para navegador, rechazo sin proveedor y lecturas de Notes/Calendar es:

```sh
tests/recovery_real_e2e/run.sh
```

Usa el Chromium ARM64 y sus bibliotecas en ubicaciones de usuario, instala `puppeteer-core` desde el lockfile y sirve temporalmente el frontend original en loopback. El runner no envía peticiones válidas ni ejecuta escenarios que puedan consumir presupuesto.
