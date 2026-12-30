# DEV: latencia del agente, confirmaciones, trazas y progreso (18/12/2026)

**Alcance:** solo diagnóstico, sin cambios. Datos: las dos últimas peticiones reales del usuario en DEV (15:03 y 15:26, ambas WRITE con el agente único). Solo se leyeron métricas (duraciones, tokens, nombres de herramienta, conteos); los textos se compararon por igualdad sin mostrarlos, y el único error se muestra con los valores redactados.

## Latencia real

| | Petición A (15:03) | Petición B (15:26) |
|---|---|---|
| Espera en cola | 0,9 s | 0,4 s |
| **Preparación del agente** (`planner.preparation`) | **50,4 s** | **29,1 s** |
| Rondas de modelo / `submit_plan` | 7 / 2 | 4 / 1 |
| Media por ronda | 7,0 s | 7,3 s |
| Escritura Core + Git | 0,37 s | 0,23 s |
| **Refresco de índices**, síncrono antes de responder | **6,8 s** | **9,6 s** |
| **Total aproximado** | **≈ 58 s** | **≈ 39 s** |
| Tokens de entrada (cacheados) / de salida | 192 k (≈ 172 k) / 5,9 k | 84 k (≈ 80 k) / 2,3 k |

**Lectura:**
- **El coste lo marca el número de rondas de modelo,** a unos 7 s cada una con `gpt-6-luna` y razonamiento `medium`. La caché de prompt funciona (casi toda la entrada cacheada desde la ronda 2), así que el contexto creciente (19 k → 34 k) no es lo que domina.
- **A gastó 2 rondas extra (≈ 14 s)** porque Core rechazó su primer `submit_plan` por un error técnico: `"<ref>: member '…' does not exist"`. El agente citó como miembro de grupo un identificador que no es un `notes.id`; volvió a consultar y reenvió.
- **El refresco de índices** de 1 nota afectada cuesta 7–10 s y ocurre antes de entregar la respuesta: entre el 17 % y el 24 % del total.
- **Ni n8n ni el edge pesan aquí:** sus ~100–200 ms por llamada ya desaparecieron con el corte.

## Confirmación específica

En A y en B, la confirmación del agente (`write_confirmations`, una por unidad) es **idéntica** al mensaje entregado, y el turno del asistente guardado en la conversación tiene ese mismo texto, con `request_detail` y `note_result_snapshot`. En estas dos peticiones **no se perdió**.

A planificó 1 unidad que Core distribuyó en 6 registros (grupo de hijos); la confirmación única cubre la unidad, como dice el contrato. Si el usuario vio un texto genérico, fue en otra petición o en otro punto de presentación (por ejemplo, la recarga desde el progreso de una petición sin turno duradero). Para diagnosticarlo hace falta la hora o el hilo concretos.

## Trazas de intervenciones

- La traza diagnóstica sí guarda, por petición, rondas, `submits`, uso por ronda y la secuencia de herramientas (`execute_sql`, `search_semantic`, `read_notes`, `submit_plan`).
- **Pero `operational.stages` no lleva `provider_calls`** del agente único: `usage` y `model` quedan a `null` en `planner.preparation`, y `total_duration_ms` es `null` en la respuesta.
- El recorrido de la interfaz (`renderJourneyFlow`) se construye solo a partir de `provider_calls`. Por eso, con el agente único, **la interfaz no muestra ninguna intervención**; antes mostraba Hermes, Atlas y demás.
- Tampoco hay duración por ronda ni por herramienta, así que no se puede separar el tiempo de modelo del de las herramientas.

## Progreso en el frontend

- Durante los 30–50 s de preparación, el progreso solo puede mostrar «Preparación de la solicitud en curso».
- El agente no publica eventos intermedios (ronda n, herramienta en uso) en el progreso duradero que consulta el navegador.

## Prioridades propuestas para la siguiente etapa

Todas sin validadores nuevos y sin cambiar la semántica.

1. **Observabilidad del agente único (P0, sin riesgo semántico):**
   - emitir cada ronda como `provider_call` (modelo, duración, tokens y cacheados, herramientas llamadas) dentro de `planner.preparation`;
   - registrar la duración por ronda y por herramienta;
   - rellenar `total_duration_ms`.

   Arregla a la vez las trazas de la interfaz y permite medir.
2. **Progreso en vivo:** publicar como progreso duradero cada ronda o herramienta del agente («buscando», «leyendo notas», «preparando el plan»), reutilizando el polling existente.
3. **Refresco de índices fuera del camino de respuesta:** medir primero qué cuesta 7–10 s para una nota (¿embeddings?). Diferirlo tras la entrega es una decisión de arquitectura (consistencia para la lectura siguiente) y requiere aprobación.
4. **Menos rondas, con la batería real y aprobación:**
   - evitar el reenvío por identificadores inexistentes, por ejemplo con IDs retenidos al estilo `select_sql_members` de Atlas;
   - contexto inicial que ahorre rondas exploratorias;
   - evaluar el razonamiento `low` frente a `medium`.

   Cambian el prompt o las herramientas, así que necesitan la batería de casos antes de aplicarse.
5. **Confirmación:** reproducir con la petición concreta que indique el usuario.
6. **Operación:**
   - desactivar la regla de transformación CSP de DEV;
   - observar DEV unos días y después retirar n8n del despliegue DEV (contenedor, render, regla y vista previa `/api-edge/`);
   - decidir PROD aparte;
   - limpieza profunda y retirada de la cadena antigua.

## Seguimiento (18/12/2026, tarde): trazas, progreso e indexación

Rama `feat/single-agent-traces-20261218` (sobre `proto/runtime-edge-20261218`). **No desplegada.** No cambian el prompt, los mensajes al modelo ni las decisiones.

### Trazas del agente único (`cba28d77`)

- **Por ronda de modelo,** el planificador recibe del agente:
  - inicio y fin;
  - duración total y la parte del modelo;
  - uso con tokens cacheados (`normalize_provider_usage`);
  - `response_id`;
  - herramientas usadas, con su duración y si fallaron;
  - la `explanation` del plan cuando hubo `submit_plan`.

  No se registran los argumentos ni las salidas de las herramientas.
- **Mismos dos canales que las etapas especialistas:**
  - **Recibo operativo:** un `ProviderCallEvidence` llamado `single_agent.prepare|dependency|repair`, con `ordinal` = ronda y subpasos `provider.response` y `tool.*`. Así `planner.preparation` y las unidades vuelven a tener `provider_calls`, `usage` y `model`.
  - **Rastro incremental** (solo en observabilidad `deep` de DEV): primero se escribe un registro `started` y luego `completed`, bajo el mismo lock y con la misma persistencia.
- **Robustez:** un fallo del registro nunca altera el bucle del agente, y hay un test que lo comprueba. Las continuaciones (`dependency`, `repair`) se atribuyen al planificador de la unidad que las ejecuta.
- **Pendiente:** `total_duration_ms` sigue en `null` en las respuestas encoladas. Es una decisión explícita del código («no fabricated parent elapsed time across restart»). Cambiarla es otra decisión.

### Progreso real en el frontend (`cba28d77`)

- **Secuencia de `product_progress`:** ahora avanza con cada paso observado (`started` → `completed`). Antes no cambiaba durante la preparación, y el cliente descartaba esas instantáneas.
- **El viaje** muestra al agente como una tarjeta «Agente Odyssey» en es, ca, fr y en. Lleva una línea por ronda («Ronda 2 · búsqueda semántica, lectura de notas»), el estado en curso o completado y la explicación del plan.

### Indexación: medición antes de proponer cambios

**Montaje:** datos sintéticos (copia de la bóveda sintética de 76 notas, esquema de test) con el código desplegado (`3e374853`) y el mismo motor de embeddings local (FastEmbed `paraphrase-multilingual-MiniLM-L12-v2`).

| Caso | Contexto | Semántico |
|---|---|---|
| Cambio sin enlaces en 1 nota (incremental) | 70–150 ms, 1 texto | 50–100 ms, 1 texto |
| Hecho con enlaces a 4 notas (incremental) | 270–420 ms, 5 textos | 260–390 ms, 5 textos |
| Cambio en otra nota no declarada → `source_drift` → **reconstrucción completa** | 6 ms + 16,9 s | 5 ms + 17,0 s |
| Reconstrucción completa (257 textos) | 17,0–17,8 s | 17,3–18,9 s |
| Carga del modelo de embeddings | 4,7 s, una vez por proceso | |

- **Coste por texto:** unos 66 ms por texto e índice en la reconstrucción completa.
- **Tamaño de DEV:** solo conteos de los índices. Hay 51 notas indexadas y 65 evidencias entrantes, es decir, unos 116 textos por índice. Una reconstrucción completa costaría unos 7,7 s por índice.
- **Lo observado en DEV:** `index_refresh` tardó 6,8 y 9,6 s. En la última escritura, el archivo del índice semántico se escribió unos 8 s después que el de contexto (`mtime` 15:26:08 frente a 15:26:00). Así que el coste lo pone sobre todo el índice semántico.
- **Conclusión provisional:** el camino incremental cuesta menos de 1 s para una escritura típica. Los 7–10 s de DEV indican que se están recalculando casi todos los textos de un índice.

  Hay dos explicaciones compatibles:
  - el respaldo de reconstrucción completa por `source_drift` u otro rechazo;
  - un refresco incremental que recalcula casi todo porque cambian los textos derivados de muchas notas.

  Sin datos de DEV no se pueden distinguir. Ver el instrumento de abajo.
- **Instrumento (`5a259e86`):** `index_refresh` publica subpasos con tiempo:
  - `context.incremental` y `semantic.incremental`;
  - y, si hubo respaldo, `context.rebuild` y `semantic.rebuild`;
  - un código fijo de motivo (`SemanticIndexError:source_drift`, `content_integrity`, `metadata`, `invalid_note`…).

  Nunca se registran rutas ni mensajes. La primera escritura real tras desplegarlo dirá cuál de las dos es.
- **Propuestas, para después de la medición y pendientes de aprobación:**
  1. Si es `source_drift`, averiguar qué nota cambia sin declararse en `affected_stable_note_ids` y declararla en Core. Es lo más barato y mantiene el incremental.
  2. Si el incremental recalcula mucho, revisar qué parte del texto derivado cambia en notas ajenas a la escritura.
  3. Solo como decisión de arquitectura: sacar el refresco de la ruta de respuesta, con la garantía actual de «índice al día antes de la siguiente búsqueda» mantenida por la cola.

## Seguimiento (18/12/2026, noche): petición real de las 18:21 y correcciones del hilo

### Petición real de las 18:21:42 (DEV, seq 43, solo métricas)

| Tramo | Duración | Detalle |
|---|---|---|
| Preparación (agente único) | 26,0 s | 3 rondas, unos 8,7 s por ronda; 1 envío de plan aceptado |
| `action.write` | 0,28 s | 2 unidades materializadas |
| Git | 0,07 s | |
| `index_refresh` | 4,4 s | Contexto escrito a las 18:22:09; semántico a las 18:22:12 |
| **Total** | **unos 31 s** | |

- **Rondas:** ronda 0 `execute_sql`, `search_semantic` y `read_notes`; ronda 1 `read_notes`; ronda 2 `submit_plan`.
- **Tokens de entrada por ronda:** 19,3k, 23,1k y 24,2k (66,6k en total, de los que 42,4k cacheados).
- **Tokens de salida:** 1,7k, de los que 870 de razonamiento.
- **Lectura:** la latencia la pone el modelo (unos 26 de 31 s). La escritura y Git son despreciables. El índice suma unos 4 s.
- **Pendiente:** la causa de ese tiempo de índice en DEV. Esta petición es anterior al despliegue de `6002b0f8`, así que no trae los subpasos de `index_refresh`.

### Bug 1: la tarjeta de una nota del hilo abría el listado de Hades

- **Causa:** carrera entre los dos oyentes de `odyssey:open-note`.
  1. El oyente de `notes.js` empieza a abrir el detalle.
  2. El de `app.js` cambia a la superficie de notas y llama a `refreshIfStale()`.
  3. Esa llamada refresca la lista y ejecuta `showList()`, que incrementa `detailRequestVersion` y descarta el detalle en curso.
- **Corrección (`f101d9a4`):** `notes.js` recuerda la apertura en curso (`pendingOpenVersion`), y `refreshIfStale()` no muestra la lista mientras esa apertura siga vigente. No cambia ninguna otra ruta.

### Bug 2: los cambios de propiedades no aparecían en el snapshot histórico del hilo

- **Core (`f101d9a4`):** compara el Markdown anterior y el persistido de cada unidad. Solo usa propiedades declaradas en el NoteSchema, de modo que los cambios mostrados son los que Core confirma.
  - Clasifica cada cambio como `added`, `modified` o `removed`.
  - En una nota creada, el valor anterior es `null`.
  - Si la nota previa no se puede leer, no se informa ningún cambio. Así no se inventan valores antiguos.
- **Snapshot:** la versión 3 añade `property_changes` opcional por nota. Al fusionar unidades:
  - se toma el primer valor anterior y el último valor nuevo;
  - los cambios que se anulan se descartan;
  - no se duplican facts ni localizadores.
- **Validador del navegador (`85643d84`):**
  - El E2E mostró que `client.js` rechazaba entera la respuesta con la clave nueva («invalid Notes result set»). Su validador era cerrado y no la conocía.
  - Ahora la acepta con el mismo contrato que el servidor y rechaza las contradictorias.

### E2E sintético (sin llamadas live; ni DEV ni PROD)

**Montaje**
- Runtime real de la rama, sobre una copia de la bóveda sintética MVP, con el NoteSchema de test.
- Proveedor: un servidor local falso de la Responses API que devuelve un `submit_plan` guionizado. Hubo 1 llamada por petición.
- Edge en loopback.
- Chromium (`chromium-headless-shell`), que interactúa con la interfaz real.
- Por falta de RAM con el runtime y Chromium a la vez, las respuestas internas reales del runtime se grabaron a través de un proxy. Después se reprodujeron para Chromium con el runtime parado.

**Resultados**

| Escenario | Resultado |
|---|---|
| Cambios de propiedades, sobre la respuesta real y el hilo recargado | Cubiertos todos los casos:<br>• de null a fecha (`added`);<br>• modificaciones;<br>• fecha eliminada (`removed`, 2026-12-19 → sin valor);<br>• profesión eliminada y luego añadida.<br>Los valores anteriores coinciden con el Markdown previo de la bóveda.<br>Un fact por unidad (diff de Git), sin duplicados. |
| Tarjeta en el navegador | «estado: firmado → revisado», «fecha firma: sin valor → 2026-12-20» y «profesion: ebanista → sin valor», con un único fact por nota |
| Clic en la tarjeta «Informe 1» | Se abre su detalle; la lista queda oculta |
| Con el `notes.js` anterior | Se reproduce el bug: queda el listado y no el detalle |
| Seguridad y errores | 0 violaciones de CSP y 0 errores de página |
| `client.js` anterior | Rechaza la respuesta real; el corregido la acepta |
| Refresco de índices (bóveda sintética) | Solo incremental:<br>• contexto entre 0,6 y 2,3 s;<br>• semántico entre 1,1 y 1,4 s;<br>• sin reconstrucción. |

**Tests de la rama**
- Core y runtime: 1632 pasan (39 skipped, 2 xfailed).
- JS:
  - client 54/54 y app 55/55;
  - paridad edge y presentación OK;
  - el resto de la suite JS de `f101d9a4` en verde.
