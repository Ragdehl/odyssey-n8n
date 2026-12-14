# Bienvenida de Atenea — prueba con cuenta existente

Solicitud del usuario del 14/12/2026: al desplegar la fase 2 quiere encontrar el mismo chat de bienvenida de un usuario nuevo entre sus threads actuales para poder probarlo, sin crear otra cuenta ni borrar su historial.

Criterio de aceptación para el cierre y despliegue DEV:
- En la cuenta DEV ya existente del usuario, crear una sola vez el thread real `athena-welcome-v1` con los mismos cuatro mensajes localizados y la misma identidad que el onboarding habitual. No se simulan turnos de usuario ni se crean notas. Sin LLM adicional.
- Reutilizar la inicialización del servidor y el almacenamiento actor-scoped existente; conservar idempotencia, recuperación de inicialización parcial y el archivo del thread. No duplicar, resucitar un thread archivado ni modificar los threads previos.
- Para cuenta existente, que aparezca en el feed sin abrirse automáticamente ni interrumpir una conversación activa. Para usuarios nuevos, conservar el comportamiento actual de bienvenida automática.
- Propuesta técnica acotada: habilitación explícita del onboarding para el actor de pruebas autorizado en DEV, o mecanismo equivalente de opt-in; no introducir una migración global forzosa de cuentas existentes en PROD. No hardcodear datos privados de una persona. Verificar con una cuenta sintética con historial, reload y archivo.
- La validación y la entrega de fase 2 en DEV no deben darse por cerradas hasta comprobar este punto. No desplegar sin autorización.

## Implementación y verificación (14/12/2026)

Implementado en el mismo camino server-side `conversation/list` y en `LocalConversationStore.ensure_welcome`. El opt-in es explícito, usa la identidad DEV que ya inyecta el workflow (`ODYSSEY_DEV_STABLE_USER_ID`) y no contiene un ID privado. Solo el workflow renderizado como DEV puede activar `ODYSSEY_DEV_EXISTING_ACCOUNT_WELCOME=1`; por defecto queda apagado y el renderizado PROD rechaza ese valor. La lista llama a la misma inicialización localizada e idempotente: actor autenticado, ID estable `athena-welcome-v1`, mismos cuatro turnos `athena_guide`, sin turno de usuario ni notas. Para actores con historial aparece en el feed sin autoapertura. La inicialización ordinaria de cuentas nuevas mantiene la apertura automática. Historial previo, archivado, otro actor y recargas se cubren con fixtures. No se modificaron datos de cuenta reales.

Pruebas verificadas: `tests/runtime/test_runtime_boundary.py` (incluye actor existente, actor aislado, reload, thread archivado y HTTP), `tests/test_odyssey_dev_operator.py -k explicit_existing_account_welcome`, y `tests/odyssey_web_client.test.mjs`; pasan dentro de los resultados resumidos en el roadmap principal. La bienvenida sintética y el archivado se prueban a nivel runtime; no se realizó deploy ni prueba con la cuenta del usuario.

### Activación y comprobación en un futuro deploy autorizado

El deploy debe habilitar de forma explícita `ODYSSEY_DEV_EXISTING_ACCOUNT_WELCOME=1` al renderizar los workflows del entorno DEV. La identidad debe seguir viniendo de la configuración DEV vigente (`ODYSSEY_DEV_STABLE_USER_ID`/actor state); no copiarla a código ni cambiar datos de cuenta. Sin la autorización futura de deploy, no ejecutar el comando. Al preparar ese deploy, incluir el opt-in en el entorno de ejecución aprobado; el operador `scripts/odyssey-dev` lo pasa al renderer. Confirmar en el artefacto renderizado que el flag solo está en DEV y que PROD no lo incluye.

Después del deploy autorizado, verificar con la cuenta DEV ya configurada: (1) `conversation/list` crea o repara un solo `athena-welcome-v1` y los cuatro mensajes tienen `speaker_id=athena_guide`; (2) el thread aparece en el feed sin abrirse automáticamente; (3) abrirlo muestra el contenido sin añadir turnos de usuario ni notas; (4) repetir listado y recargar no duplica mensajes ni threads; (5) un thread archivado no se resucita; (6) los threads previos no cambian. Registrar la identidad como referencia enmascarada, nunca el valor privado. Este trabajo no comprueba dichos efectos reales ni certifica UI→n8n→runtime completo.
