"""Several instances of a native agent, each with its scope by note references (#177, 30/12).

REG-AGENT-INSTANCES and REG-AGENT-SCOPE (technical). Synthetic and offline: the agent's turn is
a synthetic function, the notes are a synthetic vault on the product NoteSchema (Goal,
Knowledge, Task), and the vault must stay byte-identical. Decision of the person (30/12):
proposal A of #177 with one root per instance, an optional alias, a label that names the scope
even without one, independent memory, threads and follow-up, and the declared relations
(including a knowledge's prerequisites) without walking the whole graph or widening any grant.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from odyssey_core.context import ContextIndex
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.property_progress import ProgressReader
from odyssey_core.reminders import ReminderStore
from odyssey_core.storage import VaultRepository
from odyssey_runtime import agent_chat, personal_agents
from odyssey_runtime.agent_chat import PersonalAgentResponder
from odyssey_runtime.composition import RuntimeComposition
from odyssey_runtime.gaia import GaiaDesigner
from odyssey_runtime.reminders import ReminderService
from tests.core.test_thread_follow_up import Embedder
from tests.core.test_thread_follow_up import _write as _write_note
from tests.runtime.test_personal_agents import ALEX, _gaia_answer, _op, _vault_digest

NOW = "2026-12-30T10:00:00+01:00"
PRODUCT_SCHEMA = json.loads(
    (Path(__file__).resolve().parents[2] / "config" / "note-schema.json").read_text()
)
# Two independent learning goals; one knowledge note serves both (a shared note).
NOTES = [
    ("goals/ga.md", "ga", "Aprender cerámica", {"type": "goal", "tasks": ["t1"]}),
    ("goals/ga2.md", "ga2", "Torno básico", {"type": "goal", "parent_goal": "ga"}),
    ("goals/ga3.md", "ga3", "Centrar el barro", {"type": "goal", "parent_goal": "ga2"}),
    ("tasks/t1.md", "t1", "Apuntarse al taller", {"type": "task", "status": "pending"}),
    ("knowledge/k1.md", "k1", "Esmaltes", {"type": "knowledge", "goals": ["ga"],
                                            "prerequisites": ["k0"], "knowledge_state": "learning"}),
    # k0 is reached only as a prerequisite; its own prerequisite closes a cycle back to k1.
    ("knowledge/k0.md", "k0", "Química básica", {"type": "knowledge", "prerequisites": ["k1"],
                                                  "knowledge_state": "to_explore"}),
    ("knowledge/ks.md", "ks", "Constancia", {"type": "knowledge", "goals": ["ga", "gb"],
                                              "knowledge_state": "applied"}),
    ("goals/gb.md", "gb", "Correr un maratón", {"type": "goal"}),
    ("knowledge/kb.md", "kb", "Ritmos de carrera", {"type": "knowledge", "goals": ["gb"],
                                                     "knowledge_state": "learning"}),
]  # fmt: skip


class _Calendar:
    def calendar_roles(self) -> dict:
        return {}

    def note_metadata(self) -> dict:
        return {}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", "Europe/Madrid")
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    monkeypatch.setenv("ODYSSEY_TEST_CLOCK_NOW", NOW)
    vault = tmp_path / "vault"
    vault.mkdir()
    for path, note_id, name, extra in NOTES:
        _write_note(vault, path, note_id, name, "", **extra)
    schema = copy.deepcopy(PRODUCT_SCHEMA)
    repository = VaultRepository(vault)
    index = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    index.rebuild(repository, schema, Embedder())
    contexts: list[dict] = []

    def agent(context, reader=None):
        contexts.append(context)
        memory = (
            [{"kind": "decision", "text": context["user_message"].split(":", 1)[1].strip()}]
            if context["user_message"].startswith("recuerda:")
            else []
        )
        return {"answer": "De acuerdo.", "reminders": [], "memory_entries": memory,
                "explanation": "synthetic"}  # fmt: skip

    runtime = RuntimeComposition(
        core_execute=lambda *args: None,
        refresh_indexes=lambda: None,
        notes_service=NotesQueryService(repository, schema, index),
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
    )
    return {"runtime": runtime, "contexts": contexts, "tmp_path": tmp_path,
            "before": _vault_digest(tmp_path)}  # fmt: skip


def _activate(runtime, draft_id, instance=None, permissions=None):
    draft = _op(runtime, ALEX, "gaia_begin", draft_id=draft_id, template_id="quiron")["draft"]
    if permissions is not None:
        draft = _op(runtime, ALEX, "gaia_update", draft_id=draft_id,
                    expected_revision=draft["revision"],
                    permissions={**draft["permissions"], **permissions})["draft"]  # fmt: skip
    consent = {"accepted": True, "permissions_digest": draft["permissions_digest"],
               "autonomous": draft["autonomous"]}  # fmt: skip
    extra = {"instance": instance} if instance is not None else {}
    return _op(runtime, ALEX, "gaia_save", draft_id=draft_id,
               expected_revision=draft["revision"], consent=consent, **extra)["agent"]  # fmt: skip


def _space_ids(runtime, agent_id):
    space = _op(runtime, ALEX, "agent_space", agent_id=agent_id)
    return space, {
        section["id"]: sorted(item["id"] for item in section.get("items") or [])
        for section in space["sections"]
    }


def _root(world):
    return ConversationRootResolver(world["tmp_path"] / "state").resolve(ALEX)


def test_two_instances_of_one_template_keep_memory_threads_and_follow_up_apart(world) -> None:
    runtime = world["runtime"]
    a = _activate(runtime, "gaia-q1", {"scope": {"root": "ga"}})
    b = _activate(runtime, "gaia-q2", {"scope": {"root": "gb"}, "alias": "Maratón"})
    assert a["agent_id"] != b["agent_id"] and a["template_id"] == b["template_id"] == "quiron"
    listed = {row["agent_id"]: row for row in _op(runtime, ALEX, "olimpo_agents")["agents"]}
    name = a["name"]
    # The label names the scope: the root's name without an alias, the alias with one.
    assert listed[a["agent_id"]]["label"] == f"{name} · Aprender cerámica"
    assert listed[b["agent_id"]]["label"] == f"{name} · Maratón"
    assert listed[a["agent_id"]]["scope"] == {"root": "ga", "exclude": []}

    turn_a = _op(runtime, ALEX, "agent_chat_turn", agent_id=a["agent_id"],
                 message="recuerda: practicar los martes", request_id="agent-turn-a1")  # fmt: skip
    turn_b = _op(runtime, ALEX, "agent_chat_turn", agent_id=b["agent_id"],
                 message="hola", request_id="agent-turn-b1")  # fmt: skip
    assert turn_a["conversation_id"] == f"agent-{a['agent_id']}"
    assert turn_b["conversation_id"] == f"agent-{b['agent_id']}"
    context_a, context_b = world["contexts"]
    # Each instance receives only its own memory, history and scope.
    assert context_b["own_memory"]["entries"] == []
    assert [row["text"] for row in context_b["conversation_history"]] == [
        context_b["conversation_history"][0]["text"]  # only B's own welcome
    ]
    assert context_a["scope"]["root"]["id"] == "ga" and context_b["scope"]["root"]["id"] == "gb"
    assert {n["id"] for n in context_a["scope"]["notes"]} == {"ga2", "ga3", "t1", "k1", "k0", "ks"}
    assert {n["id"] for n in context_b["scope"]["notes"]} == {"ks", "kb"}
    mem_a = _op(runtime, ALEX, "agent_memory", agent_id=a["agent_id"], action="list")["memory"]
    mem_b = _op(runtime, ALEX, "agent_memory", agent_id=b["agent_id"], action="list")["memory"]
    assert [e["text"] for e in mem_a["entries"]] == ["practicar los martes"]
    assert mem_b["entries"] == []
    root = _root(world)
    journal_a = agent_chat.load_journal(root, "vault", a["agent_id"])
    journal_b = agent_chat.load_journal(root, "vault", b["agent_id"])
    assert list(journal_a["turns"]) == ["agent-turn-a1"]
    assert list(journal_b["turns"]) == ["agent-turn-b1"]
    # Deleting one instance leaves the other's memory and thread intact.
    _op(runtime, ALEX, "personal_agent_delete", agent_id=a["agent_id"],
        expected_revision=listed[a["agent_id"]]["revision"])  # fmt: skip
    assert [row["agent_id"] for row in _op(runtime, ALEX, "olimpo_agents")["agents"]] == [
        b["agent_id"]
    ]
    assert list(agent_chat.load_journal(root, "vault", b["agent_id"])["turns"]) == ["agent-turn-b1"]
    assert world["before"] == _vault_digest(world["tmp_path"])  # no note was written


def test_the_scope_follows_declared_relations_cuts_exclusions_and_survives_cycles(world) -> None:
    runtime = world["runtime"]
    agent = _activate(runtime, "gaia-q1", {"scope": {"root": "ga"}})
    space, ids = _space_ids(runtime, agent["agent_id"])
    # Sub-goals recursively, the root's tasks, its knowledge and their prerequisites (k0, with a
    # cycle back to k1); the other goal and its own knowledge stay out; the shared note is in.
    assert ids["goals"] == ["ga", "ga2", "ga3"]
    assert ids["knowledge"] == ["k0", "k1", "ks"]
    assert space["scope"]["root"] == {"id": "ga", "name": "Aprender cerámica", "type": "goal"}
    assert space["scope"]["state"] == "ok" and space["scope"]["omitted"] == 0
    goals = next(s for s in space["sections"] if s["id"] == "goals")
    assert "goal_progress" in next(i for i in goals["items"] if i["id"] == "ga")["progress"]
    # Excluding a sub-goal cuts its branch; the exclusion is shown, never hidden silently.
    view = _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"],
               expected_revision=agent["revision"],
               scope={"root": "ga", "exclude": ["ga2"]})  # fmt: skip
    assert [row["id"] for row in view["scope"]["excluded"]] == ["ga2"]
    _space, ids = _space_ids(runtime, agent["agent_id"])
    assert ids["goals"] == ["ga"]
    # The walk is bounded and counts what it leaves out.
    snapshot = runtime.notes_service._grounded_vault_notes()
    reader = ProgressReader(PRODUCT_SCHEMA, {k: v.summary for k, v in snapshot.items()})
    also = [{"on": "knowledge", "type": "knowledge", "property": "prerequisites",
             "direction": "outgoing"}]  # fmt: skip
    small = reader.scope("ga", also=also, limit=2)
    assert len(small["members"]) == 2 and small["omitted"] >= 1
    assert reader.scope("missing")["state"] == "root_missing"
    # Without the template's extra relation, prerequisites are not followed.
    assert "k0" not in reader.scope("ga")["members"]


def test_a_scope_never_widens_permissions_and_needs_notes_read_to_reach_the_agent(world) -> None:
    runtime = world["runtime"]
    agent = _activate(runtime, "gaia-q1", permissions={"notes.read": {"mode": "off"}})
    before = {key: agent[key] for key in ("permissions", "consent", "permission_history")}
    view = _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"],
               expected_revision=agent["revision"], scope={"root": "ga"},
               alias="Cerámica")  # fmt: skip
    after = view["agent"]
    assert {key: after[key] for key in before} == before
    assert after["permissions"]["notes.read"]["mode"] == "off"
    _op(runtime, ALEX, "agent_chat_turn", agent_id=agent["agent_id"], message="hola",
        request_id="agent-turn-n1")  # fmt: skip
    context = world["contexts"][-1]
    assert "scope" not in context and context["can_read_notes"] is False
    # The sheet still shows the scope: showing it grants the agent nothing.
    assert view["scope"]["root"]["id"] == "ga" and view["label"].endswith("· Cerámica")


def test_a_root_is_an_existing_note_of_a_type_the_template_follows(world) -> None:
    runtime = world["runtime"]
    agent = _activate(runtime, "gaia-q1")
    for scope, message in (
        ({"root": "k1"}, "not of a type"),
        ({"root": "nope"}, "not an available note"),
        ({"root": "ga", "extra": 1}, "root and exclusions"),
        ({"root": "../x"}, "note id"),
    ):
        with pytest.raises(Exception, match=message):
            _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"],
                expected_revision=agent["revision"], scope=scope)  # fmt: skip
    with pytest.raises(Exception, match="40 characters"):
        _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"],
            expected_revision=agent["revision"], alias="x" * 41)  # fmt: skip
    with pytest.raises(Exception, match="stale"):
        _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"],
            expected_revision=agent["revision"] + 5, alias="Otro")  # fmt: skip
    # A failed activation with a bad root saves nothing.
    with pytest.raises(Exception, match="not of a type"):
        _activate(runtime, "gaia-q2", {"scope": {"root": "t1"}})
    assert len(_op(runtime, ALEX, "olimpo_agents")["agents"]) == 1
    # Before anything is saved, a template's activation offers the possible roots.
    begun = _op(runtime, ALEX, "gaia_begin", draft_id="gaia-q3", template_id="quiron")
    assert sorted(row["id"] for row in begun["scope_candidates"]) == ["ga", "ga2", "ga3", "gb"]
    # The candidates for a root are the notes of the template's root types.
    listed = _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"], candidates=True)
    assert sorted(row["id"] for row in listed["candidates"]) == ["ga", "ga2", "ga3", "gb"]
    assert listed["root_types"] == ["goal"]
    # A root still to be chosen (a new goal proposed in the chat) shows no note at all.
    pending = _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"],
                  expected_revision=agent["revision"], scope={"root": None})  # fmt: skip
    assert pending["scope"]["state"] == "pending" and pending["label"].endswith(
        "ámbito por definir"
    )
    _space, ids = _space_ids(runtime, agent["agent_id"])
    assert ids["goals"] == [] and ids["knowledge"] == []


def test_an_instance_from_before_177_keeps_its_data_and_reads_the_whole_account(world) -> None:
    runtime = world["runtime"]
    legacy = _activate(runtime, "gaia-q1")
    _op(runtime, ALEX, "agent_chat_turn", agent_id=legacy["agent_id"],
        message="recuerda: empezar por los esmaltes", request_id="agent-turn-l1")  # fmt: skip
    root = _root(world)
    # A record written before #177 has neither alias nor scope; a proposal has no thread.
    journal = agent_chat.load_journal(root, "vault", legacy["agent_id"])
    journal["proposals"].append({"proposal_id": "p-old", "status": "pending", "kind": "reminder",
                                 "capability_id": "reminders.create",
                                 "spec": {"text": "repasar", "anchor": {"at": NOW}}})  # fmt: skip
    agent_chat._save_journal(root, "vault", journal)
    record = personal_agents.get_agent(root, "vault", legacy["agent_id"])
    assert "scope" not in record and "alias" not in record
    _space, ids = _space_ids(runtime, legacy["agent_id"])
    assert ids["goals"] == ["ga", "ga2", "ga3", "gb"]  # as before: every goal of the account
    listed = _op(runtime, ALEX, "olimpo_agents")["agents"][0]
    assert listed["label"] == f"{legacy['name']} · toda la cuenta"
    begun = _op(runtime, ALEX, "agent_chat_begin", agent_id=legacy["agent_id"])
    assert [row["proposal_id"] for row in begun["journal"]["proposals"]] == ["p-old"]
    assert [row["conversation_id"] for row in begun["threads"]] == [f"agent-{legacy['agent_id']}"]
    _op(runtime, ALEX, "agent_chat_turn", agent_id=legacy["agent_id"], message="hola",
        request_id="agent-turn-l2")  # fmt: skip
    assert "scope" not in world["contexts"][-1]
    # Choosing a root later keeps its memory, thread and journal.
    _op(runtime, ALEX, "agent_instance", agent_id=legacy["agent_id"],
        expected_revision=record["revision"], scope={"root": "ga"})  # fmt: skip
    memory = _op(runtime, ALEX, "agent_memory", agent_id=legacy["agent_id"], action="list")
    assert [e["text"] for e in memory["memory"]["entries"]] == ["empezar por los esmaltes"]
    assert set(agent_chat.load_journal(root, "vault", legacy["agent_id"])["turns"]) == {
        "agent-turn-l1", "agent-turn-l2",
    }  # fmt: skip


def test_an_instance_may_have_several_threads_each_named_by_its_instance(world) -> None:
    runtime = world["runtime"]
    agent = _activate(runtime, "gaia-q1", {"scope": {"root": "ga"}})
    agent_id = agent["agent_id"]
    first = _op(runtime, ALEX, "agent_chat_begin", agent_id=agent_id)
    second = _op(runtime, ALEX, "agent_chat_begin", agent_id=agent_id, new_thread=True)
    assert first["conversation_id"] == f"agent-{agent_id}"
    assert second["conversation_id"] == f"agent-{agent_id}_2"
    assert [row["number"] for row in second["threads"]] == [1, 2]
    assert second["label"] == f"{agent['name']} · Aprender cerámica"
    _op(runtime, ALEX, "agent_chat_turn", agent_id=agent_id, conversation_id=f"agent-{agent_id}_2",
        message="hola desde el segundo", request_id="agent-turn-s1")  # fmt: skip
    root = _root(world)
    texts = lambda cid: [t["text"] for t in LocalConversationStore(root, cid).load_main_page(  # noqa: E731
        limit=50)["turns"] if t["role"] == "user"]  # fmt: skip
    assert texts(f"agent-{agent_id}_2") == ["hola desde el segundo"]
    assert texts(f"agent-{agent_id}") == []
    # The turn's history is its own thread's; memory and follow-up stay the instance's.
    _op(runtime, ALEX, "agent_chat_turn", agent_id=agent_id, message="hola desde el primero",
        request_id="agent-turn-s2")  # fmt: skip
    history = [row["text"] for row in world["contexts"][-1]["conversation_history"]]
    assert "hola desde el segundo" not in history
    # Another instance's thread or a malformed one is refused.
    other = _activate(runtime, "gaia-q2", {"scope": {"root": "gb"}})
    _op(runtime, ALEX, "agent_chat_begin", agent_id=other["agent_id"])
    with pytest.raises(Exception, match="not this agent's"):
        _op(runtime, ALEX, "agent_chat_begin", agent_id=agent_id,
            conversation_id=f"agent-{other['agent_id']}")  # fmt: skip
    for bad in (f"agent-{agent_id}_01", f"agent-{agent_id}_1", f"agent-{agent_id}_99", "agent-x"):
        assert agent_chat.thread_ref(bad) is None or bad == "agent-x"
    # The conversation list names each thread by its instance.
    conversations = runtime.list_conversations(_actor())
    named = {
        item["conversation_id"]: item["agent_thread"]
        for item in conversations
        if "agent_thread" in item
    }
    assert named[f"agent-{agent_id}_2"] == {
        "agent_id": agent_id, "number": 2, "template_id": "quiron",
        "label": f"{agent['name']} · Aprender cerámica", "scope_label": "Aprender cerámica",
    }  # fmt: skip
    assert named[f"agent-{other['agent_id']}"]["label"] == f"{agent['name']} · Correr un maratón"


def test_equal_labels_get_a_number_and_a_custom_agent_has_no_scope(world) -> None:
    runtime = world["runtime"]
    one = _activate(runtime, "gaia-q1", {"scope": {"root": "ga"}})
    two = _activate(runtime, "gaia-q2", {"scope": {"root": "ga"}})
    labels = {
        row["agent_id"]: row["label"] for row in _op(runtime, ALEX, "olimpo_agents")["agents"]
    }
    assert labels[one["agent_id"]] != labels[two["agent_id"]]
    assert sorted(labels.values())[1].endswith("(2)")
    agents = [{"agent_id": "pa-1", "name": "Iris", "created_at": "1"}]
    assert personal_agents.instance_labels(agents, {}, "es") == {"pa-1": "Iris"}


def _actor():
    from odyssey_runtime.composition import AuthenticatedActorContext

    return AuthenticatedActorContext(ALEX)


def test_a_scheduled_turn_follows_the_instance_scope_and_its_notice_names_it(world) -> None:
    from datetime import datetime

    from tests.runtime.test_personal_activation import DAILY, _grant

    runtime = world["runtime"]
    agent = _grant(runtime, _activate(runtime, "gaia-q1", {"scope": {"root": "gb"}}))
    _op(runtime, ALEX, "agent_activation", agent_id=agent["agent_id"],
        expected_revision=agent["revision"], activation=DAILY)  # fmt: skip
    notices, seen = [], []

    class Emitter:
        def send_agent_message(
            self, actor, agent_id, message_id, text, *, title=None, conversation_id=None
        ):
            notices.append((agent_id, title, conversation_id))
            return 1

    def speaks(context, reader=None):
        seen.append(context)
        return {"answer": "¿Salimos a correr el sábado?", "reminders": [], "memory_entries": [],
                "explanation": "synthetic follow-up"}  # fmt: skip

    runtime.web_push = {"emitter": Emitter(), "store": None, "public_key": "k"}
    at = datetime.fromisoformat("2026-12-30T19:05:00+01:00")
    outcome = runtime.personal_activate(
        ALEX, agent["agent_id"], now=at, responder=PersonalAgentResponder(synthetic=speaks)
    )
    assert outcome["outcome"] == "message"
    assert seen[0]["scope"]["root"]["id"] == "gb"
    assert {n["id"] for n in seen[0]["scope"]["notes"]} == {"ks", "kb"}
    # #190: the notice names the thread the message is in, which a tap opens.
    assert notices == [
        (agent["agent_id"], f"{agent['name']} · Correr un maratón", f"agent-{agent['agent_id']}")
    ]


def test_the_plan_relates_its_calendar_rows_without_failing_the_space(world) -> None:
    """REG-AGENT-SPACE-PLAN (30/12, found while testing #177): relating the plan's calendar rows
    asked the notes query for a 64-row page (limit 40), so the whole space failed as soon as the
    plan had one row. The plan keeps the rows linked to the scope's goals and knowledge."""

    class Row:
        def __init__(self, note_id: str) -> None:
            self.note_id, self.note_type, self.name, self.status = (
                note_id,
                "task",
                note_id,
                "pending",
            )
            self.deadline = self.target_date = None
            self.overdue = False

    class Calendar:
        def actionable(self, *_args):
            return type("Listing", (), {"overdue": [], "open": [Row("t1"), Row("x-out")]})()

    runtime = world["runtime"]
    runtime.calendar_service = Calendar()
    agent = _activate(runtime, "gaia-q1", {"scope": {"root": "ga"}})
    space = _op(runtime, ALEX, "agent_space", agent_id=agent["agent_id"])
    plan = next(section for section in space["sections"] if section["id"] == "plan")
    assert "unavailable" not in plan
    assert [item["note_id"] for item in plan["items"]] == ["t1"]  # the root's task; the rest is out


def test_labels_read_only_the_roots_notes(world, monkeypatch) -> None:
    """REG-AGENT-LABEL-READS (#177 review, 30/12): naming instances read and validated the whole
    vault on every conversation list, Olimpo opening, chat and push (~0.4 s per 1500 notes on
    the Raspberry). Labels read only the roots' notes, through the index."""
    runtime = world["runtime"]
    first = _activate(runtime, "gaia-q1", {"scope": {"root": "ga"}})
    _activate(runtime, "gaia-q2", {"scope": {"root": "gb"}, "alias": "Maratón"})
    _op(runtime, ALEX, "agent_chat_begin", agent_id=first["agent_id"])

    def whole_vault():
        raise AssertionError("labels must not read the whole vault")

    monkeypatch.setattr(runtime.notes_service, "_grounded_vault_notes", whole_vault)
    agents = _op(runtime, ALEX, "olimpo_agents")["agents"]
    assert sorted((item["label"], item["scope_label"]) for item in agents) == [
        ("Quirón · Aprender cerámica", "Aprender cerámica"),
        ("Quirón · Maratón", "Maratón"),
    ]
    threads = [item["agent_thread"] for item in runtime.list_conversations(_actor())
               if "agent_thread" in item]  # fmt: skip
    assert [row["label"] for row in threads] == ["Quirón · Aprender cerámica"]


def test_a_template_name_follows_the_page_language_without_changing_the_agent(world) -> None:
    """REG-AGENT-NAME-LANGUAGE (#177 review, 30/12): with no saved interface language, a
    template's draft took the English texts («Chiron»), which stayed in the instance. The draft
    now takes the page's language (else Spanish); an older instance is shown in the page's
    language without changing its record; a text the person edited stays theirs."""
    runtime = world["runtime"]
    plain = _activate(runtime, "gaia-q1", {"scope": {"root": "ga"}})
    assert plain["name"] == "Quirón"
    english = _op(runtime, ALEX, "gaia_begin", draft_id="gaia-en", template_id="quiron",
                  language="en")["draft"]  # fmt: skip
    assert english["definition"]["name"] == "Chiron"
    consent = {"accepted": True, "permissions_digest": english["permissions_digest"],
               "autonomous": english["autonomous"]}  # fmt: skip
    older = _op(runtime, ALEX, "gaia_save", draft_id="gaia-en", consent=consent,
                expected_revision=english["revision"])["agent"]  # fmt: skip
    shown = {item["agent_id"]: item for item in
             _op(runtime, ALEX, "olimpo_agents", language="es")["agents"]}  # fmt: skip
    assert shown[older["agent_id"]]["name"] == "Quirón"
    assert shown[older["agent_id"]]["label"] == "Quirón · toda la cuenta"
    assert personal_agents.get_agent(_root(world), "vault", older["agent_id"])["name"] == "Chiron"
    chat = _op(runtime, ALEX, "agent_chat_begin", agent_id=older["agent_id"], language="en")
    assert chat["agent"]["name"] == "Chiron" and chat["scope_label"] == "whole account"
    edited = {**personal_agents.get_agent(_root(world), "vault", older["agent_id"]),
              "name": "Mi guía", "description": "Mía"}  # fmt: skip
    assert personal_agents.presented(edited, "es")["name"] == "Mi guía"
    assert personal_agents.presented(edited, "es")["description"] == "Mía"


def _break_note(world, note_id: str) -> None:
    """Make an indexed note invalid in Markdown (an edit outside Odyssey, synthetic)."""
    path = next(p for p, nid, *_ in NOTES if nid == note_id)
    (world["tmp_path"] / "vault" / path).write_text(f"---\nid: {note_id}\n---\nsin tipo\n")


def test_an_unreadable_goal_never_blocks_choosing_a_root(world) -> None:
    """REG-AGENT-ROOT-CANDIDATES (#177 review B4, 30/12): one indexed goal that could not be read
    made gaia_begin fail (no Quirón could be activated) and hid the sheet's scope section. The
    candidates are read note by note: the unreadable one is left out and counted."""
    runtime = world["runtime"]
    agent = _activate(runtime, "gaia-q1", {"scope": {"root": "ga"}})
    _break_note(world, "gb")
    begun = _op(runtime, ALEX, "gaia_begin", draft_id="gaia-q9", template_id="quiron")
    assert [row["id"] for row in begun["scope_candidates"]] == ["ga", "ga2", "ga3"]
    assert begun["scope_candidates_unreadable"] == 1
    shown = _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"], candidates=True)
    assert "gb" not in [row["id"] for row in shown["candidates"]]
    assert shown["candidates_unreadable"] == 1
    # Activating a second instance still works, with a readable root.
    second = _activate(runtime, "gaia-q8", {"scope": {"root": "ga2"}})
    assert second["scope"] == {"root": "ga2", "exclude": []}


def test_an_unreadable_plan_row_marks_the_plan_unavailable_not_the_space(world) -> None:
    """REG-AGENT-SPACE-PLAN-ROW (#191 review P3, 30/12): relating the plan's calendar rows reads
    their notes outside the per-section handling, so one row whose note could not be read failed
    the whole space of an instance without scope (the whole account, as before #177). Now the
    plan says it cannot be shown, with the reason, and the other sections stay."""

    class Row:
        def __init__(self, note_id: str) -> None:
            self.note_id, self.note_type, self.name, self.status = (
                note_id,
                "task",
                note_id,
                "pending",
            )
            self.deadline = self.target_date = None
            self.overdue = False

    class Calendar:
        def actionable(self, *_args):
            return type("Listing", (), {"overdue": [], "open": [Row("t1")]})()

    runtime = world["runtime"]
    runtime.calendar_service = Calendar()
    agent = _activate(runtime, "gaia-q1")  # no scope: the whole account
    _break_note(world, "t1")
    space = _op(runtime, ALEX, "agent_space", agent_id=agent["agent_id"])
    by_id = {section["id"]: section for section in space["sections"]}
    assert by_id["plan"]["unavailable"] is True and by_id["plan"]["reason"]
    assert "items" not in by_id["plan"]
    # The notes sections of an instance without scope read the existing feed, which already says
    # per section that it cannot load; sections that do not read notes stay.
    assert by_id["goals"]["unavailable"] is True
    assert not by_id["progress"].get("unavailable") and not by_id["reviews"].get("unavailable")


def test_without_the_index_a_root_is_never_offered_for_replacement(world, monkeypatch) -> None:
    """REG-AGENT-SCOPE-INDEX (#191 final review, 30/12): when the index could not be read the
    root was taken for unreadable, and the sheet offered to replace it (a save would have lost
    the root and its exclusions). Without the index the scope is unavailable, and the root
    candidates are said to be unlistable rather than absent."""
    runtime = world["runtime"]
    agent = _activate(runtime, "gaia-q1", {"scope": {"root": "gb", "exclude": ["kb"]}})
    path = next(p for p, nid, *_ in NOTES if nid == "gb")
    (world["tmp_path"] / "vault" / path).write_text("no front matter at all\n")
    monkeypatch.setattr(runtime.notes_service.context_index, "path",
                        world["tmp_path"] / "missing" / "context.sqlite3")  # fmt: skip
    shown = _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"], candidates=True)
    assert shown["scope"]["state"] == "unavailable"
    assert shown["candidates"] is None
    assert shown["agent"]["scope"] == {"root": "gb", "exclude": ["kb"]}
    begun = _op(runtime, ALEX, "gaia_begin", draft_id="gaia-q9", template_id="quiron")
    assert begun["scope_candidates"] is None


# The scope reads only what it reaches (#191, principle agreed 30/12) ---------------------------
#
# REG-AGENT-SCOPE-MATRIX. The scope is a focus, never access: it is read from the root along the
# declared relations, each note through the notes index and from Markdown, so a note it does not
# reach never affects it. The root that cannot be read is one state (root_unavailable, with its
# reason) and may be replaced; a linked note that cannot be read makes the scope partial and the
# progress depending on it unknown; only an unreadable index leaves it unavailable.


def _scope(runtime, agent_id):
    return _op(runtime, ALEX, "agent_instance", agent_id=agent_id)["scope"]


def test_a_note_the_scope_does_not_reach_never_affects_it(world) -> None:
    """R1 (REG-AGENT-SCOPE-UNREADABLE, #177 review and #191 final review): one invalid note
    elsewhere, or two notes claiming one identity, made the scope (or the chat and the space)
    fail. A note the scope does not reach is never read for it."""
    runtime = world["runtime"]
    agent_id = _activate(runtime, "gaia-q1", {"scope": {"root": "ga", "exclude": ["k1"]}})[
        "agent_id"
    ]
    before = _scope(runtime, agent_id)
    vault = world["tmp_path"] / "vault"
    (vault / "broken.md").write_text("---\nid: broken\n---\nsin tipo\n")
    (vault / "stray.md").write_text("no front matter at all\n")
    _break_note(world, "kb")  # indexed, linked only to another goal
    _write_note(vault, "goals/copy.md", "gb", "Copia", "", type="goal")  # a duplicate identity
    assert _scope(runtime, agent_id) == before and before["state"] == "ok"
    _op(runtime, ALEX, "agent_chat_turn", agent_id=agent_id, message="hola",
        request_id="agent-turn-u0")  # fmt: skip
    scope = world["contexts"][-1]["scope"]
    assert scope["state"] == "ok" and scope["root"]["id"] == "ga" and scope["unreadable"] == []
    space = _op(runtime, ALEX, "agent_space", agent_id=agent_id)
    by_id = {section["id"]: section for section in space["sections"]}
    assert not any(by_id[key].get("unavailable") for key in ("goals", "knowledge", "progress"))
    assert [row["id"] for row in by_id["goals"]["items"]] == ["ga", "ga2", "ga3"]


def test_an_unreadable_root_is_root_unavailable_and_another_root_works_at_once(world) -> None:
    """R2 (#177 review B2/B4, #191 final review): the person corrects an instance whose root
    cannot be read; the new root's scope follows at once although the old note is still broken,
    and memory, threads, permissions and the saved exclusions stay."""
    runtime = world["runtime"]
    agent = _activate(runtime, "gaia-q1", {"scope": {"root": "gb", "exclude": ["kb"]}})
    agent_id = agent["agent_id"]
    _op(runtime, ALEX, "agent_chat_turn", agent_id=agent_id,
        message="recuerda: correr los jueves", request_id="agent-turn-r1")  # fmt: skip
    _break_note(world, "gb")
    shown = _op(runtime, ALEX, "agent_instance", agent_id=agent_id, candidates=True)
    assert shown["scope"]["state"] == "root_unavailable"
    assert shown["scope"]["reason"] == "invalid" and shown["scope"]["root"] is None
    assert shown["scope"]["root_ref"] == {"id": "gb", "name": "Correr un maratón", "type": "goal",
                                          "reason": "invalid"}  # fmt: skip
    assert shown["agent"]["scope"] == {"root": "gb", "exclude": ["kb"]}  # nothing replaced
    changed = _op(runtime, ALEX, "agent_instance", agent_id=agent_id,
                  expected_revision=shown["agent"]["revision"],
                  scope={"root": "ga", "exclude": ["k1", "kb"]})  # fmt: skip
    assert changed["scope"]["state"] == "ok" and changed["scope"]["root"]["id"] == "ga"
    # «kb» is not linked to «ga» (not met now), yet it stays excluded as the person saved it.
    assert changed["agent"]["scope"] == {"root": "ga", "exclude": ["k1", "kb"]}
    assert [row["id"] for row in changed["scope"]["excluded"]] == ["k1"]
    memory = _op(runtime, ALEX, "agent_memory", agent_id=agent_id, action="list")["memory"]
    assert [entry["text"] for entry in memory["entries"]] == ["correr los jueves"]
    assert [row["number"] for row in _op(runtime, ALEX, "agent_chat_begin",
                                         agent_id=agent_id)["threads"]] == [1]  # fmt: skip
    assert changed["agent"]["permissions"] == agent["permissions"]


def test_a_root_that_cannot_be_read_never_hides_another_instances_label(world) -> None:
    """Smoke of the matrix (30/12): labels read the roots in one batch, so one unreadable root
    left every instance without its root's name, and its own label said «scope to choose». Each
    root is read alone; one that cannot be read says the root is unavailable."""
    runtime = world["runtime"]
    first = _activate(runtime, "gaia-q1", {"scope": {"root": "ga"}})
    second = _activate(runtime, "gaia-q2", {"scope": {"root": "gb"}})
    _break_note(world, "gb")
    labels = {
        agent_id: _op(runtime, ALEX, "agent_instance", agent_id=agent_id)["scope_label"]
        for agent_id in (first["agent_id"], second["agent_id"])
    }
    assert labels == {first["agent_id"]: "Aprender cerámica",
                      second["agent_id"]: "raíz no disponible"}  # fmt: skip


def test_labels_and_the_root_check_read_roots_as_the_scope_does(world, monkeypatch) -> None:
    """Review of 46011fce: labels read each root by its index row, so a deleted root never makes
    them scan the vault (once per root, on every conversation list); the root check reads the
    root as the scope does, so a root the index does not have yet is not accepted only to be
    reported unavailable (Core reconciles the index after each write)."""
    runtime = world["runtime"]
    vault = world["tmp_path"] / "vault"
    agent = _activate(runtime, "gaia-q1", {"scope": {"root": "gb"}})
    _write_note(vault, "goals/gb.md", "gb", "Correr un maratón", "", type="goal", deleted=True)
    _write_note(vault, "goals/gn.md", "gn", "Nadar", "", type="goal")  # not indexed yet
    repository = runtime.notes_service.repository
    monkeypatch.setattr(repository, "list_markdown_paths",
                        lambda: pytest.fail("labels scanned the vault"))  # fmt: skip
    shown = _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"])
    assert shown["scope_label"] == "raíz no disponible"
    assert shown["scope"]["reason"] == "missing"
    with pytest.raises(Exception, match="not an available note"):
        _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"],
            expected_revision=shown["agent"]["revision"], scope={"root": "gn"})  # fmt: skip


def test_a_root_without_front_matter_is_unreadable_and_a_removed_one_is_missing(world) -> None:
    """Short review of 9df9413f and R3: a root whose front matter cannot be parsed is known by
    its index row (invalid); a root whose file is gone is index_behind until Core reconciles the
    index; a soft-deleted root is missing, also while another note is broken; the person can
    choose another root in every case."""
    runtime = world["runtime"]
    agent_id = _activate(runtime, "gaia-q1", {"scope": {"root": "gb"}})["agent_id"]
    vault = world["tmp_path"] / "vault"
    (vault / "goals" / "gb.md").write_text("no front matter at all\n")
    assert _scope(runtime, agent_id)["reason"] == "invalid"
    (vault / "goals" / "gb.md").unlink()
    (vault / "broken.md").write_text("---\nid: broken\n---\nsin tipo\n")
    scope = _scope(runtime, agent_id)
    assert scope["state"] == "root_unavailable" and scope["reason"] == "index_behind"
    _write_note(vault, "goals/gb.md", "gb", "Correr un maratón", "", type="goal", deleted=True)
    assert _scope(runtime, agent_id)["reason"] == "missing"
    # The sheet still lets the person choose another root.
    shown = _op(runtime, ALEX, "agent_instance", agent_id=agent_id, candidates=True)
    assert "ga" in [row["id"] for row in shown["candidates"]]


def test_an_unreadable_linked_note_makes_the_scope_partial_and_its_progress_unknown(world) -> None:
    """#191 final review: following the scope without an unreadable task computed the goal's
    progress from the readable ones only (a goal could look complete). The task is named as
    unreadable (as the index recorded it), the scope is partial, the progress that depends on
    it is unknown, and the rest is still followed; the agent receives the same."""
    runtime = world["runtime"]
    agent_id = _activate(runtime, "gaia-q1", {"scope": {"root": "ga"}})["agent_id"]
    before = _op(runtime, ALEX, "agent_space", agent_id=agent_id)
    _break_note(world, "t1")
    scope = _scope(runtime, agent_id)
    assert scope["state"] == "partial"
    assert scope["unreadable"] == [
        {"id": "t1", "name": "Apuntarse al taller", "type": "task", "reason": "invalid"}
    ]
    assert "t1" not in [row["id"] for row in scope["notes"]]
    assert {"ga2", "ga3", "k1", "k0", "ks"} <= {row["id"] for row in scope["notes"]}
    space = _op(runtime, ALEX, "agent_space", agent_id=agent_id)
    progress = {
        item["id"]: item.get("progress")
        for section in space["sections"]
        for item in section.get("items") or []
    }
    assert progress["ga"]["goal_progress"]["state"] == "unknown"
    # The knowledge progress does not depend on the task: still computed.
    assert (
        progress["ga"]["knowledge_progress"]
        == {
            item["id"]: item.get("progress")
            for section in before["sections"]
            for item in section.get("items") or []
        }["ga"]["knowledge_progress"]
    )
    _op(runtime, ALEX, "agent_chat_turn", agent_id=agent_id, message="¿cómo voy?",
        request_id="agent-turn-p1")  # fmt: skip
    seen = world["contexts"][-1]["scope"]
    assert seen["state"] == "partial" and seen["unreadable"][0]["id"] == "t1"


def test_a_note_changed_since_it_was_indexed_says_the_scope_may_be_behind(world) -> None:
    """Index consistency: a reached note edited outside Odyssey is read from Markdown (its
    current state), and the scope says the index is behind (partial, ``stale``) until the index
    is reconciled; then it is ok again."""
    runtime = world["runtime"]
    agent_id = _activate(runtime, "gaia-q1", {"scope": {"root": "ga"}})["agent_id"]
    vault = world["tmp_path"] / "vault"
    _write_note(vault, "tasks/t1.md", "t1", "Apuntarse al taller", "", type="task",
                status="completed")  # fmt: skip
    scope = _scope(runtime, agent_id)
    assert scope["state"] == "partial" and scope["stale"] == 1 and scope["unreadable"] == []
    runtime.notes_service.context_index.rebuild(
        VaultRepository(vault), runtime.notes_service.schema, Embedder()
    )
    assert _scope(runtime, agent_id)["state"] == "ok"


def test_the_scope_checks_each_reached_note_against_its_markdown(world) -> None:
    """Focused reviews of c44f8d53 and 6fcd4792; option A agreed 30/12: Core alone reconciles
    the index, the scope reuses it and checks each note it reaches. A relation the note's
    Markdown no longer holds is not followed; a note changed since indexing is read as it is
    now; a note gone from its indexed path, or whose path now holds another note, is
    index_behind (its progress is unknown, never computed from the rest); once Core reconciles
    the index the scope is ok again, a moved note found at its new path."""
    runtime = world["runtime"]
    vault = world["tmp_path"] / "vault"
    on_gb = _activate(runtime, "gaia-q1", {"scope": {"root": "gb"}})["agent_id"]
    on_ga = _activate(runtime, "gaia-q2", {"scope": {"root": "ga"}})["agent_id"]
    # «kb» now serves «ga» only: «gb» no longer reaches it.
    _write_note(vault, "knowledge/kb.md", "kb", "Ritmos de carrera", "", type="knowledge",
                goals=["ga"], knowledge_state="learning")  # fmt: skip
    scope = _scope(runtime, on_gb)
    assert [row["id"] for row in scope["notes"]] == ["ks"]
    assert scope["state"] == "partial" and scope["stale"] == 1
    # The root moved outside Odyssey and its old path holds another note.
    (vault / "goals" / "gb.md").rename(vault / "goals" / "maraton.md")
    _write_note(vault, "goals/gb.md", "gz", "Otro objetivo", "", type="goal")
    scope = _scope(runtime, on_gb)
    assert scope["state"] == "root_unavailable" and scope["reason"] == "index_behind"
    assert scope["root_ref"]["name"] == "Correr un maratón"
    # A task gone from its path: the goal's task progress is unknown, the rest still followed.
    (vault / "tasks" / "t1.md").unlink()
    scope = _scope(runtime, on_ga)
    assert scope["state"] == "partial"
    assert scope["unreadable"][0] == {"id": "t1", "name": "Apuntarse al taller", "type": "task",
                                      "reason": "index_behind"}  # fmt: skip
    space = _op(runtime, ALEX, "agent_space", agent_id=on_ga)
    goal = next(item for section in space["sections"] for item in section.get("items") or []
                if item["id"] == "ga")  # fmt: skip
    assert goal["progress"]["goal_progress"]["state"] == "unknown"
    # Core reconciles the index (here: the same rebuild Core runs): all is current again.
    runtime.notes_service.context_index.rebuild(
        VaultRepository(vault), runtime.notes_service.schema, Embedder()
    )
    scope = _scope(runtime, on_gb)
    assert scope["state"] == "ok" and scope["root"]["id"] == "gb"
    assert _scope(runtime, on_ga)["state"] == "ok"


def test_an_excluded_note_that_cannot_be_read_stays_excluded(world) -> None:
    """Focused review of c44f8d53 (4, 5): a note the person left out and that later cannot be
    read is not reported as unreadable (its branch is not followed either way); a note whose
    front matter cannot be parsed never fails the scope."""
    runtime = world["runtime"]
    agent_id = _activate(runtime, "gaia-q1", {"scope": {"root": "ga", "exclude": ["k1"]}})[
        "agent_id"
    ]
    (world["tmp_path"] / "vault" / "knowledge" / "k1.md").write_text("---\nid: [unclosed\n---\n")
    scope = _scope(runtime, agent_id)
    assert scope["state"] == "ok" and scope["unreadable"] == []
    _break_note(world, "ga2")
    (world["tmp_path"] / "vault" / "goals" / "ga2.md").write_text("---\n: : :\n---\nx\n")
    scope = _scope(runtime, agent_id)
    assert scope["state"] == "partial"
    assert [row["id"] for row in scope["unreadable"]] == ["ga2"]


def test_a_scope_traversal_reads_only_what_it_reaches(world, monkeypatch) -> None:
    """Performance and boundedness: following a scope never reads the whole vault (it read and
    validated every note, ~0.43 s per 1500 notes on the Raspberry: #190)."""
    runtime = world["runtime"]
    agent_id = _activate(runtime, "gaia-q1", {"scope": {"root": "gb"}})["agent_id"]
    read: list[str] = []
    repository = runtime.notes_service.repository
    original = repository.read_text
    monkeypatch.setattr(repository, "read_text", lambda path: read.append(path) or original(path))
    monkeypatch.setattr(repository, "list_markdown_paths",
                        lambda: pytest.fail("the scope listed the whole vault"))  # fmt: skip
    scope = _scope(runtime, agent_id)
    assert scope["state"] == "ok"
    assert {row["id"] for row in scope["notes"]} == {"ks", "kb"}
    assert set(read) <= {"goals/gb.md", "knowledge/ks.md", "knowledge/kb.md"}


def test_progress_without_a_graph_is_unchanged() -> None:
    """ProgressReader over a whole snapshot (the notes browser, Quirón's progress) keeps its
    semantics: an id with no note is not counted, no state is unknown."""

    class Note:
        def __init__(self, type_id, **properties):
            self.type, self.properties = type_id, properties

    notes = {"g": Note("goal", tasks=["t", "gone"]), "t": Note("task", status="completed")}
    reader = ProgressReader(PRODUCT_SCHEMA, notes)
    assert reader.value("g", "goal_progress")["state"] == "ok"
    assert reader.value("g", "goal_progress")["value"] == 100
    assert reader.scope("g")["state"] == "ok" and reader.scope("g")["unreadable"] == []
