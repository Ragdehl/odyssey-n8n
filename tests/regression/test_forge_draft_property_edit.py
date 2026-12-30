"""Hefesto edits a property it created earlier in the same unpublished draft (found 22/12/2026).

Live multi-turn test of the agent handoff: turn 1 proposed ``event.attendees`` (array[note] of
persons); a later turn widened its targets. ``compose_evolve_proposal`` accepted the change (it
compares with the published schema), but saving the turn failed: ``ForgeDraftRepository.update``
compares with the draft's own document, where the unpublished property already exists, and
raises «existing property storage format or constraints cannot change». The turn then ended
``failed`` without any entry, so the person got no answer at all.

Fixed 22/12: a draft keeps the schema it started from (``base_document``) and an evolve edit is
compared with it. An unpublished property of the draft can still change or go away before
publication; published properties stay protected; publication still compares with the schema
published at that moment.
"""

from __future__ import annotations

import copy
import json
import sqlite3
from pathlib import Path

import pytest

from odyssey_core.forge import ForgeDraftRepository, ForgeError

SCHEMA = json.loads(
    (Path(__file__).parents[2] / "config/note-schema.json").read_text(encoding="utf-8")
)


def _with_attendees(targets: list[str]) -> dict:
    document = copy.deepcopy(SCHEMA)
    event = next(item for item in document["types"] if item["id"] == "event")
    event["properties"].append(
        {
            "id": "attendees",
            "value_type": "array[note]",
            "required": False,
            "filterable": True,
            "description": "Personas que asisten al evento.",
            "constraints": {"target_types": targets, "unique_items": True},
        }
    )
    return document


SCOPE = {"kind": "evolve", "conversation_id": "thread-x"}


def test_an_unpublished_property_of_the_draft_can_still_change(tmp_path):
    repository = ForgeDraftRepository(tmp_path / "forge.sqlite3")
    draft = repository.create("vault", "actor", "forge-x", SCHEMA, SCOPE)
    first = repository.update(
        "vault", "actor", "forge-x", draft["revision"], _with_attendees(["person"]), None
    )
    second = repository.update(
        "vault",
        "actor",
        "forge-x",
        first["revision"],
        _with_attendees(["person", "location"]),
        None,
    )
    event = next(item for item in second["document"]["types"] if item["id"] == "event")
    attendees = next(item for item in event["properties"] if item["id"] == "attendees")
    assert attendees["constraints"]["target_types"] == ["person", "location"]


def test_an_unpublished_property_of_the_draft_can_be_removed(tmp_path):
    repository = ForgeDraftRepository(tmp_path / "forge.sqlite3")
    draft = repository.create("vault", "actor", "forge-x", SCHEMA, SCOPE)
    first = repository.update(
        "vault", "actor", "forge-x", draft["revision"], _with_attendees(["person"]), None
    )
    second = repository.update("vault", "actor", "forge-x", first["revision"], SCHEMA, None)
    assert second["document"] == SCHEMA


def test_a_published_property_stays_protected(tmp_path):
    published = _with_attendees(["person"])
    repository = ForgeDraftRepository(tmp_path / "forge.sqlite3")
    draft = repository.create("vault", "actor", "forge-x", published, SCOPE)
    with pytest.raises(ForgeError, match="storage format or constraints"):
        repository.update(
            "vault",
            "actor",
            "forge-x",
            draft["revision"],
            _with_attendees(["person", "location"]),
            None,
        )
    other = copy.deepcopy(SCHEMA)
    with pytest.raises(ForgeError, match="removing an existing property"):
        # Removing a published property is refused even after an unrelated edit.
        event = next(item for item in other["types"] if item["id"] == "event")
        event["properties"] = event["properties"][1:]
        repository.update("vault", "actor", "forge-x", draft["revision"], other, None)


def test_a_draft_store_created_before_the_change_gains_the_column(tmp_path):
    """An older store has no base_document: its drafts keep the former comparison."""
    path = tmp_path / "forge.sqlite3"
    repository = ForgeDraftRepository(path)
    draft = repository.create("vault", "actor", "forge-x", SCHEMA, SCOPE)
    first = repository.update(
        "vault", "actor", "forge-x", draft["revision"], _with_attendees(["person"]), None
    )
    with sqlite3.connect(path) as db:
        db.execute("UPDATE forge_drafts SET base_document=NULL")
    reopened = ForgeDraftRepository(path)
    with pytest.raises(ForgeError, match="storage format or constraints"):
        reopened.update(
            "vault",
            "actor",
            "forge-x",
            first["revision"],
            _with_attendees(["person", "location"]),
            None,
        )


def test_an_existing_store_without_the_column_is_upgraded_in_place(tmp_path):
    path = tmp_path / "forge.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute(
            """CREATE TABLE forge_drafts (
                workspace TEXT NOT NULL, actor TEXT NOT NULL, draft_id TEXT NOT NULL,
                base_revision TEXT NOT NULL, scope TEXT NOT NULL, document TEXT NOT NULL,
                revision INTEGER NOT NULL, approved_revision INTEGER, approved_by TEXT,
                published_revision INTEGER, history TEXT NOT NULL,
                PRIMARY KEY(workspace, actor, draft_id))"""
        )
        db.execute(
            "INSERT INTO forge_drafts VALUES ('vault','actor','old','x',?,?,1,NULL,NULL,NULL,'[]')",
            (json.dumps(SCOPE), json.dumps(SCHEMA)),
        )
    repository = ForgeDraftRepository(path)
    old = repository.get("vault", "actor", "old")
    assert old["document"] == SCHEMA
    updated = repository.update(
        "vault", "actor", "old", old["revision"], _with_attendees(["person"]), None
    )
    assert updated["revision"] == 2
