# Vesta compacta — reparación técnica y auditoría ciclo 02

Fecha: 28/11/2026. Este suplemento conserva intactos el protocolo, el informe de bloqueo y los manifiestos históricos.

## Reparaciones offline

- La comparación del schema trataba la agrupación `anyOf` como parte del contrato estructural. Se cambió el oráculo para expandir las combinaciones target/campo, comparar los esquemas completos de `op` y `value`, required/type/additionalProperties y constraints; el resto del schema se compara exactamente. La reducción se exige en el total de los 37 schemas porque una rama individual puede no agruparse.
- El test de proyección indexaba `payload.input` como dict, aunque el payload almacena JSON serializado. Ahora lo decodifica antes de verificar todos los datos preservados.
- La clave de compactación del runner ahora incluye constraints del schema `field` aparte de su enum. Ramas con distintos patrones no se fusionan. Se añadieron regresiones para constraints sintéticas de campo y restricciones dinámicas de propiedades en el input.
- El manejo ya existente de errores del lote corta ante rechazo presupuestario/guard y HTTP 401/403/429; no reintenta. Límite del runner: 1–5 IDs únicos por proceso; `max_retries=0`.

## Evidencia

- Tests: `../odyssey/.venv/bin/python -m pytest -q tests/experiments/test_vesta_compact.py` → **7 passed**.
- Auditoría independiente read-only: **PASS**, agente `/root/vesta_audit`, sobre la huella actual antes de llamadas live.
- Runner: `dc9410b7c3c927ff3a17762f4559fc6d70b0d01b7b7438547baf6db7b5816697`.
- Tests: `07d94dbdf1c5f2bbada34caaeefaa15b0041a91c13bc5e92da85b9982f7edcc0`.
- Prompt: `320b2302ed2b4a61596194ff8de9d725aa4b881753b6f74d0c9ff7f652a606f0` (sin cambios).
- Facts congelados: `bf91986517dcfdb843f549607c30d7806ff7513145462229ecce625c9d55f87c` (sin cambios).
- Preflight JSONL: `8cdbd98e0f65621d6a2a1f07710c7fe6046fca1ffd84ad7f9f5574f577eb5888` (sin cambios).
- El manifest/checksum previo conserva los hashes previos de runner/tests y por ello no verifica esos dos archivos modificados; los demás artefactos históricos listados sí verifican. No se reescribió.

La reparación no cambia el prompt ni los payloads compactos preparados. Al terminar esta auditoría técnica, antes de abrir la ronda live, aún no se había llamado al proveedor; la ronda autorizada y sus recibos se registran en `informe-final-es.md`.
