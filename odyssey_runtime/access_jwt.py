"""Cloudflare Access JWT verification for the runtime web edge (standard library only).

Follows Cloudflare's "Validate JWTs" guidance: the ``Cf-Access-Jwt-Assertion`` header is an RS256
JWT; its ``kid`` selects a key from ``https://<team>.cloudflareaccess.com/cdn-cgi/access/certs``
(keys rotate every six weeks, the previous key stays valid seven days); ``iss`` must equal the team
domain, ``aud`` must contain the application's AUD tag, ``exp`` must be in the future and ``nbf``
not in the future. A valid signature alone is not accepted.

Signature verification is RSASSA-PKCS1-v1_5 with SHA-256 (RFC 8017 §8.2.2): the expected encoded
message is rebuilt and compared in constant time, so no ASN.1 parsing of attacker data occurs.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import time
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

# DER prefix of DigestInfo for SHA-256 (RFC 8017 §9.2 note 1).
_SHA256_DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")
_MIN_MODULUS_BYTES = 256  # 2048-bit keys or larger
_MAX_TOKEN_BYTES = 16384


class AccessDenied(Exception):
    """The request does not carry a valid Access identity for this application."""


def _b64url(segment: str) -> bytes:
    if not segment or any(
        c not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for c in segment
    ):
        raise AccessDenied("malformed segment")
    return base64.urlsafe_b64decode(segment + "=" * (-len(segment) % 4))


def _rsa_key(jwk: Mapping[str, Any]) -> tuple[int, int] | None:
    if (
        jwk.get("kty") != "RSA"
        or jwk.get("alg", "RS256") != "RS256"
        or jwk.get("use", "sig") != "sig"
    ):
        return None
    try:
        modulus = int.from_bytes(_b64url(str(jwk["n"])), "big")
        exponent = int.from_bytes(_b64url(str(jwk["e"])), "big")
    except (KeyError, AccessDenied, ValueError):
        return None
    if (modulus.bit_length() + 7) // 8 < _MIN_MODULUS_BYTES or exponent < 3 or exponent % 2 == 0:
        return None
    return modulus, exponent


def verify_rs256(signing_input: bytes, signature: bytes, key: tuple[int, int]) -> bool:
    """RSASSA-PKCS1-v1_5 / SHA-256 verification."""
    modulus, exponent = key
    size = (modulus.bit_length() + 7) // 8
    if len(signature) != size:
        return False
    value = int.from_bytes(signature, "big")
    if value >= modulus:
        return False
    encoded = pow(value, exponent, modulus).to_bytes(size, "big")
    digest_info = _SHA256_DIGEST_INFO + hashlib.sha256(signing_input).digest()
    padding = size - len(digest_info) - 3
    if padding < 8:
        return False
    expected = b"\x00\x01" + b"\xff" * padding + b"\x00" + digest_info
    return hmac.compare_digest(encoded, expected)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


_CERTS_OPENER = urllib.request.build_opener(_NoRedirect)


def _fetch_certs(url: str) -> Mapping[str, Any]:
    if not url.startswith("https://"):
        raise AccessDenied("certs URL must be https")
    # TLS is verified by the default context; redirects are refused so keys only come from the team.
    with _CERTS_OPENER.open(url, timeout=5) as response:
        return json.loads(response.read(1 << 20))


class AccessVerifier:
    """Verify ``Cf-Access-Jwt-Assertion`` for one Access application."""

    def __init__(
        self,
        team_domain: str,
        audience: str,
        *,
        fetch_certs: Callable[[str], Mapping[str, Any]] = _fetch_certs,
        clock: Callable[[], float] = time.time,
        leeway_s: float = 60,
        min_refresh_s: float = 60,
    ) -> None:
        team_domain = team_domain.rstrip("/")
        if not team_domain.startswith("https://") or not audience:
            raise ValueError("Access team domain must be https and audience non-empty")
        self.issuer = team_domain
        self.audience = audience
        self.certs_url = f"{team_domain}/cdn-cgi/access/certs"
        self._fetch = fetch_certs
        self._clock = clock
        self._leeway = leeway_s
        self._min_refresh = min_refresh_s
        self._keys: dict[str, tuple[int, int]] = {}
        self._fetched_at = float("-inf")
        self._lock = threading.Lock()

    def _key(self, kid: str) -> tuple[int, int]:
        with self._lock:
            key = self._keys.get(kid)
            if key is None and self._clock() - self._fetched_at >= self._min_refresh:
                self._fetched_at = self._clock()
                try:
                    document = self._fetch(self.certs_url)
                except Exception as error:  # network or JSON failure: deny, keep old keys
                    raise AccessDenied("certs unavailable") from error
                keys = {}
                for jwk in document.get("keys", []) if isinstance(document, Mapping) else []:
                    if isinstance(jwk, Mapping) and isinstance(jwk.get("kid"), str):
                        parsed = _rsa_key(jwk)
                        if parsed is not None:
                            keys[jwk["kid"]] = parsed
                if keys:
                    self._keys = keys
                key = self._keys.get(kid)
        if key is None:
            raise AccessDenied("unknown key")
        return key

    def principal(self, assertion: object) -> dict[str, str]:
        """Return ``{"issuer", "subject"}`` for a valid assertion or raise ``AccessDenied``."""
        if not isinstance(assertion, str) or not assertion or len(assertion) > _MAX_TOKEN_BYTES:
            raise AccessDenied("missing assertion")
        parts = assertion.split(".")
        if len(parts) != 3:
            raise AccessDenied("malformed assertion")
        try:
            header = json.loads(_b64url(parts[0]))
            claims = json.loads(_b64url(parts[1]))
        except (ValueError, UnicodeDecodeError, RecursionError) as error:
            raise AccessDenied("malformed assertion") from error
        if (
            not isinstance(header, dict)
            or header.get("alg") != "RS256"
            or not isinstance(header.get("kid"), str)
        ):
            raise AccessDenied("unsupported header")
        key = self._key(header["kid"])
        if not verify_rs256(f"{parts[0]}.{parts[1]}".encode("ascii"), _b64url(parts[2]), key):
            raise AccessDenied("bad signature")
        if not isinstance(claims, dict):
            raise AccessDenied("bad claims")
        now = self._clock()
        audience = claims.get("aud")
        audiences = (
            [audience]
            if isinstance(audience, str)
            else audience
            if isinstance(audience, list)
            else []
        )
        expires = claims.get("exp")
        not_before = claims.get("nbf")
        subject = claims.get("sub")
        if (
            claims.get("iss") != self.issuer
            or self.audience not in audiences
            or not isinstance(expires, (int, float))
            or isinstance(expires, bool)
            or expires <= now - self._leeway
            or (
                not_before is not None
                and (
                    not isinstance(not_before, (int, float))
                    or isinstance(not_before, bool)
                    or not_before > now + self._leeway
                )
            )
            or not isinstance(subject, str)
            or not subject.strip()
        ):
            raise AccessDenied("claims rejected")
        return {"issuer": claims["iss"], "subject": subject}
