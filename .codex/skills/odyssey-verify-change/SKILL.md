---
name: odyssey-verify-change
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a verify change.
---

# odyssey-verify-change — procedimiento actual

Los checks offline del laboratorio autorizado 26/11/2026 no son certificación E2E; alcance y criterios están en [documento central](../../../docs/experiments/semantic-reference-lab-20261126.md).

**Dirección pos-MVP aprobada (23/11/2026):** [ADR 0010](../../../docs/decisions/0010-post-mvp-sequential-decomposition.md). Primero 10–15 casos inéditos definidos en el siguiente mensaje por usuario/asistente sin que los conozca Codex antes de congelar oráculos; no corregir código entre casos de esa tanda. Validar sobre una única huella CLEANROOM con UI→n8n→Luna→Core→Markdown/Git/backlinks→reload/replay; clasificar los fallos genuinos y no convertir N31 SELF intermitente o N19 espaciado en excusas para ignorarlos. Más adelante PoC de secuencias 2–3 pasos y verificaciones de índice, fallo parcial y replay.

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Para fallos de E2E, consultar primero los resultados existentes y la skill `odyssey-diagnose-first`; registrar el primer fallo por etapa antes del siguiente replay o llamada facturable. Registrar por separado E2E funcional, auditoría pendiente y certificado por huella.

Ejecutar validación NoteSchema producto y tests, tests focalizados de capa, y test de regresión sobre request con ausencia/existencia/ambigüedad, Git, replay. Distinguir `PASS_COMPONENT_ONLY` de E2E navegador real.

No exigir 27/33 pruebas ni cuatro auditores por microcambio. En hitos revisables, auditores independientes Generality, Quality, Testing y Performance en solo lectura sobre SHA estable. Auditoría sin evidencia no da PASS.

**Runner local:** un fallo `pytest: command not found` del Python global NO es un fallo de producto. Antes de bloquear, comprobar venv del worktree o checkout compartido (en el Pi suele existir `../odyssey/.venv/bin/python`), ejecutar `<venv>/bin/python -m pytest` con selección focal y registrar si es componente o E2E. No activar proveedor ni DEV/PROD por encontrar un venv.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.


**Batería de tests:** no declarar regresión MVP por el resultado global de
tests históricos con tipos `concept`/`journal_entry` retirados: etiquetar
cada fallo como `LEGACY_SCHEMA_MISMATCH` u otro motivo físico y documentarlo,
sin borrar ni marcar verde los tests. Reutilizar las pruebas EXISTENTES que correspondan a los cambios del producto y al E2E original. Los tests del supervisor retirado no deben actuar como gate del MVP ni bloquear el trabajo de Codex. El criterio de
producto sigue siendo el E2E original + auditor independiente.


**Idempotencia (evitar falso bloqueo):** el primer request E2E con un ID
dado solo se ejecuta una vez por versión inmutable, salvo arreglo relevante.
El replay del MISMO mensaje con el MISMO request_id está autorizado y exigido.
Debe devolver una respuesta persistida sin replanificar con Luna, cambiar Git
ni disminuir el saldo. Si el replay sí tiene nuevos efectos, eso es fallo real.
