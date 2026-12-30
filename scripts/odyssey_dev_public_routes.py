#!/usr/bin/env python3
"""Validate and narrowly reconcile Odyssey's public DEV Cloudflare route contract."""

from __future__ import annotations

import argparse
import copy
import json
import re
import stat
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ACCOUNT_ID = "224a4945cdca213494403f1e84673e2e"
TUNNEL_ID = "0b99a438-fdb8-4978-9035-ef48df039bc4"
DEV_HOSTNAME = "odyssey-dev.ragdehl.com"
DEV_ORIGIN = "http://172.18.0.1:28780"  # NOSONAR - same-host Docker bridge behind edge TLS.
PRODUCTION_HOSTNAME = "odyssey.ragdehl.com"
EDGE_ORIGIN = "http://172.18.0.1:28784"  # NOSONAR - runtime web edge on the same Docker bridge.
# Runtime web edge preview (no n8n), served beside the n8n routes on the same hostname and
# therefore behind the same hostname-wide Access application.
EDGE_PREVIEW_RULE = {
    "hostname": DEV_HOSTNAME,
    "path": "^/api-edge/",
    "service": EDGE_ORIGIN,
}
TOKEN_FILE = Path("/home/ragdehl/.config/odyssey/secrets/cloudflare-api-token")
API_ROOT = "https://api.cloudflare.com/client/v4"
INVENTORY_FILE = Path(__file__).resolve().parents[1] / "deploy" / "odyssey-dev-product-routes.tsv"
# Agent portraits (Edgar, 22/12/2026): one generic route for every native agent's portrait, now and
# later, instead of one tunnel entry per file. It is the only non-literal route: a single path
# segment of lowercase letters, digits and hyphens with the .webp extension, directly under the
# existing /api/portraits/ namespace (no dots, slashes or subdirectories, so no traversal). The
# inventory names it with a fixed placeholder; the tunnel holds one fixed, anchored alternative.
# Only the code's own native portraits live there; a person's private agent portraits must be
# served by an authorized per-person endpoint, never by this public static route.
PORTRAIT_ROUTE = "/api/portraits/{portrait}.webp"
PORTRAIT_ALTERNATIVE = r"portraits/[a-z0-9-]{1,64}\.webp"
PORTRAIT_NAME = re.compile(r"[a-z0-9-]{1,64}")


class ContractError(RuntimeError):
    """Report a fail-closed mismatch in the bounded DEV public-route contract."""


class ControlPlaneUnavailable(ContractError):
    """Report that live Cloudflare state could not be read authoritatively."""


@dataclass(frozen=True)
class ProductRoute:
    """Describe one explicitly allowed Odyssey DEV browser or API route."""

    method: str
    path: str
    kind: str


def load_inventory(path: Path) -> tuple[ProductRoute, ...]:
    """Load the canonical explicit DEV route inventory and reject unsafe entries."""
    routes: list[ProductRoute] = []
    for line_number, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 3:
            raise ContractError(f"invalid route inventory line {line_number}")
        method, route_path, kind = parts
        if method not in {"GET", "POST"} or kind not in {"static", "api"}:
            raise ContractError(f"invalid route inventory contract on line {line_number}")
        if route_path == PORTRAIT_ROUTE:
            if (method, kind) != ("GET", "static"):
                raise ContractError(f"portrait route must be a static GET on line {line_number}")
            routes.append(ProductRoute(method=method, path=route_path, kind=kind))
            continue
        parts = route_path.removeprefix("/api/").split("/")
        if (
            not route_path.startswith("/api/")
            or any(part in {"", ".", ".."} for part in parts)
            or any(re.fullmatch(r"[A-Za-z0-9._-]+", part) is None for part in parts)
        ):
            raise ContractError(f"unsafe route inventory path on line {line_number}")
        routes.append(ProductRoute(method=method, path=route_path, kind=kind))
    if not routes or len({route.path for route in routes}) != len(routes):
        raise ContractError("route inventory must contain unique paths")
    return tuple(routes)


def tunnel_path_expression(routes: tuple[ProductRoute, ...]) -> str:
    """Build the exact anchored Cloudflare tunnel expression for the route inventory."""
    alternatives = [
        PORTRAIT_ALTERNATIVE
        if route.path == PORTRAIT_ROUTE
        else route.path.removeprefix("/api/").replace(".", r"\.")
        for route in routes
    ]
    return rf"^/api/({'|'.join(alternatives)})$"


def _routes_from_expression(
    expression: str, *, allow_legacy_double_escaped_periods: bool = False
) -> tuple[str, ...]:
    """Decode bounded literal alternatives; optionally recognize the observed legacy encoding."""
    prefix = "^/api/("
    suffix = ")$"
    if not expression.startswith(prefix) or not expression.endswith(suffix):
        raise ContractError("DEV tunnel path is not an exact Odyssey API expression")
    encoded = expression[len(prefix) : -len(suffix)]
    if not encoded:
        raise ContractError("DEV tunnel path expression is empty")
    paths: list[str] = []
    for alternative in encoded.split("|"):
        if alternative == PORTRAIT_ALTERNATIVE:
            # The one approved pattern, recognized only by exact equality: any other regex fails.
            paths.append(PORTRAIT_ROUTE)
            continue
        decoded: list[str] = []
        cursor = 0
        while cursor < len(alternative):
            character = alternative[cursor]
            if character == "\\":
                if alternative.startswith(r"\.", cursor):
                    decoded.append(".")
                    cursor += 2
                    continue
                if allow_legacy_double_escaped_periods and alternative.startswith(r"\\.", cursor):
                    decoded.append(".")
                    cursor += 3
                    continue
                raise ContractError("DEV tunnel path contains unsupported regex semantics")
            if character == ".":
                raise ContractError("DEV tunnel path contains an unescaped regex wildcard")
            if not re.fullmatch(r"[A-Za-z0-9_/-]", character):
                raise ContractError("DEV tunnel path contains unsupported regex semantics")
            decoded.append(character)
            cursor += 1
        relative = "".join(decoded)
        if any(part in {"", ".", ".."} for part in relative.split("/")):
            raise ContractError("DEV tunnel path contains an empty or traversal segment")
        paths.append(f"/api/{relative}")
    if len(set(paths)) != len(paths):
        raise ContractError("DEV tunnel path expression contains duplicates")
    return tuple(paths)


def routes_from_expression(expression: str) -> tuple[str, ...]:
    """Decode only literal exact-path alternatives and reject wildcard-dot patterns."""
    return _routes_from_expression(expression)


def _find_dev_ingress(config: dict[str, Any]) -> dict[str, Any]:
    """Return the unique DEV ingress rule from a Cloudflare tunnel configuration."""
    ingress = config.get("ingress")
    if not isinstance(ingress, list):
        raise ContractError("tunnel configuration has no ingress list")
    matches = [
        item
        for item in ingress
        if item.get("hostname") == DEV_HOSTNAME and item != EDGE_PREVIEW_RULE
    ]
    if len(matches) != 1:
        raise ContractError("tunnel must contain exactly one Odyssey DEV ingress rule")
    rule = matches[0]
    if rule.get("service") not in (DEV_ORIGIN, EDGE_ORIGIN):
        raise ContractError("Odyssey DEV ingress targets an unexpected origin")
    if set(rule) - {"hostname", "path", "service"}:
        raise ContractError("Odyssey DEV ingress contains unexpected settings")
    return rule


def validate_tunnel_config(
    config: dict[str, Any], routes: tuple[ProductRoute, ...]
) -> tuple[str, ...]:
    """Validate that the live DEV rule exactly covers the canonical route inventory."""
    rule = _find_dev_ingress(config)
    expression = rule.get("path")
    if not isinstance(expression, str):
        raise ContractError("Odyssey DEV ingress has no path expression")
    actual = routes_from_expression(expression)
    expected = tuple(route.path for route in routes)
    if expression != tunnel_path_expression(routes) or actual != expected:
        raise ContractError("Odyssey DEV public route inventory is stale")
    fallback = config.get("ingress", [])[-1]
    if fallback != {"service": "http_status:404"}:
        raise ContractError("tunnel fallback is not the required explicit 404")
    return actual


def build_updated_config(
    config: dict[str, Any], routes: tuple[ProductRoute, ...]
) -> dict[str, Any]:
    """Return a copy with only the bounded DEV path expression reconciled."""
    current_rule = _find_dev_ingress(config)
    expression = current_rule.get("path")
    if not isinstance(expression, str):
        raise ContractError("Odyssey DEV ingress has no path expression")
    # Older control-plane state contains doubled period escapes. Accept that form only
    # as a migration input; never validate it as the canonical live expression. The
    # returned config below rewrites it to one Go-regex escape per literal dot.
    current_routes = set(
        _routes_from_expression(expression, allow_legacy_double_escaped_periods=True)
    )
    expected_routes = {route.path for route in routes}
    retired_static_assets = current_routes - expected_routes
    if any(
        re.fullmatch(r"/api/[A-Za-z0-9_-]+\.(?:css|js)", route) is None
        for route in retired_static_assets
    ):
        raise ContractError("DEV ingress contains a route outside the static asset inventory")
    if config.get("ingress", [])[-1] != {"service": "http_status:404"}:
        raise ContractError("tunnel fallback is not the required explicit 404")
    updated = copy.deepcopy(config)
    updated_rule = _find_dev_ingress(updated)
    updated_rule["path"] = tunnel_path_expression(routes)
    return updated


def validate_access_app(apps: list[dict[str, Any]]) -> dict[str, Any]:
    """Require one hostname-wide DEV Access application with an allow policy."""
    matches = [app for app in apps if app.get("domain") == DEV_HOSTNAME]
    if len(matches) != 1:
        raise ContractError("Cloudflare Access must contain one Odyssey DEV application")
    app = matches[0]
    if app.get("type") != "self_hosted":
        raise ContractError("Odyssey DEV Access application is not self-hosted")
    domains = app.get("self_hosted_domains")
    if domains != [DEV_HOSTNAME]:
        raise ContractError("Odyssey DEV Access application is not hostname-wide")
    policies = app.get("policies")
    if not isinstance(policies, list) or not policies:
        raise ContractError("Odyssey DEV Access application has no policy")
    if any(policy.get("decision") != "allow" for policy in policies):
        raise ContractError("Odyssey DEV Access application has an unexpected policy decision")
    return app


def _read_token(path: Path) -> str:
    """Read the protected API token without exposing it through output or arguments."""
    file_stat = path.stat()
    if not stat.S_ISREG(file_stat.st_mode) or file_stat.st_mode & 0o077:
        raise ContractError("Cloudflare API token file permissions are unsafe")
    token = path.read_text(encoding="utf-8").strip()
    if not token or "\n" in token:
        raise ContractError("Cloudflare API token file is invalid")
    return token


def _api_request(
    path: str,
    token: str,
    *,
    method: str = "GET",
    payload: dict[str, Any] | None = None,
) -> Any:
    """Call one fixed Cloudflare API resource and return its successful result."""
    body = None if payload is None else json.dumps(payload, separators=(",", ":")).encode()
    request = urllib.request.Request(
        f"{API_ROOT}{path}",
        data=body,
        method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            document = json.load(response)
    except urllib.error.HTTPError as error:
        try:
            error_document = json.loads(error.read())
            errors = error_document.get("errors", [])
        except (json.JSONDecodeError, AttributeError):
            errors = []
        raise ControlPlaneUnavailable(
            f"Cloudflare API returned HTTP {error.code}: {errors}"
        ) from error
    except OSError as error:
        raise ControlPlaneUnavailable(f"Cloudflare API is unavailable: {error}") from error
    if document.get("success") is not True:
        raise ControlPlaneUnavailable(
            f"Cloudflare API rejected the request: {document.get('errors', [])}"
        )
    return document.get("result")


def _fetch_tunnel(token: str) -> dict[str, Any]:
    """Fetch the fixed shared tunnel configuration used by Odyssey DEV."""
    result = _api_request(f"/accounts/{ACCOUNT_ID}/cfd_tunnel/{TUNNEL_ID}/configurations", token)
    if not isinstance(result, dict) or not isinstance(result.get("config"), dict):
        raise ContractError("Cloudflare tunnel response is invalid")
    return result


def _fetch_access_apps(token: str) -> list[dict[str, Any]]:
    """Fetch Access applications in the fixed account for DEV protection validation."""
    result = _api_request(f"/accounts/{ACCOUNT_ID}/access/apps?per_page=100", token)
    if not isinstance(result, list):
        raise ContractError("Cloudflare Access response is invalid")
    return result


def _production_ingress(config: dict[str, Any]) -> dict[str, Any]:
    """Return the unique production Odyssey ingress for before/after comparison."""
    matches = [
        item for item in config.get("ingress", []) if item.get("hostname") == PRODUCTION_HOSTNAME
    ]
    if len(matches) != 1:
        raise ContractError("shared tunnel has no unique production Odyssey ingress")
    return matches[0]


def inspect_live() -> dict[str, Any]:
    """Inspect and validate the live DEV tunnel plus hostname-wide Access boundary."""
    routes = load_inventory(INVENTORY_FILE)
    token = _read_token(TOKEN_FILE)
    tunnel = _fetch_tunnel(token)
    config = tunnel["config"]
    access = validate_access_app(_fetch_access_apps(token))
    actual_routes = validate_tunnel_config(config, routes)
    _production_ingress(config)
    return {
        "version": tunnel.get("version"),
        "routes": actual_routes,
        "dev_origin": "runtime-edge"
        if _find_dev_ingress(config)["service"] == EDGE_ORIGIN
        else "n8n",
        "edge_preview": EDGE_PREVIEW_RULE in config.get("ingress", []),
        "access_name": access.get("name"),
        "access_policy_count": len(access.get("policies", [])),
    }


def update_live() -> dict[str, Any]:
    """Reconcile the exact DEV route expression and verify all other live state is unchanged."""
    routes = load_inventory(INVENTORY_FILE)
    token = _read_token(TOKEN_FILE)
    before_tunnel = _fetch_tunnel(token)
    before_config = before_tunnel["config"]
    before_production = copy.deepcopy(_production_ingress(before_config))
    before_access = copy.deepcopy(validate_access_app(_fetch_access_apps(token)))
    updated_config = build_updated_config(before_config, routes)
    changed = updated_config != before_config
    if changed:
        _api_request(
            f"/accounts/{ACCOUNT_ID}/cfd_tunnel/{TUNNEL_ID}/configurations",
            token,
            method="PUT",
            payload={"config": updated_config},
        )
    after_tunnel = _fetch_tunnel(token)
    after_config = after_tunnel["config"]
    actual_routes = validate_tunnel_config(after_config, routes)
    expected_after = copy.deepcopy(updated_config)
    _find_dev_ingress(expected_after)["path"] = _find_dev_ingress(after_config).get("path")
    if after_config != expected_after:
        raise ContractError(
            "post-update tunnel configuration differs from the approved narrow diff"
        )
    if _production_ingress(after_config) != before_production:
        raise ContractError("production Odyssey ingress changed unexpectedly")
    after_access = validate_access_app(_fetch_access_apps(token))
    if after_access != before_access:
        raise ContractError("Odyssey DEV Access application changed unexpectedly")
    return {
        "changed": changed,
        "before_version": before_tunnel.get("version"),
        "after_version": after_tunnel.get("version"),
        "routes": actual_routes,
        "production_unchanged": True,
        "access_unchanged": True,
    }


def build_preview_config(config: dict[str, Any], enabled: bool) -> dict[str, Any]:
    """Add (just before the n8n DEV rule) or remove only the runtime-edge preview rule."""
    _find_dev_ingress(config)
    if config.get("ingress", [])[-1] != {"service": "http_status:404"}:
        raise ContractError("tunnel fallback is not the required explicit 404")
    stray = [
        item
        for item in config["ingress"]
        if item.get("path") == EDGE_PREVIEW_RULE["path"] and item != EDGE_PREVIEW_RULE
    ]
    if stray:
        raise ContractError("an unexpected rule already uses the preview path")
    updated = copy.deepcopy(config)
    ingress = [item for item in updated["ingress"] if item != EDGE_PREVIEW_RULE]
    if enabled:
        position = ingress.index(_find_dev_ingress(updated))
        ingress.insert(position, copy.deepcopy(EDGE_PREVIEW_RULE))
    updated["ingress"] = ingress
    return updated


def preview_live(enabled: bool) -> dict[str, Any]:
    """Toggle the preview rule and verify nothing else in the tunnel or Access changed."""
    routes = load_inventory(INVENTORY_FILE)
    token = _read_token(TOKEN_FILE)
    before_tunnel = _fetch_tunnel(token)
    before_config = before_tunnel["config"]
    validate_tunnel_config(before_config, routes)
    before_access = copy.deepcopy(validate_access_app(_fetch_access_apps(token)))
    updated_config = build_preview_config(before_config, enabled)
    changed = updated_config != before_config
    if changed:
        _api_request(
            f"/accounts/{ACCOUNT_ID}/cfd_tunnel/{TUNNEL_ID}/configurations",
            token,
            method="PUT",
            payload={"config": updated_config},
        )
    after_tunnel = _fetch_tunnel(token)
    after_config = after_tunnel["config"]
    if after_config != updated_config:
        raise ContractError("post-update tunnel configuration differs from the preview diff")
    validate_tunnel_config(after_config, routes)
    if _production_ingress(after_config) != _production_ingress(before_config):
        raise ContractError("production Odyssey ingress changed unexpectedly")
    if validate_access_app(_fetch_access_apps(token)) != before_access:
        raise ContractError("Odyssey DEV Access application changed unexpectedly")
    return {
        "changed": changed,
        "preview_enabled": enabled,
        "before_version": before_tunnel.get("version"),
        "after_version": after_tunnel.get("version"),
        "production_unchanged": True,
        "access_unchanged": True,
    }


def build_origin_config(config: dict[str, Any], origin: str) -> dict[str, Any]:
    """Point only the DEV product rule (same hostname and path) at n8n or the runtime edge."""
    if origin not in (DEV_ORIGIN, EDGE_ORIGIN):
        raise ContractError("unexpected DEV origin")
    updated = copy.deepcopy(config)
    _find_dev_ingress(updated)["service"] = origin
    return updated


def origin_live(origin: str) -> dict[str, Any]:
    """Switch the DEV product origin and verify nothing else in the tunnel or Access changed."""
    routes = load_inventory(INVENTORY_FILE)
    token = _read_token(TOKEN_FILE)
    before_tunnel = _fetch_tunnel(token)
    before_config = before_tunnel["config"]
    validate_tunnel_config(before_config, routes)
    before_access = copy.deepcopy(validate_access_app(_fetch_access_apps(token)))
    updated_config = build_origin_config(before_config, origin)
    changed = updated_config != before_config
    if changed:
        _api_request(
            f"/accounts/{ACCOUNT_ID}/cfd_tunnel/{TUNNEL_ID}/configurations",
            token,
            method="PUT",
            payload={"config": updated_config},
        )
    after_tunnel = _fetch_tunnel(token)
    after_config = after_tunnel["config"]
    if after_config != updated_config:
        raise ContractError("post-update tunnel configuration differs from the origin diff")
    validate_tunnel_config(after_config, routes)
    if _production_ingress(after_config) != _production_ingress(before_config):
        raise ContractError("production Odyssey ingress changed unexpectedly")
    if validate_access_app(_fetch_access_apps(token)) != before_access:
        raise ContractError("Odyssey DEV Access application changed unexpectedly")
    return {
        "changed": changed,
        "origin": origin,
        "before_version": before_tunnel.get("version"),
        "after_version": after_tunnel.get("version"),
        "production_unchanged": True,
        "access_unchanged": True,
    }


def _parser() -> argparse.ArgumentParser:
    """Build the bounded command-line interface for status and authorized reconciliation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action",
        choices=("status", "update", "preview-on", "preview-off", "origin-edge", "origin-n8n"),
    )
    parser.add_argument("--machine", action="store_true")
    parser.add_argument(
        "--authorized-dev-change",
        action="store_true",
        help="confirm separate human authorization for the DEV-only Cloudflare mutation",
    )
    return parser


def main() -> int:
    """Run a read-only live check or the explicitly authorized narrow DEV update."""
    arguments = _parser().parse_args()
    if arguments.action != "status" and not arguments.authorized_dev_change:
        print(
            f"odyssey-dev-public-routes: {arguments.action} requires --authorized-dev-change",
            file=sys.stderr,
        )
        return 2
    try:
        if arguments.action == "status":
            result = inspect_live()
        elif arguments.action == "update":
            result = update_live()
        elif arguments.action.startswith("origin-"):
            result = origin_live(EDGE_ORIGIN if arguments.action == "origin-edge" else DEV_ORIGIN)
        else:
            result = preview_live(arguments.action == "preview-on")
    except (ContractError, OSError) as error:
        if arguments.machine:
            print("UNKNOWN" if isinstance(error, (ControlPlaneUnavailable, OSError)) else "DRIFT")
        else:
            print(f"odyssey-dev-public-routes: {error}", file=sys.stderr)
        return 1
    if arguments.machine:
        print("MATCH")
    else:
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


def portrait_paths(web_root: Path) -> tuple[str, ...]:
    """Concrete public paths of the portraits the generic route serves from a web root."""
    folder = web_root / "portraits"
    return tuple(
        f"/api/portraits/{path.name}"
        for path in sorted(folder.glob("*.webp"))
        if path.is_file()
        and not path.is_symlink()
        and PORTRAIT_NAME.fullmatch(path.name.removesuffix(".webp"))
    )


def expanded_routes(routes: tuple[ProductRoute, ...], web_root: Path) -> tuple[ProductRoute, ...]:
    """The inventory with the portrait route replaced by the portraits that actually exist."""
    expanded: list[ProductRoute] = []
    for route in routes:
        if route.path == PORTRAIT_ROUTE:
            expanded.extend(
                ProductRoute("GET", path, "static") for path in portrait_paths(web_root)
            )
        else:
            expanded.append(route)
    return tuple(expanded)
