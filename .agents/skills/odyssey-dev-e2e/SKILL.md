---
name: odyssey-dev-e2e
description: Procedimiento Odyssey recuperado y actualizado al MVP de notas del 14-11-2026. Usar cuando corresponda a dev e2e.
---

# odyssey-dev-e2e — procedimiento actual

**Autoridad:** `AGENTS.md`, `docs/architecture/odyssey-core-note-mvp-contract.md`, `.agents/skills/odyssey-domain-contract/SKILL.md`; este documento no reintroduce reglas de fases antiguas.

**Puerta de arquitectura obligatoria para esta skill:** leer `docs/architecture/generic-semantic-execution.md`; rechazar lógica basada en ejemplos, nombres, palabras, idiomas, orden del sujeto/frase o tipo ordinario, incluidas variantes que pasen los tests. Interpretación semántica IA → contrato estructurado → herramientas compartidas; especialización únicamente de Apps Odyssey autorizadas por `managed_by`. No implementar pendientes de la matriz.

**Regla de uso de DEV:** seguir `AGENTS.md`, item 6. Para la certificación funcional descrita aquí, usar UI original contra CLEANROOM sintético, runtime con schema de tests y vault temporal.

Comprobar navegador→n8n→runtime→IA cuando proceda→Markdown/Git→recarga. Guardar antes/después, replay, permisos, coste. No interpretar un HTTP200 como PASS.

**Evidencia:** conservar commit/archivo/fase y límite; no asumir E2E ni datos reales. Las recetas originales se recuperaron de `agent/r0-g01-reviewed-path-finish-20261106` y se reemplazaron por este procedimiento porque incluían exigencias obsoletas de Router/R0/DEV.

## Chromium disponible en Raspberry Pi ARM64

Antes de concluir que falta navegador, ejecutar `command -v chromium-headless-shell` y `/usr/bin/chromium-headless-shell --version`. La ruta verificada es `/usr/bin/chromium-headless-shell` (Chromium 156.0.8078.108); no instalar otro navegador por defecto. Mantener el sandbox del browser (`--no-sandbox` está prohibido) y usar perfil temporal privado:

```sh
/usr/bin/chromium-headless-shell --disable-gpu --disable-dev-shm-usage --no-first-run \
  --user-data-dir=/tmp/odyssey-chromium-profile --window-size=390,844 \
  --screenshot=/ruta/privada/mobile.png file:///ruta/absoluta/fixture.html
/usr/bin/chromium-headless-shell --disable-gpu --disable-dev-shm-usage --no-first-run \
  --user-data-dir=/tmp/odyssey-chromium-profile-desktop --window-size=1365,900 \
  --screenshot=/ruta/privada/desktop.png file:///ruta/absoluta/fixture.html
```

Para interacción de JS, usar una fixture local y CDP localhost; capturar DOM, consola y efectos reales. La fixture sintética no certifica UI→n8n→runtime→persistencia. Solicitar aprobación nativa si Codex bloquea proceso/socket/red; no tratarlo como browser ausente y no desactivar el sandbox. Ver también la receta visual de [odyssey-ux](../odyssey-ux/SKILL.md).
