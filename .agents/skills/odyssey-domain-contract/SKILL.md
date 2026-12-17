---
name: odyssey-domain-contract
description: Contrato obligatorio de notas, identidad, Calendar, arquitectura, pruebas e informes de Odyssey. Leer antes de cambiar código o valorar un E2E; usa el NoteSchema activo, el dueño del fact y los enlaces.
---

# Contrato de dominio Odyssey

El laboratorio aislado autorizado el 26/11/2026 tiene alcance y contrato experimental propios en [su documento central](../../../docs/experiments/semantic-reference-lab-20261126.md); no altera este contrato de producto.

**Arquitectura oficial de etapas (29/11/2026):** consultar [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md) para responsabilidades, entradas/salidas, estado y método. [ADR 0010](../../../docs/decisions/0010-post-mvp-sequential-decomposition.md) mantiene su rechazo a Router/E3 y su alcance de descomponer solo mensajes complejos; el gate único de 10–15 casos previo a cualquier otra fase y el orden fijo de Apps están sustituidos. Los holdouts nuevos se reservan a la etapa E2E final. Esta skill interpreta el contrato de producto y no certifica implementación de etapas.

## Destino de facts

**Polaris** decide el destino factual; **Nova Facts** redacta el contenido para el destino recibido. Para nota ordinaria se usa la entidad individual propietaria, incluido SELF cuando sea el sujeto implícito; destino explícito compatible, Calendar, colectivos y distribución siguen las excepciones de [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md#contratos-y-responsabilidad-de-etapas). No delegar operación u orquestación a Nova. `explanation` es diagnóstica, no vinculante.

## Cola conversacional

En la cadena `execute_product`, usa FIFO durable y preparación previa a Atlas. La impulsan threads de petición, sin worker/broker separado; mutaciones tipadas Notes quedan fuera de FIFO y Calendar inspeccionado es read-only. Contrato y límites por huella: [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md#estado-de-implementacion-en-la-base-indicada).

Atom/Orfeo y cola tienen callers en la base actual; esto no certifica deploy. La división de alcances multifactuales independientes está integrada en DEV; ver límites y evidencia en ADR 0011. No se amplían herramientas, modelos, permisos o arquitectura por inferirlo de una dirección aprobada. No reintroducir Router/E3 ni supervisores.

**Regla de generalidad transversal:** [ejecución semántica genérica](../../../docs/architecture/generic-semantic-execution.md). Prohibido programar por expresión, orden sintáctico o tipo ordinario; los tipos `managed_by` son excepción funcional de app, no de lenguaje. Aplicar solo a casos aprobados y rechazar parches específicos aunque las pruebas pasen.

Leer primero `AGENTS.md` y `docs/architecture/odyssey-core-note-mvp-contract.md`, luego el NoteSchema **inyectado**. La skill no añade reglas de producto.

Referencias obligatorias: [notas](references/notes.md), [mensajes](references/messages.md) y [pruebas e informes](references/testing-and-reporting.md).

- **0/1 fact nuevo del usuario** para una operación simple ordinaria. En una operación distributiva aprobada, se conserva un fact individual por cada owner canónico confirmado; no se replica el mismo texto colectivo entre owners. Pueden existir **varios ficheros**: las notas propietarias y entidades singulares tipadas auxiliares con cuerpo vacío. Refs unresolved siguen pendientes, no confirmadas. Git/replay deben ser coherentes.
- **Propietario del hecho:** acontecimientos fechados cotidianos al contenido del `calendar_day` de la fecha del acontecimiento; conocimientos sobre entidades a su nota tipada. La fecha de captura no es la de ocurrencia.
- **Antes de crear una identidad, buscarla y resolverla.** Cuando una referencia singular justificada por NoteSchema no exista y la etapa autorizada determine CREATE, crear nota vacía tipada y enlazarla. Para hechos en primera persona, enlazar también SELF autenticado y permitir backlinks. No inventar alias ni identidades. El replay del mismo `request_id` es técnicamente idempotente; no equivale a deduplicación o reconciliación semántica. Facts ordinarios son append-only; correcciones históricas agregan otro fact. Reemplazo/supresión expresamente solicitados usan mutación exacta autorizada. No imponer supresión general por coincidencia literal.
- Producto: consultar tipos y propiedades en el NoteSchema vigente, no una lista histórica. Pruebas: `tests/fixtures/odyssey-test-note-schema.json` con tipos de ejemplo adicionales. NO confundir las dos definiciones.
- **READ** recupera contenido existente y backlinks con Atlas y responde mediante Apolo según evidencia. Los alcances multifactuales independientes tienen ruta integrada; no confundir integración de código y certificación E2E.
- **Un escritor, revisores independientes en read-only.** No convertir hipótesis no aprobadas en tests de aceptación o código; no crear ramas por frase/nombre/idioma/tipo ordinario.
- Cada informe: frase literal; notas, tipos y facts **antes**; operación y propietario esperados; evidencia observada Markdown/Git/reload/replay; veredicto y causa confirmada o hipótesis.
