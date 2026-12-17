---
name: odyssey-implement-change
description: Implementar un cambio Odyssey en el dueño real de la responsabilidad, respetando interfaces de etapa, contratos y alcance autorizado.
---

# Odyssey — implementación de cambios

Leer [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md), el contrato de producto relevante, el NoteSchema que realmente se inyecta y [odyssey-domain-contract](../../../.agents/skills/odyssey-domain-contract/SKILL.md). Para el laboratorio aislado, el único alcance es su [documento central](../../../docs/experiments/semantic-reference-lab-20261126.md).

## Antes de editar

- Para API, Codex, SDK, evals, trazas, límites, costes, permisos o infraestructura, consultar primero documentación oficial vigente de OpenAI y sus ejemplos antes de diseñar código. Reutilizar solución nativa/estándar adecuada, registrar fuente y decisión; no añadir dependencias ni capas por comodidad. Si no hay solución adecuada y hace falta una nueva capa, justificarla y obtener autorización explícita.

- Verificar qué está implementado, qué es experimental/propuesto/congelado, quién produce el dato y qué consumidor lo usa. No implementar Kronos, Atenea, Atlas Top100 o Gaia E por figurar en la dirección.
- Si cambia una IA o su output, seguir el flujo real por consumidores directos e indirectos (otras IAs, Core, adaptadores y pruebas pertinentes); identificar campos/semánticas afectadas, pérdida, compatibilidad y adaptación mínima, sin tratar una dirección prevista como integración real.
- Identificar el primer límite de fallo desde recibos/trazas, distinguir error semántico, contrato técnico, fixture/harness, infraestructura y efecto físico.
- Un escritor. Mantener cambios acotados al alcance autorizado y preservar cambios ajenos del worktree.
- Cambio de prompt/schema que altera prompt efectivo: leer primero `odyssey-prompt-design`; no editar prompt congelado sin aprobación específica.

## Implementación

- Cambiar el dueño compartido mínimo y reusar Core/Writer, recuperación/backlinks, NoteSchema dinámico, validación de Calendar, idempotencia y observabilidad ya existentes.
- IA interpreta significado; código ejecuta y valida integridad/seguridad. Sin branches por ejemplos, frases, nombres, verbos, idiomas, orden sintáctico, tipo ordinario o resultado literal del test.
- No agregar validadores de outputs IA→IA ni duplicar campos/estructura que controla el proveedor. Pasar outputs incompletos a la siguiente IA cuando sean útiles, con mensaje/contexto, sin defaults semánticos ni omisión=negación; validar en Core solo argumentos indispensables para la operación concreta y reutilizar el contrato técnico existente.
- Fact ordinario append-only: una corrección histórica agrega fact. Para reemplazo/supresión explícitos reutilizar la mutación exacta autorizada. Replay del mismo `request_id` es idempotencia técnica, no deduplicación semántica. No aplicar supresión literal general.
- Conservar permisos, separación DEV/PROD, schema autorizado, autenticación SELF, control de gasto nativo y persistencia segura. No añadir supervisor, coordinador, wrapper, gate textual ni validador semántico.
- La especialización legítima es por contrato de aplicación (`managed_by`); no usarla para introducir capacidades no aprobadas.

## Cola de operaciones aprobada (30/11/2026)

Es funcionalidad de producto Odyssey, no un supervisor. Antes de editar, trazar los callers reales de planner, aplicación y Writer. Conservar recepción FIFO durable previa a Atom/Orfeo; permitir preparación concurrente sin acceso directo ni indirecto al vault; serializar por espacio desde Atlas hasta visibilidad en índice/recuperación. Orfeo declara orden/dependencias; Core proporciona el resultado físico real a dependientes. Aclaración/error no retiene unidades independientes. Reusar las interfaces y SQLite estándar existentes; sin broker, framework distribuido, locks artesanales, ni afirmaciones de exactly-once. Nunca reintentar automáticamente un efecto incierto tras reinicio. Registrar explícitamente el límite entre módulo probado e integración real.

Aplicar también el addendum ampliado vigente de ADR 0011: toda decisión independiente del estado de notas se prepara antes de Atlas; ejecutar llamadas paralelas cuando los inputs estén listos. Vesta/Nova/Polaris reciben solo refs provisionales y evidencia semántica permitida, sin bindings o snapshots reales; Atenea es dueña única del tipo propuesto. Mantener el tramo dependiente de estado tras Atlas y justificarlo. La cola aislada de sesión 454632 (85 PASS) se reutiliza, no se duplica.

## Evidencia

Reutilizar pruebas y casos existentes pertinentes; no diseñar nuevos holdouts antes de la fase E2E final. Para trabajo autorizado de implementación, validar el cambio en etapa aislada antes de integrar y después inspeccionar efectos reales según alcance. Diferenciar salida del modelo, lowering, persistencia Markdown/Git, backlinks, reload, replay, revisión y certificación de una misma huella. No invocar proveedor ni DEV/PROD sin autorización aplicable.
