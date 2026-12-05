# Laboratorio de referencias semánticas — 26/11/2026

**Autoridad y alcance.** Experimento autorizado expresamente por el usuario el 26/11/2026, solo en la copia aislada `odyssey-semantic-reference-lab-20261126`, rama `experiment/semantic-reference-lab-20261126`. El fingerprint inicial es el commit `de50c191ab4a53c69eeda11e1b245450531dca8a`, copia declarada fiel del estado de trabajo real (incluidos sus cambios originarios sin commit). El 27/11/2026 el usuario autorizó expresamente la **Fase 1B aislada**: prompt fijo compacto y comparación con Luna real dedicada exclusivamente a interpretación semántica/JSON. La autorización no cambia el producto, no autoriza migración ni tocar la rama fuente o DEV/PROD; las llamadas permitidas requieren el guard sintético vigente y se ejecutarán solo tras revisión del usuario. No ejecutar proveedor durante la preparación del harness.

Este es el **único documento autoritativo del experimento**. Las instrucciones y skills enlazan aquí en forma breve. El MVP anterior sigue siendo referencia de solo lectura. Esta prueba no reemplaza ADR 0010, no altera su plan, no reemplaza ni certifica los 45 casos, y no presenta una capacidad de producto. Las decisiones de integración y evolución de producto siguen sin tomarse.

## Objetivo e hipótesis falsable

Evaluar si una interpretación Luna puede expresarse con una interfaz pequeña y semántica —intención, proposición íntegra, referencias descriptivas y fecha/owner opcionales— dejando las identidades canónicas al resolvedor existente y las autorizaciones/materialización a Core.

**Hipótesis:** frente al contrato actual, una propuesta compacta permite conservar proposición, polaridad, atribución, modalidad, owner, fecha y contexto relacional, y entrega referencias al mismo resolvedor exacto/NoteSchema/propiedades/MiniLM/relaciones/contextual con contexto suficiente; el resultado no autoriza escritura si falta una identidad, existe ambigüedad o la verificación de actor falla. La hipótesis queda refutada si al reducir el contrato se pierde sistemáticamente evidencia necesaria, si el resolvedor existente no puede consumirlo sin una ruta duplicada o heurísticas por wording/tipo, o si aparecen autorizaciones falsas.

La salida estructurada es un medio de comunicación, no un oráculo textual. Evaluar equivalencia por significado y efectos de etapas, no por igualdad de JSON, nombre de campo, orden de claves o redacción. Fase 1B congela antes de llamadas la selección histórica de ocho casos y cuatro controles, los criterios humanos, prompt y schema en [comparación real de Luna](semantic-reference-luna-real-comparison-20261127.md). La comparación sigue pendiente hasta completar las llamadas autorizadas y revisar sus salidas.

## Qué se probó antes y qué no

La auditoría independiente read-only en `/tmp/odyssey-semantic-lab-impact-codex-20261126.txt` examinó el árbol original de Odyssey con HEAD `11e48f25` y sus cambios locales. Encontró antecedentes en Phase 16/16.5 y frontend semántico v1–v8: Luna describía targets/referencias y Core los compilaba/resolvía; v8 registró 12/13 y una degradación SWR07 en alcance relacional. Es evidencia histórica de etapas parciales, no certificación de este contrato compacto ni del árbol experimental. La auditoría tampoco ejecutó pruebas.

El árbol actual ya tiene abstracciones semánticas: `SemanticWriteIntent` en `odyssey_core/semantic_write.py`; `KnowledgeReference`, `KnowledgeUnit` y `WriteAction` en `request_planning.py`; `resolve_existing_entity` en `resolution.py`; y `preflight_write_action` / preflight relacional en `reference_preflight.py`. El resolvedor ya combina coincidencia exacta, candidatos locales tipados, MiniLM, evidencia relacional y una decisión contextual; no crea ni escribe. El preflight es una frontera Core de no escritura que prepara targets. Por eso el prototipo no presume que la novedad sea “IA semántica → Core”, ni crea otra implementación de esas capacidades. La pregunta nueva y aún no probada es si la interfaz compacta conserva evidencia suficiente en la huella `de50c191` y si puede conectarse sin adaptar Core al wording.

## Fronteras contractuales

- La IA propone significado, una proposición completa y referencias descritas. No elige ruta, ID, selector técnico, índice, flag de búsqueda, existencia ni decisión CREATE/UPDATE.
- Cada referencia se entrega al resolvedor ya existente, junto con descripción y contexto. En una integración futura, el adaptador debe invocar `resolve_existing_entity` (y las capacidades de propiedad/relaciones que correspondan), no implementar ranking ni resolución paralelos.
- Core reconstruye el contrato interno, vuelve a validar NoteSchema, identidad, actor, autorización, fecha, ambigüedad, enlaces, atomicidad e idempotencia antes de permitir escritura. El prototipo no rebaja las validaciones productivas.
- Ninguna identidad irresuelta equivale a creación. `RESOLVED` requiere identidad canónica actual elegida por el resolvedor; ambigüedad es terminal para la escritura propuesta.
- No se instala un validator gate nuevo. El código de prueba verifica únicamente forma mínima, marcadores íntegros y condiciones de abstención de este harness offline.

## Interfaz experimental mínima

La propuesta inicial admite: `intent`; `proposition` íntegra; `references` de tamaño N arbitrario; y `occurred_at` y `owner` semántico opcionales. Cada referencia lleva `mention` identificable y `description`; puede añadir `type_hint` opcional con `type_hint_source` (`explicit` o `inferred`), contexto de relación y/o evidencia opcional. La relación puede estar descrita en la proposición/referencia o como evidencia anidada. Los nombres aquí sirven de orientación al harness, no fijan un JSON Schema rígido ni un orden de campos.

No se exige lista de tipos, cantidad o posición de referencias. El `type_hint` explícito es evidencia de clasificación declarada; el inferido es una sugerencia incierta. Ambos se pasan como evidencia al resolvedor/contrato de esquema; ninguno es instrucción de selector ni permiso de creación. Tipo ordinario desconocido o futuro no dispara rama de código. El recurso gestionado por aplicación (Calendar hoy) conserva su contrato legítimo aparte.

Owner expresa quién semánticamente posee el conocimiento, no quién habla ni quién aparece primero. Fecha de ocurrencia no es fecha de captura. El resolvedor debe recibir ambas cuando sean relevantes sin que el adaptador las reinterprete.

La proposición conserva su texto/estructura semántica completa a través de la evaluación. Los IDs canónicos se registran como bindings laterales; no se reescribe la proposición con sustituciones destructivas. Un consumidor posterior puede construir una representación interna con referencias enlazadas, pero Core debe comprobar que la sustitución preserva negación, atribución, modalidad, relaciones y alcance.

SELF no se deduce de “yo”, pronombres, nombres o strings. Solo se considera si la interpretación lo declara; la frontera Core verifica ese claim usando el actor autenticado. Un actor ausente o claim no verificado impide autorización. Un SELF no declarado no se agrega.

Relaciones dependientes y referencias anidadas permanecen en la descripción/evidencia enviada al resolver. Backlinks solo pueden afirmarse tras materialización de wikilinks reales y lectura de las notas destino. Esta fase no genera enlaces ni backlinks: sería falso reportarlos como resueltos.

## Alternativas consideradas y minimalismo

1. **Conservar el contrato completo actual:** mantiene campos explícitos de partes, selecciones, identidad, operación, filtros y relaciones. Es una base contractual madura, pero no responde si el intérprete necesita emitir tantos detalles antes de reutilizar resolución.
2. **Esquema discriminado por cada tipo ordinario:** descartado; duplica NoteSchema, aumenta acoplamiento y favorece ramas por tipo. Los tipos deben venir del esquema inyectado.
3. **IDs, paths, target indexes, flags y CREATE/UPDATE decididos por Luna:** descartado; cruza la frontera de autoridad y anticipa la búsqueda.
4. **Resolutor experimental paralelo o clasificador de frases:** descartado; duplicaría exact/NoteSchema/propiedades/MiniLM/relaciones/contextual y sería frágil ante idioma, paráfrasis y cambios de esquema.
5. **Interfaz propuesta + adaptador delgado inyectable:** seleccionada para fase offline porque permite medir suficiencia y trazabilidad sin tocar producto. Su coste es que no demuestra compatibilidad real hasta conectarse al resolvedor y Core existentes.

No se añade JSON Schema gigante, oneOf por tipo ordinario, plantilla dependiente del orden ni un gate textual. La validación mínima rechaza campos estructurales ausentes, referencias sin marcador, marcadores duplicados, resultados desconocidos y `RESOLVED` sin ID. No juzga wording, idioma, tipo común ni número/orden de referencias.

## Alcance y límites de esta fase

Fase 1 original es código offline aislado que acepta JSON proporcionado por el intérprete del test/invocador; no se acopla a Core ni escribe notas. La Fase 1B añade un prompt experimental congelado y un cliente aislado de Responses API que conserva JSON crudo, uso, tiempos, outcomes y hashes en JSONL; su salida no se procesa con Core, resolvedor, runtime, vault ni escritura Markdown. No se importa `odyssey_core`. El resolver del harness original sigue siendo una dependencia inyectada de prueba; **no invoca físicamente `resolve_existing_entity`**, no consulta MiniLM ni el índice, y no resuelve backlinks. Por ello `RESOLVER_REPORTED_MATCHES` significa únicamente que el stub inyectado devolvió identidades y que el harness retuvo la propuesta; `write_authorized` es siempre falso. Ni identidad real ni autorización de escritura quedan demostradas. La comparación Luna real permanece pendiente hasta que el asistente la ejecute con el guard después de revisar prompt, schema y presupuesto.

La fase 2, si se autoriza aparte, puede añadir un adaptador thin que reciba dependencias productivas inyectadas y delegue al resolvedor existente en almacenamiento sintético offline. No debe crear índices, ranking, fallback ni validación de identidad propia. La fase 3 requeriría autorización separada para integración CLEANROOM/UI→n8n→proveedor real si aplica→Markdown/Git→reload/replay; esta solicitud excluye expresamente esa ejecución.

## Preservación y métricas

Registrar métricas por etapa, sin convertir umbrales en oráculos rígidos:

- **Interpretación:** cobertura de proposición completa, owner/fecha, referencias y evidencia; omisiones, afirmaciones añadidas, inversión de polaridad, pérdida de modalidad/atribución; equivalencia entre traducciones/paráfrasis y sensibilidad al orden.
- **Enrutamiento al resolver:** referencias presentadas, descripción/contexto retenidos, hints explícitos/inferidos, evidencia relacional disponible y datos de owner/fecha; ninguna decisión técnica aportada por intérprete.
- **Resolución:** exactitud por exact/propiedad/MiniLM/contextual, unresolved, ambigüedad, candidatos descartados y fallos; no llamar `RESOLVED` a identidad ausente.
- **Autorización/Core:** actor SELF validado, NoteSchema vigente, permisos, propietario y fecha verificados, cero escritura para ambiguo/no resuelto/no autorizado.
- **Efectos físicos futuro:** facts en owner correcto, enlaces salientes/backlinks comprobados en contenido Markdown, atomicidad, Git, reload, índice y replay.

La evaluación compara semántica y efectos esperados por revisión, con un conjunto de casos separado del holdout inédito. Los tests del harness prueban invariantes estructurales, no la comprensión de Luna. No contienen ni reconstruyen frases reservadas para certificación.

## Gates progresivos de evaluación

Los gates son revisiones de evidencia y riesgo, no validadores automáticos ni conteos de frases.

1. **Fase 1 — harness offline:** comprobar que los datos se conservan y las dependencias inyectadas observan contexto. Corregir solo defectos del prototipo encontrados en este pase; no afirmar resolución física.
2. **Fase 2 — integración sintética offline (requiere decisión posterior):** mismo esquema/vault sintéticos antes y después; resolver por el pipeline productivo existente; comparar contrato amplio/compacto con entradas adjudicadas independientes; confirmar que lo irresuelto/ambiguo no escribe y que Core reconstruye el significado. Revisar Generality y calidad del diff.
3. **Fase 3 — E2E CLEANROOM (autorización separada):** únicamente tras decisión del usuario y gate de pruebas aplicable; congelar huella/casos, ejecutar entrada original a persistencia/indexación/reload/replay y separar PASS funcional, auditoría y certificación. Ningún resultado de fase 1/2 sustituye esto.

Avanzar requiere evidencia suficientemente diversa, ausencia de escrituras indebidas en la etapa correspondiente, compatibilidad genérica con tipos de schema no vistos y explicación de regresiones frente al contrato vigente. No hay porcentaje mínimo universal ni éxito textual que obligue a avanzar.

## Riesgos, rollback y decisiones abiertas

Riesgos: descripción demasiado libre puede degradar recuperación; proposición íntegra más referencias puede duplicar contexto y coste; referencias repetidas o co-referentes pueden necesitar identidad de mención separada; resolver cada referencia sin una transacción de snapshot puede observar estado distinto; las relaciones pueden perder alcance si no se conserva evidencia de backlinks; el owner puede necesitar su propia resolución semántica; una propuesta compacta puede ocultar diferencias entre identificación por propiedad y valor nuevo. Todos deben evaluarse antes de integración.

Rollback del experimento: retirar únicamente el paquete `experiments/semantic_reference_lab/`, su test y este documento/enlaces si la hipótesis se refuta o se cancela. No hay migración de datos ni cambio en producto que revertir. Si una fase futura modifica el árbol de producto, debe tener diff y decisión propios; rollback allí devuelve al contrato anterior sin alterar el registro de evidencia.

Decisiones explícitamente pendientes: suficiencia del contrato compacto bajo salidas reales; si owner es una referencia resuelta por la misma función; cómo preservar co-referencias con menciones iguales; comportamiento de más de un hecho; límites de fecha relativos y calendario gestionado; unión de relaciones; integración con `SemanticWriteIntent`; y cualquier cambio productivo. El prompt de Fase 1B no autoriza integración ni fija contrato productivo.

## Coste/complejidad comparada

El contrato actual expresa de forma tipada más decisiones semánticas y operativas antes de resolver: destino, intent, facts segmentados, referencias apuntadas, tipos/filtros, propiedades, tags, cardinalidad y fecha, además del esquema dinámico y lowering/preflight. Esto ofrece garantías explícitas pero aumenta superficie del JSON/schema, código de decodificación y mantenimiento de equivalencias. La alternativa reduce la obligación del intérprete a conservar proposición/referencias y delega decisiones posteriores; el código del harness es menor, pero la carga no desaparece: pasa a recuperación contextual/Core y aumenta el riesgo de descripciones insuficientes o evidencias perdidas. Aún no se midieron tokens, latencia, calidad, coste de resolución ni persistencia. Sin esos datos no se afirma ahorro neto ni superioridad.

## Huella y ejecución

Baseline de inicio: `de50c191ab4a53c69eeda11e1b245450531dca8a`, rama `experiment/semantic-reference-lab-20261126`. La auditoría fuente describe el estado original de Odyssey en `11e48f25` más 154 rutas afectadas y diffs locales; el usuario declara que el baseline del laboratorio copia íntegramente ese estado. La documentación no recalcula ni certifica esa equivalencia de contenido. Los cambios de este laboratorio se limitan a `experiments/semantic_reference_lab/`, `tests/experiments/test_semantic_reference_lab.py`, este documento y enlaces/instrucciones dentro de la copia.

No se usó proveedor, runtime, vault, NoteSchema productivo como autoridad de test, ni se escribió Markdown de notas. Las pruebas offline no son E2E.

## Revisión independiente del 26/11/2026 — precisión de estados

Tras la revisión Generality/Quality read-only, el estado `RESOLVER_REPORTED_MATCHES` significa solamente que el resolvedor inyectado no se abstuvo. **Jamás significa fidelidad semántica, referencia vinculada a la proposición, propietario/fecha validados, identidad comprobada por Core ni permiso de escritura.** En esta fase `write_authorized=False` y `blocks_write=True` siempre. Una propuesta puede contener marcadores sin vínculo, owner arbitrario, fecha omitida o referencias anidadas aún no consultadas; el harness conserva esos datos, no los valida contra la verdad del mensaje. No se añadieron validadores de frase para ocultar el problema: estas garantías pertenecen a los experimentos posteriores con IA, resolvedor y Core reales.

## Evidencia independiente y reproducibilidad

- Auditoría previa de impacto (Codex, read-only): [informe de impacto](semantic-reference-lab-impact-audit-20261126.md).
- Auditoría independiente posterior de Generality/Quality/Testing: [informe de calidad](semantic-reference-lab-quality-review-20261126.md). Su veredicto es base útil para el harness, no demostración de fidelidad de Luna ni del resolver de Core.
- Inventario de fuente y hashes: [manifest de origen](semantic-reference-lab-source-manifest-20261126.json). Los 4 archivos de código/test sin rastrear en el checkout original se conservaron dentro de la rama experimental en el commit complementario `b34fcf77`, después del baseline de cambios rastreados `de50c191`. Las evidencias históricas no rastreadas permanecen consultables, pero no se incorporan a commits del experimento.
- QA corrigió el estado engañoso de preparación: una respuesta `RESOLVER_REPORTED_MATCHES` **solo** indica que el stub no se abstuvo. `write_authorized=False` y `blocks_write=True` en TODOS los resultados. Los marcadores no vinculados, owner/fecha faltantes y referencias anidadas aún no verificadas son límites conocidos; no añadimos una regla lingüística para simular que están solucionados. Las 18 pruebas de estructura no son una prueba de calidad de interpretación.

## Decisión del usuario — 27/11/2026 18:00 CET: cierre interpretación V4

El usuario da por concluida la primera etapa y aprueba las 45/45 interpretaciones originales, tras adjudicar N10/N14/N27 y aceptar owner orientativo en ocurrencias fechadas. Esta aprobación es semántica y humana, no certificación física ni garantía estadística. Congelar `experiments/semantic_reference_lab/first_luna_prompt_v4.txt` SHA-256 `09689ccc61597165eda5b5467205ac9b7a3590e470143c5667a9954171f11e7b`, schema minimal SHA `f66c5a686d0dc67dc5b262b6b1cd7da6f6b419c44127474a8b4db81505ece9aa`, Luna low, reloj fijo; 45 recibos `results/luna-v4-low-original45-live-20261127.jsonl` SHA `222e42f329cf92a93390b9fe37631123ec9b94e8565b18c630846136642dbd63`. 85 referencias, 6 SELF, 41 WRITE/4 READ; 8 fechas correctas. Conservar recibos y adjudicaciones previas.

Siguiente etapa autorizada para diseño: delimitar resolución y preparación de operación reutilizando el buscador y Core existentes. No exigir Calendar ni decisiones de almacenamiento a V4. Owner es evidencia/sugerencia semántica, no destino vinculante; distinguir acontecimiento cotidiano fechado de conocimiento sobre una entidad que contiene una fecha. Reutilizar los 45 resultados congelados sin volver a llamar V4. No migrar producto ni ejecutar escritura física ni nuevos proveedores hasta definir y revisar el contrato de la segunda etapa. Ver [diseño fase 2](semantic-reference-luna-stage2-design-20261127.md).
