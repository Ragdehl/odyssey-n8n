# Auditoría de recuperación: NoteSchema, agentes y código — 14/11/2026

**Rama:** `recovery/pre-router-mvp-20261113`. Auditores read-only independientes realizados sobre el checkout antes de reescribir las instrucciones; se conservaron sus dictámenes en esta carpeta. **No se desplegó nada ni se tocaron DEV/PROD.** Codex autónomo E2E permanece desactivado.

## Decisiones del usuario aplicadas

1. El NoteSchema actual elimina `journal_entry` y `concept`. Producto: `project, document, person, calendar_day`. Tests: mismo protocolo más `place, vehicle, book` en definición independiente; la suite de recuperación ya lo utiliza.
2. Un solo fact puede implicar más de una nota física: si se menciona Guille y no existe, crear nota `person` vacía y escribir el fact temporal **solo** en Day del acontecimiento con enlace. No confundir fecha de captura con fecha del hecho.
3. READ devuelve contenido en el MVP; IA de respuesta natural se pospone. `Hola` y 2+ facts fuera de alcance.
4. Un escritor; auditorías de Generality/Quality/Testing/Performance por hito en solo lectura, no cuatro revisiones por cada línea.
5. Recuperar documentación de skills/roles sin revivir políticas antiguas de Router, R0/E5, DEV ni presupuestos.

## Recuperación realizada

- 8 archivos `AGENTS.md` activos (raíz y contextos de .codex, Core, Runtime, Tests, Workflows, Docs y Ops).
- **14 skills Codex** recuperadas de `agent/r0-g01-reviewed-path-finish-20261106` y reescritas con su trigger actual; 14 de 14 pasan el validador oficial de skills. El skill adicional de dominio de `.agents/skills` también valida.
- **5 perfiles TOML nativos** (Builder escritor único y Generality, Quality, Testing, Performance revisores), con los 5 briefs `ops/agent-team/*.md` reescritos. El esquema de informes `ops/agent-team/review.schema.json` recuperado del ref histórico conserva `path/reason/action/evidence/audit_scope`.
- Contrato normativo `docs/architecture/odyssey-core-note-mvp-contract.md`, mapa de jerarquía `instruction-map-recovery.md` y matriz nueva `docs/testing/odyssey-note-test-matrix-v2.md`: **propuestas de tests aún sin aprobación humana por fila**. El catálogo antiguo lleva un aviso HISTÓRICO, no se borra.
- Gate `scripts/check_instruction_contract.py` comprueba tipos, 2 esquemas, 8 AGENTS, 6 docs de contrato, 14 skills y 5 perfiles, sin escribir. 2 tests nuevos comprueban sus invariantes.

## Revisiones Codex independientes (solo lectura)

- **Historia/skills**: se encontraron las 14 skills históricas y el equipo de agentes, más sus instrucciones antiguas contradictorias. Se optó por recuperar mecanismos útiles y **no** copiar el supervisor o la hoja de ruta R0 como vigentes.
- **Arquitectura de código**: existen `UnitTargetPreflight`/`write_target.py`, `Temporal`, `CalendarDayRepository` y capacidad de materializar notas; **no existe evidencia** de que el camino actual inserte el hecho en el cuerpo del Day **y** cree la persona auxiliar vacía con vínculo coherente. La resolución de referencia en modo `reference_lookup_only` no puede crear por sí sola. `atomic_facts.py` asocia cabecera temporal al momento de captura, no propiedad del acontecimiento.
- **Contradicciones/tests**: los tests antiguos asumen `0/1 nota por fact` y siguen usando `concept`/`journal_entry` y schema de producto. Su aceptación no puede reutilizarse como actual con el nuevo contrato. El lector de Calendar aún contiene condicionales por `journal_entry`.

## Hallazgos de código: priorizados (no corregidos por simple suposición)

| Prioridad | Ubicación | Hallazgo comprobado | Acción propuesta |
|---|---|---|---|
| **P0 funcional** | `odyssey_core/write_target.py` + `reference_preflight.py` + `materialization.py` | Falta una ruta probada para crear referencia singular tipada vacía y escribir un fact de acontecimiento en Day, en una sola operación. | Tests C01/C02/C03, luego solución genérica mínima reutilizando resolución y escritura, sin excepción por «Guille» |
| **P0 funcional** | `odyssey_core/atomic_facts.py`, `temporal.py` y `calendar_queries.py` | Las cabeceras de captura no bastan para elegir el día real del fact; Day puede materializarse vacío y mostrar proyecciones en vez de alojar el fact. | Distinguir `happened_at` y `captured_at` con pruebas de ayer/hoy y propietario físico |
| **P0 integridad** | `odyssey_core/application.py` + `materialization.py` | Las unidades se procesan en secuencia con éxito/fallo propio; la compensación de referencias no demuestra rollback atómico para la combinación Day + nueva persona. | Exigir test de fallo intermedio y transacción de todas las materializaciones del fact antes de aceptar «Ayer conocí a Guille». |
| **P1 tests** | `tests/core`, `tests/runtime`, `tests/benchmarks` | Muchas fixtures y asserts históricos usan los tipos retirados y/o schema de producto directamente. Una batería de Core/Runtime se detuvo tras **82 PASS, 12 FAIL**. | Migrar gradualmente la suite activa a NoteSchema específico de tests, reemplazando expectativas semánticas, sin esconder FAIL ni reactivar tipos antiguos |
| **P1 compatibilidad** | `odyssey_core/calendar_queries.py` | Ramas explícitas de `journal_entry` en `_scan`, `month` y `day`. Con NoteSchema nuevo las notas journal ya no validan; estas ramas no sirven a nuevos tipos, pero podrían ser relevantes en una migración de vault antiguo. | Analizar compatibilidad y retirar o encapsular después de aprobar la política de lectura/migración; **no borrar a ciegas** |
| **P2 fuera de alcance** | `workflows/odyssey-online.ts` y `tests/test_odyssey_online_workflow.py` | Diferencias **preexistentes sin commit** de answerer/generación de respuestas naturales. | No incluir ni desplegar en la revisión de notas; conservar sin staging |
| **P2 técnica** | `docs/testing/recovery-e2e-continuous-cases.md` | Evidencia anterior adicional sin commit y ejemplos de `concept` bajo schema antiguo. | Conservar historia, etiquetar sin atribuir PASS a la nueva arquitectura |

**Alcance de auditoría:** inspección estática de rutas relevantes y 3 dictámenes read-only; **no es una prueba formal de ausencia de TODO código muerto** ni un E2E completo de la nueva arquitectura. No afirmar «Core ya funciona con Guille» hasta demostrarlo.

## Verificación ejecutada

- `python3 scripts/validate_note_schema.py config/note-schema.json`: PASS.
- `python3 scripts/validate_note_schema.py tests/fixtures/odyssey-test-note-schema.json`: PASS.
- Validador oficial de skills: **15/15** (14 históricas + dominio) PASS.
- `python3 scripts/check_instruction_contract.py`: PASS, 8 AGENTS + 6 contratos + 14 skills + 5 perfiles + 2 schemas.
- `pytest tests/test_instruction_contract.py tests/test_note_schema.py tests/recovery_mvp`: **30 PASS, 3 SKIP**.
- `ruff check odyssey_core odyssey_runtime --select F401,F811,F821`: PASS; `ruff check` en scripts/tests nuevos PASS.
- Batería extendida `pytest tests/core tests/runtime tests/test_note_schema.py tests/recovery_mvp --maxfail=12`: **82 PASS, 12 FAIL** en primera parada. El primer grupo de fallos se debe a fixtures con tipo `concept` o a expectativas legacy de `journal_entry`. Este estado no equivale a green global.
- Verificados manualmente enlaces locales de la documentación activa: sin rutas rotas detectadas.

## Inyección pendiente en el navegador E2E

Las nuevas pruebas de `tests/recovery_mvp` sí inyectan el NoteSchema de tests, pero el lanzador `tests/recovery_real_e2e/run.sh` solo abre el host y el navegador: **no inicia por sí mismo el runtime ni verifica el `ODYSSEY_SCHEMA_PATH` que carga ese proceso**. Antes de reactivar E2E con IA real, comprobar/instrumentar el runtime sintético para que use explícitamente `tests/fixtures/odyssey-test-note-schema.json`, de manera reproducible. No declarar que toda la batería usa el nuevo schema mientras este paso esté pendiente.

## Riesgo de despliegue

**Cambiar el archivo NoteSchema en esta rama NO MIGRA automáticamente notas antiguas.** Si un vault real contiene `concept`/`journal_entry`, el validador/indexador puede rechazarlo: desplegar el esquema reducido sin una estrategia de compatibilidad sería inseguro. Sin deploy hasta plan de migración o lectura legacy aprobado.

## Siguiente ciclo recomendado (no arrancado)

Usuario valida matriz C01–X03 y relaciones/ambigüedades. Builder implementa desde tests focales, sin tocar Oracle ni desplegar. Tras demostrar casos reales, revisores independientes auditan mismo SHA y comprueban código duplicado/inaccesible. **El supervisor E2E permanece apagado**.
