# Preparación offline de resolución V4 → Core — 27/11/2026

## Alcance ejecutado

Se añadió `experiments/semantic_reference_lab/resolution_adapter.py` y sus tests aislados. El adaptador conserva el V4 original y la proposición; solo busca referencias que el caller identifica explícitamente como identidades. Consultas, valores y referencias sin clasificación quedan trazadas sin búsqueda obligatoria. Cada identidad marcada delega en `odyssey_core.resolution.resolve_existing_entity`, con mención para retrieval y descripción + proposición + mensaje original como contexto. No deriva filtros, tipos, IDs ni permisos de creación.

Los resultados conservan índice, mención, descripción, outcome, ID canónico solo si lo devolvió el resolver, candidatos disponibles y fuente de resolución. No se crean IDs ni notas. `UNRESOLVED`, `AMBIGUOUS`, consultas y valores no autorizan escrituras; `write_authorized` permanece falso. El resolver actual no devuelve tipo ni evidencia del candidato elegido; no se hace un segundo recorrido del vault para recuperarlos. El binding SELF sí valida que su destino sea una nota `person`, pero no devuelve contenido de evidencia.

Una referencia V4 con `self_claim` usa `AuthenticatedActorContext` y `SelfBindingRepository.resolve()` existentes. La identidad SELF se registra mediante el binding canónico validado, con tipo `person`; no se añade SELF a la lista de candidatos de menciones ordinarias. La expansión relacional se delega a la opción existente de `resolve_existing_entity`; no se cambia indexado, backlinks, front ni Core.

## Contrato mínimo a estudiar para IA2 posterior

IA2 necesitaría recibir el mensaje original y V4 sin alteración, NoteSchema/capacidades actuales y contexto conversacional pertinente. Para cada mención, la siguiente etapa debe distinguir semánticamente si solicita binding de identidad, si conserva una consulta/conjunto, si es un valor escalar u otra referencia; la descripción y el contexto deben permanecer disponibles. No tiene que producir un tipo ordinario, filtros estructurados ni IDs para cada referencia. Los claims SELF son señales semánticas sujetas al binding de actor de Core. La etapa no declara CREATE por una ausencia de match.

El contrato de IA2 debe permitir que Core reciba un binding resuelto y lo reutilice en la preparación posterior, o que no se haya resuelto todavía. No se recomienda compilar la salida de IA2 a `SelectionCriteria`/`SemanticWriteIntent` con IDs ficticios: estos contratos describen selecciones y operaciones, pero el resolver/preflight sigue siendo dueño de la identidad actual.

## APIs actuales y búsquedas repetidas

- `resolve_existing_entity` realiza exact lookup y retrieval contextual juntos, y devuelve ID, outcome, candidatos y fuente. Para una referencia ya procesada, el adaptador conserva estos datos sin una segunda llamada al resolver.
- `preflight_write_action` decide cada target una vez y su tabla de retorno se consume mediante `KnowledgeReference.target_index`. Sin embargo, el ingreso público vuelve a resolver el target; el parámetro `_validated_reference_targets` es privado y se usa por el camino relacional interno. No hay hoy una API pública general para inyectar bindings de identidades resueltas previamente en una acción IA2.
- Por ello, esta preparación demuestra resolución aislada, no una conexión sin búsqueda repetida hasta Core/materialización. La futura mínima ampliación debe acordar un objeto binding interno tipado/validado compartido entre resolución y preflight, y hacer que el resultado del resolver exponga el tipo/evidencia ya validado si IA2 realmente los necesita, sin duplicar buscador ni añadir una segunda interpretación. Esa modificación de Core no forma parte de esta tarea.

## Limitación confirmada: match exacto con contexto

El resolver devuelve inmediatamente un match único de nombre/alias (`ResolutionSource.EXACT_LOCAL`) antes de evaluar `context`. Por tanto, si una mención coincide exactamente con una nota pero el mensaje contiene condiciones explícitas que podrían excluirla, esta API no confirma que esas condiciones se hayan satisfecho. El adaptador pasa la descripción y el mensaje completo, pero no finge que fueron usados en esa rama. No se añadió regex, comparación de frase, tipo forzado ni ruta de ranking paralela. La resolución segura de esos casos queda pendiente de una capacidad común del resolver; no hay que convertirlo en CREATE.

La expansión relacional actual ocurre después del conjunto de candidatos inicial. No garantiza recuperar una nota solo por un backlink exclusivo si no fue candidata inicial. Esto queda registrado como limitación vigente; backlinks/front y proyecciones derivadas fueron excluidos expresamente de esta implementación.

## Verificación y generalidad

Comando ejecutado sobre la versión final simplificada: `../odyssey/.venv/bin/python -m pytest tests/experiments/test_resolution_adapter.py tests/experiments/test_semantic_reference_lab.py tests/experiments/test_ia2.py -q` — **30 passed**. Los tests usan NoteSchema y Markdown sintéticos temporales, fake embedder, fake índice y fake reasoner; no usan proveedor, vault real, runtime ni persistencia de producto. El primer intento de dos tests de abstención expuso que un nombre exacto único evita la etapa contextual; se ajustó el fixture a alias duplicados para probar de forma real el camino de ambigüedad/contextual. La revisión Generality inicial detectó un rescaneo completo innecesario añadido para recuperar tipo/evidencia; se retiró. El resolver no expone esos datos, ahora documentados como brecha de API. `git diff --check` queda limpio.

Auditoría Generality read-only independiente: la revisión inicial detectó el rescaneo completo y motivó su eliminación. Una revisión final confirmó que el hallazgo quedó resuelto, que la brecha de tipo/evidencia y la limitación exact/contexto están descritas correctamente, y que no hay lookup forzado de consultas/valores, CREATE implícito ni heurísticas por texto/tipo. El auditor no ejecutó tests; la ejecución indicada arriba es del builder.

No se modificaron V4, IA2 V1, sus prompts ni recibos congelados. No se editó `odyssey_core`, backlinks, índices, front ni lógica de materialización. No se invocó proveedor, runtime ni persistencia.
