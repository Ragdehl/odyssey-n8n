# Mensajes, atomicidad y ruta de interpretación

**Autoridades:** `AGENTS.md`, `docs/architecture/mvp-simple-phrases.md`, `odyssey_core/request_planning.py`, `odyssey_core/atomic_facts.py`, `odyssey_core/write_target.py`, `odyssey_runtime/composition.py`. Los ejemplos son de prueba, nunca tablas de reglas de código.

## 1. Lo «simple» se define por facts, NO por intenciones

- **0 facts nuevos para CONSULTAS DE NOTAS:** preguntar qué dice Astronomía básica o qué compré hoy busca datos ya existentes, sin escribir. Hola es una entrada social fuera de alcance; puede devolver error/no-op y no se exige respuesta conversacional.
- **1 fact nuevo:** `Hoy he comprado pan`, o `Añade a la nota Astronomía básica que la Luna refleja la luz del Sol`. Interpretación única, propietaria autorizada, un efecto principal persistente como máximo. Crear una nota nueva con un solo contenido también exige tipo NoteSchema válido.
- **2+ facts independientes:** por ejemplo ayer fui al cine con Ana y mañana tengo que llamarla comunica dos hechos independientes. Fuera del MVP de notas: no probamos ni implementamos esta función ahora, ni se exige un texto específico de rechazo.

No contar facts por número de cláusulas, verbos o palabras; razonar sobre conocimiento duradero independiente que habría que registrar. Un mensaje que no encaja en el NoteSchema o carece de autoridad puede requerir **0 efectos** sin ser un bug. Tampoco fijar mensajes exactos de error esperados si la decisión semántica es equivalente.

## 2. Interpretación y operaciones

**Ruta original**: `odyssey_web` → n8n CLEANROOM → `odyssey_runtime` → `odyssey_core` → Markdown + Git → respuesta chat/Notes/Calendar. El motor decide semánticamente sobre datos disponibles y capacidades dinámicas del NoteSchema.

- **Saludar:** funcionalidad fuera del MVP actual. No se exige respuesta conversacional. No escribir notas.
- **Consultar:** buscar en información autorizada; recuperar nota/identidad o conjunto relacionado si corresponde, sin cambiar archivos. Nota inexistente → explicar no encontrado, no inventar, aunque `cannot_answer` pueda ser la clase de respuesta. Un ACK «he recibido tu mensaje» cuando se pedía información NO equivale a una respuesta.
- **Registrar / actualizar:** identificar fact, sujeto/note owner, tipo y permisos. Resolver existente cuando corresponda; crear únicamente si NoteSchema lo permite y la solicitud lo justifica. No convertir toda frase en CREATE. No crear una segunda nota al mencionar una identidad que no existía.
- **Aclarar / no crear:** si faltan datos, autoridad o un tipo representable, responder adecuadamente sin hacer cambios. Veredicto puede ser `CORRECT_NO_WRITE`, con observación aparte si la respuesta es opaca.
- **Reproducir request:** mismo request_id y payload → mismo resultado durable, sin segundo efecto ni coste de proveedor; si la UI no permite forzar UUID, indicar el replay de frontera real en el reporte.

## 3. Precondiciones y límites

Cada frase de test debe especificar *antes de enviarla*:
- Cantidad de facts nuevos: `0`, `1` o `2+ (fuera MVP)`.
- Intención/resultado esperado: saludo, READ, CREATE, UPDATE, aclaración/rechazo, replay.
- Estado real: archivos Markdown preexistentes, nombre/id/tipo/actor/revisión, presencia de índice, fecha del hecho y permisos/SELF.
- Propiedad del fact: dónde debería residir según esquema/interpretación, y qué proyecciones derivadas se permiten.
- Efecto esperado y mensaje de producto aceptable. Una ausencia de escritura legítima no se califica como FAIL solo por no generar nota.

## 4. Orden funcional obligatorio

1. 0 facts nuevos: búsqueda/lectura de nota existente o ausente; no saludar.
2. Un único fact en una nota existente y actor sintético autorizado: captura/update/lectura derivada.
3. Un único fact nuevo creando **nota canónica representable** y replay de CREATE/UPDATE.
4. Variantes del mismo alcance con francés, inglés, permisos, SELF y recarga.
5. Los 2+ facts y los saludos quedan fuera de este ciclo. No realizar esas pruebas ni modificar el producto por ellas.

No gastar llamadas para repetir casos PASS reales ya demostrados, salvo regresión material de código. Un caso con datos o índice de prueba incorrectos es `INVALID_PRECONDITION` y se prepara correctamente antes de atribuir el fallo a Odyssey.
