"""One original case through the real planner, with synthetic fixtures and native provider limits."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

from experiments.semantic_reference_lab.global_stages_live import (
    FIXED_TIME,
    TEST_SCHEMA,
    _original_atlas_fixture,
    _original_cases,
    _save,
)
from odyssey_core.context import ContextIndex
from odyssey_core.write_pipeline import SequentialWritePlanner, _trace_json
from odyssey_runtime.write_stages import GuardedWriteStageAdapters


def main(case_id: str, manifest_path: str | None = None, output_dir: str | None = None) -> None:
    base = Path("docs/experiments/results/global-stages-live-multiunit-20261130")
    fixture_rows = None
    if manifest_path is not None or case_id.startswith("X"):
        from scripts.odyssey_mvp_fixtures import FixtureNote

        manifest = json.loads(
            (
                Path(manifest_path)
                if manifest_path is not None
                else base / "phase7-challenge-inputs-20261203.json"
            ).read_text()
        )
        case = {
            "message": next(
                row["message"] for row in manifest["cases"] if row["case_id"] == case_id
            ),
            "schema": manifest["schema"],
        }
        fixture_rows = [FixtureNote(**r) for r in manifest["synthetic_notes"]]
    elif case_id in {"M01", "M02", "M03", "C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08"}:
        # Reuse the already approved collection fixture and message.
        from scripts.odyssey_mvp_fixtures import FixtureNote

        prior = json.loads(
            (
                base / "atlas-combined-personal-regression-v2-20261203" / f"{case_id}.json"
            ).read_text()
        )
        case = {"message": prior["message"], "schema": json.loads(TEST_SCHEMA.read_text())}
        fixture = "M01" if case_id == "M01" else "C04"
        fixture_rows = [
            FixtureNote(**r)
            for r in json.loads(
                (
                    base / "collection-cardinality-preparation-20261202" / f"{fixture}.json"
                ).read_text()
            )["synthetic_notes"]
        ]
    else:
        case = _original_cases({case_id})[case_id]
    schema = case["schema"]
    if manifest_path is None and not case_id.startswith("X"):
        schema = json.loads(
            TEST_SCHEMA.with_name("odyssey-test-note-schema-state-clarified.json").read_text()
        )
    target = (
        Path(output_dir)
        if output_dir is not None
        else base / "real-planner-phase7-final-regression-20261204"
    ) / f"{case_id}.json"
    if target.exists():
        raise SystemExit(f"Evidence already exists: {target}")
    result = {
        "case_id": case_id,
        "message": case["message"],
        "reference_time": FIXED_TIME,
        "scope": "real planner with synthetic fixture, no physical Writer",
        "outcome": "started",
    }
    _save(target, result)
    try:
        temporary, repo, index, embedder, actor, self_binding, manifest = _original_atlas_fixture(
            case_id, schema, fixture_rows
        )
        with temporary:
            result["fixture"] = manifest

            def capture(trace):
                result["adapter_trace"] = _trace_json(trace)
                _save(target, result)

            context_index = ContextIndex(Path(temporary.name) / "context.sqlite3")
            context_index.rebuild(repo, schema, embedder)
            adapter = GuardedWriteStageAdapters(
                schema=schema,
                repository=repo,
                semantic_index=index,
                context_index=context_index,
                embedder=embedder,
                actor=actor,
                self_binding_repository=self_binding,
                persist_diagnostic_trace=capture,
            )
            planner = SequentialWritePlanner(adapter, schema=schema, reference_time=FIXED_TIME)
            try:
                plan = planner.plan(case["message"])
                result.update(plan=_trace_json(plan), outcome="planned")
            finally:
                result["planner_trace"] = _trace_json(planner.last_diagnostic_trace)
                result["adapter_trace"] = _trace_json(adapter.diagnostic_trace)
    except Exception as error:
        result.update(outcome="error", error_type=type(error).__name__, error=str(error))
        raise
    finally:
        _save(target, result)
        print(case_id, result["outcome"], target, flush=True)


def _read_resource_sample(case_root: Path) -> dict[str, object]:
    meminfo = {}
    for line in Path("/proc/meminfo").read_text().splitlines():
        key, _, value = line.partition(":")
        if key in {"MemAvailable", "SwapFree"}:
            meminfo[key] = int(value.strip().split()[0])
    status = Path("/proc/self/status").read_text().splitlines()
    process_memory = {
        line.split(":", 1)[0]: line.split(":", 1)[1].strip()
        for line in status
        if line.startswith(("VmRSS:", "VmSwap:"))
    }
    vmstat = {}
    for line in Path("/proc/vmstat").read_text().splitlines():
        key, value = line.split()
        if key in {"pswpin", "pswpout", "oom_kill"}:
            vmstat[key] = int(value)
    return {
        "epoch": time.time(),
        "meminfo_kb": meminfo,
        "process_memory": process_memory,
        "vmstat_pages": vmstat,
        "disk_available_bytes": shutil.disk_usage(case_root).free,
        "boot_id": Path("/proc/sys/kernel/random/boot_id").read_text().strip(),
    }


class _ResourceSampler:
    """Small /proc sampler; it observes resources and never touches runtime environment."""

    def __init__(self, case_root: Path, interval: float = 1.0):
        self.case_root = case_root
        self.interval = interval
        self.samples: list[dict[str, object]] = []
        self._stop = threading.Event()
        self._thread = threading.Thread(
            target=self._sample, name="tracs-resource-sampler", daemon=True
        )

    def _sample(self) -> None:
        while not self._stop.is_set():
            self.samples.append(_read_resource_sample(self.case_root))
            self._stop.wait(self.interval)

    def __enter__(self):
        self.samples.append(_read_resource_sample(self.case_root))
        self._thread.start()
        return self

    def __exit__(self, *_exc):
        self._stop.set()
        self._thread.join()
        self.samples.append(_read_resource_sample(self.case_root))

    def evidence(self) -> dict[str, object]:
        available = [s["meminfo_kb"]["MemAvailable"] for s in self.samples]
        swap_free = [s["meminfo_kb"]["SwapFree"] for s in self.samples]
        disk_free = [s["disk_available_bytes"] for s in self.samples]
        vmstat_start = self.samples[0]["vmstat_pages"]
        vmstat_end = self.samples[-1]["vmstat_pages"]
        process_swap = [
            int(s["process_memory"].get("VmSwap", "0 kB").split()[0]) for s in self.samples
        ]
        return {
            "pid": os.getpid(),
            "sample_count": len(self.samples),
            "minimum_mem_available_kb": min(available),
            "minimum_swap_free_kb": min(swap_free),
            "minimum_disk_available_bytes": min(disk_free),
            "maximum_process_swap_kb": max(process_swap),
            "swap_in_pages_delta": vmstat_end.get("pswpin", 0) - vmstat_start.get("pswpin", 0),
            "swap_out_pages_delta": vmstat_end.get("pswpout", 0) - vmstat_start.get("pswpout", 0),
            "oom_kill_delta": vmstat_end.get("oom_kill", 0) - vmstat_start.get("oom_kill", 0),
            "boot_id": self.samples[-1]["boot_id"],
            "samples": self.samples,
        }


def _seed_mnemosyne_message(runtime, state_root, actor, message):
    """Seed one open Mnemósine message in the synthetic account's own state."""
    from odyssey_core.local_conversations import ConversationRootResolver
    from odyssey_runtime import mnemosyne

    root = ConversationRootResolver(state_root).resolve(actor.stable_user_id)
    state = mnemosyne.load_state(root, runtime.queue_workspace)
    state["messages"].append(
        {
            "message_id": "m-seeded",
            "kind": message.get("kind", "question"),
            "text": message["text"],
            "topic": message.get("topic") or {"label": "", "note_ids": [], "date_key": None},
            "sent_at": message.get("sent_at", "2026-12-26T19:00:00+01:00"),
            "status": "open",
        }
    )
    mnemosyne.save_state(root, runtime.queue_workspace, state)
    return "m-seeded"


def _open_synthetic_review(runtime, state_root, actor, review_of, source_conversation_id):
    """Seed one reviewed request as synthetic history and open its review through Core."""
    from odyssey_core.local_conversations import (
        ConversationError,
        ConversationRootResolver,
        LocalConversationStore,
    )
    from odyssey_runtime import review_threads

    root = ConversationRootResolver(state_root).resolve(actor.stable_user_id)
    store = LocalConversationStore(root, source_conversation_id)
    try:  # the main conversation already exists once the runtime is built
        LocalConversationStore.create_conversation(
            root, now=review_of["created_at"], conversation_id=source_conversation_id
        )
    except ConversationError:
        pass
    request_id = review_of["request_id"]
    store.append_turn(
        request_id=request_id,
        role="user",
        text=review_of["message"],
        created_at=review_of["created_at"],
    )
    store.append_turn(
        request_id=request_id,
        role="assistant",
        text=review_of["answer"],
        created_at=review_of["created_at"],
        status="completed",
        note_result_snapshot=review_of.get("note_result_snapshot"),
    )
    record = review_threads.open_review(
        root,
        request_id=request_id,
        source_conversation_id=source_conversation_id,
        now=review_of["created_at"],
        workspace=runtime.queue_workspace,
    )
    return record["conversation_id"]


def _seed_reference_history(state_root, actor, spec):
    """Earlier requests of the main conversation, the last one wrote the fact: synthetic history."""
    from odyssey_core.local_conversations import ConversationRootResolver, LocalConversationStore

    root = ConversationRootResolver(state_root).resolve(actor.stable_user_id)
    store = LocalConversationStore(root, "main")
    for turn in spec.get("history", ()):
        for role, text in (("user", turn["message"]), ("assistant", turn["answer"])):
            store.append_turn(
                request_id=turn["request_id"],
                role=role,
                text=text,
                created_at=turn["created_at"],
                **({"status": "completed"} if role == "assistant" else {}),
            )


def _create_from_reference(runtime, actor, spec, message, request_id):
    """Confirm «Crear nueva nota» for one pending reference through the product notes boundary."""
    from odyssey_core.atomic_facts import parse_atomic_facts

    detail = runtime.notes("detail", {"note_id": spec["note_id"]}, actor)
    path, note, _ = runtime.notes_service._grounded_notes_by_id((spec["note_id"],))[0]
    fact = next(
        f for f in parse_atomic_facts(note.content) if spec.get("fact_contains", "") in f.text
    )
    return runtime.notes(
        "create_note_for_reference",
        {
            "note_id": spec["note_id"],
            "fact_locator": fact.locator,
            "reference_index": spec.get("reference_index", 0),
            "new_note": {"type": spec["new_type"], "name": spec["new_name"]},
            "message": message,
            "expected_revision": detail["mutation"]["revision"],
            "expected_source_hash": detail["mutation"]["source_hash"],
            "request_id": request_id,
        },
        actor,
    )


def run_backend(
    case_id: str,
    manifest_path: str | None,
    output_dir: str,
    prepare_only: bool = False,
    defer_reload: bool = False,
    reload_only: bool = False,
    shared_embedder_socket: str | None = None,
    fixture_case_id: str | None = None,
) -> None:
    """Use the canonical product RuntimeComposition with one frozen synthetic fixture."""
    import odyssey_runtime.composition as runtime_composition
    from odyssey_core.identity_boundary import AuthenticatedActorContext, SelfBindingRepository
    from odyssey_core.local_conversations import ConversationRootResolver
    from scripts import odyssey_mvp_fixtures as fixtures

    MAIN_CONVERSATION_ID = runtime_composition.MAIN_CONVERSATION_ID
    if shared_embedder_socket:
        from experiments.semantic_reference_lab.shared_local_embedder import (
            SharedFastEmbedderClient,
        )

        # Harness-only dependency injection in this isolated worker process. Runtime product
        # code and its environment remain unchanged; each process retains independent roots.
        runtime_composition.FastEmbedTextEmbedder = lambda **_kwargs: SharedFastEmbedderClient(
            shared_embedder_socket
        )
    build_runtime_from_environment = runtime_composition.build_runtime_from_environment
    from odyssey_runtime.delivery_results import LocalDeliveryResultStore

    base = Path("docs/experiments/results/global-stages-live-multiunit-20261130")
    fixture_rows = None
    campaign_case = None
    if manifest_path is not None:
        supplied = Path(manifest_path)
        supplied_document = json.loads(supplied.read_text(encoding="utf-8"))
        if "historical_cases" in supplied_document:
            campaign_case = next(
                row for row in supplied_document["historical_cases"] if row["case_id"] == case_id
            )
            fixture_manifest = Path(campaign_case["historical_fixture"])
            fixture_hash = hashlib.sha256(fixture_manifest.read_bytes()).hexdigest()
            if fixture_hash != campaign_case["historical_fixture_sha256"]:
                raise RuntimeError(f"frozen_campaign_fixture_hash_mismatch:{case_id}")
            manifest_path = str(fixture_manifest)
    if manifest_path is not None or case_id.startswith("X"):
        challenge = json.loads(
            (
                Path(manifest_path)
                if manifest_path is not None
                else base / "phase7-challenge-inputs-20261203.json"
            ).read_text()
        )
        selected_fixture_id = fixture_case_id or case_id
        case_row = next(row for row in challenge["cases"] if row["case_id"] == selected_fixture_id)
        fixture_schema = challenge.get("schema")
        if fixture_schema is None and challenge.get("schema_source"):
            schema_path = Path(challenge["schema_source"])
            schema_bytes = schema_path.read_bytes()
            if hashlib.sha256(schema_bytes).hexdigest() != challenge.get("schema_sha256"):
                raise RuntimeError(f"frozen_fixture_schema_hash_mismatch:{case_id}")
            fixture_schema = json.loads(schema_bytes)
        if fixture_schema is None:
            raise RuntimeError(f"fixture_schema_missing:{case_id}")
        case = {"message": case_row.get("message", case_row.get("text")), "schema": fixture_schema}
        if case_row.get("origin_note_id"):
            # A thread opened from a note's «+» (22/12/2026): the note travels apart from the text.
            case["origin_note_id"] = case_row["origin_note_id"]
        if case_row.get("mnemosyne_message"):
            # An answer to Mnemósine (26/12/2026): its message precedes the person's reply.
            case["mnemosyne_message"] = case_row["mnemosyne_message"]
        if case_row.get("create_from_reference"):
            # «Crear nueva nota» (26/12/2026): the message is the person's visible confirmation;
            # the reference, its fact and the original request are the fixture.
            case["create_from_reference"] = case_row["create_from_reference"]
        if case_row.get("reminder_notes"):
            # Reminders as notes, as in DEV (26/12/2026): the product's Reminders-managed type
            # joins the injected test schema and the runtime stores reminders in the vault.
            product = json.loads(
                (Path(__file__).parents[2] / "config/note-schema.json").read_text()
            )
            fixture_schema = {
                **fixture_schema,
                "types": [
                    *fixture_schema["types"],
                    *(t for t in product["types"] if t.get("managed_by") == "reminders"),
                ],
            }
            case["schema"] = fixture_schema
            case["reminder_notes"] = True
        if case_row.get("review_of"):
            # A review thread (23/12/2026): the reviewed request is synthetic history, then the
            # message is the person's explanation inside the review Core opened for it.
            case["review_of"] = case_row["review_of"]
        fixture_rows = [fixtures.FixtureNote(**row) for row in challenge["synthetic_notes"]]
        if campaign_case is not None and case["message"] != campaign_case["original_message"]:
            raise RuntimeError(f"campaign_fixture_message_mismatch:{case_id}")
    elif case_id in {"M01", "M02", "M03", "C01", "C02", "C03", "C04", "C05", "C06", "C07", "C08"}:
        prior = json.loads(
            (
                base / "atlas-combined-personal-regression-v2-20261203" / f"{case_id}.json"
            ).read_text()
        )
        case = {"message": prior["message"], "schema": json.loads(TEST_SCHEMA.read_text())}
        fixture_name = "M01" if case_id == "M01" else "C04"
        fixture_path = base / "collection-cardinality-preparation-20261202" / f"{fixture_name}.json"
        fixture_rows = [
            fixtures.FixtureNote(**row)
            for row in json.loads(fixture_path.read_text())["synthetic_notes"]
        ]
    else:
        case = _original_cases({case_id})[case_id]
    schema = case["schema"]
    if manifest_path is None and not case_id.startswith("X"):
        schema = json.loads(
            TEST_SCHEMA.with_name("odyssey-test-note-schema-state-clarified.json").read_text()
        )
    holdout_fixture_copy = None
    if fixture_rows is None and case_id in fixtures.HOLDOUT_CASE_IDS:
        source = fixtures.HOLDOUT_FIXTURE_ROOT / case_id / "initial-vault"
        holdout_fixture_copy = tempfile.TemporaryDirectory(prefix=f"odyssey-holdout-{case_id}-")
        copied_root = Path(holdout_fixture_copy.name) / case_id / "initial-vault"
        shutil.copytree(source, copied_root)
        original_fixture_root = fixtures.HOLDOUT_FIXTURE_ROOT
        fixtures.HOLDOUT_FIXTURE_ROOT = Path(holdout_fixture_copy.name)
        try:
            fixture_rows = list(fixtures.fixture_notes(case_id))
        finally:
            fixtures.HOLDOUT_FIXTURE_ROOT = original_fixture_root
    elif fixture_rows is None:
        fixture_rows = list(fixtures.fixture_notes(case_id))

    output_root = Path(output_dir).resolve()
    case_root = output_root / "backend-runtime" / case_id
    target = case_root / "evidence.json"
    if reload_only:
        if not target.is_file():
            raise SystemExit(f"Reload receipt does not exist: {target}")
        record = json.loads(target.read_text(encoding="utf-8"))
        if record.get("outcome") != "reload_pending" or record.get("reload_pending") is not True:
            raise SystemExit(f"Receipt is not pending reload: {target}")
        execution_pid = record["process_evidence"][0]["pid"]
        if execution_pid == os.getpid():
            raise RuntimeError("reload_must_run_in_separate_process")
        try:
            os.kill(execution_pid, 0)
        except ProcessLookupError:
            pass
        else:
            raise RuntimeError("execution_process_still_alive")
        vault = case_root / "vault"
        runtime_root, state_root, pending_root = (
            case_root / "runtime",
            case_root / "state",
            case_root / "pending",
        )
        schema_path = case_root / "note-schema.json"
        actor = AuthenticatedActorContext(record["actor_id"])
        request_id = record["request_id"]
        expected_ids = record["fixture_note_ids"]
        mutable_roots = [
            vault.resolve(),
            runtime_root.resolve(),
            state_root.resolve(),
            pending_root.resolve(),
        ]
        if any(not item.is_relative_to(case_root) for item in mutable_roots):
            raise RuntimeError("runtime_root_escaped_case_fixture")
        for name, value in {
            "ODYSSEY_VAULT_ROOT": str(vault),
            "ODYSSEY_RUNTIME_ROOT": str(runtime_root),
            "ODYSSEY_STATE_ROOT": str(state_root),
            "ODYSSEY_PENDING_ROOT": str(pending_root),
            "ODYSSEY_SCHEMA_PATH": str(schema_path),
            "ODYSSEY_SYNTHETIC_WRITE_PIPELINE": "1",
            "ODYSSEY_TEST_CLOCK_NOW": "2026-11-14T12:00:00+01:00",
            "TZ": "Europe/Paris",
            "ODYSSEY_ACTOR": actor.stable_user_id,
        }.items():
            os.environ[name] = value
        delivery_store = LocalDeliveryResultStore(
            ConversationRootResolver(state_root).resolve(actor.stable_user_id) / "delivery-results"
        )
        durable_response = delivery_store.load(
            request_id, delivery_store.fingerprint(record["message"], MAIN_CONVERSATION_ID)
        )
        if durable_response is None or durable_response != record["response"]:
            raise RuntimeError("durable_replay_receipt_missing_or_mismatched")
        before_reload = _physical_snapshot(vault)
        diag_dir = (
            ConversationRootResolver(state_root).resolve(actor.stable_user_id)
            / "delivery-results"
            / "diagnostics"
        )
        diagnostics_before = sorted(path.name for path in diag_dir.glob("*") if path.is_file())
        started = time.monotonic()
        with _ResourceSampler(case_root) as sampler:
            reloaded = build_runtime_from_environment()
            paths = sorted(reloaded.vault_repository.list_markdown_paths())
            expected_paths = sorted(record["physical_manifest_after"])
            if paths != expected_paths:
                raise RuntimeError("reload_markdown_path_mismatch")
            replay = reloaded.execute_product(
                record["message"], request_id, MAIN_CONVERSATION_ID, actor
            )
            after_reload = _physical_snapshot(vault)
            diagnostics_after = sorted(path.name for path in diag_dir.glob("*") if path.is_file())
            replay_unchanged = before_reload == after_reload
            same_effect = _snapshot_hashes(after_reload) == record["physical_manifest_after"]
            same_response = (
                _replay_response_matches(record["response"], replay)
                and replay.get("delivery_replayed") is True
            )
            no_new_diagnostics = diagnostics_before == diagnostics_after
            from odyssey_core.context import ContextIndex
            from odyssey_core.semantic import SemanticEntityIndex
            from odyssey_runtime.index_startup import indexes_reusable

            context_index = ContextIndex(runtime_root / "context.sqlite3")
            semantic_index = SemanticEntityIndex(runtime_root / "semantic.sqlite3")
            indexes_valid = indexes_reusable(
                reloaded.vault_repository,
                reloaded.canonical_schema,
                reloaded.notes_embedder,
                context_index,
                semantic_index,
            )
            index_content_hashes = _index_content_hashes(runtime_root)
            same_indexes = indexes_valid and same_effect
            if (
                not replay_unchanged
                or not same_effect
                or not same_response
                or not no_new_diagnostics
                or not same_indexes
            ):
                raise RuntimeError(
                    "reload_replay_or_effect_mismatch:"
                    f"paths={paths == expected_paths};same_effect={same_effect};"
                    f"replay_unchanged={replay_unchanged};same_response={same_response};"
                    f"no_new_diagnostics={no_new_diagnostics};indexes_reusable={indexes_valid};"
                    f"response_differences={_value_differences(record['response'], replay)}"
                )
            resource_evidence = sampler.evidence()
        record["reload_pending"] = False
        record["outcome"] = "completed"
        record["replay"] = replay
        record["reload"] = {
            "markdown_paths_match": True,
            "same_effect_hashes": True,
            "replay_unchanged": True,
            "durable_response_matches": True,
            "replayed_response_matches": True,
            "delivery_replayed": True,
            "no_new_diagnostics_or_provider_calls": True,
            "indexes_reusable_against_same_note_hashes": True,
            "index_content_sha256": index_content_hashes,
            "execution_process_exited": True,
            "semantic_index": str((runtime_root / "semantic.sqlite3").relative_to(case_root)),
            "context_index": str((runtime_root / "context.sqlite3").relative_to(case_root)),
            "note_count": len(paths),
            "pid": os.getpid(),
            "elapsed_ms": (time.monotonic() - started) * 1000,
            "resources": resource_evidence,
        }
        record["process_evidence"].append(
            {"phase": "reload", "pid": os.getpid(), "resources": resource_evidence}
        )
        if shared_embedder_socket:
            record.setdefault("shared_embedder_processes", []).append(
                reloaded.notes_embedder.evidence()
            )
        _save(target, record)
        print(case_id, "completed", record["response"].get("status"), target, flush=True)
        return
    if case_root.exists():
        raise SystemExit(f"Evidence already exists: {case_root}")
    case_root.mkdir(parents=True)
    vault = case_root / "vault"
    vault.mkdir()
    for row in fixture_rows:
        target = vault / row.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(fixtures._markdown(row, schema), encoding="utf-8")
    fixtures._git(vault, "init", "--quiet")
    fixtures._git(
        vault,
        "-c",
        "user.name=Odyssey synthetic fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "add",
        ".",
    )
    fixtures._git(
        vault,
        "-c",
        "user.name=Odyssey synthetic fixture",
        "-c",
        "user.email=fixture@example.invalid",
        "commit",
        "--quiet",
        "-m",
        f"synthetic baseline {case_id}",
    )
    schema_path = case_root / "note-schema.json"
    schema_path.write_text(
        json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    runtime_root, state_root, pending_root = (
        case_root / "runtime",
        case_root / "state",
        case_root / "pending",
    )
    for item in (runtime_root, state_root, pending_root):
        item.mkdir()
    actor = AuthenticatedActorContext("00000000-0000-4000-8000-000000000001")
    actor_note = next((row.note_id for row in fixture_rows if row.note_id == "alex-test"), None)
    if actor_note is not None:
        SelfBindingRepository(state_root, fixtures.VaultRepository(vault), schema).bind(
            actor.stable_user_id, actor_note
        )
    expected_ids = sorted(row.note_id for row in fixture_rows)
    prior_path = (
        Path(
            "docs/experiments/results/global-backend-certification-20261205/provider-approved-first-pass"
        )
        / f"{case_id}.json"
    )
    if prior_path.exists():
        prior_ids = sorted(json.loads(prior_path.read_text())["fixture"]["note_ids"])
    elif manifest_path is not None and challenge.get("expected_fixture_note_ids") is not None:
        prior_ids = sorted(challenge["expected_fixture_note_ids"])
    else:
        raise RuntimeError(f"missing_frozen_fixture_ids:{case_id}")
    if expected_ids != prior_ids:
        raise RuntimeError(f"synthetic_fixture_mismatch:{case_id}")
    request_id = f"backend-{case_id.lower()}"
    record = {
        "case_id": case_id,
        "message": case["message"],
        "scope": "canonical RuntimeComposition.execute_product; synthetic isolated vault; live provider",
        "request_id": request_id,
        "actor_id": actor.stable_user_id,
        "fixture_note_ids": expected_ids,
        "fixture_paths": sorted(row.path for row in fixture_rows),
        "outcome": "fixture_ready",
    }
    target = case_root / "evidence.json"
    _save(target, record)

    # All runtime-owned mutable roots are case-local and the synthetic clock is explicit.
    for name, value in {
        "ODYSSEY_VAULT_ROOT": str(vault),
        "ODYSSEY_RUNTIME_ROOT": str(runtime_root),
        "ODYSSEY_STATE_ROOT": str(state_root),
        "ODYSSEY_PENDING_ROOT": str(pending_root),
        "ODYSSEY_SCHEMA_PATH": str(schema_path),
        "ODYSSEY_SYNTHETIC_WRITE_PIPELINE": "1",
        "ODYSSEY_TEST_CLOCK_NOW": "2026-11-14T12:00:00+01:00",
        "TZ": "Europe/Paris",
        "ODYSSEY_ACTOR": actor.stable_user_id,
    }.items():
        os.environ[name] = value
    if case.get("reminder_notes"):
        os.environ["ODYSSEY_REMINDER_NOTES"] = "1"
    mutable_roots = [
        Path(os.environ[name]).resolve()
        for name in (
            "ODYSSEY_VAULT_ROOT",
            "ODYSSEY_RUNTIME_ROOT",
            "ODYSSEY_STATE_ROOT",
            "ODYSSEY_PENDING_ROOT",
        )
    ]
    if any(not item.is_relative_to(case_root) for item in mutable_roots):
        raise RuntimeError("runtime_root_escaped_case_fixture")
    with _ResourceSampler(case_root) as sampler:
        try:
            runtime = build_runtime_from_environment()
        except Exception as error:
            _save(
                target,
                {
                    **record,
                    "outcome": "runtime_build_error",
                    "error_type": type(error).__name__,
                    "error": str(error),
                },
            )
            print(case_id, "runtime_build_error", type(error).__name__, target, flush=True)
            return
        if prepare_only:
            record.update(
                outcome="isolated_runtime_ready",
                runtime_roots=[str(item.relative_to(case_root)) for item in mutable_roots],
                indexed_notes=len(runtime.vault_repository.list_markdown_paths()),
                process_evidence=[
                    {"phase": "prepare_only", "pid": os.getpid(), "resources": sampler.evidence()}
                ],
            )
            _save(target, record)
            print(case_id, record["outcome"], target, flush=True)
            return

        origin_kwargs = (
            {"external_principal": None, "origin_note_id": case["origin_note_id"]}
            if case.get("origin_note_id")
            else {}
        )
        conversation_id = MAIN_CONVERSATION_ID
        if case.get("review_of"):
            conversation_id = _open_synthetic_review(
                runtime, state_root, actor, case["review_of"], MAIN_CONVERSATION_ID
            )
            record["review_conversation_id"] = conversation_id
        if case.get("create_from_reference"):
            _seed_reference_history(state_root, actor, case["create_from_reference"])

            def deliver():
                return _create_from_reference(
                    runtime, actor, case["create_from_reference"], case["message"], request_id
                )
        elif case.get("mnemosyne_message"):
            message_id = _seed_mnemosyne_message(
                runtime, state_root, actor, case["mnemosyne_message"]
            )

            def deliver():
                nonlocal conversation_id  # later reads look in Mnemósine's answer thread
                answered = runtime.mnemosyne_answer(
                    actor.stable_user_id, message_id, case["message"], request_id, actor
                )
                conversation_id = runtime.mnemosyne_state(actor.stable_user_id)["messages"][0][
                    "conversation_id"
                ]
                record["mnemosyne_conversation_id"] = conversation_id
                return answered
        else:

            def deliver():
                return runtime.execute_product(
                    case["message"], request_id, conversation_id, actor, **origin_kwargs
                )

        before = _physical_snapshot(vault)
        started = time.monotonic()
        try:
            response = deliver()
        except Exception as error:
            diag_dir = (
                ConversationRootResolver(state_root).resolve(actor.stable_user_id)
                / "delivery-results"
                / "diagnostics"
            )
            partial_diagnostics = [
                json.loads(p.read_text()) for p in sorted(diag_dir.glob("*.partial.json"))
            ]
            _save(
                target,
                {
                    **record,
                    "outcome": "runtime_error",
                    "error_type": type(error).__name__,
                    "error": str(error),
                    "diagnostic_records": partial_diagnostics,
                    "elapsed_ms": (time.monotonic() - started) * 1000,
                },
            )
            print(case_id, "runtime_error", type(error).__name__, target, flush=True)
            return
        elapsed_ms = (time.monotonic() - started) * 1000
        after_first = _physical_snapshot(vault)
        _save(
            target,
            {
                **record,
                "outcome": "runtime_returned",
                "response": response,
                "elapsed_ms": elapsed_ms,
                "physical_note_diff": {
                    path: {"before": before.get(path), "after": after_first.get(path)}
                    for path in sorted(set(before) | set(after_first))
                    if before.get(path) != after_first.get(path)
                },
                "physical_manifest_before": _snapshot_hashes(before),
                "physical_manifest_after": _snapshot_hashes(after_first),
                "created_paths": sorted(set(after_first) - set(before)),
                "removed_paths": sorted(set(before) - set(after_first)),
                "git_head": fixtures._git(vault, "rev-parse", "HEAD"),
                "git_status": fixtures._git(vault, "status", "--porcelain"),
                "git_log": fixtures._git(vault, "log", "--oneline", "-3"),
            },
        )
        # Same-ID replay must return the persisted delivery without another provider call.
        replay = deliver()
        after_replay = _physical_snapshot(vault)
        diag_dir = (
            ConversationRootResolver(state_root).resolve(actor.stable_user_id)
            / "delivery-results"
            / "diagnostics"
        )
        partial_diagnostics = [
            json.loads(p.read_text()) for p in sorted(diag_dir.glob("*.partial.json"))
        ]
        if after_first != after_replay:
            raise RuntimeError("same_id_replay_changed_physical_effect")
        from odyssey_core.context import ContextIndex
        from odyssey_core.semantic import SemanticEntityIndex
        from odyssey_runtime.index_startup import indexes_reusable

        index_valid = indexes_reusable(
            runtime.vault_repository,
            runtime.canonical_schema,
            runtime.notes_embedder,
            ContextIndex(runtime_root / "context.sqlite3"),
            SemanticEntityIndex(runtime_root / "semantic.sqlite3"),
        )
        if not index_valid:
            raise RuntimeError("execution_indexes_not_reusable")
        index_content_sha256 = _index_content_hashes(runtime_root)
        shared_embedder_processes = (
            [runtime.notes_embedder.evidence()] if shared_embedder_socket else []
        )
        outcome = "reload_pending" if defer_reload else "completed"
        _save(
            target,
            {
                **record,
                "outcome": outcome,
                "reload_pending": defer_reload,
                "response": response,
                "replay": replay,
                "elapsed_ms": elapsed_ms,
                "physical_note_diff": {
                    path: {"before": before.get(path), "after": after_first.get(path)}
                    for path in sorted(set(before) | set(after_first))
                    if before.get(path) != after_first.get(path)
                },
                "physical_manifest_before": _snapshot_hashes(before),
                "physical_manifest_after": _snapshot_hashes(after_first),
                "replay_unchanged": after_first == after_replay,
                "created_paths": sorted(set(after_replay) - set(before)),
                "removed_paths": sorted(set(before) - set(after_replay)),
                "git_head": fixtures._git(vault, "rev-parse", "HEAD"),
                "git_status": fixtures._git(vault, "status", "--porcelain"),
                "git_log": fixtures._git(vault, "log", "--oneline", "-3"),
                "diagnostic_records": partial_diagnostics,
                "index_content_sha256": index_content_sha256,
                "shared_embedder_processes": shared_embedder_processes,
                "process_evidence": [
                    {
                        "phase": "execution_replay",
                        "pid": os.getpid(),
                        "resources": sampler.evidence(),
                    }
                ],
            },
        )
        if defer_reload:
            print(case_id, "reload_pending", target, flush=True)
            return
        reloaded = build_runtime_from_environment()
        if sorted(reloaded.vault_repository.list_markdown_paths()) != sorted(
            runtime.vault_repository.list_markdown_paths()
        ):
            raise RuntimeError("reload_markdown_path_mismatch")
        record = json.loads(target.read_text(encoding="utf-8"))
        record["reload"] = {
            "markdown_paths_match": True,
            "semantic_index": str((runtime_root / "semantic.sqlite3").relative_to(case_root)),
            "context_index": str((runtime_root / "context.sqlite3").relative_to(case_root)),
            "note_count": len(reloaded.vault_repository.list_markdown_paths()),
        }
        _save(target, record)
        print(case_id, "completed", response.get("status"), target, flush=True)


def _physical_snapshot(vault: Path) -> dict[str, str]:
    return {
        str(path.relative_to(vault)): path.read_bytes().decode("utf-8")
        for path in sorted(vault.rglob("*.md"))
    }


def _snapshot_hashes(values: dict[str, str]) -> dict[str, str]:
    return {name: hashlib.sha256(text.encode("utf-8")).hexdigest() for name, text in values.items()}


def _index_content_hashes(runtime_root: Path) -> dict[str, str]:
    result = {}
    for name in ("semantic", "context"):
        with sqlite3.connect(f"file:{runtime_root / f'{name}.sqlite3'}?mode=ro", uri=True) as db:
            metadata = dict(db.execute("SELECT key, value FROM metadata"))
        result[name] = metadata["content_digest"]
    return result


def _value_differences(left: object, right: object, prefix: str = "") -> list[str]:
    if isinstance(left, dict) and isinstance(right, dict):
        differences = []
        for key in sorted(set(left) | set(right)):
            path = f"{prefix}.{key}" if prefix else str(key)
            if key not in left or key not in right:
                differences.append(path)
            else:
                differences.extend(_value_differences(left[key], right[key], path))
        return differences
    if isinstance(left, list) and isinstance(right, list):
        if len(left) != len(right):
            return [prefix]
        return [
            path
            for index, (a, b) in enumerate(zip(left, right, strict=True))
            for path in _value_differences(a, b, f"{prefix}[{index}]")
        ]
    return [] if left == right else [prefix]


def _replay_response_matches(original: object, replay: object) -> bool:
    if not isinstance(original, dict) or not isinstance(replay, dict):
        return original == replay
    original_value = {key: value for key, value in original.items() if key != "delivery_replayed"}
    replay_value = {key: value for key, value in replay.items() if key != "delivery_replayed"}
    return original_value == replay_value


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--backend":
        flags = sys.argv[5:]
        run_backend(
            sys.argv[2],
            sys.argv[3] if len(sys.argv) > 3 and sys.argv[3] != "-" else None,
            sys.argv[4],
            prepare_only="--prepare-only" in flags,
            defer_reload="--defer-reload" in flags,
            reload_only="--reload-only" in flags,
            shared_embedder_socket=next(
                (x.split("=", 1)[1] for x in flags if x.startswith("--shared-embedder-socket=")),
                None,
            ),
            fixture_case_id=next(
                (x.split("=", 1)[1] for x in flags if x.startswith("--fixture-case-id=")), None
            ),
        )
    else:
        main(*sys.argv[1:])
