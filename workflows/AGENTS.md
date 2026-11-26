# Transport / n8n — instrucciones locales

**Fase futura aprobada 23/11/2026:** [ADR 0010](../docs/decisions/0010-post-mvp-sequential-decomposition.md). El transporte no se convierte en el Router antiguo: la coordinación mínima de varios pasos entrega peticiones simples a la MISMA entrada y espera su persistencia e índice actualizado. Conservar IDs idempotentes por paso y evidencias de fallo parcial; sin decisiones semánticas ni escritor paralelo en n8n. No implementarlo antes de la PoC aprobada.

**Norma arquitectónica obligatoria:** leer [ejecución semántica genérica](../docs/architecture/generic-semantic-execution.md). La IA interpreta significado y el código ejecuta herramientas y contratos; **prohibido** código por frase, verbo, idioma, posición/orden del sujeto o **tipo ordinario de nota**, incluso si los tests pasan. **Solo** especialización por contrato de app Odyssey gestionadora (Calendar hoy; Tasks/otras apps cuando se aprueben), jamás por texto. Auditoría de generalidad antes de aceptar.

Heredar `../AGENTS.md`. En el MVP, workflows conectan UI, runtime y respuesta; no deben decidir propietario, crear entidades ni implementar un segundo Core.

- READ devuelve contenido respaldado por las notas sin IA answerer; la síntesis natural es posterior. No introducir la propuesta de answerer generativo pendiente sin autorización de producto.
- Si se prueba n8n, tocar solo CLEANROOM sintético explícitamente autorizado, con backup y trazabilidad de la versión activa; no DEV/PROD.
- Los mensajes compuestos/sociales no son tests de aceptación actual.
- El transporte no cambia `type`, `happened_at` ni identidades/resolución. No convertir Markdown crudo en hechos nuevos.
