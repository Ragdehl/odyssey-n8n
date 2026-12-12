"""Offline paired Nova Facts + Vesta replay through the generic Core lowering boundary."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

from experiments.semantic_reference_lab import vesta_compact
from experiments.semantic_reference_lab.nova_v34_sequential_properties import OUT, prepared_cases
from odyssey_core.application import ApplicationStatus, execute_request
from odyssey_core.context import ContextFilter, ContextIndex
from odyssey_core.identity_boundary import AuthenticatedActorContext, SelfBindingRepository
from odyssey_core.materialization import WriterRequest
from odyssey_core.note_queries import NotesQueryService
from odyssey_core.notes import Note, parse_note, serialize_note
from odyssey_core.request_planning import PlannerClarification
from odyssey_core.storage import VaultRepository
from odyssey_core.temporal import calendar_day_path
from odyssey_core.write_pipeline import SequentialWritePlanner
from odyssey_core.write_proposals import lower_write_proposal
from odyssey_runtime import write_stages

_TEST_SCHEMA = json.loads(
    (
        Path(__file__).resolve().parents[2] / "tests/fixtures/odyssey-test-note-schema.json"
    ).read_text(encoding="utf-8")
)


def test_all_41_frozen_write_outputs_lower_without_cross_chain_substitution() -> None:
    cases = prepared_cases()
    facts_rows = {
        row["case_id"]: row
        for row in map(
            json.loads, (OUT / "vesta-facts-source.jsonl").read_text(encoding="utf-8").splitlines()
        )
    }
    properties = {}
    for path in sorted(vesta_compact.OUT.glob("vesta-compact-*.jsonl")):
        if path.name.endswith("preflight.jsonl"):
            continue
        for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
            if row["case_id"] in properties:
                raise AssertionError("duplicate frozen Vesta result")
            properties[row["case_id"]] = row
    assert len(cases) == len(facts_rows) == 41
    lowered = clarified = 0
    for case_id, case in cases.items():
        fact_row = facts_rows[case_id]
        fact_result = fact_row["parsed_json"]
        fixture_by_name = {
            str(entity["name"]).casefold(): entity for entity in case["fixture_entities"].values()
        }
        bindings = []
        for original in case["bindings"]:
            binding = dict(original)
            if binding["state"] in {"existing", "self"}:
                entity = fixture_by_name[binding["name"].casefold()]
                binding["stable_id"] = entity["id"]
            bindings.append(binding)
        props_row = properties.get(case_id)
        if fact_result.get("clarification") is None:
            assert props_row is not None
            assert props_row.get("facts_response_id") == fact_row.get("response_id")
        property_result = (
            props_row["parsed_json"]
            if props_row is not None
            else {"properties": [], "clarification": None}
        )
        result = lower_write_proposal(
            bindings=bindings,
            fact_result=fact_result,
            property_result=property_result,
            schema=case["schema"],
            occurrence_date=case["luna"].get("occurred_at"),
        )
        if fact_result.get("clarification") is not None:
            assert isinstance(result, PlannerClarification)
            clarified += 1
        else:
            assert not isinstance(result, PlannerClarification)
            lowered += 1
            assert len(result.actions) == 1
    assert (lowered, clarified) == (37, 4)


@dataclass
class _Planner:
    plan_value: object

    def plan(self, request: str, conversation_context=()):
        return self.plan_value


class _EmptyIndex:
    def find_candidates(self, *args, **kwargs):
        return ()


class _NoReasoner:
    def resolve(self, request):
        raise AssertionError(
            "frozen offline WRITE replay unexpectedly requested semantic resolution"
        )


class _AppendWriter:
    def write(self, request: WriterRequest):
        return {
            "operations": [
                {"op": "APPEND", "text": fact, "old": None, "new": None} for fact in request.facts
            ]
        }


class _FixedReadEmbedder:
    model_name = "tests/vesta-core-read"
    model_version = "1"

    def embed_documents(self, texts):
        return [[1.0, 0.0] for _ in texts]

    embed_queries = embed_documents


def test_vesta_confirmed_task_dependencies_lower_persist_and_read(tmp_path: Path) -> None:
    """Use production prepared Vesta with synthetic inputs, lowering, Core and READ."""
    schema = json.loads(json.dumps(_TEST_SCHEMA))
    task = {
        "id": "task",
        "name": "Task",
        "description": "Synthetic task fixture.",
        "properties": [
            {
                "id": "status",
                "value_type": "string",
                "required": False,
                "description": "Task status.",
                "constraints": {"enum": ["planned", "active", "done"]},
                "filterable": True,
            },
            {
                "id": "parent_task",
                "value_type": "note",
                "required": False,
                "description": "Parent task.",
                "constraints": {"target_types": ["task"]},
                "filterable": True,
            },
            {
                "id": "depends_on",
                "value_type": "array[note]",
                "required": False,
                "description": "Dependencies.",
                "constraints": {"target_types": ["task"], "unique_items": True},
                "filterable": True,
            },
        ],
    }
    schema["types"].append(task)
    message = "La tarea A depende de B y C y conserva D"
    hermes = {
        "proposition": message,
        "references": [
            {"mention": name, "description": f"La tarea {name}", "self_claim": None}
            for name in ("A", "B", "C", "D")
        ],
        "explanation": "Synthetic reference fixture.",
    }
    atenea = {
        "classifications": [{"reference_index": index, "types": ["task"]} for index in range(4)],
        "explanation": "Synthetic task classifications.",
    }
    vault_path = tmp_path / "vault"
    vault_path.mkdir()
    (vault_path / "tasks").mkdir()
    repository = VaultRepository(vault_path)
    metadata_rows = {
        "task-a": {"status": "planned", "parent_task": "task-b", "depends_on": ["task-d"]},
        "task-b": {"status": "active"},
        "task-c": {"status": "done"},
        "task-d": {},
    }
    bindings = []
    for index, (note_id, name) in enumerate(
        (("task-a", "Tarea A"), ("task-b", "Tarea B"), ("task-c", "Tarea C"), ("task-d", "Tarea D"))
    ):
        metadata = {
            "id": note_id,
            "name": name,
            "type": "task",
            "created_at": "2026-12-11T00:00:00Z",
            "updated_at": "2026-12-11T00:00:00Z",
            "created_by": {"human": None, "app": "test"},
            "updated_by": {"human": None, "app": "test"},
            "revision": 1,
            "schema_version": schema["schema_version"],
            "aliases": [],
            "tags": [],
            **metadata_rows[note_id],
        }
        path = f"tasks/{note_id}.md"
        repository.create_text(path, serialize_note(Note(metadata, "")))
        bindings.append(
            {
                "ref": f"r{index}",
                "state": "existing",
                "type": "task",
                "name": name,
                "mention": name,
                "stable_id": note_id,
            }
        )

    facts = {
        "fact": {
            "destination": "r0",
            "text": "La tarea {r0|A} depende de {r1|B} y {r2|C} y conserva {r3|D}.",
        },
        "clarification": None,
        "explanation": "A, B y C son identidades confirmadas.",
    }
    provider_output = {
        "properties": [
            {"target_ref": "r0", "field": "depends_on", "op": "add_member", "value": "r1"},
            {"target_ref": "r0", "field": "depends_on", "op": "add_member", "value": "r2"},
        ],
        "explanation": "Las dos tareas mencionadas son dependencias confirmadas.",
    }
    adapter = object.__new__(write_stages.GuardedWriteStageAdapters)
    adapter.schema = schema
    adapter.repository = repository
    adapter.last_usage = None
    observed = {}

    def fake_call(stage, payload):
        observed.update(stage=stage, payload=payload)
        return SimpleNamespace(output_text=json.dumps(provider_output), usage=None)

    adapter._call = fake_call
    vesta_result = adapter.vesta_prepared(
        hermes,
        {"fact": message, "instructions": []},
        atenea,
        message,
        None,
        "WRITE",
        bindings,
    )
    assert observed["stage"] == "vesta_properties"
    payload = observed["payload"]
    assert payload["text"]["format"]["schema"]["properties"]["properties"]["items"]["anyOf"]
    assert payload["input"]
    active_prompt = (
        Path(write_stages.__file__).resolve().parents[1] / "odyssey_runtime/prompts/vesta-write.txt"
    )
    assert active_prompt.is_file()
    assert payload["instructions"] == active_prompt.read_text(encoding="utf-8")
    property_alternatives = payload["text"]["format"]["schema"]["properties"]["properties"][
        "items"
    ]["anyOf"]
    dependency_variant = next(
        (
            variant
            for variant in property_alternatives
            if variant["properties"]["target_ref"].get("enum") == ["r0"]
            and variant["properties"]["field"].get("enum") == ["depends_on"]
            and "add_member" in variant["properties"]["op"].get("enum", [])
        ),
        None,
    )
    assert dependency_variant is not None
    assert dependency_variant["properties"]["value"]["enum"] == ["r0", "r1", "r2", "r3"]
    assert dependency_variant["properties"]["op"]["enum"] == ["add_member", "remove_member"]
    status_variant = next(
        variant
        for variant in property_alternatives
        if variant["properties"]["target_ref"].get("enum") == ["r0"]
        and variant["properties"]["field"].get("enum") == ["status"]
        and "set" in variant["properties"]["op"].get("enum", [])
    )
    assert {"type": "string", "enum": ["planned", "active", "done"]} in status_variant[
        "properties"
    ]["value"]["anyOf"]
    parent_variant = next(
        variant
        for variant in property_alternatives
        if variant["properties"]["target_ref"].get("enum") == ["r0"]
        and variant["properties"]["field"].get("enum") == ["parent_task"]
        and "set" in variant["properties"]["op"].get("enum", [])
    )
    assert {"type": "string", "enum": ["r0", "r1", "r2", "r3"]} in parent_variant["properties"][
        "value"
    ]["anyOf"]
    assert all("uniqueItems" not in json.dumps(variant) for variant in property_alternatives)
    plan = lower_write_proposal(
        bindings=bindings,
        fact_result=facts,
        property_result=vesta_result,
        schema=schema,
        occurrence_date=None,
    )
    assert not isinstance(plan, PlannerClarification)

    result = execute_request(
        message,
        planner=_Planner(plan),
        repository=repository,
        schema=schema,
        context_index=object(),
        semantic_index=_EmptyIndex(),
        embedder=object(),
        contextual_reasoner=_NoReasoner(),
        actor="synthetic-test",
        now="2026-12-11T12:00:00Z",
        context_limit=10,
        writer=_AppendWriter(),
        request_id_factory=lambda: "task-dependencies",
    )
    assert result.status is ApplicationStatus.COMPLETED
    assert result.affected_stable_note_ids

    context = ContextIndex(tmp_path / "runtime" / "context.sqlite3")
    context.rebuild(repository, schema, _FixedReadEmbedder())
    read = NotesQueryService(repository, schema, context)
    assert [
        item.id
        for item in read.query(
            mode="feed",
            filters=[
                ContextFilter("type", "eq", "task"),
                ContextFilter("depends_on", "contains", "task-c"),
            ],
        ).items
    ] == ["task-a"]
    assert [
        item.id
        for item in read.query(
            mode="feed",
            filters=[
                ContextFilter("type", "eq", "task"),
                ContextFilter("parent_task", "eq", "task-b"),
            ],
        ).items
    ] == ["task-a"]
    assert [
        item.id
        for item in read.query(
            mode="feed",
            filters=[ContextFilter("type", "eq", "task"), ContextFilter("status", "eq", "planned")],
        ).items
    ] == ["task-a"]
    detail = read.detail("task-a")
    assert detail.note.properties["depends_on"] == ["task-d", "task-b", "task-c"]
    assert detail.note.properties["parent_task"] == "task-b"
    assert detail.note.properties["status"] == "planned"
    assert "depende de" in repository.read_text("tasks/task-a.md")


def test_41_frozen_write_pairs_materialize_in_isolated_synthetic_vaults(tmp_path) -> None:
    """Exercise paired frozen proposals through Core, Markdown persistence and rollback boundary."""
    cases = prepared_cases()
    facts_rows = {
        row["case_id"]: row
        for row in map(
            json.loads, (OUT / "vesta-facts-source.jsonl").read_text(encoding="utf-8").splitlines()
        )
    }
    property_rows = {}
    for path in sorted(vesta_compact.OUT.glob("vesta-compact-*.jsonl")):
        if path.name.endswith("preflight.jsonl"):
            continue
        for row in map(json.loads, path.read_text(encoding="utf-8").splitlines()):
            if row["case_id"] in property_rows:
                raise AssertionError("duplicate frozen Vesta result")
            property_rows[row["case_id"]] = row

    for case_id, case in cases.items():
        fact_output = facts_rows[case_id]["parsed_json"]
        if fact_output.get("clarification") is not None:
            vault_path = tmp_path / case_id
            vault_path.mkdir()
            repository = VaultRepository(vault_path)
            schema = {**case["schema"], "metadata_fields": _TEST_SCHEMA["metadata_fields"]}
            result = execute_request(
                case["message"],
                planner=_Planner(PlannerClarification("WRITE_CLARIFICATION")),
                repository=repository,
                schema=schema,
                context_index=object(),
                semantic_index=_EmptyIndex(),
                embedder=object(),
                contextual_reasoner=_NoReasoner(),
                actor="offline-write-replay",
                now="2026-11-28T12:00:00+01:00",
                context_limit=10,
                writer=_AppendWriter(),
                request_id_factory=lambda case_id=case_id: f"offline-{case_id}",
            )
            assert result.status is ApplicationStatus.NEEDS_ATTENTION
            assert repository.list_markdown_paths() == []
            continue
        vault_path = tmp_path / case_id
        vault_path.mkdir()
        state_path = vault_path / ".state"
        state_path.mkdir()
        repository = VaultRepository(vault_path)
        schema = {**case["schema"], "metadata_fields": _TEST_SCHEMA["metadata_fields"]}
        fixture_by_name = {
            str(entity["name"]).casefold(): entity for entity in case["fixture_entities"].values()
        }
        declared_types = {row["id"] for row in schema["types"]}
        for entity in case["fixture_entities"].values():
            entity_type = entity["type"]
            if entity_type not in declared_types:
                continue
            directory = vault_path / entity_type
            directory.mkdir(exist_ok=True)
            relative = f"{entity_type}/{entity['id']}.md"
            repository.create_text(relative, serialize_note(Note(entity["metadata"], "")))

        bindings = []
        for original in case["bindings"]:
            binding = dict(original)
            if binding["state"] in {"existing", "self"}:
                binding["stable_id"] = fixture_by_name[binding["name"].casefold()]["id"]
            bindings.append(binding)
        props = property_rows[case_id]["parsed_json"]
        assert property_rows[case_id].get("facts_response_id") == facts_rows[case_id].get(
            "response_id"
        )
        plan = lower_write_proposal(
            bindings=bindings,
            fact_result=fact_output,
            property_result=props,
            schema=schema,
            occurrence_date=case["luna"].get("occurred_at"),
        )
        self_bindings = SelfBindingRepository(state_path, repository, schema)
        user_id = "10000000-0000-4000-8000-000000000001"
        self_name = next((b["name"] for b in bindings if b["state"] == "self"), None)
        if self_name is not None:
            self_bindings.bind(user_id, fixture_by_name[self_name.casefold()]["id"])
        actor = AuthenticatedActorContext(user_id) if self_name is not None else None
        result = execute_request(
            case["message"],
            planner=_Planner(plan),
            repository=repository,
            schema=schema,
            context_index=object(),
            semantic_index=_EmptyIndex(),
            embedder=object(),
            contextual_reasoner=_NoReasoner(),
            actor="offline-write-replay",
            now="2026-11-28T12:00:00+01:00",
            context_limit=10,
            writer=_AppendWriter(),
            request_id_factory=lambda case_id=case_id: f"offline-{case_id}",
            authenticated_actor=actor,
            self_binding_repository=self_bindings if actor is not None else None,
        )
        assert result.status is ApplicationStatus.COMPLETED, (
            case_id,
            result.status,
            result.action_results,
            result.action_results[0].reason if result.action_results else None,
            result.action_results[0].unit_results if result.action_results else (),
        )
        assert result.affected_stable_note_ids
        action = plan.actions[0]
        unit_results = result.action_results[0].unit_results
        markdown = {path: repository.read_text(path) for path in repository.list_markdown_paths()}
        for source_index, unit in enumerate(action.units):
            if not unit.references:
                continue
            source_id = unit_results[source_index].stable_note_id
            assert source_id is not None
            source_markdown = next(raw for raw in markdown.values() if f'id: "{source_id}"' in raw)
            for reference in unit.references:
                target_id = unit_results[reference.target_index].stable_note_id
                assert target_id is not None
                if target_id == source_id:
                    continue
                target_path = next(
                    path for path, raw in markdown.items() if f'id: "{target_id}"' in raw
                )
                link = f"[[{target_path.removesuffix('.md')}|{reference.mention}]]"
                assert link in source_markdown
                assert any(link in raw for raw in markdown.values())
        expected_fact_count = sum(len(unit.facts) for unit in action.units)
        request_marker = f"request=offline-{case_id} ordinal="
        assert sum(raw.count(request_marker) for raw in markdown.values()) == expected_fact_count
        for change in props["properties"]:
            target_index = next(
                index
                for index, binding in enumerate(bindings)
                if binding["ref"] == change["target_ref"]
            )
            target_id = unit_results[target_index].stable_note_id
            assert target_id is not None
            target_note = next(
                parse_note(raw)
                for raw in markdown.values()
                if parse_note(raw).metadata["id"] == target_id
            )
            if change["op"] == "set":
                assert target_note.metadata[change["field"]] == change["value"]
            else:
                assert change["field"] not in target_note.metadata


def test_kronos_opt_in_replays_existing_partial_corrected_and_exact_dates_physically(
    tmp_path,
) -> None:
    """Replay existing cases with recorded Kronos outputs; all model results are offline doubles."""
    cases = prepared_cases()
    facts_rows = {
        row["case_id"]: row
        for row in map(json.loads, (OUT / "vesta-facts-source.jsonl").read_text().splitlines())
    }
    properties = {}
    for path in sorted(vesta_compact.OUT.glob("vesta-compact-*.jsonl")):
        if path.name.endswith("preflight.jsonl"):
            continue
        for row in map(json.loads, path.read_text().splitlines()):
            properties[row["case_id"]] = row
    kronos_rows = {
        row["case_id"]: row
        for row in map(
            json.loads,
            (
                Path(__file__).resolve().parents[2]
                / "docs/experiments/results/kronos-compact-20261129/responses.jsonl"
            )
            .read_text()
            .splitlines(),
        )
    }
    # These dates are offline composition fixtures, not Nova provider outputs. N12 has
    # partial year precision and stays on its existing entity owner; H11 selects the
    # corrected Jan 11 expression rather than the earlier unnormalizable day-8 expression.
    calendar_dates = {"N12": None, "N24": "2024-06-12", "H11": "2025-01-11"}

    class ReplayStages:
        def __init__(self, case, bindings, fact_output, property_output):
            self.case = case
            self.bindings = bindings
            self.fact_output = fact_output
            self.property_output = property_output
            self.calls = []
            self.nova_temporal = None
            self.vesta_temporal = None

        def luna(self, message, conversation_context=(), reference_time=None):
            self.calls.append("luna")
            assert message == self.case["message"]
            return self.case["luna"]

        def atlas(self, luna, message):
            self.calls.append("atlas")
            return self.bindings

        def gaia(self, luna, bindings):
            raise AssertionError("case has no unresolved reference")

        def nova_facts_kronos(self, luna, bindings, unbound_mentions, message, temporal):
            self.calls.append("nova_facts")
            self.nova_temporal = temporal
            return self.fact_output

        def vesta_properties_kronos(
            self, luna, bindings, unbound_mentions, facts, message, temporal
        ):
            self.calls.append("vesta_properties")
            self.vesta_temporal = temporal
            return self.property_output

    class EmptyIndex:
        def find_candidates(self, *args, **kwargs):
            return ()

    for case_id in ("N12", "N24", "H11"):
        case = cases[case_id]
        temporal_row = kronos_rows[case_id]
        assert temporal_row["outcome"] == "json_response"
        temporal = temporal_row["parsed_json"]
        nova_source = facts_rows[case_id]["parsed_json"]
        nova_fact = dict(nova_source)
        nova_fact.pop("explanation", None)
        nova_fact["calendar_date"] = calendar_dates[case_id]
        property_result = dict(properties[case_id]["parsed_json"])
        property_result.pop("explanation", None)

        fixture_by_name = {
            str(entity["name"]).casefold(): entity for entity in case["fixture_entities"].values()
        }
        bindings = []
        for original in case["bindings"]:
            binding = dict(original)
            if binding["state"] in {"existing", "self"}:
                binding["stable_id"] = fixture_by_name[binding["name"].casefold()]["id"]
            bindings.append(binding)

        vault_path = tmp_path / case_id
        vault_path.mkdir()
        (vault_path / ".state").mkdir()
        repository = VaultRepository(vault_path)
        schema = {**case["schema"], "metadata_fields": _TEST_SCHEMA["metadata_fields"]}
        declared_types = {row["id"] for row in schema["types"]}
        for entity in case["fixture_entities"].values():
            if entity["type"] not in declared_types:
                continue
            directory = vault_path / entity["type"]
            directory.mkdir(exist_ok=True)
            repository.create_text(
                f"{entity['type']}/{entity['id']}.md",
                serialize_note(Note(entity["metadata"], "")),
            )

        stages = ReplayStages(case, bindings, nova_fact, property_result)
        planner = SequentialWritePlanner(
            stages,
            schema=schema,
            reference_time={"date": "2026-11-14", "time": "12:00:00", "timezone": "Europe/Paris"},
            kronos_write_opt_in=True,
        )
        plan = planner.plan(case["message"], temporal_interpretation=temporal)
        assert stages.calls == ["luna", "atlas", "nova_facts", "vesta_properties"]
        assert stages.nova_temporal == temporal
        assert stages.vesta_temporal == temporal
        lowered_dates = [
            unit.occurrence_date
            for action in plan.actions
            for unit in action.units
            if unit.occurrence_date is not None
        ]
        assert lowered_dates == (
            [] if calendar_dates[case_id] is None else [calendar_dates[case_id]]
        )
        result = execute_request(
            case["message"],
            planner=_Planner(plan),
            repository=repository,
            schema=schema,
            context_index=object(),
            semantic_index=EmptyIndex(),
            embedder=object(),
            contextual_reasoner=_NoReasoner(),
            actor="offline-kronos-write",
            now="2026-11-28T12:00:00+01:00",
            context_limit=10,
            writer=_AppendWriter(),
            request_id_factory=lambda case_id=case_id: f"offline-kronos-{case_id}",
        )
        assert result.status is ApplicationStatus.COMPLETED, (case_id, result)
        first_markdown = {
            path: repository.read_text(path) for path in repository.list_markdown_paths()
        }
        replay = execute_request(
            case["message"],
            planner=_Planner(plan),
            repository=repository,
            schema=schema,
            context_index=object(),
            semantic_index=EmptyIndex(),
            embedder=object(),
            contextual_reasoner=_NoReasoner(),
            actor="offline-kronos-write",
            now="2026-11-28T12:00:00+01:00",
            context_limit=10,
            writer=_AppendWriter(),
            request_id_factory=lambda case_id=case_id: f"offline-kronos-{case_id}",
        )
        assert replay.status is ApplicationStatus.COMPLETED, (case_id, replay)
        replayed_markdown = {
            path: repository.read_text(path) for path in repository.list_markdown_paths()
        }
        assert replayed_markdown == first_markdown, case_id
        if calendar_dates[case_id] is None:
            assert not any(
                parse_note(raw).metadata["type"] == "calendar_day"
                for raw in replayed_markdown.values()
            ), case_id
            owner_ref = nova_fact["fact"]["destination"]
            owner_id = next(b["stable_id"] for b in bindings if b["ref"] == owner_ref)
            owner_note = next(
                parse_note(raw)
                for raw in replayed_markdown.values()
                if parse_note(raw).metadata["id"] == owner_id
            )
            assert case["message"] in owner_note.content or "2023" in owner_note.content
        else:
            day_path = calendar_day_path(calendar_dates[case_id])
            day_note = parse_note(repository.read_text(day_path))
            assert day_note.metadata["type"] == "calendar_day", case_id
            assert case["message"] not in day_note.content
            assert (
                sum(1 for raw in day_note.content.splitlines() if "request=offline-kronos-" in raw)
                == 1
            )
