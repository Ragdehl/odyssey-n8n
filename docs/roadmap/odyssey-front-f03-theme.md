# F03 — tema y revisión visual

Fecha: 2026-12-05

## Resultado

CERRADA/VERIFICADA en la interfaz estática y en navegador Chromium 154. El modo oscuro grafito con acento verde petróleo es el predeterminado. El control de tema tiene etiqueta accesible y guarda `odyssey-theme`; tras cambiar a claro y recargar, el tema se restaura como `light`.

## Evidencia observada

- Chromium informa tema inicial `dark` y etiqueta “Cambiar a tema claro”.
- Tras pulsar el control: tema `light`, `localStorage[odyssey-theme] = light` y etiqueta “Cambiar a tema oscuro”.
- Tras recarga de la página: tema `light` restaurado.
- Capturas locales: `current-dark-desktop.png`, `current-light-desktop.png`, `current-light-mobile.png` y comparación histórica `recovered-ux-desktop.png` bajo `docs/roadmap/odyssey-front-evidence-20261205/`.
- Pruebas focales Node de app, cliente, Notes y Calendar: 4 suites PASS; Node estático del workflow: 10 PASS según informe F02.

La captura del frontend servido sin runtime muestra el error esperado al solicitar la conversación. Permite revisar tokens, controles y composición; no certifica el estado funcional ni sustituye F11.

## Límite

La revisión fue de la composición visual con viewport escritorio y móvil; no incluyó lector de pantalla ni conectividad real. La certificación funcional con runtime pertenece a F11.
