# Odyssey — protocolo futuro de validación independiente (holdout)

**Acordado con el usuario el 16/11/2026. Estado: PLANIFICADO, NO AUTORIZADO PARA EJECUCIÓN.**

## Propósito

Los 17 casos actuales son una **batería de desarrollo**, conocida por los agentes e utilizada para depurar la implementación. Superarlos no demuestra por sí mismo generalización. Se realizará una segunda batería independiente y nueva cuando la primera etapa haya concluido y todas sus decisiones de producto estén aprobadas.

## Orden y autoridad

1. Finalizar los 17 casos de desarrollo y su contrato aprobado. Actualmente hay casos pendientes de decisión: no convertirlos automáticamente en aprobados ni interpretar esta propuesta como aprobación de nuevos comportamientos.
2. Congelar e identificar el commit SHA del código, configuración, modelo/prompts y reglas del evaluador que se probarán; conservar evidencia de la versión inicial. No acceder de antemano a futuros casos de evaluación ni usarlos para cambiar el código.
3. **Antes de ejecutar ninguna prueba nueva**, el asistente presentará al usuario propuestas de frases inéditas y resultados esperados con contexto/fixture y criterios de aceptación. El usuario validará, corregirá o rechazará expresamente cada caso. Ninguna propuesta será aprobada implícitamente.
4. Los casos definitivos deben cubrir **los mismos mecanismos generales** que los originales, con sujetos, nombres, tipos de entrada, estructuras de frase, idiomas o maneras de referirse al contexto diferentes; casos existentes/nuevos/ambiguos, tiempos relativos, relaciones, lectura/escritura, backlinks e idempotencia cuando el contrato correspondiente esté aprobado. Nunca crear reglas de producto específicas para estos nuevos ejemplos.
5. Congelar también los oráculos y el nivel de tolerancia semántica **antes** del primer envío. Usar `ops/agent-team/semantic-variation-validator.md`: redacción equivalente y tautologías pueden admitirse; inventar datos, perder o duplicar hechos, romper relaciones/revisiones/seguridad no.
6. Ejecutar todos los casos sobre bóvedas ficticias, independientes y versionadas, sin datos privados; E2E original UI→CLEANROOM→runtime/proveedor protegido→Markdown/Git→recarga/replay. Registrar cada efecto, trazas y evaluación independiente.
7. Conservar el **primer resultado íntegro** de cada caso con sello de la versión congelada. Si algo falla, ese fallo cuenta en la evaluación inicial: no corregir el código ni retocar el oráculo durante la primera pasada. Cualquier corrección y repetición posterior constituyen una **segunda ronda**, separada y etiquetada, para no inflar artificialmente la tasa de éxito inicial.
8. Informar por separado tasa de primera pasada, variaciones menores aceptadas, fallos semánticos, fallos de integridad, pruebas inconclusas por infraestructura/evidencia y tasa tras correcciones. Los inconclusos no cuentan como PASS ni se mezclan con fallos funcionales.

## Prohibiciones durante la fase actual

No inventar ni revelar anticipadamente frases de la batería final a agentes de implementación. No escribir fixtures, tests ni oráculos finales. No ejecutar la futura batería sin la aprobación expresa del usuario. Este documento describe **únicamente el proceso**.
