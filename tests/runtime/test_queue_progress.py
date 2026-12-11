"""Focused contract checks for live progress projected from isolated queue evidence."""

import hashlib
import json

from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.local_conversations import ConversationRootResolver
from odyssey_core.operation_queue import OperationQueue, QueuedOperation
from odyssey_runtime.composition import RuntimeComposition
from odyssey_runtime.delivery_results import LocalDeliveryResultStore


def test_progress_tracks_real_queue_milestones_and_provider_calls_until_durable_result(tmp_path):
    actor = "11111111-2222-4333-8444-555555555555"
    request_id = "web-progress-fixture"
    conversation_id = "thread-progress-fixture"
    message = "synthetic request"
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=lambda *_args, **_kwargs: None,
        refresh_indexes=lambda: None,
        operation_queue=queue,
        conversation_root_resolver=resolver,
    )
    queue_id = hashlib.sha256(
        json.dumps([actor, request_id], ensure_ascii=False).encode()
    ).hexdigest()
    queue.receive(
        "vault",
        queue_id,
        message,
        "fingerprint",
        receipt={
            "request_id": request_id,
            "actor": actor,
            "authenticated": True,
            "conversation_id": conversation_id,
        },
    )

    received = runtime.product_progress(request_id, AuthenticatedActorContext(actor))
    assert (received["stage"], received["progress"], received["complete"]) == ("received", 0, False)
    assert received["available"] is True

    queue.start_preparation("vault", queue_id)
    preparing = runtime.product_progress(request_id, AuthenticatedActorContext(actor))
    assert (preparing["stage"], preparing["progress"]) == ("planner.started", 50)

    preparation = {
        "stages": [
            {
                "name": "planner.preparation",
                "outcome": "completed",
                "duration_ms": 4,
                "provider_calls": [
                    {
                        "name": "orfeo",
                        "outcome": "completed",
                        "model": "model-orfeo",
                        "duration_ms": 3,
                    }
                ],
            }
        ]
    }
    operation = QueuedOperation(queue_id, "0", "write", {"synthetic": True})
    queue.prepare("vault", queue_id, [operation], evidence=preparation)
    prepared = runtime.product_progress(request_id, AuthenticatedActorContext(actor))
    assert (prepared["stage"], prepared["progress"]) == ("planner.ready", 68)
    assert prepared["observed_stages"][0]["provider_calls"][0]["name"] == "orfeo"

    claimed = queue.claim_next("vault")
    assert claimed is not None
    executing = runtime.product_progress(request_id, AuthenticatedActorContext(actor))
    assert (executing["stage"], executing["progress"]) == ("action.write.started", 84)

    result = {
        "request_id": request_id,
        "status": "completed",
        "operational": {
            "stages": [
                {
                    "name": "write.properties",
                    "outcome": "completed",
                    "duration_ms": 5,
                    "provider_calls": [
                        {
                            "name": "nova_facts",
                            "outcome": "completed",
                            "model": "model-nova",
                            "duration_ms": 2,
                        },
                        {
                            "name": "vesta_properties",
                            "outcome": "completed",
                            "model": "model-vesta",
                            "duration_ms": 3,
                        },
                    ],
                }
            ],
            "activity": [
                {
                    "name": "nova_facts",
                    "outcome": "completed",
                    "summary": {"fact": "Synthetic fact."},
                }
            ],
        },
        "actions": [],
    }
    queue.finish("vault", queue_id, "0", result)
    finalizing = runtime.product_progress(request_id, AuthenticatedActorContext(actor))
    assert (finalizing["stage"], finalizing["progress"], finalizing["complete"]) == (
        "finalizing",
        94,
        False,
    )
    assert [
        call["name"] for stage in finalizing["observed_stages"] for call in stage["provider_calls"]
    ] == [
        "orfeo",
        "nova_facts",
        "vesta_properties",
    ]

    store = LocalDeliveryResultStore(resolver.resolve(actor) / "delivery-results")
    store.save(
        request_id,
        LocalDeliveryResultStore.fingerprint(message, conversation_id),
        result,
        "2026-12-07T10:00:00Z",
    )
    complete = runtime.product_progress(request_id, AuthenticatedActorContext(actor))
    assert (complete["stage"], complete["progress"], complete["complete"]) == (
        "complete",
        100,
        True,
    )
    assert complete["successful"] is True
    assert complete["terminal_status"] == "completed"
    assert complete["sequence"] > finalizing["sequence"]
    assert complete["observed_activity"] == [
        {
            "name": "nova_facts",
            "outcome": "completed",
            "summary": {"fact": "Synthetic fact."},
            "unit_id": "0",
        }
    ]

    isolated = runtime.product_progress(
        request_id, AuthenticatedActorContext("22222222-2222-4222-8222-222222222222")
    )
    assert isolated["available"] is False
    assert isolated["observed_stages"] == []
    assert isolated["observed_activity"] == []


def test_queue_terminal_without_persisted_delivery_never_reports_100(tmp_path):
    actor = "33333333-3333-4333-8333-333333333333"
    request_id = "web-finalizing-fixture"
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        lambda *_args, **_kwargs: None,
        lambda: None,
        operation_queue=queue,
        conversation_root_resolver=resolver,
    )
    queue_id = hashlib.sha256(
        json.dumps([actor, request_id], ensure_ascii=False).encode()
    ).hexdigest()
    queue.receive(
        "vault",
        queue_id,
        "synthetic request",
        "fingerprint",
        receipt={
            "request_id": request_id,
            "actor": actor,
            "authenticated": True,
            "conversation_id": "main",
        },
    )
    queue.start_preparation("vault", queue_id)
    queue.fail_preparation("vault", queue_id, "fixture failure")
    progress = runtime.product_progress(request_id, AuthenticatedActorContext(actor))
    assert progress["complete"] is False
    assert progress["progress"] == 94
    assert progress["stage"] == "finalizing"


def test_progress_projects_private_incremental_ai_results_without_exposing_trace(
    monkeypatch, tmp_path
):
    actor = "44444444-5555-4666-8777-888888888888"
    request_id = "web-live-journey"
    conversation_id = "thread-live-journey"
    message = "synthetic request"
    queue = OperationQueue(tmp_path / "queue.sqlite3")
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        lambda *_args, **_kwargs: None,
        lambda: None,
        operation_queue=queue,
        conversation_root_resolver=resolver,
    )
    queue_id = hashlib.sha256(json.dumps([actor, request_id]).encode()).hexdigest()
    queue.receive(
        "vault",
        queue_id,
        message,
        "fingerprint",
        receipt={
            "request_id": request_id,
            "actor": actor,
            "authenticated": True,
            "conversation_id": conversation_id,
        },
    )
    store = LocalDeliveryResultStore(resolver.resolve(actor) / "delivery-results")
    store.save_incremental_diagnostic_trace(
        request_id,
        store.fingerprint(message, conversation_id),
        {
            "stages": [
                {
                    "stage": "orfeo",
                    "outcome": "completed",
                    "evidence": {
                        "output": {"units": [{"fact": "Mara estudia."}], "operations": []},
                    },
                }
            ],
        },
    )
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_WRITE_PIPELINE", "sequential")
    monkeypatch.setenv("ODYSSEY_ACTOR", "odyssey-dev")
    progress = runtime.product_progress(request_id, AuthenticatedActorContext(actor))
    assert progress["observed_activity"] == [
        {
            "name": "orfeo",
            "outcome": "completed",
            "summary": {"units": [{"fact": "Mara estudia.", "unit": 1}]},
        }
    ]
    assert "trace" not in progress
    assert "stages" not in progress["observed_activity"][0]


def test_conversation_recovers_all_saved_deliveries_without_queue_or_execution(tmp_path):
    actor = "11111111-2222-4333-8444-555555555555"
    auth = AuthenticatedActorContext(actor)
    resolver = ConversationRootResolver(tmp_path / "state")
    runtime = RuntimeComposition(
        core_execute=lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("Must not execute")
        ),
        refresh_indexes=lambda: None,
        conversation_root_resolver=resolver,
    )
    store = LocalDeliveryResultStore(resolver.resolve(actor) / "delivery-results")
    conversation_id = "main"
    for request_id in ("old-one", "old-two"):
        runtime.append_conversation_turn(
            conversation_id, request_id, "user", request_id, authenticated_actor=auth
        )
        store.save(
            request_id,
            store.fingerprint(request_id, conversation_id),
            {
                "request_id": request_id,
                "status": "completed",
                "product_outcome": "ANSWER",
                "message": "saved",
                "operational": {
                    "activity": [
                        {
                            "name": "orfeo",
                            "outcome": "completed",
                            "summary": {"explanation": "retained"},
                        }
                    ]
                },
            },
            "2026-12-11T10:00:00Z",
        )
    page = runtime.main_conversation(auth)
    assert [turn["delivery_result"]["request_id"] for turn in page["turns"]] == [
        "old-one",
        "old-two",
    ]
    runtime.append_conversation_turn(
        conversation_id, "old-two", "assistant", "saved", authenticated_actor=auth
    )
    page = runtime.main_conversation(auth, limit=2)
    assert all("delivery_result" not in turn for turn in page["turns"])
    assert (
        runtime.main_conversation(auth, limit=1, before=page["before"])["turns"][0][
            "delivery_result"
        ]["request_id"]
        == "old-one"
    )
