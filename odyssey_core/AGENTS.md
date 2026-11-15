# Core — instrucciones locales

**Norma arquitectónica obligatoria:** leer [ejecución semántica genérica](../docs/architecture/generic-semantic-execution.md). La IA interpreta significado y el código ejecuta herramientas y contratos; **prohibido** código por frase, verbo, idioma, posición/orden del sujeto o **tipo ordinario de nota**, incluso si los tests pasan. **Solo** especialización por contrato de app Odyssey gestionadora (Calendar hoy; Tasks/otras apps cuando se aprueben), jamás por texto. Auditoría de generalidad antes de aceptar.

Heredar `../AGENTS.md` y el [contrato MVP](../docs/architecture/odyssey-core-note-mvp-contract.md). Core tiene una sola puerta compartida para integridad de datos: NoteSchema, autorización, resolución, ID, wikilinks, revisiones, Git y deduplicación por request.

- Búsqueda/identidad es una capacidad reutilizable y separada de creación/escritura; resolver existente antes de crear.
- Un solo fact puede crear una nota Calendar Day y una o más notas auxiliares vacías tipadas que son requeridas para enlaces. **No** interpretar «0/1 fact» como «0/1 archivo».
- Calendar Day es app-managed (identidad determinista por fecha de evento); no tratarlo como tipo ordinario seleccionable ni escribir el hecho de hoy en la nota persona por defecto.
- Tipos ordinarios, filtros y propiedades vienen de schema inyectado. No añadir rama por nombre `person`, `book`, `vehicle` o ejemplo. La especialización de Calendar se implementa en la frontera `managed_by`, no como copia de la persistencia.
- Los tipos retirados `journal_entry`/`concept` NO son targets nuevos. Posible lectura legacy solo si auditada y documentada; no borrar compatibilidad sin tests.
- Primero casos con identidad ausente/existente/ambigua, fecha relativa, replay y escritura atómica; después cambiar mecanismo existente. No parchear por Guille.
