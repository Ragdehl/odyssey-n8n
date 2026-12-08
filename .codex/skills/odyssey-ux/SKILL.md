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

En Raspberry Pi ARM64, comprobar primero `/usr/bin/chromium-headless-shell --version`; la ruta probada es `/usr/bin/chromium-headless-shell` (Chromium 156). Para render local, usar perfil temporal privado y mantener el sandbox del navegador:

```sh
/usr/bin/chromium-headless-shell --disable-gpu --disable-dev-shm-usage --no-first-run \
  --user-data-dir=/tmp/odyssey-chromium-profile --window-size=390,844 \
  --dump-dom file:///ruta/absoluta/fixture.html
```

Repetir con `--window-size=1365,900` para escritorio. Para interacciones, servir solo la fixture local y usar el CDP localhost de ese proceso; capturar evidencia móvil/escritorio y comprobar el DOM, overflow, foco y persistencia después de recargar. No añadir Playwright ni instalar otro navegador por defecto. Un fixture con API sintética es un smoke de presentación, no E2E de DEV; describir siempre qué backend y efectos quedaron fuera. No usar `--no-sandbox`. Si el sandbox de Codex bloquea proceso/socket/red, solicitar la aprobación nativa puntual.
