"""No-provider tests for one durable, guarded conversation clarification."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace

import odyssey_core.application as core_application
from odyssey_core.application import (
    ActionResult,
    ActionStatus,
    ApplicationResult,
    ApplicationStatus,
    PendingWorkStatus,
    UnitResult,
    UnitStatus,
)
from odyssey_core.atomic_facts import render_atomic_facts
from odyssey_core.clarification import (
    ClarificationOption,
    LocalClarificationStore,
    PendingClarification,
)
from odyssey_core.clarification_presentation import (
    ClarificationCandidateEvidence,
    ClarificationPresentation,
)
from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore
from odyssey_core.notes import Note, serialize_note
from odyssey_core.pending_work import PendingWorkRepository
from odyssey_core.request_planning import (
    KnowledgeUnit,
    RelationalReference,
    RequestPlan,
    RetrieveAction,
    SelectionCriteria,
    WriteAction,
)
from odyssey_core.semantic_sets import SetEvidenceSelection, SetMemberOccurrence
from odyssey_core.storage import VaultRepository
from odyssey_runtime.composition import (
    RuntimeComposition,
    _ambiguous_reference_candidates,
    _ambiguous_write_candidates,
)

ROOT = Path(__file__).resolve().parents[2]
ACTOR = AuthenticatedActorContext("11111111-1111-4111-8111-111111111111")
OPTIONS = (
    ClarificationOption("marta-1", "Marta in Lyon"),
    ClarificationOption("marta-2", "Marta in Madrid"),
)


def test_ambiguous_target_can_resume_after_completed_reference_lookup() -> None:
    """A completed identity lookup is safe support for one unresolved write target."""
    action = {
        "units": [
            {
                "intent": "record",
                "facts": ["Approved {{ref:0}}."],
                "properties": [],
                "tag_changes": [],
                "references": [{"target_index": 1}],
            },
            {
                "intent": "record",
                "facts": [],
                "properties": [],
                "tag_changes": [],
                "references": [],
            },
        ]
    }
    execution = {
        "unit_results": [
            {
                "status": "deferred",
                "reason": "ambiguous_existing_target",
                "candidates": ["ines-a", "ines-b"],
            },
            {"status": "succeeded", "operation": "REFERENCE_BOUND"},
        ]
    }
    assert _ambiguous_write_candidates(action, execution) == (0, ("ines-a", "ines-b"))

    action["units"][1]["facts"] = ["An unrelated write."]
    assert _ambiguous_write_candidates(action, execution) is None


def test_ambiguous_reference_can_resume_without_partial_mutation() -> None:
    action = {
        "units": [
            {
                "intent": "record",
                "facts": ["Located {{ref:0}}."],
                "properties": [],
                "tag_changes": [],
                "references": [{"target_index": 1}],
            },
            {
                "intent": "record",
                "facts": [],
                "properties": [],
                "tag_changes": [],
                "references": [],
            },
        ]
    }
    execution = {
        "unit_results": [
            {"status": "deferred", "reason": "DEPENDENCY_FAILED"},
            {
                "status": "deferred",
                "reason": "ambiguous_existing_reference",
                "candidates": ["prisma-project", "prisma-place"],
            },
        ]
    }
    assert _ambiguous_reference_candidates(action, execution) == (
        1,
        ("prisma-project", "prisma-place"),
    )
    action["units"][0]["facts"] = []
    action["units"][0]["references"] = []
    execution["unit_results"][0] = {"status": "succeeded", "operation": "UPDATED"}
    assert _ambiguous_reference_candidates(action, execution) is None


class FixedClassifier:
    """Return a test-supplied bounded decision without interpreting reply text."""

    def __init__(self, decision: str) -> None:
        self.decision = decision

    def classify(self, reply, original_request, options):
        return self.decision


def _pending_runtime(
    tmp_path: Path,
    core_execute: object,
    classifier: object = None,
    *,
    continuation_enabled: bool = True,
):
    """Build only local pending-work and conversation fixtures, with no provider dependency."""
    pending_root = tmp_path / "pending"
    pending_root.mkdir()
    pending_repo = PendingWorkRepository(pending_root)
    original = "Remember that Marta visited Lyon."
    action = WriteAction(
        (
            KnowledgeUnit(
                SelectionCriteria("Marta", "Marta in Lyon", "person", (), None),
                "amend",
                (),
                (),
                ("Marta visited Lyon.",),
                (),
            ),
        )
    )
    original_result = ApplicationResult(
        "request-original",
        ApplicationStatus.NEEDS_ATTENTION,
        (
            ActionResult(
                0,
                "write",
                ActionStatus.DEFERRED,
                unit_results=(
                    UnitResult(
                        0,
                        UnitStatus.DEFERRED,
                        reason="ambiguous_existing_target",
                        candidates=("marta-1", "marta-2"),
                    ),
                ),
            ),
        ),
        (),
    )
    pending_repo.record(
        user_request=original,
        plan=RequestPlan((action,), ()),
        result=original_result,
        created_at="2026-09-26T10:00:00Z",
    )
    resolver = ConversationRootResolver(tmp_path / "state")
    store = LocalClarificationStore(resolver.resolve(ACTOR.stable_user_id), "main")
    store.replace(
        PendingClarification(
            original,
            "request-original",
            "request-original",
            OPTIONS,
            ("a" * 64, "b" * 64),
        )
    )
    runtime = RuntimeComposition(
        core_execute=core_execute,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
        pending_recorder=pending_repo,
        canonical_schema=json.loads((ROOT / "config/note-schema.json").read_text()),
        clarification_classifier=classifier,
        clarification_continuation_enabled=continuation_enabled,
    )
    return runtime, store


def _completed(request_id: str) -> ApplicationResult:
    """Return one non-mutating completed result from the injected Core seam."""
    return ApplicationResult(request_id, ApplicationStatus.COMPLETED, (), ())


def test_new_request_supersedes_pending_without_cancel_step(tmp_path: Path) -> None:
    """A bounded NEW_REQUEST classification clears state then runs the current text normally."""
    calls = []

    class Classifier:
        """Use an injected deterministic classification, not a live provider."""

        def classify(self, reply, original_request, options):
            """Identify a clearly unrelated request within the allowed result vocabulary."""
            assert original_request == "Remember that Marta visited Lyon."
            return "NEW_REQUEST"

    def core(request, request_id, actor, conversation_id):
        calls.append(request)
        return _completed(request_id)

    runtime, state = _pending_runtime(tmp_path, core, Classifier())
    response = runtime.execute_product("Where is my bike?", "delivery-new", "main", ACTOR)
    assert response["product_outcome"] == "ANSWER"
    assert calls == ["Where is my bike?"]
    assert state.read() is None



def test_pending_reply_reenters_core_as_a_normal_request(tmp_path: Path) -> None:
    """A same-thread reply is replanned; no bounded classifier or saved plan is used."""
    calls = []

    def core(request, request_id, actor, conversation_id, *args):
        calls.append((request, args))
        return _completed(request_id)

    class Classifier:
        def classify(self, *args):
            raise AssertionError("Orfeo should receive the reply directly")

    runtime, state = _pending_runtime(tmp_path, core, Classifier())
    reply = "La segunda persona."
    response = runtime.execute_product(reply, "delivery-normal-replan", "main", ACTOR)

    assert response["product_outcome"] == "ANSWER"
    assert calls == [(reply, ())]
    assert state.read() is None

def test_ambiguous_ordinary_write_requests_clarification_without_continuation(
    tmp_path: Path,
) -> None:
    """An ambiguous ordinary write requests clarification without continuation state."""
    vault = tmp_path / "vault"
    vault.mkdir()
    for note_id, name in (("marta-1", "Marta in Lyon"), ("marta-2", "Marta in Madrid")):
        note = Note(
            {
                "id": note_id,
                "name": name,
                "type": "person",
                "created_at": "2026-09-26T10:00:00Z",
                "updated_at": "2026-09-26T10:00:00Z",
                "created_by": {"human": None, "app": "test"},
                "updated_by": {"human": None, "app": "test"},
                "revision": 1,
                "schema_version": 3,
            },
            "Known grounded fact.",
        )
        (vault / f"{note_id}.md").write_text(serialize_note(note), encoding="utf-8")

    class Notes:
        """Expose only bounded current labels from the synthetic canonical Notes."""

        def detail(self, note_id):
            """Return the exact displayed label for one supplied ID."""
            label = dict((item.id, item.label) for item in OPTIONS)[note_id]
            return SimpleNamespace(note=SimpleNamespace(id=note_id, name=label))

    runtime, state = _pending_runtime(
        tmp_path,
        lambda *args: (_ for _ in ()).throw(AssertionError("not used")),
        continuation_enabled=False,
    )
    state.clear()
    runtime.vault_repository = VaultRepository(vault)
    runtime.notes_service = Notes()
    result = ApplicationResult(
        "request-original",
        ApplicationStatus.NEEDS_ATTENTION,
        (
            ActionResult(
                0,
                "write",
                ActionStatus.DEFERRED,
                unit_results=(
                    UnitResult(
                        0,
                        UnitStatus.DEFERRED,
                        reason="ambiguous_existing_target",
                        candidates=("marta-1", "marta-2"),
                    ),
                ),
            ),
        ),
        (),
        pending_work=PendingWorkStatus(required=True, persisted=True, record_id="request-original"),
    )
    runtime.core_execute = lambda *args: result
    response = runtime.execute_product(
        "Remember that Marta visited Lyon.", "request-original", "main", ACTOR
    )
    assert response["product_outcome"] == "CLARIFY"
    assert state.read() is None


def test_runtime_projects_all_core_clarification_options_without_retrieval_metadata() -> None:
    """Expose canonical option fields without retrieval rank or model rationale."""
    presentation = ClarificationPresentation(
        "mi descendiente",
        (
            ClarificationCandidateEvidence("cloe", "Cloe", "person", "Mis hijos son Cloe y Bruno."),
            ClarificationCandidateEvidence(
                "bruno", "Bruno", "person", "Mis hijos son Cloe y Bruno."
            ),
            ClarificationCandidateEvidence("marc", "Marc", "person", "Mis hijos son Cloe y Bruno."),
            ClarificationCandidateEvidence("noa", "Noa", "person", "Mis hijos son Cloe y Bruno."),
            ClarificationCandidateEvidence("luis", "Luis", "person", "Mis hijos son Cloe y Bruno."),
        ),
    )
    result = ApplicationResult(
        "relational-rich",
        ApplicationStatus.NEEDS_ATTENTION,
        (
            ActionResult(
                0,
                "write",
                ActionStatus.DEFERRED,
                reason="relational_evidence_ambiguous",
                candidate_note_ids=("cloe", "bruno", "marc", "noa", "luis"),
                clarification=presentation,
            ),
        ),
        (),
    )

    view = RuntimeComposition(
        core_execute=lambda *args: result, refresh_indexes=lambda: None
    )._clarification_view(result)

    assert view == {
        "request_id": "relational-rich",
        "reason": "AMBIGUOUS_REFERENCE",
        "requested_reference": "mi descendiente",
        "options": [
            {
                "id": "cloe",
                "label": "Cloe",
                "note_type": "person",
                "evidence": "Mis hijos son Cloe y Bruno.",
            },
            {
                "id": "bruno",
                "label": "Bruno",
                "note_type": "person",
                "evidence": "Mis hijos son Cloe y Bruno.",
            },
            {
                "id": "marc",
                "label": "Marc",
                "note_type": "person",
                "evidence": "Mis hijos son Cloe y Bruno.",
            },
            {
                "id": "noa",
                "label": "Noa",
                "note_type": "person",
                "evidence": "Mis hijos son Cloe y Bruno.",
            },
            {
                "id": "luis",
                "label": "Luis",
                "note_type": "person",
                "evidence": "Mis hijos son Cloe y Bruno.",
            },
        ],
        "pending_record_id": None,
    }


def test_relational_read_pending_keeps_source_guard_in_version_two_state(tmp_path: Path) -> None:
    """Reuse the existing store while binding a relational identity choice to source evidence."""
    pending_root = tmp_path / "pending"
    pending_root.mkdir()
    pending_repo = PendingWorkRepository(pending_root)
    original = "¿Quién es mi hijo?"
    action = RetrieveAction(
        SelectionCriteria(
            None,
            original,
            "person",
            (),
            None,
            relational_reference=RelationalReference("mi hijo", "self", None, "one"),
        )
    )
    source_guard = "c" * 64
    initial = ApplicationResult(
        "relational-original",
        ApplicationStatus.NEEDS_ATTENTION,
        (
            ActionResult(
                0,
                "retrieve",
                ActionStatus.DEFERRED,
                reason="relational_singular_ambiguous",
                candidate_note_ids=("marta-1", "marta-2"),
                relational_evidence_guard=source_guard,
            ),
        ),
        (),
    )
    pending_repo.record(
        user_request=original,
        plan=RequestPlan((action,), ()),
        result=initial,
        created_at="2026-09-26T10:00:00Z",
    )
    vault = tmp_path / "vault"
    vault.mkdir()
    for note_id, name in (("marta-1", "Cloe"), ("marta-2", "Bruno")):
        (vault / f"{note_id}.md").write_text(
            serialize_note(
                Note(
                    {
                        "id": note_id,
                        "name": name,
                        "type": "person",
                        "created_at": "2026-09-26T10:00:00Z",
                        "updated_at": "2026-09-26T10:00:00Z",
                        "created_by": {"human": None, "app": "test"},
                        "updated_by": {"human": None, "app": "test"},
                        "revision": 1,
                        "schema_version": 3,
                    },
                    "Known grounded fact.",
                )
            ),
            encoding="utf-8",
        )

    class Notes:
        """Provide current labels without adding a second semantic authority."""

        def detail(self, note_id):
            return SimpleNamespace(
                note=SimpleNamespace(
                    id=note_id, name={"marta-1": "Cloe", "marta-2": "Bruno"}[note_id]
                )
            )

    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=lambda *args: _completed(args[1]),
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
        pending_recorder=pending_repo,
        canonical_schema=json.loads((ROOT / "config/note-schema.json").read_text()),
        vault_repository=VaultRepository(vault),
        notes_service=Notes(),
    )
    stored_result = ApplicationResult(
        initial.request_id,
        initial.status,
        initial.action_results,
        (),
        pending_work=PendingWorkStatus(
            required=True, persisted=True, record_id="relational-original"
        ),
    )

    pending = runtime._pending_decision(stored_result, runtime._clarification_view(stored_result))

    assert pending is not None and pending.source_evidence_guard == source_guard
    state = LocalClarificationStore(resolver.resolve(ACTOR.stable_user_id), "main")
    state.replace(pending)
    assert state.read() == pending


def _relational_write_e2e_fixture(
    tmp_path: Path,
    *,
    reference: str = "uno de mis hijos",
    relation_fact_text: str = "Mis hijos son [[items/cloe|Cloe]] y [[items/bruno|Bruno]].",
    candidate_specs: tuple[tuple[str, str], ...] = (("cloe", "Cloe"), ("bruno", "Bruno")),
    note_type: str = "person",
    new_fact: str = "Se ha apuntado a natación.",
    prepend_reference_lookup: bool = False,
):
    """Build the real Core→pending→runtime path for one bounded relational WRITE."""
    vault = tmp_path / "vault"
    vault.mkdir()
    schema = json.loads((ROOT / "config/note-schema.json").read_text())

    def write_note(path: str, note_id: str, name: str, body: str, *, kind: str) -> None:
        metadata = {
            "id": note_id,
            "name": name,
            "type": kind,
            "created_at": "2026-01-01T00:00:00Z",
            "updated_at": "2026-09-30T12:00:00Z",
            "created_by": {"human": None, "app": "test"},
            "updated_by": {"human": None, "app": "test"},
            "revision": 1,
            "schema_version": 3,
            "aliases": [],
            "tags": [],
        }
        target = vault / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(serialize_note(Note(metadata, body)), encoding="utf-8")

    relation_fact = render_atomic_facts(
        (relation_fact_text,), "fixture", (0,), "2026-09-30T12:00:00Z"
    )
    write_note("people/self.md", "self", "Self", relation_fact, kind="person")
    candidate_paths: dict[str, Path] = {}
    for note_id, label in candidate_specs:
        relative = f"items/{note_id}.md"
        write_note(relative, note_id, label, "", kind=note_type)
        candidate_paths[note_id] = vault / relative
    selection = SelectionCriteria(
        None,
        reference,
        note_type,
        (),
        None,
        relational_reference=RelationalReference(reference, "self", None, "one"),
    )
    units = [KnowledgeUnit(selection, "record", (), (), (new_fact,), ())]
    if prepend_reference_lookup:
        write_note("projects/atlas.md", "atlas", "Atlas", "", kind="project")
        units.insert(
            0,
            KnowledgeUnit(
                SelectionCriteria("Atlas", "Atlas", "project", (), None),
                "record",
                (),
                (),
                (),
                (),
                reference_lookup_only=True,
            ),
        )
    before = {path: path.read_bytes() for path in vault.rglob("*.md")}
    plan = RequestPlan(
        (WriteAction(tuple(units)),),
        (),
    )

    class EmptyIndex:
        def find_candidates(self, *_args, **_kwargs):
            return ()

    class Embedder:
        model_name = "tests"
        model_version = "1"

    class AmbiguousReasoner:
        def resolve(self, _request):
            candidate_ids = [candidate.id for candidate in _request.candidates]
            return {"outcome": "AMBIGUOUS", "id": None, "ambiguous_ids": candidate_ids}, {}

    class RelationSelector:
        def select(self, request):
            chosen = request.candidates[0]
            return SetEvidenceSelection(
                (chosen.id,), (SetMemberOccurrence(chosen.id, "literal", 0, 1),)
            )

    class SelfBinding:
        def resolve(self, stable_user_id):
            assert stable_user_id == ACTOR.stable_user_id
            return SimpleNamespace(person_note_id="self")

    pending_root = tmp_path / "pending"
    pending_root.mkdir()
    pending = PendingWorkRepository(pending_root)
    repository = VaultRepository(vault)

    def execute_core(
        request,
        request_id,
        actor=None,
        _conversation_id=None,
        resume_plan=None,
        clarification_choice=None,
    ):
        active_plan = resume_plan or plan
        return core_application.execute_request(
            request,
            planner=SimpleNamespace(plan=lambda *_args, **_kwargs: active_plan),
            repository=repository,
            schema=schema,
            context_index=object(),
            semantic_index=EmptyIndex(),
            embedder=Embedder(),
            contextual_reasoner=AmbiguousReasoner(),
            actor="test",
            now="2026-09-30T12:00:00Z",
            context_limit=5,
            request_id_factory=lambda: request_id,
            authenticated_actor=actor,
            self_binding_repository=SelfBinding(),
            semantic_set_selector=RelationSelector(),
            pending_recorder=pending,
            clarification_choice=clarification_choice,
        )

    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=execute_core,
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
        pending_recorder=pending,
        vault_repository=repository,
        canonical_schema=schema,
        clarification_continuation_enabled=True,
    )
    return SimpleNamespace(
        runtime=runtime,
        vault=vault,
        before=before,
        paths=candidate_paths,
        source_path=vault / "people/self.md",
        write_note=write_note,
        relation_fact=relation_fact,
        note_type=note_type,
        new_fact=new_fact,
        reference=reference,
        candidate_specs=candidate_specs,
    )


def _assert_initial_relational_clarification(fixture, request: str):
    """Assert the shared safe first turn before exercising one continuation branch."""
    response = fixture.runtime.execute_product(request, "delivery-ambiguous", "main", ACTOR)
    assert response["product_outcome"] == "CLARIFY"
    assert response["product_reason"] == "AMBIGUOUS_REFERENCE"
    assert "product_control" not in response
    assert "explanation" not in response["clarification"]
    assert [item["id"] for item in response["clarification"]["options"]] == [
        item[0] for item in fixture.candidate_specs
    ]
    assert [item["label"] for item in response["clarification"]["options"]] == [
        item[1] for item in fixture.candidate_specs
    ]
    assert all(path.read_bytes() == content for path, content in fixture.before.items())
    return response


def test_new_request_supersedes_real_relational_pending_without_old_write_end_to_end(
    tmp_path: Path,
) -> None:
    """Changing topic clears real pending relational work and executes only the new request."""
    fixture = _relational_write_e2e_fixture(tmp_path)

    class Classifier:
        def classify(self, reply, original_request, options):
            assert reply == "¿Dónde está mi bicicleta?"
            assert original_request == "Uno de mis hijos se ha apuntado a natación."
            assert len(options) == 2
            return "NEW_REQUEST"

    fixture.runtime.clarification_classifier = Classifier()
    original_execute = fixture.runtime.core_execute
    new_requests: list[str] = []

    def execute(request, request_id, *args, **kwargs):
        if request == "¿Dónde está mi bicicleta?":
            new_requests.append(request)
            return _completed(request_id)
        return original_execute(request, request_id, *args, **kwargs)

    fixture.runtime.core_execute = execute
    _assert_initial_relational_clarification(fixture, "Uno de mis hijos se ha apuntado a natación.")
    response = fixture.runtime.execute_product(
        "¿Dónde está mi bicicleta?", "delivery-new-topic", "main", ACTOR
    )

    assert response["product_outcome"] == "ANSWER"
    assert new_requests == ["¿Dónde está mi bicicleta?"]
    assert all(path.read_bytes() == content for path, content in fixture.before.items())
