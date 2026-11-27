# Luna simplificada — primera tanda real (27/11/2026)

**Alcance probado:** cuatro llamadas reales independientes a gpt-5.6-luna en esfuerzo low, con prompt/schema congelados, contexto 2026-11-14 12:00 Europe/Paris. Ninguna llamada a Core ni Luna contextual; ninguna escritura de notas. Las cuatro respuestas completas (crudo, JSON parseado, usage y response_id) están en [luna-v1-live-20261127.jsonl](results/luna-v1-live-20261127.jsonl). La segunda tanda de 20 llamadas **NO SE EJECUTÓ** al bloquearse nuevos intentos de ejecución remota por los controles de acceso del entorno; no se intentó eludirlos.

## Comparación semántica con la línea base anterior

| Caso | Nuevo prompt | Antiguo planner low (misma frase y contexto) | Veredicto de la interpretación nueva |
|---|---|---|---|
| N02 | WRITE, Noa+Nébula, sin SELF ajeno | Plan validado; contuvo una unidad SELF innecesaria como consulta auxiliar | **Correcto a nivel de comprensión.** El owner queda sin decidir, lo que Core posterior deberá resolver. |
| N06 | Entidades y hecho presentes; intent=READ pese a ser afirmación | Error local INVALID_MUTATION en primera repetición | **Fallo de intención.** JSON válido NO implica éxito semántico. Además sugirió tipo canónico patinete no respaldado por NoteSchema. |
| N09 | WRITE; conserva persona identificada por utilizar patinete y trabajo en Nébula | Plan validado pero sin selector relacional que acotara persona | **Mejor en evidencia relacional, incompleto en tipos.** Sugiere organization para Nébula sin que el mensaje lo establezca; no debe volverse filtro duro. |
| N11 | WRITE; SELF implícito, documento, persona y lugar correctos | Plan validado con SELF y Calendar Day 2026-11-13 | **Parcial.** El nuevo output añade hora 12:00 no indicada y presenta SELF como owner semántico, asunto que queda abierto para Core/Calendar. |

Los veredictos de comprensión evalúan fidelidad semántica, no selección de identidades ni efectos físicos. Una clasificación absoluta PASS en N09 sería prematura si el hint de organización terminara descartando la nota del proyecto.

## Magnitud, coste y estabilidad
- Nuevo prompt: **2.578 bytes** frente a los **27.618 bytes** del anterior en el A/B histórico (reducción ~90,7%).
- Nuevo schema Structured Output: **757 bytes** frente a los **101.316 bytes** del anterior (reducción ~99,3%).
- Tokens de entrada por llamada nueva: **649–658**, frente a **23.414–23.423** en los mismos cuatro casos de la tanda previa (los tokens antiguos eran en gran parte caché, por tanto no equiparar reducción de tokens a ahorro económico exacto).
- **4/4 JSON parseables y 4/4 respuestas de proveedor completadas**. No implican acierto semántico.
- **4/24 llamadas programadas; solo una repetición de N02, N06, N09, N11.** No podemos evaluar variabilidad aún.
- Evaluación independiente read-only: [revisión de cuatro salidas](semantic-reference-luna-first4-independent-review-20261127.md).
- No se tocó el prompt tras ver respuestas. La tanda restante está preparada en docs/experiments/results/first-luna-20261127-round*-batch*.json; el lote 1 del round 1 ya está ejecutado. No repetirlo por defecto.

## Límites / próximos criterios
No tratar la disminución de tamaño como una victoria de calidad. Resolver primero con más pruebas reales, sin adaptar el prompt a N06, si el error READ/WRITE se repite y si los hints, la referencia relacional, SELF implícito y precisión de fechas se mantienen correctos. Los cuatro controles N03, N04, N12 y N24 no se han llamado todavía. No hay prueba del Core, índices, backlinks, almacenamiento ni E2E.
