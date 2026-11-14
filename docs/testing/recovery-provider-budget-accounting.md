# Contabilidad del proveedor: recuperación E2E sintética (14 de noviembre de 2026)

## Problema

El guard de Odyssey reservaba 0,25 USD por llamada real a OpenAI, pero no registraba liquidaciones tras recibir una respuesta. Se agotó el margen conservador de 7 USD por reservas, no por gasto facturado demostrado.

**El presupuesto incremental autorizado permanece en 7 USD**; no se borra ni modifica ninguna reserva anterior.

## Liquidación desde la respuesta

El guard captura el uso comunicado por OpenAI en SDK Responses.create y urllib.request.urlopen. Exige modelo conocido, input_tokens, cached_input_tokens y output_tokens completos. Usa las tarifas oficiales por millón de tokens vigentes el 14/11/2026 y un **10 % adicional** conservador; redondea hacia arriba al microdólar. Tarifa Luna: entrada 0,20 USD, caché 0,02 USD, salida 1,20 USD. Sol: entrada 4,00 USD, caché 0,40 USD, salida 20,00 USD. No calcula el tramo largo de Sol ni cobra como texto herramientas no tarifadas.

Fuentes oficiales: https://developers.openai.com/api/docs/models/gpt-5.6-luna y https://developers.openai.com/api/docs/models/gpt-5.6-sol . La promoción de Sol termina el 30/11/2026: no deben usarse sus precios promocionales tras esa fecha sin comprobarlos de nuevo.

Bajo el mismo lock que las reservas, escribe un evento nuevo de tipo settled con uso y modelo. Nunca cambia eventos previos. Si faltan datos verificables, la llamada falla antes de devolver respuesta, se utiliza modalidad desconocida o el coste excede la reserva, permanece retenida la totalidad de 0,25 USD. El cap autorizado sigue protegiendo cada nueva llamada.

**Un coste calculado no es una factura definitiva de OpenAI.** Los importes de liquidación constituyen cotas superiores basadas en el consumo registrado y las tarifas oficiales, no un extracto de cobros.

## Conciliación de reservas históricas

El reconciliador tests/recovery_provider_guard/reconcile.py inspecciona únicamente la base de n8n CLEANROOM, en modo lectura. Para atribuir una respuesta a una reserva exige que la marca UTC del archivo caiga dentro de una única ejecución de n8n y que el número de reservas de dicha ejecución coincida exactamente con el número de usos de modelo registrados. Empareja ambas secuencias en orden y conserva como evidencia el identificador de ejecución, la posición, un SHA-256 del registro, modelo, tokens y response_id si existe.

La prueba de solo lectura produjo: **23 reservas coincidentes de 5,75 USD retenidos; coste calculado conservador de 0,105700 USD; cero ejecuciones ambiguas**. Las dos reservas antiguas números 3 y 4, que suman 0,50 USD, no tienen evidencia n8n suficiente y no se deben liberar. La reserva número 1 ya estaba liquidada por cero dólares.

Ejecutar sin --apply es solo lectura:

PYTHONPATH=. python3 -m tests.recovery_provider_guard.reconcile --ledger /home/ragdehl/.local/state/odyssey/cleanroom-20261113/receipts --db /home/ragdehl/.local/state/odyssey/cleanroom-20261113/n8n/database.sqlite

La opción --apply añade únicamente eventos justificados de forma atómica e idempotente. No debe utilizarse con otras cuentas o entornos.

## Pruebas

PYTHONPATH=. python3 -m unittest tests.recovery_provider_guard.test_guard tests.recovery_provider_guard.test_settlements -q

Incluye rechazo por presupuesto, liquidación SDK y urllib, importe conservador, falta de respuesta/uso, fallo de proveedor, doble liquidación, precio desconocido y conciliación de una base SQLite temporal.

## Resultado aplicado

El 14/11/2026 a las 13:54 CET, la conciliación añadió exactamente **23 eventos settled**. El ledger quedó en **50 eventos: 26 reservas y 24 liquidaciones** (incluida la preflight de USD 0). Los costes liquidados por uso observado ascienden a **0,105700 USD como cota superior conservadora**; quedan **0,500000 USD retenidos** sin evidencia y **6,394300 USD de margen** dentro de los 7 USD autorizados. No se borró ninguna reserva histórica. La segunda ejecución con --apply añadió **0** eventos, verificando idempotencia. Los 23 tests focalizados de contabilidad pasaron.
