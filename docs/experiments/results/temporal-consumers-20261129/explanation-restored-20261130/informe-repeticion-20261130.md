# Repetición Nova 41 + Vesta 37: explanation restaurado — 30/11/2026

## Alcance y huella

Una única repetición de las matrices existentes. La variable restaurada fue el campo `explanation` en prompt y schema de ambas etapas. Los inputs/settings originales se conservaron; Vesta recibió el `fact` y `clarification` de las respuestas Nova reales de esta repetición. No se usó explicación como regla ni se pasó la explicación Nova a Vesta. N05 no se editó ni se adjudicó manualmente.

El baseline original permanece intacto en [`../live`](../live). La nueva evidencia está en esta carpeta, con prompt/schema efectivos, hashes, outputs raw, response IDs, usage, latencia, preflight Vesta y recibos oficiales conciliados en [`case-comparison.json`](case-comparison.json) y [`provider-receipts.jsonl`](provider-receipts.jsonl).

## Consumidores revisados

Nova Facts entrega `fact`, `clarification` y `calendar_date` a su lowering/Core experimental; Vesta recibe `fact` y `clarification` junto al mensaje/contexto y decide exclusivamente propiedades. La ruta aislada ejecutada solo usa el `fact` y `clarification` Nova como entrada de Vesta. El nuevo `explanation` Nova no se pasa a Vesta; Vesta tampoco controla hechos o destino. No se encontró consumidor downstream del campo de explicación en este flujo. El Core/producto no fue invocado en esta fase live.

## Resultados observados

| Etapa | Métrica | Baseline live | Repetición |
|---|---|---:|---:|
| Nova Facts | Casos / JSON / IDs | 41 / 41 / 41 | 41 / 41 / 41 |
| Nova Facts | Coste liquidado | USD 0.020486 | USD 0.022644 |
| Nova Facts | Tokens entrada / salida | 55,587 / 6,241 | 56,161 / 7,779 |
| Nova Facts | Latencia media / máxima | 3.717 / 6.431 s | 4.185 / 6.154 s |
| Vesta Properties | Casos / JSON / IDs | 37 / 37 / 37 | 37 / 37 / 37 |
| Vesta Properties | Coste liquidado | USD 0.012563 | USD 0.014801 |
| Vesta Properties | Tokens entrada / salida | 42,549 / 2,411 | 43,220 / 3,997 |
| Vesta Properties | Latencia media / máxima | 3.083 / 6.144 s | 3.239 / 6.042 s |
| **Total** | **Coste / tokens** | **USD 0.033049 / 98,136 / 8,652** | **USD 0.037445 / 99,381 / 11,776** |

Todas las llamadas fueron `gpt-5.6-luna`, `low`, `max_output_tokens=1400`, `store=false`, cero reintentos. Se conciliaron 78 response IDs con 78 reservas y 78 liquidaciones en el ledger oficial; los pares de eventos copiados a la evidencia son 156.

## Comparación caso por caso

[`case-comparison.json`](case-comparison.json) contiene los 41 casos Nova y 37 Vesta, cada mensaje, salida live baseline, salida nueva y explicación de ambas referencias cuando existe. Nova: comparación de hecho, destino, texto y clarificación; el live baseline no emitía `explanation`, por lo que también se incluye el texto de explicación de la referencia V3.4 para cotejo diagnóstico. Vesta: propiedades comparadas con live y baseline compacta, más explicación compacta previa y nueva explicación. Ninguna explicación tiene efecto vinculante.

- **Nova:** los 41 outputs son parseables. Las diferencias del hecho/destino respecto al live baseline se listan por caso en el JSON; la mayoría son reformulaciones sin cambio de participantes o sentido. N14 cambia el destino de Iris al patinete, conservando la relación de uso; ambos son focos posibles y queda como divergencia de destino. N02 mantiene el destino Nébula y la participación de Noa, pero la mención de Nébula pierde el vínculo inline que tenía el baseline; es una diferencia potencial para el lowering de enlaces. N05 conserva ahora la relación “para el proyecto Nébula” en el texto, pero mantiene el destino Nébula del live baseline, diferente del destino documento en la referencia V3.4; se registra el output observado y no se corrige. H08 expresa pasiva la retirada de custodia sin nombrar el Expediente Coral en el texto; se guarda en su binding r0 y queda visible como posible pérdida de explicitud.
- **Vesta:** las listas `properties` son idénticas al live baseline y al baseline compacto en 37/37. Las 37 nuevas explicaciones se comparan por caso con las explicaciones compactas de referencia dentro del JSON; el live baseline no tenía el campo. Los valores de properties coinciden exactamente con ambos baselines en 37/37.

Las 41 explicaciones Nova y 37 explicaciones Vesta son no vacías; la mediana es 21 y 26 palabras respectivamente (máximo 36 y 45). Los hashes de prompts y cada schema efectivo constan en los preflights y JSONL. La explicación se mantuvo diagnóstica. No se creó gate, validador, regla funcional, supervisor ni corrección específica para N05.

## Límites

Es una evaluación live aislada de etapas; no prueba persistencia, Calendar/Writer físico, reload, replay ni E2E. No se llamó DEV/PROD ni se tocó el runtime global. No se afirma certificación ni que la explicación cause mejoras semánticas: prompt y schema cambiaron juntos como la restauración autorizada.
