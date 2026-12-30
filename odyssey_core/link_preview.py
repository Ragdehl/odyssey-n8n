"""Optional preview for a link the person pasted into a card (Quirón v1, 28/12/2026).

Off unless ``ODYSSEY_LINK_PREVIEWS=1``. Only YouTube is previewed, and only from YouTube's own
fixed hosts (the public oEmbed endpoint for the title and ``i.ytimg.com`` for the thumbnail),
so no address taken from the person's text is ever fetched: there is no request to arbitrary
or private hosts. The thumbnail is re-encoded into the account's assets like any upload. Other
links get no preview; the person writes the card's title and summary. Nothing here searches,
recommends or summarises content.
"""

from __future__ import annotations

import base64
import json
import os
import re
import urllib.parse
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

from odyssey_core import note_assets

_YOUTUBE_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_MAX_FETCH = 600_000
Fetch = Callable[[str], bytes]


def enabled() -> bool:
    """Whether this deployment turned link previews on (off by default)."""
    return os.environ.get("ODYSSEY_LINK_PREVIEWS", "").strip() == "1"


def youtube_id(url: object) -> str | None:
    """The video id of a YouTube watch, short or shorts link; None for anything else."""
    if not isinstance(url, str) or len(url) > 2000:
        return None
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme not in {"https", "http"}:
        return None
    host = (parsed.hostname or "").lower()
    candidate = None
    if host in {"youtu.be"}:
        candidate = parsed.path.strip("/").split("/")[0]
    elif host in {"youtube.com", "www.youtube.com", "m.youtube.com"}:
        if parsed.path == "/watch":
            candidate = (urllib.parse.parse_qs(parsed.query).get("v") or [""])[0]
        elif parsed.path.startswith(("/shorts/", "/embed/", "/live/")):
            candidate = parsed.path.split("/")[2] if parsed.path.count("/") >= 2 else None
    return candidate if candidate and _YOUTUBE_ID.fullmatch(candidate) else None


class _SameHost(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # noqa: ANN001
        if urllib.parse.urlsplit(newurl).hostname != urllib.parse.urlsplit(req.full_url).hostname:
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def https_fetch(url: str) -> bytes:
    """Fetch one fixed-host https URL with a short timeout and a size bound."""
    if urllib.parse.urlsplit(url).hostname not in {"www.youtube.com", "i.ytimg.com"}:
        raise ValueError("host is not allowed")
    opener = urllib.request.build_opener(_SameHost)
    request = urllib.request.Request(url, headers={"User-Agent": "odyssey-link-preview"})
    with opener.open(request, timeout=5) as response:  # noqa: S310 - fixed https hosts only
        body = response.read(_MAX_FETCH + 1)
    if len(body) > _MAX_FETCH:
        raise ValueError("response is too large")
    return body


def preview(url: str, vault_root: str | Path, fetch: Fetch = https_fetch) -> dict[str, Any]:
    """Title and stored thumbnail for a YouTube link, or ``{"available": False}``."""
    video = youtube_id(url)
    if video is None:
        return {"available": False, "reason": "unsupported"}
    result: dict[str, Any] = {"available": True, "source": "YouTube", "kind": "video"}
    canonical = f"https://www.youtube.com/watch?v={video}"
    try:
        meta = json.loads(
            fetch(
                "https://www.youtube.com/oembed?"
                + urllib.parse.urlencode({"url": canonical, "format": "json"})
            )
        )
        if isinstance(meta, dict) and isinstance(meta.get("title"), str):
            result["title"] = meta["title"].strip()[:300]
    except (OSError, ValueError):
        pass
    try:
        image = fetch(f"https://i.ytimg.com/vi/{video}/hqdefault.jpg")
        stored = note_assets.store(
            vault_root, "image/jpeg", base64.b64encode(image).decode("ascii")
        )
        result["thumbnail"] = f"assets/{stored.name}"
        result["thumbnail_src"] = note_assets.data_url(vault_root, stored.name)
    except (OSError, ValueError):
        pass
    if "title" not in result and "thumbnail" not in result:
        return {"available": False, "reason": "unreachable"}
    return result
