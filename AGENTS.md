# Odyssey — reglas activas de recuperación MVP (13 noviembre 2026)

**Solo dos autoridades:** este archivo para proceso/seguridad y [MVP frases simples](docs/architecture/mvp-simple-phrases.md) para alcance/aceptación. En caso de conflicto manda la última decisión explícita del usuario. El resto de arquitectura, tutoriales, benchmarks y skills anteriores son **evidencia histórica**, no mandatos de desarrollo. Antes de añadir una regla comprobar contradicciones.

## Punto de partida y dirección

- Rama `recovery/pre-router-mvp-20261113`, iniciada exactamente en el código pre-Router del **1 de octubre de 2026**, commit `431dbf3050e8ef54bc5467ce4311ec1b53bf6095`. **No asumir que era perfecto:** recuperar primero lo que de verdad funciona. Versiones y funciones posteriores preservadas en la rama `cleanroom/odyssey-20261113` y [backlog de funciones futuras](docs/roadmap/2026-11-13-deferred-functionality.md).
- Evaluar el camino ORIGINAL `odyssey_web` → n8n → `odyssey_runtime` → `odyssey_core` → Markdown, sin crear otro host, planner, workflow o framework antes de demostrar la necesidad. Reutilizar partes originales que funcionen; quitar complejidad después de proteger el comportamiento útil.
- **Un mensaje autosuficiente, una intención, 0/1 efecto persistente**. Saludos/consultas pueden no escribir. Sin relaciones implícitas entre mensajes, pronombres de turnos anteriores, dependencia, ejecución parcial ni división de mensajes.
- Un único responsable semántico basado en IA para interpretar la petición sencilla. Las validaciones deterministas protegen identidad, permisos, forma, procedencia, atomicidad y replay; no deben reinterpretar la intención. **Nunca código específico por frase, idioma, palabra, ejemplo, orden o tipo NoteSchema.**
- Un mensaje compuesto debe aclararse/rechazarse **sin escribir ninguna parte**; decidirlo semánticamente y no con regex/listas de palabras.
- El Router complejo es una funcionalidad **muy posterior**. En el futuro convertirá peticiones complejas en mensajes simples, explícitos y autosuficientes que pasan por la MISMA entrada del MVP. No desarrollar Router ahora ni restaurar el anterior.

## Método de trabajo

- Primero prueba observable de la versión original; luego un arreglo mínimo por fallo concreto, con regresión. No reescritura masiva, cherry-pick total, 33 casos como puerta, auditorías por microcambio ni infraestructura futura.
- Un solo agente escritor por rama; revisores de solo lectura a nivel de hito, no en cada línea. Informar siempre de evidencia y fallos reales, no suponer E2E por haber pasado tests offline.
- Conservar `odyssey_web/`, `config/note-schema.json`, Markdown canónico, UI y rutas de consulta mientras sean útiles. Las skills previas se conservan en Git/historial, pero no están activas para esta recuperación.
- **Seguridad:** pruebas únicamente en entornos/vault/actores sintéticos; no cambiar ni leer DEV, PROD o vault personal. Actor, vault, autorización y sourceHash no se asignan por texto generado por IA. Escribir y confirmar de manera duradera antes de responder; replay mismo ID sin efectos duplicados. No mostrar, copiar ni versionar claves/tokens; usar exclusivamente mecanismos seguros ya existentes.
- **Gasto:** no cambiar el límite incremental autorizado de +USD 2 y no olvidar las reservas inciertas del ledger local. Preflight, reserva atómica y límites antes de cada llamada facturable. Ningún test real con coste hasta confirmar entorno y presupuesto.
- Para llamar MVP funcional, exigir navegador/interfaz original → n8n aislado → proveedor IA real → escritura/lectura física → recarga → replay; casos sin escritura y errores seguros. Conservar pruebas offline y añadir un caso de regresión real pequeño antes de refactorizar.
- No mutar despliegues/servicios ni usar credenciales antiguas de DEV/PROD. No borrar ramas, etiquetas o versiones archivadas.

**Estado al arrancar esta rama:** 58/58 tests UI, 59/59 tests núcleo (y 45 subtests), 108/108 tests workflow/runtime aprobados SIN llamadas al proveedor, sobre el checkout original del 1 de octubre. **E2E con IA real desde la UI: aún no probado.**
