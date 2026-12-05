# F06 — observabilidad

Fecha: 2026-12-05

## Estado: PARCIAL, no se cuenta como etapa cerrada

Se implementó un inspector visual con grafo anidado por las relaciones reales `etapa → llamadas proveedor`, preservando intentos repetidos y offsets cuando existen. Expone duración de navegador/runtime, suma de duración de llamadas (indicada como suma que puede solaparse), estado, modelo, esfuerzo, IDs de request/response, tokens, bytes de entradas autorizadas, longitud de salida, intentos, errores y snapshots de cambios. El coste por etapa solo se muestra si viene informado por runtime. Sin dato, muestra “No disponible”. No calcula coste usando una tarifa no verificada.

La lista muestra estados y resultados persistidos. El anillo del Feed solo se completa si el resultado almacenado dice `completed`; no hay temporizador ficticio ni porcentaje para etapas cuyo denominador/progreso no existe. No se crean agregados duplicados: coste y llamadas se presentan según el detalle asociado al request/hilo.

## Límites pendientes que impiden cerrar F06

- El contrato runtime/n8n/frontend no persiste el payload IA de entrada ni la respuesta raw; solo tamaños, uso, metadatos diagnósticos acotados y la respuesta pública. No se añadieron datos crudos de prompts/contexto que pudieran incluir conocimiento del usuario.
- No se dispone de una fuente de tarifas fechada verificable para recalcular y agregar costes por llamada/IA/unidad/petición/hilo. Se muestra únicamente el estimado del runtime si lo aporta; de lo contrario, desconocido.
- No hay evidencia persistida para calcular tiempos de espera en cola por trabajo. Se separan las duraciones de navegador/runtime/proveedor solo donde los datos existentes las distinguen.
- El despliegue y la recarga/reconexión de inspector siguen pendientes de F11.

## Verificación focal observada

- `node tests/odyssey_web_app.test.mjs`: 10 passed; incluye llamadas repetidas en el grafo y su etapa registrada.
- `node tests/odyssey_web_client.test.mjs`: 32 passed; valida coste por etapa, response ID y tamaños de entrada.
- `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/core/test_conversations.py tests/core/test_local_conversations.py tests/runtime/test_delivery_results.py tests/test_odyssey_web_static.py`: 52 passed.
- `node --check workflows/odyssey-online.ts` y `node --check odyssey_web/app.js`: PASS.

Se amplió el contrato seguro de datos operativos persistidos para `estimated_cost_usd` por etapa y `response_id`, ambos sometidos a validación de tipo/tamaño. No se añadió acceso a contenido oculto ni razonamiento interno.
