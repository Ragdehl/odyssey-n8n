# Documentación y skills — instrucciones locales

Para la excepción experimental offline autorizada el 26/11/2026, usar como fuente única el [documento central del laboratorio](experiments/semantic-reference-lab-20261126.md); no replicar su política aquí ni convertirla en contrato productivo.

La autoridad vigente es [ADR 0011](decisions/0011-stage-responsibilities-and-methodology.md) y el [mapa de instrucciones](architecture/instruction-map-recovery.md). ADR 0010 conserva únicamente lo no sustituido, incluido el veto a Router/E3. Los holdouts nuevos se reservan al E2E final. Distinguir la evidencia histórica N01–N30, N31 y N19 de la implementación y certificación de la huella actual.

**Norma arquitectónica obligatoria:** leer [ejecución semántica genérica](architecture/generic-semantic-execution.md). La IA interpreta significado y el código ejecuta herramientas y contratos; **prohibido** código por frase, verbo, idioma, posición/orden del sujeto o **tipo ordinario de nota**, incluso si los tests pasan. **Solo** especialización por contrato de app Odyssey gestionadora (Calendar hoy; Tasks/otras apps cuando se aprueben), jamás por texto. Auditoría de generalidad antes de aceptar.

Heredar `../AGENTS.md`. Mantener una única fuente normativa por concepto: contrato MVP, NoteSchema, tests aprobados, procedimientos de skills y rol. Los informes antiguos de octubre/noviembre son historia, no órdenes nuevas.

- Cambios nuevos de reglas: buscar y retirar instrucciones contradictorias antes de añadir; documentar fuente, fecha, pruebas y compatibilidad.
- No copiar `AGENTS.md`, skills o runbooks de ramas posteriores sin revisar Router/R0/E5, presupuestos, modos DEV, `concept`, `journal_entry`, response AI y cardinalidad de escrituras.
- Archivos históricos pueden conservar hechos de sus fechas (no falsificar PASS) pero deben señalarse como evidencia histórica si se refieren a tipos retirados.
- El auditor de documentación debe detectar enlaces rotos, mandatos contradictorios y duplicación de fuentes de verdad.
