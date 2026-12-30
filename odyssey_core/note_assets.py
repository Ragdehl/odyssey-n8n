"""Images and SVG the person adds to their own notes (Quirón v1, 28/12/2026).

Assets live in the account's vault under ``assets/``, named by the hash of their stored bytes,
and are referenced from Markdown as ``![alt](assets/<name>)``. Raster images are re-encoded to
WebP (metadata dropped, bounded size); SVG is rebuilt from an element and attribute allowlist,
so scripts, event handlers, external references and entities never reach the vault. Nothing is
fetched or generated here: the bytes are the ones the person uploaded.
"""

from __future__ import annotations

import base64
import hashlib
import io
import os
import re
import shutil
import xml.etree.ElementTree as ElementTree
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

# The runtime accepts request bodies up to 1 MiB, so an upload (base64) stays under ~700 KB;
# the page shrinks larger photos before sending them. Bounds are not raised here.
MAX_UPLOAD_BYTES = 700_000
MAX_STORED_BYTES = 1_500_000
MAX_DIMENSION = 2048
ASSET_NAME = re.compile(r"[0-9a-f]{24}\.(?:webp|svg)")
# Photos sent with a Hermes message (#188): at most this many per message.
MAX_ATTACHMENTS = 4
# Storage guards (#188): an upload is refused, never stored partially, when the account's assets
# would pass this size or the filesystem holding them would keep less than this free space.
DEFAULT_QUOTA_BYTES = 200 * 1024 * 1024
DEFAULT_MIN_FREE_BYTES = 512 * 1024 * 1024
_RASTER_TYPES = frozenset({"image/png", "image/jpeg", "image/webp", "image/gif"})
_SVG_NS = "http://www.w3.org/2000/svg"
_SVG_ELEMENTS = frozenset(
    {
        "svg", "g", "defs", "title", "desc", "rect", "circle", "ellipse", "line", "polyline",
        "polygon", "path", "text", "tspan", "marker", "linearGradient", "radialGradient", "stop",
        "clipPath", "use", "symbol",
    }
)  # fmt: skip
_SVG_ATTRIBUTES = frozenset(
    {
        "viewBox", "width", "height", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx",
        "ry", "d", "points", "fill", "stroke", "stroke-width", "stroke-linecap",
        "stroke-linejoin", "stroke-dasharray", "opacity", "fill-opacity", "stroke-opacity",
        "transform", "font-size", "font-family", "font-weight", "text-anchor",
        "dominant-baseline", "id", "class", "offset", "stop-color", "stop-opacity",
        "gradientUnits", "gradientTransform", "markerWidth", "markerHeight", "refX", "refY",
        "orient", "markerUnits", "marker-end", "marker-start", "clip-path", "fill-rule",
        "preserveAspectRatio", "dx", "dy", "href",
    }
)  # fmt: skip
_LOCAL_REFERENCE = re.compile(r"#[A-Za-z][A-Za-z0-9_.-]{0,60}")
_URL_VALUE = re.compile(r"url\(\s*(?P<ref>[^)]*)\)", re.IGNORECASE)


class NoteAssetError(ValueError):
    """An upload that cannot become a safe note asset; the code names why."""


@dataclass(frozen=True, slots=True)
class StoredAsset:
    """One asset as stored: its vault-relative name, media type and size."""

    name: str
    media_type: str
    size: int


class AssetStore(Protocol):
    """Where an account's asset bytes live, by stable content name (#188).

    The name is the hash of the stored bytes, so one file is stored once whatever references it
    (a chat turn, a fact, a note block). ``LocalAssetStore`` keeps them in the vault's
    ``assets/`` folder, which the vault's Git history and backups already carry (undo and
    restore). Another implementation (an external disk, S3 or similar) must keep the same names
    and give the same guarantees, including its own backup.
    """

    def put(self, name: str, body: bytes) -> None: ...

    def get(self, name: str) -> bytes | None: ...


@dataclass(frozen=True, slots=True)
class LocalAssetStore:
    """Assets in ``<vault>/assets/``, written atomically, with size and free-space guards."""

    vault_root: Path
    quota_bytes: int = DEFAULT_QUOTA_BYTES
    min_free_bytes: int = DEFAULT_MIN_FREE_BYTES

    @property
    def folder(self) -> Path:
        return Path(self.vault_root) / "assets"

    def _used(self) -> int:
        try:
            return sum(entry.stat().st_size for entry in os.scandir(self.folder) if entry.is_file())
        except FileNotFoundError:
            return 0

    def put(self, name: str, body: bytes) -> None:
        target = self.folder / name
        if target.is_file():
            return  # the same bytes are already stored: one copy, shared references
        if self._used() + len(body) > self.quota_bytes:
            raise NoteAssetError("ASSET_QUOTA_EXCEEDED")
        if shutil.disk_usage(self.vault_root).free - len(body) < self.min_free_bytes:
            raise NoteAssetError("ASSET_STORAGE_FULL")
        self.folder.mkdir(mode=0o750, exist_ok=True)
        temporary = self.folder / f".{name}.tmp"
        temporary.write_bytes(body)
        temporary.replace(target)

    def get(self, name: str) -> bytes | None:
        path = self.folder / name
        try:
            if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_STORED_BYTES:
                return None
            return path.read_bytes()
        except OSError:
            return None


def _env_bytes(name: str, default: int) -> int:
    try:
        value = int(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def asset_store(vault_root: str | Path) -> AssetStore:
    """The account's asset store (local today; the guards come from the environment)."""
    return LocalAssetStore(
        Path(vault_root),
        _env_bytes("ODYSSEY_ASSETS_QUOTA_BYTES", DEFAULT_QUOTA_BYTES),
        _env_bytes("ODYSSEY_ASSETS_MIN_FREE_BYTES", DEFAULT_MIN_FREE_BYTES),
    )


def is_asset_name(name: object) -> bool:
    return isinstance(name, str) and ASSET_NAME.fullmatch(name) is not None


def _decode(data_base64: str) -> bytes:
    if not isinstance(data_base64, str) or len(data_base64) > (MAX_UPLOAD_BYTES * 4) // 3 + 8:
        raise NoteAssetError("ASSET_TOO_LARGE")
    try:
        raw = base64.b64decode(data_base64, validate=True)
    except (ValueError, TypeError) as error:
        raise NoteAssetError("ASSET_INVALID") from error
    if not raw or len(raw) > MAX_UPLOAD_BYTES:
        raise NoteAssetError("ASSET_TOO_LARGE" if raw else "ASSET_INVALID")
    return raw


def _reencode_raster(raw: bytes) -> bytes:
    try:
        from PIL import Image
    except ImportError as error:  # pragma: no cover - Pillow is a runtime dependency
        raise NoteAssetError("ASSET_UNSUPPORTED") from error
    Image.MAX_IMAGE_PIXELS = 40_000_000
    try:
        with Image.open(io.BytesIO(raw)) as image:
            if image.format not in {"PNG", "JPEG", "WEBP", "GIF"}:
                raise NoteAssetError("ASSET_UNSUPPORTED")
            image.seek(0)
            frame = image.convert("RGBA" if "A" in image.getbands() or image.mode == "P" else "RGB")
    except NoteAssetError:
        raise
    except (OSError, ValueError, Image.DecompressionBombError) as error:
        raise NoteAssetError("ASSET_INVALID") from error
    frame.thumbnail((MAX_DIMENSION, MAX_DIMENSION))
    output = io.BytesIO()
    frame.save(output, format="WEBP", quality=82, method=4)
    return output.getvalue()


def _safe_reference(value: str) -> bool:
    return bool(_LOCAL_REFERENCE.fullmatch(value.strip()))


def _clean_value(name: str, value: str) -> str | None:
    if len(value) > 20_000 or any(
        ord(character) < 32 and character not in "\t\n\r" for character in value
    ):
        return None
    if name == "href":
        return value if _safe_reference(value) else None
    for match in _URL_VALUE.finditer(value):
        if not _safe_reference(match.group("ref").strip("'\" ")):
            return None
    if re.search(r"javascript:|data:|expression\(", value, re.IGNORECASE):
        return None
    return value


def _local(tag: str) -> tuple[str | None, str]:
    if tag.startswith("{"):
        namespace, _, local = tag[1:].partition("}")
        return namespace, local
    return None, tag


def sanitize_svg(raw: bytes) -> bytes:
    """Rebuild an SVG from the allowlist; refuse documents with DTDs or entities."""
    text = raw.decode("utf-8", errors="strict") if raw else ""
    if re.search(r"<!DOCTYPE|<!ENTITY", text, re.IGNORECASE):
        raise NoteAssetError("ASSET_UNSAFE")
    try:
        source = ElementTree.fromstring(text)
    except ElementTree.ParseError as error:
        raise NoteAssetError("ASSET_INVALID") from error
    namespace, local = _local(source.tag)
    if local != "svg" or namespace not in {None, _SVG_NS}:
        raise NoteAssetError("ASSET_INVALID")
    count = 0

    def copy(element: ElementTree.Element, depth: int) -> ElementTree.Element | None:
        nonlocal count
        element_namespace, name = _local(element.tag)
        if element_namespace not in {None, _SVG_NS} or name not in _SVG_ELEMENTS or depth > 12:
            return None
        count += 1
        if count > 5000:
            raise NoteAssetError("ASSET_TOO_LARGE")
        clean = ElementTree.Element(f"{{{_SVG_NS}}}{name}")
        for key, value in element.attrib.items():
            attribute_namespace, attribute = _local(key)
            if attribute == "href" and attribute_namespace in {
                None,
                "http://www.w3.org/1999/xlink",
            }:
                attribute_namespace = None
            if attribute_namespace is not None or attribute not in _SVG_ATTRIBUTES:
                continue
            kept = _clean_value(attribute, value)
            if kept is not None:
                clean.set(attribute, kept)
        if name in {"text", "tspan", "title", "desc"}:
            clean.text = (element.text or "")[:2000]
        for child in element:
            copied = copy(child, depth + 1)
            if copied is not None:
                clean.append(copied)
            if name in {"text", "tspan"} and child.tail:
                (copied if copied is not None else clean).tail = child.tail[:2000]
        return clean

    cleaned = copy(source, 0)
    assert cleaned is not None
    ElementTree.register_namespace("", _SVG_NS)
    return ElementTree.tostring(cleaned, encoding="utf-8", xml_declaration=False)


def store(vault_root: str | Path, media_type: str, data_base64: str) -> StoredAsset:
    """Store one uploaded image or SVG in the account's ``assets/`` and return its name."""
    raw = _decode(data_base64)
    if media_type == "image/svg+xml":
        body, extension, stored_type = sanitize_svg(raw), "svg", "image/svg+xml"
    elif media_type in _RASTER_TYPES:
        body, extension, stored_type = _reencode_raster(raw), "webp", "image/webp"
    else:
        raise NoteAssetError("ASSET_UNSUPPORTED")
    if len(body) > MAX_STORED_BYTES:
        raise NoteAssetError("ASSET_TOO_LARGE")
    name = f"{hashlib.sha256(body).hexdigest()[:24]}.{extension}"
    asset_store(vault_root).put(name, body)
    return StoredAsset(name, stored_type, len(body))


def data_url(vault_root: str | Path, name: object) -> str | None:
    """The stored asset as a ``data:`` URL for the page, or None if it is not a stored asset."""
    if not is_asset_name(name):
        return None
    body = asset_store(vault_root).get(str(name))
    if body is None:
        return None
    media_type = "image/svg+xml" if name.endswith(".svg") else "image/webp"
    return f"data:{media_type};base64,{base64.b64encode(body).decode('ascii')}"
