# Primera frase simple con IA real — preflight bloqueado

**Estado: `BLOCKED` antes de la llamada al proveedor.** No se hizo una tentativa de producto y no se afirma PASS de backend ni de navegador.

## Alcance y checkout

- Rama: `recovery/pre-router-mvp-20261113`.
- HEAD de entrada: `817432606163640893072928a0f698290492ef4a`.
- Base de recuperación declarada: `431dbf3050e8ef54bc5467ce4311ec1b53bf6095`.
- Frase prevista: una sola frase sintética, «Hoy he comprado pan».
- Request ID: ninguno; no se envió petición de producto.

## Preflight observado

Se leyó únicamente el ledger autorizado de `~/.local/state/odyssey/cleanroom-20261113` y se enumeraron sus recibos, sin leer ni mostrar credenciales o claves:

- Autorización: cap incremental USD 2,00; reserva mínima USD 0,25; actualización atómica requerida.
- Ledger: 4 eventos (3 reservas, 1 liquidación); gasto liquidado USD 0,00 y reservas pendientes USD 0,50.
- Cap aritmético disponible: USD 1,50. Para esta etapa se conserva el margen conservador comunicado de USD 1,25.
- Este preflight no agregó una reserva: cambio en ledger USD 0,00.
- `provider-budget-preflight.js` no está en este checkout. La implementación existente está en `cleanroom/odyssey-20261113`; se inspeccionó su lógica versionada, pero no se ejecutó ni se importó el motor cleanroom.

El mecanismo cleanroom reserva USD 0,25 atómicamente antes de cada llamada de su puente. No basta para autorizar el runtime Oct 1: `OpenAIRequestPlanner` llama directamente a OpenAI, mientras los límites de escritura, selección y razonamiento contextual usan otras rutas de proveedor. No hay en esta rama un gate común por tentativa, con máximo global de cinco reservas/llamadas, límite aplicado de entrada/salida, y rechazo antes de la llamada que exceda esos límites. Una reserva del puente cleanroom tampoco limita las rutas directas del runtime original. Por tanto no se puede garantizar el gasto máximo ni evitar una llamada adicional de una etapa posterior.

## Efectos y llamadas

- Llamadas reales al proveedor: **0**.
- Nueva reserva de presupuesto: **USD 0,00**.
- Escrituras Markdown, replay o cambios en el vault sintético: **ninguno**.
- Runtime sintético: no iniciado.
- n8n: no reiniciado ni reconfigurado.
- Resultado: `BLOCKED`, por falta de un límite global de gasto aplicable al runtime original antes de llamar IA.

## Cambio acotado necesario

Antes de repetir esta etapa, añadir una barrera temporal y específica para el proceso sintético del runtime que intercepte todos sus transportes de proveedor, haga una reserva atómica del ledger existente antes de cada llamada, rechace desde la primera llamada no permitida, desactive reintentos automáticos y aplique límites de tokens/costo compatibles con los modelos realmente invocados. La barrera debe mantener actor, vault, autorización y `sourceHash` bajo control del runtime, y debe probarse offline contra los transportes reales antes de habilitar la única tentativa. Si esa cobertura no puede demostrarse sin reescribir o introducir infraestructura amplia, conservar el bloqueo y no llamar al proveedor.
