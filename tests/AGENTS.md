# Tests — instrucciones locales

La prueba offline del laboratorio semántico autorizada el 26/11/2026 se delimita en un [documento central](../docs/experiments/semantic-reference-lab-20261126.md); sus tests no son aceptación de producto, E2E ni sustituyen los casos de la matriz.

**Método vigente:** [ADR 0011](../docs/decisions/0011-stage-responsibilities-and-methodology.md#metodo-de-evaluacion-y-seguridad). Los holdouts nuevos se reservan al E2E final; mantener ocultas sus frases al implementador hasta congelar los oráculos y ejecutarlos en CLEANROOM sobre una sola huella, con actor/NoteSchema/vault independientes, sin modificar código durante la tanda. Evidencia histórica (no gate actual): N01–N30 en HEAD `11e48f25` + diff `e442afcf`; N31 SELF intermitente y N19 espaciado registrado. No ignorar nuevos fallos.

**Norma arquitectónica obligatoria:** leer [ejecución semántica genérica](../docs/architecture/generic-semantic-execution.md). La IA interpreta significado y el código ejecuta herramientas y contratos; **prohibido** código por frase, verbo, idioma, posición/orden del sujeto o **tipo ordinario de nota**, incluso si los tests pasan. **Solo** especialización por contrato de app Odyssey gestionadora (Calendar hoy; Tasks/otras apps cuando se aprueben), jamás por texto. Auditoría de generalidad antes de aceptar.

Heredar `../AGENTS.md`. Primero leer el contrato vigente y `../docs/testing/odyssey-note-test-matrix-v2.md` con sus **estados de aprobación parciales**. `odyssey-note-contract-review.md` es historia, no el oráculo actual. **No usar la producción como oráculo para fixtures**.

- El NoteSchema de test es `fixtures/odyssey-test-note-schema.json`; pasarlo explícitamente en Core y como `ODYSSEY_SCHEMA_PATH` a runtime. Puede tener tipos sintéticos `place`, `vehicle`, `book`, además de tipos compartidos, y debe validar contra el mismo validador.
- Cada caso declara fixture inicial (IDs, tipos, contenido, aliases, actor), fecha/hora/zona, entrada y consecuencias esperadas. En cadena IA evaluar salidas y efectos semánticos sin exigir escritura física; delta físico, commit y replay corresponden al E2E final. Reiniciar con fixture limpia y reloj simulado en cada caso.
- Para «ayer conocí a una persona nueva»: validar **un fact** en el día del acontecimiento y nota `person` nueva **vacía** con enlace. Si existía, reutilizarla. En ambigüedad, aplicar TRACS según ADR 0011: referencia pendiente si el destino es seguro; aclarar antes del efecto si no lo es.
- READ usa Atlas → Apolo, con evidencia de notas/backlinks, también para Calendar según su contrato. La división de alcances independientes está integrada; evaluar por consecuencias según ADR 0011 y la matriz vigente, sin exigir frases literales. Contar búsqueda fallida/no-creación segura como caso legítimo.
- Mantener distinción `PASS_REAL_E2E` / `PASS_COMPONENT_ONLY` / `FAIL_PRODUCT` / `INVALID_PRECONDITION`. No ocultar fallos ni tratar E2E histórico bajo schema viejo como actual.
- Para llamadas autorizadas, usar controles y límites nativos OpenAI; detener ante rechazo económico, sin guard/ledger propio. No disparar tests contra DEV/PROD ni vault privado.
