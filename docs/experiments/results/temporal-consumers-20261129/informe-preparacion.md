# Preparación offline: consumidores Nova/Vesta/Core de Kronos

**Estado de preparación offline:** variantes exactas y ruta opt-in listas; auditorías independientes Generality y Testing: PASS. No hubo llamadas a proveedor durante esta preparación. No integra la ruta en composición de producción ni cambia READ, Tasks, Events o el esquema activo.

## Fuentes congeladas y sucesoras

| Etapa | Fuente congelada | SHA-256 fuente | Variante sucesora | SHA-256 variante |
|---|---|---|---|---|
| Nova Facts V3.4 secuencial | `experiments/semantic_reference_lab/nova_v34_sequential_facts_prompt.txt` | `fe0eb704b81f430458fbf37e9fb30c983f817c24e3b2e7f6b537fb3a536f0308` | `experiments/semantic_reference_lab/nova_v34_kronos_facts_prompt.txt` | `55f33d400f549b1ced2e5bf4ff46329b9e959825bce2ef1e202325ca33686a36` |
| Vesta compacta | `experiments/semantic_reference_lab/vesta_compact_properties_prompt.txt` | `320b2302ed2b4a61596194ff8de9d725aa4b881753b6f74d0c9ff7f652a606f0` | `experiments/semantic_reference_lab/vesta_compact_kronos_properties_prompt.txt` | `5e677dad1350213c59169e302852c41b950ca4e694db75b0162379ee6b520d6f` |

Deltas legibles: [Nova](nova-v34-kronos-facts.delta.diff), [Vesta](vesta-compact-kronos-properties.delta.diff). Las fuentes congeladas siguen presentes sin cambios. Las variantes organizan las instrucciones en OBJECTIVE / INPUT / OUTPUT FIELDS / CONSTRAINTS, eliminan la fecha duplicada de Luna del input y reciben el resultado Kronos como campo separado cuando existe. Nova conserva decisión de hecho y destino y emite además `calendar_date` exacto o null, vinculado al hecho/destino Calendar que seleccionó. Vesta conserva solo su responsabilidad de propiedades y salida mínima `properties`; no devuelve explicación diagnóstica.

## Contrato y matrices

- Nova usa los mismos 41 casos WRITE de Facts V3.4: N02, N05, H01, N01, N03–N16, N18–N25, N27–N30, H02–H06, H08–H12, H14–H15. Vesta conserva el subconjunto de 37 casos que tuvo Facts sin clarificación: N02, N05, H01, N01, N03–N14, N18–N25, N27–N30, H02–H06, H08, H10–H12, H14. Son únicamente casos existentes.
- Configuración original preservada en los payloads: `gpt-5.6-luna`, reasoning `low`, `max_output_tokens=1400`, `store=false`. El schema de NoteSchema de test sigue inyectado por caso; no se cambia el schema activo del producto.
- [Schemas JSON exactos por caso](schemas-optin-por-caso.json) conserva las 41 salidas Nova y 37 salidas Vesta dinámicas derivadas del NoteSchema de cada caso. El schema Vesta depende de bindings/NoteSchema, no de la respuesta concreta Nova; su input preview sigue basado en Facts anterior. El schema Kronos original está en [`schema-compacto.json`](../kronos-compact-20261129/schema-compacto.json).
- Nova output: `fact`, `clarification`, `calendar_date`; la fecha es string/null y la validez de fecha se comprueba solo al bajar el argumento concreto de Calendar mediante el normalizador Core existente. Vesta output: `properties` dinámicas según NoteSchema. No se añade validador IA→IA ni explicación como gate.
- [Preflight offline por caso](preflight-optin-payload-hashes.json) registra hashes de prompt, schema, payload e input para los 41 payloads Nova y los 37 previews Vesta, más la procedencia temporal. [Los cuerpos de payload exactos](payloads-optin-por-caso.json) permiten recalcular sus hashes íntegros; Vesta mantiene marcada la procedencia de Facts V3.4 anterior. El schema Kronos usado previamente conserva SHA-256 `ebfb19d752bb59bb84625cefd8f1aa9f819649ccf423cf8912ba314153b20363`; sus settings congelados son `gpt-5.6-luna`, `low`, 2048, `store=false`. Los 1400 tokens corresponden a Nova/Vesta.
- Hay 18 salidas Kronos reales ya existentes en el artefacto compacto; nueve se solapan con la matriz de consumidores. Para el resto de los casos Nova, `temporal_interpretation` se omite como “Kronos no fue llamado”; no se sustituye por un resultado vacío. Una salida llamada con `expressions: []` se pasa como resultado presente.
- Los hashes Vesta son solo rehearsal: su Facts input usa las respuestas anteriores V3.4 porque todavía no existe salida de la Nova sucesora. No sirven como payload final para una ronda live; si se autoriza evaluar después, se regenerarán a partir de las respuestas reales de Nova sucesora. Este paquete no lanza ni solicita ninguna llamada implícitamente.

El input successor conserva mensaje original, interpretación/proposition y referencias Luna, bindings, menciones sin binding, definiciones NoteSchema, propiedades leídas y capacidades de Calendar. Añade la interpretación temporal por separado cuando está disponible. No pasa `luna.occurred_at` ni una fecha resuelta derivada de Luna. Vesta recibe el resultado de Nova y Kronos, pero no decide hecho, destino, identidad ni fecha de operación.

## Implementación opt-in preparada

- `GuardedWriteStageAdapters` tiene dos adaptadores sucesores que hacen parseo JSON y pasan los campos semánticos sin exigir `explanation`, orden literal ni shape adicional fuera del parseo de objeto.
- `SequentialWritePlanner` mantiene `kronos_write_opt_in=False` por defecto; solo la opción explícita dirige la planificación a Nova/Vesta sucesoras. No se cableó `composition` ni se activó proveedor.
- El lowerer Core reutiliza `normalize_iso_date` para validar el argumento concreto de Calendar. Si Nova selecciona Calendar sin una fecha exacta utilizable, retorna `CALENDAR_DATE_UNAVAILABLE`; no adivina fecha ni dueño. El destino para un hecho temporal sin día exacto sigue siendo decisión de producto cuando Nova no pueda seleccionar un destino soportado: se pide aclaración, sin heurística.
- Replay físico offline en bóveda sintética cubre fecha parcial con destino ordinario, fecha exacta Calendar y corrección/múltiples expresiones. Los valores de salida Nova/Vesta usados para probar lowering están identificados en el test como dobles offline, no como evidencia de nuevas respuestas live.

## Verificación offline

Comando ejecutado:

```text
/home/ragdehl/projects/odyssey/.venv/bin/pytest -q tests/core/test_write_pipeline.py tests/core/test_write_proposals.py tests/runtime/test_write_stage_contracts.py tests/experiments/test_write_proposal_frozen_replay.py
29 passed in 5.28s
```

La batería incluye paridad de los inputs originales Nova/Vesta para los casos elegibles, construcción de los payloads sucesores de 41/37 casos, ausencia vs. resultado temporal vacío, parseo de salida sin explicación y replay físico sintético con repetición idempotente. Es verificación offline; no mide calidad live de Nova/Vesta sucesoras y no es certificación E2E.

## Alcance, riesgos y siguiente gate

No se tocó ningún prompt congelado, proveedor, guard, saldo, composición de producción, persistencia global ni consumidor READ. No se crearon casos nuevos ni holdouts; se añadieron únicamente tests de contrato y replay autorizados para esta adaptación. Se mantiene como riesgo que las decisiones semánticas de Nova/Vesta sucesoras no han sido evaluadas con proveedor. Antes de una ronda live hace falta autorización explícita posterior conforme al gate vigente y regenerar el preflight Vesta con las salidas Nova sucesoras; el manifiesto no es por sí solo esa autorización. El intento de iniciar la primera tanda fue rechazado por Auto-review y quedó sin llamadas ni recibos nuevos; el detalle está en [estado del gate live](estado-live-20261129.md).

Preguntas de producto no resueltas: destino de un hecho temporal cuando no hay día exacto y ninguna propiedad de entidad puede sostenerlo; tratamiento funcional de rangos/expresiones temporales que no sean un día Calendar. Esta preparación conserva significado y se abstiene de inventar ruta o día.
