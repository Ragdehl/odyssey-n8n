from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from threading import Barrier, current_thread
from typing import Any

import pytest

import odyssey_core.write_pipeline as write_pipeline
from odyssey_core.application import (
    ActionResult,
    ActionStatus,
    ApplicationResult,
    ApplicationStatus,
    OperationalEvidence,
    OperationalStage,
    UnitResult,
    UnitStatus,
    execute_request,
)
from odyssey_core.context import ContextIndex, ContextItem, ContextPackage
from odyssey_core.materialization import WriterRequest
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.notes import Note, parse_note, serialize_note
from odyssey_core.observability import OperationalOutcome, ProviderCallEvidence
from odyssey_core.request_planning import PlannerClarification, RequestPlan
from odyssey_core.storage import VaultRepository
from odyssey_core.temporal import calendar_day_path
from odyssey_core.write_pipeline import SequentialWritePlanner


@dataclass
class Stages:
    calls: list[str] = field(default_factory=list)
    unresolved: bool = False
    fact_clarification: str | None = None
    fail_vesta: bool = False
    atlas_ambiguous: bool = False
    gaia_clarify: bool = False
    calendar_fact: bool = False
    proposition: str = "Ada knows Noa."
    fact_text: str = "Ada knows {r1|Noa}."

    def luna(self, message: str, conversation_context=(), reference_time=None):
        self.calls.append("luna")
        return {
            "intent": "WRITE",
            "proposition": self.proposition,
            "occurred_at": "2026-11-28" if self.calendar_fact else None,
            "references": [
                {"mention": "Ada", "description": "existing person", "self_claim": None},
                {"mention": "Noa", "description": "new person", "self_claim": None},
            ],
        }

    def atlas(self, luna, message):
        self.calls.append("atlas")
        unresolved_state = "ambiguous" if self.atlas_ambiguous else "unresolved"
        return [
            {
                "ref": "r0",
                "state": "existing",
                "type": "person",
                "mention": "Ada",
                "name": "Ada",
                "stable_id": "ada-id",
            },
            {
                "ref": "r1",
                "state": unresolved_state,
                "type": "person",
                "mention": "Noa",
                "name": "Noa",
                **({"candidate_ids": ["noa-1", "noa-2"]} if self.atlas_ambiguous else {}),
            },
        ]

    def gaia(self, luna, bindings, message):
        self.calls.append("gaia")
        state = "clarify" if self.gaia_clarify else "new"
        return [dict(bindings[0]), {**bindings[1], "state": state}]

    def nova_facts(self, luna, bindings, unbound_mentions, message):
        self.calls.append("nova")
        return {
            "fact": {
                "destination": "calendar" if self.calendar_fact else "r0",
                "text": self.fact_text,
            },
            "clarification": self.fact_clarification,
        }

    def vesta_properties(self, luna, bindings, unbound_mentions, facts, message):
        self.calls.append("vesta")
        if self.fail_vesta:
            raise RuntimeError("synthetic properties stage failure")
        return {
            "properties": [
                {"target_ref": "r1", "field": "profesion", "op": "set", "value": "diseñadora"}
            ]
        }


def test_write_pipeline_calls_approved_stages_sequentially_and_allows_empty_note() -> None:
    stages = Stages(unresolved=True)
    planner = SequentialWritePlanner(
        stages,
        schema={
            "types": [{"id": "person", "properties": [{"id": "profesion", "value_type": "string"}]}]
        },
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )
    result = planner.plan("Create a person note")
    assert stages.calls == ["luna", "atlas", "gaia", "nova", "vesta"]
    assert result.actions[0].authorized_new_targets == ((1, "Noa", "person"),)
    assert [span.name for span in planner.last_spans] == [
        "luna",
        "atlas",
        "gaia",
        "nova_facts",
        "vesta_properties",
    ]


def test_vesta_clarification_is_reported_without_discarding_the_factual_write() -> None:
    stages = Stages(unresolved=False)
    stages.vesta_properties = lambda *args: {
        "clarification": "Optional property is uncertain.",
        "explanation": "Property only.",
    }
    planner = SequentialWritePlanner(
        stages,
        schema={"types": [{"id": "person", "properties": []}]},
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )

    result = planner.plan("Ada knows Noa.")

    assert isinstance(result, RequestPlan)
    assert result.actions[0].units[0].facts == ("Ada knows {{ref:0}}.",)
    assert result.limitations == ("optional_property_not_applied",)


def test_global_stage_callers_route_operation_and_destination_outside_hermes_and_nova() -> None:
    stages = Stages(unresolved=False)
    stages.luna = lambda *args, **kwargs: {
        "proposition": "Ada joined the studio.",
        "references": [{"mention": "Ada", "description": "person", "self_claim": None}],
    }
    stages.atlas = lambda *args, **kwargs: [
        {
            "ref": "r0",
            "state": "existing",
            "type": "person",
            "mention": "Ada",
            "name": "Ada",
            "stable_id": "ada-id",
        }
    ]
    calls = []
    stages.atom = lambda message, context: (
        calls.append("atom")
        or {
            "units": [{"fact": "Ada joined the studio.", "instructions": []}],
            "explanation": "One factual unit.",
        }
    )
    stages.orfeo = lambda message, atom: (
        calls.append("orfeo")
        or {
            "operation": "WRITE",
            "unit_index": 0,
            "explanation": "Record the fact.",
        }
    )
    stages.polaris = lambda unit, hermes, bindings, temporal: (
        calls.append("polaris")
        or {
            "destination": "r0",
            "calendar_date": None,
            "explanation": "First entity.",
        }
    )
    stages.vesta_prepared = lambda *args: (
        calls.append("vesta")
        or {
            "search_criteria": [],
            "properties": [],
            "explanation": "No property change.",
        }
    )

    def nova_prepared(*args):
        assert args[3] == {
            "destination": "r0",
            "calendar_date": None,
            "explanation": "First entity.",
        }
        calls.append("nova")
        return {
            "fact": {"text": "Ada joined the studio."},
            "clarification": None,
            "explanation": "Faithful fact.",
        }

    stages.nova_facts_prepared = nova_prepared

    def atlas_prepared(*args):
        assert args[4] == "Ada joined the studio."
        calls.append("atlas")
        return stages.atlas(*args[:2])

    stages.atlas_prepared = atlas_prepared
    stages.nova_facts_resolved = lambda *args: (
        calls.append("nova")
        or {
            "fact": {"text": "Ada joined the studio."},
            "clarification": None,
        }
    )
    stages.vesta_properties = lambda *args: {"properties": []}
    planner = SequentialWritePlanner(
        stages,
        schema={"types": [{"id": "person", "properties": []}]},
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )

    result = planner.plan("Ada joined the studio.")

    assert calls[:2] == ["atom", "orfeo"]
    assert set(calls[2:5]) == {"polaris", "vesta", "nova"}
    assert calls.index("polaris") < calls.index("nova")
    assert calls[-1] == "atlas"
    assert result.actions[0].units[0].facts == ("Ada joined the studio.",)


def test_orfeo_routes_every_unit_with_individual_context_and_mixed_read_write() -> None:
    stages = Stages(unresolved=False)
    observed = {"hermes": [], "polaris": [], "nova": []}
    stages.atom = lambda message, context: {
        "units": [
            {"fact": "Ada joined the studio.", "instructions": ["Keep the date qualifier."]},
            {"fact": "Find Ada's role.", "instructions": ["Include backlinks."]},
        ],
        "explanation": "Two requested operations.",
    }
    stages.orfeo = lambda message, atom: {
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            },
            {
                "operation": "READ",
                "unit_index": 1,
                "depends_on": [0],
                "requires_prior_result": False,
            },
        ],
        "explanation": "Write first, then retrieve the requested context.",
    }
    original_luna = stages.luna
    stages.luna = lambda message, *args, **kwargs: (
        observed["hermes"].append(message) or original_luna(message, *args, **kwargs)
    )
    stages.polaris = lambda unit, *args: (
        observed["polaris"].append(unit["fact"])
        or {"destination": "r0", "calendar_date": None, "explanation": "Resolved destination."}
    )
    stages.nova_facts_resolved = lambda *args: (
        observed["nova"].append(args[4]["fact"])
        or {
            "fact": {"text": args[4]["fact"]},
            "clarification": None,
        }
    )
    stages.atlas = lambda luna, message: [
        {
            "ref": "r0",
            "state": "existing",
            "type": "person",
            "mention": "Ada",
            "name": "Ada",
            "stable_id": "ada-id",
        }
    ]
    stages.vesta_properties = lambda *args: {"properties": []}
    planner = SequentialWritePlanner(
        stages,
        schema={"types": [{"id": "person", "properties": []}]},
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )

    result = planner.plan("Ada joined the studio. Also find Ada's role.")

    assert [action.kind for action in result.actions] == ["write", "retrieve"]
    assert observed["hermes"] == [
        "Ada joined the studio.\nKeep the date qualifier.",
        "Find Ada's role.\nInclude backlinks.",
    ]
    assert observed["polaris"] == ["Ada joined the studio."]
    assert observed["nova"] == ["Ada joined the studio."]


def test_orfeo_preserves_dependency_that_requires_prior_physical_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    stages = Stages()
    stages.atom = lambda message, context: {
        "units": [
            {"fact": "Record Ada's project.", "instructions": []},
            {"fact": "Record the project's start date.", "instructions": []},
        ],
        "explanation": "Two dependent facts.",
    }
    stages.orfeo = lambda message, atom: {
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            },
            {
                "operation": "WRITE",
                "unit_index": 1,
                "depends_on": [0],
                "requires_prior_result": True,
            },
        ],
        "explanation": "The second destination depends on the first write result.",
    }
    planner = SequentialWritePlanner(
        stages,
        schema={"types": []},
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )

    result = planner.plan("Create Ada's project, then record its start date.")

    assert result == PlannerClarification("ORFEO_DEPENDENCY_REQUIRES_EXECUTION")
    assert stages.calls == []
    assert (
        planner.last_diagnostic_trace["stages"][-1]["evidence"]["reason"]
        == "PRIOR_PHYSICAL_RESULT_UNAVAILABLE"
    )


def test_hermes_projection_keeps_orfeo_fact_instructions_read_question_and_context_separate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    stages = Stages()
    stages.context_index = object()
    original = "¿Busca el informe y guarda que Ada coordina Beta?"
    context = [{"role": "user", "content": "Ada trabaja en Beta."}]
    units = [
        {"fact": None, "instructions": ["¿Qué informe está asociado a Beta?"]},
        {"fact": "Ada coordina Beta.", "instructions": ["Registra también el equipo."]},
    ]
    stages.orfeo_unified = lambda *_: {
        "units": units,
        "operations": [
            {
                "operation": "READ",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            },
            {
                "operation": "WRITE",
                "unit_index": 1,
                "depends_on": [],
                "requires_prior_result": False,
            },
        ],
        "explanation": "Separate retrieval and assertion.",
    }
    provider_inputs = []

    def hermes(message, conversation_context, reference_time):
        provider_inputs.append((message, conversation_context))
        return {
            "proposition": "Hermes rewrote this.",
            "references": [],
            "explanation": "Raw Hermes.",
        }

    stages.luna = hermes
    planner = SequentialWritePlanner(
        stages, schema={"types": []}, reference_time={}, kronos_write_opt_in=False
    )
    prepared = planner.prepare_request(original, context)

    read = prepared["interpretations"]["0"]["hermes"]
    write = prepared["interpretations"]["1"]["hermes"]
    assert read["proposition"] == "¿Qué informe está asociado a Beta?"
    assert write["proposition"] == "Ada coordina Beta."
    assert prepared["decision"]["units"] == units
    assert prepared["decision"]["units"][1]["instructions"] == ["Registra también el equipo."]
    assert prepared["message"] == original
    assert prepared["conversation_context"] == context
    assert prepared["interpretations"]["1"]["hermes_projection"] == "orfeo-unit-v1"
    assert json.loads(provider_inputs[1][0]) == {
        "fact": "Ada coordina Beta.",
        "instructions": ["Registra también el equipo."],
    }
    assert provider_inputs[0][0] == "¿Qué informe está asociado a Beta?"
    assert provider_inputs[0][1] == context
    projections = [
        row
        for row in planner.last_diagnostic_trace["stages"]
        if row["stage"] == "hermes.projection"
    ]
    assert len(projections) == 2
    assert projections[1]["evidence"]["provider_output"]["proposition"] == "Hermes rewrote this."
    assert projections[1]["evidence"]["projected_output"]["proposition"] == "Ada coordina Beta."


def test_legacy_preparation_resume_reprojects_read_from_orfeo_and_preserves_dependency_context() -> (
    None
):
    stages = Stages()
    stages.context_index = object()
    context = [{"role": "user", "content": "The first operation created Beta."}]
    original = "Create Beta, then retrieve its status."
    question = "Retrieve the status of the project created above."
    unit0 = {"fact": "Create project Beta.", "instructions": []}
    unit1 = {"fact": None, "instructions": [question]}
    preparation = {
        "message": original,
        "conversation_context": context,
        "reference_time": {},
        "decision": {
            "units": [unit0, unit1],
            "operations": [
                {
                    "operation": "WRITE",
                    "unit_index": 0,
                    "depends_on": [],
                    "requires_prior_result": False,
                },
                {
                    "operation": "READ",
                    "unit_index": 1,
                    "depends_on": [0],
                    "requires_prior_result": True,
                },
            ],
        },
        # A previous durable receipt stored Hermes's old rewritten proposition.
        "interpretations": {
            "0": {
                "hermes": {
                    "proposition": "Legacy rewrite",
                    "references": [],
                    "explanation": "Legacy.",
                },
                "temporal": None,
            }
        },
    }
    calls = []

    def hermes(message, conversation_context, reference_time):
        calls.append((message, conversation_context))
        return {"references": [], "explanation": "Raw Hermes without proposition."}

    stages.luna = hermes
    stages.orfeo_unified = lambda *_: {
        "units": [unit0, unit1],
        "operations": [],
        "explanation": "Already prepared.",
    }
    prior = {"0": {"affected_stable_note_ids": ["project-beta"], "product_outcome": "COMPLETED"}}
    observed = {}

    def atlas(question_value, request_preparation):
        observed.update({"question": question_value, "preparation": request_preparation})
        return {
            "status": "resolved",
            "member_ids": ["project-beta"],
            "candidate_ids": [],
            "answer": "Active",
            "explanation": "Read-only result.",
        }

    stages.atlas_recovery = atlas
    stages.atlas_read_selected = lambda question_value, result: ContextPackage(question_value, ())
    planner = SequentialWritePlanner(
        stages, schema={"types": []}, reference_time={}, kronos_write_opt_in=False
    )
    planner.prepared_execution = (preparation, 1, prior)
    result = planner.plan_prepared_unit(preparation, 1)

    assert isinstance(result, RequestPlan)
    assert observed["question"] == question
    assert observed["preparation"]["luna"]["proposition"] == question
    assert observed["preparation"]["prior_results"] == prior
    assert observed["preparation"]["original_user_message"] == original
    assert observed["preparation"]["operation"] == "READ"
    assert preparation["message"] == original and preparation["conversation_context"] == context
    assert calls == [(question, context)]
    assert preparation["decision"]["units"][1] == unit1


def test_prepared_dependency_result_reaches_only_dependent_circe_unit() -> None:
    stages = Stages()
    stages.context_index = object()
    stages.orfeo_unified = lambda *_: {
        "units": [
            {"fact": "Create a project.", "instructions": []},
            {"fact": "Ada started the created project.", "instructions": []},
        ],
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            },
            {
                "operation": "WRITE",
                "unit_index": 1,
                "depends_on": [0],
                "requires_prior_result": True,
            },
        ],
        "explanation": "The second unit consumes the first physical result.",
    }

    def luna(*_):
        stages.calls.append("luna")
        return {"proposition": "Ada started the created project.", "references": []}

    stages.luna = luna
    stages.atlas_recovery = lambda *_: {
        "status": "resolved",
        "reference_results": [],
        "explanation": "Synthetic Atlas result.",
    }
    expected = {"0": {"affected_stable_note_ids": ["project-1"], "product_outcome": "COMPLETED"}}

    def circe(**kwargs):
        assert kwargs["prior_results"] == expected
        assert kwargs["message"] == "Ada started the created project."
        assert kwargs["unit"] == {"fact": "Ada started the created project.", "instructions": []}
        return {"status": "unsupported", "explanation": "Stop after checking the dependency input."}

    stages.circe_after_atlas = circe
    observed_outcome = {}
    stages.apolo = lambda _question, _knowledge, _bindings, _criteria, _temporal, outcome: (
        observed_outcome.update(outcome)
        or {
            "answer": "Se guardó el proyecto y también el dato de Iris.",
            "note_ids": [],
            "explanation": "Efectos confirmados por unidades completadas.",
        }
    )
    planner = SequentialWritePlanner(stages, schema={"types": []}, reference_time={})
    preparation = planner.prepare_request("Create a project, then link it to Ada.")
    planner.prepared_execution = (
        preparation,
        1,
        expected,
        (
            {
                "unit_id": "independent-0",
                "status": "completed",
                "product_outcome": "ANSWER",
                "reason": None,
                "affected_note_ids": ["iris-note"],
                "message": None,
            },
        ),
    )

    result = planner.plan_prepared_unit(preparation, 1)

    assert result == PlannerClarification(
        "UNREPRESENTABLE_REQUEST",
        "Se guardó el proyecto y también el dato de Iris.",
        speaker_id="apolo",
    )
    assert observed_outcome["confirmed_effects"] == [
        {
            "unit_id": "0",
            "status": None,
            "product_outcome": "COMPLETED",
            "reason": None,
            "affected_note_ids": ["project-1"],
            "message": None,
        },
        {
            "unit_id": "independent-0",
            "status": "completed",
            "product_outcome": "ANSWER",
            "reason": None,
            "affected_note_ids": ["iris-note"],
            "message": None,
        },
    ]
    assert stages.calls.count("luna") == 2


def test_dependent_read_passes_actual_result_to_atlas_recovery() -> None:
    from odyssey_core.context import ContextPackage

    stages = Stages()
    stages.context_index = object()
    stages.orfeo_unified = lambda *_: {
        "units": [
            {"fact": "Create a project.", "instructions": []},
            {"fact": None, "instructions": ["Read the project created above."]},
        ],
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            },
            {
                "operation": "READ",
                "unit_index": 1,
                "depends_on": [0],
                "requires_prior_result": True,
                "visualization_question": "Chart the result for this read.",
            },
        ],
        "explanation": "The read depends on the completed creation.",
    }
    prior = {"0": {"affected_stable_note_ids": ["project-1"], "product_outcome": "COMPLETED"}}
    package = ContextPackage("Read the project created above.", ())

    def recovery(question, preparation):
        assert preparation["prior_results"] == prior
        assert preparation["visualization_question"] == "Chart the result for this read."
        return {
            "status": "resolved",
            "member_ids": ["project-1"],
            "candidate_ids": [],
            "answer": "The project is active.",
            "explanation": "Read from current index.",
        }

    stages.atlas_recovery = recovery
    stages.atlas_read_selected = lambda question, result: package
    planner = SequentialWritePlanner(stages, schema={"types": []}, reference_time={})
    preparation = planner.prepare_request("Create a project and read it.")
    planner.prepared_execution = (preparation, 1, prior)

    result = planner.plan_prepared_unit(preparation, 1)

    assert isinstance(result, RequestPlan)
    assert result.actions[0].atlas_context is package


def test_luna_and_kronos_are_called_concurrently_and_read_stops_before_write_stages() -> None:
    barrier = Barrier(2)
    observed_threads = []

    class ConcurrentReadStages(Stages):
        def luna(self, message, conversation_context=(), reference_time=None):
            observed_threads.append(current_thread().name)
            barrier.wait(timeout=2)
            return {
                "intent": "READ",
                "proposition": "Find facts about Ada",
                "references": [{"mention": "Ada", "description": "person", "self_claim": None}],
            }

        def kronos(self, message, conversation_context=(), reference_time=None):
            observed_threads.append(current_thread().name)
            barrier.wait(timeout=2)
            return {"expressions": [], "explanation": "No temporal expression."}

        def atenea(self, luna, message):
            self.calls.append("atenea")
            return {"classifications": []}

        def atlas(self, luna, message, atenea):
            self.calls.append("atlas")
            return [{"state": "existing", "name": "Ada", "mention": "Ada"}]

    stages = ConcurrentReadStages()
    planner = SequentialWritePlanner(
        stages,
        schema={"types": []},
        reference_time={"date": "2026-11-30", "time": "12:00:00", "timezone": "Europe/Paris"},
    )
    result = planner.plan("Find what I know about Ada")

    assert isinstance(result, RequestPlan)
    assert result.presentation_intent == "note_set"
    assert result.actions[0].plan.query.startswith("Find facts about Ada")
    assert observed_threads[0] != observed_threads[1]
    assert stages.calls == ["atenea", "atlas"]
    assert {span.name for span in planner.last_spans} == {"luna", "kronos", "atenea", "atlas"}


def test_read_plan_does_not_invoke_any_writer_stage() -> None:
    stages = Stages()
    original_luna = stages.luna
    stages.luna = lambda *args, **kwargs: {
        **original_luna(*args, **kwargs),
        "intent": "READ",
        "proposition": "Find facts about Ada",
    }
    planner = SequentialWritePlanner(
        stages,
        schema={"types": []},
        reference_time={"date": "2026-11-30", "time": "12:00:00", "timezone": "Europe/Paris"},
    )
    result = planner.plan("What do I know about Ada?")

    assert isinstance(result, RequestPlan)
    assert result.actions[0].kind == "retrieve"
    assert result.presentation_intent == "note_set"
    assert stages.calls == ["luna", "atlas"]


def test_write_pipeline_stops_before_properties_on_fact_clarification() -> None:
    stages = Stages(fact_clarification="unclear")
    communicated = []
    stages.apolo = lambda question, knowledge, bindings, criteria, temporal, cycle: (
        communicated.append(dict(cycle))
        or {
            "answer": "No pude continuar con el hecho solicitado.",
            "note_ids": [],
            "explanation": "La etapa pidió aclaración.",
        }
    )
    planner = SequentialWritePlanner(
        stages,
        schema={
            "types": [{"id": "person", "properties": [{"id": "profesion", "value_type": "string"}]}]
        },
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )
    result = planner.plan("Request")
    assert isinstance(result, PlannerClarification)
    assert result.message == "No pude continuar con el hecho solicitado."
    assert len(communicated) == 1
    assert communicated[0]["status"] == "needs_attention"
    assert communicated[0]["reason"] == result.code
    assert communicated[0]["candidates"] == []
    assert communicated[0]["confirmed_effects"] == []


def test_write_pipeline_keeps_safe_message_when_apolo_is_unavailable() -> None:
    stages = Stages(fact_clarification="unclear")

    def unavailable(*_args):
        raise ConnectionError("provider unavailable")

    stages.apolo = unavailable
    result = SequentialWritePlanner(
        stages,
        schema={"types": [{"id": "person", "properties": []}]},
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    ).plan("Request")

    assert isinstance(result, PlannerClarification)
    assert result.message is None
    assert result.speaker_id is None


def test_orfeo_clarification_reason_is_preserved_for_apolo() -> None:
    stages = Stages()
    stages.context_index = object()
    observed = {}
    stages.orfeo_unified = lambda *_args, **_kwargs: {
        "units": [{"fact": None, "instructions": ["Add the sales plan."]}],
        "operations": [
            {
                "operation": "CLARIFY",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            }
        ],
        "explanation": "Falta el contenido del plan de ventas.",
    }

    def apolo(question, knowledge, bindings, criteria, temporal, cycle_outcome):
        observed.update(cycle_outcome)
        return {
            "answer": "¿Qué contenido del plan de ventas quieres registrar?",
            "note_ids": [],
            "explanation": "La petición no incluye ese contenido.",
        }

    stages.apolo = apolo
    result = SequentialWritePlanner(
        stages,
        schema={"types": [{"id": "project", "properties": []}]},
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    ).plan("Actualiza Atlas con el nuevo plan de ventas.")

    assert isinstance(result, PlannerClarification)
    assert result.code == "ORFEO_CLARIFY"
    assert result.message == "¿Qué contenido del plan de ventas quieres registrar?"
    assert result.speaker_id == "apolo"
    assert observed["reason"] == "ORFEO_CLARIFY"
    assert observed["message"] == "Falta el contenido del plan de ventas."
    assert observed["candidates"] == []


def test_apolo_communicates_partial_execution_with_only_confirmed_effects() -> None:
    stages = Stages()
    observed = {}

    def apolo(question, knowledge, bindings, criteria, temporal, cycle_outcome):
        observed.update(cycle_outcome)
        return {
            "answer": "Se guardó una parte; queda otra operación pendiente.",
            "note_ids": [],
            "explanation": "Efectos y pendiente provienen del resultado Core.",
        }

    stages.apolo = apolo
    planner = SequentialWritePlanner(
        stages,
        schema={"types": [{"id": "person", "properties": []}]},
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )
    result = ApplicationResult(
        "partial-request",
        ApplicationStatus.PARTIAL,
        (
            ActionResult(
                0,
                "write",
                ActionStatus.DEFERRED,
                unit_results=(UnitResult(0, UnitStatus.DEFERRED, reason="identity_ambiguous"),),
            ),
        ),
        ("iris-note",),
        planning_error="DEPENDENT_UNIT_PENDING",
    )

    communicated = planner.communicate_result("Iris hizo una tarea y falta aclarar otra.", result)

    assert communicated.message == "Se guardó una parte; queda otra operación pendiente."
    assert observed["confirmed_effects"] == [{"note_id": "iris-note"}]
    assert observed["pending_operations"] == [
        {"unit_index": 0, "status": "deferred", "reason": "identity_ambiguous"}
    ]


def test_apolo_does_not_run_again_after_provider_failure_or_success() -> None:
    stages = Stages()
    calls = []
    stages.apolo = lambda *args: (
        calls.append(args) or {"answer": "mensaje", "note_ids": [], "explanation": "evidencia"}
    )
    planner = SequentialWritePlanner(
        stages,
        schema={"types": [{"id": "person", "properties": []}]},
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )
    completed = ApplicationResult("ok", ApplicationStatus.COMPLETED, (), ())
    failed_provider = ApplicationResult(
        "failed",
        ApplicationStatus.FAILED,
        (),
        (),
        planning_error="APIConnectionError",
        operational=OperationalEvidence(
            stages=(
                OperationalStage(
                    "planner.preparation",
                    OperationalOutcome.FAILED,
                    provider_calls=(
                        ProviderCallEvidence(
                            "orfeo", OperationalOutcome.FAILED, error_category="APIConnectionError"
                        ),
                    ),
                ),
            )
        ),
    )

    assert planner.communicate_result("normal write", completed) is completed
    assert planner.communicate_result("failed provider request", failed_provider) is failed_provider
    assert calls == []


def test_apolo_communicates_completed_result_with_optional_limitations() -> None:
    stages = Stages()
    observed = {}

    def apolo(question, knowledge, bindings, criteria, temporal, cycle_outcome):
        observed.update(cycle_outcome)
        return {
            "answer": "Se guardó el hecho; una propiedad opcional no se aplicó.",
            "note_ids": [],
            "explanation": "El resultado indica un límite y confirma el efecto del hecho.",
        }

    stages.apolo = apolo
    planner = SequentialWritePlanner(
        stages,
        schema={"types": [{"id": "person", "properties": []}]},
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )
    result = ApplicationResult(
        "limited-request",
        ApplicationStatus.COMPLETED,
        (),
        ("juan-note",),
        limitations=("optional_property_not_applied",),
    )

    communicated = planner.communicate_result("Mi padre se llama Juan.", result)

    assert communicated.status is ApplicationStatus.COMPLETED
    assert communicated.message == "Se guardó el hecho; una propiedad opcional no se aplicó."
    assert observed["limitations"] == ["optional_property_not_applied"]
    assert observed["confirmed_effects"] == [{"note_id": "juan-note"}]


def test_apolo_communicates_only_a_grounded_material_write_ambiguity() -> None:
    stages = Stages(atlas_ambiguous=True)
    observed = {}

    def atlas_read(bindings, question):
        observed["ids"] = tuple(bindings[1]["candidate_ids"])
        observed["question"] = question
        return ContextPackage(
            question,
            tuple(
                ContextItem(note_id, f"people/{note_id}.md", name, "person", (), {}, content, 0.9)
                for note_id, name, content in (
                    ("noa-1", "Noa de Lyon", "Vive en Lyon."),
                    ("noa-2", "Noa de Madrid", "Vive en Madrid."),
                )
            ),
        )

    def apolo(question, knowledge, bindings, criteria, temporal, cycle_outcome):
        observed["apolo_ids"] = tuple(bindings[1]["candidate_ids"])
        observed["cycle_outcome"] = dict(cycle_outcome)
        return {
            "answer": "¿Te refieres a Noa de Lyon o a Noa de Madrid?",
            "note_ids": [],
            "explanation": "Dos identidades candidatas.",
        }

    stages.atlas_read = atlas_read
    stages.apolo = apolo
    planner = SequentialWritePlanner(
        stages,
        schema={
            "types": [{"id": "person", "properties": [{"id": "profesion", "value_type": "string"}]}]
        },
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )

    result = planner.plan("Ada conoce a Noa")

    assert isinstance(result, RequestPlan)
    reference = result.actions[0].units[0].fact_references_by_fact[0][0]
    assert reference.mention == "Noa"
    assert reference.candidate_ids == ("noa-1", "noa-2")
    assert observed == {}
    assert stages.calls == ["luna", "atlas", "nova", "vesta"]


def test_deep_diagnostics_capture_stage_inputs_outputs_and_omissions_without_changing_plan(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Opt-in diagnostics retain stage boundaries while leaving the generated plan identical."""
    schema = {
        "types": [{"id": "person", "properties": [{"id": "profesion", "value_type": "string"}]}]
    }
    reference_time = {
        "date": "2026-11-28",
        "time": "12:00:00",
        "timezone": "Europe/Paris",
    }
    ordinary = SequentialWritePlanner(
        Stages(unresolved=True), schema=schema, reference_time=reference_time
    )
    expected = ordinary.plan("Create a person note")

    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    instrumented_stages = Stages(unresolved=True)
    instrumented = SequentialWritePlanner(
        instrumented_stages, schema=schema, reference_time=reference_time
    )
    observed = instrumented.plan("Create a person note")

    assert observed == expected
    assert instrumented_stages.calls == ["luna", "atlas", "gaia", "nova", "vesta"]
    trace = instrumented.last_diagnostic_trace
    assert trace is not None
    assert [row["stage"] for row in trace["stages"]] == [
        "request",
        "luna",
        "atlas",
        "gaia",
        "nova_facts",
        "vesta_properties",
        "core.lowering",
    ]
    luna_output = trace["stages"][1]["evidence"]["output"]
    assert luna_output["references"][0]["self_claim"] is None
    assert trace["stages"][-1]["evidence"]["output"]["actions"]


def test_deep_diagnostics_record_provider_stage_failure_without_reordering(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A failed stage stays failed and retains the exact failed boundary for diagnosis."""
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    stages = Stages(fail_vesta=True)
    planner = SequentialWritePlanner(
        stages,
        schema={
            "types": [{"id": "person", "properties": [{"id": "profesion", "value_type": "string"}]}]
        },
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )

    with pytest.raises(RuntimeError, match="synthetic properties stage failure"):
        planner.plan("Create a person note")

    assert stages.calls == ["luna", "atlas", "gaia", "nova", "vesta"]
    assert planner.last_diagnostic_trace is not None
    failed = planner.last_diagnostic_trace["stages"][-2]
    assert failed["stage"] == "vesta_properties"
    assert failed["outcome"] == "failed"
    assert failed["evidence"]["error"] == "synthetic properties stage failure"
    assert [row["stage"] for row in planner.last_diagnostic_trace["stages"][-2:]] == [
        "vesta_properties",
        "core.lowering",
    ]
    assert (
        planner.last_diagnostic_trace["stages"][-1]["evidence"]["reason"] == "EARLIER_STAGE_FAILED"
    )


def test_deep_diagnostics_name_each_stage_skipped_after_non_write_intent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    stages = Stages()
    original_luna = stages.luna

    def non_write(*args, **kwargs):
        return {**original_luna(*args, **kwargs), "intent": "CLARIFY"}

    stages.luna = non_write
    planner = SequentialWritePlanner(
        stages,
        schema={"types": []},
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )

    assert isinstance(planner.plan("A request"), PlannerClarification)
    skipped = planner.last_diagnostic_trace["stages"][2:]
    assert [row["stage"] for row in skipped] == [
        "atlas",
        "gaia",
        "nova_facts",
        "vesta_properties",
        "core.lowering",
    ]
    assert all(row["outcome"] == "skipped" for row in skipped)
    assert {row["evidence"]["reason"] for row in skipped} == {"LUNA_OUTSIDE_READ_WRITE_SCOPE"}


def test_deep_diagnostics_record_core_lowering_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    monkeypatch.setattr(
        write_pipeline,
        "lower_write_proposal",
        lambda **_kwargs: (_ for _ in ()).throw(RuntimeError("synthetic lowering failure")),
    )
    planner = SequentialWritePlanner(
        Stages(unresolved=True),
        schema={"types": []},
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )

    with pytest.raises(RuntimeError, match="synthetic lowering failure"):
        planner.plan("A request")

    failed = planner.last_diagnostic_trace["stages"][-1]
    assert failed["stage"] == "core.lowering"
    assert failed["outcome"] == "failed"


def _integration_dependencies(
    tmp_path: Path,
    *,
    unresolved: bool = False,
    fail_vesta: bool = False,
    fact_clarification: str | None = None,
    atlas_ambiguous: bool = False,
    gaia_clarify: bool = False,
    calendar_fact: bool = False,
    proposition: str = "Ada knows Noa.",
    fact_text: str = "Ada knows {r1|Noa}.",
    preflight_id_allocator=None,
):
    root = Path(__file__).resolve().parents[2]
    schema = json.loads((root / "tests/fixtures/odyssey-test-note-schema.json").read_text())
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "people").mkdir()
    repository = VaultRepository(vault)
    metadata = {
        "id": "ada-id",
        "name": "Ada",
        "type": "person",
        "created_at": "2026-11-28T12:00:00+01:00",
        "updated_at": "2026-11-28T12:00:00+01:00",
        "created_by": {"human": None, "app": "test"},
        "updated_by": {"human": None, "app": "test"},
        "revision": 1,
        "schema_version": 3,
        "aliases": [],
        "tags": [],
    }
    repository.create_text("people/ada.md", serialize_note(Note(metadata, "Earlier fact.")))
    stages = Stages(
        unresolved=unresolved,
        fail_vesta=fail_vesta,
        fact_clarification=fact_clarification,
        atlas_ambiguous=atlas_ambiguous,
        gaia_clarify=gaia_clarify,
        calendar_fact=calendar_fact,
        proposition=proposition,
        fact_text=fact_text,
    )
    planner = SequentialWritePlanner(
        stages,
        schema=schema,
        reference_time={
            "date": "2026-11-28",
            "time": "12:00:00",
            "timezone": "Europe/Paris",
            "timestamp": "2026-11-28T12:00:00+01:00",
        },
    )

    class Writer:
        def write(self, request: WriterRequest):
            return {
                "operations": [
                    {"op": "APPEND", "text": fact, "old": None, "new": None}
                    for fact in request.facts
                ]
            }

    class NoResolution:
        def resolve(self, request):
            raise AssertionError("Core repeated Atlas identity resolution")

    result = execute_request(
        "synthetic integrated request",
        planner=planner,
        repository=repository,
        schema=schema,
        context_index=object(),
        semantic_index=object(),
        embedder=object(),
        contextual_reasoner=NoResolution(),
        actor="write-pipeline-test",
        now="2026-11-28T12:00:00+01:00",
        context_limit=10,
        writer=Writer(),
        request_id_factory=lambda: "write-pipeline-integrated",
        preflight_id_allocator=preflight_id_allocator,
    )
    return result, planner, repository, schema


def test_deep_diagnostics_do_not_change_core_status_or_physical_markdown(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The same fixed five-stage proposal has identical physical effects with deep tracing."""
    monkeypatch.setenv("ODYSSEY_SYNTHETIC_WRITE_PIPELINE", "1")
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "metadata")
    (tmp_path / "baseline").mkdir()
    baseline, baseline_planner, baseline_repo, _schema = _integration_dependencies(
        tmp_path / "baseline", preflight_id_allocator=lambda: "noa-stable-id"
    )

    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    (tmp_path / "traced").mkdir()
    traced, traced_planner, traced_repo, _schema = _integration_dependencies(
        tmp_path / "traced", preflight_id_allocator=lambda: "noa-stable-id"
    )

    assert traced.status is baseline.status is ApplicationStatus.COMPLETED
    assert traced.affected_stable_note_ids == baseline.affected_stable_note_ids
    assert traced.action_results == baseline.action_results
    assert traced_planner.adapters.calls == baseline_planner.adapters.calls
    assert traced_planner.last_diagnostic_trace is not None
    assert baseline_planner.last_diagnostic_trace is None
    baseline_markdown = {
        path: baseline_repo.read_text(path) for path in baseline_repo.list_markdown_paths()
    }
    traced_markdown = {
        path: traced_repo.read_text(path) for path in traced_repo.list_markdown_paths()
    }
    assert traced_markdown == baseline_markdown


def test_five_stage_doubles_reach_core_writer_property_update_and_linked_identity(
    tmp_path: Path,
) -> None:
    result, planner, repository, schema = _integration_dependencies(tmp_path)

    assert result.status is ApplicationStatus.COMPLETED
    assert planner.adapters.calls == ["luna", "atlas", "gaia", "nova", "vesta"]
    owner = parse_note(repository.read_text("people/ada.md"))
    assert "Earlier fact." in owner.content
    assert "Ada knows" in owner.content
    assert "profesion" not in owner.metadata
    identity_id = result.action_results[0].unit_results[1].stable_note_id
    assert identity_id is not None
    identity_path = next(
        path
        for path in repository.list_markdown_paths()
        if parse_note(repository.read_text(path)).metadata["id"] == identity_id
    )
    identity = parse_note(repository.read_text(identity_path))
    assert identity.metadata["name"] == "Noa"
    assert identity.content == ""
    assert identity.metadata["profesion"] == "diseñadora"
    assert f"[[{identity_path.removesuffix('.md')}|Noa]]" in owner.content

    class Embedder:
        model_name = "tests/write-pipeline"
        model_version = "1"

        def embed_documents(self, texts):
            return [[1.0, 0.0] for _ in texts]

        def embed_queries(self, texts):
            return [[1.0, 0.0] for _ in texts]

    index = ContextIndex(tmp_path / "context.sqlite3")
    index.rebuild(repository, schema, Embedder())
    backlinks = NotesQueryService(repository, schema, index).backlinks(identity_id)
    assert [item.source.id for item in backlinks.items] == ["ada-id"]


def test_five_stage_failure_before_writer_leaves_vault_unchanged(tmp_path: Path) -> None:
    result, planner, repository, _schema = _integration_dependencies(tmp_path, fail_vesta=True)

    assert result.status is ApplicationStatus.FAILED
    assert planner.adapters.calls == ["luna", "atlas", "gaia", "nova", "vesta"]
    assert repository.list_markdown_paths() == ["people/ada.md"]
    owner = parse_note(repository.read_text("people/ada.md"))
    assert owner.content == "Earlier fact."
    assert "profesion" not in owner.metadata


def test_explicit_no_op_plan_completes_without_actions_or_history(tmp_path: Path) -> None:
    root = Path(__file__).resolve().parents[2]
    schema = json.loads((root / "tests/fixtures/odyssey-test-note-schema.json").read_text())
    vault = tmp_path / "vault"
    vault.mkdir()
    repository = VaultRepository(vault)

    class NoOpPlanner:
        def plan(self, *_args, **_kwargs):
            return RequestPlan((), (), no_op=True, no_op_message="The condition is false.")

    result = execute_request(
        "do nothing when false",
        planner=NoOpPlanner(),
        repository=repository,
        schema=schema,
        context_index=object(),
        semantic_index=object(),
        embedder=object(),
        contextual_reasoner=object(),
        actor="no-op-test",
        now="2026-11-28T12:00:00+01:00",
        context_limit=10,
        request_id_factory=lambda: "no-op-request",
    )

    assert result.status is ApplicationStatus.COMPLETED
    assert result.action_results == ()
    assert result.affected_stable_note_ids == ()
    assert result.no_op_message == "The condition is false."


def test_multi_unit_writer_failure_rolls_back_created_identity_and_owner_fact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A writer failure after an auxiliary identity create leaves no partial fact."""
    root = Path(__file__).resolve().parents[2]
    schema = json.loads((root / "tests/fixtures/odyssey-test-note-schema.json").read_text())
    vault = tmp_path / "vault"
    vault.mkdir()
    (vault / "people").mkdir()
    repository = VaultRepository(vault)
    repository.create_text(
        "people/ada.md",
        serialize_note(
            Note(
                {
                    "id": "ada-id",
                    "name": "Ada",
                    "type": "person",
                    "created_at": "2026-11-28T12:00:00+01:00",
                    "updated_at": "2026-11-28T12:00:00+01:00",
                    "created_by": {"human": None, "app": "test"},
                    "updated_by": {"human": None, "app": "test"},
                    "revision": 1,
                    "schema_version": 3,
                    "aliases": [],
                    "tags": [],
                },
                "Earlier fact.",
            )
        ),
    )
    planner = SequentialWritePlanner(
        Stages(),
        schema=schema,
        reference_time={
            "date": "2026-11-28",
            "time": "12:00:00",
            "timezone": "Europe/Paris",
            "timestamp": "2026-11-28T12:00:00+01:00",
        },
    )

    import odyssey_core.application as application

    def fail_owner_update(*args: Any, **kwargs: Any):
        raise RuntimeError("synthetic materialization failure after identity creation")

    monkeypatch.setattr(application, "materialize_update", fail_owner_update)

    result = execute_request(
        "synthetic integrated request",
        planner=planner,
        repository=repository,
        schema=schema,
        context_index=object(),
        semantic_index=object(),
        embedder=object(),
        contextual_reasoner=object(),
        actor="write-pipeline-test",
        now="2026-11-28T12:00:00+01:00",
        context_limit=10,
        writer=None,
        request_id_factory=lambda: "write-pipeline-atomic-failure",
    )

    assert result.status is ApplicationStatus.FAILED
    assert repository.list_markdown_paths() == ["people/ada.md"]
    assert parse_note(repository.read_text("people/ada.md")).content == "Earlier fact."
    assert "profesion" not in parse_note(repository.read_text("people/ada.md")).metadata


def test_facts_clarification_through_core_leaves_vault_unchanged(tmp_path: Path) -> None:
    result, planner, repository, _schema = _integration_dependencies(
        tmp_path, fact_clarification="clarify the requested fact"
    )

    assert result.status is ApplicationStatus.NEEDS_ATTENTION
    assert planner.adapters.calls == ["luna", "atlas", "gaia", "nova"]
    assert repository.list_markdown_paths() == ["people/ada.md"]
    owner = parse_note(repository.read_text("people/ada.md"))
    assert owner.content == "Earlier fact."
    assert "profesion" not in owner.metadata


def test_atlas_and_gaia_secondary_ambiguity_preserve_fact_without_guessing(tmp_path: Path) -> None:
    from odyssey_core.atomic_facts import parse_atomic_facts

    # Both fixtures resolve r0 (Ada), the destination; only r1 (Noa) is pending.
    for case, options, calls in (
        ("atlas", {"atlas_ambiguous": True}, ["luna", "atlas", "nova", "vesta"]),
        (
            "gaia",
            {"unresolved": True, "gaia_clarify": True},
            ["luna", "atlas", "gaia", "nova", "vesta"],
        ),
    ):
        case_root = tmp_path / case
        case_root.mkdir()
        result, planner, repository, _schema = _integration_dependencies(case_root, **options)
        assert result.status is ApplicationStatus.COMPLETED, case
        assert planner.adapters.calls == calls, case
        assert repository.list_markdown_paths() == ["people/ada.md"], case
        note = parse_note(repository.read_text("people/ada.md"))
        assert "Earlier fact." in note.content
        assert "profesion" not in note.metadata
        (fact,) = parse_atomic_facts(note.content)
        assert fact.text == "Ada knows Noa."
        (reference,) = fact.references
        assert reference.mention == "Noa" and reference.target_id is None
        assert reference.candidate_ids == (("noa-1", "noa-2") if case == "atlas" else ())
        assert any(
            reference in unit.pending_references
            for action in result.action_results
            for unit in action.unit_results
        )


@pytest.mark.parametrize(
    "options",
    [
        {"atlas_ambiguous": True},
        {"unresolved": True, "gaia_clarify": True},
    ],
)
def test_unrelated_unresolved_reference_does_not_block_independent_fact(
    tmp_path: Path, options: dict[str, Any]
) -> None:
    proposition = "Ada volvió a casa."
    result, planner, repository, _schema = _integration_dependencies(
        tmp_path,
        proposition=proposition,
        fact_text=proposition,
        **options,
    )

    assert result.status is ApplicationStatus.COMPLETED
    owner = parse_note(repository.read_text("people/ada.md"))
    assert "Ada volvió a casa." in owner.content
    assert repository.list_markdown_paths() == ["people/ada.md"]
    assert "noa" not in owner.content.lower()


def test_calendar_day_contract_owns_full_date_fact_through_core(tmp_path: Path) -> None:
    result, planner, repository, _schema = _integration_dependencies(tmp_path, calendar_fact=True)

    assert result.status is ApplicationStatus.COMPLETED
    assert planner.adapters.calls == ["luna", "atlas", "gaia", "nova", "vesta"]
    day = parse_note(repository.read_text(calendar_day_path("2026-11-28")))
    assert day.metadata["type"] == "calendar_day"
    assert "Ada knows" in day.content
    assert "[[Noa - " in day.content and "|Noa]]" in day.content


def test_integrated_read_calls_apolo_with_atlas_evidence_not_global_filters() -> None:
    from odyssey_core.context import ContextPackage

    stages = Stages()
    stages.luna = lambda *args: {
        "intent": "READ",
        "proposition": "Find facts about Ada",
        "references": [{"mention": "Ada", "description": "person", "self_claim": None}],
    }
    package = ContextPackage("What do I know about Ada?", ())

    def retrieve(bindings, question):
        stages.calls.append("atlas.knowledge")
        assert bindings[0]["stable_id"] == "ada-id"
        assert question == package.query
        return package

    def answer(question, knowledge, bindings, criteria, temporal):
        stages.calls.append("apolo")
        assert knowledge is package
        assert question == package.query
        return {"answer": "No facts found.", "note_ids": [], "explanation": "Empty evidence."}

    stages.atlas_read = retrieve
    stages.apolo = answer
    planner = SequentialWritePlanner(
        stages,
        schema={"types": []},
        reference_time={"date": "2026-11-30", "time": "12:00:00", "timezone": "Europe/Paris"},
    )
    result = planner.plan(package.query)
    assert result.presentation_intent == "answer"
    assert result.actions[0].atlas_context is package
    assert result.actions[0].apolo["answer"] == "No facts found."
    assert stages.calls == ["atlas", "atlas.knowledge", "apolo"]


def test_frozen_unified_preparation_is_reusable_per_unit_without_repeating_calls():
    """Split only the proven pre-Atlas stages; preserve the active combined path's actions."""
    from odyssey_core.context import ContextPackage

    def make_planner():
        stages = Stages()
        stages.context_index = object()
        stages.orfeo_unified = lambda message, context: (
            stages.calls.append("orfeo")
            or {
                "units": [
                    {"fact": "Ada knows Noa.", "instructions": []},
                    {"fact": None, "instructions": ["What do I know about Ada?"]},
                ],
                "operations": [
                    {
                        "operation": "WRITE",
                        "unit_index": 0,
                        "depends_on": [],
                        "requires_prior_result": False,
                    },
                    {
                        "operation": "READ",
                        "unit_index": 1,
                        "depends_on": [0],
                        "requires_prior_result": False,
                    },
                ],
                "explanation": "Write then read.",
            }
        )
        stages.kronos = lambda *args: stages.calls.append("kronos") or {"expressions": []}
        stages.atlas_recovery = lambda question, context: (
            stages.calls.append("atlas_recovery")
            or {
                "status": "resolved",
                "member_ids": ["ada-id"],
                "candidate_ids": [],
                "answer": "Ada",
                "explanation": "Selected Ada.",
            }
        )
        stages.atlas_read_selected = lambda question, result: (
            stages.calls.append("atlas.knowledge") or ContextPackage(question, ())
        )
        stages.atlas_write_bindings = lambda hermes, result: [
            {
                "ref": "r0",
                "state": "existing",
                "type": "person",
                "name": "Ada",
                "mention": "Ada",
                "stable_id": "ada-id",
            },
            {"ref": "r1", "state": "new", "type": "person", "name": "Noa", "mention": "Noa"},
        ]
        stages.polaris = lambda *args: (
            stages.calls.append("polaris") or {"destination": "r0", "calendar_date": None}
        )
        stages.nova_facts_prepared = lambda *args: (
            stages.calls.append("nova")
            or {
                "fact": {"text": "Ada knows {r1|Noa}."},
                "clarification": None,
            }
        )
        stages.vesta_prepared = lambda *args: stages.calls.append("vesta") or {"properties": []}
        return SequentialWritePlanner(
            stages,
            schema={"types": [{"id": "person", "properties": []}]},
            reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
        )

    message = "Ada knows Noa. What do I know about Ada?"
    baseline = make_planner().plan(message)
    planner = make_planner()
    preparation = planner.prepare_request(message)
    assert sorted(planner.adapters.calls) == sorted(["orfeo", "luna", "kronos", "luna", "kronos"])
    prepared_payload = json.loads(json.dumps(preparation))
    # The prepared payload can be reconstructed by a separate request-local planner.
    executor = make_planner()
    first = executor.plan_prepared_unit(prepared_payload, 0)
    assert isinstance(first, RequestPlan)
    assert first.actions == baseline.actions[:1]
    assert (
        "orfeo" not in executor.adapters.calls
        and "luna" not in executor.adapters.calls
        and "kronos" not in executor.adapters.calls
    )
    second = executor.plan_prepared_unit(prepared_payload, 1)
    assert isinstance(second, RequestPlan)
    assert second.actions == baseline.actions[1:]
    assert executor.adapters.calls.count("atlas_recovery") == 2
    assert executor.adapters.calls.count("atlas.knowledge") == 1


def test_preparation_preserves_unresolved_prior_result_without_running_atlas():
    stages = Stages()
    stages.context_index = object()
    stages.orfeo_unified = lambda *args: {
        "units": [
            {"fact": "Ada knows Noa.", "instructions": []},
            {"fact": "Record result.", "instructions": []},
        ],
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            },
            {
                "operation": "WRITE",
                "unit_index": 1,
                "depends_on": [0],
                "requires_prior_result": True,
            },
        ],
        "explanation": "Second needs real output.",
    }
    planner = SequentialWritePlanner(stages, schema={"types": []}, reference_time={})
    prepared = planner.prepare_request("Two actions")
    assert list(prepared["interpretations"]) == ["0"]
    assert stages.calls == ["luna"]
    assert planner.plan_prepared_unit(prepared, 1) == PlannerClarification(
        "ORFEO_DEPENDENCY_REQUIRES_EXECUTION"
    )
    assert stages.calls == ["luna"]


def test_two_preparations_overlap_but_atlas_claims_follow_receipt_order(tmp_path):
    """Use the real queue and split planner with deterministic adapters; no HTTP/provider."""
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from odyssey_core.context import ContextPackage
    from odyssey_core.operation_queue import OperationQueue, QueuedOperation

    queue = OperationQueue(tmp_path / "queue.sqlite3")
    first_inside = Event()
    second_prepared = Event()
    ordered_atlas = []

    def prepare(request_id):
        stages = Stages()
        stages.context_index = object()

        def orfeo(message, context):
            if request_id == "first":
                first_inside.set()
                assert second_prepared.wait(5)
            else:
                assert first_inside.wait(5)
            return {
                "units": [{"fact": None, "instructions": [message]}],
                "operations": [
                    {
                        "operation": "READ",
                        "unit_index": 0,
                        "depends_on": [],
                        "requires_prior_result": False,
                    }
                ],
                "explanation": "Read.",
            }

        def atlas(question, context):
            ordered_atlas.append(request_id)
            return {
                "answer": request_id,
                "status": "resolved",
                "member_ids": [],
                "candidate_ids": [],
                "explanation": "Read.",
            }

        stages.orfeo_unified = orfeo
        stages.atlas_recovery = atlas
        stages.atlas_read_selected = lambda question, result: ContextPackage(question, ())
        planner = SequentialWritePlanner(stages, schema={"types": []}, reference_time={})
        queue.start_preparation("space", request_id)
        prepared = planner.prepare_request(request_id)
        queue.prepare("space", request_id, [QueuedOperation(request_id, "0", "READ", prepared)])
        if request_id == "second":
            assert queue.claim_next("space") is None
            assert ordered_atlas == []
            second_prepared.set()
        return planner

    queue.receive("space", "first", "first", "fp-first")
    queue.receive("space", "second", "second", "fp-second")
    with ThreadPoolExecutor(max_workers=2) as pool:
        f1, f2 = pool.submit(prepare, "first"), pool.submit(prepare, "second")
        planners = {"first": f1.result(timeout=10), "second": f2.result(timeout=10)}
    assert ordered_atlas == []
    for request_id in ("first", "second"):
        op = queue.claim_next("space")
        assert op.request_id == request_id
        plan = planners[request_id].plan_prepared_unit(op.payload, int(op.unit_id))
        assert plan.actions[0].apolo["answer"] == request_id
        queue.finish("space", request_id, op.unit_id, {"answer": request_id})
    assert ordered_atlas == ["first", "second"]
    assert queue.claim_next("space") is None


def test_circe_internal_read_reuses_atlas_and_preserves_canonical_evidence():
    from odyssey_core.context import ContextItem, ContextPackage

    stages = Stages()
    stages.context_index = object()
    question = "¿Cuál es la prioridad actual de Nébula?"
    original = "Aumenta en uno la prioridad de Nébula."
    unit = {"fact": None, "instructions": [original]}
    decision = {
        "units": [unit],
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
                "resolution_requests": [
                    {"question": question, "purpose": "Calcular el incremento."}
                ],
            }
        ],
        "explanation": "Requires current value.",
    }

    def orfeo(message, context, *, resolve_instructions=False):
        assert resolve_instructions
        stages.calls.append("orfeo")
        return decision

    stages.orfeo_unified = orfeo
    stages.kronos = lambda *args: stages.calls.append("kronos") or {"expressions": []}
    recovery = {
        "status": "resolved",
        "member_ids": ["nebula-id"],
        "candidate_ids": [],
        "answer": "2",
        "explanation": "Property priority is 2.",
    }

    def atlas(query, preparation):
        assert query == question and preparation["operation"] == "READ"
        stages.calls.append("atlas.internal")
        return recovery

    stages.atlas_recovery = atlas
    stages.atlas_read_selected = lambda query, result: ContextPackage(
        query,
        (
            ContextItem(
                "nebula-id",
                "projects/nebula.md",
                "Nébula",
                "project",
                (),
                {"prioridad": 2},
                "",
                1.0,
            ),
        ),
    )

    def circe(selected, message, resolutions, prior, reference_time):
        stages.calls.append("circe")
        assert selected == unit and message == original
        assert resolutions[0]["result"] == recovery
        assert resolutions[0]["knowledge"]["items"][0]["metadata"]["prioridad"] == 2
        assert resolutions[0]["knowledge"]["items"][0]["id"] == "nebula-id"
        assert prior == {}
        return {
            "status": "ready",
            "instructions": ["Fija la prioridad de Nébula en 3."],
            "confirmed_note_ids": ["nebula-id"],
            "explanation": "2 + 1.",
        }

    stages.circe = circe
    planner = SequentialWritePlanner(
        stages, schema={"types": []}, reference_time={"date": "2026-11-28"}
    )
    prepared = planner.prepare_request(original, resolve_instructions=True)
    assert stages.calls == ["orfeo"] and prepared["interpretations"] == {}
    result = planner.resolve_prepared_instructions(prepared, 0)
    assert result["confirmed_note_ids"] == ["nebula-id"]
    assert sorted(stages.calls) == sorted(["orfeo", "luna", "kronos", "atlas.internal", "circe"])
    assert prepared["decision"]["units"][0] == unit


def test_circe_not_called_for_ordinary_unit_and_prior_results_are_passed_without_lookup():
    stages = Stages()
    stages.context_index = object()
    planner = SequentialWritePlanner(stages, schema={}, reference_time={})
    preparation = {
        "message": "Continue.",
        "conversation_context": [],
        "reference_time": {},
        "decision": {
            "units": [{"fact": None, "instructions": []}],
            "operations": [{"unit_index": 0, "operation": "WRITE", "requires_prior_result": False}],
        },
    }
    assert planner.resolve_prepared_instructions(preparation, 0) is None
    assert stages.calls == []
    preparation["decision"]["operations"][0]["requires_prior_result"] = True
    actual = {"0": {"affected_stable_note_ids": ["confirmed-id"]}}

    def circe(unit, message, resolutions, prior, clock):
        assert resolutions == [] and prior == actual
        return {
            "status": "ready",
            "instructions": [],
            "confirmed_note_ids": ["confirmed-id"],
            "explanation": "Prior operation.",
        }

    stages.circe = circe
    assert planner.resolve_prepared_instructions(preparation, 0, actual)["confirmed_note_ids"] == [
        "confirmed-id"
    ]
    assert stages.calls == []


@pytest.mark.parametrize("create_note", [False, True])
@pytest.mark.parametrize("prepared", [False, True])
def test_unified_explicit_null_fact_preserves_nonfactual_write_without_nova(create_note, prepared):
    """Existing R01/H10 semantics; exercise both normal and queued planner entry points."""
    stages = Stages()
    stages.context_index = object()
    message = (
        "Crea una nota de receta llamada Bizcocho de mandarina."
        if create_note
        else "Aumenta en uno la prioridad de Nébula."
    )
    stages.orfeo_unified = lambda *args: {
        "units": [{"fact": None, "instructions": [message]}],
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            }
        ],
        "explanation": "Instruction, no factual assertion.",
    }
    stages.kronos = lambda *args: {"expressions": []}
    stages.atlas_recovery = lambda *args: {}
    binding = (
        {
            "ref": "r0",
            "state": "new",
            "type": "document",
            "name": "Bizcocho de mandarina",
            "mention": "Bizcocho de mandarina",
        }
        if create_note
        else {
            "ref": "r0",
            "state": "existing",
            "type": "project",
            "name": "Nébula",
            "mention": "Nébula",
            "stable_id": "nebula",
        }
    )
    stages.atlas_write_bindings = lambda *args: [binding]
    proposed = (
        [] if create_note else [{"target_ref": "r0", "field": "prioridad", "op": "set", "value": 3}]
    )
    stages.vesta_prepared = lambda *args: stages.calls.append("vesta") or {"properties": proposed}

    def unexpected_factual_stage(*args):
        raise AssertionError("An explicitly absent fact needs neither destination nor redaction")

    stages.polaris = unexpected_factual_stage
    stages.nova_facts_prepared = unexpected_factual_stage
    stages.nova_facts_resolved = unexpected_factual_stage
    planner = SequentialWritePlanner(
        stages,
        schema={
            "types": [
                {"id": "document", "properties": []},
                {"id": "project", "properties": [{"id": "prioridad", "value_type": "integer"}]},
            ]
        },
        reference_time={},
    )
    result = (
        planner.plan_prepared_unit(planner.prepare_request(message), 0)
        if prepared
        else planner.plan(message)
    )
    assert isinstance(result, RequestPlan)
    action = result.actions[0]
    assert len(action.units) == 1
    unit = action.units[0]
    assert unit.facts == () and not unit.reference_lookup_only
    assert stages.calls.count("vesta") == 1
    if create_note:
        assert action.authorized_new_targets == ((0, "Bizcocho de mandarina", "document"),)
        assert unit.properties == ()
    else:
        assert action.atlas_bindings == ((0, "nebula"),)
        assert [(p.field, p.op, p.value) for p in unit.properties] == [("prioridad", "set", 3)]


@pytest.mark.parametrize("authenticated_self", [False, True])
def test_prepared_polaris_without_destination_clarifies_factual_write(authenticated_self):
    stages = Stages()
    stages.context_index = object()
    message = "I visited the museums yesterday."
    unit = {"fact": message, "instructions": []}
    stages.orfeo_unified = lambda *args: {
        "units": [unit],
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            }
        ],
        "explanation": "WRITE",
    }
    stages.kronos = lambda *args: {"expressions": []}
    stages.luna = lambda *args: {
        "proposition": message,
        "references": [{"mention": "museums", "description": "place", "self_claim": None}],
    }
    stages.atlas_recovery = lambda *args: {
        "status": "resolved",
        "reference_results": [{"ref": "r0", "status": "resolved", "member_ids": ["museums"]}],
    }
    stages.atlas_write_bindings = lambda *args: [
        {
            "ref": "r0",
            "state": "existing",
            "type": "place",
            "name": "Museums",
            "mention": "museums",
            "stable_id": "museums",
        }
    ]
    prepared_destination = {
        "destination": None,
        "calendar_date": None,
        "explanation": "No destination identified.",
    }
    stages.polaris = lambda *args: prepared_destination
    nova_outputs = []

    def nova_prepared(*args):
        nova_outputs.append(args)
        return {
            "fact": {"text": "I visited the museums yesterday."},
            "clarification": None,
            "explanation": "Faithful fact.",
        }

    stages.nova_facts_prepared = nova_prepared
    stages.vesta_prepared = lambda *args: {"properties": []}
    stages.authenticated_self_binding = lambda: (
        {"stable_id": "self-id", "type": "person", "name": "Test user"}
        if authenticated_self
        else None
    )

    planner = SequentialWritePlanner(stages, schema={"types": []}, reference_time={})
    result = planner.plan_prepared_unit(planner.prepare_request(message), 0)

    assert result == PlannerClarification("WRITE_DESTINATION_UNRESOLVED")
    assert len(nova_outputs) == 1 and nova_outputs[0][3] is prepared_destination


@pytest.mark.parametrize(
    "mode",
    [
        "properties",
        "destination",
        "default",
        "complement",
        "repeat",
        "false",
        "unsupported",
        "ordinary",
        "review_feedback",
        "delegate_property",
        "delegate_fact",
    ],
)
def test_circe_after_atlas_consumes_only_resolved_components(mode):
    """Existing R01/R02/T02 contracts, planner dispatch rather than new semantic holdouts."""
    stages = Stages()
    stages.context_index = object()
    fact = (
        "Ada knows Noa."
        if mode in {"destination", "default", "ordinary", "review_feedback", "delegate_fact"}
        else None
    )
    message = fact or "Aumenta en uno la prioridad de Nébula."
    unit = {
        "fact": fact,
        "instructions": [] if mode in {"ordinary", "review_feedback"} else [message],
    }
    stages.orfeo_unified = lambda *a: {
        "units": [unit],
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            }
        ],
        "explanation": "WRITE",
    }
    stages.kronos = lambda *a: {"expressions": []}
    reference = {"mention": "Nébula", "description": "project", "self_claim": None}
    stages.luna = lambda *a: {"proposition": message, "references": [reference]}
    extra = {
        "gaia": ["Identity supplement"],
        "polaris": ["Destination supplement"],
        "vesta": ["Condition confirmed", "Property supplement"],
        "nova": ["Fact supplement"],
    }
    if mode == "delegate_fact":
        reference2 = {"mention": "Noa", "description": "person", "self_claim": None}
        stages.luna = lambda *a: {"proposition": message, "references": [reference, reference2]}
    initial = {
        "status": "resolved",
        "reference_results": [
            {
                "ref": "r0",
                "status": "resolved",
                "member_ids": ["nebula"],
                "candidate_ids": [],
                "explanation": "Atlas resolved the supplied project reference.",
            }
        ],
    }
    evidence = [
        {
            "tool_name": "read_notes",
            "output": {"notes": [{"id": "nebula", "properties": {"prioridad": 2}}]},
        }
    ]

    def atlas(question, context):
        stages.calls.append("atlas-" + context["operation"])
        stages.last_atlas_evidence = (
            evidence
            if context["operation"] == "WRITE"
            else [{"tool_name": "execute_sql", "output": {"rows": [[2]]}}]
        )
        return (
            initial
            if context["operation"] == "WRITE"
            else {"status": "resolved", "answer": "2", "member_ids": ["nebula"]}
        )

    stages.atlas_recovery = atlas

    def bindings(hermes, result):
        assert result is initial
        rows = [
            {
                "ref": "r0",
                "state": "existing",
                "type": "project",
                "name": "Nébula",
                "mention": "Nébula",
                "stable_id": "nebula",
            }
        ]
        if mode == "delegate_fact":
            rows.append({"ref": "r1", "state": "unresolved", "mention": "Noa"})
        return rows

    stages.atlas_write_bindings = bindings
    props = [{"target_ref": "r0", "field": "prioridad", "op": "set", "value": 3}]

    def circe(**kw):
        stages.calls.append("circe")
        if mode == "review_feedback":
            assert kw["review_feedback"] == "Preserve the prepared unit's full scope."
        assert kw["atlas_result"] is initial and kw["atlas_evidence"][0] == evidence[0]
        assert kw["message"] == message
        status, actions, resolved_props, dest = "default", [], None, None
        if mode in {"complement", "repeat"} and (
            stages.calls.count("circe") == 1 or mode == "repeat"
        ):
            status, actions = (
                "needs_evidence",
                [
                    {
                        "capability": "atlas",
                        "instructions": ["Prioridad actual"],
                        "note_ids": ["nebula"],
                    }
                ],
            )
        elif mode in {"properties", "complement"}:
            if mode == "complement":
                assert kw["atlas_evidence"][-1]["output"]["answer"] == "2"
                assert kw["atlas_evidence"][-1]["completed"] is True
            status, actions, resolved_props = "plan", [{"capability": "core_record"}], props
        elif mode in {"delegate_property", "delegate_fact"}:
            status = "plan"
            delegated = ["vesta"] if mode == "delegate_property" else list(extra)
            actions = [
                {"capability": stage, "instructions": [instruction]}
                for stage in delegated
                for instruction in extra[stage]
            ] + [{"capability": "core_record", "instructions": []}]
        elif mode == "destination":
            dest = {"destination": "r0", "calendar_date": None}
        elif mode == "false":
            status = "no_op"
        elif mode == "unsupported":
            status, actions = "plan", [{"capability": "core_delete_fact"}]
        return {
            "status": status,
            "actions": actions,
            "resolved_properties": resolved_props,
            "resolved_destination": dest,
            "explanation": "Decision",
        }

    stages.circe_after_atlas = circe

    def gaia(hermes, rows, request, supplied_unit):
        stages.calls.append("gaia")
        assert supplied_unit == {"fact": fact, "instructions": unit["instructions"] + extra["gaia"]}
        assert request == message
        return [rows[0], {**rows[1], "state": "plain"}]

    stages.gaia_typed = gaia

    def polaris(supplied_unit, *a):
        stages.calls.append("polaris")
        assert supplied_unit["instructions"] == unit["instructions"] + (
            extra["polaris"] if mode == "delegate_fact" else []
        )
        return {"destination": "r0", "calendar_date": None}

    stages.polaris = polaris

    def vesta(hermes, supplied_unit, atenea, request, *a):
        stages.calls.append("vesta")
        expected = unit["instructions"] + (extra["vesta"] if mode.startswith("delegate_") else [])
        assert supplied_unit["instructions"] == expected
        if mode.startswith("delegate_"):
            assert json.loads(request)["instructions"] == expected
        return {"properties": props}

    stages.vesta_prepared = vesta

    def nova(*args):
        stages.calls.append("nova")
        assert args[3]["destination"] == "r0"
        assert args[1]["instructions"] == unit["instructions"] + (
            extra["nova"] if mode == "delegate_fact" else []
        )
        return {"fact": {"text": "Ada knows Noa."}, "clarification": None}

    stages.nova_facts_prepared = nova
    planner = SequentialWritePlanner(
        stages,
        schema={
            "types": [
                {"id": "project", "properties": [{"id": "prioridad", "value_type": "integer"}]}
            ]
        },
        reference_time={},
    )
    if mode == "review_feedback":
        planner.review_feedback = "Preserve the prepared unit's full scope."
    result = planner.plan_prepared_unit(planner.prepare_request(message), 0)
    if mode == "review_feedback":
        assert isinstance(result, RequestPlan) and len(result.actions) == 1
        review_scope = planner.write_review_scope(result.actions[0])
        assert review_scope["unit"] == unit
        assert review_scope["unit_index"] == 0
        assert review_scope["temporal_interpretation"] == {"expressions": []}
        assert review_scope["atlas_identity_evidence"] == [
            {
                "ref": "r0",
                "mention": "Nébula",
                "description": "project",
                "status": "resolved",
                "member_ids": ["nebula"],
                "candidate_ids": [],
                "justification": "Atlas resolved the supplied project reference.",
            }
        ]
    if mode == "ordinary":
        assert "circe" not in stages.calls
    else:
        assert stages.calls.index("atlas-WRITE") < stages.calls.index("circe")
    if mode in {"properties", "complement"}:
        assert (
            isinstance(result, RequestPlan) and result.actions[0].units[0].properties[0].value == 3
        )
        assert not {"vesta", "polaris", "nova"}.intersection(stages.calls)
    if mode == "destination":
        assert (
            isinstance(result, RequestPlan)
            and "polaris" not in stages.calls
            and {"nova", "vesta"} <= set(stages.calls)
        )
    if mode in {"default", "ordinary"}:
        assert isinstance(result, RequestPlan) and {"polaris", "nova", "vesta"} <= set(stages.calls)
    if mode == "delegate_property":
        assert (
            isinstance(result, RequestPlan) and result.actions[0].units[0].properties[0].value == 3
        )
        assert "vesta" in stages.calls and not {"gaia", "polaris", "nova"}.intersection(
            stages.calls
        )
    if mode == "delegate_fact":
        assert isinstance(result, RequestPlan) and {"gaia", "polaris", "nova", "vesta"} <= set(
            stages.calls
        )
    assert unit["instructions"] == ([] if mode in {"ordinary", "review_feedback"} else [message])
    if mode == "false":
        assert isinstance(result, RequestPlan) and result.no_op and not result.actions
    if mode in {"unsupported", "repeat"}:
        assert isinstance(result, PlannerClarification)
    if mode in {"complement", "repeat"}:
        assert stages.calls.count("atlas-READ") == 1 and stages.calls.count("circe") == 2


def test_circe_default_reuses_prepared_typed_gaia_vesta_nova_and_polaris():
    stages = Stages()
    stages.context_index = object()
    unit = {
        "fact": "Un proyecto llamado Odyssey está en curso y tiene prioridad 1.",
        "instructions": ["Crea un proyecto llamado Odyssey."],
    }
    stages.orfeo_unified = lambda *_: {
        "units": [unit],
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            }
        ],
        "explanation": "WRITE",
    }
    stages.kronos = lambda *_: {"expressions": []}
    stages.luna = lambda *_: {
        "proposition": unit["fact"],
        "references": [
            {
                "mention": "Un proyecto llamado Odyssey",
                "description": "project Odyssey",
                "self_claim": None,
            },
            {
                "mention": "un proyecto Odyssey",
                "description": "project Odyssey",
                "self_claim": None,
            },
        ],
    }
    atlas_result = {
        "status": "incomplete",
        "reference_results": [
            {"ref": "r0", "status": "not_found", "member_ids": [], "candidate_ids": []},
            {"ref": "r1", "status": "not_found", "member_ids": [], "candidate_ids": []},
        ],
    }

    def atlas(question, context):
        stages.calls.append("atlas-" + context["operation"])
        stages.last_atlas_evidence = []
        return atlas_result

    stages.atlas_recovery = atlas
    unresolved = [
        {
            "ref": "r0",
            "state": "unresolved",
            "type": "project",
            "mention": "Un proyecto llamado Odyssey",
        },
        {"ref": "r1", "state": "unresolved", "type": "project", "mention": "un proyecto Odyssey"},
    ]

    def atlas_bindings(hermes, result):
        stages.calls.append("atlas-bindings")
        assert result is atlas_result
        return [dict(row) for row in unresolved]

    stages.atlas_write_bindings = atlas_bindings

    def typed_gaia(hermes, bindings, request, supplied_unit):
        stages.calls.append("gaia-typed")
        assert request == "Solicitud sintética"
        assert supplied_unit == unit
        return [
            {**bindings[0], "state": "new", "name": "Odyssey", "type": "project"},
            {
                **bindings[1],
                "state": "new",
                "name": "Odyssey",
                "type": "project",
                "identity_ref": "r0",
            },
        ]

    stages.gaia_typed = typed_gaia
    stages.gaia_prepared = lambda *_: (_ for _ in ()).throw(
        AssertionError("Legacy Gaia must not rerun after prepared typed Gaia")
    )

    def circe(**kwargs):
        stages.calls.append("circe")
        assert (
            kwargs["function_dispatch"]("prepare_gaia", {"instructions": []})["bindings"][1][
                "identity_ref"
            ]
            == "r0"
        )
        assert kwargs["function_dispatch"]("prepare_vesta", {"instructions": []}) == {
            "properties": [
                {"target_ref": "r0", "field": "status", "op": "set", "value": "in_progress"},
                {"target_ref": "r1", "field": "priority", "op": "set", "value": 1},
            ]
        }
        assert kwargs["function_dispatch"]("prepare_nova", {"instructions": []}) == {
            "fact": {
                "destination": "r0",
                "text": "{r0|Un proyecto llamado Odyssey} está en curso y tiene prioridad 1.",
            }
        }
        return {"status": "default", "actions": [], "explanation": "Continue normally."}

    stages.circe_after_atlas = circe

    def polaris(*_args):
        stages.calls.append("polaris")
        return {"destination": "r0", "calendar_date": None}

    def vesta(*_args):
        stages.calls.append("vesta")
        return {
            "properties": [
                {"target_ref": "r0", "field": "status", "op": "set", "value": "in_progress"},
                {"target_ref": "r1", "field": "priority", "op": "set", "value": 1},
            ]
        }

    def nova(_hermes, _unit, _temporal, destination, bindings):
        stages.calls.append("nova")
        assert destination == {"destination": "r0", "calendar_date": None}
        assert bindings[1]["identity_ref"] == "r0"
        return {
            "fact": {
                "destination": "r0",
                "text": "{r0|Un proyecto llamado Odyssey} está en curso y tiene prioridad 1.",
            }
        }

    stages.polaris = polaris
    stages.vesta_prepared = vesta
    stages.nova_facts_prepared = nova
    planner = SequentialWritePlanner(
        stages,
        schema={
            "types": [
                {
                    "id": "project",
                    "properties": [
                        {"id": "status", "value_type": "string"},
                        {"id": "priority", "value_type": "integer"},
                    ],
                }
            ]
        },
        reference_time={},
    )

    plan = planner.plan_prepared_unit(planner.prepare_request("Solicitud sintética"), 0)

    assert isinstance(plan, RequestPlan)
    write_action = plan.actions[0]
    assert len(write_action.units) == 1
    assert write_action.authorized_new_targets == ((0, "Odyssey", "project"),)
    assert write_action.units[0].facts == ("{{ref:0}} está en curso y tiene prioridad 1.",)
    assert {row.field: row.value for row in write_action.units[0].properties} == {
        "status": "in_progress",
        "priority": 1,
    }
    assert stages.calls.count("gaia-typed") == 1
    assert stages.calls.count("atlas-bindings") == 1
    assert "gaia" not in stages.calls
    assert (
        stages.calls.count("vesta")
        == stages.calls.count("nova")
        == stages.calls.count("polaris")
        == 1
    )


def test_circe_reprepares_gaia_when_new_instruction_evidence_changes_its_inputs():
    stages = Stages()
    stages.context_index = object()
    unit = {"fact": "Un proyecto llamado Odyssey está en curso.", "instructions": ["Crea Odyssey."]}
    stages.orfeo_unified = lambda *_: {
        "units": [unit],
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            }
        ],
        "explanation": "WRITE",
    }
    stages.kronos = lambda *_: {"expressions": []}
    stages.luna = lambda *_: {
        "proposition": unit["fact"],
        "references": [
            {"mention": "Odyssey", "description": "project Odyssey", "self_claim": None},
            {"mention": "crear Odyssey", "description": "project Odyssey", "self_claim": None},
        ],
    }
    atlas_result = {
        "status": "incomplete",
        "reference_results": [
            {"ref": "r0", "status": "not_found", "member_ids": [], "candidate_ids": []},
            {"ref": "r1", "status": "not_found", "member_ids": [], "candidate_ids": []},
        ],
    }
    stages.atlas_recovery = lambda *_: atlas_result
    unresolved = [
        {"ref": "r0", "state": "unresolved", "type": "project", "mention": "Odyssey"},
        {"ref": "r1", "state": "unresolved", "type": "project", "mention": "crear Odyssey"},
    ]
    atlas_bindings_calls = []

    def atlas_bindings(*_args):
        atlas_bindings_calls.append(1)
        return [dict(row) for row in unresolved]

    stages.atlas_write_bindings = atlas_bindings
    gaia_inputs = []

    def typed_gaia(_hermes, bindings, request, supplied_unit):
        stages.calls.append("gaia-typed")
        gaia_inputs.append((request, dict(supplied_unit), tuple(dict(row) for row in bindings)))
        if len(gaia_inputs) == 1:
            return [
                {**row, "state": "new", "name": "Odyssey", "type": "project"} for row in bindings
            ]
        if len(gaia_inputs) == 2:
            return [
                {**row, "state": "new", "name": "Odyssey", "type": "project"} for row in bindings
            ]
        return [
            {**bindings[0], "state": "new", "name": "Odyssey", "type": "project"},
            {
                **bindings[1],
                "state": "new",
                "name": "Odyssey",
                "type": "project",
                "identity_ref": "r0",
            },
        ]

    stages.gaia_typed = typed_gaia
    stages.gaia_prepared = lambda *_: (_ for _ in ()).throw(
        AssertionError("A prepared typed Gaia result must not fall through to legacy Gaia")
    )
    vesta_inputs = []

    def vesta(_hermes, _unit, atenea, _request, _temporal, _operation, bindings):
        vesta_inputs.append((atenea, tuple(dict(row) for row in bindings)))
        return {"properties": []}

    stages.vesta_prepared = vesta

    def polaris(*_args):
        stages.calls.append("polaris")
        return {"destination": "r0", "calendar_date": None}

    def nova_facts_prepared(*_args):
        stages.calls.append("nova-facts")
        return {"fact": {"destination": "r0", "text": "{r0|Odyssey} está en curso."}}

    stages.polaris = polaris
    stages.nova_facts_prepared = nova_facts_prepared

    circe_calls = []

    def circe(**kwargs):
        circe_calls.append(1)
        dispatch = kwargs["function_dispatch"]
        dispatch("prepare_gaia", {"instructions": []})
        dispatch("prepare_gaia", {"instructions": []})
        dispatch("prepare_vesta", {"instructions": []})
        dispatch(
            "prepare_gaia",
            {"instructions": ["La herramienta aporta evidencia adicional para Gaia."]},
        )
        dispatch("prepare_vesta", {"instructions": []})
        return {
            "status": "plan",
            "actions": [
                {
                    "capability": "gaia",
                    "instructions": [
                        "La evidencia nueva del plan confirma que es el mismo proyecto."
                    ],
                },
                {"capability": "core_record", "instructions": []},
            ],
            "explanation": "Continue with additional evidence.",
        }

    stages.circe_after_atlas = circe
    planner = SequentialWritePlanner(
        stages,
        schema={"types": [{"id": "project", "properties": []}]},
        reference_time={},
    )

    result = planner.plan_prepared_unit(planner.prepare_request("synthetic request"), 0)

    assert isinstance(result, RequestPlan)
    write_action = result.actions[0]
    assert write_action.authorized_new_targets == ((0, "Odyssey", "project"),)
    assert len(write_action.units) == 1
    assert write_action.units[0].facts == ("{{ref:0}} está en curso.",)
    assert len(gaia_inputs) == 3
    assert gaia_inputs[0][0] == gaia_inputs[1][0] == gaia_inputs[2][0] == "synthetic request"
    assert gaia_inputs[0][1] == unit
    assert gaia_inputs[1][1]["instructions"] == [
        *unit["instructions"],
        "La herramienta aporta evidencia adicional para Gaia.",
    ]
    assert gaia_inputs[2][1]["instructions"] == [
        *unit["instructions"],
        "La evidencia nueva del plan confirma que es el mismo proyecto.",
    ]
    assert gaia_inputs[0][2] == gaia_inputs[1][2] == gaia_inputs[2][2] == tuple(unresolved)
    assert len(atlas_bindings_calls) == 1
    assert len(circe_calls) == 1
    assert len(vesta_inputs) == 3
    assert vesta_inputs[0][1] == tuple(
        {**row, "state": "new", "name": "Odyssey", "type": "project"} for row in unresolved
    )
    assert vesta_inputs[1][1][1].get("identity_ref") is None
    assert vesta_inputs[2][1][1]["identity_ref"] == "r0"
    assert stages.calls.count("gaia-typed") == 3
    assert stages.calls.count("gaia") == 0
    assert stages.calls.count("polaris") == 1
    assert stages.calls.count("nova-facts") == 1


@pytest.mark.parametrize(
    "mode",
    [
        "fact",
        "direct",
        "direct_stale",
        "direct_invented",
        "direct_ambiguous",
        "scope_candidate",
        "note",
        "stale",
        "unconfirmed",
        "ambiguous",
    ],
)
def test_circe_direct_delete_reuses_canonical_mutations(tmp_path, mode):
    """Technical dispatch/physical integrity for existing singular deletion contracts."""
    from odyssey_core.request_planning import DirectDeleteAction
    from tests.core.test_direct_note_mutations import NOW, build, mutation_tokens, write

    repository, notes, _, schema = build(tmp_path)
    write(repository.root, "people/source.md", "source", "Source", "See [[people/ada|Ada]].")
    before = repository.read_text("people/ada.md")
    source_before = repository.read_text("people/source.md")
    detail = notes.detail("ada")
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    locator = detail.atomic_facts[0][0]
    target = {"note_id": "ada", "fact_locator": locator}
    message = (
        "Delete the selected note."
        if mode in {"note", "unconfirmed"}
        else "Delete the selected fact."
    )
    unit = {"fact": None, "instructions": [message]}
    stages = Stages()
    stages.context_index = notes.context_index
    stages.orfeo_unified = lambda *a: {
        "units": [unit],
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            }
        ],
        "explanation": "WRITE",
    }
    stages.luna = lambda *a: {
        "proposition": message,
        "references": [{"mention": "Ada", "description": "person", "self_claim": None}],
    }
    stages.kronos = lambda *a: {"expressions": []}

    def atlas(question, preparation):
        stages.calls.append("atlas-" + preparation["operation"])
        stages.last_atlas_evidence = []
        if preparation["operation"] == "WRITE":
            unresolved = mode in {"unconfirmed", "scope_candidate"}
            return {
                "status": "resolved",
                "reference_results": [
                    {
                        "ref": "r0",
                        "status": "ambiguous" if unresolved else "resolved",
                        "member_ids": [] if unresolved else ["ada"],
                        "candidate_ids": ["ada"] if unresolved else [],
                    }
                ],
            }
        assert preparation["select_facts"] is True
        if "direct_atomic_note_ids" in preparation:
            assert preparation["direct_atomic_note_ids"] == ("ada",)
            return {
                "status": "resolved",
                "atomic_scope_confirmed": True,
                "fact_evidence": [
                    {
                        "note_id": "ada",
                        "revision": revision,
                        "source_hash": source_hash,
                        "atomic_facts": [
                            {"fact_locator": x, "text": y} for x, y in detail.atomic_facts
                        ],
                    }
                ],
            }
        if mode == "scope_candidate":
            assert "direct_atomic_note_ids" not in preparation
        return {
            "status": "fact_ambiguous" if mode == "ambiguous" else "resolved",
            "selected_facts": [] if mode == "ambiguous" else [target],
            "fact_evidence": [
                {
                    "note_id": "ada",
                    "revision": revision,
                    "source_hash": source_hash,
                    "atomic_facts": [
                        {"fact_locator": x, "text": y} for x, y in detail.atomic_facts
                    ],
                }
            ],
        }

    stages.atlas_recovery = atlas

    def circe(**kw):
        stages.calls.append("circe")
        if mode in {"note", "unconfirmed"}:
            return {
                "status": "plan",
                "actions": [
                    {"capability": "core_delete_note", "note_ids": ["ada"], "fact_targets": []}
                ],
                "explanation": "Note selected.",
            }
        if stages.calls.count("circe") == 1:
            return {
                "status": "needs_evidence",
                "actions": [
                    {
                        "capability": "atlas_atomic",
                        "instructions": ["Find exact fact."],
                        "note_ids": ["ada"],
                    }
                ],
                "explanation": "Need locator.",
            }
        assert kw["atlas_evidence"][-1]["output"]["fact_evidence"][0]["source_hash"] == source_hash
        if mode.startswith("direct"):
            facts = kw["atlas_evidence"][-1]["output"]["fact_evidence"][0]["atomic_facts"]
            assert len(facts) == len(detail.atomic_facts) and len(facts) > 1
            assert {row["fact_locator"] for row in facts} == {row[0] for row in detail.atomic_facts}
        if mode in {"direct_ambiguous", "ambiguous"}:
            return {
                "status": "clarify",
                "actions": [],
                "explanation": "Two occurrences remain possible.",
            }
        selected_target = (
            {"note_id": "ada", "fact_locator": "invented:999"}
            if mode == "direct_invented"
            else target
        )
        return {
            "status": "plan",
            "actions": [
                {
                    "capability": "core_delete_fact",
                    "note_ids": ["ada"],
                    "fact_targets": [selected_target],
                }
            ],
            "explanation": "Fact selected.",
        }

    stages.circe_after_atlas = circe

    def unexpected(*a):
        raise AssertionError("Deletion must not enter ordinary recording stages")

    stages.atlas_write_bindings = unexpected
    stages.polaris = unexpected
    stages.vesta_prepared = unexpected
    stages.nova_facts_prepared = unexpected
    planner = SequentialWritePlanner(stages, schema=schema, reference_time={})
    plan = planner.plan_prepared_unit(planner.prepare_request(message), 0)
    if mode in {"unconfirmed", "ambiguous", "direct_ambiguous"}:
        assert isinstance(plan, PlannerClarification)
        assert repository.read_text("people/ada.md") == before
        return
    if mode == "direct_invented":
        assert isinstance(plan, PlannerClarification)
        assert repository.read_text("people/ada.md") == before
        return
    assert isinstance(plan, RequestPlan) and len(plan.actions) == 1
    assert isinstance(plan.actions[0], DirectDeleteAction)
    assert plan.actions[0].note_id == "ada"
    if mode == "note":
        assert plan.actions[0].expected_revision is None and stages.calls.count("atlas-READ") == 0
    else:
        assert (
            plan.actions[0].fact_locator == locator
            and plan.actions[0].expected_source_hash == source_hash
        )
        assert stages.calls.count("atlas-READ") == 1
    if mode in {"stale", "direct_stale"}:
        repository.replace_text("people/ada.md", before + "\n")
        before += "\n"

    class Prepared:
        def plan(self, *a):
            return plan

    result = execute_request(
        message,
        planner=Prepared(),
        repository=repository,
        schema=schema,
        context_index=notes.context_index,
        semantic_index=object(),
        embedder=object(),
        contextual_reasoner=object(),
        actor="test",
        now=NOW,
        context_limit=10,
        request_id_factory=lambda: "circe-delete-test",
    )
    assert repository.read_text("people/source.md") == source_before
    if mode in {"stale", "direct_stale"}:
        assert result.status is ApplicationStatus.FAILED and not result.affected_stable_note_ids
        assert result.action_results[0].reason == "STALE_NOTE"
        assert repository.read_text("people/ada.md") == before
    else:
        assert result.status is ApplicationStatus.COMPLETED and result.affected_stable_note_ids == (
            "ada",
        )
        after = parse_note(repository.read_text("people/ada.md"))
        if mode == "note":
            assert result.action_results[0].unit_results[0].operation == "note_deleted"
            assert after.metadata["deleted"] is True and after.content == parse_note(before).content
        else:
            assert result.action_results[0].unit_results[0].operation == "fact_deleted"
            assert (
                "Ada works at Airbus." not in after.content and "Ada plays piano." in after.content
            )


def test_direct_delete_action_cannot_retire_managed_calendar_resource(tmp_path):
    """The chat mutation boundary preserves application-managed resource ownership."""
    from odyssey_core.request_planning import DirectDeleteAction
    from tests.core.test_context import calendar_day, write_note

    schema = json.loads(
        (
            Path(__file__).resolve().parents[2] / "tests/fixtures/odyssey-test-note-schema.json"
        ).read_text()
    )
    root = tmp_path / "vault"
    root.mkdir()
    date = "2026-11-14"
    path = calendar_day_path(date)
    fixture = calendar_day(date, "Existing calendar content.")
    write_note(root, path, fixture)
    repository = VaultRepository(root)
    before = repository.read_text(path)

    class Planner:
        def plan(self, *args):
            return RequestPlan((DirectDeleteAction(fixture.metadata["id"]),), ())

    result = execute_request(
        "Delete selected resource",
        planner=Planner(),
        repository=repository,
        schema=schema,
        context_index=object(),
        semantic_index=object(),
        embedder=object(),
        contextual_reasoner=object(),
        actor="test",
        now="2026-11-14T12:00:00+01:00",
        context_limit=10,
        request_id_factory=lambda: "managed-delete-test",
    )
    assert result.status == ApplicationStatus.FAILED
    assert result.action_results[0].reason == "MANAGED_RESOURCE"
    assert result.affected_stable_note_ids == () and repository.read_text(path) == before


def test_conversational_delete_cannot_retire_self_note(tmp_path):
    from odyssey_core.identity_boundary import SelfBindingRepository
    from odyssey_core.request_planning import DirectDeleteAction
    from tests.core.test_direct_note_mutations import NOW, build

    repository, notes, _, schema = build(tmp_path)
    state = tmp_path / "state"
    state.mkdir()
    bindings = SelfBindingRepository(state, repository, schema)
    bindings.bind("00000000-0000-4000-8000-000000000001", "ada")
    original = repository.read_text("people/ada.md")

    class Planner:
        def plan(self, *args):
            return RequestPlan((DirectDeleteAction("ada"),), ())

    result = execute_request(
        "Delete selected note",
        planner=Planner(),
        repository=repository,
        schema=schema,
        context_index=notes.context_index,
        semantic_index=object(),
        embedder=object(),
        contextual_reasoner=object(),
        actor="test",
        now=NOW,
        context_limit=10,
        self_binding_repository=bindings,
        request_id_factory=lambda: "self-delete-test",
    )
    assert result.status == ApplicationStatus.FAILED
    assert result.action_results[0].reason == "SELF_NOTE_PROTECTED"
    assert not result.affected_stable_note_ids and repository.read_text("people/ada.md") == original


@pytest.mark.parametrize(
    "mode",
    ["direct", "nova", "owner_not_mentioned", "unchanged", "stale", "new_raw_link", "unknown_ref"],
)
def test_circe_exact_replacement_uses_existing_reference_renderer(tmp_path, mode):
    """Existing F01 operation contract: exact selection, preparation and physical effects."""
    from odyssey_core.request_planning import DirectReplaceAction
    from tests.core.test_direct_note_mutations import NOW, build, mutation_tokens, write

    repository, notes, _, schema = build(tmp_path)
    write(repository.root, "people/other.md", "other", "Other", "Unrelated note.")
    original = repository.read_text("people/ada.md")
    other = repository.read_text("people/other.md")
    revision, source_hash = mutation_tokens(repository, "people/ada.md")
    detail = notes.detail("ada")
    target = {"note_id": "ada", "fact_locator": detail.atomic_facts[0][0]}
    message = "Replace the selected fact."
    unit = {"fact": "Old fact; corrected fact.", "instructions": [message]}
    stages = Stages()
    stages.context_index = notes.context_index
    stages.orfeo_unified = lambda *a: {
        "units": [unit],
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            }
        ],
        "explanation": "WRITE",
    }
    stages.luna = lambda *a: {
        "proposition": message,
        "references": [
            {"mention": "Ada", "description": "person", "self_claim": None},
            {"mention": "Other", "description": "person", "self_claim": None},
        ],
    }
    stages.kronos = lambda *a: {"expressions": []}

    def atlas(question, preparation):
        stages.calls.append("atlas-" + preparation["operation"])
        stages.last_atlas_evidence = []
        if preparation["operation"] == "WRITE":
            return {
                "status": "resolved",
                "reference_results": [
                    {"ref": "r0", "status": "resolved", "member_ids": ["ada"]},
                    {"ref": "r1", "status": "resolved", "member_ids": ["other"]},
                ],
            }
        assert preparation["select_facts"] is True
        if "direct_atomic_note_ids" in preparation:
            assert preparation["direct_atomic_note_ids"] == ("ada",)
            return {
                "status": "resolved",
                "atomic_scope_confirmed": True,
                "fact_evidence": [
                    {
                        "note_id": "ada",
                        "revision": revision,
                        "source_hash": source_hash,
                        "atomic_facts": [
                            {"fact_locator": locator, "text": text}
                            for locator, text in detail.atomic_facts
                        ],
                    }
                ],
            }
        return {
            "status": "resolved",
            "selected_facts": [target],
            "fact_evidence": [
                {
                    "note_id": "ada",
                    "revision": revision,
                    "source_hash": source_hash,
                    "atomic_facts": [
                        {"fact_locator": target["fact_locator"], "text": "Ada works at Airbus."}
                    ],
                }
            ],
        }

    stages.atlas_recovery = atlas
    rows = [
        {
            "ref": "r0",
            "state": "existing",
            "type": "person",
            "stable_id": "ada",
            "name": "Ada",
            "mention": "Ada",
        },
        {
            "ref": "r1",
            "state": "existing",
            "type": "person",
            "stable_id": "other",
            "name": "Other",
            "mention": "Other",
        },
    ]
    stages.atlas_write_bindings = lambda *a: rows[1:] if mode == "owner_not_mentioned" else rows

    def circe(**kw):
        stages.calls.append("circe")
        if stages.calls.count("circe") == 1:
            return {
                "status": "needs_evidence",
                "actions": [
                    {
                        "capability": "atlas_atomic",
                        "instructions": ["Find occurrence"],
                        "note_ids": ["ada"],
                    }
                ],
                "explanation": "Need locator.",
            }
        actions = (
            [{"capability": "nova", "instructions": ["Prepare only the resulting assertion."]}]
            if mode == "nova"
            else []
        ) + [{"capability": "core_replace_fact", "fact_targets": [target], "note_ids": ["ada"]}]
        text = {
            "nova": "Ada works with Other.",
            "unchanged": "Ada works at Airbus.",
            "new_raw_link": "Ada works with [[people/other|Other]].",
            "unknown_ref": "Ada works with {r42|Other}.",
        }.get(mode, "Ada works with {r1|Other}.")
        return {
            "status": "plan",
            "actions": actions,
            "replacement_fact": text,
            "explanation": "Selected replacement.",
        }

    stages.circe_after_atlas = circe

    def nova(hermes, supplied_unit, temporal, destination, bindings):
        stages.calls.append("nova")
        assert supplied_unit == {
            "fact": "Ada works with Other.",
            "instructions": ["Prepare only the resulting assertion."],
        }
        assert destination["destination"] == "r0"
        return {"fact": {"text": "Ada works with {r1|Other}."}, "clarification": None}

    stages.nova_facts_prepared = nova

    def unexpected(*args):
        raise AssertionError("No ordinary recording stages in an exact replacement")

    stages.polaris = unexpected
    stages.vesta_prepared = unexpected
    planner = SequentialWritePlanner(stages, schema=schema, reference_time={})
    plan = planner.plan_prepared_unit(planner.prepare_request(message), 0)
    assert (
        isinstance(plan, RequestPlan)
        and len(plan.actions) == 1
        and isinstance(plan.actions[0], DirectReplaceAction)
    )
    assert ("nova" in stages.calls) == (mode == "nova")
    assert stages.calls.count("atlas-READ") == 1
    if mode == "stale":
        original += "\nIntervening edit."
        repository.replace_text("people/ada.md", original)

    class Prepared:
        def plan(self, *a):
            return plan

    result = execute_request(
        message,
        planner=Prepared(),
        repository=repository,
        schema=schema,
        context_index=notes.context_index,
        semantic_index=object(),
        embedder=object(),
        contextual_reasoner=object(),
        actor="test",
        now=NOW,
        context_limit=10,
        request_id_factory=lambda: "replace-test",
    )
    assert repository.read_text("people/other.md") == other
    if mode in {"stale", "new_raw_link", "unknown_ref"}:
        assert result.status == ApplicationStatus.FAILED and not result.affected_stable_note_ids
        assert result.action_results[0].reason == (
            "STALE_NOTE" if mode == "stale" else "UNBOUND_REPLACEMENT_REFERENCE"
        )
        assert repository.read_text("people/ada.md") == original
    elif mode == "unchanged":
        assert result.status == ApplicationStatus.COMPLETED and not result.affected_stable_note_ids
        assert repository.read_text("people/ada.md") == original
    else:
        assert result.status == ApplicationStatus.COMPLETED and result.affected_stable_note_ids == (
            "ada",
        ), result
        assert result.action_results[0].unit_results[0].operation == "fact_replaced"
        assert parse_note(repository.read_text("people/ada.md")).content == parse_note(
            original
        ).content.replace("Ada works at Airbus.", "Ada works with [[people/other|Other]].")


def test_planner_and_core_execute_exact_atlas_grounded_fact_move(tmp_path):
    from odyssey_core.atomic_facts import parse_atomic_facts
    from odyssey_core.request_planning import DirectMoveAction
    from tests.core.test_direct_note_mutations import NOW, build, mutation_tokens, write

    repository, notes, _, schema = build(tmp_path)
    write(repository.root, "people/grace.md", "grace", "Grace", "Grace has unrelated content.")
    source_before = repository.read_text("people/ada.md")
    destination_before = repository.read_text("people/grace.md")
    source_note = parse_note(source_before)
    selected = parse_atomic_facts(source_note.content)[0]
    source_revision, source_hash = mutation_tokens(repository, "people/ada.md")
    unit = {"fact": None, "instructions": ["Move the selected fact to Grace."]}
    stages = Stages()
    stages.context_index = notes.context_index
    stages.orfeo_unified = lambda *a: {
        "units": [unit],
        "operations": [
            {
                "operation": "WRITE",
                "unit_index": 0,
                "depends_on": [],
                "requires_prior_result": False,
            }
        ],
        "explanation": "WRITE",
    }
    stages.luna = lambda *a: {
        "proposition": "Move fact.",
        "references": [
            {"mention": "Ada", "description": "person", "self_claim": None},
            {"mention": "Grace", "description": "person", "self_claim": None},
        ],
    }
    stages.kronos = lambda *a: {"expressions": []}

    def atlas(question, preparation):
        stages.last_atlas_evidence = []
        if preparation["operation"] == "WRITE":
            return {
                "status": "resolved",
                "reference_results": [
                    {"ref": "r0", "status": "resolved", "member_ids": ["ada"]},
                    {"ref": "r1", "status": "resolved", "member_ids": ["grace"]},
                ],
            }
        return {
            "status": "resolved",
            "selected_facts": [{"note_id": "ada", "fact_locator": selected.locator}],
            "fact_evidence": [
                {
                    "note_id": "ada",
                    "revision": source_revision,
                    "source_hash": source_hash,
                    "atomic_facts": [{"fact_locator": selected.locator, "text": selected.text}],
                }
            ],
        }

    stages.atlas_recovery = atlas

    def circe(**kwargs):
        if not any(row.get("tool_name") == "atlas_read_result" for row in kwargs["atlas_evidence"]):
            return {
                "status": "needs_evidence",
                "actions": [
                    {
                        "capability": "atlas_atomic",
                        "instructions": ["Select the exact fact."],
                        "note_ids": ["ada"],
                    }
                ],
                "explanation": "Need exact occurrence.",
            }
        return {
            "status": "plan",
            "actions": [
                {
                    "capability": "core_move_fact",
                    "note_ids": ["grace"],
                    "fact_targets": [{"note_id": "ada", "fact_locator": selected.locator}],
                    "instructions": [],
                }
            ],
            "explanation": "Exact move.",
        }

    stages.circe_after_atlas = circe
    planner = SequentialWritePlanner(stages, schema=schema, reference_time={})
    plan = planner.plan_prepared_unit(
        planner.prepare_request("Move the selected fact to Grace."), 0
    )
    assert (
        isinstance(plan, RequestPlan)
        and len(plan.actions) == 1
        and isinstance(plan.actions[0], DirectMoveAction)
    )

    class Prepared:
        def plan(self, *args):
            return plan

    result = execute_request(
        "Move the selected fact to Grace.",
        planner=Prepared(),
        repository=repository,
        schema=schema,
        context_index=notes.context_index,
        semantic_index=object(),
        embedder=object(),
        contextual_reasoner=object(),
        actor="test",
        now=NOW,
        context_limit=10,
        request_id_factory=lambda: "planner-move-test",
    )
    assert result.status == ApplicationStatus.COMPLETED
    assert result.affected_stable_note_ids == ("ada", "grace")
    source_after = parse_note(repository.read_text("people/ada.md")).content
    destination_after = parse_note(repository.read_text("people/grace.md")).content
    assert selected.text not in source_after and selected.text in destination_after
    assert (
        "Ada plays piano." in source_after and "Grace has unrelated content." in destination_after
    )
    assert destination_after.count(selected.text) == 1
    assert repository.read_text("people/ada.md") != source_before
    assert repository.read_text("people/grace.md") != destination_before


def test_support_preparation_only_calls_orfeo_and_preserves_its_unit():
    from odyssey_core.request_planning import GuideAction

    stages = Stages()
    stages.context_index = object()
    stages.orfeo_unified = lambda message, context: (
        stages.calls.append("orfeo")
        or {
            "units": [{"fact": None, "instructions": ["Explain Notes."]}],
            "operations": [
                {
                    "operation": "SUPPORT",
                    "unit_index": 0,
                    "depends_on": [],
                    "requires_prior_result": False,
                }
            ],
            "explanation": "Help.",
        }
    )
    planner = SequentialWritePlanner(
        stages,
        schema={"types": [{"id": "person", "properties": []}]},
        reference_time={"date": "2026-12-14", "time": "12:00:00", "timezone": "Europe/Paris"},
    )
    context = [{"role": "assistant", "text": "Welcome!"}]
    prepared = planner.prepare_request("Could you explain Notes please?", context)
    assert prepared["conversation_context"] == context
    assert prepared["interpretations"] == {}
    plan = planner.plan_prepared_unit(prepared, 0)
    assert isinstance(plan, RequestPlan)
    assert plan.actions == (GuideAction("Explain Notes."),)
    assert stages.calls == ["orfeo"]


@pytest.mark.parametrize(
    "existing,conditional,expected", [(False, True, 1), (True, True, 0), (True, False, 1)]
)
def test_scoped_nova_waits_for_bindings_and_preserves_conditional_owner(
    existing, conditional, expected
):
    stages = Stages()
    stages.atom = lambda message, context: {"units": [{"fact": message, "instructions": []}]}
    stages.orfeo = lambda *args: {"operation": "WRITE", "unit_index": 0}
    bindings = [
        {
            "ref": "r0",
            "state": "existing",
            "type": "person",
            "mention": "Ada",
            "name": "Ada",
            "stable_id": "ada-id",
        },
        {
            "ref": "r1",
            "state": "existing" if existing else "new",
            "type": "person",
            "mention": "Noa",
            "name": "Noa",
            **({"stable_id": "noa-id"} if existing else {}),
        },
    ]
    stages.atlas = lambda *args: stages.calls.append("atlas") or bindings
    stages.polaris = lambda *args: (
        stages.calls.append("polaris")
        or {
            "destination": "r0",
            "calendar_date": None,
            "additional_destinations": [],
            "additional_fact_scopes": [
                {
                    "assertion": "Noa also works with Ada.",
                    "destination": "r1",
                    "calendar_date": None,
                    "additional_destinations": [],
                    "only_if_new": conditional,
                }
            ],
        }
    )
    stages.vesta_prepared = lambda *args: {"properties": [], "search_criteria": []}

    def nova(*args):
        assert len(args) == 5
        assert "atlas" in stages.calls and args[4][1]["state"] == bindings[1]["state"]
        stages.calls.append("nova")
        return {
            "fact": {"text": "Ada knows {r1|Noa}."},
            "owner_facts": [],
            "clarification": None,
            "scoped_facts": []
            if existing and conditional
            else [
                {
                    "scope_index": 0,
                    "destination": "r1",
                    "text": "Works with {r0|Ada}.",
                    "self_role": "none",
                }
            ],
        }

    stages.nova_facts_prepared = nova
    planner = SequentialWritePlanner(
        stages,
        schema={"types": [{"id": "person", "properties": []}]},
        reference_time={"date": "2026-11-28", "time": "12:00:00", "timezone": "Europe/Paris"},
    )
    result = planner.plan("Ada knows Noa; Noa works with Ada.")
    assert len(result.actions) == 1
    assert stages.calls.count("nova") == 1
    assert len(result.actions[0].units[1].facts) == expected
    assert result.actions[0].units[0].facts == ("Ada knows {{ref:0}}.",)
