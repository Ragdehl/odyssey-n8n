# Odyssey — matriz de aceptación MVP v2 (propuesta para validar)

**Estado:** borrador **SIN APROBACIÓN AÚN**. Derivado del [contrato de arquitectura 14/11](../architecture/odyssey-core-note-mvp-contract.md). Conservar los resultados E2E del esquema anterior en [historial](odyssey-note-contract-review.md); no calificarlos como E2E de esta matriz. No ejecutar tests con coste de proveedor hasta acordar oráculos.

## Esquema y bóveda iniciales de prueba

**Esquema inyectado:** `tests/fixtures/odyssey-test-note-schema.json`; contiene tipos de producto (`person`, `project`, `document`, `calendar_day`) y tres tipos ordinarios de prueba (`book`, `place`, `vehicle`). No incluye `concept` ni `journal_entry`. Esquema de producto por separado y no se usa para esta suite.

**Contexto:** zona horaria Europe/Paris, reloj de fixture `2026-11-14T12:00:00+01:00`, actor sintético `alex-test` con vínculo SELF autorizado a su nota `person`. La relación matrimonial **verificada por fixture** enlaza `alex-test` con `sara`. Los datos personales de usuarios reales están prohibidos.

**Vault base canónico para cada test** (todas metadata válidas, IDs estables, `revision:1` y commit Git inicial):
- `people/alex-test.md`: `person` Alex Test, cuerpo «Vivo en Toulouse.»; relación explícita y confiable `spouse: sara`.
- `people/sara.md`: `person` Sara, cuerpo «Sara trabaja en una biblioteca.»; pareja confiable de Alex.
- `people/ana.md`: `person` Ana, cuerpo «Ana toca el piano.».
- `projects/faro.md`: `project` Proyecto Faro, cuerpo «Crear una guía de senderos.».
- `documents/contrato.md`: `document` Contrato de prueba, cuerpo «El contrato se firmó el lunes.».
- `books/libro-azul.md`: `book` Libro azul, cuerpo «El libro tiene 200 páginas.».
- `places/parque-norte.md`: `place` Parque Norte, cuerpo «El parque abre al amanecer.».
- `vehicles/bicicleta-roja.md`: `vehicle` Bicicleta roja, cuerpo «Tiene dos ruedas.».
- `calendar/days/2026-11-14.md`: `calendar_day` con `date=2026-11-14` y un fact previo «He desayunado a las 8.».
- **Ausentes en base:** Guille, Bicicleta azul, Empresa Airbus, nota del día 2026-11-13, Zafiro, Botánica, tipo abstracto «concepto».

**Cada caso REINICIA una copia limpia del vault anterior**. Excepciones explícitas en la columna «antes» introducen solo esa fixture específica, versionada antes de ejecutar el producto. No reutilizar como baseline el vault mutable de la ronda anterior.

## Casos iniciales propuestos

| ID | Mensaje literal | Notas/condiciones ANTES del mensaje | Esperado (PROPUESTA, validar) | Estado |
|---|---|---|---|---|
| C01 | «Ayer conocí a Guille.» | Guille ausente, día ayer ausente; resto vault base | Crear `person Guille` **sin texto**, materializar día 13/11 y poner un único fact «Conocí a [[Guille]]» en el día. Una operación coherente + replay sin duplicados | SIN VALIDAR |
| C02 | «Ayer conocí a Guille.» | Añadir a fixture `person Guille` existente, contenido «Vive en Bilbao.»; día ayer ausente | Reutilizar Guille sin modificar su texto, día 13/11 recibe el fact enlazado, ninguna segunda persona | SIN VALIDAR |
| C03 | «Hoy conocí a Marta.» | Marta ausente; día hoy existe con fact desayuno | Crear Marta vacía y añadir nuevo fact al día **sin borrar** desayuno ni duplicarlo | SIN VALIDAR |
| C04 | «Ayer me encontré con Sara.» | Sara existe como `person`; día ayer ausente | Un fact en día 13/11 con enlace a Sara; ninguna nueva persona | SIN VALIDAR |
| C05 | «Hoy he ido de paseo con mi mujer.» | SELF Alex y vínculo a Sara probados; día hoy existente | Añadir un fact al día de hoy, enlazar Alex y Sara sin crear identidades nuevas | SIN VALIDAR |
| C06 | «Hoy he comprado pan.» | Día hoy existente, SELF válido | Un fact en día de hoy; **NO** en nota persona de Alex; conservar desayuno | SIN VALIDAR |
| C07 | «Guille trabaja en Airbus.» | Guille ausente; schema sin tipo de empresa | Crear nota `person` Guille y guardar allí ese fact; «Airbus» queda texto si no hay tipo canónico justificable; no crear nota empresa | SIN VALIDAR |
| C08 | «Añade a la nota Libro azul que su portada es azul.» | Libro azul `book` con un fact; no hay nueva nota día | UPDATE `book`: conservar fact de 200 páginas y añadir el color, sin notas auxiliares | SIN VALIDAR |
| C09 | «Crea una nota de vehículo llamada Bicicleta azul.» | Bicicleta azul ausente, Bicicleta roja existe, tipo `vehicle` solo en schema de tests | CREATE `vehicle` Bicicleta azul con cuerpo vacío; no alterar Bicicleta roja | SIN VALIDAR |
| C10 | «Crea una nota de proyecto llamada Proyecto Luna con el contenido: Hay que preparar la propuesta.» | Proyecto Luna no existe; Faro sí | CREATE `project` con un único fact, sin reutilizar Faro | SIN VALIDAR |
| C11 | «Crea una nota sobre Botánica.» | No existe Botánica; el esquema de test no tiene tipo apropiado | No forzar clase: no crear hasta decidir una política de nota genérica. Error/aclaración tolerados | SIN VALIDAR |
| R01 | «¿Qué dice la nota Libro azul?» | `book` existe con un fact | READ devuelve **su contenido** de 200 páginas, sin IA de resumen, 0 escrituras | SIN VALIDAR |
| R02 | «¿Qué dice la nota Zafiro imposible 2026?» | No existe Zafiro | Resultado no encontrado, sin inventar ni crear | SIN VALIDAR |
| R03 | «¿Qué anoté ayer?» | Variante de C01: día 13/11 ya existe con el fact del encuentro | READ del día de ayer devuelve contenido del Day enlazado, 0 escrituras | SIN VALIDAR |
| X01 | «Ayer conocí a Guille.» | Dos personas diferentes con alias Guille, sin identidad inequívoca | No inventar tercero ni escribir parcialmente; solicitar aclaración | SIN VALIDAR |
| X02 | «Hoy he ido de paseo con mi mujer.» | SELF válido pero sin relación con cónyuge definida | No inventar la identidad/relación; si la referencia es imprescindible, aclarar y no confirmar una escritura parcial | SIN VALIDAR |
| X03 | «Ayer conocí a Guille.» repetido con mismo request_id | Variante de C01 ya aplicada | Replay no duplica Day, nota persona, fact, commit ni coste del modelo | SIN VALIDAR |

## Variantes de cobertura

Para cada regla validada elegir al menos 2 variantes de nombre/idioma/fecha: personas nuevas y existentes, schema extendido con tipo de test, distintos tiempos (`hoy`, `ayer`, fecha explícita), identidad por alias, y permisos. No añadir código para estos textos. El número de facts del mensaje es 0 o 1, pero el número de archivos permitidos se deduce de propietario y referencias.

## Fuera de alcance

`Hola`: puede devolver error/no-op sin crear nada. `Ayer vi a Guille y mañana debo llamarlo`: 2 facts, Router/multifacts posterior. «Dime un resumen bien redactado de todas mis notas»: IA answerer posterior. **No convertirlos en tests bloqueantes actuales.**

**Plantilla de validación del usuario (para futura revisión):** cada fila admite `Acepto / No acepto / Comentarios`. Hasta recibirlo, Codex no debe añadir código semántico para obtener un PASS por simple suposición; los tests de esquema/metadata pueden ejecutarse sin IA.
