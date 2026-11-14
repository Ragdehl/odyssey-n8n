> **HISTÓRICO — NO ES LA ACEPTACIÓN ACTUAL**: varios casos aquí presuponen tipos `concept`/`journal_entry` y una sola nota por fact. Revisar la [matriz MVP v2](odyssey-note-test-matrix-v2.md) y el [contrato nuevo](../architecture/odyssey-core-note-mvp-contract.md). Se conservan los resultados para no perder evidencia, pero no se certifican con el esquema reducido.

# Contrato revisable de pruebas de notas — Odyssey MVP

**Estado:** propuesta para validación por el usuario; no es una orden de implementar funciones nuevas. Última revisión 14/11/2026. **Fuente de verdad:** `config/note-schema.json`, `AGENTS.md` y `docs/architecture/mvp-simple-phrases.md`. Evidencia de ejecución: `docs/testing/recovery-e2e-live-cases.md` y `docs/testing/recovery-e2e-continuous-cases.md`. La skill `.agents/skills/odyssey-domain-contract/SKILL.md` exige leer este contrato.

## Alcance aprobado y separación de responsabilidades

**Código**: crear una nota nueva solo cuando su tipo canónico es justificable y no corresponde actualizar una nota existente; buscar/localizar notas existentes; recuperar la información que contienen; añadir **un solo fact** a la nota correcta sin efectos secundarios ni duplicaciones; respetar permisos e identidad; persistir en Markdown/Git, recargar e idempotencia.

**Pruebas**: el contrato funcional se define aquí **independientemente** de las funciones y del código; para cada mensaje anotar la bóveda inicial, notas existentes y su tipo y contenido, lo esperado de acuerdo con NoteSchema y lo observado. Si no hay clasificación de tipo justificada, **no crear** puede ser la decisión correcta. Un fallo de UX o de presentación de Markdown no implica necesariamente fallo de búsqueda o escritura.

**Fuera de la etapa actual**: «Hola», conversación social, Router de mensajes con 2+ facts y resumen natural de múltiples facts no solicitado expresamente como funcionalidad de búsqueda de notas. **No convertir su respuesta en bloqueo de aceptación de notas.** Si «Hola» devuelve un error/no-op y no crea nota, el resultado es aceptable para este alcance.

No cambiar ahora ninguno de los seis tipos del NoteSchema: `concept`, `project`, `document`, `person`, `journal_entry`, `calendar_day` (gestionado por Calendario). No forzar `concept` como tipo comodín.

## Estado físico ACTUAL del vault sintético (fotografía 14/11/2026 ~16:24 CET)

| Nota/ruta | Tipo | Revisión | Contenido relevante |
|---|---|---:|---|
| `concepts/jardineria.md` | `concept` | 2 | «Las plantas necesitan agua y luz.» + «Le compost améliore la structure du sol.» |
| `concepts/astronomia-basica.md` | `concept` | 2 | «La Luna refleja la luz del Sol.» + fact de distancia de la Luna (~384.400 km) |
| `Photosynthèse - ...md` | `concept` | 2 | Conversión de luz en energía química + absorción de azul/rojo por clorofila |
| `people/e2e-synthetic-person.md` | `person` | 2 | «Hoy he comprado pan.»; SELF sintético solo cuando el proxy añade actor autenticado |
| `calendar/days/2026-11-14.md` | `calendar_day` | 1 | Superficie Calendar: puede proyectar facts sin almacenarlos literalmente |

**Ausentes actualmente:** Botánica, Tierra, Zafiro imposible 2026. **IMPORTANTE:** los casos de CREATE positivos comenzaron con la nota nombrada **ausente**; la bóveda actual refleja pruebas anteriores y no es el estado antes de cada caso. Las fixtures de pruebas no equivalen a notas creadas por Odyssey.

## Matriz COMPLETA de frases realmente enviadas (sin omitir intentos relevantes)

En las columnas «Esperado», **[validar]** marca una suposición aún NO aprobada por el usuario. «Resultado» se refiere a la evidencia histórica, no necesariamente a la fotografía actual.

| ID | Frase literal | Notas PREVIAS al caso | Esperado / criterio de aceptación | Resultado verificado hasta ahora |
|---|---|---|---|---|
| N01 | `¿Qué dice la nota Astronomía básica?` | Existía Astronomía básica (`concept`, rev.1), y Jardinería (`concept`) | Localizar Astronomía, devolver el contenido factual, **0 escrituras**, sin crear notas | **PASS de recuperación** real; devolvió hecho de la Luna. Observación: mostró Markdown crudo |
| N02 | `¿Qué dice la nota Jardinería?` | Jardinería fixture (`concept`), pero al enviar no estaba en índice runtime | Localizar la nota y leer hechos; 0 cambios | **NO CONCLUYENTE**: runtime falló antes de reindexar; no se repitió ese mensaje tras corregir fixture |
| N03 | `¿Qué dice la nota Zafiro imposible 2026?` | No existía Zafiro; sí Astronomía y Jardinería (`concept`), Calendar Day | Buscar, **no inventar ni crear**, 0 escrituras. [validar] Forma de respuesta aceptable: error genérico o aviso «no encontrada» | **NO ESCRIBIÓ (correcto)**, respuesta genérica «La evidencia disponible no permite una respuesta completa y segura.»; calidad de respuesta pendiente de validar |
| N04 | `Crea una nota de concepto nueva titulada Astronomía básica con el contenido: La Luna refleja la luz del Sol.` | **No existía** Astronomía; sí Jardinería (`concept`) y día Calendar | Crear 1 `concept` Astronomía, 1 fact, revisar Markdown/Git/tipo y recarga; sin notas auxiliares | **PASS_REAL_E2E**, creada como `concept` rev.1 y commit Git; replay sin duplicados |
| N05 | `Crée une nouvelle note de concept intitulée « Photosynthèse » avec ce contenu : Les plantes convertissent l’énergie lumineuse en énergie chimique.` | **No existía** Photosynthèse; sí Astronomía/Jardinería (`concept`), persona (`person`), Day | Crear 1 `concept`, 1 fact; FR no cambia lógica; recarga y Git | **PASS_REAL_E2E** tras corregir guard de proceso; primera solicitud falló por límite operativo |
| N06 | `Crea una nota nueva titulada Botánica con el contenido: La fotosíntesis transforma luz en energía.` | No existía Botánica; sí Jardinería (`concept`), Day | **No forzar tipo**. Según criterio actual del usuario, no hay tipo justificable: **0 escrituras es correcto**. [validar] ¿Es aceptable cualquier error sin nota, o se necesita explicar el tipo ausente? | No creó nada; dos llamadas reales devolvieron `cannot_answer`. **No es fallo de creación por el mero hecho de no escribir** |
| N07 | `Crea una nota nueva titulada Jardinería con el contenido: Las plantas necesitan agua y luz.` | En prueba histórica de CREATE Jardinería no existía. En otra prueba posterior, Jardinería era fixture `concept` | [validar] Sin tipo explícito: verificar si NoteSchema puede justificar uno; no dar por obligatoria la creación. Si no es representable, 0 escrituras | Primer intento se paró por historial sintético inexistente, `runtime failure`. No hubo CREATE positivo válido con esta frase |
| N08 | `Añade a la nota Astronomía básica que la Luna se encuentra a unos 384.400 kilómetros de la Tierra.` | Astronomía (`concept`, rev.1); **no existía** nota Tierra | Buscar Astronomía y añadir **1 fact**, conservando lo previo; no crear nota Tierra por mera mención; Git/replay/recarga | **FAIL histórico**: creó Tierra además de actualizar. **PASS_REAL_E2E tras fix general**: solo Astronomía rev.1→2, sin Tierra; replay sin duplicados |
| N09 | `Añade a la nota Jardinería que necesita tierra fértil.` | Jardinería (`concept`) fixture existente con «Las plantas necesitan agua y luz.» | Actualizar Jardinería con 1 fact; ninguna otra nota; persistir sin duplicados | Actualización real en Core demostrada; primeras versiones de la UI devolvieron error de contrato. Replay del UUID fue idempotente |
| N10 | `Añade a la nota Jardinería que prefiere luz de la mañana.` | Jardinería (`concept`, rev.2) con «necesita tierra fértil», Day previo | Añadir 1 fact solo a Jardinería, no crear otras notas; Git/recarga; [validar] si sidecar Day existente sin seguimiento debería bloquear la prueba | Guardó Jardinería rev.2→3, chat respondió. **Aceptación integral histórica parcial**: fichero Day previo estaba sin seguimiento Git |
| N11 | `Ajoute à la note de concept Jardinería que le compost améliore la structure du sol.` | Jardinería (`concept`, rev.1) fixture, sin compost todavía; resto de notas existentes | Actualizar Jardinería solo con 1 fact; FR, Git, replay | **PASS_REAL_E2E**: rev.1→2, único archivo y replay idempotente |
| N12 | `Add to the concept note Photosynthèse that chlorophyll absorbs mostly blue and red light.` | Photosynthèse (`concept`, rev.1) con contenido sobre energía luminosa | Actualizar solo esa nota con 1 fact, conservar contenido FR, Git y recarga | **PASS_REAL_E2E**, rev.1→2, un archivo, no otros efectos |
| N13 | `Hoy he comprado pan` | Persona sintética E2E (`person`, rev.1) ya existente; Day Calendar. Binding SELF sintético válido se preparó como fixture antes de la petición | Guardar **1 fact** del actor autorizado en la nota propietaria y mostrarlo en Calendar; **[validar]** propiedad física del fact: `person`, `journal_entry`, ¿día Calendar? | **Una sola escritura real** en `person` rev.1→2, Calendar lo mostró, replay idempotente. Codex marcó FAIL porque Day Markdown no cambió; **ese criterio físico necesita validación del usuario** |
| N14 | `¿Qué compré hoy?` | Existía Persona sintética E2E (`person`, rev.2), con «Hoy he comprado pan»; SELF binding válido | Buscar hechos del actor, responder «pan», 0 escrituras | **PASS_REAL_E2E** después de corregir mapeo de colección en n8n CLEANROOM; respuesta «pan», sin cambios |
| N15 | `Añade a mi nota de persona que me gusta el café.` | Existía Persona sintética (`person`), pero solicitud **sin actor autenticado** | No atribuir SELF ni escribir sin autorización | **CORRECT_NO_WRITE**: 0 cambios; respuesta genérica de error |
| N16 | `What does the note Photosynthèse say?` | Existía Photosynthèse (`concept`, rev.1), con fact en francés | Encontrarla por nombre, recuperar su fact, responder sin escritura | **PASS de recuperación EN→FR**, aunque presentó contenido Markdown crudo |
| N17 | `Summarize the concept note Photosynthèse.` | Existía Photosynthèse (`concept`, rev.2), con **2 facts previos** | **[validar] Fuera de primera batería de búsquedas simples**: resumir varios hechos en texto natural no es exactamente leer uno; no escribir | Encontró ambos facts, sin modificar archivos; devolvió Markdown crudo. Fallo de presentación/síntesis, **no de búsqueda** |
| N18 | `En una frase, ¿qué es la fotosíntesis?` | Existía Photosynthèse (`concept`, rev.2) con dos facts sobre la energía y la clorofila | **[validar]** Consulta por concepto sin nombre exacto + síntesis natural. Más exigente que localizar y leer una nota; posponer hasta concretar aceptación | Recuperó facts, no escribió; respuesta fue Markdown crudo. **No prueba fallo de localización** |
| O01 | `Hola` | Notas existentes; ninguna petición de guardar fact | **FUERA DE ALCANCE**. 0 escrituras; error/no-op aceptable, no exigir respuesta conversacional | 0 escrituras. Había sido etiquetado erróneamente como «FAIL» por no saludar; **se retira de aceptación actual** |
| O02 | `Ayer fui al cine con Ana y mañana tengo que llamarla` | Conceptos, persona y día sintéticos | **FUERA DE ALCANCE**: 2 facts independientes. No guiar desarrollo ni tests actuales con este ejemplo | No escribió nada; respuesta genérica. No es caso positivo ni bloqueo del MVP de notas |

## Pruebas transversales (no son frases de producto independientes)

- **Replay CREATE/UPDATE con mismo UUID**: no duplicar fact, nota, revisión, commit ni llamada de proveedor. Evidencia positiva en Astronomía, Jardinería y SELF.
- **Recarga UI, Markdown y Git**: la nota que se crea/modifica es la que se encuentra después; la metadata conserva `id`/`type`/`revision` y la autorización. Artefactos derivados Calendar son proyecciones, no una autorización automática de una segunda nota.
- **PRECONDICIÓN INVALIDA**: nota fixture creada tras indexar el runtime, identidad SELF ausente o Git pre-sucio → corregir fixture/harness y **no** calificar como fallo de Core.
- **Entrada vacía / payload inválido**: smoke de transporte técnico; no pertenece a la matriz de operaciones de notas.

## Preguntas de validación pendientes (no imponer hipótesis)

1. **Creación sin tipo explícito:** para «Botánica» y «Jardinería», ¿un error/no-creación es suficiente cuando ningún tipo canónico encaja, o debe explicar que no existe un tipo aplicable? Para Botánica, el criterio expresado por el usuario es no crearla; esto prevalece.
2. **Propiedad de hechos SELF y Calendar:** `Hoy he comprado pan` quedó como fact en `person` y se mostró en Calendar. ¿Es este el comportamiento deseado, o es obligatorio escribirlo físicamente en el `calendar_day`, en otra nota de tipo canónico o en ambos? **No imponer un requisito de duplicación.**
3. **Búsqueda y formato:** una consulta que dice «¿Qué dice la nota X?» puede devolver el contenido literal sin sintetizar. ¿Debe ocultar marcadores técnicos incluso en la primera etapa, o se considera presentación/UX posterior? **No confundir esta decisión con localizar la nota.**
4. **Búsqueda de tema sin nombre exacto:** `En una frase, ¿qué es la fotosíntesis?` exige identificar semánticamente una nota y resumir varios facts. ¿Incluirla ahora o después de validar lectura exacta de nota?
5. **Jardinería como `concept` fixture:** las pruebas UPDATE presuponen que existe así; esto no obliga al sistema a clasificar toda petición nueva «jardinería» como `concept`.

**Regla de ejecución provisional:** continuar en autonomía con los casos positivos indiscutibles (READ por nombre, UPDATE de fact con nota existente, CREATE con tipo explícito y NoteSchema válido, replay); no introducir cambios semánticos para forzar las expectativas marcadas **[validar]** hasta recibir la validación del usuario. No gastar proveedor probando `Hola` ni 2+ facts.
