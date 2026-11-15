# Odyssey — línea base de auditoría de generalidad (15/11/2026)

**Alcance:** revisión preliminar y **no exhaustiva** del código activo en la rama `recovery/pre-router-mvp-20261113`, independiente del contrato normativo `docs/architecture/generic-semantic-execution.md`. No valida ejecución E2E ni declara estas rutas definitivamente erróneas. No se ha modificado lógica de producto ni desplegado.

## Casos que el auditor debe inspeccionar en contexto real

| Archivo y referencia | Condición observada | Riesgo a determinar (no conclusión automática) |
|---|---|---|
| `odyssey_core/write_target.py:100` y filtro de persona posterior | `target.type not in (None, "person")` para `self_target`; filtro `note_type="person"` | ¿Invariante declarada del binding SELF o ruta específica por tipo ordinario que debería usar una capacidad/contrato de identidad? |
| `odyssey_core/request_planning.py:1706` | `note_type not in (None, "person")` cuando existe `self_target` | ¿Acoplamiento del parser a la clase `person` en vez de validar capacidad común y tipo declarado en esquema? |
| `odyssey_core/identity_boundary.py:341` | target de SelfBinding debe ser `person` | ¿Regla de identidad SELF respaldada en esquema actual, o condición hardcodeada susceptible de generalización sin romper seguridad? |
| `odyssey_core/calendar_queries.py:215,251,296` | comparaciones `journal_entry` | ¿Compatibilidad intencional con notas históricas, o rama obsoleta que duplica Calendar/Notes? Evaluar usuarios antiguos ANTES de eliminarla |

**Importante:** este grep muestra candidatos, no toda la cobertura. El auditor debe seguir la ruta que realmente llega desde UI/n8n/runtime, incluyendo prompts/planner, Temporal, búsqueda, Core, Calendar y persistencia; localizar rutas por frase, tipo, orden o duplicadas que no afloran en la búsqueda de texto. Los validadores técnicos y la compatibilidad real no deben ser eliminados por falsos positivos. Ninguna excepción se da por válida simplemente porque exista hoy.

## Criterio de cierre

- **Generality**: decidir por cada hallazgo la responsabilidad semántica frente a la validación del contrato, con archivo/línea/caller real, evidencia y propuesta más simple; FAIL si sigue habiendo comportamiento por frase, posición o tipo ordinario injustificado.
- **Quality / Testing**: preservar identidad SELF, permisos, ambigüedad, schema inyectado, datos antiguos, 0/1 fact, integridad Markdown/Git, backlinks y replay. Pruebas metamórficas con variantes **solo** de casos aprobados.
- **Performance**: evitar resolver lo mismo mediante dos caminos, ramas redundantes, IA innecesaria o lógica muerta.
- No tocar los cambios previos sin commit en `workflows/odyssey-online.ts`, `tests/test_odyssey_online_workflow.py`, `docs/testing/recovery-e2e-continuous-cases.md` hasta aclarar su integración. No reactivar el supervisor histórico ni lanzar proveedor/DEV/PROD por este informe.

## Siguiente trabajo aprobado disponible

La matriz `docs/testing/odyssey-note-test-matrix-v2.md` registra nueve casos ACEPTADOS (C03, C06–C09, R01–R02, X02–X03), además de comportamientos pendientes, con dudas o por modificar. La prioridad funcional acordada es lectura de notas/backlinks y creación/actualización simple con esquema sintético antes de Calendar/referencias complejas. **No** convertir C01, C02, C04, C05, C10, C11, R03 ni X01 en obligaciones automáticas de implementación. Primero inspeccionar si los mecanismos genéricos existentes ya los soportan. El formato preciso de backlinks y las propiedades de relación/fecha parcial continúan por definir.

**Estado real al registrar:** contrato y referencias de roles/skills integrados; prueba de estructura ejecutada en local; auditoría completa de código y E2E con proveedor **pendientes**. El propósito es que el siguiente implementador no confunda «test verde» con «arquitectura genérica».
