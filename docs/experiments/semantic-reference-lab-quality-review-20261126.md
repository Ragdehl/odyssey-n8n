## Veredicto

**La evidencia respalda un harness offline aislado de estructura y abstención; no demuestra que Luna extraiga bien el significado, que el resolvedor productivo lo resuelva ni que Core autorice o escriba correctamente.** Los 16 casos offline que reporta el implementador son plausibles según las parametrizaciones visibles, pero no los ejecuté. La documentación distingue correctamente `READY` del permiso de escritura, aunque algunos nombres y aserciones pueden inducir a leerlo como una señal más fuerte de seguridad.

## Hallazgos

### Alto

1. **`READY` no comprueba la integridad semántica de la propuesta.** En [contract.py](/home/ragdehl/projects/odyssey-semantic-reference-lab-20261126/experiments/semantic_reference_lab/contract.py:61), se requiere `intent`, `proposition` y una lista de referencias. En las líneas 73–89 se comprueban marcadores no vacíos y únicos, pero no que aparezcan en la proposición ni que correspondan a ella. Tampoco se exige owner o fecha: son opcionales en el documento experimental. Basta con que el resolver inyectado devuelva `RESOLVED` para todas las referencias para obtener `READY` (líneas 133–143), aunque owner, fecha, alcance o referentes sean incorrectos. `write_authorized=False` impide una autorización literal, pero `blocks_write=False` en `READY` —y las pruebas que afirman `not blocks_write`— expone una señal ambigua.
   **Recomendación:** tratar `READY` como “sin abstención estructural del harness” o renombrarlo; evitar `blocks_write=False` como indicador de preparación y documentar claramente que no es una decisión de seguridad. Añadir pruebas con marcadores ausentes, owner/fecha omitidos o contradictorios, y referencias que no respaldan la proposición.

2. **SELF solo se valida si Luna declara un claim; no se garantiza el vínculo con el actor en todos los casos de primera persona.** El código invoca `verify_self` únicamente para referencias que traen `self_claim` (líneas 129–131). Si no hay claim, el harness puede devolver `READY` aunque la proposición implique al hablante. La prueba de SELF confirma explícitamente que un SELF no declarado se omite, y considera `READY` el caso declarado y verificado (tests, líneas 111–123). Eso es coherente con la regla experimental de no inventar SELF, pero no demuestra que una extracción de primera persona vincule el actor autenticado. La comprobación contra el ID resuelto sí es una segunda verificación coherente, no una doble asociación redundante: compara el ID devuelto por `verify_self` con el ID canónico del resolver (contract.py, líneas 137–141).
   **Recomendación:** antes de integración, probar por separado primera persona con claim correcto, claim omitido, claim erróneo, actor ausente y SELF mencionado en tercera persona; no describir el comportamiento actual como vínculo de SELF garantizado.

3. **El “resolvedor contextual” no está ejercitado; las búsquedas, filtros y multi-hop quedan fuera del harness.** `evaluate_interpretation` llama una función inyectada una vez por referencia, pasándole su descripción y el contexto disponible (contract.py, líneas 91–101). El módulo no formula búsquedas, selecciona candidatos ni sigue relaciones anidadas. En particular, la prueba de referencia anidada solo verifica que la evidencia se reenvía, no que el anidamiento se resuelva (tests, líneas 150–155). La documentación reconoce que aún no invoca `resolve_existing_entity` ni consulta índice, MiniLM o backlinks (doc, líneas 55–57).
   **Recomendación:** en la siguiente fase medir con el resolver productivo qué evidencia recibe, qué consultas genera y qué candidatos/resultado produce; incluir referencias encadenadas y evidencia relacional faltante. No etiquetar un resultado del stub como “resuelto” en sentido productivo.

4. **La extracción con Luna no forma parte de este prototipo.** El módulo recibe una propuesta ya construida; no contiene prompt ni cliente de modelo. Los tests inyectan JSON y funciones stub (doc, líneas 55 y 69; tests, líneas 1 y 23–28). Por tanto, las pruebas de negación, atribución y modalidad solo demuestran que el texto se conserva literalmente; no prueban que Luna extraiga o conserve esos rasgos semánticos (tests, líneas 58–69 y 94–98).
   **Recomendación:** antes de llamar a Luna, preparar evaluación adjudicada y separada del holdout, con comparación de contrato amplio y compacto. Medir omisiones, afirmaciones añadidas, polaridad, modalidad, atribución, roles, co-referencias, fecha, owner y asimetrías de relación. La documentación ya reconoce varias de esas métricas, pero aún no hay resultados (doc, líneas 61–67 y 83).

### Medio

5. **`type_hint` no es filtro estricto en el harness, pero la prueba no verifica cómo lo trataría el resolver real.** El módulo reenvía la referencia sin interpretar sus campos (contract.py, líneas 91–100); el test comprueba un tipo desconocido sin rama local (tests, líneas 85–91). Esto demuestra forwarding genérico, no que el hint se use como evidencia blanda en vez de filtro excluyente. La distinción entre hint explícito e inferido es una intención documental, no comportamiento probado (doc, líneas 31–35).
   **Recomendación:** en fase 2 verificar con tipos de esquema existentes y desconocidos que los hints no fuerzan tipo, selector ni creación.

6. **La suite es general en tamaño y orden solo en sentido estructural.** Hay una permutación de dos referencias y una muestra breve de tres idiomas (tests, líneas 58–83); no hay evidencia de cobertura de cantidad arbitraria, múltiples hechos o co-referencias. Los marcadores duplicados se rechazan (líneas 157–164), lo que también impide representar dos menciones distintas con el mismo marcador, aunque el documento deja abierta la cuestión de co-referencias (doc, líneas 83 y 87).
   **Recomendación:** probar más de dos referencias, permutaciones con relaciones asimétricas, menciones repetidas y paráfrasis con esquemas variados; adjudicar semántica y no solo igualdad de contenedores.

7. **El baseline no permite reproducir por sí solo todo el estado fuente que se afirma haber copiado.** `de50c191` tiene 816 rutas rastreadas; el worktree actual muestra numerosos untracked ajenos al laboratorio, incluidos `odyssey_core/request_context.py` y tests de Core, además de artefactos de documentación/testing. El documento dice que el baseline es copia fiel del estado original y que se conservan untracked preexistentes, pero también declara que no recalcula ni certifica esa equivalencia (doc, líneas 3 y 95). El árbol actual no basta para verificar qué untracked estaban en el origen ni para reconstruirlos desde ese commit.
   **Recomendación:** adjuntar un inventario reproducible con hashes de los archivos fuente originales relevantes y separar explícitamente los untracked preexistentes de los artefactos creados en esta fase.

8. **Documentación e instrucciones: alcance bien delimitado; autoridad experimental repetida, sin nueva maquinaria visible.** Fase 2 y Fase 3 requieren decisión/autorización posterior de forma explícita (doc, líneas 76–77). No encontré scripts de supervisor, coordinadores ni validadores nuevos dentro del paquete del laboratorio; el código offline sí valida estructura mínima, tal como declara. Las adiciones a AGENTS, skills y roles son enlaces y límites breves, no una autoridad de producto nueva. Revisé las rutas añadidas y no observé enlaces rotos en las referencias al documento central.
   Hay repetición en 20 archivos modificados, pero no veo que encadene scripts ni imponga un gate automatizado. La documentación no afirma que todo haya sido probado: dice que la Fase 1 es offline y que las fases futuras no están ejecutadas (doc, líneas 55–57, 69 y 75–77). La principal cautela es que la frase “condiciones de abstención” y el nombre `READY` podrían sobreinterpretarse pese a esos límites.

## Correcciones mínimas recomendadas

- Aclarar en el resultado y las pruebas que `READY` solo indica ausencia de abstención del harness, no suficiencia semántica, identidad productiva resuelta ni permiso de escritura.
- Añadir casos negativos para marcadores que no aparecen en la proposición y para owner/fecha ausentes o contradictorios; decidir explícitamente si esos campos opcionales pueden dejar una propuesta “lista”.
- Completar casos de SELF omitido o incorrecto y de referencias anidadas no resueltas, sin atribuir al harness capacidades que no implementa.
- Registrar el inventario/hash de los untracked fuente para hacer verificable la relación con el snapshot original.
- Mantener cualquier integración del resolver/Core y cualquier prueba con Luna fuera de esta fase hasta la decisión correspondiente; ambas fases futuras están señaladas como tales en el documento.

## ¿Base para fase 2?

**Sí, como interfaz de prueba desechable y pequeña; todavía no como contrato semántico validado.** La separación entre propuesta, resolver inyectado y escritura no autorizada es útil para explorar la compatibilidad, y evita duplicar resolución en esta fase. No hace falta rediseñar el harness antes de esa exploración. Sí hace falta impedir que `READY`/`blocks_write` se interpreten como aprobación de seguridad, y la fase 2 debe aportar el comportamiento que hoy solo se simula con stubs. La generalidad real del resolvedor contextual sigue siendo una hipótesis.

## Antes de llamar a Luna real

Faltan pruebas adjudicadas que cubran:

- Negación, modalidad, atribución, roles, alcance y afirmaciones implícitas.
- SELF explícito e implícito frente al actor autenticado, incluyendo ausencia o contradicción.
- Co-referencias, menciones repetidas y relaciones asimétricas o multi-hop.
- Owner y fecha: omisión, fechas relativas, fecha de captura frente a ocurrencia y owner distinto del hablante.
- Hints de tipo explícitos/inferidos y tipos no vistos, verificando que no sean filtros estrictos ni permisos de creación.
- Referencias inexistentes, ambiguas y anidadas; medir la consulta y el resultado del resolver real, no solo su respuesta stub.
- Paráfrasis y traducciones con distinta cantidad y orden de referencias, con revisión por significado y efectos, no comparación literal de JSON.
- Comparación contra el contrato amplio en el mismo conjunto sintético y con expectativas adjudicadas independientes.

Esta auditoría es estática y read-only: no ejecuté tests, Luna, Core, E2E ni servicios externos.
