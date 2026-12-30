# Reconstrucción segura de los índices antes de WAL+NORMAL (propuesta, 21/12/2026)

Estado: **propuesta; sin cambios de código ni de configuración**. No se ha aplicado ningún pragma en DEV ni en PROD.

Actualización 22/12: implementada (alternativa 1) en `perf/index-wal-20261222`, sin desplegar. Resultados, pruebas y rollout en [dev-index-wal-20261222.md](dev-index-wal-20261222.md).

## Problema (confirmado en sintético)
- Las reconstrucciones completas de `context.sqlite3` y `semantic.sqlite3` crean una base temporal y la colocan con `os.replace(temporary, self.path)` (`odyssey_core/context.py:1107`, `odyssey_core/semantic.py:660`).
- En el modo actual (delete) eso es seguro. Con WAL, el `-wal`/`-shm` del archivo anterior puede seguir existiendo si otra conexión (por ejemplo un lector `mode=ro`) lo mantiene abierto.
- Prueba sintética con SQLite 3.46.1: tras el reemplazo, las conexiones nuevas **reaplican los marcos del WAL antiguo sobre el archivo nuevo**. Se leen filas viejas (`[1,2]` en vez de `[99]`) y `quick_check` responde `ok`. Es un error silencioso que la comprobación de arranque no detecta.

## Alternativas
1. **Copiar con la API de backup de SQLite sobre el archivo vivo (recomendada).**
   - Se construye la base temporal como hoy y, en lugar de renombrarla, `temporal.backup(viva)` copia sus páginas dentro de una transacción de escritura del archivo vivo. Después se borra la temporal.
   - El archivo, su `-wal` y su `-shm` siguen siendo los mismos, así que no hay WAL huérfano.
   - Los lectores abiertos conservan su snapshot hasta terminar su transacción; los nuevos ven el contenido nuevo.
   - **Comprobado en sintético:** con un lector `mode=ro` con transacción abierta durante la copia, ese lector sigue viendo los datos antiguos, al cerrar ve los nuevos y un lector nuevo ve los nuevos, con `journal_mode=wal` y `quick_check ok`.
   - **Condiciones:**
     - la temporal y la viva deben tener el mismo tamaño de página (en WAL no se puede cambiar) y se comprueba antes de copiar;
     - si el archivo vivo no existe o está dañado, se usa el renombrado actual con el modo delete y WAL se activa después;
     - la copia se hace bajo el `_execute_lock` actual.
2. **Checkpoint, borrar `-wal`/`-shm` y renombrar.** Exige que no haya ninguna otra conexión abierta, y hoy los lectores no están bajo el bloqueo: hay carrera. Descartada.
3. **Archivos versionados con un puntero** (`index-<gen>.sqlite3`). Robusta, pero cambia cómo se localizan los índices y la comprobación de arranque: más cambio del necesario.

## Configuración propuesta (después del arreglo)
- **Solo para los índices derivados:** `journal_mode=WAL`, persistente en el archivo y fijado tras crear o copiar; `synchronous=NORMAL` en cada conexión de escritura (en `_refresh_index_rows` y en la reconstrucción).
- **Fuera de alcance:** la cola y los recordatorios ya usan WAL, no son derivados y no se tocan.
- **Lectores:** siguen con `mode=ro` (comprobado: funcionan sobre WAL).

## Durabilidad y recuperación
- **Cierre abrupto (`kill -9`):** comprobado en una copia, `integrity_check ok` y el siguiente refresco sigue.
- **Corte de luz:** puede perder el último commit del índice. Markdown es la fuente; la siguiente comprobación detecta la deriva y reconstruye (comprobado en una copia).
- **Índice dañado al arrancar:** `quick_check`, el digest de contenido y la reconstrucción completa ya existen (`index_startup.py`).

## Pruebas previstas (rama aparte, solo con autorización)
1. **Regresión del peligro:** WAL vivo con un `-wal` retenido por otra conexión, reconstrucción y lectura: debe leerse el contenido nuevo. Hoy falla con `os.replace` y pasa con backup.
2. **Lector concurrente durante la reconstrucción:** su snapshot se mantiene y después ve el contenido nuevo.
3. **Tamaño de página distinto o archivo vivo ausente o dañado:** se usa el camino de respaldo.
4. **`kill -9` durante la copia:** el siguiente arranque reconstruye o reutiliza de forma coherente.
5. **Banco SD:** el refresco incremental con WAL+NORMAL frente al actual, y el tiempo de la copia en una reconstrucción completa.
6. **Despliegue en DEV con autorización concreta:** comparar las fases `commit`/`write` en escrituras reales; rollback = código anterior + `PRAGMA journal_mode=DELETE` sobre los índices, o borrarlos y dejar que se reconstruyan.
