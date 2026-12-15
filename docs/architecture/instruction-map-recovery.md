# Mapa normativo Odyssey — responsabilidades de etapas y autoridad

**Vigente desde 29/11/2026.** La fuente de arquitectura/metodología es [ADR 0011](../decisions/0011-stage-responsibilities-and-methodology.md). ADR 0010 conserva decisiones no sustituidas: no restaurar Router/E3, y descomponer solo mensajes complejos en peticiones simples ejecutadas secuencialmente. ADR 0011 reemplaza el gate único de 10–15 holdouts previo a cualquier avance y el orden fijo de Apps; los holdouts nuevos pertenecen a E2E final. Los estados/certificaciones históricos se consultan en sus informes y no se trasladan a esta huella.

## Orden de autoridad

1. Última decisión explícita del usuario y límites de seguridad.
2. [ADR 0011](../decisions/0011-stage-responsibilities-and-methodology.md) para arquitectura de etapas/método; ADR 0010 para las partes no sustituidas; roadmap como índice del estado.
3. Contrato de dominio activo para la operación, [NoteSchema de producto](../../config/note-schema.json) o esquema de tests inyectado —no mezclarlos— y evidencia de la huella relevante.
4. [Contrato MVP](odyssey-core-note-mvp-contract.md) dentro de su alcance funcional. Esta ADR no reescribe comportamiento de producto que no aborda.
5. `AGENTS.md` raíz y local; `.agents/skills/odyssey-domain-contract/SKILL.md` interpreta contratos sin agregar política de producto.
6. Skills, perfiles de agentes y política operativa son procedimientos subordinados, no nuevas reglas de producto.

## Mapa de etapas y evidencia

ADR 0011 contiene el mapa canónico de responsabilidad, inputs, outputs, consumidor, schema/contexto, límites y estado para Hermes (antes Luna), Polaris, Atom, Orfeo, Nova Facts, Atenea, Atlas/Core resolver, Gaia, Vesta Properties, Kronos, Core/Writer, READ y Apolo. No duplicar ese mapa completo en las skills. La etapa global Hermes/Polaris/Nova/Atom/Orfeo está aprobada para implementación mínima sobre adapters y composición existentes; esto no afirma que Atom/Orfeo tengan caller integrado hasta verificarlo en código.

| Etapa | Instrucción/práctica principal | Skill/rol |
|---|---|---|
| Diseño/cambio de prompt de cualquier IA | Revisar cadena y prompt efectivo; confirmar productor, significado, null/abstención, consumidor; no retocar prompts congelados sin autorización específica. | [`odyssey-prompt-design`](../../.codex/skills/odyssey-prompt-design/SKILL.md) |
| Cambio de modelo o responsabilidad de etapa | Contrato de entrada/salida, settings y dependencias; cambio de prompt también requiere prompt-design. | [`odyssey-llm-stage`](../../.codex/skills/odyssey-llm-stage/SKILL.md) |
| Trabajo nuevo | Consultar autoridad, mapa, estado del worktree y alcance; verificar si etapa/caller está implementado o solo propuesto. | [`odyssey-start-work`](../../.codex/skills/odyssey-start-work/SKILL.md) |
| Implementación | Un escritor; dueño mínimo; validar contrato sin lógica semántica por frase/caso. | [`odyssey-implement-change`](../../.codex/skills/odyssey-implement-change/SKILL.md) y rol [builder](../../ops/agent-team/builder.md) |
| Fallo | Recibos/trazas existentes primero; localizar primer límite divergente y separar producto, etapa, fixture, validador y entorno. | [`odyssey-diagnose-first`](../../.codex/skills/odyssey-diagnose-first/SKILL.md) |
| Arquitectura y reutilización | Comparar capacidades existentes, separar dirección oficial de estado implementado y remover contradicciones antiguas. | [`odyssey-architecture-challenge`](../../.codex/skills/odyssey-architecture-challenge/SKILL.md) |
| Generalidad/seguridad/calidad/tests/rendimiento | Revisiones read-only independientes según riesgos/hito; no cuatro gates por microcambio. | [`odyssey-generality`](../../.codex/skills/odyssey-generality/SKILL.md), [`ops/agent-team`](../../ops/agent-team/README.md) |
| Cambios de output IA | Trazar efectos downstream directos/indirectos y reportar compatibilidad/adaptación en lenguaje natural. IA→IA no añade validadores de output; Core comprueba solo argumentos de la operación concreta. | [ADR 0011](../decisions/0011-stage-responsibilities-and-methodology.md), [`odyssey-prompt-design`](../../.codex/skills/odyssey-prompt-design/SKILL.md), [`odyssey-llm-stage`](../../.codex/skills/odyssey-llm-stage/SKILL.md) |
| Verificación e informe | Reutilizar contratos/casos disponibles; nuevos holdouts en E2E final; diferenciar evidencia aislada, física, auditoría y certificación. | [`odyssey-verify-change`](../../.codex/skills/odyssey-verify-change/SKILL.md), [`odyssey-results`](../../.codex/skills/odyssey-results/SKILL.md) |
| Coste real de proveedor | Solo con autorización y guard vigente. Esta metodología no amplía presupuesto ni cambia credenciales. | [`odyssey-live-provider`](../../.codex/skills/odyssey-live-provider/SKILL.md) |

## Contratos globales aprobados — 30/11/2026

- Hermes entrega proposición fiel, referencias y explanation, sin `intent`. Cada referencia corresponde a una identidad; `self_claim` solo identifica la referencia que ES SELF. Una entidad relacionada con SELF y SELF permanecen como referencias separadas.
- Atom produce `units[]` con `fact` nullable e `instructions[]`, más explanation. Explicita contexto recuperable, no fecha normalizada, intención ni entidades. Las instrucciones generales se aplican donde corresponda; consultas/órdenes sin fact conservan `fact: null`.
- Orfeo elige operación y dependencias por unidad. Usa solo capacidades y composiciones de alto nivel existentes, evita llamadas innecesarias y paraleliza solo cuando sea seguro. `intent` actual debe migrarse antes de retirarse.
- Polaris decide destino factual. Afirmación ordinaria: primera entidad mencionada, contando SELF como sujeto implícito. Calendar solo con día exacto de ocurrencia sustentado por Kronos; pasado impreciso y fecha descriptiva de entidad no son Calendar. Destino explícito puede omitir Polaris sin omitir controles de Core.
- Nova redacta fact y enlaces fieles para el destino recibido; no elige destino, no crea entidades ni propiedades. Explanation se conserva en las etapas que la producen. Vesta puede conservar el estado actual mientras Nova mantiene su historial factual.
- READ usa retrieval existente. Apolo/answerer sigue pendiente; no ampliar herramientas, permisos ni modificar n8n. H15 es fronterizo y no es objetivo de ajuste por caso.
- Estado de código inspeccionado: `SequentialWritePlanner` todavía bifurca por `luna.intent`, y Nova Facts todavía devuelve destino junto al texto; no se encontró caller de Atom/Orfeo. Estos son los límites concretos para la implementación, no evidencia de que los contratos ya estén integrados.

Otras skills vigentes: `odyssey-ux`, `odyssey-dev-e2e` (certificación funcional únicamente en aislamiento explícito; en DEV desplegado solo health, versión y procedencia, según `AGENTS.md`), `odyssey-pr-feedback` y `odyssey-post-merge` (solo evento real correspondiente), `odyssey-skill-steward` (contradicciones). Son procedimientos; consultar su ámbito, no importar sus referencias legacy como normativa.

## Metodología operativa resumida

- Una responsabilidad por etapa. IA interpreta; código ejecuta y comprueba integridad técnica/seguridad.
- Experimentos aislados, una variable por ciclo, entradas/configuración congeladas y repetición de los mismos casos para medir estabilidad. No inventar tests intermedios por recibir una adjudicación.
- Antes de integración, estabilizar etapas y consumidor. Al final: E2E regresión conocida, E2E ciego y rendimiento; inspeccionar trazas y efectos Markdown/Git/backlinks/reload/replay.
- Holdouts se congelan antes de que los conozca quien implementa y no se incluyen como ejemplos de prompt. No comparar salidas por igualdad de frase ni hacer de un auditor un supervisor obligatorio.
- Entre IAs, parsing/transporte técnico es lo único necesario: no añadir validadores de outputs ni duplicar restricciones que ya controla el proveedor; una salida incompleta utilizable puede pasar a la siguiente IA con su mensaje/contexto. En fronteras Core se conservan solo los argumentos técnicos necesarios para la operación concreta (IDs/referencias, permisos, NoteSchema dinámico, formato ejecutable, atomicidad/replay y aislamiento). Un posible falso rechazo se reporta antes de retirar un guard existente.

## Estado que no debe confundirse

- Luna V5 tiene resultados de la batería de 45 entradas; eso no certifica otras etapas.
- Atenea: 113/113 orientaciones de primera ronda aceptadas por el usuario, fallback global decidido; no significa integración ni estabilidad de repeticiones.
- Gaia E está congelada con hashes en su decisión; el runtime auditado sigue llamando V2-log.
- Atlas/Core conserva hallazgo Top-5 de recuperación y la shortlist aún requiere evaluación; no presentar Top100/fallback como cableado.
- Kronos tiene diseño/prompt/schema propuestos y una primera ronda compacta aislada de 18 casos ejecutada con proveedor; véase `docs/experiments/results/kronos-compact-20261129/`. No existe caller de producto, runtime ni integración; la separación Kronos/Luna sigue siendo propuesta.
- READ E2E y los E2E integrados de la nueva cadena siguen pendientes. La certificación MVP de noviembre pertenece a su propia huella histórica.
- Diez fallos Core históricos carecen de un baseline completo equiparable; no se imputan a las etapas nuevas ni se ocultan. Mantener esa limitación junto con la deuda READ/E2E al evaluar avance.

## Documentos históricos

[ADR 0010](../decisions/0010-post-mvp-sequential-decomposition.md) conserva texto/evidencia del 23/11 con nota de supersesión parcial. La parte inferior histórica de [functional-roadmap.md](functional-roadmap.md), matrices antiguas, resultados previos y `.codex/skills/*/references/legacy-20261106.md` se conservan como evidencia, no instrucciones activas. Las contradicciones se resuelven en el dueño de la norma; no se añade una nueva capa de excepciones.
