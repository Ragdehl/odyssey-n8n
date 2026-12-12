# Reanudación Vesta compacta — resultado del gate offline

Fecha: 28/11/2026. Autorización: [continuación autorizada](continuacion-autorizada.md). Se siguió el [protocolo original](protocolo.md).

## Resultado

**DETENIDO antes de live.** Se ejecutó `../odyssey/.venv/bin/python -m pytest -q tests/experiments/test_vesta_compact.py`: **2 failed, 4 passed**.

- `test_compaction_preserves_every_target_field_value_contract`: las ramas compactas conservan los contratos target/field/value expandidos, pero la comparación exacta de la estructura `properties` contra el schema original falla.
- `test_projection_preserves_message_bindings_fact_and_current_value`: `prepared()` devuelve `payload.input` como texto JSON, mientras el test lo indexa como objeto (`TypeError: string indices must be integers, not 'str'`).

No se modificó ningún archivo para resolver los fallos. No se hicieron llamadas al proveedor ni se inició la ronda de 37 casos. La auditoría independiente se detuvo al fallar este gate; no hay PASS de auditoría para la huella actual y no se autoriza avanzar a live. El auditor confirmó las cuatro huellas congeladas y no editó archivos ni llamó al proveedor.

## Preservación y notificación

El informe histórico de bloqueo y los artefactos congelados permanecen intactos. Después de las comprobaciones, `sha256sum -c checksums.sha256` confirmó todos los hashes históricos (`OK`). Se guardan sus huellas vigentes:

- Runner: `040255644134bc391ae0cf61d4f23e7ee0adb2e9b7ad6ef37297f9f29d901e66`
- Prompt: `320b2302ed2b4a61596194ff8de9d725aa4b881753b6f74d0c9ff7f652a606f0`
- Tests: `f796b3cd568856f458828b811f88fd5ff3c077ea87a259fc8931104094fe0802`
- Preflight JSONL: `8cdbd98e0f65621d6a2a1f07710c7fe6046fca1ffd84ad7f9f5574f577eb5888`

El aviso de bloqueo se envió mediante el publicador ntfy existente (`NTFY_SENT`). No se hicieron cambios semánticos, nuevas iteraciones, llamadas upstream, ni actividad en producto o producción.
