"""Integration contract of the single-agent WRITE planner (ODYSSEY_WRITE_PLANNER=single_agent)."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any

import pytest

from odyssey_core.request_planning import PlannerClarification
from odyssey_core.write_pipeline import SequentialWritePlanner
from odyssey_runtime import composition
from odyssey_runtime.single_agent import planner as single_agent


def test_planner_selection_is_validated_before_any_runtime_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An unknown planner or the agent outside the sequential pipeline is a configuration error."""
    monkeypatch.delenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", raising=False)
    monkeypatch.setenv("ODYSSEY_WRITE_PIPELINE", "sequential")
    monkeypatch.setenv("ODYSSEY_WRITE_PLANNER", "other")
    with pytest.raises(ValueError, match="ODYSSEY_WRITE_PLANNER must be"):
        composition.build_runtime_from_environment()
    monkeypatch.setenv("ODYSSEY_WRITE_PIPELINE", "legacy")
    monkeypatch.setenv("ODYSSEY_WRITE_PLANNER", "single_agent")
    with pytest.raises(ValueError, match="requires the sequential pipeline"):
        composition.build_runtime_from_environment()


def test_agent_planner_is_a_sequential_planner_and_uses_its_own_prompt() -> None:
    """The agent keeps the queue-facing interface; its header ships with the product prompts."""
    from odyssey_runtime.single_agent import agent

    assert issubclass(single_agent.AgentWritePlanner, SequentialWritePlanner)
    assert agent.HEADER.name == "single-agent.txt" and agent.HEADER.is_file()
    assert "write_confirmations" in agent.SUBMIT_PLAN_PARAMETERS["required"]


class _Status(Enum):
    COMPLETED = "completed"
    PARTIAL = "partial"


@dataclass
class _Action:
    kind: str
    status: _Status
    unit_results: tuple[Any, ...] = ()


@dataclass
class _Unit:
    pending_references: tuple[str, ...] = ()


@dataclass
class _Result:
    status: _Status
    action_results: tuple[_Action, ...]
    limitations: tuple[str, ...] = ()
    message: str | None = None
    speaker_id: str | None = None
    calls: list[str] = field(default_factory=list)


def _planner(monkeypatch: pytest.MonkeyPatch, confirmation: str | None):
    planner = object.__new__(single_agent.AgentWritePlanner)
    planner._confirmation = confirmation
    monkeypatch.setattr(
        SequentialWritePlanner,
        "communicate_result",
        lambda self, question, result: "core_outcome_communication",
    )
    return planner


def test_confirmation_is_shown_only_for_a_fully_committed_unit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Core's result decides: the drafted sentence never covers a partial or limited effect."""
    planner = _planner(monkeypatch, "He registrado que tu padre se llama Esteban.")
    done = _Result(_Status.COMPLETED, (_Action("write", _Status.COMPLETED, (_Unit(),)),))
    shown = planner.communicate_result("Mi padre se llama Esteban.", done)
    assert shown.message == "He registrado que tu padre se llama Esteban."
    assert shown.speaker_id == "single_agent"

    pending = _Result(
        _Status.COMPLETED, (_Action("write", _Status.COMPLETED, (_Unit(("Nora",)),)),)
    )
    # A pending reference kept by the plan belongs to the committed unit; the agent's sentence
    # states it as still to be identified.
    assert planner.communicate_result("q", pending).speaker_id == "single_agent"
    partial = _Result(_Status.PARTIAL, (_Action("write", _Status.PARTIAL),))
    assert planner.communicate_result("q", partial) == "core_outcome_communication"
    limited = _Result(_Status.COMPLETED, (_Action("write", _Status.COMPLETED),), limitations=("x",))
    assert planner.communicate_result("q", limited) == "core_outcome_communication"
    mixed = _Result(
        _Status.COMPLETED,
        (_Action("write", _Status.COMPLETED), _Action("retrieve", _Status.COMPLETED)),
    )
    assert planner.communicate_result("q", mixed) == "core_outcome_communication"
    assert _planner(monkeypatch, None).communicate_result("q", done) == "core_outcome_communication"


def test_a_lost_live_session_is_rebuilt_from_the_durable_preparation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """After a restart the queued unit still runs from the plan stored in its preparation."""
    planner = object.__new__(single_agent.AgentWritePlanner)
    planner.prepared_execution = None
    monkeypatch.setattr(planner, "_begin_plan", lambda *args: None, raising=False)
    monkeypatch.setattr(planner, "_new_agent", lambda: object(), raising=False)
    monkeypatch.setattr(single_agent, "SESSIONS", single_agent.OrderedDict())
    plan = {
        "status": "clarify",
        "units": [],
        "clarification": "¿A cuál Celia te refieres?",
        "explanation": "Two candidates.",
        "references": [],
    }
    preparation = {
        "decision": {
            "units": [{"fact": None, "instructions": []}],
            "operations": [{"operation": "CLARIFY", "depends_on": []}],
        },
        "agent_session": "lost-session",
        "agent_status": "clarify",
        "agent_plan": plan,
    }
    result = planner.plan("Celia se ha cortado el pelo.", _preparation=preparation, _unit_index=0)
    assert isinstance(result, PlannerClarification)
    assert single_agent.SESSIONS["lost-session"]["plan"] == plan


def test_queued_preparation_runs_with_the_planner_that_prepared_it() -> None:
    """Switching ODYSSEY_WRITE_PLANNER never strands queued work in either direction."""
    agent_class = single_agent.AgentWritePlanner
    chain_prep = ({"decision": {"units": [], "operations": []}}, 0)
    agent_prep = ({"decision": {"units": [], "operations": []}, "agent_session": "s"}, 0)
    select = composition._planner_for_preparation
    assert select(agent_class, None) is agent_class
    assert select(SequentialWritePlanner, None) is SequentialWritePlanner
    assert select(agent_class, chain_prep) is SequentialWritePlanner
    assert select(SequentialWritePlanner, agent_prep) is agent_class
    assert select(agent_class, agent_prep) is agent_class


def test_support_units_reach_the_athena_guide(monkeypatch: pytest.MonkeyPatch) -> None:
    """Product help, bug reports and proposals keep the Orfeo SUPPORT route to Atenea.

    The agent may emit SUPPORT and Core receives the same GuideAction the specialist chain
    produced (fact or instructions of the unit), without Atlas or any write.
    """
    from odyssey_core.request_planning import GuideAction, RequestPlan
    from odyssey_runtime.single_agent import agent

    operations = agent.SUBMIT_PLAN_PARAMETERS["properties"]["units"]["items"]["properties"][
        "operation"
    ]["enum"]
    assert "SUPPORT" in operations

    planner = object.__new__(single_agent.AgentWritePlanner)
    planner.prepared_execution = None
    planner.review_feedback = None
    monkeypatch.setattr(planner, "_begin_plan", lambda *args: None, raising=False)
    monkeypatch.setattr(single_agent, "SESSIONS", single_agent.OrderedDict())
    plan = {
        "status": "completed",
        "units": [
            {
                "operation": "SUPPORT",
                "fact": None,
                "instructions": ["Report: the calendar does not open on my phone."],
                "depends_on": [],
            }
        ],
        "explanation": "Product problem report.",
        "references": [],
        "facts": [],
        "properties": [],
        "mutations": [],
    }
    single_agent.SESSIONS["s"] = {"plan": plan, "unit_plans": {}, "lowered": {}, "phases": []}
    preparation = {
        "message": "El calendario no se abre en mi móvil, ¿puedes reportarlo?",
        "decision": {
            "units": [{"fact": None, "instructions": plan["units"][0]["instructions"]}],
            "operations": [{"operation": "SUPPORT", "depends_on": []}],
        },
        "agent_session": "s",
        "agent_status": "completed",
        "agent_plan": plan,
    }
    result = planner.plan(preparation["message"], _preparation=preparation, _unit_index=0)
    assert isinstance(result, RequestPlan)
    assert result.actions == (GuideAction("Report: the calendar does not open on my phone."),)


def _reminder_row(**changes: Any) -> dict[str, Any]:
    row = {
        "unit": 0,
        "action": "create",
        "reminder_id": None,
        "text": "Revisar el informe",
        "at": None,
        "anchor_ref": "r1",
        "anchor_property": "deadline_at",
        "anchor_time": None,
        "offsets": ["-P1D"],
        "recurrence_json": None,
        "link_refs": ["r1"],
        "confirmation": "Te avisaré un día antes del plazo del informe.",
    }
    row.update(changes)
    return row


def test_reminder_units_lower_to_core_reminder_actions(monkeypatch: pytest.MonkeyPatch) -> None:
    """A REMINDER unit becomes operational reminder actions, never facts or notes."""
    from odyssey_core.request_planning import ReminderAction, RequestPlan
    from odyssey_runtime.single_agent import agent

    operations = agent.SUBMIT_PLAN_PARAMETERS["properties"]["units"]["items"]["properties"][
        "operation"
    ]["enum"]
    assert "REMINDER" in operations
    assert "read_reminders" in {tool["name"] for tool in agent.TOOLS}

    planner = object.__new__(single_agent.AgentWritePlanner)
    planner.adapters = type("A", (), {"authenticated_self_binding": lambda self: None})()
    plan = {
        "references": [
            {"ref": "r1", "resolution": "existing", "note_id": "t1"},
            {"ref": "r2", "resolution": "same_as", "same_as_ref": "r1", "note_id": None},
        ],
        "reminders": [
            _reminder_row(link_refs=["r2"]),
            _reminder_row(
                anchor_ref=None,
                at="2026-12-26T09:00:00+01:00",
                offsets=["PT0S"],
                recurrence_json='{"frequency": "monthly", "weekdays": ["fr"], "ordinal": -1}',
                link_refs=[],
            ),
            _reminder_row(
                unit=0,
                action="update",
                reminder_id="rem-1",
                text=None,
                anchor_ref=None,
                offsets=["-PT1H"],
                link_refs=[],
                confirmation="",
            ),
            _reminder_row(unit=1),
        ],
    }
    lowered = planner._reminder_plan(plan, 0)
    assert isinstance(lowered, RequestPlan)
    by_anchor, absolute, update = lowered.actions
    assert by_anchor == ReminderAction(
        "create",
        {
            "text": "Revisar el informe",
            "anchor": {"kind": "note", "note_id": "t1", "property": "deadline_at", "time": None},
            "offsets": ["-P1D"],
            "recurrence": None,
            "links": ["t1"],
        },
        confirmation="Te avisaré un día antes del plazo del informe.",
    )
    assert absolute.reminder["recurrence"] == {
        "frequency": "monthly",
        "weekdays": ["fr"],
        "ordinal": -1,
    }
    assert absolute.reminder["anchor"] == {"kind": "absolute", "at": "2026-12-26T09:00:00+01:00"}
    # An ambiguous reference the reminder is about stays pending with its candidates.
    pending = planner._reminder_plan(
        {
            "references": [
                {"ref": "r1", "resolution": "ambiguous", "mention": "Bea", "candidate_ids": ["b1"]}
            ],
            "reminders": [
                _reminder_row(anchor_ref=None, at="2026-12-26T09:00:00+01:00", link_refs=["r1"])
            ],
        },
        0,
    )
    assert pending.actions[0].reminder["links"] == []
    assert pending.actions[0].reminder["pending_links"] == [
        {"mention": "Bea", "candidate_ids": ["b1"]}
    ]
    # An update carries only what changes; an unchanged series and links are kept.
    assert update == ReminderAction("update", {"offsets": ["-PT1H"]}, reminder_id="rem-1")
    assert isinstance(
        planner._reminder_plan({"references": [], "reminders": []}, 0), PlannerClarification
    )


def test_reminder_text_never_stores_planner_markers() -> None:
    """REG-REM-MARKER-TEXT (live 26/12/2026): «Llamar a {r1|Bea}, la fontanera» was stored as is.

    The agent may use the fact marker syntax in a reminder's text; Core keeps the visible words
    only. The reference itself still follows link_refs (here pending with its candidate).
    """
    from odyssey_core.write_proposals import visible_marker_text

    planner = object.__new__(single_agent.AgentWritePlanner)
    planner.adapters = type("A", (), {"authenticated_self_binding": lambda self: None})()
    lowered = planner._reminder_plan(
        {
            "references": [
                {"ref": "r1", "resolution": "ambiguous", "mention": "Bea", "candidate_ids": ["b1"]}
            ],
            "reminders": [
                _reminder_row(
                    anchor_ref=None,
                    at="2026-11-15T09:00:00+01:00",
                    text="Llamar a {r1|Bea}, la fontanera que vino ayer; avisar a {r1}",
                    link_refs=["r1"],
                )
            ],
        },
        0,
    )
    reminder = lowered.actions[0].reminder
    assert reminder["text"] == "Llamar a Bea, la fontanera que vino ayer; avisar a Bea"
    assert reminder["pending_links"] == [{"mention": "Bea", "candidate_ids": ["b1"]}]
    assert visible_marker_text("Sin marcadores {y llaves}", {}) == "Sin marcadores {y llaves}"
    assert visible_marker_text("{r9} desconocido", {}) == "{r9} desconocido"


def test_reminder_confirmation_is_shown_only_after_core_applies_it(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    planner = _planner(monkeypatch, None)

    @dataclass
    class _Reminder:
        kind: str
        status: _Status
        apolo: dict[str, Any] | None = None

    done = _Result(
        _Status.COMPLETED,
        (_Reminder("reminder", _Status.COMPLETED, {"answer": "Te lo recordaré mañana."}),),
    )
    shown = planner.communicate_result("q", done)
    assert shown.message == "Te lo recordaré mañana."
    failed = _Result(_Status.PARTIAL, (_Reminder("reminder", _Status.PARTIAL),))
    assert planner.communicate_result("q", failed) == "core_outcome_communication"


def test_reminder_rows_get_technical_checks_only() -> None:
    """Shapes, ISO values, references and anchor property types; never the meaning."""
    from odyssey_runtime.single_agent.agent import SingleAgent

    checker = object.__new__(SingleAgent)
    checker.schema = {
        "types": [
            {
                "id": "task",
                "properties": [
                    {
                        "id": "deadline_at",
                        "value_type": "string",
                        "constraints": {"format": "date-time"},
                    },
                    {"id": "status", "value_type": "string"},
                ],
            },
            {"id": "event", "properties": [{"id": "start_date", "value_type": "date"}]},
        ]
    }
    checker.reminders = lambda: [{"id": "rem-1"}]
    refs = {
        "r1": {"resolution": "existing"},
        "r2": {"resolution": "existing"},
        "n1": {"resolution": "new"},
        "a1": {"resolution": "ambiguous", "candidate_ids": ["r1"]},
    }
    types = {"r1": "task", "r2": "event", "n1": "task"}
    units = {"units": [{"operation": "REMINDER"}, {"operation": "WRITE"}]}

    def errors(*rows: dict[str, Any]) -> list[str]:
        return checker._reminder_errors({**units, "reminders": list(rows)}, refs, types)

    assert errors(_reminder_row()) == []
    assert errors(_reminder_row(anchor_ref=None, at="2026-12-26T09:00:00+01:00")) == []
    assert errors(_reminder_row(link_refs=["a1"])) == []
    assert (
        errors(_reminder_row(anchor_ref="r2", anchor_property="start_date", anchor_time="09:00"))
        == []
    )
    assert (
        errors(
            _reminder_row(
                action="cancel", reminder_id="rem-1", text=None, anchor_ref=None, offsets=[]
            )
        )
        == []
    )
    rejected = errors(
        _reminder_row(unit=1),
        _reminder_row(anchor_ref=None, at="2026-12-26T09:00"),
        _reminder_row(anchor_property="status"),
        _reminder_row(anchor_ref="r2", anchor_property="start_date"),
        _reminder_row(anchor_ref="n1", link_refs=["n1"]),
        _reminder_row(offsets=["15 minutes"]),
        _reminder_row(
            anchor_ref=None,
            at="2026-12-26T09:00:00+01:00",
            recurrence_json='{"frequency": "hourly"}',
        ),
        _reminder_row(action="update", reminder_id="rem-9"),
        _reminder_row(at="2026-12-26T09:00:00+01:00"),
        _reminder_row(offsets=[]),
    )
    for index in range(10):
        assert any(error.startswith(f"reminders[{index}]") for error in rejected), index


@pytest.mark.parametrize(
    ("agent", "expected"),
    [("hefesto", "hefesto"), ("guide", None), (None, None), ("personal_agent", "personal_agent")],
)
def test_a_support_unit_carries_the_agent_the_plan_named(
    monkeypatch: pytest.MonkeyPatch, agent: str | None, expected: str | None
) -> None:
    """Direct agent selection (21/12/2026): ``units[].agent`` reaches Core's GuideAction.

    ``hefesto`` goes with the unit (Core then skips Atenea); ``guide`` and null keep Atenea.
    """
    from odyssey_core.request_planning import GuideAction, RequestPlan
    from odyssey_runtime.single_agent import agent as agent_module

    unit_schema = agent_module.SUBMIT_PLAN_PARAMETERS["properties"]["units"]["items"]
    assert "agent" in unit_schema["required"]
    assert unit_schema["properties"]["agent"]["enum"] == [
        "guide",
        "hefesto",
        "personal_agent",
        None,
    ]
    planner = object.__new__(single_agent.AgentWritePlanner)
    planner.prepared_execution = None
    planner.review_feedback = None
    monkeypatch.setattr(planner, "_begin_plan", lambda *args: None, raising=False)
    monkeypatch.setattr(single_agent, "SESSIONS", single_agent.OrderedDict())
    unit = {
        "operation": "SUPPORT",
        "fact": None,
        "instructions": ["Add a companions property to events."],
        "depends_on": [],
        "agent": agent,
    }
    plan = {
        "status": "completed",
        "units": [unit],
        "explanation": "NoteSchema design.",
        "references": [],
        "facts": [],
        "properties": [],
        "mutations": [],
    }
    single_agent.SESSIONS["s"] = {"plan": plan, "unit_plans": {}, "lowered": {}, "phases": []}
    preparation = {
        "message": "Quiero que los eventos tengan acompañantes",
        "decision": {
            "units": [{"fact": None, "instructions": unit["instructions"]}],
            "operations": [{"operation": "SUPPORT", "depends_on": []}],
        },
        "agent_session": "s",
        "agent_status": "completed",
        "agent_plan": plan,
    }
    result = planner.plan(preparation["message"], _preparation=preparation, _unit_index=0)
    assert isinstance(result, RequestPlan)
    assert result.actions == (GuideAction("Add a companions property to events.", agent=expected),)


@pytest.mark.parametrize(
    ("answer", "status", "expected"),
    [
        ("Ainhoa trabaja para Acme.", "resolved", "resolved"),
        ("No hay ninguna.", "empty", "empty"),
        ("¿Paula Sáez o Paula Grau?", "entity_ambiguous", "entity_ambiguous"),
        ("No consta.", "unknown", "unknown"),
        ("Falta una parte.", "incomplete", "incomplete"),
        (None, None, "incomplete"),
    ],
)
def test_read_lowering_keeps_the_stated_status_and_never_implies_resolved(
    answer: str | None, status: str | None, expected: str
) -> None:
    """REG-READ-R15 (23/12/2026): a READ submitted without answer or status was lowered as
    ``resolved`` and shown as an empty reply. Stated statuses pass through unchanged; a missing
    one is ``incomplete``, and the diagnostic explanation is kept apart from the answer."""
    from types import SimpleNamespace

    from odyssey_core.request_planning import RequestPlan, RetrieveAction

    planner = object.__new__(single_agent.AgentWritePlanner)
    planner.adapters = SimpleNamespace(atlas_read_selected=lambda question, selection: {})
    plan = {
        "answer": answer,
        "answer_status": status,
        "answer_member_ids": [],
        "explanation": "Diagnóstico de la búsqueda.",
    }
    unit = {"fact": None, "instructions": ["¿Cómo se llaman los padres de Paula?"]}
    result = planner._lower_unit(plan, 0, "READ", unit, {"message": "¿Padres de Paula?"})
    assert isinstance(result, RequestPlan)
    action = result.actions[0]
    assert isinstance(action, RetrieveAction)
    assert action.apolo["status"] == expected
    assert action.apolo["answer"] == answer
    assert action.apolo["explanation"] == "Diagnóstico de la búsqueda."
