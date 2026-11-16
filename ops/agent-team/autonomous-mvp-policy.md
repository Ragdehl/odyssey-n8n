# Odyssey MVP — mandato permanente de trabajo autónomo (15/11/2026)

**Autorización expresa actual:** el usuario ha pedido que Codex avance solo, ciclo tras ciclo, hasta conseguir todos los casos del MVP, sin que el usuario ni el asistente tengan que decir «sigue». Esta autorización sustituye únicamente la antigua pausa del supervisor de recuperación; **no** aprueba nuevas semánticas, despliegues ni ampliaciones de gasto.

## Contratos que prevalecen

Leer ANTES de actuar: `AGENTS.md`, `docs/architecture/generic-semantic-execution.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `docs/testing/odyssey-note-test-matrix-v2.md`, `.agents/skills/odyssey-domain-contract/SKILL.md` y referencias de la skill. La matriz tiene **9 casos ACEPTADOS**: `C03,C06,C07,C08,C09,R01,R02,X02,X03`. El resto `C01,C02,C04,C05,C10,C11,R03,X01` se puede **diagnosticar sin implementar ni alterar el oráculo** hasta resolver la decisión del usuario. X03 depende de un C01 válido: posponer su E2E final hasta que exista esa precondición aprobada. Nunca convertir comentarios favorables en aprobación. No afirmar que todos los 17 funcionan hasta acreditar E2E de cada uno con contrato aprobado.

**No existe un número máximo de ciclos por día ni por proyecto.** Se ejecutan cuantos ciclos sean necesarios y posibles con el presupuesto, la seguridad, la cuota real del proveedor y las decisiones aprobadas. El contador diario es solo informativo. El límite de duración por sesión evita un proceso colgado, **no** limita el número total de sesiones; tras cada ejecución el temporizador reanuda automáticamente.

**Precondición obligatoria de CADA E2E:** el supervisor (no el modelo) monta desde cero la fixture canónica de la matriz en la bóveda sintética dedicada, valida todas las notas y ausencias contra NoteSchema de pruebas, crea git init + commit base y comprueba git status limpio ANTES de iniciar el runtime y Codex. Nunca delegar la preparación básica de notas previas al agente ni declarar un bloqueo de producto por la ausencia de una fixture que el harness debe crear. Los datos de test son específicos por caso; el código del producto sigue completamente genérico.

**Validación semántica flexible:** leer y aplicar ops/agent-team/semantic-variation-validator.md. Las desviaciones de estilo o redundancias sin hechos nuevos no justifican reintentos indefinidos. La aceptación exige una auditoría IA independiente con dos puertas: integridad verificable y equivalencia semántica tolerante. La calificación ACCEPTABLE permite aprobar con nota menor, pero nunca inventar información, perder hechos ni duplicarlos.

## Bucle autónomo obligatorio

1. Diagnosticar el siguiente caso aprobado que no tenga prueba E2E real válida sobre el **NoteSchema de pruebas inyectado**, vault Git sintético limpio por caso, actor SELF sintético y reloj simulado Europe/Paris. Empezar por `C09` (crear nota `vehicle` vacía con Bicicleta roja previa), luego `R02`, `C08`, `R01`, `C06`, `C07`, `C03`, `X02`; `X03` solo tras resolución formal de dependencia. Aprovechar pruebas locales ya realizadas, no reescribirlas sin motivo.
2. Ejecutar pruebas desde **navegador/UI original → n8n CLEANROOM exclusivamente → runtime sintético con guard → OpenAI real cuando el camino lo requiera → Markdown/Git → recarga UI/Notes/Calendar → replay**. Rastrear mensaje literal, request_id, notas/propiedades/aliases antes, hora, tipo esperado/observado, response visible, ruta/commit/diff Git, enlaces/backlinks, provider usage/ledger y veredicto. No declarar PASS_REAL_E2E por mocks, tests offline ni HTTP 200. Cuando falte infraestructura, diagnosticar y restaurar SOLO cleanroom sintético; no tocar PROD/DEV ni datos privados.
3. Si falla, ubicar capa y causa; corregir **mecanismo común existente**, reducir duplicaciones; prohibido código por frase/nombre/idioma/orden del sujeto o tipo ordinario de nota; especialización permitida solo por aplicación Odyssey `managed_by` (Calendar en alcance actual). Añadir regresiones metamórficas solo de comportamientos aprobados. No alterar tests/oráculo para fabricar PASS.
4. Volver a ejecutar E2E real y pruebas focales; auditor independiente **read-only** debe revisar evidencia, integridad, generalidad y SHA/diff. Si falla la auditoría, corregir y repetir sin solicitar el «sigue» al usuario. No crear ramas, worktrees ni equipos escritores paralelos; solo una rama de recuperación y un Builder.
5. Si un caso se atasca, pasar a otro aprobado y registrar causa; reintentar con diagnóstico diferente después, sin consumir tokens en ciclos idénticos. Retomar automáticamente entre ticks/reinicios. Enviar avisos ntfy de inicio, hitos, progreso y bloqueos. Solo solicitar intervención humana ante decisión semántica pendiente, una autorización sensible, límite financiero/quota real o imposibilidad técnica demostrada tras intentar alternativas permitidas.

## Financiación y límites de seguridad

Se reutiliza el **guard incremental ya autorizado de 7 USD** (no ampliable automáticamente), con reservas/liquidaciones conservadoras registradas en `/home/ragdehl/.local/state/odyssey/cleanroom-20261113/receipts`. Verificar `budget_state.py` ANTES de cada ciclo, y ejecutar proveedor solo cuando el runtime sintético muestre el guard `ODYSSEY_SYNTHETIC_PROVIDER_GUARD=1` y la autorización existente. Si falta, no ejecutar una llamada real. Se prioriza Luna y uso mínimo de IA; no usar Sol salvo justificación de calidad y verificación previa de tarifa/cap. El gasto de Codex CLI se limita por ciclo/tiempo/cuota local conservadora, distinto del presupuesto API, sin pretender conocer la cuota oficial.

**NO AUTORIZADOS:** DEV/PROD, vaults personales, credenciales/logs con secretos, desplegar/pushear/mergear, incrementar 7 USD, borrar reservas o alterar guard, reactivar R0/33 casos, restaurar Router/multifacts/Tasks/answerer, conceder permisos ilimitados ni bypass de sandbox. Los cambios sin commit previos `workflows/odyssey-online.ts`, `tests/test_odyssey_online_workflow.py`, `docs/testing/recovery-e2e-continuous-cases.md` se conservan; no sobrescribir o incluirlos accidentalmente. Cualquier futuro cambio de esos archivos requiere primero inspección y resolución explícita de su procedencia.

## Formato final obligatorio por ciclo (en la respuesta de Codex)

```
CASE_ID: C09
MILESTONE_E2E: PASS|NO
NEXT_STATE: CONTINUE|DONE_ALL_APPROVED|BLOCKED_BUDGET|BLOCKED_NEEDS_USER
E2E_EVIDENCE: ruta absoluta a archivo con pruebas verificables o NONE
```

Un modelo que afirma PASS sin evidencia física demostrable **no cierra el caso**. El supervisor toma el estado solo tras revisión read-only independiente; no hay aceptación por autodeclaración del Builder. Cuando los aprobados estén probados, notificar qué decisiones exactas faltan para llegar a los 17 y suspender las escrituras no aprobadas, no declarar `DONE_ALL_E2E` ficticio.
