# Propuesta futura: undo de mutaciones del thread

**Estado:** diseño pendiente; no implementado ni autorizado para esta fase.

## Alcance y orden

El undo pertenecería al espacio compartido de notas (vault), no a un thread ni a un usuario. Mantendría una pila LIFO global de mutaciones físicas. Solo la última mutación reversible sería candidata. READ y operaciones sin efectos no entrarían ni bloquearían la pila. Una escritura posterior pasaría a ser la candidata; al revertirla, la mutación anterior volvería a estar disponible. No se implementa redo. Si se añadiera en el futuro, cualquier nueva escritura después de un undo invalidaría el redo.

Una operación reversible debe abarcar todas sus consecuencias: facts, valores de propiedades antes y después, creación, eliminación o restauración de notas, relaciones, Calendar/Event, índices, Git, pendientes y cualquier otra persistencia afectada. Un historial Git por unidad no define por sí mismo el grupo de undo de una petición.

## Ordenación de escritores y agrupación

Las ediciones directas de notas y todos los demás escritores físicos deben entrar en la misma secuencia global. Si un escritor no puede participar, debe crear una barrera explícita que impida revertir operaciones anteriores de forma incoherente.

Una petición con varias unidades puede intercalarse con mutaciones directas. El diseño debe registrar el orden real de cada efecto y definir grupos coherentes: no debe atribuir efectos ajenos al request ni asumir que varios commits por unidad son una sola transacción reversible. Si no puede demostrar la atribución y el orden, el undo queda bloqueado.

## Reversión segura

El undo sería una operación lógica atómica, idempotente y auditable, materializada mediante un commit compensatorio. Nunca borraría el historial ni usaría `git reset`, ni sobrescribiría cambios concurrentes. Efectos incompletos, commits no atribuibles, un árbol dirty o ediciones externas bloquearían el undo hasta contar con una reconciliación segura. No se presentaría como deshecho si cualquier consecuencia del grupo no puede restaurarse.

Antes de implementarlo hacen falta contratos para concurrencia y orden global, registro de consecuencias por escritor, agrupación de operaciones multiunidad, detección de modificaciones externas y recuperación de undo interrumpido. Esta propuesta no modifica schema, prompts, escritores ni persistencia actual.
