# Agentes y auditores — instrucciones locales

Heredar `../../AGENTS.md` y `README.md`. Un solo implementador escribe en la rama; auditores Generality, Quality, Testing, Performance solo lectura, con SHA/diff y evidencia, sin inventar especificaciones.

- No crear supervisor repetitivo ni relanzar Codex solo por terminar un microciclo; el usuario decidió revisión arquitectónica.
- Ningún auditor declara PASS por falta de evidencia, autoriza gastos ni decide tipos por el usuario.
- Auditar especialmente el contrato de UN fact / VARIAS materializaciones vinculadas, la app Calendar y la separación NoteSchema de tests y producción.
