# Estado del gate live — 29/11/2026

La preparación offline de Nova/Vesta/Core terminó con auditorías independientes Generality y Testing PASS. El Goal prevé una sola ronda aislada, hasta 41 llamadas Nova Facts y 37 Vesta Properties, usando las matrices existentes, lotes de hasta cinco y cero reintentos. Vesta requiere primero las respuestas reales de la Nova sucesora para construir su preflight final.

Se solicitó mediante la aprobación nativa de Codex ejecutar la primera tanda Nova de cinco casos (`N02`, `N05`, `H01`, `N01`, `N03`) con payloads preflight auditados, el launcher oficial `odyssey-api` y el guard sintético. Auto-review rechazó la acción antes de crear el proceso porque la última instrucción explícita pedía preparar la separación sin llamadas proveedor todavía y no había aprobación posterior específica.

No hubo llamada, reserva ni liquidación. Verificación posterior: ledger sin cambios (`5818` reservas, `5804` liquidaciones), sin directorio/archivo de outputs live y sin runner temporal residual. No se intentó una ruta alternativa.

La fase live queda pendiente de aprobación explícita del usuario. Si se autoriza, mantener el límite del protocolo: máximo una ronda en matrices existentes, lote máximo cinco, cero reintentos, guard y launcher oficiales, ningún proveedor adicional ni E2E live global. Tras Nova, auditar resultados y payloads Vesta basados en esas respuestas antes de iniciar Vesta.
