# Transport / n8n — instrucciones locales

Heredar `../AGENTS.md` y [ADR 0011](../docs/decisions/0011-stage-responsibilities-and-methodology.md). Norma común: [ejecución semántica genérica](../docs/architecture/generic-semantic-execution.md) — la IA interpreta, Core ejecuta; sin ramas por frase, verbo, idioma, orden o tipo ordinario; solo especialización por contrato de app gestionadora (`managed_by`).

Los workflows conectan UI, runtime y respuesta. No toman decisiones semánticas, no deciden propietario, no crean entidades, no son Router ni un segundo Core. La descomposición y el orden de unidades pertenecen a Orfeo y a la cola del runtime.

- El transporte no cambia `type`, fechas, identidades ni resolución, y no convierte Markdown crudo en hechos nuevos. Conservar IDs idempotentes y evidencia de fallo parcial.
- Si se prueba n8n, tocar solo CLEANROOM sintético autorizado, con backup y trazabilidad de la versión activa; nunca DEV/PROD.
