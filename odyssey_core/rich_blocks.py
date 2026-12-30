"""Rich content inside a note body, in standard Markdown (Quirón v1, 28/12/2026).

A note stays plain Markdown that Obsidian reads: fenced code (```` ``` ```` or ``~~~``), GFM tables,
standalone images ``![alt](assets/<name>)`` and three fenced blocks whose body is JSON written by
Core: ``odyssey-link`` (a link card), ``odyssey-visual`` (an Iris declarative visual) and
``odyssey-iris`` (a saved Iris chart snapshot). Nothing here interprets meaning: it finds the
blocks, keeps text inside fences out of link extraction (so ``[[X]]`` in code is not a backlink),
and gives search the human fields of a block instead of its JSON.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

_FENCE_OPEN = re.compile(r"^ {0,3}(?P<fence>`{3,}|~{3,})(?P<info>[^\n]*)$")
_IMAGE_LINE = re.compile(r"^!\[(?P<alt>[^\]\n]{0,300})\]\((?P<src>assets/[A-Za-z0-9._-]{1,120})\)$")
_IMAGE_INLINE = re.compile(r"!\[([^\]\n]{0,300})\]\((?:assets/[A-Za-z0-9._-]{1,120})\)")
_TABLE_DELIMITER = re.compile(r"^\|?\s*:?-{1,}:?\s*(\|\s*:?-{1,}:?\s*)*\|?$")

LINK_CARD = "odyssey-link"
VISUAL = "odyssey-visual"
IRIS_SNAPSHOT = "odyssey-iris"
JSON_BLOCKS = frozenset({LINK_CARD, VISUAL, IRIS_SNAPSHOT})
MAX_TABLE_ROWS = 200
MAX_TABLE_COLUMNS = 20
MAX_CELL = 500
MAX_CODE = 20_000


@dataclass(frozen=True, slots=True)
class Fence:
    """One fenced block: character offsets of the whole block and of its content."""

    start: int
    end: int
    content_start: int
    content_end: int
    language: str
    content: str


def fences(markdown: str) -> tuple[Fence, ...]:
    """Fenced blocks by CommonMark's line rules; an unclosed fence runs to the end."""
    found: list[Fence] = []
    offset = 0
    lines = markdown.splitlines(keepends=True)
    index = 0
    while index < len(lines):
        line = lines[index]
        match = _FENCE_OPEN.match(line.rstrip("\r\n"))
        info = match.group("info").strip() if match else ""
        if match is None or (match.group("fence")[0] == "`" and "`" in info):
            offset += len(line)
            index += 1
            continue
        fence = match.group("fence")
        start = offset
        offset += len(line)
        content_start = offset
        index += 1
        content_end = len(markdown)
        end = len(markdown)
        while index < len(lines):
            candidate = lines[index].rstrip("\r\n").strip()
            if (
                len(candidate) >= len(fence)
                and set(candidate) == {fence[0]}
                and len(lines[index]) - len(lines[index].lstrip(" ")) <= 3
            ):
                content_end = offset
                offset += len(lines[index])
                end = offset
                index += 1
                break
            offset += len(lines[index])
            index += 1
        language = info.split()[0].lower() if info else ""
        found.append(
            Fence(
                start,
                end,
                content_start,
                content_end,
                language,
                markdown[content_start:content_end],
            )
        )
    return tuple(found)


def mask_fences(markdown: str) -> str:
    """The same text with every fenced character except line breaks blanked (offsets kept)."""
    spans = fences(markdown)
    if not spans:
        return markdown
    chars = list(markdown)
    for fence in spans:
        for position in range(fence.start, fence.end):
            if chars[position] not in "\r\n":
                chars[position] = " "
    return "".join(chars)


def fenced_line_flags(markdown: str) -> list[bool]:
    """For each line of ``markdown.splitlines()``, whether it belongs to a fenced block."""
    spans = fences(markdown)
    flags: list[bool] = []
    offset = 0
    for line in markdown.splitlines(keepends=True):
        flags.append(any(fence.start <= offset < fence.end for fence in spans))
        offset += len(line)
    return flags


def json_block(fence: Fence) -> dict[str, Any] | None:
    """The JSON object of an ``odyssey-*`` block, or None when it is not one."""
    if fence.language not in JSON_BLOCKS:
        return None
    try:
        value = json.loads(fence.content)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _text(value: Any, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def searchable_fence_text(fence: Fence) -> str:
    """What search and context read of a block: human fields of cards and visuals, code as is."""
    value = json_block(fence)
    if fence.language in JSON_BLOCKS:
        if value is None:
            return ""
        if fence.language == LINK_CARD:
            tags = value.get("tags") if isinstance(value.get("tags"), list) else []
            parts = [value.get("title"), value.get("source"), value.get("summary"), *tags]
        elif fence.language == VISUAL:
            parts = [value.get("title"), value.get("description")]
        else:
            parts = [value.get("title")]
        return " · ".join(_text(part, 600) for part in parts if _text(part, 600))
    return fence.content[:MAX_CODE]


def searchable_text(markdown: str) -> str:
    """Body text for search: blocks reduced to their human text and images to their alt text."""
    spans = fences(markdown)
    pieces: list[str] = []
    offset = 0
    for fence in spans:
        pieces.append(markdown[offset : fence.start])
        text = searchable_fence_text(fence)
        if text:
            pieces.append(text + "\n")
        offset = fence.end
    pieces.append(markdown[offset:])
    return _IMAGE_INLINE.sub(lambda match: match.group(1), "".join(pieces))


def image_line(line: str) -> dict[str, str] | None:
    """A standalone image line with a vault asset, as ``{alt, asset}``."""
    match = _IMAGE_LINE.match(line.strip())
    if match is None:
        return None
    return {"alt": match.group("alt").strip(), "asset": match.group("src")[len("assets/") :]}


def _cells(line: str) -> list[str]:
    stripped = line.strip()
    if stripped.startswith("|"):
        stripped = stripped[1:]
    if stripped.endswith("|") and not stripped.endswith("\\|"):
        stripped = stripped[:-1]
    cells: list[str] = []
    current: list[str] = []
    escaped = False
    for char in stripped:
        if escaped:
            current.append(char)
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "|":
            cells.append("".join(current).strip()[:MAX_CELL])
            current = []
        else:
            current.append(char)
    cells.append("".join(current).strip()[:MAX_CELL])
    return cells[:MAX_TABLE_COLUMNS]


def table_at(lines: list[str], index: int) -> tuple[dict[str, Any], int] | None:
    """A GFM table starting at ``lines[index]``: ``({header, rows}, lines used)``."""
    if index + 1 >= len(lines) or "|" not in lines[index]:
        return None
    if not _TABLE_DELIMITER.match(lines[index + 1].strip()) or "-" not in lines[index + 1]:
        return None
    header = _cells(lines[index])
    if len(_cells(lines[index + 1])) != len(header):
        return None
    rows: list[list[str]] = []
    used = 2
    while index + used < len(lines) and "|" in lines[index + used] and lines[index + used].strip():
        if len(rows) < MAX_TABLE_ROWS:
            row = _cells(lines[index + used])
            rows.append((row + [""] * len(header))[: len(header)])
        used += 1
    return {"header": header, "rows": rows}, used


def iter_body_lines(markdown: str) -> Iterator[tuple[int, str, Fence | None]]:
    """Each line with its index, and the fence that opens on that line (inner lines skipped)."""
    spans = {fence.start: fence for fence in fences(markdown)}
    offset = 0
    skip_until = -1
    for index, line in enumerate(markdown.splitlines(keepends=True)):
        if offset < skip_until:
            offset += len(line)
            continue
        fence = spans.get(offset)
        if fence is not None:
            skip_until = fence.end
        yield index, line, fence
        offset += len(line)
