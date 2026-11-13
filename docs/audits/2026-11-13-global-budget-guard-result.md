# Barrera global de presupuesto para runtime Oct 1 — resultado

Fecha: 2026-11-13
Rama: `recovery/pre-router-mvp-20261113`
HEAD examinado: `3a2ee4954e76faca8dd310f2141f68a70aea9ff3`

## Estado observado antes de esta implementación

**BLOCKED en el examen inicial; no se hizo llamada de producto.** En ese momento no había una barrera global verificable y no se había modificado código ejecutable ni el ledger.

## Evidencia de transporte

El planner original crea un `OpenAI` con `max_retries=PLANNER_AUTOMATIC_RETRIES` y llama a `responses.create` en `odyssey_core/request_planning.py`. El writer, el contextual reasoner, el selector de facts, el selector de conjuntos semánticos y el clasificador de aclaraciones construyen sus propias peticiones Responses API y llaman directamente a `urllib.request.urlopen` en módulos separados. Composition instala varios de esos providers en el runtime. Por ello no basta con asegurar solamente el planner: una llamada posterior puede volver a usar proveedor por cualquiera de los adaptadores urllib.

El ledger atómico conocido está implementado como módulo JavaScript fuera de este checkout. No hay en esta rama un adapter compartido para invocarlo desde Python ni una única función Python de transporte. Añadir una barrera en los dos puntos conocidos (SDK y urllib) no demuestra cobertura si quedan transportes o clientes HTTP internos sin interceptar. Monkeypatch global no se considera evidencia suficiente de cobertura.

## Pruebas y presupuesto

- Pruebas offline de la barrera: **no ejecutadas**, porque no se implementó una barrera cuyo alcance y límites fueran demostrables.
- Llamadas a proveedor en esta tarea: **0**.
- Reservas nuevas: **0**; settlements nuevos: **0**.
- No se alteró ninguna reserva anterior. Se conserva el saldo conservador previamente registrado: USD 1.25 máximo disponible dentro del límite incremental de USD 2, considerando inciertas las dos reservas pendientes.
- No se intentó el webhook, no hubo requestId, no se escribió Markdown y no hay lectura ni replay de producto.

## Recomendación concreta

Antes de habilitar el gasto, incorporar una única función de transporte Python, invocada explícitamente por cada provider activo (SDK y urllib), que en modo sintético: (a) reserve mediante el ledger existente antes de egress; (b) use una reserva distinta por intento y nunca la libere tras resultado incierto; (c) aplique un allowlist explícito de modelos y máximos de tokens de entrada/salida cuyo coste máximo quede bajo USD 0.25; (d) desactive retries en SDK y transporte; y (e) falle al arrancar si algún provider configurado no usa esa función. Probar el punto común con dobles de transporte y pruebas concurrentes contra un ledger temporal. Mantener el modo desactivado para ejecución normal. Solo después de verificar todos los providers instalados por composition se puede habilitar una tentativa real.

## Actualización: barrera sintética implementada

En esta misma rama, el proceso de arranque `odyssey_runtime.__main__` instala `tests/recovery_provider_guard/guard.py` solo con `ODYSSEY_SYNTHETIC_PROVIDER_GUARD=1`; el modo normal queda inactivo. El guard cubre `OpenAI.responses.create` y `urllib.request.urlopen` hacia `POST https://api.openai.com/v1/responses`, reserva USD 0.25 en el ledger indicado explícitamente por variables de entorno y bloquea antes del transporte ante autorización, payload o presupuesto inválido. Limita el ledger a cinco intentos totales, allowlist de modelos, `max_output_tokens <= 4096` y request de hasta 256 KB. No escribe en el ledger real ni liquida reservas inciertas.

Pruebas: `python -m unittest -v tests.recovery_provider_guard.test_guard` — **5/5 PASS**; `py_compile` y `git diff --check` PASS. Son pruebas offline con transports fake y ledger temporal; no prueban E2E ni hacen llamadas reales al proveedor. No se ejecutó OpenAI real ni se reservaron fondos reales.
