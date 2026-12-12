# Auditoría independiente — Vesta

## Resultado

**PASS** antes de cualquier llamada a Properties. Revisión read-only realizada en una sesión/agente Codex separado: `/root/vesta_independent_audit`. El auditor no editó archivos, no ejecutó tests y no realizó llamadas a proveedores.

## Huella revisada

- Runner: `experiments/semantic_reference_lab/nova_v34_sequential_properties.py`, SHA-256 `422ae293488a89e99f5ab8f11dc404f037dd97a5db756cd1f9107dbfc13b96e3`.
- Tests: `tests/experiments/test_nova_v34_sequential_properties.py`, SHA-256 `fefa2ca8612a3449f76bb3deab325061ee7c0b0f86ed23aa8cfacf6612212044`.
- Prompt Facts: SHA-256 `fe0eb704b81f430458fbf37e9fb30c983f817c24e3b2e7f6b537fb3a536f0308`.
- Prompt Properties: SHA-256 `8be7b47ffda628daf9dec45992882613dd2a952c48537bea5eaaba949b5c0dc4`.

## Hallazgos

La proyección del input Properties conserva `fact` —incluido `null`— y `clarification: null`, y excluye `explanation`. El resto del input se reconstruye desde el contexto V3.4 congelado. La puerta de aclaración/error depende del resultado estructurado, no de IDs de casos; H10 permanece elegible con `fact: null`. La revisión no encontró ramificaciones por frase, nombre, idioma, tipo ordinario u orden; las restricciones de propiedades proceden del esquema dinámico.

El auditor examinó también el delta original de Facts: se retiraron responsabilidades de propiedades y las instrucciones READ incompatibles con esta variante WRITE, manteniendo las reglas generales de propietario, Calendar, SELF, referencias, ambigüedad y hechos aditivos. La evidencia confirma 41 respuestas parseables, 41 IDs únicos correlacionados con recibos liquidados, igualdad entre JSON bruto y parseado y coincidencia entre los inputs/upstream guardados y `preflight.json`. La proyección produce 37 casos elegibles.

## Integridad histórica

El manifiesto de Fase Facts coincide con 16 de 17 archivos listados. La diferencia única es `hitos.jsonl`, que contiene una anotación posterior `continuacion_autorizada`; no se reescribió. Los archivos Facts y los recibos mantienen sus hashes originales. La comprobación de tests offline de esta implementación la ejecutó el implementador por separado: **7 passed**; el auditor no ejecutó tests.
