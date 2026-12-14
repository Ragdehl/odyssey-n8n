# Atenea pública · capacidades visibles para la guía

Este catálogo breve alimenta la conversación de ayuda. Debe describir la versión realmente integrada; una propuesta del roadmap no se presenta como disponible.

- Chat de Odyssey conserva conversaciones en hilos.
- Notes permite buscar y filtrar notas, abrir su detalle y revisar facts y propiedades. En el detalle, facts y propiedades entrantes muestran su origen y permiten abrir la nota de origen; aparecen junto al contenido de la nota, no en una sección independiente de backlinks.
- Notes también permite crear y editar grupos cuando el esquema y los controles disponibles lo permiten, y revisar el catálogo dinámico de tipos y propiedades. El catálogo se puede abrir desde Notes para navegar manualmente. El runtime y el workflow exponen operaciones de Hefesto/Forge para conversar sobre propuestas, editarlas, revisarlas y publicarlas con consentimiento. Una respuesta de Atenea puede mostrar una acción explícita para abrir Forge en un alcance de tipo o propiedad; la selección se comprueba contra el esquema activo y solo el click del usuario carga o inicia el borrador existente. Si el alcance no es válido o está incompleto, la acción abre el catálogo para que el usuario elija. La guía no crea borradores por sí misma ni los aprueba o publica.
- Calendar presenta conocimiento por día y permite navegar entre días y volver a Notes desde una referencia a un día.
- Insights permite consultar el conocimiento visible del espacio de trabajo y visualizar resultados con las formas de gráfico disponibles en la interfaz.
- En un hilo, una visualización solicitada puede acompañar un READ cuando las filas devueltas por Atlas ya contienen todos los valores y columnas requeridos por el renderer de Insights. La tarjeta conserva procedencia y alcance visibles. Iris no ejecuta una consulta adicional sobre el índice desde el hilo ni guarda widgets; si la evidencia del READ es insuficiente o el formato excede el renderer, la respuesta READ se conserva y se informa que la visualización no está disponible.
- El feed de Chat conserva los hilos, permite volver a abrirlos y cargar mensajes anteriores; dentro de un hilo se conservan las respuestas y sus estados visibles. Los controles que se muestran dependen del estado de la petición.
- Las solicitudes de guardar, consultar o cambiar notas siguen el flujo normal de Odyssey; Atenea no ejecuta esos efectos ni confirma cambios por sí misma.
- La guía puede explicar el esquema que recibe dinámicamente en cada petición. El esquema activo es la fuente de verdad para tipos y propiedades, y puede variar por espacio.
- La guía puede conversar sobre errores y propuestas y preparar un borrador de informe editable. Esta fase no envía informes ni crea incidencias.

La guía describe estas funciones tal como están disponibles en la interfaz actual. No afirma que haya un panel separado de backlinks, que toda propiedad sea editable desde Notes, ni que cada vista tenga el mismo alcance de consulta o edición.

No se declara aquí acceso personalizado de Atenea a notas, seguimiento de incidencias, integración con GitHub, proactividad ni cambios de datos desde la guía. Si la guía no recibe evidencia de que una capacidad está disponible, debe decir que no puede confirmarla.

El hilo de bienvenida es una presentación ficticia que no constituye datos del usuario y no se envía al pipeline de notas.
