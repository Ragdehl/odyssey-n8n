# Odyssey — roadmap operativo desde el 8 de diciembre de 2026

**Estado de referencia:** DEV desplegado en `2d3de7dbf5c8ee2222a8573c41f857c42733d45b` el 08/12/2026, runtime/n8n saludables, procedencia de workflow y rutas públicas MATCH, checkout limpio. PROD no modificado. Orfeo D2, Hermes references-only D2-cardinality, proyección de proposition desde Orfeo, prefijo cacheable Atlas y nuevo frontend integrados. Pruebas focales aprobadas; suite completa 1.916 aprobadas, 56 fallidas, 80 omitidas y 2 xfail: no certificación global ni clasificación exhaustiva de los fallos. El trabajo excluido del deploy sigue preservado en el stash descriptivo `odyssey-dev deploy excluded-worktree 2026-12-08` (no aplicarlo sobre DEV sin plan). Los registros privados de entrega/rollback están en el directorio de estado local de Odyssey.

## Prioridades acordadas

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
