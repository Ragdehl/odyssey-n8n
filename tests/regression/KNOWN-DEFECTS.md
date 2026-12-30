# Registro de defectos abiertos de la batería de regresión

Origen: auditoría explícita del 25/12/2026 de la regresión de `aa1d7290` (109 casos semánticos, cada uno contra su `expect`/`not`; `regression_audit check` = AUDIT_COMPLETE con 89 PASS, 10 FAIL_PREEXISTING, 5 INSTABILITY_HISTORICAL y 5 INSTABILITY_ISOLATED, y 38 repeticiones que exige `oracle.repeat`, 0,15 USD), con la evidencia anterior (23/12–24/12) y repeticiones focalizadas. Ningún defecto de esta lista es atribuible a la corrección de grupos desplegada en DEV `b753d22a`. Ninguno está corregido. Los casos siguen en la batería con su oráculo intacto y no se suavizan para que pasen.

## Clases
- **Defecto determinista o casi determinista**: el oráculo falla en (casi) todas las ejecuciones registradas.
- **Inestabilidad histórica demostrada**: el fallo aparece en más de una ejecución independiente (evidencia anterior o repeticiones). El caso lleva `oracle.repeat: 3` y se repite en cada regresión.
- **Inestabilidad aislada**: una ejecución divergente que no reprodujo ninguna repetición (≥ 6). No lleva `repeat`. Se vigila y, si reaparece, pasa a histórica.

## Prioridades
- **P1**: efecto visible incorrecto para el usuario o dato persistente erróneo, de forma determinista o frecuente.
- **P2**: destino, dato o enlace incompleto, o inestabilidad demostrada con impacto en los datos.
- **P3**: aislados o cosméticos.

## Defectos

| ID | P | Clase | Casos | Qué falla | Evidencia | Responsable probable |
|---|---|---|---|---|---|---|
| D01 | P1 | determinista | NAT-MUT-MOVE | El movimiento de un fact es correcto, pero la respuesta al usuario es vacía (`message: null`) | 4/4: 23/12-fin, integral1, integral2, aa1d7290 | Core/composición de la respuesta de `direct_move` (técnico, reproducible offline) |
| D02 | P1 | determinista | REG-ORIGIN-E00, REG-ORIGIN-E01, REG-ENRICH-LOC-NEW | Jerarquía de Viladrau incompleta (sin Osona ⊂ Girona ⊂ Catalunya ni `location_type`) o errónea (Osona ⊂ Barcelona, prohibido) | E00 4/4, E01 6/6 incompletas; LOC-NEW 0/7 correctas (Barcelona 4/7, cadena incompleta 3/7; repetición 25/12 ×3) | agente único, enriquecimiento geográfico |
| D03 | P1 | histórica (`repeat`) | REG-REVIEW-HEFESTO | Una revisión de diseño de esquema la responde Atenea sin relevo a Hefesto | 5/8 sin relevo (integral1 2/3, integral2 1/1, aa1d7290 1/1, repetición 25/12 1/3) | enrutado a agentes (guía/Hefesto) |
| D04 | P1 | histórica (`repeat`) | F4-L-ES, REG-LANG-ES-IN-CA-CONTEXT | Sin preferencia de interfaz, responde en catalán a un mensaje en castellano | F4-L-ES 4/7 (repetición 25/12 1/3); REG-LANG-ES 1/3 y 1/1 (23/12), repetición 25/12 1/3 | idioma de respuesta |
| D05 | P1 | determinista | REG-NAME-M02 (y aviso en A03, A05, A06) | El usuario ve el aviso fijo de Hefesto en inglés; en M02 no ve la explicación pedida | 4/4; pendiente conocido «idioma sin preferencia» | texto fijo del relevo a Hefesto |
| D06 | P2 | histórica (`repeat`) | REG-ORIGIN-J01 | «Hemos plantado los tomates» va a SELF en lugar del proyecto de origen; la reunión queda sin enlace al proyecto | 23/12: 0/8 y 3/5; base 24/12 2/4 en SELF; aa1d7290 1/1; repetición 25/12: SELF 1/3 y en las otras 2 la reunión sin enlace al proyecto | uso de la nota de origen |
| D07 | P2 | determinista | REG-ENRICH-BOOK-EX | Un libro existente nunca se completa con autor, año o género | 11/11 | enriquecimiento de notas existentes (gap conocido del 23/12) |
| D08 | P2 | casi determinista | REG-VOC-BOOK-EX | Falta `publication_year`; a veces crea la persona «García Márquez» (prohibido) | año ausente 8/9; persona 3/9 | enriquecimiento / identidad del autor |
| D09 | P2 | histórica (`repeat`) | REG-WRITE-W02, REG-VOC-VIC-EX | Ubicación nueva sin propiedades de texto (W02) o sin `contained_in` (VIC-EX) | W02: 23/12-fin, aa1d7290, DEV 1/3 y repetición 25/12 2/3 incompletas; VIC-EX: candidato 2/4, DEV 1/3, repetición 25/12 2/3 (Osona sin provincia o sin `contained_in`) | agente único, propiedades geográficas |
| D10 | P2 | histórica (`repeat`) | REG-VOC-PERS-EX | «mi prima Raquel Sint» a veces queda sin enlazar | 4/10 sin enlazar (1/3 por brazo y 2/3 en la repetición del 25/12) | marcado de menciones |
| D11 | P2 | histórica (`repeat`) | REG-WRITE-GROUP-FUTURE, REG-WRITE-GROUP-PAST | «mis hijos» queda `ambiguous` por dudar de si hay hijos no registrados (misma evidencia que los PASS); nunca inventa ni omite miembros | candidato desplegado 3/26 (2/20 y repetición 25/12 1/6, en pasado) | ATLAS, criterio de completitud de conjuntos |
| D12 | P2 | histórica (`repeat`) | REG-NAMEVAR-CONFLICT | Enlaza a Margarita Bonet solo por la variante «Rita», contra evidencia contraria | integral2 24/12 1/4; repetición 25/12 0/3 → 1/7 | identidad por variante de nombre |
| D13 | P3 | aislada | REG-REL-REAL-NONFAMILY | Copió a Raquel los valores de relación de otras personas («amigo», «colega», «prima») | 1/1 en aa1d7290; 0/6 al repetir; base 2/2 correcta. Si reaparece, sube a P1: es un dato inventado | VESTA/propiedades |
| D14 | P3 | aislada | REG-WRITE-G04 | Texto del fact reordenado: «El jueves mi comeré con madre» | 1/1; 0/6 al repetir | marcado de menciones |
| D15 | P3 | aislada | REG-NAT-LIST-ADD-STRING | Enlace a SELF sobre «compañera de trabajo» en lugar de «mi» | 1/1; 0/6 | marcado de menciones |
| D16 | P3 | aislada | REG-WRITE-W03 | Fact derivado con «urbanització» (catalán) en un mensaje en castellano | 1/1; 0/6 | redacción de facts derivados |
| D17 | P3 | aislada | REG-WRITE-W05 | Mataró nueva sin `contained_in` | 1/1; base 3/3 y repeticiones 6/6 correctas | propiedades geográficas |
| D18 | P3 | aislada | REG-VOC-PERS-EX | Prefijo «Alex Test He comido…» en el texto del fact | 1/1; 0/6 | redacción de facts |
| D19 | P3 | intermitente (1/4 tras corrección) | — (piloto `experiments/multiuser_poc/mnemosyne_push_pilot.py`, cuenta sintética dario-guest) | En una activación, Mnemósine explica que «no consta qué relación tiene Berta con Darío» aunque la nota de Berta la describe como su madre; el mensaje no atribuye mal la situación, pero ignora la relación | 1/1 el 27/12 15:19 (`~/.local/state/odyssey/mnemosyne-ui-20261227/push-pilot`); pendiente de reproducir y de ver qué evidencia recibe (contexto de activación frente a lectura de la nota); 28/12 tras el prompt «quién es cada persona y qué relación tiene» (a8d50966): Berta reconocida como «tu madre/su madre» 3/3 (dos pilotos `first_run` y el piloto push), pero en una activación del servicio B Mireia «no consta qué relación tiene con» Noa aunque sus notas dicen que es su hermana (1/4 en total; activación sin traza de herramientas) | Mnemósine (contexto o prompt de activación) |

## Defectos de la batería y del arnés (corregidos el 25/12 en esta rama)
- El README citaba un runner inexistente (`experiments.single_agent.run_physical`). Ahora el runner es `experiments.semantic_reference_lab.regression_battery`.
- 19 casos (F4-*, NAT-*) no tenían oráculo, y esos 19 más los 6 REG-VOC-* vivían fuera del repositorio. Ahora están en `cases/` con su esquema.
- El plan integral del 24/12 omitía 2 casos semánticos de la carpeta (REG-NAMEMATCH-ASSERTED-INFO, REG-NAMEVAR-SUPPORTED). El runner ejecuta ahora todos los casos semánticos por defecto.
- La comparación por huella de persistencia (`compare2/3.py`, fuera del repo) daba «igual» sobre una base defectuosa (15 de 18 casos no superados). No comparaba valores de propiedades, respuestas READ ni respuestas vacías. Ahora el veredicto es explícito por oráculo (`regression_audit`). Ver el README.

## Fuera de esta auditoría
- Identidad J1 («Tomeu» con evidencia incompatible): caso abierto en la rama `fix/identity-incompatible-20261225`, aparcado por Edgar el 25/12.
- `personal_agent` (REG-PA-*): necesita su propio arnés y no lo ejecuta este runner.
