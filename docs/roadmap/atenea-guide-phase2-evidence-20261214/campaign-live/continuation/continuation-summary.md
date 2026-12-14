# Continuación de campaña fase 2 — 14/12/2026

Runner aprobado: `experiments/semantic_reference_lab/real_planner_live.py --backend`, vía launcher Cleanroom ya existente; composición real en proceso, fixture/vault/NoteSchema sintéticos. Salidas completas por caso están en los directorios hermanos y cada `evidence.json` incluye respuesta, TRACS, estado y artefactos físicos. No se accedió a DEV/PROD ni a datos personales.

| Caso | Llamadas modelo | Tokens entrada + salida | Resultado observado |
|---|---:|---:|---|
| P2_WRITE | 12 | 42.995 | Escritura completada en `people/alex-test.md`: fact “Alex prefiere el té de menta.”; reload/replay sin una segunda mutación. |
| P2_MIXED (READ+SUPPORT) | 10 | 37.230 | READ no encuentra documentos del fixture; Atenea explica el límite de evidencia y pide aclaración para confirmar el control específico de enlaces entrantes. Sin cambios físicos. Antes del fix Core, el handoff SUPPORT dejó `pending_work.error=unsupported planned action`, aunque READ y respuesta Guide se completaron. |
| P2_WRITE_SUPPORT | 10 | 28.509 | Se guarda el fact anterior en la nota sintética de Alex y se entrega respuesta de soporte. `pending_work.required=false`, sin error. |
| **Total continuación** | **32** | **108.734** | Coste no informado por la traza, no estimado. |

Cada caso incluyó preparación Orfeo/Kronos/Luna; los casos mixtos incluyeron Atenea. WRITE usó Atlas Recovery tres veces, Circe tres veces, Vesta, Polaris y Nova. WRITE+SUPPORT usó Atlas Recovery tres veces, Vesta, Polaris, Nova y Atenea. La cuenta total estuvo dentro del margen autorizado de unas 40 llamadas adicionales; no se iniciaron más casos. P2_MIXED no se repitió después de corregir Core para el handoff Guide: la prueba unitaria focal pasó y el caso WRITE+SUPPORT posterior observó el estado corregido. El caso READ+SUPPORT conserva el resultado pre-fix en su evidencia.

### Presentación y persistencia

Las respuestas observadas incluyen el efecto de escritura y el texto de Atenea en un mismo resultado agregado. En el caso WRITE+SUPPORT, el `message` compuesto contiene la confirmación de escritura y la respuesta a la pregunta; el renderer admite `presentations` ordenadas cuando el servidor las proporciona, pero el runner del proveedor no recorre UI/n8n para este caso y no prueba ese transporte ni las burbujas por separado. La respuesta compuesta se persiste por la ruta de conversación existente. Las pruebas offline enfocadas cubren presentaciones, autoría/feedback, reload y aislamiento; la campaña live no certifica el trayecto visual completo.

### Elipsis con contexto durable

No se ejecutó otra llamada. El caso histórico `P2_ELLIPTICAL` sin contexto (2 llamadas, 2.347 tokens) pidió aclaración. El runner existente crea un directorio/actor/estado nuevo por caso, llama `execute_product` sin presembrar un thread durable y no tiene argumento para cargar conversación previa. Crear un harness o alterar el runner para simular continuidad contravendría el alcance autorizado. Por ello, la continuación elíptica con contexto durable queda pendiente de una vía ya aprobada que permita sembrar un thread al runner existente; no se presenta la aclaración sin contexto como prueba de continuidad.

Chromium local está disponible (`chromium-headless-shell` 156.0.8078.108). El screenshot preexistente `mobile-welcome.png` representa bienvenida sintética de usuario nuevo; no demuestra el estado feed/no-autoapertura de una cuenta existente. No se creó evidencia visual nueva para ese caso porque las pruebas actuales no ejecutan el workflow UI/n8n con la cuenta-fixture server-side. No hay certificación E2E completa.
