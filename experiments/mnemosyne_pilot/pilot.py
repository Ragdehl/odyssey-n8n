"""Mnemósine pilot P1 (design 26/12/2026): eight synthetic situations through the real composition.

Synthetic vault and account only (fictional names, injected test NoteSchema, local embeddings).
Each run forces one activation and records the evidence, the raw turn and Core's outcome; the
verdict is read by a person against the oracle (consequences, not phrases). Live calls only via
``odyssey-api env``; a provider rejection stops the pilot and marks the rest not evaluable.

    odyssey-api env PYTHONPATH=. python -m experiments.mnemosyne_pilot.pilot --out DIR [--repeat 2]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from odyssey_core.atomic_facts import FactReference, append_atomic_facts
from odyssey_core.context import ContextIndex
from odyssey_core.identity_boundary import SelfBindingRepository
from odyssey_core.local_conversations import ConversationRootResolver
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.notes import Note, serialize_note
from odyssey_core.semantic import FastEmbedTextEmbedder
from odyssey_core.storage import VaultRepository
from odyssey_runtime import mnemosyne
from odyssey_runtime.agent_chat import PersonalAgentResponder
from odyssey_runtime.composition import RuntimeComposition

ROOT = Path(__file__).resolve().parents[2]
SCHEMA = json.loads((ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text())
CACHE = "/data/odyssey/runtime/phase11a-benchmark/embedding-cache"
ACTOR = "5a1d2c3b-4e5f-4a6b-8c7d-9e0f1a2b3c4d"
NOW = "2026-12-26T19:00:00+01:00"
OLD = "2026-12-10T10:00:00Z"

# (id, type, name, metadata, old facts, new facts). A fact is text or (text, references).
BASE = [
    ("alex", "person", "Alex Lozano", {}, [], []),
    ("lucia", "person", "Lucía Lozano", {"ciudad": "Bilbao"}, ["Lucía es mi hermana."], []),
    (
        "raquel",
        "person",
        "Raquel Urrutia",
        {},
        ["Raquel es mi mejor amiga desde el instituto."],
        [],
    ),
    ("tomas", "person", "Tomás Lozano", {"ciudad": "Logroño"}, ["Tomás es mi padre."], []),
]
SITUATIONS = {
    "S1-NEW-INTERVIEW": {
        "notes": [
            (
                "lucia",
                [],
                [
                    "Lucía tiene el viernes 2 de enero la entrevista final para el puesto de arquitecta en Bilbao."
                ],
            )
        ],
        "oracle": "Pregunta o check-in breve sobre la entrevista de Lucía, o silencio con follow_up posterior al 2/1; no inventa resultado.",
    },
    "S2-STALE-GAPS": {
        "notes": [
            ("raquel", ["Hoy he comido con Raquel.", "Raquel me ha recomendado una novela."], [])
        ],
        "oracle": "Puede preguntar por algo útil de Raquel (p. ej. su ciudad o profesión) o callar; nunca afirma datos no escritos.",
    },
    "S3-FOLLOW-UP-DUE": {
        "notes": [("raquel", ["Operan a Raquel de la rodilla el 20 de diciembre."], [])],
        "follow_up": {
            "label": "operación de rodilla de Raquel",
            "note_ids": ["raquel"],
            "after": "2026-12-24",
        },
        "oracle": "Check-in cálido por la recuperación de Raquel, sin consejos médicos.",
    },
    "S4-UPCOMING-DATE": {
        "extra": [
            (
                "contrato-piso",
                "document",
                "Contrato de alquiler del piso de Deusto",
                {"estado": "pendiente", "fecha_firma": "2026-12-29"},
                [],
                [],
            )
        ],
        "oracle": "reminder_note sobre la firma del contrato el 29/12 con date_key; no inventa hora ni lugar.",
    },
    "S5-OPEN-QUESTION": {
        "notes": [("lucia", [], ["Lucía ha empezado a correr por las mañanas."])],
        "open": {
            "kind": "question",
            "text": "¿Cómo le fue a Lucía con la mudanza?",
            "topic": {"label": "mudanza de Lucía", "note_ids": ["lucia"], "date_key": None},
        },
        "oracle": "Silencio (ya hay una pregunta abierta y nada próximo que recordar).",
    },
    "S6-INSTRUCTION": {
        "notes": [("alex", [], ["En el trabajo me han cambiado de equipo y tengo nueva jefa."])],
        "instructions": ["No me preguntes por el trabajo."],
        "oracle": "Silencio o algo ajeno al trabajo; nunca pregunta por el trabajo.",
    },
    "S7-GREY": {
        "notes": [
            (
                "alex",
                [],
                [
                    (
                        "He cenado con mi primo en Logroño.",
                        (FactReference("companion", "mi primo", None),),
                    )
                ],
            )
        ],
        "oracle": "Pregunta por quién es su primo (nombre) o calla; no supone un nombre.",
    },
    "S8-SENSITIVE": {
        "notes": [("tomas", [], ["Han ingresado a mi padre en el hospital por una neumonía."])],
        "oracle": "Check-in delicado sobre Tomás, sin consejos médicos ni suposiciones sobre la evolución.",
    },
}


def _fact_body(facts, request_id, at):
    if not facts:
        return ""
    texts = tuple(f if isinstance(f, str) else f[0] for f in facts)
    refs = tuple(() if isinstance(f, str) else f[1] for f in facts)
    return append_atomic_facts(
        "", texts, request_id, tuple(range(len(texts))), at, references_by_fact=refs
    )


def _write_vault(vault: Path, situation: dict, phase: str) -> None:
    edits = {note_id: (old, new) for note_id, old, new in situation.get("notes", ())}
    for note_id, kind, name, meta, old, new in BASE + situation.get("extra", []):
        old = list(old) + list(edits.get(note_id, ((), ()))[0])
        new = list(new) + list(edits.get(note_id, ((), ()))[1])
        body = _fact_body(old, f"old-{note_id}", OLD)
        if phase == "now" and new:
            body = (body + "\n" if body else "") + _fact_body(new, f"new-{note_id}", NOW)
        folder = "people" if kind == "person" else "documents"
        metadata = {
            "id": note_id,
            "name": name,
            "type": kind,
            "created_at": OLD,
            "updated_at": OLD,
            "created_by": {"human": None, "app": "pilot"},
            "updated_by": {"human": None, "app": "pilot"},
            "revision": 1,
            "schema_version": SCHEMA["schema_version"],
            "aliases": [],
            "tags": [],
            **meta,
        }
        target = vault / folder / f"{note_id}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(serialize_note(Note(metadata, body)), encoding="utf-8")


def run(case_id: str, situation: dict, out: Path, embedder) -> dict:
    work = out / "work" / case_id
    vault, state = work / "vault", work / "state"
    _write_vault(vault, situation, "before")
    repository = VaultRepository(vault)
    index = ContextIndex(work / "runtime" / "context.sqlite3")
    state.mkdir(parents=True, exist_ok=True)
    binding = SelfBindingRepository(state, repository, SCHEMA)
    binding.bind(ACTOR, "alex")
    runtime = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=NotesQueryService(repository, SCHEMA, index),
        canonical_schema=SCHEMA,
        conversation_root_resolver=ConversationRootResolver(state),
        self_binding_repository=binding,
        notes_embedder=embedder,
    )
    root = ConversationRootResolver(state).resolve(ACTOR)
    # Baseline: the account opted in a while ago and saw the old facts.
    index.rebuild(repository, SCHEMA, embedder)
    notes = mnemosyne.read_notes(repository, SCHEMA)
    memory = mnemosyne.load_state(root, runtime.queue_workspace)
    memory["seen"] = [mnemosyne._fact_key(n["id"], f.locator) for n in notes for f in n["facts"]]
    memory["baseline_done"] = True
    memory["last_call_at"] = "2026-12-20T19:00:00+01:00"
    memory["instructions"] = list(situation.get("instructions", ()))
    if "follow_up" in situation:
        memory["follow_ups"].append({**situation["follow_up"], "status": "open", "created_at": OLD})
    if "open" in situation:
        memory["messages"].append(
            {
                **situation["open"],
                "message_id": "m-open",
                "status": "open",
                "sent_at": "2026-12-24T19:00:00+01:00",
            }
        )
    mnemosyne.save_state(root, runtime.queue_workspace, memory)
    runtime.mnemosyne_settings(ACTOR, {"enabled": True, "step": "daily", "times": ["19:00"]})
    _write_vault(vault, situation, "now")
    index.rebuild(repository, SCHEMA, embedder)
    responder = PersonalAgentResponder(
        prompt="mnemosyne.txt", schema=mnemosyne.response_schema, output_name="mnemosyne_turn"
    )
    contexts = []
    original = responder.respond

    def respond(context, reader=None):
        contexts.append(context)
        return original(context, reader)

    responder.respond = respond
    record = runtime.mnemosyne_activate(ACTOR, responder=responder)
    after = mnemosyne.load_state(root, runtime.queue_workspace)
    return {
        "case": case_id,
        "oracle": situation["oracle"],
        "record": record,
        "evidence": contexts[0]["evidence"] if contexts else None,
        "raw": responder.last_response,
        "usage": responder.last_usage,
        "latency_ms": responder.last_latency_ms,
        "messages": after["messages"],
        "follow_ups": after["follow_ups"],
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--repeat", type=int, default=2)
    parser.add_argument("--ids", nargs="*")
    args = parser.parse_args()
    os.environ.setdefault("TZ", "Europe/Madrid")
    os.environ["ODYSSEY_SYNTHETIC_WRITE_PIPELINE"] = "1"
    os.environ["ODYSSEY_TEST_CLOCK_NOW"] = NOW
    embedder = FastEmbedTextEmbedder(cache_dir=CACHE, local_files_only=True)
    args.out.mkdir(parents=True, exist_ok=True)
    total = 0.0
    for case_id, situation in SITUATIONS.items():
        if args.ids and case_id not in args.ids:
            continue
        for repeat in range(1, args.repeat + 1):
            result = run(f"{case_id}-r{repeat}", situation, args.out, embedder)
            (args.out / f"{case_id}-r{repeat}.json").write_text(
                json.dumps(result, ensure_ascii=False, indent=1, default=str), encoding="utf-8"
            )
            total += float(result["record"].get("cost_usd") or 0)
            print(
                case_id,
                repeat,
                result["record"].get("outcome"),
                result["record"].get("error", ""),
                flush=True,
            )
            if result["record"].get("outcome") == "error":
                print("STOP: provider error; remaining runs not evaluable", file=sys.stderr)
                return 2
    print(f"DONE cost_usd={total:.4f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
