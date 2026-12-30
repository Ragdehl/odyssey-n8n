"""Provision the DEV shared engine B data root with synthetic demo/guest accounts (27/12/2026).

Creates, once and only under ``--root`` (default /data/odyssey-dev/shared-engine-b):
accounts/<slug>/{vault (git), state} with fictional notes and a SELF binding, the account
registry, the synthetic token issuer, the principal route list (synthetic accounts only, no
personal principal), the web assets and a copy of the embedding model cache. Nothing of the
personal DEV runtime is read except the public model cache and the repository's web assets.
Existing files are kept; run it again to fill in what is missing.

    .venv/bin/python scripts/odyssey_dev_b_provision.py --source /home/ragdehl/projects/odyssey-dev-b
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from odyssey_core.identity_boundary import SelfBindingRepository  # noqa: E402
from odyssey_core.storage import VaultRepository  # noqa: E402
from odyssey_runtime import synthetic_issuer  # noqa: E402
from scripts import odyssey_mvp_fixtures as fixtures  # noqa: E402

# Fictional people only.
ACCOUNTS = [
    {
        "actor": "b0000001-1111-4000-8000-000000000001",
        "slug": "mireia-demo",
        "kind": "demo",
        "self": ("Mireia Montoro", "Vivo en Soria y trabajo como enfermera.\n"),
        "people": [
            (
                "noa-montoro",
                "Noa Montoro",
                "Noa es mi hermana y vive en Zaragoza.\n",
                ["hermana"],
            ),
            (
                "fermin-lafuente",
                "Fermín Lafuente",
                "Fermín es compañero del hospital.\n",
                ["compañero"],
            ),
        ],
    },
    {
        "actor": "b0000002-2222-4000-8000-000000000002",
        "slug": "dario-guest",
        "kind": "guest",
        "self": ("Darío Bielsa", "Vivo en Cuenca y doy clases de música.\n"),
        "people": [
            ("berta-bielsa", "Berta Bielsa", "Berta es mi madre y tiene un huerto.\n", ["madre"]),
            ("rodrigo-saez", "Rodrigo Sáez", "Rodrigo toca el bajo en mi grupo.\n", ["amigo"]),
        ],
    },
    {
        "actor": "b0000003-3333-4000-8000-000000000003",
        "slug": "elia-guest",
        "kind": "guest",
        "self": ("Elia Ibáñez", "Vivo en Manresa y estudio biología.\n"),
        "people": [
            ("arnau-ibanez", "Arnau Ibáñez", "Arnau es mi padre y es panadero.\n", ["padre"]),
        ],
    },
]


def _git(vault: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=odyssey-b", "-c", "user.email=odyssey-b@example.invalid", *args],
        cwd=vault,
        check=True,
        capture_output=True,
    )


def provision_account(base: Path, account: dict, schema: dict) -> bool:
    root = base / account["slug"]
    vault = root / "vault"
    if vault.exists():
        return False
    self_name, self_body = account["self"]
    rows = [
        fixtures.FixtureNote(
            f"people/{account['slug']}.md", account["slug"], self_name, "person", self_body
        )
    ]
    rows += [
        fixtures.FixtureNote(
            f"people/{note_id}.md",
            note_id,
            name,
            "person",
            body,
            (("relationship_to_user", relation),),
        )
        for note_id, name, body, relation in account["people"]
    ]
    for row in rows:
        (vault / row.path).parent.mkdir(parents=True, exist_ok=True)
        (vault / row.path).write_text(fixtures._markdown(row, schema), encoding="utf-8")
    _git(vault, "init", "--quiet")
    _git(vault, "add", ".")
    _git(vault, "commit", "--quiet", "-m", "synthetic baseline")
    (root / "state").mkdir(mode=0o700, parents=True, exist_ok=True)
    SelfBindingRepository(root / "state", VaultRepository(vault), schema).bind(
        account["actor"], account["slug"]
    )
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", type=Path, default=Path("/data/odyssey-dev/shared-engine-b"))
    parser.add_argument("--source", type=Path, default=ROOT)
    parser.add_argument(
        "--model-cache", type=Path, default=Path("/data/odyssey-dev/runtime/embedding-cache")
    )
    args = parser.parse_args()
    root: Path = args.root
    root.mkdir(mode=0o750, parents=True, exist_ok=True)
    schema = json.loads((args.source / "config/note-schema.json").read_text(encoding="utf-8"))
    base = root / "accounts"
    base.mkdir(mode=0o750, exist_ok=True)
    made = [a["slug"] for a in ACCOUNTS if provision_account(base, a, schema)]
    registry = root / "accounts.json"
    if not registry.exists():
        registry.write_text(
            json.dumps(
                {
                    "v": 1,
                    "accounts": [
                        {"actor": a["actor"], "slug": a["slug"], "kind": a["kind"]}
                        for a in ACCOUNTS
                    ],
                },
                indent=1,
            ),
            encoding="utf-8",
        )
    jwks = synthetic_issuer.create(root / "issuer")
    routes = root / "principal-routes.json"
    if not routes.exists():
        routes.write_text(
            json.dumps(
                {
                    "v": 1,
                    "personal": [],
                    "accounts": [
                        {
                            "issuer": synthetic_issuer.ISSUER,
                            "subject": a["slug"],
                            "actor": a["actor"],
                        }
                        for a in ACCOUNTS
                    ],
                },
                indent=1,
            ),
            encoding="utf-8",
        )
    cache = root / "embedding-cache"
    if not cache.exists():
        shutil.copytree(args.model_cache, cache, symlinks=True)
    web = root / "web"
    commit = subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=args.source, check=True, capture_output=True, text=True
    ).stdout.strip()
    if web.exists():
        shutil.rmtree(web)  # derived assets of the checked-out commit, rebuilt each time
    shutil.copytree(args.source / "odyssey_web", web)
    (web / "environment.js").write_text(
        "globalThis.ODYSSEY_DEPLOYMENT = Object.freeze("
        f'{{environment: "DEV", commit: "{commit}"}});\n',
        encoding="utf-8",
    )
    subprocess.run(
        [sys.executable, str(args.source / "scripts/odyssey_web_versioning.py"), str(web), commit],
        check=True,
        capture_output=True,
    )
    print(
        json.dumps(
            {"root": str(root), "accounts_created": made, "jwks": str(jwks), "commit": commit}
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
