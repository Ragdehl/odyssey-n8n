# Pruebas E2E y comunicación de avances

Este procedimiento se aplica **a cada frase y a cada informe al usuario**, no solo a la auditoría final. Fuente de evidencia: `docs/testing/recovery-e2e-continuous-cases.md` y artefactos persistentes del entorno sintético. Comparar con el commit/rama reales antes de reutilizar una prueba histórica.

## 1. Ficha mínima previa a la ejecución

| Campo | Qué anotar |
|---|---|
| ID y frase | Texto **literal**, idioma y request_id; no sustituirlo por descripción |
| Fact count | `0` / `1` / `2+`; las de 2+ se posponen al límite negativo final |
| Notas existentes | Rutas, `id`, `name`, `type`, `revision`, actor, si existen o no, índice visible |
| Autorización | Identidad SELF, permisos, autenticación sintética, ámbito permitido |
| Esperado | READ/CREATE/UPDATE/no escritura según NoteSchema y notas existentes; una respuesta social a Hola NO es criterio de aceptación |
| Línea base | Git HEAD limpio, SHA de archivos, notas/día previos, disponibilidad de UI/n8n/runtime, presupuesto guard |
| Ejecución | Cadena UI original→n8n cleanroom→runtime→IA real, status/body, textos chat visibles antes/después de recargar |
| Evidencia | Diff Markdown, creación/ausencia, tipo+metadata, revisión, Git commit, respuestas Notes/Calendar, archivos derivados, replay |
| Diagnóstico | Fase exacta de fallo, error observado y **causa confirmada** o **hipótesis no comprobada** |
| Veredicto | Código de estado definido abajo; distinguir funcionalidad y comunicación |

## 2. Veredictos (no confundir)

- `PASS_REAL_E2E`: recorrido real demostrado y todos los efectos previstos/ausencias, respuesta útil, Git/recarga/replay relevantes correctos.
- `CORRECT_NO_WRITE`: decisión segura y demostrada de **no escribir**; añadir si la explicación fue adecuada o `UX_FAIL` en columna independiente.
- `FAIL_REAL_E2E`: observado error de funcionalidad, decisión semántica, duplicación o persistencia con precondiciones válidas.
- `FAIL_PRESENTATION`: decisión/core correcta pero mensaje mostrado incompleto, genérico o mal mapeado; no inferir que la nota se escribió mal.
- `FAIL_TEST_HARNESS` o `INVALID_PRECONDITION`: prueba no concluyente por UI harness, fixture/índice inexistente o identidad inválida; no adjudicar error al motor.
- `PASS_COMPONENT_ONLY`: unit/integration/offline o API sin navegador/IA real. No sustituye PASS_REAL_E2E.
- `NOT_RUN` / `BLOCKED_[CAUSA_VERIFICADA]`: nada demostrado. Presupuesto bloqueado **solo** si la lectura del ledger por el mismo algoritmo del guard lo confirma, no por sumar reservas brutas ya liquidadas.

La falta de un nuevo Markdown **no define** un fallo. Una respuesta HTTP 200 **no define** un éxito. Los tests deben aceptar respuestas semánticamente equivalentes, no una cadena fija de error.

## 3. Orden de corrección y continuidad autónoma

1. Registrar el FAIL real **antes** del parche, con ID y estado completo.
2. Diagnosticar capa: datos/fixture/indexación → permisos/actor → IA/planificador → Core/NoteSchema → Markdown/Git → n8n/response mapping → UI/harness. No confundir un problema de n8n con un fallo de la semántica.
3. Corregir **el mecanismo general mínimo**, sin casos por frase, actor, tema o idioma. No ampliar alcance para hacer pasar un ejemplo.
4. Ejecutar una repetición real controlada (nuevo ID si operación distinta; mismo ID solo replay auténtico), luego regresiones focales anteriores; informar si no se hizo.
5. El implementador pasa al siguiente caso **sin esperar intervención del usuario** mientras permisos, presupuesto y entorno lo permitan. Un revisor independiente lee el diff/hito sin escribir ni duplicar trabajo.
6. No tocar tipos actuales, Router, DEV/PROD, presupuestos o datos reales salvo autorización explícita. Cambios de servicio solo en n8n CLEANROOM sintético autorizado, reversibles y con backup.

## 4. Formato OBLIGATORIO de respuesta al usuario

Al preguntarte «¿cómo va?» o terminar un ciclo, usar una tabla breve con ejemplos de mensajes:

| Frase literal | Notas que había (tipo) | Resultado real | Veredicto y causa |
|---|---|---|---|
| Ejemplo ilustrativo: `¿Qué dice la nota Astronomía básica?` | Existía `Astronomía básica (concept)` | Recuperó el hecho, no escribió | `PASS_REAL_E2E` si consta UI/IA/recarga reales |
| Ejemplo ilustrativo: `Crea una nota sin tipo representable...` | No existía nota; no hay tipo justificable | No creó | `CORRECT_NO_WRITE` si respuesta apropiada; si opaca, anotar problema de comunicación |
| Ejemplo ilustrativo: `Añade...` | Nota preexistente validada | Creó otra nota no pedida | `FAIL_REAL_E2E` por segundo efecto |

Debajo de la tabla, indicar:
- **Qué ha hecho Codex hoy** (no solo commits: resultado funcional y cuántos casos reales).
- **Qué NO se ha probado aún**, y qué se hará después (de menor a mayor complejidad).
- **Estado real del ejecutor** (activo/parado), motivo de parada **verificado**, revisor en curso o no y saldo del guard calculado, si es relevante.
- Causa de cada fallo como `CONFIRMADA` o `HIPÓTESIS`, sin fingir certezas; indicar si el fallo fue de producto o del test.
- No prometer que un caso ha pasado solo porque un test unitario pase.

El informe debe ser comprensible **sin abrir logs**, pero referenciar archivos/commit/request ID concretos para auditar los detalles. No limitarse a «arreglado», «3 tests verdes» ni a una lista de ficheros.
