"""Deterministically lower validated semantic WRITE proposals to existing Core actions."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import Any

from .atomic_facts import FactReference
from .notes.validation import NoteValidationError, validate_field_value
from .request_planning import (
    KnowledgeReference,
    KnowledgeUnit,
    PlannerClarification,
    PropertyChange,
    RequestPlan,
    SelectionCriteria,
    WriteAction,
)
from .temporal import TemporalValueError, calendar_day_id, normalize_iso_date

_FACT_REFERENCE = re.compile(r"\{(r\d+)\|([^{}]+)\}")
_FACT_REFERENCE_START = re.compile(r"\{(r\d+)([|}])")


class WriteProposalError(ValueError):
    """Indicate a structured stage proposal that cannot safely lower to Core."""


def expand_collection_bindings(
    bindings: Sequence[Mapping[str, Any]], plain_refs: Sequence[str] = ()
) -> tuple[list[Mapping[str, Any]], dict[str, tuple[str, ...]]]:
    """Apply the canonical deterministic collection-to-member ref expansion."""
    ordinary = [row for row in bindings if row.get("state") != "collection"]
    used_refs = {row.get("ref") for row in bindings} | set(plain_refs)
    next_index = (
        max(
            (
                int(ref[1:])
                for ref in used_refs
                if isinstance(ref, str) and re.fullmatch(r"r\d+", ref)
            ),
            default=-1,
        )
        + 1
    )
    existing = {
        row["stable_id"]: row["ref"]
        for row in ordinary
        if row.get("state") in {"existing", "self"} and isinstance(row.get("stable_id"), str)
    }
    collections: dict[str, tuple[str, ...]] = {}
    for collection in bindings:
        if collection.get("state") != "collection":
            continue
        member_refs = []
        for member in collection.get("members", ()):
            stable_id = member["stable_id"]
            if stable_id not in existing:
                member_ref = f"r{next_index}"
                next_index += 1
                existing[stable_id] = member_ref
                ordinary.append(
                    {**member, "ref": member_ref, "state": "existing", "mention": member["name"]}
                )
            member_refs.append(existing[stable_id])
        collections[collection["ref"]] = tuple(dict.fromkeys(member_refs))
    return ordinary, collections


def _materialize_provisional_references(
    text: str,
    bindings: Mapping[str, Mapping[str, Any]],
    plain_mentions: Mapping[str, str],
    collections: Mapping[str, Sequence[str]] | None = None,
    pending_mentions: Mapping[str, str] | None = None,
    group_references: list[FactReference] | None = None,
) -> str:
    """Resolve canonical placeholders and nested identifying mentions before lowering."""
    collections = collections or {}
    pending_mentions = pending_mentions or {}

    def read_marker(start: int) -> tuple[str, str, bool, int]:
        opening = _FACT_REFERENCE_START.match(text, start)
        if opening is None:
            raise WriteProposalError("Fact contains an unrecognized reference marker")
        ref = opening.group(1)
        if ref not in bindings and ref not in plain_mentions and ref not in pending_mentions:
            raise WriteProposalError("Fact refers to an identity without an approved binding")
        cursor = opening.end()
        if opening.group(2) == "}":
            label = (
                bindings[ref]["name"]
                if ref in bindings
                else plain_mentions[ref]
                if ref in plain_mentions
                else pending_mentions[ref]
            )
            if not label.strip():
                raise WriteProposalError("Fact reference requires valid visible text")
            return ref, label, True, cursor
        visible: list[str] = []
        nested = False
        while cursor < len(text):
            char = text[cursor]
            if char == "}":
                label = "".join(visible)
                if not label.strip():
                    raise WriteProposalError("Fact contains an unrecognized reference marker")
                return ref, label, nested, cursor + 1
            if char == "{":
                _, label, _, cursor = read_marker(cursor)
                visible.append(label)
                nested = True
            else:
                visible.append(char)
                cursor += 1
        raise WriteProposalError("Fact contains an unrecognized reference marker")

    result: list[str] = []
    cursor = 0
    while cursor < len(text):
        char = text[cursor]
        if char == "{":
            ref, label, canonical, cursor = read_marker(cursor)
            if ref in collections and group_references is not None:
                # Store membership independently of wording; the current fact retains its literal mention.
                group_id = f"{ref}:{cursor}"
                group_references.extend(
                    FactReference(
                        "collection_member", label, bindings[member]["stable_id"], group_id=group_id
                    )
                    for member in collections[ref]
                )
                result.append(label)
            elif ref in collections:
                # The original quantified mention remains factual wording; the
                # parenthesis records its concrete membership at write time.
                links = ", ".join(
                    "{" + member + "|" + bindings[member]["name"] + "}"
                    for member in collections[ref]
                )
                result.append(label + (" (" + links + ")" if links else ""))
            elif ref in bindings:
                if canonical:
                    label = bindings[ref]["name"]
                if not label.strip() or "{" in label or "}" in label:
                    raise WriteProposalError("Fact reference requires valid visible text")
                result.append("{" + ref + "|" + label + "}")
            elif ref in pending_mentions:
                result.append(label)
            else:
                # A non-independent outer mention keeps its original wording;
                # no inner marker becomes an independent link here.
                if "{" in label or "}" in label:
                    raise WriteProposalError("Fact contains an unrecognized reference marker")
                result.append(label)
        elif char == "}":
            raise WriteProposalError("Fact contains an unrecognized reference marker")
        else:
            result.append(char)
            cursor += 1
    return "".join(result)


def lower_write_proposal(
    *,
    bindings: Sequence[Mapping[str, Any]],
    fact_result: Mapping[str, Any],
    property_result: Any,
    schema: Mapping[str, Any],
    occurrence_date: str | None,
    calendar_date: str | None = None,
    plain_refs: frozenset[str] = frozenset(),
    plain_mentions: Mapping[str, str] | None = None,
    reference_unit_indexes: dict[str, int] | None = None,
    implicit_fact_references: tuple[FactReference, ...] = (),
    group_refs: frozenset[str] = frozenset(),
) -> RequestPlan | PlannerClarification:
    """Compile Nova Facts and Vesta Properties into one existing validated WRITE action.

    The function makes no semantic choice: destination comes from Polaris, factual wording from
    Nova Facts, property changes from Properties, and identity decisions from Atlas/Gaia bindings.
    It performs only deterministic contract checks, local-reference lowering, and Core data-shape
    construction. ``calendar_date`` is a destination resource key supplied by Polaris;
    ``occurrence_date`` is the legacy occurrence-based Calendar routing argument.
    Do not infer the latter from the former.
    """
    if fact_result.get("clarification") is not None:
        return PlannerClarification("WRITE_CLARIFICATION")
    if not isinstance(bindings, Sequence) or isinstance(bindings, (str, bytes)):
        raise WriteProposalError("WRITE bindings must be an ordered sequence")
    if not isinstance(fact_result, Mapping):
        raise WriteProposalError("Facts result must be an object")

    definitions = {
        row.get("id"): row
        for row in schema.get("types", ())
        if isinstance(row, Mapping) and isinstance(row.get("id"), str)
    }
    # Expand collection link targets using the same single-identity lowering.
    # A set is never a note or an ordinary fact owner.
    collections = {}
    collection_mentions = {}
    if any(not isinstance(row, Mapping) for row in bindings):
        raise WriteProposalError("WRITE binding is malformed")
    ordinary, collections = expand_collection_bindings(bindings, plain_refs)
    unresolved_by_ref = {
        row["ref"]: row
        for row in ordinary
        if isinstance(row.get("ref"), str)
        and row.get("state") in {"unresolved", "ambiguous", "clarify"}
    }
    ambiguous_required_refs: list[str] = []
    for collection in bindings:
        if collection.get("state") == "collection":
            collection_mentions[collection["ref"]] = collection["mention"]
    binding_by_ref: dict[str, Mapping[str, Any]] = {}
    for binding in ordinary:
        if not isinstance(binding, Mapping):
            raise WriteProposalError("WRITE binding is malformed")
        ref, state, note_type = binding.get("ref"), binding.get("state"), binding.get("type")
        # A non-approved identity is irrelevant unless a fact destination/reference
        # or property actually consumes it. Keep it out of authorized targets; the
        # existing lowering below fails if a required marker/destination has no
        # approved binding, while unrelated valid facts can still proceed.
        if state in {"unresolved", "ambiguous", "clarify"}:
            continue
        if (
            not isinstance(ref, str)
            or not re.fullmatch(r"r\d+", ref)
            or ref in binding_by_ref
            or state not in {"existing", "new", "self"}
            or not isinstance(note_type, str)
            or note_type not in definitions
            or not isinstance(binding.get("mention"), str)
            or not isinstance(binding.get("name"), str)
        ):
            raise WriteProposalError("WRITE binding violates the active NoteSchema")
        if state in {"existing", "self"} and not isinstance(binding.get("stable_id"), str):
            raise WriteProposalError("Existing Atlas binding requires its stable ID")
        binding_by_ref[ref] = binding

    # Local references may resolve to the same Atlas identity, or Gaia may explicitly
    # point one approved new identity at another local ref. Keep every local ref for
    # labels and metadata while compiling one canonical Core target per identity.
    stable_id_refs: dict[str, str] = {}
    for ref, binding in binding_by_ref.items():
        if binding.get("state") not in {"existing", "self"}:
            continue
        stable_id = binding["stable_id"]
        prior_ref = stable_id_refs.get(stable_id)
        if prior_ref is not None:
            prior = binding_by_ref[prior_ref]
            if prior.get("type") != binding.get("type"):
                raise WriteProposalError("Atlas stable ID has inconsistent NoteSchema types")
            if binding.get("state") == "self" and prior.get("state") != "self":
                stable_id_refs[stable_id] = ref
        else:
            stable_id_refs[stable_id] = ref

    canonical_refs: dict[str, str] = {}

    def canonical_ref(ref: str, trail: frozenset[str] = frozenset()) -> str:
        if ref in canonical_refs:
            return canonical_refs[ref]
        if ref not in binding_by_ref:
            raise WriteProposalError("Identity correspondence refers to an unknown local ref")
        if ref in trail:
            raise WriteProposalError("Identity correspondence contains a cycle")
        binding = binding_by_ref[ref]
        explicit_ref = binding.get("identity_ref")
        if explicit_ref is not None:
            if (
                not isinstance(explicit_ref, str)
                or explicit_ref == ref
                or explicit_ref not in binding_by_ref
            ):
                raise WriteProposalError("Identity correspondence has an invalid local ref")
            target = binding_by_ref[explicit_ref]
            if target.get("state") not in {"existing", "new"}:
                raise WriteProposalError("Identity correspondence target is not approved")
            result_ref = canonical_ref(explicit_ref, trail | {ref})
            if binding.get("type") != binding_by_ref[result_ref].get("type"):
                raise WriteProposalError(
                    "Identity correspondence has incompatible NoteSchema types"
                )
        elif binding.get("state") in {"existing", "self"}:
            result_ref = stable_id_refs[binding["stable_id"]]
        else:
            result_ref = ref
        canonical_refs[ref] = result_ref
        return result_ref

    for ref in binding_by_ref:
        canonical_ref(ref)
    # Collections retain local refs from Hermes; reduce members through the same
    # identity map used by facts and properties so aliases do not fan out twice.
    collections = {
        ref: tuple(dict.fromkeys(canonical_refs.get(member, member) for member in members))
        for ref, members in collections.items()
    }

    fact = fact_result.get("fact")
    if fact is not None and (
        not isinstance(fact, Mapping)
        or set(fact) != {"destination", "text"}
        or not isinstance(fact.get("text"), str)
        or not fact["text"].strip()
        or not isinstance(fact.get("destination"), str)
    ):
        raise WriteProposalError("Facts result has an invalid fact contract")
    property_changes = (
        property_result.get("properties") if isinstance(property_result, Mapping) else None
    )
    property_result_incomplete = (
        not isinstance(property_result, Mapping)
        or property_result.get("clarification") is not None
        or not isinstance(property_changes, Sequence)
        or isinstance(property_changes, (str, bytes))
    )
    if not isinstance(property_changes, Sequence) or isinstance(property_changes, (str, bytes)):
        property_changes = ()
    property_not_applied = property_result_incomplete

    # Every link target, the fact owner, and each property target gets one canonical unit.
    refs_in_fact: list[str] = []
    pending_fact_references: list[FactReference] = []
    pending_mentions: dict[str, str] = {}
    group_references: list[FactReference] = []
    if fact is not None:
        if any(not members for members in collections.values()):
            return PlannerClarification("WRITE_EMPTY_COLLECTION")
        for match in _FACT_REFERENCE_START.finditer(fact["text"]):
            unresolved = unresolved_by_ref.get(match.group(1))
            if unresolved is not None:
                candidates = unresolved.get("candidate_ids")
                exact = _FACT_REFERENCE.match(fact["text"], match.start())
                mention = exact.group(2) if exact is not None else unresolved.get("mention")
                if isinstance(mention, str) and mention.strip():
                    pending_mentions[match.group(1)] = mention
                    pending_fact_references.append(
                        FactReference(
                            role="collection_member"
                            if match.group(1) in group_refs
                            else "pending_reference",
                            mention=mention,
                            group_id=f"{match.group(1)}:{match.start()}"
                            if match.group(1) in group_refs
                            else None,
                            target_id=None,
                            description=unresolved.get("description")
                            if isinstance(unresolved.get("description"), str)
                            else None,
                            reason=unresolved.get("evidence")
                            if isinstance(unresolved.get("evidence"), str)
                            else None,
                            candidate_ids=tuple(
                                item for item in candidates if isinstance(item, str)
                            )
                            if isinstance(candidates, Sequence)
                            and not isinstance(candidates, (str, bytes))
                            else (),
                        )
                    )
        discarded = {ref: (plain_mentions or {}).get(ref, "") for ref in plain_refs}
        fact = {
            **fact,
            "text": _materialize_provisional_references(
                fact["text"],
                binding_by_ref,
                {**discarded, **collection_mentions},
                collections,
                pending_mentions,
                group_references if fact["destination"] not in collections else None,
            ),
        }
        for match in _FACT_REFERENCE.finditer(fact["text"]):
            ref = match.group(1)
            if ref not in binding_by_ref:
                raise WriteProposalError("Fact refers to an identity without an approved binding")
            if ref not in refs_in_fact:
                refs_in_fact.append(ref)
        residue = _FACT_REFERENCE.sub("", fact["text"])
        if "{" in residue or "}" in residue:
            raise WriteProposalError("Fact contains an unrecognized reference marker")

    owner_ref = fact.get("destination") if fact is not None else None
    if isinstance(owner_ref, str) and owner_ref in canonical_refs:
        owner_ref = canonical_refs[owner_ref]
        fact = {**fact, "destination": owner_ref}
    collection_owner_refs = collections.get(owner_ref, ()) if isinstance(owner_ref, str) else ()
    owner_refs = set(collection_owner_refs or ((owner_ref,) if owner_ref is not None else ()))
    additional_owners = fact_result.get("owner_destinations", ())
    if not isinstance(additional_owners, Sequence) or isinstance(additional_owners, (str, bytes)):
        raise WriteProposalError("WRITE owner destinations must be a sequence")
    if any(not isinstance(ref, str) or ref not in binding_by_ref for ref in additional_owners):
        raise WriteProposalError("WRITE owner destination has no confirmed binding")
    if owner_ref != "calendar" and not collection_owner_refs:
        owner_refs.update(canonical_refs.get(ref, ref) for ref in additional_owners)
    owner_facts = fact_result.get("owner_facts", ())
    owner_texts: dict[str, str] = {}
    owner_pending_metadata: dict[str, tuple[FactReference, ...]] = {}
    if collection_owner_refs or len(owner_refs) > 1:
        if not isinstance(owner_facts, Sequence) or isinstance(owner_facts, (str, bytes)):
            raise WriteProposalError("Distributed WRITE requires one fact per confirmed owner")
        for row in owner_facts:
            if (
                not isinstance(row, Mapping)
                or set(row) != {"destination", "text"}
                or not isinstance(row.get("destination"), str)
                or not isinstance(row.get("text"), str)
                or not row["text"].strip()
                or canonical_refs.get(row["destination"], row["destination"]) in owner_texts
            ):
                raise WriteProposalError("Distributed WRITE owner fact is incomplete or duplicated")
            owner_ref_for_text = canonical_refs.get(row["destination"], row["destination"])
            owner_text = row["text"]
            owner_pending_mentions: dict[str, str] = {}
            owner_pending_rows: list[FactReference] = []
            owner_group_rows: list[FactReference] = []
            for match in _FACT_REFERENCE_START.finditer(owner_text):
                unresolved = unresolved_by_ref.get(match.group(1))
                if unresolved is None:
                    continue
                candidates = unresolved.get("candidate_ids")
                exact = _FACT_REFERENCE.match(owner_text, match.start())
                mention = exact.group(2) if exact is not None else unresolved.get("mention")
                if isinstance(mention, str) and mention.strip():
                    owner_pending_mentions[match.group(1)] = mention
                    owner_pending_rows.append(
                        FactReference(
                            role=(
                                "collection_member"
                                if match.group(1) in group_refs
                                else "pending_reference"
                            ),
                            mention=mention,
                            group_id=(
                                f"{match.group(1)}:{match.start()}"
                                if match.group(1) in group_refs
                                else None
                            ),
                            target_id=None,
                            description=unresolved.get("description")
                            if isinstance(unresolved.get("description"), str)
                            else None,
                            reason=unresolved.get("evidence")
                            if isinstance(unresolved.get("evidence"), str)
                            else None,
                            candidate_ids=tuple(
                                item for item in candidates if isinstance(item, str)
                            )
                            if isinstance(candidates, Sequence)
                            and not isinstance(candidates, (str, bytes))
                            else (),
                        )
                    )
            owner_text = _materialize_provisional_references(
                owner_text,
                binding_by_ref,
                {
                    **{ref: (plain_mentions or {}).get(ref, "") for ref in plain_refs},
                    **collection_mentions,
                },
                collections,
                owner_pending_mentions,
                owner_group_rows,
            )
            for match in _FACT_REFERENCE.finditer(owner_text):
                ref = match.group(1)
                if ref not in binding_by_ref:
                    raise WriteProposalError(
                        "Owner fact refers to an identity without an approved binding"
                    )
                if ref not in refs_in_fact:
                    refs_in_fact.append(ref)
            residue = _FACT_REFERENCE.sub("", owner_text)
            if "{" in residue or "}" in residue:
                raise WriteProposalError("Owner fact contains an unrecognized reference marker")
            owner_texts[owner_ref_for_text] = owner_text
            owner_pending_metadata[owner_ref_for_text] = tuple(
                owner_pending_rows + owner_group_rows
            )
        if set(owner_texts) != owner_refs or not owner_refs:
            raise WriteProposalError(
                "Distributed WRITE does not cover the complete confirmed owner set"
            )
    calendar_destination = owner_ref == "calendar"
    if (
        owner_ref is not None
        and not calendar_destination
        and owner_ref not in collections
        and owner_ref not in binding_by_ref
    ):
        unresolved = unresolved_by_ref.get(owner_ref)
        if unresolved is not None:
            candidates = unresolved.get("candidate_ids")
            if (
                unresolved.get("state") in {"ambiguous", "clarify"}
                and isinstance(candidates, Sequence)
                and not isinstance(candidates, (str, bytes))
                and candidates
                and isinstance(unresolved.get("type"), str)
                and unresolved["type"] in definitions
                and isinstance(unresolved.get("mention"), str)
            ):
                binding_by_ref[owner_ref] = {
                    **unresolved,
                    "name": unresolved.get("name") or unresolved["mention"],
                }
                ambiguous_required_refs.append(owner_ref)
                # The ambiguous destination is a required resume-plan target even
                # though it is not an approved identity binding.
                canonical_refs[owner_ref] = owner_ref
            else:
                mention = unresolved.get("mention")
                evidence = unresolved.get("evidence")
                message = (
                    f"No se puede confirmar de forma única el destino «{mention}»."
                    if isinstance(mention, str)
                    else "No se puede confirmar de forma única el destino del hecho."
                )
                if isinstance(evidence, str) and evidence.strip():
                    message += " " + evidence.strip()
                return PlannerClarification("WRITE_CLARIFICATION", message)
        if owner_ref not in binding_by_ref:
            return PlannerClarification(
                "WRITE_DESTINATION_UNRESOLVED",
                "No se ha podido confirmar una nota de destino para este hecho. ¿Qué nota quieres actualizar?",
            )
    if calendar_destination:
        try:
            # Polaris supplies the destination day, not necessarily the event day.
            # Older callers supply an occurrence date as the destination key.
            calendar_date = normalize_iso_date(
                calendar_date if calendar_date is not None else occurrence_date
            )
        except TemporalValueError:
            return PlannerClarification("CALENDAR_DATE_UNAVAILABLE")

    property_rows: dict[str, list[PropertyChange]] = {}
    property_operation_kinds: dict[tuple[str, str], str] = {}
    conflicted_property_fields: set[tuple[str, str]] = set()
    for row in property_changes:
        if not isinstance(row, Mapping) or set(row) != {"target_ref", "field", "op", "value"}:
            property_not_applied = True
            continue
        ref, field, op, value = row["target_ref"], row["field"], row["op"], row["value"]
        if isinstance(ref, str):
            ref = canonical_refs.get(ref, ref)
        if ref in collections:
            property_not_applied = True
            continue
        if isinstance(ref, str) and ref in unresolved_by_ref:
            unresolved = unresolved_by_ref[ref]
            candidates = unresolved.get("candidate_ids")
            if (
                fact is None
                and unresolved.get("state") in {"ambiguous", "clarify"}
                and isinstance(candidates, Sequence)
                and not isinstance(candidates, (str, bytes))
                and candidates
                and isinstance(unresolved.get("type"), str)
                and unresolved["type"] in definitions
                and isinstance(unresolved.get("mention"), str)
            ):
                binding_by_ref[ref] = {
                    **unresolved,
                    "name": unresolved.get("name") or unresolved["mention"],
                }
                ambiguous_required_refs.append(ref)
                canonical_refs[ref] = ref
            else:
                property_not_applied = True
                continue
        # Gaia explicitly decided that this mention has no independent note.
        # Its factual wording survives, but there is no property target to materialize.
        if ref in plain_refs:
            continue
        binding = binding_by_ref.get(ref) if isinstance(ref, str) else None
        if (
            binding is None
            or not isinstance(field, str)
            or op not in {"set", "remove", "add_member", "remove_member"}
        ):
            property_not_applied = True
            continue
        operation_kind = "member" if op in {"add_member", "remove_member"} else "whole"
        property_key = (ref, field)
        prior_kind = property_operation_kinds.get(property_key)
        if prior_kind is not None and prior_kind != operation_kind:
            property_not_applied = True
            conflicted_property_fields.add(property_key)
            continue
        property_operation_kinds[property_key] = operation_kind
        note_type = definitions[binding["type"]]
        prop = next(
            (
                item
                for item in note_type.get("properties", ())
                if isinstance(item, Mapping) and item.get("id") == field
            ),
            None,
        )
        if prop is None:
            property_not_applied = True
            continue
        value_type = prop.get("value_type")
        if value_type in {"note", "array[note]"} and op != "remove":
            if op in {"add_member", "remove_member"} and value_type != "array[note]":
                property_not_applied = True
                continue
            requested_refs = value if op == "set" and value_type == "array[note]" else [value]
            if op == "set" and value_type == "note":
                requested_refs = [value]
            if not isinstance(requested_refs, Sequence) or isinstance(requested_refs, (str, bytes)):
                property_not_applied = True
                continue
            resolved_ids: list[str] = []
            allowed_target_types = prop.get("constraints", {}).get("target_types")
            unresolved_value = False
            for target_ref in requested_refs:
                if isinstance(target_ref, str):
                    target_ref = canonical_refs.get(target_ref, target_ref)
                target_binding = (
                    binding_by_ref.get(target_ref) if isinstance(target_ref, str) else None
                )
                if (
                    target_binding is None
                    or target_binding.get("state") not in {"existing", "self"}
                    or not isinstance(target_binding.get("stable_id"), str)
                    or allowed_target_types is not None
                    and target_binding.get("type") not in allowed_target_types
                ):
                    unresolved_value = True
                    break
                resolved_ids.append(target_binding["stable_id"])
            if unresolved_value:
                property_not_applied = True
                continue
            if op == "set" and value_type == "array[note]":
                resolved_ids = list(dict.fromkeys(resolved_ids))
            value = resolved_ids if op == "set" and value_type == "array[note]" else resolved_ids[0]
        elif op in {"add_member", "remove_member"}:
            property_not_applied = True
            continue
        if op == "remove":
            if value is not None:
                property_not_applied = True
                continue
        else:
            try:
                validation_definition = dict(prop)
                if op in {"add_member", "remove_member"}:
                    validation_definition["value_type"] = "note"
                validate_field_value(field, value, validation_definition)
            except NoteValidationError:
                property_not_applied = True
                continue
        proposed_change = PropertyChange(field, op, value)
        prior_changes = property_rows.setdefault(ref, [])
        same_field_changes = [change for change in prior_changes if change.field == field]
        duplicate = next(
            (change for change in same_field_changes if change == proposed_change), None
        )
        if duplicate is not None:
            continue
        if operation_kind == "whole" and same_field_changes:
            property_not_applied = True
            conflicted_property_fields.add(property_key)
            continue
        if operation_kind == "member" and any(
            change.value == value and change.op != op for change in same_field_changes
        ):
            property_not_applied = True
            conflicted_property_fields.add(property_key)
            continue
        prior_changes.append(proposed_change)

    if conflicted_property_fields:
        for ref, field in conflicted_property_fields:
            property_rows[ref] = [
                change for change in property_rows.get(ref, ()) if change.field != field
            ]

    root_refs = tuple(dict.fromkeys(canonical_refs.values()))
    canonical_bindings = {ref: binding_by_ref[ref] for ref in root_refs}
    for ref, root_ref in canonical_refs.items():
        if ref == root_ref:
            continue
        alias = binding_by_ref[ref]
        binding_by_ref[ref] = {
            **canonical_bindings[root_ref],
            "ref": ref,
            "mention": alias.get("mention", canonical_bindings[root_ref].get("mention")),
            "description": alias.get(
                "description", canonical_bindings[root_ref].get("description")
            ),
            "identity_ref": root_ref,
        }
    refs = list(root_refs)
    unit_index = {ref: index for index, ref in enumerate(refs)}
    unit_index.update({ref: unit_index[root] for ref, root in canonical_refs.items()})
    units: list[KnowledgeUnit] = []
    atlas_bindings: list[tuple[int, str]] = []
    authorized_new_targets: list[tuple[int, str, str]] = []
    for ref in refs:
        binding = binding_by_ref[ref]
        state = binding["state"]
        note_type = binding["type"]
        mention = binding["mention"]
        name = binding["name"]
        is_owner = ref in owner_refs
        changes = tuple(property_rows.get(ref, ()))
        has_fact = is_owner
        intent = "record" if has_fact or state == "new" else ("amend" if changes else "record")
        query = mention
        entity = name
        if definitions[note_type].get("managed_by") == "calendar" and state in {"existing", "self"}:
            # Calendar identity is a deterministic application resource key.
            # Never pass the natural-language mention to Calendar's date parser.
            stable_id = binding["stable_id"]
            try:
                query = normalize_iso_date(stable_id.removeprefix("date:"))
                if calendar_day_id(query) != stable_id:
                    raise TemporalValueError("Calendar Day identity is not canonical")
            except TemporalValueError as error:
                raise WriteProposalError(
                    "Calendar binding has no canonical day identity"
                ) from error
            entity = None
        target = SelectionCriteria(
            entity=entity,
            query=query,
            type=note_type,
            filters=(),
            link_scope=None,
            self_target="self" if state == "self" else None,
            # Gaia's NoteSchema selection is not user-declared type evidence.
            type_explicit=False,
        )
        references: tuple[KnowledgeReference, ...] = ()
        facts: tuple[str, ...] = ()
        if has_fact:
            assert fact is not None
            link_rows: list[KnowledgeReference] = []
            fact_text = owner_texts.get(ref, fact["text"])

            def lower_marker(match: re.Match[str], owner_ref_for_link: str = ref) -> str:
                linked_ref = canonical_refs.get(match.group(1), match.group(1))
                # The owning note supplies its own identity; never self-link a fact.
                if (
                    collection_owner_refs or len(owner_refs) > 1
                ) and linked_ref == owner_ref_for_link:
                    return match.group(2)
                # Each marker is an occurrence with its own visible wording. Reusing
                # one ref for distinct aliases must not collapse their labels.
                link_rows.append(  # noqa: B023
                    KnowledgeReference(
                        target_index=unit_index[linked_ref],
                        role="reference",
                        mention=match.group(2),
                    )
                )
                return f"{{{{ref:{len(link_rows) - 1}}}}}"  # noqa: B023

            lowered = _FACT_REFERENCE.sub(lower_marker, fact_text)
            references = tuple(link_rows)
            facts = (lowered,)
        fact_metadata = (
            owner_pending_metadata.get(ref, ())
            if collection_owner_refs or len(owner_refs) > 1
            else tuple(pending_fact_references) + tuple(group_references)
        )
        owner_id = binding.get("stable_id") if has_fact else None
        if has_fact:
            fact_metadata += tuple(
                reference
                for reference in implicit_fact_references
                if reference.target_id is None or reference.target_id != owner_id
            )
        lookup_only = not has_fact and not changes and state != "new"
        units.append(
            KnowledgeUnit(
                target=target,
                intent=intent,
                properties=changes,
                tag_changes=(),
                facts=facts,
                references=references,
                reference_lookup_only=lookup_only,
                fact_references_by_fact=(fact_metadata,) if has_fact else (),
            )
        )
        if state in {"existing", "self"}:
            atlas_bindings.append((unit_index[ref], binding["stable_id"]))
        elif state == "new":
            authorized_new_targets.append((unit_index[ref], name, note_type))

    if calendar_destination:
        calendar_target = SelectionCriteria(
            entity=None,
            query=calendar_date,
            type="calendar_day",
            filters=(),
            link_scope=None,
        )
        assert fact is not None
        link_rows: list[KnowledgeReference] = []

        def lower_calendar_marker(match: re.Match[str]) -> str:
            ref = match.group(1)
            link_rows.append(
                KnowledgeReference(
                    target_index=unit_index[ref], role="reference", mention=match.group(2)
                )
            )
            return f"{{{{ref:{len(link_rows) - 1}}}}}"

        calendar_fact = _FACT_REFERENCE.sub(lower_calendar_marker, fact["text"])
        units.append(
            KnowledgeUnit(
                target=calendar_target,
                intent="record",
                properties=(),
                tag_changes=(),
                facts=(calendar_fact,),
                references=tuple(link_rows),
                occurrence_date=occurrence_date,
                fact_references_by_fact=(
                    tuple(pending_fact_references)
                    + tuple(group_references)
                    + tuple(implicit_fact_references),
                ),
            )
        )

    if not units or all(unit.reference_lookup_only for unit in units):
        return PlannerClarification("WRITE_HAS_NO_MATERIAL_EFFECT")
    limitations = ("optional_property_not_applied",) if property_not_applied else ()
    plan = RequestPlan(
        (
            WriteAction(
                tuple(units),
                atlas_bindings=tuple(atlas_bindings),
                authorized_new_targets=tuple(authorized_new_targets),
            ),
        ),
        limitations,
    )
    if ambiguous_required_refs:
        ref = ambiguous_required_refs[0]
        binding = unresolved_by_ref[ref]
        return PlannerClarification(
            "WRITE_CLARIFICATION",
            resume_plan=plan,
            candidates=(
                {
                    "ref": ref,
                    "mention": binding.get("mention", ""),
                    "candidate_ids": tuple(binding.get("candidate_ids", ())),
                    "type": binding.get("type", ""),
                },
            ),
            requested_reference=binding.get("mention"),
        )
    if reference_unit_indexes is not None:
        reference_unit_indexes.clear()
        reference_unit_indexes.update(
            {
                ref: unit_index[ref]
                for ref, binding in binding_by_ref.items()
                if binding.get("state") in {"existing", "new"} and ref in unit_index
            }
        )
    return plan
