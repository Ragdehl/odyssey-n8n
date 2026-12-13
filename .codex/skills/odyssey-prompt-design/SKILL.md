---
name: odyssey-prompt-design
description: Diseñar, editar o auditar prompts de etapas IA de Odyssey; entender productor, consumidor, inputs, outputs y límites antes de tocar una instrucción.
---

# Odyssey — diseño y revisión de prompts por etapa

Usar antes de crear, editar, acortar, reordenar o auditar cualquier instrucción que afecte el prompt efectivo: system/developer, plantilla, renderizador, suffix, ejemplo, contexto ensamblado, salida estructurada o cambio de schema que altere lo que recibe el modelo. Aplica aunque no cambie el modelo.

La dirección oficial y el mapa de interfaces están en [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md). Sus responsabilidades, entradas, salidas y consumidores son el marco global. No convertir este documento en segundo mapa ni copiar toda la cadena dentro de cada prompt.

El addendum ampliado de preparación anterior a Atlas en ADR 0011 es vigente para sus contratos y consumidores. Vesta recibe solo unidad, intención, refs Hermes, tipo Atenea, NoteSchema y Kronos pertinente; no recibe bindings, IDs o estado previo. Nova conserva refs provisionales y no redacta hechos desde criterios READ. Polaris decide destino provisional. Explicación superior es obligatoria en cada esquema/prompt IA, diagnóstica y no vinculante. Cualquier cambio debe preservar los límites de responsabilidad y describir consumidores directos/indirectos reales y previstos.

## Lectura de la cadena

Antes de proponer un prompt:

1. Identificar etapa, caller, versión/hashes, modelo/settings, prompt efectivo y esquema realmente enviados.
2. Identificar productor de cada input, significado exacto de valores y `null`/abstención, y consumidor de cada output. Consultar ADR 0011 y el contrato de dominio, luego inspeccionar los callers/recibos actuales. Marcar si un campo es actual, experimental, propuesto o congelado. Antes de cambiar el output, seguir sus consecuencias por toda la cadena downstream (IAs, funciones Core, adaptadores y pruebas pertinentes), distinguir consumidores reales de previstos y registrar compatibilidad/pérdida de información y adaptación mínima.
3. Delimitar qué decide esta etapa y qué pertenece a etapas vecinas. Maximizar información útil por token: conservar contexto relevante suficiente para razonar, incluso el catálogo completo si la tarea lo requiere. No confundir contexto amplio con redundancia. Identificar una fuente de verdad por dato y evitar enviar la misma semántica en varias proyecciones, en el prompt o en el historial.
4. Diagnosticar el primer punto de divergencia con evidencia. Separar semántica, parser/schema, caller, retrieval, fixture, efecto físico y fallo de entorno.

## Límites de diseño

- Todas las IA: incluir `explanation` superior en schema y prompt efectivo, concisa y basada en evidencia, incluso abstención o resultado vacío. Conservar evidencia/explicaciones por elemento cuando proceda. No eliminar por optimización ni convertir en gate; registrar la salida real. Ver AGENTS.md.

- Cada prompt instruye su responsabilidad aprobada en ADR 0011: Hermes interpreta proposición/referencias; Polaris decide destino; Nova redacta fact/enlaces; Atom separa facts e instrucciones; Orfeo decide operación y orden; Atenea orienta; Atlas resuelve candidatos; Gaia decide identidad nueva elegible; Vesta propiedades; Kronos temporalidad; Core/Writer integridad, permiso y persistencia.
- Polaris, no Nova, decide destino ordinario por primera entidad de la afirmación contando SELF como sujeto implícito. Calendar requiere día exacto de ocurrencia sustentado por Kronos; fechas descriptivas de entidades y pasado impreciso no envían a Calendar. Nova recibe destino resuelto. Hermes marca `self_claim` solo en referencia que ES el usuario y mantiene la referencia de entidades relacionadas separada.
- Atom devuelve `units[]` con `fact` nullable, `instructions[]` y explanation; sin hechos en pregunta/orden se usa null, criterios de consulta no se convierten en hechos, y fechas/contexto no se inventan ni normalizan. Orfeo decide operación, orden y dependencias, usando composición existente y evitando llamadas no necesarias. Apolo y cualquier tool calling adicional siguen fuera de alcance.
- La dirección futura de orquestación puede recibir instrucciones, descomponer hechos múltiples y planificar herramientas/operaciones secuenciales; está pendiente, no autoriza integración ni Router/E3. Puede omitir interpretación IA si argumentos ya son inequívocos, nunca controles deterministas obligatorios. MCP no está decidido.
- El output es propuesta semántica, no autorización de ID, permisos, ruta o escritura. El consumidor determina cómo usarlo bajo su contrato.
- Incluir esquema dinámico solo en etapas que lo necesitan. Si necesita el NoteSchema, transmitir una representación semántica autoritativa, no catálogo + borrador + capacidades con las mismas definiciones. Las capacidades deben aportar únicamente contratos técnicos adicionales; etiquetas/localizaciones solo en la medida en que aporten significado o permitan la operación. No catalogar tipos ordinarios en prosa ni hacer un esquema global estático.
- No usar reglas por frase, nombre, verbo, idioma, posesivo, orden gramatical o tipo ordinario. La selección por primera entidad solo pertenece a Polaris y solo para afirmación factual ordinaria. No añadir una segunda interpretación a mensajes simples por defecto.
- Significado razonable no equivale a certeza literal. Aclarar solo cuando incertidumbre material impide cumplir la operación; abstención conservadora de una orientación no es una aclaración.
- Explicación diagnóstica no tiene autoridad de decisión. No convertirla en gate del consumidor.
- Entre IAs, no añadir validadores de output, comprobaciones duplicadas de campos/estructura ni gates por omisiones no materiales o variaciones semánticas. Si la IA siguiente puede usar una salida incompleta, pasarla con el mensaje/contexto pertinente; no inventar defaults ni tratar ausencia como negación. Core solo valida argumentos técnicos imprescindibles para la operación concreta.
- No cambiar prompts congelados ni derivar autorización de trabajo metodológico. Exigir aprobación específica de alcance para cambiar una versión congelada.
- Para toda IA nueva y todo rediseño autorizado, usar explícitamente `OBJECTIVE / INPUT / OUTPUT FIELDS / CONSTRAINTS`. Definir la responsabilidad, procedencia y autoridad de los inputs, significado de las salidas (incluido `null`, abstención e incertidumbre) y límites imprescindibles. Cada instrucción pertenece a una sola sección; no repetir la forma JSON que ya garantiza Structured Outputs. Usar Structured Outputs nativo cuando el consumidor necesite datos estructurados; mantener `explanation` diagnóstica. No reformatear ni reescribir prompts existentes validados sin autorización específica.
- Evitar examples del benchmark/holdout. Nuevos holdouts se reservan a E2E final y se congelan antes de que los vea el implementador.

## Procedimiento

1. Leer ADR 0011, contrato relevante, caller real, prompt efectivo y esta skill.
2. Dibujar productor → campo → consumidor para cada dato material y comprobar que el consumidor realmente lo usa.
3. Cambiar solo el prompt/etapa autorizado; retirar contradicciones/duplicación en su fuente, no añadir otro párrafo compensatorio.
4. Antes de pruebas live, inspeccionar el payload efectivo (no solo el archivo de prompt): inventariar campos, tamaños y duplicaciones; medir bytes/tokens del prompt, schema, contexto e historial; justificar cada dato material y quitar repeticiones sin perder evidencia. Colocar instrucciones y contexto estable antes de los datos variables para favorecer caché, según la documentación oficial. Comparar consumo, caché, coste y latencia con la huella previa cuando exista. Cambiar una variable por ciclo cuando se busque atribuir el efecto; no convertir la revisión en un validador automático ni en un nuevo gate.
5. Reutilizar checks existentes permitidos. Las pruebas aisladas no son E2E; no crear pruebas nuevas/holdouts fuera de la etapa E2E final.
6. Pedir revisión independiente read-only de Generality cuando el alcance/hito lo justifique. No convertirla en supervisor ni gate textual obligatorio para cada microcambio.

## Revisión semántica

Valorar preservación del mensaje completo, roles, relaciones, precisión, negación, atribución, SELF, temporalidad, incertidumbre y capacidad dinámica según contrato. Aceptar paráfrasis semánticamente equivalentes; no exigir offsets o subcadenas literales salvo que un consumidor técnico concreto demuestre necesidad. No hacer que una salida normalizada opcional invalide significado que puede conservarse fielmente en texto.

El laboratorio de referencias semánticas conserva su alcance experimental en [su protocolo](../../../docs/experiments/semantic-reference-lab-20261126.md). El diseño de Kronos se encuentra separado en [su informe](../../../docs/experiments/results/kronos-temporal-20261129/diseno-kronos.md); sus prompts/contratos son propuestas, no prompts activos.
