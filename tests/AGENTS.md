# Tests — instrucciones locales

La prueba offline del laboratorio semántico autorizada el 26/11/2026 se delimita en un [documento central](../docs/experiments/semantic-reference-lab-20261126.md); sus tests no son aceptación de producto, E2E ni sustituyen los casos de la matriz.

**Próximo gate aprobado 23/11/2026:** diseñar **10–15 casos realmente inéditos en la próxima intervención del usuario**; no generarlos ni enseñarlos ahora a Codex. Mantener ocultas las frases respecto al implementador hasta que sus oráculos estén congelados; correr CLEANROOM sobre una sola huella con actor/NoteSchema/vault independientes y sin modificar código durante la tanda. Referencia [ADR 0010](../docs/decisions/0010-post-mvp-sequential-decomposition.md). Historial certificado: N01–N30 en HEAD `11e48f25` + diff `e442afcf`. N31 SELF intermitente conocido y N19 espaciado registrado; no convertir la excepción en excusa para ignorar nuevos fallos.

**Norma arquitectónica obligatoria:** leer [ejecución semántica genérica](../docs/architecture/generic-semantic-execution.md). La IA interpreta significado y el código ejecuta herramientas y contratos; **prohibido** código por frase, verbo, idioma, posición/orden del sujeto o **tipo ordinario de nota**, incluso si los tests pasan. **Solo** especialización por contrato de app Odyssey gestionadora (Calendar hoy; Tasks/otras apps cuando se aprueben), jamás por texto. Auditoría de generalidad antes de aceptar.

Heredar `../AGENTS.md`. Primero leer el contrato vigente y `../docs/testing/odyssey-note-test-matrix-v2.md` con sus **estados de aprobación parciales**. `odyssey-note-contract-review.md` es historia, no el oráculo actual. **No usar la producción como oráculo para fixtures**.

- El NoteSchema de test es `fixtures/odyssey-test-note-schema.json`; pasarlo explícitamente en Core y como `ODYSSEY_SCHEMA_PATH` a runtime. Puede tener tipos sintéticos `place`, `vehicle`, `book`, además de tipos compartidos, y debe validar contra el mismo validador.
- Cada test declara Vault ANTES (IDs, tipos, contenido, aliases, actor), fecha/hora/zona, frase literal, propietario esperado, creación auxiliar de identidades y enlaces, respuesta, delta físico completo, commit y replay. Reiniciar con fixture limpia **en cada caso** y reloj simulado; el día creado en C01 no puede contaminar C04.
- Para «ayer conocí a una persona nueva»: validar **un fact** en el día del acontecimiento y nota `person` nueva **vacía** con enlace. Si existía, reutilizarla. En ambigüedad, nada parcial.
- READ devuelve contenido literal y backlinks del origen, también para Calendar; no exigir síntesis AI, saludo ni particionado multifactual. Contar búsqueda fallida/no-creación segura como caso legítimo.
- Mantener distinción `PASS_REAL_E2E` / `PASS_COMPONENT_ONLY` / `FAIL_PRODUCT` / `INVALID_PRECONDITION`. No ocultar fallos ni tratar E2E histórico bajo schema viejo como actual.
- Provider budget no se deduce de reservas brutas: usar guard y liquidaciones. No disparar tests contra DEV/PROD ni vault privado.
