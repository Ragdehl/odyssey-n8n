---
name: odyssey-results
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a results.
---

# odyssey-results — procedimiento actual

Informar la Fase 1 offline autorizada 26/11/2026 como evidencia de componente aislado, según [documento central](../../../docs/experiments/semantic-reference-lab-20261126.md); no llamarla PASS de producto.

**Dirección pos-MVP aprobada (23/11/2026):** [ADR 0010](../../../docs/decisions/0010-post-mvp-sequential-decomposition.md). Distinguir (a) certificado real N01–N30 del 23/11 sobre HEAD `11e48f25` + diff `e442afcf`, (b) N31 SELF intermitente excluido, (c) N19 defecto de renderizado y (d) FUTURA PoC no implementada. Nunca presentar la nueva decisión de descomposición o Apps como código terminado ni los holdouts como ya redactados; para futuras secuencias detallar pasos confirmados, fallo parcial, retry e índice actualizado.

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Reportar tres estados distintos: (a) E2E funcional observado y fingerprint, (b) auditoría independiente del mismo recibo, (c) certificación vigente para la versión congelada. Cero certificados no significa cero casos funcionales. Explicar la causa a partir de la evidencia observada, sin plantillas.

Cada informe describe los mensajes EXACTOS probados, notas/IDs/tipos antes, esquema utilizado, esperado, efecto observado Markdown/Git/recarga/replay, veredicto y causa confirmada o hipótesis.

Para una escritura, cotejar los destinos esperados con los wikilinks físicos del fact y verificar el backlink entrante de cada destino. Un destino contractual ausente —incluido SELF si corresponde— convierte esa ejecución en FAIL aunque un recibo anterior la etiquete como PASS; informar las listas esperada/observada y no inferir backlinks desde los enlaces salientes.

Dar estado real de Codex y bloquear SOLO con causa verificada; indicar lo NO probado y deuda. No presentar como nuevo PASS casos históricos con schema antiguo ni decir 'todo listo' por tests offline.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.
