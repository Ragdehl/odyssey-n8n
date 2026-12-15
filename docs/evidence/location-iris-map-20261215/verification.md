# Location e Iris: evidencia de implementación

## Alcance de esta huella

Se añadió `location` como tipo ordinario del NoteSchema. La UI existente edita y filtra sus propiedades según el esquema activo. Iris puede producir una visualización `map` en un thread READ, y el cliente conserva el tipo, muestra los puntos con coordenadas observadas y abre cada nota mediante el evento de navegación existente. El render usa una cuadrícula local de latitud/longitud; no consulta tiles ni transmite facts, nombres o coordenadas a un servicio de mapas.

Las filas sin coordenadas válidas, etiqueta o ID no se dibujan; las filas utilizables permanecen y el caption indica cuántas se omitieron. La precisión se presenta como aproximada. Si ninguna fila sirve, la respuesta READ se conserva sin mapa.

## Verificación local

- Suite focal Python: 206 PASS, 3 SKIP conocidos de contratos diferidos/tags libres.
- Suite cliente web: 51 PASS.
- Suite de aplicación web: 51 PASS.
- `git diff --check`: PASS.
- Chromium headless ARM64 156.0.8078.108 renderizó fixture sintético en móvil oscuro y escritorio claro. La navegación del marcador emitió el ID sintético esperado y la consola no registró errores. Capturas: `mobile-dark.png`, `desktop-light.png`.
- Persistencia de referencia ambigua: test sobre bóveda Markdown descartable confirma que candidatos permanecen sin backlink hasta seleccionar uno con la operación existente; después verifica el enlace seleccionado y reconstrucción del índice.

## Evidencia reutilizada

`/home/ragdehl/projects/odyssey-geo-test-20261215-h14hLr/location-integration/LOC-E2E01` documenta un recorrido backend-runtime sintético anterior: escritura de Balma y Calendar, nueve propiedades, backlink, commit Markdown, replay y reload idempotentes, y búsquedas por France, Occitanie y 31130. LOC01–LOC06 y los replay de Vesta documentan creación incompleta, reutilización, enriquecimiento y ambigüedad. Esa evidencia no se presenta como prueba del mapa nuevo ni sustituye un smoke posterior al deploy.

## Límites

Las pruebas nuevas de Iris usan el adaptador simulado en el flujo de servicio y un thread con visualización materializada en la prueba de UI. El Chromium usado aquí presenta fixture sintético local; no es una llamada pública al proveedor ni un E2E navegador→n8n→runtime. No se repitió la campaña grande de 309 notas. No se certifica el estado final hasta que haya un commit, integración, deploy DEV y verificación de la huella desplegada.

## Corrección posterior al deploy (15/12/2026)

El deploy `4a0aa4e1` no certifica esta feature. El usuario confirmó que DEV es su entorno personal; no se volverán a enviar allí pruebas funcionales ni a crear historial. La regla persistente está en `AGENTS.md` y en `.codex/skills/odyssey-dev-e2e/SKILL.md`; las pruebas funcionales futuras requieren runtime, bóveda, actor, índice y rutas aislados y comprobados.

Auditoría acotada de los IDs `loc-map-smoke-write-20261215`, `loc-map-balma-write-20261215`, `loc-map-balma-write-after-schema-20261215` y `loc-map-balma-read-20261215`: los dos primeros WRITE terminaron sin cambios de notas; el WRITE posterior a la incorporación de Location creó la nota sintética de stable ID `93ea4b3a-2ae2-49f1-8f3d-af51f9fe7ed2` y commit de bóveda `27d78019330688f82e9cf67d4da7d4df2198eb85`; el READ correspondiente recuperó coordenadas mediante Atlas e Iris quedó `unavailable` con categoría `InsightsProviderUnavailable`. No se conoce el motivo específico porque la traza persistida no conserva el detalle causal. Los 20 JSON originales están fuera del repositorio en `/home/ragdehl/.local/state/odyssey/private-evidence/location-iris-dev-smokes-20261215`, modo 0700/0600. La API canónica archivó los tres threads de smoke. La eliminación de la nota exacta se confirmó como `note_deleted` / `COMMITTED` con revisión 1 y source hash observados en el detalle de creación; la operación comprueba además backlinks, por lo que un cambio o dependencia posterior habría impedido borrarla. La incorporación de Location al schema activo DEV se conserva.

Esta corrección añade presentation.names de Location en los cuatro idiomas, usa la presentación del NoteSchema para los tipos cuando está disponible, elimina el destino de navegación Mapas y corrige el contraste de etiquetas del mapa (antes `var(--text)`, variable inexistente; ahora `var(--ink)`). Pruebas focales posteriores: Python 75 PASS/3 SKIP; suites web 4/4 PASS; Chromium fixture sintética móvil oscuro y desktop claro: 2 marcadores y navegación al ID sintético con 0 errores. No equivalen a certificar el camino real READ→Iris: ese fallo material sigue sin resolverse, por tanto la huella no está certificada y no se autoriza integración ni nuevo deploy hasta resolverlo con evidencia aislada.

El nombre interno/canónico de SELF no se pudo determinar a partir de las capturas o de los artefactos conservados; no se cambió ningún nombre. Para las limpiezas canónicas se usó la identidad estable ya configurada en la ruta DEV, no para pruebas.
