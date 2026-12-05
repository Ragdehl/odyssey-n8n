# Luna semántica V2 — diseño y comparación con el prompt anterior

## Alcance y evidencia

Cambio aislado en Phase 1B. No toca producto, Core, NoteSchema, resolvedor, proveedor guard ni persistencia. V1 y sus 24 respuestas permanecen intactos. V1 usó un único hash de prompt y schema; 24/24 JSON parseables, 3 afirmaciones clasificadas READ, 2 etiquetas no normalizadas (ASSERT, WRITE_ASSERTION), 2 horas no expresadas, 3 fechas tratadas como referencias. Las cuatro ocurrencias de SELF implícito conservan su vínculo. Estos son hallazgos de interpretación, no E2E.

Fuentes inspeccionadas: AGENTS.md; skills odyssey-prompt-design, odyssey-llm-stage, odyssey-diagnose-first; contrato MVP; generic-semantic-execution; documento central del laboratorio; request_planning.py (template, render, inyección dinámica, llamada real, schema); planner_capabilities.py (precisión, capacidades). El prompt largo tiene además el JSON Schema separado y contexto opcional. V2 conserva significado, no instrucciones de implementación técnica. Sin ejemplos de batería, catálogos de tipos ni reglas por idioma. El único cambio del harness permite escoger un archivo congelado y mantener V1 como default; no cambia ninguna otra condición del experimento.

## Inventario de obligaciones del prompt largo y destino

| Obligación de origen | Destino en V2 o fase posterior |
|---|---|
| Contexto de conversación no es verdad canónica; continuidad/identidad, hechos de usuario y no de asistente | V2 Context and boundaries; la fase aislada no recibe conversación. Resolución de continuidad con contexto real aún no demostrada. |
| PLAN/CLARIFY/UNRECOGNIZED/ESCALATE y lectura/escritura/delegación | V2 Intent define etiquetas semánticas, distingue afirmación, lectura solicitada, trabajo especializado, incertidumbre semántica y fuera del alcance. PLAN, capacidades admitidas, resultado terminal y efecto seguro corresponden a Core posterior. |
| presentation_intent, note_set, answer, cardinalidad y selección de objetos vs contenido | V2 Proposition conserva si se solicitan objetos, conjunto, valor o conocimiento; presentación y result_shape técnicos se transfieren. |
| Orden de acciones, query íntegro, proposición separada, anchor/member, dirección de relación, combinación de filtros y relaciones | V2 Proposition y References preservan orden, relaciones, alcance y todas las restricciones; operadores, links existentes, filtros y limitaciones de representabilidad corresponden a resolución posterior. |
| Colecciones vs selección de notas, SELF como criterio de pertenencia, selección directa y alcance temporal | V2 Proposition, References y Time conservan clase, conjunto completo, criterio de membresía, participantes y alcance; representación técnica se transfiere. |
| Dueño por tema, voz/sintaxis/discurso; no por orden/existencia; Calendar cambia almacenamiento | V2 SELF and owner; dueño opcional cuando el tema se establece, ocurrencia sin tema independiente no se fuerza a SELF. Calendar físico posterior. |
| SELF implícito/explicito, tercera persona, plural, posesión, discurso atribuido | V2 SELF and owner; autenticación y binding real en Core. |
| Todas las identidades relevantes, objetos y destinos; valores escalares; mismo participante no duplicado; una aserción compartida; sin pares inferidos | V2 Proposition y References. Marcadores locales coherentes; valores y fechas no se convierten en notas. |
| Tipos explícitos/inferidos, subtipo soportado, clasificación y NoteSchema dinámico | V2 Types and uncertainty retiene evidencia semántica y su origen; no recibe NoteSchema por diseño. Clasificación canónica y tipo compatible quedan para etapa posterior, no se puede certificar equivalencia aún. |
| Crear identidad singular vacía, reclassificación explícita, no crear por descripciones vagas; resolver/clarificar ambigüedad | V2 Intent, Proposition y References conservan intención del usuario y no confunden evidencia con creación; decisión de existencia, creación, reclassificación, errores seguros y ambigüedad entre candidatos quedan en Core. |
| Propiedades escritas y fact, etiquetas explícitas, valores nuevos vs identificación, negación y corrección/retractación | V2 Proposition y References conservan semántica de todas las afirmaciones/valores y cambios solicitados; operaciones set/remove/amend, tags y campos declarados se transfieren. |
| Fecha de ocurrencia vs captura/lifecycle, fecha de consulta, precisión incompleta y reloj | V2 Time conserva rol y precisión de fechas, sin inventar componentes, condiciones/intervalos se mantienen en proposición. Normalización y Calendar se validarán después. |
| Operadores y comparaciones exactas, condiciones OR, conjuntos, límites, scopes | V2 Proposition conserva lógica, límites, cuantificadores y alcance; decisión de operadores/filter/branches técnicos posterior. |
| DelegateAction y petición especializada con restricciones/candidatos | V2 Intent y Proposition conservan acción solicitada y universo semántico; no elige app o ejecución. |
| No inventar IDs, rutas, SQL, Markdown, tipos, permisos, hechos o ejecución; Core es autoridad | V2 Context and boundaries + References; ejecución, idempotencia, seguridad y efectos físicos no pertenecen a la fase. |

## Límites deliberados y medición

El esquema compacto no añade un enum ni nuevos campos en este cambio para comparar solo el prompt. Las etiquetas exactas son instrucciones, no un validador nuevo. La representación libre sigue pudiendo producir incoherencias entre marcadores y referencias; se juzgarán semánticamente. Correcciones, delegación, condiciones compuestas, contexto de conversación y colecciones se cubren por instrucciones pero no han sido certificados con esta batería. No afirmar que toda la información técnica del plan cabe en el JSON compacto: la transferencia a resolución/planificación aún es hipótesis.

V1: 2578 bytes de instrucciones fijas. V2: medir por hash final; no objetivo de tamaño. Old effective measured with the synthetic schema: 27621 bytes (14871 fixed instructions, 9360 retrieval capabilities, 3390 write capabilities, no prior conversation); production schema rendering: 21240 bytes, not used for this isolated experiment. Schema compacto: 757 bytes canónicos, idéntico. Mismo modelo gpt-5.6-luna, low, reloj fijo, seis lotes originales, salida separada. No cambiar modelo y prompt a la vez. Tras revisión del prompt y autorización aplicable, usar el lanzador ya existente `odyssey-api` (no Python directo) con guard original y ledger compartido. Ejecución aislada, no toca vault; por lote de cuatro, `--prompt experiments/semantic_reference_lab/first_luna_prompt_v2.txt --cases <lote> --output docs/experiments/results/luna-v2-live-20261127.jsonl --max-calls 4`. Conservar resultados crudos, hashes y discrepancias. No ejecutar proveedor durante diseño/auditoría.

## Revisión Generality inicial y reparación

La revisión independiente inicial detectó que el schema compacto no incluye `date_scope`: una consulta temporal podría perder su alcance al transferirse a otro consumidor. También señaló que `owner` no representa un tema no identitario y que un JSON parseable no verifica el significado ni la coherencia de marcadores. Se conserva el schema para aislar el cambio de prompt. V2 exige retener el alcance de READ y las condiciones temporales con su rol, la expresión original y su fecha normalizada si procede; no reutiliza occurred_at para READ. Si el tema no es una entidad, se retiene en la proposición y owner queda null. Null no permite distinguir ausencia de owner de owner no representable: límite deliberado. Esta fase solo evalúa preservación semántica en texto y referencias por revisión humana, NO equivalencia de transferencia estructurada de alcance ni owner a Core. Antes de integrar, habrá que demostrar suficiencia del consumidor o revisar el contrato de manera separada. No se crean validadores nuevos.

## Huella final y revisión

- V2 final: 9249 bytes; SHA-256 `e171fed15cf8b3031319992d9dc2f3d97eea51e4750fae5d642b1154d5336d9a`.
- V1 intacto: SHA-256 `80e9b11505c228799510aade925c9c865f5874feb30b6d795078e28ecd898b2f` y 24 respuestas guardadas.
- Schema idéntico: SHA-256 `51c31b8a4f283ca3c0ee9b71486e0fe49ec17ed6028292b94ef3805d46ff236f`.
- Generality independiente re-review: PASS para experimento aislado de prompt, tras reparar alcance temporal y documentar owner no representable. Sin ejemplos de batería, cambios a NoteSchema, puertas nuevas ni llamadas de proveedor. No implica equivalencia estructurada downstream.
- Tests offline focalizados: 24/24 PASS usando entorno provider-gates existente; `git diff --check` PASS. El nuevo test verifica que el único cambio en el payload al cambiar prompt es instructions. No mide comprensión real de Luna.
- Próxima comparación: 24 llamadas reales con el mismo modelo, esfuerzo, fecha y lotes, una vez revisado por usuario; no ejecutadas durante este diseño.
