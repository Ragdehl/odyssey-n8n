# Rutas públicas de DEV: preflight de coherencia y familias de rutas (propuesta, 19/12/2026)

Estado: **propuesta para decidir; no cambia ninguna política**. Encargo del usuario del 19/12: estudiar un preflight de coherencia inventario/edge/túnel antes del deploy y alternativas por familias de rutas, sin debilitar la seguridad.

## 1. Cómo funciona hoy

Cuatro capas deciden qué ruta pública llega a qué. Solo tres derivan de la misma fuente.

| Capa | Fuente | Cuándo se comprueba |
|---|---|---|
| Cloudflare Access | Aplicación `self_hosted` de todo el hostname DEV | Siempre, antes del túnel: sin credenciales, cualquier ruta, listada o no, recibe un 302 a Access (comprobado el 19/12) |
| Filtro del túnel | Expresión exacta `^/api/(…)$` generada desde `deploy/odyssey-dev-product-routes.tsv` | Solo `status`, de lectura, **después** del deploy (`public_route_provenance`) |
| Workflow n8n (rollback) | Webhooks de `workflows/*.ts` | En el deploy: deben coincidir exactamente con el inventario |
| Edge del runtime | Estáticos: cualquier archivo regular con extensión permitida dentro de `odyssey_web` (sin dotfiles ni symlinks, búsqueda exacta por nombre). API: tupla fija de `POST` en `public_edge.py`, cada una con su validador | No se compara con el inventario |

Las comprobaciones de deploy actuales (`assert_dev_product_route_inventory`) son:
- el grafo de módulos de `app.js` está incluido en el inventario;
- los endpoints de producto aparecen en `index.html`;
- el inventario coincide exactamente con los webhooks n8n.

**Incidente del 19/12.** Añadir un módulo (`reminders.js`) y una API (`/api/reminders`) exigió tocar cuatro sitios: inventario, workflow n8n, tests de inventario y túnel.
- El inventario incompleto se detectó **antes** del deploy.
- El filtro del túnel desactualizado se detectó **después** (`DRIFT`) y obligó a revertir.
- La coherencia entre la tupla `POST` del edge y el inventario no la comprueba nadie: el edge ya servía `/api/reminders` sin que el inventario lo listara.

## 2. Preflight de coherencia

Ninguna opción muta nada ni aplica cambios en Cloudflare. Son comprobaciones técnicas de integridad de rutas, no semánticas. Añadirlas al operador crea un gate nuevo y necesita aprobación.

**A1. Tests estáticos en la regresión (coste mínimo).**
- Qué comprueban, en `tests/test_odyssey_dev_public_routes.py`:
  - las API del inventario coinciden con la tupla `POST` del edge;
  - los estáticos del inventario son activos que el edge sirve desde `odyssey_web`;
  - el grafo de módulos está incluido en el inventario (hoy solo lo mira el deploy).
- Qué cubre: el primer fallo del 19/12 y la discrepancia edge/inventario, antes de ejecutar nada.
- Qué no cubre: el túnel real.

**A2. Preflight de lectura en `scripts/odyssey-dev deploy`, antes de parar el runtime.**
- Ejecuta las comprobaciones de A1 sobre el checkout candidato.
- Ejecuta `odyssey_dev_public_routes.py status` (una lectura de la API de Cloudflare con el token que ya usa `status`) contra el inventario **candidato**.
- Si el túnel no coincide:
  - aborta sin tocar servicios;
  - imprime las rutas que faltan y las que sobran;
  - recuerda que `update --authorized-dev-change` requiere autorización.
- Nunca actualiza el túnel automáticamente.
- Qué cubre: los dos fallos del 19/12, sin rollback.

**Orden de despliegue cuando cambian rutas.** No hay ningún estado intermedio limpio: túnel nuevo con runtime viejo produce `DRIFT` (aunque no rompe la app), y runtime nuevo con túnel viejo rompe la app. El orden menos dañino es el que se siguió el 19/12: autorizar, actualizar el túnel desde el checkout candidato y desplegar de inmediato.

## 3. Alternativas por familias de rutas

Hipótesis común: Access sigue cubriendo todo el hostname y es la autenticación; el filtro del túnel es defensa en profundidad para usuarios ya autenticados.

| | Diseño | Qué cambia en seguridad | Coste |
|---|---|---|---|
| F0 | Lista exacta (hoy) | La más restrictiva | Cada módulo o API nuevo exige inventario, n8n, tests y túnel, con autorización |
| F1 | **Familia para estáticos** (`^/api/[A-Za-z0-9_-]+\.(js\|css)$` y `^/api/icons/[A-Za-z0-9_-]+\.png$`) más **lista exacta para las API** | Un usuario autenticado puede pedir cualquier `.js` o `.css` de `odyssey_web`. Es código del repositorio sin secretos, y el edge solo sirve archivos existentes, sin traversal (búsqueda exacta). Las API siguen exactas, cada una con su validador | Una actualización autorizada del túnel. La paridad con n8n tendría que limitarse a las API, o retirar n8n de DEV antes |
| F2 | Prefijo versionado `/api/assets/<commit>/…` | Igual que F1 | Cambia las rutas de import y la caché. Más trabajo que F1 sin más seguridad |
| F3 | Empaquetar el grafo en un solo archivo en el deploy | Igual que hoy: lista exacta y corta | Añade una herramienta de build (dependencia nueva) y un paso de deploy |
| F4 | El túnel pasa todo `^/api/` al edge, que aplica la lista del inventario | Desaparece la capa del túnel para usuarios autenticados; el control queda solo en el origen | La más simple de operar, pero debilita la defensa en profundidad. **No se recomienda** |

## 4. Recomendación

1. **A1 ya.** Son tests: no cambian ninguna política y habrían detectado antes dos de las tres discrepancias del 19/12.
2. **A2 si el usuario lo aprueba:** preflight de lectura del túnel antes del deploy, que aborta con el diff y no aplica nada.
3. **Familias:** mantener F0 mientras n8n siga siendo el rollback de DEV. Al retirarlo, valorar F1 (familia solo para estáticos, API exactas), que conserva Access y las validaciones de las API y evita una actualización del túnel por cada módulo. F4 queda descartada.

Fuentes: `scripts/odyssey-dev` (`assert_dev_product_route_inventory`, `public_route_provenance`), `scripts/odyssey_dev_public_routes.py` (`tunnel_path_expression`, `update_live`, `validate_access_app`), `odyssey_runtime/public_edge.py` (`_assets`, `do_GET`, `do_POST`) y [RESULTS del 19/12](../experiments/results/temporal-reminders-20261219/RESULTS.md).
