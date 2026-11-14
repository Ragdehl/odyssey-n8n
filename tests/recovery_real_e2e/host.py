"""Serve the checked-in Odyssey UI and proxy its existing same-origin APIs."""

from __future__ import annotations

import http.server
import json
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2] / "odyssey_web"
N8N = "http://127.0.0.1:18878/webhook/odyssey-transport-oct1"
RUNTIME = "http://172.19.0.1:28777"


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def log_message(self, *_args):
        pass

    def do_POST(self):
        target = {
            "/api/request": N8N,
            "/api/calendar": RUNTIME + "/calendar",
            "/api/notes": RUNTIME + "/notes",
            "/api/conversation": RUNTIME + "/conversation/main",
        }.get(self.path)
        if target is None:
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "-1"))
        if not 0 <= length <= 1_048_576:
            self.send_error(400)
            return
        body = self.rfile.read(length)
        try:
            request = Request(
                target,
                data=body,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=130) as response:
                self._reply(response.status, response.read(), response.headers.get("Content-Type"))
        except HTTPError as error:
            self._reply(error.code, error.read(), error.headers.get("Content-Type"))
        except (URLError, TimeoutError):
            self._reply(
                502,
                json.dumps({"error": "cleanroom upstream unavailable"}).encode(),
                "application/json",
            )

    def _reply(self, status: int, body: bytes, content_type: str | None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type or "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


if __name__ == "__main__":
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 18790), Handler)
    server.daemon_threads = True
    server.serve_forever()
