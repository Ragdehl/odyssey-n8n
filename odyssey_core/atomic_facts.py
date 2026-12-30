"""Parse and render append-first Odyssey atomic Markdown facts."""

from __future__ import annotations

import json
import re
import unicodedata
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date

_MARKER = re.compile(r"^[ \t]*<!-- odyssey:fact request=([^\s>]+) ordinal=(\d+) -->[ \t]*$")
_MARKER_PREFIX = "<!-- odyssey:fact"
_REFS_PREFIX = "<!-- odyssey:refs"
_REFS_LINE = re.compile(r"^[ \t]*<!-- odyssey:refs (.+) -->[ \t]*$")
_CAPTURE_HEADING = re.compile(
    r"^# Added (?:(?P<plain>\d{2}-\d{2}-\d{4})|"
    r"\[\[calendar/days/(?P<link_date>\d{4}-\d{2}-\d{2})(?:\.md)?\|"
    r"(?P<link_label>\d{2}-\d{2}-\d{4})\]\])[ \t]*$",
    re.MULTILINE,
)
_LEVEL_ONE_HEADING = re.compile(r"^# .+$", re.MULTILINE)


_ASSET_NAME = re.compile(r"[0-9a-f]{24}\.webp")
# Photos sent with the message being executed (#188). Set by the runtime around one queued
# execution; every fact Core renders for that message carries a reference to each photo, so the
# photo travels with what the message recorded. The bytes are stored once (by content name).
_FACT_ATTACHMENTS: ContextVar[tuple[str, ...]] = ContextVar("fact_attachments", default=())


@contextmanager
def fact_attachments(names: Sequence[str]) -> Iterator[None]:
    """Attach these stored photos to every fact rendered inside the block."""
    names = tuple(names)
    if any(not isinstance(name, str) or _ASSET_NAME.fullmatch(name) is None for name in names):
        raise ValueError("fact attachments must be stored photo names")
    token = _FACT_ATTACHMENTS.set(names)
    try:
        yield
    finally:
        _FACT_ATTACHMENTS.reset(token)


def _with_attachments(text: str) -> str:
    names = _FACT_ATTACHMENTS.get()
    present = [name for name in names if f"(assets/{name})" not in text]
    return " ".join([text, *(f"![foto](assets/{name})" for name in present)])


class AtomicFactError(ValueError):
    """Indicate malformed Odyssey-owned atomic-fact markup."""


@dataclass(frozen=True, slots=True)
class FactReference:
    """Persist one provisional or resolved relation carried by an atomic fact."""

    role: str
    mention: str | None
    target_id: str | None
    description: str | None = None
    reason: str | None = None
    candidate_ids: tuple[str, ...] = ()
    group_id: str | None = None

    @property
    def pending(self) -> bool:
        """Indicate whether Core has resolved this reference to a target ID."""
        return self.target_id is None

    def __post_init__(self) -> None:
        if not isinstance(self.role, str) or not self.role:
            raise AtomicFactError("Fact reference role must be non-empty text")
        for value in (self.mention, self.target_id, self.description, self.reason, self.group_id):
            if value is not None and not isinstance(value, str):
                raise AtomicFactError("Fact reference values must be text or null")
        if not isinstance(self.candidate_ids, tuple) or any(
            not isinstance(value, str) for value in self.candidate_ids
        ):
            raise AtomicFactError("Fact reference candidates must be a tuple of text")


@dataclass(frozen=True, slots=True)
class AtomicFact:
    """Represent one parsed marker-addressable fact and its exact removal span."""

    text: str
    request_id: str
    ordinal: int
    start: int
    end: int
    references: tuple[FactReference, ...] = ()

    @property
    def pending_references(self) -> tuple[FactReference, ...]:
        """Return references that have no resolved target ID."""
        return tuple(reference for reference in self.references if reference.target_id is None)

    def global_identity(self, note_id: str) -> tuple[str, str, int]:
        """Return the derived globally unique ``(note_id, request_id, ordinal)`` identity."""
        return (note_id, self.request_id, self.ordinal)

    @property
    def locator(self) -> str:
        """Return the note-scoped request/ordinal locator supplied to bounded selection."""
        return f"{self.request_id}:{self.ordinal}"


def parse_atomic_facts(body: str) -> tuple[AtomicFact, ...]:
    """Parse only Odyssey-marked list-item facts while leaving legacy Markdown untouched.

    Raises:
        AtomicFactError: If an Odyssey marker is malformed or detached from a list-item fact.
    """
    facts: list[AtomicFact] = []
    offset = 0
    lines = body.splitlines(keepends=True)
    for index, line in enumerate(lines):
        stripped = line.strip()
        if _REFS_PREFIX in stripped:
            refs_match = _REFS_LINE.fullmatch(stripped)
            if refs_match is None or index < 2:
                raise AtomicFactError("Malformed or detached Odyssey fact references marker")
            marker_match = _MARKER.fullmatch(lines[index - 1].strip())
            fact_line = lines[index - 2]
            if marker_match is None or not fact_line.startswith("- "):
                raise AtomicFactError("Odyssey fact references marker lacks a preceding fact")
            references = _parse_references(refs_match.group(1))
            # The fact marker parser below creates the canonical object and span.
            if not references:
                raise AtomicFactError("Empty Odyssey fact references marker is non-canonical")
            offset += len(line)
            continue
        if _MARKER_PREFIX not in stripped:
            offset += len(line)
            continue
        match = _MARKER.fullmatch(stripped)
        if match is None or index == 0:
            raise AtomicFactError("Malformed Odyssey atomic-fact marker")
        fact_line = lines[index - 1]
        if not fact_line.startswith("- "):
            raise AtomicFactError("Odyssey atomic-fact marker lacks a preceding list item")
        text = fact_line[2:].strip()
        if not text:
            raise AtomicFactError("Odyssey atomic-fact text is empty")
        start = offset - len(fact_line)
        references: tuple[FactReference, ...] = ()
        end = offset + len(line)
        if index + 1 < len(lines) and _REFS_PREFIX in lines[index + 1].strip():
            refs_match = _REFS_LINE.fullmatch(lines[index + 1].strip())
            if refs_match is None:
                raise AtomicFactError("Malformed Odyssey fact references marker")
            references = _parse_references(refs_match.group(1))
            if not references:
                raise AtomicFactError("Empty Odyssey fact references marker is non-canonical")
            end += len(lines[index + 1])
        facts.append(AtomicFact(text, match.group(1), int(match.group(2)), start, end, references))
        offset += len(line)
    return tuple(facts)


def _reference_dict(reference: FactReference) -> dict[str, object]:
    return {
        "role": reference.role,
        "mention": reference.mention,
        "target_id": reference.target_id,
        "description": reference.description,
        "reason": reference.reason,
        "candidate_ids": list(reference.candidate_ids),
        **({"group_id": reference.group_id} if reference.group_id is not None else {}),
    }


def _render_references(references: tuple[FactReference, ...]) -> str:
    if not references:
        return ""
    payload = {"v": 1, "references": [_reference_dict(item) for item in references]}
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    encoded = re.sub(
        r'"(?:\\.|[^"\\])*"',
        lambda match: (
            match.group(0).replace("<", "\\u003c").replace("[", "\\u005b").replace("-", "\\u002d")
        ),
        encoded,
    )
    return f"  <!-- odyssey:refs {encoded} -->"


def _parse_references(encoded: str) -> tuple[FactReference, ...]:
    try:
        payload = json.loads(encoded)
        if (
            not isinstance(payload, dict)
            or payload.get("v") != 1
            or not isinstance(payload.get("references"), list)
        ):
            raise ValueError
        references = []
        for item in payload["references"]:
            required = {"role", "mention", "target_id"}
            allowed = required | {"description", "reason", "candidate_ids", "group_id"}
            if not isinstance(item, dict) or not required <= set(item) or not set(item) <= allowed:
                raise ValueError
            candidates = item.get("candidate_ids", [])
            if not isinstance(candidates, list):
                raise ValueError
            references.append(
                FactReference(
                    role=item["role"],
                    mention=item["mention"],
                    target_id=item["target_id"],
                    description=item.get("description"),
                    reason=item.get("reason"),
                    candidate_ids=tuple(candidates),
                    group_id=item.get("group_id"),
                )
            )
        return tuple(references)
    except (TypeError, ValueError, KeyError) as error:
        raise AtomicFactError("Malformed Odyssey fact references payload") from error


def normalize_atomic_fact(text: str) -> str:
    """Return the conservative exact-duplicate normalization for atomic fact text."""
    return " ".join(unicodedata.normalize("NFC", text).strip().split())


def _capture_date(now: str) -> date:
    """Return the calendar date encoded at the start of one capture timestamp."""
    try:
        return date.fromisoformat(now[:10])
    except (TypeError, ValueError) as error:
        raise AtomicFactError(
            "Atomic fact capture time must begin with a valid ISO date"
        ) from error


def _capture_heading(now: str) -> str:
    """Render the capture date as metadata without implying a Calendar occurrence."""
    captured = _capture_date(now)
    visible = f"{captured.day:02d}-{captured.month:02d}-{captured.year}"
    return f"# Added {visible}"


def _capture_heading_date(match: re.Match[str]) -> str | None:
    """Return the normalized day represented by one supported historical/current heading."""
    plain = match.group("plain")
    if plain is not None:
        try:
            day, month, year = (int(part) for part in plain.split("-"))
            return date(year, month, day).isoformat()
        except (TypeError, ValueError):
            return None
    link_date = match.group("link_date")
    link_label = match.group("link_label")
    if link_date is None or link_label is None:
        return None
    try:
        parsed = date.fromisoformat(link_date)
    except ValueError:
        return None
    expected = f"{parsed.day:02d}-{parsed.month:02d}-{parsed.year}"
    return parsed.isoformat() if link_label == expected else None


def capture_heading_date(line: str) -> str | None:
    """Return the ISO date represented by one supported complete Added heading line."""
    if not isinstance(line, str):
        return None
    match = _CAPTURE_HEADING.fullmatch(line.strip())
    return None if match is None else _capture_heading_date(match)


def capture_heading_for_fact(body: str, target: AtomicFact) -> str | None:
    """Return the exact capture heading governing one marked fact, when present."""
    if target not in parse_atomic_facts(body):
        raise AtomicFactError("Capture heading target is not from this authoritative body")
    heading = None
    for match in _CAPTURE_HEADING.finditer(body):
        if match.end() <= target.start:
            heading = match
        else:
            break
    if heading is None:
        return None
    next_heading = _LEVEL_ONE_HEADING.search(body, heading.end())
    section_end = next_heading.start() if next_heading is not None else len(body)
    if target.start >= section_end:
        return None
    return heading.group(0).strip()


def append_atomic_block(body: str, block: str, capture_heading: str | None) -> str:
    """Append one unchanged marked block, reusing an existing matching capture section."""
    if not isinstance(block, str) or not block.strip():
        raise AtomicFactError("Atomic fact block must be non-empty text")
    if capture_heading is None:
        return (
            body
            + ("" if not body or body.endswith("\n") else "\n")
            + ("" if not body else "\n")
            + block
        )
    matches = tuple(re.finditer(rf"(?m)^[ \t]*{re.escape(capture_heading)}[ \t]*$", body))
    if not matches:
        return (
            body
            + ("" if not body or body.endswith("\n") else "\n")
            + ("" if not body else "\n")
            + capture_heading
            + "\n"
            + block
        )
    selected = matches[-1]
    rest = body[selected.end() :]
    next_heading = _LEVEL_ONE_HEADING.search(rest)
    section, suffix = (
        (rest, "")
        if next_heading is None
        else (rest[: next_heading.start()], rest[next_heading.start() :])
    )
    core = section.rstrip("\n")
    trailing = section[len(core) :]
    addition = block
    updated = (core + "\n" if core else "\n") + addition + trailing
    return body[: selected.end()] + updated + suffix


def _fact_blocks(
    facts: tuple[str, ...],
    request_id: str,
    ordinals: tuple[int, ...],
    references_by_fact: tuple[tuple[FactReference, ...], ...] | None = None,
) -> tuple[str, ...]:
    """Validate and render marker-bearing list items without a capture heading."""
    if (
        len(facts) != len(ordinals)
        or not request_id.strip()
        or (references_by_fact is not None and len(references_by_fact) != len(facts))
    ):
        raise AtomicFactError(
            "Atomic fact rendering requires matching facts, ordinals, and request_id"
        )
    blocks: list[str] = []
    references = references_by_fact or ((),) * len(facts)
    for text, ordinal, fact_references in zip(facts, ordinals, references, strict=True):
        if (
            not isinstance(ordinal, int)
            or isinstance(ordinal, bool)
            or ordinal < 0
            or not isinstance(text, str)
            or not text.strip()
            or "\n" in text
            or "\r" in text
            or _MARKER_PREFIX in text
        ):
            raise AtomicFactError("Atomic fact rendering input is invalid")
        if not isinstance(fact_references, tuple) or any(
            not isinstance(reference, FactReference) for reference in fact_references
        ):
            raise AtomicFactError("Atomic fact references must be ordered FactReference tuples")
        rendered = _with_attachments(text.strip())
        block = f"- {rendered}\n  <!-- odyssey:fact request={request_id} ordinal={ordinal} -->"
        metadata = _render_references(fact_references)
        blocks.append(block + (f"\n{metadata}" if metadata else ""))
    return tuple(blocks)


def render_atomic_facts(
    facts: tuple[str, ...],
    request_id: str,
    ordinals: tuple[int, ...],
    now: str,
    *,
    capture_heading: bool = True,
    references_by_fact: tuple[tuple[FactReference, ...], ...] | None = None,
) -> str:
    """Render ordered facts with hidden markers and an optional capture-date heading."""
    blocks = _fact_blocks(facts, request_id, ordinals, references_by_fact)
    return "\n".join(((_capture_heading(now),) if capture_heading else ()) + blocks)


def fact_capture_dates(body: str, facts: tuple[AtomicFact, ...]) -> tuple[str | None, ...]:
    """The day each fact was captured: its nearest «Added» heading above it (None without one)."""
    headings = [(m.start(), _capture_heading_date(m)) for m in _CAPTURE_HEADING.finditer(body)]
    dates: list[str | None] = []
    for fact in facts:
        day = None
        for start, value in headings:
            if start > fact.start:
                break
            day = value
        dates.append(day)
    return tuple(dates)


def append_atomic_facts(
    body: str,
    facts: tuple[str, ...],
    request_id: str,
    ordinals: tuple[int, ...],
    now: str,
    *,
    capture_heading: bool = True,
    references_by_fact: tuple[tuple[FactReference, ...], ...] | None = None,
) -> str:
    """Append facts under one capture heading per day without rewriting historical duplicates.

    If the current capture day already has one or more legacy/current Added headings, new facts join
    the last such section instead of creating another duplicate. A selected legacy plain-date heading
    is upgraded to the current navigable Calendar link while older duplicate sections remain intact.
    """
    blocks = _fact_blocks(facts, request_id, ordinals, references_by_fact)
    if not capture_heading:
        rendered_facts = "\n".join(blocks)
        if not body:
            return rendered_facts
        return body + ("\n" if body.endswith("\n") else "\n\n") + rendered_facts
    heading = _capture_heading(now)
    rendered = "\n".join((heading, *blocks))
    if not body:
        return rendered

    capture_date = _capture_date(now).isoformat()
    matches = [
        match
        for match in _CAPTURE_HEADING.finditer(body)
        if _capture_heading_date(match) == capture_date
    ]
    if not matches:
        return body + ("\n" if body.endswith("\n") else "\n\n") + rendered

    selected = matches[-1]
    rest = body[selected.end() :]
    next_heading = _LEVEL_ONE_HEADING.search(rest)
    if next_heading is None:
        section, suffix = rest, ""
    else:
        section, suffix = rest[: next_heading.start()], rest[next_heading.start() :]
    core = section.rstrip("\n")
    trailing = section[len(core) :]
    addition = "\n".join(blocks)
    updated_section = (core + "\n" if core else "\n") + addition + trailing
    return body[: selected.start()] + heading + updated_section + suffix


def remove_atomic_fact(body: str, target: AtomicFact) -> str:
    """Remove one fact and retire its capture heading only when that section becomes empty."""
    facts = parse_atomic_facts(body)
    if target not in facts:
        raise AtomicFactError("Atomic fact removal target is not from this authoritative body")

    capture_heading = None
    for match in _CAPTURE_HEADING.finditer(body):
        if match.end() <= target.start:
            capture_heading = match
        else:
            break
    if capture_heading is None:
        return body[: target.start] + body[target.end :]

    next_heading = _LEVEL_ONE_HEADING.search(body, capture_heading.end())
    section_end = next_heading.start() if next_heading is not None else len(body)
    if target.end > section_end:
        return body[: target.start] + body[target.end :]

    remaining_section = body[capture_heading.end() : target.start] + body[target.end : section_end]
    if remaining_section.strip():
        return body[: target.start] + body[target.end :]

    prefix = body[: capture_heading.start()].rstrip()
    suffix = body[section_end:].lstrip("\n")
    if prefix and suffix:
        return prefix + "\n\n" + suffix
    return prefix or suffix


def replace_atomic_fact(
    body: str,
    target: AtomicFact,
    text: str,
    references: tuple[FactReference, ...] | None = None,
) -> str:
    """Replace one marked occurrence and optionally update its fallback references."""
    matches = [fact for fact in parse_atomic_facts(body) if fact.locator == target.locator]
    if matches != [target]:
        raise AtomicFactError("Atomic fact replacement requires one authoritative locator")
    replacement = _fact_blocks((text,), target.request_id, (target.ordinal,))[0].split("\n", 1)[0]
    text_unchanged = replacement[2:] == target.text
    if not text_unchanged and target.references and references is None:
        raise AtomicFactError("Changing fact text with references requires replacement references")
    desired_references = (
        target.references if references is None and text_unchanged else (references or ())
    )
    if not isinstance(desired_references, tuple) or any(
        not isinstance(reference, FactReference) for reference in desired_references
    ):
        raise AtomicFactError("Replacement references must be a tuple of FactReference values")
    if text_unchanged and desired_references == target.references:
        return body
    old_block = body[target.start : target.end]
    lines = old_block.splitlines(keepends=True)
    fact_line = lines[0]
    newline = fact_line[len(fact_line.rstrip("\r\n")) :]
    marker_line = lines[1]
    metadata = _render_references(desired_references)
    marker_text = marker_line.rstrip("\r\n")
    marker_newline = marker_line[len(marker_text) :]
    # The final line ending belongs to the whole block, not to the marker.
    # Adding/removing optional metadata must not consume the next fact's boundary.
    terminal_newline = lines[-1][len(lines[-1].rstrip("\r\n")) :]
    updated_block = replacement + newline + marker_text
    if metadata:
        updated_block += (marker_newline or newline or "\n") + metadata
    updated_block += terminal_newline
    updated = body[: target.start] + updated_block + body[target.end :]
    # The marker grammar must still describe the same single occurrence after rendering.
    if [fact.text for fact in parse_atomic_facts(updated) if fact.locator == target.locator] != [
        replacement[2:]
    ]:
        raise AtomicFactError("Atomic fact replacement is not a single canonical fact")
    return updated


def find_unique_atomic_fact(body: str, description: str) -> AtomicFact | None:
    """Return one exact-normalized marked fact match, or ``None`` when absent or ambiguous."""
    normalized = normalize_atomic_fact(description)
    matches = [
        fact for fact in parse_atomic_facts(body) if normalize_atomic_fact(fact.text) == normalized
    ]
    return matches[0] if len(matches) == 1 else None
