# Mantenimiento de la SD de la Raspberry

Este mecanismo se escribió el 31/12/2026, cuando la SD estaba al 95% y quedaban 1,6 GB libres. La política se ejecutó una vez de verdad ese día a mano, y el timer quedó instalado y habilitado el 31/12/2026, con la primera ejecución periódica el 01/01/2027 hacia las 05:15. Este documento no contiene secretos ni datos personales.

Hay tres piezas, con el mismo patrón que el [backup](backup.md):
- el programa `scripts/odyssey_sd_maintenance.py`, instalado como `/usr/local/sbin/odyssey-sd-maintenance`;
- la unidad `deploy/odyssey-sd-maintenance.service`;
- el timer `deploy/odyssey-sd-maintenance.timer`, diario a las 05:15 con `Persistent=true`, después del backup de las 03:30.

## Política de retención efectiva

| Categoría | Ejecución diaria automática | Por qué es seguro |
|---|---|---|
| Cachés `~/.cache/pip`, `~/.cache/virtualenv`, `apt-get clean`, `docker builder prune` (solo la caché no usada) | Se borran | Las herramientas las regeneran |
| Versiones del CLI de Claude (`~/.local/share/claude/versions`) | Se conservan la versión actual (`~/.local/bin/claude`) y la más nueva; se borra el resto si ningún proceso la ejecuta | Se reinstalan con el instalador |
| Releases de Codex (`~/.codex/packages/*/releases`) | Se conserva `current`; se borra el resto si ningún proceso la ejecuta | Igual |
| Rollbacks de DEV (`/data/odyssey-dev/runtime/rollback-*`) | Se quedan en la SD los **3 más recientes** (según la fecha del nombre). Los anteriores se archivan en el WD (`/mnt/wd/Odyssey-archive-auto/dev-rollbacks/`) y se borran de la SD **solo después de verificarlos** | También están en los snapshots restic de `/data/odyssey-dev` |
| Evidencia (`~/.local/state/odyssey`), worktrees, imágenes Docker, `.venv` | **Solo informe** (`candidates` en el informe) | Puede ser trabajo activo o no integrado: decide una persona |

Lo que nunca se toca: PROD (`/data/odyssey`), las bóvedas y el estado de DEV, los secretos, los worktrees y las ramas. Tampoco cualquier árbol con un fichero modificado en las últimas 24 h. Se ignoran los `-shm` de SQLite que deja el backup nocturno: este abre todas las bases de `/data/odyssey-dev`, también las de las copias de rollback, y por eso esas copias no son inmutables y **no se deduplican con enlaces duros**.

## Verificación de cada archivo

El orden es este, y si algo falla el original se conserva y la ejecución termina con error y alerta:
1. Lista de sha256 de cada fichero original.
2. `tar` a `.tar.partial`, `fsync` y renombrado.
3. `tar --compare` contra los originales.
4. Relectura del tar desde el disco, descartando antes la caché de página, comparando el sha256 de cada miembro con la lista del paso 1.
5. Escritura de `NAME.tar.sha256`, `NAME.files.sha256` y una línea en `MANIFEST.tsv`, que incluye el comando de restauración.
6. Solo entonces se borra el original.

La ejecución es idempotente. Si un tar ya existe y coincide, se reutiliza; si existe y no coincide, no se borra nada.

## Guardas del disco externo

Son las mismas que usa `odyssey-backup-wd`:
- montado en `/mnt/wd`, exFAT, UUID `5C97-CF93`, en RW;
- existe el testigo `.odyssey-backup-target`;
- al menos 20 GB libres;
- ningún backup en curso.

Si alguna falla, los rollbacks se quedan en la SD y el informe dice por qué. exFAT no guarda enlaces duros ni permisos Unix, y por eso todo se archiva en `tar`. Antes de archivar a mano, conviene `sudo umount /mnt/wd && sudo fsck.exfat -n /dev/sdb1 && sudo mount /mnt/wd`, siempre sin forzar el desmontaje y fuera del horario del backup.

## Alertas e informes

- Cada ejecución deja un JSON en `~/.local/state/odyssey/sd-maintenance/runs/`.
- La ejecución periódica (`--quiet-ok`) avisa por ntfy en tres casos:
  - la SD está al **85%** o más (🟢);
  - está al **92%** o más (🚧);
  - ha habido algún error (🚧).
- Si el programa termina mal, `OnFailure` reutiliza la plantilla `odyssey-backup-alert@`.

## Operación

```bash
sudo /usr/local/sbin/odyssey-sd-maintenance policy             # dry-run: qué haría
sudo systemctl start odyssey-sd-maintenance.service             # ejecución real ahora
systemctl list-timers odyssey-sd-maintenance.timer              # próxima ejecución
journalctl -u odyssey-sd-maintenance.service -n 50
# Archivado manual con la misma verificación (por ejemplo, evidencia cerrada):
sudo /usr/local/sbin/odyssey-sd-maintenance archive --label Odyssey-archive-AAAAMMDD \
  --name evidence-X --parent ~/.local/state/odyssey X            # añadir --apply para actuar
```

Instalar o actualizar desde un checkout de `dev`:

```bash
sudo install -m 0755 scripts/odyssey_sd_maintenance.py /usr/local/sbin/odyssey-sd-maintenance
sudo install -m 0644 deploy/odyssey-sd-maintenance.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now odyssey-sd-maintenance.timer
```

Rollback: `sudo systemctl disable --now odyssey-sd-maintenance.timer`. Nada de lo archivado depende del timer.

## Restaurar

- **Un archivo:** el comando está en la columna `restore` de `MANIFEST.tsv`. Antes de restaurar, comprobar el tar con `sha256sum -c NAME.tar.sha256`.
- **Un worktree quitado:** `git worktree add <ruta> <rama>`. Las ramas se conservan, y su HEAD también está en `refs/archive/worktrees-AAAAMMDD/<nombre>` y en el bundle verificado del WD.

## Limpieza inicial del 31/12/2026

Pasó de 1,72 GB libres (95%) a 9,2 GB libres (69%).
- **Fase 1:** se quitaron las versiones antiguas del CLI de Claude y las cachés (≈ 0,8 GB).
- **Fase 2, en el WD con verificación** (≈ 5,2 GB):
  - 31 rollbacks de DEV anteriores (1,38 GB), con la primera ejecución real de esta política;
  - 67 carpetas de evidencia cerrada hasta el 28/12 (3,38 GB);
  - los resultados de experimentos que git ignora en el checkout de DEV (0,45 GB).
- **Fase 3:** se quitaron 8 worktrees inactivos o ya integrados (≈ 0,6 GB). Antes se guardaron `refs/archive/worktrees-20261231/*` y un bundle `--all` verificado. El trabajo sin confirmar de `odyssey-idesc-20261225` quedó como commit en `refs/archive/…-wip` y como patch idéntico.
- **Se conservan:** la evidencia que leen scripts y tests (`mvp-e2e-evidence`, `cleanroom-20261113`, `test-embedding-cache-20261222`, `recovery-e2e-continuous`), la evidencia del 29 al 31/12, el rollback actual y los worktrees activos (PR #200, DEV, DEV-b, semantic lab y PROD release).
- Las copias locales de los manifiestos están en `~/.local/state/odyssey/ARCHIVED-TO-WD-20261231*.tsv`.
