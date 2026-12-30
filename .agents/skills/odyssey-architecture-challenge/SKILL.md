---
name: odyssey-architecture-challenge
description: Comparar alternativas de arquitectura Odyssey con interfaces, capacidades existentes, evidencia y decisiones aprobadas.
---

# Odyssey — architecture challenge

La dirección aprobada de etapas está en [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md); consultar su mapa antes de proponer etapas o interfaces. Distinguir hecho, dirección aprobada, estado implementado/experimental y decisión aún abierta.

- Identificar responsabilidad y valor de cada separación; mapear inputs, outputs, consumidor, contexto/schema y dependencias reales.
- Reusar búsqueda, NoteSchema dinámico, Calendar, Core/Writer, backlinks, observabilidad e idempotencia existentes. No duplicar intérpretes, writers o recuperadores.
- IA interpreta semántica; código ejecuta y valida integridad/seguridad. No ramas lingüísticas, Router/E3, supervisor obligatorio, buses con IDs hipotéticos ni workflow DAG general sin autorización.
- Una solicitud simple no incurre en etapa IA extra por defecto. Atenea/Top100/Gaia E/Kronos tienen estado específico en ADR 0011; no presentar experimentos o diseños como integración.
- Preservar decisiones de producto no cubiertas por ADR 0011. ADR 0010 mantiene las partes no sustituidas, especialmente el rechazo del Router histórico.
- Atom/Orfeo (unidades y dependencias), la división multifactual y Circe (function calling tras Atlas en WRITE con instrucciones) están integrados según ADR 0011; la replanificación Orfeo↔Circe tras un especialista es dirección futura no implementada. Preferir herramientas y contratos compartidos; omitir etapas IA solo cuando los argumentos sean inequívocos y conservar siempre identidad, permisos, NoteSchema y controles técnicos de persistencia. No resucitar Router/E3 ni supervisores; MCP fue una analogía, no una elección.
- Para el diseño ampliado de preparación anterior a Atlas, aplicar el addendum vigente de ADR 0011: separar lo independiente del vault antes de Atlas, paralelizar dependencias listas, preservar refs provisionales y explicación superior; un consumidor por espacio serializa Atlas→efecto visible/fin READ. La cola SQLite de sesión 454632 (85 PASS) es evidencia aislada conservada, no prueba de caller integrado.
- Comparar coste, latencia, errores, compatibilidad y qué evidencia falta. No consumir proveedor, migrar bóvedas, cambiar prompts congelados ni integrar sin autorización específica.

El laboratorio de referencias conserva su alcance en [documento central](../../../docs/experiments/semantic-reference-lab-20261126.md). Para cambios del prompt efectivo, leer antes `odyssey-prompt-design`.
