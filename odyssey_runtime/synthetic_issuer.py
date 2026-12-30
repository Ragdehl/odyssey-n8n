"""A local token issuer for the synthetic accounts of the DEV shared engine (27/12/2026).

The loopback B edge verifies identities exactly as it verifies Cloudflare Access (RS256 signature,
issuer, audience, expiry, ``access_jwt.AccessVerifier``); only the key comes from here instead of
the Access certs URL. It exists so synthetic demo/guest accounts can be exercised end to end
without Cloudflare. Limits, enforced by the edge configuration:

- DEV only, loopback listener only, and never together with personal principals: a token from
  this issuer can only ever name a synthetic account of the shared engine;
- the private key is a synthetic test credential kept under the B data root (0600), never in the
  repository; the public JWKS beside it is what the edge reads.
"""

from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path
from typing import Any

ISSUER = "https://synthetic-b.odyssey-dev.invalid"
AUDIENCE = "odyssey-dev-b-synthetic"
KID = "synthetic-b-1"


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _int_b64url(value: int) -> str:
    return _b64url(value.to_bytes((value.bit_length() + 7) // 8, "big"))


def create(directory: Path) -> Path:
    """Create the key pair once: ``issuer.pem`` (0600) and ``issuer-jwks.json``. Returns JWKS."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import rsa

    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    pem, jwks = directory / "issuer.pem", directory / "issuer-jwks.json"
    if pem.exists():
        return jwks
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    descriptor = os.open(pem, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
    numbers = key.public_key().public_numbers()
    jwks.write_text(
        json.dumps(
            {
                "keys": [
                    {
                        "kty": "RSA",
                        "kid": KID,
                        "alg": "RS256",
                        "n": _int_b64url(numbers.n),
                        "e": _int_b64url(numbers.e),
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    return jwks


def mint(pem_path: Path, subject: str, ttl_seconds: int = 3600) -> str:
    """A signed assertion naming ``subject`` (a synthetic account's route-list subject)."""
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    key: Any = serialization.load_pem_private_key(pem_path.read_bytes(), None)
    now = int(time.time())
    header = _b64url(json.dumps({"alg": "RS256", "kid": KID, "typ": "JWT"}).encode())
    claims = _b64url(
        json.dumps(
            {"iss": ISSUER, "aud": [AUDIENCE], "sub": subject, "iat": now, "exp": now + ttl_seconds}
        ).encode()
    )
    signature = key.sign(f"{header}.{claims}".encode(), padding.PKCS1v15(), hashes.SHA256())
    return f"{header}.{claims}.{_b64url(signature)}"


def verifier(jwks_path: Path) -> Any:
    """The edge's verifier for this issuer: the Access verifier with the local public keys."""
    from .access_jwt import AccessVerifier

    document = json.loads(jwks_path.read_text(encoding="utf-8"))
    return AccessVerifier(ISSUER, AUDIENCE, fetch_certs=lambda _url: document)


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    make = sub.add_parser("create")
    make.add_argument("--dir", required=True, type=Path)
    token = sub.add_parser("mint")
    token.add_argument("--pem", required=True, type=Path)
    token.add_argument("--subject", required=True)
    token.add_argument("--ttl", type=int, default=3600)
    args = parser.parse_args()
    if args.command == "create":
        print(create(args.dir))
    else:
        print(mint(args.pem, args.subject, args.ttl))


if __name__ == "__main__":
    main()
