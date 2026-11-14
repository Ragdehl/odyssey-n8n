#!/bin/sh
set -eu
repo=$(CDPATH= cd -- "$(dirname -- "$0")/../.." && pwd)
runner="$repo/tests/recovery_real_e2e"
chrome=${ODYSSEY_E2E_CHROME:-"$HOME/.cache/puppeteer/chrome/linux_arm-154.0.8037.57/chrome-linux-arm64/chrome"}
libs=${ODYSSEY_E2E_CHROME_LIBS:-"$HOME/.local/share/odyssey-recovery-e2e/chromium-libs"}
if [ ! -x "$chrome" ]; then echo "BLOCKED_BROWSER: Chrome binary unavailable: $chrome" >&2; exit 2; fi
if [ ! -d "$libs" ]; then echo "BLOCKED_BROWSER: user-local Chrome dependencies unavailable: $libs" >&2; exit 2; fi
export ODYSSEY_E2E_CHROME="$chrome"
export LD_LIBRARY_PATH="$libs/usr/lib/aarch64-linux-gnu:$libs/lib/aarch64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
npm --prefix "$runner" ci --ignore-scripts --no-audit --no-fund
if curl -fsS --max-time 1 http://127.0.0.1:18790/ >/dev/null 2>&1; then
  echo "E2E_HOST_PORT_BUSY: refusing to reuse an existing host on 127.0.0.1:18790" >&2
  exit 2
fi
python "$runner/host.py" &
host_pid=$!
trap 'kill "$host_pid" 2>/dev/null || true' EXIT INT TERM
for _ in $(seq 1 50); do
  if curl -fsS --max-time 1 http://127.0.0.1:18790/ >/dev/null 2>&1; then break; fi
  sleep 0.1
done
if ! curl -fsS --max-time 1 http://127.0.0.1:18790/ >/dev/null 2>&1; then
  echo "E2E_HOST_START_FAILED: could not serve original odyssey_web" >&2
  exit 2
fi
node "$runner/browser.mjs"
