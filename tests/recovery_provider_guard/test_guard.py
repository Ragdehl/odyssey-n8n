from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from tests.recovery_provider_guard import guard


def fixture(tmp_path: Path, cap: str = "2.00") -> tuple[Path, Path]:
    auth = tmp_path / "authorization.json"
    auth.write_text(
        json.dumps(
            {
                "schema": "odyssey-cleanroom-budget-authorization-v1",
                "cleanroom_new_spend_cap_usd": cap,
                "incremental_authorized_usd": cap,
                "minimum_attempt_reservation_usd": 0.25,
                "new_spend_requires_atomic_ledger_update": True,
            }
        )
    )
    receipts = tmp_path / "receipts"
    receipts.mkdir()
    os.environ["ODYSSEY_SYNTHETIC_PROVIDER_GUARD"] = "1"
    os.environ["ODYSSEY_SYNTHETIC_BUDGET_AUTHORIZATION"] = str(auth)
    os.environ["ODYSSEY_SYNTHETIC_BUDGET_RECEIPTS"] = str(receipts)
    return auth, receipts


def sdk_fake(calls: list[dict]) -> Any:
    class Responses:
        def create(self, **kwargs):
            calls.append(kwargs)
            return {"ok": True}

    return SimpleNamespace(
        resources=SimpleNamespace(responses=SimpleNamespace(Responses=Responses))
    )


def payload() -> dict:
    return {"model": "gpt-5.6-sol", "input": "synthetic", "max_output_tokens": 128}


def reservations(receipts: Path) -> list[dict]:
    return [json.loads(path.read_text()) for path in receipts.glob("event-*.json")]


def write_reservation(receipts: Path, sequence: int, attempt_id: str) -> None:
    (receipts / f"event-{sequence:08x}-0000-4000-8000-{sequence:012x}.json").write_text(
        json.dumps(
            {
                "sequence": sequence,
                "kind": "reserved",
                "attempt_id": attempt_id,
                "micros": guard.RESERVATION_MICROS,
            }
        )
    )


class ProviderGuardTests(unittest.TestCase):
    def setUp(self):
        self.previous_env = {
            key: os.environ.get(key)
            for key in (
                "ODYSSEY_SYNTHETIC_PROVIDER_GUARD",
                "ODYSSEY_SYNTHETIC_BUDGET_AUTHORIZATION",
                "ODYSSEY_SYNTHETIC_BUDGET_RECEIPTS",
                "ODYSSEY_SYNTHETIC_BUDGET_MAX_NEW_CALLS",
                "ODYSSEY_SYNTHETIC_WRITE_PIPELINE",
            )
        }
        self.temp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.temp.name)

    def tearDown(self):
        for key, value in self.previous_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        self.temp.cleanup()

    def test_guard_is_inert_without_explicit_synthetic_environment(self):
        os.environ.pop("ODYSSEY_SYNTHETIC_PROVIDER_GUARD", None)
        original = urllib.request.urlopen
        guard.install(sdk_module=SimpleNamespace())
        self.assertIs(urllib.request.urlopen, original)

    def test_sdk_and_urllib_each_require_auth_and_reserve(self):
        _, receipts = fixture(self.tmp_path)
        sdk_calls: list[dict] = []
        sdk = sdk_fake(sdk_calls)
        url_calls: list[object] = []
        fake_url = SimpleNamespace(urlopen=lambda *a, **k: url_calls.append(a[0]) or "ok")
        guard.install(sdk_module=sdk, url_module=fake_url)

        self.assertEqual(sdk.resources.responses.Responses().create(**payload()), {"ok": True})
        req = urllib.request.Request(
            "https://api.openai.com/v1/responses",
            data=json.dumps(payload()).encode(),
            method="POST",
        )
        req.add_header("Idempotency-Key", "attempt-one-call-one")
        self.assertEqual(fake_url.urlopen(req), "ok")
        self.assertEqual(len(sdk_calls), len(url_calls))
        self.assertEqual(len(reservations(receipts)), 2)

    def test_explicit_guard_without_authorization_fails_closed(self):
        os.environ["ODYSSEY_SYNTHETIC_PROVIDER_GUARD"] = "1"
        os.environ.pop("ODYSSEY_SYNTHETIC_BUDGET_AUTHORIZATION", None)
        os.environ.pop("ODYSSEY_SYNTHETIC_BUDGET_RECEIPTS", None)
        with self.assertRaises(RuntimeError):
            guard.install(sdk_module=SimpleNamespace())

    def test_cap_rejects_sixth_before_egress_for_both_transports(self):
        _, receipts = fixture(self.tmp_path)
        calls: list[dict] = []
        sdk = sdk_fake(calls)
        url_calls: list[object] = []
        fake_url = SimpleNamespace(urlopen=lambda *a, **k: url_calls.append(a[0]) or "sent")
        guard.install(sdk_module=sdk, url_module=fake_url)
        create = sdk.resources.responses.Responses().create
        for _ in range(3):
            create(**payload())
        request_data = json.dumps(payload()).encode()
        for index in range(2):
            req = urllib.request.Request(
                "https://api.openai.com/v1/responses", data=request_data, method="POST"
            )
            req.add_header("Idempotency-Key", f"mixed-{index}")
            fake_url.urlopen(req)
        with self.assertRaises(RuntimeError):
            req = urllib.request.Request(
                "https://api.openai.com/v1/responses", data=request_data, method="POST"
            )
            req.add_header("Idempotency-Key", "mixed-sixth")
            fake_url.urlopen(req)
        self.assertEqual(len(calls), 3)
        self.assertEqual(len(url_calls), 2)
        self.assertEqual(len(reservations(receipts)), 5)

    def test_string_authorization_and_historical_reservations_allow_five_more_calls(self):
        auth, receipts = fixture(self.tmp_path)
        auth.write_text(
            json.dumps(
                {
                    "schema": "odyssey-cleanroom-budget-authorization-v1",
                    "cleanroom_new_spend_cap_usd": "2.00",
                    "incremental_authorized_usd": "2.00",
                    "minimum_attempt_reservation_usd": "0.25",
                    "new_spend_requires_atomic_ledger_update": True,
                }
            )
        )
        for sequence, attempt_id in enumerate(
            ("preflight-old", "provider-old", "preflight-older"), start=1
        ):
            write_reservation(receipts, sequence, attempt_id)

        calls: list[dict] = []
        sdk = sdk_fake(calls)
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"))
        create = sdk.resources.responses.Responses().create
        for _ in range(5):
            create(**payload())
        with self.assertRaises(RuntimeError):
            create(**payload())

        self.assertEqual(len(calls), 5)
        self.assertEqual(len(reservations(receipts)), 8)

    def test_synthetic_call_limit_can_only_narrow_the_default(self):
        _, receipts = fixture(self.tmp_path, "7.00")
        os.environ["ODYSSEY_SYNTHETIC_BUDGET_MAX_NEW_CALLS"] = "3"
        sdk = sdk_fake([])
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"))
        create = sdk.resources.responses.Responses().create

        for _ in range(3):
            create(**payload())
        with self.assertRaises(RuntimeError):
            create(**payload())
        self.assertEqual(len(reservations(receipts)), 3)

    def test_synthetic_call_limit_rejects_above_twelve_and_without_write_pipeline(self):
        fixture(self.tmp_path, "7.00")
        os.environ["ODYSSEY_SYNTHETIC_BUDGET_MAX_NEW_CALLS"] = "6"
        with self.assertRaises(RuntimeError):
            guard.install(
                sdk_module=sdk_fake([]),
                url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"),
            )

        for invalid in ("abc", "-1", "5.5"):
            os.environ["ODYSSEY_SYNTHETIC_BUDGET_MAX_NEW_CALLS"] = invalid
            with self.subTest(invalid=invalid), self.assertRaises(RuntimeError):
                guard.install(
                    sdk_module=sdk_fake([]),
                    url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"),
                )

        os.environ["ODYSSEY_SYNTHETIC_WRITE_PIPELINE"] = "1"
        os.environ["ODYSSEY_SYNTHETIC_BUDGET_MAX_NEW_CALLS"] = "13"
        with self.assertRaises(RuntimeError):
            guard.install(
                sdk_module=sdk_fake([]),
                url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"),
            )

    def test_explicit_write_limit_allows_twelve_and_rejects_thirteenth(self):
        _, receipts = fixture(self.tmp_path, "12.00")
        os.environ["ODYSSEY_SYNTHETIC_WRITE_PIPELINE"] = "1"
        os.environ["ODYSSEY_SYNTHETIC_BUDGET_MAX_NEW_CALLS"] = "12"
        calls: list[dict] = []
        sdk = sdk_fake(calls)
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"))
        create = sdk.resources.responses.Responses().create
        for _ in range(12):
            create(**payload())
        with self.assertRaises(RuntimeError):
            create(**payload())
        self.assertEqual(len(calls), 12)
        self.assertEqual(len(reservations(receipts)), 12)

    def test_explicit_write_limit_allows_six_sequential_calls(self):
        _, receipts = fixture(self.tmp_path, "12.00")
        os.environ["ODYSSEY_SYNTHETIC_WRITE_PIPELINE"] = "1"
        os.environ["ODYSSEY_SYNTHETIC_BUDGET_MAX_NEW_CALLS"] = "12"
        calls: list[dict] = []
        sdk = sdk_fake(calls)
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"))
        create = sdk.resources.responses.Responses().create
        for _ in range(6):
            create(**payload())
        self.assertEqual(len(calls), 6)
        self.assertEqual(len(reservations(receipts)), 6)

    def test_default_limit_remains_five_with_write_pipeline_selected(self):
        _, receipts = fixture(self.tmp_path, "12.00")
        os.environ["ODYSSEY_SYNTHETIC_WRITE_PIPELINE"] = "1"
        sdk = sdk_fake([])
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"))
        create = sdk.resources.responses.Responses().create
        for _ in range(5):
            create(**payload())
        with self.assertRaises(RuntimeError):
            create(**payload())
        self.assertEqual(len(reservations(receipts)), 5)

    def test_economic_cap_still_rejects_with_twelve_call_limit(self):
        _, receipts = fixture(self.tmp_path, "0.25")
        os.environ["ODYSSEY_SYNTHETIC_WRITE_PIPELINE"] = "1"
        os.environ["ODYSSEY_SYNTHETIC_BUDGET_MAX_NEW_CALLS"] = "12"
        calls: list[dict] = []
        sdk = sdk_fake(calls)
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"))
        create = sdk.resources.responses.Responses().create
        create(**payload())
        with self.assertRaises(RuntimeError):
            create(**payload())
        self.assertEqual(len(calls), 1)
        self.assertEqual(len(reservations(receipts)), 1)

    def test_seven_dollar_cap_accepts_authorized_reservations(self):
        _, receipts = fixture(self.tmp_path, "7.00")
        sdk = sdk_fake([])
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"))
        sdk.resources.responses.Responses().create(**payload())
        self.assertEqual(len(reservations(receipts)), 1)

    def test_twelve_dollar_authorization_is_accepted_after_user_increase(self):
        auth, receipts = fixture(self.tmp_path, "12.00")
        self.assertEqual(guard._validated_cap_micros(json.loads(auth.read_text())), 12_000_000)
        sdk = sdk_fake([])
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"))
        sdk.resources.responses.Responses().create(**payload())
        self.assertEqual(len(reservations(receipts)), 1)

    def test_cap_above_thirteen_dollars_is_clamped(self):
        auth, _ = fixture(self.tmp_path, "13.01")
        self.assertEqual(guard._validated_cap_micros(json.loads(auth.read_text())), 13_000_000)

    def test_incremental_authorization_must_match_cap(self):
        auth, _ = fixture(self.tmp_path, "7.00")
        data = json.loads(auth.read_text())
        data["incremental_authorized_usd"] = "6.00"
        auth.write_text(json.dumps(data))
        sdk = sdk_fake([])
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"))
        with self.assertRaises(RuntimeError):
            sdk.resources.responses.Responses().create(**payload())

    def test_eight_historical_reservations_count_toward_seven_dollar_cap(self):
        auth, receipts = fixture(self.tmp_path, "7.00")
        for sequence in range(1, 9):
            write_reservation(receipts, sequence, f"historic-{sequence}")
        for _ in range(4):
            sdk = sdk_fake([])
            guard.install(
                sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent")
            )
            for _ in range(5):
                sdk.resources.responses.Responses().create(**payload())
        sdk = sdk_fake([])
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"))
        with self.assertRaises(RuntimeError):
            sdk.resources.responses.Responses().create(**payload())
        self.assertEqual(len(reservations(receipts)), 28)

    def test_concurrent_calls_never_exceed_five_reservations(self):
        _, receipts = fixture(self.tmp_path)
        calls: list[dict] = []
        sdk = sdk_fake(calls)
        guard.install(sdk_module=sdk, url_module=SimpleNamespace(urlopen=lambda *a, **k: "sent"))
        create = sdk.resources.responses.Responses().create
        barrier = threading.Barrier(12)
        successes: list[bool] = []

        def worker():
            barrier.wait()
            try:
                create(**payload())
                successes.append(True)
            except RuntimeError:
                successes.append(False)

        threads = [threading.Thread(target=worker) for _ in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(sum(successes), 5)
        self.assertEqual(len(reservations(receipts)), 5)


if __name__ == "__main__":
    unittest.main()
