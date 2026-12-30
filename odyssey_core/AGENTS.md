# Core — instrucciones locales

Heredar `../AGENTS.md`, [ADR 0011](../docs/decisions/0011-stage-responsibilities-and-methodology.md) y el [contrato MVP](../docs/architecture/odyssey-core-note-mvp-contract.md). Norma común: [ejecución semántica genérica](../docs/architecture/generic-semantic-execution.md) — la IA interpreta, Core ejecuta; sin ramas por frase, verbo, idioma, orden o tipo ordinario; solo especialización por contrato de app gestionadora (`managed_by`).

Core es el único ejecutor de efectos: una sola puerta para NoteSchema, autorización, resolución, ID, wikilinks, revisiones/hash, Git, idempotencia por request y atomicidad. No juzga la semántica de las salidas IA ni añade validadores IA→IA.

- Búsqueda/identidad es capacidad reutilizable y separada de creación/escritura; resolver existente antes de crear.
- Una unidad coherente (incluidas varias afirmaciones o una distribución aprobada) se materializa en una sola WriteAction; un fact puede crear Calendar Day y notas auxiliares vacías tipadas. «Un fact» no equivale a «un archivo».
- Calendar Day es app-managed (ID determinista `date:YYYY-MM-DD`); no tratarlo como tipo ordinario ni escribir por defecto el hecho del día en la nota persona. La especialización vive en la frontera `managed_by`.
- Tipos, filtros y propiedades vienen del schema inyectado; no ramificar por `person`, `book`, `vehicle` ni ejemplos. `journal_entry`/`concept` están retirados del contrato activo.
- Mutaciones exactas (delete/replace/move de fact, soft-delete de nota) exigen locator e ID confirmados y revisión/hash; nunca por coincidencia textual. Ver «Propiedad, referencias y TRACS» en ADR 0011.
- Primero casos de identidad ausente/existente/ambigua, fecha relativa, replay y atomicidad; después cambiar el mecanismo existente.
