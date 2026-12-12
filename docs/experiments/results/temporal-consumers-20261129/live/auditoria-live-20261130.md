# Auditoría independiente de la ronda live — 30/11/2026

## Generality — evaluación semántica

**Nova: FAIL semántico en un caso; divergencias de destino adicionales.** N05 omite que la presentación del informe Bruma se hizo para el proyecto Nébula y cambia el destino del documento al proyecto. N02 cambia el destino de Noa al proyecto sin alterar el hecho; ambos son focos plausibles, por lo que queda como divergencia respecto del baseline, no error demostrado. N08 cambia el destino de Nadia a Nébula; el destino del proyecto parece plausible y no se pierde la relación. No se observó otra pérdida material.

**Vesta: PASS contra el baseline de propiedades.** Las 37 listas `properties` coinciden con la matriz compacta; once proponen cambios y 26 son vacías. Los response IDs corresponden a las respuestas Nova reales y no cambian la responsabilidad de Vesta.

Evidencia primaria: `nova-live-reconciliation.json`, `vesta-live-reconciliation.json` y JSONL de outputs por tanda. No se editaron prompts durante la ronda.

## Testing — integridad y trazabilidad

**PASS:** 41 registros Nova y 37 Vesta, IDs únicos, sin respuestas faltantes, una respuesta por caso y sin reintentos. Los hashes reconstruidos de prompt, schema, input, payload y output raw concuerdan; settings y usage por caso/total coinciden con las reconciliaciones y liquidaciones oficiales. Los 37 casos Vesta corresponden en orden a la matriz elegible y usan los Facts response IDs reales de Nova; raw/parsed input facts concuerdan.

La revisión fue de solo lectura; no ejecutó tests ni proveedor. La verificación de contratos/replay ya ejecutada queda registrada en `../informe-preparacion.md` (29 passed). No es certificación E2E.
