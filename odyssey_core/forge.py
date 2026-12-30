"""Durable, actor-scoped schema design drafts for the Forge workspace."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from typing import Any

from odyssey_core.filtering import supported_filter_operators
from odyssey_core.planner_capabilities import build_planner_capabilities, build_write_capabilities
from odyssey_core.schema_types import ordinary_type_definitions
from scripts.validate_note_schema import SchemaValidationError, validate_schema


class ForgeError(ValueError):
    """A Forge draft is stale, out of scope, or unavailable."""


class ForgeDraftRepository:
    """Persist one explicit draft per actor/workspace with optimistic revisions."""

    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS forge_drafts (
                    workspace TEXT NOT NULL, actor TEXT NOT NULL, draft_id TEXT NOT NULL,
                    base_revision TEXT NOT NULL, scope TEXT NOT NULL, document TEXT NOT NULL,
                    revision INTEGER NOT NULL, approved_revision INTEGER, approved_by TEXT,
                    published_revision INTEGER, history TEXT NOT NULL,
                    PRIMARY KEY(workspace, actor, draft_id))"""
            )
            columns = {row[1] for row in db.execute("PRAGMA table_info(forge_drafts)")}
            if "published_revision" not in columns:
                db.execute("ALTER TABLE forge_drafts ADD COLUMN published_revision INTEGER")
            if "base_document" not in columns:
                # The schema the draft started from; drafts created before it fall back to their
                # own document.
                db.execute("ALTER TABLE forge_drafts ADD COLUMN base_document TEXT")

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=10, isolation_level="IMMEDIATE")
        db.row_factory = sqlite3.Row
        return db

    def create(
        self,
        workspace: str,
        actor: str,
        draft_id: str,
        schema: Mapping[str, Any],
        scope: Mapping[str, Any],
    ) -> dict[str, Any]:
        if not all(isinstance(value, str) and value for value in (workspace, actor, draft_id)):
            raise ForgeError("invalid draft identity")
        document = _json(dict(schema))
        revision = _fingerprint(document)
        with self._connect() as db:
            try:
                db.execute(
                    """INSERT INTO forge_drafts
                       (workspace, actor, draft_id, base_revision, scope, document,
                        revision, approved_revision, approved_by, published_revision, history,
                        base_document)
                       VALUES (?, ?, ?, ?, ?, ?, 1, NULL, NULL, NULL, '[]', ?)""",
                    (workspace, actor, draft_id, revision, _json(dict(scope)), document, document),
                )
            except sqlite3.IntegrityError as error:
                row = db.execute(
                    "SELECT * FROM forge_drafts WHERE workspace=? AND actor=? AND draft_id=?",
                    (workspace, actor, draft_id),
                ).fetchone()
                if (
                    row is not None
                    and row["base_revision"] == revision
                    and row["scope"] == _json(dict(scope))
                    and row["document"] == document
                ):
                    return self._project(row)
                raise ForgeError("draft already exists") from error
        return self.get(workspace, actor, draft_id)

    def get(self, workspace: str, actor: str, draft_id: str) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM forge_drafts WHERE workspace=? AND actor=? AND draft_id=?",
                (workspace, actor, draft_id),
            ).fetchone()
        if row is None:
            raise ForgeError("draft unavailable")
        return self._project(row)

    def latest(self, workspace: str, actor: str, scope: Mapping[str, Any]) -> dict[str, Any] | None:
        """Return this actor's newest unpublished draft for an exact scope."""
        with self._connect() as db:
            rows = db.execute(
                """SELECT * FROM forge_drafts
                   WHERE workspace=? AND actor=? AND published_revision IS NULL
                   ORDER BY rowid DESC""",
                (workspace, actor),
            ).fetchall()
        for row in rows:
            stored_scope = json.loads(row["scope"])
            if {
                key: value for key, value in stored_scope.items() if not key.startswith("_")
            } == dict(scope):
                return self._project(row)
        return None

    def update(
        self,
        workspace: str,
        actor: str,
        draft_id: str,
        expected_revision: int,
        document: Mapping[str, Any],
        entry: Mapping[str, Any] | list[Mapping[str, Any]] | None = None,
    ) -> dict[str, Any]:
        encoded = _json(dict(document))
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM forge_drafts WHERE workspace=? AND actor=? AND draft_id=?",
                (workspace, actor, draft_id),
            ).fetchone()
            if row is None:
                raise ForgeError("draft unavailable")
            if row["revision"] != expected_revision:
                history = json.loads(row["history"])
                if entry is None:
                    repeated_entries = True
                elif isinstance(entry, list):
                    repeated_entries = bool(entry) and history[-len(entry) :] == [
                        dict(item) for item in entry
                    ]
                else:
                    repeated_entries = bool(history and history[-1] == dict(entry))
                if row["document"] == encoded and repeated_entries:
                    return self._project(row)
                raise ForgeError("stale draft revision")
            scope = json.loads(row["scope"])
            before = json.loads(row["document"])
            if scope.get("kind") == "guide" and "_resolved" not in scope and before != document:
                scope["_resolved"] = resolve_guide_scope(before, document)
            baseline = json.loads(row["base_document"]) if row["base_document"] else None
            created = validate_scope_change(
                before, dict(document), concrete_scope(scope), baseline=baseline
            )
            kind = concrete_scope(scope).get("kind")
            if created and kind == "create_type":
                scope["_created_type_id"] = created
            elif created and kind == "create_property":
                scope["_created_property_id"] = created
            elif created and kind == "add_facet":
                scope["_created_facet_id"] = created
            history = json.loads(row["history"])
            if isinstance(entry, list):
                history.extend(dict(item) for item in entry)
            elif entry is not None:
                history.append(dict(entry))
            changed = db.execute(
                """UPDATE forge_drafts SET document=?, scope=?, revision=revision+1,
                   approved_revision=NULL, approved_by=NULL, history=?
                   WHERE workspace=? AND actor=? AND draft_id=? AND revision=?""",
                (
                    encoded,
                    _json(scope),
                    _json(history),
                    workspace,
                    actor,
                    draft_id,
                    expected_revision,
                ),
            ).rowcount
            if changed != 1:
                raise ForgeError("stale draft revision")
        return self.get(workspace, actor, draft_id)

    def approve(
        self, workspace: str, actor: str, draft_id: str, expected_revision: int
    ) -> dict[str, Any]:
        with self._connect() as db:
            row = db.execute(
                "SELECT revision, document, base_revision FROM forge_drafts WHERE workspace=? AND actor=? AND draft_id=?",
                (workspace, actor, draft_id),
            ).fetchone()
            if row is None:
                raise ForgeError("draft unavailable")
            if _fingerprint(row["document"]) == row["base_revision"]:
                raise ForgeError("an unchanged draft cannot be published")
            changed = db.execute(
                """UPDATE forge_drafts SET approved_revision=revision, approved_by=?
                   WHERE workspace=? AND actor=? AND draft_id=? AND revision=?""",
                (actor, workspace, actor, draft_id, expected_revision),
            ).rowcount
            if changed != 1:
                raise ForgeError("stale or unavailable draft revision")
        return self.get(workspace, actor, draft_id)

    def mark_published(
        self, workspace: str, actor: str, draft_id: str, expected_revision: int
    ) -> dict[str, Any]:
        with self._connect() as db:
            changed = db.execute(
                """UPDATE forge_drafts SET published_revision=revision
                   WHERE workspace=? AND actor=? AND draft_id=? AND revision=?
                   AND approved_revision=revision AND approved_by=?""",
                (workspace, actor, draft_id, expected_revision, actor),
            ).rowcount
            if changed != 1:
                row = db.execute(
                    "SELECT published_revision FROM forge_drafts WHERE workspace=? AND actor=? AND draft_id=?",
                    (workspace, actor, draft_id),
                ).fetchone()
                if row is None or row["published_revision"] != expected_revision:
                    raise ForgeError("exact approved revision is required for publication")
        return self.get(workspace, actor, draft_id)

    @staticmethod
    def _project(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "draft_id": row["draft_id"],
            "workspace": row["workspace"],
            "actor": row["actor"],
            "base_revision": row["base_revision"],
            "scope": json.loads(row["scope"]),
            "document": json.loads(row["document"]),
            "revision": row["revision"],
            "approved_revision": row["approved_revision"],
            "approved_by": row["approved_by"],
            "published_revision": row["published_revision"],
            "history": json.loads(row["history"]),
            "content_hash": _fingerprint(row["document"]),
        }


def validate_publish_compatibility(
    current: Mapping[str, Any], candidate: Mapping[str, Any]
) -> None:
    """Allow compatible additions and semantic edits without changing stored value contracts."""
    if {key: value for key, value in current.items() if key != "types"} != {
        key: value for key, value in candidate.items() if key != "types"
    }:
        raise ForgeError("schema metadata outside selected types cannot change in generic Forge")
    try:
        validate_schema(dict(candidate))
    except SchemaValidationError as error:
        raise ForgeError(f"schema contract: {error}") from error
    try:
        # The contract the runtime applies on load (e.g. one filter field per id across types):
        # refused here, Hefesto hears it at once instead of failing simulation and publication.
        build_planner_capabilities(dict(candidate))
    except ValueError as error:
        raise ForgeError(f"schema contract: {error}") from error
    old_types = {item["id"]: item for item in current["types"]}
    new_types = {item["id"]: item for item in candidate["types"]}
    if current.get("metadata_fields") != candidate.get("metadata_fields"):
        raise ForgeError("metadata contract changes require a separate migration")
    for type_id, old_type in old_types.items():
        new_type = new_types.get(type_id)
        if new_type is None or old_type.get("managed_by") != new_type.get("managed_by"):
            raise ForgeError("removing or changing an existing type is not compatible")
        if old_type.get("managed_by") and old_type != new_type:
            raise ForgeError("application-managed types cannot be changed in generic Forge")
        if old_type.get("managed_by"):
            if old_type != new_type:
                raise ForgeError("application-managed types cannot be changed in generic Forge")
            continue
        if old_type.get("id") != new_type.get("id"):
            raise ForgeError("existing type identity cannot change")
        new_facets = {item["id"] for item in new_type.get("facets", ())}
        if any(item["id"] not in new_facets for item in old_type.get("facets", ())):
            # Notes may list a facet as active; removing it would invalidate them.
            raise ForgeError("removing an existing facet is not compatible")
        old_properties = {field["id"]: field for field in old_type["properties"]}
        new_properties = {field["id"]: field for field in new_type["properties"]}
        for field_id, old_field in old_properties.items():
            new_field = new_properties.get(field_id)
            if new_field is None:
                raise ForgeError("removing an existing property is not compatible")
            stable_keys = {"id", "value_type", "required", "constraints"}
            old_stable = {key: old_field.get(key) for key in stable_keys}
            new_stable = {key: new_field.get(key) for key in stable_keys}
            # from_hierarchy only says how to name a value from a hierarchy chain on read; it
            # restricts no stored value, so adding or removing it keeps every note valid.
            for stable in (old_stable, new_stable):
                constraints = {
                    key: item
                    for key, item in (stable["constraints"] or {}).items()
                    if key != "from_hierarchy"
                }
                stable["constraints"] = constraints or None
            if old_stable != new_stable:
                raise ForgeError("existing property storage format or constraints cannot change")
            if old_field.get("filterable", True) and new_field.get("filterable", True) is False:
                raise ForgeError("filter capability cannot be removed")
            if old_field.get("facet") != new_field.get("facet"):
                # Moving a stored property in or out of a facet would hide or expose existing
                # values without the user activating anything.
                raise ForgeError("an existing property cannot change facet")
        for field_id, field in new_properties.items():
            if field_id not in old_properties and field.get("required") is not False:
                raise ForgeError("new properties must be optional")
    for type_id, note_type in new_types.items():
        if type_id not in old_types:
            if note_type.get("managed_by"):
                raise ForgeError("application-managed types cannot be added through generic Forge")
            if any(field.get("required") is not False for field in note_type.get("properties", ())):
                raise ForgeError("new properties must be optional")
    try:
        build_write_capabilities(candidate)
        for note_type in ordinary_type_definitions(candidate):
            for field in note_type["properties"]:
                if field.get("filterable") is not True:
                    raise ForgeError("all ordinary properties must support filters")
                supported_filter_operators(field)
    except (TypeError, ValueError) as error:
        raise ForgeError(f"unsupported schema capability: {error}") from error


GUIDE_TARGET_KINDS = ("create_type", "edit_type", "create_property", "add_facet")


def concrete_scope(scope: Mapping[str, Any]) -> dict[str, Any]:
    """Return the one-object scope a draft works on.

    A guided draft starts without a chosen object: the user states a need and Hefesto proposes
    a new type, a type edit, a new property or a new facet. Its first change fixes that object
    (``_resolved``), and from then on the draft is exactly that ordinary scope.
    """
    if scope.get("kind") != "guide":
        return dict(scope)
    resolved = scope.get("_resolved")
    if not isinstance(resolved, Mapping):
        return {"kind": "guide"}
    return dict(resolved) | {
        key: value for key, value in scope.items() if key.startswith("_created_")
    }


def resolve_guide_scope(current: Mapping[str, Any], candidate: Mapping[str, Any]) -> dict[str, Any]:
    """Name the single object a guided draft's first change touches."""
    before = {item["id"]: item for item in current.get("types", ())}
    after = {item["id"]: item for item in candidate.get("types", ())}
    added = set(after) - set(before)
    changed = [type_id for type_id in before if before[type_id] != after.get(type_id)]
    if added and not changed:
        return {"kind": "create_type"}
    if added or len(changed) != 1:
        raise ForgeError("change exceeds one guided object")
    type_id = changed[0]
    old, new = before[type_id], after[type_id]
    old_facets = {item["id"] for item in old.get("facets", ())}
    if {item["id"] for item in new.get("facets", ())} - old_facets:
        return {"kind": "add_facet", "type_id": type_id}
    if {item["id"] for item in new.get("properties", ())} - {
        item["id"] for item in old.get("properties", ())
    }:
        return {"kind": "create_property", "type_id": type_id}
    return {"kind": "edit_type", "type_id": type_id}


def validate_scope_change(
    current: Mapping[str, Any],
    candidate: Mapping[str, Any],
    scope: Mapping[str, Any],
    *,
    baseline: Mapping[str, Any] | None = None,
) -> str | None:
    """Keep every manual or conversational edit inside the originally selected object.

    ``baseline`` is the schema the draft started from, when known.
    """
    if current == candidate:
        return None
    kind = scope.get("kind")
    if kind == "evolve":
        # A schema-evolution draft may touch several objects together (a type definition and
        # the properties it needs); its scope is exactly what publication accepts. Compared with
        # the schema it started from, so the draft may still reshape what it added itself before
        # publication; publication compares again with the schema then published.
        validate_publish_compatibility(baseline if baseline is not None else current, candidate)
        return None
    target_type = scope.get("type_id")
    if {key: value for key, value in current.items() if key != "types"} != {
        key: value for key, value in candidate.items() if key != "types"
    }:
        raise ForgeError("change exceeds the selected schema scope")
    before_types = {item["id"]: item for item in current["types"]}
    after_types = {item["id"]: item for item in candidate["types"]}
    if kind == "create_type":
        additions = set(after_types) - set(before_types)
        created_id = scope.get("_created_type_id")
        if created_id is None:
            if len(additions) != 1 or set(before_types) - set(after_types):
                raise ForgeError("change exceeds the selected type creation scope")
            if any(before_types[key] != after_types[key] for key in before_types):
                raise ForgeError("change exceeds the selected type creation scope")
            return next(iter(additions))
        if set(before_types) != set(after_types) or any(
            before_types[key] != after_types[key] for key in before_types if key != created_id
        ):
            raise ForgeError("change exceeds the selected type creation scope")
        return None
    if target_type not in before_types or target_type not in after_types:
        raise ForgeError("selected type is unavailable")
    for type_id in before_types:
        if type_id != target_type and before_types[type_id] != after_types[type_id]:
            raise ForgeError("change exceeds the selected type scope")
    old = before_types[target_type]
    new = after_types[target_type]
    if old.get("managed_by"):
        raise ForgeError("application-managed types cannot be edited in generic Forge")
    if kind == "edit_type":
        if old.get("properties") != new.get("properties") or old.get("id") != new.get("id"):
            raise ForgeError("change exceeds the selected type scope")
    elif kind == "create_property":
        old_fields = {item["id"]: item for item in old["properties"]}
        new_fields = {item["id"]: item for item in new["properties"]}
        if any(old.get(key) != new.get(key) for key in old if key != "properties"):
            raise ForgeError("change exceeds the selected property creation scope")
        created_id = scope.get("_created_property_id")
        additions = set(new_fields) - set(old_fields)
        if created_id is None:
            if set(old_fields) - set(new_fields) or len(additions) != 1:
                raise ForgeError("change must create exactly one property")
            if any(old_fields[key] != new_fields[key] for key in old_fields):
                raise ForgeError("change exceeds the selected property creation scope")
            return next(iter(additions))
        if additions or set(old_fields) != set(new_fields) or created_id not in old_fields:
            raise ForgeError("change exceeds the selected property creation scope")
        if any(old_fields[key] != new_fields[key] for key in old_fields if key != created_id):
            raise ForgeError("change exceeds the selected property creation scope")
    elif kind == "add_facet":
        other_keys = (set(old) | set(new)) - {"facets", "properties"}
        if any(old.get(key) != new.get(key) for key in other_keys):
            raise ForgeError("change exceeds the selected facet scope")
        old_facets = {item["id"]: item for item in old.get("facets", ())}
        new_facets = {item["id"]: item for item in new.get("facets", ())}
        created_id = scope.get("_created_facet_id")
        additions = set(new_facets) - set(old_facets)
        if set(old_facets) - set(new_facets):
            raise ForgeError("change exceeds the selected facet scope")
        if created_id is None:
            if len(additions) != 1 or any(old_facets[key] != new_facets[key] for key in old_facets):
                raise ForgeError("change must create exactly one facet")
            facet_id = next(iter(additions))
        else:
            if additions or created_id not in old_facets:
                raise ForgeError("change exceeds the selected facet scope")
            if any(old_facets[key] != new_facets[key] for key in old_facets if key != created_id):
                raise ForgeError("change exceeds the selected facet scope")
            facet_id = created_id
        old_fields = {item["id"]: item for item in old["properties"]}
        new_fields = {item["id"]: item for item in new["properties"]}
        if set(old_fields) - set(new_fields):
            raise ForgeError("change exceeds the selected facet scope")
        for field_id, field in new_fields.items():
            if old_fields.get(field_id) != field and field.get("facet") != facet_id:
                raise ForgeError("only the selected facet's properties can change")
        return facet_id if created_id is None else None
    elif kind == "edit_property":
        property_id = scope.get("property_id")
        old_fields = {item["id"]: item for item in old["properties"]}
        new_fields = {item["id"]: item for item in new["properties"]}
        if property_id not in old_fields or set(old_fields) != set(new_fields):
            raise ForgeError("selected property is unavailable")
        if any(old.get(key) != new.get(key) for key in old if key != "properties"):
            raise ForgeError("change exceeds the selected property scope")
        if any(old_fields[key] != new_fields[key] for key in old_fields if key != property_id):
            raise ForgeError("change exceeds the selected property scope")
    else:
        raise ForgeError("unsupported Forge scope")
    return None


def compose_hefesto_proposal(
    current: Mapping[str, Any], scope: Mapping[str, Any], proposal: Mapping[str, Any]
) -> dict[str, Any]:
    """Apply Hefesto's scoped semantic proposal to Core's authoritative NoteSchema copy.

    Hefesto returns only the object it proposes. Core supplies the untouched schema, selected
    scope, and defaults that are technical NoteSchema invariants; publication still performs
    the full compatibility check separately.
    """
    candidate = json.loads(json.dumps(dict(current), ensure_ascii=False))
    outcome = proposal["outcome"]
    if outcome in {"no_change", "clarification", "reuse_existing"}:
        return candidate
    if outcome != "change":
        raise ForgeError("unsupported Hefesto proposal outcome")

    scope = concrete_scope(scope)
    if scope.get("kind") == "guide":
        target = proposal.get("target")
        if not isinstance(target, Mapping) or target.get("kind") not in GUIDE_TARGET_KINDS:
            raise ForgeError("a guided change must name the object it proposes")
        scope = {"kind": target["kind"]}
        if target["kind"] != "create_type":
            scope["type_id"] = target.get("type_id")
    kind = scope.get("kind")
    type_proposal = proposal["type_proposal"]
    property_proposals = proposal["property_proposals"]
    selected_ids = proposal["selected_property_ids"]
    types = candidate["types"]

    def apply_type(target: dict[str, Any], value: Mapping[str, Any]) -> None:
        target["name"] = value["name"]
        target["description"] = value["definition"]
        presentation = dict(value["presentation"])
        presentation["short_description"] = value["meaning"]
        target["presentation"] = presentation
        if "examples" in value:
            target["examples"] = list(value["examples"])

    def apply_property(
        value: Mapping[str, Any], existing: Mapping[str, Any] | None = None
    ) -> dict[str, Any]:
        presentation = dict(value["presentation"])
        presentation["short_description"] = value["meaning"]
        # Unit/precision remain in Hefesto's human definition and chart metadata; they are
        # not writable NoteSchema constraints in the current Core capability contract.
        supported_constraints = {
            "enum",
            "format",
            "minimum",
            "maximum",
            "target_types",
            "unique_items",
            "hierarchy",
            "from_hierarchy",
            "progress",
        }
        constraints = {
            key: _progress_declaration(item) if key == "progress" else item
            for key, item in value["constraints"].items()
            if key in supported_constraints and item is not None and item != []
        }
        field = {
            "id": value["id"],
            "value_type": value["value_type"],
            "required": False,
            "filterable": True,
            "description": value["definition"],
            "presentation": presentation,
        }
        facet = existing.get("facet") if existing is not None else value.get("facet")
        if facet:
            field["facet"] = facet
        if existing is not None and not constraints:
            # An empty semantic proposal does not mean “remove the stored constraints”. Keep
            # the existing representation, including an absent key vs explicit null.
            if "constraints" in existing:
                field["constraints"] = deepcopy(existing["constraints"])
        else:
            field["constraints"] = constraints
        return field

    def get_type(type_id: str) -> dict[str, Any]:
        target = next((item for item in types if item.get("id") == type_id), None)
        if target is None:
            raise ForgeError("selected type is unavailable")
        if target.get("managed_by"):
            raise ForgeError("application-managed types cannot be changed in generic Forge")
        return target

    def get_property(target_type: Mapping[str, Any], property_id: str) -> dict[str, Any]:
        target = next(
            (item for item in target_type["properties"] if item.get("id") == property_id), None
        )
        if target is None:
            raise ForgeError("selected property is unavailable")
        return target

    if kind == "create_type":
        if not isinstance(type_proposal, Mapping):
            raise ForgeError("type proposal is required for this operation")
        existing_id = scope.get("_created_type_id")
        if existing_id:
            target = get_type(str(existing_id))
            if type_proposal["id"] != existing_id:
                raise ForgeError("type proposal exceeds the selected type scope")
        else:
            type_id = type_proposal["id"]
            if any(item.get("id") == type_id for item in types):
                raise ForgeError("type id already exists")
            target = {
                "id": type_id,
                "name": type_proposal["name"],
                "description": type_proposal["definition"],
                "examples": list(type_proposal["examples"]),
                "properties": [],
                "presentation": {
                    **type_proposal["presentation"],
                    "short_description": type_proposal["meaning"],
                },
            }
            types.append(target)
        if existing_id:
            apply_type(target, type_proposal)
        proposal_ids = [item["id"] for item in property_proposals]
        if len(set(proposal_ids)) != len(proposal_ids):
            raise ForgeError("duplicate property proposal id")
        if len(set(selected_ids)) != len(selected_ids):
            raise ForgeError("duplicate selected property id")
        selected = set(selected_ids)
        suggestions = dict(zip(proposal_ids, property_proposals, strict=True))
        if not selected.issubset(suggestions):
            raise ForgeError("selected property proposal is unavailable")
        if existing_id:
            for property_id in selected:
                old = next(
                    (item for item in target["properties"] if item.get("id") == property_id),
                    None,
                )
                field = apply_property(suggestions[property_id], old)
                if old is None:
                    target["properties"].append(field)
                else:
                    field["required"] = old["required"]
                    field["filterable"] = old.get("filterable", True)
                    # Keys the proposal does not produce (e.g. calendar_role) stay as they are.
                    old.update(field)
        else:
            target["properties"] = [
                apply_property(suggestions[property_id])
                for property_id in suggestions
                if property_id in selected
            ]
        return candidate

    type_id = scope.get("type_id")
    if not isinstance(type_id, str):
        raise ForgeError("selected type is unavailable")
    target_type = get_type(type_id)
    if kind == "edit_type":
        if not isinstance(type_proposal, Mapping) or type_proposal["id"] != type_id:
            raise ForgeError("type proposal exceeds the selected type scope")
        apply_type(target_type, type_proposal)
        return candidate

    if kind == "create_property":
        if len(property_proposals) != 1:
            raise ForgeError("one property proposal is required for this operation")
        created_id = scope.get("_created_property_id")
        if created_id:
            old = get_property(target_type, str(created_id))
            field = apply_property(property_proposals[0], old)
            if field["id"] != created_id:
                raise ForgeError("property proposal exceeds the selected property scope")
            field["required"] = old["required"]
            field["filterable"] = old.get("filterable", True)
            # Keys the proposal does not produce (e.g. calendar_role) stay as they are.
            old.update(field)
        else:
            field = apply_property(property_proposals[0])
            if any(item.get("id") == field["id"] for item in target_type["properties"]):
                raise ForgeError("property id already exists")
            target_type["properties"].append(field)
        return candidate

    if kind == "add_facet":
        facet_value = proposal.get("facet_proposal")
        if not isinstance(facet_value, Mapping):
            raise ForgeError("facet proposal is required for this operation")
        facets = target_type.setdefault("facets", [])
        created_id = scope.get("_created_facet_id")
        facet_id = str(created_id or facet_value["id"])
        if created_id is None and any(item.get("id") == facet_id for item in facets):
            raise ForgeError("facet id already exists")
        facet = {
            "id": facet_id,
            "name": facet_value["name"],
            "description": facet_value["definition"],
            "presentation": {
                **facet_value["presentation"],
                "short_description": facet_value["meaning"],
            },
        }
        existing_facet = next((item for item in facets if item.get("id") == facet_id), None)
        if existing_facet is None:
            facets.append(facet)
        else:
            existing_facet.clear()
            existing_facet.update(facet)
        selected = set(selected_ids)
        for value in property_proposals:
            if value["id"] not in selected:
                continue
            old = next(
                (item for item in target_type["properties"] if item.get("id") == value["id"]),
                None,
            )
            if old is not None and old.get("facet") != facet_id:
                raise ForgeError("property id already exists")
            field = apply_property({**value, "facet": facet_id}, old)
            if old is None:
                target_type["properties"].append(field)
            else:
                field["required"] = old["required"]
                field["filterable"] = old.get("filterable", True)
                # Keys the proposal does not produce (e.g. calendar_role) stay as they are.
                old.update(field)
        return candidate

    if kind == "edit_property":
        property_id = scope.get("property_id")
        if not isinstance(property_id, str) or len(property_proposals) != 1:
            raise ForgeError("selected property proposal is unavailable")
        value = property_proposals[0]
        if value["id"] != property_id:
            raise ForgeError("property proposal exceeds the selected property scope")
        old = get_property(target_type, property_id)
        field = apply_property(value, old)
        field["required"] = old["required"]
        field["filterable"] = old.get("filterable", True)
        # Keys the proposal does not produce (e.g. calendar_role) stay as they are.
        old.update(field)
        return candidate

    raise ForgeError("unsupported Forge scope")


EVOLVE_CHANGE_KINDS = ("create_type", "edit_type", "create_property", "edit_property", "add_facet")


def _progress_declaration(value: Any) -> Any:
    """Hefesto's structured progress as a NoteSchema declaration: unused keys are left out
    (structured outputs give every key, so an unused ``completion`` may come as false)."""
    declaration = _without_nulls(value)
    for source in declaration.get("sources", ()) if isinstance(declaration, dict) else ():
        if isinstance(source, dict) and source.get("completion") is not True:
            source.pop("completion", None)
    return declaration


def _without_nulls(value: Any) -> Any:
    """Structured outputs fill every optional key with null; a NoteSchema leaves it out."""
    if isinstance(value, Mapping):
        return {key: _without_nulls(item) for key, item in value.items() if item is not None}
    if isinstance(value, list):
        return [_without_nulls(item) for item in value]
    return value


def _semantic_edit(target: dict[str, Any], value: Mapping[str, Any]) -> None:
    """Edit only the semantic texts of an existing type or property; keep every other key.

    Empty strings mean «keep». Storage keys (value type, constraints, roles such as
    ``calendar_role``) are never rebuilt from a proposal here.
    """
    if value.get("name"):
        target["name"] = value["name"]
    if value.get("definition"):
        target["description"] = value["definition"]
    if "examples" in target or value.get("examples"):
        if value.get("examples"):
            target["examples"] = list(value["examples"])
    presentation = target.setdefault("presentation", {})
    if value.get("meaning"):
        presentation["short_description"] = value["meaning"]
    for key in ("names", "short_descriptions"):
        given = (value.get("presentation") or {}).get(key) or {}
        current = dict(presentation.get(key) or {})
        current.update({locale: text for locale, text in given.items() if text})
        if current:
            presentation[key] = current


def compose_evolve_proposal(
    current: Mapping[str, Any], changes: Sequence[Mapping[str, Any]]
) -> dict[str, Any]:
    """Apply an ordered list of Hefesto object changes to a schema-evolution draft.

    New objects use the ordinary Forge proposal shapes and Core defaults; edits of existing
    types or properties change only their semantic texts. The result must stay publishable.
    """
    candidate = json.loads(json.dumps(dict(current), ensure_ascii=False))
    for change in changes:
        kind = change.get("kind")
        if kind not in EVOLVE_CHANGE_KINDS:
            raise ForgeError("unsupported schema-evolution change")
        properties = [item for item in change.get("property_proposals") or () if item]
        if kind in {"edit_type", "edit_property"}:
            note_type = next(
                (item for item in candidate["types"] if item.get("id") == change.get("type_id")),
                None,
            )
            if note_type is None:
                raise ForgeError("selected type is unavailable")
            if note_type.get("managed_by"):
                raise ForgeError("application-managed types cannot be changed in generic Forge")
            if kind == "edit_type":
                if not isinstance(change.get("type_proposal"), Mapping):
                    raise ForgeError("type proposal is required for this operation")
                _semantic_edit(note_type, change["type_proposal"])
                continue
            for value in properties:
                field = next(
                    (item for item in note_type["properties"] if item.get("id") == value["id"]),
                    None,
                )
                if field is None:
                    raise ForgeError("selected property is unavailable")
                _semantic_edit(field, value)
            continue
        scope: dict[str, Any] = {"kind": kind}
        if kind != "create_type":
            scope["type_id"] = change.get("type_id")
        candidate = compose_hefesto_proposal(
            candidate,
            scope,
            {
                "outcome": "change",
                "type_proposal": change.get("type_proposal"),
                "facet_proposal": change.get("facet_proposal"),
                "property_proposals": properties,
                "selected_property_ids": [item["id"] for item in properties],
            },
        )
    validate_publish_compatibility(current, candidate)
    return candidate


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _fingerprint(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()
