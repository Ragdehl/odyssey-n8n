"""Deterministic local retrieval of grounded knowledge from atomic Odyssey notes."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import sqlite3
import tempfile
from array import array
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from pathlib import Path
from time import monotonic
from types import MappingProxyType
from typing import Any, cast
from zoneinfo import ZoneInfo

from odyssey_core import property_progress, rich_blocks
from odyssey_core.atomic_facts import AtomicFactError, parse_atomic_facts
from odyssey_core.filtering import supported_filter_operators
from odyssey_core.index_file import install_index, open_index_writer, remove_sidecars
from odyssey_core.notes import NoteFormatError, NoteValidationError, parse_note, validate_note
from odyssey_core.refresh_phases import refresh_phase
from odyssey_core.relationship_evidence import (
    RelationshipEvidence,
    RelationshipEvidenceError,
    RelationshipEvidenceProjector,
    project_incoming_retrieval_evidence,
)
from odyssey_core.schema_types import ordinary_type_ids
from odyssey_core.semantic import SemanticIndexError, TextEmbedder, _refresh_index_rows
from odyssey_core.source_inventory import (
    INVENTORY_DDL,
    INVENTORY_TABLE,
    SourceInventoryError,
    schema_digest,
    seal_index_content,
    source_snapshot,
)
from odyssey_core.storage import VaultRepository

_INDEX_MARKERS = {
    "application": "odyssey",
    "format": "context-index",
    "format_version": "5",
    "link_resolution_version": "2",
}
_CONTEXT_QUERY_INDEXES = (
    "CREATE INDEX IF NOT EXISTS context_properties_note_field_type_value ON properties(note_id, field, value_type, value)",
    "CREATE INDEX IF NOT EXISTS context_properties_note_field_type_integer ON properties(note_id, field, value_type, CAST(value AS INTEGER))",
    "CREATE INDEX IF NOT EXISTS context_note_links_target_source ON note_links(target_id, source_id)",
    "CREATE INDEX IF NOT EXISTS context_notes_type_name ON notes(type, primary_name)",
    "CREATE INDEX IF NOT EXISTS context_projection_created_note ON note_projection(created_at, note_id)",
)
_TECHNICAL_METADATA = frozenset(
    {"id", "created_at", "updated_at", "created_by", "updated_by", "revision", "schema_version"}
)
_WIKILINK_PATTERN = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]*))?\]\]")
_CONTEXT_TOKEN_PATTERN = re.compile(r"\w+", re.UNICODE)


def extract_wikilink_targets(markdown: str) -> tuple[tuple[str, str], ...]:
    """Return literal safe wikilink targets and visible labels from canonical body text.

    The function deliberately does not resolve a target. Resolution needs the complete validated
    vault path map, and is therefore performed while rebuilding the derived index or serving a
    current note. Empty labels remain empty so a link can preserve a structural backlink without
    adding visible source text.
    """
    if not isinstance(markdown, str):
        raise TypeError("Markdown must be text")
    links: list[tuple[str, str]] = []
    # Text inside fenced code or an odyssey-* block is not a link (Quirón v1, 28/12/2026).
    for match in _WIKILINK_PATTERN.finditer(rich_blocks.mask_fences(markdown)):
        target = match.group(1).strip()
        label = (match.group(2) if match.group(2) is not None else target).strip()
        if (
            not target
            or "\\" in target
            or "\x00" in target
            or target.startswith("/")
            or ".." in target.split("/")
        ):
            continue
        links.append((target, label))
    return tuple(links)


def _humanize_wikilinks(markdown: str) -> str:
    """Replace wikilinks with their visible label or target text."""
    markdown = rich_blocks.searchable_text(markdown)
    visible: list[str] = []
    offset = 0
    while (start := markdown.find("<!--", offset)) >= 0:
        visible.append(markdown[offset:start])
        end = markdown.find("-->", start + 4)
        if end < 0:
            return "".join(visible)
        offset = end + 3
    visible.append(markdown[offset:])
    markdown = "".join(visible)
    return _WIKILINK_PATTERN.sub(
        lambda match: (match.group(2) if match.group(2) is not None else match.group(1)).strip(),
        markdown,
    )


def _normalized_vector(values: Sequence[float]) -> tuple[float, ...]:
    """Return a finite unit vector suitable for exact cosine comparison."""
    vector = tuple(float(value) for value in values)
    if not vector or not all(math.isfinite(value) for value in vector):
        raise ContextIndexError("Embedding runtime returned an invalid vector")
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        raise ContextIndexError("Embedding runtime returned a zero vector")
    return tuple(value / norm for value in vector)


def _vector_blob(vector: Sequence[float]) -> bytes:
    """Serialize a normalized vector as portable float32 SQLite data."""
    values = array("f", vector)
    if values.itemsize != 4:
        raise ContextIndexError("Platform does not provide 32-bit float arrays")
    return values.tobytes()


def _blob_vector(blob: bytes) -> array[float]:
    """Deserialize one SQLite float32 vector blob."""
    values: array[float] = array("f")
    values.frombytes(blob)
    return values


class ContextIndexError(RuntimeError):
    """Indicate that the derived context index cannot be built or used safely."""


class ContextRetrievalError(RuntimeError):
    """Indicate that ranked context could not be grounded in the authoritative vault."""


@dataclass(frozen=True, slots=True)
class ContextFilter:
    """Represent one schema-validated deterministic retrieval constraint."""

    field: str
    op: str
    value: Any


@dataclass(frozen=True, slots=True)
class ContextItem:
    """Expose one authoritative note selected as knowledge context."""

    id: str
    path: str
    primary_name: str
    type: str
    tags: tuple[str, ...]
    metadata: Mapping[str, Any]
    content: str
    similarity: float


@dataclass(frozen=True, slots=True)
class RelatedContextItem:
    """Expose one re-grounded one-hop fact with its actual canonical source.

    ``id`` identifies this bounded evidence item for an answerer's support reference. The target
    fields state the entity through which the fact was discovered, while the source fields retain
    the note that actually stores the prose. This prevents a backlink fact from being presented as
    if it were stored on its linked entity.
    """

    id: str
    target_id: str
    target_name: str
    direction: str
    source_id: str
    source_path: str
    source_name: str
    source_type: str
    content: str
    similarity: float


@dataclass(frozen=True, slots=True)
class ContextPackage:
    """Contain an interpreted query, direct notes, and source-grounded related facts."""

    query: str
    items: tuple[ContextItem, ...]
    related_items: tuple[RelatedContextItem, ...] = ()


@dataclass(frozen=True, slots=True)
class _ContextCandidate:
    id: str
    path: str
    type: str
    primary_name: str
    source_hash: str
    similarity: float


@dataclass(frozen=True, slots=True)
class _RelatedEvidenceCandidate:
    """Keep one locally ranked relationship fact before bounded context projection."""

    evidence: RelationshipEvidence
    target_id: str
    target_name: str
    lexical_relevance: int
    similarity: float


def build_context_retrieval_text(note: Any, path: str) -> str:
    """Build human-readable general-knowledge embedding text for one validated note.

    Args:
        note: Canonically validated Odyssey note.
        path: Vault-relative Markdown path validated as technical source evidence.

    Returns:
        Projection containing useful metadata, controlled tags, body text, and readable links.

    Raises:
        ValueError: If the path or required note metadata is unusable.
    """
    if not isinstance(path, str) or not path.endswith(".md"):
        raise ValueError("Context projection requires a Markdown note path")
    primary_name = note.metadata.get("name")
    note_type = note.metadata.get("type")
    if (
        not isinstance(primary_name, str)
        or not primary_name.strip()
        or not isinstance(note_type, str)
    ):
        raise ValueError("Context projection requires a validated note type")
    lines = [f"Name: {primary_name}"]
    aliases = note.metadata.get("aliases")
    if isinstance(aliases, list) and aliases:
        lines.append("Aliases: " + ", ".join(cast(list[str], aliases)))
    lines.append(f"Type: {note_type}")
    tags = note.metadata.get("tags")
    if isinstance(tags, list) and tags:
        lines.append("Tags: " + ", ".join(cast(list[str], tags)))
    for key in sorted(note.metadata):
        if key in _TECHNICAL_METADATA or key in {"aliases", "name", "tags", "type"}:
            continue
        value = note.metadata[key]
        rendered = ", ".join(str(item) for item in value) if isinstance(value, list) else str(value)
        lines.append(f"{key.replace('_', ' ').title()}: {rendered}")
    body = _humanize_wikilinks(note.content).strip()
    if body:
        lines.append(body)
    return "\n".join(lines)


def _canonical_values(schema: dict[str, Any], key: str) -> tuple[str, ...]:
    if key not in schema:
        return ()
    try:
        values = tuple(sorted(definition["id"] for definition in schema[key]))
    except (KeyError, TypeError):
        raise ValueError("Supplied schema is not a usable canonical schema") from None
    if not values or not all(isinstance(value, str) for value in values):
        raise ValueError("Supplied schema is not a usable canonical schema")
    return values


def _filter_definitions(schema: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return schema-declared fields that the retrieval layer may filter."""
    definitions: dict[str, dict[str, Any]] = {}
    try:
        universal = schema["metadata_fields"]
        types = schema["types"]
    except (KeyError, TypeError):
        raise ValueError("Supplied schema is not a usable canonical schema") from None
    for definition in universal:
        if definition.get("filterable") is True:
            definitions[definition["id"]] = definition
    for note_type in types:
        for definition in note_type["properties"]:
            # A computed progress has no stored value to filter on; Core derives it on read.
            if definition.get("filterable") is True and not property_progress.is_computed(
                definition
            ):
                field_id = definition["id"]
                existing = definitions.get(field_id)
                if existing is not None and (
                    existing.get("value_type") != definition.get("value_type")
                    or existing.get("constraints", {}) != definition.get("constraints", {})
                ):
                    existing_enum = existing.get("constraints", {}).get("enum")
                    incoming_enum = definition.get("constraints", {}).get("enum")
                    if (
                        existing.get("value_type") != "string"
                        or definition.get("value_type") != "string"
                        or not existing_enum
                        or not incoming_enum
                    ):
                        raise ValueError(f"Schema declares conflicting filter field: {field_id!r}")
                    merged = dict(existing)
                    merged["constraints"] = dict(existing["constraints"])
                    merged["constraints"]["enum"] = list(
                        dict.fromkeys([*existing_enum, *incoming_enum])
                    )
                    by_type = dict(existing.get("enum_by_type", {}))
                    prior_types = [
                        item["id"]
                        for item in types
                        if any(prop["id"] == field_id for prop in item["properties"])
                        and item["id"] in by_type
                    ]
                    if not by_type:
                        prior_types = [
                            item["id"]
                            for item in types
                            if any(
                                prop["id"] == field_id and prop is existing
                                for prop in item["properties"]
                            )
                        ]
                        by_type.update({type_id: list(existing_enum) for type_id in prior_types})
                    by_type.update(
                        {
                            item["id"]: list(incoming_enum)
                            for item in types
                            if any(
                                prop["id"] == field_id and prop is definition
                                for prop in item["properties"]
                            )
                        }
                    )
                    merged["enum_by_type"] = by_type
                    definitions[field_id] = merged
                else:
                    definitions[field_id] = definition
    if not definitions:
        raise ValueError("Schema declares no filterable fields")
    return definitions


def _filter_registry(definitions: Mapping[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Serialize filter definitions deterministically for index compatibility checks."""
    return [
        {
            "field": field,
            "value_type": definition["value_type"],
            "constraints": definition.get("constraints", {}),
        }
        for field, definition in sorted(definitions.items())
    ]


def _is_date(value: Any) -> bool:
    """Return whether a value is a normalized ISO calendar date."""
    if not isinstance(value, str) or len(value) != 10:
        return False
    try:
        return date.fromisoformat(value).isoformat() == value
    except ValueError:
        return False


def _is_date_time(value: Any) -> bool:
    """Return whether a value is a timezone-aware ISO date-time."""
    if not isinstance(value, str) or "T" not in value:
        return False
    try:
        return datetime.fromisoformat(value).tzinfo is not None
    except ValueError:
        return False


def _canonical_subtypes(schema: dict[str, Any]) -> set[str]:
    """Return all subtype IDs from their authoritative per-type registries."""
    return {
        subtype["id"]
        for note_type in schema.get("types", [])
        for subtype in note_type.get("subtypes", [])
    }


def _normalize_property_value(
    definition: dict[str, Any], value: Any, *, allow_date_boundary: bool = False
) -> str | int:
    """Validate and normalize one indexed or queried property value.

    Date-times become fixed-width UTC text so SQLite lexical ordering is chronological. Integers
    remain integers for bound query parameters and are stored canonically by SQLite's TEXT column.
    """
    value_type = definition["value_type"]
    constraints = definition.get("constraints", {})
    if value_type == "integer":
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError("Filter value must be an integer")
        if constraints.get("minimum") is not None and value < constraints["minimum"]:
            raise ValueError("Filter value is below the declared minimum")
        if constraints.get("maximum") is not None and value > constraints["maximum"]:
            raise ValueError("Filter value is above the declared maximum")
        return value
    if value_type == "date":
        if not _is_date(value):
            raise ValueError("Filter date value must be YYYY-MM-DD")
        return value
    if value_type in {"string", "array[string]", "note", "array[note]"}:
        if not isinstance(value, str):
            raise ValueError("Filter value must be text")
        if constraints.get("format") != "date-time":
            return value
        if _is_date(value):
            if not allow_date_boundary:
                raise ValueError("Date-only values are valid only for date-time range bounds")
            parsed = datetime.combine(date.fromisoformat(value), time.min, tzinfo=UTC)
        elif _is_date_time(value):
            parsed = datetime.fromisoformat(value).astimezone(UTC)
        else:
            raise ValueError("Filter date-time value must be timezone-aware ISO text")
        return parsed.isoformat(timespec="microseconds").replace("+00:00", "Z")
    raise ValueError(f"Unsupported filter field value type: {value_type!r}")


def _validate_filter_value(
    definition: dict[str, Any], op: str, value: Any
) -> tuple[str | int, ...]:
    """Validate one filter value and return its canonical SQLite text values."""
    value_type = definition["value_type"]
    constraints = definition.get("constraints", {})
    values = value if op == "in" else (value,)
    if op == "in" and (
        isinstance(value, (str, bytes)) or not isinstance(value, Sequence) or not value
    ):
        raise ValueError("Filter 'in' requires a non-empty sequence")
    if op == "contains" and value_type not in {"array[string]", "array[note]"}:
        raise ValueError("Filter 'contains' requires an array field")
    if op != "contains" and value_type in {"array[string]", "array[note]"}:
        raise ValueError("Array fields support only the 'contains' operator")
    result: list[str | int] = []
    for item in values:
        if value_type in {"array[string]", "array[note]"} and (
            not isinstance(item, str) or not item.strip()
        ):
            raise ValueError("Array membership values must be non-empty strings")
        normalized = _normalize_property_value(
            definition, item, allow_date_boundary=op in {"gt", "gte", "lt", "lte"}
        )
        allowed = constraints.get("enum")
        if allowed is not None and normalized not in allowed:
            raise ValueError(
                f"Filter value is outside the declared enum for {definition.get('id', 'field')!r}"
            )
        result.append(normalized)
    return tuple(result)


def _normalize_filters(
    schema: dict[str, Any],
    filters: Sequence[ContextFilter | Mapping[str, Any]],
    note_type: str | None,
    required_tags: Sequence[str],
) -> tuple[tuple[str, str, tuple[str | int, ...]], ...]:
    """Validate convenience and structured filters into safe SQL inputs."""
    definitions = _filter_definitions(schema)
    if isinstance(filters, (str, bytes)) or not isinstance(filters, Sequence):
        raise ValueError("Context filters must be a sequence")
    raw_filters: list[ContextFilter | Mapping[str, Any]] = list(filters)
    if note_type is not None:
        raw_filters.append(ContextFilter("type", "eq", note_type))
    if isinstance(required_tags, (str, bytes)) or not isinstance(required_tags, Sequence):
        raise ValueError("Required tags must be a sequence of canonical tag IDs")
    required_tag_values = tuple(required_tags)
    if not all(isinstance(tag, str) for tag in required_tag_values):
        raise ValueError("Required tags must be a sequence of canonical tag IDs")
    if len(set(required_tag_values)) != len(required_tag_values):
        raise ValueError("Required tags must not contain duplicates")
    raw_filters.extend(ContextFilter("tags", "contains", tag) for tag in required_tag_values)
    requested_types: set[str] = set()
    for raw in raw_filters:
        if isinstance(raw, ContextFilter):
            field, op, value = raw.field, raw.op, raw.value
        elif isinstance(raw, Mapping):
            field, op, value = raw.get("field"), raw.get("op"), raw.get("value")
        else:
            continue
        if field == "type" and op == "eq" and isinstance(value, str):
            requested_types.add(value)
    scoped_type = note_type or (next(iter(requested_types)) if len(requested_types) == 1 else None)
    canonical_types = set(_canonical_values(schema, "types"))
    canonical_subtypes = _canonical_subtypes(schema)
    normalized: list[tuple[str, str, tuple[str | int, ...]]] = []
    for raw in raw_filters:
        if isinstance(raw, ContextFilter):
            field, op, value = raw.field, raw.op, raw.value
        elif isinstance(raw, Mapping):
            field, op, value = raw.get("field"), raw.get("op"), raw.get("value")
        else:
            raise ValueError("Each context filter must be a ContextFilter or mapping")
        if not isinstance(field, str) or field not in definitions:
            raise ValueError(f"Unknown or unsupported context filter field: {field!r}")
        definition = definitions[field]
        if scoped_type is not None and scoped_type in definition.get("enum_by_type", {}):
            definition = dict(definition)
            definition["constraints"] = dict(definition.get("constraints", {}))
            definition["constraints"]["enum"] = definition["enum_by_type"][scoped_type]
        valid_operators = set(supported_filter_operators(definition))
        if not isinstance(op, str) or op not in valid_operators:
            raise ValueError(f"Unsupported operator {op!r} for context field {field!r}")
        values = _validate_filter_value(definition, op, value)
        registry = definition.get("constraints", {}).get("registry")
        if registry == "types" and any(item not in canonical_types for item in values):
            raise ValueError(f"Unknown canonical note type in filter: {values}")
        if registry == "types[].subtypes" and any(
            item not in canonical_subtypes for item in values
        ):
            raise ValueError(f"Unknown canonical subtype in filter: {values}")
        normalized.append((field, op, values))
    return tuple(normalized)


def validate_context_filters(
    schema: dict[str, Any],
    filters: Sequence[ContextFilter | Mapping[str, Any]],
    *,
    note_type: str | None = None,
) -> tuple[tuple[str, str, tuple[str | int, ...]], ...]:
    """Validate RequestPlan-compatible filters with Phase 13's retrieval rules.

    Args:
        schema: Canonical schema defining supported deterministic fields.
        filters: Structured filter objects emitted by a caller.
        note_type: Optional canonical type restriction from the retrieval plan.

    Returns:
        Canonical filter tuples accepted by the Phase 13 retrieval boundary.

    Raises:
        ValueError: If a field, operator, value, or type restriction is unsupported.
    """
    return _normalize_filters(schema, filters, note_type, ())


def find_filtered_note_ids(
    repository: VaultRepository,
    schema: dict[str, Any],
    filters: Sequence[ContextFilter | Mapping[str, Any]],
    *,
    note_type: str | None = None,
    include_managed: bool = False,
) -> frozenset[str]:
    """Return current validated note IDs satisfying deterministic selection filters.

    This is the authoritative-vault counterpart to the context index's filter contract.  It is
    intended for identity-sensitive callers that must restrict candidates without treating ranked
    context retrieval as identity evidence.

    Args:
        repository: Authoritative Markdown vault to inspect.
        schema: Canonical schema defining valid notes and filter semantics.
        filters: Schema-validated deterministic constraints from a selection contract.
        note_type: Optional canonical type restriction applied alongside ``filters``.
        include_managed: Knowledge retrieval includes all active canonical notes.
            Existing ordinary write-target callers keep their original scope.

    Returns:
        Stable IDs of every current valid note that satisfies all restrictions.

    Raises:
        ValueError: If filters or the type restriction are not canonical.
        ContextRetrievalError: If a note cannot safely participate in the selection.
    """
    eligible_types = (
        frozenset(_canonical_values(schema, "types"))
        if include_managed
        else ordinary_type_ids(schema)
    )
    if note_type is not None and note_type not in eligible_types:
        raise ValueError(f"Unknown canonical note type: {note_type!r}")
    normalized_filters = _normalize_filters(schema, filters, note_type, ())
    matching_ids: set[str] = set()
    for path in repository.list_markdown_paths():
        try:
            note = parse_note(repository.read_text(path))
            validate_note(note, schema)
        except (NoteFormatError, NoteValidationError, OSError) as error:
            raise ContextRetrievalError(
                "Cannot safely inspect a note for deterministic target filtering"
            ) from error
        if note.metadata.get("type") not in eligible_types:
            continue
        if note.metadata.get("deleted") is not True and _metadata_matches_filters(
            note.metadata, normalized_filters, _filter_definitions(schema)
        ):
            note_id = note.metadata["id"]
            assert isinstance(note_id, str)
            matching_ids.add(note_id)
    return frozenset(matching_ids)


def _metadata_matches_filters(
    metadata: Mapping[str, Any],
    filters: tuple[tuple[str, str, tuple[str | int, ...]], ...],
    definitions: Mapping[str, dict[str, Any]],
) -> bool:
    """Return whether validated metadata satisfies normalized deterministic filters."""
    for field, op, expected in filters:
        actual = metadata.get(field)
        if actual is None:
            return False
        definition = definitions[field]
        if op == "contains":
            if not isinstance(actual, list) or expected[0] not in actual:
                return False
            continue
        try:
            actual = _normalize_property_value(definition, actual)
        except ValueError:
            return False
        if op == "in":
            if actual not in expected:
                return False
        elif op == "eq" and actual != expected[0]:
            return False
        elif op == "gt" and not actual > expected[0]:
            return False
        elif op == "gte" and not actual >= expected[0]:
            return False
        elif op == "lt" and not actual < expected[0]:
            return False
        elif op == "lte" and not actual <= expected[0]:
            return False
    return True


def query_readonly_sql(
    path: Path,
    sql: str,
    parameters: Mapping[str, Any] | Sequence[Any] = (),
    *,
    row_limit: int | None = None,
    progress: Callable[[], Callable[[str, str], int | None]] | None = None,
) -> dict[str, Any]:
    """Run SQL through Odyssey's existing read-only SQLite authorizer for any isolated DB.

    ``progress`` makes ``odyssey_progress(note_id, property_id)`` available: Core's declared
    progress computed on read (property_progress), from one snapshot built on first use; NULL
    when it is not computable, a cycle or not declared. Nothing is stored in the database.
    """
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        if progress is not None:
            snapshot: list[Callable[[str, str], int | None]] = []

            def progress_value(note_id: object, field_id: object) -> int | None:
                if not isinstance(note_id, str) or not isinstance(field_id, str):
                    return None
                if not snapshot:
                    snapshot.append(progress())
                return snapshot[0](note_id, field_id)

            connection.create_function("odyssey_progress", 2, progress_value)
        if isinstance(parameters, Mapping) and "insights_timezone" in parameters:
            workspace_zone = ZoneInfo(str(parameters["insights_timezone"]))

            def local_date(value: object, _timezone: object) -> str | None:
                if not isinstance(value, str):
                    return None
                try:
                    instant = datetime.fromisoformat(value.replace("Z", "+00:00"))
                except ValueError:
                    return None
                if instant.tzinfo is None:
                    instant = instant.replace(tzinfo=UTC)
                return instant.astimezone(workspace_zone).date().isoformat()

            connection.create_function("odyssey_local_date", 2, local_date, deterministic=True)
        connection.execute("PRAGMA query_only = ON")
        connection.execute("PRAGMA trusted_schema = OFF")
        # Native SQLite authorization is a storage/permission boundary, not a
        # semantic SQL parser. No ATTACH, writes, extensions or filesystem access.
        read_actions = {
            sqlite3.SQLITE_SELECT,
            sqlite3.SQLITE_READ,
            sqlite3.SQLITE_FUNCTION,
            sqlite3.SQLITE_RECURSIVE,
        }

        def authorize(action, arg1, arg2, database, source):
            if action not in read_actions:
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_READ and (
                database not in (None, "main") or (arg1 or "").casefold() == INVENTORY_TABLE
            ):
                return sqlite3.SQLITE_DENY
            if action == sqlite3.SQLITE_FUNCTION and (arg2 or "").lower() in {
                "load_extension",
                "readfile",
                "writefile",
                "fts3_tokenizer",
            }:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        connection.set_authorizer(authorize)
        # Operational interruption of runaway queries, not a member/row limit.
        deadline = monotonic() + 30
        connection.set_progress_handler(lambda: int(monotonic() > deadline), 1000)
        cursor = connection.execute(sql, parameters)
        if row_limit is not None and (
            not isinstance(row_limit, int) or isinstance(row_limit, bool) or row_limit < 1
        ):
            raise ValueError("row_limit must be a positive integer")
        rows = cursor.fetchmany(row_limit + 1) if row_limit is not None else cursor.fetchall()
        if row_limit is not None and len(rows) > row_limit:
            raise ContextIndexError("Read-only query exceeds the chart result limit")
    return {
        "columns": [column[0] for column in cursor.description],
        "rows": [
            [{"blob_hex": value.hex()} if isinstance(value, bytes) else value for value in row]
            for row in rows
        ],
    }


class ContextIndex:
    """Own one disposable SQLite file containing atomic-note context embeddings."""

    def __init__(self, path: Path):
        if not isinstance(path, Path):
            raise TypeError("Context index path must be a pathlib.Path")
        self.path = path
        # Declared progress for read-only SQL (attach_progress); none until Notes attaches it.
        self._progress: Callable[[], Callable[[str, str], int | None]] | None = None
        self._progress_declared: Callable[[], Sequence[str]] = tuple
        self._migrate_query_indexes()

    def attach_progress(
        self,
        reader: Callable[[], Callable[[str, str], int | None]],
        declared: Callable[[], Sequence[str]],
    ) -> None:
        """Offer Core's computed progress to read-only SQL as ``odyssey_progress`` (not stored)."""
        self._progress = reader
        self._progress_declared = declared

    def _migrate_query_indexes(self) -> None:
        """Idempotently add measured indexes to an existing valid derived index."""
        if not self.path.is_file():
            return
        try:
            with closing(open_index_writer(self.path)) as connection:
                connection.execute("BEGIN IMMEDIATE")
                metadata = dict(connection.execute("SELECT key, value FROM metadata"))
                if any(metadata.get(key) != value for key, value in _INDEX_MARKERS.items()):
                    connection.rollback()
                    return
                for statement in _CONTEXT_QUERY_INDEXES:
                    connection.execute(statement)
                connection.commit()
        except sqlite3.Error as error:
            try:
                connection.rollback()
            except (UnboundLocalError, sqlite3.Error):
                pass
            raise ContextIndexError("Unable to migrate context query indexes") from error

    def sql_schema(self) -> list[dict[str, str]]:
        """Describe the actual knowledge tables, not a separately maintained SQL catalog."""
        with closing(
            sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)
        ) as connection:
            tables = [
                {"name": name, "sql": sql}
                for name, sql in connection.execute(
                    "SELECT name, sql FROM sqlite_schema WHERE type = 'table' AND name != ? ORDER BY name",
                    (INVENTORY_TABLE,),
                )
            ]
        declared = list(self._progress_declared()) if self._progress is not None else []
        if declared:
            tables.append(
                {
                    "name": "odyssey_progress",
                    "sql": (
                        "-- Read-only SQL function, not a table: odyssey_progress(note_id, "
                        "property_id) returns the integer percentage 0-100 that Core computes "
                        "on read from the schema's progress declaration, or NULL when it has no "
                        "base, depends on itself or is not declared for that note's type. It "
                        "is never stored in any table. It is the progress the note shows; "
                        "recomputing it from related notes would miss its declared sources. "
                        "property_id is the property's own id "
                        "exactly as quoted here, without the type: " + ", ".join(declared) + "."
                    ),
                }
            )
        return tables

    def query_sql(
        self,
        sql: str,
        parameters: Mapping[str, Any] | Sequence[Any] = (),
        *,
        row_limit: int | None = None,
    ) -> dict[str, Any]:
        """Execute through the shared read-only SQLite boundary."""
        return query_readonly_sql(
            self.path, sql, parameters, row_limit=row_limit, progress=self._progress
        )

    def rebuild(
        self,
        repository: VaultRepository,
        schema: dict[str, Any],
        embedder: TextEmbedder,
    ) -> int:
        """Rebuild the complete derived index from authoritative Markdown."""
        return self._update_index(repository, schema, embedder)

    def _update_index(
        self,
        repository: VaultRepository,
        schema: dict[str, Any],
        embedder: TextEmbedder,
        *,
        note_ids: Sequence[str] | None = None,
    ) -> int:
        """Atomically rebuild context embeddings from every valid authoritative note.

        Args:
            repository: Authoritative Markdown vault access.
            schema: Canonical schema used to validate every note.
            embedder: Local embedding implementation.

        Returns:
            Number of indexed notes.

        Raises:
            ContextIndexError: If source notes, IDs, vectors, or derived storage are unsafe.
        """
        canonical_types = _canonical_values(schema, "types")
        canonical_tags = _canonical_values(schema, "tags")
        canonical_subtypes = tuple(sorted(_canonical_subtypes(schema)))
        filter_definitions = _filter_definitions(schema)
        if repository.contains_filesystem_path(self.path):
            raise ContextIndexError("Context index must be stored outside the Markdown vault")
        try:
            with refresh_phase("snapshot"):
                snapshot = source_snapshot(repository, schema, self.path, note_ids)
            with refresh_phase("relations"):
                relationship_projector = RelationshipEvidenceProjector.from_source_snapshot(
                    repository, schema, snapshot.notes
                )
        except SourceInventoryError as error:
            raise ContextIndexError(str(error)) from error
        except RelationshipEvidenceError as error:
            raise ContextIndexError("Cannot safely project relationship evidence") from error
        projected: list[tuple[str, str, str, str, str, tuple[str, ...], str]] = []
        note_projections: list[tuple[str, str, str, str, str, str]] = []
        incoming_rows: list[tuple[str, str, str, str, str]] = []
        bodies: dict[str, str] = {}
        canonical_by_id = {
            str(note.metadata["id"]): (path, note)
            for path, note, _source_hash in snapshot.notes
            if note.metadata.get("deleted") is not True
        }
        properties: list[tuple[str, str, str | int, str]] = []
        seen_ids: set[str] = set()
        for path, note, source_hash in snapshot.notes:
            note_id = cast(str, note.metadata["id"])
            if note_id in seen_ids:
                raise ContextIndexError(f"Cannot safely index duplicate note ID: {note_id}")
            seen_ids.add(note_id)
            if note.metadata.get("deleted") is True:
                continue
            note_tags = tuple(cast(list[str], note.metadata.get("tags", [])))
            created_at = _normalize_property_value(
                {"value_type": "string", "constraints": {"format": "date-time"}},
                note.metadata["created_at"],
            )
            updated_at = _normalize_property_value(
                {"value_type": "string", "constraints": {"format": "date-time"}},
                note.metadata["updated_at"],
            )
            assert isinstance(created_at, str) and isinstance(updated_at, str)
            aliases = tuple(cast(list[str], note.metadata.get("aliases", [])))
            relationship_projection = relationship_projector.project_entity_evidence_candidates(
                note_id
            )
            incoming_snippets = (
                project_incoming_retrieval_evidence(relationship_projection)
                if relationship_projection is not None
                else ()
            )
            retrieval_text = build_context_retrieval_text(note, path)
            incoming_rows.extend(
                (
                    note_id,
                    item.evidence.fact.source.id,
                    item.evidence.fact.source.path,
                    item.evidence.fact.locator,
                    item.retrieval_text,
                )
                for item in incoming_snippets
            )
            incoming_evidence = tuple(item.retrieval_text for item in incoming_snippets)
            lexical_text = " ".join(
                (
                    cast(str, note.metadata["name"]),
                    *aliases,
                    *note_tags,
                    retrieval_text,
                    *incoming_evidence,
                )
            ).casefold()
            projected.append(
                (
                    note_id,
                    path,
                    cast(str, note.metadata["type"]),
                    cast(str, note.metadata["name"]),
                    source_hash,
                    note_tags,
                    retrieval_text,
                )
            )
            note_projections.append(
                (
                    note_id,
                    created_at,
                    updated_at,
                    json.dumps(aliases, ensure_ascii=False),
                    lexical_text,
                    _humanize_wikilinks(note.content),
                )
            )
            bodies[note_id] = note.content
            note_type_definition = next(
                row for row in schema["types"] if row["id"] == note.metadata["type"]
            )
            for field, definition in filter_definitions.items():
                value = note.metadata.get(
                    field, note.metadata.get("tags") if field == "tags" else None
                )
                if value is None:
                    continue
                values = value if isinstance(value, list) else [value]
                properties.extend(
                    (
                        note_id,
                        field,
                        _normalize_property_value(definition, item),
                        definition["value_type"],
                    )
                    for item in values
                )
            for definition in note_type_definition["properties"]:
                field = definition["id"]
                if (
                    definition.get("value_type") not in {"note", "array[note]"}
                    or field in filter_definitions
                ):
                    continue
                value = note.metadata.get(field)
                if value is None:
                    continue
                values = value if isinstance(value, list) else [value]
                properties.extend(
                    (note_id, field, str(item), definition["value_type"]) for item in values
                )
        links: list[tuple[str, str, str, str, int, str]] = []
        for source_id, body in bodies.items():
            occurrences: dict[tuple[str, str, str], int] = {}
            for target, label in extract_wikilink_targets(body):
                identity = relationship_projector.resolve_literal_target(target)
                target_id = identity.id if identity is not None else None
                if target_id is not None:
                    key = (target_id, target, label)
                    occurrences[key] = occurrences.get(key, 0) + 1
            try:
                atomic_facts = parse_atomic_facts(body)
            except AtomicFactError as error:
                raise ContextIndexError("Cannot project malformed atomic fact metadata") from error
            for fact in atomic_facts:
                inline_ids = set()
                for target, _label in extract_wikilink_targets(fact.text):
                    identity = relationship_projector.resolve_literal_target(target)
                    if identity is not None:
                        inline_ids.add(identity.id)
                for reference in fact.references:
                    target_id = reference.target_id
                    target_record = (
                        canonical_by_id.get(target_id) if target_id is not None else None
                    )
                    if target_record is None or target_id == source_id or target_id in inline_ids:
                        continue
                    target_path, target_note = target_record
                    label = reference.mention or str(target_note.metadata["name"])
                    key = (target_id, target_path.removesuffix(".md"), label)
                    occurrences[key] = occurrences.get(key, 0) + 1
            for (target_id, target, label), count in occurrences.items():
                context = _humanize_wikilinks(body).strip().replace("\n", " ")[:320]
                links.append((source_id, target_id, target, label, count, context))
        if note_ids is not None:
            try:
                _refresh_index_rows(
                    self.path,
                    embedder,
                    note_ids,
                    {
                        **_INDEX_MARKERS,
                        "model_name": embedder.model_name,
                        "model_version": embedder.model_version,
                        "schema_digest": schema_digest(schema),
                        "canonical_types": json.dumps(canonical_types),
                        "canonical_tags": json.dumps(canonical_tags),
                        "canonical_subtypes": json.dumps(canonical_subtypes),
                        "filter_definitions": json.dumps(
                            _filter_registry(filter_definitions), sort_keys=True
                        ),
                    },
                    [(*item[:5], json.dumps(item[5])) for item in projected],
                    [item[6] for item in projected],
                    incoming_rows,
                    (
                        (
                            "properties",
                            ("note_id",),
                            [(n, f, str(v), t) for n, f, v, t in properties],
                        ),
                        ("note_projection", ("note_id",), note_projections),
                        ("note_links", ("source_id", "target_id", "target_text", "label"), links),
                        (INVENTORY_TABLE, ("path",), snapshot.rows),
                    ),
                    verify_source=lambda: snapshot.verify_current(repository),
                )
            except SemanticIndexError as error:
                raise ContextIndexError(str(error)) from error
            return len(projected)

        vectors = list(
            embedder.embed_documents(
                [item[6] for item in projected] + [item[4] for item in incoming_rows]
            )
        )
        if len(vectors) != len(projected) + len(incoming_rows):
            raise ContextIndexError("Embedding runtime returned the wrong number of vectors")
        normalized = [_normalized_vector(vector) for vector in vectors]
        dimensions = {len(vector) for vector in normalized}
        if len(dimensions) > 1:
            raise ContextIndexError("Embedding runtime returned inconsistent dimensions")
        dimension = dimensions.pop() if dimensions else 0
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent
        )
        os.close(descriptor)
        temporary = Path(temporary_name)
        try:
            with sqlite3.connect(temporary) as connection:
                # Scratch file: discarded on failure, synced or copied durably on install.
                connection.execute("PRAGMA synchronous=OFF")
                connection.executescript("""
                    CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
                    CREATE TABLE notes (
                        id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, type TEXT NOT NULL,
                        primary_name TEXT NOT NULL, source_hash TEXT NOT NULL, tags TEXT NOT NULL,
                        embedding BLOB NOT NULL
                    );
                    CREATE TABLE properties (
                        note_id TEXT NOT NULL,
                        field TEXT NOT NULL,
                        value TEXT NOT NULL,
                        value_type TEXT NOT NULL,
                        FOREIGN KEY(note_id) REFERENCES notes(id)
                    );
                    CREATE TABLE note_projection (
                        note_id TEXT PRIMARY KEY REFERENCES notes(id),
                        created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                        aliases TEXT NOT NULL, lexical_text TEXT NOT NULL, body_text TEXT NOT NULL
                    );
                    CREATE TABLE note_links (
                        source_id TEXT NOT NULL REFERENCES notes(id),
                        target_id TEXT NOT NULL REFERENCES notes(id),
                        target_text TEXT NOT NULL, label TEXT NOT NULL,
                        occurrence_count INTEGER NOT NULL CHECK(occurrence_count > 0),
                        context TEXT NOT NULL,
                        PRIMARY KEY(source_id, target_id, target_text, label)
                    );
                    CREATE TABLE incoming_evidence (
                        target_id TEXT NOT NULL REFERENCES notes(id),
                        source_id TEXT NOT NULL,
                        source_path TEXT NOT NULL,
                        locator TEXT NOT NULL,
                        text TEXT NOT NULL,
                        embedding BLOB NOT NULL,
                        PRIMARY KEY(target_id, source_id, locator)
                    );
                """)
                connection.execute(INVENTORY_DDL)
                connection.executemany(
                    "INSERT INTO vault_inventory VALUES (?, ?, ?, ?, ?, ?, ?)", snapshot.rows
                )
                connection.executemany(
                    "INSERT INTO metadata(key, value) VALUES (?, ?)",
                    (
                        *_INDEX_MARKERS.items(),
                        ("schema_digest", schema_digest(schema)),
                        ("model_name", embedder.model_name),
                        ("model_version", embedder.model_version),
                        ("dimension", str(dimension)),
                        ("canonical_types", json.dumps(canonical_types)),
                        ("canonical_tags", json.dumps(canonical_tags)),
                        ("canonical_subtypes", json.dumps(canonical_subtypes)),
                        (
                            "filter_definitions",
                            json.dumps(_filter_registry(filter_definitions), sort_keys=True),
                        ),
                    ),
                )
                connection.executemany(
                    "INSERT INTO notes VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [
                        (
                            item[0],
                            item[1],
                            item[2],
                            item[3],
                            item[4],
                            json.dumps(item[5]),
                            _vector_blob(vector),
                        )
                        for item, vector in zip(
                            projected, normalized[: len(projected)], strict=True
                        )
                    ],
                )
                connection.executemany(
                    "INSERT INTO properties(note_id, field, value, value_type) VALUES (?, ?, ?, ?)",
                    properties,
                )
                connection.executemany(
                    "INSERT INTO note_projection VALUES (?, ?, ?, ?, ?, ?)", note_projections
                )
                connection.executemany(
                    "INSERT INTO incoming_evidence VALUES (?, ?, ?, ?, ?, ?)",
                    [
                        (*item, _vector_blob(vector))
                        for item, vector in zip(
                            incoming_rows, normalized[len(projected) :], strict=True
                        )
                    ],
                )
                connection.executemany("INSERT INTO note_links VALUES (?, ?, ?, ?, ?, ?)", links)
                for statement in _CONTEXT_QUERY_INDEXES:
                    connection.execute(statement)
                seal_index_content(connection)
            snapshot.verify_current(repository)
            install_index(temporary, self.path)
        except (OSError, sqlite3.Error, SourceInventoryError) as error:
            raise ContextIndexError("Unable to rebuild context index") from error
        finally:
            temporary.unlink(missing_ok=True)
        return len(projected)

    def refresh_notes(
        self,
        repository: VaultRepository,
        schema: dict[str, Any],
        embedder: TextEmbedder,
        *,
        note_ids: Sequence[str],
    ) -> int:
        """Incrementally update affected rows, SQL properties and resolved link evidence."""
        return self._update_index(repository, schema, embedder, note_ids=note_ids)

    def delete(self) -> None:
        """Delete this file only after verifying its context-index markers."""
        if not self.path.exists():
            return
        try:
            with sqlite3.connect(f"file:{self.path}?mode=ro", uri=True) as connection:
                metadata = dict(connection.execute("SELECT key, value FROM metadata"))
            if any(metadata.get(key) != value for key, value in _INDEX_MARKERS.items()):
                raise ContextIndexError("Refusing to delete an unverified context index")
            self.path.unlink(missing_ok=True)
            remove_sidecars(self.path)
        except ContextIndexError:
            raise
        except (OSError, sqlite3.Error) as error:
            raise ContextIndexError("Refusing to delete an unverified context index") from error

    def find_candidates(
        self,
        schema: dict[str, Any],
        embedder: TextEmbedder,
        query: str,
        *,
        limit: int,
        type: str | None = None,
        required_tags: Sequence[str] = (),
        filters: Sequence[ContextFilter | Mapping[str, Any]] = (),
        allowed_note_ids: frozenset[str] | None = None,
    ) -> tuple[_ContextCandidate, ...]:
        """Return deterministic ranking candidates after exact type/tag filtering."""
        if not isinstance(query, str) or not query.strip():
            raise ValueError("Context query must not be empty")
        if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
            raise ValueError("Context limit must be a positive integer")
        if type is not None and type not in _canonical_values(schema, "types"):
            raise ValueError(f"Unknown canonical note type: {type!r}")
        filter_definitions = _filter_definitions(schema)
        normalized_filters = _normalize_filters(schema, filters, type, required_tags)
        try:
            with sqlite3.connect(f"file:{self.path}?mode=ro", uri=True) as connection:
                metadata = dict(connection.execute("SELECT key, value FROM metadata"))
                if any(metadata.get(key) != value for key, value in _INDEX_MARKERS.items()):
                    raise ContextIndexError("Context index markers are incompatible")
                try:
                    stored_types = tuple(sorted(json.loads(metadata["canonical_types"])))
                    json.loads(metadata["canonical_tags"])
                    stored_subtypes = tuple(sorted(json.loads(metadata["canonical_subtypes"])))
                except (KeyError, TypeError, json.JSONDecodeError) as error:
                    raise ContextIndexError(
                        "Context index is incompatible or stale; rebuild is required"
                    ) from error
                current_types = _canonical_values(schema, "types")
                current_subtypes = tuple(sorted(_canonical_subtypes(schema)))
                if stored_types != current_types or stored_subtypes != current_subtypes:
                    raise ContextIndexError(
                        "Context index is incompatible or stale with the canonical type/tag/"
                        "subtype registries; rebuild is required"
                    )
                stored_filter_definitions = json.loads(metadata["filter_definitions"])
                current_filter_definitions = _filter_registry(_filter_definitions(schema))
                if stored_filter_definitions != current_filter_definitions:
                    raise ContextIndexError(
                        "Context index is incompatible or stale with the schema filter registry; "
                        "rebuild is required"
                    )
                if (
                    metadata["model_name"] != embedder.model_name
                    or metadata["model_version"] != embedder.model_version
                ):
                    raise ContextIndexError(
                        "Context index embedding model does not match query model"
                    )
                try:
                    dimension = int(metadata["dimension"])
                except (KeyError, TypeError, ValueError) as error:
                    raise ContextIndexError(
                        "Context index has invalid embedding dimension metadata"
                    ) from error
                if dimension == 0:
                    return ()
                vector_values = list(embedder.embed_queries([f"Query: {query.strip()}"]))
                if len(vector_values) != 1:
                    raise ContextIndexError(
                        "Embedding runtime returned the wrong number of vectors"
                    )
                query_vector = _normalized_vector(vector_values[0])
                if len(query_vector) != dimension:
                    raise ContextIndexError(
                        "Query embedding dimension does not match context index"
                    )
                clauses: list[str] = []
                parameters: list[Any] = []
                for field, op, values in normalized_filters:
                    definition = filter_definitions[field]
                    value_expression = (
                        "CAST(p.value AS INTEGER)"
                        if definition["value_type"] == "integer"
                        else "p.value"
                    )
                    if op == "in":
                        placeholders = ", ".join("?" for _ in values)
                        value_clause = f"{value_expression} IN ({placeholders})"
                    else:
                        sql_operator = {
                            "eq": "=",
                            "contains": "=",
                            "gt": ">",
                            "gte": ">=",
                            "lt": "<",
                            "lte": "<=",
                        }[op]
                        value_clause = f"{value_expression} {sql_operator} ?"
                    clauses.append(
                        "EXISTS (SELECT 1 FROM properties p "
                        "WHERE p.note_id = n.id AND p.field = ? AND p.value_type = ? AND "
                        + value_clause
                        + ")"
                    )
                    parameters.extend([field, definition["value_type"], *values])
                where = " WHERE " + " AND ".join(clauses) if clauses else ""
                rows = connection.execute(
                    "SELECT n.id, n.path, n.type, n.primary_name, n.source_hash, n.tags, n.embedding "
                    "FROM notes n" + where,
                    parameters,
                )
                candidates = []
                for (
                    note_id,
                    path,
                    note_type,
                    primary_name,
                    source_hash,
                    _encoded_tags,
                    blob,
                ) in rows:
                    if allowed_note_ids is not None and note_id not in allowed_note_ids:
                        continue
                    vector = _blob_vector(blob)
                    if len(vector) != dimension:
                        raise ContextIndexError("Stored embedding dimension is inconsistent")
                    candidates.append(
                        _ContextCandidate(
                            note_id,
                            path,
                            note_type,
                            primary_name,
                            source_hash,
                            sum(
                                left * right
                                for left, right in zip(vector, query_vector, strict=True)
                            ),
                        )
                    )
                candidate_positions = {item.id: index for index, item in enumerate(candidates)}
                if candidate_positions:
                    evidence_rows = connection.execute(
                        "SELECT target_id, embedding FROM incoming_evidence"
                    )
                    for note_id, blob in evidence_rows:
                        position = candidate_positions.get(note_id)
                        if position is None:
                            continue
                        vector = _blob_vector(blob)
                        if len(vector) != dimension:
                            raise ContextIndexError(
                                "Stored incoming evidence dimension is inconsistent"
                            )
                        similarity = sum(
                            left * right for left, right in zip(vector, query_vector, strict=True)
                        )
                        current = candidates[position]
                        if similarity > current.similarity:
                            candidates[position] = _ContextCandidate(
                                current.id,
                                current.path,
                                current.type,
                                current.primary_name,
                                current.source_hash,
                                similarity,
                            )
        # JSONDecodeError is a ValueError subclass, so translate it before preserving
        # caller-facing validation errors raised by query/filter/domain checks.
        except json.JSONDecodeError as error:
            raise ContextIndexError("Unable to read a compatible context index") from error
        except ValueError:
            raise
        except (OSError, sqlite3.Error, KeyError, TypeError) as error:
            raise ContextIndexError("Unable to read a compatible context index") from error
        candidates.sort(
            key=lambda item: (-item.similarity, item.primary_name.casefold(), item.path, item.id)
        )
        return tuple(candidates[:limit])


def _context_terms(value: str) -> frozenset[str]:
    """Return language-agnostic visible tokens useful for deterministic relevance ordering."""
    return frozenset(
        token.casefold() for token in _CONTEXT_TOKEN_PATTERN.findall(value) if len(token) > 1
    )


def _relationship_relevance(
    query: str,
    evidence: tuple[tuple[RelationshipEvidence, str, str], ...],
    embedder: TextEmbedder,
) -> tuple[_RelatedEvidenceCandidate, ...]:
    """Rank current one-hop fact snippets locally without making relationship authority derived.

    Entity-name terms are excluded from the lexical signal because every candidate already links
    the selected entity. This lets the request's remaining wording distinguish, for example, a
    school fact from an unrelated mention of the same person. Local embedding similarity supplies
    a language-independent tie-breaker and semantic fallback; it never resolves identity or
    authorizes a candidate.
    """
    if not evidence:
        return ()
    query_terms = _context_terms(query)
    lexical_scores = tuple(
        len((query_terms - _context_terms(target_name)) & _context_terms(item.fact.text))
        for item, _target_id, target_name in evidence
    )
    query_vector = _normalized_vector(embedder.embed_queries([f"Query: {query}"])[0])
    fact_vectors = tuple(
        _normalized_vector(vector)
        for vector in embedder.embed_documents(
            [item.fact.text for item, _target_id, _target_name in evidence]
        )
    )
    if len(fact_vectors) != len(evidence):
        raise ContextRetrievalError("Relationship evidence ranking returned an invalid result")
    if any(len(vector) != len(query_vector) for vector in fact_vectors):
        raise ContextRetrievalError("Relationship evidence ranking dimension mismatch")
    candidates = tuple(
        _RelatedEvidenceCandidate(
            item,
            target_id,
            target_name,
            lexical_scores[index],
            sum(
                left * right for left, right in zip(query_vector, fact_vectors[index], strict=True)
            ),
        )
        for index, (item, target_id, target_name) in enumerate(evidence)
    )
    return tuple(
        sorted(
            candidates,
            key=lambda item: (
                -item.lexical_relevance,
                -item.similarity,
                item.evidence.direction.value,
                item.evidence.fact.source.path,
                item.evidence.fact.locator,
                item.target_id,
            ),
        )
    )


def _related_context_items(
    repository: VaultRepository,
    schema: dict[str, Any],
    embedder: TextEmbedder,
    query: str,
    items: Sequence[ContextItem],
    *,
    limit: int,
    projector: RelationshipEvidenceProjector | None = None,
) -> tuple[RelatedContextItem, ...]:
    """Project and locally rank source-provenanced one-hop facts for selected entities.

    The projector deliberately scans current canonical Markdown rather than trusting the derived
    link index. It returns every structurally valid candidate; this layer applies only the existing
    explicit final-context budget after relevance ordering.
    """
    if not items:
        return ()
    if projector is None:
        projector = RelationshipEvidenceProjector.from_current_markdown(repository, schema)
    evidence: list[tuple[RelationshipEvidence, str, str]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for item in items:
        projection = projector.project_entity_evidence_candidates(item.id)
        if projection is None:
            continue
        for candidate in (*projection.incoming, *projection.outgoing):
            if candidate.target is None:
                continue
            key = (
                candidate.direction.value,
                projection.entity.id,
                candidate.fact.source.id,
                candidate.fact.locator,
            )
            if key not in seen:
                seen.add(key)
                evidence.append((candidate, projection.entity.id, projection.entity.name))
    ranked = _relationship_relevance(query, tuple(evidence), embedder)
    return tuple(
        RelatedContextItem(
            id="related-"
            + hashlib.sha256(
                (
                    candidate.evidence.direction.value
                    + "\0"
                    + candidate.target_id
                    + "\0"
                    + candidate.evidence.fact.locator
                ).encode("utf-8")
            ).hexdigest(),
            target_id=candidate.target_id,
            target_name=candidate.target_name,
            direction=candidate.evidence.direction.value,
            source_id=candidate.evidence.fact.source.id,
            source_path=candidate.evidence.fact.source.path,
            source_name=candidate.evidence.fact.source.name,
            source_type=candidate.evidence.fact.source.type,
            content=candidate.evidence.fact.text,
            similarity=candidate.similarity,
        )
        for candidate in ranked[:limit]
    )


def get_context(
    repository: VaultRepository,
    schema: dict[str, Any],
    context_index: ContextIndex | None,
    embedder: TextEmbedder,
    *,
    query: str,
    limit: int,
    type: str | None = None,
    required_tags: Sequence[str] = (),
    filters: Sequence[ContextFilter | Mapping[str, Any]] = (),
    allowed_note_ids: frozenset[str] | None = None,
    resolved_note_ids: Sequence[str] | None = None,
) -> ContextPackage:
    """Retrieve ranked, authoritative atomic notes for an interpreted knowledge query.

    Args:
        repository: Authoritative Markdown vault.
        schema: Canonical note schema.
        context_index: Rebuildable derived context index.
        embedder: Local embedding implementation matching the index.
        query: Already-interpreted non-empty retrieval need.
        limit: Explicit positive context budget.
        type: Optional exact canonical note type filter.
        required_tags: Optional controlled tags; every tag must be present.
        filters: Optional schema-declared structured constraints. Each filter is a
            ``ContextFilter`` or mapping with ``field``, ``op``, and ``value`` keys.
        allowed_note_ids: Optional authoritative stable-ID restriction applied before ranking.
        resolved_note_ids: Already selected stable IDs; load these directly without another
            candidate search or global property filters. The context index is not needed.

    Returns:
        Immutable package containing current validated note content and provenance.

    Raises:
        ContextRetrievalError: If a selected candidate is stale, invalid, or mismatched.
        ValueError: If query or filters are invalid.
    """
    projector = None
    if resolved_note_ids is not None:
        projector = RelationshipEvidenceProjector.from_current_markdown(repository, schema)
        identities = {item.id: item for item in projector.all_identities()}
        candidates = []
        for note_id in dict.fromkeys(resolved_note_ids):
            identity = identities.get(note_id)
            if identity is None:
                raise ContextRetrievalError("Selected Atlas identity is no longer active")
            # A resolved identity is not a new similarity decision.
            candidates.append(
                _ContextCandidate(
                    identity.id,
                    identity.path,
                    identity.type,
                    identity.name,
                    identity.source_hash,
                    0.0,
                )
            )
    else:
        candidates = context_index.find_candidates(
            schema,
            embedder,
            query,
            limit=limit,
            type=type,
            required_tags=required_tags,
            filters=filters,
            allowed_note_ids=allowed_note_ids,
        )
    items: list[ContextItem] = []
    for candidate in candidates:
        try:
            raw = repository.read_text(candidate.path)
        except OSError as error:
            raise ContextRetrievalError(f"Unable to load indexed note: {candidate.path}") from error
        if hashlib.sha256(raw.encode("utf-8")).hexdigest() != candidate.source_hash:
            try:
                current = parse_note(raw)
                validate_note(current, schema)
            except (NoteFormatError, NoteValidationError):
                raise ContextRetrievalError(
                    f"Context index is stale for selected note: {candidate.path}"
                ) from None
            if current.metadata.get("deleted") is True:
                continue
            raise ContextRetrievalError(
                f"Context index is stale for selected note: {candidate.path}"
            )
        try:
            note = parse_note(raw)
            validate_note(note, schema)
        except (NoteFormatError, NoteValidationError) as error:
            raise ContextRetrievalError(
                f"Selected note is no longer valid: {candidate.path}"
            ) from error
        if note.metadata.get("deleted") is True:
            continue
        if (note.metadata.get("id"), note.metadata.get("type")) != (candidate.id, candidate.type):
            raise ContextRetrievalError(
                f"Indexed note identity disagrees with source: {candidate.path}"
            )
        metadata = {
            key: value
            for key, value in note.metadata.items()
            if key not in _TECHNICAL_METADATA | {"type", "tags"}
        }
        tags = tuple(cast(list[str], note.metadata.get("tags", [])))
        items.append(
            ContextItem(
                candidate.id,
                candidate.path,
                candidate.primary_name,
                candidate.type,
                tags,
                MappingProxyType(metadata),
                note.content,
                candidate.similarity,
            )
        )
    related_items = _related_context_items(
        repository, schema, embedder, query.strip(), items, limit=limit, projector=projector
    )
    return ContextPackage(query=query.strip(), items=tuple(items), related_items=related_items)
