# Agentes y auditores — instrucciones locales

Heredar `../../AGENTS.md`, [ADR 0011](../../docs/decisions/0011-stage-responsibilities-and-methodology.md) y `README.md`. Norma común: [ejecución semántica genérica](../../docs/architecture/generic-semantic-execution.md) — la IA interpreta, Core ejecuta; sin ramas por frase, verbo, idioma, orden o tipo ordinario; solo especialización por contrato de app gestionadora (`managed_by`).

Un solo implementador escribe. Auditores Generality, Quality, Testing y Performance trabajan read-only cuando aportan valor al riesgo o hito, no como gates rituales por microcambio. Una auditoría real se ejecuta en sesión read-only: el perfil hereda permisos del padre.

- No crear, reconstruir ni recomendar supervisores, validadores estructurales, wrappers, plantillas de informes/ntfy, cron/timers ni preflights propios salvo petición explícita del usuario: causaron bloqueos repetidos. Usar permisos nativos puntuales.
- Ningún auditor declara PASS sin evidencia, autoriza gastos ni decide tipos por el usuario.
- Auditar especialmente: cardinalidad de facts frente a materializaciones vinculadas, Calendar app-managed, separación NoteSchema de tests/producción, ausencia de validadores IA→IA y de ramas por frase o tipo.
