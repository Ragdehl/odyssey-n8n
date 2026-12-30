# Relevo a Hefesto en una revisión: fallo anterior a la rama (24/12)

Investigación aparte, por indicación de Edgar: documentar e investigar sin mezclar correcciones. **Sin cambios de código ni de prompt.**

## Síntoma

`REG-REVIEW-HEFESTO` (`tests/regression/cases/review-routing.json`): en un hilo de revisión, la persona dice «Esperaba poder apuntar quién vino en un campo propio de los eventos, como «acompañantes», y no solo en el texto». El oráculo pide que Hefesto tome el relevo en la misma conversación, con un borrador de la Forja.

| Ejecución | Código | Relevo a Hefesto |
|---|---|---|
| 23/12, piloto ([agent-capabilities §10](../architecture/agent-capabilities.md)) | antes de 110f8c50 | **3/3**: 2 a través de la guía de Atenea (`forge_proposal`), 1 con selección directa |
| 24/12, regresión integral | `fix/identity-refs-20261224` 34dbddf8 | **1/3**: las otras 2 se quedan en la guía, con un borrador de informe (`feedback_report`) y sin borrador de la Forja |
| 24/12, base de la rama | 832dec0b, sin las correcciones de identidad | **0/3**: las 3 se quedan en la guía |
| 24/12, sin contexto de revisión (defecto del arnés) | 34dbddf8 | 1/1, selección directa |

## Lo comprobado

- **Ruta:** el relevo lo decide la semántica existente, no una regla de Core (`composition.py`, el handoff a Hefesto). Hay dos caminos:
  - el agente único marca la unidad SUPPORT con `agent=hefesto`;
  - o marca `agent=guide`, y la guía de Atenea devuelve `forge_proposal`.
- **Planificador:** en las 6 ejecuciones de hoy con revisión, elige `guide`; el 23/12 eligió `hefesto` 1 de 3 veces. La frase del prompt («hefesto when it asks to design or change the NoteSchema itself … guide for … an improvement proposal») admite las dos lecturas para un mensaje que expresa una expectativa («Esperaba poder…»).
- **Guía:** el 23/12 devolvió `forge_proposal` 2 de 2 veces; hoy, 1 de 6. En el resto lo trata como una propuesta de mejora del producto (`feedback_report`).
- **Entradas sin cambios desde el piloto** (`git diff 110f8c50 832dec0b`):
  - `athena-guide.txt` y `docs/product/athena-guide-capabilities.md` (la documentación que recibe la guía);
  - `write_stages.py` (la llamada a la guía);
  - `single-agent.txt` y sus secciones;
  - el caso, los esquemas de prueba y el runner.
  
  Los cambios del intervalo están en la Delegación Olimpo, los agentes personales y las propiedades de las candidatas en `search_semantic`; ninguno está en este camino.
- **Las trazas no guardan la salida en bruto de la guía**, solo el `feedback_report` resultante, así que su `explanation` no puede compararse.

## Lectura

No he encontrado ningún cambio de código que lo explique. La diferencia (3/3 frente a 1/6) es compatible con variabilidad del modelo en un caso fronterizo entre «propuesta de mejora» y «cambio de esquema», o con una deriva del proveedor con el mismo nombre de modelo. Con 9 ejecuciones no se puede distinguir. Existe un caso inverso ya documentado, REG-NAME-M02: sin «@», el enrutado elige a Hefesto en lugar de Atenea. La frontera es borrosa en los dos sentidos.

## Siguiente paso propuesto (no ejecutado)

1. Repetir el caso 3 veces exactamente en 110f8c50, el código del piloto (≈ 0,01 USD). Si sale 3/3, el cambio está en el código; si sale ≤ 1/3, es el modelo o la variabilidad.
2. Guardar en la traza la salida parseada de la guía (`explanation` y la elección entre `forge_proposal` y `feedback_report`), como exige AGENTS.md para toda IA. Es un cambio técnico de captura, no de decisión.
3. Solo después decidir con Edgar si se precisa la frontera guía/Hefesto en el prompt (qué cuenta como cambio de esquema). Sin aprobación no se toca.
