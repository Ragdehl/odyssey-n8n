"""Security and isolation tests for the prototype runtime web edge (no n8n)."""

from __future__ import annotations

import base64
import http.client
import json
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from odyssey_runtime.access_jwt import AccessDenied, AccessVerifier, verify_rs256
from odyssey_runtime.public_edge import CONTENT_SECURITY_POLICY, EdgeConfig, make_handler
from scripts.odyssey_web_versioning import version_web_root

WEB = Path(__file__).resolve().parents[2] / "odyssey_web"
COMMIT = "0123456789abcdef0123456789abcdef01234567"
DEV_ACTOR = "11111111-2222-3333-4444-555555555555"
TEAM = "https://synthetic-team.cloudflareaccess.com"
AUD = "synthetic-aud-tag"
OPENSSL = shutil.which("openssl")


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


class RsaKey:
    def __init__(self, directory: Path, label: str, bits: int = 2048) -> None:
        self.path = directory / f"{label}.pem"
        subprocess.run(
            [
                OPENSSL,
                "genpkey",
                "-algorithm",
                "RSA",
                "-pkeyopt",
                f"rsa_keygen_bits:{bits}",
                "-out",
                str(self.path),
            ],
            check=True,
            capture_output=True,
        )
        modulus = subprocess.run(
            [OPENSSL, "rsa", "-in", str(self.path), "-noout", "-modulus"],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        self.n = int(modulus.strip().split("=", 1)[1], 16)

    def jwk(self, kid: str) -> dict[str, str]:
        size = (self.n.bit_length() + 7) // 8
        return {
            "kid": kid,
            "kty": "RSA",
            "alg": "RS256",
            "use": "sig",
            "e": "AQAB",
            "n": _b64(self.n.to_bytes(size, "big")),
        }

    def token(self, claims: dict, kid: str = "k1", header: dict | None = None) -> str:
        head = _b64(json.dumps(header or {"alg": "RS256", "kid": kid, "typ": "JWT"}).encode())
        body = _b64(json.dumps(claims).encode())
        signature = subprocess.run(
            [OPENSSL, "dgst", "-sha256", "-sign", str(self.path)],
            input=f"{head}.{body}".encode(),
            check=True,
            capture_output=True,
        ).stdout
        return f"{head}.{body}.{_b64(signature)}"


@pytest.fixture(scope="module")
def keys(tmp_path_factory: pytest.TempPathFactory) -> dict[str, RsaKey]:
    if OPENSSL is None:
        pytest.skip("openssl is required to sign synthetic Access tokens")
    directory = tmp_path_factory.mktemp("keys")
    return {
        label: RsaKey(directory, label, bits)
        for label, bits in (("main", 2048), ("other", 2048), ("weak", 1024))
    }


def _claims(**override: object) -> dict:
    now = time.time()
    return {
        "iss": TEAM,
        "aud": [AUD],
        "sub": "synthetic-subject",
        "email": "x@example.invalid",
        "iat": now,
        "nbf": now - 5,
        "exp": now + 300,
        **override,
    }


def _verifier(
    keys: dict[str, RsaKey], fetched: list[str] | None = None, **kwargs: object
) -> AccessVerifier:
    def fetch(url: str) -> dict:
        if fetched is not None:
            fetched.append(url)
        return {
            "keys": [keys["main"].jwk("k1"), keys["weak"].jwk("weak")],
            "public_cert": {"kid": "k1", "cert": "unused"},
        }

    return AccessVerifier(TEAM, AUD, fetch_certs=fetch, **kwargs)


def test_access_jwt_accepts_only_signed_tokens_for_this_application(
    keys: dict[str, RsaKey],
) -> None:
    fetched: list[str] = []
    verifier = _verifier(keys, fetched)
    main = keys["main"]
    assert verifier.principal(main.token(_claims())) == {
        "issuer": TEAM,
        "subject": "synthetic-subject",
    }
    assert fetched == [f"{TEAM}/cdn-cgi/access/certs"]
    rejected = {
        "other key": keys["other"].token(_claims()),
        "wrong audience": main.token(_claims(aud=["other-app"])),
        "wrong issuer": main.token(_claims(iss="https://evil.cloudflareaccess.com")),
        "expired": main.token(_claims(exp=time.time() - 120)),
        "not yet valid": main.token(_claims(nbf=time.time() + 600)),
        "no expiry": main.token({k: v for k, v in _claims().items() if k != "exp"}),
        "empty subject": main.token(_claims(sub=" ")),
        "weak key": keys["weak"].token(_claims(), kid="weak"),
        "alg none": f"{_b64(json.dumps({'alg': 'none', 'kid': 'k1'}).encode())}.{_b64(json.dumps(_claims()).encode())}.",
        "hs256 header": main.token(_claims(), header={"alg": "HS256", "kid": "k1"}),
        "unsigned decode": f"{_b64(b'{}')}.{_b64(json.dumps(_claims()).encode())}.{_b64(b'x' * 256)}",
        "garbage": "not-a-jwt",
        "missing": None,
    }
    for label, token in rejected.items():
        with pytest.raises(AccessDenied):
            verifier.principal(token)
            pytest.fail(label)
    tampered = main.token(_claims()).split(".")
    tampered[1] = _b64(json.dumps(_claims(sub="someone-else")).encode())
    with pytest.raises(AccessDenied):
        verifier.principal(".".join(tampered))


def test_unknown_key_ids_refresh_the_certs_at_a_bounded_rate(keys: dict[str, RsaKey]) -> None:
    fetched: list[str] = []
    clock = [1000.0]
    verifier = _verifier(keys, fetched, clock=lambda: clock[0], min_refresh_s=60)
    for _ in range(5):
        with pytest.raises(AccessDenied):
            verifier.principal(keys["main"].token(_claims(exp=2000, nbf=0), kid="rotated"))
    assert len(fetched) == 1
    clock[0] += 61
    with pytest.raises(AccessDenied):
        verifier.principal(keys["main"].token(_claims(exp=2000, nbf=0), kid="rotated"))
    assert len(fetched) == 2


def test_rs256_rejects_signatures_of_the_wrong_length() -> None:
    assert not verify_rs256(b"x", b"\x00" * 10, (2**2047 + 1, 65537))


class Internal:
    """Stand-in for the private runtime listener: records forwarded calls."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []
        self.responses: dict[str, object] = {}
        internal = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: object) -> None:
                return

            def do_POST(self) -> None:  # noqa: N802
                payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                internal.calls.append((self.path, payload))
                data = json.dumps(internal.responses.get(self.path, {"ok": True})).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}"


@pytest.fixture
def web_root(tmp_path: Path) -> Path:
    root = tmp_path / "web"
    shutil.copytree(WEB, root)
    (root / "environment.js").write_text("globalThis.ODYSSEY_DEPLOYMENT = {};\n", encoding="utf-8")
    (root / ".secret").write_text("never served", encoding="utf-8")
    version_web_root(root, COMMIT)
    (tmp_path / "outside.txt").write_text("outside", encoding="utf-8")
    return root


def _edge(config: EdgeConfig) -> tuple[ThreadingHTTPServer, int]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(config))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_port


def _call(
    port: int,
    method: str,
    path: str,
    body: object = None,
    headers: dict | None = None,
    raw: bytes | None = None,
):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    connection.request(
        method, path, body=data, headers={"Content-Type": "application/json", **(headers or {})}
    )
    response = connection.getresponse()
    payload = response.read()
    return response.status, dict(response.getheaders()), payload


def test_dev_edge_serves_the_app_with_csp_and_versioned_cache(web_root: Path) -> None:
    internal = Internal()
    _, port = _edge(
        EdgeConfig(
            web_root=web_root,
            internal_base_url=internal.url,
            environment="DEV",
            dev_stable_user_id=DEV_ACTOR,
        )
    )
    status, headers, page = _call(port, "GET", "/api/odyssey")
    assert status == 200 and b"app.js?v=" + COMMIT.encode() in page
    assert headers["Content-Security-Policy"] == CONTENT_SECURITY_POLICY
    assert (
        "allow-same-origin" in CONTENT_SECURITY_POLICY
        and "script-src 'self'" in CONTENT_SECURITY_POLICY
    )
    assert (
        "frame-ancestors 'none'" in CONTENT_SECURITY_POLICY
        and "unsafe-eval" not in CONTENT_SECURITY_POLICY
    )
    assert headers["Cache-Control"] == "no-cache, no-store, must-revalidate"
    assert headers["X-Content-Type-Options"] == "nosniff"
    status, headers, _ = _call(port, "GET", f"/api/app.js?v={COMMIT}")
    assert status == 200 and headers["Cache-Control"] == "private, max-age=31536000, immutable"
    assert headers["Content-Type"] == "text/javascript; charset=utf-8"
    assert _call(port, "GET", "/api/app.js?v=deadbeef")[1]["Cache-Control"].startswith("no-cache")
    assert _call(port, "GET", f"/api/manifest.webmanifest?v={COMMIT}")[1][
        "Cache-Control"
    ].startswith("no-cache")
    # Web Push worker: registered by URL with scope /api/, never cached long so an update reaches
    # the device, and served exactly as written (versioning must not rewrite it).
    status, headers, worker = _call(port, "GET", "/api/push-sw.js")
    assert status == 200 and headers["Content-Type"] == "text/javascript; charset=utf-8"
    assert headers["Cache-Control"].startswith("no-cache")
    assert worker == (WEB / "push-sw.js").read_bytes()
    for path in (
        "/api/../outside.txt",
        "/api/%2e%2e/outside.txt",
        "/api/.secret",
        "/api/index.html",
        "/api/AGENTS.md",
        "/odyssey",
        "/api/",
        "/healthz",
        "/rest/workflows",
    ):
        assert _call(port, "GET", path)[0] == 404, path
    assert _call(port, "POST", "/api/odyssey", {})[0] == 404
    assert _call(port, "PUT", "/api/notes", {})[0] == 405
    assert internal.calls == []


def test_dev_edge_owns_identity_and_rejects_forgery_before_the_runtime(web_root: Path) -> None:
    internal = Internal()
    internal.responses["/notes"] = {"kind": "capabilities", "types": [], "fields": []}
    _, port = _edge(
        EdgeConfig(
            web_root=web_root,
            internal_base_url=internal.url,
            environment="DEV",
            dev_stable_user_id=DEV_ACTOR,
        )
    )
    status, _, body = _call(
        port,
        "POST",
        "/api/notes",
        {"operation": "capabilities", "authenticated_actor": {"stable_user_id": "forged"}},
    )
    assert (status, json.loads(body)) == (200, {"error": "invalid notes request"})
    assert internal.calls == []
    assert (
        json.loads(_call(port, "POST", "/api/notes", {"operation": "capabilities"})[2])["kind"]
        == "capabilities"
    )
    assert internal.calls[-1] == (
        "/notes",
        {"operation": "capabilities", "authenticated_actor": {"stable_user_id": DEV_ACTOR}},
    )
    _call(
        port,
        "POST",
        "/api/conversation",
        {"operation": "list", "external_principal": {"issuer": "x", "subject": "y"}},
    )
    assert internal.calls[-1] == (
        "/conversation/list",
        {"operation": "list", "authenticated_actor": {"stable_user_id": DEV_ACTOR}},
    )
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.putrequest("POST", "/api/notes")
    connection.putheader("Content-Length", str((4 << 20) + 1))
    connection.endheaders()
    assert connection.getresponse().status == 413
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.putrequest("POST", "/api/notes")
    connection.endheaders()
    assert connection.getresponse().status == 411


def test_dev_edge_delivers_and_persists_a_product_result_like_n8n(web_root: Path) -> None:
    internal = Internal()
    internal.responses["/execute"] = {
        "request_id": "web-1",
        "product_outcome": "ANSWER",
        "message": "Leo vive en Lyon.",
        "speaker_id": "apolo",
        "thread_mode": "READ",
        "actions": [
            {
                "kind": "retrieve",
                "status": "completed",
                "apolo": {"status": "resolved", "answer": "Lyon"},
            }
        ],
    }
    internal.responses["/conversation/turn"] = {"conversation_id": "thread-1", "turns": []}
    _, port = _edge(
        EdgeConfig(
            web_root=web_root,
            internal_base_url=internal.url,
            environment="DEV",
            dev_stable_user_id=DEV_ACTOR,
        )
    )
    status, _, body = _call(
        port,
        "POST",
        "/api/request",
        {
            "request": " ¿Dónde vive Leo? ",
            "request_id": "web-1",
            "conversation_id": "thread-1",
            "authenticated_actor": {"stable_user_id": "forged"},
        },
    )
    response = json.loads(body)
    assert status == 200
    assert response == {
        "request_id": "web-1",
        "status": "completed",
        "kind": "answer",
        "message": "Leo vive en Lyon.",
        "speaker_id": "apolo",
        "thread_mode": "READ",
        "request_detail": {
            "request_id": "web-1",
            "operational": {"total_duration_ms": None, "stages": []},
            "changes": {"affected_stable_note_ids": [], "units": []},
        },
    }
    (execute_path, execute), (turn_path, turn) = internal.calls
    assert execute_path == "/execute" and execute == {
        "request": "¿Dónde vive Leo?",
        "request_id": "web-1",
        "authenticated_actor": {"stable_user_id": DEV_ACTOR},
        "conversation_id": "thread-1",
    }
    assert (
        turn_path == "/conversation/turn"
        and turn["role"] == "assistant"
        and turn["text"] == "Leo vive en Lyon."
        and turn["authenticated_actor"] == {"stable_user_id": DEV_ACTOR}
    )
    invalid = json.loads(
        _call(port, "POST", "/api/request", {"request": "", "request_id": "web-2"})[2]
    )
    assert invalid == {"request_id": "web-2", "status": "failed", "kind": "error", "message": ""}
    assert len(internal.calls) == 2


def test_prod_edge_requires_a_verified_access_identity_for_every_route(
    web_root: Path, keys: dict[str, RsaKey]
) -> None:
    internal = Internal()
    internal.responses["/calendar"] = {"kind": "calendar_month", "month": "2026-12", "days": []}
    config = EdgeConfig(
        web_root=web_root,
        internal_base_url=internal.url,
        environment="PROD",
        access=_verifier(keys),
    )
    _, port = _edge(config)
    unsigned = f"{_b64(json.dumps({'alg': 'RS256', 'kid': 'k1'}).encode())}.{_b64(json.dumps(_claims()).encode())}.{_b64(b'x' * 256)}"
    for headers in (
        {},
        {"Cf-Access-Jwt-Assertion": unsigned},
        {"Cf-Access-Jwt-Assertion": keys["other"].token(_claims())},
    ):
        assert _call(port, "GET", "/api/odyssey", headers=headers)[0] == 401
        assert (
            _call(
                port,
                "POST",
                "/api/calendar",
                {"operation": "month", "month": "2026-12"},
                headers=headers,
            )[0]
            == 401
        )
    assert internal.calls == []
    token = keys["main"].token(_claims())
    assert _call(port, "GET", "/api/odyssey", headers={"Cf-Access-Jwt-Assertion": token})[0] == 200
    status, _, body = _call(
        port,
        "POST",
        "/api/calendar",
        {"operation": "month", "month": "2026-12"},
        headers={"Cf-Access-Jwt-Assertion": token},
    )
    assert status == 200 and json.loads(body)["kind"] == "calendar_month"
    assert internal.calls == [
        (
            "/calendar",
            {
                "operation": "month",
                "month": "2026-12",
                "external_principal": {"issuer": TEAM, "subject": "synthetic-subject"},
            },
        )
    ]


def test_prod_configuration_cannot_run_without_access_or_with_dev_identity(web_root: Path) -> None:
    with pytest.raises(ValueError):
        EdgeConfig(web_root=web_root, internal_base_url="http://127.0.0.1:1", environment="PROD")
    with pytest.raises(ValueError):
        EdgeConfig(web_root=web_root, internal_base_url="http://127.0.0.1:1", environment="DEV")


def _raw(port: int, data: bytes) -> bytes:
    import socket

    with socket.create_connection(("127.0.0.1", port), timeout=10) as connection:
        connection.sendall(data)
        received = b""
        while chunk := connection.recv(65536):
            received += chunk
    return received


def test_request_framing_cannot_desynchronise_a_reused_connection(web_root: Path) -> None:
    internal = Internal()
    internal.responses["/notes"] = {"kind": "capabilities"}
    _, port = _edge(
        EdgeConfig(
            web_root=web_root,
            internal_base_url=internal.url,
            environment="DEV",
            dev_stable_user_id=DEV_ACTOR,
        )
    )
    body = b'{"operation":"capabilities"}'
    chunked = b"POST /api/notes HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\nTransfer-Encoding: chunked\r\nConnection: close\r\n\r\n"
    chunked += b"%x\r\n%s\r\n0\r\n\r\n" % (len(body), body)
    assert b'"kind": "capabilities"' in _raw(port, chunked)
    smuggled = b"POST /api/notes HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\nTransfer-Encoding: chunked\r\n\r\n0\r\n\r\n"
    reply = _raw(port, smuggled + b"GET /api/odyssey HTTP/1.1\r\nHost: x\r\n\r\n")
    assert reply.startswith(b"HTTP/1.1 400") and reply.count(b"HTTP/1.1 ") == 1
    hidden = b"GET /api/odyssey HTTP/1.1\r\nHost: x\r\n\r\n"
    for head in (
        b"POST /api/unknown HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(hidden),
        b"PUT /api/notes HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(hidden),
        b"GET /api/app.js HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(hidden),
    ):
        reply = _raw(port, head + hidden)
        assert reply.count(b"HTTP/1.1 ") == 1, head
    too_big = b"POST /api/notes HTTP/1.1\r\nHost: x\r\nTransfer-Encoding: chunked\r\n\r\n%x\r\n" % (
        (4 << 20) + 1
    )
    assert _raw(port, too_big).startswith(b"HTTP/1.1 413")
    nested = b"[" * 200000 + b"]" * 200000
    assert json.loads(_call(port, "POST", "/api/notes", raw=nested)[2]) == {
        "error": "invalid notes request"
    }
    assert json.loads(
        _call(port, "POST", "/api/notes", raw=b'{"operation":"query","page_size":NaN}')[2]
    ) == {"error": "invalid notes request"}
    assert [path for path, _ in internal.calls] == ["/notes"]


def test_exposure_settings_fail_closed(web_root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from odyssey_runtime.public_edge import config_from_environment, serve_public

    dev = EdgeConfig(
        web_root=web_root,
        internal_base_url="http://127.0.0.1:1",
        environment="DEV",
        dev_stable_user_id=DEV_ACTOR,
    )
    with pytest.raises(ValueError):
        serve_public(dev, "172.18.0.1", 0)
    monkeypatch.setenv("ODYSSEY_PUBLIC_ENVIRONMENT", "DEV")
    monkeypatch.setenv("ODYSSEY_PUBLIC_WEB_ROOT", str(web_root))
    monkeypatch.setenv("ODYSSEY_DEV_STABLE_USER_ID", DEV_ACTOR)
    monkeypatch.setenv("ODYSSEY_ACCESS_TEAM_DOMAIN", TEAM)
    with pytest.raises(ValueError):
        config_from_environment("http://127.0.0.1:1")
    monkeypatch.setenv("ODYSSEY_ACCESS_AUD", AUD)
    assert config_from_environment("http://127.0.0.1:1").access is not None
    with pytest.raises(ValueError):
        EdgeConfig(
            web_root=web_root,
            internal_base_url="http://127.0.0.1:1",
            environment="DEV",
            dev_stable_user_id=DEV_ACTOR,
            path_prefix="/../",
        )


def test_preview_prefix_serves_the_same_app_beside_n8n(
    web_root: Path, keys: dict[str, RsaKey]
) -> None:
    internal = Internal()
    config = EdgeConfig(
        web_root=web_root,
        internal_base_url=internal.url,
        environment="DEV",
        dev_stable_user_id=DEV_ACTOR,
        access=_verifier(keys),
        path_prefix="/api-edge/",
    )
    _, port = _edge(config)
    token = {"Cf-Access-Jwt-Assertion": keys["main"].token(_claims())}
    assert _call(port, "GET", "/api-edge/odyssey")[0] == 401
    page = _call(port, "GET", "/api-edge/odyssey", headers=token)[2].decode()
    assert 'content="/api-edge/notes"' in page and '"/api/' not in page
    manifest = json.loads(_call(port, "GET", "/api-edge/manifest.webmanifest", headers=token)[2])
    assert manifest["start_url"] == "/api-edge/odyssey" and manifest["scope"] == "/api-edge/"
    assert _call(port, "GET", "/api/odyssey", headers=token)[0] == 404
    assert _call(port, "POST", "/api/notes", {"operation": "capabilities"}, headers=token)[0] == 404
    _call(port, "POST", "/api-edge/notes", {"operation": "capabilities"}, headers=token)
    assert internal.calls == [
        (
            "/notes",
            {"operation": "capabilities", "authenticated_actor": {"stable_user_id": DEV_ACTOR}},
        )
    ]


def test_cutover_prefixes_serve_api_and_preview_from_one_listener(web_root: Path) -> None:
    internal = Internal()
    config = EdgeConfig(
        web_root=web_root,
        internal_base_url=internal.url,
        environment="DEV",
        dev_stable_user_id=DEV_ACTOR,
        path_prefix="/api/,/api-edge/",
    )
    _, port = _edge(config)
    assert 'content="/api/notes"' in _call(port, "GET", "/api/odyssey")[2].decode()
    assert 'content="/api-edge/notes"' in _call(port, "GET", "/api-edge/odyssey")[2].decode()
    _call(port, "POST", "/api/notes", {"operation": "capabilities"})
    _call(port, "POST", "/api-edge/notes", {"operation": "capabilities"})
    assert [path for path, _ in internal.calls] == ["/notes", "/notes"]
    assert _call(port, "GET", "/api-other/odyssey")[0] == 404


def test_anchor_fact_span_forwards_exactly_one_mode():
    from odyssey_runtime.public_edge import validate_notes

    base = {
        "operation": "anchor_fact_span",
        "note_id": "n",
        "fact_locator": "r:0",
        "mention": "su familia",
        "expected_revision": 1,
        "expected_source_hash": "a" * 64,
        "request_id": "r1",
    }
    for mode in (
        {"target_id": "t"},
        {"target_ids": ["a", "b"]},
        {"pending": True},
        {"clear": True},
    ):
        assert validate_notes({**base, **mode}) == {**base, **mode}
    for bad in (
        {},
        {"pending": True, "clear": True},
        {"pending": False},
        {"target_ids": []},
        {"target_id": "t", "mention": ""},
        {"target_id": "t", "reference_index": 0},
    ):
        assert validate_notes({**base, **bad}) is None


def test_dev_edge_forwards_an_explicit_agent_chosen_with_at(web_root: Path) -> None:
    """«@Name» (22/12/2026): the browser's ``addressed_agent`` reaches ``/execute`` unchanged."""
    internal = Internal()
    internal.responses["/execute"] = {"request_id": "web-1", "message": "Hola.", "actions": []}
    internal.responses["/conversation/turn"] = {"conversation_id": "thread-1", "turns": []}
    _, port = _edge(
        EdgeConfig(
            web_root=web_root,
            internal_base_url=internal.url,
            environment="DEV",
            dev_stable_user_id=DEV_ACTOR,
        )
    )
    body = {"request": "¿cómo creo un tipo?", "request_id": "web-1", "conversation_id": "thread-1"}
    status, _, _ = _call(port, "POST", "/api/request", {**body, "addressed_agent": "athena_guide"})
    assert status == 200
    (execute_path, execute), _ = internal.calls
    assert execute_path == "/execute" and execute["addressed_agent"] == "athena_guide"
    internal.calls.clear()
    _call(port, "POST", "/api/request", {**body, "addressed_agent": "no válido"})
    assert internal.calls == []  # an invalid selection never reaches the runtime


def test_dev_edge_forwards_the_note_a_thread_was_opened_from(web_root: Path) -> None:
    """A note's «+» (22/12/2026): ``origin_note_id`` reaches ``/execute`` unchanged."""
    internal = Internal()
    internal.responses["/execute"] = {"request_id": "web-1", "message": "Hecho.", "actions": []}
    _, port = _edge(
        EdgeConfig(
            web_root=web_root,
            internal_base_url=internal.url,
            environment="DEV",
            dev_stable_user_id=DEV_ACTOR,
        )
    )
    body = {"request": "Es un pueblo.", "request_id": "web-1", "conversation_id": "thread-1"}
    status, _, _ = _call(port, "POST", "/api/request", {**body, "origin_note_id": "viladrau"})
    assert status == 200
    (execute_path, execute), *_ = internal.calls
    assert execute_path == "/execute" and execute["origin_note_id"] == "viladrau"
    internal.calls.clear()
    _call(port, "POST", "/api/request", {**body, "origin_note_id": "../x"})
    assert internal.calls == []  # an invalid note ID never reaches the runtime


def test_dev_edge_serves_only_safe_portraits_and_404s_unknown_names(tmp_path: Path) -> None:
    """The generic portrait route (22/12/2026): one safe .webp segment under portraits/, no more."""
    web = tmp_path / "web"
    (web / "portraits" / "sub").mkdir(parents=True)
    (web / "index.html").write_text("<!doctype html>", encoding="utf-8")
    (web / "portraits" / "hermes.webp").write_bytes(b"RIFFhermes")
    (web / "portraits" / "Bad.webp").write_bytes(b"RIFF")
    (web / "portraits" / "notes.png").write_bytes(b"PNG")
    (web / "portraits" / "sub" / "deep.webp").write_bytes(b"RIFF")
    (web / "elsewhere.webp").write_bytes(b"RIFF")
    (web / "portraits" / "linked.webp").symlink_to(web / "portraits" / "hermes.webp")
    (tmp_path / "secret.webp").write_bytes(b"private")
    _, port = _edge(
        EdgeConfig(
            web_root=web,
            internal_base_url="http://127.0.0.1:9",
            environment="DEV",
            dev_stable_user_id=DEV_ACTOR,
        )
    )
    status, headers, body = _call(port, "GET", "/api/portraits/hermes.webp")
    assert status == 200 and body == b"RIFFhermes"
    assert headers["Content-Type"] == "image/webp"
    for path in (
        "/api/portraits/unknown.webp",
        "/api/portraits/Bad.webp",
        "/api/portraits/notes.png",
        "/api/portraits/sub/deep.webp",
        "/api/portraits/linked.webp",
        "/api/elsewhere.webp",
        "/api/portraits/../../secret.webp",
        "/api/portraits/%2e%2e/%2e%2e/secret.webp",
    ):
        assert _call(port, "GET", path)[0] == 404, path
