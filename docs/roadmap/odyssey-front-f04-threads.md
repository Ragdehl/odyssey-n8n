# F04 — transporte y persistencia de hilos

Fecha: 2026-12-05

## Resultado

ABIERTA tras auditoría independiente de durabilidad y cobertura. Cada envío nuevo crea un `conversation_id` independiente; el `request_id` identifica la entrega idempotente y `unit_id` continúa identificando unidades internas. Las aclaraciones y respuestas se asocian al hilo capturado por la petición. El contexto reciente se lee desde el almacén del actor y el hilo correspondiente. La UI puede iniciar otro envío mientras uno espera; la cola del vault conserva el FIFO serial existente.

La tienda local conserva `main` y su migración, y guarda otros hilos en directorios separados bajo la raíz del actor. El servidor expone crear/listar/cargar/paginar/añadir turno con la identidad autenticada existente. El workflow n8n valida y propaga el ID validado para producto y conversación. La paginación antigua descarta resultados si el usuario cambia de hilo durante la petición. La recuperación de app remount tiene prueba UI de contrato; su lectura integrada desde historia persistida se mantiene para F11.

## Límites conservados

No se añadió orquestador ni paralelismo de escrituras: las operaciones siguen serializadas por vault. El runtime actual mantiene `clarification_continuation_enabled = false`; la aclaración aún no se puede continuar en el runtime encolado. F04 no la habilita por sí sola ni cambia responsabilidades semánticas. La concurrencia visual no afirma independencia semántica entre operaciones.

## Verificación focal observada

- `node tests/odyssey_web_app.test.mjs`: 8 passed.
- `node tests/odyssey_web_client.test.mjs`: 32 passed.
- `node tests/odyssey_web_calendar.test.mjs`: 7 passed.
- `node tests/odyssey_web_notes.test.mjs`: 14 passed.
- `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/core/test_conversations.py tests/core/test_local_conversations.py tests/runtime/test_runtime_process_safety.py tests/runtime/test_queued_runtime.py tests/test_odyssey_web_static.py`: 95 passed.
- El primer intento de `tests/runtime/test_runtime_boundary.py` en sandbox dio `PermissionError` al abrir sockets loopback; con aprobación nativa de ejecución local: 45 passed en 14.85 s. El error inicial era permiso del sandbox, no regresión de runtime.
- `tests/test_odyssey_web_static.py`: 10 passed después de actualizar expectativas estáticas obsoletas de hilo único/reintento. Los tipos `task` y `event` disponen ahora de SVG propio.
- Corrección F12: un índice idempotente huérfano ya no oculta un turno ausente. El manifiesto determina la visibilidad comprometida; retry verifica el turno bajo el manifiesto y recorta solo el sufijo del chunk que quedó después del commit point. Escrituras atómicas hacen fsync del directorio. Auditor de calidad revisó `70fb726a` y confirmó resueltas las tres fronteras; Focal Python store/conversation: 40 passed.
- Cobertura adicional: cinco hilos persistidos con respuestas fuera de orden y reapertura de stores aísla los historiales. UI prueba cinco envíos y abre las cinco tarjetas tras remount, aunque su historial de remount es fixture y no una lectura integrada del API.

## Cambios de soporte incluidos

El inventario de despliegue registra `GET /api/icons.js`. La verificación previa descubrió esa ruta ausente y se corrigió antes de cerrar F02. El test estático anterior también nombraba un constructor de retry y tipos del schema histórico; se actualizó para comprobar los controles actuales de recuperación por entrega y el schema activo.

## Pendiente

F04 no se cierra hasta verificar continuación de aclaraciones, persistencia/reload integrada de varios hilos y replay físico en F11. El auditor de testing indicó que un proceso reiniciado, API y UI deben leer el mismo historial; las pruebas locales solo acreditan el store y el contrato visual. No se afirma E2E ni despliegue DEV.
