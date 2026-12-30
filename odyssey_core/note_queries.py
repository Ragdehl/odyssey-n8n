"""Read-only, Markdown-grounded query projections for the Notes product surface."""

from __future__ import annotations

import base64
import dataclasses
import hashlib
import json
import math
import re
import sqlite3
import subprocess
import unicodedata
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from odyssey_core import property_progress, rich_blocks
from odyssey_core.atomic_facts import (
    AtomicFact,
    AtomicFactError,
    capture_heading_date,
    capture_heading_for_fact,
    parse_atomic_facts,
)
from odyssey_core.context import (
    _INDEX_MARKERS as CONTEXT_INDEX_MARKERS,
)
from odyssey_core.context import (
    _WIKILINK_PATTERN,
    ContextFilter,
    ContextIndex,
    ContextIndexError,
    _filter_definitions,
    _metadata_matches_filters,
    _normalize_filters,
)
from odyssey_core.filtering import supported_filter_operators
from odyssey_core.notes import Note, NoteFormatError, NoteValidationError, parse_note, validate_note
from odyssey_core.schema_types import (
    LISTED_MANAGED_APPS,
    is_application_managed_type,
    listed_type_definitions,
)
from odyssey_core.semantic import TextEmbedder
from odyssey_core.storage import NoteUnavailableError, VaultRepository

_RANKING_VERSION = "ui2-feed-v1"
_PAGE_SIZE = 20
_MAX_PAGE_SIZE = 40
_CONTEXT_LIMIT = 320
_BACKLINK_OCCURRENCE_LIMIT = 6


class NotesQueryError(ValueError):
    """Indicate invalid Notes input or unavailable canonical knowledge."""


class StaleCursorError(NotesQueryError):
    """Indicate that a cursor cannot safely span the current index generation."""

    code = "STALE_CURSOR"


def completion_of(type_definition: Mapping[str, Any]) -> dict[str, Any]:
    """How a note of this type is marked done and reopened, read from the schema only.

    The status property is the one with ``calendar_role: status`` and declared open values; the
    done value is its single enum value that is neither open nor hidden (cancelled stays a
    separate choice). ``completed_at`` is filled when the type declares that date-time property.
    A type without that shape has no completion control; nothing is assumed per type.
    """
    properties = {prop["id"]: prop for prop in type_definition.get("properties", ())}
    for prop in properties.values():
        open_values = prop.get("calendar_open_values")
        if prop.get("calendar_role") != "status" or not open_values:
            continue
        enum = list(prop.get("constraints", {}).get("enum", ()))
        hidden = set(prop.get("calendar_hidden_values", ()))
        done = [value for value in enum if value not in open_values and value not in hidden]
        if len(done) != 1 or open_values[0] not in enum:
            return {}
        stamp = properties.get("completed_at")
        stamped = (
            stamp is not None
            and stamp.get("required") is not True
            and stamp.get("constraints", {}).get("format") == "date-time"
        )
        return {
            "completion": {
                "status": prop["id"],
                "done": done[0],
                "reopen": open_values[0],
                "open": list(open_values),
                "completed_at": "completed_at" if stamped else None,
            }
        }
    return {}


@dataclass(frozen=True, slots=True)
class NoteCapabilities:
    """Expose canonical note/filter capabilities without duplicating schema semantics."""

    types: tuple[Mapping[str, Any], ...]
    fields: tuple[Mapping[str, Any], ...]


@dataclass(frozen=True, slots=True)
class NoteSummary:
    """Contain a small, currently grounded note representation for result lists."""

    id: str
    name: str
    type: str
    tags: tuple[str, ...]
    created_at: str
    updated_at: str
    properties: Mapping[str, Any]
    # Declared progress properties computed on read (constraints.progress); never stored.
    progress: Mapping[str, Any] = dataclasses.field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class NotePage:
    """Contain one bounded deterministic Notes result page."""

    mode: str
    sort: str
    ranking_version: str
    as_of: str
    applied_filters: tuple[ContextFilter, ...]
    items: tuple[NoteSummary, ...]
    total: int
    next_cursor: str | None
    unavailable_ids: tuple[str, ...] = ()
    snapshot_offset: int | None = None


@dataclass(frozen=True, slots=True)
class NoteLink:
    """Describe one Core-resolved explicit link in a currently grounded note."""

    target_id: str
    target_name: str
    target_type: str
    label: str
    occurrences: int


@dataclass(frozen=True, slots=True)
class NoteBodySegment:
    """Represent safe visible inline content, with an optional Core-resolved note target."""

    text: str
    target_id: str | None = None
    target_type: str | None = None
    source_text: str | None = None


@dataclass(frozen=True, slots=True)
class NoteBodyBlock:
    """Represent one bounded presentation block from canonical Markdown body content."""

    kind: str
    segments: tuple[NoteBodySegment, ...]
    fact_locator: str | None = None
    deletable: bool = False
    structural_title: bool = False
    reference_chips: tuple[Mapping[str, Any], ...] = ()
    # Rich blocks (code, table, image, link_card, visual, iris_snapshot): their own data.
    data: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class NoteDetail:
    """Contain one read-only validated note and its resolved literal links."""

    note: NoteSummary
    body: str
    body_blocks: tuple[NoteBodyBlock, ...]
    links: tuple[NoteLink, ...]
    revision: int = 1
    source_hash: str = "0" * 64
    atomic_facts: tuple[tuple[str, str], ...] = ()
    editable_properties: tuple[Mapping[str, Any], ...] = ()
    # Done over done-or-open direct hierarchy children (the «Contains» counter), from Core.
    contains_progress: Mapping[str, Any] | None = None


@dataclass(frozen=True, slots=True)
class Backlink:
    """Describe bounded current occurrence evidence from one explicit source note."""

    source: NoteSummary
    occurrences: int
    snippets: tuple[BacklinkOccurrence, ...]
    snippets_truncated: bool
    source_path: str = ""
    source_body: str = ""
    source_revision: int | None = None
    source_hash: str | None = None
    property_links: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class BacklinkOccurrence:
    """Keep one current body block that explicitly links to the requested target."""

    heading: tuple[NoteBodySegment, ...] | None
    block: NoteBodyBlock
    recorded_date: str | None = None


@dataclass(frozen=True, slots=True)
class BacklinkPage:
    """Contain bounded current explicit backlinks for one stable note ID."""

    target_id: str
    items: tuple[Backlink, ...]
    total: int
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class HierarchyNode:
    """One note reached through declared hierarchy properties, at its shortest depth."""

    note: NoteSummary
    depth: int
    field: str
    via: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class HierarchyPage:
    """Derived ancestors or descendants of one note; nothing here is stored."""

    note_id: str
    direction: str
    fields: tuple[str, ...]
    items: tuple[HierarchyNode, ...]
    total: int
    next_cursor: str | None
    depth_counts: Mapping[int, int]
    cycle_detected: bool = False


_HIERARCHY_MAX_DEPTH = 64


@dataclass(frozen=True, slots=True)
class _GroundedNote:
    """Keep one authoritative note with enough ordering evidence for Notes queries."""

    summary: NoteSummary
    path: str
    source_hash: str
    body: str
    aliases: tuple[str, ...]
    retrieval_text: str = ""
    revision: int = 1


def _normalized(value: str) -> str:
    """Return the stable case-insensitive comparison form used by Notes ordering."""
    return " ".join(value.casefold().split())


def _parse_timestamp(value: str) -> datetime:
    """Return one validated lifecycle timestamp normalized to UTC."""
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise NotesQueryError("Canonical lifecycle timestamp is invalid") from error
    if parsed.tzinfo is None:
        raise NotesQueryError("Canonical lifecycle timestamp is not timezone-aware")
    return parsed.astimezone(UTC)


def _json_cursor(value: Mapping[str, Any]) -> str:
    """Encode one opaque, URL-safe cursor without exposing filesystem paths."""
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(cursor: str) -> Mapping[str, Any]:
    """Decode a bounded cursor or fail closed without accepting arbitrary JSON."""
    if not isinstance(cursor, str) or not cursor or len(cursor) > 4096:
        raise StaleCursorError("STALE_CURSOR")
    try:
        raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
        value = json.loads(raw)
    except (ValueError, json.JSONDecodeError) as error:
        raise StaleCursorError("STALE_CURSOR") from error
    if not isinstance(value, dict):
        raise StaleCursorError("STALE_CURSOR")
    return value


def _link_resolver(
    path_map: Mapping[str, _GroundedNote],
    basenames: Mapping[str, Sequence[_GroundedNote]],
    all_paths: Sequence[str] = (),
) -> Callable[[str], _GroundedNote | None]:
    """Return the current Core-owned resolver for safe literal wikilink targets."""
    all_basename_counts: dict[str, int] = {}
    for path in all_paths:
        basename = path.removesuffix(".md").rsplit("/", 1)[-1].casefold()
        all_basename_counts[basename] = all_basename_counts.get(basename, 0) + 1

    def resolve(target: str) -> _GroundedNote | None:
        target = target.strip()
        if (
            not target
            or "\\" in target
            or "\x00" in target
            or target.startswith("/")
            or ".." in target.split("/")
        ):
            return None
        target_key = target.removesuffix(".md").casefold()
        resolved = path_map.get(target_key)
        if resolved is None and "/" not in target:
            candidates = basenames.get(target_key, ())
            resolved = (
                candidates[0]
                if all_basename_counts.get(target_key, 0) == 1 and len(candidates) == 1
                else None
            )
        return resolved

    return resolve


def _presentation_blocks(
    body: str,
    resolve: Callable[[str], _GroundedNote | None],
    atomic_facts: tuple[AtomicFact, ...] = (),
    *,
    source_id: str | None = None,
    notes_by_id: Mapping[str, _GroundedNote] | None = None,
    historical_name: Callable[[_GroundedNote, str], bool] | None = None,
) -> tuple[NoteBodyBlock, ...]:
    """Project the Markdown subset Odyssey writes into safe, readable body blocks.

    Markdown and comments remain canonical storage, but this projection carries only visible text
    and Core-resolved stable IDs. The browser never receives a vault path or has to resolve a link.
    """
    visible = _without_comments(body)
    locators = _atomic_fact_locators_by_list_item(body, atomic_facts)
    facts_by_locator = {fact.locator: fact for fact in atomic_facts}
    blocks: list[NoteBodyBlock] = []
    paragraph: list[str] = []
    list_item_index = 0

    def flush_paragraph() -> None:
        if not paragraph:
            return
        blocks.append(
            NoteBodyBlock(
                "paragraph", _presentation_segments(" ".join(paragraph), resolve, historical_name)
            )
        )
        paragraph.clear()

    raw_lines = visible.splitlines()
    fence_at_line = {
        visible.count("\n", 0, fence.start): fence for fence in rich_blocks.fences(visible)
    }
    line_index = 0
    while line_index < len(raw_lines):
        raw_line = raw_lines[line_index]
        fence = fence_at_line.get(line_index)
        if fence is not None:
            flush_paragraph()
            blocks.append(_rich_fence_block(fence))
            span = visible[fence.start : fence.end]
            line_index += span.count("\n") + (0 if span.endswith("\n") else 1)
            continue
        line_index += 1
        line = raw_line.strip()
        if not line:
            flush_paragraph()
            continue
        if image := rich_blocks.image_line(line):
            flush_paragraph()
            if re.fullmatch(r"[0-9a-f]{24}\.(?:webp|svg)", image["asset"]):
                image = {**image, "block_id": f"img-{image['asset'].split('.', 1)[0]}"}
            blocks.append(NoteBodyBlock("image", (), data=image))
            continue
        table = rich_blocks.table_at(raw_lines, line_index - 1)
        if table is not None:
            flush_paragraph()
            blocks.append(NoteBodyBlock("table", (), data=table[0]))
            line_index += table[1] - 1
            continue
        if heading := _heading_content(line):
            flush_paragraph()
            blocks.append(
                NoteBodyBlock("heading", _presentation_segments(heading, resolve, historical_name))
            )
            continue
        if item := _list_item_content(line):
            flush_paragraph()
            locator = locators.get(list_item_index)
            list_item_index += 1
            segments = _presentation_segments(item, resolve, historical_name)
            inline_target_ids = {
                segment.target_id for segment in segments if segment.target_id is not None
            }
            fact = facts_by_locator.get(locator) if locator is not None else None
            reference_chips: list[Mapping[str, Any]] = []
            if fact is not None:
                for reference_index, reference in enumerate(fact.references):
                    if reference.target_id == source_id and not reference.group_id:
                        continue
                    target = (
                        (notes_by_id or {}).get(reference.target_id)
                        if reference.target_id
                        else None
                    )
                    if reference.target_id in inline_target_ids and not reference.group_id:
                        continue
                    if reference.target_id is not None and target is not None:
                        reference_chips.append(
                            {
                                "reference_index": reference_index,
                                "role": reference.role,
                                "group_id": reference.group_id,
                                "status": "confirmed",
                                "mention": reference.mention or target.summary.name,
                                "target_id": target.summary.id,
                                "target_name": target.summary.name,
                                "target_type": target.summary.type,
                                "description": reference.description,
                                "reason": reference.reason,
                            }
                        )
                    else:
                        reference_chips.append(
                            {
                                "reference_index": reference_index,
                                "role": reference.role,
                                "group_id": reference.group_id,
                                "status": "pending",
                                "mention": reference.mention or "",
                                "description": reference.description,
                                # Types of the remaining candidates, so «Crear nueva nota» can
                                # propose one without inferring it; the person confirms.
                                "candidate_types": sorted(
                                    {
                                        (notes_by_id or {})[candidate].summary.type
                                        for candidate in reference.candidate_ids
                                        if candidate in (notes_by_id or {})
                                    }
                                )
                                or None,
                                "reason": reference.reason
                                or (
                                    "The previously linked note is no longer available."
                                    if reference.target_id
                                    else None
                                ),
                            }
                        )
            blocks.append(
                NoteBodyBlock(
                    "list_item",
                    segments,
                    locator,
                    locator is not None,
                    reference_chips=tuple(reference_chips),
                )
            )
            continue
        paragraph.append(line)
    flush_paragraph()
    return tuple(block for block in blocks if block.segments or block.data)


def _rich_fence_block(fence: rich_blocks.Fence) -> NoteBodyBlock:
    """A fenced block as data: a card, a visual or a snapshot when its JSON is usable, else code."""
    value = rich_blocks.json_block(fence)
    # A block inserted by the person's exact insert carries its id so the page can remove it.
    block_id = value.pop("block_id", None) if value is not None else None
    marker = (
        {"block_id": block_id}
        if isinstance(block_id, str) and re.fullmatch(r"[A-Za-z0-9_-]{6,80}", block_id)
        else {}
    )
    if fence.language == rich_blocks.LINK_CARD and value is not None:
        card = link_card_data(value)
        if card is not None:
            return NoteBodyBlock("link_card", (), data={**card, **marker})
    if fence.language == rich_blocks.VISUAL and value is not None:
        from odyssey_core import visual_spec

        checked = visual_spec.check(value)
        if checked.ok:
            return NoteBodyBlock("visual", (), data={"spec": checked.spec, **marker})
    if fence.language == rich_blocks.IRIS_SNAPSHOT and value is not None:
        snapshot = iris_snapshot_data(value)
        if snapshot is not None:
            return NoteBodyBlock("iris_snapshot", (), data={**snapshot, **marker})
    return NoteBodyBlock(
        "code",
        (),
        data={
            "language": fence.language[:40],
            "text": fence.content.rstrip("\n")[: rich_blocks.MAX_CODE],
        },
    )


def link_card_data(value: Mapping[str, Any]) -> dict[str, Any] | None:
    """The visible fields of a link card; only http(s) URLs, nothing invented or fetched here."""
    url = value.get("url")
    if not isinstance(url, str) or not re.fullmatch(r"https?://[^\s<>\"']{1,2000}", url):
        return None
    card: dict[str, Any] = {"url": url}
    for key, limit in (("title", 300), ("source", 120), ("summary", 1200), ("kind", 40)):
        if isinstance(value.get(key), str) and value[key].strip():
            card[key] = value[key].strip()[:limit]
    tags = value.get("tags")
    if isinstance(tags, list):
        card["tags"] = [tag.strip()[:60] for tag in tags if isinstance(tag, str) and tag.strip()][
            :12
        ]
    thumbnail = value.get("thumbnail")
    if isinstance(thumbnail, str) and re.fullmatch(r"assets/[A-Za-z0-9._-]{1,120}", thumbnail):
        card["thumbnail"] = thumbnail[len("assets/") :]
    return card


def iris_snapshot_data(value: Mapping[str, Any]) -> dict[str, Any] | None:
    """A saved Iris chart: its chart contract, columns and the rows it had when it was saved."""
    chart, columns, rows = value.get("chart"), value.get("columns"), value.get("rows")
    if not isinstance(chart, Mapping) or not isinstance(rows, list) or len(rows) > 500:
        return None
    if not isinstance(columns, list) or not all(isinstance(c, str) for c in columns):
        return None
    if not all(isinstance(row, list) and len(row) == len(columns) for row in rows):
        return None
    return {
        "title": str(value.get("title") or chart.get("title") or "")[:300],
        "chart": dict(chart),
        "columns": list(columns),
        "rows": [list(row) for row in rows],
        "captured_at": str(value.get("captured_at") or "")[:40],
        **(
            {"widget_id": value["widget_id"]}
            if isinstance(value.get("widget_id"), str) and len(value["widget_id"]) <= 80
            else {}
        ),
    }


def _atomic_fact_locators_by_list_item(
    body: str, atomic_facts: tuple[AtomicFact, ...]
) -> dict[int, str]:
    """Associate parsed atomic locators with their canonical list-item positions.

    The association is derived from parser spans in Core, never from browser-visible text. This
    keeps duplicate facts and fact text containing resolved wikilinks unambiguous to the browser.
    """
    locator_by_start = {fact.start: fact.locator for fact in atomic_facts}
    result: dict[int, str] = {}
    list_item_index = 0
    offset = 0
    fenced = rich_blocks.fenced_line_flags(body)
    for index, line in enumerate(body.splitlines(keepends=True)):
        if fenced[index]:
            offset += len(line)
            continue
        if line.strip() and _list_item_content(line.strip()):
            locator = locator_by_start.get(offset)
            if locator is not None:
                result[list_item_index] = locator
            list_item_index += 1
        offset += len(line)
    return result


def _presentation_segments(
    text: str,
    resolve: Callable[[str], _GroundedNote | None],
    historical_name: Callable[[_GroundedNote, str], bool] | None = None,
) -> tuple[NoteBodySegment, ...]:
    """Replace literal wikilinks with visible labels and only Core-resolved stable targets."""
    segments: list[NoteBodySegment] = []
    offset = 0
    while (start := text.find("[[", offset)) >= 0:
        if start > offset:
            segments.append(NoteBodySegment(text[offset:start]))
        end = text.find("]]", start + 2)
        if end < 0:
            segments.append(NoteBodySegment(text[start + 2 :]))
            offset = len(text)
            break
        target, separator, raw_label = text[start + 2 : end].partition("|")
        target = target.strip()
        label = (raw_label if separator else target).strip()
        resolved = resolve(target)
        if resolved is None:
            if label:
                segments.append(NoteBodySegment(label))
        else:
            display = (
                resolved.summary.name
                if not separator
                or not label
                or (historical_name is not None and historical_name(resolved, label))
                else label
            )
            if not label and segments and segments[-1].text and not segments[-1].text[-1].isspace():
                segments.append(NoteBodySegment(" "))
            segments.append(
                NoteBodySegment(
                    display,
                    resolved.summary.id,
                    resolved.summary.type,
                    label if label and label != display else None,
                )
            )
        offset = end + 2
    if offset < len(text):
        segments.append(NoteBodySegment(text[offset:]))
    return tuple(segment for segment in segments if segment.text)


def _without_comments(body: str) -> str:
    """Remove storage-only HTML comments without regex backtracking over note text."""
    visible: list[str] = []
    offset = 0
    while (start := body.find("<!--", offset)) >= 0:
        visible.append(body[offset:start])
        end = body.find("-->", start + 4)
        if end < 0:
            return "".join(visible)
        offset = end + 3
    visible.append(body[offset:])
    return "".join(visible)


def _heading_content(line: str) -> str | None:
    """Return visible ATX heading content for Odyssey's bounded Markdown subset."""
    count = len(line) - len(line.lstrip("#"))
    if not 1 <= count <= 6 or len(line) == count or not line[count].isspace():
        return None
    return line[count:].strip() or None


def _leading_root_title(body: str) -> str | None:
    """Return a leading level-one Markdown heading, without treating later section headings as titles."""
    visible = _without_comments(body)
    first = next((line.strip() for line in visible.splitlines() if line.strip()), "")
    if not first.startswith("# ") or first.startswith("## "):
        return None
    return first[2:].strip() or None


def _is_structural_note_title(
    source_path: str,
    note_id: str,
    current_name: str,
    heading: str,
    repository_root: Any,
) -> bool:
    """Hide a root H1 only when it is a current or historically recorded metadata title."""
    if heading == current_name:
        return True
    try:
        commits = subprocess.run(
            [
                "git",
                "-C",
                str(repository_root),
                "log",
                "--format=%H",
                f"-S{heading}",
                "--",
                source_path,
            ],
            capture_output=True,
            check=False,
            text=True,
            timeout=2,
        )
    except (OSError, subprocess.SubprocessError):
        return False
    if commits.returncode != 0:
        return False
    for commit in commits.stdout.splitlines():
        try:
            historical = subprocess.run(
                ["git", "-C", str(repository_root), "show", f"{commit}:{source_path}"],
                capture_output=True,
                check=False,
                text=True,
                timeout=2,
            )
            if historical.returncode != 0:
                continue
            note = parse_note(historical.stdout)
        except (NoteFormatError, OSError, subprocess.SubprocessError):
            continue
        if note.metadata.get("id") == note_id and note.metadata.get("name") == heading:
            return True
    return False


def _list_item_content(line: str) -> str | None:
    """Return visible unordered or ordered list content for the supported Markdown subset."""
    if line[0] in "-*+" and len(line) > 2 and line[1].isspace():
        return line[2:].strip() or None
    digits = len(line) - len(line.lstrip("0123456789"))
    if (
        not digits
        or len(line) <= digits + 1
        or line[digits] not in ".)"
        or not line[digits + 1].isspace()
    ):
        return None
    return line[digits + 2 :].strip() or None


def _aggregate_links(blocks: Sequence[NoteBodyBlock]) -> dict[tuple[str, str], int]:
    """Count presentation-safe resolved link occurrences without reading derived link rows."""
    result: dict[tuple[str, str], int] = {}
    for block in blocks:
        for segment in block.segments:
            if segment.target_id is not None:
                key = (segment.target_id, segment.text)
                result[key] = result.get(key, 0) + 1
        for reference in block.reference_chips:
            target_id = reference.get("target_id")
            label = reference.get("mention")
            if isinstance(target_id, str) and isinstance(label, str):
                key = (target_id, label)
                result[key] = result.get(key, 0) + 1
    return result


def _backlink_occurrences(
    body: str,
    target_id: str,
    resolve: Callable[[str], _GroundedNote | None],
    *,
    repository_root: Any = None,
    source_path: str = "",
    notes_by_id: Mapping[str, _GroundedNote] | None = None,
    source_id: str | None = None,
    historical_name: Callable[[_GroundedNote, str], bool] | None = None,
) -> tuple[int, tuple[BacklinkOccurrence, ...], bool]:
    """Project only current visible blocks that literally resolve to one backlink target.

    The index identifies a source candidate and preserves source ordering, but every displayed
    occurrence is re-derived from current canonical Markdown. This prevents a flattened index
    snippet or an unrelated source-note prefix from becoming user-facing knowledge evidence.
    """
    heading: tuple[NoteBodySegment, ...] | None = None
    snippets: list[BacklinkOccurrence] = []
    count = 0
    block_count = 0
    try:
        atomic_facts = parse_atomic_facts(body)
    except AtomicFactError:
        atomic_facts = ()
    facts_by_locator = {fact.locator: fact for fact in atomic_facts}
    heading_text = ""
    for block in _presentation_blocks(
        body,
        resolve,
        atomic_facts,
        source_id=source_id,
        notes_by_id=notes_by_id,
        historical_name=historical_name,
    ):
        occurrences = sum(segment.target_id == target_id for segment in block.segments)
        occurrences += sum(chip.get("target_id") == target_id for chip in block.reference_chips)
        if block.kind == "heading":
            if occurrences:
                count += occurrences
                block_count += 1
                if len(snippets) < _BACKLINK_OCCURRENCE_LIMIT:
                    snippets.append(BacklinkOccurrence(None, block))
            heading = block.segments
            heading_text = "".join(segment.text for segment in block.segments)
            continue
        if not occurrences:
            continue
        count += occurrences
        block_count += 1
        if len(snippets) < _BACKLINK_OCCURRENCE_LIMIT:
            recorded_date = capture_heading_date(f"# {heading_text}") if heading_text else None
            if recorded_date is None and block.fact_locator:
                fact = facts_by_locator.get(block.fact_locator)
                if fact is not None:
                    capture_heading = capture_heading_for_fact(body, fact)
                    recorded_date = (
                        capture_heading_date(capture_heading) if capture_heading else None
                    )
                    if recorded_date is None:
                        recorded_date = _git_fact_recorded_date(repository_root, source_path, fact)
            snippets.append(BacklinkOccurrence(heading, block, recorded_date))
    return count, tuple(snippets), block_count > len(snippets)


def _git_fact_recorded_date(repository_root: Any, source_path: str, fact: AtomicFact) -> str | None:
    """Use the commit that introduced this exact marker when Markdown has no capture heading."""
    if repository_root is None or not source_path:
        return None
    marker = f"odyssey:fact request={fact.request_id} ordinal={fact.ordinal}"
    try:
        commits = subprocess.run(
            [
                "git",
                "-C",
                str(repository_root),
                "log",
                "--format=%H%x00%cI",
                f"-S{marker}",
                "--",
                source_path,
            ],
            check=False,
            capture_output=True,
            text=True,
            timeout=2,
        )
        if commits.returncode != 0:
            return None
        for row in commits.stdout.splitlines():
            commit, separator, committed_at = row.partition("\0")
            if not separator:
                continue
            patch = subprocess.run(
                [
                    "git",
                    "-C",
                    str(repository_root),
                    "show",
                    "--format=",
                    "--unified=0",
                    commit,
                    "--",
                    source_path,
                ],
                check=False,
                capture_output=True,
                text=True,
                timeout=2,
            )
            if patch.returncode != 0:
                continue
            if any(
                line.startswith("+") and line[1:].strip() == f"<!-- {marker} -->"
                for line in patch.stdout.splitlines()
            ):
                parsed = datetime.fromisoformat(committed_at.replace("Z", "+00:00"))
                if parsed.tzinfo is not None:
                    return parsed.date().isoformat()
    except (OSError, subprocess.SubprocessError, ValueError):
        return None
    return None


def _presentation_text(blocks: Sequence[NoteBodyBlock]) -> str:
    """Flatten visible presentation blocks for bounded non-Markdown detail metadata."""
    return " ".join("".join(segment.text for segment in block.segments) for block in blocks).strip()


def _hierarchy_derived_value(
    derived: Mapping[str, Any], note_id: str | None, notes: Mapping[str, _GroundedNote]
) -> dict[str, Any] | None:
    """Name the nearest note of the declared chain (the note itself included) that matches.

    ``from_hierarchy`` is NoteSchema data: the hierarchy field to follow and the property value
    that marks the wanted level. Computed on every read from current Markdown, never persisted.
    """
    if note_id is None or not isinstance(derived, Mapping):
        return None
    field = derived.get("field")
    level_property = derived.get("ancestor_property")
    level_value = derived.get("ancestor_value")
    frontier, seen = [note_id], set()
    while frontier and len(seen) < _HIERARCHY_MAX_DEPTH * 8:
        following = []
        for current_id in frontier:
            if current_id in seen or current_id not in notes:
                continue
            seen.add(current_id)
            summary = notes[current_id].summary
            if summary.properties.get(level_property) == level_value:
                return {"id": summary.id, "name": summary.name, "type": summary.type}
            parents = summary.properties.get(field)
            following.extend(
                item
                for item in (parents if isinstance(parents, list) else [parents])
                if isinstance(item, str)
            )
        frontier = sorted(set(following) - seen)
    return None


def _same_text(left: str, right: str) -> bool:
    """Compare two names ignoring case, accents and spacing."""

    def plain(value: str) -> str:
        decomposed = unicodedata.normalize("NFKD", value)
        return _normalized("".join(ch for ch in decomposed if not unicodedata.combining(ch)))

    return plain(left) == plain(right)


def _listed_managed(schema: Mapping[str, Any], type_id: str) -> bool:
    """A listed app-managed type: its property definitions are sent for display only; Core
    refuses any property edit of a managed note (APP_MANAGED_PROPERTY)."""
    return any(
        item.get("id") == type_id and item.get("managed_by") in LISTED_MANAGED_APPS
        for item in schema.get("types", ())
    )


def _editable_property(
    definition: Mapping[str, Any],
    current_properties: Mapping[str, Any],
    notes: Mapping[str, _GroundedNote],
    note_id: str | None = None,
) -> Mapping[str, Any]:
    """Project one declared editor field and labels for its current stable-ID targets.

    Only the notes the property already points to are labelled here; the editor asks for the
    full candidate list on demand through the ordinary paged query, so a detail payload does not
    grow with the number of notes of the target types.
    """
    result: dict[str, Any] = {
        "id": definition["id"],
        "value_type": definition["value_type"],
        "required": definition.get("required") is True,
        "enum": list(definition.get("constraints", {}).get("enum", [])),
    }
    if definition.get("constraints", {}).get("format") is not None:
        result["format"] = definition["constraints"]["format"]
    if definition.get("facet") is not None:
        result["facet"] = definition["facet"]
    derived = _hierarchy_derived_value(
        definition.get("constraints", {}).get("from_hierarchy"), note_id, notes
    )
    if derived is not None:
        stored = current_properties.get(definition["id"])
        derived["matches_stored"] = (
            None
            if not isinstance(stored, str) or not stored.strip()
            else any(
                _same_text(stored, name)
                for name in (derived["name"], *notes[derived["id"]].aliases)
            )
        )
        result["derived"] = derived
    if definition.get("value_type") in {"note", "array[note]"}:
        constraints = definition.get("constraints", {})
        target_types = constraints.get("target_types")
        current = current_properties.get(definition["id"])
        current_ids = (
            set(current if isinstance(current, list) else [current])
            if current is not None
            else set()
        )
        options = [
            {
                "id": note_id,
                "name": notes[note_id].summary.name,
                "type": notes[note_id].summary.type,
            }
            if note_id in notes
            and (target_types is None or notes[note_id].summary.type in target_types)
            else {"id": note_id, "name": "Unavailable note", "type": None, "unavailable": True}
            for note_id in current_ids
        ]
        options.sort(key=lambda option: (_normalized(str(option["name"])), str(option["id"])))
        result["target_types"] = list(target_types) if target_types is not None else None
        result["hierarchy"] = constraints.get("hierarchy") is True
        result["reference_options"] = options
    return result


def _note_summary(note: Note) -> NoteSummary:
    """A note's summary as the grounded reads build it (shared since #177)."""
    note_id = str(note.metadata["id"])
    return NoteSummary(
        note_id,
        str(note.metadata["name"]),
        str(note.metadata["type"]),
        tuple(note.metadata.get("tags", [])),
        str(note.metadata["created_at"]),
        str(note.metadata["updated_at"]),
        {
            key: value
            for key, value in note.metadata.items()
            if key
            not in {
                "id",
                "name",
                "type",
                "created_at",
                "updated_at",
                "created_by",
                "updated_by",
                "revision",
                "schema_version",
                "deleted",
                "aliases",
                "tags",
            }
        },
    )


def _metadata_ids(value: Any) -> list[str]:
    items = value if isinstance(value, list) else [value]
    return [item for item in items if isinstance(item, str) and item]


class _IndexedGraph(Mapping[str, NoteSummary]):
    """The notes one bounded read reaches, each grounded from Markdown on first use (#177).

    A note is located through the notes index and read from Markdown, as
    ``NotesQueryService._grounded_notes_by_id`` does: a note that is not reached is never read,
    so it cannot affect the read. A note the index does not know at its recorded path (created,
    moved or soft-deleted since) is looked for, by id, only among the Markdown files the index
    does not list, once and only when needed; found there, it is read from there and counted in
    ``stale`` (the index is behind until reconciled), and an indexed note found nowhere was
    removed (also ``stale``). One whose file is there but cannot be read or validated is
    recorded in ``unreadable`` with the name and type it is known by. A note changed since it
    was indexed is read in its current state and counted in ``stale``. ``incoming`` gives the
    notes whose note-valued property named a note when indexed. The index markers are checked
    once.
    """

    def __init__(self, service: NotesQueryService) -> None:
        self._service = service
        self._found: dict[str, NoteSummary | None] = {}
        self._indexed: dict[str, tuple[str, str]] = {}
        self._unindexed: dict[str, tuple[str, str, Note | None]] | None = None
        self.unreadable: set[str] = set()
        self.stale: set[str] = set()
        self._db: sqlite3.Connection | None = None

    def __enter__(self) -> _IndexedGraph:
        index_path = getattr(self._service.context_index, "path", None)
        if index_path is None:
            raise NotesQueryError("Notes index is unavailable")
        try:
            self._db = sqlite3.connect(f"file:{index_path}?mode=ro", uri=True)
            markers = dict(self._db.execute("SELECT key, value FROM metadata"))
        except sqlite3.Error as error:
            self.__exit__()
            raise NotesQueryError("Notes index is unavailable") from error
        if any(markers.get(key) != value for key, value in CONTEXT_INDEX_MARKERS.items()):
            self.__exit__()
            raise NotesQueryError("Notes index requires rebuild")
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._db is not None:
            self._db.close()
            self._db = None

    def _query(self, sql: str, args: tuple[Any, ...]) -> list[tuple[Any, ...]]:
        assert self._db is not None
        try:
            return list(self._db.execute(sql, args))
        except sqlite3.Error as error:
            raise NotesQueryError("Notes index is unavailable") from error

    def _files_not_indexed(self) -> dict[str, tuple[str, str, Note | None]]:
        """``id -> (path, raw, note or None if invalid)`` of the Markdown files the index does
        not list; read once, only when a reached note is not where the index says."""
        if self._unindexed is None:
            listed = {str(row[0]) for row in self._query("SELECT path FROM notes", ())}
            found: dict[str, tuple[str, str, Note | None]] = {}
            for path in self._service.repository.list_markdown_paths():
                if path in listed:
                    continue
                try:
                    raw = self._service.repository.read_text(path)
                    note = parse_note(raw)
                except (OSError, NoteFormatError, ValueError):
                    continue  # no identity to read: it cannot be a reached note
                note_id = note.metadata.get("id")
                if not isinstance(note_id, str) or note_id in found:
                    continue
                try:
                    validate_note(note, self._service.schema)
                except NoteValidationError:
                    found[note_id] = (path, raw, None)
                    known = (note.metadata.get("name"), note.metadata.get("type"))
                    if all(isinstance(item, str) for item in known):
                        self._indexed.setdefault(note_id, (str(known[0]), str(known[1])))
                    continue
                found[note_id] = (path, raw, note)
            self._unindexed = found
        return self._unindexed

    def _load(self, note_id: str) -> NoteSummary | None:
        rows = self._query(
            "SELECT path, type, primary_name, source_hash FROM notes WHERE id = ?", (note_id,)
        )
        if rows:
            path, type_id, name, source_hash = rows[0]
            self._indexed[note_id] = (str(name), str(type_id))
            try:
                raw = self._service.repository.read_text(path)
            except NoteUnavailableError:
                raw = None  # gone from its indexed path: looked for below
            except (OSError, ValueError):
                self.unreadable.add(note_id)
                return None
            if raw is not None:
                try:
                    here = parse_note(raw).metadata.get("id") == note_id
                except ValueError:  # NoteFormatError included: _ground records it unreadable
                    here = True
                if here:
                    return self._ground(note_id, raw, source_hash)
            self.stale.add(note_id)  # the index is behind: moved, removed or replaced
        elsewhere = self._files_not_indexed().get(note_id)
        if elsewhere is None:
            return None  # not in the vault now (never was, removed, or soft-deleted)
        if rows or elsewhere[2] is None or elsewhere[2].metadata.get("deleted") is not True:
            self.stale.add(note_id)
        return self._ground(note_id, elsewhere[1], None)

    def _ground(self, note_id: str, raw: str, source_hash: str | None) -> NoteSummary | None:
        try:
            note = parse_note(raw)
            validate_note(note, self._service.schema)
        except (NoteFormatError, NoteValidationError, ValueError):
            self.unreadable.add(note_id)
            return None
        if note.metadata.get("id") != note_id:
            self.unreadable.add(note_id)
            return None
        if note.metadata.get("deleted") is True:
            return None
        if source_hash is not None and hashlib.sha256(raw.encode()).hexdigest() != source_hash:
            self.stale.add(note_id)
        return _note_summary(note)

    def get(self, note_id: str, default: Any = None) -> Any:  # type: ignore[override]
        if note_id not in self._found:
            self._found[note_id] = self._load(note_id)
        found = self._found[note_id]
        return default if found is None else found

    def __getitem__(self, note_id: str) -> NoteSummary:
        found = self.get(note_id)
        if found is None:
            raise KeyError(note_id)
        return found

    def __iter__(self) -> Any:
        return iter([key for key, value in self._found.items() if value is not None])

    def __len__(self) -> int:
        return sum(1 for value in self._found.values() if value is not None)

    def incoming(self, type_id: str, field: str, note_id: str) -> list[str]:
        """The notes whose ``field`` named ``note_id`` when indexed, and the valid notes the index
        does not list yet that name it now (read from their Markdown)."""
        indexed = [
            str(row[0])
            for row in self._query(
                "SELECT p.note_id FROM properties p JOIN notes n ON n.id = p.note_id "
                "WHERE p.field = ? AND p.value = ? AND n.type = ? ORDER BY p.note_id",
                (field, note_id, type_id),
            )
        ]
        newer = sorted(
            other_id
            for other_id, (_path, _raw, note) in self._files_not_indexed().items()
            if note is not None
            and note.metadata.get("deleted") is not True
            and note.metadata.get("type") == type_id
            and note_id in _metadata_ids(note.metadata.get(field))
        )
        return [*indexed, *(other_id for other_id in newer if other_id not in indexed)]

    def unreadable_type(self, note_id: str) -> str | None:
        self.get(note_id)
        known = self._indexed.get(note_id)
        return known[1] if known is not None and note_id in self.unreadable else None

    def reference(self, note_id: str) -> dict[str, str] | None:
        """What the index last recorded of a note: its id, name and type (no contents)."""
        self.get(note_id)
        if note_id not in self._indexed:
            return None
        name, type_id = self._indexed[note_id]
        return {"id": note_id, "name": name, "type": type_id}


class NotesQueryService:
    """Serve bounded Notes projections while retaining Markdown as the only read authority."""

    def __init__(
        self, repository: VaultRepository, schema: dict[str, Any], context_index: ContextIndex
    ) -> None:
        """Bind one authoritative vault, validated schema, and rebuildable index projection."""
        self.repository = repository
        self.schema = schema
        self.context_index = context_index

    def reference_summaries(self, note_ids: Sequence[str]) -> dict[str, tuple[str, str]]:
        """Return current (name, type) of the given stable IDs; unavailable IDs are omitted."""
        ids = [item for item in dict.fromkeys(note_ids) if isinstance(item, str) and item]
        if not ids:
            return {}
        try:
            grounded = self._grounded_notes_by_id(ids)
        except NotesQueryError:
            return {}
        return {
            str(note.metadata["id"]): (
                str(note.metadata.get("name") or ""),
                str(note.metadata["type"]),
            )
            for _, note, _ in grounded
            if note.metadata.get("name")
        }

    def _grounded_notes_by_id(self, note_ids: Sequence[str]) -> list[tuple[str, Note, str]]:
        """Re-ground only indexed identities needed by a guarded mutation."""
        unique_ids = tuple(dict.fromkeys(note_ids))
        if not unique_ids:
            return []
        index_path = getattr(self.context_index, "path", None)
        rows = []
        if index_path is not None:
            placeholders = ",".join("?" for _ in unique_ids)
            try:
                with sqlite3.connect(f"file:{index_path}?mode=ro", uri=True) as connection:
                    rows = list(
                        connection.execute(
                            f"SELECT id, path FROM notes WHERE id IN ({placeholders})",
                            unique_ids,
                        )
                    )
            except sqlite3.Error as error:
                raise NotesQueryError("Notes index is unavailable") from error
        result: list[tuple[str, Note, str]] = []
        found_ids: set[str] = set()
        for indexed_id, path in rows:
            try:
                raw = self.repository.read_text(path)
                note = parse_note(raw)
                validate_note(note, self.schema)
            except (NoteUnavailableError, NoteFormatError, NoteValidationError) as error:
                raise NotesQueryError("Indexed note is unavailable or invalid") from error
            source_hash = hashlib.sha256(raw.encode("utf-8")).hexdigest()
            if note.metadata.get("id") != indexed_id:
                raise NotesQueryError("Indexed note identity disagrees with Markdown")
            result.append((path, note, source_hash))
            found_ids.add(str(indexed_id))
        missing_ids = set(unique_ids) - found_ids
        if missing_ids:
            # A reference may have been created since the last snapshot. Locate only these
            # requested identities; malformed unrelated files do not become edit blockers.
            for path in self.repository.list_markdown_paths():
                try:
                    raw = self.repository.read_text(path)
                    note = parse_note(raw)
                except (NoteUnavailableError, NoteFormatError, ValueError):
                    continue
                note_id = note.metadata.get("id")
                if note_id not in missing_ids:
                    continue
                try:
                    validate_note(note, self.schema)
                except NoteValidationError as error:
                    raise NotesQueryError("Requested note identity is invalid") from error
                result.append((path, note, hashlib.sha256(raw.encode("utf-8")).hexdigest()))
                found_ids.add(str(note_id))
        return result

    def capabilities(self) -> NoteCapabilities:
        """Project browsable types (ordinary and listed app-managed) and their browser filters."""
        visible_types = listed_type_definitions(self.schema)
        universal_fields = {
            item["id"] for item in self.schema["metadata_fields"] if item.get("filterable") is True
        }
        fields: list[Mapping[str, Any]] = []
        for field, definition in sorted(_filter_definitions(self.schema).items()):
            applies_to = tuple(
                item["id"]
                for item in visible_types
                if any(property_["id"] == field for property_ in item["properties"])
            )
            if field not in universal_fields and not applies_to:
                continue
            capability = {
                "id": field,
                "value_type": definition["value_type"],
                "operators": supported_filter_operators(definition),
                "applies_to": applies_to,
                "format": definition.get("constraints", {}).get("format"),
                "enum": list(definition.get("constraints", {}).get("enum", [])),
                "enum_by_type": definition.get("enum_by_type", {}),
            }
            if definition["value_type"] in {"note", "array[note]"}:
                constraints = definition.get("constraints", {})
                target_types = constraints.get("target_types")
                capability["target_types"] = target_types
                if constraints.get("hierarchy") is True:
                    # Derived "anywhere below" operator over the stored one-level chain.
                    capability["operators"] = (*capability["operators"], "within")
            fields.append(capability)
        return NoteCapabilities(
            types=tuple(
                {
                    "id": item["id"],
                    "name": item["name"],
                    "managed_by": item.get("managed_by"),
                    "description": item["description"],
                    "short_description": item.get("short_description"),
                    "presentation": item.get("presentation", {}),
                    "facets": [
                        {
                            "id": facet["id"],
                            "name": facet["name"],
                            "description": facet["description"],
                            "presentation": facet.get("presentation", {}),
                        }
                        for facet in item.get("facets", ())
                    ],
                    **completion_of(item),
                    "properties": [
                        {
                            "id": field["id"],
                            "name": field.get("name"),
                            "description": field["description"],
                            "short_description": field.get("short_description"),
                            "presentation": field.get("presentation", {}),
                            "value_type": field["value_type"],
                            "format": field.get("constraints", {}).get("format"),
                            "enum": field.get("constraints", {}).get("enum", []),
                            "constraints": dict(field.get("constraints", {})),
                            "facet": field.get("facet"),
                        }
                        for field in item["properties"]
                    ],
                }
                for item in visible_types
            ),
            fields=tuple(fields),
        )

    def query(
        self,
        *,
        mode: str = "feed",
        query: str = "",
        filters: Sequence[ContextFilter | Mapping[str, Any]] = (),
        sort: str = "relevance",
        page_size: int = _PAGE_SIZE,
        cursor: str | None = None,
        snapshot_ids: Sequence[str] = (),
        as_of: str | None = None,
        embedder: TextEmbedder | None = None,
    ) -> NotePage:
        """Return a current, bounded Notes page under the approved deterministic contract.

        Every indexed row selected for a page is reread and validated before it is returned. A
        changed source hash therefore rejects the query rather than allowing SQLite to become a
        knowledge authority.
        """
        if mode not in {"feed", "local", "intelligent", "snapshot"}:
            raise NotesQueryError("Notes query mode is unsupported")
        if sort not in {"relevance", "updated_desc", "created_desc", "created_asc"}:
            raise NotesQueryError("Notes sort is unsupported")
        if (
            not isinstance(page_size, int)
            or isinstance(page_size, bool)
            or not 1 <= page_size <= _MAX_PAGE_SIZE
        ):
            raise NotesQueryError("Notes page size is unsupported")
        if not isinstance(query, str) or len(query.encode("utf-8")) > 4096:
            raise NotesQueryError("Notes query is invalid")
        within, filters = self._split_within_filters(filters)
        normalized_filters = _normalize_filters(self.schema, filters, None, ())
        applied = tuple(
            ContextFilter(field, op, value if op != "in" else list(value))
            for field, op, value in normalized_filters
        ) + tuple(ContextFilter(field, "within", value) for field, value in within)
        fingerprint = self._fingerprint(mode, query, applied, sort, snapshot_ids)
        saved_cursor = _decode_cursor(cursor) if cursor is not None else None
        cursor_as_of = saved_cursor.get("as_of") if saved_cursor is not None else None
        current_as_of = (
            as_of
            or (cursor_as_of if isinstance(cursor_as_of, str) else None)
            or datetime.now(UTC).isoformat(timespec="microseconds")
        )
        if mode == "snapshot":
            return self._historical_snapshot_page(
                query=query,
                filters=applied,
                sort=sort,
                page_size=page_size,
                cursor=cursor,
                snapshot_ids=snapshot_ids,
                as_of=current_as_of,
                fingerprint=fingerprint,
            )
        generation, notes = self._grounded_index_notes()
        grounded = notes
        if mode == "feed":
            notes = [
                note
                for note in notes
                if not is_application_managed_type(self.schema, note.summary.type)
                or _listed_managed(self.schema, note.summary.type)
            ]
        offset = 0
        if saved_cursor is not None:
            saved = saved_cursor
            if (
                saved.get("v") != 1
                or saved.get("generation") != generation
                or saved.get("fingerprint") != fingerprint
                or saved.get("as_of") != current_as_of
                or not isinstance(saved.get("offset"), int)
                or saved["offset"] < 0
            ):
                raise StaleCursorError("STALE_CURSOR")
            offset = saved["offset"]
        selected = [note for note in notes if self._matches(note, normalized_filters)]
        if within:
            for field, ancestor_id in within:
                inside = self._hierarchy_reach(grounded, ancestor_id, "descendants", (field,))[0]
                selected = [note for note in selected if note.summary.id in inside]
        if mode == "local":
            selected = self._local_rank(selected, query)
        elif mode == "intelligent":
            selected = self._intelligent_rank(selected, query, embedder)
        else:
            selected = self._feed_rank(selected, current_as_of)
        selected = self._sort(selected, sort, current_as_of, mode)
        page = selected[offset : offset + page_size]
        next_offset = offset + len(page)
        next_cursor = (
            _json_cursor(
                {
                    "v": 1,
                    "generation": generation,
                    "fingerprint": fingerprint,
                    "as_of": current_as_of,
                    "offset": next_offset,
                }
            )
            if next_offset < len(selected)
            else None
        )
        return NotePage(
            mode,
            sort,
            _RANKING_VERSION,
            current_as_of,
            applied,
            self._with_progress(tuple(item.summary for item in page), grounded),
            len(selected),
            next_cursor,
        )

    def _historical_snapshot_page(
        self,
        *,
        query: str,
        filters: tuple[ContextFilter, ...],
        sort: str,
        page_size: int,
        cursor: str | None,
        snapshot_ids: Sequence[str],
        as_of: str,
        fingerprint: str,
    ) -> NotePage:
        """Replay durable stable-ID membership from current Markdown without recomputation.

        A saved result set is not a current search. It therefore bypasses index ranking and filters
        entirely, retaining missing IDs as unavailable positions while only current canonical
        Markdown supplies details for members that still exist.
        """
        del query
        if (
            len(snapshot_ids) > 64
            or len(set(snapshot_ids)) != len(snapshot_ids)
            or not all(isinstance(item, str) and item for item in snapshot_ids)
        ):
            raise NotesQueryError("Historical result snapshot is invalid")
        notes = self._grounded_vault_notes()
        generation = hashlib.sha256(
            "".join(f"{item.summary.id}:{item.source_hash}" for item in notes.values()).encode()
        ).hexdigest()
        offset = 0
        if cursor is not None:
            saved = _decode_cursor(cursor)
            if (
                saved.get("v") != 1
                or saved.get("generation") != generation
                or saved.get("fingerprint") != fingerprint
                or saved.get("as_of") != as_of
                or not isinstance(saved.get("offset"), int)
                or saved["offset"] < 0
            ):
                raise StaleCursorError("STALE_CURSOR")
            offset = saved["offset"]
        ids = tuple(snapshot_ids)
        position_ids = ids[offset : offset + page_size]
        available = tuple(notes[item].summary for item in position_ids if item in notes)
        unavailable = tuple(item for item in position_ids if item not in notes)
        next_offset = offset + len(position_ids)
        next_cursor = (
            _json_cursor(
                {
                    "v": 1,
                    "generation": generation,
                    "fingerprint": fingerprint,
                    "as_of": as_of,
                    "offset": next_offset,
                }
            )
            if next_offset < len(ids)
            else None
        )
        return NotePage(
            "snapshot",
            sort,
            _RANKING_VERSION,
            as_of,
            filters,
            available,
            len(ids),
            next_cursor,
            unavailable,
            offset,
        )

    def progress_declared(self) -> list[str]:
        """``'property_id' on type notes (mode)`` of every declared progress, for read-only SQL."""
        return [
            f"'{item['id']}' on {row['id']} notes ({item['constraints']['progress'].get('mode')})"
            for row in self.schema.get("types", ())
            for item in row.get("properties", ())
            if (item.get("constraints") or {}).get("progress") is not None
        ]

    def progress_reader(self) -> Callable[[str, str], int | None]:
        """One grounded vault snapshot answering ``odyssey_progress`` (value only when ok)."""
        notes = self._grounded_vault_notes()
        reader = property_progress.ProgressReader(
            self.schema, {key: item.summary for key, item in notes.items()}
        )

        def value(note_id: str, field_id: str) -> int | None:
            note = notes.get(note_id)
            if note is None or field_id not in reader.declared(note.summary.type):
                return None
            result = reader.value(note_id, field_id)
            return result["value"] if result["state"] == "ok" else None

        return value

    def summaries(self, note_ids: Sequence[str]) -> dict[str, NoteSummary]:
        """The current summaries of these notes (those that exist and are not deleted).

        Only these notes are read, through the index as ``reference_summaries`` does; a note
        elsewhere in the vault that cannot be read does not affect them (#177 review, 30/12).
        """
        ids = [item for item in dict.fromkeys(note_ids) if isinstance(item, str) and item]
        if not ids:
            return {}
        result: dict[str, NoteSummary] = {}
        for _path, note, _hash in self._grounded_notes_by_id(ids):
            if note.metadata.get("deleted") is not True:
                result[str(note.metadata["id"])] = _note_summary(note)
        return result

    def readable_of_type(self, type_id: str, limit: int = 40) -> tuple[list[NoteSummary], int]:
        """Notes of one type, most recently updated first, and how many could not be read.

        Each note is read on its own through the index (as ``summaries``): one that cannot be
        read now is left out and counted instead of failing the list (#177: the roots a person
        may choose; an invalid goal must not block choosing another one).
        """
        index_path = getattr(self.context_index, "path", None)
        if index_path is None:
            raise NotesQueryError("Notes index is unavailable")
        try:
            with sqlite3.connect(f"file:{index_path}?mode=ro", uri=True) as connection:
                ids = [
                    str(row[0])
                    for row in connection.execute(
                        "SELECT n.id FROM notes n JOIN note_projection p ON p.note_id = n.id "
                        "WHERE n.type = ? ORDER BY p.updated_at DESC, n.id LIMIT ?",
                        (type_id, max(1, min(int(limit), 200))),
                    )
                ]
        except sqlite3.Error as error:
            raise NotesQueryError("Notes index is unavailable") from error
        found: list[NoteSummary] = []
        unreadable = 0
        for note_id in ids:
            try:
                current = self.summaries([note_id]).get(note_id)
            except NotesQueryError:
                unreadable += 1
                continue
            if current is not None and current.type == type_id:
                found.append(current)
        return found, unreadable

    def current_notes(self, note_ids: Sequence[str]) -> dict[str, NoteSummary | None]:
        """Each note as it is now, read as ``reference_scope`` reads it (by its index row, or
        found by id among the files the index does not list): None when it is not there or
        cannot be read. One note never affects another's result."""
        with _IndexedGraph(self) as graph:
            return {note_id: graph.get(note_id) for note_id in dict.fromkeys(note_ids)}

    def reference_scope(
        self,
        root_id: str,
        *,
        also: Sequence[Mapping[str, Any]] = (),
        exclude: Sequence[str] = (),
        limit: int = 200,
    ) -> dict[str, Any]:
        """A root note and the notes its declared relations reach (``ProgressReader.scope``).

        A bounded read (#177): only the notes reached are read, each from Markdown through the
        notes index (as ``_grounded_notes_by_id``), and the notes naming one come from the
        index's relations; a note the scope does not reach never affects it. ``root``,
        ``members`` and ``excluded`` are current summaries with their computed progress.

        States: ``ok``; ``partial`` when linked notes cannot be read now (``unreadable``, with
        the name and type the index last recorded) or changed since they were indexed
        (``stale``), and the progress depending on an unreadable note is ``unknown``;
        ``root_unavailable`` with a ``reason`` (``missing``, ``unreadable``) when the root
        itself cannot be read. An index that cannot be read raises ``NotesQueryError``.
        """
        with _IndexedGraph(self) as graph:
            if graph.get(root_id) is None:
                reason = "unreadable" if root_id in graph.unreadable else "missing"
                return {"state": "root_unavailable", "reason": reason, "root": None,
                        "root_ref": graph.reference(root_id), "members": [], "excluded": [],
                        "omitted": 0, "unreadable": [], "stale": 0}  # fmt: skip
            reader = property_progress.ProgressReader(self.schema, graph, graph)
            found = reader.scope(root_id, also=also, exclude=exclude, limit=limit)

            def summary(note_id: str) -> NoteSummary:
                current = graph[note_id]
                return (
                    replace(current, progress=reader.for_note(note_id))
                    if reader.declared(current.type)
                    else current
                )

            result = {
                **found,
                "root": summary(root_id),
                "members": [summary(note_id) for note_id in found["members"]],
                "excluded": [summary(note_id) for note_id in found["excluded"]],
                "unreadable": [graph.reference(note_id) for note_id in found["unreadable"]],
                "stale": len(graph.stale),
            }
            if graph.stale:
                result["state"] = "partial"
            return result

    def _with_progress(
        self, summaries: Sequence[NoteSummary], grounded: Any
    ) -> tuple[NoteSummary, ...]:
        """Attach the declared progress of each summary, computed from one grounded snapshot."""
        summaries = tuple(summaries)
        if not any(
            (item.get("constraints") or {}).get("progress") is not None
            for row in self.schema.get("types", ())
            for item in row.get("properties", ())
        ):
            return summaries
        reader = property_progress.ProgressReader(
            self.schema, {note.summary.id: note.summary for note in grounded}
        )
        return tuple(
            replace(summary, progress=reader.for_note(summary.id))
            if reader.declared(summary.type)
            else summary
            for summary in summaries
        )

    def detail(self, note_id: str) -> NoteDetail:
        """Return one current note with safe presentation blocks and resolved literal links."""
        return self.details((note_id,))[note_id]

    def _current_link_resolver(
        self, notes: Mapping[str, _GroundedNote], markdown_paths: Sequence[str] | None = None
    ):
        """Resolve literal links against one grounded set; a caller may reuse one path listing."""
        path_map = {note.path.removesuffix(".md").casefold(): note for note in notes.values()}
        basenames: dict[str, list[_GroundedNote]] = {}
        for note in notes.values():
            basenames.setdefault(
                note.path.removesuffix(".md").rsplit("/", 1)[-1].casefold(), []
            ).append(note)
        return _link_resolver(
            path_map,
            basenames,
            self.repository.list_markdown_paths() if markdown_paths is None else markdown_paths,
        )

    def unlink_fact_target(self, text: str, target_id: str) -> str:
        """Return the same text without literal wikilinks to one grounded target."""
        notes = self._grounded_vault_notes()
        resolve = self._current_link_resolver(notes)

        def unlink(match):
            target = resolve(match.group(1))
            if target is None or target.summary.id != target_id:
                return match.group(0)
            return match.group(2) if match.group(2) is not None else match.group(1)

        return _WIKILINK_PATTERN.sub(unlink, text)

    def details(
        self,
        note_ids: Sequence[str],
        *,
        grounded: Mapping[str, _GroundedNote] | None = None,
        resolver: Any = None,
    ) -> dict[str, NoteDetail]:
        """Project several current notes from one validated vault view.

        A caller that reads several levels within one operation may pass the vault view it
        already grounded with ``_grounded_vault_notes`` and its resolver; the projection is the
        same, without reading the whole vault again.
        """
        notes = self._grounded_vault_notes() if grounded is None else grounded
        unique_ids = tuple(dict.fromkeys(note_ids))
        if any(note_id not in notes for note_id in unique_ids):
            raise NotesQueryError("Note is unavailable")
        resolve = self._current_link_resolver(notes) if resolver is None else resolver
        results: dict[str, NoteDetail] = {}
        historical_names: dict[tuple[str, str], bool] = {}

        def historical_name(target: _GroundedNote, candidate: str) -> bool:
            key = (target.summary.id, candidate)
            if key not in historical_names:
                historical_names[key] = _is_structural_note_title(
                    target.path,
                    target.summary.id,
                    target.summary.name,
                    candidate,
                    self.repository.root,
                )
            return historical_names[key]

        for note_id in unique_ids:
            current = notes[note_id]
            try:
                parsed_atomic_facts = parse_atomic_facts(current.body)
            except AtomicFactError:
                # Existing Markdown may contain historical marker-like comments. Preserve the
                # read-only projection while withholding every direct mutation affordance.
                parsed_atomic_facts = ()
            body_blocks = _presentation_blocks(
                current.body,
                resolve,
                parsed_atomic_facts,
                source_id=current.summary.id,
                notes_by_id=notes,
                historical_name=historical_name,
            )
            title = _leading_root_title(current.body)
            if (
                title is not None
                and body_blocks
                and body_blocks[0].kind == "heading"
                and "".join(segment.text for segment in body_blocks[0].segments) == title
                and not any(segment.target_id for segment in body_blocks[0].segments)
                and historical_name(current, title)
            ):
                body_blocks = (replace(body_blocks[0], structural_title=True), *body_blocks[1:])
            visible_blocks = tuple(block for block in body_blocks if not block.structural_title)
            links = _aggregate_links(visible_blocks)
            atomic_facts = tuple((fact.locator, fact.text) for fact in parsed_atomic_facts)
            try:
                raw = self.repository.read_text(current.path)
                revision = parse_note(raw).metadata["revision"]
            except (KeyError, NoteFormatError, NoteUnavailableError) as error:
                raise NotesQueryError("Canonical note is unavailable") from error
            if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
                raise NotesQueryError("Canonical note revision is invalid")
            results[note_id] = NoteDetail(
                self._with_progress((current.summary,), notes.values())[0],
                _presentation_text(visible_blocks),
                body_blocks,
                tuple(
                    NoteLink(
                        target_id,
                        notes[target_id].summary.name,
                        notes[target_id].summary.type,
                        label,
                        count,
                    )
                    for (target_id, label), count in sorted(
                        links.items(),
                        key=lambda item: (
                            _normalized(notes[item[0][0]].summary.name),
                            item[0][0],
                            item[0][1],
                        ),
                    )
                ),
                revision,
                current.source_hash,
                atomic_facts,
                tuple(
                    _editable_property(
                        definition, current.summary.properties, notes, current.summary.id
                    )
                    for definition in next(
                        item for item in self.schema["types"] if item["id"] == current.summary.type
                    )["properties"]
                    if not is_application_managed_type(self.schema, current.summary.type)
                    or _listed_managed(self.schema, current.summary.type)
                ),
                property_progress.ProgressReader(
                    self.schema, {key: item.summary for key, item in notes.items()}
                ).contained(note_id),
            )
        return results

    def backlinks(
        self, target_id: str, *, page_size: int = _PAGE_SIZE, cursor: str | None = None
    ) -> BacklinkPage:
        """Return explicit current backlinks, ordered by reliable source-note chronology."""
        if not isinstance(page_size, int) or not 1 <= page_size <= _MAX_PAGE_SIZE:
            raise NotesQueryError("Notes page size is unsupported")
        generation, all_notes = self._grounded_index_notes()
        if target_id not in {note.summary.id for note in all_notes}:
            raise NotesQueryError("Note is unavailable")
        offset = 0
        fingerprint = hashlib.sha256(f"backlinks:{target_id}".encode()).hexdigest()
        if cursor is not None:
            saved = _decode_cursor(cursor)
            if (
                saved.get("generation") != generation
                or saved.get("fingerprint") != fingerprint
                or not isinstance(saved.get("offset"), int)
            ):
                raise StaleCursorError("STALE_CURSOR")
            offset = saved["offset"]
        return self._backlinks_from_grounded(target_id, generation, all_notes, offset, page_size)

    def backlinks_all(self, target_id: str) -> BacklinkPage:
        """Return every current backlink from one grounded vault scan for internal readers."""
        generation, all_notes = self._grounded_index_notes()
        return self._backlinks_from_grounded(
            target_id, generation, all_notes, 0, max(1, len(all_notes))
        )

    def _backlinks_from_grounded(
        self,
        target_id: str,
        generation: str,
        all_notes: list[_GroundedNote],
        offset: int,
        page_size: int,
        resolver: Any = None,
    ) -> BacklinkPage:
        """Project backlinks from a single already validated vault snapshot."""
        fingerprint = hashlib.sha256(f"backlinks:{target_id}".encode()).hexdigest()
        if target_id not in {note.summary.id for note in all_notes}:
            raise NotesQueryError("Note is unavailable")
        by_id = {note.summary.id: note for note in all_notes}
        # Both backlinks and property ownership are projected from the same re-grounded
        # Markdown snapshot, so stale index link rows cannot hide or fabricate an edge.
        property_links_by_source: dict[str, tuple[str, ...]] = {}
        # Only fields the source's type declares as note references count: a text value that
        # happens to equal a note ID is not a relation.
        reference_fields = {
            note_type["id"]: {
                item["id"]
                for item in note_type.get("properties", ())
                if item.get("value_type") in {"note", "array[note]"}
            }
            for note_type in self.schema.get("types", ())
        }
        for source in all_notes:
            declared = reference_fields.get(source.summary.type, set())
            fields = tuple(
                sorted(
                    field
                    for field, value in source.summary.properties.items()
                    if field in declared
                    and target_id in (value if isinstance(value, list) else [value])
                )
            )
            if fields:
                property_links_by_source[source.summary.id] = fields
        source_ids = set(by_id)
        path_map = {note.path.removesuffix(".md").casefold(): note for note in all_notes}
        basenames: dict[str, list[_GroundedNote]] = {}
        for note in all_notes:
            basenames.setdefault(
                note.path.removesuffix(".md").rsplit("/", 1)[-1].casefold(), []
            ).append(note)
        resolve = (
            _link_resolver(path_map, basenames, self.repository.list_markdown_paths())
            if resolver is None
            else resolver
        )
        historical_names: dict[tuple[str, str], bool] = {}

        def historical_name(target: _GroundedNote, candidate: str) -> bool:
            key = (target.summary.id, candidate)
            if key not in historical_names:
                historical_names[key] = _is_structural_note_title(
                    target.path,
                    target.summary.id,
                    target.summary.name,
                    candidate,
                    self.repository.root,
                )
            return historical_names[key]

        evidence = []
        for source_id in source_ids:
            source = by_id.get(source_id)
            if source is None:
                continue
            count, snippets, snippets_truncated = _backlink_occurrences(
                source.body,
                target_id,
                resolve,
                repository_root=self.repository.root,
                source_path=source.path,
                notes_by_id=by_id,
                source_id=source_id,
                historical_name=historical_name,
            )
            property_links = property_links_by_source.get(source_id, ())
            if count or property_links:
                evidence.append(
                    (
                        source,
                        count + len(property_links),
                        snippets,
                        snippets_truncated,
                        property_links,
                    )
                )
        ranked = sorted(
            evidence,
            key=lambda item: (
                -_parse_timestamp(item[0].summary.updated_at).timestamp(),
                _normalized(item[0].summary.name),
                item[0].summary.id,
            ),
        )
        page = ranked[offset : offset + page_size]
        next_offset = offset + len(page)
        next_cursor = (
            _json_cursor(
                {
                    "v": 1,
                    "generation": generation,
                    "fingerprint": fingerprint,
                    "offset": next_offset,
                }
            )
            if next_offset < len(ranked)
            else None
        )
        sources = self._with_progress(tuple(entry[0].summary for entry in page), all_notes)
        return BacklinkPage(
            target_id,
            tuple(
                Backlink(
                    source,
                    count,
                    snippets,
                    snippets_truncated,
                    note.path,
                    note.body,
                    note.revision,
                    note.source_hash,
                    property_links,
                )
                for source, (note, count, snippets, snippets_truncated, property_links) in zip(
                    sources, page, strict=True
                )
            ),
            len(ranked),
            next_cursor,
        )

    def _hierarchy_fields(self) -> dict[str, tuple[str, ...]]:
        """Map each type to the note-reference properties its schema declares as hierarchy."""
        return {
            note_type["id"]: tuple(
                item["id"]
                for item in note_type.get("properties", ())
                if item.get("value_type") in {"note", "array[note]"}
                and (item.get("constraints") or {}).get("hierarchy") is True
            )
            for note_type in self.schema.get("types", ())
        }

    def _split_within_filters(
        self, filters: Sequence[ContextFilter | Mapping[str, Any]]
    ) -> tuple[tuple[tuple[str, str], ...], list[ContextFilter | Mapping[str, Any]]]:
        """Separate derived hierarchy filters from the shared stored-metadata filter contract."""
        if isinstance(filters, (str, bytes)) or not isinstance(filters, Sequence):
            return (), filters  # type: ignore[return-value]
        declared = {field for fields in self._hierarchy_fields().values() for field in fields}
        within: list[tuple[str, str]] = []
        rest: list[ContextFilter | Mapping[str, Any]] = []
        for raw in filters:
            op = raw.op if isinstance(raw, ContextFilter) else (raw or {}).get("op")
            if op != "within":
                rest.append(raw)
                continue
            field = raw.field if isinstance(raw, ContextFilter) else raw.get("field")
            value = raw.value if isinstance(raw, ContextFilter) else raw.get("value")
            if field not in declared or not isinstance(value, str) or not value:
                raise NotesQueryError("Hierarchy filter is unsupported")
            within.append((field, value))
        return tuple(within), rest

    def _hierarchy_reach(
        self,
        notes: Sequence[_GroundedNote],
        note_id: str,
        direction: str,
        fields: Sequence[str],
    ) -> tuple[dict[str, tuple[int, str, list[str]]], bool]:
        """Walk declared hierarchy edges breadth-first from one note, deduplicated and bounded.

        Returns each reached note with its shortest depth, the field of the first edge that
        reached it and every already-reached neighbour it hangs from (a DAG keeps all of them).
        """
        declared = self._hierarchy_fields()
        parents: dict[str, list[tuple[str, str]]] = {}
        children: dict[str, list[tuple[str, str]]] = {}
        present = {note.summary.id for note in notes}
        for note in notes:
            for field in declared.get(note.summary.type, ()):
                if field not in fields:
                    continue
                value = note.summary.properties.get(field)
                for parent in value if isinstance(value, list) else [value]:
                    if isinstance(parent, str) and parent in present and parent != note.summary.id:
                        parents.setdefault(note.summary.id, []).append((parent, field))
                        children.setdefault(parent, []).append((note.summary.id, field))
        edges = parents if direction == "ancestors" else children
        reached: dict[str, tuple[int, str, list[str]]] = {}
        cycle = False
        frontier = [note_id]
        depth = 0
        while frontier and depth < _HIERARCHY_MAX_DEPTH:
            depth += 1
            following: list[str] = []
            for current in frontier:
                for neighbour, field in edges.get(current, ()):
                    if neighbour == note_id:
                        cycle = True
                        continue
                    if neighbour in reached:
                        if reached[neighbour][0] == depth and current not in reached[neighbour][2]:
                            reached[neighbour][2].append(current)
                        continue
                    reached[neighbour] = (depth, field, [current])
                    following.append(neighbour)
            frontier = following
        return reached, cycle or bool(frontier)

    def hierarchy(
        self,
        note_id: str,
        *,
        direction: str = "ancestors",
        field: str | None = None,
        page_size: int = _PAGE_SIZE,
        cursor: str | None = None,
    ) -> HierarchyPage:
        """Derive every ancestor or descendant of a note from its type's hierarchy properties.

        Only properties declared with ``constraints.hierarchy`` form the hierarchy; facts that
        mention a note never do. The chain is computed from one grounded snapshot and is not
        persisted. Descendants are paginated with the same generation-bound cursor as backlinks.
        """
        if direction not in {"ancestors", "descendants"}:
            raise NotesQueryError("Hierarchy direction is unsupported")
        if not isinstance(page_size, int) or not 1 <= page_size <= _MAX_PAGE_SIZE:
            raise NotesQueryError("Notes page size is unsupported")
        declared = sorted({item for fields in self._hierarchy_fields().values() for item in fields})
        if field is not None and field not in declared:
            raise NotesQueryError("Hierarchy field is unsupported")
        fields = (field,) if field is not None else tuple(declared)
        generation, all_notes = self._grounded_index_notes()
        by_id = {note.summary.id: note for note in all_notes}
        if note_id not in by_id:
            raise NotesQueryError("Note is unavailable")
        fingerprint = hashlib.sha256(
            f"hierarchy:{note_id}:{direction}:{','.join(fields)}".encode()
        ).hexdigest()
        offset = 0
        if cursor is not None:
            saved = _decode_cursor(cursor)
            if (
                saved.get("generation") != generation
                or saved.get("fingerprint") != fingerprint
                or not isinstance(saved.get("offset"), int)
                or saved["offset"] < 0
            ):
                raise StaleCursorError("STALE_CURSOR")
            offset = saved["offset"]
        reached, cycle = self._hierarchy_reach(all_notes, note_id, direction, fields)
        ordered = sorted(
            reached.items(),
            key=lambda item: (item[1][0], _normalized(by_id[item[0]].summary.name), item[0]),
        )
        depth_counts: dict[int, int] = {}
        for _, (depth, _, _) in ordered:
            depth_counts[depth] = depth_counts.get(depth, 0) + 1
        page = ordered[offset : offset + page_size]
        next_offset = offset + len(page)
        return HierarchyPage(
            note_id,
            direction,
            fields,
            tuple(
                HierarchyNode(by_id[item_id].summary, depth, edge_field, tuple(via))
                for item_id, (depth, edge_field, via) in page
            ),
            len(ordered),
            _json_cursor(
                {"generation": generation, "fingerprint": fingerprint, "offset": next_offset}
            )
            if next_offset < len(ordered)
            else None,
            depth_counts,
            cycle,
        )

    def _grounded_index_notes(self) -> tuple[str, list[_GroundedNote]]:
        """Load index ordering evidence only after every row agrees with current Markdown."""
        try:
            with sqlite3.connect(f"file:{self.context_index.path}?mode=ro", uri=True) as connection:
                markers = dict(connection.execute("SELECT key, value FROM metadata"))
                if any(markers.get(key) != value for key, value in CONTEXT_INDEX_MARKERS.items()):
                    raise NotesQueryError("Notes index requires rebuild")
                rows = list(
                    connection.execute(
                        "SELECT n.id, n.path, n.type, n.primary_name, n.source_hash, n.tags, "
                        "p.lexical_text FROM notes n JOIN note_projection p ON p.note_id = n.id "
                        "ORDER BY n.id"
                    )
                )
        except sqlite3.Error as error:
            raise NotesQueryError("Notes index is unavailable") from error
        notes: list[_GroundedNote] = []
        digester = hashlib.sha256(_RANKING_VERSION.encode())
        for note_id, path, note_type, name, source_hash, encoded_tags, retrieval_text in rows:
            try:
                raw = self.repository.read_text(path)
                note = parse_note(raw)
                validate_note(note, self.schema)
            except (NoteUnavailableError, NoteFormatError, NoteValidationError) as error:
                raise NotesQueryError("Indexed note is unavailable or invalid") from error
            if (
                note.metadata.get("deleted") is True
                or hashlib.sha256(raw.encode("utf-8")).hexdigest() != source_hash
            ):
                raise NotesQueryError("Notes index is stale; rebuild is required")
            if (note.metadata.get("id"), note.metadata.get("type"), note.metadata.get("name")) != (
                note_id,
                note_type,
                name,
            ):
                raise NotesQueryError("Indexed note identity disagrees with Markdown")
            tags = tuple(note.metadata.get("tags", []))
            if json.loads(encoded_tags) != list(tags):
                raise NotesQueryError("Notes index tag projection disagrees with Markdown")
            summary = NoteSummary(
                note_id,
                name,
                note_type,
                tags,
                str(note.metadata["created_at"]),
                str(note.metadata["updated_at"]),
                {
                    key: value
                    for key, value in note.metadata.items()
                    if key
                    not in {
                        "id",
                        "name",
                        "type",
                        "created_at",
                        "updated_at",
                        "created_by",
                        "updated_by",
                        "revision",
                        "schema_version",
                        "deleted",
                        "aliases",
                        "tags",
                    }
                },
            )
            notes.append(
                _GroundedNote(
                    summary,
                    path,
                    source_hash,
                    note.content,
                    tuple(note.metadata.get("aliases", [])),
                    retrieval_text,
                    revision=note.metadata["revision"],
                )
            )
            digester.update(note_id.encode())
            digester.update(source_hash.encode())
        return digester.hexdigest(), notes

    def _grounded_vault_notes(self) -> dict[str, _GroundedNote]:
        """Read every active canonical note for one current link-resolution boundary."""
        result: dict[str, _GroundedNote] = {}
        for path in self.repository.list_markdown_paths():
            try:
                raw = self.repository.read_text(path)
                note = parse_note(raw)
                validate_note(note, self.schema)
            except (NoteUnavailableError, NoteFormatError, NoteValidationError) as error:
                raise NotesQueryError("Canonical note is unavailable or invalid") from error
            if note.metadata.get("deleted") is True:
                continue
            note_id = str(note.metadata["id"])
            if note_id in result:
                raise NotesQueryError("Duplicate canonical note identity")
            result[note_id] = _GroundedNote(
                _note_summary(note),
                path,
                hashlib.sha256(raw.encode()).hexdigest(),
                note.content,
                tuple(note.metadata.get("aliases", [])),
                revision=note.metadata["revision"],
            )
        return result

    def _matches(
        self, note: _GroundedNote, filters: Sequence[tuple[str, str, tuple[str | int, ...]]]
    ) -> bool:
        """Apply the shared Core filter contract to current canonical metadata."""
        metadata = dict(note.summary.properties) | {
            "type": note.summary.type,
            "tags": list(note.summary.tags),
            "created_at": note.summary.created_at,
            "updated_at": note.summary.updated_at,
            "aliases": list(note.aliases),
        }
        return _metadata_matches_filters(metadata, filters, _filter_definitions(self.schema))

    def _feed_rank(self, notes: list[_GroundedNote], as_of: str) -> list[_GroundedNote]:
        """Apply the fixed UI-2 activity/connected-degree relevance calculation."""
        now = _parse_timestamp(as_of)
        own = {note.summary.id: self._activity_band(note.summary.updated_at, now) for note in notes}
        neighbors: dict[str, set[str]] = {note.summary.id: set() for note in notes}
        try:
            with sqlite3.connect(f"file:{self.context_index.path}?mode=ro", uri=True) as connection:
                for source, target in connection.execute(
                    "SELECT source_id, target_id FROM note_links"
                ):
                    if source in neighbors and target in neighbors:
                        neighbors[source].add(target)
                        neighbors[target].add(source)
        except sqlite3.Error as error:
            raise NotesQueryError("Notes index is unavailable") from error
        scores = {
            note.summary.id: 100 * own[note.summary.id]
            + 5 * max((own[item] for item in neighbors[note.summary.id]), default=0)
            + min(4, int(math.log2(1 + len(neighbors[note.summary.id]))))
            for note in notes
        }
        return sorted(
            notes,
            key=lambda note: (
                -scores[note.summary.id],
                -_parse_timestamp(note.summary.updated_at).timestamp(),
                -_parse_timestamp(note.summary.created_at).timestamp(),
                _normalized(note.summary.name),
                note.summary.id,
            ),
        )

    @staticmethod
    def _activity_band(updated_at: str, now: datetime) -> int:
        """Map lifecycle age to the approved clamped deterministic activity band."""
        age = max(0.0, (now - _parse_timestamp(updated_at)).total_seconds()) / 86400
        return 4 if age < 7 else 3 if age < 30 else 2 if age < 90 else 1 if age < 365 else 0

    def _local_rank(self, notes: list[_GroundedNote], query: str) -> list[_GroundedNote]:
        """Apply the five approved zero-provider lexical tiers and stable tie ordering."""
        tokens = tuple(token for token in _normalized(query).split() if token)
        if not tokens:
            return self._feed_rank(notes, datetime.now(UTC).isoformat())
        scored: list[tuple[int, int, _GroundedNote]] = []
        needle = " ".join(tokens)
        for note in notes:
            name, aliases = (
                _normalized(note.summary.name),
                tuple(_normalized(item) for item in note.aliases),
            )
            property_text = " ".join(str(value) for value in note.summary.properties.values())
            tier = 0
            evidence = 0
            text = _normalized(
                " ".join(
                    (
                        note.summary.name,
                        *note.aliases,
                        *note.summary.tags,
                        property_text,
                        note.retrieval_text,
                    )
                )
            )
            if name == needle:
                tier, evidence = 5, 1
            elif needle in aliases:
                tier, evidence = 4, 1
            elif name.startswith(needle) or any(alias.startswith(needle) for alias in aliases):
                tier, evidence = 3, 1
            elif all(token in text for token in tokens):
                tier, evidence = 2, sum(text.count(token) for token in tokens)
            elif all(token in _normalized(note.body) for token in tokens):
                tier, evidence = 1, sum(_normalized(note.body).count(token) for token in tokens)
            if tier:
                scored.append((tier, min(evidence, 32), note))
        return [
            entry[2]
            for entry in sorted(
                scored,
                key=lambda entry: (
                    -entry[0],
                    -entry[1],
                    -_parse_timestamp(entry[2].summary.updated_at).timestamp(),
                    _normalized(entry[2].summary.name),
                    entry[2].summary.id,
                ),
            )
        ]

    def _intelligent_rank(
        self, notes: list[_GroundedNote], query: str, embedder: TextEmbedder | None
    ) -> list[_GroundedNote]:
        """Use existing whole-note cosine evidence only for one explicit semantic action."""
        if not query.strip() or embedder is None:
            raise NotesQueryError("Intelligent Notes search requires an explicit semantic query")
        try:
            candidates = self.context_index.find_candidates(
                self.schema, embedder, query, limit=_CONTEXT_LIMIT
            )
        except (ContextIndexError, ValueError) as error:
            raise NotesQueryError("Intelligent Notes search is unavailable") from error
        similarity = {item.id: item.similarity for item in candidates}
        exact = _normalized(query)
        return sorted(
            (note for note in notes if note.summary.id in similarity),
            key=lambda note: (
                0
                if _normalized(note.summary.name) == exact
                else 1
                if exact in {_normalized(alias) for alias in note.aliases}
                else 2,
                -similarity[note.summary.id],
                -_parse_timestamp(note.summary.updated_at).timestamp(),
                _normalized(note.summary.name),
                note.summary.id,
            ),
        )

    def _sort(
        self, notes: list[_GroundedNote], sort: str, as_of: str, mode: str
    ) -> list[_GroundedNote]:
        """Apply explicit chronological sorts without altering relevance order."""
        if sort == "relevance":
            return notes
        reverse = sort != "created_asc"
        value = (
            (lambda note: _parse_timestamp(note.summary.updated_at).timestamp())
            if sort == "updated_desc"
            else (lambda note: _parse_timestamp(note.summary.created_at).timestamp())
        )
        return sorted(
            notes,
            key=lambda note: (
                (-value(note)) if reverse else value(note),
                _normalized(note.summary.name),
                note.summary.id,
            ),
        )

    @staticmethod
    def _fingerprint(
        mode: str,
        query: str,
        filters: Sequence[ContextFilter],
        sort: str,
        snapshot_ids: Sequence[str],
    ) -> str:
        """Return a canonical request identity used to reject mixed-generation pages."""
        value = {
            "mode": mode,
            "query": query.strip(),
            "filters": [
                {"field": item.field, "op": item.op, "value": item.value} for item in filters
            ],
            "sort": sort,
            "snapshot_ids": list(snapshot_ids),
        }
        return hashlib.sha256(
            json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
        ).hexdigest()
