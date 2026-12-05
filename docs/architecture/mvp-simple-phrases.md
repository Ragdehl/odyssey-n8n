# MVP Odyssey recuperado desde el 1 de octubre — alcance funcional

**Decisión original del usuario de 13 de noviembre de 2026:** sigue definiendo el **motor simple**. Su estado de producto se lee junto al [roadmap](functional-roadmap.md), [AGENTS.md](../../AGENTS.md) y [ADR 0011](../decisions/0011-stage-responsibilities-and-methodology.md). No interpretar la exclusión temporal de Tasks/Events o del mensaje complejo como prohibición futura.

## Qué haremos ahora

Usar como base `431dbf30` (1 octubre, anterior al primer Router), no una reescritura que aún no ha funcionado. **«Simple» significa 0 facts nuevos para saludo/consulta o un único fact atómico para escritura/actualización, no solo «una intención» o «una frase corta».** La petición debe ser completa y autosuficiente y producir cero o un efecto persistente. Dos hechos independientes son un mensaje **complejo incluso si el usuario los expresa con una sola instrucción de anotar**. No depender del sujeto de un mensaje anterior, no dividir ni enlazar frases, no planificar dos operaciones relacionadas, no resolver pronombres ambiguos ni inventar evidencia.

Casos orientativos, **no disparadores codificados**:

- «Hoy he comprado pan» → una captura legible en Markdown, fecha y actor correctos, visible en Notes/Calendar tras recarga.
- «Crea una nota sobre jardinería» → crear **solo si** su contenido e intención justifican un tipo canónico de `config/note-schema.json`; si no hay clasificación segura, aclarar o explicar por qué no puede crearse, sin escribir.
- «¿Qué compré hoy?» → consultar notas autorizadas y responder desde evidencia real, no inventar hechos.
- «Hola» → FUERA DE ALCANCE: no es una operación de notas. 0 escrituras obligatorias; error/no-op permitido y NO se exige saludo conversacional.
- «Ayer fui al cine con Ana y mañana tengo que llamarla» → 2 facts independientes, FUERA DE ESTA ETAPA. No probar como caso simple, ni utilizar su respuesta para modificar el MVP de notas.
- La interpretación es general e independiente del idioma (ES, FR, EN) y del tipo de nota, sin reglas por expresión/ejemplo.

**Regla del esquema para creación y aceptación:** el campo `type` es obligatorio, controlado por `config/note-schema.json`. Los tipos del registro (y sus propiedades) determinan qué objetos son representables. El tipo `concept` admite conceptos con identidad semántica reutilizable, **no es un cajón de sastre para cualquier asunto**; `calendar_day` es una superficie gestionada por Calendar. La IA puede inferir un tipo solo cuando la petición lo justifica de forma segura. Si no existe un tipo apropiado, **0 escrituras + una explicación/aclaración apropiada es éxito funcional**, no un fallo por no crear. Una petición explícita «nota de concepto» puede probar `concept`, pero NO demuestra que una petición sin tipo sobre el mismo asunto sea clasificable. Antes de calificar cualquier test, consultar el esquema y el tipo realmente escrito en Markdown; separar «decisión de no crear correcta» de «respuesta poco clara o fallo técnico». No introducir ramas deterministas por frase, tema, idioma o tipo para superar estas pruebas.

Si algo falla, comparar con el comportamiento real de `431dbf30` y reparar lo mínimo; preservar interfaz y esquema antes de reducir código. No añadir un modelo de tareas, eventos, Work Sessions ni subtareas a este MVP.

## Secuencia obligatoria de menor a mayor complejidad

1. **READ/búsqueda (0 facts nuevos):** encontrar nota existente por nombre, recuperar los datos; si no existe, no inventar ni crear.
2. **UPDATE (1 fact):** encontrar nota existente correcta, añadir un solo fact con persistencia Git y recarga sin segunda nota.
3. **CREATE (1 fact):** crear únicamente si tipo NoteSchema válido y no corresponde actualizar otra nota; si el tipo no encaja, no crear es correcto.
4. **Búsqueda de facts ya persistidos, replay y variantes ES/FR/EN:** solo con datos/actor de prueba existentes y precondiciones verificadas.
5. **Fuera de esta etapa:** saludos, conversación social, resumen abierto de varios facts y mensajes multifactuales. No son requisitos de aceptación del sistema de notas.

La complejidad no se mide por longitud ni por número de verbos, sino por **hechos/acciones independientes que habría que representar**. Cada test debe indicar cuántos facts nuevos exige y su NoteSchema/actor/nota preexistente. No diseñar condiciones por frases.

## Aceptación estricta

**Criterio formulado el 13/11 (ya cumplido para N01–N30):** el 23/11/2026 se certificaron físicamente 30/30 casos del núcleo simple en CLEANROOM, con HEAD `11e48f25` y diff `e442afcf`; N31 no está certificado por SELF implícito intermitente y N19 presenta un espacio de formato incorrecto. Evidencia en `/home/ragdehl/.local/state/odyssey/mvp-e2e-evidence/certification-N01-N30-e442-20261123.md`. Para pruebas nuevas o ampliaciones sigue siendo obligatorio el recorrido:

1. Solicitud desde interfaz web original autenticada, hacia n8n aislado.
2. Interpretación por proveedor **IA real** con presupuesto autorizado; no utilizar mocks para afirmar éxito.
3. Operación correcta (0 o 1 escritura), persistencia segura en Markdown canónico; respuesta en chat.
4. Recarga de Notes/Calendar que lee realmente la nota, o pregunta que recupera esa evidencia y responde correctamente.
5. Replay de la misma solicitud sin duplicar escritura; consultas de notas sin escritura y falta de permisos sin acciones no autorizadas. Los saludos y mensajes complejos están fuera de alcance.

Un test offline de Core/UI es evidencia de componente, no de este recorrido. Registrar al menos commit, requestId sintético, resultado final y paso concreto de fallo. No correr series masivas ni presupuestos nuevos para una sola frase.

## Secuencia histórica del 23/11/2026

**Precedencia vigente:** esta secuencia fue parcialmente sustituida por [ADR 0011](../decisions/0011-stage-responsibilities-and-methodology.md). El gate único de 10–15 casos antes del trabajo por etapas y el orden fijo de incorporación de Apps ya no son el siguiente paso normativo; los nuevos holdouts se reservan para la fase E2E final. El alcance simple, la exclusión de Router/E3, la descomposición solo de mensajes complejos y su ejecución secuencial conservan el alcance descrito en [ADR 0010](../decisions/0010-post-mvp-sequential-decomposition.md). Las líneas siguientes se conservan como evidencia de la decisión histórica.

1. **Ahora / próximo mensaje:** preparar y aprobar **10–15 casos inéditos** para el motor simple, sin proponerlos ni entregarlos anticipadamente a Codex. Probarlos congelados y sin adaptar el código durante la tanda.
2. **Después:** PoC **separada** del descompositor semántico de mensajes complejos a peticiones simples autosuficientes; ejecutar cada petición una tras otra por el mismo MVP hasta confirmar efectos e índice. Sin Router antiguo, sin plan global multifactual en Core ni bus E3 de contextos.
3. **Luego:** recuperar **Tasks** para peticiones simples, después **Events** simples y posteriormente Work Sessions, subtareas y UX histórica; cada función con su gate propio.
4. **Finalmente:** combinar descompositor probado con Apps probadas para procesar mensajes mixtos.

Esta secuencia y sus límites, incluido éxito parcial/reanudación y las referencias SELF/temporales, se definen **solo** en [ADR 0010](../decisions/0010-post-mvp-sequential-decomposition.md). Esta página define el contrato del núcleo simple, no un diseño alternativo del futuro orquestador.
