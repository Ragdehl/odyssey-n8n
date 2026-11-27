Las cuatro salidas pertenecen a la primera tanda en vivo (`R1`), con prompt y esquema congelados según los hashes registrados. Evalúo significado, no coincidencia literal. **JSON válido** indica que la salida tiene la forma esperada; el juicio semántico es independiente.

| Caso | JSON | Juicio semántico | Observación |
|---|---|---|---|
| **N02** Noa participa en Nébula | Válido | **PASS** | WRITE y proposición completa; incluye las referencias a Noa y al proyecto. Tipo `project` explícito está respaldado por «proyecto». Sin SELF, owner ni fecha inventados. |
| **N06** Iris utiliza el patinete amarillo | Válido | **FAIL** | Marca READ para una afirmación, invirtiendo la intención. Conserva la relación y referencias. `patinete` como tipo explícito no se desprende como tipo canónico del contrato: el sustantivo permite reconocer el objeto, pero no acredita que ese tipo exista en el esquema. |
| **N09** La persona que usa el patinete trabaja en Nébula | Válido | **PASS** | WRITE; conserva trabajo, persona caracterizada por usar el patinete, vehículo y Nébula dentro de la proposición. Los tipos `person`, `vehicle` y `organization` se infieren con base textual, pero siguen siendo sugerencias, no tipos confirmados por esquema. Sin SELF, owner ni fecha añadidos. |
| **N11** Ayer entregué el Acuerdo Lirio a Inés en Estación Azul | Válido | **PARTIAL** | WRITE; conserva entrega, documento, destinataria, lugar y fecha `2026-11-13`. SELF está bien vinculado al sujeto tácito. Pero `occurred_at` añade **12:00 +01:00**: el contexto fija la fecha actual, no una hora de ocurrencia, así que esa precisión es inventada. `owner: SELF` es plausible, pero el mensaje no determina quién es dueño semántico del conocimiento; debería quedar opcional/null. Los hints de documento, persona y lugar son inferencias, no tipos confirmados. |

**Implicaciones arquitectónicas**

1. El consumidor debe tratar `type_hint` como evidencia graduada; ni siquiera `explicit` prueba que un tipo pertenezca al esquema activo.
2. La referencia descriptiva puede preservar una selección relacional —como la persona caracterizada por usar el patinete— sin inventar una identidad canónica. La proposición debe conservar esa relación completa al pasar al resolvedor.
3. La normalización de fechas debe mantener la precisión expresada: resolver «ayer» a una fecha no autoriza añadir hora. `owner` tampoco debe deducirse automáticamente del hablante o agente.

**Qué hizo realmente la línea base histórica:** el A/B antiguo era el planificador previo con prompt y esquema distintos, no una salida del contrato compacto ni una ejecución de Odyssey. Para N02, N06 y N11 emitió planes parciales con targets, facts y referencias; N02 añadió SELF sin respaldo, N06 falló la compilación local y N11 representó SELF por separado con fecha de calendario. Para N09, el fragmento consultado no aporta una salida comparable. Esa evidencia no demuestra resolución, persistencia ni éxito E2E.

**Límites:** JSON válido no equivale a interpretación correcta. No se probó resolución de referencias por Core, selección real de notas, autorización, escritura ni persistencia.