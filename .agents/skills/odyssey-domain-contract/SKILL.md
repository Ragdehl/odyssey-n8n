---
name: odyssey-domain-contract
description: Contrato obligatorio de notas, identidad, Calendar, arquitectura, pruebas e informes de Odyssey. Leer antes de cambiar código o valorar un E2E; usa el NoteSchema activo, el dueño del fact y los enlaces.
---

# Contrato de dominio Odyssey

El laboratorio aislado autorizado el 26/11/2026 tiene alcance y contrato experimental propios en [su documento central](../../../docs/experiments/semantic-reference-lab-20261126.md); no altera este contrato de producto.

**Arquitectura oficial de etapas (29/11/2026):** consultar [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md) para responsabilidades, entradas/salidas, estado y método. [ADR 0010](../../../docs/decisions/0010-post-mvp-sequential-decomposition.md) mantiene su rechazo a Router/E3 y su alcance de descomponer solo mensajes complejos; el gate único de 10–15 casos previo a cualquier otra fase y el orden fijo de Apps están sustituidos. Los holdouts nuevos se reservan a la etapa E2E final. Esta skill interpreta el contrato de producto y no certifica implementación de etapas.

**Nova Facts:** ADR 0011 actualiza el destino ordinario a la primera entidad de la afirmación con binding usable, considerando sujeto implícito autenticado como SELF. Calendar y otras Apps gestionadas autorizadas prevalecen bajo su contrato. Nova interpreta facts simples, no instrucciones de usuario ni selección de operación mediante órdenes. La explicación es diagnóstica no vinculante.

**Cola de operaciones aprobada (30/11/2026):** producto Odyssey, no supervisor. El orden de recepción se persiste antes de Atom/Orfeo. Preparación no accede al vault; desde Atlas hay un consumidor por espacio hasta que WRITE sea visible en búsqueda/índice o READ termine su recuperación. FIFO por defecto; dependencias usan resultados reales. Aclaración/error mantiene dependientes en atención y deja avanzar trabajo independiente. La cola no promete exactly-once ni retry tras efecto incierto. Ver alcance y estado de integración en ADR 0011.

El addendum ampliado del 30/11 en ADR 0011 determina que Vesta, Nova Facts y Polaris se preparan antes de Atlas cuando sus entradas bastan; Atenea es la única IA que propone tipo de identidad. Atlas aporta tipos reales; Gaia no reclasifica. Vesta conserva criterios SEARCH y operaciones WRITE, incluso ambos si se afirman, sin convertir consultas en escritura. Todas las IAs llevan `explanation` superior diagnóstico, no vinculante. La cola SQLite de sesión 454632 y sus 85 pruebas son código/evidencia aislados; no equivalen a integración runtime.

La dirección futura de orquestación de instrucciones, descomposición multifactual y operaciones secuenciales está aprobada como dirección, no como diseño cerrado o permiso de implementación. Puede omitir interpretación IA cuando los argumentos sean inequívocos, pero conserva resolución, permisos, esquema y controles técnicos de persistencia. MCP es una analogía posible, no una decisión. No reintroducir Router/E3 ni supervisores.

**Regla de generalidad transversal:** [ejecución semántica genérica](../../../docs/architecture/generic-semantic-execution.md). Prohibido programar por expresión, orden sintáctico o tipo ordinario; los tipos `managed_by` son excepción funcional de app, no de lenguaje. Aplicar solo a casos aprobados y rechazar parches específicos aunque las pruebas pasen.

Leer primero `AGENTS.md` y `docs/architecture/odyssey-core-note-mvp-contract.md`, luego el NoteSchema **inyectado**. La skill no añade reglas de producto.

Referencias obligatorias: [notas](references/notes.md), [mensajes](references/messages.md) y [pruebas e informes](references/testing-and-reporting.md).

- **0/1 fact nuevo del usuario** para una operación simple ordinaria. En una operación distributiva aprobada, se conserva un fact individual por cada owner canónico confirmado; no se replica el mismo texto colectivo entre owners. Pueden existir **varios ficheros**: las notas propietarias y entidades singulares tipadas auxiliares con cuerpo vacío. Refs unresolved siguen pendientes, no confirmadas. Git/replay deben ser coherentes.
- **Propietario del hecho:** acontecimientos fechados cotidianos al contenido del `calendar_day` de la fecha del acontecimiento; conocimientos sobre entidades a su nota tipada. La fecha de captura no es la de ocurrencia.
- **Antes de crear una identidad, buscarla y resolverla.** Cuando una referencia singular justificada por NoteSchema no exista y la etapa autorizada determine CREATE, crear nota vacía tipada y enlazarla. Para hechos en primera persona, enlazar también SELF autenticado y permitir backlinks. No inventar alias ni identidades. El replay del mismo `request_id` es técnicamente idempotente; no equivale a deduplicación o reconciliación semántica. Facts son append-only; correcciones agregan otro fact. No imponer supresión general por coincidencia literal.
- Producto: `project`, `document`, `person`, `calendar_day`; retirados `concept` y `journal_entry`. Pruebas: `tests/fixtures/odyssey-test-note-schema.json` con tipos de ejemplo adicionales. NO confundir las dos definiciones.
- **READ** recupera contenido existente y backlinks; la selección/answerer futuros y la certificación E2E son estados separados en ADR 0011. `Hola` y mensajes multifactuales siguen fuera del MVP simple actual; la dirección futura puede evolucionar por aprobación.
- **Un escritor, revisores independientes en read-only.** No convertir hipótesis no aprobadas en tests de aceptación o código; no crear ramas por frase/nombre/idioma/tipo ordinario.
- Cada informe: frase literal; notas, tipos y facts **antes**; operación y propietario esperados; evidencia observada Markdown/Git/reload/replay; veredicto y causa confirmada o hipótesis.
