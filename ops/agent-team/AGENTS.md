# Agentes y auditores — instrucciones locales

El laboratorio de referencias semánticas autorizado el 26/11/2026 tiene una única fuente de alcance en [su documento central](../../docs/experiments/semantic-reference-lab-20261126.md); no crear gates, supervisores ni políticas paralelas.

**Dirección vigente 29/11/2026:** [ADR 0011](../../docs/decisions/0011-stage-responsibilities-and-methodology.md) y [mapa de instrucciones](../../docs/architecture/instruction-map-recovery.md). Los nuevos holdouts se reservan a la fase E2E final, no son el gate inmediato único. ADR 0010 conserva el veto a Router/E3 y la descomposición solo de mensajes complejos; el orden fijo de Apps se sustituyó. No afirmar implementación de etapas experimentales ni certificación en esta huella.

**Norma arquitectónica obligatoria:** leer [ejecución semántica genérica](../../docs/architecture/generic-semantic-execution.md) y [ADR 0011](../../docs/decisions/0011-stage-responsibilities-and-methodology.md). La IA interpreta significado y el código ejecuta herramientas y contratos; **prohibido** código por frase, verbo, idioma, posición/orden del sujeto o **tipo ordinario de nota**, incluso si los tests pasan. **Solo** especialización por contrato de app Odyssey gestionadora (Calendar hoy; Tasks/otras apps cuando se aprueben), jamás por texto. Elegir auditoría de generalidad read-only según riesgo/hito.

Heredar `../../AGENTS.md`, [ADR 0011](../../docs/decisions/0011-stage-responsibilities-and-methodology.md) y `README.md`. Un solo implementador escribe; auditores Generality, Quality, Testing y Performance trabajan read-only cuando sean pertinentes a riesgo/hito, no como cuatro gates rituales por microcambio.

- No crear, reconstruir ni recomendar supervisores, validadores estructurales, wrappers, plantillas de reportes/ntfy, cron/timers ni preflights propios: fueron introducidos por el asistente y causaron bloqueos repetidos contra la voluntad del usuario. Autonomía con Goal y permisos puntuales NATIVOS de Codex; corregir y quitar la restricción artificial antes de tocar Core. No presentar los bloqueos introducidos como inevitables.
- Ningún auditor declara PASS por falta de evidencia, autoriza gastos ni decide tipos por el usuario.
- Auditar especialmente el contrato de UN fact / VARIAS materializaciones vinculadas, la app Calendar y la separación NoteSchema de tests y producción.
