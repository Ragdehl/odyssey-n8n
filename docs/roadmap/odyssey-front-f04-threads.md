# F04 — transporte y persistencia de hilos

Fecha: 2026-12-05

## Resultado

CERRADA/VERIFICADA en el contrato de transporte y persistencia. Cada envío nuevo crea un `conversation_id` independiente; el `request_id` identifica la entrega idempotente y `unit_id` continúa identificando unidades internas. Las aclaraciones y respuestas siguen asociadas al hilo capturado por la petición. El contexto reciente se lee exclusivamente desde el almacén del actor y el hilo correspondiente. La UI puede iniciar otro envío mientras uno espera; la cola del vault conserva el FIFO serial existente.

La tienda local conserva `main` y su migración, y guarda otros hilos en directorios separados bajo la raíz del actor. El servidor expone crear/listar/cargar/paginar/añadir turno con la identidad autenticada existente. El workflow n8n valida y propaga el ID validado para producto y conversación. La paginación antigua descarta resultados si el usuario cambia de hilo durante la petición.

## Límites conservados

No se añadió orquestador ni paralelismo de escrituras: las operaciones siguen serializadas por vault. El runtime actual mantiene `clarification_continuation_enabled = false`; F04 no lo habilita por sí sola ni cambia responsabilidades semánticas. La UI conserva resultados y aclaraciones de cada entrega; la continuación de una aclaración hacia nueva ejecución Core requiere el contrato/capacidad runtime existente y se verificará en F11. La concurrencia visual no afirma independencia semántica entre operaciones.

## Verificación focal observada

- `node tests/odyssey_web_app.test.mjs`: 8 passed.
- `node tests/odyssey_web_client.test.mjs`: 32 passed.
- `node tests/odyssey_web_calendar.test.mjs`: 7 passed.
- `node tests/odyssey_web_notes.test.mjs`: 14 passed.
- `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/core/test_conversations.py tests/core/test_local_conversations.py tests/runtime/test_runtime_process_safety.py tests/runtime/test_queued_runtime.py tests/test_odyssey_web_static.py`: 95 passed.
- El primer intento de `tests/runtime/test_runtime_boundary.py` en sandbox dio `PermissionError` al abrir sockets loopback; con aprobación nativa de ejecución local: 45 passed en 14.85 s. El error inicial era permiso del sandbox, no regresión de runtime.
- `tests/test_odyssey_web_static.py`: 10 passed después de actualizar expectativas estáticas obsoletas de hilo único/reintento. Los tipos `task` y `event` disponen ahora de SVG propio.

## Cambios de soporte incluidos

El inventario de despliegue registra `GET /api/icons.js`. La verificación previa descubrió esa ruta ausente y se corrigió antes de cerrar F02. El test estático anterior también nombraba un constructor de retry y tipos del schema histórico; se actualizó para comprobar los controles actuales de recuperación por entrega y el schema activo.

## Pendiente

La certificación física navegador+n8n+runtime/Core+Markdown/índice+recarga pertenece a F11. No se afirma todavía E2E ni despliegue DEV. La reanudación tras reinicio y la recuperación visual completa se incluirán en integración F11; esta etapa confirma persistencia local de hilos mediante pruebas unitarias/integración focales, no un reinicio de servicio físico.
