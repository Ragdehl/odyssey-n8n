# Rendimiento de escrituras DEV y diagnóstico del refresco (21/12/2026)

Medición sin cambio de comportamiento. Fuentes: métricas operativas de 11 escrituras DEV del agente único (solo etapas, duraciones y tokens; sin contenido) y un banco local con la fixture sintética MVP (76 notas, también convertida al NoteSchema de producto), código `1c00f57d`, embedder local, sin proveedor. Artefactos y scripts: archivo WD `Odyssey-archive-20261221/perf-20261221/`.

## Resultados
| Tramo (escrituras, n=11) | p50 | p95 |
|---|---|---|
| Preparación del agente (`planner.preparation`) | 34,9 s | 60,8 s |
| · proveedor | 96 % | — |
| · rondas | 4 | 8 |
| · herramientas Core entre rondas | 0,96 s | 2,5 s |
| `index_refresh` | 7,7 s | 13,6 s |
| Escritura + Git | 0,5 s | ~1,9 s |

- La ronda que entrega el plan dura 10–29 s y concentra 3–9 k tokens de razonamiento; la entrada (~24 k tokens por ronda) está en caché en un 92 %.
- Refresco incremental de una nota en la bóveda sintética: 0,13–0,16 s, tanto en el núcleo como en el runtime compuesto y con ambos esquemas (snapshot 9 ms, relaciones 3 ms, integridad 2×8 ms, embed 45–85 ms). Con la memoria del proceso enviada a zram (como el servicio DEV, que tenía 440 MB en swap): unos 0,3 s, es decir ×2.
- En DEV, 7,7 s (×50) con dimensiones de índice comparables (78 notas y 118 evidencias, frente a 76 y 189). No depende del tiempo de inactividad y ha crecido de 2–5 s a 7–16 s en diciembre. La proporción context/semantic es igual a la del banco: la ralentización es uniforme y viene del entorno del servicio, sin causa identificada.
- UI/red: no medible con las métricas actuales (`total_duration_ms` nulo en las respuestas encoladas).

## Instrumentación propuesta (rama `perf/refresh-diagnostics-20261221`, no desplegada)
Añade una decisión de métricas `index_refresh/resources` (canal existente de `OperationalDecision`; spans y resultado sin cambios). Para cada índice y fase: CPU del hilo (ms) y fallos de página mayores. Para cada índice: además, fallos menores e hilos vivos del proceso. Para el proceso: RSS y swap antes y después. Comparando CPU con tiempo real se separa la espera (planificación, GIL, swap, E/S) del cálculo. Sobrecoste medido: mediana de 163,6 ms frente a 162,7 ms (ruido).

## Fases de transacción SQLite (rama `perf/sqlite-commit-20261221`, no desplegada)
Las dos indexaciones comparten una transacción; ahora se miden `lock` (BEGIN IMMEDIATE), `write`, `verify` (comprobación de fuente) y `commit` (el mismo commit que antes hacía el gestor de contexto). En el banco sintético las fases cubren todo salvo unos 12 ms.

Primeras métricas reales de DEV (3 escrituras, 21/12): refresco de 5–8 s con CPU del hilo de 0,13–0,26 s, fases previas de 0,13–0,35 s, swap estable y 0–6 fallos mayores. Es espera fuera de las fases medidas entonces.

Banco (fixture sintética, esquema de producto, 6 refrescos por celda, mediana sin el primero):
| Almacenamiento / modo | context: tiempo real / commit | semantic: tiempo real / commit |
|---|---|---|
| tmpfs, delete+FULL (actual) | 133 / 0 ms | 33 / 0 ms |
| SD, delete+FULL (actual) | 406 / 272 ms | 224 / 190 ms |
| SD, delete+NORMAL | 194 / 50 ms | 65 / 31 ms |
| SD, WAL+FULL | 165 / 22 ms | 395 / 344 ms (variable) |
| SD, WAL+NORMAL | 130 / 0 ms | 34 / 0 ms |
| WD (USB HDD, exFAT), delete+FULL | 136 / 6 ms | 45 / 11 ms |

- E/S de fondo con fsync o dos lectores concurrentes de escaneo completo no producen esperas de segundos ni esperas de bloqueo (`lock` = 0).
- CPU nativa: la CPU del proceso (incluidos los hilos de ONNX) es unas 3 veces la del hilo durante `embed`, pero cabe dentro de la fase y no explica la espera.
- Durabilidad de WAL+NORMAL en una copia: tras un cierre abrupto del proceso, `integrity_check` sale ok y el refresco sigue. Ante un último commit perdido (modelo de corte de luz), Core lo detecta como deriva de fuente y el runtime ya reconstruye; el coste es una reconstrucción completa en esa respuesta.

Confirmado: en la SD, el commit síncrono cuesta 0,2–0,6 s por índice, y WAL+NORMAL lo elimina en el banco. Hipótesis: que los 2–3 s por índice de DEV sean ese commit agravado por la contención de la SD. Lo confirmarán las fases `lock`/`write`/`verify`/`commit` en escrituras reales, si se despliega esta rama.

## Confirmación con escrituras reales (83b145ca, 21/12 21:57 y 22:11)
Solo métricas (fases, CPU y fallos de página), sin textos. Archivo: `dev-commit-phases-20261221-2157-2211.json` en el WD.

| | 21:57 | 22:11 |
|---|---|---|
| `index_refresh` | 5389 ms | 3078 ms |
| context.commit / semantic.commit | 1962 / 1951 ms | 1589 / 619 ms |
| **commit sobre el total del refresco** | **72,6 %** | **71,7 %** |
| semantic.write | 7 ms | 691 ms (CPU 7 ms) |
| commit + write | 73 % | **94 %** |
| context.snapshot | 1298 ms (CPU 23 ms) | 10 ms |
| lock (ambos índices) | 0,06 ms | 0,17 ms |
| CPU del hilo en todo el refresco | unos 190 ms (3,5 %) | unos 130 ms (4,3 %) |
| fallos mayores / swap | 1 / estable (2 MB) | 0 / estable |
| peso del refresco en la escritura | 14,7 % (preparación IA 29,5 s) | 7,0 % (preparación IA 40,3 s) |

**Confirmado:**
- La espera del refresco está en el **commit síncrono de SQLite**, más de un 70 % en las dos escrituras.
- En la segunda escritura además hay 0,7 s de `write` sin CPU: probablemente una escritura de páginas que se bloquea en la SD.
- No hay espera de bloqueo (`lock` ≈ 0), ni CPU ni presión de memoria.

**Fuera de SQLite:** los 1,3 s de `context.snapshot` de la primera escritura son lectura de las fuentes, con 23 ms de CPU. Es espera de E/S, probablemente con la caché de páginas fría tras casi una hora sin actividad. WAL no lo cambia.

**Esperable con WAL+NORMAL (hipótesis apoyada por el banco):** el commit pasa a ~0 y probablemente desaparece el `write` bloqueado. El refresco bajaría de 3–5 s a 0,2–1,5 s según la caché. No se aplica hasta arreglar la reconstrucción (ver [propuesta](dev-index-safe-rebuild-20261221.md)).
