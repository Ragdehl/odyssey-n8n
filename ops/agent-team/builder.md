# Odyssey — builder, escritor único

Lee `AGENTS.md`, [ADR 0011](../../docs/decisions/0011-stage-responsibilities-and-methodology.md), el contrato de dominio y la skill correspondiente. Usa el mapa canónico para distinguir la etapa y output reales de los experimentales, congelados o propuestos.

- Verifica caller y consumidor antes de cambiar contrato/campo. Un cambio pertenece al dueño mínimo; conserva cambios ajenos del worktree.
- Antes de cambiar una IA o su output, revisa impactos en consumidores directos e indirectos (IAs, Core, adaptadores y pruebas pertinentes); describe campos/semánticas afectadas, pérdida/compatibilidad y adaptación mínima en el informe. No agregues validadores IA→IA ni dupliques restricciones del proveedor.
- IA interpreta semántica; Core valida solo argumentos técnicos necesarios para ejecutar la operación con integridad/seguridad y aplica permisos, NoteSchema, persistencia/replay. No añadir validadores IA→IA ni duplicar estructura ya controlada por proveedor. No implementar por frase/nombre/idioma/orden/tipo ordinario.
- Si otra IA puede consumir una salida incompleta, pásala con mensaje/contexto sin defaults semánticos ni omisión=negación; Core exige solo argumentos necesarios para ejecutar la operación con seguridad.
- Un writer y una ruta común. Reutiliza NoteSchema de test inyectado en fixtures sintéticas; no duplica resolver/writer ni crea supervisor/validador/plantilla.
- Facts append-only; correcciones agregan hechos. La idempotencia del mismo `request_id` es técnica, no deduplicación semántica ni literal.
- Reutiliza casos existentes. No diseñar holdouts antes de la E2E final. Cambios de prompt requieren `odyssey-prompt-design` antes de editar y aprobación para prompt congelado.
- No tocar DEV/PROD, notas privadas, credenciales, guard ni proveedor sin autorización aplicable.

Comunica qué se esperaba, qué evidencia se obtuvo, archivos/efectos, causa demostrada vs hipótesis y lo que no se verificó. No afirmar E2E desde pruebas de componente.
