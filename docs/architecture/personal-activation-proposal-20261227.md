# Propuesta: activación personal de Mnemósine y push real (27/12/2026, no ejecutada)

Estado: **solo una propuesta**. Mnemósine no está activada en ninguna cuenta real. El servicio B de DEV
sigue sin acceso externo. Cada paso necesita la aprobación explícita de Edgar.

## Punto de partida

- DEV personal: `990376f1`. El Web Push de recordatorios está activo desde el 25/12 (VAPID fuera del
  repositorio). Esta versión no incluye Mnemósine.
- `dev` (`4fa545da`) incluye ya lo siguiente: Mnemósine (O1 y O2), el motor B, el edge con mapping de
  principales y el push por cuenta. Ninguno de estos componentes se activa sin su variable o su lista:
  - `ODYSSEY_AGENT_ACTIVATIONS` sigue apagado;
  - sin `ODYSSEY_PRINCIPAL_ROUTES`, el edge funciona como hoy.
- Servicio B de DEV: solo loopback y con tres cuentas sintéticas (`docs/infrastructure/dev-shared-engine-b.md`).

## Pasos propuestos (en orden, cada uno con su propio rollback)

1. **Desplegar `dev` en DEV personal sin activar nada.** Se hace con el smoke y el backup habituales.
   Comprobaciones:
   - salud y procedencia;
   - los recordatorios siguen llegando por push. Edgar lo confirma en Android; no se simula;
   - `mnemosyne_state` indica `executor: false`.
   El cambio del arranque de push pasa ahora por `EngineSettings.push`, con los mismos valores de entorno.
   Rollback: `deploy/remrefs-20261227-dev`.
2. **Ejecutor de Mnemósine en DEV personal.** Requiere poner `ODYSSEY_AGENT_ACTIVATIONS=1` en la unidad
   personal. Antes se presenta el diff y se pide autorización. Mientras Edgar no active el control,
   no ocurre nada: el opt-in viene apagado por defecto y la primera activación solo fija una línea base,
   sin enviar mensajes.
3. **Opt-in de Edgar desde la interfaz**, con el slider de frecuencia, el tope semanal y el push. El
   push solo actúa sobre dispositivos que Edgar haya suscrito con su propio gesto. El aviso tiene
   texto fijo («Mnemósine te ha escrito») y no expone contenido.
4. **Observación de una semana:**
   - mensajes recibidos frente a silencios, con sus explicaciones;
   - coste de cada ejecución (`runs[].cost_usd`);
   - seguimientos aplazados;
   - posibles atribuciones erróneas.
   Cualquier fallo real se añade a `tests/regression`.

## Pruebas finales preparadas

- `experiments/multiuser_poc/b_dev_e2e.py`: aislamiento de B extremo a extremo en loopback. Es repetible.
- `experiments/multiuser_poc/mnemosyne_push_pilot.py`: avisos de Mnemósine por cuenta con push
  grabado, sobre una copia sintética nueva.
- `experiments/mnemosyne_pilot/pilot.py` (P1) y `tests/regression/cases/mnemosyne-answer.json` (P2),
  con el runner real.
- Tests offline: `test_mnemosyne.py`, `test_mnemosyne_executor.py`, `test_shared_engine_push.py`,
  `test_edge_account_routes.py`, `test_web_push.py`.
- Recepción real en Android de un recordatorio y de un aviso de Mnemósine. **La hace Edgar**; no se
  simula.

## Fuera de esta propuesta (decisiones aparte)

- Exponer el edge B o cualquier cuenta de terceros: requiere Cloudflare Access real, rutas públicas y
  una campaña física.
- Mover la cuenta personal al motor B.
- Activar el servicio B al arranque (`systemctl --user enable`).
