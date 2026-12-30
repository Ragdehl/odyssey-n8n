# Auditoría de rendimiento de Hades (Notas): abrir la app → lista → nota (18/12/2026)

**Síntoma del usuario:** demora al abrir la app hasta ver la lista de notas y al pulsar una nota hasta verla.

**Método:**
- Pila DEV real (página y API servidas por el n8n de DEV, runtime con el código desplegado `5faf1fdd`).
- Vault sintético de 71 notas. DEV real tiene 57 notas y 244 KB; solo se contaron los ficheros, sin leer su contenido.
- Chromium headless vía CDP; Raspberry Pi 5 con 4 GB, como máximo dos procesos de prueba.
- La API se midió directamente contra el runtime y a través de n8n. El A/B de n8n se hizo en una instancia temporal aislada, con un stub del runtime que devuelve respuestas sintéticas grabadas.
- Evidencia en `experiment/single-agent-20261217`, carpeta `docs/experiments/results/single-agent-20261217/phase4-v33/hades-perf/`.

## 1. Resultados

| Medida (navegador real, pila DEV) | Frío p50 / p95 | Caliente p50 / p95 | Total p50 / p95 / máx. (n=14) |
|---|---|---|---|
| Navegación → app lista (DOM y estáticos) | 5,5 / 12,7 s | 3,8 / 10,9 s | 4,0 / 10,9 / 12,7 s |
| Navegación → primera fila de la lista de notas | **10,7 / 22,7 s** | **7,1 / 13,3 s** | **10,0 / 16,5 / 22,7 s** |
| Pulsar una nota → detalle visible | 0,20 / 1,8 s | 0,19 / 3,4 s | 0,19 / 1,8 / 3,4 s |

En frío hay 8 cargas con perfil nuevo y en caliente 6 con el mismo navegador. La diferencia es pequeña porque los estáticos se sirven con `no-store` y ni en caliente hay caché.

**Waterfall de una carga** (29 peticiones, todas por n8n):
1. HTML.
2. 3 estáticos.
3. 11 estáticos, más uno encadenado.
4. 3 llamadas API: `notes capabilities`, `calendar month`, `conversation preferences`. Cada una tarda **~5,3 s** en paralelo, aunque pesa ≤ 1,7 KB.
5. 7 llamadas API: 6 × `notes query` (**una por tipo del NoteSchema**) y `conversation list`, ~2,6 s.
6. `conversation list` de nuevo.
7. `detail` y `backlinks`.

**Coste por operación:**

| Operación | Runtime directo (p50) | Vía n8n (p50) |
|---|---|---|
| `capabilities` | 23 ms | 219 ms |
| `calendar month` | 85 ms | 257 ms |
| `preferences` | 1 ms | 182 ms |
| `query` | 47 ms | 116 ms |
| `detail` | 49 ms | 217 ms |
| `backlinks` | 57 ms | 208 ms |
| Oleada de 7 en paralelo | 364 ms | 1.271 ms |

**Causa medida: n8n y la escritura en la tarjeta SD.**
- Por cada apertura de la app, el proceso n8n de DEV escribe **~10,6 MB** en disco; el runtime escribe 0 bytes. Son 448 MB escritos en 91 minutos de actividad.
- `iowait` del 17-20 % durante las cargas, con un 67 % de CPU libre.
- n8n de DEV guarda todas las ejecuciones con éxito (configuración por defecto). Conserva ~9.900 ejecuciones desde el 05/12, con 101 MB de `execution_data`, **219 MB de binarios en `storage/`** (cada estático servido se guarda como binario) y `database.sqlite` de 662 MB.
- **Reproducción aislada (variante A):** n8n temporal, mismos workflows renderizados y un runtime de coste cero. Resultado: abrir → lista p50 **11,1 s**, p95 15,1 s; 9,6 MB escritos por carga; `iowait` del 20 %. Sin n8n (estáticos desde un servidor de ficheros y API directa) la misma secuencia tarda **14 ms**. Con el coste real del runtime, el suelo es ≈ 0,5 s más el render del navegador.
- La variante B (ajuste `saveDataSuccessExecution: none` por workflow) **no es concluyente**. En la instancia temporal, n8n dejó todas las ejecuciones en `running`, un artefacto que en DEV no aparece (allí terminan en `success`), así que su escritura no es comparable. Hay que medirla en una ventana DEV.

**Factores secundarios observados:**
- Los estáticos (~750 KB en 16 ficheros) llevan `Cache-Control: no-cache, no-store` y cada uno es una ejecución de n8n.
- En cada apertura se piden `calendar month`, `conversation list` (dos veces) y `preferences`, aunque la vista inicial es Notas.
- La lista hace una petición por tipo (6-7) en lugar de una agrupada, y crece linealmente con los tipos del NoteSchema.
- **Memoria:** el runtime ocupa ~1,2 GB de RSS activo y la swap (2 GB) estaba llena; el runtime de DEV en reposo quedó en 134 MB residentes porque estaba en swap. La primera petición tras inactividad paga ese retorno: `detail` tardó 1,3 s la primera vez y 0,2 s las siguientes.
- El runtime no es el cuello de botella: todas las operaciones de lectura tardan ≤ 85 ms.

## 2. Optimizaciones propuestas, por prioridad

| # | Cambio | Impacto esperado | Esfuerzo | Riesgo | Estado |
|---|---|---|---|---|---|
| P1 | No guardar en n8n las ejecuciones con éxito: `EXECUTIONS_DATA_SAVE_ON_SUCCESS=none` y `EXECUTIONS_DATA_SAVE_MANUAL_EXECUTIONS=false` en `deploy/odyssey-dev-n8n.compose.yaml`, conservando las de error. Después, `VACUUM` de la base en mantenimiento. | Alto: elimina la mayor parte de los ~10 MB por carga y la contención de SQLite. Probablemente segundos por apertura. | 2 líneas | Bajo; se revierte quitando las líneas. Se pierde el historial de éxitos de n8n, pero el runtime ya guarda sus propias trazas. | **Medido y descartado** (ventana DEV 18/12, §4): sin mejora y deja ejecuciones en `running`. Revertido (`218907fe`). |
| P2 | Sacar los estáticos de n8n: servirlos desde el runtime o desde una ruta estática del túnel, con `ETag` o nombres versionados por commit y caché larga. | Alto: −16 ejecuciones n8n por carga y caché real en caliente (~750 KB menos). | Medio | Medio: cambia la frontera de entrega; afecta a CSP, Access y a la verificación de despliegue de `odyssey-dev`. | **Implementado en parte** en `perf/hades-20261218` (`129cf4d6`): caché versionada por commit, servida aún por n8n (§4). Sacar los estáticos de n8n sigue siendo una propuesta (§5). |
| P3 | Una sola operación «grupos de notas» que devuelva la primera página por tipo. | Medio: 6-7 → 1 ejecución en el camino crítico de la lista. | Medio (runtime, n8n y frontend) | Bajo | **Implementado** en `perf/hades-20261218` (`7cafcb82`), sin desplegar (§4). |
| P4 | Aplazar `calendar month` hasta abrir Calendario y unificar las dos `conversation list` de la carga. | Bajo-medio: −2 ejecuciones en la primera oleada. | Bajo | Bajo | **Implementado** en `perf/hades-20261218` (`bb68ad9c`), sin desplegar (§4). |
| P5 | Memoria: perfilar el RSS de 1,2 GB del runtime (modelo de embeddings e índices) y evitar que DEV quede en swap. | Medio para la primera interacción tras inactividad. | Medio | Bajo | Propuesta. |

**Métricas a repetir tras cada cambio:** el script CDP (`perf_cdp.mjs`, frío y caliente, ≥ 10 cargas), la escritura de n8n por carga (`/proc/<pid>/io`) y el `iowait`.

## 3. Límites de esta auditoría

- En el origen local, n8n entrega la página con `Content-Security-Policy: sandbox` sin `allow-same-origin`, y la app no arranca (`localStorage` lanza `SecurityError`). Para medir, Chromium ignoró la CSP (`Page.setBypassCSP`). Para el usuario, el borde público debe de reescribirla, pero no se ha verificado porque requiere autenticación de Access. Esto también impide hacer E2E de UI en local sin ese ajuste.
- No se midió la DEV real con las notas del usuario: solo se permiten comprobaciones no mutantes de salud, versión y procedencia.
- La red real (Cloudflare) añade su propia latencia por petición, que aquí no está. Con 29 peticiones por carga, reducir su número también ayuda en ese tramo.

## 4. Ventana DEV de P1 y medición de P2–P4 (18/12/2026, tarde)

### Ventana de mantenimiento DEV (autorizada)

- **Interrupción de DEV:** el runtime estuvo parado de 12:22:46 a 13:04:12 (≈ 41 min); en su lugar, un stub respondía con respuestas sintéticas grabadas. n8n estuvo parado de 12:41 a 13:00 (≈ 19 min) para el `VACUUM`. Hay una traza por paso en `~/.local/state/odyssey/single-agent-20261218/maint/window.log`.
- **Backup previo al `VACUUM`:** `database.sqlite` y su `-wal`, en modo 0600, en `/data/odyssey-dev/runtime/maintenance-20261218/` (SD, no en el disco externo), sha256 `ab2b69470cf6d868…`. `integrity_check` dio `ok` antes y después.
- **`VACUUM`:** 662 → 535 MB (30.867 páginas libres recuperadas) en 11 minutos. No se borró ninguna ejecución.
- **Estado final:** DEV en `2c4d4761` (correcciones del agente único). Runtime activo, health 200, n8n healthy y la cola sin cambios (`clarification` 6, `completed` 35, `error` 2).

| Variante (n8n DEV, stub detrás) | Carga→lista p50 / p95 (15 repeticiones) | Escritura de n8n por carga | iowait | Navegador en caliente, abrir→lista (mediana de 6) |
|---|---|---|---|---|
| A: antes | 8,97 / 14,2 s | 10,6 MB | 18,3 % | 7,1 s |
| B: P1 (`EXECUTIONS_DATA_SAVE_ON_SUCCESS=none`, …) | 8,91 / 15,8 s | 8,2 MB | 18,8 % | 8,8 s |
| C: B revertido + `VACUUM` | 9,36 / 13,9 s | 9,8 MB | 19,7 % | 8,1 s |

**P1 se descarta.** No mejora de forma medible. Además, con `SAVE_ON_SUCCESS=none`, n8n 2.33 dejaba cada ejecución de webhook en `running` (684 → 771 durante la medida), lo que acumula estado inconsistente. Lo revierte `218907fe`. El `VACUUM` tampoco cambia la latencia: el coste está en el número de ejecuciones de n8n por carga, no en el tamaño de la base.

### P2–P4 (rama `perf/hades-20261218`, sin desplegar)

Las dos variantes se midieron en un n8n temporal aislado (puerto 28781) con el mismo stub sintético detrás y la misma sonda Chromium (CSP ignorada solo para medir; ver §3).

| | Base `2c4d4761` | P2+P3+P4 `bb68ad9c` |
|---|---|---|
| Abrir→lista, en caliente (mediana de 6) | 3,9 s (3,2–9,8) | 1,07 s (1,0–9,1) |
| Abrir→lista, en frío (mediana de 3) | 8,1 s | 2,2 s |
| App lista (JS cargado), en caliente | 1,7 s | 0,15 s |
| Peticiones API en la carga | 12 | 6 |

- **P3 contra el runtime real** (bóveda sintética): `query_batch` de 6 tipos tarda 170 ms, frente a 293 ms de las 6 consultas sueltas. Las páginas son idénticas salvo `as_of` y su cursor, que también varían entre dos consultas sueltas iguales.
- **P4:** el calendario no pide `month` hasta abrir su pestaña, y con idioma guardado la carga hace una sola `conversation list`.
- **Regresión:** Python 1645 aprobados, 0 fallos; JS 184/184.
- **Sin cubrir:** el E2E de navegador contra n8n con el runtime real no se hizo, porque runtime y n8n temporal juntos bajaban la memoria disponible a unos 600 MB.

## 5. P2 completo y dependencia de n8n

Sacar los estáticos de n8n cambia la frontera de entrega (ingress del túnel, Access, la regla de transformación de la CSP), así que en P2 solo se implementó la caché versionada, que no la toca. La pregunta de fondo, si n8n debe seguir en el camino crítico, se evalúa en [n8n-necessity-20261218.md](n8n-necessity-20261218.md). Allí se mide un prototipo sin n8n que sirve también los estáticos.
