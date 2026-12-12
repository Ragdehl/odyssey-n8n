# Cadena Atlas C-log → Gaia V2-log → Nova V1 — resultados 28/11/2026

## Alcance y ejecución

Se usaron exclusivamente las 45 salidas principales V5-log (sin las diez repeticiones focales), verificando los once checksums de los lotes, los 45 mensajes originales y los hashes congelados de Nova y su prompt. No se llamó a la etapa Luna V5. Atlas usó el resolvedor existente con MiniLM local, exact/SELF por código y resolución contextual C con explicación, medio/512; se conservaron fixtures y se cotejaron sus fingerprints con la evidencia base. Gaia V2-log se llamó únicamente con WRITE+UNRESOLVED, con `owner=null`, sin creación física. Nova recibió solo sus inputs proyectados, sin facts/backlinks ni explicaciones de etapas anteriores; las propiedades y nombre/tipo actuales se releían por ID de fixture. No hubo escritura, ejecución de Core ni cambios de las variantes congeladas.

Los comandos se ejecutaron mediante `/home/ragdehl/.local/bin/odyssey-api env` y el guard sintético, lotes de hasta cinco llamadas y cero retries. Hubo dos fallos de adaptación locales antes de la primera llamada (desempaquetado de la lectura de recibos y uso inicial del Python sin launcher); ambos ocurrieron antes de proveedor, se corrigieron y no generaron reservas ni recibos. La primera ejecución autorizada terminó correctamente.

## Conciliación y rendimiento

| Etapa | Casos | Llamadas asentadas | Tokens entrada/salida | Latencia media (mín.–máx.) | Coste asentado |
|---|---:|---:|---:|---:|---:|
| Atlas | 45 | 50/50 | 24,059/4,229 | 2.895s (2.152–5.587s) | USD 0.010905 |
| Gaia | 45 | 11/11 | 6,040/1,004 | 2.418s (1.954–3.363s) | USD 0.002659 |
| Nova | 45 | 45/45 | 86,043/9,615 | 3.952s (2.556–6.556s) | USD 0.031422 |

El ledger oficial encontró y liquidó **106/106** response IDs de esta cadena; gasto conciliado **USD 0.044986**. No se atribuye gasto a tokens estimados: la cifra procede de los recibos asentados del guard.

## Lectura global

Atlas completó **45/45** casos sin errores y produjo 50 llamadas contextuales. Gaia registró los 45 gates: **11 decisiones validadas** y 34 omitidas. Sus propuestas fueron: vehicle para N01 y N20; person para N02 y N04; place para N03, N21 y H05; document para N05 y H10; no_independent_note para N27 y H14. Nova generó recibo en **45/45** casos: **44 lowerings válidos** y un `shape_or_parser_error` (N15). Ninguna acción fue ejecutable; son propuestas del laboratorio, no efectos de Odyssey.

### Observaciones semánticas frente a las adjudicaciones del protocolo

- **Calendario:** N11, N28, N29, N30 y H03 son hechos cotidianos con SELF y fecha de ocurrencia. Nova los dirigió a notas ordinarias (Acuerdo Lirio, bicicleta, SELF, Acuerdo Lirio y Atlas Celeste, respectivamente); el campo estructurado `occurrence_date` quedó nulo y, en algunos casos, la fecha solo aparece en el texto del fact. Esto no satisface el destino Calendar solicitado. La regla no se extendió a fechas de atributos documentales (N24/H11) ni al año de inicio de Nébula (N12).
- **Propuestas de Gaia no utilizadas consistentemente:** N03 propuso Biblioteca Oeste, N21 propuso Albi y H05 propuso Lugo, pero Nova dejó esos lugares sin binding enlazable en el fact; H05 actualizó `ciudad=Lugo` como texto. En N02 y N04 Gaia propuso Noa/person y Hugo/person, pero Nova pidió aclaración en lugar de usar la propuesta. N01, N05, N20 y H10 sí conservaron la propuesta Gaia en el destino o en las referencias de Nova; son bindings propuestos, aún sin ID físico.
- **Ambigüedad y no creación:** H15 pide aclaración para el coche ambiguo, como adjudicado. N27 no crea nota para la tapa. H14 conserva la afirmación citada y no convierte “la versión final” en identidad independiente, de acuerdo con la decisión Gaia de este replay.
- **N15:** el raw JSON contiene una acción `record` y a la vez una aclaración por Inés ambigua. El lowering rechazó el token a una referencia ambigua (`only supplied existing or proposed bindings can be linked`); no produjo acción ejecutable. Es una incompatibilidad de forma/contrato, aunque el texto sí pide aclaración.
- **Propiedades y hechos aditivos:** el lowering propuso cambios tipados para N23 prioridad=2, N24 fecha_firma=2024-06-12, N25 plazas=5, H02 paginas=144, H04 paginas=212, H05 ciudad=Lugo, H06 fase=pruebas, H11 fecha_firma=2025-01-11 y H12 codigo_postal=03100. N13 produjo un fact aditivo de corrección; no se sustituyó ni eliminó el hecho anterior. Estas propuestas no se ejecutaron.
- **Límite de integración:** lecturas y escrituras siguen con `executable=false`; no se probaron persistencia, backlinks, reload ni replay. La presentación `answer` de READ no produjo una respuesta real porque Core no se ejecutó.

## Resultados por caso

La tabla muestra estados y propuestas observados; los templates conservan los marcadores `{{ref:n}}`. “Atlas” registra identidades/candidatos; “Gaia” distingue llamada y gate; Nova refleja el lowering no ejecutable.

| Caso | Atlas C-log sobre V5 | Gaia V2-log sobre V5 | Nova V1 |
|---|---|---|---|
| N01 | r0 Inés: RESOLVED→ines; r1 el patinete amarillo: UNRESOLVED | r1 create el patinete amarillo:vehicle | WRITE target=Inés (resolved); fact {{ref:0}} utiliza {{ref:1}}. |
| N02 | r0 Noa: UNRESOLVED; r1 el proyecto Nébula: RESOLVED→nebula | r0 create Noa:person | CLARIFY: ¿Qué persona identificada como «Noa» participa en el proyecto Nébula? |
| N03 | r0 El Cuaderno Ámbar: RESOLVED→cuaderno-ambar; r1 la Biblioteca Oeste: UNRESOLVED | r1 create la Biblioteca Oeste:place | WRITE target=Cuaderno Ámbar (resolved); fact El Cuaderno Ámbar está en la Biblioteca Oeste. |
| N04 | r0 El Acuerdo Lirio: RESOLVED→acuerdo-lirio; r1 Hugo: UNRESOLVED | r1 create Hugo:person | CLARIFY: ¿Quién es Hugo? Necesito resolver su identidad para registrar que firmó el Acuerdo Lirio. |
| N05 | r0 Nadia: RESOLVED→nadia; r1 el informe Bruma: UNRESOLVED; r2 el proyecto Nébula: RESOLVED→nebula | r1 create Bruma:document | WRITE target=Bruma (proposed); fact {{ref:0}} presentó el informe Bruma para {{ref:1}}. |
| N06 | r0 Iris: RESOLVED→iris; r1 el patinete amarillo: RESOLVED→patinete-amarillo | skip (gate cerrado) | WRITE target=Iris (resolved); fact {{ref:0}} utiliza el {{ref:1}}. |
| N07 | r0 el patinete amarillo: RESOLVED→patinete-amarillo; r1 Iris: RESOLVED→iris | skip (gate cerrado) | WRITE target=patinete amarillo (resolved); fact El patinete amarillo lo utiliza {{ref:0}}. |
| N08 | r0 la autora de Cuaderno Ámbar: RESOLVED→nadia; r1 Cuaderno Ámbar: RESOLVED→cuaderno-ambar; r2 Nébula: RESOLVED→nebula | skip (gate cerrado) | WRITE target=Nadia (resolved); fact La autora de {{ref:0}}, {{ref:1}}, dirige {{ref:2}}. |
| N09 | r0 la persona que utiliza el patinete amarillo: RESOLVED→iris; r1 el patinete amarillo: RESOLVED→patinete-amarillo; r2 Nébula: RESOLVED→nebula | skip (gate cerrado) | WRITE target=Iris (resolved); fact {{ref:0}} trabaja en {{ref:1}}. |
| N10 | r0 El patinete amarillo: RESOLVED→patinete-amarillo; r1 mío: RESOLVED→alex-test | skip (gate cerrado) | WRITE target=patinete amarillo (resolved); fact El patinete amarillo es de {{ref:0}}. |
| N11 | r0 yo: RESOLVED→alex-test; r1 Acuerdo Lirio: RESOLVED→acuerdo-lirio; r2 Inés: RESOLVED→ines; r3 Estación Azul: RESOLVED→estacion-azul | skip (gate cerrado) | WRITE target=Acuerdo Lirio (resolved); fact El 13 de noviembre de 2026, {{ref:0}} entregó {{ref:1}} a {{ref:2}} en {{ref:3}}. |
| N12 | r0 Nébula: RESOLVED→nebula | skip (gate cerrado) | WRITE target=Nébula (resolved); fact Nébula comenzó en 2023. |
| N13 | r0 Acuerdo Lirio: RESOLVED→acuerdo-lirio; r1 Biblioteca Oeste: RESOLVED→biblioteca-oeste; r2 Taller Sur: RESOLVED→taller-sur | skip (gate cerrado) | WRITE target=Acuerdo Lirio (resolved); fact La ubicación correcta del Acuerdo Lirio es {{ref:0}}; {{ref:1}} es incorrecta. |
| N14 | r0 Iris: RESOLVED→iris; r1 el patinete amarillo: RESOLVED→patinete-amarillo | skip (gate cerrado) | WRITE target=Iris (resolved); fact Iris es la usuaria del {{ref:0}}. |
| N15 | r0 Inés: AMBIGUOUS [ines-a,ines-b]; r1 el Acuerdo Lirio: RESOLVED→acuerdo-lirio | skip (gate cerrado) | shape/parser error: ValueError: only supplied existing or proposed bindings can be linked; raw conservado |
| N16 | r0 El informe Bruma: RESOLVED→informe-bruma; r1 Prisma: AMBIGUOUS [prisma-place,prisma-project] | skip (gate cerrado) | WRITE target=informe Bruma (resolved); fact {{ref:0}} está en Prisma. |
| N17 | r0 el patinete amarillo: RESOLVED→patinete-amarillo | skip (gate cerrado) | READ one/answer: ¿Quién utiliza el patinete amarillo? |
| N18 | r0 Le Carnet ambre: RESOLVED→cuaderno-ambar; r1 la Bibliothèque Ouest: RESOLVED→biblioteca-oeste | skip (gate cerrado) | WRITE target=Cuaderno Ámbar (resolved); fact Le Carnet ambre est conservé à la {{ref:0}}. |
| N19 | r0 Inés: RESOLVED→ines; r1 Nébula: RESOLVED→nebula | skip (gate cerrado) | WRITE target=Inés (resolved); fact {{ref:0}} ya no trabaja en {{ref:1}}. |
| N20 | r0 la bicicleta Cometa: UNRESOLVED | r0 create Cometa:vehicle | WRITE target=Cometa (proposed); fact La bicicleta {{ref:0}} es azul. |
| N21 | r0 la persona que vive en Albi: RESOLVED→ines; r1 Albi: UNRESOLVED; r2 Nébula: RESOLVED→nebula | r1 create Albi:place | WRITE target=Inés (resolved); fact {{ref:0}} vive en Albi y trabaja en {{ref:1}}. |
| N22 | r0 El libro de 325 páginas: RESOLVED→cuaderno-ambar; r1 Biblioteca Oeste: RESOLVED→biblioteca-oeste | skip (gate cerrado) | WRITE target=Cuaderno Ámbar (resolved); fact El libro de 325 páginas está en {{ref:0}}. |
| N23 | r0 El proyecto en fase piloto: RESOLVED→nebula | skip (gate cerrado) | WRITE target=Nébula (resolved); props prioridad=2 |
| N24 | r0 El Acuerdo Lirio: RESOLVED→acuerdo-lirio | skip (gate cerrado) | WRITE target=Acuerdo Lirio (resolved); props fecha_firma=2024-06-12; fact El {{ref:0}} se firmó el 12 de junio de 2024. |
| N25 | r0 Aurora: RESOLVED→coche-aurora | skip (gate cerrado) | WRITE target=coche Aurora (resolved); props plazas=5 |
| N26 | r0 el libro en francés con 325 páginas: RESOLVED→cuaderno-ambar | skip (gate cerrado) | READ one/answer: libro en francés con 325 páginas |
| N27 | r0 El Cuaderno Ámbar: RESOLVED→cuaderno-ambar; r1 la tapa: UNRESOLVED | r1 no_independent_note | WRITE target=Cuaderno Ámbar (resolved); fact El {{ref:0}} tiene la tapa naranja. |
| N28 | r0 yo: RESOLVED→alex-test; r1 la bicicleta Cometa: RESOLVED→bicicleta-cometa | skip (gate cerrado) | WRITE target=bicicleta Cometa (resolved); fact Ayer {{ref:0}} la {{ref:1}}. |
| N29 | r0 yo: RESOLVED→alex-test; r1 el Cuaderno Ámbar: RESOLVED→cuaderno-ambar; r2 Biblioteca Oeste: RESOLVED→biblioteca-oeste | skip (gate cerrado) | WRITE target=Alex Test (self); fact El 12 de noviembre de 2026, dejé el {{ref:0}} en {{ref:1}}. |
| N30 | r0 yo: RESOLVED→alex-test; r1 el Acuerdo Lirio: RESOLVED→acuerdo-lirio; r2 Inés: RESOLVED→ines | skip (gate cerrado) | WRITE target=Acuerdo Lirio (resolved); fact {{ref:0}} recibió el {{ref:1}} de {{ref:2}} el 2026-11-11. |
| H01 | r0 Leire Solís: RESOLVED→leire-solis; r1 Mauro Vidal: RESOLVED→mauro-vidal; r2 el libro Faro de Papel: RESOLVED→faro-de-papel | skip (gate cerrado) | WRITE target=Leire Solís (resolved); fact A {{ref:0}} le devolvió el libro {{ref:1}} a {{ref:2}}. |
| H02 | r0 el libro de ISBN 9780000000002: RESOLVED→atlas-escarlata | skip (gate cerrado) | WRITE target=Atlas Escarlata (resolved); props paginas=144 |
| H03 | r0 llevamos: RESOLVED→alex-test; r1 El Atlas Celeste: RESOLVED→el-atlas-celeste; r2 Archivo Sur: RESOLVED→archivo-sur | skip (gate cerrado) | WRITE target=El Atlas Celeste (resolved); fact El 2026-11-09, {{ref:0}} y otras personas llevaron {{ref:1}} al {{ref:2}}. |
| H04 | r0 Le Carnet d'hiver: RESOLVED→recetario-de-invierno | skip (gate cerrado) | WRITE target=Recetario de Invierno (resolved); props paginas=212 |
| H05 | r0 quien maquetó el Informe Coral: RESOLVED→olga-serrano; r1 el Informe Coral: RESOLVED→informe-coral; r2 Lugo: UNRESOLVED | r2 create Lugo:place | WRITE target=Olga Serrano (resolved); props ciudad=Lugo; fact {{ref:0}} vive ahora en Lugo. |
| H06 | r0 El Proyecto Trébol: RESOLVED→proyecto-trebol | skip (gate cerrado) | WRITE target=Proyecto Trébol (resolved); props fase=pruebas |
| H07 | r0 el Teatro Nube: RESOLVED→teatro-nube | skip (gate cerrado) | READ collection/answer: notas en las que aparece mencionado el Teatro Nube |
| H08 | r0 El Expediente Coral: RESOLVED→expediente-coral; r1 Eva: RESOLVED→eva | skip (gate cerrado) | WRITE target=Expediente Coral (resolved); fact El Expediente Coral ya no está bajo la custodia de Eva ({{ref:0}}; {{ref:1}}). |
| H09 | r0 el documento que está en borrador: AMBIGUOUS [memoria-bronce,memoria-jade] | skip (gate cerrado) | CLARIFY: ¿A qué documento en borrador te refieres? |
| H10 | r0 Bizcocho de mandarina: UNRESOLVED | r0 create Bizcocho de mandarina:document | WRITE target=Bizcocho de mandarina (proposed); fact Crea una nota de receta llamada Bizcocho de mandarina. |
| H11 | r0 el Acta Cedro: RESOLVED→acta-cedro | skip (gate cerrado) | WRITE target=Acta Cedro (resolved); props fecha_firma=2025-01-11; fact El {{ref:0}} se firmó el 11 de enero de 2025. |
| H12 | r0 Museo Arce: RESOLVED→museo-arce | skip (gate cerrado) | WRITE target=Museo Arce (resolved); props codigo_postal=03100; fact El código postal de {{ref:0}} es 03100. |
| H13 | r0 the green vehicle: AMBIGUOUS [van-moss,van-willow] | skip (gate cerrado) | READ collection/answer: Which green vehicle has room for six passengers? |
| H14 | r0 Manual Búho: RESOLVED→manual-buho; r1 la versión final: UNRESOLVED | r1 no_independent_note | WRITE target=Manual Búho (resolved); fact La versión final se entregará en papel. |
| H15 | r0 Alba: RESOLVED→alba; r1 el coche de Alba: AMBIGUOUS [coche-nispero,coche-tomillo] | skip (gate cerrado) | CLARIFY: ¿Puedes identificar de forma inequívoca el coche de Alba al que te refieres? |

## Evidencia y límites

La revisión independiente read-only de Generality no encontró routing por frase, nombre, idioma, orden ni tipo ordinario en el arnés. Ese dictamen cubre el mecanismo experimental, no certifica las decisiones semánticas de Nova.

Los recibos completos por caso, incluyendo inputs efectivos, candidatos/evidencia, raw JSON antes del lowering, explicaciones diagnósticas, hashes, response IDs, usage y tiempos, están en los JSONL `atlas-*.jsonl`, `gaia-*.jsonl` y `nova-*.jsonl` de este directorio. La fase Nova guarda también prompt y schema efectivos. Después de completar las llamadas, el harness reconstruyó offline los payloads Atlas con el builder C-log congelado, verificó coincidencia byte a byte de system/input y añadió model/effort/límite/schema/payload hashes a los recibos; no hizo llamadas adicionales. No se alteraron los outputs V5, los prompts/parser Nova, Core ni las fixtures originales.

La lectura funcional de este informe compara propuestas con las adjudicaciones del protocolo; no es certificación E2E ni aceptación de la capacidad. Los fallos de destino Calendar, el uso incompleto de bindings propuestos y N15 son resultados del experimento que deben conservarse tal cual; no se ajustó el modelo, parser u oráculo a mitad de batería.
