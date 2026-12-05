## Recomendación

El cambio mínimo es ampliar la proyección semántica derivada de cada nota con sus **facts entrantes actuales**, y usarla al reconstruir los dos índices existentes:

- `SemanticEntityIndex` debe incluir esos facts en el texto que MiniLM puntúa. Hoy `build_semantic_retrieval_text` en [semantic.py](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/odyssey_core/semantic.py:175) solo proyecta identidad, metadatos y cuerpo propio. La resolución recorta candidatos antes de consultar Luna, así que añadir backlinks después no permite recuperar un destino que quedó fuera del Top-K.
- `ContextIndex` debe puntuar la misma evidencia entrante antes de elegir notas. Hoy `get_context` selecciona notas primero y `_related_context_items` añade facts relacionados después, en [context.py](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/odyssey_core/context.py:971). Eso ayuda a contextualizar una nota ya recuperada, pero no a encontrarla por un fact que solo vive en otra nota.

Reutilizaría `RelationshipEvidenceProjector` para obtener facts canónicos, validados y con wikilink resuelto. La proyección de búsqueda podría hacer que el contenido de cada target sea semánticamente recuperable por su evidencia entrante, pero guardaría y expondría cada fact con su **nota fuente, locator y dirección entrante**. El fact seguiría almacenado una sola vez en Markdown, bajo su propietario. La proyección sirve para ranking; no convierte el fact en contenido propio del destino.

No añadiría un índice o servicio. Los índices SQLite actuales ya son rebuildables y el runtime los reconstruye en [composition.py](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/odyssey_runtime/composition.py:1266). Incluir la proyección derivada en esos rebuilds mantiene la frescura: cambiar o quitar un enlace, editar o borrar una fuente, o cambiar de destino se refleja al reconstruir desde Markdown. El proyector actual relee Markdown y vuelve a validar enlaces, pero está fuera del Top-K de MiniLM; su API `project_entity_evidence_candidates` ya ofrece facts acotados por fuente y procedencia.

La ruta común debería quedar así para READ y WRITE: el mismo texto de consulta recupera notas con contenido propio o entrante; la resolución exacta/MiniLM/contextual aplica sus restricciones existentes al conjunto recuperado. Hoy `write_target.py` activa expansión relacional opcional, mientras el READ singular de `application.py` no; esa expansión ocurre después de candidatos iniciales. La proyección de backlinks antes del ranking elimina la dependencia de ese flag para la recuperación ordinaria. La expansión relacional puede seguir aportando evidencia para desambiguar cuando haga falta, sin obligar a resolver primero un ancla ni a buscar todo el vault con Luna.

## Relevancia y procedencia

La proyección debe indexar **facts visibles y enlazados**, no volcar notas origen completas. Un backlink no demuestra que todo lo dicho en la fuente describa al destino. Mantendría el cuerpo propio como evidencia directa y los facts entrantes como evidencia separada, con procedencia y rol conservados. Las listas finales de candidatos y contexto seguirían sujetas a los límites explícitos existentes; solo cambia qué puede competir en el ranking inicial.

Para la recuperación contextual, los facts entrantes deben competir con el contenido propio en el ranking previo al Top-K, y el paquete final debe conservar los límites actuales de elementos y de evidencia relacionada. Así se puede recuperar un target por una relación expresada en otro sitio sin enviar al modelo el vault entero. El razonador contextual seguiría recibiendo únicamente los candidatos recuperados y su evidencia actual.

## Contratos de etapa 2: existentes y propuesta mínima

**Ya existe:** `SelectionCriteria` expresa entidad, consulta, tipo, filtros, alcance de enlaces, self, referencia relacional, conjunto y ámbito de fecha. `KnowledgeUnit` expresa target, intención, propiedades, tags, facts, referencias, cardinalidad, tipo destino, lookup-only y fecha de ocurrencia. `SemanticWriteIntent` y `compile_semantic_write` ya bajan una intención semántica al `WriteAction` validado por Core. No hace falta pedirle a Luna que produzca índices, paths, UUIDs, decisiones técnicas de búsqueda, backlinks calculados o instrucciones de persistencia.

**Propuesta mínima para IA2:** conservar la operación semántica y los datos que las APIs existentes necesitan: READ o WRITE; proposición/fact íntegro; referencias con mención y rol; intención; owner/destino semántico cuando corresponda; fecha de ocurrencia si se interpreta; y criterios de selección, filtros o propiedades solo si la solicitud los requiere. Para WRITE, la salida puede bajar a los facts y referencias que ya acepta `SemanticWriteIntent`; Core conserva compilación, resolución, actor, NoteSchema, autorización, preflight, links e idempotencia. Para READ, los criterios existentes alimentan `get_context` y el mismo recuperador puede devolver contenido y backlinks con procedencia. Las identidades faltantes o ambiguas no se convierten por sí mismas en permisos de creación.

Esto es una adaptación propuesta del contrato existente, no una salida IA2 ya implementada ni un nuevo esquema aprobado.

## Prueba sintética offline focal

Antes de volver a los frozen45, prepararía una prueba aislada con NoteSchema de tests y sin Luna:

1. Una persona con nota vacía, enlazada por una nota fuente que contiene un fact distintivo.
2. Una consulta cuyo vocabulario aparece en ese fact, pero no en el nombre ni cuerpo propio de la persona; limitar el Top-K para demostrar que la persona entra antes del recorte tanto en `SemanticEntityIndex` como en `ContextIndex`.
3. Ejecutar el mismo caso por READ y por el camino común de resolución usado por WRITE, con embedder determinista; verificar que la evidencia contextual conserva fact, source ID/path, locator y dirección.
4. Comprobar que el fact no aparece en el Markdown del target.
5. Editar el fact, retirar el wikilink, borrar o marcar como borrada la fuente y reconstruir; verificar que la evidencia anterior deja de recuperar el target. Añadir un nuevo backlink y reconstruir para verificar la dirección inversa.
6. Incluir varias fuentes y facts irrelevantes para confirmar que el ranking/contexto permanece acotado y que no se incorpora el cuerpo completo de una fuente.

Después de observar esa prueba y revisar el diff, el paso siguiente sería correr las 45 fixtures congeladas sin volver a llamar V4, auditando equivalencia semántica y efectos de READ/WRITE; no anunciaría PASS físico ni certificación hasta tener esa evidencia. Esta respuesta es revisión de código y propuesta: no ejecuté tests, proveedor ni runtime, y no escribí archivos.
