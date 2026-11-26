---
name: odyssey-domain-contract
description: Contrato obligatorio de notas, identidad, Calendar, arquitectura, pruebas e informes de Odyssey. Leer antes de cambiar código o valorar un E2E; usa el NoteSchema activo, el dueño del fact y los enlaces.
---

# Contrato de dominio Odyssey

El laboratorio aislado autorizado el 26/11/2026 tiene alcance y contrato experimental propios en [su documento central](../../../docs/experiments/semantic-reference-lab-20261126.md); no altera este contrato de producto.

**Decisión normativa posterior al MVP (23/11/2026):** [ADR 0010](../../../docs/decisions/0010-post-mvp-sequential-decomposition.md). El núcleo actual de 0/1 fact por operación está certificado N01–N30 (N31 SELF intermitente conocido; N19 espaciado). El siguiente gate, en el próximo mensaje, es 10–15 casos inéditos. La futura descomposición compleja es EXTERNA al MVP: salida de peticiones simples autosuficientes, ejecución secuencial por la entrada normal con estado canónico actualizado y reanudación idempotente; Tasks, Events y Work Sessions se incorporan después como capacidades simples. NO usar esta aprobación para reconstruir Router/E3 o alterar el motor simple ahora.

**Regla de generalidad transversal:** [ejecución semántica genérica](../../../docs/architecture/generic-semantic-execution.md). Prohibido programar por expresión, orden sintáctico o tipo ordinario; los tipos `managed_by` son excepción funcional de app, no de lenguaje. Aplicar solo a casos aprobados y rechazar parches específicos aunque las pruebas pasen.

Leer primero `AGENTS.md` y `docs/architecture/odyssey-core-note-mvp-contract.md`, luego el NoteSchema **inyectado**. La skill no añade reglas de producto.

Referencias obligatorias: [notas](references/notes.md), [mensajes](references/messages.md) y [pruebas e informes](references/testing-and-reporting.md).

- **0/1 fact nuevo del usuario**, pero pueden existir **varios ficheros**: la nota propietaria y entidades singulares tipadas auxiliares con cuerpo vacío. Git/replay deben ser coherentes.
- **Propietario del hecho:** acontecimientos fechados cotidianos al contenido del `calendar_day` de la fecha del acontecimiento; conocimientos sobre entidades a su nota tipada. La fecha de captura no es la de ocurrencia.
- **Antes de crear una identidad, buscarla y desambiguar.** Cuando una referencia singular justificada por el NoteSchema no exista, crear nota vacía tipada y enlazarla. Para hechos en primera persona, enlazar también la nota SELF autenticada y permitir los backlinks inversos. Alias son metadata común y nunca se inventan. No crear identidades arbitrarias ni duplicar literalmente un fact o el replay del mismo `request_id`; facts semánticamente equivalentes pueden coexistir según la decisión del 20/11/2026.
- Producto: `project`, `document`, `person`, `calendar_day`; retirados `concept` y `journal_entry`. Pruebas: `tests/fixtures/odyssey-test-note-schema.json` con tipos de ejemplo adicionales. NO confundir las dos definiciones.
- **READ** devuelve contenido existente **y backlinks** en el MVP. Otra IA redactora de respuestas naturales es posterior. `Hola` y mensajes multifactuales no forman parte de la batería.
- **Un escritor, revisores independientes en read-only.** No convertir hipótesis no aprobadas en tests de aceptación o código; no crear ramas por frase/nombre/idioma/tipo ordinario.
- Cada informe: frase literal; notas, tipos y facts **antes**; operación y propietario esperados; evidencia observada Markdown/Git/reload/replay; veredicto y causa confirmada o hipótesis.
