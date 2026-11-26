# Odyssey — requisitos futuros conservados después del MVP

**Archivo de continuidad histórica, NO fuente de orden operativo.** Fuente: experiencia y peticiones del usuario, comparación de Git del 1 oct al 12 nov y [auditoría pre-Router](../audits/2026-11-13-pre-router-recovery-investigation.md). El alcance del núcleo simple sigue en [MVP](../architecture/mvp-simple-phrases.md); la decisión de **23/11/2026 y orden vigente** están **solo en [ADR 0010](../decisions/0010-post-mvp-sequential-decomposition.md)**. Los módulos históricos no están certificados en la rama recuperada.

## Funciones que debemos poder recuperar

| Función | Origen conocido | Tratamiento |
|---|---|---|
| Markdown, notas, búsqueda básica, identidad, enlaces, conversación, aclaración y UI web | Presentes en `431dbf30` (`odyssey_core/`, `odyssey_web/`) | **Primero**: comprobar cómo funcionan, preservar mínimo y mejorar sin reescribir |
| Calendar: fechas, día/mes, navegación y Journal | Base recién añadida el 1 oct, `odyssey_core/calendar_queries.py`, `odyssey_web/calendar.js` | Mantener si pasa E2E sencillo; no enviar todas las frases por defecto al día |
| Tasks: crear, consultar, estados, fecha objetivo, responsable opcional, completar/reabrir | Desde `8f274c47` (4 oct), `odyssey_apps/tasks/` posterior | Recuperar **tras la PoC del descompositor**, solo instrucciones simples; ampliar ciclo de vida gradualmente |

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

**Aclaración (16/11, vigente):** Tasks está conservado en Git; se excluyó **temporalmente** del núcleo reducido. El NoteSchema actual de la rama no incluye todavía `task` y C10 no autoriza implementar Tasks mediante un test de nota. La futura recuperación se hará a través de su app y contrato propio, no mediante reglas de mensajes en Core. Calendar/Notes pueden recuperar UX independiente sin esperar al descompositor siempre que no cambie el contrato semántico.

## Descomposición futura, NO recuperación del Router antiguo

**Decisión aprobada el 23/11/2026:** [ADR 0010](../decisions/0010-post-mvp-sequential-decomposition.md). Después del gate de 10–15 pruebas inéditas, construir una PoC independiente que convierta peticiones de 2–3 hechos en peticiones **simples, autocontenidas y ordenadas**, con todos los sujetos (incluido SELF implícito), fechas y referencias desambiguados sin inventar. Ejecutar **cada petición por la entrada normal del MVP**, confirmar Git/índice y continuar con el siguiente paso. No distribuir fragmentos de planes y contextos entre Router/E3/Tasks/Events, no crear un Core multifactual, no usar un orquestador semántico nuevo. El núcleo simple no se modifica ni necesita saber que hubo descomposición.

Los mensajes mixtos con Tasks/Events llegarán **después** de comprobar que el descompositor funciona solo con notas y que las aplicaciones funcionan cada una por separado para mensajes simples. Actualmente el motor simple no ejecuta mensajes complejos.

## Reglas para reintroducir una funcionalidad

Primero un recorrido del MVP desde el navegador hasta Markdown y lectura/replay con **IA real, actor/vault sintéticos**, presupuesto controlado y pruebas negativas. Después de la PoC del descompositor, recuperar una sola nueva función de intención simple cada vez (Tasks → Events → Work Sessions), con modelo/prompt general y sin condiciones especiales por frase, tipo o usuario. Reutilizar UX, especificaciones y test oracles cuando estén probados; no importar directamente handlers y coordinadores multiacción. Evitar múltiples fuentes normativas, gates sobre 33 casos y revisiones tras cada línea. No tocar DEV/PROD ni vault privado. Conservar rama y tags antes de cualquier cambio.
