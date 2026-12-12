# Vesta compacta — informe de bloqueo

## Estado

La variante y el preflight quedaron preparados, pero el experimento se detuvo antes de ejecutar tests offline o llamadas al proveedor.

La primera auditoría independiente de solo lectura dictaminó **FAIL** porque `run_batch` continuaba el lote después de capturar una excepción que podía representar rechazo del guard. El protocolo indica detenerse ante FAIL y no hacer reparaciones no autorizadas. Se hizo el ajuste técnico mínimo para reutilizar `source.nova_v2._should_stop(error)` y terminar el lote en rechazo de guard, autorización o límite de tasa. El revisor confirmó que ese defecto concreto quedó cerrado en la segunda inspección read-only, pero indicó que la primera auditoría FAIL requiere una nueva autorización para reabrir la puerta de pruebas/live. No se ejecutaron pruebas ni llamadas live.

## Preparación congelada

- Casos elegibles preparados: 37, correlacionados con las respuestas reales de Facts guardadas; cuatro aclaraciones excluidas por el resultado estructurado.
- Mensaje, interpretación de referencias, bindings, fecha de ocurrencia, Facts (incluido `fact: null`) y valores actuales se conservaron en la proyección.
- Tamaño total de inputs: 85,197 → 53,716 bytes (−31,481; −37.0%).
- Tamaño total de schemas: 50,244 → 34,043 bytes (−16,201; −32.2%).
- El prompt cambia únicamente la enumeración de campos de su segundo párrafo. El diff exacto está en `prompt-exact.diff`.
- Configuración preparada: `gpt-5.6-luna`, `low`, `store=false`, 1,400 tokens, cero retries y lotes de máximo cinco.

Estas cifras son del preflight serializado. No son tokens medidos por proveedor, coste ni latencia.

## Auditoría

El auditor fue el agente independiente read-only `/root/vesta_compact_audit`; no editó archivos, ejecutó tests ni llamó al proveedor. Revisó la equivalencia de ramas de schema expandidas por destino/campo y mantuvo un hallazgo bloqueante sobre el manejo de rechazo del guard. Tras el ajuste indicado, confirmó que el hallazgo técnico concreto quedó cerrado, pero no emitió un PASS que reabra la fase live bajo el protocolo. Se requiere nueva autorización del usuario antes de continuar.

## Huella

- Runner final: `experiments/semantic_reference_lab/vesta_compact.py`, SHA-256 `040255644134bc391ae0cf61d4f23e7ee0adb2e9b7ad6ef37297f9f29d901e66`.
- Prompt compacto: SHA-256 `320b2302ed2b4a61596194ff8de9d725aa4b881753b6f74d0c9ff7f652a606f0`.
- Tests preparados, no ejecutados: SHA-256 `f796b3cd568856f458828b811f88fd5ff3c077ea87a259fc8931104094fe0802`.
- Preflight JSONL: SHA-256 `8cdbd98e0f65621d6a2a1f07710c7fe6046fca1ffd84ad7f9f5574f577eb5888`.
- El runner, prompt y tests de Vesta anterior, las respuestas Facts y los artefactos previos no se modificaron.

No se midieron tokens, costes, latencias ni calidad para esta variante. No se llamó a Vesta, Facts, otra IA o upstream; no hubo materialización ni acceso a producción. No se declara PASS experimental.

**Aviso de bloqueo:** enviado directamente por Codex mediante el publicador ntfy existente (`NTFY_SENT`), sin datos de casos ni credenciales.
