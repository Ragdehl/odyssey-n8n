"""Durable logical-delivery replay regression tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from odyssey_core.application import ApplicationResult, ApplicationStatus
from odyssey_core.note_queries import (
    Backlink,
    BacklinkOccurrence,
    BacklinkPage,
    NoteBodyBlock,
    NoteBodySegment,
    NoteSummary,
)
from odyssey_core.notes import Note, serialize_note
from odyssey_core.observability import OperationalEvidence
from odyssey_core.storage import VaultRepository
from odyssey_runtime.composition import RuntimeComposition, _notes_to_response
from odyssey_runtime.delivery_results import DeliveryResultError, LocalDeliveryResultStore
from odyssey_runtime.serialization import diagnostic_trace_to_activity, operational_to_response


def _response(request_id: str = "web-delivery-1") -> dict[str, object]:
    """Return one bounded runtime response fixture without personal content."""
    return {
        "request_id": request_id,
        "status": "completed",
        "affected_stable_note_ids": ["note-1"],
        "actions": [],
    }


def test_notes_backlink_response_exposes_only_the_fact_recording_date() -> None:
    """Keep the optional fact-level date on the existing Notes response path."""
    summary = NoteSummary("day", "1956-08-23", "calendar_day", (), "2026-01-01", "2026-12-09", {})
    block = NoteBodyBlock("list_item", (NoteBodySegment("Birth fact", "target", "person"),))
    page = BacklinkPage(
        "target",
        (Backlink(summary, 1, (BacklinkOccurrence(None, block, "2026-12-07"),), False),),
        1,
        None,
    )

    response = _notes_to_response(page)

    assert response["items"][0]["snippets"][0]["recorded_date"] == "2026-12-07"
    assert "created_at" not in response["items"][0]["snippets"][0]
    assert "updated_at" not in response["items"][0]["snippets"][0]


def test_completed_result_round_trips_without_persisting_request_text(tmp_path: Path) -> None:
    """Persist only a request hash and replay response, never the original request text."""
    store = LocalDeliveryResultStore(tmp_path / "results")
    request = "Remember synthetic evidence."
    fingerprint = store.fingerprint(request, "main")

    store.save("web-delivery-1", fingerprint, _response(), "2026-09-21T12:00:00Z")

    assert store.load("web-delivery-1", fingerprint) == _response()
    raw = next((tmp_path / "results").iterdir()).read_text(encoding="utf-8")
    assert request not in raw


def test_correlated_decision_trace_survives_same_id_replay(tmp_path: Path) -> None:
    """A durable replay carries the same bounded semantic evidence without another plan."""
    store = LocalDeliveryResultStore(tmp_path / "results")
    request = "synthetic relation lookup"
    fingerprint = store.fingerprint(request, "main")
    response = _response()
    response["operational"] = {
        "request_id": "web-delivery-1",
        "decisions": [
            {
                "request_id": "web-delivery-1",
                "stage": "core.relational_resolution",
                "decision": "source_binding",
                "outcome": "unresolved",
                "reason_code": "relational_source_unresolved",
            }
        ],
    }

    store.save("web-delivery-1", fingerprint, response, "2026-09-21T12:00:00Z")

    assert store.load("web-delivery-1", fingerprint) == response


def test_opt_in_diagnostic_trace_is_separate_private_and_immutable(tmp_path: Path) -> None:
    """Full diagnostics do not change replay bytes and are stored with restrictive permissions."""
    store = LocalDeliveryResultStore(tmp_path / "results")
    request_id = "web-delivery-1"
    fingerprint = store.fingerprint("synthetic request", "main")
    response = _response(request_id)
    trace = {
        "stages": [{"stage": "luna", "outcome": "completed"}],
        "provider_calls": [
            {
                "input": {"instructions": "frozen prompt", "input": "synthetic"},
                "raw_output": '{"explanation":"retained"}',
            }
        ],
    }
    store.save(request_id, fingerprint, response, "2026-11-29T01:00:00+01:00")

    trace_path = store.save_diagnostic_trace(
        request_id, fingerprint, trace, "2026-11-29T01:00:00+01:00"
    )

    assert store.load(request_id, fingerprint) == response
    saved = json.loads(trace_path.read_text(encoding="utf-8"))
    assert saved["request_id"] == request_id
    assert saved["request_fingerprint"] == fingerprint
    assert saved["trace"] == trace
    assert trace_path.stat().st_mode & 0o777 == 0o600
    assert (
        store.save_diagnostic_trace(request_id, fingerprint, trace, "2026-11-29T01:00:00+01:00")
        == trace_path
    )
    with pytest.raises(DeliveryResultError, match="immutable"):
        store.save_diagnostic_trace(
            request_id, fingerprint, {"stages": []}, "2026-11-29T01:00:00+01:00"
        )


def test_incremental_trace_preserves_preparation_and_latest_adapter_outputs(tmp_path: Path) -> None:
    store = LocalDeliveryResultStore(tmp_path / "results")
    request_id = "web-incremental"
    fingerprint = store.fingerprint("synthetic request", "thread-synthetic")
    store.save_incremental_diagnostic_trace(
        request_id,
        fingerprint,
        {
            "format_version": 1,
            "stages": [
                {"stage": "orfeo", "outcome": "completed", "evidence": {"output": {"units": []}}}
            ],
        },
    )
    store.save_incremental_diagnostic_trace(
        request_id,
        fingerprint,
        {
            "adapter": {"provider_calls": [{"name": "nova_facts", "outcome": "started"}]},
        },
    )
    trace = store.load_incremental_diagnostic_trace(request_id, fingerprint)
    assert trace["stages"][0]["stage"] == "orfeo"
    assert trace["adapter"]["provider_calls"][0]["name"] == "nova_facts"
    with pytest.raises(DeliveryResultError, match="binding"):
        store.load_incremental_diagnostic_trace(request_id, "0" * 64)


def test_journey_projection_uses_same_call_mentions_and_omits_internal_codes(monkeypatch) -> None:
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_WRITE_PIPELINE", "sequential")
    monkeypatch.setenv("ODYSSEY_ACTOR", "odyssey-dev")
    unit = {"fact": "Mara estuda.", "instructions": "", "operation": "WRITE"}
    trace = {
        "stages": [
            {
                "stage": "orfeo",
                "outcome": "completed",
                "evidence": {
                    "output": {
                        "units": [unit],
                        "operations": [{"unit_index": 0, "operation": "WRITE"}],
                    }
                },
            },
            {
                "stage": "hermes.projection",
                "outcome": "completed",
                "evidence": {
                    "orfeo_unit": unit,
                    "provider_output": {
                        "references": [
                            {"mention": "Mara", "description": "name", "cardinality": "single"}
                        ]
                    },
                    "projected_output": {
                        "references": [{"mention": "Mara", "cardinality": "single"}]
                    },
                },
            },
            {
                "stage": "atlas.internal",
                "outcome": "completed",
                "evidence": {
                    "input": [
                        "Mara",
                        {
                            "luna": {
                                "references": [
                                    {
                                        "mention": "Mara",
                                        "description": "name",
                                        "cardinality": "single",
                                    }
                                ]
                            }
                        },
                    ],
                    "output": {
                        "reference_results": [
                            {"ref": "r0", "status": "resolved", "member_ids": ["secret-stable-id"]}
                        ]
                    },
                },
            },
            {
                "stage": "circe",
                "outcome": "completed",
                "evidence": {
                    "input": [unit],
                    "output": {"status": "ready", "instructions": ["actual instruction"]},
                },
            },
        ],
        "adapter": {
            "provider_calls": [
                {
                    "name": "vesta_properties",
                    "outcome": "completed",
                    "parsed_output": {
                        "properties": [{"field": "birth_date", "op": "set", "value": "1995-11-17"}]
                    },
                },
                {
                    "name": "nova_facts",
                    "outcome": "completed",
                    "input": {"references": [{"mention": "Mara"}]},
                    "parsed_output": {"fact": {"text": "Mara estudia. [[r0]]"}},
                },
            ]
        },
    }
    activity = diagnostic_trace_to_activity(trace)
    rendered = str(activity)
    assert [row["name"] for row in activity] == [
        "orfeo",
        "hermes",
        "atlas",
        "circe",
        "vesta_properties",
        "nova_facts",
    ]
    assert activity[1]["unit_id"] == "0"
    assert activity[2]["summary"]["references"] == [{"mention": "Mara", "status": "resolved"}]
    assert activity[4]["summary"]["properties"] == [
        {"property": "birth_date", "value": "1995-11-17"}
    ]
    assert activity[-1]["summary"]["fact"] == "Mara estudia. Mara"
    assert "secret-stable-id" not in rendered
    assert "r0" not in rendered


def test_runtime_persists_deep_trace_outside_user_response(tmp_path: Path) -> None:
    """Runtime persists diagnostic evidence while keeping it out of the product response."""
    request_id = "web-delivery-1"
    request = "synthetic request"
    store = LocalDeliveryResultStore(tmp_path / "results")
    fingerprint = store.fingerprint(request, "main")
    trace = {"stages": [{"stage": "luna", "output": {"explanation": "retained"}}]}
    vault = tmp_path / "vault"
    (vault / "people").mkdir(parents=True)
    repository = VaultRepository(vault)
    markdown = serialize_note(
        Note(
            {
                "id": "note-1",
                "name": "Synthetic note",
                "type": "person",
                "created_at": "2026-11-29T01:00:00+01:00",
                "updated_at": "2026-11-29T01:00:00+01:00",
                "created_by": {"human": None, "app": "test"},
                "updated_by": {"human": None, "app": "test"},
                "revision": 1,
                "schema_version": 3,
                "aliases": [],
                "tags": [],
            },
            "Synthetic fact.",
        )
    )
    repository.create_text("people/note-1.md", markdown)
    result = ApplicationResult(
        request_id,
        ApplicationStatus.COMPLETED,
        (),
        ("note-1",),
        operational=OperationalEvidence(diagnostic_trace=trace),
    )
    runtime = RuntimeComposition(
        core_execute=lambda *_args, **_kwargs: result,
        refresh_indexes=lambda: None,
        vault_repository=repository,
    )

    response = runtime._finish_product_result(result, store, fingerprint, clarification_store=None)

    assert response["request_id"] == request_id
    assert "diagnostic_trace" not in response["operational"]
    trace_path = next((tmp_path / "results" / "diagnostics").glob("*.json"))
    saved = json.loads(trace_path.read_text(encoding="utf-8"))
    assert saved["request_id"] == request_id
    assert saved["trace"]["stages"] == trace["stages"]
    assert saved["trace"]["core_result"]["affected_stable_note_ids"] == ["note-1"]
    persisted = saved["trace"]["core_result"]["persisted_notes"]
    assert persisted["status"] == "captured"
    assert persisted["notes"][0]["markdown"] == markdown


def test_deep_dev_activity_projects_outputs_without_inputs_or_identifiers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ODYSSEY_OBSERVABILITY_MODE", "deep")
    monkeypatch.setenv("ODYSSEY_ACTOR", "odyssey-dev")
    trace = {
        "stages": [
            {
                "stage": "atlas",
                "evidence": {
                    "input": [
                        {
                            "luna": {
                                "proposition": "private proposition",
                                "explanation": "private explanation",
                                "references": [
                                    {"mention": "Ada", "cardinality": "single", "self_claim": None},
                                ],
                            },
                            "kronos": {
                                "explanation": "private temporal explanation",
                                "expressions": [],
                            },
                        }
                    ]
                },
            }
        ],
        "adapter": {
            "provider_calls": [
                {
                    "name": "nova_facts",
                    "outcome": "completed",
                    "input": {"text": "private raw input"},
                    "parsed_output": {
                        "fact": {"text": "Ada joined the studio."},
                        "explanation": "The fact keeps the observed wording.",
                    },
                }
            ]
        },
    }
    response = operational_to_response(OperationalEvidence(diagnostic_trace=trace))
    assert response["activity"] == [
        {
            "name": "hermes",
            "outcome": "observed",
            "summary": {"references": [{"mention": "Ada", "cardinality": "single"}]},
        },
        {"name": "kronos", "outcome": "observed", "summary": {"expressions": []}},
        {
            "name": "nova_facts",
            "outcome": "completed",
            "summary": {
                "fact": "Ada joined the studio.",
                "explanation": "The fact keeps the observed wording.",
            },
        },
    ]
    encoded = json.dumps(response)
    assert "private proposition" not in encoded
    assert "private explanation" not in encoded
    assert "private temporal explanation" not in encoded
    assert (
        response["activity"][-1]["summary"]["explanation"] == "The fact keeps the observed wording."
    )
    assert "private raw input" not in encoded
    assert "self_claim" not in encoded


def test_request_id_rebinding_and_corrupt_records_fail_closed(tmp_path: Path) -> None:
    """Reject a different logical request and tampered response under one stable ID."""
    store = LocalDeliveryResultStore(tmp_path / "results")
    fingerprint = store.fingerprint("first", "main")
    store.save("web-delivery-1", fingerprint, _response(), "2026-09-21T12:00:00Z")

    with pytest.raises(DeliveryResultError, match="already bound"):
        store.load("web-delivery-1", store.fingerprint("second", "main"))

    path = next((tmp_path / "results").iterdir())
    record = json.loads(path.read_text(encoding="utf-8"))
    record["response"]["status"] = "failed"
    path.write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(DeliveryResultError, match="invalid"):
        store.load("web-delivery-1", fingerprint)


def test_result_bounds_and_identifiers_are_enforced(tmp_path: Path) -> None:
    """Reject unsafe identities, mismatched responses, and oversized replay state."""
    store = LocalDeliveryResultStore(tmp_path / "results")
    fingerprint = store.fingerprint("request", "main")

    with pytest.raises(DeliveryResultError, match="request ID"):
        store.save("../unsafe", fingerprint, _response("../unsafe"), "now")
    with pytest.raises(DeliveryResultError, match="response"):
        store.save("web-delivery-1", fingerprint, _response("other"), "now")
    oversized = _response()
    oversized["payload"] = "x" * (2 * 1024 * 1024)
    with pytest.raises(DeliveryResultError, match="too large"):
        store.save("web-delivery-1", fingerprint, oversized, "now")
