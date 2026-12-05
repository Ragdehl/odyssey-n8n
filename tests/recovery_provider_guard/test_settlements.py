"""Regression tests for observed-usage accounting and historical reconciliation."""
from __future__ import annotations

import io
import json
import os
import sqlite3
import tempfile
import unittest
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from tests.recovery_provider_guard import guard, reconcile
from tests.recovery_provider_guard.settlements import (
    conservative_cost_micros,
    observed_usage,
    record_settlement,
)

def fake_env(root: Path, cap: str = "7.00") -> tuple[Path, Path]:
    auth = root / "authorization.json"
    auth.write_text(json.dumps({
        "schema": "odyssey-cleanroom-budget-authorization-v1",
        "cleanroom_new_spend_cap_usd": cap,
        "incremental_authorized_usd": cap,
        "minimum_attempt_reservation_usd": "0.25",
        "new_spend_requires_atomic_ledger_update": True,
    }))
    receipts = root / "receipts"
    receipts.mkdir()
    return auth, receipts


def fake_sdk(response, calls: list):
    class Responses:
        def create(self, **kwargs):
            calls.append(kwargs)
            if isinstance(response, BaseException):
                raise response
            return response
    return SimpleNamespace(resources=SimpleNamespace(responses=SimpleNamespace(Responses=Responses)))


def events(receipts: Path) -> list[dict]:
    return guard._load_events(receipts)


def sample_usage(input_tokens=9851, output_tokens=180):
    return {
        "input_tokens": input_tokens,
        "cached_input_tokens": 0,
        "output_tokens": output_tokens,
    }


class SettlementTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.env_before = {key: os.environ.get(key) for key in (
            "ODYSSEY_SYNTHETIC_PROVIDER_GUARD",
            "ODYSSEY_SYNTHETIC_BUDGET_AUTHORIZATION",
            "ODYSSEY_SYNTHETIC_BUDGET_RECEIPTS",
            "ODYSSEY_SYNTHETIC_BUDGET_MAX_NEW_CALLS",
        )}

    def tearDown(self):
        for key, value in self.env_before.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.temp.cleanup()

    def configure(self, cap="7.00"):
        auth, receipts = fake_env(self.root, cap)
        os.environ["ODYSSEY_SYNTHETIC_PROVIDER_GUARD"] = "1"
        os.environ["ODYSSEY_SYNTHETIC_BUDGET_AUTHORIZATION"] = str(auth)
        os.environ["ODYSSEY_SYNTHETIC_BUDGET_RECEIPTS"] = str(receipts)
        os.environ.pop("ODYSSEY_SYNTHETIC_BUDGET_MAX_NEW_CALLS", None)
        return receipts

    def test_official_luna_pricing_and_upper_bound(self):
        self.assertEqual(conservative_cost_micros("gpt-5.6-luna", sample_usage()), 2405)
        self.assertEqual(conservative_cost_micros("gpt-5.6-sol", sample_usage(13175, 191)), 62172)
        self.assertIsNone(conservative_cost_micros("unexpected", sample_usage()))

    def test_unknown_usage_remains_held(self):
        self.assertIsNone(observed_usage({"model": "gpt-5.6-luna", "usage": {
            "input_tokens": 800, "output_tokens": 30
        }}, "gpt-5.6-luna"))
        self.assertIsNone(conservative_cost_micros("gpt-5.6-sol", sample_usage(273_000, 1)))
        self.assertIsNone(conservative_cost_micros("gpt-5.6-sol", sample_usage(60_000, 4_096)))
        self.assertIsNone(conservative_cost_micros("gpt-5.6-luna", {
            "input_tokens": 10, "cached_input_tokens": 11, "output_tokens": 1
        }))

    def test_sdk_success_settles_with_response_evidence(self):
        receipts = self.configure()
        response = SimpleNamespace(
            model="gpt-5.6-luna", id="resp_fixture_luna",
            usage=SimpleNamespace(
                input_tokens=9851, output_tokens=180,
                input_tokens_details=SimpleNamespace(cached_tokens=0),
            ),
        )
        calls = []
        sdk = fake_sdk(response, calls)
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *_a, **_k: "noop"))
        actual = sdk.resources.responses.Responses().create(
            model="gpt-5.6-luna", input="synthetic", max_output_tokens=128
        )
        self.assertIs(actual, response)
        e = events(receipts)
        self.assertEqual([x["kind"] for x in e], ["reserved", "settled"])
        self.assertEqual(e[1]["micros"], 2405)
        self.assertEqual(e[1]["attempt_id"], e[0]["attempt_id"])
        self.assertEqual(e[1]["response_id"], "resp_fixture_luna")

    def test_local_function_usage_settles_but_hosted_tool_usage_stays_held(self):
        receipts = self.configure()
        response = {"model": "gpt-5.6-luna", "id": "resp_fixture", "usage": sample_usage()}
        sdk = fake_sdk(response, [])
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "noop"))
        create = sdk.resources.responses.Responses().create
        req = dict(model="gpt-5.6-luna", input="synthetic", max_output_tokens=128)
        create(**req, tools=[{"type": "function", "name": "execute_sql"}])
        create(**req, tools=[{"type": "web_search"}])
        self.assertEqual([e["kind"] for e in events(receipts)], ["reserved", "settled", "reserved"])
        self.assertEqual(events(receipts)[1]["micros"], 2405)

    def test_sdk_failure_retains_full_reservation(self):
        receipts = self.configure()
        sdk = fake_sdk(ConnectionError("test error"), [])
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "noop"))
        with self.assertRaises(ConnectionError):
            sdk.resources.responses.Responses().create(
                model="gpt-5.6-luna", input="synthetic", max_output_tokens=128
            )
        e = events(receipts)
        self.assertEqual(len(e), 1)
        self.assertEqual(e[0]["micros"], 250_000)

    def test_settled_budget_reopens_capacity_without_overriding_cap(self):
        receipts = self.configure("0.30")
        response = {
            "model": "gpt-5.6-luna", "id": "resp_fixture",
            "usage": sample_usage(9851, 180),
        }
        sdk = fake_sdk(response, [])
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "noop"))
        req = dict(model="gpt-5.6-luna", input="synthetic", max_output_tokens=128)
        sdk.resources.responses.Responses().create(**req)
        sdk.resources.responses.Responses().create(**req)
        self.assertEqual([e["kind"] for e in events(receipts)], [
            "reserved", "settled", "reserved", "settled",
        ])

    def test_unsettled_attempt_prevents_false_budget_release(self):
        receipts = self.configure("0.30")
        sdk = fake_sdk({"model": "gpt-5.6-luna", "usage": None}, [])
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "noop"))
        req = dict(model="gpt-5.6-luna", input="synthetic", max_output_tokens=128)
        sdk.resources.responses.Responses().create(**req)
        with self.assertRaises(RuntimeError):
            sdk.resources.responses.Responses().create(**req)
        self.assertEqual(len(events(receipts)), 1)

    def test_urllib_context_read_settles_without_consuming_body_in_guard(self):
        receipts = self.configure()
        body = json.dumps({
            "id": "resp_fixture_http", "model": "gpt-5.6-luna",
            "usage": sample_usage(9851, 180),
        }).encode()
        fake_transport = SimpleNamespace(urlopen=lambda *_args, **_kwargs: io.BytesIO(body))
        guard.install(sdk_module=fake_sdk({"ok": True}, []), url_module=fake_transport)
        request = urllib.request.Request(
            "https://api.openai.com/v1/responses", method="POST",
            data=json.dumps({
                "model": "gpt-5.6-luna", "input": "synthetic",
                "max_output_tokens": 128,
            }).encode(),
        )
        with fake_transport.urlopen(request) as response:
            self.assertEqual(response.read(), body)
        self.assertEqual([e["kind"] for e in events(receipts)], ["reserved", "settled"])
        self.assertEqual(events(receipts)[1]["micros"], 2405)

    def test_empty_or_partial_response_does_not_release(self):
        receipts = self.configure()
        fake_transport = SimpleNamespace(urlopen=lambda *_a, **_kw: io.BytesIO(b"{}"))
        guard.install(sdk_module=fake_sdk({}, []), url_module=fake_transport)
        request = urllib.request.Request(
            "https://api.openai.com/v1/responses", method="POST",
            data=json.dumps({
                "model": "gpt-5.6-luna", "input": "synthetic",
                "max_output_tokens": 128,
            }).encode(),
        )
        with fake_transport.urlopen(request) as response:
            self.assertEqual(response.read(), b"{}")
        self.assertEqual(len(events(receipts)), 1)

    def test_idempotent_settlement_event(self):
        receipts = self.configure()
        guard._reserve(receipts, self.root / "authorization.json", "one", 0)
        self.assertTrue(record_settlement(
            receipts, "one", "gpt-5.6-luna", sample_usage(),
            response_id="resp_fixture",
        ))
        self.assertFalse(record_settlement(
            receipts, "one", "gpt-5.6-luna", sample_usage(),
            response_id="resp_fixture",
        ))
        self.assertEqual(len(events(receipts)), 2)

    def test_reconcile_requires_one_execution_and_exact_usage_count(self):
        receipts = self.configure()
        guard._reserve(receipts, self.root / "authorization.json", "synthetic-one", 0)
        eventfile = next(receipts.glob("event-*.json"))
        now = datetime.now(timezone.utc)
        os.utime(eventfile, (now.timestamp(), now.timestamp()))
        db = self.root / "cleanroom.db"
        con = sqlite3.connect(db)
        con.executescript("""
        CREATE TABLE execution_entity(id INTEGER, startedAt TEXT, stoppedAt TEXT);
        CREATE TABLE execution_data(executionId INTEGER, data TEXT);
        """)
        q = [None, None, None, "gpt-5.6-luna", sample_usage(), "resp_test_1"]
        q[0] = {"model": "3", "usage": "4", "response_id": "5"}
        con.execute("INSERT INTO execution_entity VALUES(?,?,?)", (
            1, (now-timedelta(seconds=3)).strftime("%Y-%m-%d %H:%M:%S.%f"),
            (now+timedelta(seconds=3)).strftime("%Y-%m-%d %H:%M:%S.%f"),
        ))
        con.execute("INSERT INTO execution_data VALUES(?,?)", (1,json.dumps(q)))
        con.commit()
        con.close()
        matched, summary = reconcile.plan(receipts, db)
        self.assertEqual(len(matched), 1)
        self.assertEqual(matched[0]["settlement_micros"], 2405)
        self.assertEqual(summary["ambiguous_executions"], [])
        self.assertEqual(len(events(receipts)), 1)  # dry-run is read-only

    def test_pricing_does_not_settle_unknown_model(self):
        receipts = self.configure()
        sdk = fake_sdk({"model": "gpt-5.6-sol", "usage": sample_usage()}, [])
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "noop"))
        sdk.resources.responses.Responses().create(
            model="gpt-5.6-luna", input="synthetic", max_output_tokens=128
        )
        self.assertEqual(len(events(receipts)), 1)


if __name__ == "__main__":
    unittest.main()
