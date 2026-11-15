# Tests — instrucciones locales

Heredar `../AGENTS.md`. Primero leer el contrato vigente y `../docs/testing/odyssey-note-test-matrix-v2.md` con sus **estados de aprobación parciales**. `odyssey-note-contract-review.md` es historia, no el oráculo actual. **No usar la producción como oráculo para fixtures**.

- El NoteSchema de test es `fixtures/odyssey-test-note-schema.json`; pasarlo explícitamente en Core y como `ODYSSEY_SCHEMA_PATH` a runtime. Puede tener tipos sintéticos `place`, `vehicle`, `book`, además de tipos compartidos, y debe validar contra el mismo validador.
- Cada test declara Vault ANTES (IDs, tipos, contenido, aliases, actor), fecha/hora/zona, frase literal, propietario esperado, creación auxiliar de identidades y enlaces, respuesta, delta físico completo, commit y replay. Reiniciar con fixture limpia **en cada caso** y reloj simulado; el día creado en C01 no puede contaminar C04.
- Para «ayer conocí a una persona nueva»: validar **un fact** en el día del acontecimiento y nota `person` nueva **vacía** con enlace. Si existía, reutilizarla. En ambigüedad, nada parcial.
- READ devuelve contenido literal y backlinks del origen, también para Calendar; no exigir síntesis AI, saludo ni particionado multifactual. Contar búsqueda fallida/no-creación segura como caso legítimo.
- Mantener distinción `PASS_REAL_E2E` / `PASS_COMPONENT_ONLY` / `FAIL_PRODUCT` / `INVALID_PRECONDITION`. No ocultar fallos ni tratar E2E histórico bajo schema viejo como actual.
- Provider budget no se deduce de reservas brutas: usar guard y liquidaciones. No disparar tests contra DEV/PROD ni vault privado.
