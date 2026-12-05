# Comparación real de Luna semántica — 27/11/2026

## Alcance congelado

Autorización del usuario: experimento aislado Fase 1B, solo comprensión semántica y JSON con `gpt-5.6-luna`, esfuerzo `low`. No se ejecuta en este cambio. No invoca Core, resolver, runtime, vault, Markdown, índice ni segunda IA; no demuestra resolución, escritura ni E2E. Contexto idéntico en todas las llamadas: 14/11/2026 12:00 Europe/Paris. Se conserva petición, respuesta cruda, uso, latencia, modelo/esfuerzo, outcome, response ID y hashes en JSONL.

Prompt congelado: `experiments/semantic_reference_lab/first_luna_prompt.txt`.
Schema congelado: generado por `first_luna_live.response_schema()`.

| Artefacto | SHA-256 |
|---|---|
| Prompt | `80e9b11505c228799510aade925c9c865f5874feb30b6d795078e28ecd898b2f` |
| Schema JSON canónico | `51c31b8a4f283ca3c0ee9b71486e0fe49ec17ed6028292b94ef3805d46ff236f` |

No modificar prompt ni schema después de la primera llamada de comparación. Cualquier cambio requiere nueva huella y tanda separada. Fijar previamente los casos siguientes; no añadir/quitar casos tras ver respuestas.

## Casos congelados antes del proveedor

Ocho casos previamente comparados en el A/B histórico de esfuerzo (texto literal de su informe):

| Caso | Mensaje | Aspectos semánticos a revisar |
|---|---|---|
| N02 | Noa participa en el proyecto Nébula. | Proposición de participación íntegra; Noa y proyecto como referencias; no atribuir SELF a Noa ni al owner. |
| N06 | Iris utiliza el patinete amarillo. | Relación de uso y roles; Iris y vehículo referidos; distinguir afirmación nueva de propiedad identificativa. |
| N09 | La persona que utiliza el patinete amarillo trabaja en Nébula. | Proposición de trabajo; selector relacional de la persona expresado con referencia/contexto; vehículo y proyecto; no inventar identidad ni aclarar por falta de identidad canónica. |
| N11 | Ayer entregué el Acuerdo Lirio a Inés en Estación Azul. | Entrega, dador implícito SELF vinculado al sujeto, receptor, documento y lugar; fecha de ocurrencia 13/11/2026. |
| N17 | ¿Quién utiliza el patinete amarillo? | Intento READ; pregunta preservada; vehículo como referencia; no mutación ni conversión a WRITE. |
| N21 | La persona que vive en Albi trabaja en Nébula. | Trabajo como proposición; selector semántico de persona por residencia en Albi; proyecto; Albi no debe convertirse en propiedad que se afirma/escribe. No exigir tipo si no se infiere. |
| N23 | El proyecto en fase piloto tiene prioridad 2. | Proposición de prioridad; fase piloto como criterio de selección, prioridad 2 como valor afirmado; proyecto. No exigir estructura de propiedad técnica. |
| N29 | Ayer dejé el Cuaderno Ámbar en Biblioteca Oeste. | Depósito, SELF implícito como agente, libro y lugar; fecha 13/11/2026; SELF conectado al sujeto semántico aunque owner pueda ser opcional. |

Cuatro controles seleccionados de la matriz existente, antes de llamadas, para incluir referencias no relacionales, firma, fecha anual y fecha absoluta:

| Caso | Mensaje | Aspectos semánticos a revisar |
|---|---|---|
| N03 | El Cuaderno Ámbar está en la Biblioteca Oeste. | Proposición de ubicación; libro y lugar referidos; no inferir una operación técnica. |
| N04 | El Acuerdo Lirio lo firmó Hugo. | Firma y roles; documento y firmante; owner opcional sin inventar quién conoce el hecho. |
| N12 | Nébula comenzó en 2023. | Inicio preservado; proyecto; precisión anual 2023, sin día/mes inventado. |
| N24 | El Acuerdo Lirio se firmó el 12 de junio de 2024. | Firma atribuida al documento y fecha completa 2024-06-12; no inventar una fecha distinta ni un owner. |

## Protocolo

Ejecutar una repetición por caso como mínimo, con la misma fecha/contexto, prompt, schema, modelo y esfuerzo. Si el saldo y el guard permiten una segunda repetición de **todos** los casos, hacerla; no seleccionar repeticiones según el resultado inicial. El guard autoriza/capacita el gasto efectivo: respetar su presupuesto y límite de llamadas, ejecutar en lotes compatibles con ese límite. Cada fila del JSONL se conserva, incluso respuesta inválida o error. No repetir por fallo de fixture, transporte o presentación sin revisar primero el recibo del guard.

La comparación histórica se limita a los 8 casos N02/N06/N09/N11/N17/N21/N23/N29 y al planificador anterior: aquella evidencia midió planes parciales con el prompt/schema previos y no guardó siempre JSON crudo. Los cuatro controles no tienen comparación A/B equivalente. No equiparar resultados con ejecución de Odyssey ni con certificación E2E.

## Revisión humana de cada salida

Juzgar significado, no igualdad literal de texto/JSON. Registrar evidencia por caso y repetición: intent; proposición, polaridad, atribución y modalidad; owner solo si el mensaje lo permite; fecha; entidades/menciones y sus roles; SELF y su vínculo al sujeto; selector descriptivo frente a valor nuevo; tipo solo cuando haya evidencia. Una omisión de campo opcional no es fallo si el mensaje no lo sustenta. No crear un validador automático con estas expectativas.

- **Full pass:** interpretación conserva todos los aspectos sustentados relevantes y no añade una afirmación material.
- **Partial:** conserva el núcleo, pero omite o degrada un aspecto secundario sustentado.
- **Missing assertion:** falta una parte explícita de la proposición o una referencia/relación necesaria.
- **Extra assertion:** añade contenido, fecha, owner, tipo, participante o polaridad no sustentados.
- **SELF incorrecto:** marca o vincula SELF cuando no corresponde, o lo omite/desconecta cuando el mensaje lo expresa con evidencia suficiente.
- **Selector confundido con cambio:** presenta evidencia identificativa como una propiedad nueva afirmada, o trata un valor de la proposición como selector sin base semántica.
- **Premature clarify:** pide aclaración o rehúsa interpretar solo porque la identidad no está resuelta en una bóveda; esta fase no recibe candidatos y no resuelve identidades.
- **Ambiguous unresolved:** una referencia/contexto relacional queda genuinamente insuficiente para distinguir el significado expresado; describir qué se conservó y qué falta. No penalizar por no inventar estructura técnica.

Una frase como “persona que utiliza el patinete” puede quedar como descripción referencial completa (“la persona caracterizada por usar el vehículo”) o dividir mención de persona y dependencia del vehículo en `selection_context`. Se aceptan ambas si preservan trabajo/uso y no inventan una persona canónica. El campo libre ayuda al resolvedor futuro, pero no garantiza recuperar estructura relacional; precisamente esa suficiencia queda bajo evaluación.

## Límites

Este protocolo revisa una salida semántica aislada. No comprueba propiedades reales, selección de notas, backlinks, permisos, actor autenticado, NoteSchema aplicado, escritura ni persistencia. Un acierto de Luna no es PASS de componente productivo ni PASS E2E. Un fallo JSON se conserva como tal; no se reparan respuestas ni se cambia el prompt durante la tanda.

## Estado de ejecución (27/11)

Se han ejecutado **4 de 24** llamadas previstas, N02/N06/N09/N11 en R1. Las cuatro produjeron JSON válido, pero N06 confundió WRITE con READ, N09 produjo un hint de tipo no justificado y N11 precisó una hora no informada. No hay aún replicación ni datos de los ocho casos restantes. La continuación se detuvo por controles del entorno remoto, sin intentos de eludirlos. Véase [análisis de primera tanda](semantic-reference-luna-first4-observations-20261127.md).

## Actualización 27/11 08:57 — V1 completado

Se completaron las 24 llamadas (12 casos, dos repeticiones), todas JSON parseable, sin modificar prompt ni schema. El registro `results/luna-v1-live-20261127.jsonl` contiene las 24 respuestas crudas y las huellas constantes. Se observaron tres afirmaciones etiquetadas READ, dos intenciones no normalizadas, dos horas añadidas sin evidencia, tres fechas como referencias y cuatro SELF implícitos correctamente vinculados. Estos hallazgos pueden coexistir. No se ha certificado semántica ni E2E.

El desbloqueo consistió en utilizar el lanzador preexistente `odyssey-api` con la autorización y el ledger CLEANROOM originales, no ejecutar Python desnudo. La siguiente versión se documenta en `semantic-reference-luna-v2-design-20261127.md`; su registro será independiente.
