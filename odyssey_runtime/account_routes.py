"""Which runtime a verified Access principal reaches (shared engine B, hybrid transition).

Edgar 27/12/2026: the edge maps an authenticated principal to a synthetic demo/guest account of
the shared engine, fail-closed, while the personal account keeps its own isolated runtime.

The route list is one explicit JSON file, read once by the edge:

    {"v": 1,
     "personal": [{"issuer": "...", "subject": "..."}],
     "accounts": [{"issuer": "...", "subject": "...", "actor": "<stable account id>"}]}

- Only a principal the edge verified (Cloudflare Access JWT, signature checked) is routed.
- A ``personal`` principal reaches the personal runtime, exactly as today.
- An ``accounts`` principal reaches the shared engine as that account's stable actor; the shared
  engine refuses any actor its own account registry does not list.
- Any other principal is refused. Any invalid entry refuses the whole list (the edge does not
  start); a principal listed twice, or in both lists, is invalid.

Nothing in the browser body can choose the route or the actor.
"""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

_ACTOR = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


class RouteListError(ValueError):
    """The route list is invalid; nobody is routed by it."""


class PrincipalNotRouted(PermissionError):
    """A verified principal the route list does not name."""


@dataclass(frozen=True, slots=True)
class Route:
    kind: str  # "personal" or "account"
    actor: str | None = None


def _principal(row: object, extra: frozenset[str] = frozenset()) -> tuple[str, str]:
    if not isinstance(row, Mapping) or set(row) != {"issuer", "subject", *extra}:
        raise RouteListError("route entry shape is invalid")
    issuer, subject = row["issuer"], row["subject"]
    for value in (issuer, subject):
        if (
            not isinstance(value, str)
            or not value.strip()
            or len(value) > 512
            or any(ord(c) < 32 or ord(c) == 127 for c in value)
        ):
            raise RouteListError("route principal is invalid")
    return issuer, subject


class PrincipalRoutes:
    def __init__(self, routes: Mapping[tuple[str, str], Route]) -> None:
        self._routes = dict(routes)

    @classmethod
    def load(cls, path: Path) -> PrincipalRoutes:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise RouteListError("route list is unreadable") from error
        if not isinstance(raw, Mapping) or raw.get("v") != 1:
            raise RouteListError("route list shape is invalid")
        if set(raw) != {"v", "personal", "accounts"}:
            raise RouteListError("route list shape is invalid")
        if not isinstance(raw["personal"], list) or not isinstance(raw["accounts"], list):
            raise RouteListError("route list shape is invalid")
        routes: dict[tuple[str, str], Route] = {}
        actors: set[str] = set()

        def add(key: tuple[str, str], route: Route) -> None:
            if key in routes:
                raise RouteListError("a principal is listed more than once")
            routes[key] = route

        for row in raw["personal"]:
            add(_principal(row), Route("personal"))
        for row in raw["accounts"]:
            key = _principal(row, frozenset({"actor"}))
            actor = row["actor"]
            if not isinstance(actor, str) or not _ACTOR.fullmatch(actor) or actor in actors:
                raise RouteListError("route actor is invalid or repeated")
            actors.add(actor)
            add(key, Route("account", actor))
        return cls(routes)

    def has_personal(self) -> bool:
        return any(route.kind == "personal" for route in self._routes.values())

    def route(self, principal: Mapping[str, str] | None) -> Route:
        if not isinstance(principal, Mapping):
            raise PrincipalNotRouted("no verified principal")
        found = self._routes.get((principal.get("issuer"), principal.get("subject")))
        if found is None:
            raise PrincipalNotRouted("principal is not routed")
        return found
