# Revisión pre-live — Nova V3.4 Facts → Properties

## Alcance y huella

- Solo laboratorio; no se modificaron Core, Writer, upstream, esquema de producto, ni ejecuciones V3.4 anteriores.
- V3.4 permanece congelada: runner `d310919143d3a992635418c9e87f87fa6a6ac1f33f57b4a614a9c394048396e0`; prompt `9e6d961bf2879b3ced6be141fc960d9972cea3041b77219137cea2bbda026ed4`.
- Las dos rondas V3.4 se cotejaron por case_id: 41/41 entradas, prompts, schemas, upstream y configuración coinciden con sus payloads reconstruidos; 41 JSON parseables y 41 recibos oficiales por ronda.
- La variante reutiliza exactamente el orden, selección, input congelado, referencias/bindings y origen upstream de la secuencia V3.4. Solo se seleccionan 41 WRITE; 4 READ quedan fuera.

## Delta de prompt Facts

Se parte byte por byte del prompt V3.4 y se limita el cambio a trasladar responsabilidad de propiedades y dejar explícito el alcance WRITE:

1. Se retira la instrucción de que Facts redacte un hecho cuando también aplique propiedad; ese hecho ahora se entrega a Properties junto con el mensaje original.
2. Se retira `property targets` de la regla de referencias y se cambia “no fact or property changes” por “no fact” en la aclaración; Properties no se invoca ante aclaración.
3. Se retira la oración de READ collection queries y el bloque de salida/comportamiento READ.
4. Se elimina el bloque completo de inicialización/actualización de propiedades. Sus reglas se trasladan al prompt Properties, incluyendo diferencias entre identidad nueva/existente, valores actuales read-only, valores de selección, restricciones, destino independiente, temporalidad, campos preservados, negación/corrección y prohibición de inventar.
5. Se quita `property changes` de la lista de explicación de Facts.
6. Todo el resto de las cláusulas de Facts V3.4 permanece literal: destino/Calendar y fecha resuelta, propietario, aditividad, participantes/SELF, bindings, ambigüedad/plain, enlaces, identidad por descripción y no inventar. El diff exacto está registrado comparando ambos archivos de prompt.

## Auditoría read-only de alcance, generalidad y arquitectura

- Facts devuelve solo `fact`, `clarification` y explicación diagnóstica; su schema reutiliza sin cambios el contrato de fact V3.4 y los mismos IDs de destino permitidos.
- Properties recibe el `message` original, interpretación/fecha ya resuelta, bindings resueltos y menciones no enlazables, NoteSchema dinámico filtrado a tipos enlazados, valores actuales, contexto factual ya congelado, capacidades Calendar y el JSON factual real de Facts. No llama Luna/Atlas/Gaia/upstream para una segunda interpretación.
- Properties solo puede devolver operaciones del contrato existente `target_ref/field/op/value` más explicación; el schema restringe refs/campos por binding y propaga allowed-values declarados por el NoteSchema. No contiene tipos o nombres ordinarios fijados, listas de frases/casos, ni selección por idioma, verbo, orden o rol.
- Clarificación o fallo técnico/no parseable omite la segunda llamada; una respuesta válida sin hecho ni aclaración (p. ej. creación vacía) sí pasa al especialista para evaluar inicializaciones ciertas.
- El código solo construye y guarda recibos de propuestas experimentales. No importa Core/Writer, no materializa cambios, no altera hechos ni referencias y no escribe notas. Las dos etapas son llamadas secuenciales a Luna low, sin paralelismo ni retry; cada proceso acepta hasta cinco casos.
- Limitación de auditoría: revisión read-only realizada por el agente principal en pasada separada sobre los artefactos congelados; no se solicitó ni ejecutó otro agente de interpretación o delegación.

## Pruebas offline

`/home/ragdehl/.local/share/odyssey/venvs/provider-gates/bin/python -m pytest -q tests/experiments/test_nova_v34_sequential_properties.py` → **5 passed**. Cubren inputs/settings y fact schema congelados, transmisión del resultado real y contexto completo al especialista, abstención por aclaración/error, constraints dinámicos con tipo de prueba no visto y ausencia de dispatch semántico por caso. No son medición de comprensión del modelo ni E2E.

## Guard antes de live

La lectura del ledger oficial reportó cap USD 12.00, gasto liquidado USD 6.421956, reservas no liquidadas USD 2.25 y disponibilidad USD 3.328044. Hay 9 reservas pendientes previas; no se interpretan como gasto liquidado. No había proceso Nova de este experimento activo. Se usa exclusivamente el launcher oficial, máximo 5 llamadas por proceso, `max_retries=0`; si guard o autorización rechazan, se detiene sin bypass.

Las entradas, hashes por caso, bindings, hashes de artefactos y configuración quedan en `preflight.json`. El hash de cada payload Properties se registrará después de guardar las 41 respuestas Facts y antes de iniciar esa fase, ya que incluye la salida factual real.


## Estado después de la fase Facts

Se completaron 41/41 Facts con JSON parseable y 41 recibos oficiales liquidados. Antes de Properties se comprobó un defecto de conformidad del ensamblaje: el input `nova_facts` contiene también `explanation`. El protocolo indica que no se necesita ni es evidencia. No se cambió ningún archivo después de Facts, no se lanzó Properties y la evidencia de pausa queda en [resultado de Facts](facts-phase1.md). La auditoría previa no detectó esta fuga antes del live; por eso Properties requiere aprobación del usuario para corregir el ensamblaje como iteración separada.
