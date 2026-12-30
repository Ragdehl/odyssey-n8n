# Olimpo, Gaia y Quirón: agentes nativos y personales (diseño, 22/12/2026)

Estado: **fase 1 implementada en la rama `feat/olimpo-phase1-20261222`, con los retratos aprobados integrados, sin integrar en `dev` ni desplegar** (diseño en `design/olimpo-20261222`). Las cuatro decisiones abiertas las cerró Edgar el 22/12; ver abajo. Prioridad: por delante de Android (los fragmentos ya están en DEV) ([roadmap](functional-roadmap.md)).

Maqueta estática con datos sintéticos: [mockups/olimpo.html](mockups/olimpo.html) (`?view=olimpo|variants|gaia|quiron|welcome`, `&theme=light`). Capturas a 390 y 1280 px: [olimpo-evidence-20261222](olimpo-evidence-20261222/).

## Decisiones validadas por Edgar (22/12)
- **Concepto:** Odyssey es el viaje vital del usuario. Es el protagonista, como Odiseo, sin imponerle ningún título ni reproducir a Homero literalmente.
- **Reparto visible:**

  | Nombre | Función |
  |---|---|
  | Hermes | agente principal: busca y crea notas, y deriva a otros agentes |
  | Hades | memoria (las almas son las notas) |
  | Cronos | calendario |
  | Iris | visualizaciones |
  | Atenea | guía y soporte |
  | Hefesto | forja de tipos y propiedades |
  | Gaia | creadora de agentes |
  | Quirón | guía personal de aprendizaje, no profesor (alcance corregido el 28/12: [estudio](quiron-viability-study-20261228.md)); sustituye el concepto «Sócrates» |
- **Olimpo:** se abre desde la cabecera, como Hades, Cronos e Iris.
  - Es un catálogo de tarjetas cuadradas compactas, con imagen, nombre y función breve.
  - Los agentes nativos se ven pero no se editan, al menos al principio.
  - Los personales los gestiona el usuario.
  - «+» abre un hilo persistente con Gaia para definir capacidades, nombre (sugerido de la mitología pero libre) e imagen, y para probar y validar antes de guardar.
- **Soporte genérico de agentes personales**, no un sistema específico de profesor:
  - memoria y permisos por usuario;
  - rutas por intención desde los hilos normales;
  - aprobación de los efectos reales cuando corresponda.

  Quirón es el primer caso, y sirve para probar aprendizaje, recorrido y seguimiento con memoria y validación del usuario.
- **Identidad visual C:**
  - escultura clásica reinterpretada en retratos coherentes: iluminación, texturas y un tono pastel con acento por dios;
  - sobria, contemporánea, nada de estética de videojuego;
  - se mantienen el modo oscuro compacto y las etiquetas actuales;
  - bienvenida de Atenea con una imagen evocadora del viaje: «Odyssey — Tu vida. Tu viaje. Tu memoria.»
- **Límites:**
  - Hermes es solo identidad visible: no se añade otra IA ni se cambian, por estética, comportamiento, prompts, modelos o IDs persistentes del motor.
  - No se tocan las Task/Event reales.
  - Ramas acotadas, y autorización antes de integrar o desplegar.

## Compatibilidad de nombres (revisada en `dev` `e3a06308`)

| Nombre visible | Qué existe hoy con ese nombre | Conflicto | Propuesta (sin cambiar IDs internos) |
|---|---|---|---|
| **Hermes** | Sección `HERMES` (interpretación y referencias) del prompt del agente único; etapa `hermes` de la cadena histórica (`progress.js`, `product_presentation.py`); en DEV el agente se muestra como «Agente Odyssey» (`journey.ai.agent.name`); el agente de conversación persistido es `odyssey` (`conversation_agents.py`) | Bajo. El agente único ya ejerce el papel de Hermes, así que el nombre encaja | Cambiar solo las etiquetas visibles: `journey.ai.agent.name` y el hablante de los hilos pasan a «Hermes». El ID persistido sigue siendo `odyssey` y el prompt no cambia. La etapa histórica `hermes` (solo en modo `chain`) se mostraría como «Hermes · referencias» |
| **Gaia** | Etapa interna `gaia` (identidades de notas nuevas: `gaia-identity*.txt`, `reference_preflight.py`, `write_pipeline.py`); etiqueta visible «Gea» en es, «Gaia» en ca/en, «Gaïa» en fr | **Sí.** Dos papeles distintos con el mismo nombre visible confundirían el recorrido de la petición | La creadora de agentes es «Gaia» en todos los idiomas (Edgar escribe «Gaia»). La etapa interna conserva su ID y prompts, pero su etiqueta pasa a «Hermes · identidades», porque es parte de la preparación. **Decisión de Edgar** |
| **Cronos** | Etiqueta del reino calendario y de la etapa temporal interna `kronos` | No | Sin cambios |
| **Hades / Iris** | Reinos de notas y visualizaciones | No | Sin cambios |
| **Atenea** | Guía conversacional `athena_guide` y etapa histórica `atenea` (orientación de tipos) | Ya resuelto: las dos se muestran como «Atenea» | Sin cambios; aparece en la bienvenida |
| **Hefesto** | Forja (`hefesto` en `conversation_agents.py`) | No | Sin cambios; pasa a ser una tarjeta del Olimpo |
| **Quirón** | Nada | No | Nuevo. «Sócrates» queda como nombre de trabajo retirado en roadmap y docs |
| **Olimpo** | Nada | No | Nuevo reino de cabecera |

Las traducciones de estos nombres visibles (es/ca/fr/en) irían en `ui-text.js`, como hoy.

## Arquitectura propuesta: agentes personales genéricos
Se reutiliza lo que ya existe; no hay un orquestador nuevo.
- **Estado de conversación:** `conversation_agents.py` ya guarda qué agente atiende un hilo (`odyssey`, `hefesto`) en un archivo aparte de la transcripción, con relevo y retorno explícitos.
  - Un agente personal sería `agent: "personal"` con `agent_id`.
  - El conjunto `AGENTS` se amplía con su contrato, como prevé [conversation-agents](conversation-agents.md).
- **Definición del agente**, por cuenta y espacio, aparte de la bóveda: `personal-agents/<ws_digest>/<agent_id>.json`. Contiene:
  - `{agent_id, name, image, description, instructions, capabilities, created_at, updated_at, revision}`;
  - las instrucciones las redacta Gaia con el usuario;
  - `capabilities` es una lista cerrada de capacidades técnicas: leer notas, memoria propia, proponer escrituras, calendario y recordatorios;
  - el **modelo y el esfuerzo son los del runtime**, y el usuario no los elige.
- **Memoria propia:** almacén por cuenta y agente, fuera de la bóveda; decidido por Edgar el 22/12. Ver [Memoria de agente](#memoria-de-agente-diseño-genérico).
- **Permisos y efectos:**
  - El agente personal **no escribe**. Cuando quiere guardar algo, propone una escritura que va por el camino normal (agente único y Core) con la confirmación del usuario.
  - La lectura reutiliza las herramientas de lectura del agente único, limitadas a las notas del propio usuario.
  - Calendario y recordatorios están desactivados por defecto; nada toca Task/Event sin aprobación.
- **Seguimiento:** el [seguimiento de hilos](thread-follow-up.md) (pendiente, resuelto o cerrado) sirve tal cual para las sesiones con Quirón. Un recorrido de aprendizaje con una sesión pendiente se ve igual que cualquier hilo pendiente.
- **Gaia:** es un hilo persistente que sigue el patrón de Hefesto: borrador → prueba simulada → validación del usuario → guardar.
  - La prueba ejecuta el agente con datos sintéticos o de solo lectura y muestra qué haría, sin escribir nada.
  - Guardar es una confirmación explícita, como publicar un esquema en Hefesto.
- **Rutas por intención:** el agente único ya nombra quién atiende cada unidad (`units[].agent`: `hefesto`, `guide`).
  - Añadir agentes personales a esa lista **cambia el prompt efectivo del agente único**. Requiere la lectura de la cadena ([odyssey-prompt-design](../../.agents/skills/odyssey-prompt-design/SKILL.md)) y la aprobación de Edgar.
  - Por eso queda en una fase posterior. Antes se entra a un agente personal de forma directa: «Hablar con Quirón» desde el Olimpo.

## Fases incrementales (cada una en su rama, con pruebas y aprobación antes de integrar)
1. **Olimpo visible, sin cambio de comportamiento:**
   - botón en la cabecera, catálogo de nativos de solo lectura y retratos;
   - «Hermes» como etiqueta del agente principal y Gaia, etiquetas según lo que se decida arriba;
   - bienvenida de Atenea con la imagen del viaje.

   Sin prompts ni IDs nuevos.
2. **Registro de agentes personales y hilo con Gaia:** definición, prueba simulada y guardado, más la ficha del agente (memoria visible y borrable, permisos). Todavía sin rutas. **Implementada en `feat/olimpo-phase2-20261223`, sin integrar:** [capacidades, contrato y fase 2](agent-capabilities.md). Los permisos ya no son una lista plana: cada capacidad es una herramienta acotada o una delegación en un especialista, con modos y consentimiento.
3. **Conversación directa con un agente personal:** «Hablar con Quirón» abre un hilo cuyo estado nombra al agente. Los efectos reales van por propuesta y confirmación. Se reutiliza el seguimiento.
4. **Quirón como caso de referencia:** recorrido de aprendizaje, memoria, seguimiento y validación del usuario, con regresiones sintéticas.
5. **Rutas por intención desde los hilos normales:** requiere cambio del prompt del agente único, autorizado aparte, y batería de enrutado (`REG-ROUTE-*`).

## Identidad visual: estado de la exploración
- **Maqueta:**
  - retratos SVG paramétricos con textura de mármol, luz cálida desde arriba a la izquierda, fondo pastel y acento por dios, y un atributo reconocible: pétaso alado, corona, velo, arcoíris, casco, gorro de herrero, corona de hojas o laurel;
  - tres tratamientos de la misma pieza: A busto, B medallón y C relieve tonal.
- **Propuesta:**
  - A (busto) para las tarjetas del Olimpo y las fichas;
  - B (medallón) para cabecera, hilos y bienvenida;
  - C (relieve) queda para estados secundarios, por ejemplo agentes desactivados.
- **Límite honesto:** los SVG son marcadores de dirección de arte, no los retratos finales. Para retratos escultóricos de verdad hace falta generar o encargar imágenes. Usar un modelo de imagen supone proveedor y coste, y es decisión de Edgar.
  - Los retratos finales irían como recursos estáticos propios (WebP o AVIF, unos 256 px, menos de 30 KB cada uno), sin cargas externas, respetando la CSP.
- **Bienvenida:** horizonte marino al atardecer, una vela pequeña y una ruta punteada de estrellas (los recuerdos). Encima, la marca «Odyssey — Tu vida. Tu viaje. Tu memoria.», el saludo de Atenea y las tarjetas de los reinos con su retrato.

## Decisiones de Edgar (22/12, cierran las abiertas)
1. **Nombres:** la etapa interna de identidades se muestra como «Hermes · identidades» (ca «Hermes · identitats», fr «Hermès · identités», en «Hermes · identities»). «Gaia» queda reservada para la creadora de agentes y los IDs internos no cambian. Además, Edgar pide una auditoría del agente único Hermes (prompt efectivo, secciones heredadas, coherencia, herramientas, trazas), primero como auditoría y propuestas, sin tocar prompts ni modelos y sin bloquear la fase 1: [auditoría](../audits/hermes-single-agent-audit-20261222.md).
2. **Retratos:** se aprueba la estética de escultura clásica reinterpretada, con bustos en las tarjetas y medallones coherentes en los avatares. Hay que explorar alternativas, y un gasto no definido requiere presentar una estimación antes de incurrir en él (ver [Retratos](#retratos-aprobados-e-integrados-2212)).
3. **Memoria propia por agente:** separada de la bóveda, revisable por el usuario, aislada por cuenta y agente, persistente entre hilos y genérica (ver [Memoria de agente](#memoria-de-agente-diseño-genérico)).
4. **Tarjeta «+»:** se muestra ya en la fase 1, deshabilitada y marcada como «Próximamente». Se habilita con Gaia en la fase 2.

## Fase 1 implementada (rama `feat/olimpo-phase1-20261222`)
- **Cabecera:** cuarto destino «Olimpo», después de Hades, Cronos e Iris. Las cuatro columnas caben incluso a 320 px.
- **Catálogo:** las siete tarjetas de nativos (Hermes, Hades, Cronos, Iris, Atenea, Hefesto y Gaia) son de solo lectura, sin acciones.
  - Cada una muestra su retrato escultórico aprobado (ver [Retratos](#retratos-aprobados-e-integrados-2212)). Si un retrato no carga, queda el fondo tonal con el icono del reino.
  - La tarjeta «Nuevo agente» está deshabilitada (`disabled` y `aria-disabled`) y marcada «Próximamente».
- **Nombres visibles:**
  - el agente principal pasa a llamarse «Hermes» en hilos, en el recorrido, en el coste, en «Volver a…», en «Hermes está trabajando…» y en el placeholder;
  - la etapa `gaia` se muestra como «Hermes · identidades».

  Los IDs `odyssey` y `gaia`, los prompts y los modelos no cambian.
- **Bienvenida:** la imagen del viaje (mar al atardecer, vela, ruta de estrellas) aparece sobre el primer mensaje de Atenea, con «Tu vida. Tu viaje. Tu memoria.». La guía de reinos añade Olimpo.
  - Los textos de la bienvenida que ya están guardados no cambian.
- **Técnica:** el código vive en `notes.js`, como la revisión y el seguimiento, para no añadir rutas estáticas nuevas a n8n ni al edge. El SVG se construye con `createElementNS`, sin `innerHTML`, y los tonos van en CSS, sin estilos en línea. Se respeta la CSP actual.
- **Pruebas:**
  - JS: 239 pasan, incluidas dos nuevas (el catálogo es de solo lectura con «+» deshabilitado; Hermes es solo un nombre visible, y los IDs se conservan).
  - Web estática, rutas públicas y edge: 65 pasan.
  - Las aserciones que cambian lo hacen a propósito: cuatro destinos, «Hermes» y la imagen del viaje.
- **Capturas** (Chromium a 320, 390 y 1280 px, oscuro y claro, sin backend; es un smoke visual, no un E2E): [phase1](olimpo-evidence-20261222/phase1/).

## Hermes, el mensajero (Edgar, 22/12)
Hermes es el mensajero que conecta al viajero con su memoria. No crea las experiencias: las interpreta, las conecta, las transmite a Hades y permite recuperarlas.
- **Matiz de Edgar:** lo que más importa es la referencia mitológica, «intermediario entre el mundo de los vivos y el reino de Hades».
- **Tarjeta compacta** (`olimpo.agent.hermes.role`): «Mensajero entre los vivos y el reino de Hades.»
  - ca: «Missatger entre els vius i el regne d’Hades.»
  - fr: «Messager entre les vivants et le royaume d’Hadès.»
  - en: «Messenger between the living and the realm of Hades.»
- **Descripción completa** (`olimpo.agent.hermes.description`, texto emergente y accesible de la tarjeta; servirá para la ficha cuando exista): «Intermediario entre el mundo de los vivos y el reino de Hades. Conecta tus experiencias y conocimientos con tu memoria.», con traducciones naturales en ca, fr y en.
- Es solo un cambio de interfaz y documentación: el nombre, los IDs, el modelo y el prompt no cambian.

## Selección explícita con @ (22/12)
Para dirigirse a un agente concreto se escribe `@Nombre`, a partir de un registro de agentes autorizados por usuario; sin `@` se mantiene el enrutado automático. Ver el [diseño de @menciones](agent-mentions.md), pendiente de revisión.

## Retratos aprobados e integrados (22/12)
- **Origen:** Edgar aprobó ocho retratos generados en ChatGPT (sin API ni gasto de Odyssey):
  - Hermes, con el original exacto;
  - Atenea, Gaia, Hades y Cronos;
  - Hefesto, en su última versión sin gafas;
  - Iris y Quirón, en sus últimas versiones aprobadas.

  Los PNG originales están en su biblioteca, fuera del repositorio. La estimación de gasto de la versión anterior de este documento queda sin efecto: no se ha generado nada por API.
- **Archivos:** 16 WebP en `odyssey_web/portraits/`. Antes de copiarlos se comprobaron uno por uno el SHA-256, los bytes y las dimensiones contra el [manifest.json](olimpo-evidence-20261222/portraits/manifest.json), que guarda también los nombres, tamaños y SHA-256 de los originales.
  - `<nombre>.webp` (480×640, 3:4) conserva la composición del original y se usa en la tarjeta o la ficha.
  - `<nombre>-avatar.webp` (160×160) es cuadrado y está centrado en el rostro, para hilos y cabecera.
- **Uso:**
  - **Tarjetas de Olimpo:** composición 3:4 recortada al cuadrado con `object-fit: cover`, centrada en `50% 16%` para mantener el rostro y el atributo de cada dios.
  - **Hilos:** avatar del hablante. Hermes usa el ID `odyssey` y Atenea el ID `athena_guide`; los IDs no cambian. Apolo y Atlas conservan sus retratos anteriores.
  - **Cabecera:** cada reino muestra el avatar de su dios (Hades en Notas, Cronos en Calendario, Iris en Insights). Olimpo mantiene su icono de templo, y el chat, el del hablante activo.
- **Quirón:** su retrato es un recurso para la fase de mentor. Se sirve y se versiona, pero **no aparece en el catálogo ni como agente funcional**; las pruebas lo comprueban.
- **Servicio y CSP:** son archivos locales del mismo origen, así que encajan en `img-src 'self'` sin cambiar la CSP.
  - El edge del runtime ya publica cualquier archivo de `odyssey_web/` con extensión conocida; se añade el tipo `image/webp`.
  - Las 16 rutas figuran en el inventario explícito de rutas DEV, en el workflow estático de n8n (generadas con un bucle a partir de una lista explícita) y en la huella de activos web del operador.
  - El render del workflow en el contenedor n8n desechable, sin red, da 37 webhooks: los 21 anteriores más los 16 retratos, todos conectados a la respuesta.
- **Ruta pública genérica (Edgar, 22/12, pendiente de aplicar en Cloudflare):**
  - El primer despliegue (`46f64e7a`) se revirtió a 5b4a58e0, porque la regla de DEV del túnel no tenía las 16 rutas y en el DEV público los retratos habrían dado 404.
  - En vez de enumerar archivos, el inventario tiene una sola entrada, `GET /api/portraits/{portrait}.webp static`. En el túnel es una única alternativa fija y anclada, dentro de la expresión exacta del resto de rutas: `portraits/[a-z0-9-]{1,64}\.webp`.
  - Admite un solo segmento de minúsculas, dígitos y guiones, con extensión `.webp`, directamente bajo `/api/portraits/`. No admite puntos, barras ni subdirectorios, así que no hay traversal.
  - El parser solo acepta esa alternativa por igualdad exacta; cualquier otra regex sigue siendo DRIFT.
  - El edge solo publica `.webp` con esa misma forma bajo `portraits/`. Son archivos normales, no symlinks, indexados al arrancar; un nombre desconocido da 404.
  - El operador expande la entrada a los retratos que existen para la huella web, la comprobación de n8n y la de publicación. n8n, como origen de reserva, conserva la lista explícita, y la comprobación exige que coincida con los archivos.
  - Access y PROD no cambian.
  - **Retratos privados:** esta ruta es solo para los retratos nativos que vienen con el código. Un retrato de un agente personal es dato de la persona: se servirá por un endpoint autenticado y por persona, nunca dentro de `odyssey_web/portraits/` ni por esta ruta estática.
- **Peso:** unos 380 KB por apertura de Olimpo (siete tarjetas) y 7 KB por avatar. El edge sirve las imágenes con `no-store`, como los iconos PNG; versionar también las imágenes para cachearlas sería una mejora aparte.
- **Corrección de la fase 1:** a 320 px el subtítulo largo de Olimpo se metía bajo la navegación. Ahora el bloque del título puede encogerse y el subtítulo se recorta con puntos suspensivos.
- **Capturas** (Chromium sin backend, oscuro y claro, a 320, 390 y 1280 px): [portraits](olimpo-evidence-20261222/portraits/).
  - Incluyen tarjetas, cabeceras de Notas y Calendario, y un hilo sintético con los avatares ([thread-smoke.html](olimpo-evidence-20261222/portraits/thread-smoke.html)).
  - El arnés precarga los retratos para que la captura no dependa del reloj virtual de Chromium headless.
  - La captura «390 claro» de `phase1/` salió idéntica a la oscura, porque el arnés no fijaba la preferencia guardada (`odyssey.appearance`); la buena es la de `portraits/`.

## Medallones, medalla del Olimpo y fichas (23/12/2026)
Petición de Edgar tras probar Olimpo en DEV. Rama `feat/olimpo-identity-20261223`. Solo cambia la identidad visible: no se tocan prompts, modelos, IDs ni el enrutado.
- **Cabeceras de reino:** Hades, Cronos e Iris muestran el medallón que sujeta la ropa de su dios en el retrato aprobado (Cerbero, reloj de arena, gráfica), no la cara.
  - Son recortes circulares (96 px, alfa) de la tarjeta aprobada; los originales, las tarjetas y los avatares del chat no cambian y no se ha regenerado ninguna imagen.
  - Procedencia (centro, radio y hashes): [medals.json](olimpo-evidence-20261222/portraits/medals.json).
  - Se sirven por la ruta genérica `portraits/[a-z0-9-]{1,64}.webp`: no hace falta cambiar Cloudflare.
- **Actualización 24/12 (Edgar):** los recortes de broche se sustituyen por el diseño más reciente aprobado, tres monedas doradas (Cerbero, reloj de arena y gráfico de barras). Edgar extrajo los PNG originales a WebP de 192×192 con transparencia, sin regenerarlos, y los verificó por SHA256 en la Raspberry (`approved-medals-20261224`).
  - Se copian byte a byte con los mismos nombres y URL (`portraits/{hades,cronos,iris}-medal.webp`; SHA256 `daa758ad…`, `ae6c68d0…`, `cd2f38ff…`).
  - Se muestran al mismo tamaño en la cabecera (32 px; 192 px da nitidez a 2x y 3x).
  - El borde sirve los retratos con `no-store` y no hay service worker, así que la misma URL muestra la moneda nueva al recargar.
  - Los iconos de navegación y los retratos del Olimpo no cambian.
- **Olimpo:** junto al título, una medalla de bronce en CSS con el templo del icono existente. Los iconos de navegación siguen siendo compactos.
- **Fichas:** cada tarjeta abre una ficha genérica de solo lectura que servirá también para agentes personales.
  - Contenido: retrato, nombre, función breve, «En Odyssey», «Con tu memoria», «Qué puede hacer ahora», «Más adelante» (solo si hay capacidades futuras) y «En la mitología» (datos clásicos bien establecidos).
  - En 4 idiomas (es/ca/fr/en), con «Volver al Olimpo»; un cambio de idioma conserva la ficha abierta y la pestaña Olimpo vuelve siempre al catálogo.
  - Lo actual y lo futuro van en secciones distintas: lo futuro nunca aparece como disponible.
- **Acción de la ficha**, derivada solo de los datos de cada agente (sin casos por nombre):
  - agente conversacional con mención `@` (`ADDRESSABLE_AGENTS`: Hermes, Atenea, Hefesto) → «Hablar con …»: abre un hilo nuevo en borrador con la mención ya escrita. No se crea ni guarda nada hasta enviar, y el envío usa el `addressed_agent` existente;
  - reino sin conversación propia (Hades, Cronos, Iris) → «Abrir el reino de …»;
  - ni lo uno ni lo otro (Gaia, y Quirón como primer agente personal previsto) → «Próximamente», desactivado.
- **Quirón** aparece en «Tus agentes» como tarjeta «Próximamente», con su ficha; no se presenta como agente operativo.
- **Pruebas:** JS 252 (fichas, volver, idioma, acciones, borrador sin envío, medallones); rutas, edge y operador 91. Capturas a 390 y 1280 px: [olimpo-evidence-20261223](olimpo-evidence-20261223/).
  - El arnés de capturas fuerza la decodificación síncrona de imágenes: con `decoding="async"` y el reloj virtual, Chromium headless pinta a veces las tarjetas sin retrato. Es un artefacto del arnés, no del producto.

## Memoria de agente (diseño genérico)
Sirve igual para Quirón, para futuros agentes personales y, más adelante, para los nativos. No es específica de Quirón.
- **Dónde:**
  - `agent-memory/<sha256(workspace)>/<agent_id>.json`, en la raíz de la cuenta, junto a `conversation-agents/` y `follow-up/`;
  - fuera de la bóveda Markdown y del índice de notas;
  - aislada por cuenta y agente: ningún agente lee la memoria de otro.
- **Qué contiene:** entradas pequeñas con `{id, kind, text, created_at, updated_at, source, status}`.
  - `kind`: `instruction` (cómo quiere el usuario que actúe), `decision` (lo acordado), `criterion` (preferencias y criterios), `state` (por dónde va un recorrido) o `pending` (algo que el agente se deja para más tarde).
  - `source` guarda la procedencia: `{conversation_id, request_id}` del turno, o `user` si lo editó el usuario.
- **Quién escribe:**
  - el agente, solo dentro de sus permisos y solo memoria operativa, a través de una operación Core con revisión (`expected_revision`) y escritura atómica;
  - el usuario puede ver, editar y borrar cualquier entrada desde la ficha del agente.
- **Qué no es:**
  - Los conocimientos y facts del usuario siguen en Hades por el flujo normal de escritura (agente único y Core, con su confirmación).
  - La memoria no duplica facts ni se convierte en notas.
  - Un `pending` no se ejecuta solo: se muestra como pendiente (puede alimentar el seguimiento) y requiere una petición o confirmación del usuario. Tampoco amplía permisos.
- **Uso:** al abrir un hilo con el agente, Core le entrega su memoria como contexto de solo lectura, limitada en tamaño y marcada con su procedencia. Una instrucción de la memoria no puede ampliar capacidades ni saltarse confirmaciones.
- **Fase:** se implementa con el registro de agentes y Gaia (fase 2) y se prueba con Quirón (fase 4).

## Ajustes de interfaz pedidos por Edgar (23/12, rama `feat/olimpo-ui-polish-20261223`)
Cambios pequeños y separados de la fase 2. Solo tocan la presentación; no cambian estados de backend, prompts ni modelos.
1. **Lista de conversaciones:**
   - se quita el círculo técnico antiguo;
   - el estado técnico sigue como texto en la tarjeta y en «El viaje de tu mensaje», y en `data-technical-state` y `aria-busy` mientras se ejecuta;
   - el seguimiento es un botón con color y palabra (ámbar «Pendiente», verde «Resuelto» o «Cerrado») que abre el hilo.
2. **Acción de revisión:**
   - muestra una bandera y «Notificar un problema» (ca «Notifica un problema», fr «Signaler un problème», en «Report a problem»);
   - si la revisión ya existe, «Ver revisión» (ca «Obre la revisió», fr «Ouvrir la révision», en «Open the review»), con su propia ayuda accesible;
   - nunca se parece a «El viaje de tu mensaje»;
   - el enlace al mensaje original no cambia.
3. **Medallones:**
   - el código de `dev` ya los muestra solo junto al título, arriba a la izquierda. Los iconos de navegación, arriba a la derecha, siguen siendo iconos de línea, y una prueba nueva lo fija;
   - los medallones son los recortes de los broches de los retratos aprobados ([medals.json](olimpo-evidence-20261222/portraits/medals.json)). No se ha regenerado nada;
   - no hay otros recursos de broches en el repositorio ni en el WD.
4. **Emblema de Odyssey (logo 3, elegido por Edgar el 23/12): brújula dorada sobre morado.**
   - Se usa el recorte aprobado tal cual: `odyssey_web/portraits/odyssey-compass.webp`, 384×384, SHA256 `81f8a10c…4697f`, copiado del WD `approved-brand-20261223/`.
   - Hay una versión de 96 px (`odyssey-compass-96.webp`, 3 KB, solo reescalada) para mostrarla entre 24 y 44 px con nitidez a 2x.
   - **Dónde aparece:** sustituye a la constelación SVG en la cabecera del menú lateral y acompaña a la palabra «Odyssey» en la imagen de bienvenida.
   - **Dónde no:** el retrato de Hermes, los iconos de navegación, los medallones de los reinos y los iconos PWA no cambian.
   - Un círculo recorta solo las esquinas oscuras del cuadrado. Se ha comprobado a 24, 32 y 44 px en los temas claro y oscuro (`emblem-sizes-1280-ca.png`).
   - Se sirve por la ruta genérica existente `portraits/[a-z0-9-]{1,64}\.webp`; la lista estática de n8n también incluye los dos archivos. Sin cambios en Cloudflare.
   - **Pendiente, si Edgar lo quiere:** el favicon e iconos PWA/APK (PNG 192/512/maskable), que hoy conservan el diseño anterior.

**Capturas** (Chromium, datos sintéticos con `fetch` simulado, 390 px es oscuro y 1280 px ca claro): [ui-polish](olimpo-evidence-20261223/ui-polish/). Es un smoke visual, no un E2E.

## Fase 2 (23/12, rama `feat/olimpo-phase2-20261223`)
Ver [agent-capabilities](agent-capabilities.md): el inventario de capacidades reales, el contrato de permisos, el ciclo con Gaia, la memoria propia, el contrato de delegación y relevo para la fase 3, la revisión de resultados, la seguridad entre cuentas, las pruebas y las decisiones abiertas.

## Personalidad, relevos visibles y expresiones (preferencia de Edgar 23/12; diseño en cola, nada implementado)
**Personalidad reconocible y sutil.** Cada dios tiene una voz breve basada en su mito y adaptada a su utilidad:

| Agente | Voz |
|---|---|
| Hermes | joven, ágil, ingenioso, directo y cercano |
| Atenea | serena, sabia, estratégica y empática |
| Hefesto | artesano práctico, franco y meticuloso; algo seco, pero no brusco |
| Gaia | cálida, creativa y curiosa |
| Iris | luminosa, expresiva y observadora |
| Quirón | mentor paciente, exigente con cariño y alentador |
| Mnemósine | contemplativa, delicada y curiosa sin presionar |
| Hades y Cronos | si llegan a tener voz propia (hoy son reinos): sobrio y preciso (Hades), metódico y conciso (Cronos) |

- **Capa de presentación independiente:**
  - unas 2–3 líneas `VOICE` por agente, separadas del contrato funcional y de seguridad, que no cambian;
  - sin lenguaje grandilocuente ni prompts inflados;
  - siempre en el idioma de la persona;
  - la voz nunca justifica inventar, prometer ni omitir información.
- **Hermes:** su prompt recién validado no cambia sin aprobación específica de Edgar; su voz queda en cola y necesitará medición live. Atenea, Hefesto y Gaia también se miden antes de integrar.
- **Agentes personales:** Gaia acordará con la persona su tono, con rasgos de una lista breve más una nota libre corta (`definition.voice`). Es la misma capa: no da permisos ni cambia la misión.

**Relevos visibles, solo cuando aportan valor.**
- **Cuándo se muestra un intercambio:** solo cuando ocurre un relevo real que ya existe en el sistema (selección del agente único, `conversation_agents`, mención `@`), por ejemplo:
  - Hermes: «Atenea, ¿puedes revisar esto?»;
  - Atenea: «Claro, Hermes…».
- **Speaker:** cada frase la dice su propio speaker, con su avatar, y lleva el contexto localizado.
- **Lo que no se hace:**
  - inventar colaboración ni resultados;
  - lanzar turnos de IA nuevos solo por teatro;
  - mensajes redundantes.
- **Cómo se producen las frases:** son fijas y localizadas, sin IA, como el aviso actual de relevo a Hefesto. La única IA es la del agente que responde.
- **Delegaciones triviales** (fase 3): se quedan en «El viaje de tu mensaje», no en el hilo.

**Catálogo de expresiones SVG estáticas** (solo diseño y maqueta):
- **Repertorio:** un pequeño conjunto de ilustraciones de la marca Odyssey: `smile`, `idea`, `surprise`, `empathy`, `celebration` y `caution`. Son SVG estáticos del repositorio, con el estilo de línea de los iconos actuales y el color del speaker.
- **Cómo se pide:** una IA podría devolver, opcionalmente, un identificador estructurado (`expression`, un `enum` del esquema) y la interfaz pinta el SVG estático correspondiente. Lleva `aria-label` localizado («Celebración»), o es decorativo cuando el texto ya lo dice.
- **Límites:**
  - nunca SVG ni HTML generado por IA;
  - nunca sustituye al texto;
  - como mucho una expresión por turno;
  - nada si no aporta.
- **Siguiente paso:** maqueta visual de los 6 SVG para que Edgar los apruebe; después, un campo opcional en la salida de un agente concreto, medido antes de integrar.
