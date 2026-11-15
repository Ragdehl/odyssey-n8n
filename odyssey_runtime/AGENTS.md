# Runtime — instrucciones locales

**Norma arquitectónica obligatoria:** leer [ejecución semántica genérica](../docs/architecture/generic-semantic-execution.md). La IA interpreta significado y el código ejecuta herramientas y contratos; **prohibido** código por frase, verbo, idioma, posición/orden del sujeto o **tipo ordinario de nota**, incluso si los tests pasan. **Solo** especialización por contrato de app Odyssey gestionadora (Calendar hoy; Tasks/otras apps cuando se aprueben), jamás por texto. Auditoría de generalidad antes de aceptar.

Heredar `../AGENTS.md`. Runtime interpreta el envelope de un único mensaje, utiliza Core y responde con contenido de notas en READ; **no introducir answerer generativo para la etapa actual**.

- `ODYSSEY_SCHEMA_PATH` debe apuntar al NoteSchema de pruebas en pruebas aisladas. No modificar el esquema activo de DEV/PROD.
- No duplicar el escritor de Core, ni elegir tipos especiales por frase; calendario requiere capacidad app-managed.
- La conversación social (`Hola`) y la segmentación de varios facts quedan fuera del MVP. No modificar Router por pruebas ajenas al alcance.
- El proveedor real exige guard, evidencia y autorización vigente; un replay idempotente no puede volver a cobrar.
- Errores por n8n, proveedor o índice no implican que la semántica de Core sea incorrecta; separar capas de diagnóstico.
