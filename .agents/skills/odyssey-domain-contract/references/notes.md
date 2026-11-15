# Notas y propietario del conocimiento

**Regla de generalidad transversal:** [ejecución semántica genérica](../../../../docs/architecture/generic-semantic-execution.md). Prohibido programar por expresión, orden sintáctico o tipo ordinario; los tipos `managed_by` son excepción funcional de app, no de lenguaje. Aplicar solo a casos aprobados y rechazar parches específicos aunque las pruebas pasen.

**Fuente de verdad:** `config/note-schema.json` en la rama de producto; `tests/fixtures/odyssey-test-note-schema.json` para tests. Nunca usar el tipo inferido de un nombre de archivo.

## Esquemas

Producto: `person`, `project`, `document`, `calendar_day` (`managed_by: calendar`). No están en el registro actual `journal_entry` ni `concept`. El schema de test añade `place`, `vehicle` y `book`, tipos sintéticos ordinarios para probar genericidad. La selección de tipos válidos y propiedades procede dinámicamente del schema pasado al motor.

Todas las notas requieren metadatos canónicos `id`, `name`, `type`, `created_at`, `updated_at`, `created_by`, `updated_by`, `revision`, `schema_version` y propiedades obligatorias según clase. **Nota vacía** = metadata válida, sin facts en el cuerpo; no inventar texto de relleno.

## Regla de propietario y enlaces

«Ayer conocí a Guille»: Temporal resuelve ayer en la zona horaria; el Calendar Day de esa fecha es propietario del único fact «Conocí a Guille». Antes se busca una identidad `person` Guille; si no existe, no hay conflicto y el contexto permite crearla, se crea una nota persona de cuerpo **vacío**. El contenido del Day enlaza a Guille y al usuario SELF autenticado; ambos deben tener backlinks recuperables. Si Guille ya existe, se enlaza la misma identidad. No escribir el encuentro en Guille y en el día a la vez.

«Hoy compré pan» pertenece al contenido del día, no a la nota `person` SELF. «Hoy paseé con mi mujer»: el hecho va al día; SELF y pareja solo se enlazan si tienen identidad y relación respaldadas. «Guille trabaja en Airbus» actualiza la nota Guille porque el fact describe a Guille; no inventar nota de empresa sin tipo aplicable.

`aliases` ya es metadata global: no inventar Guille/Guillem/Guillermo/Willy sin evidencia. READ entrega contenido y backlinks de cualquier nota. Las relaciones con SELF se reconocen desde propiedades generales **o facts fiables**, no desde un campo ad hoc `spouse`. Las propiedades `person` (relaciones y nacimiento parcial) están acordadas semánticamente pero **no implementadas**: definir precisión y representación antes de cambiar el esquema.

`happened_at` (fecha del hecho) y `created_at`/momento de captura son diferentes. No confundir una cabecera `# Added` con propiedad semántica.

## Coherencia

La capacidad de búsqueda/resolución es compartida por lectura y escritura. No escribir parcialmente ante ambigüedad o permisos insuficientes. Una petición con **1 fact** puede crear una nota propietaria y notas auxiliares autorizadas; conservar **solo una copia semántica del fact**, Git atómico y replay idempotente. Calendar tiene capacidades especiales por `managed_by`, pero usa validación y persistencia común, sin escritor alternativo.
