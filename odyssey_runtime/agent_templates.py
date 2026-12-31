"""Native templates for personal agents (Quirón v1, 28/12/2026).

A template is data in ``config/agent-templates/<id>.json``: a definition per language, suggested
permissions, a declarative space and suggested note types for Hefesto. A suggested type that names
only an id (and its ``alternatives``) is a native type of the canonical NoteSchema
(``config/note-schema.json``, e.g. Goal and Knowledge since 29/12/2026): its definition is read
from there, never copied, so every account has it whether or not it activates the agent. Instantiating one goes
through Gaia's ordinary draft and the person's explicit consent: a template grants nothing and
publishes no type. The agent then runs on the generic personal-agent engine.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Collection, Mapping, Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

from odyssey_core.note_queries import completion_of

from . import agent_capabilities as caps

TEMPLATE_ROOT = Path(__file__).resolve().parents[1] / "config" / "agent-templates"
CANONICAL_SCHEMA = Path(__file__).resolve().parents[1] / "config" / "note-schema.json"
_ID = re.compile(r"^[a-z][a-z0-9-]{1,31}$")
SPACE_KINDS = frozenset({"notes", "schedule", "reminders", "memory", "insights"})
MAX_SPACE_SECTIONS = 8
MAX_PREFERENCES = 3000
NATIVE_PORTRAITS = frozenset({"quiron"})


class AgentTemplateError(ValueError):
    """An unknown template or one outside the template contract."""


def check_space(space: Any) -> list[dict[str, Any]]:
    """The technical shape of a declarative agent space: known section kinds and plain options."""
    if not isinstance(space, list) or len(space) > MAX_SPACE_SECTIONS:
        raise AgentTemplateError("agent space is a list of at most 8 sections")
    sections: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in space:
        if not isinstance(item, dict) or item.get("kind") not in SPACE_KINDS:
            raise AgentTemplateError("space section kind is unknown")
        section_id = item.get("id")
        if not isinstance(section_id, str) or not _ID.match(section_id) or section_id in seen:
            raise AgentTemplateError("space section id is invalid or repeated")
        seen.add(section_id)
        title = item.get("title", {})
        if not isinstance(title, dict) or not all(
            isinstance(k, str) and isinstance(v, str) and len(v) <= 60 for k, v in title.items()
        ):
            raise AgentTemplateError("space section title is invalid")
        section: dict[str, Any] = {"kind": item["kind"], "id": section_id, "title": dict(title)}
        if item["kind"] == "notes":
            types = item.get("types")
            if not isinstance(types, list) or not 1 <= len(types) <= 4:
                raise AgentTemplateError("a notes section names 1–4 note types")
            if not all(
                isinstance(t, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", t) for t in types
            ):
                raise AgentTemplateError("note type id is invalid")
            group_by = item.get("group_by")
            if group_by is not None and not (
                isinstance(group_by, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", group_by)
            ):
                raise AgentTemplateError("group_by is a property id")
            section.update(types=list(types), group_by=group_by)
        if item["kind"] in {"notes", "schedule"} and "related_to" in item:
            section["related_to"] = _related_to(item["related_to"])
        if item["kind"] == "memory":
            kinds = item.get("kinds", ["state", "pending"])
            if not isinstance(kinds, list) or not all(isinstance(k, str) for k in kinds):
                raise AgentTemplateError("memory kinds are a list")
            section["kinds"] = list(kinds)
        elif item["kind"] == "insights":
            widgets = item.get("widget_ids", [])
            if not isinstance(widgets, list) or not all(isinstance(w, str) for w in widgets):
                raise AgentTemplateError("widget_ids are a list")
            section["widget_ids"] = list(widgets)[:6]
        sections.append(section)
    ids = {section["id"] for section in sections}
    for section in sections:
        others = section.get("related_to", {}).get("sections", [])
        if any(other not in ids or other == section["id"] for other in others):
            raise AgentTemplateError("related_to names other notes sections of this space")
    return sections


def _related_to(value: Any) -> dict[str, Any]:
    """Which notes a section shows: those linked to the notes of other sections (28/12/2026).

    ``sections``: the sections whose notes count; ``when``: ``always``, or ``reused`` — only
    when the section's role is served by a type the person already had (shared with their
    other notes), since a type prepared for this agent holds only its notes.
    """
    if not isinstance(value, dict) or set(value) - {"sections", "when"}:
        raise AgentTemplateError("related_to is {sections, when}")
    sections = value.get("sections")
    if not isinstance(sections, list) or not 1 <= len(sections) <= 4:
        raise AgentTemplateError("related_to names 1–4 sections")
    when = value.get("when", "always")
    if when not in {"always", "reused"}:
        raise AgentTemplateError("related_to applies always or when reused")
    return {"sections": [str(item) for item in sections], "when": when}


_ROLE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
MAX_SCOPE_ALSO = 8


def check_scope(scope: Any) -> dict[str, Any]:
    """An instance scope declaration (#177): which roles may be a root and extra relations.

    ``root_types``: the roles (suggested type ids, served through the person's bindings) whose
    notes may be an instance's root. ``also``: extra relations to follow besides the progress
    relations the NoteSchema declares, in the progress source shape plus ``on`` (the role the
    source applies to). The declaration selects what to follow; it grants nothing.
    """
    if not isinstance(scope, Mapping) or set(scope) - {"root_types", "also"}:
        raise AgentTemplateError("scope declares root_types and also")
    roots = scope.get("root_types")
    if (
        not isinstance(roots, list)
        or not roots
        or not all(isinstance(item, str) and _ROLE.fullmatch(item) for item in roots)
    ):
        raise AgentTemplateError("scope root_types are role ids")
    also = scope.get("also", [])
    if not isinstance(also, list) or len(also) > MAX_SCOPE_ALSO:
        raise AgentTemplateError("scope also is a short list")
    rows = []
    for row in also:
        if (
            not isinstance(row, Mapping)
            or set(row) != {"on", "type", "property", "direction"}
            or not all(
                isinstance(row[key], str) and _ROLE.fullmatch(row[key])
                for key in ("on", "type", "property")
            )  # fmt: skip
            or row["direction"] not in {"incoming", "outgoing"}
        ):
            raise AgentTemplateError("scope also rows are on, type, property and direction")
        rows.append({key: row[key] for key in ("on", "type", "property", "direction")})
    return {"root_types": list(dict.fromkeys(roots)), "also": rows}


@lru_cache(maxsize=8)
def _load(template_id: str) -> dict[str, Any]:
    if not _ID.match(template_id):
        raise AgentTemplateError("template not found")
    path = TEMPLATE_ROOT / f"{template_id}.json"
    if not path.is_file():
        raise AgentTemplateError("template not found")
    record = json.loads(path.read_text(encoding="utf-8"))
    if record.get("template_id") != template_id or not isinstance(record.get("definitions"), dict):
        raise AgentTemplateError("template is malformed")
    portrait = record.get("portrait")
    if portrait != {"kind": "native", "id": template_id} or template_id not in NATIVE_PORTRAITS:
        raise AgentTemplateError("template portrait is not a native portrait")
    caps.normalize_permissions(
        {**caps.default_permissions(), **record.get("suggested_permissions", {})}
    )
    superseded = record.get("superseded_instructions", {})
    if not isinstance(superseded, dict) or not all(
        isinstance(key, str)
        and re.fullmatch(r"[0-9a-f]{64}", key)
        and value in record["definitions"]
        for key, value in superseded.items()
    ):
        raise AgentTemplateError("superseded instructions map digests to a defined language")
    for texts in record["definitions"].values():
        shown = texts.get("preferences") if isinstance(texts, dict) else None
        if shown is not None and not (
            isinstance(shown, dict)
            and set(shown) == {"label", "hint", "default"}
            and all(isinstance(value, str) and value.strip() for value in shown.values())
            and len(shown["default"]) <= MAX_PREFERENCES
        ):
            raise AgentTemplateError("template preferences are a label, a hint and a default")
    record["space"] = check_space(record.get("space", []))
    if "scope" in record:
        record["scope"] = check_scope(record["scope"])
    native: dict[str, Any] | None = None
    for position, item in enumerate(record.get("suggested_types", [])):
        if "properties" not in item:
            if native is None:
                canonical = json.loads(CANONICAL_SCHEMA.read_text(encoding="utf-8"))
                native = {t["id"]: t for t in canonical.get("types", ()) if not t.get("managed_by")}
            if item.get("id") not in native:
                raise AgentTemplateError("suggested type is neither defined nor a native type")
            item = record["suggested_types"][position] = {**native[item["id"]], **item}
        alternatives = item.get("alternatives", [])
        if not isinstance(alternatives, list) or not all(
            isinstance(t, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", t) for t in alternatives
        ):
            raise AgentTemplateError("suggested type alternatives are type ids")
    return record


def current_instructions(agent: Mapping[str, Any]) -> Any:
    """The instructions the model receives: the instance's own, unless they are a template's
    earlier text the person never edited, which is read as the current text in that language.

    An instance stores the texts it was activated with (#177). When a template's instructions
    change (#203, 31/12/2026: Quirón may explain theory and edit the origin note on request),
    ``superseded_instructions`` lists the digests of the earlier texts; a text the person wrote
    or edited never matches one and stays exactly as written.
    """
    instructions = agent.get("instructions")
    template_id = agent.get("template_id")
    if not isinstance(instructions, str) or not isinstance(template_id, str):
        return instructions
    try:
        record = get(template_id)
    except AgentTemplateError:
        return instructions
    digest = hashlib.sha256(instructions.encode("utf-8")).hexdigest()
    language = (record.get("superseded_instructions") or {}).get(digest)
    texts = record["definitions"].get(language) if isinstance(language, str) else None
    return texts["instructions"] if isinstance(texts, Mapping) else instructions


def preferences(agent: Mapping[str, Any], language: str) -> dict[str, Any] | None:
    """How the person wants this instance to work with them (31/12/2026): a free text the
    template offers with a default, which the person may rewrite for each instance.

    ``None`` when the agent's template offers none. An instance that never changed it (every
    instance activated before the field existed, and every new one) reads the template's
    default in ``language``; once the person saves a text, that text is the instance's own and
    a later default never replaces it. ``text`` is what the agent receives; empty means none.
    """
    template_id = agent.get("template_id")
    if not isinstance(template_id, str):
        return None
    try:
        record = get(template_id)
    except AgentTemplateError:
        return None
    texts = record["definitions"].get(language[:2]) or record["definitions"]["es"]
    shown = texts.get("preferences")
    if shown is None:
        return None
    own = agent.get("preferences")
    customized = isinstance(own, str)
    return {
        "label": shown["label"],
        "hint": shown["hint"],
        "default": shown["default"],
        "text": own if customized else shown["default"],
        "customized": customized,
        "max": MAX_PREFERENCES,
    }


def current_preferences(agent: Mapping[str, Any], language: str) -> str | None:
    """The text the agent receives (see ``preferences``), or ``None`` when there is none."""
    shown = preferences(agent, language)
    return shown["text"] or None if shown is not None else None


def template_ids() -> list[str]:
    return sorted(path.stem for path in TEMPLATE_ROOT.glob("*.json") if _ID.match(path.stem))


def get(template_id: Any) -> dict[str, Any]:
    if not isinstance(template_id, str):
        raise AgentTemplateError("template not found")
    return _load(template_id)


def definition(template_id: str, language: str) -> dict[str, Any]:
    """Name, description, mission and instructions in the person's language (else Spanish)."""
    record = get(template_id)
    texts = record["definitions"].get(language[:2]) or record["definitions"]["es"]
    return {
        **{key: texts[key] for key in ("name", "description", "mission", "instructions")},
        "portrait": dict(record["portrait"]),
    }


def permissions(template_id: str) -> dict[str, dict[str, Any]]:
    return caps.normalize_permissions(
        {**caps.default_permissions(), **get(template_id).get("suggested_permissions", {})}
    )


def public_template(template_id: str, language: str) -> dict[str, Any]:
    """What Olimpo shows before the person activates it (nothing is created by showing it)."""
    record = get(template_id)
    texts = definition(template_id, language)
    return {
        "template_id": template_id,
        "name": texts["name"],
        "description": texts["description"],
        "portrait": texts["portrait"],
        "suggested_types": [
            {
                "id": item["id"],
                "name": item.get("presentation", {})
                .get("names", {})
                .get(language[:2], item.get("name")),
            }
            for item in record.get("suggested_types", [])
        ],
        # Several instances may be activated, each with its own scope (#177).
        "scope": {"root_types": list(record["scope"]["root_types"])} if "scope" in record else None,
    }


def _localized(item: Mapping[str, Any], language: str) -> str:
    return str(item.get("presentation", {}).get("names", {}).get(language[:2], item.get("name")))


def type_name(template_id: str, role: str, language: str) -> str:
    """A suggested type's name in the person's language (its id when the template lacks it)."""
    for item in get(template_id).get("suggested_types", []):
        if item["id"] == role:
            return _localized(item, language)
    return role


def type_plan(
    space: Sequence[Mapping[str, Any]],
    template_id: str | None,
    schema_types: Mapping[str, Mapping[str, Any]],
    bindings: Mapping[str, str],
    language: str,
) -> list[dict[str, Any]]:
    """The note types an agent's space needs and how each is served (no AI, nothing written).

    A role is a type id the space or a suggested type names. ``present``: the person's schema
    has it; ``reused``: the person chose an existing type for it (``bound_to``); ``missing``:
    neither — the template's definition can be prepared with Hefesto, or one of the declared
    ``alternatives`` the schema has can serve it.
    """
    suggested = {
        item["id"]: item
        for item in (get(template_id).get("suggested_types", []) if template_id else [])
    }
    roles: list[str] = []
    for section in space:
        roles.extend(t for t in section.get("types", []) if t not in roles)
    for role in list(roles):
        for prop in suggested.get(role, {}).get("properties", []):
            for target in (prop.get("constraints") or {}).get("target_types", []):
                # Only the template's own types are roles; a link to another type (e.g. the
                # person's tasks) is optional and proposed only when that type exists.
                if target not in roles and target in suggested:
                    roles.append(target)
    plan = []
    for role in roles:
        item = suggested.get(role, {})
        bound = bindings.get(role)
        # The person's explicit choice of an existing type stays theirs even once a native type
        # with the role's id exists (e.g. Goal served by Project before Goal became native).
        if bound in schema_types and bound != role:
            state = "reused"
        elif role in schema_types:
            state = "present"
        else:
            state = "missing"
        plan.append(
            {
                "id": role,
                "name": _localized(item, language) if item else role,
                "state": state,
                **({"bound_to": bound} if state == "reused" else {}),
                "preparable": bool(item),
                "alternatives": [
                    {"id": alt, "name": str(schema_types[alt].get("name", alt))}
                    for alt in item.get("alternatives", [])
                    if alt in schema_types
                ],
            }
        )
    return plan


def evolve_changes(
    template_id: str,
    roles: Sequence[str],
    bindings: Mapping[str, str],
    existing: Mapping[str, Mapping[str, Any]] | Collection[str] = (),
) -> list[dict[str, Any]]:
    """The template's definitions of ``roles`` as Hefesto's create_type changes.

    The same change shape Hefesto's own turns use, so the person reviews, adjusts with
    Hefesto, approves and publishes them through the ordinary schema-evolution draft. A link
    to a role served by an existing type points to that type. ``existing`` is the person's
    published types (by id). A link to a type that is neither created here nor theirs is left
    out (an optional relation, e.g. to tasks). A progress source is kept only when the type it
    counts is created here or theirs under its own id (a type chosen instead does not have the
    template's relations), its relation is kept, and, for ``completion``, that type declares
    one; a progress with no source left is not proposed.
    """
    suggested = {item["id"]: item for item in get(template_id).get("suggested_types", [])}

    def own(type_id: str) -> bool:
        return bindings.get(type_id, type_id) == type_id and (
            type_id in roles or type_id in existing
        )

    def definition(type_id: str) -> Mapping[str, Any]:
        if type_id in roles:
            return suggested[type_id]
        return existing[type_id] if isinstance(existing, Mapping) else {}

    def kept(type_id: str) -> set[str]:
        """The relation properties a created or existing type has in the result."""
        if type_id not in roles:
            return {item["id"] for item in definition(type_id).get("properties", ())}
        return {
            item["id"]
            for item in suggested[type_id].get("properties", [])
            if all(
                own(t) or t in bindings  # created here, theirs, or served by a type they chose
                for t in (item.get("constraints") or {}).get("target_types", ())
            )
        }

    def usable(source: Mapping[str, Any], type_id: str) -> bool:
        other = source["type"]
        if not own(other):
            return False
        holder = other if source["direction"] == "incoming" else type_id
        if source["property"] not in kept(holder):
            return False
        return "completion" not in source or bool(completion_of(definition(other)))

    changes = []
    for role in roles:
        item = suggested[role]
        presentation = dict(item.get("presentation", {}))
        meaning = str(presentation.pop("short_description", item.get("description", "")))
        properties = []
        for prop in item.get("properties", []):
            prop_presentation = dict(prop.get("presentation", {}))
            constraints = dict(prop.get("constraints") or {})
            if "target_types" in constraints:
                if prop["id"] not in kept(role):
                    continue
                constraints["target_types"] = [
                    bindings.get(target, target) for target in constraints["target_types"]
                ]
            if "progress" in constraints and constraints["progress"].get("mode") == "relations":
                sources = [
                    source for source in constraints["progress"]["sources"] if usable(source, role)
                ]
                if not sources:
                    continue
                constraints["progress"] = {**constraints["progress"], "sources": sources}
            properties.append(
                {
                    "id": prop["id"],
                    "value_type": prop["value_type"],
                    "definition": prop.get("description", ""),
                    "meaning": str(prop_presentation.pop("short_description", "")),
                    "presentation": prop_presentation,
                    "constraints": constraints,
                }
            )
        changes.append(
            {
                "kind": "create_type",
                "type_proposal": {
                    "id": role,
                    "name": item.get("name", role),
                    "definition": item.get("description", ""),
                    "meaning": meaning,
                    "examples": list(item.get("examples", [])),
                    "presentation": presentation,
                },
                "property_proposals": properties,
            }
        )
    return changes
