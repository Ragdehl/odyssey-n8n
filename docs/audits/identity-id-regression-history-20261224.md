# Historia de dos fallos del 24/12: «Rita» y G07 (IDs mal copiados)

Investigación pedida por Edgar el 24/12: averiguar si hubo regresión y desde cuándo, antes de aplicar ninguna corrección. Solo se usó evidencia existente:
- Git;
- trazas de DEV (solo lectura);
- baterías del 23/12 archivadas en el WD (`native-prompt-{pilot,battery,final}-20261223.tar`, extraídas en `~/.local/state/odyssey/history-20261224`, con `scan.py`);
- la reproducción focalizada de Rita del 24/12 (`bealive-20261224`).

No se cambió ningún prompt, Core ni representación de IDs.

Constantes en todas las versiones comparadas (`5faf1fdd`, `2081938a`, `21ee8d1a`, `81e003cd` y `d4c73dd9`): modelo `gpt-6-luna`, esfuerzo `medium`, `MAX_ROUNDS = 16` y `MAX_SUBMITS = 3`.

## 1. «Rita» (nombre abreviado)

**Evidencia de DEV.** Las notas son las mismas en todos los casos: Margarita Carrero no ha cambiado desde el 18/12 y nunca ha tenido alias.

| Momento | Versión DEV | Operación | Resolución de «Rita» |
|---|---|---|---|
| 20/12 00:26 | `2081938a` | READ «Como se llaman los padres de Rita» | `existing` → Margarita Carrero |
| 20/12 22:45 | `21ee8d1a` | READ «Quienes son los padres de Rita?» | `existing` → Margarita Carrero |
| 24/12 17:34 | `d4c73dd9` | REMINDER «Recuérdame hablar con Rita…» | `ambiguous`, candidata Margarita |
| 24/12 18:39 | `d4c73dd9` | WRITE (G07) | `ambiguous`, candidata Margarita |

En los dos READ las herramientas fueron equivalentes: SQL `LIKE '%rita%'`, `read_notes` y la misma nota sin alias. En la primera, la explicación de Hermes dice: «La nota de Margarita Carrero identifica a Rita».

**Baterías archivadas del 23/12** (baseline `81e003cd` frente al prompt nativo):
- Los nombres de pila se enlazan igual en los dos brazos:
  - «Jana» → «Jana Prova» en BOOK-EX, M01 y H02;
  - «Ainhoa» → «Ainhoa Ortega» en R08;
  - «Lluc» y «Aina» en F4.
- Divergencia: BOOK-NEW queda `ambiguous` con la candidata 1/5 con el candidato. La baseline no la tuvo, con 1 ejecución.
- **Ninguna batería tenía un nombre truncado** («Rita» por «Margarita»). Para ese patrón no hay cobertura histórica.

**Cambios candidatos entre `21ee8d1a` y `d4c73dd9`:**
- `c90a706c` (21/12): definición más estricta de `ambiguous` («an identifiable referent the evidence does not settle»);
- `ae541bda` (23/12): prompt nativo; la regla de identidades de HERMES se reescribió y termina en «Preserve unresolved ambiguity»;
- `926bd435` (24/12): candidatos semánticos con valores filtrables;
- 76676421, 615eccd6, 333e0baa y 54035f9f: READ, VESTA/NOVA y otros ajustes.

**Clasificación:**
- **Regresión no demostrada todavía.** Que el 20/12 se enlazara y el 24/12 no es un indicio fuerte, pero se mezclan dos variables: la operación (READ frente a REMINDER/WRITE) y la versión. Separarlas requiere una comparación live focalizada (§3).
- **Capacidad nueva, no regresión:** desde que existen (`2e50bead`, 19/12), los recordatorios nunca admitieron referencias pendientes (`link_refs: existing or self`). Conservar la candidata no arregla la identificación: solo evita perderla.

## 2. G07: UUID mal copiados y el plan reenviado entero

- **Representación de los IDs.**
  - Cadena (hasta el 18/12): Atlas usaba identificadores retenidos `sN` para las colecciones (`select_sql_members`, `retain_semantic_members`), según el principio de ADR 0011 «IDs retenidos sN sin retranscripción». Las identidades singulares sí iban como `notes.id`.
  - Agente único (`5faf1fdd`, 18/12): esas herramientas se quitaron de forma explícita: «select_sql_members, read_member_evidence and retain_semantic_members do not exist: return confirmed member IDs directly». Desde entonces el modelo copia UUID completos, también los de miembros, en `read_notes`, `explore_relations` y `submit_plan`.
  - Las notas de DEV tienen UUID desde el núcleo de septiembre. Las fixtures de las baterías usan slugs, así que nunca han medido este riesgo.
- **Reenvío del plan entero** con `MAX_SUBMITS = 3`, desde `5faf1fdd` (18/12). Cada rechazo obliga a reemitir todo el plan, y en G07 la reemisión perdió `new_name`/`new_type` de una identidad que estaba bien.
- **Evidencia de DEV.** Son 23 planes con traza guardada:
  - 18/12 15:03: un UUID mal copiado de **la misma nota** (`16857301-1b87-439d-b302-…`); se reenvió y se aceptó.
  - 21/12: dos planes con 10 y 11 UUID, aceptados al primer intento.
  - 24/12 18:39: tres rechazos y fallo terminal.

**Clasificación:** es un **fallo previo**, presente desde el cambio al agente único del 18/12. La causa es un cambio de diseño que retiró los identificadores retenidos. No es una regresión de las últimas versiones, aunque cuantas más entidades tiene el mensaje, más probable es.

## 3. Comparaciones live propuestas (sin ejecutar; requieren autorización)

- **Rita:**
  - versiones `21ee8d1a` (DEV del 20/12), `81e003cd` (anterior al prompt nativo) y `d4c73dd9` (actual);
  - casos REG-REM-SHORT-NAME (recordatorio), -FACT y -READ, ×3;
  - 27 ejecuciones, unos 0,05 USD.
- **G07:**
  - G07 con UUID ×3 en `d4c73dd9` y en `21ee8d1a`;
  - la misma fixture con slugs ×3 en `d4c73dd9`, para aislar el formato del ID;
  - 9 ejecuciones, unos 0,18 USD.
- **Tope conjunto propuesto:** 0,30 USD, en serie, con las paradas por memoria y por rechazo económico del runner real.

## 4. Resultados de la comparación live (24/12, autorizada por Edgar)

36 ejecuciones en serie, 0,155 USD acumulados (tope 0,30), sin rechazo económico ni parada por memoria.
- Evidencia: `~/.local/state/odyssey/histlive-20261224` (`live.log`, `out/<versión>/plans`, `analyze.py`) y el WD (`histlive-20261224.tar.gz`).
- Las versiones antiguas se ejecutaron en worktrees separados (`odyssey-hist-21ee8d1a` y `odyssey-hist-81e003cd`), con el mismo `run.py` y las mismas fixtures sintéticas.

**Rita**: «Rita» enlazada a la única Margarita.

| Caso | `21ee8d1a` (DEV 20/12) | `81e003cd` (antes del prompt nativo) | actual `d4c73dd9` |
|---|---|---|---|
| READ «¿Cómo se llaman los padres de Rita?» | 3/3 enlazada, respuesta correcta | 3/3 | 3/3 |
| Recordatorio | 1/3 (las demás: 1 `literal`, 1 `ambiguous`) | 0/3 (2 `ambiguous` con candidata, 1 sin referencia) | 1/3 hoy (1 pide aclaración) + 0/5 antes = 1/8 |
| Nota ordinaria | 1/3 (2 `ambiguous` con candidata) | 1/3 | 0/3 hoy + 0/3 antes = 0/6 |

Conclusiones:
- **No es una regresión demostrada.** La diferencia de DEV entre el 20/12 y el 24/12 se explica por la operación: en READ, «Rita» se enlaza 3/3 en las tres versiones. En WRITE y en recordatorios ya era mayoritariamente `ambiguous` o `literal` en las versiones antiguas.
- En WRITE: 3/12 enlazadas en las versiones antiguas frente a 1/14 en la actual. La tendencia es compatible con una caída leve, pero con estas muestras no es significativa.
- Es un comportamiento previo. Además, `21ee8d1a` llegó a dejar «Rita» como `literal` sin candidata, peor que la actual.

**G07** (unas 16 personas):

| Variante | Resultado |
|---|---|
| UUID, actual | 3/3 aceptadas, pero con **5 UUID mal copiados** en total. 2/3 se aceptaron en el 3.º y último envío permitido, con 8–9 rondas |
| UUID, `21ee8d1a` | 1/3 **sin plan**: agotó las 16 rondas en `read_notes` fallidos por UUID truncados o mal copiados. 1/3 con reenvío (UUID mal copiado y SELF). 1/3 limpia |
| Slugs, actual (misma fixture) | 3/3 al primer envío, 0 errores, 3–5 rondas |

Conclusiones:
- **El formato del ID es la variable decisiva**, y el fallo es previo (ya estaba en `21ee8d1a`), no una regresión.
- En las nueve ejecuciones «Tomeu» se enlazó a Bartomeu Grau y «Nora» se creó como persona nueva.
- Lo de «Nora» es un defecto del oráculo inicial: ninguna nota respalda que Nora sea Amparo. El oráculo se ha corregido.

## 5. Validación live focalizada de las correcciones (24/12, autorizada; tope 0,15 USD)

Ejecutada en la rama `fix/identity-refs-20261224`:
- commits: d9b4237a (IDs cortos), f209265f (pendientes en recordatorios), a4689f94 (criterio ATLAS) y d608012c (viaje en la UI);
- 23 ejecuciones en serie, 0,065 USD, sin rechazos económicos ni paradas por memoria;
- evidencia en `~/.local/state/odyssey/valfix-20261224` y en el WD (`valfix-20261224.tar.gz`).

Línea base: §4 (versión actual sin corregir) y la reproducción de Rita del 24/12.

| Caso | Antes | Ahora | Lectura |
|---|---|---|---|
| G07, UUID | 3/3 aceptadas, pero 5 UUID mal copiados; 2/3 en el 3.º y último envío; 8–9 rondas | 3/3 al primer envío, 0 errores, 0 lecturas fallidas, 4–6 rondas (22 IDs cortos) | corregido (IDs cortos) |
| Recordatorio «Rita» | 1/8 enlazada; las demás perdían la candidata | 3/3 `ambiguous`, guardada como pendiente con Margarita; 1/3 pregunta además | candidata conservada; la identificación sigue prudente en recordatorios |
| Nota ordinaria «Rita» | 0/6 enlazada (actual), 1/3 (antiguas) | 2/3 `existing`, 1/3 `ambiguous` con candidata | mejora (criterio ATLAS); variabilidad |
| READ «Rita» | 3/3 | 2/2 | sin cambio |
| CONFLICT (contraejemplo nuevo) | — | 3/3 sin enlace a Margarita, pendiente con ella como candidata | no sobreenlaza |
| TWO (dos Beatrices) | 3/3 con las dos candidatas, sin guardar | 2/2 pendiente con las dos | correcto |
| NONE (sin Margarita) | 3/3 literal | 2/2 pendiente sin candidatas | aceptable (sin enlace falso); la UI solo ofrece «Ninguna de estas» |
| ALIAS | 3/3 | 1/1 | sin cambio |
| REG-READ-R11 (dos Lauras) | ambiguo por diseño | 2/2 ambigua con aclaración | no sobreenlaza |
| REG-NAME-H03 | Jana enlazada, Hermes persona nueva | 2/2 igual | sin cambio |

Divergencias analizadas:
- **H03-v1 creó la jerarquía geográfica de Girona** (Gironès, provincia, Catalunya, España, Europa). Es el enriquecimiento geográfico declarado en NoteSchema y las ejecuciones del 23/12 también lo hacían a veces. Variabilidad previa, no regresión.
- **En CONFLICT, la mención guardada es la frase entera** («Rita, la fontanera que vino ayer»), no solo «Rita». Variabilidad de HERMES en el mention, sin efecto en el enlace.
- **SHORT-NAME-v2 rellena `clarification` y aun así crea el recordatorio pendiente.** Coherente con el contrato: el destino es seguro y la referencia queda pendiente.

## 6. Segunda validación focalizada (24/12 noche): criterio por operación, variantes de nombre y G07 equivalente

34 ejecuciones (29 más 5 tras ajustar la descripción de Persona), 0,091 USD, sin rechazos económicos ni paradas por memoria.
- Commits: 04dac6c2 (criterio para todas las operaciones), 67453ecd y el siguiente (`name_variants`), 2b5cd51e (G07 equivalente).
- Evidencia en `~/.local/state/odyssey/valfix2-20261224` (con `g07effects.py`, que analiza el Markdown persistido) y en el WD.

**Causa de REMINDER 0/3.** La evidencia ofrecida era idéntica a la de FACT y READ, pero los criterios de resolución de ATLAS estaban bajo «WRITE: RESOLVING REFERENCES». REMINDER no tenía ningún criterio declarado y READ tiene el suyo. Se amplió el alcance de forma genérica.

| Caso | Antes (§5) | Ahora |
|---|---|---|
| Recordatorio «Rita», sin variantes | 0/3 enlazado (pendiente con candidata) | **3/3 enlazado a Margarita** |
| Nota ordinaria «Rita» | 2/3 | 1/2 (la otra, pendiente con candidata) |
| READ | 2/2 | 1/1 |
| Fontanera (contraejemplo) | 3/3 sin enlace | 2/2 sin enlace (pendiente) |
| Dos Beatrices | 2/2 pendiente con las dos | 2/2 (1 pregunta además) |
| Sin Margarita | pendiente sin candidatas | igual |
| R11 (dos Lauras) | ambigua | ambigua |
| Recordatorio con `name_variants` | — | 3/3 enlazado |
| Fontanera con variante | — | 2/2 sin enlace (1 aclara, 1 pendiente): la variante sola no confirma |
| Dos Beatrices con variante | — | 2/2 pendiente con las dos |
| Crear «Margarita Bonet» | — | solo con la descripción de la propiedad: 1/3 con `["Rita"]` (las otras 2 no ponen ninguna propiedad, ni la relación); tras añadir una frase a la descripción del tipo Persona: **3/3 `["Rita"]`**; `aliases` siempre vacío |
| Crear «Unai Zubiri» (contraejemplo) | — | 4/4 sin variantes |

**G07 equivalente al fallo real**: «Rita» es la pareja, IDs UUID, ×3 sin variantes y ×2 con variantes.
- **Sin fallos técnicos:** 5/5 aceptadas al primer envío, 0 IDs mal copiados, 0 lecturas fallidas, 4–7 rondas.
- **Ningún duplicado.** La única nota nueva es «Mar».
- **Enlazados a sus notas en las 5:** Berta, la casa de Gemma, la abuela, Begoña, Iago, Unai, Bernat, Edurne y «Tomeu» (a Bartomeu Grau, nunca a Bartomeu Casals).
- **«Rita»:** enlazada a Margarita en 4/5; en la otra queda pendiente con ella como candidata.
- **Hijos y padres:** son miembros confirmados del conjunto en 4/5; en v2 quedan pendientes con sus candidatas.

Divergencias, todas presentes ya antes de las correcciones (§4 y §5):
- Gemma sin enlace propio cuando el enlace abarca «casa de mi tía Gemma».
- En v2, «mi/mis» enlazados a SELF y conjuntos familiares pendientes.

Son variabilidad de redacción de NOVA y de cardinalidad, no de identificación. Quedan para la batería integral.

El replay exacto de la traza real con datos de DEV no ha hecho falta: el análogo sintético reproduce la estructura (16 personas, UUID, forma corta de la pareja).

## 7. Regresión histórica completa (24/12 noche, autorizada; tope 0,55 USD)

- **Rama y ejecución:** `fix/identity-refs-20261224` en 34dbddf8. 103 casos en serie: 78 del repositorio (sin los 4 `personal_agent`, que no tienen runner disponible y no pasan por el bucle cambiado) y 25 de capacidades previas que solo existen en el archivo del 23/12 (F4, NAT y vocabulario), reconstruidos con el esquema exacto de sus manifiestos.
- **Repeticiones:** 9 casos repetidos tras corregir un defecto del arnés y 8 repeticiones de casos dudosos.
- **Coste:** 0.269 USD en la rama, más 0.003 USD en la base 832dec0b para atribuir REVIEW-HEFESTO; en total, sin rechazos económicos ni paradas por memoria.
- **Evidencia:** `~/.local/state/odyssey/integral-20261224` (`report.txt` caso por caso, `compare.py` y `out-harness-defect/`) y el WD.
- **Línea base:** la ejecución `fin` del 23/12 (prompt nativo) o, para los casos recientes, la evidencia del 24/12.

**Defecto del arnés (no del producto).** El `run.py` de estas campañas no pasaba `origin_note_id` ni `review_of` al runner real. Los 6 casos de nota de origen y los 3 de revisión se ejecutaron sin su contexto (aclaraciones y una respuesta en inglés). Se corrigió, se repitieron y su evidencia defectuosa se conserva aparte. Ya repetidos, coinciden con la línea base salvo los fallos previos indicados abajo.

Comparación estricta (resultado, notas creadas, enlaces por fact, recordatorios): 54 iguales y 49 divergentes. Clasificación de las divergencias:

| Clase | Casos | Lectura |
|---|---|---|
| Mejora buscada | REM-SHORT-NAME, -ALIAS (enlazan); G07-UUID (más enlaces, sin errores); H03 (Jana ahora enlazada); REM-TWO-AUNTS, ID-PROJECT-TWO, ID-BOOK-NOMATCH, NAMEVAR-CONFLICT (pendiente con candidatas en vez de perderlas) | nuevas capacidades |
| Variabilidad con el oráculo cumplido | ROUTE-A01, A04; NAME-H02; G01, G02, G06; G07-RITA-VARIANTS (Gemma o Roger sin enlace propio); ENRICH-LOC-NEW, -BOOK-NEW, -BOOK-EX-EXPL, -PERSON-NEW-KNOW (nota «Artículo» extra, sin `birth_date`); W01–W07 (nombres y jerarquía geográfica); NAT-CAL-ASSERTED-DATE; VOC-PERS-NEW, -NEWREL (un solo fact en lugar de dos); casos nuevos sin línea base (REL-*, LANG-*, F4-L-READ, ID-PROJECT-ONE) | redacción, alcance del enlace, nota de evento adicional |
| Fallo previo | ORIGIN-J01 (los tomates van a la nota personal; ya fallaba en los dos brazos el 23/12); REVIEW-HERMES (reemplaza el fact revisado en vez de añadir otro; el 23/12, 2/3; pendiente de la decisión de Edgar); **REVIEW-HEFESTO**: relevo a Hefesto 1/3 (2/3 se quedan en la guía de Atenea, sin borrador), frente a 3/3 el 23/12. En la base de la rama (832dec0b, sin estos cambios) da 0/3: es anterior a esta rama y probablemente viene de la delegación Olimpo, no de estas correcciones | no introducido por estos cambios |
| Cambio de diseño a confirmar | NAT-R1 («el taller»), REM-SHORT-NAME-NONE, REM-NO-MOTHER, ID-BOOK-NOMATCH: el recordatorio guarda una referencia pendiente **sin candidatas** donde antes quedaba literal | sin enlace falso; la UI solo ofrece «Ninguna de estas» |
| **Posible regresión** | **ENRICH-BOOK-EX**: 4/4 piden «¿Jana Prova u otra Jana?» con una sola Jana (el 23/12 enlazaba). La explicación cita que el nombre de pila solo no confirma: es una lectura demasiado prudente de la frase de a4689f94 | corrección propuesta, sin aplicar |
| **Posible regresión** | **REM-MOTHER**: 2/3 enlazan a Gemma (madre); 1/3 deja «mi madre» pendiente **sin candidatas** porque no consultó `relationship_to_user`. Antes, 15/15 (pvlive). Salida fácil que abre la corrección 2 ante una recuperación incompleta | corrección propuesta, sin aplicar |
| Variabilidad a vigilar | VOC-BOOK-EX: 1/3 crea la persona «García Márquez» (el oráculo lo prohíbe; 2/3 bien); ID-BOOK-AUTHOR: 2/3 enlaza (igual que su base del 24/12); NAMEVAR-CREATE: 0/1 variantes en la integral (4/5 en total con la frase del tipo) | sin acción |

## 8. Corrección de las dos regresiones y regresión integral 2 (24/12 noche)

**Corrección** (2b4ea584, solo en las instrucciones de ATLAS):
- Una coincidencia de la mención con el nombre registrado, los alias o una parte completa del nombre, sin otra candidata comparable y sin contradicción, es respaldo suficiente. La mera similitud semántica o ser la única candidata no lo es.
- Los criterios identificativos (relación, rol, atributo) se buscan también en las propiedades del NoteSchema que los representan antes de dejar una referencia sin candidatas.
- Sin reglas de personas ni validadores.
- Contraejemplos nuevos: REG-NAMEMATCH-SEMANTIC-ONLY y -OTHER-NAME.

**Validación focalizada** (`focal3-20261224`, 23 ejecuciones, 0,044 USD):

| Grupo | Casos | Resultado |
|---|---|---|
| Regresiones corregidas | Jana única (ENRICH-BOOK-EX) | 3/3 enlazada |
| | ENRICH-BOOK-NEW | 2/2 |
| | «mi madre» (REM-MOTHER) | 3/3 enlazada a Gemma |
| | VOC-BOOK-EX | sin persona «García Márquez» 2/2 |
| Contraejemplos | NO-MOTHER, REM-SHORT-NAME-CONFLICT, ID-BOOK-NOMATCH, SEMANTIC-ONLY | ningún enlace falso |
| | OTHER-NAME | «Eloi» nueva o pendiente, nunca Aleix |
| | NAMEVAR-TWO, TWO-AUNTS | pendientes con ambas candidatas |

**Comparador reparado** (`integral2-20261224/compare2.py`):
- La línea base exige el ID exacto del caso más la etiqueta de ejecución: NAMEVAR-CREATE ya no toma CREATE-NONE.
- Se compara con **todas** las ejecuciones anteriores del caso.
- Incluye las propiedades de las notas nuevas y de las existentes, los facts por nota propietaria, los recordatorios con sus pendientes y candidatas, y las consecuencias.
- Separa SAME (clave estricta igual), SAME_CONSEQUENCES (cambian la redacción, el alcance del enlace o el nombre de las notas nuevas), DIVERGES (con los componentes que difieren) y NO_BASE.
- Con este comparador, la integral 1 queda en 51 SAME, 5 SAME_CONSEQUENCES, 37 DIVERGES y 10 NO_BASE (antes, 52/51).

**Integral 2** (`integral2-20261224`): 105 casos (los 103 de antes más los 2 contraejemplos), en serie, con 3 repeticiones de NAMEVAR-CONFLICT. Coste: **0,274 USD**, sin rechazos ni paradas por memoria. Resultado del comparador: **71 SAME, 4 SAME_CONSEQUENCES, 30 DIVERGES**. Revisión manual de las 30 divergencias:

| Clase | Casos |
|---|---|
| Variabilidad con el oráculo cumplido | ROUTE-A04; NAME-M01, H02, H03; ORIGIN-P01; NAMEVAR-CREATE (`["Rita"]`); REM-SHORT-NAME (pendiente con la candidata en lugar de enlazar, admitido por el oráculo); REM-SHORT-NAME-TWO; LANG-*; G01, G03; G07-RITA (Rita y Tomeu pendientes con su candidata, conjuntos confirmados); ENRICH-BOOK-EX-EXPL; W01–W07 (jerarquía y propiedades geográficas; W06 pregunta entre las dos abuelas); NAT-CAL-ASSERTED-DATE; NAT-Z1; NAMEMATCH-OTHER-NAME (Eloi nueva) |
| Mejora | REVIEW-HERMES: añade un fact nuevo, append-only, en lugar de reescribir el revisado |
| Fallo previo | ORIGIN-E00 (provincia de Barcelona: el oráculo lo prohíbe; ya figuraba como FAIL parcial); ENRICH-LOC-NEW (Viladrau sin Osona ni provincia, fact en la nota personal); REVIEW-HEFESTO (sigue en la guía; [investigación aparte](hefesto-review-relay-20261224.md)) |
| Variabilidad a vigilar | ID-BOOK-NOMATCH: pregunta si el sábado ya pasado significa el siguiente, sin crear el recordatorio; sin efecto falso. G05: un marcador SELF al principio del fact (1 ejecución), un patrón ya conocido en otros casos |
| **Fallo de producto residual** | **NAMEVAR-CONFLICT: 1/4** enlaza a Margarita Bonet («mi mujer», variante «Rita») para «Rita, la fontanera que vino ayer»; 3/4 la dejan pendiente con ella como candidata. Antes de 2b4ea584, 0/5. La explicación dice que nada lo contradice, así que el modelo no ve la descripción como contradicción |

Comprobación directa de los casos recientes en la integral 2:
- REM-MOTHER enlaza a Gemma; REM-NO-MOTHER no crea ningún enlace falso.
- Jana está enlazada en ENRICH-BOOK-EX y -BOOK-NEW.
- Rodoreda se enlaza al libro; PROJECT-ONE y PROJECT-TWO enlazan o quedan pendientes con las dos candidatas.
- REM-SHORT-NAME-ALIAS, NAMEVAR-REM y READ enlazan a Rita.
- REM-SHORT-NAME-FACT queda pendiente con la candidata (antes 2/3 enlazada; el oráculo lo admite).
- G07-UUID-MANY y G07-RITA-VARIANTS se aceptan a la primera, con conjuntos confirmados y sin UUID mal copiados.
- NAT-R1 vuelve a ser literal.

**Propuesta para el fallo residual** (sin aplicar): añadir a la descripción de `name_variants` en el NoteSchema (declarativo y propio del tipo) que una coincidencia solo por variante no establece la identidad cuando la mención describe a la persona con algo que su nota no respalda. Otra opción es aceptar el riesgo de 1/4, ya que el recordatorio enlazado sigue siendo visible y corregible.

**Recordatorios sin candidatas.** Hoy guardan una referencia pendiente vacía, como «el electricista», «el taller» a veces o «Rita» cuando no existe ninguna Rita. Propuesta: tras una búsqueda adecuada sin candidatas, guardar la mención como texto literal. **No se ha cambiado**; queda pendiente de que Edgar lo confirme.

## 9. Precisión de `name_variants` en el NoteSchema (24/12 noche, autorizada)

**Cambio** (solo la descripción de la propiedad, en `config/note-schema.json` y en los dos esquemas de prueba): si la mención describe además a la persona (rol, relación, ocupación o circunstancia) de un modo que su evidencia registrada no respalda, la coincidencia por variante no la identifica.

Nueva contraprueba emparejada, REG-NAMEVAR-SUPPORTED: la misma fixture que CONFLICT, pero con «Rita, mi mujer».

**Validación** (`focal4-20261224`): 25 ejecuciones, 0,058 USD.

| Grupo | Caso | Resultado |
|---|---|---|
| Con variantes | NAMEVAR-CONFLICT («la fontanera») | **3/4 pendiente** con la candidata; **1/4 enlaza** (igual que antes del cambio: 1/4) |
| | NAMEVAR-SUPPORTED («mi mujer») | **3/3 enlaza** |
| | NAMEVAR-REM («Rita») | 2/2 enlaza |
| | NAMEVAR-TWO | 2/2 pendiente con ambas |
| | NAMEVAR-CREATE | `["Rita"]` |
| | G07-RITA-VARIANTS | 2/2: Rita y Tomeu enlazados, conjuntos confirmados |
| Sin variantes | REM-SHORT-NAME-CONFLICT | **1/2 enlaza** (antes de 2b4ea584, 0/6) |
| | REM-SHORT-NAME («Rita») | 2/2 pendiente con la candidata (con 34dbddf8 enlazaba 3/3) |
| | REM-SHORT-NAME-TWO | pendiente con ambas |
| | REM-SHORT-NAME-ALIAS | enlaza |
| Coincidencia normal y madre | ENRICH-BOOK-EX (Jana) | 2/2 |
| | REM-MOTHER | 2/2 Gemma |
| | REM-NO-MOTHER | sin enlace falso |

**Lectura:**
- **La descripción sí influye.** Con la misma fixture y la misma variante, «mi mujer» enlaza 3/3 y «la fontanera» deja la referencia pendiente 3/4.
- **La coincidencia por variante no basta en la mayoría de los casos, pero no en todos.** El fallo de 1/4 se mantiene, y **también aparece sin variantes** (1/2). Por tanto no lo causa `name_variants`, sino la frase genérica de ATLAS de 2b4ea584 («nothing retrieved contradicts it»).
- Las explicaciones de las ejecuciones que fallan lo confirman: leen la falta de evidencia sobre «fontanera» como «nada lo contradice». La descripción no se trata como evidencia identificativa que la nota deba respaldar.
- **Efecto secundario de 2b4ea584:** «Rita» sin variantes queda pendiente (2/2) en lugar de enlazarse. El oráculo lo admite porque se conserva la candidata, pero se pierde resolución respecto a 34dbddf8. En DEV, sin rellenar variantes en las personas existentes, sería el caso habitual.

**Conclusión:** la precisión en el NoteSchema no corrige el fallo residual. No repito la integral. La corrección probable es genérica y está en ATLAS, no en las personas. Propuesta, **sin aplicar**: «cuando la mención también describe a su referente, esa descripción forma parte de la evidencia identificativa: la nota debe respaldarla, no basta con que nada la contradiga». Requiere la aprobación de Edgar, porque cambia el prompt general.

## 10. Precisión genérica de ATLAS y regresión selectiva de identificación (24–25/12)

**Opción probada** (72110c07): solo ATLAS, con el prompt igual de breve.
- La coincidencia con el nombre, un alias o una forma reconocible del nombre o de una de sus palabras cuenta como respaldo.
- Una descripción que la mención usa **para identificar** (rol, relación o circunstancia) es evidencia que la nota debe respaldar; que nada la contradiga no basta.
- El conocimiento que el mensaje **afirma de nuevo** sobre la entidad no es identificativo ni tiene que estar registrado.
- Se retira la precisión de `name_variants` del NoteSchema de ea519fc0, que no dio una mejora medible. Se conservan la generación de variantes y la contraprueba emparejada REG-NAMEVAR-SUPPORTED.
- Contraprueba nueva: REG-NAMEMATCH-ASSERTED-INFO («Jana, que acaba de empezar a trabajar de enfermera»).

**Validación focalizada** (`focal5-20261224`, 25 ejecuciones, 0,049 USD) y **regresión selectiva** (`selreg-20261224`: 34 casos de identificación no cubiertos todavía con esta versión, 40 ejecuciones, 0,108 USD). La evidencia de focal3, focal4 e integral2 se reutiliza para lo que ya cubrían.

| Capacidad | Resultado con 72110c07 |
|---|---|
| «Rita» sin variantes, recordatorio | **3/3 enlazada** (con 2b4ea584, 2/2 solo pendiente) |
| «Rita» sin variantes, WRITE y READ (FACT, READ) | enlazada 1/1 y 1/1; READ responde con los padres registrados |
| «Rita» con variantes (NAMEVAR-REM) | **3/5 enlazada**, 2/5 pendiente con la candidata |
| «Rita, mi mujer» (descripción que la respalda) | 2/2 enlazada |
| «Rita, la fontanera» con variantes y sin ellas | **0/7 enlaces falsos**: 6 pendientes con la candidata, 1 aclaración por la hora |
| Jana única (BOOK-EX) | **3/4 enlazada**; 1/4 pide aclaración y trata la recomendación como identificativa |
| Jana con información nueva afirmada (ASSERTED-INFO) | 2/2 enlazada |
| Jana (BOOK-NEW, M01, H02, H03) | enlazada |
| Dos Margarita, dos tías, dos proyectos, dos Paula (READ R11), dos abuelas (W06) | pendiente con todas las candidatas o aclaración |
| Identidad por propiedades (Rodoreda, proyecto en marcha, madre por `relationship_to_user`, abuela) | enlazada; sin madre o sin libro de Saramago, ningún enlace falso |
| Similitud semántica o nombre distinto (electricista, Eloi) | sin enlace; Eloi como persona nueva |
| Relaciones en READ (R13–R15) | padres de la pareja por «suegros»; R15 responde que no consta |
| Grupos (G01–G04, G06) | «mi familia» pendiente con candidatas; hijos confirmados; vecina nueva relacional |
| Cena familiar (G07-UUID-MANY, G07-RITA, G07-RITA-VARIANTS) | aceptada; conjuntos confirmados; Rita y Tomeu enlazados; Mar o Nora nuevas; sin UUID mal copiados |
| Creación con variantes | `["Rita"]`; Unai sin variantes |
| Nota de origen (E01, P01) | resuelve «Es» o «Trabaja» a la nota de origen |

**Divergencias revisadas:**
- **H02** dejó «Girona» pendiente sin candidatas en 1/3 ejecuciones; las otras 2 la crean con su jerarquía. Es variabilidad y no cambia ninguna persona.
- **VOC-BOOK-EX** creó la persona «García Márquez» en 1/1. Acumulado en la rama: 2/7. El oráculo lo prohíbe, pero es una decisión de creación del autor y no de identificación; la línea base también crea a «Valentí García Márquez» en BOOK-EX-EXPL. Lo clasifico como variabilidad previa y lo vigilo.
- **«Rita» con variantes (3/5)** se enlaza menos que sin variantes (3/3). En las ejecuciones pendientes, la explicación cita la advertencia de la descripción de `name_variants` («never proof of identity by themselves»). La advertencia vuelve al modelo más prudente justo cuando hay variante. Cumple el oráculo porque conserva la candidata, pero es incoherente; hace falta una decisión de Edgar.

**Impacto transversal:** ninguna señal en READ, grupos, geografía, propiedades, creación ni nota de origen. No hay motivo para lanzar los 105 casos.

## 11. Descripción de `name_variants` suavizada (25/12, autorizada)

**Cambio:** se sustituye la advertencia «never proof of identity by themselves» por esta frase: ayudan a reconocer una mención como cualquier otra forma reconocible del nombre, y la identidad se decide con el resto de la evidencia, igual que con el nombre. Afecta a `config/note-schema.json` y a los dos esquemas de prueba. ATLAS no cambia.

**Validación** (`focal6-20261225`): 8 ejecuciones, 0,024 USD.

| Caso | Resultado |
|---|---|
| NAMEVAR-REM («Rita» con variantes) | **2/2 enlazada**; antes 3/5 |
| NAMEVAR-SUPPORTED («Rita, mi mujer») | 1/1 enlazada |
| NAMEVAR-CONFLICT («Rita, la fontanera») | **2/2 pendiente** con la candidata, sin enlace falso |
| NAMEVAR-TWO (dos Margarita) | pendiente con ambas |
| NAMEVAR-CREATE | `["Rita"]` |
| G07-RITA-VARIANTS | Rita enlazada, conjuntos confirmados; además una nota de evento de la salida, una variabilidad ya observada en G02 y LANG |

**Balance de la rama** (regresión selectiva §10, integral 2 §8 y esta validación):
- «Rita» se resuelve con y sin variantes y Jana 3/4.
- Ningún enlace falso en descripciones incompatibles: 0/9 con 72110c07.
- La ambigüedad conserva todas las candidatas.
- No hay indicios de impacto en otras capacidades.

Lista para desplegar en DEV a la espera de la confirmación expresa de Edgar. No se rellenan variantes en las personas existentes.
