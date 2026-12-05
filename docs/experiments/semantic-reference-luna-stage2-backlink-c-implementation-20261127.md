# Backlinks compartidos y variante C del resolver — 27/11/2026

## Alcance y preservación

Implementación experimental solo en este worktree. Aplica la variante C aprobada: el contexto de Luna contextual es exactamente la descripción natural V4 de la referencia; el prompt conserva íntegro el texto contextual legado y añade las dos aclaraciones generales del recibo C. Se mantienen el contrato de respuesta, gpt-5.6-luna, esfuerzo medium, límite de 512 tokens, NoteSchema, V4 y el camino exacto/SELF. No se llama V4, no se escribe en bóvedas, no se ejecuta IA2 ni se despliega producto.

El prompt legado está conservado como `_LEGACY_SYSTEM_INSTRUCTIONS` en `odyssey_core/contextual.py`. Los prompts y entradas efectivos históricos de la ablación, incluidas las 46 llamadas baseline y sus hashes del manifest, siguen en `docs/experiments/results/contextual-ablation-20261127/`. Los recibos originales de recuperación siguen en `docs/experiments/results/live-resolution-v4-20261127/`; no se reescribieron.

Hashes congelados comprobados por el arnés:

- V4 original: `222e42f329cf92a93390b9fe37631123ec9b94e8565b18c630846136642dbd63`.
- Entradas originales de 45 casos: `9134f80322f3f7b600c559ecf4b23a6e8e0db22c1387e85de9c3555070a914c4`.
- Receipts de recuperación baseline cargados: 45 casos y 46 decisiones contextuales.
- Manifiesto calculado de recibos originales de recuperación: `cf894a2303b1c74440e587c96d763b2308b65a4ce4e95e970d1dc5ec8f1801c9`.
- SHA-256 de instrucciones de sistema legado: `a244729c877cf9c63fa4c55237a71ffa8c59a06ccb27fa6dea3fdc50acf010b3`.
- SHA-256 del prompt C efectivo: `d2b2a6360664637063bf6e7d506596cf593c0e5cd23c1e59eea1280dec992b34`.

## Recuperación entrante

`RelationshipEvidenceProjector` ahora construye una proyección entrante reutilizable para el snapshot Markdown actual. Cada índice limita por nota destino la evidencia a 32 facts y 12 000 caracteres, conserva locator, source ID/path, dirección y fact canónico, y no copia contenido a Markdown.

Los embeddings de facts entrantes se almacenan junto a los embeddings propios, dentro de los dos SQLite existentes. El ranking compara la consulta contra ambos y usa la mayor similitud de cada nota antes del Top-K. El texto vectorial conserva fuente y tipo semánticos; path y locator permanecen como procedencia, sin añadirse al vector. No se añadió un índice o servicio separado. `ContextIndex` también conserva la proyección en su texto lexical, que la búsqueda local de Notes ya consume. El paquete contextual vuelve a proyectar facts actuales y expone la fuente real, dirección y contenido acotado. La evidencia relacional entregada a Luna contextual también queda limitada a 32 facts y 12 000 caracteres por candidato, con locator/path; esa cota no limita la expansión de candidatos.

El formato del `ContextIndex` sube de 4 a 5; el formato del `SemanticEntityIndex`, de 1 a 2. Los rebuilds desde Markdown eliminan facts al editar, retirar el enlace o borrar la nota fuente. El runtime ya reconstruye ambos índices tras mutaciones exitosas.

El replay A/B/C conserva su baseline separado: `contextual_ablation.py` vuelve a establecer explícitamente el prompt legado antes de aplicar las variantes, aunque el prompt activo sea C. Los recibos existentes no se editaron.

## Comprobaciones observadas

- Invocaciones directas de los tests focales: ranking semántico antes de Top-K y lifecycle; ranking contextual con destino vacío y procedencia; búsqueda local Notes por backlink; addendum C; exact match; SELF autenticado; y proyección entrante grande del `RelationshipEvidenceProjector`.
- Prueba focal adicional: 40 backlinks al mismo destino; Luna contextual recibió 32 facts, con origen/path/locator, dentro de 12 000 caracteres.
- MiniLM real local (`sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`, FastEmbed 0.7.3, caché local): con destino vacío y 12 distractores, el destino quedó en rango 1 para `SemanticEntityIndex` y `ContextIndex`. La resolución Core existente, con MiniLM real y reasoner determinista, recuperó el destino antes del Top-K y entregó a la etapa contextual el fact con procedencia entrante. La prueba no llamó proveedor.
- Se confirmó que `read_frozen()` conserva 45 casos V4 y que los recibos originales cargan 45 casos/46 llamadas.
- `compileall` y `git diff --check` pasan.
- El venv autorizado no tiene `pytest`; por eso los casos focales se invocaron directamente y esto no se declara como suite pytest completa.

Una primera prueba local con MiniLM mostró que concatenar el backlink al texto propio diluía la señal: el destino no entraba al Top-10 frente a 12 notas vacías. Se conservó ese hallazgo y se cambió al ranking de embeddings separados dentro de los mismos índices. La comprobación real posterior recuperó el destino en rango 1. Esto valida el fixture de recuperación descrito; no demuestra calidad estadística, todos los 45 casos ni certificación end-to-end.

## Batería live pendiente

Está preparado un runner nuevo que carga el baseline original y añade por referencia comparación de candidatos originales frente a candidatos recuperados por C, decisiones contextuales, cambios de conjunto vs. selección, prompts/entradas efectivos, tokens, tiempos y errores. Usa el Core real, MiniLM local y fixtures temporales originales. La batería live completa aún no se ha iniciado; no hay delta nuevo del ledger. La auditoría Generality read-only independiente del estado corregido concluyó PASS: replay legacy explícito, evidencia contextual limitada y con procedencia, sin ramas por frase/idioma/nombre/orden ni especialización por tipo ordinario. El límite significa que evidencia posterior al máximo de 32 facts o 12 000 caracteres por candidato no llega a la selección contextual.

La ejecución debe usar el launcher oficial existente, lotes de hasta cinco referencias y un directorio nuevo bajo `docs/experiments/results/live-resolution-c-backlinks-20261127/`. El intento autorizado del primer lote `N01,N02` se detuvo en `guard.install()` antes de cualquier llamada al proveedor: `os.chmod(.../receipts, 0o700)` devolvió `OSError: [Errno 30] Read-only file system`. No se alteraron permisos ni se usó otro transporte; el directorio vacío que el runner había creado se retiró. El ledger permaneció en 3.659553 USD disponibles, 2.25 USD retenidos, 4079 reservas y 4070 liquidaciones. La corrida de 45 queda pendiente de ejecutar el launcher oficial fuera de este sandbox. La evaluación de resultados semánticos queda para después de completar los 45 casos; no se corrige código durante esa batería.
