"""The DEV B edge's local synthetic issuer (27/12/2026): real RS256 verification, narrow scope."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

pytest.importorskip("cryptography")

from odyssey_runtime import account_routes, public_edge, synthetic_issuer  # noqa: E402
from odyssey_runtime.access_jwt import AccessDenied  # noqa: E402

ACTOR = "aaaaaaaa-0000-4000-8000-000000000001"


def _routes(tmp_path: Path, personal: bool = False) -> account_routes.PrincipalRoutes:
    path = tmp_path / "routes.json"
    principal = {"issuer": synthetic_issuer.ISSUER, "subject": "ana"}
    path.write_text(
        json.dumps(
            {
                "v": 1,
                "personal": [{"issuer": synthetic_issuer.ISSUER, "subject": "p"}]
                if personal
                else [],
                "accounts": [{**principal, "actor": ACTOR}],
            }
        ),
        encoding="utf-8",
    )
    return account_routes.PrincipalRoutes.load(path)


def test_minted_tokens_verify_and_altered_or_foreign_ones_do_not(tmp_path: Path) -> None:
    jwks = synthetic_issuer.create(tmp_path / "issuer")
    pem = tmp_path / "issuer" / "issuer.pem"
    assert pem.stat().st_mode & 0o777 == 0o600
    verify = synthetic_issuer.verifier(jwks)
    token = synthetic_issuer.mint(pem, "ana")
    assert verify.principal(token) == {"issuer": synthetic_issuer.ISSUER, "subject": "ana"}
    header, claims, signature = token.split(".")
    forged = json.loads(base64.urlsafe_b64decode(claims + "=="))
    forged["sub"] = "bruno"
    altered = base64.urlsafe_b64encode(json.dumps(forged).encode()).rstrip(b"=").decode()
    with pytest.raises(AccessDenied):
        verify.principal(f"{header}.{altered}.{signature}")
    other = synthetic_issuer.create(tmp_path / "other")
    with pytest.raises(AccessDenied):  # signed by another key
        synthetic_issuer.verifier(other).principal(token)
    with pytest.raises(AccessDenied):  # expired
        verify.principal(synthetic_issuer.mint(pem, "ana", ttl_seconds=-3600))
    assert synthetic_issuer.create(tmp_path / "issuer") == jwks  # never replaced


def test_the_synthetic_issuer_serves_only_dev_synthetic_accounts_on_loopback(
    tmp_path: Path,
) -> None:
    jwks = synthetic_issuer.create(tmp_path / "issuer")
    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<html></html>", encoding="utf-8")
    common = {
        "web_root": web,
        "internal_base_url": "http://127.0.0.1:9",
        "dev_stable_user_id": "eeeeeeee-0000-4000-8000-000000000005",
        "access": synthetic_issuer.verifier(jwks),
        "shared_internal_base_url": "http://127.0.0.1:28790",
        "synthetic_identity": True,
    }
    config = public_edge.EdgeConfig(environment="DEV", principal_routes=_routes(tmp_path), **common)
    with pytest.raises(ValueError):  # never beyond loopback
        public_edge._require_access_off_loopback(config, "0.0.0.0")
    public_edge._require_access_off_loopback(config, "127.0.0.1")
    with pytest.raises(ValueError):  # never together with a personal principal
        public_edge.EdgeConfig(
            environment="DEV", principal_routes=_routes(tmp_path, personal=True), **common
        )
    with pytest.raises(ValueError):  # never in PROD
        public_edge.EdgeConfig(
            environment="PROD",
            principal_routes=_routes(tmp_path),
            **{**common, "dev_stable_user_id": None},
        )
