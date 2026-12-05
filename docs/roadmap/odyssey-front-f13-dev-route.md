# F13 — inspección de la ruta DEV y bloqueo de despliegue

Fecha: 2026-12-05

## Estado

No se ha desplegado el candidato y no se ha cambiado Cloudflare. El deploy oficial fue rechazado por auto-review porque su controlador arrancaría sobre `/data/odyssey-dev/vault`, que contiene numerosas notas y cambios previos. No se intentó rodear ese rechazo. La rama DEV local sigue sin publicar; el retorno anterior es `225ba0ce2585bec566e9a822fc76cd03edaf1e70`.

El primer intento de despliegue, antes de la revisión de auto-review, llegó a `systemctl --user daemon-reload` y falló porque faltaban las variables D-Bus. El controlador había copiado el unit versionado; comparación SHA del unit instalado con el de la rama resultó idéntica. La nota SELF de DEV permanece limpia y los bindings mantienen fecha previa; no se invocó el restart. Runtime y n8n siguen sin readiness en el chequeo del controlador.

## Hallazgo de ruta

La lectura de solo estado por el helper existente mostró que el path de Cloudflare conserva módulos históricos y una alternativa `deferred_diagnosis.js`. La expresión usa doble backslash en puntos. [Cloudflare documenta que los paths son regex Go](https://developers.cloudflare.com/tunnel/features/locally-managed-tunnels/configuration-file/): `\.` denota punto literal; un punto sin escape es comodín. El estado leído no se debe declarar equivalente al inventario exacto.

El reconciliador local se endureció en `a15fa1a2cc1cefd70b2b20e7e1f7da907de9ad64`:

- La lectura/validación estricta acepta solo puntos con un escape, rechaza dobles y puntos desnudos, y requiere que la cadena completa y el orden coincidan con el inventario canónico.
- El builder acepta la forma doble únicamente como estado legado de entrada para poder reemplazarla; construye el path canónico desde el inventario. La validación posterior es estricta y compara el resto de la configuración completa.
- Solo se pueden retirar extras con basename exacto y extensión `.js` o `.css`. `/admin`, operadores regex, escapes desconocidos y fallback distinto de 404 se rechazan.
- Se conserva la validación del hostname/origen DEV, Access de hostname completo y comparación exacta de la ingress PROD antes/después.

Prueba focal:

```text
/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q tests/test_odyssey_dev_public_routes.py
```

Resultado: **13 passed**. Los auditores de calidad y pruebas revisaron el commit `a15fa1a2`; confirmaron el rechazo de wildcards/doble escape en validación, migración solo en el builder y exigencia de expresión/orden exactos. No ejecutaron llamadas de red. El update live permanece pendiente hasta resolver el aislamiento del servicio.

## Siguiente condición

F13 requiere una configuración temporal DEV que apunte al vault/actor sintético autorizado para el E2E, con restauración posterior de la configuración diaria. El auto-review rechazó iniciar el controlador actual sobre la bóveda preexistente. No afirmar despliegue, URL verificada ni E2E hasta que la condición de aislamiento esté autorizada y comprobada.
