"""Deterministic guards for the narrow Cloudflare DEV product ingress."""

from __future__ import annotations

import copy
from pathlib import Path

import pytest

import scripts.odyssey_dev_public_routes as public_routes
from scripts.odyssey_dev_public_routes import (
    DEV_HOSTNAME,
    DEV_ORIGIN,
    PRODUCTION_HOSTNAME,
    ContractError,
    build_updated_config,
    load_inventory,
    routes_from_expression,
    tunnel_path_expression,
    validate_access_app,
    validate_tunnel_config,
)

INVENTORY = Path("deploy/odyssey-dev-product-routes.tsv")
LEGACY_EXPRESSION = (
    r"^/api/(odyssey|styles\.css|app\.js|client\.js|environment\.js|request|conversation)$"
)


def tunnel_config(expression: str = LEGACY_EXPRESSION) -> dict[str, object]:
    """Return the smallest realistic shared-tunnel configuration fixture."""
    return {
        "ingress": [
            {"hostname": "n8n.ragdehl.com", "service": "http://n8n:5678"},
            {
                "hostname": PRODUCTION_HOSTNAME,
                "service": "http://n8n:5678",
                "originRequest": {
                    "access": {
                        "audTag": ["production-audience"],
                        "required": True,
                        "teamName": "example-team",
                    }
                },
            },
            {"hostname": DEV_HOSTNAME, "path": expression, "service": DEV_ORIGIN},
            {"service": "http_status:404"},
        ],
        "warp-routing": {"enabled": False},
    }


def access_apps() -> list[dict[str, object]]:
    """Return a hostname-wide protected DEV Access application fixture."""
    return [
        {
            "id": "dev-app",
            "name": "Odyssey DEV",
            "type": "self_hosted",
            "domain": DEV_HOSTNAME,
            "self_hosted_domains": [DEV_HOSTNAME],
            "policies": [{"id": "allow", "decision": "allow"}],
        }
    ]


def test_inventory_is_the_complete_explicit_ui2_product_surface() -> None:
    """Keep browser assets and API operations in one narrow canonical inventory."""
    routes = load_inventory(INVENTORY)
    assert [(route.method, route.path, route.kind) for route in routes] == [
        ("GET", "/api/odyssey", "static"),
        ("GET", "/api/styles.css", "static"),
        ("GET", "/api/environment.js", "static"),
        ("GET", "/api/app.js", "static"),
        ("GET", "/api/client.js", "static"),
        ("GET", "/api/icons.js", "static"),
        ("GET", "/api/speaker-identities.js", "static"),
        ("GET", "/api/notes.js", "static"),
        ("GET", "/api/notes-client.js", "static"),
        ("GET", "/api/calendar.js", "static"),
        ("GET", "/api/calendar-client.js", "static"),
        ("GET", "/api/reminders.js", "static"),
        ("GET", "/api/mnemosyne.js", "static"),
        ("GET", "/api/rich-content.js", "static"),
        ("GET", "/api/notebook.js", "static"),
        ("GET", "/api/visual.js", "static"),
        ("GET", "/api/progress.js", "static"),
        ("GET", "/api/preferences.js", "static"),
        ("GET", "/api/ui-text.js", "static"),
        ("GET", "/api/insights.js", "static"),
        ("GET", "/api/insights-chart.js", "static"),
        ("GET", "/api/manifest.webmanifest", "static"),
        ("GET", "/api/push-sw.js", "static"),
        ("GET", "/api/icons/odyssey-192.png", "static"),
        ("GET", "/api/icons/odyssey-512.png", "static"),
        ("GET", "/api/icons/odyssey-maskable-512.png", "static"),
        ("GET", "/api/portraits/{portrait}.webp", "static"),
        ("POST", "/api/request", "api"),
        ("POST", "/api/conversation", "api"),
        ("POST", "/api/notes", "api"),
        ("POST", "/api/calendar", "api"),
        ("POST", "/api/reminders", "api"),
        ("POST", "/api/insights", "api"),
    ]


def test_reconciliation_sets_only_the_canonical_dev_path_expression() -> None:
    """Preserve every shared-tunnel field except the stale DEV path expression."""
    routes = load_inventory(INVENTORY)
    before = tunnel_config()
    original = copy.deepcopy(before)
    after = build_updated_config(before, routes)

    assert before == original
    assert after["ingress"][0:2] == original["ingress"][0:2]  # type: ignore[index]
    assert after["ingress"][-1] == {"service": "http_status:404"}  # type: ignore[index]
    assert after["warp-routing"] == original["warp-routing"]
    assert validate_tunnel_config(after, routes) == tuple(route.path for route in routes)
    assert routes_from_expression(after["ingress"][2]["path"]) == tuple(  # type: ignore[index]
        route.path for route in routes
    )


def test_reconciliation_removes_only_obsolete_exact_static_asset_paths() -> None:
    """Retire stale DEV modules while preserving the explicit canonical inventory."""
    routes = load_inventory(INVENTORY)
    current = tunnel_config(
        r"^/api/(odyssey|styles\\.css|app\\.js|deferred_diagnosis\\.js|presence\\.js|request)$"
    )
    after = build_updated_config(current, routes)
    assert validate_tunnel_config(after, routes) == tuple(route.path for route in routes)


def test_inventory_and_expression_allow_bounded_underscores_in_exact_paths(tmp_path: Path) -> None:
    """A literal underscore is valid in a bounded path segment, not a regex operator."""
    inventory = tmp_path / "routes.tsv"
    inventory.write_text("GET\t/api/deferred_diagnosis.js\tstatic\n", encoding="utf-8")
    routes = load_inventory(inventory)
    expression = tunnel_path_expression(routes)
    assert routes_from_expression(expression) == ("/api/deferred_diagnosis.js",)


def test_inventory_and_expression_allow_nested_static_assets_without_path_traversal(
    tmp_path: Path,
) -> None:
    """Serve explicit icon paths while keeping route segments literal and bounded."""
    inventory = tmp_path / "routes.tsv"
    inventory.write_text("GET\t/api/icons/odyssey-512.png\tstatic\n", encoding="utf-8")
    routes = load_inventory(inventory)
    expression = tunnel_path_expression(routes)
    assert routes_from_expression(expression) == ("/api/icons/odyssey-512.png",)
    inventory.write_text("GET\t/api/icons/../notes.js\tstatic\n", encoding="utf-8")
    with pytest.raises(ContractError, match="unsafe route"):
        load_inventory(inventory)


def test_reconciliation_is_idempotent() -> None:
    """Avoid a control-plane write when the live route contract already matches."""
    routes = load_inventory(INVENTORY)
    current = tunnel_config(tunnel_path_expression(routes))
    assert build_updated_config(current, routes) == current


def test_validation_rejects_reordered_equivalent_route_expression() -> None:
    """The post-update route expression must match the canonical ordered contract exactly."""
    routes = load_inventory(INVENTORY)
    reordered = tunnel_config(tunnel_path_expression(tuple(reversed(routes))))
    with pytest.raises(ContractError, match="inventory is stale"):
        validate_tunnel_config(reordered, routes)


def test_cloudflare_double_escaped_periods_match_only_literal_dev_asset_routes() -> None:
    """Migrate observed double escapes but never validate them as exact live matches."""
    routes = load_inventory(INVENTORY)
    current = tunnel_config(r"^/api/(odyssey|styles\\.css|environment\\.js|request)$")
    updated = build_updated_config(current, routes)
    assert validate_tunnel_config(updated, routes) == tuple(route.path for route in routes)
    with pytest.raises(ContractError, match="unsupported regex"):
        routes_from_expression(current["ingress"][2]["path"])  # type: ignore[index]
    with pytest.raises(ContractError, match="unsupported regex"):
        routes_from_expression(r"^/api/(item\\d)$")
    with pytest.raises(ContractError, match="unescaped regex wildcard"):
        routes_from_expression(r"^/api/(app.js)$")


def test_reconciliation_rejects_an_unapproved_live_route() -> None:
    """Never remove or absorb an unexpected path during an authorized narrow update."""
    routes = load_inventory(INVENTORY)
    current = tunnel_config(r"^/api/(odyssey|admin)$")
    with pytest.raises(ContractError, match="outside the static asset inventory"):
        build_updated_config(current, routes)


def test_reconciliation_rejects_wrong_origin_or_open_fallback() -> None:
    """Fail closed rather than broadening origin or n8n editor reachability."""
    routes = load_inventory(INVENTORY)
    wrong_origin = tunnel_config()
    wrong_origin["ingress"][2]["service"] = "http://n8n:5678"  # type: ignore[index]
    with pytest.raises(ContractError, match="unexpected origin"):
        build_updated_config(wrong_origin, routes)

    open_fallback = tunnel_config()
    open_fallback["ingress"][-1] = {"service": "http://n8n:5678"}  # type: ignore[index]
    with pytest.raises(ContractError, match="explicit 404"):
        build_updated_config(open_fallback, routes)


def test_access_validation_requires_hostname_wide_allow_protection() -> None:
    """Keep all explicit DEV routes behind the existing host-wide Access boundary."""
    app = validate_access_app(access_apps())
    assert app["domain"] == DEV_HOSTNAME

    path_limited = access_apps()
    path_limited[0]["self_hosted_domains"] = [f"{DEV_HOSTNAME}/api/odyssey"]
    with pytest.raises(ContractError, match="hostname-wide"):
        validate_access_app(path_limited)

    denied = access_apps()
    denied[0]["policies"] = [{"decision": "deny"}]
    with pytest.raises(ContractError, match="policy decision"):
        validate_access_app(denied)


@pytest.mark.parametrize(
    ("failure", "expected"),
    [
        (FileNotFoundError("token unavailable"), "UNKNOWN"),
        (ContractError("route mismatch"), "DRIFT"),
    ],
)
def test_machine_status_distinguishes_unavailable_control_plane_from_drift(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    failure: Exception,
    expected: str,
) -> None:
    """Keep missing credentials/network distinct from an authoritative live mismatch."""

    def fail_inspection() -> dict[str, object]:
        raise failure

    monkeypatch.setattr(public_routes, "inspect_live", fail_inspection)
    monkeypatch.setattr(
        "sys.argv",
        ["odyssey_dev_public_routes.py", "status", "--machine"],
    )
    assert public_routes.main() == 1
    assert capsys.readouterr().out.strip() == expected


def test_live_update_requires_explicit_human_authorization_flag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Prevent the checked-in repair command from becoming routine implicit authority."""
    monkeypatch.setattr(
        "sys.argv",
        ["odyssey_dev_public_routes.py", "update"],
    )
    assert public_routes.main() == 2
    assert "requires --authorized-dev-change" in capsys.readouterr().err


def test_edge_preview_rule_is_the_only_change_and_keeps_n8n_and_production() -> None:
    """The runtime-edge preview adds one rule before the n8n DEV rule and removes only that."""
    routes = load_inventory(INVENTORY)
    config = tunnel_config(tunnel_path_expression(routes))
    enabled = public_routes.build_preview_config(config, True)
    assert enabled["ingress"][2] == public_routes.EDGE_PREVIEW_RULE
    assert [
        item for item in enabled["ingress"] if item != public_routes.EDGE_PREVIEW_RULE
    ] == config["ingress"]
    assert validate_tunnel_config(enabled, routes) == validate_tunnel_config(config, routes)
    assert public_routes.build_preview_config(enabled, True) == enabled
    assert public_routes.build_preview_config(enabled, False) == config
    hijack = copy.deepcopy(config)
    hijack["ingress"].insert(
        0, {**public_routes.EDGE_PREVIEW_RULE, "service": "http://elsewhere:1"}
    )
    with pytest.raises(ContractError):
        public_routes.build_preview_config(hijack, True)


def test_dev_origin_switch_changes_only_the_product_rule_service() -> None:
    """Cutover and rollback between n8n and the runtime edge keep hostname, paths and the rest."""
    routes = load_inventory(INVENTORY)
    config = tunnel_config(tunnel_path_expression(routes))
    edge = public_routes.build_origin_config(config, public_routes.EDGE_ORIGIN)
    changed = [(a, b) for a, b in zip(config["ingress"], edge["ingress"], strict=True) if a != b]
    assert changed == [
        (config["ingress"][2], {**config["ingress"][2], "service": public_routes.EDGE_ORIGIN})
    ]
    assert validate_tunnel_config(edge, routes) == validate_tunnel_config(config, routes)
    assert public_routes.build_origin_config(edge, DEV_ORIGIN) == config
    with pytest.raises(ContractError):
        public_routes.build_origin_config(config, "http://n8n:5678")


# --- One generic route for agent portraits (Edgar, 22/12/2026) --------------------------------


def test_portraits_are_one_fixed_anchored_alternative_in_the_tunnel_expression() -> None:
    routes = load_inventory(INVENTORY)
    expression = tunnel_path_expression(routes)
    assert r"|portraits/[a-z0-9-]{1,64}\.webp|" in expression
    assert expression.startswith("^/api/(") and expression.endswith(")$")
    # Every other route stays an exact literal; the portrait route decodes back to its placeholder.
    assert routes_from_expression(expression) == tuple(route.path for route in routes)
    assert sum("[" in alternative for alternative in expression[7:-2].split("|")) == 1


@pytest.mark.parametrize(
    "alternative",
    [
        r"portraits/[a-z0-9-]{1,65}\.webp",
        r"portraits/[a-z0-9_-]{1,64}\.webp",
        r"portraits/[a-z0-9/-]{1,64}\.webp",
        r"portraits/.*\.webp",
        r"portraits/[a-z0-9-]+\.webp",
        r"portraits/[a-z0-9-]{1,64}\.png",
        r"notes/[a-z0-9-]{1,64}\.webp",
        r"portraits/[a-z0-9-]{1,64}.webp",
    ],
)
def test_any_other_pattern_is_rejected_as_unsupported(alternative: str) -> None:
    with pytest.raises(ContractError):
        routes_from_expression(rf"^/api/(odyssey|{alternative})$")


@pytest.mark.parametrize(
    "line",
    [
        "POST\t/api/portraits/{portrait}.webp\tstatic",
        "GET\t/api/portraits/{portrait}.webp\tapi",
        "GET\t/api/portraits/{portrait}.png\tstatic",
        "GET\t/api/{portrait}.webp\tstatic",
        "GET\t/api/portraits/{name}.webp\tstatic",
        "GET\t/api/portraits/sub/{portrait}.webp\tstatic",
    ],
)
def test_the_inventory_accepts_only_the_one_portrait_placeholder(tmp_path: Path, line: str) -> None:
    inventory = tmp_path / "routes.tsv"
    inventory.write_text(f"GET\t/api/odyssey\tstatic\n{line}\n", encoding="utf-8")
    with pytest.raises(ContractError):
        load_inventory(inventory)


@pytest.mark.parametrize(
    ("path", "reaches_origin"),
    [
        ("/api/portraits/hermes.webp", True),
        ("/api/portraits/hermes-avatar.webp", True),
        ("/api/portraits/agent-of-the-future-2.webp", True),
        ("/api/portraits/Hermes.webp", False),
        ("/api/portraits/../notes.webp", False),
        ("/api/portraits/%2e%2e.webp", False),
        ("/api/portraits/sub/hermes.webp", False),
        ("/api/portraits/hermes.webp.png", False),
        ("/api/portraits/hermes.png", False),
        ("/api/portraits/.webp", False),
        ("/api/portraits/hermes_x.webp", False),
        ("/api/portraits/" + "a" * 65 + ".webp", False),
        ("/api/portraitsx/hermes.webp", False),
        ("/api/portraits/", False),
        ("/api/notes", True),
        ("/api/notes/x", False),
        ("/api/app.js", True),
        ("/api/appxjs", False),
    ],
)
def test_the_live_expression_lets_through_only_safe_portrait_names(
    path: str, reaches_origin: bool
) -> None:
    """Cloudflare evaluates the path as an RE2 regex; this one has the same meaning in Python."""
    import re

    expression = tunnel_path_expression(load_inventory(INVENTORY))
    assert (re.search(expression, path) is not None) is reaches_origin


def test_portrait_paths_expand_only_safe_regular_webp_files(tmp_path: Path) -> None:
    folder = tmp_path / "portraits"
    (folder / "sub").mkdir(parents=True)
    for name in ("hermes.webp", "hermes-avatar.webp", "Bad.webp", "x_y.webp", "notes.png"):
        (folder / name).write_bytes(b"RIFF")
    (folder / "sub" / "deep.webp").write_bytes(b"RIFF")
    (folder / "linked.webp").symlink_to(folder / "hermes.webp")
    assert public_routes.portrait_paths(tmp_path) == (
        "/api/portraits/hermes-avatar.webp",
        "/api/portraits/hermes.webp",
    )
    expanded = public_routes.expanded_routes(load_inventory(INVENTORY), tmp_path)
    assert "/api/portraits/{portrait}.webp" not in {route.path for route in expanded}
    assert {route.path for route in expanded} >= {"/api/portraits/hermes.webp", "/api/notes"}
