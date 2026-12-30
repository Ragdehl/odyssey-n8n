# Retirada de textos de nivel redundantes con la cadena jerárquica — plan (20/12/2026)

Estado: **plan y herramienta probados solo con bóvedas sintéticas. No se ha ejecutado sobre DEV ni PROD.** Cada paso sobre datos reales requiere la autorización explícita del usuario.

## Qué cambia en el producto (rama `feat/geo-derived-text-20261220`)
- `constraints.from_hierarchy` (NoteSchema) declara que un texto (`country`, `region`…) es el nombre de un nivel de la cadena `contained_in`. Ver [navegación jerárquica derivada](derived-hierarchy-navigation.md).
- Hades muestra ese nivel como enlace calculado al leer; no repite el texto que coincide.
- Core permite quitar (`edit_metadata` con `null`) una propiedad opcional que declare `from_hierarchy`, además de las enum y de nota (contrato del 12/12). Un texto libre sin esa declaración sigue sin poder quitarse.

## Herramienta
`scripts/hierarchy_text_migration.py` (genérica: solo actúa sobre propiedades con `from_hierarchy`).

| Orden | Efecto |
|---|---|
| `plan SCHEMA VAULT` | Solo lectura del Markdown. Clasifica cada texto guardado de una nota con cadena: `redundant` (la cadena nombra el mismo nivel; sin distinguir mayúsculas, acentos, espacios ni alias), `differs` (nombra otra nota: se conserva para revisión) , `no_chain_level` (la cadena no llega: se conserva) u `own_level` (la nota es ella misma ese nivel, p. ej. el país de una nota país: se conserva; decisión del usuario 20/12). Las notas sin cadena quedan para los lotes de enlace. |
| `apply PLAN --url --actor --journal [--limit N]` | Quita solo `redundant`, nota a nota, con `edit_metadata` de Core (revisión y hash esperados, un commit Git por nota, índices refrescados). Antes de cada nota relee el detalle y solo actúa si el texto sigue siendo el planificado y la cadena sigue coincidiendo. Escribe el diario tras cada nota. Repetirlo no cambia nada. |
| `undo JOURNAL --url --actor` | Restaura los textos del diario que sigan ausentes. Repetirlo no cambia nada. |

Probado en `tests/regression/test_hierarchy_text_migration.py`: plan sin escritura, nota editada tras el plan omitida, texto discrepante conservado, idempotencia de `apply` y `undo`, y restauración exacta.

## Pasos propuestos para DEV (cada uno con autorización)
1. Copia restic reciente y copia del esquema activo (como en `rollback-geo-20261220`).
2. Publicar `from_hierarchy` en los 9 campos de nivel de Location del esquema activo con La Forja (`edit_property`, un borrador por campo). El arranque no lo copia de la plantilla. Rollback: restaurar la copia del esquema.
3. Enlazar las ubicaciones antiguas sin cadena con los lotes ya propuestos (9 ubicaciones, 7 lotes; mensajes ordinarios al agente, confirmados uno a uno).
4. `plan` sobre DEV y revisar juntos los `differs` y `no_chain_level` (se entregan solo recuentos en el chat).
5. `apply --limit 1`, comprobar Hades; después el resto.
6. Rollback: `undo` con el diario, o `git revert` de los commits de la bóveda; la copia restic como último recurso.

## Pendiente de decisión
- Que el agente deje de escribir esos textos cuando enlaza la cadena: requiere cambiar la descripción del tipo Location en el esquema (hoy pide «proponer todos los campos geográficos conocidos») y validarlo con una batería geo corta (llamadas al proveedor). No se ha hecho.

## Registro DEV (20/12/2026, autorizado)

- Plan repetido antes de aplicar: mismas 20 filas que el plan revisado; 5 eran niveles propios (la nota es ese nivel) y se conservan (`own_level`, decisión del usuario). Aplicadas 15 eliminaciones en 5 notas (5 commits de la bóveda); 0 discrepancias.
- Verificado después: niveles derivados efectivos y backlinks idénticos, ningún otro campo ni nota cambiado, `PRAGMA integrity_check` ok en ambos índices, repetir `apply` no cambia nada.
- Deshacer: `python scripts/hierarchy_text_migration.py undo <journal> --url http://127.0.0.1:28765/notes --actor <actor DEV>`. Diario, HEAD previo de la bóveda y copia de las 5 notas en `/data/odyssey-dev/runtime/rollback-hierarchy-text-20261220/` (0700). Probado en bóveda sintética con el runtime real: restaura los valores, y repetir no cambia nada.
