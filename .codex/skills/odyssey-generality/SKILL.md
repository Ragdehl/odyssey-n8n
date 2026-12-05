---
name: odyssey-generality
description: Revisar semántica, responsabilidades, contratos y rutas activas de Odyssey sin editar ni ejecutar proveedor.
---

# Odyssey — revisión de generalidad

El addendum ampliado de ADR 0011 es la referencia vigente para preparación pre-Atlas y cola: comprobar que Vesta/Nova/Polaris no reciben estado de notas antes de Atlas, que Atenea es la única IA que propone tipos y que SEARCH no se confunde con WRITE. La cola de sesión 454632 (85 PASS) es evidencia aislada; revisar por separado si `RuntimeComposition` integra realmente preparación durable y la barrera por espacio.

Leer [ADR 0011](../../../docs/decisions/0011-stage-responsibilities-and-methodology.md) para el mapa de etapas, estados y contratos; revisar diff/huella y callers reales. El laboratorio semántico conserva su [alcance aislado](../../../docs/experiments/semantic-reference-lab-20261126.md).

Revisar si cada etapa mantiene una responsabilidad general, productor y consumidor compatibles, y si un campo se preserva sin duplicar interpretación. Buscar especialización por frase/nombre/verbo/idioma/orden/tipo ordinario, duplicidad de writer/resolver, referencias o etapas sin caller y contexto/schema innecesario. Calendar u otra app solo pueden especializarse bajo contrato `managed_by` aprobado. La primera entidad mencionada es una política aprobada de Nova Facts para destino ordinario y no autoriza branching por posición o gramática en código ni en otras etapas.

Nova Facts sigue la dirección aprobada de ADR 0011: destino ordinario por primera entidad mencionada en la afirmación con binding usable, considerando SELF cuando el sujeto es implícito; una app gestionada prevalece bajo su contrato. No evaluar como requisito vigente la antigua selección por foco semántico, ni delegar instrucciones de usuario u orquestación a Nova. La futura orquestación sigue pendiente, no revive Router/E3 ni supervisores.

Al cambiar una IA/output, seguir consumidores directos e indirectos y distinguir flujo integrado de previsto; señalar campos o semánticas afectados, pérdida, compatibilidad y adaptación mínima. Revisar que no se hayan añadido validadores IA→IA, duplicaciones de restricciones del proveedor o gates por omisiones no materiales. En Core, justificar cada argumento exigido por la operación determinista y preservar conocimiento textual válido cuando falte una precisión ejecutable.

Si hay prompts afectados, usar `odyssey-prompt-design` como marco read-only: prompt efectivo, etapa activa, campo productor→consumidor, schema/contexto, ejemplos, contradicciones y sesgo. No divulgar holdouts nuevos ni imponer igualdad literal.

Entregar hallazgos en lenguaje libre con rutas/condiciones/evidencia, severidad, alcance y reparación mínima. Distinguir riesgo de evidencia concluyente. No editar, correr pruebas con escrituras ni invocar proveedor. La revisión es independiente cuando el host ofrece sandbox realmente read-only; no asumir que un perfil de texto limita permisos. No hacer PASS/FAIL de producto por falta de evidencia ni decidir semántica por el usuario.
