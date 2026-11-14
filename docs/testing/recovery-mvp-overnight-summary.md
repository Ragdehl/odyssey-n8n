# Fase 8/8 — resumen nocturno de recuperación MVP

Fecha: 2026-11-14
Rama: `recovery/pre-router-mvp-20261113`
Base pre-Router: `431dbf3050e8ef54bc5467ce4311ec1b53bf6095` (1 oct 2026)
HEAD inspeccionado y probado antes de este informe: `a274e8b20d1b27e1e0068585c02eaa93f77061b1`
Este commit contiene solamente el informe y la actualización concordante de la matriz.

## Resultado de Fase 8

Se comprobó la rama, la base, los commits recientes y el árbol inicialmente limpio. Se revisaron charter, matriz y runlog de Fases 1–7 antes de ejecutar. No apareció un fallo de código que justificara otro arreglo mínimo. No se cambió código de producto ni se instaló software.

Regresiones ejecutadas sobre HEAD `a274e8b2`:

- Python completo, primera ejecución dentro del sandbox: **1.505 passed, 80 skipped, 52 subtests passed, 29 errores de setup**, todos `PermissionError` al enlazar `127.0.0.1` en el harness de Runtime; no fueron fallos de aserción.
- Python completo, repetición autorizada únicamente para loopback efímero: **1.534 passed, 80 skipped, 52 subtests passed, 0 failed** (25,25 s).
- `node --test tests/*.test.mjs`: **4/4 archivos passed, 0 failed**.
- Failing final: **0**. El primer intento fallido por restricción de sandbox queda registrado, no oculto.

Las pruebas offline usan fixtures sintéticas. El navegador no está instalado. No se inició n8n/runtime ni se llamó al proveedor en Fase 8. El límite global de USD 2 está agotado: no se amplió, liberó ni consultó el ledger, y no se consumió presupuesto adicional.

## Estado por caso M00–M26

`PASS_OFFLINE` solo indica cobertura offline/sintética; no equivale a recorrido real. Los estados reales se muestran por separado.

| Caso | Offline | Real / final |
|---|---|---|
| M00 | PASS_OFFLINE | BLOCKED: no se repitió E2E integral; gate de proveedor/UI incompleto. |
| M01 | PASS_OFFLINE | BLOCKED: saludo real sin escritura requiere proveedor; presupuesto agotado. |
| M02 | PASS_OFFLINE | PASS_REAL_COMPONENT: caso B histórico leyó la nota física sintética Jardinería por n8n→runtime→proveedor. Sin UI, y la nota se sembró previamente; no es MVP E2E. |
| M03 | PASS_OFFLINE | BLOCKED: D terminó `CANNOT_ANSWER / OPERATIONAL_FAILURE` cuando el guard rechazó la llamada contextual; `NOT_FOUND` sigue sin demostrar. |
| M04 | PASS_OFFLINE | BLOCKED: falta recorrido real de búsqueda; no es necesario para el gate de código offline. |
| M05 | PASS_OFFLINE | BLOCKED: resultado real de colección grounded no repetido en esta fase. |
| M06 | PASS_OFFLINE | FAIL_REAL: caso A histórico devolvió `UNREPRESENTABLE_REQUEST`, cero escrituras. Sin reintento por presupuesto. |
| M07 | PASS_OFFLINE | BLOCKED: escritura real con binding de identidad sintética no verificada. |
| M08 | PASS_OFFLINE | BLOCKED: creación real schema-valid no verificada. |
| M09 | PASS_OFFLINE | BLOCKED: falta lectura real posterior a escritura y recarga física/UI. |
| M10 | PASS_OFFLINE | BLOCKED: replay real de mismo requestId no probado. |
| M11 | PASS_OFFLINE | PASS_REAL_COMPONENT: caso C histórico actualizó físicamente la nota; atribución Git `SKIPPED_UNSAFE` por paths pre-dirty. No acredita commit durable. |
| M12 | PASS_OFFLINE | BLOCKED: reemplazo real de hecho atómico no verificado. |
| M13 | PASS_OFFLINE | BLOCKED: aclaración real para entidad ausente no verificada. |
| M14 | PASS_OFFLINE | BLOCKED: Day derivado offline cubierto; no hay recarga de Calendar en UI real. |
| M15 | PASS_OFFLINE | BLOCKED: ambigüedad real sin escritura no verificada. |
| M16 | PASS_OFFLINE | BLOCKED: mensaje compuesto real sin efecto no verificado. |
| M17 | PASS_OFFLINE | BLOCKED: sesión UI autenticada real no verificada. |
| M18 | PASS_OFFLINE | PASS_OFFLINE solamente: rechazo HTTP sintético cubierto; ninguna necesidad de IA, pero no se afirma recorrido real. |
| M19 | PASS_OFFLINE | BLOCKED: guard/safe failure solo offline; proveedor no disponible por presupuesto. |
| M20 | PASS_OFFLINE | BLOCKED: procedencia autenticada real no verificada. |
| M21 | PASS_OFFLINE | BLOCKED: equivalencia semántica ES/FR/EN con proveedor real no verificada. |
| M22 | PASS_OFFLINE | BLOCKED: navegador no instalado y no se verificó recarga real de Notes/Calendar. |
| M23 | PASS_OFFLINE | BLOCKED: contratos separados pasaron; traza conectada original UI→n8n→runtime no probada. |
| M24 | PASS_OFFLINE | BLOCKED: replay/reinicio con persistencia Git real no probado. |
| M25 | PASS_OFFLINE | BLOCKED: generalización offline cubierta; no hay comparación real de IA en otros temas. |
| M26 | PASS_OFFLINE | BLOCKED: atomicidad/Git limpio sintético pasa; falta atribución durable de una petición real limpia. |

La matriz [recovery-mvp-test-matrix.md](recovery-mvp-test-matrix.md) se actualiza junto a este resumen. `PASS_REAL_COMPONENT` y `FAIL_REAL` describen evidencia real histórica parcial; ninguno implica aceptación del MVP.

## Evidencia real histórica A/B/C/D

Fuente: [casos reales del 14 nov](../audits/2026-11-14-recovery-message-e2e-cases.md) y [continuación](../audits/2026-11-14-recovery-continuation.md). Todo ocurrió en `/tmp/odyssey-pre-router-stage1-20261113`, vault sintético, usando webhook n8n original; **sin navegador/UI**.

- **A — FAIL_REAL**, request `aa6f21c3-b8df-4959-bb3a-2a7bfac9cea8`: una llamada real del planner; `UNREPRESENTABLE_REQUEST`; cero acciones y cero archivos. La creación objetivo no funcionó.
- **B — PASS_REAL_COMPONENT**, request `e2e-stage1-b-5e647248-98fd-4cca-b54d-554742b1c138`: respuesta `ANSWER` fundada en `concept-jardineria`, cuyo Markdown se había sembrado por API antes de la consulta. Demuestra retrieval real parcial, no creación ni recarga UI.
- **C — PASS_REAL_COMPONENT con limitación**, request `e2e-stage2-c-2fc775e8-4fb0-45e9-a5f1-d1bd75f365a4`: actualización física de revisión 1→2 y creación del Day canónico; `history.status=SKIPPED_UNSAFE` porque los directorios afectados ya estaban pre-dirty. No prueba commit durable atribuible.
- **D — BLOCKED**, request `e2e-stage2-d-0d0c70cb-610a-49e9-a36b-4448c7848514`: consulta de un nombre ausente terminó `CANNOT_ANSWER / OPERATIONAL_FAILURE`; el guard rechazó la llamada contextual. No es `NOT_FOUND` ni fallo concluyente del buscador.

Registro de gasto histórico: las reservas acumuladas alcanzaron USD 2.00 y el margen autorizado restante es USD 0.00. No cambiar ni liberar reservas.

## Gate de auditoría pospuesto

**AUDITORIA_POSPUESTA_POR_GATE** — no se ejecutó auditoría final. Requisitos pendientes concretos:

1. Nueva autorización de gasto con presupuesto disponible; el límite actual está agotado y no puede cambiarse en esta fase.
2. Navegador disponible para usar la interfaz original autenticada.
3. Un único recorrido controlado por UI original→n8n aislado→runtime→IA real en vault/actor sintéticos, con resultado persistido de forma durable y evidencia de requestId/commit.
4. Recarga física de Notes o Calendar (o recuperación grounded desde la UI), seguida de replay del mismo requestId sin duplicación.
5. Evidencia real de saludo/consulta sin escritura y de petición compleja/permisos rechazados sin ejecución parcial.
6. Resolver creación A; verificar ausencia D correctamente; verificar que el recorrido completo no hereda estado pre-dirty que impida atribuir el commit.

No hay PASS de producto. El gate puede reabrirse únicamente con los prerrequisitos y autorización indicados; los resultados offline aquí registrados no los sustituyen.
