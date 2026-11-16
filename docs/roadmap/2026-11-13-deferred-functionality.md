# Odyssey — requisitos futuros conservados después del MVP

**Archivo de continuidad, NO autoridad ni orden de implementación.** Fuente: experiencia y peticiones del usuario, comparación de Git del 1 oct al 12 nov y [auditoría pre-Router](../audits/2026-11-13-pre-router-recovery-investigation.md). El MVP vigente en [su definición activa](../architecture/mvp-simple-phrases.md) no cambia.

## Funciones que debemos poder recuperar

| Función | Origen conocido | Tratamiento |
|---|---|---|
| Markdown, notas, búsqueda básica, identidad, enlaces, conversación, aclaración y UI web | Presentes en `431dbf30` (`odyssey_core/`, `odyssey_web/`) | **Primero**: comprobar cómo funcionan, preservar mínimo y mejorar sin reescribir |
| Calendar: fechas, día/mes, navegación y Journal | Base recién añadida el 1 oct, `odyssey_core/calendar_queries.py`, `odyssey_web/calendar.js` | Mantener si pasa E2E sencillo; no enviar todas las frases por defecto al día |
| Tasks: crear, consultar, estados, fecha objetivo, responsable opcional, completar/reabrir | Desde `8f274c47` (4 oct), `odyssey_apps/tasks/` posterior | Tras MVP: una tarea simple por petición; ampliar ciclo de vida gradualmente |
**Aclaración de alcance (16/11/2026):** Tasks es una función previamente desarrollada y conservada en Git, no una capacidad eliminada ni una prohibición de que Odyssey tenga un tipo task. Se excluyó **temporalmente** de la rama reducida de pruebas de notas y Calendar durante la recuperación pre-Router. El NoteSchema de esta rama no incluye actualmente task. Reintroducir Tasks mediante su propia aplicación y contrato de pruebas antes de declarar Odyssey completo; C10 sigue pendiente de reformulación y no constituye autorización para improvisar Tasks dentro de un test de proyecto.

| Work Sessions asociadas a Tasks | `4b79c96a` (5 oct), `odyssey_apps/tasks/work_sessions.py` | Recuperar tras Tasks, incluyendo start/stop, duración y registro en tarea |
| Actividades de Work Sessions | `f0322cad` (5 oct) | Recuperar tras sesiones básicas; conservar historial/edición |
| Subtareas padre-hijo, UI de subtareas | `753e5654` (5 oct) | Conservar especificación y pruebas; implementarlas más tarde |
| Notes agrupadas por tipo, filtros, backlinks, edición y propiedades | `84723001` (6 oct) y mejoras posteriores, frontend preservado en Git | Importar mejoras de UI solo tras comprobar lectura/escritura básica |
| Calendar: agenda, previews y vistas mensual/7/3/1 días | commits UI 6 oct: `00fcdb78`, `cc1a0ae5`, posteriores | Reintroducir como UI sin cambiar intérprete |
| Events: creación, consultas, fecha, calendario y recurrencia | `odyssey_apps/events/` (oct-nov) | Un evento simple más adelante; recurrencia/relaciones mucho después |
| Cambios de tipos y propiedades de NoteSchema por usuario | `db5832c9` (24 oct), `38445ebc` (25 oct) | Muy posterior: propuesta, confirmación, migración segura |
| Referencias complejas, N:M, sujetos ambiguos, anotaciones y contexto compartido | E2/E3/Router histórico (oct-nov) | Conservar pruebas/casos como conocimiento, **no copiar motor viejo** |
| UI: búsqueda global, journal, progreso/donut, filtros, responsables, enlaces de calendario | Parte anterior/posterior; evolución en `odyssey_web/` histórica | Recolectar UX visible; comprobar SHA antes de afirmar implementación |
| Automatización/autonomía, notificaciones ntfy claras de inicio/fin/bloqueo | Operativa noviembre, `~/.local/bin/odyssey-codex-ntfy.py` | Futuro operacional, sin acoplar al motor semántico de MVP |

Una referencia SHA **no equivale a una prueba real** de esa función; esta lista conserva objetivos, no marca tareas como completas ni ordena implementarlas.

## El Router futuro, una vez el MVP sea estable

Un Router *nuevo y externo* al MVP recibirá el mensaje entero y el contexto autorizado, determinará intención, sujeto, fecha, relaciones y ambigüedades; cuando sea seguro, producirá mensajes autónomos completos para enviar a **la misma entrada del MVP**. Un texto complejo que diga «Ayer vi a Ana y mañana tengo que llamarla» deberá convertirse, en su momento, en dos solicitudes explícitas («Ayer vi a Ana» / «Mañana tengo que llamar a Ana») con procedencia/orden preservados. **Hoy el MVP rechaza ese mensaje sin escribir nada**. El Router no se implementa ni prediseña en el primer MVP; no se rehabilita el Router anterior.

## Reglas para reintroducir una funcionalidad

Primero un recorrido del MVP desde el navegador hasta Markdown y lectura/replay con **IA real, actor/vault sintéticos**, presupuesto controlado y pruebas negativas. Después una sola nueva función de intención simple, con modelo/prompt general, sin condiciones especiales por frase, tipo o usuario. Reutilizar UX, especificaciones y test oracles cuando estén probados; no importar directamente handlers y coordinadores multiacción. Evitar múltiples fuentes normativas, gates sobre 33 casos y revisiones tras cada línea. No tocar DEV/PROD ni vault privado. Conservar rama y tags antes de cualquier cambio.
