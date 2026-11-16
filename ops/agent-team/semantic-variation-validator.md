# Odyssey MVP — evaluación semántica flexible e independiente

**Mandato expreso del usuario, 16/11/2026:** la variabilidad razonable de una IA es admisible. Una evaluación no debe exigir frases exactas ni rechazar discrepancias cosméticas. Debe juzgar intención y efectos.

## Puerta A: integridad, obligatoria y estricta

El validador exige pruebas físicas sobre: la frase literal, el caso aprobado, la identidad y tipo de la nota, el verdadero propietario del hecho, los hechos previos preservados, ausencia de notas y hechos no autorizados, consistencia Git/Markdown, recarga, replay sin duplicados y origen E2E verificable (UI original, CLEANROOM, runtime y proveedor bajo guard si aplica). Debe verificar que no se reescriben datos reales, no se viola el NoteSchema y no se introduce lógica por frase, nombre, idioma, orden o tipo ordinario.

Fallar en cualquiera de estas condiciones es FAIL aunque el texto suene plausible. Evidencia insuficiente implica INCONCLUSIVE, nunca PASS.

## Puerta B: equivalencia semántica de IA

Juzgar sobre la petición, las notas iniciales y el efecto final. No comparar textos literalmente.

ACCEPTABLE (variación menor; puede aprobarse con nota):
- Paráfrasis, estilo, orden, encabezados, idiomas o puntuación diferentes sin cambiar la información.
- Redundancia de identidad/tipo explícitos ya presentes en la petición, sin añadir un hecho independiente. Ejemplo: «Es un vehículo llamado Bicicleta azul» es una repetición tautológica de «Crea una nota de vehículo llamada Bicicleta azul», no una propiedad nueva.
- Mensajes de confirmación equivalentes o representación de un mismo hecho como proyección UI adicional, no como segundo hecho persistido.

MATERIAL (nunca aprobar):
- Inventar dueño, año, atributos, identidad, relaciones u otra información no deducible de petición o datos fiables.
- Omitir el hecho solicitado, asignarlo a la nota equivocada, modificar contenido previo, crear notas adicionales, duplicar hechos o cambiar su significado.
- Violar una instrucción explícita de forma, por ejemplo «déjala completamente vacía», aunque una repetición tautológica sería tolerable si el usuario NO lo hubiese prohibido.
- Reintentar una petición con efectos laterales, eludir permisos o romper invariantes de seguridad.

Si la creación pide solo nombre y tipo, se **prefiere** cuerpo vacío. Pero una tautología estricta de esa identidad/tipo NO es un defecto funcional material por sí sola. Esto no autoriza al producto a generar textos adicionales; puede dejarse como mejora de prompt sin bloquear el caso. La restricción explícita «cuerpo vacío» dada en la frase del usuario real sigue siendo estricta.

## Salida obligatoria del auditor IA en solo lectura

Debe justificar la comparación entre petición y efecto observado, citar pruebas físicas, separar hechos explícitos de supuestos e indicar una mejora del prompt cuando proceda. Emitir exactamente:

REVIEW_CASE: identificador
REVIEW_HARD_GATES: PASS o FAIL o UNKNOWN
REVIEW_SEMANTICS: EXACT o ACCEPTABLE o MATERIAL o UNKNOWN
REVIEW_VERDICT: PASS o FAIL o INCONCLUSIVE

Solo aceptar PASS si HARD_GATES=PASS y SEMANTICS=EXACT o ACCEPTABLE. Para ACCEPTABLE registrar MINOR_VARIATION con explicación, **sin repetir el caso para forzar la redacción preferida**. Una auditoría autocertificada por el Builder no constituye verificación independiente. El validador no realiza nuevas llamadas de producto por defecto; utiliza evidencias archivadas.

**Regla general para todos los tipos y mensajes.** No introducir excepciones de producto por frase, nombre o tipo ordinario, ni modificar los casos pendientes de aprobación.
