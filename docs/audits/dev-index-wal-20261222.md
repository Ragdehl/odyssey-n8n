# Índices derivados en WAL+NORMAL con reconstrucción segura (22/12/2026)

Estado:
- **implementado y probado en la rama `perf/index-wal-20261222`**, sobre `dev` 73bb0c15;
- **no integrado ni desplegado**: DEV sigue en 9f25a793 con los índices en modo delete;
- diseño previo: [propuesta del 21/12](dev-index-safe-rebuild-20261221.md); diagnóstico: [refresco en DEV](dev-refresh-diagnostics-20261221.md).

## Alcance
- **Cambian:** solo `context.sqlite3` y `semantic.sqlite3`. Son reconstruibles, porque Markdown es la fuente.
- **No cambian:** los almacenes durables siguen como estaban:
  - cola de operaciones y recordatorios: WAL con `synchronous` por defecto, FULL;
  - borradores de la Forja: delete+FULL;
  - conversaciones, bóveda Git y configuración.
- Sin cambios en prompts, esquemas ni Apps.

## Cambios
- **`odyssey_core/index_file.py`**, con tres piezas:
  - **`configure_index_writer`:** cada conexión de escritura de un índice pide `journal_mode=WAL`, `synchronous=NORMAL` y `SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE`. Si otra conexión impide el cambio de modo, esa escritura sigue en el modo actual con FULL.
  - **`install_index`:** una reconstrucción completa ya no renombra sobre el archivo vivo. Copia las páginas con la API de backup de SQLite dentro de una transacción del archivo vivo, que conserva su inodo, su `-wal` y su `-shm`, y después hace `wal_checkpoint(TRUNCATE)`.
    - **Nunca se renombra sobre un archivo vivo existente** (revisión del 22/12, ver «Revisión del respaldo por renombrado»).
    - Si el tamaño de página difiere, se ajusta la temporal, que es solo del llamador, con `VACUUM`, y se copia igual.
    - Si el archivo vivo no se puede abrir ni recibir la copia, `IndexInstallDeferred`: no se toca, y la reconstrucción falla hasta una ventana de mantenimiento.
    - Solo un archivo vivo **ausente** se crea por renombrado: nace en WAL, se sincroniza y antes se borran los sidecars huérfanos.
  - **`remove_sidecars`:** `delete()` también borra `-wal`, `-shm` y `-journal`.
- **Usuarios de estas piezas:**
  - `_refresh_index_rows` y la migración de índices de consulta de `ContextIndex` usan `open_index_writer`;
  - las dos reconstrucciones usan `install_index`;
  - `publish_schema_indexes` (publicación de la Forja) comprueba antes los dos índices con `ensure_installable` y luego usa `install_index`, en lugar de `os.replace`: si uno no admite la copia, no cambia ninguno.
- **Temporal de reconstrucción:** se escribe con `synchronous=OFF`. Es desechable, y al instalarse se copia por el WAL del vivo o se sincroniza antes del renombrado.

## Hallazgo nuevo frente al banco del 21/12
- **El coste se movía al cierre:** con WAL+NORMAL y una conexión por refresco, cerrar la última conexión hace un checkpoint síncrono, así que el coste del commit pasaba al cierre.
- **Microbanco en la SD** (`micro-commit-1.jsonl`, 20 filas por transacción, 30 rondas):

| Modo | commit p50 / p90 | cierre p50 / máx | total p50 / p90 / máx |
|---|---|---|---|
| delete+FULL (hoy) | 37 / 269 ms | 0,1 ms | 38 / 270 / 444 ms |
| delete+NORMAL | 34 / 247 ms | 0,1 ms | 35 / 248 / 833 ms |
| WAL+NORMAL | 7 / 10 ms | **31 / 1260 ms** | 39 / 45 / 1286 ms |
| WAL+NORMAL sin checkpoint al cerrar | 0,1 / 0,1 ms | 0,1 ms | **2 / 2,6 / 28 ms** |

- **Consecuencia:** el cierre sin checkpoint forma parte del cambio. El checkpoint automático, a 1000 páginas, mantiene el WAL acotado a unos 4 MiB por índice.

## Pruebas (offline)
- **`tests/regression/test_index_wal_rebuild.py`**, 17 pruebas:
  - un refresco pasa el índice a WAL+NORMAL;
  - una reconstrucción con un `-wal` vivo, retenido por otro lector, sirve el contenido nuevo;
  - un lector con transacción abierta conserva su snapshot y después ve lo nuevo;
  - un archivo vivo ausente con sidecars huérfanos se crea limpiamente;
  - un archivo vivo ilegible queda intacto (mismo inodo y bytes) y la reconstrucción se aplaza; tras el mantenimiento se reconstruye;
  - páginas dañadas con cabecera válida: se reparan en el sitio, con el mismo inodo;
  - otro tamaño de página con un lector abierto: copia en el sitio, el lector conserva su snapshot y el tamaño de página se mantiene;
  - un lector, del mismo proceso o de otro, que sigue con el archivo borrado abierto: al cerrarse no borra el `-wal` del archivo nuevo;
  - publicación de esquema con el runtime compuesto: con otro tamaño de página y un lector abierto copia en el sitio; si un índice es ilegible, no cambia ninguno de los dos;
  - arranque con un índice ilegible: se detiene sin sustituirlo (límite aceptado);
  - si un lector bloquea el cambio de modo, la escritura sigue en delete+FULL;
  - salida abrupta (`os._exit`) antes y después del commit: queda íntegro, y un cambio no hecho desde Markdown no se reutiliza y se reconstruye;
  - modelo de corte de luz con el último commit perdido: el arranque no lo reutiliza, el incremental lo rechaza como deriva y la reconstrucción lo recupera;
  - reproducción documentada del peligro del renombrado.
- **Las pruebas detectan la vuelta atrás:**
  - con `os.replace` en lugar de `install_index`, fallan 10 de las 17;
  - con el respaldo por renombrado de la primera versión, fallan 2;
  - sin la comprobación previa de la publicación, falla 1.
- **Suites:**
  - `tests/core`, `tests/runtime`, `tests/regression`, fixtures MVP, NoteSchema, web estática y versionado, y `recovery_provider_guard`: **1893 pasan**, 42 omitidas, 2 xfail conocidas;
  - ruff limpio en los archivos tocados (los 3 avisos restantes ya estaban en `dev`).
- **Prueba ajustada:** el primer intento rompía `test_inventory_rejects_source_change_during_refresh`, porque el escritor reescribía la cabecera al pasar a WAL aunque la transacción se revirtiera. Se corrigió en el código: un índice nuevo nace en WAL. La prueba no se ha cambiado.

## Banco en la SD (fixture sintética, embedder local, sin proveedor)
- **Montaje:**
  - código de antes `73bb0c15` frente al de la rama;
  - bóveda sintética de 80 notas (DEV tiene 78 indexadas) y de 400;
  - 30 refrescos incrementales por ejecución (una nota cambia y se refrescan los dos índices), 3 reconstrucciones completas;
  - un lector `query_sql` cada 25 ms durante toda la ejecución;
  - carga opcional de E/S en la SD: 32 MiB con fsync en bucle.
- **Dónde está la evidencia:** `matrix/*.json` y `summary.txt` en el WD.
- **Cómo leer las cifras:** ms; refresco = suma de los dos índices, incluido el cierre de conexión; «no explicado» = pared menos la suma de fases.

| Caso | Refresco p50 / p90 / p95 / máx | commit p95 ctx / sem | No explicado p50 ctx / sem | Reconstrucción p50 ctx / sem | Lector p95 / máx, errores |
|---|---|---|---|---|---|
| 80 notas, antes (2 ej.) | 298–624 / 770–1352 / 1336–1808 / 1520–2793 | 520–842 / 613–747 | 13 / 7 | 776–903 / 505–570 | 2,9–4,3 / 735–1231, 0 |
| 80 notas, después (2 ej.) | **184 / 232–239 / 242–268 / 692–1257** | 34–35 / 0 | 13 / 7 | **216–220 / 198–218** | 1,8–3,7 / 39–44, 0 |
| 80 + carga SD, antes (2 ej.) | 6903–9450 / 10788–12058 / 11921–12086 / ~12600 | 5643–7143 / 5353–5976 | 18 / 7–9 | 10419–16501 / 8954–9613 | 0,7 / 4532–4634, **4–15** |
| 80 + carga SD, después (2 ej.) | **191–194 / 276–779 / 1229–1829 / 2434–3110** | 1022–1562 / 0–4 | 13 / 7 | 1512–4240 / 1817–3824 | 0,9–1,2 / 45–49, **0** |
| 400 notas, antes | 651 / 1594 / 2280 / 3037 | 1047 / 687 | 57 / 27 | 24499 / 24460 | 2,3 / 1930, 0 |
| 400 notas, después | **529 / 567 / 583 / 2636** | 27 / 6 | 57 / 28 | 24210 / 25390 | 2,6 / 129, 0 |
| 400 + carga SD, antes | 10162 / 13312 / 13357 / 13386 | 7382 / 6031 | 63 / 32 | 30123 / 35448 | 1,6 / 4954, **14** |
| 400 + carga SD, después | **544 / 2697 / 3318 / 3520** | 1329 / 0 | 58 / 28 | 29287 / 26440 | 2,3 / 2129, **0** |

**Lectura:**
- **Commit:** el commit síncrono deja de ser el cuello de botella; su p50 baja a ~0 en todos los casos.
- **Con la SD ocupada:** el refresco típico baja de 7–10 s a 0,2–0,5 s.
- **Cola de p95 que queda con carga:** 1–3 s, en el índice de contexto. Es el checkpoint automático, que sí sincroniza y cae en algún commit.
- **Errores del lector:** antes, el lector agotaba los 5 s de espera de SQLite («database is locked») mientras un commit en modo delete tenía el archivo bloqueado; después no hay errores.
- **Tiempo no explicado:** no cambia (13/7 ms con 80 notas, 57/28 ms con 400). Así que el cierre sin checkpoint no añade coste oculto; ese resto es trabajo de Python fuera de las fases (comparación de filas).
- **Reconstrucción completa:**
  - con 80 notas pasa de ~0,9 s a ~0,2 s;
  - con 400 notas sigue en ~25 s, porque la domina el cálculo de embeddings, que WAL no cambia.
- **Tamaños:**
  - el archivo principal es idéntico (2,0 MiB con 80 notas, 8,7 MiB con 400);
  - añade `-shm` de 32 KiB por índice;
  - el `-wal` queda en 0 tras una reconstrucción y puede crecer hasta unos 4 MiB entre checkpoints;
  - integridad `ok` y modo `wal` al final de todas las ejecuciones de después.

## Durabilidad y recuperación
- **Qué arriesga NORMAL:** ante un corte de luz puede perder los últimos commits del índice desde el último checkpoint. El archivo queda coherente pero antiguo.
- **Cómo se recupera:**
  - el arranque compara el inventario con la bóveda y reconstruye;
  - el incremental rechaza la deriva y el runtime reconstruye en esa respuesta.
- **Lo que no cambia:** ningún almacén durable ni la bóveda.
- **Cierre abrupto del proceso** (no del sistema): no pierde commits, que ya están en la caché de páginas del sistema operativo.
- **Lectores `mode=ro`:** funcionan sobre WAL con y sin `-shm` en un proceso nuevo (comprobado).

## Riesgos residuales
- **Índice ilegible:** la reconstrucción y el arranque fallan sin sustituirlo. Con el índice de contexto ya pasaba antes, porque su migración al construirlo lo rechazaba; con el semántico es nuevo. Mantenimiento:
  1. parar el runtime;
  2. borrar `context.sqlite3`, `semantic.sqlite3` y sus `-wal`, `-shm` y `-journal`;
  3. arrancar, y el índice se reconstruye desde Markdown.
- **`delete()` de los índices:** es solo de mantenimiento, con el runtime parado; el runtime no lo usa.
- **Creación por renombrado de un archivo ausente:** es segura porque el runtime abre los índices con `mode=ro` o `mode=rw`, que no crean una ruta que no existe. Un `sqlite3.connect(ruta)` sin URI sí la crearía; fuera del runtime, solo debe hacerse con el runtime parado.
- **Archivos en disco:** `-wal` y `-shm` quedan siempre junto a los índices. El backup restic es compatible: copia cada SQLite con la API de backup, que lee a través del WAL, excluye los sidecars vivos y la restauración borra los antiguos ([procedimiento](../infrastructure/backup.md)).
- **Lo que WAL no resuelve:** en DEV, la lectura de fuentes con caché fría (`context.snapshot` de 1,3 s el 21/12) y la preparación IA (29–40 s frente a 3–5 s de refresco en las escrituras del 21/12).

## Revisión del respaldo por renombrado (22/12)
Sondas sintéticas en la SD (`bin/probe_rename.py` y `bin/probe_race.py`, en el WD):
- **Cierre de un lector viejo tras el renombrado** (`mode=ro` y `mode=rw`, mismo proceso y otro): el `-wal` del archivo nuevo sobrevive y su contenido es íntegro. SQLite detecta que su archivo se ha movido y no hace checkpoint ni borra al cerrar.
- **Lector que abre el archivo viejo entre el borrado de los sidecars y el `os.replace`:** crea `-wal`/`-shm` con los nombres del vivo para el inodo viejo. Tras el renombrado, ese lector lee el inodo viejo con los marcos del WAL nuevo: ve páginas mezcladas. El archivo nuevo queda íntegro, pero la lectura es incoherente y no hay forma de excluirla desde fuera de SQLite: los bloqueos POSIX no se ven dentro del mismo proceso.
- **Decisión:** no renombrar nunca sobre un archivo existente; ajustar el tamaño de página en la temporal y aplazar lo demás, como se describe en «Cambios».

## Propuesta de rollout en DEV (requiere autorización)
1. **Antes de desplegar:**
   - comprobar el estado de DEV y el trabajo concurrente;
   - no hay backup restic reciente (Samsung «dirty» desde el 21/12), pero estos índices son derivados y no lo necesitan;
   - copiar aun así los dos índices a `runtime/rollback-index-wal-<fecha>/` con la API de backup de SQLite.
2. **Desplegar:**
   - integrar en `dev` por fast-forward y desplegar con `scripts/odyssey-dev deploy` según el procedimiento;
   - el primer refresco pasa cada índice a WAL. No hace falta migración, porque el arranque reutiliza los archivos en delete.
3. **Verificar sin escrituras:**
   - salud, versión y procedencia;
   - `PRAGMA journal_mode` en solo lectura tras la primera escritura real del usuario;
   - comparar las fases `commit`/`write` de `index_refresh` con las del 21/12 (commit ~72 % del refresco).

## Rollback
- **El paso de conversión es obligatorio:** el código anterior reconstruye renombrando, así que no debe trabajar sobre índices en WAL.
- **Pasos:**
  1. parar el runtime;
  2. en cada índice, `PRAGMA journal_mode=DELETE`, que hace checkpoint y retira el `-wal`; o bien borrar los dos índices con sus sidecars para que el arranque los reconstruya desde Markdown (unos 0,2–1 s con 80 notas, más la carga del modelo);
  3. desplegar el commit anterior, que hoy es 9f25a793.
