---
name: odyssey-domain-contract
description: Use for every Odyssey code change, test design, E2E execution, regression review, and progress report. Read the live NoteSchema before classifying notes, count atomic facts before classifying messages, verify physical state and explain results with exact user phrases and preexisting notes.
---

# Contrato funcional de Odyssey

Esta skill es **obligatoria** al trabajar en Odyssey: implementar, depurar, revisar cambios, preparar fixtures, ejecutar/valorar pruebas y resumir avances al usuario. No es una nueva arquitectura ni autoriza cambiar tipos, despliegues o presupuesto.

## Antes de cada tarea

1. Leer `AGENTS.md` y `docs/architecture/mvp-simple-phrases.md` para alcance del MVP y permisos actuales.
2. Leer `config/note-schema.json` y, para dudas de clasificación, `odyssey_core/schema_types.py` / `odyssey_core/planner_capabilities.py`. El JSON **actual**, no la lista de esta skill, es la fuente de verdad de tipos, propiedades, responsabilidades y metadatos. No cambiar el esquema solo para hacer pasar un test.
3. Leer [notes.md](references/notes.md) para creación, existencia, modificación, identidad, calendario y persistencia.
4. Leer [messages.md](references/messages.md) para contar facts, intención y semántica de los resultados.
5. Antes de cualquier test o comunicación de resultados, leer [testing-and-reporting.md](references/testing-and-reporting.md) y consultar el registro más reciente de E2E (no sustituir hechos reales por tests offline).

## Decisiones que no pueden olvidarse

- **Una nota solo existe legítimamente si tiene un tipo canónico apropiado según el NoteSchema.** Buscar nota/identidad existente y confirmar tipo antes de UPDATE o READ; para CREATE exigir clasificación segura, identidad nueva, permisos y todos los metadatos necesarios. `concept` NO es un tipo comodín y `calendar_day` está gestionado por Calendario. Si no existe tipo justificable, **no escribir** puede ser correcto; la respuesta al usuario también debe ser adecuada.
- **MVP de NOTAS = buscar, crear y actualizar con 0/1 fact nuevo.** Una consulta no escribe; una escritura añade un solo fact a una nota existente o crea nota de tipo justificado por NoteSchema. Error/no-op para Hola es aceptable porque conversación social no es parte del MVP; multi-fact fuera de alcance y sin pruebas ahora.
- **Separar contenido de nota, identidad, fecha del hecho, timestamp de creación, enlaces derivados y actor.** La UI Calendar puede proyectar hechos de otras notas; no asumir que hay o debe haber un segundo fact en el fichero `calendar_day`.
- **Nunca confundir resultado esperado con «se creó un Markdown».** Aceptación requiere precondiciones reales, respuesta semántica, ausencia de efectos no pedidos, trazabilidad y recarga; registrar también fallos de presentación y de infraestructura por separado.
- **Un test E2E real exige** UI original → n8n CLEANROOM → runtime → IA real (cuando proceda) → Markdown/Git → recarga del chat y Notes/Calendar → replay cuando sea una operación mutante. No inferir PASS a partir de HTTP 200, tests unitarios, mocks, fixtures creadas manualmente ni un mensaje del planificador.
- **No escribir ramas de código por expresión, nota de ejemplo, idioma, orden o tipo.** Resolver causas generales, con una sola rama escritora y revisor independiente solo después de un hito E2E auténtico.
- **Los informes al usuario son obligatoriamente concretos:** frases literales enviadas, notas preexistentes y tipos, facts contados, resultado esperado, respuesta visible, efectos físicos, veredicto, error/fase y causa observada o hipótesis marcada explícitamente. No reemplazarlos por número de commits o tests.

## En qué orden trabajar

Primero buscar notas existentes/ausentes y leer facts; después actualizar un fact en nota existente, luego crear nota nueva de tipo NoteSchema justificado o no crear si no encaja, y comprobar replay y variantes de idioma/autoridad. No probar saludos ni mensajes multifactuales ni resumen abierto como requisitos de esta etapa. Consultar el contrato revisable docs/testing/odyssey-note-contract-review.md antes de fijar expectativas y no imponer hipótesis sin validar.

No detener el trabajo autónomo tras un caso o informe. Continuar con el siguiente caso viable o con la corrección mínima que desbloquee la próxima prueba. Respetar límites reales de permisos, presupuesto y seguridad; no declarar bloqueo sin verificar su causa material.
