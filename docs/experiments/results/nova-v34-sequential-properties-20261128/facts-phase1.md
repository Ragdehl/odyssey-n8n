# Fase Facts — resultado parcial

## Ejecución

- Casos WRITE ejecutados: **41/41**, en el orden y lotes congelados de V3.4.
- Respuestas JSON parseables: **41/41**; IDs únicos: **41**; recibos liquidables oficiales correlacionados: **41/41**.
- Aclaraciones: **N15, N16, H09, H15**. Ninguna aclaración produjo fact. Solicitudes vacías sin fact: **N15, N16, H09, H10, H15**.
- Configuración: gpt-5.6-luna low, `store=false`, 1400 tokens, cero retries, máximo cinco llamadas por proceso. No hubo llamadas upstream, escritura de notas ni llamadas a Properties.
- Uso Facts: 40,194 tokens de entrada, 7,424 salida, 47,618 total; latencia media 3.633 s. Coste liquidado oficial: **USD 0.018663**.

## Comparación con las dos rondas V3.4

Las 36 propuestas con fact coinciden en destino con la primera ronda. Frente a la segunda, 34/36 coinciden literalmente; las dos diferencias son N05/H01, alternativas ya aceptadas por el protocolo. Las cinco salidas sin fact (cuatro aclaraciones y la creación vacía H10) también coinciden en presencia/ausencia. La presencia/ausencia de aclaración coincide en 41/41 con ambas rondas. La coincidencia literal de texto no es criterio semántico; los JSON de ambas rondas y la salida nueva están asociados por `case_id` en `facts-comparison-v34.jsonl`.

Observaciones de texto para adjudicación humana: N04 y H08 redactan el hecho sin repetir el sujeto explícito que identifica la nota de destino; N08 omite Cuaderno Ámbar como evidencia usada para identificar a Nadia; H14 no repite Manual Búho en el texto factual, aunque la salida mantiene su destino como nota. Estas diferencias no se califican automáticamente como pérdida funcional y requieren leerse junto al mensaje congelado. N30 usa la forma «yo recibió», una diferencia de redacción/gramática observada.

## Pausa antes de Properties

No se llamó al especialista. Al revisar el payload ensamblado para Properties se comprobó que incluye el campo `explanation` de Facts dentro de `nova_facts`. El protocolo especifica que la explicación de Nova es diagnóstica, no es evidencia ni debe enviarse al especialista; solo necesita el hecho factual real junto con mensaje original, interpretación/fecha, bindings, schema/valores actuales y contexto congelado. La fase se detuvo en este límite, sin modificar prompts/código ni repetir llamadas.

El runner Properties ya había sido preparado con ese campo, así que ejecutarlo incumpliría el protocolo. Corregir el ensamblaje ahora constituiría una iteración de la variante durante su ejecución; el protocolo prohíbe cambios entre etapas y pide aprobación del usuario antes de una iteración. Por ello, Properties y la comparación conjunta quedan pendientes de autorización explícita.

No es un fallo del proveedor ni un fallo funcional de Odyssey: es un desajuste confirmado del payload experimental. No hubo bypass del guard ni llamadas adicionales.
