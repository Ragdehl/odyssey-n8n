---
name: odyssey-ux
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a ux.
---

# odyssey-ux — procedimiento actual

**Arquitectura vigente (29/11/2026):** [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md) describe etapas y estado; ADR 0010 conserva su veto a Router/E3 y descomposición solo de mensajes complejos. No describir Tasks/Events, Kronos, Atenea/Top100 o Gaia E como integrados si la evidencia del caller no lo muestra. La UI sigue siendo una responsabilidad de producto/app, no de las etapas semánticas.

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

Solo si el usuario pide interfaz o una prueba falla en presentación; verificar Notes/Calendar y chat original sin inventar estado de backend.

READ en MVP muestra contenido real, sin IA redactora adicional; marcadores técnicos son un asunto de presentación a documentar. No reescribir transporte/core para arreglar estética sin evidencia.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.

## Browser smoke en Raspberry Pi

En Raspberry Pi ARM64, comprobar primero `command -v chromium-headless-shell` y `/usr/bin/chromium-headless-shell --version`; la ruta probada es `/usr/bin/chromium-headless-shell` (Chromium 156.0.8078.108). Para render/captura local, usar perfil temporal privado y mantener el sandbox del navegador:

```sh
/usr/bin/chromium-headless-shell --disable-gpu --disable-dev-shm-usage --no-first-run \
  --user-data-dir=/tmp/odyssey-chromium-profile --window-size=390,844 \
  --dump-dom file:///ruta/absoluta/fixture.html

/usr/bin/chromium-headless-shell --disable-gpu --disable-dev-shm-usage --no-first-run \
  --user-data-dir=/tmp/odyssey-chromium-profile-desktop --window-size=1365,900 \
  --screenshot=/ruta/privada/desktop.png file:///ruta/absoluta/fixture.html
```

Repetir captura móvil con `--window-size=390,844 --screenshot=/ruta/privada/mobile.png`. Para interacciones, servir solo la fixture local y usar CDP en localhost del mismo proceso; capturar ambas vistas y comprobar DOM, overflow, foco y persistencia tras reload. No añadir Playwright ni instalar otro navegador por defecto. Una fixture/API sintética es un smoke visual, no E2E de DEV; declarar qué backend y efectos quedaron fuera. No usar `--no-sandbox`. Si Codex bloquea procesos/sockets/red, solicitar la aprobación nativa puntual y distinguir permiso denegado de navegador ausente. Con RAM limitada, ejecutar en serie y guardar capturas/evidencia privada fuera de `/tmp`.

## Identidad visual (Olimpo, 22/12/2026)
- Dirección aprobada «C»: escultura clásica reinterpretada, sobria y contemporánea (nada de estética de videojuego), con un tono pastel y un acento por dios. Se mantienen el modo oscuro compacto y las etiquetas actuales.
- Nombres visibles y compatibilidad con los IDs internos: [olimpo-agents](../../../docs/architecture/olimpo-agents.md#compatibilidad-de-nombres-revisada-en-dev-e3a06308). Un cambio de identidad visible no cambia prompts, modelos ni IDs persistentes.
- Itera con maquetas sintéticas y capturas a 390 y 1280 px antes de tocar la app; el rediseño es incremental, no global.
- Retratos aprobados: `odyssey_web/portraits/<dios>.webp` (3:4, tarjetas) y `<dios>-avatar.webp` (160 px, hilos y cabecera), servidos en el mismo origen (CSP `img-src 'self'`). Antes de sustituir uno, comprueba el SHA-256 con el manifiesto. Un retrato nuevo necesita su ruta en el inventario DEV, el workflow estático y `browser_assets`. No generes imágenes por API sin aprobar antes el gasto.
- En capturas de Chromium sin backend, fija `odyssey.appearance` en `localStorage` para el tema y precarga las imágenes. Si no, el tema guardado se impone al `?theme` y el reloj virtual puede capturar la vista sin imágenes.
