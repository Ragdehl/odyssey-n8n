# Odyssey — protocolo futuro de validación independiente (holdout)

> **Protocolo histórico, parcialmente sustituido desde 29/11/2026.** Sus instrucciones de ejecutar un gate de 10–15 casos en el siguiente mensaje antes de avanzar por etapas ya no son vigentes. La metodología actual es [ADR 0011](../decisions/0011-stage-responsibilities-and-methodology.md): los holdouts nuevos se reservan para la fase E2E final después de estabilizar e integrar las etapas autorizadas. El contenido restante se conserva como evidencia del procedimiento aprobado el 23/11; no diseñar ni ejecutar nuevos casos desde esta nota.

**Actualizado y aprobado como SIGUIENTE GATE el 23/11/2026:** se prepararán **10–15 casos inéditos en el próximo mensaje**, no en esta actualización documental. Diseño y oráculos antes de ejecutar, sin acceso previo de Codex a los casos. La autorización vigente permite **planificar y preparar la propuesta**, NO equivale a aprobar oráculos individuales ni autoriza gastar API/ejecutar hasta validarlos. Ver [ADR 0010](../decisions/0010-post-mvp-sequential-decomposition.md).

## Propósito

Los 17 casos originales fueron una **batería de desarrollo** conocida por los agentes. La nueva matriz N01–N30 se certificó físicamente el 23/11/2026 sobre HEAD `11e48f25` + diff `e442afcf`, con N31 SELF intermitente excluido y N19 espaciado registrado. Estos resultados no demuestran generalización fuera de la muestra. Por eso se acordó una **batería nueva de 10–15 casos**, inédita para Codex, con oráculos definidos antes de las pruebas.

## Orden y autoridad

1. Tomar como baseline la certificación N01–N30 de 23/11; registrar N31 SELF intermitente y N19 defecto menor sin borrarlos. **No reabrir los antiguos 17 casos como condición previa** ni atribuir a Codex la autoría/selección de los nuevos 10–15.
2. Congelar e identificar el commit SHA del código, configuración, modelo/prompts y reglas del evaluador que se probarán; conservar evidencia de la versión inicial. No acceder de antemano a futuros casos de evaluación ni usarlos para cambiar el código.
3. **Antes de ejecutar ninguna prueba nueva**, el asistente presentará al usuario propuestas de frases inéditas y resultados esperados con contexto/fixture y criterios de aceptación. El usuario validará, corregirá o rechazará expresamente cada caso. Ninguna propuesta será aprobada implícitamente.
4. Los casos definitivos deben cubrir **los mismos mecanismos generales** que los originales, con sujetos, nombres, tipos de entrada, estructuras de frase, idiomas o maneras de referirse al contexto diferentes; casos existentes/nuevos/ambiguos, tiempos relativos, relaciones, lectura/escritura, backlinks e idempotencia cuando el contrato correspondiente esté aprobado. Nunca crear reglas de producto específicas para estos nuevos ejemplos.
5. Congelar también los oráculos y el nivel de tolerancia semántica **antes** del primer envío. Aceptar redacción semánticamente equivalente sin exigir fórmulas literales. Rechazar datos inventados, hechos perdidos o duplicados y roturas reales de relaciones o seguridad.
6. Ejecutar todos los casos sobre bóvedas ficticias, independientes y versionadas, sin datos privados; E2E original UI→CLEANROOM→runtime/proveedor protegido→Markdown/Git→recarga/replay. Registrar cada efecto, trazas y evaluación independiente.
7. Conservar el **primer resultado íntegro** de cada caso con sello de la versión congelada. Si algo falla, ese fallo cuenta en la evaluación inicial: no corregir el código ni retocar el oráculo durante la primera pasada. Cualquier corrección y repetición posterior constituyen una **segunda ronda**, separada y etiquetada, para no inflar artificialmente la tasa de éxito inicial.
8. Informar por separado tasa de primera pasada, variaciones menores aceptadas, fallos semánticos, fallos de integridad, pruebas inconclusas por infraestructura/evidencia y tasa tras correcciones. Los inconclusos no cuentan como PASS ni se mezclan con fallos funcionales.

## Estado y límites del próximo gate

**En esta actualización de documentación del 23/11:** no generar frases de la batería final ni enviarlas a agentes de implementación; no escribir fixtures ni oráculos. **En el siguiente mensaje:** el asistente propone 10–15 casos verdaderamente nuevos y sus oráculos, el usuario los acepta o corrige, se congelan contra un SHA concreto y solo entonces se ejecutan. La primera pasada debe realizarse sin cambiar código o criterios, y los resultados no se retocan para simular PASS. Un fallo serio en una capacidad nueva no puede ocultarse bajo la excepción conocida de N31. Este documento especifica **solo el procedimiento**, no aporta casos concretos.
