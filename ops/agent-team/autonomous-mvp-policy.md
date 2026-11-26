# Odyssey MVP — autonomía con herramientas existentes

**Actualización de producto 23/11/2026:** [ADR 0010](../../docs/decisions/0010-post-mvp-sequential-decomposition.md) es la decisión vigente. El núcleo simple N01–N30 está certificado en la huella de 23/11; N31 SELF implícito variable y N19 espaciado son limitaciones conocidas. El siguiente paso es diseñar con el usuario **10–15 casos inéditos en el siguiente mensaje**, sin inventarlos ahora ni anticiparlos a Codex; después PoC de descomposición a solicitudes simples autosuficientes y ejecución secuencial por el mismo MVP, seguida por recuperación Tasks → Events → Work Sessions. No reintroducir Router/E3 antiguo.

**Decisión de autonomía del 17/11/2026 (se conserva su política de herramientas, NO el objetivo de 16 casos):** se avanza autónomamente con las
capacidades nativas de Codex, sin pedir «sigue» por cada ciclo. La autorización de
autonomía **no** autoriza escribir un supervisor, coordinador, validador nuevo,
plantillas para avisos o informes, wrappers ni heurísticas por caso. Todo mandato
anterior de este archivo que exigía el supervisor propio, ticks periódicos,
campos de auditoría fijos o un formato de salida está **revocado**.

**Cómo trabajar:** identificar el fallo real desde los resultados de la aplicación,
diagnosticarlo con la IA y las trazas existentes, corregir el mecanismo compartido,
ejecutar tests focales ya disponibles y después un E2E real cuando sea pertinente.
Usar Goals y otras capacidades NATIVAS de Codex para la continuidad. Las
comprobaciones deterministas necesarias para asegurar efectos reales se mantienen;
no crear pruebas o barreras nuevas de control sin petición del usuario. Una
auditoría IA puede interpretar equivalencia semántica con criterio flexible y
evidencia física, sin exigir campos o frases exactas inventadas. No certificar un
PASS sin demostrarlo y distinguir PASS funcional de certificación vigente.

**Fixtures y host:** las notas del CLEANROOM son datos de prueba sintéticos.
Su contenido se puede leer, exponer y registrar sin reglas artificiales de
privacidad. Preparar la fixture de cada caso con la herramienta
`scripts/odyssey_mvp_fixtures.py` ya existente, preservando el estado anterior.
Si Codex no tiene permisos para crear temporales fuera del sandbox o reiniciar
solo el runtime sintético, realizar esa acción desde un host autorizado, sin
inventar un supervisor. Separar fallos de infraestructura, scripts, pruebas y
producto para no bloquear el desarrollo de Odyssey por una suposición.

**E2E e idempotencia:** usar cuando sea necesario la UI original → n8n CLEANROOM
→ runtime sintético → Markdown/Git → recarga y replay. Repetir el MISMO
request_id con el mismo mensaje es un replay válido y debe ser idempotente.
No repetir una ejecución inicial idéntica sin cambio funcional o reparación
de infraestructura. Respetar el contrato MVP y la matriz aprobada,
pero aceptar diferencias de expresión semánticamente equivalentes.

**Límites que siguen vigentes:** un solo escritor; sin ramas ni agentes
escritores paralelos; no tocar DEV/PROD, notas personales ni credenciales;
solo Luna para el planificador, sin fallback a Sol; no ampliar el límite
autorizado de **7 USD** de API ni omitir el guard antes de llamadas facturables;
no implementar nuevos comportamientos no aprobados, ni alterar los tests para
simular resultados. Las decisiones más recientes del usuario prevalecen sobre
cualquier instrucción histórica contradictoria.

**Comunicación:** Codex explica con sus propias palabras, en lenguaje
comprensible, lo que pasó, por qué falla y qué necesita para continuar.
El notificador nativo existente transporta ese mensaje, no lo reinterpreta
ni le impone una plantilla. No censurar el contenido sintético de las notas de
test. Evitar mensajes de bloqueo genéricos, falsos positivos y avisos basados
solo en el estado del supervisor retirado.
