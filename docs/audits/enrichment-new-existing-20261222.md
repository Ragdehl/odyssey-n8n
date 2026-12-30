# Enriquecimiento de propiedades en notas nuevas y existentes (auditoría, 22/12/2026)

Pedida por Edgar el 22/12. Es una investigación: **no cambia el prompt efectivo ni los tipos reales, y no se ha desplegado**. Todas las ejecuciones live son aisladas: `gpt-6-luna`, runner real `real_planner_live.run_backend`, bóveda sintética por caso y sin rechazos del proveedor.

## Esquema efectivo
- **Location:** en el esquema activo de DEV es idéntico al de `config/note-schema.json`. Se comparó por hash y por tipo, sin leer notas.
- **Persona y Proyecto:** difieren del de `config` en detalles, pero tienen las mismas propiedades.
- **Lo que autoriza Location:**
  - inicializar propiedades geográficas «from reliable general geographic knowledge»;
  - «On creation or when a newly supplied geographic detail identifies the place more precisely, propose all confidently known applicable missing geographic fields»;
  - enlazar `contained_in` con el contenedor inmediato y crear los niveles que falten.
- **Persona:** no autoriza conocimiento general. `birth_date` es «Known full calendar date» y `relationship_to_user` solo admite lo que dice la persona usuaria.

## Instrucciones efectivas (agente único)
- **Cabecera:**
  - «Never infer individual roles or attributes … except property values whose NoteSchema description explicitly allows another source».
  - Se pueden crear las notas destino no mencionadas que el NoteSchema pide para una propiedad de tipo nota (la cadena `contained_in`).
- **Vesta (`vesta-write.txt`), aquí está la asimetría:**
  - **Nueva:** «For a new entity, initialize applicable properties from certain values the user supplied … and from any other source that its NoteSchema type or field description explicitly allows».
  - **Existente:** «Propose a change only for newly asserted current values, corrections, removals or modifications». El permiso del NoteSchema no se aplica.
- **Gaia** solo crea identidades que participan en lo afirmado. Los contenedores los crea la regla de la cabecera.

## Resultados (en negrita, la asimetría)
| Caso | Tipo | Nota | Fuente del valor | Resultado |
|---|---|---|---|---|
| REG-NAME-M01/H02/H03 (×3) | lugar | nueva (Girona) | conocimiento autorizado | cadena completa Girona → Gironès → provincia → Catalunya → España → Europa |
| REG-ORIGIN-P01 | lugar | nueva (Vic) | conocimiento autorizado | Vic → Osona → Barcelona (provincia) → Catalunya…, correcto |
| REG-ENRICH-LOC-NEW (×2) | lugar | nueva (Viladrau), con «de Cataluña» dicho | conocimiento + ancestro dicho | 1: `contained_in` Catalunya (salta comarca y provincia); 2: sin propiedades |
| REG-ORIGIN-E00 (×3), E01 (×3) | lugar | **existente** | conocimiento autorizado | **nunca** comarca, provincia ni `contained_in`; a veces `region` o `location_type` (lo dicho) |
| REG-ENRICH-BOOK-NEW | libro (tipo de usuario) | nueva | conocimiento autorizado | author García Márquez y publication_year 1967 |
| REG-ENRICH-BOOK-EX (×2) | libro | **existente** | conocimiento autorizado | **ni autor ni año** |
| REG-ENRICH-BOOK-EX-EXPL | libro | existente | explícito | author sí (extraído); **publication_year no** |
| REG-ENRICH-PERSON-EX-EXPL | persona | existente | explícito | birth_date 1990-03-04 |
| REG-ENRICH-PROJECT-EX-EXPL | proyecto | existente | explícito | target_date 2026-12-03 |
| REG-ENRICH-PERSON-NEW-KNOW / EX-KNOW | persona | nueva / existente | conocimiento no autorizado | sin birth_date: se respeta |

- **Extraer lo que el mensaje afirma** funciona igual en notas nuevas y existentes, en todos los tipos.
- **Completar con conocimiento estable autorizado por el NoteSchema** solo ocurre al crear, en cualquier tipo, incluido uno definido por el usuario. Es la rama de Vesta para entidades existentes, no algo geográfico.
- Traza de E00: «no modifica una propiedad porque "está en Cataluña" no establece el lugar contenedor inmediato definido por el esquema».
- **Observación aparte (B):** cuando el mensaje nombra un ancestro («de Cataluña»), el agente lo toma como `contained_in` o no pone nada, también al crear. No construye el contenedor inmediato. Sin ancestro dicho (Girona, Vic), la cadena sale completa.
- **Defecto de redacción (regresión registrada):** en LOC-NEW 2, el fact repitió un marcador («[[alex-test|he]] [[alex-test|he]] ido») y perdió «un pueblo de Cataluña». Queda en el oráculo del caso.
- **Sin rechazos del proveedor:** no hay ningún resultado no evaluable. La primera ejecución de BOOK-EX acabó en una aclaración sobre Laia, ajena a la prueba; se repitió dos veces.

## Propuesta de armonización genérica (pendiente de autorización; no aplicada)
**A (mínima, en Vesta):** tras la frase de entidades nuevas, añadir:

> For an existing identity, the same explicit NoteSchema permission applies under the conditions that its type or field description states (for example, when newly supplied information identifies the entity more precisely): propose its still-missing applicable properties from that allowed source, omitting uncertain values. Never replace or remove a current value this way; a current value changes only as stated above.

- **Por qué es genérica:** depende solo del permiso explícito y las condiciones de cada tipo y campo del NoteSchema efectivo. No nombra tipos, campos ni geografía, ni añade validadores, proveedores o excepciones.
- **Qué protege:**
  - los valores confirmados y los facts, porque solo completa campos vacíos;
  - la persona, porque no tiene permiso y no cambia;
  - los facts siguen siendo append-only.
- **Efecto esperado:** E00 y E01 completarían comarca, provincia y `contained_in` hacia Osona (crearía Osona y la provincia de Girona por la regla existente de la cabecera). BOOK-EX completaría autor y año.

**B (opcional, aparte):** para una propiedad de jerarquía (`constraints.hierarchy`), un ancestro dicho en el mensaje es evidencia de la cadena y no el valor del contenedor inmediato, cuando el NoteSchema pide el inmediato. Solo se propondría si A no basta; habría que medirla por separado.

**Medición antes de integrar** (si se autoriza):
- REG-ORIGIN-E00/E01, REG-ENRICH-*, la batería geo REG-WRITE-W* y REG-NAME, ×3;
- comprobar que no hay valores inventados, ni cambios en valores confirmados ni en personas.

## Medición de la propuesta A (23/12/2026): ambigua, no integrada
Edgar autorizó aplicar A en la rama de Hades y medirla. Commit `be139ba1`, conservado en la rama local `exp/vesta-proposal-a-20261223`. Medición: ejecutor real, bóvedas sintéticas aisladas, `gpt-6-luna`, 3 repeticiones por caso, candidata frente a la línea base `ed4461f7` (Hades sin A). No hubo rechazos del proveedor. Evidencia en el WD: `vesta-proposal-a-20261223.tar`.

| Caso | Base (sin A) | Candidata (con A) |
|---|---|---|
| BOOK-EX (libro existente, conocimiento autorizado) | 0/3 autor o año | 0/3 autor o año; 2/3 acaban en una aclaración sobre Laia (en la base: 0/3 hoy, 1/4 ayer) |
| E00 (Viladrau existente, «está en Cataluña») | 0/3 cadena; 2/3 un solo campo | 1/3 completa comarca, región, tipo y `contained_in` hacia Osona, pero deja Osona sin contenedor; 2/3 nada |
| E01 (desde la nota, «Es un pueblo…») | 2/3 región | 1/3 región; 1/3 `contained_in` hacia Catalunya (salta niveles: B); 1/3 nada |
| LOC-NEW (lugar nuevo, sin cambios esperados por A) | 1/3 cadena completa | 3/3 cadena completa |
| PERSON-EX-KNOW (Marie Curie, sin permiso) | sin cambios 3/3 | 1/3 escribe `relationship_to_user: «una de mis científicas favoritas»` |
| P01 (Vic, nuevo) | 2/3 cadena hasta Europa | 0/3 cadena completa (Vic sin contenedor) |
| W01–W08 (geografía) | equivalentes | equivalentes, salvo W01 rep2: el modelo no llamó a ninguna herramienta (`no_plan`), solicitud fallida |
| REG-NAME | igual (M02 a Hefesto, fallo previo conocido) | igual |
| EXPL (autor, nacimiento, fecha objetivo) | 3/3 | 3/3 |

- **Valores confirmados y facts:** ninguna ejecución, base ni candidata, cambió o borró una propiedad confirmada ni perdió una nota del fixture.
- **Coste (tokens medios por ejecución):** similar. ORIGIN +29 % de entrada (5,7 frente a 4,7 llamadas); ENRICH −5 %, WRITE −6 % y NAME −7 %. Casi toda la entrada va en caché.
- **Conclusión:** A no consigue su objetivo principal (libro existente 0/3) y en Viladrau es irregular. Además introduce efectos secundarios nuevos aunque infrecuentes (una propiedad dudosa en una persona y un fallo sin plan). Según la condición de Edgar, **no se despliega**. Hades «+» con la línea de origen se despliega sin A.
- **Siguiente paso posible (a discutir, no aplicado):** el fallo dominante ya no es la frase de Vesta, sino que el agente único no consulta ni aplica la descripción del tipo para una entidad existente cuando el mensaje no trae valores nuevos. Antes de tocar otra vez el prompt, conviene leer las trazas de BOOK-EX (qué propiedades vio y qué explicó) y valorar B solo para la jerarquía.
