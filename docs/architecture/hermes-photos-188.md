# Fotos en mensajes de Hermes (#188, MVP, 30/12/2026)

Autorización de Edgar (30/12): MVP de fotos desde cámara o galería en el composer de Hermes, con vista previa y opción de retirarlas. Almacenamiento común que reutiliza los assets existentes, IDs estables y referencias sin duplicar. El análisis visual solo se implementa si es muy sencillo y barato; si no, se documenta como extensión futura.

## Qué hace (implementado)

1. **Composer.** Botones *Cámara* (`capture=environment`) y *Galería* (`multiple`), ambos con `accept="image/*"`.
   - Al elegirla, cada foto se reduce en la página y se sube con la operación existente `upload_note_asset`. Se muestra en miniatura, con una × para retirarla antes de enviar.
   - Límite: 4 fotos por mensaje.
   - Con fotos pendientes de subir, el envío espera. Hefesto y los agentes personales todavía no las aceptan, y se avisa en vez de perderlas.
   - El texto sigue siendo obligatorio, como antes.
2. **Transporte.** Solo viajan los **nombres estables** (`<sha256[:24]>.webp`), en `attachments`, por este camino:
   - navegador → `public_edge` → runtime `/execute` → `execute_product`;
   - el runtime comprueba que son fotos guardadas en la cuenta, como máximo 4 y en un hilo con cola;
   - después, recibo durable de la cola → turno del usuario.

   El texto del mensaje no cambia y ningún modelo ve la foto.
3. **Facts** (corregido tras la validación móvil, ver más abajo).
   - El agente único sabe que el mensaje trae fotos (`foto1`, `foto2`…), pero no su contenido.
   - En cada fact de su plan indica en `attachments` las fotos de las que trata ese fact.
   - Core escribe `![foto](assets/<nombre>)` solo en esos facts y nunca copia la foto al resto.
   - Un mensaje que no escribe facts (READ, aclaración), o cuyos facts no tratan de la foto, la deja solo en el chat.
   - Borrar el fact quita su referencia.
4. **Visualización.**
   - El chat muestra las fotos bajo el texto del turno de usuario, también tras recargar.
   - Las notas muestran la foto dentro del fact, en los segmentos de texto.
   - Las fuentes se piden por lotes con la nueva operación de lectura `asset_sources` (nombres → `data:` URL, solo nombres válidos y solo de la cuenta) y se guardan en caché en la página.
   - La CSP no cambia: `img-src` ya admitía `data:` y `blob:`.
   - El código web vive en `rich-content.js`, que ya se servía. Un módulo nuevo exigiría otra ruta pública en Cloudflare.

## Almacenamiento, IDs y límites

- **Una copia por archivo.** El nombre es el hash del archivo tal como queda guardado, así que la misma foto subida dos veces es un solo archivo. Chat, facts y bloques de nota la referencian por ese nombre.
- **Interfaz intercambiable.** `note_assets.AssetStore` (`put`/`get` por nombre) con la implementación `LocalAssetStore`: carpeta `assets/` de la bóveda, escritura atómica, sin seguir enlaces. Otro almacén (disco externo, S3…) debe conservar los nombres y aportar su propio backup.
- **Validación (existente, reutilizada).**
  - Tipos admitidos: PNG, JPEG, WebP y GIF. Se recodifican a WebP calidad 82, máximo 2048 px y **sin metadatos** (EXIF/GPS fuera).
  - SVG solo por la vía de notas, saneado. En mensajes solo se admite `.webp`.
  - Tamaño: subida ≤ 700 KB tras la reducción en la página; archivo guardado ≤ 1,5 MB.
- **Guardas nuevas.** Una subida que no cabe se rechaza entera, sin guardar nada.
  - Cuota de la cuenta: 200 MB, código `ASSET_QUOTA_EXCEEDED`.
  - Reserva de espacio libre del disco: 512 MB, código `ASSET_STORAGE_FULL`.
  - Configurables con `ODYSSEY_ASSETS_QUOTA_BYTES` y `ODYSSEY_ASSETS_MIN_FREE_BYTES`. Los valores por defecto protegen la SD al 95 %.
- **Permisos.** Todo se queda en la bóveda de la cuenta, y `asset_sources` solo resuelve nombres con el formato de asset.

### Disco externo: decisión del 30/12

`/data` está en la SD (29 GB, 1,7 GB libres). El disco WD (`/mnt/wd`, exFAT, 127 GB libres) **no es adecuado hoy** para las fotos:

1. Es el destino provisional del backup restic: fotos guardadas allí no tendrían copia independiente.
2. exFAT no tiene permisos POSIX ni enlaces, y sacaría las fotos de la historia Git de la bóveda, con lo que el undo dejaría de cubrirlas.
3. Comparte disco con carpetas personales.
4. El montaje es `nofail`: si falta el disco, las fotos desaparecen.
5. La unidad DEV (`ProtectSystem=strict`, `ReadWritePaths=/data/odyssey-dev`) tendría que cambiar, y eso requiere un diff y una autorización.

Por eso el MVP guarda las fotos en la bóveda, en la SD, con cuota baja. Mover el almacén a un volumen propio (ext4, con backup) es un cambio de despliegue para decidir aparte:

```diff
 ReadWritePaths=/data/odyssey-dev
+ReadWritePaths=/mnt/<volumen-odyssey>/assets
+Environment=ODYSSEY_ASSETS_QUOTA_BYTES=<cuota>
```

Además haría falta una implementación de `AssetStore` sobre esa raíz, con un archivo testigo y fallo cerrado si no está montada, y su inclusión en el backup.

## Backup y undo

- Una foto que referencia un fact entra en **el mismo commit Git de la bóveda** que el fact (`git_history._uncommitted_assets`), así que el historial y el undo de la bóveda la cubren.
- El backup restic de `/data/odyssey-dev` incluye la bóveda entera, con `assets/`.
- Borrar un fact o una nota quita la referencia; el archivo se queda, porque otras referencias pueden usarlo.
- **Pendiente:** no hay recolección de fotos huérfanas, las elegidas y retiradas antes de enviar o las que solo aparecen en el chat. La cuota acota su crecimiento.

## Correcciones de la validación móvil (30/12/2026)

Edgar autorizó corregir dos observaciones de la prueba en el móvil. Se reproducen con datos sintéticos; la traza de DEV solo se leyó para el diagnóstico y no se copia aquí.

**1. La foto aparecía en el fact principal y en un fact derivado.**
- Una visita con foto creaba también la nota de un lugar nuevo, con su fact de identidad (`only_if_new`).
- Core envolvía la ejecución del mensaje en `fact_attachments(...)` y pegaba la foto a **todos** los facts.
- Ahora decide el plan, por significado, y Core solo traduce:
  - el agente recibe un `core_context` `message_photos` (mismo mecanismo que la creación confirmada de referencias) con los identificadores de las fotos y ninguna descripción;
  - `submit_plan.facts[].attachments` dice qué fotos pertenecen a cada fact;
  - el adaptador (`AgentWritePlanner._with_photos`) añade la referencia solo a esos facts. Ignora cualquier identificador que no sea una foto de este mensaje, porque es una comprobación técnica y no semántica.
- La lista de fotos se guarda en la preparación durable (`attachments`), así que una unidad que se ejecuta tras un reinicio encuentra la misma foto.
- Desaparece `fact_attachments`; `atomic_facts.photo_reference(nombre)` escribe la referencia y valida el nombre.
- **Copia física única**, comprobada en el test: los bytes se guardan una sola vez, por hash, al subirlos. Un fact solo contiene la referencia y no se copia ningún archivo.

**2. Un texto breve con foto terminaba en una aclaración.**
- Traza de DEV, solo leída:
  - el agente único recibió únicamente el texto, sin ninguna señal de la foto;
  - pidió aclarar si había que proponer o registrar;
  - después Apolo (`apolo.outcome`) redactó esa pregunta.
- La intención no se perdía en ningún clasificador: el planner no sabía que la foto formaba parte del mensaje.
- Con la corrección 1, el agente sabe que el texto acompaña a unas fotos («un texto breve puede nombrar lo que muestran»). Es una orientación, sin regla por frase y sin análisis visual.
- **Efecto semántico no evaluado:** necesita llamadas live, que no están autorizadas. Los tests offline comprueban solo el contrato:
  - con foto, el agente recibe el contexto;
  - sin foto, la entrada no cambia.
- Caso para la batería: REG-PHOTOS-188-FACT, live pendiente.

**Cadena histórica (`chain`).** No tiene ninguna etapa que elija el fact de una foto: las fotos se quedan en el chat.

### Apolo hoy (auditoría, sin retirar nada)

| Responsabilidad | Modo agente único (DEV) | Cadena histórica |
|---|---|---|
| Revisión WRITE antes del commit (`apolo_review_write`) | Retirada desde el 18/12 (adaptador `None`) | Activa |
| Redactar aclaraciones y resultados no completados (`apolo.outcome`, `speaker_id: apolo`) | **Activa**: reformula la pregunta o el resultado que decidió el agente o Core | Activa |
| Respuesta READ | La redacta el agente; viaja en el campo heredado `action.apolo` | Apolo (`apolo_answer`) |
| Confirmación de una escritura completada | Frase del agente (`write_confirmations`) | Apolo |

En la conversación, la aclaración aparece con la identidad de Apolo aunque quien decidió preguntar fue el agente único. Cambiarlo, o retirar `apolo.outcome`, es una decisión aparte.

## Fuera del MVP

- Documentos y archivos no imagen (tarjetas de documento).
- Elegir el bloque editorial de destino.
- Mensajes con foto y sin texto.
- Fotos para Hefesto y agentes personales.
- Un mensaje que responde a una aclaración pendiente sigue el camino de esa aclaración, y sus fotos no se añaden a sus facts.
- El camino n8n heredado valida `attachments` igual que el borde (paridad), pero su nodo hacia el runtime no las reenvía, como ya ocurre con `addressed_agent` y `origin_note_id`.

## Análisis visual: extensión futura (no implementado)

No se implementa ahora:
- exige llamadas live, que necesitan autorización y saldo;
- exige consentimiento explícito para enviar la foto a un proveedor externo, con su interfaz;
- exige gestionar estados y fallos, y mostrar el coste.

No es «muy sencillo».

Diseño previsto:

- **Metadatos por hash, en un sidecar** (p. ej. `assets/.analysis/<nombre>.json`), nunca en el Markdown:

  ```json
  {"asset": "<nombre>", "status": "pending|done|failed|refused", "provider": "openai",
   "model": "<id>", "analyzer_version": "<versión del prompt>", "created_at": "…",
   "cost": {"input_tokens": 0, "output_tokens": 0, "usd": 0}, "description": "…",
   "ocr_text": "…", "tags": ["…"], "consent": {"granted_at": "…", "scope": "external_provider"}}
  ```

- **Sin llamadas repetidas.** El análisis se guarda por nombre, es decir por hash, y por `analyzer_version`. La misma foto no se vuelve a analizar.
- **Opt-in, apagado por defecto.**
  - Requiere un ajuste por cuenta y consentimiento explícito de envío externo.
  - Límites: fotos por día y coste máximo mostrado.
  - Ante un rechazo económico se detiene y marca `failed`, sin reintentar.
- **Uso.** La descripción y el OCR se ofrecerían como contexto *etiquetado como interpretación del modelo*, nunca como hecho del usuario. Se alinea con «IA interpreta; Core ejecuta» y con la evidencia literal antes que las interpretaciones.
- **Tarifas oficiales consultadas (30/12/2026).** El modelo configurado en DEV es `gpt-6-luna`: admite entrada de imagen.
  - Por millón de tokens: entrada 0,10 USD, entrada en caché 0,01 USD, escritura de caché 0,125 USD y salida 0,50 USD.
  - Batch y Flex cuestan un 50 % menos.
  - La página no publica tokens por imagen. El coste por foto hay que medirlo con una llamada autorizada antes de fijar límites.
  - Fuentes: <https://developers.openai.com/api/docs/models/gpt-6-luna>, <https://developers.openai.com/api/docs/pricing> y <https://openai.com/index/introducing-gpt-6-sol-and-luna/>.

## Pruebas

- `tests/runtime/test_hermes_photos.py`:
  - almacén: copia única, cuota, reserva, enlaces;
  - facts con foto y su borrado;
  - recibo, turno y fact;
  - reenvío con el mismo ID;
  - rechazos previos al recibo;
  - `asset_sources`;
  - validación del turno;
  - borde;
  - commit compartido con la foto.
- `tests/odyssey_web_photos.test.mjs`:
  - vista previa, retirada y límite;
  - fallo de subida;
  - fotos en el fact y en el chat, pedidas en un solo lote;
  - **regresión:** el cliente de notas rechazaba las respuestas `note_asset` y `link_preview`, así que añadir una imagen o una tarjeta de enlace a una nota fallaba en el navegador.
- `tests/odyssey_edge_validator_parity.test.mjs`: `attachments` en el fuzz de paridad entre el borde y n8n.
