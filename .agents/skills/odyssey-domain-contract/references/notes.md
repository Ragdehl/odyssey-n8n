# Notas: esquema, identidad y ciclo de vida

**Fuente autoritativa viva:** `config/note-schema.json`, `odyssey_core/schema_types.py`, `odyssey_core/planner_capabilities.py`, `odyssey_core/materialization.py`, `odyssey_core/persistence.py`, `odyssey_core/write_target.py`. Esta referencia describe cómo consultar el sistema; **no sustituye** el esquema ni autoriza migrarlo.

## 1. Qué es una nota

Es un archivo Markdown canónico con frontmatter válido y contenido, identificable de manera estable **independientemente del nombre del archivo**. La metadata obligatoria definida por el esquema actual v3 incluye:

- `id` estable, `name` identificador legible y `type` de un registro controlado.
- `created_at` / `updated_at`: timestamps de ciclo de vida de la nota, con zona horaria; **no son automáticamente la fecha del acontecimiento**.
- `created_by` / `updated_by`: procedencia identificable (`human` y/o `app`); nunca inventar identidad autenticada.
- `revision` positiva, incrementada en una actualización, y `schema_version`.
- Campos adicionales por tipo, como `entry_date` en `journal_entry` y `date` en `calendar_day`. Los opcionales como aliases/tags no reemplazan tipos.

No suponer que el título es el ID, que una ruta existente significa nota indexada, ni que una nota semántica es un archivo de calendario. Comprobar el fichero, metadatos, indexación y lectura UI por separado.

## 2. Tipos actuales (verificar SIEMPRE contra el JSON antes de actuar)

| Tipo | Identidad y uso | Límite |
|---|---|---|
| `concept` | Concepto abstracto, tema o dominio **identificable y reutilizable** que acumula conocimiento | No es el destino para cualquier pregunta, reflexión, tarea, hecho aislado o entidad infraclasificada |
| `project` | Iniciativa con objetivo o trabajo propio | No crear «proyecto» para un hecho sin proyecto |
| `document` | Documento/artefacto documental independiente | No sustituye cualquier registro de actividad |
| `person` | Persona identificable sobre la que se pueden guardar facts autorizados | Un hecho sobre «yo» requiere vínculo SELF real y permisos |
| `journal_entry` | Experiencia, reflexión o entrada de diario | Requiere `entry_date`; un acontecimiento aislado no obliga a crear una nota de diario |
| `calendar_day` | Superficie de día con `date` para navegación temporal | `managed_by: calendar`, **no** un tipo de nota que la IA pueda elegir como CREATE semántico general |

Si el esquema cambia, actualizar estas descripciones en una revisión controlada; **no restaurar ni borrar tipos históricos ahora**. El código `ordinary_type_definitions()` excluye tipos `managed_by` de los targets semánticos ordinarios.

## 3. Clasificación y CREATE

Antes de cualquier CREATE:
1. Contar facts y comprobar alcance MVP.
2. Entender **qué identidad se pretende representar** (no confundir el tema de la frase con un sujeto canónico).
3. Leer `types[]`, propiedades y `managed_by` del JSON actual. Evaluar si alguna clase encaja semánticamente y con suficiente certeza; ni `concept` ni un tipo explícito se fuerzan para obtener un PASS.
4. Comprobar si la identidad ya existe (incluyendo nombres/aliases) y las reglas de creación, permisos y procedencia. No crear un duplicado para responder una pregunta.
5. Si la clasificación está justificada, crear con tipo, id, nombre, campos obligatorios y actor, persistir antes de contestar, indexar y verificar; **la fixture no debe existir previamente en el test positivo de CREATE**.
6. Si no es representable, **0 escrituras** y respuesta explicativa o aclaración apropiada son comportamiento esperado; separar la corrección de no escribir de la calidad de respuesta.

Ejemplos para razonar, **nunca reglas por texto**:
- `Crea una nota de concepto nueva titulada Astronomía básica con el contenido: La Luna refleja la luz del Sol.` contiene un tipo explícito aceptado y un hecho único: puede ser prueba positiva si sujeto/propiedades son válidos y no existía la nota.
- `Crea una nota nueva titulada Botánica con el contenido: La fotosíntesis transforma luz en energía.` **no obliga** a elegir `concept`. Comprobar representabilidad real; que no se escriba NO prueba un fallo.
- `Crée une nouvelle note de concept intitulée Photosynthèse...` sigue los mismos criterios en francés, sin caminos especiales por idioma.

## 4. READ, UPDATE, referencias y fechas

**READ:** comprobar existencia y visibilidad de la nota/autorización antes de preguntar. Si no existe, no sembrarla durante un test de nota ausente; no inventar facts. Verificar que la respuesta usa contenido real. Si una nota existe físicamente pero aún no está en el índice, actualizar/reiniciar el runtime sintético o usar el mecanismo de indexación apropiado y registrar la precondición, no llamar a esto un fallo de la IA.

**UPDATE:** preparar si es necesario una nota **sintética canónica, ya comprometida en Git antes del test**, con id, tipo y revision. Preservar metadata protegida y facts anteriores; añadir/modificar únicamente el nuevo fact permitido. Si el hecho menciona otra entidad («la Tierra»), una referencia no autoriza por sí sola a crear una nota nueva para ella. Las referencias irresueltas se tratan por el mecanismo general de preflight, no por el nombre propio.

**Fecha y Calendar:** `Hoy he comprado pan` es un fact con tiempo de dominio. La fecha de captura del hecho, `created_at` de la nota y el `calendar_day.date` pueden diferir; Calendar puede **mostrar un fact almacenado en `person`/`concept`** sin duplicarlo físicamente en el fichero del día. Para evaluar escritura, identificar **dónde el esquema y la operación decidieron ser propietarios del fact** y verificar la proyección, los sidecars derivados y el commit necesario, sin asumir dos escrituras principales.

**Autoridad SELF:** un «yo» no se convierte en nombre por inferencia del modelo. Requiere identidad autenticada, vínculo a nota `person` permitido y permisos. El host sintético puede aportar una identidad de fixture confiable al n8n CLEANROOM; registrar explícitamente esta inyección de prueba, **no afirmar que la UI original autentica usuarios reales**.

## 5. Atomicidad y persistencia

El `request_id` y ordinal identifican facts de Odyssey marcados como `<!-- odyssey:fact request=... ordinal=... -->`; se mantiene su procedencia y deduplicación. Comprobar diff de **todas** las rutas Markdown antes/después, HEAD/commit/revision, links derivados y estado de Git.

Para el MVP de **1 fact**: como máximo un cambio semántico principal autorizado; los artefactos de proyección de Calendario pueden existir, pero todos los efectos duraderos requeridos deben estar consistentemente guardados. No aceptar el caso si aparece una segunda nota semántica no solicitada. Replay con mismo UUID/payload no vuelve a llamar al proveedor ni duplica facts, revisiones o commits.

Un `HTTP 200`, un ACK «guardado» o ver datos en Calendar sin comprobar Markdown/Git **no demuestran por sí solos** la persistencia.
