# Propuestas de pruebas adicionales — referencias indirectas

**Estado: PROPUESTAS PARA VALIDAR CON EL USUARIO. No aprobadas, no ejecutables.**

Recogidas el 16/11/2026. Son pruebas adicionales de **desarrollo** del mecanismo general de búsqueda, resolución y escritura con referencias indirectas; NO son la futura batería final ciega, que se definirá después y cuyo contenido no se dará de antemano a los implementadores. Estos ejemplos son independientes de los 17 casos originales hasta su aprobación; nunca modificarlos ni ejecutarlos como E2E aprobado por implicación.

Las dos formas de representar relaciones deben funcionar: propiedad estructurada, cuando exista en el NoteSchema y haya evidencia fiable, o fact explícito y válido de una nota, sin inventar propiedades. Evitar condicionales por nombres, sustantivos de parentesco, orden de palabras, tipos ordinarios de nota o idioma.

| ID provisional | Frase | Fixture previa propuesta | Resultado esperado propuesto | Estado |
|---|---|---|---|---|
| I01 | «Mi mujer ha ido al parque hoy con mi hijo.» | SELF = Alex; Sara (person) es su mujer, relación fiable en propiedad O fact; Leo (person) es hijo de Alex, con relación fiable en propiedad O fact; fecha simulada 14/11/2026; día ya contiene «He desayunado a las 8.» | Resolver Sara y Leo desde la identidad de SELF. Añadir en el día 14/11 un único fact del paseo *de Sara con Leo*, enlazando las notas de ambas personas y sin borrar el desayuno. **No afirmar que Alex también fue**, ni inventar el parque exacto si no se identifica; mantener «el parque» como texto si es ambiguo. No repetir el hecho en las personas. Git/reload/replay sin duplicaciones. | PROPUESTO |
| I02 | «¿Qué sabemos de la persona que tiene la bicicleta roja?» | La nota person «Mara» contiene «Mara tiene la Bicicleta roja» con un enlace válido a la nota vehicle «Bicicleta roja», O una propiedad de relación confiable si el esquema la soporta. Solo ella tiene esa bicicleta. | Encontrar a Mara por el hecho/relación inversa con la bicicleta, devolver la información real y backlinks pertinentes de su nota. No buscar por coincidencia literal de nombre ni crear notas. 0 escrituras. | PROPUESTO |
| I03 | «Añade a la nota de mi mujer que le gusta el té.» | SELF = Alex; Sara person, su esposa según propiedad O fact fiable; otra nota person sin relación; Sara tiene un fact previo | Identificar la nota Sara sin mencionar su nombre en la petición. Añadir a Sara exactamente un fact semántico «Le gusta el té» y conservar sus facts previos. No crear una nueva nota «mujer» ni escribirlo en SELF o Calendar Day. | PROPUESTO |
| I04 | «Ayer fui a pasear con la persona que tiene una bici roja.» | SELF = Alex; Mara person identificable inequívocamente como poseedora de Bicicleta roja mediante propiedad O fact fiable; reloj simulado hoy=14/11/2026; día 13/11 vacío/ausente | Resolver a Mara por el dato de la bicicleta, crear o actualizar Calendar Day 13/11 con un único fact del paseo en que participaron Alex y Mara; enlazar ambas identidades, sin crear una persona adicional ni inventar otros participantes. El vínculo con Bicicleta roja es evidencia para resolver, **no implica que la bicicleta fuese al paseo**. No escrituras parciales, Git/reload/replay coherentes. | PROPUESTO |
| I05 (negativo) | «Ayer fui a pasear con la persona que tiene una bici roja.» | Dos personas distintas cumplen de forma igualmente fiable «tiene una bici roja»; ninguna evidencia desambigua | Pedir aclaración, no elegir arbitrariamente ni crear identidades nuevas, y no escribir ningún hecho parcialmente. | PROPUESTO |

## Preguntas de aprobación para el usuario (aún sin decisiones)

- Confirmar que I01 se guarda en Calendar Day y que Alex solo se usa como contexto para resolver «mi mujer»/«mi hijo», no como participante del paseo.
- Confirmar que I02, I03 e I04 son buenos objetivos y que basta con una relación explícita en propiedad o un fact fiable, sin crear códigos especiales para esos ejemplos.
- Confirmar si I05 también debe entrar en la batería de desarrollo o reservarse para la fase avanzada de ambigüedades.
- Las palabras, nombres y relaciones exactos son ejemplos y pueden cambiarse por decisión del usuario. No programar ni ejecutar ninguna de estas pruebas antes de su aceptación.

## Invariantes

La referencia indirecta no es una autorización para buscar por cualquier asociación débil: la relación debe ser inequívoca y respaldada por metadatos o facts verificables. Cuando la evidencia falta o hay varios candidatos indistinguibles, pedir aclaración sin escribir. Un fact nuevo se escribe solo en su propietario semántico correcto, sin duplicados y sin convertir el texto de la consulta en una regla especial de código.
