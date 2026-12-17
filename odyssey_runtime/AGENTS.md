# Runtime — instrucciones locales

**Dirección vigente:** [ADR 0011](../docs/decisions/0011-stage-responsibilities-and-methodology.md#estado-de-implementacion-en-la-base-indicada). La división multifactual de alcances independientes está integrada; comprobar callers y huella de cada entorno. Conservar API e idempotencia, cola y dependencias según su contrato; no confirmar efectos inciertos ni reejecutar automáticamente pasos ya guardados. ADR 0010 conserva el veto a Router/E3, no el gate anterior.

**Norma arquitectónica obligatoria:** leer [ejecución semántica genérica](../docs/architecture/generic-semantic-execution.md). La IA interpreta significado y el código ejecuta herramientas y contratos; **prohibido** código por frase, verbo, idioma, posición/orden del sujeto o **tipo ordinario de nota**, incluso si los tests pasan. **Solo** especialización por contrato de app Odyssey gestionadora (Calendar hoy; Tasks/otras apps cuando se aprueben), jamás por texto. Auditoría de generalidad antes de aceptar.

Heredar `../AGENTS.md`. READ integrado usa Atlas → Apolo con evidencia de notas/backlinks y explicación, según ADR 0011. Distinguir integración de evidencia E2E física; no desplegar ni migrar DEV/PROD sin autorización.

- `ODYSSEY_SCHEMA_PATH` debe apuntar al NoteSchema de pruebas en pruebas aisladas. No modificar el esquema activo de DEV/PROD.
- No duplicar el escritor de Core, ni elegir tipos especiales por frase; calendario requiere capacidad app-managed.
- Distinguir el alcance MVP simple del comportamiento integrado de Atom/Orfeo y la división multifactual. Consultar ADR 0011 para el alcance de Atenea guía y rutas conversacionales; no reactivar Router/E3 ni inferir capacidades por su existencia.
- El proveedor real exige evidencia, autorización vigente y límites nativos OpenAI; no guard/ledger propio. Preservar el replay idempotente sin repetir efectos ni llamadas ya ejecutadas.
- Errores por n8n, proveedor o índice no implican que la semántica de Core sea incorrecta; separar capas de diagnóstico.
