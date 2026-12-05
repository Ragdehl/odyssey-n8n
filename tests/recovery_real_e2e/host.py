"""Serve the checked-in Odyssey UI and proxy its existing same-origin APIs."""

from __future__ import annotations

import http.server
import json
import os
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2] / "odyssey_web"
N8N = os.environ.get("ODYSSEY_E2E_N8N", "http://127.0.0.1:18878/webhook/odyssey-transport-oct1")
RUNTIME = os.environ.get("ODYSSEY_E2E_RUNTIME", "http://172.19.0.1:28777")
SYNTHETIC_AUTHENTICATED_ACTOR = os.environ.get("ODYSSEY_E2E_AUTHENTICATED_ACTOR")
SYNTHETIC_SELF_BINDINGS = os.environ.get("ODYSSEY_E2E_SELF_BINDINGS")


def _validate_cleanroom_targets() -> None:
    """Refuse targets outside the explicitly isolated local test network."""
    n8n = urlparse(N8N)
    runtime = urlparse(RUNTIME)
    if (
        n8n.scheme != "http"
        or n8n.hostname != "127.0.0.1"
        or n8n.port != 18878
        or n8n.path != "/webhook/odyssey-transport-oct1"
        or runtime.scheme != "http"
        or runtime.hostname != "172.19.0.1"
        or runtime.port != 28777
    ):
        raise RuntimeError("E2E targets are outside the approved synthetic cleanroom")


_validate_cleanroom_targets()

def _validate_synthetic_actor() -> None:
    """Require the trusted host actor to be bound in this CLEANROOM state root."""
    if SYNTHETIC_AUTHENTICATED_ACTOR is None or re.fullmatch(
        r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
        SYNTHETIC_AUTHENTICATED_ACTOR,
    ) is None:
        raise RuntimeError("synthetic E2E actor must be an Odyssey UUIDv4")
    if SYNTHETIC_SELF_BINDINGS is None:
        raise RuntimeError("synthetic E2E SELF bindings path is required")
    bindings_path = Path(SYNTHETIC_SELF_BINDINGS).resolve(strict=True)
    if bindings_path.name != "self-bindings.json" or bindings_path.parent.name != "actor-state":
        raise RuntimeError("synthetic E2E SELF bindings must come from actor-state")
    try:
        payload = json.loads(bindings_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError("synthetic E2E SELF bindings are unavailable") from error
    bindings = payload.get("bindings") if isinstance(payload, dict) else None
    if not isinstance(bindings, list) or not any(
        isinstance(binding, dict)
        and binding.get("odyssey_user_id") == SYNTHETIC_AUTHENTICATED_ACTOR
        and isinstance(binding.get("person_note_id"), str)
        and binding["person_note_id"]
        for binding in bindings
    ):
        raise RuntimeError("synthetic E2E actor has no SELF binding in the configured state")


_validate_synthetic_actor()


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
        }.get(self.path)
        if self.path == "/api/conversation":
            target = "conversation-operation"
        if target is None:
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", "-1"))
        if not 0 <= length <= 1_048_576:
            self.send_error(400)
            return
        body = self.rfile.read(length)
        if (
            self.path in {"/api/request", "/api/conversation", "/api/calendar", "/api/notes"}
            and SYNTHETIC_AUTHENTICATED_ACTOR is not None
        ):
            try:
                payload = json.loads(body)
            except (UnicodeDecodeError, json.JSONDecodeError):
                payload = None
            if isinstance(payload, dict) and "authenticated_actor" not in payload:
                # The local E2E proxy supplies trusted fixture identity as the web auth boundary;
                # the browser request and model output never choose this actor.
                payload["authenticated_actor"] = {"stable_user_id": SYNTHETIC_AUTHENTICATED_ACTOR}
                body = json.dumps(payload, ensure_ascii=False).encode()
        if self.path == "/api/conversation":
            try:
                operation = json.loads(body).get("operation")
            except (json.JSONDecodeError, AttributeError):
                operation = None
            if operation not in {"main", "turn"}:
                body = json.dumps({"error": "invalid conversation request"}).encode()
                self._reply(400, body, "application/json")
                return
            route = "/conversation/turn" if operation == "turn" else "/conversation/main"
            target = RUNTIME + route
        try:
            request = Request(
                target,
                data=body,
                headers={"Content-Type": "application/json", "Accept": "application/json"},
                method="POST",
            )
            with urlopen(request, timeout=240) as response:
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
