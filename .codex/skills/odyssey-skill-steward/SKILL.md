---
name: odyssey-skill-steward
description: Resolver contradicciones en instrucciones activas de Odyssey actualizando la fuente propietaria y referencias, sin duplicar reglas.
---

# Odyssey — gobierno de skills e instrucciones

La autoridad de arquitectura/metodología es [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md); el índice está en [instruction-map-recovery](../../../docs/architecture/instruction-map-recovery.md). ADR 0010 y otros documentos mantienen autoridad solo en los alcances no sustituidos que expresen explícitamente.

Ante una decisión nueva:

1. Inventariar instrucciones activas: AGENTS root/local, ADR/roadmap/contrato, skills, agentes/perfiles y política operativa pertinentes.
2. Distinguir fuente normativa, evidencia histórica, estado implementado/experimental y propuesta.
3. Identificar la instrucción y su dueño que contradicen la decisión; actualizar esa fuente y enlaces descendentes. Preservar recibos/resultados históricos.
4. No añadir una segunda regla paralela, automatización, supervisor, validador semántico, plantilla obligatoria o gate propio para resolver inconsistencia documental.
5. Revisar referencias, límites de autoridad, no-alcance, archivos fuera de alcance y cambios no relacionados del worktree.
6. Pedir auditoría independiente read-only cuando el cambio afecte varios niveles normativos o contratos de etapas.

No modificar instrucciones globales de Codex/otros proyectos. No editar prompts congelados, runtime, schema, proveedor o guard en una actualización documental. La aprobación de una arquitectura futura no significa que esté implementada.
