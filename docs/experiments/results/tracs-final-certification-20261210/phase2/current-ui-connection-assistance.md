# Ayuda directa al cierre UI — 10/12/2026 23:37

- Runtime actual PID 38622 escuchó en 172.19.0.1:28931; GET /healthz 200 desde host.
- Render original generado apuntaba a 28889/execute. Se preparó copia corregida a 28931/execute en `/tmp/odyssey-current-cleanroom.jUVUaG/workflows-current-target/` (sin importar ni modificar originales ni instancias).
- El runtime de N16 utiliza `tests/fixtures/odyssey-test-note-schema.json` porque N16 contiene tipos place/project y el schema de producción actual no tiene place. Sirve para comprobar TRACS en fixture histórica, no certificar reglas de propiedades actuales. La huella config vigente sigue siendo 13f08c9ef8a303dba3b93f2285d3b104cece292979cd5461d00cbcce04732a88. Los casos focales actuales ya lo verificaron.
- RAM disponible tras runtime ~875 MiB y swap lleno; evitar otro proceso FastEmbed, usar el mismo runtime y ejecutar navegador después de importación n8n.

- 23:39: se corrigió además el render temporal original que Codex estaba importando; 28889→28931. Sin modificación de código, workflow productivo ni base n8n. CLI n8n 2.33.7 exige import --activeState=false y publish:workflow --id=... en modo regular, como scripts/odyssey-dev:357.
