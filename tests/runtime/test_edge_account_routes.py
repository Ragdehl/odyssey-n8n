"""Edge → shared engine B, end to end over HTTP (27/12/2026): fail-closed principal routes.

Real edge handler, real runtime HTTP server in front of the shared-engine dispatcher (synthetic
accounts of ``test_shared_engine``), and a recording stand-in for the personal runtime. The
Access verifier is a stand-in that maps a test token to a principal (signature checks are
``test_access_jwt``'s). Nothing here touches Cloudflare, n8n or a deployed runtime.
"""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest

from odyssey_runtime import account_routes, accounts, mnemosyne, public_edge, server
from odyssey_runtime.access_jwt import AccessDenied
from tests.runtime.test_shared_engine import (  # noqa: F401 - the fixture is used by name
    ANA,
    BRUNO,
    STRANGER,
    _creation,
    _people,
    world,
)

DEV_ACTOR = "eeeeeeee-0000-4000-8000-000000000005"
ISSUER = "https://team.example.invalid"


class FakeAccess:
    """Token ``ok:<subject>`` → a verified principal; anything else is denied."""

    def principal(self, assertion: object) -> dict[str, str]:
        if not isinstance(assertion, str) or not assertion.startswith("ok:"):
            raise AccessDenied("invalid")
        return {"issuer": ISSUER, "subject": assertion.removeprefix("ok:")}


def _serve(handler: type[BaseHTTPRequestHandler]) -> tuple[ThreadingHTTPServer, str]:
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    httpd.daemon_threads = True
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _routes(tmp_path: Path, extra: list[dict[str, str]] | None = None) -> Path:
    path = tmp_path / "principal-routes.json"
    path.write_text(
        json.dumps(
            {
                "v": 1,
                "personal": [{"issuer": ISSUER, "subject": "edgar"}],
                "accounts": [
                    {"issuer": ISSUER, "subject": "ana", "actor": ANA.stable_user_id},
                    {"issuer": ISSUER, "subject": "bruno", "actor": BRUNO.stable_user_id},
                    # Listed by the edge but absent from the shared engine's registry.
                    {"issuer": ISSUER, "subject": "intruso", "actor": STRANGER.stable_user_id},
                    *(extra or []),
                ],
            }
        ),
        encoding="utf-8",
    )
    return path


@pytest.fixture
def stack(world, tmp_path: Path):  # noqa: F811 - the imported fixture
    personal_calls: list[dict[str, Any]] = []

    class Personal(BaseHTTPRequestHandler):
        def do_POST(self) -> None:  # noqa: N802
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            personal_calls.append({"path": self.path, **body})
            data = b"{}"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *args: Any) -> None:
            pass

    shared_httpd, shared_url = _serve(
        server._handler_for(accounts.AccountDispatcher(world["host"]))
    )
    personal_httpd, personal_url = _serve(Personal)
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html></html>", encoding="utf-8")
    config = public_edge.EdgeConfig(
        web_root=web,
        internal_base_url=personal_url,
        environment="DEV",
        dev_stable_user_id=DEV_ACTOR,
        access=FakeAccess(),  # type: ignore[arg-type]
        principal_routes=account_routes.PrincipalRoutes.load(_routes(tmp_path)),
        shared_internal_base_url=shared_url,
    )
    edge_httpd, edge_url = _serve(public_edge.make_handler(config))
    yield {**world, "edge": edge_url, "shared": shared_url, "personal_calls": personal_calls}
    for httpd in (edge_httpd, shared_httpd, personal_httpd):
        httpd.shutdown()


def _post(url: str, route: str, body: dict[str, Any], token: str | None) -> tuple[int, Any]:
    headers = {"Content-Type": "application/json"}
    if token is not None:
        headers["Cf-Access-Jwt-Assertion"] = token
    request = urllib.request.Request(
        f"{url}/api/{route}", data=json.dumps(body).encode(), headers=headers, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.status, json.loads(response.read())
    except urllib.error.HTTPError as error:
        return error.code, json.loads(error.read() or b"{}")


def _vault(stack, slug: str) -> Path:
    return stack["base"] / slug / "vault"


def test_a_synthetic_principal_reaches_only_its_own_account(stack) -> None:
    stack["plans"]["Crea a Nube Roja"] = _creation("Nube Roja")
    status, _ = _post(
        stack["edge"], "request", {"request": "Crea a Nube Roja", "request_id": "web-a1"}, "ok:ana"
    )
    assert status == 200
    assert "Nube Roja" in _people(_vault(stack, "ana-demo"))
    assert "Nube Roja" not in _people(_vault(stack, "bruno-guest"))
    assert stack["personal_calls"] == []  # the personal runtime never saw it
    # Reads are the account's own too.
    _, found = _post(
        stack["edge"],
        "notes",
        {"operation": "query", "query": "Nube Roja", "filters": [], "snapshot_ids": []},
        "ok:bruno",
    )
    assert all("Nube" not in json.dumps(item) for item in found.get("items", []))


def test_the_browser_body_cannot_choose_the_account(stack) -> None:
    stack["plans"]["Crea a Río Verde"] = _creation("Río Verde")
    spoof = {"authenticated_actor": {"stable_user_id": BRUNO.stable_user_id}}
    _post(
        stack["edge"],
        "request",
        {"request": "Crea a Río Verde", "request_id": "web-a2", **spoof},
        "ok:ana",
    )
    assert "Río Verde" in _people(_vault(stack, "ana-demo"))
    assert "Río Verde" not in _people(_vault(stack, "bruno-guest"))
    _, refused = _post(
        stack["edge"],
        "notes",
        {"operation": "query", "query": "x", "filters": [], "snapshot_ids": [], **spoof},
        "ok:ana",
    )
    assert refused == {"error": "invalid notes request"}


def test_the_personal_principal_keeps_its_isolated_runtime(stack) -> None:
    _post(
        stack["edge"],
        "notes",
        {"operation": "query", "query": "x", "filters": [], "snapshot_ids": []},
        "ok:edgar",
    )
    (call,) = stack["personal_calls"]
    assert call["path"] == "/notes"
    assert call["authenticated_actor"] == {"stable_user_id": DEV_ACTOR}
    assert not stack["host"]._compositions  # the shared engine built nothing


@pytest.mark.parametrize("token", [None, "forged", "ok:desconocido"])
def test_unverified_or_unrouted_principals_are_refused(stack, token) -> None:
    status, body = _post(
        stack["edge"],
        "notes",
        {"operation": "query", "query": "x", "filters": [], "snapshot_ids": []},
        token,
    )
    assert status == 401 and body == {"error": "unauthenticated"}
    assert stack["personal_calls"] == [] and not stack["host"]._compositions


def test_a_routed_actor_the_engine_does_not_register_is_refused(stack) -> None:
    stack["plans"]["Crea a Sombra"] = _creation("Sombra")
    status, answer = _post(
        stack["edge"], "request", {"request": "Crea a Sombra", "request_id": "web-x1"}, "ok:intruso"
    )
    assert status == 200 and answer.get("status") == "failed"
    assert not stack["host"]._compositions
    assert all("Sombra" not in _people(_vault(stack, s)) for s in ("ana-demo", "bruno-guest"))
    assert stack["personal_calls"] == []


def test_the_shared_engine_refuses_external_principals_and_anonymous_calls(stack) -> None:
    for identity in (
        {"external_principal": {"issuer": ISSUER, "subject": "ana"}},
        {},
    ):
        request = urllib.request.Request(
            stack["shared"] + "/notes",
            data=json.dumps({"operation": "capabilities", **identity}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as refused:
            urllib.request.urlopen(request, timeout=30)
        assert refused.value.code == 400
    assert not stack["host"]._compositions


def test_concurrent_accounts_through_the_edge_stay_apart(stack) -> None:
    jobs = []
    for who, slug in (("ana", "ana-demo"), ("bruno", "bruno-guest")):
        for i in range(3):
            name = f"Persona {who} {i}"
            stack["plans"][f"Crea a {name}"] = _creation(name)
            jobs.append((who, slug, name, f"web-{who}-{i}"))
    with ThreadPoolExecutor(6) as pool:
        list(
            pool.map(
                lambda job: _post(
                    stack["edge"],
                    "request",
                    {"request": f"Crea a {job[2]}", "request_id": job[3]},
                    f"ok:{job[0]}",
                ),
                jobs,
            )
        )
    for who, slug in (("ana", "ana-demo"), ("bruno", "bruno-guest")):
        names = set(_people(_vault(stack, slug)))
        assert {f"Persona {who} {i}" for i in range(3)} <= names
        other = "bruno" if who == "ana" else "ana"
        assert not any(name.startswith(f"Persona {other}") for name in names)
    assert stack["personal_calls"] == []


def test_mnemosyne_serves_each_dedicated_composition_only_its_own_account(stack) -> None:
    _, ana_state = _post(stack["edge"], "notes", {"operation": "mnemosyne_state"}, "ok:ana")
    assert ana_state["push_available"] is False and ana_state["executor"] is False
    _post(
        stack["edge"],
        "notes",
        {"operation": "mnemosyne_settings", "changes": {"enabled": True, "step": "daily"}},
        "ok:ana",
    )
    _, ana_after = _post(stack["edge"], "notes", {"operation": "mnemosyne_state"}, "ok:ana")
    assert ana_after["settings"]["enabled"] is True
    _, bruno_state = _post(stack["edge"], "notes", {"operation": "mnemosyne_state"}, "ok:bruno")
    assert bruno_state["settings"]["enabled"] is False  # Ana's consent is hers alone
    ana = stack["host"].composition(ANA)
    with pytest.raises(mnemosyne.MnemosyneError):
        ana.mnemosyne_state(BRUNO.stable_user_id)
    with pytest.raises(mnemosyne.MnemosyneError):
        ana.mnemosyne_settings(BRUNO.stable_user_id, {"enabled": True})
    # A tampered opt-in registry cannot make Ana's composition visit Bruno.
    registry = ana._mnemosyne_registry()
    registry.write_text(
        json.dumps({"v": 1, "accounts": [ANA.stable_user_id, BRUNO.stable_user_id]}),
        encoding="utf-8",
    )
    assert ana._mnemosyne_accounts() == [ANA.stable_user_id]
    # Each account's state lives under its own state root.
    assert str(registry).startswith(str(stack["base"] / "ana-demo"))


def test_invalid_route_lists_and_unsafe_edge_settings_are_refused(tmp_path: Path) -> None:
    good = {"issuer": ISSUER, "subject": "s"}
    for bad in (
        "{",
        json.dumps({"v": 1, "personal": [], "accounts": [], "extra": []}),
        json.dumps(
            {"v": 1, "personal": [good], "accounts": [{**good, "actor": ANA.stable_user_id}]}
        ),
        json.dumps({"v": 1, "personal": [good, good], "accounts": []}),
        json.dumps({"v": 1, "personal": [], "accounts": [{**good, "actor": "personal"}]}),
        json.dumps({"v": 1, "personal": [{**good, "actor": ANA.stable_user_id}], "accounts": []}),
    ):
        path = tmp_path / "r.json"
        path.write_text(bad, encoding="utf-8")
        with pytest.raises(account_routes.RouteListError):
            account_routes.PrincipalRoutes.load(path)
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html></html>", encoding="utf-8")
    routes = account_routes.PrincipalRoutes.load(_routes(tmp_path))
    common = {
        "web_root": web,
        "internal_base_url": "http://127.0.0.1:1",
        "environment": "DEV",
        "dev_stable_user_id": DEV_ACTOR,
    }
    with pytest.raises(ValueError):  # routing needs a verified principal
        public_edge.EdgeConfig(
            **common, principal_routes=routes, shared_internal_base_url="http://127.0.0.1:2"
        )
    with pytest.raises(ValueError):  # the shared engine is loopback only
        public_edge.EdgeConfig(
            **common,
            access=FakeAccess(),
            principal_routes=routes,  # type: ignore[arg-type]
            shared_internal_base_url="http://10.0.0.5:2",
        )
    with pytest.raises(ValueError):  # both or neither
        public_edge.EdgeConfig(**common, access=FakeAccess(), principal_routes=routes)  # type: ignore[arg-type]
