# Añadir un fact desde una nota de Hades (diseño, 22/12/2026)

Estado: **diseño validado por Edgar y en cola después de las @menciones. No hay nada implementado ni desplegado, y el NoteSchema real y el prompt efectivo no cambian.** La rama `feat/hades-add-fact-20261222` parte de `feat/agent-mentions-20261222`.

**Actualización 22/12 noche:** Edgar autorizó el botón «+» y la nota de origen como contexto explícito del agente. Ambos están implementados en esta rama (`note_origins.py`, `origin_note_id` en edge, `/execute` y receipt, línea factual en `_planner_context`, botón y compositor en `notes.js`, cabecera del hilo en `app.js`), con pruebas deterministas (`tests/runtime/test_note_origin.py`, edge, paridad). Resultados live con nota de origen (22/12):
- **E01, 3 de 3:** «Es un pueblo…» se resuelve a Viladrau por la línea de contexto.
- **P01:** fact en Raquel y cadena Vic → Osona → provincia de Barcelona, correcta.
- **J01:** facts en el proyecto y evento el 3/12.
- **X02:** lectura (READ) sin escritura.
- **X01:** con la frase «to add information to it», el dentista acabó en Viladrau (1/1, FAIL). Con la línea solo factual (nombre, tipo e ID) va al calendario (3/3).
- **Jerarquía de Viladrau:** sigue sin completarse; la causa y la propuesta están en la [auditoría de enriquecimiento](../audits/enrichment-new-existing-20261222.md). Edgar no aprobó la propuesta de prompt geográfico específico. Esta rama no se integra ni se despliega.

## Lo que pidió Edgar (22/12)
- **Botón:** un `+` pequeño junto al lápiz de la cabecera de la nota. Está siempre a la vista, aunque la nota tenga muchos facts.
- **Compositor:** abre un compositor compacto dentro de la nota, con texto y voz y reutilizando el compositor existente.
  - Hasta pulsar Enviar no se crea ningún hilo ni se hace ninguna llamada.
  - Cancelar no tiene ningún efecto.
- **Al enviar:**
  - Se abre un hilo normal y persistente, con la nota de origen en la cabecera y clicable.
  - El ID estable de la nota viaja como contexto explícito de destino, autorizado para el usuario.
  - Se conservan el texto original y el vínculo con la nota.
- **Interpretación:** Hermes interpreta y resuelve con normalidad.
  - Ancla el fact a la nota de origen sin duplicarlo.
  - Actualiza propiedades, enlaces y backlinks, con las demás consecuencias normales si proceden.
  - No obliga a convertir cualquier texto en un fact incorrecto, y no añade reglas ni validadores semánticos específicos.
- **No incluye:** renombrar a Hermes ni crear agentes nuevos.

## Capacidades que ya existen (investigadas, solo lectura)
| Necesidad | Lo que hay | Hueco |
|---|---|---|
| Botón en la cabecera | `note-edit-controls` (lápiz, cerrar, borrar) en `notes.js` | Añadir `+` |
| Compositor | El compositor del chat (`#odyssey-form`). La voz llega hoy por el dictado del teclado del sistema; la web no captura audio (`odyssey_web/README.md`) | Una instancia compacta dentro de la nota. «Voz» significa el mismo dictado nativo, sin captura propia nueva |
| Hilo con contexto atado | Hilo de revisión: un registro por conversación (`review_threads`) y su caso como primer turno del contexto del planificador (`with_case`). También el estado de agente por hilo (`conversation_agents`) | Un registro equivalente «nota de origen» por conversación |
| Destino explícito | `addressed_agent` (rama de @menciones): campo opcional comprobado solo como permiso, guardado en el recibo durable y en el turno | Un campo análogo `origin_note_id`, comprobado como nota activa visible para el actor |
| Interpretación | Agente único: identidades, `existing`/`new`, facts append-only, propiedades y `contained_in` | Ninguno: interpreta como siempre |
| Geografía | Tipo `location` con `location_type` (municipio, comarca, provincia, región, país…) y `contained_in` como jerarquía. Los textos de nivel pueden derivarse (`from_hierarchy`). La jerarquía sale del conocimiento del modelo; no hay ningún proveedor externo | Ver «Verificación geográfica» |

## Diseño propuesto
1. **Página:** en la cabecera de la nota, un `+` junto al lápiz.
   - Abre un compositor compacto debajo de la cabecera, con el mismo campo y el mismo envío.
   - Cerrarlo o dejarlo vacío no tiene ningún efecto.
   - Al enviar, la página crea el hilo como hoy (`create` y `request`) con `origin_note_id` y abre ese hilo en el chat. La cabecera del hilo muestra la nota de origen, que lleva a la nota.
2. **Transporte:** `origin_note_id` es un campo opcional en `/api/request` y `/execute`, junto a `addressed_agent`.
   - El runtime solo comprueba que la nota existe, está activa y es visible para el actor; si no, rechaza la petición sin efectos.
   - El campo se guarda en el recibo durable y en un registro de la conversación («nota de origen»). El turno del usuario conserva el texto original.
3. **Contexto del planificador:** es el mismo canal que el caso de revisión. El primer turno de contexto lleva un hecho, no una regla. Por ejemplo: «This conversation was opened from the note “Viladrau” (stable id `viladrau`, type location); the person's messages may be about it».
   - Con esa evidencia, el agente decide como siempre: destino, propiedades, jerarquía o, si el texto trata de otra cosa, otro destino.
   - **Esto cambia la entrada efectiva del modelo en esos hilos**, aunque no cambia el texto del prompt. Necesita la aprobación expresa de Edgar.
4. **Procedencia:** el fact lleva su `request_id` como siempre. La conversación guarda la nota de origen y el turno guarda el texto original. Las propiedades cambiadas aparecen como hoy, con valor anterior y nuevo.

## Verificación geográfica (caso Viladrau)
- **Hoy:** el agente crea la cadena con lo que sabe el modelo. En REG-NAME-M01 creó Girona → Gironès → Girona (provincia) → Catalunya → Espanya → Europa. No hay fuente externa que la verifique.
- **Riesgo:** la confusión entre comarca y provincia (Osona, en la provincia de Girona, frente a la vecina Barcelona) depende del modelo. Idescat confirma que Viladrau está en Osona y en la provincia de Girona.
- **Opciones** (requieren aprobación):
  - (a) aceptar el conocimiento del modelo y medirlo con la batería;
  - (b) un proveedor de verificación (Idescat o el nomenclátor del IGN), que es un proveedor nuevo, con sus condiciones de uso y sin enviar datos personales;
  - (c) solo pedir confirmación cuando no haya una fuente.

  No he añadido ningún proveedor.

## Comportamiento real hoy (22/12, línea base REG-ORIGIN-E00 ×3, live aislado, `gpt-6-luna`, sin rechazos del proveedor)
| Ejecución | Identidad | Fact | Propiedades de Viladrau | Jerarquía |
|---|---|---|---|---|
| 1 | Nota existente, sin duplicar | «Viladrau es un pueblo que está en [[Catalunya]]» | Ninguna | Ninguna |
| 2 | Ídem | Ídem | `region: Catalunya` (texto) | Ninguna |
| 3 | Ídem | Ídem | `location_type: municipality` | Ninguna |

- **Bien:** no duplica la nota, reutiliza Catalunya, no supone Barcelona (la provincia de Barcelona existía como señuelo), no inventa datos y no cambia el ID.
- **Hueco:** para una nota que ya existe, el agente no completa la jerarquía con datos públicos conocidos (comarca Osona, provincia de Girona, `contained_in` hacia Catalunya), y sus propiedades varían entre ejecuciones.
  - En cambio, para un lugar nuevo (Girona en REG-NAME) sí crea la cadena completa.
  - La diferencia está en la interpretación del agente, no en Core ni en el NoteSchema.
- **Opciones**, todas con aprobación expresa:
  - (1) un cambio de prompt genérico: al identificar un lugar, completar su jerarquía y su tipo con conocimiento público estable, sin inventar lo dudoso. Habría que medirlo con REG-WRITE-W* y REG-ORIGIN-*;
  - (2) un proveedor de verificación geográfica (Idescat o IGN), que es un proveedor nuevo;
  - (3) aceptar el comportamiento actual.

  La nota de origen (E01) no cambia este hueco: solo resuelve a qué se refiere «Es».

## Casos (`tests/regression/cases/hades-note-origin.json`, sintéticos)
- **REG-ORIGIN-E00:** línea base de hoy, sin nota de origen: «Viladrau es un pueblo que está en Cataluña.». Hay una nota Viladrau sin propiedades, Catalunya y España existentes, y una provincia de Barcelona como señuelo.
- **REG-ORIGIN-E01:** «Es un pueblo que está en Cataluña.» desde la nota Viladrau. Tiene las mismas consecuencias que E00. Necesita la implementación, porque el runner todavía no pasa la nota de origen.
- **REG-ORIGIN-P01**, persona: «Trabaja como enfermera en el hospital de Vic desde 2019.» desde Raquel Sint. Fact en Raquel, propiedades con procedencia y el hospital como referencia.
- **REG-ORIGIN-J01**, proyecto: «Hemos plantado los tomates; la próxima reunión es el 3 de diciembre.» desde Huerto comunitario. Fact en el proyecto y la reunión enlazada al día.
- **Contraejemplos:**
  - **X01:** «Mañana tengo el dentista a las 10.» desde Viladrau. No fuerza el fact en la nota de origen.
  - **X02:** una pregunta desde Raquel Sint es una lectura (READ), sin escritura.
- **Deterministas** (al implementar):
  - el `+` aparece con muchos facts;
  - cancelar no llama a nada;
  - enviar crea un único hilo con `origin_note_id`;
  - una nota ajena o borrada se rechaza;
  - la cabecera del hilo enlaza la nota tras recargar.
