---
name: odyssey-llm-stage
description: Diseñar, cambiar o evaluar una etapa/modelo IA de Odyssey con contratos de entrada/salida y estado explícito.
---

# Odyssey — cambios de etapa y modelo IA

Usar cuando se proponga crear, separar, reordenar, retirar o cambiar la configuración/modelo de una etapa IA. La arquitectura y estado por etapa constan en [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md); no asumir que dirección aprobada significa caller o integración.

## Alcance de la revisión

- Aclarar necesidad, responsabilidad única, caller y consumidor; verificar la ruta real y distinguir evidencia implementada, experimental, congelada y propuesta.
- Especificar input/contexto, output/schema, modelo/configuración, contrato de errores/abstención/null, dependencias y qué queda fuera de la decisión de esa IA.
- Política de modelo para desarrollo nuevo y actualizaciones autorizadas (decisión del usuario 13/12/2026): usar por defecto la versión más reciente de la familia Luna disponible en la API oficial, nunca anterior a GPT-6 Luna para nuevas IAs. Verificar documentación oficial de modelos, capacidades y tarifas vigentes; fijar explícitamente el ID del modelo elegido para pruebas reproducibles. Empezar con razonamiento bajo si es compatible; justificar otra configuración o modelo con evidencia de necesidad. No migrar automáticamente etapas existentes ni cambiar prompts/modelos congelados: cada actualización requiere su propio alcance autorizado. No resolver fallos mediante fallback silencioso a otro modelo.
- Antes de cambiar cualquier output, rastrear los consumidores directos e indirectos y describir campos/semánticas afectados, pérdida de información, compatibilidad y adaptación mínima; separar el flujo realmente integrado del previsto.
- IA→IA usa contratos orientativos: no añadir validadores ni repetir comprobaciones de campos/estructura ya controladas por el proveedor. Pasar salida incompleta a la siguiente IA cuando aún sea útil, junto al mensaje/contexto; no inventar defaults ni convertir omisión en negación. Core valida solo los argumentos técnicos necesarios para una función concreta.
- No multiplicar modelos por campo/caso. Separar etapas solo cuando haya valor real y una interfaz consumible; una explicación diagnóstica no es supervisor.
- IA interpreta; Core/herramientas ejecutan y validan ID, permissions, NoteSchema dinámico, formatos técnicos, persistencia y replay.
- No introducir reglas por texto superficial, ni una llamada extra universal a cada mensaje simple. Kronos y su condición de invocación siguen siendo diseño en revisión; consulta su informe si corresponde.
- Seguir los contratos globales aprobados 30/11/2026 en ADR 0011: Hermes (antes Luna) conserva proposición fiel, referencias de una identidad y explanation; SELF solo identifica una referencia que ES el usuario, y Hermes ya no decide operación. Atom separa `fact` nullable de `instructions[]` sin decidir operación, buscar ni normalizar fechas. Orfeo decide operación/orden/dependencias con composiciones de alto nivel existentes, sin forzar todas las etapas ni ganar acceso interno o permisos. Polaris decide destino factual; Nova redacta fact/enlaces para ese destino, sin elegir destino ni crear identidades/propiedades. Calendar requiere día exacto de ocurrencia sustentado por Kronos y contrato Calendar. Vesta puede conservar estado actual mientras Nova mantiene facts históricos.
- No asumir integración por aprobación: inspeccionar caller y migrar consumidores reales; `SequentialWritePlanner` todavía consume `luna.intent`, y Nova Facts todavía combina texto/destino en la ruta observada. READ puede usar retrieval existente. Apolo/answerer sigue pendiente, sin ampliar herramientas ni modificar n8n. Destino explícito puede omitir Polaris si los argumentos están resueltos, pero conserva controles Core. H15 es fronterizo y no es objetivo de ajuste por caso.
- No cambiar prompts congelados por esta skill. Para todo prompt efectivo, cargar antes `odyssey-prompt-design` y exigir autorización específica para editar una versión congelada.

## Evaluación

Aplicar primero `odyssey-prompt-design` a la petición efectiva, evitando información repetida y manteniendo el contexto semántico suficiente. Cambiar una variable por ciclo cuando se mida el efecto individual de modelo, prompt o contexto; mantener iguales mensaje, esquema, contexto y settings al repetir medición de estabilidad. Reutilizar baterías existentes hasta la etapa E2E final. Recoger inputs efectivos, salida raw/parsed, explicación, identificadores/recibos, latencia/coste observados; no inventar métricas ni reintentar para esconder fallos. Calcular el coste con las tarifas oficiales del modelo y régimen realmente utilizado (entrada, caché de lectura/escritura, salida; razonamiento incluido cuando corresponde), distinguiendo estimación conservadora de facturación. Solo proveedor con autorización aplicable y controles nativos OpenAI, según AGENTS.md; no crear guards propios.

Para los nuevos contratos de preparación, seguir el addendum vigente de ADR 0011. Atenea propone tipo de identidad con incertidumbre explícita; Atlas informa el tipo real; Gaia no decide el tipo. Vesta produce operaciones/criterios por ref antes de Atlas, Nova redacta facts con refs provisionales y Polaris propone destino provisional. Toda salida IA conserva `explanation` superior breve y diagnóstica, también en abstenciones/vacíos; no es gate. Registrar compatibilidad downstream y separar consumers conectados de previstos.

Integrar después de estabilizar el contrato y verificar el consumidor. E2E final: regresión conocida, holdout ciego y rendimiento, con trazas intermedias y efectos Markdown/Git/backlinks/reload/replay. No llamar E2E a prueba de etapa o mock.
