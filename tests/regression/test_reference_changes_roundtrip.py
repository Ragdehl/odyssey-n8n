"""Regression (DEV 20/12 21:29, request web-…): a 5-operation WRITE completed in Core
(Git commits and snapshot correct), but the browser rejected the delivered result because its
validator only knew the four original property-change keys and refused ``current_refs`` /
``previous_refs`` added by Core for note-valued properties.

Synthetic roundtrip, offline: Core snapshot (several WRITE units, ``note`` and ``array[note]``
properties, previous and new names) -> edge projection (live delivery, persisted turn reload,
saved-result recovery) -> the real browser validator in ``odyssey_web/client.js``. The useful
names must survive every boundary; malformed names must still be refused.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from odyssey_core.note_result_snapshots import affected_notes_snapshot, merge_note_effects
from odyssey_runtime.product_presentation import (
    browser_product_response,
    project_conversation,
    route_product_result,
)

ROOT = Path(__file__).resolve().parents[2]
ID = "web-0000-ref-roundtrip"


def _ref(note_id: str, name: str, note_type: str) -> dict:
    return {"id": note_id, "name": name, "type": note_type}


def _delivery() -> dict:
    units = [
        {  # unit 1: neighbourhood created inside a new municipality (note, added)
            "note_id": "els-pinars-blaus",
            "name": "Els Pinars Blaus",
            "type": "location",
            "facts": [],
            "property_changes": [
                {
                    "property": "contained_in",
                    "previous": None,
                    "current": "mataro",
                    "current_refs": [_ref("mataro", "Mataró", "location")],
                }
            ],
        },
        {  # unit 2: municipality placed in an existing county (note, added)
            "note_id": "mataro",
            "name": "Mataró",
            "type": "location",
            "facts": [],
            "property_changes": [
                {
                    "property": "contained_in",
                    "previous": None,
                    "current": "maresme",
                    "current_refs": [_ref("maresme", "Maresme", "location")],
                }
            ],
        },
        {  # unit 3: same neighbourhood corrected later in the request (note, modified, old+new)
            "note_id": "els-pinars-blaus",
            "name": "Els Pinars Blaus",
            "type": "location",
            "facts": [],
            "property_changes": [
                {
                    "property": "contained_in",
                    "previous": "mataro",
                    "current": "premia-de-mar",
                    "previous_refs": [_ref("mataro", "Mataró", "location")],
                    "current_refs": [_ref("premia-de-mar", "Premià de Mar", "location")],
                }
            ],
        },
        {  # unit 4: task dependencies (array[note], modified)
            "note_id": "t-informe",
            "name": "Enviar informe",
            "type": "task",
            "facts": ["Depende de revisar el presupuesto."],
            "property_changes": [
                {
                    "property": "depends_on",
                    "previous": ["t-a"],
                    "current": ["t-a", "t-b"],
                    "previous_refs": [_ref("t-a", "Revisar presupuesto", "task")],
                    "current_refs": [
                        _ref("t-a", "Revisar presupuesto", "task"),
                        _ref("t-b", "Pedir firma", "task"),
                    ],
                }
            ],
        },
        {  # unit 5: an ordinary text property keeps the original four keys
            "note_id": "gemma",
            "name": "Gemma",
            "type": "person",
            "facts": ["Vive en Els Pinars Blaus."],
            "property_changes": [
                {"property": "description", "previous": None, "current": "Abuela"}
            ],
        },
    ]
    merged = merge_note_effects(units)
    ids = tuple(effect["note_id"] for effect in merged)
    snapshot = affected_notes_snapshot(ids, "2026-12-20T21:30:00+00:00", merged).to_payload()
    return {
        "request_id": ID,
        "status": "completed",
        "product_outcome": "ANSWER",
        "presentation_intent": "answer",
        "message": "He guardado los cambios.",
        "actions": [{"kind": "write", "status": "completed", "units": []}],
        "affected_stable_note_ids": list(ids),
        "note_result_snapshot": snapshot,
    }


BROWSER = r"""
import {readFileSync} from "node:fs";
import {validateProductResponse, requestConversation} from "./odyssey_web/client.js";
const cases = JSON.parse(readFileSync(process.argv[2], "utf8"));
const out = {};
const changes = (snapshot) => Object.fromEntries(snapshot.notes.map((n) => [n.note_id, n.property_changes ?? []]));
out.live = changes(validateProductResponse(cases.live).note_result_snapshot);
const fetchImpl = async () => ({ok: true, status: 200, headers: {get: () => "application/json"},
  json: async () => cases.conversation, text: async () => JSON.stringify(cases.conversation)});
const conversation = await requestConversation({operation: "load", payload: {conversation_id: "t"}, fetchImpl});
out.reload = changes(conversation.turns.find((t) => t.role === "assistant").note_result_snapshot);
const saved = conversation.turns.find((t) => t.saved_result).saved_result;
out.recovered = changes(validateProductResponse({...saved, request_id: cases.live.request_id}).note_result_snapshot);
try { validateProductResponse(cases.malformed); out.malformed = "accepted"; } catch { out.malformed = "rejected"; }
console.log(JSON.stringify(out));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="node is required for the browser half")
def test_named_reference_changes_survive_edge_and_browser(tmp_path) -> None:
    delivery = _delivery()
    live = browser_product_response(route_product_result(delivery, "mensaje sintético", ID))
    assert live["note_result_snapshot"] == delivery["note_result_snapshot"]
    conversation = project_conversation(
        {
            "conversation_id": "t",
            "turns": [
                {
                    "role": "user",
                    "request_id": ID,
                    "text": "mensaje sintético",
                    "delivery_result": delivery,
                },
                {
                    "role": "assistant",
                    "request_id": ID,
                    "text": live["message"],
                    "status": "completed",
                    "note_result_snapshot": live["note_result_snapshot"],
                },
            ],
        }
    )
    malformed = json.loads(json.dumps(live))
    malformed["note_result_snapshot"]["notes"][0]["property_changes"][0]["current_refs"] = [
        {"id": "premia-de-mar"}
    ]
    payload = tmp_path / "cases.json"
    payload.write_text(
        json.dumps({"live": live, "conversation": conversation, "malformed": malformed}),
        encoding="utf-8",
    )
    script = tmp_path / "browser.mjs"
    script.write_text(BROWSER.replace("./odyssey_web/", (ROOT / "odyssey_web").as_uri() + "/"))
    run = subprocess.run(
        ["node", str(script), str(payload)],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert run.returncode == 0, run.stderr[-2000:]
    out = json.loads(run.stdout.strip().splitlines()[-1])
    for path in ("live", "reload", "recovered"):
        notes = out[path]
        pinars = notes["els-pinars-blaus"][0]
        # Two units on the same note merge into one change: first value before, last after.
        assert (pinars["change"], pinars["previous"], pinars["current"]) == (
            "added",
            None,
            "premia-de-mar",
        )
        assert pinars["current_refs"] == [_ref("premia-de-mar", "Premià de Mar", "location")], path
        assert "previous_refs" not in pinars, "an added change has no previous target"
        deps = notes["t-informe"][0]
        assert [ref["name"] for ref in deps["current_refs"]] == [
            "Revisar presupuesto",
            "Pedir firma",
        ]
        assert deps["previous_refs"] == [_ref("t-a", "Revisar presupuesto", "task")]
        assert notes["gemma"] == [
            {"property": "description", "change": "added", "previous": None, "current": "Abuela"}
        ]
    assert out["malformed"] == "rejected"
