# Chromium local visual smoke — PWA and section headers

- Browser: `/usr/bin/chromium-headless-shell`, Chromium 156.0.8078.108, sandbox kept enabled.
- Viewports: 390×844 mobile and 1365×900 desktop.
- Pages: the actual `odyssey_web/index.html`, CSS and JavaScript modules served from a temporary localhost asset shim. Product API paths returned synthetic 404 responses; no DEV account, Notes data, or Odyssey API was used.
- The mobile captures cover Feed, Notes, Calendar and Insights; the desktop capture covers Feed. They verify compact section headers, header navigation, constellation SVG, and visible controls. They are a local browser smoke, not an authenticated DEV E2E or Android installation test.
- Browser-side manifest check: `display=standalone`, `start_url=/api/odyssey`, `scope=/api/`; all three icon resources returned HTTP 200 with `image/png`.
- No service worker was added. Chrome removed the service-worker requirement for install-from-menu on mobile in Chrome 108; see [Chrome's install criteria update](https://developer.chrome.com/blog/update-install-criteria).
- Access session sharing and installation on a physical Android device remain unverified. The PWA uses the same DEV origin and existing Access login flow.

The API errors visible in some screenshots are expected from the synthetic 404 responses and do not indicate a DEV outage.
