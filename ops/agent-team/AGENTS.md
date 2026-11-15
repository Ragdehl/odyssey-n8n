# Agentes y auditores — instrucciones locales

**Norma arquitectónica obligatoria:** leer [ejecución semántica genérica](../../docs/architecture/generic-semantic-execution.md). La IA interpreta significado y el código ejecuta herramientas y contratos; **prohibido** código por frase, verbo, idioma, posición/orden del sujeto o **tipo ordinario de nota**, incluso si los tests pasan. **Solo** especialización por contrato de app Odyssey gestionadora (Calendar hoy; Tasks/otras apps cuando se aprueben), jamás por texto. Auditoría de generalidad antes de aceptar.

Heredar `../../AGENTS.md` y `README.md`. Un solo implementador escribe en la rama; auditores Generality, Quality, Testing, Performance solo lectura, con SHA/diff y evidencia, sin inventar especificaciones.

- No crear supervisor repetitivo ni relanzar Codex solo por terminar un microciclo; el usuario decidió revisión arquitectónica.
- Ningún auditor declara PASS por falta de evidencia, autoriza gastos ni decide tipos por el usuario.
- Auditar especialmente el contrato de UN fact / VARIAS materializaciones vinculadas, la app Calendar y la separación NoteSchema de tests y producción.
