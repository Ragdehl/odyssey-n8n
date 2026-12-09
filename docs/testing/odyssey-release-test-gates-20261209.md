# Gates de producto e históricos — 2026-12-09

## Alcance

La suite completa sigue disponible con `pytest -q`; este comando no filtra ni oculta ningún test. Los tests clasificados como experimentales llevan el marker estándar `historical_experiment` y se ejecutan juntos con:

```sh
/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -m historical_experiment -q
```

El gate de producto ejecuta:

```sh
/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -m "not historical_experiment" -q
```

El hook de pre-commit usa ese mismo filtro, precedido por Ruff check y Ruff format, y seguido por la validación del NoteSchema canónico. Invoca el `.venv` canónico del proyecto: el entorno temporal de pre-commit no contiene `openai`, una dependencia del proyecto. Los tests existentes que abren sockets de localhost y escriben fixtures sintéticas bajo `~/.local/state/odyssey` requieren ejecución con permisos nativos; no se relajaron. El gate histórico no se invoca desde el commit hook porque parte de su corpus privado/ignorado no está presente en todos los worktrees; sus errores se conservan y se informan explícitamente. Ningún test cambia a `skip`, se borra, ni recibe un oráculo relajado.

## Clasificación revisada por alcance

1. **`tests/benchmarks/`** y **`tests/experiments/`**: todas las pruebas de estas suites protegen evaluaciones, contratos de fase, runners, presupuestos, hashes o recibos de experimentos. La clasificación incluye las pruebas aprobadas de esas mismas suites aunque actualmente pasen; no se seleccionó por los resultados del hook. Los encabezados/módulos describen benchmark, gate, fase o runner, y los casos fallidos observados verifican contratos congelados o dependen de artefactos `docs/experiments/results` ignorados. La excepción de producto es `tests/benchmarks/test_planner_model_contract.py`: protege el contrato actual aceptado del planner y permanece en el gate de release.
2. **Contratos frozen dentro de runtime**: estos tests concretos quedan en el gate histórico porque verifican salidas/corpus del experimento Nova/Vesta/Kronos, no el contrato de la aplicación con fixtures propias:
   - `tests/runtime/test_write_stage_contracts.py::test_frozen_write_stage_payloads_match_validated_nova_vesta_contracts` (N02, facts de Vesta y prompt/resultados de Nova del corpus congelado).
   - `tests/runtime/test_write_stage_contracts.py::test_all_37_eligible_frozen_pairs_keep_nova_vesta_payload_parity` (37 pares frozen y receipts de facts).
   - `tests/runtime/test_write_stage_contracts.py::test_all_frozen_nova_41_and_vesta_37_payloads_inject_only_existing_kronos_results` (corpus frozen de Nova/Vesta/Kronos).
   - `tests/runtime/test_write_stage_contracts.py::test_frozen_first_entity_prompt_keeps_reference_marker_wording` (prompt de experimento que se esperaba en un artefacto ignorado).
3. **Pruebas de producto que antes heredaban fixtures de laboratorio**: permanecen en el gate de producto. Los tests de adapters globales, Nova/Vesta/Kronos y sus constructores usan ahora notas sintéticas explícitas y prompt files temporales solo como input del builder; no evalúan ni sustituyen el contenido de prompts reales. Las comparaciones de prompt/corpus congelado se mantienen en el gate histórico.
4. **Presupuesto fiscal**: `test_m00_clean_synthetic_baseline_and_fiscal_guard` permanece en producto. El módulo guard vigente limita el entorno sintético a `13_000_000` micro-USD, con reserva de `250_000` y cinco llamadas por defecto; tests del propio guard prueban esos valores y el límite superior. M00 esperaba `12_000_000`, cifra previa al aumento autorizado. La expectativa se actualizó a 13M; no se redujo ni retiró la protección.

## Dependencias ausentes y evidencia

Los artefactos históricos `nova-v1-chain-20261128/checksums.sha256`, `nova-v34-sequential-properties-20261128/vesta-facts-source.jsonl`, `kronos-compact-20261129/responses.jsonl` y otros se piden bajo `docs/experiments/results`, ignorado por Git. El checkout local no los contiene; el directorio de backup Samsung mencionado en notas anteriores no está montado/presente y la búsqueda en el estado privado local no encontró esas rutas. No se regeneraron, no se fabricaron y no se alteraron sus hashes. El gate histórico debe dejar visibles los casos que fallan por esas ausencias.

El informe privado en `~/.local/state/odyssey/chips-reference-ui-20261209/release-journey-durable-20261209/` conserva checkpoint, logs completos, listas de IDs fallidos, conteos y estado DEV por ejecución. Los resultados nuevos sustituyen el total 52 anterior solo para describir la clasificación revisada; los anteriores permanecen como evidencia histórica.

## Release

Para autorizar el commit/deploy, deben pasar el gate de producto, `ruff check`, `ruff format --check` y `scripts/validate_note_schema.py`. Luego se ejecuta el gate histórico completo y se informa su número de passes, skips, xfails, IDs fallidos y causa, sin exigir que un recibo privado ausente parezca PASS. El comando completo `pytest -q` seguirá pudiendo reproducir ambas clases juntas. El procedimiento `scripts/odyssey-dev deploy` conserva su autoridad, requisitos de checkout limpio, backup reversible, reconciliación oficial de workflow y readiness; no hay ruta de deploy que omita el hook.

## Resultado de ambos gates — candidato 2026-12-09

- Producto: `1,525 passed, 43 skipped, 2 xfailed, 55 subtests passed`; 504 tests se seleccionaron por el marker histórico.
- Histórico: `419 passed, 48 failed, 37 skipped`; los 48 IDs siguen visibles y se listan en [historical-gate-failures-20261209.txt](historical-gate-failures-20261209.txt). El comando devuelve exit 1 por esos fallos conservados.
- Los 48 se clasifican por sus contratos y dependencias: 8 guards de presupuesto/tamaño congelado; 7 tests Phase 14 Planner V3 incompatibles con el schema/capabilities vigentes; 33 tests que requieren artifacts, manifests, prompts o receipts ignorados/ausentes. No se alteró ninguna expectativa para volverlos verdes.
- M00 fiscal no aparece en fallos: sigue en producto y ahora coincide con el límite vigente de 13M. Las pruebas actuales de la reserva de 250k y cinco llamadas por defecto siguen activas.

## ID por ID de fallos históricos actuales

```text
tests/benchmarks/test_contextual_explainable_v2.py::test_gate_is_frozen_bounded_and_costed
tests/benchmarks/test_phase14_request_plan_v3.py::test_frozen_contract_uses_only_schema_derived_v3_capabilities
tests/benchmarks/test_phase14_request_plan_v3.py::test_frozen_capabilities_remain_historical_after_production_operator_fix
tests/benchmarks/test_phase14_request_plan_v3.py::test_structured_output_and_local_contract_reject_tags
tests/benchmarks/test_phase14_request_plan_v3.py::test_all_24_reference_plans_pass
tests/benchmarks/test_phase14_request_plan_v3.py::test_semantic_ideas_do_not_require_concept_or_tags
tests/benchmarks/test_phase14_request_plan_v3.py::test_date_regressions_remain_recall_first
tests/benchmarks/test_phase14_request_plan_v3.py::test_received_invalid_output_is_critical_evidence_not_transport_retry
tests/benchmarks/test_semantic_set_v10_gate.py::test_v10_reuses_frozen_v8_inputs_and_recalculates_the_successor_ceiling
tests/benchmarks/test_semantic_set_v10_gate.py::test_v10_runner_has_a_distinct_immutable_path_and_refuses_without_confirmation
tests/benchmarks/test_semantic_set_v7_gate.py::test_preflight_is_luna_low_zero_retry_and_cost_bounded
tests/benchmarks/test_semantic_set_v7_gate.py::test_planner_only_recheck_preflight_is_exactly_18_luna_calls
tests/benchmarks/test_semantic_set_v8_gate.py::test_v8_gate_is_frozen_and_preflights_the_reviewed_luna_ceiling
tests/benchmarks/test_semantic_set_v9_gate.py::test_v9_reuses_exact_v8_inputs_and_recalculates_the_successor_ceiling
tests/benchmarks/test_semantic_set_v9_gate.py::test_v9_runner_has_a_distinct_immutable_path_and_refuses_without_confirmation
tests/experiments/test_contextual_ablation.py::test_all_frozen_calls_map_to_the_approved_45_cases_85_references
tests/experiments/test_contextual_ablation.py::test_variants_change_only_the_approved_context_and_system_axes
tests/experiments/test_contextual_ablation.py::test_candidate_evidence_and_order_are_identical_in_all_variants
tests/experiments/test_diagnostic_variants.py::test_atlas_c_log_replays_exact_46_frozen_c_backlinks_calls
tests/experiments/test_diagnostic_variants.py::test_live_runners_refuse_frozen_input_drift_and_repeated_cases
tests/experiments/test_gaia.py::test_frozen_45_dispatches_ten_and_skips_thirty_five
tests/experiments/test_gaia.py::test_v1_runner_receipt_shape_stays_legacy
tests/experiments/test_gaia.py::test_gaia_e_uses_frozen_prompt_full_catalog_and_diagnostic_explanation
tests/experiments/test_ia2_live.py::test_frozen_source_and_safe_noncompiling_receipt
tests/experiments/test_ia2_live.py::test_guard_rejection_is_recorded_without_retry
tests/experiments/test_live_resolution.py::test_frozen_v4_and_original_case_inputs_are_complete_and_unchanged
tests/experiments/test_nova_chain.py::test_frozen_v5_main_receipts_and_nova_fingerprints
tests/experiments/test_nova_comparison.py::test_v3_prepares_same_45_frozen_inputs_and_closed_independent_destinations
tests/experiments/test_nova_comparison.py::test_facts_and_properties_are_independent_41_write_only_projections
tests/experiments/test_nova_v2.py::test_frozen_45_projections_reuse_receipts_and_preserve_v1_schema
tests/experiments/test_nova_v31.py::test_v31_prepares_all_frozen_cases_with_fixed_settings_and_invariants
tests/experiments/test_nova_v32_write.py::test_v32_prepares_only_frozen_write_cases_with_fixed_settings_and_invariants
tests/experiments/test_nova_v34_sequential_properties.py::test_facts_stage_reuses_frozen_v34_inputs_and_only_reduces_write_output
tests/experiments/test_nova_v34_sequential_properties.py::test_specialist_gets_actual_facts_and_full_frozen_semantic_context
tests/experiments/test_nova_v34_sequential_properties.py::test_specialist_is_skipped_for_clarification_or_unparseable_facts
tests/experiments/test_nova_v34_sequential_properties.py::test_empty_creation_fact_is_preserved_for_properties
tests/experiments/test_nova_v34_sequential_properties.py::test_all_saved_facts_responses_project_only_fact_for_eligible_cases
tests/experiments/test_vesta_compact.py::test_compaction_preserves_every_target_field_value_contract
tests/experiments/test_vesta_compact.py::test_projection_preserves_message_bindings_fact_and_current_value
tests/experiments/test_vesta_compact.py::test_actual_facts_gate_and_all_eligible_cases
tests/experiments/test_vesta_compact.py::test_nonempty_factual_evidence_is_retained
tests/experiments/test_write_proposal_frozen_replay.py::test_all_41_frozen_write_outputs_lower_without_cross_chain_substitution
tests/experiments/test_write_proposal_frozen_replay.py::test_41_frozen_write_pairs_materialize_in_isolated_synthetic_vaults
tests/experiments/test_write_proposal_frozen_replay.py::test_kronos_opt_in_replays_existing_partial_corrected_and_exact_dates_physically
tests/runtime/test_write_stage_contracts.py::test_frozen_write_stage_payloads_match_validated_nova_vesta_contracts
tests/runtime/test_write_stage_contracts.py::test_frozen_first_entity_prompt_keeps_reference_marker_wording
tests/runtime/test_write_stage_contracts.py::test_all_37_eligible_frozen_pairs_keep_nova_vesta_payload_parity
tests/runtime/test_write_stage_contracts.py::test_all_frozen_nova_41_and_vesta_37_payloads_inject_only_existing_kronos_results
```
