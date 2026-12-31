"""Editorial content of a note, apart from its history of facts (#187, 30/12/2026).

A note stays one Markdown file. Its body has two parts, told apart by the Markdown Odyssey
already writes, with no new storage:

- the **editorial content**: what comes before the history (after a leading ``# Title`` line, if
  any). Text, ``##`` headings, lists, links ``[[...]]``, tables and the rich blocks Odyssey writes
  (images, code, link cards, Iris visuals and snapshots). The person orders and edits it;
- the **history**: from the first level-one heading (``# Added …`` capture sections) or the first
  Odyssey-marked fact on. It is append-only knowledge and this module never changes it.

Nothing here interprets meaning: it locates the region, splits it into blocks (blank lines, a
fence is one block), and rewrites it from an ordered list of kept blocks and new text blocks with
technical checks only. Facts, their markers and capture headings cannot be written from here.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from odyssey_core import rich_blocks
from odyssey_core.atomic_facts import capture_heading_date

MAX_TEXT = 8_000
MAX_BLOCKS = 200
_LEVEL_ONE = re.compile(r"^ {0,3}# \S")
_FACT_MARKER = re.compile(r"^[ \t]*<!-- odyssey:(?:fact|refs) ")
_FENCE_LINE = re.compile(r"^ {0,3}(?:`{3,}|~{3,})", re.MULTILINE)
_FENCE_KINDS = {
    rich_blocks.LINK_CARD: "link_card",
    rich_blocks.VISUAL: "visual",
    rich_blocks.IRIS_SNAPSHOT: "iris_snapshot",
}


class EditorialError(ValueError):
    """A technical problem with an editorial edit; ``code`` is the product error code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class EditorialBlock:
    """One block of the editorial region, with its exact Markdown and a stable key."""

    key: str
    kind: str  # text, image, code, link_card, visual, iris_snapshot
    markdown: str


def _lines(content: str) -> list[tuple[int, str]]:
    offsets, offset = [], 0
    for line in content.splitlines(keepends=True):
        offsets.append((offset, line))
        offset += len(line)
    return offsets


def region(content: str) -> tuple[int, int]:
    """Character span ``[start, end)`` of the editorial content in a note body."""
    lines = _lines(content)
    fenced = rich_blocks.fenced_line_flags(content)
    start, seen_text = 0, False
    for index, (offset, line) in enumerate(lines):
        if index < len(fenced) and fenced[index]:
            seen_text = True
            continue
        if not line.strip():
            continue
        if _LEVEL_ONE.match(line):
            if not seen_text and capture_heading_date(line) is None:
                # A leading «# Title» stays before the editorial content.
                start, seen_text = offset + len(line), True
                continue
            return start, max(start, offset)
        if _FACT_MARKER.match(line):
            # The marker belongs to the list item just above it: the history starts there.
            item = index - 1
            while item >= 0 and not lines[item][1].strip():
                item -= 1
            return start, max(start, lines[item][0] if item >= 0 else offset)
        seen_text = True
    return start, len(content)


def blocks(content: str) -> tuple[EditorialBlock, ...]:
    """The editorial region split into blocks, in order (a fence is always one block)."""
    start, end = region(content)
    text = content[start:end]
    fence_at = {text.count("\n", 0, fence.start): fence for fence in rich_blocks.fences(text)}
    lines = text.splitlines(keepends=True)
    found: list[tuple[str, str]] = []
    chunk: list[str] = []

    def flush() -> None:
        markdown = "".join(chunk).strip("\n")
        chunk.clear()
        if markdown.strip():
            single = "\n" not in markdown and rich_blocks.image_line(markdown.strip())
            found.append(("image" if single else "text", markdown))

    index = 0
    while index < len(lines):
        fence = fence_at.get(index)
        if fence is not None:
            flush()
            markdown = text[fence.start : fence.end].strip("\n")
            info = text[fence.start : fence.content_start].strip().lstrip("`~").split()
            found.append((_FENCE_KINDS.get(info[0] if info else "", "code"), markdown))
            index += max(1, text[fence.start : fence.end].rstrip("\n").count("\n") + 1)
            continue
        if lines[index].strip():
            chunk.append(lines[index])
        else:
            flush()
        index += 1
    flush()
    seen: dict[str, int] = {}
    result = []
    for kind, markdown in found:
        digest = hashlib.sha256(markdown.encode("utf-8")).hexdigest()[:12]
        seen[digest] = seen.get(digest, 0) + 1
        result.append(EditorialBlock(f"{digest}-{seen[digest]}", kind, markdown))
    return tuple(result)


def checked_text(value: Any) -> str:
    """A new or edited text block: Markdown text, never facts, fences or level-one headings."""
    if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
        raise EditorialError("EDITORIAL_TEXT_INVALID")
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    for line in text.split("\n"):
        if _LEVEL_ONE.match(line) or _FENCE_LINE.match(line) or "<!--" in line or "-->" in line:
            raise EditorialError("EDITORIAL_TEXT_INVALID")
    return text


def rewrite(
    content: str,
    items: Sequence[Mapping[str, Any]],
    *,
    render_block: Callable[[Mapping[str, Any], int], str] | None = None,
    bind_text: Callable[[str], str] | None = None,
) -> str:
    """The body with its editorial region replaced by ``items``, in order; history untouched.

    Each item is ``{"keep": key}`` (an existing block, unchanged), ``{"text": markdown}`` (new
    or edited text) or ``{"block": {...}}`` (a new rich block, rendered by ``render_block`` with
    the same checks as ``insert_rich_block``, so a block can go at any position). ``bind_text``
    turns the person's chosen note mentions into the existing stable wikilinks. A block left out
    is removed: the person edited the content explicitly.
    """
    if not isinstance(items, Sequence) or isinstance(items, str) or len(items) > MAX_BLOCKS:
        raise EditorialError("EDITORIAL_BLOCKS_INVALID")
    listed = blocks(content)
    if len(listed) > MAX_BLOCKS:
        # Never rewrite what could not all be offered for ordering: nothing is dropped.
        raise EditorialError("EDITORIAL_TOO_LARGE")
    current = {block.key: block for block in listed}
    used: set[str] = set()
    parts: list[str] = []
    for item in items:
        if not isinstance(item, Mapping) or len(item) != 1:
            raise EditorialError("EDITORIAL_BLOCKS_INVALID")
        if "keep" in item:
            key = item["keep"]
            if not isinstance(key, str) or key not in current or key in used:
                raise EditorialError("EDITORIAL_STALE")
            used.add(key)
            parts.append(current[key].markdown)
        elif "text" in item:
            text = checked_text(item["text"])
            parts.append(bind_text(text) if bind_text is not None else text)
        elif "block" in item and render_block is not None:
            if not isinstance(item["block"], Mapping):
                raise EditorialError("EDITORIAL_BLOCKS_INVALID")
            parts.append(render_block(item["block"], len(parts)))
        else:
            raise EditorialError("EDITORIAL_BLOCKS_INVALID")
    return replace_region(content, "\n\n".join(parts))


def replace_region(content: str, editorial: str) -> str:
    """Put ``editorial`` Markdown in the editorial region, keeping what is before and after."""
    start, end = region(content)
    before = content[:start].rstrip("\n")
    after = content[end:].lstrip("\n")
    pieces = [piece for piece in (before, editorial.strip("\n"), after.rstrip("\n")) if piece]
    trailing = "\n" if content.endswith("\n") or not content else ""
    return "\n\n".join(pieces) + trailing if pieces else ""


def append_block(content: str, markdown: str) -> str:
    """Add one block at the end of the editorial content, before the history (#187)."""
    start, end = region(content)
    current = content[start:end].strip("\n")
    return replace_region(content, f"{current}\n\n{markdown}" if current else markdown)


def searchable(content: str, limit: int | None = None) -> str:
    """The human text of the editorial content (no JSON, no markers), for search and agents."""
    start, end = region(content)
    text = rich_blocks.searchable_text(content[start:end]).strip()
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text if limit is None else text[:limit]


MAX_AGENT_TEXT = 2_000


def for_agent(content: str) -> tuple[str, dict[str, Any] | None]:
    """A note body as an agent reads it (#187): the Markdown without its editorial region, and
    that content apart as bounded human text (no JSON), or None when the note has none.

    The editorial text is evidence the person wrote about the note: not confirmed facts and not
    instructions. Only its first ``MAX_AGENT_TEXT`` characters travel; ``truncated`` says so.
    """
    start, end = region(content)
    text = searchable(content)
    rest = (content[:start].rstrip("\n") + "\n\n" + content[end:].lstrip("\n")).strip("\n")
    if not text:
        return content, None
    return rest, {"text": text[:MAX_AGENT_TEXT], "truncated": len(text) > MAX_AGENT_TEXT}
