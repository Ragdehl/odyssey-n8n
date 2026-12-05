# Plan acordado — almacenamiento y copias de seguridad de Odyssey

Fecha de acuerdo: 2026-11-25. Este documento es una lista persistente para retomar la estrategia en otras sesiones; NO autoriza por sí solo formatear discos ni borrar datos.

## Situación al redactarlo
- Raspberry Pi 4 con tarjeta microSD de ~32 GB nominales: sistema principal ext4, al ~95% usado (~1.4 GB disponibles).
- Samsung M3 Portable 1 TB, NTFS, UUID `D864D22B64D20C5E`, montado `/mnt/samsung`, ~894 GB libres inicialmente. La recuperación de `$RECYCLE.BIN` (~34 GiB, 57 entradas) se está copiando a `Recuperados_papelera/D/...`; NO borrar la papelera ni su copia por el momento.
- Segundo disco antiguo existente, todavía no conectado/diagnosticado.
- Un disco antiguo sin SMART confirmado no puede ser el único soporte de archivos importantes.

## Secuencia aprobada (sin prisas, reversible)
1. Esperar fin de la recuperación y verificar índice de 57 entradas, tamaños, integridad de archivos, errores E/S y acceso a las fotos. No interrumpir copia; no eliminar papelera original.
2. Obtener salud SMART del Samsung: instalar `smartmontools` y ejecutar `smartctl -d sat -a /dev/disk/by-id/ata-ST1000LM025_HN-M101ABB_E7083G94AEHHS6` verificando identidad; si el puente USB no pasa SMART, documentar limitación. No ejecutar pruebas destructivas.
3. Probar segundo disco por separado; comprobar SMART y alimentación. Para dos discos mecánicos USB simultáneos, preferir hub USB 3.0 con fuente propia; vigilar undervoltage `vcgencmd get_throttled`.
4. Si el Samsung está sano, usar `/mnt/samsung/Odyssey_Backups` para COPIAS verificadas de repositorios, vaults Markdown, configuraciones, scripts, artefactos críticos, datos/volúmenes de n8n y Docker, secretos de forma cifrada y un manifiesto + procedimiento de restauración. Mantener el sistema activo en la SD al principio. Nunca depender solo del Samsung para fotos o datos de Odyssey.
5. Conservar una imagen completa, íntegra y comprobada de la tarjeta microSD antes de migrar; preferir clonado offline de la tarjeta con la Raspberry apagada en otro ordenador y prueba de restauración. Una copia de ficheros en caliente NO es un clon de sistema fiable.
6. Si conviene, después migrar datos voluminosos/no críticos de la microSD de manera progresiva y reversible. Bases de datos/vaults activos idealmente en ext4 en un disco comprobado; NO usarlos directamente en NTFS por semántica POSIX. Estudiar usar el segundo disco para datos activos y el Samsung para backup y media, si ambos son fiables; no formatear ninguno sin autorización adicional expresa.
7. Automatizar backups con verificación periódica + retención, excluyendo cachés reconstruibles, manteniendo un segundo destino de copia independiente. Registrar cuándo se verificó la restauración.

## Seguimiento
- La primera condición pendiente es acabar la recuperación y evaluar SMART; existe recordatorio automático asociado a este hito.
- Antes de modificar montajes permanentes, arranque, particiones, imágenes y contenedores: documentar plan de rollback, comprobar identidad por UUID y asegurar backup y acceso físico.
