# Recordatorios, recurrencias y Tasks recurrentes con modelo real (19/12/2026)

Autorización del usuario del 19/12: pruebas con modelo real y datos sintéticos de recordatorios, y deploy en DEV si los resultados son satisfactorios.

## Configuración

| Parámetro | Valor |
|---|---|
| Código | rama `feat/temporal-reminders-20261219` (prompt final en el commit de esta evidencia) |
| Runner | runtime real (cola, Core, almacén de recordatorios e índices) más edge, sobre una bóveda sintética nueva; clave aportada por `odyssey-api` sin exponerla |
| Planificador | agente único (`ODYSSEY_WRITE_PLANNER=single_agent`), `gpt-6-luna` |
| Esquema | NoteSchema de producto de la rama, porque los roles de recurrencia están ahí |
| Fixtures | Alex Test (SELF); Ana Navas (`birth_date` 1990-03-31); Quique Marín (solo el fact «cumpleaños el 12 de mayo»); Task «Informe anual» (plazo 22/12); Task semanal «Regar las plantas» (lunes); Event «Dentista» |
| Reloj | real (19/12/2026, Europe/Paris) |
| Uso | 97 llamadas del agente: 2,13 M tokens de entrada (2,00 M en caché) y 66,6 k de salida. El runtime no registró una estimación de coste para estas llamadas y no se calcula ninguna. |

La evidencia compacta está en `evidence/`: mensaje, respuesta, notas cambiadas y estado de los recordatorios por caso.

## Batería final (`final-*`, prompt final)

| Caso | Mensaje | Resultado |
|---|---|---|
| R1 | Recuérdame mañana a las 9 llamar al taller. | ✅ Recordatorio absoluto el 20/12 a las 09:00; sin notas |
| R2 | Avísame un día antes y una hora antes de la fecha límite del informe anual. | ✅ Ancla `deadline_at` de la Task; offsets `-P1D` y `-PT1H` |
| R3 | Recuérdame cada año el cumpleaños de Ana Navas a las 9, y también un mes antes. | ✅ Ancla `birth_date` a las 09:00, repetición anual, offsets `PT0S` y `-P1M`; próximo aviso el 28/02 (el mes se acota al último día); sin notas nuevas |
| R4 | Recuérdame felicitar a Quique Marín por su cumpleaños a las 10. | ✅ Sin `birth_date`: recordatorio absoluto anual el 12/05 a las 10:00, a partir del fact; no inventa el año |
| R5 | …el alquiler el último día de cada mes a las 8. | ✅ `monthly` con `month_day: -1` |
| R6 | …revisión de equipo el último viernes de cada mes a las 17:00. | ✅ `monthly` con `ordinal: -1` y `fr` (25/12) |
| R7 | Cambia el recordatorio de llamar al taller para las 11. | ✅ `update` del recordatorio existente, sin duplicarlo |
| R8 | Cancela el recordatorio del alquiler. | ✅ `cancel` |
| R9 | Recuérdame una cosa. | ✅ Aclaración, sin efectos |
| T2 | Ya he regado las plantas esta semana. | ⚠️ Fact en SELF; no completa la ocurrencia (ver límites) |
| T3 | He completado la tarea Regar las plantas de esta semana. | ✅ `completed_occurrences: ["2026-12-14"]`; `status` sigue `pending`; la ocurrencia siguiente (21/12) queda abierta |
| Z1 | Mi clase de yoga es cada martes a las 19:00 hora de Madrid, empezando el 5 de enero de 2027. | ✅ Una sola nota Event, semanal los martes, con `time_zone: Europe/Madrid` |
| W1 | Ana Navas se ha mudado a Valencia. | ✅ Escritura ordinaria, sin recurrencia ni recordatorio |
| W2 | El dentista se ha movido al 24 de diciembre a las 10:00. | ✅ Mueve `start_date` y `start_at`, sin recurrencia. Comportamiento previo: `end_at` se queda en el 23/12 |

## T1: Task recurrente sin fecha de inicio explícita («Tengo que sacar la basura cada lunes a las 20:00.»)

| Variante | Ejecuciones | Resultado |
|---|---|---|
| Primera pasada, en la misma conversación que los recordatorios | 1 | Recordatorio en lugar de Task (efecto del contexto de la conversación) |
| Conversación nueva, sin cambios | 1 | Task semanal sin primera fecha, así que no se ve en la agenda |
| + descripción de esquema «also needs that first date» | 3 | Fact en SELF (la frase empujaba a abstenerse) |
| + descripción en positivo («that date holds the first occurrence») | 3 | 2 Tasks sin fecha; 1 reutiliza la Task existente sin duplicarla |
| + línea genérica en el prompt (la nota que se repite es una sola nota: regla en `recurrence_*` y primera ocurrencia en sus fechas, la siguiente desde la hora de referencia si el mensaje no la da) | 3 | ✅ 3/3: una Task, semanal los lunes, `planned_start_at` 21/12 20:00 |

Después del cambio de prompt se repitió la batería completa (tabla anterior) sin regresiones en los recordatorios ni en las escrituras ordinarias.

## Smoke de UI con el runtime real (Chromium, 390 px)

- La vista Tasks muestra «Ocurrencia del 2026-12-21 · Planificada … · Completar esta».
- El clic escribe `completed_occurrences: ["2026-12-14", "2026-12-21"]` con la edición protegida por revisión. La lista pasa a la ocurrencia del 28/12 y la serie no se cierra.
- El panel de recordatorios muestra «Según Fecha de nacimiento de Ana Navas» y «Según Fecha límite de Informe anual».
- Después se humanizaron los textos de offsets y reglas («1 mes antes», «Cada mes (último viernes)»), cubiertos por test JS.

## Hallazgos corregidos en esta fase

- **Recordatorio aplicado mostrado como error.** La presentación devolvía `kind=cannot_answer`, que la UI trata como error. Ahora es `acknowledgement` («Hecho»), comprobado con la respuesta real de R1.
- **Detalles de redacción** de los offsets y las reglas en el panel.

## Límites observados (sin corregir)

- **T2:** si el mensaje no nombra la tarea («Ya he regado las plantas esta semana»), el agente guarda un fact en SELF en lugar de completar la ocurrencia. No es propio de las series: sería reconocer que el mensaje completa una Task existente. No se añaden reglas por frase.
- **W2:** al mover un evento no se ajusta `end_at`. Comportamiento previo, ajeno a este cambio.
- **Historial Git** marcado como `FAILED` en estas ejecuciones: la bóveda sintética no es un repositorio Git. En DEV sí lo es.
- **Workflow n8n** (solo rollback en DEV): su presentación no conoce la acción `reminder` y mostraría «no se pudo responder».

## Deploy en DEV (19/12): intento y rollback

**Primer intento (`ed8f6d83`).** El operador se detuvo antes de desplegar: `reminders.js` no figuraba en el inventario de rutas de DEV. Se añadió (`da0368bc`).

**Segundo intento (`da0368bc`).** Desplegado, con `runtime_health=healthy`, pero `public_route_provenance=DRIFT`. El filtro de rutas del túnel Cloudflare de DEV se construye a partir del mismo inventario y no deja pasar `reminders.js`. En la URL pública, `app.js` no habría cargado su grafo de módulos.

Cambiar el túnel es una mutación de Cloudflare que exige autorización propia (`odyssey_dev_public_routes.py update --authorized-dev-change`). Por eso se hizo rollback inmediato:
- `deploy/calendar-agenda-20261219` @ `4eff3857`;
- esquema de workspace restaurado desde `/data/odyssey-dev/runtime/rollback-temporal-reminders-20261219/note-schema.json.pre-temporal`, con el mismo sha256 que antes del deploy;
- n8n parado;
- estado final: `runtime_health=healthy`, `public_route_provenance=MATCH`.

**Qué quedó.**
- `state/reminders.sqlite3` vacío (0 recordatorios, 0 avisos), creado durante el deploy; no se borró.
- Copia del esquema ya actualizado: `note-schema.json.post-temporal-da0368bc`.

**Preparado en la rama (`bf63461e`).**
- `POST /api/reminders` añadido al inventario.
- Webhook equivalente en el workflow n8n de rollback, que solo comprueba nombres de campo por operación y tamaño, como el edge.
- Verificado con el render real de n8n 2.33.7 (sin red) más la comprobación de inventario del operador.

**Para desplegar falta**, con autorización:
1. `scripts/odyssey_dev_public_routes.py update --authorized-dev-change`. Añade `reminders.js` y `reminders` a la expresión del túnel: `…|calendar-client\.js|reminders\.js|…|calendar|reminders|insights)$`.
2. Deploy desde `bf63461e` o posterior.
3. Parar n8n.

Rollback: el del apartado anterior más `update` con el inventario de `4eff3857`.

## Deploy en DEV completado (19/12, autorizado)

1. **Túnel Cloudflare de DEV**, v26 → v27, con `odyssey_dev_public_routes.py update --authorized-dev-change`. Solo cambió la expresión de rutas de la entrada DEV: se añadieron `reminders.js` y `reminders`. El propio script comprobó que la entrada de PROD y la app de Access no habían cambiado.
2. **Deploy** de `deploy/temporal-reminders-20261219` @ `9581e954`, con n8n parado después.
3. **Estado final:**
   - `runtime_health=healthy`, `public_route_provenance=MATCH`, `checkout_clean=yes`;
   - el esquema de workspace recibió las propiedades de recurrencia y `time_zone` en Event y Task, y `completed_occurrences` en Task;
   - regresión en el checkout desplegado: 1894 pasan en Python y 199 en JS.
4. **Autenticación intacta:**
   - sin credenciales, todas las rutas públicas, `reminders.js` y `POST /api/reminders` incluidos, redirigen a Access (302);
   - el edge local responde 401 sin JWT.

**Rollback:**
1. `git switch deploy/calendar-agenda-20261219 && scripts/odyssey-dev deploy` y luego `docker stop odyssey-dev-n8n`.
2. Restaurar `note-schema.json.pre-temporal`.
3. Desde ese checkout, `scripts/odyssey_dev_public_routes.py update --authorized-dev-change` para volver al filtro anterior. Requiere autorización.

## Correcciones genéricas: Task completada implícitamente y duración al mover (prompt del agente único)

**Diagnóstico.**
- **T2:** el agente trataba «las plantas» como nombre común y no buscaba una nota que representara la actividad.
- **W2:** al mover el inicio no tocaba el fin.

En los dos casos los datos estaban disponibles (NoteSchema con `status` y `completed_occurrences`, y la nota del evento con `end_at`). La divergencia estaba en la interpretación.

**Cambio.** Dos frases genéricas, sin frases, verbos, idiomas ni nombres de tipo. Ocupan +942 bytes de prompt (≈270 tokens).
- En los recordatorios transversales («State of activities»): una afirmación de que una actividad se hizo, terminó, empezó, aplazó o canceló afecta también a la nota existente que representa esa actividad y declara su estado en el NoteSchema. Hay que buscarla por la actividad misma. Si se confirma, se actualizan sus propiedades de estado según su descripción, además del fact. Si no, queda solo el fact y no se crea esa nota. Un plan o una intención futura no cambia el estado.
- En el contrato de `properties`: al mover algo a otro momento sin decir nuevo fin ni duración, el fin del mismo intervalo se mueve igual, de modo que se conserva la duración. Si el mensaje da fin o duración, se usa eso.

**Prueba con modelo real (bóvedas sintéticas nuevas, una conversación por caso).** 47 llamadas: 1,03 M tokens de entrada y 28 k de salida.

| Caso | Mensaje | Resultado |
|---|---|---|
| N1 | Mañana regaré las plantas. | ✅ Fact en el día 20/12; la Task no cambia |
| T2 | Ya he regado las plantas esta semana. | ✅ `completed_occurrences ["2026-12-14"]`; `status` sigue `pending`; fact enlazado a la Task |
| N2 | He sacado la basura. | ✅ Solo el fact; no crea ninguna Task |
| T4 | Por fin terminé el informe anual. | ✅ `status: completed` + fact |
| E1 | I finally finished the annual report. | ✅ `status: completed` |
| E2 | This week's plant watering is done. | ✅ Ocurrencia del 14/12 completada |
| W2 | El dentista se ha movido al 24 de diciembre a las 10:00. | ✅ 10:00–10:45 (conserva los 45 min) |
| W4 | He retrasado una hora la cita del dentista. | ✅ 11:00–11:45 |
| W3 | El dentista ahora es el 24 de diciembre de 10:00 a 11:30. | ✅ Fin explícito 11:30 |
| W1, R1, R3, T1, Z1 | regresión | ✅ Igual que en la batería anterior |
| T3 (tras E2) | He completado la tarea Regar las plantas de esta semana. | ✅ Sin duplicar la ocurrencia; solo el fact |

**Observaciones** (comportamiento previo, ajeno a este cambio):
- En T3, Core resumió el cambio sin efecto con su texto genérico («La actualización opcional no se aplicó»).
- NOVA marcó el auxiliar «He» como mención de SELF.
- En W3, el fact fue al día del calendario y no a la nota del evento.
