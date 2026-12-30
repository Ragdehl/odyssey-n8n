---
name: odyssey-start-work
description: Iniciar trabajo de Odyssey comprobando autoridad, etapa, alcance, worktree y evidencia existente.
---

# Odyssey — inicio de trabajo

Consultar [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md), [mapa normativo](../../../docs/architecture/instruction-map-recovery.md), contrato de dominio y protocolo experimental si aplica. ADR 0010 sigue en vigor solo en las partes no sustituidas; no asumir que el gate de holdout previo o su orden de Apps continúan activos.

1. Confirmar objetivo, autorización y etapa frente al [objetivo vigente](../../../docs/architecture/functional-roadmap.md#objetivo-y-orden-vigente-edgar-26122026). Desde el 26/12 es un MVP web multiusuario como portfolio: no abrir trabajo en lo aparcado (Android/APK, notas compartidas, Quirón, agentes nuevos) sin decisión nueva de Edgar.
   Diferenciar implementado, experimental, congelado y propuesto.
2. Inspeccionar `git status`, HEAD, caller, recibos/artefactos, contratos, schema de producto/test y agentes activos pertinentes. Preservar todos los cambios ajenos del worktree.
3. Determinar el dueño de la semántica y el consumidor de cada output. No planificar integración/cambio de prompt porque una etapa aparezca en ADR.
4. Usar Goals y permisos nativos; un escritor. Revisores read-only cuando aporten valor real.
5. Distinguir trabajo aislado, integración y E2E. Holdouts nuevos se reservan al E2E final y no se anticipan al implementador.

## Cola de operaciones aprobada (30/11/2026)

La cola es funcionalidad de producto, no supervisión de agentes. Consultar el addendum de cola en ADR 0011. Registrar el orden de entrada antes de preparar; preparación sin acceso al vault; un consumidor por espacio desde Atlas hasta efecto visible/READ. Reutilizar `RequestPlan`, `DependencyEvidence`, `PendingWorkRepository` solo para su cometido real, persistencia SQLite ya usada y la idempotencia existente. No afirmar integración runtime si la cola aún no está cableada. No añadir locks propios, brokers ni framework distribuido. Efecto incierto al reinicio queda en atención, sin retry automático.

El addendum ampliado de 30/11/2026 actualiza la preparación: decisiones independientes del estado de notas van antes de Atlas y en paralelo al estar disponibles los inputs. READ comparte la barrera por espacio con WRITE. La cola aislada de sesión 454632 (85 PASS) es evidencia preservada, no integración de producto.

No activar proveedor, DEV/PROD, despliegue, supervisor o gasto sin autorización. Si sandbox/fixture/runner falla, diagnosticarlo aparte del producto; reutilizar comandos existentes y permisos nativos puntuales. Para el laboratorio semántico aislado seguir solo su [documento central](../../../docs/experiments/semantic-reference-lab-20261126.md).
