# Plan mínimo: cuenta personal al motor compartido B (27/12/2026, sin ejecutar)

**Objetivo fijado por Edgar (27/12):** un único SharedEngine B para todas las cuentas, incluida la
personal, sin tratamiento especial. La separación actual entre el runtime personal y el motor B es
solo una medida de seguridad durante la transición. No se mantendrán dos motores permanentes.

**Esta fase:** solo plan y pruebas con datos sintéticos. No se ha copiado ni migrado ningún dato
personal. Cloudflare, PROD y el acceso externo no se han tocado.

## 1. Hallazgo principal: los datos no se mueven

El runtime personal y B construyen la cuenta con el mismo `build_runtime(AccountSettings, SharedEngine)`.
La disposición personal ya es la de una cuenta B:

- `/data/odyssey-dev/vault`, `runtime` y `state`;
- `pending` dentro de `state`.

El estado de la cuenta se identifica por el actor autenticado, es decir, el id estable de DEV. No
depende de `ODYSSEY_ACTOR=odyssey-dev`. Por eso migrar consiste en **abrir las mismas raíces desde
B**, no en copiar ni convertir datos. El rollback es volver a abrirlas con el runtime personal.

Prueba sintética: `tests/runtime/test_personal_layout_in_b.py`.

1. Lo que deja el runtime personal se abre después en B sin mover nada: nota, conversación,
   recordatorio, dispositivo push y opt-in de Mnemósine.
2. El recordatorio vencido se envía una sola vez sin ninguna petición previa.
3. B escribe en la misma bóveda y no borra nada.

## 2. Inventario y compatibilidad real

| Elemento (personal hoy) | En B | Estado |
|---|---|---|
| Bóveda git `vault/` | misma raíz | compatible (test) |
| Índices `runtime/context.sqlite3` (WAL) y eventos de refresco | `runtime_root` = mismo directorio; se reutilizan | compatible; `runtime/` también guarda copias de rollback y cleanrooms sin relación (limpieza aparte, con autorización) |
| Caché de embeddings | nivel motor (`ODYSSEY_EMBEDDING_CACHE`), un único modelo para todas las cuentas | compatible |
| Cola `operation-queue.sqlite3`, `pending/` | `state_root` | mismo código; falta un ensayo de reanudación con trabajo pendiente |
| Conversaciones e hilos `state/conversations/<hash del actor>` | mismo actor, mismo hash | compatible (test) |
| Recordatorios `reminders.sqlite3` y notas-recordatorio | `reminder_notes=True` en B | compatible (test) |
| Push `push.sqlite3`: suscripciones, entregas y deduplicación | por cuenta, en su propio estado | compatible (test). El móvil de Edgar no tiene que volver a suscribirse si se usa la misma clave VAPID |
| Emisor de recordatorios | se ejecuta en la composición | **gap encontrado y corregido**: B creaba las composiciones en la primera petición, así que tras un reinicio no se enviaban los recordatorios vencidos. Reproducido en el servicio B de DEV con una cuenta sintética (0 envíos); con `--eager`, 1 envío cada uno sin peticiones. El fix es 256e7d7b |
| Mnemósine (estado, opt-in, hilos) | por cuenta (`account_actor`) | compatible (test). **Falta**: el ejecutor periódico en `accounts.main`, que hoy se niega a arrancar con `ODYSSEY_AGENT_ACTIVATIONS=1` |
| Hefesto/Forge (`schemas/`, `user-schema/`, borradores, simulaciones, trabajos de backfill y retrospección) | `state_root`, por espacio | mismo código; **sin ensayo en B todavía** |
| Olimpo/delegación, Iris, agente único, undo | dentro de la composición; el dispatcher cubre todas las llamadas del servidor | compatible por construcción (verificado: todas las llamadas de `server.py` están en `DISPATCHED`) |
| SELF y vínculos (`self-bindings.json`, `dev-actor.json`) | mismo actor | compatible |
| Identidad: el edge en proceso (28784) verifica Access y asigna **a cualquier** usuario de Access el id estable de DEV. n8n (28780) inyecta el mismo id | edge con lista de rutas: `{issuer del equipo Access, subject de Edgar, actor = id estable}`; cualquier otro principal recibe 401 | requiere el `subject` de Access de Edgar (se obtiene con su propio inicio de sesión) y decidir qué camino sigue n8n |
| Push real (clave VAPID en `~/.config/odyssey/secrets`) | B solo ofrece `--push off\|record` | **falta**: `--push http`, que lea la misma clave en el motor |
| `ODYSSEY_OBSERVABILITY_MODE=deep`, `TZ` | entorno de la unidad B | hay que añadirlos a la unidad |
| `state/public-edge.env` (configuración del edge) | lo lee el edge | debe seguir inaccesible para el motor |
| Registro: solo existen las clases `demo` y `guest`, dentro de una base | | **falta**: una clase `member` (cuenta real, sin trato especial) y una raíz explícita por cuenta (la personal vive fuera de la base sintética) |
| Uso simultáneo de las mismas raíces por dos procesos | | **riesgo**: dos colas y dos escritores git. Propuesta: lock exclusivo (`flock`) en `state_root` al construir la composición, para que el segundo proceso falle cerrado |
| RAM | personal 619 MB + B 754 MB | un solo proceso: unos 0,6 GB menos |
| Concurrencia | la cuenta personal comparte `request_slots` con las sintéticas | medir; sin prioridad especial |

## 3. Pasos (cada uno reversible y sujeto a aprobación)

**M0. Código, solo sintético.** Una rama con los siguientes cambios:
- registro con la clase `member` y raíz explícita;
- `flock` por raíz de estado;
- `accounts.main --push http` y el ejecutor de Mnemósine detrás de `ODYSSEY_AGENT_ACTIVATIONS`;
- edge en proceso con la lista de rutas.

Cada cambio lleva sus tests, incluidos ensayos de Hefesto, de reanudación de la cola y de undo sobre una disposición de tipo personal.

**M1. Ensayo en DEV con datos sintéticos.**
1. Arrancar la unidad personal real (`python -m odyssey_runtime`) sobre una raíz sintética creada con el script de fixtures de DEV.
2. Generar estado por los flujos reales.
3. Pararla y abrir la raíz en B.
4. Ejecutar `b_dev_e2e.py`.
5. Hacer el rollback (volver a abrirla con el runtime personal) y verificar.

Sin datos personales.

**M2. Corte (necesita tu aprobación).**
1. Backup y smoke.
2. Parar `odyssey-dev-runtime.service`.
3. Añadir la entrada `member` de Edgar con raíz `/data/odyssey-dev`.
4. Abrir en la unidad B esas rutas, manteniendo inaccesibles PROD, los secretos (salvo la clave VAPID) y `public-edge.env`.
5. Dar a la identidad el camino elegido.
6. Arrancar B y verificar: salud, procedencia, recordatorios y, en Android, la recepción, que hace Edgar.

**M3. Rollback (en cualquier momento).** Parar B, quitar la entrada de Edgar y arrancar la unidad
personal. Los formatos no cambian porque el código es el mismo commit.

**M4. Retirada (tras un periodo de prueba).** Desactivar la unidad personal y quedarse con un único
motor. El edge en proceso pasa a servir a todas las cuentas por la lista de rutas.

## 4. Decisiones pendientes

1. **Camino de identidad.** Hay dos opciones:
   - n8n apunta a B con el id inyectado, como hoy, sin cambiar Cloudflare;
   - el edge Python verifica Access y aplica la lista de rutas, que es la opción fail-closed y la necesaria para tener terceros.
2. **Cuándo hacer M0 y M1, y quién revisa el diff antes de M2.**
3. **Prioridad y número de slots por cuenta.**
