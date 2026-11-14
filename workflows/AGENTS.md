# Transport / n8n — instrucciones locales

Heredar `../AGENTS.md`. En el MVP, workflows conectan UI, runtime y respuesta; no deben decidir propietario, crear entidades ni implementar un segundo Core.

- READ devuelve contenido respaldado por las notas sin IA answerer; la síntesis natural es posterior. No introducir la propuesta de answerer generativo pendiente sin autorización de producto.
- Si se prueba n8n, tocar solo CLEANROOM sintético explícitamente autorizado, con backup y trazabilidad de la versión activa; no DEV/PROD.
- Los mensajes compuestos/sociales no son tests de aceptación actual.
- El transporte no cambia `type`, `happened_at` ni identidades/resolución. No convertir Markdown crudo en hechos nuevos.
