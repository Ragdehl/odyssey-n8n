# Auditoría Atlas Recovery — P2_READ (14/12/2026)

Fuente: `provider-cases/p2_read-evidence.json`, sin repetir llamadas. El caso consulta documentos relacionados con Parque Norte en el vault sintético. Se observan cinco llamadas Atlas Recovery, todas `completed`, `attempt_count=1`, parseadas desde respuesta del proveedor, sin `error_category`, `validation_code`, `provider_status` ni `incomplete_reason`. No hubo fallos ni reintentos. READ no invocó Atenea; por esta traza no se atribuye el número de recuperaciones a una regresión de Atenea.

| # | Tokens entrada/salida | Duración ms | Plan/herramienta y resultado observado |
|---:|---:|---:|---|
| 1 | 4.223 / 392 | 3.131,742 | SQL busca documentos vinculados al lugar; cero filas. |
| 2 | 4.676 / 201 | 1.623,178 | SQL exacto/LIKE encuentra la nota `parque-norte` (“El parque abre al amanecer”); búsqueda semántica la puntúa primera (0,830871). No hay documento coincidente. |
| 3 | 5.336 / 233 | 2.262,538 | SQL busca documentos vinculados al lugar/frase; devuelve `contrato` (“El contrato se firmó el lunes”), sin vínculo contextual que lo relacione con la consulta. |
| 4 | 5.687 / 209 | 1.959,485 | SQL busca enlaces entrantes/evidencia de `note_links`; no devuelve filas. |
| 5 | 5.939 / 208 | 2.576,244 | Resultado Atlas `empty`, `member_ids` y `candidate_ids` vacíos; la explicación indica que no encontró documentos que mencionen Parque Norte. Apolo final comunica lo mismo. |

Total Atlas: 27.104 tokens de entrada + salida, aproximadamente 11,55 s acumulados. READ completo: 8 llamadas (Orfeo, Kronos, Luna y estas cinco llamadas Atlas), 30.238 tokens. `estimated_cost_usd` no está disponible en la traza; no se consultó facturación ni se infirió coste. Los tamaños de petición crecientes son 25.083, 30.788, 36.871, 42.837 y 48.290 bytes; los campos de cache reportan progresión compatible con prefijo reutilizado, pero no prueban por sí solos por qué el plan repitió consultas.

La evidencia muestra el comportamiento de estas cinco llamadas y un plan de recuperación iterativo que prueba enlaces, texto exacto/LIKE y ranking, y enlaces entrantes antes de cerrar vacío. Una sola ejecución no determina qué es “habitual” ni permite comparar regresión temporal. El fixture tiene una nota de lugar y un documento no relacionado; el resultado vacío y su explicación son consistentes con esos datos. No se modificaron Atlas, sus prompts, SQL, ni otra IA.
