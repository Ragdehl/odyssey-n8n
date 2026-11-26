# Agentes y auditores — instrucciones locales

El laboratorio de referencias semánticas autorizado el 26/11/2026 tiene una única fuente de alcance en [su documento central](../../docs/experiments/semantic-reference-lab-20261126.md); no crear gates, supervisores ni políticas paralelas.

**Dirección de producto desde 23/11/2026:** [ADR 0010](../../docs/decisions/0010-post-mvp-sequential-decomposition.md). Núcleo simple certificado N01–N30, N31 SELF intermitente excluido, N19 formato. Próximo gate: 10–15 casos inéditos por decidir en el siguiente mensaje; no generar ni exponer tests ahora. Después PoC del descompositor a instrucciones simples autónomas, ejecución secuencial por Core sin Router/E3 viejo, y recuperación por etapas de Tasks, Events y Work Sessions. No interpretar los contratos de auditores de 14/11 como prohibiciones de desarrollo futuro.

**Norma arquitectónica obligatoria:** leer [ejecución semántica genérica](../../docs/architecture/generic-semantic-execution.md). La IA interpreta significado y el código ejecuta herramientas y contratos; **prohibido** código por frase, verbo, idioma, posición/orden del sujeto o **tipo ordinario de nota**, incluso si los tests pasan. **Solo** especialización por contrato de app Odyssey gestionadora (Calendar hoy; Tasks/otras apps cuando se aprueben), jamás por texto. Auditoría de generalidad antes de aceptar.

Heredar `../../AGENTS.md` y `README.md`. Un solo implementador escribe en la rama; auditores Generality, Quality, Testing, Performance solo lectura, con SHA/diff y evidencia, sin inventar especificaciones.

- No crear, reconstruir ni recomendar supervisores, validadores estructurales, wrappers, plantillas de reportes/ntfy, cron/timers ni preflights propios: fueron introducidos por el asistente y causaron bloqueos repetidos contra la voluntad del usuario. Autonomía con Goal y permisos puntuales NATIVOS de Codex; corregir y quitar la restricción artificial antes de tocar Core. No presentar los bloqueos introducidos como inevitables.
- Ningún auditor declara PASS por falta de evidencia, autoriza gastos ni decide tipos por el usuario.
- Auditar especialmente el contrato de UN fact / VARIAS materializaciones vinculadas, la app Calendar y la separación NoteSchema de tests y producción.
