# Mapa de autoridad y procedimientos Odyssey

Este archivo solo enruta a la fuente vigente; no duplica contratos ni evidencia. Consulta el apartado pertinente, no leas el registro histórico completo.

## Orden de autoridad

1. Última decisión explícita del usuario y límites de seguridad.
2. [ADR 0011](../decisions/0011-stage-responsibilities-and-methodology.md): arquitectura, contratos de etapas, estado y método. ADR 0010 conserva únicamente lo no sustituido.
3. Contrato de dominio aplicable, [NoteSchema de producto](../../config/note-schema.json) o esquema de tests inyectado, y evidencia de la misma huella.
4. [Contrato MVP](odyssey-core-note-mvp-contract.md), en su alcance funcional.
5. `AGENTS.md` raíz/local: reglas operativas de este repositorio.
6. Skills y perfiles: procedimientos subordinados; no agregan política de producto.

## Empezar por la sección que aplica

| Necesidad | Fuente normativa | Procedimiento pertinente |
|---|---|---|
| Etapa, consumidor, TRACS o estado | [Contratos de etapa](../decisions/0011-stage-responsibilities-and-methodology.md#contratos-y-responsabilidad-de-etapas), [TRACS](../decisions/0011-stage-responsibilities-and-methodology.md#propiedad-referencias-y-tracs), [estado observado](../decisions/0011-stage-responsibilities-and-methodology.md#estado-de-implementacion-en-la-base-indicada) | [Destino de facts](../../.agents/skills/odyssey-domain-contract/SKILL.md#destino-de-facts), [cola conversacional](../../.agents/skills/odyssey-domain-contract/SKILL.md#cola-conversacional), [inicio](../../.codex/skills/odyssey-start-work/SKILL.md#odyssey-inicio-de-trabajo), [skill steward](../../.codex/skills/odyssey-skill-steward/SKILL.md#odyssey-gobierno-de-skills-e-instrucciones) |
| Cambio de prompt o etapa IA | [ADR 0011: contratos](../decisions/0011-stage-responsibilities-and-methodology.md#contratos-y-responsabilidad-de-etapas) | [Lectura de cadena/prompt](../../.codex/skills/odyssey-prompt-design/SKILL.md#lectura-de-la-cadena), [revisión de etapa/modelo](../../.codex/skills/odyssey-llm-stage/SKILL.md#alcance-de-la-revision) |
| Cambio de código | [ADR 0011: responsabilidades y método](../decisions/0011-stage-responsibilities-and-methodology.md#metodo-de-evaluacion-y-seguridad) | [Antes de editar](../../.codex/skills/odyssey-implement-change/SKILL.md#antes-de-editar) |
| Fallo o discrepancia | [ADR 0011: método y límites](../decisions/0011-stage-responsibilities-and-methodology.md#metodo-de-evaluacion-y-seguridad) | [Diagnóstico primero](../../.codex/skills/odyssey-diagnose-first/SKILL.md#odyssey-diagnostico-primero) |
| Verificación e informe | [ADR 0011: método](../decisions/0011-stage-responsibilities-and-methodology.md#metodo-de-evaluacion-y-seguridad) | [Verificación](../../.codex/skills/odyssey-verify-change/SKILL.md#odyssey-verificacion-de-cambio), [resultados](../../.codex/skills/odyssey-results/SKILL.md#odyssey-resultados-e-informes) |
| Revisión de arquitectura/generalidad | [ADR 0011: autoridad y contratos](../decisions/0011-stage-responsibilities-and-methodology.md#autoridad-limites-y-archivo-historico) | [Reto de arquitectura](../../.codex/skills/odyssey-architecture-challenge/SKILL.md#odyssey-architecture-challenge), [responsabilidad de propiedad](../../.codex/skills/odyssey-generality/SKILL.md#responsabilidad-de-propiedad) |
| Proveedor/coste live | [ADR 0011: seguridad](../decisions/0011-stage-responsibilities-and-methodology.md#metodo-de-evaluacion-y-seguridad) | [Documentación oficial y control](../../.codex/skills/odyssey-live-provider/SKILL.md#documentacion-oficial-y-control-de-gasto) |
| UI o campaña física aislada | [ADR 0011: método](../decisions/0011-stage-responsibilities-and-methodology.md#metodo-de-evaluacion-y-seguridad) | [Chromium/UX](../../.codex/skills/odyssey-ux/SKILL.md#browser-smoke-en-raspberry-pi), [Chromium/E2E](../../.codex/skills/odyssey-dev-e2e/SKILL.md#chromium-disponible-en-raspberry-pi-arm64) |
| PR o post-merge real | Contrato y alcance del cambio revisado | [PR feedback](../../.codex/skills/odyssey-pr-feedback/SKILL.md#odyssey-pr-feedback-procedimiento-actual), [post-merge](../../.codex/skills/odyssey-post-merge/SKILL.md#odyssey-post-merge-procedimiento-actual) |

## No convertir evidencia en política

Los documentos de fases Router/E3/R0/E5, campañas, matrices históricas y `references/legacy-*` son evidencia, no reglas activas, salvo referencia explícita vigente. La certificación MVP N01–N30/N31/N19 corresponde a su huella histórica. Ver límites actuales en [ADR 0011](../decisions/0011-stage-responsibilities-and-methodology.md#estado-de-implementacion-en-la-base-indicada) y el estado de producto solo en su contrato/código/evidencia de la misma base.
