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
