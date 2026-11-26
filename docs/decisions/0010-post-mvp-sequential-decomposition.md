# ADR 0010 — Mensajes complejos como secuencia de peticiones simples

**Estado:** APROBADA por el usuario el 23/11/2026. **Implementación:** PENDIENTE (no confundir decisión con función entregada). **Rama:** recuperación pre-Router de Odyssey, posterior a la certificación N01–N30.

## Contexto y evidencia

La recuperación desde el estado del 1 de octubre evitó el sistema posterior en el que Router, Temporal, Tasks, Events, Core y un bus E3 intercambiaban fragmentos de interpretación y contexto. Esa integración produjo bloqueos y regresiones. La rama actual dispone de un motor de **una petición simple** certificado físicamente con N01–N30 el 23/11/2026: HEAD `11e48f25527e5024a6f2acdbeab57961b0427605` y SHA256 de `git diff --binary` `e442afcf9193ac60d1f3e25a43e47cdce256ed360e2ef1a341a1d1579b03bc9b`. Informe de evidencia en la Raspberry Pi: `/home/ragdehl/.local/state/odyssey/mvp-e2e-evidence/certification-N01-N30-e442-20261123.md`.

**Límites conocidos, no bloqueantes para ese cierre:** N31 pierde a veces el participante SELF implícito; la prueba reversible de ejemplos no lo corrigió y fue retirada. N19 conserva el significado, pero tiene un defecto de espacio en el texto renderizado (`Inésya`). Los 30 PASS son observaciones de una versión concreta, no garantía de determinismo universal. La versión certificada aún contiene cambios no confirmados: guardar un checkpoint reproducible **sin incluir por accidente cambios ajenos** es una tarea operativa previa a ampliar código.

## Decisión arquitectónica

**Dos capacidades independientes, sin reinstalar el Router antiguo:**

1. **Descomposición semántica, futura y externa al motor simple.** Ante una petición con varias acciones/hechos independientes, una etapa de IA produce una lista corta de **peticiones simples autosuficientes**, con todos los participantes, referencias, negaciones, atribuciones, modalidades, condiciones y fechas relevantes conservados. Resuelve elipsis y pronombres respecto al contexto autorizado del mensaje original, incluyendo sujetos implícitos, **sin inventar** identidades, hechos, valores ni fechas. Un contexto temporal único (reloj, zona horaria, autor SELF) se conserva a lo largo de la petición. Si la descomposición es ambigua, inseparable o altera el significado, **no ejecutar partes especulativas**: aclarar o dar una respuesta segura. No dividir una proposición indivisible solo por tener varios nombres o verbos.
2. **Ejecución secuencial, por la MISMA entrada simple ya certificada.** Ejecutar el paso 1; esperar confirmación durable de sus efectos y actualización/visibilidad del índice y del estado canónico; ejecutar el paso 2 usando el estado real ya actualizado, y así sucesivamente. Cada paso vuelve a usar la interpretación, la resolución de identidades, NoteSchema, las apps disponibles, Core, Markdown/Git, idempotencia y lectura del MVP. **No enviar un plan gigante a Core ni propagar entre componentes un bus de fragmentos de contexto, IDs provisionales o decisiones de escritura.** Core nunca debe conocer si una petición simple viene del usuario o del descompositor.
3. **Coordinación mínima, no orquestador semántico.** La futura capa secuencial solo lleva orden/dependencias, identificación del request padre y de cada paso, estado de ejecución y resultado; no interpreta de nuevo el contenido ni decide tipos, propietarios o persistencia. Los IDs de cada paso han de ser estables para que el replay no repita operaciones ya confirmadas. Si falla el paso 3 después de confirmar 1 y 2, informar claramente el éxito parcial y permitir reanudar con seguridad; **no prometer atomicidad global de toda la cadena ni retroceder hechos ya guardados sin autorización explícita**. Mantener la atomicidad actual dentro de cada paso.
4. **Sin sobrecoste para peticiones simples.** Los mensajes que ya son una operación simple continúan directamente por el MVP sin segunda etapa de IA. La decisión sobre si se necesita descomposición no se codifica con palabras clave, número de verbos, idioma, posición del sujeto, nombres o tipos; respetar la regla general de interpretación semántica. No construir validadores, routers por frases, supervisores, plantillas de prompts por casos ni nuevos buses E3 para resolver esto.

**Separación de Apps:** Tasks, Events y después Work Sessions se recuperarán **una capacidad simple cada vez** de las versiones históricas, reutilizando sus requisitos/UX/código válido, **sin importar la arquitectura de Router**. Cada app conserva sus reglas de dominio mediante capacidades declaradas (`managed_by` cuando proceda); Core sigue siendo la puerta común de identidad, permisos, enlaces y persistencia. Temporal es una capacidad reutilizable para fechas; Calendar administra los días y su presentación. La descomposición **no sabe** cómo crear o actualizar Tasks/Events y no contiene lógica por app. No exigir Tasks/Events para probar la primera prueba de concepto del descompositor.

## Plan vinculante y criterios de paso

| Orden | Etapa | Qué se valida | Cuándo avanzar |
| --- | --- | --- | --- |
| **0** | **Preservar baseline** | Captura reproducible del MVP certificado, incluyendo cambios sin commit y evidencia E2E; proteger datos y servicios reales | Identidad verificable de fuente, esquema, pruebas y defectos conocidos; no declarar código antiguo limpio por una etiqueta del HEAD |
| **1 — INMEDIATA** | **10–15 casos NUEVOS inéditos** | Diseñarlos en el **siguiente mensaje del usuario**, no hoy; oráculos semánticos y fixtures independientes para creación, actualización, búsqueda, propiedades, referencias, SELF, fecha, ambigüedad y no-escritura; variantes no calcadas a N01–N30 | Congelar los casos antes de que Codex los vea; ejecutar E2E en una única versión sin corregir durante la tanda; revisar todos los fallos genuinos con el usuario. N31 y N19 se anotan como límites ya conocidos, no como pretexto para ignorar fallos nuevos |
| **2** | **PoC del descompositor sin Apps nuevas** | Mensajes de 2–3 hechos de notas corrientes; salida autónoma preservando significado y dependencias; ejecución real de pasos uno tras otro a través del MVP intacto, Git/índice/replay y fallo parcial observable | Solo avanzar si la descomposición y el resultado físico son correctos sin cambios especiales en Core ni su prompt |
| **3** | **Recuperar Apps gradualmente** | Tasks simples (crear, consultar, estado, fecha objetivo, responsable); luego Events simples (fecha/hora, consulta, ciclos); recuperar UI de Calendar/Notes sin alterar semántica; posteriormente Work Sessions, subtareas y extras | E2E real por operación simple y regresión del núcleo antes de la siguiente app |
| **4** | **Composición real** | Mezclar notas + Tasks + Events en mensajes complejos, usando solo el descompositor probado y operaciones simples ya validadas | Verificar secuencia, identidades, fechas, dependencias y fallos parciales; no volver al Router/bus antiguo |

Las etapas **2–4 son decisiones de dirección y alcance FUTURO**, no autorización para implementarlas inmediatamente ni para consumir proveedor. La **única tarea de producto siguiente es la etapa 1**; el usuario pide explícitamente que los 10–15 mensajes concretos **no se formulen ni se muestren en este turno**. El diseño y selección de ese holdout deben quedar fuera de la preparación de Codex; no enseñar los casos al implementador antes de congelar sus oráculos. Puede prepararse el procedimiento de prueba, no los ejemplos.

## Alternativas rechazadas

- Volver directamente a la rama de noviembre con Router, intercambio E3 de contextos y múltiples CIAs que dependen de interpretaciones parciales.
- Hacer que Core procese un plan multifactual entero y gestione relaciones transversales entre subplanes.
- Expandir primero todas las Apps y el Router a la vez, sin comprobar si la descomposición secuencial funciona.
- Reconstruir código por frases para pasar el conjunto de tests conocidos.

## Riesgos y responsabilidades

La descomposición podrá perder significado o atribuir mal SELF: pruebas nuevas y revisión de fidelidad antes de ejecutar. La resolución entre pasos depende de persistencia e índice realmente actualizados, no de IDs adivinados. La ejecución no es transacción global: registrar progreso y no ocultar efectos parciales. Las funciones antiguas están preservadas como **inventario histórico, no como pruebas actuales de funcionamiento**. Mantener un solo escritor, auditores read-only cuando proceda, y guard/aislamiento de CLEANROOM para llamadas reales. Ningún documento histórico puede revocar esta ADR sin otra decisión explícita del usuario.

**Fuentes relacionadas:** [roadmap activo de recuperación](../architecture/functional-roadmap.md), [alcance simple](../architecture/mvp-simple-phrases.md), [contrato núcleo](../architecture/odyssey-core-note-mvp-contract.md), [ejecución semántica genérica](../architecture/generic-semantic-execution.md) e [inventario de funciones históricas](../roadmap/2026-11-13-deferred-functionality.md).
