"""Experimental Unix-socket transport for one real FastEmbed model in physical harnesses.

This module is deliberately outside Odyssey product/runtime composition. The caller owns
the server lifecycle; isolated harness processes receive a client through an injected
FastEmbedTextEmbedder factory.
"""

from __future__ import annotations

import json
import os
import socket
import socketserver
import struct
import threading
from collections.abc import Sequence
from pathlib import Path

from odyssey_core.semantic import FastEmbedTextEmbedder


def _read_exact(sock: socket.socket, count: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < count:
        chunk = sock.recv(count - len(chunks))
        if not chunk:
            raise ConnectionError("shared_embedder_peer_closed")
        chunks.extend(chunk)
    return bytes(chunks)


def _send(sock: socket.socket, value: dict) -> None:
    payload = json.dumps(value, separators=(",", ":"), allow_nan=False).encode()
    sock.sendall(struct.pack("!I", len(payload)) + payload)


def _receive(sock: socket.socket) -> dict:
    size = struct.unpack("!I", _read_exact(sock, 4))[0]
    if size > 64 * 1024 * 1024:
        raise ValueError("shared_embedder_message_too_large")
    return json.loads(_read_exact(sock, size))


class _Server(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = False


class SharedFastEmbedderServer:
    """Serve the exact local FastEmbed implementation through a private Unix socket."""

    def __init__(self, socket_path: Path, cache_dir: Path | None = None):
        self.socket_path = Path(socket_path)
        self.socket_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.socket_path.parent, 0o700)
        if self.socket_path.exists():
            raise FileExistsError(self.socket_path)
        self.embedder = FastEmbedTextEmbedder(cache_dir=cache_dir, local_files_only=True)
        self._model_lock = threading.Lock()
        self._calls_lock = threading.Lock()
        self.calls: list[dict] = []
        owner = self

        class Handler(socketserver.BaseRequestHandler):
            def handle(self):
                try:
                    request = _receive(self.request)
                    operation = request.get("operation")
                    if operation == "metadata":
                        result = {
                            "model_name": owner.embedder.model_name,
                            "model_version": owner.embedder.model_version,
                            "server_pid": os.getpid(),
                        }
                    elif operation in {"embed_documents", "embed_queries"}:
                        texts = request.get("texts")
                        if not isinstance(texts, list) or not all(
                            isinstance(t, str) for t in texts
                        ):
                            raise ValueError("shared_embedder_texts_must_be_strings")
                        with owner._model_lock:
                            vectors = getattr(owner.embedder, operation)(texts)
                        result = {"vectors": [list(vector) for vector in vectors]}
                        with owner._calls_lock:
                            owner.calls.append(
                                {
                                    "operation": operation,
                                    "worker_pid": request.get("worker_pid"),
                                    "text_count": len(texts),
                                }
                            )
                    else:
                        raise ValueError("shared_embedder_unknown_operation")
                    _send(self.request, {"ok": True, **result})
                except Exception as error:
                    try:
                        _send(
                            self.request, {"ok": False, "error": f"{type(error).__name__}: {error}"}
                        )
                    except OSError:
                        pass

        self.server = _Server(str(self.socket_path), Handler)
        os.chmod(self.socket_path, 0o600)
        self.thread = threading.Thread(
            target=self.server.serve_forever, name="shared-fastembed-socket", daemon=True
        )

    @property
    def model_name(self) -> str:
        return self.embedder.model_name

    @property
    def model_version(self) -> str:
        return self.embedder.model_version

    def start(self) -> SharedFastEmbedderServer:
        self.thread.start()
        return self

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.socket_path.unlink(missing_ok=True)

    def metadata(self) -> dict:
        return {
            "server_pid": os.getpid(),
            "model_name": self.model_name,
            "model_version": self.model_version,
        }


class SharedFastEmbedderClient:
    """TextEmbedder-compatible proxy; all vector operations run in the owner process."""

    def __init__(self, socket_path: str | Path):
        self.socket_path = str(socket_path)
        metadata = self._request("metadata")
        self._model_name = metadata["model_name"]
        self._model_version = metadata["model_version"]
        self.server_pid = metadata["server_pid"]
        self.calls = {"embed_documents": 0, "embed_queries": 0}

    def _request(self, operation: str, texts: Sequence[str] = ()) -> dict:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.connect(self.socket_path)
            _send(client, {"operation": operation, "texts": list(texts), "worker_pid": os.getpid()})
            response = _receive(client)
        if not response.get("ok"):
            raise RuntimeError(response.get("error", "shared_embedder_failed"))
        return response

    @property
    def model_name(self) -> str:
        return self._model_name

    @property
    def model_version(self) -> str:
        return self._model_version

    def embed_documents(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        self.calls["embed_documents"] += 1
        return self._request("embed_documents", texts)["vectors"]

    def embed_queries(self, texts: Sequence[str]) -> Sequence[Sequence[float]]:
        self.calls["embed_queries"] += 1
        return self._request("embed_queries", texts)["vectors"]

    def evidence(self) -> dict:
        return {
            "transport": "private_unix_socket",
            "worker_pid": os.getpid(),
            "server_pid": self.server_pid,
            "model_name": self.model_name,
            "model_version": self.model_version,
            "client_calls": dict(self.calls),
        }
