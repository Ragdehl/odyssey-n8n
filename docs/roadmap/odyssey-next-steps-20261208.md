# Odyssey — roadmap operativo desde el 8 de diciembre de 2026

## Reordenación vigente — 9 de diciembre de 2026

La prioridad inmediata es cerrar el release FRONT actual y mantener disponible el **Journey durable** para threads nuevos: conservar las intervenciones y explicaciones realmente observadas, el resultado final, notas/facts afectados y sus locators; recuperar por el mismo request sin repetir escrituras. La prueba sintética focal verifica almacenamiento, recarga y replay idempotente. La reorganización de gates autorizada mantiene todos los tests y oráculos ejecutables: gate de producto con 1,525 passed, 43 skipped, 2 xfailed y 55 subtests; gate histórico separado con 419 passed, 48 failed y 37 skipped. Los 48 IDs y sus dependencias quedan publicados en [el informe de gates](../testing/odyssey-release-test-gates-20261209.md); ningún fallo se oculta ni se convierte en PASS. El candidato quedó committeado como `dcd4a4e8`; el deploy oficial quedó bloqueado antes del reinicio porque el proceso no tiene conexión al user bus de systemd (`DBUS_SESSION_BUS_ADDRESS`/`XDG_RUNTIME_DIR` ausentes). DEV sigue sirviendo `5ed0236f`, runtime y n8n están saludables, y la provenance de workflows continúa DRIFT. PROD y los datos diarios quedan fuera de alcance.

Orden propuesto después de estabilizar el release (no autoriza iniciar esas etapas):

1. **SELF autenticado como contexto independiente** en el flujo, seguido de referencias pendientes preservadas entre Hermes, Atlas, Gaia, Polaris/Vesta, Nova, Core y Apolo; identidad disponible no implica participación en un fact.
2. **Chips de referencia editables y modal real**, conectados a una mutación soportada con revisión, historial, locators, índices y backlinks; hasta entonces la UI de edición es solo prototipo.
3. **Regresión histórica acumulativa y E2E físico** una vez autorizado y con corpus/oráculos adjudicados, incluyendo persistencia, reload y replay.
4. **Identidad compartida y coste de Atlas**; después, **inferencia semántica/geográfica**.
5. **NoteSchema y Tasks/Events**.
6. **Grafo Iris conectado a datos reales**.
7. **Agenda/recordatorios, Maps y exportación**.

**TRACS** (Transparency, Resilience, Autonomy, Control, Simplicity) queda registrado como filosofía aprobada en sustancia y nombre aún propuesto, pendiente de decisión de naming. No implica crear una capa de coordinación o nuevos gates.

**Estado de referencia:** DEV desplegado en `2d3de7dbf5c8ee2222a8573c41f857c42733d45b` el 08/12/2026, runtime/n8n saludables, procedencia de workflow y rutas públicas MATCH, checkout limpio. PROD no modificado. Orfeo D2, Hermes references-only D2-cardinality, proyección de proposition desde Orfeo, prefijo cacheable Atlas y nuevo frontend integrados. Pruebas focales aprobadas; suite completa 1.916 aprobadas, 56 fallidas, 80 omitidas y 2 xfail: no certificación global ni clasificación exhaustiva de los fallos. El trabajo excluido del deploy sigue preservado en el stash descriptivo `odyssey-dev deploy excluded-worktree 2026-12-08` (no aplicarlo sobre DEV sin plan). Los registros privados de entrega/rollback están en el directorio de estado local de Odyssey.

## Prioridades acordadas

## Prioridad vigente añadida después del despliegue (08/12/2026)

La prioridad inmediata pasa a ser implementar **Insights V1 e Iris** y dejar el DEV desplegado listo para pruebas. Esta decisión posterior sustituye el orden de optimización que aparece en la tabla y secciones históricas siguientes; no borra el razonamiento ni el diseño ya registrado.

1. **Insights V1:** navegación principal por iconos SVG arriba a la derecha para Feed, Notes, Calendar e Insights, con Maps deshabilitado como «próximamente»; el drawer conserva preferencias y no contiene enlaces a pantallas. Compatible con español/catalán/francés/inglés y tema claro/oscuro. Gráficos SVG locales. El panel empieza con cuatro widgets deterministas: notas creadas por día durante los últimos 30 días (incluye días con cero), distribución por tipo, notas con más referencias entrantes y total de notas. Cada widget muestra la pregunta que lo originó y permite crear/editar mediante una pregunta, eliminar, mover y redimensionar. Preferencias y recetas se guardan por actor y workspace; los resultados se recalculan al entrar o refrescar y tras cambios visibles del índice. Una actualización determinista no llama a IA.
2. **Iris:** etapa nueva e independiente para interpretar una pregunta analítica junto con la respuesta de Atlas y evidencia SQL realmente ejecutada. Devuelve tipo de gráfico, columnas, etiquetas/unidades y una receta reproducible. Los valores visibles siempre proceden de volver a ejecutar esa receta mediante la consulta read-only/authorizer existente; una consulta vacía, fallida o no reproducible se muestra como tal y no se guarda. Las cohortes relativas usan el reloj y zona horaria vigentes en cada ejecución, no fechas ni IDs congelados. Iris no se añade a READ ordinario.
3. Las tarjetas gráficas en el chat se aplazan a una affordance explícita de Insights. No se modifica la cadena de chat ni prompts/schema activos para introducir gráficos; por tanto, un READ ordinario aún no produce automáticamente una tarjeta o widget.

**Fuera de prioridad / STAND BY:** reutilización de identidades Circe/Atlas, optimización de consultas/Atlas, prompt caching adicional e inferencia semántica/geográfica. No ejecutar esas líneas durante esta entrega.

El contrato de producto, la separación entre la consulta determinista, Atlas e Iris y los límites del primer corte están en [Insights V1 e Iris](insights-v1-iris.md). El DEV desplegado en `2d3de7db` sigue siendo la referencia mientras se prueba este candidato aislado.


Los documentos y secciones históricos que siguen quedan preservados para contexto. Su orden previo no prevalece sobre esta actualización ni amplía el alcance actual.

## Prioridades acordadas históricas al 15:46

| Orden | Trabajo | Estado / criterio |
| --- | --- | --- |
| 0 | Uso real de DEV | Probar las tareas cotidianas; corregir primero fallos materiales de escritura, recuperación, hilos o aclaraciones. Mantener DEV utilizable. |
| 1 | Reutilizar identidades entre Circe/Atlas y unidades de Orfeo | Próxima optimización técnica; medir primero el comportamiento actual. |
| 2 | Optimización Atlas: tipos de propiedades, valores permitidos, consultas selectivas | Reducir rondas y coste sin añadir reglas semánticas por caso. |
| 3 | Inferencia semántica y geográfica | Interés alto y explícito del usuario: empezar pronto, con pruebas acotadas; geografía y variantes de nombres son primeros candidatos, diseño pendiente de aprobación. |
| 4 | Asistente de NoteSchema | Ayuda IA para crear tipos y propiedades coherentes, evitar solapamientos, validar propuesta y cambios seguros. |
| 5 | Tasks y Events | Tipos y propiedades primero; capacidades de ciclo de vida mediante Circe después, de forma incremental. |
| 6 | Recordatorios, vistas Calendar/agenda/Journal, sesiones, subtareas y Projects | Extensiones posteriores según necesidad. |
| 7 | Perfil, exportación, backups desde UI, naming técnico Hades | Posterior; Hades aprobado como descriptor, no renombre de paquetes/contratos. |

En paralelo: continuación de aclaraciones (alta, prioritaria si impide uso real), paralelismo y consumo RAM/swap, reinicio automático DEV y fiabilidad de Notify, clasificación de pruebas históricas. No iniciar una campaña exhaustiva por defecto. El orden de 1–3 puede ajustarse por evidencia de uso real; no prolongar la optimización en detrimento de una versión utilizable. Prioridad de calidad: fiabilidad, estabilidad, coste y después latencia.

## 1. Reutilización de identidades — diseño acordado, implementación pendiente

La revisión estática de 08/12 encontró: `write_pipeline.py` pasa a Atlas complementario `confirmed_note_ids`, conserva resultados de llamadas idénticas durante una intervención Circe y puede acceder a facts atómicos directamente por ID sin IA. READ general sigue llamando Atlas; no hay garantía de que no vuelva a resolver anclas. El WRITE inicial de cada unidad no recibe un mapa de identidades de unidades anteriores. `depends_on` y `requires_prior_result` ya existen; la cola actual serializa Atlas/efectos por workspace y transmite resultados de dependencias completadas. SELF ya tiene ID autenticado y prefetch exacto. La caché de prompt no es caché de resoluciones.

Dirección aprobada en conversación: Orfeo establece correspondencias entre menciones de unidades del mismo mensaje, sin inventar IDs canónicos. Hermes mantiene referencias locales. Core/Hades conserva un mapa temporal por petición, actor y espacio, con correspondencia de referencia local, identidad canónica, estado y procedencia. Atlas recibe identidades realmente confirmadas como anclas y resuelve las restantes; no introducir otra IA ni pasar IDs como instrucciones de texto a Circe. No igualar menciones por nombre solamente; no promover candidatos ambiguos. Distinguir dependencia de identidad de dependencia de efecto físico. Si la identidad es nueva, esperar confirmación de creación/índice antes de compartirla; si una unidad cambia o retira una nota, consultar estado vigente. Las unidades independientes pueden preparar Hermes/Kronos sin esperar; preservar FIFO de efectos e idempotencia actuales. No reusar entre peticiones distintas en esta fase.

Primero pruebas aisladas con snapshots sintéticos: mezcla de IDs confirmados y pendientes (Circe y WRITE), todos confirmados, homónimos, SELF, entidad nueva compartida y ambigüedad, dependencia transitiva y unidad independiente. Comparar baseline/candidato, llamadas/tokens y resultados. Si todas las referencias WRITE están resueltas y no falta recuperación necesaria, proponer omitir llamada IA Atlas y materializar su contrato existente por acceso determinista a notas/IDs; READ necesita recuperación del conocimiento aun con identidades confirmadas. Si Circe necesita facts/condiciones actuales, recuperar solo esa evidencia. No confundir resolución de identidad con permiso de escritura. Sin nuevos validadores lingüísticos ni cambios de prompts preventivos. Medir antes de cambiar; implementación posterior según resultados.

## 2. Atlas — esquema y coste

Revisar si el proveedor recibe tipos físicos y lógicos de propiedades, formatos y dominios de valores relevantes (ej. idioma), con fuente explícita y actualizada. Distinguir enum realmente declarado de valores observados (no tratar lista observada como exhaustiva). Usar NoteSchema e índice existentes; no enumerar todo el vault en cada llamada. Medir reducción de rondas/tokens/coste y conservar resultados/ambigüedades. Mantener prefijo de caché estable.

## 3. Enriquecimiento semántico — dirección y preguntas abiertas

Objetivo: recuperar conocimiento por significado, no solo coincidencia textual. Separar relaciones jerárquicas/semánticas de equivalencias de identidad. Geografía: Balma puede pertenecer a Toulouse Métropole, Haute-Garonne, Occitanie, Francia, Europa; no inferir que Balma sea el municipio de Toulouse. Usar jerarquía verificable y tipo de relación, fuente y vigencia; distinguir pertenencia administrativa de proximidad. Resolver topónimos ambiguos. Priorizar enriquecimiento de recuperación con datos derivados trazables, sin convertir inferencias en facts afirmados por usuario. Probar si recuperar descendientes por jerarquía mejora consultas sin ruido.

Alias: ya existen metadata `aliases`, comparación exacta normalizada en `identity.py`, prefetch SQLite de Atlas WRITE por nombre/alias y proyección semántica que incluye aliases. No se ha demostrado una regla Bea↔Beatriz ni su fiabilidad. Propuesta a revisar: generar candidatos de variantes, diminutivos, nombres en distintos idiomas y errores ortográficos como evidencia, no equivalencia automática; combinar contexto relacional, tipo y evidencias existentes. Ej. Bea puede sugerir Beatriz, pero no confirma que se refiera a la esposa del usuario ni a una Beatriz concreta. Si el usuario confirma explícitamente que es su alias, almacenar en el mecanismo de aliases ya existente y reindexar; no guardar automáticamente variantes inferidas. No confundir alias personal con relación contextual (mi mujer) ni con una subclase o pertenencia geográfica. Buscar y probar si el Atlas actual ya recupera variantes con MiniLM/SQL, contrastar alias registrado, alias no registrado, homónimos, idiomas y ausencia de candidato; evaluar diccionario o proveedor externo solo si aporta valor demostrado, sin enviar datos privados innecesarios. No implementar nada de esta sección todavía.

## Metodología y alcance

- Mantener la versión DEV desplegada operativa mientras se desarrollan candidatos separados. No PROD sin aprobación explícita.
- Evidencia reproducible y persistente (no depender de /tmp); inputs efectivos, outputs completos, explanation, estado, binding, impacto demostrado y métricas. Diferenciar prueba aislada, integración y persistencia real. Usar casos sintéticos y reutilizar recibos; no repetir campañas sin razón.
- Confirmar nuevas capacidades y alcance antes de implementar. Los registros históricos y ADR conservan su contexto; este documento actualiza prioridades de producto, no deroga contratos de seguridad, permisos, escritura, identidad ni metodología.
