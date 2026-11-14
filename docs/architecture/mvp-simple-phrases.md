# MVP Odyssey recuperado desde el 1 de octubre — alcance funcional

**Decisión del usuario de 13 de noviembre de 2026.** Esta es la única definición normativa de producto para la rama de recuperación; [AGENTS.md](../../AGENTS.md) contiene las reglas complementarias de proceso y seguridad.

## Qué haremos ahora

Usar como base `431dbf30` (1 octubre, anterior al primer Router), no una reescritura que aún no ha funcionado. **«Simple» significa 0 facts nuevos para saludo/consulta o un único fact atómico para escritura/actualización, no solo «una intención» o «una frase corta».** La petición debe ser completa y autosuficiente y producir cero o un efecto persistente. Dos hechos independientes son un mensaje **complejo incluso si el usuario los expresa con una sola instrucción de anotar**. No depender del sujeto de un mensaje anterior, no dividir ni enlazar frases, no planificar dos operaciones relacionadas, no resolver pronombres ambiguos ni inventar evidencia.

Casos orientativos, **no disparadores codificados**:

- «Hoy he comprado pan» → una captura legible en Markdown, fecha y actor correctos, visible en Notes/Calendar tras recarga.
- «Crea una nota sobre jardinería» → crear **solo si** su contenido e intención justifican un tipo canónico de `config/note-schema.json`; si no hay clasificación segura, aclarar o explicar por qué no puede crearse, sin escribir.
- «¿Qué compré hoy?» → consultar notas autorizadas y responder desde evidencia real, no inventar hechos.
- «Hola» → responder sin escribir.
- «Ayer fui al cine con Ana y mañana tengo que llamarla» → contiene **DOS facts** (ir al cine y una llamada pendiente): **NO es una frase simple**, aunque sea una única oración. Está fuera de alcance del MVP; comprobar rechazo seguro **solo al terminar** los casos de 0/1 fact, sin guardar parte del mensaje.
- La interpretación es general e independiente del idioma (ES, FR, EN) y del tipo de nota, sin reglas por expresión/ejemplo.

**Regla del esquema para creación y aceptación:** el campo `type` es obligatorio, controlado por `config/note-schema.json`. Los tipos del registro (y sus propiedades) determinan qué objetos son representables. El tipo `concept` admite conceptos con identidad semántica reutilizable, **no es un cajón de sastre para cualquier asunto**; `calendar_day` es una superficie gestionada por Calendar. La IA puede inferir un tipo solo cuando la petición lo justifica de forma segura. Si no existe un tipo apropiado, **0 escrituras + una explicación/aclaración apropiada es éxito funcional**, no un fallo por no crear. Una petición explícita «nota de concepto» puede probar `concept`, pero NO demuestra que una petición sin tipo sobre el mismo asunto sea clasificable. Antes de calificar cualquier test, consultar el esquema y el tipo realmente escrito en Markdown; separar «decisión de no crear correcta» de «respuesta poco clara o fallo técnico». No introducir ramas deterministas por frase, tema, idioma o tipo para superar estas pruebas.

Si algo falla, comparar con el comportamiento real de `431dbf30` y reparar lo mínimo; preservar interfaz y esquema antes de reducir código. No añadir un modelo de tareas, eventos, Work Sessions ni subtareas a este MVP.

## Secuencia obligatoria de menor a mayor complejidad

1. **0 facts nuevos:** saludo y lectura de nota existente/inexistente, sin escribir.
2. **1 fact y nota/actor existentes:** captura y actualización individuales; comprobar tipo, Markdown, Git y recarga.
3. **1 fact y creación justificada por NoteSchema:** creación con tipo canónico válido, replay e idempotencia.
4. **Variantes de 1 fact:** cambio de idioma, identidad SELF, permisos y búsquedas dependientes de un fact ya persistido.
5. **2+ facts independientes:** solo **después** de los anteriores, como prueba negativa del límite actual (aclaración/rechazo sin escritura). No implementar mensajes compuestos ni priorizarlos ahora; pertenecen al Router posterior.

La complejidad no se mide por longitud ni por número de verbos, sino por **hechos/acciones independientes que habría que representar**. Cada test debe indicar cuántos facts nuevos exige y su NoteSchema/actor/nota preexistente. No diseñar condiciones por frases.

## Aceptación estricta

**Aún no hay PASS de producto.** Exigir un solo recorrido real reproducible con actor/vault sintéticos en la misma versión:

1. Solicitud desde interfaz web original autenticada, hacia n8n aislado.
2. Interpretación por proveedor **IA real** con presupuesto autorizado; no utilizar mocks para afirmar éxito.
3. Operación correcta (0 o 1 escritura), persistencia segura en Markdown canónico; respuesta en chat.
4. Recarga de Notes/Calendar que lee realmente la nota, o pregunta que recupera esa evidencia y responde correctamente.
5. Replay de la misma solicitud sin duplicar escritura; saludo/consulta sin escritura y petición compleja o sin permisos sin ejecución parcial.

Un test offline de Core/UI es evidencia de componente, no de este recorrido. Registrar al menos commit, requestId sintético, resultado final y paso concreto de fallo. No correr series masivas ni presupuestos nuevos para una sola frase.

## Después, pero no ahora

Tras conseguir y estabilizar el MVP, ampliar **una sola capacidad de intención simple cada vez** (Tasks, Events, Work Sessions, subtareas, etc.), recuperando requisitos y pruebas del [inventario histórico](../roadmap/2026-11-13-deferred-functionality.md). **Mucho después**, crear un Router que comprenda mensajes complejos, resuelva sus sujetos/tiempos/referencias y redacte solicitudes simples plenamente explícitas **como si las hubiera escrito el usuario**. Ese Router llamará al mismo MVP sin cambiar su comportamiento ni introducir un segundo intérprete dentro de él.

Si no puede explicitar una referencia sin inventarla, el Router futuro pedirá aclaración; el MVP no tendrá que saber que existe Router.
