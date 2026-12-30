# Activación periódica de agentes personales (fase 5): diseño para revisión

Estado 24/12: **diseño y prototipo puro**, rama `feat/olimpo-autonomy-design-20261224`. No hay planificador, ejecutor ni cambio de prompt. Nada está desplegado ni activado. Este documento amplía el §11 de [agent-capabilities](agent-capabilities.md) (ajustes como preferencias, no autorizaciones).

## 1. Qué se propone
Un agente personal puede «despertarse» según un calendario que la persona elige y escribirle en su propio hilo. Es una activación por agente, opt-in y desactivada por defecto. Cada activación es **un solo turno acotado** del mismo agente, con sus permisos actuales:
- puede leer lo que ya tiene concedido;
- puede consultar a Iris;
- puede proponer (las tareas y notas, por Hermes y con confirmación).

Nunca encadena turnos, nunca llama a otro agente que actúe por su cuenta, y puede decidir no escribir.

## 2. Tres formas de activación (y cuál va primero)
| Disparador | Qué es | Estado |
|---|---|---|
| **Chat** | La persona escribe al agente | Existe (fases 2–4) |
| **Tiempo** | Un calendario (días, hora, zona horaria) con el motor de recurrencia de los recordatorios | **Primer caso**: prototipo `agent_activation.plan` |
| **Condiciones de datos** | Algo cambia en los datos (p. ej., «tres días sin práctica») | **Después**. Propuesta: no hay motor de condiciones aparte; en una activación por tiempo, el agente lee con sus permisos y decide si hay algo que decir («silencio» es un resultado válido). Un disparador por condiciones tipadas de Core (tarea vencida, recordatorio no atendido) solo se diseñaría con un caso real que lo necesite |

**Caso genérico inicial:** mentor o seguimiento de un objetivo (p. ej., «Mentora de piano», dos veces por semana a las 19:00). No hay arquitectura por caso: cualquier agente con la capacidad concedida usa el mismo mecanismo.

## 3. Reglas de planificación (implementadas en el prototipo puro, `odyssey_runtime/agent_activation.py`)
- **Opt-in:** sin preferencias o con `enabled: false` no se planifica nada.
- **Calendario:** se reutiliza `temporal_engine` (el subconjunto RFC 5545 de los recordatorios). Se conserva la hora local de la persona en su zona horaria, también con los cambios de hora.
- **Límites:**
  - una activación al día como máximo;
  - `max_runs_per_week` entre 0 y 14 (por defecto 2), acotado por el límite consentido del permiso (`grant_max_per_week`): el ajuste puede bajarlo, nunca subirlo.
- **No molestar** (por defecto 22:00–08:00): una ocurrencia dentro de esa franja se omite y queda registrada con su motivo.
- **Pausa** (`paused_until`): las ocurrencias anteriores a esa fecha se omiten.
- **Presupuesto mensual por agente:** antes de ejecutar, si lo gastado ese mes más el coste esperado supera el máximo, la ocurrencia se omite. Es un límite de producto de la persona, calculado con las métricas de coste por mensaje que ya existen. No sustituye los límites nativos del proveedor, que siguen mandando. Un rechazo económico detiene la ejecución.
- **Recuperación tras una caída:**
  - una ocurrencia perdida solo se recupera dentro de una gracia de 2 h, y nunca en horas de no molestar;
  - fuera de esa gracia no se ejecuta;
  - nunca hay ráfagas: como mucho una ocurrencia debida a la vez, y las anteriores quedan como `superseded`.
- **Idempotencia:** la clave es `activation:<agent_id>:<instante local ISO>`. Un ejecutor reclamaría cada clave una sola vez, con una fila única en SQLite antes de llamar al modelo. Una clave ya registrada aparece como `done` y nunca vuelve a estar debida.
- Cada ocurrencia sale con su estado (`due`, `scheduled`, `done` o `skipped`) y su motivo (`paused`, `quiet_hours`, `limit_day`, `limit_week`, `budget`, `missed_quiet` o `superseded`). La ficha lo muestra tal cual.

Pruebas sintéticas: `tests/runtime/test_agent_activation.py` (7). Cubren lo desactivado por defecto, la zona horaria y el cambio de hora, horas tranquilas, pausa, límites, presupuesto mensual, recuperación y claves.

## 4. Ejecución (diseñada, **no construida**)
- **Ejecutor:** un hilo del runtime de DEV, con un interruptor global `ODYSSEY_AGENT_ACTIVATIONS` desactivado por defecto.
  - Cada 60 s recorre los agentes con activación activada de cada cuenta y llama a `plan`.
  - Reclama la ocurrencia `due` y ejecuta un turno, con concurrencia 1.
  - No hace falta un timer de systemd ni una infraestructura nueva. Se reutiliza el motor de recurrencia y el patrón de estados por disparo de `reminder_fires`, en una tabla nueva `agent_activation_runs`: `workspace`, `agent_id`, `key`, `state`, `started_at`, `finished_at`, `cost_usd`, `outcome`.
- **Turno de activación:** lo construye `agent_chat` como un turno normal, pero sin `user_message` y con `trigger: {kind: "schedule", at, previous_run}`.
  - La respuesta se añade al hilo como mensaje del agente, marcado como «por su cuenta».
  - Las propuestas quedan pendientes, como en el chat.
  - Pendiente de decidir (D3): si en una activación las capacidades autónomas existentes, como los recordatorios, se ejecutan o pasan a ser propuesta.
- **Aislamiento:** el turno corre con la identidad de la cuenta dueña del agente. Solo usa sus permisos y su estado; nunca lee ni escribe en otra cuenta.
- **Registro:** cada activación queda en `agent_activation_runs` y en el journal del agente (`activations`, las últimas N), con su coste, su duración y su resultado (`message`, `silent`, `proposal`, `skipped:<motivo>`, `error`). Se ve en la ficha («Registro»).
- **Notificación:** dentro de la app, el hilo queda marcado como no leído y, si la app está abierta, se usa el aviso del navegador que ya usan los recordatorios. Con la app cerrada no llega nada hasta que exista Web Push (D4). ntfy es solo de operación y no se usa para esto.

## 5. Controles en la ficha (maqueta: [agent-autonomy-mockup.html](agent-autonomy-mockup.html))
- **«Actuar por su cuenta»**, desactivado por defecto. Al activarlo aparece un consentimiento explícito: qué hará, el máximo semanal, que puede no escribir, y que guardar algo pasa por Hermes con confirmación. Se registra como permiso nuevo `agent.scheduled_activation` (modo `on`, límite `max_per_week`), incluido en el `permissions_digest`.
- **Ajustes** (preferencias §11, sin consentimiento al cambiarlos dentro del rango): días, hora, como mucho N por semana (hasta el límite consentido), no molestar, pausa (1 día, 1 o 2 semanas) y gasto máximo al mes. Cada cambio queda en el historial y se puede volver a los valores por defecto.
- **Vista previa de 14 días** con el estado y el motivo de cada ocurrencia, y una estimación de activaciones y coste al mes.
- **Gaia** puede proponer, según la función del agente, un calendario inicial (p. ej., mentor: dos tardes por semana). Solo lo propone: activarlo siempre es una acción de la persona.

## 6. Tiempos y costes (medidos y simulados)
- **Medidos hoy** con el agente personal real y datos sintéticos:
  - turno sin herramientas: 0,0001–0,0003 USD y 3–6 s;
  - turno con consulta a Iris real: unos 0,0002 USD del agente más 0,0002–0,0004 USD de Iris, y 5–7 s.
- **Simulación de enero de 2027** con el planificador real, una caída de 5 h y un coste de 0,0003–0,0015 USD por activación:

| Perfil | Activaciones/mes | USD/mes |
|---|---|---|
| Mentor lu+ju 19:00, máx. 2/sem | 7 (una perdida por la caída) | 0,002–0,011 |
| Seguimiento diario 08:30, máx. 5/sem | 23 (8 omitidas por límite) | 0,007–0,035 |
| Resumen semanal do 10:00 | 5 | 0,002–0,008 |

## 7. Decisiones pendientes (de Edgar)
- **D1. Forma del permiso:** ¿capacidad nueva `agent.scheduled_activation`, con consentimiento y límite semanal (propuesta), o solo un ajuste?
- **D2. Límite del permiso:** máximo semanal consentido por defecto de 3, con un máximo de plataforma de 14. Valor por defecto del ajuste: 2.
- **D3. Efectos dentro de una activación:**
  - propuesta: en la primera versión, todo lo que cambie datos queda como propuesta, incluso con permisos autónomos de recordatorios;
  - Iris sí se consulta, porque solo lee.
- **D4. Notificaciones con la app cerrada:** ¿Web Push (service worker, claves VAPID, suscripción por dispositivo) o solo dentro de la app en la primera versión?
- **D5. Presupuesto por agente:** ¿mostrarlo (propuesta: 0,05 USD/mes por defecto) o dejar solo los límites de frecuencia? No es un guard propio del proveedor: es una preferencia de producto.
- **D6. Recuperación:** ¿una gracia de 2 h y nunca en horas de no molestar, o no recuperar nunca?
- **D7. Condiciones de datos:** ¿se acepta que en la primera versión las evalúe el propio agente en su activación por tiempo, y que «silencio» sea un resultado válido?
- **D8. Cambio de prompt del agente personal:** hará falta un párrafo de contrato para `trigger`: qué hacer cuando nadie le ha escrito, cuándo callar y cuándo no repetirse. Se diseñará con la skill de prompts y se probará en el piloto. El prompt de Hermes no se toca.

## 8. Plan de piloto (antes de cualquier ejecución periódica real)
1. **P0, offline (hecho):** el planificador puro y sus 7 pruebas, la simulación de un mes y la maqueta comprobada en Chromium.
2. **P1, contrato del turno de activación:**
   - el agente personal real en live, con datos sintéticos aislados y Iris real;
   - 3 perfiles (mentor, seguimiento diario, resumen semanal) × 3 situaciones (hay progreso, no hay progreso, ya escribió hace poco);
   - se mide cuándo escribe, cuándo calla, si hay repetición, si respeta los permisos y si las propuestas pasan por Hermes;
   - unas 9–18 llamadas, con un coste estimado inferior a 0,02 USD y unos 2 minutos.
3. **P2, ejecutor con reloj simulado:**
   - el hilo ejecutor sobre un runtime aislado, con `ODYSSEY_TEST_CLOCK_NOW` avanzando una semana simulada;
   - se comprueba que la reclamación es única con dos ejecutores a la vez, la caída y la recuperación, la pausa, el no molestar, el presupuesto, el registro y la marca de no leído;
   - el modelo es real solo en 2–3 turnos (menos de 0,01 USD) y el resto se simula;
   - unos 10 minutos de reloj real.
4. **P3, DEV:** solo tras revisión, con el interruptor global activado y un único agente sintético de prueba, no la cuenta de Edgar, durante 48 h con un máximo de 1 activación al día. Coste inferior a 0,01 USD. Revisión de los registros antes de abrirlo a nadie.

**Coste total estimado** de P1 a P3: menos de 0,05 USD. En cualquier fase, un rechazo económico detiene el piloto y los resultados afectados se marcan como no evaluables.
