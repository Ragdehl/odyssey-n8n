# ADR 0011 — Responsabilidades de etapas y método

**Estado:** decisiones vigentes y snapshot de implementación para la base `e58668410dd5bf132a59d476f2d35a7e9f70cd3e` (17-12-2026). Esta ADR define autoridad arquitectónica; el contrato MVP y NoteSchema definen producto. Una decisión aprobada no demuestra integración, y un plan en proceso no demuestra efecto físico.

## Autoridad, límites y archivo histórico

Prevalece la decisión explícita más reciente del usuario. ADR 0010 conserva solo lo no sustituido: no reintroducir Router/E3; descomponer mensajes complejos en peticiones simples secuenciales. Su gate previo de holdouts y orden fijo de Apps fueron sustituidos: los holdouts nuevos se reservan al E2E final.

La IA interpreta significado; Core ejecuta herramientas y contratos. No especializar por frase, verbo, idioma, orden gramatical, ejemplo o tipo ordinario de nota. La especialización aprobada se limita a contratos de Apps Odyssey (Calendar hoy). No inventar defaults semánticos ni interpretar omisión como negación.

El registro previo completo se conserva en Git: commit fuente `e58668410dd5bf132a59d476f2d35a7e9f70cd3e`, blob ADR `08847e7d33875a14eeec41a1ddcf4927e6f8d3d6`. Consultar con `git show e58668410dd5bf132a59d476f2d35a7e9f70cd3e:docs/decisions/0011-stage-responsibilities-and-methodology.md`; el detalle de campañas sigue en sus informes, sin elevar su estado por copiarlo aquí.

## Contratos y responsabilidad de etapas

| Etapa | Contrato vigente | Consumidor/límite |
|---|---|---|
| **Hermes (histórico: Luna)** | Interpretar proposición fiel, referencias y `explanation`. `self_claim` identifica solo la referencia que es SELF; SELF y entidades relacionadas permanecen separadas. | Atlas/Gaia, Polaris/Nova, Vesta y READ consumen referencias según su contrato. No decide operación. Se conservan IDs, modelos y evidencia históricos `luna`. |
| **Atom** | Separar unidades; cada una lleva `fact` nullable e `instructions[]`; incluir contexto recuperable, sin normalizar fechas ni inventar contenido. | No decide operación, intención ni entidades. Criterios de búsqueda no se vuelven hechos. |
| **Orfeo** | Elegir operación autorizada y dependencias por unidad; ordenar y paralelizar solo cuando sea seguro. | Usa capacidades/composiciones existentes; no obtiene herramientas o permisos nuevos ni reinterpreta otras etapas. |
| **Polaris** | Elegir destino para cada afirmación factual independiente, después de comprobar si aplica Calendar. Respetar destino explícito compatible; Calendar exige día exacto de ocurrencia respaldado por Kronos. Para nota ordinaria usa la primera entidad individual propietaria con binding usable, incluido el sujeto implícito SELF. | Un colectivo puede ser destino provisional si el predicado se cumple independientemente para cada miembro; una relación compartida/colectiva conserva un único propietario. Distribuye solo hechos predicables por separado. Core resuelve bindings después de Atlas; ausencia de destino seguro no se suple con otro propietario. |
| **Nova Facts** | Redactar facts fieles por alcance/destino recibido; no escoger destino, crear identidades ni propiedades. | Core materializa propuesta. En distribución aprobada redacta un fact por propietario confirmado; en scopes independientes no duplica la afirmación primaria ni convierte criterios de búsqueda en hechos. |
| **Atenea** | Orientación de tipo/candidatos bajo NoteSchema. | Orienta búsqueda/resolución; no clasifica irreversiblemente ni sobreescribe el tipo real encontrado por Atlas. |
| **Atlas** | Búsqueda/retrieval y evidencia de notas/candidatos para READ/WRITE. | No sintetiza la respuesta READ ni convierte valores nuevos en requisitos de identidad. Usa servicios existentes y fixtures sintéticas al evaluar. |
| **Gaia** | Resolver identidad, referencias y creación auxiliar permitida según mención, NoteSchema, evidencia y permisos. | No inventa identidades confirmadas ni enlaces. Una referencia incierta puede seguir pendiente si el fact tiene destino seguro. |
| **Vesta Properties** | Interpretar propiedades afirmadas, criterios de búsqueda y contexto según su prompt/contrato; conservar la diferencia entre estado actual e historial factual de Nova. | No convertir una descripción identificativa en hecho ni fabricar enriquecimiento. WRITE integrado: Medium, máximo 4096 tokens de salida; otras rutas conservan sus settings. No declarar estabilidad universal. |
| **Kronos** | Interpretar evidencia temporal y expresiones. | Diseño/caller deben distinguirse del producto integrado; Calendar/Core calculan, validan y persisten fechas determinísticamente. |
| **Core/Writer** | Comprobar argumentos técnicos, identidad, permisos, esquema, integridad, coherencia, idempotencia y límites de mutación; ejecutar el efecto autorizado. | No juzga semántica de salida IA con validadores preventivos. No confirmar propuesta `planned` como escritura física. |
| **Apolo WRITE** | Revisar solicitud frente al delta Markdown preparado antes de publicación; señalar pérdidas materiales, contradicción o información no respaldada. | No muta almacenamiento. La frase de éxito solo se expone tras aceptación y commit efectivos. Revisar abajo límites de cobertura. |
| **READ / Apolo respuesta** | Atlas recupera evidencia de notas/backlinks; Apolo formula respuesta fiel a esa evidencia. | No inventa datos ni amplía herramientas o permisos. |

Cada respuesta IA incluye `explanation` superior breve, diagnóstica y basada en evidencia, incluso abstención, ausencia de fact, vacío o error semántico. Capturar input y raw/parsed output progresivamente. Es diagnóstico, no gate ni autoridad downstream.

Los outputs IA→IA son orientativos: no añadir validadores de output, duplicar restricciones del proveedor, corregir salidas con código ni fabricar defaults. Pasar una salida incompleta si su consumidor puede usarla. Core falla al ejecutar si falta un argumento indispensable; explanation ausente no bloquea. Mantener solo controles de seguridad, permisos, identidad, almacenamiento y ejecución coherente. Antes de cambiar output, describir consumidores directos/indirectos y separar código integrado de previsto.

## Propiedad, referencias y TRACS

- Hecho cotidiano ocurrido en una fecha: Calendar Day de ocurrencia cuando el contrato lo determine. Conocimiento sobre entidad: nota propietaria. La IA interpreta temporalidad; Core calcula/persiste conforme a contrato.
- SELF autenticado es contexto independiente de que participe semánticamente en el fact. Los tipos y propiedades elegibles son los del NoteSchema aplicable, no una lista fija. La base incluye project, document, person, task, event, location y calendar_day; la existencia de un tipo no implica una App gestionadora.
- `person.description` admite apariencia física. Profesión, residencia, actividades y otros hechos se guardan como facts o propiedades declaradas por su esquema; no reinterpretar ni borrar valores legacy sin plan explícito.
- Buscar identidad tipada existente antes de crear duplicado. Crear una identidad singular claramente tipada y permitida incluso si la nota auxiliar queda vacía; no inferir tipo, identidad o enlace ante ambigüedad o alias conflictivo.
- Una referencia pendiente no impide conservar un fact fiel si propietario, significado, permisos e integridad están determinados. Preservar mención/candidatos sin elegir ni afirmar resolución. Si falta destino seguro, aclarar antes del efecto. Aplica a todos los tipos del NoteSchema, incluidos tipos personalizados; no añade lógica específica por tipo.
- La mera ambigüedad no activa aclaración de Apolo si el destino es seguro: dejar etiqueta pendiente editable con candidatos, sin escoger identidad ni crear duplicado. La resolución reutiliza el selector existente.
- Grupos explícitos conservan alcance e integrantes; no exigir resolver el grupo cuando solo nombra a sus miembros. No inferir grupos de paréntesis. Edición permitida: resolver referencias pendientes y cambiar pertenencia explícita local con el editor existente; no sustituir etiquetas resueltas desde un fact ni alterar hechos/relaciones ajenos. Diseño UI aprobado (integración no afirmada): mención natural del grupo, integrantes desplegables, `×` por integrante y `+` dentro del grupo. Facts con propietarios distribuidos esperan contrato separado.
- Una unidad coherente puede materializarse como una WriteAction con varios archivos legítimos: nota propietaria y notas auxiliares vacías de identidad tipada, con enlaces/roles/metadata por fact. No duplicar el fact.
- Evaluar fidelidad, propiedad y efecto observable por consecuencias. Diferencias de frase, referencia secundaria pendiente o nota auxiliar permitida no son falsedad por sí solas. Son graves: información inventada, identidad/enlace equivocado, escritura fuera de alcance, pérdida material no informada, falso éxito o UI inutilizable. Distinguir plan, efecto parcial transparente y efecto físico.
- Por defecto facts append-only; una corrección histórica agrega fact. Una orden explícita de reemplazo o supresión exacta sigue las primitivas y permisos de mutación aprobados. No supresión global por coincidencia ni deduplicación semántica. Idempotencia de `request_id` es técnica, no reconciliación de facts.
- La división multifactual de alcances independientes y el answerer READ están integrados. No confundir tipos task/event con Apps gestionadoras Tasks/Events; capacidades adicionales requieren contrato y aprobación. Atenea guía conversacional tiene ruta propia distinta de la clasificación interna; no inferir nuevas capacidades por su existencia.

## Estado de implementación en la base indicada

Estado observado en código de `e5866841`; verificar de nuevo ante otro SHA. Esta lista es orientación de cambios, no certificación física.

- `SequentialWritePlanner` contiene rutas para Atom/Orfeo y la composición incluye `OperationQueue`; los callers existentes deben leerse en `odyssey_core/write_pipeline.py` y `odyssey_runtime/composition.py`. No deducir de la clase de cola que una instalación/entorno externo la use.
- Cola conversacional: recepción durable FIFO antes de Atom/Orfeo; preparar sin leer el vault y en paralelo al estar listas las entradas. Desde Atlas hasta efecto/visibilidad, READ y WRITE comparten un consumidor por espacio. Dependencias usan resultados reales; efecto incierto tras reinicio queda en atención/error, sin retry automático ni claim exactly-once. `RuntimeComposition` la conduce desde threads de petición, sin worker/broker separado; se espera un consumidor runtime por espacio. No se afirma fencing distribuido entre procesos.
- Las mutaciones tipadas del API Notes (`delete_fact`, `delete_note`, `edit_metadata`, `update_fact_reference`) no entran en FIFO; usan el lock del `RuntimeComposition` y refresco de índices de esa ruta. Las rutas Calendar inspeccionadas (`month`/`day`) son de lectura. La garantía de cola anterior aplica a la cadena conversacional, no a estas rutas.
- `RuntimeComposition` conecta el seam de revisión Apolo WRITE con el adaptador y el planner. Antes del commit expone el delta preparado. La reparación se limita a una unidad cardinalidad-uno y un intento; bulk no se replantea, y conflicto/cancelación/revisión no aceptada no anuncia éxito.
- DirectReplace/DirectDelete pueden usar PREPARE y revisión antes de publicar cuando el repositorio ofrece esa capacidad. DirectMove conserva su transacción anterior sin revisión Apolo; UI manual no usa ese callback. La atomicidad/crash-safety queda limitada por el journal/repositorio existentes; no afirmar cobertura completa ni ACID global.
- Hermes/Polaris/Nova y otras etapas conservan coexistencia de artefactos históricos e IDs `luna`. Revisar caller/modelo/prompt efectivo antes de afirmar adopción. No usar Sol como fallback de Hermes.
- Vesta WRITE usa Medium/4096 en el candidato desplegado. Casos focales mostraron variación: DISTRICT conservó amistad en texto sin propiedades; EVENT-NEW definitivo conservó parentescos en texto sin facts individuales. Limitaciones aceptadas; no inferir enrichment ni ajustar por caso.
- READ Atlas → Apolo y las rutas de respuesta a resultados cerrados existen; no se modificaron por la revisión Apolo WRITE. Contratos aprobados de Atom/Orfeo no autorizan proveedor/modelos, nuevas herramientas, permisos, NoteSchema o campañas físicas.
- La funcionalidad simple MVP y límites de escritura/lectura los define el [contrato MVP](../architecture/odyssey-core-note-mvp-contract.md); el NoteSchema de producto es `config/note-schema.json`. Tests usan `tests/fixtures/odyssey-test-note-schema.json`.

## Método de evaluación y seguridad

1. Una variable por iteración; usar casos y fixtures existentes. Evaluar la cadena real IA en proceso con adaptadores/prompts/modelos integrados y búsqueda Atlas real sobre datos sintéticos. Registrar trazas, revisar el primer límite causal y continuar la batería tras un error semántico.
2. No exigir runtime HTTP, n8n, navegador, Git/Writer físico, vault real, reload/replay ni preflight de esas superficies para evaluar IA. No crear runners, wrappers, validadores u oráculos auxiliares. Nuevos holdouts se reservan para E2E final.
3. La única campaña física integrada aislada UI→n8n→runtime→Markdown/Git→reload/replay corresponde al final, antes de DEV. Verificar efectos; distinguir etapa aislada, efecto físico, revisión y certificación de la misma huella.
4. Usar permisos, aislamiento y control económico nativo. No cambiar credenciales, cuenta, presupuesto o proveedor; detener ante rechazo de cuota/gasto, sin reintento para eludirlo. No acceder a datos reales ni ejecutar pruebas funcionales en DEV/PROD.
5. Una rama escritora por objetivo; elegir auditoría independiente por riesgo/hito. No ritualizar revisores ni crear gates. Al cambiar una IA, consultar `odyssey-prompt-design`; conservar semántica validada y revisar prompts efectivos/schemas por diff.

## Registro de cambios recientes y límites

- **30/11:** contratos globales de Hermes, Polaris, Nova separado, Atom y Orfeo; cola durable aprobada. Su aprobación fue de alcance, no evidencia de integración.
- **01–03/12:** separación fact/instrucción, explicación superior obligatoria, retirada de validadores entre IAs y del guard de gasto propio; uso de controles nativos OpenAI. No recuperar reservas/ledger antiguos.
- **09–11/12:** referencias pendientes se preservan cuando destino seguro; edición acotada de miembros de grupos; evaluar TRACS por consecuencias. No omitir permisos ni declarar éxito parcial como completo.
- **15–16/12:** Hermes nested references, Gaia, Polaris/Nova multifactual y Apolo WRITE integrados en DEV 14827319 (reconciliado como e5866841, mismo árbol). Backend: 353 tests, 7 subtests y casos físicos focales; limitaciones semánticas anteriores aceptadas. El usuario autorizó DEV sin certificar UI→n8n E2E por CLEANROOM no operativo. No extrapolar a cobertura universal ni PROD.

Para detalles, fuentes propietarias, casos y trazas, usar el [mapa normativo](../architecture/instruction-map-recovery.md), [contrato MVP](../architecture/odyssey-core-note-mvp-contract.md), NoteSchema o informe de campaña pertinente. Esta ADR no duplica el historial experimental.
