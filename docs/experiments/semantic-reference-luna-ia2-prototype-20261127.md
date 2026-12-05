# IA2 aislada: evidencia de diseño y contrato

**Alcance:** primer adaptador experimental en `experiments/semantic_reference_lab/`. No modifica el producto, `odyssey_core`, IA1/V4, sus recibos, runtime, índices ni frontend. No ejecuta búsquedas, preflight, escrituras o persistencia. El cliente se inyecta; esta implementación no crea uno ni lee credenciales.

## Recorrido

`build_ia2_request` transmite el texto original y el JSON IA1 íntegros, el NoteSchema recibido, capacidades de lectura y escritura derivadas por los builders compartidos, el reloj y el contexto conversacional entregado. El modelo devuelve una sola respuesta con el contrato de `luna_experimental_result_json_schema`. `interpret_ia2` decodifica el envoltorio y llama a `validate_luna_experimental_result`: READ se valida como acción compartida; WRITE semántico pasa por `decode_semantic_write_action` y `compile_semantic_write`, que produce `WriteAction`. `interpret_ia2_with_receipt` permite conservar la respuesta cruda para inspección offline. No hay segundo ciclo IA2/herramientas obligatorio ni búsqueda repetida en este adaptador.

La identidad sigue siendo una propuesta semántica: el compilador no asigna IDs ni confirma existencia. Cuando una aplicación existente consuma el `RequestPlan`, la resolución y preflight compartidos siguen siendo autoridad. Esta prueba no integra el adaptador en `execute_request` ni demuestra ese recorrido físico.

## Cobertura semántica considerada

La revisión de las 45 salidas congeladas y adjudicaciones se usó para inventariar capacidades generales, sin copiar frases ni resultados al prompt: preservar la proposición original junto a IA1; mantener por separado roles, SELF como evidencia no autenticadora, tipo explícito frente a inferido, owner frente a destino; distinguir criterios de búsqueda de valores nuevos y de identidades; conservar lectura de contenido y backlinks y cardinalidad solicitada; representar ambigüedad y creación solo con tipo respaldado por NoteSchema; preservar correcciones, negación y atribución; y tratar una fecha de ocurrencia como Calendar solo cuando el contrato gestionado y el significado de ocurrencia lo justifiquen. Esto es revisión de cobertura de diseño, no nueva evaluación de Luna.

## Tamaños observados

Medidos con el NoteSchema sintético `tests/fixtures/odyssey-test-note-schema.json` en el entorno provider-gates:

| Componente | Bytes JSON/UTF-8 |
|---|---:|
| Instrucciones estáticas IA2 | 2.697 |
| NoteSchema de fixture | 7.416 |
| Input completo con schema, capacidades y reloj derivado | 20.323 |
| Schema IA2 de salida | 101.316 |
| Schema PlannerResult inline existente | 168.754 |
| Schema PlannerResult compacto existente | 82.730 |

El schema IA2 usa el generador experimental compartido: parte del PlannerResult compacto y añade la variante semántica de WRITE con tipos, filtros, propiedades y recursos gestionados dinámicos. Es mayor que PlannerResult compacto solo porque incluye esa variante; es más pequeño que el schema inline de PlannerResult solo en esta fixture. Se conserva completo porque sus campos cerrados y restricciones alimentan el decoder/compiler real. Sustituirlo por un schema artesanal menor duplicaría el contrato o requeriría bajar otra representación; eso no se justificó para esta primera prueba. Los tamaños dependen del NoteSchema inyectado. El input completo incluye deliberadamente NoteSchema y proyecciones derivadas para que IA2 tenga ambas fuentes pedidas; no es una medición de tokens ni de coste.

## Evidencia offline y límites

`tests/experiments/test_ia2.py` usa un cliente falso para verificar el payload exacto, preservación de original/IA1, capacidades dinámicas, una llamada, compilación WRITE y validación READ. Las pruebas no prueban comprensión de modelo, resolución contra notas existentes, SELF autenticado, backlinks físicos, persistencia, índice, reload o replay. Frontend, backlinks e índices siguen diferidos por decisión del usuario. No se hizo llamada a proveedor ni se ejecutó la batería live de 45 casos.

## Primera comparación real autorizada — 27/11/2026 19:52 CET

El usuario autoriza probar la versión IA2 de Codex sin modificar prompt, contrato ni modelo antes de valorar si conviene trasladar la inferencia de tipos al buscador. Reutilizar los 45 resultados V4 congelados, NoteSchema sintético y reloj 2026-11-14 12:00 Europe/Paris. IA2 Luna Low, max_output_tokens 2048; prompt SHA `a4c67f3f093a71875c93609e115590cab8fee38591a8787957ff5ba4e7e50859`, schema salida SHA `7682380b245353f4d66424a15310b0f25cdcd251838b0d9d5644cfe10c52b317`, schema fixture SHA canónico `5b0e6140f10813185b790dcc4349cab29e5487d4d0157f6963c493bde5747b90`. Runner aislado `ia2_live.py` reutiliza adaptador y guard, registra original/V4, salida cruda/compilada, hashes, latencia, uso y outcome; no reintenta, no detiene ante error de compilación, sí ante guard rechazado o HTTP 400/401/403/429 sistémico. 34 pruebas offline y Ruff PASS. Payloads 134403–135207 bytes por serialización JSON ordinaria, bajo límite guard 256000. Saldo inicial observado $3.778557; máximo cinco llamadas por proceso y guard vigente. Sin resolución, índices, backlinks, front, persistencia ni producto. Resultados `results/luna-ia2-v1-low-original45-live-20261127.jsonl`.
