---
name: odyssey-implement-change
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a implement change.
---

# odyssey-implement-change — procedimiento actual

Para cambios de la Fase 1 offline autorizada 26/11/2026, seguir [documento central](../../../docs/experiments/semantic-reference-lab-20261126.md) y mantener el código exclusivamente bajo `experiments/semantic_reference_lab/`.

**Dirección pos-MVP aprobada (23/11/2026):** [ADR 0010](../../../docs/decisions/0010-post-mvp-sequential-decomposition.md). No modificar ahora Core, prompts o Apps para probar casos inéditos. Tras aprobar el gate, mantener dos límites separados: la IA descompone petición compleja a subpeticiones completas; un ejecutor mínimo confirma Git/índice, usa request IDs por paso y llama secuencialmente al MVP existente. Las Apps se añaden después, cada una para solicitudes simples, reutilizando Core. No importar Router ni E3 antiguos.

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

**Si se cambia un prompt, instrucciones de sistema, ejemplos, few-shot o renderizadores:** leer obligatoriamente `.codex/skills/odyssey-prompt-design/SKILL.md` ANTES de editar. Seguir su análisis del prompt efectivo, simplificación y auditoría independiente; un test verde no autoriza instrucciones por caso.

## Observabilidad desde el diseño (obligatoria para funciones nuevas y cambios)

**Regla de desarrollo permanente:** toda función o flujo nuevo que interprete, seleccione, transforme, valide, decida, escriba o rechace información debe ser diagnosticable antes de darse por terminado. No significa registrar cada línea ni crear un logger/supervisor por función. Reutilizar primero `odyssey_core/observability.py`, sus `OperationalStage`/`SpanRecorder` y los recibos correlacionados existentes; instrumentar solo fronteras de decisión compartidas cuando falte evidencia.

- **Antes de implementar:** identificar entradas/salidas del límite, decisiones con posible ambigüedad, invariantes (roles, identidades, hechos, fechas, permisos, no pérdida), errores seguros y el `request_id` que permitirá reconstruir el flujo. Diseñar la evidencia mínima para explicar por qué se eligió una rama, no solo el tiempo o el HTTP final.
- **Durante el desarrollo:** conservar una correlación de extremo a extremo entre interpretación/plan estructurado → compilación/validación → búsqueda, filtros tipados y resolución de referencias → Core → Writer/materialización → Markdown/Git, readback y replay, según las etapas realmente afectadas. En cada frontera registrar etapa, operación/decisión, resultado, código de motivo, conteo de candidatos y latencia; registrar el primer límite donde se perdió un selector, sujeto, rol, precisión temporal, referencia o hecho. Para depuración sintética autorizada, permitir comparar de forma acotada la propuesta semántica y el texto/escritura final.
- **Producción por defecto (ligera):** solo metadatos estructurados, `request_id`, códigos, contadores y duraciones; bajo volumen, sin contenido de notas ni payloads del proveedor. **Diagnóstico activado temporalmente:** selectores, etapas, razones de descarte y transformaciones, con datos minimizados/redactados. **Profundo:** únicamente en CLEANROOM con bóvedas sintéticas y habilitación explícita, incluir valores de fixtures y entradas/salidas relevantes acotadas para localizar el primer desvío. Nunca registrar credenciales, tokens, cabeceras, prompts completos ni notas personales reales.
- **Coste y fiabilidad:** establecer límite por evento y solicitud, retención/rotación, cuotas de disco y métricas de overhead. La Raspberry Pi tiene almacenamiento limitado. Evitar I/O bloqueante en el camino crítico y llamadas IA adicionales causadas por logging; una falla de trazas no debe cambiar la operación de negocio, crear escrituras, saltarse guardas ni ampliar presupuestos.
- **Tests de aceptación:** probar trazabilidad en éxito, aclaración segura, rechazo, escritura diferida y excepción; verificar correlación entre etapas, redacción de datos sensibles, límites/rotación y que con observabilidad activada/desactivada los efectos Markdown/Git y el resultado funcional son idénticos. Añadir tests de regresión generales del límite nuevo y comparar tiempos razonablemente.

**Depuración posterior:** seguir también `.codex/skills/odyssey-diagnose-first/SKILL.md`. Reproducir con fixture aislada, inspeccionar los recibos ya existentes, localizar el **primer** paso divergente, y *si falta un dato indispensable, añadir instrumentación genérica antes de modificar la lógica*. Informar causa comprobada frente a hipótesis, corregir mecanismos comunes y comprobar regresiones en una huella estable. Nunca resolver un incidente con ramas por caso, nombres, idioma o frases literales ni mezclar instrumentación con el desarrollo de respuestas conversacionales de errores.


Definir primero un test que describa input, notas previas, propietario y entidades auxiliares, delta físico y replay. Usar componentes separados de búsqueda/escritura, reutilizar puerta común, mantener un solo escritor.

Cambiar el dueño real mínimo; eliminar redundancias probadas, sin ramas por frases, idiomas, casos ni tipos ordinarios. Revisar code path real antes de introducir helpers. No tocar proveedor/DEV/PROD por defecto.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
