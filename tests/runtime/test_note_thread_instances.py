"""The person's own agents answer in the ordinary thread opened from a note (#203, 31/12/2026).

REG-NOTE-THREAD-INSTANCES. Synthetic and offline: a synthetic vault on the product NoteSchema
(two learning goals and a knowledge note that serves both), synthetic agent turns and a
synthetic Iris. Decision of the person (31/12): a note's «+» opens an ordinary Odyssey thread
with the note as context, never a chat inside the note; Hermes keeps general management and the
instance whose scope holds the note answers learning; with several, the person is asked by name
and objective and nothing is chosen for them; a question never writes; an explicit request to
complete or edit changes the note's editorial content at once, with permissions, history and
undo, keeping every block it does not name and the history of facts byte for byte.
"""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from odyssey_core import editorial
from odyssey_core.context import ContextIndex
from odyssey_core.direct_note_mutations import DirectNoteMutationError, DirectNoteMutationService
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.reminders import ReminderStore
from odyssey_core.storage import VaultRepository
from odyssey_runtime import (
    agent_chat,
    agent_templates,
    conversation_agents,
    note_origins,
    personal_agents,
)
from odyssey_runtime.agent_chat import PersonalAgentResponder
from odyssey_runtime.composition import (
    AuthenticatedActorContext,
    RuntimeComposition,
    _personal_presentation_fields,
    _planner_context,
)
from odyssey_runtime.gaia import GaiaDesigner
from odyssey_runtime.reminders import ReminderService
from tests.core.test_thread_follow_up import Embedder
from tests.core.test_thread_follow_up import _write as _write_note
from tests.runtime.test_agent_instances import _Calendar
from tests.runtime.test_iris_visual import SPECS
from tests.runtime.test_personal_agents import ALEX, BEA, _gaia_answer, _op
from tests.runtime.test_shared_engine import ANA
from tests.runtime.test_shared_engine import world as shared  # noqa: F401 - fixture by name

NOW = "2026-12-31T10:00:00+01:00"
PRODUCT_SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "config" / "note-schema.json").read_text()
)
HISTORY = (
    "# Added [[calendar/days/2026-12-20|20-12-2026]]\n"
    "- Leí sobre esmaltes de alta temperatura.\n"
    "  <!-- odyssey:fact request=r1 ordinal=0 -->\n"
)
K1_BODY = "Apuntes de esmaltes.\n\n## Tipos\n- transparentes\n\n" + HISTORY
NOTES = [
    ("goals/ga.md", "ga", "Aprender cerámica", {"type": "goal"}, ""),
    ("goals/gb.md", "gb", "Correr un maratón", {"type": "goal"}, ""),
    ("knowledge/k1.md", "k1", "Esmaltes", {"type": "knowledge", "goals": ["ga"]}, K1_BODY),
    # One knowledge note serves both goals: two instances have it in scope.
    ("knowledge/ks.md", "ks", "Constancia", {"type": "knowledge", "goals": ["ga", "gb"]}, ""),
    ("knowledge/kx.md", "kx", "Sin objetivo", {"type": "knowledge"}, ""),
]  # fmt: skip
EDITORIAL = {"notes.editorial": {"mode": "autonomous"}}


class _Iris:
    """A synthetic Iris visual mode: a drawable spec for any request, recorded."""

    def __init__(self) -> None:
        self.requests: list[str] = []

    def illustrate(self, question, actor_id=None):
        self.requests.append(question)
        return {"kind": "visual", "spec": copy.deepcopy(SPECS["neuron"])}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Madrid")
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    monkeypatch.setenv("ODYSSEY_TEST_CLOCK_NOW", NOW)
    vault = tmp_path / "vault"
    vault.mkdir()
    for path, note_id, name, extra, body in NOTES:
        _write_note(vault, path, note_id, name, body, **extra)
    schema = copy.deepcopy(PRODUCT_SCHEMA)
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(repository, schema, Embedder())
    notes = NotesQueryService(repository, schema, index)
    contexts: list[dict] = []
    replies: dict[str, dict] = {}

    def agent(context, reader=None):
        contexts.append(context)
        reply = replies.get(context["user_message"], {})
        return {"answer": reply.get("answer", "Te lo explico."), "reminders": [],
                "memory_entries": [], "editorial_changes": reply.get("editorial_changes", []),
                "explanation": "synthetic"}  # fmt: skip

    iris = _Iris()
    runtime = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: index.rebuild(repository, schema, Embedder()),
        notes_service=notes,
        canonical_schema=schema,
        gaia_designer=GaiaDesigner(synthetic=_gaia_answer),
        personal_agent_responder=PersonalAgentResponder(synthetic=agent),
        reminder_service=ReminderService(
            ReminderStore(tmp_path / "state" / "reminders.sqlite3"),
            "vault",
            _Calendar(),
            lambda: {"timestamp": NOW, "timezone": "Europe/Madrid"},
        ),
        conversation_root_resolver=ConversationRootResolver(tmp_path / "state"),
        notes_embedder=Embedder(),
        direct_notes_mutations=DirectNoteMutationService(repository, schema, notes, None),
        notes_mutation_actor=lambda *_: "test",
        insights_service=iris,
    )
    return {"runtime": runtime, "contexts": contexts, "replies": replies, "iris": iris,
            "vault": vault, "tmp_path": tmp_path}  # fmt: skip


def _digest(vault: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(vault.rglob("*")):
        if path.is_file() and ".git" not in path.parts:
            digest.update(str(path.relative_to(vault)).encode() + path.read_bytes())
    return digest.hexdigest()


def _activate(runtime, draft_id, root, alias, permissions=None):
    draft = _op(runtime, ALEX, "gaia_begin", draft_id=draft_id, template_id="quiron")["draft"]
    if permissions is not None:
        draft = _op(runtime, ALEX, "gaia_update", draft_id=draft_id,
                    expected_revision=draft["revision"],
                    permissions={**draft["permissions"], **permissions})["draft"]  # fmt: skip
    consent = {"accepted": True, "permissions_digest": draft["permissions_digest"],
               "autonomous": draft["autonomous"]}  # fmt: skip
    return _op(runtime, ALEX, "gaia_save", draft_id=draft_id, expected_revision=draft["revision"],
               consent=consent, instance={"scope": {"root": root}, "alias": alias})["agent"]  # fmt: skip


def _root(world) -> Path:
    return ConversationRootResolver(world["tmp_path"] / "state").resolve(ALEX)


def _thread(world, conversation_id, note_id):
    """An ordinary Odyssey thread opened from a note (what the note's «+» creates)."""
    root = _root(world)
    LocalConversationStore.create_conversation(root, now=NOW, conversation_id=conversation_id)
    detail = world["runtime"].notes_service.detail(note_id).note
    note_origins.bind_origin(
        root, conversation_id, {"note_id": note_id, "name": detail.name, "type": detail.type},
        now=NOW, workspace=world["runtime"].queue_workspace,
    )  # fmt: skip
    return conversation_id


def _converse(world, conversation_id, message, request_id, agent_id=None):
    return world["runtime"].personal_converse(
        ALEX, message, [], conversation_id=conversation_id, request_id=request_id,
        agent_id=agent_id, mutation_actor="test",
    )  # fmt: skip


def _k1(world) -> str:
    return (world["vault"] / "knowledge" / "k1.md").read_text(encoding="utf-8")


# --- Which agent answers --------------------------------------------------------------------


def test_one_instance_in_scope_answers_in_the_ordinary_thread_and_a_question_writes_nothing(
    world,
) -> None:
    ceramics = _activate(world["runtime"], "g-a", "ga", "Cerámica", EDITORIAL)
    _activate(world["runtime"], "g-b", "gb", "Maratón", EDITORIAL)
    thread = _thread(world, "c-k1", "k1")
    before = _digest(world["vault"])
    output = _converse(world, thread, "¿Qué es un esmalte de alta temperatura?", "q-1")
    assert output["speaker_id"] == ceramics["agent_id"]
    assert output["message"] == "Te lo explico."
    assert "editorial_edit" not in output["agent_turn"]
    # A question never writes, and nothing goes to the instance's own threads.
    assert _digest(world["vault"]) == before
    assert (
        not LocalConversationStore(_root(world), agent_chat.thread_id(ceramics["agent_id"]))
        ._main_directory()
        .exists()
    )  # noqa: E501
    # The agent saw the origin note and its editorial blocks (it may read notes), not the facts.
    origin = world["contexts"][-1]["origin_note"]
    assert origin["note_id"] == "k1" and origin["name"] == "Esmaltes"
    assert [block["kind"] for block in origin["blocks"]] == ["text", "text"]
    assert "Leí sobre esmaltes" not in json.dumps(origin)


def test_several_instances_with_the_note_in_scope_ask_the_person_and_none_answers(world) -> None:
    _activate(world["runtime"], "g-a", "ga", "Cerámica")
    _activate(world["runtime"], "g-b", "gb", "Maratón")
    thread = _thread(world, "c-ks", "ks")
    output = _converse(world, thread, "Ayúdame con la constancia", "q-2")
    choice = output["agent_choice"]
    assert {row["objective"] for row in choice} == {"Aprender cerámica", "Correr un maratón"}
    assert all(row["label"] and row["agent_id"].startswith("pa-") for row in choice)
    assert "speaker_id" not in output and world["contexts"] == []  # no agent was asked
    # The person picks one («@» or the button): only that one answers, in the same thread.
    chosen = choice[1]["agent_id"]
    answered = _converse(world, thread, "Ayúdame con la constancia", "q-3", agent_id=chosen)
    assert answered["speaker_id"] == chosen and len(world["contexts"]) == 1


def test_the_agent_that_answered_last_continues_and_no_scope_means_no_candidate(world) -> None:
    first = _activate(world["runtime"], "g-a", "ga", "Cerámica")
    _activate(world["runtime"], "g-b", "gb", "Maratón")
    root = _root(world)
    thread = _thread(world, "c-ks2", "ks")
    LocalConversationStore(root, thread).append_turn(
        request_id="r0", role="assistant", text="Hola.", created_at=NOW, status="completed",
        speaker_id=first["agent_id"],
    )  # fmt: skip
    candidates = world["runtime"]._personal_candidates(root, thread)
    assert conversation_agents.choose_personal(candidates) == ("agent", [first["agent_id"]])
    # A note outside every scope, in a thread no agent answered: no candidate, Hermes as usual.
    assert world["runtime"]._personal_candidates(root, _thread(world, "c-kx", "kx")) == []
    assert _converse(world, "c-kx", "Explícame", "q-4") is None


def test_the_single_agent_sees_the_candidates_and_each_agent_by_its_own_name(world) -> None:
    agent = _activate(world["runtime"], "g-a", "ga", "Cerámica")
    root = _root(world)
    thread = _thread(world, "c-k1b", "k1")
    store = LocalConversationStore(root, thread)
    store.append_turn(request_id="r0", role="assistant", text="Sigamos.", created_at=NOW,
                      status="completed", speaker_id=agent["agent_id"])  # fmt: skip
    line = conversation_agents.candidates_line(world["runtime"]._personal_candidates(root, thread))
    names = world["runtime"]._personal_labels(root)
    workspace = world["runtime"].queue_workspace
    context = _planner_context(root, thread, store, None, workspace, line, names)
    assert any("Quirón · Cerámica: Sigamos." == f"{t.get('speaker')}: {t['text']}" for t in context)
    line_text = context[-1]["text"]
    assert line_text.startswith(
        "The person's own agents for this conversation: «Quirón · Cerámica»"
    )
    assert "its scope contains the note" in line_text and "it answered last" in line_text


def test_at_addresses_only_the_persons_own_instance(world) -> None:
    agent = _activate(world["runtime"], "g-a", "ga", "Cerámica")
    runtime = world["runtime"]
    assert runtime._own_agent(ALEX, agent["agent_id"])["agent_id"] == agent["agent_id"]
    assert runtime._own_agent(BEA, agent["agent_id"]) is None  # another person's agent
    assert runtime._own_agent(ALEX, "pa-0000000000000000") is None
    assert runtime._own_agent(ALEX, "hermes") is None


# --- Completing or editing the note's content ------------------------------------------------


def test_an_explicit_request_edits_only_the_named_blocks_and_undo_restores_them(world) -> None:
    _activate(world["runtime"], "g-a", "ga", "Cerámica", EDITORIAL)
    thread = _thread(world, "c-k1c", "k1")
    blocks = world["runtime"]._origin_for_agent(
        _root(world),
        thread,
        personal_agents.list_agents(_root(world), world["runtime"].queue_workspace)[0],
    )["blocks"]
    before = _k1(world)
    world["replies"]["Completa la teoría de los tipos"] = {
        "answer": "",
        "editorial_changes": [
            {
                "action": "replace",
                "block_key": blocks[1]["key"],
                "kind": "text",
                "text": "## Tipos\n- transparentes\n- opacos: con óxido de estaño",
                "language": None,
            },
            {
                "action": "insert",
                "block_key": None,
                "kind": "code",
                "text": "cono = 6",
                "language": "python",
            },
            {
                "action": "replace",
                "block_key": "no-such-block",
                "kind": "text",
                "text": "Nada",
                "language": None,
            },
        ],  # fmt: skip
    }
    output = _converse(world, thread, "Completa la teoría de los tipos", "e-1")
    after = _k1(world)
    edit = output["agent_turn"]["editorial_edit"]
    assert edit["applied"] == 2 and edit["note_id"] == "k1"
    assert "1 de los cambios no se han podido aplicar" in output["message"]
    assert after.endswith(HISTORY)  # the history of facts, byte for byte
    assert "Apuntes de esmaltes." in after and "opacos: con óxido de estaño" in after
    assert "```python" in after
    # Undo puts the content back exactly; a second undo changes nothing more.
    runtime = world["runtime"]
    actor = AuthenticatedActorContext(ALEX)
    runtime.undo_editorial_edit(edit["undo_id"], "undo-1", actor)
    assert _k1(world).split("---", 2)[2] == before.split("---", 2)[2]
    again = runtime.undo_editorial_edit(edit["undo_id"], "undo-2", actor)
    assert again["history"]["status"] == "unchanged"


def test_undo_never_overwrites_a_later_change(world) -> None:
    _activate(world["runtime"], "g-a", "ga", "Cerámica", EDITORIAL)
    thread = _thread(world, "c-k1d", "k1")
    world["replies"]["Añade un resumen"] = {"editorial_changes": [
        {"action": "insert", "block_key": None, "kind": "text", "text": "Resumen.",
         "language": None}]}  # fmt: skip
    edit = _converse(world, thread, "Añade un resumen", "e-2")["agent_turn"]["editorial_edit"]
    runtime = world["runtime"]
    detail = runtime.notes_service.detail("k1")
    runtime.direct_notes_mutations.edit_note_content(
        note_id="k1", blocks=[{"keep": b.key} for b in detail.editorial_blocks] + [{"text": "Mío."}],
        expected_revision=detail.revision, expected_source_hash=detail.source_hash,
        request_id="manual-1", actor="test", now=NOW,
    )  # fmt: skip
    runtime.refresh_indexes()
    with pytest.raises(DirectNoteMutationError):
        runtime.undo_editorial_edit(edit["undo_id"], "undo-3", AuthenticatedActorContext(ALEX))
    assert "Mío." in _k1(world)


def test_without_the_permission_nothing_is_written_and_the_person_is_told(world) -> None:
    _activate(world["runtime"], "g-a", "ga", "Cerámica", {"notes.editorial": {"mode": "off"}})
    thread = _thread(world, "c-k1e", "k1")
    before = _digest(world["vault"])
    world["replies"]["Complétala"] = {"editorial_changes": [
        {"action": "insert", "block_key": None, "kind": "text", "text": "Más.", "language": None}]}  # fmt: skip
    output = _converse(world, thread, "Complétala", "e-3")
    assert _digest(world["vault"]) == before
    assert "No tengo permiso para editar el contenido" in output["message"]


def test_a_visualization_goes_through_iris_in_words_and_is_saved_as_a_block(world) -> None:
    _activate(world["runtime"], "g-a", "ga", "Cerámica", EDITORIAL)
    thread = _thread(world, "c-k1f", "k1")
    world["replies"]["Añade un esquema"] = {"editorial_changes": [
        {"action": "insert", "block_key": None, "kind": "visual",
         "text": "Esquema de una neurona con su peso", "language": None}]}  # fmt: skip
    output = _converse(world, thread, "Añade un esquema", "e-4")
    assert output["agent_turn"]["editorial_edit"]["applied"] == 1
    assert world["iris"].requests == ["Esquema de una neurona con su peso"]
    kinds = [block.kind for block in editorial.blocks(_k1(world).split("---", 2)[2])]
    assert kinds[-1] == "visual"


def test_completing_an_empty_note_with_text_and_a_visual_keeps_both_in_order(world) -> None:
    """REG-QUIRON-COMPLETE-WITH-VISUAL (DEV 31/12/2026): completing a note with no content yet,
    an instance that asks Iris for a diagram gets it drawn and saved after its text, both
    appended in the order given; the instance received its preferences (the default, which
    asks for Iris diagrams when they add clarity). In that DEV turn the instance emitted one
    text change only (applied 1, skipped 0): Iris, the executor and the permissions were not
    involved; whether to draw stays the model's choice."""
    _activate(world["runtime"], "g-a", "ga", "Cerámica", EDITORIAL)
    thread = _thread(world, "c-ksv", "ks")
    world["replies"]["Completa esta nota"] = {"editorial_changes": [
        {"action": "insert", "block_key": None, "kind": "text",
         "text": "## Un ejemplo primero\n\nPracticar cada día un poco.", "language": None},
        {"action": "insert", "block_key": None, "kind": "visual",
         "text": "Esquema: la persona, el hábito y el objetivo", "language": None},
    ]}  # fmt: skip
    output = _converse(world, thread, "Completa esta nota", "e-v")
    context = world["contexts"][-1]
    assert context["origin_note"]["blocks"] == []
    assert "Iris" in context["agent"]["preferences"]
    assert output["agent_turn"]["editorial_edit"]["applied"] == 2
    assert world["iris"].requests == ["Esquema: la persona, el hábito y el objetivo"]
    path = next(world["vault"].rglob("ks.md"))
    kinds = [block.kind for block in editorial.blocks(path.read_text().split("---", 2)[2])]
    assert kinds[-1] == "visual" and kinds.count("visual") == 1 and kinds[0] == "text"


def test_a_mention_of_a_note_that_does_not_exist_stays_plain_text(world) -> None:
    _activate(world["runtime"], "g-a", "ga", "Cerámica", EDITORIAL)
    thread = _thread(world, "c-k1g", "k1")
    world["replies"]["Enlaza"] = {"editorial_changes": [
        {"action": "insert", "block_key": None, "kind": "text",
         "text": "Ver [[@ks|Constancia]] y [[@nope|Fantasma]].", "language": None}]}  # fmt: skip
    _converse(world, thread, "Enlaza", "e-5")
    text = _k1(world)
    assert "|Constancia]]" in text and "[[@" not in text
    assert "Fantasma" in text and "|Fantasma]]" not in text


def test_a_turn_sent_twice_is_answered_and_applied_once(world) -> None:
    _activate(world["runtime"], "g-a", "ga", "Cerámica", EDITORIAL)
    thread = _thread(world, "c-k1h", "k1")
    world["replies"]["Añade"] = {"editorial_changes": [
        {"action": "insert", "block_key": None, "kind": "text", "text": "Una vez.",
         "language": None}]}  # fmt: skip
    _converse(world, thread, "Añade", "e-6")
    _converse(world, thread, "Añade", "e-6")
    assert _k1(world).count("Una vez.") == 1 and len(world["contexts"]) == 1


# --- Template scope and presentation ---------------------------------------------------------


def test_an_instance_with_the_earlier_template_text_receives_the_current_one(monkeypatch) -> None:
    record = copy.deepcopy(agent_templates.get("quiron"))
    current = record["definitions"]["es"]["instructions"]
    assert "No enseñas" not in current
    earlier = "Texto de la plantilla con el que se activó la instancia."
    record["superseded_instructions"] = {hashlib.sha256(earlier.encode()).hexdigest(): "es"}
    monkeypatch.setattr(agent_templates, "get", lambda template_id: record)
    activated = {"template_id": "quiron", "instructions": earlier}
    assert agent_templates.current_instructions(activated) == current
    # Instructions the person wrote or edited never match a digest and stay as written.
    edited = {"template_id": "quiron", "instructions": earlier + " Y sé breve."}
    assert agent_templates.current_instructions(edited) == earlier + " Y sé breve."
    assert agent_templates.current_instructions({"instructions": earlier}) == earlier


def test_the_bubble_carries_the_choice_or_the_agents_turn() -> None:
    choice = [{"agent_id": "pa-1", "label": "Quirón · A", "objective": "A"}]
    fields = _personal_presentation_fields({"actions": [{"apolo": {"agent_choice": choice}}]})
    assert fields == {"agent_choice": choice}
    assert _personal_presentation_fields({"actions": [{"apolo": {"answer": "x"}}]}) == {}


# --- Through the queued path: the planner's unit, the dispatch and the bubble ----------------


def test_the_queued_path_answers_with_the_instance_in_the_same_thread(shared) -> None:  # noqa: F811
    """``@`` an instance, then the planner's ``personal_agent``: both answer in the ordinary
    thread with the instance's id as speaker; nothing goes to the instance's own thread."""
    from tests.runtime.test_personal_agents import _create

    runtime = shared["host"].composition(ANA)
    seen: list[dict] = []

    def speaks(context, reader=None):
        seen.append(context)
        return {"answer": "Te acompaño con eso.", "reminders": [], "memory_entries": [],
                "editorial_changes": [], "explanation": "synthetic"}  # fmt: skip

    object.__setattr__(runtime, "gaia_designer", GaiaDesigner(synthetic=_gaia_answer))
    object.__setattr__(
        runtime, "personal_agent_responder", PersonalAgentResponder(synthetic=speaks)
    )
    *_, simulated = _create(runtime, actor=ANA.stable_user_id)
    draft = simulated["draft"]
    consent = {"accepted": True, "permissions_digest": draft["permissions_digest"],
               "autonomous": draft["autonomous"]}  # fmt: skip
    agent_id = _op(runtime, ANA.stable_user_id, "gaia_save", draft_id="gaia-piano",
                   expected_revision=draft["revision"], consent=consent)["agent"]["agent_id"]  # fmt: skip
    other = AuthenticatedActorContext("bbbbbbbb-0000-4000-8000-000000000002")
    first = runtime.execute_product(
        "¿Cómo practico hoy?", "pt-1", "thread-p", ANA, None, addressed_agent=agent_id
    )
    assert first["status"] == "completed", first
    assert first["speaker_id"] == agent_id
    (bubble,) = first["presentations"]
    assert bubble["speaker_id"] == agent_id and bubble["text"] == "Te acompaño con eso."
    assert len(seen) == 1 and seen[0]["user_message"] == "¿Cómo practico hoy?"
    root = runtime.conversation_root_resolver.resolve(ANA.stable_user_id)
    assert (
        not LocalConversationStore(root, agent_chat.thread_id(agent_id))._main_directory().exists()
    )  # noqa: E501
    # The planner names the meaning; Core continues with the agent that answered last.
    shared["plans"]["¿Y mañana?"] = _support_plan("personal_agent")
    store = LocalConversationStore(root, "thread-p")
    store.append_turn(request_id="pt-1", role="assistant", text="Te acompaño con eso.",
                      created_at=NOW, status="completed", speaker_id=agent_id)  # fmt: skip
    second = runtime.execute_product("¿Y mañana?", "pt-2", "thread-p", ANA, None)
    assert second["status"] == "completed", second
    assert second["speaker_id"] == agent_id and len(seen) == 2
    # It reads the ordinary thread, its own earlier answer by its name; no Core context line.
    history = seen[1]["conversation_history"]
    assert history[0] == {"role": "user", "text": "¿Cómo practico hoy?"}
    assert history[1] == {"role": "assistant", "text": "Euterpe: Te acompaño con eso."}
    # Another person's agent cannot be addressed.
    with pytest.raises(Exception):  # noqa: B017 - refused before receipt, whatever its class
        runtime.execute_product("hola", "pt-3", "thread-q", other, None, addressed_agent=agent_id)


def _support_plan(agent: str) -> dict:
    return {
        "status": "completed",
        "units": [{"operation": "SUPPORT", "fact": None, "instructions": ["Responder."],
                   "depends_on": [], "agent": agent}],
        "explanation": "synthetic",
        "references": [], "facts": [], "properties": [], "mutations": [],
    }  # fmt: skip


# --- Live run 31/12/2026: an explanation with a fenced example in one text ------------------

FENCED = json.loads(
    (
        Path(__file__).resolve().parents[1] / "fixtures" / "editorial-fenced-text-20261231.json"
    ).read_text(encoding="utf-8")
)["agent_output"]


def test_a_fenced_example_inside_a_text_change_becomes_a_code_block_in_place(world) -> None:
    """REG-EDITORIAL-FENCED-TEXT: the real output of the live C4 run (a «Tipos» rewrite with a
    Python example fenced inside the text) was refused whole; now it applies, its example is a
    code block right after the text, the first block and the history of facts stay byte for byte."""
    _activate(world["runtime"], "g-a", "ga", "Cerámica", EDITORIAL)
    thread = _thread(world, "c-k1-fenced", "k1")
    detail = world["runtime"].notes_service.detail("k1")
    first, types = detail.editorial_blocks
    change = dict(FENCED["editorial_changes"][0], block_key=types.key)
    world["replies"]["Completa"] = {"editorial_changes": [change]}
    output = _converse(world, thread, "Completa", "e-fenced")
    assert output["agent_turn"]["editorial_edit"]["applied"] == 1
    after = _k1(world)
    assert after.endswith(HISTORY)
    body = after.split("---", 2)[2]
    kinds = [block.kind for block in editorial.blocks(body)]
    # The rewrite keeps its own headings (one text block each) and the example follows them.
    assert kinds == ["text", "text", "text", "code"]
    assert editorial.blocks(body)[0].markdown == first.markdown
    assert "porcentaje = 100 * peso_fundentes / total" in after
    assert "```python" in after


def test_a_refused_change_says_why_in_the_trace() -> None:
    blocks = [{"key": "b1"}]
    items, applied, skipped, reasons = agent_chat.editorial_items(
        blocks,
        [
            {"action": "replace", "block_key": "nope", "kind": "text", "text": "x"},
            {"action": "insert", "block_key": None, "kind": "text", "text": "# Título 1"},
            {"action": "insert", "block_key": None, "kind": "visual", "text": "un esquema"},
            {"action": "insert", "block_key": "b1", "kind": "code", "text": "x = 1",
             "language": "python"},
        ],
        lambda request: None,
    )  # fmt: skip
    assert (applied, skipped) == (1, 3)
    assert [row["reason"] for row in reasons] == [
        "unknown_block", "EDITORIAL_TEXT_INVALID", "visual_unavailable"]  # fmt: skip
    assert items == [{"keep": "b1"}, {"block": {"kind": "code", "data": {"language": "python",
                                                                         "text": "x = 1"}}}]  # fmt: skip


def test_two_edits_undo_in_turn_and_a_new_fact_does_not_block_the_undo(world) -> None:
    """REG-EDITORIAL-UNDO-CHAIN (live 31/12/2026): with two agent edits, the earlier undo is
    refused while the later one is on top; undoing the later one, then the earlier one, puts
    the original content back. A fact appended to the history meanwhile stays and does not
    block the undo (only the content the edit left guards it)."""
    _activate(world["runtime"], "g-a", "ga", "Cerámica", EDITORIAL)
    runtime, actor = world["runtime"], AuthenticatedActorContext(ALEX)
    original = _k1(world).split("---", 2)[2]
    thread = _thread(world, "c-k1-chain", "k1")
    edits = []
    for message, text in (("Añade uno", "Primero."), ("Añade otro", "Segundo.")):
        world["replies"][message] = {"editorial_changes": [
            {"action": "insert", "block_key": None, "kind": "text", "text": text,
             "language": None}]}  # fmt: skip
        edits.append(_converse(world, thread, message, f"e-{text}")["agent_turn"]["editorial_edit"])
    with pytest.raises(DirectNoteMutationError):
        runtime.undo_editorial_edit(edits[0]["undo_id"], "undo-early", actor)
    # A fact recorded after both edits, outside the editorial region.
    path = next(world["vault"].rglob("k1.md"))
    fact = "\n- Probé un esmalte azul.\n  <!-- odyssey:fact request=later ordinal=0 -->\n"
    path.write_text(path.read_text(encoding="utf-8") + fact, encoding="utf-8")
    runtime.refresh_indexes()
    runtime.undo_editorial_edit(edits[1]["undo_id"], "undo-2nd", actor)
    runtime.undo_editorial_edit(edits[0]["undo_id"], "undo-1st", actor)
    assert _k1(world).split("---", 2)[2] == original + fact


def test_a_single_bracket_mention_becomes_a_link_or_plain_text(world) -> None:
    """REG-EDITORIAL-SINGLE-BRACKET-MENTION (live 31/12/2026): the instance wrote
    «[@pd-sql|Consultas SQL]» and it was stored as raw syntax. It reads as the same mention:
    a link when the note exists, its name as plain text when it does not."""
    _activate(world["runtime"], "g-a", "ga", "Cerámica", EDITORIAL)
    thread = _thread(world, "c-k1-single", "k1")
    world["replies"]["Enlaza"] = {"editorial_changes": [
        {"action": "insert", "block_key": None, "kind": "text",
         "text": "Como base tienes [@ks|Constancia]; ver [@nope|Fantasma].", "language": None}]}  # fmt: skip
    _converse(world, thread, "Enlaza", "e-single")
    text = _k1(world)
    assert "|Constancia]]" in text and "[@" not in text
    assert "ver Fantasma." in text
