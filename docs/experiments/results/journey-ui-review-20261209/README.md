# The Journey UI review — 2026-12-09

This is a visual smoke of the current Odyssey HTML/CSS and `progress.js` using synthetic activity for Orfeo, Hermes, Atlas, and Nova. Chromium loaded the local frontend; the activity was injected in-page, so this is not a browser→n8n→runtime integration test.

## Browser checks

- Chromium headless shell 156.0.8078.108, with its sandbox enabled.
- Mobile viewport: 390 × 844; `documentElement.clientWidth` and `scrollWidth` both 390.
- Desktop viewport: 1365 × 900; `clientWidth` and `scrollWidth` both 1365.
- No browser page errors. The successful result shows one 100% donut and one Journey list, with the synthetic Orfeo → Hermes → Atlas → Nova summaries.

Captures: `mobile.png`, `desktop.png`.

The isolated CLEANROOM route for the current candidate was unavailable. The historical UI host (18790) and runtime (28777) were listening, but its n8n transport (18878) was stopped; the runtime process used the separate `recovery-e2e-continuous` environment rather than this checkout. DEV was healthy from the native host. No authenticated browser session or isolated synthetic actor route into the current candidate was available, so this visual smoke provides no real WRITE, reload, or persistence evidence.
