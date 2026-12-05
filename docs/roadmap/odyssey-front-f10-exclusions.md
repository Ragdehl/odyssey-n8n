# F10 — exclusiones y decisiones futuras

Fecha: 2026-12-05

Este registro cierra únicamente el inventario de capacidades solicitadas que no se deben activar sin contrato, servicio o decisión de producto. No programa las extensiones.

## Diferidas por contrato o evidencia ausente

- Búsqueda semántica de Notes Atlas/Apolo read-only: el caller actual usa `OpenAIRequestPlanner`; UI y re-ejecución histórica quedaron deshabilitadas hasta contar con contrato vigente.
- Continuación de respuestas a aclaraciones hacia Core: runtime expone `clarification_continuation_enabled = false`; F04 no la activó.
- Payloads raw de entrada/salida IA en el inspector: no forman parte del contrato durable actual; solo metadatos/uso/tamaños permitidos. Mantener razonamiento interno oculto y no persistir datos sin evaluar alcance.
- Tarifas fechadas y agregados exactos de coste: no hay catálogo verificable en el workspace. Sin ello, coste permanece desconocido salvo estimación que runtime ya entregue.
- Espera de cola por petición/unidad y progreso granular: no existe telemetría durable con esas marcas; no crear porcentajes/temporizadores ficticios.
- Rutas Calendar de 7/3/1 días, agenda ampliada o Journal separado: servicio actual solo month/day; capturas y referencias disponibles dentro del Day.
- Mutaciones semánticas para Task/Event ordinario o vistas/proyecciones de Calendar Tasks/Events: fuera del contrato activo, no gestionadas por Calendar.
- Enumeraciones de estado Task/Event y horarios con precisión no soportada: NoteSchema no acepta `constraints.enum`; las propiedades opcionales se conservaron con formatos admitidos y el límite está documentado en F07.
- Reconciliación/fusión automática de identidades repetidas: no se añade deduplicación por nombre; falta un contrato seguro para la identidad repetida.
- Capturas visuales offline de F03: Chrome no produjo screenshots en la ejecución sandbox anterior. Revisión visual queda para navegador real F11.

## Exclusiones explícitas de esta misión

- PROD, datos del vault personal, cambios de prompts/modelos/validadores/algoritmos para ocultar baseline, semántica por frase/idioma/tipo ordinario, nuevo supervisor/orquestador, servicios/IA/herramientas extra, recurrencias, sesiones/subtareas/reminders/proyecciones no aprobadas, y nuevas capas de gasto.
- La baseline backend no se certifica globalmente. Se preservan H10, fixture M01, parseo Nova X06 y los aceptados H03/H06/X03 sin reabrirlos.

## Decisiones que requieren una futura instrucción de producto

Aprobar por separado contratos para Atlas/Apolo en Notes, continuación de aclaraciones, modelos de tareas/eventos, recurrencias y vistas Calendar adicionales; especificar quién puede acceder al contenido de diagnóstico y cuál tarifa oficial se usa. Esta lista no implica aprobación.
