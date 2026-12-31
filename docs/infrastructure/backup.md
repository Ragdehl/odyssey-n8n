# Backup de Odyssey en la Raspberry

Instalado el 17/12/2026. Copia cifrada diaria con [restic](https://restic.readthedocs.io/) de DEV y PROD al disco externo. Este documento no contiene secretos.

## Qué se copia

| Origen | Contenido |
|---|---|
| `/data/odyssey` | PROD: config, vault (Git), state, runtime, e2e |
| `/data/odyssey-dev` | DEV: vault, state, runtime, `backups/` históricos |
| Volúmenes Docker `odyssey-dev-n8n-data`, `n8n_data` | n8n DEV y PROD (workflows, credenciales cifradas por n8n, base SQLite) |
| `~/.config/odyssey`, `~/.config/systemd/user`, `~/.local/libexec`, `~/.local/bin/odyssey-*`, `/etc/fstab`, unidad DNS-reconcile | Entornos, secretos y unidades para reconstruir los servicios |

Excluido: `runtime/embedding-cache` (se regenera) y perfiles Chromium de E2E. Las bases SQLite vivas y sus `-wal`/`-shm`/`-journal` se sustituyen por una copia consistente: el script toma una instantánea con la API de backup online de SQLite dentro de una transacción de lectura, comprueba `PRAGMA integrity_check` y que el número de filas por tabla coincide con la base en ese instante; si algo falla, la copia aborta. Las instantáneas se guardan en el snapshot bajo `/var/tmp/odyssey-backup-staging/<ruta original>`, con un `sqlite-manifest.json` (tablas, filas y sha256). El staging vive en la SD con permisos 0700 y se borra al terminar; nunca hay datos sin cifrar en el disco externo. El staging necesita en la SD temporalmente el tamaño de las bases (~0,7 GB, sobre todo n8n DEV); con menos espacio libre la copia falla y avisa.

## Dónde y cuándo

- Repositorio: `/mnt/samsung/Odyssey-restic` (disco Samsung NTFS, montado por UUID en `/etc/fstab` con `nofail`; el script exige `mountpoint` y el testigo `/mnt/samsung/.odyssey-backup-target`).
- Contraseña: `/root/.config/odyssey-backup/restic-pass` (root, 0600). **Debe existir una copia fuera de la Raspberry**: sin ella el repositorio es irrecuperable.
- Programa: `/usr/local/sbin/odyssey-backup` + `/usr/local/lib/odyssey-backup/sqlite_snapshot.py`; `odyssey-backup.timer` diario a las 03:30 (`Persistent=true`).
- Retención: 7 diarias, 4 semanales, 6 mensuales (`forget --prune`); los snapshots con etiqueta `keep` no se rotan nunca. Los domingos `restic check --read-data-subset=5%`. Un fallo envía ntfy con el transporte existente.

## Operación

El espacio de la SD (retención de rollbacks de DEV, cachés) lo gestiona [sd-maintenance](sd-maintenance.md), que no escribe en el WD mientras este backup corre.

```bash
systemctl list-timers odyssey-backup.timer      # próxima ejecución
sudo systemctl start odyssey-backup.service     # copia manual
journalctl -u odyssey-backup.service -n 50      # resultado
R="sudo restic -r /mnt/samsung/Odyssey-restic --password-file /root/.config/odyssey-backup/restic-pass"
$R snapshots ; $R check
```

## Restaurar

1. Parar los servicios afectados (`systemctl --user stop odyssey-dev-runtime`, contenedores n8n) — no hacerlo nunca durante una prueba.
2. Restaurar a un directorio vacío: `$R restore latest --target /var/tmp/restore` (opcional `--include /data/odyssey-dev`).
3. Copiar los árboles a su sitio. Para cada base en `sqlite-manifest.json`, copiar `/var/tmp/restore/var/tmp/odyssey-backup-staging/<ruta>` a `<ruta>` y borrar cualquier `-wal`/`-shm` antiguo junto a ella.
4. Permisos: datos de Odyssey `ragdehl:ragdehl`; volúmenes n8n con el UID del contenedor (`1000`).
5. Arrancar servicios y comprobar salud. Los índices derivados se reconcilian con la bóveda al arrancar.
6. Borrar el directorio de restauración (contiene secretos en claro).

Prueba de restauración del 17/12/2026: ver el estado en [functional-roadmap](../architecture/functional-roadmap.md) y el informe [de auditoría](../audits/instruction-recovery-20261217.md#backup).

## Tras un corte de luz

El disco es NTFS: un apagado brusco lo deja marcado como «sucio» y `ntfs3` se niega a montarlo (`mnt-samsung.mount` en failed, `dmesg`: *volume is dirty*). La copia nocturna fallará y avisará por ntfy. Pasos (17/12/2026, ya aplicados una vez):

1. Comprobar sin escribir: `sudo mount -t ntfs3 -o ro /dev/sda1 /mnt/samsung` y `$R --no-lock check --read-data`.
2. `sudo umount /mnt/samsung`, luego `sudo ntfsfix -d /dev/sda1` (limpia la marca; no formatea) o, más completo, `chkdsk /f` desde Windows.
3. `sudo systemctl reset-failed mnt-samsung.mount && sudo systemctl start mnt-samsung.mount` y `$R check`.

## Rotar la contraseña

`$R key add` con la nueva contraseña en un archivo 0600, comprobar acceso, `$R key remove <id-antigua>`, sustituir `restic-pass` y actualizar la copia externa.

## Segunda copia fuera de casa (pendiente de decisión)

Opciones, sin implementar: (a) segundo repositorio restic en el disco exFAT de 465 GB (`sdb1`) sin reformatear, guardado fuera de casa y actualizado periódicamente con `restic copy`; (b) restic a Backblaze B2 o Hetzner Storage Box, cifrado en cliente (coste mensual bajo para ~2 GB); (c) rclone a Google Drive como backend restic. Todas mantienen el cifrado restic; requieren autorización antes de transferir datos a terceros.

Copias previas conservadas: `/mnt/samsung/Odyssey_Backups` (manuales 05–09/12) y `/mnt/samsung/Odyssey-archive/2026-12-17`. El backup histórico DEV `20261207T100931Z-40538429` (918 MB) se eliminó de la SD el 17/12/2026 con autorización del usuario: solo existe en el snapshot restic `37d4cb52`, etiquetado `keep` y `historical-dev-backup-20261207` (restaurar con `--include /data/odyssey-dev/backups`; incluye su `SHA256SUMS`).
