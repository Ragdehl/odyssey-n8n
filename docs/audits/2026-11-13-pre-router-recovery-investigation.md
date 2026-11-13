# Odyssey — investigación de recuperación anterior al Router

**Informe de continuidad, 13 noviembre 2026.** Realizado con un Codex de solo lectura sobre Git y contrastado con comprobaciones independientes. No es una instrucción activa: mandan AGENTS.md y docs/architecture/mvp-simple-phrases.md. **No se ha cambiado de checkout, desplegado nada ni probado aún el snapshot antiguo.**

## 1. Hallazgo principal: la versión que recordabas

- **Último código funcional señalado el 2 de octubre:** commit completo `431dbf3050e8ef54bc5467ce4311ec1b53bf6095`, fechado **jueves 1 de octubre de 2026, 23:47 CEST**, «fix calendar journal ownership and day navigation».
- **Viernes 2 de octubre:** comienza la idea del Router. Primer diseño registrado: `6480f351` («docs: design application router boundary»); contrato inicial: `28ba9c59` («feat: add application router contract»). Se corrobora la cronología del usuario, que había identificado expresamente `431dbf30` como última versión funcional con la impresión de que «funcionaba bien».
- El snapshot del 1 oct **incluye** `odyssey_core/`, `odyssey_runtime/`, `workflows/`, `odyssey_web/`, `config/note-schema.json`, `odyssey_core/note_queries.py`, calendario/navegación y tests. No es un MVP pequeño: arrastra planificación, aclaraciones, filtros, referencias e instrucciones históricas de muchos flujos.
- **Hito de evidencia alternativa:** `732ade88`, 11 septiembre, documentó un E2E protegido con navegador, escritura y lectura en entorno desechable y aclaraciones. Documento de aquel snapshot: `docs/architecture/phase-20-3-protected-deployment.md`. Esto prueba un recorrido de entonces, **no** automáticamente que el commit de octubre superase nuestro criterio MVP actual.
- **NO HAY todavía verificación E2E nueva del 1 oct.** La experiencia previa del usuario es evidencia de utilidad, no sustituto de repetir una prueba controlada.

## 2. Qué creó complejidad después

Revisar `git log 431dbf30..archive/pre-clean-engine-rebuild-20261112` y los SHAs siguientes; son pruebas de existencia histórica, no garantías de funcionamiento.

| Capacidad | Git / directorio | Diagnóstico |
|---|---|---|
| Tasks | `8f274c47` (4 oct), `odyssey_apps/tasks/` | Nueva app; no necesaria para primera frase cotidiana |
| Work Sessions | `4b79c96a` (5 oct), `odyssey_apps/tasks/work_sessions.py` | Guardar especificación y UX; requiere Tasks |
| Registro de actividad de Work Sessions | `f0322cad` (5 oct) | Posponer |
| Subtareas y UX | `753e5654` (5 oct) | Posponer; no perder parent-child |
| Agrupación de Notes por tipo | `84723001` (6 oct) | Rescatable como UX independiente |
| Calendar UX enriquecida | `00fcdb78`, `cc1a0ae5` (6 oct) | Rescatar después de confirmar Calendar básico |
| Filtros/planner Notes adicionales | `b463ddd9`, `b06d25c3` (7 oct) | Búsqueda simple primero, no copiar filtros semánticos del Router |
| Evolución de NoteSchema por usuario | `db5832c9` (24 oct), `38445ebc` (25 oct) | Muy posterior, con aprobación y migraciones |
| E2/E3 y Router sofisticado | commits oct-nov, archivados en Git | No importar al MVP |
| Nuevas pruebas/proyecciones Markdown | `cleanroom/`, `odyssey_clean_engine/` de 13 nov | Fuente de ideas/hardening, nunca copia masiva |

Ver [inventario funcional detallado](../roadmap/2026-11-13-deferred-functionality.md).

## 3. Reglas históricas contradicen el MVP actual

`git show 431dbf30:AGENTS.md` permitía **varias acciones en un mensaje** y enunciaba múltiples flujos y gates. Las skills antiguas de arquitectura/verificación en `.codex/skills/` también se diseñaron para fases grandes. **La primera modificación de una rama de recuperación debe limitar estas reglas** a las dos autoridades actuales: `AGENTS.md` breve y `docs/architecture/mvp-simple-phrases.md`. Desactivar las órdenes de 33 casos y multiacción; preservar los archivos antiguos como prueba histórica, nunca copiar sus instrucciones a ciegas.

## 4. Estrategia reversible sugerida

1. Existe ya, **sin hacer checkout**, la rama `recovery/pre-router-mvp-20261113` apuntando exactamente a `431dbf30`, y el tag `checkpoint/last-functional-pre-router-20261001`. El trabajo cleanroom del 13 nov está conservado en `checkpoint/cleanroom-mvp-before-possible-rollback-20261113` y rama `cleanroom/odyssey-20261113`. No hacer reset, merge ni cherry-pick total.
2. Examinar el snapshot con un checkout **separado y aislado**, nunca sobre DEV/PROD ni datos privados. En esa rama reducir primero las instrucciones contradictorias y la aceptación del producto a una intención por mensaje, cero o una escritura, sin pronombres interturno.
3. **Medir antes de reescribir:** una frase sencilla que guarda un hecho, luego lectura real de Markdown y recarga; saludo sin escritura; petición compuesta rechazada sin efectos; replay idéntico sin duplicación. Un solo camino por prueba, usando el frontend que existía entonces, n8n/IA real y vault sintético. Presupuesto global vigente, incluidas reservas inciertas.
4. Si el primer recorrido pasa, conservar el motor mínimo real y quitar solo lo innecesario con tests de regresión. Si falla, corregir el primer punto real de fallo; no añadir otro Router/planner ni cambiar de arquitectura en bloque.
5. No restaurar todavía Tasks, Events, subtareas, Work Sessions ni gestión avanzada de esquemas. Cuando el MVP sea estable, recuperar por comportamiento/UX y evidencias, **una capacidad a la vez**.

## 5. Contrato de producto decidido por el usuario

**Ahora:** solicitud completa y autosuficiente, única intención, actor/fecha/objeto explícitos, sin descomposición ni deducciones sobre mensajes anteriores, y máximo un efecto sobre Markdown; lectura/consulta/replay seguro. Si el mensaje es complejo, abstención y petición de reformular; nunca ejecución parcial. El control debe ser general, sin condiciones por frase, idioma, tipo o ejemplo.

**Mucho después:** Router nuevo que procesa el mensaje completo, resuelve él mismo referentes/fechas/relaciones y entrega mensajes **ya completamente explicitados y autónomos** al mismo MVP, como si el usuario los hubiera escrito así. No modificar la API ni la semántica del MVP para adaptarlo al Router.

## 6. Evidencia, límites y referencias

Este trabajo **no ha ejecutado tests ni invocado proveedores**. El 1 oct se ha identificado por cronología y código versionado, no por prueba E2E nueva. No se comparó una base de datos personal ni se leyó vault/secretos. La historia contiene el antiguo E2E del 11 sep; el historial de Git conserva lo demás. Operaciones verificables:

```sh
git show -s --format='%H %ci %s' 431dbf30 6480f351 28ba9c59 732ade88
git ls-tree -r --name-only 431dbf30
git show 431dbf30:AGENTS.md
git show 431dbf30:README.md
git show 431dbf30:docs/architecture/functional-roadmap.md
git log --reverse --oneline 431dbf30..archive/pre-clean-engine-rebuild-20261112
git diff --stat 431dbf30 checkpoint/cleanroom-mvp-before-possible-rollback-20261113
```

**Próxima decisión:** usar `recovery/pre-router-mvp-20261113` como candidato al primer E2E comparativo; conservar el actual sin más cambios hasta tener prueba del anterior. No equiparar número de tests ni commits con producto usable.
