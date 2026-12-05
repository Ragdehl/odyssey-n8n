---
name: odyssey-diagnose-first
description: Diagnosticar fallos Odyssey desde evidencia existente y localizar el primer límite divergente antes de editar.
---

# Odyssey — diagnóstico primero

Usar [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md) para ubicar roles/contratos de etapa y el mapa de evidencia. Antes de reproducir, leer recibos y trazas correlacionadas por `request_id`.

1. Identificar mensaje, estado inicial, schema inyectado, versión/prompt/config y resultado esperado aprobado.
2. Ubicar primer límite distinto: interpretación Luna; orientación Atenea; candidatos/resolución Atlas; unresolved Gaia; fact/destino Nova; properties Vesta; Kronos si se autoriza; Core/Writer; READ/UI; Markdown/Git/reload/replay; fixture/harness o infraestructura.
3. Separar salida semántica válida de rechazo técnico, omisión de recuperación, candidato no observado, fixture defectuosa, fallo del proveedor y efecto físico.
4. Inspeccionar el mecanismo vigente y su consumidor. No crear explicación alternativa en prompt, wrapper, supervisor o validador semántico para un fallo de otra capa.
5. Proponer corrección compartida mínima con evidencia, no por frase, nombre, idioma, orden o tipo ordinario.

Los datos sintéticos CLEANROOM pueden inspeccionarse según autorizaciones. No exponer secretos ni credenciales; no acceder a DEV/PROD por defecto. Un bloqueo del sandbox/script/fixture no prueba un fallo del producto. Usar mecanismos nativos de permisos y reutilizar trazas existentes; instrumentar solo fronteras compartidas indispensables y autorizadas.
