# Odyssey — contrato del MVP de notas y núcleo (14-11-2026)

**Estado:** normativa funcional aprobada para diseñar tests y revisar código; no implica que el código haya superado nuevos E2E. **Autoridad:** última decisión explícita del usuario, este contrato, NoteSchema de la rama y suite revisada. Documentos de octubre posteriores al 01/10 sirven para recuperar intención, no para fusionar Router/E3 antiguos.

## 1. Alcance funcional actual

Buscar notas existentes, crear notas tipadas faltantes y añadir **un único fact de usuario** al propietario correcto. Buscar devuelve **el contenido recuperado**, no una síntesis generada por otra IA en el MVP. Una IA que redacta respuestas naturales es trabajo posterior.

Fuera de alcance: «Hola»/conversación social, dividir 2+ facts, Tasks/Events/Work Sessions, despliegues DEV/PROD. Error/no-op sin escritura para un saludo es aceptable. No crear un tipo genérico a partir de una propuesta previa todavía no aprobada.

## 2. NoteSchema independiente de pruebas

- `config/note-schema.json` contiene tipos **de la rama actual de producto**: `project`, `document`, `person`, `calendar_day` (gestionado por Calendar). **Retirados `journal_entry` y `concept`**. Sin reintroducirlos ni usarlos como fallback.
- `tests/fixtures/odyssey-test-note-schema.json` es una definición **separada** con los tipos de producto y tipos sintéticos `place`, `vehicle` y `book`. Las pruebas nuevas deben inyectarla explícitamente (argumento `schema` o `ODYSSEY_SCHEMA_PATH`) y usar vaults exclusivamente sintéticos.
- No activar el esquema nuevo contra una bóveda real antigua sin revisar si existen notas de tipos retirados. El historial Git conserva su definición antigua; no modificar notas privadas ni DEV/PROD.
- `calendar_day` no es un tipo de nota ordinaria elegido por inferencia: Calendar es la app que administra su identidad temporal y ciclo de vida. Types de Tasks/otras Apps pueden ser gestionados por sus aplicaciones en fases posteriores.

## 3. Un fact ≠ un solo fichero

**Propietario semántico del fact:** «Ayer conocí a Guille», «Hoy vi a Guille», «Hoy compré pan», «Hoy paseé con mi mujer» → **Calendar Day de la fecha en que ocurrió**, no nota biográfica de la persona ni siempre la fecha de captura. `happened_at != captured_at`. «Guille trabaja en Airbus» → nota de Guille (person), porque describe la entidad.

**Identidad referenciada:** si una mención singular encaja claramente en un tipo canónico y no existe nota sin conflicto, **crear esa nota**, aunque tenga contenido vacío, y **enlazarla** desde el fact. Si ya existe, reutilizarla. Si un alias es ambiguo o no hay permisos, aclarar sin escritura parcial. Si una palabra no corresponde a tipo canónico (empresa/objeto fuera del esquema), no inventar nota; preservar literal cuando sea semánticamente válido o aclarar si la identidad es imprescindible. No inferir vínculos de parentesco sin fuente válida.

**Ejemplo concreto** con «Ayer conocí a Guille» y contexto hoy=14/11/2026: resolver ayer=13/11; buscar Guille (`person`); si falta, crear nota persona Guille con metadatos y **contenido vacío**; materializar `calendar/days/2026-11-13.md`; escribir allí exactamente el fact del encuentro con wikilink canónico a Guille; persistir ambos en **una operación coherente**, sin copiar el fact a la nota persona; Git/recarga/replay no duplican nada. Si Guille ya existe, solo cambia el día.

**Atomicidad:** un fact del usuario puede implicar más de un archivo físico autorizado: la nota propietaria y notas auxiliares de identidad. Validar todas las operaciones antes de confirmar y no dejar la petición parcialmente escrita. Ningún código especial por «Guille», verbos, idioma, tipo ordinario o número de menciones; solo capacidades genéricas basadas en esquema.

## 4. Separación de componentes

1. Interpretación: identificar READ/WRITE, un fact, fecha, propietario, menciones y capacidades disponibles; no ejecutar persistencia ni introducir casos por frase.
2. Temporal: resolver fechas relativas con zona horaria, sin ser dueño de la escritura.
3. Búsqueda/identidad compartida: encontrar, desambiguar o declarar ausencia; reutilizable por lecturas, updates y referencias de creación.
4. Notes / Calendar / Apps: decidir propietario y restricciones; Calendar gestiona días deterministas, otras Apps sus propios ciclos, sin duplicar escritor.
5. Core/E3: puerta compartida de validación, autorizaciones, resolución referencial, materialización, Markdown, Git, revisiones, idempotencia y persistencia atómica.
6. Presentación MVP: exponer **contenido real** de las notas recuperadas; IA de respuesta natural vendrá después. Separar fallo de búsqueda de fallo de presentación.

## 5. Tests primero, auditoría después

Test = frase literal + esquema inyectado + vault antes (rutas/tipos/IDs/aliases/facts/actor/días) + propietario y entidades auxiliares permitidas + respuesta esperada + diff físico completo + Git/reload/replay + veredicto. El usuario valida el oráculo antes de desarrollar. 0/1 fact no equivale a cero/una nota creada. Repetir principios con diferentes personas, fechas, tipos y lenguas sin codificar nombres. E2E requiere UI original→n8n aislado→runtime→proveedor real cuando corresponda→Markdown/Git→recarga. Unit/mocks no equivalen a E2E.

## 6. Estado técnico verificado y límites

- El código existente en `odyssey_core/write_target.py` resuelve o crea notas ordinarias tipadas; `odyssey_core/temporal.py` materializa días; `odyssey_core/calendar_queries.py` construye proyecciones. **NO está demostrado** el recorrido completo de crear una persona auxiliar y escribir el fact en el día. Requiere tests y una corrección de mecanismo general, no un parche por el ejemplo.
- `odyssey_core/atomic_facts.py` genera encabezados por día de **captura**; no son el destino automático del acontecimiento. `calendar_queries.py` incluye ramas legacy `journal_entry` cuya retirada necesita análisis de compatibilidad; no borrarlas solo con grep.
- La propuesta de answerer de `workflows/odyssey-online.ts` está sin commitear ni desplegar y fuera del MVP de lectura literal. Preservarla por seguridad, no integrarla por inercia.
- Los skills, agentes y auditores posteriores a octubre son fuentes históricas: recuperar métodos, no reglas anticuadas de Router, R0, DEV ni presupuestos pasados.
