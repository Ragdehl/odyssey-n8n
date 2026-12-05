---
name: odyssey-live-provider
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a live provider.
---

# odyssey-live-provider — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

## Documentación oficial y control de gasto

Antes de implementar o diagnosticar costes, autenticación, modelos, rate limits, retries o límites de API, consultar la documentación vigente de OpenAI: [Spend limits](https://developers.openai.com/api/docs/guides/spend-limits), [Projects](https://help.openai.com/en/articles/9186755-managing-projects-in-the-api-platform), [Error codes](https://developers.openai.com/api/docs/guides/error-codes) y la referencia/SDK pertinente. Reutilizar la solución oficial más sencilla y citar fuente y decisión; no fabricar infraestructura. Si falta acceso a documentación, declararlo.

Preferir proyecto TEST dedicado, clave de ese proyecto, límite estricto mensual activado y alertas. Las alertas no detienen solicitudes; el límite estricto puede tener retardo. Respetar margen y presupuesto de campaña autorizado (distinto del mensual). Distinguir códigos `project_spend_limit_exceeded`, `organization_spend_limit_exceeded`, cuota/créditos y rate limit; no reintentar límites de gasto ni cambiar credenciales para eludirlos.

**Decisión vigente 03/12/2026:** el guard económico propio está retirado del laboratorio activo por orden expresa del usuario. No reinstalarlo ni crear otra capa de control. Usar SDK oficial con la clave existente y controles del proveedor; conservar recibos históricos como evidencia y registrar uso real. No hay clave administrativa disponible para verificar/configurar el hard limit del proyecto TEST: debe hacerlo su propietario en el panel. No afirmar que el hard limit está activado hasta confirmarlo. No cambiar claves, presupuesto o cuenta sin permiso. No reintentar errores económicos del proveedor. Solo llamadas autorizadas y sintéticas, jamás DEV/PROD.

## Ejecución autorizada y permisos nativos de Codex

Usar aprobación nativa si el sandbox impide un comando autorizado. No desactivar el sandbox, leer secretos ni cambiar permisos para eludirlo. No exigir acceso al ledger de gasto histórico para ejecutar pruebas.

## Comando canónico del laboratorio CLEANROOM

El launcher existente aporta la clave sin exponerla. Ejecutar solo en el worktree de laboratorio y fixtures sintéticos. El modo sintético explícito habilita trazas profundas y reloj de pruebas; no es un control de gasto.

```bash
cd /home/ragdehl/projects/odyssey-semantic-reference-lab-20261126
/home/ragdehl/.local/bin/odyssey-api env \
  ODYSSEY_SYNTHETIC_WRITE_PIPELINE=1 \
  ODYSSEY_OBSERVABILITY_MODE=deep \
  PYTHONPATH=/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126 \
  /home/ragdehl/projects/odyssey/.venv/bin/python -m MODULO_DE_PRUEBA
```

Para offline usar `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest ...`. No añadir variables del guard, reservas artificiales ni límites por proceso por motivos económicos. Distinguir falta de credenciales, permisos del sandbox, errores de API/cuota, rate limit y error de fixture; no inventar consumo. Conservar los históricos y la evidencia del proveedor. No crear un runner adicional.
