# Core — instrucciones locales

El experimento aislado del 26/11/2026 no autoriza cambios en Core. Sus fronteras y fases futuras están descritas en el [documento central del laboratorio](../docs/experiments/semantic-reference-lab-20261126.md).

**Límite arquitectónico futuro aprobado 23/11/2026:** [ADR 0010](../docs/decisions/0010-post-mvp-sequential-decomposition.md). Core permanece intérprete/ejecutor de UNA solicitud simple: el descompositor futuro produce peticiones autosuficientes y otro nivel las manda **una a una** por la misma entrada, tras confirmar Git/índice. No añadir plan multifactual global, dependencias de Router, bus E3, escritura por aplicación en Core ni condiciones por frase. Esta decisión NO exige cambiar código Core ahora.

**Norma arquitectónica obligatoria:** leer [ejecución semántica genérica](../docs/architecture/generic-semantic-execution.md). La IA interpreta significado y el código ejecuta herramientas y contratos; **prohibido** código por frase, verbo, idioma, posición/orden del sujeto o **tipo ordinario de nota**, incluso si los tests pasan. **Solo** especialización por contrato de app Odyssey gestionadora (Calendar hoy; Tasks/otras apps cuando se aprueben), jamás por texto. Auditoría de generalidad antes de aceptar.

Heredar `../AGENTS.md` y el [contrato MVP](../docs/architecture/odyssey-core-note-mvp-contract.md). Core tiene una sola puerta compartida para integridad de datos: NoteSchema, autorización, resolución, ID, wikilinks, revisiones, Git y deduplicación por request.

- Búsqueda/identidad es una capacidad reutilizable y separada de creación/escritura; resolver existente antes de crear.
- Un solo fact puede crear una nota Calendar Day y una o más notas auxiliares vacías tipadas que son requeridas para enlaces. **No** interpretar «0/1 fact» como «0/1 archivo».
- Calendar Day es app-managed (identidad determinista por fecha de evento); no tratarlo como tipo ordinario seleccionable ni escribir el hecho de hoy en la nota persona por defecto.
- Tipos ordinarios, filtros y propiedades vienen de schema inyectado. No añadir rama por nombre `person`, `book`, `vehicle` o ejemplo. La especialización de Calendar se implementa en la frontera `managed_by`, no como copia de la persistencia.
- Los tipos retirados `journal_entry`/`concept` no forman parte del contrato activo: no deben seguir siendo targets, propietarios de facts ni ramas de lectura Calendar. La compatibilidad histórica se conserva fuera del flujo MVP y no autoriza nuevas excepciones en Core.
- Primero casos con identidad ausente/existente/ambigua, fecha relativa, replay y escritura atómica; después cambiar mecanismo existente. No parchear por Guille.
