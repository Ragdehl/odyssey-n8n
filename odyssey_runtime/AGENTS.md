# Runtime — instrucciones locales

Heredar `../AGENTS.md` y [ADR 0011](../docs/decisions/0011-stage-responsibilities-and-methodology.md) (estado de implementación). Norma común: [ejecución semántica genérica](../docs/architecture/generic-semantic-execution.md) — la IA interpreta, Core ejecuta; sin ramas por frase, verbo, idioma, orden o tipo ordinario; solo especialización por contrato de app gestionadora (`managed_by`).

- Conservar API, idempotencia, cola FIFO por espacio y dependencias según contrato; no confirmar efectos inciertos ni reejecutar automáticamente pasos guardados. Comprobar callers y huella de cada entorno antes de afirmar integración.
- READ integrado: Atlas recupera y responde; Apolo es opcional (síntesis, resultado, aclaración). Atenea guía conversacional es una ruta de producto distinta de la clasificación interna.
- En pruebas aisladas `ODYSSEY_SCHEMA_PATH` apunta al NoteSchema de pruebas. No modificar el esquema activo de DEV/PROD ni desplegar o migrar sin autorización.
- No duplicar el escritor de Core ni elegir tipos especiales por frase; Calendar requiere capacidad app-managed.
- Proveedor real: autorización vigente y límites nativos OpenAI, sin guard/ledger propio. Replay idempotente sin repetir efectos ni llamadas.
- Errores de n8n, proveedor o índice no implican semántica de Core incorrecta; separar capas de diagnóstico.
