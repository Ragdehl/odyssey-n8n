# Runtime — instrucciones locales

**Dirección aprobada 23/11/2026:** [ADR 0010](../docs/decisions/0010-post-mvp-sequential-decomposition.md). El Runtime conserva la misma API simple y el mismo contrato idempotente; la futura descomposición y coordinación secuencial son EXTERNAS. No ejecutar el paso siguiente hasta confirmar el anterior y la visibilidad en el índice; ante fallo parcial, informar y reanudar sin reejecutar pasos ya guardados. No implementarlo durante el gate de 10–15 holdouts.

**Norma arquitectónica obligatoria:** leer [ejecución semántica genérica](../docs/architecture/generic-semantic-execution.md). La IA interpreta significado y el código ejecuta herramientas y contratos; **prohibido** código por frase, verbo, idioma, posición/orden del sujeto o **tipo ordinario de nota**, incluso si los tests pasan. **Solo** especialización por contrato de app Odyssey gestionadora (Calendar hoy; Tasks/otras apps cuando se aprueben), jamás por texto. Auditoría de generalidad antes de aceptar.

Heredar `../AGENTS.md`. Runtime interpreta el envelope de un único mensaje, utiliza Core y responde con contenido de notas en READ en el MVP anterior. **Excepción aprobada 01/12/2026 en ADR 0011:** la cadena sintética integrada READ usa Atlas → Apolo, con evidencia de notas y backlinks y explicación, sin segunda búsqueda global. No desplegar ni migrar DEV/PROD por esta prueba.

- `ODYSSEY_SCHEMA_PATH` debe apuntar al NoteSchema de pruebas en pruebas aisladas. No modificar el esquema activo de DEV/PROD.
- No duplicar el escritor de Core, ni elegir tipos especiales por frase; calendario requiere capacidad app-managed.
- La conversación social (`Hola`) y la segmentación de varios facts quedan fuera del **runtime del MVP simple actual**. La futura segmentación está aprobada como descompositor externo, no reactivar el Router antiguo por pruebas fuera de alcance.
- El proveedor real exige guard, evidencia y autorización vigente; un replay idempotente no puede volver a cobrar.
- Errores por n8n, proveedor o índice no implican que la semántica de Core sea incorrecta; separar capas de diagnóstico.
