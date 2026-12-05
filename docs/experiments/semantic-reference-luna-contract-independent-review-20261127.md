## Revisión de arquitectura — contrato compacto de Luna

**Recomendación:** conservar la proposición original completa y reducir la salida a intención, proposición, referencias descriptivas y, cuando estén sustentados, owner y fecha del hecho. No pedirle a Luna que parafrasee la proposición para convertirla en datos de ejecución. La propuesta actual de 7 campos por referencia contiene duplicación y algunas decisiones de representación que no tienen un consumidor real demostrado en este experimento.

Esto es una revisión de diseño, no una certificación ni autorización de integración. No edité archivos ni ejecuté proveedores.

### Qué muestra la evidencia

El laboratorio define como pregunta central si la salida compacta conserva significado y evidencia para el resolvedor existente. Pero el harness experimental [`contract.py`]( /home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/experiments/semantic_reference_lab/contract.py) solo pasa `description` y contexto al resolver inyectado: **no llama al resolvedor productivo**, no valida SELF contra identidades reales, NoteSchema ni owner/fecha, y bloquea siempre la escritura. Por tanto, la suficiencia de los campos para un consumidor real sigue sin demostrarse.

Las observaciones reales cubren **12 mensajes congelados, dos repeticiones cada uno** —24 llamadas por versión—, no los 45 casos originales. V2 corrigió los errores de intent y precisión temporal observados en V1, pero todavía mostró confusión entre selector y afirmación nueva. V3 redujo esa confusión en los casos observados y, a la vez, tuvo regresiones de owner, marcadores y clasificación. Son observaciones preliminares, no una comparación certificada. La definición de V1 confirma que los siete campos de cada referencia son claves obligatorias aunque varios acepten `null`; `null` aquí es un valor obligatorio, no una omisión opcional.

### Campos: necesidad y consumidor

| Campo | Evaluación |
|---|---|
| `intent` | Semántica útil para separar lectura, escritura y otros actos. Conservar. |
| `proposition` | Es la principal garantía de fidelidad. Conservar la petición completa en el idioma del usuario, sin reemplazarla por una paráfrasis. |
| `references[].mention` | Marcador local para ligar referencias con el texto, pero el contrato de marcador exacto añade fragilidad y no está validado por el consumidor experimental. Preferir conservar la mención literal y enlazar la referencia por su posición o cita de superficie si hace falta. |
| `references[].description` | Aporta evidencia identificativa y relacional que el resolvedor podría necesitar. Sin embargo, el harness la pasa como único argumento textual de resolución; no prueba si la proposición íntegra más la mención bastarían. |
| `type_hint` | Evidencia semántica potencial, no tipo de NoteSchema ni filtro. No hay demostración de que el consumidor actual necesite un campo separado: nombre, tipo y propiedades se resuelven dinámicamente. Mantenerlo solo si el adaptador real muestra que aporta evidencia distinta. |
| `type_hint_source` | Procedencia (`explicit`/`inferred`) duplicada respecto al valor y la proposición. No tiene consumidor real demostrado en el harness; añade errores como `"null"` literal. Recomiendo quitarlo del contrato mínimo. |
| `selection_context` | Distinción semántica valiosa: condición previa para encontrar una identidad frente a hecho nuevo. Pero como campo libre junto a `description` y `proposition` puede duplicar o filtrar la afirmación nueva hacia el selector. No está demostrado que el resolvedor requiera esta forma. Mantener la distinción en la interpretación, pero no necesariamente como campo independiente de Luna. |
| `self_claim` | Evidencia semántica necesaria cuando el mensaje identifica al usuario, incluido SELF implícito. No autentica; Core debe verificarla contra el actor autenticado. |
| `self_subject` | Duplica la misma referencia que debería aparecer entre participantes. V3 registró discrepancias entre la mención y el marcador, prueba de que la duplicación también crea un punto de fallo. Quitar como campo separado; representar SELF como una referencia ordinaria con evidencia de rol SELF y dejar la autenticación al Core. |
| `owner` | Semántica distinta de actor, SELF y participante; conservar como opcional si la afirmación tiene un propietario identificable. El owner no decide almacenamiento: Calendar puede gestionar ocurrencias. |
| `occurred_at` | Campo útil para ocurrencia, pero nullable no significa prescindible: la proposición debe retener todo tiempo incluso si no cabe en una fecha única. Mantener opcional y con precisión expresada; no usarlo para alcance temporal READ. |

Las instrucciones de V2/V3 distinguen correctamente **referencia que participa** de **ancla que solo identifica**; **relación nueva** de **evidencia selectora previa**; y **owner** de SELF/actor. Deben sobrevivir esas distinciones semánticas. No se ha probado que deban exponerse como varios campos de texto libre. En particular, no convertir un criterio relacional en una relación ya existente ni en un fact nuevo, ni descartar información temporal de consultas READ por no existir un campo específico.

### Alternativas mínimas

1. **Proposición íntegra + referencias simples** *(recomendada para la siguiente evaluación)*: `intent`, `proposition`, referencias con mención/descripción suficiente y `owner`/`occurred_at` opcionales. SELF se expresa como rol/evidencia en la referencia correspondiente, sin un segundo marcador `self_subject`; sin `type_hint_source` ni `selection_context` separados. Es la opción más pequeña que preserva evidencia; riesgo: descripción libre puede mezclar selección y afirmación si el adaptador no conserva esa distinción desde la proposición.

2. **Proposición íntegra + referencias con evidencia separada**: añade selección previa y categoría sustentada, pero elimina procedencia redundante y SELF duplicado. Más fácil de consumir por un resolvedor relacional si este requiere selector explícito; mayor riesgo de contradicción, duplicación y filtración de hechos nuevos al contexto de búsqueda.

3. **Solo proposición íntegra + intención**: mínima en campos y evita paráfrasis divergente; deja la extracción de referencias al consumidor posterior. Menos duplicación, pero no es suficiente si el resolvedor productivo necesita recibir referencias antes de recuperar candidatos.

El laboratorio no prueba cuál de las tres funciona con el resolvedor real. Recomiendo la **alternativa 1 como hipótesis de contrato**, y comparar su suficiencia con la 2 únicamente al probar el consumidor real. No recomendaría adoptar el JSON actual como contrato final basándose en parseabilidad o en las 12 frases.

Ejemplo explicativo —no destinado al prompt—: «El informe que preparó Sam llegó después de la reunión». La proposición retiene llegada, atribución y relación temporal; Sam puede ayudar a identificar el informe sin convertirse por ello en participante de la llegada ni en una afirmación nueva sobre quién lo preparó.

### Batería completa y límites de evaluación

La fuente canónica localiza N01–N31 en [`odyssey-note-test-matrix-v2.md`]( /home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/docs/testing/odyssey-note-test-matrix-v2.md). La evidencia identifica además H01–H15 en el protocolo y artefactos de holdout de [`holdout-20261123-certification-attempt`]( /home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/docs/testing/holdout-20261123-certification-attempt/continuation-20261124.md). La comparación V1/V2/V3 no cubre esos 45 mensajes: usa 12 de N y no incluye H. No debe presentarse como evaluación de la batería completa.

Para una evaluación semántica congelada de los **45 casos**:

- Mantener el literal, fixture limpia por caso, NoteSchema inyectado, actor y reloj simulado, y oráculo semántico aprobado; congelar prompt, schema, modelo y parámetros antes de observar salidas.
- Revisar proposición completa, intent, polaridad, atribución, modalidad, relaciones/roles, SELF implícito, owner, fecha y precisión, selección frente a afirmación, omisiones y contenido añadido. Comparar significado, no JSON literal.
- Marcar expresamente qué casos **requieren contexto downstream**: identidad existente o ambigua, backlinks, alias, propiedades tipadas, resolución relacional y estado previo/corrección. Un acierto de Luna sin ese contexto evalúa interpretación, no selección de identidad ni efecto.
- Separar tres resultados: interpretación aislada; suficiencia del contrato al pasarlo al resolvedor real con contexto sintético; y E2E físico por la entrada normal hasta persistencia, índice, recarga y replay. Solo el último puede probar efectos físicos; ninguno por sí solo certifica generalidad.
- Conservar un holdout **inédito y no revelado al implementador**, adjudicado antes de ejecutar. Los 45 casos conocidos sirven como regresión completa, no sustituyen el holdout ni autorizan ajustar el prompt caso por caso.

**Bloqueador arquitectónico concreto:** el experimento no conecta el contrato con `resolve_existing_entity` ni con el preflight/Core existentes. Hasta demostrar qué campos consume realmente ese camino y revisar casos que dependen de datos del vault, no se puede afirmar que `description`, `selection_context`, hints o marcadores adicionales sean necesarios —ni que la versión reducida sea suficiente.

Fuentes revisadas: [skill de diseño de prompts]( /home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/.codex/skills/odyssey-prompt-design/SKILL.md), [ejecución semántica genérica]( /home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/docs/architecture/generic-semantic-execution.md), [diseño del laboratorio]( /home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/docs/experiments/semantic-reference-lab-20261126.md), prompts [V1]( /home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/experiments/semantic_reference_lab/first_luna_prompt.txt), [V2]( /home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/experiments/semantic_reference_lab/first_luna_prompt_v2.txt), [V3]( /home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/experiments/semantic_reference_lab/first_luna_prompt_v3.txt), schema en `first_luna_live.py`, observaciones [V2]( /home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/docs/experiments/semantic-reference-luna-v2-observations-20261127.md), [V3]( /home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/docs/experiments/semantic-reference-luna-v3-observations-20261127.md) y la [comparación de Luna]( /home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/docs/experiments/semantic-reference-luna-real-comparison-20261127.md).
