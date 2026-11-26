# Auditoría de impacto arquitectónico — Odyssey

**Alcance:** lectura del working tree activo, sin editar archivos, ejecutar tests ni llamar proveedores. No se consultó ni mostró contenido de bóvedas o credenciales. Las conclusiones describen el estado visible hoy; no certifican que el código modificado compile o pase pruebas.

## Estado de la fuente auditada

El repositorio tiene **154 rutas afectadas**, con cambios sin commit, archivos borrados y rutas nuevas. El HEAD es `11e48f25527e5024a6f2acdbeab57961b0427605`; el diff sin commit abarca 9.752 inserciones y 7.213 eliminaciones. Los cuatro módulos centrales que pediste tienen deltas importantes: `request_planning.py` (+493/−216), `experimental_luna_planning.py` (+203/−40), `semantic_write.py` (+329/−45) y `reference_preflight.py` (+117/−18). También hay cambios extensos en Core, runtime, esquemas, pruebas y documentación.

Por tanto, **HEAD no representa por sí solo el Odyssey que se está auditando**. No inferí que los archivos borrados ya no importen ni que las adiciones no confirmadas estén operativas.

## A. Línea de tiempo y respuesta a «¿ya se probó?»

**La separación entre interpretación semántica de Luna y resolución de identidades por Core sí se ha probado en varias capas; no encuentro evidencia de que el contrato que propones se haya certificado completo de extremo a extremo en el estado actual.**

- **ADR 0001, agosto:** MiniLM obtiene candidatos locales tipados; su ranking es evidencia, no decisión de identidad. La resolución posterior queda fuera del recuperador.
- **ADR 0004, agosto:** establece el flujo existente de identidad: coincidencia exacta única; de lo contrario, candidatos semánticos y decisión contextual acotada; Core valida la respuesta. `UNRESOLVED` no significa crear.
- **ADR 0007 y 0009, agosto:** separan planificación de ejecución. La planificación describe acciones o unidades semánticas; no elige ID, ruta, persistencia ni existencia.
- **Phase 16 y 16.5, según `semantic-write-resolution.md` y los benchmarks:** probaron Luna describiendo targets y referencias, y Core convirtiéndolos a las estructuras internas y resolviéndolos. Las series del frontend semántico son evidencia de planificación con oráculo, **no** por sí mismas de materialización física en Markdown/índice.
- **Frontend v1–v8:** hubo gates Luna con resultados mixtos. V1 falló al no convertir menciones seleccionables en referencias; versiones posteriores corrigieron límites de ownership, referencias y fuentes relacionales. V8 completó 13 casos: 12 pasaron y SWR07 perdió el alcance de la fuente relacional. Está documentado como degradación acotada aceptada. Un cambio de modelo comparado obtuvo 11/13, con regresiones distintas.
- **ADR 0010, 23 de noviembre:** aprueba una capacidad futura distinta: descomponer mensajes complejos en peticiones simples autosuficientes y ejecutarlas en secuencia. Declara implementación pendiente. No aprueba reinstalar Router/E3 ni cambiar el contrato simple.

Así que hay evidencia de **componentes probados y de una frontera Luna→Core probada en gates de planificación**, además de un camino vigente de resolución/materialización. Eso **no demuestra por sí mismo** la hipótesis completa «Luna solo comprensión semántica → resolvedor existente exacto/propiedades/MiniLM/Luna contextual → Core materializa» sobre este working tree. Tampoco ejecuté los benchmarks ni validé los artefactos.

## B. Pipeline actual y obstáculos para simplificar el primer contrato

La arquitectura descrita y visible en código tiene, a grandes rasgos, estas etapas:

1. `LunaFirstRequestPlanner` y `experimental_luna_planning.py` producen un resultado de planificación. El experimento Luna incluye `PLAN`, `CLARIFY` y `ESCALATE`.
2. El `WriteAction` semántico se decodifica en `SemanticWriteIntent`. `semantic_write.py` conserva operaciones ordenadas, texto literal, partes que representan menciones de identidad, propiedades, cambios de tags, intención y fecha de ocurrencia.
3. `compile_semantic_write()` traduce esas semánticas a un `WriteAction` del contrato existente. Genera mecanismos internos —marcadores locales, referencias y unidades lookup-only— y vuelve a pasar por `validate_request_plan()`.
4. La aplicación coordina el preflight (`reference_preflight.py`), la selección del target (`write_target.py`) y el flujo de resolución y escritura en `application.py`.
5. El camino de identidad disponible, en `resolution.py` y `contextual.py`, combina resolución exacta, recuperación semántica local con MiniLM y decisión contextual. `write_target.py` añade restricciones de tipo, filtros, alcance relacional, SELF y el contrato gestionado de Calendar.
6. Core materializa a través de los componentes existentes; `composition.py` reúne planner, repositorios, índices y ejecución. El estado visible indica cambios extensos en estas fronteras, por lo que no se debe asumir compatibilidad idéntica a HEAD.

**El cuello de botella no es la ausencia de una abstracción semántica.** `SemanticWriteIntent` ya es una abstracción de ese tipo. El problema es cuánto detalle debe producir Luna y cuánto contrato específico se requiere antes de que el resolutor existente pueda decidir sin perder seguridad.

Una reducción del contrato corre riesgos concretos:

- **Owner:** el target propietario no siempre es SELF; una relación o posesivo no basta para atribuir el hecho al usuario.
- **Fecha:** la fecha del evento debe llegar como contexto semántico fiable; Calendar administra el recurso, pero no es un tipo ordinario de nota.
- **SELF:** la identidad autenticada se resuelve localmente. Una mención de primera persona no debe convertirse automáticamente en owner ni en destino.
- **Relaciones y backlinks:** los límites relacionales pueden restringir candidatos a miembros enlazados, incluso usando backlinks. Aplanar todo a texto libre puede ampliar la búsqueda global o eliminar enlaces recuperables.
- **Negación, atribución y modalidad:** mantener la proposición textual completa ayuda a evitar convertir «no ocurrió», una atribución o una intención en un hecho afirmado.
- **Ambigüedad:** exact match ambiguo o candidatos contextuales múltiples requieren aclaración, no escoger el primero ni crear una identidad.
- **Propiedades:** solo filtros y propiedades declarados por NoteSchema son ejecutables. Identificar una entidad por propiedad no debe convertirse en una selección por frase o tipo inferido.

La complejidad visible en `semantic_write.py` y su JSON Schema dinámico confirma que el contrato ya expresa varios de estos casos, pero lo hace con bastantes detalles. No recomiendo reemplazarlo a ciegas por un esquema mínimo: primero hay que medir cuáles de sus campos semánticos sí necesita el resolutor para reproducir esos resultados.

## C. Interfaz mínima recomendada

Recomiendo experimentar con una **estructura compacta por operación y proposición**, que separe afirmaciones de referencias sin convertirlas en tipos de nota ni en instrucciones físicas.

Una forma conceptual, no una decisión cerrada:

```text
RequestMeaning
  outcome: understood | clarify
  operations[]
    intent: record | amend | remove | delete
    owner: descripción semántica o SELF autenticado
    proposition: texto que conserva polaridad, modalidad y atribución
    references[]: {mention, description, role?}
    occurred_at?: fecha normalizada cuando el contexto la permite
    selectors?: predicados de propiedades declaradas por NoteSchema
```

Pautas para el prototipo:

- `proposition` conserva la afirmación completa. `references` ubica menciones semánticas; Core decide qué puede resolver y enlazar.
- Luna no entrega IDs, rutas, marcadores, `target_index`, flags de lookup ni decisiones CREATE/UPDATE.
- Owner y referencias expresan significado, no clases de identidad del repositorio. El tipo concreto se acepta solo si surge de evidencia explícita validable con el esquema; no se generan ramas por `person`, palabra, orden o idioma.
- Las propiedades se representan como predicados referidos a capacidades del esquema activo. El resolvedor existente valida campos y valores.
- Ambigüedad debe poder expresarse como solicitud de aclaración, sin payload ejecutable parcial.
- Para la primera prueba limitada a **un hecho**, no hace falta que el modelo agrupe múltiples hechos en una acción. Si aparece más de uno, el experimento puede abstenerse; eso no exige construir un descompositor ni un Router.
- Evitar una unión discriminada por tipo ordinario de nota. La única especialización válida sigue siendo un contrato gestionado, como Calendar, donde corresponde.

Esto podría simplificar la interfaz Luna-Core sin construir un resolvedor paralelo. Pero la estructura actual de `SemanticWriteIntent` ya se acerca a esta propuesta; medir reducción de campos y errores sería más informativo que introducir otra representación competidora.

## D. Aislamiento y documentación para un prototipo

**No crearía el aislamiento desde HEAD solamente.** La fuente experimental debe conservar exactamente el working tree observado, incluyendo modificaciones, eliminaciones y archivos no rastreados. La recomendación para el implementador es:

1. Antes de cambiar código, congelar e identificar la fuente activa: HEAD, índice Git, diff staged y unstaged, rutas no rastreadas y hashes del contenido pertinente.
2. Crear la copia aislada desde el **árbol efectivo completo**, excluyendo cachés regenerables de manera explícita y registrada. Si se usa una copia del repositorio con `.git`, comprobar después que `git status` reproduce el estado esperado y que no se omitieron borrados ni untracked. No usar un worktree nuevo desde HEAD como sustituto.
3. Comparar hashes/listas de rutas entre fuente y copia. El baseline debe incluir los defectos conocidos documentados en ADR 0010 y dejar claro qué artefactos E2E históricos pertenecen a otra huella.
4. Mantener la prueba en un paquete experimental sin cablearla a la aplicación principal. Sin proveedor API durante preparación; cualquier uso futuro requiere su autorización y los controles aplicables.

La instrucción actual de `AGENTS.md` dice que el paso inmediato aprobado es diseñar 10–15 casos inéditos antes de la PoC de descomposición. También ordena no exponer esas frases. Eso afecta el **orden y el diseño de pruebas**, no impide esta auditoría. Recomiendo preservar ese gate y no sustituirlo por un nuevo test de descomposición.

Cuando se autorice la PoC, las actualizaciones documentales deberían limitarse a:

- `AGENTS.md`, `.codex/AGENTS.md` y skills esenciales: registrar estado, límites y cómo no confundir la PoC con producto implementado.
- `docs/AGENTS.md` y arquitectura/decisiones: una decisión experimental claramente no normativa para producción, con enlace al baseline exacto.
- `ops/agent-team` y roles: indicar responsabilidades de implementador y auditores read-only, sin añadir supervisores, validadores de frases, automatizaciones ni gates propios.
- Cobertura: registrar qué pruebas son unitarias/contractuales, cuáles ejercitan el camino de materialización simulado y cuáles son E2E físico. No afirmar certificación por pasar mocks.

No revisé cada skill esencial en profundidad porque la tarea actual es auditoría read-only, no implementación. El contrato de dominio, `odyssey-generality`, `odyssey-implement-change`, `odyssey-llm-stage`, `odyssey-verify-change` y `odyssey-results` son las skills a reconciliar antes de ejecutar cambios. La rama contiene una carpeta nueva `odyssey-prompt-design`; cualquier cambio al prompt efectivo exigiría leerla primero.

## E. Plan de pruebas y criterios de paso

Sin formular las frases inéditas reservadas, el plan puede cubrir **familias semánticas**:

- Owner explícito, SELF autenticado e identidad singular contextual.
- Referencia exacta, alias, coincidencia ambigua y resolución contextual.
- Target filtrado por propiedades declaradas y candidato relacional limitado por enlaces/backlinks.
- Mención opcional que es literal y no debe convertirse en una referencia.
- Negación, atribución y modalidad, para detectar inversión o fortalecimiento del hecho.
- Fechas explícitas y relativas con reloj/contexto simulado.
- Variantes de orden de cláusulas, sujeto elíptico y al menos dos idiomas, adjudicadas por significado.
- Variantes de vault: entidad existente, ausente, duplicada, enlazada desde otra nota y conjunto de candidatos ambiguo.

La evaluación debería separar y ocultar el oráculo hasta congelarlo; medir fidelidad de la representación semántica, identidad resuelta, owner, fecha, enlaces/backlinks, aclaración/no-escritura y resultado de materialización. Repetir casos para observar inestabilidad; la repetición no sustituye diversidad semántica. Hacer replay de `request_id` y verificar que no duplique efectos. Comparar la salida con un baseline del resolutor existente sin alterar el oráculo para hacer pasar resultados.

Criterios mínimos: cero escrituras falsas, cero creación ante ambigüedad o referencia sin resolver, preservación de polaridad/atribución/owner/fecha, resultado correcto de referencias y backlinks, propiedad correcta del hecho, estado durable coherente tras reload y replay idempotente. Reportar por separado precisión de comprensión, resolución y materialización.

## F. Riesgos frente a instrucciones actuales y rutas

- **Gate secuencial de producto:** `AGENTS.md`, `docs/AGENTS.md`, `tests/AGENTS.md` y `odyssey_core/AGENTS.md` dicen que N01–N30 están certificados sobre una huella concreta y que la siguiente etapa aprobada es el holdout inédito. Una PoC previa o mezclada con ese gate puede contaminar su independencia.
- **Decisión no equivale a capacidad:** `docs/decisions/0010-post-mvp-sequential-decomposition.md` es futuro y pendiente. No usarla como permiso para reactivar Router, plan multifactual global o ejecución de varias peticiones por mensaje.
- **Prohibición de lógica por texto:** `AGENTS.md`, `docs/architecture/generic-semantic-execution.md`, `odyssey_core/AGENTS.md` y `ops/agent-team/AGENTS.md` prohíben ramificación por frase, verbo, idioma, orden o tipo de nota ordinaria. Un esquema discriminado por tipo violaría esa línea.
- **Una sola rama escritora:** `AGENTS.md` prohíbe capas y automatizaciones propias innecesarias; `docs/architecture/semantic-write-resolution.md` describe compilación a `RequestPlan` y uso del resolver existente. Una segunda ruta Luna→materializador sería riesgo de arquitectura y divergencia.
- **Luna sin fallback en MVP:** `AGENTS.md` establece Luna únicamente en el planificador MVP, sin fallback a Sol. En cambio, `semantic-write-resolution.md` documenta un fallback heredado en el experimento de frontend. No asumir que ese fallback puede importarse a la ruta actual; el estado modificado en `experimental_luna_planning.py` debe revisarse dentro de su alcance.
- **Prompts y ejemplos:** `AGENTS.md` exige la skill `odyssey-prompt-design` antes de cualquier cambio de prompt/ejemplo. `teaching_examples_v3.json` está modificado en este árbol, así que la auditoría futura debe comprobar qué evidencia corresponde exactamente a esa versión.
- **Baseline extremadamente sucio:** la instrucción de ADR 0010 pide preservar una fuente reproducible y advierte de cambios ajenos mezclados. El estado presente hace que esta sea una condición previa sustantiva.

## G. Esfuerzo y ruta recomendada

Estimación acotada, sujeta a revisión del implementador sobre la copia exacta:

- **Snapshot reproducible y diff de baseline:** medio día.
- **Inventario de contrato y harness offline en aislamiento:** entre uno y dos días.
- **Matriz de casos, evaluación y repeticiones deterministas/mock:** uno o dos días, sin proveedor.
- **Integración de materialización simulada y replay:** uno o dos días.
- **Revisión de generalidad, documentación y decisión de siguiente paso:** medio día.

Orden recomendado para Codex implementador:

1. Preservar e identificar el working tree exacto; no rebasar desde HEAD.
2. Respetar el holdout aprobado y mantener sus frases fuera de esta preparación.
3. Estudiar las diferencias actuales de los módulos listados y establecer qué comportamiento de `SemanticWriteIntent` está realmente integrado en esta huella.
4. Preparar un experimento offline, aislado y con el resolutor existente inyectado; medir una interfaz semántica más corta frente al contrato actual.
5. Probar la cadena hasta materialización en almacenamiento sintético, con resolución y replay; no cablearla a la app principal.
6. Auditar generalidad y efectos; informar resultados por capa. Solo después, decidir si se justifica una propuesta de integración.

**Conclusión:** separar comprensión semántica de resolución y materialización es coherente con la arquitectura y ya tiene antecedentes experimentales sustanciales. La hipótesis nueva está en si puede reducirse el contrato Luna y preservar las garantías del pipeline completo. La evidencia disponible no autoriza asumir que esa simplificación ya esté probada ni que la integración de la versión actual esté certificada.