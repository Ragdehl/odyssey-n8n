"""Progress as a generic property capability (design: docs/architecture/property-progress.md).

Any ``integer`` property of any type may declare ``constraints.progress``. Core computes it on
every read from the current notes, never stores it and never calls a model:

- ``{"mode": "manual"}``: the stored value itself, scaled by the property's declared bounds
  (default 0–100).
- ``{"mode": "ratio", "current": <integer property>, "total": <integer property>}``.
- ``{"mode": "relations", "sources": [...]}``: only the relations listed. Each source names a
  note ``type``, a note-valued ``property`` and a ``direction`` (``incoming``: notes of that type
  whose property points here; ``outgoing``: this note's property pointing to notes of that
  type). A source counts ``done`` (``{"property", "values"}``: 1 when the related note's
  property holds one of the values, else 0), ``completion: true`` (the related type's own
  declared completion, ``note_queries.completion_of``: its done value is 1, its open values 0,
  any other value is left out, as cancelled is) or the related note's own ``progress``.
  ``exclude`` (same shape as ``done``) leaves a related note out. A note reached by several
  sources counts once; a note without a computable progress of its own does not count.

``ProgressReader.contained`` is the same relations count over a note's direct hierarchy
children whose type declares a completion (the «Contains» counter): it is read from the schema
(``hierarchy`` properties and completion), not declared per property.

The result is ``{"mode", "state", "value", "basis"}``. ``state`` is ``ok``, ``not_computable``
(no base: missing values, no counted notes) or ``cycle`` (a progress that depends on itself);
``value`` is an integer percentage only when ``state`` is ``ok``. Nothing is invented.

``ProgressReader.scope`` reuses the same declared relations to bound a note's neighbourhood (an
agent instance's scope, #177): from a root it follows, for each note reached, the relations
sources of its type's progress properties plus any ``also`` sources a caller adds (same shape,
with ``on``: the type the source applies to), cuts ``exclude`` branches and stops at a limit.
It reads only what the schema declares, never the whole graph and never a model.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from odyssey_core.visual_spec import round_half_away

MODES = frozenset({"manual", "ratio", "relations"})
DIRECTIONS = frozenset({"incoming", "outgoing"})
_NOTE_TYPES = frozenset({"note", "array[note]"})


class ProgressDefinitionError(ValueError):
    """A ``constraints.progress`` declaration that does not follow its technical contract."""


def is_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def is_computed(definition: Mapping[str, Any]) -> bool:
    """A progress that Core derives from other data: its stored value is never authoritative."""
    spec = (definition.get("constraints") or {}).get("progress")
    return isinstance(spec, Mapping) and spec.get("mode") in {"ratio", "relations"}


def _match(spec: Any) -> bool:
    return (
        isinstance(spec, Mapping)
        and set(spec) == {"property", "values"}
        and isinstance(spec["property"], str)
        and bool(spec["property"].strip())
        and isinstance(spec["values"], list)
        and bool(spec["values"])
        and all(isinstance(item, str) and item.strip() for item in spec["values"])
        and len(spec["values"]) == len(set(spec["values"]))
    )


def check_shape(value_type: str, spec: Any) -> None:
    """Structural check of one declaration (the cross-type check is ``check_schema``)."""
    if value_type != "integer":
        raise ProgressDefinitionError("progress requires value_type integer")
    if not isinstance(spec, Mapping) or spec.get("mode") not in MODES:
        raise ProgressDefinitionError("progress needs a mode: manual, ratio or relations")
    mode = spec["mode"]
    if mode == "manual":
        if set(spec) != {"mode"}:
            raise ProgressDefinitionError("manual progress takes no other key")
        return
    if mode == "ratio":
        if (
            set(spec) != {"mode", "current", "total"}
            or not all(
                isinstance(spec[key], str) and spec[key].strip() for key in ("current", "total")
            )
            or spec["current"] == spec["total"]
        ):
            raise ProgressDefinitionError("ratio progress needs two different integer properties")
        return
    sources = spec.get("sources")
    if set(spec) != {"mode", "sources"} or not isinstance(sources, list) or not sources:
        raise ProgressDefinitionError("relations progress needs a non-empty list of sources")
    for source in sources:
        if not isinstance(source, Mapping):
            raise ProgressDefinitionError("each progress source must be an object")
        keys = set(source)
        if not {"type", "property", "direction"} <= keys or keys - {
            "type",
            "property",
            "direction",
            "done",
            "progress",
            "completion",
            "exclude",
        }:
            raise ProgressDefinitionError(
                "a progress source has type, property, direction, done or progress, and exclude"
            )
        if not all(
            isinstance(source[key], str) and source[key].strip() for key in ("type", "property")
        ):
            raise ProgressDefinitionError("a progress source names its type and property")
        if source["direction"] not in DIRECTIONS:
            raise ProgressDefinitionError("a progress source direction is incoming or outgoing")
        if sum(key in source for key in ("done", "progress", "completion")) != 1:
            raise ProgressDefinitionError(
                "a progress source counts one of done, progress or completion"
            )
        if "completion" in source and source["completion"] is not True:
            raise ProgressDefinitionError("completion is true: the related type's own completion")
        if "done" in source and not _match(source["done"]):
            raise ProgressDefinitionError("done needs a property and its unique values")
        if "progress" in source and not (
            isinstance(source["progress"], str) and source["progress"].strip()
        ):
            raise ProgressDefinitionError("progress names a property of the related type")
        if "exclude" in source and not _match(source["exclude"]):
            raise ProgressDefinitionError("exclude needs a property and its unique values")


def check_schema(schema: Mapping[str, Any]) -> None:
    """Every progress declaration names properties that exist with the right value types."""
    types = {row["id"]: row for row in schema.get("types", ())}

    def field(type_id: str, field_id: str) -> Mapping[str, Any] | None:
        return next(
            (
                item
                for item in types.get(type_id, {}).get("properties", ())
                if item["id"] == field_id
            ),
            None,
        )

    def points_to(definition: Mapping[str, Any] | None, type_id: str) -> bool:
        if definition is None or definition.get("value_type") not in _NOTE_TYPES:
            return False
        targets = (definition.get("constraints") or {}).get("target_types")
        return not targets or type_id in targets

    for type_id, row in types.items():
        for definition in row.get("properties", ()):
            spec = (definition.get("constraints") or {}).get("progress")
            if spec is None:
                continue
            where = f"property {definition['id']!r} of {type_id!r}"
            check_shape(definition.get("value_type", ""), spec)
            if spec["mode"] == "ratio":
                for key in ("current", "total"):
                    named = field(type_id, spec[key])
                    if named is None or named.get("value_type") != "integer":
                        raise ProgressDefinitionError(
                            f"{where}: {key} must be an integer property of the type"
                        )
            if spec["mode"] != "relations":
                continue
            for source in spec["sources"]:
                other = source["type"]
                if other not in types:
                    raise ProgressDefinitionError(f"{where}: unknown source type {other!r}")
                if source["direction"] == "incoming":
                    relation_ok = points_to(field(other, source["property"]), type_id)
                else:
                    relation_ok = points_to(field(type_id, source["property"]), other)
                if not relation_ok:
                    raise ProgressDefinitionError(
                        f"{where}: {source['property']!r} is not a note relation between the types"
                    )
                if "completion" in source and not _completion(types[other]):
                    raise ProgressDefinitionError(
                        f"{where}: {other!r} declares no completion to count"
                    )
                for key in ("done", "exclude"):
                    if key in source and field(other, source[key]["property"]) is None:
                        raise ProgressDefinitionError(f"{where}: {key} names an unknown property")
                if "progress" in source:
                    named = field(other, source["progress"])
                    if named is None or (named.get("constraints") or {}).get("progress") is None:
                        raise ProgressDefinitionError(
                            f"{where}: progress must name a progress property of {other!r}"
                        )


def _completion(type_definition: Mapping[str, Any]) -> Mapping[str, Any] | None:
    from odyssey_core.note_queries import completion_of  # the one schema reading of completion

    return completion_of(type_definition).get("completion")


def _ids(value: Any) -> list[str]:
    items = value if isinstance(value, list) else [value]
    return [item for item in items if isinstance(item, str) and item]


def _holds(properties: Mapping[str, Any], spec: Mapping[str, Any]) -> bool:
    value = properties.get(spec["property"])
    values = value if isinstance(value, list) else [value]
    return any(item in spec["values"] for item in values)


def _result(mode: str, state: str, percent: int | None = None, **basis: Any) -> dict[str, Any]:
    return {"mode": mode, "state": state, "value": percent, "basis": basis}


class ProgressReader:
    """Compute declared progress values over one consistent snapshot of notes.

    ``notes`` maps a stable note id to an object with ``type`` and ``properties`` (Core's
    grounded summaries). The reverse relation index is built once, on first use.

    ``graph`` (optional, #177) reads only what is reached instead: ``notes`` is then looked up
    note by note, ``graph.incoming(type, property, note_id)`` gives the notes whose property
    names that note (the notes index), and ``graph.unreadable_type(note_id)`` the type a known
    note had when it was indexed if it cannot be read now. A relation that reaches such a note
    makes the progress depending on it ``unknown`` (never computed from the readable rest).
    """

    def __init__(
        self, schema: Mapping[str, Any], notes: Mapping[str, Any], graph: Any = None
    ) -> None:
        self._notes = notes
        self._graph = graph
        self._definitions = {
            row["id"]: {
                item["id"]: item
                for item in row.get("properties", ())
                if (item.get("constraints") or {}).get("progress") is not None
            }
            for row in schema.get("types", ())
        }
        types = {row["id"]: row for row in schema.get("types", ())}
        self._completion = {
            type_id: completion
            for type_id, row in types.items()
            if (completion := _completion(row)) is not None
        }
        # «Contains»: direct children through a hierarchy property, of a type with completion.
        self._contained = [
            (type_id, item["id"], tuple((item.get("constraints") or {}).get("target_types") or ()))
            for type_id in self._completion
            for item in types[type_id].get("properties", ())
            if (item.get("constraints") or {}).get("hierarchy") is True
            and item.get("value_type") in _NOTE_TYPES
        ]
        self._incoming: dict[tuple[str, str], dict[str, list[str]]] | None = None
        self._extra_incoming: dict[tuple[str, str], dict[str, list[str]]] = {}

    def declared(self, type_id: str) -> Sequence[str]:
        return tuple(self._definitions.get(type_id, {}))

    def for_note(self, note_id: str) -> dict[str, dict[str, Any]]:
        note = self._notes.get(note_id)
        if note is None:
            return {}
        return {field_id: self.value(note_id, field_id) for field_id in self.declared(note.type)}

    def value(self, note_id: str, field_id: str) -> dict[str, Any]:
        return self._value(note_id, field_id, frozenset())

    def contained(self, note_id: str) -> dict[str, Any] | None:
        """Done over done-or-open direct hierarchy children; None when the type contains none."""
        note = self._notes.get(note_id)
        if note is None:
            return None
        sources = [
            {"type": child, "property": field, "direction": "incoming", "completion": True}
            for child, field, targets in self._contained
            if not targets or note.type in targets
        ]
        return self._count(note_id, "relations", sources, frozenset()) if sources else None

    def _incoming_index(self) -> dict[tuple[str, str], dict[str, list[str]]]:
        if self._incoming is None:
            wanted = {
                (source["type"], source["property"])
                for fields in self._definitions.values()
                for definition in fields.values()
                for source in definition["constraints"]["progress"].get("sources", ())
                if source.get("direction") == "incoming"
            } | {(child, field) for child, field, _targets in self._contained}
            index: dict[tuple[str, str], dict[str, list[str]]] = {key: {} for key in wanted}
            for source_id in sorted(self._notes):
                note = self._notes[source_id]
                for type_id, field_id in wanted:
                    if note.type == type_id:
                        for target in _ids(note.properties.get(field_id)):
                            index[(type_id, field_id)].setdefault(target, []).append(source_id)
            self._incoming = index
        return self._incoming

    def _incoming_for(self, key: tuple[str, str]) -> dict[str, list[str]]:
        if self._graph is not None:  # read on demand, once per relation and note
            if key not in self._extra_incoming:
                self._extra_incoming[key] = _GraphIncoming(self._graph, key)
            return self._extra_incoming[key]
        index = self._incoming_index()
        if key in index:
            return index[key]
        if key not in self._extra_incoming:
            found: dict[str, list[str]] = {}
            for source_id in sorted(self._notes):
                note = self._notes[source_id]
                if note.type == key[0]:
                    for target in _ids(note.properties.get(key[1])):
                        found.setdefault(target, []).append(source_id)
            self._extra_incoming[key] = found
        return self._extra_incoming[key]

    def related(self, note_id: str, source: Mapping[str, Any]) -> list[str]:
        """The notes one declared relations source reaches from this note, in a stable order."""
        if source["direction"] == "incoming":
            candidates = self._incoming_for((source["type"], source["property"])).get(note_id, [])
        else:
            candidates = _ids(self._notes[note_id].properties.get(source["property"]))
        found: list[str] = []
        for related_id in candidates:
            other = self._notes.get(related_id)
            if other is None or other.type != source["type"] or related_id in found:
                continue
            if (
                self._graph is not None
                and source["direction"] == "incoming"
                and note_id not in _ids(other.properties.get(source["property"]))
            ):
                continue  # indexed relation the note's current Markdown no longer holds
            if "exclude" in source and _holds(other.properties, source["exclude"]):
                continue
            found.append(related_id)
        return found

    def unreadable_related(self, note_id: str, source: Mapping[str, Any]) -> list[str]:
        """The notes this source names that are known (indexed with the source's type) but cannot
        be read now; always empty without a ``graph``."""
        if self._graph is None:
            return []
        if source["direction"] == "incoming":
            candidates = self._incoming_for((source["type"], source["property"])).get(note_id, [])
        else:
            candidates = _ids(self._notes[note_id].properties.get(source["property"]))
        return [
            related_id
            for related_id in dict.fromkeys(candidates)
            if self._notes.get(related_id) is None
            and self._graph.unreadable_type(related_id) == source["type"]
        ]

    def relation_sources(self, type_id: str) -> list[Mapping[str, Any]]:
        """Every relations source the type's progress properties declare, in schema order."""
        return [
            source
            for definition in self._definitions.get(type_id, {}).values()
            if definition["constraints"]["progress"]["mode"] == "relations"
            for source in definition["constraints"]["progress"]["sources"]
        ]

    def scope(
        self,
        root_id: str,
        *,
        also: Sequence[Mapping[str, Any]] = (),
        exclude: Sequence[str] = (),
        limit: int = 200,
        depth: int = 8,
    ) -> dict[str, Any]:
        """The notes linked to ``root_id`` by declared relations, breadth first and bounded.

        ``members`` (root excluded) are in discovery order; ``excluded`` are the ``exclude``
        notes actually met (their branch is not followed); ``omitted`` counts the notes met
        once ``limit`` was reached; ``unreadable`` are linked notes known but not readable now
        (their branch cannot be followed: the state is then ``partial``). A cycle simply meets a
        note already seen.
        """
        if self._notes.get(root_id) is None:
            return {"state": "root_missing", "root": root_id, "members": [], "excluded": [],
                    "omitted": 0, "unreadable": []}  # fmt: skip
        cut = set(exclude) - {root_id}
        seen, members, excluded, omitted = {root_id}, [], [], set()
        unreadable: list[str] = []
        frontier = [root_id]
        for _level in range(depth):
            following: list[str] = []
            for note_id in frontier:
                note_type = self._notes[note_id].type
                sources = [*self.relation_sources(note_type),
                           *(row for row in also if row.get("on") == note_type)]  # fmt: skip
                for source in sources:
                    for related_id in self.unreadable_related(note_id, source):
                        if related_id not in seen and related_id not in cut:
                            seen.add(related_id)
                            unreadable.append(related_id)
                    for related_id in self.related(note_id, source):
                        if related_id in seen:
                            continue
                        if related_id in cut:
                            seen.add(related_id)
                            excluded.append(related_id)
                        elif len(members) >= limit:
                            omitted.add(related_id)
                        else:
                            seen.add(related_id)
                            members.append(related_id)
                            following.append(related_id)
            if not following:
                break
            frontier = following
        return {"state": "partial" if unreadable else "ok", "root": root_id, "members": members,
                "excluded": excluded, "omitted": len(omitted), "unreadable": unreadable}  # fmt: skip

    def _value(
        self, note_id: str, field_id: str, path: frozenset[tuple[str, str]]
    ) -> dict[str, Any]:
        note = self._notes[note_id]
        definition = self._definitions.get(note.type, {}).get(field_id)
        if definition is None:
            raise KeyError(field_id)
        spec = definition["constraints"]["progress"]
        mode = spec["mode"]
        properties = note.properties
        if mode == "manual":
            constraints = definition.get("constraints") or {}
            low, high = constraints.get("minimum", 0), constraints.get("maximum", 100)
            stored = properties.get(field_id)
            if not is_integer(stored) or high <= low or not low <= stored <= high:
                return _result(mode, "not_computable")
            percent = int(round_half_away(100 * (stored - low) / (high - low)))
            return _result(mode, "ok", percent, value=stored, minimum=low, maximum=high)
        if mode == "ratio":
            current, total = properties.get(spec["current"]), properties.get(spec["total"])
            if not is_integer(current) or not is_integer(total) or total <= 0 or current < 0:
                return _result(mode, "not_computable")
            percent = int(round_half_away(100 * current / total))
            return _result(mode, "ok", percent, current=current, total=total)
        return self._count(note_id, mode, spec["sources"], path | {(note_id, field_id)})

    def _count(
        self,
        note_id: str,
        mode: str,
        sources: Sequence[Mapping[str, Any]],
        path: frozenset[tuple[str, str]],
    ) -> dict[str, Any]:
        counted: dict[str, float] = {}
        done = 0
        for source in sources:
            if self.unreadable_related(note_id, source):
                return _result(mode, "unknown")  # a counted note cannot be read now
            for related_id in self.related(note_id, source):
                other = self._notes[related_id]
                if related_id in counted:
                    continue
                if "done" in source or "completion" in source:
                    if "done" in source:
                        finished = _holds(other.properties, source["done"])
                    else:
                        completion = self._completion.get(other.type)
                        status = other.properties.get(completion["status"]) if completion else None
                        if completion is None or (
                            status != completion["done"] and status not in completion["open"]
                        ):
                            continue  # neither done nor open (e.g. cancelled): left out
                        finished = status == completion["done"]
                    done += int(finished)
                    counted[related_id] = 1.0 if finished else 0.0
                    continue
                if (related_id, source["progress"]) in path:
                    return _result(mode, "cycle")
                child = self._value(related_id, source["progress"], path)
                if child["state"] in {"cycle", "unknown"}:
                    return _result(mode, child["state"])
                if child["state"] == "ok":
                    counted[related_id] = min(child["value"], 100) / 100
        if not counted:
            return _result(mode, "not_computable", counted=0)
        percent = int(round_half_away(100 * sum(counted.values()) / len(counted)))
        return _result(mode, "ok", percent, counted=len(counted), done=done)


class _GraphIncoming(dict):
    """``{note_id: [source ids]}`` for one incoming relation, read from the graph on demand."""

    def __init__(self, graph: Any, key: tuple[str, str]) -> None:
        super().__init__()
        self._graph, self._key = graph, key

    def get(self, note_id: str, default: Any = None) -> list[str]:  # type: ignore[override]
        if note_id not in self:
            self[note_id] = list(self._graph.incoming(self._key[0], self._key[1], note_id))
        return dict.get(self, note_id, default)
