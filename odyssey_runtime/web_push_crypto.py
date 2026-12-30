"""Web Push message encryption (RFC 8291, aes128gcm of RFC 8188) and VAPID (RFC 8292).

Only standard primitives from the ``cryptography`` package (P-256 ECDH, ECDSA/SHA-256, HKDF,
AES-128-GCM); it is imported lazily so the rest of the runtime does not depend on it. The VAPID
private key is read from a file outside the repository and is never logged or returned.
"""

from __future__ import annotations

import base64
import json
import os
import struct
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

RECORD_SIZE = 4096


def b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def b64url_decode(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _primitives() -> Any:
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec, utils
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF

    return hashes, serialization, ec, utils, AESGCM, HKDF


def _hkdf(salt: bytes, ikm: bytes, info: bytes, length: int) -> bytes:
    hashes, _s, _ec, _u, _aes, hkdf = _primitives()
    return hkdf(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(ikm)


def encrypt(
    payload: bytes,
    user_public_key: bytes,
    auth_secret: bytes,
    *,
    server_private_key: Any = None,
    salt: bytes | None = None,
) -> bytes:
    """Encrypt one push message body for a subscription (single aes128gcm record).

    ``server_private_key`` and ``salt`` are only fixed by tests (RFC 8291 Appendix A); in use a
    fresh ephemeral key and random salt are generated for every message.
    """
    hashes, serialization, ec, _u, aesgcm, _h = _primitives()
    if len(payload) > RECORD_SIZE - 17:
        raise ValueError("push payload is too large")
    salt = os.urandom(16) if salt is None else salt
    server_private_key = server_private_key or ec.generate_private_key(ec.SECP256R1())
    server_public = server_private_key.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
    )
    user_key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), user_public_key)
    shared = server_private_key.exchange(ec.ECDH(), user_key)
    ikm = _hkdf(auth_secret, shared, b"WebPush: info\x00" + user_public_key + server_public, 32)
    cek = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    ciphertext = aesgcm(cek).encrypt(nonce, payload + b"\x02", None)
    header = salt + struct.pack("!IB", RECORD_SIZE, len(server_public)) + server_public
    return header + ciphertext


class VapidKey:
    """The application server's VAPID key pair, loaded from a private PEM file (0600)."""

    def __init__(self, private_key: Any) -> None:
        self._key = private_key

    @classmethod
    def load(cls, path: Path) -> VapidKey:
        _h, serialization, _ec, _u, _a, _k = _primitives()
        mode = path.stat().st_mode & 0o777
        if mode & 0o077:
            raise PermissionError("VAPID key file must not be readable by group or others")
        return cls(serialization.load_pem_private_key(path.read_bytes(), password=None))

    @classmethod
    def generate_pem(cls) -> bytes:
        """A new P-256 private key in PEM, for the operator to store outside the repository."""
        _h, serialization, ec, _u, _a, _k = _primitives()
        return ec.generate_private_key(ec.SECP256R1()).private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )

    def application_server_key(self) -> str:
        """Public key for ``pushManager.subscribe`` (not a secret)."""
        _h, serialization, _ec, _u, _a, _k = _primitives()
        return b64url(
            self._key.public_key().public_bytes(
                serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint
            )
        )

    def authorization(self, endpoint: str, subject: str, now: float | None = None) -> str:
        """``Authorization: vapid t=<JWT>, k=<public key>`` for one push service origin."""
        hashes, _s, ec, utils, _a, _k = _primitives()
        parts = urlsplit(endpoint)
        claims = {
            "aud": f"{parts.scheme}://{parts.netloc}",
            "exp": int((time.time() if now is None else now) + 12 * 3600),
            "sub": subject,
        }
        signing_input = (
            b64url(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
            + "."
            + b64url(json.dumps(claims, separators=(",", ":")).encode())
        )
        r, s = utils.decode_dss_signature(
            self._key.sign(signing_input.encode(), ec.ECDSA(hashes.SHA256()))
        )
        signature = r.to_bytes(32, "big") + s.to_bytes(32, "big")
        return f"vapid t={signing_input}.{b64url(signature)}, k={self.application_server_key()}"
