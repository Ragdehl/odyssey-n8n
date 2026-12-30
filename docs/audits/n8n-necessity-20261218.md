# ¿Necesita Odyssey a n8n? Auditoría y prototipo sin n8n (18/12/2026)

**Estado:** prototipo aislado en la rama `proto/runtime-edge-20261218`, sin desplegar. No se cambió ninguna ruta pública, ni DEV, ni PROD, ni n8n o sus datos. Solo hubo comprobaciones no mutantes de DEV (un `GET` de la página para leer sus cabeceras).

## 1. Qué hace n8n hoy (inventario real)

| Responsabilidad | Cómo la cumple | Valor propio de n8n |
|---|---|---|
| **Servidor HTTP del producto** | Workflow `odyssey-online-static`: 20 webhooks GET con `readWriteFile`, uno por fichero de `odyssey_web`. Workflow `odyssey-online`: 5 webhooks POST (`request`, `conversation`, `notes`, `calendar`, `insights`). | Ninguno: es un servidor de ficheros y un proxy. Cada petición es una ejecución de n8n (~100–200 ms y escrituras SQLite). |
| **Validación de envoltorios** | 5 nodos Code con listas de campos y límites por operación. El runtime vuelve a validar campos e identidad. | Duplicada. |
| **Identidad** | DEV inyecta un actor fijo. PROD **decodifica** el JWT de Cloudflare Access sin verificar la firma y pasa `iss`/`sub` como `external_principal`. | Ninguna verificación criptográfica: la seguridad descansa solo en que Access sea la única entrada. |
| **Presentación de producto** | ~22 KB de JavaScript en nodos Code (`presentProduct`, saneado de `operational`, proyección de conversaciones guardadas, respuesta final). | Lógica de producto escondida en n8n. Solo se prueba extrayendo el código del TypeScript. |
| **Persistencia del turno del asistente** | Un nodo HTTP llama a `/conversation/turn` del runtime antes de responder. | Orquestación de dos llamadas; trivial fuera de n8n. |
| **CSP** | n8n añade `Content-Security-Policy: sandbox …` sin `allow-same-origin`, que rompe la app. Una regla de transformación de Cloudflare la reescribe en `/api/odyssey` para cada hostname. | Negativo: obliga a un parche en el borde, y en local la app no arranca. |
| **Automatizaciones** | Ninguna: no hay disparadores programados ni integraciones externas. `storage-*.ts` y `odyssey-runtime.ts` son utilidades antiguas que no se despliegan en DEV. | — |
| **Errores** | `neverError` y ramas `onError` que traducen fallos a JSON con HTTP 200. | Reproducible en pocas líneas. |
| **Despliegue y rollback** | `scripts/odyssey-dev deploy` renderiza el TS en el contenedor, importa y publica los workflows, reinicia n8n y verifica las huellas de los estáticos. El rollback es redesplegar un commit anterior. | Complejidad propia: render, import/publish, reinicio de n8n, verificación de montajes. |

**Coste medido de n8n:**
- **RAM:** 422 MB en reposo y 566 MB tras 15 cargas (proceso n8n más su *task runner*), en el n8n temporal.
- **Disco:** volumen DEV de 783 MB (base de 535 MB tras el `VACUUM`). Escribe en la SD 4–10 MB por carga de la app.
- **Latencia:** 100–200 ms por petición.
- **Mantenimiento:** imagen `n8n:2.33.7`, broker de runners y su configuración.

**Observaciones de estado, sin cambiar nada:**
- PROD no está en marcha: el contenedor `n8n` salió el 13/12 y no hay ninguna unidad de runtime PROD activa.
- El túnel `cloudflared` (gestionado de forma remota) solo da servicio hoy a DEV.
- `odyssey-container-dns-reconcile.service` sigue en `failed` (ya documentado).

## 2. Opinión

**Conviene sacar a n8n del camino crítico, y es viable.** En Odyssey n8n no aporta lo que lo justificaría: no hay automatizaciones, conectores ni flujos editables por el usuario. Lo que sí aporta son costes: RAM, escrituras en la SD, latencia por petición, una CSP que hay que parchear en el borde, una identidad PROD sin verificar y lógica de producto difícil de probar.

El runtime Python ya es un servidor HTTP con todas las operaciones. Servir la web y la API desde él, detrás del mismo túnel y la misma aplicación Access, **quita una capa sin añadir otra**.

n8n puede quedarse como herramienta externa de automatización si algún día hace falta, fuera del camino del producto.

**Lo que no cambia:** Access sigue en el borde y el ingress del túnel sigue limitado a las rutas del producto. El runtime privado conserva su validación y su frontera de identidad.

**Lo que mejora en seguridad:**
- el runtime verifica él mismo la firma, `iss`, `aud`, `exp` y `nbf` del JWT de Access;
- la CSP que sirve es igual o más estricta que la efectiva hoy;
- desaparece la dependencia de la regla de transformación.

## 3. Prototipo (`proto/runtime-edge-20261218`)

**Ficheros:**
- **`odyssey_runtime/public_edge.py`:** listener HTTP opcional dentro del proceso del runtime; se activa con `ODYSSEY_PUBLIC_PORT`, que hoy no está definido en ningún despliegue. Sirve las mismas 20 rutas estáticas y 5 POST. Reenvía al listener privado por HTTP local, la misma frontera que usaba n8n. También funciona como proceso independiente (`python -m odyssey_runtime.public_edge`) para medir.
- **`odyssey_runtime/product_presentation.py`:** port de la presentación de producto.
- **`odyssey_runtime/access_jwt.py`:** verificación RS256 del JWT de Access, solo con la biblioteca estándar. Sigue la guía oficial de Cloudflare: la clave por `kid` desde `/cdn-cgi/access/certs`, con refresco limitado; `iss` igual al dominio del equipo; `aud` con el AUD tag; `exp`, `nbf` y `sub`.
- **Cabeceras de todas las respuestas:**
  - CSP: el `sandbox` efectivo de hoy (incluido `allow-same-origin`) más `default-src`/`script-src`/`connect-src 'self'`, `object-src 'none'`, `base-uri 'none'` y `frame-ancestors 'none'`;
  - `nosniff`, `Referrer-Policy: no-referrer` y `X-Frame-Options: DENY`;
  - `Cache-Control` inmutable solo para JS/CSS con el commit desplegado (`?v=<commit>`); `no-store` para todo lo demás.

**Paridad funcional, probada contra el propio n8n:**
- `tests/support/n8n_workflow.mjs` renderiza `workflows/odyssey-online.ts` con un SDK simulado. Los 8 nodos Code salen **idénticos byte a byte** al render de docker que despliega DEV.
- **Presentación:** 8002 casos fuzz (todas las ramas, también las excepciones de JS) y **548 respuestas reales únicas** del runtime grabadas en las baterías sintéticas del agente único. **0 diferencias.** Una alteración deliberada del port se detecta.
- **Validadores:** 28.960 cuerpos (barrido sistemático campo × valor sobre cada operación más fuzz) en las 5 rutas. **0 diferencias.** El barrido encontró y corrigió un fallo real del port (`{}` es verdadero en JS), y las alteraciones de límites (`limit`, `page_size`, longitudes) se detectan.

**Seguridad y aislamiento** (`tests/runtime/test_public_edge.py`, 8 tests):
- **JWT rechazado:** firmado con otra clave, `aud` o `iss` ajenos, caducado, `nbf` futuro, sin `exp`, `sub` vacío, clave de 1024 bits, `alg: none`, `HS256`, firma basura, o carga alterada.
- **Claves:** un `kid` desconocido refresca los certificados como mucho una vez por minuto.
- **Rutas:** `..` y `%2e%2e`, ficheros ocultos, `index.html` directo, rutas de n8n (`/rest/…`) y `/healthz` dan 404. Métodos no admitidos dan 405. Cuerpo mayor de 4 MiB da 413; sin longitud, 411.
- **Identidad falsificada en el cuerpo:** se rechaza en Notes (el runtime no llega a recibir la petición) y se descarta en `conversation`/`request`. La identidad la pone siempre el transporte.
- **PROD falla cerrado:** sin JWT válido devuelve 401 en estáticos y API, sin tocar el runtime. La configuración PROD exige Access y prohíbe los ajustes de identidad DEV.

**E2E** (runtime real del prototipo sobre la bóveda sintética, edge integrado y sin n8n):
- **Lectura real** «¿Dónde vive Quique Arana?»: respuesta con evidencia, sin efectos.
- **Escritura real** «Hoy he visto a Quique en el Jardín Botánico.»: fact en el día 18/12 con enlace al lugar y la referencia pendiente «Quique». El mensaje nombra a los candidatos.
- **Persistencia:** la conversación se recarga con el turno del asistente y su `speaker_id`.
- **Navegador**, con la **CSP aplicada de verdad** (sin `setBypassCSP`) contra el edge: 0 violaciones de CSP, 0 errores de página, misma lista (39 filas), detalle de nota y calendario diferido. No se repitió el navegador con el runtime real porque, junto a DEV, la memoria disponible quedaba bajo el umbral.

**Comparación**, mismo stub sintético detrás, mismo navegador, P2–P4 en ambos:

| | n8n (temporal) | Edge del runtime |
|---|---|---|
| Abrir→lista, en caliente (mediana de 6) | 1,12 s (1,0–8,2) | **0,45 s** (0,41–0,53) |
| Abrir→lista, en frío (mediana de 3) | 5,0 s | **0,53 s** |
| Detalle de nota | 120–160 ms (picos de 4,8 s) | **20–40 ms** |
| RSS del componente | 422 MB en reposo → 566 MB | 34 → 38 MB independiente; integrado, unos pocos MB dentro del runtime |
| Escritura en disco por carga | 3,9 MB (volumen nuevo; DEV real: 8–10 MB) | **0 B** |
| Disco persistente | volumen de 783 MB en DEV | ninguno |

**Regresión de la rama:** Python 1653 aprobados, 0 fallos; JS 186/186.

## 4. Propuesta de migración (no ejecutada; requiere revisión)

1. **Revisión** del prototipo y de este informe.
2. **DEV en paralelo:** activar `ODYSSEY_PUBLIC_PORT` en la unidad DEV, con `ODYSSEY_ACCESS_TEAM_DOMAIN` y `ODYSSEY_ACCESS_AUD` de la aplicación Access de DEV, y escuchar en la IP del puente que usa el túnel. Añadir al túnel un hostname o ruta de prueba hacia ese puerto. **Esto cambia la configuración de Cloudflare (ingress) y necesita aprobación explícita.** n8n sigue sirviendo el hostname actual.
3. **Verificación autenticada** desde el navegador del usuario: CSP efectiva, Access y flujo completo.
4. **Corte en DEV:** apuntar el ingress del hostname DEV al edge. El rollback es devolverlo a n8n; n8n y su volumen se conservan intactos.
5. **Después de observar DEV:**
   - retirar la regla de transformación de la CSP de DEV;
   - simplificar `scripts/odyssey-dev` (render, import, publish y montajes de n8n);
   - decidir PROD aparte, que hoy está parado.

**Riesgos y límites conocidos:**
- **Paso 2:** necesita los valores de Access (team domain y AUD tag). No son secretos, pero no están en el repositorio.
- **Servidor expuesto:** el runtime usa `ThreadingHTTPServer`, que no es un servidor endurecido. Detrás de `cloudflared` y Access es aceptable, porque el túnel no expone el puerto a Internet. Hay timeouts de socket y límite de cuerpo.
- **Fallo único:** si el runtime cae, cae también la web. Hoy ya ocurre: n8n sin runtime no sirve nada útil.
- **Doble mantenimiento temporal:** mientras n8n siga siendo la vía activa, la presentación existe en JS y en Python. Las pruebas de paridad lo vigilan hasta retirar n8n.
- **CSP:** `style-src` mantiene `'unsafe-inline'` como precaución; todavía no se ha probado sin él. Aun así sigue siendo más estricta que la efectiva hoy.

## 5. Migración progresiva en DEV (18/12/2026, autorizada)

**Estado:** la vista previa está publicada en paralelo y pendiente de tu validación autenticada. El corte no está hecho: `/api/` sigue sirviéndolo n8n.

1. **P2–P4 en DEV:** `deploy/hades-p2-p4-20261218` @ `e4f4adeb`. Health ok, n8n sano. Los JS/CSS con `?v=<commit>` salen `immutable` y el manifest `no-store`. El validador n8n acepta `query_batch` (un lote vacío se rechaza). Los clientes servidos incluyen `page_batch` y la carga diferida del calendario.
2. **Revisión de seguridad previa a la exposición** (`cf514878`):
   - cualquier respuesta anticipada cierra la conexión, y se rechazan los GET/HEAD con cuerpo, así que no hay desincronización en conexiones reutilizadas por `cloudflared`;
   - TE+CL da 400; `chunked` se acepta con límite;
   - la identidad se comprueba antes de leer el cuerpo;
   - JSON anidado y `NaN` controlados; error inesperado → 500 sin detalles;
   - Access a medio configurar o un listener fuera de loopback sin Access impiden arrancar;
   - en el JWT, `nbf` booleano rechazado y certificados sin seguir redirecciones.

   Tests: 11 del edge, el ajuste de lista blanca y la regla de vista previa. Regresión: 1672 Python y 186 JS, todo verde.
3. **Valores de Access**, leídos de fuentes autoritativas sin inventar nada:
   - el AUD, de la aplicación Access «Odyssey DEV» vía API (token existente, solo lectura). Coincide con el `kid` de la redirección de login;
   - el team domain `https://<equipo>.cloudflareaccess.com`, de esa redirección. Su `/cdn-cgi/access/certs` sirve claves RS256. La API de organizaciones devolvió 403 por el alcance del token.
4. **Vista previa en DEV:** `deploy/runtime-edge-preview-20261218` @ `cf514878`.
   - Ajustes en `/data/odyssey-dev/state/public-edge.env` (modo 0640, sin secretos). El edge escucha en `172.18.0.1:28784` con el prefijo `/api-edge/`.
   - En el origen, sin JWT válido o con uno falsificado responde 401 en estáticos y API; `/api/` da 404 en el edge.
5. **Ingress en paralelo:** `odyssey_dev_public_routes.py preview-on` añadió una sola regla (`odyssey-dev.ragdehl.com`, `^/api-edge/` → `:28784`) antes de la regla n8n. Túnel de la versión 24 a la 25; la herramienta verificó que el ingress de PROD, la regla n8n DEV y la aplicación Access no cambiaron. Desde Internet sin sesión, `/api-edge/*` y `/api/*` redirigen al login de Access.

**Validación autenticada (la haces tú en tu navegador):** abre `https://odyssey-dev.ragdehl.com/api-edge/odyssey` y comprueba:
- carga la app, la lista de notas, el detalle de una nota, la pestaña Calendario, Insights y la lista de conversaciones;
- un mensaje de lectura, y si quieres una escritura pequeña. Ojo: escribe en la bóveda DEV, igual que `/api/`;
- en las herramientas de desarrollo, la cabecera `Content-Security-Policy` de la página y la consola sin errores de CSP.

`/api/` y `/api-edge/` comparten origen, así que también comparten las preferencias guardadas en el navegador.

**Rollback de la vista previa:**
```bash
odyssey_dev_public_routes.py preview-off --authorized-dev-change
rm /data/odyssey-dev/state/public-edge.env
scripts/odyssey-dev deploy   # o reiniciar el runtime
```
n8n y su volumen no se han tocado.

**Corte en DEV, solo tras tu validación:**
1. Servir `/api/` desde el edge: `ODYSSEY_PUBLIC_PATH_PREFIX=/api/`.
2. Apuntar la regla DEV del túnel a `:28784`. Esto requiere ampliar la herramienta, porque hoy exige el origen n8n.
3. Mantener n8n arrancado para poder volver atrás reapuntando el ingress.
4. Después de observar DEV, retirar la regla de transformación de la CSP de DEV y simplificar el despliegue.

PROD queda fuera.

### Preparado para el corte (`3e374853`, desplegado en DEV)

- **Valores de Access confirmados por el usuario en Cloudflare:** `<equipo>.cloudflareaccess.com`, el AUD `<AUD>` y el hostname `odyssey-dev.ragdehl.com`. Coinciden con los configurados.
- **El edge sirve `/api/` y `/api-edge/`** desde un único listener, `172.18.0.1:28784`. El túnel sigue enviando `/api/` a n8n (`public-status`: `dev_origin: n8n`, `edge_preview: true`). Desde el origen, sin JWT, ambas rutas dan 401.
- **Corte:** `odyssey_dev_public_routes.py origin-edge --authorized-dev-change`. Solo cambia el `service` de la regla DEV; no hace falta reiniciar nada.
- **Rollback:** `origin-n8n`. n8n sigue arrancado y llama al mismo runtime privado.
- **Paso manual en Cloudflare tras el corte:** la regla de transformación DEV de `/api/odyssey` *fija* una CSP solo-sandbox y sustituiría la CSP más estricta del edge. El token no puede leer ni editar reglas (403). Hay que **desactivarla (no borrarla)** para poder reactivarla si se vuelve a n8n. La regla PROD no se toca.

### Corte DEV ejecutado (18/12/2026, tras la validación autenticada del usuario)

- **Validación previa:** el usuario probó en su navegador, autenticado, `/api-edge/odyssey`: navegación mucho más rápida y un WRITE correcto con grupo de hijos y calendario.
- **Corte:** `origin-edge`. La regla DEV `/api/*` apunta ahora al edge (`172.18.0.1:28784`); túnel de la versión 25 a la 26. La herramienta verificó que el ingress de PROD y la aplicación Access no cambiaron.
- **Comprobado tras el corte:**
  - Access: sin sesión, `/api/*`, `/api-edge/*` y rutas ajenas como `/rest/workflows` redirigen al login de `morning-forest-67f6`;
  - en el origen, sin JWT: 401;
  - runtime con health 200.
- **Persistencia:** las dos escrituras del usuario por el edge (15:03 y 15:26) quedaron en `COMMITTED` en Git, con el turno del asistente guardado igual que el mensaje entregado.
- **Rollback conservado:** n8n sigue arrancado (`172.18.0.1:28780` da 200) y el volumen `odyssey-dev-n8n-data` está intacto. Para volver: `origin-n8n` y reactivar la regla de transformación.
- **CSP, paso manual pendiente:** mientras la regla de transformación DEV de `/api/odyssey` siga activa, sustituye en esa página la CSP del edge por la antigua solo-sandbox (funcional, igual que antes del corte). La CSP del edge ya se validó en `/api-edge/`, donde la regla no aplica. Hay que desactivar la regla en el panel (ver respuesta al usuario).

### Regla CSP DEV desactivada y verificación (18/12/2026, 17:30)

- **Paso manual hecho por el usuario (capturas):** la regla de transformación «Odyssey DEV webhook same-origin» está desactivada, no borrada. La regla PROD (`odyssey.ragdehl.com`) sigue activa.
- **CSP que emite el edge** en el origen (`172.18.0.1:28784`):
  - empieza por `sandbox … allow-same-origin`, igual que la antigua;
  - incluye `default-src 'self'`, `script-src 'self'`, `connect-src 'self'`, `object-src 'none'`, `base-uri 'none'`, `frame-ancestors 'none'` y `form-action 'self'`;
  - añade `X-Frame-Options: DENY`, `nosniff` y `no-referrer`.

  Con la regla desactivada, Cloudflare ya no la sustituye en `/api/odyssey`. La cabecera detrás de Access no se puede leer sin sesión. La comprobación final es la del navegador autenticado del usuario (DevTools → Network → `odyssey`).
- **Funcionamiento con esa CSP:** probado en local con el código y los assets desplegados (`3e374853`, `/data/odyssey-dev/runtime/web`), un runtime sintético y Chromium headless. En 2 cargas, la lista de notas, una nota abierta y el calendario se mostraron sin violaciones de CSP ni errores de página.
- **Access intacto:** sin sesión, `/api/odyssey`, `/api-edge/odyssey`, `/api/request` y `/rest/workflows` redirigen al login de `morning-forest-67f6` (`kid=b040bc37…`). La aplicación «Odyssey DEV» tiene 1 política. Sin JWT, el origen responde 401.
- **Estado del túnel:** versión 26, `dev_origin: runtime-edge`, `edge_preview: true`. Runtime y n8n con health correcto; volumen `odyssey-dev-n8n-data` intacto.

### Rollback a n8n (DEV)

El orden importa. n8n responde con una CSP solo-sandbox sin `allow-same-origin`, y la regla de transformación es la que se la añade. Sin la regla, la app servida por n8n pierde el almacenamiento del mismo origen.

1. **Cloudflare:** Rules → Transform Rules → Modify Response Header → **activar** «Odyssey DEV webhook same-origin». No tocar la regla PROD.
2. **Túnel:** desde `/home/ragdehl/projects/odyssey-dev`, ejecutar
   `.venv/bin/python scripts/odyssey_dev_public_routes.py origin-n8n --authorized-dev-change`.
   Cambia solo el `service` de la regla DEV, sin reiniciar nada.
3. **Comprobar:**
   - `odyssey_dev_public_routes.py status` muestra `dev_origin: n8n`;
   - sin sesión, `/api/odyssey` sigue redirigiendo al login de Access;
   - el usuario carga la app autenticado.
4. **Retirar también el edge (opcional):**
   - `preview-off --authorized-dev-change`;
   - borrar `/data/odyssey-dev/state/public-edge.env`;
   - `scripts/odyssey-dev deploy` desde `deploy/hades-p2-p4-20261218`. Sin ese archivo, el runtime no abre el listener público.

n8n y su volumen se conservan hasta que se decida retirarlos.
