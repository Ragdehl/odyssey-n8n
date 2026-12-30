"""Shared engine B (Edgar 26/12/2026): one process, one composition per synthetic account.

Target architecture with a hybrid transition: the person's own account keeps its isolated
environment-built runtime; this host serves only synthetic demo and guest accounts while B is
validated. Nothing here opens access to anyone: the edge does not route to it.

- ``AccountRegistry`` is fail-closed. It is read from one JSON file; any invalid entry refuses
  the whole registry, an absent file serves nobody, and an actor that is not listed is refused
  (never served by a default account). Only ``demo`` and ``guest`` kinds exist: a personal
  account cannot be registered here.
- Each account owns a directory ``<base>/<slug>/`` with its vault, indexes, state and pending
  work; the directories must be real (no symlink) and inside the base.
- ``SharedRuntimeHost`` builds each account's composition lazily with ``build_runtime`` (no
  environment read or change), shares the engine's single bounded embedding model, caps the
  number of live compositions and the requests running at once, and hands an authenticated
  actor only its own composition.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from threading import BoundedSemaphore, Lock
from typing import Any

from odyssey_core.identity_boundary import (
    AuthenticatedActorContext,
    ExternalPrincipal,
    IdentityBoundaryError,
)

from .composition import AccountSettings, RuntimeComposition, SharedEngine, build_runtime

KINDS = frozenset({"demo", "guest"})
_ACTOR = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")


class AccountRegistryError(ValueError):
    """The registry is invalid; it serves nobody."""


class UnknownAccount(IdentityBoundaryError):
    """The actor is not a registered account of this host (the server answers 400)."""


class AccountLimit(RuntimeError):
    """The host already holds as many live compositions as it may."""


@dataclass(frozen=True, slots=True)
class AccountEntry:
    actor: str
    slug: str
    kind: str


class AccountRegistry:
    """Registered synthetic accounts, by stable actor id (fail-closed)."""

    def __init__(self, base: Path, entries: Mapping[str, AccountEntry]) -> None:
        self.base = base
        self._entries = dict(entries)

    @classmethod
    def load(cls, path: Path, base: Path) -> AccountRegistry:
        if base.is_symlink() or not base.is_dir():
            raise AccountRegistryError("account base must be a real directory")
        base = base.resolve()
        if not path.is_file():
            return cls(base, {})
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            raise AccountRegistryError("registry is unreadable") from error
        if not isinstance(raw, Mapping) or raw.get("v") != 1 or set(raw) != {"v", "accounts"}:
            raise AccountRegistryError("registry shape is invalid")
        rows = raw["accounts"]
        if not isinstance(rows, list):
            raise AccountRegistryError("registry shape is invalid")
        entries: dict[str, AccountEntry] = {}
        slugs: set[str] = set()
        for row in rows:
            if not isinstance(row, Mapping) or set(row) != {"actor", "slug", "kind"}:
                raise AccountRegistryError("account entry shape is invalid")
            actor, slug, kind = row["actor"], row["slug"], row["kind"]
            if not isinstance(actor, str) or not _ACTOR.fullmatch(actor):
                raise AccountRegistryError("account actor is invalid")
            if not isinstance(slug, str) or not _SLUG.fullmatch(slug):
                raise AccountRegistryError("account slug is invalid")
            if kind not in KINDS:
                raise AccountRegistryError("only synthetic demo or guest accounts are served")
            if actor in entries or slug in slugs:
                raise AccountRegistryError("account actor or slug is repeated")
            directory = base / slug
            if directory.is_symlink() or (directory.exists() and not directory.is_dir()):
                raise AccountRegistryError("account directory must be a real directory")
            entries[actor] = AccountEntry(actor, slug, kind)
            slugs.add(slug)
        return cls(base, entries)

    def actors(self) -> list[str]:
        return sorted(self._entries)

    def settings_for(self, actor: str, schema_template_path: Path) -> AccountSettings:
        entry = self._entries.get(actor)
        if entry is None:
            raise UnknownAccount("actor is not a registered account")
        root = self.base / entry.slug
        for part in (root, root / "vault", root / "runtime", root / "state"):
            if part.is_symlink():
                raise AccountRegistryError("account directories must not be links")
        if not (root / "vault").is_dir():
            raise AccountRegistryError("account vault is missing")  # provisioning makes it
        resolved = root.resolve()
        if resolved.parent != self.base:
            raise AccountRegistryError("account directory escapes the base")
        (root / "runtime").mkdir(mode=0o700, exist_ok=True)
        (root / "state").mkdir(mode=0o700, exist_ok=True)
        return AccountSettings(
            vault_root=root / "vault",
            runtime_root=root / "runtime",
            state_root=root / "state",
            pending_root=root / "state" / "pending",
            schema_template_path=schema_template_path,
            actor=actor,
            reminder_notes=True,
            # Its own subscriptions and deliveries; whether push leaves the process at all is the
            # engine's setting (off, or a recorder in synthetic use).
            web_push=True,
            dedicated=True,
        )


class SharedRuntimeHost:
    """One engine, one lazily built composition per registered account, bounded."""

    def __init__(
        self,
        registry: AccountRegistry,
        engine: SharedEngine,
        schema_template_path: Path,
        *,
        max_accounts: int = 4,
        request_slots: int = 2,
        builder: Callable[[AccountSettings, SharedEngine], RuntimeComposition] = build_runtime,
    ) -> None:
        self.registry, self.engine = registry, engine
        self.schema_template_path = schema_template_path
        self.max_accounts = max_accounts
        self._builder = builder
        self._compositions: dict[str, RuntimeComposition] = {}
        self._lock = Lock()
        self._requests = BoundedSemaphore(max(1, request_slots))

    def composition(self, actor: AuthenticatedActorContext) -> RuntimeComposition:
        if not isinstance(actor, AuthenticatedActorContext):
            raise UnknownAccount("an authenticated actor is required")
        with self._lock:
            existing = self._compositions.get(actor.stable_user_id)
            if existing is not None:
                return existing
            settings = self.registry.settings_for(actor.stable_user_id, self.schema_template_path)
            if len(self._compositions) >= self.max_accounts:
                raise AccountLimit("the host holds its maximum of live accounts")
            built = self._builder(settings, self.engine)
            self._compositions[actor.stable_user_id] = built
            return built

    def execute_product(
        self,
        actor: AuthenticatedActorContext,
        message: str,
        request_id: str,
        conversation_id: str | None = None,
    ) -> dict[str, Any]:
        runtime = self.composition(actor)
        with self._requests:
            return runtime.execute_product(message, request_id, conversation_id, actor)

    def notes(
        self, actor: AuthenticatedActorContext, operation: str, payload: Mapping[str, Any]
    ) -> dict[str, Any]:
        runtime = self.composition(actor)
        with self._requests:
            return runtime.notes(operation, dict(payload), actor)

    def start(self) -> dict[str, str]:
        """Build every registered account's composition now (up to the maximum), so its reminder
        emitter runs after a restart without waiting for that account's first request (found
        27/12 while planning the personal account's move to B: lazy compositions leave due
        reminders unsent until the person opens the app)."""
        started: dict[str, str] = {}
        for actor in self.registry.actors():
            try:
                self.composition(AuthenticatedActorContext(actor))
                started[actor] = "started"
            except (AccountLimit, AccountRegistryError) as error:
                started[actor] = type(error).__name__
        return started

    def mnemosyne_tick(self) -> list[dict[str, Any]]:
        """One executor pass over every registered account, each in its own composition."""
        report: list[dict[str, Any]] = []
        for actor in self.registry.actors():
            try:
                runtime = self.composition(AuthenticatedActorContext(actor))
            except (AccountLimit, AccountRegistryError) as error:
                report.append({"outcome": "skipped", "error": type(error).__name__})
                continue
            report.extend(runtime.mnemosyne_tick())
        return report


# Runtime methods the HTTP server calls with ``(…, authenticated_actor, external_principal)``.
DISPATCHED = frozenset(
    {
        "append_conversation_turn",
        "archive_conversation",
        "calendar",
        "cancel_product_request",
        "create_conversation",
        "execute_product",
        "insights",
        "interface_language",
        "list_conversations",
        "list_conversations_with_welcome",
        "load_conversation",
        "main_conversation",
        "notes",
        "product_progress",
        "project_identity_presentation",
        "reminders",
        "restore_conversation",
        "update_conversation_feedback",
    }
)


class AccountDispatcher:
    """The runtime interface ``server.serve`` expects, answering each call from the caller's
    own composition. Only an authenticated actor the registry lists is served: an external
    principal, no identity or an unknown actor is refused (never the personal runtime's)."""

    def __init__(self, host: SharedRuntimeHost) -> None:
        self._host = host

    def __getattr__(self, name: str) -> Callable[..., Any]:
        if name not in DISPATCHED:
            raise AttributeError(name)

        def call(*args: Any, **kwargs: Any) -> Any:
            values = [*args, *kwargs.values()]
            if any(isinstance(value, ExternalPrincipal) for value in values):
                raise UnknownAccount("the shared engine accepts authenticated actors only")
            actors = [value for value in values if isinstance(value, AuthenticatedActorContext)]
            if len(actors) != 1:
                raise UnknownAccount("an authenticated actor is required")
            runtime = self._host.composition(actors[0])
            if name in {"execute_product", "notes"}:
                with self._host._requests:
                    return getattr(runtime, name)(*args, **kwargs)
            return getattr(runtime, name)(*args, **kwargs)

        return call


def main() -> None:
    """Serve the shared engine on loopback only, for synthetic accounts (not deployed)."""
    import argparse
    import os
    from dataclasses import replace

    from .composition import EngineSettings, PushSettings
    from .server import serve

    parser = argparse.ArgumentParser()
    parser.add_argument("--registry", required=True, type=Path)
    parser.add_argument("--base", required=True, type=Path)
    parser.add_argument("--schema", required=True, type=Path)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--max-accounts", type=int, default=4)
    parser.add_argument("--request-slots", type=int, default=2)
    parser.add_argument("--push", choices=("off", "record"), default="off")
    parser.add_argument("--push-record", type=Path)
    parser.add_argument("--eager", action="store_true", help="build every account at start")
    args = parser.parse_args()
    if os.environ.get("ODYSSEY_AGENT_ACTIVATIONS") == "1":
        raise SystemExit("Mnemósine activations stay off in the shared engine until reviewed")
    # Real push services are never used here until reviewed: push is off or recorded.
    push = PushSettings("record", record_path=args.push_record) if args.push == "record" else None
    settings = replace(EngineSettings.from_environment(), push=push)
    host = SharedRuntimeHost(
        AccountRegistry.load(args.registry, args.base),
        SharedEngine(settings),
        args.schema,
        max_accounts=args.max_accounts,
        request_slots=args.request_slots,
    )
    if args.eager:
        print(f"odyssey-shared-engine: started {host.start()}", flush=True)
    serve(AccountDispatcher(host), host="127.0.0.1", port=args.port)  # type: ignore[arg-type]


if __name__ == "__main__":
    main()
